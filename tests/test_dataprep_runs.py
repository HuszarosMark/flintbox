"""Data Prep runs and restoring data: regressions."""
from __future__ import annotations
import asyncio
import sqlite3
from pathlib import Path
import pytest
from flintbox import datafiles, dataprep, train
PARA = "Solar panels turn sunlight into electricity with photovoltaic cells made of silicon. "


@pytest.fixture
def files(monkeypatch, tmp_path):
    monkeypatch.setattr(datafiles, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(datafiles, "FILES", {k: (tmp_path / Path(p).name, n) for k, (p, n) in datafiles.FILES.items()})
    monkeypatch.setattr(datafiles, "NOTICES", [])
    return tmp_path


def _fill(n=3) -> Path:
    path = datafiles.FILES["conversations"][0]
    c = datafiles.open_db("conversations", path, [lambda c: c.execute("CREATE TABLE t(a)")])
    c.executemany("INSERT INTO t VALUES(?)", [(i,) for i in range(n)])
    c.commit()
    c.close()
    return path


def test_a_backup_can_be_restored_over_a_damaged_database(files, monkeypatch):
    """restore() over a damaged file takes the lock a second time (_replace_damaged inside _alone) and gives up."""
    monkeypatch.setattr(datafiles, "_reopened", lambda key: None)
    monkeypatch.setattr(datafiles._alone.__wrapped__, "__defaults__", (1.0,))  # wait 1 s instead of 30 s
    path = _fill()
    b = datafiles.backup("conversations")["file"]
    for end in ("-wal", "-shm"):
        Path(f"{path}{end}").unlink(missing_ok=True)
    path.write_bytes(b"\x00garbage" * 2000)
    try:
        datafiles.restore(b)
    except BlockingIOError as e:
        pytest.fail(f"restoring a good backup over a damaged file was refused: {e}")
    c = sqlite3.connect(path)
    assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    c.close()


def _sources(tmp_path, n=1, size=25) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    for i in range(n):
        (src / f"doc-{i}.txt").write_text(f"Document {i}. " + PARA * size, encoding="utf-8")
    return src


def test_a_new_preparation_does_not_start_while_the_stopped_one_still_works(run, tmp_path, monkeypatch):
    """Stop only sets the status; the run goes on until its model calls return, and a new start into the same
    folder is accepted meanwhile, so two runs write the same files."""
    src = _sources(tmp_path)
    spec = {"type": "continued", "out_dir": str(tmp_path / "out"), "sources": {"files": [str(src)]},
            "quality": {"llm": "all", "min_chars": 50}}

    async def go():
        started, gate = asyncio.Event(), asyncio.Event()

        class Slow:
            model = "slow"

            async def complete(self, messages, **kw):
                if messages[0]["role"] != "system":
                    return {"content": "OK"}
                started.set()
                await gate.wait()
                return {"content": messages[-1]["content"].split("---\n", 1)[-1]}
        monkeypatch.setattr(dataprep, "_llm", lambda choice=None: Slow())
        first = dataprep.start(spec)
        second = None
        try:
            await asyncio.wait_for(started.wait(), 20)
            train.stop_job(first.id)
            assert not first.task.done()  # the stopped run is still working
            try:
                second = dataprep.start(spec)
            except RuntimeError:
                pass
            assert second is None, "a second preparation started into the folder the stopped one still writes to"
        finally:
            gate.set()
            await first.task
            if second:
                await second.task
            train.JOBS_LIVE.clear()
    run(go())


def test_local_documents_are_cleaned_with_the_requests_at_a_time(run, tmp_path):
    """with "Clean with the local model: All text" the local documents are cleaned one after the other, whatever
    "Requests at a time" says (the web pages are cleaned in parallel)."""
    src = _sources(tmp_path, n=8, size=10)

    class Counting:
        model = "counting"
        now = most = 0

        async def complete(self, messages, **kw):
            if messages[0]["role"] != "system":
                return {"content": "OK"}
            Counting.now += 1
            Counting.most = max(Counting.most, Counting.now)
            await asyncio.sleep(0.05)
            Counting.now -= 1
            return {"content": messages[-1]["content"].split("---\n", 1)[-1]}
    spec = {"type": "continued", "sources": {"files": [str(src)]}, "quality": {"llm": "all", "min_chars": 50},
            "model": {"parallel": 4}}
    man = run(dataprep.prepare(spec, tmp_path / "out", train.Job("dataprep", {"name": "e3"}), llm=Counting()))
    assert man["complete"] and man["sources"]["local"]["docs"] == 8
    assert Counting.most >= 2, f"at most {Counting.most} model request(s) at a time for 8 documents with parallel=4"
