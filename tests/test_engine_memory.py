"""The engine's start logic around the memory plan, with a fake llama-server (nothing runs on the GPU)."""
import asyncio
import http.server
import socket
import threading
import time

import pytest

from flintbox import config, engine
from flintbox import memplan as mp

MiB, GiB = mp.MiB, mp.GiB


class FakeProc:
    def __init__(self, alive=True):
        self.alive = alive
        self.terminated = False

    def poll(self):
        return None if self.alive else 1

    def terminate(self):
        self.alive = False
        self.terminated = True

    def wait(self, *_):
        return 0

    def kill(self):
        self.alive = False


@pytest.fixture
def fake(monkeypatch, tmp_path):
    """An engine model, a fake card and a fake llama-server that 'starts' instantly."""
    gguf = tmp_path / "m.gguf"
    gguf.write_bytes(b"GGUF")
    prof = {"arch": "t", "name": "t", "n_layer": 40, "n_embd": 2048, "vocab": 32000, "ctx_train": 65536, "moe": True,
            "n_experts": 64, "dense": [50 * MiB] * 40, "experts": [400 * MiB] * 40, "embd": 100 * MiB, "ple": 0,
            "output": 100 * MiB, "other": MiB, "kv_full": 4 * 256 * 10, "kv_swa": 0, "window": 0, "attn_layers": 10,
            "file_bytes": 0, "recurrent": True}
    state = {"free": 6000, "starts": [], "healthy": set(), "fail_oom": 0, "after_start_free": None}
    monkeypatch.setattr(mp, "profile", lambda p: prof)
    monkeypatch.setattr(mp, "gpus", lambda *_a: [{"name": "Fake", "free_mib": state["free"], "total_mib": 6144,
                                                   "display": False, "used_mib": 0, "index": 0}])
    monkeypatch.setattr(mp, "holders", lambda *_a: [])
    monkeypatch.setattr(mp, "ram", lambda: {"total": 64 * GiB, "available": 48 * GiB})
    monkeypatch.setattr(engine, "find", lambda force=False: {"server": "llama-server", "devices": ["CUDA0: Fake"],
                                                            "flags": ["--moe-cache-mib", "--cache-ram", "--fit", "--device"],
                                                            "dir": str(tmp_path), "gpu_dir": ""})
    monkeypatch.setattr(engine, "env", lambda: {})
    monkeypatch.setattr(engine, "LOGS", tmp_path)

    def start(m, plan):
        state["starts"].append({"m": dict(m), "plan": plan, "args": engine._args(m, plan)})
        if state["fail_oom"]:
            state["fail_oom"] -= 1
            (tmp_path / f"engine-{m['id']}.log").write_text("CUDA error: out of memory")
            p = FakeProc(alive=False)
        else:
            p = FakeProc()
            state["healthy"].add(m["port"])
            if state["after_start_free"] is not None:
                state["free"] = state["after_start_free"].pop(0) if state["after_start_free"] else state["free"]
        engine.PROCS[m["id"]] = p
        engine.PLANS[m["id"]] = plan or {}
        return p

    async def healthy(port, timeout=2):
        return port in state["healthy"] and any(engine.get(e) and engine.get(e)["port"] == port and p.poll() is None
                                                for e, p in engine.PROCS.items())

    async def busy(eid):
        return False

    async def nosleep(*_a):
        return None

    monkeypatch.setattr(engine, "_start", start)
    monkeypatch.setattr(engine, "_healthy", healthy)
    monkeypatch.setattr(engine, "_busy", busy)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(engine.asyncio, "sleep", lambda s, *a: real_sleep(0))
    cfg = config.load()
    cfg["engines"] = []
    cfg.setdefault("engine", {})
    config.save(cfg)
    m = engine.upsert({"name": "Big MoE", "gguf": str(gguf), "ctx": 16384})
    yield state, m
    engine.PROCS.clear()
    engine.PLANS.clear()
    engine.LAST_USED.clear()
    engine.CPU_CHECK.clear()
    engine.FREED["t"] = 0.0


def test_new_engine_models_get_a_key_and_automatic_memory(fake):
    _, m = fake
    assert len(m["key"]) >= 24 and m["mem"] == "auto" and m["kv"] == "auto"
    prov = config.get_provider(config.load(), f"flintbox-engine-{m['id']}")
    assert prov["api_key"] == m["key"]


def test_the_key_never_shows_in_the_settings_screen(fake):
    _, m = fake
    masked = config.masked(config.load())
    assert all(e.get("key") in ("", config.MASK) for e in masked["engines"])
    back = config.unmask(masked, config.load())
    assert next(e for e in back["engines"] if e["id"] == m["id"])["key"] == m["key"]


def test_start_uses_the_plan(fake, run):
    state, m = fake
    r = run(engine.ensure(m["id"]))
    assert r["running"] and r["plan"]["mode"] == "moe"
    a = state["starts"][0]["args"]
    assert "--n-cpu-moe" in a and a[a.index("--fit") + 1] == "off" and "--cache-ram" in a
    assert "--api-key" not in a  # the key goes through the environment


def test_manual_memory_keeps_llama_cpp_fit(fake, run):
    state, m = fake
    engine.upsert({"id": m["id"], "mem": "manual"})
    run(engine.ensure(m["id"]))
    a = state["starts"][0]["args"]
    assert state["starts"][0]["plan"] is None and a[a.index("--fit") + 1] == "on"


def test_a_start_that_leaves_the_card_too_full_is_redone_with_more_reserve(fake, run):
    state, m = fake
    state["after_start_free"] = [60, 900]
    r = run(engine.ensure(m["id"]))
    assert len(state["starts"]) == 2
    assert state["starts"][1]["plan"]["reserve_mib"] > state["starts"][0]["plan"]["reserve_mib"]
    assert r["running"]


def test_out_of_memory_is_retried_then_falls_back_to_fit(fake, run):
    state, m = fake
    state["fail_oom"] = 2
    r = run(engine.ensure(m["id"]))
    assert r["running"] and len(state["starts"]) == 3
    assert state["starts"][2]["plan"] is None  # third try: llama.cpp's own --fit
    assert state["starts"][1]["plan"]["reserve_mib"] > state["starts"][0]["plan"]["reserve_mib"]


def test_idle_flintbox_models_make_room_for_a_new_one(fake, run, tmp_path):
    state, m = fake
    other = engine.upsert({"name": "Other", "gguf": m["gguf"], "ctx": 4096})
    engine.PROCS[other["id"]] = FakeProc()
    engine.LAST_USED[other["id"]] = time.time() - 3600
    state["free"] = 1500

    real_stop = engine.stop

    def stop(eid):
        real_stop(eid)
        state["free"] = 6000  # its VRAM comes back
    import flintbox.engine as e
    e.stop = stop
    try:
        r = run(engine.ensure(m["id"]))
    finally:
        e.stop = real_stop
    assert other["id"] not in engine.PROCS
    assert r["plan"]["budget_mib"] > 1500


def test_eviction_can_be_switched_off(fake, run):
    state, m = fake
    cfg = config.load()
    cfg["engine"]["evict"] = False
    config.save(cfg)
    other = engine.upsert({"name": "Other", "gguf": m["gguf"], "ctx": 4096})
    engine.PROCS[other["id"]] = FakeProc()
    state["free"] = 1500
    run(engine.ensure(m["id"]))
    assert other["id"] in engine.PROCS
    cfg["engine"]["evict"] = True
    config.save(cfg)


def test_idle_models_are_stopped(fake, run):
    state, m = fake
    run(engine.ensure(m["id"]))
    p = engine.PROCS[m["id"]]
    assert run(engine.idle_check(time.time() + 60)) == []
    assert run(engine.idle_check(time.time() + 21 * 60)) == [m["id"]]
    assert p.terminated and m["id"] not in engine.PROCS


def test_idle_unload_follows_the_model_and_the_setting(fake, run):
    state, m = fake
    engine.upsert({"id": m["id"], "idle_min": 0})
    run(engine.ensure(m["id"]))
    assert run(engine.idle_check(time.time() + 10 * 3600)) == []


def test_status_hides_the_key_and_shows_the_plan(fake, run):
    state, m = fake
    run(engine.ensure(m["id"]))
    st = next(x for x in run(engine.status()) if x["id"] == m["id"])
    assert "key" not in st and st["plan"]["mode"] == "moe"


@pytest.fixture
def moe_mtp(fake, monkeypatch):
    """The fake model with expert counts and a prediction layer, and a CUDA server that can cache and draft."""
    state, m = fake
    prof = {**mp.profile(""), "n_experts": 256, "experts_used": 8, "mtp": 450 * MiB}
    found = {**engine.find(), "flags": ["--moe-cache-mib", "--moe-cache-cpu-share", "--cache-ram", "--fit", "draft-mtp"]}
    monkeypatch.setattr(mp, "profile", lambda p: prof)
    monkeypatch.setattr(engine, "find", lambda force=False: found)
    monkeypatch.setattr(engine, "NO_MTP", set())
    return state, m, found


def test_drafting_and_the_expert_cache_are_planned_with_cuda(moe_mtp):
    _state, m, _found = moe_mtp
    p = engine.make_plan(m)
    assert p["mtp"] and p["moe_cache_mib"] > 0 and p["moe_cpu_share"] == mp.MOE_CPU_SHARE


def test_no_expert_cache_or_drafting_with_the_vulkan_build(moe_mtp):
    """Measured slower than none there."""
    _state, m, found = moe_mtp
    found["devices"] = ["Vulkan0: Fake"]
    p = engine.make_plan(m)
    assert not p["mtp"] and p["moe_cache_mib"] == 0


@pytest.mark.parametrize("own", [{"draft": "d.gguf"}, {"loras": [{"path": "x.gguf", "scale": 1}]},
                                 {"extra": "--spec-type draft-mtp"}])
def test_the_users_own_draft_or_adapter_turns_planned_drafting_off(moe_mtp, own):
    _state, m, _found = moe_mtp
    assert not engine.make_plan({**m, **own})["mtp"]


def test_prediction_layers_need_room_when_the_user_drafts_with_them(moe_mtp):
    _state, m, _found = moe_mtp
    base = engine.make_plan(m)
    assert engine.make_plan({**m, "extra": "--spec-type draft-mtp"})["reserve_mib"] == base["reserve_mib"] + 450


def test_a_server_that_cannot_draft_with_the_model_starts_without(moe_mtp, monkeypatch, tmp_path):
    state, m, _found = moe_mtp
    real = engine._start

    def start(m, plan):
        if plan and plan["mtp"]:
            state["starts"].append({"plan": plan})
            (tmp_path / f"engine-{m['id']}.log").write_text("error: unsupported draft type")
            p = FakeProc(alive=False)
            engine.PROCS[m["id"]] = p
            return p
        return real(m, plan)
    monkeypatch.setattr(engine, "_start", start)
    r = asyncio.run(engine.ensure(m["id"]))
    assert r["running"] and [s["plan"]["mtp"] for s in state["starts"]] == [True, False]


def test_many_stopped_models_do_not_slow_the_pages_down(monkeypatch, tmp_path):
    """Windows takes 2 s to refuse a closed port: with a handful of models every page of Flintbox Serve waited 10 s."""
    socks = [socket.socket() for _ in range(6)]
    for s in socks:
        s.bind(("127.0.0.1", 0))  # bound, not listening: the ports are closed and nobody else takes them
    gguf = tmp_path / "m.gguf"
    gguf.write_bytes(b"GGUF")
    ms = [{"id": f"m{i}", "alias": f"m{i}", "port": s.getsockname()[1], "gguf": str(gguf)} for i, s in enumerate(socks)]
    monkeypatch.setattr(engine, "models", lambda: ms)
    t = time.perf_counter()
    st = asyncio.run(engine.status())
    assert time.perf_counter() - t < 1.5
    assert [m["running"] for m in st] == [False] * 6
    for s in socks:
        s.close()


def test_a_model_that_answers_slowly_still_counts_as_running():
    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(0.7)  # longer than the time for the connection
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert asyncio.run(engine._healthy(srv.server_port))
    finally:
        srv.shutdown()


def test_in_and_out_of_the_picker_leaves_a_running_model_alone(fake, monkeypatch):
    from fastapi.testclient import TestClient

    from flintbox import auth
    from flintbox.server import app
    m = engine.upsert({"name": "Picker", "gguf": "x.gguf"})
    monkeypatch.setitem(engine.PROCS, m["id"], FakeProc())
    stopped = []
    monkeypatch.setattr(engine, "stop", stopped.append)
    c = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())

    def offered():
        return any(p.get("engine") == m["id"] for p in config.load()["providers"])
    assert offered()
    for on in (False, True):
        r = c.patch(f"/api/engine/models/{m['id']}", json={"listed": on})
        assert r.status_code == 200 and "key" not in r.json() and offered() == on
    assert stopped == [] and engine.get(m["id"])["gguf"] == "x.gguf"
    monkeypatch.setattr(engine, "ensure", lambda eid: asyncio.sleep(0))
    assert c.patch(f"/api/engine/models/{m['id']}", json={"ctx": 4096}).status_code == 200 and stopped == [m["id"]]
    engine.remove(m["id"])


def _slow_driver(state, monkeypatch, levels):
    """After a stop the driver gives the memory back step by step, one step per reading."""
    levels = list(levels)

    def gpus(*_a):
        if engine.FREED["t"] and levels:
            state["free"] = levels.pop(0)
        return [{"name": "Fake", "free_mib": state["free"], "total_mib": 6144, "display": False, "used_mib": 0, "index": 0}]
    monkeypatch.setattr(mp, "gpus", gpus)


def test_a_new_start_waits_until_the_driver_gave_the_memory_back(fake, run, monkeypatch):
    state, m = fake
    run(engine.ensure(m["id"]))
    state["free"] = 300
    engine.stop(m["id"])
    _slow_driver(state, monkeypatch, [300, 2500, 6000])
    r = run(engine.ensure(m["id"]))
    assert r["plan"]["mode"] == "moe" and r["plan"]["free_mib"] == 6000


def test_the_restart_of_a_too_full_card_waits_too(fake, run, monkeypatch):
    state, m = fake
    state["after_start_free"] = [60, 900]
    _slow_driver(state, monkeypatch, [60, 3000, 6000])
    r = run(engine.ensure(m["id"]))
    assert len(state["starts"]) == 2 and r["plan"]["mode"] == "moe" and r["plan"]["free_mib"] == 6000


def test_the_preview_of_a_running_model_counts_its_expert_cache(moe_mtp, run):
    state, m, found = moe_mtp
    found["flags"] = ["--moe-cache-mib", "--moe-cache-cpu-share", "--fit"]
    before = run(engine.ensure(m["id"]))["plan"]
    assert before["moe_cache_mib"] > 500
    state["free"] = 6000 - mp.held_mib(before)
    now = run(engine.preview(m))
    assert now["budget_mib"] == before["budget_mib"] and now["moe_cache_mib"] == before["moe_cache_mib"]


def test_the_preview_counts_idle_models_that_a_start_would_stop(fake, run, monkeypatch):
    state, m = fake
    other = engine.upsert({"name": "Other", "gguf": m["gguf"], "ctx": 4096})
    engine.PROCS[other["id"]] = FakeProc()
    engine.PLANS[other["id"]] = {"mode": "gpu", "gpu": {"total_mib": 5000}}
    state["free"] = 1000
    p = run(engine.preview(m))
    assert p["mode"] == "moe" and "Other will be stopped first" in " ".join(p["notes"])
    assert other["id"] in engine.PROCS  # only a preview

    async def busy(eid):
        return True
    monkeypatch.setattr(engine, "_busy", busy)
    assert run(engine.preview(m))["mode"] == "cpu"


def test_the_plan_names_who_holds_the_card(fake, run, monkeypatch):
    state, m = fake
    monkeypatch.setattr(mp, "holders", lambda *_a: ["llama-server", "game"])
    monkeypatch.setitem(mp._holders_cache, "t", 0.0)
    state["free"] = 1000
    notes = " ".join(run(engine.ensure(m["id"]))["plan"]["notes"])
    assert "5.0 of 6.0 GB" in notes and "another Flintbox program" in notes and "game" in notes
    engine.stop(m["id"])
    state["free"] = 6000
    assert "taken by other programs" not in " ".join(run(engine.ensure(m["id"]))["plan"]["notes"])


def test_a_model_on_the_cpu_moves_to_the_card_when_there_is_room(fake, run, monkeypatch):
    state, m = fake
    state["free"] = 1000
    assert run(engine.ensure(m["id"]))["plan"]["mode"] == "cpu"
    state["free"] = 6000

    async def busy(eid):
        return True
    idle = engine._busy
    monkeypatch.setattr(engine, "_busy", busy)
    assert not run(engine.ensure(m["id"]))["started"]  # never while it answers
    monkeypatch.setattr(engine, "_busy", idle)
    assert not run(engine.ensure(m["id"]))["started"]  # asked at most once a minute
    engine.CPU_CHECK.clear()
    r = run(engine.ensure(m["id"]))
    assert r["started"] and r["plan"]["mode"] == "moe" and len(state["starts"]) == 2
    engine.CPU_CHECK.clear()
    assert not run(engine.ensure(m["id"]))["started"]


def test_the_plan_leaves_the_work_memory_llama_cpp_asks_for(moe_mtp, monkeypatch, tmp_path):
    """The experts in RAM are copied to the card for a prompt: more than the estimate knows about."""
    state, m, found = moe_mtp
    before = engine.make_plan(m)
    exe = tmp_path / f"llama-fit-params{engine.EXE}"
    exe.write_bytes(b"")
    monkeypatch.setattr(engine, "find", lambda force=False: {**found, "server": str(tmp_path / f"llama-server{engine.EXE}")})
    asked = []

    def ask(args, **_kw):
        asked.append(args)
        return type("R", (), {"stdout": f"CUDA0 {before['plain_mib']} 0 700 \nHost 22002 0 37 \n"})()
    monkeypatch.setattr(engine, "_needs", {})
    monkeypatch.setattr(engine.subprocess, "run", ask)
    p = engine.make_plan(m)
    assert p["mode"] == "moe" and before["moe_cache_mib"] - p["moe_cache_mib"] in range(695, 706) and p["mtp"] == before["mtp"]
    assert mp.held_mib(p) <= p["budget_mib"] and asked[0][asked[0].index("--n-cpu-moe") + 1] == str(p["ncmoe"])
    n = len(asked)
    engine.make_plan(m)
    assert len(asked) == n  # remembered

    def broken(*_a, **_k):
        raise OSError("blocked")
    monkeypatch.setattr(engine, "_needs", {})
    monkeypatch.setattr(engine.subprocess, "run", broken)
    assert engine.make_plan(m)["moe_cache_mib"] == before["moe_cache_mib"]
