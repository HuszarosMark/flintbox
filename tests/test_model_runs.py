"""Runs, tests and exports of Model Builder: regressions."""
import asyncio
import json
import sys
import pytest
from flintbox import builder, evals, insight, train, trainenv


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
