"""Work on a rented GPU machine: a training run of Flintbox Model Builder, and a language model for Flintbox Data Prep.

The work runs detached on the machine (machine_agent.py), so neither a broken connection nor a crash of Flintbox ends it,
and neither lets it run on without end: every piece of work has a time limit that the machine itself keeps, and a machine
that is set to stop does so when Flintbox has been silent for the idle time and nothing runs any more."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import re
import secrets
import shutil
import time
import uuid
from pathlib import Path

from . import dataprep, machines, train
from .machines import Link, Tunnel

POLL = 6.0
CHECKPOINT_MAX = 2 * 10**9  # smaller checkpoints are also kept here: a run survives the loss of the whole machine
SILENT = 45 * 60  # seconds without a word from a language model that is being started
PREFIX = "machine:"  # a Data Prep model choice "machine:<id>"

TRAIN_ENV = {"torch_index": train.TORCH_INDEX["cuda"], "packages": [*train.PKGS, "bitsandbytes>=0.45"]}
LLM_ENV = {"own": True, "packages": ["vllm"]}  # vLLM needs exactly its own PyTorch


def settings(cfg: dict) -> dict:
    """The machine of a run and its limits, checked before anything starts."""
    machines.allowed()
    m = machines.get(cfg["machine"])
    if not m.get("host_keys"):
        raise RuntimeError(f"Check {m['name']} first and confirm its identity (Rented machines)")
    if not cfg.get("send_data"):
        raise RuntimeError(f"The training data would be copied to {m['name']}, a computer of somebody else. Allow it with “Send the "
                           "training data to this machine”.")
    return m


def _gb(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def _log(job, text: str):
    with open(job.log, "a", encoding="utf-8") as fh:
        fh.write(f"[{time.strftime('%H:%M:%S')}] {text}\n")


def _say(job):
    def say(text: str):
        _log(job, text)
        job.phase(text)
    return say


class _Progress:
    """At most one line every few seconds about a long transfer."""

    def __init__(self, job, what: str):
        self.job, self.what, self.t = job, what, time.time()

    def __call__(self, done: int, total: int):
        if time.time() - self.t > 5:
            self.t = time.time()
            self.job.phase(f"{self.what}: {_gb(done)} of {_gb(total)}")


# ------------------------------------------------------------------ shared steps
async def _environment(link: Link, job, kind: str, spec: dict, owner: str) -> dict:
    """The Python environment on the machine; made on the first use, which takes some minutes."""
    e = await link.steady(lambda: link.call("env", {"kind": kind, "spec": spec}))
    if e["ready"]:
        return e
    job.phase("setting up the machine (the first time takes some minutes)")
    name = f"setup-{uuid.uuid4().hex[:8]}"
    st = await _follow(link, job, name, owner, start={"argv": [e["python_here"], e["agent"], "setup", json.dumps({"kind": kind, "spec": spec})]})
    if st["state"] != "done":
        raise _ended(st, "The setup of the machine")
    return await link.steady(lambda: link.call("env", {"kind": kind, "spec": spec}))


class WorkEnded(RuntimeError):
    """The command on the machine is over, and not with a result."""


def _ended(st: dict, what: str) -> WorkEnded:
    why = {"limit": "was ended at the time limit", "stopped": "was stopped", "lost": "ended because the machine was restarted",
           "missing": "is not on the machine any more", "unused": "was ended because Flintbox was silent for too long"}
    return WorkEnded(f"{what} {why.get(st['state'], 'failed – see the log')}")


async def _start(link: Link, args: dict, env: dict | None = None) -> dict:
    # asking twice is harmless: a command with this name that was started already is only reported
    return await link.steady(lambda: link.call("start", args, json.dumps(env or {}).encode()))


async def _follow(link: Link, job, name: str, owner: str, start: dict | None = None, env: dict | None = None, out: str = "",
                  at: dict | None = None, checkpoint=None) -> dict:
    """Wait for a command on the machine; its log and metrics become those of the job. A stopped job stops it."""
    if start:
        await _start(link, {"name": name, **start}, env)
    at = at if at is not None else {}
    asked = False
    while True:
        st = await link.steady(lambda: link.call("status", {"name": name, "owner": owner, "out": out, "log_at": at.get("log", 0),
                                                            "metrics_at": at.get("metrics", 0)}))
        for key, path in (("log", job.log), ("metrics", job.dir / "metrics.jsonl")):
            if st.get(key):
                with open(path, "ab") as fh:
                    fh.write(base64.b64decode(st[key]))
        moved = (at.get("log"), at.get("metrics")) != (st.get("log_at"), st.get("metrics_at"))
        at.update(log=st.get("log_at", 0), metrics=st.get("metrics_at", 0))
        if moved and job.cfg.get("remote_at") is at:
            job.save()  # where to go on reading after a restart of Flintbox
        if checkpoint and st.get("checkpoint"):
            checkpoint(st["checkpoint"])
        if st["state"] != "running":
            return st
        if job.status != "running" and not asked:
            asked = True
            job.phase("stopping: the machine saves a checkpoint")
            await link.steady(lambda: link.call("stop", {"name": name}))
            if name == job.cfg.get("attempt"):
                job.cfg["stop_sent"] = name
                job.save()
        end = time.monotonic() + (1 if asked else POLL)
        while (left := end - time.monotonic()) > 0 and (asked or job.status == "running"):  # Stop is passed on at once
            await asyncio.sleep(min(0.5, left))


# ------------------------------------------------------------------ Model Builder: a training run
def _local_model(base: str) -> Path | None:
    p = Path(base).expanduser()
    return p if (p.is_absolute() or "\\" in base) and p.is_dir() else None


def _inputs(job) -> tuple[list[tuple[Path, str]], dict]:
    """What the run needs on the machine, as (local file, path there), and its configuration. Only that: the sources and
    the cache of a Data Prep folder stay here, and so do the paths of this computer."""
    c, run = job.cfg, f"runs/{job.id}"
    files = [(train.SCRIPT, f"{run}/train_script.py")]
    drop = {"out_dir", "output_root", "machine", "send_data", "remote_at", "attempt", "backend", "dataset", "error", "gguf",
            "export_error", "machine_name", "bring"}
    full = {k: v for k, v in c.items() if k not in drop}
    if c.get("data_dir"):
        d = Path(c["data_dir"])
        man = json.loads((d / dataprep.MANIFEST).read_text(encoding="utf-8")).get("files") or {}
        kind = c.get("data_format") or "chat"
        keep = {kind: man.get(kind)}
        rels = man.get("text") or [] if kind == "text" else [x for x in (man.get(kind) or {}).values() if x]
        job.dir.joinpath("remote-manifest.json").write_text(json.dumps({"files": keep}), encoding="utf-8")
        files.append((job.dir / "remote-manifest.json", f"{run}/data/{dataprep.MANIFEST}"))
        for r in rels:
            src = (d / r).resolve()
            if not src.is_relative_to(d.resolve()):
                raise RuntimeError("The Data Prep folder points to a file outside of it")
            if src.is_file():
                files.append((src, f"{run}/data/{r}"))
        full["data_dir"] = "data"
    else:
        files.append((job.dir / "dataset.jsonl", f"{run}/dataset.jsonl"))
        full["dataset_path"] = "dataset.jsonl"
    if base := _local_model(c["base_model"]):
        files += [(p, f"{run}/base/{p.relative_to(base).as_posix()}") for p in sorted(base.rglob("*"))
                  if p.is_file() and not any(x.startswith(".") for x in p.relative_to(base).parts)]
        full["base_model"] = "base"
    return files, full


async def _upload(link: Link, job, files: list[tuple[Path, str]], what: str):
    total, done = sum(p.stat().st_size for p, _ in files), 0
    show = _Progress(job, what)
    _log(job, f"{what}: {len(files)} files, {_gb(total)}")
    for p, rel in files:
        if job.status != "running":
            return
        await link.put(p, rel, lambda n, d=done: show(d + n, total))
        done += p.stat().st_size


class _Checkpoints:
    """Copies new checkpoints home while the training goes on, when they are small enough (LoRA: yes, all weights: no)."""

    def __init__(self, link: Link, job, out: str):
        self.link, self.job, self.out, self.step, self.task = link, job, out, 0, None
        self.home = train.job_out(job.id, job.cfg) / "checkpoints"

    def __call__(self, step: int):
        if step > self.step and (self.task is None or self.task.done()):
            self.step = step
            self.task = asyncio.create_task(self._copy(step))

    async def _copy(self, step: int):
        tmp, to = self.home / f"new-{step}", self.home / f"checkpoint-{step}"
        if to.exists():
            return
        try:
            await self.link.fetch(f"{self.out}/checkpoints/checkpoint-{step}", tmp, kinds=machines.CHECKPOINT, most=CHECKPOINT_MAX)
            if not (tmp / "trainer_state.json").exists():
                raise RuntimeError("it is not complete")
            for old in self.home.glob("checkpoint-*"):
                shutil.rmtree(old, ignore_errors=True)
            tmp.rename(to)
            _log(self.job, f"checkpoint of step {step} is also on this computer now")
        except (RuntimeError, OSError) as e:  # the machine replaced it by a newer one, or it is too big
            _log(self.job, f"checkpoint of step {step} stays on the machine only: {e}")
            shutil.rmtree(tmp, ignore_errors=True)

    async def finish(self):
        if self.task:
            await asyncio.gather(self.task, return_exceptions=True)


def start(job, resume: bool = False, only_attach: bool = False):
    """Run (or go on with) a training job on its machine, as the job's task."""
    train.JOBS_LIVE[job.id] = job

    async def run():
        try:
            await _train(job, resume, only_attach)
        except Exception as e:  # noqa: BLE001
            if job.status == "running":
                _log(job, f"ERROR: {e}")
                job.cfg["error"] = str(e)[:500]
                # only looked after it: anything but a failed training leaves it as it was, and Continue tries again
                job.status = "interrupted" if only_attach and not isinstance(e, WorkEnded) else "failed"
        if job.status != "done" or job.ended is None:
            job.ended = time.time()
        job.save()
    job.task = asyncio.create_task(run())
    return job


def _complete(st: dict) -> bool:
    """Is the training itself complete and saved on the machine? Also when Stop or the time limit came after it, during the merge."""
    return st["state"] == "done" or st["state"] != "running" and isinstance(st.get("trained"), dict)


async def _train(job, resume: bool, only_attach: bool):
    m = machines.get(job.cfg["machine"])
    say = _say(job)
    link = Link(m, say)
    run, out = f"runs/{job.id}", f"runs/{job.id}/out"
    job.cfg.pop("error", None)
    job.phase(f"connecting to {m['name']}")
    await link.steady(link.install, patience=60 if only_attach else 300, alive=lambda: job.status == "running")
    st = {"state": "missing"}
    if job.cfg.get("attempt"):
        st = await link.steady(lambda: link.call("status", {"name": job.cfg["attempt"], "out": out}))
    going = st["state"] == "running"  # it never stopped: Flintbox did
    if only_attach and not going and not _complete(st):
        await _leave(link, job, False)  # after a restart nothing on the machine counts the idle time any more
        raise RuntimeError(f"The run is not going on any more ({st['state']}). Continue goes on from its last checkpoint.")
    await link.begin(job.id, f"training {job.cfg.get('name')}", 0 if going else m["max_hours"] * 3600)
    safe = False
    try:
        async with link.signs_of_life(job.id):
            copies = _Checkpoints(link, job, out)
            if not going and not _complete(st):
                info = await link.steady(lambda: link.call("info", {"platform": m["platform"]}))
                if not info["gpus"]:
                    raise RuntimeError("This machine has no NVIDIA GPU that works (nvidia-smi finds none)")
                _log(job, f"{m['name']}: {len(info['gpus'])} × {info['gpus'][0]['name']}, {info['free_gb']} GB free; time limit "
                          f"{m['max_hours']:g} h")
                if m["stop"] and not info["stop_method"]:
                    _log(job, "NOTE: this machine cannot stop itself. Stop or delete it at the provider when the run is over.")
                await _begin_attempt(link, job, info["root"], run, out, resume)
            job.cfg.setdefault("remote_at", {})
            st = await _follow(link, job, job.cfg["attempt"], job.id, out=out, at=job.cfg["remote_at"], checkpoint=copies)
            job.cfg["stop_sent"] = job.cfg["attempt"]  # its work there is over: a Stop from now on concerns this computer only
            job.save()
            await copies.finish()
            if _complete(st):
                show = _Progress(job, "bringing the results home")
                job.phase("bringing the results home")
                half = st["state"] != "done" and not st["trained"].get("merged")  # it was ended during the merge
                left = await link.fetch(out, train.job_out(job.id, job.cfg), skip=["checkpoints", *(["merged"] if half else [])], progress=show)
                if left:
                    _log(job, "left on the machine (kinds of files Flintbox does not take from there): " + ", ".join(left[:20]))
                shutil.rmtree(train.job_out(job.id, job.cfg) / "checkpoints", ignore_errors=True)
                await link.steady(lambda: link.call("delete", {"path": run}, timeout=600))  # the data does not stay there
                safe = True
        if not _complete(st):
            safe = st["state"] == "limit"  # paid time is over; the checkpoint stays on its disk
            if job.status == "running":
                raise _ended(st, "The training")
    except asyncio.CancelledError:  # Flintbox is being closed: the training goes on, with its time limit
        raise
    except BaseException:
        await _leave(link, job, safe)
        raise
    await _leave(link, job, safe)
    if st["state"] != "done" and _complete(st):  # what was paid for is here; nothing has to be trained again
        why = {"stopped": "it was stopped", "limit": "the time limit was over"}.get(st["state"], "the work on the machine ended")
        job.cfg["export_error"] = f"The training is complete, but {why} before the GGUF could be made. Export again makes it on this computer."
        job.status = "done"
        job.phase("done")
        return
    if job.status != "running":
        return
    from . import trainenv
    if not (train.job_out(job.id, job.cfg) / "merged").exists():
        job.cfg["export_error"] = "Only the adapter was brought home, so there is no standalone GGUF"
    elif not trainenv.ready():
        job.cfg["export_error"] = "For the GGUF, install the training environment on this computer, then export again"
    else:
        await train.export_gguf(job)
        return
    job.status = "done"
    job.phase("done")


async def _leave(link: Link, job, now: bool):
    with contextlib.suppress(RuntimeError):  # unreachable: the machine does this by itself after the idle time
        _log(job, _goodbye(link.m, now, await link.release(job.id, now=now)))


def _goodbye(m: dict, now: bool, r: dict) -> str:
    if r.get("running"):
        return f"The work goes on on {m['name']}, at most until its time limit. Continue looks after it again."
    if r.get("halted"):
        return f"{m['name']} is stopping. {machines.PLATFORMS[m['platform']]['billed']}"
    if not m["stop"]:
        return f"{m['name']} IS STILL RUNNING and costs money: it is not set to stop by itself."
    if now:
        return f"{m['name']} COULD NOT BE STOPPED: stop it on the provider's page, or it goes on costing money."
    return f"{m['name']} stops by itself in {m['idle_minutes']} minutes unless new work starts, if it can (see Rented machines)."


async def _begin_attempt(link: Link, job, root: str, run: str, out: str, resume: bool):
    """Environment, data, script: then the training starts on the machine."""
    env = await _environment(link, job, "train", TRAIN_ENV, job.id)
    if job.status != "running":
        raise RuntimeError("Stopped")
    files, full = await asyncio.to_thread(_inputs, job)
    name = f"{job.id}-{uuid.uuid4().hex[:6]}"
    if resume:
        here = train.checkpoint(job.id, job.cfg)
        there = (await link.steady(lambda: link.call("status", {"name": job.cfg.get("attempt") or name, "out": out}))).get("checkpoint", 0)
        if here and int(here.rsplit("-", 1)[-1]) > (there or 0):  # another machine, or the old one lost its disk
            files += [(p, f"{out}/checkpoints/{Path(here).name}/{p.relative_to(here).as_posix()}")
                      for p in sorted(Path(here).rglob("*"), key=lambda p: p.name == "trainer_state.json") if p.is_file()]
    full.update(output_dir=f"{root}/{out}", metrics_path=f"{root}/jobs/{name}/metrics.jsonl", resume=resume,
                finish_file=f"{root}/jobs/{name}/finish", merge=job.cfg["method"] != "full" and job.cfg.get("bring") != "adapter")
    for k in ("data_dir", "dataset_path"):
        if full.get(k):
            full[k] = f"{root}/{run}/{full[k]}"
    if full["base_model"] == "base":
        full["base_model"] = f"{root}/{run}/base"
    conf = job.dir / "remote-config.json"
    conf.write_text(json.dumps(full, indent=2), encoding="utf-8")
    await _upload(link, job, [*files, (conf, f"{run}/config.json")], "sending the data")
    if job.status != "running":
        raise RuntimeError("Stopped")
    job.cfg.update(attempt=name, remote_at={})
    job.save()
    _log(job, "starting the training" + (" from the last checkpoint" if resume else ""))
    await _start(link, {"name": name, "argv": [env["python"], f"{root}/{run}/train_script.py", f"{root}/{run}/config.json"],
                        "cwd": run, "grace": 300}, _child_env(link.m, root))


def _child_env(m: dict, root: str) -> dict:
    """The models go to the volume that outlives a stop. The Hugging Face token only when the machine may have it."""
    from .config import load
    env = {"HF_HOME": f"{root}/hf", "USE_HUB_KERNELS": "NO", "CUDA_VISIBLE_DEVICES": "0"}
    tok = (load().get("secrets") or {}).get("HF_TOKEN")
    if tok and m.get("hf_token"):
        env["HF_TOKEN"] = tok
    return env


async def _pass_on_stop(job, patience: float = 60):
    """The user stopped this run, but its machine does not know it yet: tell it, or the training goes on and is paid for."""
    link = Link(machines.get(job.cfg["machine"]), _say(job))
    await link.steady(link.install, patience=patience)
    await link.steady(lambda: link.call("stop", {"name": job.cfg["attempt"]}), patience=patience)
    job.cfg["stop_sent"] = job.cfg["attempt"]
    job.save()
    return link


def _stop_later(jid: str, meta: dict):
    """After a start of Flintbox: pass on a Stop that did not reach the machine before Flintbox ended."""
    job = train.Job("train", meta["cfg"], jid=jid)
    job.status, job.started, job.ended = "stopped", meta["started"], meta.get("ended")
    job.save()
    train.JOBS_LIVE[jid] = job

    async def run():
        try:
            _log(job, "telling the machine that this run was stopped")
            await _leave(await _pass_on_stop(job), job, False)
        except (RuntimeError, OSError) as e:
            _log(job, f"the machine could not be told that the run was stopped: {e}. It goes on there until its time limit.")
    job.task = asyncio.create_task(run())


def reattach():
    """After a start of Flintbox Model Builder: runs that were going on a machine when it ended are looked after again."""
    n = 0
    for d in train.JOBS.iterdir() if train.JOBS.exists() else []:
        try:
            meta = json.loads((d / "job.json").read_text(encoding="utf-8"))
            c = meta.get("cfg") or {}
            if (meta.get("status") == "stopped" and c.get("attempt") and c.get("stop_sent") != c["attempt"] and d.name not in train.JOBS_LIVE
                    and time.time() - meta["started"] < (float(machines.get(c["machine"])["max_hours"]) + 1) * 3600):
                machines.allowed()
                _stop_later(d.name, meta)
                continue
            if (meta.get("status") != "running" or not (meta.get("cfg") or {}).get("attempt") or d.name in train.JOBS_LIVE
                    or time.time() - meta["started"] > 40 * 86400):
                continue
            machines.allowed()
            machines.get(meta["cfg"]["machine"])
        except (OSError, ValueError, KeyError, RuntimeError):
            continue
        job = train.Job("train", meta["cfg"], jid=d.name)
        job.started = meta["started"]
        _log(job, "Flintbox was restarted: looking for the run on its machine")
        start(job, resume=True, only_attach=True)
        n += 1
    return n


def unsettled() -> list:
    """Runs on rented machines that were stopped here, while their machine does not know it yet."""
    return [j for j in list(train.JOBS_LIVE.values()) if j.task and not j.task.done() and j.status == "stopped"
            and j.cfg.get("attempt") and j.cfg.get("stop_sent") != j.cfg["attempt"]]


async def close():
    """Flintbox ends: let go of the work on rented machines (it goes on there), one after the other. Python can hang when
    everything is cancelled at once while an ssh is just being started."""
    for job in list(train.JOBS_LIVE.values()):
        if job.task and not job.task.done() and (job.cfg.get("machine") or job.cfg.get("on_machine")):
            if job in unsettled():
                with contextlib.suppress(asyncio.TimeoutError, RuntimeError, OSError):  # else the next start does it
                    await asyncio.wait_for(_pass_on_stop(job, 3), 4)
            job.task.cancel()
            await asyncio.wait([job.task], timeout=5)


# ------------------------------------------------------------------ Data Prep: a language model on the machine
def is_machine(choice: dict) -> bool:
    return str(choice.get("provider") or "").startswith(PREFIX)


def provider(choice: dict) -> dict:
    """The connection that a "machine:<id>" choice stands for, before it exists. remote: not a model of this computer."""
    machines.allowed()
    m = machines.get(choice["provider"][len(PREFIX):])
    if not m.get("host_keys"):
        raise RuntimeError(f"Check {m['name']} first and confirm its identity (Rented machines)")
    if not re.fullmatch(r"[\w.\-]{1,96}/[\w.\-]{1,96}", choice.get("model") or ""):
        raise RuntimeError(f"Enter the Hugging Face name of the model that runs on {m['name']}, for example Qwen/Qwen3-32B")
    return {"id": choice["provider"], "name": m["name"], "base_url": "", "remote": True}


def llm_argv(env: dict, model: str, gpus: int) -> list[str]:
    n = 1
    while n * 2 <= gpus:
        n *= 2
    return [f"{env['bin']}/vllm", "serve", model, "--host", "127.0.0.1", "--port", "{port}", "--max-model-len", "auto",
            *(["--tensor-parallel-size", str(n)] if n > 1 else [])]


class _SteadyLLM:
    """The language model behind the tunnel: a request that a broken connection cost is asked again."""

    def __init__(self, llm, check, patience: float = 900):
        self.llm, self.model, self.check, self.patience = llm, llm.model, check, patience

    async def complete(self, *a, **kw):
        tries = 0
        while True:
            try:
                return await self.llm.complete(*a, **kw)
            except Exception:
                tries += 1
                if tries > 5 or await self.check():
                    if tries > 2:  # the server answers, and still it fails: not the connection
                        raise
                until = time.monotonic() + self.patience
                while not await self.check():
                    if time.monotonic() > until:
                        raise
                    await asyncio.sleep(3)


@contextlib.asynccontextmanager
async def language_model(job, choice: dict):
    """A vLLM server on the machine, only for this work: reachable through an encrypted tunnel, with a key of its own."""
    import httpx

    from .llm import LLM
    provider(choice)
    m, model = machines.get(choice["provider"][len(PREFIX):]), choice["model"]
    link = Link(m, _say(job))
    job.phase(f"connecting to {m['name']}")
    await link.steady(link.install, patience=300, alive=lambda: job.status == "running")
    await link.begin(job.id, f"Data Prep: {job.cfg.get('name')}", m["max_hours"] * 3600)
    name, key, ok = f"llm-{uuid.uuid4().hex[:8]}", secrets.token_urlsafe(32), False
    follow, closing = None, False
    try:
        async with link.signs_of_life(job.id):
            info = await link.steady(lambda: link.call("info", {"platform": m["platform"]}))
            if not info["gpus"]:
                raise RuntimeError("This machine has no NVIDIA GPU that works (nvidia-smi finds none)")
            if m["stop"] and not info["stop_method"]:
                _log(job, "NOTE: this machine cannot stop itself. Stop or delete it at the provider when the work is over.")
            env = await _environment(link, job, "llm", LLM_ENV, job.id)
            if job.status != "running":
                raise RuntimeError("Stopped")
            job.phase(f"starting {model} on {m['name']} (the download takes a while the first time)")
            child = {**_child_env(m, info["root"]), "VLLM_API_KEY": key}
            child.pop("CUDA_VISIBLE_DEVICES")
            st = await _start(link, {"name": name, "argv": llm_argv(env, model, len(info["gpus"])), "service": True, "port": True}, child)
            follow = asyncio.create_task(_follow(link, _Quiet(job), name, job.id))
            async with Tunnel(link, st["port"]) as tun:
                base = lambda: f"http://127.0.0.1:{tun.port}/v1"  # noqa: E731
                heard = time.monotonic()

                async def answers() -> bool:
                    try:
                        async with httpx.AsyncClient(timeout=15, trust_env=False) as c:
                            return (await c.get(base() + "/models", headers={"Authorization": f"Bearer {key}"})).status_code == 200
                    except httpx.HTTPError:
                        return False

                async def usable() -> bool:
                    if follow.done():
                        raise RuntimeError(str(_ended(follow.result(), "The language model")) if not follow.exception()
                                           else str(follow.exception()))
                    if job.status != "running":
                        raise asyncio.CancelledError
                    return await answers()
                try:
                    said = job.dir / "language-model.txt"
                    size = 0
                    while not await usable():
                        now = said.stat().st_size if said.exists() else 0
                        if now != size:
                            size, heard = now, time.monotonic()
                        if time.monotonic() - heard > SILENT:  # the machine is paid for by the hour
                            raise RuntimeError(f"{model} did not start: nothing has happened on {m['name']} for {SILENT // 60} minutes. "
                                               "See language-model.txt in the job's folder.")
                        await asyncio.sleep(3)
                    tun.settled = True
                except asyncio.CancelledError:
                    raise RuntimeError("Stopped") from None
                job.phase(f"{model} answers on {m['name']}")
                llm = LLM({"id": choice["provider"], "name": m["name"], "base_url": base(), "api_key": key, "remote": True}, model, timeout=900)
                yield _SteadyLLM(llm, usable)
                ok = job.status == "running"
    except asyncio.CancelledError:  # Flintbox is being closed: the machine ends the unused model after the idle time
        closing = True
        raise
    finally:
        if follow:
            follow.cancel()
            await asyncio.gather(follow, return_exceptions=True)
        if not closing:
            with contextlib.suppress(RuntimeError):
                await link.steady(lambda: link.call("stop", {"name": name}), patience=120)
            await _leave(link, job, ok)


class _Quiet:
    """The job as _follow sees it while the language model runs: its log goes to the job's folder, not into the page's."""

    def __init__(self, job):
        self.dir, self.cfg, self.status = job.dir, {}, "running"
        self.log = job.dir / "language-model.txt"

    def save(self):
        pass

    def phase(self, text: str):
        pass
