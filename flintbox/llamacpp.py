"""The newest llama.cpp from its project's releases on GitHub, without waiting for a new Flintbox and without Ollama.

New models often need a llama.cpp that is only days old. The installer brings one (Vulkan, for every graphics card); here the
user gets the newest with a click, for NVIDIA cards the CUDA build, which is faster and has the expert cache. Each version has a
folder of its own in ~/.flintbox/tools/llama.cpp-bin, so a running model is not disturbed and the one before can be used again."""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import httpx

from . import engine, hub, memplan, tasks

log = logging.getLogger("flintbox.llamacpp")
REPO = "ggml-org/llama.cpp"
FILES = f"https://github.com/{REPO}/releases/download/"
CHECK_EVERY = 3600
DIR_RE = re.compile(r"b(\d+)-(cuda|vulkan)")
_release: dict = {"t": 0.0, "tag": "", "assets": {}}


async def newest() -> dict:
    """{"tag", "assets": {name: {"size", "sha256"}}} of the newest build that is complete. Without a network: the last one known.
    The project marks its builds (b13726) as pre-releases; what GitHub calls "latest" is a version without programs."""
    if time.time() - _release["t"] > CHECK_EVERY:
        try:
            async with httpx.AsyncClient(timeout=8, follow_redirects=True, headers={"User-Agent": "Flintbox"}) as c:
                r = await c.get(f"https://api.github.com/repos/{REPO}/releases", params={"per_page": 12})
                r.raise_for_status()
            for d in sorted((d for d in r.json() if re.fullmatch(r"b\d+", str(d.get("tag_name")))), key=lambda d: -int(d["tag_name"][1:])):
                assets = {a["name"]: {"size": int(a["size"]), "sha256": a["digest"][7:]} for a in d.get("assets") or []
                          if re.fullmatch(r"sha256:[0-9a-f]{64}", str(a.get("digest")))}  # nothing without a checksum
                kinds = {choose(d["tag_name"], assets, cuda)[0] for cuda in (None, (99, 0))}
                if kinds == {"cuda", "vulkan"}:  # the files of a build arrive one after the other
                    _release.update(tag=d["tag_name"], assets=assets)
                    break
            _release["t"] = time.time()
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            log.info("no answer about new llama.cpp releases: %s", e)
            _release["t"] = time.time() - CHECK_EVERY + 300  # again in five minutes
    return dict(_release)


def driver_cuda() -> tuple[int, int] | None:
    """The CUDA version the NVIDIA driver supports."""
    if not memplan.gpus():
        return None
    try:
        r = subprocess.run([shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"], capture_output=True, text=True,
                           errors="replace", timeout=15, creationflags=subprocess.CREATE_NO_WINDOW if engine.IS_WIN else 0)
        m = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", r.stdout)
        return (int(m[1]), int(m[2])) if m else None
    except (OSError, subprocess.SubprocessError):
        return None


def choose(tag: str, assets: dict, cuda: tuple[int, int] | None) -> tuple[str, list[str]]:
    """("cuda" | "vulkan" | "", the files): what suits this computer. A driver runs every CUDA of its own major version,
    also a newer minor one, and all older ones."""
    best = None
    for name in assets if cuda else ():
        m = re.fullmatch(rf"llama-{re.escape(tag)}-bin-win-cuda-(\d+)\.(\d+)-x64\.zip", name)
        libs = f"cudart-llama-bin-win-cuda-{m[1]}.{m[2]}-x64.zip" if m else ""
        if m and libs in assets and int(m[1]) <= cuda[0] and (best is None or (int(m[1]), int(m[2])) > best[0]):
            best = ((int(m[1]), int(m[2])), [name, libs])
    if best:
        return "cuda", best[1]
    name = f"llama-{tag}-bin-win-vulkan-x64.zip"
    return ("vulkan", [name]) if name in assets else ("", [])


def installed() -> list[Path]:
    """The versions fetched here, the newest first."""
    if not engine.BIN_DIR.exists():
        return []
    have = [(int(m[1]), m[2] == "cuda", d) for d in engine.BIN_DIR.iterdir()
            if d.is_dir() and (m := DIR_RE.fullmatch(d.name)) and (d / f"llama-server{engine.EXE}").exists()]
    return [d for *_, d in sorted(have, reverse=True)]


def build_of(version: str) -> int:
    """The build number in what llama-server says about itself; 0 when it has none (Ollama's calls itself build 1)."""
    m = re.search(r"build (\d+)", version or "")
    n = int(m[1]) if m else 0
    return n if n > 1000 else 0


async def info() -> dict:
    """What runs now, what the newest release would bring, and whether that is worth a click."""
    f, rel = await asyncio.to_thread(engine.find), await newest()
    if not engine.IS_WIN:
        return {"supported": False}
    kind, files = choose(rel["tag"], rel["assets"], await asyncio.to_thread(driver_cuda)) if rel["tag"] else ("", [])
    now, new = build_of(f.get("version", "")), int(rel["tag"][1:]) if rel["tag"] else 0
    slow = kind == "cuda" and not any(d.startswith("CUDA") for d in f.get("devices") or [])
    mine = [d.name for d in installed()]
    return {"supported": True, "newest": rel["tag"], "kind": kind, "mb": round(sum(rel["assets"][n]["size"] for n in files) / 1e6),
            "current": f"b{now}" if now else "", "source": f.get("source", ""), "update": bool(files) and (new > now or slow),
            "faster": slow, "installed": mine, "fixed": f.get("source") == "setting",
            "busy": next((t.id for t in tasks.TASKS.values() if t.kind == "llamacpp" and t.status == "running"), "")}


def _unpack(zips: list[Path], dest: Path):
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    for z in zips:
        with zipfile.ZipFile(z) as f:
            for i in f.infolist():
                name = Path(i.filename).name
                if not i.is_dir() and name:  # flat: no path of the archive decides where a file goes
                    with f.open(i) as src, open(dest / name, "wb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)


def _put_away(d: Path):
    """Delete a version, all of it or nothing: a running model holds its files, and half a folder would look installed."""
    old = d.with_name(d.name + ".old")
    try:
        d.rename(old)
    except OSError:
        return False
    shutil.rmtree(old, ignore_errors=True)
    return True


def start_install() -> tasks.Task:
    if not engine.IS_WIN:
        raise ValueError("On this system, set the folder of your own llama.cpp.")
    if any(t.kind == "llamacpp" and t.status == "running" for t in tasks.TASKS.values()):
        raise ValueError("llama.cpp is being downloaded already.")

    async def run(t: tasks.Task):
        engine.BIN_DIR.mkdir(parents=True, exist_ok=True)
        async with hub.only_here(t, engine.BIN_DIR / "download.lock", "Waiting for the download in another Flintbox program"):
            return await load(t)

    async def load(t: tasks.Task):
        t.unit = "B"
        rel = await newest()
        kind, files = choose(rel["tag"], rel["assets"], await asyncio.to_thread(driver_cuda)) if rel["tag"] else ("", [])
        if not files:
            raise RuntimeError("GitHub does not answer, or the newest release has no files for this computer. Try again later.")
        t.title = f"llama.cpp {rel['tag']} ({'CUDA' if kind == 'cuda' else 'Vulkan'})"
        total = sum(rel["assets"][n]["size"] for n in files)
        for left in engine.BIN_DIR.glob("*.old"):
            shutil.rmtree(left, ignore_errors=True)
        load = engine.BIN_DIR / "download"
        load.mkdir(parents=True, exist_ok=True)
        if (free := shutil.disk_usage(load).free) < total * 4 + 1e9:
            raise RuntimeError(f"Not enough disk space: {(total * 4 + 1e9) / 1e9:.1f} GB needed, {free / 1e9:.1f} GB free")
        zips, done = [], 0
        async with httpx.AsyncClient(follow_redirects=True) as c:
            for n in files:
                a, out = rel["assets"][n], load / f"{rel['tag']}-{n}"
                await hub._get(c, f"{FILES}{rel['tag']}/{n}", out, a["size"], t, lambda x, b=done: t.progress(b + x, total, "downloading"),
                               headers={"User-Agent": "Flintbox"})
                t.progress(detail="checking")
                if out.stat().st_size != a["size"] or await asyncio.to_thread(hub._sha256, out, t) != a["sha256"]:
                    out.unlink(missing_ok=True)
                    raise RuntimeError("The download arrived damaged and was deleted. Start it again.")
                zips.append(out)
                done += a["size"]
        t.progress(total, total, "unpacking")
        new, final = engine.BIN_DIR / "unpacking", engine.BIN_DIR / f"{rel['tag']}-{kind}"
        await asyncio.to_thread(_unpack, zips, new)
        t.progress(detail="trying it out")
        devices = await asyncio.to_thread(engine._devices, new / f"llama-server{engine.EXE}", engine._env_for(None, new))
        if kind == "cuda" and not devices:
            shutil.rmtree(new, ignore_errors=True)
            raise RuntimeError("The new llama.cpp does not see the graphics card. The one before is still in use. A newer NVIDIA driver "
                               "usually helps.")
        if final.exists() and not await asyncio.to_thread(_put_away, final):
            raise RuntimeError("This version is in use: stop the running models first.")
        new.replace(final)
        shutil.rmtree(load, ignore_errors=True)
        for d in installed()[2:]:  # the one before is kept, to go back to
            await asyncio.to_thread(_put_away, d)
        f = await asyncio.to_thread(engine.find, True)
        return {"version": f.get("version", ""), "source": f.get("source", ""), "devices": devices}
    return tasks.start("llamacpp", "llama.cpp", run, ref="llama.cpp")


def go_back() -> dict:
    """Delete the newest version fetched here; the one before, or another llama.cpp of this computer, takes its place."""
    have = installed()
    if not have:
        raise ValueError("No llama.cpp was downloaded here.")
    if not _put_away(have[0]):
        raise ValueError("This llama.cpp is in use: stop the running models first.")
    return engine.find(True)
