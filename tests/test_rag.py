"""rag: text extraction, chunking, keyword search, incremental indexing and source handling.

Keyword search (SQLite FTS5) needs no model, so the whole index/search cycle runs here; semantic search needs an
embedding server and is covered by the fusion code path only.
"""
import asyncio
import json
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
             "<w:document><w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p><w:p><w:r><w:t>World</w:t></w:r></w:p>"
             "</w:body></w:document>"})
    text = rag.extract_text(p)
    assert "Hello" in text and "World" in text


def test_extract_pptx_marks_slides_in_order(tmp_path):
    slide = "<p:sld><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:sld>"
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
    assert rag.extract_text(p).split("\n") == ["Name\t42", "Alice"]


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


def test_fts_query_drops_stop_words_and_uses_prefixes():
    q = rag._fts_query("How does the cooling system work?")
    # word endings are trimmed so inflected forms match too ("cooling" -> cooli*); stop words are left out
    assert '"cooli"*' in q and '"system"*' in q and '"how"' not in q.lower() and " OR " in q
    assert rag._fts_query("the") == ""


def test_url_helpers():
    assert rag._norm_url("https://www.Example.com/a/?utm_source=x&b=1#frag") == "https://www.example.com/a/?b=1"
    scope = rag._scope("https://www.example.com/docs/intro.html")
    assert scope[:2] == ("example.com", "/docs/")
    assert rag._in_scope("https://example.com/docs/a", scope)
    assert not rag._in_scope("https://example.com/blog/a", scope)


def test_embedding_task_prefixes():
    assert rag._prefix("nomic-embed-text", "query") == "search_query: "
    assert rag._prefix("bge-m3", "query") == ""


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
