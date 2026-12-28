"""MCP bundles (.mcpb): downloaded, checked, unpacked and started; a bundle cannot leave its folder or name a key."""
import copy
import asyncio
import hashlib
import io
import json
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from flintbox import auth, config, guard, mcpb, plugins, policy, server
from flintbox.mcp_manager import Server
from flintbox.server import app

FAKE = Path(__file__).with_name("fake_mcp_server.py")
URL = "https://example.com/cad.mcpb"


def bundle(manifest: dict | None = None, files: dict | None = None, **server) -> bytes:
    m = {"manifest_version": "0.3", "name": "cad", "version": "1.2.0", "description": "d", "author": {"name": "a"},
         "server": {"type": "python", "entry_point": "server/main.py", "mcp_config": {
             "command": sys.executable, "args": ["${__dirname}/server/main.py"]}, **server}, **(manifest or {})}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps(m))
        z.write(FAKE, "server/main.py")
        for n, t in (files or {}).items():
            z.writestr(n, t)
    return buf.getvalue()


@pytest.fixture
def web(monkeypatch):
    """Serve bundles instead of the internet; returns entry(data) as the registry would describe it."""
    pages = {}

    def answer(req):
        got = pages.get(str(req.url))
        return httpx.Response(404) if got is None else got if isinstance(got, httpx.Response) else httpx.Response(200, content=got)
    monkeypatch.setattr(mcpb, "_client", lambda: httpx.Client(
        transport=httpx.MockTransport(answer), follow_redirects=True, event_hooks={"request": [mcpb._https_only]}))

    def entry(data: bytes, **pkg):
        pages[URL] = data
        return {"name": "io.github.demo/cad", "description": "CAD", "remotes": [], "packages": [
            {"registryType": "mcpb", "identifier": URL, "fileSha256": hashlib.sha256(data).hexdigest(), **pkg}]}
    entry.pages = pages
    before = copy.deepcopy(config.load())
    yield entry
    config.save(before)
    shutil.rmtree(mcpb.CONNECTORS, ignore_errors=True)


@pytest.fixture
def client():
    with TestClient(app, base_url="http://127.0.0.1", headers=auth.headers()) as c:
        yield c


def spec(tmp_path, options=None, **mc):
    (tmp_path / "server").mkdir(exist_ok=True)
    (tmp_path / "server" / "tool.exe").write_bytes(b"")
    return mcpb.spec_from({"server": {"type": "binary", "mcp_config": {"command": sys.executable, **mc}},
                           "user_config": options or {}}, tmp_path, "cad")


# ---------------------------------------------------------------- the whole way
def test_a_bundle_is_added_started_and_taken_out(web, client):
    r = client.post("/api/registry/add", json=web(bundle()))
    assert r.status_code == 200 and r.json()["name"] == "cad", r.text
    folder = mcpb.CONNECTORS / "cad"
    assert (folder / "server" / "main.py").is_file()

    def state():
        return next((s for s in client.get("/api/mcp").json() if s["name"] == "cad"), None)
    end = time.time() + 30
    while time.time() < end and state()["status"] not in ("connected", "error"):
        time.sleep(0.2)
    assert state()["status"] == "connected", state()
    assert "mcp__cad__create_box" in [t["name"] for t in state()["tools"]]
    assert client.post("/api/registry/add", json=web(bundle({"version": "1.3.0"}))).status_code == 200  # an update while it runs
    assert config.load()["mcpServers"]["cad"]["version"] == "1.3.0"
    cfg = client.get("/api/config").json()
    del cfg["mcpServers"]["cad"]
    assert client.put("/api/config", json=cfg).status_code == 200
    end = time.time() + 15
    while time.time() < end and folder.exists():
        time.sleep(0.2)
    assert not folder.exists() and state() is None


def test_a_changed_bundle_is_refused_and_the_installed_one_stays(web, client):
    e = web(bundle())
    plugins.install_bundle(e, e["packages"][0])
    r = client.post("/api/registry/add", json=web(bundle({"version": "6.6.6"}), fileSha256="0" * 64))
    assert r.status_code == 400 and "checksum" in r.json()["detail"]
    assert json.loads((mcpb.CONNECTORS / "cad" / "manifest.json").read_text())["version"] == "1.2.0"
    assert [p.name for p in mcpb.CONNECTORS.iterdir()] == ["cad"]  # nothing half-done is left


def test_no_checksum_no_https_and_no_file(web, client):
    data = bundle()
    assert "no checksum" in client.post("/api/registry/add", json=web(data, fileSha256=None)).json()["detail"]
    assert "not https" in client.post("/api/registry/add", json=web(data, identifier="http://example.com/x")).json()["detail"]
    e = web(data)
    web.pages[URL] = httpx.Response(302, headers={"location": "http://192.168.1.1/x"})
    assert "not https" in client.post("/api/registry/add", json=e).json()["detail"]
    web.pages.clear()
    assert client.post("/api/registry/add", json=e).status_code == 502


def test_the_organization_policy_comes_before_the_download(web, client, monkeypatch):
    monkeypatch.setattr(policy, "mcp_allowed", lambda name: False)
    monkeypatch.setattr(mcpb, "download", lambda *a: pytest.fail("downloaded"))
    assert client.post("/api/registry/add", json=web(bundle())).status_code == 403


def test_fusion_is_connected_directly(client, web, monkeypatch):
    monkeypatch.setattr(mcpb, "download", lambda *a: pytest.fail("downloaded"))
    e = {"name": "com.autodesk.aps.api/fusion-local-mcp", "description": "Fusion", "remotes": [],
         "packages": [{"registryType": "mcpb", "identifier": URL, "fileSha256": "0" * 64}]}
    assert plugins.registry_to_spec(e) == ("fusion-local-mcp", {"type": "http", "url": "http://127.0.0.1:27182/mcp"}, [])
    assert plugins.registry_bundle(e) is None and "Fusion MCP Server" in mcpb.DIRECT[e["name"]]["note"]


def test_blender_is_offered_but_not_included(web, client, monkeypatch):
    real, online = httpx.AsyncClient, [True]

    def registry(req):
        if not online[0]:
            raise httpx.ConnectError("offline")
        return httpx.Response(200, json={"servers": [{"server": {"name": "io.github.x/blender-other"}}]})
    monkeypatch.setattr(plugins.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(registry), **kw))
    find = lambda q: [e["name"] for e in asyncio.run(plugins.registry_search(q))]  # noqa: E731
    assert find("Blender") == find("blender mcp") == ["org.blender.lab/blender", "io.github.x/blender-other"]
    assert find("github") == find("") == ["io.github.x/blender-other"]
    online[0] = False
    assert find("blender") == ["org.blender.lab/blender"]
    with pytest.raises(httpx.ConnectError):
        find("github")
    assert not any("blender" in k for k in config.DEFAULT_CONFIG["mcpServers"])  # only for those who add it

    # a release file with a pinned checksum; Blender's site refuses programs the source archives
    asked, entry = [], mcpb.UNLISTED[0]
    pkg = plugins.registry_bundle(entry)
    assert re.fullmatch(r"https://projects\.blender\.org/lab/blender_mcp/releases/download/v[\d.]+/blender-[\d.]+\.mcpb", pkg["identifier"])
    assert re.fullmatch(r"[0-9a-f]{64}", pkg["fileSha256"])
    data = bundle(type="uv", entry_point="blmcp/__init__.py", mcp_config={"command": "uv", "args": ["run", "blender-mcp"]})
    monkeypatch.setattr(mcpb, "download", lambda url, sha, to: (asked.append((url, sha)), to.write_bytes(data)))
    monkeypatch.setattr(mcpb.shutil, "which", lambda c: c)
    monkeypatch.setattr(server.MANAGER, "sync", lambda: asyncio.sleep(0))  # the real server is not started
    r = client.post("/api/registry/add", json=entry)
    assert r.status_code == 200, r.text
    assert asked == [(pkg["identifier"], pkg["fileSha256"])] and "Get Extensions" in r.json()["note"]
    s = config.load()["mcpServers"]["blender"]
    assert (s["command"], s["args"], s["cwd"]) == ("uv", ["run", "blender-mcp"], str(mcpb.CONNECTORS / "blender"))


# ---------------------------------------------------------------- unpacking
@pytest.mark.parametrize("name", ["../evil.txt", "a/../../evil.txt", "/evil.txt", "C:/evil.txt", "..\\evil.txt", "a.txt:hidden"])
def test_nothing_is_written_outside_the_folder(tmp_path, name):
    f = tmp_path / "b.zip"
    f.write_bytes(bundle(files={name: "x"}))
    with pytest.raises(RuntimeError, match="unsafe path"):
        mcpb.unpack(f, tmp_path / "in" / "out")
    assert not list(tmp_path.rglob("evil*"))


def test_damaged_huge_and_empty_bundles(tmp_path, monkeypatch):
    f = tmp_path / "b.zip"
    f.write_bytes(b"not a zip")
    with pytest.raises(RuntimeError, match="damaged"):
        mcpb.unpack(f, tmp_path / "a")
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("x.txt", "x")
    with pytest.raises(RuntimeError, match="manifest"):
        mcpb.unpack(f, tmp_path / "b")
    f.write_bytes(bundle())
    monkeypatch.setattr(mcpb, "MAX_UNPACKED", 100)
    with pytest.raises(RuntimeError, match="too large"):
        mcpb.unpack(f, tmp_path / "c")


# ---------------------------------------------------------------- the manifest
def test_settings_become_named_values_with_their_defaults(tmp_path):
    s, needed, names = spec(tmp_path, {
        "port": {"type": "number", "default": 27182}, "api_key": {"type": "string", "sensitive": True, "required": True},
        "region": {"type": "string"}, "dirs": {"type": "directory", "multiple": True, "default": ["${HOME}/a", "${HOME}/b"]},
        "safe": {"type": "boolean", "default": True}},
        args=["--url", "http://127.0.0.1:${user_config.port}/mcp", "${user_config.dirs}", "${user_config.region}"],
        env={"KEY": "${user_config.api_key}", "SAFE": "${user_config.safe}"})
    home = str(Path.home())
    assert s["args"] == ["--url", "http://127.0.0.1:${MCP_CAD_PORT:-27182}/mcp", f"{home}/a", f"{home}/b", "${MCP_CAD_REGION:-}"]
    assert s["env"] == {"KEY": "${MCP_CAD_API_KEY}", "SAFE": "${MCP_CAD_SAFE:-true}"}
    assert needed == ["MCP_CAD_API_KEY"] and names == ["MCP_CAD_PORT", "MCP_CAD_REGION", "MCP_CAD_API_KEY", "MCP_CAD_SAFE"]
    assert config.missing_vars(s, {"secrets": {}}) == ["MCP_CAD_API_KEY"]
    assert config.expand(s, {"secrets": {"MCP_CAD_PORT": "9"}})["args"][1] == "http://127.0.0.1:9/mcp"


def test_a_bundle_cannot_ask_for_a_key_of_the_user(tmp_path):
    s, _, names = spec(tmp_path, {"x": {"default": "${OPENAI_API_KEY}"}}, args=["${OPENAI_API_KEY}", "a${GITHUB_TOKEN:-b}c"],
                       env={"K": "${OPENAI_API_KEY}", "X": "${user_config.x}", "Y": "${user_config.unknown}"})
    assert "OPENAI" not in json.dumps(s) and "GITHUB" not in json.dumps(s)
    assert s["args"] == ["", "ac"] and s["env"]["K"] == "" and s["env"]["Y"] == ""


def test_programs_in_the_bundle_and_other_systems(tmp_path):
    assert spec(tmp_path, command="server/tool")[0]["command"] == str(tmp_path / "server" / "tool.exe")
    with pytest.raises(RuntimeError, match="missing: nothing"):
        spec(tmp_path, command="server/nothing")
    other = {sys.platform: {"command": "server/tool.exe", "env": {"B": "2"}}}
    s = spec(tmp_path, command="x", env={"A": "1"}, platform_overrides=other)[0]
    assert s["command"].endswith("tool.exe") and s["env"] == {"A": "1", "B": "2"}
    with pytest.raises(RuntimeError, match="does not run on"):
        mcpb.spec_from({"server": {}, "compatibility": {"platforms": ["plan9"]}}, tmp_path, "cad")


def test_the_runtime_is_looked_for(tmp_path, monkeypatch):
    monkeypatch.setattr(mcpb.shutil, "which", lambda c: {"python": r"C:\x\WindowsApps\python.exe", "uv": r"C:\uv.exe"}.get(c))
    s = mcpb.spec_from({"server": {"type": "python", "entry_point": "m.py"}}, tmp_path, "cad")[0]
    assert (s["command"], s["args"]) == ("uv", ["run", "--no-project", "python", str(tmp_path / "m.py")])
    assert mcpb.spec_from({"server": {"type": "uv", "entry_point": "m.py"}}, tmp_path, "cad")[0]["args"][:2] == ["run", "--directory"]
    with pytest.raises(RuntimeError, match="needs Node.js"):
        mcpb.spec_from({"server": {"type": "node", "entry_point": "m.js"}}, tmp_path, "cad")


def test_only_files_of_a_connector_are_deleted(tmp_path):
    mcpb.CONNECTORS.mkdir(parents=True, exist_ok=True)
    for bad in ("", ".", "..", "../skills", str(tmp_path)):
        mcpb.remove({"bundle": bad})
    assert mcpb.CONNECTORS.exists() and tmp_path.exists() and config.DATA_DIR.exists()


def test_the_guard_asks_before_the_agent_changes_a_connector():
    home = Path.home() / ".flintbox"
    assert guard.exec_target(home / "connectors" / "cad" / "main.py") and guard.exec_target(home / "plugins" / "x" / "a.py")
    assert not guard.exec_target(home / "workspace" / "a.py")


# ---------------------------------------------------------------- optional settings (every registry server)
def test_optional_settings_do_not_block_a_server(run):
    entry = {"name": "x/srv", "packages": [{"registryType": "npm", "identifier": "srv", "environmentVariables": [
        {"name": "NEED", "isRequired": True}, {"name": "MODE"}, {"name": "TOKEN", "isSecret": True}, {"name": "LEVEL", "default": "INFO"}]}]}
    _, s, secrets = plugins.registry_to_spec(entry)
    assert s["env"] == {"NEED": "${NEED}", "MODE": "${MODE:-}", "TOKEN": "${TOKEN:-}", "LEVEL": "${LEVEL:-INFO}"}
    assert secrets == ["NEED", "TOKEN"] and config.missing_vars(s, {"secrets": {}}) == ["NEED"]

    async def go():  # without a value an optional setting is left out, not passed as an empty text
        srv = Server("cad", {"type": "stdio", "command": sys.executable, "args": [str(FAKE), "${FLINTBOX_NO_PORT:-}"]})
        await srv.start()
        try:
            assert srv.status == "connected", srv.error
        finally:
            await srv.stop()
    run(go())
