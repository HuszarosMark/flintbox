"""Second look at search results: a small model reads the question together with each of the first passages and sorts
them by how well they answer it. It runs in its own llama-server on the processor, so the graphics card stays free for
the chat model, starts with the first search and stops when it is idle. Without it, search works as before."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import socket
import subprocess
import time
from pathlib import Path

import httpx

from . import config, tasks
from .config import DATA_DIR

log = logging.getLogger("flintbox.rerank")
# Apache-2.0, multilingual. A changed file in the repository does not match the checksum and is refused.
MODEL = {"repo": "gpustack/bge-reranker-v2-m3-GGUF", "path": "bge-reranker-v2-m3-Q4_K_M.gguf",
         "lfs": {"size": 438376864, "oid": "e186a244ed455b4ab66ec64339ce7427a6ae13f5c0b5e544de96e50f0f8b3673"}}
FOLDER = DATA_DIR / "rag" / "models"
FIRST = 24          # passages it reads at most; what takes time is the text, so of long passages it reads fewer,
LEAST = 12          # but so many always
TEXT = 9600         # characters in all
IDLE = 600          # s
RETRY = 300         # s without it after a failure
_s: dict = {"p": None, "url": "", "key": "", "used": 0.0, "off_until": 0.0}
_lock: asyncio.Lock | None = None
_loop = None


def path() -> Path:
    return FOLDER / MODEL["path"]


def installed() -> bool:
    return path().exists() and path().stat().st_size == MODEL["lfs"]["size"]


def enabled() -> bool:
    return (config.load().get("rag") or {}).get("rerank", True) is not False


def status() -> dict:
    from . import policy
    t = tasks.running("download", "rerank")
    return {"installed": installed(), "enabled": enabled(), "size_mb": round(MODEL["lfs"]["size"] / 1e6), "allowed": policy.hub_allowed(),
            "model": MODEL["repo"], "task": t.info() if t else None}


def start_download() -> tasks.Task:
    async def run(t: tasks.Task):
        from . import hub
        path().parent.mkdir(parents=True, exist_ok=True)
        async with hub.only_here(t, path().parent / ".rerank.lock", "Waiting for the download in another Flintbox program"):
            await hub.fetch(t, [(MODEL["repo"], MODEL, path())])
        _s["off_until"] = 0.0
        return {"name": "Result ranking for knowledge bases"}
    return tasks.running("download", "rerank") or tasks.start("download", "Result ranking for knowledge bases", run, ref="rerank")


def use(url: str):
    """A llama-server that is already running with --reranking (scripts/rag_eval)."""
    _s.update(url=url.rstrip("/"), key="", p=None)


async def _up() -> bool:
    global _lock, _loop
    if _loop is not asyncio.get_running_loop():
        _loop, _lock = asyncio.get_running_loop(), asyncio.Lock()
    async with _lock:
        if _s["url"] and (_s["p"] is None or _s["p"].poll() is None):
            return True
        if not installed() or time.time() < _s["off_until"]:
            return False
        from . import engine
        f = await asyncio.to_thread(engine.find)
        if not f.get("server"):
            return False
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        key = secrets.token_urlsafe(24)
        env = {**engine._env_for(None, Path(f["dir"])), "CUDA_VISIBLE_DEVICES": "", "LLAMA_API_KEY": key}
        env.pop("GGML_BACKEND_PATH", None)
        if _s["p"] and _s["p"].poll() is None:  # one that never became ready
            stop()
        cmd = [f["server"], "-m", str(path()), "--reranking", "--device", "none", "-ngl", "0", "--host", "127.0.0.1",
               "--port", str(port), "-c", "8192", "-b", "2048", "-ub", "2048", "-np", "4",
               "-t", str(max(1, min(8, (os.cpu_count() or 4) // 2)))]
        engine.LOGS.mkdir(parents=True, exist_ok=True)
        with open(engine.LOGS / "rerank.log", "wb") as fh:
            p = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                                 creationflags=subprocess.CREATE_NO_WINDOW if engine.IS_WIN else 0)
        _s.update(p=p, url="", key=key, used=time.time())  # not idle while it loads
        end = time.time() + 45
        try:
            while time.time() < end and p.poll() is None:
                if await engine._healthy(port):
                    _s["url"] = f"http://127.0.0.1:{port}"
                    return True
                await asyncio.sleep(0.3)
            raise RuntimeError("the ranking model did not start, see logs/rerank.log")
        except BaseException:  # also when the user stopped the question: nobody would know this process any more
            stop()
            raise


def first(passages: list[str]) -> int:
    """How many of the passages it reads."""
    n = used = 0
    for p in passages[:FIRST]:
        used += min(len(p), 2400)
        if n >= LEAST and used > TEXT:
            break
        n += 1
    return n


async def order(query: str, passages: list[str]) -> list[int] | None:
    """The passages' positions, best first. None: not installed, switched off or not working – keep the order."""
    if len(passages) < 2 or not enabled():
        return None
    try:
        if not await _up():
            return None
        _s["used"] = time.time()
        async with httpx.AsyncClient(timeout=60, trust_env=False) as c:
            r = await c.post(_s["url"] + "/v1/rerank", json={"query": query[:1000], "documents": [_short(p) for p in passages]},
                             headers={"Authorization": f"Bearer {_s['key']}"} if _s["key"] else {})
            r.raise_for_status()
            got = {int(x["index"]): float(x["relevance_score"]) for x in r.json()["results"]}
        _s["used"] = time.time()
        if set(got) != set(range(len(passages))):
            raise RuntimeError("incomplete answer")
        return sorted(got, key=lambda i: -got[i])
    except (httpx.HTTPError, RuntimeError, OSError, ValueError, KeyError, TypeError) as e:
        log.warning("results are not re-ranked for %d minutes: %s", RETRY // 60, e)
        _s["off_until"] = time.time() + RETRY
        if _s["p"]:
            stop()
        return None


def _short(p: str) -> str:
    return re.sub(r"\s+", " ", p)[:2400]  # one passage has to fit into a quarter of the context


def idle_check(now: float | None = None):
    if _s["p"] and (now or time.time()) - _s["used"] > IDLE:
        stop()


def stop():
    p = _s["p"]
    _s.update(p=None, url="", key="")
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
