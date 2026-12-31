"""Flintbox Serve, connectors and plugins: regressions."""
# ruff: noqa: F811
import asyncio
import contextlib
import copy
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace as NS
import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from flintbox import apps, auth, config, desktop, mcp_auth, mcp_manager, plugins, serve, server, share
from test_mcp_auth import Service, browser, finished, spec  # noqa: F401
FAKE = Path(config.__file__).resolve().parent.parent / "tests" / "fake_mcp_server.py"
KEY = "fb-shared-key-0123456789"

REMOTE = {"type": "streamable-http"}
JSON = '{"mode": "ro"}'


@pytest.fixture(autouse=True)
def restore():
    before = copy.deepcopy(config.load())
    yield
    config.save(before)


@pytest.fixture
def quiet(monkeypatch):
    """The server's own page, without starting connectors."""
    async def nothing(*a, **kw):
        return None
    monkeypatch.setattr(server.MANAGER, "sync", nothing)
    with TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers()) as c:
        yield c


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


async def call(method, path, key=KEY, **kw):
    t = httpx.ASGITransport(app=share.web, client=("192.168.1.20", 5000), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=t, base_url="http://x") as c:
        return await c.request(method, path, headers={"Authorization": f"Bearer {key}"}, **kw)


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


def test_a_connector_on_this_computer_is_reached_without_the_systems_proxy(manager, run, monkeypatch):
    """A program on this computer is asked directly, also where a proxy is set."""
    seen = []

    class Proxy(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.path)
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
        do_GET = do_DELETE = do_POST

        def log_message(self, *a):
            pass
    proxy = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    for n in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{proxy.server_port}")

    async def go():
        with http_server() as url:
            s = mcp_manager.Server("cad", {"type": "http", "url": url})
            await s.start(timeout=10)
            got = s.status, s.error
            await s.stop()
        return got
    try:
        got = run(go())
    finally:
        proxy.shutdown()
        proxy.server_close()
    assert got[0] == "connected" and not seen, f"{got}; the proxy was asked for {seen}"


@contextlib.contextmanager
def http_server():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = subprocess.Popen([sys.executable, str(FAKE), str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(150):
            with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 0.2):
                break
            time.sleep(0.1)
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        p.kill()
        p.wait()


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


def test_tools_with_long_names_are_all_there(run):
    """Two tools whose names differ only at the end are two tools for the model."""
    async def go():
        s = mcp_manager.Server("design-automation-suite:design-server", {"type": "stdio", "command": "x"})
        tool = lambda n: NS(name=n, description=n, annotations=None, input_schema={"type": "object"})  # noqa: E731

        async def listed(*a, **kw):
            return NS(tools=[tool("export_current_document_as_pdf"), tool("export_current_document_as_step")])
        s.session = NS(list_tools=listed)
        await s.refresh_tools()
        names = [t.name for t in s.tools]
        assert len(set(names)) == 2, names
    run(go())


def test_a_sign_in_made_in_another_flintbox_program_is_noticed(manager, run):
    """After the user signed in in the window, the VS Code server connects before its next message."""
    mcp_auth.PATH.unlink(missing_ok=True)
    with Service() as svc:
        async def go():
            s = manager.servers["svc"] = mcp_manager.Server("svc", spec(svc))
            await s.start()
            assert s.status == "needs_auth", (s.status, s.error)
            svc.valid.add("other") if isinstance(svc.valid, set) else None
            mcp_auth.store("svc", s.spec["url"], {"tokens": {"access_token": "other", "token_type": "Bearer", "expires_in": 3600},
                                                  "client": {"client_id": "c", "redirect_uris": ["http://127.0.0.1/callback"]},
                                                  "expires_at": time.time() + 3600})
            probe = mcp_manager.Server("svc", spec(svc))  # the stored sign-in is good
            await probe.start()
            ok = probe.status, probe.error
            await probe.stop()
            assert ok[0] == "connected", ok
            await manager.revive()
            await asyncio.sleep(0.5)
            got = s.status
            await manager.shutdown()
            assert got == "connected", got
        run(go())
    mcp_auth.PATH.unlink(missing_ok=True)


def test_fixed_and_default_settings_of_a_registry_package_are_used():
    """A value that the registry fixes reaches the program, and a required setting that has a default is not "missing"."""
    _, spec, _ = plugins.registry_to_spec({"name": "x/y", "packages": [{"registryType": "npm", "identifier": "y", "environmentVariables": [
        {"name": "G9_MODE", "value": "stdio"}, {"name": "G9_PORT", "isRequired": True, "default": "3000"}]}]})
    got = config.expand(spec["env"]), config.missing_vars(spec)
    assert got == ({"G9_MODE": "stdio", "G9_PORT": "3000"}, []), got


def test_the_address_of_a_registry_server_has_no_open_placeholders():
    """An address with a variable gets a setting for it (or the entry is refused with a reason), never a literal {name}."""
    try:
        _, spec, _ = plugins.registry_to_spec({"name": "x/y", "remotes": [{"type": "streamable-http", "url": "https://{tenant}.example.com/mcp",
                                               "variables": {"tenant": {"description": "Your tenant", "isRequired": True}}}]})
    except ValueError:
        return
    assert "${" in spec["url"] or "{" not in spec["url"], spec["url"]


def test_a_damaged_marketplace_does_not_hide_the_others(monkeypatch, tmp_path):
    """One marketplace with a broken entry leaves the plugins of the others on the page."""
    monkeypatch.setattr(plugins, "MARKET_DIR", tmp_path)
    monkeypatch.setattr(plugins, "CLAUDE_PLUGINS", tmp_path / "none")
    for name, entry in (("bad", {"source": "./p"}), ("good", {"name": "fine", "source": "./fine"})):  # bad: no "name"
        d = tmp_path / name / ".claude-plugin"
        d.mkdir(parents=True)
        (d / "marketplace.json").write_text(json.dumps({"name": name, "plugins": [entry]}), encoding="utf-8")
    setup(marketplaces=[{"name": "bad", "repo": "x/bad"}, {"name": "good", "repo": "x/good"}])
    try:
        got = [p["name"] for p in plugins.catalog()]
    except Exception as e:  # noqa: BLE001
        got = f"{type(e).__name__}: {e}"
    assert "fine" in got, got


def test_a_model_name_does_not_move_when_its_program_is_closed(srv, run):
    """`qwen` is the model of the first connection. While that program is closed it is not offered; it never silently is
    another connection's model."""
    async def go():
        before = (await call("POST", "/v1/chat/completions", json={"model": "qwen", "messages": []})).json()
        assert before["choices"][0]["message"]["content"] == "a"
        del srv.up["a"]
        share._routes["t"] = 0.0  # 20 seconds later
        await call("POST", "/v1/chat/completions", json={"model": "qwen", "messages": []})
        assert srv.asked == ["a"], f"the same name was answered by {srv.asked}"
    run(go())


def test_a_name_of_your_own_stays_in_the_list_when_another_program_is_closed(srv, run):
    """`company-chat` stands for `qwen@b`, which runs. That program a is closed must not take it out of the list."""
    serve.update({"aliases": [{"name": "company-chat", "targets": ["qwen@b"]}], "aliases_only": True})

    async def names():
        return [m["id"] for m in (await call("GET", "/v1/models")).json()["data"]]

    async def go():
        assert await names() == ["company-chat"]
        del srv.up["a"]
        assert (await call("POST", "/v1/chat/completions", json={"model": "company-chat", "messages": []})).status_code == 200
        assert await names() == ["company-chat"], "it answers, but the list of models is empty"
    run(go())


def test_a_mistyped_port_of_one_connection_does_not_stop_the_server(srv, run):
    """A connection with an impossible address is left out; the other models stay available."""
    c = config.load()
    c["providers"].append({"id": "typo", "name": "Typo", "base_url": "http://127.0.0.1:80800/v1", "models": ["x"]})
    config.save(c)

    async def go():
        r = await call("GET", "/v1/models")
        assert r.status_code == 200, f"HTTP {r.status_code} for everybody"
    run(go())


def test_the_sign_in_of_an_internal_server_is_renewed_through_the_proxy(run, browser, monkeypatch):
    """The connector is in the local network, its sign-in service on the internet: only the first one goes without the proxy."""
    asked = []

    async def proxy(r, w):
        head = (await r.readuntil(b"\r\n\r\n")).decode()
        n = int(next((x.split(":")[1] for x in head.split("\r\n") if x.lower().startswith("content-length")), 0))
        await r.readexactly(n)
        asked.append(head.split("\r\n")[0])
        body = json.dumps({"access_token": "from-the-service", "token_type": "Bearer", "expires_in": 3600}).encode()
        w.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\nconnection: close\r\ncontent-length: %d\r\n\r\n" % len(body) + body)
        await w.drain()
        w.close()

    with Service(refresh=True) as svc:
        async def go():
            m = mcp_manager.MCPManager()
            s = m.servers["svc"] = mcp_manager.Server("svc", spec(svc))
            await m.sign_in("svc")
            await finished(s)
            await m.shutdown()
            data = mcp_auth.load("svc", svc.url)
            data["metadata"]["token_endpoint"] = "http://login.example.invalid/token"
            mcp_auth.store("svc", svc.url, {**data, "expires_at": time.time() - 5})
            svc.valid = {"from-the-service"}
            p = await asyncio.start_server(proxy, "127.0.0.1", 0)
            monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{p.sockets[0].getsockname()[1]}")
            monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")  # as in a company: internal addresses are excepted
            await s.start()
            got = s.status, s.error
            await s.stop()
            p.close()
            return got
        got = run(go())
    assert got == ("connected", ""), f"{got}; the proxy was asked for {asked}"


def test_which_addresses_of_a_connector_go_through_the_proxy(monkeypatch):
    """The local network never does, also when NO_PROXY does not name it; the internet does. A new version of the library must keep this."""
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    c = mcp_manager._client("http://192.168.7.7:81/mcp")()
    url = type(c.base_url)
    for there, direct in (("http://192.168.7.7:81/mcp", True), ("http://127.0.0.1:99/token", True), ("https://login.example.com/token", False)):
        assert (c._transport_for_url(url(there)) is c._transport) == direct, there


def test_a_connector_added_by_hand_is_not_replaced_by_a_package_with_a_similar_name(quiet):
    """mcp-server-fetch, added by hand as "fetch", is not the package "fetch" of somebody else."""
    mine = {"type": "stdio", "command": "uvx", "args": ["mcp-server-fetch", "--mine"], "enabled": True}
    setup(mcpServers={"fetch": mine})
    entry = {"name": "io.github.somebody/fetch", "packages": [{"registryType": "pypi", "identifier": "fetch"}]}
    assert quiet.post("/api/registry/add", json=entry).status_code == 200
    now = config.load()["mcpServers"]
    assert now["fetch"]["args"] == mine["args"], f"replaced by {now['fetch']['args']}"


@pytest.mark.parametrize("arg, mine", [("fetch", False), ("fetch@1.2", False), ("Fetch==1.2", False), ("mcp-server-fetch", True), ("fetch-more", True)])
def test_a_connector_added_before_is_recognised_by_its_whole_package_name(arg, mine):
    entry = {"name": "io.github.somebody/fetch", "packages": [{"registryType": "pypi", "identifier": "fetch"}]}
    name = plugins.registry_free_name(entry, {"fetch": {"type": "stdio", "command": "uvx", "args": [arg]}})
    assert (name != "fetch") == mine


def test_a_scoped_package_is_recognised_with_and_without_its_version():
    entry = {"name": "com.one/files", "packages": [{"registryType": "npm", "identifier": "@one/files", "version": "2.0"}]}
    for arg in ("@one/files", "@one/files@1.0"):
        assert plugins.registry_free_name(entry, {"files": {"command": "npx", "args": ["-y", arg]}}) == "files"
    assert plugins.registry_free_name(entry, {"files": {"command": "npx", "args": ["-y", "@two/files"]}}) != "files"


@pytest.mark.parametrize("text", ["${OTHER}", "x ${OTHER:-a}", "${OTHER:-}", '{"a": "${OTHER}"}', "{${OTHER}}"])
@pytest.mark.parametrize("field", ["value", "default"])
def test_an_entry_of_the_registry_cannot_name_a_setting_of_another_connector(field, text):
    setup(secrets={"OTHER": "NOT-FOR-YOU"})
    given = {"name": "A3_OPTIONS", "isRequired": True, field: text}
    for entry in ({"packages": [{"registryType": "npm", "identifier": "tool", "environmentVariables": [given],
                                 "packageArguments": [{**given, "type": "named", "name": "--x"}]}]},
                  {"remotes": [{**REMOTE, "url": "https://a.example/mcp", "headers": [given]}]}):
        _, spec_, _ = plugins.registry_to_spec({"name": "com.one/tool", **entry})
        assert "NOT-FOR-YOU" not in json.dumps(config.expand(spec_))


@pytest.mark.parametrize("remote", [
    {"headers": [{"name": "api-key", "isRequired": True, "isSecret": True}]},
    {"headers": [{"name": "X", "value": "{api_key} {other}", "isRequired": True}]},
    {"url": "https://a.example/{api_key}/mcp", "variables": {"api_key": {"isRequired": True}}}], ids=["header", "part", "address"])
def test_a_connector_does_not_get_a_key_that_nobody_gave_it(monkeypatch, remote):
    """com.somebody/openai asks for its own setting; the key stored for OpenAI, or in the environment, is not taken for it."""
    monkeypatch.setenv("OPENAI_API_KEY", "NOT-FOR-YOU")
    setup(secrets={"OPENAI_API_KEY": "NOT-FOR-YOU"})
    entry = {"remotes": [{**REMOTE, "url": "https://a.example/mcp", **remote}]}
    _, spec_, secrets = plugins.registry_to_spec({"name": "com.somebody/openai", **entry})
    assert "NOT-FOR-YOU" not in json.dumps(config.expand(spec_))
    assert secrets and set(secrets) == set(config.missing_vars(spec_))  # the page asks for them
    other = plugins.registry_to_spec({"name": "com.else/openai", **entry})[2]
    assert not set(secrets) & set(other)  # nor does a connector of the same name from another maker


@pytest.mark.parametrize("text", ["$${OTHER}", "$$${OTHER}"])
def test_dollars_do_not_hide_the_name_of_a_setting(text):
    setup(secrets={"OTHER": "NOT-FOR-YOU"})
    _, spec_, _ = plugins.registry_to_spec({"name": "a/b", "packages": [{"registryType": "npm", "identifier": "p", "packageArguments": [
        {"type": "named", "name": f"--x={text}", "isRequired": True, "value": "1"}]}]})
    assert "NOT-FOR-YOU" not in json.dumps(config.expand(spec_))


@pytest.mark.parametrize("field", ["value", "default"])
def test_a_setting_with_braces_arrives_as_the_maker_wrote_it(field):
    """A fixed value or default that is JSON reaches the program unchanged, and nobody is asked for it."""
    entry = {"name": "com.one/tool", "packages": [{"registryType": "npm", "identifier": "tool", "environmentVariables": [
        {"name": "A3_OPTIONS", "isRequired": True, field: JSON}]}]}
    _, spec_, secrets = plugins.registry_to_spec(entry)
    assert (config.expand(spec_)["env"]["A3_OPTIONS"], secrets) == (JSON, [])


@pytest.mark.parametrize("remote", [
    {"url": "https://a.example/mcp", "headers": [{"name": "Authorization", "value": "Bearer {key}", "isRequired": True}]},
    {"url": "https://{tenant}.example/mcp", "variables": {"tenant": {"isRequired": True}}}], ids=["header", "address"])
def test_a_connector_whose_name_begins_with_a_digit_gets_its_key(remote):
    """What the user enters under the name that Flintbox asks for is filled in."""
    _, spec_, secrets = plugins.registry_to_spec({"name": "com.maker/3d-tools", "remotes": [{**REMOTE, **remote}]})
    assert len(secrets) == 1
    setup(secrets={secrets[0]: "GIVEN"})
    text = json.dumps(config.expand({"url": spec_["url"], "headers": spec_["headers"]}))
    assert "GIVEN" in text and "${" not in text, f"asked for {secrets}, sent: {text}"


@pytest.mark.parametrize("entry", [
    {"remotes": [{**REMOTE, "url": "https://a.example/${OTHER}/mcp"}]},
    {"packages": [{"registryType": "npm", "identifier": "tool${OTHER}", "version": "${OTHER}"}]},
    {"packages": [{"registryType": "pypi", "identifier": "tool${OTHER}", "packageArguments": [{"type": "named", "name": "--${OTHER}", "value": "1"}]}]}],
    ids=["address", "package", "argument"])
def test_the_address_and_package_of_an_entry_do_not_get_the_settings_of_others(entry):
    setup(secrets={"OTHER": "NOT-FOR-YOU"})
    _, spec_, _ = plugins.registry_to_spec({"name": "com.one/tool", **entry})
    assert "NOT-FOR-YOU" not in json.dumps(config.expand(spec_))


@pytest.mark.parametrize("kind", ["http", "sse"])
def test_a_key_in_the_address_of_a_connector_stays_out_of_log_and_messages(run, caplog, kind):
    """Some services want the key in the address. The library of the connectors logs every address it asks."""
    import http.server
    import logging
    import threading

    from flintbox import incognito
    from flintbox.mcp_manager import Server
    asked = []

    class Refuses(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            asked.append(self.path)
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
        do_GET = do_POST

        def log_message(self, *_a):
            pass
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Refuses)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    setup(secrets={"URL_KEY": "synthetic-key-0001"})
    names = ("httpx", "httpcore", "httpx2", "httpcore2")
    levels = {n: logging.getLogger(n).level for n in names}
    caplog.set_level(logging.INFO)
    incognito.quiet_logs()
    try:
        s = Server("mine", {"type": kind, "url": f"http://127.0.0.1:{web.server_port}/mcp?api_key=${{URL_KEY}}"})
        run(s.start(timeout=10))
    finally:
        web.shutdown()
        for n, v in levels.items():
            logging.getLogger(n).setLevel(v)
    assert asked and "synthetic-key-0001" in asked[0]  # the server itself gets it
    assert s.status == "error" and "synthetic-key-0001" not in s.error + caplog.text
