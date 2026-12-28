"""Starting, stopping, planning and downloading models: regressions."""
from __future__ import annotations
import http.server
import threading
import pytest
from flintbox import config, engine
from flintbox import memplan as mp
from tests.test_engine_memory import FakeProc, fake, moe_mtp  # noqa: F401
from tests.test_polystrata import NEWER, install, poly, source_zip  # noqa: F401
from tests.test_quick_download import download, hf  # noqa: F401
MiB, GiB = mp.MiB, mp.GiB
REAL_START, REAL_HEALTHY, REAL_BUSY = engine._start, engine._healthy, engine._busy


@pytest.fixture
def server():
    """serve(fn) -> port; fn(handler) answers GET and POST."""
    made = []

    def serve(fn, port=0):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                fn(self)
            do_POST = do_GET

            def log_message(self, *a):
                pass
        s = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        made.append(s)
        return s.server_port
    yield serve
    for s in made:
        s.shutdown()
        s.server_close()


def test_an_empty_ram_setting_means_the_default(fake, run):  # noqa: F811
    _, m = fake
    cfg = config.load()
    cfg["engine"]["ram_keep_gib"] = None  # what PUT /api/engine/settings stores for an emptied field
    config.save(cfg)
    try:
        r = err = None
        try:
            r = run(engine.ensure(m["id"]))
        except TypeError as e:
            err = e
        assert err is None and r["running"], f"the model does not start: {err}"
    finally:
        cfg["engine"].pop("ram_keep_gib")
        config.save(cfg)
