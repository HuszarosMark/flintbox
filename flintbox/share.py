"""Share this computer's models on the local network: one OpenAI-compatible address (http://<this PC>:<port>/v1).

Flintbox's own server stays on 127.0.0.1. This is a second, much smaller server that can only list models and answer
model requests; it passes them to whatever runs the model here (the Flintbox engine, Ollama, LM Studio, vLLM ...), so
another computer needs one address and one key for all of them. It has no access to chats, files, tools or settings.

  * off by default; the Flintbox window runs it (not the VS Code server), so it stops with the program
  * listens on IPv4 only and answers private addresses only (10/8, 172.16/12, 192.168/16, 169.254/16, this computer)
  * needs its own access key unless the user switches that off; requests from web pages are refused without it
  * cloud connections are not shared unless chosen: they would spend the user's own API key
  * an organization policy can forbid it ("model_sharing": false)
  * Flintbox Serve is this server as a program of its own, with keys per person, limits and more (serve.py)

Config: {"share": {"enabled", "port", "key", "require_key", "providers"}}; providers null = every local connection.
"""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from . import apps, audit, config, policy, serve, tls

log = logging.getLogger("flintbox.share")

DEFAULT_PORT = 7850
HOST = "0.0.0.0"  # IPv4 only: a home network's IPv6 addresses are often reachable from the internet
MAX_BODY = 64 * 1024 * 1024  # long contexts with pictures; more than any local model reads
ROUTES_TTL = 20.0
NETWORKS = [ipaddress.ip_network(n) for n in
            ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")]
LOOPBACK = ("127.0.0.1", "localhost", "::1", "0.0.0.0")

AVAILABLE = True  # desktop.headless() sets it to False: the VS Code server must not compete for the port
CLIENTS: dict[str, dict] = {}  # address -> {"requests", "last", "model"}
_refused: dict[str, float] = {}
_noted: dict[tuple, float] = {}
_state: dict = {"server": None, "task": None, "port": None, "cert": None, "error": ""}
_lock = asyncio.Lock()
_routes: dict = {"t": 0.0, "v": {}}


# ------------------------------------------------------------------ settings
def settings() -> dict:
    s = config.load().get("share") or {}
    return {"enabled": bool(s.get("enabled")), "port": int(s.get("port") or DEFAULT_PORT), "key": s.get("key") or "",
            "require_key": s.get("require_key", True) is not False or policy.token_forced(),
            "providers": s.get("providers")}


def new_key() -> str:
    """120 random bits in letters and digits that are not mixed up when somebody types them on the other computer."""
    abc = "abcdefghjkmnpqrstuvwxyz23456789"
    return "fb-" + "".join(secrets.choice(abc) for _ in range(25))


def check_port(port) -> int:
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise ValueError("The port must be a number") from None
    if not 1024 <= port <= 65535:
        raise ValueError("Choose a port between 1024 and 65535")
    cfg = config.load()
    if port in {a["port"] for a in apps.APPS.values()} | {e.get("port") for e in cfg.get("engines") or []}:
        raise ValueError(f"Port {port} is used by Flintbox itself; choose another one")
    return port


def update(body: dict) -> dict:
    """Change the settings (does not start or stop anything: see apply)."""
    port = check_port(body["port"]) if "port" in body else None
    cfg = config.load()
    s = cfg.setdefault("share", {})
    if port:
        s["port"] = port
    for k in ("enabled", "require_key"):
        if k in body:
            s[k] = bool(body[k])
    if "providers" in body:
        ids = {p["id"] for p in cfg["providers"]}
        s["providers"] = None if body["providers"] is None else [p for p in body["providers"] if p in ids]
    if not s.get("key") or body.get("new_key"):
        s["key"] = new_key()
    config.save(cfg)
    _routes["t"] = 0.0
    now = settings()
    audit.log("share_settings", enabled=now["enabled"], port=now["port"], key_required=now["require_key"],
              connections="local" if now["providers"] is None else now["providers"], replaced=bool(body.get("new_key")))
    return now


# ------------------------------------------------------------------ what is shared
def is_local(p: dict) -> bool:
    """A model program on this computer (engine, Ollama, LM Studio ...), not a cloud service or another PC."""
    if p.get("remote"):  # a rented machine: its address is this computer only because of the tunnel
        return False
    return bool(p.get("engine")) or (urlparse(p.get("base_url") or "").hostname or "") in LOOPBACK


def _is_self(p: dict, port: int) -> bool:
    """A connection to this very server would answer itself in a circle. One whose address cannot be read is left out too."""
    u = urlparse(p.get("base_url") or "")
    try:
        mine = u.port == port
    except ValueError:  # no address at all, e.g. port 80800
        return True
    return mine and (u.hostname or "") in {*LOOPBACK, *addresses()}


def shared_providers(cfg: dict | None = None) -> list[dict]:
    """The connections other computers may use, the active one first."""
    cfg = cfg or config.load()
    s = settings()
    out = [p for p in cfg["providers"]
           if (is_local(p) if s["providers"] is None else p["id"] in s["providers"])
           and not _is_self(p, s["port"]) and policy.provider_allowed(p.get("base_url") or "", bool(p.get("engine")))]
    active = (cfg.get("active") or {}).get("provider")
    return sorted(out, key=lambda p: p["id"] != active)


def _headers(p: dict) -> dict:
    h = {"Content-Type": "application/json", **(p.get("headers") or {})}
    if p.get("api_key"):
        h["Authorization"] = f"Bearer {p['api_key']}"
    return h


async def _provider_models(p: dict) -> list[str]:
    """provider_models, empty when it does not run."""
    return await provider_models(p) or []


async def provider_models(p: dict) -> list[str] | None:
    """The models of a connection: the ones in the picker, else all the server has. None when it does not run.
    An engine model needs no check: Flintbox starts it on the first request."""
    if p.get("engine"):
        return list(p.get("models") or [])
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(3, connect=1), verify=tls.verify(p), trust_env=tls.by_proxy(p["base_url"])) as c:
            r = await c.get(p["base_url"].rstrip("/") + "/models", headers=_headers(p))
        if r.status_code != 200:
            return list(p.get("models") or [])  # it runs, but has no list
        live = [m["id"] for m in r.json().get("data") or [] if isinstance(m, dict) and m.get("id")]
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    return list(p.get("models") or []) or live


_last: dict[str, list[str]] = {}  # connection -> its models when it answered last


async def routes(fresh: bool = False) -> dict[str, dict]:
    """{public model name: {"provider", "model", "ctx", "owner"}}, the active model first. The same name in two connections:
    the first in the settings keeps it, the other gets "@connection" added, whichever of them is active, and also while the
    program of the first is closed: a name never becomes another model by itself."""
    if not fresh and time.monotonic() - _routes["t"] < ROUTES_TTL and _routes["v"]:
        return _routes["v"]
    cfg = config.load()
    order = {p["id"]: i for i, p in enumerate(cfg["providers"])}
    provs = sorted(shared_providers(cfg), key=lambda p: order[p["id"]])
    lists = await asyncio.gather(*(_provider_models(p) for p in provs))
    out: dict[str, dict] = {}
    held: set[str] = set()  # names of programs that are closed now
    active = cfg.get("active") or {}
    for p, names in zip(provs, lists):
        if not names:
            held.update(p.get("models") or _last.get(p["id"], ()))
            continue
        _last[p["id"]] = names
        for n in names:
            out[n if n not in out and n not in held else f"{n}@{p['id']}"] = {
                "provider": p["id"], "model": n, "ctx": int(p.get("context_length") or 0), "owner": p.get("name") or p["id"]}
    # the model in use comes first: clients take it as their default
    now = (active.get("provider"), active.get("model"))
    out = dict(sorted(out.items(), key=lambda x: (x[1]["provider"] != now[0], (x[1]["provider"], x[1]["model"]) != now)))
    _routes.update(t=time.monotonic(), v=out)
    return out


def lookup(r: dict[str, dict], name: str) -> dict | None:
    """The model behind a name in routes()."""
    hit = r.get(name)
    if not hit and "@" in name:  # the full form also works for the one that has the plain name
        model, pid = name.rsplit("@", 1)
        hit = next((h for h in r.values() if (h["model"], h["provider"]) == (model, pid)), None)
    return hit


async def resolve(name: str) -> tuple[dict, str] | None:
    r = await routes()
    if name and name not in r:
        r = await routes(fresh=True)
    hit = lookup(r, name) if name else next(iter(r.values()), None)
    if not hit:
        return None
    p = next((p for p in shared_providers() if p["id"] == hit["provider"]), None)  # still shared?
    return (p, hit["model"]) if p else None


# ------------------------------------------------------------------ this computer's addresses
def addresses() -> list[str]:
    """This computer's private IPv4 addresses, the one of the default route first."""
    first = ""
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))  # a documentation address; connecting a UDP socket sends nothing
        first = s.getsockname()[0]
    found = [first] if first else []
    with contextlib.suppress(OSError):
        found += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    return [a for a in dict.fromkeys(found) if private(a) and not a.startswith(("127.", "169.254."))]


def private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    a = getattr(a, "ipv4_mapped", None) or a
    return a.version == 4 and any(a in n for n in NETWORKS)


# ------------------------------------------------------------------ the server
def _error(status: int, message: str, kind: str = "invalid_request_error") -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": kind, "code": status}}, status)


def _given(headers: dict) -> str:
    auth = headers.get("authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else headers.get("x-api-key", "")


def _serve_gate(headers: dict, ip: str, path: str) -> tuple[int, str] | dict:
    """The same for Flintbox Serve: why not, or who it is."""
    if not serve.network_ok(ip):
        return 403, "This computer's network may not use this server."
    if path == "/health":
        return serve.NOBODY
    s = settings()
    if not s["enabled"] or not policy.sharing_allowed():
        return 403, "The model server is switched off."
    who, why = serve.identify(_given(headers), s["key"], s["require_key"])
    if not who:
        return 401, why
    if who is serve.NOBODY and headers.get("origin"):
        return 403, "Requests from web pages need an API key."
    if serve.settings()["paused"]:
        return 503, "The model server is paused for maintenance. Try again later."
    return who


def _gate(headers: dict, ip: str) -> tuple[int, str] | None:
    """Why a request is refused (status, message), or None."""
    if not private(ip):
        return 403, "Only computers on the local network may use this server."
    s = settings()
    if not s["enabled"] or not policy.sharing_allowed():
        return 403, "Model sharing is switched off."
    if s["require_key"]:
        if not s["key"] or not hmac.compare_digest(_given(headers).encode(), s["key"].encode()):
            return 401, "Wrong or missing API key. It is in Flintbox on the computer that shares its models: Settings › Network sharing."
    elif headers.get("origin"):  # no key: at least no web page may use the models through a visitor's browser
        return 403, "Requests from web pages need an API key."
    return None


class _Gate:
    """Checks every request before its body is read."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            ip = (scope.get("client") or ("", 0))[0]
            hdr = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
            if serve.on():
                r = _serve_gate(hdr, ip, scope.get("path", ""))
                bad, scope["flintbox_key"] = (r, None) if isinstance(r, tuple) else (None, r)
            else:
                bad = _gate(hdr, ip)
            if bad:
                if bad[0] != 503 and time.time() - _refused.get(ip, 0) > 600:
                    _refused[ip] = time.time()
                    audit.log("share_refused", client=ip, status=bad[0], path=scope.get("path", ""))
                await _error(*bad, kind="authentication_error")(scope, receive, send)
                return
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4403})
            return
        await self.app(scope, receive, send)


web = FastAPI(title="Flintbox shared models", docs_url=None, redoc_url=None, openapi_url=None)
web.add_middleware(_Gate)


def _count(ip: str, model: str = ""):
    c = CLIENTS.setdefault(ip, {"requests": 0, "last": 0.0, "model": ""})
    c["last"] = time.time()
    if model:
        c["requests"] += 1
        c["model"] = model
        if time.time() - _noted.get((ip, model), 0) > 3600:  # once an hour, not every step of an agent
            _noted[(ip, model)] = time.time()
            audit.log("share_client", client=ip, model=model)


@web.get("/v1/models")
async def list_models(request: Request):
    _count(request.client.host)
    if serve.on():
        found = await serve.offered(request.scope["flintbox_key"])
    else:
        found = await routes(fresh=True)
    return {"object": "list", "data": [
        {"id": n, "object": "model", "created": 0, "owned_by": r["owner"], **({"context_length": r["ctx"]} if r["ctx"] else {})}
        for n, r in found.items()]}


@web.get("/health")
async def health():
    """For a monitor or a load balancer: no key needed, nothing told but this."""
    s = settings()
    ok = s["enabled"] and policy.sharing_allowed() and not (serve.on() and serve.settings()["paused"])
    return JSONResponse({"status": "ok" if ok else "off"}, 200 if ok else 503)


@web.get("/metrics")
async def metrics(request: Request):
    if not serve.on():
        return _error(404, "Not Found")
    if not request.scope["flintbox_key"].get("monitor"):
        return _error(403, "This needs an API key that may read the server's figures.")
    return Response(await asyncio.to_thread(serve.metrics), media_type="text/plain; version=0.0.4")


async def _read(request: Request) -> bytes | None:
    if int(request.headers.get("content-length") or 0) > MAX_BODY:
        return None
    buf = bytearray()
    async for part in request.stream():
        buf += part
        if len(buf) > MAX_BODY:
            return None
    return bytes(buf)


async def _until_gone(request: Request):
    while (await request.receive())["type"] != "http.disconnect":
        pass


@web.post("/v1/chat/completions")
@web.post("/v1/completions")
@web.post("/v1/embeddings")
async def forward(request: Request):
    try:
        raw = await _read(request)
        if raw is None:
            return _error(413, f"The request is larger than {MAX_BODY // 1024 // 1024} MB.")
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError
    except ValueError:
        return _error(400, "The request body must be a JSON object.")
    name, ip = str(body.get("model") or ""), request.client.host
    ticket = None
    if serve.on():
        who = request.scope["flintbox_key"]
        try:
            name, hits = await serve.pick(name, who)
        except (LookupError, PermissionError) as e:
            return _error(404 if isinstance(e, LookupError) else 403, str(e.args[0]))
        if limit := serve.over_limit(who):
            r = _error(429, limit[0], "rate_limit_error")
            r.headers["Retry-After"] = str(limit[1])
            return r
        _count(ip, name)
        ticket = serve.Ticket(who, ip, name, request.url.path.rsplit("/", 1)[-1])
        if request.url.path.endswith("completions"):
            ticket.meter.prepare(body)
    else:
        hit = await resolve(name)
        if not hit:
            return _error(404, f"The model “{name}” is not shared by this computer, or the program that runs it is not started."
                          if name else "This computer shares no model at the moment.")
        hits = [hit]
        _count(ip, hit[1])
    gone = asyncio.create_task(_until_gone(request))
    answer = None
    try:
        for n, (p, model) in enumerate(hits):
            answer = await _ask(p, model, body, request.url.path, gone, ticket, last=n + 1 == len(hits))
            if isinstance(answer, StreamingResponse) or answer.status_code not in (502, 503) or n + 1 == len(hits):
                break
            log.warning("%s does not answer: %s takes over", hits[n][1], hits[n + 1][1])
        return answer
    finally:
        gone.cancel()
        if ticket and not isinstance(answer, _Answer):
            ticket.end(answer.status_code if answer is not None else 499)


STALLED = 60.0  # s: a client that takes nothing of its answer for so long is treated as gone


class _Answer(StreamingResponse):
    """An answer that is passed on. Whatever happens to it, its place and its connection are given back."""

    def __init__(self, pieces, status: int, close, **kw):
        super().__init__(pieces, status, **kw)
        self.close = close

    async def __call__(self, scope, receive, send):
        stalled = False

        async def passed_on(message):  # it waits here once the buffers of the connection are full
            nonlocal stalled
            try:
                await asyncio.wait_for(send(message), STALLED)
            except asyncio.TimeoutError:
                stalled = True
                raise OSError("the client does not read its answer") from None
        try:
            await super().__call__(scope, receive, passed_on)
        except Exception:
            if not stalled:
                raise
            log.info("an answer was ended: its client read nothing for %d seconds", STALLED)
        finally:
            await asyncio.shield(self.close())


async def _ask(p: dict, model: str, body: dict, path: str, gone: asyncio.Task, ticket, last: bool) -> Response:
    """Ask one model: an _Answer, or an error (502 and 503: another model may take over)."""
    eid = p.get("engine")
    url = p["base_url"].rstrip("/") + "/" + path.removeprefix("/v1").lstrip("/")
    client = httpx.AsyncClient(timeout=httpx.Timeout(3600, connect=15), verify=tls.verify(p), trust_env=tls.by_proxy(p["base_url"]))

    async def send():
        nonlocal p, url
        if ticket:
            await ticket.enter(p, model)
        if eid:
            from . import engine
            try:
                await engine.ensure(eid)  # loads the model on first use; can take a minute
            except Exception as e:  # noqa: BLE001
                log.warning("engine model %s: %s", eid, e)
                raise serve.Busy(503, f"The model could not be started: {str(e).splitlines()[0][:300]}") from e
            p = engine.connection(p)
            url = p["base_url"].rstrip("/") + "/" + path.removeprefix("/v1").lstrip("/")
        return await client.send(client.build_request("POST", url, headers=_headers(p), json={**body, "model": model}), stream=True)

    ask = asyncio.create_task(send())
    up = None
    # waiting, loading and reading a long prompt take a while: when the client gives up meanwhile, the model must stop
    try:
        await asyncio.wait({ask, gone}, return_when=asyncio.FIRST_COMPLETED)
        if not ask.done():
            return _error(499, "The client closed the connection.")
        up = ask.result()
        if not last and up.status_code >= 500:  # it runs, but cannot answer
            await up.aclose()
            up = None
            return _error(502, f"{p.get('name') or p['id']} answered with an error.", "server_error")
    except serve.Busy as e:
        r = _error(e.args[0], e.args[1], "server_error" if e.args[0] == 503 else "rate_limit_error")
        if e.args[0] == 429:
            r.headers["Retry-After"] = "10"
        return r
    except ValueError:  # half an emoji, NaN: JSON for a program that reads it loosely, but it cannot be passed on
        return _error(400, "The request holds a character or a number that cannot be passed on (a cut-off emoji, NaN).")
    except httpx.HTTPError as e:
        return _error(502, f"{p.get('name') or p['id']} does not answer ({e.__class__.__name__}).", "server_error")
    finally:
        if up is None:
            ask.cancel()
            with contextlib.suppress(asyncio.CancelledError, httpx.HTTPError, serve.Busy, ValueError):
                await ask
            await client.aclose()
            if ticket:
                ticket.leave()

    closed, status = False, 499  # until the last byte is passed on, the client may still leave

    async def close():
        nonlocal closed
        if closed:
            return
        closed = True
        if eid:
            from . import engine
            engine.touch(eid)
        if ticket:
            ticket.end(status if up.status_code < 400 else up.status_code)
        await up.aclose()
        await client.aclose()

    async def pieces():
        nonlocal status
        try:
            async for b in up.aiter_bytes():
                if ticket:
                    b = ticket.meter.feed(b)
                if b:
                    yield b
            if ticket and (rest := ticket.meter.finish()):
                yield rest
            status = up.status_code
        except httpx.HTTPError as e:  # the status line is sent already: end the stream with an error event
            status = 502
            log.warning("%s broke off: %s", url, e)
            yield b'\n\ndata: {"error": {"message": "The model server broke off the answer.", "type": "server_error"}}\n\n'
        finally:
            await close()

    return _Answer(pieces(), up.status_code, close, media_type=up.headers.get("content-type", "application/json"),
                   headers={"Cache-Control": "no-store"})


def _bind(port: int) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: no other program can take the port over
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, port))
        return s
    except OSError as e:
        s.close()
        raise RuntimeError(f"Port {port} is used by another program (or reserved by Windows). Choose another port.") from e


def running() -> bool:
    t = _state["task"]
    return bool(t and not t.done())


async def stop() -> None:
    srv, task = _state["server"], _state["task"]
    _state.update(server=None, task=None, port=None)
    if not task:
        return
    srv.should_exit = True
    done, _ = await asyncio.wait({task}, timeout=5)
    if not done:
        srv.force_exit = True
        task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await task


async def _start(port: int, cert: tuple[str, str] | None = None) -> None:
    import uvicorn

    class Server(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self):  # Ctrl+C belongs to Flintbox's main server
            yield

    sock = _bind(port)
    srv = Server(uvicorn.Config(web, log_level="warning", log_config=None, lifespan="off", access_log=False,
                                proxy_headers=False, server_header=False, timeout_graceful_shutdown=2,
                                **({"ssl_certfile": cert[0], "ssl_keyfile": cert[1]} if cert else {})))
    task = asyncio.create_task(srv.serve(sockets=[sock]))
    while not srv.started and not task.done():
        await asyncio.sleep(0.02)
    if task.done():
        sock.close()
        raise RuntimeError(f"The sharing server did not start: {task.exception()}")
    _state.update(server=srv, task=task, port=port, cert=_stamp(cert))
    log.info("sharing models on port %s", port)


def _stamp(cert: tuple[str, str] | None) -> tuple | None:
    """The certificate and its age: a renewed one restarts the server."""
    return (*cert, *(Path(p).stat().st_mtime for p in cert)) if cert else None


async def step_aside(period: float = 2) -> None:
    """Flintbox Serve on the same computer takes the sharing over while it runs; afterwards this window shares again."""
    was = serve.active_elsewhere()
    while True:
        await asyncio.sleep(period)
        with contextlib.suppress(OSError):
            now = serve.active_elsewhere()
            if now != was:
                was = now
                await apply()


async def apply() -> None:
    """Make the server match the settings: start, stop, or move to another port."""
    async with _lock:
        s = settings()
        mine = serve.owner() if serve.on() else apps.APP == "core" and AVAILABLE and not serve.active_elsewhere()
        want = s["enabled"] and mine and policy.sharing_allowed()
        _state["error"], cert = "", None
        if want and serve.on():
            try:
                cert = serve.cert_files()
                if cert:
                    serve.check_cert(*cert)
            except ValueError as e:  # never fall back to an unencrypted server
                _state["error"], want = str(e), False
        if running() and (not want or _state["port"] != s["port"] or _state["cert"] != _stamp(cert)):
            await stop()
            audit.log("share", state="stopped")
        if want and not running():
            if not s["key"]:
                s = update({})
            try:
                await _start(s["port"], cert)
                audit.log("share", state="started", port=s["port"], key_required=s["require_key"])
            except Exception as e:  # noqa: BLE001 - Flintbox itself must start without it
                _state["error"] = str(e)
                log.warning("%s", e)


async def shutdown() -> None:
    async with _lock:
        await stop()


async def status() -> dict:
    """For the settings page. The key itself has its own call."""
    s = settings()
    cfg = config.load()
    ips = await asyncio.to_thread(addresses)
    shared = {p["id"] for p in shared_providers(cfg)}
    now = time.time()
    return {"enabled": s["enabled"], "running": running(), "error": _state["error"], "port": s["port"],
            "allowed": policy.sharing_allowed(), "require_key": s["require_key"], "key_forced": policy.token_forced(),
            "has_key": bool(s["key"]), "all_local": s["providers"] is None,
            "by_serve": apps.APP == "core" and serve.active_elsewhere(),
            "urls": [f"{'https' if serve.on() and _state['cert'] else 'http'}://{ip}:{s['port']}/v1" for ip in ips],
            "providers": [{"id": p["id"], "name": p.get("name") or p["id"], "local": is_local(p), "shared": p["id"] in shared,
                           "engine": bool(p.get("engine"))}
                          for p in cfg["providers"] if not _is_self(p, s["port"])],
            "clients": [{"ip": ip, "requests": c["requests"], "model": c["model"], "ago": int(now - c["last"])}
                        for ip, c in sorted(CLIENTS.items(), key=lambda x: -x[1]["last"])[:20]]}


async def models() -> list[dict]:
    return [{"id": n, "owner": r["owner"], "ctx": r["ctx"]} for n, r in (await routes(fresh=True)).items()]
