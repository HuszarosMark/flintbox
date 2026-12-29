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

import contextlib
import getpass
import hashlib
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

_lock = threading.Lock()
_plain = logging.getLogger("flintbox.audit")
STATE = {"folder": "", "again": 0.0, "error": ""}  # the folder that could not be written: when to try next, and why
_MASK_RE = re.compile(r"(?i)((?:api[_-]?key|token|secret|password|authorization|bearer)[\"'\s:=]+)([^\s\"',}]{6,})")


def _enabled() -> bool:
    from . import config, policy
    return policy.audit_forced() or bool((config.load().get("security") or {}).get("audit", True))


def folder() -> Path:
    from . import policy
    from .config import LOGS_DIR
    d = policy.audit_dir()
    return Path(d) if d else LOGS_DIR / "audit"


def _sound(s: str) -> str:
    """Half an emoji cannot be written as UTF-8, and an entry that cannot be written would be missing."""
    return s.encode("utf-8", "replace").decode("utf-8")


def _redact(v, secrets: list[str]):
    if isinstance(v, str):
        for s in secrets:
            if s and s in v:
                v = v.replace(s, "••••")
        v = _MASK_RE.sub(lambda m: m.group(1) + "••••", v)
        from .guard import _SECRET_RE
        v = _SECRET_RE.sub("••••", v)
        v = _sound(v)
        return v if len(v) <= 2000 else v[:2000] + f"… [{len(v) - 2000} more]"
    if isinstance(v, dict):
        return {_sound(k) if isinstance(k, str) else k: ("••••" if re.search(r"(?i)key|token|secret|password", str(k)) and isinstance(x, str) and x
                    else _redact(x, secrets)) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_redact(x, secrets) for x in list(v)[:50]]
    return v


def _tail_hash(fh) -> str:
    fh.seek(0, os.SEEK_END)
    size, n = fh.tell(), 65536
    while size:
        fh.seek(max(0, size - n))
        lines = fh.read().splitlines()
        whole = [x for x in (lines if n >= size else lines[1:]) if x.strip()]  # the first one may be cut
        if whole or n >= size:
            try:
                return json.loads(whole[-1]).get("h", "") if whole else ""
            except ValueError:
                return ""
        n *= 8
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
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, "app": apps.APP, "pid": os.getpid(),
               "user": _user(), **_redact(fields, sec)}
        with _lock:
            _write(d, rec)
    except Exception as e:  # noqa: BLE001 - the log must never break the action it records
        STATE["error"] = f"an entry could not be written: {type(e).__name__}"  # Settings show it
        _plain.error("audit log: %s: %s", type(e).__name__, e)


def _waiting(wait: Path) -> list[dict]:
    """The entries that wait. A line that a crash or a full disk cut off is kept as text."""
    out = []
    for line in wait.read_text(encoding="utf-8", errors="replace").splitlines() if wait.exists() else []:
        if not line.strip():
            continue
        try:
            r = json.loads(line)
            out.append(r if isinstance(r, dict) else {"event": "unreadable", "text": line[:2000]})
        except ValueError:
            out.append({"event": "unreadable", "text": line[:2000]})
    return out


def _append(d: Path, records: list[dict]):
    """All of them or none: what a full disk cut off is taken back, because the entries are delivered once more later."""
    with open(d / f"audit-{time.strftime('%Y-%m')}.jsonl", "a+b", buffering=0) as fh:
        _locked(fh, True)
        try:
            prev = _tail_hash(fh)
            lines = []
            for r in records:
                r = {k: v for k, v in r.items() if k != "h"}  # an entry that waited may have one from its first try
                prev = hashlib.sha256((prev + json.dumps(r, ensure_ascii=False, sort_keys=True)).encode("utf-8")).hexdigest()
                lines.append(json.dumps({**r, "h": prev}, ensure_ascii=False, sort_keys=True) + "\n")
            rest, start = memoryview("".join(lines).encode("utf-8")), fh.seek(0, os.SEEK_END)
            try:
                while rest:
                    rest = rest[fh.write(rest):]
            except OSError:
                with contextlib.suppress(OSError):
                    fh.truncate(start)
                raise
        finally:
            _locked(fh, False)


def _write(d: Path, rec: dict):
    """Append to this month's file. When the folder cannot be written (a file server that is off), the entries wait in a
    file on this computer and follow later; the folder is then tried once a minute, not with every entry."""
    from .config import LOGS_DIR, _alone
    wait = LOGS_DIR / "audit-waiting.jsonl"
    if time.time() >= STATE["again"] or STATE["folder"] != str(d):
        try:
            d.mkdir(parents=True, exist_ok=True)
            if wait.exists():
                with _alone("audit.lock"):  # one program delivers them, and none adds to them meanwhile
                    _append(d, [*_waiting(wait), rec])
                    wait.unlink(missing_ok=True)
            else:
                _append(d, [rec])
            STATE.update(folder=str(d), again=0.0, error="")
            return
        except OSError as e:
            if not STATE["error"] or STATE["folder"] != str(d):
                from .datafiles import notice
                notice(f"The audit log cannot be written to {d} ({e.strerror or e}). The entries wait on this computer and follow later.", "error")
            STATE.update(folder=str(d), again=time.time() + 60, error=f"{d} cannot be written: {e}")
    wait.parent.mkdir(parents=True, exist_ok=True)
    with _alone("audit.lock"), open(wait, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")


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
