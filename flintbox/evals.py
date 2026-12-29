"""Flintbox LoRA test bench: test sets, runs (base model vs. trained adapters vs. any connected model) and scoring.

A *test set* is a list of items: the conversation up to the answer (messages), an optional reference answer and
optional keywords that must appear. A *run* answers every item with every chosen variant:
  - "base" and trained adapters (jobs) run in the training environment on the same base model (eval_script.py),
  - "endpoint" variants are any connected model (e.g. the Ollama model a training exported) via the OpenAI API.
Scores: token-F1 and ROUGE-L against the reference, keyword hits, how much the answer changed compared to the base
model, the reference answer's NLL (local variants), and optionally an LLM judge (the active model).
"""
from __future__ import annotations

import asyncio
import json
import math
import random
import re
import shutil
import time
from pathlib import Path

from . import config
from .train import DATASETS, JOBS, JOBS_LIVE, Job, _safe, env_python, job_out, newest_first

EVALS = JOBS.parent / "evals"
SETS = EVALS / "sets"
RUNS = EVALS / "runs"
SCRIPT = Path(__file__).parent / "eval_script.py"
THINK_ROOM = 2048  # tokens for the thoughts, besides the answer, in runs with thinking
CUT = "it was still thinking when the length limit was reached"


def _dirs():
    for d in (SETS, RUNS):
        d.mkdir(parents=True, exist_ok=True)


# ------------------------------------------------------------------ test sets
def list_sets() -> list[dict]:
    _dirs()
    out = []
    for f in sorted(SETS.glob("*.json"), key=lambda p: -p.stat().st_mtime):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        runs = [r for r in list_runs() if r["set"] == d["name"]]
        out.append({"name": d["name"], "items": len(d.get("items", [])), "source": d.get("source", ""),
                    "updated": f.stat().st_mtime, "runs": len(runs)})
    return out


def get_set(name: str) -> dict:
    f = SETS / f"{_safe(name)}.json"
    if not f.exists():
        raise RuntimeError("No such test set")
    return json.loads(f.read_text(encoding="utf-8"))


def _clean_item(it: dict) -> dict | None:
    msgs = it.get("messages")
    if not msgs and it.get("prompt"):
        msgs = [{"role": "user", "content": str(it["prompt"])}]
    if not msgs or not any(m.get("role") == "user" for m in msgs):
        return None
    kws = it.get("keywords") or []
    if isinstance(kws, str):
        kws = [k.strip() for k in kws.split(",")]
    return {"messages": msgs, "reference": str(it.get("reference") or "").strip(),
            "keywords": [k for k in kws if k]}


def free_name(name: str):
    """Creating a test set never replaces one: its examples may exist nowhere else, when they were taken out of a dataset."""
    if (SETS / f"{_safe(name)}.json").exists():
        raise RuntimeError(f"There is a test set called “{_safe(name)}” already. Give this one another name.")


def save_set(name: str, items: list[dict], source: str = "", new: bool = False) -> dict:
    _dirs()
    name = _safe(name)
    if new:
        free_name(name)
    clean = [c for c in (_clean_item(i) for i in items) if c]
    if not clean:
        raise RuntimeError("The test set is empty")
    d = {"name": name, "items": clean, "source": source, "updated": time.time()}
    (SETS / f"{name}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


def delete_set(name: str):
    (SETS / f"{_safe(name)}.json").unlink(missing_ok=True)


def _qa_item(msgs: list[dict]) -> dict | None:
    """A training example as a test question: everything before the last assistant answer, which is the reference."""
    last = max((k for k, m in enumerate(msgs) if m.get("role") == "assistant" and m.get("content")), default=-1)
    if last < 1:
        return None
    return {"messages": msgs[:last], "reference": msgs[last]["content"]}


def set_from_folder(name: str, folder: str, n: int = 50, part: str = "eval", seed: int = 7) -> dict:
    """Up to n questions of a Data Prep folder (0 = all). part="eval" takes the examples the folder keeps apart, which
    no training sees; part="all" also takes the training part, for a folder no tested model was trained on."""
    from . import dataprep
    free_name(name)
    root = Path(folder).expanduser()
    files = dataprep.inspect(str(root)).get("files") or {}
    items, seen = [], set()
    for kind in ("chat", "preference"):
        parts = files.get(kind) or {}
        for side in (("eval", "train") if part == "all" else ("eval",)):
            f = (root / str(parts.get(side) or "")).resolve()
            if root.resolve() not in f.parents or not f.is_file():
                continue
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                it = _qa_item(r.get("messages") or [*(r.get("prompt") or []), *(r.get("chosen") or [])])
                it = it and _clean_item(it)
                key = it and json.dumps([m for m in it["messages"] if m.get("role") != "system"], sort_keys=True)
                if it and key not in seen:  # a question can be in the chat and in the preference part
                    seen.add(key)
                    items.append(it)
    if not items:
        raise RuntimeError("This folder has no question and answer examples" if part == "all" else
                           "This folder keeps no question and answer examples apart from training")
    total = len(items)
    if 0 < n < total:
        items = [items[i] for i in sorted(random.Random(seed).sample(range(total), n))]
    d = save_set(name, items, source=f"Data Prep folder: {root.name}"
                 + (" (all examples)" if part == "all" else " (held out from training)"))
    return {**d, "available": total}


def set_from_dataset(name: str, dataset: str, n: int = 20, holdout: bool = True, seed: int = 7) -> dict:
    """Take n examples of a training dataset as a test set: the last assistant answer becomes the reference.
    holdout=True removes them from the dataset, so the trained model is tested on examples it has never seen."""
    free_name(name)
    f = DATASETS / f"{_safe(dataset)}.jsonl"
    if not f.exists():
        raise RuntimeError("No such dataset")
    recs = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    usable = [i for i, r in enumerate(recs) if (it := _qa_item(r.get("messages") or [])) and _clean_item(it)]  # only what the set can hold
    if not usable:
        raise RuntimeError("The dataset has no assistant answers")
    if holdout and len(usable) - n < 4:
        n = max(1, len(usable) // 5)
    pick = sorted(random.Random(seed).sample(usable, min(n, len(usable))))
    items = [it for it in (_qa_item(recs[i]["messages"]) for i in pick) if it]
    d = save_set(name, items, source=f"dataset: {dataset}" + (" (held out from training)" if holdout else ""))
    if holdout:
        out = set(pick)
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for i, r in enumerate(recs) if i not in out), encoding="utf-8")
        tmp.replace(f)
    return {**d, "removed": len(pick) if holdout else 0}


# ------------------------------------------------------------------ scoring
_WORD = re.compile(r"\w+", re.UNICODE)


def words(s: str) -> list[str]:
    return _WORD.findall((s or "").lower())


def token_f1(a: str, b: str) -> float:
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    common: dict[str, int] = {}
    cb: dict[str, int] = {}
    for w in wb:
        cb[w] = cb.get(w, 0) + 1
    hit = 0
    for w in wa:
        if cb.get(w, 0) > common.get(w, 0):
            common[w] = common.get(w, 0) + 1
            hit += 1
    if not hit:
        return 0.0
    p, r = hit / len(wa), hit / len(wb)
    return 2 * p * r / (p + r)


def rouge_l(a: str, b: str) -> float:
    wa, wb = words(a)[:600], words(b)[:600]
    if not wa or not wb:
        return 0.0
    prev = [0] * (len(wb) + 1)
    for x in wa:
        cur = [0]
        for j, y in enumerate(wb):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    lcs = prev[-1]
    if not lcs:
        return 0.0
    p, r = lcs / len(wa), lcs / len(wb)
    return 2 * p * r / (p + r)


def score_run(run: dict, items: list[dict]):
    """Per item and variant scores + aggregates per variant (in place)."""
    vids = [v["id"] for v in run["variants"]]
    base_id = next((v["id"] for v in run["variants"] if v["kind"] == "base"), None)
    for res in run["results"]:
        it = items[res["item"]]
        ref, kws = it.get("reference", ""), it.get("keywords", [])
        base = (res["outputs"].get(base_id) or {}) if base_id else {}
        base_txt = None if base.get("error") else base.get("text")
        for vid, o in res["outputs"].items():
            if o.get("error"):  # the model did not answer: nothing to score
                o["scores"] = {}
                continue
            judged = (o.get("scores") or {}).get("judge")
            sc = {} if judged is None else {"judge": judged}
            if ref:
                sc["f1"] = round(token_f1(o["text"], ref), 4)
                sc["rouge_l"] = round(rouge_l(o["text"], ref), 4)
            if kws:
                low = o["text"].lower()
                sc["keywords"] = round(sum(1 for k in kws if k.lower() in low) / len(kws), 4)
            if base_txt is not None and vid != base_id:
                same = words(o["text"]) == words(base_txt)
                sc["change"] = 0.0 if same else round(1 - rouge_l(o["text"], base_txt), 4)
            o["scores"] = sc
    agg = {}
    for vid in vids:
        every = [r["outputs"][vid] for r in run["results"] if vid in r["outputs"]]
        outs = [o for o in every if not o.get("error")]
        a: dict = {"n": len(outs)}
        if len(every) > len(outs):
            a["failed"] = len(every) - len(outs)
        for k in ("f1", "rouge_l", "keywords", "change", "judge"):
            vals = [o["scores"][k] for o in outs if k in o.get("scores", {})]
            if vals:
                a[k] = round(sum(vals) / len(vals), 4)
        nll = [o["ref_nll"] for o in outs if o.get("ref_nll") is not None]
        if nll:
            a["ref_nll"] = round(sum(nll) / len(nll), 4)
            a["ref_ppl"] = round(math.exp(min(a["ref_nll"], 30)), 3)
        secs = [o["secs"] for o in outs if o.get("secs") is not None]
        if secs:
            a["secs"] = round(sum(secs) / len(secs), 2)
        a["words"] = round(sum(len(words(o["text"])) for o in outs) / max(1, len(outs)), 1)
        agg[vid] = a
    if base_id:  # wins against the base model: judge score if we have it, else F1 against the reference
        for vid in vids:
            if vid == base_id:
                continue
            w = l = t = 0
            for r in run["results"]:
                o, b = r["outputs"].get(vid), r["outputs"].get(base_id)
                if not o or not b or o.get("error") or b.get("error"):
                    continue
                key = "judge" if "judge" in o["scores"] and "judge" in b["scores"] else \
                      "f1" if "f1" in o["scores"] else None
                if not key:
                    continue
                d = o["scores"][key] - b["scores"][key]
                w, l, t = w + (d > 0.01), l + (d < -0.01), t + (abs(d) <= 0.01)
            if w + l + t:
                agg[vid]["vs_base"] = {"win": w, "loss": l, "tie": t}
    run["summary"] = agg


JUDGE_SYSTEM = ("You are a strict, impartial evaluator. Several answers (A, B, C…) were given to the same question. "
                "Score each from 1–10 on correctness, fulfilling the request and concision. If there is a reference answer, "
                "judge correctness against it. Return only JSON, e.g. {\"A\": 7, \"B\": 4}.")


def run_items(run: dict) -> list[dict]:
    """The questions the run answered. The set may have been edited since then; older runs do not have their own copy."""
    items = run.get("items")
    if items is None:
        items = get_set(run["set"])["items"]
        if len(items) != len(run["results"]):
            raise RuntimeError("The test set was changed after this run, so its answers cannot be matched to the questions any more. Run it again.")
    return items


async def judge(run_id: str, part: bool = False):
    """Score every answer with the active model (answers are shuffled and anonymised per item). part: of the run itself, whose Stop
    counts here too; a run that was stopped earlier can still be judged."""
    from .llm import LLM
    job = JOBS_LIVE.get(run_id)
    if not part and job and job.status == "stopped" and getattr(job, "task", None) and not job.task.done():
        await asyncio.wait({job.task}, timeout=120)  # the question it was working on; then its answers are in the run
        if not job.task.done():
            raise RuntimeError("This run is still ending. Try again in a moment.")
    run = get_run(run_id)
    if run.get("status") == "interrupted":  # its answers are not in the run itself yet
        _read_answers(run)
    items = run_items(run)
    asked = failed = 0
    last = ""
    cfg = config.load()
    llm = LLM(config.get_provider(cfg), cfg["active"]["model"], timeout=300)
    rng = random.Random(run_id)
    stopped = lambda: part and run_id in JOBS_LIVE and JOBS_LIVE[run_id].status == "stopped"  # noqa: E731
    for res in run["results"]:
        if stopped():  # every question to the judge may cost money
            break
        it = items[res["item"]]
        vids = [v for v, o in res["outputs"].items() if not o.get("error")]
        if not vids:
            continue
        rng.shuffle(vids)
        letters = {vid: chr(65 + i) for i, vid in enumerate(vids)}
        q = "\n".join(f"{m['role']}: {m.get('content') or ''}" for m in it["messages"])[-4000:]
        ans = "\n\n".join(f"### {letters[v]}\n{res['outputs'][v]['text'][:2500]}" for v in vids)
        ref = f"\n\nReference answer:\n{it['reference'][:2500]}" if it.get("reference") else ""
        asked += 1
        try:
            txt = await llm.simple(JUDGE_SYSTEM, f"Question / conversation:\n{q}{ref}\n\nAnswers:\n{ans}", max_tokens=300, think=False, everywhere=True)
            m = re.search(r"\{[^{}]*\}", txt)
            got = json.loads(m.group(0)) if m else {}
        except Exception as e:  # noqa: BLE001
            got, last = {}, str(e)
        if not any(isinstance(got.get(x), (int, float)) for x in letters.values()):
            failed += 1
        for v in vids:
            s = got.get(letters[v])
            if isinstance(s, (int, float)):
                res["outputs"][v].setdefault("scores", {})["judge"] = round(max(0, min(10, float(s))) / 10, 3)
    if asked and failed == asked:
        raise RuntimeError(f"The judge model gave no score{': ' + last if last else ' in the form it was asked for. Try another model'}")
    score_run(run, items)
    if not stopped():
        run["judged"], run["judge_failed"] = time.time(), failed
    _save_run(run)
    return run["summary"]


# ------------------------------------------------------------------ runs
def _save_run(run: dict):
    if run["id"] in _deleted:
        return
    (RUNS / run["id"] / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")


def list_runs(set_name: str | None = None) -> list[dict]:
    _dirs()
    out = []
    for d in newest_first(RUNS):
        try:
            run = json.loads((d / "run.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if set_name and run["set"] != set_name:
            continue
        status = JOBS_LIVE[run["id"]].status if run["id"] in JOBS_LIVE else run.get("status", "")
        if status == "running" and run["id"] not in JOBS_LIVE:
            status = "interrupted"
        out.append({"id": run["id"], "set": run["set"], "status": status, "started": run["started"],
                    "variants": run["variants"], "summary": run.get("summary", {}), "think": bool(run.get("think")), "judged": run.get("judged")})
    return out[:100]


def get_run(rid: str) -> dict:
    p = RUNS / rid / "run.json"
    if not p.exists():
        raise RuntimeError("No such test run")
    run = json.loads(p.read_text(encoding="utf-8"))
    if rid in JOBS_LIVE:
        j = JOBS_LIVE[rid]
        run["status"] = j.status
        run["log"] = j.log.read_bytes()[-3000:].decode("utf-8", "replace") if j.log.exists() else ""
    elif run.get("status") == "running":
        run["status"] = "interrupted"
    return run


_deleted: set[str] = set()


def delete_run(rid: str):
    _deleted.add(rid)
    job = JOBS_LIVE.get(rid)
    if job:
        job.stop()
    shutil.rmtree(RUNS / rid, ignore_errors=True)
    if job and job.task and not job.task.done():  # it still has its files open, and writes its end
        job.task.add_done_callback(lambda _: shutil.rmtree(RUNS / rid, ignore_errors=True))


def _job_cfg(jid: str) -> dict:
    return json.loads((JOBS / jid / "job.json").read_text(encoding="utf-8"))["cfg"]


def _output(e: dict) -> dict:
    return {k: e.get(k) for k in ("text", "secs", "tokens", "ref_nll", "thoughts")} | ({"error": e["error"]} if e.get("error") else {})


def start_run(set_name: str, variants: list[dict], max_new_tokens: int = 256, use_judge: bool = False, think: bool = False) -> dict:
    """think: the models may think before they answer; the thoughts have room of their own and are not scored.
    variants: {"kind": "base", "base_model"} | {"kind": "adapter", "job"} | {"kind": "endpoint", "provider", "model"}"""
    _dirs()
    ts = get_set(set_name)
    items = ts["items"]
    vs = []
    local_base = None
    for v in variants:
        if v["kind"] == "adapter":
            cfg = _job_cfg(v["job"])
            path = job_out(v["job"]) / "adapter"
            if not path.exists():
                raise RuntimeError(f"{cfg.get('name', v['job'])}: no saved adapter")
            if local_base and cfg["base_model"] != local_base:
                raise RuntimeError("The adapters were trained on different base models – one run needs a shared base.")
            local_base = cfg["base_model"]
            vs.append({"id": v["job"], "kind": "adapter", "label": cfg.get("name") or v["job"], "path": str(path),
                       "base_model": cfg["base_model"], "load_in_4bit": cfg.get("load_in_4bit"),
                       "trust_remote_code": cfg.get("trust_remote_code")})
        elif v["kind"] == "base":
            vs.append({"id": "base", "kind": "base", "label": "Base model", "base_model": v.get("base_model")})
        elif v["kind"] == "endpoint":
            prov = config.get_provider(config.load(), v.get("provider"))
            vs.append({"id": f"ep-{len(vs)}", "kind": "endpoint", "label": v.get("model") or prov["name"],
                       "provider": prov["id"], "model": v.get("model", "")})
    base_v = next((v for v in vs if v["kind"] == "base"), None)
    if base_v:
        base_v["base_model"] = base_v.get("base_model") or local_base
        if not base_v["base_model"]:
            raise RuntimeError("For the base model, give the model or pick a training run with it.")
        if local_base and base_v["base_model"] != local_base:
            raise RuntimeError("The base model does not match the base of the selected training runs.")
        local_base = base_v["base_model"]
    if not vs:
        raise RuntimeError("Pick at least one model")
    local = [v for v in vs if v["kind"] in ("base", "adapter")]
    if local and not env_python().exists():
        raise RuntimeError("Install the training environment (Training tab) for local tests.")

    job = Job("eval", {"name": f"Test: {ts['name']}", "set": ts["name"]}, root=RUNS)
    run = {"id": job.id, "set": ts["name"], "variants": vs, "max_new_tokens": max_new_tokens, "status": "running",
           "started": time.time(), "items": items, "results": [{"item": i, "outputs": {}} for i in range(len(items))],
           "judge": use_judge, "think": think}
    room = max_new_tokens + (THINK_ROOM if think else 0)
    _save_run(run)
    JOBS_LIVE[job.id] = job

    def collect():
        f = job.dir / "results.jsonl"
        if f.exists():
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if e.get("event") == "result":
                    run["results"][e["item"]]["outputs"][e["variant"]] = _output(e)

    async def go():
        try:
            if local:
                a0 = next((v for v in local if v["kind"] == "adapter"), {})
                cfg = {"base_model": local_base, "adapters": [{"id": v["id"], "path": v["path"]} for v in local
                                                              if v["kind"] == "adapter"],
                       "include_base": bool(base_v), "items": items, "max_new_tokens": room,
                       "think": think, "cut_message": CUT,
                       "load_in_4bit": a0.get("load_in_4bit", False), "trust_remote_code": a0.get("trust_remote_code")}
                (job.dir / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
                await job.run_cmds([[str(env_python()), str(SCRIPT), str(job.dir / "config.json")]])
                job.status = "running" if job.status == "done" else job.status
            if job.status == "running":
                from .llm import LLM
                cfgall = config.load()
                for v in [v for v in vs if v["kind"] == "endpoint"]:
                    llm = LLM(config.get_provider(cfgall, v["provider"]), v["model"], timeout=600)
                    for i, it in enumerate(items):
                        if job.status != "running":
                            break
                        t0, err, thoughts = time.time(), "", ""
                        try:
                            r = await llm.complete(it["messages"], temperature=0, max_tokens=room,
                                                   extra={"chat_template_kwargs": {"enable_thinking": think}})
                            txt, thoughts = r["content"], r.get("reasoning") or ""
                            err = CUT if thoughts and not txt else ""
                        except Exception as e:  # noqa: BLE001
                            txt, err = "", str(e)[:500] or type(e).__name__
                        line = {"event": "result", "item": i, "variant": v["id"], "text": txt, "error": err, "thoughts": thoughts,
                                "secs": round(time.time() - t0, 2), "tokens": None, "ref_nll": None}
                        with open(job.dir / "results.jsonl", "a", encoding="utf-8") as fh:
                            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
            collect()
            score_run(run, items)
            dead = [v["label"] for v in vs if run["summary"][v["id"]].get("failed") and not run["summary"][v["id"]]["n"]]
            _save_run(run)
            if dead and job.status == "running":
                why = next(o["error"] for r in run["results"] for o in r["outputs"].values() if o.get("error"))
                raise RuntimeError(f"{', '.join(dead)} did not answer a single question: {why}")
            if use_judge and job.status == "running":  # part of the run: the page keeps asking until it is done
                job.phase("judging")
                await judge(run["id"], part=True)
                run.update(get_run(run["id"]))
                run.pop("log", None)
            if job.status == "running":
                job.status = "done"
            run["status"] = job.status
            _save_run(run)
        except Exception as e:  # noqa: BLE001
            job.status = "failed"
            with open(job.log, "a", encoding="utf-8") as fh:
                fh.write(f"\n[error] {e}\n")
            run["status"], run["error"] = "failed", str(e)
            if not run.get("summary"):
                collect()
            _save_run(run)
        finally:
            job.ended = time.time()
            job.save()

    job.task = asyncio.create_task(go())
    return run


def _read_answers(run: dict):
    """The answers written so far, for a run that is not finished. Those that are in the run already may have scores: they stay."""
    f = RUNS / run["id"] / "results.jsonl"
    if f.exists():
        kept = any(r["outputs"] for r in run["results"])
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("event") == "result":
                if not kept:
                    run["results"][e["item"]]["outputs"][e["variant"]] = _output(e)
            elif e.get("event") == "phase":
                run["phase"] = e.get("phase")


def live_partial(rid: str) -> dict:
    """Run with the results written so far (while it is still running)."""
    run = get_run(rid)
    cut_off = run.get("status") == "interrupted"  # Flintbox was closed: what was answered until then is in the file
    if run.get("status") == "running" or cut_off:
        _read_answers(run)
        if cut_off and not run.get("summary"):
            try:
                score_run(run, run_items(run))
            except (RuntimeError, KeyError, IndexError):
                pass  # the answers alone are worth showing
    return run


def stop_run(rid: str):
    if rid in JOBS_LIVE:
        JOBS_LIVE[rid].stop()
