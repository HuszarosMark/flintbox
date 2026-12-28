"""dataprep: Flintbox Data Prep – the spec, the checks on what the model writes, and whole preparations with a fake model
(no GPU, no network: local text files only)."""
import json
import os
import re
import sys
import types

import pytest

from flintbox import builder, dataprep, train

SENTENCES = [
    "The heat pump moves warmth from the outside air into the house using a refrigerant cycle.",
    "Its efficiency is measured as the coefficient of performance, which is usually between three and five.",
    "In very cold weather the efficiency drops, so many systems keep an electric heater as a backup.",
    "Regular cleaning of the outdoor unit keeps the airflow free and the energy use low.",
    "A smart thermostat lowers the temperature at night and raises it before the family wakes up.",
    "Underfloor heating works well with heat pumps because it needs only a low water temperature.",
]


def _doc(i: int) -> str:
    return f"Chapter {i}\n\n" + " ".join(SENTENCES[(i + k) % len(SENTENCES)] for k in range(len(SENTENCES))) + \
        f" Section {i} ends with a summary of maintenance intervals for model number {i}."


class FakeLLM:
    """Answers like a well-behaved local model: cleans by returning the text, writes grounded pairs (plus one that
    refers to the excerpt and one that is invented, which the checks must remove), answers questions without the text."""
    model = "fake-model"

    def __init__(self, verdict: str = "worse"):
        self.calls = {"clean": 0, "pairs": 0, "reject": 0, "check": 0, "judge": 0}
        self.verdict = verdict

    async def complete(self, messages, tools=None, temperature=0.6, max_tokens=4096, extra=None, **kw):
        system = messages[0]["content"] if messages[0]["role"] == "system" else ""
        user = messages[-1]["content"]
        if not system:
            self.calls["check"] += 1
            return {"content": "OK"}
        text = user.split("---\n", 1)[-1]
        if system == dataprep.CLEAN_SYSTEM:
            self.calls["clean"] += 1
            return {"content": text}
        if system == dataprep.JUDGE_SYSTEM:
            self.calls["judge"] += 1
            return {"content": json.dumps({"verdict": self.verdict, "reason": "test"})}
        if system == dataprep.REJECT_SYSTEM:
            self.calls["reject"] += 1
            return {"content": "Bananas and mangoes grow in tropical countries, far away from any cold climate zones."}
        self.calls["pairs"] += 1
        n = int(re.search(r"Write (\d+)", system).group(1))
        sents = [s.strip() + "." for s in text.replace("\n", " ").split(". ") if len(s) > 40]
        # the two bad ones first: only n + 1 answers are looked at
        pairs = [{"question": "What does the text say about the outdoor unit?", "answer": sents[0]},
                 {"question": "Which fruit is the most popular in the tropics?",
                  "answer": "Mangoes are loved everywhere for their sweetness, juiciness and colourful skins."}]
        pairs += [{"question": f"How does the heat pump topic number {i} in '{s[:30]}' work?", "answer": s} for i, s in enumerate(sents[:n])]
        return {"content": "Here you go:\n```json\n" + json.dumps(pairs) + "\n```"}


@pytest.fixture
def docs_dir(tmp_path):
    d = tmp_path / "docs"
    d.mkdir()
    for i in range(3):
        (d / f"manual-{i}.txt").write_text(_doc(i), encoding="utf-8")
    return d


def _job():
    return train.Job("dataprep", {"name": "test"})


def _spec(docs_dir, out, type_="qlora", **kw):
    s = {"name": "heat pumps", "type": type_, "out_dir": str(out), "sources": {"files": [str(docs_dir)]},
         "quality": {"llm": "off", "min_chars": 100}, "chat": {"pairs": 2, "eval_share": 0.0}}
    s.update(kw)
    return s


# ---------------------------------------------------------------- the spec
def test_urls_accept_strings_other_keys_and_drop_duplicates():
    out = dataprep.urls(["example.com/docs", {"address": "https://example.com/docs"}, {"site": "b.org"}, 5])
    assert out == [{"url": "https://example.com/docs", "depth": -1, "max_pages": 500},
                   {"url": "https://b.org", "depth": -1, "max_pages": 500}]


def test_validate_fills_defaults_and_clamps():
    s = dataprep.validate({"type": "dpo", "chat": {"pairs": 99, "eval_share": 3, "style": "weird"}})
    assert s["chat"]["pairs"] == 8 and s["chat"]["eval_share"] == 0.5 and s["chat"]["style"] == "balanced"
    assert s["quality"]["llm"] == "off" and s["sources"]["hf_tokens"] >= 1_000_000
    with pytest.raises(RuntimeError):
        dataprep.validate({"type": "nonsense"})


def test_every_training_type_has_a_known_format_and_qlora_comes_first():
    assert dataprep.TRAINING_TYPES[0]["id"] == "qlora"
    for t in dataprep.TRAINING_TYPES:
        assert t["format"] in dataprep.FORMATS
        assert t["id"] in dataprep.SUITS[t["format"]]


def test_signature_depends_on_content_not_on_name_folder_or_order():
    a = dataprep.signature({"name": "a", "out_dir": "x", "sources": {"files": ["b.txt", "a.txt"]}})
    b = dataprep.signature({"name": "b", "out_dir": "y", "sources": {"files": ["a.txt", "b.txt"]}})
    c = dataprep.signature({"sources": {"files": ["a.txt"]}})
    assert a == b != c and len(a) == 16
    lora = dataprep.signature({"type": "lora", "sources": {"files": ["a.txt"]}})
    assert lora == dataprep.signature({"type": "qlora", "sources": {"files": ["a.txt"]}})  # same format
    assert lora != dataprep.signature({"type": "continued", "sources": {"files": ["a.txt"]}})


# ---------------------------------------------------------------- checks on the model's answers
def test_parse_pairs_reads_fenced_json_and_cut_off_answers():
    assert dataprep.parse_pairs('Sure!\n```json\n[{"question": "Why?", "answer": "Because."}]\n```') == [{"q": "Why?", "a": "Because."}]
    cut = '[{"question": "One question here?", "answer": "First answer."}, {"question": "Two?", "answer": "Sec'
    assert dataprep.parse_pairs(cut) == [{"q": "One question here?", "a": "First answer."}]
    assert dataprep.parse_pairs("no json at all") == []


def test_check_pair():
    src = SENTENCES[0] + " " + SENTENCES[1]
    assert dataprep.check_pair("How does a heat pump warm a house?", SENTENCES[0], src) == ""
    assert dataprep.check_pair("What does the text say about heat pumps?", SENTENCES[0], src) == "refers to the excerpt"
    assert dataprep.check_pair("Mit mond a szöveg a hőszivattyúról?", SENTENCES[0], src) == "refers to the excerpt"
    assert dataprep.check_pair("Which fruit is the sweetest one?", "Mangoes are sweet tropical fruits with orange flesh.", src) \
        == "not in the source"
    assert dataprep.check_pair("Why?", "Short.", src) == "too short"


def test_grounding_works_for_inflected_words():
    assert dataprep.grounded("A hőszivattyúk hatékonysága hidegben csökken.",
                             "Hidegben a hőszivattyú hatékonyságát csökkenti a fagy.") == 1.0


def test_eval_split_is_stable_and_close_to_the_share():
    keys = [f"question {i}" for i in range(2000)]
    first = [dataprep.is_eval(k, 0.1) for k in keys]
    assert first == [dataprep.is_eval(k, 0.1) for k in keys]
    assert 120 < sum(first) < 280
    assert not any(dataprep.is_eval(k, 0) for k in keys)


# ---------------------------------------------------------------- whole preparations
def test_text_preparation_needs_no_model(run, docs_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(dataprep, "_llm", lambda: pytest.fail("the model must not be used"))
    out = tmp_path / "out-text"
    man = run(dataprep.prepare(_spec(docs_dir, out, "continued"), out, _job()))
    assert man["complete"] and man["data_format"] == "text" and man["docs"] == 3
    assert man["files"] == {"text": ["text/local.jsonl"]}
    rows = [json.loads(x) for x in (out / "text" / "local.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3 and all(r["source"] == "local" and r["text"] for r in rows)
    assert json.loads((out / dataprep.MANIFEST).read_text(encoding="utf-8"))["format"] == dataprep.FORMAT


def test_chat_preparation_writes_checked_examples(run, docs_dir, tmp_path):
    llm, out = FakeLLM(), tmp_path / "out-chat"
    spec = _spec(docs_dir, out, "qlora", chat={"pairs": 2, "eval_share": 0.0, "system": "You explain heat pumps."})
    man = run(dataprep.prepare(spec, out, _job(), llm=llm))
    assert man["complete"] and man["model"] == "fake-model" and llm.calls["clean"] == 0  # cleaning off
    rows = [json.loads(x) for x in (out / "chat" / "train.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows and len(rows) == man["counts"]["chat_train"]
    for r in rows:
        roles = [m["role"] for m in r["messages"]]
        assert roles == ["system", "user", "assistant"] and r["meta"]["source"] == "local"
        assert "the text" not in r["messages"][1]["content"]
    assert man["dropped"]["example: refers to the excerpt"] >= 1
    assert man["dropped"]["example: not in the source"] >= 1
    assert "qlora" in man["suits"] and "pretrain" in man["suits"]

    # a second run takes every answer from the cache
    before = llm.calls["pairs"]
    run(dataprep.prepare(spec, out, _job(), llm=llm))
    assert llm.calls["pairs"] == before

    # registered: Flintbox Model Builder finds it; the preview shows records
    assert any(f["dir"] == str(out) for f in dataprep.list_folders("qlora"))
    assert dataprep.inspect(str(out), "pretrain")["format"] == "chat"
    with pytest.raises(RuntimeError):
        dataprep.inspect(str(out), "dpo")
    assert dataprep.preview(str(out))["chat/train.jsonl"][0]["messages"]


def test_conversations_become_chat_examples_without_a_model(run, tmp_path, monkeypatch):
    from flintbox import store
    monkeypatch.setattr(dataprep, "_llm", lambda: pytest.fail("the model must not be used for conversations"))
    s = store.create_session(str(tmp_path), "support chat")
    for i, (role, text) in enumerate([("user", "How do I clean the outdoor unit?"), ("assistant", "Brush the fins gently once a year."),
                                      ("user", "And the filter?"), ("assistant", "Rinse it with lukewarm water every month.")]):
        store.add_message(s["id"], {"role": role, "content": text}, i // 2 + 1)
    out = tmp_path / "out-conv"
    spec = {"name": "conv", "type": "qlora", "out_dir": str(out), "sources": {"sessions": [s["id"]]},
            "chat": {"eval_share": 0.0, "system": "You are the support assistant."}}
    man = run(dataprep.prepare(spec, out, _job()))
    rows = [json.loads(x) for x in (out / "chat" / "train.jsonl").read_text(encoding="utf-8").splitlines()]
    assert man["counts"]["conversations"] == 2 and len(rows) == 2 and man["sources"]["conversations"]["sessions"] == 1
    assert rows[0]["messages"][0] == {"role": "system", "content": "You are the support assistant."}
    assert rows[1]["messages"][-1]["content"] == "Rinse it with lukewarm water every month."
    assert rows[0]["meta"] == {"source": "conversation", "session": s["id"]}
    assert dataprep.validate({"sources": {"sessions": ["../../etc", s["id"]]}})["sources"]["sessions"] == [s["id"]]


def test_preference_preparation_writes_pairs(run, docs_dir, tmp_path):
    llm, out = FakeLLM(), tmp_path / "out-pref"
    man = run(dataprep.prepare(_spec(docs_dir, out, "dpo", quality={"llm": "all", "min_chars": 100}), out, _job(), llm=llm))
    assert llm.calls["clean"] >= 3 and llm.calls["reject"] >= 1
    pairs = [json.loads(x) for x in (out / "preference" / "train.jsonl").read_text(encoding="utf-8").splitlines()]
    assert pairs and len(pairs) == man["counts"]["pref_train"]
    p = pairs[0]
    assert p["prompt"][-1]["role"] == "user" and p["chosen"][0]["role"] == p["rejected"][0]["role"] == "assistant"
    assert p["chosen"][0]["content"] != p["rejected"][0]["content"]
    assert man["files"]["preference"] == {"train": "preference/train.jsonl", "eval": "preference/eval.jsonl"}
    assert llm.calls["judge"] == llm.calls["reject"]


def test_pairs_whose_rejected_answer_is_as_good_are_dropped(run, docs_dir, tmp_path):
    llm, out = FakeLLM(verdict="equal"), tmp_path / "out-pref-equal"
    man = run(dataprep.prepare(_spec(docs_dir, out, "dpo"), out, _job(), llm=llm))
    assert man["counts"]["pref_train"] == 0 and man["counts"]["chat_train"] > 0
    assert man["dropped"]["pair: answer without the text is as good"] == man["counts"]["chat_train"]


def test_status_tells_when_the_settings_changed(run, docs_dir, tmp_path):
    out = tmp_path / "out-status"
    spec = _spec(docs_dir, out, "pretrain")
    assert dataprep.status(spec)["ready"] is False
    run(dataprep.prepare(spec, out, _job()))
    st = dataprep.status(spec)
    assert st["ready"] and st["up_to_date"] and st["manifest"]["docs"] == 3
    assert not dataprep.status({**spec, "quality": {"min_chars": 5000}})["up_to_date"]


def test_a_non_empty_foreign_folder_is_refused(docs_dir, tmp_path):
    out = tmp_path / "busy"
    out.mkdir()
    (out / "important.txt").write_text("keep me", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not empty"):
        dataprep.start(_spec(docs_dir, out))


def test_inspect_refuses_other_folders(tmp_path):
    with pytest.raises(RuntimeError, match="Not a Flintbox Data Prep folder"):
        dataprep.inspect(str(tmp_path))


def test_projects_are_saved_and_deleted():
    p = dataprep.save_project({"name": "saved one", "type": "lora"})
    assert any(x["id"] == p["id"] and x["type"] == "lora" for x in dataprep.list_projects())
    dataprep.delete_project(p["id"])
    assert not any(x["id"] == p["id"] for x in dataprep.list_projects())


# ---------------------------------------------------------------- the LLM Builder reads Data Prep folders
def test_builder_drops_the_old_data_sources():
    d = builder.default_design()
    d["data"].update(urls=["https://example.com"], files=["x"], quality={"llm": "all"})
    v = builder.validate(d)
    assert set(v["data"]) == {"folder", "sft_dataset", "teacher_answers", "teacher_docs"}


def test_build_script_reads_the_text_folder(run, docs_dir, tmp_path):
    out = tmp_path / "out-build"
    run(dataprep.prepare(_spec(docs_dir, out, "pretrain"), out, _job()))
    src = builder.SCRIPT.read_text(encoding="utf-8")
    fn = src[src.index("def prepared_docs"):src.index("def hf_docs")]
    ns = {"CFG": {"prepared_dir": str(out)}, "Path": __import__("pathlib").Path, "random": __import__("random"), "json": json}
    exec(fn, ns)  # noqa: S102 – only this reader; the script itself needs torch
    assert len(list(ns["prepared_docs"]())) == 3


def test_a_stopped_preparation_without_a_model_can_start_again(run, docs_dir, tmp_path):
    out = tmp_path / "out"
    spec = _spec(docs_dir, out, "continued", quality={"llm": "off"})
    job = _job()
    job.status = "stopped"
    run(dataprep.prepare(spec, out, job))
    assert dataprep.read_manifest(out)["complete"] is False
    assert not dataprep.status(spec)["ready"]
    with pytest.raises(RuntimeError, match="not finished"):
        dataprep.inspect(str(out))
    assert run(dataprep.prepare(spec, out, _job()))["complete"]


def test_a_text_folder_without_any_text_is_not_finished(run, tmp_path):
    empty = tmp_path / "docs"
    empty.mkdir()
    (empty / "a.txt").write_text("too short", encoding="utf-8")
    out = tmp_path / "out"
    with pytest.raises(RuntimeError, match="No text was left"):
        run(dataprep.prepare(_spec(empty, out, "continued", quality={"llm": "off"}), out, _job()))
    assert dataprep.read_manifest(out)["complete"] is False


def test_a_vocabulary_too_large_for_the_text_is_explained(tmp_path, monkeypatch):
    """Building a model from too little text says what to change, not only where SentencePiece gave up."""
    src = builder.SCRIPT.read_text(encoding="utf-8")
    fn = src[src.index("def scratch_tokenizer"):src.index("# ------------------------------------------------------------------ teacher")]

    class Trainer:
        @staticmethod
        def train(**_):
            raise RuntimeError("INTERNAL: trainer_interface.cc(744) [(trainer_spec_.vocab_size()) == (model_proto->pieces_size())] "
                               "Vocabulary size too high (4096). Please set it to a value <= 530.")
    monkeypatch.setitem(sys.modules, "sentencepiece", types.SimpleNamespace(SentencePieceTrainer=Trainer))
    monkeypatch.setitem(sys.modules, "transformers", types.SimpleNamespace(AutoTokenizer=None))
    ns = {"WORK": tmp_path, "D": {"vocab": 4096}, "os": os, "re": re, "json": json, "CHATML": ""}
    exec(fn, ns)  # noqa: S102 – only this function; the script itself needs torch
    with pytest.raises(SystemExit, match="4,096: at most 530 is possible"):
        ns["scratch_tokenizer"](["The pump was checked again. " * 60])
