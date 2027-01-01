"""A downloaded model that should see pictures: the mmproj file comes along and the engine starts with it."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_quick_download import DATA, REPO, download, hf  # noqa: F401

from flintbox import auth, engine, hub, llm, memplan
from flintbox.server import app


def quants(*paths):
    files = [{"path": p, "size": 700_000_000 if "mmproj" in p else 3_000_000_000} for p in paths]
    return {f: q.get("eyes", {}).get("path") for q in hub._with_eyes(hub.gguf_quants(files), files) for f in q["files"]}


def test_f16_is_taken_and_a_text_model_has_none():
    assert quants("M-Q4_K_M.gguf", "mmproj-BF16.gguf", "mmproj-F16.gguf", "mmproj-F32.gguf") == {"M-Q4_K_M.gguf": "mmproj-F16.gguf"}
    assert quants("M-Q4_K_M.gguf", "mmproj-model-f16.gguf") == {"M-Q4_K_M.gguf": "mmproj-model-f16.gguf"}
    assert quants("M-Q4_K_M.gguf", "mmproj-M-Q8_0.gguf", "M-mmproj-bf16.gguf")["M-Q4_K_M.gguf"] == "M-mmproj-bf16.gguf"
    assert quants("M-Q4_K_M.gguf", "mmproj.md") == {"M-Q4_K_M.gguf": None}


def test_each_size_in_a_repository_gets_its_own():
    got = quants("X-4B-Q4_K_M.gguf", "X-12B-Q8_0.gguf", "mmproj-X-4B-F16.gguf", "mmproj-X-12B-F16.gguf")
    assert got == {"X-4B-Q4_K_M.gguf": "mmproj-X-4B-F16.gguf", "X-12B-Q8_0.gguf": "mmproj-X-12B-F16.gguf"}
    assert quants("a/X-Q4_K_M.gguf", "b/X-Q8_0.gguf", "a/mmproj-F16.gguf", "b/mmproj-F16.gguf") == {
        "a/X-Q4_K_M.gguf": "a/mmproj-F16.gguf", "b/X-Q8_0.gguf": "b/mmproj-F16.gguf"}
    assert quants("Y-Q4_K_M.gguf", "mmproj-X-4B-F16.gguf", "mmproj-X-12B-F16.gguf") == {"Y-Q4_K_M.gguf": None}  # better none than a wrong one


def test_the_download_brings_the_file_and_sets_it_up(hf):  # noqa: F811
    t = download(["Tiny-1B-Q4_K_M.gguf"], to_engine=True, eyes="mmproj-F16.gguf")
    assert t.status == "done", t.error
    m = engine.get(t.result["engine"])
    assert m["gguf"].endswith("Tiny-1B-Q4_K_M.gguf") and m["mmproj"].endswith("mmproj-F16.gguf")
    assert engine.eyes(m) == len(DATA)
    assert t.again == {"repo": REPO, "files": ["Tiny-1B-Q4_K_M.gguf"], "engine": True, "eyes": "mmproj-F16.gguf"}
    assert len(hub.local_models()) == 1
    download(["Tiny-1B-Q4_K_M.gguf"], to_engine=True)  # once more without: what is set stays
    assert engine.get(m["id"])["mmproj"] == m["mmproj"]


def test_a_model_that_is_there_gets_it_later(hf, monkeypatch):  # noqa: F811
    first = download(["Tiny-1B-Q4_K_M.gguf"], to_engine=True).result["engine"]
    stopped = []
    monkeypatch.setattr(engine, "stop", stopped.append)
    monkeypatch.setitem(engine.PROCS, first, object())

    async def busy(eid):
        return False
    monkeypatch.setattr(engine, "_busy", busy)
    monkeypatch.setitem(llm._VISION, ("http://x/v1", "tiny", first), (0.0, False))
    again = download(["Tiny-1B-Q4_K_M.gguf"], to_engine=True, eyes="mmproj-F16.gguf")
    assert again.result["engine"] == first and engine.get(first)["mmproj"] and stopped == [first]
    assert not [k for k in llm._VISION if k[2] == first]  # it said it cannot see: asked again


def test_a_path_out_of_the_folder_is_refused():
    with pytest.raises(ValueError, match="Unsafe"):
        hub.start_file_download(REPO, ["a.gguf"], eyes="../../mmproj.gguf")
    with pytest.raises(ValueError, match="mmproj"):
        hub.start_file_download(REPO, ["a.gguf"], eyes="run.exe")


def test_the_engine_starts_with_it(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "find", lambda: {"server": "llama-server", "flags": ["--no-mmproj-offload"]})
    f = tmp_path / "mm proj.gguf"
    m = {"id": "x", "gguf": "m.gguf", "alias": "m", "port": 1, "mmproj": str(f)}
    assert "--mmproj" not in engine._args(m)  # the file is gone: the model still starts, for text
    f.write_bytes(b"x")
    a = engine._args(m)
    assert a[a.index("--mmproj") + 1] == str(f) and "--no-mmproj-offload" not in a
    monkeypatch.setattr(memplan, "args", lambda p, flags: [])
    assert "--no-mmproj-offload" in engine._args(m, {"mode": "cpu"}) and "--no-mmproj-offload" not in engine._args(m, {"mode": "gpu"})
    assert engine._args({**m, "extra": "--mmproj other.gguf"}).count("--mmproj") == 1  # set by hand in an older version


def test_the_memory_plan_leaves_room_for_it(monkeypatch, tmp_path):
    seen = []
    prof = {k: 0 for k in ("arch", "n_layer", "moe", "n_experts", "ctx_train", "file_bytes")}
    monkeypatch.setattr(engine, "find", lambda: {"server": "llama-server", "devices": ["CUDA0"], "flags": ["draft-mtp"]})
    monkeypatch.setattr(memplan, "profile", lambda p: prof)
    monkeypatch.setattr(memplan, "gpus", lambda age=0: [{"index": 0, "name": "x", "total_mib": 6000, "free_mib": 5000, "used_mib": 0}])
    monkeypatch.setattr(memplan, "plan", lambda *a, **kw: seen.append((kw["reserve_mib"], kw["mtp"])) or {"mode": "gpu", "gpu": {"total_mib": 1}})
    f = tmp_path / "mmproj.gguf"
    f.write_bytes(b"x" * (3 << 20))
    m = {"id": "x", "gguf": "m.gguf"}
    engine.make_plan(m)
    engine.make_plan({**m, "mmproj": str(f)})
    assert seen[1][0] - seen[0][0] == 3 + engine.EYES_WORK_MIB
    assert seen[0][1] and not seen[1][1]  # no drafting beside pictures


def folder(tmp_path, *names):
    for n in names:
        with open(tmp_path / n, "wb") as f:
            f.truncate(900_000_000 if "mmproj" in n else 2_000)
    return lambda n: (hub.eyes_beside(str(tmp_path / n)) or {}).get("path", "").rpartition("\\" if "\\" in str(tmp_path) else "/")[2]


def test_the_file_beside_a_model_is_found(tmp_path):
    shards = [f"Qwen4-35B-A3B-UD-Q3_K_XL-0000{i}-of-00002.gguf" for i in (1, 2)]
    of = folder(tmp_path, *shards, "Qwen4-35B-A3B-Q4_K_M.gguf", "mmproj-BF16.gguf", "mmproj-F32.gguf", "mtp-Qwen4-35B-Q8_0.gguf")
    assert of(shards[0]) == of("Qwen4-35B-A3B-Q4_K_M.gguf") == "mmproj-BF16.gguf"  # two sizes of one model share it


def test_among_several_models_only_its_own_file_counts(tmp_path):
    of = folder(tmp_path, "See-4B-Q4_K_M.gguf", "Text-8B-Q4_K_M.gguf", "mmproj-F16.gguf", "See-4B-mmproj-F16.gguf")
    assert of("See-4B-Q4_K_M.gguf") == "See-4B-mmproj-F16.gguf"
    assert of("Text-8B-Q4_K_M.gguf") == ""


def test_no_file_and_no_folder(tmp_path):
    assert folder(tmp_path, "M-Q4_K_M.gguf")("M-Q4_K_M.gguf") == ""
    assert hub.eyes_beside(str(tmp_path / "gone" / "M.gguf")) is None


def test_the_file_is_offered_not_taken(tmp_path):
    client = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())
    folder(tmp_path, "Own-4B-Q4_K_M.gguf", "mmproj-F16.gguf")
    m = client.post("/api/engine/models", json={"gguf": str(tmp_path / "Own-4B-Q4_K_M.gguf")}).json()
    try:
        assert not m.get("mmproj") and m["eyes_beside"] == {"path": str(tmp_path / "mmproj-F16.gguf"), "size_gb": 0.9, "needs_gb": 1.2}
        assert "key" not in m
        listed = lambda: next(x for x in client.get("/api/engine").json()["models"] if x["id"] == m["id"])
        assert listed()["eyes_beside"] == m["eyes_beside"]
        client.patch(f"/api/engine/models/{m['id']}", json={"mmproj": m["eyes_beside"]["path"]})
        assert listed()["mmproj"] == m["eyes_beside"]["path"] and listed()["eyes_beside"] is None
        again = client.post("/api/engine/models", json={"gguf": str(tmp_path / "Own-4B-Q4_K_M.gguf")}).json()
        assert again["id"] == m["id"] and again["mmproj"] and again["eyes_beside"] is None  # nothing is asked twice
    finally:
        client.delete(f"/api/engine/models/{m['id']}")


def test_polystrata_and_a_file_in_the_flags_are_left_alone(tmp_path):
    folder(tmp_path, "M-Q4_K_M.gguf", "mmproj-F16.gguf")
    m = {"gguf": str(tmp_path / "M-Q4_K_M.gguf")}
    assert engine.eyes_beside(m)
    assert engine.eyes_beside({**m, "kind": "polystrata"}) is None
    assert engine.eyes_beside({**m, "extra": "--mmproj other.gguf"}) is None
