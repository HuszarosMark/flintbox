"""Rented GPU machines (RunPod, Vast.ai, Lambda, any Linux server with an NVIDIA GPU and SSH): the list of them, the SSH
key, and a connection that survives interruptions. What runs on them is in rented.py; the helper there in
machine_agent.py.

Only the computer's own OpenSSH client is used. The rules every connection follows:

  - Flintbox's own key pair, made for this and used for nothing else; no passwords, no agent, no X11 forwarding
  - the user's SSH configuration is not read, so nothing in it can redirect a connection or weaken it
  - the machine's identity (host key) is shown once, confirmed by the user and pinned; a different one is refused
  - everything that is not a constant is quoted for the remote shell; secrets go over standard input
  - the machine is not trusted: names of files it offers are checked, and only harmless kinds are taken (see fetch)
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import getpass
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath

from . import audit, config, policy
from .config import DATA_DIR, IS_WIN

DIR = DATA_DIR / "machines"
KEY = DIR / "id_ed25519"
LIST = DIR / "machines.json"
AGENT = Path(__file__).parent / "machine_agent.py"
MARK, DATA_MARK = "FLINTBOX:", b"FLINTBOX-DATA\n"
_NOWIN = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}

# stops: how a machine can stop itself when Flintbox is gone (machine_agent.stop_method); billed: what to know about it
PLATFORMS = {
    "runpod": {"label": "RunPod", "user": "root", "stops": True, "key_at": "https://console.runpod.io/user/settings",
               "hint": "Use “SSH over exposed TCP” from the pod's Connect tab (the ssh.runpod.io address cannot copy files). "
                       "Give the pod a volume: only /workspace outlives a stop.",
               "billed": "A stopped pod still costs a little for its volume: delete it on RunPod when you no longer need it."},
    "vast": {"label": "Vast.ai", "user": "root", "stops": True, "key_at": "https://cloud.vast.ai/manage-keys/",
             "hint": "Use the direct SSH address of the instance. Choose hosts marked as secure cloud for private data.",
             "billed": "A stopped instance still costs its storage: destroy it on Vast.ai when you no longer need it."},
    "lambda": {"label": "Lambda", "user": "ubuntu", "stops": False, "key_at": "https://cloud.lambda.ai/ssh-keys",
               "hint": "The user name is ubuntu.",
               "billed": "Lambda bills until you terminate the instance on its page, even when it is shut down. Flintbox cannot "
                         "do that for you: it only ends the work at the time limit."},
    "other": {"label": "Other (Linux with SSH)", "user": "root", "stops": True, "key_at": "",
              "hint": "Any Linux machine with an NVIDIA driver, Python 3.8 or newer and SSH.",
              "billed": "Flintbox can shut the machine down. Whether that ends the bill depends on the provider: check it."},
}


class Unreachable(RuntimeError):
    """No connection now: worth another try."""


class Refused(RuntimeError):
    """The machine answered, but trying again changes nothing (other identity, key not accepted)."""


# ------------------------------------------------------------------ the list
def _read() -> list[dict]:
    try:
        v = json.loads(LIST.read_text(encoding="utf-8"))
        return v if isinstance(v, list) else []
    except (OSError, ValueError):
        return []


def _write(ms: list[dict]):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = LIST.with_name(f"machines.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(ms, indent=2), encoding="utf-8")
    for i in range(20):
        try:
            tmp.replace(LIST)
            return
        except PermissionError:  # another Flintbox program reads it right now
            time.sleep(0.05 * (i + 1))
    tmp.replace(LIST)


def allowed():
    if not policy.machines_allowed():
        raise RuntimeError("Your organization does not allow rented machines")


def all_machines() -> list[dict]:
    return _read()


def get(mid: str) -> dict:
    m = next((m for m in _read() if m["id"] == mid), None)
    if m is None:
        raise RuntimeError("This rented machine is no longer in the list")
    return m


def parse_command(text: str) -> dict:
    """The address out of the command a provider shows: ssh root@1.2.3.4 -p 22022 -i ~/.ssh/id_ed25519"""
    try:
        words = shlex.split(text.strip(), posix=True)
    except ValueError:
        words = text.split()
    if words and words[0] == "ssh":
        words = words[1:]
    out: dict = {}
    i = 0
    while i < len(words):
        w = words[i]
        if w in ("-p", "-l") and i + 1 < len(words):
            out["port" if w == "-p" else "user"] = words[i + 1]
            i += 1
        elif re.match(r"^-p\d+$", w):
            out["port"] = w[2:]
        elif w in ("-i", "-o", "-L", "-R", "-D", "-J", "-F") and i + 1 < len(words):
            i += 1
        elif not w.startswith("-") and "host" not in out:
            w = w.removeprefix("ssh://")
            user, at, host = w.rpartition("@")
            if at:
                out["user"] = user
            m = re.match(r"^([^:\[\]]+):(\d+)$", host)
            out["host"] = m.group(1) if m else host
            if m:
                out["port"] = m.group(2)
        i += 1
    return out


def _num(v, lo: float, hi: float, default: float) -> float:
    try:
        f = float(v if v not in (None, "") else default)
    except (TypeError, ValueError):
        raise RuntimeError("Not a number: " + str(v)[:40]) from None
    if not lo <= f <= hi:
        raise RuntimeError(f"{f:g} is not between {lo:g} and {hi:g}")
    return f


def validate(m: dict) -> dict:
    p = m.get("platform") if m.get("platform") in PLATFORMS else "other"
    if m.get("command"):
        m = {**m, **parse_command(str(m["command"]))}
    host, user = str(m.get("host") or "").strip(), str(m.get("user") or PLATFORMS[p]["user"]).strip()
    # no option, space, quote or % can get into the ssh command line this way
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?|[0-9A-Fa-f:]{2,45}", host):
        raise RuntimeError("Enter the machine's address (a host name or an IP address)")
    if host.lower() == "ssh.runpod.io":
        raise RuntimeError("ssh.runpod.io cannot copy files. On the pod's Connect tab, use “SSH over exposed TCP”")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.\-]{0,63}", user):
        raise RuntimeError("This is not a valid user name")
    work = str(m.get("workdir") or "").strip()
    if work and (not re.fullmatch(r"/[A-Za-z0-9_./\-]{1,200}", work) or ".." in work or not work.strip("/")):
        raise RuntimeError("The work folder must be a full path such as /workspace/flintbox (letters, digits, - _ . /)")
    return {"name": (str(m.get("name") or "").strip() or PLATFORMS[p]["label"])[:60], "platform": p, "host": host,
            "port": int(_num(m.get("port"), 1, 65535, 22)), "user": user, "workdir": work.rstrip("/"),
            "price_hour": round(_num(m.get("price_hour"), 0, 10000, 0), 3),
            "max_hours": round(_num(m.get("max_hours"), 0.1, 720, 8), 2),  # never without a limit
            "idle_minutes": int(_num(m.get("idle_minutes"), 5, 1440, 15)),
            "stop": bool(m.get("stop", True)), "hf_token": bool(m.get("hf_token"))}


def save(m: dict) -> dict:
    """Add or change a machine. A new address needs its identity confirmed again (host_keys from `scan`)."""
    allowed()
    with config._alone("machines.lock"):  # reading and writing belong together: Model Builder and Data Prep share the list
        new, old = _save(m)
    audit.log("rented_machine", action="changed" if old else "added", machine=new["name"], host=new["host"],
              identity=[fingerprint(k) for k in new["host_keys"]])
    return new


def _save(m: dict) -> tuple[dict, dict | None]:
    new, ms = validate(m), _read()
    old = next((x for x in ms if x["id"] == m.get("id")), None)
    if old:
        new = {**old, **new}
        if (old["host"], old["port"]) != (new["host"], new["port"]):
            new["host_keys"] = []
            new.pop("seen", None)
    else:
        new.update(id=uuid.uuid4().hex[:10], host_keys=[])
    if m.get("host_keys"):
        new["host_keys"] = _check_keys(m["host_keys"])
    _write([new if x["id"] == new["id"] else x for x in ms] if old else [*ms, new])
    return new, old


def remember(mid: str, **kw):
    with config._alone("machines.lock"):
        _write([{**x, **kw} if x["id"] == mid else x for x in _read()])


def delete(mid: str):
    m = get(mid)
    with config._alone("machines.lock"):
        _write([x for x in _read() if x["id"] != mid])
    audit.log("rented_machine", action="removed", machine=m["name"], host=m["host"])


def public(m: dict) -> dict:
    return {**m, "fingerprints": [fingerprint(k) for k in m.get("host_keys") or []], "host_keys": None,
            "trusted": bool(m.get("host_keys"))}


# ------------------------------------------------------------------ keys
def _tool(name: str) -> str:
    """Windows' own OpenSSH first: the one of Git for Windows reads paths differently."""
    own = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / f"{name}.exe"
    exe = str(own) if IS_WIN and own.exists() else shutil.which(name)
    if not exe:
        raise RuntimeError("The OpenSSH client was not found. In Windows: Settings › System › Optional features › Add › OpenSSH Client")
    return exe


def public_key() -> str:
    """Flintbox's public key for rented machines; the pair is made on first use. The private part never leaves here."""
    pub = KEY.with_name(KEY.name + ".pub")
    if not KEY.exists() or not pub.exists():
        DIR.mkdir(parents=True, exist_ok=True)
        KEY.unlink(missing_ok=True)
        r = subprocess.run([_tool("ssh-keygen"), "-q", "-t", "ed25519", "-N", "", "-C", "flintbox-rented-machines", "-f", str(KEY)],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=60, **_NOWIN)
        if r.returncode or not KEY.exists():
            raise RuntimeError("The SSH key could not be made: " + r.stderr.decode(errors="replace")[-300:])
        if IS_WIN:  # only this user (and Windows itself) may read it; OpenSSH refuses keys that others can read
            subprocess.run(["icacls", str(KEY), "/inheritance:r", "/grant:r", f"{getpass.getuser()}:F", "/grant:r", "*S-1-5-18:F"],
                           capture_output=True, timeout=30, **_NOWIN)
            try:
                KEY.read_bytes()
            except OSError:  # an account name Windows could not resolve: back to the folder's own permissions
                subprocess.run(["icacls", str(KEY), "/reset"], capture_output=True, timeout=30, **_NOWIN)
        else:
            KEY.chmod(0o600)
    return pub.read_text(encoding="utf-8").strip()


_KEYTYPES = ("ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "ssh-rsa")


def _check_keys(keys) -> list[str]:
    out = []
    for k in keys:
        t, _, b = str(k).strip().partition(" ")
        if t not in _KEYTYPES or not re.fullmatch(r"[A-Za-z0-9+/=]{40,4000}", b):
            raise RuntimeError("This is not a machine identity")
        out.append(f"{t} {b}")
    return out


def fingerprint(key: str) -> str:
    """As ssh and the providers show it: SHA256:…"""
    t, _, b = key.partition(" ")
    return f"{t} SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(b)).digest()).decode().rstrip("=")


def _keys_of(lines: str) -> list[str]:
    parts = [ln.split() for ln in lines.splitlines() if not ln.startswith("#")]
    return [f"{p[1]} {p[2]}" for p in parts if len(p) >= 3 and p[1] in _KEYTYPES]


def _first_contact(v: dict) -> str:
    """The identity as the ssh client itself notes it, without a login. Windows' ssh-keyscan has no key exchange in common with
    servers from OpenSSH 9 on, while its ssh has one."""
    with tempfile.TemporaryDirectory() as d:
        seen = Path(d) / "seen"
        opts = {"BatchMode": "yes", "PreferredAuthentications": "none", "IdentityAgent": "none", "IdentitiesOnly": "yes",
                "StrictHostKeyChecking": "accept-new", "HashKnownHosts": "no", "HostKeyAlias": "machine", "CheckHostIP": "no",
                "UserKnownHostsFile": '"' + seen.as_posix() + '"', "GlobalKnownHostsFile": "none", "UpdateHostKeys": "no",
                "ForwardAgent": "no", "PermitLocalCommand": "no", "ConnectTimeout": "15"}
        subprocess.run([_tool("ssh"), "-F", "none", "-T", "-p", str(v["port"]), "-l", v["user"], *(x for k, o in opts.items() for x in ("-o", f"{k}={o}")),
                        v["host"], "exit"], stdin=subprocess.DEVNULL, capture_output=True, timeout=60, **_NOWIN)
        return seen.read_text(encoding="utf-8", errors="replace") if seen.exists() else ""


def scan(m: dict) -> dict:
    """The identity the machine shows now. It is only pinned when the user confirms it (save with host_keys)."""
    allowed()
    v = validate(m)
    try:
        r = subprocess.run([_tool("ssh-keyscan"), "-T", "15", "-p", str(v["port"]), "-t", "ed25519,ecdsa,rsa", v["host"]],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=60, **_NOWIN)
        keys = _keys_of(r.stdout.decode(errors="replace")) or _keys_of(_first_contact(v))
    except subprocess.TimeoutExpired:
        raise RuntimeError("The machine does not answer") from None
    if not keys:
        raise RuntimeError(f"No SSH server answers at {v['host']}, port {v['port']}. Is the machine running, and is this its address now?")
    keys.sort(key=lambda k: _KEYTYPES.index(k.split()[0]))
    return {**{k: v[k] for k in ("host", "port", "user")}, "host_keys": _check_keys(keys),
            "fingerprints": [fingerprint(k) for k in keys]}


# ------------------------------------------------------------------ one connection
def _explain(err: str) -> Exception:
    e = err.strip()
    if "HOST IDENTIFICATION HAS CHANGED" in e or "Host key verification failed" in e or "host key is known" in e:
        return Refused("The machine has another identity than the one you confirmed. After a new rental or a restart that can be "
                       "normal: check the machine again and compare the fingerprint. Otherwise somebody else may be answering.")
    if "Permission denied" in e:
        return Refused("The machine does not accept Flintbox's key. Add the public key at the provider (or to "
                       "~/.ssh/authorized_keys on the machine), and check the user name.")
    if "UNPROTECTED PRIVATE KEY" in e or "bad permissions" in e:
        return Refused("Other users of this computer can read Flintbox's SSH key, so it is not used: " + str(KEY))
    lines = [x for x in e.splitlines() if x.strip()]
    return Unreachable("No connection to the machine" + (f" ({lines[-1][:200]})" if lines else ""))


class SSH:
    """Runs a command on the machine. Tests put another class with the same methods in its place."""

    def __init__(self, m: dict):
        if not m.get("host_keys"):
            raise Refused("Check this machine first and confirm its identity")
        self.m = m
        self.alias = f"flintbox-{m['id']}"
        self.hosts = DIR / f"known-{m['id']}"
        text = "".join(f"{self.alias} {k}\n" for k in m["host_keys"])
        if not self.hosts.exists() or self.hosts.read_text(encoding="utf-8") != text:
            DIR.mkdir(parents=True, exist_ok=True)
            self.hosts.write_text(text, encoding="utf-8", newline="\n")

    def argv(self, forward: str = "") -> list[str]:
        q = lambda p: '"' + str(p).replace("\\", "/") + '"'  # noqa: E731 - ssh splits option values at spaces
        opts = {"BatchMode": "yes", "IdentitiesOnly": "yes", "IdentityAgent": "none", "PreferredAuthentications": "publickey",
                "PasswordAuthentication": "no", "KbdInteractiveAuthentication": "no",
                "StrictHostKeyChecking": "yes", "UserKnownHostsFile": q(self.hosts), "GlobalKnownHostsFile": "none",
                "HostKeyAlias": self.alias, "UpdateHostKeys": "no", "CheckHostIP": "no",
                "ForwardAgent": "no", "ForwardX11": "no", "PermitLocalCommand": "no",
                "ConnectTimeout": "20", "ServerAliveInterval": "15", "ServerAliveCountMax": "4"}
        opts |= {"ExitOnForwardFailure": "yes"} if forward else {"ClearAllForwardings": "yes"}
        a = [_tool("ssh"), "-F", "none", "-T", "-i", str(KEY), "-p", str(self.m["port"]), "-l", self.m["user"]]
        for k, v in opts.items():
            a += ["-o", f"{k}={v}"]
        return a + (["-N", "-L", forward] if forward else []) + [self.m["host"]]

    async def spawn(self, command: str):
        return await asyncio.create_subprocess_exec(*self.argv(), command, stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                    limit=1 << 22, **_NOWIN)

    async def tunnel(self, local: int, remote: int):
        return await asyncio.create_subprocess_exec(*self.argv(f"127.0.0.1:{local}:127.0.0.1:{remote}"),
                                                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.DEVNULL, **_NOWIN)


TRANSPORT = SSH


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def port_free(port: int) -> bool:
    try:
        with socket.socket() as s:
            s.bind(("127.0.0.1", port))
            return True
    except OSError:
        return False


# what a training run may bring home: weights that cannot carry code, their descriptions and the tokenizer. Pickled files
# (.bin, .pt) and Python files would run code of the rented machine here.
SAFE = {".safetensors", ".json", ".txt", ".model", ".jinja", ".md", ".jsonl", ".tiktoken", ".gguf"}
# a checkpoint also holds pickled states (optimizer, scheduler): they are only kept to be sent to a rented machine again
CHECKPOINT = SAFE | {".pt", ".pth", ".bin"}


def safe_name(rel: str, kinds: set[str] = SAFE) -> bool:
    p = PurePosixPath(rel)
    return (bool(rel) and len(rel) < 240 and not p.is_absolute() and p.suffix.lower() in kinds
            and all(re.fullmatch(r"[\w][\w.\- ]*", x) and not x.endswith((".", " ")) and ".." not in x
                    and not re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", x) for x in p.parts))


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


class Link:
    """The machine as Flintbox uses it: helper commands, files, and patience when the connection breaks."""

    def __init__(self, m: dict, say=lambda text: None):
        self.m, self.say = m, say
        self.ssh = TRANSPORT(m)
        self.root = self.python = ""

    # ---- commands
    async def _run(self, command: str, stdin: bytes = b"", timeout: float = 120) -> bytes:
        p = await self.ssh.spawn(command)
        try:
            out, err = await asyncio.wait_for(p.communicate(stdin), timeout)
        except asyncio.TimeoutError:
            raise Unreachable("The machine did not answer in time") from None
        finally:
            _end(p)
        if p.returncode == 255 and MARK.encode() not in out:
            raise _explain(err.decode(errors="replace"))
        return out

    async def install(self):
        """Put the helper on the machine and find out where the work goes: the volume that outlives a stop, when there is
        one."""
        work = self.m.get("workdir") or ""
        script = (f"set -e; umask 077; W={shlex.quote(work)}; "
                  'if [ -z "$W" ]; then if [ -d /workspace ] && [ -w /workspace ]; then W=/workspace/flintbox; else W="$HOME/flintbox-work"; fi; fi; '
                  'P=$(command -v python3 || command -v python) || { echo "' + MARK + '{\\"error\\": \\"no Python on the machine\\"}"; exit 1; }; '
                  'mkdir -p "$W"; cat > "$W/agent.new"; mv -f "$W/agent.new" "$W/agent.py"; '
                  'echo "' + MARK + '{\\"root\\": \\"$W\\", \\"python\\": \\"$P\\"}"')
        r = self._answer(await self._run("sh -c " + shlex.quote(script), AGENT.read_bytes()))
        self.root, self.python = r["root"], r["python"]

    @staticmethod
    def _answer(out: bytes) -> dict:
        line = next((x for x in reversed(out.decode("utf-8", "replace").splitlines()) if x.startswith(MARK)), "")
        if not line:
            raise Unreachable("The machine gave no answer")  # cut off in the middle
        try:
            r = json.loads(line[len(MARK):])
        except ValueError:
            raise Unreachable("The machine's answer was cut off") from None
        if r.get("error"):
            raise RuntimeError(f"The rented machine reports: {str(r['error'])[:500]}")
        return r

    def command(self, cmd: str, args: dict) -> str:
        return " ".join(shlex.quote(x) for x in (self.python, f"{self.root}/agent.py", cmd, json.dumps(args)))

    async def call(self, cmd: str, args: dict | None = None, stdin: bytes = b"", timeout: float = 120) -> dict:
        if not self.root:
            await self.install()
        return self._answer(await self._run(self.command(cmd, args or {}), stdin, timeout))

    async def steady(self, make, patience: float = 1800, alive=lambda: True):
        """Await make() and try again while the machine cannot be reached, for `patience` seconds."""
        wait, since = 2.0, None
        while True:
            try:
                r = await make()
                if since:
                    self.say("connected again")
                return r
            except Unreachable as e:
                now = time.monotonic()
                if since is None:
                    since = now
                    self.say(f"{e} – trying again; what runs on the machine goes on")
                if now - since > patience or not alive():
                    raise
                await asyncio.sleep(wait)
                wait = min(60.0, wait * 1.7)

    # ---- files: both ways they go on where a broken connection left them, and count only with the right checksum
    async def put(self, src: Path, rel: str, progress=lambda n: None):
        size, sha = src.stat().st_size, await asyncio.to_thread(_sha, src)
        ref = {"path": rel, "size": size, "sha256": sha}

        async def once():
            have = await self.call("have", ref, timeout=900)
            if have["done"]:
                return True
            p = await self.ssh.spawn(self.command("recv", {**ref, "at": have["at"]}))
            out = asyncio.create_task(p.stdout.read())
            err = asyncio.create_task(p.stderr.read())
            sent = have["at"]
            try:
                with open(src, "rb") as f:
                    f.seek(have["at"])
                    while b := await asyncio.to_thread(f.read, 1 << 18):
                        p.stdin.write(b)
                        await asyncio.wait_for(p.stdin.drain(), 120)
                        sent += len(b)
                        progress(sent)
                p.stdin.close()
                ans = await asyncio.wait_for(out, 900)
            except (OSError, asyncio.TimeoutError):
                raise Unreachable("The connection broke during an upload") from None
            finally:
                _end(p)
                out.cancel()
                err.cancel()
            r = self._answer(ans)
            if not r["done"]:
                raise Unreachable("An upload was cut off")
            return True
        await self.steady(once)
        progress(size)

    async def get(self, rel: str, dst: Path, size: int, sha: str, progress=lambda n: None):
        if dst.is_file() and dst.stat().st_size == size and await asyncio.to_thread(_sha, dst) == sha:
            return progress(size)
        dst.parent.mkdir(parents=True, exist_ok=True)
        part = dst.with_name(dst.name + ".part")
        bad = 0

        async def once():
            nonlocal bad
            at = part.stat().st_size if part.exists() else 0
            if at > size:
                part.unlink()
                at = 0
            if at < size or not size:
                p = await self.ssh.spawn(self.command("send", {"path": rel, "at": at}))
                err = asyncio.create_task(p.stderr.read())
                try:
                    p.stdin.close()
                    try:
                        await asyncio.wait_for(p.stdout.readuntil(DATA_MARK), 120)
                    except asyncio.IncompleteReadError as e:
                        if MARK.encode() in e.partial:  # the machine answers: the file is gone. Another try would not bring it back
                            self._answer(e.partial)
                        raise
                    with open(part, "ab") as f:
                        while at < size and (b := await asyncio.wait_for(p.stdout.read(min(1 << 18, size - at)), 120)):
                            await asyncio.to_thread(f.write, b)
                            at += len(b)
                            progress(at)
                except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                    raise Unreachable("The connection broke during a download") from None
                finally:
                    _end(p)
                    err.cancel()
            if at < size:
                raise Unreachable("A download was cut off")
            if await asyncio.to_thread(_sha, part) != sha:
                part.unlink()
                bad += 1
                if bad >= 3:
                    raise RuntimeError(f"{rel} arrives damaged again and again")
                raise Unreachable("A file arrived damaged")
            part.replace(dst)
        await self.steady(once)

    async def fetch(self, rel: str, to: Path, skip=(), kinds: set[str] = SAFE, most: int = 0, progress=lambda done, total: None) -> list[str]:
        """Bring a folder home. Files of other kinds are left there (returned); most: do nothing above so many bytes."""
        r = await self.steady(lambda: self.call("files", {"path": rel, "skip": list(skip), "hash": True}, timeout=3600))
        good = [f for f in r["files"] if safe_name(str(f["path"]), kinds)]
        left = [str(f["path"]) for f in r["files"] if f not in good]
        total = sum(int(f["size"]) for f in good)
        if most and total > most:
            raise RuntimeError("too big")
        to.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(to).free
        if total > free - 2e9:
            raise RuntimeError(f"The results need {total / 1e9:.1f} GB, but only {free / 1e9:.1f} GB are free in {to}")
        done = 0
        for f in good:
            await self.get(f"{rel}/{f['path']}", to / str(f["path"]), int(f["size"]), str(f["sha256"]),
                           lambda n, d=done: progress(d + n, total))
            done += int(f["size"])
        return left

    # ---- the lease: who uses the machine, and the time limit
    async def begin(self, owner: str, what: str, seconds: float):
        """seconds: the time limit from now; 0 = the one that is running (attaching to work after a restart)."""
        r = await self.call("lease", {"owner": owner, "what": what, "seconds": seconds, "idle": self.m["idle_minutes"] * 60,
                                      "stop": self.m["stop"], "platform": self.m["platform"]})
        if r.get("busy"):
            raise RuntimeError(f"This machine is busy: {r['busy']}")
        audit.log("rented_machine", action="work started", machine=self.m["name"], host=self.m["host"], what=what)

    @contextlib.asynccontextmanager
    async def signs_of_life(self, owner: str):
        """While this runs, the machine knows that Flintbox is there."""
        async def loop():
            while True:
                await asyncio.sleep(45)
                with contextlib.suppress(RuntimeError, OSError):
                    await self.call("beat", {"owner": owner})
        t = asyncio.create_task(loop())
        try:
            yield
        finally:
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await t

    async def release(self, owner: str, now: bool) -> dict:
        """The work is over; now: stop the machine at once (when it is set to stop). halted: whether that worked; running:
        the work still goes on there, and keeps its time limit."""
        r = await self.steady(lambda: self.call("release", {"owner": owner, "now": now}), patience=300)
        audit.log("rented_machine", action="work ended", machine=self.m["name"], host=self.m["host"], stopped=r.get("halted"))
        return r


def _end(p):
    if p.returncode is None:
        with contextlib.suppress(ProcessLookupError, OSError):
            p.kill()


class Tunnel:
    """A port of this computer (only this computer) that leads to a port of the machine; opened again when it breaks."""

    def __init__(self, link: Link, remote: int):
        self.link, self.remote, self.port = link, remote, free_port()
        self.proc = self.task = None
        self.settled = False  # the port is in use by now and must stay the same

    async def __aenter__(self):
        async def loop():
            wait = 1.0
            while True:
                t0 = time.monotonic()
                self.proc = await self.link.ssh.tunnel(self.port, self.remote)
                await self.proc.wait()
                if not self.settled and time.monotonic() - t0 < 15 and not port_free(self.port):
                    self.port = free_port()  # another program took it before ssh could
                wait = 1.0 if time.monotonic() - t0 > 60 else min(30.0, wait * 1.7)
                await asyncio.sleep(wait)
        self.task = asyncio.create_task(loop())
        return self

    async def __aexit__(self, *_):
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task
        if self.proc:
            _end(self.proc)


# ------------------------------------------------------------------ what the page asks for
async def check(mid: str) -> dict:
    """Connect and say what the machine has. Starts nothing there."""
    allowed()
    m = get(mid)
    link = Link(m)
    i = await link.call("info", {"platform": m["platform"]})
    gpus = [{"name": str(g.get("name"))[:80], "vram_gb": float(g.get("vram_gb") or 0)} for g in (i.get("gpus") or [])[:16]]
    seen = {"gpus": gpus, "free_gb": i.get("free_gb"), "root": str(i.get("root"))[:300], "python": str(i.get("python"))[:20],
            "stop_method": str(i.get("stop_method") or "")[:20], "at": time.time()}
    remember(mid, seen=seen)
    return {**seen, "busy": str(i.get("busy") or "")[:200], "running": len(i.get("running") or [])}


async def halt(mid: str) -> bool:
    m = get(mid)
    r = await Link(m).call("halt", {"platform": m["platform"]}, timeout=200)
    audit.log("rented_machine", action="stopped by the user", machine=m["name"], host=m["host"], accepted=r.get("halted"))
    return bool(r.get("halted"))


async def wipe(mid: str):
    r = await Link(get(mid)).call("wipe", timeout=600)
    if r.get("busy"):
        raise RuntimeError(str(r["busy"])[:200])
