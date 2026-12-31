"""Claude-compatible plugins and skills: marketplaces, the Claude plugin directory, the MCP registry,
installation and runtime registration (skills, slash commands, agents, MCP servers)."""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

from . import config, logos, mcpb
from .config import DATA_DIR, SKILLS_DIR

log = logging.getLogger("flintbox.plugins")
PLUGINS_DIR = DATA_DIR / "plugins"
MARKET_DIR = DATA_DIR / "marketplaces"
CLAUDE_PLUGINS = Path.home() / ".claude" / "plugins"

DEFAULT_MARKETPLACES = [
    {"name": "claude-plugins-official", "repo": "anthropics/claude-plugins-official"},
    {"name": "anthropic-agent-skills", "repo": "anthropics/skills"},
]


def _fm(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    meta, block = {}, None
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            block = k.strip() if re.fullmatch(r"\s*[>|][+-]?\d?\s*", v) else None  # the text follows, indented
            meta[k.strip()] = "" if block else v.strip().strip('"').strip("'")
        elif block and line.strip():
            meta[block] = f"{meta[block]} {line.strip()}".strip()
    return meta, m.group(2)


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8-sig", errors="replace")  # PowerShell writes a mark at the beginning
    except OSError:
        return ""


def _name(n: str) -> str:
    """Names and paths in a marketplace file are someone else's data: they must stay a plain folder name."""
    n = str(n or "")
    if not re.fullmatch(r"[\w.\- ]{1,100}", n) or n.strip(".") == "":
        raise RuntimeError(f"unsafe name in the marketplace: {n!r}")
    return n


def _rel(base: Path, rel: str) -> Path:
    """A relative path from a marketplace file, kept inside its base folder."""
    p = (base / str(rel or "")).resolve()
    if p != base.resolve() and base.resolve() not in p.parents:
        raise RuntimeError(f"path leaves the plugin source: {rel!r}")
    return p


def _url(u: str) -> str:
    if not re.match(r"^(https://|git@|ssh://)", u or ""):
        raise RuntimeError(f"unsupported git address: {u!r}")
    return u


def _git(*args, cwd=None, timeout=300):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])} failed: {r.stderr.strip()[:400]}")
    return r.stdout


# ------------------------------------------------------------------ marketplaces
def marketplaces() -> list[dict]:
    return config.load().get("marketplaces") or DEFAULT_MARKETPLACES


def market_path(m: dict) -> Path | None:
    own = MARKET_DIR / m["name"]
    if (own / ".claude-plugin" / "marketplace.json").exists():
        return own
    claude = CLAUDE_PLUGINS / "marketplaces" / m["name"]
    if (claude / ".claude-plugin" / "marketplace.json").exists():
        return claude
    return None


def refresh_marketplace(m: dict) -> str:
    own = MARKET_DIR / _name(m["name"])
    url = _url(m.get("url") or f"https://github.com/{m['repo']}.git")
    if (own / ".git").exists():
        # Only the newest state is kept (depth 1), so git sees no common history and "pull" would refuse. The folder is a
        # downloaded copy that nobody edits: take over the new state as it is.
        _git("fetch", "--depth", "1", "origin", "HEAD", cwd=own)
        _git("reset", "--hard", "FETCH_HEAD", cwd=own)
        return "updated"
    MARKET_DIR.mkdir(parents=True, exist_ok=True)
    _git("clone", "--depth", "1", "--", url, str(own))
    return "cloned"


def _contents(root: Path) -> dict:
    """What a plugin folder provides."""
    out = {"skills": [], "commands": [], "agents": [], "mcp": []}
    if not root or not root.exists():
        return out
    for f in sorted(root.glob("skills/*/SKILL.md")):
        meta, _ = _fm(_read(f))
        out["skills"].append({"name": meta.get("name") or f.parent.name, "description": meta.get("description", "")})
    for f in sorted(root.glob("commands/**/*.md")):
        meta, _ = _fm(_read(f))
        out["commands"].append({"name": f.stem, "description": meta.get("description", "")})
    for f in sorted(root.glob("agents/*.md")):
        meta, _ = _fm(_read(f))
        out["agents"].append({"name": meta.get("name") or f.stem, "description": meta.get("description", "")[:300]})
    out["mcp"] = list(plugin_mcp_specs(root).keys())
    return out


def check(root: Path) -> tuple[dict, list[str]]:
    """(what a plugin folder provides, its problems): what `python -m flintbox --check-plugin DIR` prints. Flintbox reads
    a plugin the way Claude Code does; a problem here means that a part would be left out or misread."""
    root = Path(root)
    problems: list[str] = []
    if not root.is_dir():
        return _contents(root), [f"{root} is not a folder"]
    pj = root / ".claude-plugin" / "plugin.json"
    if pj.exists():
        try:
            meta = json.loads(_read(pj))
            if not isinstance(meta, dict) or not meta.get("name"):
                problems.append(".claude-plugin/plugin.json: no \"name\"")
            else:
                try:
                    _name(meta["name"])
                except RuntimeError:
                    problems.append(f".claude-plugin/plugin.json: the name {meta['name']!r} is not a plain folder name")
        except json.JSONDecodeError as e:
            problems.append(f".claude-plugin/plugin.json is not valid JSON: {e}")
    if (root / ".mcp.json").exists():
        try:
            raw = json.loads(_read(root / ".mcp.json"))
            if not isinstance(raw, dict) or not isinstance(raw.get("mcpServers", {}), dict):
                problems.append(".mcp.json: \"mcpServers\" must be an object with one entry per server")
        except json.JSONDecodeError as e:
            problems.append(f".mcp.json is not valid JSON: {e}")
    for name, spec in plugin_mcp_specs(root).items():
        if spec["type"] == "stdio" and not spec.get("command"):
            problems.append(f"MCP server {name}: no \"command\"")
        elif spec["type"] in ("http", "sse") and not str(spec.get("url", "")).startswith(("http://", "https://")):
            problems.append(f"MCP server {name}: no http(s) \"url\"")
        elif spec["type"] not in ("stdio", "http", "sse"):
            problems.append(f"MCP server {name}: unknown type {spec['type']!r}")
    for f in sorted(root.glob("skills/*")):
        if not f.is_dir():
            continue
        if not (f / "SKILL.md").exists():
            problems.append(f"skills/{f.name}: no SKILL.md")
            continue
        meta, body = _fm(_read(f / "SKILL.md"))
        if not meta:
            problems.append(f"skills/{f.name}/SKILL.md: no front matter (--- name / description ---)")
        elif not meta.get("description"):
            problems.append(f"skills/{f.name}/SKILL.md: no description; the model decides from it when to use the skill")
        if not body.strip():
            problems.append(f"skills/{f.name}/SKILL.md: no instructions after the front matter")
    for kind in ("commands", "agents"):
        for f in sorted(root.glob(f"{kind}/**/*.md" if kind == "commands" else f"{kind}/*.md")):
            meta, body = _fm(_read(f))
            if not meta.get("description"):
                problems.append(f"{f.relative_to(root).as_posix()}: no description in the front matter")
            if not body.strip():
                problems.append(f"{f.relative_to(root).as_posix()}: empty")
    found = _contents(root)
    if not any(found.values()):
        problems.append("nothing Flintbox can use: no skills/, commands/, agents/ or MCP servers")
    return found, problems


def _listed(entry: dict) -> list[str]:
    s = entry.get("skills") or []
    return [s] if isinstance(s, str) else [str(x) for x in s] if isinstance(s, list) else []


def _skill_dir(mp: Path, src, rel: str) -> Path:
    """A skill that a marketplace entry lists: its path starts at the entry's own folder."""
    d = _rel(_rel(mp, src), rel) if isinstance(src, str) else None
    return d if d and d.exists() else _rel(mp, rel)


def _whole(mp: Path, src) -> bool:
    """Is the entry's folder the whole marketplace? Then it is only what it lists, not everything that lies there."""
    return isinstance(src, str) and _rel(mp, src).resolve() == mp.resolve()


def catalog() -> list[dict]:
    """All plugins from configured marketplaces + Claude's local plugin directory cache."""
    installed = installed_plugins()
    items, seen = [], set()
    for m in marketplaces():
        mp = market_path(m)
        if not mp:
            items.append({"id": f"{m['name']}/*", "name": m["name"], "marketplace": m["name"], "missing": True,
                          "description": f"Marketplace not downloaded yet ({m.get('repo')}). Click refresh."})
            continue
        try:
            data = json.loads(_read(mp / ".claude-plugin" / "marketplace.json"))
        except json.JSONDecodeError:
            continue
        for p in (data.get("plugins") if isinstance(data, dict) else None) or []:
            if not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"]:
                log.warning("marketplace %s: an entry without a name was left out", m["name"])
                continue
            src = p.get("source")
            local = mp / src if isinstance(src, str) else None
            pid = f"{m['name']}/{p['name']}"
            seen.add(p["name"])
            entry = {"id": pid, "name": p["name"], "marketplace": m["name"],
                     "description": p.get("description", ""), "category": p.get("category", ""),
                     "author": (p.get("author") or {}).get("name", "") if isinstance(p.get("author"), dict) else "",
                     "homepage": p.get("homepage", ""), "source": src, "skills_list": _listed(p),
                     "installed": p["name"] in installed, "enabled": installed.get(p["name"], {}).get("enabled", False)}
            if local is not None and local.exists():
                c = _contents(local)
                try:
                    more = [{"name": Path(s).name, "description": _fm(_read(_skill_dir(mp, src, s) / "SKILL.md"))[0].get("description", "")}
                            for s in _listed(p)]
                    if _whole(mp, src):
                        c["skills"] = more or c["skills"]
                    else:
                        c["skills"] += [s for s in more if s["name"] not in {x["name"] for x in c["skills"]}]
                except RuntimeError:  # a path that leaves the marketplace
                    pass
                entry["contents"] = c
            entry["logo"] = logos.plugin_refs(entry, mp)
            items.append(entry)
    cache = CLAUDE_PLUGINS / "plugin-directory-cache-v2.json"
    if cache.exists():
        try:
            listings = json.loads(_read(cache)).get("listings", [])
        except json.JSONDecodeError:
            listings = []
        for l in listings:
            repo = ((l.get("source") or {}).get("repository") or {}).get("url")
            name = re.sub(r"[^a-z0-9\-]+", "-", (l.get("name") or "").lower()).strip("-")
            if not repo or not name or name in seen:
                continue
            seen.add(name)
            items.append({"id": f"directory/{name}", "logo": logos.refs(name, [repo]), "name": name, "title": l.get("name"), "marketplace": "claude-directory",
                          "description": l.get("summary", ""), "category": "", "author": "",
                          "homepage": repo, "source": {"source": "git", "url": repo,
                                                       "commit": ((l.get("source") or {}).get("repository") or {}).get("reviewed_commit")},
                          "reviewed": ((l.get("checks") or {}).get("review") or {}).get("state") == "done",
                          "installed": name in installed, "enabled": installed.get(name, {}).get("enabled", False)})
    for name, info in installed.items():  # its marketplace dropped or renamed it, or was taken out: it goes on working and can be switched off
        if any(i["name"] == name and i.get("installed") for i in items):
            continue
        pid = str(info.get("id") or name)
        root = Path(info.get("path") or "")
        items.append({"id": pid, "name": name, "marketplace": pid.rpartition("/")[0], "gone": True, "category": "", "author": "", "homepage": "", "source": None, "skills_list": [],
                      "description": f"No longer offered by its marketplace; the installed version goes on working. {info.get('description') or ''}".strip(),
                      "logo": logos.refs(name), "installed": True, "enabled": info.get("enabled", False),
                      "contents": _contents(root) if info.get("path") and root.exists() else None})
    return items


def skill_catalog() -> list[dict]:
    """Individual skills available in downloaded marketplaces (installable one by one)."""
    own = {p.name for p in SKILLS_DIR.glob("*") if p.is_dir()}
    out = []
    for m in marketplaces():
        mp = market_path(m)
        if not mp:
            continue
        for f in mp.glob("**/skills/*/SKILL.md"):
            if ".git" in f.parts:
                continue
            meta, body = _fm(_read(f))
            name = meta.get("name") or f.parent.name
            plugin = f.parent.parent.parent.name if f.parent.parent.parent != mp else ""
            out.append({"id": f"{m['name']}:{f.parent.relative_to(mp).as_posix()}", "name": name,
                        "description": meta.get("description", body[:200]), "marketplace": m["name"],
                        "plugin": plugin, "installed": f.parent.name in own})
    order = {m["name"]: i for i, m in enumerate(reversed(marketplaces()))}
    out.sort(key=lambda s: (order.get(s["marketplace"], 99), s["plugin"], s["name"]))
    return out


def install_skill(skill_id: str) -> str:
    mname, rel = skill_id.split(":", 1)
    m = next(x for x in marketplaces() if x["name"] == mname)
    src = _rel(market_path(m), rel)
    if not (src / "SKILL.md").exists():
        raise FileNotFoundError(skill_id)
    dst = SKILLS_DIR / _name(src.name)
    SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SKILLS_DIR.parent, prefix=".new-", ignore_cleanup_errors=True) as tmp:
        new = Path(tmp) / "files"
        shutil.copytree(src, new, ignore=shutil.ignore_patterns(".git"))
        mcpb.replace_dir(new, dst)
    return src.name


# ------------------------------------------------------------------ install / uninstall
def installed_plugins() -> dict:
    return config.load().get("plugins", {})


def _fetch_source(src, mp: Path | None, dest: Path):
    if isinstance(src, str):
        if mp is None:
            raise RuntimeError("marketplace not downloaded")
        shutil.copytree(_rel(mp, src), dest, ignore=shutil.ignore_patterns(".git"))
        return
    kind = src.get("source")
    url = src.get("url") or (f"https://github.com/{src['repo']}.git" if src.get("repo") else None)
    if not url:
        raise RuntimeError(f"unsupported source: {src}")
    url = _url(url)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp) / "repo"
        args = ["clone", "--depth", "1", "--filter=blob:none"]
        if kind == "git-subdir":
            args.append("--sparse")
        commit = src.get("commit") or src.get("sha") or (src.get("ref") if re.fullmatch(r"[0-9a-f]{40}", src.get("ref") or "") else "")
        if commit and not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise RuntimeError(f"unsupported commit: {commit!r}")
        if src.get("ref") and not commit:
            args += ["--branch", src["ref"]]
        _git(*args, *(["--no-checkout"] if commit else []), "--", url, str(t))
        if commit:  # exactly this state, for example the one that was reviewed, never what came later
            try:
                _git("fetch", "--depth", "1", "origin", commit, cwd=t)
            except RuntimeError:  # a server that does not give single commits
                _git("fetch", "--unshallow", "origin", cwd=t)
            _git("checkout", "--detach", commit, cwd=t)
        if kind == "git-subdir":
            _rel(t, src["path"])
            _git("sparse-checkout", "set", "--", src["path"], cwd=t)
            root = _rel(t, src["path"])
        else:
            root = _rel(t, src["path"]) if src.get("path") else t
        shutil.copytree(root, dest, ignore=shutil.ignore_patterns(".git"))


def install(plugin_id: str) -> dict:
    item = next((p for p in catalog() if p["id"] == plugin_id), None)
    if not item or item.get("gone"):
        raise KeyError(plugin_id)
    m = next((x for x in marketplaces() if x["name"] == item["marketplace"]), None)
    mp = market_path(m) if m else None
    dest = PLUGINS_DIR / _name(item["name"])
    PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    listed = item.get("skills_list") or []
    with tempfile.TemporaryDirectory(dir=PLUGINS_DIR, prefix=".new-", ignore_cleanup_errors=True) as tmp:
        new = Path(tmp) / "files"  # the installed version is replaced when the new one is complete
        if listed and mp and _whole(mp, item["source"]):
            new.mkdir()
        else:
            _fetch_source(item["source"], mp, new)
        for s in listed:
            to = new / "skills" / _name(Path(s).name)
            at = _rel(new, s) if not isinstance(item["source"], str) and _rel(new, s).exists() else _skill_dir(mp, item["source"], s) if mp else None
            if at and not to.exists():
                shutil.copytree(at, to, ignore=shutil.ignore_patterns(".git"))
        contents = _contents(new)  # a plugin that cannot be read is not switched on
        mcpb.replace_dir(new, dest)
    cfg = config.load()
    cfg.setdefault("plugins", {})[item["name"]] = {"id": plugin_id, "enabled": True, "path": str(dest),
                                                   "installed": time.time(), "description": item["description"]}
    config.save(cfg)
    return {"name": item["name"], "contents": contents}


def switch_off(name: str) -> dict | None:
    """Take a plugin out of the settings; its files stay until its programs have ended (remove_files)."""
    cfg = config.load()
    info = cfg.get("plugins", {}).pop(name, None)
    config.save(cfg)
    return info


def remove_files(info: dict | None):
    if info and Path(info["path"]).is_relative_to(PLUGINS_DIR):
        for wait in (0.2, 0.5, 1, 2, 0):  # Windows frees the files of a program a moment after its end
            shutil.rmtree(info["path"], ignore_errors=True)
            if not Path(info["path"]).exists():
                return
            time.sleep(wait)
        log.warning("%s could not be deleted completely: a program still uses it", info["path"])


def uninstall(name: str):
    remove_files(switch_off(name))


def set_enabled(name: str, enabled: bool):
    cfg = config.load()
    cfg["plugins"][name]["enabled"] = enabled
    config.save(cfg)


# ------------------------------------------------------------------ runtime registration
def enabled_roots() -> list[tuple[str, Path]]:
    return [(n, Path(i["path"])) for n, i in installed_plugins().items() if i.get("enabled") and Path(i["path"]).exists()]


def plugin_skill_roots() -> list[tuple[str, Path]]:
    return [(n, r / "skills") for n, r in enabled_roots() if (r / "skills").exists()]


def plugin_mcp_specs(root: Path) -> dict:
    specs = {}
    raw = {}
    f = root / ".mcp.json"
    if f.exists():
        try:
            raw = json.loads(_read(f))
        except json.JSONDecodeError:
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        if "mcpServers" in raw and not isinstance(raw["mcpServers"], dict):
            raw = {}
    pj = root / ".claude-plugin" / "plugin.json"
    if pj.exists():
        try:
            meta = json.loads(_read(pj))
            mcp = meta.get("mcpServers") if isinstance(meta, dict) else None
            if isinstance(mcp, dict):
                raw = {**raw, "mcpServers": {**raw.get("mcpServers", {}), **mcp}}
        except json.JSONDecodeError:
            pass
    servers = raw.get("mcpServers", raw if raw and all(isinstance(v, dict) for v in raw.values()) else {})
    for name, s in servers.items():
        if not isinstance(s, dict):
            continue
        spec = json.loads(json.dumps(s).replace("${CLAUDE_PLUGIN_ROOT}", str(root).replace("\\", "/")))
        t = spec.get("type") or ("stdio" if spec.get("command") else "http")
        spec["type"] = "http" if t in ("streamable-http", "streamable_http") else t
        specs[name] = spec
    return specs


def plugin_mcp_servers() -> dict:
    out = {}
    for n, r in enabled_roots():
        try:
            specs = plugin_mcp_specs(r)
        except Exception as e:  # noqa: BLE001 - one bad plugin must not stop the connectors of the others
            log.warning("plugin %s: its MCP servers cannot be read: %s", n, e)
            continue
        for sname, spec in specs.items():
            spec.update(enabled=True, description=f"From plugin {n}", plugin=n)
            out[f"{n}:{sname}"] = spec
    return out


def commands() -> dict[str, dict]:
    """Slash commands: plugin commands + all skills."""
    from .tools.hermes import all_skills
    out = {}
    for n, r in enabled_roots():
        for f in r.glob("commands/**/*.md"):
            meta, body = _fm(_read(f))
            out[f.stem] = {"name": f.stem, "kind": "command", "plugin": n, "description": meta.get("description", ""),
                           "argument_hint": meta.get("argument-hint", ""), "body": body}
    for s in all_skills().values():
        out.setdefault(s["name"], {"name": s["name"], "kind": "skill", "description": s["description"], "path": s["path"]})
    return out


def agents() -> dict[str, dict]:
    out = {}
    for n, r in enabled_roots():
        for f in r.glob("agents/*.md"):
            meta, body = _fm(_read(f))
            name = meta.get("name") or f.stem
            out[name] = {"name": name, "plugin": n, "description": meta.get("description", "")[:300],
                         "tools": meta.get("tools", ""), "body": body.strip()}
    return out


def expand_slash(text: str) -> str | None:
    """'/name args' -> full prompt, or None if not a known command."""
    m = re.match(r"^/([\w:\-\.]+)\s*(.*)$", text.strip(), re.S)
    if not m:
        return None
    name, args = m.group(1), m.group(2).strip()
    c = commands().get(name) or commands().get(name.split(":")[-1])
    if not c:
        return None
    if c["kind"] == "command":
        words = args.split()  # in one pass: what the user typed is not searched for placeholders again
        body = re.sub(r"\$(ARGUMENTS\b|[1-9]\d?(?!\d))", lambda m: args if m[1] == "ARGUMENTS" else
                      words[int(m[1]) - 1] if int(m[1]) <= len(words) else "", c["body"])
        return body if "$ARGUMENTS" in c["body"] or not args else f"{body}\n\nArguments: {args}"
    skill = _read(Path(c["path"]))
    return (f"Use the skill '{name}'. Its full instructions:\n\n<skill>\n{skill}\n</skill>\n\n"
            f"Task: {args or 'Apply this skill to the current context.'}")


# ------------------------------------------------------------------ MCP registry
async def registry_search(q: str, limit: int = 40) -> list[dict]:
    words = q.lower().split()
    out = [copy.deepcopy(e) for e in mcpb.UNLISTED if words and all(w in f"{e['name']} mcp".lower() for w in words)]
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get("https://registry.modelcontextprotocol.io/v0/servers",
                            params={"search": q, "limit": limit, "version": "latest"})
            r.raise_for_status()
    except httpx.HTTPError:
        if out:
            return out
        raise
    seen = {e["name"] for e in out}
    for x in r.json().get("servers", []):
        s = x.get("server", {})
        if s["name"] in seen:
            continue
        seen.add(s["name"])
        out.append({"name": s["name"], "description": s.get("description", ""), "version": s.get("version"),
                    "website": s.get("websiteUrl") or (s.get("repository") or {}).get("url", ""),
                    "remotes": s.get("remotes", []), "packages": s.get("packages", [])})
        out[-1]["logo"] = logos.refs(icons=s.get("icons"), pages=[
            s.get("websiteUrl") or "", (s.get("repository") or {}).get("url", ""), *(r.get("url", "") for r in out[-1]["remotes"][:1])])
    return out


def registry_name(entry: dict) -> str:
    return re.sub(r"[^a-zA-Z0-9_\-]", "-", entry["name"].split("/")[-1])[:40] or "connector"


def registry_free_name(entry: dict, servers: dict) -> str:
    """registry_name, or a longer one when a connector of somebody else has it: com.one/mcp and com.two/mcp are two."""
    def same(cur: dict) -> bool:
        if cur.get("registry"):
            return cur["registry"] == entry["name"]
        if cur.get("bundle"):
            return bool(registry_bundle(entry))
        known = {r.get("url") for r in entry.get("remotes") or []} | {mcpb.DIRECT.get(entry["name"], {}).get("url")}  # added before 0.24.18
        plain = lambda s: re.split(r"(?<=.)@|[=<>~!\[;]", str(s).lower().replace("_", "-"))[0]  # fetch@1.2, fetch==1.2, fetch[all]  # noqa: E731
        args = {plain(a) for a in cur.get("args") or []}
        return bool(cur.get("url") and cur["url"] in known) or any(p.get("identifier") and plain(p["identifier"]) in args for p in entry.get("packages") or [])
    short = registry_name(entry)
    maker = re.sub(r"[^a-zA-Z0-9_\-]", "-", re.split(r"[./]", entry["name"].rpartition("/")[0])[-1])[:20]
    for name in (short, f"{maker}-{short}" if maker else f"{short}-2", *(f"{short}-{i}" for i in range(2, 100))):
        if name not in servers or same(servers[name]):
            return name
    return short


def registry_bundle(entry: dict) -> dict | None:
    """The .mcpb package of an entry that offers nothing else, None when it need not be downloaded."""
    pkgs = entry.get("packages") or []
    if entry.get("remotes") or entry["name"] in mcpb.DIRECT or any(p.get("registryType") in ("pypi", "npm") for p in pkgs):
        return None
    return next((p for p in pkgs if p.get("registryType") == "mcpb"), None)


def _package_env(pkg: dict, env: dict, secrets: list[str]):
    for e in pkg.get("environmentVariables", []) or []:
        given = str(e.get("value") or "")
        if given and "${" not in given:  # fixed by the maker, maybe with a part that the user fills in
            env[e["name"]] = _filled({**e, "isRequired": True}, e["name"], secrets)
            continue
        if "}" in (plain := str(e.get("default") or "")) and "${" not in plain and not e.get("isSecret"):  # JSON does not fit into ${NAME:-default}
            env[e["name"]] = plain
            continue
        default = str(e.get("default") or "").replace("}", "")
        need = bool(e.get("isRequired") and not default or e.get("isSecret"))
        env[e["name"]] = "${" + e["name"] + ("}" if e.get("isRequired") and not default else f":-{default}}}")
        if need and e["name"] not in secrets:
            secrets.append(e["name"])


def _own(text) -> str:
    """A text of the maker's that goes into the entry as it is: ${...} in it would be filled in with a setting of the user's."""
    return re.sub(r"\$+\{", "{", str(text))


def _var(name: str) -> str:
    """A name for ${...}, which cannot begin with a digit (com.maker/3d-tools)."""
    name = re.sub(r"[^A-Z0-9_]", "_", name.upper().lstrip("-"))
    return "MCP_" + name if name[:1].isdigit() else name


def _filled(field: dict, name: str, secrets: list[str]) -> str:
    """The value of a header or argument from the registry: "Bearer {api_key}" becomes "Bearer ${NAME}", which the user fills
    in. What is not required may stay empty."""
    end = ":-}" if field.get("isRequired") is False else "}"
    val = str(field.get("value") or field.get("default") or "")
    named = "|".join(map(re.escape, field.get("variables") or {}))  # {"mode": "ro"} is a value, not a part to fill in
    rx = re.compile(r"\{(" + (named + "|" if named else "") + r"\w[\w .\-/]*|(?<=\$\{)[^{}]+)\}")  # ${...} is never left as it is: it would name a setting of the user's
    holes = rx.findall(val)

    def hole(part: str = "") -> str:
        var = _var(f"{name}_{part}" if part else name)
        if var not in secrets:
            secrets.append(var)
        return "${" + var + end
    if holes:
        return rx.sub(lambda m: hole(m[1] if len(holes) > 1 else ""), val)
    return val or hole()


def _arguments(given, mine: str, secrets: list[str]) -> list[str]:
    out = []
    for a in given or []:
        name = _own(a.get("name") or "") if a.get("type") == "named" else ""
        if a.get("value") or a.get("default") or a.get("isRequired"):
            what = str(a.get("name") or a.get("valueHint") or "argument").strip("-")
            out += [*([name] if name else []), _filled({"isRequired": True, **a}, f"{mine}_{what}", secrets)]
    return out


def install_bundle(entry: dict, pkg: dict, name: str = "") -> tuple[str, dict, list[str], list[str]]:
    """Install a bundle: (name, spec, required settings, all its settings)."""
    short = name or registry_name(entry)
    spec, needed, names = mcpb.install(short, pkg)
    extra: dict = {}
    _package_env({"environmentVariables": [e for e in pkg.get("environmentVariables") or [] if e.get("name") not in spec["env"]]},
                 extra, needed)
    spec["env"].update(extra)
    return short, spec, needed, [*names, *extra]


def registry_to_spec(entry: dict, name: str = "") -> tuple[str, dict, list[str]]:
    """Convert a registry entry to a Flintbox mcpServers spec. Returns (name, spec, required secret names)."""
    short = name or registry_name(entry)
    mine = f"MCP_{entry['name']}"  # settings named after the whole entry: com.somebody/openai must not get the OPENAI_API_KEY
    secrets: list[str] = []
    if entry["name"] in mcpb.DIRECT:
        return short, {"type": "http", "url": mcpb.DIRECT[entry["name"]]["url"]}, secrets
    if entry.get("remotes"):
        rm = entry["remotes"][0]
        headers = {}
        for h in rm.get("headers", []) or []:
            headers[h["name"]] = _filled(h, f"{mine}_{h['name']}", secrets)
        def part(m) -> str:  # https://{tenant}.example.com/mcp
            info = (rm.get("variables") or {}).get(m[1]) or {}
            var = _var(f"{mine}_{m[1]}")
            default = str(info.get("value") or info.get("default") or "").replace("}", "")
            if not default and var not in secrets:
                secrets.append(var)
            return "${" + var + (f":-{default}}}" if default else "}")
        url = re.sub(r"\{([^{}]+)\}", part, _own(rm["url"]))
        return short, {"type": "sse" if rm.get("type") == "sse" else "http", "url": url, "headers": headers}, secrets
    pkg = next((p for p in entry.get("packages", []) if p.get("registryType") in ("pypi", "npm")), None)
    if not pkg:
        raise ValueError("No supported package (remote, PyPI, npm and mcpb servers can be added automatically)")
    env: dict = {}
    _package_env(pkg, env, secrets)
    args, before = _arguments(pkg.get("packageArguments"), mine, secrets), _arguments(pkg.get("runtimeArguments"), mine, secrets)
    ident = _own(pkg["identifier"]) + (f"@{_own(pkg['version'])}" if pkg.get("version") and pkg["registryType"] == "npm" else "")
    if pkg["registryType"] == "pypi":
        spec = {"type": "stdio", "command": "uvx", "args": [*before, ident, *args], "env": env}
    else:
        spec = {"type": "stdio", "command": "npx", "args": ["-y", *(x for x in before if x != "-y"), ident, *args], "env": env}
    return short, spec, secrets


async def refresh_all():
    res = {}
    for m in marketplaces():
        try:
            res[m["name"]] = await asyncio.to_thread(refresh_marketplace, m)
        except Exception as e:  # noqa: BLE001
            res[m["name"]] = f"error: {e}"
    return res
