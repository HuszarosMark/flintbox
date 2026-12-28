"""evals: the reference-based scores used to compare a base model with its fine-tuned versions."""
import json

import pytest

from flintbox import evals


def test_words_are_lower_case_tokens():
    assert evals.words("Hello, World! 42") == ["hello", "world", "42"]


def test_rouge_l_identical_and_disjoint():
    assert evals.rouge_l("the cat sat", "the cat sat") == 1.0
    assert evals.rouge_l("a b c", "x y z") == 0.0
    assert evals.rouge_l("", "x") == 0.0


def test_rouge_l_partial_overlap():
    # LCS "the cat" = 2 words: p = 2/3, r = 2/2 -> F1 = 0.8
    assert evals.rouge_l("the cat sat", "the cat") == pytest.approx(0.8)


def test_token_f1():
    assert evals.token_f1("the cat", "the dog") == pytest.approx(0.5)
    assert evals.token_f1("a a", "a") == pytest.approx(2 * 0.5 * 1 / 1.5)


def test_clean_item_from_prompt_and_reference():
    assert evals._clean_item({"prompt": "hi", "reference": "yo"}) == {
        "messages": [{"role": "user", "content": "hi"}], "reference": "yo", "keywords": []}
    assert evals._clean_item({}) is None


# ------------------------------------------------------------------ a test set from a Data Prep folder
def _qa(q, a, system="Answer briefly."):
    return {"messages": [{"role": "system", "content": system}, {"role": "user", "content": q},
                         {"role": "assistant", "content": a}], "meta": {"source": "x.md"}}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(evals, "SETS", tmp_path / "sets")
    monkeypatch.setattr(evals, "RUNS", tmp_path / "runs")
    d = tmp_path / "pumps"

    def make(chat_eval, chat_train=(), pref_eval=None, **man):
        files = {"chat": {"train": "chat/train.jsonl", "eval": "chat/eval.jsonl"}}
        parts = {"chat/train.jsonl": chat_train, "chat/eval.jsonl": chat_eval}
        if pref_eval is not None:
            files["preference"] = {"train": "preference/train.jsonl", "eval": "preference/eval.jsonl"}
            parts["preference/eval.jsonl"] = pref_eval
        for rel, rows in parts.items():
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        (d / "flintbox-data.json").write_text(json.dumps(
            {"format": "flintbox-data", "version": 2, "complete": True, "files": files, **man}), encoding="utf-8")
        return str(d)
    return make


def test_folder_set_takes_only_what_training_never_saw(folder):
    d = folder([_qa("Q1?", "A1"), _qa("Q2?", "A2")], [_qa("T1?", "B1")])
    s = evals.set_from_folder("p", d)
    assert [(i["messages"][-1]["content"], i["reference"]) for i in s["items"]] == [("Q1?", "A1"), ("Q2?", "A2")]
    assert s["items"][0]["messages"][0]["role"] == "system"
    assert "held out" in evals.get_set("p")["source"]
    assert len(evals.set_from_folder("p2", d, part="all")["items"]) == 3


def test_folder_set_limits_the_number_and_stays_the_same(folder):
    d = folder([_qa(f"Q{i}?", f"A{i}") for i in range(30)])
    a, b = evals.set_from_folder("a", d, n=10), evals.set_from_folder("b", d, n=10)
    assert len(a["items"]) == 10 and a["items"] == b["items"] and a["available"] == 30
    assert len(evals.set_from_folder("c", d, n=0)["items"]) == 30


def test_folder_set_from_preference_pairs_without_repeats(folder):
    pair = {"prompt": [{"role": "user", "content": "Q1?"}], "chosen": [{"role": "assistant", "content": "good"}],
            "rejected": [{"role": "assistant", "content": "bad"}]}
    other = {**pair, "prompt": [{"role": "user", "content": "Q9?"}]}
    s = evals.set_from_folder("p", folder([_qa("Q1?", "A1")], pref_eval=[pair, other]))
    assert [i["reference"] for i in s["items"]] == ["A1", "good"]


def test_folder_set_refuses_what_it_cannot_use(folder, tmp_path):
    with pytest.raises(RuntimeError, match="apart from training"):
        evals.set_from_folder("p", folder([], [_qa("T?", "B")]))
    with pytest.raises(RuntimeError, match="not finished"):
        evals.set_from_folder("p", folder([_qa("Q?", "A")], complete=False))
    with pytest.raises(RuntimeError, match="Not a Flintbox Data Prep folder"):
        evals.set_from_folder("p", str(tmp_path))
    (tmp_path / "secret.jsonl").write_text(json.dumps(_qa("Q?", "A")), encoding="utf-8")
    with pytest.raises(RuntimeError):  # a manifest may not point outside its folder
        evals.set_from_folder("p", folder([], files={"chat": {"eval": "../secret.jsonl"}}))
