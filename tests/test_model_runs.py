"""Runs, tests and exports of Model Builder: regressions."""
import asyncio
import json
import struct
import sys
import pytest
from flintbox import builder, evals, insight, probe, train, trainenv


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    root.mkdir()
    for mod in (train, evals, insight):
        monkeypatch.setattr(mod, "JOBS", root)
    monkeypatch.setattr(train, "DATASETS", tmp_path / "datasets")
    monkeypatch.setattr(evals, "DATASETS", tmp_path / "datasets")
    (tmp_path / "datasets").mkdir()
    monkeypatch.setattr(evals, "SETS", tmp_path / "sets")
    monkeypatch.setattr(evals, "RUNS", tmp_path / "runs")
    train.JOBS_LIVE.clear()
    yield root
    train.JOBS_LIVE.clear()


def saved_job(root, jid, status, kind="train", started=1.0, out=(), **cfg):
    d = root / jid
    d.mkdir()
    (d / "job.json").write_text(json.dumps({"id": jid, "kind": kind, "status": status, "started": started, "ended": None,
                                            "cfg": {"name": jid, "base_model": "org/base", **cfg}}), encoding="utf-8")
    for sub in out:
        (d / "out" / sub).mkdir(parents=True)
        (d / "out" / sub / "config.json").write_text("{}")
    return d


def test_a_job_stopped_before_its_process_starts_does_not_start_it(jobs, tmp_path, run):
    mark = tmp_path / "ran.txt"

    async def go():
        job = train.Job("build", {"name": "x"})
        job.stop()  # pressed while WSL starts or the fast kernels are being installed
        await job.run_cmds([[sys.executable, "-c", f"open({str(mark)!r}, 'w').close()"]])
    run(go())
    assert not mark.exists(), "the stopped job still ran its command"


def test_a_failing_export_setup_does_not_leave_the_run_running(jobs, run, monkeypatch):
    saved_job(jobs, "0101-000000-aaaa", "done", out=["adapter", "merged"])
    monkeypatch.setattr(train, "_converter_setup", lambda: [])
    monkeypatch.setattr(trainenv, "pip_cmd", lambda *a, **k: None)

    def broken(*a, **k):
        raise RuntimeError("WSL distribution does not start")
    monkeypatch.setattr(trainenv, "python_cmd", broken)

    async def go():
        job = train.start_export_gguf("0101-000000-aaaa")
        await asyncio.wait([job.task])
        job.task.exception()
        return job
    job = run(go())
    assert job.status != "running", "the export died, the run says 'running' for ever"


@pytest.mark.parametrize("kind, out", [("train", ["adapter"]), ("build", ["model"])])
def test_a_model_whose_program_was_closed_is_not_busy(jobs, kind, out):
    saved_job(jobs, "0101-000000-bbbb", "running", kind=kind, out=out)
    assert train.job_info("0101-000000-bbbb")["status"] == "interrupted"
    m = train.my_models()
    assert m and m[0]["busy"] == [], "shown as 'Still working' although nothing runs"


@pytest.mark.parametrize("status", ["stopped", "failed"])
def test_a_trained_adapter_stays_reachable_after_a_stopped_or_failed_last_step(jobs, status):
    saved_job(jobs, "0101-000000-cccc", status, out=["adapter"])
    assert not train.job_info("0101-000000-cccc")["resumable"]  # the script removed the checkpoints: nothing to continue
    assert [m["id"] for m in train.my_models()] == ["0101-000000-cccc"]


def test_the_newest_job_is_first_also_after_new_year(jobs):
    saved_job(jobs, "1231-235900-aaaa", "done", started=1000.0)
    saved_job(jobs, "0101-000100-bbbb", "done", started=2000.0)
    assert [j["id"] for j in train.list_jobs()][0] == "0101-000100-bbbb"


def test_continuing_a_wsl_run_ends_its_old_linux_process_first(jobs, monkeypatch):
    jid = "0101-000000-dddd"
    d = saved_job(jobs, jid, "running", backend="wsl", wsl_pidfile=f"/tmp/flintbox-{jid}.pid")
    ck = d / "out" / "checkpoints" / "checkpoint-5"
    ck.mkdir(parents=True)
    (ck / "trainer_state.json").write_text("{}")
    (d / "config.json").write_text("{}")
    calls = []
    monkeypatch.setattr(trainenv, "is_wsl", lambda cfg=None: True)
    monkeypatch.setattr(trainenv, "ready", lambda cfg=None: True)
    monkeypatch.setattr(trainenv, "stop_pid", lambda *a, **k: calls.append("stop"))
    monkeypatch.setattr(train, "_launch", lambda job: calls.append("start") or job)
    train.resume_train(jid)
    assert calls == ["stop", "start"], "a second training starts next to the first one"


def test_reinstalling_the_environment_replaces_pytorch(jobs, tmp_path, monkeypatch, run):
    py = tmp_path / "python.exe"
    py.write_text("")
    monkeypatch.setattr(train, "env_python", lambda: py)
    monkeypatch.setattr(train.shutil, "which", lambda n: n)
    seen = []

    async def fake(self, cmds):
        seen.extend(cmds)
    monkeypatch.setattr(train.Job, "run_cmds", fake)

    async def go():
        await train.start_install("cuda").task
    run(go())
    torch = next(c for c in seen if "torch" in c)
    assert any(a in ("-U", "--upgrade", "--reinstall") or a.startswith(("--reinstall-package", "--upgrade-package")) or "+cu" in a
               for a in torch) or any("uninstall" in c for c in seen), f"an installed CPU build satisfies this: {torch}"


def test_a_build_that_crashed_is_not_reported_as_done(jobs, tmp_path, monkeypatch, run):
    from flintbox import dataprep, engine
    monkeypatch.setattr(trainenv, "ready", lambda cfg=None: True)
    monkeypatch.setattr(trainenv, "is_wsl", lambda cfg=None: False)
    monkeypatch.setattr(trainenv, "pip_cmd", lambda *a, **k: None)
    monkeypatch.setattr(train, "_converter_setup", lambda: [])
    monkeypatch.setattr(train, "gpu_info", dict)
    monkeypatch.setattr(engine, "find", dict)
    monkeypatch.setattr(builder, "gpu_users", list)

    async def nothing():
        return []
    monkeypatch.setattr(builder, "free_gpu", nothing)
    monkeypatch.setattr(dataprep, "inspect", lambda *a, **k: {"dir": str(tmp_path), "docs": 1, "tokens_est": 1})

    def cmd(args, *a, **k):
        if args[0] == str(builder.SCRIPT):  # saved a model at 20 minutes, then crashed
            code = ("import json,sys,pathlib;d=pathlib.Path(json.load(open(sys.argv[1],encoding='utf-8'))['model_dir']);"
                    "d.mkdir(parents=True);(d/'config.json').write_text('{}');sys.exit(1)")
            return [sys.executable, "-c", code, args[1]]
        return [sys.executable, "-c", "import sys;open(sys.argv[1],'w').close()", args[args.index("--outfile") + 1]]
    monkeypatch.setattr(trainenv, "python_cmd", cmd)
    design = builder.default_design()
    design["data"]["folder"] = str(tmp_path)

    async def go():
        job = await builder.start_build(design)
        await job.task
        return job
    job = run(go())
    assert "exit code 1" in job.log.read_text(encoding="utf-8")
    assert job.status != "done" or job.cfg.get("error") or job.cfg.get("export_error"), "the crash is not shown anywhere"


def write_run(items, variants, outputs, rid="r1", set_name="s"):
    evals._dirs()
    (evals.RUNS / rid).mkdir()
    evals._save_run({"id": rid, "set": set_name, "variants": variants, "status": "done", "started": 1.0,
                     "results": [{"item": i, "outputs": o} for i, o in enumerate(outputs)]})


@pytest.fixture
def model(monkeypatch):
    """A stand-in for the connected model: set reply (judge) or complete (answers)."""
    from flintbox import config, llm
    box = {"reply": '{"A": 8, "B": 8}', "complete": None}

    class Fake:
        def __init__(self, *a, **k):
            pass

        async def simple(self, *a, **k):
            return box["reply"]

        async def complete(self, *a, **k):
            return box["complete"]()
    monkeypatch.setattr(llm, "LLM", Fake)
    monkeypatch.setattr(config, "get_provider", lambda *a, **k: {"id": "p", "name": "p"})
    return box
VS = [{"id": "base", "kind": "base", "label": "Base"}, {"id": "a", "kind": "adapter", "label": "A"}]


def test_judge_scores_are_kept(jobs, model, run):
    evals.save_set("s", [{"prompt": "q", "reference": "yes"}])
    write_run(None, VS, [{"base": {"text": "no"}, "a": {"text": "yes"}}])
    summary = run(evals.judge("r1"))
    assert summary["a"].get("judge") == 0.8
    assert evals.get_run("r1")["results"][0]["outputs"]["a"]["scores"].get("judge") == 0.8


def test_judging_uses_the_questions_the_run_answered(jobs, model, run):
    evals.save_set("s", [{"prompt": "q1", "reference": "red"}, {"prompt": "q2", "reference": "blue"}])

    async def answer():
        model["complete"] = lambda: {"content": "red"}
        r = evals.start_run("s", [{"kind": "endpoint", "provider": "p", "model": "m"}])
        await train.JOBS_LIVE[r["id"]].task
        return r["id"]
    rid = run(answer())
    before = evals.get_run(rid)["results"][0]["outputs"]["ep-0"]["scores"]["f1"]
    evals.save_set("s", [{"prompt": "q0", "reference": "green"}, {"prompt": "q1", "reference": "red"}])  # question added on top
    run(evals.judge(rid))
    after = evals.get_run(rid)["results"][0]["outputs"]["ep-0"]["scores"]["f1"]
    assert (before, after) == (1.0, 1.0), "an old answer is scored against another question's reference"


def test_a_model_that_never_answered_gets_no_score(jobs, model, run):
    evals.save_set("s", [{"prompt": "q", "reference": "error handling"}])

    def boom():
        raise RuntimeError("connection refused")
    model["complete"] = boom

    async def go():
        r = evals.start_run("s", [{"kind": "endpoint", "provider": "p", "model": "m"}])
        await train.JOBS_LIVE[r["id"]].task
        return r["id"]
    r = evals.get_run(run(go()))
    assert r["status"] == "failed" or "f1" not in r["summary"]["ep-0"], "the error message was scored as an answer"


def test_a_second_test_set_of_the_same_name_does_not_lose_the_held_out_examples(jobs):
    rows = [{"messages": [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": f"a{i}"}]} for i in range(40)]
    f = evals.DATASETS / "d.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    evals.set_from_dataset("test-2026-12-27", "d", n=10)
    try:
        evals.set_from_dataset("test-2026-12-27", "d", n=10)
    except RuntimeError:
        pass  # refusing is fine
    kept = {json.loads(ln)["messages"][0]["content"] for ln in f.read_text(encoding="utf-8").splitlines()}
    for s in evals.SETS.glob("*.json"):
        kept |= {i["messages"][-1]["content"] for i in json.loads(s.read_text(encoding="utf-8"))["items"]}
    assert len(kept) == 40, f"{40 - len(kept)} examples are neither in the dataset nor in a test set"


def gguf(path, tensors, **kv):
    def s(x):
        return struct.pack("<Q", len(x)) + x.encode()
    b = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(kv) + 1) + s("general.architecture") + struct.pack("<I", 8) + s("llama")
    for k, v in kv.items():
        b += s(k.replace("__", ".")) + struct.pack("<II", 4, v)
    for i, n in enumerate(tensors):
        b += s(n) + struct.pack("<IQQIQ", 2, 8, 8, 0, i * 256)
    path.write_bytes(b + b"\0" * (64 + 256 * len(tensors)))


def test_a_split_gguf_on_disk_is_read_whole(tmp_path):
    gguf(tmp_path / "m-00001-of-00002.gguf", ["blk.0.attn_q.weight"], split__count=2)
    gguf(tmp_path / "m-00002-of-00002.gguf", ["blk.1.attn_q.weight"], split__count=2)
    r = insight.analyze(str(tmp_path / "m-00001-of-00002.gguf"))
    assert (r["totals"]["tensors"], r["totals"]["params"]) == (2, 128)


def test_weights_stored_twice_are_counted_once(tmp_path):
    def st(name, tensor):
        h = json.dumps({tensor: {"dtype": "F32", "shape": [8, 8], "data_offsets": [0, 256]}}).encode()
        (tmp_path / name).write_bytes(struct.pack("<Q", len(h)) + h + b"\0" * 256)
    st("model-00001-of-00001.safetensors", "model.layers.0.self_attn.q_proj.weight")
    st("consolidated.safetensors", "layers.0.attention.wq.weight")
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "model.safetensors.index.json").write_text(json.dumps(
        {"weight_map": {"model.layers.0.self_attn.q_proj.weight": "model-00001-of-00001.safetensors"}}))
    assert insight.analyze(str(tmp_path))["totals"]["params"] == 64


def test_the_inspector_opens_its_model_again_after_the_idle_stop(monkeypatch, run):
    class Proc:
        def __init__(self):
            self.stdin, self.returncode, self.loaded, self.last = self, None, False, {}

        def write(self, b):
            self.last = json.loads(b)

        async def drain(self):
            pass

        def kill(self):
            self.returncode = 0

    async def go():
        w = probe.Worker()
        monkeypatch.setattr(probe, "W", w)
        monkeypatch.setattr(probe, "kind_of", lambda p: "hf")

        async def start():
            w.proc, w.opened = Proc(), None

        async def read(timeout):
            if w.proc.last["cmd"] == "load":
                w.proc.loaded = True
            return {"ok": True, "result": {"name": "m"}} if w.proc.loaded else {"ok": False, "error": "No model is open"}
        monkeypatch.setattr(w, "_start", start)
        monkeypatch.setattr(w, "_read", read)
        await probe.open_model("m")
        w.stop()  # what the idle timer does after 15 minutes
        try:
            return await probe.run("hello")
        except RuntimeError as e:
            return str(e)
    assert run(go()) == {"name": "m"}
