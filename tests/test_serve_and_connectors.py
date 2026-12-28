"""Flintbox Serve, plugins and MCP servers: regressions."""
import asyncio
import contextlib
import copy
import json
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS
import httpx
import pytest
from fastapi.testclient import TestClient
from flintbox import apps, auth, config, desktop, mcp_auth, mcp_manager, mcpb, plugins, serve, share
REPO_TESTS = Path(config.__file__).resolve().parent.parent / "tests"
KEY = "fb-shared-key-0123456789"


@pytest.fixture(autouse=True)
def restore():
    before = copy.deepcopy(config.load())
    yield
    config.save(before)


@pytest.fixture
def srv(monkeypatch, tmp_path):
    """This process is Flintbox Serve with two model programs; `srv.handle` answers for them."""
    monkeypatch.setattr(apps, "APP", "serve")
    monkeypatch.setattr(share, "HOST", "127.0.0.1")
    monkeypatch.setattr(serve, "DIR", tmp_path / "serve")
    monkeypatch.setattr(serve, "SELF_CERT", tmp_path / "serve" / "server.crt")
    monkeypatch.setattr(serve, "SELF_KEY", tmp_path / "serve" / "server.key")
    monkeypatch.setattr(serve, "stay_awake", lambda want: None)
    c = config.load()
    c["providers"] = [{"id": "a", "name": "One", "base_url": "http://127.0.0.1:1/v1", "models": ["m1"], "context_length": 8192},
                      {"id": "b", "name": "Two", "base_url": "http://127.0.0.1:2/v1", "models": ["m2"], "context_length": 4096}]
    c["active"] = {"provider": "a", "model": "m1"}
    c["share"] = {"enabled": True, "port": 7850, "key": KEY, "require_key": True, "providers": None}
    c.pop("serve", None)
    config.save(c)
    for d in (serve._rate, serve.LINES, serve.LIVE, serve._failed, share.CLIENTS, share._refused):
        d.clear()
    share._routes.update(t=0.0, v={})

    async def listed(p):
        return p["models"]
    monkeypatch.setattr(share, "_provider_models", listed)

    async def handle(r):
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}})
    box = NS(handle=handle)
    real = httpx.AsyncClient

    async def answer(r):
        return await box.handle(r)
    box.fake = lambda: monkeypatch.setattr(share.httpx, "AsyncClient", lambda **kw: real(**kw) if "transport" in kw else
                                           real(transport=httpx.MockTransport(answer)))
    yield box
    serve.close_db()
    serve.free_lock()
    share._routes.update(t=0.0, v={})


async def post(key=KEY, **body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=share.web, client=("192.168.1.20", 5000)), base_url="http://x") as c:
        return await c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {key}"}, json={"messages": [], **body})


def test_a_settings_page_that_is_older_does_not_remove_a_new_plugin(monkeypatch, tmp_path):
    from flintbox import server
    root = tmp_path / "p"
    root.mkdir()
    monkeypatch.setattr(plugins, "PLUGINS_DIR", tmp_path / "plugins")
    monkeypatch.setattr(plugins, "catalog", lambda: [{"id": "m/demo", "name": "demo", "marketplace": "m", "source": "./p", "description": ""}])
    monkeypatch.setattr(plugins, "marketplaces", lambda: [{"name": "m"}])
    monkeypatch.setattr(plugins, "market_path", lambda m: tmp_path)
    with TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers()) as c:
        page = c.get("/api/config").json()  # S.cfg of the window
        assert c.post("/api/plugins/install", json={"id": "m/demo"}).status_code == 200
        assert "demo" in plugins.installed_plugins()
        page["perf_bar"] = False  # any switch that saves the page's copy
        assert c.put("/api/config", json=page).status_code == 200
        assert "demo" in plugins.installed_plugins(), "saving an unrelated setting uninstalled the plugin"


def test_one_person_with_many_requests_does_not_block_a_model_that_answers_one_at_a_time(run):
    async def go():
        line, order = serve.Line(), []

        async def one(who):
            await line.enter(who, "normal", 1, 50, 5)
            order.append(who)
            await asyncio.sleep(0)
            line.leave(who)
        await line.enter("many", "normal", 1, 50, 5)
        jobs = [asyncio.create_task(one("many")) for _ in range(10)]
        await asyncio.sleep(0.02)
        jobs.append(asyncio.create_task(one("other")))
        await asyncio.sleep(0.02)
        line.leave("many")
        await asyncio.gather(*jobs)
        assert order.index("other") <= 1, f"'other' waited behind {order.index('other')} requests of one person"
    run(go())


def test_a_second_background_server_leaves_the_address_of_the_first(srv, monkeypatch):
    """both were started before either had the lock; the loser must not replace serve.json."""
    serve.DIR.mkdir(parents=True)
    hold = subprocess.Popen([sys.executable, "-c", "import sys; from pathlib import Path; from flintbox import serve; serve.DIR = Path(sys.argv[1]); "
                             "print(serve.take_lock(), flush=True); sys.stdin.read()", str(serve.DIR)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=REPO_TESTS.parent)
    try:
        assert hold.stdout.readline().strip() == "True"
        first = {"pid": hold.pid, "port": 11111}
        (serve.DIR / "serve.json").write_text(json.dumps(first), encoding="utf-8")
        real, asked = serve.active_elsewhere, []

        def look():  # the first look was before the other process had its lock
            asked.append(1)
            return False if len(asked) == 1 else real()
        monkeypatch.setattr(serve, "active_elsewhere", look)
        import logging

        import uvicorn

        from flintbox import bundled, serve_api
        monkeypatch.setattr(uvicorn.Server, "run", lambda self: None)
        monkeypatch.setattr(apps, "set_app", lambda a: None)
        monkeypatch.setattr(logging, "basicConfig", lambda **kw: None)
        monkeypatch.setattr(bundled, "setup_path", lambda: None)
        monkeypatch.setattr(serve_api, "QUIT", None)
        for n in ("_redirect_output", "_hide_child_consoles", "_bind_children_to_lifetime"):
            monkeypatch.setattr(desktop, n, lambda *a: None)
        monkeypatch.setattr(desktop.os, "_exit", lambda code: None)
        desktop.serve_background()
        assert json.loads((serve.DIR / "serve.json").read_text(encoding="utf-8")) == first
    finally:
        hold.kill()
        hold.wait()


def test_a_stream_the_client_leaves_still_counts_its_tokens(srv, run):
    async def handle(r):
        async def text():
            for _ in range(20):
                yield b'data: {"choices": [{"delta": {"content": "x"}}]}\n\n'
            await asyncio.sleep(30)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=text())
    srv.handle = handle
    srv.fake()
    k, key = serve.new_key({"name": "A", "tokens_day": 10})

    async def go():
        got, sent = asyncio.Event(), []
        first = [{"type": "http.request", "body": json.dumps({"model": "m1", "stream": True, "messages": []}).encode(), "more_body": False}]

        async def receive():
            if first:
                return first.pop()
            await got.wait()
            return {"type": "http.disconnect"}

        async def send(m):
            sent.append(m)
            if b"".join(x.get("body", b"") for x in sent).count(b"data:") >= 20:
                got.set()
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1", "method": "POST", "scheme": "http",
                 "path": "/v1/chat/completions", "raw_path": b"/v1/chat/completions", "query_string": b"", "root_path": "",
                 "headers": [(b"authorization", f"Bearer {key}".encode())], "client": ("192.168.1.20", 5000), "server": ("x", 80)}
        await asyncio.wait_for(share.web(scope, receive, send), 10)
        assert got.is_set()
    run(go())
    assert serve.tokens_today(k["id"]) >= 20, "20 tokens were delivered and none was counted"


def test_requests_that_wait_when_the_daily_limit_is_reached_are_not_answered(srv, run):
    """docs: a key can go over its limit by the one answer that is running."""
    async def handle(r):
        await asyncio.sleep(0.02)
        return httpx.Response(200, json={"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 3}})
    srv.handle = handle
    srv.fake()
    serve.update({"max_parallel": 1})
    k, key = serve.new_key({"name": "A", "tokens_day": 10})

    async def go():
        return [r.status_code for r in await asyncio.gather(*(post(key, model="m1") for _ in range(8)))]
    codes = run(go())
    assert serve.tokens_today(k["id"]) <= 20, f"limit 10, used {serve.tokens_today(k['id'])}: {codes}"


def test_the_speed_of_answers_that_are_not_streamed_is_possible(srv):
    """100 tokens in 10 seconds are not thousands of tokens per second."""
    t = serve.Ticket(serve.SHARED, "192.168.1.20", "m1", "completions")
    t.t0 -= 10
    t.meter.prepare({})
    t.meter.feed(json.dumps({"usage": {"prompt_tokens": 5, "completion_tokens": 100}}).encode())
    time.sleep(0.005)
    t.meter.finish()
    t.end(200)
    speed = serve.usage(1)["total"]["speed"]
    assert speed is None or speed < 1000, f"{speed:.0f} tokens/s shown"


def test_a_model_name_keeps_its_model_when_another_connection_becomes_active(srv, run):
    srv.fake()
    c = config.load()
    c["providers"][1]["models"] = ["m1"]
    config.save(c)
    before = run(share.routes(fresh=True))
    c = config.load()
    c["active"] = {"provider": "b", "model": "m1"}  # somebody chooses the other one in the Flintbox window
    config.save(c)
    after = run(share.routes(fresh=True))
    assert {n: r["provider"] for n, r in before.items()} == {n: r["provider"] for n, r in after.items()}


def test_local_models_are_reached_without_the_proxy_of_the_system(srv, run, monkeypatch):
    for v in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(v, raising=False)
    seen = []

    async def go():
        async def serve_as(r, w, what, status):
            seen.append(what)
            await r.readuntil(b"\r\n\r\n")
            w.write(f"HTTP/1.1 {status}\r\ncontent-type: application/json\r\ncontent-length: 2\r\nconnection: close\r\n\r\n{{}}".encode())
            await w.drain()
            w.close()
        model = await asyncio.start_server(lambda r, w: serve_as(r, w, "model", "200 OK"), "127.0.0.1", 0)
        proxy = await asyncio.start_server(lambda r, w: serve_as(r, w, "proxy", "403 Forbidden"), "127.0.0.1", 0)
        monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{proxy.sockets[0].getsockname()[1]}")
        c = config.load()
        c["providers"][0]["base_url"] = f"http://127.0.0.1:{model.sockets[0].getsockname()[1]}/v1"
        config.save(c)
        try:
            return (await post(model="m1")).status_code
        finally:
            model.close()
            proxy.close()
    code = run(go())
    assert (code, seen) == (200, ["model"])


@pytest.mark.parametrize("text", ['"\\ud83d"', "NaN"])
def test_a_request_that_cannot_be_passed_on_gets_an_error_that_says_so(srv, run, text):
    srv.fake()

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=share.web, client=("192.168.1.20", 5000)), base_url="http://x") as c:
            return await c.post("/v1/chat/completions", headers={"Authorization": f"Bearer {KEY}"}, content=f'{{"model": "m1", "messages": [], "x": {text}}}')
    r = run(go())
    assert r.status_code == 400 and "passed on" in r.json()["error"]["message"]


def test_a_certificate_can_be_made_on_a_computer_with_accents_in_its_name(srv, monkeypatch):
    monkeypatch.setattr(serve.socket, "gethostname", lambda: "GÉP-ÁRON")
    monkeypatch.setattr(serve.socket, "getfqdn", lambda *a: "GÉP-ÁRON")
    monkeypatch.setattr(share, "addresses", lambda: ["192.168.1.5"])
    try:
        info = serve.make_cert()
    except ValueError as e:
        info, why = None, str(e)
    assert info and "192.168.1.5" in info["names"], why


def test_the_prometheus_counters_do_not_go_down_when_old_figures_are_deleted(srv):
    def total():
        return int(re.search(r'flintbox_requests_total\{model="m1",key="A"\} (\d+)', serve.metrics())[1])
    for age in (400, 400, 0):
        serve.record(ts=time.time() - age * 86400, key="k", key_name="A", model="m1", status=200, prompt=1, completion=1)
    before = total()
    serve.prune()
    assert total() >= before


class SlowServer:
    """A server whose program takes a moment to end; `alive` are the ones that run."""
    alive: list = []

    def __init__(self, name, spec):
        self.name, self.spec, self.status = name, spec, "stopped"

    async def start(self, *a, **kw):
        self.status = "connected"
        SlowServer.alive.append(self)
        await asyncio.sleep(0.05)

    async def stop(self):
        await asyncio.sleep(0.05)
        if self in SlowServer.alive:
            SlowServer.alive.remove(self)
        self.status = "stopped"


def test_two_changes_at_once_leave_no_server_that_nobody_can_stop(run, monkeypatch):
    monkeypatch.setattr(mcp_manager, "Server", SlowServer)
    SlowServer.alive = []

    def cfg(arg):
        c = config.load()
        c["mcpServers"] = {"x": {"type": "stdio", "command": "x", "args": [arg], "enabled": True}}
        config.save(c)

    async def go():
        m = mcp_manager.MCPManager()
        cfg("old")
        await m.sync()
        cfg("new")
        await asyncio.gather(m.sync(), m.sync(), return_exceptions=True)
        assert len(SlowServer.alive) == 1, f"{len(SlowServer.alive)} processes for one connector"
        await m.shutdown()
        assert not SlowServer.alive
    run(go())


def test_a_plugin_with_an_empty_server_list_does_not_stop_the_other_connectors(run, monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_manager, "Server", SlowServer)
    SlowServer.alive = []
    (tmp_path / ".mcp.json").write_text('{"mcpServers": null}', encoding="utf-8")
    c = config.load()
    c["plugins"] = {"bad": {"id": "m/bad", "enabled": True, "path": str(tmp_path)}}
    c["mcpServers"] = {"x": {"type": "stdio", "command": "x", "enabled": True}}
    config.save(c)

    async def go():
        with contextlib.suppress(AttributeError):
            await mcp_manager.MCPManager().sync()
    run(go())
    assert [s.name for s in SlowServer.alive] == ["x"]


def test_every_page_of_a_servers_tool_list_is_read(run):
    class Session:
        async def list_tools(self, cursor=None, *, params=None, **kw):
            at = getattr(params, "cursor", None) or cursor
            t = NS(name="two" if at else "one", description="d", input_schema={"type": "object"}, annotations=None)
            nxt = None if at else "page2"
            return NS(tools=[t], next_cursor=nxt, nextCursor=nxt)

    async def go():
        s = mcp_manager.Server("x", {"type": "stdio", "command": "x"})
        s.session = Session()
        await s.refresh_tools()
        assert [t.name for t in s.tools] == ["mcp__x__one", "mcp__x__two"]
    run(go())


def test_tools_that_a_server_adds_later_appear(run):
    names = ["one"]

    class Session:
        async def list_tools(self, **kw):
            return NS(tools=[NS(name=n, description="d", input_schema={"type": "object"}, annotations=None) for n in names], next_cursor=None)

    async def go():
        from mcp import types
        s = mcp_manager.Server("x", {"type": "stdio", "command": "x"})
        s.session, s.status = Session(), "connected"
        await s.refresh_tools()
        names.append("two")
        for _ in range(3):
            await s._message(types.ToolListChangedNotification(method="notifications/tools/list_changed"))
        await asyncio.wait_for(s._reading, 5)
        assert [t.name for t in s.tools] == ["mcp__x__one", "mcp__x__two"]
    run(go())


def test_uninstalling_a_plugin_ends_its_programs_before_its_files_go(run, monkeypatch, tmp_path):
    from flintbox import server
    monkeypatch.setattr(mcp_manager, "Server", SlowServer)
    monkeypatch.setattr(plugins, "PLUGINS_DIR", tmp_path)
    SlowServer.alive = []
    root = tmp_path / "demo"
    root.mkdir()
    (root / ".mcp.json").write_text('{"mcpServers": {"s": {"command": "x"}}}', encoding="utf-8")
    c = config.load()
    c["plugins"], c["mcpServers"] = {"demo": {"id": "m/demo", "enabled": True, "path": str(root)}}, {}
    config.save(c)

    async def go():
        m = mcp_manager.MCPManager()
        monkeypatch.setattr(server, "MANAGER", m)
        await m.sync()
        assert [s.name for s in SlowServer.alive] == ["demo:s"]
        real = plugins.remove_files
        monkeypatch.setattr(plugins, "remove_files", lambda info: (left.extend(SlowServer.alive), real(info)))
        left = []
        await server.plugin_uninstall({"name": "demo"})
        assert not left and not root.exists() and not plugins.installed_plugins()
    run(go())


def test_a_hanging_program_does_not_hold_up_every_message(run):
    """its port is open and nothing answers (Fusion with an open dialog)."""
    async def go():
        async def hang(r, w):
            await r.read()
            w.close()
        srv = await asyncio.start_server(hang, "127.0.0.1", 0)
        m = mcp_manager.MCPManager()
        s = m.servers["cad"] = mcp_manager.Server("cad", {"type": "http", "url": f"http://127.0.0.1:{srv.sockets[0].getsockname()[1]}/mcp"})
        s.status = "error"
        t = time.monotonic()
        try:
            await asyncio.wait_for(m.revive(), 6)
            late = False
        except asyncio.TimeoutError:
            late = True
        took = time.monotonic() - t
        await m.shutdown()
        srv.close()
        assert not late, f"the message still waits after {took:.0f} s"
    run(go())


def test_a_sign_in_renewed_by_another_flintbox_process_is_used(run, monkeypatch):
    """the window and the VS Code server have the same sign-in; the service accepts every refresh token once."""
    monkeypatch.syspath_prepend(str(REPO_TESTS))
    from test_mcp_auth import Service, finished, spec, tool

    class Rotating(Service):
        current = "r0"

        async def app(self, scope, receive, send):
            if scope.get("path") != "/token":
                return await super().app(scope, receive, send)
            f = {k: v[0] for k, v in urllib.parse.parse_qs((await receive()).get("body", b"").decode()).items()}
            ok = f["grant_type"] == "authorization_code" or f.get("refresh_token") == self.current
            if ok:
                self.n += 1
                self.current, self.valid = f"r{self.n}", {f"t{self.n}"}
            out = {"access_token": f"t{self.n}", "token_type": "Bearer", "expires_in": 3600, "refresh_token": self.current} if ok else {"error": "invalid_grant"}
            await send({"type": "http.response.start", "status": 200 if ok else 400, "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": json.dumps(out).encode()})

    def visit(url):
        import urllib.request
        threading.Thread(target=lambda: urllib.request.urlopen(url, timeout=10).read(), daemon=True).start()
        return True
    monkeypatch.setattr(mcp_auth.webbrowser, "open", visit)
    mcp_auth.PATH.unlink(missing_ok=True)
    with Rotating(refresh=True) as svc:
        async def go():
            m = mcp_manager.MCPManager()
            one = m.servers["svc"] = mcp_manager.Server("svc", spec(svc))
            await m.sign_in("svc")
            await finished(one)
            assert one.status == "connected", one.error
            two = mcp_manager.Server("svc", spec(svc))  # the other process: reads the same file at its start
            await two.start()
            assert two.status == "connected", two.error
            try:
                for s in (one, two):
                    s._auth.context.token_expiry_time = time.time() - 5  # an hour later
                    try:
                        said = await asyncio.wait_for(tool(s, "list_pods").fn(None), 20)
                    except mcp_manager.ToolError as e:
                        said = str(e)
                    assert said == "no pods"
            finally:
                await two.stop()
                await m.shutdown()
        try:
            run(go())
        finally:
            mcp_auth.PATH.unlink(missing_ok=True)


def test_the_reviewed_state_of_a_plugin_is_installed(tmp_path, monkeypatch):
    src = tmp_path / "source"
    src.mkdir()

    def git(*a):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=src, check=True,
                              capture_output=True, text=True).stdout.strip()
    git("init", "-b", "main")
    git("config", "uploadpack.allowAnySHA1InWant", "true")
    git("config", "uploadpack.allowFilter", "true")
    (src / "a.txt").write_text("reviewed")
    git("add", "-A")
    git("commit", "-m", "1")
    commit = git("rev-parse", "HEAD")
    (src / "a.txt").write_text("changed later")
    git("commit", "-am", "2")
    monkeypatch.setattr(plugins, "_url", lambda u: src.as_uri())
    plugins._fetch_source({"source": "git", "url": "https://example.com/x", "commit": commit}, None, tmp_path / "dest")
    assert (tmp_path / "dest" / "a.txt").read_text() == "reviewed"


def test_an_update_that_fails_keeps_the_installed_bundle(tmp_path, monkeypatch):
    """another Flintbox process runs a file of the installed version."""
    if sys.platform != "win32":
        pytest.skip("only Windows locks files that are in use")
    monkeypatch.setattr(mcpb, "CONNECTORS", tmp_path / "connectors")
    old = tmp_path / "connectors" / "cad"
    old.mkdir(parents=True)
    for n in ("a.py", "manifest.json", "z_running.exe"):
        (old / n).write_text("old")

    def download(url, sha, to):
        with zipfile.ZipFile(to, "w") as z:
            z.writestr("manifest.json", json.dumps({"server": {"type": "python", "mcp_config": {"command": sys.executable}}}))
    monkeypatch.setattr(mcpb, "download", download)
    with open(old / "z_running.exe"), contextlib.suppress(OSError):
        mcpb.install("cad", {})
    have = sorted(p.name for p in old.iterdir()) if old.exists() else []
    assert have in (["a.py", "manifest.json", "z_running.exe"], ["manifest.json"]), f"half a connector is left: {have}"


def test_an_optional_header_does_not_block_a_connector():
    _, spec, needed = plugins.registry_to_spec({"name": "io.example/docs", "remotes": [
        {"type": "streamable-http", "url": "https://example.com/mcp", "headers": [{"name": "X-Api-Key", "isRequired": False, "isSecret": True}]}]})
    assert config.missing_vars(spec) == []


def test_named_arguments_of_a_package_keep_their_names():
    _, spec, _ = plugins.registry_to_spec({"name": "io.example/db", "packages": [
        {"registryType": "npm", "identifier": "db-mcp", "version": "1.0.0", "packageArguments": [
            {"type": "named", "name": "--transport", "value": "stdio"}, {"type": "positional", "value": "serve"}]}]})
    args = " ".join(spec["args"]).replace("=", " ")
    assert args == "-y db-mcp@1.0.0 --transport stdio serve"


def test_skills_of_a_marketplace_entry_belong_to_its_source_and_the_rest_comes_too(monkeypatch, tmp_path):
    root = tmp_path / "plugins" / "p"
    (root / "skills" / "a").mkdir(parents=True)
    (root / "skills" / "a" / "SKILL.md").write_text("---\nname: a\ndescription: d\n---\nx", encoding="utf-8")
    (root / "commands").mkdir()
    (root / "commands" / "go.md").write_text("---\ndescription: d\n---\nx", encoding="utf-8")
    (tmp_path / ".claude-plugin").mkdir()
    (tmp_path / ".claude-plugin" / "marketplace.json").write_text(json.dumps(
        {"plugins": [{"name": "p", "source": "./plugins/p", "skills": ["./skills/a"]}]}), encoding="utf-8")
    monkeypatch.setattr(plugins, "PLUGINS_DIR", tmp_path / "installed")
    monkeypatch.setattr(plugins, "CLAUDE_PLUGINS", tmp_path / "none")
    monkeypatch.setattr(plugins, "marketplaces", lambda: [{"name": "m"}])
    monkeypatch.setattr(plugins, "market_path", lambda m: tmp_path)
    try:
        c = plugins.install("m/p")["contents"]
        got = [s["name"] for s in c["skills"]], [s["name"] for s in c["commands"]]
    except OSError as e:
        got = f"{type(e).__name__}"
    assert got == (["a"], ["go"])
