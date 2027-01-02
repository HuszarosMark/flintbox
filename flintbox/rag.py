"""Knowledge bases (RAG): index files, folders and URLs into SQLite; hybrid BM25 (FTS5) + embedding search.

Keyword search works with zero setup. If a collection has an embedding model (any OpenAI-compatible /embeddings
endpoint, e.g. Ollama `nomic-embed-text`), vector similarity is fused with BM25 via reciprocal-rank fusion.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import math
import re
import sqlite3
import threading
import time
from array import array
from collections import Counter
from pathlib import Path

import httpx

from . import datafiles, doctext, netfolder, pictures, rerank, tasks, winocr
from .config import DATA_DIR, get_provider, load

log = logging.getLogger("flintbox.rag")
RAG_DIR = DATA_DIR / "rag"
DB_PATH = RAG_DIR / "rag.db"
TEXT_EXT = {
    ".txt", ".md", ".markdown", ".rst", ".org", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".xml", ".html", ".htm", ".tex", ".log", ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".c", ".h",
    ".cpp", ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".swift", ".scala", ".sql", ".sh", ".ps1", ".bat", ".lua",
    ".r", ".m", ".vue", ".svelte", ".css", ".scss", ".ipynb", ".pdf", ".docx", ".pptx", ".xlsx", ".odt", ".srt", ".vtt",
}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".idea", ".vscode", "dist", "build", ".next",
             ".cache", "target", ".flintbox_uploads", "site-packages"}
MAX_FILE = 30 * 1024 * 1024
MAX_PDF = 200 * 1024 * 1024  # scanned documents are big
CHUNK = 400     # characters: small passages are found better by meaning; the model also gets what stands around them (_widen)
CHUNK_WORDS = 800  # without an embedding model: words are found more often together in a longer passage
FORMAT = 4      # how documents are read and cut; knowledge bases made with an older one should be rebuilt once

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def _baseline(c: sqlite3.Connection):
    """Migration 1: the tables, also for a database of Flintbox 0.20 or older, which had no version number."""
    for sql in ("""CREATE TABLE IF NOT EXISTS collections(id TEXT PRIMARY KEY, name TEXT, description TEXT,
                   embed_provider TEXT DEFAULT '', embed_model TEXT DEFAULT '', sources TEXT DEFAULT '[]',
                   chunk_chars INTEGER DEFAULT 1600, created REAL, indexed REAL)""",
                """CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, coll TEXT, path TEXT, title TEXT, mtime REAL,
                   size INTEGER, n_chunks INTEGER, UNIQUE(coll, path))""",
                "CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, coll TEXT, doc INTEGER, ord INTEGER, text TEXT, vec BLOB)",
                "CREATE INDEX IF NOT EXISTS chunks_coll ON chunks(coll)",
                "CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc)",
                """CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id',
                   tokenize='unicode61 remove_diacritics 2')""",
                """CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
                   INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text); END""",
                """CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
                   INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES('delete', old.id, old.text); END"""):
        c.execute(sql)
    datafiles.add_columns(c, "collections", {"web": "TEXT DEFAULT '{}'", "watch": "INTEGER DEFAULT 0", "rev": "INTEGER DEFAULT 0",
                                             "format": "INTEGER DEFAULT 1"})
    datafiles.add_columns(c, "docs", {"hash": "TEXT DEFAULT ''"})


def _pictures(c: sqlite3.Connection):
    """Migration 2: pictures as documents. `docs.picture` keeps what was read from one, see pictures.py."""
    datafiles.add_columns(c, "collections", {"pictures": "TEXT DEFAULT ''", "vision_provider": "TEXT DEFAULT ''",
                                             "vision_model": "TEXT DEFAULT ''", "vision_lang": "TEXT DEFAULT ''"})
    datafiles.add_columns(c, "docs", {"picture": "TEXT DEFAULT ''"})


MIGRATIONS = [_baseline, _pictures]  # append only: a database remembers how many of them it has


def db() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            _conn = datafiles.open_db("knowledge", DB_PATH, MIGRATIONS)
        return _conn


@contextlib.contextmanager
def _write():
    """One change of the database: all of it or nothing. Without the rollback a write that failed (another Flintbox program
    was busy) would leave a half transaction open, and this program could neither read what is new nor write any more."""
    with _lock:
        c = db()
        if c.in_transaction:  # part of a bigger change
            yield c
            return
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise


def reopen():
    """The database was restored from a backup: nothing that was read from it before is true any more."""
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
            _conn = None
        with _write() as c:
            c.execute("UPDATE collections SET rev=?", (int(time.time()),))  # vectors and graphs in memory, in every program


def _changed(cid: str):
    """The chunks of a collection changed: vectors kept in memory (also by the other Flintbox programs) are out of date."""
    db().execute("UPDATE collections SET rev=COALESCE(rev,0)+1 WHERE id=?", (cid,))


def _slug(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", name.strip().lower()).strip("-")[:40] or "kb"
    base, i = s, 2
    while db().execute("SELECT 1 FROM collections WHERE id=?", (s,)).fetchone():
        s, i = f"{base}-{i}", i + 1
    return s


# ------------------------------------------------------------------ collections
def list_collections() -> list[dict]:
    with _lock:
        rows = db().execute("""SELECT c.*, (SELECT COUNT(*) FROM docs d WHERE d.coll=c.id) n_docs,
            (SELECT COUNT(*) FROM chunks k WHERE k.coll=c.id) n_chunks FROM collections c ORDER BY c.created""").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["sources"] = json.loads(d["sources"] or "[]")
        d["web"] = json.loads(d.get("web") or "{}")
        d["watch"] = bool(d.get("watch"))
        d["outdated"] = bool(d["n_docs"]) and (d.get("format") or 1) < FORMAT
        d["watching"] = watch_state(d["id"]) if d["watch"] else None
        t = tasks.running("index", d["id"])
        d["task"] = t.info() if t else None
        d["last"] = None if t else _last_run(d["id"])
        out.append(d)
    return out


def _last_run(cid: str) -> dict | None:
    """What went wrong in the last run of this program, for the page; None when nothing did."""
    t = max((t for t in tasks.TASKS.values() if t.kind == "index" and t.ref == cid and t.ended), key=lambda t: t.ended, default=None)
    if not t or not (t.error or t.result.get("errors")):
        return None
    return {"error": t.error, "errors": t.result.get("errors") or [], "more": t.result.get("more_errors", 0)}


def get_collection(cid: str) -> dict | None:
    return next((c for c in list_collections() if c["id"] == cid), None)


def _size(embed_model: str) -> int:
    return CHUNK if embed_model else CHUNK_WORDS


def create_collection(name: str, description: str = "", embed_provider: str = "", embed_model: str = "") -> dict:
    with _write():
        cid = _slug(name)
        for t in ("chunks", "docs"):  # left by a run that went on after a knowledge base of this name was deleted
            db().execute(f"DELETE FROM {t} WHERE coll=?", (cid,))
        db().execute("INSERT INTO collections(id,name,description,embed_provider,embed_model,created,chunk_chars,format,pictures) "
                     "VALUES(?,?,?,?,?,?,?,?,?)",
                     (cid, name.strip() or cid, description, embed_provider, embed_model, time.time(), _size(embed_model), FORMAT,
                      "text" if winocr.IS_WIN else ""))
    return get_collection(cid)


PICTURES = ("pictures", "vision_provider", "vision_model", "vision_lang")  # the settings for pictures


def update_collection(cid: str, **kw) -> dict:
    allowed = {"name", "description", "embed_provider", "embed_model", "chunk_chars", "watch", *PICTURES}
    old = get_collection(cid)
    if not old:
        raise KeyError(cid)
    sets = {k: v for k, v in kw.items() if k in allowed}
    if "watch" in sets:
        sets["watch"] = 1 if sets["watch"] else 0
    if "vision_lang" in sets:
        sets["vision_lang"] = pictures.language(sets["vision_lang"])
    if (mode := sets.get("pictures", old["pictures"])) not in pictures.MODES:
        raise ValueError("pictures can be \"\", \"text\" or \"describe\"")
    if mode == "describe" and not sets.get("vision_model", old["vision_model"]):
        raise ValueError("Choose the model that describes the pictures")
    if bool(sets.get("embed_model", old["embed_model"])) != bool(old["embed_model"]) and old["chunk_chars"] == _size(old["embed_model"]):
        sets.setdefault("chunk_chars", _size(sets["embed_model"]))  # everything is read again below; a size of the user's own stays
    if sets:
        with _write():
            db().execute(f"UPDATE collections SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), cid))
            if ("embed_model" in sets and sets["embed_model"] != old["embed_model"]) or \
               ("embed_provider" in sets and sets["embed_provider"] != old["embed_provider"]):
                db().execute("UPDATE chunks SET vec=NULL WHERE coll=?", (cid,))
                _changed(cid)
                # force re-embed on next index: files by mtime, web pages by content hash
                db().execute("UPDATE docs SET mtime=0, hash='' WHERE coll=?", (cid,))
            if any(sets.get(k, old[k]) != old[k] for k in PICTURES):  # read the pictures again with the next index
                db().executemany("UPDATE docs SET mtime=0 WHERE id=?",
                                 [(d["id"],) for d in docs(cid) if _is_picture(d["path"])])
    return get_collection(cid)


def delete_collection(cid: str):
    t = tasks.running("index", cid)
    if t:
        tasks.stop(t.id)
    with _write() as c:
        c.execute("DELETE FROM chunks WHERE coll=?", (cid,))
        c.execute("DELETE FROM docs WHERE coll=?", (cid,))
        c.execute("DELETE FROM collections WHERE id=?", (cid,))
    up = RAG_DIR / "files" / cid
    if up.exists():
        import shutil
        shutil.rmtree(up, ignore_errors=True)


def set_sources(cid: str, add: list[str] = (), remove: list[str] = (), web: dict | None = None) -> dict:
    """web: crawl options for URL sources added now, {"depth": -1 (unlimited) | 0 (only that page) | n, "max": pages}."""
    with _write():
        return _set_sources(cid, add, remove, web)


def _covers(source: str, path: str, web: dict | None = None) -> bool:
    """Does this source bring the document at `path`? `web`: how deep the websites are read."""
    if source.startswith(("http://", "https://")):
        if ((web or {}).get(source) or {}).get("depth") == 0:  # only that page
            return path in (source, _link(source))
        return path == source or path.startswith(("http://", "https://")) and _in_scope(path, _scope(source))
    return _under(path, str(Path(source).expanduser()))


def _covering(sources: list[str], opts: dict | None = None):
    """path -> does one of these sources bring it? For many sources and many paths: _covers() for each pair takes minutes."""
    web = [s for s in sources if s.startswith(("http://", "https://"))]
    roots = {str(Path(s).expanduser()).rstrip("\\/") for s in sources if not s.startswith(("http://", "https://"))}

    def covers(path: str) -> bool:
        return path in roots or any(path[:m.start()] in roots for m in re.finditer(r"[\\/]", path)) or any(_covers(s, path, opts) for s in web)
    return covers


def _set_sources(cid: str, add, remove, web) -> dict:
    c = get_collection(cid)
    if not c:
        raise KeyError(cid)
    remove = set(remove)
    src = [s for s in c["sources"] if s not in remove]
    wopts = {k: v for k, v in (c.get("web") or {}).items() if k not in remove}
    same = lambda s: s if s.startswith(("http://", "https://")) else os.path.normcase(s).rstrip("\\/")  # \\NAS\Docs is \\nas\docs\
    for s in add:
        s = s.strip()
        if s.startswith(("http://", "https://")):
            s = check_url(s)
        if s and same(s) not in map(same, src):
            src.append(s)
        if s.startswith(("http://", "https://")):
            wopts[s] = {"depth": int((web or {}).get("depth", -1)), "max": int((web or {}).get("max", WEB_MAX))}
    db().execute("UPDATE collections SET sources=?, web=? WHERE id=?",
                 (json.dumps(src, ensure_ascii=False), json.dumps(wopts, ensure_ascii=False), cid))
    if remove:  # drop docs that came from removed sources, unless another source has them too
        out, still = _covering(list(remove)), _covering(src, wopts)
        for d in db().execute("SELECT id, path FROM docs WHERE coll=?", (cid,)).fetchall():
            if out(d["path"]) and not still(d["path"]):
                db().execute("DELETE FROM chunks WHERE doc=?", (d["id"],))
                db().execute("DELETE FROM docs WHERE id=?", (d["id"],))
        for r in remove:  # Flintbox's own copy of an uploaded file
            if _under(r, str(RAG_DIR / "files" / cid)) and r != str(RAG_DIR / "files" / cid):
                Path(r).unlink(missing_ok=True)
        _changed(cid)
    return get_collection(cid)


def save_upload(cid: str, name: str, data: bytes) -> str:
    d = RAG_DIR / "files" / cid
    d.mkdir(parents=True, exist_ok=True)
    p, i = d / Path(name).name, 1
    while p.exists() and p.read_bytes() != data:  # another document of the same name: both stay
        i += 1
        p = d / f"{Path(name).stem} ({i}){Path(name).suffix}"
    p.write_bytes(data)
    set_sources(cid, add=[str(p)])
    return str(p)


def docs(cid: str) -> list[dict]:
    with _lock:
        return [dict(r) for r in db().execute(
            "SELECT id,path,title,size,n_chunks,mtime,hash FROM docs WHERE coll=? ORDER BY path", (cid,)).fetchall()]


# ------------------------------------------------------------------ text extraction
def extract_text(p: Path) -> str:
    return doctext.extract(p)[0]


# ------------------------------------------------------------------ chunks
PLACE = re.compile(r"\[(page|slide|sheet) [^\]\n]*\]")
HEADING = re.compile(r"(#{1,6})\s+(\S.*)")


def _split(text: str, size: int, overlap: int) -> list[str]:
    """A paragraph as pieces of at most `size`: on lines, then sentences, then hard."""
    if len(text) <= size:
        return [text]
    pieces = []
    for line in text.split("\n"):
        for s in [line] if len(line) <= size else re.split(r"(?<=[.!?])\s+", line):
            at = 0  # not s = s[...]: copying the rest every time takes minutes for a file in one line
            while len(s) - at > size:
                pieces.append(s[at:at + size])
                at += size - overlap
            pieces.append(s[at:])
    return pieces


def _blocks(text: str, headings: bool) -> list[tuple[str, str, str, str]]:
    """(place, headings above it, kind, text) of every paragraph, heading and table."""
    out: list[tuple[str, str, str, str]] = []
    stack: list[tuple[int, str]] = []
    place, fence = "", False
    para: list[str] = []
    kind = "text"
    above = lambda: " › ".join(t for _, t in stack)

    def flush():
        t = "\n".join(para).strip()
        if t:
            out.append((place, above(), kind, t))
        para.clear()

    for line in text.split("\n"):
        bare = line.strip()
        row = bare.startswith("|") and bare.endswith("|") and len(bare) > 2 and not fence
        if (kind == "table") != row or not bare and not fence:
            flush()
            kind = "table" if row else "text"
        if headings and bare.startswith("```"):
            fence = not fence
        if not fence and PLACE.fullmatch(bare):
            flush()
            place = bare
        elif headings and not fence and (m := HEADING.fullmatch(bare)):
            flush()
            level = len(m.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            out.append((place, above(), "heading", bare))
            stack.append((level, m.group(2).strip()[:80]))
        else:
            para.append(line)
    flush()
    return out


def chunk_text(text: str, size: int = CHUNK, overlap: int = 100, headings: bool = False) -> list[str]:
    """Cut a text into chunks of about `size` characters. A chunk starts at a heading where possible, and its first line
    says where it is from ("[page 3] Travel rules › Hotels"). A table that is cut keeps its column names in every chunk."""
    text = re.sub(r"\r\n?", "\n", text).strip()
    chunks: list[str] = []
    cur, start, here = "", ("", ""), ""  # here: the page, slide or sheet of the last text in cur

    def close():
        nonlocal cur
        body = cur.strip()
        where = " ".join(filter(None, start))
        if len(body) > 20:
            chunks.append(f"{where}\n{body}" if where else body)
        cur = ""

    fresh = False  # cur holds only the end of the chunk before

    def put(t, kind):
        """A text, over as many chunks as it needs."""
        nonlocal cur, start, fresh
        glue = "\n\n"
        for piece in _split(t, size, overlap):
            if cur and len(cur) + len(piece) + 2 > size:
                tail = cur[-overlap:] if overlap and kind == "text" and not fresh else ""
                if not fresh:
                    close()
                cur = tail[tail.find(" ") + 1:] if " " in tail else tail
                start, fresh = (place, above), bool(cur)
            if not cur:
                start = (place, above)
            cur = f"{cur}{glue}{piece}" if cur else piece
            glue = " " if "\n" not in t else "\n"  # the parts of one paragraph stay one paragraph
            fresh = False

    for place, above, kind, t in _blocks(text, headings):
        long = size // 3 if not place.startswith("[sheet") else 20  # rows of two sheets do not belong together
        if cur and (place != here and len(cur) > long or kind == "heading" and len(cur) > size // 3):
            if fresh:
                cur = ""
            else:
                close()
        if cur and place != here:  # a short page and the next one in one piece: each keeps its number
            cur = f"{cur}\n\n{place}"
        here = place
        head, *rows = t.split("\n") if kind == "table" and len(t) > size else [""]
        if rows and re.fullmatch(r"[|\s:\-]+", rows[0]):  # Markdown's line below the column names
            rows = rows[1:]
        if rows:  # a single row is a text: a page laid out with a table
            if len(head) > size // 2:  # too long to stand in every chunk: once in full, then its beginning
                put(head, "text")
                close()
                head = head[:size // 2]
            if len(cur) + len(head) > size // 2:
                if not fresh:
                    close()
                cur = ""
            if not cur:
                start = (place, above)
            cur = f"{cur}\n\n{head}" if cur else head
            n = 0
            for r in (x for row in rows for x in _split(row, size, 0)):
                if n and len(cur) + len(r) > size:
                    close()
                    start, cur = (place, above), head
                cur += "\n" + r
                n += 1
            close()
            fresh = False
            continue
        put(t, kind)
    if not fresh:
        close()
    return chunks


# ------------------------------------------------------------------ embeddings
def _pack(v: list[float]) -> bytes:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return array("f", [x / n for x in v]).tobytes()


def _prefix(model: str, kind: str) -> str:
    """Some embedding models are trained with task prefixes and work much worse without them."""
    m = model.lower()
    if "nomic" in m:
        return "search_query: " if kind == "query" else "search_document: "
    if re.search(r"(^|[/:_-])e5", m):
        return "query: " if kind == "query" else "passage: "
    if "mxbai" in m and kind == "query":
        return "Represent this sentence for searching relevant passages: "
    return ""


class EmbedError(RuntimeError):
    """The embedding model does not answer as it should. down: it cannot be reached, so no other document will work either."""

    def __init__(self, text: str, down: bool = False):
        super().__init__(text)
        self.down = down
        # it loads its model or has too much to do at the moment; not 500, which some servers also send for a text they cannot take
        self.busy = bool(re.match(r"Embedding error \((?:408|425|429|502|503|504)\)", text))


async def embed(provider_id: str, model: str, texts: list[str], kind: str = "doc") -> list[list[float]]:
    pre = _prefix(model, kind)
    texts = [pre + t for t in texts]
    cfg = load()
    from . import policy, tls
    from .config import NoConnection
    try:
        p = get_provider(cfg, provider_id)
    except NoConnection as e:
        raise EmbedError(str(e), down=True) from None
    if not policy.provider_allowed(p["base_url"], bool(p.get("engine"))):
        raise EmbedError(f"Your organization's policy does not allow the model endpoint {p['base_url']}.", down=True)
    headers = {"Content-Type": "application/json", **(p.get("headers") or {})}
    if p.get("api_key"):
        headers["Authorization"] = f"Bearer {p['api_key']}"
    async with httpx.AsyncClient(timeout=120, verify=tls.verify(p), trust_env=tls.by_proxy(p["base_url"])) as c:
        r = await c.post(p["base_url"].rstrip("/") + "/embeddings", headers=headers,
                         json={"model": model, "input": texts})
        if r.status_code >= 400:
            raise EmbedError(f"Embedding error ({r.status_code}): {r.text[:300]}")
        data = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
        return [d["embedding"] for d in data]


# ------------------------------------------------------------------ indexing
def _is_picture(path: str | Path) -> bool:
    return not str(path).startswith(("http://", "https://")) and Path(path).suffix.lower() in pictures.EXT


def with_pictures(cid: str) -> bool:
    with _lock:
        r = db().execute("SELECT pictures FROM collections WHERE id=?", (cid,)).fetchone()
    return bool(r and r["pictures"])


def _wanted(f: Path, root: Path | None = None, pics: bool = False) -> bool:
    """A file the indexer takes: a known text/document type (`pics`: or a picture), not too big, not an Office lock or temp file."""
    if f.name.startswith(("~$", ".~lock")) or f.suffix.lower() not in TEXT_EXT and not (pics and _is_picture(f)):
        return False
    if root is not None and root != f and any(part.lower() in SKIP_DIRS for part in f.relative_to(root).parts[:-1]):
        return False
    try:
        return f.is_file() and f.stat().st_size <= (MAX_PDF if f.suffix.lower() == ".pdf" else MAX_FILE)
    except OSError:
        return False


def _refused(f: Path, pics: bool | None = None) -> str:
    """Why a file the user chose is not taken; "" when it is. Unlike in a folder, any plain text will do."""
    if _wanted(f, None, bool(pics)):
        return ""
    try:
        if f.stat().st_size > MAX_FILE and f.suffix.lower() != ".pdf" or f.stat().st_size > MAX_PDF:
            return "too large"
        if pics is False and _is_picture(f):
            return "pictures are switched off for this knowledge base"
        with open(f, "rb") as fh:
            return "this type of file cannot be read" if f.suffix.lower() in TEXT_EXT or doctext.binary(fh.read(4096)) else ""
    except OSError as e:
        return str(e)


def _under(path: str, root: str) -> bool:
    r = root.rstrip("\\/")
    return path == r or path.startswith(r + "\\") or path.startswith(r + "/")


def local_sources(coll: dict) -> list[str]:
    return [s for s in coll["sources"] if not s.startswith(("http://", "https://"))]


# folder watcher state, written by ragwatch in the process that runs the watcher and read by every app
WATCH_FILE = RAG_DIR / "watch.json"
_watch_cache: tuple[float, dict] = (0.0, {})


def watch_state(cid: str) -> dict | None:
    global _watch_cache
    try:
        mt = WATCH_FILE.stat().st_mtime
        if mt != _watch_cache[0]:
            _watch_cache = (mt, json.loads(WATCH_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
    st = _watch_cache[1]
    if time.time() - st.get("alive", 0) > 60:  # the watching process is gone
        return None
    return (st.get("collections") or {}).get(cid)


def _iter_files(src: str, unread: list[str] | None = None, pics: bool = False):
    """The files of a source. `unread` collects the folders that cannot be read now."""
    p = Path(src).expanduser()
    if os.path.isfile(p):  # not p.is_file(): that raises some errors of a network and hides others
        if not _refused(p, pics):
            yield p
    elif os.path.isdir(p):
        for folder, dirs, files in os.walk(p, onerror=lambda e: unread.append(str(e.filename)) if unread is not None else None):
            dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS)
            for f in sorted(files):
                if _wanted(Path(folder, f), None, pics):
                    yield Path(folder, f)


# ------------------------------------------------------------------ web: whole-site crawl
WEB_MAX = 3000          # default page cap per URL source
WEB_CONC = 6            # parallel requests per site
WEB_PAUSE = 2.0         # s before pages of a busy site are asked for once more
SKIP_EXT = re.compile(r"\.(png|jpe?g|gif|webp|avif|svg|ico|bmp|tiff?|mp[34]|m4a|wav|ogg|flac|webm|avi|mov|mkv|wmv|zip|rar|7z|"
                      r"tar|gz|tgz|bz2|xz|exe|msi|dmg|iso|apk|bin|css|js|mjs|map|woff2?|ttf|eot|otf|rss|atom|ics|vcf)$", re.I)
DOC_EXT = {".pdf", ".docx", ".pptx", ".xlsx", ".odt", ".txt", ".md", ".csv"}
_TRACK = re.compile(r"^(utm_\w+|fbclid|gclid|mc_cid|mc_eid|sessionid|phpsessid|sid)$", re.I)


_VIEW = re.compile(r"^(print\w*|view|format|amp|output|share|ref|source|from|replytocom|sort\w*|order\w*|dir|highlight|theme)$", re.I)  # the same page, shown differently
_MAYBE = re.compile(r"^(view|source|from|dir|theme)$", re.I)  # of those, the ones that also tell pages apart: ?view=contact


def _norm_url(u: str) -> str:
    from urllib.parse import parse_qsl, urldefrag, urlencode, urlsplit, urlunsplit
    u = urldefrag(u.strip())[0]
    p = urlsplit(u)
    host = (p.hostname or "").lower()
    port = f":{p.port}" if p.port and not ((p.scheme == "http" and p.port == 80) or (p.scheme == "https" and p.port == 443)) else ""
    q = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _TRACK.match(k)])
    return urlunsplit((p.scheme.lower(), host + port, p.path or "/", q, ""))


def _link(u: str) -> str:
    """_norm_url for an address from a page: '' when it is none (http://host:port/, a broken IPv6 address)."""
    try:
        return _norm_url(u)
    except ValueError:
        return ""


def check_url(u: str) -> str:
    """An address the user typed; ValueError with a text for them when it cannot be one."""
    u = u.strip()
    from urllib.parse import urlsplit
    if re.search(r"\s", u) or not _link(u) or not re.fullmatch(r"[^\s/?#@]*[^\s/?#@.]", urlsplit(u).hostname or ""):
        raise ValueError(f"This is not a web address: {u}")
    return u


def _scope(url: str) -> tuple[str, str, str]:
    """(host without www, path prefix, url prefix) – everything below the given address belongs to the crawl."""
    from urllib.parse import urlsplit
    p = urlsplit(_norm_url(url))
    path = p.path or "/"
    if not path.endswith("/"):
        last = path.rsplit("/", 1)[-1]
        path = path.rsplit("/", 1)[0] + "/" if "." in last else path + "/"
    host = (p.hostname or "").removeprefix("www.")
    return host, path, f"{p.scheme}://{p.netloc}{path}"


def _in_scope(u: str, scope: tuple[str, str, str]) -> bool:
    from urllib.parse import urlsplit
    p = urlsplit(u)
    if p.scheme not in ("http", "https") or (p.hostname or "").removeprefix("www.") != scope[0]:
        return False
    path = p.path or "/"
    return (path.startswith(scope[1]) or path + "/" == scope[1]) and not SKIP_EXT.search(path)


class _Links:
    """Links, <base>, canonical and robots meta of an HTML page."""

    def __init__(self, html: str, url: str):
        from html.parser import HTMLParser
        from urllib.parse import urljoin
        out, meta = [], {"base": url, "noindex": False, "nofollow": False, "canonical": ""}

        class P(HTMLParser):
            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                if tag == "base" and a.get("href"):
                    meta["base"] = urljoin(url, a["href"])
                elif tag in ("a", "area") and a.get("href") and "nofollow" not in (a.get("rel") or ""):
                    out.append(a["href"])
                elif tag in ("frame", "iframe") and a.get("src"):
                    out.append(a["src"])
                elif tag == "link" and a.get("href") and (a.get("rel") or "").lower() in ("next", "prev", "alternate"):
                    if not (a.get("type") or "").startswith("application/"):
                        out.append(a["href"])
                elif tag == "link" and (a.get("rel") or "").lower() == "canonical" and a.get("href"):
                    meta["canonical"] = a["href"]
                elif tag == "meta" and (a.get("name") or "").lower() == "robots":
                    c = (a.get("content") or "").lower()
                    meta["noindex"] = "noindex" in c or "none" in c
                    meta["nofollow"] = "nofollow" in c or "none" in c

        try:
            P(convert_charrefs=True).feed(html)
        except Exception:  # noqa: BLE001 – broken HTML: keep what we got
            pass
        self.meta = meta
        def join(h: str) -> str:
            try:
                return urljoin(meta["base"], h.strip())
            except ValueError:
                return ""
        self.links = [] if meta["nofollow"] else [
            u for h in out if not h.strip().lower().startswith(("javascript:", "mailto:", "tel:", "data:", "#")) and (u := join(h))]


def _html_text(html: str, url: str) -> tuple[str, str]:
    from .tools.web import _Text
    t = _Text(url)
    try:
        t.feed(html)
    except Exception:  # noqa: BLE001
        pass
    text = re.sub(r" <https?://[^>\s]+>", "", t.text())  # link targets are noise for retrieval
    return text, (re.sub(r"\s+", " ", t.title).strip() or url)


def _doc_text(data: bytes, url: str, ct: str) -> str:
    import tempfile
    from urllib.parse import urlsplit
    ext = Path(urlsplit(url).path).suffix.lower()
    if "pdf" in ct:
        ext = ".pdf"
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / f"doc{ext or '.txt'}"
        f.write_bytes(data)
        return extract_text(f)


async def _sitemap_urls(c: httpx.AsyncClient, root: str, robots_txt: str, limit: int, missed: set[str] | None = None) -> list[str]:
    """The addresses in the sitemaps of a site. missed: gets the sitemaps that did not answer now, also when asked twice."""
    todo = [l.split(":", 1)[1].strip() for l in robots_txt.splitlines() if l.lower().startswith("sitemap:")]
    todo += [root + "sitemap.xml", root + "sitemap_index.xml"]
    seen, urls = set(), []
    while todo and len(seen) < 60 and len(urls) < limit * 3:
        sm = todo.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        try:
            for again in (True, False):
                try:
                    r = await _load(c, sm, True)
                except httpx.TransportError as e:
                    r = None
                    again = again and not isinstance(e, httpx.TimeoutException)  # that was long enough
                if r is not None and r.status_code not in (408, 425, 429) and r.status_code < 500:
                    break
                if not again:
                    r = None
                    break
                await asyncio.sleep(WEB_PAUSE)
            if r is None:
                if missed is not None:
                    missed.add(sm)
                continue
            if r.status_code != 200:
                continue
            index, locs = await asyncio.to_thread(_read_sitemap, r.content)
        except Exception:  # noqa: BLE001
            continue
        if index:
            todo += locs
        else:
            urls += locs
    return urls


def _read_sitemap(body: bytes) -> tuple[bool, list[str]]:
    """(is it a list of other sitemaps?, the addresses in it), also of a packed one; of a huge or damaged one what is readable."""
    if body[:2] == b"\x1f\x8b":
        import zlib
        body = zlib.decompressobj(31).decompress(body, MAX_FILE)  # a small file can hold gigabytes of blanks
    xml = body.decode("utf-8", "replace")
    found = re.findall(r"<loc>\s*(?:<!\[CDATA\[([^<]*)|([^<]*))", xml, re.I)  # up to the next "<" only: quick also without an end
    return "<sitemapindex" in xml.lower(), [x for a, b in found if (x := re.sub(r"\s+", "", a.partition("]]>")[0] or b))]


async def _load(c: httpx.AsyncClient, url: str, whatever: bool = False) -> httpx.Response:
    """One answer. The body only when it can be a page or a document, and at most MAX_FILE of it (then marked "cut"): a link may
    lead to a disk image or to a stream without an end. whatever: also when it calls itself something else, as sitemaps do."""
    async with c.stream("GET", url) as r:
        ct = r.headers.get("content-type", "").lower()
        body, cut = bytearray(), False
        if r.status_code < 400 and (whatever or "html" in ct or "pdf" in ct or ct.startswith("text/") or Path(r.url.path).suffix.lower() in DOC_EXT):
            async for part in r.aiter_bytes():
                body += part
                if cut := len(body) > MAX_FILE:
                    break
        h = [(k, v) for k, v in r.headers.multi_items() if k.lower() not in ("content-encoding", "transfer-encoding", "content-length")]
        return httpx.Response(r.status_code, headers=h, content=bytes(body), request=r.request, extensions={"cut": cut})


async def crawl(start: str, depth: int = -1, max_pages: int = WEB_MAX, should_stop=None, on_progress=None,
                stats: dict | None = None, trouble: dict | None = None, indexed=()):
    """Breadth-first crawl of every page below `start` (same host, same path prefix), seeded by the site's sitemaps.
    Yields (url, title, text). depth: -1 = unlimited, 0 = only the start page. `stats` counts the pages that could not
    be downloaded, by reason ("HTTP 403", "robots.txt", "error"). `trouble` collects addresses: "busy" (no answer now: too
    many requests, a server error, a timeout), "damaged" (a document that cannot be read), "gone" (404, 410), "refused" (401 or 403 for a
    page known from before) "sitemaps" (they did not answer now) and "endless" (the number of addresses
    asked for, when the crawl was ended because hardly any had a text of its own). `indexed`: pages known from before; when not everything could be
    read, those that were not met are asked for one by one, to find out which are gone."""
    st = stats if stats is not None else {}
    trouble = trouble if trouble is not None else {}
    damaged = trouble.setdefault("damaged", set())
    busy, gone = trouble.setdefault("busy", set()), trouble.setdefault("gone", set())
    refused, missed = trouble.setdefault("refused", set()), trouble.setdefault("sitemaps", set())
    before = set(indexed)
    from urllib.parse import urlsplit
    from urllib.robotparser import RobotFileParser
    from .tools.web import UA, _local
    start = _norm_url(start)
    scope = _scope(start)
    p = urlsplit(start)
    site = f"{p.scheme}://{p.netloc}/"
    limits = httpx.Limits(max_connections=WEB_CONC)
    home = await _local(p.hostname or "")  # a site in the user's own network may be crawled; a site on the internet must not lead there
    known: dict[str, bool] = {}

    async def stay(request: httpx.Request):
        h = request.url.host
        if h not in known:
            known[h] = home or h == p.hostname or not await _local(h)
        if not known[h]:
            raise httpx.RequestError(f"{h} is in the local network", request=request)
    async with httpx.AsyncClient(timeout=40, headers={"User-Agent": UA, "Accept-Language": "hu,en;q=0.8"},
                                 follow_redirects=True, limits=limits, event_hooks={"request": [stay]}) as c:
        robots_txt = ""
        try:
            r = await _load(c, site + "robots.txt", True)
            robots_txt = r.text[:1_000_000] if r.status_code == 200 else ""
        except Exception:  # noqa: BLE001
            pass
        rp = RobotFileParser()
        rp.parse(robots_txt.splitlines())
        allowed = lambda u: rp.can_fetch("*", u)  # noqa: E731
        queue: list[tuple[str, int]] = [(start, 0)]
        seen = {start}
        if depth < 0:  # "1 level" means the pages linked from here, not everything the site lists
            for u in map(_link, await _sitemap_urls(c, site, robots_txt, max_pages, missed)):
                if u and u not in seen and _in_scope(u, scope):
                    seen.add(u)
                    queue.append((u, 1))
        sem = asyncio.Semaphore(WEB_CONC)
        done, hashes, given = 0, set(), set()
        variants: dict[str, list[tuple[str, array]]] = {}  # address -> title and words (as numbers) of the pages that say they are this one
        depths: dict[str, int] = {}
        why_of: dict[str, str] = {}

        async def fetch(u: str):
            async with sem:
                try:
                    r = await _load(c, u)
                except Exception as e:  # noqa: BLE001
                    return u, None, str(e)[:160]
                return u, r, None

        retried, asked, most = False, 0, max_pages * 5 + 200  # pages without a text of their own do not count as pages
        while (queue or (busy and not retried)) and done < max_pages:
            if asked >= most:  # a calendar with "next month" for ever, or "not found" pages that link to more of them
                trouble["endless"] = asked
                break
            if not queue:  # the site was busy: once more, after a pause
                retried = True
                await asyncio.sleep(WEB_PAUSE)
                queue, again = [(u, depths[u]) for u in sorted(busy)], set(busy)
                busy.clear()
                for u in again:
                    st[why_of[u]] -= 1
            if should_stop and should_stop():
                return
            batch, queue = queue[:WEB_CONC * 2], queue[WEB_CONC * 2:]
            ok = [(u, d) for u, d in batch if allowed(u)]
            if len(ok) < len(batch):
                st["robots.txt"] = st.get("robots.txt", 0) + len(batch) - len(ok)
            batch = ok
            asked += len(batch)
            results = await asyncio.gather(*(fetch(u) for u, _ in batch))
            for (u, d), (_, r, err) in zip(batch, results):
                if done >= max_pages:
                    break
                if err or r is None or r.status_code >= 400:
                    why = "error" if err or r is None else f"HTTP {r.status_code}"
                    st[why] = st.get(why, 0) + 1
                    if r is None or r.status_code in (408, 425, 429) or r.status_code >= 500:
                        busy.add(u)
                        depths[u], why_of[u] = d, why
                    elif r.status_code in (404, 410):
                        gone.add(u)
                    elif r.status_code in (401, 403) and u in before:
                        refused.add(u)
                    continue
                final = _norm_url(str(r.url))
                if final != u and (final in seen or not _in_scope(final, scope)):
                    if u == start and final not in seen:
                        trouble["moved"] = final
                    continue  # redirected to a page we already have, or off-site
                seen.add(final)
                ct = r.headers.get("content-type", "").lower()
                ext = Path(urlsplit(final).path).suffix.lower()
                if "html" in ct or "xhtml" in ct:
                    html = doctext.decode_html(r.content, r.charset_encoding)
                    lk = _Links(html, final)
                    if depth < 0 or d < depth:
                        for nu in map(_link, lk.links):
                            if nu and nu not in seen and _in_scope(nu, scope):
                                seen.add(nu)
                                queue.append((nu, d + 1))
                    if lk.meta["noindex"]:
                        continue
                    named = _variant_of(final, lk.meta, scope)
                    final = _canonical(final, lk.meta, scope)
                    if final in given:
                        continue
                    text, title = _html_text(html, final)
                    if "?" in final or lk.meta["canonical"]:  # ?id=5&color=red of ?id=5: one document, unless it says something else (?id=5&page=2)
                        its = named or final
                        words, others = array("I", (hash(x) & 0xFFFFFFFF for x in text.split())), variants.setdefault(its, [])
                        near = [o for t, o in others if t == title or "?" in its]  # /index.php can be named by pages that only look alike
                        if near and (n := Counter(words)) and any((n & Counter(o)).total() >= .9 * max(len(words), len(o)) for o in near):
                            continue
                        others.append((title, words))
                elif "pdf" in ct or ext in DOC_EXT or ct.startswith("text/"):
                    if r.extensions.get("cut"):
                        continue
                    try:
                        text = await asyncio.to_thread(_doc_text, r.content, final, ct)
                    except Exception:  # noqa: BLE001 – damaged or protected with a password
                        st["unreadable document"] = st.get("unreadable document", 0) + 1
                        damaged.add(final)
                        continue
                    title = Path(urlsplit(final).path).name or final
                else:
                    continue
                if len(text.strip()) < 40:
                    continue
                hk = hash(text)
                if hk in hashes:  # same page under another address (/ vs /index.html, ?print=1, …)
                    continue
                hashes.add(hk)
                done += 1
                if on_progress:
                    on_progress(done, done + len(queue), final)
                given.add(final)
                yield final, title, text
        # Nothing read at all: the site is down, and asking for every other page would only wait. depth 0: the others are not ours.
        left = [u for u in indexed if (busy or refused or missed) and given and depth and u not in given and u not in busy and u not in gone
                and u not in damaged and u not in refused and allowed(u)][:300]
        failed = 0
        for i in range(0, len(left), WEB_CONC):
            if should_stop and should_stop():
                return
            for u, r, _ in await asyncio.gather(*(fetch(u) for u in left[i:i + WEB_CONC])):
                if r is not None and r.status_code in (404, 410):
                    gone.add(u)
                elif r is not None and r.status_code in (401, 403):
                    refused.add(u)
                elif r is None or r.status_code == 429 or r.status_code >= 500:
                    failed += WEB_CONC if r is not None and r.status_code == 429 else 1
            if failed >= WEB_CONC:  # the site cannot or will not answer now; the next run asks again
                return


def _variant_of(url: str, meta: dict, scope: tuple[str, str, str]) -> str:
    """The address a page gives as its own when that keeps a part of this page's parameters, else "". It is only a hint: many
    sites name the first page of a list on all of them."""
    from urllib.parse import parse_qsl, urljoin, urlsplit
    try:
        c = _link(urljoin(meta["base"], meta["canonical"])) if meta["canonical"] else ""
    except ValueError:
        return ""
    if not c or not _in_scope(c, scope) or urlsplit(c).path != urlsplit(url).path:
        return ""
    own, its = set(parse_qsl(urlsplit(url).query)), set(parse_qsl(urlsplit(c).query))
    return c if its < own and (its or all(_VIEW.match(k) for k, _ in own)) else ""


def _canonical(url: str, meta: dict, scope: tuple[str, str, str]) -> str:
    """The address the page gives as its own, for the same page under another one (?print=1, /old/name). Many sites name
    their start page on every page by mistake: only an address that ends the same way counts."""
    from urllib.parse import parse_qsl, urljoin, urlsplit
    try:
        c = _link(urljoin(meta["base"], meta["canonical"])) if meta["canonical"] else ""
    except ValueError:  # http://[site]/: a template nobody filled in
        return url
    if c and any(_MAYBE.match(k) or not _VIEW.match(k) for k, _ in set(parse_qsl(urlsplit(url).query)) ^ set(parse_qsl(urlsplit(c).query))):
        return url  # index.php?id=5 is a page of its own, also when every page names index.php
    end = lambda u: (urlsplit(u).path.rstrip("/").rsplit("/", 1)[-1])  # noqa: E731
    return c if c and _in_scope(c, scope) and end(c) == end(url) else url


async def _fetch_url(url: str) -> tuple[str, str]:
    """One page (kept for callers that need a single URL)."""
    async for _u, title, text in crawl(url, depth=0, max_pages=1):
        return text, title
    raise RuntimeError("The page is not readable")


class Superseded(Exception):
    """The knowledge base was deleted, or its embedding model changed, while a run was busy with it."""


def _state(cid: str) -> tuple | None:
    """What a run depends on: when the knowledge base was made, how it is embedded and how pictures are read. None: it is gone."""
    r = db().execute(f"SELECT created, embed_provider, embed_model, {', '.join(PICTURES)} FROM collections WHERE id=?", (cid,)).fetchone()
    return tuple(r) if r else None


def _store_doc(cid: str, path: str, title: str, mtime: float, size: int, chunks: list[str],
               vecs: list[list[float]] | None, h: str = "", state: tuple | None = None, removed=lambda path: False, picture: str = ""):
    if vecs is not None and len(vecs) != len(chunks):
        raise EmbedError(f"Embedding error: {len(vecs)} vectors for {len(chunks)} passages")
    clean = lambda s: s.encode("utf-8", "replace").decode("utf-8")  # half an emoji cannot be stored  # noqa: E731
    rows = [(i, clean(t), _pack(vecs[i]) if vecs else None) for i, t in enumerate(chunks)]
    title = clean(title)
    with _write() as c:
        if state is not None and _state(cid) != state:
            raise Superseded
        if removed(path):  # its source was taken out while the document was read
            return
        old = c.execute("SELECT id FROM docs WHERE coll=? AND path=?", (cid, path)).fetchone()
        if old:
            c.execute("DELETE FROM chunks WHERE doc=?", (old["id"],))
            c.execute("UPDATE docs SET title=?, mtime=?, size=?, n_chunks=?, hash=?, picture=? WHERE id=?",
                      (title, mtime, size, len(chunks), h, picture, old["id"]))
            did = old["id"]
        else:
            did = c.execute("INSERT INTO docs(coll,path,title,mtime,size,n_chunks,hash,picture) VALUES(?,?,?,?,?,?,?,?)",
                            (cid, path, title, mtime, size, len(chunks), h, picture)).lastrowid
        c.executemany("INSERT INTO chunks(coll,doc,ord,text,vec) VALUES(?,?,?,?,?)",
                      [(cid, did, *r) for r in rows])
        _changed(cid)


def _gone(path: str, root: Path, pics: bool = False) -> bool:
    """Is an indexed file no longer there, or no longer one to index? "No" when only the connection to it is broken: Windows calls
    that "file not found" as well."""
    try:
        os.stat(path)
    except OSError as e:
        code = getattr(e, "winerror", None)
        return code in (2, 3, 267) if code else isinstance(e, (FileNotFoundError, NotADirectoryError))
    return bool(_refused(Path(path), pics)) if str(root) == path else not _wanted(Path(path), root, pics)


def _missing(root: Path, known: list[str], found: set[str], pics: bool = False) -> tuple[set[str], bool]:
    """(what is gone of the indexed files below a source, is the source itself there?). Asked in this order: a NAS that is lost
    while its files are listed looks like a folder without files."""
    cased = _renamed(known, found)
    gone = {p for p in known if p not in found and _under(p, str(root)) and (p in cased or _gone(p, root, pics))}
    return gone, netfolder.exists(root)


def _renamed(known, found) -> set[str]:
    """Indexed paths of files whose name changed in upper and lower case only: Windows finds them under the old name as well."""
    now = {os.path.normcase(f) for f in found}
    return {p for p in known if p not in found and os.path.normcase(p) in now}


def _spelled(path: str, root: str, seen: dict[str, list[str]]) -> str:
    """A path below `root` as the names are written on the disk now. seen: the folders that were listed already."""
    if os.path.normcase("A") == "A" or not _under(path, root):
        return path
    at = root.rstrip("\\/")
    for part in Path(path[len(at):].lstrip("\\/")).parts:
        if at not in seen:
            try:
                seen[at] = os.listdir(at + os.sep)
            except OSError:
                return path
        name = part if part in seen[at] else next((n for n in seen[at] if n.lower() == part.lower()), "")
        if not name:
            return path
        at = os.path.join(at + os.sep, name)
    return at


def _look_at(files: list[Path], known: dict[str, dict], full: bool, sources: list[str], stopped) -> tuple[list, set[str]]:
    """([(file, its state or the error)] of those to read, the sources that are lost)."""
    out, lost = [], set()
    for f in files:
        if stopped():
            break
        path = str(f)
        if any(_under(path, r) for r in lost):
            continue
        try:
            st = os.stat(f)
            was = known.get(path)
            if full or not was or abs(was["mtime"] - st.st_mtime) >= 1 or was["size"] != st.st_size:  # a copy can keep its old time
                out.append((f, st))
        except OSError as e:
            root = next((r for r in sources if _under(path, r)), None)
            if root and not netfolder.exists(root):
                lost.add(root)
            else:
                out.append((f, e))
    return out, lost


def _changed_files(coll: dict, paths: set[str]) -> tuple[list[Path], set[str]]:
    """For a watcher run: the files to (re)index among the changed paths, and the indexed paths that are gone."""
    roots = [s for s in local_sources(coll) if netfolder.exists(s)]  # a vanished source keeps its index
    files: dict[str, Path] = {}
    gone: set[str] = set()
    known, pics = [d["path"] for d in docs(coll["id"])], bool(coll["pictures"])
    listed: dict[str, list[str]] = {}
    for p in paths:
        root = next((r for r in roots if _under(p, r)), None)
        if root is None:
            continue
        if (now := _spelled(p, root, listed)) != p:
            gone.update(k for k in known if _under(k, p))
            p = now
        f = Path(p)
        if os.path.isdir(f):
            files.update((str(x), x) for x in _iter_files(p, None, pics))
            r = Path(root)
            if r != f and any(part.lower() in SKIP_DIRS for part in f.relative_to(r).parts):
                files = {k: v for k, v in files.items() if not _under(k, p)}
        elif _wanted(f, Path(root), pics) if os.path.isdir(root) else os.path.isfile(f) and not _refused(f, pics):
            files[str(f)] = f
        if not netfolder.exists(f):
            gone.update(k for k in known if _under(k, p) and _gone(k, Path(root), pics))
    gone |= _renamed(known, set(files))
    there = [r for r in roots if netfolder.exists(r)]  # asked last: when a NAS goes, all its files seem to be deleted
    return [f for f in files.values() if any(_under(str(f), r) for r in there)], {g for g in gone if any(_under(g, r) for r in there)}


def start_index(cid: str, full: bool = False, paths: set[str] | None = None, local: bool = False) -> tasks.Task:
    """Index a collection. paths: only these changed files/folders (the folder watcher); otherwise every source,
    skipping files whose modification time is unchanged. local: files and folders only, web pages stay as they are. While a run is busy, what it does not cover yet (new sources, a
    changed search mode, a full rebuild) is done by another one right after it."""
    coll = get_collection(cid)
    if not coll:
        raise KeyError(cid)
    local = local or paths is not None
    plan = {"full": full, "paths": paths, "local": local, "covers": (coll["sources"], coll["web"], _state(cid))}
    t = tasks.running("index", cid)
    if t:
        now = _runs.get(t.id)
        if paths is not None or (full and not (now and now["full"])) or (now and (now["paths"] is not None or now["local"] and not local or now["covers"] != plan["covers"])):
            w = _next.get(cid)
            both = None if paths is None or (w and w["paths"] is None) else (w["paths"] if w else set()) | set(paths)
            _next[cid] = {"full": full or bool(w and w["full"]), "paths": both, "local": local and (not w or w["local"])}
        return t
    state = _state(cid)

    async def run(task: tasks.Task):
        import hashlib
        task.progress(detail="Collecting files…")
        files: list[Path] = []
        pics = bool(coll["pictures"])
        webs: list[str] = []
        errors: list[str] = []
        keep: list[str] = []  # local sources that are not there now: their documents stay indexed
        gone_paths: set[str] = set()
        unread: list[str] = []  # folders below them that cannot be read now
        here: list[tuple[str, set[str]]] = []  # the others, with the files found in them
        NOT_THERE = "not found (drive or folder not available) – kept its previous index"
        if paths is not None:
            files, gone_paths = await asyncio.to_thread(_changed_files, coll, paths)
        else:
            for s in coll["sources"]:
                if s.startswith(("http://", "https://")):
                    if not local:
                        webs.append(s)
                elif not await netfolder.there(Path(s).expanduser()):
                    keep.append(s)
                    errors.append(f"{s}: {NOT_THERE}")
                else:
                    found = await asyncio.to_thread(lambda s=s: list(_iter_files(s, unread, pics)))
                    here.append((s, {str(f) for f in found}))
                    files += found
                    if why := await asyncio.to_thread(lambda p=Path(s).expanduser(): _refused(p, pics) if os.path.isfile(p) else ""):
                        errors.append(f"{Path(s).name}: not indexed, {why}")
        known = {d["path"]: d for d in docs(cid)}
        for u in unread:
            if any(_under(p, u) for p in known):
                keep.append(u)
                errors.append(f"{u}: the folder cannot be read now – kept its previous index")
        really_gone: set[str] = set()
        for s, found in here:
            gone, there = await asyncio.to_thread(_missing, Path(s).expanduser(), list(known), found, pics)
            really_gone |= gone
            if not there:
                keep.append(s)
                errors.append(f"{s}: {NOT_THERE}")
        with _lock:  # stored without their text by Flintbox 0.24 or older: read them again
            for r in db().execute("SELECT path FROM docs d WHERE coll=? AND n_chunks>0 AND NOT EXISTS "
                                  "(SELECT 1 FROM chunks k WHERE k.doc=d.id)", (cid,)).fetchall():
                known[r["path"]].update(mtime=-1, hash="")
        seen: set[str] = {p for p in known if local and p.startswith(("http://", "https://"))}
        stats = {"chunks": 0, "pages": 0, "unchanged": 0}
        emb = (coll["embed_provider"], coll["embed_model"]) if coll["embed_model"] else None
        size = int(coll.get("chunk_chars") or CHUNK)

        taken: tuple = (None, None)  # the sources as they are stored, and what follows from them

        def taken_out():
            """path -> did the user take the source of this document out since the run began?"""
            nonlocal taken
            with _lock:
                r = db().execute("SELECT sources FROM collections WHERE id=?", (cid,)).fetchone()
            text = r["sources"] or "[]" if r else "[]"
            if taken[0] != text:  # worked out once per change, not for every document
                now = json.loads(text)
                out = set(coll["sources"]) - set(now)
                was, still = _covering(list(out)), _covering(now)
                taken = text, (lambda path: was(path) and not still(path)) if out else lambda path: False
            return taken[1]

        def removed(path: str) -> bool:
            return taken_out()(path)

        if full and paths is None and size == {1: 1600, 2: 800, 3: 800}.get(coll.get("format") or 1):  # the default of its time
            size = _size(coll["embed_model"])
            update_collection(cid, chunk_chars=size)

        async def store(path: str, title: str, text: str, mtime: float, fsize: int, h: str = "", headings: bool = True, picture: str = ""):
            chunks = await asyncio.to_thread(chunk_text, text, size, size // 10, headings)
            if not chunks and _is_picture(path) and text.strip():  # a label with a part number: too short for a passage of a document, all there is here
                chunks = [text.strip()]
            vecs = None
            if emb and chunks:
                vecs = []
                for b in range(0, len(chunks), 32):
                    task.check()
                    try:
                        vecs += await embed(emb[0], emb[1], [f"{title}\n{c}" for c in chunks[b:b + 32]])
                    except httpx.TransportError as e:
                        raise EmbedError(f"The embedding model {emb[1]} cannot be reached: {e or type(e).__name__}", down=True) from None
            await asyncio.to_thread(_store_doc, cid, path, title, mtime, fsize, chunks, vecs, h, state, removed, picture)
            stats["chunks"] += len(chunks)

        broken = 0  # refused by the embedding model, one after the other
        retry: list[str] = []  # files another program has open now, or that came while the embedding server was busy

        async def failed(name: str, e: Exception, path: str = ""):
            nonlocal broken
            errors.append(f"{name}: {str(e)[:200]}")
            if isinstance(e, EmbedError):
                broken += 1
                if e.down:
                    raise RuntimeError(str(e)) from None
                if broken > 2:  # is it the documents, or does the model not work at all?
                    try:
                        await embed(emb[0], emb[1], ["test"])
                    except Exception:  # noqa: BLE001
                        raise RuntimeError(str(e)) from None
                    broken = 0
                if e.busy and path:
                    retry.append(path)
            elif path and isinstance(e, OSError):
                retry.append(path)

        task.progress(0, len(files))
        roots = [str(Path(s).expanduser()) for s in local_sources(coll)]
        lost: set[str] = set()
        seen.update(map(str, files))
        to_read, off = await asyncio.to_thread(_look_at, files, known, full, roots, lambda: task.cancelled)
        to_read = list({str(f): (f, st) for f, st in to_read}.values())  # a folder and one below it can both be sources
        done = len(files) - len(to_read)
        to_read.sort(key=lambda x: _is_picture(x[0]))  # documents first: pictures take longer
        reader, waiting = pictures.Reader(coll), []
        with _lock:
            kept = dict(db().execute("SELECT path, picture FROM docs WHERE coll=? AND picture<>''", (cid,)).fetchall()) if pics else {}

        def was_read(f: Path, st) -> str | None:
            """The text that an earlier run got from the same picture with the same settings."""
            was = json.loads(kept.get(str(f)) or "{}")
            return was["text"] if [was.get(k) for k in ("mtime", "size", "how")] == [st.st_mtime, st.st_size, reader.how] else None
        look = [f for f, st in to_read if _is_picture(f) and not isinstance(st, OSError) and was_read(f, st) is None]

        async def picture(f: Path, st) -> tuple[str, str, str]:
            """(text, what is missing, what to keep with the document)"""
            nonlocal look
            if (text := was_read(f, st)) is not None:
                return text, "", kept[str(f)]
            look = look[look.index(f):]
            text, missing, whole = await reader.text(f, look, lambda: task.cancelled)
            now = {"mtime": st.st_mtime, "size": st.st_size, "how": reader.how, "text": text.encode("utf-8", "replace").decode("utf-8")}
            if whole:
                kept[str(f)] = json.dumps(now, ensure_ascii=False)  # a file can come twice, from a folder and the one above it
            return text, missing, kept[str(f)] if whole else ""

        def connection_lost(root: str):
            lost.add(root)
            if root not in keep:
                errors.append(f"{root}: not available any more – what was not read yet follows with the next run")
        for r in off:
            connection_lost(r)
        for i, (f, st) in enumerate(to_read, done):
            task.check()
            path = str(f)
            if removed(path) or any(_under(path, r) for r in lost):
                continue
            task.progress(i, detail=f.name)
            try:
                if isinstance(st, OSError):
                    raise st
                keep_text = ""
                if _is_picture(f):
                    text, missing, keep_text = await picture(f, st)
                else:
                    text, missing = await asyncio.to_thread(doctext.extract, f, lambda: task.cancelled)
                task.check()
                if missing:
                    errors.append(f"{f.name}: {missing}")
                await store(path, f.name, text, st.st_mtime, st.st_size, headings=f.suffix.lower() in doctext.HEADED, picture=keep_text)
            except pictures.Waiting:
                waiting.append(path)
            except (asyncio.CancelledError, Superseded):
                raise
            except Exception as e:  # noqa: BLE001
                root = next((r for r in roots if _under(path, r)), None)
                if root and not isinstance(e, EmbedError) and not await netfolder.there(root):
                    connection_lost(root)  # not one long wait and one error for every file
                else:
                    await failed(f.name, e, path)

        if waiting:
            errors.append(f"{len(waiting)} picture{'s' if len(waiting) > 1 else ''} not read: {reader.stop}. They follow with the next run.")
            retry += waiting if reader.again else []
        base = len(files)
        for w in webs:
            if removed(w):
                continue
            opts = (coll.get("web") or {}).get(w) or {}
            crawled_any, whole, trouble, st = False, False, {}, {}
            try:
                async for url, title, text in crawl(w, int(opts.get("depth", -1)), int(opts.get("max", WEB_MAX)),
                                                    should_stop=lambda: task.cancelled or removed(w), stats=st, trouble=trouble, indexed=[p for p in known if _in_scope(p, _scope(w))],
                                                    on_progress=lambda n, tot, u: task.progress(base + n, base + tot, detail=u)):
                    task.check()
                    crawled_any = True
                    seen.add(url)
                    stats["pages"] += 1
                    h = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()
                    if not full and url in known and known[url].get("hash") == h:
                        stats["unchanged"] += 1
                        continue
                    try:
                        await store(url, title, text, time.time(), len(text), h)
                    except (asyncio.CancelledError, Superseded):
                        raise
                    except Exception as e:  # noqa: BLE001
                        await failed(url, e)
                # a site that has no sitemap may answer with an error every time: that matters only when pages are missing
                lost = trouble["sitemaps"] and any(p not in seen and p not in trouble["gone"] and _in_scope(p, _scope(w)) for p in known)
                whole = not (trouble["busy"] or trouble["refused"] or lost or trouble.get("endless"))
                seen.update(trouble["damaged"])  # what was read from it before stays
            except (asyncio.CancelledError, Superseded):
                raise
            except Exception as e:  # noqa: BLE001
                await failed(w, e)
            if removed(w):  # its pages are gone already; what another website has too stays
                seen.update(p for p in known if _in_scope(p, _scope(w)))
                continue
            if trouble.get("moved") and not crawled_any:
                errors.append(f"{w}: leads to {trouble['moved']} now, which is outside this address. Add that address instead.")
            if not crawled_any or not whole:
                # not everything could be read this time: only what the site says is gone is taken out, the rest stays
                scope = _scope(w)
                seen.update(p for p in known if (p == w or _in_scope(p, scope)) and p not in trouble.get("gone", ()))
                if n := trouble.get("endless"):
                    errors.append(f"{w}: the crawl ended after {n:,} addresses, most without a text of their own, such as an empty calendar; what was indexed before stays")
                elif not errors or not errors[-1].startswith(w):
                    if trouble.get("sitemaps") and not trouble.get("busy") and not trouble.get("refused"):
                        st = {"sitemap that did not answer": len(trouble["sitemaps"])}
                    why = ", ".join(f"{n} × {k}" for k, n in st.items() if n > 0 and k not in ("robots.txt", "HTTP 404", "HTTP 410", "unreadable document"))
                    errors.append(f"{w}: " + ("could not read a single page" if not crawled_any else "some pages could not be read")
                                  + (f" ({why})" if why else "") + "; what was indexed before stays")
            if bad := sorted(trouble.get("damaged") or ()):
                errors.append(f"{w}: {len(bad)} document{'s' if len(bad) > 1 else ''} could not be read (damaged, or protected with a password): "
                              + ", ".join(bad[:5]) + (" …" if len(bad) > 5 else ""))
        if paths is not None:
            gone_all = gone_paths & set(known)
        else:
            gone_all = {p for p in set(known) - seen if not any(_under(p, k) for k in keep)
                        and (p in really_gone or not any(_under(p, str(Path(s).expanduser())) for s, _ in here))}
        with _write():
            if _state(cid) != state:
                raise Superseded
            out = taken_out()
            for gone in gone_all | {p for p in seen & set(known) if out(p)}:
                # by its path: its number from the beginning of the run may belong to another document by now, also of another knowledge base
                db().execute("DELETE FROM chunks WHERE doc IN (SELECT id FROM docs WHERE coll=? AND path=?)", (cid, gone))
                db().execute("DELETE FROM docs WHERE coll=? AND path=?", (cid, gone))
            _changed(cid)
            db().execute("UPDATE collections SET indexed=? WHERE id=?", (time.time(), cid))
            if full and paths is None and not keep:
                db().execute("UPDATE collections SET format=? WHERE id=?", (FORMAT, cid))
        task.progress(base + stats["pages"], base + stats["pages"], detail="Done")
        return {"files": len(files), "pages": stats["pages"], "unchanged_pages": stats["unchanged"],
                "chunks": stats["chunks"], "removed": len(gone_all), "errors": errors[:20],
                "more_errors": max(0, len(errors) - 20), "retry": retry}

    title = f"Updating: {coll['name']}" if paths is not None else f"Indexing: {coll['name']}"

    async def whole(task: tasks.Task):
        try:
            return await run(task)
        except Superseded:
            if _state(cid) is None:
                return {"files": 0, "pages": 0, "unchanged_pages": 0, "chunks": 0, "removed": 0, "errors": ["The knowledge base was deleted"]}
            _next.setdefault(cid, {"full": full, "paths": None, "local": local})  # the search mode changed: again, with the new one
            return {"files": 0, "pages": 0, "unchanged_pages": 0, "chunks": 0, "removed": 0, "errors": []}

    def after(_):
        _runs.pop(t.id, None)
        w = _next.pop(cid, None)
        if w and t.status != "stopped" and _state(cid) is not None:
            start_index(cid, **w)
    t = tasks.start("index", title, whole, ref=cid)
    _runs[t.id] = plan
    t._task.add_done_callback(after)
    return t


_runs: dict[str, dict] = {}  # task id -> what the run covers
_next: dict[str, dict] = {}  # collection -> the run that has to follow the present one


# ------------------------------------------------------------------ search
STOP = set("""a az egy és vagy de hogy is nem van volt lesz ez az azt ezt mi mit mik ki kik mely melyik milyen mikor hol
hogyan hány mennyi miért kell lehet ha akkor csak meg már még mint vagyok vagy vagyunk nekem neked neki
the a an and or but of to in on at for with is are was be been how what which who when where why do does can
should would will it this that these those my your from by as into about""".split())


CODE = re.compile(r"\b(?=[\w./-]*\d)[^\W_]+(?:[-./][^\W_]+)*\b")  # part numbers, error codes, versions: E12, KX-40, 3.11


def _fts_query(q: str) -> str:
    toks = []
    for t in re.findall(r"\w+", q.lower()):
        if len(t) < 3 or t in STOP:
            continue
        # crude stemming for agglutinative languages: long words match on their first part
        term = f'"{t[:max(5, len(t) - 3)]}"*' if len(t) >= 7 else (f'"{t}"*' if len(t) >= 5 else f'"{t}"')
        if term not in toks:
            toks.append(term)
    return " OR ".join(toks[:16])


def _code_query(q: str) -> str:
    """The identifiers in a question, each as a phrase that has to match exactly."""
    found = (re.sub(r"(?<=\d)-[a-záéíóöőúüű]+$", "", t) for t in CODE.findall(q)[:8])  # "E21-es", "KX-75-höz"
    return " OR ".join(dict.fromkeys(f'"{t}"' for t in found if len(t) > 1))


def _keyword(cids: list[str], fq: str, n: int) -> list[int]:
    if not fq:
        return []
    marks = ",".join("?" * len(cids))
    with _lock:
        rows = db().execute(f"""SELECT c.id FROM chunks_fts f JOIN chunks c ON c.id=f.rowid
            WHERE chunks_fts MATCH ? AND c.coll IN ({marks}) ORDER BY bm25(chunks_fts) LIMIT ?""",
                            (fq, *cids, n)).fetchall()
    return [r["id"] for r in rows]


# Vectors in memory. Up to EXACT bytes a collection is kept as it is and compared exactly. A bigger one is kept as one bit
# per number (1/32 of the size): that finds candidates, which are then compared exactly with their vectors from the disk.
EXACT = 256 * 1024 * 1024
KEEP = 1024 * 1024 * 1024  # all collections together
_vectors: dict[str, dict] = {}
_vlock = threading.Lock()


def _load_vectors(cid: str, dim: int) -> dict:
    """{"ids", "m": the vectors or None, "bits": their signs or None}, read again only when the collection changed."""
    import numpy as np
    with _lock:
        row = db().execute("SELECT rev, created FROM collections WHERE id=?", (cid,)).fetchone()
    rev = tuple(row) if row else None  # created: a deleted one can come back under the same id
    with _vlock:
        have = _vectors.pop(cid, None)
        if not have or (have["rev"], have["dim"]) != (rev, dim):
            have = None
            ids, parts = [], []
            c = sqlite3.connect(DB_PATH)  # its own connection: indexing and other searches go on meanwhile
            try:
                n = c.execute("SELECT COUNT(*) FROM chunks WHERE coll=? AND length(vec)=?", (cid, dim * 4)).fetchone()[0]
                exact = n * dim * 4 <= EXACT
                cur = c.execute("SELECT id, vec FROM chunks WHERE coll=? AND length(vec)=?", (cid, dim * 4))
                while rows := cur.fetchmany(4096):
                    ids += [r[0] for r in rows]
                    m = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float32).reshape(len(rows), dim)
                    parts.append(m if exact else np.packbits(m > 0, axis=1))
            finally:
                c.close()
            data = np.concatenate(parts) if parts else np.zeros((0, dim), np.float32)
            have = {"rev": rev, "dim": dim, "ids": np.asarray(ids, dtype=np.int64), "m": data if exact else None,
                    "bits": None if exact else data, "size": data.nbytes}
        _vectors[cid] = have  # last = used most recently
        while len(_vectors) > 1 and sum(v["size"] for v in _vectors.values()) > KEEP:
            _vectors.pop(next(iter(_vectors)))
    return have


def _vector(cid: str, qv: list[float], n: int) -> list[int]:
    return [i for i, _ in _nearest(cid, qv, n)]


def _nearest(cid: str, qv: list[float], n: int) -> list[tuple[int, float]]:
    """The n passages whose vectors are closest to the question's, with their similarity."""
    import numpy as np
    q = np.asarray(qv, dtype=np.float32)
    q = q / (float(np.linalg.norm(q)) or 1.0)
    v = _load_vectors(cid, len(q))
    ids, m = v["ids"], v["m"]
    if not len(ids):
        return []
    if m is None:
        far = np.bitwise_count(v["bits"] ^ np.packbits(q > 0)).sum(axis=1, dtype=np.int32)
        near = np.argpartition(far, min(n * 20, len(ids)) - 1)[:n * 20]
        marks = ",".join("?" * len(near))
        with _lock:
            rows = db().execute(f"SELECT id, vec FROM chunks WHERE id IN ({marks}) AND length(vec)=?",
                                (*(int(i) for i in ids[near]), len(q) * 4)).fetchall()
        if not rows:
            return []
        ids = np.asarray([r["id"] for r in rows], dtype=np.int64)
        m = np.frombuffer(b"".join(r["vec"] for r in rows), dtype=np.float32).reshape(len(rows), -1)
    near = m @ q
    return [(int(ids[i]), float(near[i])) for i in np.argsort(-near)[:n]]


def _joined(texts: list[str]) -> str:
    """Passages that follow each other as one text: the line that says where they are from once per section, and without
    the end of the one before that the next one repeats."""
    def repeated(before: str, t: str) -> int:
        return next((n for n in range(min(400, len(t)), 7, -1) if before.endswith(t[:n])), 0)
    out, place = texts[0], texts[0].partition("\n")[0]
    for before, t in zip(texts, texts[1:]):
        first, _, rest = t.partition("\n")
        head, body = ("" if first == place else first + "\n"), rest
        n = repeated(before, body)
        if not rest or head and not n:  # a new section, or a text without such lines
            head, body, n = "", t, repeated(before, t)
        out += body[n:] if n and not head else "\n\n" + head + body[n:].lstrip("\n")
        place = first
    return out


def _widen(hits: list[dict], room: int) -> list[dict]:
    """The found passages with the one before and the one after each, best first, as long as all of it fits into `room`
    characters. Small passages are found better; a model needs what stands around them. Passages that touch become one
    excerpt. Rows of a table stand for themselves: their neighbours are other things."""
    spans: list[dict] = []
    used = sum(len(h["text"]) + len(h["title"]) + len(h["path"]) + 40 for h in hits)  # with the line above each (format_hits)
    with _lock:
        for h in hits:
            i, table = h["part"] - 1, h["text"].rstrip().endswith("|")
            for r in db().execute("SELECT ord, text FROM chunks WHERE doc=? AND ord BETWEEN ? AND ?", (h["doc"], i - 1, i + 1)).fetchall():
                own = r["ord"] == i
                if not own and (table or used + len(r["text"]) > room or any(s["doc"] == h["doc"] and r["ord"] in s["texts"] for s in spans)):
                    continue
                h.setdefault("texts", {})[r["ord"]] = r["text"]
                used += 0 if own else len(r["text"])
            texts = h.pop("texts", {i: h["text"]})
            near = next((s for s in spans if s["doc"] == h["doc"] and not table and any(o + d in s["texts"] for o in texts for d in (-1, 0, 1))), None)
            if near:
                near["texts"].update(texts)
            else:
                spans.append({**h, "texts": texts})
    for s in spans:
        order = sorted(s["texts"])
        s.update(text=_joined([s["texts"][o] for o in order]), first=order[0] + 1, last=order[-1] + 1)
        del s["texts"]
    return spans


async def search(query: str, collections: list[str] | None = None, k: int = 5, room: int = 0) -> list[dict]:
    """The k best passages. room: for a model, with what stands around them, up to so many characters in all."""
    colls = [c for c in list_collections() if not collections or c["id"] in collections]
    if not colls or not query.strip():
        return []
    cids = [c["id"] for c in colls]
    ranks: dict[int, float] = {}

    def add(found: list[int], weight: float = 1.0):
        for r, i in enumerate(found):
            ranks[i] = ranks.get(i, 0) + weight / (60 + r)
    add(await asyncio.to_thread(_keyword, cids, _fts_query(query), 40))
    add(await asyncio.to_thread(_keyword, cids, _code_query(query), 10), 2)
    vecs: dict[tuple[str, str], list[float] | None] = {}
    near: dict[tuple[str, str], list[tuple[int, float]]] = {}
    for c in colls:
        if c["embed_model"]:
            key = (c["embed_provider"], c["embed_model"])
            try:
                if key not in vecs:
                    vecs[key] = None
                    vecs[key] = (await embed(*key, [query], "query"))[0]
                if vecs[key]:
                    near.setdefault(key, []).extend(await asyncio.to_thread(_nearest, c["id"], vecs[key], 40))
            except Exception as e:  # noqa: BLE001 — embedding server down: keyword results still work
                log.warning("no search by meaning in %s: %s", c["id"], e)
    for found in near.values():  # one list for all knowledge bases with the same model: the best of each one is not a first place of its own
        add([i for i, _ in sorted(found, key=lambda x: -x[1])[:40]], 1.5)
    best = sorted(ranks.items(), key=lambda x: -x[1])[:max(k, rerank.FIRST)]
    if not best:
        return []
    names = {c["id"]: c["name"] for c in colls}
    with _lock:
        rows = {r["id"]: r for r in db().execute(
            f"""SELECT k.id, k.text, k.ord, k.coll, k.doc, d.path, d.title, d.n_chunks FROM chunks k JOIN docs d ON d.id=k.doc
                WHERE k.id IN ({','.join('?' * len(best))})""", [i for i, _ in best]).fetchall()}
    best = [(i, score) for i, score in best if i in rows]
    n = rerank.first([rows[i]["text"] for i, _ in best])
    if order := await rerank.order(query, [f"{rows[i]['title']}\n{rows[i]['text']}" for i, _ in best[:n]]):
        best = [best[o] for o in order] + best[n:]
    out = []
    for i, score in best[:k]:
        r = rows.get(i)
        if r:
            out.append({"text": r["text"], "doc": r["doc"], "path": r["path"], "title": r["title"], "part": r["ord"] + 1,
                        "parts": r["n_chunks"], "collection": names.get(r["coll"], r["coll"]),
                        "score": round(score * 1000, 2)})
    return await asyncio.to_thread(_widen, out, room) if room else out


def format_hits(hits: list[dict], limit_chars: int = 9000, known: dict[int, str] | None = None) -> str:
    """The excerpts as the model gets them. known: {number: excerpt} it already has for this question; numbering goes on after
    them, and an excerpt found again keeps its number, so that a citation means one excerpt only."""
    out, used = [], 0
    given = {t.split("\n", 1)[0]: n for n, t in (known or {}).items()}
    free = max(known or {0: ""})
    for h in hits:
        first, last = h.get("first", h["part"]), h.get("last", h["part"])
        head = f"{h['title']} ({h['path']}, part {first if first == last else f'{first}-{last}'}/{h['parts']})"
        n = given.get(head) or free + 1
        block = f"[{n}] {head}\n{h['text']}"
        if used + len(block) > limit_chars:
            break
        free = max(free, n)
        out.append(block)
        used += len(block)
    return "\n\n---\n\n".join(out)
