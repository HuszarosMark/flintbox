"""Flintbox Data Prep – turns web sites, files, knowledge bases and Hugging Face datasets into a training data folder.

The user chooses
  sources        web sites (crawled completely, like Flintbox RAG does), files and folders, Flintbox RAG knowledge bases,
                 any number of Hugging Face datasets (mixed by weight), and Flintbox conversations (chat examples as
                 they are: the agent's real answers and tool calls)
  training type  what the data is for (QLoRA, LoRA, DoRA, full fine-tuning, continued pretraining, a new model,
                 preference tuning) – it decides the output format: plain text, chat examples or preference pairs
  folder         where everything is written
and Flintbox's own language model (the one chosen in Settings › Models) does the work with fixed instructions:
  clean          rewrites each page into clean running text, content word for word (optional for text, on by default
                 for web pages)
  write examples question-answer pairs grounded in the text (chat formats), and an answer without the text as the
                 rejected side of a preference pair
Every answer of the model is checked (JSON shape, grounded in the source, no "according to the text", length) and cached
per piece in the folder, so a stopped preparation continues where it was. The rules of textclean run on everything.

The folder (format "flintbox-data", version 2 – see docs/data-prep.md):
  flintbox-data.json        the manifest: training type, format, sources, counts, what was removed and why, the model
  text/local.jsonl  text/web.jsonl  text/hf.jsonl      {"text", "source", "title", "url" | "path" | "dataset"}
  chat/train.jsonl  chat/eval.jsonl                    {"messages": [...], "meta": {...}}           (chat, preference)
  preference/train.jsonl  preference/eval.jsonl        {"prompt": [...], "chosen": [...], "rejected": [...], "meta"}
  raw/web.jsonl             the crawled pages before cleaning
  cache/llm/                the model's answers
Flintbox Model Builder reads these folders; nothing here needs the GPU.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from . import textclean, train
from .config import DATA_DIR

HF_SCRIPT = Path(__file__).parent / "hf_export.py"
FORMAT, VERSION = "flintbox-data", 2
MANIFEST = "flintbox-data.json"
HOME = DATA_DIR / "dataprep"
PROJECTS = HOME / "projects.json"
FOLDERS = HOME / "folders.json"
PIECE = 6000      # characters per cleaning call (about 1.5k tokens in, the same out)
QA_PIECE = 3500   # characters of source text per example-writing call
LLM_CONC = 2      # requests at a time by default: what one local GPU answers well
MAX_CONC = 64     # a rented GPU or a paid service may take this many

# ------------------------------------------------------------------ training types and formats
TRAINING_TYPES = [
    {"id": "qlora", "label": "QLoRA", "format": "chat", "top": True,
     "desc": "LoRA on a 4-bit quantized base model – the least VRAM per model size. Chat examples."},
    {"id": "lora", "label": "LoRA", "format": "chat",
     "desc": "Low-rank adapters on a 16-bit base model. Chat examples."},
    {"id": "dora", "label": "DoRA", "format": "chat",
     "desc": "Weight-decomposed LoRA – often a little better than LoRA at the same rank. Chat examples."},
    {"id": "full", "label": "Full fine-tuning", "format": "chat",
     "desc": "Every weight of a small model learns. Chat examples."},
    {"id": "continued", "label": "Continued pretraining", "format": "text",
     "desc": "An existing model reads your domain text to learn its facts and words. Clean running text."},
    {"id": "pretrain", "label": "New model", "format": "text",
     "desc": "From scratch, inherited layers or distillation in Flintbox Model Builder. Clean running text."},
    {"id": "dpo", "label": "Preference tuning (DPO / ORPO)", "format": "preference",
     "desc": "Pairs of a better and a worse answer: grounded in your text vs. written without it. Also writes the chat examples."},
]
TYPES = {t["id"]: t for t in TRAINING_TYPES}
FORMATS = {"text": "clean running text", "chat": "chat examples (question and answer)",
           "preference": "preference pairs (chosen and rejected answer)"}
# what a folder of each format can train: every format also has the cleaned text, preference also has chat examples
SUITS = {"text": ["continued", "pretrain"], "chat": ["qlora", "lora", "dora", "full", "continued", "pretrain"],
         "preference": [t["id"] for t in TRAINING_TYPES]}

HF_PRESETS = [
    {"name": "HuggingFaceFW/fineweb-edu", "config": "sample-10BT", "field": "text", "desc": "Educational web pages (English) – good general knowledge"},
    {"name": "roneneldan/TinyStories", "config": "", "field": "text", "desc": "Simple short stories – lets even tiny models write fluent English"},
    {"name": "wikimedia/wikipedia", "config": "20231101.hu", "field": "text", "desc": "Hungarian Wikipedia"},
    {"name": "wikimedia/wikipedia", "config": "20231101.en", "field": "text", "desc": "English Wikipedia"},
    {"name": "HuggingFaceTB/smollm-corpus", "config": "cosmopedia-v2", "field": "text", "desc": "Synthetic textbooks (what SmolLM was trained on)"},
]

# ------------------------------------------------------------------ the model's fixed instructions
CLEAN_SYSTEM = """You prepare text for training a language model. You get the automatically extracted text of one web page or document (or a part of it). It may contain menus, cookie notices, link lists, share buttons, footers, ads and lines broken in the middle of sentences.

Return ONLY the real content, cleaned:
- keep every sentence of the main content word for word, in its original language
- remove navigation, menus, breadcrumbs, cookie and privacy notices, ads, share / like / follow buttons, login prompts, comment-form text, "related articles" lists, footers and copyright lines
- join lines broken in the middle of a sentence; separate paragraphs with one empty line; keep headings on their own line; write list items as "- item"
- do not summarise, shorten, translate, explain, comment or add anything; no markdown apart from "- " lists
If there is no real content (only a menu, a login or error page, a list of links), answer exactly: NONE"""

STYLES = {"short": "Answers are 1-3 sentences: direct and complete.",
          "balanced": "Answers are 2-6 sentences: complete, with the important details and reasons from the excerpt.",
          "detailed": "Answers are thorough explanations (one or more paragraphs, lists where they help), using everything relevant in the excerpt."}

QA_SYSTEM = """You write training examples for a chat assistant from a source excerpt. Write {n} question-answer pairs.

Rules:
- Questions are what a real user would ask; each one makes sense on its own, without the excerpt. Never write "the text", "the excerpt", "the passage", "the article", "according to the document" or similar – name the subject instead.
- Mix the kinds of questions: facts, explanations (why / how), step-by-step how-to, comparisons, definitions – as the excerpt allows. No two questions ask the same thing.
- Every answer is correct and based ONLY on the excerpt. Do not add facts, numbers, names or advice that are not in it. If the excerpt does not answer something, do not ask it.
- {style}
- Write questions and answers in the language of the excerpt.
- If the excerpt has no real content (menus, link lists, legal notices only), return [].

Return ONLY a JSON array, no other text: [{{"question": "...", "answer": "..."}}]"""

REJECT_SYSTEM = """Answer the user's question from general knowledge only, in 2-5 sentences, in the language of the question. Do not ask for more information and do not mention any source."""

JUDGE_SYSTEM = """You check training data. You get a source excerpt, a question and a candidate answer that was written WITHOUT seeing the excerpt. Compare the candidate with what the excerpt says.

Answer "worse" if the candidate states something the excerpt contradicts, misses an important fact the excerpt gives for this question, says it does not know, or is vague where the excerpt is specific. Answer "equal" if the candidate is correct and about as complete and specific as the excerpt allows (extra correct details do not make it worse).

Return ONLY JSON: {"verdict": "worse" | "equal", "reason": "a few words"}"""

PROMPTS = {"clean": CLEAN_SYSTEM, "examples": QA_SYSTEM, "rejected": REJECT_SYSTEM, "judge": JUDGE_SYSTEM}
NO_THINK = {"chat_template_kwargs": {"enable_thinking": False}}


# ------------------------------------------------------------------ the spec (what to prepare)
def default_spec() -> dict:
    return {"name": "my-data", "type": "qlora", "out_dir": "",
            "sources": {"urls": [], "files": [], "rag": [], "hf_list": [], "hf_tokens": 20_000_000, "sessions": [],
                        "session_tools": True},
            "quality": {"rules": True, "dedupe": True, "min_chars": 200, "llm": "web"},
            "chat": {"pairs": 3, "style": "balanced", "system": "", "eval_share": 0.05, "max_pieces": 0},
            "model": model_opts(None)}


def model_opts(m: dict | None) -> dict:
    """Which model does the work: provider "" = the one chosen in Settings › Models; parallel: requests at a time."""
    m = m if isinstance(m, dict) else {}
    try:
        par = int(m.get("parallel") or LLM_CONC)
    except (TypeError, ValueError):
        par = LLM_CONC
    try:
        price = float(m.get("price_hour") or 0)
    except (TypeError, ValueError):
        price = 0.0
    return {"provider": str(m.get("provider") or "").strip(), "model": str(m.get("model") or "").strip(),
            "parallel": min(MAX_CONC, max(1, par)), "send_private": bool(m.get("send_private")),
            "price_hour": round(min(1000.0, max(0.0, price)), 2)}  # only for the estimate on the page


def quality_opts(q: dict | None) -> dict:
    q = {"rules": True, "dedupe": True, "min_chars": 200, "llm": "off", **(q or {})}
    q["rules"], q["dedupe"] = bool(q["rules"]), bool(q["dedupe"])
    q["min_chars"] = max(0, int(q.get("min_chars") or 0))
    if q["llm"] not in ("off", "web", "all"):
        q["llm"] = "off"
    return q


def urls(items) -> list[dict]:
    """Web sites as {"url", "depth", "max_pages"}; plain strings and other key names (as a model may write them) too."""
    out, seen = [], set()
    for u in items or []:
        if isinstance(u, str):
            u = {"url": u}
        if not isinstance(u, dict):
            continue
        url = next((str(u[k]) for k in ("url", "address", "href", "link", "site", "website", "source") if u.get(k)), "")
        if not url:  # any value that looks like a web address
            url = next((v for v in u.values() if isinstance(v, str) and re.match(r"(?i)^(https?://)?[\w-]+(\.[\w-]+)+(/|$)", v.strip())), "")
        url = url.strip()
        if not url:
            continue
        if not re.match(r"(?i)^https?://", url):
            url = "https://" + url.lstrip("/")
        if url in seen:
            continue
        seen.add(url)
        try:
            depth = int(u.get("depth", -1))
        except (TypeError, ValueError):
            depth = -1
        try:
            mx = int(u.get("max_pages") or 0)
        except (TypeError, ValueError):
            mx = 0
        out.append({"url": url, "depth": depth, "max_pages": mx if mx > 0 else 500})  # 0 / missing: the default
    return out


def hf_list(items) -> list[dict]:
    raw = [{"name": d} if isinstance(d, str) else d for d in (items or [])]
    out = [d for d in raw if isinstance(d, dict) and d.get("name") and d.get("use", True)]
    return [{k: str(d.get(k) or "") for k in ("name", "config", "split")} | {"field": str(d.get("field") or "text")}
            | {"weight": float(1 if d.get("weight") is None else d.get("weight") or 0)}
            for d in out]


def validate(spec: dict) -> dict:
    """A clean copy of the spec, or RuntimeError with what is wrong."""
    base = default_spec()
    s = json.loads(json.dumps(spec or {}))
    src = {**base["sources"], **(s.get("sources") or {})}
    src["urls"], src["hf_list"] = urls(src.get("urls")), hf_list(src.get("hf_list"))
    src["files"] = [str(p) for p in src.get("files") or [] if str(p).strip()]
    src["rag"] = [str(c) for c in src.get("rag") or [] if str(c).strip()]
    src["sessions"] = [str(x) for x in src.get("sessions") or [] if re.fullmatch(r"[\w-]{1,64}", str(x))]
    src["session_tools"] = bool(src.get("session_tools", True))
    try:
        src["hf_tokens"] = max(1_000_000, int(src.get("hf_tokens") or base["sources"]["hf_tokens"]))
    except (TypeError, ValueError):
        src["hf_tokens"] = base["sources"]["hf_tokens"]
    for u in src["urls"]:
        if not re.match(r"^https?://[^/\s]+", u["url"]):
            raise RuntimeError(f"Not a web address: {u['url']}")
    t = s.get("type") or base["type"]
    if t not in TYPES:
        raise RuntimeError(f"Unknown training type: {t}")
    ch = {**base["chat"], **(s.get("chat") or {})}
    ch["pairs"] = min(8, max(1, int(ch.get("pairs") or 3)))
    ch["style"] = ch["style"] if ch.get("style") in STYLES else "balanced"
    ch["system"] = str(ch.get("system") or "").strip()
    ch["eval_share"] = min(0.5, max(0.0, float(ch.get("eval_share") or 0)))
    ch["max_pieces"] = max(0, int(ch.get("max_pieces") or 0))
    name = (str(s.get("name") or "").strip() or base["name"])[:80]
    return {"id": str(s.get("id") or ""), "name": name, "type": t, "out_dir": str(s.get("out_dir") or "").strip(),
            "sources": src, "quality": quality_opts(s.get("quality")), "chat": ch, "model": model_opts(s.get("model"))}


def fmt(spec: dict) -> str:
    return TYPES[spec["type"]]["format"]


def signature(spec: dict) -> str:
    """What decides the folder's content: sources, cleaning, format and example settings (not the folder or the name)."""
    s = validate(spec)
    sig = {"sources": {k: sorted(v) if k in ("files", "rag", "sessions") else v for k, v in s["sources"].items()},
           "quality": s["quality"], "format": fmt(s), "chat": s["chat"] if fmt(s) != "text" else None}
    return hashlib.sha1(json.dumps(sig, sort_keys=True).encode()).hexdigest()[:16]


def default_dir(name: str) -> Path:
    return HOME / "folders" / train._safe(name or "my-data")


def folder(spec: dict) -> Path:
    """Where the data of a setup goes: the folder the user chose, or one named after the setup. When that one holds the data of
    another setup of the same name, the next free number is added: my-data, my-data-2."""
    if p := spec.get("out_dir") or "":
        return Path(p).expanduser()
    base, free = default_dir(spec.get("name", "")), None
    for i in range(1, 1000):
        d = base if i == 1 else base.with_name(f"{base.name}-{i}")
        whose = _whose(d, spec)
        if whose == "mine":
            return d
        if whose == "free":
            free = free or d
            if not d.exists():
                break
    return free or base


def _whose(d: Path, spec: dict) -> str:
    """Does this default folder hold data of this setup ("mine"), of another one ("other"), or none ("free")?"""
    m = _read_json(d / MANIFEST, None)
    if not isinstance(m, dict) or m.get("format") != FORMAT:
        return "free"
    pid = spec.get("id") or ""
    if "setup" in m:
        return "mine" if m["setup"] == pid else "other"
    if m.get("signature") == signature(spec):  # made by 1.5.2 or older, which did not write down whose it is
        return "mine"
    return "other" if any(p.get("id") != pid and not p.get("out_dir") and default_dir(p.get("name", "")) == default_dir(spec.get("name", ""))
                          for p in list_projects()) else "mine"


def has_sources(spec: dict) -> bool:
    s = spec["sources"]
    return bool(s["files"] or s["rag"] or s["urls"] or s["hf_list"] or s["sessions"])


# ------------------------------------------------------------------ saved projects and finished folders
def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _write_json(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def list_projects() -> list[dict]:
    return sorted(_read_json(PROJECTS, {}).values(), key=lambda p: -float(p.get("saved") or 0))


def save_project(spec: dict) -> dict:
    s = validate(spec)
    s["id"] = s["id"] if re.fullmatch(r"[\w-]{1,40}", s["id"] or "") else uuid.uuid4().hex[:10]
    s["saved"] = time.time()
    allp = _read_json(PROJECTS, {})
    allp[s["id"]] = s
    _write_json(PROJECTS, allp)
    return s


def delete_project(pid: str) -> None:
    allp = _read_json(PROJECTS, {})
    allp.pop(pid, None)
    _write_json(PROJECTS, allp)


def read_manifest(d: Path) -> dict:
    m = _read_json(Path(d) / MANIFEST, None)
    if not isinstance(m, dict) or m.get("format") != FORMAT:
        raise RuntimeError(f"Not a Flintbox Data Prep folder: {d}")
    return m


def summary(d: Path, m: dict) -> dict:
    """The parts of a folder's manifest other programs show and check."""
    return {"dir": str(d), "name": m.get("name", ""), "type": m.get("training_type", ""), "format": m.get("data_format", ""),
            "suits": m.get("suits", []), "complete": bool(m.get("complete")), "created": m.get("created"),
            "counts": m.get("counts", {}), "tokens_est": m.get("tokens_est", 0), "docs": m.get("docs", 0),
            "model": m.get("model", ""), "files": m.get("files", {})}


def register(d: Path, m: dict) -> None:
    reg = [r for r in _read_json(FOLDERS, []) if isinstance(r, dict) and r.get("dir") != str(d)]
    reg.insert(0, {"dir": str(d), "name": m.get("name", ""), "created": m.get("created")})
    _write_json(FOLDERS, reg[:200])


def list_folders(suits: str = "") -> list[dict]:
    """Finished folders this PC made (newest first), optionally only those that can train `suits`."""
    out = []
    for r in _read_json(FOLDERS, []):
        try:
            s = summary(Path(r["dir"]), read_manifest(Path(r["dir"])))
        except Exception:  # noqa: BLE001 – moved or deleted
            continue
        if s["complete"] and (not suits or suits in s["suits"]):
            out.append(s)
    return out


def inspect(d: str, suits: str = "") -> dict:
    p = Path(d).expanduser()
    s = summary(p, read_manifest(p))
    if not s["complete"]:
        raise RuntimeError("This folder is not finished – prepare it again in Flintbox Data Prep")
    if suits and suits not in s["suits"]:
        raise RuntimeError(f"This folder holds {FORMATS.get(s['format'], s['format'])}, which cannot train "
                           f"{TYPES.get(suits, {}).get('label', suits)}")
    return s


def _busy(j) -> bool:
    """Also after Stop, until the last answers are in and the files are closed."""
    return j.kind == "dataprep" and (j.status == "running" or bool(j.task and not j.task.done()))


def status(spec: dict) -> dict:
    s = validate(spec)
    d = folder(s)
    st = {"dir": str(d), "ready": False, "up_to_date": False, "running": None}
    for j in train.JOBS_LIVE.values():
        if _busy(j) and j.cfg.get("out_dir") == str(d):
            st.update(running=j.id, stopping=j.status != "running")
    if (d / MANIFEST).exists():
        try:
            m = read_manifest(d)
        except RuntimeError:
            return st
        st.update(manifest=summary(d, m) | {"dropped": m.get("dropped", {}), "sources": m.get("sources", {}),
                                            "llm": m.get("llm")},
                  ready=bool(m.get("complete")), up_to_date=bool(m.get("complete")) and m.get("signature") == signature(s))
    return st


def preview(d: str, n: int = 3) -> dict:
    """The first few records of every data file of a folder (for a look before training)."""
    p = Path(d).expanduser()
    m = read_manifest(p)
    out = {}
    rels = []
    for v in (m.get("files") or {}).values():  # {"text": [..], "chat": {"train": .., "eval": ..}, ...}
        rels += v if isinstance(v, list) else list(v.values()) if isinstance(v, dict) else [v]
    for rel in rels:
        f = (p / rel).resolve()
        if p.resolve() not in f.parents or not f.is_file():
            continue
        rows = []
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
                if len(rows) >= n:
                    break
        for r in rows:
            if isinstance(r.get("text"), str) and len(r["text"]) > 1500:
                r["text"] = r["text"][:1500] + " …"
        out[rel] = rows
    return out


# ------------------------------------------------------------------ checks on what the model writes
_REFERS = re.compile(r"(?i)\b(the|this|that|given|above|provided)\s+(text|excerpt|passage|article|document|source|snippet)\b|"
                     r"\baccording to the\b|\b(a|az|ez\s+a|ebben\s+a|fenti|megadott)\s+(szöveg|szövegben|szövegrész|cikk|cikkben|részlet|dokumentum)|"
                     r"\b(der|dieser|diesem|im)\s+(text|textabschnitt|artikel|auszug)\b")
_WORDS = re.compile(r"[^\W\d_]{4,}", re.U)


def _stems(text: str) -> set[str]:
    # a five-letter prefix is a crude stem that also works for inflected languages (Hungarian, German)
    return {w.lower()[:5] for w in _WORDS.findall(text)}


def grounded(answer: str, source: str) -> float:
    """Share of the answer's content words that occur in the source (by their five-letter stem)."""
    a = _stems(answer)
    return 1.0 if not a else len(a & _stems(source)) / len(a)


def check_pair(q: str, a: str, source: str, min_grounded: float = 0.5) -> str:
    """'' when a question-answer pair is usable, otherwise why not."""
    if len(q) < 10 or len(a) < 20:
        return "too short"
    if len(a) > 6000 or len(q) > 600:
        return "too long"
    if _REFERS.search(q) or _REFERS.search(a[:200]):
        return "refers to the excerpt"
    if grounded(a, source) < min_grounded:
        return "not in the source"
    return ""


def similar(a: str, b: str) -> float:
    x, y = _stems(a), _stems(b)
    return len(x & y) / max(1, len(x | y))


def parse_pairs(txt: str) -> list[dict]:
    """The model's JSON array of {"question", "answer"} – also with text around it or a cut-off end."""
    txt = re.sub(r"(?s)<think>.*?</think>", "", txt or "").strip()
    txt = re.sub(r"^```\w*\s*|\s*```$", "", txt)
    a, b = txt.find("["), txt.rfind("]")
    if a >= 0 and b > a:
        try:
            arr = json.loads(txt[a:b + 1])
            if isinstance(arr, list):
                return [{"q": str(x.get("question") or x.get("q") or "").strip(), "a": str(x.get("answer") or x.get("a") or "").strip()}
                        for x in arr if isinstance(x, dict)]
        except json.JSONDecodeError:
            pass
    out = []
    for q, a_ in re.findall(r'"question"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"answer"\s*:\s*"((?:[^"\\]|\\.)*)"', txt):
        try:
            out.append({"q": json.loads(f'"{q}"').strip(), "a": json.loads(f'"{a_}"').strip()})
        except json.JSONDecodeError:
            continue
    return out


def is_eval(key: str, share: float) -> bool:
    """A stable split: the same question always lands on the same side."""
    return share > 0 and int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF < share


# ------------------------------------------------------------------ the preparation
def _emit(job, **kw):
    with open(job.dir / "metrics.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"event": "prep", **kw, "t": round(time.time(), 1)}) + "\n")


def _log(job, text: str):
    with open(job.log, "a", encoding="utf-8") as f:
        f.write(text.rstrip() + "\n")


def _pieces(text: str, n: int = PIECE) -> list[str]:
    """Split at paragraph (then line or sentence) boundaries into pieces of at most ~n characters."""
    out, cur = [], ""
    for para in text.split("\n\n"):
        while len(para) > n:  # a giant paragraph: cut at a line or a sentence end
            cut = max(para.rfind("\n", 0, n), para.rfind(". ", 0, n))
            if cut <= n // 3:  # no line and no sentence ends: between two words
                cut = para.rfind(" ", 0, n)
            cut = cut + 1 if cut > n // 3 else n
            if cur.strip():
                out.append(cur.strip())
                cur = ""
            out.append(para[:cut].strip())
            para = para[cut:]
        if cur and len(cur) + len(para) + 2 > n:
            out.append(cur.strip())
            cur = ""
        cur = f"{cur}\n\n{para}" if cur else para
    if cur.strip():
        out.append(cur.strip())
    return [p for p in out if p]


def _provider(choice: dict | None = None) -> tuple[dict, str]:
    """(the connection, the model name) that does the work."""
    from .config import load
    cfg, c = load(), model_opts(choice)
    from . import rented
    if rented.is_machine(c):
        return rented.provider(c), c["model"]
    pid, name = (c["provider"], c["model"]) if c["provider"] else (cfg["active"]["provider"], cfg["active"]["model"])
    prov = next((p for p in cfg["providers"] if p["id"] == pid), None)
    if prov is None:
        raise RuntimeError(f"The model connection {pid!r} no longer exists – choose another one for Data Prep")
    return prov, name


def _llm(choice: dict | None = None):
    from .llm import LLM
    prov, name = _provider(choice)
    if prov.get("remote"):
        raise RuntimeError(f"The model starts on {prov['name']} when the data is prepared")
    return LLM(prov, name, timeout=900)


def private_sources(spec: dict) -> list[str]:
    """The sources of this computer whose text the model would read: files and knowledge bases. Web pages and Hugging
    Face datasets are public anyway; conversations become examples without the model."""
    s, q = spec["sources"], spec["quality"]
    if not (s["files"] or s["rag"]) or (q["llm"] != "all" and fmt(spec) == "text"):
        return []
    return [*s["files"], *(f"knowledge base {c}" for c in s["rag"])]


def privacy(spec: dict) -> str:
    """Why this spec must not start ("" when it may): its own files would go to a model on another computer."""
    from . import share
    spec = validate(spec)
    if spec["model"]["send_private"] or not private_sources(spec):
        return ""
    prov, _ = _provider(spec["model"])
    if share.is_local(prov):
        return ""
    if prov.get("remote"):
        return (f"Your files and knowledge bases would be sent to {prov['name']}, a rented machine. Allow it with “Send my "
                "files and knowledge bases too”, or choose a model on this computer.")
    return (f"Your files and knowledge bases would be sent to {prov.get('name') or prov['id']}, a model on another computer. "
            "Choose a model on this computer, or allow it with “Send my files and knowledge bases too”.")


async def check_model(llm=None, choice: dict | None = None) -> str:
    llm = llm or _llm(choice)
    try:
        await llm.complete([{"role": "user", "content": "Answer with OK."}], temperature=0, max_tokens=8, extra=NO_THINK)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"Flintbox's language model ({llm.model}) does not answer – start it, or choose another one in "
                           f"Settings › Models. ({e})")
    return llm.model


class _Model:
    """Flintbox's language model with the fixed instructions above and a cache in the folder."""

    def __init__(self, cache: Path, job, llm=None, parallel: int = LLM_CONC):
        self.llm = llm or _llm()
        self.parallel = parallel
        self.fails, self.broken = 0, ""  # failures in a row; why the model is given up
        self.model = self.llm.model
        self.cache, self.job = cache, job
        cache.mkdir(parents=True, exist_ok=True)
        self.sem = asyncio.Semaphore(parallel)
        self.stats = {"pieces": 0, "cached": 0, "none": 0, "fallback": 0, "chars_in": 0, "chars_out": 0, "secs": 0.0,
                      "calls": 0, "errors": 0}

    def _cached(self, kind: str, *parts: str) -> Path:
        key = hashlib.sha1("\n".join((kind, self.model, *parts)).encode()).hexdigest()
        return self.cache / f"{kind}-{key}.txt"

    @staticmethod
    def _keep(f: Path, text: str):
        """In one step: a file that a full disk or a crash cut off would be taken for the model's answer later."""
        tmp = f.with_suffix(".tmp")
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, f)
        finally:
            tmp.unlink(missing_ok=True)

    async def _ask(self, system: str, user: str, temperature: float, max_tokens: int) -> str:
        async with self.sem:
            if self.job.status != "running":
                raise asyncio.CancelledError
            if self.broken:
                raise RuntimeError(self.broken)
            t0 = time.time()
            self.stats["calls"] += 1
            work = asyncio.ensure_future(self.llm.complete([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                                           temperature=temperature, max_tokens=max_tokens, extra=NO_THINK))
            try:
                while not (await asyncio.wait({work}, timeout=0.5))[0]:
                    if self.job.status != "running":  # Stop: an answer can take minutes
                        raise asyncio.CancelledError
                r = work.result()
            except Exception as e:
                self.fails += 1
                if self.fails >= max(5, self.parallel):  # it does not answer any more: no more of the text goes by
                    self.broken = self.broken or str(e)[:300]
                raise
            finally:
                if not work.done():
                    work.cancel()
                    await asyncio.gather(work, return_exceptions=True)
                self.stats["secs"] += time.time() - t0
            self.fails = 0
            if r.get("finish_reason") == "length":  # the answer was cut off: not a finished piece, never saved as one
                self.stats["cut"] = self.stats.get("cut", 0) + 1
                raise RuntimeError("the answer was cut off at the length limit")
            return re.sub(r"(?s)<think>.*?</think>", "", r["content"] or "").strip()

    # ---- cleaning
    async def piece(self, title: str, where: str, text: str) -> str | None:
        f = self._cached("clean", CLEAN_SYSTEM, text)
        self.stats["pieces"] += 1
        self.stats["chars_in"] += len(text)
        out = f.read_text(encoding="utf-8") if f.exists() else ""
        if out.strip():
            self.stats["cached"] += 1
        else:
            try:
                out = await self._ask(CLEAN_SYSTEM, f"Source: {title} ({where})\n\n---\n{text}", 0.1,
                                      min(8000, int(len(text) / 2.2) + 300))
            except asyncio.CancelledError:
                return text
            except Exception as e:  # noqa: BLE001
                _log(self.job, f"model error on {where}: {str(e)[:200]} – keeping the rule-cleaned text")
                self.stats["fallback"] += 1
                self.stats["errors"] += 1
                return text
            if not out:  # e.g. everything went into the thoughts: no answer, so nothing is known about the text
                self.stats["fallback"] += 1
                self.stats["errors"] += 1
                return text
            # a model that starts to invent or chat instead of cleaning: keep the rule-cleaned text, and ask again next time
            if len(out) > 1.25 * len(text) + 200 or out.lower().startswith(("here is", "itt van", "here's", "sure", "certainly")):
                self.stats["fallback"] += 1
                return text
            self._keep(f, out)
        if out.strip().upper().rstrip(".") == "NONE":
            self.stats["none"] += 1
            return None
        self.stats["chars_out"] += len(out)
        return out

    async def clean(self, title: str, where: str, text: str) -> str:
        parts = await asyncio.gather(*(self.piece(title, where, p) for p in _pieces(text)))
        return "\n\n".join(p for p in parts if p)

    # ---- examples
    async def pairs(self, title: str, where: str, text: str, n: int, style: str) -> list[dict]:
        system = QA_SYSTEM.format(n=n, style=STYLES[style])
        f = self._cached("pairs", system, text)
        nothing = lambda s: re.fullmatch(r"(?:```\w*\s*)?\[\s*\]\s*(?:```)?", s.strip()) is not None  # the text gives no example  # noqa: E731
        if f.exists():
            out = f.read_text(encoding="utf-8")
            if (got := parse_pairs(out)) or nothing(out):
                self.stats["cached"] += 1
                return got
        user = f"Source: {title} ({where})\n\n---\n{text}"
        try:
            out = await self._ask(system, user, 0.3, 400 + n * (700 if style == "detailed" else 350))
            got = parse_pairs(out)
            if not got and out.strip() and not nothing(out):  # not JSON: ask once more, firmly
                out = await self._ask(system, user + "\n\n---\nReturn ONLY the JSON array.", 0.1,
                                      400 + n * (700 if style == "detailed" else 350))
                got = parse_pairs(out)
        except asyncio.CancelledError:
            return []
        except Exception as e:  # noqa: BLE001
            _log(self.job, f"model error on {where}: {str(e)[:200]}")
            self.stats["errors"] += 1
            return []
        if not got and not nothing(out):  # no answer in the asked form: not kept, so the next run asks again
            self.stats["errors"] += 1
            return []
        self._keep(f, out)
        return got

    async def judge(self, source: str, question: str, candidate: str) -> str:
        """'worse' when the answer written without the source is clearly worse than the source allows, else 'equal'
        (also when the model's verdict cannot be read: a doubtful pair is better left out)."""
        user = f"EXCERPT:\n{source}\n\nQUESTION:\n{question}\n\nCANDIDATE ANSWER:\n{candidate}"
        f = self._cached("judge", JUDGE_SYSTEM, user)
        # a word nobody asked for ("better") counts as equal: the model did answer
        verdict = lambda s: re.search(r'"verdict"\s*:\s*"(\w+)"', s.lower()) or re.search(r"\b(worse|equal)\b", s.lower())  # noqa: E731
        m = verdict(f.read_text(encoding="utf-8")) if f.exists() else None
        if m:
            self.stats["cached"] += 1
        else:
            try:
                out = await self._ask(JUDGE_SYSTEM, user, 0.0, 200)
            except asyncio.CancelledError:
                return "equal"
            except Exception as e:  # noqa: BLE001
                _log(self.job, f"model error (judging a pair): {str(e)[:200]}")
                self.stats["errors"] += 1
                return "equal"
            m = verdict(out)
            if not m:  # empty or something else: not kept, so the next run asks again
                self.stats["errors"] += 1
                return "equal"
            self._keep(f, out)
        return "worse" if m.group(1) == "worse" else "equal"

    async def rejected(self, question: str) -> str:
        f = self._cached("reject", REJECT_SYSTEM, question)
        if f.exists() and (out := f.read_text(encoding="utf-8")).strip():
            self.stats["cached"] += 1
            return out
        try:
            out = await self._ask(REJECT_SYSTEM, question, 0.7, 500)
        except asyncio.CancelledError:
            return ""
        except Exception as e:  # noqa: BLE001
            _log(self.job, f"model error (rejected answer): {str(e)[:200]}")
            self.stats["errors"] += 1
            return ""
        if out:
            self._keep(f, out)
        return out


def _sample(items: list, n: int) -> list:
    """At most n items, spread evenly over the list (n = 0: all)."""
    if not n or len(items) <= n:
        return items
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def _whole(chunks: list[str]) -> str:
    """A document from its passages in a knowledge base (rag.chunk_text), without what they repeat: the line that says where a
    passage is from, the end of the passage before, and the column names of a table that was cut."""
    text, seen, before = "", set(), ""
    for c in chunks:
        first, _, rest = c.partition("\n")
        place = re.match(r"\[(?:page|slide|sheet) [^\]\n]*\]\s*", first)
        above = first[place.end():] if place else first
        here = {m[1].strip()[:80] for m in re.finditer(r"(?m)^#{1,6}\s+(\S.*)$", c)}
        if rest and (place or above) and all(x in seen | here for x in above.split(" › ") if x):
            c = rest
        seen |= here
        glue, body = "\n\n", c
        if before:
            row = c.partition("\n")[0]
            if row.startswith("|") and row in before.split("\n"):
                c, glue = c.partition("\n")[2], "\n"
            else:
                for n in range(min(400, len(c), len(before)), 7, -1):
                    if before.endswith(c[:n]):
                        glue = "\n\n" if c[n:n + 2] == "\n\n" else ""
                        c = c[n:].lstrip("\n")
                        break
        text += (glue if text else "") + c
        before = body or before  # the whole passage: the next one can repeat more than what was new in it
    return text


def _from_knowledge(cid: str) -> list[tuple[str, str, str]]:
    """(title, path, text) of every document of a knowledge base: from the file while it is unchanged, else from the passages."""
    from . import rag
    with rag._lock:
        rows = rag.db().execute("SELECT d.id, d.title, d.path, d.mtime, k.text FROM chunks k JOIN docs d ON d.id=k.doc "
                                "WHERE k.coll=? ORDER BY k.doc, k.ord", (cid,)).fetchall()
    found: dict[int, tuple] = {}
    for doc, title, path, mtime, text in rows:
        found.setdefault(doc, (title or "", path or "", mtime, []))[3].append(text)
    out = []
    for title, path, mtime, chunks in found.values():
        text = ""
        if not path.startswith(("http://", "https://")) and not path.lower().endswith(".pdf"):  # a scan would be read for minutes again
            try:
                if abs(Path(path).stat().st_mtime - (mtime or 0)) < 1:
                    text = rag.extract_text(Path(path))
            except Exception:  # noqa: BLE001 - gone or in use: the passages are there
                pass
        out.append((title, path, text or _whole(chunks)))
    return out


async def prepare(spec: dict, out: Path, job, llm=None) -> dict:
    """Collect, clean and save the data of `spec` into `out` in the format of its training type. Returns the manifest."""
    from . import rag
    spec = validate(spec)
    src, q, ch, f_ = spec["sources"], spec["quality"], spec["chat"], fmt(spec)
    rules = q["rules"]
    out.mkdir(parents=True, exist_ok=True)
    man = {"format": FORMAT, "version": VERSION, "name": spec["name"], "created": time.time(), "complete": False,
           "training_type": spec["type"], "data_format": f_, "suits": SUITS[f_], "signature": signature(spec), "setup": spec["id"],
           "spec": {k: spec[k] for k in ("sources", "quality", "chat")}, "sources": {}, "dropped": {}, "counts": {},
           "files": {"text": []}}
    dd = textclean.Dedupe() if q["dedupe"] else None
    model = None
    if needs_model(spec):
        model = _Model(out / "cache" / "llm", job, llm or _llm(spec["model"]), spec["model"]["parallel"])
        job.phase("checking the language model")
        check = asyncio.ensure_future(check_model(model.llm))
        while not (await asyncio.wait({check}, timeout=0.5))[0]:
            if job.status != "running":  # Stop: a busy server can take minutes
                check.cancel()
                await asyncio.gather(check, return_exceptions=True)
                return man
        check.result()
        man["model"] = model.model
        _log(job, f"language model: {model.model}, {model.parallel} at a time"
             + (f" – cleaning {'web pages' if q['llm'] == 'web' else 'all text'}" if q["llm"] != "off" else "")
             + (f" – writing {FORMATS[f_]}" if f_ != "text" else ""))
    # only now, with a model that answers, the finished data of an earlier run goes
    for sub in ("text", "raw"):
        (out / sub).mkdir(exist_ok=True)
    for old in ("chat", "preference"):  # a folder prepared before in another format
        for f in (out / old).glob("*.jsonl") if (out / old).exists() else []:
            f.unlink()
    _write_json(out / MANIFEST, man)  # not complete yet: marks the folder as ours, so a stopped run can be started again

    def drop(why: str, n: int = 1):
        man["dropped"][why] = man["dropped"].get(why, 0) + n

    def stopped() -> bool:
        if model and model.broken:  # finished pieces are in the cache: preparing again continues from there
            raise RuntimeError(f"The model stopped answering ({model.broken}). Nothing that was finished is lost: start "
                               "the model, then prepare again.")
        return job.status != "running"

    async def finish(items: list[tuple[str, str, str]], by_model: bool) -> list[str]:
        """Model (optional, several at a time) -> rules -> duplicates of (text, title, where). '' when a document does not stay.
        Duplicates go in the order of the documents, not of the answers: the same sources give the same data every time."""
        async def cleaned(text: str, title: str, where: str) -> str:
            return await model.clean(title, where, text) if by_model and model and len(text) >= max(40, q["min_chars"] // 2) else text
        return [settle(text, new) for (text, _, _), new in zip(items, await asyncio.gather(*(cleaned(*x) for x in items)))]

    def settle(before: str, text: str) -> str:
        if text is not before and not text.strip():
            drop("no content (model)")
            return ""
        if rules:
            text, why = textclean.clean(text, q)
            if why:
                drop(why)
                return ""
        elif len(text.strip()) < 40:
            drop("short")
            return ""
        if dd is not None:
            text = dd(text)
            if len(text) < max(40, q["min_chars"] // 2):
                drop("duplicate")
                return ""
        return text

    docs: list[dict] = []  # the cleaned local and web documents (the examples are written from them)

    # ---- 1. files, folders and knowledge bases
    local = []
    for s in src["files"]:
        found = False
        for f in rag._iter_files(s):
            found = True
            try:
                local.append((f.name, str(f), await asyncio.to_thread(rag.extract_text, f)))
            except Exception as e:  # noqa: BLE001
                drop("unreadable file")
                _log(job, f"{f}: cannot be read ({str(e)[:200]})")
        if not found:
            p = Path(s).expanduser()
            why = "not found" if not p.exists() else "no file in it that can be read" if p.is_dir() else rag._refused(p) or "cannot be read"
            drop("missing file" if not p.exists() else "unreadable file")
            _log(job, f"{s}: not used, {why}")
    for cid in src["rag"]:
        local += await asyncio.to_thread(_from_knowledge, cid)
    if local:
        job.phase(f"cleaning {len(local)} local documents")
        n = c = 0
        t0 = time.time()
        with (out / "text" / "local.jsonl").open("w", encoding="utf-8") as fh:
            step = model.parallel * 2 if model and q["llm"] == "all" else 10
            for i in range(0, len(local), step):
                if stopped():
                    return man
                part = local[i:i + step]
                res = await finish([(textclean.normalize(text), title, path) for title, path, text in part], q["llm"] == "all")
                for (title, path, _), t in zip(part, res):
                    if t:
                        rec = {"text": t, "source": "local", "title": title, "path": path}
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        docs.append(rec)
                        n, c = n + 1, c + len(t)
                done = i + len(part)
                _emit(job, stage="local", done=done, total=len(local), docs=n, chars=c, llm=model and model.stats,
                      eta_s=int((time.time() - t0) / done * (len(local) - done)))
        man["sources"]["local"] = {"docs": n, "chars": c, "read": len(local)}
        man["files"]["text"].append("text/local.jsonl")

    # ---- 2. web sites: crawl everything, strip site-wide boilerplate, then clean page by page
    if src["urls"]:
        pages = []
        with (out / "raw" / "web.jsonl").open("w", encoding="utf-8") as raw:
            for s in src["urls"]:
                job.phase(f"crawling {s['url']}")
                _log(job, f"crawling {s['url']} (depth {'unlimited' if s['depth'] < 0 else s['depth']}, at most {s['max_pages']} pages)")
                n0 = len(pages)
                cst: dict = {}
                try:
                    async for url, title, text in rag.crawl(s["url"], depth=s["depth"], max_pages=s["max_pages"],
                                                            should_stop=stopped, stats=cst):
                        pages.append((url, title, textclean.normalize(text)))
                        raw.write(json.dumps({"url": url, "title": title, "text": text}, ensure_ascii=False) + "\n")
                        if len(pages) % 5 == 0:
                            _emit(job, stage="crawl", site=s["url"], pages=len(pages) - n0, total_pages=len(pages))
                except Exception as e:  # noqa: BLE001
                    _log(job, f"{s['url']}: {e}")
                fails = ", ".join(f"{k} ×{v}" for k, v in sorted(cst.items()))
                _log(job, f"{s['url']}: {len(pages) - n0} pages" + (f" (not downloaded: {fails})" if fails else ""))
                if len(pages) == n0 and any(k in cst for k in ("HTTP 401", "HTTP 403", "HTTP 429")):
                    _log(job, f"{s['url']}: the site refuses automated downloads – add its pages as files, or use a "
                              "Hugging Face dataset of it (Wikipedia: wikimedia/wikipedia)")
                if stopped():
                    return man
        bp = textclean.Boilerplate()
        if rules:
            for url, _t, text in pages:
                bp.add(urlsplit(url).netloc, text)
        job.phase(f"cleaning {len(pages)} web pages" + (" with the language model" if q["llm"] != "off" else ""))
        n = c = 0
        t0 = time.time()
        with (out / "text" / "web.jsonl").open("w", encoding="utf-8") as fh:
            batch = []

            async def flush():
                nonlocal n, c
                res = await finish([(t, ti, u) for u, ti, t in batch], q["llm"] != "off")
                for (u, ti, _), t in zip(batch, res):
                    if t:
                        rec = {"text": t, "source": "web", "title": ti, "url": u}
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        docs.append(rec)
                        n, c = n + 1, c + len(t)
                batch.clear()
            for i, (url, title, text) in enumerate(pages):
                if stopped():
                    return man
                if rules:
                    text = bp.strip(urlsplit(url).netloc, text)
                batch.append((url, title, text))
                if len(batch) >= (model.parallel * 2 if model and q["llm"] != "off" else 50):
                    await flush()
                    el = time.time() - t0
                    _emit(job, stage="web", done=i + 1, total=len(pages), docs=n, chars=c,
                          eta_s=int(el / (i + 1) * (len(pages) - i - 1)), llm=model and model.stats)
            await flush()
        _emit(job, stage="web", done=len(pages), total=len(pages), docs=n, chars=c, llm=model and model.stats)
        man["sources"]["web"] = {"docs": n, "chars": c, "pages": len(pages), "sites": [s["url"] for s in src["urls"]]}
        man["files"]["text"].append("text/web.jsonl")

    # ---- 3. Hugging Face datasets (streamed in the training environment)
    hf_ready: list[dict] = []  # rows that are chat examples already
    if src["hf_list"]:
        if not train.env_python().exists():
            raise RuntimeError("Hugging Face datasets need the training environment (Flintbox Model Builder › Adapt a model › Training environment)")
        budget, hf_chat = int(src["hf_tokens"] * 4.2), out / "hf_chat.jsonl"
        job.phase(f"downloading Hugging Face data (~{src['hf_tokens'] / 1e6:.0f}M tokens)")
        hspec = {"datasets": src["hf_list"], "chars": budget, "out": str(out / "text" / "hf.jsonl"),
                 "progress": str(out / "hf_progress.json"), "quality": q, **({"examples": str(hf_chat)} if f_ != "text" else {})}
        (out / "hf_spec.json").write_text(json.dumps(hspec, ensure_ascii=False), encoding="utf-8")
        (out / "hf_progress.json").unlink(missing_ok=True)
        with open(job.log, "ab") as fh:
            job.proc = await asyncio.create_subprocess_exec(str(train.env_python()), str(HF_SCRIPT), str(out / "hf_spec.json"),
                                                            stdout=fh, stderr=asyncio.subprocess.STDOUT,
                                                            stdin=asyncio.subprocess.DEVNULL, env=train._child_env(),
                                                            **({"creationflags": 0x08000000} if train.IS_WIN else {}))
            while job.proc.returncode is None:
                try:
                    await asyncio.wait_for(job.proc.wait(), 3)
                except asyncio.TimeoutError:
                    pass
                try:
                    p = json.loads((out / "hf_progress.json").read_text(encoding="utf-8"))
                    _emit(job, stage="hf", docs=p["docs"], chars=p["chars"], target=p["target"], by=p.get("by"))
                except Exception:  # noqa: BLE001
                    pass
        if stopped():
            return man
        if job.proc.returncode:
            raise RuntimeError("Downloading the Hugging Face data failed – see the log")
        p = json.loads((out / "hf_progress.json").read_text(encoding="utf-8"))
        for k, v in (p.get("dropped") or {}).items():
            drop(k, v)
        ready = p.get("examples") or {}
        if f_ != "text":
            with hf_chat.open(encoding="utf-8") as fh:
                hf_ready = [json.loads(line) for line in fh]
            hf_chat.unlink(missing_ok=True)
            for k, v in ready.items():
                _log(job, f"{k}: {v:,} questions with answers, taken as chat examples as they are")
            for k in (p.get("by") or {}):
                if k not in ready and docs:
                    _log(job, f"{k} has no question and answer columns: it is only in the cleaned text, not in the chat examples")
        p["failed"] = {k: v for k, v in (p.get("failed") or {}).items() if k not in ready}  # its text column was wrong, its examples are here
        for k, v in p["failed"].items():
            _log(job, f"{k} could not be used: {v}")
        if p.get("failed") and not p["docs"] and not ready:
            raise RuntimeError("No text came from Hugging Face. " + " ".join(f"{k}: {v}" for k, v in p["failed"].items()))
        man["sources"]["hf"] = {"docs": p["docs"], "chars": p["chars"], "by": p.get("by"), "failed": p.get("failed") or {}, "datasets": src["hf_list"]}
        man["files"]["text"].append("text/hf.jsonl")
        if f_ != "text" and not docs:  # only Hugging Face text: write the examples from (a sample of) it
            with (out / "text" / "hf.jsonl").open(encoding="utf-8") as fh:
                for i, line in enumerate(fh):
                    if i >= 2000:
                        break
                    r = json.loads(line)
                    if r.get("dataset") in ready:  # it brought its own examples
                        continue
                    docs.append({"text": r["text"], "source": "hf", "title": r.get("dataset", ""), "dataset": r.get("dataset", "")})

    chars = sum(v.get("chars", 0) for v in man["sources"].values())
    man["counts"]["text_docs"] = sum(v.get("docs", 0) for v in man["sources"].values())
    if f_ == "text" and not man["counts"]["text_docs"]:
        raise RuntimeError("No text was left after cleaning – see the log and the sources")

    # ---- 4. chat examples (and preference pairs) written by the model from the cleaned text
    conv = []  # Flintbox conversations: chat examples as they are (one per request), nothing for the model to write
    for sid in src["sessions"]:
        try:
            conv += [(sid, ex) for ex in train._session_examples(sid, src["session_tools"], True)]
        except Exception as e:  # noqa: BLE001 – a deleted conversation
            _log(job, f"conversation {sid}: {e}")
    if src["sessions"]:
        man["sources"]["conversations"] = {"docs": len(conv), "chars": 0, "sessions": len(src["sessions"])}
        if f_ == "text":
            _log(job, "conversations become chat examples – a text folder does not use them")
    if f_ != "text":
        if not docs and not conv and not hf_ready:
            raise RuntimeError("No text was left after cleaning – nothing to write examples from")
        pieces = [(d, p) for d in docs for p in _pieces(d["text"], QA_PIECE) if len(p) >= 200]
        pieces = _sample(pieces, ch["max_pieces"])
        job.phase(f"writing examples from {len(pieces)} pieces of text")
        (out / "chat").mkdir(exist_ok=True)
        if f_ == "preference":
            (out / "preference").mkdir(exist_ok=True)
        files = {"train": (out / "chat" / "train.jsonl").open("w", encoding="utf-8"),
                 "eval": (out / "chat" / "eval.jsonl").open("w", encoding="utf-8")}
        pref = ({"train": (out / "preference" / "train.jsonl").open("w", encoding="utf-8"),
                 "eval": (out / "preference" / "eval.jsonl").open("w", encoding="utf-8")} if f_ == "preference" else {})
        cnt = {"chat_train": 0, "chat_eval": 0, "pref_train": 0, "pref_eval": 0, "pieces": len(pieces)}
        seen: set[bytes] = set()
        sysm = [{"role": "system", "content": ch["system"]}] if ch["system"] else []
        t0 = time.time()

        async def one(d: dict, piece: str):
            where = d.get("url") or d.get("path") or d.get("dataset") or ""
            got = await model.pairs(d.get("title", ""), where, piece, ch["pairs"], ch["style"])
            if not got:
                drop("no examples (model)")
            ok = []
            for p in got[:ch["pairs"] + 1]:
                why = check_pair(p["q"], p["a"], piece)
                if not why:
                    k = textclean._key(p["q"])
                    if k in seen:
                        why = "duplicate question"
                    seen.add(k)
                if why:
                    drop(f"example: {why}")
                    continue
                rej = ""
                if f_ == "preference":
                    rej = (await model.rejected(p["q"])).strip()
                    if len(rej) < 20 or similar(rej, p["a"]) > 0.6:
                        drop("pair: rejected answer too close or empty")
                        rej = ""
                    elif await model.judge(piece, p["q"], rej) != "worse":
                        drop("pair: answer without the text is as good")
                        rej = ""
                ok.append((p, rej))
            return d, where, ok

        def write(d, where, ok):
            meta = {"source": d["source"], "title": d.get("title", ""),
                    **({"url": d["url"]} if d.get("url") else {}), **({"path": d["path"]} if d.get("path") else {}),
                    **({"dataset": d["dataset"]} if d.get("dataset") else {})}
            for p, rej in ok:
                side = "eval" if is_eval(p["q"], ch["eval_share"]) else "train"
                user = [{"role": "user", "content": p["q"]}]
                files[side].write(json.dumps({"messages": sysm + user + [{"role": "assistant", "content": p["a"]}],
                                              "meta": meta}, ensure_ascii=False) + "\n")
                cnt[f"chat_{side}"] += 1
                if rej:
                    pref[side].write(json.dumps({"prompt": sysm + user, "chosen": [{"role": "assistant", "content": p["a"]}],
                                                 "rejected": [{"role": "assistant", "content": rej}], "meta": meta},
                                                ensure_ascii=False) + "\n")
                    cnt[f"pref_{side}"] += 1
        try:
            step = (model.parallel if model else LLM_CONC) * 2  # no model: conversations only
            for i in range(0, len(pieces), step):
                if stopped():
                    return man
                for d, where, ok in await asyncio.gather(*(one(d, p) for d, p in pieces[i:i + step])):
                    write(d, where, ok)
                done = min(len(pieces), i + step)
                el = time.time() - t0
                _emit(job, stage="examples", done=done, total=len(pieces), examples=cnt["chat_train"] + cnt["chat_eval"],
                      pairs=cnt["pref_train"] + cnt["pref_eval"], eta_s=int(el / done * (len(pieces) - done)), llm=model.stats)
        finally:
            for fh in [*files.values(), *pref.values()]:
                fh.close()
        if stopped():
            return man
        with (out / "chat" / "train.jsonl").open("a", encoding="utf-8") as ft, (out / "chat" / "eval.jsonl").open("a", encoding="utf-8") as fe:
            for sid, ex in conv:
                key = json.dumps(ex["messages"][:2], ensure_ascii=False)
                side = "eval" if is_eval(key, ch["eval_share"]) else "train"
                msgs = ex["messages"] if ex["messages"][0].get("role") == "system" or not sysm else sysm + ex["messages"]
                (fe if side == "eval" else ft).write(json.dumps({"messages": msgs, **({"tools": ex["tools"]} if ex.get("tools") else {}),
                                                                "meta": {"source": "conversation", "session": sid}}, ensure_ascii=False) + "\n")
                cnt[f"chat_{side}"] += 1
            for r in hf_ready:
                ask = next(m["content"] for m in r["messages"] if m["role"] == "user")
                k = textclean._key(ask)
                if k in seen:
                    drop("example: duplicate question")
                    continue
                seen.add(k)
                side = "eval" if is_eval(ask, ch["eval_share"]) else "train"
                msgs = sysm + [m for m in r["messages"] if m["role"] != "system"] if sysm else r["messages"]
                (fe if side == "eval" else ft).write(json.dumps({"messages": msgs, "meta": {"source": "hf", "dataset": r["dataset"]}}, ensure_ascii=False) + "\n")
                cnt[f"chat_{side}"] += 1
        cnt["conversations"], cnt["hf_examples"] = len(conv), len(hf_ready)
        man["counts"].update(cnt)
        man["files"]["chat"] = {"train": "chat/train.jsonl", "eval": "chat/eval.jsonl"}
        if f_ == "preference":
            man["files"]["preference"] = {"train": "preference/train.jsonl", "eval": "preference/eval.jsonl"}
        if not cnt["chat_train"] + cnt["chat_eval"]:
            raise RuntimeError("The model wrote no usable examples – see the log and the removed counts")
    if model:
        man["llm"] = model.stats
        if stopped():  # given up during the last batch
            return man
        if model.stats["errors"]:
            _log(job, f"{model.stats['errors']} model answers failed or were cut off; those pieces kept the rule-cleaned "
                      "text or gave no examples. Prepare again to try them once more.")

    man.update(complete=True, chars=chars, tokens_est=textclean.est_tokens(chars), docs=man["counts"]["text_docs"])
    _write_json(out / MANIFEST, man)
    register(out, man)
    c = man["counts"]
    _log(job, f"prepared {man['docs']:,} documents, {chars:,} characters (~{man['tokens_est']:,} tokens) in {out}")
    if f_ != "text":
        _log(job, f"chat examples: {c['chat_train']:,} train, {c['chat_eval']:,} eval"
             + (f"; preference pairs: {c['pref_train']:,} train, {c['pref_eval']:,} eval" if f_ == "preference" else ""))
    if man["dropped"]:
        _log(job, "removed: " + ", ".join(f"{k} {v:,}" for k, v in sorted(man["dropped"].items())))
    return man


def needs_model(spec: dict) -> bool:
    src = spec["sources"]
    return bool(src["files"] or src["rag"] or src["urls"] or src["hf_list"]) and (spec["quality"]["llm"] != "off" or fmt(spec) != "text")


def start(spec: dict) -> train.Job:
    """Prepare a spec as a job."""
    from . import rented
    spec = validate(spec)
    on_machine = rented.is_machine(spec["model"]) and needs_model(spec)
    if on_machine:
        rented.provider(spec["model"])  # says what is missing before anything starts
    if not has_sources(spec):
        raise RuntimeError("Add a source first: a web site, files, a knowledge base or a Hugging Face dataset")
    if why := privacy(spec):
        raise RuntimeError(why)
    out = folder(spec)
    if out.exists() and any(out.iterdir()) and not (out / MANIFEST).exists() and not (out / "cache" / "llm").exists():
        raise RuntimeError(f"{out} is not empty and is not a Data Prep folder – choose an empty or new folder")
    for j in train.JOBS_LIVE.values():
        if _busy(j):
            raise RuntimeError("Data is already being prepared – wait for it or stop it" if j.status == "running" else
                               "The preparation that was stopped is still ending. Try again in a moment.")
    job = train.Job("dataprep", {"name": spec["name"], "base_model": TYPES[spec["type"]]["label"], "out_dir": str(out),
                                 "type": spec["type"], **({"on_machine": True} if on_machine else {})})
    train.JOBS_LIVE[job.id] = job

    async def run():
        try:
            if on_machine:
                async with rented.language_model(job, spec["model"]) as llm:
                    await prepare(spec, out, job, llm=llm)
            else:
                await prepare(spec, out, job)
            if job.status == "running":
                job.status = "done"
        except Exception as e:  # noqa: BLE001
            _log(job, f"ERROR: {e}")
            if job.status == "running":
                job.status = "failed"
                job.cfg["error"] = str(e)
        job.ended = time.time()
        job.save()

    job.task = asyncio.create_task(run())
    return job


def jobs() -> list[dict]:
    return train.list_jobs("dataprep")

