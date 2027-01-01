"""Hugging Face model browser (trending / latest, parameter & quantization filters), downloads, Ollama pulls."""
from __future__ import annotations

import asyncio
import contextlib
import ctypes
import hashlib
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path

import httpx

from . import tasks, tls
from .config import DATA_DIR, IS_WIN, load, save

log = logging.getLogger("flintbox.hub")

HF = "https://huggingface.co"
MODELS_DIR = DATA_DIR / "models"
def _ollama_address(host: str) -> str:
    """OLLAMA_HOST as Ollama itself reads it. It is also the address it listens on: 0.0.0.0 means every network card."""
    from urllib.parse import urlsplit
    host = host.strip().rstrip("/")
    named = host.startswith(("http://", "https://"))
    try:
        u = urlsplit(host if named else "http://" + host)
        port = u.port or (11434 if not named else None)
    except ValueError:
        return "http://127.0.0.1:11434"
    name = "127.0.0.1" if u.hostname in (None, "", "0.0.0.0", "::") else f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    return f"{u.scheme}://{name}" + (f":{port}" if port else "") + u.path


OLLAMA = _ollama_address(os.environ.get("OLLAMA_HOST") or "127.0.0.1:11434")

SORTS = {"trending": "trendingScore", "downloads": "downloads", "likes": "likes", "new": "createdAt",
         "updated": "lastModified"}
FORMATS = {  # label -> predicate on (id, tags)
    "gguf": lambda i, t: "gguf" in t or i.lower().endswith("gguf"),
    "mlx": lambda i, t: "mlx" in t or "mlx" in i.lower(),
    "awq": lambda i, t: "awq" in t or "awq" in i.lower(),
    "gptq": lambda i, t: "gptq" in t or "gptq" in i.lower(),
    "exl": lambda i, t: any(x in t for x in ("exl2", "exl3")) or re.search(r"exl[23]", i.lower()) is not None,
    "fp8": lambda i, t: "fp8" in t or "fp8" in i.lower(),
    "bnb": lambda i, t: "bitsandbytes" in t or "bnb" in i.lower() or "4-bit" in t,
    "onnx": lambda i, t: "onnx" in t,
}
QUANT_RE = re.compile(r"(?i)(?<![A-Z0-9])(UD-)?(IQ[1-4]_(?:XXS|XS|S|M|NL)|Q[2-8]_K(?:_[SMLX]{1,2})?|Q[2-8]_[01]|"
                      r"TQ[12]_0|MXFP4(?:_MOE)?|BF16|F16|F32)(?![A-Z0-9])")
BITS = {"IQ1": 1.8, "IQ2": 2.5, "IQ3": 3.4, "IQ4": 4.4, "Q2": 3.0, "Q3": 3.9, "Q4": 4.8, "Q5": 5.6, "Q6": 6.6,
        "Q8": 8.5, "TQ1": 1.7, "TQ2": 2.1, "MXFP4": 4.3, "BF16": 16, "F16": 16, "F32": 32}


def is_adapter(mid: str, tags: list[str]) -> bool:
    """A LoRA adapter repository (a small addition to a base model, not a model). Repositories with GGUF in their name
    are left out: converters keep the adapter tags on the merged, complete GGUFs."""
    return "gguf" not in mid.lower() and (any(t.startswith("base_model:adapter:") for t in tags) or
                                          any(t in ("lora", "peft") for t in tags))


def _fmt(mid: str, tags: list[str]) -> str:
    if is_adapter(mid, tags):
        return "adapter"
    for k, fn in FORMATS.items():
        if fn(mid, tags):
            return k
    return "safetensors"


def parse_params(mid: str, st_total: int | None = None) -> dict:
    """Parameter count in billions (total + active for MoE) from safetensors metadata or the repo name."""
    name = mid.split("/")[-1]
    m = re.search(r"(?i)(?<![\w.])(\d+)x(\d+(?:\.\d+)?)B(?![a-z])", name)
    total = active = None
    if m:
        total = float(m.group(1)) * float(m.group(2))
    else:
        m = re.search(r"(?i)(?<![\d.])(\d+(?:\.\d+)?)\s*([BM])(?![a-z])", name.replace("_", "-"))
        if m:
            total = float(m.group(1)) / (1000 if m.group(2).upper() == "M" else 1)
    a = re.search(r"(?i)-A(\d+(?:\.\d+)?)B(?![a-z])", name)
    if a:
        active = float(a.group(1))
    if st_total and st_total > 1e6:
        total = round(st_total / 1e9, 2)
    return {"params_b": total, "active_b": active}


def quant_of(filename: str) -> str | None:
    m = QUANT_RE.search(Path(filename).name)
    return (m.group(1) or "").upper() + m.group(2).upper() if m else None


def est_size_gb(params_b: float | None, fmt: str, quant: str | None = None) -> float | None:
    if not params_b or fmt == "adapter":  # an adapter's size does not follow from the base model's
        return None
    if quant:
        q = quant.replace("UD-", "")
        bits = next((v for k, v in BITS.items() if q.startswith(k)), 4.8)
    else:
        bits = {"gguf": 4.8, "mlx": 4.5, "awq": 4.5, "gptq": 4.5, "exl": 4.5, "fp8": 8.3, "bnb": 4.5}.get(fmt, 16.2)
    return round(params_b * bits / 8 * 1.03, 2)


def _headers() -> dict:
    tok = (load().get("secrets") or {}).get("HF_TOKEN") or os.environ.get("HF_TOKEN")
    return {"Authorization": f"Bearer {tok}"} if tok else {}


# ------------------------------------------------------------------ system
def ram_gb() -> float | None:
    if IS_WIN:
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        s = MS()
        s.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
        return round(s.ullTotalPhys / 2 ** 30, 1)
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30, 1)
    except (ValueError, OSError, AttributeError):
        return None


async def ollama_status() -> dict:
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=tls.by_proxy(OLLAMA)) as c:
            r = await c.get(OLLAMA + "/api/tags")
            r.raise_for_status()
            return {"running": True, "url": OLLAMA, "models": [m["name"] for m in r.json().get("models", [])],
                    "cli": bool(shutil.which("ollama"))}
    except Exception:  # noqa: BLE001
        return {"running": False, "url": OLLAMA, "models": [], "cli": bool(shutil.which("ollama"))}


_sys_cache: dict = {}


async def system() -> dict:
    if not _sys_cache or time.time() - _sys_cache["t"] > 300:
        from .train import gpu_info
        _sys_cache.update(t=time.time(), gpu=await asyncio.to_thread(gpu_info), ram_gb=ram_gb())
    return {"gpu": _sys_cache["gpu"], "ram_gb": _sys_cache["ram_gb"], "ollama": await ollama_status(),
            "models_dir": str(MODELS_DIR), "hf_token": bool(_headers())}


# ------------------------------------------------------------------ search
_tree_cache: dict[str, tuple[float, list]] = {}


async def _tree(c: httpx.AsyncClient, repo: str, fresh: bool = False) -> list[dict]:
    """Every file of a repository. httpx.HTTPError when the list, or a part of it, does not come: only a complete one is kept."""
    hit = _tree_cache.get(repo)
    if hit and time.time() - hit[0] < 3600 and not fresh:
        return hit[1]
    files, url = [], f"{HF}/api/models/{repo}/tree/main?recursive=true&expand=false"
    for _ in range(8):
        r = await c.get(url, headers=_headers())
        r.raise_for_status()
        files += [f for f in r.json() if f.get("type") == "file"]
        nxt = re.search(r'<([^>]+)>;\s*rel="next"', r.headers.get("link", ""))
        if not nxt:
            break
        url = nxt.group(1)
    _tree_cache[repo] = (time.time(), files)
    return files


def gguf_quants(files: list[dict]) -> list[dict]:
    """GGUF files grouped by quantization. Shards of one model are summed; auxiliary files (mmproj, MTP/draft
    heads, imatrix) are skipped; when a quant has several variants the plainest one is the default."""
    variants: dict[str, dict] = {}
    for f in files:
        p = f["path"]
        if not p.lower().endswith(".gguf"):
            continue
        size = (f.get("lfs") or {}).get("size") or f.get("size") or 0
        low = Path(p).name.lower()
        if any(x in p.lower() for x in ("dflash", "eagle")) or \
                any(part.lower() in ("mtp", "draft", "drafts") for part in Path(p).parts[:-1]):
            continue
        if any(x in low for x in ("mmproj", "imatrix", "draft")) or re.search(r"(^|[-_.])mtp([-_.]|$)", low):
            continue
        stem = re.sub(r"-\d{5}-of-\d{5}(?=\.gguf$)", "", p)
        v = variants.setdefault(stem, {"name": Path(stem).name, "files": [], "size": 0,
                                       "quant": quant_of(p) or quant_of(str(Path(p).parent)) or "?"})
        v["files"].append(p)
        v["size"] += size
    groups: dict[str, dict] = {}
    for v in variants.values():
        if v["quant"] == "?" or v["size"] < 50e6:  # of all its parts: the first one may hold the header only
            continue
        v["files"].sort()
        groups.setdefault(v["quant"], {"quant": v["quant"], "variants": []})["variants"].append(v)
    out = []
    for g in groups.values():
        g["variants"].sort(key=lambda v: (len(v["name"]), v["name"]))
        main = g["variants"][0]
        out.append({"quant": g["quant"], "files": main["files"], "size": main["size"],
                    "size_gb": round(main["size"] / 1e9, 2),
                    "variants": [{"name": v["name"], "files": v["files"], "size_gb": round(v["size"] / 1e9, 2)}
                                 for v in g["variants"]]})
    return sorted(out, key=lambda g: g["size"])


def _with_eyes(quants: list[dict], files: list[dict]) -> list[dict]:
    """Adds "eyes" to each quantization whose repository has the file the model needs to see pictures (mmproj):
    {"path", "size_gb"}. Of several precisions F16: it runs on every card and costs little."""
    size = lambda f: (f.get("lfs") or {}).get("size") or f.get("size") or 0
    plain = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    of = {}  # file -> the model it names, "" for a plain mmproj-F16.gguf
    for f in files:
        name = Path(f["path"]).name
        if name.lower().endswith(".gguf") and "mmproj" in name.lower() and size(f) > 1e6:
            of[f["path"]] = plain(re.sub(r"(?i)mmproj|model|(?<![a-z0-9])(bf16|f16|f32|fp16|i?q\d(_[a-z0-9]+)*)(?![a-z0-9])", "", name[:-5]))
    sizes = {f["path"]: size(f) for f in files}
    kinds = ["F16", "BF16", "Q8_0", "F32"]

    def kind(p: str) -> int:
        m = re.search(r"(?i)(?<![a-z0-9])(bf16|f16|q8_0|f32)(?![a-z0-9])", Path(p).name)
        return kinds.index(m[1].upper()) if m else len(kinds)
    for q in quants:
        model = q["files"][0]
        mine = [p for p in of if Path(p).parent == Path(model).parent] or list(of)
        if len({of[p] for p in mine}) > 1:  # models of several sizes in one repository, each with its own
            named = [p for p in mine if of[p] and of[p] in plain(Path(model).name)]
            most = max((len(of[p]) for p in named), default=0)
            mine = [p for p in named if len(of[p]) == most] or [p for p in mine if not of[p]]
        if mine:
            best = min(mine, key=lambda p: (kind(p), len(p), p))
            q["eyes"] = {"path": best, "size_gb": round(sizes[best] / 1e9, 2)}
    return quants


def eyes_beside(model: str) -> dict | None:
    """The file in the folder of a GGUF model with which it can see pictures (mmproj): {"path", "size_gb"}. In a folder with
    several models it has to name this one, otherwise it may belong to another."""
    p = Path(model)
    try:
        files = [{"path": str(f), "size": f.stat().st_size} for f in p.parent.iterdir() if f.suffix.lower() == ".gguf"]
    except OSError:
        return None
    eyes = [f for f in files if "mmproj" in Path(f["path"]).name.lower()]
    if not eyes:
        return None
    bare = lambda f: re.sub(r"[^a-z0-9]", "", re.sub(r"(?i)-\d{5}-of-\d{5}$|(?<![a-z0-9])(ud|bf16|f16|f32|i?q\d(_[a-z0-9]+)*)(?![a-z0-9])", "", Path(f).stem).lower())
    helper = r"(?i)mmproj|imatrix|draft|(^|[-_.])mtp([-_.]|$)"
    others = {bare(f["path"]) for f in files if not re.search(helper, Path(f["path"]).name)} - {bare(model)}
    if others:
        named = lambda f: re.sub(r"(?i)mmproj|model", "", bare(f["path"]))
        eyes = [f for f in eyes if named(f) and named(f) in bare(model)]
    return _with_eyes([{"files": [str(p)]}], eyes)[0].get("eyes")


def _matches_quant(q: str, want: str) -> bool:
    q, want = q.upper().replace("UD-", ""), want.upper()
    if want in ("Q2", "Q3", "Q4", "Q5", "Q6", "Q8"):
        return q.startswith(want) or q.startswith("I" + want)
    return q == want or q.startswith(want)


async def search(q: str = "", sort: str = "trending", task: str = "text-generation", pmin: float = 0,
                 pmax: float = 0, fmt: str = "", quant: str = "", max_gb: float = 0, author: str = "",
                 limit: int = 30, license: str = "") -> list[dict]:
    params = [("sort", SORTS.get(sort, "trendingScore")), ("direction", "-1"), ("limit", "100")]
    for e in ("downloads", "likes", "trendingScore", "lastModified", "createdAt", "pipeline_tag", "tags",
              "safetensors", "gated", "library_name"):
        params.append(("expand[]", e))
    if q:
        params.append(("search", q))
    if task:
        params.append(("pipeline_tag", task))
    if author:
        params.append(("author", author))
    if license:
        params.append(("filter", f"license:{license}"))
    if fmt == "gguf":
        params.append(("filter", "gguf"))
    elif fmt in ("mlx", "awq", "gptq", "onnx"):
        params.append(("filter", fmt))
    out: list[dict] = []
    async with httpx.AsyncClient(timeout=25, follow_redirects=True) as c:
        url, pages = f"{HF}/api/models", 0
        while len(out) < limit and pages < 4:
            pages += 1
            r = await c.get(url, params=params if pages == 1 else None, headers=_headers())
            r.raise_for_status()
            batch = r.json()
            for m in batch:
                tags = m.get("tags") or []
                mid = m["id"]
                f = _fmt(mid, tags)
                if fmt and fmt != f and not (fmt == "safetensors" and f == "safetensors"):
                    continue
                pp = parse_params(mid, (m.get("safetensors") or {}).get("total"))
                pb = pp["params_b"]
                if (pmin or pmax) and pb is None:
                    continue
                if pmin and pb < pmin or pmax and pb > pmax:
                    continue
                base = next((t.split(":", 2)[-1] for t in tags if t.startswith("base_model:") and t.count(":") == 2
                             and not t.startswith("base_model:quantized") and not t.startswith("base_model:finetune")
                             and not t.startswith("base_model:adapter") and not t.startswith("base_model:merge")), "")
                out.append({"id": mid, "author": mid.split("/")[0], "name": mid.split("/")[-1], "format": f,
                            **pp, "downloads": m.get("downloads", 0), "likes": m.get("likes", 0),
                            "trending": m.get("trendingScore", 0), "updated": m.get("lastModified"),
                            "created": m.get("createdAt"), "task": m.get("pipeline_tag", ""),
                            "gated": bool(m.get("gated")), "base_model": base,
                            "tags": [t for t in tags if ":" not in t][:12],
                            "est_gb": est_size_gb(pb, f)})
            nxt = re.search(r'<([^>]+)>;\s*rel="next"', r.headers.get("link", ""))
            if not nxt or not batch:
                break
            url = nxt.group(1)
        # quantization filter / real sizes for GGUF repos (needs the file list)
        if quant or (max_gb and fmt == "gguf"):
            cand = [m for m in out if m["format"] == "gguf"][: max(limit * 2, 40)]
            sem = asyncio.Semaphore(8)

            async def look(m):
                async with sem:
                    try:
                        m["quants"] = gguf_quants(await _tree(c, m["id"]))
                    except Exception:  # noqa: BLE001
                        m["quants"] = []
            await asyncio.gather(*(look(m) for m in cand))
            keep = []
            for m in cand:
                qs = [g for g in m["quants"] if not quant or _matches_quant(g["quant"], quant)]
                if max_gb:
                    qs = [g for g in qs if g["size_gb"] <= max_gb]
                if qs:
                    m["match"] = qs[-1] if max_gb else qs[0]
                    m["est_gb"] = m["match"]["size_gb"]
                    keep.append(m)
            out = keep
        elif max_gb:
            out = [m for m in out if m["est_gb"] is None or m["est_gb"] <= max_gb]
        elif quant and fmt not in ("", "gguf"):
            out = [m for m in out if quant.lower() in m["id"].lower()]
    return out[:limit]


async def model_info(repo: str) -> dict:
    async with httpx.AsyncClient(timeout=25, follow_redirects=True) as c:
        r = await c.get(f"{HF}/api/models/{repo}", headers=_headers(),
                        params=[("expand[]", e) for e in ("downloads", "likes", "tags", "pipeline_tag", "safetensors",
                                                         "cardData", "gated", "lastModified", "createdAt", "gguf")])
        r.raise_for_status()
        m = r.json()
        try:
            files = await _tree(c, repo)
        except httpx.HTTPError as e:  # the page still shows what is known
            log.warning("no file list of %s: %s", repo, e)
            files = []
        readme = ""
        rr = await c.get(f"{HF}/{repo}/raw/main/README.md", headers=_headers())
        if rr.status_code == 200:
            readme = re.sub(r"(?s)^---\n.*?\n---\n", "", rr.text)[:60000]
    tags = m.get("tags") or []
    f = _fmt(repo, tags)
    pp = parse_params(repo, (m.get("safetensors") or {}).get("total"))
    st_size = sum((x.get("lfs") or {}).get("size") or x.get("size") or 0 for x in files
                  if x["path"].endswith((".safetensors", ".bin")))
    card = m.get("cardData") or {}
    quants = _with_eyes(gguf_quants(files), files)
    if quants:  # complete GGUF models inside, whatever the tags say
        f = "gguf"
    return {"id": repo, "format": f, "base": _parent(tags), **pp, "downloads": m.get("downloads", 0), "likes": m.get("likes", 0),
            "task": m.get("pipeline_tag", ""), "gated": bool(m.get("gated")), "updated": m.get("lastModified"),
            "license": card.get("license") or next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), ""),
            "context_length": (m.get("gguf") or {}).get("context_length"),
            "tags": tags[:40], "quants": quants, "weights_gb": round(st_size / 1e9, 2) if st_size else None,
            "n_files": len(files), "readme": readme, "url": f"{HF}/{repo}"}


def _parent(tags: list[str]) -> dict:
    """The model a repository was made from: {"id", "relation": quantized | adapter | finetune | merge}."""
    for t in tags:
        p = t.split(":", 2)
        if len(p) == 3 and p[0] == "base_model" and "/" in p[2]:
            return {"id": p[2], "relation": p[1]}
    return {}


async def gguf_versions(repo: str, limit: int = 4) -> list[dict]:
    """GGUF versions of a model that is not published as GGUF itself, most downloaded first, with their files.
    Only conversions of the same model count (Hugging Face's "quantized" relation), not fine-tunes of it."""
    async with httpx.AsyncClient(timeout=25, follow_redirects=True) as c:
        async def tagged(relation: str, of: str) -> list[str]:
            r = await c.get(f"{HF}/api/models", headers=_headers(), params=[
                ("filter", f"base_model:{relation}:{of}"), ("filter", "gguf"), ("sort", "downloads"), ("direction", "-1"),
                ("limit", "12")])
            r.raise_for_status()
            return [m["id"] for m in r.json() if m["id"] != repo]

        ids = await tagged("quantized", repo)
        if not ids:
            r = await c.get(f"{HF}/api/models/{repo}", headers=_headers(), params=[("expand[]", "tags")])
            r.raise_for_status()
            tags = r.json().get("tags") or []
            base = _parent(tags)
            if is_adapter(repo, tags):  # a merged GGUF of the adapter keeps the adapter relation
                ids = [i for i in await tagged("adapter", repo) if "gguf" in i.lower()]
            elif base.get("relation") == "quantized":  # MLX, AWQ, GPTQ…: the GGUFs of the same original
                ids = await tagged("quantized", base["id"])
        out = []
        for i in ids:
            try:
                files = await _tree(c, i)
                q = _with_eyes(gguf_quants(files), files)
            except httpx.HTTPError as e:
                log.warning("no file list of %s: %s", i, e)
                continue
            if q:
                out.append({"id": i, "quants": q})
            if len(out) >= limit:
                break
    return out


# ------------------------------------------------------------------ downloads
def is_ollama(p: dict) -> bool:
    """Is this the connection to Ollama, on its usual port or where OLLAMA_HOST says?"""
    url = p.get("base_url") or ""
    return ":11434" in url or url.startswith(OLLAMA + "/")


def _add_ollama_model(name: str):
    cfg = load()
    p = next((p for p in cfg["providers"] if is_ollama(p)), None)
    if not p:
        p = {"id": "ollama", "name": "Ollama", "kind": "ollama", "base_url": OLLAMA + "/v1", "api_key": "",
             "models": [], "context_length": 8192}
        cfg["providers"].append(p)
    if name not in p.setdefault("models", []):
        p["models"].append(name)
    save(cfg)


def start_ollama_pull(name: str) -> tasks.Task:
    """name: an Ollama model ('qwen3:4b') or a HF GGUF ref ('hf.co/user/repo:Q4_K_M')."""
    async def run(t: tasks.Task):
        t.unit = "B"
        async with httpx.AsyncClient(timeout=None, trust_env=tls.by_proxy(OLLAMA)) as c:
            async with c.stream("POST", OLLAMA + "/api/pull", json={"model": name, "stream": True}) as r:
                if r.status_code >= 400:
                    raise RuntimeError(f"Ollama: HTTP {r.status_code} – is Ollama running?")
                async for line in r.aiter_lines():
                    t.check()
                    if not line.strip():
                        continue
                    ev = json.loads(line)
                    if ev.get("error"):
                        raise RuntimeError(ev["error"])
                    t.progress(ev.get("completed"), ev.get("total"), ev.get("status", ""))
        await asyncio.to_thread(_add_ollama_model, name)
        return {"model": name}

    return tasks.start("download", f"Ollama: {name}", run, ref=name)


STALL = 45.0  # seconds without a byte: the connection hangs, a new one mostly works at once
RETRIES = 10  # connections in a row that bring nothing


async def _again(t: tasks.Task, tries: int, e: Exception):
    """Wait before the next try, or give up."""
    log.warning("download %s: %s %s (%d)", t.title, type(e).__name__, e, tries)
    if tries > RETRIES:
        raise RuntimeError("The connection keeps breaking off. What has arrived is kept: start the download "
                           "again and it continues there.") from e
    wait = min(60, 2 ** tries)
    t.note = f"Connection lost, trying again in {wait} s"
    await asyncio.sleep(wait)
    t.note = "Connecting again"


async def _size(c: httpx.AsyncClient, url: str, t: tasks.Task) -> int:
    tries = 0
    while True:
        try:
            h = await c.head(url, headers=_headers(), timeout=30)
            if h.status_code in (401, 403):
                raise RuntimeError("Access denied – gated model: set HF_TOKEN")
            if h.status_code == 429 or h.status_code >= 500:
                raise httpx.RemoteProtocolError(f"HTTP {h.status_code}")
            h.raise_for_status()
            t.note = ""
            return int(h.headers.get("x-linked-size") or h.headers.get("content-length") or 0)
        except httpx.TransportError as e:
            tries += 1
            await _again(t, tries, e)


async def _get(c: httpx.AsyncClient, url: str, part: Path, size: int, t: tasks.Task, report,
               headers: dict | None = None):
    """Download into `part`, continuing what is there. A connection that breaks or hangs is made again: with files of many
    GB that is normal, and no reason to give up. report(bytes of this file that are there). `headers`: for another site than
    Hugging Face, which must not get its token."""
    tries = 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        if size and have > size:
            have = 0
        if size and have == size:
            return report(have)
        start = have
        try:
            hdr = {**(_headers() if headers is None else headers), "Accept-Encoding": "identity", **({"Range": f"bytes={have}-"} if have else {})}
            async with c.stream("GET", url, headers=hdr, timeout=httpx.Timeout(30, read=STALL)) as r:
                if r.status_code in (401, 403):
                    raise RuntimeError("Access denied – gated model: set HF_TOKEN")
                if r.status_code == 429 or r.status_code >= 500:
                    raise httpx.RemoteProtocolError(f"HTTP {r.status_code}")
                r.raise_for_status()
                if r.status_code == 200:  # from the beginning
                    have = start = 0
                report(have)
                with open(part, "ab" if have else "wb") as fh:
                    async for b in r.aiter_bytes():  # as it comes: nothing waits in a buffer when the connection breaks
                        t.check()
                        fh.write(b)
                        have += len(b)
                        t.note = ""
                        report(have)
            if not size or have >= size:
                return None
            raise httpx.RemoteProtocolError("the answer ended early")
        except httpx.TransportError as e:
            tries = 1 if have - start >= 1 << 20 else tries + 1
            await _again(t, tries, e)


async def fetch(t: tasks.Task, files: list[tuple[str, dict, Path]]):
    """Download (repository, its entry in _tree(), where to), continuing what is there, and compare each file with the
    SHA-256 Hugging Face publishes. A file that differs is deleted."""
    t.unit = "B"
    size = lambda f: (f.get("lfs") or {}).get("size") or f.get("size") or 0
    todo = [x for x in files if not (x[2].exists() and x[2].stat().st_size == size(x[1]))]
    total, done = sum(size(f) for _, f, _ in files), sum(size(x[1]) for x in files if x not in todo)
    part = lambda out: out.with_name(out.name + ".part")
    if todo:
        folder = todo[0][2].parent
        folder.mkdir(parents=True, exist_ok=True)
        need = sum(size(f) - (part(o).stat().st_size if part(o).exists() else 0) for _, f, o in todo)
        if (free := shutil.disk_usage(folder).free) < need + 2e9:
            raise RuntimeError(f"Not enough disk space: {need / 1e9:.1f} GB needed, {free / 1e9:.1f} GB free on {folder.anchor or folder}")
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=300), follow_redirects=True) as c:
        for repo, f, out in todo:
            tmp = part(out)
            await _get(c, f"{HF}/{repo}/resolve/main/{f['path']}", tmp, size(f), t,
                       lambda n, before=done, name=out.name: t.progress(before + n, total, name))
            done += size(f)
            t.progress(done, total, f"Checking {out.name}")
            want = (f.get("lfs") or {}).get("oid")
            if tmp.stat().st_size != size(f) or want and await asyncio.to_thread(_sha256, tmp, t) != want:
                tmp.unlink(missing_ok=True)
                raise RuntimeError(f"{out.name} arrived damaged and was deleted. Start the download again.")
            tmp.replace(out)


@contextlib.asynccontextmanager
async def only_here(t: tasks.Task, lock: Path, waiting: str):
    """The same work in the other Flintbox programs waits. Windows frees the lock when a program ends."""
    with open(lock, "a+b") as fh:
        while True:
            try:
                lock_file(fh, True)
                break
            except OSError:
                t.progress(0, 0, waiting)
                await asyncio.sleep(1)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                lock_file(fh, False)


def lock_file(fh, on: bool):
    if os.name == "nt":
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB if on else fcntl.LOCK_UN)


def _sha256(path: Path, t: tasks.Task) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while b := fh.read(1 << 22):
            t.check()
            h.update(b)
    return h.hexdigest()


def start_file_download(repo: str, files: list[str], to_engine: bool = False, eyes: str = "") -> tasks.Task:
    """Download files of a repository into the model folder. to_engine: the GGUF then becomes a Flintbox engine model,
    ready in the model picker – done here, not in the page, so it also happens when the window shows something else.
    eyes: the mmproj file of the repository, with which that model sees pictures."""
    if not files:
        raise ValueError("No files to download")
    if eyes and not eyes.lower().endswith(".gguf"):
        raise ValueError(f"Not an mmproj file: {eyes}")
    again = {"repo": repo, "files": files, "engine": to_engine, **({"eyes": eyes} if eyes else {})}
    files = [*files, *([eyes] if eyes else [])]
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or "") or ".." in repo:
        raise ValueError(f"Not a Hugging Face repository id: {repo}")
    dest = MODELS_DIR / repo.replace("/", "__")
    for f in files:  # file names come from the repository: keep them inside its folder
        if (dest / f).resolve().parent != dest.resolve() and dest.resolve() not in (dest / f).resolve().parents:
            raise ValueError(f"Unsafe file name: {f}")
    title = f"Download: {repo.split('/')[-1]} {Path(files[0]).name}{' + pictures' if eyes else ''}"
    same = next((t for t in tasks.TASKS.values() if t.kind == "download" and t.status == "running"
                 and t.ref == repo and t.title == title), None)
    if same:  # a second click must not write the same .part file twice
        same.to_engine = same.to_engine or to_engine
        return same

    async def run(t: tasks.Task):
        t.unit = "B"
        dest.mkdir(parents=True, exist_ok=True)
        # another download may be writing this very file: two writers would mix it up
        async with contextlib.AsyncExitStack() as locks, httpx.AsyncClient(timeout=httpx.Timeout(60, read=300), follow_redirects=True) as c:
            (dest / ".locks").mkdir(exist_ok=True)
            for f in sorted(set(files)):
                await locks.enter_async_context(only_here(t, dest / ".locks" / f"{f.replace('/', '__')}.lock", "Waiting for another download of the same file"))
            try:
                published = {f["path"]: (f.get("lfs") or {}).get("oid") for f in await _tree(c, repo, fresh=True)}
            except (httpx.HTTPError, ValueError) as e:
                log.warning("%s: no checksums, only the sizes are compared (%s)", repo, e)
                published = {}
            sizes = {}
            for f in files:
                sizes[f] = await _size(c, f"{HF}/{repo}/resolve/main/{f}", t)
            t.progress(0, sum(sizes.values()))
            have_b = sum(p.stat().st_size for f in files for p in (dest / f, dest / (f + ".part")) if p.exists())
            free, need = shutil.disk_usage(dest).free, sum(sizes.values()) - have_b
            if need > 0 and free < need + 1e9:
                raise RuntimeError(f"Not enough disk space: {need / 1e9:.1f} GB more needed, {free / 1e9:.1f} GB free on "
                                   f"{dest.anchor or dest}")
            done = 0
            for f in files:
                out = dest / f
                out.parent.mkdir(parents=True, exist_ok=True)
                part = out.with_suffix(out.suffix + ".part")
                if out.exists() and out.stat().st_size == sizes[f]:
                    done += sizes[f]
                    continue
                for again in (True, False):
                    begun = part.exists()  # it may come from an older version of the file
                    await _get(c, f"{HF}/{repo}/resolve/main/{f}", part, sizes[f], t,
                               lambda n, before=done, name=Path(f).name: t.progress(before + n, detail=name))
                    t.progress(detail=f"Checking {Path(f).name}")
                    if not published.get(f) or await asyncio.to_thread(_sha256, part, t) == published[f]:
                        break
                    part.unlink(missing_ok=True)
                    if not (begun and again):
                        raise RuntimeError(f"{Path(f).name} arrived damaged and was deleted. Start the download again.")
                    log.warning("%s: what was there belongs to another version of the file, from the beginning", f)
                done += part.stat().st_size
                part.replace(out)
        res = {"path": str(dest / files[0]), "dir": str(dest)}
        if t.to_engine and files[0].lower().endswith(".gguf"):
            from . import engine
            m = await engine.add_download(res["path"], str(dest / eyes) if eyes else "")
            res.update(engine=m["id"], provider=engine.provider_id(m["id"]), alias=m["alias"], name=m["name"])
        return res

    for k in [k for k, v in tasks.TASKS.items() if v.kind == "download" and v.title == title and v.ref == repo and v.status in ("failed", "stopped")]:
        del tasks.TASKS[k]  # this one takes its place in the list
    t = tasks.start("download", title, run, ref=repo)
    t.to_engine = to_engine
    t.again = again
    return t


def local_models() -> list[dict]:
    from .memplan import shards
    out = []
    if MODELS_DIR.exists():
        for f in sorted(MODELS_DIR.rglob("*.gguf")):
            part = re.search(r"-(\d{5})-of-\d{5}\.gguf$", f.name)
            if "mmproj" in f.name.lower() or part and part.group(1) != "00001":  # not models of their own
                continue
            parts = shards(f)
            if not all(s.exists() for s in parts):  # a download that was cancelled halfway
                continue
            size = sum(s.stat().st_size for s in parts)
            out.append({"path": str(f), "repo": f.relative_to(MODELS_DIR).parts[0].replace("__", "/"),
                        "size_gb": round(size / 1e9, 2)})
    return out
