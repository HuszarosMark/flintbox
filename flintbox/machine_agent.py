"""Flintbox's helper on a rented GPU machine. Flintbox copies this one file there over SSH and runs it with the machine's
own Python (3.8 or newer, standard library only); it is never imported by Flintbox itself.

It makes the work there independent of the connection and of Flintbox:

  lease       who uses the machine, until when, and what happens when Flintbox no longer reports back
  supervise   runs one command detached from the SSH session; ends it at the time limit
  watch       stops the machine (when that was asked for) once nothing runs and Flintbox has been silent too long, or
              when the time limit passed long ago - so a crash of Flintbox or a lost connection does not cost a night

Everything lives in the folder of this file:

  lease.json, beat      the lease, and the last sign of life from Flintbox (the time of the file "beat")
  jobs/<name>/          state.json, alive, log.txt, metrics.jsonl of one command
  runs/<id>/            data, scripts and results of one training run
  env-<kind>/           a Python environment; on a network volume it goes to the machine's own disk instead (see env_dir)

Called as  python agent.py <command> <json arguments>. The answer is one line, "FLINTBOX:" and JSON: whatever a login
script prints before it does no harm. Secrets come on standard input, never as arguments (every user of a machine can
read those)."""
import base64
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
WIN = os.name == "nt"
MARK = "FLINTBOX:"
DATA_MARK = b"FLINTBOX-DATA\n"
ALIVE_S = 30        # a supervisor that did not touch its file for this long is gone (the machine was restarted)
OTHER_S = 180       # a lease without a sign of life for this long may be taken over by other work
HARD_S = 1800       # this long after the time limit the machine is stopped, whatever still goes on
ENV_BYTES = 22e9    # an environment with what pip keeps while it installs
TICK = float(os.environ.get("FLINTBOX_AGENT_TICK", "1"))  # tests run faster


# ------------------------------------------------------------------ small helpers
def inside(rel):
    """The path of something in ROOT; anything that would lead out of it is refused."""
    p = os.path.realpath(os.path.join(ROOT, str(rel)))
    root = os.path.realpath(ROOT)
    if p != root and not p.startswith(root + os.sep):
        raise ValueError("path outside of the work folder")
    return p


def read_json(path, default=None):
    for _ in range(3):  # Windows: a file that is just being replaced cannot be opened for a moment
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except PermissionError:
            time.sleep(0.05)
        except (OSError, ValueError):
            return default
    return default


def write_json(path, value):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f)
    for i in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (i + 1))
    os.replace(tmp, path)


def touch(path):
    with open(path, "a"):
        os.utime(path, None)


def sign(path):
    """touch, where a failure (a full disk) must not end the caller."""
    try:
        touch(path)
    except OSError:
        pass


def age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except OSError:
        return 1e9


def job_dir(name):
    if not re.match(r"^[\w\-]{1,80}$", str(name)):
        raise ValueError("bad job name")
    return inside(os.path.join("jobs", name))


def machine_env():
    """The environment of the container's first process too: providers put the machine's id and its own restricted key
    there, and an SSH session often does not get them."""
    env = {}
    try:
        with open("/proc/1/environ", "rb") as f:
            for item in f.read().split(b"\0"):
                k, eq, v = item.partition(b"=")
                if eq:
                    env[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    except OSError:
        pass
    env.update(os.environ)
    return env


def detach(argv, log):
    kw = {"creationflags": 0x08000000 | 0x00000200} if WIN else {"start_new_session": True}
    with open(log, "ab") as fh:
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT, cwd=ROOT,
                                close_fds=True, **kw)


# ------------------------------------------------------------------ stopping the machine
def stop_method(platform):
    """How this machine can stop itself so that its GPU is no longer billed, "" when it cannot."""
    env = machine_env()
    if platform == "runpod" and env.get("RUNPOD_POD_ID") and (shutil.which("runpodctl") or env.get("RUNPOD_API_KEY")):
        return "runpod"
    if platform == "vast" and env.get("CONTAINER_ID") and env.get("CONTAINER_API_KEY"):
        return "vast"
    if platform == "other" and sys.platform == "linux" and os.path.isdir("/run/systemd/system"):
        if os.geteuid() == 0 or _ok(["sudo", "-n", "true"]):
            return "shutdown"
    return ""  # Lambda and others that go on billing a machine that is shut down


def _ok(argv, env=None):
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=60, env=env).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _http(method, url, key, body):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode(), headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "flintbox-machine-agent"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return 200 <= r.status < 300
    except Exception:  # noqa: BLE001
        return False


def halt(platform):
    """Ask for the stop. Data on the machine's disk stays (RunPod: in /workspace). True when the request was accepted."""
    how, env = stop_method(platform), machine_env()
    if how == "runpod":
        pod = env["RUNPOD_POD_ID"]
        ctl = shutil.which("runpodctl")
        if ctl and (_ok([ctl, "pod", "stop", pod], env) or _ok([ctl, "stop", "pod", pod], env)):
            return True
        key = env.get("RUNPOD_API_KEY")
        return bool(key) and _http("POST", "https://rest.runpod.io/v1/pods/%s/stop" % pod, key, {})
    if how == "vast":
        cid, key = env["CONTAINER_ID"], env["CONTAINER_API_KEY"]
        cli = shutil.which("vastai")
        if cli and _ok([cli, "stop", "instance", cid], env):
            return True
        return _http("PUT", "https://console.vast.ai/api/v0/instances/%s/" % cid, key, {"state": "stopped"})
    if how == "shutdown":
        return _ok((["sudo", "-n"] if os.geteuid() else []) + ["shutdown", "-h", "now"])
    return False


# ------------------------------------------------------------------ lease and watchdog
def lease():
    ls = read_json(inside("lease.json"), {}) or {}
    ls["beat"] = time.time() - age(inside("beat"))
    return ls


def ensure_watch(ls):
    if ls.get("stop") and age(inside("watch.alive")) > ALIVE_S:
        detach([sys.executable, os.path.abspath(__file__), "watch", "{}"], inside("watch.log"))


def cmd_lease(a):
    """Take the machine for `owner`. seconds: the time limit from now (0 = keep the one that is running)."""
    now, cur = time.time(), lease()
    if cur.get("owner") and cur["owner"] != a["owner"] and now - cur["beat"] < OTHER_S:
        return {"busy": cur.get("what") or cur["owner"]}
    if cur.get("owner") != a["owner"]:  # a language model left behind by a Flintbox that is gone
        left = [n for n in running_jobs() if n not in running_jobs(services=False)]
        for n in left:
            touch(os.path.join(job_dir(n), "stop"))
        for _ in range(100):
            if not left or not set(left) & set(running_jobs()):
                break
            time.sleep(0.3)
    if cur.get("owner") != a["owner"] and running_jobs():
        return {"busy": (cur.get("what") or "other work") + " (still running on the machine)"}
    keep = not a.get("seconds") and cur.get("owner") == a["owner"]
    new = {"owner": a["owner"], "what": str(a.get("what") or "")[:200], "idle": float(a.get("idle") or 900),
           "stop": bool(a.get("stop")), "platform": a.get("platform") or "other",
           "deadline": cur.get("deadline", 0) if keep else (now + float(a["seconds"]) if a.get("seconds") else 0)}
    touch(inside("beat"))
    write_json(inside("lease.json"), new)
    ensure_watch(new)
    return {"ok": True, "left": round(new["deadline"] - now) if new["deadline"] else 0}


def beat(owner):
    cur = lease()
    if cur.get("owner") != owner:
        return False
    touch(inside("beat"))
    ensure_watch(cur)
    return True


def cmd_beat(a):
    return {"ok": beat(a["owner"])}


def cmd_release(a):
    """The work is over. now=True: stop the machine at once; otherwise the idle time runs from here."""
    cur = lease()
    if cur.get("owner") != a["owner"]:
        return {"ok": False}
    if running_jobs(services=False):  # it goes on without Flintbox, so its time limit must stay
        return {"ok": False, "running": True}
    cur.pop("beat")
    cur.update(owner="", what="", deadline=0)
    touch(inside("beat"))
    write_json(inside("lease.json"), cur)
    ensure_watch(cur)  # it ended when the machine was restarted
    return {"ok": True, "halted": halt(cur.get("platform")) if a.get("now") and cur.get("stop") else False}


def cmd_halt(a):
    """The user stops the machine by hand."""
    for name in running_jobs():
        touch(os.path.join(job_dir(name), "stop"))
    return {"halted": halt(a.get("platform") or "other")}


def running_jobs(services=True):
    out = []
    base = inside("jobs")
    for name in os.listdir(base) if os.path.isdir(base) else []:
        st = read_json(os.path.join(base, name, "state.json"), {})
        if st.get("state") == "running" and age(os.path.join(base, name, "alive")) < ALIVE_S \
                and (services or not st.get("service")):
            out.append(name)
    return out


def should_halt(ls, busy, idle_for, now):
    """Why the machine must stop now ("" when not). busy: a command that is not a service still runs."""
    if not ls.get("stop"):
        return ""
    if ls.get("deadline") and now > ls["deadline"] + HARD_S:
        return "the time limit passed"
    if not busy and idle_for > ls.get("idle", 900):
        return "nothing runs and Flintbox is silent"
    return ""


def cmd_watch(_a):
    alive, last_busy, tried = inside("watch.alive"), time.time(), 0
    if age(alive) < ALIVE_S and os.path.getsize(alive):
        return {"ok": False}  # one is enough
    with open(alive, "w") as f:
        f.write(str(os.getpid()))
    known = lease()
    while True:
        # nothing may end this loop but the lease: a full disk or an unreadable file must not cost a night of GPU time
        try:
            os.utime(alive, None)
        except OSError:
            pass
        now = time.time()
        try:
            if not os.path.exists(os.path.join(ROOT, "lease.json")):
                break
            ls = lease()
            known = ls if "stop" in ls else known  # unreadable just now: the last one counts
        except Exception:  # noqa: BLE001
            pass
        if not known.get("stop"):
            break
        try:
            busy = bool(running_jobs(services=False))
        except Exception:  # noqa: BLE001
            busy = False
        if busy:
            last_busy = now
        why = should_halt(known, busy, now - max(last_busy, known.get("beat", 0)), now)
        if why and now - tried > 60 * TICK:  # again every minute until the machine is really gone
            tried = now
            try:
                done = halt(known.get("platform"))
                print("%s stopping the machine: %s -> %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), why, done))
                sys.stdout.flush()
            except Exception:  # noqa: BLE001
                pass
        time.sleep(5 * TICK)
    try:
        os.unlink(alive)
    except OSError:
        pass
    return {"ok": True}


# ------------------------------------------------------------------ commands that outlive the connection
def cmd_start(a, env):
    d = job_dir(a["name"])
    if os.path.exists(os.path.join(d, "state.json")):
        return {"new": False, **read_json(os.path.join(d, "state.json"), {})}  # asked twice after a lost answer
    os.makedirs(d, exist_ok=True)
    port = 0
    if a.get("port"):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    argv = [str(x).replace("{port}", str(port)) for x in a["argv"]]
    fd = os.open(os.path.join(d, "env.json"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(env or {}, f)
    st = {"state": "running", "argv": argv, "cwd": inside(a.get("cwd") or "."), "service": bool(a.get("service")),
          "port": port, "started": time.time(), "grace": float(a.get("grace") or 10)}
    touch(os.path.join(d, "alive"))
    write_json(os.path.join(d, "state.json"), st)
    detach([sys.executable, os.path.abspath(__file__), "supervise", json.dumps({"name": a["name"]})],
           os.path.join(d, "supervisor.txt"))
    return {"new": True, **st}


def end_tree(p, wait=15):
    if p.poll() is not None:
        return
    if WIN:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        p.wait()
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except OSError:
            pass
        try:
            p.wait(wait)
            break
        except subprocess.TimeoutExpired:
            pass


def why_stop(st, ls, stop_asked, now):
    """The state a running command must end in now, "" when it goes on."""
    if stop_asked:
        return "stopped"
    if ls.get("deadline") and now > ls["deadline"]:
        return "limit"
    if st.get("service") and now - ls.get("beat", 0) > ls.get("idle", 900):  # nobody uses the language model any more
        return "unused"
    return ""


def cmd_supervise(a):
    d = job_dir(a["name"])
    sf, alive = os.path.join(d, "state.json"), os.path.join(d, "alive")
    st = read_json(sf)
    envf = os.path.join(d, "env.json")
    env = {**os.environ, **(read_json(envf, {}) or {}), "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    os.unlink(envf)  # the secrets were on the disk for a moment only
    end, p = "", None
    with open(os.path.join(d, "log.txt"), "ab") as log:
        try:
            kw = {"creationflags": 0x08000000} if WIN else {"start_new_session": True}
            p = subprocess.Popen(st["argv"], cwd=st["cwd"], env=env, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, **kw)
        except OSError as e:
            log.write(("ERROR: %s\n" % e).encode())
        ls = lease()
        while p is not None and p.poll() is None:
            sign(alive)
            try:
                new = lease()
                ls = new if "stop" in new else ls  # unreadable just now: the last one counts, with its time limit
            except Exception:  # noqa: BLE001
                pass
            end = why_stop(st, ls, os.path.exists(os.path.join(d, "stop")), time.time())
            if end:
                # a training that sees this file saves a checkpoint and ends by itself: nothing paid for is lost
                sign(os.path.join(d, "finish"))
                until = time.time() + (0 if st.get("service") else st["grace"])
                while p.poll() is None and time.time() < until:
                    sign(alive)
                    time.sleep(0.2)
                end_tree(p)
                break
            time.sleep(TICK)
    rc = p.returncode if p is not None else 127
    st.update(state=end or ("done" if rc == 0 else "failed"), rc=rc, ended=time.time())
    write_json(sf, st)
    return {"ok": True}


def chunk(path, at, rest=False, most=400000):
    try:
        with open(path, "rb") as f:
            f.seek(at)
            b = f.read(most)
    except OSError:
        return "", at
    cut = b.rfind(b"\n") + 1  # whole lines only (a line longer than a block passes in pieces)
    if not rest and (cut or len(b) < most):
        b = b[:cut]
    return base64.b64encode(b).decode(), at + len(b)


def newest_checkpoint(out):
    best = 0
    d = os.path.join(out, "checkpoints")
    for n in os.listdir(d) if os.path.isdir(d) else []:
        m = re.match(r"^checkpoint-(\d+)$", n)
        if m and os.path.exists(os.path.join(d, n, "trainer_state.json")):
            best = max(best, int(m.group(1)))
    return best


def cmd_status(a):
    """What a command does, with the new part of its log and metrics. Also a sign of life for the lease."""
    if a.get("owner"):
        beat(a["owner"])
    d = job_dir(a["name"])
    st = read_json(os.path.join(d, "state.json"))
    if st is None:
        return {"state": "missing"}
    if st["state"] == "running" and age(os.path.join(d, "alive")) > ALIVE_S:
        st["state"] = "lost"  # the machine was restarted in between
    out = {k: st.get(k) for k in ("state", "rc", "port", "started", "ended")}
    over = st["state"] != "running"
    out["log"], out["log_at"] = chunk(os.path.join(d, "log.txt"), int(a.get("log_at") or 0), over)
    out["metrics"], out["metrics_at"] = chunk(os.path.join(d, "metrics.jsonl"), int(a.get("metrics_at") or 0), over)
    out["checkpoint"] = newest_checkpoint(inside(a["out"])) if a.get("out") else 0
    if over and a.get("out"):  # train_script.py: the training is complete and saved, only what comes after it is not
        out["trained"] = read_json(os.path.join(inside(a["out"]), "trained.json"))
    dl = lease().get("deadline") or 0
    out["left"] = round(dl - time.time()) if dl else 0
    return out


def cmd_stop(a):
    d = job_dir(a["name"])
    if os.path.isdir(d):
        touch(os.path.join(d, "stop"))
    return {"ok": True}


# ------------------------------------------------------------------ files
def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cmd_files(a):
    """The regular files below `path` (no links), with size and, when asked, checksum."""
    base, skip, out = inside(a["path"]), set(a.get("skip") or []), []
    for d, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if x not in skip]
        for n in files:
            p = os.path.join(d, n)
            if os.path.islink(p) or not os.path.isfile(p) or n.endswith(".part"):
                continue
            rec = {"path": os.path.relpath(p, base).replace(os.sep, "/"), "size": os.path.getsize(p)}
            if a.get("hash"):
                rec["sha256"] = sha256(p)
            out.append(rec)
    return {"files": sorted(out, key=lambda r: r["path"])}


def cmd_have(a):
    """How much of a file is here already: {"done": True}, or the size of the part to go on from."""
    p = inside(a["path"])
    if os.path.isfile(p) and os.path.getsize(p) == a["size"] and sha256(p) == a["sha256"]:
        return {"done": True}
    part = p + ".part"
    n = os.path.getsize(part) if os.path.isfile(part) else 0
    if n > a["size"]:
        os.unlink(part)
        n = 0
    return {"done": False, "at": n}


def cmd_recv(a):
    """Standard input -> the file, from byte `at` on. A cut-off transfer leaves the .part for the next try."""
    p = inside(a["path"])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    part = p + ".part"
    with open(part, "r+b" if os.path.exists(part) else "w+b") as f:
        f.seek(a["at"])
        f.truncate()
        shutil.copyfileobj(sys.stdin.buffer, f, 1 << 20)
    if os.path.getsize(part) < a["size"]:
        return {"done": False}
    if sha256(part) != a["sha256"]:
        os.unlink(part)
        return {"done": False, "bad": True}
    os.replace(part, p)
    return {"done": True}


def cmd_send(a):
    with open(inside(a["path"]), "rb") as f:
        f.seek(a["at"])
        sys.stdout.buffer.write(DATA_MARK)
        shutil.copyfileobj(f, sys.stdout.buffer, 1 << 20)
    sys.stdout.buffer.flush()


def cmd_delete(a):
    p = inside(a["path"])
    if p == os.path.realpath(ROOT):
        raise ValueError("not the work folder itself")
    if os.path.isdir(p):
        shutil.rmtree(p, ignore_errors=True)
    elif os.path.exists(p):
        os.unlink(p)
    return {"ok": not os.path.exists(p)}


def cmd_wipe(_a):
    """Everything Flintbox left on the machine, except this file and the lease."""
    if running_jobs():
        return {"busy": "work is still running on the machine"}
    for n in os.listdir(ROOT):
        if n in ("jobs", "runs", "hf") or n.startswith("env-"):
            shutil.rmtree(os.path.join(ROOT, n), ignore_errors=True)
    shutil.rmtree(fast_dir(), ignore_errors=True)
    return {"ok": True}


# ------------------------------------------------------------------ the machine and its Python environments
def network_disk(path, mounts="/proc/mounts"):
    """Is this folder on a network volume (RunPod's /workspace)? An environment has tens of thousands of small files, and such
    a volume takes about ten in a second: more than an hour, paid for, against three minutes on the machine's own disk."""
    path, best, kind = os.path.realpath(path), "", ""
    try:
        with open(mounts, encoding="utf-8", errors="replace") as f:
            for ln in f:
                at, fs = (ln.split() + ["", "", ""])[1:3]
                if len(at) >= len(best) and (path + "/").startswith(at.rstrip("/") + "/"):
                    best, kind = at, fs
    except OSError:
        return False
    return kind.startswith(("fuse", "nfs", "cifs", "smb", "ceph", "lustre", "9p", "glusterfs", "beegfs"))


def fast_dir():
    """The machine's own disk. A stop empties it at some providers; then the environment is made again."""
    name = hashlib.sha256(os.path.realpath(ROOT).encode("utf-8")).hexdigest()[:10]
    return os.path.join(os.path.expanduser("~"), ".flintbox-env", name)


def env_dir(kind):
    """Where an environment is, or where a new one goes."""
    here, fast = inside("env-" + kind), os.path.join(fast_dir(), "env-" + kind)
    if os.path.isdir(fast):
        return fast
    if os.path.isdir(here) and os.path.exists(inside("env-%s.json" % kind)):
        return here
    try:
        home = os.path.expanduser("~")
        if network_disk(ROOT) and not network_disk(home) and shutil.disk_usage(home).free > ENV_BYTES:
            return fast
    except OSError:
        pass
    return here


def env_python(kind):
    return os.path.join(env_dir(kind), "Scripts" if WIN else "bin", "python.exe" if WIN else "python")


def cmd_info(a):
    gpus = []
    try:
        r = subprocess.run([shutil.which("nvidia-smi") or "nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
        for ln in r.stdout.decode("utf-8", "replace").strip().splitlines():
            name, mem, used = [x.strip() for x in ln.split(",")]
            gpus.append({"name": name, "vram_gb": round(int(mem) / 1024.0, 1), "used_gb": round(int(used) / 1024.0, 1)})
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    cur = lease()
    fresh = cur.get("owner") and time.time() - cur["beat"] < OTHER_S
    return {"root": ROOT.replace(os.sep, "/"), "python": sys.version.split()[0], "system": sys.platform, "gpus": gpus,
            "free_gb": round(shutil.disk_usage(ROOT).free / 1e9, 1), "stop_method": stop_method(a.get("platform") or "other"),
            "busy": cur.get("what") if fresh else "", "running": running_jobs()}


def cmd_env(a):
    """Is an environment ready for exactly this specification?"""
    m = read_json(inside("env-%s.json" % a["kind"]), {})
    return {"ready": m.get("spec") == a["spec"] and os.path.exists(env_python(a["kind"])), "python": env_python(a["kind"]),
            "bin": os.path.dirname(env_python(a["kind"])), "python_here": sys.executable,
            "agent": os.path.abspath(__file__)}


def run(argv):
    print("$ " + " ".join(argv))
    sys.stdout.flush()
    return subprocess.run(argv, stdin=subprocess.DEVNULL).returncode


def make_venv(folder, system):
    opts = ["--system-site-packages"] if system else []
    if run([sys.executable, "-m", "venv"] + opts + [folder]) == 0:
        return True
    shutil.rmtree(folder, ignore_errors=True)
    if shutil.which("apt-get") and (os.geteuid() == 0 or _ok(["sudo", "-n", "true"])):  # Ubuntu keeps venv in a package
        sudo = ["sudo", "-n"] if os.geteuid() else []
        run(sudo + ["apt-get", "update", "-qq"])
        run(sudo + ["apt-get", "install", "-y", "-qq", "python3-venv", "python3-pip"])
        if run([sys.executable, "-m", "venv"] + opts + [folder]) == 0:
            return True
        shutil.rmtree(folder, ignore_errors=True)
    run([sys.executable, "-m", "pip", "install", "--user", "-q", "virtualenv"])
    return run([sys.executable, "-m", "virtualenv", "-q"] + opts + [folder]) == 0


TORCH_OK = "import sys,torch;sys.exit(0 if torch.cuda.is_available() and torch.zeros(1).cuda().sum().item()==0 else 1)"


def cmd_setup(a):
    """Create an environment (run through `start`: it takes minutes). spec: {torch_index, packages, own}. Unless own is
    set, a PyTorch that comes with the machine and works with its GPU is used: it fits the driver and saves the time."""
    kind, spec = a["kind"], a["spec"]
    folder, made = env_dir(kind), inside("env-%s.json" % kind)
    if os.path.exists(made):
        os.unlink(made)  # it counts again when this setup is through
    system = not spec.get("own") and _ok([sys.executable, "-c", TORCH_OK])
    if os.path.isdir(folder):
        shutil.rmtree(folder)  # left half-finished, or made for an older Flintbox
        folder = env_dir(kind)
    os.makedirs(os.path.dirname(folder), exist_ok=True)
    if not make_venv(folder, system):
        print("ERROR: no Python environment could be created on this machine")
        sys.exit(1)
    py = env_python(kind)
    if spec.get("torch_index") and not system and run([py, "-m", "pip", "install", "torch", "--index-url", spec["torch_index"]]):
        sys.exit(1)
    if spec["packages"] and run([py, "-m", "pip", "install"] + list(spec["packages"])):
        sys.exit(1)
    write_json(made, {"spec": spec, "made": time.time()})
    print("environment ready")
    return {"ok": True}


# ------------------------------------------------------------------
def main(argv):
    cmd, a = argv[1], json.loads(argv[2]) if len(argv) > 2 else {}
    fn = globals().get("cmd_" + cmd)
    if fn is None:
        raise ValueError("unknown command")
    if cmd == "start":
        raw = sys.stdin.buffer.read()
        res = fn(a, json.loads(raw.decode("utf-8")) if raw.strip() else {})
    else:
        res = fn(a)
    if res is not None:
        sys.stdout.write("\n" + MARK + json.dumps(res) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main(sys.argv)
    except Exception as e:  # noqa: BLE001
        sys.stdout.write("\n" + MARK + json.dumps({"error": "%s: %s" % (type(e).__name__, e)}) + "\n")
        sys.stdout.flush()
        sys.exit(1)
