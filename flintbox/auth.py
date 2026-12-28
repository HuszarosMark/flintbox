"""Access token of the local Flintbox server.

Every Flintbox program serves its API on 127.0.0.1, which every program and every user signed in to the same
computer can reach. The token closes that door: it is a random secret in ~/.flintbox/.api-token (a file only the
user's account can read), and every API call and WebSocket must present it.

- The desktop window opens /auth?token=… once; the server answers with an HttpOnly, SameSite=Strict cookie, so the
  page's own requests carry it and the page's scripts never see it. It holds a value made from the token, for this port only.
- The VS Code extension reads the file and sends the token in a header (REST) or the query (WebSocket).
- The page itself (/, /static/…) is served without it: it holds no data.
"""
from __future__ import annotations

import hmac
import os
import re
import secrets
from pathlib import Path

from .config import DATA_DIR, IS_WIN

TOKEN_PATH = DATA_DIR / ".api-token"
COOKIE = "flintbox_token"
HEADER = "x-flintbox-token"
OPEN_PATHS = ("/", "/auth", "/favicon.ico")
_cache: dict = {}
# a server started by the VS Code extension gets its token in the environment; take it out at once, so commands the
# agent runs (child processes inherit the environment) never see it
_ENV_TOKEN = os.environ.pop("FLINTBOX_API_TOKEN", "")


def _restrict(p: Path):
    """Only the user's own account may read the file."""
    if IS_WIN:
        try:
            import subprocess
            user = os.environ.get("USERNAME", "")
            dom = os.environ.get("USERDOMAIN", "")
            who = f"{dom}\\{user}" if dom else user
            kw = {"capture_output": True, "timeout": 15, "creationflags": subprocess.CREATE_NO_WINDOW}
            # grant first; drop the inherited entries only when the grant worked (never lock the user out)
            if user and subprocess.run(["icacls", str(p), "/grant:r", f"{who}:F"], **kw).returncode == 0:
                subprocess.run(["icacls", str(p), "/inheritance:r"], **kw)
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass


def token(create: bool = True) -> str:
    if _ENV_TOKEN:
        return _ENV_TOKEN
    try:
        st = TOKEN_PATH.stat()
        if _cache.get("m") == st.st_mtime_ns:
            return _cache["t"]
        t = TOKEN_PATH.read_text(encoding="utf-8").strip()
        if len(t) >= 32:
            _cache.update(m=st.st_mtime_ns, t=t)
            return t
    except OSError:
        pass
    if not create:
        return ""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    t = secrets.token_urlsafe(32)
    tmp = TOKEN_PATH.with_name(f".api-token.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(t)
        fh.flush()
        os.fsync(fh.fileno())
    _restrict(tmp)
    try:
        if TOKEN_PATH.exists():  # another Flintbox program made one meanwhile: use that
            if made := token(create=False):
                tmp.unlink(missing_ok=True)
                return made
        tmp.replace(TOKEN_PATH)  # also in place of an empty or cut one, which would lock every program out
    except OSError:
        tmp.unlink(missing_ok=True)
        return token(create=False) or t
    _cache.clear()
    return token(create=False) or t


def valid(given: str | None) -> bool:
    t = token()
    return bool(given) and bool(t) and hmac.compare_digest(given.encode(), t.encode())


def _port(host: str | None) -> str:
    return m[1] if (m := re.search(r":(\d+)$", host or "")) else ""


def cookie(host: str | None) -> tuple[str, str]:
    """(name, value) of the page's cookie. The browser sends cookies to every server on 127.0.0.1, whatever its port, so
    this one holds not the token but a value that only the server at this port accepts."""
    port = _port(host)
    return f"{COOKIE}_{port}" if port else COOKIE, hmac.new(token().encode(), f"cookie:{port}".encode(), "sha256").hexdigest()


def required() -> bool:
    from . import config, policy
    return policy.token_forced() or bool((config.load().get("security") or {}).get("require_token", True))


def open_path(path: str) -> bool:
    return path in OPEN_PATHS or path.startswith("/static/")


def presented(headers: dict, query: str) -> str:
    """The token a request carries (header, bearer, cookie or ?token=)."""
    if headers.get(HEADER):
        return headers[HEADER]
    a = headers.get("authorization", "")
    if a.lower().startswith("bearer "):
        return a[7:].strip()
    if headers.get("cookie"):
        name, value = cookie(headers.get("host"))
        for part in headers["cookie"].split(";"):
            k, _, v = part.strip().partition("=")
            if k == name and hmac.compare_digest(v.encode(), value.encode()):
                return token()
    from urllib.parse import parse_qs
    q = parse_qs(query or "")
    return (q.get("token") or [""])[0]


def headers() -> dict:
    """For Flintbox's own calls to a Flintbox server."""
    return {HEADER: token()}
