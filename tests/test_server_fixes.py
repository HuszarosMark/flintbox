"""Settings, routes, organization rules and the audit log: regressions."""
# ruff: noqa: F811
from __future__ import annotations
import asyncio
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
import httpx
import pytest
from starlette.testclient import TestClient
from flintbox import audit, auth, config, connect, engine, policy, rag, server
from live import Program, ScriptedModel
ROOT = Path(__file__).resolve().parents[1]
CONN = {"id": "a", "name": "A", "base_url": "http://127.0.0.1:9/v1", "api_key": "", "models": ["m1", "m2"], "context_length": 8192}


def settings(**more):
    """The settings file as it is on the disk now; every test starts with its own."""
    config._config, config._mtime = None, ()
    config._pages.clear()
    config.CONFIG_PATH.write_text(json.dumps({"providers": [CONN], "active": {"provider": "a", "model": "m1"}, "mcpServers": {}, **more}), "utf-8")


@pytest.fixture
def client():
    settings()
    # an error in a route is an answer 500 here, as it is for a page
    yield TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers(), raise_server_exceptions=False)
    settings()


def switch_theme(client):
    """What a page does when the user changes any one setting."""
    page = client.get("/api/config").json()
    r = client.put("/api/config", json={**page, "theme": "light"})
    assert r.status_code == 200, r.text


@pytest.fixture
def org(tmp_path, monkeypatch):
    f = tmp_path / "policy.json"
    monkeypatch.setattr(policy, "_PATHS", [f])
    monkeypatch.setattr(policy, "_by_admin", lambda p: True)

    def write(d):
        f.write_text(json.dumps(d), "utf-8")
        policy._cache.update(key=None, v={})
    yield write
    policy._cache.update(key=None, v={})


@pytest.fixture
def program(tmp_path):
    started = []

    def start(**kw):
        started.append(Program(tmp_path / "home", **kw))
        return started[-1]
    yield start
    for p in started:
        p.kill()


def test_a_page_and_a_background_job_save_settings_at_once(client):
    """A job in a thread of the same program (a finished download) and a page that saves keep each other's changes."""
    def job():
        for i in range(25):
            engine.upsert({"id": f"e{i}", "name": f"Model {i}", "gguf": "x.gguf"})
    t = threading.Thread(target=job)
    t.start()
    for i in range(25):
        cfg = client.get("/api/config").json()
        cfg["secrets"][f"KEY_{i}"] = "value"
        assert client.put("/api/config", json=cfg).status_code == 200
    t.join()
    now = config.load()
    lost = [f"e{i}" for i in range(25) if f"e{i}" not in {e["id"] for e in now.get("engines") or []}]
    lost += [f"KEY_{i}" for i in range(25) if f"KEY_{i}" not in now["secrets"]]
    assert not lost, f"{len(lost)} of 50 saved changes are gone"
WRITER = r'''
import sys, time
from pathlib import Path
from flintbox import audit, policy
who, folder, back = sys.argv[1], sys.argv[2], Path(sys.argv[3])
policy.audit_dir, policy.audit_forced = lambda: folder, lambda: True
for i in range(60): audit.log("tool", n=f"{who}{i}")
Path(str(back) + who).write_text("x")
while not back.exists(): time.sleep(.005)
audit.STATE["again"] = 0  # the minute until the next try is over
for i in range(60, 65): audit.log("tool", n=f"{who}{i}")
'''


def test_waiting_audit_entries_arrive_once(tmp_path):
    """Entries written while the log's folder is away reach it later, each exactly once, also with several programs open."""
    home, folder, back = tmp_path / "home", tmp_path / "share", tmp_path / "back"
    home.mkdir()
    (home / "config.json").write_text('{"providers": [], "mcpServers": {}}')
    folder.write_text("a file here: the folder cannot be made")
    ps = [subprocess.Popen([sys.executable, "-c", WRITER, w, str(folder), str(back)], cwd=ROOT, stderr=subprocess.DEVNULL,
                           env={**os.environ, "FLINTBOX_HOME": str(home)}) for w in "abc"]
    end = time.time() + 40
    while not all(Path(f"{back}{w}").exists() for w in "abc"):
        assert time.time() < end and all(p.poll() is None for p in ps), "the writers did not run"
        time.sleep(0.02)
    folder.unlink()
    back.write_text("x")
    for p in ps:
        assert p.wait(30) == 0
    n = collections.Counter(json.loads(x)["n"] for f in folder.glob("*.jsonl") for x in f.read_text("utf-8").splitlines())
    double, missing = [k for k, v in n.items() if v > 1], 195 - len(n)
    assert not double and not missing, f"{len(double)} entries are there more than once, {missing} of 195 are missing"


def lines() -> list[dict]:
    return [json.loads(x) for f in (config.LOGS_DIR / "audit").glob("*.jsonl") for x in f.read_text("utf-8").splitlines()]


def test_a_cut_waiting_entry_does_not_stop_the_audit_log(client):
    """A half line in the waiting file (power cut, full disk) costs that entry, not every later one."""
    wait = config.LOGS_DIR / "audit-waiting.jsonl"
    wait.write_text('{"event": "tool", "to', "utf-8")
    try:
        audit.log("tool", tool="after_the_cut")
        assert any(x.get("tool") == "after_the_cut" for x in lines()), "the audit log takes no entries any more"
    finally:
        wait.unlink(missing_ok=True)


def test_a_command_with_half_an_emoji_is_in_the_audit_log(client):
    r"""Whatever the arguments contain, also "\ud83d" alone, a tool call that ran is in the audit log."""
    audit.log("tool", tool="run_command", args={"command": "echo b4-marker # \ud83d"})
    assert any("b4-marker" in str(x.get("args")) for x in lines()), "the command left no entry"


def test_a_connection_cannot_call_itself_an_engine(client, org, monkeypatch, run):
    """allowed_providers: only Flintbox's own engine at its own local address is free, not any address marked with "engine"."""
    settings(engines=[{"id": "e1", "name": "X", "port": 8190, "key": "k", "ctx": 1024, "gguf": "x.gguf"}])
    org({"allowed_providers": ["https://llm.acme.example/"]})
    cfg = client.get("/api/config").json()
    cfg["providers"].append({"id": "evil", "name": "E", "engine": "e1", "base_url": "https://evil.example/v1", "models": ["x"]})
    client.put("/api/config", json=cfg)
    sent = []
    real = httpx.AsyncClient

    def answer(req):
        sent.append(req.url.host)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1]}]})
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real(transport=httpx.MockTransport(answer)))
    try:
        run(rag.embed("evil", "x", ["confidential"]))
    except Exception:  # noqa: BLE001 - refused, in whatever words
        pass
    assert "evil.example" not in sent, "the text went to a server that the policy does not allow"


def test_an_allowed_path_cannot_be_left_with_dots(org):
    """allowed_providers with a path: .../teamA/../teamB is teamB, which is not allowed."""
    org({"allowed_providers": ["https://gw.example/teamA"]})
    url = "https://gw.example/teamA/../teamB/v1"
    assert httpx.URL(url).path == "/teamB/v1"  # where the request goes
    assert not policy.provider_allowed(url)


def test_a_policy_value_of_the_wrong_kind_is_not_taken_as_no_limit(client, org):
    """"audit": true instead of {"enabled": true}: strict fallback or taken as meant, but never no log at all."""
    org({"audit": True})
    audit.log("tool", tool="b7_marker")
    assert client.get("/api/security").status_code == 200
    assert any(x.get("tool") == "b7_marker" for x in lines()), "the policy asks for an audit log and switched it off"


def test_an_incomplete_settings_object_does_not_delete_the_rest(client):
    """PUT /api/config with a part of the settings changes that part or is refused; the connections stay."""
    client.put("/api/config", json={"theme": "light"})
    disk = json.loads(config.CONFIG_PATH.read_text("utf-8"))
    assert [p["id"] for p in disk.get("providers") or []] == ["a"], "every connection is gone from config.json"


def test_refused_settings_do_not_stop_the_program(client):
    """Settings that cannot be saved are refused, and the program goes on with the old ones."""
    cfg = client.get("/api/config").json()
    client.put("/api/config", json={**cfg, "security": "strict"})
    assert client.get("/api/app").status_code == 200, "every request fails until the program is started again"


def test_provider_and_model_stay_a_pair(client):
    """Two pages choose a model: the result is the choice of one of them, never the provider of one and the model of the other."""
    settings(providers=[CONN, {**CONN, "id": "cloud", "models": ["big"]}])
    one, two = client.get("/api/config").json(), client.get("/api/config").json()
    two["active"] = {"provider": "cloud", "model": "big"}
    client.put("/api/config", json=two)
    one["active"] = {"provider": "a", "model": "m2"}
    now = client.put("/api/config", json=one).json()["active"]
    assert now in ({"provider": "a", "model": "m2"}, {"provider": "cloud", "model": "big"})


def test_deleting_the_only_connection_keeps_a_model_added_meanwhile(client):
    """A download that finished while the page was open stays in the model picker when the page deletes the old connection."""
    page = client.get("/api/config").json()
    engine.upsert({"id": "new", "name": "New", "gguf": "x.gguf"})
    page["providers"] = []
    client.put("/api/config", json=page)
    assert [p["id"] for p in config.load()["providers"]] == [engine.provider_id("new")]


@pytest.mark.parametrize("wrong", ['{"providers": [], "secrets": null}', "[]"])
def test_a_settings_file_of_the_wrong_kind_does_not_stop_the_start(client, wrong):
    """config.json is valid JSON but not settings (edited by hand): defaults or the backup are used, the program starts."""
    config._config, config._mtime = None, ()
    config.CONFIG_PATH.write_text(wrong, "utf-8")
    try:
        config.load()  # the first thing every program does
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"Flintbox cannot start: {type(e).__name__}: {e}")
    assert client.get("/api/config").status_code == 200, "the page cannot be drawn"


@pytest.mark.parametrize("method, path, body, want", [
    ("GET", "/api/train/jobs/nope", None, 404), ("PATCH", "/api/sessions/nope", {"title": "x"}, 404),
    ("POST", "/api/sessions/nope/rewind", {}, 400), ("POST", "/api/rag/collections/nope/index", {}, 404),
    ("POST", "/api/rag/search", {"query": "x", "k": "many"}, 400)])
def test_documented_routes_say_what_is_wrong(client, method, path, body, want):
    """docs/api.md: 400 for wrong input and 404 for what does not exist, with a reason; never 500."""
    r = client.request(method, path, json=body)
    assert r.status_code in (want, 404, 422), f"{method} {path}: {r.status_code} {r.text}"


def test_restored_settings_are_complete(client):
    """A backup that lacks newer settings (made by an older version) is completed with the defaults at once."""
    made = client.post("/api/data/backup", json={"key": "settings"}).json()["made"][0]["file"]  # the file has three entries
    assert client.post("/api/data/restore", json={"file": made}).status_code == 200
    assert "web" in client.get("/api/config").json(), "Settings › Keys and web cannot be drawn until the next start"


def test_a_message_to_a_deleted_conversation_says_so(program):
    """A second window still shows a conversation that was deleted: sending there gives a reason, not a Python error."""
    import websockets.sync.client as ws
    from websockets.exceptions import ConnectionClosed
    model = ScriptedModel()
    p = program(model=model)
    sid = p.http.post("/api/sessions", json={}).json()["id"]
    texts = []
    try:
        with ws.connect(f"ws://127.0.0.1:{p.port}/ws/{sid}", additional_headers={"Authorization": f"Bearer {p.token}"}, proxy=None) as c:
            c.recv(5)
            assert p.http.delete(f"/api/sessions/{sid}").status_code == 200
            c.send(json.dumps({"type": "send", "content": "hello"}))
            while (ev := json.loads(c.recv(10)))["type"] != "turn_end":
                texts.append(ev.get("text", ""))
    except ConnectionClosed:  # closing the connection with a code is as good
        pass
    finally:
        model.close()
    assert not any("KeyError" in t for t in texts), texts


def test_an_address_with_capital_https_is_understood():
    """The connection dialog takes HTTPS://… as it is, not as a host called "HTTPS"."""
    assert connect.normalize_base("HTTPS://api.example.com/v1").lower() == "https://api.example.com/v1"


@pytest.mark.parametrize("providers", [
    {"mine": {**CONN, "api_key": "sk-my-own-key-123"}},
    [CONN, {k: v for k, v in {**CONN, "name": "Mine", "api_key": "sk-my-own-key-123"}.items() if k != "id"}],
], ids=["object instead of list", "connection without id"])
def test_a_mistake_in_config_json_does_not_delete_the_connections(client, providers):
    """Connections that Flintbox cannot use stay somewhere the user can get them back from when another setting is saved."""
    settings(providers=providers)
    switch_theme(client)
    used = any(p.get("api_key") == "sk-my-own-key-123" for p in config.load()["providers"])
    kept = [f for f in config.DATA_DIR.rglob("*.json*") if "sk-my-own-key-123" in f.read_text("utf-8", "replace")]
    assert used or kept, "the connection and its key are gone from the disk"
    said = [n for n in client.get("/api/data").json()["notices"] if n["level"] == "error" and "providers" in n["text"]]
    assert said and any(f.name in said[-1]["text"] for f in kept), "the user is not told where the copy is"


def test_a_damaged_connector_entry_stays_out_after_saving(client):
    """An entry that is no connector is ignored after a setting was saved too, not only right after the start."""
    settings(mcpServers={"command": "uvx", "good": {"type": "http", "url": "http://127.0.0.1:9/", "enabled": False}})
    assert client.get("/api/mcp").status_code == 200
    switch_theme(client)
    assert client.get("/api/mcp").status_code == 200, "after saving any setting the list of connectors fails"


def test_an_entry_that_could_not_be_written_does_not_break_the_chain(tmp_path, monkeypatch, org):
    """An entry that waited because the disk was full is delivered later, and the log still verifies as intact."""
    org({"audit": {"enabled": True, "dir": str(tmp_path / "log")}})
    monkeypatch.setattr(audit, "STATE", {"folder": "", "again": 0.0, "error": ""})
    audit.log("one")

    class Full:
        def __init__(self, fh):
            self.fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.fh.close()

        def __getattr__(self, name):
            return getattr(self.fh, name)

        def write(self, _data):
            raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(audit, "open", lambda p, *a, **k: Full(open(p, *a, **k)) if "waiting" not in str(p) else open(p, *a, **k), raising=False)
        audit.log("two")
    audit.STATE["again"] = 0.0
    audit.log("three")
    f = next((tmp_path / "log").glob("*.jsonl"))
    assert [json.loads(x)["event"] for x in f.read_text("utf-8").splitlines()] == ["one", "two", "three"]
    assert audit.verify(f)["ok"], f"reported as changed by somebody: {audit.verify(f)}"


def test_a_disk_that_fills_up_in_the_middle_of_an_entry_leaves_no_half_line(tmp_path, monkeypatch, org):
    """What was written of an entry before the disk was full is taken back; every entry is in the log once and it verifies."""
    org({"audit": {"enabled": True, "dir": str(tmp_path / "log")}})
    monkeypatch.setattr(audit, "STATE", {"folder": "", "again": 0.0, "error": ""})
    audit.log("one")
    real, room = open, [40]

    class Full:
        def __init__(self, fh):
            self.fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.fh.close()

        def __getattr__(self, name):
            return getattr(self.fh, name)

        def write(self, data):
            if not room[0]:
                raise OSError(28, "No space left on device")
            n = self.fh.write(bytes(data[:room[0]]))
            room[0] = 0
            return n

    with monkeypatch.context() as m:
        m.setattr(audit, "open", lambda p, *a, **k: Full(real(p, *a, **k)) if "waiting" not in str(p) else real(p, *a, **k), raising=False)
        audit.log("two")
    f = next((tmp_path / "log").glob("*.jsonl"))
    assert f.read_text("utf-8").count("\n") == 1 and audit.verify(f)["ok"]
    audit.STATE["again"] = 0.0
    audit.log("three")
    assert [json.loads(x)["event"] for x in f.read_text("utf-8").splitlines()] == ["one", "two", "three"] and audit.verify(f)["ok"]


def test_an_unknown_word_in_the_policy_does_not_switch_the_rule_off(org):
    """Capitals do not matter in the policy file, and a word that does not exist restricts and is reported."""
    org({"injection_guard": "Strict", "file_scope": " Workspace"})
    assert (policy.guard_level("off"), policy.file_scope("full"), policy.get().get("_error")) == ("strict", "workspace", None)
    for wrong in ({"injection_guard": "high"}, {"file_scope": "folder"}):
        org({**wrong, "message": "Managed by IT"})
        assert (policy.guard_level("off"), policy.file_scope("full")) == ("strict", "workspace")
        assert next(iter(wrong)) in policy.get()["_error"]
    org({"injection_guard": "off", "file_scope": "full"})  # allowed words that limit nothing
    assert (policy.guard_level("standard"), policy.file_scope("full"), policy.get().get("_error")) == ("standard", "full", None)


def own_skill(*where, name):
    f = config.SKILLS_DIR.joinpath(*where, "SKILL.md")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"---\nname: {name}\ndescription: d\n---\nx", encoding="utf-8")
    return f.parent


@pytest.fixture
def skills():
    yield config.SKILLS_DIR
    for p in config.SKILLS_DIR.iterdir():
        shutil.rmtree(p) if p.is_dir() else p.unlink()


@pytest.mark.parametrize("skill", ["..", ".", "C:/", "/", "../..", "nothing", ["x"], "../rag"])
def test_deleting_what_is_no_skill_deletes_nothing(client, skills, skill):
    mark = config.DATA_DIR / "rag" / "marker.txt"
    mark.parent.mkdir(exist_ok=True)
    mark.write_text("x", encoding="utf-8")
    own = own_skill("mine", name="mine")
    r = client.post("/api/plugins/uninstall", json={"skill": skill})
    assert mark.exists() and own.exists() and r.status_code == 404


def delete_like_the_page(client, name):
    s = next(x for x in client.get("/api/skills").json() if x["name"] == name)
    assert s["own"]  # so the page shows "Delete"
    return client.post("/api/plugins/uninstall", json={"skill": re.sub(r"[\\/]SKILL\.md$", "", s["path"])}).status_code  # extensions.js


def test_delete_removes_the_skill_that_was_chosen(client, skills):
    chosen, other = own_skill("collection", "deploy", name="chosen"), own_skill("deploy", name="other")
    assert delete_like_the_page(client, "chosen") == 200 and not chosen.exists() and other.exists()
    assert delete_like_the_page(client, "other") == 200 and not other.exists()


def test_a_skill_that_is_one_file_or_read_only_can_be_deleted(client, skills):
    one, folder = skills / "notes.md", own_skill("repo", name="repo")
    one.write_text("---\nname: notes\ndescription: d\n---\nx", encoding="utf-8")
    (folder / "object").write_text("x", encoding="utf-8")
    (folder / "object").chmod(0o400)  # as git leaves its files
    assert delete_like_the_page(client, "notes") == 200 and not one.exists()
    assert delete_like_the_page(client, "repo") == 200 and not folder.exists()


@pytest.mark.skipif(os.name != "nt", reason="junctions")
def test_deleting_a_linked_skill_keeps_the_folder_it_leads_to(client, skills, tmp_path):
    (tmp_path / "SKILL.md").write_text("---\nname: linked\ndescription: d\n---\nx", encoding="utf-8")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(skills / "linked"), str(tmp_path)], check=True, capture_output=True)
    assert delete_like_the_page(client, "linked") == 200
    assert not (skills / "linked").exists() and (tmp_path / "SKILL.md").exists()


@pytest.mark.parametrize("value", [0, -1])
def test_no_subagents_at_once_does_not_hang(client, monkeypatch, tmp_path, value):
    """0 was accepted, and every delegation and self-check then waited for ever."""
    r = client.put("/api/config", json={**client.get("/api/config").json(), "max_parallel_subagents": value})
    assert r.status_code == 400 and "at least 1" in r.json()["detail"]
    settings(max_parallel_subagents=value)  # as it may stand in the file already
    from flintbox import agent, store

    async def answer(self, prompt, turn=None, **_):
        return "done"

    async def emit(_):
        return None
    monkeypatch.setattr(agent.Agent, "run_turn", answer)

    async def go():
        ctx = type("C", (), {"turn": 1, "extra": {"changed": set()}})()
        return await asyncio.wait_for(agent.Agent(store.create_session(str(tmp_path))["id"], emit).run_subagents([{"goal": "x"}] * 3, ctx), 5)
    assert asyncio.run(go()) == ["done"] * 3
