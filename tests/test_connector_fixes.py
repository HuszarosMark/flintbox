"""Flintbox Serve, connectors and plugins: regressions."""
# ruff: noqa: F811
import asyncio
import copy
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import httpx
import pytest
from fastapi import HTTPException
from flintbox import apps, config, mcp_manager, serve, server, share
FAKE = Path(config.__file__).resolve().parent.parent / "tests" / "fake_mcp_server.py"
KEY = "fb-shared-key-0123456789"


@pytest.fixture(autouse=True)
def restore():
    before = copy.deepcopy(config.load())
    yield
    config.save(before)


def setup(**changes):
    c = config.load()
    c.update(copy.deepcopy(changes))
    config.save(c)


@pytest.fixture
def manager(monkeypatch):
    """The server's MCPManager, a new one; connectors and plugins are empty."""
    setup(mcpServers={}, plugins={}, secrets={})
    m = mcp_manager.MCPManager()
    monkeypatch.setattr(server, "MANAGER", m)
    monkeypatch.setattr(apps, "APP", "core")
    return m


async def settle():
    """Wait for the tasks that the endpoints started."""
    for _ in range(3):
        await asyncio.sleep(0)
        todo = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and "sync" in str(t.get_coro())]
        if todo:
            await asyncio.wait(todo, timeout=20)


@pytest.fixture
def srv(monkeypatch, tmp_path):
    """This process is Flintbox Serve; `srv.up` says which model programs run and what they offer."""
    monkeypatch.setattr(apps, "APP", "serve")
    monkeypatch.setattr(serve, "DIR", tmp_path / "serve")
    monkeypatch.setattr(serve, "stay_awake", lambda want: None)
    setup(providers=[{"id": "a", "name": "One", "base_url": "http://127.0.0.1:1/v1", "models": []},
                     {"id": "b", "name": "Two", "base_url": "http://127.0.0.1:2/v1", "models": []}],
          active={"provider": "a", "model": "qwen"}, serve={},
          share={"enabled": True, "port": 7850, "key": KEY, "require_key": True, "providers": None})
    for d in (serve._rate, serve.LINES, serve.LIVE, serve._failed, share.CLIENTS, share._refused):
        d.clear()
    share._routes.update(t=0.0, v={})
    box = NS(up={"a": ["qwen"], "b": ["qwen"]}, asked=[])
    real = httpx.AsyncClient

    async def answer(r):
        pid = "a" if r.url.port == 1 else "b"
        if pid not in box.up:
            raise httpx.ConnectError("refused", request=r)
        if r.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in box.up[pid]]})
        box.asked.append(pid)
        return httpx.Response(200, json={"choices": [{"message": {"content": pid}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}})
    monkeypatch.setattr(share.httpx, "AsyncClient", lambda **kw: real(**kw) if "transport" in kw else
                        real(transport=httpx.MockTransport(answer)))
    yield box
    serve.close_db()
    share._routes.update(t=0.0, v={})


def test_one_malformed_connector_does_not_stop_the_others(manager, run):
    """Pasting `{"command": "uvx", "args": []}` without a name under Add manually must not break the connector list."""
    good = {"type": "stdio", "command": sys.executable, "args": [str(FAKE)], "enabled": True}

    async def go():
        page = await server.get_config()
        page["mcpServers"] = {"command": "uvx", "args": ["mcp-server-time"], "good": good}  # what the page sends then
        try:
            await server.put_config(page)
        except HTTPException:
            return  # refused with a message: fine too
        await settle()
        try:
            names = {s["name"]: s["status"] for s in manager.status()}
        except Exception as e:  # noqa: BLE001
            names = f"{type(e).__name__}: {e}"
        await manager.shutdown()
        assert isinstance(names, dict) and names.get("good") == "connected", names
    run(go())
