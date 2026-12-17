# Flintbox LLM Builder

Flintbox LLM Builder builds **small language models** on your own PC: you choose how the model starts, how big it is and
what it learns from. The result is a single **GGUF file** that runs in **Ollama** and **llama.cpp**, and it appears in
*My models*. From there you choose the engine, and you add it to Flintbox's model picker by hand.

Recent small open models know a lot for their size, so the Builder reuses that knowledge: a **teacher** model (Qwen 3.5
or Qwen 3) passes it on through its layers, its output distribution or its writing.

> Small models are for testing and narrow tasks. A 100–500M-parameter model can write fluent text in a narrow domain,
> but it will not be a general assistant. The size advisor tells you honestly what your hardware can do.

## 1 · How a model starts

| Mode | What happens | Knowledge from the teacher | Best for |
|---|---|---|---|
| **Inherit layers** | The new model keeps the teacher's width, tokenizer and its **most influential layers**, then is healed by distillation. | Its weights (the kept layers and the embedding), plus its soft targets. | The most capable small model per training hour. |
| **Distill into a new model** | A new, randomly initialised model with **your own width, depth and heads**. It uses the teacher's tokenizer and learns to reproduce the teacher's output distribution. | Its soft targets (logit distillation). | A new shape, a dense model from a hybrid teacher, experiments. |
| **From scratch (mini)** | A new **SentencePiece tokenizer** trained on your text (4K–32K tokens), the Llama layout and random weights. | Only text the teacher writes before training (optional). | Truly tiny models (a few million parameters) and full control. |

### How layers are chosen when inheriting

The Builder runs the teacher on samples of your data and measures **block influence** for every layer:
`1 − cos(hidden state before, hidden state after)`, a method known as ShortGPT. Layers that barely change the hidden
state are dropped first. The first and the last blocks always stay.

In the Qwen 3.5 / 3.6 hybrid, layers come in **blocks of 4**: 3 Gated DeltaNet (linear attention) layers and 1 gated
full-attention layer. The Builder keeps or drops whole blocks, so the 3:1 pattern stays intact and llama.cpp and Ollama
can run the result. Removing layers damages the model; the training afterwards heals it.

### Inheriting is not the same as retraining (LoRA) or plain layer removal

| | What changes | Where knowledge comes from |
|---|---|---|
| Retraining (LoRA, fine-tuning) | Only behaviour. Size and shape stay the same. | Almost entirely the original model. |
| Plain layer removal | Smaller, but damaged. Often incoherent without further training. | The original model, broken. |
| **Inherit (LLM Builder)** | **A new size you choose.** | Measured layer choice + distillation healing + optional chat fine-tuning. This is the idea behind NVIDIA Minitron (prune + distill). |
| **Distill / scratch (LLM Builder)** | **Any shape.** | Soft targets or teacher-written text only. |

## 2 · Architectures

| Architecture | Layers | Notes |
|---|---|---|
| **Qwen 3.5 / 3.6 hybrid** (default) | Gated DeltaNet + gated full attention, 3:1 | The architecture of Qwen 3.5 and Qwen 3.6 (`qwen35` in GGUF). Linear attention keeps the KV cache small for long contexts. Teachers: Qwen3.5-0.8B / 2B / 4B. |
| **Qwen 3 (dense)** | Standard attention with QK-norm and GQA | Simpler and widely supported. Teachers: Qwen3-0.6B / 1.7B. |
| **Llama (mini)** | Standard attention | Only for *from scratch*, with Flintbox's own tokenizer. The most widely supported layout. |

**Qwen 3.6** is released only as 27B and 35B-A3B models, which are far too big to be a teacher on a home GPU. It shares
its architecture with Qwen 3.5, so a Builder model in the hybrid layout is a "Qwen 3.6-type" model, taught by a small
Qwen 3.5.

**Fast kernels.** The Gated DeltaNet layers train 5–10× faster with the Triton kernels of
[flash-linear-attention](https://github.com/fla-org/flash-linear-attention). The first hybrid build installs them
into the training environment (on Windows together with `triton-windows`). The first steps of each build are slow while
Triton compiles the kernels; the compiled kernels are cached. Without them (offline install) training falls back to the
exact but slow PyTorch path.

**The vocabulary is large.** Qwen's tokenizer has about 248K (Qwen 3.5) or 152K (Qwen 3) tokens, and a model that
learns from the teacher's outputs must use the same tokenizer. In a small model the embedding then accounts for a large
share of all parameters. That is why the smallest practical *inherit* / *distill* models are about 100–150M parameters,
while *from scratch* minis can be a few million.

## 3 · Size advisor

The advisor lists ready-made sizes for the chosen mode and architecture, and evaluates your own design too:

- **Parameters.** The exact count, and the share taken by the embedding.
- **VRAM need.** Weights (trainable ones in fp32, frozen ones in bf16, and an inherited frozen embedding shared with the
  teacher), gradients and optimizer state (8-bit Adam by default), activations with gradient checkpointing, chunked
  logits, and the teacher itself.
- **Recommended data.**
  - Scratch: about 20 tokens per parameter (Chinchilla).
  - Distill: about 60% of that, because soft targets carry more signal per token.
  - Inherit: only enough to heal, at least 50M tokens.
- **Time.** Training compute (≈ 8 × parameters per token with gradient checkpointing, plus 2 × teacher parameters for
  the teacher's forward pass), divided by your GPU's throughput and a utilisation factor measured on real builds.
  Example: on an RTX 3060 Laptop (6 GB), a 503M Qwen 3.5 model inheriting 12 of 24 layers trains at about
  1,500 tokens/s, so healing it on 100M tokens takes about 19 hours.

**Plan for** lets you size a model for another machine: pick a GPU from the list (RTX 30/40/50 series, laptop parts,
T4, L4, A100, H100…) or enter its VRAM and bf16 TFLOPS. All the numbers are estimates.

## 4 · Training data

Text phase (pretraining / healing), any combination of:

- **Your files and folders:** txt, md, pdf, docx, source code. They are read the same way as in Flintbox RAG.
- **Flintbox RAG knowledge bases:** the already extracted text of their documents and websites.
- **A public Hugging Face dataset**, streamed, so only as much as needed is downloaded. Presets:
  - FineWeb-Edu (educational web pages)
  - TinyStories (lets even tiny models write fluent English)
  - Hungarian and English Wikipedia
  - Cosmopedia (synthetic textbooks)
- **Teacher-written documents.** Before training, the teacher writes explanations of topics taken from your text
  (sequence-level distillation). This is the way a *from scratch* model can learn from a teacher.

Chat phase (optional): a **fine-tuning dataset** from Flintbox LoRA, in the same JSONL formats (messages, ShareGPT, Alpaca).
Only the answers are trained on. The teacher can also write extra answers to its questions.

## 5 · Training

- **Loss.**
  - With a teacher: `α · KL(teacher ‖ student) · T² + (1 − α) · cross-entropy`. The defaults are α = 0.7 and
    temperature T = 2.
  - Without a teacher: cross-entropy only.
  - The loss is computed in chunks of 128 tokens, so a 248K-token vocabulary does not fill the VRAM.
- **Layer-wise training (optional).** Only *N* randomly chosen layers learn at a time, and a new set is picked every *K*
  steps (as in LISA). Gradients and optimizer state exist only for those layers, so a bigger model fits in the same VRAM.
  It does **not** make training faster: every step still runs through all layers.
- **Other defaults.** 8-bit AdamW (bitsandbytes), cosine learning-rate schedule with warm-up, gradient clipping, bf16
  autocast, gradient checkpointing.
- **Running out of VRAM.** Training is capped at the VRAM that is free when it starts. When a step does not fit, the
  micro-batch is halved and gradient accumulation doubled, so the effective batch stays the same. (Without the cap, the
  Windows driver would silently spill into system RAM and training would run 5–10× slower.) If even a batch of one
  does not fit, the cap is lifted and the build goes on in shared memory, with a warning in the log.
- **Inheriting** halves the learning rate, and the inherited embedding stays frozen by default (shared with the teacher,
  which saves VRAM).
- **Saving.** The model is saved every 20 minutes and at the end. A stopped build can still be exported from *My models*
  (**Export GGUF**).

### The GPU belongs to the training

A local LLM must not run while the model trains. When you press **Build**, Flintbox:

1. stops its own llama.cpp engine models,
2. unloads every model Ollama has in memory,
3. lists any other program still computing on the GPU (for example another local LLM server). You can close it
   yourself, press **Stop it** (with a confirmation), or start anyway.

The design assistant also pauses while a build runs.

## 6 · Output

- Hugging Face folder: `<folder>/<name>/model`, with safetensors, the tokenizer and a chat template.
- GGUF: `<folder>/<name>/<name>-Q8_0.gguf`.
  - **Q8_0** is the default, because tiny models lose a lot at 4 bits.
  - F16, Q6_K, Q5_K_M and Q4_K_M are also available.
- **My models:** run the GGUF on Flintbox's llama.cpp engine or import it into Ollama, then **Add to Flintbox** when you want to
  chat with it. Models from scratch get their chat template written into the Ollama Modelfile automatically.

## 7 · Design assistant

The assistant panel uses **the model set in Flintbox**, for example your local open-weight model. It sees the current design,
the hardware and the size advisor's numbers. It never recalculates these numbers itself; the program does that, so even
a small local model stays accurate.

When it suggests changes, an **Apply these changes** button merges them into the design.

## 8 · Model inspector

The **Inspector** (in the LLM Builder and in Flintbox LoRA; **Look inside** on a built model in *My models*) shows what
happens inside a language model. It is meant to make the workings of a model visible to anyone, not only to
specialists.

**Which models.**

| Source | Live view and attention | Weights |
|---|---|---|
| Built models (*My models*), downloaded Hugging Face models, any folder with `config.json` + safetensors | yes | yes |
| GGUF files: Flintbox engine models, Ollama models, any `.gguf` (split files and MoE models too, any quantization) | no | yes |

A GGUF file holds quantized weights for llama.cpp, so it cannot be run in PyTorch; its weights are dequantized for the
map. That is how even a 35B model fits: only the matrix you look at is read (big matrices are sampled row by row).
The live view loads the whole model into RAM, up to about 9B parameters.

**The layer strip.** Every layer from input (left) to output (right). The marker below a layer shows its kind
(attention, linear attention, other). After a run, the colour shows how strongly the layer's neurons reacted.

**Live view.** Type a sentence and press *Run*.
- The text is cut into tokens. Hover a token to see the three tokens the model expected next, and what actually came.
- For the chosen layer, a heat map of the FFN neurons: rows are your tokens, columns are neurons (the 128 most active,
  or all). Dark = quiet, green → yellow → orange = more and more active.
- The strip above it uses two channels per neuron: **colour** = how often it fired on this text (green: rarely, a
  specialist; orange: almost always), **brightness** = how strongly.
- Click a column to see that neuron's reaction to every token. If a neuron fires on the same kind of token across many
  sentences (a word ending, numbers, names…), you have found what it detects. In small models many neurons respond to
  several unrelated things (polysemantic neurons), so treat such labels as hints.

**Attention.** For a full-attention layer, one small token × token map per head: rows are the tokens that read, columns
the earlier tokens they read from (the future is masked, so the upper right is always empty). Each head gets a guess of
its role: *previous token*, *itself*, *first token (resting)*, *broad context* or *mixed*. Click a head to enlarge it
with token labels. Linear-attention layers (Gated DeltaNet in Qwen 3.5 / 3.6) keep a running memory instead of looking
back, so they have no attention map.

**Weights.** Every weight matrix of a layer (layer 0 also shows the embedding and the output head), as a block map of
the mean absolute weight, coloured from the weakest to the strongest blocks of that matrix, with a plain-language
description, statistics and a histogram of the values. Mixture-of-experts matrices let you pick the expert.

**How it runs.** A worker process in the training environment, **on the CPU only**, with half of the CPU threads, so it
never disturbs a training run on the GPU. It keeps the opened model in RAM and quits after 15 minutes of inactivity.
GGUF files are read with `gguf-py` from Flintbox's llama.cpp converter checkout (`~/.flintbox/tools/llama.cpp`), which the first
GGUF export downloads. Log: `~/.flintbox/logs/inspector.log`.

## Requirements

- Flintbox's training environment, the same one Flintbox LoRA uses (`~/.flintbox/train-env`; install it from the Builder or from
  Flintbox LoRA › Training).
- An NVIDIA GPU with CUDA. A CPU works for tiny tests only.
- git, which fetches llama.cpp's GGUF converter on first export, and Ollama if you want to run the result there.
- Disk space: teachers are downloaded to the Hugging Face cache, and the token file of a long run takes about 4 bytes per
  token. Choose a training folder on a big drive in *My models*.
