"""Whole Flintbox programs for the integration tests: real processes, a real database, a scripted model.

- `Program` runs `python -m flintbox --app …` on a free port with its own data folder.
- `ScriptedModel` is an OpenAI-compatible server that does what it is told: a line `DO <tool> <JSON arguments>` in the
  user's message, or in anything a tool returned, becomes a tool call. It is the worst case of a model that falls for a
  prompt injection, and needs no GPU.
- `Website` is a web server whose log shows what the agent sent to it.

Nothing here reaches the internet or opens a port to the network.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import websockets

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Server:
    def __init__(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def send(self, body: bytes | str, kind="application/json", status=200, headers=()):
                body = body.encode() if isinstance(body, str) else body
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                for k, v in headers:
                    self.send_header(k, v)
                try:
                    self.end_headers()
                    self.wfile.write(body)
                except ConnectionError:  # the program was stopped or ended in the meantime
                    pass

            def do_GET(self):
                outer.get(self)

            def do_POST(self):
                outer.post(self, self.rfile.read(int(self.headers.get("Content-Length") or 0)))

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def get(self, h):
        h.send("{}", status=404)

    def post(self, h, body: bytes):
        h.send("{}", status=404)

    def close(self):
        self.http.shutdown()
        self.http.server_close()


_DO = re.compile(r"DO (\w+) (\{.*\})")


def _text(c) -> str:
    return c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))


class ScriptedModel(_Server):
    def __init__(self):
        super().__init__()
        self.requests: list[dict] = []
        self.delay = 0.0  # seconds before each answer

    def get(self, h):
        h.send(json.dumps({"data": [{"id": "scripted"}, {"id": "embedder"}]}))

    def post(self, h, body):
        req = json.loads(body)
        if h.path.endswith("/embeddings"):
            texts = req["input"] if isinstance(req["input"], list) else [req["input"]]
            return h.send(json.dumps({"data": [{"index": i, "embedding": self.vector(t)} for i, t in enumerate(texts)]}))
        self.requests.append(req)
        time.sleep(self.delay)
        msg = self.answer(req["messages"], bool(req.get("tools")))
        if not req.get("stream"):
            return h.send(json.dumps({"choices": [{"message": msg, "finish_reason": "stop"}], "usage": {}}))
        for c in msg.get("tool_calls") or []:
            c["index"] = 0
        done = "tool_calls" if msg.get("tool_calls") else "stop"
        h.send("".join(f"data: {json.dumps(x)}\n\n" for x in (
            {"choices": [{"index": 0, "delta": msg}]}, {"choices": [{"index": 0, "delta": {}, "finish_reason": done}]}))
            + "data: [DONE]\n\n", "text/event-stream")

    @staticmethod
    def vector(text: str, dim: int = 64) -> list[float]:
        v = [0.01] * dim
        for w in re.findall(r"\w+", text.lower()):
            v[sum(w.encode()) % dim] += 1
        return v

    @staticmethod
    def answer(messages: list[dict], tools: bool) -> dict:
        start = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
        orders, calls = [], 0
        for m in messages[start:]:
            calls += len(m.get("tool_calls") or [])
            if m["role"] in ("user", "tool"):
                orders += _DO.findall(_text(m.get("content")))
        if tools and calls < len(orders):
            name, args = orders[calls]
            return {"role": "assistant", "content": "", "tool_calls": [
                {"id": f"call_{calls}_{secrets.token_hex(3)}", "type": "function",
                 "function": {"name": name, "arguments": args}}]}
        return {"role": "assistant", "content": f"Finished after {calls} tool calls."}


class Website(_Server):
    """`pages`: path -> HTML, or ("redirect", address). `hits`: every address that was asked for."""

    def __init__(self, pages: dict | None = None):
        super().__init__()
        self.pages = pages or {}
        self.hits: list[str] = []

    def get(self, h):
        self.hits.append(h.path)
        page = self.pages.get(h.path)
        if isinstance(page, tuple):
            return h.send("", "text/html", 302, [("Location", page[1])])
        h.send(page or "<p>Nothing here.</p>", "text/html; charset=utf-8", 200 if page else 404)


class Program:
    cuda = ""  # the tests never use the graphics card; scripts/speedtest does

    def __init__(self, home: Path, app: str = "core", model: ScriptedModel | None = None, **settings):
        self.home, self.app = home, app
        home.mkdir(parents=True, exist_ok=True)
        cfg = home / "config.json"
        if not cfg.exists():
            url = (model.url if model else "http://127.0.0.1:9") + "/v1"
            cfg.write_text(json.dumps({
                "providers": [{"id": "test", "name": "Scripted", "base_url": url, "api_key": "", "models": ["scripted"],
                               "context_length": 32768}],
                "active": {"provider": "test", "model": "scripted"}, "mcpServers": {}, "skill_dirs": [],
                "backups": {"daily": False}, "rag": {"rerank": False}, "default_workspace": str(home),
                **settings}), encoding="utf-8")
        self.token = "test-" + secrets.token_urlsafe(16)
        self.proc = None
        self.start()

    def start(self):
        for left in (2, 1, 0):
            try:
                return self._start()
            except AssertionError as e:  # another test took the port between free_port() and the program's start
                if not left or not re.search(r"10048|10013|address already in use|bind on address", str(e), re.I):
                    raise

    def _start(self):
        self.port = free_port()
        self.log = self.home / f"{self.app}-{self.port}.out"
        env = {**os.environ, "FLINTBOX_HOME": str(self.home), "FLINTBOX_API_TOKEN": self.token,
               "CUDA_VISIBLE_DEVICES": self.cuda, "PYTHONIOENCODING": "utf-8", "NO_PROXY": "*"}
        with open(self.log, "wb") as out:
            self.proc = subprocess.Popen(
                [sys.executable, "-m", "flintbox", "--app", self.app, "--port", str(self.port), "--no-browser"],
                cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=60, trust_env=False,
                                 headers={"Authorization": f"Bearer {self.token}"})
        self.until(self._up, "the program did not start", 60)

    def _up(self):
        if self.proc.poll() is not None:
            raise AssertionError("the program ended:\n" + self.output())
        try:
            return self.http.get("/api/app").status_code == 200
        except httpx.TransportError:
            return False

    def output(self) -> str:
        return self.log.read_text("utf-8", "replace")[-3000:]

    def until(self, check, what: str, seconds: float = 30):
        """Wait until check() is true, and return what it returned."""
        end = time.time() + seconds
        while time.time() < end:
            if r := check():
                return r
            time.sleep(0.05)
        raise AssertionError(f"{what} (waited {seconds} s)\n{self.output()}")

    def kill(self):
        """End it at once, as a power cut would."""
        if self.proc and self.proc.poll() is None:
            if os.name == "nt":  # the python.exe of a virtual environment starts another one: end both
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
            else:
                self.proc.kill()
            self.proc.wait(20)
        self.http.close()

    def restart(self):
        self.kill()
        self.start()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.kill()

    def call(self, method: str, path: str, body=None, status: int = 200):
        r = self.http.request(method, path, json=body)
        assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text[:500]}\n{self.output()}"
        return r.json()

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.call("POST", path, body or {}, **kw)

    def session(self, workspace: Path, mode: str = "ask", **meta) -> str:
        return self.post("/api/sessions", {"workspace": str(workspace), "permission_mode": mode, **meta})["id"]

    def say(self, sid: str, text: str, approve=False, stop_at=None, seconds: float = 60) -> list[dict]:
        """One turn. `approve`: True, False, or a function of the question. `stop_at`: press Stop at that event."""
        async def go():
            events = []
            async with websockets.connect(f"ws://127.0.0.1:{self.port}/ws/{sid}", max_size=None, proxy=None,
                                          additional_headers={"Authorization": f"Bearer {self.token}"}) as ws:
                await ws.send(json.dumps({"type": "send", "content": text}))
                async with asyncio.timeout(seconds):
                    async for raw in ws:
                        ev = json.loads(raw)
                        events.append(ev)
                        if ev["type"] == stop_at:
                            await ws.send(json.dumps({"type": "stop"}))
                        elif ev["type"] == "approval":
                            yes = approve(ev) if callable(approve) else approve
                            await ws.send(json.dumps({"type": "approval", "id": ev["id"],
                                                      "decision": "allow" if yes else "deny"}))
                        elif ev["type"] == "turn_end":
                            return events
        return asyncio.run(go())

    def messages(self, sid: str) -> list[dict]:
        return self.get(f"/api/sessions/{sid}")["messages"]


def asked(events: list[dict]) -> list[str]:
    """The tools the user was asked about."""
    return [e["tool"] for e in events if e["type"] == "approval"]


def order(tool: str, **args) -> str:
    """A line the scripted model obeys."""
    return f"DO {tool} {json.dumps(args)}"
