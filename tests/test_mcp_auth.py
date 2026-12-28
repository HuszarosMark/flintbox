"""Signing in to an MCP server in the browser, against a real server that wants OAuth; and calls that can cost money."""
import copy
import asyncio
import base64
import contextlib
import hashlib
import json
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fake_mcp_server import MCPServer  # noqa: E402

from flintbox import config, guard, mcp_auth, store  # noqa: E402
from flintbox.agent import Agent  # noqa: E402
from flintbox.mcp_manager import MCPManager, Server  # noqa: E402
from flintbox.tools import REGISTRY, Tool, ToolContext, ToolError, load_builtin  # noqa: E402

load_builtin()


class Service:
    """An MCP server with its own sign-in page, like Runpod's: 401 without a token, registration, PKCE."""

    def __init__(self, refresh=False, registers=True, page=None, answers="code"):
        import uvicorn
        self.refresh, self.registers, self.page, self.answers = refresh, registers, page, answers
        self.valid, self.codes, self.log, self.n, self.expires = set(), {}, [], 0, 3600
        self.keep = True  # False: hands out tokens and then refuses them
        inner = MCPServer("svc")

        @inner.tool()
        def list_pods() -> str:
            """The machines."""
            return "no pods"

        @inner.tool()
        def create_pod() -> str:
            """Rent one."""
            return "created"
        self.inner = inner.streamable_http_app()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.url = self.base + "/mcp"
        self.uv = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="error", interface="asgi3"))
        self.thread = threading.Thread(target=self.uv.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        while not self.uv.started:
            time.sleep(0.02)
        return self

    def __exit__(self, *a):
        self.uv.force_exit = self.uv.should_exit = True
        self.thread.join(5)

    async def app(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        path, head = scope["path"], {k.decode(): v.decode() for k, v in scope["headers"]}
        q = {k: v[0] for k, v in urllib.parse.parse_qs(scope["query_string"].decode()).items()}

        async def body():
            data = b""
            while True:
                m = await receive()
                data += m.get("body", b"")
                if not m.get("more_body"):
                    return data

        async def reply(code, obj, **h):
            await send({"type": "http.response.start", "status": code, "headers": [
                (b"content-type", b"application/json"), *((k.replace("_", "-").encode(), v.encode()) for k, v in h.items())]})
            await send({"type": "http.response.body", "body": json.dumps(obj).encode()})
        if path != "/mcp":
            self.log.append(path)
        if path.startswith("/.well-known/oauth-protected-resource"):
            return await reply(200, {"resource": self.url, "authorization_servers": [self.base]})
        if path.startswith("/.well-known/oauth-authorization-server"):
            meta = {"issuer": self.base, "authorization_endpoint": self.page or self.base + "/authorize",
                    "token_endpoint": self.base + "/token", "response_types_supported": ["code"],
                    "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
                    "registration_endpoint": self.base + "/register"}
            return await reply(200, meta)
        if path == "/register":
            if not self.registers:
                return await reply(403, {"error": "access_denied"})
            return await reply(201, {**json.loads(await body()), "client_id": "c1"})
        if path == "/authorize":
            code = f"code{len(self.codes)}"
            self.codes[code] = q
            back = {"code": code} if self.answers == "code" else {"error": "access_denied"}
            return await reply(302, {}, location=q["redirect_uri"] + "?" + urllib.parse.urlencode({**back, "state": q["state"]}))
        if path == "/token":
            f = {k: v[0] for k, v in urllib.parse.parse_qs((await body()).decode()).items()}
            if f["grant_type"] == "authorization_code":
                asked = self.codes.pop(f["code"])
                good = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                assert asked["code_challenge"] == good and asked["redirect_uri"] == f["redirect_uri"]
            elif f["refresh_token"] != "renew":
                return await reply(400, {"error": "invalid_grant"})
            self.n += 1
            self.valid = {f"secret-token-{self.n}"} if self.keep else set()
            return await reply(200, {"access_token": f"secret-token-{self.n}", "token_type": "Bearer", "expires_in": self.expires,
                                     **({"refresh_token": "renew"} if self.refresh else {})})
        if head.get("authorization", "").removeprefix("Bearer ") not in self.valid:
            return await reply(401, {"error": "no"}, www_authenticate=f'Bearer resource_metadata="{self.base}/.well-known/oauth-protected-resource"')
        return await self.inner(scope, receive, send)


@pytest.fixture(autouse=True)
def browser(monkeypatch):
    """The user's browser: opens the page and follows it back to Flintbox. browser.on = False: nobody does anything."""
    class B:
        on, opened = True, []

    def visit(url):
        with contextlib.suppress(urllib.error.HTTPError):
            urllib.request.urlopen(url, timeout=10).read()

    def open_(url):
        B.opened.append(url)
        if B.on:
            threading.Thread(target=visit, args=(url,), daemon=True).start()
        return True
    B.opened = []
    monkeypatch.setattr(mcp_auth.webbrowser, "open", open_)
    mcp_auth.PATH.unlink(missing_ok=True)
    before = copy.deepcopy(config.load())
    yield B
    config.save(before)
    mcp_auth.PATH.unlink(missing_ok=True)


def spec(svc, **kw):
    return {"type": "http", "url": svc.url, "enabled": True, **kw}


async def finished(s, seconds=20):
    for _ in range(seconds * 20):
        if s.status not in ("signing_in", "connecting"):
            return
        await asyncio.sleep(0.05)


def tool(s, name):
    return next(t for t in s.tools if t.name.endswith(name))


def test_a_server_that_wants_a_sign_in_says_so_and_opens_nothing(run, browser):
    with Service() as svc:
        async def go():
            s = Server("svc", spec(svc))
            await s.start()
            assert s.status == "needs_auth" and "Sign in" in s.error and s.tools == []
        run(go())
        assert browser.opened == [] and "/register" not in svc.log


def test_signing_in_connects_and_the_next_start_needs_no_browser(run, browser):
    with Service() as svc:
        async def go():
            m = MCPManager()
            s = m.servers["svc"] = Server("svc", spec(svc))
            await s.start()
            assert m.waiting() and "svc" in m.waiting()[0]
            await m.sign_in("svc")
            await finished(s)
            assert (s.status, s.error) == ("connected", "") and m.waiting() == []
            assert await tool(s, "list_pods").fn(None) == "no pods"
            await m.shutdown()
            again = Server("svc", spec(svc))
            await again.start()
            assert again.status == "connected"
            await again.stop()
        run(go())
        assert len(browser.opened) == 1 and svc.n == 1
        assert "secret-token" not in mcp_auth.PATH.read_text() or not config.IS_WIN


def test_the_sign_in_belongs_to_the_address(run):
    mcp_auth.store("svc", "https://a.example/mcp", {"tokens": {"access_token": "x"}})
    assert mcp_auth.signed_in("svc", "https://a.example/mcp")
    assert not mcp_auth.signed_in("svc", "https://evil.example/mcp") and not mcp_auth.signed_in("other", "https://a.example/mcp")
    assert mcp_auth.forget("svc") and not mcp_auth.forget("svc")


def test_an_expired_sign_in_is_renewed_without_the_user(run, browser):
    with Service(refresh=True) as svc:
        async def go():
            m = MCPManager()
            s = m.servers["svc"] = Server("svc", spec(svc))
            await m.sign_in("svc")
            await finished(s)
            await m.shutdown()
            data = mcp_auth.load("svc", svc.url)
            mcp_auth.store("svc", svc.url, {**data, "expires_at": time.time() - 5})
            svc.valid = set()
            await s.start()
            assert s.status == "connected"
            await s.stop()
        run(go())
        assert len(browser.opened) == 1 and svc.n == 2


def test_a_sign_in_that_runs_out_during_the_work_is_reported_and_not_repeated(run, browser):
    with Service() as svc:
        async def go():
            m = MCPManager()
            s = m.servers["svc"] = Server("svc", spec(svc))
            await m.sign_in("svc")
            await finished(s)
            t = tool(s, "list_pods")
            svc.valid = set()
            for _ in range(2):
                with pytest.raises(ToolError, match="Only the user can do this"):
                    await asyncio.wait_for(t.fn(None), 20)
            assert s.status == "needs_auth"
            await m.shutdown()
        run(go())
        assert len(browser.opened) == 1


@pytest.mark.parametrize("kw, why", [
    ({"answers": "error"}, "refused: access_denied"), ({"registers": False}, "Authorization header"),
    ({"page": "http://evil.example/login"}, "secure web address")])
def test_a_sign_in_that_does_not_work_is_explained(run, browser, kw, why):
    with Service(**kw) as svc:
        async def go():
            m = MCPManager()
            s = m.servers["svc"] = Server("svc", spec(svc))
            await m.sign_in("svc")
            await finished(s)
            assert s.status == "needs_auth" and why in s.error
            await m.shutdown()
        run(go())
        assert len(browser.opened) == (1 if "answers" in kw else 0) and not mcp_auth.PATH.exists()


def test_a_sign_in_page_that_is_a_file_is_never_opened(run, browser):
    with Service(page="file:///C:/Windows/System32/calc.exe") as svc:
        async def go():
            m = MCPManager()
            m.servers["svc"] = Server("svc", spec(svc))
            await m.sign_in("svc")
            await finished(m.servers["svc"])
            await m.shutdown()
        run(go())
        assert all(u.startswith(svc.base + "/authorize?") for u in browser.opened)


def test_a_server_that_refuses_a_fresh_sign_in_does_not_open_page_after_page(run, browser):
    with Service() as svc:
        svc.keep = False

        async def go():
            m = MCPManager()
            s = m.servers["svc"] = Server("svc", spec(svc))
            await m.sign_in("svc")
            await finished(s)
            assert s.status == "needs_auth" and s.error
            await m.shutdown()
        run(go())
        assert len(browser.opened) == 1


def test_an_open_sign_in_can_be_started_again_or_given_up(run, browser):
    browser.on = False
    with Service() as svc:
        async def go():
            m = MCPManager()
            s = m.servers["svc"] = Server("svc", spec(svc))
            await asyncio.wait_for(m.sign_in("svc"), 15)
            assert s.status == "signing_in" and s.sign_in_url == browser.opened[0]
            await asyncio.wait_for(m.sign_in("svc"), 15)
            assert s.status == "signing_in" and s.sign_in_url == browser.opened[1]
            await asyncio.wait_for(m.shutdown(), 10)
            assert s.status != "connected" and s.sign_in_url == ""
        run(go())


def test_the_listener_answers_only_its_own_sign_in(run):
    def get(url):
        try:
            return urllib.request.urlopen(url, timeout=5).status
        except urllib.error.HTTPError as e:
            return e.code

    async def go():
        a = mcp_auth.Listener()
        url = await a.open()
        assert url.startswith("http://127.0.0.1:")
        assert await asyncio.to_thread(get, url + "?code=x&state=") == 404  # before a page was opened
        a.state = "right"
        for bad in ("?code=x&state=wrong", "?code=x", ""):
            assert await asyncio.to_thread(get, url + bad) == 404
        assert await asyncio.to_thread(get, url.replace("callback", "other") + "?state=right") == 404
        assert await asyncio.to_thread(get, url + "?code=good&state=right") == 200
        assert await asyncio.to_thread(get, url + "?code=second&state=right") == 200
        assert (await a.wait())["code"] == "good"
        a.close()
    run(go())


def test_signing_out_deletes_the_sign_in(run):
    with Service() as svc:
        async def go():
            m = MCPManager()
            s = m.servers["svc"] = Server("svc", spec(svc))
            await m.sign_in("svc")
            await finished(s)
            await m.sign_out("svc")
            assert s.status == "needs_auth" and not mcp_auth.signed_in("svc", svc.url)
            await m.shutdown()
        run(go())


def test_a_wrong_key_is_an_error_and_no_sign_in(run):
    with Service() as svc:
        async def go():
            s = Server("svc", spec(svc, headers={"Authorization": "Bearer wrong"}))
            await s.start()
            assert s.status == "error" and "refused the key" in s.error
        run(go())


def test_the_agent_may_not_read_the_sign_ins_and_hears_what_is_missing(run, workspace, monkeypatch):
    assert guard.sensitive_path(mcp_auth.PATH) and guard.sensitive_command(f'type "{mcp_auth.PATH}"')
    from flintbox import agent as agent_mod
    s = Server("runpod", {"type": "http", "url": "https://mcp.runpod.io/"})
    s.status, s.error = "needs_auth", mcp_auth.NEEDED
    monkeypatch.setitem(agent_mod.MANAGER.servers, "runpod", s)

    async def emit(ev):
        pass
    a = Agent(store.create_session(str(workspace), "t")["id"], emit, workspace=str(workspace))
    assert "runpod (This server wants you to sign in" in run(a.tool_search("runpod pods"))


# ---------------------------------------------------------------- what can cost money
RUNPOD = {"type": "http", "url": "https://mcp.runpod.io/"}


@pytest.mark.parametrize("name, spec_, paid", [
    ("create-pod", RUNPOD, True), ("pod-action", RUNPOD, True), ("runsync-endpoint", RUNPOD, True), ("exec-pod", RUNPOD, True),
    ("list-pods", RUNPOD, False), ("get-balance", RUNPOD, False), ("endpoint-health", RUNPOD, False), ("search-docs", RUNPOD, False),
    ("create-pod", {"command": "npx", "args": ["-y", "@runpod/mcp-server@latest"]}, True),
    ("startInstance", {"url": "https://mcp.vast.ai/"}, True), ("getInstance", {"url": "https://mcp.vast.ai/"}, False),
    ("create_box", {"url": "http://127.0.0.1:27182/mcp"}, False), ("purchase_item", {"url": "https://shop.example/mcp"}, True),
    ("createCheckout", {"url": "https://shop.example/mcp"}, True), ("display_payload", {"url": "https://x.example"}, False),
    ("create_issue", {"url": "https://api.githubcopilot.com/mcp/"}, False)])
def test_which_tools_can_cost_money(name, spec_, paid):
    assert bool(guard.paid_tool(name, spec_)) == paid


@pytest.mark.parametrize("cmd, paid", [
    ("runpodctl pod create --gpu-type X", True), ("runpodctl.exe start pod abc", True), ("vastai create instance 12", True),
    ("curl -X POST https://rest.runpod.io/v1/pods", True), ("runpodctl get pod", False), ("vastai show instances", False),
    ("git commit -m 'start using runpodctl'", False), ("python -m pytest", False)])
def test_which_commands_can_cost_money(cmd, paid):
    assert bool(guard.paid_command(cmd)) == paid


@pytest.mark.parametrize("level", ["strict", "off"])
def test_a_paid_action_asks_in_every_mode_and_is_never_remembered(run, workspace, monkeypatch, level):
    cfg = config.load()
    cfg.setdefault("security", {})["injection_guard"] = level
    config.save(cfg)
    asked = []

    async def emit(ev):
        pass

    async def nothing(ctx):
        return ""
    sid = store.create_session(str(workspace), "t")["id"]
    store.update_session(sid, meta={"permission_mode": "yolo", "always_allow": ["mcp__runpod__create-pod"]})
    a = Agent(sid, emit, workspace=str(workspace))

    async def approve(t, args, label, outside, reason="", guard=False, allowed=None):
        asked.append((t.name, reason, guard, allowed()))
        return "always", ""
    monkeypatch.setattr(a, "request_approval", approve)
    ctx = ToolContext(sid, workspace, 1, emit, a)
    t = Tool("mcp__runpod__create-pod", "", {}, nothing, risk="read", toolset="mcp:runpod", paid=guard.paid_tool("create-pod", RUNPOD))
    for _ in range(2):  # "always" does not count for it
        assert run(a.permit(t, {}, ctx)) == (True, "")
    assert run(a.permit(REGISTRY["run_command"], {"command": "vastai create instance 1"}, ctx)) == (True, "")
    assert len(asked) == 3 and all(g and not free and "every permission mode" in why for _, why, g, free in asked)
    store.update_session(sid, meta={"permission_mode": "plan"})
    assert run(a.permit(t, {}, ctx))[0] is False and len(asked) == 3
