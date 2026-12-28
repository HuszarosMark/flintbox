"""The agent's loop, its tools and its context: regressions."""
import json
import pytest
from flintbox import config, store
from flintbox.agent import Agent
from flintbox.tools import ToolContext, ToolError, fs


@pytest.fixture
def cfg(monkeypatch):
    c = json.loads(json.dumps(config.load()))
    monkeypatch.setattr(config, "load", lambda *a, **k: c)
    c["providers"] = [{"id": "t", "name": "T", "base_url": "http://127.0.0.1:1/v1", "api_key": "", "models": ["m"],
                       "context_length": 32768}]
    c["active"] = {"provider": "t", "model": "m"}
    return c


@pytest.fixture
def make(cfg, workspace):
    """make(context, **meta) -> (agent, ctx, events)"""
    def go(context=32768, **meta):
        cfg["providers"][0]["context_length"] = context
        s = store.create_session(str(workspace), "t", meta={"permission_mode": "yolo", **meta})
        events = []

        async def emit(ev):
            events.append(ev)
        a = Agent(s["id"], emit, workspace=str(workspace))
        return a, ToolContext(s["id"], workspace, 1, emit, a, extra={"changed": set()}), events
    return go


def test_edit_keeps_the_letters_of_a_file_that_is_not_utf8(ctx, workspace, run):
    """edit_file and other encodings"""
    f = workspace / "régi.txt"
    before = "első sor: árvíztűrő\nmásodik\n".encode("cp1250")
    f.write_bytes(before)
    try:
        run(fs.edit_file(ctx, "régi.txt", "sor", "SOR"))
    except ToolError:
        pass  # refusing is fine too
    assert f.read_bytes() in (before, before.replace(b"sor", b"SOR"))


def test_edit_keeps_windows_line_ends(ctx, workspace, run):
    """edit_file and CRLF"""
    f = workspace / "a.bat"
    f.write_bytes(b"@echo off\r\necho one\r\necho two\r\n")
    run(fs.edit_file(ctx, "a.bat", "echo one", "echo 1"))
    assert f.read_bytes() == b"@echo off\r\necho 1\r\necho two\r\n"
