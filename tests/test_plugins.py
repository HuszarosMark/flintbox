"""plugins: a marketplace file is someone else's data – names, paths and git addresses are checked."""

import json
import shutil

import pytest
from fastapi.testclient import TestClient

from flintbox import auth, plugins
from flintbox.server import app


def test_plain_names_are_accepted():
    assert plugins._name("ok-name") == "ok-name"


@pytest.mark.parametrize("bad", ["../x", "a/b", "a\\b", "", ".."])
def test_names_that_are_paths_are_refused(bad):
    with pytest.raises(Exception):
        plugins._name(bad)


def test_relative_paths_stay_inside_their_base(tmp_path):
    assert plugins._rel(tmp_path, "sub/dir") == (tmp_path / "sub" / "dir").resolve()
    with pytest.raises(Exception):
        plugins._rel(tmp_path, "../outside")


@pytest.mark.parametrize("url", ["https://github.com/a/b", "git@github.com:a/b.git", "ssh://git@host/a.git"])
def test_git_addresses_allowed(url):
    assert plugins._url(url) == url


@pytest.mark.parametrize("url", ["-oProxyCommand=calc", "file:///c:/x", "http://insecure/x", ""])
def test_git_addresses_refused(url):
    with pytest.raises(RuntimeError):
        plugins._url(url)


def test_front_matter():
    assert plugins._fm("---\nname: x\ndescription: y\n---\nbody") == ({"name": "x", "description": "y"}, "body")
    assert plugins._fm("no front matter")[1] == "no front matter"


def test_a_description_over_several_lines():
    from flintbox import plugins
    meta, body = plugins._fm("---\nname: x\ndescription: >-\n  First line\n  second: line\n\nlicense: MIT\n---\nBody")
    assert meta == {"name": "x", "description": "First line second: line", "license": "MIT"} and body == "Body"


def test_the_catalog_can_be_refreshed_again_and_again(tmp_path, monkeypatch):
    """Only the newest state is downloaded, so git sees no common history: a plain pull refused every update."""
    import subprocess

    src = tmp_path / "source"

    def git(*a, cwd=src):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=cwd, check=True, capture_output=True)
    src.mkdir()
    git("init", "-b", "main")
    monkeypatch.setattr(plugins, "MARKET_DIR", tmp_path / "markets")
    monkeypatch.setattr(plugins, "_url", lambda u: src.as_uri())
    got = tmp_path / "markets" / "m" / "a.txt"
    for text in ("one", "two", "three"):
        (src / "a.txt").write_text(text)
        git("add", "-A")
        git("commit", "-m", text)
        assert plugins.refresh_marketplace({"name": "m", "repo": "x/y"}) == ("cloned" if text == "one" else "updated")
        assert got.read_text() == text
    git("commit", "--amend", "-m", "history rewritten")
    assert plugins.refresh_marketplace({"name": "m", "repo": "x/y"}) == "updated"


@pytest.fixture
def market():
    root = plugins.MARKET_DIR / "claude-plugins-official"
    (root / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    d = root / "tool" / "skills" / "a"
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text("---\nname: a\ndescription: d\n---\nx", encoding="utf-8")

    def write(entries):
        (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"plugins": entries}), encoding="utf-8")
    yield write
    for name in list(plugins.installed_plugins()):
        plugins.uninstall(name)
    shutil.rmtree(plugins.MARKET_DIR, ignore_errors=True)


def test_an_installed_plugin_that_its_marketplace_dropped_stays_in_the_list(market):
    client = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())
    found = lambda: [p for p in client.get("/api/plugins/catalog").json() if p["name"] == "tool"]  # noqa: E731
    market([{"name": "tool", "source": "./tool", "description": "A tool"}])
    assert [p.get("gone") for p in found()] == [None]
    assert client.post("/api/plugins/install", json={"id": "claude-plugins-official/tool"}).status_code == 200
    assert [(p["installed"], p.get("gone")) for p in found()] == [(True, None)]
    market([{"name": "other", "source": "./tool"}])  # renamed or withdrawn, then "Refresh catalog"
    p, = found()
    assert p["installed"] and p["enabled"] and p["gone"] and "No longer offered" in p["description"] and [s["name"] for s in p["contents"]["skills"]] == ["a"]
    assert client.get("/api/plugins/readme", params={"id": p["id"]}).status_code == 200
    assert client.post("/api/plugins/install", json={"id": p["id"]}).status_code >= 400  # there is nothing to install it from
    assert client.post("/api/plugins/enable", json={"name": "tool", "enabled": False}).status_code == 200 and not found()[0]["enabled"]
    assert client.post("/api/plugins/uninstall", json={"name": "tool"}).status_code == 200 and found() == []
