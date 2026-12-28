"""config: merging, secrets, masking and the data folder."""
import copy
import os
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


def test_get_provider_never_takes_another_connection_instead():
    cfg = {"active": {"provider": "b"}, "providers": [{"id": "a"}, {"id": "b"}]}
    assert config.get_provider(cfg)["id"] == "b"
    for broken, pid in ((cfg, "missing"), ({**cfg, "active": {"provider": "gone"}}, None), ({**cfg, "providers": []}, None)):
        with pytest.raises(config.NoConnection):
            config.get_provider(broken, pid)


# ---------------------------------------------------------------- data folder
def _start(home: Path) -> str:
    """Import flintbox.config in a fresh process with `home` as the user's home folder; return DATA_DIR."""
    env = {**os.environ, "USERPROFILE": str(home), "HOME": str(home)}
    env.pop("FLINTBOX_HOME", None)
    r = subprocess.run([sys.executable, "-c", "from flintbox import config; print(config.DATA_DIR)"], env=env,
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_default_data_folder(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert _start(home) == str(home / ".flintbox")


def test_home_variable_sets_the_data_folder(tmp_path):
    env = {**os.environ, "FLINTBOX_HOME": str(tmp_path / "custom")}
    r = subprocess.run([sys.executable, "-c", "from flintbox import config; print(config.DATA_DIR)"], env=env,
                       capture_output=True, text=True, cwd=ROOT)
    assert r.stdout.strip() == str(tmp_path / "custom")


def test_the_old_default_number_of_excerpts_is_raised_once(monkeypatch):
    before = copy.deepcopy(config.load())
    for rag, k in (({"k": 5, "max_chars": 9000}, 8), ({"k": 3}, 3), ({"k": 5, "rerank": True}, 5)):
        monkeypatch.setattr(config, "_config", None)
        monkeypatch.setattr(config, "_read_user", lambda rag=rag: {"rag": rag})
        assert config.load()["rag"]["k"] == k
    config._config = before
