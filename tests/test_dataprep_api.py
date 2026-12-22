"""Flintbox Data Prep – the program's HTTP API, as its page and the Builder use it (no model, no network)."""
import time

import pytest
from fastapi.testclient import TestClient

from flintbox import apps, auth
from flintbox.server import app

TEXT = ("Wind turbines convert the kinetic energy of moving air into electricity through a rotor and a generator. "
        "Their output grows with the cube of the wind speed, so a good site matters more than a bigger rotor. ") * 6


@pytest.fixture(scope="module")
def client():
    """One running server for the module (background jobs keep running between requests), as Flintbox Data Prep."""
    before = apps.APP
    apps.set_app("dataprep")
    try:
        with TestClient(app, base_url="http://127.0.0.1", headers=auth.headers()) as c:
            yield c
    finally:
        apps.set_app(before)


@pytest.fixture
def src(tmp_path):
    d = tmp_path / "src"
    d.mkdir()
    for i in range(2):
        (d / f"wind-{i}.md").write_text(f"# Wind {i}\n\n{TEXT}Note {i}.", encoding="utf-8")
    return d


def _spec(src, out, **kw):
    return {"name": "wind", "type": "continued", "out_dir": str(out), "sources": {"files": [str(src)]},
            "quality": {"llm": "off", "min_chars": 100}, **kw}


def _wait(client, jid, secs=30):
    end = time.time() + secs
    while time.time() < end:
        j = client.get(f"/api/train/jobs/{jid}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.2)
    raise AssertionError("the preparation did not finish")


def test_the_program_is_registered():
    a = apps.APPS["dataprep"]
    assert a["name"] == "Flintbox Data Prep" and a["exe"] == "Flintbox Data Prep.exe" and a["views"] == ["dataprep"]
    assert len({x["port"] for x in apps.APPS.values()}) == len(apps.APPS)


def test_the_page_contains_the_view(client):
    html = client.get("/").text
    assert 'id="view-dataprep"' in html and "/static/dataprep.js" in html
    assert client.get("/static/dataprep.js").status_code == 200


def test_meta(client):
    m = client.get("/api/dataprep/meta").json()
    assert [t["id"] for t in m["types"]][0] == "qlora"
    assert set(m["prompts"]) == {"clean", "examples", "rejected", "judge"}
    assert set(m["formats"]) == {"text", "chat", "preference"} and m["default"]["type"] == "qlora"
    assert "model" in m and isinstance(m["collections"], list)


def test_projects_round_trip(client):
    p = client.post("/api/dataprep/projects", json={"name": "api project", "type": "dora"}).json()
    assert p["id"] and p["type"] == "dora" and p["chat"]["pairs"] == 3
    p2 = client.post("/api/dataprep/projects", json={**p, "name": "renamed"}).json()
    assert p2["id"] == p["id"]
    names = [x["name"] for x in client.get("/api/dataprep/projects").json() if x["id"] == p["id"]]
    assert names == ["renamed"]
    assert client.delete(f"/api/dataprep/projects/{p['id']}").json() == {"ok": True}
    assert not any(x["id"] == p["id"] for x in client.get("/api/dataprep/projects").json())
    assert client.post("/api/dataprep/projects", json={"type": "bogus"}).status_code == 400


def test_bad_requests_are_400(client, tmp_path):
    assert client.post("/api/dataprep/start", json={"name": "x"}).status_code == 400            # no source
    assert client.post("/api/dataprep/status", json={"type": "bogus"}).status_code == 400
    assert client.post("/api/dataprep/inspect", json={"dir": str(tmp_path)}).status_code == 400
    assert client.post("/api/dataprep/preview", json={"dir": str(tmp_path)}).status_code == 400


def test_a_whole_run_through_the_api(client, src, tmp_path):
    out = tmp_path / "out"
    spec = _spec(src, out)
    assert client.post("/api/dataprep/status", json=spec).json()["ready"] is False
    jid = client.post("/api/dataprep/start", json=spec).json()["id"]
    j = _wait(client, jid)
    assert j["status"] == "done" and j["kind"] == "dataprep"
    assert any(x["id"] == jid for x in client.get("/api/dataprep/jobs").json())

    st = client.post("/api/dataprep/status", json=spec).json()
    assert st["ready"] and st["up_to_date"] and st["manifest"]["docs"] == 2 and st["manifest"]["format"] == "text"
    assert any(f["dir"] == str(out) for f in client.get("/api/dataprep/folders", params={"suits": "pretrain"}).json())
    assert not any(f["dir"] == str(out) for f in client.get("/api/dataprep/folders", params={"suits": "dpo"}).json())
    info = client.post("/api/dataprep/inspect", json={"dir": str(out), "suits": "continued"}).json()
    assert info["type"] == "continued" and info["files"] == {"text": ["text/local.jsonl"]}
    assert client.post("/api/dataprep/inspect", json={"dir": str(out), "suits": "qlora"}).status_code == 400
    prev = client.post("/api/dataprep/preview", json={"dir": str(out), "n": 1}).json()
    assert len(prev["text/local.jsonl"]) == 1


def test_open_folder_allows_data_prep_folders_only(client, src, tmp_path, monkeypatch):
    import os
    out = tmp_path / "open-me"
    _wait(client, client.post("/api/dataprep/start", json=_spec(src, out)).json()["id"])
    opened = []
    monkeypatch.setattr(os, "startfile", lambda p: opened.append(p), raising=False)
    assert client.post("/api/open-folder", json={"path": str(out)}).status_code == 200 and opened == [str(out)]
    assert client.post("/api/open-folder", json={"path": str(tmp_path)}).status_code == 400


def test_the_builder_no_longer_prepares_data(client):
    assert client.post("/api/builder/prep", json={}).status_code in (404, 405)
    assert "hf_presets" not in client.get("/api/builder/meta").json()


def test_adapt_start_reaches_the_training(client, tmp_path, monkeypatch):
    """The request validates the data, then starts the job on the server's event loop (not in a thread)."""
    import asyncio

    from flintbox import train
    seen = {}

    def fake_start(cfg):
        asyncio.get_running_loop()  # raises "no running event loop" when called from a worker thread
        seen.update(cfg)
        return type("J", (), {"id": "job-1"})()
    monkeypatch.setattr(train, "start_train", fake_start)
    folder = tmp_path / "chat"
    (folder / "chat").mkdir(parents=True)
    (folder / "chat" / "train.jsonl").write_text('{"messages": [{"role": "user", "content": "Hi?"}, {"role": "assistant", "content": "Hello."}]}\n', encoding="utf-8")
    import json as _j
    from flintbox import dataprep as _d
    (folder / _d.MANIFEST).write_text(_j.dumps({"format": _d.FORMAT, "version": 2, "complete": True, "data_format": "chat",
                                                "suits": _d.SUITS["chat"], "files": {"text": [], "chat": {"train": "chat/train.jsonl", "eval": "chat/eval.jsonl"}}}), encoding="utf-8")
    r = client.post("/api/adapt/start", json={"method": "qlora", "base_model": "x/y", "data_dir": str(folder)})
    assert r.status_code == 200 and r.json() == {"id": "job-1"} and seen["load_in_4bit"] is True and seen["test_prompt"] == "Hi?"
    assert client.post("/api/adapt/start", json={"method": "qlora"}).status_code == 400
