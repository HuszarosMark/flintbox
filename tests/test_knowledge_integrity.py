"""Knowledge bases keep what they have and find what is in them: regressions."""
import asyncio
import json
import os
import sqlite3
import time
import httpx
import pytest
from flintbox import rag
LONG = "This sentence is long enough to make a chunk on its own and talks about {}. "
REAL_CLIENT = httpx.AsyncClient


async def _index(cid, **kw):
    t = rag.start_index(cid, **kw)
    await asyncio.wait({t._task})
    return t


def _names(cid):
    return sorted(d["title"] for d in rag.docs(cid))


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


def test_cells_of_an_html_table_are_not_joined(tmp_path):
    f = tmp_path / "a.html"
    f.write_text("<table><tr><th>Part</th><th>Price</th></tr><tr><td>KX-40</td><td>12500</td></tr></table>", encoding="utf-8")
    assert "KX-4012500" not in rag.extract_text(f)
