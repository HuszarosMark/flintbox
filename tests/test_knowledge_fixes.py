"""Knowledge bases, crawling and text extraction: regressions."""
# ruff: noqa: F811
import copy
import io
import zipfile
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import httpx
import pytest
from flintbox import config, doctext, rag, ragwatch, tasks
from flintbox.tools import web as webtools
from test_knowledge_integrity import LONG, REAL_CLIENT, _html, _index, _names, _zip, kb, site, web  # noqa: F401


def _text(x):
    return LONG.format(x) * 3


def _stored(cid):
    return "\n".join(r["text"] for r in rag.db().execute("SELECT text FROM chunks WHERE coll=? ORDER BY doc, ord", (cid,)))


def _client(monkeypatch, answer):
    monkeypatch.setattr(rag.httpx, "AsyncClient", lambda **kw: REAL_CLIENT(
        **{k: v for k, v in kw.items() if k != "limits"}, transport=httpx.MockTransport(answer)))


async def _settle(cid):
    """Until no index run of this knowledge base is left."""
    for _ in range(100):
        await asyncio.sleep(0.02)
        if t := tasks.running("index", cid):
            await asyncio.wait({t._task})
        elif cid not in getattr(rag, "_next", {}):
            return


def test_a_source_removed_while_indexing_stays_removed(kb, run, tmp_path):
    """Documents of a source the user removed are not in the knowledge base, also when a run was busy with them."""
    cid, _ = kb
    private = tmp_path / "private"
    private.mkdir()
    for i in range(30):
        (private / f"secret{i:02}.md").write_text(_text(f"secret {i}"), encoding="utf-8")

    async def go():
        rag.set_sources(cid, add=[str(private)])
        t = rag.start_index(cid)
        while t.done < 5:
            await asyncio.sleep(0)
        rag.set_sources(cid, remove=[str(private)])
        await _settle(cid)
    run(go())
    assert not [n for n in _names(cid) if n.startswith("secret")]


def test_a_big_file_in_one_line_does_not_freeze_the_program(kb, run):
    """While a big file is cut into passages, the program goes on answering."""
    cid, src = kb
    (src / "export.json").write_text('{"a":[' + '"abcdefghij",' * 320000 + "1]}")  # 4 MB; up to 30 MB are taken
    gaps = []

    async def beat():
        last = time.perf_counter()
        while True:
            await asyncio.sleep(0.02)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    async def go():
        b = asyncio.create_task(beat())
        t = await _index(cid)
        b.cancel()
        return t
    assert run(go()).status == "done"
    assert max(gaps) < 1, f"nothing else could run for {max(gaps):.1f} s"


def test_a_few_documents_the_model_refuses_do_not_keep_out_the_others(kb, run, monkeypatch):
    """The embedding model works but refuses three documents (too long for it): all the others are indexed."""
    cid, src = kb
    for i in range(3):
        (src / f"a{i}.md").write_text(_text(f"REFUSED {i}"), encoding="utf-8")

    async def embed(_p, _m, texts, kind="doc"):
        if any("REFUSED" in t for t in texts):
            raise getattr(rag, "EmbedError", RuntimeError)("Embedding error (500): input is too large to process")
        return [[1.0, 0.0, 0.0] for _ in texts]
    monkeypatch.setattr(rag, "embed", embed)
    rag.update_collection(cid, embed_provider="x", embed_model="m")
    for _ in range(2):  # also not when the user presses Refresh
        run(_index(cid))
    assert "pumps.md" in _names(cid)


def test_documents_stay_when_a_subfolder_cannot_be_read(kb, run, monkeypatch):
    """A folder that cannot be read at the moment (network share, rights) is not an empty folder."""
    cid, src = kb
    (src / "sub").mkdir()
    (src / "sub" / "valves.md").write_text(_text("valves"), encoding="utf-8")
    run(_index(cid))
    assert _names(cid) == ["pumps.md", "valves.md"]
    real = os.scandir

    def scandir(p="."):
        if str(p) == str(src / "sub"):
            raise OSError(22, "The specified network name is no longer available", str(p))
        return real(p)
    monkeypatch.setattr(os, "scandir", scandir)
    run(_index(cid))
    monkeypatch.undo()
    assert "valves.md" in _names(cid)


def test_an_index_run_without_its_model_connection_fails(kb, run):
    """When the connection of the embedding model was deleted, the run says so once, as a failure."""
    cid, src = kb
    for i in range(3):
        (src / f"a{i}.md").write_text(_text(f"part {i}"), encoding="utf-8")
    old = copy.deepcopy(config.load())
    config.save({**old, "providers": [{"id": "other", "name": "Other", "base_url": "http://127.0.0.1:9/v1", "models": []}]})
    try:
        rag.update_collection(cid, embed_provider="deleted", embed_model="m")
        t = run(_index(cid))
    finally:
        config.save(old)
    assert t.status == "failed", f"{t.status}, the same error {len(t.result['errors'])} times"


def test_pages_that_differ_in_the_query_are_all_indexed(web, run, monkeypatch):
    """A site that names /index.php as the canonical address of every page keeps all of its pages."""
    cid, _ = web

    def answer(req):
        if req.url.path != "/index.php" and str(req.url) != "http://site.test/":
            return httpx.Response(404)
        n = req.url.params.get("id", "0")
        links = "".join(f'<a href="/index.php?id={k}">x</a>' for k in range(1, 6))
        return httpx.Response(200, headers={"content-type": "text/html"}, text='<link rel="canonical" href="http://site.test/index.php">'
                              f"<title>P{n}</title><p>{_text('topic ' + n)}</p>{links}")
    _client(monkeypatch, answer)
    run(_index(cid))
    assert {"P1", "P2", "P3", "P4", "P5"} <= set(_names(cid))


def test_a_broken_canonical_address_does_not_end_the_crawl(web, run):
    """One page with an invalid canonical address costs nothing but, at most, that address."""
    cid, pages = web
    pages["/"] = _html("start", "/a", "/b", "/c")
    pages["/a"], pages["/c"], pages["/d"] = _html("alpha"), _html("gamma", "/d"), _html("delta")
    status, kind, body = _html("beta")
    pages["/b"] = status, kind, body.replace("<title>", '<link rel="canonical" href="http://[site]/b"><title>')
    run(_index(cid))
    assert _names(cid) == ["alpha", "beta", "delta", "gamma", "start"]


def test_a_huge_download_is_not_read_into_memory(run):
    """Of a link to a disk image the crawler reads at most what it would index (30 MB)."""
    sent = [0]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            page = f"<title>Start</title><p>{_text('downloads')}</p><a href='/download?id=5'>image</a>".encode()
            big = self.path.startswith("/download")
            self.send_response(200 if big or self.path == "/" else 404)
            self.send_header("Content-Type", "application/octet-stream" if big else "text/html")
            self.send_header("Content-Length", str(120 << 20 if big else len(page)))
            self.end_headers()
            try:
                if not big:
                    self.wfile.write(page)
                for _ in range(120 if big else 0):
                    self.wfile.write(b"\0" * (1 << 20))
                    sent[0] += 1
            except OSError:
                pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    async def go():
        return [u async for u, _, _ in rag.crawl(f"http://127.0.0.1:{server.server_port}/")]
    try:
        assert len(run(go())) == 1
    finally:
        server.shutdown()
        server.server_close()
    assert sent[0] < 60, f"{sent[0]} MB were downloaded and thrown away"


def test_one_damaged_attachment_does_not_keep_removed_pages(web, run, monkeypatch):
    """A page that is gone from the site (404) and no longer linked leaves the index, whatever else is wrong on the site."""
    monkeypatch.setattr(rag, "WEB_PAUSE", 0.01, raising=False)
    cid, pages = web
    pages["/"] = _html("start", "/a", "/b", "/protected.docx")
    pages["/a"], pages["/b"] = _html("alpha"), _html("beta")
    pages["/protected.docx"] = 200, "application/octet-stream", b"not a zip file"
    run(_index(cid))
    assert _names(cid) == ["alpha", "beta", "start"]
    pages["/"] = _html("start", "/a", "/protected.docx")
    del pages["/b"]
    for _ in range(2):
        run(_index(cid))
    assert _names(cid) == ["alpha", "start"]


def test_a_site_that_moved_is_named(web, run, monkeypatch):
    """When the address leads to another site, the message says so."""
    cid, _ = web

    def answer(req):
        if req.url.host == "site.test" and req.url.path == "/":
            return httpx.Response(301, headers={"location": "http://new-site.test/"})
        if str(req.url) == "http://new-site.test/":
            return httpx.Response(200, headers={"content-type": "text/html"}, text=_html("new")[2])
        return httpx.Response(404)
    _client(monkeypatch, answer)
    t = run(_index(cid))
    assert "new-site.test" in " ".join(t.result["errors"]) or _names(cid) == ["new"], t.result["errors"]


def test_a_one_page_source_does_not_hold_the_pages_of_a_removed_one(web, run):
    """Removing a website takes its pages out, also when another source is the start page alone."""
    cid, pages = web
    rag.set_sources(cid, remove=["http://site.test/"])
    rag.set_sources(cid, add=["http://site.test/"], web={"depth": 0})
    rag.set_sources(cid, add=["http://site.test/docs/"])
    pages["/"], pages["/docs/"], pages["/docs/a"] = _html("start"), _html("docs", "/docs/a"), _html("alpha")
    run(_index(cid))
    assert _names(cid) == ["alpha", "docs", "start"]
    rag.set_sources(cid, remove=["http://site.test/docs/"])
    assert _names(cid) == ["start"]


@pytest.fixture
def watcher(kb, run, monkeypatch):
    """watcher(act, until): the folder watcher at work, with short waits; returns its last state of the knowledge base."""
    for name, value in {"SYNC_EVERY": .3, "DEBOUNCE_MS": 200, "RETRY_AFTER": .3, "_owner": True, "_watchers": {}, "_pending": {},
                        "_drainers": {}}.items():
        monkeypatch.setattr(ragwatch, name, value)
    cid, _ = kb

    def go(act, until, wait=4.0):
        async def main():
            w = asyncio.create_task(ragwatch.run())
            try:
                await asyncio.sleep(1)
                act()
                end = time.time() + wait
                while time.time() < end and not until():
                    await asyncio.sleep(.05)
                return json.loads(rag.WATCH_FILE.read_text(encoding="utf-8"))["collections"][cid]
            finally:
                w.cancel()
                await asyncio.wait({w})
                await _settle(cid)
        rag.update_collection(cid, watch=True)
        return run(main())
    return go


def test_the_catch_up_of_the_watcher_is_tried_again(kb, watcher, monkeypatch):
    """Flintbox starts before the embedding server: what changed meanwhile is indexed when the server answers."""
    cid, _ = kb
    up = []

    async def embed(_p, _m, texts, kind="doc"):
        if not up:
            raise httpx.ConnectError("All connection attempts failed")
        return [[1.0, 0.0, 0.0] for _ in texts]
    monkeypatch.setattr(rag, "embed", embed)
    rag.update_collection(cid, embed_provider="x", embed_model="m")
    watcher(lambda: up.append(1), lambda: _names(cid))
    assert _names(cid) == ["pumps.md"]


def test_a_folder_with_a_dot_in_its_name_is_noticed(kb, watcher, tmp_path):
    """A folder moved into a watched one is indexed, also when it is called 2025.12.01."""
    cid, src = kb
    new = tmp_path / "2025.12.01"
    new.mkdir()
    (new / "valves.md").write_text(_text("valves"), encoding="utf-8")
    watcher(lambda: os.rename(new, src / new.name), lambda: "valves.md" in _names(cid))
    assert "valves.md" in _names(cid)


def test_the_page_says_which_drive_is_missing(kb, watcher, tmp_path):
    """While one of several sources is not there, the watcher's state names it."""
    cid, _ = kb
    rag.set_sources(cid, add=[str(tmp_path / "unplugged")])
    state = watcher(lambda: None, lambda: False, 1)
    assert "unplugged" in state["error"], state


def test_a_single_file_of_another_type_is_watched(kb, watcher, tmp_path):
    """A file the user chose is watched like the folders, whatever its type."""
    cid, _ = kb
    f = tmp_path / "server.conf"
    f.write_text(_text("the old port"), encoding="utf-8")
    rag.set_sources(cid, add=[str(f)])

    def change():
        f.write_text(_text("zebrafish"), encoding="utf-8")
        os.utime(f, (time.time() + 30,) * 2)
    watcher(change, lambda: rag._keyword([cid], "zebrafish", 5), 3)
    assert "server.conf" in _names(cid)
    assert rag._keyword([cid], "zebrafish", 5)


def test_a_row_of_an_html_table_is_one_line(tmp_path):
    """The usual ways to write a table (a line per cell, paragraphs in the cells) give "| a | b |" rows, as for Word."""
    f = tmp_path / "prices.html"
    rows = [("Part", "Price"), ("KX-40", "12500")]
    ways = {"a line per cell": "\n".join("<tr>\n" + "".join(f"  <td>{c}</td>\n" for c in r) + "</tr>" for r in rows),
            "paragraphs": "".join("<tr>" + "".join(f"<td><p>{c}</p></td>" for c in r) + "</tr>" for r in rows)}
    for way, body in ways.items():
        f.write_text(f"<table>{body}</table>", encoding="utf-8")
        lines = [" ".join(x.split()) for x in doctext.extract(f)[0].splitlines()]
        assert "| KX-40 | 12500 |" in lines, (way, lines)


def test_numbers_of_excel_are_as_shown(tmp_path):
    """Excel stores 19.99 as 19.989999999999998: the price in the index is the one the user sees."""
    row = '<row r="{0}"><c r="A{0}" t="inlineStr"><is><t>{1}</t></is></c><c r="B{0}"{3}><v>{2}</v></c></row>'
    f = _zip(tmp_path / "prices.xlsx", {"xl/worksheets/sheet1.xml": '<worksheet xmlns="http://x"><sheetData>' + row.format(1, "KX-39", "18", "")
                                        + row.format(2, "KX-40", "19.989999999999998", "") + "</sheetData></worksheet>"})
    assert "| KX-40 | 19.99 |" in doctext.extract(f)[0].splitlines(), doctext.extract(f)[0]


def test_small_losses_in_word_and_opendocument(tmp_path):
    """Text is there once, deleted text is not, part numbers stay whole, and values stay under their column names."""
    w = lambda b: {"word/document.xml": f'<w:document xmlns:w="http://w" xmlns:mc="http://mc"><w:body>{b}</w:body></w:document>'}
    o = lambda b: {"content.xml": f'<o:doc xmlns:o="http://o" xmlns:t="http://t"><o:body>{b}</o:body></o:doc>'}
    p = lambda x: f"<w:p><w:r><w:t>{x}</w:t></w:r></w:p>"
    cell = lambda x: f"<t:table-cell><t:p>{x}</t:p></t:table-cell>"
    got = {n: doctext.extract(_zip(tmp_path / n, files))[0] for n, files in {
        "hyphen.docx": w("<w:p><w:r><w:t>KX</w:t><w:noBreakHyphen/><w:t>40</w:t></w:r></w:p>"),
        "box.docx": w(f"<w:p><w:r><mc:AlternateContent><mc:Choice>{p('Note')}</mc:Choice><mc:Fallback>{p('Note')}</mc:Fallback>"
                      "</mc:AlternateContent></w:r></w:p>"),
        "deleted.odt": o("<t:tracked-changes><t:changed-region><t:deletion><t:p>old 100</t:p></t:deletion></t:changed-region>"
                         "</t:tracked-changes><t:p>new 200</t:p>"),
        "merged.odt": o(f"<t:table><t:table-row>{cell('Part')}{cell('Size')}{cell('Price')}</t:table-row><t:table-row>"
                        f"<t:table-cell t:number-columns-spanned=\"2\"><t:p>KX</t:p></t:table-cell><t:covered-table-cell/>{cell('300')}"
                        "</t:table-row></t:table>")}.items()}
    assert got == {"hyphen.docx": "KX-40", "box.docx": "Note", "deleted.odt": "new 200",
                   "merged.odt": "| Part | Size | Price |\n| KX |  | 300 |"}


def test_column_names_repeated_on_every_page_are_kept_once():
    """A price list repeats its column names at the top of every page: they are still in the text."""
    pages = [f"Part Description Price\nKX-{i} grinder {i}500" for i in range(1, 7)]
    assert "Part Description Price" in "\n".join(doctext._without_running_lines(pages))


def test_a_database_damaged_inside_is_reported(tmp_path):
    """After the start the user knows that the file is damaged, or the last backup is in use."""
    script = """
import os
from flintbox import rag, datafiles as D
c = rag.create_collection("Keep me")["id"]
with rag._write() as k:
    for i in range(300): k.execute("INSERT INTO chunks(coll,doc,ord,text) VALUES(?,?,?,?)", (c, 1, i, f"passage {i} " * 30))
D.backup("knowledge")
rag._conn.close(); rag._conn = None
raw = bytearray(rag.DB_PATH.read_bytes()); raw[8192:-4096] = os.urandom(len(raw) - 12288); rag.DB_PATH.write_bytes(raw)
D.startup()
try: names = [x["name"] for x in rag.list_collections()]
except Exception as e: names = repr(e)
print("RESULT", bool(D.NOTICES) or names == ["Keep me"], names)
"""
    env = {**os.environ, "FLINTBOX_HOME": str(tmp_path / "home"), "FLINTBOX_APP": "rag", "PYTHONIOENCODING": "utf-8", "CUDA_VISIBLE_DEVICES": ""}
    r = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    result = next((x for x in r.stdout.splitlines() if x.startswith("RESULT")), r.stderr)
    assert result.startswith("RESULT True"), result


def test_a_deleted_knowledge_base_gives_a_message(run):
    """Refresh on a knowledge base that another program deleted: 404 with a text, not "Internal Server Error"."""
    from flintbox import auth
    from flintbox.server import app

    async def go():
        async with REAL_CLIENT(transport=httpx.ASGITransport(app, raise_app_exceptions=False), base_url="http://127.0.0.1",
                               headers=auth.headers()) as c:
            return [(await c.request(m, "/api/rag/collections/gone" + p, json=b)).status_code for m, p, b in (
                ("GET", "", None), ("POST", "/index", {}), ("PATCH", "", {"description": "x"}), ("POST", "/sources", {"add": ["C:/x"]}))]
    assert run(go()) == [404, 404, 404, 404]


def test_a_page_laid_out_with_a_table_is_indexed_completely(kb, run):
    """Every paragraph of a page whose text stands in a table cell can be found."""
    cid, src = kb
    paras = "".join(f"<p>Paragraph about subject{i:02} in one sentence of ordinary length for a page.</p>" for i in range(20))
    (src / "old-site.html").write_text(f"<table><tr><td>Menu</td><td>{paras}</td></tr></table>", encoding="utf-8")
    run(_index(cid))
    text = _stored(cid)
    assert [i for i in range(20) if f"subject{i:02}" not in text] == []


def test_all_column_names_of_a_wide_table_are_kept(tmp_path):
    """Every column name of a CSV or Excel table with 60 columns can be found."""
    f = tmp_path / "wide.csv"
    f.write_text(",".join(f"columnname{i:02}" for i in range(60)) + "\n" +
                 "".join(",".join(str(i * j) for i in range(60)) + "\n" for j in range(9)))
    text = "\n".join(rag.chunk_text(doctext.extract(f)[0]))
    assert [i for i in range(60) if f"columnname{i:02}" not in text] == []


def test_every_passage_of_an_html_table_names_the_columns(tmp_path):
    """A long HTML table is one table, also when the page's source has a line break between its rows."""
    f = tmp_path / "prices.html"
    f.write_text("<table>\n<tr>\n<th>Product</th>\n<th>Weight</th>\n</tr>\n" + "".join(
        f"<tr>\n<td>KX-{i} grinder for the workshop</td>\n<td>{i} kg</td>\n</tr>\n" for i in range(100)) + "</table>")
    chunks = rag.chunk_text(doctext.extract(f)[0], headings=True)
    assert len(chunks) > 3
    assert [c[:60] for c in chunks if "Product | Weight" not in c] == []


def test_a_refresh_of_many_single_files_does_not_freeze_the_program(run, tmp_path):
    """With a thousand files chosen one by one, the program goes on answering during a Refresh."""
    cid = rag.create_collection(f"many {tmp_path.name}")["id"]
    paths = [tmp_path / f"document {i:05}.txt" for i in range(1000)]
    for i, p in enumerate(paths):
        p.write_text(f"Text number {i} about pumps and valves, long enough.")
    rag.set_sources(cid, add=[str(p) for p in paths])
    with rag._write() as c:  # as if they had been indexed before
        c.executemany("INSERT INTO docs(coll,path,title,mtime,size,n_chunks,hash) VALUES(?,?,?,?,?,0,'')",
                      [(cid, str(p), p.name, p.stat().st_mtime, 50) for p in paths])
    gaps = []

    async def go():
        async def beat():
            last = time.perf_counter()
            while True:
                await asyncio.sleep(.01)
                gaps.append(time.perf_counter() - last)
                last = time.perf_counter()
        b = asyncio.create_task(beat())
        t = await _index(cid)
        await asyncio.sleep(.03)
        b.cancel()
        return t
    try:
        assert run(go()).status == "done"
        assert max(gaps) < 2, f"nothing else could run for {max(gaps):.1f} s"
        t = time.perf_counter()
        rag.set_sources(cid, remove=[str(p) for p in paths[::2]])
        assert time.perf_counter() - t < 2 and len(rag.docs(cid)) == 500
    finally:
        rag.delete_collection(cid)


def test_a_document_of_a_website_that_cannot_be_read_is_reported(web, run, monkeypatch):
    """The page says that an attachment (protected with a password, damaged) could not be read."""
    monkeypatch.setattr(rag, "WEB_PAUSE", .01)
    cid, pages = web
    pages["/"] = _html("start", "/prices.docx")
    pages["/prices.docx"] = 200, "application/octet-stream", b"not a zip file"
    t = run(_index(cid))
    assert [e for e in t.result["errors"] if "http://site.test/prices.docx" in e], "nothing tells the user that prices.docx is missing"
    assert _names(cid) == ["start"]


def test_changed_files_are_indexed_when_the_model_was_only_loading(kb, watcher, monkeypatch):
    """The embedding server answers 503 while it loads its model: the watcher tries these files again."""
    cid, src = kb
    calls = []

    async def embed(_p, _m, texts, kind="doc"):
        if any("changed" in t for t in texts):
            calls.append(1)
            if len(calls) <= 3:
                raise rag.EmbedError("Embedding error (503): Loading model")
        return [[1.0, 0.0] for _ in texts]
    monkeypatch.setattr(rag, "embed", embed)
    rag.update_collection(cid, embed_provider="x", embed_model="m")

    def change():
        for i in range(4):
            (src / f"new{i}.md").write_text(_text(f"changed {i}"), encoding="utf-8")
    watcher(change, lambda: len(_names(cid)) == 5, 5)
    assert _names(cid) == ["new0.md", "new1.md", "new2.md", "new3.md", "pumps.md"]


def test_a_site_that_does_not_answer_is_not_asked_for_every_page(web, run, monkeypatch):
    """When the site is down (every request runs into the timeout of 40 s), a Refresh gives up soon."""
    monkeypatch.setattr(rag, "WEB_PAUSE", .01)
    cid, pages = web
    pages["/"] = _html("start", *(f"/p{i}" for i in range(120)))
    pages.update({f"/p{i}": _html(f"page {i}") for i in range(120)})
    run(_index(cid))
    assert len(_names(cid)) == 121
    asked = []

    def dead(req):
        asked.append(str(req.url))
        raise httpx.ConnectTimeout("timed out", request=req)
    _client(monkeypatch, dead)
    run(_index(cid))
    assert len(_names(cid)) == 121
    assert len(asked) < 30, f"{len(asked)} requests, 6 at a time, 40 s each: {len(asked) // 6 * 40 // 60} minutes"


def test_a_site_that_says_too_many_requests_is_left_alone(web, run, monkeypatch):
    """One page was read, then the site limits the requests: the pages from before are kept, and it is not asked for each of them."""
    monkeypatch.setattr(rag, "WEB_PAUSE", .01)
    cid, pages = web
    pages["/"] = _html("start", *(f"/p{i}" for i in range(120)))
    pages.update({f"/p{i}": _html(f"page {i}") for i in range(120)})
    run(_index(cid))
    asked = []

    def limited(req):
        asked.append(str(req.url))
        if req.url.path == "/":
            return httpx.Response(200, headers={"content-type": "text/html"}, text=_html("start", "/p0")[2])
        return httpx.Response(429)
    _client(monkeypatch, limited)
    run(_index(cid))
    assert len(_names(cid)) == 121 and len(asked) < 30, len(asked)


def test_variants_of_one_product_page_are_one_document(web, run, monkeypatch):
    """/product?id=5&color=red that names /product?id=5 as its address is the same page, not one more."""
    cid, _ = web

    def answer(req):
        q = req.url.params
        if req.url.path == "/":
            return httpx.Response(200, headers={"content-type": "text/html"}, text=_html("start", "/product?id=5", "/product?id=6")[2])
        if req.url.path != "/product":
            return httpx.Response(404)
        n = q["id"]
        body = f'<link rel="canonical" href="http://site.test/product?id={n}"><title>Product {n}</title><p>{_text("grinder " + n)}</p>' \
            f'<p>Colour: {q.get("color", "all")}</p>' + "".join(f'<a href="/product?id={n}&color={x}">{x}</a>' for x in ("red", "blue", "green"))
        return httpx.Response(200, headers={"content-type": "text/html"}, text=body)
    _client(monkeypatch, answer)
    run(_index(cid))
    assert _names(cid) == ["Product 5", "Product 6", "start"]


def test_the_pages_of_a_list_stay_when_each_names_the_first_one(web, run, monkeypatch):
    """list?cat=3&page=2 often names list?cat=3 as its address by mistake: what is only on page 2 is not lost."""
    cid, _ = web

    def answer(req):
        if req.url.path != "/list":
            links = _html("start", "/list?cat=3&page=2", "/list?cat=3")[2]
            return httpx.Response(200, headers={"content-type": "text/html"}, text=links) if req.url.path == "/" else httpx.Response(404)
        n = req.url.params.get("page", "1")
        body = f'<link rel="canonical" href="http://site.test/list?cat=3"><title>List {n}</title><p>{" ".join(f"tool{n}{i} costs {i} euros" for i in range(40))}</p>'
        return httpx.Response(200, headers={"content-type": "text/html"}, text=body)
    _client(monkeypatch, answer)
    run(_index(cid))
    assert _names(cid) == ["List 1", "List 2", "start"]


def test_web_fetch_does_not_give_the_bytes_of_a_word_file_to_the_model(run, monkeypatch, tmp_path):
    """A link to a .docx gives its text or says that it is not text, never the raw bytes."""
    raw = b"PK\x03\x04" + bytes(range(256)) * 20

    async def get(url, **kw):
        return httpx.Response(200, headers={"content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
                              content=raw, request=httpx.Request("GET", url))
    monkeypatch.setattr(webtools, "_get", get)
    fn = webtools.web_fetch
    out = run(getattr(fn, "fn", fn)(None, "http://site.test/prices.docx"))
    assert "PK\x03\x04" not in str(out)


def test_web_fetch_reads_a_word_file(run, monkeypatch):
    """The text of a linked .docx reaches the model, like that of a page."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                   "<w:p><w:r><w:t>The pump costs 420 euros.</w:t></w:r></w:p></w:body></w:document>")

    async def get(url, **kw):
        return httpx.Response(200, headers={"content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
                              content=buf.getvalue(), request=httpx.Request("GET", url))
    monkeypatch.setattr(webtools, "_get", get)
    fn = webtools.web_fetch
    assert "The pump costs 420 euros." in str(run(getattr(fn, "fn", fn)(None, "http://site.test/prices.docx")))


def test_a_large_shop_is_read_without_much_memory(web, run, monkeypatch):
    """What is remembered of each page to recognise its variants stays small: a site may have thousands of pages."""
    import tracemalloc
    cid, _ = web
    words = " ".join(f"{{0}}word{i}" for i in range(900))

    def answer(req):
        n = req.url.params.get("id")
        text = "<title>start</title>" + "".join(f'<a href="/p?id={i}">x</a>' for i in range(150)) if n is None else f"<title>P{n}</title><p>{words.format(n)}</p>"
        return httpx.Response(200, headers={"content-type": "text/html"}, text=text)
    _client(monkeypatch, answer)

    async def go():
        n = 0
        async for _ in rag.crawl("http://site.test/"):
            n += 1
        return n
    tracemalloc.start()
    try:
        seen = run(go())
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert seen >= 150 and peak < 9_000_000, (seen, peak)


def test_column_names_with_a_number_sign_are_kept_once():
    """"Item # Description Price" on every page of a price list stays once, like other column names."""
    pages = [f"Item # Description Price\nKX-{n} grinder {n}500" for n in range(11, 18)]
    assert "\n".join(doctext._without_running_lines(pages)).count("Item # Description Price") == 1
    numbered = [f"Text of page {n} about grinders\nRef # 12 - Page {n} of 7" for n in range(1, 8)]
    assert "Page" not in "\n".join(doctext._without_running_lines(numbered))  # the line with the page number still goes


def test_pages_told_apart_by_view_are_all_indexed(web, run, monkeypatch):
    """index.php?view=contact is a page of its own on a site that names index.php as the address of every page."""
    cid, _ = web
    names = ["news", "prices", "contact"]

    def answer(req):
        if req.url.path not in ("/", "/index.php"):
            return httpx.Response(404)
        v = req.url.params.get("view", "home")
        links = "".join(f'<a href="/index.php?view={x}">x</a>' for x in names)
        return httpx.Response(200, headers={"content-type": "text/html"}, text='<link rel="canonical" href="http://site.test/index.php">'
                              f"<title>{v}</title><p>{_text(v)}</p>{links}")
    _client(monkeypatch, answer)
    run(_index(cid))
    assert set(names) <= set(_names(cid))


def test_one_page_reached_from_several_places_stays_one_document(web, run, monkeypatch):
    """/offer?from=mail and /offer?view=print are the page /offer, also when a line of the text differs."""
    cid, _ = web
    ways = ["/offer?from=mail", "/offer", "/offer?view=wide", "/offer?from=mail&print=1"]

    def answer(req):
        if req.url.path == "/":
            return httpx.Response(200, headers={"content-type": "text/html"}, text="<title>start</title>" + "".join(f'<a href="{w}">x</a>' for w in ways))
        if req.url.path != "/offer":
            return httpx.Response(404)
        return httpx.Response(200, headers={"content-type": "text/html"}, text='<link rel="canonical" href="http://site.test/offer">'
                              f"<title>Offer</title><p>{_text('grinder')} {_text('drill')}</p><p>You came by {req.url.query.decode() or 'yourself'}.</p>")
    _client(monkeypatch, answer)
    run(_index(cid))
    assert _names(cid).count("Offer") == 1


def test_pages_the_site_closed_to_robots_are_not_asked_for(web, run, monkeypatch):
    """What robots.txt forbids is never fetched, also not to find out whether a page is gone."""
    monkeypatch.setattr(rag, "WEB_PAUSE", .01)
    cid, pages = web
    pages["/"], pages["/private/a"], pages["/b"] = _html("start", "/private/a", "/b"), _html("alpha"), _html("beta")
    run(_index(cid))
    pages["/robots.txt"] = 200, "text/plain", "User-agent: *\nDisallow: /private/"
    pages["/"] = _html("start", "/b")
    pages["/b"] = 503, "text/html", ""
    pages["_asked"].clear()
    run(_index(cid))
    assert "http://site.test/private/a" not in pages["_asked"]
