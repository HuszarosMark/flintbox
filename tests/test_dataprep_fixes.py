"""Data Prep: regressions."""
# ruff: noqa: F811
import asyncio
import contextlib
import json
import os
import sys
from pathlib import Path
import pytest
from flintbox import dataprep, rag, textclean, train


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


def test_a_half_written_cache_file_is_not_used_as_the_answer(tmp_path, monkeypatch):
    """When the disk fills up while an answer is cached, the next run must not use the cut-off file as cleaned text."""
    s = spec(tmp_path)
    real = Path.write_text

    def full(self, data, *a, **k):
        if self.parent.name == "llm":
            real(self, data[:len(data) // 3], *a, **k)
            raise OSError(28, "No space left on device")
        return real(self, data, *a, **k)
    monkeypatch.setattr(Path, "write_text", full)
    with pytest.raises(OSError):
        go(s, LLM(body))
    monkeypatch.setattr(Path, "write_text", real)
    try:
        go(s, LLM(body))
    except RuntimeError as e:
        pytest.fail(f"after the disk was freed the cut-off cache files were used as the answers: {e}")
    got = {r["path"]: r["text"] for r in lines(tmp_path / "out/text/local.jsonl")}
    short = [Path(p).name for p, t in got.items() if t != textclean.clean(doc(int(Path(p).stem[1:])))[0]]
    assert len(got) == 3 and not short, f"documents cut or missing after the disk was freed: {short or 3 - len(got)}"


@pytest.mark.parametrize("line", ["- Next, open the valve slowly.", "Print the form and sign it.",
                                  "Search the log for errors.", "Register the device first.",
                                  "Home schooling is popular in Hungary."])
def test_short_content_sentences_are_not_taken_for_page_furniture(line):
    """Rule cleaning removes menus and buttons, not short real sentences or how-to steps that start with such a word."""
    assert textclean.strip_furniture(line) == line


def test_stop_while_the_model_is_checked_ends_the_run_quickly(tmp_path, monkeypatch):
    """Stop ends the run within a few seconds also while the first 'does the model answer' request waits."""
    s = spec(tmp_path)
    llm = LLM(body)

    async def hang(*a, **k):
        await asyncio.sleep(900)  # a model server that accepted the request but does not answer (busy, loading)
    llm.complete = hang
    monkeypatch.setattr(dataprep, "_llm", lambda c=None: llm)
    monkeypatch.setattr(dataprep, "privacy", lambda s: "")

    async def scenario():
        j = dataprep.start(s)
        await asyncio.sleep(0.3)
        j.stop()
        await asyncio.sleep(3)
        busy = dataprep._busy(j)
        refused = ""
        try:
            dataprep.start(s).task.cancel()
        except RuntimeError as e:
            refused = str(e)
        j.task.cancel()
        await asyncio.gather(j.task, return_exceptions=True)
        train.JOBS_LIVE.clear()
        return busy, refused
    busy, refused = asyncio.run(scenario())
    assert not busy and not refused, f"3 s after Stop: still busy, a new run is refused: {refused!r}"


def test_prepare_again_with_the_model_off_keeps_the_finished_folder(tmp_path):
    """Preparing again while the model does not answer fails before it touches the finished folder."""
    s = spec(tmp_path, type="qlora")
    go(s, LLM(chat))
    out = Path(s["out_dir"])
    dead = LLM(chat)

    async def refused(*a, **k):
        raise RuntimeError("connection refused")
    dead.complete = refused
    with pytest.raises(RuntimeError, match="does not answer"):
        go(s, dead)
    assert (out / "chat/train.jsonl").exists(), "the chat examples were deleted"
    assert dataprep.read_manifest(out)["complete"], "the folder is no longer finished (Model Builder does not list it)"


def test_a_chosen_file_that_is_missing_or_unreadable_is_reported(tmp_path):
    """A file the user added that cannot be found or read is named in the log or counted as removed."""
    s = spec(tmp_path)
    (tmp_path / "picture.bin").write_bytes(bytes(range(256)) * 20)
    s["sources"]["files"] += [str(tmp_path / "moved.txt"), str(tmp_path / "picture.bin")]
    m, j = go(s, LLM(body))
    log = j.log.read_text("utf-8")
    assert "moved.txt" in log or m["dropped"], f"nothing says that a chosen file was not used: {m['dropped']} / {log!r}"
    assert "picture.bin" in log or sum(m["dropped"].values()) >= 2


def test_long_text_without_line_or_sentence_ends_is_not_cut_inside_a_word():
    """Pieces are cut at a space when there is no line or sentence end, so no word is split in two."""
    text = " ".join(f"word{i}" for i in range(4000))
    assert " ".join(dataprep._pieces(text)).split() == text.split()


def test_the_same_sources_give_the_same_text_every_run(tmp_path):
    """Duplicate removal does not depend on which model answer came first: preparing again gives the same files."""
    shared = ("This long shared paragraph explains in detail how the heat exchanger of the boiler works, why it needs "
              "cleaning every year and what happens otherwise.")
    d = tmp_path / "in"
    d.mkdir()
    for n in "ab":
        (d / f"{n}.txt").write_text(f"Document {n} starts with its own introduction about pumps and valves in the house "
                                    f"of {n}, written for owners who maintain it themselves.\n\n{shared}\n\nDocument {n} "
                                    f"ends with own remarks about the warranty of the pump {n} and the service contact.", "utf-8")
    s = {"name": "d", "type": "continued", "out_dir": str(tmp_path / "o"), "sources": {"files": [str(d)]},
         "quality": {"llm": "all", "min_chars": 50}}

    async def a_is_slow(m):
        if "Document a" in m[-1]["content"]:
            await asyncio.sleep(0.5)
        return body(m)
    go(s, LLM(a_is_slow))
    first = (tmp_path / "o/text/local.jsonl").read_text("utf-8")
    go(s, LLM(a_is_slow))  # every answer from the cache now
    assert (tmp_path / "o/text/local.jsonl").read_text("utf-8") == first


def _go(s, llm=None):
    j = train.Job("dataprep", {})
    try:
        m = asyncio.run(dataprep.prepare(s, Path(s["out_dir"]), j, llm=llm))
    except RuntimeError as e:
        m = {"error": str(e)}
    return m, j


def test_empty_judge_answer_is_not_kept(tmp_path):
    """An empty verdict is a failed answer: preparing again with a working model judges the pair again."""
    def pref(m, verdict=""):
        if m[0]["content"] == dataprep.JUDGE_SYSTEM:
            return verdict
        if m[0]["content"] == dataprep.REJECT_SYSTEM:
            return "Generally, pumps are devices that move fluids using mechanical action in many homes."
        return chat(m)
    s = spec(tmp_path, type="dpo")
    _go(s, LLM(pref))
    m, _ = _go(s, LLM(lambda x: pref(x, '{"verdict": "worse", "reason": "vague"}')))
    assert m.get("counts", {}).get("pref_train", 0) + m.get("counts", {}).get("pref_eval", 0) > 0, m


def test_a_readable_verdict_is_asked_for_once(tmp_path):
    """Verdicts that can be read, also one in other words, are kept: the next run does not pay for them again."""
    def pref(m):
        if m[0]["content"] == dataprep.JUDGE_SYSTEM:
            return '{"verdict": "better", "reason": "not worse at all"}'
        return "Generally, pumps are devices that move fluids using mechanical action in many homes." if m[0]["content"] == dataprep.REJECT_SYSTEM else chat(m)
    s = spec(tmp_path, type="dpo")
    m, _ = _go(s, LLM(pref))
    again = LLM(pref)
    _go(s, again)
    assert again.calls == 0 and not m.get("counts", {}).get("pref_train")


def _kb(name, path, text, headings=False):
    """A knowledge base with one document stored exactly as indexing stores it; its file is gone (passages are used)."""
    c = rag.create_collection(name)
    chunks = rag.chunk_text(text, rag.CHUNK, rag.CHUNK // 10, headings)
    with rag._lock:
        db = rag.db()
        did = db.execute("INSERT INTO docs(coll,path,title,mtime,size,n_chunks,hash) VALUES(?,?,?,?,?,?,?)",
                         (c["id"], path, Path(path).name, 0, 0, len(chunks), "")).lastrowid
        db.executemany("INSERT INTO chunks(coll,doc,ord,text,vec) VALUES(?,?,?,?,?)",
                       [(c["id"], did, i, t, None) for i, t in enumerate(chunks)])
        db.commit()
    return c["id"]


def _text(out):
    return "\n".join(json.loads(x)["text"] for x in (Path(out) / "text/local.jsonl").read_text("utf-8").splitlines())


def test_a_table_cut_in_many_parts_has_its_column_names_once():
    rows = [f"| part {i} | {i * 7} pieces in the store |" for i in range(120)]
    text = "\n".join(["| Part | Stock |", "|---|---|", *rows])
    chunks = rag.chunk_text(text, 800, 80, False)
    assert len(chunks) > 3
    whole = dataprep._whole(chunks)
    assert whole.count("| Part | Stock |") == 1 and all(whole.count(r) == 1 for r in rows)


def test_short_paragraph_between_long_ones_is_not_doubled(tmp_path):
    """A knowledge base document rebuilt from its passages has every sentence once, also around a short paragraph."""
    a = " ".join(f"Alpha{i} explains the pump." for i in range(29))
    b = "Beta one is short here. Beta two too."
    c = " ".join(f"Gamma{i} explains the valve." for i in range(25))
    cid = _kb("e1", str(tmp_path / "gone" / "manual.pdf"), f"{a}\n\n{b}\n\n{c}")
    s = {"name": "kb", "type": "continued", "out_dir": str(tmp_path / "o"), "sources": {"rag": [cid]},
         "quality": {"llm": "off", "min_chars": 50}}
    m, _ = _go(s)
    assert "error" not in m, m
    t = _text(s["out_dir"])
    assert t.count("Beta one is short") == 1 and t.count("Alpha28 explains") == 1, t[700:1000]


class NoPairs:
    """A model that writes nothing."""
    model, base_url = "m", "http://127.0.0.1:9/v1"

    async def complete(self, *a, **k):
        return {"content": "[]"}


@pytest.fixture
def hub(tmp_path, monkeypatch):
    """A stand-in for the `datasets` package, for the program that streams them."""
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "datasets.py").write_text("import json, pathlib\n\ndef load_dataset(name, *a, **k):\n"
                                     "    return iter(json.loads((pathlib.Path(__file__).parent / (name.replace('/', '-') + '.json')).read_text('utf-8')))\n", "utf-8")
    monkeypatch.setattr(train, "env_python", lambda: Path(sys.executable))
    monkeypatch.setattr(train, "_child_env", lambda *a, **k: {**os.environ, "PYTHONPATH": str(lib), "PYTHONUTF8": "1"})

    def put(name, rows):
        (lib / (name.replace("/", "-") + ".json")).write_text(json.dumps(rows), "utf-8")
    return put


def test_datasets_with_questions_and_answers_become_chat_examples(run, hub, tmp_path):
    """Question-answer datasets next to other sources are in the chat examples, as they are, and not only in the text."""
    about = "The {} of a circuit board number {} is checked with a microscope before the next step of the work begins, says the shop."
    hub("a/qa", [{"question": f"What is the use of part {i}?", "answer": about.format("joint", i), "confidence": 1} for i in range(8)]
        + [{"question": "What is the use of part 3?", "answer": "The same question once more, with another answer to it."}])
    hub("a/roles", [{"instruction": "You are an electrical engineer.", "input": f"Which fuse fits line {i}?", "output": about.format("fuse", i)} for i in range(5)])
    hub("a/text", [{"text": about.format("pad", i) * 3} for i in range(4)])
    src = tmp_path / "src"
    src.mkdir()
    (src / "own.txt").write_text(about.format("own document", 0) * 5, encoding="utf-8")
    out = tmp_path / "out"
    spec = {"name": "x", "type": "qlora", "out_dir": str(out), "quality": {"llm": "off", "min_chars": 50}, "chat": {"eval_share": 0.4, "system": "Be exact."},
            "sources": {"files": [str(src)], "hf_list": [{"name": "a/qa", "field": "text"}, {"name": "a/roles", "field": "output"}, {"name": "a/text"}]}}
    job = train.Job("dataprep", {"name": "x"})
    man = run(dataprep.prepare(spec, out, job, llm=NoPairs()))
    rows = [json.loads(x) for n in ("train", "eval") for x in (out / "chat" / f"{n}.jsonl").read_text(encoding="utf-8").splitlines()]
    by = [r["meta"].get("dataset") for r in rows]
    assert by.count("a/qa") == 8 and by.count("a/roles") == 5 and "a/text" not in by
    assert all(r["messages"][0] == {"role": "system", "content": "Be exact."} and len(r["messages"]) == 3 for r in rows)
    assert "Which fuse fits line 0?" in [r["messages"][1]["content"] for r in rows]
    assert man["counts"]["chat_train"] + man["counts"]["chat_eval"] == 13 and man["counts"]["chat_eval"] and man["dropped"]["example: duplicate question"] == 1
    said = job.log.read_text(encoding="utf-8")
    assert "a/text has no question and answer columns" in said and "could not be used" not in said
    assert not (out / "hf_chat.jsonl").exists()


def test_the_rows_of_datasets_that_are_conversations():
    """The usual forms of instruction datasets are recognized; text, pictures and tool calls are not taken for a conversation."""
    from flintbox.hf_export import conversation
    ask, tell = {"role": "user", "content": "Q"}, {"role": "assistant", "content": "A"}
    assert conversation({"prompt": "Q", "completion": "A"}) == conversation({"Question": "Q", "Answer": "A"}) == [ask, tell]
    assert conversation({"instruction": "Translate.", "input": "Hello", "output": "Szia"})[0]["content"] == "Translate.\n\nHello"
    assert conversation({"instruction": "Q", "input": "", "output": "A"}) == [ask, tell]
    assert conversation({"conversations": [{"from": "human", "value": "Q"}, {"from": "gpt", "value": "A"}]}) == [ask, tell]
    assert conversation({"messages": [{"role": "system", "content": "S"}, ask, tell, ask, tell]})[0]["role"] == "system"
    for no in ({"text": "Q"}, {"question": "Q", "answer": None}, {"messages": [ask]}, {"messages": [tell, ask]}, {"messages": "x"},
               {"messages": [ask, {"role": "tool", "content": "x"}, tell]}, {"messages": [{"role": "user", "content": [{"type": "image"}]}, tell]}):
        assert conversation(no) == [], no


def _setup_of(tmp_path, folder, text, **kw):
    d = tmp_path / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "doc.md").write_text(text * 20, encoding="utf-8")
    return {"name": "my-data", "type": "continued", "sources": {"files": [str(d)]}, "quality": {"llm": "off", "min_chars": 100}, **kw}


def _prepared(run, spec):
    async def go():
        j = dataprep.start(spec)
        await j.task
        assert j.status == "done", j.cfg
        return Path(j.cfg["out_dir"])
    return run(go())


@pytest.fixture
def own_home(monkeypatch, tmp_path):
    monkeypatch.setattr(dataprep, "HOME", tmp_path / "dataprep")
    monkeypatch.setattr(dataprep, "PROJECTS", tmp_path / "dataprep" / "projects.json")
    monkeypatch.setattr(dataprep, "FOLDERS", tmp_path / "dataprep" / "folders.json")


@pytest.mark.parametrize("old", [False, True], ids=["now", "folder of 1.5.2"])
def test_setups_of_the_same_name_have_their_own_folders(run, tmp_path, own_home, old):
    """Every new setup is called my-data at first. Preparing the second one replaced the finished data of the first."""
    a = dataprep.save_project(_setup_of(tmp_path, "a", "Pumps move water through pipes. "))
    first = _prepared(run, a)
    if old:  # it did not say whose data it is
        m = json.loads((first / dataprep.MANIFEST).read_text(encoding="utf-8"))
        del m["setup"]
        (first / dataprep.MANIFEST).write_text(json.dumps(m), encoding="utf-8")
    b = dataprep.save_project(_setup_of(tmp_path, "b", "Solar panels make electricity from light. "))
    st = dataprep.status(b)
    assert not st["ready"] and "manifest" not in st and Path(st["dir"]) != first  # nor is the first one's result shown as its own
    second = _prepared(run, b)
    assert str(second) == st["dir"] and second != first
    assert dataprep.read_manifest(first)["signature"] == dataprep.signature(a) and dataprep.status(a)["up_to_date"]
    assert dataprep.read_manifest(second)["signature"] == dataprep.signature(b)


def test_a_setup_keeps_its_folder(run, tmp_path, own_home):
    """Changed and prepared again, or with another setup of its name beside it: the same folder, with its cache."""
    a = dataprep.save_project(_setup_of(tmp_path, "a", "Pumps move water through pipes. "))
    first = _prepared(run, a)
    b = dataprep.save_project(_setup_of(tmp_path, "b", "Solar panels make electricity from light. "))
    second = _prepared(run, b)
    for s, d in ((a, first), (b, second)):
        s["quality"]["min_chars"] = 150
        assert Path(dataprep.status(s)["dir"]) == d and not dataprep.status(s)["up_to_date"]
        assert _prepared(run, dataprep.save_project(s)) == d
    dataprep.delete_project(a["id"])
    assert dataprep.folder(b) == second  # and what a deleted setup made stays
    assert dataprep.folder(dataprep.save_project(_setup_of(tmp_path, "c", "Wind. "))) not in (first, second)


def test_a_folder_the_user_chose_is_used_as_it_is(tmp_path, own_home):
    a = dataprep.save_project(_setup_of(tmp_path, "a", "x ", out_dir=str(tmp_path / "chosen")))
    assert dataprep.folder(a) == tmp_path / "chosen"


def test_a_dataset_keeps_what_its_answers_depend_on():
    """The paragraph of Dolly, the tables of text-to-SQL and the system prompt of OpenOrca have columns of their own and were left out."""
    from flintbox.hf_export import conversation
    user = lambda row: next(m["content"] for m in conversation(row) if m["role"] == "user")  # noqa: E731
    assert user({"instruction": "Summarize it.", "context": "Heat pumps move heat.", "response": "They move heat."}) == "Summarize it.\n\nHeat pumps move heat."
    assert user({"question": "How many?", "context": "CREATE TABLE head (age INTEGER)", "answer": "SELECT 1"}) == "How many?\n\nCREATE TABLE head (age INTEGER)"
    assert conversation({"id": "1", "system_prompt": "Explain simply.", "question": "What is rain?", "response": "Water."}) == [
        {"role": "system", "content": "Explain simply."}, {"role": "user", "content": "What is rain?"}, {"role": "assistant", "content": "Water."}]
    # nothing twice, nothing empty, and other columns stay out as before
    for more in ({"context": ""}, {"context": "  "}, {"context": None}, {"context": ["a"]}, {"system_prompt": ""}, {"category": "x", "url": "http://a", "text": "Q A"}):
        assert conversation({"question": "Q", "answer": "A", **more}) == [{"role": "user", "content": "Q"}, {"role": "assistant", "content": "A"}]
    assert user({"question": "Read: the text. What is it?", "context": "the text.", "answer": "A"}) == "Read: the text. What is it?"
    assert user({"instruction": "Translate.", "input": "Hello", "context": "a letter", "output": "Szia"}) == "Translate.\n\nHello\n\na letter"
    assert conversation({"instruction": "You are a poet.", "input": "Write.", "system": "Other.", "output": "Rose"})[0] == {"role": "system", "content": "You are a poet."}
    assert conversation({"context": "only a text"}) == []
