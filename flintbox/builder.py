"""Flintbox Model Builder › New model (formerly Flintbox LLM Builder): design a small language model, size it for the hardware, train it (with knowledge from an existing
small model) and export it as an Ollama-compatible GGUF.

Three ways to start (`design["start"]`):
  inherit  – keep the most important layers of a teacher model, then heal it with distillation (fastest to a good model)
  distill  – a new, randomly initialised model with the teacher's tokenizer, trained to imitate the teacher
  scratch  – a fully from-scratch mini model: its own tokenizer, Llama architecture, no teacher weights
             (the teacher can still write training text for it before training starts)

Architectures: qwen35 (Qwen 3.5 / 3.6 hybrid – Gated DeltaNet + gated attention, 3:1), qwen3 (dense), llama (mini).
The training itself runs build_script.py in the training environment (see train.py); this module does the planning,
the hardware check and the GGUF export. The training text comes from a folder made by Flintbox Data Prep (dataprep.py).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from . import train
from .config import IS_WIN

_NOWIN = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}

SCRIPT = Path(__file__).parent / "build_script.py"

# ------------------------------------------------------------------ hardware catalog
# Dense bf16/fp16 tensor throughput (TFLOPS) – rough public figures, used only for time estimates.
GPUS = [
    ("CPU only", 0, 1),
    ("RTX 3050 (8 GB)", 8, 18), ("RTX 3060 Laptop (6 GB)", 6, 22), ("RTX 3060 (12 GB)", 12, 25),
    ("RTX 3060 Ti (8 GB)", 8, 32), ("RTX 3070 Laptop (8 GB)", 8, 30), ("RTX 3070 (8 GB)", 8, 40),
    ("RTX 3080 Laptop (16 GB)", 16, 45), ("RTX 3080 (10 GB)", 10, 60), ("RTX 3090 (24 GB)", 24, 71),
    ("RTX 4060 Laptop (8 GB)", 8, 28), ("RTX 4060 (8 GB)", 8, 30), ("RTX 4060 Ti (16 GB)", 16, 44),
    ("RTX 4070 Laptop (8 GB)", 8, 40), ("RTX 4070 (12 GB)", 12, 58), ("RTX 4070 Ti Super (16 GB)", 16, 88),
    ("RTX 4080 (16 GB)", 16, 97), ("RTX 4090 (24 GB)", 24, 165), ("RTX 5060 Ti (16 GB)", 16, 47),
    ("RTX 5070 (12 GB)", 12, 62), ("RTX 5070 Ti (16 GB)", 16, 88), ("RTX 5080 (16 GB)", 16, 113),
    ("RTX 5090 (32 GB)", 32, 210), ("Tesla T4 (16 GB)", 16, 65), ("L4 (24 GB)", 24, 121),
    ("RTX 2000 Ada Laptop (8 GB)", 8, 24), ("RTX 3500 Ada Laptop (12 GB)", 12, 46), ("RTX 4000 Ada Laptop (12 GB)", 12, 58),
    ("RTX 5000 Ada Laptop (16 GB)", 16, 85), ("RTX A1000 Laptop (4 GB)", 4, 10), ("RTX A2000 Laptop (4 GB)", 4, 14),
    ("L40S (48 GB)", 48, 183), ("A100 (40 GB)", 40, 312), ("A100 (80 GB)", 80, 312), ("H100 (80 GB)", 80, 990),
]


def _match_gpu(name: str, vram: float) -> float:
    """TFLOPS of a detected GPU: the catalog entry whose model name it contains (laptop parts separately)."""
    n = name.lower().replace("geforce", "").replace("nvidia", "").strip()
    laptop = "laptop" in n
    best = None
    for label, v, tf in GPUS[1:]:
        model = label.split(" (")[0].lower()
        if re.search(rf"\b{re.escape(model.replace(' laptop', ''))}\b(?! ti\b| super\b)", n) and (" laptop" in model) == laptop:
            if best is None or abs(v - vram) < abs(best[0] - vram):
                best = (v, tf)
    return best[1] if best else 20.0


def hardware() -> dict:
    g = train.gpu_info()
    ram = 0.0
    try:
        if IS_WIN:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong),
                            ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
            m = MS()
            m.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            ram = m.total / 2**30
        else:
            ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except Exception:  # noqa: BLE001
        pass
    det = {"name": g.get("name", ""), "vram_gb": g.get("vram_gb", 0), "ram_gb": round(ram, 1)}
    det["tflops"] = _match_gpu(det["name"], det["vram_gb"]) if det["name"] else 1
    return {"detected": det, "catalog": [{"name": n, "vram_gb": v, "tflops": t} for n, v, t in GPUS]}


# ------------------------------------------------------------------ architectures and teachers
TEACHERS = {
    "qwen35": [
        {"id": "Qwen/Qwen3.5-0.8B", "params": 0.75, "hidden": 1024, "inter": 3584, "layers": 24, "heads": 8, "kv": 2, "head_dim": 256,
         "lin_k": 16, "lin_v": 16, "lin_dim": 128, "vocab": 248320},
        {"id": "Qwen/Qwen3.5-2B", "params": 1.88, "hidden": 2048, "inter": 6144, "layers": 24, "heads": 8, "kv": 2, "head_dim": 256,
         "lin_k": 16, "lin_v": 16, "lin_dim": 128, "vocab": 248320},
        {"id": "Qwen/Qwen3.5-4B", "params": 4.2, "hidden": 2560, "inter": 9216, "layers": 32, "heads": 16, "kv": 4, "head_dim": 256,
         "lin_k": 16, "lin_v": 32, "lin_dim": 128, "vocab": 248320},
    ],
    "qwen3": [
        {"id": "Qwen/Qwen3-0.6B", "params": 0.6, "hidden": 1024, "inter": 3072, "layers": 28, "heads": 16, "kv": 8, "head_dim": 128, "vocab": 151936},
        {"id": "Qwen/Qwen3-1.7B", "params": 1.7, "hidden": 2048, "inter": 6144, "layers": 28, "heads": 16, "kv": 8, "head_dim": 128, "vocab": 151936},
    ],
}
ARCHS = {
    "qwen35": {"label": "Qwen 3.5 / 3.6 hybrid", "desc": "Gated DeltaNet (linear attention) and gated full attention, 3:1 – the "
               "architecture of Qwen 3.5 and 3.6. Long context with a small KV cache."},
    "qwen3": {"label": "Qwen 3 (dense)", "desc": "Classic transformer with QK-norm and grouped-query attention. Trains fastest; very well supported."},
    "llama": {"label": "Llama (mini, own tokenizer)", "desc": "The most widely supported layout, with a small tokenizer trained on your data – "
              "for truly tiny from-scratch models."},
}


def teacher(arch: str, tid: str) -> dict | None:
    return next((t for t in TEACHERS.get(arch, []) if t["id"] == tid), None)


def _dims_from_hidden(arch: str, h: int, layers: int, inter: int, vocab: int) -> dict:
    hd = 64 if h < 512 else 128
    d = {"hidden": h, "layers": layers, "inter": inter, "vocab": vocab, "head_dim": hd}
    if arch == "llama":
        d["heads"] = max(2, h // 64)
        d["head_dim"] = h // d["heads"]
        d["kv"] = max(1, d["heads"] // 2) if d["heads"] % 2 == 0 else d["heads"]
    else:
        d["heads"] = max(2, (2 * h if arch == "qwen35" else h) // hd)
        d["kv"] = 2 if d["heads"] % 2 == 0 else 1
        if arch == "qwen35":
            ld = 64 if h < 768 else 128
            d.update(lin_dim=ld, lin_k=max(2, 2 * h // ld // 2), lin_v=max(2, 2 * h // ld))
    return d


def presets(arch: str, start: str, tid: str = "") -> list[dict]:
    """Ready-made sizes for the size advisor."""
    if start == "scratch" or arch == "llama":
        return [{"label": "Tiny", **_dims_from_hidden("llama", 256, 6, 768, 8192)},
                {"label": "Small", **_dims_from_hidden("llama", 384, 8, 1024, 16384)},
                {"label": "Medium", **_dims_from_hidden("llama", 512, 10, 1408, 16384)},
                {"label": "Large", **_dims_from_hidden("llama", 768, 12, 2048, 32000)}]
    t = teacher(arch, tid) or TEACHERS[arch][0]
    if start == "inherit":
        step = 4 if arch == "qwen35" else 2
        keep = sorted({max(step, round(t["layers"] * f / step) * step) for f in (1 / 3, 1 / 2, 2 / 3, 5 / 6)})
        base = {k: t[k] for k in ("hidden", "inter", "heads", "kv", "head_dim", "vocab", "lin_k", "lin_v", "lin_dim") if k in t}
        return [{"label": f"{k} of {t['layers']} layers", **base, "layers": k} for k in keep]
    v = t["vocab"]
    return [{"label": "XS", **_dims_from_hidden(arch, 384, 8, 1024, v)}, {"label": "S", **_dims_from_hidden(arch, 512, 12, 1536, v)},
            {"label": "M", **_dims_from_hidden(arch, 768, 16, 2304, v)}, {"label": "L", **_dims_from_hidden(arch, 1024, 20, 3072, v)}]


def layer_types(arch: str, n: int, every: int = 4) -> list[str]:
    if arch != "qwen35":
        return ["full_attention"] * n
    return ["linear_attention" if (i + 1) % every else "full_attention" for i in range(n)]


def params(arch: str, d: dict) -> dict:
    """Exact parameter counts of a design (embedding tied with the output head)."""
    h, inter, v = d["hidden"], d["inter"], d["vocab"]
    heads, kv, hd = d["heads"], d["kv"], d["head_dim"]
    mlp = 3 * h * inter + 2 * h
    per = []
    for t in layer_types(arch, d["layers"], d.get("every", 4)):
        if t == "linear_attention":
            kd, vd = d["lin_k"] * d["lin_dim"], d["lin_v"] * d["lin_dim"]
            att = h * (2 * kd + vd) + h * vd + 2 * h * d["lin_v"] + (2 * kd + vd) * 4 + 2 * d["lin_v"] + d["lin_dim"] + vd * h
        else:
            q = heads * hd * (2 if arch == "qwen35" else 1)
            att = h * q + 2 * h * kv * hd + heads * hd * h + (2 * hd if arch != "llama" else 0)
        per.append(att + mlp)
    emb = v * h
    return {"total": emb + sum(per) + h, "embed": emb, "layers": sum(per), "per_layer": per}


def _fmt(n: float) -> str:
    return f"{n / 1e9:.2f}B" if n >= 1e9 else f"{n / 1e6:.0f}M"


LOGIT_CHUNK = 128
# share of the GPU's peak the training reaches, as counted by estimate(), and a fixed cost per token (kernel launches,
# Python) that dominates tiny models. Calibrated on an RTX 3060 Laptop (6 GB, 22 TFLOPS) with the speed optimizer on:
#   Llama 8M scratch 69.7k tok/s, Llama 61M scratch 10.4k tok/s  ->  0.24 + 2 us/token
#   Qwen 3.5 inherit (12 of 24 layers, 0.8B teacher, Triton kernels) 1577 tok/s  ->  0.40
# Off: 23.1k / 7.4k tok/s  ->  0.21 + 30 us/token; Qwen 3.5 1475 tok/s.
MFU = {"qwen35": 0.40, "qwen3": 0.38, "llama": 0.24}
MFU_OFF = {"qwen35": 0.37, "qwen3": 0.35, "llama": 0.21}
OVERHEAD_S = {"on": 2e-6, "off": 30e-6}


def estimate(design: dict, hw: dict) -> dict:
    """VRAM need, recommended tokens and training time of one design on one GPU."""
    arch, start = design["arch"], design["start"]
    d = design["dims"]
    tr = design.get("train") or {}
    p = params(arch, d)
    B, S = int(tr.get("batch", 4)), int(tr.get("seq_len", 512))
    lw = tr.get("layerwise") or {}
    train_emb = bool(tr.get("train_embeddings", start != "inherit"))
    if lw.get("on"):
        n = max(1, min(int(lw.get("layers", 2)), d["layers"]))
        trainable = sum(sorted(p["per_layer"], reverse=True)[:n]) + (p["embed"] if train_emb else 0)
    else:
        trainable = p["layers"] + (p["embed"] if train_emb else 0)
    opt8 = tr.get("optim8bit", True)
    gb = 2**30
    t = teacher(arch, design.get("teacher", "")) if start in ("inherit", "distill") else None
    # trainable weights fp32; frozen ones bf16; an inherited, frozen embedding is shared with the teacher (no copy)
    shared_emb = start == "inherit" and not train_emb and t is not None
    frozen = p["total"] - trainable - (p["embed"] if shared_emb else 0)
    weights = trainable * 4 + frozen * 2
    grads_opt = trainable * (4 + (2 if opt8 else 8))
    h, L, V = d["hidden"], d["layers"], d["vocab"]
    act = B * S * h * 2 * L + B * S * (10 * h + 3 * d["inter"]) * 2 * (3 if arch == "qwen35" else 1)
    logits = LOGIT_CHUNK * V * 4 * (4 if t else 2.5)  # the loss is computed in chunks of LOGIT_CHUNK tokens
    t_mem = (t["params"] * 1e9 * 2 + B * S * t["hidden"] * 2 * 3) if t else 0
    need = (weights + grads_opt + act + logits + t_mem) / gb + 0.7
    # tokens: from scratch ~20 per parameter (Chinchilla); a model that inherits layers only needs healing
    rec = max(50e6, 0.25 * p["total"]) if start == "inherit" else 20 * p["total"]
    if start == "distill":
        rec *= 0.6  # soft targets carry more signal per token
    tokens = float(tr.get("tokens") or 0) or rec
    comp = p["layers"] + p["embed"]  # the output head costs a matmul per token
    per_tok = 8 * comp + (2 * (t["params"] * 1e9) if t else 0)
    fast = (tr.get("speed") or "auto") != "off"
    mfu = (MFU if fast else MFU_OFF).get(arch, 0.3)
    tf = max(0.5, float(hw.get("tflops") or 1)) * 1e12 * mfu
    # the fixed per-token cost, scaled from the calibration GPU (a faster card launches kernels faster, roughly)
    over = OVERHEAD_S["on" if fast else "off"] * min(3.0, max(0.3, 22 / max(1.0, float(hw.get("tflops") or 1))))
    vram = float(hw.get("vram_gb") or 0)
    # the desktop, browser and driver usually hold ~1 GB of a display GPU
    fits = "yes" if need <= min(vram * 0.9, vram - 1.0) else "tight" if need <= vram else "no"
    sec_tok = per_tok / tf + over
    hours = tokens * sec_tok / 3600
    return {"params": p["total"], "params_txt": _fmt(p["total"]), "embed_share": round(p["embed"] / p["total"], 2),
            "trainable": trainable, "vram_need_gb": round(need, 1), "fits": fits, "tokens_rec": int(rec),
            "tokens": int(tokens), "hours": round(hours, 1), "hours_per_100m": round(1e8 * sec_tok / 3600, 1),
            "tokens_per_s": int(1 / sec_tok)}


def advise(design: dict, hw: dict) -> dict:
    """The size advisor: every preset of the chosen architecture/start on this hardware, plus the current design."""
    rows = []
    for pr in presets(design["arch"], design["start"], design.get("teacher", "")):
        label = pr.pop("label")
        dz = {**design, "dims": {**design.get("dims", {}), **pr}, "train": {**(design.get("train") or {}), "tokens": 0}}
        e = estimate(dz, hw)
        rows.append({"label": label, "dims": pr, **e})
    ok = [r for r in rows if r["fits"] == "yes" and r["hours"] <= 48]
    fit = [r for r in rows if r["fits"] == "yes"]
    best = max(ok, key=lambda r: r["params"])["label"] if ok else min(fit, key=lambda r: r["params"])["label"] if fit else None
    cur = estimate(design, hw) if design.get("dims") else None
    return {"rows": rows, "recommended": best, "current": cur}


def default_design() -> dict:
    t = TEACHERS["qwen35"][0]
    d = presets("qwen35", "inherit", t["id"])[1]
    d.pop("label")
    return {"name": "flintbox-mini", "arch": "qwen35", "start": "inherit", "teacher": t["id"], "dims": d,
            "train": {"seq_len": 512, "batch": 4, "grad_accum": 4, "lr": 3e-4, "tokens": 0, "sft_epochs": 2,
                      "distill_alpha": 0.7, "temperature": 2.0, "layerwise": {"on": False, "layers": 4, "switch_every": 200},
                      "train_embeddings": False, "optim8bit": True, "speed": "auto"},
            "data": {"folder": "", "sft_dataset": "", "teacher_answers": 0, "teacher_docs": 0},
            "out": {"root": "", "quant": "Q8_0"}}


# ------------------------------------------------------------------ the GPU must be free while training
def _proc_name(pid: int) -> str:
    try:
        if IS_WIN:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                 text=True, timeout=10).stdout.strip()
            return out.split(",")[0].strip('"') if out.startswith('"') else ""
        return Path(f"/proc/{pid}/comm").read_text().strip()
    except Exception:  # noqa: BLE001
        return ""


def _parents() -> dict[int, int]:
    """Every process and the one that started it."""
    out: dict[int, int] = {}
    try:
        if not IS_WIN:
            for p in Path("/proc").iterdir():
                if p.name.isdigit():
                    with contextlib.suppress(OSError, ValueError, IndexError):
                        out[int(p.name)] = int((p / "stat").read_text().rsplit(")", 1)[1].split()[1])
            return out
        import ctypes
        from ctypes import wintypes

        class Entry(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", wintypes.WCHAR * 260)]
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        for fn in (k.Process32FirstW, k.Process32NextW):
            fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        snap = k.CreateToolhelp32Snapshot(2, 0)
        e = Entry(dwSize=ctypes.sizeof(Entry))
        more = k.Process32FirstW(snap, ctypes.byref(e))
        while more:
            out[e.th32ProcessID] = e.th32ParentProcessID
            more = k.Process32NextW(snap, ctypes.byref(e))
        k.CloseHandle(snap)
    except (OSError, AttributeError):
        pass
    return out


def gpu_users() -> list[dict]:
    """Programs computing on the GPU (CUDA), e.g. a local LLM server. Graphics-only users (the desktop) are ignored."""
    try:
        out = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=15).stdout
    except Exception:  # noqa: BLE001
        return []
    mine = {j.proc.pid for j in train.JOBS_LIVE.values() if j.proc and j.proc.returncode is None}
    parents = _parents() if mine else {}  # the python of a virtual environment only starts another one, which computes

    def ours(pid: int) -> bool:
        for _ in range(8):
            if pid in mine:
                return True
            pid = parents.get(pid, 0)
        return False
    users = []
    for line in out.splitlines():
        m = re.match(r"^\|\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(C|C\+G|G)\s+(.+?)\s+(\S+)\s*\|$", line)
        if not m or m.group(2) != "C":
            continue
        pid = int(m.group(1))
        if ours(pid):
            continue
        name = _proc_name(pid) or m.group(3).split("\\")[-1]
        users.append({"pid": pid, "name": name, "memory": m.group(4)})
    return users


def own_work() -> list[dict]:
    """Flintbox's own trainings, builds and test runs on this computer. They are named, but not offered to be ended like a foreign program."""
    kinds = {"train": "the training", "build": "the build", "eval": "the test run"}
    return [{"pid": j.proc.pid if j.proc else 0, "name": f"{kinds[j.kind]} “{j.cfg.get('name') or j.id}”", "memory": "", "own": True}
            for j in list(train.JOBS_LIVE.values()) if j.kind in kinds and j.status == "running" and not j.cfg.get("machine")]


def busy_with() -> list[dict]:
    return own_work() + gpu_users()


async def free_gpu() -> list[str]:
    """Stop what Flintbox itself runs on the GPU: its llama.cpp engines and the models Ollama has loaded."""
    from . import engine
    done = []
    for eid in list(engine.PROCS):
        await asyncio.to_thread(engine.stop, eid)
        done.append(f"stopped Flintbox engine model {eid}")
    try:
        import httpx
        async with httpx.AsyncClient(timeout=15, trust_env=False) as c:  # Ollama on this computer
            ps = (await c.get("http://127.0.0.1:11434/api/ps")).json().get("models") or []
            for m in ps:
                await c.post("http://127.0.0.1:11434/api/generate", json={"model": m["name"], "keep_alive": 0})
                done.append(f"unloaded {m['name']} from Ollama")
    except Exception:  # noqa: BLE001
        pass
    if done:
        await asyncio.sleep(1.5)
    return done


def stop_gpu_user(pid: int) -> None:
    """Stop a program the user chose in the UI (only ones currently using the GPU)."""
    if pid not in {u["pid"] for u in gpu_users()}:
        raise RuntimeError("That program is not using the GPU")
    if IS_WIN:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=30)
    else:
        os.kill(pid, 15)


def building() -> bool:
    return any(j.kind == "build" and j.status == "running" for j in train.JOBS_LIVE.values())


# ------------------------------------------------------------------ the build job
def validate(design: dict) -> dict:
    design = json.loads(json.dumps(design))
    arch, start = design.get("arch"), design.get("start")
    if arch not in ARCHS or start not in ("inherit", "distill", "scratch"):
        raise RuntimeError("Unknown architecture or start mode")
    if start == "scratch":
        design["arch"] = arch = "llama"
    elif arch == "llama":
        raise RuntimeError("The Llama mini layout is for from-scratch models (own tokenizer)")
    if start != "scratch" and not teacher(arch, design.get("teacher", "")):
        raise RuntimeError("Choose a teacher model")
    d = design.get("dims") or {}
    for k in ("hidden", "layers", "inter", "heads", "kv", "head_dim", "vocab"):
        if int(d.get(k) or 0) <= 0:
            raise RuntimeError(f"Missing size: {k}")
        d[k] = int(d[k])
    if d["heads"] % d["kv"]:
        raise RuntimeError("The attention heads must be a multiple of the KV heads")
    if arch == "llama" and d["hidden"] % d["heads"]:
        raise RuntimeError("The hidden size must be divisible by the attention heads")
    if start == "inherit":
        t = teacher(arch, design["teacher"])
        if d["layers"] > t["layers"]:
            raise RuntimeError(f"The teacher has only {t['layers']} layers")
        if arch == "qwen35" and d["layers"] % 4:
            raise RuntimeError("Qwen 3.5 layers come in blocks of 4 (3 linear + 1 full attention) – choose a multiple of 4")
        for k in ("hidden", "inter", "heads", "kv", "head_dim", "vocab", "lin_k", "lin_v", "lin_dim"):
            if k in t:
                d[k] = t[k]
    tr = design.get("train") or {}
    for k, what in (("batch", "Batch size"), ("seq_len", "Sequence length"), ("grad_accum", "Gradient accumulation")):
        if k in tr:
            try:
                ok = int(tr[k] or 0) >= 1
            except (TypeError, ValueError):
                ok = False
            if not ok:
                raise RuntimeError(f"{what} must be a number of at least 1")
    old = design.get("data") or {}
    # the sources and cleaning settings of designs saved before Flintbox Data Prep are dropped: the folder replaces them
    data = {k: old.get(k) for k in ("folder", "sft_dataset", "teacher_answers", "teacher_docs")}
    data["folder"] = str(data.get("folder") or "").strip()
    design["data"] = data
    if data.get("sft_dataset") and not (train.DATASETS / f"{data['sft_dataset']}.jsonl").exists():
        raise RuntimeError("The chosen fine-tuning dataset does not exist")
    design["name"] = (design.get("name") or "flintbox-mini").strip()
    return design


def _ensure_fla(job) -> None:
    """Gated DeltaNet layers train 5-10x faster with the Triton kernels of flash-linear-attention. Installed into the
    training environment on first use; a failure (offline) only means the slower PyTorch path."""
    py, uv = str(train.env_python()), shutil.which("uv")
    probe = [py, "-c", "import importlib.util as u, sys; sys.exit(0 if u.find_spec('fla') and u.find_spec('triton') else 1)"]
    if not uv or subprocess.run(probe, capture_output=True, **_NOWIN).returncode == 0:
        return
    job.phase("installing fast kernels")
    with open(job.log, "ab") as fh:
        fh.write(b"\n$ installing flash-linear-attention (fast Gated DeltaNet kernels)\n")
        fh.flush()
        p = subprocess.Popen([uv, "pip", "install", "--python", py, *train.FLA_PKGS], stdout=fh, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, **_NOWIN)
        while p.poll() is None:
            if job.status == "stopped":  # it changes the environment that the next job uses
                if IS_WIN:
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, **_NOWIN)
                p.kill()
                p.wait()
                return
            time.sleep(0.2)
        if p.returncode:
            fh.write(b"[could not install them - training uses the slower PyTorch path]\n")


async def start_build(design: dict, force: bool = False) -> train.Job:
    from . import trainenv
    if not trainenv.ready():
        raise RuntimeError("Training environment not installed (Model Builder › Adapt a model › Training environment)")
    global _starting
    if building() or _starting:
        raise RuntimeError("A model is already being built")
    _starting = True  # checking the data and the graphics card takes a moment, in which another window may start one too
    try:
        return await _start_build(validate(design), force)
    finally:
        _starting = False


_starting = False


async def _start_build(design: dict, force: bool) -> train.Job:
    from . import trainenv
    from . import dataprep, policy
    policy.check_model("" if design.get("start") == "scratch" else design.get("teacher") or "")
    data = design["data"]
    prep = dataprep.inspect(data["folder"], "pretrain") if data["folder"] else None
    if not prep and not data.get("sft_dataset"):
        raise RuntimeError("Choose the training data: a folder prepared in Flintbox Data Prep")
    if not force and own_work():  # before anything is stopped for it: a test run uses Flintbox's engine
        raise GpuBusy(await asyncio.to_thread(busy_with))
    await free_gpu()
    users = await asyncio.to_thread(gpu_users)
    if users and not force:
        raise GpuBusy(users)
    root = (design.get("out") or {}).get("root") or train.output_root()
    if trainenv.is_wsl():
        trainenv.check_folders(root, prep["dir"] if prep else "", design.get("teacher"))
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    od = (Path(root).expanduser() if root else train.JOBS / jid) / (train._safe(design["name"]) if root else "out")
    if root and od.exists() and any(od.iterdir()):
        od = od.with_name(f"{od.name}-{jid}")
    od.mkdir(parents=True, exist_ok=True)  # before there is a job: a missing drive must not leave one behind
    job = train.Job("build", {"name": design["name"], "base_model": design.get("teacher") or "from scratch",
                              "design": design, "gguf_quant": (design.get("out") or {}).get("quant", "Q8_0").upper()}, jid=jid)
    job.cfg["out_dir"] = str(od)
    job.save()
    train.JOBS_LIVE[job.id] = job

    async def run():
        job.phase("preparing data")
        work = od / "work"
        work.mkdir(exist_ok=True)
        pdir = Path(prep["dir"]) if prep else None
        if prep:
            with open(job.log, "a", encoding="utf-8") as fh:
                fh.write(f"training text from the Data Prep folder {pdir}: {prep['docs']:,} documents, "
                         f"~{prep['tokens_est']:,} tokens\n")
        sft = ""
        if design["data"].get("sft_dataset"):
            sft = str(job.dir / "sft.jsonl")
            shutil.copyfile(train.DATASETS / f"{design['data']['sft_dataset']}.jsonl", sft)
        full = {**design, "prepared_dir": str(pdir or ""), "prepared_docs": prep["docs"] if prep else 0,
                "hf_prepared": True, "quality": {}, "sft_path": sft,
                "work_dir": str(work), "model_dir": str(od / "model"), "metrics_path": str(job.dir / "metrics.jsonl")}
        wsl = trainenv.is_wsl()
        (job.dir / "config.json").write_text(json.dumps(trainenv.to_backend(full, wsl), indent=2), encoding="utf-8")
        if not wsl and design["arch"] == "qwen35" and design.get("device") != "cpu" and train.gpu_info().get("name"):
            await asyncio.to_thread(_ensure_fla, job)  # (the WSL environment gets these kernels when it is set up)
        if wsl:
            job.cfg.update(backend="wsl", wsl_pidfile=f"/tmp/flintbox-{job.id}.pid")
            job.save()
        cmd = await asyncio.to_thread(trainenv.python_cmd, [str(SCRIPT), str(job.dir / "config.json")], job.cfg.get("wsl_pidfile", ""))
        await job.run_cmds([cmd])
        if job.status == "failed":  # what it had saved is exported, but nobody should take it for the finished model
            job.cfg["error"] = "The training ended with an error (see the log). This is the last model it had saved, not the finished one."
        if job.status == "done" or (od / "model" / "config.json").exists() and job.status != "stopped":
            await job.guard(export(job), export=True)

    return job.go(run())


class GpuBusy(RuntimeError):
    def __init__(self, users: list[dict]):
        super().__init__("The GPU is in use: " + ", ".join(u["name"] if u.get("own") else f"{u['name']} (PID {u['pid']})" for u in users))
        self.users = users


def _trained(jid: str) -> bool:
    """Did the training of this build come to its end? build_script.py says so last."""
    try:
        lines = (train.JOBS / jid / "metrics.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    return any('"trained"' in x and '"phase"' in x for x in lines[-5:])


def start_export(jid: str) -> train.Job:
    """Export (again) the last saved model of a build – also of a stopped one."""
    job = train.JOBS_LIVE.get(jid)
    if job and job.status == "running":
        raise RuntimeError("This build is still working")
    was = job.status if job else (train.read_meta(train.JOBS / jid) or {}).get("status")
    if not job:
        meta = json.loads((train.JOBS / jid / "job.json").read_text(encoding="utf-8"))
        job = train.Job.__new__(train.Job)
        job.id, job.kind, job.cfg, job.dir = jid, meta["kind"], meta["cfg"], train.JOBS / jid
        job.log, job.started, job.ended, job.proc = job.dir / "log.txt", meta["started"], meta["ended"], None
        train.JOBS_LIVE[jid] = job
    if not (train.job_out(jid, job.cfg) / "model" / "config.json").exists():
        raise RuntimeError("This build has no saved model yet")
    if _trained(jid):  # only its export was stopped
        if (job.cfg.get("error") or "").startswith("This build was "):  # said by mistake up to 1.0.1
            del job.cfg["error"]
    elif was in ("stopped", "interrupted") and not job.cfg.get("error"):  # stays true when the export is done
        job.cfg["error"] = f"This build was {was} before its end. This is the last model it had saved, not the finished one."
    job.status = "running"
    job.save()
    return job.go(export(job), export=True)


async def export(job: train.Job):
    """The trained model (Hugging Face folder) -> one GGUF that Ollama and llama.cpp load."""
    from . import engine
    out = train.job_out(job.id, job.cfg)
    model = out / "model"
    name = train._safe(job.cfg.get("name") or "flintbox-mini")
    quant = (job.cfg.get("gguf_quant") or "Q8_0").upper()
    f = engine.find()
    if quant not in ("F16", "Q8_0") and not f.get("quantize"):
        quant = "Q8_0"
    job.cfg.pop("export_error", None)
    try:
        setup = train._converter_setup()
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
    conv = train.converter_dir()
    py = trainenv.job_python(job)
    final, tmp16 = out / f"{name}-{quant}.gguf", out / f"{name}-F16.gguf"
    extra = ["--no-mtp"] if (job.cfg.get("design") or {}).get("arch") == "qwen35" else []
    cmds = list(setup)
    pip = trainenv.pip_cmd(["numpy", "pyyaml", "tqdm", "sentencepiece", "protobuf"])
    if pip:
        cmds.append(pip)
    if quant in ("F16", "Q8_0"):
        cmds.append(py(conv / "convert_hf_to_gguf.py", model, "--outfile", final, "--outtype", quant.lower(), *extra))
    else:
        cmds.append(py(conv / "convert_hf_to_gguf.py", model, "--outfile", tmp16, "--outtype", "f16", *extra))
        cmds.append([f["quantize"], str(tmp16), str(final), quant])
    job.status = "running"
    job.phase("exporting GGUF")
    await job.run_cmds(cmds)
    if tmp16 != final:  # with F16 output the 'temporary' F16 file is the result itself
        tmp16.unlink(missing_ok=True)
    if job.status == "stopped":
        return
    if job.status == "done" and final.exists():
        job.cfg.update(gguf=str(final), gguf_quant=quant)
        job.phase("done")
    else:
        job.cfg["export_error"] = "GGUF export failed – see the log"
    job.status, job.ended = "done", time.time()
    job.save()


def modelfile_extra(cfg: dict) -> str:
    """Ollama needs the chat template spelled out for models with Flintbox's own (mini) tokenizer."""
    if (cfg.get("design") or {}).get("start") != "scratch":
        return ""
    return ('TEMPLATE """{{- if .System }}<|im_start|>system\n{{ .System }}<|im_end|>\n{{ end }}'
            '{{- range .Messages }}<|im_start|>{{ .Role }}\n{{ .Content }}<|im_end|>\n{{ end }}<|im_start|>assistant\n"""\n'
            'PARAMETER stop "<|im_end|>"\nPARAMETER stop "<|im_start|>"\n')
