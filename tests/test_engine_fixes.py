"""Model engines, downloads and rented machines: regressions."""
# ruff: noqa: F811
from __future__ import annotations
import copy
import asyncio
import contextlib
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path
import pytest
from flintbox import config, engine, hub, llm, polystrata, rented, rerank, tasks, train
from flintbox import memplan as mp
from test_engine_lifecycle import REAL_BUSY, REAL_HEALTHY, REAL_START, reply, server  # noqa: F401
from test_engine_memory import FakeProc, fake  # noqa: F401
from test_polystrata import NEWER, install, poly, source_zip  # noqa: F401
from test_rented import cfg, crash, metrics, pod, text, until  # noqa: F401
from fake_machine import add
ROOT = Path(__file__).resolve().parents[1]


def set_port(eid, port):
    c = config.load()
    next(e for e in c["engines"] if e["id"] == eid)["port"] = port
    config.save(c)
    return engine.upsert({"id": eid})


def chat(h):
    n = int(h.headers.get("Content-Length") or 0)
    return h.rfile.read(n) if n else b""


def test_stop_and_close_ends_a_paid_training(run, pod, monkeypatch):  # noqa: F811
    """A run the user stopped must end on the rented machine too, also when Flintbox is closed right after Stop."""
    async def go():
        job = adapt_start(cfg(add(), max_steps=2000))
        await until(lambda: any(m["event"] == "step" for m in metrics(job)), "it did not start")
        monkeypatch.setattr(rented, "POLL", 6.0)  # the real value: Flintbox asks the machine every six seconds
        await asyncio.sleep(0.6)
        train.stop_job(job.id)
        await crash(job)  # rented.close(), as the program does at its end
        rented.reattach()  # and the program is opened again
        if job.id in train.JOBS_LIVE:
            await asyncio.wait({train.JOBS_LIVE[job.id].task}, timeout=20)
        await asyncio.sleep(3)
        sf = pod.root / "jobs" / job.cfg["attempt"] / "state.json"
        return json.loads(sf.read_text())["state"], train.job_info(job.id)["status"]
    there, here = run(go())
    assert there != "running", f"here the run is '{here}', on the paid machine it is '{there}' and goes on to the time limit"


def adapt_start(c):
    from flintbox import adapt
    return adapt.start(c)


def test_the_first_message_never_goes_to_a_stranger(fake, run, monkeypatch, server):  # noqa: F811
    """A program that took the model's port must not get the conversation, not even its first message."""
    _, m = fake
    got = []

    def stranger(h):
        body = chat(h)
        if h.command == "POST":
            got.append(body.decode())
        reply(h, *((200, {"status": "ok"}) if h.path == "/health" else (401, {"error": "Invalid API Key"})))
    port = server(stranger)
    c = config.load()
    next(e for e in c["engines"] if e["id"] == m["id"])["port"] = port
    config.save(c)
    engine.upsert({"id": m["id"]})
    own = engine._healthy

    async def healthy(p, timeout=2):
        return await (REAL_HEALTHY(p, timeout) if p == port else own(p, timeout))
    monkeypatch.setattr(engine, "_healthy", healthy)
    model = llm.LLM(config.get_provider(config.load(), engine.provider_id(m["id"])), "")
    with contextlib.suppress(llm.LLMError):  # the fake model has no real port: only who was asked counts here
        run(model.complete([{"role": "user", "content": "my secret"}]))
    assert engine.get(m["id"])["port"] != port  # the stranger was recognised
    assert not any("my secret" in x for x in got), "the stranger got the conversation (and the model's key)"


def test_a_model_on_the_cpu_is_loaded_once(fake, run):  # noqa: F811
    """When other programs fill the card, the model goes to the CPU: it takes no graphics memory, so nothing is tried again."""
    state, m = fake
    state["free"] = 100
    r = run(engine.ensure(m["id"]))
    modes = [(s["plan"] or {}).get("mode", "fit") for s in state["starts"]]
    assert r["running"] and modes == ["cpu"], f"the model was loaded {len(modes)} times: {modes}"


def test_several_cards_an_idle_model_makes_room(fake, run, monkeypatch):  # noqa: F811
    """With two cards too, an idle model is stopped when the next one needs its graphics memory."""
    state, m = fake
    card = lambda i: {"name": "Fake", "free_mib": state["free"], "total_mib": 6144, "display": False, "used_mib": 0, "index": i}
    monkeypatch.setattr(mp, "gpus", lambda *_a: [card(0), card(1)])
    idle = engine.upsert({"name": "Idle", "gguf": m["gguf"], "ctx": 4096})
    engine.PROCS[idle["id"]], engine.PLANS[idle["id"]] = FakeProc(), {}
    engine.LAST_USED[idle["id"]] = time.time() - 600
    state["free"] = 300  # the idle model fills both
    run(engine.ensure(m["id"]))
    assert idle["id"] not in engine.PROCS, "the idle model keeps both cards, the new one has to run on the CPU"


def test_stop_while_the_start_is_being_planned(fake, run, monkeypatch):  # noqa: F811
    """Stop (or Delete) also counts in the seconds before the program of the model exists."""
    state, m = fake
    planning = asyncio.Event()

    async def settle():
        planning.set()
        for _ in range(20):
            await REAL_SLEEP(0.01)
    monkeypatch.setattr(engine, "_settle", settle)

    async def go():
        t = asyncio.create_task(engine.ensure(m["id"], timeout=1))
        await planning.wait()
        engine.stop(m["id"])  # the Stop button; Delete does the same first
        await asyncio.gather(t, return_exceptions=True)
    run(go())
    assert not state["starts"] and m["id"] not in engine.PROCS, "the model the user stopped was loaded all the same"
REAL_SLEEP = asyncio.sleep


def test_a_hanging_server_is_unloaded(server, run, monkeypatch, tmp_path):  # noqa: F811
    """A model server that accepts connections and never answers gives its memory back after the idle time (at most half an hour later)."""
    port = server(lambda h: time.sleep(4))
    m = engine.upsert({"name": "Hangs", "gguf": str(tmp_path / "x.gguf")})
    c = config.load()
    next(e for e in c["engines"] if e["id"] == m["id"])["port"] = port
    config.save(c)
    p = FakeProc()
    clock = {"t": time.time()}
    fake_time = type("T", (), {"time": staticmethod(lambda: clock["t"]), "sleep": time.sleep})
    monkeypatch.setattr(engine, "time", fake_time)
    monkeypatch.setattr(engine, "LOGS", tmp_path)
    monkeypatch.setattr(engine.httpx, "Timeout", lambda *_a, **_k: REAL_TIMEOUT(0.1, connect=0.3))
    engine.PROCS[m["id"]] = p
    engine.touch(m["id"])
    try:
        for _ in range(24):  # four hours without a request, looked at every ten minutes
            clock["t"] += 600
            run(engine.idle_check())
        assert p.terminated, "after four hours without a request it still holds the graphics memory"
    finally:
        engine.PROCS.pop(m["id"], None)
        engine.remove(m["id"])
REAL_TIMEOUT = engine.httpx.Timeout


def test_a_model_another_program_uses_is_not_idle(server, run, monkeypatch, tmp_path):  # noqa: F811
    """A model that another Flintbox program used seconds ago is not idle, so the program that started it must not unload it."""
    def model(h):
        chat(h)
        if h.command == "POST":
            return reply(h, 200, b'data: {"choices":[{"delta":{"content":"hello"}}]}\n\ndata: [DONE]\n\n', "text/event-stream")
        reply(h, 200, [{"id": 0, "is_processing": False}] if h.path == "/slots" else {"status": "ok", "data": []})
    m = engine.upsert({"name": "Shared", "gguf": str(tmp_path / "x.gguf")})
    c = config.load()
    next(e for e in c["engines"] if e["id"] == m["id"])["port"] = server(model)
    config.save(c)
    engine.upsert({"id": m["id"]})
    monkeypatch.setattr(engine, "LOGS", tmp_path)
    p = engine.PROCS[m["id"]] = FakeProc()
    engine.LAST_USED[m["id"]] = time.time() - 21 * 60  # this program's own last request
    code = textwrap.dedent(f"""
        import asyncio
        from flintbox import config, engine, llm
        p = config.get_provider(config.load(), "flintbox-engine-{m['id']}")
        print(asyncio.run(llm.LLM(p, "").complete([{{"role": "user", "content": "hi"}}]))["content"])""")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, timeout=60,
                       env={**os.environ, "FLINTBOX_HOME": str(config.DATA_DIR), "CUDA_VISIBLE_DEVICES": ""})
    try:
        assert "hello" in r.stdout, r.stderr[-500:]
        run(engine.idle_check())
        assert not p.terminated, "unloaded a second after the other program's request"
    finally:
        engine.PROCS.pop(m["id"], None)
        engine.remove(m["id"])


def test_polystrata_ends_completely_when_its_entry_is_gone(poly, run):  # noqa: F811
    """The engine under PolyStrata's server ends with it, also when another program deleted the model from the list."""
    eid = install().result["engine"]
    run(engine.ensure(eid))
    import httpx
    child = httpx.get(f"http://127.0.0.1:{engine.get(eid)['port']}/health", trust_env=False).json()["child"]
    c = config.load()
    c["engines"] = [e for e in c["engines"] if e["id"] != eid]  # Delete in another Flintbox program
    config.save(c)
    assert engine.get(eid) is None
    engine.stop(eid)
    time.sleep(0.5)
    alive = str(child) in subprocess.run(["tasklist", "/FI", f"PID eq {child}", "/NH"], capture_output=True, text=True).stdout
    if alive:
        subprocess.run(["taskkill", "/PID", str(child), "/F"], capture_output=True)  # started by this test
    assert not alive, "the engine process goes on and keeps the graphics memory; nobody knows it any more"


def test_one_lost_model_file_does_not_block_polystrata(poly, tmp_path):  # noqa: F811
    """A model whose file the user moved away must not keep every other PolyStrata model from being installed or updated."""
    a = install()
    assert a.status == "done", a.error
    setup = source_zip()
    # the user's own file, used where it is; later deleted
    term = polystrata.program() / "terminal"
    (term / "strata-qwen36-mine.json").write_text(json.dumps({"exe": "x", "args": ["--model", str(tmp_path / "gone.gguf"), "--max-context", "32768"],
                                                              "display_name": "Mine", "port": 8131}))
    import tests.test_polystrata as tp
    strict = tp.SETUP.replace('        gguf = Path(arg("--custom-gguf"))\n', '        gguf = Path(arg("--custom-gguf"))\n'
                              '        if not gguf.exists(): ev("error", message="no such file: " + str(gguf), exit_code=1); ev("done", exit_code=1, run_config=None); sys.exit(1)\n')
    assert strict != tp.SETUP and setup
    poly.update(NEWER, data=source_zip({"terminal/setup.py": strict}))
    polystrata._release["t"] = 0
    t = install()  # any model, with the new release
    t = install() if t.status != "done" else t  # and again
    assert t.status == "done", f"no PolyStrata model can be installed any more: {t.error}"


def test_the_ranking_model_survives_the_idle_check_while_it_loads(run, monkeypatch, tmp_path):
    """The idle check must not stop the ranking model while the first search waits for it to load."""
    monkeypatch.setattr(rerank, "installed", lambda: True)
    monkeypatch.setattr(engine, "find", lambda force=False: {"server": "x", "dir": str(tmp_path)})
    monkeypatch.setattr(engine, "LOGS", tmp_path)
    p, up = FakeProc(), {"n": 0}
    monkeypatch.setattr(rerank.subprocess, "Popen", lambda *a, **k: p)

    async def healthy(port, timeout=2):
        up["n"] += 1
        if up["n"] == 2:
            rerank.idle_check()  # engine.idle_loop, every 30 seconds
        return up["n"] > 3 and p.poll() is None
    monkeypatch.setattr(engine, "_healthy", healthy)
    monkeypatch.setattr(rerank, "_s", {"p": None, "url": "", "key": "", "used": 0.0, "off_until": 0.0})
    try:
        ok = run(rerank._up())
    except RuntimeError as e:
        ok = str(e)
    assert ok is True, f"stopped while loading: {ok}"


def test_two_programs_start_a_model_at_the_same_moment(fake, run, monkeypatch, server):  # noqa: F811
    """When another Flintbox program starts the same model while this one still plans, this one waits for it and uses it."""
    state, m = fake
    began = {}
    plan, own = engine.make_plan, engine._healthy

    def other(h):  # the other program's llama-server: loads for a second, then answers
        ready = time.time() - began["t"] > 1
        reply(h, *((200, {"status": "ok"}) if h.path == "/health" and ready else (503, {"error": "Loading model"}) if not ready else
                   (200, [] if h.path == "/slots" else {"data": [{"id": m["alias"]}]})))

    def planned(*a, **k):
        if not began:
            began["t"] = time.time()
            server(other, m["port"])
        return plan(*a, **k)

    def start(mm, p):  # the port is taken: llama-server ends at once
        state["starts"].append(mm["id"])
        engine.PROCS[mm["id"]], engine.PLANS[mm["id"]] = FakeProc(alive=False), p or {}
        return engine.PROCS[mm["id"]]

    async def healthy(p, timeout=2):
        return await REAL_HEALTHY(p, timeout)
    monkeypatch.setattr(engine, "make_plan", planned)
    monkeypatch.setattr(engine, "_start", start)
    monkeypatch.setattr(engine, "_healthy", healthy)
    monkeypatch.setattr(engine.asyncio, "sleep", REAL_SLEEP)
    assert own
    err = ""
    try:
        r = run(engine.ensure(m["id"], timeout=8))
    except RuntimeError as e:
        r, err = {}, str(e).splitlines()[0]
    assert r.get("running"), f"an error, although the model answers a second later: {err}"


@pytest.mark.parametrize("what", ["settings", "delete"])
def test_changing_a_model_that_runs_in_another_program(fake, monkeypatch, what):  # noqa: F811
    """Like Stop, Delete and new settings must not claim success while another program goes on running the model as it was."""
    from fastapi.testclient import TestClient

    from flintbox import auth
    from flintbox.server import app
    _, m = fake

    async def healthy(port, timeout=2):
        return True  # started by Flintbox Serve

    async def stranger(m):
        return False  # it knows the model's key
    monkeypatch.setattr(engine, "_healthy", healthy)
    monkeypatch.setattr(engine, "_stranger", stranger)
    c = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())
    u = f"/api/engine/models/{m['id']}"
    r = c.delete(u) if what == "delete" else c.patch(u, json={"ctx": 65536})
    assert r.status_code == 409 or "another" in r.text, \
        f"{r.status_code} {r.text[:60]}: " + ("it is gone from the list, but still holds the graphics memory" if what == "delete"
                                              else "the connection now promises 65536 tokens, the running server has 16384")


def test_a_model_of_another_program_with_a_lowered_context(fake, run, monkeypatch, server, workspace):  # noqa: F811
    """A long conversation is shortened to the context the model really has, also when another Flintbox program started it."""
    from flintbox import store
    from flintbox.agent import Agent, _est
    _, m = fake
    prof = {**mp.profile(""), "ctx_train": 8192}
    monkeypatch.setattr(mp, "profile", lambda p: prof)
    m = engine.upsert({"id": m["id"], "ctx": 32768})
    real = engine.make_plan(m)["ctx"]
    assert real == 8192  # what the other program's plan gave it

    def model(h):  # as llama-server does it
        body = chat(h)
        if h.command != "POST":
            return reply(h, 200, {"/health": {"status": "ok"}, "/slots": [], "/props": {"default_generation_settings": {"n_ctx": real}, "n_ctx": real}}.get(
                h.path, {"data": [{"id": m["alias"], "meta": {"n_ctx": real}}]}))
        size = _est(json.loads(body)["messages"])
        if size > real:
            return reply(h, 400, {"error": {"code": 400, "message": f"request ({size} tokens) exceeds the available context size ({real} tokens)"}})
        reply(h, 200, b'data: {"choices":[{"delta":{"content":"fine"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n', "text/event-stream")
    server(model, m["port"])
    monkeypatch.setattr(engine, "_healthy", REAL_HEALTHY)
    before = copy.deepcopy(config.load())
    config.save({**before, "active": {"provider": engine.provider_id(m["id"]), "model": m["alias"]}})
    try:
        s = store.create_session(str(workspace), "test")

        async def emit(_ev):
            return None
        a = Agent(s["id"], emit)
        monkeypatch.setattr(a, "active_tools", lambda: [])
        monkeypatch.setattr(a, "system_prompt", lambda: "You help.")
        for i in range(10):
            store.add_message(s["id"], {"role": "user", "content": f"question {i} " + "word " * 500}, 0)
            store.add_message(s["id"], {"role": "assistant", "content": f"answer {i} " + "word " * 500}, 0)
        final = run(a.run_turn("and now?"))
    finally:
        config.save(before)
    assert final == "fine", f"the user gets: {final}"


def test_two_models_of_one_repository(run, monkeypatch, tmp_path):
    """A second download from the same repository does not claim that another Flintbox program is in its way."""
    monkeypatch.setattr(hub, "MODELS_DIR", tmp_path)

    async def tree(*_a, **_k):
        return []

    async def size(*_a):
        return 4

    async def get(_c, url, part, _size, _t, report, headers=None):
        await asyncio.sleep(1.5)
        part.write_bytes(b"GGUF")
        report(4)
    monkeypatch.setattr(hub, "_tree", tree)
    monkeypatch.setattr(hub, "_size", size)
    monkeypatch.setattr(hub, "_get", get)

    async def go():
        ts = [hub.start_file_download("some/repo", [f"m-{q}.gguf"]) for q in ("Q4_K_M", "Q8_0")]
        await asyncio.sleep(0.7)
        says = [t.detail for t in ts]
        await asyncio.wait([t._task for t in ts])
        assert [t.status for t in ts] == ["done", "done"], [t.error for t in ts]
        return says
    says = run(go())
    assert not any("another Flintbox program" in x for x in says), says


def test_two_programs_fetch_the_ranking_model(monkeypatch, tmp_path):
    """Two programs that fetch the same file at once must not mix it up: both end with the right file."""
    import hashlib
    data = os.urandom(3 << 20)
    monkeypatch.setattr(rerank, "MODEL", {"repo": "a/b", "path": "r.gguf", "lfs": {"size": len(data), "oid": hashlib.sha256(data).hexdigest()}})
    monkeypatch.setattr(rerank, "FOLDER", tmp_path)

    async def get(_c, _url, part, size, t, report, headers=None):  # hub._get: appends what comes, from where the file ends
        have = part.stat().st_size if part.exists() else 0
        with open(part, "ab" if have else "wb") as fh:
            for i in range(have, size, 1 << 18):
                fh.write(data[i:i + (1 << 18)])
                fh.flush()
                await asyncio.sleep(0.03)
    monkeypatch.setattr(hub, "_get", get)

    async def go():
        a = rerank.start_download()
        await asyncio.sleep(0.12)
        tasks.TASKS.pop(a.id)  # the other program does not see this one's list
        b = rerank.start_download()
        await asyncio.wait([a._task, b._task])
        return a, b
    a, b = asyncio.run(go())
    assert (a.status, b.status) == ("done", "done") and rerank.path().read_bytes() == data, [a.error, b.error]


def test_a_model_left_by_a_killed_program(tmp_path):
    """A model server whose Flintbox was killed belongs to no program any more: Delete must work, not point to another program."""
    from fastapi.testclient import TestClient

    from flintbox import auth
    from flintbox.server import app
    m = engine.upsert({"name": "Left", "gguf": str(tmp_path / "x.gguf")})
    srv = tmp_path / "srv.py"
    srv.write_text(textwrap.dedent("""
        import json, sys
        from http.server import BaseHTTPRequestHandler, HTTPServer
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"data": []}).encode())
        HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()"""))
    code = textwrap.dedent(f"""
        import asyncio, os, sys
        from flintbox import engine
        engine.auto_mem = lambda m: False
        engine._args = lambda m, plan=None: [sys.executable, {str(srv)!r}, str(m["port"])]
        engine.env = lambda: dict(os.environ)
        asyncio.run(engine.ensure({m['id']!r}))
        print(engine.PROCS[{m['id']!r}].pid, flush=True)
        os._exit(1)""")
    Path(m["gguf"]).write_bytes(b"GGUF")
    r = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=ROOT, timeout=60,
                       env={**os.environ, "FLINTBOX_HOME": str(config.DATA_DIR), "CUDA_VISIBLE_DEVICES": ""})
    pid = int(r.stdout.split()[-1])
    try:
        a = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers()).delete(f"/api/engine/models/{m['id']}")
        assert a.status_code == 200, f"{a.status_code} {a.text} - but no other Flintbox program runs"
    finally:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"] if os.name == "nt" else ["kill", "-9", str(pid)], capture_output=True)
        engine.remove(m["id"])


def test_only_the_server_of_a_program_that_is_gone_is_ended():
    """Neither the server of a program that still runs is ended, nor another process that has got the number of an ended server."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    f = engine.USED / "left.json"
    try:
        engine._remember("left", p.pid)
        assert not engine.end_left("left") and p.poll() is None  # this program runs
        r = json.loads(f.read_text())
        f.write_text(json.dumps({**r, "by_born": r["by_born"] + 1, "born": r["born"] + 1}))
        assert not engine.end_left("left") and p.poll() is None  # not the server any more
        f.write_text(json.dumps({**r, "by_born": 0}))
        assert not engine.end_left("left") and p.poll() is None  # not known who started it
        f.write_text(json.dumps({**r, "by_born": r["by_born"] + 1}))
        assert engine.end_left("left") and p.wait(5) is not None and not f.exists()
    finally:
        p.kill()
        f.unlink(missing_ok=True)
    assert not engine.end_left("left") and not engine.end_left("never")


def test_no_false_alarm_about_a_finished_training(run, pod, monkeypatch):
    """A run whose work on the machine is over (stopped while the GGUF was exported here) must not be reported as going on there."""
    from flintbox import trainenv
    monkeypatch.setattr(trainenv, "ready", lambda: True)
    exporting = asyncio.Event()

    async def export(job):
        exporting.set()
        while job.status == "running":
            await asyncio.sleep(0.05)
    monkeypatch.setattr(train, "export_gguf", export)

    async def go():
        from flintbox import adapt
        job = adapt.start(cfg(add()))
        (train.job_out(job.id, job.cfg) / "merged").mkdir(parents=True, exist_ok=True)
        await asyncio.wait_for(exporting.wait(), 40)
        assert pod.stops(), text(job)  # the machine is off
        train.stop_job(job.id)
        await asyncio.wait_for(job.task, 10)
        train.JOBS_LIVE.clear()
        real = rented._pass_on_stop
        monkeypatch.setattr(rented, "_pass_on_stop", lambda j, patience=0: real(j, 0.1))  # 60 s
        pod.broken = 99
        before = len(text(job))
        rented.reattach()  # the next start of Flintbox
        if job.id in train.JOBS_LIVE:
            await asyncio.wait({train.JOBS_LIVE[job.id].task}, timeout=20)
        pod.broken = 0
        return text(job)[before:]
    said = run(go())
    assert "goes on there" not in said, said


def test_start_after_another_program_failed(fake, run, monkeypatch):
    """When another program's start of the model fails for want of memory, this program's start still tries again with more reserve."""
    state, m = fake
    asked = []

    async def loading(port):  # the other program's server: loads for a moment, then it is gone
        asked.append(port)
        return len(asked) < 3
    monkeypatch.setattr(engine, "_loading", loading)
    state["fail_oom"] = 1  # the card is full for this program's first try too
    try:
        r = run(engine.ensure(m["id"]))
    except Exception as e:  # noqa: BLE001
        r = {"error": f"{type(e).__name__}: {e}"}
    assert r.get("running"), f"the user gets: {r}"


def test_a_long_prompt_of_another_program(server, run, monkeypatch, tmp_path):
    """A model that reads a long prompt of another Flintbox program is busy, also when this program did not use it for half an hour."""
    m = engine.upsert({"name": "Shared", "gguf": str(tmp_path / "x.gguf")})
    m = set_port(m["id"], server(lambda h: time.sleep(1.5)))  # /slots is only answered between two parts of the prompt
    monkeypatch.setattr(engine, "LOGS", tmp_path)
    monkeypatch.setattr(engine.httpx, "Timeout", lambda *_a, **_k: REAL_TIMEOUT(0.3, connect=0.3))
    monkeypatch.setattr(engine.memplan, "gpus", lambda *_a: [{"name": "Fake", "free_mib": 300, "total_mib": 6144, "index": 0}])
    p = engine.PROCS[m["id"]] = FakeProc()
    engine.LAST_USED[m["id"]] = time.time() - 40 * 60  # this program's own last request
    engine.USED.mkdir(parents=True, exist_ok=True)
    f = engine.USED / f"{m['id']}.txt"
    f.write_text("1")  # the other program asked a minute ago
    os.utime(f, (time.time() - 60,) * 2)
    try:
        run(engine._evict_for({"id": "new"}, 5000))
        assert not p.terminated, "stopped for another model in the middle of the other program's request"
    finally:
        engine.PROCS.pop(m["id"], None)
        engine.LAST_USED.pop(m["id"], None)
        engine.remove(m["id"])


def test_a_larger_context_counts_at_once(run, server, monkeypatch, tmp_path):
    """After the context was raised and the model restarted, the conversation is not cut to the old, smaller context."""
    size = {"n": 8192}
    m = engine.upsert({"name": "Manual", "gguf": str(tmp_path / "x.gguf"), "ctx": 8192, "mem": "manual"})
    set_port(m["id"], server(lambda h: reply(h, 200, {"default_generation_settings": {"n_ctx": size["n"]}})))
    engine.PROCS[m["id"]], engine.PLANS[m["id"]] = FakeProc(), {}
    ask = lambda: run(llm.LLM(config.get_provider(config.load(), engine.provider_id(m["id"])), "").real_context())  # noqa: E731
    try:
        assert ask() == 8192
        engine.stop(m["id"])  # new settings, as PATCH /api/engine/models does it
        engine.upsert({"id": m["id"], "ctx": 32768})
        size["n"] = 32768
        engine.PROCS[m["id"]], engine.PLANS[m["id"]] = FakeProc(), {}
        got = ask()
        assert got == 32768, f"the conversation is fitted into {got} tokens, the model has 32768"
    finally:
        engine.PROCS.pop(m["id"], None)
        engine.PLANS.pop(m["id"], None)
        engine.remove(m["id"])


@pytest.mark.parametrize("what", ["my models", "polystrata"])
def test_other_ways_to_delete_a_running_model(fake, monkeypatch, tmp_path, what):
    """Deleting the model that another Flintbox program runs is refused everywhere, not only in the list of models."""
    from fastapi.testclient import TestClient

    from flintbox import auth, polystrata
    from flintbox.server import app
    _, m = fake

    async def healthy(port, timeout=2):
        return True

    async def stranger(m):
        return False
    monkeypatch.setattr(engine, "_healthy", healthy)
    monkeypatch.setattr(engine, "_stranger", stranger)
    c = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())
    if what == "my models":
        engine.upsert({"id": m["id"], "job": "20260101-000000-abcd"})
        r = c.delete("/api/mymodels/20260101-000000-abcd/deploy/gguf")
    else:
        monkeypatch.setattr(polystrata, "home", lambda: tmp_path)
        term = polystrata.program(tmp_path) / "terminal"
        term.mkdir(parents=True)
        conf = term / "strata-x.json"
        conf.write_text(json.dumps({"exe": "x", "args": ["--model", m["gguf"]], "port": 1}))
        engine.upsert({"id": m["id"], "kind": "polystrata", "strata": str(conf)})
        r = c.post("/api/polystrata/delete", json={"config": str(conf)})
    assert engine.get(m["id"]), f"{r.status_code} {r.text[:80]}: gone from every list, but the other program's server still holds the graphics memory"


@pytest.mark.parametrize("ends", ["it answers", "it fails"])
def test_two_programs_that_start_a_model_at_the_same_moment_load_it_once(run, monkeypatch, tmp_path, server, ends):
    """The second one waits for the first one's server, which does not answer yet; when that ends, it starts the model itself."""
    gguf = tmp_path / "x.gguf"
    gguf.write_bytes(b"GGUF")
    m = engine.upsert({"name": "Twice", "gguf": str(gguf), "mem": "manual"})
    sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
    program, model = subprocess.Popen(sleeper), subprocess.Popen(sleeper)
    started = []

    async def healthy(port, timeout=2):
        return answers["now"]

    async def no(*_a):
        return False
    answers, asked, elsewhere = {"now": False}, asyncio.Event(), engine._elsewhere

    def seen(m):
        asked.set()
        return elsewhere(m)
    monkeypatch.setattr(engine, "_elsewhere", seen)
    monkeypatch.setattr(engine, "LOGS", tmp_path)
    monkeypatch.setattr(engine, "_healthy", healthy)
    monkeypatch.setattr(engine, "_loading", no)
    monkeypatch.setattr(engine, "_stranger", no)
    monkeypatch.setattr(engine, "_better_place", no)
    monkeypatch.setattr(engine, "_args", lambda m, plan: started.append(1) or sleeper)
    engine.USED.mkdir(parents=True, exist_ok=True)
    (engine.USED / f"{m['id']}.json").write_text(json.dumps({"by": program.pid, "by_born": engine._born(program.pid), "pid": model.pid,
                                                             "born": engine._born(model.pid), "port": m["port"]}), encoding="utf-8")

    async def go():
        t = asyncio.create_task(engine.ensure(m["id"], 20))
        log = tmp_path / f"engine-{m['id']}.log"
        await asyncio.wait_for(asked.wait(), 20)  # it has seen the other one's start
        await asyncio.sleep(.6)
        assert not t.done() and m["id"] not in engine.PROCS
        assert "$ " not in log.read_text("utf-8")  # it is the other one's log
        if ends == "it answers":
            answers["now"] = True
        else:
            model.kill()
            model.wait()
            while m["id"] not in engine.PROCS:
                await asyncio.sleep(.05)
            answers["now"] = True
        return await t
    try:
        r = run(go())
        assert r["running"] and r["started"] == (ends == "it fails")
    finally:
        engine.stop(m["id"])
        engine.remove(m["id"])
        for p in (program, model):
            p.kill()
            p.wait()
