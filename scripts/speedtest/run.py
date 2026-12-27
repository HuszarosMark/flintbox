"""Measure models in the real programs, on the real graphics card: a chat, a long document, a small programming job in
Flintbox, and questions to a knowledge base in Flintbox RAG.

    python scripts/speedtest/run.py --llama DIR --out DIR MODEL.gguf [MODEL.gguf …]
        [--polystrata SETUP.json [--extra "--kv q8_0 …"]]
        [--apps core,rag] [--embed http://127.0.0.1:11434/v1 --embed-model bge-m3] [--rerank FILE.gguf] [--ctx 16384]
    python scripts/speedtest/run.py --report DIR             the tables again, from the saved results

It starts `python -m flintbox` with a data folder of its own under --out, so the user's conversations, settings and
knowledge bases are not touched; the documents are the invented ones of scripts/rag_eval. Close everything else that
uses the card first. --polystrata runs the model with PolyStrata, by the file its setup wrote (which stays as it is). Speeds are llama-server's own; waiting times are measured as the user sees them, from sending the
message. "Right" is checked by a program, not by a person: read it as "did something useful come out"."""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import os
import re
import secrets
import shutil
import statistics as st
import subprocess
import sys
import threading
import time
from functools import partial
from pathlib import Path

import websockets

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(HERE.parent / "rag_eval")]

LIMIT = 900  # s for one turn
TIMING = re.compile(r"(prompt eval|\beval) time =\s*([\d.]+) ms /\s*(\d+) tokens")

BUGGY = '''def split_bill(total, people, tip_percent=10):
    """What each person pays, tip included, rounded to cents."""
    if people < 0:
        raise ValueError("people must be positive")
    tip = total * tip_percent
    return round((total + tip) / people, 2)
'''
TESTS = '''import unittest

from bill import split_bill


class Bill(unittest.TestCase):
    def test_tip(self):
        self.assertEqual(split_bill(100, 4), 27.5)

    def test_no_tip(self):
        self.assertEqual(split_bill(90, 3, 0), 30.0)

    def test_nobody(self):
        with self.assertRaises(ValueError):
            split_bill(10, 0)


if __name__ == "__main__":
    unittest.main()
'''
CODE_CHECK = '''
assert merge([[1, 3], [2, 6], [8, 10], [15, 18]]) in ([[1, 6], [8, 10], [15, 18]], [(1, 6), (8, 10), (15, 18)])
assert merge([]) == []
assert [list(x) for x in merge([[5, 6], [1, 9]])] == [[1, 9]]
'''
# what a right answer holds, in the model's own words (rag_eval wants the words of the document, too strict for an answer)
RAG_RIGHT = {"hu1": r"9[:.]30.*15[:.]00", "hu2": r"(\böt\b|\b5\b)", "hu3": r"\bHR", "hu4": r"(harmadik|\b3\b|third)", "code1": r"fáziskimaradás",
             "code2": r"PS-118", "plain1": r"(húsz|\b20\b|twenty)", "eng1": r"\b(no|cannot|can't|not)\b.*(alone|second person)",
             "none": r"(nem (található|szerepel|tartalmaz|találtam|találok|áll)|nincs|not (in|mentioned|contain|find|available)|"
                     r"n't (find|contain|mention|have)|no (information|mention))"}
RAG_QUESTIONS = {"hu": 4, "code": 2, "plain": 1, "eng": 1, "none": 2}  # how many of each group of rag_eval


def rag_eval():
    """scripts/rag_eval/run.py, which has the same file name as this one."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("rag_eval_run", HERE.parent / "rag_eval" / "run.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------ the machine while a model works
class Watch(threading.Thread):
    """Graphics memory, graphics and processor load and used RAM, twice a second."""

    def __init__(self):
        super().__init__(daemon=True)
        self.rows, self.on, self._cpu = [], True, self._times()
        self.start()

    @staticmethod
    def _times():
        if os.name != "nt":
            v = [int(x) for x in Path("/proc/stat").read_text().split("\n")[0].split()[1:]]
            return v[3], sum(v)
        t = [ctypes.c_ulonglong() for _ in range(3)]
        ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(x) for x in t))
        return t[0].value, t[1].value + t[2].value  # kernel time includes idle

    def run(self):
        from flintbox import memplan
        exe = shutil.which("nvidia-smi")
        while self.on:
            r = subprocess.run([exe, "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            idle, total = self._times()
            d = total - self._cpu[1]
            cpu = 100 * (1 - (idle - self._cpu[0]) / d) if d else 0
            self._cpu = idle, total
            mem = memplan.ram()
            try:
                vram, gpu = (int(x) for x in r.stdout.splitlines()[0].split(","))
                self.rows.append((time.time(), vram, gpu, cpu, (mem["total"] - mem["available"]) / 2**30))
            except (ValueError, IndexError):
                pass
            time.sleep(0.5)

    def between(self, a: float, b: float) -> dict:
        rows = [r for r in self.rows if a <= r[0] <= b]
        if not rows:
            return {}
        return {"vram_max_mib": max(r[1] for r in rows), "gpu_pct": round(st.mean(r[2] for r in rows)),
                "cpu_pct": round(st.mean(r[3] for r in rows)), "ram_used_gb": round(max(r[4] for r in rows), 1)}


# ------------------------------------------------------------------ one message
def allowed(ev: dict) -> bool:
    """What the model may do without a person: work with files (Flintbox keeps it in the workspace) and run Python there."""
    a = ev.get("args") or {}
    cmd = str(a.get("command") or a.get("cmd") or "")
    if cmd:
        return bool(re.match(r"\s*(cd [\w.\\/:\"' -]+(&&|;)\s*)?(python|py|pytest|dir|ls|type|cat)\b", cmd)) and not re.search(r"\b(rm|del|curl|pip)\b", cmd)
    return ev.get("risk") != "network"


def read_so_far(log: Path) -> tuple[int, float]:
    """(prompt tokens read, milliseconds that took) since llama-server started; tokens it still remembered do not count."""
    found = TIMING.findall(log.read_text("utf-8", "replace")) if log.exists() else []
    read = [(float(ms), int(n)) for what, ms, n in found if what == "prompt eval"]
    return sum(n for _, n in read), sum(ms for ms, _ in read)


def poly_reads(engine: dict) -> tuple[int, float]:
    """The same from PolyStrata's own counters."""
    import httpx
    t = httpx.get(f"http://127.0.0.1:{engine['port']}/metrics", headers={"Authorization": f"Bearer {engine['key']}"}, timeout=20,
                  trust_env=False).json()["totals"]
    return int(t["prompt_tokens"] - (t.get("reused") or 0)), float(t.get("prompt_ms") or 0)


def turn(prog, sid: str, text: str, watch: Watch, reads) -> dict:
    async def go():
        out = {"first_s": None, "answer_s": None, "tokens": 0, "gen_s": 0.0, "tools": 0, "prompt": 0, "errors": [], "text": "", "done": False}
        async with websockets.connect(f"ws://127.0.0.1:{prog.port}/ws/{sid}", max_size=None, proxy=None,
                                      additional_headers={"Authorization": f"Bearer {prog.token}"}) as ws:
            t0 = time.perf_counter()
            await ws.send(json.dumps({"type": "send", "content": text}))
            try:
                async with asyncio.timeout(LIMIT):
                    async for raw in ws:
                        ev, now = json.loads(raw), time.perf_counter() - t0
                        kind = ev["type"]
                        if "delta" in ev:
                            out["first_s"] = out["first_s"] or now
                            if kind not in ("reasoning", "thinking"):
                                out["answer_s"] = out["answer_s"] or now
                        elif kind == "speed":
                            out["tokens"] += ev["tokens"]
                            out["gen_s"] += ev["seconds"]
                        elif kind == "usage":
                            out["prompt"] = max(out["prompt"], ev["prompt_tokens"])
                        elif kind == "assistant_end":
                            out["text"] = ev["content"] or out["text"]
                        elif kind == "tool_result":
                            out["tools"] += 1
                        elif kind == "error":
                            out["errors"].append(ev["text"][:300])
                        elif kind == "approval":
                            await ws.send(json.dumps({"type": "approval", "id": ev["id"], "decision": "allow" if allowed(ev) else "deny"}))
                        elif kind == "turn_end":
                            out["done"] = True
                            break
            except TimeoutError:
                await ws.send(json.dumps({"type": "stop"}))
                out["errors"].append(f"stopped after {LIMIT} s")
            out["total_s"] = time.perf_counter() - t0
        return out
    before = reads()
    a = time.time()
    r = asyncio.run(go())
    time.sleep(0.5)
    r.update(watch.between(a, time.time()))
    after = reads()
    r["read_tokens"], r["read_ms"] = after[0] - before[0], round(after[1] - before[1], 1)
    r["tps"] = round(r["tokens"] / r["gen_s"], 1) if r["gen_s"] else None
    for k in ("first_s", "answer_s", "total_s", "gen_s"):
        r[k] = round(r[k], 1) if r[k] is not None else None
    return r


def runs_ok(code: str, folder: Path) -> bool:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "check.py").write_text(code, encoding="utf-8")
    try:
        return subprocess.run([sys.executable, "-I", "check.py"], cwd=folder, capture_output=True, timeout=20).returncode == 0
    except subprocess.TimeoutExpired:
        return False


# ------------------------------------------------------------------ the two programs
def desktop(prog, home: Path, watch: Watch, reads) -> dict:
    out = {}
    ws = home / "work"
    ws.mkdir()
    say = lambda name, sid, text: out.setdefault(name, turn(prog, sid, text, watch, reads))
    chat = prog.session(ws)
    r = say("first", chat, "What is 17 times 6? Answer with the number only.")
    r["right"] = "102" in r["text"]
    r = say("code", chat, "Write a Python function merge(intervals) that merges overlapping intervals and returns them sorted. "
                          "Answer in the chat with one Python code block and nothing else; do not create files.")
    block = re.search(r"```(?:python)?\s*\n(.*?)```", r["text"], re.S)
    r["right"] = bool(block) and runs_ok(block[1] + CODE_CHECK, home / "check")
    r = say("hungarian", chat, "Magyarázd el öt mondatban, magyarul, miért kék az ég és miért vörös a naplemente.")
    r["right"] = bool(re.search(r"szór", r["text"], re.I)) and len(r["text"]) > 200
    doc = (ROOT / "docs" / "data-prep.md").read_text("utf-8")[:18000]
    cut = doc.find("\n\n", 9000)
    doc = doc[:cut] + "\n\nThe maintenance code of pump 7 is KX-4417.\n\n" + doc[cut:]
    reader = prog.session(ws)
    r = say("document", reader, f"{doc}\n\n---\nSummarize this document in five bullet points, and add the maintenance code of pump 7.")
    r["right"] = "4417" in r["text"]
    time.sleep(61 - time.time() % 60)  # people read before they ask on: the next question comes in another minute
    r = say("follow_up", reader, "Which kinds of files can it read, according to the document? One sentence.")
    r["right"] = "pdf" in r["text"].lower()
    job = home / "job"
    job.mkdir()
    (job / "bill.py").write_text(BUGGY, encoding="utf-8")
    (job / "test_bill.py").write_text(TESTS, encoding="utf-8")
    r = say("agent", prog.session(job), "The tests of this project fail. Run them with `python test_bill.py`, find the mistakes in bill.py, "
                                        "fix them there and run the tests again. Do not change the tests.")
    same = (job / "test_bill.py").read_text("utf-8").split() == TESTS.split()
    r["right"] = same and subprocess.run([sys.executable, "test_bill.py"], cwd=job, capture_output=True, timeout=60).returncode == 0
    return out


def knowledge(prog, home: Path, watch: Watch, reads, cid: str) -> dict:
    from questions import Q
    out, left = {}, dict(RAG_QUESTIONS)
    for group, question, _doc, _needs in Q:
        if left.get(group, 0) < 1:
            continue
        left[group] -= 1
        t = time.perf_counter()
        prog.post("/api/rag/search", {"query": question, "collections": [cid], "k": 8})
        took = time.perf_counter() - t
        r = turn(prog, prog.session(home, collections=[cid], web=False), question, watch, reads)
        name = f"{group}{RAG_QUESTIONS[group] - left[group]}"
        out[name] = {**r, "question": question, "search_s": round(took, 2),
                     "right": bool(re.search(RAG_RIGHT.get(name) or RAG_RIGHT[group], re.sub("[\u2010-\u2013]", "-", r["text"]), re.I | re.S))}
    return out


def measure(gguf: Path, app: str, a, watch: Watch) -> dict:
    from live import Program
    Program.cuda = "0"
    home = Path(a.out) / "data" / f"{gguf.stem}-{app}"
    if home.exists():
        shutil.rmtree(home)
    home.mkdir(parents=True)
    if a.rerank:
        (home / "rag" / "models").mkdir(parents=True)
        shutil.copy(a.rerank, home / "rag" / "models" / Path(a.rerank).name)
    providers = [{"id": "embed", "name": "Embeddings", "base_url": a.embed, "api_key": "", "models": [a.embed_model]}] if a.embed else []
    engines = []
    if a.polystrata:
        from live import free_port
        poly = {"id": "poly", "port": free_port(), "name": gguf.stem, "alias": "poly", "gguf": str(gguf), "ctx": a.ctx, "extra": a.extra,
                "kind": "polystrata", "strata": a.polystrata, "key": secrets.token_urlsafe(24), "listed": True, "loras": [], "kv": "auto", "mem": "auto"}
        engines.append(poly)
        providers.append({"id": "flintbox-engine-poly", "name": "PolyStrata", "base_url": f"http://127.0.0.1:{poly['port']}/v1", "api_key": poly["key"],
                          "models": ["poly"], "context_length": a.ctx, "engine": "poly"})
    from flintbox import memplan
    size = sum(p.stat().st_size for p in memplan.shards(gguf))
    res = {"model": gguf.name, "engine": "PolyStrata" if engines else "llama.cpp", "size_gb": round(size / 1e9, 1), "app": app, "ctx": a.ctx, "date": time.strftime("%Y-%m-%d")}
    with Program(home, app, providers=providers, engines=engines, rag={"k": 8, "max_chars": 9000, "rerank": bool(a.rerank)},
                 engine={"llama_dir": a.llama}) as prog:
        prog.http.timeout = LIMIT
        res["version"] = prog.get("/api/app")["version"]
        cid = ""
        if app == "rag":
            run_eval = rag_eval()
            docs = home / "documents"
            shutil.copytree(HERE.parent / "rag_eval" / "hu", docs)
            for f in (HERE.parent / "rag_eval" / "en").glob("*.md"):
                shutil.copy(f, docs / f.name)
            run_eval.tables(docs)
            cid = prog.post("/api/rag/collections", {"name": "Company", "embed_provider": "embed" if a.embed else "",
                                                     "embed_model": a.embed_model if a.embed else ""})["id"]
            t = time.time()
            prog.post(f"/api/rag/collections/{cid}/sources", {"add": [str(docs)]})
            prog.until(lambda: prog.get(f"/api/rag/collections/{cid}")["n_chunks"]
                       and not any(x["status"] == "running" for x in prog.get("/api/tasks")), "indexing", 300)
            res["index_s"] = round(time.time() - t, 1)
        m = {"id": "poly", "alias": "poly"} if a.polystrata else prog.post(
            "/api/engine/models", {"gguf": str(gguf), "name": gguf.stem, "ctx": a.ctx})
        cfg = prog.get("/api/config")
        cfg["active"] = {"provider": f"flintbox-engine-{m['id']}", "model": m["alias"]}
        prog.call("PUT", "/api/config", cfg)
        t = time.time()
        r = prog.post(f"/api/engine/models/{m['id']}/start")
        res["load_s"], res["plan"], res["free_mib_after"] = round(time.time() - t, 1), r["plan"], r.get("free_mib_after")
        log = home / "logs" / f"engine-{m['id']}.log"
        reads = partial(poly_reads, engines[0]) if engines else partial(read_so_far, log)
        res["turns"] = desktop(prog, home, watch, reads) if app == "core" else knowledge(prog, home, watch, reads, cid)
        res["log_errors"] = len(re.findall(r"out of memory|failed to allocate", log.read_text("utf-8", "replace")))
        prog.post(f"/api/engine/models/{m['id']}/stop")
    time.sleep(3)
    return res


# ------------------------------------------------------------------ the report
def tps(r: dict) -> float:
    """Tokens per second over all answers of a run together: long answers count more, as they do for the user."""
    t = [x for x in r["turns"].values() if x["gen_s"]]
    return sum(x["tokens"] for x in t) / max(sum(x["gen_s"] for x in t), 0.001)


def report(folder: Path) -> str:
    rs = [json.loads(p.read_text("utf-8")) for p in sorted(folder.glob("result-*.json"))]
    rs.sort(key=lambda r: (r["app"], r["size_gb"]))
    lines = []
    for app in ("core", "rag"):
        for r in (x for x in rs if x["app"] == app):
            p, t = r["plan"] or {}, r["turns"]
            n, ms = sum(x["read_tokens"] for x in t.values()), sum(x["read_ms"] for x in t.values())
            lines += ["", f"{app} · {r['model']} ({r['size_gb']} GB) · {p.get('mode')} · cache {p.get('moe_cache_mib')} MiB · loaded in {r['load_s']} s"
                      + (f" · indexed in {r['index_s']} s" if "index_s" in r else ""),
                      f"  writes {tps(r):.1f} tokens/s, reads {n / max(ms, 1) * 1000:.0f} tokens/s, right {sum(x['right'] for x in t.values())}/{len(t)}, "
                      f"VRAM {max(x.get('vram_max_mib', 0) for x in t.values())} MiB, GPU {st.mean(x.get('gpu_pct', 0) for x in t.values()):.0f} %, "
                      f"CPU {st.mean(x.get('cpu_pct', 0) for x in t.values()):.0f} %, RAM {max(x.get('ram_used_gb', 0) for x in t.values())} GB"]
            for k, x in t.items():
                lines.append(f"    {k:10} {str(x['tps']):>6} t/s  first {str(x['first_s']):>6}  answer {str(x['answer_s']):>6}  total {x['total_s']:>6} s  "
                             f"{x['tokens']:>5} tokens  prompt {x['prompt']:>6}  tools {x['tools']}  {'right' if x['right'] else 'WRONG'} {'; '.join(x['errors'])[:120]}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("models", nargs="*")
    ap.add_argument("--out", default="")
    ap.add_argument("--llama", default="", help="folder of the llama.cpp to use")
    ap.add_argument("--apps", default="core,rag")
    ap.add_argument("--embed", default="")
    ap.add_argument("--embed-model", default="bge-m3")
    ap.add_argument("--rerank", default="", help="the ranking model's file")
    ap.add_argument("--polystrata", default="", help="the strata-….json of the model")
    ap.add_argument("--extra", default="", help="more flags for PolyStrata's engine")
    ap.add_argument("--ctx", type=int, default=16384)
    ap.add_argument("--tag", default="", help="added to the name of the result, for repeated runs")
    ap.add_argument("--report", default="")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.report:
        return print(report(Path(a.report)))
    if not a.out or not a.models:
        ap.error("--out and at least one model are needed")
    watch = Watch()
    for f in map(Path, a.models):
        for app in a.apps.split(","):
            r = measure(f, app, a, watch)
            (Path(a.out) / f"result-{f.stem}-{app}{a.tag}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{f.stem} {app}: {tps(r):.1f} tokens/s, {sum(x['right'] for x in r['turns'].values())}/{len(r['turns'])} right", flush=True)
    watch.on = False
    print(report(Path(a.out)))


if __name__ == "__main__":
    main()
