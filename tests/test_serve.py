"""Flintbox Serve: keys, limits, the waiting line, names with a second model, usage, HTTPS, one server per computer."""
import asyncio
import copy
import json
import socket
import subprocess
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from flintbox import apps, audit, auth, config, connect, engine, serve, share
from flintbox.llm import LLM

SHARED_KEY = "fb-shared-key-0123456789"


@pytest.fixture(autouse=True)
def program(monkeypatch, tmp_path):
    """This process is Flintbox Serve, with its own usage file; nothing is opened to the network, Windows is not changed."""
    monkeypatch.setattr(apps, "APP", "serve")
    monkeypatch.setattr(share, "HOST", "127.0.0.1")
    monkeypatch.setattr(serve, "DIR", tmp_path / "serve")
    monkeypatch.setattr(serve, "SELF_CERT", tmp_path / "serve" / "server.crt")
    monkeypatch.setattr(serve, "SELF_KEY", tmp_path / "serve" / "server.key")
    monkeypatch.setattr(serve, "autostart", lambda want=None: bool(want))
    monkeypatch.setattr(serve, "stay_awake", lambda want: None)
    before = copy.deepcopy(config.load())
    c = config.load()
    c["providers"] = [{"id": "a", "name": "One", "base_url": "http://127.0.0.1:1/v1", "models": ["m1"], "context_length": 8192},
                      {"id": "b", "name": "Two", "base_url": "http://127.0.0.1:2/v1", "models": ["m2"], "context_length": 4096}]
    c["active"] = {"provider": "a", "model": "m1"}
    c["share"] = {"enabled": True, "port": 7850, "key": SHARED_KEY, "require_key": True, "providers": None}
    c.pop("serve", None)
    config.save(c)
    for d in (serve._rate, serve.LINES, serve.LIVE, serve._failed, share.CLIENTS, share._refused):
        d.clear()
    share._routes.update(t=0.0, v={})
    yield
    serve.close_db()
    serve.free_lock()
    config.save(before)
    share._routes.update(t=0.0, v={})


@pytest.fixture
def listed(monkeypatch):
    async def fake(p):
        return p["models"]
    monkeypatch.setattr(share, "_provider_models", fake)


def reply(body: dict) -> httpx.Response:
    if body.get("stream"):
        ev = [{"choices": [{"delta": {"content": "Hel"}}]}, {"choices": [{"delta": {"content": "lo"}}]}]
        if (body.get("stream_options") or {}).get("include_usage"):
            ev.append({"choices": [], "usage": {"prompt_tokens": 90, "completion_tokens": 10}})
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text="".join(f"data: {json.dumps(e)}\n\n" for e in ev) + "data: [DONE]\n\n")
    return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}})


@pytest.fixture
def upstream(monkeypatch, listed):
    """The model programs behind the server; `up.down` names the ports that do not answer."""
    class Up:
        seen: list = []
        down: set = set()
        broken: set = set()
    up = Up()
    up.seen, up.down, up.broken = [], set(), set()

    def handle(r: httpx.Request):
        body = json.loads(r.content)
        if r.url.port in up.down:
            raise httpx.ConnectError("refused")
        up.seen.append((r.url.port, body))
        return httpx.Response(500, json={"error": "x"}) if r.url.port in up.broken else reply(body)
    real = httpx.AsyncClient
    monkeypatch.setattr(share.httpx, "AsyncClient",
                        lambda **kw: real(**kw) if "transport" in kw else real(transport=httpx.MockTransport(handle)))
    return up


def ask(key=SHARED_KEY, method="POST", path="/v1/chat/completions", ip="192.168.1.20", headers=None, **body):
    async def go():
        t = httpx.ASGITransport(app=share.web, client=(ip, 5000))
        async with httpx.AsyncClient(transport=t, base_url="http://192.168.1.5:7850") as c:
            return await c.request(method, path, headers={**({"Authorization": f"Bearer {key}"} if key else {}), **(headers or {})},
                                   **({"json": {"messages": [], **body}} if method == "POST" else {}))
    return asyncio.run(go())


def last() -> dict:
    return serve.usage(1)["last"][0]


# ------------------------------------------------------------------ keys
def test_a_key_is_shown_once_and_stored_as_a_hash(upstream):
    k, key = serve.new_key({"name": "Design"})
    assert key not in json.dumps(config.load()["serve"]) and "hash" not in k and k["tail"] == key[-4:]
    assert ask(key, model="m1").status_code == 200
    assert (last()["key_name"], last()["prompt"], last()["completion"]) == ("Design", 7, 3)


def test_keys_can_be_switched_off_expire_be_replaced_and_deleted(listed):
    k, key = serve.new_key({"name": "A"})
    look = lambda given: ask(given, "GET", "/v1/models")  # noqa: E731
    assert look(key).status_code == 200
    serve.change_key(k["id"], {"off": True})
    assert look(key).status_code == 401 and "switched off" in look(key).text
    serve.change_key(k["id"], {"off": False, "expires": time.time() - 5})
    assert "expired" in look(key).text
    serve.change_key(k["id"], {"expires": time.time() + 500})
    _, new = serve.replace_key(k["id"])
    assert look(key).status_code == 401 and look(new).status_code == 200
    serve.delete_key(k["id"])
    assert look(new).status_code == 401


def test_the_shared_key_works_until_it_is_switched_off(listed):
    assert ask(method="GET", path="/v1/models").status_code == 200
    serve.update({"shared_key": False})
    assert ask(method="GET", path="/v1/models").status_code == 401


def test_a_key_sees_and_uses_only_its_models(upstream):
    _, key = serve.new_key({"name": "A", "models": ["m2"]})
    assert [m["id"] for m in ask(key, "GET", "/v1/models").json()["data"]] == ["m2"]
    assert ask(key, model="m1").status_code == 403 and not upstream.seen
    assert ask(key, model="m2").status_code == 200
    assert ask(key).json()["choices"] and upstream.seen[-1][1]["model"] == "m2"  # no name given: the first it may use


def test_requests_per_minute(upstream):
    _, key = serve.new_key({"name": "A", "rpm": 2})
    assert [ask(key, model="m1").status_code for _ in range(3)] == [200, 200, 429]
    assert int(ask(key, model="m1").headers["retry-after"]) >= 1
    assert ask(model="m1").status_code == 200  # the others are not affected


def test_tokens_per_day(upstream):
    k, key = serve.new_key({"name": "A", "tokens_day": 15})
    assert [ask(key, model="m1").status_code for _ in range(3)] == [200, 200, 429]
    assert serve.tokens_today(k["id"]) == 20
    serve.db().execute("UPDATE usage SET ts = ts - 86400")  # the next day
    assert ask(key, model="m1").status_code == 200


@pytest.mark.parametrize("body", [{"name": ""}, {"name": "x", "priority": "vip"}, {"name": "x", "rpm": -1}, {"name": "x", "rpm": "many"}])
def test_bad_keys_are_refused(body):
    with pytest.raises(ValueError):
        serve.new_key(body)
    assert not serve.settings()["keys"]


# ------------------------------------------------------------------ who may connect
def test_networks(listed):
    see = lambda ip: ask(method="GET", path="/v1/models", ip=ip).status_code  # noqa: E731
    assert see("192.168.1.20") == 200 and see("8.8.8.8") == 403
    serve.update({"networks": ["10.1.0.0/16", " 192.168.1.7 ", ""]})
    assert [see(ip) for ip in ("10.1.2.3", "192.168.1.7", "192.168.1.20", "127.0.0.1", "::ffff:10.1.2.3")] == [200, 200, 403, 200, 200]


@pytest.mark.parametrize("net", ["0.0.0.0/0", "10.0.0.0/7", "office", "fd00::/8", "10.0.0.300"])
def test_networks_refused(net):
    with pytest.raises(ValueError):
        serve.update({"networks": [net]})


def test_health_needs_no_key_and_pause_stops_new_requests(upstream):
    assert ask("", "GET", "/health").json() == {"status": "ok"}
    serve.update({"paused": True})
    assert ask("", "GET", "/health").status_code == 503
    assert ask(model="m1").status_code == 503 and "maintenance" in ask(model="m1").text
    assert ask("", "GET", "/health", ip="8.8.8.8").status_code == 403


def test_metrics_need_a_key_for_it(upstream):
    _, key = serve.new_key({"name": 'Quote " and \\', "monitor": True})
    ask(key, model="m1")
    assert ask(method="GET", path="/metrics").status_code == 403
    text = ask(key, "GET", "/metrics").text
    assert 'flintbox_requests_total{model="m1",key="Quote \\" and \\\\"} 1' in text and "flintbox_requests_running 0" in text


def test_the_programs_own_pages_are_not_on_the_network(listed):
    for path in ("/api/serve", "/api/serve/keys", "/api/config", "/"):
        assert ask(method="GET", path=path).status_code == 404


# ------------------------------------------------------------------ names of your own
def test_a_name_and_the_model_that_takes_over(upstream):
    serve.update({"aliases": [{"name": "company-chat", "targets": ["m1", "m2"]}], "aliases_only": True})
    data = ask(method="GET", path="/v1/models").json()["data"]
    assert [(m["id"], m["context_length"]) for m in data] == [("company-chat", 4096)]  # what both can take
    assert ask(model="m1").status_code == 404
    assert ask(model="company-chat").status_code == 200 and upstream.seen[-1][1]["model"] == "m1"
    for fail in (upstream.down, upstream.broken):
        fail.add(1)
        r = ask(model="company-chat", stream=True)
        assert r.status_code == 200 and "Hel" in r.text and upstream.seen[-1][1]["model"] == "m2"
        fail.clear()
    upstream.down |= {1, 2}
    assert ask(model="company-chat").status_code == 502
    assert last()["status"] == 502 and last()["model"] == "company-chat"
    assert not serve.LIVE and not any(x.running or x.waiting for x in serve.LINES.values())


@pytest.mark.parametrize("a", [[{"name": "", "targets": ["m1"]}], [{"name": "x", "targets": []}], [{"name": "m1", "targets": ["m1"]}],
                               [{"name": "x", "targets": ["m1"]}, {"name": "X", "targets": ["m2"]}], [{"name": "<b>", "targets": ["m1"]}]])
def test_bad_names_are_refused(a):
    with pytest.raises(ValueError):
        serve.update({"aliases": a})


# ------------------------------------------------------------------ counting
def test_streams_are_counted_without_changing_them(upstream):
    r = ask(model="m1", stream=True)
    assert '"usage"' not in r.text and r.text.endswith("data: [DONE]\n\n") and "Hel" in r.text and "lo" in r.text
    assert (last()["prompt"], last()["completion"]) == (90, 10)
    r = ask(model="m1", stream=True, stream_options={"include_usage": True})
    assert '"prompt_tokens": 90' in r.text  # it asked itself


def test_a_stream_cut_in_any_place_is_read_right():
    text = (b'data: {"choices": [{"delta": {"content": "\xc3\xa1"}}]}\r\n\r\ndata: {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 6}}\r\n\r\ndata: [DONE]')
    for n in range(1, len(text)):
        m = serve.Meter()
        m.prepare({"stream": True})
        out = m.feed(text[:n]) + m.feed(text[n:]) + m.finish()
        assert (m.prompt, m.completion) == (5, 6) and b"usage" not in out and out.endswith(b"[DONE]") and b"\xc3\xa1" in out


def test_usage_holds_no_texts_and_the_export_no_formulas(upstream, tmp_path):
    _, key = serve.new_key({"name": "=HYPERLINK(1)"})
    ask(key, model="m1", messages=[{"role": "user", "content": "zq7Secret"}])
    serve.close_db()
    assert not any(b"zq7Secret" in f.read_bytes() for f in (tmp_path / "serve").iterdir())
    assert "'=HYPERLINK(1)" in serve.usage_csv(7)
    u = serve.usage(7)
    assert len(u["days"]) == 7 and u["days"][-1]["requests"] == 1 and u["keys"][0]["name"] == "=HYPERLINK(1)"


def test_old_figures_are_deleted(upstream):
    ask(model="m1")
    serve.db().execute("UPDATE usage SET ts = ts - 86400 * 40")
    serve.update({"log_days": 30})
    serve.prune()
    assert not serve.usage(3650)["last"]


# ------------------------------------------------------------------ the waiting line
def test_the_line_is_fair_and_follows_priority(run):
    async def go():
        line, order = serve.Line(), []

        async def one(who, prio="normal"):
            await line.enter(who, prio, 1, 50, 5)
            order.append(who)
            await asyncio.sleep(0)
            line.leave(who)
        await line.enter("x", "normal", 1, 50, 5)
        jobs = [asyncio.create_task(one(*a)) for a in (("a",), ("low", "low"), ("b",), ("boss", "high"))]
        await asyncio.sleep(0.06)
        line.leave("x")
        await asyncio.gather(*jobs)
        assert order == ["boss", "a", "b", "low"] and not line.running and not line.waiting

        line = serve.Line()  # one person with many requests does not take every place
        for _ in range(2):
            await line.enter("many", "normal", 2, 50, 5)
        got = []
        jobs = [asyncio.create_task(line.enter(w, "normal", 2, 50, 5)) for w in ("many", "many", "other")]
        for w, j in zip(("m1", "m2", "other"), jobs):
            j.add_done_callback(lambda _j, w=w: got.append(w))
        await asyncio.sleep(0.06)
        line.leave("many")
        await asyncio.sleep(0.06)
        assert got == ["other"]
        for j in jobs:
            j.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        assert not line.waiting
    run(go())


def test_the_line_has_an_end(run):
    async def go():
        line = serve.Line()
        await line.enter("a", "normal", 1, 1, 5)
        t = asyncio.create_task(line.enter("b", "normal", 1, 1, 0.2))
        await asyncio.sleep(0.06)
        with pytest.raises(serve.Busy) as e:
            await line.enter("c", "normal", 1, 1, 5)
        assert e.value.args[0] == 429
        with pytest.raises(serve.Busy) as e:
            await t
        assert e.value.args[0] == 503 and not line.waiting
        line.leave("a")
        await line.enter("d", "normal", 1, 1, 5)  # the place is free again
    run(go())


def test_the_engine_says_how_many_at_once(monkeypatch):
    assert engine.parallel({}) == 1 and engine.parallel({"parallel": 4}) == 4 and engine.parallel({"parallel": 4, "kind": "polystrata"}) == 1
    monkeypatch.setattr(engine, "find", lambda force=False: {"server": "llama-server", "flags": ["--kv-unified"]})
    m = {"id": "e", "gguf": "m.gguf", "port": 1, "alias": "m", "parallel": 4}
    a = engine._args(m)
    assert a[a.index("-np") + 1] == "4" and "--kv-unified" in a and "--kv-unified" not in engine._args({**m, "parallel": 1})


def test_kept_models_are_not_stopped_when_idle(run, monkeypatch):
    class P:
        def poll(self):
            return None
    cfg = config.load()
    cfg["engines"] = [{"id": "k", "port": 1}, {"id": "i", "port": 2}]
    config.save(cfg)
    serve.update({"keep": ["k", "gone"]})
    assert serve.settings()["keep"] == ["k"]
    stopped = []
    monkeypatch.setattr(engine, "PROCS", {"k": P(), "i": P()})
    monkeypatch.setattr(engine, "LAST_USED", {"k": 0, "i": 0})
    monkeypatch.setattr(engine, "stop", stopped.append)

    async def idle(_e):
        return False
    monkeypatch.setattr(engine, "_busy", idle)
    run(engine.idle_check())
    assert stopped == ["i"]


# ------------------------------------------------------------------ over real sockets
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_https_with_a_confirmed_certificate(run, listed):
    """A client meets an unknown certificate, the user confirms the fingerprint, then it is trusted for this connection only."""
    async def go():
        async def model(r, w):
            head = (await r.readuntil(b"\r\n\r\n")).decode().lower()
            body = json.loads(await r.readexactly(int(head.split("content-length:")[1].split()[0])))
            out = reply(body)
            w.write(f"HTTP/1.1 200 OK\r\ncontent-type: {out.headers['content-type']}\r\nconnection: close\r\n\r\n".encode() + out.content)
            await w.drain()
            w.close()
        srv = await asyncio.start_server(model, "127.0.0.1", 0)
        cfg = config.load()
        cfg["providers"][0]["base_url"] = f"http://127.0.0.1:{srv.sockets[0].getsockname()[1]}/v1"
        cfg["share"]["port"] = free_port()
        config.save(cfg)
        serve.update({"tls": "self"})
        assert serve.take_lock()
        try:
            await share.apply()
            assert share.running(), share._state["error"]
            base = f"https://127.0.0.1:{cfg['share']['port']}/v1"
            t = await connect.test(base, SHARED_KEY)
            assert not t["ok"] and "not trusted" in t["models_error"]
            cert = t["certificate"]
            assert cert["fingerprint"] == serve.cert_info(serve.SELF_CERT)["fingerprint"] and "127.0.0.1" in cert["names"]
            t = await connect.test(base, SHARED_KEY, cert=cert["pem"])
            assert t["ok"] and t["models"] == ["m1", "m2"], t
            r = await LLM({"id": "r", "base_url": base, "api_key": SHARED_KEY, "cert": cert["pem"]}, "m1").complete([{"role": "user", "content": "hi"}])
            assert r["content"] == "Hello"
            serve.make_cert()  # another certificate: the server takes it at once, the old confirmation is worth nothing
            await share.apply()
            t = await connect.test(base, SHARED_KEY, cert=cert["pem"])
            assert not t["ok"] and t["certificate"]["fingerprint"] != cert["fingerprint"]
            serve.SELF_CERT.write_text("broken")
            await share.apply()
            assert not share.running() and share._state["error"]  # and never without encryption instead
        finally:
            await share.shutdown()
            srv.close()
    run(go())


def test_company_certificates_are_checked_before_they_are_used(tmp_path):
    with pytest.raises(ValueError, match="does not exist"):
        serve.update({"tls": "own", "cert": str(tmp_path / "no.crt"), "cert_key": ""})
    serve.make_cert()
    other = tmp_path / "other.key"
    old = serve.SELF_KEY.read_bytes()
    serve.make_cert()
    other.write_bytes(old)
    with pytest.raises(ValueError, match="belong together"):
        serve.update({"tls": "own", "cert": str(serve.SELF_CERT), "cert_key": str(other)})
    assert serve.settings()["tls"] == "off"
    assert serve.update({"tls": "own", "cert": f'"{serve.SELF_CERT}"', "cert_key": str(serve.SELF_KEY)})["tls"] == "own"


def test_a_client_that_leaves_the_line_gives_its_place_back(run, listed, monkeypatch):
    async def go():
        serve.update({"max_parallel": 1})
        gone = asyncio.Event()
        got = asyncio.Event()

        async def slow(r, w):
            got.set()
            await r.read()
            gone.set()
            w.close()
        srv = await asyncio.start_server(slow, "127.0.0.1", 0)
        cfg = config.load()
        cfg["providers"][0]["base_url"] = f"http://127.0.0.1:{srv.sockets[0].getsockname()[1]}/v1"
        cfg["share"]["port"] = free_port()
        config.save(cfg)
        serve.take_lock()
        await share.apply()
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{cfg['share']['port']}", headers={"Authorization": f"Bearer {SHARED_KEY}"}) as c:
                a = asyncio.create_task(c.post("/v1/chat/completions", json={"model": "m1"}, timeout=30))
                await asyncio.wait_for(got.wait(), 5)
                b = asyncio.create_task(c.post("/v1/chat/completions", json={"model": "m1"}, timeout=30))
                while len(serve.LIVE) < 2:
                    await asyncio.sleep(0.01)
                assert sorted(x["state"] for x in serve.LIVE.values()) == ["running", "waiting"]
                for t in (b, a):
                    t.cancel()
                await asyncio.gather(a, b, return_exceptions=True)
                await asyncio.wait_for(gone.wait(), 5)  # the model stops working on it
                for _ in range(200):
                    if not serve.LIVE:
                        break
                    await asyncio.sleep(0.01)
            assert not serve.LIVE and all(not x.running and not x.waiting for x in serve.LINES.values())
            assert {r["status"] for r in serve.usage(1)["last"]} == {499}
        finally:
            await share.shutdown()
            srv.close()
    run(go())


# ------------------------------------------------------------------ one server per computer
HOLD = ("import sys, time; from pathlib import Path; from flintbox import serve; serve.DIR = Path(sys.argv[1]); "
        "print(serve.take_lock(), flush=True); sys.stdin.read()")


def test_the_flintbox_window_steps_aside_while_serve_runs(run, listed, monkeypatch):
    monkeypatch.setattr(apps, "APP", "core")
    cfg = config.load()
    cfg["share"]["port"] = free_port()
    config.save(cfg)

    async def until(want):
        for _ in range(200):
            if share.running() is want:
                return True
            await asyncio.sleep(0.02)

    async def go():
        await share.apply()
        assert share.running()
        watch = asyncio.create_task(share.step_aside(0.02))
        p = subprocess.Popen([sys.executable, "-c", HOLD, str(serve.DIR)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            assert (await asyncio.to_thread(p.stdout.readline)).strip() == "True"
            assert await until(False) and (await share.status())["by_serve"]
            assert not serve.take_lock()  # there is only one
            p.kill()  # even when it crashes
            p.wait()
            assert await until(True)
        finally:
            p.kill()
            p.wait()
            watch.cancel()
            await share.shutdown()
    run(go())


# ------------------------------------------------------------------ the local pages
def test_the_pages(monkeypatch, listed):
    from flintbox import server
    cfg = config.load()
    cfg["share"].update(port=free_port(), enabled=False)
    config.save(cfg)
    with TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers()) as c:
        assert c.get("/api/serve", headers={"x-flintbox-token": "wrong"}).status_code == 401
        k = c.post("/api/serve/keys", json={"name": "A"}).json()
        s = c.get("/api/serve")
        assert k["key"].startswith("fb-") and k["key"] not in s.text and "hash" not in s.text and SHARED_KEY not in s.text
        assert c.patch(f"/api/serve/keys/{k['id']}", json={"rpm": 5}).json()["rpm"] == 5
        assert c.patch("/api/serve/keys/nope", json={}).status_code == 404
        assert c.put("/api/serve", json={"networks": ["x"]}).status_code == 400
        assert c.put("/api/share", json={"enabled": True}).json()["running"]
        assert [m["id"] for m in c.get("/api/serve/models").json()["offered"]] == ["m1", "m2"]
        page = c.get("/api/config").json()  # a page that saves the whole config must not lose or change the keys
        assert "serve" not in page
        c.put("/api/config", json={**page, "serve": {"keys": []}})
        assert len(config.load()["serve"]["keys"]) == 1
        assert c.post("/api/serve/quit").status_code == 409
        assert c.get("/api/serve/usage.csv").headers["content-disposition"].endswith('usage.csv"')
        monkeypatch.setattr(apps, "APP", "core")
        assert c.get("/api/serve").status_code == 404  # the other programs do not have them
        monkeypatch.setattr(apps, "APP", "serve")


def test_changes_are_in_the_audit_log(monkeypatch):
    seen = []
    monkeypatch.setattr(audit, "log", lambda ev, **kw: seen.append((ev, json.dumps(kw))))
    k, key = serve.new_key({"name": "A"})
    serve.change_key(k["id"], {"rpm": 3})
    serve.delete_key(k["id"])
    serve.update({"networks": ["10.0.0.0/8"]})
    assert [e for e, _ in seen] == ["serve_key"] * 3 + ["serve_settings"] and not any(key in x for _, x in seen)


def test_the_commands_for_the_administrator(monkeypatch):
    monkeypatch.setattr(serve, "command", lambda: [r"C:\Users\O'Neil\Flintbox Serve.exe", "--server"])
    assert r"'C:\Users\O''Neil\Flintbox Serve.exe'" in serve.boot_command()
    serve.update({"networks": ["10.1.0.0/16"]})
    assert "-LocalPort 7850" in serve.firewall_command(7850) and "10.1.0.0/16" in serve.firewall_command(7850)


def test_a_job_that_nobody_may_leave_does_not_stop_the_start(monkeypatch):
    """Some remote and management tools start programs so that a child cannot leave their job object."""
    if sys.platform != "win32":
        pytest.skip("Windows only")
    tried = []

    def popen(cmd, creationflags=0, **kw):
        tried.append(creationflags)
        if creationflags & 0x01000000:
            raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(apps.subprocess, "Popen", popen)
    apps.start_detached(["x.exe"])
    assert len(tried) == 2 and not tried[1] & 0x01000000


def test_other_programs_are_asked_in_the_background(monkeypatch):
    """The Server page shows whether Ollama & co. run, without waiting for one that does not."""
    calls = []

    async def ask(p):
        calls.append(p["id"])
        await asyncio.sleep(0.06)
        return None if p["id"] == "b" else ["m1", "x"]

    async def go():
        monkeypatch.setattr(share, "provider_models", ask)
        serve._programs.clear()
        first = serve.programs({"a"})
        serve.programs({"a"})  # not asked again while the first question is open
        await asyncio.gather(*serve._asking)
        return first, serve.programs({"a"})

    first, then = asyncio.run(go())
    serve._programs.clear()
    assert [p["running"] for p in first] == [None, None] and first[0]["models"] == ["m1"]
    assert calls == ["a", "b"]
    assert [(p["id"], p["running"], p["shared"], p["models"]) for p in then] == [("a", True, True, ["m1", "x"]), ("b", False, False, ["m2"])]


def test_the_status_says_what_runs_a_model_and_whether_it_is_offered():
    cfg = config.load()
    ids = [engine.upsert({"name": "Twin", "gguf": "x.gguf", "ctx": 4096, "kind": k, "listed": li})["id"]
           for k, li in (("polystrata", True), ("llama", True), ("llama", False))]
    c = config.load()
    c["share"]["providers"] = [engine.provider_id(ids[0])]
    config.save(c)
    try:
        es = asyncio.run(serve.status())["engines"]
        assert [(e["poly"], e["shared"], e["listed"]) for e in es if e["id"] in ids] == [(True, True, True), (False, False, True), (False, False, False)]
        assert len({e["port"] for e in es if e["id"] in ids}) == 3
    finally:
        serve._programs.clear()
        config.save(cfg)


def test_a_client_that_leaves_is_not_a_failed_request():
    """Somebody who presses Stop must not make the server look broken; real errors stay errors."""
    for status in (200, 499, 499, 502):
        serve.record(ts=time.time(), key="k", key_name="Anna", ip="127.0.0.1", model="m1", kind="chat", status=status, prompt=1, completion=1,
                     wait_ms=0, first_ms=1, total_ms=5)
    u = serve.usage(1)
    for r in (u["total"], u["days"][-1], u["keys"][0], u["models"][0]):
        assert (r["requests"], r["errors"], r["cancelled"]) == (4, 1, 2)
    assert 'flintbox_errors_total{model="m1",key="Anna"} 1' in serve.metrics()


def _line(run, requests, most=10):
    """Who waits in the line and who was refused, after `requests` (who, priority) came one after the other to a busy model."""
    async def go():
        line = serve.Line()
        await line.enter("running", "normal", 1, most, 30)
        tasks = []
        for who, priority in requests:
            tasks.append((who, asyncio.create_task(line.enter(who, priority, 1, most, 30))))
            await asyncio.sleep(0)
        await asyncio.sleep(0.02)
        refused = [who for who, t in tasks if t.done() and isinstance(t.exception(), serve.Busy) and t.exception().args[0] == 429]
        waiting = [w[2] for w in line.waiting]
        assert len(waiting) <= most and len(waiting) + len(refused) == len(requests) and line.running == ["running"]
        served = []  # and the line goes on as usual
        while line.waiting:
            line.leave(line.running[0])
            served.append(line.running[0])
        for _, t in tasks:
            t.cancel()
        await asyncio.gather(*(t for _, t in tasks), return_exceptions=True)
        assert sorted(served) == sorted(waiting)
        return waiting, refused
    return run(go())


def test_one_person_cannot_fill_the_waiting_line(run):
    """A batch job of one key took every place, and the first request of anybody else was refused."""
    waiting, refused = _line(run, [("one", "normal")] * 15 + [("two", "normal"), ("three", "normal")])
    assert waiting.count("two") == waiting.count("three") == 1 and waiting.count("one") == 8 and refused == ["one"] * 7
    waiting, refused = _line(run, [("one", "normal")] * 15 + [("two", "normal")] * 15)
    assert waiting.count("one") == waiting.count("two") == 5  # shared evenly, not taken over


def test_a_full_line_of_many_people_stays_as_it_is(run):
    waiting, refused = _line(run, [(f"p{i}", "normal") for i in range(10)] + [("new", "normal"), ("boss", "high")])
    assert refused == ["new", "boss"] and len(set(waiting)) == 10


def test_a_place_is_not_lost_to_a_lower_priority(run):
    waiting, refused = _line(run, [("one", "high")] * 10 + [("two", "low")])
    assert refused == ["two"]
    waiting, refused = _line(run, [("one", "low")] * 10 + [("two", "high")])
    assert "two" in waiting and refused == ["one"]
