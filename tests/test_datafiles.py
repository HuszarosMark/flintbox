"""datafiles: schema versions, backups, and what happens to damaged files. Every test works on files of its own."""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flintbox import auth, config, datafiles, rag, store
from flintbox.server import app


@pytest.fixture
def files(monkeypatch, tmp_path):
    """The four data files in a folder of this test, all empty."""
    monkeypatch.setattr(datafiles, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(datafiles, "FILES", {k: (tmp_path / Path(p).name, n) for k, (p, n) in datafiles.FILES.items()})
    monkeypatch.setattr(datafiles, "NOTICES", [])
    return tmp_path


def one(c):
    c.execute("CREATE TABLE t(a)")


def two(c):
    datafiles.add_columns(c, "t", {"b": "TEXT DEFAULT 'x'"})


def broken(c):
    c.execute("INSERT INTO t(a) VALUES('half')")
    c.execute("CREATE TABLE leftover(a)")
    raise RuntimeError("power cut")


def open_(files, migrations, key="conversations"):
    return datafiles.open_db(key, datafiles.FILES[key][0], migrations)


def fill(files, n=3):
    c = open_(files, [one])
    c.executemany("INSERT INTO t VALUES(?)", [(i,) for i in range(n)])
    c.commit()
    c.close()
    return datafiles.FILES["conversations"][0]


def damage(path: Path):
    for end in ("-wal", "-shm"):
        Path(f"{path}{end}").unlink(missing_ok=True)
    path.write_bytes(b"\x00garbage" * 2000)


def test_a_migration_keeps_the_data_and_makes_a_backup_first(files):
    fill(files)
    c = open_(files, [one, two])
    assert [tuple(r) for r in c.execute("SELECT a, b FROM t")] == [(0, "x"), (1, "x"), (2, "x")]
    assert c.execute("PRAGMA user_version").fetchone()[0] == 2
    c.close()
    [b] = datafiles.backups()
    old = sqlite3.connect(files / "backups" / b["file"])
    assert b["reason"] == "upgrade" and [r[1] for r in old.execute("PRAGMA table_info(t)")] == ["a"]
    old.close()
    open_(files, [one, two]).close()
    assert len(datafiles.backups()) == 1  # nothing to do, nothing to back up


def test_a_migration_that_fails_changes_nothing(files):
    path = fill(files)
    with pytest.raises(RuntimeError, match="power cut"):
        open_(files, [one, two, broken])
    c = sqlite3.connect(path)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 1
    assert [r[0] for r in c.execute("SELECT name FROM sqlite_master")] == ["t"] and c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    c.close()


def test_a_busy_database_is_an_error_and_not_a_missing_column(files):
    """Before 0.21 every error of ALTER TABLE counted as "already there"."""
    path = fill(files)
    other = sqlite3.connect(path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            datafiles.open_db("conversations", path, [one, two], timeout=0.1)
    finally:
        other.execute("ROLLBACK")
        other.close()
    c = open_(files, [one, two])
    assert "b" in {r[1] for r in c.execute("PRAGMA table_info(t)")}
    c.close()


def test_several_programs_starting_at_once_migrate_only_once(files):
    fill(files)
    ran, errors = [], []

    def slow(c):
        ran.append(1)
        time.sleep(0.1)
        two(c)

    def start():
        try:
            open_(files, [one, slow]).close()
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=start) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and ran == [1]


def test_a_file_of_a_newer_version_is_left_alone(files):
    path = fill(files)
    c = sqlite3.connect(path)
    c.execute("PRAGMA user_version=9")
    c.close()
    with pytest.raises(datafiles.DataError, match="newer version"):
        open_(files, [one])
    assert path.exists() and not datafiles.backups()


@pytest.mark.parametrize("module, key", [(rag, "knowledge"), (store, "conversations")])
def test_databases_of_flintbox_0_20_get_their_version(files, module, key):
    c = sqlite3.connect(datafiles.FILES[key][0])
    if key == "knowledge":  # as the first versions made it, before web, hash, watch, rev and format
        c.executescript("""CREATE TABLE collections(id TEXT PRIMARY KEY, name TEXT, description TEXT, embed_provider TEXT DEFAULT '',
            embed_model TEXT DEFAULT '', sources TEXT DEFAULT '[]', chunk_chars INTEGER DEFAULT 1600, created REAL, indexed REAL);
            CREATE TABLE docs(id INTEGER PRIMARY KEY, coll TEXT, path TEXT, title TEXT, mtime REAL, size INTEGER, n_chunks INTEGER, UNIQUE(coll, path));
            INSERT INTO collections(id, name) VALUES('a', 'Old');""")
    else:
        c.executescript(store.SCHEMA + "INSERT INTO sessions VALUES('a','Old','',1,1,'{}');")
    c.close()
    c = open_(files, module.MIGRATIONS, key)
    assert c.execute("PRAGMA user_version").fetchone()[0] == len(module.MIGRATIONS)
    if key == "knowledge":
        assert dict(c.execute("SELECT name, web, rev, format FROM collections").fetchone()) == {"name": "Old", "web": "{}", "rev": 0, "format": 1}
        c.execute("INSERT INTO chunks(coll, doc, ord, text) VALUES('a', 1, 0, 'zeppelin')")
        assert c.execute("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH 'zeppelin'").fetchone()[0] == 1
    else:
        assert c.execute("SELECT title FROM sessions").fetchone()[0] == "Old"
    c.close()


def test_a_damaged_database_is_replaced_by_the_newest_good_backup(files):
    path = fill(files)
    datafiles.backup("conversations")
    time.sleep(1.1)
    bad = datafiles.backup("conversations")["file"]
    (files / "backups" / bad).write_bytes(b"SQLite format 3\x00" + b"\xff" * 5000)  # the newest backup is damaged too
    damage(path)
    c = open_(files, [one])
    assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    c.close()
    assert [b["reason"] for b in datafiles.backups()].count("damaged") == 1
    assert "backup of" in datafiles.NOTICES[0]["text"] and datafiles.NOTICES[0]["level"] == "error"


@pytest.mark.parametrize("key", ["conversations", "settings"])
def test_a_backup_that_cannot_be_put_back_is_tried_again_at_the_next_start(files, monkeypatch, key):
    """A full disk while the damaged file is replaced: the next start must not take the missing file for a new one."""
    path = datafiles.FILES[key][0]
    if key == "settings":
        path.write_text('{"theme": "light"}', encoding="utf-8")
        start = datafiles.recover_settings
    else:
        fill(files)
        start = lambda: open_(files, [one])  # noqa: E731
    datafiles.backup(key)
    damage(path)
    before = path.read_bytes()

    def full(src, dst, **_):
        Path(dst).write_bytes(b"half")
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as m:
        m.setattr(datafiles.shutil, "copyfile", full)
        with pytest.raises(datafiles.DataError, match="No space left"):
            start()
    assert path.read_bytes() == before and not list(files.glob("*.restore"))
    if key == "settings":
        assert start() == {"theme": "light"}
    else:
        c = start()
        assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
        c.close()
    assert "is in use now" in datafiles.NOTICES[-1]["text"]


def test_without_a_backup_flintbox_starts_empty_and_keeps_the_damaged_file(files):
    path = fill(files)
    damage(path)
    c = open_(files, [one])
    assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0
    c.close()
    [b] = datafiles.backups()
    assert b["reason"] == "damaged" and (files / "backups" / b["file"]).read_bytes().startswith(b"\x00garbage")
    assert "no backup" in datafiles.NOTICES[0]["text"]


def test_an_empty_file_is_damage_when_there_was_data(files):
    path = fill(files)
    datafiles.backup("conversations")
    for end in ("-wal", "-shm"):
        Path(f"{path}{end}").unlink(missing_ok=True)
    path.write_bytes(b"")
    c = open_(files, [one])
    assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    c.close()


def test_restore_and_back_again_while_the_database_is_open(files, monkeypatch):
    monkeypatch.setattr(datafiles, "_reopened", lambda key: None)
    path = fill(files)
    first = datafiles.backup("conversations")["file"]
    c = sqlite3.connect(path)  # another program has it open all the time
    c.execute("DELETE FROM t")
    c.commit()
    undo = datafiles.restore(first)["undo"]
    assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    datafiles.restore(undo)
    assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0
    c.close()


def test_a_damaged_backup_is_refused_and_nothing_is_lost(files):
    path = fill(files)
    b = datafiles.backup("conversations")["file"]
    (files / "backups" / b).write_bytes(b"nonsense" * 900)
    with pytest.raises(datafiles.DataError, match="damaged"):
        datafiles.restore(b)
    c = sqlite3.connect(path)
    assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    c.close()


def test_the_daily_copy(files, monkeypatch):
    path = fill(files)
    datafiles.daily()
    datafiles.daily()
    assert [(b["key"], b["reason"]) for b in datafiles.backups()] == [("conversations", "daily")]
    monkeypatch.setattr(datafiles, "DAY", 0)
    for i in range(5):  # only when something changed, and the last three
        time.sleep(1.05)
        c = sqlite3.connect(path)
        c.execute("INSERT INTO t VALUES(?)", (i,))
        c.commit()
        c.close()
        datafiles.daily()
    assert len(datafiles.backups()) == 3
    damage(path)
    time.sleep(1.05)
    datafiles.daily()
    assert len(datafiles.backups()) == 3 and "damaged" in datafiles.NOTICES[-1]["text"]  # good copies are not pushed out by a bad one


def _from_the_future(reason, n):
    """The newest copies, as if the clock had been years ahead when they were made."""
    for i, b in enumerate([b for b in datafiles.backups("conversations") if b["reason"] == reason][:n]):
        (datafiles.BACKUPS / b["file"]).rename(datafiles.BACKUPS / f"conversations-209901{i + 10}-120000-{reason}.db")


def _rows(file):
    with sqlite3.connect(datafiles.BACKUPS / file) as c:
        return c.execute("SELECT COUNT(*) FROM t").fetchone()[0]


def test_daily_copies_go_on_after_the_clock_was_ahead(files):
    fill(files, 1)
    for _ in range(3):
        datafiles._backup("conversations", "daily")
    _from_the_future("daily", 3)
    fill(files, 1)  # now two rows
    datafiles.daily()
    b = datafiles.backups("conversations")
    assert len(b) == 3 and "-2099" not in b[0]["file"] and _rows(b[0]["file"]) == 2  # the new one was not deleted at once as one too many
    datafiles.daily()
    assert [x["file"] for x in datafiles.backups("conversations")] == [x["file"] for x in b]  # one a day, as before


def test_a_copy_from_the_future_is_not_the_newest_one(files):
    fill(files, 1)
    datafiles._backup("conversations", "daily")
    _from_the_future("daily", 1)
    fill(files, 1)
    datafiles._backup("conversations", "daily")
    damage(datafiles.FILES["conversations"][0])
    c = open_(files, [one])
    assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 2
    c.close()


def test_no_backup_without_room_on_the_disk(files, monkeypatch):
    fill(files)
    monkeypatch.setattr(datafiles.shutil, "disk_usage", lambda p: type("U", (), {"free": 1000}))
    with pytest.raises(datafiles.DataError, match="disk space"):
        datafiles.backup("conversations")
    c = open_(files, [one, two])  # the migration itself still runs, and the user hears about it
    c.close()
    assert "no backup before the update" in datafiles.NOTICES[0]["text"]


def test_unreadable_settings_come_back_from_the_backup(tmp_path):
    """A process of its own: the settings are read when the program starts."""
    def flintbox(code):
        r = subprocess.run([sys.executable, "-c", code], env={**__import__("os").environ, "FLINTBOX_HOME": str(tmp_path)},
                           capture_output=True, text=True, timeout=60, cwd=Path(__file__).parent.parent)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()
    flintbox("from flintbox import config, datafiles; c = config.load(); c['max_iterations'] = 77; config.save(c); datafiles.backup('settings')")
    (tmp_path / "config.json").write_text('{"max_iterations": 7', encoding="utf-8")
    assert flintbox("from flintbox import config; print(config.load()['max_iterations'])") == "77"
    assert json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))["max_iterations"] == 77
    assert list((tmp_path / "backups").glob("settings-*-damaged.json"))


def test_over_the_api_a_deleted_conversation_comes_back(workspace):
    client = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())
    s = store.create_session(str(workspace), "Keep me")
    made = client.post("/api/data/backup", json={"key": "conversations"}).json()["made"][0]["file"]
    store.delete_session(s["id"])
    assert store.get_session(s["id"]) is None
    r = client.post("/api/data/restore", json={"file": made})
    assert r.status_code == 200, r.text
    assert store.get_session(s["id"])["title"] == "Keep me"
    assert any(b["file"] == r.json()["undo"] for b in client.get("/api/data").json()["backups"])
    assert client.post("/api/data/restore", json={"file": "../config.json"}).status_code == 409
    assert client.delete(f"/api/data/backups/{made}").status_code == 200
    assert made not in {b["file"] for b in datafiles.backups()}


@pytest.mark.parametrize("key", ["conversations", "settings"])
def test_going_back_to_the_state_before_several_restores(key, tmp_path):
    """Only two safety copies are kept. The one that is being restored is not deleted to make room for the next."""
    def state():
        return config.load()["secrets"].get("MINE") if key == "settings" else sorted(s["title"] for s in store.list_sessions())

    def change(text):
        if key == "settings":
            cfg = config.load()
            cfg["secrets"]["MINE"] = text
            config.save(cfg)
        else:
            store.create_session(str(tmp_path), text)
    change("old")
    old = datafiles.backup(key)["file"]
    change("precious")
    before = state()
    time.sleep(1.1)  # the names of the copies have seconds
    undo = datafiles.restore(old)["undo"]
    time.sleep(1.1)
    datafiles.restore(old)  # another try
    time.sleep(1.1)
    datafiles.restore(undo)
    assert state() == before and (datafiles.BACKUPS / undo).stat().st_size > 0


def test_the_search_sees_a_restored_knowledge_base(run):
    c = rag.create_collection("restore-me", "")["id"]
    rag.db().execute("INSERT INTO chunks(coll, doc, ord, text) VALUES(?, 1, 0, 'zq7 zeppelin')", (c,))
    rag.db().commit()
    b = datafiles.backup("knowledge")["file"]
    rag.db().execute("DELETE FROM chunks WHERE coll=?", (c,))
    rag.db().commit()
    datafiles.restore(b)
    assert rag.db().execute("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH 'zq7'").fetchone()[0] == 1
    assert config.load()  # still the same settings
    rag.db().execute("DELETE FROM chunks WHERE coll=?", (c,))
    rag.db().commit()
    rag.delete_collection(c)
