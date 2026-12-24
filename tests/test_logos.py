"""Logos on the Extensions page: where they come from, and that nothing but pictures from public addresses gets in."""
import asyncio

import pytest

from flintbox import assistant, logos, plugins

PNG, SVG = b"\x89PNG\r\n\x1a\nrest", b'<svg xmlns="http://www.w3.org/2000/svg"/>'


@pytest.mark.parametrize("url, want", [
    ("https://github.com/obra/superpowers", ["gh:obra"]), ("https://servicenow.github.io/sdk/", ["gh:servicenow"]),
    ("https://www.canva.com/x", ["site:canva.com"]), ("https://mcp.linear.app/mcp", ["site:mcp.linear.app"]),
    ("https://someone.vercel.app/mcp", []), ("https://gitlab.com/a/b", []), ("http://127.0.0.1:27182/mcp", []),
    ("http://localhost:1/x", []), ("", []), ("https://github.com/", []), ("https://github.com/a%2fb/c", []), ("https://[bad", [])])
def test_references_from_an_address(url, want):
    assert logos.page_refs(url) == want


def test_the_best_reference_comes_first():
    icons = [{"src": "https://x.ai/a.svg", "mimeType": "image/svg+xml"}, {"src": "https://x.ai/a.png", "mimeType": "image/png"},
             {"src": "http://x.ai/b.png"}, "nonsense"]
    assert logos.refs(icons=icons, pages=["https://x.ai", "https://x.ai/docs"]) == ["url:https://x.ai/a.png", "url:https://x.ai/a.svg", "site:x.ai"]
    assert logos.refs("fusion", ["http://127.0.0.1:27182/mcp"]) == ["gh:Autodesk"]


def test_plugins_of_the_marketplace(tmp_path):
    (tmp_path / "plugins/kit/.claude-plugin").mkdir(parents=True)
    (tmp_path / "plugins/kit/.claude-plugin/icon.png").write_bytes(PNG)
    base = {"marketplace": "claude-plugins-official"}
    assert logos.plugin_refs({**base, "name": "kit", "source": "./plugins/kit"}, tmp_path) == [
        "file:claude-plugins-official/plugins/kit/.claude-plugin/icon.png", "gh:anthropics"]
    page = "https://github.com/anthropics/claude-plugins-public/tree/main/external_plugins/linear"
    assert logos.plugin_refs({**base, "name": "linear", "source": "./external_plugins/linear", "homepage": page}, tmp_path)[0] == "gh:linear"
    assert logos.plugin_refs({**base, "name": "sap", "homepage": "", "source": {"source": "url", "url": "https://github.com/SAP/x.git"}}) == ["gh:SAP"]


def test_only_pictures_count():
    assert logos.kind(PNG) == "image/png" and logos.kind(b"\n" + SVG) == "image/svg+xml"
    assert logos.kind(b"<!DOCTYPE html><html><svg></svg></html>") == logos.kind(b"") == logos.kind(b"<?xml version='1.0'?><rss/>") == ""


def test_a_marketplace_file_stays_inside_its_folder(tmp_path, monkeypatch):
    root = tmp_path / "m"
    root.mkdir()
    (root / "a.png").write_bytes(PNG)
    (root / "a.txt").write_text("secret")
    (tmp_path / "out.png").write_bytes(PNG)
    monkeypatch.setattr(plugins, "marketplaces", lambda: [{"name": "m"}])
    monkeypatch.setattr(plugins, "market_path", lambda m: root)
    assert logos._file("file:m/a.png") == PNG
    assert logos._file("file:m/../out.png") == logos._file("file:m/a.txt") == logos._file("file:other/a.png") == b""


@pytest.fixture
def web(monkeypatch, tmp_path):
    """web(pages) -> the addresses asked for; pages: address -> (status, body, headers)."""
    import httpx
    real, asked = httpx.AsyncClient, []
    monkeypatch.setattr(logos, "CACHE", tmp_path / "logos")
    monkeypatch.setattr(logos, "_gate", asyncio.Semaphore(4))
    monkeypatch.setattr(assistant.socket, "getaddrinfo", lambda host, port: [(0, 0, 0, "", ("10.0.0.1" if "intern" in host else "93.184.216.34", 0))])

    def start(pages):
        def answer(req):
            asked.append(str(req.url))
            status, body, head = pages.get(str(req.url), (404, PNG, {}))
            return httpx.Response(status, content=body, headers=head)
        monkeypatch.setattr(logos.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
        return asked
    return start


def test_loaded_once_and_a_missing_one_is_remembered(run, web):
    asked = web({"https://github.com/obra.png?size=96": (200, PNG, {})})

    async def go():
        assert await asyncio.gather(*(logos.get("gh:obra") for _ in range(5))) == [PNG] * 5
        assert await logos.get("gh:obra") == PNG
        assert await logos.get("gh:nobody") == await logos.get("gh:nobody") == b""
    run(go())
    assert len(asked) == 2


def test_a_server_address_falls_back_to_its_company(run, web):
    web({"https://icons.duckduckgo.com/ip3/linear.app.ico": (200, b"\0\0\1\0ico", {})})
    assert run(logos.get("site:mcp.linear.app")).startswith(b"\0\0\1\0")


def test_no_private_addresses_no_pages_no_huge_files(run, web):
    asked = web({"https://a.com/i.png": (302, b"", {"location": "https://intern.a.com/i.png"}), "https://a.com/page": (200, b"<html>", {}),
                 "https://a.com/plain": (302, b"", {"location": "http://a.com/i.png"}), "https://a.com/big": (200, PNG + b"0" * logos.MAX_BYTES, {})})

    async def go():
        for u in ("https://a.com/i.png", "https://intern.a.com/i.png", "https://a.com/page", "https://a.com/plain", "https://a.com/big"):
            assert await logos.get("url:" + u) == b"", u
        for bad in ("url:http://a.com/x", "url:file:///c:/x", "gh:../x", "site:127.0.0.1", "nonsense"):
            assert await logos.get(bad) == b"", bad
    run(go())
    assert not [u for u in asked if "intern" in u]


def test_the_page_gets_pictures_that_cannot_run_anything(monkeypatch):
    from fastapi.testclient import TestClient

    from flintbox import auth
    from flintbox.server import app

    async def get(ref):
        if ref == "gh:slow":
            await asyncio.sleep(60)
        return SVG if ref == "gh:a" else b""
    monkeypatch.setattr(logos, "get", get)
    c = TestClient(app, base_url="http://127.0.0.1", headers=auth.headers())
    r = c.get("/api/logo?r=gh:none&r=gh:a")
    assert r.content == SVG and r.headers["content-type"] == "image/svg+xml" and "sandbox" in r.headers["content-security-policy"]
    assert c.get("/api/logo?r=gh:none").status_code == c.get("/api/logo").status_code == 404
    assert c.get("/api/logo?r=gh:slow").status_code == 503


def test_a_busy_site_is_asked_again(run, web):
    asked = web({"https://a.com/i.png": (503, b"", {})})

    async def go():
        assert await logos.get("url:https://a.com/i.png") == await logos.get("url:https://a.com/i.png") == b""
    run(go())
    assert len(asked) == 2
