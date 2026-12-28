"""GGUF models beyond PolyStrata's own list: other sizes and fine-tunes from Hugging Face, and files already on this
computer. PolyStrata runs them through its setup's --custom-gguf when they are built like one of the models it knows.

Whether they are is read from the file's own header (a few MB, before anything big is downloaded), not from its name or
from what Hugging Face says about the repository, which is often missing or wrong.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
from pathlib import Path

import httpx

from . import hub, insight
from .config import DATA_DIR

log = logging.getLogger("flintbox.polystrata")

# (architecture, embedding length, layers without the draft layer, experts) -> PolyStrata's family. Read from the headers
# of the files PolyStrata installs. Its other families cannot be given as a file of one's own.
GEOMETRY = {("qwen4exp", 2048, 40, 256): "qwen4", ("qwen35moe", 2048, 40, 256): "qwen36",
            ("gemma4", 2816, 30, 128): "gemma4", ("lfm2moe", 2048, 40, 64): "lfm25", ("flint", 2048, 49, 256): "flint",
            ("inkling2", 2304, 24, 128): "inkling", ("inkling2_loop", 2304, 24, 128): "inkling"}
RUNS = "Qwen4 35B-A3B, Qwen3.6 35B-A3B, Gemma 4 26B-A4B, LFM2.5 24B-A2B, Flint 40B, Inkling 2 Mini and fine-tunes of them"
SHARD = re.compile(r"-(\d{5})-of-(\d{5})(?=\.gguf$)", re.I)
UNQUANTIZED = ("BF16", "F16", "F32")
MARK = "flintbox-source.json"  # beside a downloaded model: where it came from
APART = "its n-gram table is in a file of its own"
QWEN4_MIN_GB = 18  # with its n-gram table, which some repositories keep in a file of its own
_checked: dict[str, tuple[float, dict]] = {}

# The list of every compatible model: what Hugging Face says about a repository's GGUF file (architecture -> family and the
# billions of parameters its models have). It is quick, one request for a hundred repositories, but coarser than a header.
SIZES_B = {"qwen4exp": ("qwen4", 54, 58), "qwen35moe": ("qwen36", 33.5, 36.5), "gemma4": ("gemma4", 25, 26.6),
           "lfm2moe": ("lfm25", 23.5, 24.5), "flint": ("flint", 39, 41), "inkling2": ("inkling", 25.5, 26.8),
           "inkling2_loop": ("inkling", 25.5, 26.8)}
QUERIES = ("Qwen4 35B", "Qwen3.6 35B", "35B A3B", "gemma 4 26B", "26B A4B", "LFM2.5 24B", "24B A2B", "Flint", "Inkling")
INDEX, INDEX_KEEP, INDEX_PAGES = DATA_DIR / "cache" / "polystrata-models.json", 12 * 3600, 12
_index_lock: asyncio.Lock | None = None
# bits per weight of the usual quantizations, to estimate a file's size from its name
QUANT_BITS = {"IQ1_S": 1.75, "IQ1_M": 1.9, "IQ2_XXS": 2.2, "IQ2_XS": 2.4, "IQ2_S": 2.55, "IQ2_M": 2.75, "Q2_K_S": 2.9, "Q2_K": 3.1,
              "Q2_K_L": 3.2, "Q2_K_XL": 3.2, "IQ3_XXS": 3.2, "IQ3_XS": 3.4, "IQ3_S": 3.5, "Q3_K_S": 3.55, "IQ3_M": 3.65, "Q3_K": 3.9,
              "Q3_K_M": 3.9, "Q3_K_L": 4.2, "Q3_K_XL": 4.2, "MXFP4": 4.4, "MXFP4_MOE": 4.4, "IQ4_XS": 4.4, "Q4_0": 4.55, "IQ4_NL": 4.6,
              "Q4_K_S": 4.65, "Q4_K": 4.9, "Q4_K_M": 4.9, "Q4_1": 5.0, "Q4_K_L": 5.0, "Q4_K_XL": 5.1, "Q5_K_S": 5.55, "Q5_0": 5.55,
              "Q5_K": 5.7, "Q5_K_M": 5.7, "Q5_1": 6.0, "Q5_K_L": 5.8, "Q5_K_XL": 5.9, "Q6_K": 6.6, "Q6_K_L": 6.7, "Q6_K_XL": 6.9,
              "Q8_0": 8.5, "Q8_K": 8.5, "Q8_K_XL": 9.0}


# ------------------------------------------------------------------ what a file is
def _aux(path: str) -> bool:
    """Not a model of its own: an image encoder, a draft model, an importance matrix."""
    parts = path.lower().split("/")
    return parts[-1].startswith(("mtp-", "dspark-")) or any(x in parts[-1] for x in ("mmproj", "imatrix", "dflash", "draft")) \
        or any(p in ("mtp", "draft", "drafts") for p in parts[:-1])


def metadata(src: insight.Source) -> dict:
    """The header's description of the model. Its (large) vocabulary is read only when what matters comes after it."""
    r = insight._GGUFReader(src)
    if r.take(4) != b"GGUF":
        raise ValueError("not a GGUF file")
    r.u32()
    r.u64()
    meta = {}
    for _ in range(r.u64()):
        key = r.string()
        if key.startswith("tokenizer.") and (classify(meta)["family"] or "general.architecture" not in meta):
            break
        meta[key] = r.value(r.u32(), keep_arrays=False)
    return meta


def classify(meta: dict) -> dict:
    """{"family", "why", "draft"}: the PolyStrata family that runs it, or why none does; whether it has a draft layer."""
    arch = str(meta.get("general.architecture") or "")
    get = lambda k: int(v) if isinstance(v := meta.get(f"{arch}.{k}"), (int, float)) else 0
    draft, experts = get("nextn_predict_layers"), get("expert_count")
    family = GEOMETRY.get((arch, get("embedding_length"), get("block_count") - draft, experts), "")
    why = "" if family else "not a mixture-of-experts model" if not experts else \
        f"a model PolyStrata does not take as a file ({arch or 'unknown'}, {get('block_count')} layers, {experts} experts)"
    return {"family": family, "why": why, "draft": bool(draft)}


def inspect(sources: list[insight.Source]) -> dict:
    """classify() from the whole header of every part, with "arena_gb" (its experts) and what the engine refuses."""
    meta, types, arena, ngram = {}, {}, 0.0, False
    for s in sources:
        m, tensors = insight.gguf_header(s)
        meta = {**m, **meta}
        for t in tensors:
            ngram = ngram or t["name"].startswith("per_layer_token_embd")
            if t["name"].endswith("_exps.weight"):  # Gemma 4 and Inkling also have small unquantized "_exps.scale" tensors
                types[t["name"]] = t["type"]
                arena += math.prod(t["shape"]) * insight.BPW.get(t["type"], 16) / 8 / 1e9
    out = {**classify(meta), "arena_gb": round(arena, 1)}
    if out["family"]:
        for name, gate in types.items():
            up = types.get(name.replace(".ffn_gate_exps.", ".ffn_up_exps."))
            if ".ffn_gate_exps." in name and up and up != gate:
                return {**out, "family": "", "why": f"its experts are stored in two formats that PolyStrata cannot mix ({gate} and {up})"}
        if out["family"] == "qwen4" and not ngram:
            return {**out, "family": "", "why": APART}
        if set(types.values()) & set(UNQUANTIZED):
            return {**out, "family": "", "why": "its experts are not quantized"}
    return out


def _with(sources: list[insight.Source], fn):
    try:
        return fn(sources)
    finally:
        for s in sources:
            s.close()


def _remote(repo: str, files: list[str]) -> list[insight.Source]:
    return [insight.Source(url=f"{hub.HF}/{repo}/resolve/main/{f}", headers=hub._headers()) for f in files]


# ------------------------------------------------------------------ files on this computer
def parts(path: Path) -> list[Path]:
    """Every part of a model split into several files, the first one first."""
    m = SHARD.search(path.name)
    if not m:
        return [path]
    return [path.with_name(SHARD.sub(f"-{i:05d}-of-{m.group(2)}", path.name)) for i in range(1, int(m.group(2)) + 1)]


def local(path: str) -> dict:
    """A GGUF on this computer, checked: {"path" of its first part, "name", "family", "arena_gb", "vision"}."""
    p = Path(path.strip().strip('"'))
    if not p.is_absolute() or str(p).startswith(("\\\\", "//")):
        raise ValueError("Give the full path of a .gguf file on this computer")
    if p.suffix.lower() != ".gguf" or not p.is_file():
        raise ValueError(f"No such .gguf file: {p}")
    if _aux(p.name):
        raise ValueError(f"{p.name} is an addition to a model (images or drafting), not the model itself")
    files = parts(p)
    if missing := [f.name for f in files if not f.is_file()]:
        raise ValueError(f"A part of this model is missing: {missing[0]}")
    try:
        info = _with([insight.Source(path=str(f)) for f in files], inspect)
    except (OSError, EOFError, RuntimeError, ValueError) as e:
        raise ValueError(f"{p.name} cannot be read: {e}") from e
    if not info["family"]:
        raise ValueError(f"PolyStrata cannot run {p.name}: {info['why']}. It runs {RUNS}.")
    return {"path": str(files[0]), "name": SHARD.sub("", files[0].name)[:-5], "family": info["family"],
            "arena_gb": info["arena_gb"], "vision": any(p.parent.glob("*mmproj*.gguf"))}


def setup_path(gguf: str) -> str:
    """What to give to setup's --custom-gguf: the folder when a model in several parts has it for itself, so that setup
    reads all of them; otherwise the (first) file."""
    p = Path(gguf)
    if SHARD.search(p.name) and p.is_file():
        names = {SHARD.sub("", f.name) for f in p.parent.glob("*.gguf") if not _aux(f.name)}
        if len(names) == 1:
            return str(p.parent)
    return gguf


# ------------------------------------------------------------------ Hugging Face
def variants(files: list[dict]) -> list[dict]:
    """The quantized models in a repository: {"name" (path without part number and .gguf), "quant", "files", "gb"}."""
    out: dict[str, dict] = {}
    for f in files:
        path = f["path"]
        if not path.lower().endswith(".gguf") or _aux(path):
            continue
        name = SHARD.sub("", path)[:-5]
        quant = hub.quant_of(name.split("/")[-1] + ".gguf") or hub.quant_of(name.rsplit("/", 2)[-2] if "/" in name else "") or ""
        v = out.setdefault(name, {"name": name, "quant": quant, "files": [], "gb": 0.0})
        v["files"].append(path)
        v["gb"] += ((f.get("lfs") or {}).get("size") or f.get("size") or 0) / 1e9
    for v in out.values():
        v["files"].sort()
    return sorted((v for v in out.values() if v["gb"] > 3 and v["quant"].removeprefix("UD-") not in UNQUANTIZED),
                  key=lambda v: v["gb"])


async def check(repo: str, vs: list[dict]) -> dict:
    """classify() of a repository, from the beginning of its files: of a few, as some repositories also hold other things."""
    hit = _checked.get(repo)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    try:
        for v in dict((id(v), v) for v in (vs[len(vs) // 2], vs[-1], vs[0])).values():
            out = await asyncio.to_thread(_with, _remote(repo, v["files"][:1]), lambda s: classify(metadata(s[0])))
            if out["family"]:
                break
    except (httpx.HTTPError, EOFError, RuntimeError, ValueError) as e:
        locked = "HTTP 401" in str(e) or "HTTP 403" in str(e)
        return {"family": "", "why": "you need to request access on Hugging Face" if locked else "its header cannot be read", "draft": False}
    _checked[repo] = (time.time(), out)
    return out


async def search(q: str, limit: int = 12) -> dict:
    """GGUF repositories for a search, an address or an owner/name: {"quant" asked for, "found": [{"id", "family",
    "downloads", "variants"}], "other": [{"id", "why"}]}."""
    q = re.sub(r"^(https?://)?(huggingface\.co|hf\.co)/", "", q.strip())
    quant = hub.quant_of(q.replace(" ", "-") + ".gguf") or ""
    direct = re.match(r"([\w.-]+/[\w.-]+)", q)
    words = " ".join(w for w in q.split() if not hub.QUANT_RE.fullmatch(w))
    async with httpx.AsyncClient(timeout=25, follow_redirects=True) as c:
        if direct:
            repos = [{"id": direct.group(1)}]
        elif words:
            r = await c.get(f"{hub.HF}/api/models", headers=hub._headers(), params=[
                ("search", words), ("filter", "gguf"), ("sort", "downloads"), ("direction", "-1"), ("limit", str(limit)),
                ("expand[]", "downloads")])
            r.raise_for_status()
            repos = r.json()
        else:
            repos = []
        gate = asyncio.Semaphore(6)

        async def look(m: dict) -> dict:
            async with gate:
                try:
                    vs = variants(await hub._tree(c, m["id"]))
                except httpx.HTTPError as e:
                    return {"id": m["id"], "downloads": m.get("downloads", 0), "variants": [], "family": "",
                            "why": f"Hugging Face does not give its file list ({type(e).__name__})"}
                got = await check(m["id"], vs) if vs else {"family": "", "why": "no quantized GGUF model in it"}
                if got["family"] == "qwen4":
                    vs = [v for v in vs if v["gb"] > QWEN4_MIN_GB]
                    got = got if vs else {"family": "", "why": APART}
                return {"id": m["id"], "downloads": m.get("downloads", 0), "variants": vs, **got}
        rows = await asyncio.gather(*(look(m) for m in repos))
    return {"quant": quant, "found": [r for r in rows if r["family"]],
            "other": [{"id": r["id"], "why": r["why"]} for r in rows if not r["family"]]}


async def _all_pages(c: httpx.AsyncClient, q: str) -> list[dict]:
    url, params = f"{hub.HF}/api/models", [("search", q), ("filter", "gguf"), ("sort", "downloads"), ("direction", "-1"),
                                          ("limit", "100"), *(("expand[]", x) for x in ("downloads", "gguf", "siblings", "gated"))]
    out = []
    for _ in range(INDEX_PAGES):
        r = await c.get(url, params=params, headers=hub._headers())
        r.raise_for_status()
        out += r.json()
        url, params = r.links.get("next", {}).get("url"), None
        if not url or not url.startswith(hub.HF + "/"):
            break
    return out


def listed(repos: list[dict]) -> list[dict]:
    """The compatible ones: [{"id", "downloads", "family", "files": [[name, quant]]}], most downloaded first."""
    out = {}
    for m in repos:
        g = m.get("gguf") or {}
        fam, low, high = SIZES_B.get(g.get("architecture"), ("", 0, 0))
        if not fam or not low <= (g.get("total") or 0) / 1e9 <= high or m.get("gated") or m["id"] in out:
            continue
        # no sizes in this answer: anything that is no small extra file by its name
        vs = variants([{"path": s["rfilename"], "size": 9e9} for s in m.get("siblings") or []])
        files = [[v["name"], v["quant"]] for v in vs if v["quant"].removeprefix("UD-") in QUANT_BITS]
        if files:
            files.sort(key=lambda f: (QUANT_BITS[f[1].removeprefix("UD-")], f[0]))
            out[m["id"]] = {"id": m["id"], "downloads": m.get("downloads") or 0, "family": fam, "files": files}
    return sorted(out.values(), key=lambda r: -r["downloads"])


async def index() -> dict:
    """{"time", "repos": listed()} of Hugging Face, kept for half a day. Without a network: the last one."""
    global _index_lock
    _index_lock = _index_lock or asyncio.Lock()
    async with _index_lock:
        try:
            old = json.loads(INDEX.read_text(encoding="utf-8"))
            if time.time() - old["time"] < INDEX_KEEP:
                return old
        except (OSError, ValueError, KeyError, TypeError):
            old = None
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
            got = await asyncio.gather(*(_all_pages(c, q) for q in QUERIES), return_exceptions=True)
        failed = [x for x in got if isinstance(x, BaseException)]
        if failed:
            log.info("the list of PolyStrata models is incomplete: %r", failed[0])
        repos = listed([m for x in got if not isinstance(x, BaseException) for m in x])
        if failed and (old or not repos):
            if old:
                return old
            raise failed[0]
        new = {"time": time.time(), "repos": repos}
        if not failed:
            INDEX.parent.mkdir(parents=True, exist_ok=True)
            tmp = INDEX.with_suffix(".tmp")
            tmp.write_text(json.dumps(new), encoding="utf-8")
            tmp.replace(INDEX)
        return new


def guess_gb(quant: str, known: dict[str, float]) -> float:
    """The file size of a quantization, from the sizes of others of the same model."""
    if quant in known:
        return known[quant]
    bits = QUANT_BITS[quant.removeprefix("UD-")]
    pts = sorted((QUANT_BITS[k.removeprefix("UD-")], gb) for k, gb in known.items() if k.removeprefix("UD-") in QUANT_BITS)
    lo, hi = max((p for p in pts if p[0] <= bits), default=None), min((p for p in pts if p[0] >= bits), default=None)
    if lo and hi:
        return lo[1] + (hi[1] - lo[1]) * ((bits - lo[0]) / (hi[0] - lo[0]) if hi[0] > lo[0] else 0)
    near = lo or hi
    return near[1] * bits / near[0]


async def more_sizes(models: dict) -> dict[str, list[dict]]:
    """For the families whose files can be given to setup: what else their own repository has. {} without a network."""
    async with httpx.AsyncClient(timeout=5, follow_redirects=True) as c:
        async def one(key: str):
            repo = models[key]["url"].split("huggingface.co/")[-1]
            try:
                have = {s.upper() for s in models[key]["sizes"]}
                seen, out = set(), []
                for v in variants(await hub._tree(c, repo)):
                    if v["quant"] and v["quant"].upper() not in have | seen:
                        seen.add(v["quant"].upper())
                        out.append({**v, "repo": repo})
                return key, out
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                log.info("no file list of %s: %s", repo, e)
                return key, []
        return dict(await asyncio.gather(*(one(k) for k in sorted(set(GEOMETRY.values())) if k in models)))


def ref(repo: str, name: str) -> str:
    return f"hf:{repo}:{name}"


def folder(h: Path, repo: str, name: str) -> Path:
    short = re.sub(r"[^\w.-]+", "-", f"{repo.split('/')[0]}-{name.split('/')[-1]}")[:60].strip("-.")
    return h / "data" / "models" / f"{short}-{hashlib.sha256(ref(repo, name).encode()).hexdigest()[:6]}"


async def find(repo: str, name: str) -> tuple[list[dict], dict]:
    """(the repository's files, one of its models), or ValueError."""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or ".." in repo:
        raise ValueError(f"Not a Hugging Face repository: {repo}")
    async with httpx.AsyncClient(timeout=25, follow_redirects=True) as c:
        files = await hub._tree(c, repo)
    v = next((v for v in variants(files) if v["name"] == name), None)
    if not v:
        raise ValueError(f"{repo} has no model called {name}")
    return files, v


async def examine(repo: str, v: dict) -> dict:
    """inspect() of a model on Hugging Face; ValueError when PolyStrata cannot run it. Reads headers only."""
    info = await asyncio.to_thread(_with, _remote(repo, v["files"]), inspect)
    if not info["family"]:
        raise ValueError(f"PolyStrata cannot run this model: {info['why']}. Nothing was downloaded.")
    return info


def _quant_order(quant: str):
    """Additions in the model's own quantization first, then Q8_0, then the smallest."""
    return lambda f: (hub.quant_of(f["path"]) != quant, hub.quant_of(f["path"]) != "Q8_0", f.get("size") or 0)


async def download(t, h: Path, repo: str, v: dict, files: list[dict], info: dict, vision_repo: str = "") -> Path:
    """Fetch a model into PolyStrata's data folder, with its image encoder (vision_repo: PolyStrata's own source, used when
    the repository has none; "" = no images) and, when the model has no draft layer, its draft file. Every file is
    compared with the SHA-256 Hugging Face publishes. Returns the first part."""
    dest, owner = folder(h, repo, v["name"]), repo.split("/")[0]
    by_path = {f["path"]: f for f in files}
    # setup names a model after its file, and many repositories use the same names: the owner goes in front
    get = [(repo, by_path[p], f"{owner}-{Path(p).name}") for p in v["files"]]
    if vision_repo:
        eyes, src = [f for f in files if "mmproj" in f["path"].lower() and f["path"].endswith(".gguf")], repo
        if not eyes:
            async with httpx.AsyncClient(timeout=25, follow_redirects=True) as c:
                eyes, src = [f for f in await hub._tree(c, vision_repo) if "mmproj" in f["path"].lower()], vision_repo
        if eyes:
            get.append((src, min(eyes, key=lambda f: ("BF16" not in f["path"].upper(), f.get("size") or 0)), "mmproj-BF16.gguf"))
    if info["family"] == "qwen4" and not info["draft"]:
        drafts = [f for f in files if Path(f["path"]).name.lower().startswith("mtp-") and f["path"].endswith(".gguf")]
        if drafts:
            f = min(drafts, key=_quant_order(v["quant"]))
            get.append((repo, f, Path(f["path"]).name))
    await hub.fetch(t, [(src, f, dest / name) for src, f, name in get])
    dest.joinpath(MARK).write_text(json.dumps({"repo": repo, "name": v["name"]}), "utf-8")
    return dest / get[0][2]


def source_of(gguf: str) -> str:
    """The ref of a model download() fetched, "" for any other file."""
    try:
        s = json.loads((Path(gguf).parent / MARK).read_text("utf-8"))
        return ref(s["repo"], s["name"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""
