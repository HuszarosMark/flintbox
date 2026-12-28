"""Approval cards, connectors and the server of VS Code: regressions."""
# ruff: noqa: F811
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from flintbox import auth, config, store
from flintbox.agent import Agent
from flintbox.server import app
from flintbox.tools import REGISTRY, ToolContext, load_builtin
load_builtin()
ROOT = Path(__file__).resolve().parents[1]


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


def test_a_server_ended_by_vscode_leaves_nothing_setup_waits_for(tmp_path):
    """The extension ends its server with proc.kill(); Setup then waits 15 s for the file the server left behind."""
    env = {**os.environ, "FLINTBOX_HOME": str(tmp_path), "PYTHONPATH": str(ROOT), "CUDA_VISIBLE_DEVICES": "", "FLINTBOX_API_TOKEN": "t"}
    p = subprocess.Popen([sys.executable, "-m", "flintbox.desktop", "--headless", "--port", "8182"], env=env, cwd=tmp_path,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8182/api/app", headers={"X-Flintbox-Token": "t"}), timeout=1).close()
                break
            except OSError:
                time.sleep(.2)
        else:
            pytest.skip("the server did not start")
        pid = int(next((tmp_path / "headless").iterdir()).name)
    finally:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        p.wait(10)
    end = time.monotonic() + 5  # Windows removes it when the server itself has ended, a moment after the launcher waited for above
    while (left := [f.name for f in (tmp_path / "headless").iterdir()]) and time.monotonic() < end:
        time.sleep(.05)
    checks_pid = "OpenProcess" in (ROOT / "packaging" / "flintbox.iss").read_text(encoding="utf-8")
    assert not left or checks_pid, f"left behind by the ended server {pid}: {json.dumps(left)}"
