"""Folders of a NAS or another computer as sources of a knowledge base: what is typed, what goes wrong, and above all that
a NAS that is switched off, slow or lost in the middle of a run never costs documents and never freezes the program.

A NAS that disappears is a folder that is renamed at the worst moment; one that is slow is os.stat with a wait. The tests at the
end use a real network share of this computer (\\\\localhost\\C$), where Windows offers it."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flintbox import auth, doctext, netfolder, rag, ragwatch, server, tasks

pytestmark = [pytest.mark.skipif(sys.platform != "win32", reason="network paths of Windows"),
              pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")]
TEXT = "The {0} of the machine is described in this synthetic document about the {0}, long enough to be indexed. "


@pytest.fixture
def nas(tmp_path):
    """(knowledge base, folder) with four documents, two of them in a subfolder."""
    src = tmp_path / "nas" / "docs"
    (src / "sub").mkdir(parents=True)
    for name in ("alpha.md", "bravo.md", "sub/charlie.md", "sub/delta.md"):
        (src / name).write_text(TEXT.format(Path(name).stem) * 3, encoding="utf-8")
    cid = rag.create_collection(f"Nas {tmp_path.name}")["id"]
    rag.set_sources(cid, add=[str(src)])
    yield cid, src
    rag.delete_collection(cid)


ALL = ["alpha.md", "bravo.md", "charlie.md", "delta.md"]


def names(cid):
    return sorted(d["title"] for d in rag.docs(cid))


async def index(cid, **kw):
    t = rag.start_index(cid, **kw)
    await asyncio.wait({t._task})
    return t


def off(src: Path):
    os.rename(src.parent, src.parent.with_name("switched-off"))


def on(src: Path):
    os.rename(src.parent.with_name("switched-off"), src.parent)


async def longest_pause(work) -> tuple[float, object]:
    """How long the program stood still while `work` ran: nothing else is answered in that time."""
    worst, done = 0.0, asyncio.ensure_future(work)
    while not done.done():
        t = time.perf_counter()
        await asyncio.sleep(0.01)
        worst = max(worst, time.perf_counter() - t)
    return worst, done.result()


@pytest.fixture
def slow(monkeypatch):
    """slow(folder, seconds): Windows waits so long before it says that this computer does not answer. Returns the questions."""
    real, asked = os.stat, []

    def make(folder, seconds):
        def stat(p, *a, **k):
            if isinstance(p, (str, os.PathLike)) and str(p).lower().startswith(str(folder).lower()):
                asked.append(str(p))
                time.sleep(seconds)
                raise OSError(0, "The network path was not found", str(p), 53)
            return real(p, *a, **k)
        monkeypatch.setattr(os, "stat", stat)
        return asked
    return make


# ---------------------------------------------------------------- what is typed
@pytest.mark.parametrize("typed, path", [
    (r"\\nas\docs", r"\\nas\docs"),
    (r"  \\nas\docs\  ", r"\\nas\docs"),
    ("//nas/docs/2025", r"\\nas\docs\2025"),
    (r'"\\nas\My Documents\Größe és ár"', r"\\nas\My Documents\Größe és ár"),
    ("smb://nas/docs/a%20b", r"\\nas\docs\a b"),
    ("SMB://nas.local/docs", r"\\nas.local\docs"),
    ("file://nas/docs", r"\\nas\docs"),
    (r"\\192.168.0.20\docs\\sub", r"\\192.168.0.20\docs\sub"),
    (r"\\nas\docs\a\..\b", r"\\nas\docs\b"),
    ("Z:", "Z:\\"),
    ("z:/docs/", r"z:\docs"),
    ("file:///C:/docs", r"C:\docs"),
    (r"\\nas\100%25", r"\\nas\100%25"),
])
def test_the_usual_ways_to_write_a_network_folder(typed, path):
    assert netfolder.clean(typed) == path
    assert netfolder.clean(path) == path


@pytest.mark.parametrize("typed, says", [
    ("", "Enter"), ("   ", "Enter"), (r"\\nas", "shared folder"), ("\\\\nas\\", "shared folder"), ("smb://nas", "shared folder"),
    (r"\nas\docs", "two backslashes"), ("nas/docs", "two backslashes"), ("docs", "two backslashes"), ("C:docs", "two backslashes"),
    ("https://nas.local/docs", "website"), ("smb://me:secret@nas/docs", "password"), (r"\\nas@SSL\docs", "password"),
    (r"\\?\C:\docs", "two backslashes"), (r"\\.\PhysicalDrive0", "two backslashes"), (r"\\nas\do|cs", "not allowed"), (r"\\nas\docs\*.pdf", "not allowed"),
    (r"\\nas\..", "shared folder"), (r"\\..\docs", "shared folder"), ("\\\\nas\\docs\nx", "not allowed"),
])
def test_what_is_no_network_folder_is_refused_with_a_hint(typed, says):
    with pytest.raises(ValueError, match=says) as e:
        netfolder.clean(typed)
    assert "secret" not in str(e.value)


# ---------------------------------------------------------------- what Windows answers
@pytest.mark.parametrize("code, says", [
    (53, "does not answer"), (1231, "does not answer"), (64, "does not answer"), (121, "does not answer"), (67, "no shared folder"), (3, "does not exist"), (2, "does not exist"),
    (5, "may not read"), (1326, "Remember my credentials"), (86, "Remember my credentials"), (1219, "another user name"), (1272, "guest"),
    (384, "SMB 1"), (1234567, "1234567")])
def test_every_answer_of_windows_becomes_a_sentence(run, monkeypatch, code, says):
    def stat(p, *a, **k):
        raise OSError(0, f"error {code}", str(p), code)
    with monkeypatch.context() as m:
        m.setattr(os, "stat", stat)
        with pytest.raises(ValueError, match=says) as e:
            run(netfolder.check(r"\\nas\docs"))
    assert "nas" in str(e.value)


def test_a_folder_that_may_be_seen_but_not_opened_is_refused(run, monkeypatch, tmp_path):
    def scandir(p="."):
        raise PermissionError(13, "Access is denied", str(p), 5)
    with monkeypatch.context() as m:
        m.setattr(os, "scandir", scandir)
        with pytest.raises(ValueError, match="may not read"):
            run(netfolder.check(str(tmp_path)))


def test_a_nas_that_does_not_answer_is_not_waited_for_long(run, slow, monkeypatch):
    slow(r"\\nas", 3)
    monkeypatch.setattr(netfolder, "WAIT", 0.5)

    async def go():
        t = time.perf_counter()
        with pytest.raises(ValueError, match="does not answer"):
            await netfolder.check(r"\\nas\docs")
        return time.perf_counter() - t
    pause, took = run(longest_pause(go()))
    assert took < 1.5 and pause < 0.4


# ---------------------------------------------------------------- a NAS that is off when a run begins
def test_the_program_goes_on_while_a_run_waits_for_a_nas(nas, run, slow):
    cid, src = nas
    assert run(index(cid)).status == "done" and names(cid) == ALL
    slow(src, 0.7)
    pause, t = run(longest_pause(index(cid)))
    assert t.status == "done" and names(cid) == ALL
    assert "not available" in " ".join(t.result["errors"])
    assert pause < 0.4, f"the program stood still for {pause:.1f} s"


def test_a_nas_that_wants_a_new_password_keeps_its_documents(nas, run, monkeypatch):
    """Windows' answer is no "file not found" then; the run ended with an error, and other sources were not read."""
    cid, src = nas
    run(index(cid))
    more = src.parent.parent / "local"
    more.mkdir()
    (more / "echo.md").write_text(TEXT.format("echo") * 3, encoding="utf-8")
    rag.set_sources(cid, add=[str(more)])
    real = os.stat

    def stat(p, *a, **k):
        if isinstance(p, (str, os.PathLike)) and str(p).startswith(str(src)):
            raise OSError(0, "The user name or password is incorrect", str(p), 1326)
        return real(p, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "stat", stat)
        t = run(index(cid))
    assert t.status == "done", t.error
    assert names(cid) == sorted([*ALL, "echo.md"])


def test_the_watcher_does_not_freeze_the_program(nas, run, slow, monkeypatch):
    cid, src = nas
    run(index(cid))
    rag.update_collection(cid, watch=True)
    asked = slow(src, 0.8)
    for name, value in {"_watchers": {}, "_pending": {}, "_drainers": {}, "ANSWER": 0.2}.items():
        monkeypatch.setattr(ragwatch, name, value)

    async def go():
        for _ in range(3):  # three rounds: the question that is still open is not asked again
            await ragwatch._sync()
        state = ragwatch._watchers[cid]["state"]
        for c in list(ragwatch._watchers):
            ragwatch._stop(c)
        return state
    pause, state = run(longest_pause(go()))
    assert pause < 0.4 and state == "waiting" and len(asked) == 1, (pause, state, asked)
    assert names(cid) == ALL


# ---------------------------------------------------------------- a NAS that is lost in the middle
@pytest.mark.parametrize("after", [1, 2, 3, 4])
def test_documents_stay_when_the_nas_is_lost_while_its_files_are_listed(nas, run, monkeypatch, after):
    cid, src = nas
    run(index(cid))
    real, seen = rag._wanted, []

    def wanted(f, root=None):
        seen.append(f)
        if len(seen) == after:
            off(src)
        return real(f, root)
    monkeypatch.setattr(rag, "_wanted", wanted)
    t = run(index(cid))
    monkeypatch.undo()
    assert len(seen) >= after and names(cid) == ALL
    assert t.status == "done" and any("not available" in e for e in t.result["errors"]), t.result
    on(src)
    (src / "alpha.md").unlink()
    run(index(cid))
    assert names(cid) == ALL[1:]  # it is back: what is really deleted goes


@pytest.mark.parametrize("times, code", [(1, 64), (99, 64), (99, 53), (99, 5)])
def test_a_file_that_cannot_be_asked_for_is_not_a_deleted_one(nas, run, monkeypatch, times, code):
    """A bad connection: one file gives an error, once or every time, while the folder itself answers."""
    cid, src = nas
    run(index(cid))
    real, failed = os.stat, []

    def stat(p, *a, **k):
        if isinstance(p, (str, os.PathLike)) and str(p).endswith("bravo.md") and len(failed) < times:
            failed.append(p)
            raise OSError(0, "The specified network name is no longer available", str(p), code)
        return real(p, *a, **k)
    monkeypatch.setattr(os, "stat", stat)
    run(index(cid))
    monkeypatch.undo()
    assert failed and names(cid) == ALL


def test_a_run_ends_soon_when_the_nas_is_lost_while_it_reads(nas, run, monkeypatch):
    """Not one long wait and one error for each of thousands of files; the rest is indexed next time."""
    cid, src = nas
    for i in range(40):
        (src / f"more{i:02}.md").write_text(TEXT.format(f"item{i}") * 3, encoding="utf-8")
    real, read = doctext.extract, []

    def extract(f, *a, **k):
        read.append(f)
        if len(read) == 3:
            off(src)
        return real(f, *a, **k)
    monkeypatch.setattr(doctext, "extract", extract)
    t = run(index(cid))
    monkeypatch.undo()
    assert t.status == "done" and len(read) == 3 and len(t.result["errors"]) <= 2, (len(read), t.result)
    assert len(names(cid)) == 2
    on(src)
    t = run(index(cid))
    assert len(names(cid)) == 44 and not t.result["errors"]


def test_a_lost_nas_is_not_a_folder_whose_files_were_deleted(nas, run, monkeypatch):
    """The watcher reports every file as deleted when the share goes away between two of its questions."""
    cid, src = nas
    run(index(cid))
    real = rag.docs

    def docs(c):
        monkeypatch.setattr(rag, "docs", real)
        off(src)
        return real(c)
    paths = {d["path"] for d in rag.docs(cid)} | {str(src / "sub")}
    monkeypatch.setattr(rag, "docs", docs)
    run(index(cid, paths=paths))
    assert names(cid) == ALL
    on(src)
    (src / "bravo.md").unlink()
    run(index(cid, paths={str(src / "bravo.md")}))
    assert names(cid) == ["alpha.md", "charlie.md", "delta.md"]


def test_what_is_really_deleted_still_leaves_the_index(nas, run):
    cid, src = nas
    run(index(cid))
    for f in (src / "sub").iterdir():
        f.unlink()
    (src / "sub").rmdir()
    (src / "alpha.md").unlink()
    t = run(index(cid))
    assert names(cid) == ["bravo.md"] and t.result["removed"] == 3 and not t.result["errors"]


# ---------------------------------------------------------------- one folder, one source
def test_one_folder_in_two_spellings_is_one_source(nas, tmp_path):
    cid, src = nas
    rag.set_sources(cid, add=[str(src).upper(), str(src) + "\\", str(src).replace("\\", "/")])
    assert rag.get_collection(cid)["sources"] == [str(src)]
    rag.set_sources(cid, add=[r"\\NAS\Docs", r"\\nas\docs", r"\\nas\docs2", "https://a.test/X", "https://a.test/x"])
    assert rag.get_collection(cid)["sources"] == [str(src), r"\\NAS\Docs", r"\\nas\docs2", "https://a.test/X", "https://a.test/x"]


# ---------------------------------------------------------------- the server
@pytest.fixture
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:7860", headers={auth.HEADER: auth.token()}) as c:
        yield c


def test_the_page_gets_the_path_or_the_reason(client, tmp_path):
    (tmp_path / "Két szó").mkdir()
    r = client.post("/api/rag/folder", json={"path": f'"{tmp_path}\\Két szó\\"'})
    assert (r.status_code, r.json()) == (200, {"path": str(tmp_path / "Két szó")})
    r = client.post("/api/rag/folder", json={"path": str(tmp_path / "missing")})
    assert r.status_code == 400 and "does not exist" in r.json()["detail"]
    for bad in ({}, {"path": None}, {"path": 7}, {"path": r"\\nas"}):
        assert client.post("/api/rag/folder", json=bad).status_code == 400, bad


def test_only_a_file_that_can_be_read_is_taken(run, tmp_path):
    (tmp_path / "a.md").write_text("text", encoding="utf-8")
    (tmp_path / "a.zip").write_bytes(b"PK\0\0")
    assert run(netfolder.check(str(tmp_path / "a.md"))) is None
    with pytest.raises(ValueError, match="cannot be read"):
        run(netfolder.check(str(tmp_path / "a.zip")))


# ---------------------------------------------------------------- a real share
def _share(p: Path) -> str:
    return rf"\\localhost\{p.drive[0]}$" + str(p)[2:]


@pytest.fixture
def share(tmp_path):
    p = _share(tmp_path)
    if not os.path.isdir(p):
        pytest.skip("this computer offers no network share to itself")
    return p


def test_a_real_share_from_the_field_to_the_answer(share, tmp_path, run, client):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "pump.md").write_text(TEXT.format("zebra pump") * 3, encoding="utf-8")
    path = client.post("/api/rag/folder", json={"path": share.replace("\\", "/") + "/"}).json()["path"]
    assert path == share
    cid = rag.create_collection(f"Share {tmp_path.name}")["id"]
    try:
        rag.set_sources(cid, add=[path])
        run(index(cid))
        assert [h["path"] for h in run(rag.search("zebra pump", [cid]))] == [share + r"\sub\pump.md"]
        (tmp_path / "sub" / "pump.md").unlink()
        (tmp_path / "valve.md").write_text(TEXT.format("quagga valve") * 3, encoding="utf-8")
        run(index(cid))
        assert names(cid) == ["valve.md"]
        rag.set_sources(cid, remove=[path])
        assert names(cid) == []
    finally:
        rag.delete_collection(cid)


def test_wrong_names_on_a_real_computer(share, run):
    with pytest.raises(ValueError, match="no shared folder"):
        run(netfolder.check(r"\\localhost\no-such-share-xyz"))
    with pytest.raises(ValueError, match="does not exist"):
        run(netfolder.check(share + r"\missing"))


def test_changes_on_a_real_share_are_noticed(share, tmp_path, run, monkeypatch):
    for name, value in {"SYNC_EVERY": .3, "DEBOUNCE_MS": 200, "_owner": True, "_watchers": {}, "_pending": {}, "_drainers": {}}.items():
        monkeypatch.setattr(ragwatch, name, value)
    (tmp_path / "a.md").write_text(TEXT.format("apple") * 3, encoding="utf-8")
    cid = rag.create_collection(f"Watched share {tmp_path.name}")["id"]
    rag.set_sources(cid, add=[share])
    rag.update_collection(cid, watch=True)

    async def until(ok):
        end = time.time() + 15
        while time.time() < end and not ok():
            await asyncio.sleep(.1)
        assert ok(), names(cid)

    async def go():
        w = asyncio.create_task(ragwatch.run())
        try:
            await until(lambda: names(cid) == ["a.md"] and not tasks.running("index", cid))
            await until(lambda: json.loads(rag.WATCH_FILE.read_text(encoding="utf-8"))["collections"][cid]["state"] == "watching")
            await asyncio.sleep(1)
            (tmp_path / "b.md").write_text(TEXT.format("banana") * 3, encoding="utf-8")
            await until(lambda: names(cid) == ["a.md", "b.md"])
            (tmp_path / "a.md").unlink()
            await until(lambda: names(cid) == ["b.md"])
        finally:
            w.cancel()
            await asyncio.wait({w})
            while t := tasks.running("index", cid):
                await asyncio.wait({t._task})
    try:
        run(go())
    finally:
        rag.delete_collection(cid)
