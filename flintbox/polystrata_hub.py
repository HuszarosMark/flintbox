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
            if "_exps." in t["name"]:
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
                vs = variants(await hub._tree(c, m["id"]))
                got = await check(m["id"], vs) if vs else {"family": "", "why": "no quantized GGUF model in it"}
                if got["family"] == "qwen4":
                    vs = [v for v in vs if v["gb"] > QWEN4_MIN_GB]
                    got = got if vs else {"family": "", "why": APART}
                return {"id": m["id"], "downloads": m.get("downloads", 0), "variants": vs, **got}
        rows = await asyncio.gather(*(look(m) for m in repos))
    return {"quant": quant, "found": [r for r in rows if r["family"]],
            "other": [{"id": r["id"], "why": r["why"]} for r in rows if not r["family"]]}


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
