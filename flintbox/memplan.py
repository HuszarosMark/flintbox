"""Memory planner for the Flintbox engine: decides where each part of a GGUF model goes (VRAM, RAM, disk) before
llama-server starts, instead of leaving it to trial and error.

The ideas follow PolyStrata's engine (github.com/simplexai-labs/PolyStrata), carried over to llama-server's switches:

- Read the card's own free VRAM from the NVIDIA driver (nvidia-smi / NVML), not only CUDA's figure, which on Windows
  is a per-program budget. Leave a reserve: on a card that drives a display, going past it makes Windows move memory
  to system RAM and the answers slow to a crawl.
- Know the model before loading it: the GGUF header gives every tensor's size, so the planner knows how much is
  attention, dense FFN, MoE experts, embeddings and output head, and how big the KV cache is per token (only the
  layers that really have attention keys and values; sliding-window layers hold just their window).
- Things needed for every token stay on the GPU (attention, routers, shared experts, norms, output head, KV cache);
  MoE experts are what moves to the CPU when the card is too small, starting with the first layers
  (llama-server --n-cpu-moe). Dense models offload whole layers instead.
- With a CUDA llama-server that has an expert cache (--moe-cache-mib, --moe-cache-cpu-share) the VRAM left over holds
  the experts asked for most often, from all layers, instead of a few whole layers, and the CPU computes most of the
  misses in place: the heart of PolyStrata's design. When the model has a multi-token-prediction layer and the cache
  stays big enough beside it, that layer guesses the next token and the model checks it in the same pass.
- The KV cache is quantized (q8_0) only when that lets the model fit, brings (much) more of it onto the card or makes room for drafting, and the context is lowered only when
  even RAM cannot hold it.
- RAM is a budget too: the prompt cache (--cache-ram) gets what is left after the model and a reserve for the user's
  own programs, so a 16 GB PC is not filled by llama-server's 8 GiB default.

Everything here is arithmetic on the header: nothing is loaded and the GPU is not touched (only queried).
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

MiB = 1 << 20
GiB = 1 << 30
IS_WIN = os.name == "nt"

# bytes per KV element, incl. block scales
KV_BYTES = {"f16": 2.0, "bf16": 2.0, "q8_0": 34 / 32, "q5_1": 24 / 32, "q5_0": 22 / 32, "q4_1": 20 / 32,
            "q4_0": 18 / 32, "iq4_nl": 18 / 32}
EXPERT_RE = re.compile(r"\.ffn_(?:gate|up|down|gate_up)_exps\b")
LAYER_RE = re.compile(r"^blk\.(\d+)\.")
SHARD_RE = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
LAZY_MIN = 4 * GiB  # llama-server reads per-layer embedding tables this big from disk on demand (--lazy-mode auto)
# an expert cache smaller than this many times the experts one token uses swaps them all the time and is slower than
# no cache (measured: 0.5x -10..-27 %, 1.15x even, 1.45x +5..9 %)
MOE_CACHE_MIN = 1.4
# with the CPU computing most misses in place even a small cache pays. Measured on an RTX 3060 Laptop (6 GB) with
# Qwen4-35B-A3B, tokens/s: 2 whole layers on the card 26; cache of 250 / 600 / 1000 / 1500 MiB 30 / 32 / 35 / 38;
# 1000 MiB with share 0.5 / 0.8 / 1.0 and drafting 34 / 40 / 29. Drafting without a cache is slower than none (24).
MOE_CPU_SHARE = 0.8
MOE_SHARED_MIN = 0.4  # smallest cache, in experts one token uses
# Smallest cache beside the prediction layer, same unit. Measured at the same free VRAM, without / with drafting, the layer's own experts in RAM:
# Qwen4-35B-A3B cache of 450 / 218 MiB 30.7 / 33.0 tokens/s, 576 / 344 30.3 / 33.0; Nemotron-3.5-Lightning-30B-A3B 440 / 210 27.6 / 32.6,
# 795 / 565 29.4 / 33.6. Guessing two tokens instead of one brought nothing (35.9 / 34.9 and 33.5 / 33.3).
MTP_MIN = 0.25
# The layer's own experts (nine tenths of it) stay on the card only when the cache beside them still holds this much: then it is 2 % faster
# (Qwen4, 517 MiB with them on the card / 949 MiB without, three runs each: 35.9 / 35.2), with less room slower (q8_0 323 / f16 549: 33.9 / 35.5).
MTP_ON_CARD = 1.0
# A q8_0 KV cache for a bigger expert cache, same unit: it has to add KV_GAIN to one that is below KV_BELOW. Measured on Qwen4, f16 / q8_0: 64k of
# context 200 / 950 MiB 29.7 / 32.6 tokens/s, 32k with drafting 300 / 690 33.5 / 35.7, 32k 200 / 580 29.1 / 30.8; but 16k 400 / 590 31.6 / 30.6.
KV_GAIN = 0.7
# Qwen4 keeps a KV cache in 10 of 40 layers. Where most layers have one, q8_0 costs more work and has to bring more (Inkling-2-Mini: 32k 782 / 1366
# 18.9 / 18.3, 1382 / 1974 21.2 / 20.7; 64k 358 / 1422 17.2 / 18.5).
KV_GAIN_ALL = 1.2
KV_BELOW = 2.3
MTP_WORK_MIB = 160  # the drafting context's own buffers
RECURRENT_MIB = 96  # state of linear-attention / SSM layers and other small buffers

_prof_cache: dict = {}
_gpu_cache: dict = {"t": 0.0, "v": []}


# ------------------------------------------------------------------ the machine
def flags(text) -> list[str]:
    """The extra flags of a model as a list. A value in quotes may hold spaces (`--mmproj "C:\\My models\\x.gguf"`);
    a backslash is a plain character, and quotes in the middle of a value (JSON) stay."""
    out = []
    for m in _FLAG.finditer(str(text or "")):
        name, dq, sq, plain = m.groups()
        out.append(plain if plain is not None else (name or "") + (dq if dq is not None else sq))
    return out


_FLAG = re.compile(r"""(--?[\w-]+=)?(?:"([^"]*)"|'([^']*)')(?=\s|$)|(\S+)""")


def gpus(max_age: float = 2.0) -> list[dict]:
    """NVIDIA cards as the driver sees them (physical memory). Empty when there is no NVIDIA driver."""
    if time.time() - _gpu_cache["t"] < max_age:
        return _gpu_cache["v"]
    out = []
    exe = shutil.which("nvidia-smi") or (r"C:\Windows\System32\nvidia-smi.exe" if IS_WIN else "")
    if exe and Path(exe).exists():
        try:
            r = subprocess.run([exe, "--query-gpu=index,name,memory.total,memory.used,memory.free,display_active",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10,
                               creationflags=subprocess.CREATE_NO_WINDOW if IS_WIN else 0)
            for line in r.stdout.splitlines():
                p = [x.strip() for x in line.split(",")]
                if len(p) >= 5 and p[2].isdigit():
                    out.append({"index": int(p[0]), "name": p[1], "total_mib": int(p[2]), "used_mib": int(p[3]),
                                "free_mib": int(p[4]), "display": (p[5].lower() == "enabled") if len(p) > 5 else True})
        except Exception:  # noqa: BLE001
            out = []
    _gpu_cache.update(t=time.time(), v=out)
    return out


_HOLDERS = ("Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory | "
            "Where-Object DedicatedUsage -gt 100MB | ForEach-Object { $p = Get-Process -Id ([int]($_.Name -split '_')[1]) "
            "-ErrorAction SilentlyContinue; if ($p) { '{0}|{1}' -f $_.DedicatedUsage, $p.ProcessName } }")
_NOT_USERS = {"dwm", "csrss", "explorer", "strata-poly", "llama-server", "nvidia overlay"}  # nothing the user could close


def holders(total_mib: int, n: int = 3, skip: set[str] = _NOT_USERS) -> list[str]:
    """Names of the programs that hold the most VRAM, largest first (Windows only). No amounts: Windows counts what a
    program reserved, which can add up to more than the card has. Empty when unknown."""
    if not IS_WIN:
        return []
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _HOLDERS], capture_output=True,
                           text=True, errors="replace", timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    use: dict[str, int] = {}
    for line in r.stdout.splitlines():
        size, _, name = line.strip().partition("|")
        if size.isdigit() and name and name.lower() not in skip and int(size) <= total_mib * MiB:  # more is a miscount
            use[name] = use.get(name, 0) + int(size)
    return sorted(use, key=use.get, reverse=True)[:n]


_holders_cache: dict = {"t": 0.0, "v": []}


def full_note(p: dict, gpu: dict, own_mib: int = 0) -> str:
    """When other programs hold much of the card and the model does not fit beside them: how much, and which programs.
    '' when the card is free enough or the model fits anyway. Models of other Flintbox programs are among them."""
    taken = gpu["total_mib"] - gpu["free_mib"] - own_mib
    if p["mode"] == "gpu" or taken < max(2048, gpu["total_mib"] // 4):
        return ""
    if time.time() - _holders_cache["t"] > 30:  # asking Windows takes a second or two
        _holders_cache.update(v=holders(gpu["total_mib"], 4, _NOT_USERS - {"llama-server", "strata-poly"}), t=time.time())
    names = ["another model (llama-server), perhaps of another Flintbox program" if n.lower() == "llama-server" else
             "PolyStrata (strata-poly)" if n.lower() == "strata-poly" else n for n in _holders_cache["v"]]
    return (f"{taken / 1024:.1f} of {gpu['total_mib'] / 1024:.1f} GB of graphics memory are taken by other programs"
            + (f": {', '.join(names)}" if names else "") + ". Close them, then stop and start this model: it will be faster.")


def ram() -> dict:
    """Total and available physical RAM in bytes."""
    if IS_WIN:
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return {"total": int(m.ullTotalPhys), "available": int(m.ullAvailPhys)}
        return {"total": 0, "available": 0}
    try:
        info = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            info[k] = int(v.split()[0]) * 1024
        return {"total": info.get("MemTotal", 0), "available": info.get("MemAvailable", info.get("MemFree", 0))}
    except Exception:  # noqa: BLE001
        return {"total": 0, "available": 0}


# ------------------------------------------------------------------ the model
def shards(path: str | Path) -> list[Path]:
    p = Path(path)
    m = SHARD_RE.search(p.name)
    if not m:
        return [p]
    n = int(m.group(2))
    return [p.with_name(SHARD_RE.sub(f"-{i:05d}-of-{n:05d}.gguf", p.name)) for i in range(1, n + 1)]


def _tensor_bytes(t: dict) -> int:
    from .insight import BPW
    if t.get("bytes"):
        return t["bytes"]
    n = 1
    for d in t["shape"]:
        n *= int(d)
    return int(n * BPW.get(t["type"], 16) / 8)


def profile(path: str | Path) -> dict:
    """What the model needs, from the GGUF header(s): sizes per part and layer, KV cache shape."""
    p = Path(path)
    parts = [s for s in shards(p) if s.exists()]
    if not parts:
        raise FileNotFoundError(str(p))
    key = (str(p), tuple(s.stat().st_mtime for s in parts))
    if key in _prof_cache:
        return _prof_cache[key]
    from .insight import Source, gguf_header
    meta, tensors = {}, []
    for s in parts:
        src = Source(path=str(s))
        try:
            m, t = gguf_header(src)
        finally:
            src.close()
        meta = meta or m
        tensors += t
    a = meta.get("general.architecture", "")
    g = lambda k, d=None: meta.get(f"{a}.{k}", d)  # noqa: E731
    n_layer = int(g("block_count") or 0)
    dense: dict[int, int] = {}
    experts: dict[int, int] = {}
    attn_layers: set[int] = set()
    fused: set[int] = set()  # layers with one combined q/k/v tensor …
    ssm: set[int] = set()  # … which linear-attention layers have too, but those keep a small fixed state, no KV cache
    # multi-token-prediction layers (the last ones): llama-server leaves them out unless it drafts with them
    first_mtp = n_layer - int(g("nextn_predict_layers") or 0) if n_layer else 1 << 30
    mtp = mtp_experts = 0
    idx_keys: dict[int, int] = {}  # sparse-attention models keep a second cache with the indexer's keys
    embd = ple = output = other = 0
    for t in tensors:
        b = _tensor_bytes(t)
        name = t["name"]
        lm = LAYER_RE.match(name)
        if lm:
            i = int(lm.group(1))
            if i >= first_mtp:
                mtp += b
                mtp_experts += b if EXPERT_RE.search(name) else 0
                continue
            if EXPERT_RE.search(name):
                experts[i] = experts.get(i, 0) + b
            else:
                dense[i] = dense.get(i, 0) + b
            if re.search(r"\.attn_(?:k|k_b|kv_a_mqa)\.weight$", name):
                attn_layers.add(i)
            elif name.endswith(".attn_qkv.weight"):
                fused.add(i)
            elif ".ssm_" in name:
                ssm.add(i)
            if name.endswith(".indexer.k_proj.weight") and len(t["shape"]) > 1:
                idx_keys[i] = int(t["shape"][1])
        elif name == "token_embd.weight":
            embd += b
        elif name.startswith("per_layer_token_embd"):
            ple += b
        elif name.startswith("output.") and name != "output_norm.weight":
            output += b
        else:
            other += b
    attn_layers |= fused - ssm
    if not output:  # tied embeddings: the head is a GPU copy of the embedding table
        output = embd
    layers = sorted(set(dense) | set(experts))
    n_layer = max(min(n_layer, first_mtp), (layers[-1] + 1) if layers else 0)

    def per_layer(v, i, default=0):
        if isinstance(v, list):
            return int(v[i]) if i < len(v) else default
        return int(v) if v is not None else default

    heads = g("attention.head_count")
    kvh = g("attention.head_count_kv", heads)
    emb = int(g("embedding_length") or 0)
    h0 = per_layer(heads, 0, 1) or 1
    k_len = int(g("attention.key_length") or (emb // h0 if emb else 128))
    v_len = int(g("attention.value_length") or k_len)
    window = int(g("attention.sliding_window") or 0)
    pattern = g("attention.sliding_window_pattern")
    swa: set[int] = set()
    if window:
        if isinstance(pattern, list):
            swa = {i for i, x in enumerate(pattern) if x}
        elif isinstance(pattern, int) and pattern > 1:
            swa = {i for i in range(n_layer) if (i + 1) % pattern}
    if not attn_layers:  # unusual tensor names: assume every layer has attention
        attn_layers = set(range(n_layer))
    # looped models (Neutrino-2) run some layers several times with the same weights, but every pass has its own KV cache
    loop = range(int(g("loop.start") or 0), int(g("loop.end") or 0))
    passes = max(1, int(g("loop.count") or 1))
    kv_full, kv_swa = 0, 0  # elements per token
    kv_layer = [0] * n_layer  # the same per layer
    for i in attn_layers:
        e = per_layer(kvh, i, 1) * (k_len + v_len)  # MLA files (DeepSeek) give the packed sizes here, with one head
        e += per_layer(kvh, i, 1) * idx_keys.get(i, 0)
        e *= passes if i in loop else 1
        if i < n_layer:
            kv_layer[i] = e
        if i in swa:
            kv_swa += e
        else:
            kv_full += e
    vocab = meta.get("tokenizer.ggml.tokens")
    vocab = vocab.get("_array_len") if isinstance(vocab, dict) else (len(vocab) if vocab else 32000)
    prof = {"arch": a, "name": meta.get("general.name") or p.stem, "n_layer": n_layer, "n_embd": emb, "vocab": int(vocab),
            "ctx_train": int(g("context_length") or 0), "moe": bool(experts), "n_experts": int(g("expert_count") or 0),
            "experts_used": int(g("expert_used_count") or 0),
            "dense": [dense.get(i, 0) for i in range(n_layer)], "experts": [experts.get(i, 0) for i in range(n_layer)],
            "embd": embd, "ple": ple, "mtp": mtp, "mtp_experts": mtp_experts, "output": output, "other": other, "kv_full": kv_full, "kv_swa": kv_swa,
            "kv_layer": kv_layer, "swa_layers": sorted(swa & attn_layers), "window": window, "attn_layers": len(attn_layers), "file_bytes": sum(s.stat().st_size for s in parts),
            "recurrent": len(attn_layers) < n_layer}
    _prof_cache[key] = prof
    return prof


def kv_bytes(prof: dict, ctx: int, kv: str, layers_frac: float = 1.0) -> int:
    per = KV_BYTES.get(kv, 2.0)
    swa_ctx = min(ctx, prof["window"] + 512) if prof["window"] else ctx
    return int((prof["kv_full"] * ctx + prof["kv_swa"] * swa_ctx) * per * layers_frac)


def kv_by_layer(prof: dict, ctx: int, kv: str) -> list[float]:
    """KV cache bytes of every layer. Hybrid models keep one only in some layers."""
    n = max(prof["n_layer"], 1)
    el = prof.get("kv_layer")
    if not el:
        return [kv_bytes(prof, ctx, kv) / n] * n
    swa, swa_ctx = set(prof.get("swa_layers") or []), min(ctx, prof["window"] + 512) if prof["window"] else ctx
    return [e * (swa_ctx if i in swa else ctx) * KV_BYTES.get(kv, 2.0) for i, e in enumerate(el)]


def compute_bytes(prof: dict, ubatch: int = 512, head_on_gpu: bool = True, recent: bool = False) -> int:
    """llama.cpp's GPU work buffer while it reads a prompt (flash attention on): activations of one micro-batch plus,
    with the head on the GPU, its logits. A `recent` llama.cpp keeps room for the logits of the last token only."""
    act = ubatch * max(prof["n_embd"], 1) * 4 * 14
    if recent:
        return 208 * MiB + act
    logits = ubatch * prof["vocab"] * 4 if head_on_gpu else 0
    return 160 * MiB + act + logits


# ------------------------------------------------------------------ the plan
def plan(prof: dict, ctx: int, *, gpu: dict | None, ram_avail: int, kv: str = "auto", reserve_mib: int | None = None,
         ram_keep_gib: float = 4.0, own_mib: int = 0, moe_cache: bool = False, cache_ram: bool = False,
         ubatch: int = 512, moe_share: bool = False, mtp: bool = False, more_mib: int = 0) -> dict:
    """Pick llama-server switches so the model fits. `gpu` is one card from gpus() (None: CPU only); `own_mib` is
    VRAM this model already holds (a restart gives it back). `moe_share`: a CUDA llama-server whose expert cache leaves
    misses to the CPU; `mtp`: it can draft with the model's own prediction layer; `more_mib`: work memory llama.cpp needs
    beyond the estimate, when it was asked (engine.make_plan)."""
    work = lambda *a, **k: compute_bytes(prof, *a, **k) + more_mib * MiB  # noqa: E731
    notes: list[str] = []
    ctx = int(ctx or 8192)
    if prof["ctx_train"] and ctx > prof["ctx_train"]:
        notes.append(f"Context {ctx} is more than the model was trained for; lowered to {prof['ctx_train']}.")
        ctx = prof["ctx_train"]
    kvs = ["f16", "q8_0"] if kv in ("auto", "", None) else [kv]
    n = prof["n_layer"]
    dense, experts = prof["dense"], prof["experts"]
    head = prof["output"] + prof["other"]
    rec = RECURRENT_MIB * MiB if prof["recurrent"] else 0
    ple_ram = 0 if prof["ple"] >= LAZY_MIN else prof["ple"]  # big PLE tables are read from disk on demand
    out = {"ctx": ctx, "kv": kvs[0], "ngl": "all", "ncmoe": 0, "moe_cache_mib": 0, "mtp": False, "mode": "cpu",
           "gpu_name": gpu["name"] if gpu else "", "free_mib": gpu["free_mib"] if gpu else 0, "notes": notes}
    if gpu:
        if reserve_mib is None:
            reserve_mib = 512 if gpu.get("display", True) else 256
        budget = (gpu["free_mib"] + own_mib - reserve_mib) * MiB
        out.update(reserve_mib=reserve_mib, budget_mib=max(0, budget // MiB))
    else:
        budget = 0
        out.update(reserve_mib=0, budget_mib=0)

    def finish(kvt, ngl, ncmoe, gpu_w, gpu_kv, gpu_cb, cpu_w, cpu_kv, mode):
        out.update(kv=kvt, ngl=ngl, ncmoe=ncmoe, mode=mode,
                   gpu={"weights_mib": gpu_w // MiB, "kv_mib": gpu_kv // MiB, "compute_mib": gpu_cb // MiB,
                        "total_mib": (gpu_w + gpu_kv + gpu_cb) // MiB},
                   ram={"weights_mib": cpu_w // MiB, "kv_mib": cpu_kv // MiB, "total_mib": (cpu_w + cpu_kv) // MiB})
        room = budget - (gpu_w + gpu_kv + gpu_cb)
        if moe_cache and ncmoe and prof["n_experts"] and prof.get("experts_used"):
            per_token = sum(experts[:ncmoe]) * prof["experts_used"] / prof["n_experts"]
            if room - 256 * MiB >= MOE_CACHE_MIN * per_token:
                out["moe_cache_mib"] = int((room - 256 * MiB) // MiB)  # the rest of the card caches CPU experts
        need_ram = cpu_w + cpu_kv
        free_ram = ram_avail - int(ram_keep_gib * GiB)
        if need_ram > free_ram:
            notes.append(f"The part in RAM ({need_ram / GiB:.1f} GB) is more than the free RAM leaves "
                         f"({max(free_ram, 0) / GiB:.1f} GB after {ram_keep_gib:g} GB for your programs): Windows will "
                         "read the rest from disk while it answers, which is slow. A smaller quant or context helps.")
        if cache_ram:
            spare = free_ram - need_ram
            out["cache_ram_mib"] = int(min(8192 * MiB, spare * 0.5) // MiB // 256 * 256) if spare > GiB else 0
        return out

    total_w = sum(dense) + sum(experts)
    # what the whole model would need on the card (with the smaller KV choice): decides whether evicting helps
    out["need_full_mib"] = int((total_w + head + rec + kv_bytes(prof, ctx, kvs[-1])
                                + work(ubatch, recent=moe_share))
                               // MiB) + int(out.get("reserve_mib") or 0)
    if gpu:
        for kvt in kvs:  # 1) everything on the card
            kvb = kv_bytes(prof, ctx, kvt)
            cb = work(ubatch, True, recent=moe_share)
            if total_w + head + rec + kvb + cb <= budget:
                if kvt != kvs[0]:
                    notes.append(f"KV cache in {kvt}: with f16 the model would not fit on the card.")
                return finish(kvt, "all", 0, total_w + head + rec, kvb, cb, prof["embd"] + ple_ram, 0, "gpu")
        if prof["moe"] and moe_cache and moe_share and prof.get("experts_used") and prof["n_experts"]:
            # 2a) MoE with an expert cache: the most-used experts of all layers on the card. When most experts fit
            # anyway, whole layers (2b) stay the choice: they need no swapping at all.
            per_token = sum(experts) * prof["experts_used"] / prof["n_experts"]
            # the prediction layer's own experts can stay in RAM like all others and use the same cache
            mtp_ram = prof.get("mtp_experts", 0)
            mtp_card = prof.get("mtp", 0) - mtp_ram
            ways = []
            for kvt in kvs:
                kvb = kv_bytes(prof, ctx, kvt)
                cb = work(ubatch, True, recent=True)
                w = sum(dense) + head + rec
                room = budget - (w + kvb + cb)
                if room >= 0.5 * sum(experts):
                    break
                ways.append((kvt, kvb, cb, w, room, mtp_card + kvb // max(prof["attn_layers"], 1) + MTP_WORK_MIB * MiB))
            drafts = [x for x in ways if mtp and prof.get("mtp") and x[4] - x[5] >= MTP_MIN * per_token]
            fits = [x for x in ways if x[4] >= MOE_SHARED_MIN * per_token]
            if drafts or fits:
                # drafting is worth more than the finer KV type, and so is a much bigger cache where it is small
                gain = KV_GAIN if prof["attn_layers"] < n / 2 else KV_GAIN_ALL
                best, *smaller = drafts or fits
                for x in smaller:
                    had = best[4] - (best[5] if drafts else 0)
                    if had < KV_BELOW * per_token and x[4] - (x[5] if drafts else 0) - had >= gain * per_token:
                        best = x
                if drafts and ways[0][4] - ways[0][5] - mtp_ram >= MTP_ON_CARD * per_token:
                    best, mtp_card, mtp_ram = (*ways[0][:5], ways[0][5] + mtp_ram), mtp_card + mtp_ram, 0
                kvt, kvb, cb, w, room, draft = best
                plain = w + kvb + cb
                if drafts:
                    w, cb, room = w + mtp_card, cb + draft - mtp_card, room - draft
                    notes.append("Drafts with the model's own multi-token-prediction layer.")
                if kvt != kvs[0]:
                    notes.append(f"KV cache in {kvt} to leave room for drafting." if drafts and drafts[0][0] == kvt else
                                 f"KV cache in {kvt} to leave more room for experts.")
                notes.append("The experts stay in RAM; the card caches the most used ones and the CPU computes most of "
                             "the others.")
                r = finish(kvt, "all", n, w, kvb, cb, sum(experts) + (mtp_ram if drafts else 0) + prof["embd"] + ple_ram, 0, "moe")
                r.update(moe_cache_mib=int(room // MiB), moe_cpu_share=MOE_CPU_SHARE, mtp=bool(drafts), mtp_ram=bool(drafts and mtp_ram),
                         plain_mib=plain // MiB)
                return r
        if prof["moe"]:  # 2b) MoE: dense parts and KV on the card, experts of the first layers in RAM
            for kvt in kvs:
                kvb = kv_bytes(prof, ctx, kvt)
                cb = work(ubatch, True)
                base = sum(dense) + head + rec + kvb + cb
                if base > budget:
                    continue
                room, k = budget - base, n
                on_gpu = 0
                for i in range(n - 1, -1, -1):  # --n-cpu-moe keeps the FIRST layers' experts on the CPU
                    if on_gpu + experts[i] > room:
                        break
                    on_gpu += experts[i]
                    k = i
                ncmoe = k
                if kvt != kvs[0]:
                    notes.append(f"KV cache in {kvt} to leave more room for experts.")
                notes.append(f"Experts of {ncmoe} of {n} layers stay in RAM and are computed by the CPU.")
                return finish(kvt, "all", ncmoe, sum(dense) + head + rec + on_gpu, kvb, cb,
                              sum(experts) - on_gpu + prof["embd"] + ple_ram, 0, "moe")
        # 3) whole layers on the card, the rest (and their KV) on the CPU. llama.cpp counts the output layer as one of
        # -ngl and puts it on the card first, then the last layers. Leaving it in RAM instead is slower even when it is
        # big (measured, 9B with a 1.9 GB head: 15 layers + head 11.9 tokens/s, 27 layers without it 11.2).
        cb = work(ubatch, True, recent=moe_share)
        best = None
        for kvt in kvs:
            per_kv = kv_by_layer(prof, ctx, kvt)
            room, k, used, kv_gpu = budget - cb - rec - head, 0, 0, 0.0
            for i in range(n - 1, -1, -1):
                c = dense[i] + experts[i]
                if used + kv_gpu + c + per_kv[i] > room:
                    break
                used += c
                kv_gpu += per_kv[i]
                k += 1
            # the layers left on the CPU set the speed: already one more on the card is worth a smaller KV cache
            # (measured, 9B: 24 layers f16 / 25 q8_0 22.2 / 24.0 tokens/s, 16 / 17 12.4 / 13.0)
            if best is None or k > best[1]:
                best = (kvt, k, used, int(kv_gpu))
        kvt, k, used, kv_gpu = best
        if k:
            notes.append(f"{k} of {n} layers on the card, {n - k} on the CPU.")
            if kvt != kvs[0]:
                notes.append(f"KV cache in {kvt} to get more layers onto the card.")
            if head > 0.25 * total_w:
                notes.append(f"The output layer of this file is unusually big ({head / GiB:.1f} GB) and takes the place "
                             "of other layers: a usual quantization of the same model runs faster.")
            out["layers"] = k
            return finish(kvt, k + 1, 0, used + head + rec, kv_gpu, cb, total_w - used + prof["embd"] + ple_ram,
                          kv_bytes(prof, ctx, kvt) - kv_gpu, "partial")
        if gpu:
            notes.append("Not even one layer fits in the free VRAM: the model runs on the CPU.")
    # 4) CPU only: lower the context when RAM cannot hold the KV cache
    kvt = kvs[-1] if kv in ("auto", "", None) else kvs[0]
    free_ram = ram_avail - int(ram_keep_gib * GiB) - total_w - head - prof["embd"] - ple_ram
    while ctx > 4096 and kv_bytes(prof, ctx, kvt) > free_ram:
        ctx //= 2
    if ctx != out["ctx"]:
        notes.append(f"Context lowered to {ctx}: the KV cache for more would not fit in RAM.")
        out["ctx"] = ctx
    return finish(kvt, 0, 0, 0, 0, 0, total_w + head + prof["embd"] + ple_ram, kv_bytes(prof, ctx, kvt), "cpu")


def held_mib(p: dict | None) -> int:
    """VRAM a model started with this plan holds: its own parts and the expert cache beside them."""
    return ((p or {}).get("gpu") or {}).get("total_mib", 0) + ((p or {}).get("moe_cache_mib") or 0)


def args(p: dict, flags: set[str]) -> list[str]:
    """The llama-server switches of a plan (only those this llama-server knows)."""
    a = ["-c", str(p["ctx"]), "-ngl", "999" if p["ngl"] == "all" else str(p["ngl"])]
    if p["mode"] == "cpu" and p.get("gpu_name") and "--device" in flags:
        a += ["--device", "none"]  # nothing fits on the card: keep even the work buffers off it
    if p["kv"] != "f16":
        a += ["-ctk", p["kv"], "-ctv", p["kv"]]
    if p["ncmoe"]:
        a += ["--n-cpu-moe", str(p["ncmoe"] + bool(p.get("mtp_ram")))]  # the prediction layer comes after the others
    if p.get("moe_cache_mib") and "--moe-cache-mib" in flags:
        a += ["--moe-cache-mib", str(p["moe_cache_mib"])]
        if p.get("moe_cpu_share"):
            a += ["--moe-cache-cpu-share", str(p["moe_cpu_share"])]
    if p.get("mtp"):
        a += ["--spec-type", "draft-mtp", "--spec-draft-n-max", "1"]
    if "cache_ram_mib" in p and "--cache-ram" in flags:
        a += ["--cache-ram", str(p["cache_ram_mib"])]
    if "--fit" in flags:
        a += ["--fit", "off"]  # the plan already decided; llama.cpp's own fitting would undo the reserve
    return a


def describe(p: dict) -> str:
    g, r = p.get("gpu") or {}, p.get("ram") or {}
    where = {"gpu": "all on the GPU", "moe": f"MoE split: experts of {p['ncmoe']} layers in RAM",
             "partial": f"{p.get('layers', 0)} layers and the output layer on the GPU", "cpu": "CPU only"}[p["mode"]]
    s = (f"plan: {where} · context {p['ctx']} · KV {p['kv']} · GPU {g.get('total_mib', 0)} MiB "
         f"(weights {g.get('weights_mib', 0)}, KV {g.get('kv_mib', 0)}, work {g.get('compute_mib', 0)}) of "
         f"{p.get('budget_mib', 0)} MiB budget · RAM {r.get('total_mib', 0)} MiB")
    if p.get("moe_cache_mib"):
        s += f" · expert cache {p['moe_cache_mib']} MiB"
    if p.get("mtp"):
        s += " · drafting (MTP)"
    if "cache_ram_mib" in p:
        s += f" · prompt cache {p['cache_ram_mib']} MiB"
    return s
