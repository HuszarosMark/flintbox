"""Knowledge bases (RAG): index files, folders and URLs into SQLite; hybrid BM25 (FTS5) + embedding search.

Keyword search works with zero setup. If a collection has an embedding model (any OpenAI-compatible /embeddings
endpoint, e.g. Ollama `nomic-embed-text`), vector similarity is fused with BM25 via reciprocal-rank fusion.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import sqlite3
import threading
import time
import zipfile
from array import array
from pathlib import Path

import httpx

from . import tasks
from .config import DATA_DIR, get_provider, load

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

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def db() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            RAG_DIR.mkdir(parents=True, exist_ok=True)
            c = sqlite3.connect(DB_PATH, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS collections(id TEXT PRIMARY KEY, name TEXT, description TEXT,
              embed_provider TEXT DEFAULT '', embed_model TEXT DEFAULT '', sources TEXT DEFAULT '[]',
              chunk_chars INTEGER DEFAULT 1600, created REAL, indexed REAL);
            CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, coll TEXT, path TEXT, title TEXT, mtime REAL,
              size INTEGER, n_chunks INTEGER, UNIQUE(coll, path));
            CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, coll TEXT, doc INTEGER, ord INTEGER, text TEXT,
              vec BLOB);
            CREATE INDEX IF NOT EXISTS chunks_coll ON chunks(coll);
            CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc);
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id',
              tokenize='unicode61 remove_diacritics 2');
            CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
              INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text); END;
            CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
              INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES('delete', old.id, old.text); END;
            """)
            _conn = c
        return _conn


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
        t = tasks.running("index", d["id"])
        d["task"] = t.info() if t else None
        out.append(d)
    return out


def get_collection(cid: str) -> dict | None:
    return next((c for c in list_collections() if c["id"] == cid), None)


def create_collection(name: str, description: str = "", embed_provider: str = "", embed_model: str = "") -> dict:
    cid = _slug(name)
    with _lock:
        db().execute("INSERT INTO collections(id,name,description,embed_provider,embed_model,created) VALUES(?,?,?,?,?,?)",
                     (cid, name.strip() or cid, description, embed_provider, embed_model, time.time()))
        db().commit()
    return get_collection(cid)


def update_collection(cid: str, **kw) -> dict:
    allowed = {"name", "description", "embed_provider", "embed_model", "chunk_chars"}
    old = get_collection(cid)
    if not old:
        raise KeyError(cid)
    sets = {k: v for k, v in kw.items() if k in allowed}
    if sets:
        with _lock:
            db().execute(f"UPDATE collections SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), cid))
            if ("embed_model" in sets and sets["embed_model"] != old["embed_model"]) or \
               ("embed_provider" in sets and sets["embed_provider"] != old["embed_provider"]):
                db().execute("UPDATE chunks SET vec=NULL WHERE coll=?", (cid,))
                db().execute("UPDATE docs SET mtime=0 WHERE coll=?", (cid,))  # force re-embed on next index
            db().commit()
    return get_collection(cid)


def delete_collection(cid: str):
    t = tasks.running("index", cid)
    if t:
        tasks.stop(t.id)
    with _lock:
        db().execute("DELETE FROM chunks WHERE coll=?", (cid,))
        db().execute("DELETE FROM docs WHERE coll=?", (cid,))
        db().execute("DELETE FROM collections WHERE id=?", (cid,))
        db().commit()
    up = RAG_DIR / "files" / cid
    if up.exists():
        import shutil
        shutil.rmtree(up, ignore_errors=True)


def set_sources(cid: str, add: list[str] = (), remove: list[str] = ()) -> dict:
    c = get_collection(cid)
    if not c:
        raise KeyError(cid)
    src = [s for s in c["sources"] if s not in set(remove)]
    for s in add:
        s = s.strip()
        if s and s not in src:
            src.append(s)
    with _lock:
        db().execute("UPDATE collections SET sources=? WHERE id=?", (json.dumps(src, ensure_ascii=False), cid))
        if remove:  # drop docs that came from removed sources
            for r in remove:
                db().execute("DELETE FROM chunks WHERE doc IN (SELECT id FROM docs WHERE coll=? AND (path=? OR path LIKE ?))",
                             (cid, r, r.rstrip("\\/") + "%"))
                db().execute("DELETE FROM docs WHERE coll=? AND (path=? OR path LIKE ?)", (cid, r, r.rstrip("\\/") + "%"))
        db().commit()
    return get_collection(cid)


def save_upload(cid: str, name: str, data: bytes) -> str:
    d = RAG_DIR / "files" / cid
    d.mkdir(parents=True, exist_ok=True)
    p = d / Path(name).name
    p.write_bytes(data)
    set_sources(cid, add=[str(p)])
    return str(p)


def docs(cid: str) -> list[dict]:
    with _lock:
        return [dict(r) for r in db().execute(
            "SELECT id,path,title,size,n_chunks,mtime FROM docs WHERE coll=? ORDER BY path", (cid,)).fetchall()]


# ------------------------------------------------------------------ text extraction
def _xml_text(xml: str, para_tag: str, text_tag: str) -> str:
    xml = re.sub(rf"</{para_tag}>", "\n", xml)
    parts = re.findall(rf"<{text_tag}(?:\s[^>]*)?>([^<]*)</{text_tag}>|(\n)", xml)
    s = "".join(a or b for a, b in parts)
    import html
    return html.unescape(re.sub(r"\n{3,}", "\n\n", s))


def extract_text(p: Path) -> str:
    ext = p.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(str(p))
        return "\n\n".join(f"[oldal {i + 1}]\n" + (pg.extract_text() or "") for i, pg in enumerate(r.pages))
    if ext in (".docx", ".odt"):
        with zipfile.ZipFile(p) as z:
            if ext == ".docx":
                return _xml_text(z.read("word/document.xml").decode("utf-8", "replace"), "w:p", "w:t")
            return _xml_text(z.read("content.xml").decode("utf-8", "replace"), "text:p", "text:span")
    if ext == ".pptx":
        with zipfile.ZipFile(p) as z:
            names = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                           key=lambda n: int(re.findall(r"\d+", n)[-1]))
            return "\n\n".join(f"[dia {i + 1}]\n" + _xml_text(z.read(n).decode("utf-8", "replace"), "a:p", "a:t")
                               for i, n in enumerate(names))
    if ext == ".xlsx":
        with zipfile.ZipFile(p) as z:
            shared = []
            if "xl/sharedStrings.xml" in z.namelist():
                shared = re.findall(r"<t[^>]*>([^<]*)</t>", z.read("xl/sharedStrings.xml").decode("utf-8", "replace"))
            rows = []
            for n in sorted(x for x in z.namelist() if x.startswith("xl/worksheets/sheet")):
                x = z.read(n).decode("utf-8", "replace")
                for row in re.findall(r"<row[^>]*>(.*?)</row>", x, re.S):
                    cells = []
                    for attrs, val in re.findall(r"<c([^>]*)>(?:<f>[^<]*</f>)?<v>([^<]*)</v>", row):
                        cells.append(shared[int(val)] if 't="s"' in attrs and val.isdigit() and int(val) < len(shared) else val)
                    if cells:
                        rows.append("\t".join(cells))
            return "\n".join(rows)
    if ext == ".ipynb":
        nb = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        return "\n\n".join("".join(c.get("source", [])) for c in nb.get("cells", []))
    raw = p.read_bytes()
    txt = raw.decode("utf-8", errors="replace")
    if ext in (".html", ".htm"):
        from .tools.web import _Text
        t = _Text(str(p))
        t.feed(txt)
        return t.text()
    return txt


def chunk_text(text: str, size: int = 1600, overlap: int = 200) -> list[str]:
    text = re.sub(r"\r\n?", "\n", text).strip()
    if not text:
        return []
    paras = re.split(r"\n\s*\n", text)
    pieces: list[str] = []
    for p in paras:  # split oversized paragraphs on lines, then sentences, then hard
        if len(p) <= size:
            pieces.append(p)
            continue
        for line in p.split("\n"):
            if len(line) <= size:
                pieces.append(line)
                continue
            sents = re.split(r"(?<=[.!?])\s+", line)
            for s in sents:
                while len(s) > size:
                    pieces.append(s[:size])
                    s = s[size - overlap:]
                pieces.append(s)
    chunks, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + len(piece) + 2 > size:
            chunks.append(cur.strip())
            tail = cur[-overlap:] if overlap else ""
            cur = (tail[tail.find(" ") + 1:] if " " in tail else tail) + "\n\n" + piece
        else:
            cur = f"{cur}\n\n{piece}" if cur else piece
    if cur.strip():
        chunks.append(cur.strip())
    return [c for c in chunks if len(c) > 20]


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


async def embed(provider_id: str, model: str, texts: list[str], kind: str = "doc") -> list[list[float]]:
    pre = _prefix(model, kind)
    texts = [pre + t for t in texts]
    cfg = load()
    p = get_provider(cfg, provider_id)
    headers = {"Content-Type": "application/json", **(p.get("headers") or {})}
    if p.get("api_key"):
        headers["Authorization"] = f"Bearer {p['api_key']}"
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(p["base_url"].rstrip("/") + "/embeddings", headers=headers,
                         json={"model": model, "input": texts})
        if r.status_code >= 400:
            raise RuntimeError(f"Embedding hiba ({r.status_code}): {r.text[:300]}")
        data = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
        return [d["embedding"] for d in data]


# ------------------------------------------------------------------ indexing
def _iter_files(src: str):
    p = Path(src).expanduser()
    if p.is_file():
        yield p
    elif p.is_dir():
        for f in p.rglob("*"):
            if any(part in SKIP_DIRS for part in f.relative_to(p).parts[:-1]):
                continue
            if f.is_file() and f.suffix.lower() in TEXT_EXT and f.stat().st_size <= MAX_FILE:
                yield f


async def _fetch_url(url: str) -> tuple[str, str]:
    from .tools.web import UA, _Text
    async with httpx.AsyncClient(timeout=40, headers={"User-Agent": UA}, follow_redirects=True) as c:
        r = await c.get(url)
    r.raise_for_status()
    ct = r.headers.get("content-type", "")
    if "pdf" in ct:
        tmp = RAG_DIR / "tmp.pdf"
        tmp.write_bytes(r.content)
        return extract_text(tmp), url
    if "html" in ct:
        t = _Text(url)
        t.feed(r.text)
        return t.text(), (t.title.strip() or url)
    return r.text, url


def _store_doc(cid: str, path: str, title: str, mtime: float, size: int, chunks: list[str],
               vecs: list[list[float]] | None):
    with _lock:
        c = db()
        old = c.execute("SELECT id FROM docs WHERE coll=? AND path=?", (cid, path)).fetchone()
        if old:
            c.execute("DELETE FROM chunks WHERE doc=?", (old["id"],))
            c.execute("UPDATE docs SET title=?, mtime=?, size=?, n_chunks=? WHERE id=?",
                      (title, mtime, size, len(chunks), old["id"]))
            did = old["id"]
        else:
            did = c.execute("INSERT INTO docs(coll,path,title,mtime,size,n_chunks) VALUES(?,?,?,?,?,?)",
                            (cid, path, title, mtime, size, len(chunks))).lastrowid
        c.executemany("INSERT INTO chunks(coll,doc,ord,text,vec) VALUES(?,?,?,?,?)",
                      [(cid, did, i, t, _pack(vecs[i]) if vecs else None) for i, t in enumerate(chunks)])
        c.commit()


def start_index(cid: str, full: bool = False) -> tasks.Task:
    t = tasks.running("index", cid)
    if t:
        return t
    coll = get_collection(cid)
    if not coll:
        raise KeyError(cid)

    async def run(task: tasks.Task):
        task.progress(detail="Fájlok összegyűjtése…")
        files: list[tuple[str, Path | None]] = []
        for s in coll["sources"]:
            if s.startswith(("http://", "https://")):
                files.append((s, None))
            else:
                files += [(str(f), f) for f in await asyncio.to_thread(lambda s=s: list(_iter_files(s)))]
        task.progress(0, len(files))
        known = {d["path"]: d for d in docs(cid)}
        seen, errors, new_chunks = set(), [], 0
        emb = (coll["embed_provider"], coll["embed_model"]) if coll["embed_model"] else None
        size = int(coll.get("chunk_chars") or 1600)
        for i, (path, f) in enumerate(files):
            task.check()
            seen.add(path)
            task.progress(i, detail=Path(path).name if f else path)
            try:
                if f is not None:
                    st = f.stat()
                    if not full and path in known and abs(known[path]["mtime"] - st.st_mtime) < 1:
                        continue
                    text = await asyncio.to_thread(extract_text, f)
                    title, mtime, fsize = f.name, st.st_mtime, st.st_size
                else:
                    text, title = await _fetch_url(path)
                    mtime, fsize = time.time(), len(text)
                chunks = chunk_text(text, size, size // 8)
                vecs = None
                if emb and chunks:
                    vecs = []
                    for b in range(0, len(chunks), 32):
                        task.check()
                        vecs += await embed(emb[0], emb[1], [f"{title}\n{c}" for c in chunks[b:b + 32]])
                await asyncio.to_thread(_store_doc, cid, path, title, mtime, fsize, chunks, vecs)
                new_chunks += len(chunks)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                errors.append(f"{Path(path).name}: {str(e)[:200]}")
                if emb and "Embedding" in str(e) and len(errors) > 2:
                    raise RuntimeError(errors[-1])
        with _lock:
            for gone in set(known) - seen:
                db().execute("DELETE FROM chunks WHERE doc=?", (known[gone]["id"],))
                db().execute("DELETE FROM docs WHERE id=?", (known[gone]["id"],))
            db().execute("UPDATE collections SET indexed=? WHERE id=?", (time.time(), cid))
            db().commit()
        task.progress(len(files), detail="Kész")
        return {"files": len(files), "chunks": new_chunks, "errors": errors[:20]}

    return tasks.start("index", f"Indexelés: {coll['name']}", run, ref=cid)


# ------------------------------------------------------------------ search
STOP = set("""a az egy és vagy de hogy is nem van volt lesz ez az azt ezt mi mit mik ki kik mely melyik milyen mikor hol
hogyan hány mennyi miért kell lehet ha akkor csak meg már még mint vagyok vagy vagyunk nekem neked neki
the a an and or but of to in on at for with is are was be been how what which who when where why do does can
should would will it this that these those my your from by as into about""".split())


def _fts_query(q: str) -> str:
    toks = []
    for t in re.findall(r"\w+", q.lower()):
        if len(t) < 3 or t in STOP or t.isdigit() and len(t) < 2:
            continue
        # crude stemming for agglutinative languages: long words match on their first part
        term = f'"{t[:max(5, len(t) - 3)]}"*' if len(t) >= 7 else (f'"{t}"*' if len(t) >= 5 else f'"{t}"')
        if term not in toks:
            toks.append(term)
    return " OR ".join(toks[:16])


def _keyword(cids: list[str], q: str, n: int) -> list[int]:
    fq = _fts_query(q)
    if not fq:
        return []
    marks = ",".join("?" * len(cids))
    with _lock:
        rows = db().execute(f"""SELECT c.id FROM chunks_fts f JOIN chunks c ON c.id=f.rowid
            WHERE chunks_fts MATCH ? AND c.coll IN ({marks}) ORDER BY bm25(chunks_fts) LIMIT ?""",
                            (fq, *cids, n)).fetchall()
    return [r["id"] for r in rows]


def _vector(cid: str, qv: list[float], n: int) -> list[int]:
    q = array("f", [x for x in qv])
    norm = math.sqrt(sum(x * x for x in q)) or 1.0
    with _lock:
        rows = db().execute("SELECT id, vec FROM chunks WHERE coll=? AND vec IS NOT NULL", (cid,)).fetchall()
    if not rows:
        return []
    try:
        import numpy as np
        m = np.frombuffer(b"".join(r["vec"] for r in rows), dtype=np.float32).reshape(len(rows), -1)
        qa = np.asarray(q, dtype=np.float32) / norm
        if m.shape[1] != qa.shape[0]:
            return []
        sims = m @ qa
        top = np.argsort(-sims)[:n]
        return [rows[i]["id"] for i in top]
    except ImportError:
        qn = [x / norm for x in q]
        scored = []
        for r in rows:
            v = array("f")
            v.frombytes(r["vec"])
            if len(v) == len(qn):
                scored.append((sum(a * b for a, b in zip(v, qn)), r["id"]))
        scored.sort(reverse=True)
        return [i for _, i in scored[:n]]


async def search(query: str, collections: list[str] | None = None, k: int = 5) -> list[dict]:
    colls = [c for c in list_collections() if not collections or c["id"] in collections]
    if not colls or not query.strip():
        return []
    cids = [c["id"] for c in colls]
    ranks: dict[int, float] = {}
    for r, i in enumerate(await asyncio.to_thread(_keyword, cids, query, 40)):
        ranks[i] = ranks.get(i, 0) + 1 / (60 + r)
    for c in colls:
        if c["embed_model"]:
            try:
                qv = (await embed(c["embed_provider"], c["embed_model"], [query], "query"))[0]
                for r, i in enumerate(await asyncio.to_thread(_vector, c["id"], qv, 40)):
                    ranks[i] = ranks.get(i, 0) + 1 / (60 + r)
            except Exception:  # noqa: BLE001 — embedding server down: keyword results still work
                pass
    best = sorted(ranks.items(), key=lambda x: -x[1])[:k]
    if not best:
        return []
    names = {c["id"]: c["name"] for c in colls}
    with _lock:
        rows = {r["id"]: r for r in db().execute(
            f"""SELECT k.id, k.text, k.ord, k.coll, d.path, d.title, d.n_chunks FROM chunks k JOIN docs d ON d.id=k.doc
                WHERE k.id IN ({','.join('?' * len(best))})""", [i for i, _ in best]).fetchall()}
    out = []
    for i, score in best:
        r = rows.get(i)
        if r:
            out.append({"text": r["text"], "path": r["path"], "title": r["title"], "part": r["ord"] + 1,
                        "parts": r["n_chunks"], "collection": names.get(r["coll"], r["coll"]),
                        "score": round(score * 1000, 2)})
    return out


def format_hits(hits: list[dict], limit_chars: int = 9000) -> str:
    out, used = [], 0
    for n, h in enumerate(hits, 1):
        block = f"[{n}] {h['title']} ({h['path']}, rész {h['part']}/{h['parts']})\n{h['text']}"
        if used + len(block) > limit_chars:
            break
        out.append(block)
        used += len(block)
    return "\n\n---\n\n".join(out)
