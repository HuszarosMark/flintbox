"""desktop: how the window finds its server."""
import http.server
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from flintbox import auth, desktop, serve

ROOT = Path(__file__).resolve().parents[1]


def web(status=200):
    """A web server that notes what it was asked: (path, did the request carry the access token?)."""
    asked = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.path, self.headers.get(auth.HEADER) == auth.token()))
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
        do_POST = do_GET

        def log_message(self, *_a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, asked


def test_the_own_server_is_not_looked_for_through_a_proxy(monkeypatch):
    """With a system proxy the check went there, with the access token, and the window said that the server did not start."""
    (own, asked), (proxy, stolen) = web(), web(403)
    for k in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(k, raising=False)
    for k in ("HTTP_PROXY", "http_proxy"):
        monkeypatch.setenv(k, f"http://127.0.0.1:{proxy.server_port}")
    monkeypatch.setattr(serve, "read_state", lambda: {"port": own.server_port, "pid": 0})
    monkeypatch.setattr(desktop, "_pid_alive", lambda pid: False)
    try:
        assert desktop._wait_ready(f"http://127.0.0.1:{own.server_port}", 5)
        assert desktop.serve_stop(1) == 10
        assert asked == [("/api/config", True), ("/api/serve/quit", True)] and not stolen
    finally:
        own.shutdown()
        proxy.shutdown()


def test_a_taken_port_is_ours():
    s = desktop._take_port(18490)
    port = s.getsockname()[1]
    try:
        for option in (None, socket.SO_REUSEADDR):  # the second is how Windows lets a program share a port
            with socket.socket() as other, pytest.raises(OSError):
                if option:
                    other.setsockopt(socket.SOL_SOCKET, option, 1)
                other.bind(("127.0.0.1", port))
        t = desktop._take_port(port)  # the next program gets the next one
        assert t.getsockname()[1] != port
        t.close()
    finally:
        s.close()


@pytest.mark.parametrize("over", [False, True])
def test_nothing_is_sent_before_the_own_server_runs(over):
    """Somebody else answers on the port: the access token is not for them."""
    other, asked = web()
    server = type("Server", (), {"started": False, "over": over})()
    try:
        assert not desktop._wait_ready(f"http://127.0.0.1:{other.server_port}", 1, server) and asked == []
    finally:
        other.shutdown()


WINDOW = """
import sys, types, urllib.request
from flintbox import desktop
class W:
    def load_url(self, u): print("PAGE", urllib.request.build_opener(urllib.request.ProxyHandler({})).open(u, timeout=10).status, u.split("?")[0], flush=True)
    def load_html(self, h): print("HTML", h[-200:], flush=True)
fake = types.ModuleType("webview"); fake.settings = {}; fake.FileDialog = types.SimpleNamespace(FOLDER=1, OPEN=2)
fake.create_window = lambda *a, **k: W()
fake.start = lambda boot, **k: boot()
sys.modules["webview"] = fake
desktop.main(sys.argv[1])
"""


@pytest.mark.skipif(os.name != "nt", reason="the window of Windows")
@pytest.mark.parametrize("app", ["core", "rag"])
def test_the_window_opens_its_page(tmp_path, app):
    """The whole start with a stand-in for the window, while another program has the usual port."""
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        env = {**os.environ, "PYTHONPATH": str(ROOT), "FLINTBOX_HOME": str(tmp_path / "home"), "FLINTBOX_PORT": str(port), "USERPROFILE": str(tmp_path), "APPDATA": str(tmp_path)}
        env.pop("FLINTBOX_API_TOKEN", None)
        r = subprocess.run([sys.executable, "-c", WINDOW, app], env=env, capture_output=True, text=True, timeout=60, cwd=tmp_path)
    logs = "".join(p.read_text("utf-8", "replace")[-1500:] for p in (tmp_path / "home" / "logs").glob("*.log"))
    out = r.stdout + logs
    assert "PAGE 200 http://127.0.0.1:" in out and f":{port}/" not in out, out + r.stderr[-1500:]
