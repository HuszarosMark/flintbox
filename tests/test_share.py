"""share: the model server for other computers on the network."""
import asyncio
import copy
import http.server
import json
import socket
import threading

import httpx
import pytest

from flintbox import config, connect, engine, policy, serve, share
from flintbox.llm import LLM

KEY = "fb-test-key-0123456789"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(autouse=True)
def loopback(monkeypatch):
    """The tests never open a port to the network (Windows would ask about it)."""
    monkeypatch.setattr(share, "HOST", "127.0.0.1")


@pytest.fixture
def cfg():
    """A config with a local server, an engine model and a cloud connection; put back afterwards."""
    before = copy.deepcopy(config.load())
    c = config.load()
    c["providers"] = [
        {"id": "cloud", "name": "Cloud", "base_url": "https://api.example.com/v1", "api_key": "sk-cloud", "models": ["big"]},
        {"id": "loc", "name": "Ollama", "base_url": "http://127.0.0.1:1/v1", "api_key": "local-key", "models": ["m1", "m2"],
         "context_length": 8192},
        {"id": "flintbox-engine-e1", "name": "llama.cpp", "base_url": "http://127.0.0.1:2/v1", "api_key": "ek",
         "models": ["m1"], "context_length": 16384, "engine": "e1"}]
    c["active"] = {"provider": "loc", "model": "m2"}
    c["share"] = {"enabled": True, "port": 7850, "key": KEY, "require_key": True, "providers": None}
    config.save(c)
    share._routes.update(t=0.0, v={})
    share.CLIENTS.clear()
    yield c
    config.save(before)
    share._routes.update(t=0.0, v={})


@pytest.fixture
def models(monkeypatch):
    async def fake(p):
        return p["models"]
    monkeypatch.setattr(share, "_provider_models", fake)


def ask(ip="192.168.1.20", method="GET", path="/v1/models", key=KEY, headers=None, **kw):
    async def go():
        t = httpx.ASGITransport(app=share.web, client=(ip, 5000))
        async with httpx.AsyncClient(transport=t, base_url="http://192.168.1.5:7850") as c:
            return await c.request(method, path, headers={**({"Authorization": f"Bearer {key}"} if key else {}), **(headers or {})}, **kw)
    return asyncio.run(go())


def test_models_active_first_and_no_cloud(cfg, models):
    data = ask().json()["data"]
    assert [m["id"] for m in data] == ["m2", "m1", "m1@flintbox-engine-e1"]
    assert data[0]["context_length"] == 8192 and data[2]["context_length"] == 16384


@pytest.mark.parametrize("ip, ok", [("192.168.1.2", True), ("10.1.2.3", True), ("172.20.0.9", True), ("127.0.0.1", True),
                                    ("172.32.0.1", False), ("8.8.8.8", False), ("100.64.0.1", False), ("", False),
                                    ("::ffff:192.168.1.2", True), ("2001:db8::1", False)])
def test_private_addresses_only(cfg, models, ip, ok):
    assert (ask(ip=ip).status_code == 200) is ok


def test_key(cfg, models):
    assert ask(key="").status_code == 401
    assert ask(key="wrong").status_code == 401
    assert ask(key="", headers={"X-Api-Key": KEY}).status_code == 200
    assert ask(path="/api/config", key="").status_code == 401  # nothing is told without the key
    assert ask(path="/api/config").status_code == 404          # and nothing but models is there with it


def test_without_a_key_web_pages_stay_out(cfg, models):
    cfg["share"]["require_key"] = False
    config.save(cfg)
    assert ask(key="").status_code == 200
    assert ask(key="", headers={"Origin": "http://evil.example"}).status_code == 403


def test_policy(cfg, models, monkeypatch):
    monkeypatch.setattr(policy, "get", lambda: {"model_sharing": False})
    assert ask().status_code == 403
    monkeypatch.setattr(policy, "get", lambda: {"_error": "unreadable"})
    assert not policy.sharing_allowed()
    monkeypatch.setattr(policy, "get", lambda: {"require_token": True})
    cfg["share"]["require_key"] = False
    config.save(cfg)
    assert share.settings()["require_key"]


def test_bad_requests(cfg, models, monkeypatch):
    assert ask(method="POST", path="/v1/chat/completions", content=b"[1]").status_code == 400
    r = ask(method="POST", path="/v1/chat/completions", json={"model": "big", "messages": []})
    assert r.status_code == 404 and "not shared" in r.json()["error"]["message"]
    monkeypatch.setattr(share, "MAX_BODY", 10)
    assert ask(method="POST", path="/v1/chat/completions", json={"model": "m1"}).status_code == 413


def test_page_cannot_change_or_read_it(cfg):
    shown = config.masked(config.load())
    assert shown["share"]["key"] == config.MASK
    shown["share"].update(enabled=False, key="mine")
    assert config.unmask(shown, config.load())["share"] == cfg["share"]
    from flintbox import guard
    assert KEY in guard.known_secrets(config.load())


@pytest.mark.parametrize("port", ["x", 80, 70000, 7860, None])
def test_ports_refused(port):
    with pytest.raises(ValueError):
        share.check_port(port)


def test_own_address_is_not_shared_in_a_circle(cfg):
    cfg["providers"].append({"id": "me", "name": "me", "base_url": "http://127.0.0.1:7850/v1", "models": ["x"]})
    config.save(cfg)
    assert "me" not in [p["id"] for p in share.shared_providers()]


def test_new_keys_are_long_and_different():
    a, b = share.new_key(), share.new_key()
    assert a != b and len(a) == 28


def test_client_address_forms():
    for given in ("192.168.1.5:7850", "172.16.4.2:7850/v1", "office-pc:7850", "office-pc.local:7850"):
        assert connect.normalize_base(given).startswith("http://"), given
    assert connect.normalize_base("172.32.0.1").startswith("https://")
    assert connect.normalize_base("api.example.com/v1") == "https://api.example.com/v1"


# ------------------------------------------------------------------ over real sockets
class Upstream:
    """A tiny model server: answers, streams, and notices when the reader goes away."""

    def __init__(self):
        self.seen, self.cancelled = [], asyncio.Event()

    async def handle(self, r, w):
        try:
            head = (await r.readuntil(b"\r\n\r\n")).decode()
            n = next((int(x.split(":")[1]) for x in head.split("\r\n") if x.lower().startswith("content-length")), 0)
            body = json.loads(await r.readexactly(n)) if n else {}
            self.seen.append((head.split()[1], body, head))
            if body.get("slow"):  # reading a long prompt: nothing is sent; the reader hanging up is all there is to see
                await r.read()
                self.cancelled.set()
                return
            if body.get("stream"):
                w.write(b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\nconnection: close\r\n\r\n")
                for piece in ("Hel", "lo"):
                    w.write(f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}\n\n".encode())
                    await w.drain()
                w.write(b"data: [DONE]\n\n")
            else:
                out = json.dumps({"data": [{"id": "live"}]} if head.startswith("GET") else
                                 {"choices": [{"message": {"content": "OK"}}]}).encode()
                w.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\nconnection: close\r\ncontent-length: %d\r\n\r\n" % len(out) + out)
            await w.drain()
        finally:
            w.close()


def test_two_computers(cfg, monkeypatch):
    """A client with Flintbox's own connection test and chat, through the shared port, to a model server."""
    started = []

    async def ensure(eid, timeout=240):
        started.append(eid)
        return {}

    async def go():
        up = Upstream()
        srv = await asyncio.start_server(up.handle, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        for p in cfg["providers"][1:]:
            p["base_url"] = f"http://127.0.0.1:{port}/v1"
        cfg["providers"][1]["models"] = []  # nothing chosen in the picker: the server's own list
        cfg["share"]["port"] = free_port()
        config.save(cfg)
        monkeypatch.setattr(engine, "ensure", ensure)
        try:
            await share.apply()
            assert share.running(), share._state["error"]
            base = f"http://127.0.0.1:{cfg['share']['port']}/v1"
            t = await connect.test(base.removesuffix("/v1"), KEY)
            assert t["ok"] and t["base_url"] == base and t["reply"] == "OK" and t["context_length"] == 8192
            assert t["models"] == ["live", "m1"]
            path, body, head = up.seen[-1]
            assert path == "/v1/chat/completions" and "Bearer local-key" in head and KEY not in head

            remote = {"id": "r", "base_url": base, "api_key": KEY, "models": ["m1"]}
            r = await LLM(remote, "m1").complete([{"role": "user", "content": "hi"}])
            assert r["content"] == "Hello" and started == ["e1"]
            assert engine.LAST_USED["e1"]

            async with httpx.AsyncClient() as c:  # gives up while the model is still reading the prompt
                with pytest.raises(httpx.ReadTimeout):
                    await c.post(base + "/chat/completions", json={"model": "live", "slow": True}, timeout=1.5,
                                 headers={"Authorization": f"Bearer {KEY}"})
            await asyncio.wait_for(up.cancelled.wait(), 5)

            s = await share.status()
            assert s["running"] and s["clients"][0]["ip"] == "127.0.0.1" and s["clients"][0]["requests"] == 3
            assert KEY not in json.dumps(s)

            old = cfg["share"]["port"]  # another port: the old one is free again
            share.update({"port": free_port()})
            await share.apply()
            assert share.running() and share._state["port"] != old
            with socket.socket() as x:
                x.bind(("127.0.0.1", old))
            share.update({"enabled": False})
            await share.apply()
            assert not share.running()
        finally:
            await share.shutdown()
            srv.close()
    asyncio.run(go())


def test_model_server_not_running(cfg, models):
    r = ask(method="POST", path="/v1/chat/completions", json={"model": "m2"})
    assert r.status_code == 502 and "Ollama does not answer" in r.json()["error"]["message"]


def test_port_in_use(cfg):
    async def go():
        with socket.socket() as x:
            x.bind(("127.0.0.1", 0))
            x.listen()
            cfg["share"]["port"] = x.getsockname()[1]
            config.save(cfg)
            await share.apply()
            assert not share.running()
            assert "used by another program" in (await share.status())["error"]
        await share.shutdown()
    asyncio.run(go())


class _Model(http.server.BaseHTTPRequestHandler):
    """A model server that writes as many pieces as the request asks for."""
    ended = []

    def do_POST(self):
        n = json.loads(self.rfile.read(int(self.headers["Content-Length"]))).get("n_ev", 3)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for i in range(n):
                self.wfile.write(b'data: {"choices": [{"delta": {"content": "' + b"x" * 200 + b'"}}]}\n\n')
            self.wfile.write(b"data: [DONE]\n\n")
            self.ended.append("done")
        except OSError:
            self.ended.append("cut off")

    def log_message(self, *_a):
        pass


def _free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize("slow", [False, True], ids=["reads nothing", "reads slowly"])
def test_a_client_that_does_not_read_gives_its_place_back(run, monkeypatch, tmp_path, slow):
    """A stopped or hung program with an open connection kept the only place at the model for ever. One that reads slowly gets it all."""
    from flintbox import apps
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Model)
    web.daemon_threads = True
    threading.Thread(target=web.serve_forever, daemon=True).start()
    monkeypatch.setattr(apps, "APP", "serve")
    monkeypatch.setattr(share, "HOST", "127.0.0.1")
    monkeypatch.setattr(share, "STALLED", 1.0)
    monkeypatch.setattr(serve, "DIR", tmp_path / "serve")
    before, port = copy.deepcopy(config.load()), _free()
    c = config.load()
    c["providers"] = [{"id": "a", "name": "A", "base_url": f"http://127.0.0.1:{web.server_port}/v1", "models": ["m"]}]
    c["share"] = {"enabled": True, "port": port, "key": "", "require_key": True}
    c["serve"] = {"max_parallel": 1, "queue_s": 20}
    config.save(c)

    async def models(p):
        return ["m"]
    monkeypatch.setattr(share, "_provider_models", models)
    share._routes.update(t=0.0, v={})
    for d in (serve.LINES, serve.LIVE, serve._rate, _Model.ended):
        d.clear()

    async def go():
        assert serve.take_lock()
        await share.apply()
        assert share.running(), share._state["error"]
        (_, one), (_, two) = serve.new_key({"name": "one"}), serve.new_key({"name": "two"})
        body = json.dumps({"model": "m", "stream": True, "n_ev": 20000}).encode()
        r, w = await asyncio.open_connection("127.0.0.1", port, limit=1 << 12)
        try:
            w.write(f"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {one}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            if slow:
                got = 0
                while b := await asyncio.wait_for(r.read(1 << 17), 10):
                    got += len(b)
                    if got % 7 == 0:
                        await asyncio.sleep(0.2)
                    if b"[DONE]" in b:
                        break
                assert got > 20000 * 200
            async with httpx.AsyncClient(timeout=30, trust_env=False) as cl:
                a = await cl.post(f"http://127.0.0.1:{port}/v1/chat/completions", headers={"Authorization": f"Bearer {two}"}, json={"model": "m", "stream": True})
            assert a.status_code == 200 and "[DONE]" in a.text
            for _ in range(50):
                if not serve.LIVE:
                    break
                await asyncio.sleep(0.1)
            assert not serve.LIVE
        finally:
            w.close()
            await share.shutdown()
    try:
        run(go())
    finally:
        config.save(before)
        serve.close_db()
        serve.free_lock()
        serve.LIVE.clear()
        share._routes.update(t=0.0, v={})
        web.shutdown()
