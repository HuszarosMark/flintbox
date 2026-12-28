"""Runs, tests and exports of Model Builder: regressions."""
import json
import pytest
from flintbox import evals, insight, train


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


def test_the_newest_job_is_first_also_after_new_year(jobs):
    saved_job(jobs, "1231-235900-aaaa", "done", started=1000.0)
    saved_job(jobs, "0101-000100-bbbb", "done", started=2000.0)
    assert [j["id"] for j in train.list_jobs()][0] == "0101-000100-bbbb"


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
