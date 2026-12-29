"""Model Builder: regressions."""
# ruff: noqa: F811
from __future__ import annotations
import copy
import asyncio
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import textwrap
import time
from pathlib import Path
import pytest
from flintbox import builder, config, engine, evals, insight, probe, train, trainenv
PY = sys.executable
ROOT = Path(train.__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    train._dirs()
    evals._dirs()
    train.JOBS_LIVE.clear()
    insight._cache.clear()
    for d in (train.JOBS, train.DATASETS, evals.SETS, evals.RUNS):
        shutil.rmtree(d, ignore_errors=True)
    train._dirs()
    evals._dirs()
    monkeypatch.setattr(train, "env_python", lambda: Path(PY))
    monkeypatch.setattr(evals, "env_python", lambda: Path(PY))
    monkeypatch.setattr(trainenv, "is_wsl", lambda cfg=None: False)
    monkeypatch.setattr(trainenv, "pip_cmd", lambda *a, **k: None)
    monkeypatch.setattr(train, "_converter_setup", lambda: [])
    yield
    train.JOBS_LIVE.clear()


def script(folder: Path, text: str, name: str = "worker.py") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_text(text, encoding="utf-8")
    return p


def old_job(jid: str, kind="train", status="done", started=1.0, adapter=True, **cfg) -> Path:
    """A run of an earlier program: only its files are there."""
    d = train.JOBS / jid
    (d / "out").mkdir(parents=True)
    if adapter and kind == "train":
        (d / "out" / "adapter").mkdir()
        (d / "out" / "adapter" / "adapter_model.safetensors").write_bytes(b"x")
    if kind == "build":
        (d / "out" / "model").mkdir()
        (d / "out" / "model" / "config.json").write_text("{}")
        cfg.setdefault("design", {"arch": "llama", "start": "scratch"})
    (d / "job.json").write_text(json.dumps({"id": jid, "kind": kind, "status": status, "started": started, "ended": started,
                                            "cfg": {"name": jid, "base_model": "org/base", **cfg}}), encoding="utf-8")
    return d


async def until(cond, secs=8.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return False


def gguf(path: Path, tensors: dict[str, list[int]]):
    """A small, valid GGUF with zeros."""
    s = lambda x: struct.pack("<Q", len(x)) + x.encode()  # noqa: E731
    b = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), 1) + s("general.architecture") + struct.pack("<I", 8) + s("llama")
    off = 0
    for n, sh in tensors.items():
        size = 4
        for x in sh:
            size *= x
        b += s(n) + struct.pack("<I", len(sh)) + b"".join(struct.pack("<Q", x) for x in sh) + struct.pack("<IQ", 0, off)
        off += (size + 31) // 32 * 32
    b += b"\0" * (-len(b) % 32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b + b"\0" * off)


class FakeLLM:
    calls = 0
    hook = None

    def __init__(self, *a, **k):
        pass

    async def complete(self, *a, **k):
        await asyncio.sleep(0)
        return {"content": "Budapest"}

    async def simple(self, *a, **k):
        FakeLLM.calls += 1
        if FakeLLM.hook:
            r = FakeLLM.hook()
            if r is not None:  # a hook that waits
                await r
        await asyncio.sleep(0)
        return '{"A": 8}'


@pytest.fixture
def llm(monkeypatch):
    FakeLLM.calls, FakeLLM.hook = 0, None
    monkeypatch.setattr("flintbox.llm.LLM", FakeLLM)
    monkeypatch.setattr(config, "get_provider", lambda cfg, pid=None: {"id": "p", "name": "P", "base_url": "http://127.0.0.1:9/v1"})
    return FakeLLM
ITEMS = [{"prompt": f"question {i}", "reference": "Budapest"} for i in range(6)]
ENDPOINT = [{"kind": "endpoint", "provider": "p", "model": "m"}]


def test_two_runs_of_one_name_do_not_share_one_ollama_model(run, monkeypatch):
    """Two models of the same name set up in Ollama stay two models: the second must not replace the first."""
    monkeypatch.setattr(train.shutil, "which", lambda n: "ollama" if n == "ollama" else None)
    made: dict[str, str] = {}

    async def fake(self, cmds):
        made[cmds[0][2]] = Path(cmds[0][4]).read_text(encoding="utf-8").split('"')[1]  # what `ollama create` stores
        self.status = "done"
    monkeypatch.setattr(train.Job, "run_cmds", fake)
    want = {}
    for jid in ("run-a", "run-b"):
        d = old_job(jid)
        g = d / "out" / "support-Q4_K_M.gguf"
        g.write_bytes(b"GGUF")
        train.save_job_cfg(jid, name="support", gguf=str(g))
        want[jid] = str(g)

    async def go():
        for jid in want:
            await train.start_ollama_import(jid).task
    run(go())
    runs = {jid: made[train.job_cfg(jid)["ollama_model"]] for jid in want}  # which weights answer for each model
    assert runs == want


def test_stop_on_a_run_that_just_finished_keeps_it_done(run):
    """A Stop that arrives after the run has ended (the page still shows the button) does not turn it into a stopped run."""
    async def go():
        job = train.Job("train", {"name": "x", "base_model": "b"})
        train.JOBS_LIVE[job.id] = job
        await job.run_cmds([[PY, "-c", "pass"]])
        assert job.status == "done"
        train.stop_job(job.id)
        return job
    job = run(go())
    assert json.loads((job.dir / "job.json").read_text())["status"] == "done"


@pytest.mark.parametrize("kind", ["train", "build"])
def test_stop_while_wsl_starts_for_an_export_stops_it(run, monkeypatch, kind):
    """Stop during the start of WSL (up to a minute) ends the export; it does not go on to convert the model."""
    old_job("r", kind=kind)
    if kind == "train":
        (train.JOBS / "r" / "out" / "merged").mkdir()
    ran = []

    def python_cmd(args, pidfile="", cfg=None):
        if not args:
            time.sleep(0.4)  # the distribution starts
        else:
            ran.append(args)
        return [PY, "-c", "pass"]
    monkeypatch.setattr(trainenv, "is_wsl", lambda cfg=None: True)
    monkeypatch.setattr(trainenv, "python_cmd", python_cmd)
    monkeypatch.setattr(train, "_child_env", lambda: dict(os.environ))
    started = []
    real = asyncio.create_subprocess_exec

    async def spawn(*c, **k):
        started.append(c)
        return await real(*c, **k)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def go():
        job = (train.start_export_gguf if kind == "train" else builder.start_export)("r")
        await asyncio.sleep(0.1)
        train.stop_job("r")
        await job.task
        return job
    job = run(go())
    assert job.status == "stopped" and not started, f"status {job.status}, {len(started)} programs were started after Stop"


def test_stopping_an_export_in_wsl_ends_its_linux_process(run, monkeypatch):
    """Every long Linux process of a job can be ended by Stop: like the training, the converter needs its pid file."""
    old_job("r", kind="build")
    monkeypatch.setattr(trainenv, "is_wsl", lambda cfg=None: True)
    monkeypatch.setattr(trainenv, "settings", lambda cfg=None: {"backend": "wsl", "distro": "D"})
    monkeypatch.setattr(trainenv, "_wsl_exe", lambda: "wsl.exe")
    monkeypatch.setattr(trainenv, "wsl_home", lambda d: "/root")
    asked, cmds = [], []
    monkeypatch.setattr(trainenv, "stop_pid", lambda f, cfg=None: asked.append(f))

    async def fake(self, cs):  # the converter is running when Stop is pressed
        cmds.extend(cs)
        self.stop()
    monkeypatch.setattr(train.Job, "run_cmds", fake)

    async def go():
        await builder.start_export("r").task
    run(go())
    conv = next(c for c in cmds if any("convert_hf_to_gguf" in x for x in c))
    assert asked and any(asked[0] in part for part in conv), "Stop only ends wsl.exe; the Linux converter has no pid file"


def test_an_export_can_be_repeated_when_the_merge_failed(run, monkeypatch):
    """"Retry GGUF export" leads to a GGUF or says how to get one, also when the failed step was the merge."""
    old_job("r", status="failed")
    monkeypatch.setattr(train.Job, "run_cmds", lambda self, cs: _ok(self))
    (train.JOBS / "r" / "base_path.txt").write_text("C:/base", encoding="utf-8")
    shown = next(m for m in train.my_models() if m["id"] == "r")
    assert shown["export_error"]  # this makes the page show the button "Retry GGUF export"
    seen = []

    async def go():
        for _ in range(2):
            job = train.start_export_gguf("r")
            await job.task
            seen.append(job.cfg.get("export_error"))
    run(go())
    assert not any(s and "did not finish its merge step" in s for s in seen), seen


@pytest.mark.parametrize("merged", [True, False])
def test_an_export_downloads_the_base_model_only_for_a_merge(run, monkeypatch, merged):
    """With the merged model at hand (always after a rented machine) a broken download must not cost the GGUF."""
    old_job("r")
    out = train.job_out("r", train.job_cfg("r"))
    (out / "adapter").mkdir(parents=True, exist_ok=True)
    if merged:
        (out / "merged").mkdir()
    (train.JOBS / "r" / "base_path.txt").write_text("C:/base", encoding="utf-8")
    cmds = []

    async def fake(self, cs):
        cmds.extend([[str(x) for x in c] for c in cs])
        self.status = "done"
    monkeypatch.setattr(train.Job, "run_cmds", fake)

    async def go():
        await train.start_export_gguf("r").task
    run(go())
    assert any("snapshot_download" in x for c in cmds for x in c) is not merged
    lora = next(c for c in cmds if any("convert_lora_to_gguf" in x for x in c))
    base = lora[lora.index("--base") + 1].replace("\\", "/")
    assert base.endswith("/merged") if merged else base == "C:/base"


@pytest.mark.parametrize("script", ["eval_script.py", "train_script.py"])
def test_an_answer_ends_with_the_chat_turn(script):
    """Qwen 3.5's settings name only <|endoftext|>: without <|im_end|> the model goes on with questions of its own."""
    import ast
    from types import SimpleNamespace as O
    src = (Path(train.__file__).parent / script).read_text(encoding="utf-8")
    tree = ast.parse(src)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "generate"]
    assert calls and all(any(k.arg == "eos_token_id" and "stop_ids" in ast.unparse(k.value) for k in c.keywords) for c in calls)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "stop_ids")
    ns = {}
    exec(compile(ast.Module([fn], []), script, "exec"), ns)  # the script itself needs PyTorch

    def ids(own, eos, vocab):
        return ns["stop_ids"](O(generation_config=O(eos_token_id=own)), O(eos_token_id=eos, get_vocab=lambda: vocab))
    assert ids(4, 6, {"<|im_end|>": 6}) == [4, 6] and ids([4, 6], 4, {"<|im_end|>": 6}) == [4, 6]
    assert ids(None, 2, {}) == [2] and ids(None, None, {}) == []


def test_the_test_bench_scores_the_answer_and_not_the_thoughts():
    """What a model thinks is kept apart; thoughts that were cut off are no answer."""
    import ast
    src = (Path(train.__file__).parent / "eval_script.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "split_thoughts")
    ns = {}
    exec(compile(ast.Module([fn], []), "eval_script", "exec"), ns)  # the script itself needs PyTorch
    split = ns["split_thoughts"]
    assert split("Canberra.", False) == ("Canberra.", "")
    assert split("Let me see.\n</think>\n\nCanberra.", True) == ("Canberra.", "Let me see.")
    assert split("<think>\nLet me see.\n</think>\n\nCanberra.", False) == ("Canberra.", "Let me see.")
    assert split("Let me see. Sydney or", True) == ("", "Let me see. Sydney or")
    assert split("<think>Sydney or", False) == ("", "Sydney or")
    assert split("The tag </think> ends the thoughts.", False) == ("The tag </think> ends the thoughts.", "")


@pytest.mark.parametrize("think", [False, True])
def test_a_test_run_says_whether_the_models_may_think(run, monkeypatch, think):
    """Off unless it is chosen, the same for every model of the run, and with room for the thoughts besides the answer."""
    from flintbox import llm as llm_mod
    old_job("r")
    (train.job_out("r") / "adapter").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(evals, "env_python", lambda: Path(sys.executable))
    seen = []

    async def cmds(self, cs):
        self.status = "done"

    async def complete(self, messages, **k):
        seen.append(k)
        return {"content": "" if think else "yes", "reasoning": "hm", "finish_reason": "length"}
    monkeypatch.setattr(train.Job, "run_cmds", cmds)
    monkeypatch.setattr(llm_mod.LLM, "complete", complete)
    monkeypatch.setattr(config, "get_provider", lambda cfg, pid=None: {"id": "p", "name": "P", "base_url": "http://127.0.0.1:9/v1"})
    evals.save_set("s", [{"prompt": "q", "reference": "yes"}])

    async def go():
        r = evals.start_run("s", [{"kind": "adapter", "job": "r"}, *ENDPOINT], max_new_tokens=100, **({"think": True} if think else {}))
        await train.JOBS_LIVE[r["id"]].task
        return r["id"]
    rid = run(go())
    cfg = json.loads((evals.RUNS / rid / "config.json").read_text(encoding="utf-8"))
    assert cfg["think"] is think and evals.get_run(rid)["think"] is think
    assert seen[0]["extra"] == {"chat_template_kwargs": {"enable_thinking": think}}
    assert cfg["max_new_tokens"] == seen[0]["max_tokens"] == (100 + evals.THINK_ROOM if think else 100)
    out = next(o for o in evals.get_run(rid)["results"][0]["outputs"].values())
    assert ("length limit" in out["error"] if think else out["text"] == "yes") and out["thoughts"] == "hm"


def test_the_judge_answers_without_thinking_first(run, monkeypatch):
    """A judge that thinks used up its few tokens on some questions, which then had no score."""
    from flintbox import llm as llm_mod
    extras = []

    async def complete(self, messages, **k):
        extras.append(k.get("extra"))
        return {"content": '{"A": 7}', "reasoning": "", "finish_reason": "stop"}
    monkeypatch.setattr(llm_mod.LLM, "complete", complete)
    monkeypatch.setattr(config, "get_provider", lambda cfg, pid=None: {"id": "p", "name": "P", "base_url": "http://127.0.0.1:9/v1"})
    evals.save_set("s", [{"prompt": "q", "reference": "yes"}])

    async def go():
        r = evals.start_run("s", ENDPOINT, use_judge=True)
        await train.JOBS_LIVE[r["id"]].task
    run(go())
    assert extras[-1] == {"chat_template_kwargs": {"enable_thinking": False}}


def test_a_service_without_a_switch_for_thinking_is_asked_again_without_it():
    from flintbox import llm as llm_mod
    base, extra = "https://service.example/v1", {"chat_template_kwargs": {"enable_thinking": False}}
    try:
        assert llm_mod.learn(base, "m", "HTTP 400: Unrecognized request argument supplied: chat_template_kwargs")
        assert llm_mod.adapt({"model": "m", **extra}, base) == {"model": "m"}
        assert not llm_mod.learn(base, "m", "HTTP 400: Unrecognized request argument supplied: chat_template_kwargs")
        assert llm_mod.adapt({"model": "other", **extra}, base) == {"model": "other", **extra}
    finally:
        llm_mod._other.pop((base, "m"), None)


async def _ok(job):
    job.status = "done"


def test_builds_stay_listed_behind_many_data_prep_jobs():
    """The list of builds shows the builds, also when 50 newer jobs of other programs exist."""
    old_job("20260101-000000-aaaa", kind="build", started=1)
    for i in range(50):
        old_job(f"20260102-0000{i:02d}-bbbb", kind="dataprep", started=100 + i)
    from flintbox import server
    assert [j["id"] for j in asyncio.run(server.builder_jobs())] == ["20260101-000000-aaaa"]


def test_a_trained_adapter_stays_selectable_behind_many_other_jobs(run, monkeypatch):
    """The test bench and Insight offer every trained adapter that My models shows."""
    async def no_ollama():
        return {"models": []}
    monkeypatch.setattr(insight.hub, "ollama_status", no_ollama)
    old_job("the-adapter", started=1)
    for i in range(40):
        old_job(f"p{i}", kind="dataprep", started=100 + i)
    assert [m["id"] for m in train.my_models()] == ["the-adapter"]
    assert [j["id"] for j in run(insight.sources())["jobs"]] == ["the-adapter"]


def test_an_adapter_whose_export_was_cut_off_is_offered_for_testing(run, monkeypatch):
    """After the program was closed during a job, that run is "interrupted" everywhere; the pages hide "running" ones."""
    async def no_ollama():
        return {"models": []}
    monkeypatch.setattr(insight.hub, "ollama_status", no_ollama)
    old_job("r", status="running")
    assert train.list_jobs()[0]["status"] == "interrupted"
    assert run(insight.sources())["jobs"][0]["status"] == "interrupted"


def test_two_quick_starts_make_one_build(run, monkeypatch, tmp_path):
    """While one build is being prepared (GPU check), a second start is refused as "already being built"."""
    prep = tmp_path / "prep"
    prep.mkdir()
    monkeypatch.setattr("flintbox.dataprep.inspect", lambda *a, **k: {"dir": str(prep), "docs": 1, "tokens_est": 1})

    async def free():
        await asyncio.sleep(0.1)
        return []
    monkeypatch.setattr(builder, "free_gpu", free)
    monkeypatch.setattr(builder, "gpu_users", lambda: [])
    monkeypatch.setattr(builder, "export", lambda job: _ok(job))
    monkeypatch.setattr(builder, "SCRIPT", script(tmp_path, "import time; time.sleep(1)"))
    d = builder.default_design()
    d["data"]["folder"], d["device"] = str(prep), "cpu"

    async def go():
        r = await asyncio.gather(builder.start_build(d), builder.start_build(d), return_exceptions=True)
        jobs = [x for x in r if isinstance(x, train.Job)]
        for j in jobs:
            j.stop()
        await asyncio.gather(*(j.task for j in jobs))
        return jobs
    assert len(run(go())) == 1


def test_a_build_that_cannot_start_leaves_no_ghost(run, monkeypatch, tmp_path):
    """A build refused because its folder cannot be made does not appear in the list as an interrupted build."""
    monkeypatch.setattr("flintbox.dataprep.inspect", lambda *a, **k: {"dir": str(tmp_path), "docs": 1, "tokens_est": 1})

    async def free():
        return []
    monkeypatch.setattr(builder, "free_gpu", free)
    monkeypatch.setattr(builder, "gpu_users", lambda: [])
    (tmp_path / "file").write_text("x")
    d = builder.default_design()
    d["data"]["folder"], d["out"]["root"] = str(tmp_path), str(tmp_path / "file")  # e.g. a drive that is not there
    with pytest.raises(Exception):
        run(builder.start_build(d))
    assert [j["status"] for j in train.list_jobs()] == []


@pytest.mark.parametrize("key", ["batch", "seq_len", "grad_accum"])
def test_a_build_with_an_empty_number_is_refused(key):
    """An emptied field arrives as 0. The build is refused at once, like on Adapt a model, not after hours of preparation."""
    d = builder.default_design()
    d["train"][key] = 0
    with pytest.raises(RuntimeError):
        builder.validate(d)


def test_the_own_training_is_not_a_foreign_program(run, monkeypatch):
    """The page offers "Stop it" for other programs on the GPU. Flintbox's own training must not be one of them."""
    real = subprocess.run

    async def go():
        job = train.Job("train", {"name": "x", "base_model": "b"})
        train.JOBS_LIVE[job.id] = job
        job.go(job.run_cmds([[PY, "-c", "import os,time;print('pid',os.getpid(),flush=True);time.sleep(20)"]]))
        try:
            assert await until(lambda: job.log.exists() and "\npid " in job.log.read_text())
            pid = job.log.read_text().split("\npid ")[1].split()[0]  # the python that computes, as nvidia-smi shows it

            def smi(cmd, *a, **k):
                if cmd[0] == "nvidia-smi":
                    line = f"|    0   N/A  N/A    {pid:>8}      C   ...python.exe                    N/A      |\n"
                    return subprocess.CompletedProcess(cmd, 0, line, "")
                return real(cmd, *a, **k)
            monkeypatch.setattr(subprocess, "run", smi)
            return await asyncio.to_thread(builder.gpu_users)
        finally:
            monkeypatch.setattr(subprocess, "run", real)
            job.stop()
            await job.task
    assert run(go()) == []


def test_stop_ends_the_kernel_installation_of_a_build(run, monkeypatch, tmp_path):
    """Stop during "installing fast kernels" ends that installation: it changes the environment the next job uses."""
    marker = tmp_path / "installed"
    fake = script(tmp_path, f"import time; time.sleep(1.2); open({str(marker)!r}, 'w').close()")
    real = subprocess.run
    monkeypatch.setattr(builder.shutil, "which", lambda n: "uv" if n == "uv" else shutil.which(n))

    def srun(cmd, *a, **k):
        if cmd[0] == "uv":
            return real([PY, str(fake)], *a, **k)
        if "find_spec('fla')" in str(cmd[-1]):
            return subprocess.CompletedProcess(cmd, 1)
        return real(cmd, *a, **k)
    monkeypatch.setattr(builder.subprocess, "run", srun)
    popen = subprocess.Popen
    monkeypatch.setattr(builder.subprocess, "Popen", lambda cmd, *a, **k: popen([PY, str(fake)] if cmd[0] == "uv" else cmd, *a, **k))  # never the real uv

    async def go():
        job = train.Job("build", {"name": "x"})
        train.JOBS_LIVE[job.id] = job
        job.go(asyncio.to_thread(builder._ensure_fla, job))
        assert await until(lambda: "installing flash" in job.log.read_text() if job.log.exists() else False)
        await asyncio.sleep(0.2)
        train.stop_job(job.id)
        await job.task
    run(go())
    assert not marker.exists()


def test_a_deleted_test_run_stays_deleted(run, monkeypatch, tmp_path):
    """Deleting a test run that is still working removes it for good."""
    monkeypatch.setattr(evals, "SCRIPT", script(tmp_path, "import time; time.sleep(20)"))
    evals.save_set("s", ITEMS)

    async def go():
        r = evals.start_run("s", [{"kind": "base", "base_model": "org/base"}])
        job = train.JOBS_LIVE[r["id"]]
        assert await until(lambda: job.proc is not None)
        await asyncio.sleep(0.1)
        evals.delete_run(r["id"])
        await asyncio.gather(job.task, return_exceptions=True)
    run(go())
    assert [r["id"] for r in evals.list_runs()] == []


def test_the_answers_of_an_interrupted_test_are_shown():
    """Answers a test run had written before the program was closed are shown with the interrupted run."""
    d = evals.RUNS / "r"
    d.mkdir(parents=True)
    items = [evals._clean_item(i) for i in ITEMS]
    (d / "run.json").write_text(json.dumps({"id": "r", "set": "s", "variants": [{"id": "base", "kind": "base", "label": "Base"}], "status": "running",
                                            "started": 1.0, "items": items, "results": [{"item": i, "outputs": {}} for i in range(6)]}))
    (d / "results.jsonl").write_text(json.dumps({"event": "result", "item": 0, "variant": "base", "text": "Budapest"}) + "\n")
    r = evals.live_partial("r")
    assert r["status"] == "interrupted"
    assert r["results"][0]["outputs"].get("base", {}).get("text") == "Budapest"


def test_stop_ends_the_judging(run, llm):
    """Stop during "judging" sends no more questions to the (perhaps paid) judge model."""
    evals.save_set("s", ITEMS)

    async def go():
        r = evals.start_run("s", [{"kind": "endpoint", "provider": "p", "model": "m"}], use_judge=True)
        llm.hook = lambda: evals.stop_run(r["id"]) if llm.calls == 1 else None
        await train.JOBS_LIVE[r["id"]].task
    run(go())
    assert llm.calls == 1


def test_holding_out_examples_loses_none():
    """Every example taken out of a dataset is in the test set."""
    f = train.DATASETS / "d.jsonl"
    good = [{"messages": [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": f"a{i}"}]} for i in range(10)]
    odd = [{"messages": [{"role": "system", "content": "s"}, {"role": "assistant", "content": f"greeting {i}"}]} for i in range(10)]
    f.write_text("".join(json.dumps(x) + "\n" for x in good + odd), encoding="utf-8")
    evals.set_from_dataset("t", "d", n=10)
    left = len(f.read_text(encoding="utf-8").splitlines())
    assert left + len(evals.get_set("t")["items"]) == 20


def test_insight_describes_the_file_that_is_there_now(tmp_path):
    """A model file replaced under the same name (a new export) is analysed again, not answered from the old one."""
    p = tmp_path / "Kérdés modell" / "ő.gguf"
    gguf(p, {"blk.0.attn_k.weight": [4, 4]})
    assert insight.analyze(str(p))["totals"]["params"] == 16
    gguf(p, {"blk.0.attn_k.weight": [8, 8]})
    assert insight.analyze(str(p))["totals"]["params"] == 64


def test_after_a_slow_start_the_inspector_answers_the_right_question(run, monkeypatch, tmp_path):
    """When the worker starts too slowly for one request, later requests still get their own answers."""
    monkeypatch.setattr(probe, "SCRIPT", script(tmp_path, (
        "import json,sys,time\n"
        "time.sleep(1)\n"
        "print('@@'+json.dumps({'ready':True}),flush=True)\n"
        "for l in sys.stdin:\n"
        "    print('@@'+json.dumps({'ok':True,'result':json.loads(l)}),flush=True)\n")))
    w = probe.Worker()
    real = w._read
    monkeypatch.setattr(w, "_read", lambda t: real(0.2 if t == 120 else 10))  # 120 s for the start, here 0.2 s
    monkeypatch.setattr(train, "_child_env", lambda: dict(os.environ))

    async def go():
        got = []
        try:
            for i in range(4):
                try:
                    got.append((await w.call({"cmd": "weights", "name": i}))["name"] == i)
                except Exception as e:  # noqa: BLE001
                    got.append(f"error: {e!r}")
                    if i == 0:
                        await asyncio.sleep(1.2)
        finally:
            p = w.proc
            w.stop()
            if p:
                await p.wait()
        return got
    got = run(go())
    assert got[2:] == [True, True] or got[1:3] == [True, True], got


def test_a_deleted_gguf_can_be_exported_again():
    """My models offers the export again when the GGUF was deleted and the model is still there."""
    d = old_job("b", kind="build")
    train.save_job_cfg("b", gguf=str(d / "out" / "gone-Q8_0.gguf"), gguf_quant="Q8_0")
    m = train.my_models()[0]
    assert not [f for f in m["files"] if f["kind"] == "gguf"]
    assert m["export_error"], "the page shows the export button only with this text"


def test_a_model_whose_gguf_was_deleted_is_not_offered_as_set_up(monkeypatch):
    """An engine setup whose file is gone is not shown as ready ("starts on first use")."""
    d = old_job("b", kind="build")
    g = d / "out" / "m-Q8_0.gguf"
    gguf(g, {"blk.0.attn_k.weight": [4, 4]})
    train.save_job_cfg("b", gguf=str(g))
    engine.deploy_gguf("b")
    g.unlink()
    dep = train.my_models()[0]["deployments"]
    assert not dep or dep[0].get("missing") or dep[0].get("error"), dep


def test_the_page_of_a_build_names_its_folder():
    """New model has a row "Folder" for a build; the server gives the folder, as it does for a training."""
    d = old_job("b", kind="build")
    assert train.job_info("b")["outputs"].get("folder") == str(d / "out")


def test_ollama_on_another_port_can_be_added_once(monkeypatch):
    """With OLLAMA_HOST on another port, "Add to Flintbox" adds one connection, and My models then shows it as added."""
    from flintbox import hub
    monkeypatch.setattr(hub, "OLLAMA", "http://127.0.0.1:11999")
    keep = copy.deepcopy(config.load())
    try:
        cfg = config.load()
        cfg["providers"] = []
        config.save(cfg)
        train.set_in_flintbox_ollama("a", True)
        train.set_in_flintbox_ollama("b", True)
        ids = [p["id"] for p in config.load()["providers"]]
        assert (train.ollama_in_flintbox("a"), ids) == (True, ["ollama"])
    finally:
        config.save(keep)


@pytest.mark.parametrize("status", ["stopped", "interrupted"])
def test_an_exported_unfinished_build_is_still_marked_as_unfinished(run, monkeypatch, status):
    """The last saved model of a build that did not finish is not shown as a finished ("done") model after its export."""
    d = old_job("b", kind="build", status="running" if status == "interrupted" else status)

    async def convert(self, cmds):
        gguf(d / "out" / "b-Q8_0.gguf", {"blk.0.attn_k.weight": [4, 4]})
        self.status = "done"
    monkeypatch.setattr(train.Job, "run_cmds", convert)

    async def go():
        await builder.start_export("b").task
    run(go())
    m = train.my_models()[0]
    assert [f["kind"] for f in m["files"]] == ["gguf", "model"]
    assert m["error"] or m["export_error"] or m["status"] != "done", "nothing tells that this is a half-trained model"


@pytest.mark.parametrize("stopped", [True, False])
def test_closing_the_window_delivers_the_stop(tmp_path, stopped):
    """Closing the window of the installed Model Builder gives rented.close() the seconds it needs to pass a Stop on; without one it
    does not wait."""
    mark = tmp_path / "delivered"
    code = textwrap.dedent(f"""
        import asyncio, sys, time, types
        class Any:
            def __getattr__(self, n): return lambda *a, **k: None
        w = types.ModuleType("webview")
        w.settings, w.FileDialog = {{}}, Any()
        w.create_window = lambda *a, **k: Any()
        w.start = lambda boot, **k: boot()          # the window is open until the page is loaded, then the user closes it
        sys.modules["webview"] = w
        from flintbox import desktop, rented, train
        async def close():
            await asyncio.sleep(1)                   # one ssh connection
            open({str(mark)!r}, "w").close()
        rented.close = close
        if {stopped}:
            train.JOBS_LIVE["r"] = types.SimpleNamespace(kind="train", proc=None, task=asyncio.Future(loop=asyncio.new_event_loop()), status="stopped", cfg={{"attempt": "r-1"}})
        sys.argv = ["x"]
        desktop.main("modelbuilder")""")
    home = tmp_path / "home"
    r = subprocess.run([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT, timeout=60,
                       env={**os.environ, "FLINTBOX_HOME": str(home), "FLINTBOX_PORT": "8230", "CUDA_VISIBLE_DEVICES": ""})
    log = "".join(f.read_text(errors="replace")[-600:] for f in home.rglob("*.log"))
    assert r.returncode == 0 and "Traceback" not in log + r.stdout, r.stdout + log
    assert mark.exists() == stopped, "the program was gone before the rented machine could be told"


def a_build(monkeypatch, tmp_path, worker: str) -> dict:
    """A design whose build runs `worker` instead of the training."""
    (tmp_path / "prep").mkdir()
    monkeypatch.setattr("flintbox.dataprep.inspect", lambda *a, **k: {"dir": str(tmp_path / "prep"), "docs": 1, "tokens_est": 1})

    async def free():
        return []
    monkeypatch.setattr(builder, "free_gpu", free)
    (tmp_path / "worker.py").write_text(worker, encoding="utf-8")
    monkeypatch.setattr(builder, "SCRIPT", tmp_path / "worker.py")
    d = builder.default_design()
    d["data"]["folder"], d["device"] = str(tmp_path / "prep"), "cpu"
    return d


def test_a_build_does_not_start_beside_a_running_training_without_a_word(run, monkeypatch, tmp_path):
    """While an own training computes on the graphics card, "Build" says so first (as it did until 0.24.17)."""
    design = a_build(monkeypatch, tmp_path, "import time; time.sleep(20)")
    real = subprocess.run

    async def go():
        job = train.Job("train", {"name": "my training", "base_model": "b"})
        train.JOBS_LIVE[job.id] = job
        job.go(job.run_cmds([[PY, "-c", "import os,time;print('pid',os.getpid(),flush=True);time.sleep(20)"]]))
        started = None
        try:
            assert await until(lambda: job.log.exists() and "\npid " in job.log.read_text())
            pid = job.log.read_text().split("\npid ")[1].split()[0]

            def smi(cmd, *a, **k):
                if cmd[0] == "nvidia-smi":
                    line = f"|    0   N/A  N/A    {pid:>8}      C   ...python.exe                    N/A      |\n"
                    return subprocess.CompletedProcess(cmd, 0, line, "")
                return real(cmd, *a, **k)
            monkeypatch.setattr(subprocess, "run", smi)
            try:
                started = await builder.start_build(design)
            except RuntimeError as e:
                return str(e)
            return ""
        finally:
            monkeypatch.setattr(subprocess, "run", real)
            for j in filter(None, (started, job)):
                j.stop()
                await j.task
    said = run(go())
    assert "my training" in said, "the build started beside the training, and nothing was said"


@pytest.mark.parametrize("closed", [False, True], ids=["same-program", "after-restart"])
def test_a_finished_build_is_not_called_unfinished_after_a_stopped_export(run, monkeypatch, tmp_path, closed):
    """Stop during the GGUF export of a build whose training was complete: exported again, it is the finished model."""
    design = a_build(monkeypatch, tmp_path, (
        "import json,sys;from pathlib import Path\n"
        "c=json.load(open(sys.argv[1],encoding='utf-8'));m=Path(c['model_dir']);m.mkdir();(m/'config.json').write_text('{}')\n"
        "open(c['metrics_path'],'a').write(json.dumps({'event':'phase','phase':'trained'})+'\\n')\n"))
    monkeypatch.setattr(builder, "gpu_users", lambda: [])
    conv = tmp_path / "conv"
    conv.mkdir()
    slow = tmp_path / "slow"
    slow.touch()
    (conv / "convert_hf_to_gguf.py").write_text(
        "import sys,time,os\n"
        f"if os.path.exists({str(slow)!r}): time.sleep(30)\n"
        "open(sys.argv[sys.argv.index('--outfile')+1],'wb').write(b'GGUF')\n", encoding="utf-8")
    monkeypatch.setattr(train, "converter_dir", lambda: conv)

    async def go():
        job = await builder.start_build(design)
        log = lambda: job.log.read_text("utf-8", "replace") if job.log.exists() else ""  # noqa: E731
        assert await until(lambda: "convert_hf_to_gguf" in log()), log()
        await asyncio.sleep(0.2)
        job.stop()
        await job.task
        assert job.status == "stopped" and not job.cfg.get("error")
        slow.unlink()
        if closed:
            train.JOBS_LIVE.clear()
        await builder.start_export(job.id).task
    run(go())
    m = train.my_models()[0]
    assert m["status"] == "done" and [f["kind"] for f in m["files"]] == ["gguf", "model"]
    assert not m["error"], m["error"]


@pytest.mark.parametrize("ended", [False, True], ids=["stopped-in-training", "marked-by-mistake"])
def test_only_a_build_stopped_in_its_training_is_called_unfinished(run, monkeypatch, tmp_path, ended):
    """The note of a build stopped half way stays; the one that an earlier version gave to a finished build goes."""
    note = "This build was stopped before its end. This is the last model it had saved, not the finished one."
    d = old_job("half", "build", "stopped", **({"error": note} if ended else {}))
    lines = [{"event": "step", "step": 1, "phase": "pretrain"}, {"event": "phase", "phase": "trained" if ended else "finetune"}]
    (d / "metrics.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    conv = tmp_path / "conv"
    script(conv, "import sys; open(sys.argv[sys.argv.index('--outfile')+1],'wb').write(b'GGUF')", "convert_hf_to_gguf.py")
    monkeypatch.setattr(train, "converter_dir", lambda: conv)

    async def go():
        await builder.start_export("half").task
    run(go())
    m = train.my_models()[0]
    assert m["status"] == "done" and (m["error"] or "") == ("" if ended else note)


def cut_off(run, llm, judged: bool) -> str:
    """A test run whose program was closed: while judging, or before all answers were there."""
    evals.save_set("s", ITEMS)

    async def go():
        r = evals.start_run("s", ENDPOINT, use_judge=judged)
        f = evals.RUNS / r["id"]

        async def never():
            await asyncio.sleep(60)
        llm.hook = never
        if judged:
            assert await until(lambda: llm.calls)
        else:  # all but the last answer
            await train.JOBS_LIVE[r["id"]].task
            keep = (f / "results.jsonl").read_text(encoding="utf-8").splitlines(True)[:-1]
            (f / "results.jsonl").write_text("".join(keep), encoding="utf-8")
            (f / "run.json").write_text(json.dumps(r | {"status": "running", "summary": {}, "results": [
                {"item": i, "outputs": {}} for i in range(len(ITEMS))]}), encoding="utf-8")
        saved = (f / "run.json").read_text(encoding="utf-8")
        t = train.JOBS_LIVE[r["id"]].task
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
        (f / "run.json").write_text(saved, encoding="utf-8")  # the program was gone: nothing was written after this
        train.JOBS_LIVE.clear()
        return r["id"]
    rid = run(go())
    llm.calls, llm.hook = 0, None
    return rid


def test_a_stopped_test_run_can_be_judged(run, llm):
    """"Judge" on a test run that was stopped scores the answers it has."""
    evals.save_set("s", ITEMS)

    async def go():
        r = evals.start_run("s", ENDPOINT, use_judge=True)

        async def stop():
            evals.stop_run(r["id"])
        llm.hook = stop
        await train.JOBS_LIVE[r["id"]].task
        llm.calls, llm.hook = 0, None
        await evals.judge(r["id"])
        return evals.live_partial(r["id"])
    r = run(go())
    assert r["status"] == "stopped"
    scored = sum("judge" in o.get("scores", {}) for x in r["results"] for o in x["outputs"].values())
    assert (llm.calls > 0, scored, bool(r.get("judged"))) == (True, len(ITEMS), True)


def test_a_run_cut_off_while_judging_keeps_the_score_of_each_answer(run, llm):
    """The scores of the single answers, which are in the run's file, are shown after a restart."""
    rid = cut_off(run, llm, judged=True)
    r = evals.live_partial(rid)
    assert r["status"] == "interrupted" and r["summary"]
    assert [o.get("scores", {}).get("f1") for x in r["results"] for o in x["outputs"].values()] == [1.0] * len(ITEMS)


def test_the_answers_of_a_cut_off_run_can_be_judged(run, llm):
    """The page shows the answers of a cut-off run and a Judge button: it asks the judge about these answers."""
    rid = cut_off(run, llm, judged=False)
    assert len([1 for x in evals.live_partial(rid)["results"] if x["outputs"]]) == len(ITEMS) - 1
    run(evals.judge(rid))
    r = evals.live_partial(rid)
    vid = r["variants"][0]["id"]
    assert (llm.calls, r["summary"][vid]["n"], r["summary"][vid].get("judge")) == (len(ITEMS) - 1, len(ITEMS) - 1, 0.8)


def test_a_stopped_training_stays_on_its_page_behind_many_other_jobs():
    """Adapt a model lists a stopped training (its Continue button is only there), however many Data Prep jobs are newer."""
    from fastapi.testclient import TestClient
    from flintbox import auth, server
    d = old_job("stopped-run", status="stopped")
    c = d / "out" / "checkpoints" / "checkpoint-5"
    c.mkdir(parents=True)
    (c / "trainer_state.json").write_text("{}")
    for i in range(50):
        old_job(f"prep-{i}", kind="dataprep", started=100.0 + i)
    js = (Path(train.__file__).parent / "static" / "training.js").read_text(encoding="utf-8")
    url = re.search(r'T\.jobs = \(?await api\("([^"]+)"', js).group(1)  # what the page asks for
    r = TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers()).get(url)
    assert r.status_code == 200, r.text
    assert "stopped-run" in [j["id"] for j in r.json() if j["kind"] == "train"]


def test_judge_right_after_stop_waits_for_the_last_answer(run, llm, monkeypatch):
    """Stop, and Judge at once, while the model still works on a question: the answers are judged, not an empty run."""
    evals.save_set("s", ITEMS)
    first = llm.complete

    async def slow(self, *a, **k):
        await asyncio.sleep(.2)
        return await first(self, *a, **k)
    monkeypatch.setattr(llm, "complete", slow)

    async def go():
        r = evals.start_run("s", ENDPOINT)
        await asyncio.sleep(.5)
        evals.stop_run(r["id"])
        await evals.judge(r["id"])
        return evals.live_partial(r["id"])
    r = run(go())
    scores = [o["scores"].get("judge") for x in r["results"] for o in x["outputs"].values()]
    assert scores and set(scores) == {.8} and r.get("judged") and r["status"] == "stopped"


def test_an_ollama_model_with_capitals_is_not_replaced(run, monkeypatch, tmp_path):
    """Ollama takes "support" and the user's own "Support" for one model: the new one needs another name, and keeps it."""
    d = train.JOBS / "capitals"
    (d / "out").mkdir(parents=True)
    gguf = d / "out" / "m.gguf"
    gguf.write_bytes(b"GGUF")
    (d / "job.json").write_text(json.dumps({"id": "capitals", "kind": "train", "status": "done", "started": 1.0, "ended": 1.0,
                                            "cfg": {"name": "Support", "base_model": "org/base", "gguf": str(gguf)}}), encoding="utf-8")
    real, listed, made = subprocess.run, ["Support:latest"], []

    def sub(cmd, *a, **k):
        if cmd[0] == "ollama":
            return subprocess.CompletedProcess(cmd, 0, "NAME  ID  SIZE  MODIFIED\n" + "".join(f"{x}  abc  1 GB  2 days ago\n" for x in listed), "")
        return real(cmd, *a, **k)

    async def cmds(self, cs):
        made.append(cs[0][2])
        self.status = "done"
    monkeypatch.setattr(train.shutil, "which", lambda n: "ollama" if n == "ollama" else None)
    monkeypatch.setattr(subprocess, "run", sub)
    monkeypatch.setattr(train.Job, "run_cmds", cmds)

    async def go():
        await train.start_ollama_import("capitals").task
    run(go())
    listed.append(made[0])
    run(go())  # set up again: its own model is the one that is replaced
    assert [m.removesuffix(":latest") for m in made] == ["support-2"] * 2


def test_a_batch_that_does_not_fit_is_halved_before_the_training():
    """The step still learns from as many examples; when not even one fits, the run says so instead of ending later."""
    import ast
    import math
    src = (Path(train.__file__).parent / "train_script.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "fitting_batch")
    ns = {"math": math}
    exec(compile(ast.Module([fn], []), "train_script", "exec"), ns)  # the script itself needs PyTorch
    tried = []

    def up_to(n):
        return lambda bs: tried.append(bs) or bs <= n
    fit = ns["fitting_batch"]
    assert fit(4, 2, up_to(9)) == (4, 2) and tried == [4]
    assert fit(4, 2, up_to(2)) == (2, 4) and fit(4, 2, up_to(1)) == (1, 8) and fit(3, 2, up_to(1)) == (1, 6)
    assert fit(4, 2, up_to(0)) == (0, 0) and fit(1, 8, up_to(0)) == (0, 0)
    assert src.index("fitting_batch(BS, GA, longest_fit)") < src.index("per_device_train_batch_size=BS") < src.index("trainer.train()")
