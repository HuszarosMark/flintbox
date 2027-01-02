"""The files the user cannot get again: conversations, knowledge bases, usage figures and settings.

- Schema versions: every database says in `PRAGMA user_version` which migrations it has. A migration runs in one transaction
  together with its number, so it is there completely or not at all, also when two Flintbox programs start at once.
- Backups in <data folder>/backups: before a migration, before a restore, and once a day when something changed.
- A file that is damaged is moved aside, never deleted, and the newest good backup takes its place.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable

from . import config

log = logging.getLogger("flintbox.data")
BACKUPS = config.DATA_DIR / "backups"
FILES = {  # key -> (file, name for people)
    "conversations": (Path(config.DB_PATH), "Conversations"),
    "knowledge": (config.DATA_DIR / "rag" / "rag.db", "Knowledge bases"),
    "usage": (config.DATA_DIR / "serve" / "usage.db", "Usage of Flintbox Serve"),
    "settings": (config.CONFIG_PATH, "Settings and connections"),
}
KEEP = {"daily": 3, "upgrade": 2, "restore": 2, "damaged": 2}  # "manual" ones stay until the user deletes them
DAY = 20 * 3600
AHEAD = 2 * 3600  # seconds a copy may be ahead of the clock: the hour that comes twice in autumn is no wrong clock
NOTICES: list[dict] = []  # what happened to the user's data in this run: {"time", "level", "text"}
Migration = Callable[[sqlite3.Connection], None]
_lock = threading.RLock()
_NAME = re.compile(r"(conversations|knowledge|usage|settings)-(\d{8}-\d{6})(?:-\d+)?-(daily|upgrade|restore|manual|damaged)\.(db|json)")


class DataError(RuntimeError):
    """Something about a data file that the user has to know; the text is for them."""


def notice(text: str, level: str = "info"):
    (log.error if level == "error" else log.warning)(text)
    if not any(n["text"] == text for n in NOTICES):
        NOTICES.append({"time": time.time(), "level": level, "text": text})


@contextlib.contextmanager
def _alone(wait: float = 30):
    """Only one Flintbox program at a time replaces or backs up files. wait=0: give up at once (BlockingIOError). Inside of
    it, the same thread may ask for it again."""
    if getattr(_held, "on", False):
        yield
        return
    BACKUPS.mkdir(parents=True, exist_ok=True)
    with _lock, open(BACKUPS / ".lock", "a+b") as fh:
        end = time.monotonic() + wait
        while True:
            try:
                _flock(fh, True)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise BlockingIOError("another Flintbox program is working on the data files") from None
                time.sleep(0.05)
        _held.on = True
        try:
            yield
        finally:
            _held.on = False
            with contextlib.suppress(OSError):
                _flock(fh, False)


_held = threading.local()


def _flock(fh, on: bool):
    if os.name == "nt":
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB if on else fcntl.LOCK_UN)


# ------------------------------------------------------------------ opening
def open_db(key: str, path: Path, migrations: list[Migration], timeout: float = 15) -> sqlite3.Connection:
    """A connection to a database that has every migration. A damaged file is replaced by its newest good backup."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not _readable(path) or path.exists() and path.stat().st_size == 0 and _newest(key):
        _replace_damaged(key, path)
    c = _connect(path, timeout)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        migrate(c, key, path, migrations)
    except BaseException:
        c.close()
        raise
    return c


def _connect(path: Path, timeout: float = 15) -> sqlite3.Connection:
    c = sqlite3.connect(path, check_same_thread=False, timeout=timeout)
    c.row_factory = sqlite3.Row
    return c


def _readable(path: Path) -> bool:
    """Is this a database (or nothing yet)? A file that is only busy counts as one."""
    if not path.exists():
        return True
    c = None
    try:
        c = _connect(path)
        c.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        return True
    except sqlite3.OperationalError:
        return True  # locked, no permission ...: not the file's fault, and the caller gets the error itself
    except sqlite3.DatabaseError:
        return False
    finally:
        if c:
            c.close()


def migrate(c: sqlite3.Connection, key: str, path: Path, migrations: list[Migration]):
    have, want = c.execute("PRAGMA user_version").fetchone()[0], len(migrations)
    name = FILES[key][1]
    if have > want:
        raise DataError(f"{name}: this file was made by a newer version of Flintbox. Install the newest version, or restore "
                        f"a backup from {BACKUPS}.")
    if have == want:
        return
    if c.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]:
        try:
            _backup(key, "upgrade", path)
        except (OSError, DataError, sqlite3.Error) as e:  # the transaction below still protects the data
            notice(f"{name}: no backup before the update: {e}", "warn")
    before, c.isolation_level = c.isolation_level, None  # the transaction is ours, not the module's
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            for i in range(c.execute("PRAGMA user_version").fetchone()[0], want):  # again: another program may have been first
                migrations[i](c)
                c.execute(f"PRAGMA user_version={i + 1}")
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
    finally:
        c.isolation_level = before


def add_columns(c: sqlite3.Connection, table: str, columns: dict[str, str]):
    """Add the columns that are missing: {"name": "TYPE DEFAULT ..."}."""
    have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
    for name, kind in columns.items():
        if name not in have:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


# ------------------------------------------------------------------ backups
def backups(key: str = "") -> list[dict]:
    """[{"file", "key", "name", "reason", "time", "size"}], newest first. Copies from the future come last: the clock was wrong when they
    were made, and else they would count as the newest one until that day."""
    out, now = [], time.time() + AHEAD
    for f in BACKUPS.glob("*.*") if BACKUPS.exists() else []:
        m = _NAME.fullmatch(f.name)
        if m and (not key or m[1] == key):
            with contextlib.suppress(OSError):
                st = f.stat()
                out.append({"file": f.name, "key": m[1], "name": FILES[m[1]][1], "reason": m[3], "size": st.st_size,
                            "time": time.mktime(time.strptime(m[2], "%Y%m%d-%H%M%S"))})
    return sorted(out, key=lambda b: (b["time"] <= now, b["time"], b["file"]), reverse=True)


def _newest(key: str) -> dict | None:
    return next((b for b in backups(key) if b["reason"] != "damaged" and _good(BACKUPS / b["file"])), None)


def _good(f: Path, name: str = "") -> bool:
    """Can this copy be used? name: what the file will be called, when it still has a temporary name."""
    try:
        if (name or f.name).endswith(".json"):
            return isinstance(json.loads(f.read_text(encoding="utf-8-sig")), dict)
        if not f.stat().st_size:
            return False
        c = sqlite3.connect(f"{f.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            return c.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
        finally:
            c.close()
    except (OSError, ValueError, sqlite3.Error):
        return False


def _target(key: str, reason: str, suffix: str) -> Path:
    stamp, i = time.strftime("%Y%m%d-%H%M%S"), 0
    while (f := BACKUPS / f"{key}-{stamp}{f'-{i}' if i else ''}-{reason}{suffix}").exists():
        i += 1
    return f


def _backup(key: str, reason: str, path: Path | None = None, keep: str = "") -> Path:
    """keep: a backup that is in use and must not be deleted as one too many."""
    path = Path(path or FILES[key][0])
    if not path.exists():
        raise DataError(f"{FILES[key][1]}: there is nothing to back up yet")
    BACKUPS.mkdir(parents=True, exist_ok=True)
    size = sum(p.stat().st_size for p in (path, Path(f"{path}-wal")) if p.exists())
    if shutil.disk_usage(BACKUPS).free < size + 1e9:
        raise DataError(f"not enough free disk space for a backup ({size / 1e9:.1f} GB)")
    out = _target(key, reason, path.suffix)
    part = out.with_name(out.name + ".part")
    try:
        if path.suffix == ".json":
            shutil.copyfile(path, part)
        else:
            src, dst = _connect(path), sqlite3.connect(part)
            try:
                src.backup(dst)  # a consistent copy while the programs go on writing
                dst.execute("PRAGMA journal_mode=DELETE")  # one file, nothing beside it
            finally:
                dst.close()
                src.close()
        if not _good(part, name=path.name):
            raise sqlite3.DatabaseError("the copy is damaged")
        os.replace(part, out)
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        raise DataError(f"{FILES[key][1]}: the file is damaged. Restore a backup in Settings › Data and backups.") from None
    finally:
        part.unlink(missing_ok=True)
    for old in [b for b in backups(key) if b["reason"] == reason][KEEP.get(reason, 10 ** 6):]:
        if old["file"] not in (keep, out.name):
            (BACKUPS / old["file"]).unlink(missing_ok=True)
    return out


def backup(key: str, reason: str = "manual") -> dict:
    with _alone():
        f = _backup(key, reason)
    return next(b for b in backups(key) if b["file"] == f.name)


def daily():
    """The copy of the day of every file that changed since the last one. Also finds damage that nobody has met yet."""
    if not (config.load().get("backups") or {}).get("daily", True):
        return
    try:
        with _alone(wait=0):
            for key, (path, name) in FILES.items():
                if not path.exists() or not path.stat().st_size:
                    continue
                last = max((b["time"] for b in backups(key) if b["reason"] == "daily" and b["time"] <= time.time() + AHEAD), default=0)
                changed = max(p.stat().st_mtime for p in (path, Path(f"{path}-wal")) if p.exists())
                if time.time() - last < DAY or changed <= last:
                    continue
                try:
                    _backup(key, "daily")
                except (DataError, OSError, sqlite3.Error) as e:
                    notice(str(e) if isinstance(e, DataError) and str(e).startswith(name) else f"{name}: no daily backup: {e}", "error")
    except BlockingIOError:
        pass  # another Flintbox program is doing it


# ------------------------------------------------------------------ getting it back
def _replace_damaged(key: str, path: Path):
    name = FILES[key][1]
    with _alone():
        if path.suffix != ".json" and _readable(path) and path.exists() and path.stat().st_size:
            return  # another program has done it meanwhile
        b, tmp = _newest(key), path.with_name(path.name + ".restore")
        if b:  # copied first: when that fails, the damaged file is still there, and the next start tries again
            try:
                shutil.copyfile(BACKUPS / b["file"], tmp)
            except OSError as e:
                with contextlib.suppress(OSError):
                    tmp.unlink(missing_ok=True)
                raise DataError(f"{name}: the file is damaged, and its backup could not be put in its place ({e.strerror or e}). Nothing was "
                                "deleted. Make room on the disk and start Flintbox again.") from e
        aside = _target(key, "damaged", path.suffix)
        try:
            for end in ("-wal", "-shm", ""):
                if Path(f"{path}{end}").exists():
                    os.replace(f"{path}{end}", f"{aside}{end}")
        except PermissionError:
            tmp.unlink(missing_ok=True)
            raise DataError(f"{name}: the file is damaged and another Flintbox program has it open. Close all Flintbox programs "
                            "and start again; the last backup is then used.") from None
        if b:
            os.replace(tmp, path)
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(b["time"]))
            notice(f"{name}: the file was damaged. The backup of {when} is in use now; the damaged file was kept in {BACKUPS}.", "error")
        else:
            notice(f"{name}: the file was damaged and there is no backup, so an empty one is in use. The damaged file was kept "
                   f"in {BACKUPS}.", "error")
        _drop_old_damaged(key)


def _drop_old_damaged(key: str):
    for old in [x for x in backups(key) if x["reason"] == "damaged"][KEEP["damaged"]:]:
        for end in ("-wal", "-shm", ""):
            Path(f"{BACKUPS / old['file']}{end}").unlink(missing_ok=True)


def keep_settings(text: str, why: str):
    """Parts of config.json cannot be used and will be missing from it after the next save: keep the file as it is now."""
    said = f"Settings: in config.json {why}. Flintbox goes on without that. "
    try:
        same = [b["file"] for b in backups("settings") if b["reason"] == "damaged" and (BACKUPS / b["file"]).read_bytes() == text.encode("utf-8")]
        if not same:
            BACKUPS.mkdir(parents=True, exist_ok=True)
            f = _target("settings", "damaged", ".json")
            f.write_bytes(text.encode("utf-8"))
            same = [f.name]
            _drop_old_damaged("settings")
        notice(f"{said}The file as it was is kept as {BACKUPS / same[0]}. Set the missing part again, or close all Flintbox programs, "
               "correct that copy and put it in the place of config.json.", "error")
    except OSError as e:
        notice(f"{said}No copy of the file could be made ({e}): correct it before you change a setting, or that part is lost.", "error")


def recover_settings() -> dict:
    """config.json cannot be read: the settings of the newest good backup, {} without one."""
    path = FILES["settings"][0]
    _replace_damaged("settings", path)
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}


def find(file: str) -> dict:
    b = next((b for b in backups() if b["file"] == file), None)
    if not b:
        raise DataError("This backup does not exist any more")
    return b


def restore(file: str) -> dict:
    """Put a backup in place of the current file. What is there now is backed up first, so this can be undone.
    Works while Flintbox programs are open: the contents are written through SQLite, not by exchanging the file."""
    b = find(file)
    key, src = b["key"], BACKUPS / b["file"]
    path, name = FILES[key]
    if not _good(src):
        raise DataError("This backup is damaged and cannot be used")
    with _alone():
        undo = None
        if path.exists() and path.stat().st_size:
            try:
                undo = _backup(key, "restore", keep=file).name
            except DataError as e:
                if _good(path):  # not damaged, so another reason: do not overwrite what cannot be brought back
                    raise
                log.warning("restore: %s", e)
        if key == "settings":
            old = config.unprotect(config._usable(json.loads(src.read_text(encoding="utf-8-sig"))))
            config.save(config._connectors(config._merge(config.DEFAULT_CONFIG, old)))  # it may lack what newer versions have
            return {"key": key, "undo": undo}
        if path.exists() and not _readable(path):
            _replace_damaged(key, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        a, c = sqlite3.connect(f"{src.as_uri()}?mode=ro", uri=True), _connect(path, 5)  # ro: a file that is gone is an error, not an empty database
        try:
            a.backup(c)
        except sqlite3.OperationalError:
            raise DataError(f"{name}: another Flintbox program is writing at the moment. Close it and try again.") from None
        finally:
            a.close()
            c.close()
    _reopened(key)
    return {"key": key, "undo": undo}


def _reopened(key: str):
    """The contents of a database changed under the open connections: bring the schema up to date, forget what is cached."""
    if key == "conversations":
        from . import store
        store.forget_connection()
        store.db()
    elif key == "knowledge":
        from . import rag
        rag.reopen()
    elif key == "usage":
        from . import serve
        serve.close_db()


def delete(file: str):
    b = find(file)
    for end in ("-wal", "-shm", ""):
        Path(f"{BACKUPS / b['file']}{end}").unlink(missing_ok=True)


def startup():
    """Open what this program needs, so that a problem is known at the start and not in the middle of a request."""
    from . import apps, rag, store
    for need, fn in ((True, store.db), (apps.APP in ("core", "rag", "dataprep", "modelbuilder") and FILES["knowledge"][0].exists(), rag.db)):
        if need:
            try:
                fn()
            except (DataError, sqlite3.Error, OSError) as e:
                notice(str(e), "error")
    big = [k for k in ("conversations", "knowledge", "usage") if not _check(k, 20 << 20)]
    if big:  # reading them takes a while: not before the page opens
        threading.Thread(target=lambda: [_check(k) for k in big], daemon=True).start()


DAMAGED = ("the file is damaged inside, so a part of it cannot be read. Restore a backup in Settings › Data and backups; what was added after the "
           "backup is lost then.")


def _check(key: str, most: int = 0) -> bool:
    """Tell the user when a database is damaged somewhere after its beginning. False: larger than `most`, not looked at."""
    path, name = FILES[key]
    if not path.exists():
        return True
    if most and path.stat().st_size > most:
        return False
    c = None
    try:
        c = _connect(path)
        if c.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
            notice(f"{name}: {DAMAGED}", "error")
    except sqlite3.OperationalError:  # busy, no permission: not damaged
        pass
    except sqlite3.DatabaseError:
        notice(f"{name}: {DAMAGED}", "error")
    finally:
        if c:
            c.close()
    return True


def info() -> dict:
    return {"folder": str(BACKUPS), "daily": bool((config.load().get("backups") or {}).get("daily", True)), "notices": NOTICES,
            "files": [{"key": k, "name": n, "exists": p.exists(), "size": p.stat().st_size if p.exists() else 0} for k, (p, n) in FILES.items()],
            "backups": backups()}
