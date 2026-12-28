"""Settings, organization rules, keys and web access: regressions."""
import json
import pytest
from fastapi.testclient import TestClient
from test_agent_guard import mk, org, permit, read_web  # noqa: E402, F401 - fixtures
from flintbox import auth, config, server  # noqa: E402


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
