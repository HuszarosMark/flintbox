"""SQLite persistence: sessions, messages (+FTS5 search), file checkpoints for rewind."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from .config import DB_PATH

_local = threading.local()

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
    "turn": 0,
}


def db() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DB_PATH, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        _local.conn = c
    return c


def _row(r) -> dict:
    d = dict(r)
    meta = dict(DEFAULT_META)
    meta.update(json.loads(d.pop("meta") or "{}"))
    d["meta"] = meta
    return d


def create_session(workspace: str, title: str = "New conversation", meta: dict | None = None) -> dict:
    sid = uuid.uuid4().hex[:12]
    now = time.time()
    m = dict(DEFAULT_META)
    m.update(meta or {})
    db().execute("INSERT INTO sessions VALUES(?,?,?,?,?,?)", (sid, title, workspace, now, now, json.dumps(m)))
    db().commit()
    return get_session(sid)


def get_session(sid: str) -> dict | None:
    r = db().execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    return _row(r) if r else None


def list_sessions(limit=200) -> list[dict]:
    rows = db().execute("SELECT * FROM sessions ORDER BY updated DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = _row(r)
        out.append({"id": d["id"], "title": d["title"], "workspace": d["workspace"], "updated": d["updated"],
                    "pinned": d["meta"].get("pinned", False), "app": d["meta"].get("app", "core")})
    return out


def update_session(sid: str, title=None, workspace=None, meta: dict | None = None) -> dict:
    s = get_session(sid)
    if not s:
        raise KeyError(sid)
    if meta:
        s["meta"].update(meta)
    db().execute("UPDATE sessions SET title=?, workspace=?, updated=?, meta=? WHERE id=?",
                 (title if title is not None else s["title"], workspace or s["workspace"], time.time(),
                  json.dumps(s["meta"]), sid))
    db().commit()
    return get_session(sid)


def delete_session(sid: str):
    c = db()
    c.execute("DELETE FROM sessions WHERE id=?", (sid,))
    c.execute("DELETE FROM messages WHERE session_id=?", (sid,))
    c.execute("DELETE FROM messages_fts WHERE session_id=?", (sid,))
    c.execute("DELETE FROM checkpoints WHERE session_id=?", (sid,))
    c.commit()


def _text_of(msg: dict) -> str:
    c = msg.get("content")
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    parts = [c or ""]
    for tc in msg.get("tool_calls") or []:
        parts.append(f"{tc['function']['name']} {tc['function']['arguments'][:500]}")
    return "\n".join(parts)


def add_message(sid: str, msg: dict, turn: int) -> int:
    c = db()
    cur = c.execute("INSERT INTO messages(session_id, role, data, turn, created) VALUES(?,?,?,?,?)",
                    (sid, msg["role"], json.dumps(msg, ensure_ascii=False), turn, time.time()))
    mid = cur.lastrowid
    if msg["role"] in ("user", "assistant"):
        txt = _text_of(msg)
        if txt.strip():
            c.execute("INSERT INTO messages_fts(content, session_id, message_id) VALUES(?,?,?)", (txt, sid, mid))
    c.execute("UPDATE sessions SET updated=? WHERE id=?", (time.time(), sid))
    c.commit()
    return mid


def get_messages(sid: str) -> list[dict]:
    rows = db().execute("SELECT id, data, turn FROM messages WHERE session_id=? ORDER BY id", (sid,)).fetchall()
    out = []
    for r in rows:
        m = json.loads(r["data"])
        m["_id"], m["_turn"] = r["id"], r["turn"]
        out.append(m)
    return out


def truncate_messages(sid: str, from_turn: int):
    c = db()
    ids = [r[0] for r in c.execute("SELECT id FROM messages WHERE session_id=? AND turn>=?", (sid, from_turn))]
    c.executemany("DELETE FROM messages_fts WHERE message_id=?", [(i,) for i in ids])
    c.execute("DELETE FROM messages WHERE session_id=? AND turn>=?", (sid, from_turn))
    c.commit()


def search(query: str, limit=20, exclude: str | None = None) -> list[dict]:
    q = " ".join(f'"{w}"' for w in query.replace('"', " ").split() if w)
    if not q:
        return []
    rows = db().execute(
        "SELECT f.session_id, f.message_id, snippet(messages_fts, 0, '[', ']', '…', 16) AS snip, s.title, s.updated "
        "FROM messages_fts f JOIN sessions s ON s.id=f.session_id WHERE messages_fts MATCH ? "
        "ORDER BY rank LIMIT ?", (q, limit * 2)).fetchall()
    return [dict(r) for r in rows if r["session_id"] != exclude][:limit]


# ---- checkpoints (file rewind) ----
def checkpoint(sid: str, turn: int, path: Path):
    c = db()
    if c.execute("SELECT 1 FROM checkpoints WHERE session_id=? AND turn=? AND path=?", (sid, turn, str(path))).fetchone():
        return
    existed = path.exists() and path.is_file()
    data = path.read_bytes() if existed and path.stat().st_size < 20_000_000 else None
    c.execute("INSERT INTO checkpoints(session_id, turn, path, existed, content) VALUES(?,?,?,?,?)",
              (sid, turn, str(path), int(existed), data))
    c.commit()


def changed_files(sid: str, turn: int | None = None) -> list[str]:
    if turn is None:
        rows = db().execute("SELECT DISTINCT path FROM checkpoints WHERE session_id=?", (sid,))
    else:
        rows = db().execute("SELECT DISTINCT path FROM checkpoints WHERE session_id=? AND turn=?", (sid, turn))
    return [r[0] for r in rows]


def file_before(sid: str, turn: int, path: str) -> dict | None:
    """The file as it was before `turn` first changed it: {"existed": bool, "content": bytes | None}."""
    r = db().execute("SELECT existed, content FROM checkpoints WHERE session_id=? AND turn=? AND path=? ORDER BY id LIMIT 1",
                     (sid, turn, path)).fetchone()
    return None if r is None else {"existed": bool(r["existed"]), "content": r["content"]}


def rewind(sid: str, turn: int) -> list[str]:
    """Restore every file touched at or after `turn` to its state before that turn."""
    c = db()
    rows = c.execute("SELECT path, existed, content FROM checkpoints WHERE session_id=? AND turn>=? ORDER BY id",
                     (sid, turn)).fetchall()
    seen, restored = set(), []
    for r in rows:
        if r["path"] in seen:
            continue
        seen.add(r["path"])
        p = Path(r["path"])
        if r["existed"]:
            if r["content"] is not None:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(r["content"])
                restored.append(str(p))
        elif p.exists():
            p.unlink()
            restored.append(str(p) + " (deleted)")
    c.execute("DELETE FROM checkpoints WHERE session_id=? AND turn>=?", (sid, turn))
    c.commit()
    return restored
