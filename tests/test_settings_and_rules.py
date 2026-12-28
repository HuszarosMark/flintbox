"""Settings, organization rules, keys and web access: regressions."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
import httpx
import pytest
from fastapi.testclient import TestClient
from test_agent_guard import mk, org, permit, read_web  # noqa: E402, F401 - fixtures
from flintbox import audit, auth, config, policy, server, store  # noqa: E402
from flintbox.agent import Agent  # noqa: E402
from flintbox.cmdcheck import check  # noqa: E402
from flintbox.tools import ToolError, web  # noqa: E402


@pytest.fixture
def client():
    return TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers())


@pytest.fixture
def keep_config():
    raw = json.dumps(config.load())
    yield
    config._config = None
    config.save(json.loads(raw))


def mock_web(monkeypatch, answer):
    real = httpx.AsyncClient
    monkeypatch.setattr(web.httpx, "AsyncClient",
                        lambda **kw: real(**{**kw, "transport": httpx.MockTransport(answer)}))


def test_saving_an_older_page_copy_keeps_settings_changed_meanwhile(client, keep_config):
    page = client.get("/api/config").json()
    client.put("/api/data", json={"daily": False})
    page["active"] = {"provider": "local", "model": "m"}
    r = client.put("/api/config", json=page)
    assert r.status_code == 409 or config.load()["backups"]["daily"] is False


def test_two_programs_saving_settings_lose_nothing(tmp_path):
    code = ("import sys,time\nfrom flintbox import config\nwho=sys.argv[1]\nconfig.load()\n"
            "while time.time()<float(sys.argv[2]): time.sleep(0.001)\n"
            "for i in range(40):\n c=config.load(); c['secrets'][f'{who}_{i}']='x'; config.save(c)\n")
    env = {**os.environ, "FLINTBOX_HOME": str(tmp_path / "home"), "PYTHONPATH": os.getcwd()}
    env.pop("FLINTBOX_API_TOKEN", None)
    subprocess.run([sys.executable, "-c", "from flintbox import config; c=config.load(); c['security']['protect_secrets']=False; config.save(c)"], env=env, check=True, timeout=40)
    at = str(time.time() + 3)
    ps = [subprocess.Popen([sys.executable, "-c", code, w, at], env=env) for w in ("A", "B")]
    assert [p.wait(50) for p in ps] == [0, 0]
    have = json.loads((tmp_path / "home" / "config.json").read_text(encoding="utf-8"))["secrets"]
    missing = [f"{w}_{i}" for w in "AB" for i in range(40) if f"{w}_{i}" not in have]
    assert not missing, f"{len(missing)} of 80 saved settings are gone"


def test_settings_saved_by_an_editor_with_a_byte_order_mark_are_kept(keep_config):
    cfg = json.loads(json.dumps(config.load()))
    cfg["max_iterations"] = 77
    config.CONFIG_PATH.write_text(json.dumps(config.protect(cfg)), encoding="utf-8-sig")
    config._config = None
    assert config.load()["max_iterations"] == 77


@pytest.mark.parametrize("url", ["http://127.0.0.1.evil.example/v1", "http://127.0.0.1@evil.example/v1"])
def test_an_allowed_provider_prefix_does_not_match_another_host(org, url):  # noqa: F811
    """the policy is the example of docs/security.md"""
    org({"allowed_providers": ["http://127.0.0.1", "https://llm.acme.example/"]})
    assert policy.provider_allowed("http://127.0.0.1:8080/v1")
    assert not policy.provider_allowed(url)


def test_training_does_not_download_a_model_when_the_policy_forbids_it(org, client, monkeypatch, tmp_path):  # noqa: F811
    from flintbox import adapt, train, trainenv
    org({"hub_downloads": False})
    monkeypatch.setattr(adapt, "validate", lambda b: b)
    monkeypatch.setattr(trainenv, "ready", lambda *a: True)
    monkeypatch.setattr(trainenv, "is_wsl", lambda *a: False)
    started = []

    def job(*a, **k):
        started.append(a)
        raise RuntimeError("the run would have started")
    monkeypatch.setattr(train, "Job", job)
    r = client.post("/api/adapt/start", json={"base_model": "Qwen/Qwen3-4B", "method": "qlora", "data_dir": str(tmp_path)})
    assert r.status_code >= 400 and not started


@pytest.mark.skipif(os.name != "nt", reason="ProgramData")
def test_no_environment_variable_moves_the_policy_file(monkeypatch, tmp_path):
    monkeypatch.setenv("ProgramData", str(tmp_path))
    assert not str(policy._paths()[0]).startswith(str(tmp_path))


def test_a_long_entry_does_not_break_the_audit_chain(org, tmp_path):  # noqa: F811
    org({"audit": {"enabled": True, "dir": str(tmp_path / "log")}})
    audit.log("tool", args={"items": ["x" * 1900] * 45})
    audit.log("tool", args={"n": 2})
    f = next((tmp_path / "log").glob("audit-*.jsonl"))
    assert audit.verify(f)["ok"], audit.verify(f)


def test_a_mandatory_audit_log_that_cannot_be_written_is_reported(org, client, tmp_path, caplog):  # noqa: F811
    blocked = tmp_path / "share"
    blocked.write_text("not a folder")
    org({"audit": {"enabled": True, "dir": str(blocked)}})
    before = client.get("/api/security").json()
    caplog.clear()
    audit.log("tool", tool="run_command")
    assert client.get("/api/security").json() != before or [r for r in caplog.records if r.levelname in ("WARNING", "ERROR")]


def test_an_empty_token_file_is_replaced(monkeypatch, tmp_path):
    f = tmp_path / ".api-token"
    f.write_text("")
    monkeypatch.setattr(auth, "TOKEN_PATH", f)
    monkeypatch.setattr(auth, "_cache", {})
    given = auth.token()
    assert auth.valid(given), "the token just handed out is refused"


def test_a_public_name_that_leads_to_this_computer_is_not_opened_silently(mk, run, monkeypatch):  # noqa: F811
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0))]
                        if h == "rebind.example" else real(h, *a, **k))
    reached = []

    def answer(req):
        reached.append(str(req.url))
        return httpx.Response(200, text="router page", headers={"content-type": "text/plain"})
    mock_web(monkeypatch, answer)
    a, ctx, asked = mk("auto_edit")
    store.add_message(a.session_id, {"role": "user", "content": "read https://site.example/page"}, 1)
    read_web(a)
    store.add_message(a.session_id, {"role": "tool", "name": "web_fetch", "tool_call_id": "1",
                                     "content": "see http://rebind.example:8080/admin"}, 1)
    permit(run, a, ctx, "web_fetch", url="http://rebind.example:8080/admin")
    if not asked:
        try:
            run(web.web_fetch(ctx, "http://rebind.example:8080/admin"))
        except ToolError:
            pass
    assert asked or not reached


def test_a_page_whose_text_is_inside_a_form_is_readable(run, monkeypatch, ctx):
    """ASP.NET Web Forms wrap every page in one form"""
    html = '<html><title>T</title><body><form id="form1"><h1>Prices</h1><p>The offer costs 100 euros.</p></form></body></html>'
    mock_web(monkeypatch, lambda r: httpx.Response(200, html=html))
    assert "100 euros" in run(web.web_fetch(ctx, "https://site.example/default.aspx"))


@pytest.mark.parametrize("make", [
    lambda ws: f'Set-Content "{ws} archive\\notes.txt" hello',
    lambda ws: "Set-Content \\Users\\Public\\notes.txt hello"])
@pytest.mark.skipif(os.name != "nt", reason="Windows paths")
def test_a_command_that_writes_outside_the_folder_asks(workspace, make):
    assert check(make(workspace), workspace)[0] is False


def test_a_second_attachment_with_the_same_name_keeps_the_first(client, workspace):
    sid = store.create_session(str(workspace), "t")["id"]
    import base64
    paths = [client.post(f"/api/upload/{sid}", json={"name": "report.txt", "data": base64.b64encode(t).decode()}).json()["path"]
             for t in (b"first", b"second")]
    assert Path(paths[0]).read_bytes() == b"first"


@pytest.mark.skipif(os.name != "nt", reason="DPAPI")
def test_keys_in_connection_headers_are_protected_too(client, keep_config):
    cfg = json.loads(json.dumps(config.load()))
    cfg["providers"].append({"id": "az", "name": "Azure", "base_url": "https://az.example/v1", "api_key": "", "models": [],
                             "headers": {"api-key": "SYNTHETIC-HEADER-KEY-0001"}})
    config.save(cfg)
    assert "SYNTHETIC-HEADER-KEY-0001" not in config.CONFIG_PATH.read_text(encoding="utf-8")


def test_a_pinned_search_engine_is_the_only_one_asked(run, ctx, monkeypatch, keep_config):
    cfg = config.load()
    cfg["web"] = {"engine": "searxng", "searxng_url": "http://127.0.0.1:9"}
    config.save(cfg)
    hosts = []

    def answer(req):
        hosts.append(req.url.host)
        return httpx.Response(200, json={"results": []})
    mock_web(monkeypatch, answer)
    with pytest.raises(ToolError):
        run(web.web_search(ctx, "confidential project name"))
    assert set(hosts) == {"127.0.0.1"}


def test_the_automatic_title_does_not_replace_the_users_title(run, workspace):
    sid = store.create_session(str(workspace), "New conversation")["id"]

    class Model:
        async def simple(self, *a, **k):
            store.update_session(sid, title="My own title")  # the user renames it while the model is thinking
            return "Automatic title"
    r = server.Runner(sid)
    r.agent = type("A", (), {"llm": lambda self: Model()})()
    run(r._auto_title("hello"))
    assert store.get_session(sid)["title"] == "My own title"


def test_a_conversation_deleted_while_it_runs_leaves_no_text(run, workspace):
    sid = store.create_session(str(workspace), "t")["id"]

    async def go():
        r = server.runner(sid)

        async def emit(ev):
            return None
        r.agent = Agent(sid, emit, workspace=str(workspace))

        async def turn():
            await r.agent.stop_event.wait()
            r.agent._save({"role": "assistant", "content": "partial confidential answer"}, 1)
        r.task = asyncio.create_task(turn())
        await asyncio.sleep(0)
        await server.del_session(sid)
        await asyncio.wait([r.task], timeout=5)
    run(go())
    assert store.get_messages(sid) == []


def test_web_fetch_does_not_load_endless_answers_into_memory(run, ctx, monkeypatch):
    sent = []

    class Big(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(128):
                sent.append(1)
                yield b"x" * (1 << 20)
    mock_web(monkeypatch, lambda r: httpx.Response(200, stream=Big(), headers={"content-type": "application/octet-stream"}))
    try:
        run(web.web_fetch(ctx, "https://site.example/disk.iso"))
    except ToolError:
        pass
    assert len(sent) < 128, f"{len(sent)} MB read for a file that is not text"


def test_a_conversation_whose_model_connection_is_gone_does_not_use_another_one(run, workspace, keep_config):
    cfg = json.loads(json.dumps(config.load()))
    cfg["providers"] = [{"id": "cloud", "name": "Cloud", "base_url": "https://cloud.example/v1", "models": ["big"]}]
    cfg["active"] = {"provider": "cloud", "model": "big"}
    cfg["subagent"] = {"provider": "my-local", "model": "small"}
    config.save(cfg)
    sid = store.create_session(str(workspace), "t")["id"]
    store.update_session(sid, meta={"model": {"provider": "my-local", "model": "small"}})
    try:
        prov, model = Agent(sid, None, workspace=str(workspace))._model()
    except Exception:  # noqa: BLE001 - a clear error is right
        return
    assert (prov["id"], model) != ("cloud", "small"), "the local model's conversation goes to the cloud connection"
