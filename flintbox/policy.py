"""Organization policy: settings an administrator fixes for every Flintbox user of a computer.

The file is %ProgramData%\\Flintbox\\policy.json on Windows (/etc/flintbox/policy.json elsewhere). Only administrators
can write there, so a user (or an agent running as the user) cannot loosen it; Flintbox only reads it. There is no
environment variable or setting that points elsewhere, for the same reason. Every key is optional:

    {
      "message": "Managed by ACME IT - questions: it@acme.example",
      "permission_modes": ["plan", "ask", "auto_edit"],   // the modes users may choose (no YOLO here)
      "file_scope": "workspace",                         // the agent may write only inside the working folder
      "web_access": false,                               // no web_search / web_fetch
      "injection_guard": "strict",                       // the lowest prompt-injection guard level allowed
      "require_token": true,                             // the local API token cannot be switched off
      "allowed_providers": ["http://127.0.0.1", "https://llm.acme.example/"],  // model endpoints (URL prefixes)
      "mcp": {"allowed": ["github"]},                    // MCP servers by name; false = none
      "plugins": false,                                  // no plugin or skill installs from marketplaces
      "hub_downloads": false,                            // no model downloads from Hugging Face
      "rented_machines": false,                          // no work on rented GPU machines (see machines_allowed)
      "model_sharing": false,                            // models are not shared on the network
      "incognito": false,                                // no incognito conversations; also off when the audit log is mandatory
      "audit": {"enabled": true, "dir": "\\\\\\\\fileserver\\\\flintbox-audit"}  // the audit log is always on
    }

Flintbox's own llama.cpp engine models (127.0.0.1) are always allowed providers. See docs/security.md.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger("flintbox.policy")
MODES = ["plan", "ask", "auto_edit", "yolo"]
LEVELS = ["off", "standard", "strict"]


def _program_data() -> str:
    """Asked from Windows, not from the environment: whoever starts Flintbox can set %ProgramData% to an empty folder."""
    import ctypes
    from ctypes import wintypes
    guid = (ctypes.c_byte * 16).from_buffer_copy(bytes.fromhex("825dab62c1fdc34da9dd070d1d495d97"))  # FOLDERID_ProgramData
    out = ctypes.c_wchar_p()
    f = ctypes.windll.shell32.SHGetKnownFolderPath
    f.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
    if f(ctypes.byref(guid), 0, None, ctypes.byref(out)) or not out.value:
        return r"C:\ProgramData"
    value = out.value
    ctypes.windll.ole32.CoTaskMemFree(out)
    return value


def _paths() -> list[Path]:
    if os.name == "nt":
        return [Path(_program_data()) / "Flintbox" / "policy.json"]
    return [Path("/etc/flintbox/policy.json")]


_PATHS = _paths()
_KINDS = {"permission_modes": list, "allowed_providers": list, "audit": dict, "file_scope": str, "injection_guard": str, "message": str,
          **{k: bool for k in ("web_access", "require_token", "plugins", "hub_downloads", "model_sharing", "rented_machines", "incognito")}}

_WORDS = {"file_scope": ["workspace", "full"], "injection_guard": LEVELS}


def _check(v: dict):
    """A rule of the wrong kind, such as "audit": true for {"enabled": true}, must not count as no rule. Nor must a word that
    does not exist; capitals do not matter."""
    for k, kind in _KINDS.items():
        if v.get(k) is not None and not isinstance(v[k], kind):
            raise ValueError(f'"{k}" has a value of the wrong kind')
    for k, words in _WORDS.items():
        if isinstance(v.get(k), str):
            v[k] = v[k].strip().lower()
            if v[k] and v[k] not in words:
                raise ValueError(f'"{k}" must be {" or ".join(words)}, not {v[k][:40]!r}')
    m = v.get("mcp")
    if m is not None and not isinstance(m, bool) and not (isinstance(m, dict) and isinstance(m.get("allowed"), list)):
        raise ValueError('"mcp" must be true, false or {"allowed": [names]}')


_ADMINS = ("S-1-5-32-544", "S-1-5-18", "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464")  # Administrators, Windows, TrustedInstaller


def _owner(p: Path) -> str:
    """The SID of the owner of a file or folder, "" when it cannot be found out."""
    import ctypes
    from ctypes import wintypes
    adv, k = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    get_info, to_text = adv.GetNamedSecurityInfoW, adv.ConvertSidToStringSidW
    get_info.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, *[ctypes.POINTER(ctypes.c_void_p)] * 5]
    to_text.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    k.LocalFree.argtypes = [ctypes.c_void_p]
    sid, about, text = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_wchar_p()
    if get_info(str(p), 1, 1, ctypes.byref(sid), None, None, None, ctypes.byref(about)):  # a file, its owner
        return ""
    try:
        if not to_text(sid, ctypes.byref(text)):
            return ""
        value = text.value
        k.LocalFree(text)
        return value
    finally:
        k.LocalFree(about)


def _by_admin(p: Path) -> bool:
    """Do the file and its folder belong to an administrator? Every account may make a folder in C:\\ProgramData when it is not there yet."""
    try:
        if os.name == "nt":
            return all(_owner(x) in _ADMINS for x in (p, p.parent))
        return all(os.stat(x).st_uid == 0 for x in (p, p.parent))
    except OSError:
        return False


def _limits_only(v: dict) -> dict:
    """What counts of a policy file that somebody else than an administrator may have written: its limits, but nothing that gives more
    freedom, shows a text of theirs or sends the audit log to a place of theirs."""
    out = {k: x for k, x in v.items() if k not in ("message", "audit")}
    if (v.get("audit") or {}).get("enabled"):
        out["audit"] = {"enabled": True}
    return {**out, "_unverified": True, "message": "The policy file on this computer does not belong to an administrator. Its limits apply; its message and audit folder do not."}


_cache: dict = {"key": None, "v": {}}


def get() -> dict:
    """The policy in force ({} when there is none). A file that cannot be read is reported, and treated as the
    strictest reasonable policy rather than as no policy."""
    for p in _PATHS:
        try:
            st = p.stat()
        except OSError:
            continue
        key = (str(p), st.st_mtime_ns, st.st_size)
        if _cache["key"] == key:
            return _cache["v"]
        try:
            v = json.loads(p.read_text(encoding="utf-8-sig"))
            if not isinstance(v, dict):
                raise ValueError("not a JSON object")
            _check(v)
            if not _by_admin(p):
                log.warning("organization policy %s does not belong to an administrator: only its limits apply", p)
                v = _limits_only(v)
            v["_path"] = str(p)
        except Exception as e:  # noqa: BLE001
            log.error("organization policy %s cannot be read (%s): using a strict fallback", p, e)
            v = {"_path": str(p), "_error": str(e), "permission_modes": ["plan", "ask"], "file_scope": "workspace",
                 "injection_guard": "strict", "require_token": True, "plugins": False, "mcp": False, "audit": {"enabled": True},
                 "message": f"The organization policy file could not be read ({e}); Flintbox runs restricted."}
        _cache.update(key=key, v=v)
        return v
    _cache.update(key=None, v={})
    return {}


def active() -> bool:
    return bool(get())


def clamp_mode(mode: str) -> str:
    allowed = [m for m in (get().get("permission_modes") or MODES) if m in MODES] or ["plan"]
    if mode in allowed:
        return mode
    # the most capable allowed mode that is not more permissive than the one asked for
    for m in reversed(MODES[: MODES.index(mode) + 1] if mode in MODES else MODES):
        if m in allowed:
            return m
    return mode if mode in MODES else MODES[0]  # only more permissive ones are allowed: a rule never gives more than was asked for


def file_scope(scope: str | None) -> str | None:
    return "workspace" if get().get("file_scope") == "workspace" else scope


def web_allowed() -> bool:
    return get().get("web_access", True) is not False


def guard_level(level: str | None) -> str:
    level = level if level in LEVELS else "strict"
    floor = get().get("injection_guard")
    if floor in LEVELS and LEVELS.index(level) < LEVELS.index(floor):
        return floor
    return level


def token_forced() -> bool:
    return bool(get().get("require_token"))


def _own_engine(url: str) -> bool:
    """Is this really the address of one of Flintbox's own engine models? What the connection says about itself does not count."""
    from urllib.parse import urlsplit

    from . import config
    try:
        u = urlsplit(url.strip())
        return u.hostname in ("127.0.0.1", "localhost") and u.port in {int(e.get("port") or 0) for e in config.load().get("engines") or []} - {0}
    except ValueError:
        return False


def provider_allowed(base_url: str, engine: bool = False) -> bool:
    allowed = get().get("allowed_providers")
    if allowed is None or engine and _own_engine(base_url or ""):
        return True
    return any(_below(base_url or "", str(a)) for a in allowed if str(a).strip())


def _below(url: str, allowed: str) -> bool:
    """Is `url` on the allowed server and below its path? Compared part by part: as text, http://127.0.0.1.evil.example would
    begin with http://127.0.0.1."""
    from urllib.parse import unquote, urlsplit
    try:
        u, a = urlsplit(url.strip()), urlsplit(allowed.strip())
        ports = u.port, a.port
    except ValueError:
        return False
    if u.scheme.lower() != a.scheme.lower() or not u.hostname or u.hostname != a.hostname or u.username is not None:
        return False
    if ports[1] is not None and (ports[0] or {"https": 443}.get(u.scheme.lower(), 80)) != ports[1]:
        return False
    path = a.path.lower().rstrip("/")
    if path and any(unquote(x) in (".", "..") for x in u.path.split("/")):  # /teamA/../teamB is teamB
        return False
    return u.path.lower() == path or u.path.lower().startswith(path + "/") or not path


def mcp_allowed(name: str) -> bool:
    m = get().get("mcp", True)
    if m is False:
        return False
    if isinstance(m, dict) and isinstance(m.get("allowed"), list):
        return name in m["allowed"]
    return True


def plugins_allowed() -> bool:
    return get().get("plugins", True) is not False


def hub_allowed() -> bool:
    return get().get("hub_downloads", True) is not False


def model_here(name: str) -> bool:
    """Is this model on the computer already (a folder, or in the Hugging Face cache)?"""
    if not name or Path(name).expanduser().exists():
        return True
    hub = Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub")
    return any((hub / f"models--{name.replace('/', '--')}" / "snapshots").glob("*/*.json"))


def check_model(name: str):
    if not hub_allowed() and not model_here(name):
        raise RuntimeError(f"Your organization's policy does not allow model downloads, and {name} is not on this computer.")


def sharing_allowed() -> bool:
    """May this computer share its models on the network? Not when the policy file cannot be read either."""
    return get().get("model_sharing", "_error" not in get()) is not False


def machines_allowed() -> bool:
    """May training data and models go to a rented GPU machine? Where the model endpoints are limited, only when the
    policy says so expressly: a rented machine is one more place the data goes to."""
    p = get()
    return p.get("rented_machines", "_error" not in p and p.get("allowed_providers") is None) is True


def audit_forced() -> bool:
    return bool((get().get("audit") or {}).get("enabled"))


def incognito_allowed() -> bool:
    """Conversations without any record: not where the audit log is mandatory, or when the policy cannot be read."""
    return not audit_forced() and get().get("incognito", "_error" not in get()) is not False


def audit_dir() -> str:
    return str((get().get("audit") or {}).get("dir") or "")


def public() -> dict:
    """What the UI shows: which settings the organization fixed."""
    p = get()
    if not p:
        return {"active": False}
    return {"active": True, "message": p.get("message", ""), "error": p.get("_error", ""),
            "permission_modes": [m for m in (p.get("permission_modes") or MODES) if m in MODES],
            "file_scope": p.get("file_scope"), "web_access": web_allowed(), "injection_guard": p.get("injection_guard"),
            "providers_limited": p.get("allowed_providers") is not None, "mcp_limited": p.get("mcp", True) is not True,
            "plugins": plugins_allowed(), "hub_downloads": hub_allowed(),
            "model_sharing": sharing_allowed(), "rented_machines": machines_allowed(), "incognito": incognito_allowed(), "audit": audit_forced()}
