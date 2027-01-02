"""Whole programs working together: real processes, a real database, a scripted model (tests/live.py).

What a test of one function cannot show: that data survives a crash, that several programs share one data folder, that a
training starts, stops and is reported right, and that Flintbox comes back after its files were damaged."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from live import Program, ScriptedModel, asked, order


@pytest.fixture(scope="module")
def model():
    m = ScriptedModel()
    yield m
    m.close()


@pytest.fixture(scope="module")
def shared(tmp_path_factory, model):
    """Flintbox with a data folder that several tests use."""
    with Program(tmp_path_factory.mktemp("home"), model=model) as p:
        yield p


def test_every_program_starts_and_shows_its_page(tmp_path):
    programs, failed = {}, []

    def start(app):
        try:
            programs[app] = Program(tmp_path / app, app)
        except Exception as e:  # noqa: BLE001 - told by the test, not lost in the thread
            failed.append(f"{app}: {e}")
    threads = [threading.Thread(target=start, args=(app,)) for app in ("rag", "dataprep", "modelbuilder", "serve")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    try:
        assert not failed and len(programs) == 4
        for p in programs.values():
            page = p.http.get("/")
            assert page.status_code == 200 and "<html" in page.text
            assert p.http.get("/api/app", headers={"Authorization": "Bearer wrong"}).status_code == 401
            assert "Traceback" not in p.output()
    finally:
        for p in programs.values():
            p.kill()


def test_a_tool_call_waits_for_the_user_changes_a_file_and_can_be_undone(shared, tmp_path):
    f = tmp_path / "pump.txt"
    f.write_text("old")
    sid = shared.session(tmp_path, "ask")
    seen = []

    def yes(question):
        seen.append(f.read_text())  # nothing has happened before the answer
        return True
    events = shared.say(sid, order("write_file", path="pump.txt", content="new"), approve=yes)
    assert asked(events) == ["write_file"] and seen == ["old"] and f.read_text() == "new"
    assert "Finished after 1 tool calls" in shared.messages(sid)[-1]["content"]
    shared.post(f"/api/sessions/{sid}/rewind", {"turn": 1, "conversation": True})
    assert f.read_text() == "old" and shared.messages(sid) == []


def test_a_refused_call_changes_nothing(shared, tmp_path):
    sid = shared.session(tmp_path, "ask")
    events = shared.say(sid, order("write_file", path="x.txt", content="x"), approve=False)
    assert asked(events) == ["write_file"] and not (tmp_path / "x.txt").exists()
    assert any("denied" in str(m["content"]) for m in shared.messages(sid) if m["role"] == "tool")


def test_stop_ends_a_running_command(shared, tmp_path):
    sid = shared.session(tmp_path, "yolo")
    wait = f'& "{sys.executable}" -c "import time; time.sleep(50)"' if sys.platform == "win32" else "sleep 50"
    t = time.time()
    shared.say(sid, order("run_command", command=wait), stop_at="tool_call", seconds=30)
    assert time.time() - t < 20
    assert not shared.get(f"/api/sessions/{sid}")["running"]


def test_a_model_that_does_not_answer_is_reported_and_the_chat_goes_on(tmp_path, model):
    with Program(tmp_path / "home") as p:  # nothing listens at its model's address
        sid = p.session(tmp_path)
        events = p.say(sid, "hello")
        assert any(e["type"] == "error" for e in events), [e["type"] for e in events]
        cfg = p.get("/api/config")
        cfg["providers"][0]["base_url"] = model.url + "/v1"
        p.call("PUT", "/api/config", cfg)
        p.say(sid, "again")
        assert "Finished after 0" in p.messages(sid)[-1]["content"]


def test_a_conversation_survives_a_crash(tmp_path, model):
    with Program(tmp_path / "home", model=model) as p:
        sid = p.session(tmp_path)
        p.say(sid, "first question")
        before = p.messages(sid)
        model.delay = 5
        try:
            t = threading.Thread(target=lambda: _quiet(p.say, sid, "second question"))
            t.start()
            p.until(lambda: len(p.messages(sid)) > len(before), "the question was not saved")
            p.kill()  # in the middle of an answer
        finally:
            model.delay = 0
        t.join(20)
        p.start()
        after = p.messages(sid)
        assert after[:len(before)] == before and after[-1]["content"] == "second question"
        assert not p.get(f"/api/sessions/{sid}")["running"]
        p.say(sid, "third question")
        assert "Finished" in p.messages(sid)[-1]["content"]


def _quiet(fn, *a):
    try:
        fn(*a)
    except Exception:  # noqa: BLE001 – the program was ended on purpose
        pass


def test_two_programs_share_a_knowledge_base_and_conversations(shared, tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "pump.md").write_text("# Pump\n\nThe dry-run protection stops the pump after ten seconds.\n", encoding="utf-8")
    (docs / "valve.md").write_text("# Valve\n\nThe valve is made of bronze.\n", encoding="utf-8")
    with Program(shared.home, "rag") as rag:
        cid = rag.post("/api/rag/collections", {"name": "Station", "sources": [str(docs)], "embed_provider": "test",
                                                "embed_model": "embedder"})["id"]

        def ready():
            c = shared.get(f"/api/rag/collections/{cid}")  # the other program sees it
            return len(c["docs"]) == 2 and all(d["n_chunks"] for d in c["docs"])
        shared.until(ready, "the knowledge base was not indexed")
        hits = shared.post("/api/rag/search", {"query": "dry-run protection of the pump", "collections": [cid]})
        assert "ten seconds" in hits[0]["text"]
        answer = rag.post("/api/rag/ask", {"query": "When does the dry-run protection stop the pump?", "collections": [cid]})
        assert answer["answer"].startswith("Finished") and answer["hits"]

        errors = []

        def write(p, n):  # both write to the same database at the same moment
            try:
                for i in range(15):
                    p.post("/api/rag/collections", {"name": f"{n}-{i}"})
                    p.post("/api/sessions", {"workspace": str(tmp_path)})
            except AssertionError as e:
                errors.append(str(e))
        threads = [threading.Thread(target=write, args=(p, n)) for n, p in (("a", shared), ("b", rag))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors
        names = {c["name"] for c in rag.get("/api/rag/collections")}
        assert {f"{n}-{i}" for n in "ab" for i in range(15)} <= names


@pytest.mark.parametrize("name", ["flintbox.db", "config.json"])
def test_a_damaged_file_is_replaced_by_the_backup_at_the_next_start(tmp_path, model, name):
    with Program(tmp_path / "home", model=model) as p:
        sid = p.session(tmp_path)
        p.say(sid, "remember this")
        assert len(p.post("/api/data/backup")["made"]) >= 2
        p.kill()
        for f in p.home.glob(name + "-*"):
            f.unlink()
        (p.home / name).write_bytes(b"\0" * 5000)
        p.start()
        assert p.messages(sid)[0]["content"] == "remember this"
        assert p.get("/api/config")["active"]["model"] == "scripted"
        notes = p.get("/api/data")["notices"]
        assert any("damaged" in n["text"] for n in notes)
        assert list((p.home / "backups").glob("*damaged*"))


# ------------------------------------------------------------------ training
@pytest.fixture
def builder(tmp_path):
    """Model Builder with a stand-in for the training environment: Python without PyTorch. `behave(code)` says what
    happens when the training script loads it."""
    home = tmp_path / "home"
    env = home / "train-env"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(env)], check=True, timeout=60)
    site = next(env.glob("Lib/site-packages")) if sys.platform == "win32" else next(env.glob("lib/python*/site-packages"))
    sets = home / "train" / "datasets"
    sets.mkdir(parents=True)
    rec = {"messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]}
    (sets / "small.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
    with Program(home, "modelbuilder") as p:
        p.behave = lambda code: (site / "torch.py").write_text(code, encoding="utf-8")
        yield p


RUN = {"method": "lora", "base_model": "test/tiny", "dataset": "small", "name": "try"}


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    return Path(f"/proc/{pid}").exists()


def test_a_training_starts_and_can_be_aborted(builder):
    builder.behave("import os, time\nopen('pid.txt', 'w').write(str(os.getpid()))\ntime.sleep(300)\n")
    jid = builder.post("/api/adapt/start", RUN)["id"]
    folder = builder.home / "train" / "jobs" / jid
    pid = int(builder.until(lambda: (folder / "pid.txt").exists() and (folder / "pid.txt").read_text(), "it did not start"))
    job = builder.get(f"/api/train/jobs/{jid}")
    assert job["status"] == "running" and job["metrics"][0]["event"] == "start"
    cfg = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    assert cfg["base_model"] == "test/tiny" and Path(cfg["dataset_path"]).exists()  # its own copy of the data
    builder.post(f"/api/train/jobs/{jid}/stop")
    builder.until(lambda: not _alive(pid), "the training still runs after Stop")
    builder.until(lambda: builder.get(f"/api/train/jobs/{jid}")["ended"], "it was not marked as ended")
    assert builder.get(f"/api/train/jobs/{jid}")["status"] == "stopped"
    builder.restart()
    assert [j["status"] for j in builder.get("/api/train/jobs")] == ["stopped"]


def test_a_training_that_fails_says_why(builder):
    builder.behave("raise RuntimeError('CUDA out of memory: tried to allocate 2 GiB')\n")
    jid = builder.post("/api/adapt/start", RUN)["id"]
    builder.until(lambda: builder.get(f"/api/train/jobs/{jid}")["status"] == "failed", "the failure was not noticed")
    assert "out of memory" in builder.get(f"/api/train/jobs/{jid}")["log"]


def test_a_training_cut_off_by_a_crash_is_not_shown_as_running(builder):
    builder.behave("import time\ntime.sleep(300)\n")
    jid = builder.post("/api/adapt/start", RUN)["id"]
    builder.until(lambda: builder.get(f"/api/train/jobs/{jid}")["metrics"], "it did not start")
    builder.restart()  # ends the training too, like a power cut
    assert builder.get(f"/api/train/jobs/{jid}")["status"] == "interrupted"


def test_a_cut_off_training_continues_from_its_checkpoint(builder):
    builder.behave("import time\ntime.sleep(300)\n")
    jid = builder.post("/api/adapt/start", RUN)["id"]
    folder = builder.home / "train" / "jobs" / jid
    builder.until(lambda: builder.get(f"/api/train/jobs/{jid}")["metrics"], "it did not start")
    builder.restart()
    job = builder.get(f"/api/train/jobs/{jid}")
    assert job["status"] == "interrupted" and not job["resumable"]  # nothing saved yet
    assert "no checkpoint" in builder.post(f"/api/train/jobs/{jid}/resume", status=400)["detail"]
    half = folder / "out" / "checkpoints" / "checkpoint-9"  # written only partly: no trainer state
    half.mkdir(parents=True)
    ck = folder / "out" / "checkpoints" / "checkpoint-7"
    ck.mkdir()
    (ck / "trainer_state.json").write_text("{}", encoding="utf-8")
    assert builder.get(f"/api/train/jobs/{jid}")["resumable"]
    builder.behave("import json, sys\nopen('resume.txt', 'w').write(str(json.load(open(sys.argv[1]))['resume']))\n")
    builder.post(f"/api/train/jobs/{jid}/resume")
    builder.until(lambda: (folder / "resume.txt").exists() and (folder / "resume.txt").read_text(), "it did not start again")
    assert (folder / "resume.txt").read_text() == "True"
    assert [j["id"] for j in builder.get("/api/train/jobs")] == [jid]  # the same run, not a new one
    assert "continuing from checkpoint-7" in (folder / "log.txt").read_text(encoding="utf-8")


def test_wrong_settings_are_refused_before_anything_starts(builder):
    for bad, words in (({"dataset": "missing"}, "does not exist"), ({"base_model": ""}, "base model"),
                       ({"learning_rate": 5}, "learning_rate")):
        r = builder.post("/api/adapt/start", {**RUN, **bad}, status=400)
        assert words in r["detail"]
    assert builder.get("/api/train/jobs") == []
