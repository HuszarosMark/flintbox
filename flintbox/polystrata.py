"""PolyStrata (github.com/simplexai-labs/PolyStrata, MIT): an engine for MoE models larger than the graphics card.

Flintbox downloads it, installs its models with its own unattended setup, and runs them like its other engine models:
an entry in config["engines"] with "kind": "polystrata", started when it is chosen, stopped when idle, reachable through
network sharing. PolyStrata itself is not part of Flintbox: it is fetched on request, always the newest stable release,
from the project's own GitHub repository at the commit of that release. The release this Flintbox was made with is also
checked against a content hash; its setup checks the engine and every model file by SHA-256. A newer release is
installed beside the old one, the installed models are set up again in it (nothing big is downloaded twice), and only
then the old one is removed.

  <home>/PolyStrata-<tag>/      its program: the source, a Python environment (terminal/.venv), its engine
  <home>/data/                  the model files and what setup prepares from them
  <home>/settings.json          its settings, apart from those of a PolyStrata the user installed

A PolyStrata installed by hand is found through its own settings file: its models can be used where they are, and
nothing in that folder is changed.

The speeds shown are estimates: what PolyStrata's documentation measured on two computers, carried over to this one
with the share of the model's experts that its card holds (setup's own memory formulas).
"""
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
import signal
import subprocess
import time
import zipfile
from pathlib import Path

import httpx

from . import config, memplan, tasks
from .config import DATA_DIR
from .polystrata_catalog import COMMIT, CONTENT, TAG
from .polystrata_catalog import MODELS as BUILT_IN

log = logging.getLogger("flintbox.polystrata")
IS_WIN = os.name == "nt"
REPO = "simplexai-labs/PolyStrata"
SOURCE = f"https://codeload.github.com/{REPO}/zip/"
TAG_RE = re.compile(r"v\d+\.\d+\.\d+(-poly\.\d+)?")
CHECK_EVERY = 6 * 3600  # seconds between two looks for a newer release
MIN_DRIVER = 580  # NVIDIA, for CUDA 13; with an older one setup would compile the engine (Visual Studio, CUDA toolkit)
MIN_ARCH = 7.5  # RTX 20 / GTX 16
CONTEXTS = [8192, 32768, 65536, 131072]
PROGRAM_GB = 2  # the source, Python packages, NVIDIA's libraries and the engine
_NOWIN = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}
_install_lock: asyncio.Lock | None = None
_ram_mts: int | None = None
_release = {"t": 0.0, "tag": TAG, "commit": COMMIT}

# run with a release's own Python: its families, sizes and memory figures as JSON (scripts/polystrata_catalog.py too)
EXTRACT = """
import json, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import setup as s
out = {}
for key, fam in {**s.FAMILIES, **s.QWEN4_FAMILIES}.items():
    if fam.get("engine") != "poly" or not fam.get("windows"):
        continue
    sizes = fam["models"] if key in s.QWEN4_FAMILIES else s.family_models(key)
    out[key] = {"title": fam["title"], "by": fam["by"], "vision": fam.get("vision") is True,
                "vision_gb": fam.get("vision_gb", 0), "url": fam["hf"].split("/resolve/")[0],
                "row_bytes": fam.get("row_bytes", 26624), "tag": fam["tag"], "sizes": {
                    m: {"about": d["about"], "download_gb": d["download_gb"], "arena_gb": round(d["arena_gb"], 1),
                        "beside_gb": s.poly_beside_gb(d), "extra_gb": d.get("pick_extra_gb", 0)} for m, d in sizes.items()}}
sys.__stdout__.write(json.dumps(out))
"""
# Flintbox's order for "best": general models of the newest generation first. Families it does not name follow.
BEST = ["qwen4", "qwen4-gsq-swift", "qwen4-gsq", "qwen36", "gemma4", "ornith", "tiel", "groot"]
COMFORTABLE = 40  # tokens/s: above this a bigger, more exact size is worth more than speed
# Larger than the card: these skip or defer a token's least important experts and halve the attention cache. PolyStrata
# measured its small-card speeds with them; setup does not set them. They can be changed in Settings > Engine.
TUNED = {k: "--kv q8_0 --tail-skip 4 --defer-rank 4" for k in ("qwen4", "qwen4-gsq", "qwen4-gsq-swift")}
KEEP_FLAGS = ("--kv", "--tail-skip", "--defer-rank", "--threads", "--vram-reserve-mib")  # of a user's own installation


# ------------------------------------------------------------------ folders
def default_home() -> str:
    """The fixed drive with the most room besides the system drive (the models are big), else Flintbox's data folder."""
    from . import trainenv
    p = Path(trainenv.default_location())
    return str(p.with_name("PolyStrata")) if DATA_DIR not in p.parents else str(DATA_DIR / "polystrata")


def home() -> Path:
    return Path((config.load().get("polystrata") or {}).get("home") or default_home())


def _key(version: str) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", version)]


def program(h: Path | None = None) -> Path:
    """The newest installed version, or where the next one goes."""
    h = h or home()
    have = [p for p in h.glob("PolyStrata-*") if (p / ".flintbox-ready").exists()]
    return max(have, key=lambda p: _key(p.name)) if have else h / f"PolyStrata-{_release['tag'].lstrip('v')}"


def version(h: Path | None = None) -> str:
    return program(h).name.removeprefix("PolyStrata-")


async def newest() -> dict:
    """{"tag", "commit"} of the newest stable release. Without a network: the last one known."""
    if time.time() - _release["t"] > CHECK_EVERY:
        try:
            async with httpx.AsyncClient(timeout=8, follow_redirects=True, headers={"User-Agent": "Flintbox"}) as c:
                api = f"https://api.github.com/repos/{REPO}"
                r = await c.get(f"{api}/releases/latest")
                r.raise_for_status()
                tag = str(r.json().get("tag_name"))
                if TAG_RE.fullmatch(tag) and _key(tag) >= _key(TAG):
                    r = await c.get(f"{api}/commits/{tag}", headers={"Accept": "application/vnd.github.sha"})
                    r.raise_for_status()
                    if re.fullmatch(r"[0-9a-f]{40}", r.text.strip()):
                        _release.update(tag=tag, commit=r.text.strip())
            _release["t"] = time.time()
        except (httpx.HTTPError, ValueError, AttributeError) as e:
            log.info("no answer about new PolyStrata releases: %s", e)
            _release["t"] = time.time() - CHECK_EVERY + 300  # again in five minutes
    return dict(_release)


def catalog(h: Path | None = None) -> dict:
    """The installed release's models (its own list, made when it was installed), with the speeds Flintbox knows."""
    try:
        own = json.loads((program(h) / "flintbox-models.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return BUILT_IN
    out = {}
    for key, fam in own.items():
        old = BUILT_IN.get(key, {})
        speeds = {m: s["speed"] for m, s in old.get("sizes", {}).items()}
        sizes = {m: {**s, "speed": speeds.get(m, (None, None))} for m, s in fam["sizes"].items()}
        like = old.get("like") or (None if any(s["speed"][0] for s in sizes.values()) else ("ornith", 1.0))
        out[key] = {**fam, "title": old.get("title") or fam["title"], "license": old.get("license", ""), "like": like,
                    "sizes": sizes}
    return out


def python_of(term: Path) -> Path:
    for p in (term / "python" / "python.exe", term / ".venv" / "Scripts" / "python.exe", term / ".venv" / "bin" / "python"):
        if p.exists():
            return p
    return term / ".venv" / ("Scripts/python.exe" if IS_WIN else "bin/python")


def installed(h: Path | None = None) -> bool:
    return (program(h) / ".flintbox-ready").exists() and python_of(program(h) / "terminal").exists()


def _configs(term: Path) -> list[Path]:
    return [p for p in sorted(term.glob("strata-*.json")) if not p.name.endswith(".shared-settings.json")]


def _arg(args: list, name: str) -> str:
    return str(args[args.index(name) + 1]) if name in args and args.index(name) + 1 < len(args) else ""


def read_config(path: Path) -> dict | None:
    """What Flintbox needs from one of setup's run configs. It can hold an API key: that stays in the file."""
    try:
        c = json.loads(path.read_text(encoding="utf-8"))
        args = [str(a) for a in c["args"]]
        exe = str(c["exe"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    gguf = _arg(args, "--model")
    if not gguf:
        return None
    return {"config": str(path), "name": c.get("display_name") or c.get("model_name") or path.stem[7:], "gguf": gguf,
            "ctx": int(_arg(args, "--max-context") or 32768), "port": c.get("port"), "exe": exe,
            "vision": bool(c.get("vision")),
            "flags": " ".join(f"{f} {_arg(args, f)}" for f in KEEP_FLAGS if _arg(args, f))}


def external() -> list[dict]:
    """PolyStrata folders the user installed themself, with their models."""
    base = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "PolyStrata" if IS_WIN else \
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "polystrata"
    try:
        places = json.loads((base / "settings.json").read_text(encoding="utf-8")).get("installs") or []
    except (OSError, ValueError, AttributeError):
        return []
    out, own = [], (program() / "terminal").resolve()
    for p in places:
        term = Path(str(p))
        if not (term / "serve" / "server.py").is_file() or not python_of(term).exists() or term.resolve() == own:
            continue
        m = re.search(r"(\d+\.\d+\.\d+(?:-poly\.\d+)?)", str(term))
        ms = [c for c in map(read_config, _configs(term)) if c]
        out.append({"dir": str(term.parent if term.name == "terminal" else term), "version": m.group(1) if m else "",
                    "models": ms})
    return out


# ------------------------------------------------------------------ what this computer can run, and how fast
def _query(fields: str) -> list[str]:
    exe = shutil.which("nvidia-smi") or (r"C:\Windows\System32\nvidia-smi.exe" if IS_WIN else "")
    if not exe or not Path(exe).exists():
        return []
    try:
        r = subprocess.run([exe, f"--query-gpu={fields}", "--format=csv,noheader,nounits"], capture_output=True,
                           text=True, timeout=10, **_NOWIN)
        return [x.strip() for x in (r.stdout.splitlines() or [""])[0].split(",")]
    except (OSError, subprocess.SubprocessError):
        return []


def _avx2() -> bool:
    if IS_WIN:
        return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))
    try:
        return " avx2 " in Path("/proc/cpuinfo").read_text()
    except OSError:
        return True


def ram_mts() -> int:
    """The RAM's speed in MT/s (0 = unknown). Experts outside the card are computed from RAM, at the RAM's speed."""
    global _ram_mts
    if _ram_mts is None:
        _ram_mts = 0
        if IS_WIN:
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                    "(Get-CimInstance Win32_PhysicalMemory).ConfiguredClockSpeed"], capture_output=True,
                                   text=True, timeout=20, **_NOWIN)
                _ram_mts = min((int(x) for x in r.stdout.split() if x.isdigit()), default=0)
            except (OSError, subprocess.SubprocessError):
                pass
    return _ram_mts


def machine() -> dict:
    """The first NVIDIA card, the RAM, and why PolyStrata cannot run here ("" = it can)."""
    cards = memplan.gpus(60)
    ram = memplan.ram()["total"] / 2**30
    if not cards:
        return {"gpu": None, "ram_gb": round(ram, 1),
                "problem": "PolyStrata needs an NVIDIA graphics card (RTX 20 series or newer)."}
    g = cards[0]
    q = _query("driver_version,compute_cap")
    problem = ""
    try:
        driver, arch = int(q[0].split(".")[0]), float(q[1])
    except (IndexError, ValueError):
        driver, arch = 0, 0.0
    if arch and arch < MIN_ARCH:
        problem = f"PolyStrata needs an RTX 20 series card or newer; this is a {g['name']}."
    elif driver and driver < MIN_DRIVER:
        problem = f"PolyStrata needs NVIDIA driver {MIN_DRIVER} or newer; this computer has {q[0]}. Update the driver first."
    elif not _avx2():
        problem = "PolyStrata needs a processor with AVX2."
    return {"gpu": {"name": g["name"], "vram_gb": round(g["total_mib"] / 1024, 1)}, "ram_gb": round(ram, 1),
            "ram_mts": ram_mts(), "problem": problem}


# memory bandwidth in GB/s, for the part of an answer that the card computes (laptop cards: with "laptop" in the name)
_BW = {"5090": 1792, "5080": 960, "5070 ti": 896, "5070": 672, "5060 ti": 448, "5060": 448, "5050": 320, "4090": 1008,
       "4080": 717, "4070 ti super": 672, "4070": 504, "4060 ti": 288, "4060": 272, "3090": 936, "3080": 760,
       "3070 ti": 608, "3070": 448, "3060 ti": 448, "3060": 360, "3050": 224, "2080": 448, "2070": 448, "2060": 336}
_BW_LAPTOP = {"5090": 896, "5080": 896, "5070 ti": 672, "5070": 384, "5060": 384, "5050": 384, "4090": 576, "4080": 432,
              "4070": 256, "4060": 256, "4050": 192, "3080": 448, "3070": 448, "3060": 336, "3050": 192}
# Setup itself asks for 2 GiB beyond what a model takes before any expert. Qwen4 with 4.5 GB runs well on a 6 GB card.
TIGHT_GIB = 1.5
_ORDER = {"gpu": 0, "mix": 0, "tight": 1, "disk": 2, "vram": 3}
_BIG, _LAPTOP, _LAPTOP_GIB, _LAPTOP_MTS = 1792, 256, 8.0, 5600  # the computers of the measurements


def bandwidth(name: str) -> int:
    n = name.lower()
    t = _BW_LAPTOP if "laptop" in n else _BW
    return next((t[k] for k in sorted(t, key=len, reverse=True) if k in n), 400)


def _card(big: float, bw: float) -> float:
    """Seconds per token when the card holds the whole model. A weaker card loses less than its memory bandwidth says."""
    return (_BIG / bw) ** 0.4 / big


def held(size: dict, vram: float, beside: float | None = None) -> float:
    """GB of a size's experts that a card with `vram` GiB holds (setup's own estimate)."""
    return min(size["arena_gb"], max(0.0, vram - (size["beside_gb"] if beside is None else beside)) * 1.0737)


def estimate(family: str, model: str, vram: float, ram: float, bw: float = 400, ctx: int = 32768,
             mts: int = 0, models: dict | None = None) -> dict:
    """{"tps", "fit", "held"}. fit: "gpu" the card holds it all; "mix" shared with the RAM; "disk" more than the RAM
    has room for, so parts are read from the disk again and again; "tight" so little VRAM is left for experts that it
    may not start; "vram" it takes more VRAM than there is."""
    models = catalog() if models is None else models
    fam, size = models[family], models[family]["sizes"][model]
    beside = size["beside_gb"] + max(0, ctx - 32768) * fam["row_bytes"] / 2**30
    h = held(size, vram, beside)
    miss = 1 - h / size["arena_gb"]
    src, slower = (BUILT_IN[fam["like"][0]], fam["like"][1]) if fam["like"] else (fam, 1.0)
    own = size["speed"] if not fam["like"] else (None, None)
    known = [s for s in src["sizes"].values() if s["speed"][0]]
    ref = size if own[0] else min(known, key=lambda s: abs(s["arena_gb"] - size["arena_gb"]))
    lap, big = ref["speed"]
    t_ref = 1 / lap
    cpu = (t_ref - min(_card(big, _LAPTOP), 0.8 * t_ref)) / (1 - held(ref, _LAPTOP_GIB) / ref["arena_gb"])
    if ref is not size:
        cpu *= (size["arena_gb"] / ref["arena_gb"]) ** (0.5 if slower == 1 else 0)
    if mts:
        cpu *= (_LAPTOP_MTS / min(max(mts, 2133), 8533)) ** 0.7
    tps = 1 / (slower * (_card(own[1] or big, bw) + miss * cpu))
    fit = "gpu" if miss <= 0 else "mix"
    if ram < size["arena_gb"] - h + 6 + size["extra_gb"] / 3:
        fit, tps = "disk", tps * 0.25
    elif vram < beside + TIGHT_GIB and miss > 0:
        fit = "tight"
    if vram < beside + 0.4:
        fit, tps = "vram", 0.0
    return {"tps": round(tps), "fit": fit, "held": round(100 * h / size["arena_gb"])}


def _best_size(sizes: list[dict], arena: dict) -> dict:
    """The biggest size that still writes comfortably fast and has a tenth of its experts on the card, for some room."""
    good = [s for s in sizes if _ORDER[s["fit"]] == 0 and s["tps"] >= COMFORTABLE and s["held"] >= 10]
    return max(good, key=lambda s: arena[s["model"]]["arena_gb"]) if good else sizes[0]


def recommend(m: dict, ctx: int = 32768, by: str = "best") -> list[dict]:
    """Every family with its sizes, the one to take first. by "best": the strongest models that write comfortably fast
    here, in their most exact such size; by "speed": the fastest. What may not run well comes last."""
    models = catalog()
    g = m["gpu"] or {"name": "", "vram_gb": 0}
    out = []
    for key, fam in models.items():
        sizes = [{"model": s, "about": d["about"], "download_gb": d["download_gb"],
                  "ram_gb": round(d["arena_gb"] - held(d, g["vram_gb"]) + 10),
                  **estimate(key, s, g["vram_gb"], m["ram_gb"], bandwidth(g["name"]), ctx, m.get("ram_mts") or 0, models)}
                 for s, d in fam["sizes"].items()]
        sizes.sort(key=lambda s: (_ORDER[s["fit"]], -s["tps"], s["download_gb"]))
        if by == "best":
            first = _best_size(sizes, fam["sizes"])
            sizes = [first] + [s for s in sizes if s is not first]
        out.append({"family": key, **{k: fam[k] for k in ("title", "by", "vision", "vision_gb", "license", "url")}, "sizes": sizes})
    rank = {f: i for i, f in enumerate(BEST)} if by == "best" else {}
    out.sort(key=lambda f: (_ORDER[f["sizes"][0]["fit"]], bool(rank) and f["sizes"][0]["tps"] < 0.75 * COMFORTABLE,
                            rank.get(f["family"], len(rank)), -f["sizes"][0]["tps"]))
    return out


# ------------------------------------------------------------------ models as Flintbox engine models
def _entries() -> dict[str, dict]:
    from . import engine
    return {os.path.normcase(m["strata"]): m for m in engine.models() if m.get("kind") == "polystrata"}


def add(config_path: str, extra: str = "") -> dict:
    """One of setup's run configs as an engine model, in the model picker. Only configs of a known installation."""
    from . import engine
    path = Path(config_path)
    terms = [program() / "terminal"] + [Path(m["config"]).parent for x in external() for m in x["models"]]
    c = read_config(path) if any(path.parent == t for t in terms) else None
    if not c:
        raise ValueError("Not a model of a PolyStrata installation on this computer")
    cur = _entries().get(os.path.normcase(str(path)))
    if not cur and extra:
        c["extra"] = extra
    return engine.upsert({"id": cur["id"] if cur else None, "kind": "polystrata", "strata": str(path), "name": c["name"],
                          "gguf": c["gguf"], "listed": True, **({} if cur else {"ctx": c["ctx"], "extra": c.get("extra", "")})})


def _merge(args: list, extra: list[str]):
    """Put flags into a command: a flag that is there already gets the new value."""
    i = 0
    while i < len(extra):
        val = extra[i + 1:i + 2] if i + 1 < len(extra) and not extra[i + 1].startswith("--") else []
        if val and extra[i] in args[:-1]:
            args[args.index(extra[i]) + 1] = val[0]
        elif extra[i] not in args:
            args += [extra[i], *val]
        i += 1 + len(val)


def command(m: dict) -> tuple[list[str], str]:
    """How to start an engine model: (command, working folder)."""
    path = Path(m["strata"])
    term = path.parent
    c = json.loads(path.read_text(encoding="utf-8"))
    ctx, extra = int(m.get("ctx") or 0), str(m.get("extra") or "").split()
    use = path
    if extra or ctx and ctx != int(_arg([str(a) for a in c["args"]], "--max-context") or 0):  # setup's file stays as it is
        for k in ("args", "args_written"):
            a = c.get(k)
            if a and "--max-context" in a and ctx:
                a[a.index("--max-context") + 1] = str(ctx)
            if a:
                _merge(a, extra)
        use = DATA_DIR / "polystrata-run" / f"strata-{m['id']}.json"
        use.parent.mkdir(parents=True, exist_ok=True)
        use.write_text(json.dumps(c, indent=1), encoding="utf-8")
    return [str(python_of(term)), str(term / "serve" / "server.py"), "--engine", "strata", "--config", str(use),
            "--host", "127.0.0.1", "--port", str(m["port"])], str(term)


def engine_log(m: dict) -> Path | None:
    try:
        return Path(json.loads(Path(m["strata"]).read_text(encoding="utf-8"))["log"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def capped(log_path: Path | None, start: int) -> bool:
    """Did the engine, since byte `start` of its log, take a routine cut of Windows' video memory budget for a limit?
    0.2.20-poly.16 does on cards of 6 to 12 GB (its issue 906): it then leaves gigabytes unused and long prompts fail."""
    try:
        with open(log_path, "rb") as fh:
            fh.seek(start)
            return b"WDDM VRAM cliff at" in fh.read()
    except (OSError, TypeError):
        return False


def more_reserve(m: dict, step: int = 700) -> str:
    """The model's extra flags with more VRAM left free: the engine then stays below the point where Windows cuts."""
    cmd = json.loads(Path(m["strata"]).read_text(encoding="utf-8"))["args"]
    extra = str(m.get("extra") or "").split()
    now = int(_arg(extra, "--vram-reserve-mib") or _arg(cmd, "--vram-reserve-mib") or 1024)
    if "--vram-reserve-mib" in extra:
        extra[extra.index("--vram-reserve-mib") + 1] = str(now + step)
    else:
        extra += ["--vram-reserve-mib", str(now + step)]
    return " ".join(extra)


def environment() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH", "STRATA_API_KEY", "VIRTUAL_ENV")}
    env.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1")
    return env


BUILD_RE = re.compile(r"winget|build tools|CUDA Toolkit", re.I)


def without_system_installers(env: dict) -> dict:
    """When a release has no ready-made engine, PolyStrata's setup (with --yes) installs the CUDA Toolkit and Visual Studio
    for the whole computer with winget. Nobody agreed to that here: without winget, sudo and compilers it stops."""
    names = ("winget", "sudo", "nvcc") if not IS_WIN else ("winget.exe", "nvcc.exe")
    path = [d for d in env.get("PATH", "").split(os.pathsep) if d and not any(os.path.lexists(os.path.join(d, n)) for n in names)]
    out = {k: v for k, v in env.items() if not k.upper().startswith("CUDA_PATH")}
    return {**out, "PATH": os.pathsep.join(path)}


async def running_elsewhere() -> tuple[int, str] | None:
    """(port, model) of a PolyStrata the user started outside Flintbox. It fills the card, so a second one cannot run well."""
    ports = {int(m["port"]) for x in external() for m in x["models"] if m["port"]}
    async with httpx.AsyncClient(timeout=1) as c:
        for port in ports:
            try:
                h = (await c.get(f"http://127.0.0.1:{port}/health")).json()
                if h.get("service") == "strata" and h.get("loaded"):
                    return port, str(h.get("model") or "")
            except (httpx.HTTPError, ValueError, AttributeError):
                continue
    return None


def kill_tree(p: subprocess.Popen):
    """The server runs its engine as a child, and a Python environment's python.exe starts the real one."""
    if p.poll() is not None:
        return
    if IS_WIN:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, **_NOWIN)
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGTERM)  # started as a session of its own
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()


def ready(prog: Path | None = None) -> dict[str, str]:
    """"family/size" -> run config, for the models Flintbox installed. Setup writes the config as its last step."""
    term = (prog or program()) / "terminal"
    out = {}
    for key, fam in catalog().items():
        for size in fam["sizes"]:
            p = term / f"strata-{(fam['tag'] + size).lower()}.json"
            if p.exists():
                out[_ref(key, size)] = str(p)
    return out


async def info(ctx: int = 32768, by: str = "best") -> dict:
    m, new = await asyncio.gather(asyncio.to_thread(machine), newest())
    new = new["tag"].lstrip("v")
    have = _entries()
    pub = lambda c: {"config": c["config"], "name": c["name"], "ctx": c["ctx"], "vision": c["vision"],
                     "engine": (have.get(os.path.normcase(c["config"])) or {}).get("id"),
                     "alias": (have.get(os.path.normcase(c["config"])) or {}).get("alias")}
    own = [c for c in map(read_config, _configs(program() / "terminal")) if c]
    return {"machine": m, "version": version() if installed() else new, "newest": new,
            "update": installed() and _key(new) > _key(version()), "installed": installed(), "home": str(home()), "contexts": CONTEXTS,
            "models": [pub(c) for c in own], "external": [{**x, "models": [pub(c) for c in x["models"]]} for x in external()],
            "catalog": recommend(m, ctx, by), "program_gb": PROGRAM_GB, "ready": ready()}


# ------------------------------------------------------------------ installing
def content_hash(z: zipfile.ZipFile) -> str:
    """Over the names and contents, without the top folder: GitHub may pack the same commit differently another day."""
    h = hashlib.sha256()
    for i in sorted((i for i in z.infolist() if not i.is_dir()), key=lambda i: i.filename.split("/", 1)[1]):
        h.update(i.filename.split("/", 1)[1].encode() + b"\0" + hashlib.sha256(z.read(i)).digest())
    return h.hexdigest()


def _unpack(zp: Path, dest: Path, tag: str):
    with zipfile.ZipFile(zp) as z:
        if tag == TAG and content_hash(z) != CONTENT:
            raise RuntimeError("The downloaded PolyStrata is not the version Flintbox was checked with. Nothing was installed.")
        tmp = dest.with_name(dest.name + ".unpack")
        shutil.rmtree(tmp, ignore_errors=True)
        z.extractall(tmp)
    top = next(tmp.iterdir())
    if dest.exists():  # an interrupted install: nothing of value is in it yet (models are in <home>/data)
        shutil.rmtree(dest)
    top.replace(dest)
    shutil.rmtree(tmp, ignore_errors=True)


async def _run(t: tasks.Task, cmd: list[str], cwd: Path, env: dict, on_line=None) -> tuple[int, str]:
    """Run a step; its lines go to on_line and the log. Cancelling the task ends the step and everything it started."""
    logf = DATA_DIR / "logs" / "polystrata-install.log"
    logf.parent.mkdir(parents=True, exist_ok=True)
    tail: list[str] = []
    with open(logf, "ab") as fh:
        fh.write(f"\n$ {' '.join(cmd)}\n".encode())
        fh.flush()
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=fh,
                             text=True, encoding="utf-8", errors="replace", start_new_session=not IS_WIN, **_NOWIN)
        try:
            while line := await asyncio.to_thread(p.stdout.readline):
                fh.write(line.encode())
                fh.flush()
                tail = (tail + [line.rstrip()])[-20:]
                if on_line:
                    on_line(line)
            return await asyncio.to_thread(p.wait), "\n".join(tail)
        finally:
            if p.poll() is None:
                await asyncio.shield(asyncio.to_thread(kill_tree, p))


async def _get_program(t: tasks.Task, h: Path, rel: dict) -> Path:
    dest = h / f"PolyStrata-{rel['tag'].lstrip('v')}"
    if not dest.joinpath("terminal", "setup.py").exists() or not dest.joinpath(".flintbox-source").exists():
        t.progress(0, 0, "Downloading PolyStrata")
        h.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(h).free < PROGRAM_GB * 1e9:
            raise RuntimeError(f"Not enough disk space on {h.anchor or h}: PolyStrata itself needs about {PROGRAM_GB} GB")
        part = h / "polystrata-source.zip"
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=300), follow_redirects=True) as c:
            async with c.stream("GET", SOURCE + rel["commit"]) as r:
                r.raise_for_status()
                n, total = 0, int(r.headers.get("content-length") or 0)
                with open(part, "wb") as fh:
                    async for b in r.aiter_bytes(1 << 20):
                        fh.write(b)
                        n += len(b)
                        t.progress(n, total)
        t.progress(0, 0, "Checking and unpacking PolyStrata")
        await asyncio.to_thread(_unpack, part, dest, rel["tag"])
        part.unlink(missing_ok=True)
        dest.joinpath(".flintbox-source").write_text(rel["commit"], "utf-8")
    term = dest / "terminal"
    if not (dest / ".flintbox-ready").exists():
        t.progress(0, 0, "Preparing its Python environment")
        uv = shutil.which("uv")
        if not uv:
            raise RuntimeError("uv is missing. It ships with the installed Flintbox; from source, install uv first.")
        code, tail = await _run(t, [uv, "venv", "--python", "3.12", "--seed", "--clear", ".venv"], term, environment())
        if code or not python_of(term).exists():
            raise RuntimeError(f"The Python environment could not be made: {tail[-400:] or 'see logs/polystrata-install.log'}")
        found = []
        code, tail = await _run(t, [str(python_of(term)), "-c", EXTRACT, str(term)], term, environment(), found.append)
        try:
            models = json.loads("".join(found))
            assert models and not code
            dest.joinpath("flintbox-models.json").write_text(json.dumps(models), "utf-8")
        except (ValueError, AssertionError):  # a release built differently: the list Flintbox came with
            log.warning("no model list from PolyStrata %s: %s", rel["tag"], tail[-300:])
        dest.joinpath(".flintbox-ready").write_text(rel["tag"], "utf-8")
    return dest


def setup_command(prog: Path, h: Path, family: str, model: str, ctx: int, vision: bool, port: int,
                  gguf: str = "") -> list[str]:
    term = prog / "terminal"
    what = ["--custom-gguf", gguf] if gguf else ["--family", family, "--model", model]
    return [str(python_of(term)), "setup.py", "--yes", "--no-start", "--no-browser", "--output", "jsonl", *what, "--context", str(ctx), "--vision", "yes" if vision else "no", "--port", str(port),
            "--data-dir", str(h / "data")]


def _ref(family: str, model: str) -> str:
    return f"{family}/{model}"


async def _setup(t: tasks.Task, prog: Path, h: Path, family: str, model: str, ctx: int, vision: bool,
                 gguf: str = "") -> str:
    """Run PolyStrata's own setup for one model; returns the run config it wrote."""
    from . import engine
    err, done = [], {}

    def on_line(line: str):
        try:
            e = json.loads(line)
            kind = e["event"]
        except (ValueError, KeyError, TypeError):
            return
        if kind == "step":
            t.progress(0, 0, (str(e.get("title") or "")[:1].upper() + str(e.get("title") or "")[1:]))
        elif kind == "progress":
            t.progress(int(e["done_bytes"]), int(e["total_bytes"]), str(e.get("label") or ""))
        elif kind == "error":
            err.append(" – ".join(x for x in (e.get("message"), e.get("hint")) if x))
        elif kind == "done":
            done.update(e)

    env = {**without_system_installers(environment()), "STRATA_SETTINGS_FILE": str(h / "settings.json")}
    t.progress(0, 0, "Starting PolyStrata's setup")
    code, tail = await _run(t, setup_command(prog, h, family, model, ctx, vision, engine._free_port(), gguf),
                            prog / "terminal", env, on_line)
    if any(BUILD_RE.search(e) for e in err):
        raise RuntimeError(f"This PolyStrata release ({prog.name[11:]}) has no ready-made engine for this computer. Flintbox "
                           "does not install compilers or the CUDA Toolkit to build one.")
    if code or done.get("exit_code") or not done.get("run_config"):
        raise RuntimeError((err[0] if err else tail[-400:]) or f"PolyStrata's setup ended with code {code}")
    return str(done["run_config"])


async def _move_models(t: tasks.Task, old: Path, new: Path, h: Path):
    """Set the old version's models up in the new one and point their entries there; then the old version can go."""
    from . import engine
    named = {os.path.normcase(v): k for k, v in ready(old).items()}
    moved = []
    for c in filter(None, map(read_config, _configs(old / "terminal"))):
        key = named.get(os.path.normcase(c["config"]))
        family, model = key.split("/") if key else ("", "")
        moved.append((c["config"], await _setup(t, new, h, family, model, c["ctx"], c["vision"], "" if key else c["gguf"])))
    entries = _entries()
    for was, now in moved:
        if m := entries.get(os.path.normcase(was)):
            engine.stop(m["id"])
            engine.upsert({"id": m["id"], "strata": now, "gguf": read_config(Path(now))["gguf"]})
    try:
        await asyncio.to_thread(shutil.rmtree, old)
    except OSError as e:  # another Flintbox program still runs one of its models: the next update removes it
        log.warning("the old PolyStrata stays for now: %s", e)


def check_install(body: dict) -> dict:
    """A request to install, checked: {"ref", "args" for start_install}. ValueError says what is wrong."""
    family, model = str(body.get("family") or ""), str(body.get("model") or "")
    ctx, where, adopt = body.get("ctx") or 32768, str(body.get("where") or "").strip(), str(body.get("adopt") or "")
    models = catalog()
    if family and (family not in models or model not in models[family]["sizes"]):
        raise ValueError("Unknown PolyStrata model")
    if adopt and not any(m["config"] == adopt for x in external() for m in x["models"]):
        raise ValueError("Not a model of your own PolyStrata")
    if ctx not in CONTEXTS:
        raise ValueError("Unknown context length")
    if problem := machine()["problem"]:
        raise ValueError(problem)
    vision = bool(body.get("vision")) and bool(family) and models[family]["vision"]
    ref = f"own/{Path(adopt).stem}" if adopt else _ref(family, model) if family else "program"
    return {"ref": ref, "args": {"family": "" if adopt else family, "model": "" if adopt else model, "ctx": ctx,
                                 "vision": vision, "where": where, "adopt": adopt}}


def start_install(family: str = "", model: str = "", ctx: int = 32768, vision: bool = False, where: str = "",
                  adopt: str = "") -> tasks.Task:
    """Install or update PolyStrata and, with a family and a size, that model; it is in the picker afterwards.
    adopt: a run config of the user's own PolyStrata – its model files, where they are, with this newest engine."""
    fam = catalog().get(family)
    if where and not installed():  # the folder is chosen with the first install; afterwards the models are there
        if not Path(where).is_absolute() or where.startswith("\\\\"):
            raise ValueError("Give a full path on this computer, e.g. D:\\PolyStrata")
        config.save({**config.load(), "polystrata": {"home": str(Path(where))}})
    mine = read_config(Path(adopt)) if adopt else None
    ref = f"own/{Path(adopt).stem}" if adopt else _ref(family, model) if family else "program"
    if same := tasks.running("polystrata", ref):
        return same
    h = home()
    title = f"PolyStrata: {mine['name'] if mine else fam['title'] + ' ' + model}" if mine or fam else "PolyStrata"

    async def run(t: tasks.Task):
        global _install_lock
        from . import engine
        _install_lock = _install_lock or asyncio.Lock()
        t.unit = "B"
        if _install_lock.locked():
            t.progress(0, 0, "Waiting for the other installation")
        async with _install_lock:
            old = program(h) if installed(h) else None
            prog = await _get_program(t, h, await newest())
            if old and old != prog:
                await _move_models(t, old, prog, h)
            if mine:
                conf = await _setup(t, prog, h, "", "", mine["ctx"], mine["vision"], mine["gguf"])
                extra = mine["flags"]
            elif fam:
                conf = await _setup(t, prog, h, family, model, ctx, vision)
                m = await asyncio.to_thread(machine)
                g = m["gpu"] or {"name": "", "vram_gb": 0}
                fit = estimate(family, model, g["vram_gb"], m["ram_gb"], bandwidth(g["name"]), ctx)["fit"]
                extra = TUNED.get(family, "") if fit != "gpu" else ""
            else:
                return {"program": True, "version": version(h)}
            e = await asyncio.to_thread(add, conf, extra)
            return {"engine": e["id"], "provider": engine.provider_id(e["id"]), "alias": e["alias"], "name": e["name"]}

    return tasks.start("polystrata", title, run, ref=ref)


def delete_model(config_path: str):
    """Remove a model Flintbox installed: its files, its run config and its entry. Never one from the user's own install."""
    from . import engine
    path, h = Path(config_path), home()
    c = read_config(path)
    if not c or path.parent != program(h) / "terminal":
        raise ValueError("Flintbox did not install this model")
    if cur := _entries().get(os.path.normcase(str(path))):
        engine.remove(cur["id"])
    folder = Path(c["gguf"]).parent
    if folder.parent == h / "data" / "models":
        shutil.rmtree(folder)
    path.unlink(missing_ok=True)
    path.with_name("run-" + path.stem[7:] + ".bat").unlink(missing_ok=True)
