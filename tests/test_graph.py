"""graph: terms, connections and topics of a knowledge base, and the API the graph page uses."""
import asyncio
import random
import time
from collections import Counter

import pytest

from flintbox import graph, rag

PUMP = "The feed pump needs a new mechanical seal. Mechanical seal wear shows as a leak at the feed pump. Order code KX-40."
HR = "Annual leave is approved by the team lead. Unused annual leave expires, and the team lead sends a reminder."


def _corpus():
    """Two subjects that never share a passage: maintenance in document 1, holidays in document 2."""
    return [(i, 1, PUMP) for i in range(1, 6)] + [(i, 2, HR) for i in range(6, 11)]


# ---------------------------------------------------------------- terms
@pytest.mark.parametrize("form, word", [
    ("kompresszorokhoz", "kompresszor"), ("szabályzatban", "szabályzat"), ("utcát", "utca"), ("géppel", "gép"),
    ("pumps", "pump"), ("szabadságot", "szabadság")])
def test_forms_of_a_word_are_joined(form, word):
    assert graph.stems(Counter([form, word]))[form] == word


def test_only_forms_of_known_words_are_cut():
    assert graph.stems(Counter(["kompresszorokhoz", "glass"])) == {"kompresszorokhoz": "kompresszorokhoz", "glass": "glass"}


def test_phrases_codes_and_plain_words():
    t = graph.terms(_corpus())
    assert t["mechanical seal"]["kind"] == "phrase" and t["mechanical seal"]["label"] == "mechanical seal"
    assert t["KX-40"]["kind"] == "code"
    assert "seal" not in t and "mechanical" not in t  # they do not occur outside the phrase
    assert not {"the", "needs", "new", "for"} & set(t)
    assert set(t["annual leave"]["docs"]) == {2}


def test_names_keep_their_capital_and_the_dictionary_form():
    text = "We asked Siemens about it. The offer of Siemens came today. Later the Siemens service called."
    t = graph.terms([(i, 1, text) for i in range(1, 4)])
    assert t["siemens"]["label"] == "Siemens" and t["siemens"]["kind"] == "name"


def test_markdown_addresses_and_code_are_no_terms():
    text = "See [the valve](docs/secretpath.md) at https://example.com/webpath or write to someone@mailhost.com.\n```\nprintcode()\n```\nvalve"
    t = graph.terms([(1, 1, text), (2, 1, text)])
    assert "valve" in t
    assert not [k for k in t if any(x in k for x in ("secretpath", "webpath", "mailhost", "example"))]


# ---------------------------------------------------------------- connections and topics
def test_subjects_that_never_meet_become_topics_of_their_own():
    g = graph.build(_corpus(), {1: "pump.md", 2: "hr.md"}, 40)
    group = {n["id"]: n["group"] for n in g["nodes"]}
    assert group["mechanical seal"] == group["feed pump"] != group["annual leave"] == group["team lead"]
    assert -1 not in (group["feed pump"], group["annual leave"])
    of = {n["id"]: set(n["docs"]) for n in g["nodes"]}
    assert g["edges"] and all(of[e["a"]] & of[e["b"]] for e in g["edges"])
    assert sum(x["size"] for x in g["groups"]) == sum(n["group"] >= 0 for n in g["nodes"])


def test_an_edge_counts_the_passages_in_common():
    g = graph.build(_corpus(), {}, 40)
    e = next(e for e in g["edges"] if {e["a"], e["b"]} == {"feed pump", "mechanical seal"})
    assert e["passages"] == 5


def test_a_word_is_not_connected_with_its_own_phrase():
    found = {k: {"chunks": Counter({1: 1, 2: 1})} for k in ("pump", "feed pump", "valve")}
    pairs = {(a, b) for a, b, *_ in graph.links(list(found), found, 10)}
    assert pairs == {("feed pump", "valve"), ("pump", "valve")}


def test_the_result_is_always_the_same():
    chunks = _random_chunks(120)
    assert graph.build(chunks, {}, 80) == graph.build(chunks, {}, 80)


def test_topics_without_connections():
    assert graph.topics(["a", "b"], []) == {"a": 0, "b": 1}


def test_colours_are_limited_and_the_rest_is_other():
    chunks, n = [], 0
    for s in range(12):  # twelve separate subjects of four words each
        words = " ".join(f"subject{chr(97 + s)}{x}" for x in ("alpha", "beta", "gamma", "delta"))
        for _ in range(3):
            n += 1
            chunks.append((n, s, words.replace(" ", ", ")))
    g = graph.build(chunks, {}, 140)
    assert len(g["groups"]) == graph.GROUPS
    assert {x["group"] for x in g["nodes"]} == {*range(graph.GROUPS), -1}


def test_nothing_to_show():
    assert graph.build([], {}, 40)["nodes"] == []
    assert graph.build([(1, 1, "Hello there.")], {}, 40)["edges"] == []


def _random_chunks(n, size=110):
    r = random.Random(4)
    words = ["".join(r.choice("bdgklmnprstvz") + r.choice("aeiou") for _ in range(3)) for _ in range(900)]
    out = []
    for i in range(n):
        near = r.randrange(0, 800)
        out.append((i, i // 20, " ".join(r.choice(words[near:near + 60]) + r.choice(["", "", "", ".", ","]) for _ in range(size))))
    return out


def test_a_big_knowledge_base_takes_seconds():
    chunks = _random_chunks(3000)
    t = time.perf_counter()
    assert len(graph.build(chunks, {}, 140)["nodes"]) > 100
    assert time.perf_counter() - t < 30


# ---------------------------------------------------------------- of a knowledge base
@pytest.fixture
def kb(tmp_path, run):
    folder = tmp_path / "docs"
    folder.mkdir()
    for i in range(3):
        (folder / f"pump{i}.md").write_text(f"# Feed pump {i}\n\n{PUMP}\n", encoding="utf-8")
        (folder / f"leave{i}.md").write_text(f"# Annual leave {i}\n\n{HR}\n", encoding="utf-8")
    c = rag.create_collection("Graph test")
    rag.set_sources(c["id"], [str(folder)])
    _index(run, c["id"])
    yield c["id"], folder
    rag.delete_collection(c["id"])


def _index(run, cid):
    async def go():
        t = rag.start_index(cid)
        await asyncio.wait({t._task})
        assert t.status == "done", t.error
    run(go())


def test_graph_of_a_knowledge_base_and_its_cache(kb, run):
    cid, folder = kb
    g = graph.graph(cid)
    assert g["limit"] == 40 and g["read"] == g["chunks"] and len(g["docs"]) == 6
    assert {"feed pump", "annual leave"} <= {n["id"] for n in g["nodes"]}
    assert graph.graph(cid) is g
    for i in range(3):
        (folder / f"valve{i}.md").write_text("The safety valve opens at high pressure. Check the safety valve and the high pressure line.", encoding="utf-8")
    _index(run, cid)
    new = graph.graph(cid)
    assert new is not g and "safety valve" in {n["id"] for n in new["nodes"]}


def test_a_large_one_is_sampled(kb, monkeypatch):
    monkeypatch.setattr(graph, "MAX_CHUNKS", 3)
    g = graph.graph(kb[0], 80)
    assert g["read"] <= 3 < g["chunks"] and g["limit"] == 80


def test_passages_of_a_term_and_of_two(kb):
    cid, _ = kb
    one = graph.passages(cid, "feed pump")
    assert one and all("feed pump" in p["text"].lower() and p["title"].startswith("pump") and p["part"] >= 1 for p in one)
    assert graph.passages(cid, "feed pump", "mechanical seal")
    assert graph.passages(cid, "feed pump", "annual leave") == []
    with pytest.raises(KeyError):
        graph.passages(cid, "no such term")


def test_api(kb):
    from fastapi.testclient import TestClient

    from flintbox import auth, server
    cid, _ = kb
    with TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers()) as c:
        g = c.get(f"/api/rag/graph/{cid}").json()
        assert g["nodes"] and not [k for k in g if k.startswith("_")]
        term = next(n["id"] for n in g["nodes"] if n["kind"] == "code")
        assert "KX-40" in c.get(f"/api/rag/graph/{cid}/passages", params={"term": term}).json()[0]["text"]
        assert c.get(f"/api/rag/graph/{cid}/passages", params={"term": "gone"}).status_code == 404
        assert c.get("/api/rag/graph/missing").status_code == 404


# ---------------------------------------------------------------- quality on the search benchmark's documents
def test_topics_follow_the_documents(tmp_path, run):
    """Eleven short company rules, each about one subject: a topic should mostly hold terms of one document. Measured as
    the share of terms (in topics of three or more) whose first document is the topic's most common one. 0.62 when
    written; below 0.6 the graph got worse."""
    from collections import Counter
    from pathlib import Path
    folder = Path(__file__).resolve().parent.parent / "scripts" / "rag_eval" / "hu"
    c = rag.create_collection("Graph quality")
    try:
        rag.set_sources(c["id"], [str(folder)])
        _index(run, c["id"])
        g = graph.graph(c["id"])
        topics: dict = {}
        for n in g["nodes"]:
            topics.setdefault(n["group"], []).append(n["docs"][0])
        big = [docs for t, docs in topics.items() if t is not None and len(docs) >= 3]
        purity = sum(Counter(d).most_common(1)[0][1] for d in big) / sum(map(len, big))
        assert len(big) >= 4 and purity >= 0.6, (len(big), purity)
        connected = {n for e in g["edges"] for n in (e["a"], e["b"])}
        assert len(connected) >= 0.8 * len(g["nodes"])
    finally:
        rag.delete_collection(c["id"])
