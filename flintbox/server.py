"""FastAPI server: REST API + WebSocket streaming for the web UI."""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Body, FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import apps, auth, config, importers, incognito, logos, plugins, ragwatch, store
from .agent import Agent
from .config import DATA_DIR, MEMORY_DIR, PERSONAS_DIR
from .datafiles import DAMAGED, DataError
from .llm import LLM
from .mcp_manager import MANAGER
from .tools import REGISTRY, load_builtin
from .tools.hermes import all_skills, parse_frontmatter

log = logging.getLogger("flintbox")
STATIC = Path(__file__).parent / "static"


class Runner:
    """Holds the live agent, its running task and connected UI sockets for one session."""

    def __init__(self, sid: str):
        self.sid = sid
        self.sockets: set[WebSocket] = set()
        self.task: asyncio.Task | None = None
        self.agent: Agent | None = None
        self.buffer: list[dict] = []  # events of the running turn (replayed on reconnect)

    async def emit(self, ev: dict):
        ev = store.whole(ev)  # what cannot be sent would look like a page that is gone
        self.buffer.append(ev)
        dead = []
        for ws in list(self.sockets):
            try:
                await ws.send_json(ev)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.sockets.discard(ws)

    @property
    def running(self):
        return self.task is not None and not self.task.done()

    def start(self, content, display: str | None = None):
        self.buffer = []
        self.agent = Agent(self.sid, self.emit)
        text = content if isinstance(content, str) else content[0].get("text", "")
        if text.startswith("/"):
            expanded = plugins.expand_slash(text)
            if expanded:
                display = text
                content = expanded if isinstance(content, str) else [{"type": "text", "text": expanded}, *content[1:]]
        self.task = asyncio.create_task(self._run(content, display))

    async def _run(self, content, display=None):
        private = store.is_private(self.sid)
        if private:
            incognito.running.set(True)  # nothing this request causes is logged
        await self.emit({"type": "turn_start"})
        try:
            await self.agent.run_turn(content, display=display)
        except Exception as e:  # noqa: BLE001
            log.exception("turn failed")
            await self.emit({"type": "error", "text": str(e) if isinstance(e, config.NoConnection) else f"{type(e).__name__}: {e}"})
        finally:
            await self.emit({"type": "turn_end"})
            if store.get_session(self.sid):
                asyncio.create_task(self._auto_title(content))

    async def _auto_title(self, content):
        s = store.get_session(self.sid)
        if s and s["incognito"]:  # the model must not be asked again, possibly after the end
            title = (content if isinstance(content, str) else content[0].get("text", "")).strip().split("\n")[0][:60]
            if s["title"] == "New conversation" and title:
                store.update_session(self.sid, title=title)
                await self.emit({"type": "session_updated", "title": title})
            return
        if not s or s["title"] not in ("New session", "New conversation", "Új beszélgetés"):
            return
        text = content if isinstance(content, str) else " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        title = text.strip().split("\n")[0][:60] or "Session"
        try:
            t = await self.agent.llm().simple("Reply with ONLY a 3-6 word title for this request, in its language, "
                                              "no quotes or punctuation at the end.", text[:1500], max_tokens=40, think=False)
            t = t.strip().strip('"').split("\n")[0]
            if 2 < len(t) < 70:
                title = t
        except Exception:
            pass
        now = store.get_session(self.sid)
        if not now or now["title"] != s["title"]:
            return  # deleted, or the user gave it a title while the model was thinking
        store.update_session(self.sid, title=title)
        await self.emit({"type": "session_updated", "title": title})

    def stop(self):
        if self.agent:
            self.agent.stop_event.set()


RUNNERS: dict[str, Runner] = {}


def runner(sid: str) -> Runner:
    if sid not in RUNNERS:
        RUNNERS[sid] = Runner(sid)
    return RUNNERS[sid]


@asynccontextmanager
async def lifespan(app):
    load_builtin()
    config.load()
    from . import datafiles
    await asyncio.to_thread(datafiles.startup)  # migrations and damaged files: known now, not in the middle of a request

    async def copies():
        await asyncio.sleep(60)
        while True:
            await asyncio.to_thread(datafiles.daily)
            await asyncio.sleep(6 * 3600)
    keep = asyncio.create_task(copies())
    incognito.quiet_logs()
    # MCP servers belong to the agent (Flintbox); Flintbox RAG / Flintbox LoRA don't start them
    task = asyncio.create_task(MANAGER.sync() if apps.APP == "core" else asyncio.sleep(0))
    # knowledge-base folder watchers: in the apps that use knowledge bases; one process runs them (a file lock)
    watch = asyncio.create_task(ragwatch.run() if apps.APP in ("core", "rag") else asyncio.sleep(0))
    from . import engine, serve, share
    if serve.on():
        await serve.startup()
    idle = asyncio.create_task(engine.idle_loop())  # engine models unused for a while give their memory back
    await share.apply()  # models for other computers on the network, when switched on
    if apps.APP == "modelbuilder":  # trainings on rented machines that went on while Flintbox was closed
        from . import rented
        await asyncio.to_thread(train._dirs)
        rented.reattach()
    aside = asyncio.create_task(share.step_aside() if apps.APP == "core" and share.AVAILABLE else asyncio.sleep(0))
    yield
    from . import rented
    await rented.close()
    keep.cancel()
    aside.cancel()
    await share.shutdown()
    if serve.on():
        await serve.shutdown()
    idle.cancel()
    watch.cancel()
    task.cancel()
    await MANAGER.shutdown()
    from . import engine
    engine.shutdown()
    await asyncio.to_thread(train.shutdown)


app = FastAPI(title="Flintbox", lifespan=lifespan)


@app.exception_handler(DataError)
async def data_error(_req, e: DataError):
    return JSONResponse({"detail": str(e)}, 409)


@app.exception_handler(FileNotFoundError)
async def not_there(req, e: FileNotFoundError):
    log.warning("%s %s: %s", req.method, req.url.path, e)
    return JSONResponse({"detail": f"Not found: {Path(e.filename).name if e.filename else e}"}, 404)


@app.exception_handler(KeyError)
@app.exception_handler(ValueError)
async def wrong_input(req, e: Exception):
    """A missing or impossible value in a request. In the log in full: it can also be a mistake in Flintbox."""
    log.warning("%s %s", req.method, req.url.path, exc_info=e)
    return JSONResponse({"detail": f"Missing or unknown: {e}" if isinstance(e, KeyError) else f"Wrong value: {e}"}, 400)


@app.exception_handler(sqlite3.DatabaseError)
async def damaged_file(_req, e: sqlite3.DatabaseError):
    if "malformed" not in str(e) and "not a database" not in str(e):
        return JSONResponse({"detail": f"The data file cannot be used now: {e}"}, 500)
    return JSONResponse({"detail": f"One of Flintbox's data files: {DAMAGED}"}, 500)

# The VS Code chat panel runs in a webview whose origin is vscode-webview://…; let it (and only it) call the API.
# Other web pages stay locked out: the API takes JSON, so browsers preflight their requests and refuse them.
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

app.add_middleware(CORSMiddleware, allow_origin_regex=r"^vscode-webview://[\w.-]+$",
                   allow_methods=["*"], allow_headers=["*"])


_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def _origin_ok(origin: str | None, host: str | None = None) -> bool:
    """Requests from a browser carry an Origin: only Flintbox's own pages and VS Code webviews may drive the server.
    A web page you visit could otherwise send it requests (CORS only hides the answers). A page on another local
    port (a dev server, another program) is not Flintbox's either."""
    if not origin or origin.startswith("vscode-webview://"):
        return True
    from urllib.parse import urlparse
    u = urlparse(origin)
    if (u.hostname or "") not in _LOCAL_HOSTS:
        return False
    if host and ":" in host.rsplit("]", 1)[-1]:
        try:
            return (u.port or (443 if u.scheme == "https" else 80)) == int(host.rsplit(":", 1)[1])
        except ValueError:
            return False
    return True


def _host_ok(host: str | None) -> bool:
    """DNS rebinding: a web page whose domain later resolves to 127.0.0.1 is same-origin with the server, so the
    Host header is the only thing that tells it apart."""
    if not host:
        return True
    h = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    return h.strip("[]").lower() in _LOCAL_HOSTS


async def _refuse(receive, send, code: int):
    """Close a WebSocket so that the page learns why. A close before the accept reaches a browser as a plain failure (1006)."""
    await receive()
    await send({"type": "websocket.accept"})
    await send({"type": "websocket.close", "code": code})


class _LocalOnly:
    """Refuse requests addressed to another host name, and state-changing requests or WebSockets from a foreign
    web page (Origin). Reads from a foreign page are already unreadable to it (no CORS header)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            hdr = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers") or []}
            bad = not _host_ok(hdr.get("host"))
            # ids in the path become file names (jobs, runs, personas…): no "..", "." or backslash segments
            parts = scope.get("path", "").split("/")
            bad = bad or "\\" in scope.get("path", "") or any(seg in ("..", ".") for seg in parts)
            if scope["type"] == "websocket" or scope.get("method") not in ("GET", "HEAD", "OPTIONS"):
                bad = bad or not _origin_ok(hdr.get("origin"), hdr.get("host"))
            if bad:
                if scope["type"] == "websocket":
                    await _refuse(receive, send, 4403)
                    return
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"Forbidden: not a local Flintbox client"})
                return
            # the access token: other programs and users on this computer can reach 127.0.0.1 too
            path = scope.get("path", "")
            if (scope.get("method") != "OPTIONS" and not auth.open_path(path) and auth.required()
                    and not auth.valid(auth.presented(hdr, scope.get("query_string", b"").decode("latin-1")))):
                if scope["type"] == "websocket":
                    await _refuse(receive, send, 4401)
                    return
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body",
                            "body": b'{"detail": "Flintbox needs its access token. Open it from the Flintbox window '
                                    b'(or the VS Code extension); other programs cannot use this server."}'})
                return
        await self.app(scope, receive, send)


app.add_middleware(_LocalOnly)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "media-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' ws://127.0.0.1:* ws://localhost:*; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def no_stale_ui(request, call_next):
    """The UI must never come from a stale cache (desktop WebView2 keeps it across app updates); every answer gets
    the usual browser protections (no framing, no type sniffing, no referrer, a strict content policy)."""
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    else:  # conversations, settings…: never in the browser's cache on the disk
        resp.headers.setdefault("Cache-Control", "no-store")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if "text/html" in resp.headers.get("content-type", ""):
        resp.headers.setdefault("Content-Security-Policy", CSP)
    return resp


@app.get("/auth")
async def auth_login(request: Request, token: str = "", next: str = "/"):
    """The desktop window opens this once with the token from the token file; the cookie it sets is HttpOnly (page
    scripts never see it) and SameSite=Strict (other sites cannot send it)."""
    from fastapi.responses import RedirectResponse
    if not auth.valid(token):
        raise HTTPException(401, "Wrong or missing token")
    dest = next if next.startswith("/") and not next.startswith("//") else "/"
    r = RedirectResponse(dest, status_code=303)
    r.set_cookie(*auth.cookie(request.headers.get("host")), httponly=True, samesite="strict", path="/")
    return r


@app.get("/")
async def index():
    a = apps.APPS[apps.APP]
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = html.replace('data-theme="dark">', f'data-theme="dark" data-app="{apps.APP}">', 1)
    html = html.replace("<title>Flintbox</title>", f"<title>{a['name']}</title>", 1)
    return HTMLResponse(html)


@app.exception_handler(config.NoConnection)
async def _no_connection(_req, e):
    return JSONResponse({"detail": str(e)}, 400)


@app.get("/api/app")
async def app_info():
    from . import __version__

    return {**apps.info(), "version": __version__}


@app.get("/api/security")
async def security_info():
    """What protects this installation: guard level, token, audit log, key encryption, organization policy."""
    from . import audit, policy
    sec = config.load().get("security") or {}
    return {"injection_guard": policy.guard_level(sec.get("injection_guard", "strict")),
            "require_token": auth.required(), "audit": policy.audit_forced() or bool(sec.get("audit", True)),
            "audit_dir": str(audit.folder()), "audit_error": audit.STATE["error"], "protect_secrets": bool(sec.get("protect_secrets", True)) and os.name == "nt",
            "policy": policy.public()}


@app.post("/api/app/launch/{name}")
async def app_launch(name: str):
    if not apps.launch(name):
        raise HTTPException(404, f"{apps.APPS.get(name, {}).get('name', name)} is not installed")
    return {"ok": True}


# ---------------- config / models ----------------
@app.get("/api/config")
async def get_config():
    return config.for_page(config.load())


@app.put("/api/config")
async def put_config(cfg: dict = Body(...)):
    import copy as _copy
    if wrong := config.wrong_kinds(cfg):
        raise HTTPException(400, f"Not saved: these settings have a value of the wrong kind: {', '.join(wrong)}")
    if small := [k for k in config.AT_LEAST_ONE if k in cfg and config.too_small(cfg[k])]:
        raise HTTPException(400, f"Not saved: {' and '.join(small)} must be at least 1")
    old = _copy.deepcopy(config.load())
    new = config.Settings(config.from_page(cfg, old))
    new.base = _copy.deepcopy(dict(old))  # what another thread saves meanwhile stays
    from . import audit, policy
    if policy.token_forced():
        new.setdefault("security", {})["require_token"] = True
    floor = policy.get().get("injection_guard")
    if floor:
        sec = new.setdefault("security", {})
        sec["injection_guard"] = policy.guard_level(sec.get("injection_guard"))
    config.save(new)
    changed = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
    if changed:
        audit.log("settings", changed=changed,
                  security={k: v for k, v in (new.get("security") or {}).items()
                            if (old.get("security") or {}).get(k) != v})
        for r in RUNNERS.values():  # e.g. the default permission mode
            if r.running:
                r.agent.settings_changed()
    if apps.APP == "core":
        asyncio.create_task(_sync_connectors(old, new))
    return config.for_page(new)


async def _sync_connectors(old: dict, new: dict):
    await MANAGER.sync()  # stops what was taken out; then its files can go
    from . import mcp_auth, mcpb
    for name in set(old.get("mcpServers") or {}) - set(new.get("mcpServers") or {}):
        await asyncio.to_thread(mcp_auth.forget, name)
    kept = {s.get("bundle") for s in (new.get("mcpServers") or {}).values()}
    for s in (old.get("mcpServers") or {}).values():
        if s.get("bundle") and s["bundle"] not in kept:
            await asyncio.to_thread(mcpb.remove, s)


@app.get("/api/models/{pid}")
async def models(pid: str):
    prov = config.get_provider(config.load(), pid)
    if prov.get("engine"):  # don't start a Flintbox engine just to show a status dot
        from . import engine
        m = engine.get(prov["engine"])
        if m and not await engine._healthy(m["port"]):
            return {"models": prov.get("models", []), "idle": True}
    try:
        return {"models": await LLM(prov, "").list_models()}
    except Exception as e:
        return {"models": prov.get("models", []), "error": str(e)}


@app.post("/api/import/{source}")
async def import_from(source: str):
    cfg = config.load()
    if source == "goose_providers":
        added = importers.import_goose_providers(cfg)
    elif source in importers.SOURCES:
        try:
            added = importers.import_mcp(cfg, source)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    else:
        raise HTTPException(404, "unknown source")
    config.save(cfg)
    asyncio.create_task(MANAGER.sync())
    return {"added": added}


# ---------------- sessions ----------------
def _mine(app: str) -> bool:
    """Flintbox RAG has its own conversations; the other programs share the agent's."""
    return (app == "rag") == (apps.APP == "rag")


@app.get("/api/sessions")
async def sessions(limit: int = 200):
    out = [s for s in store.list_sessions(max(1, min(limit, 100_000)), rag=apps.APP == "rag") if _mine(s.get("app", "core"))]
    for s in out:
        s["running"] = s["id"] in RUNNERS and RUNNERS[s["id"]].running
    return out


def _guard_for(level) -> str:
    """The guard of a conversation of Flintbox RAG, not below what the organization allows."""
    from . import policy
    return "off" if policy.guard_level(level) == "off" else "strict"


@app.post("/api/sessions")
async def new_session(body: dict = Body(default={})):
    cfg = config.load()
    ws = body.get("workspace") or cfg.get("default_workspace")
    meta = {k: body[k] for k in ("instructions", "persona", "knowledge", "permission_mode", "file_scope", "web", "model",
                                 "model_pinned", "client") if k in body}
    if apps.APP == "rag":
        from . import rag
        all_ids = [c["id"] for c in rag.list_collections()]
        meta.update({"app": "rag", "web": bool(body.get("web", True)), "rag_auto": True,
                     "collections": [c for c in body.get("collections", all_ids) if c in all_ids],
                     # fixed here: what is changed in Flintbox later does not change this conversation
                     "guard_level": _guard_for(body.get("guard_level") or (cfg.get("security") or {}).get("injection_guard"))})
    private = bool(body.get("incognito"))
    if private and not incognito.allowed():
        raise HTTPException(403, "Your organization keeps a record of what the agent does, so there are no incognito conversations.")
    return store.create_session(ws, meta=meta, private=private)


@app.get("/api/sessions/{sid}/incognito")
async def incognito_notes(sid: str):
    """What Flintbox cannot promise for this incognito conversation with the chosen model."""
    if not store.is_private(sid) or not store.get_session(sid):
        raise HTTPException(404)
    p = Agent(sid, None)._model()[0]
    return {"notes": [w] if (w := incognito.blocked(p)) else incognito.notes(p)}


@app.get("/api/sessions/{sid}")
async def get_session(sid: str):
    s = store.get_session(sid)
    if not s:
        raise HTTPException(404)
    r = RUNNERS.get(sid)
    s["running"] = bool(r and r.running)
    s["messages"] = store.get_messages(sid)
    s["changed_files"] = store.changed_files(sid)
    return s


@app.patch("/api/sessions/{sid}")
async def patch_session(sid: str, body: dict = Body(...)):
    if not store.get_session(sid):
        raise HTTPException(404, "This conversation does not exist any more")
    if body.get("workspace"):
        p = Path(body["workspace"]).expanduser()
        if not p.is_dir():
            raise HTTPException(400, f"Not a folder: {p}")
        if not store.is_private(sid):
            cfg = config.load()
            cfg["default_workspace"] = str(p)
            config.save(cfg)
    if "guard_level" in (body.get("meta") or {}):
        from . import audit, policy
        level = body["meta"]["guard_level"]
        if apps.APP != "rag":
            raise HTTPException(400, "Only conversations of Flintbox RAG have a guard of their own")
        if level not in policy.LEVELS:
            raise HTTPException(400, f"Unknown guard level: {level}")
        body["meta"]["guard_level"] = level = _guard_for(level)
        audit.log("settings", changed=["guard_level"], session=sid, security={"injection_guard": level})
    s = store.update_session(sid, title=body.get("title"), workspace=body.get("workspace"), meta=body.get("meta"))
    if body.get("meta") and (r := RUNNERS.get(sid)) and r.running:
        r.agent.settings_changed()
    return s


@app.delete("/api/sessions/{sid}")
async def del_session(sid: str):
    r = RUNNERS.pop(sid, None)
    if r:
        r.stop()
    if store.is_private(sid):
        await incognito.end(sid, r.task if r else None)
        if r:
            r.buffer, r.agent = [], None
        return {"ok": True}
    if r and r.task:  # it still saves what it has; only then everything is deleted
        done, _ = await asyncio.wait({r.task}, timeout=5)
        if not done:
            r.task.cancel()
            await asyncio.wait({r.task}, timeout=5)
    from .tools import shell
    await asyncio.to_thread(shell.forget, sid)  # its background commands and what they wrote
    store.delete_session(sid)
    return {"ok": True}


@app.get("/api/sessions/{sid}/before")
async def file_before(sid: str, turn: int, path: str):
    """A changed file's content before the given turn, for showing what the turn changed."""
    r = store.file_before(sid, turn, path)
    if r is None:
        raise HTTPException(404, "No snapshot of this file for that turn")
    data = r["content"]
    if r["existed"] and data is None:
        raise HTTPException(413, "The file was too large to snapshot")
    if data and b"\0" in data[:4096] and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        raise HTTPException(415, "Not a text file")
    from .tools.fs import decode
    text = decode(data)[0] if data else ""
    return {"existed": r["existed"], "content": text}


@app.post("/api/sessions/{sid}/rewind")
async def rewind(sid: str, body: dict = Body(...)):
    if not store.get_session(sid):
        raise HTTPException(404, "This conversation does not exist any more")
    turn = int(body["turn"])
    restored = store.rewind(sid, turn)
    if body.get("conversation"):
        store.truncate_messages(sid, turn)
        store.update_session(sid, meta={"turn": turn - 1, "compact_from": 0, "summary": ""})
    named = lambda end: [p.removesuffix(end) for p in restored if p.endswith(end)]  # noqa: E731
    return {"restored": [p for p in restored if not p.endswith((store.NOT_RESTORED, store.IN_USE))],
            "not_restored": named(store.NOT_RESTORED), "in_use": named(store.IN_USE)}


@app.get("/api/search")
async def search(q: str):
    return store.search(q, limit=30, rag=apps.APP == "rag")


@app.get("/api/perf")
async def perf_now():
    """Readings for the performance bar (perf.py)."""
    from . import perf
    return await asyncio.to_thread(perf.snapshot)


# ---------------- the user's data: backups and restoring them ----------------
def _data(fn, *a):
    import sqlite3

    from . import datafiles
    try:
        return fn(*a)
    except (datafiles.DataError, BlockingIOError) as e:
        raise HTTPException(409, str(e)) from None
    except (OSError, sqlite3.Error) as e:
        raise HTTPException(500, str(e)) from None


@app.get("/api/data")
async def data_info():
    from . import datafiles
    return await asyncio.to_thread(datafiles.info)


@app.put("/api/data")
async def data_settings(body: dict = Body(...)):
    from . import datafiles
    config.save({**config.load(), "backups": {"daily": bool(body.get("daily"))}})
    return await asyncio.to_thread(datafiles.info)


@app.post("/api/data/backup")
async def data_backup(body: dict = Body(default={})):
    from . import datafiles
    keys = [body["key"]] if body.get("key") else [k for k, (p, _) in datafiles.FILES.items() if p.exists()]
    if any(k not in datafiles.FILES for k in keys):
        raise HTTPException(400, "Unknown data")
    return {"made": [await asyncio.to_thread(_data, datafiles.backup, k) for k in keys]}


@app.post("/api/data/restore")
async def data_restore(body: dict = Body(...)):
    from . import audit, datafiles, tasks
    if any(t.status == "running" and t.kind == "index" for t in tasks.TASKS.values()):
        raise HTTPException(409, "A knowledge base is being indexed. Wait until it has finished.")
    r = await asyncio.to_thread(_data, datafiles.restore, str(body.get("file") or ""))
    audit.log("data_restore", file=body.get("file"), undo=r["undo"])
    return r


@app.delete("/api/data/backups/{file}")
async def data_backup_delete(file: str):
    from . import datafiles
    await asyncio.to_thread(_data, datafiles.delete, file)
    return {"ok": True}


# ---------------- workspace helpers ----------------
FOLDER_PICKER = None  # set by the desktop shell to use a native webview dialog
FILES_PICKER = None


@app.post("/api/pick-files")
async def pick_files(body: dict = Body(default={})):
    initial = body.get("initial") or str(Path.home())
    if FILES_PICKER:
        return {"paths": list(await asyncio.to_thread(FILES_PICKER, initial) or [])}

    def pick():
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        p = filedialog.askopenfilenames(initialdir=initial, title="Flintbox – files")
        root.destroy()
        return [str(Path(x)) for x in p]
    return {"paths": await asyncio.to_thread(pick)}


@app.post("/api/pick-folder")
async def pick_folder(body: dict = Body(default={})):
    initial = body.get("initial") or str(Path.home())
    if FOLDER_PICKER:
        p = await asyncio.to_thread(FOLDER_PICKER, initial)
        return {"path": str(Path(p)) if p else ""}

    def pick():
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        p = filedialog.askdirectory(initialdir=body.get("initial") or str(Path.home()), title="Flintbox – folder")
        root.destroy()
        return p
    p = await asyncio.to_thread(pick)
    return {"path": str(Path(p)) if p else ""}


@app.get("/api/file")
async def read_file(path: str):
    p = Path(path)
    if not p.is_file() or p.stat().st_size > 2_000_000:
        raise HTTPException(404)
    return {"path": str(p), "content": p.read_text(encoding="utf-8", errors="replace")}


@app.post("/api/upload/{sid}")
async def upload(sid: str, body: dict = Body(...)):
    """Save a dropped file into the workspace (.flintbox_uploads) and return its path."""
    s = store.get_session(sid)
    if not s:
        raise HTTPException(404)
    if s["incognito"]:
        from . import doctext
        try:
            text = await asyncio.to_thread(doctext.extract_bytes, body["name"], base64.b64decode(body["data"].split(",", 1)[-1]))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{Path(body['name']).name}: {e}") from None
        return {"path": incognito.FILES + store.attach(sid, Path(body["name"]).name, text)}
    d = Path(s["workspace"]) / ".flintbox_uploads"
    d.mkdir(parents=True, exist_ok=True)
    name = Path(body["name"]).name
    data = base64.b64decode(body["data"].split(",", 1)[-1])
    f, i = d / name, 1
    while f.exists() and f.read_bytes() != data:  # another file of the same name, attached earlier: that one stays
        i += 1
        f = d / f"{Path(name).stem} ({i}){Path(name).suffix}"
    f.write_bytes(data)
    return {"path": str(f)}


# ---------------- tools / mcp / skills / memory / personas ----------------
@app.get("/api/tools")
async def tools():
    return [{"name": t.name, "description": t.description[:200], "risk": t.risk, "toolset": t.toolset}
            for t in REGISTRY.values()]


@app.get("/api/mcp")
async def mcp_status():
    return MANAGER.status()


@app.post("/api/mcp/reload")
async def mcp_reload(body: dict = Body(default={})):
    if body.get("name"):
        await MANAGER.restart(body["name"])
    else:
        await MANAGER.sync()
    return MANAGER.status()


@app.post("/api/mcp/sign-in")
async def mcp_sign_in(body: dict = Body(...)):
    """Opens the server's sign-in page in the browser of this computer; /api/mcp shows how it goes on."""
    try:
        await MANAGER.sign_in(str(body.get("name") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return MANAGER.status()


@app.post("/api/mcp/sign-out")
async def mcp_sign_out(body: dict = Body(...)):
    """Deletes the stored sign-in here. The permission itself is taken back on the service's own page."""
    await MANAGER.sign_out(str(body.get("name") or ""))
    return MANAGER.status()


@app.get("/api/skills")
async def skills():
    return list(all_skills().values())


@app.get("/api/skills/content")
async def skill_content(path: str):
    return {"content": Path(path).read_text(encoding="utf-8", errors="replace")}


@app.get("/api/memory")
async def memory():
    return {"memory": (MEMORY_DIR / "MEMORY.md").read_text(encoding="utf-8"),
            "user": (MEMORY_DIR / "USER.md").read_text(encoding="utf-8"),
            "soul": (DATA_DIR / "SOUL.md").read_text(encoding="utf-8")}


@app.put("/api/memory")
async def put_memory(body: dict = Body(...)):
    """`base`: the texts as the page got them. The agent writes these files too: what it added meanwhile is not overwritten."""
    files = {"memory": MEMORY_DIR / "MEMORY.md", "user": MEMORY_DIR / "USER.md", "soul": DATA_DIR / "SOUL.md"}
    lines = lambda s: s.replace("\r\n", "\n").strip()  # noqa: E731
    base = body.get("base") or {}
    for k, f in files.items():
        if k in body and k in base and f.exists() and lines(f.read_text(encoding="utf-8")) not in (lines(base[k]), lines(body[k])):
            raise HTTPException(409, f"{f.name} was changed meanwhile, probably by the agent. Copy your text, open this page again and add it there.")
    for k, f in files.items():
        if k in body:
            f.write_text(body[k], encoding="utf-8")
    return {"ok": True}


@app.get("/api/personas")
async def personas():
    out = []
    from .tools.fs import decode
    for f in sorted(PERSONAS_DIR.glob("*.md")):
        meta, body = parse_frontmatter(decode(f.read_bytes())[0].replace("\r\n", "\n"))
        out.append({"id": f.stem, "name": meta.get("name", f.stem), "description": meta.get("description", ""),
                    "body": body.strip()})
    return out


def _persona_id(pid: str) -> str:
    return "".join(c for c in pid.lower() if c.isalnum() or c in "-_") or "persona"


@app.put("/api/personas/{pid}")
async def put_persona(pid: str, body: dict = Body(...)):
    safe = _persona_id(pid)
    (PERSONAS_DIR / f"{safe}.md").write_text(
        f"---\nname: {body.get('name', safe)}\ndescription: {body.get('description', '')}\n---\n{body.get('body', '')}\n",
        encoding="utf-8")
    return {"id": safe}


@app.delete("/api/personas/{pid}")
async def del_persona(pid: str):
    f = PERSONAS_DIR / f"{pid}.md"  # one that was put into the folder by hand may have any name
    if not f.exists():
        f = PERSONAS_DIR / f"{_persona_id(pid)}.md"
    if not f.exists():
        raise HTTPException(404, "This persona does not exist any more.")
    f.unlink()
    return {"ok": True}


# ---------------- websocket ----------------
@app.websocket("/ws/{sid}")
async def ws_endpoint(ws: WebSocket, sid: str):
    if not _origin_ok(ws.headers.get("origin")):
        await ws.close(code=4403)
        return
    await ws.accept()
    if not store.get_session(sid):
        await ws.close(code=4404)
        return
    r = runner(sid)
    r.sockets.add(ws)
    if r.running:  # replay the in-flight turn
        await ws.send_json({"type": "replay", "events": r.buffer})
    else:  # a page that lost the connection may still think that it runs
        await ws.send_json({"type": "idle"})
    try:
        while True:
            msg = await ws.receive_json()
            t = msg.get("type")
            if t == "send":
                if r.running:
                    await ws.send_json({"type": "error", "text": "A turn is already running"})
                    continue
                if not store.get_session(sid):
                    await ws.send_json({"type": "error", "text": "This conversation was deleted in another window. Start a new one."})
                    await ws.send_json({"type": "turn_end"})
                    continue
                content = msg.get("content", "")
                if msg.get("images"):
                    content = [{"type": "text", "text": content}] + [
                        {"type": "image_url", "image_url": {"url": u}} for u in msg["images"]]
                r.start(content, msg.get("display") or None)
            elif t == "stop":
                r.stop()
            elif t in ("approval", "clarify") and r.agent:
                r.agent.resolve(msg["id"], msg.get("decision", "allow"), msg.get("text", ""))
    except WebSocketDisconnect:
        pass
    finally:
        r.sockets.discard(ws)


# ---------------- plugins / skills / registry (Claude-compatible) ----------------
@app.get("/api/plugins/catalog")
async def plugin_catalog():
    return await asyncio.to_thread(plugins.catalog)


@app.get("/api/plugins/skills")
async def plugin_skill_catalog():
    return await asyncio.to_thread(plugins.skill_catalog)


@app.post("/api/plugins/refresh")
async def plugin_refresh():
    return await plugins.refresh_all()


@app.post("/api/plugins/install")
async def plugin_install(body: dict = Body(...)):
    from . import audit, policy
    if not policy.plugins_allowed():
        raise HTTPException(403, "Your organization's policy does not allow installing plugins or skills.")
    audit.log("plugin_install", item=body.get("skill") or body.get("id"))
    try:
        if body.get("skill"):
            name = await asyncio.to_thread(plugins.install_skill, body["skill"])
            return {"name": name}
        await MANAGER.release(str(body["id"]).split("/", 1)[-1] + ":")  # an older version that runs keeps its files locked
        res = await asyncio.to_thread(plugins.install, body["id"])
    except Exception as e:
        asyncio.create_task(MANAGER.sync())  # start the installed version again
        raise HTTPException(400, str(e))
    asyncio.create_task(MANAGER.sync())
    return res


@app.post("/api/plugins/uninstall")
async def plugin_uninstall(body: dict = Body(...)):
    if body.get("skill"):
        from .tools.hermes import delete_own
        try:
            found = await asyncio.to_thread(delete_own, str(body["skill"]))
        except OSError as e:
            raise HTTPException(409, f"The skill could not be deleted completely: {e.strerror or e}. Close the programs that use its files.")
        if not found:
            raise HTTPException(404, "There is no such skill of your own.")
    else:
        from . import mcp_auth
        servers = [n for n in plugins.plugin_mcp_servers() if n.startswith(body["name"] + ":")]
        info = plugins.switch_off(body["name"])
        await MANAGER.release(body["name"] + ":")
        await asyncio.to_thread(plugins.remove_files, info)
        for n in servers:
            await asyncio.to_thread(mcp_auth.forget, n)
        asyncio.create_task(MANAGER.sync())
    return {"ok": True}


@app.post("/api/plugins/enable")
async def plugin_enable(body: dict = Body(...)):
    plugins.set_enabled(body["name"], bool(body["enabled"]))
    asyncio.create_task(MANAGER.sync())
    return {"ok": True}


@app.get("/api/plugins/readme")
async def plugin_readme(id: str):
    item = next((p for p in await asyncio.to_thread(plugins.catalog) if p["id"] == id), None)
    if not item:
        raise HTTPException(404)
    m = next((x for x in plugins.marketplaces() if x["name"] == item["marketplace"]), None)
    mp = plugins.market_path(m) if m else None
    inst = plugins.installed_plugins().get(item["name"])
    root = Path(inst["path"]) if inst else (mp / item["source"] if mp and isinstance(item["source"], str) else None)
    readme = ""
    if root:
        for n in ("README.md", "readme.md"):
            if (root / n).exists():
                readme = (root / n).read_text(encoding="utf-8", errors="replace")[:20000]
                break
    return {"readme": readme, "contents": plugins._contents(root) if root else item.get("contents")}


@app.get("/api/logo")
async def logo(r: list[str] = Query(default=[])):
    """The first of these logos that exists (logos.py)."""
    try:
        data = await asyncio.wait_for(logos.first([x[:1000] for x in r[:4]]), 2.5)
    except asyncio.TimeoutError:  # a slow site must not hold one of the page's few connections: it asks again
        raise HTTPException(503, "Still loading")
    if data:
        return Response(data, media_type=logos.kind(data), headers={
            "Cache-Control": "private, max-age=86400", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})
    raise HTTPException(404, "No logo")


@app.get("/api/registry/search")
async def registry_search(q: str = ""):
    try:
        return await plugins.registry_search(q)
    except Exception as e:
        raise HTTPException(502, f"MCP registry unreachable: {e}")


@app.post("/api/registry/add")
async def registry_add(body: dict = Body(...)):
    from . import mcpb, policy
    name = plugins.registry_free_name(body, config.load().get("mcpServers") or {})
    if not policy.mcp_allowed(name):
        raise HTTPException(403, "Your organization does not allow this connector")
    try:
        if pkg := plugins.registry_bundle(body):
            await MANAGER.release(name)  # a running program keeps its files locked
            try:
                name, spec, secrets, names = await asyncio.to_thread(plugins.install_bundle, body, pkg, name)
            except Exception:
                asyncio.create_task(MANAGER.sync())  # start the installed version again
                raise
        else:
            name, spec, secrets = plugins.registry_to_spec(body, name)
            names = secrets
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    except (httpx.HTTPError, OSError) as e:
        raise HTTPException(502, f"The connector could not be installed: {e}")
    cfg = config.load()
    spec.update(enabled=True, registry=body["name"], description=body.get("description", "")[:200],
                logo=[str(x) for x in (body.get("logo") or [])[:4] if isinstance(x, str)])
    was = cfg["mcpServers"].get(name) or {}
    cfg["mcpServers"][name] = spec
    if was.get("registry") == body["name"]:  # the same connector again: what the user gave it before 1.5.2 has a shorter name
        used = config.missing_vars(was, {"secrets": {}})
        for s in names:
            old = next((v for v in used if s.endswith("_" + v)), "")
            if old and cfg["secrets"].get(old) and not cfg["secrets"].get(s):
                cfg["secrets"][s] = cfg["secrets"][old]
    for s in names:
        cfg["secrets"].setdefault(s, "")
    config.save(cfg)
    asyncio.create_task(MANAGER.sync())
    return {"name": name, "secrets": [s for s in secrets if not cfg["secrets"].get(s)], "settings": names,
            "note": mcpb.NOTES.get(body["name"], "")}


@app.get("/api/commands")
async def slash_commands():
    return [{k: v for k, v in c.items() if k not in ("body", "path")} for c in plugins.commands().values()]


# ---------------- training (Flintbox Model Builder) ----------------
from . import train, trainenv  # noqa: E402


@app.get("/api/train/env")
async def train_env(force: bool = False):
    return await train.env_status(force)


@app.post("/api/train/env/install")
async def train_env_install(body: dict = Body(default={})):
    try:
        return train.start_install(body.get("variant", "cuda"), body.get("backend") or "windows", body.get("distro") or "",
                                   body.get("location") or "").info()
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.get("/api/train/backend")
async def train_backend(deep: bool = False):
    """Where training runs (Windows or WSL), and the state of both environments. deep=true starts WSL to check it."""
    s = trainenv.settings()
    return {**s, "windows": await train.env_status(),
            "wsl": await asyncio.to_thread(trainenv.wsl_status, s["distro"], deep)}


@app.post("/api/train/backend")
async def train_backend_set(body: dict = Body(...)):
    try:
        return await asyncio.to_thread(trainenv.save, body.get("backend") or "windows", body.get("distro") or "")
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.get("/api/train/datasets")
async def train_datasets():
    return train.list_datasets()


@app.post("/api/train/datasets/from-sessions")
async def train_ds_sessions(body: dict = Body(...)):
    return await asyncio.to_thread(train.dataset_from_sessions, body["name"], body["sessions"],
                                   body.get("include_tools", True), body.get("split_turns", True), body.get("system", ""))


@app.post("/api/train/datasets/import")
async def train_ds_import(body: dict = Body(...)):
    try:
        return train.dataset_import(body["name"], body["text"])
    except Exception as e:
        raise HTTPException(400, f"Could not parse dataset: {e}")


@app.get("/api/train/datasets/{name}")
async def train_ds_preview(name: str):
    return train.dataset_preview(name)


@app.delete("/api/train/datasets/{name}")
async def train_ds_delete(name: str):
    train.dataset_delete(name)
    return {"ok": True}


@app.get("/api/train/jobs")
async def train_jobs(kind: str = ""):
    return train.list_jobs(kind)


@app.post("/api/train/jobs")
async def train_start(body: dict = Body(...)):
    try:
        return train.start_train(body).info()
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.get("/api/train/jobs/{jid}")
async def train_job(jid: str):
    if jid not in train.JOBS_LIVE and not (train.JOBS / jid / "job.json").is_file():
        raise HTTPException(404, "This run does not exist any more")
    return train.job_info(jid)


@app.post("/api/train/jobs/{jid}/resume")
async def train_resume(jid: str):
    try:
        return train.resume_train(jid).info()  # the job's task needs this event loop
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.post("/api/train/jobs/{jid}/stop")
async def train_stop(jid: str):
    j = train.JOBS_LIVE.get(jid)
    if j and j.cfg.get("wsl_pidfile"):  # asks WSL and waits for it
        await asyncio.to_thread(train.stop_job, jid)
    else:
        train.stop_job(jid)
    return {"ok": True}


# ---------------- model connections ----------------
from . import connect, engine, evals, hub, insight, probe, rag, share, tasks  # noqa: E402


@app.get("/api/connect/detect")
async def connect_detect():
    return await connect.detect()


@app.post("/api/connect/test")
async def connect_test(body: dict = Body(...)):
    key = body.get("api_key", "")
    if key == config.MASK and body.get("id"):  # editing an existing connection: use the stored key
        key = next((p.get("api_key", "") for p in config.load()["providers"] if p["id"] == body["id"]), "")
    stored = next((p.get("headers") or {} for p in config.load()["providers"] if p["id"] == body.get("id")), {})
    heads = {k: stored.get(k, "") if v == config.MASK else v for k, v in (body.get("headers") or {}).items()}
    return await connect.test(body.get("base_url", ""), key, body.get("model", ""), heads or None,
                              chat=body.get("chat", True), cert=body.get("cert") or "")


# ---------------- background tasks ----------------
@app.get("/api/tasks")
async def task_list(kind: str = ""):
    return tasks.listing(kind or None)


@app.post("/api/tasks/{tid}/stop")
async def task_stop(tid: str):
    tasks.stop(tid)
    return {"ok": True}


# ---------------- knowledge bases (RAG) ----------------
@app.get("/api/rag/collections")
async def rag_list():
    return await asyncio.to_thread(rag.list_collections)


@app.post("/api/rag/collections")
async def rag_create(body: dict = Body(...)):
    c = rag.create_collection(body.get("name") or "Knowledge base", body.get("description", ""),
                              body.get("embed_provider", ""), body.get("embed_model", ""))
    if body.get("sources"):
        try:
            c = rag.set_sources(c["id"], add=body["sources"], web=body.get("web"))
        except ValueError as e:
            rag.delete_collection(c["id"])
            raise HTTPException(400, str(e)) from None
        rag.start_index(c["id"])
    return c


@app.get("/api/rag/collections/{cid}")
async def rag_get(cid: str):
    c = await asyncio.to_thread(rag.get_collection, cid)
    if not c:
        raise HTTPException(404)
    return {**c, "docs": await asyncio.to_thread(rag.docs, cid)}


def _collection(cid: str):
    """404 for one that another window or program deleted."""
    if not rag.get_collection(cid):
        raise HTTPException(404, "This knowledge base does not exist any more")


@app.patch("/api/rag/collections/{cid}")
async def rag_patch(cid: str, body: dict = Body(...)):
    _collection(cid)
    try:
        return rag.update_collection(cid, **body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.delete("/api/rag/collections/{cid}")
async def rag_delete(cid: str):
    await asyncio.to_thread(rag.delete_collection, cid)
    return {"ok": True}


@app.post("/api/rag/collections/{cid}/sources")
async def rag_sources(cid: str, body: dict = Body(...)):
    _collection(cid)
    try:
        c = rag.set_sources(cid, add=body.get("add", []), remove=body.get("remove", []), web=body.get("web"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if body.get("add") and body.get("index", True):
        rag.start_index(cid)
    return c


@app.post("/api/rag/folder")
async def rag_folder(body: dict = Body(...)):
    """A folder in the network as the user typed it -> its path, when Flintbox can read it; else the reason."""
    from . import netfolder
    try:
        if not isinstance(body.get("path"), str):
            raise ValueError(f"Enter the address of the folder, for example {netfolder.EXAMPLE}")
        path = netfolder.clean(body["path"])
        await netfolder.check(path)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return {"path": path}


@app.post("/api/rag/collections/{cid}/upload")
async def rag_upload(cid: str, body: dict = Body(...)):
    _collection(cid)
    data = base64.b64decode(body["data"].split(",", 1)[-1])
    return {"path": await asyncio.to_thread(rag.save_upload, cid, body["name"], data)}


@app.post("/api/rag/collections/{cid}/index")
async def rag_index(cid: str, body: dict = Body(default={})):
    _collection(cid)
    return rag.start_index(cid, full=bool(body.get("full"))).info()


@app.get("/api/rag/rerank")
async def rag_rerank():
    from . import rerank
    return rerank.status()


@app.post("/api/rag/rerank")
async def rag_rerank_set(body: dict = Body(...)):
    """{"download": true} gets the ranking model; {"enabled": bool} switches it on or off."""
    from . import policy, rerank
    if body.get("download"):
        if not policy.hub_allowed():
            raise HTTPException(403, "Your organization's policy does not allow downloading models.")
        rerank.start_download()
    if "enabled" in body:
        cfg = config.load()
        cfg["rag"] = {**(cfg.get("rag") or {}), "rerank": bool(body["enabled"])}
        config.save(cfg)
        if not body["enabled"]:
            rerank.stop()
    return rerank.status()


@app.get("/api/rag/graph/{cid}")
async def rag_graph(cid: str, limit: int = 0):
    """The terms of a knowledge base, their connections and topics (graph.py)."""
    from . import graph
    try:
        return graph.public(await asyncio.to_thread(graph.graph, cid, limit))
    except KeyError:
        raise HTTPException(404, "No such knowledge base")


@app.get("/api/rag/graph/{cid}/passages")
async def rag_graph_passages(cid: str, term: str, other: str = "", limit: int = 0):
    from . import graph
    try:
        return await asyncio.to_thread(graph.passages, cid, term, other, limit)
    except KeyError:
        raise HTTPException(404, "The knowledge base has changed; open the graph again")


@app.post("/api/rag/search")
async def rag_search(body: dict = Body(...)):
    return await rag.search(body.get("query", ""), body.get("collections") or None, int(body.get("k", 6)))


ASK_SYSTEM = ("Answer the user's question ONLY from the given knowledge base excerpts, in the language of the question, "
              "concisely. Cite sources as [1], [2]. If the answer is not in the excerpts, say "
              "that it is not in the knowledge base.")


@app.post("/api/rag/ask")
async def rag_ask(body: dict = Body(...)):
    """Flintbox RAG: search the collections and let the active model answer from the hits."""
    q = (body.get("query") or "").strip()
    if not q:
        raise HTTPException(400, "Empty question")
    cfg = config.load()
    hits = await rag.search(q, body.get("collections") or None, int(body.get("k", cfg["rag"]["k"])), room=cfg["rag"]["max_chars"])
    if not hits:
        return {"answer": "The knowledge base has no excerpt matching the question.", "hits": []}
    prov = config.get_provider(cfg, cfg["active"]["provider"])
    if not prov:
        raise HTTPException(400, "No active model connection (Settings → Models)")
    llm = LLM(prov, cfg["active"]["model"], timeout=300)
    ctx = rag.format_hits(hits, cfg["rag"]["max_chars"])
    try:
        answer = await llm.simple(ASK_SYSTEM, f"<knowledge>\n{ctx}\n</knowledge>\n\nQuestion: {q}", max_tokens=1500)
    except Exception as e:
        raise HTTPException(502, f"The model did not answer: {e}")
    return {"answer": answer, "hits": hits}


# ---------------- models for other computers (share.py) ----------------
@app.get("/api/share")
async def share_info():
    return await share.status()


@app.put("/api/share")
async def share_set(body: dict = Body(...)):
    if body.get("enabled") and not policy_sharing():
        raise HTTPException(403, "Your organization's policy does not allow sharing models on the network.")
    try:
        share.update(body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await share.apply()
    return await share.status()


def policy_sharing() -> bool:
    from . import policy
    return policy.sharing_allowed()


@app.get("/api/share/key")
async def share_key():
    """The key the user gives to the other computer: read only when they press Show or Copy."""
    return {"key": share.settings()["key"]}


@app.get("/api/share/models")
async def share_models():
    return await share.models()


from .serve_api import router as serve_router  # noqa: E402

app.include_router(serve_router)


# ---------------- Flintbox engine (llama.cpp) ----------------
@app.get("/api/engine")
async def engine_info(refresh: bool = False):
    f = await asyncio.to_thread(engine.find, refresh)
    from . import memplan
    r = memplan.ram()
    return {"found": {k: v for k, v in f.items() if k not in ("t", "flags")}, "models": await engine.status(),
            "local_gguf": await asyncio.to_thread(hub.local_models), "quants": engine.QUANTS,
            "features": sorted(x for x in (f.get("flags") or []) if x in ("--moe-cache-mib", "--cache-ram", "--fit",
                                                                          "--sleep-idle-seconds", "--device")),
            "gpus": await asyncio.to_thread(memplan.gpus, 0), "ram": {"total_gb": round(r["total"] / 1e9, 1),
                                                                       "available_gb": round(r["available"] / 1e9, 1)},
            "settings": {**ENGINE_DEFAULTS, **{k: v for k, v in (config.load().get("engine") or {}).items()
                                               if k in ENGINE_DEFAULTS}}}


ENGINE_DEFAULTS = {"vram_reserve_mib": None, "ram_keep_gib": 4, "idle_unload_min": 20, "evict": True, "moe_cache": True, "mtp": True}


@app.put("/api/engine/settings")
async def engine_settings(body: dict = Body(...)):
    cfg = config.load()
    ec = cfg.setdefault("engine", {})
    if "llama_dir" in body:
        ec["llama_dir"] = (body.get("llama_dir") or "").strip()
    for k in ("vram_reserve_mib", "ram_keep_gib", "idle_unload_min"):
        if k in body:
            v = body[k]
            if v in (None, ""):
                ec.pop(k, None)  # the default
            else:
                ec[k] = max(0.0, float(v))
    for k in ("evict", "moe_cache", "mtp"):
        if k in body:
            ec[k] = bool(body[k])
    config.save(cfg)
    return await engine_info("llama_dir" in body)


@app.get("/api/engine/llama")
async def llama_info():
    """The llama.cpp in use and the newest release of its project."""
    from . import llamacpp, policy
    d = await llamacpp.info()
    return d if policy.hub_allowed() else {**d, "update": False}


@app.post("/api/engine/llama")
async def llama_install():
    _hub_policy()
    from . import audit, llamacpp
    try:
        t = llamacpp.start_install()
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit.log("engine_update", engine="llama.cpp")
    return t.info()


@app.delete("/api/engine/llama")
async def llama_back():
    """Back to the llama.cpp used before the last download."""
    from . import audit, llamacpp
    try:
        f = await asyncio.to_thread(llamacpp.go_back)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit.log("engine_update", engine="llama.cpp", back=True)
    return {"version": f.get("version", ""), "source": f.get("source", "")}


@app.get("/api/engine/models/{eid}/plan")
async def engine_plan(eid: str):
    """Where the model would go if it started now (nothing is started)."""
    m = engine.get(eid)
    if not m:
        raise HTTPException(404, "Unknown engine model")
    from . import memplan
    p = await engine.preview(m) if engine.auto_mem(m) else None
    return {"auto": engine.auto_mem(m), "plan": p, "text": memplan.describe(p) if p else ""}


def _pub_engine(m: dict) -> dict:
    return {k: v for k, v in m.items() if k != "key"}


@app.post("/api/engine/models")
async def engine_add(body: dict = Body(...)):
    try:
        m = await asyncio.to_thread(engine.add_gguf, body.get("gguf", ""), body.get("name", ""), int(body.get("ctx") or 0),
                                    body.get("draft", ""), int(body.get("ncmoe") or 0), body.get("kv", "auto"))
        return {**_pub_engine(m), "eyes_beside": await asyncio.to_thread(engine.eyes_beside, m)}
    except Exception as e:
        raise HTTPException(400, str(e))


async def _not_elsewhere(eid: str):
    """Only the program that started a model can end it: a change would look done, and the model would go on as it was."""
    m = engine.get(eid)
    p = engine.PROCS.get(eid)
    if m and not (p and p.poll() is None) and await engine._healthy(m["port"]) and not await engine._stranger(m) \
            and not await asyncio.to_thread(engine.end_left, eid):
        raise HTTPException(409, "This model was started by another Flintbox program. Stop it there, or close that program.")


@app.patch("/api/engine/models/{eid}")
async def engine_update(eid: str, body: dict = Body(...)):
    if not engine.get(eid):
        raise HTTPException(404, "Unknown engine model")
    if set(body) != {"listed"}:
        await _not_elsewhere(eid)
    was = eid in engine.PROCS and set(body) != {"listed"}
    if set(body) != {"listed"}:  # only in or out of the model picker: a running model goes on
        await asyncio.to_thread(engine.stop, eid)
    m = engine.upsert({**{k: v for k, v in body.items() if k in ("name", "ctx", "kv", "ncmoe", "ngl", "draft", "mmproj", "extra", "loras",
                                                                 "mem", "idle_min", "parallel", "listed")}, "id": eid})
    if was:
        asyncio.create_task(engine.ensure(eid))
    return _pub_engine(m)


@app.delete("/api/engine/models/{eid}")
async def engine_delete(eid: str):
    await _not_elsewhere(eid)
    await asyncio.to_thread(engine.remove, eid)
    return {"ok": True}


@app.post("/api/engine/models/{eid}/start")
async def engine_start(eid: str):
    try:
        return await engine.ensure(eid)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/engine/models/{eid}/stop")
async def engine_stop(eid: str):
    ours, m = eid in engine.PROCS, engine.get(eid)
    await asyncio.to_thread(engine.stop, eid)
    if m and not ours and await engine._healthy(m["port"]) and not await asyncio.to_thread(engine.end_left, eid):
        raise HTTPException(409, "This model was started by another Flintbox program. Stop it there, or close that program.")
    return {"ok": True}


@app.get("/api/engine/models/{eid}/log")
async def engine_log(eid: str):
    return {"log": engine._log_tail(eid, 8000)}


@app.post("/api/train/jobs/{jid}/engine")
async def train_to_engine(jid: str, body: dict = Body(...)):
    try:
        return engine.start_export(jid, body.get("quant", "Q6_K"), body.get("name", ""), int(body.get("ctx") or 8192)).info()
    except Exception as e:
        raise HTTPException(400, str(e))


# ---------------- model inspector (LLM Builder, Flintbox LoRA) ----------------
@app.get("/api/probe/sources")
async def probe_sources():
    return await probe.sources()


def _probe_err(e: Exception):
    raise HTTPException(400, str(e)) from e


@app.post("/api/probe/open")
async def probe_open(body: dict = Body(...)):
    try:
        return await probe.open_model(body.get("path") or "", body.get("label") or "")
    except Exception as e:  # noqa: BLE001
        _probe_err(e)


@app.post("/api/probe/weights")
async def probe_weights(body: dict = Body(...)):
    try:
        return await probe.weights(body["name"], int(body.get("expert") or 0))
    except Exception as e:  # noqa: BLE001
        _probe_err(e)


@app.post("/api/probe/run")
async def probe_run(body: dict = Body(...)):
    try:
        return await probe.run(body.get("text") or "")
    except Exception as e:  # noqa: BLE001
        _probe_err(e)


@app.get("/api/probe/layer/{i}")
async def probe_layer(i: int):
    try:
        return await probe.layer(i)
    except Exception as e:  # noqa: BLE001
        _probe_err(e)


@app.get("/api/probe/lens")
async def probe_lens():
    try:
        return await probe.lens()
    except Exception as e:  # noqa: BLE001
        _probe_err(e)


@app.post("/api/probe/close")
async def probe_close():
    probe.W.stop()
    return {"ok": True}


# ---------------- Flintbox LoRA: model insight ----------------
@app.get("/api/insight/sources")
async def insight_sources():
    return await insight.sources()


@app.get("/api/insight/analyze")
async def insight_analyze(src: str, file: str = ""):
    try:
        return await asyncio.to_thread(insight.analyze, src, file or None)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/api/insight/lora/{jid}")
async def insight_lora(jid: str):
    try:
        return await asyncio.to_thread(insight.lora_summary, jid)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/insight/lora/{jid}/relative")
async def insight_lora_relative(jid: str):
    try:
        return insight.start_relative(jid).info()
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/api/insight/compare")
async def insight_compare(a: str, b: str):
    try:
        return await asyncio.to_thread(insight.lora_compare, a, b)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/api/insight/vectors/{cid}")
async def insight_vectors(cid: str):
    try:
        return insight.public(await asyncio.to_thread(insight.vector_map, cid))
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/insight/vectors/{cid}/query")
async def insight_vectors_query(cid: str, body: dict = Body(...)):
    try:
        return await insight.vector_query(cid, body.get("query", ""), int(body.get("k", 8)))
    except Exception as e:
        raise HTTPException(400, str(e))


# ---------------- Flintbox LoRA: test bench ----------------
@app.get("/api/evals/sets")
async def evals_sets():
    return evals.list_sets()


@app.get("/api/evals/sets/{name}")
async def evals_set(name: str):
    try:
        return evals.get_set(name)
    except Exception as e:
        raise HTTPException(404, str(e))


@app.put("/api/evals/sets/{name}")
async def evals_set_save(name: str, body: dict = Body(...)):
    try:
        return evals.save_set(name, body.get("items", []), body.get("source", "manual"), new=bool(body.get("new")))
    except Exception as e:
        raise HTTPException(400, str(e))


@app.delete("/api/evals/sets/{name}")
async def evals_set_delete(name: str):
    evals.delete_set(name)
    return {"ok": True}


@app.post("/api/evals/sets/from-dataset")
async def evals_set_from_dataset(body: dict = Body(...)):
    try:
        return evals.set_from_dataset(body["name"], body["dataset"], int(body.get("n", 20)), bool(body.get("holdout", True)))
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/evals/sets/from-folder")
async def evals_set_from_folder(body: dict = Body(...)):
    try:
        return await asyncio.to_thread(evals.set_from_folder, body["name"], body["dir"], int(body.get("n", 50)),
                                       "all" if body.get("part") == "all" else "eval")
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/api/evals/runs")
async def evals_runs(set: str = ""):
    return evals.list_runs(set or None)


@app.post("/api/evals/runs")
async def evals_run_start(body: dict = Body(...)):
    try:
        return evals.start_run(body["set"], body.get("variants", []), int(body.get("max_new_tokens", 256)),
                               bool(body.get("judge")), bool(body.get("think")))
    except Exception as e:
        raise HTTPException(400, str(e))


@app.get("/api/evals/runs/{rid}")
async def evals_run(rid: str):
    try:
        return evals.live_partial(rid)
    except Exception as e:
        raise HTTPException(404, str(e))


@app.post("/api/evals/runs/{rid}/stop")
async def evals_run_stop(rid: str):
    evals.stop_run(rid)
    return {"ok": True}


@app.post("/api/evals/runs/{rid}/judge")
async def evals_run_judge(rid: str):
    try:
        return await evals.judge(rid)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.delete("/api/evals/runs/{rid}")
async def evals_run_delete(rid: str):
    evals.delete_run(rid)
    return {"ok": True}


# ---------------- Hugging Face hub ----------------
@app.get("/api/hub/system")
async def hub_system():
    return await hub.system()


@app.get("/api/hub/search")
async def hub_search(q: str = "", sort: str = "trending", task: str = "text-generation", pmin: float = 0,
                     pmax: float = 0, fmt: str = "", quant: str = "", max_gb: float = 0, author: str = "",
                     limit: int = 30):
    try:
        return await hub.search(q, sort, task, pmin, pmax, fmt, quant, max_gb, author, min(limit, 60))
    except Exception as e:
        raise HTTPException(502, f"Hugging Face: {e}")


@app.get("/api/hub/model")
async def hub_model(id: str):
    try:
        return await hub.model_info(id)
    except Exception as e:
        raise HTTPException(502, f"Hugging Face: {e}")


@app.get("/api/hub/gguf")
async def hub_gguf(id: str):
    """GGUF versions of a model whose own repository has none."""
    try:
        return await hub.gguf_versions(id)
    except Exception as e:
        raise HTTPException(502, f"Hugging Face: {e}")


@app.post("/api/hub/ollama-pull")
async def hub_ollama_pull(body: dict = Body(...)):
    _hub_policy()
    name = body.get("name") or f"hf.co/{body['repo']}" + (f":{body['quant']}" if body.get("quant") else "")
    return hub.start_ollama_pull(name).info()


def _hub_policy():
    from . import policy
    if not policy.hub_allowed():
        raise HTTPException(403, "Your organization's policy does not allow model downloads.")


@app.post("/api/hub/download")
async def hub_download(body: dict = Body(...)):
    _hub_policy()
    from . import audit
    audit.log("model_download", repo=body.get("repo"), files=[*(body.get("files") or []), *([body["eyes"]] if body.get("eyes") else [])])
    try:
        return hub.start_file_download(body["repo"], body["files"], bool(body.get("engine")), str(body.get("eyes") or "")).info()
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------------- PolyStrata ----------------
@app.get("/api/polystrata")
async def polystrata_info(ctx: int = 32768):
    from . import polystrata
    return await polystrata.info(ctx if ctx in polystrata.CONTEXTS else 32768)


@app.get("/api/polystrata/compatible")
async def polystrata_compatible(ctx: int = 32768):
    """Every model on Hugging Face that is built like the ones PolyStrata runs."""
    import httpx

    from . import polystrata
    _hub_policy()
    try:
        return await polystrata.compatible(ctx if ctx in polystrata.CONTEXTS else 32768)
    except (httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, f"Hugging Face: {e}")


@app.get("/api/polystrata/search")
async def polystrata_search(q: str, ctx: int = 32768):
    """Models on Hugging Face that PolyStrata can run although they are not in its list."""
    import httpx

    from . import polystrata
    _hub_policy()
    try:
        return await polystrata.search(q[:200], ctx if ctx in polystrata.CONTEXTS else 32768)
    except (httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, f"Hugging Face: {e}")


@app.post("/api/polystrata/install")
async def polystrata_install(body: dict = Body(...)):
    """PolyStrata itself (when it is missing) and, with a family and a size, that model."""
    from . import audit, polystrata
    _hub_policy()
    try:
        t = await asyncio.to_thread(polystrata.check_install, body)
        audit.log("model_download", repo=f"PolyStrata: {t['ref']}", files=[])
        return polystrata.start_install(**t["args"]).info()
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/polystrata/models")
async def polystrata_add(body: dict = Body(...)):
    from . import polystrata
    try:
        return _pub_engine(await asyncio.to_thread(polystrata.add, str(body.get("config") or "")))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/polystrata/delete")
async def polystrata_delete(body: dict = Body(...)):
    from . import polystrata
    try:
        config_path = str(body.get("config") or "")
        for m in engine.models():
            if engine.is_poly(m) and os.path.normcase(m.get("strata") or "") == os.path.normcase(config_path):
                await _not_elsewhere(m["id"])
        await asyncio.to_thread(polystrata.delete_model, config_path)
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.get("/api/hub/local")
async def hub_local():
    return await asyncio.to_thread(hub.local_models)


# ---------------- training additions ----------------
@app.post("/api/train/datasets/from-collection")
async def train_ds_from_collection(body: dict = Body(...)):
    try:
        return train.start_dataset_from_collection(body["name"], body["collection"], int(body.get("per_chunk", 2)),
                                                   int(body.get("max_chunks", 60)), body.get("system", "")).info()
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/train/jobs/{jid}/ollama")
async def train_to_ollama(jid: str, body: dict = Body(default={})):
    try:
        j = train.start_ollama_import(jid, body.get("name") or "")
        return {"id": j.id}
    except Exception as e:
        raise HTTPException(400, str(e))


# ---------------- Flintbox LoRA: my models (finished training runs, how they run, whether Flintbox lists them) ----------------
@app.get("/api/mymodels")
async def mymodels():
    models = await asyncio.to_thread(train.my_models)
    st = await engine.running_map([d["id"] for m in models for d in m["deployments"] if d["engine"] != "ollama"])
    for m in models:
        for d in m["deployments"]:
            if d["engine"] != "ollama":
                d["running"] = st.get(d["id"], False)
    return {"models": models, "output_root": train.output_root(), "ollama": bool(shutil.which("ollama")),
            "quantize": bool(engine.find().get("quantize"))}


@app.post("/api/mymodels/{jid}/export")
async def mymodel_export(jid: str):
    try:
        if train.job_cfg(jid).get("design"):
            return {"id": builder.start_export(jid).id}
        return {"id": train.start_export_gguf(jid).id}
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/mymodels/{jid}/deploy")
async def mymodel_deploy(jid: str, body: dict = Body(...)):
    """Set up a way to run the model: gguf (standalone GGUF on llama.cpp), adapter (base GGUF + LoRA on llama.cpp)
    or ollama. Nothing is added to Flintbox's model picker here."""
    try:
        kind = body.get("engine")
        if kind == "gguf":
            return {"engine": await asyncio.to_thread(engine.deploy_gguf, jid)}
        if kind == "adapter":
            return {"job": engine.start_export(jid, body.get("quant") or "Q4_K_M", train.job_cfg(jid).get("name", "")).id}
        if kind == "ollama":
            return {"job": train.start_ollama_import(jid).id}
        raise RuntimeError("Unknown engine")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))


@app.delete("/api/mymodels/{jid}/deploy/{kind}")
async def mymodel_undeploy(jid: str, kind: str):
    if kind == "ollama":
        await asyncio.to_thread(train.remove_ollama, jid)
    else:
        its = [m["id"] for m in engine.models() if m.get("job") == jid and bool(m.get("loras")) == (kind == "adapter")]
        for eid in its:
            await _not_elsewhere(eid)
        for eid in its:
            await asyncio.to_thread(engine.remove, eid)
    return {"ok": True}


@app.post("/api/mymodels/{jid}/flintbox")
async def mymodel_in_flintbox(jid: str, body: dict = Body(...)):
    """Manually add a model (with one engine) to Flintbox's model picker, or take it out."""
    kind, on = body.get("engine"), bool(body.get("on"))
    if kind == "ollama":
        name = train.job_cfg(jid).get("ollama_model")
        if not name:
            raise HTTPException(400, "Set it up in Ollama first")
        await asyncio.to_thread(train.set_in_flintbox_ollama, name, on)
    else:
        m = next((m for m in engine.models() if m.get("job") == jid and bool(m.get("loras")) == (kind == "adapter")), None)
        if not m:
            raise HTTPException(400, "Set up this engine first")
        await asyncio.to_thread(engine.upsert, {"id": m["id"], "listed": on})
    return {"ok": True}


@app.post("/api/open-folder")
async def open_folder(body: dict = Body(...)):
    """Open a trained model's folder in the file manager (only folders of training runs)."""
    p = Path(body.get("path") or "")
    allowed = {str(Path(m["folder"]).resolve()) for m in await asyncio.to_thread(train.my_models)}
    from . import dataprep
    allowed |= {str(Path(f["dir"]).resolve()) for f in await asyncio.to_thread(dataprep.list_folders)}
    if not p.is_dir() or str(p.resolve()) not in allowed:
        raise HTTPException(400, "Not a model or data folder")
    if os.name == "nt":
        os.startfile(str(p))  # noqa: S606
    else:
        subprocess.Popen(["xdg-open" if sys.platform != "darwin" else "open", str(p)])
    return {"ok": True}


# ---------------- Model Builder › New model: design, size advisor, GPU check, build jobs ----------------
from . import builder  # noqa: E402


@app.get("/api/builder/meta")
async def builder_meta():
    hw = await asyncio.to_thread(builder.hardware)
    return {"archs": builder.ARCHS, "teachers": builder.TEACHERS, "hardware": hw,
            "default": builder.default_design(), "datasets": await asyncio.to_thread(train.list_datasets),
            "collections": [{"id": c["id"], "name": c["name"]} for c in await asyncio.to_thread(rag.list_collections)],
            "env": await train.env_status(), "output_root": train.output_root()}


@app.post("/api/builder/presets")
async def builder_presets(body: dict = Body(...)):
    return {"presets": builder.presets(body.get("arch", "qwen35"), body.get("start", "inherit"), body.get("teacher", ""))}


@app.post("/api/builder/advise")
async def builder_advise(body: dict = Body(...)):
    try:
        return builder.advise(body["design"], body.get("hw") or {})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Cannot estimate this design: {e}")


@app.get("/api/builder/gpu")
async def builder_gpu():
    return {"users": await asyncio.to_thread(builder.busy_with)}


@app.post("/api/builder/gpu/free")
async def builder_gpu_free():
    done = await builder.free_gpu()
    return {"done": done, "users": await asyncio.to_thread(builder.busy_with)}


@app.post("/api/builder/gpu/stop")
async def builder_gpu_stop(body: dict = Body(...)):
    try:
        await asyncio.to_thread(builder.stop_gpu_user, int(body.get("pid") or 0))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))
    await asyncio.sleep(1.5)
    return {"users": await asyncio.to_thread(builder.busy_with)}


@app.post("/api/builder/build")
async def builder_build(body: dict = Body(...)):
    try:
        j = await builder.start_build(body.get("design") or {}, force=bool(body.get("force")))
        return {"id": j.id}
    except builder.GpuBusy as e:
        raise HTTPException(409, {"message": str(e), "users": e.users})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@app.get("/api/builder/jobs")
async def builder_jobs():
    return await asyncio.to_thread(train.list_jobs, "build")


# ---------------- Flintbox Data Prep: sources -> cleaned text, chat examples or preference pairs in a folder ----------------
from . import dataprep  # noqa: E402


def _bad(e: Exception):
    return HTTPException(400, str(e))


@app.get("/api/dataprep/meta")
async def dataprep_meta():
    cfg = config.load()
    return {"types": dataprep.TRAINING_TYPES, "formats": dataprep.FORMATS, "suits": dataprep.SUITS,
            "styles": list(dataprep.STYLES), "hf_presets": dataprep.HF_PRESETS, "prompts": dataprep.PROMPTS,
            "default": dataprep.default_spec(), "default_root": str(dataprep.HOME / "folders"),
            "model": cfg["active"], "env": await train.env_status(), "max_parallel": dataprep.MAX_CONC,
            "providers": [{"id": p["id"], "name": p.get("name") or p["id"], "models": p.get("models") or [],
                           "local": share.is_local(p)} for p in cfg["providers"]],
            "collections": [{"id": c["id"], "name": c["name"]} for c in await asyncio.to_thread(rag.list_collections)]}


@app.get("/api/dataprep/projects")
async def dataprep_projects():
    return await asyncio.to_thread(dataprep.list_projects)


@app.post("/api/dataprep/projects")
async def dataprep_project_save(body: dict = Body(...)):
    try:
        return await asyncio.to_thread(dataprep.save_project, body)
    except Exception as e:  # noqa: BLE001
        raise _bad(e)


@app.delete("/api/dataprep/projects/{pid}")
async def dataprep_project_delete(pid: str):
    await asyncio.to_thread(dataprep.delete_project, pid)
    return {"ok": True}


@app.post("/api/dataprep/status")
async def dataprep_status(body: dict = Body(...)):
    try:
        return await asyncio.to_thread(dataprep.status, body)
    except Exception as e:  # noqa: BLE001
        raise _bad(e)


@app.post("/api/dataprep/start")
async def dataprep_start(body: dict = Body(...)):
    try:
        return {"id": dataprep.start(body).id}
    except Exception as e:  # noqa: BLE001
        raise _bad(e)


@app.post("/api/dataprep/check-model")
async def dataprep_check_model(body: dict = Body(default={})):
    try:
        return {"model": await dataprep.check_model(choice=body.get("model"))}
    except Exception as e:  # noqa: BLE001
        raise _bad(e)


@app.get("/api/dataprep/jobs")
async def dataprep_jobs():
    return await asyncio.to_thread(dataprep.jobs)


@app.get("/api/dataprep/folders")
async def dataprep_folders(suits: str = ""):
    return await asyncio.to_thread(dataprep.list_folders, suits)


@app.post("/api/dataprep/inspect")
async def dataprep_inspect(body: dict = Body(...)):
    try:
        return await asyncio.to_thread(dataprep.inspect, body.get("dir") or "", body.get("suits") or "")
    except Exception as e:  # noqa: BLE001
        raise _bad(e)


@app.post("/api/dataprep/preview")
async def dataprep_preview(body: dict = Body(...)):
    try:
        return await asyncio.to_thread(dataprep.preview, body.get("dir") or "", int(body.get("n") or 3))
    except Exception as e:  # noqa: BLE001
        raise _bad(e)




# ---------------- rented GPU machines (Model Builder and Data Prep) ----------------
from . import machines, policy  # noqa: E402


@app.get("/api/machines")
async def machines_list():
    return {"machines": [machines.public(m) for m in machines.all_machines()], "platforms": machines.PLATFORMS,
            "allowed": policy.machines_allowed()}


@app.get("/api/machines/key")
async def machines_key():
    """Flintbox's public SSH key, to be added at the provider."""
    try:
        machines.allowed()
        return {"key": await asyncio.to_thread(machines.public_key)}
    except Exception as e:  # noqa: BLE001
        raise _bad(e)


@app.post("/api/machines")
async def machines_save(body: dict = Body(...)):
    try:
        return machines.public(await asyncio.to_thread(machines.save, body))
    except Exception as e:  # noqa: BLE001
        raise _bad(e)


@app.post("/api/machines/scan")
async def machines_scan(body: dict = Body(...)):
    """The identity a machine shows now; saved only when the user confirms it."""
    try:
        return await asyncio.to_thread(machines.scan, body)
    except Exception as e:  # noqa: BLE001
        raise _bad(e)


@app.delete("/api/machines/{mid}")
async def machines_delete(mid: str):
    try:
        machines.delete(mid)
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        raise _bad(e)


@app.post("/api/machines/{mid}/{action}")
async def machines_do(mid: str, action: str):
    """check: what the machine has; halt: stop it now; wipe: delete Flintbox's files there."""
    try:
        if action == "check":
            return await machines.check(mid)
        if action == "halt":
            return {"halted": await machines.halt(mid)}
        if action == "wipe":
            await machines.wipe(mid)
            return {"ok": True}
    except Exception as e:  # noqa: BLE001
        raise _bad(e)
    raise HTTPException(404, "unknown action")


# ---------------- Flintbox Model Builder › Adapt a model ----------------
from . import adapt  # noqa: E402


@app.get("/api/adapt/meta")
async def adapt_meta():
    return {"methods": adapt.METHODS, "defaults": {m["id"]: adapt.defaults(m["id"]) for m in adapt.METHODS},
            "data_type": adapt.DATA_TYPE, "families": adapt.FAMILIES, "licenses": adapt.LICENSES,
            "gpu": await asyncio.to_thread(train.gpu_info), "datasets": await asyncio.to_thread(train.list_datasets),
            "output_root": train.output_root(), "backend": trainenv.settings()}


@app.get("/api/adapt/models")
async def adapt_models(q: str = "", sort: str = "downloads", pmin: float = 0, pmax: float = 0, since: int = 0,
                       family: str = "", license: str = "", chat: bool = True, limit: int = 60, official: bool = False):
    try:
        return await adapt.search(q, sort, pmin, pmax, since, family, license, chat, min(limit, 100), official)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Hugging Face: {e}")


@app.post("/api/adapt/start")
async def adapt_start(body: dict = Body(...)):
    try:
        cfg = await asyncio.to_thread(adapt.validate, body)  # reads the data folder
        return {"id": train.start_train(cfg).id}  # the job's task needs this event loop
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


# ---------------- the assistants of Data Prep and Model Builder (web access, images, the page's settings) ----------------
from . import assistant  # noqa: E402


@app.post("/api/assistant/{kind}")
async def assistant_start(kind: str, body: dict = Body(...)):
    try:
        return {"id": assistant.start(kind, body.get("history") or [], body.get("state") or {})["id"]}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@app.get("/api/assistant/run/{rid}")
async def assistant_run(rid: str):
    try:
        return assistant.view(rid)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(404, str(e))


@app.post("/api/assistant/run/{rid}/stop")
async def assistant_stop(rid: str):
    assistant.stop(rid)
    return {"ok": True}

