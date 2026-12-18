"""Configuration, data paths and secret expansion."""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

IS_WIN = sys.platform == "win32"

# Flintbox was called Flintbox until 0.14.0; its data folder was ~/.flintbox.
LEGACY_DIR = Path.home() / ".flintbox"
_MIGRATED = "migrated-from-flintbox.json"


def _move_legacy(new: Path) -> bool:
    """~/.flintbox → ~/.flintbox, leaving a junction (Windows) or symlink at the old path, so the absolute paths stored in
    configs, the training environment's scripts and anything else that remembers ~/.flintbox keep working.
    The installer does the same before it sets up the training environment."""
    try:
        LEGACY_DIR.rename(new)
    except OSError:
        return False  # an old Flintbox still has files open: keep using ~/.flintbox this time
    try:
        if IS_WIN:
            import subprocess
            subprocess.run(["cmd", "/c", "mklink", "/J", str(LEGACY_DIR), str(new)], capture_output=True,
                           creationflags=0x08000000)
        else:
            LEGACY_DIR.symlink_to(new, target_is_directory=True)
    except OSError:
        pass
    return True


def _finish_migration(home: Path):
    """After the move: rename Flintbox's own files and ids inside the data folder. Runs once (marker file)."""
    marker = home / _MIGRATED
    if marker.exists() or not ((home / "flintbox.db").exists() or (home / "config.json").exists() and LEGACY_DIR.exists()):
        return
    done = []
    for ext in ("", "-wal", "-shm"):
        a, b = home / f"flintbox.db{ext}", home / f"flintbox.db{ext}"
        if a.exists() and not b.exists():
            try:
                a.rename(b)
                done.append(b.name)
            except OSError:
                pass
    old_j, new_j = json.dumps(str(LEGACY_DIR))[1:-1], json.dumps(str(home))[1:-1]
    cfg = home / "config.json"
    try:
        text = cfg.read_text(encoding="utf-8")
        new_text = text.replace(old_j, new_j).replace('"flintbox-engine-', '"flintbox-engine-')
        if new_text != text:
            cfg.write_text(new_text, encoding="utf-8")
            done.append("config.json")
    except OSError:
        pass
    import sqlite3
    for dbf, stmts in ((home / "flintbox.db", ["UPDATE sessions SET meta=replace(meta, 'flintbox-engine-', 'flintbox-engine-')"]),
                       (home / "rag" / "rag.db", ["UPDATE docs SET path=replace(path, ?, ?)",
                                                  "UPDATE collections SET sources=replace(sources, ?, ?)"])):
        if not dbf.exists():
            continue
        try:
            c = sqlite3.connect(dbf)
            for st in stmts:
                c.execute(st, (str(LEGACY_DIR), str(home)) if "?" in st else ())
                if "sources" in st:
                    c.execute(st, (old_j, new_j))
            c.commit()
            c.close()
            done.append(dbf.name)
        except sqlite3.Error:
            pass
    try:
        marker.write_text(json.dumps({"from": str(LEGACY_DIR), "at": time.time(), "renamed": done}), encoding="utf-8")
    except OSError:
        pass


def _data_dir() -> Path:
    env = os.environ.get("FLINTBOX_HOME") or os.environ.get("FLINTBOX_HOME")
    if env:
        return Path(env)
    new = Path.home() / ".flintbox"
    if not new.exists() and LEGACY_DIR.is_dir() and not _move_legacy(new):
        return LEGACY_DIR
    if new.is_dir():
        _finish_migration(new)
    return new


DATA_DIR = _data_dir()
CONFIG_PATH = DATA_DIR / "config.json"
DB_PATH = DATA_DIR / "flintbox.db"
MEMORY_DIR = DATA_DIR / "memory"
SKILLS_DIR = DATA_DIR / "skills"
PERSONAS_DIR = DATA_DIR / "personas"
LOGS_DIR = DATA_DIR / "logs"
MASK = "••••••••"

DEFAULT_CONFIG: dict = {
    "providers": [
        {
            "id": "local",
            "name": "Local (llama.cpp / Ollama / LM Studio)",
            "base_url": "http://127.0.0.1:8080/v1",
            "api_key": "",
            "models": [],
            "context_length": 32768,
        },
        {
            "id": "ollama",
            "name": "Ollama",
            "base_url": "http://127.0.0.1:11434/v1",
            "api_key": "",
            "models": [],
            "context_length": 32768,
        },
    ],
    "active": {"provider": "local", "model": ""},
    "subagent": {"provider": "", "model": ""},  # empty = same as active
    "permission_mode": "ask",  # plan | ask | auto_edit | yolo
    "temperature": 0.6,
    "max_tokens": 4096,
    "max_iterations": 60,
    "auto_verify": False,
    "verify_rounds": 2,
    "max_parallel_subagents": 2,
    "deferred_tools_threshold": 12,  # MCP tools above this count are loaded on demand via tool_search
    "tool_output_limit": 12000,
    "compact_at": 0.78,  # fraction of context window
    "default_workspace": str(Path.home()),
    "secrets": {"GITHUB_TOKEN": "", "BRAVE_API_KEY": "", "TAVILY_API_KEY": "", "HF_TOKEN": ""},
    "rag": {"k": 5, "max_chars": 9000},
    "web": {"engine": "auto", "searxng_url": ""},
    "skill_dirs": [str(Path.home() / ".claude" / "skills")],
    "marketplaces": [
        {"name": "claude-plugins-official", "repo": "anthropics/claude-plugins-official"},
        {"name": "anthropic-agent-skills", "repo": "anthropics/skills"},
    ],
    "plugins": {},
    "theme": "dark",
    "train": {"llama_cpp_dir": ""},
    "mcpServers": {
        "github": {
            "type": "http",
            "url": "https://api.githubcopilot.com/mcp/",
            "headers": {
                "Authorization": "Bearer ${GITHUB_TOKEN}",
                "X-MCP-Toolsets": "repos,issues,pull_requests,actions,users",
            },
            "enabled": True,
            "builtin": True,
            "description": "GitHub (official remote MCP). Set GITHUB_TOKEN in Settings > Secrets.",
        }
    },
}

_lock = threading.RLock()
_config: dict | None = None


def ensure_dirs() -> None:
    for d in (DATA_DIR, MEMORY_DIR, SKILLS_DIR, PERSONAS_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    for name, text in {
        "MEMORY.md": "",
        "USER.md": "",
    }.items():
        p = MEMORY_DIR / name
        if not p.exists():
            p.write_text(text, encoding="utf-8")
    soul = DATA_DIR / "SOUL.md"
    if not soul.exists():
        soul.write_text(
            "You are Flintbox, a pragmatic, precise agent running on the user's own machine.\n"
            "Be direct. Prefer doing over describing. Verify your work before claiming success.\n",
            encoding="utf-8",
        )
    default_personas = {
        "coder.md": "---\nname: Coder\ndescription: Software engineering focus\n---\n"
        "Focus on writing correct, minimal, well-tested code. Read before editing. Run the tests after changes.\n",
        "researcher.md": "---\nname: Researcher\ndescription: Web research with sources\n---\n"
        "Research thoroughly using web_search and web_fetch. Cross-check claims across at least two sources. "
        "Cite URLs for every factual claim. Finish with a concise summary.\n",
        "orchestrator.md": "---\nname: Orchestrator\ndescription: Plans and delegates to subagents\n---\n"
        "Break big tasks into a todo plan, delegate independent pieces with delegate_task, "
        "integrate the results, then verify the whole with tests or a verifier subagent.\n",
    }
    for fn, text in default_personas.items():
        p = PERSONAS_DIR / fn
        if not p.exists():
            p.write_text(text, encoding="utf-8")


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in ("mcpServers", "plugins"):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


_mtime = 0.0


def _disk_mtime() -> float:
    try:
        return CONFIG_PATH.stat().st_mtime
    except OSError:
        return 0.0


def load() -> dict:
    """Cached config; re-read when another Flintbox program (Flintbox RAG / Flintbox LoRA) changed the file."""
    global _config, _mtime
    with _lock:
        if _config is not None and _disk_mtime() != _mtime:
            _config = None
        if _config is None:
            ensure_dirs()
            first_run = not CONFIG_PATH.exists()
            if not first_run:
                _config = _merge(DEFAULT_CONFIG, _read_user())
            else:
                _config = copy.deepcopy(DEFAULT_CONFIG)
                try:  # first run: pull providers from Goose so local models work out of the box
                    from . import importers

                    importers.import_goose_providers(_config)
                except Exception:
                    pass
                save(_config)
            _mtime = _disk_mtime()
        return _config


def _read_user() -> dict:
    """Several Flintbox programs share config.json; on Windows a read can meet another program's replace for a moment."""
    for i in range(20):
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (PermissionError, json.JSONDecodeError):
            if i == 19:
                raise
            time.sleep(0.05)
    return {}


def save(cfg: dict) -> None:
    global _config, _mtime
    with _lock:
        _config = cfg
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        # own temporary file per process: two programs saving at once must not share (and steal) one
        tmp = CONFIG_PATH.with_name(f"config.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        for i in range(40):  # Windows refuses the replace while another program has the file open to read it
            try:
                tmp.replace(CONFIG_PATH)
                break
            except PermissionError:
                if i == 39:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(0.05)
        _mtime = _disk_mtime()


_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def expand(value, cfg: dict | None = None):
    """Expand ${VAR} from config secrets first, then the environment."""
    cfg = cfg or load()
    secrets = cfg.get("secrets", {})
    if isinstance(value, str):
        return _VAR.sub(lambda m: secrets.get(m.group(1)) or os.environ.get(m.group(1)) or (m.group(2) or ""), value)
    if isinstance(value, dict):
        return {k: expand(v, cfg) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v, cfg) for v in value]
    return value


def missing_vars(value, cfg: dict | None = None) -> list[str]:
    cfg = cfg or load()
    s = json.dumps(value)
    secrets = cfg.get("secrets", {})
    return sorted({v for v, default in _VAR.findall(s) if not (secrets.get(v) or os.environ.get(v) or default)})


def get_provider(cfg: dict, pid: str | None = None) -> dict:
    pid = pid or cfg["active"]["provider"]
    for p in cfg["providers"]:
        if p["id"] == pid:
            return p
    return cfg["providers"][0]


def masked(cfg: dict) -> dict:
    c = copy.deepcopy(cfg)
    for p in c["providers"]:
        if p.get("api_key"):
            p["api_key"] = MASK
    c["secrets"] = {k: (MASK if v else "") for k, v in c.get("secrets", {}).items()}
    return c


def unmask(new: dict, old: dict) -> dict:
    oldp = {p["id"]: p for p in old.get("providers", [])}
    for p in new.get("providers", []):
        if p.get("api_key") == MASK:
            p["api_key"] = oldp.get(p["id"], {}).get("api_key", "")
    for k, v in list(new.get("secrets", {}).items()):
        if v == MASK:
            new["secrets"][k] = old.get("secrets", {}).get(k, "")
    return new
