"""SQLite persistence: sessions, messages (+FTS5 search), file checkpoints for rewind.

An incognito session has a database of its own in memory. Its id starts with PRIVATE, so whatever still uses the id after the
session was ended gets an error and never reaches the database on the disk."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from . import datafiles
from .config import DB_PATH

_local = threading.local()
PRIVATE = "incognito-"
_private: dict[str, sqlite3.Connection] = {}
_files: dict[str, dict[str, str]] = {}  # incognito session -> attachment -> its text

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, title TEXT, workspace TEXT, created REAL, updated REAL,
  meta TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, data TEXT, turn INTEGER, created REAL
);
CREATE INDEX IF NOT EXISTS ix_msg_session ON messages(session_id, id);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(content, session_id UNINDEXED, message_id UNINDEXED);
CREATE TABLE IF NOT EXISTS checkpoints(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, turn INTEGER, path TEXT, existed INTEGER, content BLOB
);
"""



def _baseline(c: sqlite3.Connection):
    """Migration 1: the tables, also for a database of Flintbox 0.20 or older, which had no version number."""
    for sql in SCHEMA.split(";"):
        if sql.strip():
            c.execute(sql)


def _orphans(c: sqlite3.Connection):
    """Migration 2: conversations deleted while they were answering left messages and file copies behind."""
    for table in ("messages", "messages_fts", "checkpoints"):
        c.execute(f"DELETE FROM {table} WHERE session_id NOT IN (SELECT id FROM sessions)")


MIGRATIONS = [_baseline, _orphans]  # append only: a database remembers how many of them it has

DEFAULT_META = {
    "instructions": "",      # per-session system instructions
    "notes": "",             # living session notes (agent + user editable), injected every turn
    "knowledge": [],         # files whose content is injected as reference context
    "collections": [],       # RAG knowledge bases attached to this session
    "rag_auto": True,        # retrieve from attached knowledge bases automatically on every user turn
    "persona": "",           # persona file name
    "compact_from": 0,       # message index where the model context starts
    "summary": "",           # compaction summary
    "loaded_tools": [],      # deferred tools loaded via tool_search
    "always_allow": [],      # tools approved for the whole session
    "todos": [],
    "model": None,           # per-session model override {"provider","model"}
    "permission_mode": None, # per-session override
    "auto_verify": None,
    "thinking": None,        # per-session override
    "turn": 0,
}


def is_private(sid: str | None) -> bool:
    return str(sid or "").startswith(PRIVATE)


def db(sid: str = "") -> sqlite3.Connection:
    """The database a session is in."""
    if is_private(sid):
        return _private[sid]  # KeyError: it was ended
    c = getattr(_local, "conn", None)
    if c is None:
        c = _local.conn = datafiles.open_db("conversations", DB_PATH, MIGRATIONS)
    return c


def forget_connection():
    """This thread opens the database again with its next call."""
    c = getattr(_local, "conn", None)
    if c is not None:
        c.close()
        _local.conn = None


def whole(x):
    """The same data without halves of surrogate pairs. Models send half an emoji as "\\ud83d" now and then; it is valid JSON, but no
    text that can be stored or sent to a page."""
    if isinstance(x, str):
        return _HALF.sub("\ufffd", x)
    if isinstance(x, dict):
        return {whole(k): whole(v) for k, v in x.items()}
    return [whole(v) for v in x] if isinstance(x, list) else x


_HALF = re.compile("[\ud800-\udfff]")


def _row(r) -> dict:
    d = dict(r)
    meta = dict(DEFAULT_META)
    meta.update(whole(json.loads(d.pop("meta") or "{}")))  # 1.5.3 and older stored such halves here
    d["meta"] = meta
    d["incognito"] = is_private(d["id"])
    return d


def create_session(workspace: str, title: str = "New conversation", meta: dict | None = None, private: bool = False) -> dict:
    sid = uuid.uuid4().hex[:12]
    if private:
        sid = PRIVATE + uuid.uuid4().hex
        c = sqlite3.connect(":memory:", check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA temp_store=MEMORY")
        c.execute("PRAGMA secure_delete=ON")
        c.executescript(SCHEMA)
        _private[sid], _files[sid] = c, {}
    now = time.time()
    m = dict(DEFAULT_META)
    m.update(meta or {})
    db(sid).execute("INSERT INTO sessions VALUES(?,?,?,?,?,?)", (sid, title, workspace, now, now, json.dumps(m)))
    db(sid).commit()
    return get_session(sid)


def get_session(sid: str) -> dict | None:
    if is_private(sid) and sid not in _private:
        return None
    r = db(sid).execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    return _row(r) if r else None


def list_sessions(limit=200, rag: bool | None = None) -> list[dict]:
    """The newest `limit` conversations and every pinned one. `rag`: only those of Flintbox RAG (True) or of the others."""
    key = "CASE WHEN json_valid(meta) THEN json_extract(meta, '$.{}') END".format
    rows = db().execute(f"""SELECT id, title, workspace, created, updated, meta FROM (
        SELECT *, ROW_NUMBER() OVER (ORDER BY updated DESC) n FROM (
            SELECT *, COALESCE({key("app")}, 'core')='rag' is_rag, COALESCE({key("pinned")}, 0) pinned FROM sessions)
        WHERE ? IS NULL OR is_rag=?) WHERE n<=? OR pinned""", (rag, rag, limit)).fetchall()
    for c in list(_private.values()):
        rows += c.execute("SELECT * FROM sessions").fetchall()
    out = []
    for r in sorted(rows, key=lambda r: -r["updated"]):
        d = _row(r)
        out.append({"id": d["id"], "title": d["title"], "workspace": d["workspace"], "updated": d["updated"],
                    "pinned": d["meta"].get("pinned", False), "app": d["meta"].get("app", "core"), "incognito": d["incognito"]})
    return out


def update_session(sid: str, title=None, workspace=None, meta: dict | None = None) -> dict:
    s = get_session(sid)
    if not s:
        raise KeyError(sid)
    if meta:
        s["meta"].update(meta)
    db(sid).execute("UPDATE sessions SET title=?, workspace=?, updated=?, meta=? WHERE id=?",
                 (title if title is not None else s["title"], workspace or s["workspace"], time.time(),
                  json.dumps(s["meta"]), sid))
    db(sid).commit()
    return get_session(sid)


def delete_session(sid: str):
    if is_private(sid) and sid not in _private:
        return
    c = db(sid)
    c.execute("DELETE FROM sessions WHERE id=?", (sid,))
    c.execute("DELETE FROM messages WHERE session_id=?", (sid,))
    c.execute("DELETE FROM messages_fts WHERE session_id=?", (sid,))
    c.execute("DELETE FROM checkpoints WHERE session_id=?", (sid,))
    c.commit()
    if is_private(sid):
        _files.pop(sid, None)
        _private.pop(sid).close()


def attach(sid: str, name: str, text: str) -> str:
    """Keep an attachment of an incognito session in memory; returns its name in the session."""
    files, stem, n = _files[sid], name, 2
    while name in files:
        name, n = f"{n}-{stem}", n + 1
    files[name] = text
    return name


def attachment(sid: str, name: str) -> str | None:
    return _files.get(sid, {}).get(name)


def _text_of(msg: dict) -> str:
    c = msg.get("content")
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    parts = [c or ""]
    for tc in msg.get("tool_calls") or []:
        parts.append(f"{tc['function']['name']} {tc['function']['arguments'][:500]}")
    return "\n".join(parts)


def _exists(c: sqlite3.Connection, sid: str) -> bool:
    return bool(c.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone())


def add_message(sid: str, msg: dict, turn: int) -> int:
    c = db(sid)
    if not _exists(c, sid):  # deleted while its answer was written: nothing of it may be kept
        return 0
    cur = c.execute("INSERT INTO messages(session_id, role, data, turn, created) VALUES(?,?,?,?,?)",
                    (sid, msg["role"], json.dumps(msg := whole(msg), ensure_ascii=False), turn, time.time()))
    mid = cur.lastrowid
    if msg["role"] in ("user", "assistant"):
        txt = _text_of(msg)
        if txt.strip():
            c.execute("INSERT INTO messages_fts(content, session_id, message_id) VALUES(?,?,?)", (txt, sid, mid))
    c.execute("UPDATE sessions SET updated=? WHERE id=?", (time.time(), sid))
    c.commit()
    return mid


def extend_message(sid: str, mid: int, more: dict):
    """Add fields to a stored message, such as what a later check of it found. Its text stays as it is."""
    c = db(sid)
    if r := c.execute("SELECT data FROM messages WHERE id=? AND session_id=?", (mid, sid)).fetchone():
        c.execute("UPDATE messages SET data=? WHERE id=?", (json.dumps({**json.loads(r["data"]), **whole(more)}, ensure_ascii=False), mid))
        c.commit()


def get_messages(sid: str) -> list[dict]:
    rows = db(sid).execute("SELECT id, data, turn FROM messages WHERE session_id=? ORDER BY id", (sid,)).fetchall()
    out = []
    for r in rows:
        m = json.loads(r["data"])
        m["_id"], m["_turn"] = r["id"], r["turn"]
        out.append(m)
    return out


def truncate_messages(sid: str, from_turn: int):
    c = db(sid)
    # one pass over the search index, not one for every message
    c.execute("DELETE FROM messages_fts WHERE session_id=? AND message_id IN (SELECT id FROM messages WHERE session_id=? AND turn>=?)",
              (sid, sid, from_turn))
    c.execute("DELETE FROM messages WHERE session_id=? AND turn>=?", (sid, from_turn))
    c.commit()


def search(query: str, limit=20, exclude: str | None = None, rag: bool | None = None) -> list[dict]:
    """The best matches, without those of the conversation `exclude`. rag: only of Flintbox RAG (True) or of the others (False)."""
    q = " ".join(f'"{w}"' for w in query.replace('"', " ").split() if w)
    if not q:
        return []
    rows = db().execute(
        "SELECT f.session_id, f.message_id, snippet(messages_fts, 0, '[', ']', '…', 16) AS snip, s.title, s.updated "
        "FROM messages_fts f JOIN sessions s ON s.id=f.session_id WHERE messages_fts MATCH ? AND f.session_id<>? "
        "AND (? IS NULL OR (COALESCE(CASE WHEN json_valid(s.meta) THEN json_extract(s.meta, '$.app') END, 'core')='rag')=?) "
        "ORDER BY rank LIMIT ?", (q, exclude or "", rag, rag, limit)).fetchall()
    return [dict(r) for r in rows]


# ---- checkpoints (file rewind) ----
def checkpoint(sid: str, turn: int, path: Path):
    c = db(sid)
    if not _exists(c, sid):
        return
    if c.execute("SELECT 1 FROM checkpoints WHERE session_id=? AND turn=? AND path=?", (sid, turn, str(path))).fetchone():
        return
    existed = path.exists() and path.is_file()
    data = path.read_bytes() if existed and path.stat().st_size < 20_000_000 else None
    c.execute("INSERT INTO checkpoints(session_id, turn, path, existed, content) VALUES(?,?,?,?,?)",
              (sid, turn, str(path), int(existed), data))
    c.commit()


def begin_turn(sid: str, turn: int):
    """A request begins. After a rewind it gets the number of an earlier one, whose copies may still be there (IN_USE): as copies
    of this request they would bring back a file from before the user's own later work."""
    c = db(sid)
    c.execute("DELETE FROM checkpoints WHERE session_id=? AND turn>=?", (sid, turn))
    c.commit()


def changed_files(sid: str, turn: int | None = None) -> list[str]:
    if turn is None:
        rows = db(sid).execute("SELECT DISTINCT path FROM checkpoints WHERE session_id=?", (sid,))
    else:
        rows = db(sid).execute("SELECT DISTINCT path FROM checkpoints WHERE session_id=? AND turn=?", (sid, turn))
    return [r[0] for r in rows]


def file_before(sid: str, turn: int, path: str) -> dict | None:
    """The file as it was before `turn` first changed it: {"existed": bool, "content": bytes | None}."""
    r = db(sid).execute("SELECT existed, content FROM checkpoints WHERE session_id=? AND turn=? AND path=? ORDER BY id LIMIT 1",
                     (sid, turn, path)).fetchone()
    return None if r is None else {"existed": bool(r["existed"]), "content": r["content"]}


NOT_RESTORED = " (not restored: it was 20 MB or more, so no copy was kept)"
IN_USE = " (not restored: another program has it open, or it cannot be written)"


def rewind(sid: str, turn: int) -> list[str]:
    """Restore every file touched at or after `turn` to its state before that turn. Files that cannot be brought back are
    in the list too, with NOT_RESTORED or IN_USE behind their name; the copies of the latter are kept for another try."""
    c = db(sid)
    rows = c.execute("SELECT path, existed, content FROM checkpoints WHERE session_id=? AND turn>=? ORDER BY id",
                     (sid, turn)).fetchall()
    seen, restored, failed = set(), [], []
    for r in rows:
        if r["path"] in seen:
            continue
        seen.add(r["path"])
        p = Path(r["path"])
        try:
            if r["existed"]:
                if r["content"] is not None:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(r["content"])
                    restored.append(str(p))
                else:
                    restored.append(str(p) + NOT_RESTORED)
            elif p.is_file():  # a folder of that name was there before
                p.unlink()
                restored.append(str(p) + " (deleted)")
        except OSError:
            failed.append(r["path"])
            restored.append(str(p) + IN_USE)
    c.execute(f"DELETE FROM checkpoints WHERE session_id=? AND turn>=? AND path NOT IN ({','.join('?' * len(failed))})", (sid, turn, *failed))
    c.commit()
    return restored
