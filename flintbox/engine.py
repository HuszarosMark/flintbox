"""Flintbox engine: runs GGUF models (and LoRA adapters) with llama.cpp's llama-server, managed by Flintbox.

Why not only Ollama: llama-server can load a LoRA adapter on top of a shared base GGUF (no merged copy per training,
switchable / scalable), supports speculative decoding with a draft model, MoE expert offload (--n-cpu-moe),
quantized KV cache and fits itself to the GPU (--fit). Ollama remains available as an export target.

The llama-server binary is looked up in: the folder set in Settings, the versions fetched by llamacpp.py, PATH, ~/.flintbox/tools/llama.cpp-bin, and the
llama-server that ships inside Ollama (lib/ollama, with its CUDA backend in cuda_v12 / cuda_v13).

Each engine model has a fixed port; any Flintbox program that needs it (chat in Flintbox, tests in Model Builder) starts
it on demand (ensure) and it stops with that program, or after it has been idle for a while (engine.idle_unload_min).

Memory: with the default "auto" memory mode the switches that decide where the model lives (GPU layers, MoE experts in
RAM, KV cache type, expert cache, prompt cache) come from flintbox/memplan.py, which reads the GGUF header and the
card's real free VRAM. After the start the free VRAM is checked again; a start that left the card too full (Windows
would then page VRAM to system RAM) or ran out of memory is retried with a bigger reserve, and finally with
llama.cpp's own --fit. Other Flintbox engine models that are idle are stopped when the new one needs their VRAM.

Every engine port takes an API key (kept in the config, passed to llama-server in its environment), so other
programs and users on the computer cannot use the model or its slot endpoints.

Models of kind "polystrata" (flintbox/polystrata.py) run with PolyStrata's server instead: the same start on demand, idle
stop, eviction and key, but PolyStrata places the model in memory itself.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path

import httpx

from . import config, memplan
from .config import DATA_DIR

log = logging.getLogger("flintbox.engine")
IS_WIN = os.name == "nt"
EXE = ".exe" if IS_WIN else ""
GGUF_DIR = DATA_DIR / "models" / "gguf"
LOGS = DATA_DIR / "logs"
BIN_DIR = DATA_DIR / "tools" / "llama.cpp-bin"
PORT_BASE = 8190

_found: dict = {}
_finding = threading.Lock()
PROCS: dict[str, subprocess.Popen] = {}
_locks: dict[str, asyncio.Lock] = {}
LAST_USED: dict[str, float] = {}  # engine id -> last request (for idle unload and for choosing what to evict)
PLANS: dict[str, dict] = {}  # engine id -> the memory plan of the running process
NO_MTP: set[str] = set()  # engine ids whose llama-server did not start with drafting: planned without it
POLY_TIMEOUT = 600  # PolyStrata's first start of a big model takes minutes
ROOM: dict[str, int] = {}  # engine id -> smaller VRAM reserve (MiB) of the running PolyStrata, after it ran out beside other programs
ROOM_MIB = 512  # PolyStrata refuses a longer context when less than half its reserve would stay free
FREED = {"t": 0.0}  # when a model that held VRAM was last stopped: the driver gives the memory back a moment later
CPU_CHECK: dict[str, float] = {}  # engine id -> when a model that runs on the CPU was last checked for a better place
EYES_WORK_MIB = 300  # what reading a picture needs on the card beside the mmproj file itself
MIN_FREE_MIB = 192  # less free VRAM than this after a start: Windows starts paging VRAM to RAM (very slow)


# ------------------------------------------------------------------ finding llama.cpp
def _candidate_dirs() -> list[tuple[Path, str]]:
    out = []
    user = (config.load().get("engine") or {}).get("llama_dir") or ""
    if user:
        out.append((Path(user), "setting"))
    from . import llamacpp
    out += [(d, "Flintbox download") for d in llamacpp.installed()]  # asked for by the user, so before what happens to be there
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


def _flags(server: Path, env: dict) -> list[str]:
    """The long options this llama-server knows (builds differ: Ollama's is older than the bundled one)."""
    try:
        r = subprocess.run([str(server), "--help"], capture_output=True, text=True, timeout=30, env=env,
                           creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
        out = r.stdout + r.stderr
        return sorted(set(re.findall(r"(--[a-z][a-z0-9\-]+)", out)) | ({"draft-mtp"} if "draft-mtp" in out else set()))
    except Exception:  # noqa: BLE001
        return []


def flags() -> set[str]:
    return set(find().get("flags") or [])


def find(force: bool = False) -> dict:
    """Locate a working llama-server (prefer one that sees the GPU)."""
    fresh = lambda: _found and time.time() - _found.get("t", 0) < 600 and (  # noqa: E731
        not _found.get("server") or Path(_found["server"]).exists())  # removed in another Flintbox program meanwhile?
    if not force and fresh():
        return _found
    with _finding:  # one search at a time; nobody sees a half result
        if not force and fresh():
            return _found
        new = _search()
        _found.clear()
        _found.update(new)
        return _found


def _search() -> dict:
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
    out = dict(best or {"server": "", "devices": [], "source": ""})
    if best:
        try:
            r = subprocess.run([best["server"], "--version"], capture_output=True, text=True, timeout=20,
                               env=_env_for(Path(best["gpu_dir"]) if best["gpu_dir"] else None, Path(best["dir"])),
                               creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
            m = re.search(r"version:\s*(.+)", r.stdout + r.stderr)
            out["version"] = m.group(1).strip() if m else ""
        except Exception:  # noqa: BLE001
            out["version"] = ""
        out["flags"] = _flags(Path(best["server"]), env_for_found(best))
    return {**out, "t": time.time()}


def env_for_found(f: dict) -> dict:
    return _env_for(Path(f["gpu_dir"]) if f.get("gpu_dir") else None, Path(f["dir"]))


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


def is_poly(m: dict) -> bool:
    return m.get("kind") == "polystrata"


def parallel(m: dict) -> int:
    """Requests the model answers at the same time. They share the context and the speed; PolyStrata takes one at a time."""
    return 1 if is_poly(m) else max(1, min(32, int(m.get("parallel") or 1)))


def provider_id(eid: str) -> str:
    return f"flintbox-engine-{eid}"


def connection(p: dict) -> dict:
    """The connection of an engine model with its present address and key: `ensure` may have given it a new port."""
    m = get(p.get("engine") or "")
    return {**p, "base_url": f"http://127.0.0.1:{m['port']}/v1", "api_key": m.get("key") or p.get("api_key") or ""} if m and m.get("port") else p


def upsert(spec: dict) -> dict:
    """Create or update an engine model and its connection (provider) in the shared config."""
    cfg = config.load()
    engines = cfg.setdefault("engines", [])
    cur = next((m for m in engines if m["id"] == spec.get("id")), None)
    if not cur:
        cur = {"id": spec.get("id") or uuid.uuid4().hex[:8], "port": _free_port(), "created": time.time()}
        engines.append(cur)
    for k in ("name", "gguf", "loras", "draft", "mmproj", "ctx", "kv", "ncmoe", "ngl", "extra", "job", "base", "quant", "listed",
              "mem", "idle_min", "kind", "strata", "parallel"):
        if k in spec:
            cur[k] = spec[k]
    if {"mmproj", "extra"} & set(spec):  # whether it sees pictures is asked again
        from .llm import _VISION
        for key in [key for key in _VISION if key[2] == cur["id"]]:
            del _VISION[key]
    cur.setdefault("loras", [])
    cur.setdefault("ctx", 8192)
    cur.setdefault("kv", "auto")
    cur.setdefault("mem", "auto")
    cur.setdefault("listed", True)
    cur.setdefault("key", secrets.token_urlsafe(24))
    cur["alias"] = _slug(cur.get("name") or cur["id"])
    pid = provider_id(cur["id"])
    # "listed": shown in Flintbox's model picker. Models from training runs start unlisted – the user adds them by hand.
    if cur["listed"]:
        prov = next((p for p in cfg["providers"] if p["id"] == pid), None)
        if not prov:
            prov = {"id": pid}
            cfg["providers"].append(prov)
        prov.update({"name": f"{'PolyStrata' if is_poly(cur) else 'llama.cpp'} · {cur.get('name') or cur['alias']}", "type": "openai",
                     "base_url": f"http://127.0.0.1:{cur['port']}/v1", "api_key": cur["key"], "models": [cur["alias"]],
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
    _drop_provider(cfg, provider_id(eid))
    config.save(cfg)
    for end in ("txt", "json"):
        (USED / f"{eid}.{end}").unlink(missing_ok=True)
    if delete_files and m:
        for lp in m.get("loras") or []:
            Path(lp["path"]).unlink(missing_ok=True)


# ------------------------------------------------------------------ running
def _args(m: dict, plan: dict | None = None) -> list[str]:
    f = find()
    if not f.get("server"):
        raise RuntimeError("llama.cpp (llama-server) not found. Get it in Settings › "
                           "Models › Memory and llama.cpp.")
    a = [f["server"], "-m", m["gguf"], "--host", "127.0.0.1", "--port", str(m["port"]),
         "-np", str(parallel(m)), "--jinja", "-fa", "auto", "-a", m["alias"], "--no-webui"]
    if plan:
        a += memplan.args(plan, set(f.get("flags") or []))
    else:
        a += ["-c", str(int(m.get("ctx") or 8192))]
        if m.get("ngl") not in (None, "", "auto"):
            a += ["-ngl", str(m["ngl"])]
        else:
            a += ["--fit", "on"]
            if m.get("_fit_target") and "--fit-target" in (f.get("flags") or []):
                a += ["--fit-target", str(m["_fit_target"])]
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
    if eyes(m):
        a += ["--mmproj", m["mmproj"]]
        if plan and plan["mode"] == "cpu" and "--no-mmproj-offload" in (f.get("flags") or []):
            a += ["--no-mmproj-offload"]  # it would go on the card that has no room for the model
    if parallel(m) > 1 and "--kv-unified" in (f.get("flags") or []):
        a += ["--kv-unified"]  # one memory for all: a long conversation may use the whole context while others are short
    if m.get("extra"):
        a += memplan.flags(m["extra"])
    return a


def eyes(m: dict) -> int:
    """Bytes of the file the model sees pictures with (mmproj); 0: it has none, or the extra flags name another one."""
    if is_poly(m) or not m.get("mmproj") or re.search(r"(^|\s)(--mmproj|-mm)\b", str(m.get("extra") or "")):
        return 0
    try:
        return Path(m["mmproj"]).stat().st_size
    except OSError:
        return 0


def _engine_cfg() -> dict:
    """The engine's settings; an emptied field counts as not set, so its default holds."""
    return {k: v for k, v in (config.load().get("engine") or {}).items() if v is not None}


def auto_mem(m: dict) -> bool:
    """The memory plan decides, unless the user fixed GPU layers or MoE experts by hand."""
    return not is_poly(m) and (m.get("mem") or "auto") == "auto" and m.get("ngl") in (None, "", "auto") and not m.get("ncmoe")


def make_plan(m: dict, extra_reserve: int = 0, own_mib: int = 0) -> dict | None:
    """The memory plan for an engine model, or None when it cannot be made (no NVIDIA card info, unreadable GGUF):
    llama.cpp's own --fit decides then."""
    ec = _engine_cfg()
    try:
        prof = memplan.profile(m["gguf"])
    except Exception as e:  # noqa: BLE001
        log.warning("memory plan: cannot read %s (%s: %s)", m.get("gguf"), type(e).__name__, e)
        _note(m["id"], f"no memory plan ({type(e).__name__}: {e}): llama.cpp decides where the model goes, which can be much slower")
        return None
    cards = memplan.gpus(0)
    f = find()
    on_gpu = bool(f.get("devices"))
    if on_gpu and not cards:
        return None  # an AMD / Intel card: no driver figure to plan with
    if on_gpu and len(cards) > 1:  # the plan knows one card only; llama.cpp spreads the model over all of them
        _note(m["id"], f"{len(cards)} graphics cards: llama.cpp divides the model between them")
        return None
    gpu = cards[0] if (cards and on_gpu) else None
    reserve = ec.get("vram_reserve_mib")
    if gpu:
        reserve = (int(reserve) if reserve not in (None, "") else (512 if gpu.get("display", True) else 256)) + extra_reserve
    fl = set(f.get("flags") or [])
    lora_bytes = sum(Path(lo["path"]).stat().st_size for lo in (m.get("loras") or []) if Path(lo["path"]).exists())
    draft_bytes = Path(m["draft"]).stat().st_size if m.get("draft") and Path(m["draft"]).exists() else 0
    if gpu and (lora_bytes or draft_bytes):  # adapters and a draft model sit on the card too
        reserve += int((lora_bytes + draft_bytes * 1.3) / memplan.MiB)
    if gpu and eyes(m):
        reserve += int(eyes(m) / memplan.MiB) + EYES_WORK_MIB
    extra = str(m.get("extra") or "").lower()
    # measured with CUDA only: with the Vulkan build the expert cache is slower than none
    cuda = any(str(d).startswith("CUDA") for d in f.get("devices") or [])
    cache = cuda and "--moe-cache-mib" in fl and bool(ec.get("moe_cache", True)) and "--moe-cache" not in extra
    own_draft = bool(m.get("draft") or m.get("loras") or "--spec-type" in extra or eyes(m))  # drafting beside pictures is untested
    if gpu and prof.get("mtp") and "mtp" in extra:
        reserve += prof["mtp"] // memplan.MiB  # the user drafts with the model's own prediction layers
    def plan(more: int = 0) -> dict:
        return memplan.plan(prof, int(m.get("ctx") or 8192), gpu=gpu, ram_avail=memplan.ram()["available"],
                            kv=m.get("kv") or "auto", reserve_mib=reserve, ram_keep_gib=float(ec.get("ram_keep_gib", 4)),
                            own_mib=own_mib, moe_cache=cache, cache_ram="--cache-ram" in fl,
                            moe_share="--moe-cache-cpu-share" in fl,
                            mtp="draft-mtp" in fl and ec.get("mtp", True) and not own_draft and m["id"] not in NO_MTP, more_mib=more)
    p, more = plan(), 0
    for _ in range(3):  # more work memory can change the plan, and that what it needs
        need = _need_mib(m["gguf"], p)
        short = need - (p.get("plain_mib") or p["gpu"]["total_mib"]) if need else 0
        if short <= 32:
            break
        more += short
        p = plan(more)
    p["model"] = {k: prof[k] for k in ("arch", "n_layer", "moe", "n_experts", "ctx_train", "file_bytes")}
    return p


_needs: dict[tuple, int] = {}


def _need_mib(gguf: str, p: dict) -> int:
    """What llama.cpp itself says it will take on the card for this plan, without the expert cache; 0 when it cannot be
    asked. Its llama-fit-params reads only the header (under a second). An estimate is not enough: for a prompt the experts
    in RAM are copied to the card too, 1.1 instead of 0.3 GB of work memory for a 24 GB file, and a card that is only a
    little too full makes Windows move memory to RAM and the model read ten times slower."""
    f = find()
    exe = Path(f.get("server") or "").with_name(f"llama-fit-params{EXE}")
    if p["mode"] == "cpu" or not p.get("gpu_name") or not f.get("server") or not exe.exists():
        return 0
    a = ["-c", str(p["ctx"]), "-ngl", "999" if p["ngl"] == "all" else str(p["ngl"]), "--n-cpu-moe", str(p["ncmoe"]),
         "-ctk", p["kv"], "-ctv", p["kv"], "-fa", "on"]
    try:
        key = (str(exe), gguf, Path(gguf).stat().st_mtime, *a)
        if key not in _needs:
            r = subprocess.run([str(exe), "-m", gguf, *a, "--fit", "off", "--fit-print", "on"], capture_output=True, text=True,
                               errors="replace", timeout=20, env=env(), creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
            found = re.search(r"^(?:CUDA|Vulkan)\d+ (\d+) (\d+) (\d+)", r.stdout, re.M)
            if not found:
                log.warning("llama-fit-params gave no figures for the card (exit code %s)", getattr(r, "returncode", "?"))
            _needs[key] = sum(map(int, found.groups())) if found else 0
        return _needs[key]
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("llama-fit-params: %s", e)
        return 0


async def _settle():
    """After a model was stopped, wait until the driver has given its VRAM back: a plan made too early sees a full card
    and puts the next model on the CPU."""
    if time.time() - FREED["t"] > 10:
        return
    last, calm = -1, 0
    for _ in range(12):
        await asyncio.sleep(0.4)
        cards = await asyncio.to_thread(memplan.gpus, 0)
        if not cards:
            break
        free = sum(c["free_mib"] for c in cards)
        calm = calm + 1 if last >= 0 and free - last < 64 else 0
        if calm >= 2:
            break
        last = free
    FREED["t"] = 0.0


def evictable(eid: str) -> list[str]:
    """Other models of this program that a start of `eid` may stop, least recently used first."""
    if not _engine_cfg().get("evict", True):
        return []
    from . import serve
    return sorted((e for e in PROCS if e != eid and PROCS[e].poll() is None and e not in serve.kept() and not _in_use(e)
                   and (PLANS.get(e) or {}).get("mode") != "cpu"),  # on the CPU it holds no graphics memory
                  key=last_used)


def _in_use(eid: str) -> bool:
    """Somebody waits for this model: it is being started or stopped, or a request was let through a moment ago and is on its way."""
    lock = _locks.get(eid)
    return bool(lock and lock.locked()) or time.time() - last_used(eid) < 3


async def _say_full(p: dict, own_mib: int = 0) -> dict:
    """Put into the plan's notes which other programs hold the card, when that is why the model does not fit."""
    if p.get("gpu_name") and p["mode"] != "gpu" and (cards := await asyncio.to_thread(memplan.gpus, 5)):
        if note := await asyncio.to_thread(memplan.full_note, p, cards[0], own_mib):
            p["notes"].append(note)
    return p


async def preview(m: dict) -> dict | None:
    """The plan if the model started now: with the VRAM it holds itself, and that of idle models which would be stopped for it."""
    own = memplan.held_mib(PLANS.get(m["id"])) if m["id"] in PROCS else 0
    p = await asyncio.to_thread(make_plan, m, 0, own)
    if not p or p["mode"] == "gpu" or not p.get("gpu_name"):
        return p
    others = [e for e in evictable(m["id"]) if not await _busy(e)]
    if not others:
        return await _say_full(p, own)
    names = ", ".join((get(e) or {}).get("name") or e for e in others)
    own += sum(memplan.held_mib(PLANS.get(e)) for e in others)
    p = await asyncio.to_thread(make_plan, m, 0, own) or p
    p["notes"].append(f"{names} will be stopped first to make room.")
    if any(not PLANS.get(e) for e in others):  # PolyStrata and manual memory: no plan says how much they hold
        p["notes"].append("How much memory that gives back is not known before, so the model can get more than shown here.")
        return p
    return await _say_full(p, own)


async def _better_place(m: dict) -> bool:
    """A model that had to start on the CPU because the card was full: is there room on the card now? Asked once a minute."""
    p = PLANS.get(m["id"]) or {}
    if p.get("mode") != "cpu" or not p.get("gpu_name") or m["id"] not in PROCS or time.time() - CPU_CHECK.get(m["id"], 0) < 60:
        return False
    CPU_CHECK[m["id"]] = time.time()
    cards = await asyncio.to_thread(memplan.gpus, 0)
    if not cards or cards[0]["free_mib"] < p.get("free_mib", 0) + 1024 or await _busy(m["id"]):
        return False
    new = await asyncio.to_thread(make_plan, m)
    return bool(new and new["mode"] != "cpu")


async def running_map(eids: list[str]) -> dict[str, bool]:
    """Which engine models answer right now, probed in parallel."""
    ms = [m for m in models() if m["id"] in eids]
    res = await asyncio.gather(*(_healthy(m["port"], 0.6) for m in ms))
    return {m["id"]: r for m, r in zip(ms, res)}


async def _healthy(port: int, timeout: float = 2) -> bool:
    """A closed port on Windows takes 2 s to refuse, an open one on this computer accepts at once: so the connection gets
    little time and the answer more. No proxy and no certificates (loading them blocks for 0.2 s)."""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=0.3), verify=False, trust_env=False) as c:
            r = await c.get(f"http://127.0.0.1:{port}/health")
            return r.status_code == 200
    except Exception:  # noqa: BLE001
        return False


def _log_tail(eid: str, n: int = 2500) -> str:
    p = LOGS / f"engine-{eid}.log"
    try:
        with open(p, "rb") as fh:
            fh.seek(max(0, fh.seek(0, os.SEEK_END) - n))
            return fh.read().decode("utf-8", "replace")
    except FileNotFoundError:
        return ""


def touch(eid: str):
    LAST_USED[eid] = time.time()
    with contextlib.suppress(OSError):  # for the program that started the model, when this is another one
        USED.mkdir(parents=True, exist_ok=True)
        (USED / f"{eid}.txt").write_text(str(os.getpid()), encoding="utf-8")


USED = config.DATA_DIR / "run"


def last_used(eid: str, default: float = 0) -> float:
    """The last request to this model, from whichever Flintbox program."""
    mine = LAST_USED.get(eid, default)
    with contextlib.suppress(OSError):
        f = USED / f"{eid}.txt"
        if f.read_text(encoding="utf-8") != str(os.getpid()):
            return max(mine, f.stat().st_mtime)
    return mine


def _born(pid: int) -> int:
    """When this process began, 0 when it does not run. A number of a process alone says little: it is used again."""
    if not IS_WIN:
        try:
            stat = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
            return 0 if stat[0] == "Z" else int(stat[19])
        except (OSError, ValueError, IndexError):
            return 0
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return 0
    h, code, t = wintypes.HANDLE(h), wintypes.DWORD(), [wintypes.FILETIME() for _ in range(4)]
    try:
        if not k.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259 or not k.GetProcessTimes(h, *map(ctypes.byref, t)):  # 259: it runs
            return 0
        return t[0].dwHighDateTime << 32 | t[0].dwLowDateTime
    finally:
        k.CloseHandle(h)


class Elsewhere(RuntimeError):
    """Another Flintbox program has just started this model; its server does not answer yet."""


def _elsewhere(m: dict) -> bool:
    """Does the server of this model run that another Flintbox program has started, on the present port?"""
    try:
        r = json.loads((USED / f"{m['id']}.json").read_text(encoding="utf-8"))
        return r["by"] != os.getpid() and r["port"] == m["port"] and bool(r["by_born"] and r["born"]) \
            and _born(r["by"]) == r["by_born"] and _born(r["pid"]) == r["born"]
    except (OSError, ValueError, KeyError, TypeError):  # none, or one of an older version
        return False


def _remember(eid: str, pid: int, port: int = 0):
    """Which program started this model's server: when it is killed, the server may go on without anybody."""
    with contextlib.suppress(OSError):
        USED.mkdir(parents=True, exist_ok=True)
        (USED / f"{eid}.json").write_text(json.dumps({"by": os.getpid(), "by_born": _born(os.getpid()), "pid": pid, "born": _born(pid), "port": port}), encoding="utf-8")


def end_left(eid: str) -> bool:
    """End the model's server when the Flintbox that started it does not run any more. False: there is none, or it has its program."""
    f = USED / f"{eid}.json"
    try:
        r = {k: int(v) for k, v in json.loads(f.read_text(encoding="utf-8")).items()}
        if not r["by_born"] or not r["born"] or _born(r["by"]) == r["by_born"] or _born(r["pid"]) != r["born"]:
            return False
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    log.warning("engine %s: its program is gone, ending its server (process %s)", eid, r["pid"])
    if IS_WIN:
        subprocess.run(["taskkill", "/PID", str(r["pid"]), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            own = os.getpgid(r["pid"]) == r["pid"]  # PolyStrata is a session of its own, with its engine in it
            (os.killpg if own else os.kill)(r["pid"], signal.SIGTERM)
    end = time.monotonic() + 10
    while _born(r["pid"]) == r["born"]:
        if time.monotonic() > end:
            return False
        time.sleep(0.1)
    f.unlink(missing_ok=True)
    return True


def _start(m: dict, plan: dict | None):
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / f"engine-{m['id']}.log"
    if path.exists() and path.stat().st_size > 5 << 20:  # the one before is kept
        with contextlib.suppress(OSError):
            path.replace(path.with_suffix(".old.log"))
    fh = open(path, "ab")
    cwd = None
    if is_poly(m):
        from . import polystrata
        a, cwd = polystrata.command(m)
        e = polystrata.environment()
        e["STRATA_API_KEY"] = m["key"]
    else:
        a = _args(m, plan)
        e = env()
        e["LLAMA_API_KEY"] = m.get("key") or ""  # not on the command line, where other programs could read it
        if not e["LLAMA_API_KEY"]:
            e.pop("LLAMA_API_KEY")
    with config._alone("engine-start.lock"):  # two programs at the same moment would load it twice, and Windows lets both use the port
        if not m.get("_waited") and _elsewhere(m):
            fh.close()
            raise Elsewhere("Another Flintbox program is starting this model")
        fh.write(("\n$ " + " ".join(a) + "\n").encode())
        if plan:
            fh.write(("flintbox " + memplan.describe(plan) + "\n").encode())
            for n in plan.get("notes") or []:
                fh.write(("flintbox note: " + n + "\n").encode())
        fh.flush()
        p = subprocess.Popen(a, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=e, cwd=cwd,
                             start_new_session=is_poly(m) and not IS_WIN,
                             creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
        _remember(m["id"], p.pid, m["port"])
    p.poly = is_poly(m)  # how to end it, also when its entry is gone by then
    PROCS[m["id"]] = p
    PLANS[m["id"]] = plan or {}
    return p


OOM_RE = re.compile(r"out of memory|failed to allocate|cudaMalloc failed|unable to allocate|ErrorOutOfDeviceMemory|"
                    r"not enough memory", re.I)


TOO_OLD_RE = re.compile(r"unknown (?:model architecture|pre-tokenizer type): '([^']+)'|unknown (?:projector|tensor) type:? (\S+)", re.I)


async def _evict_for(m: dict, need_mib: int, together: bool = False) -> list[str]:
    """Stop idle Flintbox engine models (least recently used first) until `need_mib` of VRAM is free, on the first card or on all
    cards `together`."""
    stopped = []
    for eid in evictable(m["id"]):
        cards = await asyncio.to_thread(memplan.gpus, 0)
        if not cards or (sum(c["free_mib"] for c in cards) if together else cards[0]["free_mib"]) >= need_mib:
            break
        if await _busy(eid) or _in_use(eid):
            continue
        await asyncio.to_thread(stop, eid)
        stopped.append(eid)
        await _settle()  # the driver gives the memory back within a moment
    return stopped


_hangs: set[str] = set()  # models that did not answer the last question


async def _busy(eid: str) -> bool:
    """Is the engine model answering a request right now (llama-server's /slots)?"""
    m = get(eid)
    if not m:
        return False
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(2, connect=0.3), verify=False, trust_env=False) as c:
            r = await c.get(f"http://127.0.0.1:{m['port']}/slots",
                            headers={"Authorization": f"Bearer {m['key']}"} if m.get("key") else {})
            _hangs.discard(eid)
            return r.status_code == 503 or r.status_code == 200 and any(s.get("is_processing") for s in r.json())
    except httpx.ReadTimeout:
        _hangs.add(eid)
        # it answers between two parts of a long prompt; only after half an hour it counts as hanging
        return time.time() - last_used(eid, time.time()) < 1800
    except Exception:  # noqa: BLE001
        return False


async def _stranger(m: dict) -> bool:
    """Something answers on the model's port, but it does not know the model's key: another Windows account's model, or another
    program. It must not get the conversations."""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5, connect=0.3), verify=False, trust_env=False) as c:
            r = await c.get(f"http://127.0.0.1:{m['port']}/v1/models", headers={"Authorization": f"Bearer {m.get('key') or ''}"})
            return r.status_code in (401, 403, 404) or r.status_code == 200 and not isinstance(r.json(), dict)
    except httpx.TimeoutException:
        return False  # busy
    except Exception:  # noqa: BLE001
        return True


async def _loading(port: int) -> bool:
    """A model server that is loading (503) - when it is not ours, another Flintbox program's."""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(2, connect=0.3), verify=False, trust_env=False) as c:
            return (await c.get(f"http://127.0.0.1:{port}/health")).status_code == 503
    except Exception:  # noqa: BLE001
        return False


async def _others(m: dict, timeout: float) -> bool:
    """Does another Flintbox program run this model on its port, now or in a moment?"""
    end = time.time() + timeout
    while time.time() < end and await _loading(m["port"]):
        await asyncio.sleep(0.5)
    return await _healthy(m["port"]) and not await _stranger(m)


async def _taken(m: dict) -> bool:
    """Does something else hold the model's port, whatever it answers, or does Windows keep the port for itself?"""
    for _ in range(8):  # the port of a server that has just ended is free a moment later
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", m["port"]))
                return False
            except OSError:
                await asyncio.sleep(0.25)
    return not _elsewhere(m)


def _new_port(m: dict) -> dict:
    cfg = config.load()
    e = next(e for e in cfg["engines"] if e["id"] == m["id"])
    e["port"] = _free_port()
    config.save(cfg)
    return upsert({"id": m["id"]})  # its connection follows


def starts(eid: str) -> int:
    """Changes with every stop: what was asked of the model's server before is no longer true."""
    return _stops.get(eid, 0)


def _this_start(eid: str) -> str:
    """The log since the last start; what an earlier one wrote says nothing about this one."""
    return _log_tail(eid, 60000).rpartition("\n$ ")[2][-6000:]


async def ensure(eid: str, timeout: float = 240) -> dict:
    """Make sure the engine model answers on its port (start it if needed)."""
    stops = _stops.get(eid, 0)
    try:
        return await _ensure(eid, timeout)
    except Elsewhere:
        end = time.time() + timeout
        while (m := get(eid)) and time.time() < end and _stops.get(eid, 0) == stops and _elsewhere(m) and not await _healthy(m["port"]):
            await asyncio.sleep(0.5)
        if _stops.get(eid, 0) != stops:
            raise RuntimeError("The model was stopped while it was loading") from None
        return await _ensure(eid, timeout, waited=True)  # it answers now, or that start failed and it is our turn


async def _ensure(eid: str, timeout: float, waited: bool = False) -> dict:
    m = get(eid)
    if not m:
        raise RuntimeError("Unknown engine model")
    if not m.get("key"):  # engine models made before API keys: give them one
        m = upsert({"id": eid})
    if waited:
        m = {**m, "_waited": True}
    touch(eid)
    lock = _locks.setdefault(eid, asyncio.Lock())
    async with lock:
        stops = _stops.get(eid, 0)

        def go_on():
            """Stop, Delete and new settings also count while the start is still planned, when there is no process to end."""
            if _stops.get(eid, 0) != stops:
                raise RuntimeError("The model was stopped while it was loading")

        async def end():
            nonlocal stops
            stops += 1  # this one is part of the start
            await asyncio.to_thread(stop, eid)
        ours = eid in PROCS and PROCS[eid].poll() is None
        if not ours and await _loading(m["port"]):  # another Flintbox program is starting it
            limit = time.time() + timeout
            while time.time() < limit and await _loading(m["port"]):
                await asyncio.sleep(0.5)
        if not ours and await _healthy(m["port"]) and await _stranger(m):
            _note(eid, f"port {m['port']} is used by another program: the model gets a new one")
            m = _new_port(m)
        if await _healthy(m["port"]):
            if not await _better_place(m):
                return {"running": True, "port": m["port"], "started": False, "plan": PLANS.get(eid) or None}
            _note(eid, "there is room on the graphics card again: moving the model from the CPU to it")
            await end()
        p = PROCS.get(eid)
        if p and p.poll() is None:  # started, still loading
            return await _wait_up(m, p, max(timeout, POLY_TIMEOUT) if is_poly(m) else timeout, PLANS.get(eid))
        if not Path(m["gguf"]).exists():
            raise RuntimeError(f"The model file does not exist: {m['gguf']}")
        if m.get("mmproj") and not is_poly(m) and not Path(m["mmproj"]).exists():
            _note(eid, f"the file for pictures does not exist, the model starts without it: {m['mmproj']}")
        if await _taken(m) and not await _healthy(m["port"]) and not await _loading(m["port"]):
            _note(eid, f"port {m['port']} is not free: the model gets a new one")
            m = {**_new_port(m), **({"_waited": True} if waited else {})}
        go_on()
        if is_poly(m):
            return await _ensure_poly(m, go_on, end)
        auto = auto_mem(m)
        extra, last_err = 0, ""
        attempts = [("plan", 0), ("plan", 1024), ("fit", 0)] if auto else [("fit", 0)]
        while attempts:
            kind, add = attempts.pop(0)
            plan = None
            await _settle()
            if kind == "plan":
                plan = await asyncio.to_thread(make_plan, m, extra + add)
                if plan is None:
                    continue
                if plan["mode"] != "gpu" and plan.get("gpu") is not None and plan.get("free_mib") is not None:
                    # a better plan may exist once other idle Flintbox models give their VRAM back
                    if await _evict_for(m, plan["need_full_mib"]):
                        await _settle()
                        plan = await asyncio.to_thread(make_plan, m, extra + add)
                await _say_full(plan)
            elif auto:
                if len(cards := await asyncio.to_thread(memplan.gpus, 0)) > 1:  # llama.cpp divides it between them, into what is free
                    need = sum(x.stat().st_size for x in memplan.shards(m["gguf"]) if x.exists()) / memplan.MiB * 1.15 + 1024 * len(cards)
                    if await _evict_for(m, int(need), together=True):
                        await _settle()
                m = {**m, "_fit_target": 1024 + extra + (int(eyes(m) / memplan.MiB) + EYES_WORK_MIB if eyes(m) else 0)}
            go_on()
            p = _start(m, plan)
            try:
                r = await _wait_up(m, p, timeout, plan)
            except RuntimeError as e:
                last_err = str(e)
                if PROCS.get(eid) is not p:  # stopped, changed or deleted by the user meanwhile
                    raise RuntimeError("The model was stopped while it was loading") from None
                if p.poll() is not None and await _others(m, timeout):  # another Flintbox program was faster: its model is as good
                    PROCS.pop(eid, None)
                    PLANS.pop(eid, None)
                    return {"running": True, "port": m["port"], "started": False, "plan": None}
                oom = OOM_RE.search(_this_start(eid))
                if plan and plan.get("mtp") and p.poll() is not None and not oom:
                    _note(eid, "llama-server could not draft with this model's prediction layer: starting without it")
                    NO_MTP.add(eid)
                    attempts.insert(0, (kind, add))
                    continue
                if oom and kind != "fit":
                    await end()
                    FREED["t"] = time.time()
                    extra += 1024
                    continue
                raise
            if plan and plan.get("gpu") and plan["mode"] != "cpu":  # on the CPU it takes none of the card
                await asyncio.sleep(1.0)
                cards = await asyncio.to_thread(memplan.gpus, 0)
                if cards and cards[0]["free_mib"] < MIN_FREE_MIB and kind != "fit":
                    short = MIN_FREE_MIB - cards[0]["free_mib"] + 256
                    _note(eid, f"only {cards[0]['free_mib']} MiB of VRAM left after the start: restarting with "
                               f"{short} MiB more reserve")
                    await end()
                    extra += short
                    continue
                r["free_mib_after"] = cards[0]["free_mib"] if cards else None
            return r
        raise RuntimeError(last_err or "llama-server could not be started")


async def _ensure_poly(m: dict, go_on=lambda: None, end=None) -> dict:
    """PolyStrata fills the card with the model's experts by itself, so other idle models give theirs back first."""
    from . import polystrata
    if not Path(m["strata"]).exists():
        raise RuntimeError(f"The PolyStrata installation of this model is gone: {m['strata']}")
    if other := await polystrata.running_elsewhere():
        raise RuntimeError(f"PolyStrata already runs outside Flintbox ({other[1]}, port {other[0]}) and holds the graphics "
                           "memory. Close its window first, or use its own connection.")
    cards = await asyncio.to_thread(memplan.gpus, 0)
    if cards:
        await _evict_for(m, cards[0]["total_mib"])
        await _settle()
    go_on()
    if m["id"] in ROOM:  # for this start only, and no larger reserve even if the engine caps itself: that is what failed
        return await _wait_up(m, _start({**m, "extra": polystrata.with_reserve(m, ROOM[m["id"]])}, None), POLY_TIMEOUT, None)
    for last in (False, False, True):
        lg = polystrata.engine_log(m)
        size = lg.stat().st_size if lg and lg.exists() else 0
        go_on()
        r = await _wait_up(m, _start(m, None), POLY_TIMEOUT, None)
        if last or not polystrata.capped(lg, size):
            return r
        m = upsert({"id": m["id"], "extra": polystrata.more_reserve(m)})
        _note(m["id"], f"the engine limited its own graphics memory by mistake: starting again with {m['extra']}")
        await (end() if end else asyncio.to_thread(stop, m["id"]))
        await asyncio.sleep(1)


async def make_room(eid: str, proc: subprocess.Popen | None) -> bool:
    """A PolyStrata model (`proc`, when the request began) had no VRAM left for the conversation: start it again with a
    smaller reserve. True when the request is worth repeating. The setting itself stays: the next start is a normal one."""
    from . import polystrata
    m = get(eid)
    if not m or not is_poly(m) or proc is None:  # another Flintbox program's process is not ours to stop
        return False
    async with _locks.setdefault(eid, asyncio.Lock()):
        if PROCS.get(eid) is not proc:  # another request has already started it again
            return eid in ROOM
        if eid in ROOM or polystrata.reserve(m) <= ROOM_MIB:
            return False
        for _ in range(4):  # the failed request may still be on its way out
            if not await _busy(eid):
                break
            await asyncio.sleep(0.5)
        else:
            return False  # it is answering someone else
        _note(eid, f"no graphics memory left for the conversation: starting again with a reserve of {ROOM_MIB} MiB")
        await asyncio.to_thread(stop, eid)
        ROOM[eid] = ROOM_MIB
    try:
        await ensure(eid)
    except RuntimeError as e:
        log.warning("engine %s did not start with less reserve: %s", eid, e)
        return False
    return True


def _note(eid: str, text: str):
    try:
        with open(LOGS / f"engine-{eid}.log", "ab") as fh:
            fh.write(("flintbox: " + text + "\n").encode())
    except OSError:
        pass
    log.info("engine %s: %s", eid, text)


async def _wait_up(m: dict, p: subprocess.Popen, timeout: float, plan: dict | None) -> dict:
    end, name = time.time() + timeout, "PolyStrata" if is_poly(m) else "llama-server"
    while time.time() < end:
        if p.poll() is not None:
            tail = _log_tail(m["id"], 6000).rpartition("\n$ ")[2]  # of this start only
            if not is_poly(m) and (old := TOO_OLD_RE.search(tail)):
                f = find()
                raise RuntimeError(f"llama.cpp does not know this kind of model ({old[1] or old[2]}). It is probably too old for it: "
                                   f"{f.get('version') or 'unknown version'}, from {f.get('source')}. Get the newest one in Settings › "
                                   "Models › Memory and llama.cpp.")
            raise RuntimeError(f"{name} exited:\n" + _log_tail(m["id"], 1500))
        if await _healthy(m["port"]):
            return {"running": True, "port": m["port"], "started": True, "plan": plan}
        await asyncio.sleep(0.5)
    raise RuntimeError(f"{name} did not start in time:\n" + _log_tail(m["id"], 1500))


async def idle_loop(period: float = 30):
    """Stop engine models that have not been used for engine.idle_unload_min minutes (per model: idle_min), so
    their VRAM and RAM go back to the computer. The next request starts them again."""
    from . import rerank
    while True:
        await asyncio.sleep(period)
        try:
            await idle_check()
            rerank.idle_check()
        except Exception as e:  # noqa: BLE001
            log.warning("idle check: %s", e)


async def idle_check(now: float | None = None) -> list[str]:
    from . import serve
    now = now or time.time()
    default = float(_engine_cfg().get("idle_unload_min", 20) or 0)
    out = []
    for eid in list(PROCS):
        if PROCS[eid].poll() is not None:
            continue
        m = get(eid) or {}
        mins = float(m.get("idle_min") if m.get("idle_min") not in (None, "") else default)
        if mins <= 0 or eid in serve.kept() or now - last_used(eid, now) < mins * 60:
            continue
        if (_locks.get(eid) and _locks[eid].locked()) or await _busy(eid):
            if eid not in _hangs:  # no answer is no use: else a hanging server would never count as idle
                touch(eid)
            continue
        _note(eid, f"idle for {mins:g} min: stopped to give its memory back (starts again on the next request)")
        await asyncio.to_thread(stop, eid)
        out.append(eid)
    return out


_stops: dict[str, int] = {}  # model -> how often it was stopped


def stop(eid: str):
    _stops[eid] = _stops.get(eid, 0) + 1
    ROOM.pop(eid, None)
    plan = PLANS.pop(eid, None)
    p = PROCS.pop(eid, None)
    if p and p.poll() is None and getattr(p, "poly", None) or p and p.poll() is None and is_poly(get(eid) or {}):
        from . import polystrata
        polystrata.kill_tree(p)
    elif p and p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
    if p and (not plan or plan.get("mode") != "cpu"):
        FREED["t"] = time.time()


def eyes_beside(m: dict) -> dict | None:
    """For a model without a file for seeing pictures: the one in its folder that it could use, see hub.eyes_beside."""
    from .hub import eyes_beside as beside
    if is_poly(m) or not m.get("gguf") or m.get("mmproj") or re.search(r"(^|\s)(--mmproj|-mm)\b", str(m.get("extra") or "")):
        return None
    f = beside(m["gguf"])
    return f and {**f, "needs_gb": round(f["size_gb"] + EYES_WORK_MIB / 1024, 1)}


async def status() -> list[dict]:
    out, ms = [], models()
    up = await running_map([m["id"] for m in ms])
    for m in ms:
        p = PROCS.get(m["id"])
        out.append({**{k: v for k, v in m.items() if k != "key"}, "running": up.get(m["id"], False),
                    "ours": bool(p and p.poll() is None), "plan": PLANS.get(m["id"]) or None,
                    "idle_s": int(time.time() - LAST_USED[m["id"]]) if m["id"] in LAST_USED else None,
                    "size_gb": round(sum(p.stat().st_size for p in memplan.shards(m["gguf"]) if p.exists()) / 1e9, 2)
                    if Path(m.get("gguf", "")).exists() else None, "eyes_beside": eyes_beside(m)})
    return out


def shutdown():
    from . import rerank
    rerank.stop()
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


def _whole(p: Path) -> bool:
    """Does the file hold all tensors its header names? An export stopped by an older Flintbox left half files under the final name."""
    if not p.exists():
        return False
    from .insight import Source, gguf_header
    try:
        src = Source(path=str(p))
        try:
            tensors = gguf_header(src)[1]
        finally:
            src.close()
        return not tensors or max(t["offset"] + memplan._tensor_bytes(t) for t in tensors) <= p.stat().st_size
    except Exception:  # noqa: BLE001 - cannot be judged
        return True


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
        out_base.parent.mkdir(parents=True, exist_ok=True)
        part = lambda p: p.with_name(f"{p.stem}.{job.id}.part.gguf")  # noqa: E731 - gets its name when it is complete
        f16 = out_base.with_name(out_base.stem.rsplit("-", 1)[0] + "-F16.gguf")
        todo: list[tuple[list[str], Path]] = []  # (command that writes part(file), file)
        made16 = False
        if not _whole(out_base):
            if quant in ("F16", "Q8_0"):
                todo.append(([py, str(conv / "convert_hf_to_gguf.py"), base_local, "--outfile", str(part(out_base)),
                              "--outtype", quant.lower()], out_base))
            else:
                if not _whole(f16):
                    made16 = True
                    todo.append(([py, str(conv / "convert_hf_to_gguf.py"), base_local, "--outfile", str(part(f16)), "--outtype", "f16"], f16))
                todo.append(([f["quantize"], str(f16), str(part(out_base)), quant], out_base))
        if not _whole(out_lora):
            todo.append(([py, str(conv / "convert_lora_to_gguf.py"), str(adapter), "--base", base_local,
                          "--outfile", str(part(out_lora)), "--outtype", "f16"], out_lora))
        try:
            for cmd, target in todo:
                job.status = "running"
                await job.run_cmds([cmd])
                if job.status != "done":
                    return
                part(target).replace(target)
        finally:
            for _cmd, target in todo:
                part(target).unlink(missing_ok=True)
            if made16 and not any(m.get("gguf") == str(f16) for m in models()):
                f16.unlink(missing_ok=True)  # the f16 intermediate is as big as the original model
        job.status = "done"
        cur = next((x for x in models() if x.get("job") == jid and x.get("loras")), None)
        m = upsert({"id": cur["id"] if cur else None, "name": f"{name} (base + LoRA)", "gguf": str(out_base),
                    "loras": [{"path": str(out_lora), "scale": 1, "job": jid}], "ctx": ctx, "job": jid,
                    "base": base, "quant": quant, "listed": cur.get("listed", False) if cur else False})
        train.save_job_cfg(jid, engine_id=m["id"])
        job.cfg["engine_id"] = m["id"]
        job.save()

    return job.go(run())


def default_ctx(path: str) -> int:
    """16k tokens – enough for agent work and still small in memory – or less when the model was trained for less."""
    try:
        return min(16384, memplan.profile(path)["ctx_train"] or 16384)
    except Exception:  # noqa: BLE001 – an unreadable header: llama-server will say what is wrong
        return 16384


def add_gguf(path: str, name: str = "", ctx: int = 0, draft: str = "", ncmoe: int = 0, kv: str = "auto") -> dict:
    """Any GGUF file (downloaded from the hub, …) as an engine model. A file that already is one keeps its settings.
    ctx 0: default_ctx."""
    p = Path(path)
    if not p.exists() or p.suffix.lower() != ".gguf":
        raise RuntimeError("Give an existing .gguf file")
    p = Path(re.sub(r"-\d{5}-of-(\d{5})\.gguf$", r"-00001-of-\1.gguf", str(p))) if re.search(r"-\d{5}-of-\d{5}\.gguf$", p.name) else p
    cur = next((m for m in models() if not m.get("loras") and not m.get("job") and not is_poly(m) and Path(m.get("gguf") or "") == p), None)
    if cur:
        return upsert({"id": cur["id"], "listed": True, **({"name": name} if name else {}), **({"ctx": ctx} if ctx else {})})
    stem = re.sub(r"-00001-of-\d{5}$", "", p.stem)
    return upsert({"name": name or stem, "gguf": str(p), "ctx": ctx or default_ctx(str(p)), "draft": draft, "ncmoe": ncmoe, "kv": kv})


async def add_download(path: str, mmproj: str = "") -> dict:
    """add_gguf for a finished download. With an mmproj file the model sees pictures from its next start; when it runs here and
    has nothing to do, it is stopped for that."""
    m = await asyncio.to_thread(add_gguf, path)
    if mmproj and m.get("mmproj") != mmproj:
        m = await asyncio.to_thread(upsert, {"id": m["id"], "mmproj": mmproj})
        if m["id"] in PROCS and not _in_use(m["id"]) and not await _busy(m["id"]):
            await asyncio.to_thread(stop, m["id"])
    return m
