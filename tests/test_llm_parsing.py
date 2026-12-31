"""llm: tool calls that models write into plain text (Hermes / Qwen style)."""
import json

import pytest

from flintbox import llm


def test_tool_call_in_text_is_extracted():
    text, calls = llm.parse_text_tool_calls(
        'Sure <tool_call>{"name": "read_file", "arguments": {"path": "a.txt"}}</tool_call> done')
    assert text.strip().startswith("Sure") and "tool_call" not in text
    assert len(calls) == 1
    fn = calls[0]["function"]
    assert fn["name"] == "read_file"
    assert json.loads(fn["arguments"]) == {"path": "a.txt"}
    assert calls[0]["type"] == "function" and calls[0]["id"]


def test_several_tool_calls():
    text = ('<tool_call>{"name": "a", "arguments": {}}</tool_call>'
            '<tool_call>{"name": "b", "arguments": {"x": 1}}</tool_call>')
    _, calls = llm.parse_text_tool_calls(text)
    assert [c["function"]["name"] for c in calls] == ["a", "b"]


def test_plain_text_has_no_calls():
    text, calls = llm.parse_text_tool_calls("Just an answer.")
    assert calls == [] and text == "Just an answer."


def test_arguments_get_the_type_the_tool_asks_for():
    from flintbox.tools import fit_args
    kinds = {"properties": {"text": {"type": "string"}, "n": {"type": "integer"}, "on": {"type": "boolean"}, "list": {"type": "array"}}}
    got = fit_args(kinds, {"text": {"a": 1}, "n": "42", "on": "True", "list": "one", "other": 5})
    assert got == {"text": '{\n  "a": 1\n}', "n": 42, "on": True, "list": ["one"], "other": 5}
    same = {"text": "42", "n": "many", "on": False, "list": [1]}
    assert fit_args(kinds, same) == same


def test_text_tool_calls_keep_the_first_indentation():
    _, calls = llm.parse_text_tool_calls("<function=edit_file><parameter=old_text>\n    x = 1\n</parameter></function>")
    assert json.loads(calls[0]["function"]["arguments"]) == {"old_text": "    x = 1"}


CALL = '<tool_call>\n{"name": "write_file", "arguments": {"path": "a.txt", "content": "x"}}\n</tool_call>'
XML = "<function=write_file>\n<parameter=path>\na.txt\n</parameter>\n</function>"


@pytest.mark.parametrize("call", [CALL, XML, f"<tool_call>\n{XML}\n</tool_call>"])
@pytest.mark.parametrize("around", ["Like this:\n\n```\n{}\n```", "Like this:\n```xml\n{}\n```\nThe server reads it.", "~~~\n{}\n~~~\nis a call.", "It is written `{}` in the text.",
                                    "First:\n```py\nprint(1)\n```\nThen:\n```\n{}\n```"])
def test_a_call_shown_as_an_example_is_not_a_call(call, around):
    """Somebody asks how models write tool calls: the example once ran, and was missing from the answer."""
    text = around.format(call)
    assert llm.parse_text_tool_calls(text) == (text, [])


@pytest.mark.parametrize("call", [CALL, XML, f"<tool_call>\n{XML}\n</tool_call>"])
@pytest.mark.parametrize("around", ["{}", "I write the file now.\n{}", "```\n{}\n```", "```xml\n{}\n```\n", "`{}`", "The code was:\n```py\nprint(1)\n```\nNow I change it.\n{}"])
def test_a_call_that_is_meant_still_runs(call, around):
    text, calls = llm.parse_text_tool_calls(around.format(call))
    assert [c["function"]["name"] for c in calls] == ["write_file"] and "a.txt" in calls[0]["function"]["arguments"]
    assert "write_file" not in text


def test_code_blocks_inside_a_call_do_not_hide_the_next_one():
    """A README with an odd number of fences, written by the first call."""
    first = '<tool_call>{"name": "write_file", "arguments": {"path": "README.md", "content": "Run:\\n```\\nmake"}}</tool_call>'
    raw = "<function=write_file><parameter=content>\nRun:\n```\nmake\n</parameter></function>"
    for one in (first, raw):
        _, calls = llm.parse_text_tool_calls(f"Two files.\n{one}\n{one}")
        assert len(calls) == 2


def test_an_example_and_a_call_in_one_answer():
    text, calls = llm.parse_text_tool_calls(f"A call looks like this:\n```\n{CALL}\n```\nI do it now.\n" + CALL.replace("a.txt", "real.txt"))
    assert [json.loads(c["function"]["arguments"])["path"] for c in calls] == ["real.txt"]
    assert "a.txt" in text and "real.txt" not in text
