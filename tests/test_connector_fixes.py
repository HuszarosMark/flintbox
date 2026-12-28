"""Flintbox Serve, connectors and plugins: regressions."""
# ruff: noqa: F811
import asyncio
import contextlib
import copy
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import httpx
import pytest
from fastapi import HTTPException
from flintbox import apps, config, desktop, mcp_manager, plugins, serve, server, share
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


def test_a_connector_switched_off_right_after_a_change_does_not_run_on(manager, run, tmp_path):
    """When a connector is changed and switched off in quick succession, none of its programs may keep running."""
    pids = tmp_path / "pids"
    script = tmp_path / "s.py"
    script.write_text(f"import os, runpy, sys\nopen({str(pids)!r}, 'a').write(f'{{os.getpid()}}\\n')\n"
                      f"sys.argv = ['x']\nrunpy.run_path({str(FAKE)!r}, run_name='__main__')\n", encoding="utf-8")

    def spec(arg, on=True):
        return {"x": {"type": "stdio", "command": sys.executable, "args": [str(script), arg], "enabled": on}}

    async def go():
        setup(mcpServers=spec("one"))
        await manager.sync()
        assert manager.servers["x"].status == "connected", manager.servers["x"].error
        setup(mcpServers=spec("two"))
        first = asyncio.create_task(manager.sync())  # as PUT /api/config does; it waits for the old program to end
        await asyncio.sleep(0)
        setup(mcpServers=spec("two", on=False))
        second = asyncio.create_task(manager.sync())
        await asyncio.gather(first, second)
        await asyncio.sleep(0.5)
        await manager.shutdown()
        await asyncio.sleep(0.5)
        return [int(p) for p in pids.read_text().split()]

    alive = []
    stop = []

    async def outer():
        # the loop's end would close the pipes, so look before it
        nonlocal alive
        all_pids = await go()
        alive = [p for p in all_pids if desktop._pid_alive(p)]
        stop.extend(alive)
    try:
        run(outer())
        assert not alive, f"{len(alive)} program(s) of a connector that is switched off still run, also after the end"
    finally:
        for p in stop:
            with contextlib.suppress(OSError):
                os.kill(p, 9)


def test_a_failed_plugin_update_leaves_the_installed_connectors_running(manager, run, monkeypatch, tmp_path):
    """When the update of a plugin fails, the installed version goes on, with its MCP servers."""
    root = tmp_path / "demo"
    root.mkdir()
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"s": {"command": sys.executable, "args": [str(FAKE)]}}}), encoding="utf-8")
    setup(plugins={"demo": {"id": "m/demo", "enabled": True, "path": str(root)}})

    def offline(pid):
        raise RuntimeError("git clone failed: could not resolve host")
    monkeypatch.setattr(plugins, "install", offline)

    async def go():
        await manager.sync()
        assert manager.servers["demo:s"].status == "connected"
        with pytest.raises(HTTPException):
            await server.plugin_install({"id": "m/demo"})
        await settle()
        now = {s["name"]: s["status"] for s in manager.status()}
        await manager.shutdown()
        assert now == {"demo:s": "connected"}, f"after the failed update: {now}"
    run(go())


def test_a_connector_starts_when_its_missing_key_is_entered(manager, run):
    """Saving the key that a connector waits for connects it."""
    setup(mcpServers={"x": {"type": "stdio", "command": sys.executable, "args": [str(FAKE)], "env": {"K": "${G3_KEY}"}, "enabled": True}})

    async def go():
        await manager.sync()
        assert manager.servers["x"].status == "needs_config"
        page = await server.get_config()
        page.setdefault("secrets", {})["G3_KEY"] = "synthetic"
        await server.put_config(page)  # Settings > Keys and web > Save
        await settle()
        await manager.revive()  # before the next message
        got = manager.servers["x"].status, manager.servers["x"].error
        await manager.shutdown()
        assert got[0] == "connected", got
    run(go())


def test_adding_a_connector_does_not_replace_another_makers(manager, run, monkeypatch):
    """Two registry entries of different makers that end in the same word are two connectors."""
    async def nothing():
        return None
    monkeypatch.setattr(manager, "sync", nothing)

    async def go():
        for maker in ("one", "two"):
            await server.registry_add({"name": f"com.{maker}/mcp", "remotes": [{"type": "streamable-http", "url": f"https://mcp.{maker}.example/mcp"}]})
        urls = {s.get("url") for s in config.load()["mcpServers"].values()}
        assert urls == {"https://mcp.one.example/mcp", "https://mcp.two.example/mcp"}, urls
    run(go())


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
