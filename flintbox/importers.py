"""Import providers and MCP servers from Goose, Claude Desktop, Claude Code, Cursor, VS Code."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import yaml

HOME = Path.home()
APPDATA = Path(os.environ.get("APPDATA", HOME / "AppData" / "Roaming"))


def _goose_dir() -> Path:
    for p in (APPDATA / "Block" / "goose" / "config", HOME / ".config" / "goose"):
        if p.exists():
            return p
    return APPDATA / "Block" / "goose" / "config"


def import_goose_providers(cfg: dict) -> list[str]:
    gdir = _goose_dir()
    added = []
    cp = gdir / "custom_providers"
    active = None
    try:
        gcfg = yaml.safe_load((gdir / "config.yaml").read_text(encoding="utf-8")) or {}
        active = gcfg.get("active_provider")
    except Exception:
        gcfg = {}
    if not cp.exists():
        return added
    existing = {p["id"] for p in cfg["providers"]}
    for f in sorted(cp.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if d.get("engine") not in (None, "openai"):
            continue
        base = (d.get("base_url") or "").rstrip("/")
        bp = (d.get("base_path") or "").strip("/")
        if bp.endswith("chat/completions"):
            prefix = bp[: -len("chat/completions")].strip("/")
            if prefix:
                base = f"{base}/{prefix}"
        elif not base.endswith("/v1"):
            base = base + "/v1"
        key = ""
        auth = (d.get("headers") or {}).get("Authorization", "")
        if auth.lower().startswith("bearer "):
            key = auth[7:]
        models = [m["name"] for m in d.get("models", []) if m.get("name")]
        ctx = next((m.get("context_limit") for m in d.get("models", []) if m.get("context_limit")), None)
        pid = d.get("name") or f.stem
        if pid in existing:
            continue
        cfg["providers"].append(
            {
                "id": pid,
                "name": d.get("display_name") or pid,
                "base_url": base,
                "api_key": key,
                "models": models,
                "context_length": ctx or 32768,
                "vision": any(m.get("supports_vision") for m in d.get("models", [])),
            }
        )
        added.append(pid)
        if pid == active and models:
            cfg["active"] = {"provider": pid, "model": models[0]}
    return added


def _std_servers(servers: dict) -> dict:
    out = {}
    for name, s in (servers or {}).items():
        if not isinstance(s, dict):
            continue
        t = s.get("type") or ("stdio" if s.get("command") else "http")
        if t in ("streamable-http", "streamable_http", "streamableHttp"):
            t = "http"
        e = {"type": t, "enabled": not s.get("disabled", False)}
        if t == "stdio":
            e.update(command=s.get("command"), args=s.get("args", []), env=s.get("env", {}))
        else:
            e.update(url=s.get("url") or s.get("serverUrl"), headers=s.get("headers", {}))
        out[name] = e
    return out


def import_goose_extensions() -> dict:
    try:
        g = yaml.safe_load((_goose_dir() / "config.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    out = {}
    for name, e in (g.get("extensions") or {}).items():
        t = e.get("type")
        if t == "stdio":
            out[name] = {"type": "stdio", "command": e.get("cmd"), "args": e.get("args", []),
                         "env": e.get("envs", {}), "enabled": bool(e.get("enabled"))}
        elif t in ("streamable_http", "sse"):
            out[name] = {"type": "http" if t == "streamable_http" else "sse", "url": e.get("uri"),
                         "headers": e.get("headers", {}), "enabled": bool(e.get("enabled"))}
    return out


SOURCES = {
    "claude_desktop": lambda: _std_servers(_read(APPDATA / "Claude" / "claude_desktop_config.json").get("mcpServers")),
    "claude_code": lambda: _std_servers(_read(HOME / ".claude.json").get("mcpServers")),
    "cursor": lambda: _std_servers(_read(HOME / ".cursor" / "mcp.json").get("mcpServers")),
    "vscode": lambda: _std_servers(_read(APPDATA / "Code" / "User" / "mcp.json").get("servers")),
    "goose": import_goose_extensions,
}


def _plain(text: str) -> str:
    """JSON as editors write it, without its comments and the commas before a closing bracket."""
    string = r'"(?:[^"\\]|\\.)*"'
    text = re.sub(rf"({string})|//[^\n]*|/\*.*?\*/", lambda m: m[1] or " ", text, flags=re.S)
    return re.sub(rf"({string})|,(?=\s*[}}\]])", lambda m: m[1] or "", text, flags=re.S)


def _read(p: Path) -> dict:
    """{} when the program has no such file; ValueError when it has one that cannot be read."""
    try:
        text = p.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{p} cannot be read: {e}") from e
    try:
        d = json.loads(_plain(text))
    except ValueError as e:
        raise ValueError(f"{p} is not valid JSON: {e}") from e
    return d if isinstance(d, dict) else {}


def import_mcp(cfg: dict, source: str) -> list[str]:
    servers = SOURCES[source]()
    added = []
    for name, s in servers.items():
        if not s.get("command") and not s.get("url"):
            continue
        if name in cfg["mcpServers"]:
            name = f"{name}_{source}"
            if name in cfg["mcpServers"]:
                continue
        s["description"] = f"Imported from {source}"
        cfg["mcpServers"][name] = s
        added.append(name)
    return added
