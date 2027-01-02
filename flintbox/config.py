"""Configuration, data paths and secret expansion."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path

IS_WIN = sys.platform == "win32"

def _data_dir() -> Path:
    env = os.environ.get("FLINTBOX_HOME")
    return Path(env) if env else Path.home() / ".flintbox"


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
    "thinking": "auto",  # auto (the model decides) | on | off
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
    "rag": {"k": 8, "max_chars": 9000, "rerank": True, "check": True},
    # injection_guard: strict (guarded actions ask in every mode) | standard (not in YOLO) | off;
    # require_token: the local API needs the access token; audit: keep the audit log; protect_secrets: encrypt keys
    # in this file with Windows DPAPI (only this Windows account can read them)
    # command_env: names of environment variables with keys that the agent's commands may see all the same
    "security": {"injection_guard": "strict", "require_token": True, "audit": True, "protect_secrets": True, "command_env": []},
    # models for other computers on the network (share.py); providers null = every connection to this computer
    "share": {"enabled": False, "port": 7850, "key": "", "require_key": True, "providers": None},
    "web": {"engine": "auto", "searxng_url": ""},
    "skill_dirs": [str(Path.home() / ".claude" / "skills")],
    "marketplaces": [
        {"name": "claude-plugins-official", "repo": "anthropics/claude-plugins-official"},
        {"name": "anthropic-agent-skills", "repo": "anthropics/skills"},
    ],
    "plugins": {},
    "theme": "dark",
    "backups": {"daily": True},  # a copy of the day of conversations, knowledge bases and settings (datafiles.py)
    "perf_bar": True,  # speed, graphics memory, RAM and processor above the chat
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
log = logging.getLogger("flintbox.config")
_config: dict | None = None


def keep_to_user(folder: Path, others_read: bool = False) -> bool:
    """Only the user, Windows and administrators may change what is in this folder. In folders of a data drive every account can, and
    Flintbox starts programs and commands from there. others_read: they may still read and run it."""
    if not IS_WIN:
        return True
    import subprocess
    kw = {"capture_output": True, "timeout": 120, "creationflags": subprocess.CREATE_NO_WINDOW}
    user, dom = os.environ.get("USERNAME", ""), os.environ.get("USERDOMAIN", "")
    mine = [f"{dom}\\{user}:(OI)(CI)F" if dom else f"{user}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F",
            *(["*S-1-5-32-545:(OI)(CI)RX"] if others_read else [])]
    try:  # grant first; what is inherited goes only when that worked, so that nobody is locked out
        if not user or subprocess.run(["icacls", str(folder), "/grant:r", *mine], **kw).returncode:
            return False
        return subprocess.run(["icacls", str(folder), "/inheritance:r"], **kw).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def ensure_dirs() -> None:
    if not DATA_DIR.exists() and not DATA_DIR.is_relative_to(Path.home()):  # FLINTBOX_HOME on a data drive; one that is there stays as it is
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        keep_to_user(DATA_DIR)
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


class Settings(dict):
    """The settings, and in `base` how they were on the disk when they were read: save() writes only what differs from it."""
    base: dict | None = None

    def __deepcopy__(self, memo):  # a copy is a state of its own, for example one to go back to: saved as it is
        return Settings(copy.deepcopy(dict(self), memo))


_mtime: tuple = ()


def _disk_mtime() -> tuple:
    try:
        st = CONFIG_PATH.stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return ()


@contextlib.contextmanager
def _alone(name: str = "config.lock"):
    """One Flintbox program at a time writes config.json (or what `name` stands for). After 10 s it goes on without: a hanging program must not block all."""
    with open(DATA_DIR / name, "a+b") as fh:
        held = False
        for _ in range(500):
            try:
                if IS_WIN:
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = True
                break
            except OSError:
                time.sleep(0.02)
        try:
            yield
        finally:
            if held and IS_WIN:
                fh.seek(0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


AT_LEAST_ONE = ("max_tokens", "max_iterations", "max_parallel_subagents")


def too_small(v) -> bool:
    return isinstance(v, bool) or not isinstance(v, (int, float)) or v < 1


def wrong_kinds(cfg: dict) -> list[str]:
    """The settings whose value is of another kind than it has to be, e.g. "security": "strict"."""
    return [k for k, d in DEFAULT_CONFIG.items() if k in cfg and isinstance(d, (dict, list)) and not isinstance(cfg[k], type(d))]


def _connectors(cfg: dict) -> dict:
    """Without entries that are no connector, e.g. "command": "uvx" from a pasted server without its name: one of them would stop all."""
    servers = cfg.get("mcpServers")
    cfg["mcpServers"] = {k: v for k, v in servers.items() if isinstance(v, dict)} if isinstance(servers, dict) else {}
    return cfg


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
                stamp = _disk_mtime()  # before reading: a write in between is seen the next time
                user = _read_user()
                _config = Settings(_connectors(_merge(DEFAULT_CONFIG, user)))
                _config.base = copy.deepcopy(dict(_config))
                old = user.get("rag") or {}
                if old.get("k") == 5 and "rerank" not in old:  # the default before 0.18, when excerpts were twice as long
                    _config["rag"]["k"] = DEFAULT_CONFIG["rag"]["k"]
            else:
                _config = copy.deepcopy(DEFAULT_CONFIG)
                try:  # first run: pull providers from Goose so local models work out of the box
                    from . import importers

                    importers.import_goose_providers(_config)
                except Exception:
                    pass
                save(_config)
                stamp = _mtime
            _mtime = stamp
        return _config


# ------------------------------------------------------------------ keys at rest
PROTECTED = "dpapi:"


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    """Windows DPAPI (CryptProtectData / CryptUnprotectData), bound to the signed-in Windows account."""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    entropy = b"flintbox-config-v1"
    ebuf = ctypes.create_string_buffer(entropy, len(entropy))
    ent = BLOB(len(entropy), ctypes.cast(ebuf, ctypes.POINTER(ctypes.c_char)))
    fn = ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
    # 0x1 = CRYPTPROTECT_UI_FORBIDDEN; the description is only written when encrypting
    if not fn(ctypes.byref(src), "flintbox" if encrypt else None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)):
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


_KEY_NAME = re.compile(r"key|token|auth|secret|passw|cookie|credential|\bpat\b", re.I)


def _hidden_values(cfg: dict):
    """(place, container, name) of keys in the headers of connections and in the headers and variables of MCP servers. A
    reference like ${NAME} is no key."""
    boxes = [(("headers", p.get("id")), p.get("headers")) for p in cfg.get("providers") or []]
    for n, s in (cfg.get("mcpServers") or {}).items():
        if isinstance(s, dict):
            boxes += [((f, n), s.get(f)) for f in ("headers", "env")]
    for where, box in boxes:
        for k, v in (box or {}).items() if isinstance(box, dict) else ():
            if isinstance(v, str) and v and "${" not in v and (_KEY_NAME.search(k) or v.startswith(PROTECTED) or v == MASK):
                yield where, box, k


def _secret_fields(cfg: dict):
    """(container, key) of every value that is a key or token."""
    for p in cfg.get("providers") or []:
        yield p, "api_key"
    sec = cfg.get("secrets") or {}
    for k in list(sec):
        yield sec, k
    for e in cfg.get("engines") or []:
        yield e, "key"
    if isinstance(cfg.get("share"), dict):
        yield cfg["share"], "key"
    for _where, box, k in _hidden_values(cfg):
        yield box, k


def protect(cfg: dict) -> dict:
    import base64
    c = copy.deepcopy(cfg)
    if not IS_WIN or not (c.get("security") or {}).get("protect_secrets", True):
        return c
    for box, k in _secret_fields(c):
        v = box.get(k)
        if isinstance(v, str) and v and not v.startswith(PROTECTED) and v != MASK:
            try:
                box[k] = PROTECTED + base64.b64encode(_dpapi(v.encode("utf-8"), True)).decode()
            except OSError:
                pass  # keep it readable rather than lose it
    return c


def unprotect(cfg: dict) -> dict:
    import base64
    for box, k in _secret_fields(cfg):
        v = box.get(k)
        if isinstance(v, str) and v.startswith(PROTECTED):
            try:
                box[k] = _dpapi(base64.b64decode(v[len(PROTECTED):]), False).decode("utf-8") if IS_WIN else ""
            except (OSError, ValueError):
                box[k] = ""  # made by another Windows account or PC: the key has to be entered again
    return cfg


def _parse(text: str) -> dict:
    return _usable(json.loads(text), text)


def _usable(user, text: str = "") -> dict:
    """What config.json holds, without values of the wrong kind (a mistake while editing it by hand): the defaults stand in for them.
    text: the file as it is. A copy of it is kept when something is left out, because the next save writes the file without it."""
    if not isinstance(user, dict):
        raise ValueError("not a settings object")
    left_out = []
    for k in wrong_kinds(user):
        left_out.append(f"“{k}” has a value of the wrong kind")
        del user[k]
    for k in AT_LEAST_ONE:  # 0 output tokens: no model could answer; 0 subagents at once: each waits for ever
        if k in user and too_small(user[k]):
            del user[k]
    for k in ("providers", "engines"):
        good = [x for x in user.get(k) or [] if isinstance(x, dict) and x.get("id")]
        if len(good) < len(user.get(k) or []):
            left_out.append(f"“{k}” has an entry without an “id”")
            user[k] = good
    if len(good := _connectors(dict(user))["mcpServers"]) < len(user.get("mcpServers") or {}):
        left_out.append("“mcpServers” has an entry that is no connector")
        user["mcpServers"] = good
    if left_out and text:
        from . import datafiles
        datafiles.keep_settings(text, "; ".join(left_out))
    return user


def _read_user() -> dict:
    """Several Flintbox programs share config.json; on Windows a read can meet another program's replace for a moment."""
    for i in range(20):
        try:
            return unprotect(_parse(CONFIG_PATH.read_text(encoding="utf-8-sig")))
        except (PermissionError, ValueError) as e:  # ValueError: not JSON, or not even text
            if i == 19:
                if isinstance(e, PermissionError):
                    raise
                from . import datafiles
                found = datafiles.recover_settings()
                return unprotect(_parse(json.dumps(found, ensure_ascii=False))) if isinstance(found, dict) else {}
            time.sleep(0.05)
    return {}


def save(cfg: dict) -> None:
    """Write the settings. What another program (or thread) has changed since they were read is kept."""
    global _config, _mtime
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _lock, _alone():
        base = getattr(cfg, "base", None) or getattr(_config, "base", None)
        # the file is newer than what this program read, or this copy is older than what another thread wrote
        if base is not None and (_disk_mtime() != _mtime or base is not getattr(_config, "base", None)):
            try:
                now = _merge(DEFAULT_CONFIG, unprotect(_parse(CONFIG_PATH.read_text(encoding="utf-8-sig"))))
            except (OSError, ValueError):
                now = base
            if now != base:
                merged = copy.deepcopy(merge3(base, dict(cfg), now))
                cfg.clear()
                cfg.update(merged)
        new = cfg if isinstance(cfg, Settings) else Settings(cfg)
        text = json.dumps(protect(cfg), indent=2, ensure_ascii=False)
        # own temporary file per process: two programs saving at once must not share (and steal) one
        tmp = CONFIG_PATH.with_name(f"config.{os.getpid()}.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())  # on the disk before it takes the old one's place: a power cut must not leave an empty file
        for i in range(40):  # Windows refuses the replace while another program has the file open to read it
            try:
                tmp.replace(CONFIG_PATH)
                break
            except PermissionError:
                if i == 39:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(0.05)
        new.base = copy.deepcopy(dict(cfg))
        _config = new  # only now: settings that could not be written are not in force either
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
    return sorted({m.group(1) for m in _VAR.finditer(s)  # ${VAR:-} is optional
                   if m.group(2) is None and not (secrets.get(m.group(1)) or os.environ.get(m.group(1)))})


class NoConnection(RuntimeError):
    """The chosen model connection does not exist (any more). The text is for the user."""


def get_provider(cfg: dict, pid: str | None = None) -> dict:
    """The connection `pid`, or the active one. Never another one instead: what was meant for a model on this computer could
    then go to a cloud service."""
    pid = pid or (cfg.get("active") or {}).get("provider")
    for p in cfg.get("providers") or []:
        if p["id"] == pid:
            return p
    if not cfg.get("providers"):
        raise NoConnection("There is no model connection yet. Add one in Settings › Models.")
    raise NoConnection(f"The model connection “{pid}” that was chosen for this does not exist any more. Nothing was sent. "
                       "Choose another model (for subagents and knowledge bases: in their settings).")


_GONE = object()


def merge3(base, mine, theirs):
    """What `mine` changed since `base`, on top of what `theirs` has become meanwhile. Where both changed the same value,
    mine wins. Lists of things with an id (connections, engine models) are merged by it, other lists count as one value."""
    if mine == base:
        return theirs
    if theirs == base or mine is _GONE or theirs is _GONE:
        return mine
    if isinstance(mine, dict) and isinstance(theirs, dict):
        b = base if isinstance(base, dict) else {}
        one = lambda b, m, t: m if m != b else t  # a connection and its model belong together  # noqa: E731
        out = {k: (one if k in ("active", "subagent") else merge3)(b.get(k, _GONE), mine.get(k, _GONE), theirs.get(k, _GONE)) for k in [*mine, *(k for k in theirs if k not in mine)]}
        return {k: v for k, v in out.items() if v is not _GONE}
    ids = lambda x: isinstance(x, list) and x and all(isinstance(i, dict) and i.get("id") for i in x)  # noqa: E731
    lists = [x for x in (base, mine, theirs) if x is not _GONE]
    if all(x == [] or ids(x) for x in lists) and any(map(ids, lists)):  # an empty one too: the last connection was deleted
        by = lambda x: {i["id"]: i for i in x} if ids(x) else {}  # noqa: E731
        return list(merge3(by(base), by(mine), by(theirs)).values())
    return mine


_pages: dict[str, dict] = {}  # revision -> the settings as a page got them


def for_page(cfg: dict) -> dict:
    """The settings for a page, with the revision it sends back when it saves (see from_page)."""
    c = masked(cfg)
    rev = hashlib.sha256(json.dumps(c, sort_keys=True, default=str).encode()).hexdigest()[:16]
    _pages.pop(rev, None)
    _pages[rev] = c
    while len(_pages) > 60:
        _pages.pop(next(iter(_pages)))
    return {**copy.deepcopy(c), "_rev": rev}


def from_page(new: dict, now: dict) -> dict:
    """A page saves its whole copy, maybe an old one: only what it changed counts. Something installed or switched
    elsewhere meanwhile stays as it is."""
    base = _pages.get(new.pop("_rev", None) or "")
    for k, v in (base or masked(now)).items():  # a script may send only what it changes: nothing else is deleted by that
        new.setdefault(k, copy.deepcopy(v))
    if base is not None:
        new = copy.deepcopy(merge3(base, new, masked(now)))
    elif "plugins" in now or "plugins" in new:  # not known any more: at least these change only through their own endpoints
        new["plugins"] = copy.deepcopy(now.get("plugins") or {})
    return _connectors(unmask(new, now)) if "mcpServers" in new else unmask(new, now)


def masked(cfg: dict) -> dict:
    c = copy.deepcopy(cfg)
    for p in c["providers"]:
        if p.get("api_key"):
            p["api_key"] = MASK
    c["secrets"] = {k: (MASK if v else "") for k, v in c.get("secrets", {}).items()}
    for e in c.get("engines") or []:
        if e.get("key"):
            e["key"] = MASK
    if (c.get("share") or {}).get("key"):
        c["share"]["key"] = MASK
    for _where, box, k in list(_hidden_values(c)):
        box[k] = MASK
    c.pop("serve", None)  # its own pages show it, without the hashes of the keys
    return c


def unmask(new: dict, old: dict) -> dict:
    oldp = {p["id"]: p for p in old.get("providers", [])}
    for p in new.get("providers", []):
        if p.get("api_key") == MASK:
            p["api_key"] = oldp.get(p["id"], {}).get("api_key", "")
    stored = {(where, k): box[k] for where, box, k in _hidden_values(old)}
    for where, box, k in list(_hidden_values(new)):
        if box[k] == MASK:
            box[k] = stored.get((where, k), "")
    for k, v in list(new.get("secrets", {}).items()):
        if v == MASK:
            new["secrets"][k] = old.get("secrets", {}).get(k, "")
    if "share" in old:  # changes only through its own endpoint, which also starts and stops the server
        new["share"] = old["share"]
    if "serve" in old:
        new["serve"] = old["serve"]
    else:
        new.pop("serve", None)
    return keep_engines(new, old)


def keep_engines(new: dict, old: dict) -> dict:
    """Engine models change only through their own endpoints. A page saves the whole config, maybe an older copy: a
    model that was added meanwhile (a finished download) must not disappear, a removed one must not come back."""
    seen = {e.get("id") for e in new.get("engines") or []}
    now = {e.get("id") for e in old.get("engines") or []}
    provs = [p for p in new.get("providers", []) if not p.get("engine") or p["engine"] in now]
    ids = {p["id"] for p in provs}
    provs += [p for p in old.get("providers", []) if p.get("engine") in now - seen and p["id"] not in ids]
    if "providers" in new:
        new["providers"] = provs
        active = (new.get("active") or {}).get("provider")
        if active not in {p["id"] for p in provs} and active and (old.get("active") or {}).get("provider") in {p["id"] for p in provs}:
            new["active"] = old["active"]
    if "engines" in new or "engines" in old:
        new["engines"] = old.get("engines") or []
    return new
