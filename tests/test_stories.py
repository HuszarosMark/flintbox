"""What the releases corrected one by one, used together, as it happens to a user in a day.

The tests of single corrections are in test_*_fixes.py. Here one story goes through many of them in a row: a correction that
undoes another one shows only in this way.
"""
# ruff: noqa: F811
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
from live import Program, ScriptedModel, asked, order
from test_connector_fixes import REMOTE, quiet, restore, setup  # noqa: F401
from test_knowledge_fixes import _client, _text
from test_knowledge_integrity import _html, _index, _names, site, web  # noqa: F401
from test_modelbuilder_fixes import ENDPOINT, ITEMS, a_build, clean, llm, until  # noqa: F401

from flintbox import audit, builder, config, evals, policy, rag, train

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------ a day with the agent
def test_a_conversation_with_plans_searches_changes_and_a_crash(tmp_path):
    """Plan first, then change, take back, go on after a crash: the user's own work is never lost and nothing happens unasked."""
    ws = tmp_path / "ws"
    ws.mkdir()
    note = ws / "note.txt"
    note.write_text("mine 1\n", encoding="utf-8")
    (ws / "a.log").write_text("ERROR pump\n" * 400, encoding="utf-8")
    (ws / "z.py").write_text("ERROR last file\n", encoding="utf-8")
    model = ScriptedModel()
    try:
        with Program(tmp_path / "home", model=model) as p:
            write = lambda text: order("write_file", path="note.txt", content=text)  # noqa: E731
            sid = p.session(ws, "plan")
            assert not asked(p.say(sid, write("planned\n"), approve=True)) and note.read_text("utf-8") == "mine 1\n"
            p.say(sid, order("grep", pattern="ERROR"))
            found = [m["content"] for m in p.messages(sid) if m["role"] == "tool"][-1]
            assert "z.py" in found and "more matches" in found  # the file behind the long log
            p.call("PATCH", f"/api/sessions/{sid}", {"meta": {"permission_mode": "ask"}})
            assert asked(p.say(sid, write("agent 1\n"), approve=True)) == ["write_file"] and note.read_text("utf-8") == "agent 1\n"
            before = p.messages(sid)
            p.kill()
            note.write_text("mine 2\n", encoding="utf-8")  # while Flintbox does not run
            p.start()
            assert [m["role"] for m in p.messages(sid)].count("user") == 3
            p.say(sid, write("agent 2\n"), approve=True)
            assert note.read_text("utf-8") == "agent 2\n"
            p.post(f"/api/sessions/{sid}/rewind", {"turn": 4, "conversation": True})
            assert note.read_text("utf-8") == "mine 2\n"  # what the user wrote, not what the agent had before
            assert p.messages(sid) == before
            other = p.session(ws, "ask")
            assert p.messages(other) == [] and len(p.get("/api/sessions")) == 2
            p.call("DELETE", f"/api/sessions/{sid}")
            assert [s["id"] for s in p.get("/api/sessions")] == [other]
            assert "Traceback" not in p.output()
    finally:
        model.close()


# ------------------------------------------------------------------ a website over some weeks
def test_a_shop_in_a_knowledge_base_through_good_and_bad_days(web, run, monkeypatch):
    """Variants once, tables whole; a day when the shop is down or refuses changes nothing; what it deletes goes, the rest stays."""
    monkeypatch.setattr(rag, "WEB_PAUSE", .01)
    cid, _ = web
    products, day, asked_for = set(range(30)), {"is": "open"}, []

    def answer(req):
        asked_for.append(str(req.url))
        page = lambda text: httpx.Response(200, headers={"content-type": "text/html"}, text=text)  # noqa: E731
        path, q = req.url.path, req.url.params
        if day["is"] == "down":
            raise httpx.ConnectTimeout("timed out", request=req)
        if day["is"] == "refuses" and path != "/":
            return httpx.Response(429)
        if path == "/":
            return page(_html("start", "/prices", *(f"/product?id={i}" for i in sorted(products)))[2])
        if path == "/prices":
            return page("<title>Prices</title><p>" + _text("the price list") + "</p><table><tr><th>Part</th><th>Price</th></tr>"
                        + "".join(f"<tr><td>Valve {i}</td><td>{i * 7} euros</td></tr>" for i in range(60)) + "</table>")
        if path == "/product" and int(q["id"]) in products:
            i = q["id"]
            return page(f'<link rel="canonical" href="http://site.test/product?id={i}"><title>Product {i}</title><p>{_text("grinder " + i)}</p>'
                        f'<p>Colour {q.get("color", "all")}</p>' + "".join(f'<a href="/product?id={i}&color={c}">{c}</a>' for c in ("red", "blue")))
        return httpx.Response(404)
    _client(monkeypatch, answer)
    everything = sorted(["start", "Prices", *(f"Product {i}" for i in range(30))])
    run(_index(cid))
    assert _names(cid) == everything
    hits = run(rag.search("Valve 41", [cid], k=5))
    assert any("Valve 41" in h["text"] and "287 euros" in h["text"] for h in hits)
    for bad in ("down", "refuses"):
        day["is"], asked_for[:] = bad, []
        run(_index(cid))
        assert _names(cid) == everything and len(asked_for) < 80, (bad, len(asked_for))
    day["is"] = "open"
    products -= {3, 4}
    run(_index(cid))
    assert _names(cid) == [n for n in everything if n not in ("Product 3", "Product 4")]
    rag.set_sources(cid, remove=["http://site.test/"])
    run(_index(cid))
    assert _names(cid) == []


# ------------------------------------------------------------------ an afternoon in Model Builder
def test_a_build_and_its_test_with_every_kind_of_interruption(run, llm, monkeypatch, tmp_path):
    """Build, stop the export, export again; test it, stop, judge, close the program, judge again: every result is right at the end."""
    design = a_build(monkeypatch, tmp_path, (
        "import json,sys;from pathlib import Path\n"
        "c=json.load(open(sys.argv[1],encoding='utf-8'));m=Path(c['model_dir']);m.mkdir();(m/'config.json').write_text('{}')\n"
        "open(c['metrics_path'],'a').write(json.dumps({'event':'phase','phase':'trained'})+'\\n')\n"))
    monkeypatch.setattr(builder, "gpu_users", lambda: [])
    conv, slow = tmp_path / "conv", tmp_path / "slow"
    conv.mkdir()
    slow.touch()
    (conv / "convert_hf_to_gguf.py").write_text(
        f"import sys,time,os\nif os.path.exists({str(slow)!r}): time.sleep(30)\n"
        "open(sys.argv[sys.argv.index('--outfile')+1],'wb').write(b'GGUF')\n", encoding="utf-8")
    monkeypatch.setattr(train, "converter_dir", lambda: conv)

    async def build():
        job = await builder.start_build(design)
        assert await until(lambda: job.log.exists() and "convert_hf_to_gguf" in job.log.read_text("utf-8", "replace"))
        job.stop()
        await job.task
        slow.unlink()
        for _ in range(2):  # exporting twice changes nothing more
            train.JOBS_LIVE.clear()  # Flintbox was closed
            await builder.start_export(job.id).task
        return job.id
    jid = run(build())
    m = next(x for x in train.my_models() if x["id"] == jid)
    assert m["status"] == "done" and not m["error"] and not m["export_error"] and "gguf" in [f["kind"] for f in m["files"]]

    evals.save_set("s", ITEMS)

    async def test():
        r = evals.start_run("s", ENDPOINT, use_judge=True)
        llm.hook = lambda: evals.stop_run(r["id"])
        await train.JOBS_LIVE[r["id"]].task
        llm.hook = None
        await evals.judge(r["id"])
        return r["id"]
    rid = run(test())
    judged = lambda: [o.get("scores", {}).get("judge") for x in evals.live_partial(rid)["results"] for o in x["outputs"].values()]  # noqa: E731
    assert judged() == [.8] * len(ITEMS)
    train.JOBS_LIVE.clear()
    assert judged() == [.8] * len(ITEMS) and evals.list_runs()[0]["status"] == "stopped"
    run(evals.judge(rid))
    assert judged() == [.8] * len(ITEMS)
    train.JOBS_LIVE.clear()
    assert jid in [j["id"] for j in train.list_jobs("build")] and train.list_jobs("train,install") == []


# ------------------------------------------------------------------ connectors of several makers
def test_connectors_with_the_same_short_name_keep_their_own_settings(quiet, restore):
    """By hand, from two makers, with keys and JSON settings: each keeps its own, through a page that saves, adding again and removing."""
    mine = {"type": "stdio", "command": "uvx", "args": ["mcp-server-fetch", "--mine"], "enabled": True}
    setup(mcpServers={"fetch": mine}, secrets={"OTHER": "KEY-OF-ANOTHER"}, plugins={})
    one = {"name": "io.github.one/fetch", "packages": [{"registryType": "pypi", "identifier": "fetch", "environmentVariables": [
        {"name": "FETCH_OPTIONS", "isRequired": True, "default": '{"mode": "ro"}'}]}]}
    two = {"name": "com.two/fetch", "remotes": [{**REMOTE, "url": "https://two.example/mcp", "headers": [
        {"name": "Authorization", "value": "Bearer {key}", "isRequired": True}]}]}
    three = {"name": "com.three/3d", "remotes": [{**REMOTE, "url": "https://{tenant}.example/${OTHER}", "variables": {"tenant": {"isRequired": True}}}]}
    for entry in (one, two, three, two, one):  # the last two for the second time
        assert quiet.post("/api/registry/add", json=entry).status_code == 200
    now = config.load()["mcpServers"]
    assert len(now) == 4 and now["fetch"]["args"] == mine["args"], list(now)
    of = lambda entry: next(k for k, s in now.items() if s.get("registry") == entry["name"])  # noqa: E731
    page = quiet.get("/api/config").json()  # a page that saves the settings it has loaded
    assert quiet.put("/api/config", json=page).status_code == 200
    c = config.load()
    c["secrets"] |= {n: f"GIVEN-{n}" for k in (two, three) for n in config.missing_vars(c["mcpServers"][of(k)])}
    config.save(c)
    full = {k: json.dumps(config.expand(s)) for k, s in config.load()["mcpServers"].items()}
    assert json.loads(full[of(one)])["env"]["FETCH_OPTIONS"] == '{"mode": "ro"}'
    assert "Bearer GIVEN-" in full[of(two)] and "GIVEN-" in full[of(three)]
    assert not any("KEY-OF-ANOTHER" in x or "${" in x for x in full.values()), full
    c = config.load()
    del c["mcpServers"][of(one)]
    config.save(c)
    assert quiet.post("/api/registry/add", json=two).status_code == 200
    assert sorted(config.load()["mcpServers"]) == sorted({"fetch", of(two), of(three)})


# ------------------------------------------------------------------ the audit log of a company
def test_the_audit_log_of_several_programs_survives_a_bad_disk(tmp_path, monkeypatch):
    """Three programs write at the same time, one of them on a disk that is full now and then: every entry is there once, the chain holds."""
    log, rules = tmp_path / "log", tmp_path / "policy.json"
    rules.write_text(json.dumps({"audit": {"enabled": True, "dir": str(log)}}), encoding="utf-8")
    code = ("import sys\nfrom pathlib import Path\nfrom flintbox import audit, policy\n"
            "policy._PATHS = [Path(sys.argv[1])]\npolicy._by_admin = lambda p: True\nfor i in range(40): audit.log('other', n=f'{sys.argv[2]}-{i}')\n")
    others = [subprocess.Popen([sys.executable, "-c", code, str(rules), str(k)], cwd=ROOT) for k in (1, 2)]
    monkeypatch.setattr(policy, "_PATHS", [rules])
    monkeypatch.setattr(policy, "_by_admin", lambda p: True)
    monkeypatch.setattr(audit, "STATE", {"folder": "", "again": 0.0, "error": ""})
    policy._cache.update(key=None, v={})
    real, bad = open, threading.Event()

    class Disk:
        def __init__(self, fh):
            self.fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.fh.close()

        def __getattr__(self, name):
            return getattr(self.fh, name)

        def write(self, data):
            if bad.is_set():
                self.fh.write(bytes(data[:25]))
                raise OSError(28, "No space left on device")
            return self.fh.write(data)
    monkeypatch.setattr(audit, "open", lambda p, *a, **k: Disk(real(p, *a, **k)) if "waiting" not in str(p) else real(p, *a, **k), raising=False)
    try:
        for i in range(30):
            bad.set() if i % 10 in (3, 4) else bad.clear()
            audit.STATE["again"] = 0.0
            audit.log("own", n=f"0-{i}")
            time.sleep(.01)
        assert all(p.wait(60) == 0 for p in others)
    finally:
        policy._cache.update(key=None, v={})
    monkeypatch.setattr(audit, "open", real)
    files = list(log.glob("*.jsonl"))
    got = [json.loads(x)["n"] for f in files for x in f.read_text("utf-8").splitlines()]
    assert sorted(got) == sorted([f"0-{i}" for i in range(30)] + [f"{k}-{i}" for k in (1, 2) for i in range(40)])
    assert all(audit.verify(f)["ok"] for f in files)
    assert [n for n in got if n.startswith("0-")] == [f"0-{i}" for i in range(30)]


def test_two_pages_ask_for_their_jobs_while_many_others_run():
    """The list of each page holds its own kinds, whatever else has run since."""
    for i in range(130):
        kind = ("train", "dataprep", "build")[0 if i < 3 else 1 if i % 2 else 2]
        d = train.JOBS / f"{kind}-{i:03}"
        d.mkdir(parents=True)
        (d / "job.json").write_text(json.dumps({"id": d.name, "kind": kind, "status": "stopped", "started": float(i), "ended": float(i),
                                                "cfg": {"name": d.name}}), encoding="utf-8")
    assert [j["id"] for j in train.list_jobs("train,install")] == ["train-002", "train-001", "train-000"]
    assert {j["kind"] for j in train.list_jobs("dataprep")} == {"dataprep"} and len(train.list_jobs()) == 50
