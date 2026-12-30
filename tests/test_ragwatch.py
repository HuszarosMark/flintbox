"""Folder watcher (ragwatch): changes on disk reach the index without a manual refresh.

One end-to-end scenario on synthetic files, with the watcher's timings shortened so it runs in a few seconds.
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from flintbox import rag, ragwatch, tasks

TAIL = " is a fruit that appears in this synthetic test document"


async def until(fn, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if asyncio.iscoroutine(v):
            v = await v
        if v:
            return True
        await asyncio.sleep(0.3)
    return False


@pytest.fixture
def fast_watcher(monkeypatch):
    monkeypatch.setattr(ragwatch, "SYNC_EVERY", 1)
    monkeypatch.setattr(ragwatch, "DEBOUNCE_MS", 600)


def test_watcher_follows_changes(tmp_path, fast_watcher, run):
    src = tmp_path / "docs"
    (src / "sub").mkdir(parents=True)
    (src / "node_modules").mkdir()
    (src / "a.txt").write_text("apple banana" + TAIL, encoding="utf-8")
    (src / "b.md").write_text("cherry durian" + TAIL, encoding="utf-8")
    (src / "sub" / "c.txt").write_text("elderberry fig" + TAIL, encoding="utf-8")
    (src / "node_modules" / "x.txt").write_text("grape" + TAIL, encoding="utf-8")

    def titles(cid):
        return sorted(Path(d["path"]).relative_to(src).as_posix() for d in rag.docs(cid))

    async def hits(q, cid):
        return [Path(h["path"]).name for h in await rag.search(q, [cid])]

    async def scenario():
        cid = rag.create_collection("Watched")["id"]
        rag.set_sources(cid, add=[str(src)])
        t = rag.start_index(cid)
        await asyncio.wait({t._task})
        assert titles(cid) == ["a.txt", "b.md", "sub/c.txt"], "node_modules is skipped"

        rag.update_collection(cid, watch=True)
        assert rag.get_collection(cid)["watch"] is True
        runner = asyncio.create_task(ragwatch.run())
        try:
            assert await until(lambda: (rag.watch_state(cid) or {}).get("state") == "watching")
            await until(lambda: not tasks.running("index", cid) and not ragwatch._pending.get(cid)
                        and cid not in ragwatch._drainers)
            before = len([x for x in tasks.TASKS.values() if x.ref == cid])
            await asyncio.sleep(1)

            # an edited file is re-indexed on its own, as a targeted one-file update
            (src / "a.txt").write_text("apple zebra" + TAIL, encoding="utf-8")
            assert await until(lambda: hits("zebra", cid))
            upd = [x for x in tasks.TASKS.values() if x.ref == cid][before:]
            assert upd and upd[-1].title.startswith("Updating") and upd[-1].result.get("files") == 1

            # new and deleted files; skipped folders and Office lock files stay out
            (src / "d.txt").write_text("kiwi lemon" + TAIL, encoding="utf-8")
            (src / "b.md").unlink()
            (src / "node_modules" / "y.txt").write_text("mango" + TAIL, encoding="utf-8")
            (src / "~$lock.docx").write_text("x" + TAIL, encoding="utf-8")
            assert await until(lambda: titles(cid) == ["a.txt", "d.txt", "sub/c.txt"])

            shutil.rmtree(src / "sub")
            assert await until(lambda: titles(cid) == ["a.txt", "d.txt"])

            (src / "new").mkdir()
            (src / "new" / "e.txt").write_text("nectarine" + TAIL, encoding="utf-8")
            (src / "d.txt").rename(src / "new" / "d2.txt")
            assert await until(lambda: titles(cid) == ["a.txt", "new/d2.txt", "new/e.txt"])
            assert "d2.txt" in await hits("kiwi", cid)

            # switching watch off stops that collection's watcher
            rag.update_collection(cid, watch=False)
            assert await until(lambda: cid not in ragwatch._watchers)
        finally:
            runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)

        # a manual refresh while the folder is unavailable (unplugged drive) keeps the documents
        away = tmp_path / "docs_away"
        src.rename(away)
        t = rag.start_index(cid)
        await asyncio.wait({t._task})
        assert len(rag.docs(cid)) == 3 and "not found" in t.result["errors"][0]
        away.rename(src)

    run(scenario())


def test_only_one_process_watches(data_home):
    """The lock lets one process (the desktop app or the RAG app, whichever started first) do the watching."""
    assert ragwatch._take_lock() is True
    code = ("import os,sys;os.environ['FLINTBOX_HOME']=sys.argv[1];"
            "from flintbox import ragwatch;print(ragwatch._take_lock())")
    r = subprocess.run([sys.executable, "-c", code, str(data_home)], capture_output=True, text=True,
                       cwd=str(Path(__file__).resolve().parent.parent))
    assert r.stdout.strip() == "False", r.stderr


def test_a_missing_drive_does_not_stop_the_other_folders(tmp_path, run):
    there = tmp_path / "there"
    there.mkdir()
    assert run(ragwatch._live([str(there), str(tmp_path / "unplugged")])) == [str(there)]
