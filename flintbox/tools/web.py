"""Internet access: web_search (DuckDuckGo / SearXNG / Brave / Tavily) and web_fetch (HTML -> readable text)."""
from __future__ import annotations

import asyncio
import html
import re
import socket
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx

from . import ToolContext, ToolError, tool
from .. import config
from ..doctext import decode_html
from ..guard import private_host

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def _clean(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


async def _ddg(q: str, n: int):
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": UA}, follow_redirects=True) as c:
        r = await c.post("https://html.duckduckgo.com/html/", data={"q": q})
    out = []
    blocks = re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=<a[^>]+class="result__a"|$)',
                        r.text, re.S)
    for href, title, rest in blocks:
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
        if "duckduckgo.com/y.js" in href:
            continue  # ads
        sn = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', rest, re.S)
        out.append({"title": _clean(title), "url": href, "snippet": _clean(sn.group(1)) if sn else ""})
        if len(out) >= n:
            break
    return out


async def _ddgs(q: str, n: int):
    """Keyless metasearch via the `ddgs` library (handles tokens/backends that plain scraping can't)."""
    import asyncio

    def run():
        from ddgs import DDGS
        for backend in ("google", "auto"):
            try:
                res = DDGS().text(q, max_results=n + 4, backend=backend)
            except Exception:
                continue
            res = [r for r in res if str(r.get("href", "")).startswith("http")]
            if res:
                return [{"title": r.get("title", ""), "url": r["href"], "snippet": r.get("body", "")} for r in res[:n]]
        return []

    return await asyncio.to_thread(run)


def _bing_url(href: str) -> str:
    href = html.unescape(href)
    if "bing.com/ck/a" in href:
        u = parse_qs(urlparse(href).query).get("u", [""])[0]
        if u.startswith("a1"):
            import base64
            try:
                return base64.urlsafe_b64decode(u[2:] + "=" * (-len(u[2:]) % 4)).decode("utf-8", "replace")
            except Exception:
                pass
    return href


async def _bing(q: str, n: int):
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"},
                                 follow_redirects=True) as c:
        r = await c.get("https://www.bing.com/search", params={"q": q, "count": n})
    out = []
    for blk in r.text.split('class="b_algo"')[1:]:
        h = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        if not h:
            continue
        p = re.search(r'<p[^>]*>(.*?)</p>', blk, re.S)
        out.append({"title": _clean(h.group(2)), "url": _bing_url(h.group(1)),
                    "snippet": _clean(p.group(1)) if p else ""})
        if len(out) >= n:
            break
    return out


async def _searx(base: str, q: str, n: int):
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(base.rstrip("/") + "/search", params={"q": q, "format": "json"})
    r.raise_for_status()
    return [{"title": x.get("title"), "url": x.get("url"), "snippet": x.get("content", "")}
            for x in r.json().get("results", [])[:n]]


async def _brave(key: str, q: str, n: int):
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get("https://api.search.brave.com/res/v1/web/search", params={"q": q, "count": n},
                        headers={"X-Subscription-Token": key, "Accept": "application/json"})
    r.raise_for_status()
    return [{"title": x["title"], "url": x["url"], "snippet": _clean(x.get("description", ""))}
            for x in r.json().get("web", {}).get("results", [])[:n]]


async def _tavily(key: str, q: str, n: int):
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post("https://api.tavily.com/search", json={"api_key": key, "query": q, "max_results": n})
    r.raise_for_status()
    return [{"title": x["title"], "url": x["url"], "snippet": x.get("content", "")[:400]}
            for x in r.json().get("results", [])]


@tool("web_search", "Search the internet. Returns titles, URLs and snippets. Follow up with web_fetch to read pages.",
      {"properties": {"query": {"type": "string"}, "max_results": {"type": "integer"}}, "required": ["query"]},
      risk="network", toolset="web")
async def web_search(ctx: ToolContext, query: str, max_results: int = 8):
    cfg = config.load()
    sec, web = cfg.get("secrets", {}), cfg.get("web", {})
    n = max(1, min(int(max_results or 8), 20))
    engines = []
    eng = web.get("engine", "auto")
    if eng in ("auto", "tavily") and sec.get("TAVILY_API_KEY"):
        engines.append(lambda: _tavily(sec["TAVILY_API_KEY"], query, n))
    if eng in ("auto", "brave") and sec.get("BRAVE_API_KEY"):
        engines.append(lambda: _brave(sec["BRAVE_API_KEY"], query, n))
    if eng in ("auto", "searxng") and web.get("searxng_url"):
        engines.append(lambda: _searx(web["searxng_url"], query, n))
    if eng in ("auto", "duckduckgo"):
        engines.append(lambda: _ddgs(query, n))
        engines.append(lambda: _ddg(query, n))
    if eng in ("auto", "duckduckgo"):  # last-resort keyless fallback; never for an engine the user has chosen
        engines.append(lambda: _bing(query, n))
    if not engines:
        raise ToolError(f"The chosen search engine ({eng}) is not set up: its key or address is missing in Settings › Keys and web.")
    errors = []
    for e in engines:
        try:
            res = await e()
            if res:
                return "\n\n".join(f"{i}. {r['title']}\n   {r['url']}\n   {r['snippet']}" for i, r in enumerate(res, 1))
        except Exception as ex:  # try next engine
            errors.append(str(ex).split("\n")[0].replace(str(sec.get("TAVILY_API_KEY") or "\0"), "…"))
    raise ToolError("No results" + (f" (errors: {'; '.join(errors)})" if errors else ""))


_KEEP, _NESTED = "\x01", "\x02"  # a space inside <pre>; the beginning of a table in a table


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "select", "button", "textarea", "iframe"}
    BLOCK = {"p", "div", "section", "article", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "table",
             "blockquote", "form", "dt", "dd"}

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.base, self.title, self._in_title = [], 0, base, "", False
        self.href = None
        self.pre = 0
        self.rows: list = []  # for every open table: where its open row begins in `out`, or None

    def _end_row(self):
        """One row, one line, also when the page has a line (or a paragraph) per cell. The rows of tables that only lay out the
        page, with other tables or whole texts in them, stay as they are."""
        if not self.rows or self.rows[-1] is None:
            return
        at, self.rows[-1] = self.rows[-1], None
        row = "".join(self.out[at:])
        if len(row) <= 2000 and "\n#" not in row and _KEEP not in row and _NESTED not in row:
            self.out[at:] = ["\n" + " ".join(row.replace("\n- ", " ").split())]
        self.out.append(" |")

    def handle_starttag(self, tag, attrs):
        if tag == "table" and not self.skip:
            self.rows.append(None)
            if len(self.rows) > 1:
                self.out.append(_NESTED)
        elif tag == "tr" and not self.skip:
            self._end_row()
            if self.rows:
                self.rows[-1] = len(self.out)
        elif tag == "pre":
            self.pre += 1
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title" and not self.skip:  # not the title of a drawing in the page
            self._in_title = True
        elif tag in ("td", "th"):  # one row, one line: | KX-40 | 12500 |
            self.out.append(" | ")
        elif tag in self.BLOCK:
            self.out.append("\n")
            if tag.startswith("h") and len(tag) == 2:
                self.out.append("#" * int(tag[1]) + " ")
            if tag == "li":
                self.out.append("- ")
        elif tag == "a":
            try:  # in full, so that the model need not guess (and the guard can recognize) the address
                self.href = urljoin(self.base, dict(attrs).get("href") or "")
            except ValueError:
                self.href = None

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag == "tr" and not self.skip:
            self._end_row()
        elif tag == "table" and not self.skip:
            self._end_row()
            self.rows = self.rows[:-1]
        elif tag == "pre" and self.pre:
            self.pre -= 1
        elif tag == "a" and self.href and not self.skip:
            if self.href.startswith("http"):
                self.out.append(f" <{self.href}>")
            self.href = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip and not (self.rows and self.rows[-1] is None and data.isspace()):  # the line breaks between the rows
            self.out.append(data.expandtabs(4).replace(" ", _KEEP) if self.pre else data)  # code keeps its indentation

    def text(self):
        t = "".join(self.out).replace(_NESTED, "")
        t = re.sub(r"[ \t\r\f\v]+", " ", t)
        t = re.sub(r"(?m)^\s*(?:[-#]+\s*)?$", "", t)  # drop empty bullets / headings
        t = re.sub(r"\n\s*\n+", "\n\n", t)
        return t.strip().replace(_KEEP, " ")


async def _local(host: str) -> bool:
    """Does this name lead to this computer or the local network?"""
    if private_host(host):
        return True
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    return any(private_host(x[4][0]) for x in found)


MAX_BYTES = 20 << 20
_OFFICE = {"openxmlformats-officedocument.wordprocessingml.document": ".docx", "openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
           "openxmlformats-officedocument.presentationml.presentation": ".pptx", "opendocument.text": ".odt"}
_TEXTUAL = re.compile(r"text|html|xml|json|javascript|yaml|csv|^$", re.I)


async def _read(c: httpx.AsyncClient, url, kinds: re.Pattern, most: int) -> httpx.Response:
    """One answer, at most `most` bytes of it; the body only when its type is wanted: a link may lead to a disk image or a
    stream without an end."""
    async with asyncio.timeout(90), c.stream("GET", url) as r:
        body, size = [], 0
        if r.has_redirect_location or kinds.search(r.headers.get("content-type", "")):
            async for part in r.aiter_bytes():
                body.append(part)
                size += len(part)
                if size >= most:
                    break
        h = [(k, v) for k, v in r.headers.multi_items() if k.lower() not in ("content-encoding", "transfer-encoding", "content-length")]
        return httpx.Response(r.status_code, headers=h, content=b"".join(body), request=r.request)


async def _get(url: str, kinds: re.Pattern = _TEXTUAL, most: int = MAX_BYTES, named: str = "") -> httpx.Response:
    """Fetch, following redirects, but never from the internet into the local network: a page could otherwise make the
    agent talk to the router or to a program on this computer. `named`: what the user wrote; a name that only turns out to be
    in the local network is opened when it is in there."""
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": UA}, follow_redirects=False) as c:
        host = httpx.URL(url).host
        if not private_host(host) and host.lower() not in named.lower() and await _local(host):
            raise ToolError(f"{host} looks like a site on the internet but leads to this computer or the local network. Not opened. If "
                            "the user wants it, they have to write the address themselves.")
        r = await _read(c, url, kinds, most)
        for _ in range(10):
            if not r.has_redirect_location:
                return r
            here, there = r.url, r.url.join(r.headers["location"])
            if there.scheme not in ("http", "https"):
                raise ToolError(f"{here} redirects to {there.scheme}:, which is not a web page")
            if there.host != here.host and await _local(there.host) and not await _local(here.host):
                raise ToolError(f"{here.host} redirects to {there.host} in your local network. Not followed.")
            r = await _read(c, there, kinds, most)
    raise ToolError(f"Too many redirects for {url}")


@tool("web_fetch", "Fetch a URL and return readable text (HTML converted). Use offset to page through long pages.",
      {"properties": {"url": {"type": "string"}, "offset": {"type": "integer"},
                      "max_chars": {"type": "integer", "description": "default 8000"}}, "required": ["url"]},
      risk="network", toolset="web")
async def web_fetch(ctx: ToolContext, url: str, offset: int = 0, max_chars: int = 8000):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    said = ctx.agent._seen_text()[1] if ctx is not None and hasattr(ctx.agent, "_seen_text") else ""
    try:
        r = await _get(url, named=said)
    except TimeoutError:
        raise ToolError(f"{url} did not answer in time") from None
    ct = r.headers.get("content-type", "")
    if r.status_code >= 400:
        raise ToolError(f"HTTP {r.status_code} for {url}")
    office = next((e for k, e in _OFFICE.items() if k in ct.lower()), "")
    if office:
        from ..doctext import extract_bytes
        try:
            body, title = await asyncio.to_thread(extract_bytes, "x" + office, r.content), ""
        except Exception:  # noqa: BLE001 - damaged, protected or cut at MAX_BYTES
            return f"[{ct} content — it could not be read]"
    elif "html" in ct:
        def read():
            p = _Text(str(r.url))
            p.feed(decode_html(r.content, r.charset_encoding))
            return p.text(), p.title.strip()
        body, title = await asyncio.to_thread(read)
    elif ("json" in ct or "text" in ct or "xml" in ct) and not r.content.startswith(b"PK\x03\x04"):  # a template, a drawing ...: packed
        body, title = r.text, ""
    else:
        return f"[{ct or 'binary'} content — not text]"
    offset = max(0, int(offset or 0))
    max_chars = max(500, min(int(max_chars or 8000), 30000))
    chunk = body[offset: offset + max_chars]
    head = f"URL: {r.url}\n" + (f"Title: {title}\n" if title else "")
    tail = (f"\n… [{len(body) - offset - max_chars} more chars; call again with offset={offset + max_chars}]"
            if offset + max_chars < len(body) else "")
    return head + "\n" + chunk + tail
