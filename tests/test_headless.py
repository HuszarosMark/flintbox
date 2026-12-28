"""The hidden server of the VS Code extension: it ends when the installer asks, because Setup cannot close it."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(os.name != "nt", reason="the installer is for Windows")
def test_the_hidden_server_ends_when_setup_asks(tmp_path):
    (tmp_path / "headless").mkdir(parents=True)
    (tmp_path / "headless" / "999999").touch()  # of a server that was killed
    (tmp_path / "headless-stop").write_text("Setup")  # of an earlier update: it must not end a new server
    os.utime(tmp_path / "headless-stop", (time.time() - 100,) * 2)
    env = {**os.environ, "FLINTBOX_HOME": str(tmp_path), "CUDA_VISIBLE_DEVICES": ""}
    p = subprocess.Popen([sys.executable, "-m", "flintbox.desktop", "--headless", "--parent-pid", str(os.getpid())], cwd=ROOT, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        assert "FLINTBOX_SERVER_READY" in next(p.stdout)
        time.sleep(1.5)
        assert p.poll() is None
        running = [f.name for f in (tmp_path / "headless").iterdir()]
        assert running and "999999" not in running
        (tmp_path / "headless-stop").write_text("Setup")
        p.wait(30)
        assert not list((tmp_path / "headless").iterdir())
    finally:
        p.kill()
        p.stdout.close()
