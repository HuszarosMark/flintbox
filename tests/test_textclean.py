"""textclean: the cleaning rules used for training data (LLM Builder data preparation)."""
from flintbox import textclean


def test_normalize_unifies_line_endings_and_drops_control_characters():
    assert textclean.normalize("a\r\nb\rc\x07d") == "a\nb\ncd"


def test_normalize_composes_accents():
    assert textclean.normalize("e\u0301") == "\u00e9"


def test_unwrap_joins_hard_wrapped_sentences_but_keeps_lists_and_headings():
    text = ("This is a long line that was wrapped in the middle of the sentence and keeps\ngoing here.\n"
            "- item\n# Head")
    out = textclean.unwrap(text)
    assert "keeps going here." in out
    assert "\n- item\n# Head" in out


def test_strip_furniture_removes_navigation_lines_only():
    out = textclean.strip_furniture("Home | News | Contact\nHome schooling is popular in many countries today.")
    assert out == "Home schooling is popular in many countries today."


def test_quality_rejects_short_documents():
    assert textclean.quality("too short") != ""


def test_clean_keeps_a_normal_document():
    text, reason = textclean.clean("Hello world. This is a perfectly ordinary sentence. " * 20)
    assert reason == ""
    assert text.startswith("Hello world.")


def test_est_tokens_is_about_four_characters_per_token():
    assert textclean.est_tokens(400) == 100
