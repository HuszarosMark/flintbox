"""Flintbox LLM Builder – training data preparation.

Collects the training text of a design from every source, cleans it and saves all of it into a folder:
  sources   your files and folders, Flintbox RAG knowledge bases, web sites (crawled completely, like Flintbox RAG does),
            any number of Hugging Face datasets (mixed by weight)
  rules     textclean: normalising, page furniture, site-wide boilerplate (menus, footers), short / garbled pages,
            duplicate documents and repeated paragraphs
  model     optional: Flintbox's own language model rewrites each web page (or every document) into clean running text,
            keeping the content word for word and dropping what is not content; it answers NONE for useless pages.
            Results are cached per piece in the folder, so a stopped preparation continues where it was.

The folder:
  data/local.jsonl  data/web.jsonl  data/hf.jsonl   {"text", "source", "title", "url" | "path" | "dataset"}
  raw/web.jsonl     the crawled pages before cleaning
  cache/llm/        the model's answers
  manifest.json     sources, counts, what was removed and why, the design signature
The build reads this folder when it matches the design; the language model is not running during training, so the
model-based cleaning can only happen here, before the build.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import textclean, train

HF_SCRIPT = Path(__file__).parent / "hf_export.py"
MANIFEST = "manifest.json"
PIECE = 6000  # characters per model call (about 1.5k tokens in, the same out)
LLM_CONC = 2

CLEAN_SYSTEM = """You prepare text for training a language model. You get the automatically extracted text of one web page or document (or a part of it). It may contain menus, cookie notices, link lists, share buttons, footers, ads and lines broken in the middle of sentences.

Return ONLY the real content, cleaned:
- keep every sentence of the main content word for word, in its original language
- remove navigation, menus, breadcrumbs, cookie and privacy notices, ads, share / like / follow buttons, login prompts, comment-form text, "related articles" lists, footers and copyright lines
- join lines broken in the middle of a sentence; separate paragraphs with one empty line; keep headings on their own line; write list items as "- item"
- do not summarise, shorten, translate, explain, comment or add anything; no markdown apart from "- " lists
If there is no real content (only a menu, a login or error page, a list of links), answer exactly: NONE"""


# ------------------------------------------------------------------ design -> what to prepare
def quality_opts(data: dict) -> dict:
    q = {"rules": True, "dedupe": True, "min_chars": 200, "llm": "off", **(data.get("quality") or {})}
    q["min_chars"] = max(0, int(q.get("min_chars") or 0))
    if q["llm"] not in ("off", "web", "all"):
        q["llm"] = "off"
    return q


def urls(data: dict) -> list[dict]:
    out = []
    seen = set()
    for u in data.get("urls") or []:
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
            mx = int(u.get("max_pages") or 500)
        except (TypeError, ValueError):
            mx = 500
        out.append({"url": url, "depth": depth, "max_pages": max(1, mx)})
    return out


def hf_list(data: dict) -> list[dict]:
    raw = [{"name": d} if isinstance(d, str) else d for d in (data.get("hf_list") or [])]
    out = [d for d in raw if isinstance(d, dict) and d.get("name") and d.get("use", True)]
    old = data.get("hf") or {}
    if not out and old.get("use") and old.get("name"):
        out = [{**old, "weight": 1}]
    return [{k: d.get(k) or "" for k in ("name", "config", "field", "split")} | {"field": d.get("field") or "text"}
            | {"weight": float(1 if d.get("weight") is None else d.get("weight") or 0)}
            for d in out]


def signature(data: dict) -> str:
    """What decides the prepared text: the sources and the cleaning settings (not the folder, not the token target)."""
    sig = {"files": sorted(data.get("files") or []), "rag": sorted(data.get("rag") or []), "urls": urls(data),
           "hf": hf_list(data), "quality": quality_opts(data)}
    return hashlib.sha1(json.dumps(sig, sort_keys=True).encode()).hexdigest()[:16]


def default_dir(name: str) -> Path:
    return train.TRAIN_DIR / "prepared" / train._safe(name or "flintbox-mini")


def folder(design: dict) -> Path:
    p = ((design.get("data") or {}).get("prep") or {}).get("dir") or ""
    return Path(p).expanduser() if p else default_dir(design.get("name", ""))


def status(design: dict) -> dict:
    d = folder(design)
    st = {"dir": str(d), "ready": False, "up_to_date": False, "running": None}
    for j in train.JOBS_LIVE.values():
        if j.kind == "dataprep" and j.status == "running" and j.cfg.get("out_dir") == str(d):
            st["running"] = j.id
    mf = d / MANIFEST
    if mf.exists():
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return st
        st.update(manifest=m, ready=bool(m.get("complete")),
                  up_to_date=bool(m.get("complete")) and m.get("signature") == signature(design.get("data") or {}))
    return st


def needs_model(design: dict) -> bool:
    return quality_opts(design.get("data") or {})["llm"] != "off"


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


class _Cleaner:
    """Flintbox's language model as a text cleaner, with a cache in the folder."""

    def __init__(self, cache: Path, job):
        from .config import get_provider, load
        from .llm import LLM
        cfg = load()
        prov = get_provider(cfg, cfg["active"]["provider"])
        self.llm = LLM(prov, cfg["active"]["model"], timeout=900)
        self.model = self.llm.model
        self.cache, self.job = cache, job
        cache.mkdir(parents=True, exist_ok=True)
        self.sem = asyncio.Semaphore(LLM_CONC)
        self.stats = {"pieces": 0, "cached": 0, "none": 0, "fallback": 0, "chars_in": 0, "chars_out": 0, "secs": 0.0}

    async def check(self):
        try:
            await self.llm.complete([{"role": "user", "content": "Answer with OK."}], temperature=0, max_tokens=8,
                                    extra={"chat_template_kwargs": {"enable_thinking": False}})
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"Flintbox's language model ({self.model}) does not answer – start it, or turn the "
                               f"model-based cleaning off. ({e})")

    async def piece(self, title: str, where: str, text: str) -> str | None:
        key = hashlib.sha1((self.model + "\n" + CLEAN_SYSTEM + "\n" + text).encode()).hexdigest()
        f = self.cache / f"{key}.txt"
        self.stats["pieces"] += 1
        self.stats["chars_in"] += len(text)
        if f.exists():
            out = f.read_text(encoding="utf-8")
            self.stats["cached"] += 1
        else:
            async with self.sem:
                if self.job.status != "running":
                    return text
                t0 = time.time()
                try:
                    r = await self.llm.complete(
                        [{"role": "system", "content": CLEAN_SYSTEM},
                         {"role": "user", "content": f"Source: {title} ({where})\n\n---\n{text}"}],
                        temperature=0.1, max_tokens=min(8000, int(len(text) / 2.2) + 300),
                        extra={"chat_template_kwargs": {"enable_thinking": False}})
                    out = re.sub(r"(?s)<think>.*?</think>", "", r["content"] or "").strip()
                except Exception as e:  # noqa: BLE001
                    _log(self.job, f"model error on {where}: {str(e)[:200]} – keeping the rule-cleaned text")
                    self.stats["fallback"] += 1
                    return text
                self.stats["secs"] += time.time() - t0
            # a model that starts to invent or chat instead of cleaning: keep the rule-cleaned text
            if len(out) > 1.25 * len(text) + 200 or out.lower().startswith(("here is", "itt van", "here's", "sure")):
                self.stats["fallback"] += 1
                out = text
            f.write_text(out, encoding="utf-8")
        if out.strip().upper().rstrip(".") == "NONE":
            self.stats["none"] += 1
            return None
        self.stats["chars_out"] += len(out)
        return out

    async def doc(self, title: str, where: str, text: str) -> str:
        parts = await asyncio.gather(*(self.piece(title, where, p) for p in _pieces(text)))
        return "\n\n".join(p for p in parts if p)


async def prepare(design: dict, out: Path, job, use_model: bool = True, include_hf: bool = True,
                  target_tokens: int = 0) -> dict:
    """Collect, clean and save the training text of `design` into `out`. Returns the manifest."""
    from . import rag
    data = design.get("data") or {}
    q = quality_opts(data)
    rules, model_scope = q["rules"], (q["llm"] if use_model else "off")
    out.mkdir(parents=True, exist_ok=True)
    (out / "data").mkdir(exist_ok=True)
    (out / "raw").mkdir(exist_ok=True)
    (out / MANIFEST).unlink(missing_ok=True)
    man = {"version": 1, "created": time.time(), "signature": signature(data), "complete": False, "quality": q,
           "sources": {}, "dropped": {}, "files": []}
    dd = textclean.Dedupe() if q["dedupe"] else None
    cleaner = None
    if model_scope != "off":
        cleaner = _Cleaner(out / "cache" / "llm", job)
        job.phase("checking the language model")
        await cleaner.check()
        man["model"] = cleaner.model
        _log(job, f"model-based cleaning with {cleaner.model} ({'web pages' if model_scope == 'web' else 'all text'})")

    def drop(why: str):
        man["dropped"][why] = man["dropped"].get(why, 0) + 1

    def stopped() -> bool:
        return job.status != "running"

    async def finish(text: str, title: str, where: str, by_model: bool) -> str:
        """Model (optional) -> rules -> duplicates. '' when the document does not stay."""
        if by_model and cleaner and len(text) >= max(40, q["min_chars"] // 2):
            text = await cleaner.doc(title, where, text)
            if not text.strip():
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

    # ---- 1. files, folders and knowledge bases
    local = []
    for src in data.get("files") or []:
        for f in rag._iter_files(src):
            try:
                local.append((f.name, str(f), await asyncio.to_thread(rag.extract_text, f)))
            except Exception:  # noqa: BLE001
                continue
    for cid in data.get("rag") or []:
        with rag._lock:
            rows = rag.db().execute("SELECT d.id, d.title, d.path, k.text FROM chunks k JOIN docs d ON d.id=k.doc "
                                    "WHERE k.coll=? ORDER BY k.doc, k.ord", (cid,)).fetchall()
        cur, buf, meta = None, [], ("", "")
        for doc, title, path, text in rows:
            if doc != cur and buf:
                local.append((meta[0], meta[1], "\n".join(buf)))
                buf = []
            cur, meta = doc, (title or "", path or "")
            buf.append(text)
        if buf:
            local.append((meta[0], meta[1], "\n".join(buf)))
    if local:
        job.phase(f"cleaning {len(local)} local documents")
        n = c = 0
        with (out / "data" / "local.jsonl").open("w", encoding="utf-8") as fh:
            for i, (title, path, text) in enumerate(local):
                if stopped():
                    return man
                t = await finish(textclean.normalize(text), title, path, model_scope == "all")
                if t:
                    fh.write(json.dumps({"text": t, "source": "local", "title": title, "path": path}, ensure_ascii=False) + "\n")
                    n, c = n + 1, c + len(t)
                if i % 10 == 0:
                    _emit(job, stage="local", done=i + 1, total=len(local), docs=n, chars=c, llm=cleaner and cleaner.stats)
        man["sources"]["local"] = {"docs": n, "chars": c, "read": len(local)}
        man["files"].append("data/local.jsonl")

    # ---- 2. web sites: crawl everything, strip site-wide boilerplate, then clean page by page
    sites = urls(data)
    if sites:
        pages = []
        with (out / "raw" / "web.jsonl").open("w", encoding="utf-8") as raw:
            for s in sites:
                job.phase(f"crawling {s['url']}")
                _log(job, f"crawling {s['url']} (depth {'unlimited' if s['depth'] < 0 else s['depth']}, at most {s['max_pages']} pages)")
                n0 = len(pages)
                try:
                    async for url, title, text in rag.crawl(s["url"], depth=s["depth"], max_pages=s["max_pages"],
                                                            should_stop=stopped):
                        pages.append((url, title, textclean.normalize(text)))
                        raw.write(json.dumps({"url": url, "title": title, "text": text}, ensure_ascii=False) + "\n")
                        if len(pages) % 5 == 0:
                            _emit(job, stage="crawl", site=s["url"], pages=len(pages) - n0, total_pages=len(pages))
                except Exception as e:  # noqa: BLE001
                    _log(job, f"{s['url']}: {e}")
                _log(job, f"{s['url']}: {len(pages) - n0} pages")
                if stopped():
                    return man
        bp = textclean.Boilerplate()
        if rules:
            for url, _t, text in pages:
                bp.add(urlsplit(url).netloc, text)
        job.phase(f"cleaning {len(pages)} web pages" + (" with the language model" if cleaner else ""))
        n = c = 0
        t0 = time.time()
        with (out / "data" / "web.jsonl").open("w", encoding="utf-8") as fh:
            batch = []

            async def flush():
                nonlocal n, c
                res = await asyncio.gather(*(finish(t, ti, u, model_scope != "off") for u, ti, t in batch))
                for (u, ti, _), t in zip(batch, res):
                    if t:
                        fh.write(json.dumps({"text": t, "source": "web", "title": ti, "url": u}, ensure_ascii=False) + "\n")
                        n, c = n + 1, c + len(t)
                batch.clear()
            for i, (url, title, text) in enumerate(pages):
                if stopped():
                    return man
                if rules:
                    text = bp.strip(urlsplit(url).netloc, text)
                batch.append((url, title, text))
                if len(batch) >= (LLM_CONC * 2 if cleaner else 50):
                    await flush()
                    el = time.time() - t0
                    _emit(job, stage="web", done=i + 1, total=len(pages), docs=n, chars=c,
                          eta_s=int(el / (i + 1) * (len(pages) - i - 1)), llm=cleaner and cleaner.stats)
            await flush()
        _emit(job, stage="web", done=len(pages), total=len(pages), docs=n, chars=c, llm=cleaner and cleaner.stats)
        man["sources"]["web"] = {"docs": n, "chars": c, "pages": len(pages), "sites": [s["url"] for s in sites]}
        man["files"].append("data/web.jsonl")
    if cleaner:
        man["llm"] = cleaner.stats

    # ---- 3. Hugging Face datasets (streamed in the training environment)
    hfl = hf_list(data)
    if hfl and include_hf:
        if not train.env_python().exists():
            raise RuntimeError("Hugging Face datasets need the training environment (Flintbox LoRA › Training › Install)")
        have = sum(v.get("chars", 0) for v in man["sources"].values())
        budget = max(5_000_000, int((target_tokens or 50_000_000) * 4.2) - have)
        job.phase(f"downloading Hugging Face data (~{textclean.est_tokens(budget) / 1e6:.0f}M tokens)")
        spec = {"datasets": hfl, "chars": budget, "out": str(out / "data" / "hf.jsonl"),
                "progress": str(out / "hf_progress.json"), "quality": q}
        (out / "hf_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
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
            man["dropped"][k] = man["dropped"].get(k, 0) + v
        man["sources"]["hf"] = {"docs": p["docs"], "chars": p["chars"], "by": p.get("by"), "datasets": hfl}
        man["files"].append("data/hf.jsonl")
        man["hf_included"] = True

    chars = sum(v.get("chars", 0) for v in man["sources"].values())
    man.update(complete=True, chars=chars, tokens_est=textclean.est_tokens(chars), docs=sum(v.get("docs", 0) for v in man["sources"].values()))
    (out / MANIFEST).write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")
    _log(job, f"prepared {man['docs']:,} documents, {chars:,} characters (~{man['tokens_est']:,} tokens) in {out}")
    if man["dropped"]:
        _log(job, "removed: " + ", ".join(f"{k} {v:,}" for k, v in sorted(man["dropped"].items())))
    return man


def start(design: dict) -> train.Job:
    """Prepare the data of a design as a job (the language model may run: nothing trains at the same time)."""
    from . import builder
    if builder.building():
        raise RuntimeError("A model is training – prepare the data before or after the build")
    data = design.get("data") or {}
    if not (data.get("files") or data.get("rag") or urls(data) or hf_list(data)):
        raise RuntimeError("Add some training text first")
    out = folder(design)
    for j in train.JOBS_LIVE.values():
        if j.kind == "dataprep" and j.status == "running":
            raise RuntimeError("Data is already being prepared")
    target = int((design.get("train") or {}).get("tokens") or 0)
    if not target:
        try:
            target = builder.advise(builder.validate(design), builder.hardware()["detected"])["current"]["tokens"]
        except Exception:  # noqa: BLE001
            target = 50_000_000
    job = train.Job("dataprep", {"name": design.get("name", ""), "base_model": "data", "out_dir": str(out),
                                 "target_tokens": target})
    train.JOBS_LIVE[job.id] = job

    async def run():
        try:
            await prepare(design, out, job, use_model=True, include_hf=True, target_tokens=target)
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


def read_docs(folder_: Path):
    """The prepared documents (for the app side; build_script has its own reader)."""
    for f in sorted((folder_ / "data").glob("*.jsonl")):
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    yield json.loads(line)["text"]
                except Exception:  # noqa: BLE001
                    continue
