"""Adapting a model (Flintbox Model Builder). Runs inside Flintbox's training environment (Windows or WSL).

Methods (cfg "method"): qlora, lora, dora (LoRA adapters; DoRA = weight-decomposed), full (every weight), continued
(LoRA on clean running text), dpo, orpo (preference pairs; DPO's reference is the base model with the adapter off).
Data: a Flintbox Data Prep folder (cfg "data_dir": chat/, text/ or preference/ with train and eval parts), a JSONL
dataset (cfg "dataset_path") or a Hugging Face dataset (cfg "hf_dataset").

A checkpoint (adapter or weights, optimizer, schedule) is saved every `save_minutes` (default 20, 0 = never) into
<output_dir>/checkpoints; with cfg "resume" the run continues from the newest one. A finished run removes them.

Usage: python train_script.py config.json
Prints JSON lines (also appended to <output_dir>/metrics.jsonl) so the UI can chart progress.
"""
import json
import os
os.environ.setdefault("USE_HUB_KERNELS", "NO")  # no Triton on Windows – see train._child_env
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # model output may hold any character (Windows: cp1252)
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
CFG = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
OUT = Path(CFG["output_dir"])
OUT.mkdir(parents=True, exist_ok=True)
METRICS = Path(CFG.get("metrics_path") or OUT.parent / "metrics.jsonl")  # job folder; OUT may be a user-chosen folder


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
METHOD = CFG.get("method") or ("qlora" if CFG.get("load_in_4bit", True) else "lora")
FULL, PREF, TEXT = METHOD == "full", METHOD in ("dpo", "orpo"), METHOD == "continued"
QUANT = bool(CFG.get("load_in_4bit", True)) and CUDA and not FULL
BF16 = CUDA and torch.cuda.is_bf16_supported()
MAXLEN = int(CFG.get("max_seq_len", 2048))
log(event="env", cuda=CUDA, gpu=torch.cuda.get_device_name(0) if CUDA else None, quant_4bit=QUANT, bf16=BF16, method=METHOD,
    platform=sys.platform)

# ---------------------------------------------------------------- data
DATA_DIR = Path(CFG["data_dir"]) if CFG.get("data_dir") else None
MANIFEST = json.loads((DATA_DIR / "flintbox-data.json").read_text(encoding="utf-8")) if DATA_DIR else {}


def jsonl(path):
    out = []
    if path and Path(path).is_file():
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    return out


def prep_part(kind: str, part: str):
    """A part (train / eval) of a Data Prep folder: chat, preference, or every text file."""
    files = MANIFEST.get("files") or {}
    if kind == "text":
        return [r for rel in files.get("text") or [] for r in jsonl(DATA_DIR / rel)] if part == "train" else []
    rel = (files.get(kind) or {}).get(part)
    return jsonl(DATA_DIR / rel) if rel else []


def load_records():
    if DATA_DIR:
        recs = prep_part("chat", "train")
        lim = int(CFG.get("max_examples") or 0)
        return recs[:lim] if lim else recs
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


def stop_ids(model, tok):
    """The tokens that end an answer: the model's own list and the end of a chat turn. Qwen 3.5 names only <|endoftext|> in its
    settings; after its answer it then went on with made-up questions and answers."""
    own = model.generation_config.eos_token_id
    ids = {*(own if isinstance(own, (list, tuple)) else [own]), tok.eos_token_id, tok.get_vocab().get("<|im_end|>")}
    return sorted(i for i in ids if i is not None)


tok = AutoTokenizer.from_pretrained(BASE, trust_remote_code=bool(CFG.get("trust_remote_code")))
if tok.pad_token is None:
    tok.pad_token = tok.eos_token
# a base (not instruct) model may have no chat template: teach it ChatML, the most widely understood one; the template
# is saved with the adapter and the merged model, so the GGUF and Ollama use the same one
CHATML = ("{% for m in messages %}<|im_start|>{{ m['role'] }}\n{{ m['content'] }}<|im_end|>\n{% endfor %}"
          "{% if add_generation_prompt %}<|im_start|>assistant\n{% endif %}")
if not getattr(tok, "chat_template", None) and not TEXT:
    tok.chat_template = CHATML
    log(event="warn", message="The base model has no chat template – using ChatML (<|im_start|> … <|im_end|>)")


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


def encode_pref(rec):
    """One preference pair: the prompt is masked, chosen and rejected answers are learned / compared."""
    prompt = prep_messages(rec["prompt"])
    p_ids = tok(render(prompt, None, gen=True), add_special_tokens=False)["input_ids"]
    out = {}
    for side in ("chosen", "rejected"):
        ids = tok(render(prompt + prep_messages(rec[side]), None), add_special_tokens=False)["input_ids"][:MAXLEN]
        labels = [-100] * min(len(p_ids), len(ids)) + ids[len(p_ids):]
        out[side] = (ids, labels)
    return out


def text_blocks(docs, budget_tokens=0):
    """Continued pretraining: the documents one after the other (with an end-of-text token), cut into blocks."""
    eos = tok.eos_token_id
    buf, blocks = [], []
    for d in docs:
        buf += tok(d["text"], add_special_tokens=False)["input_ids"] + ([eos] if eos is not None else [])
        while len(buf) >= MAXLEN:
            blocks.append(buf[:MAXLEN])
            buf = buf[MAXLEN:]
        if budget_tokens and len(blocks) * MAXLEN >= budget_tokens:
            break
    if len(buf) > 32:
        blocks.append(buf)
    return [{"input_ids": b, "labels": list(b)} for b in blocks]


def build(records, kind):
    data = []
    for r in records:
        try:
            if kind == "preference":
                e = encode_pref(r)
                if len(e["chosen"][0]) > 4 and len(e["rejected"][0]) > 4:
                    data.append({"c_ids": e["chosen"][0], "c_lab": e["chosen"][1], "r_ids": e["rejected"][0], "r_lab": e["rejected"][1]})
            else:
                ids, labels = encode(r)
                if len(ids) > 4:
                    data.append({"input_ids": ids, "labels": labels})
        except Exception as e:  # skip malformed examples
            log(event="warn", message=f"skipped example: {e}"[:300])
    return data


log(event="phase", phase="tokenizing")
eval_data = []
if TEXT:
    if not DATA_DIR:
        log(event="error", message="Continued pretraining needs a Data Prep folder with text")
        sys.exit(1)
    docs = prep_part("text", "train")
    n_ev = max(0, min(len(docs) // 20, 50))  # every 20th document (at most 50) is kept apart for the evaluation
    ev_docs, tr_docs = docs[:n_ev], docs[n_ev:]
    data = text_blocks(tr_docs, int(CFG.get("max_tokens") or 0))
    eval_data = text_blocks(ev_docs)[:200]
elif PREF:
    if not DATA_DIR:
        log(event="error", message=f"{METHOD.upper()} needs a Data Prep folder with preference pairs")
        sys.exit(1)
    data, eval_data = build(prep_part("preference", "train"), "preference"), build(prep_part("preference", "eval")[:200], "preference")
else:
    records = load_records()
    if not records:
        log(event="error", message="Dataset is empty")
        sys.exit(1)
    data = build(records, "chat")
    eval_data = build(prep_part("chat", "eval")[:300], "chat") if DATA_DIR else []
if not data:
    log(event="error", message="No usable training example after tokenizing")
    sys.exit(1)
lens = [len(d.get("input_ids") or d["c_ids"]) for d in data]
log(event="data", examples=len(data), avg_tokens=round(sum(lens) / max(1, len(lens))), max_tokens=max(lens or [0]),
    eval_examples=len(eval_data), kind="preference" if PREF else "text" if TEXT else "chat")


class DS(torch.utils.data.Dataset):
    def __init__(self, rows=None):
        self.rows = data if rows is None else rows

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        return self.rows[i]


def collate(batch):
    if "c_ids" in batch[0]:  # preference pairs: the chosen answers first, then the rejected ones
        batch = [{"input_ids": b["c_ids"], "labels": b["c_lab"]} for b in batch] + \
                [{"input_ids": b["r_ids"], "labels": b["r_lab"]} for b in batch]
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
if not FULL:
    targets = CFG.get("target_modules") or "all-linear"
    lora = LoraConfig(r=int(CFG.get("lora_r", 16)), lora_alpha=int(CFG.get("lora_alpha", 32)),
                      lora_dropout=float(CFG.get("lora_dropout", 0.05)), bias="none", task_type="CAUSAL_LM",
                      use_dora=METHOD == "dora", use_rslora=bool(CFG.get("use_rslora")),
                      target_modules=targets if isinstance(targets, list) or targets == "all-linear" else
                      [t.strip() for t in targets.split(",")])
    model = get_peft_model(model, lora)
trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
total = sum(p.numel() for p in model.parameters())
log(event="model", trainable_params=trainable, total_params=total, pct=round(100 * trainable / total, 3))


PSTATS: dict = {}  # preference statistics of the last step (reward accuracy and margin)


class Reporter(TrainerCallback):
    def on_log(self, args, state, control, logs=None, **k):
        if logs and "loss" in logs:
            log(event="step", step=state.global_step, max_steps=state.max_steps, loss=round(logs["loss"], 4),
                lr=logs.get("learning_rate"), epoch=round(logs.get("epoch", 0), 3),
                vram_gb=round(torch.cuda.max_memory_allocated() / 2**30, 2) if CUDA else None,
                **{k2: round(v, 4) for k2, v in PSTATS.items()})


SAVE_SECS = float(CFG.get("save_minutes", 20)) * 60
FINISH = Path(CFG["finish_file"]) if CFG.get("finish_file") else None  # its existence asks to save and end (machine_agent)


class Saver(TrainerCallback):
    """A checkpoint every SAVE_SECS of training, so a stopped run (or a lost rented GPU) continues from there."""
    def __init__(self):
        self.last = time.time()

    def on_step_end(self, args, state, control, **k):
        if SAVE_SECS > 0 and time.time() - self.last >= SAVE_SECS:
            control.should_save = True
        if FINISH and FINISH.exists():  # stopped on a rented machine: keep what was trained, then end
            control.should_save = control.should_training_stop = True
        return control

    def on_save(self, args, state, control, **k):
        self.last = time.time()
        log(event="checkpoint", step=state.global_step, max_steps=state.max_steps)


def newest_checkpoint():
    """The checkpoint with the highest step that was written completely (the trainer state comes last)."""
    found = [(int(p.name.split("-")[-1]), p) for p in (OUT / "checkpoints").glob("checkpoint-*")
             if p.name.split("-")[-1].isdigit() and (p / "trainer_state.json").exists()]
    return max(found)[1] if found else None


def seq_logps(m, ids, att, lab):
    """Sum of the log-probabilities of the labelled tokens of every sequence, and their number. Row by row, so the
    vocabulary-sized logits of a long batch are never all in memory at once."""
    logits = m(input_ids=ids, attention_mask=att).logits
    tot, cnt = [], []
    for b in range(ids.shape[0]):
        tg = lab[b, 1:]
        mask = tg != -100
        n = int(mask.sum())
        cnt.append(mask.sum().clamp(min=1).float())
        if not n:
            tot.append(logits.new_zeros((), dtype=torch.float32))
            continue
        # only the answer's positions count: a float copy of just those rows, in chunks (the vocabulary is huge)
        pos = mask.nonzero(as_tuple=True)[0]
        parts = []
        for k in range(0, len(pos), 256):
            ix = pos[k:k + 256]
            lg = logits[b, ix].float()
            parts.append((lg.gather(-1, tg[ix].unsqueeze(-1)).squeeze(-1) - torch.logsumexp(lg, -1)).sum())
        tot.append(torch.stack(parts).sum())
    return torch.stack(tot), torch.stack(cnt)


class PrefTrainer(Trainer):
    """DPO (reference = the same model with the adapter switched off) and ORPO (no reference) on preference pairs."""

    def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None):
        import torch.nn.functional as F
        ids, att, lab = inputs["input_ids"], inputs["attention_mask"], inputs["labels"]
        B = ids.shape[0] // 2
        pol, n = seq_logps(model, ids, att, lab)
        if METHOD == "dpo":
            with torch.no_grad(), model.disable_adapter():
                ref, _ = seq_logps(model, ids, att, lab)
            margin = float(CFG.get("beta", 0.1)) * ((pol[:B] - ref[:B]) - (pol[B:] - ref[B:]))
            loss = -F.logsigmoid(margin).mean()
        else:
            avg = pol / n  # mean log-probability per token

            def log_odds(x):
                return x - torch.log1p(-torch.exp(x).clamp(max=1 - 1e-6))
            margin = log_odds(avg[:B]) - log_odds(avg[B:])
            loss = -avg[:B].mean() + float(CFG.get("orpo_lambda", 0.1)) * -F.logsigmoid(margin).mean()
        PSTATS.update(reward_acc=float((margin > 0).float().mean()), margin=float(margin.mean()))
        return (loss, {"loss": loss}) if return_outputs else loss


import importlib.util  # noqa: E402
import inspect  # noqa: E402
import math  # noqa: E402


def fitting_batch(bs: int, ga: int, fits) -> tuple[int, int]:
    """The batch that `fits`, halved as often as it needs, with more accumulation: a step still learns from as many examples.
    (0, 0): not even one example fits."""
    want = bs * ga
    while not fits(bs):
        if bs == 1:
            return 0, 0
        bs //= 2
    return bs, math.ceil(want / bs)


def longest_fit(bs: int) -> bool:
    """One pass forward and back with the longest examples together. Without it a run could end hours later, when they meet."""
    rows = sorted(data, key=lambda d: len(d.get("input_ids") or d["c_ids"]) + len(d.get("r_ids") or []))[-bs:]
    optimizer = (2 if _bnb else 8) * trainable  # its two values for every weight that learns come on top later
    try:
        torch.cuda.reset_peak_memory_stats()
        with torch.random.fork_rng(devices=[0]), torch.autocast("cuda", dtype=torch.bfloat16 if BF16 else torch.float16):
            b = {k: v.to(model.device) for k, v in collate(rows).items()}
            loss = PrefTrainer.compute_loss(None, model, b) if PREF else model(**b).loss
            loss.backward()
        # Windows does not say that the card is full: it moves memory to the slow main memory
        return torch.cuda.max_memory_allocated() + optimizer < torch.cuda.get_device_properties(0).total_memory
    except torch.OutOfMemoryError:
        return False
    finally:
        b = loss = None
        model.zero_grad(set_to_none=True)
        torch.cuda.empty_cache()


_bnb = CUDA and importlib.util.find_spec("bitsandbytes") is not None
BS, GA = int(CFG.get("batch_size", 1)), int(CFG.get("grad_accum", 8))
if CUDA:
    model.train()
    asked, (BS, GA) = BS, fitting_batch(BS, GA, longest_fit)
    if not BS:
        log(event="error", message=f"The longest example ({max(lens)} tokens) does not fit on the graphics card with this model. "
                                   "Lower the longest example (tokens), or choose a smaller model.")
        sys.exit(1)
    if BS != asked:
        log(event="phase", phase=f"the longest examples do not fit {asked} at a time: {BS} at a time, {GA} times per step")
OPTIM = "paged_adamw_8bit" if QUANT else "adamw_8bit" if FULL and _bnb else "adamw_torch"
# Liger kernels (fused RMSNorm, SwiGLU, RoPE, cross-entropy): less memory, a little faster – Linux (WSL) environments
# (Triton compiles a small C helper on first use: without a C compiler the kernels would crash the run)
import shutil  # noqa: E402
LIGER = (CUDA and CFG.get("liger", False) and importlib.util.find_spec("liger_kernel") is not None
         and (sys.platform != "linux" or bool(os.environ.get("CC") or shutil.which("gcc") or shutil.which("cc"))))
EST_STEPS = int(CFG.get("max_steps") or 0) or math.ceil(len(data) / (BS * GA)) * math.ceil(float(CFG.get("epochs", 2)))
targs = dict(
    output_dir=str(OUT / "checkpoints"), per_device_train_batch_size=BS, gradient_accumulation_steps=GA,
    num_train_epochs=float(CFG.get("epochs", 2)), max_steps=int(CFG.get("max_steps") or -1),
    learning_rate=float(CFG.get("learning_rate", 2e-4)), lr_scheduler_type="cosine",
    warmup_steps=max(1, int(0.05 * EST_STEPS)), logging_steps=1, save_strategy="no", report_to=[],
    save_total_limit=1,  # Saver asks for checkpoints; only the newest stays
    bf16=BF16, fp16=CUDA and not BF16, optim=OPTIM,
    remove_unused_columns=False, use_cpu=not CUDA, no_cuda=not CUDA, dataloader_pin_memory=CUDA,
    seed=int(CFG.get("seed", 42)), prediction_loss_only=True, per_device_eval_batch_size=BS,
    use_liger_kernel=LIGER,
)
accepted = set(inspect.signature(TrainingArguments.__init__).parameters)
args = TrainingArguments(**{k: v for k, v in targs.items() if k in accepted})
log(event="phase", phase="training", liger=LIGER, optim=OPTIM)
trainer = (PrefTrainer if PREF else Trainer)(model=model, args=args, train_dataset=DS(), data_collator=collate,
                                             callbacks=[Reporter(), Saver()])
RESUME = newest_checkpoint() if CFG.get("resume") else None
if CFG.get("resume") and RESUME is None:
    log(event="phase", phase="no checkpoint found: starting from the beginning")
if eval_data and RESUME is None:  # before and after: how much the run improved on examples it never saw
    log(event="phase", phase="evaluating (before)")
    before = trainer.evaluate(eval_dataset=DS(eval_data)).get("eval_loss")
    log(event="eval", when="before", loss=round(before, 4) if before is not None else None, **dict(PSTATS))
if RESUME is not None:
    log(event="phase", phase=f"continuing from step {RESUME.name.split('-')[-1]}", resumed=str(RESUME))
    trainer.train(resume_from_checkpoint=str(RESUME))
else:
    trainer.train()
if FINISH and FINISH.exists() and trainer.state.global_step < trainer.state.max_steps:
    log(event="phase", phase=f"stopped, saved at step {trainer.state.global_step}")
    sys.exit(75)  # the checkpoint stays: the run can continue from it
if eval_data:
    log(event="phase", phase="evaluating (after)")
    after = trainer.evaluate(eval_dataset=DS(eval_data)).get("eval_loss")
    log(event="eval", when="after", loss=round(after, 4) if after is not None else None, **dict(PSTATS))
if FULL:
    adapter = None
    model.config.use_cache = True
    model.save_pretrained(OUT / "merged", safe_serialization=True)
    tok.save_pretrained(OUT / "merged")
    log(event="saved", path=str(OUT / "merged"))
else:
    adapter = OUT / "adapter"
    model.save_pretrained(adapter)
    tok.save_pretrained(adapter)
    log(event="saved", path=str(adapter))
# from here on the training itself is complete, whatever happens to the test answer and the merge (see rented.py)
(OUT / "trained.json").write_text(json.dumps({"step": int(trainer.state.global_step), "merged": FULL}), encoding="utf-8")
shutil.rmtree(OUT / "checkpoints", ignore_errors=True)  # the result is saved: a finished run needs no checkpoints

# ---------------------------------------------------------------- quick test generation
if CFG.get("test_prompt"):
    model.eval()
    model.config.use_cache = True
    prompt = CFG["test_prompt"] if TEXT or not tok.chat_template else tok.apply_chat_template(
        [{"role": "user", "content": CFG["test_prompt"]}], tokenize=False, add_generation_prompt=True)
    enc = tok(prompt, return_tensors="pt", add_special_tokens=False).to(model.device)
    with torch.no_grad():
        gen = model.generate(**enc, max_new_tokens=int(CFG.get("test_max_tokens", 200)), do_sample=False,
                             eos_token_id=stop_ids(model, tok) or None)
    log(event="sample", prompt=CFG["test_prompt"], output=tok.decode(gen[0][enc["input_ids"].shape[1]:],
                                                                     skip_special_tokens=True))

# ---------------------------------------------------------------- merge / GGUF
base_local = BASE if os.path.isdir(BASE) else None
if CFG.get("merge") and adapter is not None:  # Flintbox turns the merged weights into a standalone GGUF (train.export_gguf)
    if base_local is None:
        from huggingface_hub import snapshot_download
        base_local = snapshot_download(BASE)
    log(event="phase", phase="merging")
    del model
    if CUDA:
        torch.cuda.empty_cache()
    base = AutoModelForCausalLM.from_pretrained(base_local, torch_dtype=torch.float16, low_cpu_mem_usage=True,
                                                trust_remote_code=bool(CFG.get("trust_remote_code")))
    merged = PeftModel.from_pretrained(base, str(adapter)).merge_and_unload()
    merged.generation_config.eos_token_id = stop_ids(merged, tok) or None  # programs that load this folder read it from there
    merged.save_pretrained(OUT / "merged", safe_serialization=True)
    tok.save_pretrained(OUT / "merged")
    (OUT / "trained.json").write_text(json.dumps({"step": int(trainer.state.global_step), "merged": True}), encoding="utf-8")
    log(event="saved", path=str(OUT / "merged"))
log(event="done")
