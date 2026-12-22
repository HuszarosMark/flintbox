"""The server only serves Flintbox's own pages and the VS Code panel (see SECURITY.md)."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from flintbox import auth
from flintbox.server import _LocalOnly, app


@pytest.fixture(scope="module")
def client():
    return TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())


def test_local_page_works(client):
    r = client.get("/api/config")
    assert r.status_code == 200 and "providers" in r.json()


def test_index_is_never_cached(client):
    r = client.get("/")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


def test_api_key_is_masked(client):
    for p in client.get("/api/config").json()["providers"]:
        assert not p.get("api_key") or set(p["api_key"]) == {"•"}


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example", "192.168.1.10:7860"])
def test_foreign_host_name_is_refused(client, host):
    assert client.get("/api/config", headers={"host": host}).status_code == 403


@pytest.mark.parametrize("host", ["localhost:7860", "127.0.0.1", "[::1]:7860"])
def test_local_host_names_are_accepted(client, host):
    assert client.get("/api/config", headers={"host": host}).status_code == 200


@pytest.mark.parametrize("origin", ["https://evil.example", "null"])
def test_state_change_from_a_foreign_page_is_refused(client, origin):
    assert client.post("/api/rag/search", json={"query": "x"}, headers={"origin": origin}).status_code == 403


@pytest.mark.parametrize("origin", [None, "http://127.0.0.1:7860", "vscode-webview://abc123"])
def test_state_change_from_flintbox_or_vscode_is_accepted(client, origin):
    headers = {"origin": origin} if origin else {}
    assert client.post("/api/rag/search", json={"query": "x"}, headers=headers).status_code == 200


def test_reads_from_a_foreign_page_get_no_cors_header(client):
    r = client.get("/api/config", headers={"origin": "https://evil.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


@pytest.mark.parametrize("path", ["/api/evals/runs/..", "/api/evals/runs/..%5C..", "/static/..%2F..%2Fserver.py"])
def test_path_traversal_segments_are_refused(client, path):
    assert client.get(path).status_code in (403, 404)
    assert client.delete(path).status_code in (403, 404, 405)


def test_websocket_from_a_foreign_page_is_refused(client):
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/ws/x", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_text()
    assert e.value.code == 4403


@pytest.mark.parametrize("path", ["/api/evals/runs/.", "/api/evals/runs/..", "/api/x\\..\\y"])
def test_middleware_refuses_dot_segments_and_backslashes(run, path):
    """Straight at the ASGI layer: an HTTP client would already normalise '.' away."""
    reached, sent = [], []

    async def inner(scope, receive, send):
        reached.append(scope["path"])

    async def send(msg):
        sent.append(msg)

    async def receive():
        return {"type": "http.request"}

    scope = {"type": "http", "method": "GET", "path": path, "headers": [(b"host", b"127.0.0.1")]}
    run(_LocalOnly(inner)(scope, receive, send))
    assert not reached
    assert sent[0]["status"] == 403
