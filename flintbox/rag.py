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
            for ddl in ("ALTER TABLE collections ADD COLUMN web TEXT DEFAULT '{}'",
                        "ALTER TABLE docs ADD COLUMN hash TEXT DEFAULT ''",
                        "ALTER TABLE collections ADD COLUMN watch INTEGER DEFAULT 0"):
                try:
                    c.execute(ddl)
                except sqlite3.OperationalError:
                    pass  # already there
            c.commit()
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
        d["web"] = json.loads(d.get("web") or "{}")
        d["watch"] = bool(d.get("watch"))
        d["watching"] = watch_state(d["id"]) if d["watch"] else None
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
    allowed = {"name", "description", "embed_provider", "embed_model", "chunk_chars", "watch"}
    old = get_collection(cid)
    if not old:
        raise KeyError(cid)
    sets = {k: v for k, v in kw.items() if k in allowed}
    if "watch" in sets:
        sets["watch"] = 1 if sets["watch"] else 0
    if sets:
        with _lock:
            db().execute(f"UPDATE collections SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), cid))
            if ("embed_model" in sets and sets["embed_model"] != old["embed_model"]) or \
               ("embed_provider" in sets and sets["embed_provider"] != old["embed_provider"]):
                db().execute("UPDATE chunks SET vec=NULL WHERE coll=?", (cid,))
                # force re-embed on next index: files by mtime, web pages by content hash
                db().execute("UPDATE docs SET mtime=0, hash='' WHERE coll=?", (cid,))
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


def set_sources(cid: str, add: list[str] = (), remove: list[str] = (), web: dict | None = None) -> dict:
    """web: crawl options for URL sources added now, {"depth": -1 (unlimited) | 0 (only that page) | n, "max": pages}."""
    c = get_collection(cid)
    if not c:
        raise KeyError(cid)
    src = [s for s in c["sources"] if s not in set(remove)]
    wopts = {k: v for k, v in (c.get("web") or {}).items() if k not in set(remove)}
    for s in add:
        s = s.strip()
        if s and s not in src:
            src.append(s)
        if s.startswith(("http://", "https://")):
            wopts[s] = {"depth": int((web or {}).get("depth", -1)), "max": int((web or {}).get("max", WEB_MAX))}
    with _lock:
        db().execute("UPDATE collections SET sources=?, web=? WHERE id=?",
                     (json.dumps(src, ensure_ascii=False), json.dumps(wopts, ensure_ascii=False), cid))
        if remove:  # drop docs that came from removed sources
            for r in remove:
                pats = [r.rstrip("\\/") + "%"]
                if r.startswith(("http://", "https://")):
                    pats.append(_scope(r)[2] + "%")
                for pat in pats:
                    db().execute("DELETE FROM chunks WHERE doc IN (SELECT id FROM docs WHERE coll=? AND (path=? OR path LIKE ?))",
                                 (cid, r, pat))
                    db().execute("DELETE FROM docs WHERE coll=? AND (path=? OR path LIKE ?)", (cid, r, pat))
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
            "SELECT id,path,title,size,n_chunks,mtime,hash FROM docs WHERE coll=? ORDER BY path", (cid,)).fetchall()]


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
        return "\n\n".join(f"[page {i + 1}]\n" + (pg.extract_text() or "") for i, pg in enumerate(r.pages))
    if ext in (".docx", ".odt"):
        with zipfile.ZipFile(p) as z:
            if ext == ".docx":
                return _xml_text(z.read("word/document.xml").decode("utf-8", "replace"), "w:p", "w:t")
            return _xml_text(z.read("content.xml").decode("utf-8", "replace"), "text:p", "text:span")
    if ext == ".pptx":
        with zipfile.ZipFile(p) as z:
            names = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                           key=lambda n: int(re.findall(r"\d+", n)[-1]))
            return "\n\n".join(f"[slide {i + 1}]\n" + _xml_text(z.read(n).decode("utf-8", "replace"), "a:p", "a:t")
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
    from . import policy
    if not policy.provider_allowed(p["base_url"], bool(p.get("engine"))):
        raise RuntimeError(f"Your organization's policy does not allow the model endpoint {p['base_url']}.")
    headers = {"Content-Type": "application/json", **(p.get("headers") or {})}
    if p.get("api_key"):
        headers["Authorization"] = f"Bearer {p['api_key']}"
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(p["base_url"].rstrip("/") + "/embeddings", headers=headers,
                         json={"model": model, "input": texts})
        if r.status_code >= 400:
            raise RuntimeError(f"Embedding error ({r.status_code}): {r.text[:300]}")
        data = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
        return [d["embedding"] for d in data]


# ------------------------------------------------------------------ indexing
def _wanted(f: Path, root: Path | None = None) -> bool:
    """A file the indexer takes: a known text/document type, not too big, not an Office lock or temp file."""
    if f.name.startswith(("~$", ".~lock")) or f.suffix.lower() not in TEXT_EXT:
        return False
    if root is not None and root != f and any(part in SKIP_DIRS for part in f.relative_to(root).parts[:-1]):
        return False
    try:
        return f.is_file() and f.stat().st_size <= MAX_FILE
    except OSError:
        return False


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


def _iter_files(src: str):
    p = Path(src).expanduser()
    if p.is_file():
        yield p
    elif p.is_dir():
        for f in p.rglob("*"):
            if any(part in SKIP_DIRS for part in f.relative_to(p).parts[:-1]):
                continue
            if _wanted(f, p):
                yield f


# ------------------------------------------------------------------ web: whole-site crawl
WEB_MAX = 3000          # default page cap per URL source
WEB_CONC = 6            # parallel requests per site
SKIP_EXT = re.compile(r"\.(png|jpe?g|gif|webp|avif|svg|ico|bmp|tiff?|mp[34]|m4a|wav|ogg|flac|webm|avi|mov|mkv|wmv|zip|rar|7z|"
                      r"tar|gz|tgz|bz2|xz|exe|msi|dmg|iso|apk|bin|css|js|mjs|map|woff2?|ttf|eot|otf|rss|atom|ics|vcf)$", re.I)
DOC_EXT = {".pdf", ".docx", ".pptx", ".xlsx", ".odt", ".txt", ".md", ".csv"}
_TRACK = re.compile(r"^(utm_\w+|fbclid|gclid|mc_cid|mc_eid|ref|sessionid|phpsessid|sid)$", re.I)


def _norm_url(u: str) -> str:
    from urllib.parse import parse_qsl, urldefrag, urlencode, urlsplit, urlunsplit
    u = urldefrag(u.strip())[0]
    p = urlsplit(u)
    host = (p.hostname or "").lower()
    port = f":{p.port}" if p.port and not ((p.scheme == "http" and p.port == 80) or (p.scheme == "https" and p.port == 443)) else ""
    q = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _TRACK.match(k)])
    return urlunsplit((p.scheme.lower(), host + port, p.path or "/", q, ""))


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
        self.links = [] if meta["nofollow"] else [
            urljoin(meta["base"], h.strip()) for h in out
            if not h.strip().lower().startswith(("javascript:", "mailto:", "tel:", "data:", "#"))]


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


async def _sitemap_urls(c: httpx.AsyncClient, root: str, robots_txt: str, limit: int) -> list[str]:
    import gzip
    todo = [l.split(":", 1)[1].strip() for l in robots_txt.splitlines() if l.lower().startswith("sitemap:")]
    todo += [root + "sitemap.xml", root + "sitemap_index.xml"]
    seen, urls = set(), []
    while todo and len(seen) < 60 and len(urls) < limit * 3:
        sm = todo.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        try:
            r = await c.get(sm)
            if r.status_code != 200:
                continue
            body = r.content
            if sm.endswith(".gz") or body[:2] == b"\x1f\x8b":
                body = gzip.decompress(body)
            xml = body.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            continue
        locs = [re.sub(r"\s+", "", x) for x in re.findall(r"<loc>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</loc>", xml, re.S | re.I)]
        if "<sitemapindex" in xml.lower():
            todo += locs
        else:
            urls += locs
    return urls


async def crawl(start: str, depth: int = -1, max_pages: int = WEB_MAX, should_stop=None, on_progress=None,
                stats: dict | None = None):
    """Breadth-first crawl of every page below `start` (same host, same path prefix), seeded by the site's sitemaps.
    Yields (url, title, text). depth: -1 = unlimited, 0 = only the start page. `stats` counts the pages that could not
    be downloaded, by reason ("HTTP 403", "robots.txt", "error")."""
    st = stats if stats is not None else {}
    from urllib.parse import urlsplit
    from urllib.robotparser import RobotFileParser
    from .tools.web import UA
    start = _norm_url(start)
    scope = _scope(start)
    p = urlsplit(start)
    site = f"{p.scheme}://{p.netloc}/"
    limits = httpx.Limits(max_connections=WEB_CONC)
    async with httpx.AsyncClient(timeout=40, headers={"User-Agent": UA, "Accept-Language": "hu,en;q=0.8"},
                                 follow_redirects=True, limits=limits) as c:
        robots_txt = ""
        try:
            r = await c.get(site + "robots.txt")
            robots_txt = r.text if r.status_code == 200 else ""
        except Exception:  # noqa: BLE001
            pass
        rp = RobotFileParser()
        rp.parse(robots_txt.splitlines())
        allowed = lambda u: rp.can_fetch("*", u)  # noqa: E731
        queue: list[tuple[str, int]] = [(start, 0)]
        seen = {start}
        if depth != 0:
            for u in await _sitemap_urls(c, site, robots_txt, max_pages):
                u = _norm_url(u)
                if u not in seen and _in_scope(u, scope):
                    seen.add(u)
                    queue.append((u, 1))
        sem = asyncio.Semaphore(WEB_CONC)
        done, hashes = 0, set()

        async def fetch(u: str):
            async with sem:
                try:
                    r = await c.get(u)
                except Exception as e:  # noqa: BLE001
                    return u, None, str(e)[:160]
                return u, r, None

        while queue and done < max_pages:
            if should_stop and should_stop():
                return
            batch, queue = queue[:WEB_CONC * 2], queue[WEB_CONC * 2:]
            ok = [(u, d) for u, d in batch if allowed(u)]
            if len(ok) < len(batch):
                st["robots.txt"] = st.get("robots.txt", 0) + len(batch) - len(ok)
            batch = ok
            results = await asyncio.gather(*(fetch(u) for u, _ in batch))
            for (u, d), (_, r, err) in zip(batch, results):
                if done >= max_pages:
                    break
                if err or r is None or r.status_code >= 400:
                    why = "error" if err or r is None else f"HTTP {r.status_code}"
                    st[why] = st.get(why, 0) + 1
                    continue
                final = _norm_url(str(r.url))
                if final != u and (final in seen or not _in_scope(final, scope)):
                    continue  # redirected to a page we already have, or off-site
                seen.add(final)
                ct = r.headers.get("content-type", "").lower()
                ext = Path(urlsplit(final).path).suffix.lower()
                if "html" in ct or "xhtml" in ct:
                    html = r.text
                    lk = _Links(html, final)
                    if depth < 0 or d < depth:
                        for nu in lk.links:
                            nu = _norm_url(nu)
                            if nu not in seen and _in_scope(nu, scope):
                                seen.add(nu)
                                queue.append((nu, d + 1))
                    if lk.meta["noindex"]:
                        continue
                    text, title = _html_text(html, final)
                elif "pdf" in ct or ext in DOC_EXT or ct.startswith("text/"):
                    if len(r.content) > MAX_FILE:
                        continue
                    text = await asyncio.to_thread(_doc_text, r.content, final, ct)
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
                yield final, title, text


async def _fetch_url(url: str) -> tuple[str, str]:
    """One page (kept for callers that need a single URL)."""
    async for _u, title, text in crawl(url, depth=0, max_pages=1):
        return text, title
    raise RuntimeError("The page is not readable")


def _store_doc(cid: str, path: str, title: str, mtime: float, size: int, chunks: list[str],
               vecs: list[list[float]] | None, h: str = ""):
    with _lock:
        c = db()
        old = c.execute("SELECT id FROM docs WHERE coll=? AND path=?", (cid, path)).fetchone()
        if old:
            c.execute("DELETE FROM chunks WHERE doc=?", (old["id"],))
            c.execute("UPDATE docs SET title=?, mtime=?, size=?, n_chunks=?, hash=? WHERE id=?",
                      (title, mtime, size, len(chunks), h, old["id"]))
            did = old["id"]
        else:
            did = c.execute("INSERT INTO docs(coll,path,title,mtime,size,n_chunks,hash) VALUES(?,?,?,?,?,?,?)",
                            (cid, path, title, mtime, size, len(chunks), h)).lastrowid
        c.executemany("INSERT INTO chunks(coll,doc,ord,text,vec) VALUES(?,?,?,?,?)",
                      [(cid, did, i, t, _pack(vecs[i]) if vecs else None) for i, t in enumerate(chunks)])
        c.commit()


def _changed_files(coll: dict, paths: set[str]) -> tuple[list[Path], set[str]]:
    """For a watcher run: the files to (re)index among the changed paths, and the indexed paths that are gone."""
    roots = [s for s in local_sources(coll) if Path(s).exists()]  # a vanished source keeps its index
    files: dict[str, Path] = {}
    gone: set[str] = set()
    known = [d["path"] for d in docs(coll["id"])]
    for p in paths:
        root = next((r for r in roots if _under(p, r)), None)
        if root is None:
            continue
        f = Path(p)
        if f.is_dir():
            files.update((str(x), x) for x in _iter_files(p))
            r = Path(root)
            if r != f and any(part in SKIP_DIRS for part in f.relative_to(r).parts):
                files = {k: v for k, v in files.items() if not _under(k, p)}
        elif _wanted(f, Path(root) if Path(root).is_dir() else None):
            files[str(f)] = f
        if not f.exists():
            gone.update(k for k in known if _under(k, p))
    return list(files.values()), gone


def start_index(cid: str, full: bool = False, paths: set[str] | None = None) -> tasks.Task:
    """Index a collection. paths: only these changed files/folders (the folder watcher); otherwise every source,
    skipping files whose modification time is unchanged."""
    t = tasks.running("index", cid)
    if t:
        return t
    coll = get_collection(cid)
    if not coll:
        raise KeyError(cid)

    async def run(task: tasks.Task):
        import hashlib
        task.progress(detail="Collecting files…")
        files: list[Path] = []
        webs: list[str] = []
        errors: list[str] = []
        keep: list[str] = []  # local sources that are not there now: their documents stay indexed
        gone_paths: set[str] = set()
        if paths is not None:
            files, gone_paths = await asyncio.to_thread(_changed_files, coll, paths)
        else:
            for s in coll["sources"]:
                if s.startswith(("http://", "https://")):
                    webs.append(s)
                elif not Path(s).expanduser().exists():
                    keep.append(s)
                    errors.append(f"{s}: not found (drive or folder not available) – kept its previous index")
                else:
                    files += await asyncio.to_thread(lambda s=s: list(_iter_files(s)))
        known = {d["path"]: d for d in docs(cid)}
        seen: set[str] = set()
        stats = {"chunks": 0, "pages": 0, "unchanged": 0}
        emb = (coll["embed_provider"], coll["embed_model"]) if coll["embed_model"] else None
        size = int(coll.get("chunk_chars") or 1600)

        async def store(path: str, title: str, text: str, mtime: float, fsize: int, h: str = ""):
            chunks = chunk_text(text, size, size // 8)
            vecs = None
            if emb and chunks:
                vecs = []
                for b in range(0, len(chunks), 32):
                    task.check()
                    vecs += await embed(emb[0], emb[1], [f"{title}\n{c}" for c in chunks[b:b + 32]])
            await asyncio.to_thread(_store_doc, cid, path, title, mtime, fsize, chunks, vecs, h)
            stats["chunks"] += len(chunks)

        def failed(name: str, e: Exception):
            errors.append(f"{name}: {str(e)[:200]}")
            if emb and "Embedding" in str(e) and len(errors) > 2:
                raise RuntimeError(errors[-1])

        task.progress(0, len(files))
        for i, f in enumerate(files):
            task.check()
            path = str(f)
            seen.add(path)
            task.progress(i, detail=f.name)
            try:
                st = f.stat()
                if not full and path in known and abs(known[path]["mtime"] - st.st_mtime) < 1:
                    continue
                text = await asyncio.to_thread(extract_text, f)
                await store(path, f.name, text, st.st_mtime, st.st_size)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                failed(f.name, e)

        base = len(files)
        for w in webs:
            opts = (coll.get("web") or {}).get(w) or {}
            crawled_any = False
            try:
                async for url, title, text in crawl(w, int(opts.get("depth", -1)), int(opts.get("max", WEB_MAX)),
                                                    should_stop=lambda: task.cancelled,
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
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:  # noqa: BLE001
                        failed(url, e)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                failed(w, e)
            if not crawled_any:  # site unreachable this time: keep what we had from it instead of deleting it
                pre = _scope(w)[2]
                seen.update(p for p in known if p == w or p.startswith(pre))
                if not errors or not errors[-1].startswith(w):
                    errors.append(f"{w}: could not read a single page")
        if paths is not None:
            gone_all = gone_paths & set(known)
        else:
            gone_all = {p for p in set(known) - seen if not any(_under(p, k) for k in keep)}
        with _lock:
            for gone in gone_all:
                db().execute("DELETE FROM chunks WHERE doc=?", (known[gone]["id"],))
                db().execute("DELETE FROM docs WHERE id=?", (known[gone]["id"],))
            db().execute("UPDATE collections SET indexed=? WHERE id=?", (time.time(), cid))
            db().commit()
        task.progress(base + stats["pages"], base + stats["pages"], detail="Done")
        return {"files": len(files), "pages": stats["pages"], "unchanged_pages": stats["unchanged"],
                "chunks": stats["chunks"], "removed": len(gone_all), "errors": errors[:20]}

    title = f"Updating: {coll['name']}" if paths is not None else f"Indexing: {coll['name']}"
    return tasks.start("index", title, run, ref=cid)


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
        block = f"[{n}] {h['title']} ({h['path']}, part {h['part']}/{h['parts']})\n{h['text']}"
        if used + len(block) > limit_chars:
            break
        out.append(block)
        used += len(block)
    return "\n\n---\n\n".join(out)
