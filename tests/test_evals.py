"""evals: the reference-based scores used to compare a base model with its fine-tuned versions."""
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
