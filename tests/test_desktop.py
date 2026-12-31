"""desktop: how the window finds its server."""
import http.server
import threading
from pathlib import Path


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
