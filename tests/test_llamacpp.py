"""Getting the newest llama.cpp: which files suit the computer, the installation, going back, and models too new for it."""
import asyncio
import functools
import hashlib
import http.server
import subprocess
import threading
import time
import zipfile

import httpx
import pytest

from flintbox import engine, hub, llamacpp

TAG = "b20001"


def names(tag=TAG, cudas=("12.4", "13.5")):
    out = [f"llama-{tag}-bin-win-vulkan-x64.zip", f"llama-{tag}-bin-win-cpu-x64.zip"]
    for v in cudas:
        out += [f"llama-{tag}-bin-win-cuda-{v}-x64.zip", f"cudart-llama-bin-win-cuda-{v}-x64.zip"]
    return {n: {"size": 1, "sha256": "0" * 64} for n in out}


@pytest.mark.parametrize("driver, kind, version", [
    ((13, 2), "cuda", "13.5"), ((14, 0), "cuda", "13.5"), ((12, 8), "cuda", "12.4"), ((11, 8), "vulkan", ""), (None, "vulkan", "")])
def test_the_files_that_suit_the_driver(driver, kind, version):
    got, files = llamacpp.choose(TAG, names(), driver)
    assert got == kind and all(version in f for f in files) and len(files) == (2 if kind == "cuda" else 1)


def test_a_cuda_build_without_its_libraries_is_not_offered():
    a = names()
    del a["cudart-llama-bin-win-cuda-13.5-x64.zip"]
    assert "12.4" in llamacpp.choose(TAG, a, (13, 2))[1][0]
    assert llamacpp.choose(TAG, {}, (13, 2)) == ("", [])


def test_the_build_number():
    assert llamacpp.build_of("1.2.0-dev (build 13726, commit 5ddea817b)") == 13726
    assert llamacpp.build_of("1.2.0-dev (build 1, commit 22089e2be)") == 0 == llamacpp.build_of("")  # Ollama's


@pytest.fixture
def place(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "BIN_DIR", tmp_path / "bin")
    monkeypatch.setattr(llamacpp, "_release", {"t": 0.0, "tag": "", "assets": {}})
    monkeypatch.setattr(llamacpp, "driver_cuda", lambda: (13, 2))
    monkeypatch.setattr(engine, "IS_WIN", True)
    return tmp_path


def answer(monkeypatch, releases):
    class Client:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def get(self, url, **kw):
            return httpx.Response(200, json=releases, request=httpx.Request("GET", url))
    monkeypatch.setattr(llamacpp.httpx, "AsyncClient", Client)


def test_the_newest_complete_build_is_found_among_the_releases(run, place, monkeypatch):
    def rel(tag, assets, digest="sha256:" + "a" * 64):
        return {"tag_name": tag, "prerelease": tag[0] == "b", "assets": [{"name": n, "size": 5, "digest": digest} for n in assets]}
    answer(monkeypatch, [rel("v1.2.0", ["source.zip"]), rel("b20003", ["llama-b20003-bin-win-vulkan-x64.zip"]), rel("b20002", names("b20002"), None),
                         rel("b20000", names("b20000")), rel("b20001", names())])
    got = run(llamacpp.newest())
    assert got["tag"] == TAG and len(got["assets"]) == 6  # not the one still being uploaded, not the one without checksums


class Site:
    """GitHub's downloads: two archives, one of them with a path that tries to leave its folder."""

    def __init__(self, folder):
        self.assets = {}
        files = {f"llama-{TAG}-bin-win-cuda-13.5-x64.zip": {"llama-server.exe": b"new", "llama-server": b"new", "../../escaped.txt": b"x"},
                 "cudart-llama-bin-win-cuda-13.5-x64.zip": {"cublas64_13.dll": b"lib" * 999}}
        for n, content in files.items():
            with zipfile.ZipFile(folder / n, "w") as z:
                for k, v in content.items():
                    z.writestr(k, v)
            b = (folder / n).read_bytes()
            self.assets[n] = {"size": len(b), "sha256": hashlib.sha256(b).hexdigest()}
        self.seen = seen = []

        class H(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                seen.append(dict(self.headers))
                self.path = "/" + self.path.rsplit("/", 1)[1]
                super().do_GET()
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=str(folder)))
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}/"


@pytest.fixture
def site(place, monkeypatch):
    (place / "www").mkdir()
    s = Site(place / "www")
    monkeypatch.setattr(llamacpp, "FILES", s.url)
    monkeypatch.setattr(llamacpp, "_release", {"t": time.time(), "tag": TAG, "assets": s.assets})
    monkeypatch.setattr(engine, "_devices", lambda server, env: ["CUDA0: card"])
    monkeypatch.setattr(engine, "find", lambda force=False: {"version": "x (build 13435)", "source": "bundled", "devices": ["Vulkan0: card"]})
    monkeypatch.setattr(hub, "_headers", lambda: {"Authorization": "Bearer hf_secret"})
    yield s
    s.http.shutdown()
    s.http.server_close()


def install(run):
    async def go():
        t = llamacpp.start_install()
        with pytest.raises(ValueError, match="already"):
            llamacpp.start_install()
        await t._task
        return t
    return run(go())


def old_version(place, name):
    d = place / "bin" / name
    d.mkdir(parents=True)
    (d / f"llama-server{engine.EXE}").write_bytes(b"old")
    return d


def test_the_installation(run, place, site):
    for n in ("b19000-vulkan", "b19500-cuda", "b19900-cuda"):
        old_version(place, n)
    i = run(llamacpp.info())
    assert i["update"] and i["faster"] and i["newest"] == TAG and i["kind"] == "cuda"
    t = install(run)
    assert (t.status, t.error) == ("done", "")
    assert [d.name for d in llamacpp.installed()] == [f"{TAG}-cuda", "b19900-cuda"]  # the one before stays, older ones go
    assert engine._candidate_dirs()[0] == (place / "bin" / f"{TAG}-cuda", "Flintbox download")
    assert (place / "bin" / f"{TAG}-cuda" / "cublas64_13.dll").exists() and not list(place.rglob("../escaped.txt"))
    assert (place / "bin" / f"{TAG}-cuda" / "escaped.txt").exists()  # only its name counts
    assert not (place / "bin" / "download").exists()
    assert site.seen and not any("authorization" in map(str.lower, h) for h in site.seen)  # the Hugging Face token stays here
    llamacpp.go_back()
    assert [d.name for d in llamacpp.installed()] == ["b19900-cuda"]


def test_a_damaged_download_changes_nothing(run, place, site):
    old_version(place, "b19900-cuda")
    site.assets["cudart-llama-bin-win-cuda-13.5-x64.zip"]["sha256"] = "0" * 64
    t = install(run)
    assert t.status == "failed" and "damaged" in t.error
    assert [d.name for d in llamacpp.installed()] == ["b19900-cuda"]


def test_a_version_that_does_not_see_the_card_is_not_used(run, place, site, monkeypatch):
    monkeypatch.setattr(engine, "_devices", lambda server, env: [])
    t = install(run)
    assert t.status == "failed" and "does not see the graphics card" in t.error and llamacpp.installed() == []


def test_a_version_in_use_is_kept_whole(place, monkeypatch):
    d = old_version(place, "b19900-cuda")

    def locked(self, target):
        raise PermissionError("in use")
    monkeypatch.setattr(type(d), "rename", locked)
    with pytest.raises(ValueError, match="in use"):
        llamacpp.go_back()
    assert (d / f"llama-server{engine.EXE}").exists()


@pytest.mark.parametrize("line, known", [
    ("llama_model_load: error loading model: unknown model architecture: 'glimmer2'", "glimmer2"),
    ("error loading model vocabulary: unknown pre-tokenizer type: 'laguna'", "laguna"), ("something else broke", "")])
def test_a_model_too_new_for_llama_cpp_says_what_to_do(run, tmp_path, monkeypatch, line, known):
    monkeypatch.setattr(engine, "LOGS", tmp_path)
    monkeypatch.setattr(engine, "find", lambda force=False: {"version": "1.0 (build 13435)", "source": "Ollama"})
    (tmp_path / "engine-m1.log").write_text("\n$ llama-server\nunknown model architecture: 'before'\n\n$ llama-server\n" + line + "\n")
    p = subprocess.Popen(["cmd", "/c", "exit 1"] if engine.EXE else ["false"])
    p.wait()
    with pytest.raises(RuntimeError) as e:
        run(engine._wait_up({"id": "m1", "port": 1}, p, 5, None))
    text = str(e.value)
    assert ("Get the newest one in Settings" in text and known in text and "Ollama" in text) if known else "exited" in text
    assert "before" not in text or not known


def test_the_page_can_ask_and_the_policy_decides(place, monkeypatch):
    from fastapi.testclient import TestClient

    from flintbox import auth, policy
    from flintbox.server import app

    async def info():
        return {"supported": True, "update": True}
    monkeypatch.setattr(llamacpp, "info", info)
    c = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())
    assert c.get("/api/engine/llama").json()["update"]
    monkeypatch.setattr(policy, "hub_allowed", lambda: False)
    assert not c.get("/api/engine/llama").json()["update"] and c.post("/api/engine/llama").status_code == 403
    assert c.delete("/api/engine/llama").status_code == 400


def test_a_planner_that_fails_leaves_a_trace(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "LOGS", tmp_path)
    bad = tmp_path / "bad.gguf"
    bad.write_bytes(b"not a model")
    assert engine.make_plan({"id": "m2", "gguf": str(bad)}) is None
    assert "no memory plan" in (tmp_path / "engine-m2.log").read_text()


def test_asyncio_is_not_blocked_while_nothing_answers(run, place, monkeypatch):
    class Client:
        def __init__(self, **kw):
            raise httpx.ConnectError("offline")
    monkeypatch.setattr(llamacpp.httpx, "AsyncClient", Client)
    monkeypatch.setattr(engine, "find", lambda force=False: {})
    i = run(asyncio.wait_for(llamacpp.info(), 10))
    assert i["newest"] == "" and not i["update"]
