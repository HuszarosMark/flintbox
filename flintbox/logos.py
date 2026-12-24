"""Logos of plugins, skills and MCP servers on the Extensions page.

Each item gets a list of references, best first; the page asks /api/logo for them, and the first one that exists wins:
  file:<marketplace>/<path>   an icon that came with the marketplace
  url:https://…               the icon a server names in the MCP registry
  site:<domain>               the icon of its website, from DuckDuckGo's icon service
  gh:<owner>                  the GitHub picture of the owner of its repository
Pictures are loaded by the server, not by the page: from public addresses only, kept for a month in the data folder.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from .config import DATA_DIR

CACHE = DATA_DIR / "cache" / "logos"
MAX_BYTES, KEEP, RETRY = 600_000, 30 * 86400, 3 * 86400
RETRY_SITE = 600  # the icon service says "none" for a site it is only just looking up
# names in the official marketplace and usual MCP servers whose own page is not their maker's
OWNERS = {"asana": "asana", "context7": "upstash", "firebase": "firebase", "github": "github", "gitlab": "gitlabhq",
          "laravel-boost": "laravel", "linear": "linear", "playwright": "microsoft", "serena": "oraios",
          "terraform": "hashicorp", "discord": "discord", "telegram": "telegramdesktop", "imessage": "apple",
          "fusion": "Autodesk", "autodesk-fusion": "Autodesk", "fusion360": "Autodesk", "notion": "makenotion",
          "slack": "slackapi", "supabase": "supabase", "figma": "figma", "postgres": "postgres", "blender": "blender"}
# many different makers live under these: their icon would be the host's, not the maker's
SHARED = ("github.com", "github.io", "githubusercontent.com", "gitlab.com", "npmjs.com", "pypi.org", "vercel.app",
          "netlify.app", "workers.dev", "pages.dev", "herokuapp.com", "onrender.com", "fly.dev", "railway.app", "run.app",
          "azurewebsites.net", "amazonaws.com", "cloudfront.net", "web.app", "replit.app", "smithery.ai", "ngrok.app")
_DOMAIN = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}")
_OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_gate = asyncio.Semaphore(24)
_busy: dict[str, asyncio.Task] = {}


# ------------------------------------------------------------------ references
def page_refs(url: str) -> list[str]:
    """The logo references a web address gives: its site, or the owner of a GitHub repository."""
    try:
        u = urlsplit(url or "")
        host = (u.hostname or "").lower()
    except ValueError:
        return []
    if host in ("github.com", "www.github.com"):
        owner = u.path.strip("/").split("/")[0]
        return [f"gh:{owner}"] if _OWNER.fullmatch(owner) else []
    if host.endswith(".github.io"):
        return [f"gh:{host.split('.')[0]}"]
    if not _DOMAIN.fullmatch(host) or any(host == s or host.endswith("." + s) for s in SHARED):
        return []
    return [f"site:{host.removeprefix('www.')}"]


def refs(name: str = "", pages=(), icons=(), files=()) -> list[str]:
    out = [f"file:{f}" for f in files]
    out += [f"url:{i['src']}" for i in sorted((i for i in icons or [] if isinstance(i, dict)), key=lambda i: "svg" in str(i.get("mimeType")))
            if str(i.get("src", "")).startswith("https://")][:2]
    if name.lower() in OWNERS:
        out.append(f"gh:{OWNERS[name.lower()]}")
    for p in pages:
        out += page_refs(p)
    return list(dict.fromkeys(out))[:4]


def plugin_refs(p: dict, root: Path | None = None) -> list[str]:
    """root: the folder of its marketplace, when that is on this computer."""
    src, files = p.get("source"), []
    if root and isinstance(src, str):
        for f in (".claude-plugin/icon.png", ".claude-plugin/icon.svg", "icon.png", "logo.png"):
            if (root / src / f).is_file():
                files.append(f"{p['marketplace']}/{Path(src).as_posix()}/{f}")
                break
    repo = src.get("url") or (f"https://github.com/{src['repo']}" if src.get("repo") else "") if isinstance(src, dict) else ""
    return refs(p["name"], [p.get("homepage", ""), repo, "https://github.com/anthropics" if isinstance(src, str) and
                            p["marketplace"] in ("claude-plugins-official", "anthropic-agent-skills") else ""], files=files)


# ------------------------------------------------------------------ pictures
def kind(data: bytes) -> str:
    """The picture type by content; "" when it is none (an error page, for example)."""
    for magic, t in ((b"\x89PNG", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF8", "image/gif"), (b"\0\0\1\0", "image/x-icon")):
        if data.startswith(magic):
            return t
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:600].lstrip(b"\xef\xbb\xbf \r\n\t")
    return "image/svg+xml" if head.startswith((b"<svg", b"<?xml", b"<!--", b"<!DOCTYPE svg")) and b"<svg" in data[:4000] else ""


async def _download(url: str) -> bytes:
    from .assistant import _public
    async with httpx.AsyncClient(timeout=8, headers={"User-Agent": "Mozilla/5.0 Flintbox"}) as c:
        for _ in range(4):  # each redirect is checked like the first address
            await asyncio.to_thread(_public, url)
            async with c.stream("GET", url) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    if not url.startswith("https://"):
                        return b""
                    continue
                if r.status_code == 429 or r.status_code >= 500:
                    raise RuntimeError("busy")  # says nothing about the logo: not remembered
                if r.status_code != 200:
                    return b""
                data = bytearray()
                async for part in r.aiter_bytes():
                    data += part
                    if len(data) > MAX_BYTES:
                        return b""
                return bytes(data) if kind(bytes(data)) else b""
    return b""


async def _fetch(ref: str) -> bytes:
    how, _, what = ref.partition(":")
    if how == "gh" and _OWNER.fullmatch(what):
        return await _download(f"https://github.com/{what}.png?size=96")
    if how == "url" and what.startswith("https://"):
        return await _download(what)
    if how == "site" and _DOMAIN.fullmatch(what):
        data = await _download(f"https://icons.duckduckgo.com/ip3/{what}.ico")
        parent = what.split(".", 1)[1]  # mcp.example.com has none: example.com
        if not data and _DOMAIN.fullmatch(parent):
            data = await _download(f"https://icons.duckduckgo.com/ip3/{parent}.ico")
        return data
    return b""


def _file(ref: str) -> bytes:
    from . import plugins
    name, _, rel = ref.removeprefix("file:").partition("/")
    m = next((m for m in plugins.marketplaces() if m["name"] == name), None)
    root = plugins.market_path(m) if m else None
    if not root:
        return b""
    try:
        p = plugins._rel(root, rel)
        data = p.read_bytes() if p.is_file() and p.stat().st_size <= MAX_BYTES else b""
    except (OSError, RuntimeError):
        return b""
    return data if kind(data) else b""


async def _load(ref: str, f: Path) -> bytes:
    try:
        async with _gate:
            data = await _fetch(ref)
    except (httpx.HTTPError, httpx.InvalidURL, RuntimeError, ValueError):  # offline or unreachable: asked again next time
        return b""
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)  # empty: there is none, not asked again for some days
    return data


async def get(ref: str) -> bytes:
    """The picture of a reference; b"" when there is none."""
    if ref.startswith("file:"):
        return await asyncio.to_thread(_file, ref)
    f = CACHE / hashlib.sha256(ref.encode()).hexdigest()[:32]
    if f.exists():
        data = f.read_bytes()
        if time.time() - f.stat().st_mtime < (KEEP if data else RETRY_SITE if ref.startswith("site:") else RETRY):
            return data
    if ref not in _busy:
        _busy[ref] = asyncio.create_task(_load(ref, f))
        _busy[ref].add_done_callback(lambda _: _busy.pop(ref, None))
    return await asyncio.shield(_busy[ref])


async def first(refs: list[str]) -> bytes:
    for ref in refs:
        if data := await get(ref):
            return data
    return b""
