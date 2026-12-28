"""Settings, routes, organization rules and the audit log: regressions."""
# ruff: noqa: F811
from __future__ import annotations
import json
import pytest
from starlette.testclient import TestClient
from flintbox import audit, auth, config, server
CONN = {"id": "a", "name": "A", "base_url": "http://127.0.0.1:9/v1", "api_key": "", "models": ["m1", "m2"], "context_length": 8192}


def settings(**more):
    """The settings file as it is on the disk now; every test starts with its own."""
    config._config, config._mtime = None, ()
    config._pages.clear()
    config.CONFIG_PATH.write_text(json.dumps({"providers": [CONN], "active": {"provider": "a", "model": "m1"}, "mcpServers": {}, **more}), "utf-8")


@pytest.fixture
def client():
    settings()
    # an error in a route is an answer 500 here, as it is for a page
    yield TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers(), raise_server_exceptions=False)
    settings()


def lines() -> list[dict]:
    return [json.loads(x) for f in (config.LOGS_DIR / "audit").glob("*.jsonl") for x in f.read_text("utf-8").splitlines()]


def test_a_command_with_half_an_emoji_is_in_the_audit_log(client):
    r"""Whatever the arguments contain, also "\ud83d" alone, a tool call that ran is in the audit log."""
    audit.log("tool", tool="run_command", args={"command": "echo b4-marker # \ud83d"})
    assert any("b4-marker" in str(x.get("args")) for x in lines()), "the command left no entry"
