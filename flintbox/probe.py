"""Model inspector: look inside a language model – live neuron activations, attention patterns, weight maps.

The work happens in probe_script.py, a long-lived worker in the training environment that runs on the CPU only
(so it never disturbs a training run on the GPU). This module starts it, talks to it and finds models to open.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path

import httpx

from . import hub, insight, train
from .config import DATA_DIR

SCRIPT = Path(__file__).parent / "probe_script.py"
IDLE_S = 15 * 60  # the worker (and the model in its RAM) goes away after this much quiet time


class Worker:
    def __init__(self):
        self.proc: asyncio.subprocess.Process | None = None
        self.lock = asyncio.Lock()
        self.opened: dict | None = None  # {"kind", "path", "info"}
        self.last = 0.0
        self.booting = False  # started, but not ready yet
        self.reaper: asyncio.Task | None = None
        self.back: dict | None = None  # what the page shows; the worker may have been stopped since

    async def _start(self):
        py = train.env_python()
        if not py.exists():
            raise RuntimeError("The inspector needs the training environment – install it in Flintbox Model Builder › Adapt a model › Training environment.")
        env = train._child_env()
        conv = train.converter_dir() / "gguf-py"
        if conv.exists():
            env["FLINTBOX_GGUF_PY"] = str(conv)
        (DATA_DIR / "logs").mkdir(parents=True, exist_ok=True)
        log = open(DATA_DIR / "logs" / "inspector.log", "ab")  # noqa: SIM115
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}  # CREATE_NO_WINDOW
        self.proc = await asyncio.create_subprocess_exec(str(py), str(SCRIPT), stdin=asyncio.subprocess.PIPE,
                                                         stdout=asyncio.subprocess.PIPE, stderr=log, env=env,
                                                         limit=64 * 2**20, **kw)
        self.opened = None
        self.booting = True
        await self._booted()
        if not self.reaper or self.reaper.done():
            self.reaper = asyncio.create_task(self._reap())

    async def _booted(self):
        """Wait for its "ready". When that takes too long, the next question waits on: the line must not be taken for an answer."""
        if self.booting:
            try:
                await self._read(120)
            except asyncio.TimeoutError:
                raise RuntimeError("The inspector is still starting. Try again in a moment.") from None
            self.booting = False

    async def _read(self, timeout: float) -> dict:
        while True:
            line = await asyncio.wait_for(self.proc.stdout.readline(), timeout)
            if not line:
                self.proc = self.opened = None
                raise RuntimeError("The inspector stopped unexpectedly – see ~/.flintbox/logs/inspector.log")
            if line.startswith(b"@@"):
                return json.loads(line[2:].decode("utf-8"))

    async def call(self, msg: dict, timeout: float = 600) -> dict:
        async with self.lock:
            fresh = self.proc is None or self.proc.returncode is not None or self.booting
            if self.proc is not None and self.proc.returncode is None:
                await self._booted()
            if fresh:
                if self.proc is None or self.proc.returncode is not None:
                    await self._start()
                if self.back and msg.get("cmd") != "load":  # it was stopped while idle: open the same model again first
                    self.proc.stdin.write((json.dumps({"cmd": "load", "kind": self.back["kind"], "path": self.back["path"]}, ensure_ascii=False)
                                           + "\n").encode("utf-8"))
                    await self.proc.stdin.drain()
                    r = await self._read(900)
                    if not r.get("ok"):
                        raise RuntimeError(r.get("error") or "The model could not be opened again")
                    self.opened = self.back
            self.last = time.time()
            self.proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
            await self.proc.stdin.drain()
            try:
                r = await self._read(timeout)
            except asyncio.TimeoutError:
                self.stop()
                raise RuntimeError("The inspector did not answer in time") from None
            self.last = time.time()
            if not r.get("ok"):
                raise RuntimeError(r.get("error") or "Inspector error")
            return r["result"]

    def stop(self):
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass
        self.proc, self.opened, self.booting = None, None, False

    async def _reap(self):
        while self.proc is not None:
            await asyncio.sleep(60)
            if self.proc is not None and time.time() - self.last > IDLE_S and not self.lock.locked():
                self.stop()


W = Worker()


def _hf_cached() -> list[dict]:
    roots = [os.environ.get("HF_HUB_CACHE"), os.environ.get("HF_HOME") and str(Path(os.environ["HF_HOME"]) / "hub"),
             str(Path.home() / ".cache" / "huggingface" / "hub")]
    out, seen = [], set()
    for r in filter(None, roots):
        for d in sorted(Path(r).glob("models--*")):
            repo = d.name[8:].replace("--", "/")
            if repo in seen:
                continue
            snaps = sorted((d / "snapshots").glob("*"), key=lambda p: -p.stat().st_mtime) if (d / "snapshots").exists() else []
            for s in snaps:
                if (s / "config.json").exists() and list(s.glob("*.safetensors")):
                    out.append({"label": repo, "path": str(s), "kind": "hf", "group": "Hugging Face (downloaded)"})
                    seen.add(repo)
                    break
    return out


async def _ollama_gguf() -> list[dict]:
    out = []
    st = await hub.ollama_status()
    async with httpx.AsyncClient(timeout=10, trust_env=False) as c:
        for name in st.get("models", [])[:40]:
            try:
                r = await c.post(hub.OLLAMA + "/api/show", json={"model": name})
                m = re.search(r"^FROM\s+(.+\.gguf|.+sha256[-:][0-9a-f]+)\s*$", r.json().get("modelfile", ""), re.M | re.I)
                if m and Path(m.group(1).strip()).exists():
                    out.append({"label": name, "path": m.group(1).strip(), "kind": "gguf", "group": "Ollama"})
            except Exception:  # noqa: BLE001
                continue
    return out


async def sources() -> dict:
    """Models the inspector can open: built and trained ones, downloaded Hugging Face models, GGUF files."""
    items = []
    for m in await asyncio.to_thread(train.my_models):
        for f in m.get("files", []):
            if f["kind"] == "model":
                items.append({"label": m["name"], "path": f["path"], "kind": "hf", "group": "My models (built)"})
            elif f["kind"] == "gguf":
                items.append({"label": f"{m['name']} · {Path(f['path']).name}", "path": f["path"], "kind": "gguf",
                              "group": "My models (GGUF)"})
    items += await asyncio.to_thread(_hf_cached)
    items += [{"label": f"{x['repo']} · {Path(x['path']).name}", "path": x["path"], "kind": "gguf", "group": "Flintbox engine (GGUF)"}
              for x in hub.local_models()]
    items += await _ollama_gguf()
    return {"items": items, "opened": W.opened and {k: W.opened[k] for k in ("kind", "path", "label")},
            "env": train.env_python().exists()}


def kind_of(path: str) -> str:
    p = Path(path)
    if p.is_file() and (p.suffix.lower() == ".gguf" or "sha256" in p.name):
        return "gguf"
    if p.is_dir() and (p / "config.json").exists():
        return "hf"
    if p.is_dir() and list(p.glob("*.gguf")):
        return "gguf"
    raise RuntimeError("Choose a model folder (config.json + safetensors) or a .gguf file")


async def open_model(path: str, label: str = "") -> dict:
    path = path.strip().strip('"')
    if re.fullmatch(r"[\w.\-]+/[\w.\-]+", path) and not Path(path).exists():  # a Hugging Face repo id
        snap = insight._hf_cache_dir(path)
        if not snap:
            raise RuntimeError(f"{path} is not downloaded – download it in the Models hub first")
        path = str(snap)
    kind = kind_of(path)
    if kind == "gguf" and Path(path).is_dir():
        path = str(sorted(Path(path).glob("*.gguf"))[0])
    if W.opened and W.opened["path"] == path:
        return W.opened["info"]
    info = await W.call({"cmd": "load", "kind": kind, "path": path}, timeout=900)
    W.opened = W.back = {"kind": kind, "path": path, "label": label or info.get("name", ""), "info": info}
    return info


async def weights(name: str, expert: int = 0) -> dict:
    return await W.call({"cmd": "weights", "name": name, "expert": expert}, timeout=300)


async def run(text: str) -> dict:
    return await W.call({"cmd": "run", "text": text[:2000]}, timeout=300)


async def layer(i: int) -> dict:
    return await W.call({"cmd": "layer", "layer": i}, timeout=120)


async def lens() -> dict:
    return await W.call({"cmd": "lens"}, timeout=600)
