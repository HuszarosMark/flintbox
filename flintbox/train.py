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
    def __init__(self, kind: str, cfg: dict | None = None, jid: str | None = None):
        self.id = jid or time.strftime("%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.kind, self.cfg = kind, cfg or {}
        self.dir = JOBS / self.id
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
                                                                 env={**__import__("os").environ, "PYTHONUNBUFFERED": "1",
                                                                      "PYTHONIOENCODING": "utf-8"})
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
    job.task = asyncio.create_task(job.run_cmds([[str(env_python()), str(SCRIPT), str(job.dir / "config.json")]]))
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
