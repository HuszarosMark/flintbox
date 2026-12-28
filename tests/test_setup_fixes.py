"""Approval cards, connectors and the server of VS Code: regressions."""
# ruff: noqa: F811
import pytest
from fastapi.testclient import TestClient
from flintbox import auth, config, store
from flintbox.agent import Agent
from flintbox.server import app
from flintbox.tools import REGISTRY, ToolContext, load_builtin
load_builtin()


def test_one_wrong_connector_entry_does_not_break_the_connector_list():
    """What the page saves for `{"command": "uvx", "args": [...]}` (the name left out) must not break all connectors."""
    before = config.load()["mcpServers"]
    c = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers(), raise_server_exceptions=False)
    cfg = c.get("/api/config").json()
    cfg["mcpServers"] = {"good": {"type": "http", "url": "http://127.0.0.1:9/mcp", "enabled": False},
                         "command": "uvx", "args": ["mcp-server-time"]}  # as extensions.js builds it
    try:
        c.put("/api/config", json=cfg)
        r = c.get("/api/mcp")
        assert r.status_code == 200, f"/api/mcp: {r.status_code} {r.text}"
    finally:
        now = config.load()
        now["mcpServers"] = before
        config.save(now)


@pytest.mark.parametrize("command", ["Remove-Item -Recurse -Force C:/somewhere-else", "git push --force"])
def test_a_risky_command_says_so_in_ask_mode_and_offers_no_always(run, workspace, command):
    """The card hides "Always" when the question has a reason: a risky command needs one in Ask mode too."""
    s = store.create_session(str(workspace), "t")
    store.update_session(s["id"], meta={"permission_mode": "ask"})
    asked = []

    async def emit(ev):
        if ev["type"] == "approval":
            asked.append(ev)
            a.resolve(ev["id"], "deny")
    a = Agent(s["id"], emit, workspace=str(workspace))
    run(a.permit(REGISTRY["run_command"], {"command": command}, ToolContext(s["id"], workspace, 1, emit, a)))
    assert asked[0]["reason"] or asked[0]["guard"], "the card gets no reason, so it shows 'Always, in this conversation'"
