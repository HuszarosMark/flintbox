"""`python -m flintbox --check-plugin DIR` (docs/plugins.md)."""
from __future__ import annotations

import json
import subprocess
import sys

from flintbox import plugins


def make(root, skill="---\nname: report\ndescription: Writes a weekly report\n---\nCollect the week's commits.\n"):
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "weekly"}))
    (root / "skills" / "report").mkdir(parents=True)
    (root / "skills" / "report" / "SKILL.md").write_text(skill)
    (root / "commands").mkdir()
    (root / "commands" / "standup.md").write_text("---\ndescription: Standup notes\n---\nList what changed: $ARGUMENTS\n")
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"notes": {"command": "${CLAUDE_PLUGIN_ROOT}/server.exe"}}}))
    return root


def test_a_good_plugin(tmp_path):
    found, problems = plugins.check(make(tmp_path / "p"))
    assert problems == []
    assert [s["name"] for s in found["skills"]] == ["report"] and found["mcp"] == ["notes"]
    assert [c["name"] for c in found["commands"]] == ["standup"]


def test_the_problems_are_named(tmp_path):
    root = make(tmp_path / "p", skill="Collect the commits.\n")
    (root / "skills" / "empty").mkdir()
    (root / ".claude-plugin" / "plugin.json").write_text('{"name": "../evil"}')
    (root / ".mcp.json").write_text('{"mcpServers": {"web": {"type": "http", "url": "ftp://x"}, "bad": {"type": "pipe"}}}')
    (root / "agents").mkdir()
    (root / "agents" / "helper.md").write_text("")
    _, problems = plugins.check(root)
    text = "\n".join(problems)
    for words in ("skills/report/SKILL.md: no front matter", "skills/empty: no SKILL.md", "not a plain folder name",
                  "MCP server web: no http(s)", "unknown type 'pipe'", "agents/helper.md: no description"):
        assert words in text, words


def test_an_empty_folder_says_so(tmp_path):
    assert "nothing Flintbox can use" in plugins.check(tmp_path)[1][0]


def test_the_command(tmp_path):
    good = subprocess.run([sys.executable, "-m", "flintbox", "--check-plugin", str(make(tmp_path / "p"))],
                          capture_output=True, text=True, timeout=60)
    assert good.returncode == 0 and "no problems" in good.stdout and "skills: report" in good.stdout
    bad = subprocess.run([sys.executable, "-m", "flintbox", "--check-plugin", str(tmp_path / "none")],
                         capture_output=True, text=True, timeout=60)
    assert bad.returncode == 1 and "not a folder" in bad.stdout
