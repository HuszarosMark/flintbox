"""Adapting models (Flintbox Model Builder): the training environment, datasets kept from Flintbox LoRA, background jobs,
the GGUF export and My models. The methods are in adapt.py; where the training runs (Windows or WSL) in trainenv.py."""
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
# fast kernels for the Gated DeltaNet layers of Qwen 3.5 / 3.6 (LLM Builder); torch ships Triton itself on Linux
FLA_PKGS = ["flash-linear-attention"] + (["triton-windows<3.8"] if sys.platform == "win32" else [])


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
        try:
            out, err = await asyncio.wait_for(p.communicate(), 90)
        except asyncio.TimeoutError:
            p.kill()
            out, err = b"", b"the check timed out (the machine is busy)"
        try:
            st.update(json.loads(out.decode().strip().splitlines()[-1]))
        except Exception:
            st["error"] = err.decode(errors="replace")[-500:]
    if not st["installed"] or st.get("torch"):  # a failed check (busy machine, timeout) is not cached
        _env_cache.update(t=time.time(), v=st)
    return st


# ------------------------------------------------------------------ jobs
class Job:
    def __init__(self, kind: str, cfg: dict | None = None, jid: str | None = None, root: Path | None = None):
        self.id = jid or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.kind, self.cfg = kind, cfg or {}
        self.dir = (root or JOBS) / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log = self.dir / "log.txt"
        self.status, self.started, self.ended = "running", time.time(), None
        self.proc: asyncio.subprocess.Process | None = None
        self.task: asyncio.Task | None = None
        self.save()

    def save(self):
        if not self.dir.exists():  # deleted while it worked
            return
        (self.dir / "job.json").write_text(json.dumps({"id": self.id, "kind": self.kind, "cfg": self.cfg,
                                                       "status": self.status, "started": self.started,
                                                       "ended": self.ended}, indent=2), encoding="utf-8")

    async def run_cmds(self, cmds: list[list[str]]):
        with open(self.log, "ab") as fh:
            for c in cmds:
                if self.status == "stopped":  # pressed while something was prepared, before there was a process to end
                    break
                fh.write(("\n$ " + " ".join(c) + "\n").encode())
                fh.flush()
                self.proc = await asyncio.create_subprocess_exec(*c, stdout=fh, stderr=subprocess.STDOUT,
                                                                 stdin=subprocess.DEVNULL, cwd=str(self.dir),
                                                                 env=_child_env(),
                                                                 **({"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}))
                if self.status == "stopped":
                    await asyncio.to_thread(self._end_process)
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
        if self.status != "running":  # it has just ended: the page did not know yet
            return
        self.status = "stopped"
        if self.cfg.get("wsl_pidfile"):  # the Linux process does not end with wsl.exe
            from . import trainenv
            try:
                trainenv.stop_pid(self.cfg["wsl_pidfile"])
            except Exception:  # noqa: BLE001
                pass
        self._end_process()
        self.save()

    def _end_process(self):
        if self.proc and self.proc.returncode is None:
            if IS_WIN:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
            else:
                self.proc.kill()

    async def guard(self, work, export: bool = False):
        """Await a part of the job. Whatever goes wrong in it ends up on the job, which would otherwise stay "running" for
        ever. export: only the export failed; the trained model is there, so the run is done and can be exported again."""
        try:
            await work
        except Exception as e:  # noqa: BLE001
            with open(self.log, "a", encoding="utf-8") as fh:
                fh.write(f"\nERROR: {e}\n")
            if self.status == "running":
                self.status = "done" if export else "failed"
                if export:
                    self.cfg["export_error"] = f"The export failed: {e}"
                self.ended = time.time()
                self.save()

    def go(self, work, export: bool = False):
        self.task = asyncio.create_task(self.guard(work, export))
        return self

    def _ending(self) -> bool:
        """Stopped, but the rented machine is still saving its checkpoint."""
        t = getattr(self, "task", None)
        return bool(self.cfg.get("machine") and t and not t.done())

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
        outs = {}
        if self.kind == "train":
            od = job_out(self.id, self.cfg)
            outs = {k: str(od / k) for k in ("adapter", "merged", "adapter-lora.gguf") if (od / k).exists()}
            if self.cfg.get("gguf") and Path(self.cfg["gguf"]).exists():
                outs["gguf"] = self.cfg["gguf"]
            outs["folder"] = str(od)
        elif self.kind == "build":
            outs["folder"] = str(job_out(self.id, self.cfg))
        resumable = (self.kind == "train" and self.status in ("stopped", "failed", "interrupted")
                     and (bool(self.cfg.get("attempt")) if self.cfg.get("machine") else bool(checkpoint(self.id, self.cfg)))
                     and not self._ending())
        return {"id": self.id, "kind": self.kind, "cfg": self.cfg, "status": self.status, "started": self.started,
                "ended": self.ended, "metrics": metrics, "log": tail, "outputs": outs, "resumable": resumable}

    def phase(self, text: str):
        """A progress line for the UI (same format as train_script's metrics)."""
        with open(self.dir / "metrics.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"event": "phase", "phase": text, "t": round(time.time(), 1)}) + "\n")


def job_cfg(jid: str) -> dict:
    if jid in JOBS_LIVE:
        return JOBS_LIVE[jid].cfg
    return json.loads((JOBS / jid / "job.json").read_text(encoding="utf-8"))["cfg"]


def job_out(jid: str, cfg: dict | None = None) -> Path:
    """Where a training run's results live: the folder chosen for it, or (older runs / no folder set) its job folder."""
    cfg = job_cfg(jid) if cfg is None else cfg
    return Path(cfg["out_dir"]) if cfg.get("out_dir") else JOBS / jid / "out"


def checkpoint(jid: str, cfg: dict | None = None) -> str:
    """The newest complete checkpoint of a training run ("" when none): where a stopped run can continue."""
    found = [(int(p.name.split("-")[-1]), p) for p in (job_out(jid, cfg) / "checkpoints").glob("checkpoint-*")
             if p.name.split("-")[-1].isdigit() and (p / "trainer_state.json").exists()]
    return str(max(found)[1]) if found else ""


def save_job_cfg(jid: str, **kw):
    if jid in JOBS_LIVE:
        JOBS_LIVE[jid].cfg.update(kw)
        JOBS_LIVE[jid].save()
        return
    jf = JOBS / jid / "job.json"
    meta = json.loads(jf.read_text(encoding="utf-8"))
    meta["cfg"].update(kw)
    jf.write_text(json.dumps(meta, indent=2), encoding="utf-8")


JOBS_LIVE: dict[str, Job] = {}


def _child_env() -> dict:
    import os
    from .config import load
    # USE_HUB_KERNELS=NO: transformers 5 otherwise downloads "hub kernels" (liger, Triton-based) while loading a model;
    # Triton does not exist on Windows, so 4-bit GPU loading crashed with "No module named 'triton'".
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "USE_HUB_KERNELS": "NO",
           "HF_HUB_DISABLE_SYMLINKS_WARNING": "1"}
    from . import policy
    if not policy.hub_allowed():
        env["HF_HUB_OFFLINE"] = "1"
    tok = (load().get("secrets") or {}).get("HF_TOKEN")
    if tok:
        env["HF_TOKEN"] = tok
    from . import trainenv
    return trainenv.child_env(env)


def newest_first(folder: Path) -> list[Path]:
    """The folders of runs, by the time they were started. Their names do not say it: older ones have no year."""
    def started(d: Path) -> float:
        if d.name in JOBS_LIVE:
            return JOBS_LIVE[d.name].started
        for f in ("job.json", "run.json"):
            try:
                return float(json.loads((d / f).read_text(encoding="utf-8"))["started"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return 0.0
    return sorted((d for d in folder.iterdir() if d.is_dir()), key=lambda d: (started(d), d.name), reverse=True)


def in_wsl() -> list:
    """Runs that are going on inside WSL."""
    return [j for j in list(JOBS_LIVE.values()) if j.status == "running" and j.cfg.get("wsl_pidfile")]


def shutdown():
    """The program ends: Windows ends its own processes with it, a training inside WSL would go on without anybody."""
    from . import trainenv
    for j in list(JOBS_LIVE.values()):
        if j.kind == "dataprep" and j.status == "running" and j.proc:  # its download would write on
            j.stop()
    for j in in_wsl():
        try:
            trainenv.stop_pid(j.cfg["wsl_pidfile"])
        except Exception:  # noqa: BLE001
            pass


def read_meta(d: Path) -> dict | None:
    """job.json of a run, also one of this program. "running" without a program that runs it: that was closed meanwhile."""
    if j := JOBS_LIVE.get(d.name):
        return {"id": d.name, "kind": j.kind, "cfg": j.cfg, "status": j.status, "started": j.started, "ended": j.ended}
    try:
        meta = json.loads((d / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if meta.get("status") == "running":
        meta["status"] = "interrupted"
    return meta


def list_jobs(kind: str = "") -> list[dict]:
    """The newest 50 runs, of one kind ("train"), of several ("train,install") or of all, and every one that is still running."""
    _dirs()
    out = []
    for d in newest_first(JOBS):
        if len(out) >= 50 and d.name not in JOBS_LIVE:
            continue
        if d.name in JOBS_LIVE:
            j = JOBS_LIVE[d.name].info()
        else:
            meta = read_meta(d)
            if not meta:
                continue
            j = {**meta, "metrics": [], "log": "", "outputs": {}}
        if kind and j["kind"] not in kind.split(",") or len(out) >= 50 and j["status"] != "running":
            continue
        last = next((m for m in reversed(j["metrics"]) if "loss" in m), None)
        out.append({k: j[k] for k in ("id", "kind", "status", "started", "ended")} |
                   {"name": j["cfg"].get("name", ""), "base_model": j["cfg"].get("base_model", ""),
                    "last_loss": last and last["loss"]})
    return out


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


def install_spec() -> dict:
    """What the training environment consists of – used by start_install and written into the installer, whose setup
    step (packaging/setup-train-env.ps1) installs the same thing."""
    from . import trainenv
    return {"python": "3.12", "torch_index": TORCH_INDEX, "packages": PKGS, "cuda_extra": ["bitsandbytes>=0.45"],
            "builder_extra": FLA_PKGS, "wsl_extra": trainenv.WSL_PKGS_EXTRA, "wsl_distro": trainenv.DISTRO_NAME,
            "wsl_image": trainenv.DISTRO_IMAGE, "wsl_env": trainenv.WSL_ENV,
            "wsl_build_tools": trainenv.BUILD_TOOLS}


def load_cfg() -> dict:
    from .config import load
    return load()


def start_install(variant: str = "cuda", backend: str = "windows", distro: str = "", location: str = "") -> Job:
    if backend == "wsl":
        from . import trainenv
        if not trainenv._wsl_exe():
            raise RuntimeError("WSL is not available on this PC (Windows feature 'Windows Subsystem for Linux')")
        d = trainenv.bare_name(distro) or trainenv.DISTRO_NAME  # by default Flintbox's own distribution, created if needed
        if d != trainenv.DISTRO_NAME and d not in trainenv.distros():
            raise RuntimeError(f"There is no WSL distribution called “{d}” on this PC")
        cmds = trainenv.install_cmds(variant, d, location=location)
        job = Job("install", {"variant": variant, "name": f"Environment in WSL ({d}, {variant})", "backend": "wsl",
                              "distro": d})
        JOBS_LIVE[job.id] = job

        async def run():
            await job.run_cmds(cmds)
            trainenv._home.pop(d, None)
            if job.status == "done" and not (load_cfg().get("train") or {}).get("wsl_distro"):
                trainenv.save(trainenv.settings()["backend"], d)  # remember the distribution
        job.go(run())
        return job
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv was not found. It ships with the Flintbox installer (tools\\uv) – reinstall Flintbox, or install it: winget install astral-sh.uv")
    job = Job("install", {"variant": variant, "name": f"Environment ({variant})"})
    py = str(env_python())
    cmds = []
    if not env_python().exists():
        cmds.append([uv, "venv", str(ENV_DIR), "--python", install_spec()["python"]])
    again = ["--reinstall-package", "torch"] if env_python().exists() else []  # a CPU build would count as "installed" for NVIDIA too
    cmds.append([uv, "pip", "install", "--python", py, *again, "torch", "--index-url", TORCH_INDEX[variant]])
    pk = PKGS + (install_spec()["cuda_extra"] if variant == "cuda" else [])
    cmds.append([uv, "pip", "install", "--python", py, *pk])
    JOBS_LIVE[job.id] = job
    job.go(job.run_cmds(cmds))
    return job


def output_root(cfg: dict | None = None) -> str:
    from .config import load
    return ((cfg or {}).get("output_root") or (load().get("train") or {}).get("output_dir") or "").strip()


def start_train(cfg: dict) -> Job:
    """Start a training run. cfg comes from adapt.validate (method, base model, a Data Prep folder or a dataset kept from
    Flintbox LoRA, settings); older clients send a LoRA dataset name or a Hugging Face dataset."""
    from . import policy, trainenv
    machine = None
    if cfg.get("machine"):
        from . import rented
        machine = rented.settings(cfg)
    elif not trainenv.ready():
        raise RuntimeError("Training environment not installed")
    if not machine:
        policy.check_model(cfg.get("base_model", ""))
    ds = DATASETS / f"{cfg['dataset']}.jsonl" if cfg.get("dataset") else None
    if not cfg.get("hf_dataset") and not cfg.get("data_dir") and not (ds and ds.exists()):
        raise RuntimeError("Choose the training data")
    root = output_root(cfg)
    if not machine and trainenv.is_wsl():
        trainenv.check_folders(root, cfg.get("data_dir"), cfg.get("base_model"))
    if root:
        try:
            Path(root).expanduser().mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise RuntimeError(f"Cannot use the folder {root}: {e}") from e
    cfg = {**cfg, "gguf_quant": (cfg.get("gguf_quant") or "Q4_K_M").upper()}
    if not cfg.get("method"):  # Flintbox LoRA clients: LoRA, 4-bit when asked
        cfg["method"] = "qlora" if cfg.get("load_in_4bit", True) else "lora"
    for k in ("engine_export", "engine_quant", "ollama_name"):  # pre-0.8 clients: running it is chosen later now
        cfg.pop(k, None)
    for k in ("attempt", "remote_at", "machine_name"):  # set by the run itself
        cfg.pop(k, None)
    wsl = not machine and trainenv.is_wsl()
    job = Job("train", {**cfg, "backend": "machine" if machine else "wsl" if wsl else "windows",
                        **({"machine_name": machine["name"]} if machine else {})})
    if root:
        slug = _safe(cfg.get("name") or "flintbox-model")
        od = Path(root).expanduser() / slug
        if od.exists() and any(od.iterdir()):
            od = od.with_name(f"{slug}-{job.id}")
        od.mkdir(parents=True, exist_ok=True)
        job.cfg["out_dir"] = str(od)
    if ds:  # the run keeps its own copy: a dataset regenerated later doesn't change what this run trained on
        shutil.copyfile(ds, job.dir / "dataset.jsonl")
    if wsl:
        job.cfg["wsl_pidfile"] = f"/tmp/flintbox-{job.id}.pid"
    job.save()
    if machine:
        return rented.start(job)
    full = {**job.cfg, "dataset_path": str(job.dir / "dataset.jsonl") if ds else "", "output_dir": str(job_out(job.id, job.cfg)),
            "metrics_path": str(job.dir / "metrics.jsonl"), "job_dir": str(job.dir), "merge": cfg["method"] != "full"}
    (job.dir / "config.json").write_text(json.dumps(trainenv.to_backend(full, wsl), indent=2), encoding="utf-8")
    return _launch(job)


def resume_train(jid: str) -> Job:
    """Continue a stopped, failed or interrupted training run from its newest checkpoint, in the same job and folder."""
    from . import trainenv
    if jid in JOBS_LIVE and (JOBS_LIVE[jid].status == "running" or JOBS_LIVE[jid]._ending()):
        raise RuntimeError("This run is still going")
    try:
        meta = json.loads((JOBS / jid / "job.json").read_text(encoding="utf-8"))
        if meta["cfg"].get("machine"):  # on the machine it is, or from the last checkpoint there or here
            from . import rented
            if meta.get("status") == "done":
                raise RuntimeError("This run has finished")
            rented.settings(meta["cfg"])
            return rented.start(Job("train", meta["cfg"], jid=jid), resume=True)
        full = json.loads((JOBS / jid / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RuntimeError("This run cannot be found any more") from e
    if meta.get("kind") != "train":
        raise RuntimeError("Only a training run can continue")
    if meta.get("status") == "done":
        raise RuntimeError("This run has finished")
    if not checkpoint(jid, meta["cfg"]):
        raise RuntimeError("This run saved no checkpoint, so it cannot continue: start it again")
    if not trainenv.ready():
        raise RuntimeError("Training environment not installed")
    if (meta["cfg"].get("backend") == "wsl") != trainenv.is_wsl():
        raise RuntimeError(f"This run trained in {'WSL' if meta['cfg'].get('backend') == 'wsl' else 'Windows'}: switch the "
                           "training environment back to continue it")
    if meta.get("status") == "running" and meta["cfg"].get("wsl_pidfile"):
        trainenv.stop_pid(meta["cfg"]["wsl_pidfile"])  # Flintbox was closed meanwhile, but its Linux process may go on
    cfg = {k: v for k, v in meta["cfg"].items() if k not in ("gguf", "export_error", "error")}
    full["resume"] = True
    (JOBS / jid / "config.json").write_text(json.dumps(full, indent=2), encoding="utf-8")
    job = Job("train", cfg, jid=jid)
    with open(job.log, "a", encoding="utf-8") as fh:
        fh.write(f"\n--- continuing from {Path(checkpoint(jid, cfg)).name} ---\n")
    return _launch(job)


def _launch(job: Job) -> Job:
    """Run the training script of a job (its config.json is written), then export the GGUF."""
    from . import trainenv
    JOBS_LIVE[job.id] = job

    async def run():
        try:
            cmd = await asyncio.to_thread(trainenv.python_cmd, [str(SCRIPT), str(job.dir / "config.json")],
                                          job.cfg.get("wsl_pidfile", ""))
        except Exception as e:  # noqa: BLE001 – WSL did not start
            with open(job.log, "a", encoding="utf-8") as fh:
                fh.write(f"ERROR: {e}\n")
            job.status, job.ended = "failed", time.time()
            job.save()
            return
        await job.run_cmds([cmd])
        if job.status == "done":
            await job.guard(export_gguf(job), export=True)

    return job.go(run())


def start_export_gguf(jid: str) -> Job:
    """Retry the GGUF export of a finished run (e.g. after the first attempt failed)."""
    job = JOBS_LIVE.get(jid)
    if job and job.status == "running":
        raise RuntimeError("This run is still working")
    if not job:
        meta = json.loads((JOBS / jid / "job.json").read_text(encoding="utf-8"))
        job = Job.__new__(Job)
        job.id, job.kind, job.cfg, job.dir = jid, meta["kind"], meta["cfg"], JOBS / jid
        job.log, job.started, job.ended, job.proc = job.dir / "log.txt", meta["started"], meta["ended"], None
        job.status = "done"
        JOBS_LIVE[jid] = job
    od = job_out(jid, job.cfg)
    if not (od / "adapter").exists() and not (od / "merged").exists():
        raise RuntimeError("This run has no trained model to export")
    job.status = "running"
    job.save()
    return job.go(export_gguf(job), export=True)


# base model + adapter -> one model, as at the end of train_script.py
MERGE = ("import sys,torch;from transformers import AutoModelForCausalLM as M,AutoTokenizer as T;from peft import PeftModel as P;"
         "b,a,o,t=sys.argv[1:5];m=P.from_pretrained(M.from_pretrained(b,torch_dtype=torch.float16,low_cpu_mem_usage=True,trust_remote_code=bool(t)),a)"
         ".merge_and_unload();m.save_pretrained(o+'.tmp',safe_serialization=True);T.from_pretrained(a,trust_remote_code=bool(t)).save_pretrained(o+'.tmp');"
         "import os;os.rename(o+'.tmp',o)")


async def export_gguf(job: Job):
    """After training: the LoRA adapter as GGUF + one standalone GGUF (base model and LoRA merged, quantized).
    A failed export leaves the run 'done' (the adapter is fine) with export_error set, so it can be retried."""
    from . import engine
    out = job_out(job.id, job.cfg)
    name = _safe(job.cfg.get("name") or "flintbox-model")
    quant = (job.cfg.get("gguf_quant") or "Q4_K_M").upper()
    f = engine.find()
    if quant not in ("F16", "Q8_0") and not f.get("quantize"):
        quant = "Q8_0"  # without llama-quantize the converter can still write q8_0 directly
    job.cfg.pop("export_error", None)
    try:
        setup = _converter_setup()
    except RuntimeError as e:
        job.cfg["export_error"] = str(e)
        job.status, job.ended = "done", time.time()
        job.save()
        return
    from . import trainenv
    if job.status == "stopped":
        return
    job.status = "running"
    if trainenv.is_wsl():
        await asyncio.to_thread(trainenv.python_cmd, [])  # starts the distribution, which can take a minute
        if job.status == "stopped":
            return
    conv = converter_dir()
    py = trainenv.job_python(job)
    base_txt = job.dir / "base_path.txt"
    base = job.cfg.get("base_model", "")
    merged = out / "merged"
    adapter = out / "adapter"
    final = out / f"{name}-{quant}.gguf"
    tmp16 = out / f"{name}-F16.gguf"
    cmds = list(setup)
    pip = trainenv.pip_cmd(["numpy", "pyyaml", "tqdm", "sentencepiece", "protobuf"])
    if pip:
        cmds.append(pip)
    if adapter.exists() and not merged.exists():  # the merge needs the whole base model (local copy of the Hugging Face files)
        cmds.append(py("-c", "import sys,os;from huggingface_hub import snapshot_download as s;b=sys.argv[1];"
                       "p=b if os.path.isdir(b) else s(b, allow_patterns=['*.json','*.safetensors','*.model','*.txt','*.tiktoken','*.py']);"
                       "open(sys.argv[2],'w',encoding='utf-8').write(p)", base, base_txt))
    job.status = "running"
    job.phase("exporting GGUF")
    await job.run_cmds(cmds)
    if job.status == "done":
        steps = []
        if adapter.exists():
            # the adapter's GGUF only needs the base model's config, and the merged model has the same one: no download
            bp = merged if merged.exists() else base_txt.read_text(encoding="utf-8").strip()
            steps.append(py(conv / "convert_lora_to_gguf.py", adapter, "--base", bp, "--outfile", out / "adapter-lora.gguf",
                            "--outtype", "f16"))
        if not merged.exists() and adapter.exists():  # the training could not merge them, for example for want of memory
            steps.append(py("-c", MERGE, bp, adapter, merged, "1" if job.cfg.get("trust_remote_code") else ""))
        elif not merged.exists():
            job.cfg["export_error"] = "The merged model is missing – the training did not finish its merge step"
        if merged.exists() or adapter.exists():
            if quant in ("F16", "Q8_0"):
                steps.append(py(conv / "convert_hf_to_gguf.py", merged, "--outfile", final, "--outtype", quant.lower()))
            else:
                steps.append(py(conv / "convert_hf_to_gguf.py", merged, "--outfile", tmp16, "--outtype", "f16"))
                steps.append([f["quantize"], str(tmp16), str(final), quant])
        if steps:
            job.status = "running"
            await job.run_cmds(steps)
    if tmp16 != final:  # as big as the original model; with F16 output it is the result itself
        tmp16.unlink(missing_ok=True)
    if job.status == "stopped":
        return
    if job.status == "done" and final.exists():
        job.cfg.update(gguf=str(final), gguf_quant=quant)
        if not job.cfg.get("keep_merged") and adapter.exists():  # full fine-tuning: merged/ is the model itself
            shutil.rmtree(merged, ignore_errors=True)
        shutil.rmtree(out / "checkpoints", ignore_errors=True)
        job.phase("done")
    else:
        job.cfg.setdefault("export_error", "GGUF export failed – see the log")
    job.status, job.ended = "done", time.time()
    job.save()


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
            if c.startswith(("[Automatic self-check", "[Your output was cut", "[Your tool call could not be read")):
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
        raise RuntimeError("Unknown knowledge base")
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
            raise RuntimeError("The knowledge base is empty – index it first")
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
                        raise RuntimeError(f"The model does not answer: {e}")
                    continue
                for p in _parse_pairs(out)[:per_chunk + 1]:
                    if len(p["q"]) > 5 and len(p["a"]) > 5:
                        msgs = ([{"role": "system", "content": system}] if system else []) + [
                            {"role": "user", "content": p["q"]}, {"role": "assistant", "content": p["a"]}]
                        fh.write(json.dumps({"messages": msgs}, ensure_ascii=False) + "\n")
                        n += 1
        t.progress(len(rows), detail=f"{n} examples")
        if not n:
            raise RuntimeError("The model gave no usable question-answer pairs")
        return {"name": f.stem, "examples": n}

    return tasks.start("dataset", f"Dataset: {name}", run, ref=name)


# ------------------------------------------------------------------ export to Ollama
LLAMA_CPP_REPO = "https://github.com/ggml-org/llama.cpp"
TOOLS_DIR = DATA_DIR / "tools"
CONVERTER_DIRS = ["gguf-py", "conversion"]


def converter_dir() -> Path:
    from .config import load
    user = (load().get("train") or {}).get("llama_cpp_dir") or ""
    if user and (Path(user) / "convert_hf_to_gguf.py").exists():
        return Path(user)
    own = TOOLS_DIR / "llama.cpp"
    if (own / "convert_hf_to_gguf.py").exists():  # a checkout made earlier (or updated by you) wins
        return own
    from . import bundled
    return bundled.converter_dir() or own  # the installer's copy; else cloned on first export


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
        raise RuntimeError("GGUF conversion needs git (or set the llama.cpp folder in the advanced settings)")
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    return [[git, "clone", "--depth", "1", "--filter=blob:none", "--sparse", LLAMA_CPP_REPO, str(d)],
            [git, "-C", str(d), "sparse-checkout", "set", *CONVERTER_DIRS]]


def _ollama_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9._\-:]+", "-", name.lower()).strip("-") or "flintbox-model"


_NOWIN = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}


def _free_ollama_name(jid: str, name: str, exe: str) -> str:
    """`name`, or with a number when another run or another model of the user has it: `ollama create` replaces without a question."""
    taken = set()
    try:
        out = subprocess.run([exe, "list"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15, **_NOWIN).stdout
        taken = {x.split()[0].lower().removesuffix(":latest") for x in out.splitlines()[1:] if x.strip()}
    except (OSError, subprocess.SubprocessError):
        pass  # then at least the other runs count
    if job_cfg(jid).get("ollama_model"):
        taken.discard(job_cfg(jid)["ollama_model"].lower().removesuffix(":latest"))  # its own: set up again
    for d in JOBS.iterdir() if JOBS.exists() else []:
        if d.name != jid and (meta := read_meta(d)):
            taken |= {str(meta["cfg"].get("ollama_model") or "").lower().removesuffix(":latest")}
    taken |= {j.cfg["model"].lower().removesuffix(":latest") for j in JOBS_LIVE.values()
              if j.kind == "ollama" and j.status == "running" and j.cfg.get("source") != jid and j.cfg.get("model")}
    base, colon, tag = name.partition(":")
    for i in range(1, 1000):
        new = (base if i == 1 else f"{base}-{i}") + colon + tag
        if new.lower().removesuffix(":latest") not in taken:  # "Support" and "support" are one model for Ollama
            return new
    return name


def start_ollama_import(jid: str, model_name: str = "") -> Job:
    """A finished run's standalone GGUF -> an Ollama model (`ollama create`). It is NOT added to Flintbox's model picker:
    that is a separate, manual step (set_in_flintbox)."""
    exe = shutil.which("ollama")
    if not exe:
        raise RuntimeError("Ollama is not installed (ollama.com)")
    cfg = job_cfg(jid)
    gguf = cfg.get("gguf")
    if not gguf or not Path(gguf).exists():
        raise RuntimeError("This run has no GGUF yet – export it first")
    name = _free_ollama_name(jid, _ollama_slug(model_name or cfg.get("name") or "flintbox-model"), exe)
    job = Job("ollama", {"name": f"Ollama: {name}", "model": name, "source": jid})
    JOBS_LIVE[job.id] = job
    mf = job.dir / "Modelfile"
    from .builder import modelfile_extra
    mf.write_text(f'FROM "{gguf}"\n' + modelfile_extra(cfg), encoding="utf-8")

    async def run():
        await job.run_cmds([[exe, "create", name, "-f", str(mf)]])
        if job.status == "done":
            save_job_cfg(jid, ollama_model=name)

    job.go(run())
    return job


def remove_ollama(jid: str):
    cfg = job_cfg(jid)
    name = cfg.get("ollama_model")
    if not name:
        return
    set_in_flintbox_ollama(name, False)
    exe = shutil.which("ollama")
    if exe:
        subprocess.run([exe, "rm", name], capture_output=True, timeout=60)
    save_job_cfg(jid, ollama_model="")


def set_in_flintbox_ollama(name: str, on: bool):
    from .config import load, save
    from .hub import is_ollama
    cfg = load()
    p = next((p for p in cfg["providers"] if is_ollama(p)), None)
    if on:
        from .hub import _add_ollama_model
        _add_ollama_model(name)
        return
    if p and name in (p.get("models") or []):
        p["models"] = [m for m in p["models"] if m != name]
        if cfg["active"].get("provider") == p["id"] and cfg["active"].get("model") == name:
            cfg["active"]["model"] = (p["models"] or [""])[0]
        save(cfg)


def ollama_in_flintbox(name: str) -> bool:
    from .config import load
    from .hub import is_ollama
    return any(name in (p.get("models") or []) for p in load()["providers"] if is_ollama(p))


# ------------------------------------------------------------------ my models: every finished training run
def my_models() -> list[dict]:
    from . import engine
    _dirs()
    engines = engine.models()
    busy = {}
    for j in JOBS_LIVE.values():
        if j.status == "running" and j.cfg.get("source"):
            busy.setdefault(j.cfg["source"], []).append(j.kind)
    out = []
    for d in newest_first(JOBS):
        meta = read_meta(d)
        if not meta or meta["kind"] not in ("train", "build"):
            continue
        kind = meta["kind"]
        cfg, jid = meta["cfg"], meta["id"]
        od = job_out(jid, cfg)
        if kind == "train" and not ((od / "adapter").exists() or (od / "merged" / "config.json").exists()):
            continue
        if kind == "train" and meta["status"] in ("stopped", "failed", "interrupted") and checkpoint(jid, cfg):
            continue  # not finished: it can be continued on the training page
        if kind == "build" and not ((od / "model" / "config.json").exists() or meta["status"] == "running"):
            continue
        files = []
        for p in [Path(cfg["gguf"])] if cfg.get("gguf") else []:
            if p.exists():
                files.append({"kind": "gguf", "path": str(p), "size": p.stat().st_size})
        if (od / "adapter-lora.gguf").exists():
            files.append({"kind": "adapter-gguf", "path": str(od / "adapter-lora.gguf"), "size": (od / "adapter-lora.gguf").stat().st_size})
        for sub, k in (("adapter", "adapter"), ("model", "model"), ("merged", "model")):
            if (od / sub).is_dir():
                files.append({"kind": k, "path": str(od / sub), "size": sum(f.stat().st_size for f in (od / sub).glob("*") if f.is_file())})
        deps = []
        for m in engines:
            if m.get("job") == jid and (engine.is_poly(m) or not m.get("gguf") or Path(m["gguf"]).exists()):  # without its file it cannot start
                deps.append({"engine": "adapter" if m.get("loras") else "gguf", "id": m["id"], "name": m.get("name"),
                             "listed": m.get("listed", True), "port": m.get("port"), "quant": m.get("quant")})
        if cfg.get("ollama_model"):
            deps.append({"engine": "ollama", "id": cfg["ollama_model"], "name": cfg["ollama_model"],
                         "listed": ollama_in_flintbox(cfg["ollama_model"])})
        design = cfg.get("design") or {}
        if cfg.get("gguf") and not Path(cfg["gguf"]).exists() and meta["status"] != "running" and not cfg.get("export_error"):
            cfg = {**cfg, "export_error": "The GGUF file was deleted or moved. It can be made again."}
        if not cfg.get("gguf") and meta["status"] in ("stopped", "failed", "interrupted") and not cfg.get("export_error"):
            cfg = {**cfg, "export_error": f"The build {'was ' if meta['status'] != 'failed' else ''}{meta['status']} – the last saved model can still be exported"
                   if kind == "build" else "The training is finished, but its last step (merging or exporting) was not. The adapter can be used."}
        out.append({"id": jid, "kind": kind, "name": cfg.get("name") or jid, "base_model": cfg.get("base_model", ""),
                    "method": cfg.get("method") or ("build" if kind == "build" else "lora"),
                    "design": {k: design.get(k) for k in ("arch", "start", "teacher")} if design else None,
                    "started": meta["started"], "ended": meta["ended"], "status": meta["status"], "folder": str(od),
                    "quant": cfg.get("gguf_quant"), "export_error": cfg.get("export_error"), "error": cfg.get("error"), "files": files,
                    "deployments": deps, "busy": busy.get(jid, []) + (["train"] if meta["status"] == "running" else [])})
    return out
