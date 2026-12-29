"""Flintbox LoRA test bench: answer the same prompts with the base model and with one or more LoRA adapters.
Runs inside Flintbox's training environment.  Usage: python eval_script.py config.json

The base model is loaded once (4-bit on CUDA like in training); adapters are switched per prompt, so a 6 GB GPU can
compare several trainings. For every prompt and variant it prints one JSON line:
  {"event": "result", "item": i, "variant": "base" | <job id>, "text": …, "secs": …, "tokens": …, "ref_nll": …}
ref_nll is the mean negative log-likelihood of the reference answer (lower = the model finds it more natural).
"""
import contextlib
import json
import math
import os
import sys
import time

os.environ.setdefault("USE_HUB_KERNELS", "NO")  # no Triton on Windows – see train._child_env
from pathlib import Path

CFG = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
OUT = Path(sys.argv[1]).parent / "results.jsonl"


def log(**kw):
    kw["t"] = round(time.time(), 1)
    line = json.dumps(kw, ensure_ascii=False)
    print(line, flush=True)
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(line + "\n")


log(event="phase", phase="loading libraries")
import torch  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

BASE = CFG["base_model"]
CUDA = torch.cuda.is_available()
QUANT = bool(CFG.get("load_in_4bit")) and CUDA
BF16 = CUDA and torch.cuda.is_bf16_supported()
TRC = bool(CFG.get("trust_remote_code"))
log(event="env", cuda=CUDA, gpu=torch.cuda.get_device_name(0) if CUDA else None, quant_4bit=QUANT)

tok = AutoTokenizer.from_pretrained(BASE, trust_remote_code=TRC)
if tok.pad_token is None:
    tok.pad_token = tok.eos_token
if not tok.chat_template:  # a base model without one: the training gave it a template and saved that with the adapter
    for a in CFG.get("adapters") or []:
        try:
            tok.chat_template = AutoTokenizer.from_pretrained(a["path"], trust_remote_code=TRC).chat_template
        except Exception as e:  # noqa: BLE001
            log(event="note", message=f"no tokenizer with the adapter: {e}")
        if tok.chat_template:
            break
    if not tok.chat_template:
        tok.chat_template = ("{% for m in messages %}<|im_start|>{{ m['role'] }}\n{{ m['content'] }}<|im_end|>\n{% endfor %}"
                             "{% if add_generation_prompt %}<|im_start|>assistant\n{% endif %}")

log(event="phase", phase="loading model")
kw = {"trust_remote_code": TRC}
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
adapters = CFG.get("adapters") or []
if adapters:
    from peft import PeftModel
    model = PeftModel.from_pretrained(model, adapters[0]["path"], adapter_name=adapters[0]["id"])
    for a in adapters[1:]:
        model.load_adapter(a["path"], adapter_name=a["id"])
model.eval()
variants = (["base"] if CFG.get("include_base", True) else []) + [a["id"] for a in adapters]


def flatten(msgs):
    out = []
    for m in msgs:
        if m["role"] == "tool":
            out.append({"role": "user", "content": f"<tool_response>\n{m.get('content', '')}\n</tool_response>"})
        elif m.get("tool_calls"):
            calls = "\n".join("<tool_call>\n" + json.dumps({"name": (t.get("function") or t)["name"],
                                                            "arguments": (t.get("function") or t).get("arguments")},
                                                           ensure_ascii=False) + "\n</tool_call>" for t in m["tool_calls"])
            out.append({"role": "assistant", "content": ((m.get("content") or "") + "\n" + calls).strip()})
        else:
            out.append({"role": m["role"], "content": m.get("content") or ""})
    merged = []
    for m in out:
        if merged and merged[-1]["role"] == m["role"] and m["role"] != "system":
            merged[-1]["content"] += "\n\n" + m["content"]
        else:
            merged.append(m)
    return merged


def prompt_text(msgs, think):  # templates without a switch for thinking ignore it
    try:
        return tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=think)
    except Exception:
        return tok.apply_chat_template(flatten(msgs), tokenize=False, add_generation_prompt=True, enable_thinking=think)


def split_thoughts(text, opened):
    """(answer, thoughts) of a generated text. opened: the prompt ended inside <think>. Thoughts that were cut off have no answer."""
    text = text.strip()
    if text.startswith("<think>"):
        text, opened = text[len("<think>"):], True
    if not opened:
        return text, ""
    thoughts, _, answer = text.partition("</think>")
    return answer.strip(), thoughts.strip()


def use(variant):
    if variant == "base":
        return model.disable_adapter() if adapters else contextlib.nullcontext()
    model.set_adapter(variant)
    return contextlib.nullcontext()


def stop_ids(model, tok):
    """The tokens that end an answer: the model's own list and the end of a chat turn. Qwen 3.5 names only <|endoftext|> in its
    settings; after its answer it then went on with made-up questions and answers."""
    own = model.generation_config.eos_token_id
    ids = {*(own if isinstance(own, (list, tuple)) else [own]), tok.eos_token_id, tok.get_vocab().get("<|im_end|>")}
    return sorted(i for i in ids if i is not None)


MAXNEW = int(CFG.get("max_new_tokens", 256))  # with THINK it includes the room for the thoughts
THINK = bool(CFG.get("think"))
items = CFG["items"]
log(event="phase", phase="testing", items=len(items), variants=variants)
for i, it in enumerate(items):
    prompt = prompt_text(it["messages"], THINK)
    opened = prompt.rstrip().endswith("<think>")
    enc = tok(prompt, return_tensors="pt", add_special_tokens=False).to(model.device)
    # the reference is an answer: its likelihood is measured where the answer begins, not inside the thoughts
    direct = prompt_text(it["messages"], False)
    direct += "\n</think>\n\n" if direct.rstrip().endswith("<think>") else ""
    direct_ids = tok(direct, return_tensors="pt", add_special_tokens=False)["input_ids"].to(model.device)
    ref = (it.get("reference") or "").strip()
    ref_ids = tok(ref + (tok.eos_token or ""), return_tensors="pt", add_special_tokens=False)["input_ids"].to(model.device) if ref else None
    for v in variants:
        with use(v), torch.no_grad():
            t0 = time.time()
            gen = model.generate(**enc, max_new_tokens=MAXNEW, do_sample=False, pad_token_id=tok.pad_token_id,
                                 eos_token_id=stop_ids(model, tok) or None)
            new = gen[0][enc["input_ids"].shape[1]:]
            secs = time.time() - t0
            nll = None
            if ref_ids is not None:
                ids = torch.cat([direct_ids, ref_ids], dim=1)
                labels = ids.clone()
                labels[:, :direct_ids.shape[1]] = -100
                loss = model(input_ids=ids, labels=labels).loss
                nll = float(loss) if loss is not None and math.isfinite(float(loss)) else None
        text, thoughts = split_thoughts(tok.decode(new, skip_special_tokens=True), opened)
        cut = not text and bool(thoughts)
        log(event="result", item=i, variant=v, text=text, thoughts=thoughts, error=CFG.get("cut_message", "") if cut else "",
            secs=round(secs, 2), tokens=int(new.shape[0]), ref_nll=nll)
log(event="done")
