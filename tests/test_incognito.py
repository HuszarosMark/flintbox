"""Incognito conversations leave nothing on the disk (incognito.py). The main test holds a whole conversation with secrets in
every place it can go through, and then looks for them in every file."""
import base64
import json
import logging
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from flintbox import auth, config, incognito, llm, policy, server, store
from flintbox.tools import shell

SECRET = "zq7Secret"
WORDS = [SECRET + w for w in ("Question", "Answer", "Thought", "Attachment", "Background", "Search")]


@pytest.fixture
def client(monkeypatch):
    with TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers()) as c:
        yield c


@pytest.fixture
def private(workspace):
    s = store.create_session(str(workspace), private=True)
    yield s["id"]
    store.delete_session(s["id"])


def model(monkeypatch, answers):
    """A model server with prepared answers; returns the requests it gets."""
    asked, left = [], list(answers)

    def answer(request):
        asked.append(json.loads(request.content))
        events = [{"choices": [{"delta": d}]} for d in left.pop(0)] + [{"choices": [{"delta": {}, "finish_reason": "stop"}]}]
        return httpx.Response(200, text="".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n")
    real = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    cfg = config.load()
    monkeypatch.setitem(cfg, "providers", [{"id": "t", "name": "Test", "base_url": "http://127.0.0.1:1/v1", "api_key": "", "models": ["m"]}])
    monkeypatch.setitem(cfg, "active", {"provider": "t", "model": "m"})
    monkeypatch.setattr(config, "load", lambda *a, **k: cfg)
    return asked


def call(name, **args):
    return {"tool_calls": [{"index": 0, "id": f"c{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def found_in(*folders, words=WORDS):
    """Files that contain one of the secrets, as text, UTF-16 or base64."""
    looks = [v for w in words for v in (w.encode(), w.encode("utf-16-le"), base64.b64encode(w.encode())[:12])]
    files = [f for d in folders for f in d.rglob("*") if f.is_file() and f.name != "watch.lock"]  # Windows lets nobody read a locked file
    return [str(f) for f in files if any(x in f.read_bytes() or x.decode("latin-1") in f.name for x in looks)]


def talk(client, sid, text):
    with client.websocket_connect(f"/ws/{sid}", headers={**auth.headers(), "host": "127.0.0.1"}) as ws:
        ws.send_json({"type": "send", "content": text})
        out = []
        while not out or out[-1]["type"] != "turn_end":
            out.append(ws.receive_json())
        return out


@pytest.mark.parametrize("incog", [True, False], ids=["incognito", "ordinary"])
def test_a_whole_conversation_leaves_nothing_on_the_disk(client, workspace, monkeypatch, incog):
    log = config.DATA_DIR / "logs" / "probe-test.log"
    log.parent.mkdir(exist_ok=True)
    handler = logging.FileHandler(log, encoding="utf-8")
    logging.getLogger().addHandler(handler)
    incognito.quiet_logs()
    s = client.post("/api/sessions", json={"workspace": str(workspace), "permission_mode": "yolo", "incognito": incog}).json()
    sid = s["id"]
    try:
        assert s["incognito"] is incog
        up = client.post(f"/api/upload/{sid}", json={"name": "notes.txt", "data": base64.b64encode(WORDS[3].encode()).decode()}).json()["path"]
        half = len(SECRET)  # the command itself does not contain the word it prints
        asked = model(monkeypatch, [
            [{"reasoning_content": WORDS[2]}, call("read_file", path=up)],
            [call("run_command", command=f"echo {SECRET}{WORDS[4][half:]}", background=True)],
            [{"content": f"The answer is {WORDS[1]}"}],
            [{"content": "A title"}]])
        events = talk(client, sid, f"{WORDS[0]} [Attached file: {up}]")
        logging.getLogger("flintbox").warning("after the turn")
        seen = json.dumps(asked)
        assert WORDS[3] in seen and WORDS[4] in seen, "the model did not get the attachment or the output"
        assert WORDS[1] in json.dumps(events) and WORDS[1] in client.get(f"/api/sessions/{sid}").text
        offered = {t["function"]["name"] for t in asked[0]["tools"]}
        assert incog == offered.isdisjoint(incognito.TOOLS_OFF)
        during = found_in(config.DATA_DIR, workspace)
        assert (during == []) if incog else during, "the search itself works: an ordinary conversation is found"
        assert client.get("/api/search", params={"q": WORDS[0]}).text.count(WORDS[0]) == 0 or not incog
        running = [p for p in shell.PROCS.values() if p["session"] == sid]
        assert running
    finally:
        client.delete(f"/api/sessions/{sid}")
        logging.getLogger().removeHandler(handler)
        handler.close()
    if incog:
        assert found_in(config.DATA_DIR, workspace) == []
        assert not [p for p in shell.PROCS.values() if p["session"] == sid]
        assert client.get(f"/api/sessions/{sid}").status_code == 404
        assert sid not in client.get("/api/sessions").text and sid not in store._private and sid not in store._files


def test_an_ended_conversation_never_reaches_the_disk(workspace):
    sid = store.create_session(str(workspace), private=True)["id"]
    store.delete_session(sid)
    for late in (lambda: store.add_message(sid, {"role": "user", "content": "zq9LateWord"}, 1), lambda: store.db(sid), lambda: store.attach(sid, "a", "b")):
        with pytest.raises(KeyError):
            late()
    assert store.get_session(sid) is None and found_in(config.DATA_DIR, words=["zq9LateWord"]) == []


def test_answers_of_the_api_are_not_cached(client, private):
    assert "no-store" in client.get(f"/api/sessions/{private}").headers["cache-control"]


def test_attachments_with_the_same_name_are_both_kept(private):
    a, b = store.attach(private, "a.txt", "one"), store.attach(private, "a.txt", "two")
    assert a != b and store.attachment(private, a) == "one" and store.attachment(private, b) == "two"


@pytest.mark.parametrize("extra", ["--log-file c:/x.log", "-lv 5", "--verbosity=4", "--cache-disk 100", "-c 4096 -v", "--slot-save-path=c:/x"])
def test_an_engine_that_writes_prompts_is_refused(monkeypatch, extra):
    from flintbox import engine
    monkeypatch.setattr(engine, "get", lambda _id: {"id": "e", "extra": extra})
    assert "write conversations to the disk" in incognito.blocked({"engine": "e"})


def test_an_ordinary_engine_may_answer(monkeypatch):
    from flintbox import engine
    monkeypatch.setattr(engine, "get", lambda _id: {"id": "e", "extra": "-c 4096 --verbosity 1"})
    assert incognito.blocked({"engine": "e"}) == "" and incognito.notes({"engine": "e"}) == []


def test_other_programs_and_computers_are_named():
    assert "another program" in incognito.notes({"name": "Ollama", "base_url": "http://127.0.0.1:11434/v1"})[0]
    assert "another computer (10.0.0.5)" in incognito.notes({"base_url": "http://10.0.0.5:7870/v1"})[0]


def test_the_engine_that_read_it_is_stopped(monkeypatch, run, workspace):
    from flintbox import engine
    stopped, busy = [], iter([True, False])

    async def is_busy(_e):
        return next(busy)

    async def go():
        sid = store.create_session(str(workspace), private=True)["id"]
        incognito.used(sid, {"engine": "e1"})
        await incognito.end(sid)
        await next(iter(incognito._tasks))
    real = incognito.asyncio.sleep
    monkeypatch.setattr(engine, "_busy", is_busy)
    monkeypatch.setattr(engine, "stop", lambda e: stopped.append(e))
    monkeypatch.setattr(incognito.asyncio, "sleep", lambda _s: real(0))
    run(go())
    assert stopped == ["e1"]


@pytest.mark.parametrize("rules, ok", [({}, True), ({"incognito": False}, False), ({"audit": {"required": True}}, None), ({"_error": "x"}, False)])
def test_an_organization_can_forbid_it(client, monkeypatch, rules, ok, workspace):
    monkeypatch.setattr(policy, "get", lambda: rules)
    if ok is None:
        monkeypatch.setattr(policy, "audit_forced", lambda: True)
    r = client.post("/api/sessions", json={"workspace": str(workspace), "incognito": True})
    assert r.status_code == (200 if ok else 403)
    if ok:
        client.delete(f"/api/sessions/{r.json()['id']}")


def test_background_output_of_others_is_not_shown(run, ctx, private):
    shell.PROCS["zz"] = {"proc": None, "log": bytearray(b"x"), "command": SECRET, "started": time.time(), "session": private}
    try:
        assert "zz" not in shell._mine(ctx)
    finally:
        shell.PROCS.pop("zz")
