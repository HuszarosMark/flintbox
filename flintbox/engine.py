"""Flintbox engine: runs GGUF models (and LoRA adapters) with llama.cpp's llama-server, managed by Flintbox.

Why not only Ollama: llama-server can load a LoRA adapter on top of a shared base GGUF (no merged copy per training,
switchable / scalable), supports speculative decoding with a draft model, MoE expert offload (--n-cpu-moe),
quantized KV cache and fits itself to the GPU (--fit). Ollama remains available as an export target.

The llama-server binary is looked up in: the folder set in Settings, PATH, ~/.flintbox/tools/llama.cpp-bin, and the
llama-server that ships inside Ollama (lib/ollama, with its CUDA backend in cuda_v12 / cuda_v13).

Each engine model has a fixed port; any Flintbox program that needs it (chat in Flintbox, tests in Flintbox LoRA) starts it on
demand (ensure) and it stops with that program.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import time
import uuid
from pathlib import Path

import httpx

from . import config
from .config import DATA_DIR

log = logging.getLogger("flintbox.engine")
IS_WIN = os.name == "nt"
EXE = ".exe" if IS_WIN else ""
GGUF_DIR = DATA_DIR / "models" / "gguf"
LOGS = DATA_DIR / "logs"
BIN_DIR = DATA_DIR / "tools" / "llama.cpp-bin"
PORT_BASE = 8190

_found: dict = {}
PROCS: dict[str, subprocess.Popen] = {}
_locks: dict[str, asyncio.Lock] = {}


# ------------------------------------------------------------------ finding llama.cpp
def _candidate_dirs() -> list[tuple[Path, str]]:
    out = []
    user = (config.load().get("engine") or {}).get("llama_dir") or ""
    if user:
        out.append((Path(user), "setting"))
    w = shutil.which("llama-server")
    if w:
        out.append((Path(w).parent, "PATH"))
    out.append((BIN_DIR, "Flintbox"))
    ol = shutil.which("ollama")
    roots = [Path(ol).parent] if ol else []
    if IS_WIN:
        roots.append(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama")
    for r in roots:
        for d in (r / "lib" / "ollama", r.parent / "lib" / "ollama"):
            out.append((d, "Ollama"))
    from . import bundled
    if bundled.llama_dir():
        out.append((bundled.llama_dir(), "bundled"))
    seen, uniq = set(), []
    for d, s in out:
        k = str(d).lower()
        if k not in seen:
            seen.add(k)
            uniq.append((d, s))
    return uniq


def _env_for(gpu_dir: Path | None, bin_dir: Path) -> dict:
    env = dict(os.environ)
    paths = [str(gpu_dir)] if gpu_dir else []
    env["PATH"] = os.pathsep.join(paths + [str(bin_dir), env.get("PATH", "")])
    if gpu_dir:
        dll = next((p for p in gpu_dir.glob("ggml-*.dll") if re.search(r"cuda|vulkan|hip", p.name)), None) or \
              next((p for p in gpu_dir.glob("libggml-*.so") if re.search(r"cuda|vulkan|hip", p.name)), None)
        if dll:
            env["GGML_BACKEND_PATH"] = str(dll)
    return env


def _devices(server: Path, env: dict) -> list[str]:
    try:
        r = subprocess.run([str(server), "--list-devices"], capture_output=True, text=True, timeout=30, env=env,
                           creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
        return [l.strip() for l in (r.stdout + r.stderr).splitlines() if re.match(r"\s*(CUDA|Vulkan|ROCm|HIP|SYCL|Metal)\d*:", l)]
    except Exception:  # noqa: BLE001
        return []


def find(force: bool = False) -> dict:
    """Locate a working llama-server (prefer one that sees the GPU)."""
    if _found and not force and time.time() - _found.get("t", 0) < 600:
        return _found
    best = None
    for d, src in _candidate_dirs():
        server = d / f"llama-server{EXE}"
        if not server.exists():
            continue
        # CUDA (newest first) > ROCm > Vulkan
        rank = lambda p: ({"cuda": 0, "rocm": 1, "vulkan": 2}[re.match(r"(cuda|rocm|vulkan)", p.name, re.I).group(1).lower()],
                          [-int(x) for x in re.findall(r"\d+", p.name)])
        gpu_dirs = sorted([p for p in d.iterdir() if p.is_dir() and re.match(r"(cuda|vulkan|rocm)", p.name, re.I)],
                          key=rank) if d.exists() else []
        for g in gpu_dirs + [None]:
            env = _env_for(g, d)
            devs = _devices(server, env)
            cand = {"server": str(server), "quantize": str(d / f"llama-quantize{EXE}") if (d / f"llama-quantize{EXE}").exists() else "",
                    "gpu_dir": str(g) if g else "", "devices": devs, "source": src, "dir": str(d)}
            if devs:
                best = cand
                break
            best = best or cand
        if best and best["devices"]:
            break
    _found.clear()
    _found.update(best or {"server": "", "devices": [], "source": ""})
    _found["t"] = time.time()
    if best:
        try:
            r = subprocess.run([best["server"], "--version"], capture_output=True, text=True, timeout=20,
                               env=_env_for(Path(best["gpu_dir"]) if best["gpu_dir"] else None, Path(best["dir"])),
                               creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
            m = re.search(r"version:\s*(.+)", r.stdout + r.stderr)
            _found["version"] = m.group(1).strip() if m else ""
        except Exception:  # noqa: BLE001
            _found["version"] = ""
    return _found


def env() -> dict:
    f = find()
    return _env_for(Path(f["gpu_dir"]) if f.get("gpu_dir") else None, Path(f["dir"])) if f.get("server") else dict(os.environ)


# ------------------------------------------------------------------ engine models (stored in config["engines"])
def models() -> list[dict]:
    return list(config.load().get("engines") or [])


def get(eid: str) -> dict | None:
    return next((m for m in models() if m["id"] == eid), None)


def _free_port() -> int:
    used = {m.get("port") for m in models()}
    for p in range(PORT_BASE, PORT_BASE + 200):
        if p in used:
            continue
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("No free port")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9._\-]+", "-", name.lower()).strip("-") or "model"


def upsert(spec: dict) -> dict:
    """Create or update an engine model and its connection (provider) in the shared config."""
    cfg = config.load()
    engines = cfg.setdefault("engines", [])
    cur = next((m for m in engines if m["id"] == spec.get("id")), None)
    if not cur:
        cur = {"id": spec.get("id") or uuid.uuid4().hex[:8], "port": _free_port(), "created": time.time()}
        engines.append(cur)
    for k in ("name", "gguf", "loras", "draft", "ctx", "kv", "ncmoe", "ngl", "extra", "job", "base", "quant", "listed"):
        if k in spec:
            cur[k] = spec[k]
    cur.setdefault("loras", [])
    cur.setdefault("ctx", 8192)
    cur.setdefault("kv", "f16")
    cur.setdefault("listed", True)
    cur["alias"] = _slug(cur.get("name") or cur["id"])
    pid = f"flintbox-engine-{cur['id']}"
    # "listed": shown in Flintbox's model picker. Models from training runs start unlisted – the user adds them by hand.
    if cur["listed"]:
        prov = next((p for p in cfg["providers"] if p["id"] == pid), None)
        if not prov:
            prov = {"id": pid}
            cfg["providers"].append(prov)
        prov.update({"name": f"llama.cpp · {cur.get('name') or cur['alias']}", "type": "openai",
                     "base_url": f"http://127.0.0.1:{cur['port']}/v1", "api_key": "", "models": [cur["alias"]],
                     "context_length": int(cur["ctx"]), "engine": cur["id"]})
    else:
        _drop_provider(cfg, pid)
    config.save(cfg)
    return cur


def _drop_provider(cfg: dict, pid: str):
    cfg["providers"] = [p for p in cfg["providers"] if p["id"] != pid]
    if cfg["active"].get("provider") == pid and cfg["providers"]:
        cfg["active"] = {"provider": cfg["providers"][0]["id"], "model": (cfg["providers"][0].get("models") or [""])[0]}


def remove(eid: str, delete_files: bool = False):
    stop(eid)
    cfg = config.load()
    m = next((x for x in cfg.get("engines", []) if x["id"] == eid), None)
    cfg["engines"] = [x for x in cfg.get("engines", []) if x["id"] != eid]
    _drop_provider(cfg, f"flintbox-engine-{eid}")
    config.save(cfg)
    if delete_files and m:
        for lp in m.get("loras") or []:
            Path(lp["path"]).unlink(missing_ok=True)


# ------------------------------------------------------------------ running
def _args(m: dict) -> list[str]:
    f = find()
    if not f.get("server"):
        raise RuntimeError("llama.cpp (llama-server) not found. Install Ollama, or set the llama.cpp "
                           "folder under Settings › Engine.")
    a = [f["server"], "-m", m["gguf"], "--host", "127.0.0.1", "--port", str(m["port"]), "-c", str(int(m.get("ctx") or 8192)),
         "-np", "1", "--jinja", "-fa", "auto", "-a", m["alias"], "--no-webui"]
    if m.get("ngl") not in (None, "", "auto"):
        a += ["-ngl", str(m["ngl"])]
    else:
        a += ["--fit", "on"]
    if m.get("kv") in ("q8_0", "q4_0"):
        a += ["-ctk", m["kv"], "-ctv", m["kv"]]
    if m.get("ncmoe"):
        a += ["--n-cpu-moe", str(int(m["ncmoe"]))]
    for lo in m.get("loras") or []:
        if lo.get("scale", 1) == 1:
            a += ["--lora", lo["path"]]
        else:
            a += ["--lora-scaled", f"{lo['path']}:{lo['scale']}"]
    if m.get("draft"):
        a += ["-md", m["draft"]]
    if m.get("extra"):
        a += str(m["extra"]).split()
    return a


async def running_map(eids: list[str]) -> dict[str, bool]:
    """Which engine models answer right now – probed in parallel with a short timeout (a closed port on Windows
    otherwise takes ~2 s to refuse)."""
    ms = [m for m in models() if m["id"] in eids]
    res = await asyncio.gather(*(_healthy(m["port"], 0.6) for m in ms))
    return {m["id"]: r for m, r in zip(ms, res)}


async def _healthy(port: int, timeout: float = 2) -> bool:
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.get(f"http://127.0.0.1:{port}/health")
            return r.status_code == 200
    except Exception:  # noqa: BLE001
        return False


def _log_tail(eid: str, n: int = 2500) -> str:
    p = LOGS / f"engine-{eid}.log"
    return p.read_bytes()[-n:].decode("utf-8", "replace") if p.exists() else ""


async def ensure(eid: str, timeout: float = 240) -> dict:
    """Make sure the engine model answers on its port (start it if needed)."""
    m = get(eid)
    if not m:
        raise RuntimeError("Unknown engine model")
    lock = _locks.setdefault(eid, asyncio.Lock())
    async with lock:
        if await _healthy(m["port"]):
            return {"running": True, "port": m["port"], "started": False}
        p = PROCS.get(eid)
        if not p or p.poll() is not None:
            if not Path(m["gguf"]).exists():
                raise RuntimeError(f"The model file does not exist: {m['gguf']}")
            LOGS.mkdir(parents=True, exist_ok=True)
            fh = open(LOGS / f"engine-{eid}.log", "wb")
            fh.write(("$ " + " ".join(_args(m)) + "\n").encode())
            fh.flush()
            p = subprocess.Popen(_args(m), stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env(),
                                 creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
            PROCS[eid] = p
        end = time.time() + timeout
        while time.time() < end:
            if p.poll() is not None:
                raise RuntimeError("llama-server exited:\n" + _log_tail(eid, 1500))
            if await _healthy(m["port"]):
                return {"running": True, "port": m["port"], "started": True}
            await asyncio.sleep(0.5)
        raise RuntimeError("llama-server did not start in time:\n" + _log_tail(eid, 1500))


def stop(eid: str):
    p = PROCS.pop(eid, None)
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()


async def status() -> list[dict]:
    out = []
    for m in models():
        p = PROCS.get(m["id"])
        out.append({**m, "running": await _healthy(m["port"]), "ours": bool(p and p.poll() is None),
                    "size_gb": round(Path(m["gguf"]).stat().st_size / 1e9, 2) if Path(m.get("gguf", "")).exists() else None})
    return out


def shutdown():
    for eid in list(PROCS):
        stop(eid)


# ------------------------------------------------------------------ export of a training (base GGUF + LoRA GGUF)
QUANTS = ["Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0", "F16"]


def base_gguf_dir() -> Path:
    """Shared base-model GGUFs: next to the trained models when a training folder is set (they are big), else ~/.flintbox."""
    from .train import output_root
    root = output_root()
    return Path(root).expanduser() / "base-models" if root else GGUF_DIR


def base_gguf_path(base: str, quant: str) -> Path:
    name = f"{_slug(base.replace('/', '__').replace(':', ''))[-80:]}-{quant}.gguf"
    old = GGUF_DIR / name
    return old if old.exists() else base_gguf_dir() / name


def deploy_gguf(jid: str, ctx: int = 8192) -> dict:
    """A training run's standalone GGUF (base + LoRA merged) as an engine model – not listed in Flintbox's picker."""
    from .train import job_cfg
    cfg = job_cfg(jid)
    if not cfg.get("gguf") or not Path(cfg["gguf"]).exists():
        raise RuntimeError("This run has no GGUF yet – export it first")
    cur = next((m for m in models() if m.get("job") == jid and not m.get("loras")), None)
    return upsert({"id": cur["id"] if cur else None, "name": cfg.get("name") or jid, "gguf": cfg["gguf"], "job": jid,
                   "base": cfg.get("base_model"), "quant": cfg.get("gguf_quant"), "ctx": cur["ctx"] if cur else ctx,
                   "listed": cur.get("listed", False) if cur else False})


def start_export(jid: str, quant: str = "Q6_K", name: str = "", ctx: int = 8192):
    """Training -> llama.cpp: base model GGUF (shared by every training on that base, quantized) + the LoRA adapter as
    GGUF, then an engine model (not listed in Flintbox's picker). Runs as a job (log, stop) next to the trainings."""
    from . import train
    from .train import JOBS, JOBS_LIVE, Job, _converter_setup, converter_dir, env_python
    meta = train.job_info(jid)
    cfg = meta["cfg"]
    adapter = train.job_out(jid, cfg) / "adapter"
    if not adapter.exists():
        raise RuntimeError("This training run has no LoRA adapter")
    if not env_python().exists():
        raise RuntimeError("Conversion needs the training environment")
    f = find()
    quant = quant.upper()
    if quant not in QUANTS:
        quant = "Q6_K"
    if quant not in ("F16", "Q8_0") and not f.get("quantize"):
        quant = "Q8_0"  # no llama-quantize: the converter can still write q8_0 directly
    base = cfg["base_model"]
    name = name or cfg.get("name") or jid
    setup = _converter_setup()  # raises early if git is missing
    job = Job("engine", {"name": f"llama.cpp: {name}", "source": jid, "quant": quant, "base_model": base})
    JOBS_LIVE[job.id] = job
    out_base = base_gguf_path(base, quant)
    out_lora = train.job_out(jid, cfg) / "adapter-lora.gguf"

    async def run():
        py = str(env_python())
        uv = shutil.which("uv")
        cmds = list(setup)
        if uv:
            cmds.append([uv, "pip", "install", "--quiet", "--python", py, "numpy", "pyyaml", "tqdm", "sentencepiece", "protobuf"])
        # the base model's local files (HF cache or folder) – the converters need them
        base_dir = JOBS / jid / "base_path.txt"
        cmds.append([py, "-c", "import sys,os;from huggingface_hub import snapshot_download as s;b=sys.argv[1];"
                     "p=b if os.path.isdir(b) else s(b, allow_patterns=['*.json','*.safetensors','*.model','*.txt','*.tiktoken','*.py']);"
                     "open(sys.argv[2],'w',encoding='utf-8').write(p)", base, str(base_dir)])
        await job.run_cmds(cmds)
        if job.status != "done":
            return
        base_local = base_dir.read_text(encoding="utf-8").strip()
        conv = converter_dir()
        steps = []
        out_base.parent.mkdir(parents=True, exist_ok=True)
        if not out_base.exists():
            if quant in ("F16", "Q8_0"):
                steps.append([py, str(conv / "convert_hf_to_gguf.py"), base_local, "--outfile", str(out_base),
                              "--outtype", quant.lower()])
            else:
                f16 = out_base.with_name(out_base.stem.rsplit("-", 1)[0] + "-F16.gguf")
                if not f16.exists():
                    steps.append([py, str(conv / "convert_hf_to_gguf.py"), base_local, "--outfile", str(f16), "--outtype", "f16"])
                steps.append([f["quantize"], str(f16), str(out_base), quant])
        if not out_lora.exists():
            steps.append([py, str(conv / "convert_lora_to_gguf.py"), str(adapter), "--base", base_local,
                          "--outfile", str(out_lora), "--outtype", "f16"])
        job.status = "running"
        await job.run_cmds(steps)
        tmp16 = out_base.with_name(out_base.stem.rsplit("-", 1)[0] + "-F16.gguf")
        if quant != "F16" and out_base.exists() and tmp16.exists():
            tmp16.unlink(missing_ok=True)  # the f16 intermediate is as big as the original model
        if job.status != "done":
            return
        cur = next((x for x in models() if x.get("job") == jid and x.get("loras")), None)
        m = upsert({"id": cur["id"] if cur else None, "name": f"{name} (base + LoRA)", "gguf": str(out_base),
                    "loras": [{"path": str(out_lora), "scale": 1, "job": jid}], "ctx": ctx, "job": jid,
                    "base": base, "quant": quant, "listed": cur.get("listed", False) if cur else False})
        train.save_job_cfg(jid, engine_id=m["id"])
        job.cfg["engine_id"] = m["id"]
        job.save()

    job.task = asyncio.create_task(run())
    return job


def add_gguf(path: str, name: str = "", ctx: int = 8192, draft: str = "", ncmoe: int = 0, kv: str = "f16") -> dict:
    """Any GGUF file (downloaded from the hub, …) as an engine model."""
    p = Path(path)
    if not p.exists() or p.suffix.lower() != ".gguf":
        raise RuntimeError("Give an existing .gguf file")
    p = Path(re.sub(r"-\d{5}-of-(\d{5})\.gguf$", r"-00001-of-\1.gguf", str(p))) if re.search(r"-\d{5}-of-\d{5}\.gguf$", p.name) else p
    return upsert({"name": name or p.stem, "gguf": str(p), "ctx": ctx, "draft": draft, "ncmoe": ncmoe, "kv": kv})
