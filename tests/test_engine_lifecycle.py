"""Starting, stopping, planning and downloading models: regressions."""
from __future__ import annotations
import asyncio
import http.server
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
import httpx
import pytest
from flintbox import config, connect, engine, hub, llm, polystrata
from flintbox import memplan as mp
from tests.test_engine_memory import FakeProc, fake, moe_mtp  # noqa: F401
from tests.test_memplan import META, write_gguf
from tests.test_polystrata import NEWER, install, poly, source_zip  # noqa: F401
from tests.test_quick_download import download, hf  # noqa: F401
MiB, GiB = mp.MiB, mp.GiB
REAL_START, REAL_HEALTHY, REAL_BUSY = engine._start, engine._healthy, engine._busy


@pytest.fixture
def server():
    """serve(fn) -> port; fn(handler) answers GET and POST."""
    made = []

    def serve(fn, port=0):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                fn(self)
            do_POST = do_GET

            def log_message(self, *a):
                pass
        s = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        made.append(s)
        return s.server_port
    yield serve
    for s in made:
        s.shutdown()
        s.server_close()


def reply(h, code, body, kind="application/json"):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    h.send_response(code)
    h.send_header("Content-Type", kind)
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


def test_an_empty_ram_setting_means_the_default(fake, run):  # noqa: F811
    _, m = fake
    cfg = config.load()
    cfg["engine"]["ram_keep_gib"] = None  # what PUT /api/engine/settings stores for an emptied field
    config.save(cfg)
    try:
        r = err = None
        try:
            r = run(engine.ensure(m["id"]))
        except TypeError as e:
            err = e
        assert err is None and r["running"], f"the model does not start: {err}"
    finally:
        cfg["engine"].pop("ram_keep_gib")
        config.save(cfg)


def test_a_model_that_is_still_loading_is_not_stopped_for_another_one(fake, run, monkeypatch):  # noqa: F811
    state, a = fake
    b = engine.upsert({"name": "Second", "gguf": a["gguf"], "ctx": 4096})
    start = engine._start
    first = {}

    def slow(m, plan):
        p = start(m, plan)
        if m["id"] == a["id"]:
            state["healthy"].discard(m["port"])  # loading
            first["p"] = p
        return p
    monkeypatch.setattr(engine, "_start", slow)

    async def go():
        ta = asyncio.create_task(engine.ensure(a["id"]))
        while "p" not in first:
            await asyncio.sleep(0)
        state["free"] = 800
        await engine.ensure(b["id"])
        killed = first["p"].terminated
        state["healthy"].add(a["port"])
        await asyncio.gather(ta, return_exceptions=True)
        return killed
    assert run(go()) is False, "starting B killed A while a request was waiting for A to load"


def test_a_server_too_busy_to_answer_counts_as_busy(server, monkeypatch):
    def slow(h):  # llama-server answers /slots between two batches of the prompt
        time.sleep(3)
        try:
            reply(h, 200, [{"id": 0, "is_processing": True}])
        except OSError:
            pass
    monkeypatch.setattr(engine, "get", lambda eid: {"id": eid, "port": server(slow), "key": "k"})
    assert asyncio.run(engine._busy("x")) is True


def test_stop_while_loading_stays_stopped(moe_mtp, run, monkeypatch):  # noqa: F811
    state, m, _ = moe_mtp
    start = engine._start

    def slow(m, plan):
        p = start(m, plan)
        state["healthy"].discard(m["port"])
        return p
    monkeypatch.setattr(engine, "_start", slow)

    async def go():
        t = asyncio.create_task(engine.ensure(m["id"], timeout=1))
        while m["id"] not in engine.PROCS:
            await asyncio.sleep(0)
        engine.stop(m["id"])  # the Stop button
        await asyncio.wait({t}, timeout=1.5)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
    run(go())
    assert len(state["starts"]) == 1 and m["id"] not in engine.NO_MTP, \
        f"started {len(state['starts'])} times; drafting switched off: {m['id'] in engine.NO_MTP}"


def test_a_slow_start_never_leaves_two_servers(fake, run, monkeypatch, tmp_path):  # noqa: F811
    state, m = fake
    (tmp_path / f"engine-{m['id']}.log").write_text("$ old start\nCUDA error: out of memory\n\n$ this start\nloading\n")
    procs, start = [], engine._start

    def slow(m, plan):
        p = start(m, plan)
        state["healthy"].discard(m["port"])
        procs.append(p)
        return p
    monkeypatch.setattr(engine, "_start", slow)
    with pytest.raises(RuntimeError):
        run(engine.ensure(m["id"], timeout=0.2))
    assert sum(p.poll() is None for p in procs) <= 1, f"{len(procs)} servers run, only the last one is known"


def test_a_model_another_program_is_loading_is_waited_for(fake, run, monkeypatch, server):  # noqa: F811
    state, m = fake
    calls = {"n": 0}

    def loading(h):
        if h.path == "/health":
            calls["n"] += 1
            return reply(h, 503 if calls["n"] < 4 else 200, {"error": {"message": "Loading model"}})
        reply(h, 200, [] if h.path == "/slots" else {"data": [{"id": m["alias"]}]})
    port = server(loading)
    cfg = config.load()
    next(e for e in cfg["engines"] if e["id"] == m["id"])["port"] = port
    config.save(cfg)
    monkeypatch.setattr(engine, "_healthy", REAL_HEALTHY)
    run(engine.ensure(m["id"], timeout=10))
    assert state["starts"] == [], "a second llama-server was started on the port that is in use"


def test_a_stranger_on_the_port_is_not_taken_for_the_model(fake, run, monkeypatch, server):  # noqa: F811
    state, m = fake

    def stranger(h):  # another Windows account's Flintbox: healthy, with another key
        reply(h, *((200, {"status": "ok"}) if h.path == "/health" else (401, {"error": "Invalid API Key"})))
    port = server(stranger)
    cfg = config.load()
    next(e for e in cfg["engines"] if e["id"] == m["id"])["port"] = port
    config.save(cfg)
    monkeypatch.setattr(engine, "_healthy", REAL_HEALTHY)
    try:
        r = run(engine.ensure(m["id"], timeout=2))
    except RuntimeError:
        return  # saying so is fine
    assert engine.get(m["id"])["port"] != port, f"reported as running: {r}"


def test_two_cards_are_both_used():
    n = 40
    prof = {"n_layer": n, "n_embd": 4096, "vocab": 32000, "ctx_train": 65536, "moe": False, "n_experts": 0, "dense": [900 * MiB] * n,
            "experts": [0] * n, "embd": 400 * MiB, "ple": 0, "output": 400 * MiB, "other": 0, "kv_full": 1000, "kv_swa": 0, "window": 0,
            "attn_layers": n, "recurrent": False, "arch": "t", "file_bytes": 0}
    cards = [{"index": i, "name": "Fake 24 GB", "total_mib": 24576, "free_mib": 24000, "used_mib": 0, "display": False} for i in (0, 1)]
    mpatch = pytest.MonkeyPatch()
    try:
        mpatch.setattr(mp, "profile", lambda p: prof)
        mpatch.setattr(mp, "gpus", lambda *_a: cards)
        mpatch.setattr(mp, "ram", lambda: {"total": 64 * GiB, "available": 48 * GiB})
        mpatch.setattr(engine, "find", lambda force=False: {"server": "x", "devices": ["CUDA0: a", "CUDA1: b"], "flags": ["--fit"], "dir": "", "gpu_dir": ""})
        p = engine.make_plan({"id": "x", "gguf": "x.gguf", "ctx": 8192})
    finally:
        mpatch.undo()
    assert p is None or p["mode"] == "gpu", f"36 GB model on 2 x 24 GB: only {p.get('layers')} of {n} layers on the cards"


def test_the_vulkan_build_is_asked_for_its_work_memory_too(moe_mtp, monkeypatch, tmp_path):  # noqa: F811
    _, m, found = moe_mtp
    found["devices"] = ["Vulkan0: Fake"]
    before = engine.make_plan(m)
    (tmp_path / f"llama-fit-params{engine.EXE}").write_bytes(b"")
    monkeypatch.setattr(engine, "find", lambda force=False: {**found, "server": str(tmp_path / f"llama-server{engine.EXE}")})
    monkeypatch.setattr(engine, "_needs", {})
    monkeypatch.setattr(engine.subprocess, "run", lambda *a, **k: type("R", (), {
        "stdout": f"Vulkan0 {before['gpu']['total_mib']} 0 900 \nHost 22002 0 37 \n"})())
    assert engine.make_plan(m)["ncmoe"] > before["ncmoe"], "900 MiB more work memory did not change the plan"


def test_the_llama_server_search_never_shows_a_half_result(monkeypatch, tmp_path):
    (tmp_path / f"llama-server{engine.EXE}").write_bytes(b"")
    monkeypatch.setattr(engine, "_candidate_dirs", lambda: [(tmp_path, "setting")])
    monkeypatch.setattr(engine, "_devices", lambda *_a: ["CUDA0: Fake"])
    monkeypatch.setattr(engine, "_flags", lambda *_a: ["--cache-ram", "--fit"])
    monkeypatch.setattr(engine, "_found", {})
    seen, others = [], []

    def version(*_a, **_k):  # meanwhile another thread asks
        others.append(threading.Thread(target=lambda: seen.append(dict(engine.find()))))
        others[-1].start()
        time.sleep(0.1)
        return type("R", (), {"stdout": "version: 1", "stderr": ""})()
    monkeypatch.setattr(engine.subprocess, "run", version)
    engine.find()
    for t in others:
        t.join(5)
    assert seen
    assert all("flags" in f for f in seen), "a start in this moment is planned as if llama-server knew no switch"


def test_a_lowered_context_reaches_the_conversation(fake, run, monkeypatch):  # noqa: F811
    _, m = fake
    prof = {**mp.profile(""), "ctx_train": 8192}
    monkeypatch.setattr(mp, "profile", lambda p: prof)
    engine.upsert({"id": m["id"], "ctx": 32768})
    plan = run(engine.ensure(m["id"]))["plan"]
    got = llm.LLM(config.get_provider(config.load(), engine.provider_id(m["id"])), "").context_length
    assert got <= plan["ctx"], f"the server has {plan['ctx']} tokens, the conversation is built for {got}"


def test_extra_flags_take_a_path_with_spaces(fake):  # noqa: F811
    _, m = fake
    path = r"C:\Users\Kiss Anna\models\mmproj.gguf"
    a = engine._args({**m, "extra": f'--mmproj "{path}"'})
    assert path in a, a[-3:]


def test_the_kv_cache_of_mla_models_has_keys_and_values(tmp_path):
    p = mp.profile(write_gguf(tmp_path / "mla.gguf", {
        **META, "block_count": 1, "attention.head_count_kv": 1, "attention.kv_lora_rank": 512, "attention.key_length": 576,
        "attention.value_length": 512, "rope.dimension_count": 64}, [("token_embd.weight", [64, 100]), ("blk.0.attn_kv_a_mqa.weight", [64, 576])]))
    assert p["kv_full"] == 576 + 512


def test_the_local_engine_is_never_asked_through_a_proxy(server, monkeypatch):
    def model(h):
        h.rfile.read(int(h.headers.get("Content-Length") or 0))
        reply(h, 200, b'data: {"choices":[{"delta":{"content":"hello"}}]}\n\ndata: [DONE]\n\n', "text/event-stream")
    seen = []

    def proxy(h):
        seen.append(h.path)
        reply(h, 502, {"error": "no route"})
    port = server(model)
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{server(proxy)}")
    for k in ("NO_PROXY", "no_proxy", "ALL_PROXY"):
        monkeypatch.delenv(k, raising=False)
    m = llm.LLM({"id": "x", "base_url": f"http://127.0.0.1:{port}/v1", "models": ["m"]}, "m")
    try:
        text = asyncio.run(m.complete([{"role": "user", "content": "private"}]))["content"]
    except llm.LLMError as e:
        text = str(e)
    assert text == "hello" and not seen, f"the conversation went to the proxy: {seen} {text}"


def test_a_model_on_the_cpu_is_not_stopped_for_graphics_memory(fake, run):  # noqa: F811
    state, m = fake
    other = engine.upsert({"name": "On the CPU", "gguf": m["gguf"], "ctx": 4096})
    engine.PROCS[other["id"]] = FakeProc()
    engine.PLANS[other["id"]] = {"mode": "cpu", "gpu": {"total_mib": 0}, "moe_cache_mib": 0}
    run(engine.ensure(m["id"]))
    assert other["id"] in engine.PROCS, "it was stopped, although that frees no graphics memory"


def test_stop_says_when_the_model_runs_in_another_program(fake, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    from flintbox import auth
    from flintbox.server import app
    _, m = fake

    async def healthy(port, timeout=2):
        return True  # started by Flintbox Serve, for example
    monkeypatch.setattr(engine, "_healthy", healthy)
    r = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers()).post(f"/api/engine/models/{m['id']}/stop")
    assert not (r.status_code == 200 and r.json() == {"ok": True}), "reported as stopped, but it still runs"


def test_new_openai_models_can_be_connected(server):
    def openai(h):
        body = json.loads(h.rfile.read(int(h.headers.get("Content-Length") or 0)) or b"{}")
        if h.path == "/v1/models":
            return reply(h, 200, {"data": [{"id": "gpt-5"}]})
        if "max_tokens" in body:
            return reply(h, 400, {"error": {"message": "Unsupported parameter: 'max_tokens' is not supported with this model. "
                                                       "Use 'max_completion_tokens' instead.", "code": "unsupported_parameter"}})
        reply(h, 200, {"choices": [{"message": {"content": "OK"}}]})
    r = asyncio.run(connect.test(f"http://127.0.0.1:{server(openai)}/v1", "key", "gpt-5"))
    assert r["ok"], r.get("error")


def test_a_download_is_compared_with_the_published_checksum(hf, monkeypatch):  # noqa: F811
    from tests.test_quick_download import DATA, REPO
    name = "Tiny-1B-Q4_K_M.gguf"
    hf[f"/api/models/{REPO}/tree/main"] = [{"type": "file", "path": name, "size": len(DATA), "lfs": {
        "oid": __import__("hashlib").sha256(DATA).hexdigest(), "size": len(DATA)}}]
    dest = hub.MODELS_DIR / REPO.replace("/", "__")
    dest.mkdir(parents=True)
    # the first half came yesterday, from the version of the file before the author replaced it
    (dest / (name + ".part")).write_bytes(b"OLD!" * 500)
    real = hub.httpx.AsyncClient

    def ranged(req):
        if "/resolve/" not in req.url.path:
            return httpx.Response(200, json=hf.get(req.url.path, []))
        at = int(req.headers.get("range", "bytes=0-")[6:-1])
        return httpx.Response(206 if at else 200, content=b"" if req.method == "HEAD" else DATA[at:], headers={"x-linked-size": str(len(DATA))})
    from tests.test_quick_download import _REAL
    monkeypatch.setattr(hub.httpx, "AsyncClient", lambda **kw: _REAL(transport=httpx.MockTransport(ranged), **kw))
    assert real
    t = download([name])
    assert t.status == "failed" or (dest / name).read_bytes() == DATA, "a mixed file is reported as done"


def test_the_small_first_part_of_a_split_model_is_downloaded():
    files = [{"path": f"Q4_K_M/Big-Q4_K_M-0000{i}-of-00003.gguf", "size": s} for i, s in ((1, 6_000_000), (2, 49e9), (3, 30e9))]
    got = hub.gguf_quants(files)[0]["files"]
    assert len(got) == 3, got


def test_a_failed_file_list_is_not_remembered(monkeypatch):
    answers = [httpx.Response(429), httpx.Response(200, json=[{"type": "file", "path": "a.gguf", "size": 1}])]

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: answers.pop(0))) as c:
            hub._tree_cache.clear()
            try:
                await hub._tree(c, "a/b")
            except httpx.HTTPError:
                pass
            return await hub._tree(c, "a/b") if answers else []
    assert len(asyncio.run(go())) == 1, "for an hour the repository looks empty"


@pytest.mark.parametrize("host", ["0.0.0.0", "0.0.0.0:11434"])
def test_ollamas_own_listen_address_is_understood(host, tmp_path):
    out = subprocess.run([sys.executable, "-c", "from flintbox import hub; print(hub.OLLAMA)"], capture_output=True, text=True,
                         env={**os.environ, "OLLAMA_HOST": host, "FLINTBOX_HOME": str(tmp_path)}, cwd=Path(engine.__file__).parent.parent)
    assert out.stdout.strip() in ("http://127.0.0.1:11434", "http://localhost:11434"), out.stdout + out.stderr


@pytest.mark.parametrize("body, kind", [({"error": "Unexpected endpoint or method. (GET /models)"}, "application/json"), (b"<html></html>", "text/html")])
def test_host_and_port_are_enough(server, body, kind):
    def app(h):
        reply(h, *((200, {"data": [{"id": "m"}]}) if h.path == "/v1/models" else (200, body, kind)))
    r = asyncio.run(connect.test(f"127.0.0.1:{server(app)}", chat=False))
    assert r["base_url"].endswith("/v1") and r["models"] == ["m"], r


def test_a_dataset_without_the_named_column_ends_with_an_error(monkeypatch, capsys):
    import types

    from flintbox import hf_export
    read = {"n": 0}

    def rows():
        while read["n"] < 100_000:  # a real one has hundreds of millions
            read["n"] += 1
            yield {"content": "The text is in another column than the design says, which is easy to get wrong."}
    monkeypatch.setitem(sys.modules, "datasets", types.SimpleNamespace(load_dataset=lambda *a, **k: rows()))
    try:
        list(hf_export.hf_mix([{"name": "a/b", "field": "text"}], 1000))
    except Exception:  # noqa: BLE001 - saying so is right
        pass
    assert read["n"] < 100_000, f"the whole dataset was streamed without a word: {capsys.readouterr().out!r}"


def test_an_update_that_failed_is_finished_the_next_time(poly, run):  # noqa: F811
    eid = install().result["engine"]
    old = polystrata.program()
    good = source_zip({"new.txt": "x"})
    poly.update(NEWER, data=source_zip({"terminal/setup.py": "raise SystemExit(3)"}))
    polystrata._release["t"] = 0
    assert install("", "").status == "failed"
    from tests.test_polystrata import SETUP
    new = polystrata.program().parent / "PolyStrata-0.2.21-poly.1"
    (new / "terminal" / "setup.py").write_text(SETUP)  # what went wrong (network, disk space) is over
    assert good and install("", "").status == "done"
    shown = [m["config"] for m in run(polystrata.info())["models"]]
    assert engine.get(eid)["strata"] in shown and not old.exists(), f"shown {shown}, the entry uses {engine.get(eid)['strata']}"


@pytest.fixture
def export(monkeypatch, tmp_path):
    from flintbox import train
    out = tmp_path / "out"
    (out / "adapter").mkdir(parents=True)
    for j in ("j1", "j2"):
        (train.JOBS / j).mkdir(parents=True, exist_ok=True)
    state = {"fail": False}
    monkeypatch.setattr(train, "JOBS_LIVE", {})  # the stand-in below must not stay for the tests after this one

    class Job:
        def __init__(self, kind, cfg):
            self.id, self.cfg, self.status = "x1", cfg, "running"

        def save(self):
            pass

        def go(self, work):
            self.task = asyncio.create_task(work)
            return self

        async def run_cmds(self, cmds):
            for c in cmds:
                if "-c" in c:
                    Path(c[-1]).write_text(str(tmp_path), "utf-8")
                    continue
                f = Path(c[c.index("--outfile") + 1]) if "--outfile" in c else Path(c[2])
                f.write_bytes(b"half" if state["fail"] else b"complete")
                if state["fail"]:
                    self.status = "stopped"
                    return
            self.status = "done"
    for k, v in {"Job": Job, "_converter_setup": lambda: [], "converter_dir": lambda: tmp_path, "env_python": lambda: Path(sys.executable),
                 "job_info": lambda j: {"cfg": {"base_model": "a/b"}}, "job_out": lambda j, c=None: out, "save_job_cfg": lambda *a, **k: None}.items():
        monkeypatch.setattr(train, k, v)
    monkeypatch.setattr(engine, "base_gguf_dir", lambda: tmp_path)
    monkeypatch.setattr(engine, "GGUF_DIR", tmp_path / "none")
    monkeypatch.setattr(engine, "find", lambda force=False: {"server": "s", "quantize": "q"})
    monkeypatch.setattr(engine.shutil, "which", lambda n: None)

    def go(quant, jid="j1"):
        async def run():
            j = engine.start_export(jid, quant)
            await j.task
            return j
        return asyncio.run(run())
    yield state, go


def test_a_stopped_export_leaves_no_half_model(export):
    state, go = export
    state["fail"] = True
    go("Q8_0")
    state["fail"] = False
    assert go("Q8_0").status == "done"
    assert engine.base_gguf_path("a/b", "Q8_0").read_bytes() == b"complete", "the half file of the stopped export is used"


def test_an_export_keeps_the_f16_base_another_model_uses(export):
    _, go = export
    go("F16")
    f16 = engine.base_gguf_path("a/b", "F16")
    assert f16.exists() and any(m["gguf"] == str(f16) for m in engine.models())
    go("Q4_K_M", "j2")  # another training on the same base
    assert any(m["gguf"] == str(f16) for m in engine.models())
    assert f16.exists(), "the file of an existing engine model was deleted"


def test_a_model_with_missing_parts_is_not_offered(hf):  # noqa: F811
    d = hub.MODELS_DIR / "a__b"
    d.mkdir(parents=True)
    (d / "Big-Q4_K_M-00001-of-00002.gguf").write_bytes(b"GGUF")
    (d / "Big-Q4_K_M-00002-of-00002.gguf.part").write_bytes(b"x")
    assert hub.local_models() == []


@pytest.mark.parametrize("answer", ["404", "nothing"])
def test_a_model_moves_when_another_program_has_its_port(run, monkeypatch, tmp_path, answer):
    """Only a program that answered 200 to /health was noticed. Otherwise every start failed with "couldn't bind", for good."""
    import http.server
    import socket
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_a):
            pass
    if answer == "404":
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        port, close = web.server_port, web.shutdown
    else:  # bound, but not listening, like a port that Windows has reserved
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port, close = s.getsockname()[1], s.close
    (tmp_path / "x.gguf").write_bytes(b"GGUF")
    m = engine.upsert({"name": "Mine", "gguf": str(tmp_path / "x.gguf"), "mem": "manual"})
    c = config.load()
    next(e for e in c["engines"] if e["id"] == m["id"])["port"] = port
    config.save(c)
    started = []
    monkeypatch.setattr(engine, "_start", lambda m, plan: started.append(m["port"]) or type("P", (), {"poll": lambda self: None, "pid": 0})())

    async def up(m, p, timeout, plan):
        return {"running": True, "port": m["port"], "started": True, "plan": None}
    monkeypatch.setattr(engine, "_wait_up", up)
    try:
        r = run(engine.ensure(m["id"], timeout=10))
        now = engine.get(m["id"])["port"]
        assert now != port and started == [now] and r["port"] == now
        prov = next(p for p in config.load()["providers"] if p["id"] == engine.provider_id(m["id"]))
        assert prov["base_url"] == f"http://127.0.0.1:{now}/v1"
        started.clear()
        run(engine.ensure(m["id"], timeout=10))  # its port is free now: it stays there
        assert engine.get(m["id"])["port"] == now and started == [now]
    finally:
        close()
        engine.PROCS.pop(m["id"], None)
        engine.remove(m["id"])
