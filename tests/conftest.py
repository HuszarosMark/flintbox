"""Shared test setup.

Every test runs against a throw-away data folder: FLINTBOX_HOME is set before `flintbox` is imported (its paths are
fixed at import time), so the tests can never read or change a real ~/.flintbox. The user's folders are empty ones too:
the first start takes over the connections of Goose, with their keys.
"""
from __future__ import annotations

import asyncio
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

_HOME = Path(tempfile.mkdtemp(prefix="flintbox-test-home-"))
atexit.register(shutil.rmtree, _HOME, ignore_errors=True)
os.environ["FLINTBOX_HOME"] = str(_HOME)
for _name in ("USERPROFILE", "HOME", "APPDATA"):
    os.environ[_name] = str(_HOME / "user")
(_HOME / "user").mkdir()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from flintbox import config, engine  # noqa: E402

assert config.DATA_DIR == _HOME, "tests must not touch a real data folder"
config.ensure_dirs()
engine.PORT_BASE = 20000 + os.getpid() // 4 % 100 * 200  # test runs at the same time must not reach each other's models


@pytest.fixture(scope="session")
def data_home() -> Path:
    return _HOME


@pytest.fixture
def run():
    """Run a coroutine to completion: `run(coro)`."""
    return lambda coro: asyncio.run(coro)


@pytest.fixture
def workspace(tmp_path) -> Path:
    ws = tmp_path / "workspace"
    ws.mkdir()
    return ws


@pytest.fixture
def ctx(workspace):
    """A ToolContext for the built-in tools, working in a fresh workspace with its own session."""
    from flintbox import store
    from flintbox.tools import ToolContext

    s = store.create_session(str(workspace), "test")

    async def emit(_ev):
        return None

    return ToolContext(session_id=s["id"], workspace=workspace, turn=1, emit=emit, agent=None)
