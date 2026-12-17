"""LoRA fine-tuning: isolated training environment, datasets (from Flintbox sessions or imports), background jobs."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from . import store
from .config import DATA_DIR, IS_WIN

TRAIN_DIR = DATA_DIR / "train"
DATASETS = TRAIN_DIR / "datasets"
JOBS = TRAIN_DIR / "jobs"
ENV_DIR = DATA_DIR / "train-env"
SCRIPT = Path(__file__).parent / "train_script.py"

TORCH_INDEX = {"cuda": "https://download.pytorch.org/whl/cu128", "cpu": "https://download.pytorch.org/whl/cpu"}
PKGS = ["transformers>=4.51", "peft>=0.15", "accelerate>=1.6", "datasets>=3.5", "safetensors", "sentencepiece",
        "huggingface_hub", "protobuf"]


def env_python() -> Path:
    return ENV_DIR / ("Scripts/python.exe" if IS_WIN else "bin/python")


def _dirs():
    for d in (DATASETS, JOBS):
        d.mkdir(parents=True, exist_ok=True)


# ------------------------------------------------------------------ environment
_env_cache: dict = {}


def gpu_info() -> dict:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout.strip().splitlines()
        if out:
            name, mem = [x.strip() for x in out[0].split(",")]
            return {"name": name, "vram_gb": round(int(mem) / 1024, 1)}
    except Exception:
        pass
    return {}


async def env_status(force=False) -> dict:
    if _env_cache and not force and time.time() - _env_cache.get("t", 0) < 120:
        return _env_cache["v"]
    st = {"installed": env_python().exists(), "path": str(ENV_DIR), "gpu": await asyncio.to_thread(gpu_info)}
    if st["installed"]:
        code = ("import json,importlib.util as u;r={};\ntry:\n import torch;r['torch']=torch.__version__;"
                "r['cuda']=torch.cuda.is_available()\nexcept Exception as e: r['error']=str(e)\n"
                "for m in ['transformers','peft','bitsandbytes','datasets']: r[m]=bool(u.find_spec(m))\nprint(json.dumps(r))")
        p = await asyncio.create_subprocess_exec(str(env_python()), "-c", code, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.PIPE)
        out, err = await p.communicate()
        try:
            st.update(json.loads(out.decode().strip().splitlines()[-1]))
        except Exception:
            st["error"] = err.decode(errors="replace")[-500:]
    _env_cache.update(t=time.time(), v=st)
    return st


# ------------------------------------------------------------------ jobs
class Job:
    def __init__(self, kind: str, cfg: dict | None = None, jid: str | None = None, root: Path | None = None):
        self.id = jid or time.strftime("%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.kind, self.cfg = kind, cfg or {}
        self.dir = (root or JOBS) / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log = self.dir / "log.txt"
        self.status, self.started, self.ended = "running", time.time(), None
        self.proc: asyncio.subprocess.Process | None = None
        self.task: asyncio.Task | None = None
        self.save()

    def save(self):
        (self.dir / "job.json").write_text(json.dumps({"id": self.id, "kind": self.kind, "cfg": self.cfg,
                                                       "status": self.status, "started": self.started,
                                                       "ended": self.ended}, indent=2), encoding="utf-8")

    async def run_cmds(self, cmds: list[list[str]]):
        with open(self.log, "ab") as fh:
            for c in cmds:
                fh.write(("\n$ " + " ".join(c) + "\n").encode())
                fh.flush()
                self.proc = await asyncio.create_subprocess_exec(*c, stdout=fh, stderr=subprocess.STDOUT,
                                                                 stdin=subprocess.DEVNULL, cwd=str(self.dir),
                                                                 env=_child_env())
                rc = await self.proc.wait()
                if self.status == "stopped":
                    break
                if rc != 0:
                    self.status = "failed"
                    fh.write(f"\n[exit code {rc}]\n".encode())
                    break
        if self.status == "running":
            self.status = "done"
        self.ended = time.time()
        self.save()
        _env_cache.clear()

    def stop(self):
        self.status = "stopped"
        if self.proc and self.proc.returncode is None:
            if IS_WIN:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
            else:
                self.proc.kill()
        self.save()

    def info(self) -> dict:
        metrics = []
        mf = self.dir / "metrics.jsonl"
        if mf.exists():
            for line in mf.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    metrics.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        tail = self.log.read_bytes()[-6000:].decode("utf-8", "replace") if self.log.exists() else ""
        outs = {k: str(self.dir / "out" / k) for k in ("adapter", "merged", "adapter-lora.gguf")
                if (self.dir / "out" / k).exists()}
        return {"id": self.id, "kind": self.kind, "cfg": self.cfg, "status": self.status, "started": self.started,
                "ended": self.ended, "metrics": metrics, "log": tail, "outputs": outs}


JOBS_LIVE: dict[str, Job] = {}


def _child_env() -> dict:
    import os
    from .config import load
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    tok = (load().get("secrets") or {}).get("HF_TOKEN")
    if tok:
        env["HF_TOKEN"] = tok
    return env


def list_jobs() -> list[dict]:
    _dirs()
    out = []
    for d in sorted(JOBS.iterdir(), reverse=True):
        if d.name in JOBS_LIVE:
            j = JOBS_LIVE[d.name].info()
        else:
            try:
                meta = json.loads((d / "job.json").read_text(encoding="utf-8"))
            except Exception:
                continue
            if meta["status"] == "running":
                meta["status"] = "interrupted"
            j = {**meta, "metrics": [], "log": "", "outputs": {}}
        last = next((m for m in reversed(j["metrics"]) if "loss" in m), None)
        out.append({k: j[k] for k in ("id", "kind", "status", "started", "ended")} |
                   {"name": j["cfg"].get("name", ""), "base_model": j["cfg"].get("base_model", ""),
                    "last_loss": last and last["loss"]})
    return out[:50]


def job_info(jid: str) -> dict:
    if jid in JOBS_LIVE:
        return JOBS_LIVE[jid].info()
    j = Job.__new__(Job)
    j.id, j.dir = jid, JOBS / jid
    j.log = j.dir / "log.txt"
    meta = json.loads((j.dir / "job.json").read_text(encoding="utf-8"))
    j.kind, j.cfg, j.status, j.started, j.ended = meta["kind"], meta["cfg"], meta["status"], meta["started"], meta["ended"]
    if j.status == "running":
        j.status = "interrupted"
    return j.info()


def start_install(variant: str = "cuda") -> Job:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv is required (winget install astral-sh.uv)")
    job = Job("install", {"variant": variant, "name": f"Environment ({variant})"})
    py = str(env_python())
    cmds = []
    if not env_python().exists():
        cmds.append([uv, "venv", str(ENV_DIR), "--python", "3.12"])
    cmds.append([uv, "pip", "install", "--python", py, "torch", "--index-url", TORCH_INDEX[variant]])
    pk = PKGS + (["bitsandbytes>=0.45"] if variant == "cuda" else [])
    cmds.append([uv, "pip", "install", "--python", py, *pk])
    JOBS_LIVE[job.id] = job
    job.task = asyncio.create_task(job.run_cmds(cmds))
    return job


def start_train(cfg: dict) -> Job:
    if not env_python().exists():
        raise RuntimeError("Training environment not installed")
    ds = DATASETS / f"{cfg['dataset']}.jsonl" if cfg.get("dataset") else None
    if not cfg.get("hf_dataset") and not (ds and ds.exists()):
        raise RuntimeError("Choose a dataset")
    job = Job("train", cfg)
    full = {**cfg, "dataset_path": str(ds) if ds else "", "output_dir": str(job.dir / "out")}
    (job.dir / "config.json").write_text(json.dumps(full, indent=2), encoding="utf-8")
    JOBS_LIVE[job.id] = job

    async def run():
        await job.run_cmds([[str(env_python()), str(SCRIPT), str(job.dir / "config.json")]])
        if job.status == "done" and cfg.get("engine_export"):  # llama.cpp: base GGUF + LoRA adapter GGUF
            from . import engine
            try:
                engine.start_export(job.id, cfg.get("engine_quant") or "Q6_K", cfg.get("name", ""))
            except Exception as e:  # noqa: BLE001
                with open(job.log, "ab") as fh:
                    fh.write(f"\n[llama.cpp export] {e}\n".encode())
        name = cfg.get("ollama_name")
        if job.status == "done" and name and (job.dir / "out" / "merged").exists() and shutil.which("ollama"):
            name = re.sub(r"[^a-z0-9._\-:]+", "-", name.lower()).strip("-")
            if await _ollama_create(job, name, job.dir / "out" / "merged"):
                from .hub import _add_ollama_model
                _add_ollama_model(name)
                job.cfg["ollama_model"] = name
                job.save()

    job.task = asyncio.create_task(run())
    return job


def stop_job(jid: str):
    if jid in JOBS_LIVE:
        JOBS_LIVE[jid].stop()


# ------------------------------------------------------------------ datasets
def _safe(name: str) -> str:
    return re.sub(r"[^\w\-]+", "-", name.strip()).strip("-")[:60] or "dataset"


def list_datasets() -> list[dict]:
    _dirs()
    out = []
    for f in sorted(DATASETS.glob("*.jsonl")):
        n = sum(1 for _ in f.open(encoding="utf-8"))
        out.append({"name": f.stem, "examples": n, "size": f.stat().st_size, "path": str(f)})
    return out


def _session_examples(sid: str, include_tools: bool, split_turns: bool) -> list[dict]:
    from .agent import Agent  # noqa: F401  (ensures tools are registered)
    from .tools import REGISTRY
    msgs = store.get_messages(sid)
    conv, used = [], set()
    for m in msgs:
        role = m["role"]
        if role == "user":
            c = m.get("display") or m["content"]
            if isinstance(c, list):
                c = " ".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
            if c.startswith(("[Automatic self-check", "[Your output was cut")):
                continue
            conv.append({"role": "user", "content": c})
        elif role == "assistant":
            a = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                if not include_tools:
                    if not a["content"]:
                        continue
                else:
                    a["tool_calls"] = [{"type": "function", "id": tc["id"], "function": {
                        "name": tc["function"]["name"], "arguments": tc["function"]["arguments"]}} for tc in m["tool_calls"]]
                    used |= {tc["function"]["name"] for tc in m["tool_calls"]}
            conv.append(a)
        elif role == "tool" and include_tools:
            conv.append({"role": "tool", "tool_call_id": m["tool_call_id"], "name": m.get("name", ""),
                         "content": (m.get("content") or "")[:4000]})
    # drop dangling tool calls / merge structure sanity
    if not include_tools:
        conv = [c for c in conv if c["role"] != "tool"]
    tools = [REGISTRY[n].schema() for n in sorted(used) if n in REGISTRY]
    if not split_turns:
        return [{"messages": conv, **({"tools": tools} if tools else {})}] if any(c["role"] == "assistant" for c in conv) else []
    out, cur = [], []
    for c in conv:  # one example per user turn (keeps examples short for small context)
        if c["role"] == "user" and cur:
            if any(x["role"] == "assistant" for x in cur):
                out.append({"messages": cur, **({"tools": tools} if tools else {})})
            cur = []
        cur.append(c)
    if any(x["role"] == "assistant" for x in cur):
        out.append({"messages": cur, **({"tools": tools} if tools else {})})
    return out


def dataset_from_sessions(name: str, session_ids: list[str], include_tools=True, split_turns=True,
                          system: str = "") -> dict:
    _dirs()
    rows = []
    for sid in session_ids:
        for ex in _session_examples(sid, include_tools, split_turns):
            if system:
                ex["messages"].insert(0, {"role": "system", "content": system})
            rows.append(ex)
    f = DATASETS / f"{_safe(name)}.jsonl"
    with f.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return {"name": f.stem, "examples": len(rows)}


def _normalize(rec: dict) -> dict | None:
    if "messages" in rec:
        return rec
    if "conversations" in rec:  # ShareGPT
        role = {"human": "user", "user": "user", "gpt": "assistant", "assistant": "assistant", "system": "system"}
        return {"messages": [{"role": role.get(t.get("from"), "user"), "content": t.get("value", "")}
                             for t in rec["conversations"]]}
    if "instruction" in rec and "output" in rec:  # Alpaca
        u = rec["instruction"] + (("\n\n" + rec["input"]) if rec.get("input") else "")
        return {"messages": [{"role": "user", "content": u}, {"role": "assistant", "content": rec["output"]}]}
    if "prompt" in rec and ("completion" in rec or "response" in rec):
        return {"messages": [{"role": "user", "content": rec["prompt"]},
                             {"role": "assistant", "content": rec.get("completion") or rec.get("response")}]}
    return None


def dataset_import(name: str, text: str) -> dict:
    _dirs()
    text = text.strip()
    recs = json.loads(text) if text.startswith("[") else [json.loads(l) for l in text.splitlines() if l.strip()]
    rows = [r for r in (_normalize(x) for x in recs) if r]
    f = DATASETS / f"{_safe(name)}.jsonl"
    with f.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return {"name": f.stem, "examples": len(rows), "skipped": len(recs) - len(rows)}


def dataset_preview(name: str, n: int = 3) -> list[dict]:
    f = DATASETS / f"{_safe(name)}.jsonl"
    out = []
    with f.open(encoding="utf-8") as fh:
        for line in fh:
            out.append(json.loads(line))
            if len(out) >= n:
                break
    return out


def dataset_delete(name: str):
    (DATASETS / f"{_safe(name)}.jsonl").unlink(missing_ok=True)


# ------------------------------------------------------------------ dataset from a knowledge base (synthetic Q&A)
QA_SYSTEM = ("You create training data. From the given excerpt write {n} diverse question-answer pairs that a user "
             "could realistically ask. Answers must be complete, accurate and based ONLY on the excerpt. Use the "
             "excerpt's language. Return ONLY a JSON array: [{{\"question\": \"...\", \"answer\": \"...\"}}]")


def _parse_pairs(txt: str) -> list[dict]:
    txt = re.sub(r"(?s)<think>.*?</think>", "", txt)
    a, b = txt.find("["), txt.rfind("]")
    if a >= 0 and b > a:
        try:
            arr = json.loads(txt[a:b + 1])
            return [{"q": str(x.get("question") or x.get("q") or "").strip(), "a": str(x.get("answer") or x.get("a") or "").strip()}
                    for x in arr if isinstance(x, dict)]
        except json.JSONDecodeError:
            pass
    return [{"q": q.strip(), "a": a_.strip()} for q, a_ in
            re.findall(r'"question"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"answer"\s*:\s*"((?:[^"\\]|\\.)*)"', txt)]


def start_dataset_from_collection(name: str, collection: str, per_chunk: int = 2, max_chunks: int = 60,
                                  system: str = "", provider: str = "", model: str = ""):
    from . import rag, tasks
    from .config import get_provider, load
    from .llm import LLM

    coll = rag.get_collection(collection)
    if not coll:
        raise RuntimeError("Ismeretlen tudásbázis")
    cfg = load()
    prov = get_provider(cfg, provider or cfg["active"]["provider"])
    llm = LLM(prov, model or (cfg["active"]["model"] if not provider else ""), timeout=300)

    async def run(t):
        _dirs()
        with rag._lock:
            rows = [dict(r) for r in rag.db().execute(
                "SELECT k.text, d.title FROM chunks k JOIN docs d ON d.id=k.doc WHERE k.coll=? ORDER BY k.doc, k.ord",
                (collection,)).fetchall()]
        if not rows:
            raise RuntimeError("A tudásbázis üres – előbb indexeld")
        step = max(1, len(rows) // max_chunks) if len(rows) > max_chunks else 1
        rows = rows[::step][:max_chunks]
        t.progress(0, len(rows))
        f = DATASETS / f"{_safe(name)}.jsonl"
        n = 0
        with f.open("w", encoding="utf-8") as fh:
            for i, r in enumerate(rows):
                t.check()
                t.progress(i, detail=r["title"])
                try:
                    out = await llm.simple(QA_SYSTEM.format(n=per_chunk), f"Source: {r['title']}\n\n{r['text']}",
                                           max_tokens=1500)
                except Exception as e:  # noqa: BLE001
                    if i == 0:
                        raise RuntimeError(f"A modell nem válaszol: {e}")
                    continue
                for p in _parse_pairs(out)[:per_chunk + 1]:
                    if len(p["q"]) > 5 and len(p["a"]) > 5:
                        msgs = ([{"role": "system", "content": system}] if system else []) + [
                            {"role": "user", "content": p["q"]}, {"role": "assistant", "content": p["a"]}]
                        fh.write(json.dumps({"messages": msgs}, ensure_ascii=False) + "\n")
                        n += 1
        t.progress(len(rows), detail=f"{n} példa")
        if not n:
            raise RuntimeError("A modell nem adott használható kérdés-válasz párokat")
        return {"name": f.stem, "examples": n}

    return tasks.start("dataset", f"Adatkészlet: {name}", run, ref=name)


# ------------------------------------------------------------------ export to Ollama
LLAMA_CPP_REPO = "https://github.com/ggml-org/llama.cpp"
TOOLS_DIR = DATA_DIR / "tools"
CONVERTER_DIRS = ["gguf-py", "conversion"]


def converter_dir() -> Path:
    from .config import load
    user = (load().get("train") or {}).get("llama_cpp_dir") or ""
    if user and (Path(user) / "convert_hf_to_gguf.py").exists():
        return Path(user)
    return TOOLS_DIR / "llama.cpp"


def _converter_setup() -> list[list[str]]:
    d = converter_dir()
    git = shutil.which("git")
    if (d / "convert_hf_to_gguf.py").exists():
        # newer llama.cpp converters import the `conversion` package – add it to older sparse checkouts
        if not (d / "conversion").exists() and (d / ".git").exists() and git:
            if "from conversion" in (d / "convert_hf_to_gguf.py").read_text(encoding="utf-8", errors="replace"):
                return [[git, "-C", str(d), "sparse-checkout", "set", *CONVERTER_DIRS]]
        return []
    if not git:
        raise RuntimeError("A GGUF konverzióhoz git kell (vagy add meg a llama.cpp mappát a haladó beállításoknál)")
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    return [[git, "clone", "--depth", "1", "--filter=blob:none", "--sparse", LLAMA_CPP_REPO, str(d)],
            [git, "-C", str(d), "sparse-checkout", "set", *CONVERTER_DIRS]]


async def _ollama_create(job: Job, name: str, merged: Path, prefer: str = "") -> bool:
    """merged HF weights -> GGUF (llama.cpp converter, q8_0) -> `ollama create`. GGUF import works on every
    Ollama version; direct safetensors import is only a fallback (its quantization names / supported
    architectures vary between versions)."""
    exe = shutil.which("ollama")
    gguf = job.dir / f"{name.replace(':', '-')}-q8_0.gguf"
    mf = job.dir / "Modelfile"
    try:
        setup = _converter_setup()
    except RuntimeError as e:
        with open(job.log, "ab") as fh:
            fh.write(f"\n{e}\n".encode())
        setup = None
    if setup is not None:
        py, uv = str(env_python()), shutil.which("uv")
        cmds = setup + ([[uv, "pip", "install", "--python", py, "numpy", "pyyaml", "tqdm", "sentencepiece", "protobuf"]] if uv else [])
        cmds.append([py, str(converter_dir() / "convert_hf_to_gguf.py"), str(merged), "--outfile", str(gguf),
                     "--outtype", prefer if prefer in ("q8_0", "f16", "bf16") else "q8_0"])
        job.status = "running"
        await job.run_cmds(cmds)
        if job.status == "done" and gguf.exists():
            mf.write_text(f'FROM "{gguf}"\n', encoding="utf-8")
            job.status = "running"
            await job.run_cmds([[exe, "create", name, "-f", str(mf)]])
            if job.status == "done":
                job.cfg["quantize"] = "q8_0 (GGUF)"
                job.cfg["gguf"] = str(gguf)
                job.save()
                return True
        if job.status == "stopped":
            return False
    # fallback: let Ollama import the safetensors directly
    mf.write_text(f'FROM "{merged}"\n', encoding="utf-8")
    for q in ["q8_0", "int8", ""]:
        job.status = "running"
        await job.run_cmds([[exe, "create", name, "-f", str(mf)] + (["--quantize", q] if q else [])])
        if job.status == "done":
            job.cfg["quantize"] = q or "none"
            return True
        if job.status == "stopped":
            return False
        if "quantiz" not in job.log.read_bytes()[-800:].decode("utf-8", "replace").lower():
            return False
    return False


def start_ollama_import(jid: str, model_name: str, quantize: str = "") -> Job:
    """Create an Ollama model from a finished job's merged weights (ollama create, safetensors import)."""
    ollama = shutil.which("ollama")
    if not ollama:
        raise RuntimeError("Az Ollama nincs telepítve (ollama.com)")
    src = JOBS / jid / "out" / "merged"
    if not src.exists():
        raise RuntimeError("Ehhez a futtatáshoz nincs összefésült modell – indítsd újra 'Összefésült modell mentése' opcióval")
    name = re.sub(r"[^a-z0-9._\-:]+", "-", model_name.lower()).strip("-") or "flintbox-lora"
    job = Job("ollama", {"name": f"Ollama: {name}", "model": name, "source": jid})
    JOBS_LIVE[job.id] = job

    async def run():
        if await _ollama_create(job, name, src, quantize):
            from .hub import _add_ollama_model
            _add_ollama_model(name)

    job.task = asyncio.create_task(run())
    return job
