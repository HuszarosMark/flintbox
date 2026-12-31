"""Hugging Face datasets as training text: several datasets streamed at once and mixed by weight, cleaned with the
rules of textclean. Runs in the training environment (it needs the `datasets` package); build_script imports `hf_mix`.

As a program it saves the mixed text into a prepared data folder:
    python hf_export.py spec.json
spec: {"datasets": [{"name", "config", "field", "split", "weight"}], "chars": budget, "out": ".../data/hf.jsonl",
       "progress": ".../hf_progress.json", "quality": {...}, "examples": ".../hf_chat.jsonl" (optional: rows that are chat
       examples by themselves, such as a question and its answer, go there as they are)}
"""
from __future__ import annotations

import json
import random
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import textclean  # noqa: E402


def hf_list(data: dict) -> list[dict]:
    """The design's Hugging Face datasets (the older single `hf` entry counts as one)."""
    raw = [{"name": d, "field": "text"} if isinstance(d, str) else d for d in (data.get("hf_list") or [])]
    out = [d for d in raw if isinstance(d, dict) and d.get("name") and d.get("use", True)]
    old = data.get("hf") or {}
    if not out and old.get("use") and old.get("name"):
        out = [{**old, "weight": 1}]
    return out


def hf_rows(d: dict):
    from datasets import load_dataset
    kw = {"split": d.get("split") or "train", "streaming": True}
    return load_dataset(d["name"], d["config"], **kw) if d.get("config") else load_dataset(d["name"], **kw)


def key_of(d: dict) -> str:
    return d["name"] + (f"/{d['config']}" if d.get("config") else "")


def hf_stream(d: dict):
    ds = hf_rows(d)
    field = d.get("field") or "text"
    seen = found = 0
    for row in ds:
        t = row.get(field)
        if isinstance(t, str):
            found += 1
            yield t
        seen += 1
        if not found and seen >= 100:  # it would go on to the end of the dataset, for days
            has = [k for k, v in row.items() if isinstance(v, str)]
            raise ValueError(f"no text in the column {field!r}. Its text columns are: {', '.join(has) or 'none'}")


ASKS = ("question", "prompt", "instruction", "query", "problem", "input")
ANSWERS = ("answer", "response", "output", "completion", "solution")
CONTEXT = ("context", "passage", "document", "paragraph", "schema")  # what a question is about, in a column of its own
SYSTEM = ("system_prompt", "system")
ROLES = {"human": "user", "user": "user", "gpt": "assistant", "assistant": "assistant", "bot": "assistant", "model": "assistant", "system": "system"}


def conversation(row: dict) -> list[dict]:
    """The chat example that a row of a dataset is by itself: messages, or a question and its answer. [] when it is only text."""
    low = {str(k).lower(): v for k, v in row.items()}
    for k in ("messages", "conversations", "conversation"):
        if isinstance(low.get(k), list) and low[k]:
            out = []
            for m in low[k]:
                m = m if isinstance(m, dict) else {}
                role, text = ROLES.get(str(m.get("role") or m.get("from") or "").lower()), m.get("content") or m.get("value")
                if not role or not isinstance(text, str) or not text.strip():
                    return []  # tool calls, pictures: not a plain conversation
                out.append({"role": role, "content": text.strip()})
            turns = [m["role"] for m in out if m["role"] != "system"]
            fits = turns and turns == ["user", "assistant"] * (len(turns) // 2) and all(m["role"] != "system" for m in out[1:])
            return out if fits else []
    text = {k: v.strip() for k, v in low.items() if isinstance(v, str) and v.strip()}
    answer = next((text[k] for k in ANSWERS if k in text), "")
    ask = next((text[k] for k in ASKS if k in text), "")
    if not answer or not ask:
        return []
    system, more = "", text.get("input", "") if "instruction" in text and ask == text["instruction"] else ""
    if more and re.match(r"you (are|will)\b", ask, re.I):
        system, ask = ask, more  # the "instruction" is a role, the question stands in "input"
    elif more:
        ask += "\n\n" + more
    # without them the example asks about a text or a table that the model never sees, and teaches it to make things up
    about = next((text[k] for k in CONTEXT if k in text), "")
    if about and about not in ask and about != answer:
        ask += "\n\n" + about
    system = system or next((text[k] for k in SYSTEM if k in text), "")
    return ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": ask}, {"role": "assistant", "content": answer}]


def hf_examples(datasets: list[dict], budget_chars: int):
    """Yields (dataset name, messages) from the datasets whose rows are chat examples already, each up to its share."""
    tot_w = sum(max(0.0, float(d.get("weight", 1) or 0)) for d in datasets) or 1.0
    for d in datasets:
        cap = budget_chars * max(0.0, float(d.get("weight", 1) or 0)) / tot_w
        chars = found = 0
        if cap <= 0:
            continue
        try:
            for seen, row in enumerate(hf_rows(d)):
                if chars >= cap or (not found and seen >= 100):  # only text: it would go on to the end of the dataset
                    break
                if m := conversation(row):
                    found += 1
                    chars += sum(len(x["content"]) for x in m)
                    yield key_of(d), m
        except Exception as e:  # noqa: BLE001 - a broken dataset should not end the others
            print(f"{key_of(d)}: {e}", flush=True)


def hf_mix(datasets: list[dict], budget_chars: int | None = None, quality: dict | None = None, stats: dict | None = None,
           seed: int = 0):
    """Yields (dataset name, text). Each dataset gets `weight` share of the documents (and of the budget)."""
    q = quality or {}
    rules = q.get("rules", True)
    dd = textclean.Dedupe(paragraphs=False) if q.get("dedupe", True) else None
    st = stats if stats is not None else {}
    st.setdefault("by", {})
    st.setdefault("dropped", {})
    tot_w = sum(max(0.0, float(d.get("weight", 1) or 0)) for d in datasets) or 1.0
    live = []
    for d in datasets:
        w = max(0.0, float(d.get("weight", 1) or 0)) / tot_w
        if w > 0:
            live.append({"key": key_of(d), "w": w, "it": hf_stream(d), "chars": 0,
                         "cap": int(budget_chars * w) if budget_chars else None})
    rng = random.Random(seed)
    while live:
        s = rng.choices(live, weights=[x["w"] for x in live])[0]
        try:
            t = next(s["it"])
        except StopIteration:
            live.remove(s)
            continue
        except Exception as e:  # noqa: BLE001 – a broken dataset should not end the others
            print(f"{s['key']}: {e}", flush=True)
            st.setdefault("failed", {})[s["key"]] = str(e)[:300]
            live.remove(s)
            continue
        if rules:
            t, why = textclean.clean(t, q)
            if why:
                st["dropped"][why] = st["dropped"].get(why, 0) + 1
                continue
        elif len(t.strip()) < 40:
            continue
        if dd is not None:
            t2 = dd(t)
            if not t2:
                st["dropped"]["duplicate"] = st["dropped"].get("duplicate", 0) + 1
                continue
            t = t2
        s["chars"] += len(t)
        st["by"][s["key"]] = s["chars"]
        yield s["key"], t
        if s["cap"] is not None and s["chars"] >= s["cap"]:
            live.remove(s)


def main():
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out, prog = Path(spec["out"]), Path(spec["progress"])
    out.parent.mkdir(parents=True, exist_ok=True)
    st = {"docs": 0, "chars": 0, "target": spec["chars"]}
    last = 0.0
    with out.open("w", encoding="utf-8") as f:
        for name, t in hf_mix(spec["datasets"], spec["chars"], spec.get("quality"), st):
            f.write(json.dumps({"text": t, "source": "hf", "dataset": name}, ensure_ascii=False) + "\n")
            st["docs"] += 1
            st["chars"] += len(t)
            if time.time() - last > 2:
                prog.write_text(json.dumps(st), encoding="utf-8")
                last = time.time()
    if spec.get("examples"):
        st["examples"] = {}
        with Path(spec["examples"]).open("w", encoding="utf-8") as f:
            for name, m in hf_examples(spec["datasets"], spec["chars"]):
                f.write(json.dumps({"dataset": name, "messages": m}, ensure_ascii=False) + "\n")
                st["examples"][name] = st["examples"].get(name, 0) + 1
    st["done"] = True
    prog.write_text(json.dumps(st), encoding="utf-8")
    print("@@" + json.dumps(st), flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
