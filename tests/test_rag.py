"""rag: text extraction, chunking, keyword search, incremental indexing and source handling.

Keyword search (SQLite FTS5) needs no model, so the whole index/search cycle runs here; semantic search needs an
embedding server and is covered by the fusion code path only.
"""
import asyncio
import json
import re
import zipfile

import pytest

from flintbox import rag

LONG = "This sentence is long enough to make a chunk on its own and talks about {}. "


def _wait(task):
    async def go():
        await asyncio.wait({task._task})
    return go()


async def _index(cid, **kw):
    t = rag.start_index(cid, **kw)
    await asyncio.wait({t._task})
    assert t.status == "done", t.error
    return t.result


# ---------------------------------------------------------------- extraction
def _zip(path, files: dict):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path


def test_extract_docx(tmp_path):
    p = _zip(tmp_path / "a.docx", {"word/document.xml":
             "<w:document xmlns:w='w'><w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p><w:p><w:r><w:t>World</w:t></w:r></w:p>"
             "</w:body></w:document>"})
    text = rag.extract_text(p)
    assert "Hello" in text and "World" in text


def test_extract_pptx_marks_slides_in_order(tmp_path):
    slide = "<p:sld xmlns:p='p' xmlns:a='a'><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:sld>"
    p = _zip(tmp_path / "a.pptx", {"ppt/slides/slide2.xml": slide.format("Second"),
                                   "ppt/slides/slide10.xml": slide.format("Tenth"),
                                   "ppt/slides/slide1.xml": slide.format("First")})
    text = rag.extract_text(p)
    assert text.index("First") < text.index("Second") < text.index("Tenth")
    assert "[slide 1]" in text


def test_extract_xlsx_with_shared_strings(tmp_path):
    p = _zip(tmp_path / "a.xlsx", {
        "xl/sharedStrings.xml": "<sst><si><t>Name</t></si><si><t>Alice</t></si></sst>",
        "xl/worksheets/sheet1.xml": '<worksheet><sheetData><row r="1"><c t="s"><v>0</v></c><c><v>42</v></c></row>'
                                    '<row r="2"><c t="s"><v>1</v></c></row></sheetData></worksheet>'})
    assert rag.extract_text(p).split("\n") == ["| Name | 42 |", "| Alice |  |"]


def test_extract_notebook_and_html(tmp_path):
    nb = tmp_path / "a.ipynb"
    nb.write_text(json.dumps({"cells": [{"source": ["print(1)"]}, {"source": ["# Title"]}]}), encoding="utf-8")
    assert rag.extract_text(nb) == "print(1)\n\n# Title"
    html = tmp_path / "a.html"
    html.write_text("<html><head><script>var x;</script></head><body><h1>Heading</h1><p>Body text</p></body></html>",
                    encoding="utf-8")
    text = rag.extract_text(html)
    assert "Heading" in text and "Body text" in text and "var x" not in text


# ---------------------------------------------------------------- chunking and queries
def test_chunks_respect_the_size_and_overlap():
    text = "Paragraph one is here. " * 200 + "\n\n" + "Second paragraph. " * 10
    chunks = rag.chunk_text(text, 500, 50)
    assert len(chunks) > 5
    assert all(len(c) <= 520 for c in chunks)
    assert rag.chunk_text("") == [] and rag.chunk_text("tiny") == []


def test_a_chunk_starts_at_a_heading_and_says_where_it_is_from():
    text = "[page 3]\n# Travel\n\n## Hotels\n\n" + "Up to 140 euro per night. " * 12 + "\n\n## Car\n\n" + "85 forint per kilometre. " * 12
    a, b = rag.chunk_text(text, 400, 40, headings=True)
    assert a.startswith("[page 3]\n# Travel") and "Hotels" in a and "kilometre" not in a
    assert b.startswith("[page 3] Travel\n## Car") and "euro" not in b
    more = rag.chunk_text("# A\n\n## B\n\n" + "One more sentence here. " * 60, 400, 40, headings=True)
    assert len(more) > 3 and all(c.startswith("A › B\n") for c in more[1:])


def test_hash_signs_are_headings_only_in_documents():
    code = "# set up\n" + "x = 1\n" * 100 + "```\n# comment\n```"
    assert not any("›" in c or c.startswith("set up") for c in rag.chunk_text(code, 200, 0))
    assert not any(c.startswith("comment") for c in rag.chunk_text("```\n# comment\n```\n\n" + "Text. " * 100, 200, 0, headings=True))


def test_a_cut_table_keeps_its_column_names_and_every_row():
    rows = [f"| KX-{n} | {n * 7} |" for n in range(100)]
    chunks = rag.chunk_text("Prices of this year.\n\n| Type | Price |\n|---|---|\n" + "\n".join(rows), 400, 40, headings=True)
    tables = [c for c in chunks if "KX-" in c]
    assert len(tables) > 3 and all("| Type | Price |" in c for c in tables)
    assert [r for c in chunks for r in c.split("\n") if r.startswith("| KX")] == rows


def test_nothing_is_lost_between_chunks():
    words = [f"word{n}" for n in range(900)]
    text = "\n\n".join(("## H%d\n\n" % i if i % 3 == 0 else "") + " ".join(words[i * 30:i * 30 + 30]) for i in range(30))
    for size in (200, 500, 5000):
        assert set(words) <= set(" ".join(rag.chunk_text(text, size, 50, headings=True)).split())


W = "xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'"


def test_word_headings_in_any_language_and_tables(tmp_path):
    cell = lambda t: f"<w:tc><w:p><w:r><w:t>{t}</w:t></w:r></w:p></w:tc>"
    p = _zip(tmp_path / "a.docx", {
        "word/styles.xml": f"<w:styles {W}><w:style w:styleId='Cmsor2'><w:name w:val='heading 2'/></w:style></w:styles>",
        "word/document.xml": f"<w:document {W}><w:body><w:p><w:pPr><w:pStyle w:val='Cmsor2'/></w:pPr><w:r><w:t>Árak</w:t></w:r></w:p>"
        f"<w:tbl><w:tr>{cell('Típus')}{cell('Ár')}</w:tr><w:tr>{cell('A|1')}{cell('5')}</w:tr></w:tbl></w:body></w:document>"})
    assert rag.extract_text(p) == "## Árak\n\n| Típus | Ár |\n| A/1 | 5 |"


def test_excel_dates_empty_cells_and_sheet_names(tmp_path):
    p = _zip(tmp_path / "a.xlsx", {
        "xl/workbook.xml": "<workbook><sheets><sheet name='Orders' sheetId='1'/></sheets></workbook>",
        "xl/styles.xml": "<styleSheet><cellXfs><xf numFmtId='0'/><xf numFmtId='14'/></cellXfs></styleSheet>",
        "xl/worksheets/sheet1.xml": "<worksheet><sheetData><row><c r='A1' t='inlineStr'><is><t>Orders 2026</t></is></c></row>"
        "<row><c r='A2' t='inlineStr'><is><t>Day</t></is></c><c r='B2' t='inlineStr'><is><t>Note</t></is></c><c r='C2' t='inlineStr'><is><t>Pieces</t></is></c></row>"
        "<row><c r='A3' s='1'><v>46023</v></c><c r='C3'><v>7</v></c></row></sheetData></worksheet>"})
    assert rag.extract_text(p) == "[sheet Orders]\n\nOrders 2026\n\n| Day | Note | Pieces |\n| 2026-01-01 |  | 7 |"


def test_a_hostile_office_file_is_refused(tmp_path):
    p = _zip(tmp_path / "a.docx", {"word/document.xml": "<!DOCTYPE x [<!ENTITY a 'aaaa'>]><x>&a;</x>"})
    with pytest.raises(ValueError, match="type definition"):
        rag.extract_text(p)


def test_old_windows_text_and_csv(tmp_path):
    (tmp_path / "a.txt").write_bytes("Árvíztűrő tükörfúrógép".encode("cp1250"))
    assert rag.extract_text(tmp_path / "a.txt") == "Árvíztűrő tükörfúrógép"
    (tmp_path / "a.csv").write_text("name;price\npump;12\nvalve;7\n", encoding="utf-8")
    assert rag.extract_text(tmp_path / "a.csv") == "| name | price |\n| pump | 12 |\n| valve | 7 |"


def test_scanned_pages_are_read_and_running_headers_dropped(tmp_path, monkeypatch):
    import pypdf

    from flintbox import doctext, winocr
    pages = [f"ACME report\nReal text of page number {n} that is long enough\nPage {n} of 5" for n in range(1, 5)] + [""]
    page = lambda t: type("P", (), {"extract_text": lambda self: t})()
    monkeypatch.setattr(pypdf, "PdfReader", lambda p: type("R", (), {"pages": [page(t) for t in pages]})())
    monkeypatch.setattr(winocr, "pdf_pages", lambda p, n, *_: {i: "Recognized words" for i in n})
    text, missing = doctext.extract(tmp_path / "a.pdf")
    assert doctext._without_running_lines([f"Invoice {n}\nx" for n in range(1001, 1007)])[0].startswith("Invoice 1001")
    assert "[page 5]\nRecognized words" in text and text.count("ACME") == 1 and "of 5" not in text and not missing

    def no(p, n, *_):
        raise RuntimeError("no language")
    monkeypatch.setattr(winocr, "pdf_pages", no)
    text, missing = doctext.extract(tmp_path / "a.pdf")
    assert "Real text of page number 2" in text and "1 of 5 pages have no text" in missing


def test_fts_query_drops_stop_words_and_uses_prefixes():
    q = rag._fts_query("How does the cooling system work?")
    # word endings are trimmed so inflected forms match too ("cooling" -> cooli*); stop words are left out
    assert '"cooli"*' in q and '"system"*' in q and '"how"' not in q.lower() and " OR " in q
    assert rag._fts_query("the") == ""


def test_identifiers_are_looked_for_exactly():
    assert rag._code_query("Mit jelent az E12 hiba a KX-40 gépen?") == '"E12" OR "KX-40"'
    assert rag._code_query("Milyen szelep kell a KX-75-höz, ha E21-es a hiba?") == '"KX-75" OR "E21"'
    assert rag._code_query("What does it cost?") == ""


def test_url_helpers():
    assert rag._norm_url("https://www.Example.com/a/?utm_source=x&b=1#frag") == "https://www.example.com/a/?b=1"
    scope = rag._scope("https://www.example.com/docs/intro.html")
    assert scope[:2] == ("example.com", "/docs/")
    assert rag._in_scope("https://example.com/docs/a", scope)
    assert not rag._in_scope("https://example.com/blog/a", scope)


def test_embedding_task_prefixes():
    assert rag._prefix("nomic-embed-text", "query") == "search_query: "
    assert rag._prefix("bge-m3", "query") == ""


def test_a_found_passage_comes_with_what_stands_around_it(tmp_path, run):
    """Search looks for small passages. The model gets the one before and the one after too, without repeated lines."""
    parts = ["\n\n".join(f"Sentence {s}{i} about the {w} of the machine, which is described here in full length for testing." for i in range(6))
             for s, w in (("a", "housing"), ("b", "gearbox"), ("c", "cooling"))]
    text = "# Manual\n\n## Gears\n\n" + "\n\n".join(parts) + "\n\nThe zebra bolt needs 40 Nm.\n\n" + "\n\n".join(parts).replace("Sentence ", "Sentence z")
    rows = "\n".join(f"| P-{i} | part number {i} of the long list | {i * 7} |" for i in range(80))
    (tmp_path / "m.md").write_text(text, encoding="utf-8")
    (tmp_path / "t.md").write_text(f"| Code | Name | Price |\n|---|---|---|\n{rows}\n", encoding="utf-8")
    c = rag.create_collection(f"KB {tmp_path.name}")
    rag.update_collection(c["id"], chunk_chars=rag.CHUNK)
    rag.set_sources(c["id"], add=[str(tmp_path)])
    try:
        run(_index(c["id"]))
        small = run(rag.search("zebra bolt", [c["id"]], k=1))[0]
        wide = run(rag.search("zebra bolt", [c["id"]], k=1, room=9000))[0]
        assert "40 Nm" in small["text"] and "40 Nm" in wide["text"] and len(small["text"]) <= rag.CHUNK + 60
        assert len(wide["text"]) > 2 * len(small["text"]) and (wide["first"], wide["last"]) == (small["part"] - 1, small["part"] + 1)
        assert wide["text"].count("Manual › Gears") == 1 and wide["text"].count("zebra") == 1
        lines = [x for x in wide["text"].split("\n") if x.startswith("Sentence")]
        assert len(lines) == len(set(lines)) and all(x in text for x in lines)  # nothing twice, nothing cut in the middle
        assert f"part {wide['first']}-{wide['last']}/" in rag.format_hits([wide])
        assert run(rag.search("zebra bolt", [c["id"]], k=1, room=len(small["text"]) + 300))[0]["text"] == small["text"]  # no room
        row, alone = (run(rag.search("P-41", [c["id"]], k=1, room=r))[0]["text"] for r in (9000, 0))
        assert row == alone and "| Code | Name | Price |" in row  # rows of a table stand for themselves
        many = run(rag.search("housing gearbox cooling machine", [c["id"]], k=8, room=4000))
        assert len(rag.format_hits(many, 4000).split("\n\n---\n\n")) == len(many)  # none of them falls out at the end
        spans = [set(range(h["first"], h["last"] + 1)) for h in many]
        assert sum(map(len, spans)) == len(set().union(*spans))  # no passage is sent twice
    finally:
        rag.delete_collection(c["id"])


def test_format_hits_numbers_sources():
    out = rag.format_hits([{"text": "abc", "path": "p", "title": "T", "part": 1, "parts": 2, "collection": "C",
                            "score": 1}])
    assert out.startswith("[1] T (p, part 1/2)") and "abc" in out


# ---------------------------------------------------------------- index and search
@pytest.fixture
def kb(tmp_path):
    src = tmp_path / "docs"
    (src / "sub").mkdir(parents=True)
    (src / "node_modules").mkdir()
    (src / "pumps.md").write_text(LONG.format("centrifugal pumps") * 3, encoding="utf-8")
    (src / "sub" / "valves.txt").write_text(LONG.format("butterfly valves") * 3, encoding="utf-8")
    (src / "node_modules" / "skip.txt").write_text(LONG.format("ignored dependency") * 3, encoding="utf-8")
    (src / "image.png").write_bytes(b"\x89PNG")
    c = rag.create_collection(f"KB {tmp_path.name}", "test collection")
    rag.update_collection(c["id"], pictures="")  # as in knowledge bases of older versions; test_pictures.py has the others
    rag.set_sources(c["id"], add=[str(src)])
    yield c["id"], src
    rag.delete_collection(c["id"])


def _names(cid):
    return sorted(d["title"] for d in rag.docs(cid))


def test_index_and_keyword_search(kb, run):
    cid, src = kb
    res = run(_index(cid))
    assert res["files"] == 2
    assert _names(cid) == ["pumps.md", "valves.txt"]
    hits = run(rag.search("butterfly valves", [cid]))
    assert hits and hits[0]["title"] == "valves.txt"
    assert run(rag.search("zeppelin", [cid])) == []


def test_reindex_only_processes_changed_files(kb, run):
    cid, src = kb
    run(_index(cid))
    def chunk_ids():
        return {d["title"]: [r[0] for r in rag.db().execute("SELECT id FROM chunks WHERE doc=?", (d["id"],))]
                for d in rag.docs(cid)}
    first = chunk_ids()
    import os
    import time
    p = src / "pumps.md"
    p.write_text(LONG.format("submersible pumps") * 3, encoding="utf-8")
    os.utime(p, (time.time() + 5, time.time() + 5))
    run(_index(cid))
    after = chunk_ids()
    assert after["valves.txt"] == first["valves.txt"], "unchanged file was re-indexed"
    assert after["pumps.md"] != first["pumps.md"]
    assert run(rag.search("submersible", [cid]))[0]["title"] == "pumps.md"


def test_deleted_file_leaves_the_index(kb, run):
    cid, src = kb
    run(_index(cid))
    (src / "pumps.md").unlink()
    res = run(_index(cid))
    assert _names(cid) == ["valves.txt"] and res["removed"] == 1


def test_unavailable_source_keeps_its_documents(kb, run, tmp_path):
    cid, src = kb
    run(_index(cid))
    away = tmp_path / "away"
    src.rename(away)
    try:
        res = run(_index(cid))
        assert _names(cid) == ["pumps.md", "valves.txt"]
        assert "not found" in res["errors"][0]
    finally:
        away.rename(src)


def test_targeted_update_for_the_folder_watcher(kb, run):
    cid, src = kb
    run(_index(cid))
    new = src / "new.md"
    new.write_text(LONG.format("heat exchangers") * 3, encoding="utf-8")
    (src / "sub" / "valves.txt").unlink()
    res = run(_index(cid, paths={str(new), str(src / "sub" / "valves.txt")}))
    assert res["files"] == 1 and res["removed"] == 1
    assert _names(cid) == ["new.md", "pumps.md"]


def test_removing_a_source_drops_its_documents(kb, run):
    cid, src = kb
    run(_index(cid))
    rag.set_sources(cid, remove=[str(src)])
    assert rag.docs(cid) == [] and rag.get_collection(cid)["sources"] == []


def test_collection_settings_and_watch_flag(kb):
    cid, _ = kb
    c = rag.update_collection(cid, description="new", watch=True, bogus="ignored")
    assert c["description"] == "new" and c["watch"] is True and "bogus" not in c
    with pytest.raises(KeyError):
        rag.update_collection("no-such-collection", name="x")


# ---------------------------------------------------------------- vectors and ranking
@pytest.fixture
def vectors(tmp_path):
    """A collection with 600 random vectors; near(i) is a query close to the i-th."""
    import numpy as np
    rng = np.random.default_rng(3)
    m = rng.normal(size=(600, 64))
    c = rag.create_collection(f"Vec {tmp_path.name}")["id"]
    rag._store_doc(c, "a", "a", 0, 0, [f"chunk {i}" for i in range(600)], m.tolist())
    ids = [r["id"] for r in rag.db().execute("SELECT id FROM chunks WHERE coll=? ORDER BY ord", (c,))]
    yield c, ids, lambda i: (m[i] + rng.normal(size=64) * 0.2).tolist()
    rag.delete_collection(c)


@pytest.mark.parametrize("exact", [True, False])
def test_vector_search_in_memory(vectors, monkeypatch, exact):
    c, ids, near = vectors
    if not exact:
        monkeypatch.setattr(rag, "EXACT", 0)
    assert [rag._vector(c, near(i), 5)[0] for i in (0, 299, 599)] == [ids[0], ids[299], ids[599]]
    assert (rag._vectors[c]["m"] is None) is not exact
    assert rag._vector(c, [1.0] * 32, 5) == []  # another embedding model's length


def test_vectors_in_memory_follow_changes(vectors):
    c, ids, near = vectors
    kept = rag._load_vectors(c, 64)
    assert rag._load_vectors(c, 64) is kept
    q = near(7)
    rag._store_doc(c, "b", "b", 0, 0, ["new"], [q])
    new = rag.db().execute("SELECT id FROM chunks WHERE coll=? AND text='new'", (c,)).fetchone()["id"]
    assert rag._vector(c, q, 2) == [new, ids[7]]
    rag.set_sources(c, remove=["b"])
    assert rag._vector(c, q, 1) == [ids[7]]


def test_the_ranking_model_decides_the_order_and_may_fail(kb, run, monkeypatch):
    from flintbox import rerank
    cid, src = kb
    (src / "both.md").write_text(LONG.format("valves and pumps") * 3, encoding="utf-8")
    run(_index(cid))
    before = [h["title"] for h in run(rag.search("pumps valves", [cid], k=3))]
    assert len(before) == 3

    async def reverse(q, passages):
        return list(range(len(passages)))[::-1]
    monkeypatch.setattr(rerank, "order", reverse)
    assert [h["title"] for h in run(rag.search("pumps valves", [cid], k=3))] == before[::-1]
    assert len(run(rag.search("pumps valves", [cid], k=1))) == 1
    monkeypatch.undo()
    monkeypatch.setattr(rerank, "_s", {**rerank._s, "url": "http://127.0.0.1:9", "off_until": 0.0})
    assert [h["title"] for h in run(rag.search("pumps valves", [cid], k=3))] == before
    assert rerank._s["off_until"] > 0


def test_an_older_knowledge_base_asks_for_one_rebuild(kb, run, monkeypatch):
    cid, _ = kb
    run(_index(cid))
    assert not rag.get_collection(cid)["outdated"]
    rag.db().execute("UPDATE collections SET format=1, chunk_chars=1600 WHERE id=?", (cid,))
    assert rag.get_collection(cid)["outdated"]
    run(_index(cid))
    assert rag.get_collection(cid)["outdated"]
    run(_index(cid, full=True))
    c = rag.get_collection(cid)
    assert not c["outdated"] and c["chunk_chars"] == rag.CHUNK_WORDS

    async def vectors(_p, _m, texts, _kind="doc"):
        return [[1.0, 0.0]] * len(texts)
    monkeypatch.setattr(rag, "embed", vectors)
    for before, size, after in ((3, 800, rag.CHUNK), (3, 1200, 1200), (4, 800, 800)):  # a size of the user's own stays
        rag.db().execute("UPDATE collections SET format=?, chunk_chars=?, embed_provider='p', embed_model='m' WHERE id=?", (before, size, cid))
        run(_index(cid, full=True))
        assert rag.get_collection(cid)["chunk_chars"] == after


def test_the_ranking_model_reads_more_short_passages_than_long_ones():
    from flintbox import rerank
    assert rerank.first(["x" * 400] * 60) == rerank.FIRST and rerank.first(["x" * 1600] * 60) == rerank.LEAST
    assert rerank.first(["x" * 400] * 5) == 5 and rerank.first([]) == 0


def test_the_size_of_the_passages_follows_the_kind_of_search(kb):
    cid, _ = kb
    size = lambda: rag.get_collection(cid)["chunk_chars"]
    assert size() == rag.CHUNK_WORDS
    rag.update_collection(cid, embed_provider="e", embed_model="m")
    assert size() == rag.CHUNK
    rag.update_collection(cid, embed_model="other")
    assert size() == rag.CHUNK
    rag.update_collection(cid, embed_model="")
    assert size() == rag.CHUNK_WORDS
    rag.update_collection(cid, chunk_chars=1000)
    rag.update_collection(cid, embed_model="m")
    assert size() == 1000


def test_the_sentences_of_a_long_paragraph_stay_one_paragraph():
    para = " ".join(f"Sentence {i} tells something about the pump." for i in range(40))
    chunks = rag.chunk_text(para, 400, 40)
    assert len(chunks) > 3 and not any("\n" in c for c in chunks)
    assert rag._joined(chunks) == para


@pytest.mark.parametrize("address, ok", [("https://example.com/docs/", True), ("http://localhost:8080", True), ("https://my site.com", False),
                                         ("https://", False), ("http://host:port/", False)])
def test_only_web_addresses_are_accepted_as_websites(address, ok):
    if ok:
        assert rag.check_url(f" {address} ") == address
    else:
        with pytest.raises(ValueError):
            rag.check_url(address)


@pytest.fixture
def by_similarity(monkeypatch):
    """Texts "sim83 ..." whose vectors are that similar to the question (0.83)."""
    import math

    async def embed(_p, _m, texts, kind="doc"):
        sims = [int(g[1]) / 100 if (g := re.search(r"sim(\d+)", t)) else 1.0 for t in texts]
        return [[s, math.sqrt(1 - s * s)] for s in sims]
    monkeypatch.setattr(rag, "embed", embed)
    if rag.db().in_transaction:  # left open by a test that wrote by hand: vectors are read over another connection
        rag.db().commit()
    made = []

    def make(name, sims, model="m"):
        c = rag.create_collection(name, embed_provider="x", embed_model=model)["id"]
        made.append(c)
        for i, s in enumerate(sims):
            text = f"sim{s} lorem ipsum dolor sit amet"
            rag._store_doc(c, f"{name}-{i}", f"{name}-{i}", 1, 1, [text], asyncio.run(embed("", "", [text])))
        return c
    yield make
    for c in made:
        rag.delete_collection(c)


def test_the_best_passages_of_all_knowledge_bases_win(by_similarity, run):
    """The best passage of each knowledge base counted as a first place, however far from the question it was: of eight results
    seven came from knowledge bases about something else."""
    ids = [by_similarity(f"other{j}", range(20, 12, -1)) for j in range(7)] + [by_similarity("right", range(90, 82, -1))]
    hits = [h["title"] for h in run(rag.search("question", ids, k=8))]
    assert hits == [f"right-{i}" for i in range(8)]


def test_one_knowledge_base_is_searched_as_before(by_similarity, run):
    c = by_similarity("one", [50, 90, 70, 60, 80])
    assert [h["title"] for h in run(rag.search("question", [c], k=5))] == ["one-1", "one-4", "one-2", "one-3", "one-0"]


def test_knowledge_bases_with_different_models_keep_lists_of_their_own(by_similarity, run):
    """Similarities of two models cannot be compared."""
    a, b = by_similarity("a", [90, 89, 88]), by_similarity("b", [30, 29, 28], model="other")
    hits = [h["title"] for h in run(rag.search("question", [a, b], k=4))]
    assert set(hits) == {"a-0", "b-0", "a-1", "b-1"}
