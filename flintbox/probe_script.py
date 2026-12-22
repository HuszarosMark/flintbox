"""Flintbox model inspector worker – runs in the training environment, on the CPU only.

A long-lived process: Flintbox sends one JSON command per line on stdin and reads one answer per line on stdout
(lines starting with "@@"). The CPU is used on purpose, so a training run on the GPU is never disturbed.

Commands
  load      {"kind": "hf" | "gguf", "path": ...}           -> structure of the model
  weights   {"name": tensor name, "expert": 0}             -> a down-sampled |weight| map of one matrix
  run       {"text": ...}                                  -> tokens; FFN activations and attention are kept
  layer     {"layer": i}                                   -> neurons (tokens x neurons) and attention (heads x T x T)
  lens      {}                                             -> the prediction at every layer ("logit lens"): for each
                                                              layer and token the most likely next token, its
                                                              probability and that of the final answer

Hugging Face models (safetensors) support everything. GGUF files (Ollama, llama.cpp) are read with gguf-py and
support only the weights view: running them needs the original model.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import traceback

os.environ.setdefault("USE_HUB_KERNELS", "NO")
os.environ["CUDA_VISIBLE_DEVICES"] = ""  # CPU only: never compete with a training run for VRAM

import numpy as np  # noqa: E402

MAX_TOKENS = 96
MAP_ROWS, MAP_COLS = 160, 320
LIVE_MAX_PARAMS = 9e9  # bigger models do not fit the RAM of a typical PC in bf16

M: dict = {}


def out(obj):
    sys.stdout.write("@@" + json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def b64_i8(a: np.ndarray) -> tuple[str, float]:
    """Signed values packed to int8 with one scale – compact enough for big activation maps."""
    a = np.asarray(a, dtype=np.float32)
    scale = float(np.abs(a).max()) or 1.0
    q = np.clip(np.round(a / scale * 127), -127, 127).astype(np.int8)
    return base64.b64encode(q.tobytes()).decode(), scale


def b64_u8(a: np.ndarray, top: float) -> str:
    q = np.clip(np.round(np.asarray(a, dtype=np.float32) / (top or 1.0) * 255), 0, 255).astype(np.uint8)
    return base64.b64encode(q.tobytes()).decode()


def pool(a: np.ndarray, rows: int, cols: int) -> np.ndarray:
    """Block mean of a 2-D array down to at most rows x cols (uneven blocks allowed)."""
    r, c = a.shape
    ri = np.linspace(0, r, min(rows, r) + 1).astype(int)
    ci = np.linspace(0, c, min(cols, c) + 1).astype(int)
    a = np.add.reduceat(np.add.reduceat(a, ri[:-1], axis=0), ci[:-1], axis=1)
    return a / np.outer(np.diff(ri), np.diff(ci))


def weight_map(w: np.ndarray, sampled: bool) -> dict:
    w = np.asarray(w, dtype=np.float32)
    a = np.abs(w)
    g = pool(a, MAP_ROWS, MAP_COLS)
    # colour range: from the weakest to the strongest blocks, so the structure shows even when all blocks are similar
    lo, top = float(np.percentile(g, 0.5)), float(np.percentile(g, 99.5)) or float(g.max()) or 1.0
    if top <= lo:
        lo = 0.0
    hist, edges = np.histogram(w, bins=40, range=(-float(np.percentile(a, 99.9)) or -1, float(np.percentile(a, 99.9)) or 1))
    return {"grid": b64_u8(g - lo, top - lo), "rows": g.shape[0], "cols": g.shape[1], "top": top, "lo": lo,
            "stats": {"mean_abs": float(a.mean()), "std": float(w.std()), "max_abs": float(a.max()),
                      "zero_share": float((a < 1e-8).mean())},
            "hist": hist.tolist(), "hist_range": [float(edges[0]), float(edges[-1])], "sampled": sampled}


# ------------------------------------------------------------------ GGUF (weights only)
def load_gguf(path: str):
    conv = os.environ.get("FLINTBOX_GGUF_PY")
    if conv and conv not in sys.path:
        sys.path.insert(0, conv)
    try:
        from gguf import GGUFReader  # noqa: PLC0415
    except ImportError:
        raise RuntimeError("Reading GGUF files needs Flintbox's llama.cpp converter (gguf-py). It is downloaded by the first "
                           "GGUF export – export any model once, then try again.") from None
    shards = [path]
    m = re.search(r"-(\d{5})-of-(\d{5})\.gguf$", path, re.I)
    if m:  # a split model: read every part
        shards = [path[:m.start()] + f"-{k:05d}-of-{m.group(2)}.gguf" for k in range(1, int(m.group(2)) + 1)]
        missing = [x for x in shards if not os.path.exists(x)]
        if missing:
            raise RuntimeError(f"Missing part of a split GGUF: {os.path.basename(missing[0])}")
    readers = [GGUFReader(x) for x in shards]
    r = readers[0]
    arch = ""
    for f in r.fields.values():
        if f.name == "general.architecture":
            arch = bytes(f.parts[f.data[0]]).decode()
    all_t = [t for rd in readers for t in rd.tensors]
    layers: dict[int, list] = {}
    other = []
    for t in all_t:
        if len(t.shape) < 2:
            continue
        shape = [int(x) for x in reversed(t.shape.tolist())]  # numpy order: rows (outputs) first
        item = {"name": t.name, "shape": shape, "type": t.tensor_type.name, "experts": shape[0] if len(shape) == 3 and "exps" in t.name else 0}
        m = re.match(r"blk\.(\d+)\.", t.name)
        (layers.setdefault(int(m.group(1)), []) if m else other).append(item)
    M.clear()
    M.update(kind="gguf", readers=readers, tensors={t.name: t for t in all_t})
    n = max(layers) + 1 if layers else 0
    info = []
    for i in range(n):
        names = " ".join(x["name"] for x in layers.get(i, []))
        kind = ("linear attention / state space" if "ssm" in names else "attention" if re.search(r"attn_(q|qkv)\b", names)
                else "other")
        ffn = "mixture of experts" if "_exps" in names else "dense FFN" if "ffn_" in names else ""
        info.append({"i": i, "type": kind, "ffn": ffn, "matrices": layers.get(i, [])})
    return {"kind": "gguf", "arch": arch, "name": os.path.basename(path), "n_layers": n, "layers": info, "other": other,
            "live": False, "params": int(sum(int(np.prod(t.shape)) for t in all_t))}


def gguf_weights(name: str, expert: int = 0) -> dict:
    from gguf.quants import dequantize  # noqa: PLC0415
    t = M["tensors"][name]
    data = t.data
    if data.ndim == 3 and "exps" in name:
        data = data[min(max(0, expert), data.shape[0] - 1)]
    elif data.ndim > 2:
        data = data.reshape(-1, data.shape[-1])
    rows = data.shape[0]
    pick = np.unique(np.linspace(0, rows - 1, min(rows, 2048)).astype(int))  # big tensors: sample rows evenly
    w = dequantize(np.ascontiguousarray(data[pick]), t.tensor_type)
    w = w.reshape(len(pick), -1)
    return weight_map(w, sampled=len(pick) < rows)


# ------------------------------------------------------------------ Hugging Face models (everything)
def decoder_layers(model):
    import torch  # noqa: PLC0415
    n = getattr(model.config, "num_hidden_layers", None) or getattr(getattr(model.config, "text_config", None), "num_hidden_layers", None)
    for path in ("model.layers", "model.language_model.layers", "transformer.h", "model.decoder.layers", "gpt_neox.layers"):
        o = model
        try:
            for p in path.split("."):
                o = getattr(o, p)
            return list(o)
        except AttributeError:
            continue
    for mod in model.modules():
        if isinstance(mod, torch.nn.ModuleList) and (n is None or len(mod) == n):
            return list(mod)
    raise RuntimeError("Could not find the decoder layers of this model")


def ffn_out_proj(layer):
    """The FFN's output projection: its input is the activation of every FFN neuron."""
    mlp = getattr(layer, "mlp", None) or getattr(layer, "feed_forward", None)
    if mlp is None:
        return None, "none"
    if any(k in name for name, _ in mlp.named_children() for k in ("experts", "gate_up", "router")) and not hasattr(mlp, "down_proj"):
        return None, "mixture of experts"
    for nm in ("down_proj", "fc2", "c_proj", "w2", "dense_4h_to_h"):
        if hasattr(mlp, nm):
            return getattr(mlp, nm), "dense FFN"
    return None, "unknown FFN"


def load_hf(path: str):
    import torch  # noqa: PLC0415
    from transformers import AutoConfig, AutoModelForCausalLM, AutoTokenizer  # noqa: PLC0415
    torch.set_num_threads(max(1, (os.cpu_count() or 4) // 2))  # leave half the CPU to everything else
    cfg = AutoConfig.from_pretrained(path)
    tc = getattr(cfg, "text_config", None) or cfg
    h, L = getattr(tc, "hidden_size", 0), getattr(tc, "num_hidden_layers", 0)
    est = 12 * L * h * h + getattr(tc, "vocab_size", 0) * h
    if est > LIVE_MAX_PARAMS:
        raise RuntimeError(f"This model (~{est / 1e9:.0f}B parameters) is too big for the live view on the CPU. "
                           "Open its GGUF file to see the weights.")
    dtype = torch.float32 if est < 2e9 else torch.bfloat16
    tok = AutoTokenizer.from_pretrained(path)
    model = AutoModelForCausalLM.from_pretrained(path, dtype=dtype, attn_implementation="eager").eval()
    layers = decoder_layers(model)
    types = list(getattr(tc, "layer_types", None) or [])
    info = []
    for i, ly in enumerate(layers):
        mats = []
        for nm, p in ly.named_parameters():
            if p.dim() >= 2:
                mats.append({"name": nm, "shape": list(p.shape), "type": str(p.dtype).replace("torch.", ""),
                             "experts": p.shape[0] if p.dim() == 3 and "expert" in nm else 0})
        attn = getattr(ly, "self_attn", None) or getattr(ly, "attn", None) or getattr(ly, "attention", None)
        lt = types[i] if i < len(types) else ""
        kind = ("linear attention (Gated DeltaNet)" if lt == "linear_attention" or (attn is None and hasattr(ly, "linear_attn"))
                else "attention" if attn is not None else "other")
        proj, ffn = ffn_out_proj(ly)
        info.append({"i": i, "type": kind, "ffn": ffn, "matrices": mats,
                     "neurons": int(proj.in_features) if proj is not None and hasattr(proj, "in_features") else 0,
                     "heads": int(getattr(tc, "num_attention_heads", 0)) if kind == "attention" else 0})
    other = [{"name": nm, "shape": list(p.shape), "type": str(p.dtype).replace("torch.", ""), "experts": 0}
             for nm, p in model.named_parameters() if p.dim() >= 2 and ".layers." not in nm and ".h." not in nm][:8]
    M.clear()
    M.update(kind="hf", model=model, tok=tok, layers=layers, info=info, acts={}, attn={}, tokens=[])
    hooks = []
    for i, ly in enumerate(layers):
        proj, _ = ffn_out_proj(ly)
        if proj is not None:
            hooks.append(proj.register_forward_pre_hook(lambda m, a, i=i: M["acts"].__setitem__(i, a[0][0].float().numpy())))
        attn = getattr(ly, "self_attn", None) or getattr(ly, "attn", None)
        if attn is not None and info[i]["type"] == "attention":
            def grab(m, a, o, i=i):
                w = o[1] if isinstance(o, tuple) and len(o) > 1 else None
                if w is not None:
                    M["attn"][i] = w[0].float().numpy()
            hooks.append(attn.register_forward_hook(grab))
    M["hooks"] = hooks
    return {"kind": "hf", "arch": getattr(tc, "model_type", "") or cfg.model_type, "name": os.path.basename(path.rstrip("/\\")),
            "n_layers": len(layers), "layers": info, "other": other, "live": True,
            "params": int(sum(p.numel() for p in {id(p): p for p in model.parameters()}.values())),
            "hidden": h, "vocab": int(getattr(tc, "vocab_size", 0))}


def hf_weights(name: str, expert: int = 0) -> dict:
    model = M["model"]
    p = dict(model.named_parameters()).get(name)
    if p is None:  # a layer-relative name: "<i>/<name>"
        i, nm = name.split("/", 1)
        p = dict(M["layers"][int(i)].named_parameters())[nm]
    w = p.detach().float()
    if w.dim() == 3 and "expert" in name:
        w = w[min(max(0, expert), w.shape[0] - 1)]
    w = w.reshape(w.shape[0], -1)
    return weight_map(w.numpy(), sampled=False)


def hf_run(text: str) -> dict:
    import torch  # noqa: PLC0415
    tok, model = M["tok"], M["model"]
    ids = tok(text, return_tensors="pt", add_special_tokens=False)["input_ids"][:, :MAX_TOKENS]
    if ids.shape[1] == 0:
        raise RuntimeError("Type some text first")
    M["acts"].clear()
    M["attn"].clear()
    with torch.no_grad():
        o = model(input_ids=ids, use_cache=False, output_hidden_states=True)
        logits = o.logits[0].float()
    hs = o.hidden_states or ()
    M["hidden"] = [h[0].float() for h in hs[1:]]  # after every decoder layer (the last one is already normalised)
    M["final_top"] = logits.argmax(-1)
    pieces = [tok.decode([t]) for t in ids[0].tolist()]
    probs = torch.softmax(logits, -1)
    nxt = []
    for k in range(len(pieces)):  # what the model expected after each token
        p, ix = probs[k].topk(3)
        nxt.append([[tok.decode([int(j)]), round(float(q), 3)] for q, j in zip(p, ix)])
    act_strength = [float(np.abs(M["acts"][i]).mean()) if i in M["acts"] else 0.0 for i in range(len(M["layers"]))]
    M["tokens"] = pieces
    return {"tokens": pieces, "next": nxt, "layer_strength": act_strength, "truncated": ids.shape[1] >= MAX_TOKENS}


def hf_layer(i: int) -> dict:
    res = {"layer": i, "tokens": M["tokens"]}
    a = M["acts"].get(i)
    if a is not None:
        q, scale = b64_i8(a)
        fired = np.abs(a) > (0.25 * float(np.abs(a).max()) if a.size else 0)
        res["neurons"] = {"data": q, "scale": scale, "t": int(a.shape[0]), "n": int(a.shape[1]),
                          "freq": fired.mean(0).round(3).tolist(), "mean": np.abs(a).mean(0).round(5).tolist()}
    w = M["attn"].get(i)
    if w is not None:
        res["attention"] = {"data": b64_u8(w, 1.0), "heads": int(w.shape[0]), "t": int(w.shape[1])}
    return res


def final_norm(model):
    for path in ("model.norm", "model.language_model.norm", "transformer.ln_f", "model.decoder.final_layer_norm",
                 "gpt_neox.final_layer_norm", "model.final_layernorm"):
        o = model
        try:
            for p in path.split("."):
                o = getattr(o, p)
            return o
        except AttributeError:
            continue
    return None


def hf_lens() -> dict:
    """Logit lens: the last hidden state of every layer read out with the model's own final norm and output head – what
    the model would predict if it stopped at that layer. Layer by layer, so the vocabulary-sized logits of only one
    layer are in memory at a time."""
    import torch  # noqa: PLC0415
    if not M.get("hidden"):
        raise RuntimeError("Run a text first")
    model, tok = M["model"], M["tok"]
    norm, head = final_norm(model), model.get_output_embeddings()
    if head is None:
        raise RuntimeError("This model has no output head to read the layers with")
    fin = M["final_top"]
    L = len(M["hidden"])
    top_ids, top_p, fin_p = [], [], []
    with torch.no_grad():
        for li, h in enumerate(M["hidden"]):
            x = h.to(head.weight.dtype)
            if li < L - 1 and norm is not None:
                x = norm(x)
            lg = head(x.to(head.weight.dtype)).float()
            cap = getattr(getattr(model.config, "text_config", model.config), "final_logit_softcapping", None)
            if cap:
                lg = torch.tanh(lg / cap) * cap
            pr = torch.softmax(lg, -1)
            p, ix = pr.max(-1)
            top_ids.append(ix.tolist())
            top_p.append([int(round(float(v) * 255)) for v in p])
            fin_p.append([int(round(float(pr[t, fin[t]]) * 255)) for t in range(pr.shape[0])])
            del lg, pr
    vocab = sorted({i for row in top_ids for i in row} | set(fin.tolist()))
    words = {i: tok.decode([i]) for i in vocab}
    return {"tokens": M["tokens"], "layers": L, "top": [[words[i] for i in row] for row in top_ids], "top_p": top_p,
            "final_p": fin_p, "final": [words[int(i)] for i in fin.tolist()]}


def handle(msg: dict):
    c = msg.get("cmd")
    if c == "load":
        return load_gguf(msg["path"]) if msg.get("kind") == "gguf" else load_hf(msg["path"])
    if not M:
        raise RuntimeError("No model is open")
    if c == "weights":
        return gguf_weights(msg["name"], int(msg.get("expert") or 0)) if M["kind"] == "gguf" else hf_weights(msg["name"], int(msg.get("expert") or 0))
    if M["kind"] != "hf":
        raise RuntimeError("A GGUF file can only be shown as weights – the live view needs the original model")
    if c == "run":
        return hf_run(msg["text"])
    if c == "layer":
        return hf_layer(int(msg["layer"]))
    if c == "lens":
        return hf_lens()
    raise RuntimeError(f"Unknown command {c}")


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    out({"ready": True})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            out({"ok": True, "result": handle(json.loads(line))})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc(file=sys.stderr)
            out({"ok": False, "error": str(e) or e.__class__.__name__})


if __name__ == "__main__":
    main()
