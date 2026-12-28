"""Data Prep: regressions."""
# ruff: noqa: F811
import asyncio
import json
from pathlib import Path
import pytest
from flintbox import dataprep, rag, train


def doc(i):
    return "\n\n".join(f"Topic{i} paragraph {j} explains how machine number{i}x{j} keeps the water warm during winter "
                       "and why owners check the pressure every month." for j in range(4))


def go(s, llm):
    j = train.Job("dataprep", {})
    return asyncio.run(dataprep.prepare(s, Path(s["out_dir"]), j, llm=llm)), j


def lines(p):
    return [json.loads(x) for x in Path(p).read_text("utf-8").splitlines()]


def test_a_knowledge_base_document_comes_back_once_and_whole(tmp_path):
    """A knowledge base document becomes its text once: no chunk overlap repeated, no heading line per chunk, not dropped."""
    sents = [f"Sentence number {i} tells that valve {i} opens at {i * 3} degrees in the boiler room." for i in range(60)]
    text = "# Boiler manual\n\n" + "\n\n".join(" ".join(sents[k:k + 5]) for k in range(0, 60, 5))
    c = rag.create_collection("e1 manual")
    chunks = rag.chunk_text(text, rag.CHUNK, rag.CHUNK // 10, True)  # exactly what indexing stores
    with rag._lock:
        db = rag.db()
        did = db.execute("INSERT INTO docs(coll,path,title,mtime,size,n_chunks,hash) VALUES(?,?,?,?,?,?,?)",
                         (c["id"], "C:/docs/manual.md", "manual.md", 0, 0, len(chunks), "")).lastrowid
        db.executemany("INSERT INTO chunks(coll,doc,ord,text,vec) VALUES(?,?,?,?,?)",
                       [(c["id"], did, i, t, None) for i, t in enumerate(chunks)])
        db.commit()
    s = {"name": "kb", "type": "continued", "out_dir": str(tmp_path / "o"), "sources": {"rag": [c["id"]]},
         "quality": {"llm": "off"}}
    try:
        go(s, None)
    except RuntimeError as e:
        pytest.fail(f"the knowledge base gave no text: {e}")
    out = lines(tmp_path / "o/text/local.jsonl")[0]["text"]
    again = {i: out.count(f"Sentence number {i} tells") for i in range(60) if out.count(f"Sentence number {i} tells") != 1}
    assert not again, f"sentences not exactly once: {again}"
    assert out.count("Boiler manual") <= 1
