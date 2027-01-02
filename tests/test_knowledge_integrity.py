"""Knowledge bases keep what they have and find what is in them: regressions."""
import asyncio
import json
import os
import sqlite3
import time
import zipfile
import httpx
import pytest
from flintbox import doctext, graph, rag, ragwatch, rerank, tasks, winocr
LONG = "This sentence is long enough to make a chunk on its own and talks about {}. "
REAL_CLIENT = httpx.AsyncClient


async def _index(cid, **kw):
    t = rag.start_index(cid, **kw)
    await asyncio.wait({t._task})
    return t


def _names(cid):
    return sorted(d["title"] for d in rag.docs(cid))


def _zip(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path


@pytest.fixture
def kb(tmp_path):
    src = tmp_path / "docs"
    src.mkdir()
    (src / "pumps.md").write_text(LONG.format("centrifugal pumps") * 3, encoding="utf-8")
    c = rag.create_collection(f"D {tmp_path.name}")
    rag.set_sources(c["id"], add=[str(src)])
    yield c["id"], src
    if rag.db().in_transaction:
        rag.db().rollback()
    rag.delete_collection(c["id"])


@pytest.fixture
def site(monkeypatch):
    """A synthetic website: path -> (status, content type, body). Nothing goes to the network."""
    pages, asked = {}, []

    def answer(req):
        asked.append(str(req.url))
        status, ct, body = pages.get(req.url.path, (404, "text/plain", ""))
        return httpx.Response(status, headers={"content-type": ct}, content=body if isinstance(body, bytes) else body.encode())
    monkeypatch.setattr(rag.httpx, "AsyncClient",
                        lambda **kw: REAL_CLIENT(**{k: v for k, v in kw.items() if k != "limits"}, transport=httpx.MockTransport(answer)))
    pages["_asked"] = asked
    return pages


def _html(text, *links):
    return 200, "text/html; charset=utf-8", f"<html><title>{text}</title><body><p>{LONG.format(text)}</p>" + \
        "".join(f'<a href="{x}">next</a>' for x in links) + "</body></html>"


@pytest.fixture
def web(site, tmp_path):
    c = rag.create_collection(f"W {tmp_path.name}")["id"]
    rag.set_sources(c, add=["http://site.test/"])
    yield c, site
    if rag.db().in_transaction:
        rag.db().rollback()
    rag.delete_collection(c)


def test_a_source_added_while_indexing_is_indexed(kb, run, tmp_path):
    cid, _ = kb
    more = tmp_path / "more"
    more.mkdir()
    (more / "valves.md").write_text(LONG.format("butterfly valves") * 3, encoding="utf-8")

    async def go():
        first = rag.start_index(cid)
        rag.set_sources(cid, add=[str(more)])  # what POST /sources does while the first run is busy
        second = rag.start_index(cid)
        await asyncio.wait({first._task, second._task})
        for _ in range(20):
            await asyncio.sleep(0.05)
            if t := rag.tasks.running("index", cid):
                await asyncio.wait({t._task})
    run(go())
    assert _names(cid) == ["pumps.md", "valves.md"]


def test_vectors_of_the_old_model_do_not_stay_after_a_change_while_indexing(kb, run, monkeypatch):
    cid, src = kb
    for i in range(4):
        (src / f"n{i}.md").write_text(LONG.format(f"subject {i}") * 3, encoding="utf-8")
    rag.update_collection(cid, embed_provider="p", embed_model="old")

    async def embed(provider, model, texts, kind="doc"):
        await asyncio.sleep(0.03)
        return [[1.0, 0.0] if model == "old" else [0.0, 1.0] for _ in texts]
    monkeypatch.setattr(rag, "embed", embed)

    async def go():
        t = rag.start_index(cid)
        await asyncio.sleep(0.05)
        rag.update_collection(cid, embed_model="new")
        t2 = rag.start_index(cid)  # what the page does after the change
        await asyncio.wait({t._task, t2._task})
        while t := rag.tasks.running("index", cid):
            await asyncio.wait({t._task})
        await _index(cid)  # and even one more Refresh
    run(go())
    old = [r for r in rag.db().execute("SELECT vec FROM chunks WHERE coll=?", (cid,)) if r["vec"] == rag._pack([1.0, 0.0])]
    assert not old, f"{len(old)} chunks keep vectors of the old model"


def test_removing_a_folder_keeps_a_folder_with_a_longer_name(kb, run, tmp_path):
    cid, src = kb
    other = tmp_path / "docs-2025"
    other.mkdir()
    (other / "valves.md").write_text(LONG.format("butterfly valves") * 3, encoding="utf-8")
    rag.set_sources(cid, add=[str(other)])
    run(_index(cid))
    rag.set_sources(cid, remove=[str(src)])
    assert _names(cid) == ["valves.md"]


def test_uploads_with_the_same_name_are_both_kept(kb, run):
    cid, _ = kb
    rag.save_upload(cid, "report.txt", (LONG.format("the spring audit") * 2).encode())
    rag.save_upload(cid, "report.txt", (LONG.format("zeppelins in autumn") * 2).encode())
    run(_index(cid))
    assert run(rag.search("spring audit", [cid], k=1)), "the first upload was overwritten by the second"


def test_a_binary_file_is_not_indexed_as_text(kb, run):
    cid, _ = kb
    rag.save_upload(cid, "old.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(range(256)) * 40)
    run(_index(cid))
    assert "old.doc" not in _names(cid)


def test_an_embedding_server_that_is_down_fails_the_update(kb, run, monkeypatch):
    """the watcher repeats only failed tasks"""
    cid, src = kb
    rag.update_collection(cid, embed_provider="p", embed_model="m")

    async def embed(*a, **kw):
        raise httpx.ConnectError("All connection attempts failed")
    monkeypatch.setattr(rag, "embed", embed)
    t = run(_index(cid, paths={str(src / "pumps.md")}))
    assert t.status == "failed", f"status {t.status}, result {t.result}"


def test_a_document_that_cannot_be_stored_is_tried_again(kb, run):
    cid, src = kb
    nb = src / "note.ipynb"
    nb.write_text(json.dumps({"cells": [{"source": [LONG.format("good text") * 2]}]}), encoding="utf-8")
    run(_index(cid))
    assert run(rag.search("good text", [cid]))
    nb.write_text('{"cells":[{"source":["' + LONG.format("good text") * 2 + ' \\ud83d broken"]}]}', encoding="utf-8")
    os.utime(nb, (time.time() + 5, time.time() + 5))
    run(_index(cid))
    d = next(d for d in rag.docs(cid) if d["title"] == "note.ipynb")
    n = rag.db().execute("SELECT COUNT(*) FROM chunks WHERE doc=?", (d["id"],)).fetchone()[0]
    assert n == d["n_chunks"] > 0, f"the document says {d['n_chunks']} chunks, the index has {n}"


def test_a_busy_database_does_not_break_the_connection_for_good(kb, run):
    cid, _ = kb
    c = rag.db()
    c.execute("PRAGMA busy_timeout=100")
    other = sqlite3.connect(rag.DB_PATH, isolation_level=None)  # another Flintbox program
    try:
        other.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError):
            rag.update_collection(cid, description="first")
        rag.list_collections()  # the page asks every few seconds
        other.execute("UPDATE collections SET description='from the other program' WHERE id=?", (cid,))
        other.execute("COMMIT")
        assert rag.get_collection(cid)["description"] == "from the other program", "stale read"
        rag.update_collection(cid, description="second")
    finally:
        other.close()
        c.rollback()
        c.execute("PRAGMA busy_timeout=15000")


def test_a_deleted_collection_does_not_come_back(run, tmp_path):
    """another program deletes the knowledge base while this one indexes it"""
    c = rag.create_collection(f"Ghost {tmp_path.name}")["id"]
    f = tmp_path / "a.md"
    f.write_text(LONG.format("secret things") * 3, encoding="utf-8")
    rag.set_sources(c, add=[str(f)])

    async def go():
        t = rag.start_index(c)
        rag.db().execute("DELETE FROM collections WHERE id=?", (c,))  # as delete_collection does it in another process
        rag.db().commit()
        await asyncio.wait({t._task})
    run(go())
    try:
        again = rag.create_collection(f"Ghost {tmp_path.name}")
        assert again["n_docs"] == 0, "a new knowledge base starts with the documents of the deleted one"
    finally:
        rag.delete_collection(c)


def test_documents_never_go_to_another_provider(run, monkeypatch):
    sent = []
    cfg = {"active": {"provider": "cloud", "model": "x"}, "providers": [{"id": "cloud", "base_url": "https://cloud.test/v1"}]}
    monkeypatch.setattr(rag, "load", lambda: cfg)

    def answer(req):
        sent.append(str(req.url))
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]})
    monkeypatch.setattr(rag.httpx, "AsyncClient", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(answer)))
    try:
        run(rag.embed("deleted-ollama", "bge-m3", ["confidential text"]))
    except Exception:  # noqa: BLE001 - an error is the right answer
        pass
    assert not sent, f"the text was sent to {sent}"


def test_pages_stay_when_the_site_answers_busy(web, run):
    c, site = web
    site["/"] = _html("start", "/a", "/b")
    site["/a"], site["/b"] = _html("alpha"), _html("beta")
    run(_index(c))
    assert _names(c) == ["alpha", "beta", "start"]
    site["/a"] = site["/b"] = (429, "text/plain", "Too many requests")
    run(_index(c))
    assert _names(c) == ["alpha", "beta", "start"]


def test_one_bad_link_does_not_end_the_crawl(web, run):
    """(address)"""
    c, site = web
    site["/"] = _html("start", "http://site.test:port/x", "/a")
    site["/a"] = _html("alpha")
    run(_index(c))
    assert _names(c) == ["alpha", "start"]


def test_one_damaged_attachment_does_not_end_the_crawl(web, run):
    """(attachment)"""
    c, site = web
    site["/"] = _html("start", "/broken.docx", "/a")
    site["/broken.docx"] = (200, "application/octet-stream", b"not a zip file")
    site["/a"] = _html("alpha")
    run(_index(c))
    assert _names(c) == ["alpha", "start"]


def test_depth_counts_links_not_the_sitemap(site, run):
    site["/"] = _html("start", "/a")
    site["/a"] = _html("alpha", "/deep")
    site["/deep"] = _html("deep")
    site["/sitemap.xml"] = (200, "application/xml", "<urlset><url><loc>http://site.test/deep</loc></url></urlset>")

    async def go():
        return sorted([title async for _, title, _ in rag.crawl("http://site.test/", depth=1)])
    assert run(go()) == ["alpha", "start"]


def test_a_page_says_its_encoding_in_the_html(site, run):
    page = "<html><head><meta charset='iso-8859-2'><title>Szabályzat</title></head><body><p>A gépkocsivezető köteles a tűzoltó " \
           "készüléket évente ellenőriztetni a szervizben.</p></body></html>"
    site["/"] = (200, "text/html", page.encode("iso-8859-2"))

    async def go():
        return [text async for _, _, text in rag.crawl("http://site.test/", depth=0)]
    assert "gépkocsivezető" in run(go())[0]


def test_cells_of_an_html_table_are_not_joined(tmp_path):
    f = tmp_path / "a.html"
    f.write_text("<table><tr><th>Part</th><th>Price</th></tr><tr><td>KX-40</td><td>12500</td></tr></table>", encoding="utf-8")
    assert "KX-4012500" not in rag.extract_text(f)


def test_paragraphs_in_a_table_cell_are_not_joined(tmp_path):
    """(Word)"""
    p = "<w:p><w:r><w:t>{}</w:t></w:r></w:p>"
    f = _zip(tmp_path / "a.docx", {"word/document.xml": "<w:document xmlns:w='w'><w:body><w:tbl><w:tr><w:tc>" + p.format("Budapest") +
                                   p.format("Szeged") + "</w:tc><w:tc>" + p.format("depot") + "</w:tc></w:tr></w:tbl></w:body></w:document>"})
    assert "BudapestSzeged" not in rag.extract_text(f)


def test_tabs_and_line_breaks_of_opendocument_are_spaces(tmp_path):
    """(OpenDocument)"""
    f = _zip(tmp_path / "a.odt", {"content.xml": "<o:body xmlns:o='o' xmlns:t='t'><t:p>Pressure<t:tab/>16 bar<t:line-break/>Weight</t:p></o:body>"})
    assert rag.extract_text(f).split() == ["Pressure", "16", "bar", "Weight"]


def test_speaker_notes_belong_to_their_slide(tmp_path):
    """PowerPoint numbers the notes files on their own"""
    a = "<p:sld xmlns:p='p' xmlns:a='a'><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:sld>"
    rel = "<Relationships><Relationship Id='rId2' Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide' " \
          "Target='../notesSlides/notesSlide1.xml'/></Relationships>"
    f = _zip(tmp_path / "a.pptx", {"ppt/slides/slide1.xml": a.format("First"), "ppt/slides/slide2.xml": a.format("Second"),
                                   "ppt/slides/_rels/slide2.xml.rels": rel, "ppt/notesSlides/notesSlide1.xml": a.format("said here")})
    text = rag.extract_text(f)
    assert text.index("said here") > text.index("[slide 2]")


def test_a_short_sheet_does_not_swallow_the_name_of_the_next():
    text = "[sheet Prices]\n\n| Part | Price |\n| KX-40 | 12500 |\n\n[sheet Discounts]\n\n| Buyer | Percent |\n| Schools | 15 |"
    assert any("[sheet Discounts]" in c for c in rag.chunk_text(text))


def test_a_cover_page_keeps_its_number_and_so_does_the_next():
    c = rag.chunk_text("[page 1]\nThe title of this short report\n\n[page 2]\n" + "A longer text about pumps. " * 10)
    assert len(c) == 1 and c[0].startswith("[page 1]") and "[page 2]\nA longer text" in c[0].replace("\n\n", "\n")


def test_smaller_things_in_tables(tmp_path):
    f = tmp_path / "a.csv"
    f.write_text('Name,Note\nKX,"first line\nsecond line"\nKY,none\n', encoding="utf-8")
    assert "| KX | first line second line |" in rag.extract_text(f)
    rows = [["Report"]] * 12 + [["Part", "Price", "Stock"], ["KX", "1", "2"]]
    assert "| Part | Price | Stock |\n| KX | 1 | 2 |" in doctext.table(rows)
    cell = "<w:tc><w:tcPr><w:gridSpan w:val='{}'/></w:tcPr><w:p><w:r><w:t>{}</w:t></w:r></w:p></w:tc>"
    f = _zip(tmp_path / "b.docx", {"word/document.xml": "<w:document xmlns:w='w'><w:body><w:tbl><w:tr>" + "".join(cell.format(1, x) for x in "ABC") +
                                   "</w:tr><w:tr>" + cell.format(2, "wide") + cell.format(1, "last") + "</w:tr></w:tbl></w:body></w:document>"})
    assert "| wide |  | last |" in rag.extract_text(f)
    assert [doctext._shown(v, "time") for v in ("0.354166666", "1.5", "0.50001157")] == ["8:30", "36:00", "12:00:01"]
    assert doctext._shown("45000", "date") == "2023-03-15"


def test_scanned_pages_that_failed_are_reported(tmp_path, monkeypatch):
    class Page:
        def extract_text(self):
            return ""

    class Reader:
        def __init__(self, _):
            self.pages = [Page()] * 3

    class Done:
        returncode, stderr = 1, b"Exception while rendering"
        stdout = b'{"page":0,"text":"Only the first page was read before the error"}\n'
    import pypdf
    monkeypatch.setattr(pypdf, "PdfReader", Reader)
    monkeypatch.setattr(winocr, "IS_WIN", True)
    monkeypatch.setattr(winocr.subprocess, "run", lambda *a, **kw: Done())
    _, missing = doctext.extract(tmp_path / "scan.pdf")
    assert missing, "two of three pages are missing and nobody is told"


def test_the_graph_follows_a_changed_document(kb, run):
    cid, src = kb
    f = src / "pumps.md"
    text = "The {0} drives the {1}. A {0} needs a {1}. The {1} protects the {0}. "
    f.write_text(text.format("compressor", "gearbox"), encoding="utf-8")
    run(_index(cid))
    assert "compressor" in {n["id"] for n in graph.graph(cid)["nodes"]}
    f.write_text(text.format("telescope", "tripod"), encoding="utf-8")
    os.utime(f, (time.time() + 5, time.time() + 5))
    run(_index(cid))
    assert "telescope" in {n["id"] for n in graph.graph(cid)["nodes"]}


def test_a_folder_below_a_build_folder_is_watched(tmp_path):
    """the indexer takes this folder"""
    from watchfiles import Change
    src = tmp_path / "build" / "docs"
    src.mkdir(parents=True)
    f = src / "a.md"
    f.write_text("x", encoding="utf-8")
    assert list(rag._iter_files(str(src))) == [f]
    assert ragwatch._filter([str(src)])(Change.modified, str(f))


def test_the_catch_up_of_the_watcher_does_not_crawl_websites(web, run, tmp_path, monkeypatch):
    c, site = web
    src = tmp_path / "local"
    src.mkdir()
    rag.set_sources(c, add=[str(src)])
    rag.update_collection(c, watch=True)

    async def go():
        await ragwatch._sync()
        if t := rag.tasks.running("index", c):
            await asyncio.wait({t._task})
        for x in list(ragwatch._watchers):
            ragwatch._stop(x)
        await asyncio.sleep(0.2)
    run(go())
    assert site["_asked"] == []


def test_a_stopped_question_leaves_no_ranking_server_behind(run, monkeypatch):
    started = []

    class P:
        def __init__(self, *a, **kw):
            self.dead = False
            started.append(self)

        def poll(self):
            return 0 if self.dead else None

        def terminate(self):
            self.dead = True
        kill = terminate

        def wait(self, _=None):
            return 0
    from flintbox import engine

    async def loading(_port):
        return len(started) > 1  # the first is still reading its model when the user presses Stop
    monkeypatch.setattr(rerank, "installed", lambda: True)
    monkeypatch.setattr(engine, "find", lambda: {"server": "llama-server", "dir": "."})
    monkeypatch.setattr(engine, "_env_for", lambda *a: {})
    monkeypatch.setattr(engine, "_healthy", loading)
    monkeypatch.setattr(rerank.subprocess, "Popen", P)
    monkeypatch.setattr(rerank, "_s", {"p": None, "url": "", "key": "", "used": 0.0, "off_until": 0.0})

    async def go():
        t = asyncio.create_task(rerank._up())
        await asyncio.sleep(0.3)
        t.cancel()
        await asyncio.wait({t})
        assert await rerank._up()
    run(go())
    rerank.stop()
    assert [p.dead for p in started] in ([True, True], [True]), "the first server is still running and nobody knows it"


def test_removing_a_source_during_a_run_deletes_nothing_new(kb, run, tmp_path):
    """The numbers of removed documents are given to the next new ones, here and in other knowledge bases. The end of the run
    once deleted by those numbers."""
    cid, src = kb
    for i in range(40):
        (src / f"slow{i:02}.md").write_text(LONG.format(f"slow {i}") * 3, encoding="utf-8")
    run(_index(cid))
    for d, f in (("old", "o.md"), ("other", "contract.md")):
        (tmp_path / d).mkdir()
        (tmp_path / d / f).write_text(LONG.format(f) * 3, encoding="utf-8")
    rag.set_sources(cid, add=[str(tmp_path / "old")])
    run(_index(cid))
    before = _names(cid)
    other = rag.create_collection("Contracts")["id"]
    rag.set_sources(other, add=[str(tmp_path / "other")])

    async def go():
        t = rag.start_index(cid, full=True)
        while t.done < 3:
            await asyncio.sleep(0)
        rag.set_sources(cid, remove=[str(tmp_path / "old")])
        await _index(other)
        assert _names(other) == ["contract.md"]
        await asyncio.wait({t._task})
        for _ in range(20):
            await asyncio.sleep(.02)
            if t := tasks.running("index", cid):
                await asyncio.wait({t._task})
    try:
        run(go())
        assert _names(other) == ["contract.md"] and _names(cid) == [n for n in before if n != "o.md"]
    finally:
        rag.delete_collection(other)


@pytest.mark.skipif(os.name != "nt", reason="names that differ in case only are one file on Windows")
@pytest.mark.parametrize("watched", [False, True])
@pytest.mark.parametrize("what", ["file", "folder"])
def test_a_name_changed_in_case_only_is_one_document(kb, run, what, watched):
    """report.md becomes Report.md, or its folder is renamed: the old text was found for ever, also after a rebuild."""
    cid, src = kb
    (src / "sub").mkdir()
    (src / "sub" / "deep.md").write_text(LONG.format("the old price") * 3, encoding="utf-8")
    run(_index(cid))
    before = _names(cid)
    old, new = (src / "sub" / "deep.md", src / "sub" / "Deep.md") if what == "file" else (src / "sub", src / "Sub")
    os.rename(old, new)
    f = new if what == "file" else new / "deep.md"
    f.write_text(LONG.format("the new price") * 3, encoding="utf-8")
    os.utime(f, (time.time() + 5,) * 2)
    for paths in ([{str(old), str(new)}, {str(old)}, {str(new)}] if watched else [None]):
        run(_index(cid, paths=paths))
        paths_now = [d["path"] for d in rag.docs(cid)]
        assert str(f) in paths_now and len(paths_now) == len(before)
    text = " ".join(r["text"] for r in rag.db().execute("SELECT text FROM chunks WHERE coll=?", (cid,)))
    assert "the new price" in text and "the old price" not in text


def _sitemap(n):
    return (200, "application/xml", "<urlset>" + "".join(f"<url><loc>http://site.test/p{i}</loc></url>" for i in range(n)) + "</urlset>")


@pytest.mark.parametrize("answer", [(503, "text/plain", "busy"), (429, "text/plain", "slower")])
def test_pages_stay_when_the_sitemap_does_not_answer(web, run, monkeypatch, answer):
    monkeypatch.setattr(rag, "WEB_PAUSE", 0)
    cid, site = web
    site["/"] = _html("start")
    for i in range(5):
        site[f"/p{i}"] = _html(f"page {i}")
    site["/sitemap.xml"] = _sitemap(5)
    run(_index(cid))
    assert len(_names(cid)) == 6
    site["/sitemap.xml"] = answer
    del site["/p4"]  # this one is really gone
    t = run(_index(cid))
    assert len(_names(cid)) == 5 and "sitemap" in " ".join(t.result["errors"])
    site["/sitemap.xml"] = _sitemap(3)  # and what the site takes out goes
    del site["/p3"]
    t = run(_index(cid))
    assert len(_names(cid)) == 4 and not t.result["errors"]


def test_a_sitemap_that_never_works_is_no_trouble_when_nothing_is_missing(web, run, monkeypatch):
    monkeypatch.setattr(rag, "WEB_PAUSE", 0)
    cid, site = web
    site["/"] = _html("start", "/p0", "/p1")
    site["/p0"], site["/p1"] = _html("page 0"), _html("page 1")
    site["/sitemap_index.xml"] = (500, "text/plain", "error")
    for _ in range(2):
        t = run(_index(cid))
        assert len(_names(cid)) == 3 and not t.result["errors"]
    del site["/p1"]
    site["/"] = _html("start", "/p0")
    run(_index(cid))
    assert len(_names(cid)) == 2


@pytest.mark.parametrize("status", [401, 403])
def test_pages_that_a_site_refuses_for_now_stay(web, run, monkeypatch, status):
    monkeypatch.setattr(rag, "WEB_PAUSE", 0)
    cid, site = web
    site["/"] = _html("start", *[f"/p{i}" for i in range(4)])
    site["/p0"] = _html("page 0", "/deep")
    site["/deep"] = _html("deep")
    for i in range(1, 4):
        site[f"/p{i}"] = _html(f"page {i}")
    run(_index(cid))
    assert len(_names(cid)) == 6
    for u in ("/p0", "/p1", "/p2"):
        site[u] = (status, "text/html", "Access denied")
    del site["/p3"]
    t = run(_index(cid))
    assert len(_names(cid)) == 5 and f"HTTP {status}" in " ".join(t.result["errors"])  # /deep is reached only through a refused page


def test_a_page_that_was_never_readable_is_no_trouble(web, run):
    cid, site = web
    site["/"] = _html("start", "/members", "/p0")
    site["/p0"], site["/members"] = _html("page 0"), (403, "text/html", "Members only")
    for _ in range(2):
        t = run(_index(cid))
        assert len(_names(cid)) == 2 and not t.result["errors"]


def test_a_sitemap_that_hangs_is_asked_once(run):
    asked = []

    def answer(req):
        asked.append(req.url.path)
        raise httpx.ReadTimeout("slow") if "index" in req.url.path else httpx.ConnectError("no")

    async def go():
        async with REAL_CLIENT(transport=httpx.MockTransport(answer)) as c:
            missed = set()
            assert await rag._sitemap_urls(c, "http://site.test/", "", 10, missed) == []
            assert len(missed) == 2
    before, rag.WEB_PAUSE = rag.WEB_PAUSE, 0
    try:
        run(go())
    finally:
        rag.WEB_PAUSE = before
    assert asked == ["/sitemap.xml", "/sitemap.xml", "/sitemap_index.xml"]


def test_a_site_with_endless_empty_pages_comes_to_an_end(run, monkeypatch, tmp_path):
    """An empty calendar links to the next month for ever. Such pages do not count towards the page limit, and the crawl went on until Stop."""
    asked = []

    def answer(req):
        if req.url.path == "/":
            return httpx.Response(200, headers={"content-type": "text/html"}, content=_html("start", "/real", "/cal")[2].encode())
        if req.url.path == "/real":
            return httpx.Response(200, headers={"content-type": "text/html"}, content=_html("a real page")[2].encode())
        if req.url.path != "/cal":
            return httpx.Response(404)
        asked.append(1)
        m = int(req.url.params.get("month", 0))
        return httpx.Response(200, headers={"content-type": "text/html"}, content=f"<title>Calendar</title><p>No events in this month. Please choose another month.</p>"
                                                                                  f"<a href='/cal?month={m + 1}'>next</a>".encode())
    monkeypatch.setattr(rag.httpx, "AsyncClient",
                        lambda **kw: REAL_CLIENT(**{k: v for k, v in kw.items() if k != "limits"}, transport=httpx.MockTransport(answer)))
    c = rag.create_collection(f"E {tmp_path.name}")["id"]
    try:
        rag.set_sources(c, add=["http://site.test/"], web={"max": 10})
        t = run(_index(c))
        assert t.status == "done" and 200 <= len(asked) <= 300 and len(_names(c)) == 3
        assert "empty calendar" in " ".join(t.result["errors"])
    finally:
        rag.delete_collection(c)


def test_a_site_with_many_equal_pages_is_read_to_its_end(web, run):
    """The limit is far above what a site with some hundred copies needs."""
    cid, site = web
    rag.set_sources(cid, remove=["http://site.test/"])
    rag.set_sources(cid, add=["http://site.test/"], web={"max": 20})
    site["/"] = _html("start", *[f"/copy{i}" for i in range(250)], "/last")
    for i in range(250):
        site[f"/copy{i}"] = _html("the same")
    site["/last"] = _html("last")
    t = run(_index(cid))
    assert "last" in _names(cid) and not t.result["errors"]


def test_a_sitemap_is_read_with_a_limit(monkeypatch):
    """300 kB of a packed sitemap became 300 MB, and one full of beginnings without an end kept the program busy for seconds."""
    import gzip
    t = time.perf_counter()
    assert rag._read_sitemap(gzip.compress(b"<loc>http://a.test/x</loc>" + b" " * 100_000_000)) == (False, ["http://a.test/x"])
    assert time.perf_counter() - t < 5
    t = time.perf_counter()
    rag._read_sitemap(b"<loc>" * 400_000)
    rag._read_sitemap(b"<loc><![CDATA[" * 100_000)
    assert time.perf_counter() - t < 5


@pytest.mark.parametrize("xml, want", [
    ("<urlset><url><loc>http://a.test/1</loc></url><url><LOC> http://a.test/2 \n</LOC></url></urlset>", (False, ["http://a.test/1", "http://a.test/2"])),
    ("<urlset><url><loc><![CDATA[http://a.test/1?a=1&b=[2]]]></loc></url><url><loc>\n<![CDATA[ http://a.test/2 ]]>\n</loc></url></urlset>", (False, ["http://a.test/1?a=1&b=[2]", "http://a.test/2"])),
    ("<SitemapIndex><sitemap><loc>http://a.test/s.xml</loc></sitemap></SitemapIndex>", (True, ["http://a.test/s.xml"])),
    ("<html>no sitemap</html>", (False, []))])
def test_the_addresses_of_a_sitemap(xml, want):
    import gzip
    assert rag._read_sitemap(xml.encode()) == want and rag._read_sitemap(gzip.compress(xml.encode())) == want


def test_another_version_with_the_same_time_is_read(kb, run):
    """Archives, builds and programs that restore the time put a changed file there with its old date."""
    cid, src = kb
    run(_index(cid))
    f = src / "pumps.md"
    st = os.stat(f)
    f.write_text(LONG.format("butterfly valves") * 2, encoding="utf-8")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    run(_index(cid))
    texts = lambda: " ".join(r["text"] for r in rag.db().execute("SELECT text FROM chunks WHERE coll=?", (cid,)))  # noqa: E731
    assert "butterfly" in texts() and "centrifugal" not in texts()
    seen = []
    real = rag._store_doc
    try:
        rag._store_doc = lambda *a, **k: seen.append(a[1]) or real(*a, **k)
        run(_index(cid))
    finally:
        rag._store_doc = real
    assert not seen  # unchanged now, so nothing is read again
