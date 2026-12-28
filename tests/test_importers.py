"""Taking over MCP servers and settings files of other programs."""
import pytest

from flintbox import importers, mcp_notes, plugins


def test_files_with_comments_are_read(tmp_path):
    f = tmp_path / "mcp.json"
    f.write_text('{\n // my servers\n "servers": {"a": {"url": "https://x.example/mcp" /* the "main" one */, "args": ["a//b", ",]"],},\n},}', encoding="utf-8")
    assert importers._read(f) == {"servers": {"a": {"url": "https://x.example/mcp", "args": ["a//b", ",]"]}}}


def test_a_damaged_file_is_named_and_a_missing_one_is_empty(tmp_path):
    f = tmp_path / "mcp.json"
    assert importers._read(f) == {}
    f.write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match="mcp.json is not valid JSON"):
        importers._read(f)


def test_a_long_description_in_one_paragraph_is_cut_at_a_word():
    text = "Tool title\n" + "word " * 3000
    short, whole = mcp_notes.describe("t", "mcp__x__t", text)
    assert whole == text and short.count("word") > 50


def test_placeholders_of_a_command(monkeypatch):
    monkeypatch.setattr(plugins, "commands", lambda: {"c": {"name": "c", "kind": "command", "body": "$1|$10|$11|$ARGUMENTS"}})
    assert plugins.expand_slash("/c $2 b c d e f g h i j").startswith("$2|j||$2 b c d e f g h i j")


def test_a_front_matter_after_a_byte_order_mark(tmp_path):
    f = tmp_path / "SKILL.md"
    f.write_text("---\nname: a\ndescription: d\n---\nx", encoding="utf-8-sig")
    assert plugins._fm(plugins._read(f))[0] == {"name": "a", "description": "d"}


def test_values_the_user_has_to_give(monkeypatch):
    """Two parts of one header are two settings; a required argument without a value is one."""
    _, spec, needed = plugins.registry_to_spec({"name": "io.example/docs", "remotes": [{"type": "sse", "url": "https://e.com", "headers": [
        {"name": "Authorization", "value": "Basic {user}:{password}"}]}]})
    assert len(needed) == 2 and spec["headers"]["Authorization"].count("${") == 2
    _, spec, needed = plugins.registry_to_spec({"name": "io.example/db", "packages": [{"registryType": "pypi", "identifier": "db", "packageArguments": [
        {"type": "named", "name": "--host", "isRequired": True}, {"type": "named", "name": "--port"}]}]})
    assert spec["args"][:2] == ["db", "--host"] and len(spec["args"]) == 3 and spec["args"][2] == "${" + needed[0] + "}"
