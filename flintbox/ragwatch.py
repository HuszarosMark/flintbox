"""Folder watcher for knowledge bases: re-index a collection's changed files as soon as they change on disk.

A collection with `watch` on gets one watcher over its local sources (folders, whole drives or single files). It
uses the operating system's change notifications (ReadDirectoryChangesW on Windows, via watchfiles), so an idle
watcher costs nothing and a change does not walk the whole drive: only the changed files are re-extracted and
re-embedded, deleted ones leave the index. A drive or share where notifications do not work is polled instead.

Only one Flintbox process runs the watchers (Flintbox, Flintbox RAG and the VS Code server can run side by side): the one that
holds RAG_DIR/watch.lock. It writes the watchers' state to watch.json, which every app shows.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path

from . import netfolder, rag, tasks

log = logging.getLogger("flintbox.ragwatch")

SYNC_EVERY = 10          # s: pick up collections switched on/off, sources added, drives plugged in
DEBOUNCE_MS = 2500       # changes closer together than this are handled as one batch
POLL_MS = 20000          # fallback polling interval where notifications do not work (some network shares)
RETRY_AFTER = 60         # s: after a failed update (e.g. the embedding server is down) try the same files again

_lock_fh = None
_watchers: dict[str, dict] = {}      # cid -> {"roots", "task", "stop", "state", "error"}
_pending: dict[str, set[str]] = {}   # cid -> changed paths waiting for an update
_drainers: dict[str, asyncio.Task] = {}
_owner = False


def _take_lock() -> bool:
    """Cross-process: True if this process now runs the watchers. The OS drops the lock when the process ends."""
    global _lock_fh
    if _lock_fh is not None:
        return True
    rag.RAG_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(rag.RAG_DIR / "watch.lock", "a+b")  # noqa: SIM115 — held for the life of the process
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False
    _lock_fh = fh
    return True


def _write_state():
    st = {"alive": time.time(), "pid": os.getpid(), "collections": {}}
    for cid, w in _watchers.items():
        st["collections"][cid] = {"state": w["state"], "error": w.get("error", ""), "roots": w["roots"],
                                  "pending": len(_pending.get(cid, ())), "last": w.get("last", 0)}
    tmp = rag.WATCH_FILE.with_suffix(f".{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, rag.WATCH_FILE)
    except OSError:
        pass


def _filter(roots: list[str], cid: str = ""):
    """Only changes the indexer cares about: known document types, or paths without an extension (a folder that
    was moved or deleted). Skips Flintbox's own data, VCS and dependency folders, Office lock files."""
    from watchfiles import Change, DefaultFilter

    files = {os.path.normcase(r) for r in roots if os.path.isfile(r)}
    dirs = [os.path.normcase(r).rstrip("\\/") for r in roots if os.path.normcase(r) not in files]
    data = os.path.normcase(str(rag.RAG_DIR))

    class F(DefaultFilter):
        def __call__(self, change, path: str) -> bool:
            if not super().__call__(change, path):
                return False
            n = os.path.normcase(path)
            if n.startswith(data):
                return False
            if n not in files and not any(n == d or n.startswith(d + os.sep) for d in dirs):
                return False  # e.g. a sibling of a single-file source in the watched parent folder
            root = next((d for d in dirs if n == d or n.startswith(d + os.sep)), None)
            p = Path(path)
            if root is not None and any(part in rag.SKIP_DIRS for part in Path(n[len(root):]).parts):
                return False
            if p.name.startswith(("~$", ".~lock")) or p.suffix.lower() in (".tmp", ".crdownload", ".part"):
                return False
            if change == Change.deleted:
                return True  # may have been a folder, whatever its name: the update drops what was under it
            return n in files or p.suffix.lower() in rag.TEXT_EXT or not p.suffix or p.is_dir() \
                or rag._is_picture(p) and rag.with_pictures(cid)  # "2025.12.01" is a folder

    return F(ignore_dirs=())  # it would also look at the folders above the source


async def _catch_up(cid: str):
    """What changed while nothing was watching. Tried again until it worked: the embedding server may start after Flintbox."""
    while cid in _watchers:
        try:
            t = rag.start_index(cid, local=True)
        except KeyError:  # deleted
            return
        await asyncio.wait({t._task})
        w = _watchers.get(cid)
        if not w:
            return
        if t.status != "failed":
            w["error"] = w.get("missing", "")
            if again := set((t.result or {}).get("retry") or ()):  # open in another program
                _queue(cid, again)
            _write_state()
            return
        w["error"] = f"update failed, retrying: {t.error}"[:300]
        _write_state()
        await asyncio.sleep(RETRY_AFTER)


async def _drain(cid: str):
    """Run updates for the collected paths, one at a time, until nothing is pending."""
    try:
        while _pending.get(cid):
            t = tasks.running("index", cid)
            if t:  # a manual index (or the previous update) is running: let it finish, then do ours
                await asyncio.wait({t._task})
                continue
            paths = _pending.pop(cid)
            try:
                t = rag.start_index(cid, paths=paths)
            except KeyError:  # collection deleted
                return
            await asyncio.wait({t._task})
            w = _watchers.get(cid)
            if t.status == "failed":
                _pending.setdefault(cid, set()).update(paths)
                if w:
                    w["error"] = f"update failed, retrying: {t.error}"[:300]
                _write_state()
                await asyncio.sleep(RETRY_AFTER)
            else:
                if w:
                    w["error"], w["last"] = w.get("missing", ""), time.time()
                    _write_state()
                if again := set(t.result.get("retry") or ()):  # open in another program: a little later
                    if w:
                        w["error"] = f"{len(again)} files could not be read or embedded yet (in use, or the model does not answer), trying again"
                    _pending.setdefault(cid, set()).update(again)
                    await asyncio.sleep(RETRY_AFTER)
    finally:
        _drainers.pop(cid, None)


def _queue(cid: str, paths: set[str]):
    _pending.setdefault(cid, set()).update(paths)
    if cid not in _drainers:
        _drainers[cid] = asyncio.create_task(_drain(cid))


async def _watch(cid: str, roots: list[str], stop: asyncio.Event):
    from watchfiles import awatch

    w = _watchers[cid]
    targets = await asyncio.to_thread(lambda: sorted({str(Path(r).parent) if os.path.isfile(r) else r for r in roots}))
    wanted = await asyncio.to_thread(_filter, roots, cid)
    poll = False
    while not stop.is_set():
        try:
            w["state"], w["error"] = ("polling" if poll else "watching"), w.get("missing", "")
            _write_state()
            async for changes in awatch(*targets, watch_filter=wanted, debounce=DEBOUNCE_MS, step=200,
                                        stop_event=stop, recursive=True, force_polling=poll,
                                        poll_delay_ms=POLL_MS, ignore_permission_denied=True):
                _queue(cid, {p for _, p in changes})
                _write_state()
            return
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — e.g. notifications unsupported on this share, or the drive went away
            log.warning("watcher %s: %s", cid, e)
            if len(await _live(targets)) < len(targets):
                w["state"], w["error"] = "waiting", "a source is not available"
                _write_state()
                return  # the sync loop restarts it when the drive is back
            if poll:
                w["state"], w["error"] = "error", str(e)[:300]
                _write_state()
                await asyncio.sleep(RETRY_AFTER)
            poll = True


def _stop(cid: str):
    w = _watchers.pop(cid, None)
    if w:
        w["stop"].set()
        w["task"].cancel()
        if w.get("catch_up"):
            w["catch_up"].cancel()


ANSWER = 10              # s: how long a source may take to answer; a NAS that is switched off takes up to 45
_asked: dict[str, object] = {}  # source -> the question that Windows has not answered yet


async def _live(roots: list[str]) -> list[str]:
    """The sources that are there now; an unplugged drive must not stop the watching of the others. A NAS that does not answer is not
    waited for, and not asked again before Windows has given up the last question."""
    async def one(r: str) -> bool:
        f = _asked.get(r)
        if f is not None and not f.done():
            return False
        f = _asked[r] = netfolder.ask(netfolder.exists, r)
        try:
            return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(f)), ANSWER)
        except asyncio.TimeoutError:
            return False
    return [r for r, there in zip(roots, await asyncio.gather(*map(one, roots))) if there]


async def _sync():
    wanted: dict[str, list[str]] = {}
    for c in await asyncio.to_thread(rag.list_collections):
        if c["watch"]:
            # uploaded files are Flintbox's own copies: nothing to watch there
            wanted[c["id"]] = sorted(s for s in rag.local_sources(c) if not rag._under(s, str(rag.RAG_DIR)))
    now = set(await _live(sorted({r for roots in wanted.values() for r in roots})))
    for cid in list(_watchers):
        w = _watchers[cid]
        if wanted.get(cid) != w["roots"] or w["task"].done() or [r for r in w["roots"] if r in now] != w.get("live", w["roots"]):
            _stop(cid)
    for cid, roots in wanted.items():
        if cid in _watchers:
            continue
        if not roots:
            _watchers[cid] = {"roots": roots, "task": asyncio.create_task(asyncio.sleep(0)), "stop": asyncio.Event(),
                              "state": "idle", "error": "no folder or file sources (web pages are not watched)"}
            continue
        live = [r for r in roots if r in now]
        if not live:
            _watchers[cid] = {"roots": roots, "live": live, "task": asyncio.create_task(asyncio.sleep(0)), "stop": asyncio.Event(),
                              "state": "waiting", "error": "a source is not available"}
            # recreated on the next sync; task done → restarted once the roots exist
            continue
        stop = asyncio.Event()
        missing = [r for r in roots if r not in live]
        missing = f"not available: {', '.join(missing)}" if missing else ""
        _watchers[cid] = {"roots": roots, "live": live, "stop": stop, "state": "starting", "error": missing, "missing": missing}
        _watchers[cid]["task"] = asyncio.create_task(_watch(cid, live, stop))
        # catch up with whatever changed while nothing was watching (Flintbox closed, drive unplugged, just switched
        # on): one normal incremental index, which skips unchanged files by their modification time and leaves websites alone
        _watchers[cid]["catch_up"] = asyncio.create_task(_catch_up(cid))
    for cid in [c for c in _watchers if c not in wanted]:
        _stop(cid)
    _write_state()


async def run():
    """Started with the server; runs until it stops. Waits for the lock if another Flintbox app holds it."""
    global _owner
    try:
        while True:
            if not _owner:
                _owner = await asyncio.to_thread(_take_lock)
            if _owner:
                try:
                    await _sync()
                except Exception:  # noqa: BLE001
                    log.exception("knowledge base watcher sync failed")
            await asyncio.sleep(SYNC_EVERY)
    except asyncio.CancelledError:
        for cid in list(_watchers):
            _stop(cid)
        raise
