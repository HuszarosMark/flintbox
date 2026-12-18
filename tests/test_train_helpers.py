"""train: dataset normalisation and naming helpers (no GPU, no training environment needed)."""
import pytest

from flintbox import train


@pytest.mark.parametrize("name, safe", [("My data set!", "My-data-set"), ("  ", "dataset"), ("a/b\\c", "a-b-c")])
def test_safe_file_names(name, safe):
    assert train._safe(name) == safe


def test_safe_names_are_capped():
    assert len(train._safe("x" * 200)) == 60


@pytest.mark.parametrize("name, slug", [("My Model:7B", "my-model:7b"), ("??", "flintbox-model")])
def test_ollama_model_names(name, slug):
    assert train._ollama_slug(name) == slug


CHAT = {"messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]}


@pytest.mark.parametrize("record", [
    {"instruction": "q", "output": "a"},
    {"prompt": "q", "completion": "a"},
    CHAT,
])
def test_common_dataset_formats_become_chat_messages(record):
    assert train._normalize(record) == CHAT


def test_unknown_records_are_skipped():
    assert train._normalize({"x": 1}) is None


def test_generated_question_answer_pairs_are_parsed_and_thinking_is_ignored():
    pairs = train._parse_pairs('<think>[{"question": "no"}]</think> Here: [{"question": "q1", "answer": "a1"}]')
    assert pairs == [{"q": "q1", "a": "a1"}]
