"""Data Prep: regressions."""
# ruff: noqa: F811
import asyncio
import contextlib
import json
from pathlib import Path
import pytest
from flintbox import dataprep, rag, train


class LLM:
    """A fake model: `fn(messages)` gives the answer (a coroutine function may sleep)."""
    model = "fake"

    def __init__(self, fn):
        self.fn, self.calls = fn, 0

    async def complete(self, msgs, **kw):
        if msgs[-1]["content"] == "Answer with OK.":
            return {"content": "OK", "finish_reason": "stop"}
        self.calls += 1
        r = self.fn(msgs)
        return {"content": await r if asyncio.iscoroutine(r) else r, "finish_reason": "stop"}


def body(m):
    return m[-1]["content"].split("---\n", 1)[1]


def qa(m):
    first = body(m).split("\n\n")[0]
    return json.dumps([{"question": f"How does {first.split()[0]} keep water warm?", "answer": first}])


def chat(m):
    return body(m) if m[0]["content"] == dataprep.CLEAN_SYSTEM else qa(m)


def doc(i):
    return "\n\n".join(f"Topic{i} paragraph {j} explains how machine number{i}x{j} keeps the water warm during winter "
                       "and why owners check the pressure every month." for j in range(4))


def spec(tmp, n=3, **kw):
    d = tmp / "in"
    d.mkdir(exist_ok=True)
    for i in range(n):
        (d / f"d{i}.txt").write_text(doc(i), "utf-8")
    return {"name": "t", "type": "continued", "out_dir": str(tmp / "out"), "sources": {"files": [str(d)]},
            "quality": {"llm": "all"}, **kw}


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


def test_an_empty_cleaning_answer_does_not_drop_the_document_for_good(tmp_path):
    """An empty answer is a failed answer: the next run with a working model asks again and keeps the document."""
    s = spec(tmp_path)
    with contextlib.suppress(RuntimeError):
        go(s, LLM(lambda m: ""))  # e.g. a thinking model whose answer went to reasoning_content only
    llm = LLM(body)
    try:
        m, _ = go(s, llm)
    except RuntimeError as e:
        pytest.fail(f"preparing again with a working model ({llm.calls} model calls): {e}")
    assert m["docs"] == 3, f"documents kept after preparing again: {m['docs']}, model asked {llm.calls} times"


def test_an_example_answer_that_is_not_json_is_asked_again_next_time(tmp_path):
    """Docs §4: a piece whose answer failed gives no examples and is not cached, so preparing again asks once more."""
    s = spec(tmp_path, type="qlora")
    bad = LLM(lambda m: body(m) if m[0]["content"] == dataprep.CLEAN_SYSTEM else "Sorry, I cannot help with that.")
    with pytest.raises(RuntimeError):
        go(s, bad)
    try:
        m, _ = go(s, LLM(chat))
    except RuntimeError as e:
        pytest.fail(f"preparing again with a working model: {e}")
    assert m["counts"]["chat_train"] + m["counts"]["chat_eval"] == 3
