"""Quick download: a model from Hugging Face becomes a Flintbox engine model, ready in the model picker."""
from __future__ import annotations

import asyncio
import copy
from collections import namedtuple

import httpx
import pytest

from flintbox import config, engine, hub, tasks

DATA = b"GGUF" + b"x" * 5000
REPO = "someone/Tiny-1B-GGUF"
_REAL = httpx.AsyncClient


@pytest.fixture
def hf(monkeypatch, tmp_path):
    """Hugging Face without the network: every file is DATA; the API answers come from `api`."""
    api: dict[str, object] = {}

    def handler(req: httpx.Request):
        if "/resolve/" in req.url.path:
            return httpx.Response(200, content=b"" if req.method == "HEAD" else DATA, headers={"x-linked-size": str(len(DATA))})
        key = req.url.path + "".join(f"|{v}" for k, v in req.url.params.multi_items() if k == "filter")
        return httpx.Response(200, json=api.get(key, []))

    real = httpx.AsyncClient
    monkeypatch.setattr(hub.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(hub, "MODELS_DIR", tmp_path / "models")
    before = copy.deepcopy(config.load())
    hub._tree_cache.clear()
    yield api
    config.save(before)


def download(files, **kw):
    async def go():
        t = hub.start_file_download(REPO, files, **kw)
        await asyncio.wait({t._task})
        return t
    return asyncio.run(go())


def test_the_model_is_in_the_picker_when_the_download_ends(hf):
    t = download(["Tiny-1B-Q4_K_M.gguf"], to_engine=True)
    assert t.status == "done", t.error
    cfg = config.load()
    prov = next(p for p in cfg["providers"] if p["id"] == t.result["provider"])
    assert prov["engine"] == t.result["engine"] and prov["name"] == "llama.cpp · Tiny-1B-Q4_K_M"
    assert prov["models"] == [t.result["alias"]] and prov["context_length"] == 16384
    assert cfg["active"].get("provider") != prov["id"]  # the user chooses it, the download does not switch models
    # once more: the same model, not a second entry
    again = download(["Tiny-1B-Q4_K_M.gguf"], to_engine=True)
    assert again.result["engine"] == t.result["engine"]


def test_a_plain_download_only_saves_the_file(hf):
    n = len(engine.models())
    t = download(["Tiny-1B-Q8_0.gguf"])
    assert t.status == "done" and "engine" not in t.result and len(engine.models()) == n


def test_a_model_in_parts_gets_a_clean_name(hf):
    t = download([f"Big-Q4_K_M-0000{i}-of-00002.gguf" for i in (1, 2)], to_engine=True)
    assert t.result["name"] == "Big-Q4_K_M" and engine.get(t.result["engine"])["gguf"].endswith("00001-of-00002.gguf")
    local = hub.local_models()
    assert len(local) == 1 and local[0]["path"].endswith("00001-of-00002.gguf")


def test_a_second_click_joins_the_running_download(hf):
    async def go():
        a = hub.start_file_download(REPO, ["a-Q4_0.gguf"])
        b = hub.start_file_download(REPO, ["a-Q4_0.gguf"], to_engine=True)
        assert a is b
        await asyncio.wait({a._task})
        return a
    assert asyncio.run(go()).result["engine"]


def test_a_full_disk_is_reported_before_the_download(hf, monkeypatch):
    monkeypatch.setattr(hub.shutil, "disk_usage", lambda p: namedtuple("U", "total used free")(1, 1, 1000))
    t = download(["Tiny-1B-Q6_K.gguf"], to_engine=True)
    assert t.status == "failed" and "Not enough disk space" in t.error


def test_no_files_is_an_error():
    with pytest.raises(ValueError, match="No files"):
        hub.start_file_download(REPO, [])


def test_gguf_versions_of_an_original_model(hf):
    big = {"type": "file", "path": "M-Q4_K_M.gguf", "size": 3_000_000_000}
    hf["/api/models|base_model:quantized:org/M|gguf"] = [{"id": "empty/M-GGUF"}, {"id": "good/M-GGUF"}]
    hf["/api/models/good/M-GGUF/tree/main"] = [big]
    assert [v["id"] for v in asyncio.run(hub.gguf_versions("org/M"))] == ["good/M-GGUF"]


def test_gguf_versions_of_an_adapter_and_of_another_format(hf):
    big = {"type": "file", "path": "M-Q4_K_M.gguf", "size": 3_000_000_000}
    hf["/api/models/me/M-LoRA"] = {"tags": ["lora", "base_model:adapter:org/M"]}
    hf["/api/models|base_model:adapter:me/M-LoRA|gguf"] = [{"id": "me/another-lora"}, {"id": "good/M-LoRA-GGUF"}]
    hf["/api/models/good/M-LoRA-GGUF/tree/main"] = [big]
    assert [v["id"] for v in asyncio.run(hub.gguf_versions("me/M-LoRA"))] == ["good/M-LoRA-GGUF"]
    hf["/api/models/me/M-AWQ"] = {"tags": ["awq", "base_model:org/M", "base_model:quantized:org/M"]}
    hf["/api/models|base_model:quantized:org/M|gguf"] = [{"id": "good/M-LoRA-GGUF"}]
    assert len(asyncio.run(hub.gguf_versions("me/M-AWQ"))) == 1


def test_an_adapter_is_not_shown_as_a_gguf_model():
    tags = ["gguf", "lora", "base_model:adapter:org/M-35B"]
    assert hub._fmt("me/M-35B-LoRA", tags) == "adapter" and hub.est_size_gb(35, "adapter") is None
    assert hub._fmt("me/M-35B-merged-GGUF", tags) == "gguf"  # a complete, merged model


def test_an_older_page_cannot_remove_a_new_engine_model(hf):
    page = config.masked(config.load())  # a page opened before the download
    t = download(["Tiny-1B-Q5_K_M.gguf"], to_engine=True)
    page["temperature"] = 0.3
    saved = config.unmask(page, config.load())
    assert saved["temperature"] == 0.3
    assert any(e["id"] == t.result["engine"] and e["key"] != config.MASK for e in saved["engines"])
    assert any(p["id"] == t.result["provider"] for p in saved["providers"])
    # and it does not bring a deleted one back
    page = config.masked(config.load())
    page["active"] = {"provider": t.result["provider"], "model": "x"}
    engine.remove(t.result["engine"])
    saved = config.unmask(page, config.load())
    assert not any(e["id"] == t.result["engine"] for e in saved["engines"])
    assert not any(p["id"] == t.result["provider"] for p in saved["providers"])


def test_a_connection_deleted_in_settings_stays_deleted(hf):
    t = download(["Tiny-1B-Q3_K_M.gguf"], to_engine=True)
    page = config.masked(config.load())
    page["providers"] = [p for p in page["providers"] if p["id"] != t.result["provider"]]
    assert not any(p["id"] == t.result["provider"] for p in config.unmask(page, config.load())["providers"])


def test_the_download_task_registry_is_clean():
    assert not [t for t in tasks.TASKS.values() if t.kind == "download" and t.status == "running"]


class Broken(httpx.AsyncByteStream):
    """Sends some of the file, then the connection breaks."""
    def __init__(self, data):
        self.data = data

    async def __aiter__(self):
        yield self.data
        raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")


@pytest.fixture
def shaky(hf, monkeypatch):
    """A server whose first answers break off. `plan`: how many bytes each answer brings (None: all of the rest)."""
    plan, asked = [], []

    def handler(req):
        if req.method == "HEAD":
            return httpx.Response(200, headers={"x-linked-size": str(len(DATA))})
        if "/api/" in req.url.path:  # the list with the checksums
            return httpx.Response(200, json=[])
        start = int((req.headers.get("range") or "bytes=0-")[6:-1])
        asked.append(start)
        n = plan.pop(0) if plan else None
        rest = DATA[start:]
        if isinstance(n, type):
            raise n("no connection")
        return httpx.Response(206 if start else 200, **({"content": rest} if n is None else {"stream": Broken(rest[:n])}))

    monkeypatch.setattr(hub.httpx, "AsyncClient", lambda **kw: _REAL(transport=httpx.MockTransport(handler), **kw))
    waits, sleep = [], asyncio.sleep

    async def nap(s):
        waits.append(s)
        await sleep(0)
    monkeypatch.setattr(hub.asyncio, "sleep", nap)
    return plan, asked, waits


def test_a_broken_connection_is_continued_where_it_ended(shaky, tmp_path):
    plan, asked, waits = shaky
    plan += [1000, httpx.ConnectError, httpx.ReadTimeout, 2000]
    t = download(["Tiny-1B-Q4_K_M.gguf"])
    assert t.status == "done", t.error
    assert asked == [0, 1000, 1000, 1000, 3000] and waits == [2, 4, 8, 16]
    assert (tmp_path / "models" / "someone__Tiny-1B-GGUF" / "Tiny-1B-Q4_K_M.gguf").read_bytes() == DATA
    assert t.done == t.total == len(DATA) and t.note == ""


def test_it_gives_up_when_nothing_arrives_and_can_be_continued(shaky, tmp_path):
    plan, asked, _ = shaky
    plan += [1000] + [httpx.ConnectError] * hub.RETRIES
    t = download(["Tiny-1B-Q4_K_M.gguf"], to_engine=True)
    assert t.status == "failed" and "What has arrived is kept" in t.error
    assert t.info()["again"] == {"repo": REPO, "files": ["Tiny-1B-Q4_K_M.gguf"], "engine": True}
    asked.clear()
    t2 = download(["Tiny-1B-Q4_K_M.gguf"], to_engine=True)
    assert t2.status == "done" and asked == [1000]
    assert t.id not in tasks.TASKS  # the failed one is not listed next to it


def test_a_checked_download_continues_too(shaky, tmp_path):
    import hashlib
    plan, asked, _ = shaky
    plan += [1500]
    f = {"path": "m.gguf", "lfs": {"size": len(DATA), "oid": hashlib.sha256(DATA).hexdigest()}}

    async def go():
        t = tasks.start("test", "x", lambda t: hub.fetch(t, [(REPO, f, tmp_path / "m.gguf")]))
        await asyncio.wait({t._task})
        return t
    t = asyncio.run(go())
    assert t.status == "done", t.error
    assert asked == [0, 1500] and (tmp_path / "m.gguf").read_bytes() == DATA and t.done == len(DATA)
