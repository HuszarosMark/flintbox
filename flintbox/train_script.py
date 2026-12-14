"""Standalone LoRA / QLoRA fine-tuning script. Runs inside Flintbox's isolated training environment.

Usage: python train_script.py config.json
Prints JSON lines (also appended to <output_dir>/metrics.jsonl) so the UI can chart progress.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

CFG = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
OUT = Path(CFG["output_dir"])
OUT.mkdir(parents=True, exist_ok=True)
METRICS = OUT.parent / "metrics.jsonl"


def log(**kw):
    kw["t"] = round(time.time(), 1)
    line = json.dumps(kw, ensure_ascii=False)
    print(line, flush=True)
    with open(METRICS, "a", encoding="utf-8") as f:
        f.write(line + "\n")


log(event="start", phase="loading libraries")
import torch  # noqa: E402
from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training  # noqa: E402
from transformers import (AutoModelForCausalLM, AutoTokenizer, Trainer, TrainerCallback,  # noqa: E402
                          TrainingArguments)

BASE = CFG["base_model"]
CUDA = torch.cuda.is_available()
QUANT = bool(CFG.get("load_in_4bit", True)) and CUDA
BF16 = CUDA and torch.cuda.is_bf16_supported()
MAXLEN = int(CFG.get("max_seq_len", 2048))
log(event="env", cuda=CUDA, gpu=torch.cuda.get_device_name(0) if CUDA else None, quant_4bit=QUANT, bf16=BF16)

# ---------------------------------------------------------------- data
def load_records():
    recs = []
    if CFG.get("dataset_path"):
        with open(CFG["dataset_path"], encoding="utf-8") as f:
            recs += [json.loads(l) for l in f if l.strip()]
    if CFG.get("hf_dataset"):
        from datasets import load_dataset
        ds = load_dataset(CFG["hf_dataset"], split=CFG.get("hf_split") or "train")
        for r in ds:
            if "messages" in r:
                recs.append({"messages": r["messages"]})
            elif "conversations" in r:
                m = {"human": "user", "gpt": "assistant", "system": "system"}
                recs.append({"messages": [{"role": m.get(t["from"], t["from"]), "content": t["value"]} for t in r["conversations"]]})
            elif "instruction" in r and "output" in r:
                u = r["instruction"] + (("\n\n" + r["input"]) if r.get("input") else "")
                recs.append({"messages": [{"role": "user", "content": u}, {"role": "assistant", "content": r["output"]}]})
    lim = int(CFG.get("max_examples") or 0)
    return recs[:lim] if lim else recs


tok = AutoTokenizer.from_pretrained(BASE, trust_remote_code=bool(CFG.get("trust_remote_code")))
if tok.pad_token is None:
    tok.pad_token = tok.eos_token


def prep_messages(msgs):
    out = []
    for m in msgs:
        m = dict(m)
        if m.get("tool_calls"):
            tcs = []
            for tc in m["tool_calls"]:
                fn = dict(tc.get("function", tc))
                if isinstance(fn.get("arguments"), str):
                    try:
                        fn["arguments"] = json.loads(fn["arguments"])
                    except json.JSONDecodeError:
                        fn["arguments"] = {}
                tcs.append({"type": "function", "function": {"name": fn["name"], "arguments": fn["arguments"]}})
            m["tool_calls"] = tcs
        out.append(m)
    return out


def flatten(msgs):
    """Fallback for templates without tool support: Hermes-style text."""
    out = []
    for m in msgs:
        if m["role"] == "tool":
            out.append({"role": "user", "content": f"<tool_response>\n{m.get('content', '')}\n</tool_response>"})
        elif m.get("tool_calls"):
            calls = "\n".join("<tool_call>\n" + json.dumps({"name": t["function"]["name"], "arguments": t["function"]["arguments"]},
                                                            ensure_ascii=False) + "\n</tool_call>" for t in m["tool_calls"])
            out.append({"role": "assistant", "content": ((m.get("content") or "") + "\n" + calls).strip()})
        else:
            out.append({"role": m["role"], "content": m.get("content") or ""})
    # merge consecutive same-role messages (some templates require alternation)
    merged = []
    for m in out:
        if merged and merged[-1]["role"] == m["role"] and m["role"] != "system":
            merged[-1]["content"] += "\n\n" + m["content"]
        else:
            merged.append(m)
    return merged


def render(msgs, tools, gen=False):
    try:
        return tok.apply_chat_template(msgs, tools=tools or None, tokenize=False, add_generation_prompt=gen)
    except Exception:
        return tok.apply_chat_template(flatten(msgs), tokenize=False, add_generation_prompt=gen)


def encode(rec):
    msgs, tools = prep_messages(rec["messages"]), rec.get("tools")
    text = render(msgs, tools)
    ids = tok(text, add_special_tokens=False)["input_ids"][:MAXLEN]
    if not CFG.get("assistant_only_loss", True):
        return ids, list(ids)
    labels = [-100] * len(ids)
    for i, m in enumerate(msgs):
        if m["role"] != "assistant":
            continue
        start = len(tok(render(msgs[:i], tools, gen=True), add_special_tokens=False)["input_ids"])
        end = len(tok(render(msgs[:i + 1], tools), add_special_tokens=False)["input_ids"])
        for k in range(min(start, len(ids)), min(end, len(ids))):
            labels[k] = ids[k]
    if all(l == -100 for l in labels):
        labels = list(ids)
    return ids, labels


log(event="phase", phase="tokenizing")
records = load_records()
if not records:
    log(event="error", message="Dataset is empty")
    sys.exit(1)
data = []
for r in records:
    try:
        ids, labels = encode(r)
        if len(ids) > 4:
            data.append({"input_ids": ids, "labels": labels})
    except Exception as e:  # skip malformed examples
        log(event="warn", message=f"skipped example: {e}"[:300])
lens = [len(d["input_ids"]) for d in data]
log(event="data", examples=len(data), avg_tokens=round(sum(lens) / max(1, len(lens))), max_tokens=max(lens or [0]))


class DS(torch.utils.data.Dataset):
    def __len__(self):
        return len(data)

    def __getitem__(self, i):
        return data[i]


def collate(batch):
    n = max(len(b["input_ids"]) for b in batch)
    pad = tok.pad_token_id
    ids = torch.full((len(batch), n), pad, dtype=torch.long)
    lab = torch.full((len(batch), n), -100, dtype=torch.long)
    att = torch.zeros((len(batch), n), dtype=torch.long)
    for i, b in enumerate(batch):
        L = len(b["input_ids"])
        ids[i, :L] = torch.tensor(b["input_ids"])
        lab[i, :L] = torch.tensor(b["labels"])
        att[i, :L] = 1
    return {"input_ids": ids, "labels": lab, "attention_mask": att}


# ---------------------------------------------------------------- model
log(event="phase", phase="loading model")
kw = {"trust_remote_code": bool(CFG.get("trust_remote_code"))}
if QUANT:
    from transformers import BitsAndBytesConfig
    kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                   bnb_4bit_use_double_quant=True,
                                                   bnb_4bit_compute_dtype=torch.bfloat16 if BF16 else torch.float16)
    kw["device_map"] = {"": 0}
elif CUDA:
    kw["torch_dtype"] = torch.bfloat16 if BF16 else torch.float16
    kw["device_map"] = {"": 0}
model = AutoModelForCausalLM.from_pretrained(BASE, **kw)
model.config.use_cache = False
if QUANT:
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=bool(CFG.get("gradient_checkpointing", True)))
elif CFG.get("gradient_checkpointing", True) and CUDA:
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
targets = CFG.get("target_modules") or "all-linear"
lora = LoraConfig(r=int(CFG.get("lora_r", 16)), lora_alpha=int(CFG.get("lora_alpha", 32)),
                  lora_dropout=float(CFG.get("lora_dropout", 0.05)), bias="none", task_type="CAUSAL_LM",
                  target_modules=targets if isinstance(targets, list) or targets == "all-linear" else
                  [t.strip() for t in targets.split(",")])
model = get_peft_model(model, lora)
trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
total = sum(p.numel() for p in model.parameters())
log(event="model", trainable_params=trainable, total_params=total, pct=round(100 * trainable / total, 3))


class Reporter(TrainerCallback):
    def on_log(self, args, state, control, logs=None, **k):
        if logs and "loss" in logs:
            log(event="step", step=state.global_step, max_steps=state.max_steps, loss=round(logs["loss"], 4),
                lr=logs.get("learning_rate"), epoch=round(logs.get("epoch", 0), 3),
                vram_gb=round(torch.cuda.max_memory_allocated() / 2**30, 2) if CUDA else None)


import inspect  # noqa: E402
import math  # noqa: E402

BS, GA = int(CFG.get("batch_size", 1)), int(CFG.get("grad_accum", 8))
EST_STEPS = int(CFG.get("max_steps") or 0) or math.ceil(len(data) / (BS * GA)) * math.ceil(float(CFG.get("epochs", 2)))
targs = dict(
    output_dir=str(OUT / "checkpoints"), per_device_train_batch_size=BS, gradient_accumulation_steps=GA,
    num_train_epochs=float(CFG.get("epochs", 2)), max_steps=int(CFG.get("max_steps") or -1),
    learning_rate=float(CFG.get("learning_rate", 2e-4)), lr_scheduler_type="cosine",
    warmup_steps=max(1, int(0.05 * EST_STEPS)), logging_steps=1, save_strategy="no", report_to=[],
    bf16=BF16, fp16=CUDA and not BF16, optim="paged_adamw_8bit" if QUANT else "adamw_torch",
    remove_unused_columns=False, use_cpu=not CUDA, no_cuda=not CUDA, dataloader_pin_memory=CUDA,
    seed=int(CFG.get("seed", 42)),
)
accepted = set(inspect.signature(TrainingArguments.__init__).parameters)
args = TrainingArguments(**{k: v for k, v in targs.items() if k in accepted})
log(event="phase", phase="training")
Trainer(model=model, args=args, train_dataset=DS(), data_collator=collate, callbacks=[Reporter()]).train()
adapter = OUT / "adapter"
model.save_pretrained(adapter)
tok.save_pretrained(adapter)
log(event="saved", path=str(adapter))

# ---------------------------------------------------------------- quick test generation
if CFG.get("test_prompt"):
    model.eval()
    model.config.use_cache = True
    prompt = tok.apply_chat_template([{"role": "user", "content": CFG["test_prompt"]}], tokenize=False,
                                     add_generation_prompt=True)
    enc = tok(prompt, return_tensors="pt", add_special_tokens=False).to(model.device)
    with torch.no_grad():
        gen = model.generate(**enc, max_new_tokens=int(CFG.get("test_max_tokens", 200)), do_sample=False)
    log(event="sample", prompt=CFG["test_prompt"], output=tok.decode(gen[0][enc["input_ids"].shape[1]:],
                                                                     skip_special_tokens=True))

# ---------------------------------------------------------------- merge / GGUF
base_local = BASE if os.path.isdir(BASE) else None
if CFG.get("merge") or CFG.get("llama_cpp_dir"):
    if base_local is None:
        from huggingface_hub import snapshot_download
        base_local = snapshot_download(BASE)
if CFG.get("merge"):
    log(event="phase", phase="merging")
    del model
    if CUDA:
        torch.cuda.empty_cache()
    base = AutoModelForCausalLM.from_pretrained(base_local, torch_dtype=torch.float16, low_cpu_mem_usage=True,
                                                trust_remote_code=bool(CFG.get("trust_remote_code")))
    merged = PeftModel.from_pretrained(base, str(adapter)).merge_and_unload()
    merged.save_pretrained(OUT / "merged", safe_serialization=True)
    tok.save_pretrained(OUT / "merged")
    log(event="saved", path=str(OUT / "merged"))
if CFG.get("llama_cpp_dir"):
    conv = Path(CFG["llama_cpp_dir"]) / "convert_lora_to_gguf.py"
    if conv.exists():
        log(event="phase", phase="gguf export")
        r = subprocess.run([sys.executable, str(conv), str(adapter), "--base", base_local,
                            "--outfile", str(OUT / "adapter-lora.gguf")], capture_output=True, text=True)
        print(r.stdout[-2000:], r.stderr[-2000:], flush=True)
        log(event="saved" if r.returncode == 0 else "warn",
            path=str(OUT / "adapter-lora.gguf") if r.returncode == 0 else None,
            message=None if r.returncode == 0 else "GGUF conversion failed (needs llama.cpp's gguf package: pip install gguf)")
    else:
        log(event="warn", message=f"{conv} not found")
log(event="done")
