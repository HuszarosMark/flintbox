"""config: merging, secrets, masking and the move from Flintbox's ~/.flintbox to ~/.flintbox."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from flintbox import config

ROOT = Path(__file__).resolve().parent.parent


def test_merge_is_deep_except_for_server_lists():
    base = {"a": {"x": 1, "y": 2}, "mcpServers": {"old": {}}}
    out = config._merge(base, {"a": {"y": 3}, "mcpServers": {"new": {}}})
    assert out["a"] == {"x": 1, "y": 3}
    assert out["mcpServers"] == {"new": {}}
    assert base["a"]["y"] == 2  # not modified in place


def test_expand_prefers_secrets_then_environment_then_default(monkeypatch):
    monkeypatch.setenv("FB_TEST_ENV", "from-env")
    cfg = {"secrets": {"FB_TEST_SECRET": "from-secret"}}
    assert config.expand("${FB_TEST_SECRET}", cfg) == "from-secret"
    assert config.expand({"k": ["${FB_TEST_ENV}"]}, cfg) == {"k": ["from-env"]}
    assert config.expand("${FB_TEST_MISSING:-fallback}", cfg) == "fallback"


def test_missing_vars_lists_only_unset_ones(monkeypatch):
    monkeypatch.delenv("FB_NOT_SET", raising=False)
    cfg = {"secrets": {"SET": "x"}}
    assert config.missing_vars({"a": "${SET} ${FB_NOT_SET} ${WITH_DEFAULT:-d}"}, cfg) == ["FB_NOT_SET"]


def test_api_keys_and_secrets_are_masked_and_restored():
    cfg = {"providers": [{"id": "p", "api_key": "sk-real"}], "secrets": {"T": "tok", "E": ""}}
    m = config.masked(cfg)
    assert m["providers"][0]["api_key"] == config.MASK and m["secrets"] == {"T": config.MASK, "E": ""}
    assert cfg["providers"][0]["api_key"] == "sk-real"
    back = config.unmask(m, cfg)
    assert back["providers"][0]["api_key"] == "sk-real" and back["secrets"]["T"] == "tok"


def test_save_and_load_round_trip():
    cfg = config.load()
    cfg["secrets"]["FB_ROUND_TRIP"] = "v"
    config.save(cfg)
    assert config.load()["secrets"]["FB_ROUND_TRIP"] == "v"


def test_get_provider_falls_back_to_the_first():
    cfg = {"active": {"provider": "b"}, "providers": [{"id": "a"}, {"id": "b"}]}
    assert config.get_provider(cfg)["id"] == "b"
    assert config.get_provider(cfg, "missing")["id"] == "a"


# ---------------------------------------------------------------- Flintbox -> Flintbox
def _start(home: Path) -> str:
    """Import flintbox.config in a fresh process with `home` as the user's home folder; return DATA_DIR."""
    env = {**os.environ, "USERPROFILE": str(home), "HOME": str(home)}
    env.pop("FLINTBOX_HOME", None)
    env.pop("FLINTBOX_HOME", None)
    r = subprocess.run([sys.executable, "-c", "from flintbox import config; print(config.DATA_DIR)"], env=env,
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _flintbox_home(home: Path) -> Path:
    old = home / ".flintbox"
    (old / "rag" / "files" / "kb").mkdir(parents=True)
    (old / "memory").mkdir()
    (old / "memory" / "MEMORY.md").write_text("synthetic memory", encoding="utf-8")
    c = sqlite3.connect(old / "flintbox.db")
    c.execute("CREATE TABLE sessions(id TEXT, title TEXT, workspace TEXT, created REAL, updated REAL, meta TEXT)")
    c.execute("INSERT INTO sessions VALUES('s1','t','w',0,0,?)",
              (json.dumps({"model": {"provider": "flintbox-engine-abc", "model": "m"}}),))
    c.commit()
    c.close()
    (old / "config.json").write_text(json.dumps({"active": {"provider": "flintbox-engine-abc"},
                                                 "engine": {"models_dir": str(old / "models")}}), encoding="utf-8")
    up = old / "rag" / "files" / "kb" / "a.txt"
    up.write_text("x", encoding="utf-8")
    r = sqlite3.connect(old / "rag" / "rag.db")
    r.execute("CREATE TABLE docs(id INTEGER, coll TEXT, path TEXT)")
    r.execute("CREATE TABLE collections(id TEXT, sources TEXT)")
    r.execute("INSERT INTO docs VALUES(1,'kb',?)", (str(up),))
    r.execute("INSERT INTO collections VALUES('kb',?)", (json.dumps([str(up), "D:\\Docs"]),))
    r.commit()
    r.close()
    return old


@pytest.mark.parametrize("installer_moved_it", [False, True])
def test_flintbox_data_moves_to_flintbox(tmp_path, installer_moved_it):
    home = tmp_path / "home"
    old = _flintbox_home(home)
    new = home / ".flintbox"
    up_old = old / "rag" / "files" / "kb" / "a.txt"
    if installer_moved_it:  # what the installer does before Flintbox first starts
        old.rename(new)
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(old), str(new)], capture_output=True)
        else:
            old.symlink_to(new, target_is_directory=True)

    assert _start(home) == str(new)

    assert (new / "memory" / "MEMORY.md").read_text(encoding="utf-8") == "synthetic memory"
    assert (old / "memory" / "MEMORY.md").exists(), "the old path keeps working"
    assert (new / "flintbox.db").exists() and not (new / "flintbox.db").exists()
    cfg = json.loads((new / "config.json").read_text(encoding="utf-8"))
    assert cfg["active"]["provider"] == "flintbox-engine-abc"
    assert cfg["engine"]["models_dir"] == str(new / "models")
    meta = json.loads(sqlite3.connect(new / "flintbox.db").execute("SELECT meta FROM sessions").fetchone()[0])
    assert meta["model"]["provider"] == "flintbox-engine-abc"
    r = sqlite3.connect(new / "rag" / "rag.db")
    moved = str(new / "rag" / "files" / "kb" / "a.txt")
    assert r.execute("SELECT path FROM docs").fetchone()[0] == moved
    assert json.loads(r.execute("SELECT sources FROM collections").fetchone()[0]) == [moved, "D:\\Docs"]
    assert str(up_old) != moved
    assert (new / "migrated-from-flintbox.json").exists()
    assert _start(home) == str(new)  # second start: nothing more to do


def test_fresh_install_has_no_migration(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert _start(home) == str(home / ".flintbox")
    assert not (home / ".flintbox").exists()


def test_flintbox_home_variable_still_works(tmp_path):
    env = {**os.environ, "FLINTBOX_HOME": str(tmp_path / "custom")}
    env.pop("FLINTBOX_HOME", None)
    r = subprocess.run([sys.executable, "-c", "from flintbox import config; print(config.DATA_DIR)"], env=env,
                       capture_output=True, text=True, cwd=ROOT)
    assert r.stdout.strip() == str(tmp_path / "custom")
