"""Signing in to MCP servers in the browser (OAuth 2.1 with PKCE, as the MCP specification describes it).

The browser is opened only when the user presses *Sign in*. A connection that finds no valid sign-in says so and stops;
it never opens a page by itself. The answer comes back to a listener on 127.0.0.1 that lives as long as the sign-in. The
tokens are kept in a file of their own, encrypted for the Windows account, and are never shown to the model."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import html
import json
import os
import re
import threading
import time
import webbrowser
from urllib.parse import parse_qs, urlsplit

from mcp.client.auth import OAuthClientProvider
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthMetadata, OAuthToken

from . import config

PATH = config.DATA_DIR / "mcp-signins.json"
WAIT = 300  # seconds for the user to finish in the browser
LOCAL = ("127.0.0.1", "localhost", "::1")
NEEDED = "This server wants you to sign in: press Sign in at Extensions › Connectors."
_lock = threading.Lock()


class SignInError(Exception):
    """Shown to the user as it is."""


# ---------------------------------------------------------------- the file
@contextlib.contextmanager
def _file_lock(seconds: float = 5):
    """One Flintbox program at a time changes the file. A hanging one must not block the others for ever."""
    from . import datafiles
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(PATH.with_suffix(".lock"), "a+b") as fh:
        end = time.monotonic() + seconds
        while True:
            try:
                datafiles._flock(fh, True)
                break
            except OSError:
                if time.monotonic() >= end:
                    break
                time.sleep(0.02)
        yield  # closing the file frees it


def _read() -> dict:
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(d: dict) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name(f"{PATH.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(d, indent=1))
    tmp.replace(PATH)


def _pack(value: dict) -> str:
    raw = json.dumps(value)
    if config.IS_WIN:
        return config.PROTECTED + base64.b64encode(config._dpapi(raw.encode("utf-8"), True)).decode()
    return raw


def _unpack(text) -> dict:
    try:
        if str(text).startswith(config.PROTECTED):
            text = config._dpapi(base64.b64decode(text[len(config.PROTECTED):]), False).decode("utf-8")
        d = json.loads(text)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}  # made by another Windows account, or damaged: sign in again


def load(name: str, url: str) -> dict:
    """The sign-in of a server. It belongs to the address too: another address under the same name must not get it."""
    e = _read().get(name)
    return _unpack(e.get("data")) if isinstance(e, dict) and e.get("url") == url else {}


def store(name: str, url: str, data: dict) -> None:
    with _lock, _file_lock():
        d = _read()
        d[name] = {"url": url, "data": _pack(data)}
        _write(d)


def forget(name: str) -> bool:
    with _lock, _file_lock():
        d = _read()
        if name not in d:
            return False
        del d[name]
        _write(d)
        return True


def changed() -> float:
    """When a sign-in was last stored, by whichever Flintbox program."""
    try:
        return PATH.stat().st_mtime
    except OSError:
        return 0.0


def signed_in(name: str, url: str) -> bool:
    return bool(load(name, url).get("tokens"))


# ---------------------------------------------------------------- the browser's answer
class Listener:
    """Waits on 127.0.0.1 for the one request that belongs to this sign-in; everything else is refused."""

    def __init__(self):
        self.state, self.url = "", ""
        self._answer: asyncio.Future = asyncio.get_running_loop().create_future()
        self._server = None

    async def open(self) -> str:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}/callback"
        return self.url

    async def _serve(self, r, w):
        try:
            line = await asyncio.wait_for(r.readline(), 10)
            m = re.match(rb"GET (/\S*) HTTP/1", line)
            u = urlsplit(m.group(1).decode("ascii", "replace")) if m else None
            q = {k: v[0] for k, v in parse_qs(u.query).items()} if u else {}
            mine = bool(u) and u.path == "/callback" and bool(self.state) and q.get("state") == self.state
            if mine and not self._answer.done():
                self._answer.set_result(q)
            text = ("Sign-in not completed. You can close this tab and go back to Flintbox." if q.get("error") else
                    "Flintbox has received the sign-in. You can close this tab.") if mine else "This address belongs to Flintbox."
            body = (f"<!doctype html><meta charset=utf-8><title>Flintbox</title><body style='font:16px system-ui;margin:15vh auto;"
                    f"max-width:32em;text-align:center'>{html.escape(text)}").encode()
            w.write(f"HTTP/1.1 {'200 OK' if mine else '404 Not Found'}\r\nContent-Type: text/html; charset=utf-8\r\n"
                    f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                    f"Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'\r\nConnection: close\r\n\r\n".encode() + body)
            await w.drain()
        except (OSError, ValueError, asyncio.TimeoutError):
            pass
        finally:
            w.close()

    async def wait(self) -> dict:
        try:
            return await asyncio.wait_for(asyncio.shield(self._answer), WAIT)
        except asyncio.TimeoutError:
            raise SignInError("The sign-in was not finished in the browser. Press Sign in to try again.") from None

    def close(self):
        if self._server:
            self._server.close()
        if not self._answer.done():
            self._answer.cancel()


def _safe_address(url: str) -> bool:
    """The addresses come from the server: only a web page over https may be opened, never a file or a program."""
    u = urlsplit(str(url))
    return bool(u.hostname) and (u.scheme == "https" or (u.scheme == "http" and u.hostname in LOCAL))


# ---------------------------------------------------------------- the connection's side
class _Storage:
    def __init__(self, name: str, url: str, fresh: bool):
        self.name, self.url, self.owner = name, url, None
        self.data = {} if fresh else load(name, url)

    async def get_tokens(self):
        t = self.data.get("tokens")
        return OAuthToken.model_validate(t) if t else None

    async def get_client_info(self):
        c = self.data.get("client")
        return OAuthClientInformationFull.model_validate(c) if c else None

    async def set_client_info(self, info):
        self.data["client"] = info.model_dump(mode="json", exclude_none=True)  # written together with the tokens

    async def set_tokens(self, tokens):
        self.data["tokens"] = tokens.model_dump(mode="json", exclude_none=True)
        self.data["expires_at"] = time.time() + tokens.expires_in if tokens.expires_in else None
        meta = self.owner.context.oauth_metadata if self.owner else None
        if meta:
            self.data["metadata"] = meta.model_dump(mode="json", exclude_none=True)
        await asyncio.to_thread(store, self.name, self.url, self.data)


class SignIn(OAuthClientProvider):
    """`listener` is set only while the user signs in. Without it a missing or expired sign-in ends the connection."""

    def __init__(self, name: str, url: str, listener: Listener | None = None, on_page=None):
        self._seen = 0.0  # the state of the file that was looked at last
        self.needed = False  # the server refused: the user has to sign in
        self.failed: SignInError | None = None  # why the sign-in ended: the library may wrap it on its way out
        self.listener, self.on_page = listener, on_page
        st = _Storage(name, url, fresh=listener is not None)
        st.owner = self
        super().__init__(url, OAuthClientMetadata(
            client_name="Flintbox", redirect_uris=[listener.url if listener else "http://127.0.0.1/callback"],
            grant_types=["authorization_code", "refresh_token"], response_types=["code"], token_endpoint_auth_method="none"),
            st, self._open_page, self._answer)

    async def _initialize(self):
        await super()._initialize()
        # the library forgets both between two starts, and then asks for a new sign-in instead of renewing the old one
        data = self.context.storage.data
        self.context.token_expiry_time = data.get("expires_at")
        if data.get("metadata"):
            self.context.oauth_metadata = OAuthMetadata.model_validate(data["metadata"])

    async def _read_again(self):
        """Another Flintbox program may have renewed this sign-in; many services accept a refresh token only once."""
        try:
            now = PATH.stat().st_mtime_ns
        except OSError:
            return
        if now != self._seen:
            self._seen, st = now, self.context.storage
            data = await asyncio.to_thread(load, st.name, st.url)
            if data.get("tokens") and data["tokens"] != st.data.get("tokens"):
                st.data = data
                await self._initialize()

    async def _renewal(self):
        """The lock for a renewal, when one is needed: the others wait and then use the new sign-in."""
        if not self._initialized:
            await self._initialize()
        await self._read_again()
        c, fh = self.context, None
        if c.is_token_valid() or not c.can_refresh_token():
            return None
        from . import datafiles
        end = time.monotonic() + 20
        fh = open(PATH.with_suffix(".renew"), "a+b")  # noqa: SIM115 - held until the new sign-in is stored
        try:
            while time.monotonic() < end:
                try:
                    datafiles._flock(fh, True)
                    break
                except OSError:
                    await asyncio.sleep(0.1)
            await self._read_again()
        except BaseException:
            fh.close()
            raise
        if c.is_token_valid():
            fh.close()
            return None
        return fh

    async def async_auth_flow(self, request):
        lock = await self._renewal() if not self.listener else None
        flow = super().async_auth_flow(request)
        try:
            out = await flow.__anext__()
            while True:
                if lock and out is request:  # renewed; the request itself may take long
                    lock.close()
                    lock = None
                response = yield out
                out = await flow.asend(response)
        except StopAsyncIteration:
            return
        finally:
            if lock:
                lock.close()
            await flow.aclose()

    async def _open_page(self, url: str):
        if not self.listener:
            self.needed = True
            raise SignInError(NEEDED)
        try:
            await self._show(url)
        except SignInError as e:
            self.failed = e
            raise

    async def _show(self, url: str):
        if self.listener.state:
            raise SignInError("The server did not accept the sign-in that was just made.")
        meta = self.context.oauth_metadata
        if not _safe_address(url) or (meta and not _safe_address(meta.token_endpoint)):
            raise SignInError("The server names a sign-in page that is not a secure web address. Nothing was opened.")
        self.listener.state = parse_qs(urlsplit(url).query).get("state", [""])[0]
        if self.on_page:
            self.on_page(url)
        await asyncio.to_thread(webbrowser.open, url)

    async def _answer(self):
        try:
            return await self._result()
        except SignInError as e:
            self.failed = e
            raise

    async def _result(self):
        q = await self.listener.wait()
        if q.get("error"):
            why = re.sub(r"[^\w .,:;'()/-]", " ", q.get("error_description") or q["error"])[:200]
            raise SignInError(f"The sign-in was refused: {why}")
        try:
            from mcp.client.auth import AuthorizationCodeResult
        except ImportError:  # MCP SDK 1.x
            return q.get("code", ""), q.get("state")
        return AuthorizationCodeResult(code=q.get("code", ""), state=q.get("state"), iss=q.get("iss"))


def explain(e: BaseException) -> str:
    """An error of the sign-in in words a user can act on."""
    if isinstance(e, SignInError):
        return str(e)
    if type(e).__name__ == "OAuthRegistrationError":
        return ("This server does not let programs register for a sign-in in the browser. Create a key on its website and add the "
                "server with an Authorization header instead (see Add manually).")
    return f"The sign-in failed: {e}"[:400]
