"""The local API's access token, the browser protections and keys encrypted at rest."""
import os

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from flintbox import auth, config
from flintbox.server import app


@pytest.fixture
def anon():
    return TestClient(app, base_url="http://127.0.0.1")  # fresh per test: the login test leaves a cookie


def test_the_token_file_exists_and_is_stable():
    t = auth.token()
    assert len(t) >= 32 and auth.token() == t and auth.TOKEN_PATH.read_text().strip() == t


def test_api_without_the_token_is_refused(anon):
    r = anon.get("/api/config")
    assert r.status_code == 401 and "access token" in r.json()["detail"]


def test_a_wrong_token_is_refused(anon):
    assert anon.get("/api/config", headers={"X-Flintbox-Token": "nope" * 10}).status_code == 401


@pytest.mark.parametrize("how", ["header", "bearer", "cookie", "query"])
def test_every_way_of_presenting_the_token_works(anon, how):
    t = auth.token()
    kw = {"header": {"headers": {"X-Flintbox-Token": t}}, "bearer": {"headers": {"Authorization": f"Bearer {t}"}},
          "cookie": {"headers": {"Cookie": "=".join(auth.cookie(str(anon.base_url).rstrip("/")))}}, "query": {}}[how]
    url = "/api/config" + (f"?token={t}" if how == "query" else "")
    assert anon.get(url, **kw).status_code == 200


def test_the_page_itself_needs_no_token(anon):
    r = anon.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert anon.get("/static/app.js").status_code == 200


def test_login_sets_an_httponly_strict_cookie(anon):
    r = anon.get(f"/auth?token={auth.token()}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    c = r.headers["set-cookie"].lower()
    assert "httponly" in c and "samesite=strict" in c
    assert anon.get("/auth?token=wrong", follow_redirects=False).status_code == 401


def test_login_does_not_redirect_elsewhere(anon):
    r = anon.get(f"/auth?token={auth.token()}&next=//evil.example", follow_redirects=False)
    assert r.headers["location"] == "/"


def test_websocket_without_the_token_is_closed():
    fresh = TestClient(app, base_url="http://127.0.0.1")  # no login cookie from the other tests
    with pytest.raises(WebSocketDisconnect) as e:
        with fresh.websocket_connect("ws://127.0.0.1/ws/x") as ws:
            ws.receive_text()
    assert e.value.code == 4401


def test_preflight_requests_need_no_token(anon):
    r = anon.options("/api/config", headers={"Origin": "vscode-webview://abc", "Access-Control-Request-Method": "GET"})
    assert r.status_code == 200


def test_the_token_can_be_switched_off_unless_a_policy_forces_it(anon):
    cfg = config.load()
    cfg["security"]["require_token"] = False
    config.save(cfg)
    try:
        assert anon.get("/api/config").status_code == 200
    finally:
        cfg["security"]["require_token"] = True
        config.save(cfg)


def test_pages_get_the_browser_protections(anon):
    r = anon.get("/")
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"


def test_the_page_has_no_inline_script():
    from flintbox.server import STATIC
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    import re
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)


def test_a_page_on_another_local_port_cannot_change_things():
    c = TestClient(app, base_url="http://127.0.0.1:7860", headers=auth.headers())
    assert c.post("/api/rag/search", json={"query": "x"}, headers={"origin": "http://127.0.0.1:3000"}).status_code == 403
    assert c.post("/api/rag/search", json={"query": "x"}, headers={"origin": "http://127.0.0.1:7860"}).status_code == 200


def test_the_security_endpoint(anon):
    r = anon.get("/api/security", headers=auth.headers()).json()
    assert r["injection_guard"] in ("strict", "standard", "off") and r["require_token"] and "policy" in r


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows only")
def test_keys_are_encrypted_on_disk_and_readable_in_memory():
    import json
    cfg = config.load()
    cfg["secrets"]["HF_TOKEN"] = "hf_" + "z" * 34
    config.save(cfg)
    disk = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
    assert disk["secrets"]["HF_TOKEN"].startswith(config.PROTECTED) and "zzzz" not in config.CONFIG_PATH.read_text()
    config._config = None
    assert config.load()["secrets"]["HF_TOKEN"] == "hf_" + "z" * 34
    cfg = config.load()
    cfg["secrets"]["HF_TOKEN"] = ""
    config.save(cfg)


def test_a_key_from_another_account_becomes_empty_not_garbage():
    c = {"providers": [{"api_key": config.PROTECTED + "AAAA"}], "secrets": {}, "engines": []}
    assert config.unprotect(c)["providers"][0]["api_key"] == ""


def test_the_agent_never_sees_the_extension_token():
    assert "FLINTBOX_API_TOKEN" not in os.environ


def test_the_cookie_is_not_the_token_and_only_good_at_its_port(anon):
    name, value = auth.cookie("127.0.0.1:7860")
    assert auth.token() not in value
    ask = lambda host: anon.get("/api/config", headers={"Cookie": f"{name}={value}", "Host": host}).status_code  # noqa: E731
    assert ask("127.0.0.1:7860") == 200 and ask("127.0.0.1:7870") == 401
