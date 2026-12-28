"""Flintbox LLM Builder – training script. Runs in Flintbox's separate training environment (torch, transformers).

Usage: python build_script.py config.json

Phases (each reported as a "phase" event in metrics.jsonl, steps as metrics):
  tokenizer   – the teacher's tokenizer, or (scratch) a new SentencePiece tokenizer trained on the data
  teacher     – load the teacher (inherit / distill, or to write extra training text)
  teacher text– optional sequence-level distillation: the teacher writes documents / answers that join the data
  tokenize    – all text -> one flat token file (uint32, memory-mapped)
  student     – build the new model: inherit the most important layers of the teacher (block influence), or random init
  pretrain    – next-token training on the token file; with a teacher: loss = a*KL(teacher||student)*T^2 + (1-a)*CE
  finetune    – optional chat fine-tuning on a JSONL dataset (the same format Flintbox LoRA uses), loss on the answers only
The model is saved (Hugging Face format) every 20 minutes and at the end, so a stopped build can still be exported.
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("USE_HUB_KERNELS", "NO")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

CFG = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
METRICS = Path(CFG["metrics_path"])
WORK = Path(CFG["work_dir"])
MODEL_DIR = Path(CFG["model_dir"])
ARCH, START = CFG["arch"], CFG["start"]
D, TR, DATA = CFG["dims"], CFG.get("train") or {}, CFG.get("data") or {}
DEV = "cuda" if CFG.get("device", "auto") != "cpu" and torch.cuda.is_available() and torch.cuda.device_count() else "cpu"
BF16 = DEV == "cuda" and torch.cuda.is_bf16_supported()
AMP = torch.bfloat16 if BF16 else torch.float32
SPEED = (TR.get("speed") or "auto") != "off"  # the speed optimizer (see autotune)
# tokens per loss chunk – keeps the (vocab x tokens) logits small; "on": activation checkpointing
CK = {"chunk": 128, "on": True}
SEP = "\x1e"
CHATML = ("{% for m in messages %}<|im_start|>{{ m['role'] }}\n{{ m['content'] }}<|im_end|>\n{% endfor %}"
          "{% if add_generation_prompt %}<|im_start|>assistant\n{% endif %}")


def emit(**kw):
    with METRICS.open("a", encoding="utf-8") as f:
        f.write(json.dumps({**kw, "t": round(time.time(), 1)}) + "\n")


def phase(p, **kw):
    print(f"== {p}", flush=True)
    emit(event="phase", phase=p, **kw)


def kernel_note():
    """Qwen 3.5 hybrid layers: say plainly which kernels run. transformers warns that `causal_conv1d` falls back to
    PyTorch – that package has no Windows build, and the 4-wide convolution it covers is a tiny share of the work, so
    the warning is dropped. The Gated DeltaNet kernels (flash-linear-attention) are what matter for speed."""
    import importlib.util
    import logging

    class _NoConvWarning(logging.Filter):
        def filter(self, rec):
            return "causal_conv1d" not in rec.getMessage()

    logging.getLogger("transformers.integrations.hub_kernels").addFilter(_NoConvWarning())
    if DEV != "cuda":
        print("Gated DeltaNet layers: PyTorch on the CPU", flush=True)
    elif importlib.util.find_spec("fla") and importlib.util.find_spec("triton"):
        print("Gated DeltaNet layers: fast GPU kernels (flash-linear-attention). The short convolution runs in "
              "PyTorch (causal-conv1d has no Windows build) – a small part of the time.", flush=True)
    else:
        print("WARNING: flash-linear-attention is not installed – the Gated DeltaNet layers use the slow PyTorch path "
              "(5-10x slower). Flintbox installs it before a build when uv is available.", flush=True)


if ARCH == "qwen35" or "qwen3.5" in str(CFG.get("teacher", "")).lower():
    kernel_note()


# micro-batch size; halved automatically when the GPU runs out of memory (grad accumulation doubles to match)
MB = {"B": 4}


def cap_vram():
    """Cap PyTorch at the VRAM that is actually free. On Windows the driver otherwise spills into shared system
    memory when the card is full, and training silently gets 5-10x slower instead of failing."""
    if DEV != "cuda":
        return
    free, total = torch.cuda.mem_get_info()
    frac = max(0.2, min(0.97, (free - 0.15 * 2**30) / total))
    torch.cuda.set_per_process_memory_fraction(frac)
    MB["capped"] = True
    print(f"VRAM: {free / 2**30:.1f} of {total / 2**30:.1f} GB free, training capped at {frac * total / 2**30:.1f} GB", flush=True)


def vram():
    return round(torch.cuda.max_memory_allocated() / 2**30, 2) if DEV == "cuda" else None


# ------------------------------------------------------------------ text sources
def corpus_docs():
    if not CFG.get("corpus") or not Path(CFG["corpus"]).is_file():
        return
    p = Path(CFG["corpus"])
    buf = []
    with p.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith(SEP):
                if buf:
                    yield "".join(buf).strip()
                buf = []
            else:
                buf.append(line)
    if buf:
        yield "".join(buf).strip()


def prepared_docs():
    """The Data Prep folder: text/*.jsonl (data/*.jsonl in folders of 0.14), mixed in proportion to their size."""
    d = CFG.get("prepared_dir")
    if not d:
        return
    sub = Path(d) / "text" if (Path(d) / "text").is_dir() else Path(d) / "data"
    files = [f for f in sorted(sub.glob("*.jsonl")) if f.stat().st_size]
    if CFG.get("hf_prepared") is False:
        files = [f for f in files if f.name != "hf.jsonl"]
    fhs = [f.open(encoding="utf-8") for f in files]
    w = [f.stat().st_size for f in files]
    rng = random.Random(1)
    try:
        while fhs:
            i = rng.choices(range(len(fhs)), weights=w)[0]
            line = fhs[i].readline()
            if not line:
                fhs[i].close()
                del fhs[i], w[i]
                continue
            try:
                t = json.loads(line)["text"]
            except (json.JSONDecodeError, KeyError):
                continue
            if t:
                yield t
    finally:
        for f in fhs:
            f.close()


def hf_docs():
    """Hugging Face datasets that are not in the prepared folder, streamed and mixed by weight."""
    if CFG.get("hf_prepared"):
        return
    from hf_export import hf_list, hf_mix
    for _name, t in hf_mix(hf_list(DATA), None, CFG.get("quality") or {}):
        yield t


def has_hf():
    from hf_export import hf_list
    return bool(hf_list(DATA)) and not CFG.get("hf_prepared")


def sft_rows():
    if not CFG.get("sft_path") or not Path(CFG["sft_path"]).is_file():
        return []
    p = Path(CFG["sft_path"])
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            if r.get("messages"):
                rows.append(r)
        except json.JSONDecodeError:
            pass
    return rows


# ------------------------------------------------------------------ tokenizer
def scratch_tokenizer(sample_docs):
    import shutil

    import sentencepiece as spm
    from transformers import AutoTokenizer
    sample = WORK / "tokenizer_sample.txt"
    n = 0
    with sample.open("w", encoding="utf-8") as f:
        for d in sample_docs:
            f.write(d.replace("\n", " ") + "\n")
            n += len(d)
            if n > 60_000_000:
                break
    if n < 1000:
        raise SystemExit("Not enough text to train a tokenizer – add more training data")
    prefix = str(WORK / "spm")
    try:
        spm.SentencePieceTrainer.train(input=str(sample), model_prefix=prefix, vocab_size=int(D["vocab"]), model_type="bpe",
                                       byte_fallback=True, character_coverage=0.9995, split_digits=True,
                                       user_defined_symbols=["<|im_start|>", "<|im_end|>"], unk_id=0, bos_id=1, eos_id=2,
                                       pad_id=3, input_sentence_size=2_000_000, shuffle_input_sentence=True,
                                       num_threads=max(1, (os.cpu_count() or 2) - 1), minloglevel=2,
                                       normalization_rule_name="identity", remove_extra_whitespaces=False,
                                       allow_whitespace_only_pieces=True)
    except RuntimeError as e:
        most = re.search(r"Vocabulary size too high.*?<= (\d+)", str(e), re.S)
        if not most:
            raise
        raise SystemExit(f"The training text has too few different words for a vocabulary of {int(D['vocab']):,}: at most {int(most[1]):,} is possible. "
                         "Set a smaller vocabulary under the sizes of the model, or add more varied text in Flintbox Data Prep.") from None
    # a Llama (SentencePiece) tokenizer: llama.cpp's converter reads tokenizer.model directly, Ollama runs it natively
    td = WORK / "tokenizer"
    td.mkdir(exist_ok=True)
    shutil.copyfile(prefix + ".model", td / "tokenizer.model")
    (td / "tokenizer_config.json").write_text(json.dumps({
        "tokenizer_class": "LlamaTokenizer", "add_bos_token": False, "add_eos_token": False, "legacy": False,
        "bos_token": "<s>", "eos_token": "<|im_end|>", "unk_token": "<unk>", "pad_token": "<pad>",
        "chat_template": CHATML}), encoding="utf-8")
    tok = AutoTokenizer.from_pretrained(td)
    if len(tok) != int(D["vocab"]):
        print(f"tokenizer has {len(tok)} tokens", flush=True)
    return tok


# ------------------------------------------------------------------ teacher
def load_teacher(tid):
    from transformers import AutoModelForCausalLM
    m = AutoModelForCausalLM.from_pretrained(tid, dtype=AMP if DEV == "cuda" else torch.float32)
    m.to(DEV).eval()
    for p in m.parameters():
        p.requires_grad_(False)
    return m


def backbone(m):
    """(decoder stack, output head) of a causal LM."""
    return m.model, m.lm_head


@torch.no_grad()
def teacher_texts(teacher, tok, prompts, max_new=320):
    out = []
    tok.padding_side = "left"
    for i in range(0, len(prompts), 8):
        batch = prompts[i:i + 8]
        enc = [tok.apply_chat_template([{"role": "user", "content": p}], add_generation_prompt=True, tokenize=False,
                                       enable_thinking=False) for p in batch]
        x = tok(enc, return_tensors="pt", padding=True).to(DEV)
        y = teacher.generate(**x, max_new_tokens=max_new, do_sample=True, temperature=0.7, top_p=0.9,
                             pad_token_id=tok.pad_token_id or tok.eos_token_id)
        for p, row in zip(batch, y[:, x["input_ids"].shape[1]:]):
            out.append((p, tok.decode(row, skip_special_tokens=True).strip()))
        emit(event="teacher_text", done=len(out), total=len(prompts))
    tok.padding_side = "right"
    return [(p, a) for p, a in out if len(a) > 20]


# ------------------------------------------------------------------ token file
def tokenize_all(tok, docs_iter, target, path):
    eos = tok.eos_token_id
    n = 0
    buf = []
    with path.open("wb") as f:
        for d in docs_iter:
            ids = tok(d, add_special_tokens=False)["input_ids"]
            buf.extend(ids)
            buf.append(eos)
            if len(buf) > 1_000_000:
                np.asarray(buf, dtype=np.uint32).tofile(f)
                n += len(buf)
                buf = []
                emit(event="tokenize", tokens=n, target=target)
                if n >= target:
                    break
        if buf:
            np.asarray(buf, dtype=np.uint32).tofile(f)
            n += len(buf)
    emit(event="tokenize", tokens=n, target=target)
    return n


# ------------------------------------------------------------------ student
def text_cfg(cfg):
    return cfg.get_text_config() if hasattr(cfg, "get_text_config") else cfg


def build_student(tok, teacher, calib):
    if START == "scratch":
        from transformers import LlamaConfig, LlamaForCausalLM
        c = LlamaConfig(vocab_size=len(tok), hidden_size=D["hidden"], intermediate_size=D["inter"],
                        num_hidden_layers=D["layers"], num_attention_heads=D["heads"], num_key_value_heads=D["kv"],
                        head_dim=D["hidden"] // D["heads"], max_position_embeddings=int(D.get("ctx") or 2048),
                        tie_word_embeddings=True, rms_norm_eps=1e-5, bos_token_id=tok.bos_token_id,
                        eos_token_id=tok.eos_token_id, pad_token_id=tok.pad_token_id)
        c.architectures = ["LlamaForCausalLM"]
        return LlamaForCausalLM(c)
    tc = text_cfg(teacher.config)
    if ARCH == "qwen35":
        from transformers import Qwen3_5ForCausalLM as Cls, Qwen3_5TextConfig as Cfg
    else:
        from transformers import Qwen3ForCausalLM as Cls, Qwen3Config as Cfg
    base = {k: v for k, v in tc.to_dict().items() if k not in ("architectures", "model_type", "transformers_version",
                                                                  "layer_types", "dtype", "torch_dtype")}
    if START == "inherit":
        keep = choose_layers(teacher, calib)
        emit(event="layers", keep=keep, of=tc.num_hidden_layers)
        print(f"keeping teacher layers {keep}", flush=True)
        base.update(num_hidden_layers=len(keep), mtp_num_hidden_layers=0)
        if ARCH == "qwen35":
            base["layer_types"] = [tc.layer_types[i] for i in keep]
        c = Cfg(**base)
        c.architectures = [Cls.__name__]
        s = Cls(c)
        tb, _ = backbone(teacher)
        sb, _ = backbone(s)
        with torch.no_grad():
            for j, i in enumerate(keep):
                sb.layers[j].load_state_dict(tb.layers[i].state_dict())
            sb.norm.load_state_dict(tb.norm.state_dict())
            sb.embed_tokens.weight.copy_(tb.embed_tokens.weight)
        return s
    base.update(hidden_size=D["hidden"], intermediate_size=D["inter"], num_hidden_layers=D["layers"],
                num_attention_heads=D["heads"], num_key_value_heads=D["kv"], head_dim=D["head_dim"],
                tie_word_embeddings=True, mtp_num_hidden_layers=0)
    if ARCH == "qwen35":
        base.update(linear_num_key_heads=D["lin_k"], linear_num_value_heads=D["lin_v"], linear_key_head_dim=D["lin_dim"],
                    linear_value_head_dim=D["lin_dim"])
    c = Cfg(**base)
    c.architectures = [Cls.__name__]
    return Cls(c)


@torch.no_grad()
def choose_layers(teacher, calib):
    """Block influence (ShortGPT): how much a layer (or a block of 4 for the hybrid) changes the hidden state.
    The least influential ones go; the first and last blocks always stay."""
    tb, _ = backbone(teacher)
    n = len(tb.layers)
    group = 4 if ARCH == "qwen35" else 1
    k = D["layers"] // group
    ng = n // group
    if k >= ng:
        return list(range(n))
    bi = torch.zeros(ng)
    for x in calib:
        hs = tb(input_ids=x.to(DEV), output_hidden_states=True, use_cache=False).hidden_states
        for g in range(ng):
            a, b = hs[g * group].float(), hs[(g + 1) * group].float()
            bi[g] += (1 - F.cosine_similarity(a, b, dim=-1)).mean().item()
    emit(event="block_influence", values=[round(v, 4) for v in (bi / len(calib)).tolist()], group=group)
    must = {0, ng - 1}
    order = [g for g in torch.argsort(bi, descending=True).tolist() if g not in must]
    keep_g = sorted(must | set(order[:max(0, k - len(must))]))
    return [g * group + j for g in keep_g for j in range(group)]


# ------------------------------------------------------------------ loss (chunked; optional distillation)
def step_loss(student, teacher, ids, labels, alpha, T, dense=False):
    """Loss of one micro-batch, backward included. Returns (loss, ce, kl) as GPU tensors – no CPU sync here.
    dense: every label is a real token (pretraining), so the chunks are plain slices instead of a gather."""
    sb, shead = backbone(student)
    with torch.autocast(DEV, dtype=AMP, enabled=BF16):
        h = sb(input_ids=ids, use_cache=False).last_hidden_state
    th = None
    if teacher is not None and alpha > 0:
        tb, thead = backbone(teacher)
        with torch.no_grad(), torch.autocast(DEV, dtype=AMP, enabled=BF16):
            th = tb(input_ids=ids, use_cache=False).last_hidden_state
    hd = h.detach().requires_grad_(True)
    hs = hd[:, :-1].reshape(-1, hd.shape[-1])
    lab = labels[:, 1:].reshape(-1)
    tf = th[:, :-1].reshape(-1, th.shape[-1]) if th is not None else None
    if dense:
        idx, n = None, lab.numel()
    else:
        idx = (lab != -100).nonzero().squeeze(-1)
        n = max(1, idx.numel())
    tot = torch.zeros((), device=hd.device)
    ce_t = torch.zeros((), device=hd.device)
    kl_t = torch.zeros((), device=hd.device)
    C = CK["chunk"]
    for c in range(0, n, C):
        sel = slice(c, c + C) if idx is None else idx[c:c + C]
        with torch.autocast(DEV, dtype=AMP, enabled=BF16):
            sl = shead(hs[sel]).float()
        ce = F.cross_entropy(sl, lab[sel], reduction="sum")
        loss = ce
        if tf is not None:
            with torch.no_grad(), torch.autocast(DEV, dtype=AMP, enabled=BF16):
                tl = thead(tf[sel]).float()
            tl = tl[:, :sl.shape[-1]]
            kl = F.kl_div(F.log_softmax(sl / T, -1), F.log_softmax(tl / T, -1), log_target=True, reduction="sum") * T * T
            loss = alpha * kl + (1 - alpha) * ce
            kl_t += kl.detach()
        (loss / n).backward()
        tot += loss.detach()
        ce_t += ce.detach()
    if hd.grad is not None:
        h.backward(hd.grad)
    return tot / n, ce_t / n, (kl_t / n if tf is not None else None)


# ------------------------------------------------------------------ speed optimizer
def set_ckpt(student, on: bool):
    """Activation checkpointing: recompute activations in backward instead of storing them. Saves a lot of VRAM,
    costs ~30% speed – only worth it when the model does not fit otherwise."""
    if on:
        (getattr(student, "activation_checkpointing_enable", None) or
         (lambda k: student.gradient_checkpointing_enable(gradient_checkpointing_kwargs=k)))({"use_reentrant": False})
    else:
        (getattr(student, "activation_checkpointing_disable", None) or student.gradient_checkpointing_disable)()
    CK["on"] = on


def loss_chunk(vocab: int, distill: bool) -> int:
    """Tokens per loss chunk: as many as fit in a small slice of the free VRAM. A 16k vocabulary gets ~1-2k tokens per
    chunk (few, big matrix products), a 250k one stays at 128 so the logits never take more than ~100 MB."""
    if not SPEED or DEV != "cuda":
        return 128
    free = torch.cuda.mem_get_info()[0]
    per_tok = vocab * 4 * 3 * (2 if distill else 1)  # fp32 logits, their gradient, softmax; the teacher's as well
    budget = min(1.0 * 2**30, 0.1 * free)
    return int(max(128, min(4096, budget // per_tok)) // 128 * 128)


def fast_optimizer_ok(student) -> bool:
    """Plain fused AdamW (fp32 states, 8 bytes per parameter) is faster than the 8-bit one – use it when the states are
    small next to the VRAM (models up to a few hundred million parameters)."""
    if not SPEED or DEV != "cuda":
        return False
    n = sum(p.numel() for p in student.parameters() if p.requires_grad)
    return 8 * n < 0.12 * torch.cuda.get_device_properties(0).total_memory


def autotune(student, teacher, batches, eff, alpha, T):
    """Try a few micro-batch sizes, with and without activation checkpointing, for a couple of steps each, and keep the
    fastest that fits. The effective batch (micro-batch x accumulation) stays what the design asked for."""
    if not SPEED or DEV != "cuda":
        return
    base = MB["B"]
    # every micro-batch that divides the effective batch: smaller ones without checkpointing are often the fastest
    sizes = [b for b in (1, 2, 4, 8, 16, 32, 64) if b <= eff and eff % b == 0] or [base]
    trials, best = [], None
    # the optimizer state is created at the first real step: hold that much memory during the trials as well
    trainable_set(student, 0)
    n_tr = sum(p.numel() for p in {id(p): p for p in student.parameters() if p.requires_grad}.values())
    try:
        hold = torch.empty(n_tr * (8 if fast_optimizer_ok(student) or not TR.get("optim8bit", True) else 2),
                           dtype=torch.uint8, device=DEV)
    except torch.OutOfMemoryError:
        hold = None

    def trial(b, ck):
        MB["B"] = b
        set_ckpt(student, ck)
        torch.cuda.synchronize()
        tok, t0 = 0, None
        for i in range(3):
            ids, labels = next(batches)
            if i == 1:
                torch.cuda.synchronize()
                t0 = time.time()
            if i >= 1:
                tok += ids.numel()
            step_loss(student, teacher, ids.to(DEV, non_blocking=True), labels.to(DEV, non_blocking=True), alpha, T, dense=True)
        torch.cuda.synchronize()
        student.zero_grad(set_to_none=True)
        return tok / max(time.time() - t0, 1e-6)

    fit_plain = 0
    for ck in (False, True):
        for b in sizes:
            if ck and b <= fit_plain:
                continue  # checkpointing only to fit a bigger batch than without it
            try:
                tps = trial(b, ck)
            except torch.OutOfMemoryError:
                student.zero_grad(set_to_none=True)
                torch.cuda.empty_cache()
                trials.append({"batch": b, "ckpt": ck, "tok_s": None})
                break
            trials.append({"batch": b, "ckpt": ck, "tok_s": int(tps)})
            if not ck:
                fit_plain = b
            if best is None or tps > best[2] * 1.03:  # a clearly faster setting, not noise
                best = (b, ck, tps)
        torch.cuda.empty_cache()
    del hold
    torch.cuda.empty_cache()
    if best is None:
        MB["B"] = 1
        set_ckpt(student, True)
        print("speed optimizer: not even one sequence fits the free VRAM with activation checkpointing - "
              "continuing with batch 1", flush=True)
        emit(event="speed", batch=1, accum=eff, ckpt=True, chunk=CK["chunk"], trials=trials)
        return
    MB["B"] = best[0]
    set_ckpt(student, best[1])
    torch.cuda.reset_peak_memory_stats()
    txt = ", ".join(f"{t['batch']}{' ckpt' if t['ckpt'] else ''}: {t['tok_s'] or 'OOM'}" for t in trials)
    print(f"speed optimizer: micro-batch {best[0]} x {eff // best[0]} accumulation, activation checkpointing "
          f"{'on' if best[1] else 'off'}, loss chunk {CK['chunk']} ({txt})", flush=True)
    emit(event="speed", batch=best[0], accum=eff // best[0], ckpt=best[1], chunk=CK["chunk"], trials=trials)


# ------------------------------------------------------------------ optimiser / layer-wise training
def trainable_set(student, step):
    """Layer-wise (LISA-style): only N randomly chosen layers learn, a new set every `switch_every` steps."""
    lw = TR.get("layerwise") or {}
    sb, _ = backbone(student)
    layers = list(sb.layers)
    train_emb = bool(TR.get("train_embeddings", START != "inherit"))
    if lw.get("on"):
        rng = random.Random(step)
        on = set(rng.sample(range(len(layers)), min(len(layers), int(lw.get("layers", 2)))))
    else:
        on = set(range(len(layers)))
    for i, l in enumerate(layers):
        for p in l.parameters():
            p.requires_grad_(i in on)
    sb.embed_tokens.weight.requires_grad_(train_emb)
    for p in sb.norm.parameters():
        p.requires_grad_(True)
    return sorted(on)


def make_opt(student, lr):
    ps = [p for p in student.parameters() if p.requires_grad]
    if TR.get("optim8bit", True) and DEV == "cuda" and not fast_optimizer_ok(student):
        try:
            import bitsandbytes as bnb
            return bnb.optim.AdamW8bit(ps, lr=lr, betas=(0.9, 0.95), weight_decay=0.1)
        except Exception as e:  # noqa: BLE001
            print(f"8-bit optimizer unavailable ({e}) – using AdamW", flush=True)
    return torch.optim.AdamW(ps, lr=lr, betas=(0.9, 0.95), weight_decay=0.1, fused=DEV == "cuda")


def save(student, tok, note=""):
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    student.config.use_cache = True
    student.save_pretrained(MODEL_DIR, safe_serialization=True)
    tok.save_pretrained(MODEL_DIR)
    if START == "scratch" and (WORK / "tokenizer" / "tokenizer.model").exists():
        import shutil
        shutil.copyfile(WORK / "tokenizer" / "tokenizer.model", MODEL_DIR / "tokenizer.model")
    student.generation_config.eos_token_id = student.config.eos_token_id
    student.generation_config.save_pretrained(MODEL_DIR)
    student.config.use_cache = False
    emit(event="saved", note=note)
    print(f"saved model ({note})", flush=True)


def run_phase(name, student, teacher, tok, batches, steps, lr, alpha, T, eff, last_save, dense=False):
    """One training phase. `batches` yields (ids, labels); `eff` sequences make one optimizer step."""
    lw = TR.get("layerwise") or {}
    switch = int(lw.get("switch_every", 200)) if lw.get("on") else 0
    active = trainable_set(student, 0)
    opt = make_opt(student, lr)
    warm = max(1, int(steps * 0.03))
    t0, seen = time.time(), 0
    for step in range(1, steps + 1):
        if switch and step > 1 and (step - 1) % switch == 0:
            active = trainable_set(student, step)
            opt = make_opt(student, lr)
        cur = lr * min(1, step / warm) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1, step / steps))))
        for g in opt.param_groups:
            g["lr"] = cur
        while True:
            n_acc = max(1, eff // MB["B"])
            loss = ce = kl = 0.0
            got = 0
            try:
                for _ in range(n_acc):
                    ids, labels = next(batches)
                    got += ids.numel() if dense else int((labels[:, 1:] != -100).sum())  # on the CPU: no GPU sync
                    ids, labels = ids.to(DEV, non_blocking=True), labels.to(DEV, non_blocking=True)
                    l, c, k = step_loss(student, teacher, ids, labels, alpha, T, dense=dense)
                    loss, ce = loss + l / n_acc, ce + c / n_acc
                    kl = (kl + k / n_acc) if k is not None else None
                seen += got
                break
            except torch.OutOfMemoryError:
                opt.zero_grad(set_to_none=True)
                student.zero_grad(set_to_none=True)
                ids = labels = l = c = k = loss = ce = kl = None
                torch.cuda.empty_cache()
                if SPEED and not CK["on"]:
                    set_ckpt(student, True)
                    print("out of GPU memory - activation checkpointing on from now on", flush=True)
                    emit(event="speed", batch=MB["B"], accum=max(1, eff // MB["B"]), ckpt=True, chunk=CK["chunk"], reason="oom")
                    continue
                if SPEED and CK["chunk"] > 256:
                    CK["chunk"] //= 2
                    print(f"out of GPU memory - loss chunk {CK['chunk']} tokens from now on", flush=True)
                    continue
                if MB["B"] <= 1:
                    if MB.get("capped"):
                        # let the driver borrow system RAM rather than give up; slower, but the build finishes
                        MB["capped"] = False
                        torch.cuda.set_per_process_memory_fraction(1.0)
                        print("WARNING: the model does not fit the free VRAM even with batch 1 - continuing with shared "
                              "system memory, which can be much slower. A shorter sequence, fewer layers, layer-wise "
                              "training or closing other GPU programs helps.", flush=True)
                        emit(event="batch", batch=1, accum=eff, spill=True)
                        continue
                    raise SystemExit("Out of GPU memory even with batch 1 - use a shorter sequence length, fewer layers, "
                                     "layer-wise training or a smaller teacher")
                MB["B"] = max(1, MB["B"] // 2)
                print(f"out of GPU memory - batch {MB['B']} x {max(1, eff // MB['B'])} accumulation from now on", flush=True)
                emit(event="batch", batch=MB["B"], accum=max(1, eff // MB["B"]))
        torch.nn.utils.clip_grad_norm_([p for p in student.parameters() if p.requires_grad], 1.0)
        for p in student.parameters():
            if p.grad is not None and not p.requires_grad:
                p.grad = None
        opt.step()
        opt.zero_grad(set_to_none=True)
        if step % 5 == 0 or step == 1 or step == steps:
            loss, ce = float(loss), float(ce)  # the one CPU sync of the step
            kl = float(kl) if kl is not None else None
            el = time.time() - t0
            tps = seen / max(el, 1e-6)
            emit(event="step", phase=name, step=step, max_steps=steps, loss=round(loss, 4), ce=round(ce, 4),
                 kl=round(kl, 4) if kl is not None else None, ppl=round(math.exp(min(ce, 20)), 2), lr=cur,
                 tokens=seen, tok_s=int(tps), eta_s=int((steps - step) * el / step), vram_gb=vram(),
                 layers=active if lw.get("on") else None)
        if time.time() - last_save > 1200:
            save(student, tok, f"{name} step {step}")
            last_save = time.time()
    return last_save


def lm_batches(path, n_tokens, S):
    data = np.memmap(path, dtype=np.uint32, mode="r", shape=(n_tokens,))
    while True:
        starts = np.random.randint(0, max(1, n_tokens - S - 1), size=MB["B"])
        x = torch.from_numpy(np.stack([data[s:s + S].astype(np.int64) for s in starts]))
        if DEV == "cuda":
            x = x.pin_memory()
        yield x, x


def sft_examples(tok, rows, S):
    out = []
    for r in rows:
        msgs = [m for m in r["messages"] if m.get("role") in ("system", "user", "assistant") and isinstance(m.get("content"), str)]
        ids, lab = [], []
        for i, m in enumerate(msgs):
            kw = {"enable_thinking": False} if START != "scratch" else {}
            prev = tok.apply_chat_template(msgs[:i], tokenize=False, **kw) if i else ""
            cur = tok.apply_chat_template(msgs[:i + 1], tokenize=False, **kw)
            piece = tok(cur[len(prev):], add_special_tokens=False)["input_ids"]
            ids += piece
            lab += piece if m["role"] == "assistant" else [-100] * len(piece)
        if any(x != -100 for x in lab):
            out.append((ids[:S], lab[:S]))
    return out


def sft_batches(examples, pad):
    while True:
        random.shuffle(examples)
        i = 0
        while i < max(1, len(examples) - MB["B"] + 1):
            B = MB["B"]
            ch = examples[i:i + B]
            L = max(len(e[0]) for e in ch)
            ids = torch.full((len(ch), L), pad, dtype=torch.long)
            lab = torch.full((len(ch), L), -100, dtype=torch.long)
            for j, (a, b) in enumerate(ch):
                ids[j, :len(a)] = torch.tensor(a)
                lab[j, :len(b)] = torch.tensor(b)
            i += max(1, B)
            yield ids, lab


# ------------------------------------------------------------------ main
def main():
    random.seed(0)
    np.random.seed(0)
    torch.manual_seed(0)
    WORK.mkdir(parents=True, exist_ok=True)
    print(f"device {DEV} ({torch.cuda.get_device_name(0) if DEV == 'cuda' else 'cpu'}), bf16 {BF16}", flush=True)
    B, S, accum = int(TR.get("batch", 4)), int(TR.get("seq_len", 512)), int(TR.get("grad_accum", 4))
    MB["B"] = B
    cap_vram()
    if DEV == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    target = int(TR.get("tokens") or 0) or 50_000_000
    alpha, T = float(TR.get("distill_alpha", 0.7)), float(TR.get("temperature", 2.0))
    rows = sft_rows()

    teacher = None
    tid = CFG.get("teacher")
    gen_docs, gen_ans = int(DATA.get("teacher_docs") or 0), int(DATA.get("teacher_answers") or 0)
    if START in ("inherit", "distill") or (tid and (gen_docs or gen_ans)):
        phase("loading the teacher", teacher=tid)
        from transformers import AutoTokenizer
        ttok = AutoTokenizer.from_pretrained(tid)
        teacher = load_teacher(tid)
    extra_docs = []
    if teacher is not None and (gen_docs or gen_ans):
        phase("teacher writes training text")
        prompts = []
        if gen_ans:
            for r in rows:
                for m in r["messages"]:
                    if m.get("role") == "user" and isinstance(m.get("content"), str):
                        prompts += [m["content"]] * gen_ans
        if gen_docs:
            snippets = [d[:600] for _, d in zip(range(gen_docs), prepared_docs())]
            while len(snippets) < gen_docs:
                snippets.append(random.choice(["a short story", "how something in nature works", "a useful everyday skill",
                                               "a historical event", "a basic science idea", "a friendly conversation"]))
            prompts += [f"Write a clear, informative text (about 200 words) about the topic of the following excerpt.\n\n{s}"
                        for s in snippets[:gen_docs]]
        pairs = teacher_texts(teacher, ttok, prompts)
        n_ans = gen_ans and sum(1 for r in rows for m in r["messages"] if m.get("role") == "user") * gen_ans
        for i, (p, a) in enumerate(pairs):
            if i < (n_ans or 0):
                rows.append({"messages": [{"role": "user", "content": p}, {"role": "assistant", "content": a}]})
            else:
                extra_docs.append(a)
        (WORK / "teacher_texts.jsonl").write_text("\n".join(json.dumps({"prompt": p, "text": a}, ensure_ascii=False)
                                                            for p, a in pairs), encoding="utf-8")
    if START == "scratch" and teacher is not None:
        del teacher
        teacher = None
        torch.cuda.empty_cache() if DEV == "cuda" else None

    phase("tokenizer")
    if START == "scratch":
        def sample():
            yield from extra_docs
            yield from corpus_docs()
            yield from prepared_docs()
            for r in rows:
                yield " ".join(m.get("content") or "" for m in r["messages"] if isinstance(m.get("content"), str))
            if not (WORK / "_skiphf").exists():
                for i, d in enumerate(hf_docs()):
                    if i > 40000:
                        break
                    yield d
        tok = scratch_tokenizer(sample())
    else:
        tok = ttok
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token

    phase("tokenize", target=target)
    tokfile = WORK / "tokens.bin"

    def all_docs():
        yield from extra_docs
        yield from corpus_docs()
        yield from prepared_docs()
        yield from hf_docs()
    has_text = bool(extra_docs) or bool(CFG.get("corpus")) and Path(CFG["corpus"]).is_file() and Path(CFG["corpus"]).stat().st_size > 0 \
        or bool(CFG.get("prepared_docs")) or has_hf()
    n_tok = tokenize_all(tok, all_docs(), min(target, 2_000_000_000), tokfile) if has_text else 0
    print(f"{n_tok:,} tokens of text (target {target:,})", flush=True)

    calib = []
    if n_tok > S * 4:
        data = np.memmap(tokfile, dtype=np.uint32, mode="r", shape=(n_tok,))
        for s in np.random.randint(0, n_tok - S - 1, size=16):
            calib.append(torch.from_numpy(data[s:s + S].astype(np.int64))[None])
    elif rows:
        calib = [torch.tensor([sft_examples(tok, rows[:16], S)[i][0]]) for i in range(min(8, len(rows)))]
    phase("student")
    student = build_student(tok, teacher, calib)
    if START == "inherit" and not TR.get("train_embeddings") and teacher is not None:
        # the inherited embedding stays frozen: share the teacher's tensor instead of keeping a second copy
        sb, _ = backbone(student)
        tb, _ = backbone(teacher)
        student.to(DEV)
        sb.embed_tokens.weight = tb.embed_tokens.weight
        if student.config.tie_word_embeddings:
            student.lm_head.weight = sb.embed_tokens.weight
    student.to(DEV)
    student.config.use_cache = False
    student.train()
    set_ckpt(student, not SPEED or DEV != "cuda")  # the speed optimizer starts without it and turns it on when needed
    CK["chunk"] = loss_chunk(len(tok), teacher is not None and alpha > 0)
    total = sum(p.numel() for p in {id(p): p for p in student.parameters()}.values())
    emit(event="model", params=total, layers=student.config.num_hidden_layers, vocab=len(tok))
    print(f"student: {total / 1e6:.1f}M parameters, {student.config.num_hidden_layers} layers", flush=True)

    last_save = time.time()
    lr = float(TR.get("lr", 3e-4)) * (0.5 if START == "inherit" else 1)
    if n_tok > S * 4:
        steps = max(1, target // (B * S * accum))
        phase("pretrain", steps=steps, tokens=target)
        lb = lm_batches(tokfile, n_tok, S)
        if SPEED and DEV == "cuda":
            phase("speed optimizer")
            autotune(student, teacher, lb, B * accum, alpha, T)
        last_save = run_phase("pretrain", student, teacher, tok, lb, steps, lr, alpha, T, B * accum, last_save, dense=True)
        save(student, tok, "pretrain done")
    if rows:
        ex = sft_examples(tok, rows, S)
        epochs = float(TR.get("sft_epochs", 2))
        B = max(1, min(B, len(ex)))
        steps = max(1, int(len(ex) * epochs / (B * accum)))
        MB["B"] = min(MB["B"], B)  # keep a smaller batch found during pretraining
        phase("finetune", steps=steps, examples=len(ex))
        run_phase("finetune", student, teacher, tok, sft_batches(ex, tok.pad_token_id), steps, lr * 0.3,
                  alpha, T, B * accum, last_save)
    if n_tok <= S * 4 and not rows:
        raise SystemExit("No training data – add text or a fine-tuning dataset")
    save(student, tok, "final")
    if teacher is not None:
        del teacher
    import gc
    gc.collect()
    try:
        tokfile.unlink(missing_ok=True)
    except OSError:
        pass
    phase("trained")


if __name__ == "__main__":
    main()
