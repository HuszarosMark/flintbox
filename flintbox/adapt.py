"""Flintbox Model Builder – adapting an existing model: the methods, their settings, the memory estimate, the model
search filters and the training assistant (Flintbox's own model with fixed instructions).

Methods (train_script.py runs them):
  qlora      LoRA adapters on a 4-bit (NF4) base model – the least VRAM per model size
  lora       LoRA adapters on a 16-bit base model
  dora       weight-decomposed LoRA (magnitude + direction), often better than LoRA at the same rank
  full       every weight learns (small models)
  continued  continued pretraining: LoRA on clean running text (domain knowledge, vocabulary)
  dpo        Direct Preference Optimization on chosen / rejected answers; the reference is the base model itself
             (the adapter switched off), so no second copy of the model is needed
  orpo       Odds-Ratio Preference Optimization: learns the chosen answers and prefers them in one loss, no reference
The training data is always a folder made by Flintbox Data Prep (or a dataset kept from Flintbox LoRA).
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import dataprep, train

METHODS = [
    {"id": "qlora", "label": "QLoRA", "top": True, "data": "chat", "adapter": True, "bits": 4, "lr": 2e-4,
     "desc": "LoRA on a 4-bit base model: the largest model your GPU can adapt. The usual choice."},
    {"id": "lora", "label": "LoRA", "data": "chat", "adapter": True, "bits": 16, "lr": 2e-4,
     "desc": "Low-rank adapters on the 16-bit model – slightly more precise than QLoRA, needs about 3x the memory."},
    {"id": "dora", "label": "DoRA", "data": "chat", "adapter": True, "bits": 16, "lr": 2e-4,
     "desc": "Weight-decomposed LoRA: learns the size and the direction of each weight apart. Often better at the same rank, a bit slower."},
    {"id": "full", "label": "Full fine-tuning", "data": "chat", "adapter": False, "bits": 16, "lr": 2e-5,
     "desc": "Every weight learns. The most capacity, for small models (up to ~1.5B on 8 GB)."},
    {"id": "continued", "label": "Continued pretraining", "data": "text", "adapter": True, "bits": 4, "lr": 1e-4,
     "desc": "The model reads your clean domain text (LoRA on raw text): facts, names and vocabulary of a field."},
    {"id": "dpo", "label": "DPO", "data": "preference", "adapter": True, "bits": 4, "lr": 2e-5,
     "desc": "Preference tuning: makes the grounded answers more likely than the worse ones. Run it after a chat fine-tuning."},
    {"id": "orpo", "label": "ORPO", "data": "preference", "adapter": True, "bits": 4, "lr": 2e-5,
     "desc": "Learns the chosen answers and the preference in one pass – no separate fine-tuning step, no reference model."},
]
BY_ID = {m["id"]: m for m in METHODS}
# which Data Prep training type a method needs (dataprep.SUITS lists what each folder can train)
DATA_TYPE = {"qlora": "qlora", "lora": "lora", "dora": "dora", "full": "full", "continued": "continued", "dpo": "dpo", "orpo": "dpo"}

FAMILIES = {"qwen": "Qwen", "llama": "Llama", "gemma": "Gemma", "phi": "Phi", "mistral": "Mistral", "smollm": "SmolLM",
            "granite": "Granite", "olmo": "OLMo", "deepseek": "DeepSeek", "exaone": "EXAONE", "lfm": "LFM"}
LICENSES = ["apache-2.0", "mit", "llama3.1", "llama3.2", "llama3.3", "gemma", "other"]


def defaults(method: str = "qlora") -> dict:
    m = BY_ID.get(method) or BY_ID["qlora"]
    return {"name": "flintbox-model", "method": m["id"], "base_model": "", "data_dir": "", "dataset": "",
            "epochs": 2, "max_steps": 0, "learning_rate": m["lr"], "lora_r": 16, "lora_alpha": 32, "lora_dropout": 0.05,
            "use_rslora": False, "load_in_4bit": m["bits"] == 4, "max_seq_len": 2048 if m["data"] != "text" else 1024,
            "batch_size": 1, "grad_accum": 8, "assistant_only_loss": True, "beta": 0.1, "orpo_lambda": 0.1, "liger": False,
            "gguf_quant": "Q4_K_M", "output_root": "", "keep_merged": False, "trust_remote_code": False, "test_prompt": ""}


def params_of(model_id: str, known: float | None = None) -> float | None:
    """Billions of parameters, from the hub's count or the name (Qwen3-1.7B, SmolLM2-360M)."""
    if known:
        return float(known)
    m = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*([bBmM])(?![a-zA-Z])", str(model_id))
    return float(m.group(1)) / (1000 if m.group(2).lower() == "m" else 1) if m else None


def vram_gb(method: str, params_b: float, load_in_4bit: bool | None = None, seq: int = 2048, liger: bool = False) -> float:
    """Rough peak VRAM of one training run (GB): weights + optimizer + activations (gradient checkpointing on) + the
    CUDA context. Calibrated on an RTX 3060 Laptop (6 GB): QLoRA, sequence 1024, batch 2 – Qwen3-0.6B 2.6 GB,
    Qwen3-4B 5.7 GB; the Liger kernels saved ~16 %. The same formula is in static/training.js."""
    m = BY_ID.get(method) or BY_ID["qlora"]
    four = m["bits"] == 4 if load_in_4bit is None else bool(load_in_4bit)
    act = 0.6 + 0.5 * seq / 1024 * max(0.5, params_b ** 0.5)
    if method == "full":
        w = params_b * 6.2  # bf16 weights + bf16 grads + 8-bit Adam (+ fp32 master copies of small tensors)
    else:
        w = params_b * (0.75 if four else 2.05) + 0.25  # 4-bit: the embedding and the norms stay 16-bit
    if method in ("dpo", "orpo"):
        # chosen and rejected answers go through the model together, and their vocabulary-sized logits are kept for
        # the preference loss (measured: Qwen3-0.6B, sequence 1024, batch 2 -> 4.3 GB peak)
        act = act * 2 + 1.4 * seq / 1024
    if method == "continued":
        # every block is a full sequence and every token is learned: the scores over the vocabulary for all of them
        # (measured: Qwen3-0.6B QLoRA, sequence 1024, batch 2 -> 4.9 GB peak; chat examples are mostly much shorter)
        act += 2.8 * seq / 1024
    if liger:
        act *= 0.6  # fused cross-entropy and SwiGLU keep far fewer activations
    return round(w + act + 0.7 + 1e-9, 1)  # (the tiny offset rounds a tie up, as Math.round does in the JS copy)


def validate(cfg: dict) -> dict:
    """The run's settings for train.start_train, or RuntimeError with what is missing."""
    method = cfg.get("method") or "qlora"
    if method not in BY_ID:
        raise RuntimeError(f"Unknown method: {method}")
    m = BY_ID[method]
    out = {**defaults(method), **{k: v for k, v in cfg.items() if v is not None}}
    out["base_model"] = str(out.get("base_model") or "").strip()
    if not out["base_model"]:
        raise RuntimeError("Choose the base model")
    out["name"] = (str(out.get("name") or "").strip() or "flintbox-model")[:80]
    for k, lo, hi in (("epochs", 0.1, 50), ("learning_rate", 1e-7, 1e-2), ("lora_r", 1, 1024), ("lora_alpha", 1, 4096),
                      ("max_seq_len", 64, 131072), ("batch_size", 1, 512), ("grad_accum", 1, 1024), ("beta", 0.001, 10),
                      ("orpo_lambda", 0.0, 10), ("lora_dropout", 0.0, 0.9), ("max_steps", 0, 10_000_000)):
        try:
            v = float(out[k])
        except (TypeError, ValueError):
            raise RuntimeError(f"Not a number: {k}") from None
        if not lo <= v <= hi:
            raise RuntimeError(f"{k} must be between {lo:g} and {hi:g}")
        out[k] = int(v) if k in ("lora_r", "lora_alpha", "max_seq_len", "batch_size", "grad_accum", "max_steps") else v
    out["load_in_4bit"] = False if method == "full" else (True if method == "qlora" else bool(out.get("load_in_4bit")))
    out["use_rslora"] = bool(out.get("use_rslora")) and m["adapter"]
    out["liger"] = bool(out.get("liger"))
    out["use_dora"] = method == "dora"
    data_dir, ds = str(out.get("data_dir") or "").strip(), str(out.get("dataset") or "").strip()
    out["data_dir"], out["dataset"] = data_dir, ds
    if data_dir:
        info = dataprep.inspect(data_dir, DATA_TYPE[method])
        out["data_format"] = info["format"]
        if not out.get("test_prompt"):
            out["test_prompt"] = first_prompt(Path(data_dir), info, m["data"])
    elif ds:
        if m["data"] != "chat":
            raise RuntimeError(f"{m['label']} needs a Data Prep folder with {dataprep.FORMATS[m['data']]}")
        if not (train.DATASETS / f"{ds}.jsonl").exists():
            raise RuntimeError("The chosen dataset does not exist")
    else:
        raise RuntimeError("Choose the training data: a folder prepared in Flintbox Data Prep")
    out["test_prompt"] = str(out.get("test_prompt") or "")[:500]
    out["gguf_quant"] = str(out.get("gguf_quant") or "Q4_K_M").upper()
    out["base_label"] = out["base_model"]
    return out


def first_prompt(d: Path, info: dict, kind: str) -> str:
    """A question for the test answer at the end: the first one of the evaluation part (else of the training part)."""
    files = info.get("files") or {}
    try:
        if kind == "text":
            rel = (files.get("text") or [None])[0]
            if rel:
                with (d / rel).open(encoding="utf-8") as f:
                    return json.loads(f.readline())["text"][:200]
            return ""
        sec = files.get("preference" if kind == "preference" else "chat") or {}
        for part in ("eval", "train"):
            p = d / sec.get(part, "")
            if sec.get(part) and p.is_file() and p.stat().st_size:
                r = json.loads(p.open(encoding="utf-8").readline())
                msgs = r.get("prompt") if kind == "preference" else r.get("messages")
                return next((x["content"] for x in reversed(msgs or []) if x.get("role") == "user"), "")
    except Exception:  # noqa: BLE001
        pass
    return ""


def start(cfg: dict) -> train.Job:
    return train.start_train(validate(cfg))


# ------------------------------------------------------------------ model search
def _since(months: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=int(30.44 * months))).strftime("%Y-%m-%d")


def is_chat(m: dict) -> bool:
    return bool(re.search(r"instruct|-it\b|-it-|chat|thinking", m["id"], re.I)) or "conversational" in (m.get("tags") or [])


# quantized or exported copies cannot be trained (they are made from the original weights)
QUANTIZED = re.compile(r"gguf|awq|gptq|bnb|4bit|8bit|fp8|fp4|int4|int8|mlx|exl2|onnx|mlc|executorch|litert|openvino|coreml|"
                       r"tflite|nvfp4|mxfp4|w4a16|w8a8|q4f16|-q[2-8]\b|internal-testing|tiny-random|/tiny-", re.I)


def family_of(m: dict) -> str:
    text = (m["id"] + " " + " ".join(m.get("tags") or [])).lower()
    return next((k for k in FAMILIES if k in text), "")


async def search(q: str = "", sort: str = "downloads", pmin: float = 0, pmax: float = 0, since_months: int = 0,
                 family: str = "", license: str = "", chat: bool = True, limit: int = 60) -> list[dict]:
    """Trainable base models (full-precision safetensors repos) with filters: size, release date, family, licence."""
    from . import hub
    rows = await hub.search(q or (FAMILIES.get(family, "") if family else ""), sort, "text-generation", pmin, pmax,
                            "safetensors", "", 0, "", 200, license=license)
    since = _since(since_months) if since_months else ""
    out = []
    for m in rows:
        if QUANTIZED.search(m["id"]) or (chat and not is_chat(m)):
            continue
        if since and (m.get("created") or "")[:10] < since:
            continue
        fam = family_of(m)
        if family and fam != family:
            continue
        out.append({**m, "family": fam, "released": (m.get("created") or "")[:10], "chat": is_chat(m)})
    return out[:limit]


# ------------------------------------------------------------------ the training assistant
ASSIST_SYSTEM = """You are the training assistant of Flintbox Model Builder, a program that adapts open-weight language models on a home PC
(LoRA / QLoRA / DoRA / full fine-tuning / continued pretraining / DPO / ORPO) and exports them as GGUF for llama.cpp and Ollama.
Help the user choose the method, the base model and the settings that fit their goal, data and GPU. Be concrete and honest
about limits. Answer in the user's language, in under 220 words.

Rules you always follow:
- Use the numbers in the CONTEXT JSON (GPU memory, the program's VRAM estimates, the data folder's counts); do not invent
  other figures. If the estimate is above the GPU memory, say so and propose a smaller model, QLoRA, a shorter sequence
  or fewer LoRA layers.
- QLoRA is the default for models above ~1.5B on 6-12 GB. Full fine-tuning only for small models. DPO and ORPO need a
  folder with preference pairs; DPO works best after a chat fine-tuning, ORPO does both at once.
- Rules of thumb: LoRA rank 8-32 (alpha = 2 x rank), learning rate 1e-4 to 2e-4 for LoRA, about 2e-5 for full and for
  DPO; 1-3 epochs; with fewer than ~300 examples prefer 3 epochs and a small rank; more epochs on small data overfit.
- Only suggest base models from the CONTEXT search results or ones the user named.
- The training data comes from Flintbox Data Prep; you cannot change it here.

When you propose settings, add ONE fenced block exactly like this, with only the fields you change:
```flintbox-adapt
{"method": "qlora", "base_model": "Qwen/Qwen3-4B-Instruct-2507", "lora_r": 16, "epochs": 2}
```
Allowed fields: method, base_model, epochs, learning_rate, lora_r, lora_alpha, use_rslora, max_seq_len, batch_size,
grad_accum, max_steps, beta, orpo_lambda, gguf_quant."""


async def assist(messages: list[dict], form: dict, models: list[dict] | None = None) -> str:
    from .config import get_provider, load
    from .llm import LLM
    cfg = load()
    llm = LLM(get_provider(cfg, cfg["active"]["provider"]), cfg["active"]["model"], timeout=300)
    gpu = await asyncio.to_thread(train.gpu_info)
    ctx: dict = {"form": {k: form.get(k) for k in defaults() if k in form}, "gpu": gpu, "methods": [m["id"] for m in METHODS]}
    p = params_of(form.get("base_model", ""), form.get("params_b"))
    if p:
        ctx["vram_estimate_gb"] = {m["id"]: vram_gb(m["id"], p, None, int(form.get("max_seq_len") or 2048)) for m in METHODS}
        ctx["base_params_b"] = p
    if form.get("data_dir"):
        try:
            s = dataprep.inspect(form["data_dir"])
            ctx["data"] = {k: s[k] for k in ("format", "suits", "counts", "docs", "tokens_est")}
        except Exception as e:  # noqa: BLE001
            ctx["data"] = {"error": str(e)}
    if models:
        ctx["search_results"] = [{k: x.get(k) for k in ("id", "params_b", "released", "family")} for x in models[:25]]
    msgs = [{"role": "system", "content": ASSIST_SYSTEM + "\n\nCONTEXT:\n" + json.dumps(ctx, ensure_ascii=False)[:12000]}]
    msgs += [{"role": x["role"], "content": str(x["content"])[:6000]} for x in messages[-12:] if x.get("role") in ("user", "assistant")]
    r = await llm.complete(msgs, temperature=0.3, max_tokens=3000, extra={"chat_template_kwargs": {"enable_thinking": False}})
    return re.sub(r"(?s)<think>.*?</think>", "", r["content"] or "").strip()
