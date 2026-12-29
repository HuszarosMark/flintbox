"""Updating from an earlier release: the data folder that it left behind opens in this version, and nothing of it is lost.

tests/data/homes.json holds the folders of eight releases, one for every form that the databases and settings have had since 0.14:
made by the programs of those releases, with demo content.
"""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
HOMES = json.loads(Path(os.environ.get("FLINTBOX_TEST_HOMES") or ROOT / "tests/data/homes.json").read_text(encoding="utf-8"))

LOOK = r'''
import asyncio, json, sys
from pathlib import Path
from flintbox import auth, config, engine, rag, store, train
from flintbox.server import app
from fastapi.testclient import TestClient
ids, ws = json.loads(sys.argv[1]), Path(sys.argv[2])
out = {}
c = config.load()
p = config.get_provider(c)
out["connection"] = [p["name"], p["api_key"], c["secrets"]["DEMO_TOKEN"], c["active"]["model"], c["mcpServers"]["demo"]["args"], c["mcpServers"]["demo"]["enabled"]]
m = engine.get(ids["eid"])
out["engine"] = [m["name"], m["ctx"], m["key"], config.get_provider(c, engine.provider_id(ids["eid"]))["context_length"]]
config.save(c)
out["training"] = [x["name"] for x in train.my_models()]
web = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())  # what the pages ask for
s = web.get(f"/api/sessions/{ids['sid']}").json()
out["conversation"] = [s["title"], [x["role"] for x in s["messages"]], s["meta"].get("mode"), [x["title"] for x in web.get("/api/sessions").json()]]
out["search"] = [x["session_id"] for x in web.get("/api/search", params={"q": "pumphouse"}).json()] == [ids["sid"]]
store.add_message(ids["sid"], {"role": "user", "content": "one more"}, 2)
out["goes_on"] = store.get_messages(ids["sid"])[-1]["content"]
async def knowledge():
    hits = await rag.search("forty paddles", [ids["cid"]])
    t = rag.start_index(ids["cid"])
    await asyncio.wait({t._task})
    again = await rag.search("forty paddles", [ids["cid"]])
    return [len(hits), "forty paddles" in hits[0]["text"], [d["title"] for d in rag.docs(ids["cid"])], len(again), t.status]
out["knowledge"] = asyncio.run(knowledge())
if sys.argv[3] == "rewind":
    store.rewind(ids["sid"], 1)
    out["rewound"] = (ws / "plan.txt").read_text(encoding="utf-8")
print("RESULT" + json.dumps(out))
'''


def unpack(home: Path, folder: Path, kept: dict):
    def here(x):
        """@P1@ stands for the folder of then, @P2@ for the same one inside JSON."""
        if isinstance(x, str):
            return x.replace("@P1@", str(folder)).replace("@P2@", str(folder).replace("\\", "\\\\"))
        return [here(y) for y in x] if isinstance(x, list) else {k: here(v) for k, v in x.items()} if isinstance(x, dict) else x
    kept = here(kept)
    for name, data in kept["files"].items():
        f = home / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data), encoding="utf-8")
    for name, db in kept["sql"].items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(home / name)
        for sql in db["schema"]:
            c.execute(sql)
        for table, t in db["tables"].items():
            c.execute(f'DELETE FROM "{table}"')
            for row in t["rows"]:
                c.execute(f'INSERT INTO "{table}"({",".join(t["cols"])}) VALUES({",".join("?" * len(row))})',
                          [bytes.fromhex(x["hex"]) if isinstance(x, dict) else x for x in row])
        c.execute(f"PRAGMA user_version={db['version']}")
        c.commit()
        c.close()
    return kept["ids"]


def look(folder: Path, ids: dict, then: str = "") -> dict:
    env = {**os.environ, "FLINTBOX_HOME": str(folder / "home"), "PYTHONIOENCODING": "utf-8", "CUDA_VISIBLE_DEVICES": ""}
    r = subprocess.run([sys.executable, "-c", LOOK, json.dumps(ids), str(folder / "ws"), then], capture_output=True, text=True, encoding="utf-8",
                       env=env, cwd=ROOT, timeout=120)
    assert "RESULT" in r.stdout, r.stderr[-3000:]
    return json.loads(r.stdout.partition("RESULT")[2])


@pytest.mark.skipif(os.name != "nt", reason="the folders are of Windows programs")
@pytest.mark.parametrize("version", HOMES)
def test_everything_of_an_earlier_release_is_still_there(tmp_path, version):
    docs = tmp_path / "ws" / "docs"
    docs.mkdir(parents=True)
    (docs / "mill.txt").write_text("The mill was built in 1872. Its wheel has forty paddles and turns the old stones.\n" * 3, encoding="utf-8")
    (tmp_path / "ws" / "plan.txt").write_text("second\n", encoding="utf-8")
    (tmp_path / "ws" / "demo.gguf").write_bytes(b"GGUF")
    adapter = tmp_path / "home/train/jobs/20260101-000000-abcd/out/adapter"
    adapter.mkdir(parents=True)
    ids = unpack(tmp_path / "home", tmp_path, HOMES[version])
    for then in ("", "rewind"):  # the second start finds what the first one has converted
        got = look(tmp_path, ids, then)
        assert got["connection"] == ["Demo server", "demo-key-1", "demo-key-2", "demo-model", ["x"], False]
        assert got["engine"] == ["Demo model", 8192, "demo-key-3", 8192]
        assert got["training"] == ["Demo training"]
        title, roles, mode, listed = got["conversation"]
        assert (title, roles[:3], mode, listed) == ("Árvíztűrő plan", ["user", "assistant", "tool"], "plan", ["Árvíztűrő plan"])
        assert got["search"] and got["goes_on"] == "one more"
        assert got["knowledge"] == [1, True, ["mill.txt"], 1, "done"]
    assert got["rewound"] == "first\n"
