"""Model insight for Flintbox LoRA: recognise a model and describe its layers, quantization and memory needs, show what
a LoRA adapter changed, and map a knowledge base's vector space.

Everything here works without torch: safetensors and GGUF files are understood from their headers (for Hugging Face
repos fetched with HTTP Range requests, so no weights are downloaded), Ollama models through /api/show, and LoRA
adapters are read with numpy (they are small).
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import struct
import time
from pathlib import Path

import httpx
import numpy as np

from . import hub, tls, train
from .train import JOBS

# ------------------------------------------------------------------ number formats
# GGML tensor types: id -> (name, bits per weight)
GGML = {0: ("F32", 32), 1: ("F16", 16), 2: ("Q4_0", 4.5), 3: ("Q4_1", 5), 6: ("Q5_0", 5.5), 7: ("Q5_1", 6),
        8: ("Q8_0", 8.5), 9: ("Q8_1", 9), 10: ("Q2_K", 2.625), 11: ("Q3_K", 3.4375), 12: ("Q4_K", 4.5),
        13: ("Q5_K", 5.5), 14: ("Q6_K", 6.5625), 15: ("Q8_K", 9.125), 16: ("IQ2_XXS", 2.0625), 17: ("IQ2_XS", 2.3125),
        18: ("IQ3_XXS", 3.0625), 19: ("IQ1_S", 1.5625), 20: ("IQ4_NL", 4.5), 21: ("IQ3_S", 3.4375), 22: ("IQ2_S", 2.5),
        23: ("IQ4_XS", 4.25), 24: ("I8", 8), 25: ("I16", 16), 26: ("I32", 32), 27: ("I64", 64), 28: ("F64", 64),
        29: ("IQ1_M", 1.75), 30: ("BF16", 16), 34: ("TQ1_0", 1.6875), 35: ("TQ2_0", 2.0625), 39: ("MXFP4", 4.25), 40: ("NVFP4", 4.5),
        41: ("Q1_0", 1.125), 42: ("Q2_0", 2.25), 43: ("F8_E4M3", 8)}
BPW = {n: b for n, b in GGML.values()}
ST_BITS = {"F64": 64, "F32": 32, "F16": 16, "BF16": 16, "F8_E4M3": 8, "F8_E5M2": 8, "I64": 64, "I32": 32, "I16": 16,
           "I8": 8, "U8": 8, "BOOL": 8, "U16": 16, "U32": 32}
# what a model would weigh at other precisions (bits per weight, incl. scales)
ALT_QUANTS = [("F16", 16), ("Q8_0", 8.5), ("Q6_K", 6.56), ("Q5_K_M", 5.69), ("Q4_K_M", 4.85), ("IQ4_XS", 4.25),
              ("Q3_K_M", 3.91), ("IQ3_XXS", 3.06), ("Q2_K", 2.96), ("IQ2_XXS", 2.06)]

COMP_ORDER = ["embed", "ple", "attn", "linear_attn", "mlp", "router", "experts", "shared", "conn", "norm", "mtp",
              "head", "vision", "other"]
LOOKUP = ("embed", "ple")  # tables that are looked up, not multiplied: not part of the per-token compute
COMP_LABEL = {"embed": "Embedding", "ple": "Per-layer embedding (PLE)", "conn": "Hyper-connections",
              "mtp": "MTP (multi-token prediction)", "attn": "Attention", "linear_attn": "Linear attention / SSM", "mlp": "MLP",
              "router": "Router", "experts": "Experts (MoE)", "shared": "Shared expert", "norm": "Normalization",
              "head": "Output head", "vision": "Vision", "other": "Other"}
LAYER_RE = re.compile(r"(?:^|\.)(?:layers|blk|h|block|blocks|layer)\.(\d+)\.")


def component(name: str) -> str:
    n = name.lower()
    if any(k in n for k in ("visual", "vision", "mm_proj", "mmproj", "image_", "patch_embed")):
        return "vision"
    if "per_layer" in n and ("embd" in n or "embed" in n):
        return "ple"
    if "nextn" in n or ".mtp." in n or n.startswith("mtp."):
        return "mtp"
    if n.startswith("hc_") or ".hc_" in n or "hyper_conn" in n:
        return "conn"
    if any(k in n for k in ("embed_tokens", "token_embd", "wte.", "tok_embeddings", "word_embeddings")):
        return "embed"
    if n.startswith("lm_head") or n in ("output.weight",) or n.endswith(".lm_head.weight"):
        return "head"
    if "norm" in n or ".ln_" in n or n.startswith("ln_"):
        return "norm"
    if any(k in n for k in ("gate_inp", "router", "mlp.gate.weight", "mlp.gate.bias", "exp_probs")):
        return "router"
    if "shared_expert" in n or "shexp" in n:
        return "shared"
    if "experts" in n or "_exps" in n:
        return "experts"
    if any(k in n for k in ("ssm", "linear_attn", "mamba", "conv1d", "time_mix", "delta")):
        return "linear_attn"
    if any(k in n for k in ("attn", "attention", "q_proj", "k_proj", "v_proj", "o_proj", "qkv")):
        return "attn"
    if any(k in n for k in ("mlp", "ffn", "feed_forward", "fc1", "fc2", "gate_proj", "up_proj", "down_proj")):
        return "mlp"
    return "other"


def short_name(name: str) -> str:
    """Tensor name inside its layer: 'model.layers.3.self_attn.q_proj.weight' -> 'self_attn.q_proj.weight'."""
    m = LAYER_RE.search(name)
    return name[m.end():] if m else name


# ------------------------------------------------------------------ byte sources (local file / HTTP range)
class Source:
    """Random access to the beginning of a file; remote files are fetched in growing Range chunks."""

    def __init__(self, path: str | None = None, url: str | None = None, headers: dict | None = None):
        self.path, self.url, self.headers = path, url, headers or {}
        self.buf = b""
        self.size = os.path.getsize(path) if path else None
        self._client = httpx.Client(timeout=60, follow_redirects=True) if url else None

    def ensure(self, end: int):
        if end <= len(self.buf):
            return
        want = max(end, len(self.buf) * 2, 1 << 21)
        if self.size is not None:
            want = min(want, self.size)
        if end > want:
            raise EOFError("file shorter than its header")
        if self.path:
            with open(self.path, "rb") as f:
                self.buf = f.read(want)
        else:
            r = self._client.get(self.url, headers={**self.headers, "Range": f"bytes=0-{want - 1}"})
            if r.status_code not in (200, 206):
                raise RuntimeError(f"HTTP {r.status_code}: {self.url}")
            self.buf = r.content[:want] if r.status_code == 206 else r.content
            cr = r.headers.get("content-range", "")
            if "/" in cr and cr.split("/")[-1].isdigit():
                self.size = int(cr.split("/")[-1])
            if len(self.buf) < end:
                raise EOFError("file shorter than its header")

    def read(self, off: int, n: int) -> bytes:
        self.ensure(off + n)
        return self.buf[off:off + n]

    def close(self):
        if self._client:
            self._client.close()


def safetensors_header(src: Source) -> dict:
    n = struct.unpack("<Q", src.read(0, 8))[0]
    if n > 100_000_000:
        raise RuntimeError("not a safetensors file")
    return json.loads(src.read(8, n))


PER_LAYER = 2048  # a list of numbers up to this long has a value for each layer (heads, sliding windows): it is kept


class _GGUFReader:
    def __init__(self, src: Source):
        self.s, self.p = src, 0

    def take(self, n: int) -> bytes:
        b = self.s.read(self.p, n)
        self.p += n
        return b

    def u32(self):
        return struct.unpack("<I", self.take(4))[0]

    def u64(self):
        return struct.unpack("<Q", self.take(8))[0]

    def string(self) -> str:
        return self.take(self.u64()).decode("utf-8", "replace")

    SCALAR = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}

    def value(self, t: int, keep_arrays: bool):
        if t in self.SCALAR:
            fmt = self.SCALAR[t]
            return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]
        if t == 8:
            return self.string()
        if t == 9:
            et, n = self.u32(), self.u64()
            if et in self.SCALAR and not keep_arrays and n > PER_LAYER:  # skip big numeric arrays (token scores…) in one step
                self.p += struct.calcsize(self.SCALAR[et]) * n
                return {"_array_len": n}
            items = [self.value(et, keep_arrays) for _ in range(n)]
            return items if keep_arrays or et in self.SCALAR or n <= 64 else {"_array_len": n}
        raise RuntimeError(f"unknown GGUF value type {t}")


def gguf_header(src: Source) -> tuple[dict, list[dict]]:
    r = _GGUFReader(src)
    if r.take(4) != b"GGUF":
        raise RuntimeError("not a GGUF file")
    version = r.u32()
    n_tensors, n_kv = r.u64(), r.u64()
    meta = {"gguf.version": version}
    for _ in range(n_kv):
        k = r.string()
        meta[k] = r.value(r.u32(), keep_arrays=False)
    tensors = []
    for _ in range(n_tensors):
        name = r.string()
        dims = [r.u64() for _ in range(r.u32())]
        t = r.u32()
        tensors.append({"name": name, "shape": dims, "type": GGML.get(t, (f"type{t}", 16))[0], "offset": r.u64(), "known": t in GGML})
    # new formats appear faster than new Flintboxes: a tensor of an unknown one is as big as the gap to the next tensor
    align = int(meta.get("general.alignment") or 32)
    end = src.size - (r.p + align - 1) // align * align if src.size else 0
    order = sorted(tensors, key=lambda x: x["offset"])
    for x, after in zip(order, [y["offset"] for y in order[1:]] + [end]):
        if not x.pop("known") and after > x["offset"]:
            x["bytes"] = after - x["offset"]
    return meta, tensors


# ------------------------------------------------------------------ building the report
TEXTS = ("architecture", "name", "model_type", "torch_dtype", "quantization", "quantized_by")


def _checked(arch: dict) -> dict:
    """What a model says about itself, with numbers only where numbers belong: a stranger wrote it, and pages show it."""
    number = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None  # noqa: E731
    return {k: str(v)[:200] if k in TEXTS and v is not None else v if k in TEXTS else number(v) for k, v in arch.items()}


def _arch_from_gguf(meta: dict, tensors: list[dict]) -> dict:
    a = meta.get("general.architecture", "")
    g = lambda k, d=None: meta.get(f"{a}.{k}", d)  # noqa: E731
    vocab = meta.get("tokenizer.ggml.tokens")
    kvh = g("attention.head_count_kv")
    heads = g("attention.head_count")
    if isinstance(kvh, list):
        kvh = max(kvh) if kvh else None
    if isinstance(heads, list):
        heads = max(heads) if heads else None
    hidden = g("embedding_length")
    return _checked({"architecture": a, "name": meta.get("general.name") or meta.get("general.basename") or "",
            "layers": g("block_count"), "hidden": hidden, "heads": heads, "kv_heads": kvh,
            "head_dim": g("attention.key_length") or (hidden // heads if hidden and heads else None),
            "ffn": g("feed_forward_length") if not isinstance(g("feed_forward_length"), list) else max(g("feed_forward_length")),
            "experts": g("expert_count"), "experts_used": g("expert_used_count"),
            "context": g("context_length"), "vocab": vocab.get("_array_len") if isinstance(vocab, dict) else (len(vocab) if vocab else None),
            "rope_theta": g("rope.freq_base"), "file_type": meta.get("general.file_type"),
            "quantized_by": meta.get("general.quantized_by", "")})


def _arch_from_config(cfg: dict) -> dict:
    tc = cfg.get("text_config") or cfg.get("llm_config") or cfg
    g = lambda *ks: next((tc.get(k) for k in ks if tc.get(k) is not None), None)  # noqa: E731
    hidden, heads = g("hidden_size", "n_embd", "d_model"), g("num_attention_heads", "n_head")
    if not all(isinstance(x, int) for x in (hidden, heads)):
        hidden, heads = [x if isinstance(x, int) else None for x in (hidden, heads)]
    return _checked({"architecture": (cfg.get("architectures") or [cfg.get("model_type", "")])[0],
            "name": cfg.get("_name_or_path", ""), "layers": g("num_hidden_layers", "n_layer", "num_layers"),
            "hidden": hidden, "heads": heads, "kv_heads": g("num_key_value_heads") or heads,
            "head_dim": g("head_dim") or (hidden // heads if hidden and heads else None),
            "ffn": g("intermediate_size", "ffn_hidden_size", "n_inner"),
            "experts": g("num_experts", "num_local_experts", "n_routed_experts"),
            "experts_used": g("num_experts_per_tok", "num_experts_per_token", "moe_top_k"),
            "context": g("max_position_embeddings", "n_positions", "seq_length"), "vocab": g("vocab_size"),
            "rope_theta": g("rope_theta"), "model_type": tc.get("model_type") or cfg.get("model_type"),
            "torch_dtype": cfg.get("torch_dtype") or tc.get("torch_dtype"),
            "quantization": (cfg.get("quantization_config") or {}).get("quant_method"),
            "quant_bits": (cfg.get("quantization_config") or {}).get("bits")})


def _st_tensors(header: dict, qcfg: dict) -> list[dict]:
    """safetensors header -> tensor list with real parameter counts (packed 4-bit formats unpacked)."""
    bits = int(qcfg.get("bits") or 4)
    method = (qcfg.get("quant_method") or "").lower()
    out = []
    for name, t in header.items():
        if name == "__metadata__":
            continue
        numel = math.prod(t["shape"]) if t["shape"] else 1
        dtype = t["dtype"]
        params, label = numel, dtype
        if name.endswith(("qweight",)) and dtype in ("I32", "U32"):
            params, label = numel * (32 // bits), f"{method.upper() or 'INT'} {bits}-bit"
        elif name.endswith(("qzeros", "scales", "g_idx", "absmax", "quant_map", "quant_state", "nested_absmax",
                            "weight_scale", "input_scale", ".SCB")) or "quant_state" in name:
            params, label = 0, "quant-meta"
        elif method == "bitsandbytes" and dtype == "U8":
            params, label = numel * 2, "NF4"
        elif dtype.startswith("F8"):
            label = "FP8"
        out.append({"name": name, "shape": t["shape"], "type": label, "params": params,
                    "bytes": numel * ST_BITS.get(dtype, 16) / 8})
    return out


def build_report(arch: dict, tensors: list[dict], fmt: str, source: dict) -> dict:
    """Group tensors into the model's layer stack and summarise components, quantization and memory."""
    for t in tensors:
        if "params" not in t:
            t["params"] = math.prod(t["shape"]) if t["shape"] else 1
        if "bytes" not in t:
            t["bytes"] = t["params"] * BPW.get(t["type"], 16) / 8
        m = LAYER_RE.search(t["name"])
        t["layer"] = int(m.group(1)) if m and component(t["name"]) != "vision" else None
        t["comp"] = component(t["name"])

    n_layers = max([t["layer"] for t in tensors if t["layer"] is not None] + [-1]) + 1
    layers = [{"index": i, "params": 0, "bytes": 0.0, "comps": {}, "quant": {}, "tensors": {}} for i in range(n_layers)]
    glob: dict[str, dict] = {}
    for t in tensors:
        if t["layer"] is not None:
            L = layers[t["layer"]]
            L["params"] += t["params"]
            L["bytes"] += t["bytes"]
            L["comps"][t["comp"]] = L["comps"].get(t["comp"], 0) + t["params"]
            if t["params"]:
                L["quant"][t["type"]] = L["quant"].get(t["type"], 0) + t["params"]
            key = re.sub(r"\.experts\.\d+\.", ".experts.*.", short_name(t["name"]))
            e = L["tensors"].setdefault(key, {"name": key, "shape": t["shape"], "type": t["type"], "params": 0,
                                              "count": 0, "comp": t["comp"]})
            e["params"] += t["params"]
            e["count"] += 1
        else:
            gname = t["comp"] if t["comp"] in ("embed", "ple", "head", "vision", "norm", "mtp") else "other"
            G = glob.setdefault(gname, {"name": gname, "label": COMP_LABEL[gname], "params": 0, "bytes": 0.0,
                                        "quant": {}, "tensors": []})
            G["params"] += t["params"]
            G["bytes"] += t["bytes"]
            if t["params"]:
                G["quant"][t["type"]] = G["quant"].get(t["type"], 0) + t["params"]
            if len(G["tensors"]) < 40:
                G["tensors"].append({"name": t["name"], "shape": t["shape"], "type": t["type"], "params": t["params"]})
    for L in layers:
        L["tensors"] = sorted(L["tensors"].values(), key=lambda e: COMP_ORDER.index(e["comp"]))
        c = L["comps"]
        kv = any(re.search(r"(^|\.)(attn_k|k_proj|attn_kv|attn_qkv|qkv_proj|wk)\.", e["name"]) for e in L["tensors"])
        L["has_attn"] = kv and not c.get("linear_attn") and not c.get("mtp")
        L["mixer"] = "linear" if c.get("linear_attn") else "attn" if kv else "none"
        L["kind"] = "mtp" if c.get("mtp") else ("moe" if c.get("experts") else "dense")

    total = sum(t["params"] for t in tensors)
    total_bytes = sum(t["bytes"] for t in tensors)
    comps, cbytes = {}, {}
    for t in tensors:
        comps[t["comp"]] = comps.get(t["comp"], 0) + t["params"]
        cbytes[t["comp"]] = cbytes.get(t["comp"], 0) + t["bytes"]
    quant: dict[str, dict] = {}
    for t in tensors:
        if not t["params"]:
            continue
        q = quant.setdefault(t["type"], {"type": t["type"], "params": 0, "bytes": 0.0, "tensors": 0})
        q["params"] += t["params"]
        q["bytes"] += t["bytes"]
        q["tensors"] += 1
    for q in quant.values():
        q["bpw"] = round(8 * q["bytes"] / q["params"], 2) if q["params"] else None
        q["share"] = round(q["params"] / total, 4) if total else 0

    lookup = sum(comps.get(k, 0) for k in LOOKUP)
    core = total - lookup - comps.get("vision", 0) - comps.get("mtp", 0)
    active = core
    ex, used = arch.get("experts"), arch.get("experts_used")
    if comps.get("experts") and ex and used:
        active = core - comps["experts"] * (1 - used / ex)
    arch["layers"] = arch.get("layers") or n_layers
    attn_layers = sum(1 for L in layers if L["has_attn"]) or arch["layers"] or 0
    kv = None
    if arch.get("kv_heads") and arch.get("head_dim"):
        kv = {"attn_layers": attn_layers, "per_token_f16": 2 * attn_layers * arch["kv_heads"] * arch["head_dim"] * 2,
              "per_token_q8": 2 * attn_layers * arch["kv_heads"] * arch["head_dim"] * 1.0625}
    lm_params = total - comps.get("vision", 0)
    return {
        "source": source, "format": fmt, "arch": arch,
        "totals": {"params": total, "core_params": core, "lookup_params": lookup, "active_params": round(active), "bytes": round(total_bytes),
                   "bpw": round(8 * total_bytes / total, 2) if total else None, "tensors": len(tensors),
                   "moe": bool(comps.get("experts")), "hybrid": bool(comps.get("linear_attn"))},
        "components": [{"comp": k, "label": COMP_LABEL[k], "params": comps[k], "bytes": round(cbytes[k])}
                       for k in COMP_ORDER if comps.get(k)],
        "globals": sorted(glob.values(), key=lambda g: COMP_ORDER.index(g["name"])),
        "layers": layers, "quant": sorted(quant.values(), key=lambda q: -q["params"]), "kv": kv,
        "alt_quants": [{"type": n, "bpw": b, "bytes": round(lm_params * b / 8)} for n, b in ALT_QUANTS],
    }


# ------------------------------------------------------------------ recognising the source
def _hf_url(repo: str, file: str) -> str:
    return f"{hub.HF}/{repo}/resolve/main/{file}"


def _analyze_hf(repo: str, file: str | None) -> dict:
    with httpx.Client(timeout=30, follow_redirects=True, headers=hub._headers()) as c:
        r = c.get(f"{hub.HF}/api/models/{repo}/tree/main", params={"recursive": "true"})
        if r.status_code == 401 or r.status_code == 403:
            raise RuntimeError("The model is gated – set HF_TOKEN under Settings › Keys.")
        if r.status_code == 404:
            raise RuntimeError(f"No such Hugging Face model: {repo}")
        r.raise_for_status()
        files = [f["path"] for f in r.json() if f.get("type") == "file"]
        cfg = {}
        if "config.json" in files:
            cfg = c.get(_hf_url(repo, "config.json")).json()
        index = c.get(_hf_url(repo, "model.safetensors.index.json")).json() if "model.safetensors.index.json" in files else None
    st = _one_layout(sorted(f for f in files if f.endswith(".safetensors") and "/" not in f), index)
    ggufs = sorted(f for f in files if f.lower().endswith(".gguf"))
    if file and file.lower().endswith(".gguf") or (not st and ggufs):
        if not file:  # a reasonable default variant: Q4_K_M, else the first main model file
            mains = [g for g in ggufs if not re.search(r"mmproj|imatrix|draft|mtp", g, re.I)]
            file = next((g for g in mains if "q4_k_m" in g.lower()), (mains or ggufs)[0])
            file = re.sub(r"-\d{5}-of-(\d{5})", "-00001-of-\\1", file)
        src = Source(url=_hf_url(repo, file), headers=hub._headers())
        try:
            meta, tensors = gguf_header(src)
            n_shards = meta.get("split.count") or 1
            for i in range(2, int(n_shards) + 1):  # split GGUF: tensor lists live in every shard
                f2 = re.sub(r"-00001-of-", f"-{i:05d}-of-", file)
                s2 = Source(url=_hf_url(repo, f2), headers=hub._headers())
                try:
                    tensors += gguf_header(s2)[1]
                finally:
                    s2.close()
        finally:
            src.close()
        return build_report(_arch_from_gguf(meta, tensors), tensors, "gguf",
                            {"kind": "hf", "ref": repo, "file": file, "variants": ggufs[:60]})
    if not st:
        raise RuntimeError("This repo has no safetensors or GGUF file.")
    tensors = []
    for f in st:
        src = Source(url=_hf_url(repo, f), headers=hub._headers())
        try:
            tensors += _st_tensors(safetensors_header(src), cfg.get("quantization_config") or {})
        finally:
            src.close()
    return build_report(_arch_from_config(cfg), tensors, "safetensors",
                        {"kind": "hf", "ref": repo, "file": None, "variants": ggufs[:60]})


def _one_layout(names: list[str], index: dict | None) -> list[str]:
    """The safetensors files that make up the model. Some repositories have the same weights twice, as model-….safetensors and
    as consolidated.safetensors."""
    named = sorted(set((index or {}).get("weight_map", {}).values()) & set(names))
    if named:
        return named
    if "model.safetensors" in names:
        return ["model.safetensors"]
    return [n for n in names if not n.startswith("consolidated")] or names


def _analyze_local(path: Path) -> dict:
    if path.is_file() and path.suffix.lower() == ".gguf":
        from .memplan import shards
        meta, tensors = {}, []
        for f in shards(path):  # the tensor lists of a split file are in every part
            if not f.exists():
                raise RuntimeError(f"A part of this model is missing: {f.name}")
            src = Source(path=str(f))
            try:
                m, t = gguf_header(src)
            finally:
                src.close()
            meta, tensors = meta or m, tensors + t
        return build_report(_arch_from_gguf(meta, tensors), tensors, "gguf", {"kind": "file", "ref": str(path)})
    if path.is_dir():
        cfgp = path / "config.json"
        cfg = json.loads(cfgp.read_text(encoding="utf-8")) if cfgp.exists() else {}
        idx = path / "model.safetensors.index.json"
        st = [path / n for n in _one_layout(sorted(f.name for f in path.glob("*.safetensors")),
                                            json.loads(idx.read_text(encoding="utf-8")) if idx.exists() else None)]
        if not st:
            g = sorted(path.glob("*.gguf"))
            g = [x for x in g if "mmproj" not in x.name.lower()] or g
            if g:
                return _analyze_local(g[0])
            raise RuntimeError("The folder has no safetensors or GGUF file.")
        tensors = []
        for f in st:
            tensors += _st_tensors(safetensors_header(Source(path=str(f))), cfg.get("quantization_config") or {})
        return build_report(_arch_from_config(cfg), tensors, "safetensors", {"kind": "folder", "ref": str(path)})
    raise RuntimeError(f"Not found: {path}")


def _analyze_ollama(name: str) -> dict:
    with httpx.Client(timeout=60, trust_env=tls.by_proxy(hub.OLLAMA)) as c:
        r = c.post(hub.OLLAMA + "/api/show", json={"model": name, "verbose": True})
        if r.status_code == 404:
            raise RuntimeError(f"No such Ollama model: {name}")
        r.raise_for_status()
        d = r.json()
    meta = {k: ({"_array_len": len(v)} if isinstance(v, list) and len(v) > 64 else v)
            for k, v in (d.get("model_info") or {}).items()}
    tensors = [{"name": t["name"], "shape": t.get("shape") or [], "type": t.get("type", "F16")}
               for t in d.get("tensors") or []]
    if not tensors:
        raise RuntimeError("This Ollama version does not return the tensor list (/api/show verbose).")
    arch = _arch_from_gguf(meta, tensors)
    arch["name"] = arch.get("name") or name
    det = d.get("details") or {}
    arch["quantization_level"] = det.get("quantization_level")
    return build_report(arch, tensors, "gguf", {"kind": "ollama", "ref": name})


def _job_meta(jid: str) -> dict:
    p = JOBS / jid / "job.json"
    if not p.exists():
        raise RuntimeError(f"No such training run: {jid}")
    return json.loads(p.read_text(encoding="utf-8"))


_cache: dict[str, tuple[float, dict]] = {}


def _stamp(src: str) -> str:
    """Size and time of what is on the disk: a new export under the same name is another model, and a deleted one is none."""
    p = Path(src).expanduser()
    if src.startswith("job:"):
        try:
            p = train.job_out(src[4:], _job_meta(src[4:])["cfg"])
        except (RuntimeError, OSError, ValueError):
            return ""
    try:
        files = [p] if p.is_file() else sorted([*p.glob("*"), *p.glob("*/*")])[:2000] if p.is_dir() else []
        return ",".join(f"{f.name}:{(s := f.stat()).st_size}:{s.st_mtime_ns}" for f in files if f.is_file())
    except OSError:
        return ""


def analyze(src: str, file: str | None = None) -> dict:
    """Recognise what `src` is (job:ID, ollama:NAME, local path, HF repo, or an Ollama model name) and analyse it."""
    src = src.strip().strip('"')
    key = f"{src}|{file or ''}|{_stamp(src)}"
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    if src.startswith("job:"):
        jid = src[4:]
        meta = _job_meta(jid)
        base = meta["cfg"].get("base_model", "")
        if meta["cfg"].get("method") == "full":  # no adapter: the trained model itself
            whole = train.job_out(jid, meta["cfg"]) / "merged"
            if not whole.exists():
                raise RuntimeError("The trained model of this run is not on the disk any more")
            rep = _analyze_local(whole)
            return {**rep, "source": {**rep["source"], "job": jid, "job_name": meta["cfg"].get("name", ""), "base": base}}
        rep = analyze(base)
        rep = {**rep, "source": {**rep["source"], "job": jid, "job_name": meta["cfg"].get("name", ""), "base": base},
               "lora": lora_summary(jid)}
    elif src.startswith("ollama:"):
        rep = _analyze_ollama(src[7:])
    elif Path(src).expanduser().exists():
        rep = _analyze_local(Path(src).expanduser())
    elif re.fullmatch(r"[\w.\-]+/[\w.\-]+", src):
        rep = _analyze_hf(src, file)
    else:
        rep = _analyze_ollama(src)
    _cache[key] = (time.time(), rep)
    return rep


async def sources() -> dict:
    """Suggestions for the picker: trained adapters, Ollama models, downloaded GGUFs, recent base models."""
    jobs, bases = [], []
    if JOBS.exists():
        for d in train.newest_first(JOBS):
            m = train.read_meta(d)
            if not m or m.get("kind") != "train":
                continue
            if len(jobs) >= 60:
                break
            b = m["cfg"].get("base_model", "")
            if b and b not in bases:
                bases.append(b)
            if (train.job_out(m["id"], m["cfg"]) / "adapter").exists():
                jobs.append({"id": m["id"], "name": m["cfg"].get("name", ""), "base": b, "status": train.JOBS_LIVE[m["id"]].status if m["id"] in train.JOBS_LIVE else m["status"],
                             "started": m["started"]})
    ol = await hub.ollama_status()
    return {"jobs": jobs, "bases": bases[:12], "ollama": ol.get("models", []), "local": hub.local_models()}


# ------------------------------------------------------------------ LoRA adapters
NP_DT = {"F32": np.float32, "F16": np.float16, "F64": np.float64}


def _st_load(path: Path, names: list[str] | None = None) -> dict[str, np.ndarray]:
    """Read (some) tensors of a safetensors file with numpy; bf16 is widened to float32."""
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        header = json.loads(f.read(n))
    mm = np.memmap(path, dtype=np.uint8, mode="r", offset=8 + n)
    out = {}
    for name, t in header.items():
        if name == "__metadata__" or (names is not None and name not in names):
            continue
        a, b = t["data_offsets"]
        raw = mm[a:b]
        if t["dtype"] == "BF16":
            arr = (raw.view(np.uint16).astype(np.uint32) << 16).view(np.float32)
        elif t["dtype"] in NP_DT:
            arr = raw.view(NP_DT[t["dtype"]])
        else:
            continue
        out[name] = arr.reshape(t["shape"])
    return out


MOD_SHORT = [("q_proj", "q"), ("k_proj", "k"), ("v_proj", "v"), ("o_proj", "o"), ("qkv_proj", "qkv"),
             ("gate_up_proj", "gate_up"), ("gate_proj", "gate"), ("up_proj", "up"), ("down_proj", "down"),
             ("out_proj", "out"), ("in_proj", "in"), ("fc1", "fc1"), ("fc2", "fc2"), ("dense", "dense"),
             ("lm_head", "lm_head"), ("embed_tokens", "embed")]


def _mod_key(module: str) -> str:
    last = module.split(".")[-1]
    for k, s in MOD_SHORT:
        if last == k:
            return s
    return last


def _adapter_dir(jid: str) -> Path:
    d = train.job_out(jid) / "adapter"
    if not (d / "adapter_model.safetensors").exists():
        raise RuntimeError("This training run has no saved LoRA adapter.")
    return d


def _lora_factors(jid: str):
    d = _adapter_dir(jid)
    acfg = json.loads((d / "adapter_config.json").read_text(encoding="utf-8"))
    w = _st_load(d / "adapter_model.safetensors")
    mods: dict[str, dict] = {}
    for name, arr in w.items():
        m = re.match(r"(?:base_model\.model\.)?(.+)\.lora_([AB])(?:\.[\w\-]+)?\.weight$", name)
        if m:
            mods.setdefault(m.group(1), {})[m.group(2)] = arr.astype(np.float64)
    alpha, rs = float(acfg.get("lora_alpha", 16)), bool(acfg.get("use_rslora"))
    out = {}
    for mod, f in mods.items():
        if "A" not in f or "B" not in f:
            continue
        r = f["A"].shape[0]
        a = float((acfg.get("alpha_pattern") or {}).get(_mod_key(mod), alpha))
        out[mod] = (f["A"], f["B"], a / (math.sqrt(r) if rs else r))
    return acfg, out


def lora_summary(jid: str) -> dict:
    """Per module: ||ΔW||_F (ΔW = s·B·A), its singular values and effective rank – computed in r×r space."""
    acfg, facs = _lora_factors(jid)
    mods = []
    for mod, (A, B, s) in facs.items():
        qa, ra = np.linalg.qr(A.T)  # A^T = Qa Ra
        qb, rb = np.linalg.qr(B)    # B = Qb Rb
        sv = np.linalg.svd(rb @ ra.T, compute_uv=False) * abs(s)
        norm = float(np.sqrt((sv ** 2).sum()))
        p = sv / sv.sum() if sv.sum() > 0 else sv
        erank = float(np.exp(-(p[p > 0] * np.log(p[p > 0])).sum())) if sv.sum() > 0 else 0.0
        m = LAYER_RE.search(mod + ".")
        mods.append({"module": mod, "layer": int(m.group(1)) if m else None, "key": _mod_key(mod),
                     "comp": component(mod + ".weight"), "shape": [int(B.shape[0]), int(A.shape[1])],
                     "rank": int(A.shape[0]), "norm": norm, "sv": [round(float(x), 6) for x in sv],
                     "erank": round(erank, 2), "params": int(A.size + B.size)})
    rel = _relative_cache(jid)
    if rel:
        for m in mods:
            bn = rel.get(m["module"])
            m["base_norm"] = bn
            m["rel"] = m["norm"] / bn if bn else None
    keys = []
    for m in mods:
        if m["key"] not in keys:
            keys.append(m["key"])
    order = [s for _, s in MOD_SHORT]
    keys.sort(key=lambda k: order.index(k) if k in order else 99)
    layers = sorted({m["layer"] for m in mods if m["layer"] is not None})
    per_layer = {L: sum(m["norm"] ** 2 for m in mods if m["layer"] == L) ** .5 for L in layers}
    per_key = {k: sum(m["norm"] ** 2 for m in mods if m["key"] == k) ** .5 for k in keys}
    top = sorted(mods, key=lambda m: -(m["rel"] if m.get("rel") else m["norm"]))[:12]
    return {"job": jid, "r": acfg.get("r"), "alpha": acfg.get("lora_alpha"), "rslora": bool(acfg.get("use_rslora")),
            "targets": acfg.get("target_modules"), "base": acfg.get("base_model_name_or_path"),
            "params": sum(m["params"] for m in mods), "modules": mods, "keys": keys, "layers": layers,
            "per_layer": per_layer, "per_key": per_key, "top": [m["module"] for m in top],
            "relative": bool(rel)}


def lora_compare(a: str, b: str) -> dict:
    """How similar two adapters' updates are, per module: cos(ΔW1, ΔW2) and the norm ratio."""
    _, fa = _lora_factors(a)
    _, fb = _lora_factors(b)
    out = []
    for mod in fa.keys() & fb.keys():
        A1, B1, s1 = fa[mod]
        A2, B2, s2 = fb[mod]
        if B1.shape[0] != B2.shape[0] or A1.shape[1] != A2.shape[1]:
            continue
        dot = s1 * s2 * float(((B1.T @ B2) * (A1 @ A2.T)).sum())
        n1 = abs(s1) * float(np.sqrt(max(((B1.T @ B1) * (A1 @ A1.T)).sum(), 0)))
        n2 = abs(s2) * float(np.sqrt(max(((B2.T @ B2) * (A2 @ A2.T)).sum(), 0)))
        m = LAYER_RE.search(mod + ".")
        out.append({"module": mod, "layer": int(m.group(1)) if m else None, "key": _mod_key(mod),
                    "cos": dot / (n1 * n2) if n1 and n2 else 0.0, "ratio": n2 / n1 if n1 else None,
                    "norm_a": n1, "norm_b": n2})
    if not out:
        raise RuntimeError("The two adapters are not comparable (different base model or target modules).")
    cos = [o["cos"] for o in out]
    return {"a": a, "b": b, "modules": out, "mean_cos": sum(cos) / len(cos),
            "only_a": sorted(fa.keys() - fb.keys())[:20], "only_b": sorted(fb.keys() - fa.keys())[:20]}


# relative change needs the base weights: read them locally (model folder or the Hugging Face cache)
def _hf_cache_dir(repo: str) -> Path | None:
    roots = [os.environ.get("HF_HUB_CACHE"), os.environ.get("HF_HOME") and str(Path(os.environ["HF_HOME"]) / "hub"),
             str(Path.home() / ".cache" / "huggingface" / "hub")]
    for r in filter(None, roots):
        snaps = Path(r) / f"models--{repo.replace('/', '--')}" / "snapshots"
        if snaps.exists():
            for s in sorted(snaps.iterdir(), key=lambda p: -p.stat().st_mtime):
                if list(s.glob("*.safetensors")):
                    return s
    return None


def _relative_cache(jid: str) -> dict | None:
    p = JOBS / jid / "lora_base_norms.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def start_relative(jid: str):
    from . import tasks
    meta = _job_meta(jid)
    base = meta["cfg"].get("base_model", "")
    folder = Path(base) if Path(base).is_dir() else _hf_cache_dir(base)
    if not folder:
        raise RuntimeError("The base model weights are not on this machine (Hugging Face cache) – they are needed for the relative change.")

    async def run(t):
        _, facs = await asyncio.to_thread(_lora_factors, jid)
        want = {m: m + ".weight" for m in facs}
        files = sorted(folder.glob("*.safetensors"))
        t.progress(0, len(files), "reading base model weights")
        norms: dict[str, float] = {}
        for i, f in enumerate(files):
            t.check()

            def one(f=f):
                with open(f, "rb") as fh:
                    n = struct.unpack("<Q", fh.read(8))[0]
                    names = set(json.loads(fh.read(n)))
                hit = {m: w for m, w in want.items() if w in names}
                arrs = _st_load(f, list(hit.values()))
                return {m: float(np.sqrt((arrs[w].astype(np.float32) ** 2).sum(dtype=np.float64)))
                        for m, w in hit.items() if w in arrs}

            norms.update(await asyncio.to_thread(one))
            t.progress(i + 1, len(files))
        if not norms:
            raise RuntimeError("No base model weights match the adapter modules.")
        (JOBS / jid / "lora_base_norms.json").write_text(json.dumps(norms), encoding="utf-8")
        for k in [k for k in _cache if k.startswith(f"job:{jid}|")]:
            _cache.pop(k, None)
        return {"modules": len(norms)}

    return tasks.start("lora-relative", f"Relative change – {meta['cfg'].get('name', jid)}", run, ref=jid)


# ------------------------------------------------------------------ vector space of a knowledge base
def vector_map(cid: str, limit: int = 3000) -> dict:
    from . import rag
    coll = rag.get_collection(cid)
    if not coll:
        raise RuntimeError("Unknown knowledge base")
    with rag._lock:
        rows = rag.db().execute(
            "SELECT c.id, c.vec, c.text, c.ord, d.title, d.id AS doc FROM chunks c JOIN docs d ON d.id=c.doc "
            "WHERE c.coll=? AND c.vec IS NOT NULL ORDER BY c.id LIMIT ?", (cid, limit)).fetchall()
    if not rows:
        return {"collection": coll["name"], "count": 0, "points": [], "docs": [],
                "embed_model": coll.get("embed_model")}
    m = np.frombuffer(b"".join(r["vec"] for r in rows), dtype=np.float32).reshape(len(rows), -1).astype(np.float64)
    norms = np.linalg.norm(m, axis=1)
    x = m / np.maximum(norms[:, None], 1e-9)
    mean = x.mean(axis=0)
    _, s, vt = np.linalg.svd(x - mean, full_matrices=False)
    comp = vt[:2]
    xy = (x - mean) @ comp.T
    var = (s ** 2) / max((s ** 2).sum(), 1e-12)
    docs, didx = [], {}
    for r in rows:
        if r["doc"] not in didx:
            didx[r["doc"]] = len(docs)
            docs.append({"id": r["doc"], "title": r["title"], "n": 0})
        docs[didx[r["doc"]]]["n"] += 1
    pts = [{"id": r["id"], "x": round(float(xy[i, 0]), 5), "y": round(float(xy[i, 1]), 5), "d": didx[r["doc"]],
            "t": (r["text"] or "")[:160]} for i, r in enumerate(rows)]
    xs = x[:1500]
    sim = xs @ xs.T
    np.fill_diagonal(sim, -1)
    return {"collection": coll["name"], "embed_model": coll.get("embed_model"), "count": len(rows),
            "dim": int(m.shape[1]), "docs": docs, "points": pts, "explained": [round(float(v), 4) for v in var[:2]],
            "norm_mean": round(float(norms.mean()), 4), "nn_cos_mean": round(float(sim.max(axis=1).mean()), 4),
            "_basis": {"mean": mean, "comp": comp}}


async def vector_query(cid: str, query: str, k: int = 8) -> dict:
    from . import rag
    coll = rag.get_collection(cid)
    if not coll or not coll.get("embed_model"):
        raise RuntimeError("This knowledge base has no embedding model (keyword search only).")
    vm = await asyncio.to_thread(vector_map, cid)
    qv = np.asarray((await rag.embed(coll["embed_provider"], coll["embed_model"], [query], kind="query"))[0],
                    dtype=np.float64)
    qv /= max(np.linalg.norm(qv), 1e-9)
    b = vm["_basis"]
    q_xy = (qv - b["mean"]) @ b["comp"].T
    with rag._lock:
        rows = rag.db().execute("SELECT id, vec FROM chunks WHERE coll=? AND vec IS NOT NULL ORDER BY id LIMIT 3000",
                                (cid,)).fetchall()
    mat = np.frombuffer(b"".join(r["vec"] for r in rows), dtype=np.float32).reshape(len(rows), -1).astype(np.float64)
    mat /= np.maximum(np.linalg.norm(mat, axis=1)[:, None], 1e-9)
    sims = mat @ qv
    top = np.argsort(-sims)[:k]
    return {"x": float(q_xy[0]), "y": float(q_xy[1]),
            "hits": [{"id": rows[i]["id"], "score": round(float(sims[i]), 4)} for i in top]}


def public(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}
