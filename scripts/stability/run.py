"""Does the finished program stay up? Runs the built Flintbox.exe with a real model on the real graphics card and treats it badly:
many conversations at once, Stop in the middle of answers, the model server or the program killed, starting and stopping again and
again, a message that is too long, and minutes of mixed work while memory, handles and answer times are watched.

    python scripts/stability/run.py --program build/dist/Flintbox --gguf MODEL.gguf --out DIR
        [--llama DIR] [--polystrata SETUP.json --extra "…"] [--ctx 8192] [--minutes 8] [--only load,stop,…]

Every run has a data folder of its own below --out; the user's conversations, settings and models are not touched, and an installed
Flintbox can stay open. It needs the graphics card, so it is not part of the tests on GitHub. Close what else uses the card."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import re
import secrets
import shutil
import socket
import statistics as st
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from live import Program, free_port  # noqa: E402

_spec = importlib.util.spec_from_file_location("speedtest_run", HERE.parent / "speedtest" / "run.py")
speed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(speed)
speed.LIMIT = 300
QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LONG = "Write a detailed story of at least 1500 words about a lighthouse keeper. Do not use any tools."
SHORT = "What is 17 times 6? Answer with the number only."


class At:
    """The event at which Stop is pressed, and when that was."""
    def __init__(self, *kinds):
        self.kinds, self.t = kinds, 0.0

    def __eq__(self, kind):
        if kind in self.kinds and not self.t:
            self.t = time.time()
            return True
        return False


class Exe(Program):
    """The built program instead of `python -m flintbox`; without its window, unless window=True."""
    folder: Path
    cuda = "0"

    def __init__(self, home: Path, exe: str = "Flintbox.exe", window: bool = False, **settings):
        self.exe, self.window = exe, window
        super().__init__(home, "core", **settings)

    def _start(self):
        self.port = free_port()
        self.log = self.home / f"program-{self.port}.out"
        user = self.home / "user"  # not the user's own Goose connections and skills
        user.mkdir(exist_ok=True)
        env = {**os.environ, "FLINTBOX_HOME": str(self.home), "FLINTBOX_API_TOKEN": self.token, "FLINTBOX_PORT": str(self.port),
               "CUDA_VISIBLE_DEVICES": self.cuda, "NO_PROXY": "*", "USERPROFILE": str(user), "APPDATA": str(user)}
        args = [str(self.folder / self.exe)] + ([] if self.window else ["--headless", "--port", str(self.port)])
        with open(self.log, "wb") as out:
            self.proc = subprocess.Popen(args, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=300, trust_env=False, headers={"x-flintbox-token": self.token})
        self.until(self._up, "the program did not start", 90)


class LocalServe(Program):
    """Flintbox Serve from the source, reachable from this computer only: the built program would open a port to the network."""
    cuda = "0"
    CODE = ("import sys; from flintbox import share; share.HOST = '127.0.0.1'; sys.argv = ['flintbox', '--app', 'serve', '--port', sys.argv[1], "
            "'--no-browser']; from flintbox.__main__ import main; main()")

    def _start(self):
        self.port = free_port()
        self.log = self.home / f"serve-{self.port}.out"
        user = self.home / "user"
        user.mkdir(exist_ok=True)
        env = {**os.environ, "FLINTBOX_HOME": str(self.home), "FLINTBOX_API_TOKEN": self.token, "CUDA_VISIBLE_DEVICES": self.cuda,
               "PYTHONIOENCODING": "utf-8", "NO_PROXY": "*", "USERPROFILE": str(user), "APPDATA": str(user)}
        with open(self.log, "wb") as out:
            self.proc = subprocess.Popen([sys.executable, "-c", self.CODE, str(self.port)], cwd=ROOT, env=env, stdout=out,
                                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=300, trust_env=False, headers={"x-flintbox-token": self.token})
        self.until(self._up, "Flintbox Serve did not start", 90)


def ps(script: str) -> list[dict]:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", f"ConvertTo-Json -Compress @({script})"], capture_output=True, text=True, creationflags=QUIET)
    return json.loads(r.stdout or "[]")


def tree(pid: int) -> dict[int, str]:
    """The processes a program has started, and theirs."""
    rows = ps("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name")
    out, new = {}, {pid}
    while new:
        new = {r["ProcessId"] for r in rows if r["ParentProcessId"] in new and r["ProcessId"] not in out and r["ProcessId"] != pid}
        out.update({r["ProcessId"]: r["Name"] for r in rows if r["ProcessId"] in new})
    return out


def size(pid: int) -> dict:
    r = ps(f"Get-Process -Id {pid} -ErrorAction SilentlyContinue | Select-Object @{{n='mb';e={{[int]($_.PrivateMemorySize64/1MB)}}}},HandleCount,"
           "@{n='threads';e={$_.Threads.Count}}")
    return r[0] if r else {}


def alive(pids) -> list[int]:
    ids = ",".join(map(str, pids))
    return [r["Id"] for r in ps(f"Get-Process -Id {ids} -ErrorAction SilentlyContinue | Select-Object Id")] if ids else []


def gpu() -> tuple[int, int, int]:
    """(memory used in MiB, load in %, temperature)"""
    r = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True, creationflags=QUIET)
    return tuple(int(x) for x in r.stdout.splitlines()[0].split(","))


def settled(seconds: float = 6) -> int:
    """Graphics memory in use once it no longer changes."""
    end, last = time.time() + seconds, gpu()[0]
    while time.time() < end:
        time.sleep(1)
        now = gpu()[0]
        if abs(now - last) < 20:
            return now
        last = now
    return last


class Run:
    def __init__(self, a):
        self.a, self.results, self.watch = a, [], speed.Watch()
        self.ws = Path(a.out) / "work"
        self.ws.mkdir(parents=True, exist_ok=True)

    def say(self, name: str, ok: bool, detail: str = ""):
        self.results.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"{'ok    ' if ok else 'FAILED'}  {name}  {detail}", flush=True)

    def open(self, name: str, **settings) -> Exe:
        home = Path(self.a.out) / f"data-{name}"
        shutil.rmtree(home, ignore_errors=True)
        settings = {"max_tokens": 1024, "engine": {"llama_dir": self.a.llama} if self.a.llama else {}, **settings}
        if self.a.polystrata:  # set up as Flintbox stores it; the file its setup wrote stays as it is
            self.model = {"id": "poly", "alias": "poly", "name": "stability", "port": free_port(), "gguf": self.a.gguf, "ctx": self.a.ctx, "extra": self.a.extra,
                          "kind": "polystrata", "strata": self.a.polystrata, "key": secrets.token_urlsafe(24), "listed": True, "loras": [], "kv": "auto", "mem": "auto"}
            settings.update(engines=[self.model], providers=[{"id": "flintbox-engine-poly", "name": "PolyStrata", "api_key": self.model["key"], "models": ["poly"],
                            "base_url": f"http://127.0.0.1:{self.model['port']}/v1", "context_length": self.a.ctx, "engine": "poly"}])
        p = Exe(home, **settings)
        if not self.a.polystrata:
            self.model = p.post("/api/engine/models", {"gguf": self.a.gguf, "name": "stability", "ctx": self.a.ctx})
        cfg = p.get("/api/config")
        cfg["active"] = {"provider": f"flintbox-engine-{self.model['id']}", "model": self.model["alias"]}
        p.call("PUT", "/api/config", cfg)
        return p

    @staticmethod
    def errors(home: Path) -> list[str]:
        """What the program itself wrote about errors."""
        log = "".join(f.read_text("utf-8", "replace") for f in home.glob("*.out"))
        return re.findall(r"^.*(?:Traceback|\bERROR\b).*$", log, re.M)

    def turn(self, p: Exe, sid: str, text: str) -> dict:
        return speed.turn(p, sid, text, self.watch, lambda: (0, 0))

    def start(self, p: Exe):
        return p.post(f"/api/engine/models/{self.model['id']}/start")

    def halt(self, p: Exe):
        return p.post(f"/api/engine/models/{self.model['id']}/stop")

    def server(self, p: Exe) -> int:
        if self.a.polystrata:  # whatever it is called: the biggest process of the family
            return max(tree(p.proc.pid), key=lambda pid: size(pid).get("mb") or 0, default=0)
        return next((pid for pid, n in tree(p.proc.pid).items() if n.lower().startswith("llama-server")), 0)

    # -------------------------------------------------------------- the checks
    def load(self):
        """Start and stop the model again and again: it answers each time, and the card gets its memory back."""
        with self.open("load") as p:
            base, bad, peaks, times = settled(), [], [], []
            for i in range(self.a.rounds):
                t = time.time()
                self.start(p)
                times.append(time.time() - t)
                r = self.turn(p, p.session(self.ws), SHORT)
                peaks.append(gpu()[0])
                if not r["done"] or r["errors"] or "102" not in r["text"]:
                    bad.append(f"round {i + 1}: {r['errors'] or r['text'][:80]!r}")
                self.halt(p)
                left = settled() - base
                if left > 250:
                    bad.append(f"round {i + 1}: {left} MiB of the card not given back")
            self.say("load and unload", not bad, f"{self.a.rounds} rounds, loaded in {st.median(times):.1f} s (longest {max(times):.1f}), "
                     f"card {base} -> {max(peaks)} MiB; {'; '.join(bad)}")

    def stop(self):
        """Stop in the middle of answers: the turn ends at once, the card is idle, the next question is answered."""
        with self.open("stop") as p:
            self.start(p)
            idle = st.mean((time.sleep(.3), gpu()[1])[1] for _ in range(10))
            slow, bad, after = {"start": [], "writing": []}, [], []
            for i in range(self.a.rounds * 2):
                sid = p.session(self.ws)
                kind, at = [("start", At("assistant_start")), ("writing", At("text", "reasoning"))][i % 2]
                ev = p.say(sid, LONG, stop_at=at, seconds=90)
                slow[kind].append(time.time() - at.t)
                time.sleep(1.5)
                after.append(st.mean((time.sleep(.3), gpu()[1])[1] for _ in range(6)))
                if not any(e["type"] == "turn_end" for e in ev):
                    bad.append(f"round {i + 1} did not end")
            r = self.turn(p, p.session(self.ws), SHORT)
            worst = {k: round(max(v), 1) for k, v in slow.items()}
            self.say("Stop in the middle of answers", not bad and "102" in r["text"] and max(worst.values()) < 5 and st.median(after) < idle + 25,
                     f"{len(after)} times, longest time until it ended: {worst}, load of the card before {idle:.0f} %, after each Stop "
                     f"{[round(x) for x in after]} %, next answer after {r['total_s']} s; {'; '.join(bad)} {r['errors'] or ''}")

    def crash(self):
        """The model server dies in the middle of an answer: the user is told, and the next message works."""
        with self.open("crash") as p:
            self.start(p)
            sid, out = p.session(self.ws), {}
            th = threading.Thread(target=lambda: out.update(self.turn(p, sid, LONG)))
            th.start()
            time.sleep(4)
            pid = self.server(p)
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, creationflags=QUIET)
            th.join(120)
            r, n = self.turn(p, sid, SHORT), self.turn(p, p.session(self.ws), SHORT)  # in the old one it may finish the story first
            self.say("the model server is killed while it answers", pid and "Send your message again" in str(out.get("errors")) and r["text"] and not r["errors"] and "102" in n["text"],
                     f"told the user: {(out.get('errors') or ['nothing'])[0][:160]!r}; next answer {r['text'][:40]!r} after {r['total_s']} s {r['errors'] or ''}")

    def power(self):
        """The program is killed: nothing of it goes on, the card is free, and the conversation is there after a new start."""
        with self.open("power") as p:
            base = settled()
            self.start(p)
            sid = p.session(self.ws)
            self.turn(p, sid, SHORT)
            th = threading.Thread(target=lambda: self._quietly(p, sid))
            th.start()
            time.sleep(4)
            family = tree(p.proc.pid)
            subprocess.run(["taskkill", "/F", "/PID", str(p.proc.pid)], capture_output=True, creationflags=QUIET)  # only it, not its children
            time.sleep(4)
            left, more = alive(family), settled() - base
            th.join(30)
            p.proc.wait(20)
            p.start()
            kept = len(p.messages(sid))
            r, n = self.turn(p, sid, SHORT), self.turn(p, p.session(self.ws), SHORT)
            self.say("the program is killed while it answers", not left and more < 250 and kept >= 2 and r["text"] and not r["errors"] and "102" in n["text"],
                     f"processes left: {[family[x] for x in left]}, card {more:+} MiB, {kept} messages kept, next answer {r['text'][:40]!r} {r['errors'] or ''}")

    def _quietly(self, p, sid):
        try:
            self.turn(p, sid, LONG)
        except Exception:  # noqa: BLE001 – the program was killed on purpose
            pass

    def long(self):
        """More text than the model can read: an answer or a clear message, and the conversation goes on."""
        with self.open("long") as p:
            self.start(p)
            sid = p.session(self.ws)
            r = self.turn(p, sid, "Summarize this in one sentence:\n" + "The pump was checked and the valve was closed again. " * (self.a.ctx // 4))
            n = self.turn(p, p.session(self.ws), SHORT)
            told = bool(r["errors"] or r["text"].strip())
            m, texts = p.session(self.ws), []
            for i in range(10):  # a conversation that outgrows the context bit by bit
                x = self.turn(p, m, f"Note {i}: " + f"pump {i} ran for {i * 7 + 3} hours without a fault. " * (self.a.ctx // 60) + " Reply with OK only.")
                texts.append(x)
            bad = [i for i, x in enumerate(texts) if not x["done"] or x["errors"] or not x["text"].strip()]
            self.say("a message longer than the context", r["done"] and told and "102" in n["text"], f"{(r['errors'] or [r['text']])[0][:200]!r}")
            self.say("a conversation that outgrows the context", not bad, f"10 messages, empty or failed: {bad} {[texts[i]['errors'] for i in bad][:2]}")

    def many(self):
        """Six conversations at the same moment."""
        with self.open("many") as p:
            self.start(p)
            ids, out = [p.session(self.ws) for _ in range(6)], {}
            th = [threading.Thread(target=lambda i=i, s=s: out.__setitem__(i, self.turn(p, s, f"What is {i + 11} times 10? Answer with the number only.")))
                  for i, s in enumerate(ids)]
            t = time.time()
            [x.start() for x in th]
            [x.join(400) for x in th]
            wrong = [i for i in range(6) if str((i + 11) * 10) not in out.get(i, {}).get("text", "")]
            self.say("six conversations at once", not wrong, f"all done after {time.time() - t:.0f} s; wrong or missing: "
                     f"{[(i, out.get(i, {}).get('text', '')[:60], out.get(i, {}).get('errors')) for i in wrong]}")

    def serve(self):
        """Flintbox Serve with a line of clients: some leave in the middle, some have a wrong key; everybody else gets their answer."""
        home = Path(self.a.out) / "data-serve"
        shutil.rmtree(home, ignore_errors=True)
        with LocalServe(home, "serve", engine={"llama_dir": self.a.llama} if self.a.llama else {}) as p:
            m = p.post("/api/engine/models", {"gguf": self.a.gguf, "name": "stability", "ctx": self.a.ctx})
            port = free_port()
            p.call("PUT", "/api/share", {"enabled": True, "port": port, "require_key": True})
            p.call("PUT", "/api/serve", {"max_parallel": 4, "max_queue": 100, "queue_s": 300})
            key = p.post("/api/serve/keys", {"name": "tester"})["key"]
            base, head = f"http://127.0.0.1:{port}/v1", {"Authorization": f"Bearer {key}"}
            names = [x["id"] for x in httpx.get(f"{base}/models", headers=head, timeout=60, trust_env=False).json()["data"]]
            name = next(n for n in names if m["alias"] in n)
            out: dict[int, str] = {}

            def client(i):
                body = {"model": name, "stream": True, "max_tokens": 600, "messages": [{"role": "user", "content": LONG if i % 3 == 2 else
                        f"What is {i + 11} times 10? Answer with the number only."}]}
                h = {"Authorization": "Bearer wrong-key-000000000000"} if i % 8 == 7 else head
                try:
                    with httpx.Client(timeout=400, trust_env=False) as c, c.stream("POST", f"{base}/chat/completions", json=body, headers=h) as r:
                        if r.status_code != 200:
                            out[i] = f"status {r.status_code}"
                            return
                        text = ""
                        for n, line in enumerate(r.iter_lines()):
                            if line.startswith("data: {"):
                                d = json.loads(line[6:])
                                text += ((d.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                            if i % 3 == 2 and n > 15:  # this one hangs up
                                out[i] = "left"
                                return
                        out[i] = text or "empty"
                except Exception as e:  # noqa: BLE001
                    out[i] = f"{type(e).__name__}: {e}"
            t = time.time()
            ths = [threading.Thread(target=client, args=(i,)) for i in range(24)]
            [x.start() for x in ths]
            [x.join(500) for x in ths]
            want = {i: "status 401" if i % 8 == 7 else "left" if i % 3 == 2 else str((i + 11) * 10) for i in range(24)}
            wrong = {i: out.get(i, "no answer")[:100] for i, w in want.items() if w not in out.get(i, "")}
            took = time.time() - t
            time.sleep(3)
            load = st.mean((time.sleep(.3), gpu()[1])[1] for _ in range(8))
            t = time.time()
            r = httpx.post(f"{base}/chat/completions", headers=head, timeout=120, trust_env=False,
                           json={"model": name, "max_tokens": 600, "messages": [{"role": "user", "content": SHORT}]})
            used = p.get("/api/serve/usage")
            self.say("Flintbox Serve with 24 clients", not wrong and "102" in r.text and load < 30,
                     f"done after {took:.0f} s; unexpected: {wrong}; card at {load:.0f} % afterwards, next answer {r.status_code} after {time.time() - t:.1f} s; "
                     f"usage counted: {json.dumps(used)[:300]}")

    def soak(self):
        """Minutes of mixed work; what the program uses must not keep growing."""
        docs = Path(self.a.out) / "docs"
        docs.mkdir(exist_ok=True)
        for i in range(300):
            (docs / f"note {i:03}.md").write_text(f"# Pump {i}\n\nPump {i} delivers {i * 3 + 5} litres per minute. " + "It is checked every year. " * 40, "utf-8")
        with self.open("soak") as p:
            self.start(p)
            srv, end, stats, waits, problems = self.server(p), time.time() + self.a.minutes * 60, [], [], []
            cid = p.post("/api/rag/collections", {"name": "Pumps"})["id"]
            p.post(f"/api/rag/collections/{cid}/sources", {"add": [str(docs)]})
            count = {"answers": 0, "stopped": 0, "refreshes": 0, "requests": 0}

            def guard(fn):
                def go():
                    while time.time() < end:
                        try:
                            fn()
                        except Exception as e:  # noqa: BLE001 – every kind of failure is a finding
                            problems.append(f"{fn.__name__}: {type(e).__name__}: {str(e)[:200]}")
                            time.sleep(2)
                return go
            chats = [p.session(self.ws) for _ in range(2)]

            def talk(k):
                def talking():
                    r = self.turn(p, chats[k], f"What is {count['answers'] % 40 + 11} times 10? Answer with the number only.")
                    count["answers"] += 1
                    if r["errors"] or not r["done"] or not r["text"].strip():
                        problems.append(f"answer {count['answers']}: {r['errors'] or 'empty'}")
                    if count["answers"] % 15 == 0:
                        chats[k] = p.session(self.ws)
                return talking

            def stopping():
                p.say(p.session(self.ws), LONG, stop_at="assistant_start", seconds=120)
                count["stopped"] += 1
                time.sleep(5)

            def refreshing():
                (docs / f"note {count['refreshes'] % 300:03}.md").write_text(f"# New\n\nChanged {time.time()} " + "Text about pumps. " * 60, "utf-8")
                p.post(f"/api/rag/collections/{cid}/index", {})
                time.sleep(6)
                count["refreshes"] += 1

            def asking():
                for path in ("/api/app", "/api/perf", "/api/engine", "/api/sessions", f"/api/rag/collections/{cid}"):
                    t = time.perf_counter()
                    p.get(path)
                    waits.append((time.perf_counter() - t, path))
                    count["requests"] += 1
                time.sleep(1)

            ths = [threading.Thread(target=guard(f)) for f in (talk(0), talk(1), stopping, refreshing, asking)]
            [t.start() for t in ths]
            while time.time() < end:
                stats.append((size(p.proc.pid), size(srv), gpu()))
                time.sleep(10)
            [t.join(320) for t in ths]
            third = max(1, len(stats) // 3)
            grow = {}
            for who, i in (("program", 0), ("model server", 1)):
                for k in ("mb", "HandleCount", "threads"):
                    v = [s[i].get(k) or 0 for s in stats]
                    grow[f"{who} {k}"] = (round(st.median(v[third:2 * third])), round(st.median(v[-third:])))
            leak = [k for k, (a, b) in grow.items() if b > a * 1.25 + {"mb": 60, "HandleCount": 150, "threads": 15}[k.split()[-1]]]
            slow = max(waits)
            self.say("mixed work", not problems and p.proc.poll() is None, f"{self.a.minutes} min: {count}; {len(problems)} problems {problems[:4]}")
            self.say("memory, handles and threads do not keep growing", not leak, f"middle -> end: {grow}; growing: {leak}")
            self.say("the program answers its pages meanwhile", slow[0] < 5, f"longest {slow[0]:.1f} s ({slow[1]}), median {st.median(w for w, _ in waits) * 1000:.0f} ms; "
                     f"card up to {max(s[2][0] for s in stats)} MiB, {max(s[2][2] for s in stats)} °C, load {st.mean(s[2][1] for s in stats):.0f} %")

    def train(self):
        """Prepare texts, build a tiny model from nothing on the card, and answer with it; then Stop in the middle of another one."""
        if not self.a.train_env:
            return self.say("building a model", True, "left out: no --train-env")
        home, docs = Path(self.a.out) / "data-train", Path(self.a.out) / "texts"
        shutil.rmtree(home, ignore_errors=True)
        docs.mkdir(exist_ok=True)
        rnd = random.Random(7)  # invented words: a vocabulary needs many different ones
        words = ["".join(rnd.choice("bcdfgklmnprstvz") + rnd.choice("aeiou") for _ in range(rnd.randint(1, 4))) for _ in range(9000)]
        for i in range(400):
            (docs / f"{i:03}.txt").write_text("\n\n".join(
                " ".join(" ".join(rnd.choices(words, k=rnd.randint(5, 14))).capitalize() + "." for _ in range(8)) for _ in range(8)), "utf-8")
        shutil.copytree(self.a.train_env, home / "train-env")
        with Exe(home, engine={"llama_dir": self.a.llama} if self.a.llama else {}) as p:
            job = lambda j: p.get(f"/api/train/jobs/{j}")  # noqa: E731
            over = lambda j, s: p.until(lambda: job(j) if job(j)["status"] != "running" else None, f"job {j}", s)  # noqa: E731
            base, data = settled(), home / "prepared"
            j = p.post("/api/dataprep/start", {"name": "pumps", "type": "pretrain", "out_dir": str(data), "sources": {"files": [str(docs)]},
                                               "quality": {"llm": "off", "min_chars": 100}})["id"]
            r = over(j, 300)
            self.say("Data Prep: 400 files", r["status"] == "done", f"{r['status']} {r.get('error') or ''}")
            design = {"name": "tiny", "arch": "llama", "start": "scratch", "data": {"folder": str(data)}, "out": {"quant": "Q8_0"},
                      "dims": {"hidden": 256, "layers": 4, "inter": 768, "heads": 4, "kv": 4, "head_dim": 64, "vocab": 4096, "ctx": 512},
                      "train": {"seq_len": 256, "batch": 16, "grad_accum": 1, "tokens": 600000, "optim8bit": False}}
            t, peak = time.time(), [0, 0]
            j = p.post("/api/builder/build", {"design": design, "force": True})["id"]
            while job(j)["status"] == "running" and time.time() - t < 900:
                g = gpu()
                peak = [max(peak[0], g[0]), max(peak[1], g[1])]
                time.sleep(2)
            r, log = job(j), (home / "train" / "jobs" / j / "log.txt").read_text("utf-8", "replace")
            files = [f for f in home.rglob("*.gguf") if "train-env" not in f.parts]
            self.say("building a tiny model", r["status"] == "done" and files, f"{r['status']} after {time.time() - t:.0f} s, card up to {peak[0]} MiB and {peak[1]} %, "
                     f"{[f.name for f in files]} {'' if r['status'] == 'done' else log[-600:]}")
            if files:
                m = p.post("/api/engine/models", {"gguf": str(files[0]), "name": "tiny", "ctx": 512})
                p.post(f"/api/engine/models/{m['id']}/start")
                p.post(f"/api/engine/models/{m['id']}/stop")
                self.say("the new model starts", True)
            j = p.post("/api/builder/build", {"design": {**design, "name": "stopped", "train": {**design["train"], "tokens": 200_000_000}}, "force": True})["id"]
            where = home / "train" / "jobs" / j / "metrics.jsonl"
            p.until(lambda: where.exists() and where.stat().st_size > 200, "the second build did not begin to learn", 400)
            family = tree(p.proc.pid)
            t = time.time()
            p.post(f"/api/train/jobs/{j}/stop")
            r = over(j, 60)
            time.sleep(4)
            left = [family[x] for x in alive(family) if "python" in family[x].lower()]
            self.say("Stop during a build", r["status"] == "stopped" and not left and settled() - base < 250,
                     f"{r['status']} after {time.time() - t - 4:.0f} s, left: {left}, card {settled() - base:+} MiB")

    def windows(self):
        """All five programs with their windows, closed as a user closes them: they end, and nothing of them stays."""
        for exe in ("Flintbox.exe", "Flintbox RAG.exe", "Flintbox Data Prep.exe", "Flintbox Model Builder.exe"):
            home = Path(self.a.out) / f"data-window-{exe[:-4].replace(' ', '-')}"
            shutil.rmtree(home, ignore_errors=True)
            t = time.time()
            with Exe(home, exe, True) as p:
                up = time.time() - t
                time.sleep(5)
                family = tree(p.proc.pid)
                t = time.time()
                subprocess.run(["taskkill", "/PID", str(p.proc.pid)], capture_output=True, creationflags=QUIET)  # without /F: a request to close
                try:
                    p.proc.wait(20)
                except subprocess.TimeoutExpired:
                    pass
                took, ended = time.time() - t, p.proc.poll() is not None
                time.sleep(3)
                left = alive(family)
                with socket.socket() as s:
                    free = s.connect_ex(("127.0.0.1", p.port)) != 0
                errors = self.errors(home)
                self.say(f"window of {exe[:-4]}", ended and free and not left and not errors,
                         f"ready after {up:.1f} s, closed in {took:.1f} s, left: {[family[x] for x in left]} {errors[:3]}")


CHECKS = ["windows", "load", "stop", "crash", "power", "long", "many", "serve", "train", "soak"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--program", required=True, help="folder with the built Flintbox.exe")
    ap.add_argument("--gguf", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--llama", default="", help="folder of another llama.cpp than the bundled one")
    ap.add_argument("--polystrata", default="", help="the strata-….json of the model: run it with PolyStrata")
    ap.add_argument("--extra", default="", help="more flags for PolyStrata's engine")
    ap.add_argument("--train-env", default="", help="an installed training environment (…/.flintbox/train-env); a copy of it is used")
    ap.add_argument("--ctx", type=int, default=8192)
    ap.add_argument("--minutes", type=float, default=8)
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--only", default=",".join(CHECKS))
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    a.out, a.gguf, Exe.folder = str(Path(a.out).resolve()), str(Path(a.gguf).resolve()), Path(a.program).resolve()
    run = Run(a)
    for name in a.only.split(","):
        try:
            getattr(run, name)()
            if name != "windows":
                found = run.errors(Path(a.out) / f"data-{name}")
                run.say(f"no errors in the log of: {name}", not found, f"{found[:3]}")
        except Exception as e:  # noqa: BLE001 – the other checks still say something
            traceback.print_exc()
            run.say(name, False, f"the check itself ended: {type(e).__name__}: {str(e)[:400]}")
    run.watch.on = False
    (Path(a.out) / f"result-{int(time.time())}.json").write_text(json.dumps(run.results, ensure_ascii=False, indent=1), "utf-8")
    sys.exit(any(not r["ok"] for r in run.results))


if __name__ == "__main__":
    main()
