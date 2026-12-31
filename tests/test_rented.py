"""Whole pieces of work on a rented machine (flintbox/rented.py): a training run and a language model for Data Prep, with
connections that break, a Flintbox that crashes and a machine that is gone. The machine is tests/fake_machine.py."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import time

import pytest
from fake_machine import FakeMachine, add, until

from flintbox import adapt, dataprep, machines, rented, train

# stands in for train_script.py: steps, a checkpoint, and it saves and ends when the machine asks for it
SCRIPT = '''
import json, os, sys, time
from pathlib import Path
C = json.load(open(sys.argv[1])); OUT = Path(C["output_dir"])
def log(**k):
    with open(C["metrics_path"], "a") as f: f.write(json.dumps(k) + "\\n")
def save(n):
    d = OUT / "checkpoints" / f"checkpoint-{n}"; d.mkdir(parents=True, exist_ok=True)
    (d / "optimizer.pt").write_bytes(b"o" * 1000); (d / "trainer_state.json").write_text(json.dumps({"step": n}))
    log(event="checkpoint", step=n)
have = sorted(int(p.name.split("-")[1]) for p in (OUT / "checkpoints").glob("checkpoint-*")) if C["resume"] else []
at = have[-1] if have else 0
rows = sum(1 for _ in open(C["dataset_path"])) if C.get("dataset_path") else len(open(Path(C["data_dir"]) / "chat/train.jsonl").readlines())
log(event="start", at=at, rows=rows, token=os.environ.get("HF_TOKEN", ""), base=C["base_model"], merge=C["merge"])
print("training from", at, flush=True)
STEPS = int(C["max_steps"])
for n in range(at + 1, STEPS + 1):
    time.sleep(0.05); log(event="step", step=n, max_steps=STEPS, loss=1 / n)
    if n % 20 == 0: save(n)
    if Path(C["finish_file"]).exists(): save(n); sys.exit(75)
a = OUT / "adapter"; a.mkdir(parents=True, exist_ok=True)
(a / "adapter_model.safetensors").write_bytes(b"w" * 50000); (a / "adapter_config.json").write_text("{}")
(a / "surprise.py").write_text("import os")
print("saved", flush=True)
'''


@pytest.fixture
def pod(tmp_path, monkeypatch):
    f = FakeMachine(tmp_path / "pod")
    monkeypatch.setattr(machines, "TRANSPORT", f.transport())
    script = tmp_path / "train_script.py"
    script.write_text(SCRIPT, encoding="utf-8")
    monkeypatch.setattr(train, "SCRIPT", script)
    monkeypatch.setattr(rented, "POLL", 0.2)

    async def environment(*_a):
        return {"python": sys.executable, "bin": str(tmp_path)}
    f.environment = rented._environment
    monkeypatch.setattr(rented, "_environment", environment)
    machines.LIST.unlink(missing_ok=True)
    train._dirs()
    row = {"messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]}
    (train.DATASETS / "tiny.jsonl").write_text((json.dumps(row) + "\n") * 3, encoding="utf-8")
    yield f
    f.end()
    train.JOBS_LIVE.clear()
    machines.LIST.unlink(missing_ok=True)


def cfg(m, **kw):
    return {"method": "lora", "base_model": "test/tiny", "dataset": "tiny", "name": "try", "machine": m["id"], "send_data": True,
            "max_steps": 30, **kw}


async def crash(job):
    """Flintbox is closed or gone: what is on the disk says "running"."""
    await asyncio.wait_for(rented.close(), 5)
    assert job.task.cancelled()
    train.JOBS_LIVE.clear()


def text(job):
    return job.log.read_text(encoding="utf-8")


def metrics(job):
    return train.job_info(job.id)["metrics"]


def test_a_training_runs_on_the_machine_and_its_result_comes_home(run, pod):
    async def go():
        job = adapt.start(cfg(add()))
        await asyncio.sleep(0.5)
        pod.broken = 2  # the connection breaks during the training
        await asyncio.wait_for(job.task, 60)
        info = train.job_info(job.id)
        assert info["status"] == "done", text(job)
        steps = [m["step"] for m in info["metrics"] if m["event"] == "step"]
        assert steps == list(range(1, 31))  # every step once, none lost
        start = next(m for m in info["metrics"] if m["event"] == "start")
        assert start["rows"] == 3 and start["token"] == "" and "training from 0" in text(job)
        out = train.job_out(job.id, job.cfg)
        assert (out / "adapter" / "adapter_model.safetensors").stat().st_size == 50000
        assert not (out / "adapter" / "surprise.py").exists() and "surprise.py" in text(job)  # code stays there
        assert not (out / "checkpoints").exists()
        assert not (pod.root / "runs" / job.id).exists()  # the training data does not stay on the machine
        assert pod.stops() == ["pod stop pod123"] and "is stopping" in text(job)
    run(go())


def test_only_what_the_training_needs_is_sent(run, pod, tmp_path):
    async def go():
        d = tmp_path / "prepared"
        for rel, body in {"chat/train.jsonl": '{"messages": []}\n' * 5, "chat/eval.jsonl": "", "raw/web.jsonl": "PRIVATE", "text/local.jsonl": "PRIVATE",
                          "cache/llm/x.txt": "PRIVATE"}.items():
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text(body, encoding="utf-8")
        (d / dataprep.MANIFEST).write_text(json.dumps({"files": {"chat": {"train": "chat/train.jsonl", "eval": "chat/eval.jsonl"},
                                                                 "text": ["text/local.jsonl"]}, "spec": {"sources": "C:/PRIVATE"}}), encoding="utf-8")
        m = add()
        job = train.Job("train", {**cfg(m), "dataset": "", "data_dir": str(d), "data_format": "chat", "output_root": "C:/PRIVATE"})
        files, full = rented._inputs(job)
        sent = {rel.split("/", 2)[2]: src.read_text(encoding="utf-8") for src, rel in files}
        assert set(sent) == {"train_script.py", "data/chat/train.jsonl", "data/chat/eval.jsonl", f"data/{dataprep.MANIFEST}"}
        assert "PRIVATE" not in json.dumps(full) + "".join(sent.values())
        (d / dataprep.MANIFEST).write_text(json.dumps({"files": {"chat": {"train": "../secret.txt"}}}), encoding="utf-8")
        with pytest.raises(RuntimeError, match="outside"):
            rented._inputs(job)
    run(go())


def test_nothing_starts_without_consent_or_a_confirmed_machine(run, pod):
    async def go():
        m = add()
        with pytest.raises(RuntimeError, match="somebody else"):
            adapt.start({**cfg(m), "send_data": False})
        moved = machines.save({**m, "host_keys": None, "host": "203.0.113.9"})
        with pytest.raises(RuntimeError, match="confirm its identity"):
            adapt.start(cfg(moved))
        with pytest.raises(RuntimeError, match="no longer in the list"):
            adapt.start(cfg({"id": "gone"}))
        assert not pod.calls
    run(go())


def test_stop_saves_a_checkpoint_and_continue_goes_on_from_it(run, pod):
    async def go():
        job = adapt.start(cfg(add(), max_steps=120))
        await until(lambda: any(m["event"] == "step" for m in metrics(job)), "it did not start")
        train.stop_job(job.id)
        assert not train.job_info(job.id)["resumable"]  # not while the machine still saves
        await asyncio.wait_for(job.task, 60)
        info = train.job_info(job.id)
        assert info["status"] == "stopped" and info["resumable"] and not pod.stops()  # time to press Continue
        saved = max(m["step"] for m in info["metrics"] if m["event"] == "checkpoint")
        again = train.resume_train(job.id)
        await asyncio.wait_for(again.task, 60)
        assert again.id == job.id and train.job_info(job.id)["status"] == "done", text(job)
        assert [m["at"] for m in metrics(job) if m["event"] == "start"] == [0, saved]
        assert [m["step"] for m in metrics(job) if m["event"] == "step"] == list(range(1, 121))
    run(go())


def test_a_crash_of_flintbox_does_not_end_the_training(run, pod):
    async def go():
        job = adapt.start(cfg(add(), max_steps=80))
        await until(lambda: any(m["event"] == "step" for m in metrics(job)), "it did not start")
        await crash(job)
        assert train.job_info(job.id)["status"] == "interrupted"
        await asyncio.sleep(1)
        assert json.loads((pod.root / "lease.json").read_text())["deadline"]  # and it does not end the time limit
        assert rented.reattach() == 1
        back = train.JOBS_LIVE[job.id]
        await asyncio.wait_for(back.task, 60)
        assert train.job_info(job.id)["status"] == "done", text(job)
        assert [m["at"] for m in metrics(job) if m["event"] == "start"] == [0]  # the same training, not a new one
        assert [m["step"] for m in metrics(job) if m["event"] == "step"] == list(range(1, 81))
        assert pod.stops()
        assert rented.reattach() == 0
    run(go())


def test_a_start_of_flintbox_never_begins_paid_work(run, pod):
    async def go():
        job = adapt.start(cfg(add(), max_steps=400))
        await until(lambda: any(m["event"] == "step" for m in metrics(job)), "it did not start")
        await crash(job)
        (pod.root / "jobs" / job.cfg["attempt"] / "stop").touch()  # it ended in between, without a result
        sf = pod.root / "jobs" / job.cfg["attempt"] / "state.json"
        await until(lambda: json.loads(sf.read_text())["state"] == "stopped", "not stopped")
        rented.reattach()
        await asyncio.wait_for(train.JOBS_LIVE[job.id].task, 60)
        info = train.job_info(job.id)
        assert info["status"] == "interrupted" and info["resumable"]
        assert len(list((pod.root / "jobs").iterdir())) == 1
    run(go())


def test_the_time_limit_keeps_the_checkpoint_and_stops_the_machine(run, pod, monkeypatch):
    async def go():
        m = add()
        real = machines.get
        monkeypatch.setattr(machines, "get", lambda mid: {**real(mid), "max_hours": 4 / 3600})
        job = adapt.start(cfg(m, max_steps=2000))
        await asyncio.wait_for(job.task, 60)
        info = train.job_info(job.id)
        assert info["status"] == "failed" and "time limit" in info["cfg"]["error"] and info["resumable"]
        assert any(x["event"] == "checkpoint" for x in info["metrics"])
        assert pod.stops() == ["pod stop pod123"]
    run(go())


def test_a_lost_machine_costs_only_the_steps_after_the_last_checkpoint(run, pod, tmp_path, monkeypatch):
    async def go():
        m = add()
        job = adapt.start(cfg(m, max_steps=60))
        home = train.job_out(job.id, job.cfg) / "checkpoints" / "checkpoint-20" / "trainer_state.json"
        await until(home.exists, "the checkpoint did not come home")
        await crash(job)
        new = FakeMachine(tmp_path / "pod2")  # another machine at a new address
        monkeypatch.setattr(machines, "TRANSPORT", new.transport())
        machines.save({**m, "host": "203.0.113.99"})
        train.save_job_cfg(job.id)
        again = train.resume_train(job.id)
        await asyncio.wait_for(again.task, 60)
        assert train.job_info(job.id)["status"] == "done", text(job)
        assert [x["at"] for x in metrics(job) if x["event"] == "start"][-1] >= 20
        new.end()
    run(go())


def test_the_hugging_face_token_is_only_sent_when_allowed(pod, monkeypatch):
    from flintbox import config
    monkeypatch.setattr(config, "load", lambda: {"secrets": {"HF_TOKEN": "hf_x"}})
    assert "HF_TOKEN" not in rented._child_env(add(), "/w")
    assert rented._child_env(add(hf_token=True), "/w")["HF_TOKEN"] == "hf_x"


def test_the_environment_is_made_once(run, pod, monkeypatch):
    async def go():
        monkeypatch.setattr(rented, "TRAIN_ENV", {"packages": []})
        monkeypatch.setattr(rented, "_environment", pod.environment)
        link = machines.Link(add())
        await link.begin("me", "a test", 3600)
        job = train.Job("train", {"name": "x"})
        for _ in range(2):
            e = await rented._environment(link, job, "train", rented.TRAIN_ENV, "me")
        assert e["ready"] and "env-train" in e["python"] and "environment ready" in text(job)
        assert sum(c == "start" for c, _ in pod.calls) == 1
        with pytest.raises(RuntimeError, match="failed"):  # a package that does not exist: said, not ignored
            await rented._environment(link, job, "bad", {"own": True, "packages": ["--not-an-option"]}, "me")
    run(go())


# ------------------------------------------------------------------ Data Prep
SERVER = '''
import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def reply(self, code, v):
        b = json.dumps(v).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        self.reply(200 if self.headers.get("Authorization") == "Bearer " + os.environ["VLLM_API_KEY"] else 401, {"data": [{"id": "org/model"}]})
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"])); self.reply(200, {"choices": [{"message": {"content": "OK"}}]})
    def log_message(self, *a): pass
print("ready", flush=True)
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


@pytest.fixture
def llm(pod, monkeypatch):
    monkeypatch.setattr(rented, "llm_argv", lambda env, model, gpus: [sys.executable, "-c", SERVER, "{port}"])

    class Client:  # flintbox.llm.LLM reads streams; here the plain answer is enough
        def __init__(self, provider, model, timeout=0):
            self.p, self.model = provider, model

        async def complete(self, *_a, **_k):
            import httpx
            async with httpx.AsyncClient(trust_env=False, timeout=10) as c:
                r = await c.post(self.p["base_url"] + "/chat/completions", json={}, headers={"Authorization": "Bearer " + self.p["api_key"]})
            return r.json()["choices"][0]["message"]
    from flintbox import llm as module
    monkeypatch.setattr(module, "LLM", Client)
    return pod


def test_a_language_model_on_the_machine_survives_a_broken_tunnel(run, llm):
    async def go():
        m = add()
        job = train.Job("dataprep", {"name": "x"})
        async with rented.language_model(job, {"provider": f"machine:{m['id']}", "model": "org/model"}) as model:
            assert (await model.complete([]))["content"] == "OK"
            n = llm.tunnels
            for p in list(TUNNELS):
                p.kill()
            assert (await model.complete([]))["content"] == "OK" and llm.tunnels > n
            key = model.llm.p["api_key"]
        assert llm.stops() == ["pod stop pod123"]
        start = next(a for c, a in llm.calls if c == "start")
        assert len(key) > 30 and key not in json.dumps(llm.calls)  # the key went over standard input
        await until(lambda: json.loads((llm.root / "jobs" / start["name"] / "state.json").read_text())["state"] != "running", "still running")
    TUNNELS = []
    real = machines.TRANSPORT.tunnel

    async def tunnel(self, a, b):
        TUNNELS.append(await real(self, a, b))
        return TUNNELS[-1]
    machines.TRANSPORT.tunnel = tunnel
    run(go())


def test_a_failed_preparation_leaves_time_before_the_machine_stops(run, llm):
    async def go():
        m = add()
        job = train.Job("dataprep", {"name": "x"})
        with pytest.raises(ValueError):
            async with rented.language_model(job, {"provider": f"machine:{m['id']}", "model": "org/model"}):
                raise ValueError("wrong settings")
        assert not llm.stops() and "stops by itself in 15 minutes" in text(job)
    run(go())


def test_a_model_that_does_not_start_says_so(run, llm, monkeypatch):
    async def go():
        monkeypatch.setattr(rented, "llm_argv", lambda *a: [sys.executable, "-c", "raise SystemExit('out of memory')"])
        m, job = add(), train.Job("dataprep", {"name": "x"})
        t = time.monotonic()
        with pytest.raises(RuntimeError, match="language model failed"):
            async with rented.language_model(job, {"provider": f"machine:{m['id']}", "model": "org/model"}):
                pass
        assert time.monotonic() - t < 30 and "out of memory" in (job.dir / "language-model.txt").read_text(encoding="utf-8")
    run(go())


def test_own_files_go_to_a_machine_only_when_allowed(pod, tmp_path):
    m = add()
    (tmp_path / "a.txt").write_text("text", encoding="utf-8")
    spec = {**dataprep.default_spec(), "name": "x"}
    spec["sources"] = {**spec["sources"], "files": [str(tmp_path / "a.txt")]}
    spec["quality"] = {**spec["quality"], "llm": "all"}
    spec["model"] = {"provider": f"machine:{m['id']}", "model": "org/model", "parallel": 32}
    assert "a rented machine" in dataprep.privacy(spec)
    with pytest.raises(RuntimeError, match="a rented machine"):
        dataprep.start(spec)
    assert dataprep.privacy({**spec, "model": {**spec["model"], "send_private": True}}) == ""
    with pytest.raises(RuntimeError, match="Hugging Face name"):
        dataprep.start({**spec, "model": {**spec["model"], "send_private": True, "model": "--trust-remote-code"}})


def test_the_language_model_uses_all_graphics_cards():
    env = {"bin": "/w/env-llm/bin"}
    a = rented.llm_argv(env, "org/model", 1)
    assert a[a.index("--host") + 1] == "127.0.0.1" and "--tensor-parallel-size" not in a and not any("key" in x for x in a)
    assert rented.llm_argv(env, "org/model", 3)[-1] == "2" and rented.llm_argv(env, "org/model", 8)[-1] == "8"


def test_a_checkpoint_that_is_gone_does_not_hold_the_run(run, pod, monkeypatch):
    """The trainer keeps one checkpoint, and the script removes them at the end. A copy home that is going on then meets a file
    that is gone: that is an answer of the machine and no broken connection, which would be tried again for half an hour."""
    m = add()
    job = train.Job("train", cfg(m))
    ck = pod.root / "runs" / job.id / "out" / "checkpoints" / "checkpoint-20"
    ck.mkdir(parents=True)
    (ck / "optimizer.pt").write_bytes(b"o" * 1000)
    (ck / "trainer_state.json").write_text("{}")
    real = machines.Link.get

    async def get(self, *a, **kw):
        shutil.rmtree(ck, ignore_errors=True)
        return await real(self, *a, **kw)
    monkeypatch.setattr(machines.Link, "get", get)

    async def go():
        copies = rented._Checkpoints(machines.Link(m), job, f"runs/{job.id}/out")
        copies(20)
        await asyncio.wait_for(copies.finish(), 20)
        assert "stays on the machine only" in text(job) and "trying again" not in text(job)
        assert not list(copies.home.glob("*"))  # nothing half copied is left
    run(go())


def test_a_machine_that_was_restarted_stops_when_it_is_idle(run, pod):
    """A restart ends the training and the helper that stops the machine. Whoever looks after the run starts the helper again."""
    async def go():
        job = adapt.start(cfg(add(), max_steps=4000))
        await until(lambda: any(x["event"] == "step" for x in metrics(job)), "it did not start", 60)
        await crash(job)
        jd, lease = pod.root / "jobs" / job.cfg["attempt"], pod.root / "lease.json"
        held = lease.read_text(encoding="utf-8")
        assert json.loads(held)["owner"] == job.id
        lease.unlink()  # lets the helpers end, as a restart does; their files stay as they were
        (jd / "stop").touch()
        await until(lambda: not (pod.root / "watch.alive").exists(), "the watchdog did not end", 30)
        await until(lambda: json.loads((jd / "state.json").read_text())["state"] != "running", "the run did not end", 30)
        st = {**json.loads((jd / "state.json").read_text()), "state": "running"}
        (jd / "state.json").write_text(json.dumps(st))
        (jd / "stop").unlink()
        os.utime(jd / "alive", (time.time() - 600,) * 2)
        lease.write_text(held, encoding="utf-8")
        assert rented.reattach() == 1
        await asyncio.wait_for(train.JOBS_LIVE[job.id].task, 60)
        info = train.job_info(job.id)
        assert info["status"] == "interrupted" and not json.loads(lease.read_text())["owner"]
        await until((pod.root / "watch.alive").exists, "nothing would stop the machine", 20)
        assert not pod.stops()  # not at once: the idle time is for a look at it, or Continue
        (jd / "state.json").write_text(json.dumps({**st, "state": "stopped"}))
    run(go())


# like train_script.py: the adapter is saved, trained.json says so, the checkpoints go, and then comes the merge, which takes long
MERGING = '''
import json, os, shutil, sys, time
from pathlib import Path
C = json.load(open(sys.argv[1])); OUT = Path(C["output_dir"])
def log(**k):
    with open(C["metrics_path"], "a") as f: f.write(json.dumps(k) + "\\n")
log(event="start", at=0)
for n in range(1, int(C["max_steps"]) + 1):
    time.sleep(0.01); log(event="step", step=n, max_steps=int(C["max_steps"]), loss=1 / n)
a = OUT / "adapter"; a.mkdir(parents=True, exist_ok=True)
(a / "adapter_model.safetensors").write_bytes(b"w" * 5000); (a / "adapter_config.json").write_text("{}")
(OUT / "trained.json").write_text(json.dumps({"step": n, "merged": False}))
shutil.rmtree(OUT / "checkpoints", ignore_errors=True)
log(event="phase", phase="merging")
(OUT / "merged").mkdir(exist_ok=True); (OUT / "merged" / "model.safetensors").write_bytes(b"half")
while not Path(C["finish_file"]).exists():
    time.sleep(0.05)
sys.exit(75)
'''


@pytest.mark.parametrize("how", ["stop", "limit", "limit while Flintbox is closed"])
def test_a_finished_training_comes_home_when_the_merge_was_ended(run, pod, monkeypatch, how):
    train.SCRIPT.write_text(MERGING, encoding="utf-8")

    async def go():
        m = add()
        if how != "stop":
            real = machines.get
            monkeypatch.setattr(machines, "get", lambda mid: {**real(mid), "max_hours": 6 / 3600})
        job = adapt.start(cfg(m, max_steps=20))
        await until(lambda: any(x.get("phase") == "merging" for x in metrics(job)), "it did not reach the merge", 60)
        if how == "stop":
            train.stop_job(job.id)
        elif how != "limit":
            await crash(job)
            sf = pod.root / "jobs" / job.cfg["attempt"] / "state.json"
            await until(lambda: json.loads(sf.read_text())["state"] == "limit", "the limit did not end it", 30)
            assert rented.reattach() == 1
            job = train.JOBS_LIVE[job.id]
        await asyncio.wait_for(job.task, 60)
        info, out = train.job_info(job.id), train.job_out(job.id, job.cfg)
        assert (out / "adapter" / "adapter_model.safetensors").stat().st_size == 5000
        assert not (out / "merged").exists()  # the half one stays there
        assert info["status"] == "done" and not info["resumable"] and "training is complete" in info["cfg"]["export_error"]
        assert [x["at"] for x in metrics(job) if x["event"] == "start"] == [0]
    run(go())
