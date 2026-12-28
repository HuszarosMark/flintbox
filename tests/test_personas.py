"""Personas: saved, renamed and deleted under the ID that is shown."""
import pytest
from fastapi.testclient import TestClient

from flintbox import auth, server


@pytest.fixture
def c(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "PERSONAS_DIR", tmp_path)
    return TestClient(server.app, base_url="http://127.0.0.1", headers=auth.headers())


def test_a_persona_can_be_deleted_under_the_id_that_was_typed(c):
    assert c.put("/api/personas/Jogi Segéd", json={"name": "A", "body": "x"}).json() == {"id": "jogisegéd"}
    assert c.delete("/api/personas/Jogi Segéd").status_code == 200
    assert c.get("/api/personas").json() == []


def test_deleting_a_missing_persona_is_an_error(c):
    assert c.delete("/api/personas/nobody").status_code == 404
