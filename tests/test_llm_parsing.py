"""llm: tool calls that models write into plain text (Hermes / Qwen style)."""
import json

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
