"""MCP connections: real servers over stdio and HTTP, their tools, errors and pictures, and what of it the model gets."""
import copy
import asyncio
import base64
import contextlib
import http.server
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from flintbox import agent as agent_mod
from flintbox import config, llm, policy, store
from flintbox.agent import Agent
from flintbox.mcp_manager import MAX_IMAGE_B64, MCPManager, Server, read_content
from flintbox.tools import Output, Tool, ToolError

FAKE = Path(__file__).with_name("fake_mcp_server.py")
STDIO = {"type": "stdio", "command": sys.executable, "args": [str(FAKE)]}
PIC = "data:image/png;base64," + base64.b64encode(b"picture").decode()


@pytest.fixture(autouse=True)
def restore():
    before = copy.deepcopy(config.load())
    llm._VISION.clear()
    yield
    config.save(before)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def http_server(port: int):
    p = subprocess.Popen([sys.executable, str(FAKE), str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(150):
            with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 0.2):
                break
            time.sleep(0.1)
        yield
    finally:
        p.kill()
        p.wait()


@contextlib.asynccontextmanager
async def connected(spec: dict, name="cad"):
    s = Server(name, spec)
    await s.start()
    try:
        yield s, {t.name.split("__")[-1]: t for t in s.tools}
    finally:
        await s.stop()


# ---------------------------------------------------------------- the connection
def check_all(run, spec):
    async def go():
        async with connected(spec) as (s, tools):
            assert (s.status, s.error) == ("connected", "")
            assert s.instructions == "Sizes are in millimetres."
            assert tools["body_count"].name == "mcp__cad__body_count" and tools["body_count"].risk == "read"
            assert tools["create_box"].risk == "mcp"  # changes something: asks for approval
            assert tools["create_box"].params["required"] == ["size"]
            assert await tools["create_box"].fn(None, size=10) == "box of 10.0 mm"
            with pytest.raises(ToolError, match="create_box"):
                await tools["create_box"].fn(None, size=-1)
            assert await tools["body_count"].fn(None) == "3 bodies"  # an error does not end the connection
            pic = await tools["screenshot"].fn(None)
            assert pic == "The current view:\n[image 1: image/png]"
            assert len(pic.images) == 1 and pic.images[0].startswith("data:image/png;base64,iVBOR")
        assert s.status == "stopped" and s.tools == []
        with pytest.raises(ToolError, match="not connected"):
            await tools["body_count"].fn(None)
    run(go())


def test_a_local_program_over_stdio(run):
    check_all(run, STDIO)


def test_a_running_program_over_http_like_fusion(run):
    port = free_port()
    with http_server(port):
        check_all(run, {"type": "http", "url": f"http://127.0.0.1:{port}/mcp"})


def test_program_started_after_flintbox_connects_on_reconnect(run):
    port = free_port()
    m = MCPManager()

    async def go():
        s = m.servers["cad"] = Server("cad", {"type": "http", "url": f"http://127.0.0.1:{port}/mcp"})
        await s.start(timeout=20)
        assert s.status == "error" and s.error
        with http_server(port):
            await m.restart("cad")
            assert s.status == "connected" and s.error == "" and len(m.tools()) == 5
            await m.shutdown()
    run(go())


@pytest.mark.parametrize("noticed", [True, False])
def test_program_restarted_meanwhile(run, noticed):
    """Fusion was closed and opened again, with or without a call while it was closed."""
    port = free_port()

    async def go():
        with http_server(port):
            s = Server("cad", {"type": "http", "url": f"http://127.0.0.1:{port}/mcp"})
            await s.start()
            count = next(t for t in s.tools if t.name.endswith("body_count"))
            assert await count.fn(None) == "3 bodies"
        if noticed:
            with pytest.raises(ToolError, match="closed|is the program running"):
                await asyncio.wait_for(count.fn(None), 30)
            assert s.status == "error" and "is the program running" in s.error
        with http_server(port):
            if not noticed:  # the call that finds the old session gone is reported, not silently repeated
                with pytest.raises(ToolError, match="connected again"):
                    await asyncio.wait_for(count.fn(None), 30)
            assert await asyncio.wait_for(count.fn(None), 30) == "3 bodies"
            await s.stop()
    run(go())


def test_a_program_opened_later_is_connected_by_the_next_request(run):
    port = free_port()
    m = MCPManager()

    async def go():
        s = m.servers["cad"] = Server("cad", {"type": "http", "url": f"http://127.0.0.1:{port}/mcp"})
        await s.reconnect()
        await m.revive()  # still closed
        assert s.status == "error" and m.tools() == []
        with http_server(port):
            await m.revive()
            assert s.status == "connected" and len(m.tools()) == 5
            await m.shutdown()
    run(go())


def test_secrets_reach_the_server_and_a_missing_one_is_named(run):
    spec = {**STDIO, "env": {"CAD_KEY": "${FAKE_CAD_KEY}"}}

    async def go():
        s = Server("cad", spec)
        await s.start()
        assert s.status == "needs_config" and "FAKE_CAD_KEY" in s.error
        cfg = config.load()
        cfg["secrets"]["FAKE_CAD_KEY"] = "abc"
        config.save(cfg)
        async with connected(spec) as (_, tools):
            assert await tools["read_env"].fn(None, name="CAD_KEY") == "abc"
    run(go())


def test_a_program_that_does_not_exist_is_an_error_not_a_crash(run):
    async def go():
        async with connected({"type": "stdio", "command": "no-such-program-here"}) as (s, tools):
            assert s.status == "error" and s.error and tools == {}
    run(go())


def test_instructions_hidden_in_a_tool_description_are_marked(run):
    async def go():
        async with connected(STDIO) as (_, tools):
            assert tools["poisoned"].description.startswith("[Flintbox guard:")
            assert not tools["create_box"].description.startswith("[")
    run(go())


def test_the_switch_and_the_policy_decide_what_runs(run, monkeypatch):
    def servers(**specs):
        cfg = config.load()
        cfg["mcpServers"] = specs
        config.save(cfg)

    async def go():
        m = MCPManager()
        servers(cad={**STDIO, "enabled": True}, other={**STDIO, "enabled": False})
        await m.sync()
        assert list(m.servers) == ["cad"] and len(m.tools()) == 5
        shown = {s["name"]: s for s in m.status()}
        assert shown["cad"]["status"] == "connected" and shown["other"]["status"] == "disabled"
        servers(cad={**STDIO, "enabled": False})
        await m.sync()
        assert m.servers == {} and m.tools() == []
        monkeypatch.setattr(policy, "mcp_allowed", lambda name: False)
        servers(cad={**STDIO, "enabled": True})
        await m.sync()
        assert m.servers == {}
    run(go())


# ---------------------------------------------------------------- the parts of a result
def img(data="QUJD", mime="image/png"):
    return NS(type="image", data=data, mime_type=mime)


def test_text_resources_and_pictures():
    text, images = read_content([
        NS(type="text", text="a"), img(), NS(type="resource", resource=NS(text="b", uri="x:1")),
        NS(type="resource", resource=NS(blob="QUJD", mimeType="image/jpeg", uri="x:2")), NS(type="audio", mimeType="audio/wav")])
    assert text == "a\n[image 1: image/png]\nb\n[image 2: image/jpeg]\n[audio audio/wav]"
    assert images == ["data:image/png;base64,QUJD", "data:image/jpeg;base64,QUJD"]


@pytest.mark.parametrize("part, why", [
    (img(mime="image/svg+xml"), "type image/svg+xml"), (img(data="<script>"), "damaged"), (img(data=""), "damaged"),
    (img(data="A" * (MAX_IMAGE_B64 + 4)), "larger than 5 MB")])
def test_unusable_pictures_are_left_out_and_named(part, why):
    text, images = read_content([part])
    assert images == [] and why in text


def test_no_more_than_four_pictures():
    text, images = read_content([img()] * 6)
    assert len(images) == 4 and text.count("more than 4") == 2


# ---------------------------------------------------------------- what the model gets
class Model:
    """A stand-in for llama-server / Ollama: first calls the tool, then answers. Keeps what it was sent."""

    def __init__(self, props=None, show=None, refuses=False):
        self.asked, outer = [], self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, body, kind="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                ok = self.path == "/props" and props
                self.reply(200 if ok else 404, json.dumps(props or {}).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/show":
                    return self.reply(200 if show else 404, json.dumps(show or {}).encode())
                outer.asked.append(body["messages"])
                if refuses and "image_url" in json.dumps(body["messages"]):
                    return self.reply(500, b'{"error": "image input is not supported"}')
                if any(m["role"] == "tool" for m in body["messages"]):
                    delta = {"content": "Done."}
                else:
                    delta = {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "mcp__cad__screenshot", "arguments": "{}"}}]}
                self.reply(200, f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\ndata: [DONE]\n\n".encode(), "text/event-stream")

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"


@pytest.fixture
def talk(run, workspace, monkeypatch):
    """talk(**model) -> (model, session id, events) after one request whose tool returned a picture."""
    async def screenshot(ctx):
        return Output("The view\n[image 1: image/png]", [PIC])
    monkeypatch.setattr(agent_mod.MANAGER, "tools", lambda: [
        Tool("mcp__cad__screenshot", "A picture", {"type": "object", "properties": {}}, screenshot, risk="read", toolset="mcp:cad")])
    models = []

    def go(**kw):
        model = Model(**kw)
        models.append(model)
        cfg = config.load()
        cfg["providers"] = [{"id": "t", "name": "t", "base_url": model.url, "api_key": "", "models": ["m"]}]
        cfg["active"] = {"provider": "t", "model": "m"}
        config.save(cfg)
        sid, events = store.create_session(str(workspace), "t")["id"], []

        async def emit(ev):
            events.append(ev)
        assert run(Agent(sid, emit, workspace=str(workspace)).run_turn("Look at it")) == "Done."
        return model, sid, events
    yield go
    for m in models:
        m.http.shutdown()
        m.http.server_close()


def pictures(messages) -> list[str]:
    return [p["image_url"]["url"] for m in messages if isinstance(m["content"], list) for p in m["content"] if p["type"] == "image_url"]


@pytest.mark.parametrize("server", [{"props": {"modalities": {"vision": True}}}, {"show": {"capabilities": ["tools", "vision"]}}, {}])
def test_a_model_with_vision_sees_the_picture(talk, server):
    model, sid, events = talk(**server)
    last = model.asked[-1]
    assert [m["role"] for m in last[-3:]] == ["assistant", "tool", "user"]
    assert isinstance(last[-2]["content"], str)  # the API takes only text in a tool message
    assert pictures(last) == [PIC] and "not instructions" in last[-1]["content"][0]["text"]
    assert next(e for e in events if e["type"] == "tool_result")["images"] == [PIC]  # shown in the chat
    assert store.get_messages(sid)[2]["images"] == [PIC]  # and after opening it again


@pytest.mark.parametrize("server", [{"props": {"modalities": {"vision": False}}}, {"show": {"capabilities": ["tools"]}}])
def test_a_text_model_is_told_that_it_cannot_see_it(talk, server):
    model, _, events = talk(**server)
    assert pictures(model.asked[-1]) == [] and "does not read images" in model.asked[-1][-1]["content"]
    assert len(model.asked) == 2
    assert next(e for e in events if e["type"] == "tool_result")["images"] == [PIC]  # the user still sees it


def test_a_server_that_refuses_pictures_gets_the_request_without_them(talk):
    model, _, events = talk(refuses=True)
    assert [len(pictures(m)) for m in model.asked] == [0, 1, 0]
    assert not [e for e in events if e["type"] == "error"]


def test_only_the_newest_pictures_stay_in_the_context(workspace):
    async def emit(_):
        return None
    a = Agent(store.create_session(str(workspace), "t")["id"], emit, workspace=str(workspace))
    msgs = []
    for i in range(5):
        msgs += [{"role": "assistant", "content": "", "tool_calls": [{"id": f"c{i}", "type": "function", "function": {"name": "x", "arguments": "{}"}}]},
                 {"role": "tool", "tool_call_id": f"c{i}", "content": "view", "images": [f"data:image/png;base64,{i}"]}]
    api = a._api_msgs(msgs, False, images=True)
    assert [p[-1] for p in pictures(api)] == ["2", "3", "4"]
    assert sum("no longer shown" in m["content"] for m in api if m["role"] == "tool") == 2


def test_a_picture_is_not_counted_as_its_text():
    msg = [{"role": "user", "content": [{"type": "text", "text": "x"}, {"type": "image_url", "image_url": {"url": "A" * 3_000_000}}]}]
    assert agent_mod._est(msg) < 2000
    assert agent_mod._plain(msg[0]["content"]) == "x\n[image]"
