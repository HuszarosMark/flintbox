"""PolyStrata: which models it recommends, its installation, and its models as engine models. No network, no GPU: a small
stand-in plays PolyStrata's setup and server."""
from __future__ import annotations

import asyncio
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import httpx
import pytest

from flintbox import config, engine, llm, polystrata, tasks
from flintbox.polystrata_catalog import COMMIT, MODELS, TAG

SETUP = r'''
import json, os, sys, time
from pathlib import Path
SIZE = {"about": "x", "download_gb": 12.6, "arena_gb": 10.8, "vram_beside_gb": 4.2}
FAM = {"title": "Qwen3.6-35B-A3B", "by": "Qwen", "engine": "poly", "windows": True, "vision": True, "hf": "https://huggingface.co/a/b/resolve/1/",
       "tag": "qwen36-", "models": {"UD-Q2_K_XL": SIZE, "UD-Q3_K_M": SIZE, "UD-Q4_K_M": SIZE}}
FAMILIES = {"qwen36": FAM, "brandnew": {**FAM, "title": "Brand New 40B", "tag": "bn-", "models": {"Q4": SIZE}}}
QWEN4_FAMILIES = {}
family_models = lambda f: FAMILIES[f]["models"]
poly_beside_gb = lambda d: d["vram_beside_gb"]
a = sys.argv
arg = lambda n, d="": a[a.index(n) + 1] if n in a else d
ev = lambda name, **k: print(json.dumps({"schema_version": 1, "event": name, **k}), flush=True)
root = Path(__file__).parent
def main():
    (root / "called.json").write_text(json.dumps({"argv": a[1:], "settings": os.environ["STRATA_SETTINGS_FILE"]}))
    ev("step", n=1, title="checking your PC")
    print("human text", file=sys.stderr)
    if arg("--model") == "UD-Q4_K_M":
        ev("error", message="not enough free disk space", hint="use a bigger drive", exit_code=1); ev("done", exit_code=1, run_config=None); sys.exit(1)
    if arg("--model") == "UD-Q3_K_M":
        ev("progress", label="model", done_bytes=5, total_bytes=100); time.sleep(60)
    folder = Path(arg("--data-dir")) / "models" / "qwen36-UD-Q2_K_XL"
    folder.mkdir(parents=True, exist_ok=True)
    gguf = folder / "m.gguf"; gguf.write_bytes(b"GGUF" * 100)
    if arg("--custom-gguf"):
        gguf = Path(arg("--custom-gguf"))
        gguf = next(gguf.glob("*-00001-of-*.gguf")) if gguf.is_dir() else gguf
    ev("progress", label="m.gguf", done_bytes=400, total_bytes=400)
    c = root / ("strata-qwen36-mine.json" if arg("--custom-gguf") else "strata-qwen36-ud-q2_k_xl.json")
    c.write_text(json.dumps({"exe": "strata-poly.exe", "args": ["--model", str(gguf), "--max-context", arg("--context"), "--kv", "fp16"],
                             "display_name": "Qwen3.6-35B-A3B UD-Q2_K_XL", "port": int(arg("--port")), "api_key": "secret-of-the-file"}))
    ev("done", exit_code=0, run_config=str(c))
if __name__ == "__main__":
    main()
'''
SERVER = r'''
import json, os, subprocess, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
a = sys.argv
cfg = json.loads(Path(a[a.index("--config") + 1]).read_text())
if cfg.get("log"):  # like 0.2.20-poly.16: too little reserve, and the engine caps itself
    r = int((cfg["args"] + ["--vram-reserve-mib", "1024"])[(cfg["args"] + ["--vram-reserve-mib"]).index("--vram-reserve-mib") + 1])
    open(cfg["log"], "a").write("WDDM VRAM cliff at 3710 MiB\n" if r < 1700 else "loaded\n")
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
class H(BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def do_GET(self):
        ok = self.path == "/health" or self.headers.get("Authorization") == "Bearer " + os.environ["STRATA_API_KEY"]
        body = {"/health": {"status": "ok", "service": "strata", "loaded": True, "args": cfg["args"], "child": child.pid},
                "/slots": [{"id": 0, "is_processing": False}]}[self.path] if ok else {}
        self.send_response(200 if ok else 401); self.end_headers(); self.wfile.write(json.dumps(body).encode())
    def do_POST(self):  # a chat; with "room" set, a reserve above it leaves too little VRAM for the conversation
        self.rfile.read(int(self.headers["Content-Length"]))
        args = cfg["args"] + ["--vram-reserve-mib", "1024"]
        full = int(args[args.index("--vram-reserve-mib") + 1]) > cfg.get("room", 9999)
        says = lambda t: {"choices": [{"delta": {"content": t}}]}
        out = [says(cfg["first"])] if cfg.get("first") else []
        out.append({"error": {"type": "server_error", "message": "not enough VRAM to grow the attention cache to 12288 rows"}} if full else says("hello"))
        self.send_response(200); self.end_headers()
        for x in out: self.wfile.write(("data: " + json.dumps(x) + "\n\n").encode())
HTTPServer((a[a.index("--host") + 1], int(a[a.index("--port") + 1])), H).serve_forever()
'''
PC = {"gpu": {"name": "NVIDIA GeForce RTX 3060 Laptop GPU", "vram_gb": 6.0}, "ram_gb": 63.7, "ram_mts": 3200, "problem": ""}


def source_zip(extra: dict | None = None, compress=zipfile.ZIP_DEFLATED) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", compress) as z:
        for name, text in {"terminal/setup.py": SETUP, "terminal/serve/server.py": SERVER, **(extra or {})}.items():
            z.writestr(f"PolyStrata-abc/{name}", text)
    return b.getvalue()


@pytest.fixture
def poly(monkeypatch, tmp_path):
    """A clean computer: no PolyStrata, its source served from memory, this Python as its environment."""
    before = copy.deepcopy(config.load())
    data = source_zip()
    served = {"data": data, "requests": 0, "tag": TAG, "commit": COMMIT, "online": True}

    def handler(req):
        if req.url.host == "api.github.com":
            if not served["online"]:
                raise httpx.ConnectError("offline")
            return httpx.Response(200, json={"tag_name": served["tag"]}) if req.url.path.endswith("/releases/latest") \
                else httpx.Response(200, text=served["commit"])
        if req.url.host == "huggingface.co":  # further sizes are nice to have: everything works without them
            raise httpx.ConnectError("offline")
        served["requests"] += 1
        assert str(req.url) == polystrata.SOURCE + served["commit"]
        return httpx.Response(200, content=served["data"])

    real, real_run = httpx.AsyncClient, polystrata._run

    async def run(t, cmd, cwd, env, on_line=None):
        if "venv" in cmd:
            (cwd / ".venv").mkdir()
            return 0, ""
        return await real_run(t, cmd, cwd, env, on_line)

    monkeypatch.setattr(polystrata.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
                        if kw.get("follow_redirects") else real(**kw))
    monkeypatch.setattr(polystrata, "CONTENT", polystrata.content_hash(zipfile.ZipFile(io.BytesIO(data))))
    monkeypatch.setattr(polystrata, "_run", run)
    monkeypatch.setattr(polystrata, "_install_lock", None)
    monkeypatch.setattr(polystrata, "_release", {"t": 0.0, "tag": TAG, "commit": COMMIT})
    monkeypatch.setattr(polystrata, "python_of", lambda term: Path(sys.executable))
    monkeypatch.setattr(polystrata, "machine", lambda: PC)
    monkeypatch.setattr(polystrata.shutil, "which", lambda n: n)
    monkeypatch.setattr(engine.memplan, "gpus", lambda age=0: [])
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "appdata"))
    engine._locks.clear()
    config.save({**config.load(), "polystrata": {"home": str(tmp_path / "ps")}})
    yield served
    engine.shutdown()
    config.save(before)


NEWER = {"tag": "v0.2.21-poly.1", "commit": "a" * 40}


def install(family="qwen36", model="UD-Q2_K_XL", **kw):
    async def go():
        t = polystrata.start_install(family, model, **kw)
        await asyncio.wait({t._task})
        return t
    return asyncio.run(go())


# ------------------------------------------------------------------ recommendations
def test_the_catalog_is_complete():
    for key, fam in MODELS.items():
        assert fam["title"] and fam["tag"] and fam["url"].startswith("https://huggingface.co/"), key
        assert fam["like"] or any(s["speed"][0] for s in fam["sizes"].values()), key
        for name, s in fam["sizes"].items():
            assert s["arena_gb"] <= s["download_gb"] and 0 < s["beside_gb"] < 10, (key, name)


def test_the_measured_computer_gets_the_measured_speed():
    for key, fam in MODELS.items():
        for name, s in fam["sizes"].items():
            e = polystrata.estimate(key, name, 8.0, 32, 256)
            if s["speed"][0] and e["fit"] == "mix":
                assert abs(e["tps"] - s["speed"][0]) <= 1, (key, name, e)
            if s["speed"][1]:
                assert polystrata.estimate(key, name, 96.0, 128, 1792)["tps"] == pytest.approx(s["speed"][1], abs=1)


def test_more_memory_is_never_slower():
    for key, fam in MODELS.items():
        for name in fam["sizes"]:
            tps = [polystrata.estimate(key, name, v, 64, 400)["tps"] for v in (4, 6, 8, 12, 16, 24, 48)]
            assert tps == sorted(tps), (key, name, tps)
            slow, fast = (polystrata.estimate(key, name, 8, 64, 256, mts=m)["tps"] for m in (3200, 6400))
            assert slow <= fast


def test_best_is_the_strongest_model_that_writes_comfortably_fast():
    first = polystrata.recommend(PC)[0]
    assert (first["family"], first["sizes"][0]["model"]) == ("qwen4", "UD-Q3_K_XL")
    assert 50 <= first["sizes"][0]["tps"] <= 65  # measured on exactly this computer: 58 (33 to 78)
    big = polystrata.recommend({"gpu": {"name": "NVIDIA GeForce RTX 5090", "vram_gb": 32}, "ram_gb": 128, "problem": ""})[0]
    assert big["family"] == "qwen4" and big["sizes"][0]["model"] == "UD-Q8_K_XL"  # room for the most exact size


def test_what_runs_well_comes_first_and_the_rest_stays_selectable():
    cat = polystrata.recommend(PC)
    assert len(cat) == len(MODELS) and sum(len(f["sizes"]) for f in cat) == sum(len(f["sizes"]) for f in MODELS.values())
    good = [f["sizes"][0] for f in cat if f["sizes"][0]["fit"] in ("gpu", "mix")]
    assert good == [f["sizes"][0] for f in cat][:len(good)] and len(good) >= 5
    for f in cat:  # after the suggested size the others, the fastest first
        rest = [s["tps"] for s in f["sizes"][1:] if s["fit"] in ("gpu", "mix")]
        assert rest == sorted(rest, reverse=True)
    assert cat[-1]["sizes"][0]["fit"] == "vram"  # a 122B model on 6 GB: listed, last
    assert all(s["fit"] != "gpu" for f in cat for s in f["sizes"])


def test_little_ram_and_long_contexts_are_taken_into_account():
    assert polystrata.estimate("kolibri", "Q4_K_M", 8, 32)["fit"] == "disk"
    assert polystrata.estimate("qwen36", "UD-Q2_K_XL", 24, 64)["fit"] == "gpu"
    short, long = (polystrata.estimate("qwen36", "UD-Q2_K_XL", 12, 64, ctx=c)["tps"] for c in (32768, 131072))
    assert long < short


def test_card_names():
    assert polystrata.bandwidth("NVIDIA GeForce RTX 3060 Laptop GPU") == 336
    assert polystrata.bandwidth("NVIDIA GeForce RTX 4070 Ti SUPER") == 672
    assert polystrata.bandwidth("Something new") == 400


@pytest.mark.parametrize("q, words", [(["571.10", "8.6"], "driver 580"), (["596.36", "6.1"], "RTX 20 series"), (["596.36", "8.6"], "")])
def test_computers_that_cannot_run_it_are_told_why(monkeypatch, q, words):
    monkeypatch.setattr(polystrata.memplan, "gpus", lambda age=0: [{"name": "Card", "total_mib": 8192}])
    monkeypatch.setattr(polystrata, "_query", lambda f: q)
    monkeypatch.setattr(polystrata, "_avx2", lambda: True)
    monkeypatch.setattr(polystrata, "ram_mts", lambda: 0)
    p = polystrata.machine()["problem"]
    assert words in p and bool(p) == bool(words)
    monkeypatch.setattr(polystrata.memplan, "gpus", lambda age=0: [])
    assert "NVIDIA" in polystrata.machine()["problem"]
    with pytest.raises(ValueError, match="NVIDIA"):
        polystrata.check_install({})


# ------------------------------------------------------------------ installing
def test_one_click_installs_polystrata_and_the_model(poly, tmp_path):
    t = install()
    assert t.status == "done", t.error
    term = polystrata.program() / "terminal"
    called = json.loads((term / "called.json").read_text())
    for want in ("--yes", "--no-start", "--output jsonl", "--family qwen36", "--model UD-Q2_K_XL", "--vision no"):
        assert want in " ".join(called["argv"])
    assert called["settings"] == str(tmp_path / "ps" / "settings.json")  # not the user's own PolyStrata settings
    prov = next(p for p in config.load()["providers"] if p["id"] == t.result["provider"])
    assert prov["name"] == "PolyStrata · Qwen3.6-35B-A3B UD-Q2_K_XL" and prov["context_length"] == 32768
    assert polystrata.ready() == {"qwen36/UD-Q2_K_XL": str(term / "strata-qwen36-ud-q2_k_xl.json")}
    again = install()  # the program is there: not fetched again, the same model entry
    assert again.result["engine"] == t.result["engine"] and poly["requests"] == 1


def test_only_the_program(poly):
    t = install("", "")
    assert t.status == "done" and polystrata.installed() and not polystrata.ready()


def test_a_changed_source_is_refused(poly):
    poly["data"] = source_zip({"terminal/extra.py": "print('not the checked version')"})
    t = install()
    assert t.status == "failed" and "not the version" in t.error
    assert not polystrata.installed() and not (polystrata.program() / "terminal").exists()


def test_the_content_hash_ignores_how_the_zip_was_packed():
    a, b = (polystrata.content_hash(zipfile.ZipFile(io.BytesIO(source_zip(compress=c))))
            for c in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
    assert a == b


def test_setup_cannot_install_system_software(poly, monkeypatch, tmp_path):
    """Seen for real: a release without a ready-made engine made setup install the CUDA Toolkit with winget."""
    name = "winget.exe" if os.name == "nt" else "winget"
    (tmp_path / "apps").mkdir()
    (tmp_path / "apps" / name).write_text("")
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path / "apps"), os.environ["PATH"]]))
    monkeypatch.setenv("CUDA_PATH_V13_0", "x")
    env = polystrata.without_system_installers(polystrata.environment())
    assert str(tmp_path / "apps") not in env["PATH"] and env["PATH"] and "CUDA_PATH_V13_0" not in env
    poly["data"] = source_zip({"terminal/setup.py": SETUP.replace("not enough free disk space", "winget is not available")})
    monkeypatch.setattr(polystrata, "CONTENT", polystrata.content_hash(zipfile.ZipFile(io.BytesIO(poly["data"]))))
    t = install(model="UD-Q4_K_M")
    assert t.status == "failed" and "no ready-made engine" in t.error


def test_setup_errors_reach_the_user(poly):
    t = install(model="UD-Q4_K_M")
    assert t.status == "failed" and t.error == "not enough free disk space – use a bigger drive"


def test_cancelling_ends_setup(poly):
    async def go():
        t = polystrata.start_install("qwen36", "UD-Q3_K_M")
        for _ in range(200):
            await asyncio.sleep(0.05)
            if t.total == 100:
                break
        assert (t.done, t.detail) == (5, "model")
        assert polystrata.start_install("qwen36", "UD-Q3_K_M") is t  # a second click joins
        tasks.stop(t.id)
        await asyncio.wait({t._task}, timeout=15)
        return t
    assert asyncio.run(go()).status == "stopped"


@pytest.mark.parametrize("body", [{"family": "nope", "model": "x"}, {"family": "qwen36", "model": "--help"}, {"ctx": 5}])
def test_requests_are_checked(poly, body):
    with pytest.raises(ValueError):
        polystrata.check_install(body)


def test_the_folder_is_the_users_choice(poly, tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="full path"):
        polystrata.start_install(where="relative/folder")
    if os.name == "nt":
        with pytest.raises(ValueError, match="shorter path"):
            polystrata.start_install(where="C:\\" + "long" * 30)
    monkeypatch.setattr(polystrata, "IS_WIN", False)  # pytest's own folder can be long
    t = install("", "", where=str(tmp_path / "elsewhere"))
    assert t.status == "done" and polystrata.home() == tmp_path / "elsewhere" and polystrata.installed()


def test_always_the_newest_release(poly, run):
    poly.update(NEWER, data=source_zip({"new.txt": "x"}))
    t = install("", "")
    assert t.status == "done", t.error
    assert polystrata.version() == "0.2.21-poly.1" and polystrata.installed()
    cat = {f["family"]: f for f in polystrata.recommend(PC)}  # its own list: a model Flintbox has never heard of
    assert set(cat) == {"qwen36", "brandnew"} and cat["brandnew"]["sizes"][0]["tps"] > 0
    assert cat["qwen36"]["sizes"][0]["tps"] > 60  # known speeds are still used


def test_an_update_keeps_the_models_and_removes_the_old_version(poly, run):
    t = install()
    old, eid = polystrata.program(), t.result["engine"]
    engine.upsert({"id": eid, "ctx": 8192, "extra": "--kv q8_0"})
    poly.update(NEWER, data=source_zip({"new.txt": "x"}))
    polystrata._release["t"] = 0
    assert run(polystrata.info())["update"]
    t = install("", "")
    assert t.status == "done", t.error
    m = engine.get(eid)
    assert polystrata.version() == "0.2.21-poly.1" and not old.exists()
    assert Path(m["strata"]).parent == polystrata.program() / "terminal" and Path(m["gguf"]).exists()
    assert (m["ctx"], m["extra"]) == (8192, "--kv q8_0") and not run(polystrata.info())["update"]


def test_a_failed_update_leaves_the_old_version_working(poly):
    eid = install().result["engine"]
    old = polystrata.program()
    poly.update(NEWER, data=source_zip({"terminal/setup.py": "raise SystemExit(3)"}))
    polystrata._release["t"] = 0
    assert install("", "").status == "failed"
    assert Path(engine.get(eid)["strata"]).exists() and old.exists()


@pytest.mark.parametrize("bad", [{"online": False}, {"tag": "../../evil"}, {"tag": "v0.1.0"}, {"commit": "main"}])
def test_no_usable_answer_about_releases_keeps_the_known_one(poly, run, bad):
    poly.update(bad)
    assert run(polystrata.newest())["commit"] == COMMIT


# ------------------------------------------------------------------ running
def test_flags_replace_the_ones_setup_wrote():
    a = ["--model", "m", "--kv", "fp16", "--no-draft"]
    polystrata._merge(a, "--kv q8_0 --tail-skip 4 --no-draft --vram-pool".split())
    assert a == ["--model", "m", "--kv", "q8_0", "--no-draft", "--tail-skip", "4", "--vram-pool"]


def alive(pid: int) -> bool:
    if os.name == "nt":
        return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    try:  # a killed child of a killed parent can stay as a zombie for a moment
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def test_it_starts_answers_and_stops_with_everything_it_started(poly):
    eid = install().result["engine"]

    async def go():
        r = await engine.ensure(eid)
        assert r["started"] and not (await engine.ensure(eid))["started"]
        m = engine.get(eid)
        async with httpx.AsyncClient() as c:
            h = (await c.get(f"http://127.0.0.1:{m['port']}/health")).json()
            assert (await c.get(f"http://127.0.0.1:{m['port']}/slots")).status_code == 401  # it takes Flintbox's key
        assert not await engine._busy(eid)
        assert alive(h["child"])
        engine.stop(eid)
        await asyncio.sleep(0.5)
        assert not alive(h["child"])
        # another context: setup's own file stays as it is
        before = Path(m["strata"]).read_text()
        engine.upsert({"id": eid, "ctx": 8192, "extra": "--kv q8_0"})
        await engine.ensure(eid)
        async with httpx.AsyncClient() as c:
            args = (await c.get(f"http://127.0.0.1:{m['port']}/health")).json()["args"]
        assert args[args.index("--max-context") + 1] == "8192" and args[args.index("--kv") + 1] == "q8_0" and args.count("--kv") == 1
        assert Path(m["strata"]).read_text() == before and json.loads(before).get("max_context") != 8192
        log = (engine.LOGS / f"engine-{eid}.log").read_text("utf-8", "replace")
        assert m["key"] not in log and "secret-of-the-file" not in log
        engine.stop(eid)
    asyncio.run(go())


def test_an_engine_that_capped_itself_is_started_with_more_reserve(poly, tmp_path):
    eid = install().result["engine"]
    conf = Path(engine.get(eid)["strata"])
    c = json.loads(conf.read_text())
    log = tmp_path / "engine.log"
    log.write_text("WDDM VRAM cliff at 1 MiB (from an earlier start)\n")
    conf.write_text(json.dumps({**c, "log": str(log)}))

    async def go():
        assert (await engine.ensure(eid))["started"]
        assert engine.get(eid)["extra"] == "--vram-reserve-mib 1724"
        engine.stop(eid)
        await engine.ensure(eid)  # remembered: the next start is right at once
        engine.stop(eid)
    asyncio.run(go())
    assert log.read_text().split("\n")[1:-1] == ["WDDM VRAM cliff at 3710 MiB", "loaded", "loaded"]


def chat(eid: str, **conf):
    """One message to a fake engine set up with `conf`: (answer or error text, text shown, reserve it runs with now)."""
    path = Path(engine.get(eid)["strata"])
    path.write_text(json.dumps({**json.loads(path.read_text()), **conf}))
    m, shown = engine.get(eid), []

    async def go():
        async def on_delta(kind, s):
            shown.append(s)
        client = llm.LLM({"base_url": f"http://127.0.0.1:{m['port']}/v1", "api_key": m["key"], "engine": eid}, "m")
        try:
            said = (await client.complete([{"role": "user", "content": "hi"}], on_delta=on_delta))["content"]
        except llm.LLMError as e:
            said = str(e)
        async with httpx.AsyncClient() as c:
            args = (await c.get(f"http://127.0.0.1:{m['port']}/health")).json()["args"]
        return said, "".join(shown), polystrata._arg(args, "--vram-reserve-mib")
    return asyncio.run(go())


@pytest.fixture
def full_card(monkeypatch):
    monkeypatch.setattr(engine.memplan, "gpus", lambda age=0: [{"total_mib": 6144, "free_mib": 638}])
    monkeypatch.setattr(engine.memplan, "holders", lambda total, n=3: ["Fusion360", "chrome"])


def test_a_full_card_restarts_the_model_with_less_reserve_and_repeats_the_message(poly, full_card):
    eid = install().result["engine"]
    engine.upsert({"id": eid, "extra": "--vram-reserve-mib 1724"})
    assert chat(eid, room=600) == ("hello", "hello", "512")
    assert engine.get(eid)["extra"] == "--vram-reserve-mib 1724"  # the setting stays, and the next start is a normal one
    engine.stop(eid)
    engine._locks.clear()
    assert chat(eid, room=9999) == ("hello", "hello", "1724")


def test_a_card_that_is_still_too_full_says_what_uses_it(poly, full_card):
    eid = install().result["engine"]
    said, shown, reserve = chat(eid, room=100)
    assert "638 MiB of 6144 MiB free" in said and "Fusion360, chrome" in said and not shown and reserve == "512"
    first = engine.PROCS[eid]
    engine._locks.clear()
    assert "Fusion360" in chat(eid)[0] and engine.PROCS[eid] is first  # one restart, not one per message


def test_an_answer_already_begun_is_not_written_twice(poly, full_card):
    eid = install().result["engine"]
    said, shown, reserve = chat(eid, room=600, first="Once ")
    assert "continue" in said and shown == "Once " and reserve == "512"


def test_a_model_that_answers_someone_else_is_not_restarted(poly, full_card, monkeypatch):
    eid = install().result["engine"]

    async def busy(_):
        return True
    monkeypatch.setattr(engine, "_busy", busy)
    said, _, reserve = chat(eid, room=600)
    assert "Not enough graphics memory" in said and reserve != "512"


def test_two_copies_of_one_model_do_not_share_the_card(poly, monkeypatch):
    eid = install().result["engine"]

    async def there():
        return 8080, "qwen4"
    monkeypatch.setattr(polystrata, "running_elsewhere", there)
    with pytest.raises(RuntimeError, match="port 8080"):
        asyncio.run(engine.ensure(eid))


def test_deleting_removes_the_files_and_the_entry(poly):
    t = install()
    conf = polystrata.ready()["qwen36/UD-Q2_K_XL"]
    gguf = Path(engine.get(t.result["engine"])["gguf"])
    polystrata.delete_model(conf)
    assert not gguf.parent.exists() and not Path(conf).exists() and not engine.get(t.result["engine"])
    assert polystrata.installed()


# ------------------------------------------------------------------ the user's own installation
@pytest.fixture
def own(poly, tmp_path):
    term = tmp_path / "PolyStrata-0.2.20-poly.12" / "terminal"
    (term / "serve").mkdir(parents=True)
    (term / "serve" / "server.py").write_text(SERVER)
    c = term / "strata-mine.json"
    c.write_text(json.dumps({"exe": "x", "args": ["--model", str(tmp_path / "m.gguf"), "--max-context", "32768"],
                             "display_name": "Mine", "port": 8080, "api_key": "secret-of-the-file"}))
    name = "PolyStrata" if os.name == "nt" else "polystrata"
    s = tmp_path / "appdata" / name / "settings.json"
    s.parent.mkdir(parents=True)
    s.write_text(json.dumps({"installs": [str(term), str(tmp_path / "gone")]}))
    return c


def test_an_installation_of_the_user_is_found_and_left_alone(own, run):
    before = own.read_text()
    x, = polystrata.external()
    assert x["version"] == "0.2.20-poly.12" and [m["name"] for m in x["models"]] == ["Mine"]
    m = polystrata.add(str(own))
    assert m["strata"] == str(own) and polystrata.add(str(own))["id"] == m["id"]
    with pytest.raises(ValueError, match="did not install"):
        polystrata.delete_model(str(own))
    info = run(polystrata.info())
    assert "secret-of-the-file" not in json.dumps(info) and info["external"][0]["models"][0]["engine"] == m["id"]
    assert own.read_text() == before


def test_the_users_model_files_with_the_newest_engine(own, tmp_path, run):
    c = json.loads(own.read_text())
    c["args"] += ["--tail-skip", "6", "--defer-rank", "4"]
    own.write_text(json.dumps(c))
    before = own.read_text()
    assert not run(polystrata.info())["external"][0]["models"][0]["adopted"]
    body = polystrata.check_install({"adopt": str(own)})
    t = install("", "", adopt=body["args"]["adopt"])
    assert t.status == "done", t.error
    m = engine.get(t.result["engine"])
    assert m["gguf"] == str(tmp_path / "m.gguf") and m["extra"] == "--tail-skip 6 --defer-rank 4"  # their settings too
    assert Path(m["strata"]).parent == polystrata.program() / "terminal" and own.read_text() == before
    assert run(polystrata.info())["external"][0]["models"][0]["adopted"]  # the panel does not offer it again
    with pytest.raises(ValueError):
        polystrata.check_install({"adopt": str(tmp_path / "strata-other.json")})


def test_a_polystrata_started_by_the_user_is_noticed(own, monkeypatch, run):
    real, answer = httpx.AsyncClient, {"service": "strata", "loaded": True, "model": "qwen4"}
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json=answer))
    monkeypatch.setattr(polystrata.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw))
    assert run(polystrata.running_elsewhere()) == (8080, "qwen4")
    answer["loaded"] = False  # it runs, but gave the memory back
    assert run(polystrata.running_elsewhere()) is None


def test_only_configs_of_an_installation_can_be_run(own, tmp_path):
    evil = tmp_path / "strata-evil.json"
    evil.write_text(own.read_text())
    with pytest.raises(ValueError):
        polystrata.add(str(evil))


@pytest.mark.skipif(os.name != "nt", reason="Windows")
@pytest.mark.parametrize("place", ["data drive", "own profile"])
def test_other_accounts_cannot_change_the_programs(tmp_path, monkeypatch, place):
    """The suggested place is a data drive, where every account may change every file. Flintbox starts these programs with the user's rights."""
    home = tmp_path / "D" / "PolyStrata"
    home.mkdir(parents=True)
    subprocess.run(["icacls", str(tmp_path / "D"), "/grant", "*S-1-5-11:(OI)(CI)(M)"], capture_output=True, check=True)  # as on a data drive
    monkeypatch.setattr(polystrata.Path, "home", lambda: tmp_path if place == "own profile" else tmp_path / "me")
    with zipfile.ZipFile(home / "source.zip", "w") as f:
        f.writestr("PolyStrata-abc/terminal/setup.py", "print('hello')")
    dest = home / "PolyStrata-9.9.9"
    polystrata._unpack(home / "source.zip", dest, "v9.9.9")
    new = dest / "terminal" / "made-later.exe"  # the Python environment and the engine come afterwards
    new.write_text("x", encoding="utf-8")
    rights = lambda p: subprocess.run(["icacls", str(p)], capture_output=True, text=True, errors="replace").stdout  # noqa: E731
    find = "[System.Security.Principal.SecurityIdentifier]::new('{}').Translate([System.Security.Principal.NTAccount]).Value".format
    name = lambda sid: subprocess.run(["powershell.exe", "-NoProfile", "-Command", find(sid)], capture_output=True, text=True, errors="replace").stdout.strip()  # noqa: E731
    everybody, users = name("S-1-5-11"), name("S-1-5-32-545")
    for f in (dest / "terminal" / "setup.py", new):
        out = rights(f)
        assert everybody not in out and (f"{users}:(I)(RX)" in out) is (place == "data drive"), out  # there they can still use it
        f.write_text("changed by the user", encoding="utf-8")
    assert everybody in rights(home / "source.zip")  # the folder the user chose keeps its rights
    shutil.rmtree(dest)
