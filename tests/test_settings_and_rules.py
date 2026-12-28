"""Settings, organization rules, keys and web access: regressions."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from test_agent_guard import mk, org, permit, read_web  # noqa: E402, F401 - fixtures
from flintbox import auth, config, server, store  # noqa: E402
from flintbox.agent import Agent  # noqa: E402
from flintbox.cmdcheck import check  # noqa: E402


@pytest.fixture
def client():
    return TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers())


@pytest.fixture
def keep_config():
    raw = json.dumps(config.load())
    yield
    config._config = None
    config.save(json.loads(raw))


def test_saving_an_older_page_copy_keeps_settings_changed_meanwhile(client, keep_config):
    page = client.get("/api/config").json()
    client.put("/api/data", json={"daily": False})
    page["active"] = {"provider": "local", "model": "m"}
    r = client.put("/api/config", json=page)
    assert r.status_code == 409 or config.load()["backups"]["daily"] is False


def test_two_programs_saving_settings_lose_nothing(tmp_path):
    code = ("import sys,time\nfrom flintbox import config\nwho=sys.argv[1]\nconfig.load()\n"
            "while time.time()<float(sys.argv[2]): time.sleep(0.001)\n"
            "for i in range(40):\n c=config.load(); c['secrets'][f'{who}_{i}']='x'; config.save(c)\n")
    env = {**os.environ, "FLINTBOX_HOME": str(tmp_path / "home"), "PYTHONPATH": os.getcwd()}
    env.pop("FLINTBOX_API_TOKEN", None)
    subprocess.run([sys.executable, "-c", "from flintbox import config; c=config.load(); c['security']['protect_secrets']=False; config.save(c)"], env=env, check=True, timeout=40)
    at = str(time.time() + 3)
    ps = [subprocess.Popen([sys.executable, "-c", code, w, at], env=env) for w in ("A", "B")]
    assert [p.wait(50) for p in ps] == [0, 0]
    have = json.loads((tmp_path / "home" / "config.json").read_text(encoding="utf-8"))["secrets"]
    missing = [f"{w}_{i}" for w in "AB" for i in range(40) if f"{w}_{i}" not in have]
    assert not missing, f"{len(missing)} of 80 saved settings are gone"


def test_settings_saved_by_an_editor_with_a_byte_order_mark_are_kept(keep_config):
    cfg = json.loads(json.dumps(config.load()))
    cfg["max_iterations"] = 77
    config.CONFIG_PATH.write_text(json.dumps(config.protect(cfg)), encoding="utf-8-sig")
    config._config = None
    assert config.load()["max_iterations"] == 77


@pytest.mark.parametrize("make", [
    lambda ws: f'Set-Content "{ws} archive\\notes.txt" hello',
    lambda ws: "Set-Content \\Users\\Public\\notes.txt hello"])
@pytest.mark.skipif(os.name != "nt", reason="Windows paths")
def test_a_command_that_writes_outside_the_folder_asks(workspace, make):
    assert check(make(workspace), workspace)[0] is False


def test_a_second_attachment_with_the_same_name_keeps_the_first(client, workspace):
    sid = store.create_session(str(workspace), "t")["id"]
    import base64
    paths = [client.post(f"/api/upload/{sid}", json={"name": "report.txt", "data": base64.b64encode(t).decode()}).json()["path"]
             for t in (b"first", b"second")]
    assert Path(paths[0]).read_bytes() == b"first"


def test_a_conversation_whose_model_connection_is_gone_does_not_use_another_one(run, workspace, keep_config):
    cfg = json.loads(json.dumps(config.load()))
    cfg["providers"] = [{"id": "cloud", "name": "Cloud", "base_url": "https://cloud.example/v1", "models": ["big"]}]
    cfg["active"] = {"provider": "cloud", "model": "big"}
    cfg["subagent"] = {"provider": "my-local", "model": "small"}
    config.save(cfg)
    sid = store.create_session(str(workspace), "t")["id"]
    store.update_session(sid, meta={"model": {"provider": "my-local", "model": "small"}})
    try:
        prov, model = Agent(sid, None, workspace=str(workspace))._model()
    except Exception:  # noqa: BLE001 - a clear error is right
        return
    assert (prov["id"], model) != ("cloud", "small"), "the local model's conversation goes to the cloud connection"
