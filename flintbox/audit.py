"""Audit log: what the agent did and who allowed it, one JSON line per event, in a chain that shows tampering.

Each line carries `h`, the SHA-256 of the previous line's `h` and this line's own content. Changing, removing or
inserting a line breaks the chain from there on; `verify()` (and `python -m flintbox --verify-audit FILE`) finds where.

Recorded: tool calls with their (shortened) arguments and outcome, approvals and refusals with their reason,
prompt-injection signals, blocked secret leaks, settings changes (which keys, never the values), MCP servers
connecting, engine models starting, refused API requests. Keys and tokens are masked before anything is written.

The log is in ~/.flintbox/logs/audit (one file per month) unless an organization policy names a folder. It is on by
default (security.audit); a policy can make it mandatory.
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

_lock = threading.Lock()
_MASK_RE = re.compile(r"(?i)((?:api[_-]?key|token|secret|password|authorization|bearer)[\"'\s:=]+)([^\s\"',}]{6,})")


def _enabled() -> bool:
    from . import config, policy
    return policy.audit_forced() or bool((config.load().get("security") or {}).get("audit", True))


def folder() -> Path:
    from . import policy
    from .config import LOGS_DIR
    d = policy.audit_dir()
    return Path(d) if d else LOGS_DIR / "audit"


def _redact(v, secrets: list[str]):
    if isinstance(v, str):
        for s in secrets:
            if s and s in v:
                v = v.replace(s, "••••")
        v = _MASK_RE.sub(lambda m: m.group(1) + "••••", v)
        from .guard import _SECRET_RE
        v = _SECRET_RE.sub("••••", v)
        return v if len(v) <= 2000 else v[:2000] + f"… [{len(v) - 2000} more]"
    if isinstance(v, dict):
        return {k: ("••••" if re.search(r"(?i)key|token|secret|password", str(k)) and isinstance(x, str) and x
                    else _redact(x, secrets)) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_redact(x, secrets) for x in list(v)[:50]]
    return v


def _tail_hash(fh) -> str:
    try:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - 65536))
        for line in reversed(fh.read().splitlines()):
            if line.strip():
                return json.loads(line).get("h", "")
    except (OSError, ValueError):
        pass
    return ""


def _locked(fh, on: bool):
    """Several Flintbox programs append to the same file: one writer at a time keeps the chain whole."""
    if os.name == "nt":
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK if on else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX if on else fcntl.LOCK_UN)


def log(event: str, **fields) -> None:
    from .store import is_private
    if is_private(fields.get("session")):  # incognito: no record; not possible where the log is mandatory
        return
    try:
        if not _enabled():
            return
        from . import apps, config, guard
        sec = guard.known_secrets(config.load())
        d = folder()
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"audit-{time.strftime('%Y-%m')}.jsonl"
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, "app": apps.APP, "pid": os.getpid(),
               "user": _user(), **_redact(fields, sec)}
        body = json.dumps(rec, ensure_ascii=False, sort_keys=True)
        with _lock, open(f, "a+b") as fh:
            _locked(fh, True)
            try:
                prev = _tail_hash(fh)
                rec["h"] = hashlib.sha256((prev + body).encode("utf-8")).hexdigest()
                fh.seek(0, os.SEEK_END)
                fh.write((json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))
                fh.flush()
            finally:
                _locked(fh, False)
    except Exception:  # noqa: BLE001 - the log must never break the action it records
        pass


def _user() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return ""


def verify(path: str | Path) -> dict:
    """Check a log file's chain. {"ok": bool, "lines": n, "first_bad": line number or None}"""
    prev, n = "", 0
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                return {"ok": False, "lines": n, "first_bad": n}
            h = rec.pop("h", "")
            body = json.dumps(rec, ensure_ascii=False, sort_keys=True)
            if hashlib.sha256((prev + body).encode("utf-8")).hexdigest() != h:
                return {"ok": False, "lines": n, "first_bad": n}
            prev = h
    return {"ok": True, "lines": n, "first_bad": None}
