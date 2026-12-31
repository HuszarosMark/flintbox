"""Flintbox Serve: a computer that runs models for others, as a program of its own.

The model server itself is share.py (the same address, port and key as *Network sharing* in Flintbox, so a client keeps
working when a computer changes from one to the other). Here is what a server for many people needs on top of it:

  * named access keys: who may use which models, until when, how much per minute and day; only a hash is stored
  * a waiting line per model, fair between the keys, instead of requests that slow each other down
  * names of your own for models ("company-chat"), with a second model that takes over when the first does not answer
  * models that stay loaded, and are started again when they stop
  * HTTPS with the company's certificate or one made here; the networks that may connect
  * usage per key and model (numbers only, never texts), /health and /metrics for monitoring

The server runs in the background without a window (desktop.py); while it does, the Flintbox window does not share.
Config: {"serve": DEFAULTS}; usage: ~/.flintbox/serve/usage.db.
"""
from __future__ import annotations

import asyncio
import contextlib
import csv
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
import socket
import sqlite3
import sys
import time
from collections import Counter
import uuid
from collections import deque
from pathlib import Path

from . import apps, audit, config

log = logging.getLogger("flintbox.serve")

DIR = config.DATA_DIR / "serve"
DEFAULTS: dict = {
    "keys": [],            # see new_key
    "shared_key": True,    # the one key of Network sharing also works
    "aliases": [],         # {"name", "targets": [model, second model ...]}
    "aliases_only": False,  # clients see only these names
    "keep": [],            # engine models that stay loaded
    "max_parallel": 4,     # requests at once per model that does not run in the Flintbox engine
    "max_queue": 50, "queue_s": 300,
    "networks": [],        # who may connect, as CIDR; empty: every private network
    "tls": "off",          # off | self | own
    "cert": "", "cert_key": "",
    "awake": True, "log_days": 90, "paused": False}
PRIORITY = {"high": 0, "normal": 1, "low": 2}
SHARED = {"id": "shared", "name": "Shared key"}
NOBODY = {"id": "", "name": "No key"}


def on() -> bool:
    return apps.APP == "serve"


def settings() -> dict:
    return {**DEFAULTS, **(config.load().get("serve") or {})}


def _save(**changes) -> dict:
    cfg = config.load()
    cfg["serve"] = {**(cfg.get("serve") or {}), **changes}
    config.save(cfg)
    return settings()


# ------------------------------------------------------------------ settings
def _number(v, low: int, high: int, what: str) -> int:
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number") from None
    if not low <= v <= high:
        raise ValueError(f"{what} must be between {low} and {high}")
    return v


def networks(given) -> list[str]:
    out = []
    for n in given:
        n = str(n).strip()
        if not n:
            continue
        try:
            net = ipaddress.ip_network(n, strict=False)
        except ValueError:
            raise ValueError(f"“{n}” is not a network. Write it like 192.168.10.0/24, or one address like 10.0.0.15.") from None
        if net.version != 4:
            raise ValueError("Only IPv4 networks can be used")
        if net.prefixlen < 8:
            raise ValueError(f"{n} would open the server to large parts of the internet; use /8 or smaller networks")
        out.append(str(net))
    return list(dict.fromkeys(out))


def _aliases(given) -> list[dict]:
    out, seen = [], set()
    for a in given:
        name, targets = str(a.get("name") or "").strip(), [str(t) for t in a.get("targets") or [] if t]
        if not name or len(name) > 80 or any(c in name for c in "\"'<>\\\n\r\t"):
            raise ValueError("A model name needs 1 to 80 characters, without quotes or backslashes")
        if name.lower() in seen:
            raise ValueError(f"The name “{name}” is there twice")
        if not targets:
            raise ValueError(f"Choose a model for “{name}”")
        if name in targets:
            raise ValueError(f"“{name}” cannot stand for itself; choose another name")
        seen.add(name.lower())
        out.append({"name": name, "targets": list(dict.fromkeys(targets))[:4]})
    return out


def update(body: dict) -> dict:
    """Change settings (keys have their own functions). Raises ValueError with a sentence for the user."""
    new: dict = {}
    for k in ("shared_key", "aliases_only", "awake", "paused"):
        if k in body:
            new[k] = bool(body[k])
    for k, low, high, what in (("max_parallel", 1, 256, "Requests at once"), ("max_queue", 0, 10000, "Waiting requests"),
                               ("queue_s", 5, 3600, "The waiting time"), ("log_days", 1, 3650, "Days to keep")):
        if k in body:
            new[k] = _number(body[k], low, high, what)
    if "networks" in body:
        new["networks"] = networks(body["networks"])
    if "aliases" in body:
        new["aliases"] = _aliases(body["aliases"])
    if "keep" in body:
        ids = {e["id"] for e in config.load().get("engines") or []}
        new["keep"] = [e for e in body["keep"] if e in ids]
    if {"tls", "cert", "cert_key"} & set(body):
        t = {k: str(body.get(k, settings()[k]) or "").strip().strip('"') for k in ("tls", "cert", "cert_key")}
        if t["tls"] not in ("off", "self", "own"):
            raise ValueError("Unknown kind of encryption")
        if t["tls"] == "own":
            check_cert(t["cert"], t["cert_key"])
        if t["tls"] == "self" and not SELF_CERT.exists():
            make_cert()
        new.update(t)
    s = _save(**new)
    if new:
        audit.log("serve_settings", changed=sorted(new), networks=s["networks"], tls=s["tls"], paused=s["paused"])
    if "keep" in new:
        _failed.clear()
    return s


# ------------------------------------------------------------------ access keys
def _hash(key: str) -> str:  # the keys are 120 random bits: nothing to guess, so a plain hash is enough
    return hashlib.sha256(key.encode()).hexdigest()


def _key_fields(body: dict) -> dict:
    out: dict = {}
    if "name" in body:
        out["name"] = str(body["name"] or "").strip()[:80]
        if not out["name"]:
            raise ValueError("Give the key a name: the person, computer or department that uses it")
    if "expires" in body:
        out["expires"] = float(body["expires"]) if body["expires"] else None
    if "models" in body:
        out["models"] = [str(m) for m in body["models"]] if body["models"] else None
    if "priority" in body:
        if body["priority"] not in PRIORITY:
            raise ValueError("Unknown priority")
        out["priority"] = body["priority"]
    for k, what in (("rpm", "Requests per minute"), ("tokens_day", "Tokens per day")):
        if k in body:
            out[k] = _number(body[k] or 0, 0, 10 ** 12, what)
    for k in ("monitor", "off"):
        if k in body:
            out[k] = bool(body[k])
    return out


def new_key(body: dict) -> tuple[dict, str]:
    """(entry, the key). The key is shown once; afterwards only its hash and last four characters are known."""
    from .share import new_key as random_key
    key = random_key()
    k = {"id": uuid.uuid4().hex[:8], "created": time.time(), "expires": None, "models": None, "rpm": 0, "tokens_day": 0,
         "priority": "normal", "monitor": False, "off": False, **_key_fields({"name": "", **body}),
         "hash": _hash(key), "tail": key[-4:]}
    _save(keys=[*settings()["keys"], k])
    audit.log("serve_key", action="created", key=k["name"], id=k["id"])
    return public_key(k), key


def change_key(kid: str, body: dict) -> dict:
    keys = [dict(k) for k in settings()["keys"]]
    k = next((k for k in keys if k["id"] == kid), None)
    if not k:
        raise KeyError(kid)
    k.update(_key_fields(body))
    _save(keys=keys)
    audit.log("serve_key", action="changed", key=k["name"], id=kid, changed=sorted(body))
    return public_key(k)


def replace_key(kid: str) -> tuple[dict, str]:
    """A new secret for the same person: limits and usage stay, the old key stops working."""
    from .share import new_key as random_key
    key, keys = random_key(), [dict(k) for k in settings()["keys"]]
    k = next((k for k in keys if k["id"] == kid), None)
    if not k:
        raise KeyError(kid)
    k.update(hash=_hash(key), tail=key[-4:])
    _save(keys=keys)
    audit.log("serve_key", action="replaced", key=k["name"], id=kid)
    return public_key(k), key


def delete_key(kid: str) -> None:
    k = next((k for k in settings()["keys"] if k["id"] == kid), None)
    if not k:
        raise KeyError(kid)
    _save(keys=[x for x in settings()["keys"] if x["id"] != kid])
    audit.log("serve_key", action="deleted", key=k["name"], id=kid)


def public_key(k: dict) -> dict:
    return {**{x: v for x, v in k.items() if x != "hash"}, "expired": expired(k)}


def expired(k: dict) -> bool:
    return bool(k.get("expires") and k["expires"] < time.time())


def network_ok(ip: str) -> bool:
    from . import share
    nets = settings()["networks"]
    if not nets:
        return share.private(ip)
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_loopback or a.version == 4 and any(a in ipaddress.ip_network(n) for n in nets)


def identify(given: str, share_key: str, require: bool) -> tuple[dict | None, str]:
    """(who, why not). A named key also counts when no key is required, so its limits and usage apply."""
    s = settings()
    if given:
        h = _hash(given)
        for k in s["keys"]:
            if hmac.compare_digest(h, k["hash"]):
                if k.get("off"):
                    return None, "This API key is switched off."
                if expired(k):
                    return None, "This API key has expired. Ask for a new one."
                return k, ""
        if s["shared_key"] and share_key and hmac.compare_digest(given.encode(), share_key.encode()):
            return SHARED, ""
    if not require:
        return NOBODY, ""
    return None, "Wrong or missing API key. Ask the person who runs the model server for one."


# ------------------------------------------------------------------ limits per key
_rate: dict[str, deque] = {}


def _tokens_used_up(who: dict) -> tuple[str, int] | None:
    if who.get("tokens_day") and tokens_today(who["id"]) >= who["tokens_day"]:
        t = time.localtime()
        return (f"The daily limit of {who['tokens_day']:,} tokens for this key is used up. It starts again at midnight.",
                86400 - t.tm_hour * 3600 - t.tm_min * 60 - t.tm_sec)
    return None


def refused_now(who: dict) -> tuple[int, str] | None:
    """(status, why) when a key that was fine on arrival is not any more, now that its request had to wait."""
    if who.get("id") in ("", "shared", None):
        return None
    k = next((k for k in settings()["keys"] if k["id"] == who["id"] and k["hash"] == who["hash"]), None)
    if not k or k.get("off") or expired(k):
        return 401, "This API key is not valid any more."
    used = _tokens_used_up(k)
    return (429, used[0]) if used else None


def over_limit(who: dict) -> tuple[str, int] | None:
    """(message, seconds to wait) when the key has used up its requests or tokens; counts the request otherwise."""
    now = time.time()
    if used := _tokens_used_up(who):
        return used
    if who.get("rpm"):
        q = _rate.setdefault(who["id"], deque())
        while q and now - q[0] >= 60:
            q.popleft()
        if len(q) >= who["rpm"]:
            return f"This key may send {who['rpm']} requests per minute.", max(1, int(61 - (now - q[0])))
        q.append(now)
    return None


# ------------------------------------------------------------------ which model
async def offered(who: dict | None = None) -> dict[str, dict]:
    """{name: {"owner", "ctx", "targets"}} as this key sees them: the names of your own first."""
    from . import share
    s, routes = settings(), await share.routes(fresh=True)
    out: dict[str, dict] = {}
    for a in s["aliases"]:
        up = [r for t in a["targets"] if (r := share.lookup(routes, t))]
        if up:
            out[a["name"]] = {"owner": "Flintbox Serve", "ctx": min((r["ctx"] for r in up if r["ctx"]), default=0),
                              "targets": a["targets"]}
    if not s["aliases_only"]:
        for n, r in routes.items():
            out.setdefault(n, {"owner": r["owner"], "ctx": r["ctx"], "targets": [n]})
    allowed = (who or {}).get("models")
    return {n: v for n, v in out.items() if allowed is None or n in allowed}


async def pick(name: str, who: dict) -> tuple[str, list[tuple[dict, str]]]:
    """(name, [(connection, model), the ones that take over ...]). PermissionError: not for this key; LookupError: unknown."""
    from . import share
    s, allowed = settings(), who.get("models")
    if not name:
        name = next(iter(await offered(who)), "")
        if not name:
            raise LookupError("This server offers no model at the moment.")
    if allowed is not None and name not in allowed:
        raise PermissionError(f"Your API key may not use the model “{name}”.")
    alias = next((a for a in s["aliases"] if a["name"] == name), None)
    if not alias and s["aliases_only"]:
        raise LookupError(f"This server has no model “{name}”.")
    hits = [h for t in (alias["targets"] if alias else [name]) if (h := await share.resolve(t))]
    if not hits:
        raise LookupError(f"The model “{name}” is not offered by this server, or the program that runs it is not started.")
    return name, hits


# ------------------------------------------------------------------ the waiting line
class Busy(Exception):
    """No place: (status, message)"""


class Line:
    """The requests to one model: at most `limit` run, the others wait. Next is the highest priority, then whoever has the
    fewest running, then whose last turn is the longest ago, then who came first: one person with many requests cannot
    block the others, also where the model answers one at a time."""

    def __init__(self):
        self.running: list[str] = []
        self.waiting: list[tuple[int, int, str, asyncio.Future]] = []
        self.served: dict[str, int] = {}  # who -> the number of their last turn
        self.n, self.limit, self.turns = 0, 1, 0

    def _run(self, who: str):
        self.turns += 1
        self.served[who] = self.turns
        self.running.append(who)

    def _next(self):
        while self.waiting and len(self.running) < self.limit:
            w = min(self.waiting, key=lambda w: (w[0], self.running.count(w[2]), self.served.get(w[2], 0), w[1]))
            self.waiting.remove(w)
            if not w[3].done():
                self._run(w[2])
                w[3].set_result(None)
        if not self.waiting and not self.running:
            self.served.clear()

    def _make_room(self, who: str, rank: int) -> bool:
        """The line is full: the newest request of whoever has the most in it goes, when that is at least two more than `who` has.
        Nobody loses a place to somebody of a lower priority."""
        n = Counter(w[2] for w in self.waiting if w[0] >= rank)
        most = max(n, key=n.get, default=None)
        if most is None or n[most] < sum(w[2] == who for w in self.waiting) + 2:
            return False
        last = max((w for w in self.waiting if w[2] == most and w[0] >= rank), key=lambda w: w[1])
        self.waiting.remove(last)
        if not last[3].done():
            last[3].set_exception(Busy(429, "The server is busy: you have the most requests waiting for this model, and others need a place. Try again shortly."))
        return True

    async def enter(self, who: str, priority: str, limit: int, most: int, seconds: float):
        self.limit = max(1, limit)
        self._next()
        if len(self.running) < self.limit:
            self._run(who)
            return
        if len(self.waiting) >= most and not self._make_room(who, PRIORITY.get(priority, 1)):
            raise Busy(429, f"The server is busy: {len(self.waiting)} requests are waiting for this model already. Try again shortly.")
        self.n += 1
        f = asyncio.get_running_loop().create_future()
        w = (PRIORITY.get(priority, 1), self.n, who, f)
        self.waiting.append(w)
        try:
            await asyncio.wait_for(asyncio.shield(f), seconds)
        except BaseException as e:  # too long, or the client went away
            if w in self.waiting:
                self.waiting.remove(w)
            elif f.done() and not f.cancelled() and f.exception():  # its place went to somebody with fewer requests
                raise
            elif f.done() and not f.cancelled():  # its turn came at the same moment
                self.leave(who)
            f.cancel()
            if isinstance(e, asyncio.TimeoutError):
                raise Busy(503, f"The model was busy for {seconds:g} seconds. Try again later.") from None
            raise

    def leave(self, who: str):
        if who in self.running:
            self.running.remove(who)
        self._next()


LINES: dict[str, Line] = {}
LIVE: dict[int, dict] = {}  # requests being answered or waiting, for the overview
_ids = iter(range(1, 1 << 62))


def limit_of(p: dict) -> int:
    """How many requests the model answers at once: the engine's own number, else the setting."""
    if p.get("engine"):
        from . import engine
        return engine.parallel(engine.get(p["engine"]) or {})
    return settings()["max_parallel"]


class Ticket:
    """One request from its arrival to its last byte: its place in the line and its numbers."""

    def __init__(self, who: dict, ip: str, name: str, kind: str):
        self.who, self.ip, self.name, self.kind = who, ip, name, kind
        self.id, self.t0, self.line, self.wait = next(_ids), time.time(), None, 0.0
        self.status, self.done = 0, False
        self.meter = Meter()
        LIVE[self.id] = {"key": who["name"], "ip": ip, "model": name, "since": self.t0, "state": "waiting", "meter": self.meter}

    async def enter(self, p: dict, model: str):
        s = settings()
        line = LINES.setdefault(p.get("engine") or f"{p['id']}/{model}", Line())
        LIVE[self.id]["state"] = "waiting"
        t = time.time()
        # people without a key of their own are told apart by their address
        me = self.who["id"] if self.who["id"] not in ("", "shared") else self.ip
        await line.enter(me, self.who.get("priority", "normal"), limit_of(p), s["max_queue"], s["queue_s"])
        self.line, self.me = line, me
        self.wait += time.time() - t
        if why := refused_now(self.who):  # other answers for this key, or its owner, came in between
            raise Busy(*why)
        LIVE[self.id]["state"] = "running"

    def leave(self):
        if self.line:
            self.line.leave(self.me)
            self.line = None

    def end(self, status: int = 0):
        if self.done:
            return
        self.done = True
        self.leave()
        LIVE.pop(self.id, None)
        m = self.meter
        m.settle()
        record(ts=self.t0, key=self.who["id"], key_name=self.who["name"], ip=self.ip, model=self.name, kind=self.kind,
               status=status or self.status, prompt=m.prompt, completion=m.completion, wait_ms=int(self.wait * 1000),
               first_ms=int((m.first - self.t0) * 1000) if m.first else None, total_ms=int((time.time() - self.t0) * 1000))


class Meter:
    """Reads the token counts out of an answer that passes through. Keeps nothing of the text."""

    def __init__(self):
        self.prompt = self.completion = self.pieces = 0
        self.first, self.asked = 0.0, 0
        self.stream = self.hide = False
        self._buf = b""

    def prepare(self, body: dict):
        """Ask a streaming server for its token counts; the client gets them only when it asked itself."""
        self.stream = bool(body.get("stream"))
        self.asked = _text_size(body.get("messages") or body.get("prompt"))
        if self.stream:
            opts = body.get("stream_options") if isinstance(body.get("stream_options"), dict) else {}
            self.hide = not opts.get("include_usage")
            body["stream_options"] = {**opts, "include_usage": True}

    def _usage(self, d):
        u = d.get("usage") if isinstance(d, dict) else None
        if isinstance(u, dict):
            self.prompt = int(u.get("prompt_tokens") or self.prompt)
            self.completion = int(u.get("completion_tokens") or self.completion)

    def feed(self, b: bytes) -> bytes:
        if self.stream:  # another answer arrives in one piece: when its first token was written is not known
            self.first = self.first or time.time()
        else:
            if len(self._buf) < 16 * 1024 * 1024:
                self._buf += b
            return b
        *lines, self._buf = (self._buf + b).split(b"\n")
        out = []
        for ln in lines:
            if ln.startswith(b"data:") and b'"usage"' in ln:
                try:
                    d = json.loads(ln[5:])
                except ValueError:
                    d = None
                self._usage(d)
                if self.hide and isinstance(d, dict) and d.get("usage") and d.get("choices") == []:
                    continue
            if ln.startswith(b"data: {"):
                self.pieces += 1
            out.append(ln + b"\n")
        return b"".join(out)

    def finish(self) -> bytes:
        rest, self._buf = self._buf, b""
        if self.stream:
            return rest
        try:
            self._usage(json.loads(rest))
        except ValueError:
            pass
        return b""

    def settle(self):
        """The server gave no numbers (it cannot, or the client left before the end): estimate them."""
        if self.pieces and not self.completion:
            self.completion = self.pieces  # about one token per event
            self.prompt = self.prompt or self.asked // 4


def _text_size(x) -> int:
    """Characters of text in a request; pictures do not count."""
    if isinstance(x, str):
        return len(x)
    if isinstance(x, list):
        return sum(map(_text_size, x))
    return sum(_text_size(x.get(k)) for k in ("content", "text")) if isinstance(x, dict) else 0


# ------------------------------------------------------------------ usage: numbers, never texts
_db: sqlite3.Connection | None = None
COLS = ("ts", "key", "key_name", "ip", "model", "kind", "status", "prompt", "completion", "wait_ms", "first_ms", "total_ms")


def _baseline(c: sqlite3.Connection):
    c.execute("""CREATE TABLE IF NOT EXISTS usage(ts REAL, key TEXT, key_name TEXT, ip TEXT, model TEXT, kind TEXT, status INTEGER,
                 prompt INTEGER, completion INTEGER, wait_ms INTEGER, first_ms INTEGER, total_ms INTEGER)""")
    c.execute("CREATE INDEX IF NOT EXISTS usage_ts ON usage(ts)")
    c.execute("CREATE INDEX IF NOT EXISTS usage_key ON usage(key, ts)")


def _totals(c: sqlite3.Connection):
    """What was deleted from `usage`, summed up: the counters for a monitoring program must never go down."""
    c.execute("""CREATE TABLE IF NOT EXISTS totals(model TEXT, key_name TEXT, n INTEGER, e INTEGER, p INTEGER, c INTEGER,
                 PRIMARY KEY(model, key_name))""")


MIGRATIONS = [_baseline, _totals]  # append only: a database remembers how many of them it has


def db() -> sqlite3.Connection:
    global _db
    if _db is None:
        from . import datafiles
        _db = datafiles.open_db("usage", DIR / "usage.db", MIGRATIONS, timeout=5)
        _db.execute("PRAGMA synchronous=NORMAL")
    return _db


def close_db():
    global _db
    if _db:
        _db.close()
        _db = None


def record(**r):
    try:
        db().execute(f"INSERT INTO usage VALUES({','.join('?' * len(COLS))})", [r.get(c) for c in COLS])
        db().commit()
    except sqlite3.Error as e:  # counting must never break an answer
        log.warning("usage: %s", e)


def midnight(days_ago: int = 0) -> float:
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday - days_ago, 0, 0, 0, 0, 0, -1))


def tokens_today(kid: str) -> int:
    r = db().execute("SELECT COALESCE(SUM(prompt + completion), 0) n FROM usage WHERE key=? AND ts>=?", (kid, midnight())).fetchone()
    return int(r["n"])


# 499: the client closed the connection before the answer was complete. That is nobody's fault, so it is counted apart.
_SUMS = ("COUNT(*) requests, SUM(CASE WHEN status >= 400 AND status <> 499 THEN 1 ELSE 0 END) errors, "
         "SUM(CASE WHEN status = 499 THEN 1 ELSE 0 END) cancelled, COALESCE(SUM(prompt),0) prompt, "
         "COALESCE(SUM(completion),0) completion, AVG(CASE WHEN status < 400 THEN wait_ms END) wait_ms, "
         "AVG(CASE WHEN status < 400 THEN first_ms END) first_ms, "
         "SUM(CASE WHEN status < 400 AND first_ms IS NOT NULL AND completion > 1 AND total_ms > first_ms THEN completion END) * 1000.0 / "
         "SUM(CASE WHEN status < 400 AND first_ms IS NOT NULL AND completion > 1 AND total_ms > first_ms THEN total_ms - first_ms END) speed")


def usage(days: int = 7) -> dict:
    """Sums since midnight `days` - 1 days ago: per day, key and model, and the last requests."""
    since = midnight(max(1, min(days, 3650)) - 1)

    def q(what: str, group: str):
        return [dict(r) for r in db().execute(f"SELECT {what}, {_SUMS} FROM usage WHERE ts>=? GROUP BY {group} ORDER BY requests DESC", (since,))]
    by_day = {r["day"]: r for r in q("strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime') day", "day")}
    names = [time.strftime("%Y-%m-%d", time.localtime(midnight(i) + 43200)) for i in range(min(days, 90) - 1, -1, -1)]
    return {"total": dict(db().execute(f"SELECT {_SUMS} FROM usage WHERE ts>=?", (since,)).fetchone()),
            "days": [by_day.get(d) or {"day": d, "requests": 0, "prompt": 0, "completion": 0, "errors": 0, "cancelled": 0} for d in names],
            "keys": q("key, MAX(key_name) name, MAX(ts) last", "key"), "models": q("model name", "model"),
            "last": [dict(r) for r in db().execute("SELECT * FROM usage ORDER BY ts DESC LIMIT 50")]}


def usage_csv(days: int) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["time", *COLS[1:]])
    for r in db().execute("SELECT * FROM usage WHERE ts>=? ORDER BY ts", (midnight(days - 1),)):
        # a name that starts like a formula must not run in a spreadsheet
        cells = [("'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t") else v) for v in list(r)[1:]]
        w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["ts"])), *cells])
    return out.getvalue()


def prune():
    old = (midnight(settings()["log_days"]),)
    with db():
        db().execute(f"""INSERT INTO totals SELECT COALESCE(model,''), COALESCE(key_name,''), {_COUNTS} FROM usage WHERE ts<? GROUP BY 1, 2
                         ON CONFLICT(model, key_name) DO UPDATE SET n=n+excluded.n, e=e+excluded.e, p=p+excluded.p, c=c+excluded.c""", old)
        db().execute("DELETE FROM usage WHERE ts<?", old)


_COUNTS = "COUNT(*) n, SUM(CASE WHEN status>=400 AND status<>499 THEN 1 ELSE 0 END) e, COALESCE(SUM(prompt),0) p, COALESCE(SUM(completion),0) c"


def metrics() -> str:
    """Prometheus text format: totals since the usage log began, and what goes on now."""
    def esc(v):
        return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    rows = db().execute(f"""SELECT model, key_name, SUM(n) n, SUM(e) e, SUM(p) p, SUM(c) c FROM (SELECT * FROM totals UNION ALL
                            SELECT COALESCE(model,''), COALESCE(key_name,''), {_COUNTS} FROM usage GROUP BY 1, 2)
                            GROUP BY model, key_name""").fetchall()
    out = []
    for name, col, text in (("requests", "n", "Requests"), ("errors", "e", "Requests that failed, without those the client cancelled"),
                            ("prompt_tokens", "p", "Tokens read"), ("completion_tokens", "c", "Tokens written")):
        out += [f"# HELP flintbox_{name}_total {text}", f"# TYPE flintbox_{name}_total counter"]
        out += [f'flintbox_{name}_total{{model="{esc(r["model"])}",key="{esc(r["key_name"])}"}} {r[col]}' for r in rows]
    now = [x["state"] for x in LIVE.values()]
    for state in ("running", "waiting"):
        out += [f"# TYPE flintbox_requests_{state} gauge", f"flintbox_requests_{state} {now.count(state)}"]
    from . import perf
    r = perf.snapshot()
    for name, v in (("gpu_memory_used_bytes", (r["gpu"] or {}).get("used")), ("gpu_memory_total_bytes", (r["gpu"] or {}).get("total")),
                    ("gpu_load_percent", (r["gpu"] or {}).get("load")), ("memory_used_bytes", (r["ram"] or {}).get("used")),
                    ("cpu_load_percent", r["cpu"]["load"])):
        if v is not None:
            out += [f"# TYPE flintbox_{name} gauge", f"flintbox_{name} {v}"]
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ HTTPS
SELF_CERT, SELF_KEY = DIR / "server.crt", DIR / "server.key"


def cert_files() -> tuple[str, str] | None:
    s = settings()
    if s["tls"] == "self":
        if not (SELF_CERT.exists() and SELF_KEY.exists()):
            make_cert()
        return str(SELF_CERT), str(SELF_KEY)
    return (s["cert"], s["cert_key"]) if s["tls"] == "own" else None


def check_cert(cert: str, key: str) -> None:
    import ssl
    for p, what in ((cert, "certificate"), (key, "private key")):
        if not p or not Path(p).is_file():
            raise ValueError(f"The {what} file does not exist: {p or '(empty)'}")

    def no_password():
        raise ValueError("The private key has a password. Save it without one (for example with openssl pkey), readable only for this account.")
    try:
        ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(cert, key, password=no_password)
    except (ssl.SSLError, OSError) as e:
        raise ValueError(f"The certificate and key cannot be used (PEM files that belong together are needed): {e}") from None


def make_cert() -> dict:
    """A certificate for this computer's names and addresses, signed by itself. Clients have to be told to trust it."""
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    from . import share
    host = socket.gethostname()
    names = []
    for n in (host, host.lower(), socket.getfqdn(), "localhost"):
        with contextlib.suppress(UnicodeError):  # a name that has no form for the network is left out
            n = n if n.isascii() else n.encode("idna").decode()
            if n and len(n) < 64 and n not in names:
                names.append(n)
    key = ec.generate_private_key(ec.SECP256R1())
    me = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Flintbox Serve on {host}"[:64])])
    now = datetime.datetime.now(datetime.timezone.utc)
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    c = (x509.CertificateBuilder().subject_name(me).issuer_name(me).public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - datetime.timedelta(hours=1)).not_valid_after(now + datetime.timedelta(days=825))
         .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address(a))
                                                                                       for a in ("127.0.0.1", *share.addresses())]), False)
         # trusted as itself and for nothing else: it may not sign other certificates below it
         .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
         .add_extension(x509.KeyUsage(True, False, False, False, False, True, False, False, False), True)
         .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), False)
         .add_extension(ski, False).add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ski), False)
         .sign(key, hashes.SHA256()))
    DIR.mkdir(parents=True, exist_ok=True)
    SELF_KEY.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    if os.name != "nt":
        SELF_KEY.chmod(0o600)
    SELF_CERT.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    audit.log("serve_certificate", action="made", names=names)
    return cert_info(SELF_CERT)


def cert_info(path) -> dict | None:
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        c = x509.load_pem_x509_certificate(Path(path).read_bytes())
        try:
            san = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            names = [str(n.value) for n in san]
        except x509.ExtensionNotFound:
            names = []
        fp = c.fingerprint(hashes.SHA256()).hex().upper()
        return {"names": names, "until": c.not_valid_after_utc.timestamp(), "fingerprint": ":".join(fp[i:i + 2] for i in range(0, 64, 2))}
    except (OSError, ValueError, ImportError):
        return None


# ------------------------------------------------------------------ one server per data folder
_lock_fh = None


def _try_lock(fh) -> bool:
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def take_lock(seconds: float = 0) -> bool:
    """True when this process is the server. The system frees the lock when the process ends, however it ends. `seconds`:
    how long to try, since another program may be looking at the lock right now."""
    end = time.monotonic() + seconds
    while not (got := _take_lock()) and time.monotonic() < end:
        time.sleep(0.1)
    return got


def _take_lock() -> bool:
    global _lock_fh
    if _lock_fh:
        return True
    DIR.mkdir(parents=True, exist_ok=True)
    fh = open(DIR / "serve.lock", "a+b")  # noqa: SIM115 - held for the life of the process
    if not _try_lock(fh):
        fh.close()
        return False
    _lock_fh = fh
    return True


def owner() -> bool:
    return bool(_lock_fh)


def free_lock():
    global _lock_fh
    if _lock_fh:
        _lock_fh.close()
        _lock_fh = None


def active_elsewhere() -> bool:
    """Does Flintbox Serve run on this computer (for this data folder), in another process?"""
    if _lock_fh or not (DIR / "serve.lock").exists():
        return False
    with open(DIR / "serve.lock", "a+b") as fh:
        return not _try_lock(fh)


def write_state(port: int):
    """Where the background server's own page is: the window looks here."""
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / "serve.json").write_text(json.dumps({"pid": os.getpid(), "port": port}), encoding="utf-8")


def read_state() -> dict | None:
    if not active_elsewhere():
        return None
    try:
        return json.loads((DIR / "serve.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ start with Windows, stay awake
RUN_KEY, RUN_NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "Flintbox Serve"


def command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).with_name(apps.APPS["serve"]["exe"])), "--server"]
    return [sys.executable, "-m", "flintbox.desktop", "--app", "serve", "--server"]


def autostart(want: bool | None = None) -> bool:
    """Start the server when this user signs in to Windows (None: just look)."""
    if os.name != "nt":
        return False
    import subprocess
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if want:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command()))
        try:
            winreg.QueryValueEx(k, RUN_NAME)
        except FileNotFoundError:
            return False
        if want is False:
            winreg.DeleteValue(k, RUN_NAME)
            return False
        return True


def boot_command() -> str:
    """For PowerShell as administrator: run at the start of the computer, before anybody signs in. It asks for the account's
    password, which Windows needs for the keys that are encrypted for this account."""
    exe, *args = command()
    q = "'" + exe.replace("'", "''") + "'"
    return (f"$c = Get-Credential \"$env:USERDOMAIN\\$env:USERNAME\"; Register-ScheduledTask -TaskName 'Flintbox Serve' "
            f"-Action (New-ScheduledTaskAction -Execute {q} -Argument '{' '.join(args)}') -Trigger (New-ScheduledTaskTrigger -AtStartup) "
            "-Settings (New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) "
            "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries) -User $c.UserName -Password $c.GetNetworkCredential().Password")


def firewall_command(port: int) -> str:
    who = ",".join(settings()["networks"]) or "LocalSubnet"
    return (f"New-NetFirewallRule -DisplayName 'Flintbox Serve' -Direction Inbound -Protocol TCP -LocalPort {port} "
            f"-Action Allow -Profile Domain,Private -RemoteAddress {who}")


def stay_awake(want: bool):
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if want else 0x80000000)  # CONTINUOUS | SYSTEM_REQUIRED


# ------------------------------------------------------------------ the background work
_failed: dict[str, tuple[float, str]] = {}  # engine model that should stay loaded -> (when, why it did not start)
_task: asyncio.Task | None = None


def kept() -> set[str]:
    return set(settings()["keep"]) if on() else set()


async def keep_loaded():
    from . import engine, share
    if not share.running() or settings()["paused"]:
        return
    for eid in settings()["keep"]:
        t, _ = _failed.get(eid, (0, ""))
        m = engine.get(eid)
        if not m or time.time() - t < 300 or await engine._healthy(m["port"]):
            continue
        try:
            await engine.ensure(eid)
            _failed.pop(eid, None)
        except Exception as e:  # noqa: BLE001
            _failed[eid] = (time.time(), str(e).splitlines()[0][:300])
            log.warning("keeping %s loaded: %s", eid, e)


async def _loop():
    from . import share
    day = 0.0
    while True:
        try:
            s = share.settings()
            if s["enabled"] and not share.running():  # Flintbox's window gives the port back in a moment, or a program that had it ended
                await share.apply()
            stay_awake(share.running() and settings()["awake"])
            await keep_loaded()
            if midnight() != day:
                day = midnight()
                prune()
        except Exception as e:  # noqa: BLE001
            log.warning("%s", e)
        await asyncio.sleep(5)


async def startup():
    global _task
    for _ in range(20):  # another program may be looking at the lock right now
        if take_lock():
            break
        await asyncio.sleep(0.1)
    else:
        log.warning("Flintbox Serve already runs for this data folder: this one does not share models")
        return
    _task = asyncio.create_task(_loop())


async def shutdown():
    global _task
    if _task:
        _task.cancel()
        _task = None
        stay_awake(False)
    free_lock()
    close_db()


_programs: dict[str, tuple[float, list[str] | None]] = {}  # connection -> (when it was asked, its models; None: it does not run)
_asking: set[asyncio.Task] = set()
_UNKNOWN: list[str] = []  # this very list: not answered yet
PROGRAMS_TTL = 10.0


def programs(shared: set[str]) -> list[dict]:
    """The other model programs on this computer (Ollama, a PolyStrata of your own ...). They are asked in the background,
    because one that does not run takes a second to find out: "running" is None until the first answer."""
    from . import share
    port = share.settings()["port"]
    ps = [p for p in config.load()["providers"] if not p.get("engine") and share.is_local(p) and not share._is_self(p, port)]

    async def ask(p: dict):
        _programs[p["id"]] = (time.monotonic(), await share.provider_models(p))

    for p in ps:
        t, had = _programs.get(p["id"], (None, None))
        if t is None or time.monotonic() - t > PROGRAMS_TTL:
            _programs[p["id"]] = (time.monotonic(), had) if t is not None else (time.monotonic(), _UNKNOWN)
            job = asyncio.create_task(ask(p))
            _asking.add(job)
            job.add_done_callback(_asking.discard)
    out = []
    for p in ps:
        names = _programs[p["id"]][1]
        out.append({"id": p["id"], "name": p.get("name") or p["id"], "shared": p["id"] in shared,
                    "running": None if names is _UNKNOWN else names is not None,
                    "models": list(p.get("models") or []) if names is None or names is _UNKNOWN else names})
    return out


async def status() -> dict:
    from . import engine, share
    s, base = settings(), await share.status()
    now = time.time()
    engines = await engine.status()
    shared = {p["id"] for p in base["providers"] if p["shared"]}
    files = cert_files() if s["tls"] != "off" else None
    return {**base, "running": base["running"], "holder": bool(_lock_fh),
            "serve": {k: s[k] for k in DEFAULTS if k != "keys"},
            "keys": [{**public_key(k), "today": tokens_today(k["id"])} for k in s["keys"]],
            "live": [{"key": x["key"], "ip": x["ip"], "model": x["model"], "state": x["state"], "seconds": int(now - x["since"]),
                      "pieces": x["meter"].pieces} for x in list(LIVE.values())],
            "engines": [{"id": e["id"], "name": e.get("name") or e["alias"], "alias": e["alias"], "running": e["running"], "size_gb": e["size_gb"],
                         "poly": engine.is_poly(e), "listed": bool(e.get("listed", True)), "shared": engine.provider_id(e["id"]) in shared,
                         "port": e["port"], "parallel": engine.parallel(e), "keep": e["id"] in s["keep"], "ctx": e.get("ctx"),
                         "error": _failed.get(e["id"], (0, ""))[1]} for e in engines],
            "programs": programs(shared),
            "cert": cert_info(files[0]) if files else None, "host": socket.gethostname(),
            "autostart": autostart() if os.name == "nt" else None,
            "commands": {"boot": boot_command(), "firewall": firewall_command(base["port"])}}
