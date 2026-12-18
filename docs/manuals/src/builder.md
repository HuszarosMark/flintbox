# About this manual

<p class="lead">Flintbox LLM Builder builds small language models of your own on your own PC. You choose how the model
starts, how big it is and what it learns from; the Builder estimates what your hardware can do, prepares the data,
trains the model and writes it as a GGUF file that runs in llama.cpp, Ollama and Flintbox.</p>

Recent small open models know a lot for their size, so the Builder reuses that knowledge: a **teacher** model (Qwen 3.5
or Qwen 3) passes it on through its layers, its output distribution or the text it writes.

!!! warning "Set your expectations"
    Small models are for experiments and narrow tasks. A 100–500 million parameter model can write fluent text in a
    narrow domain, but it will not be a general assistant. To change the behaviour of an existing, capable model, use
    *Flintbox LoRA* instead. The size advisor tells you honestly what your hardware can do.

!!! note "About the examples"
    The screenshots use demonstration data: a finished build called *pump-mini* (420 million parameters, inherited from
    *Qwen3.5-0.8B*) and the *Pump station handbook* knowledge base. The machine has an NVIDIA RTX 3060 Laptop GPU
    with 6 GB of video memory, so the hardware-dependent numbers are for that card.

# Getting started

## Requirements

- The Flintbox **training environment**, shared with Flintbox LoRA (`%USERPROFILE%\.flintbox\train-env`, a one-time
  download of about 6 GB). The installer adds it with the *Training environment* component; otherwise install it from
  the Builder page.
- An **NVIDIA GPU** with CUDA. The CPU is enough for tiny tests only.
- **Disk space** for the teacher (downloaded once to the Hugging Face cache), the training text (about 4 bytes per
  token) and the result. Choose a big drive in *My models*.

The GGUF converters ship with Flintbox; Ollama is only needed if you want to run the result in Ollama.

## The window

The **LLM Builder** page is one long form, read from top to bottom, with the **design assistant** on the right.

[[fig:builder-top|The top of the LLM Builder page: the hardware, the start modes and the design assistant.]]

| Section | You decide |
|---|---|
| **Hardware** | which GPU to plan for |
| **1 · How it starts** | inherit layers, distill, or from scratch – and the teacher |
| **2 · Size advisor** | the size, by the numbers your GPU allows |
| **3 · Architecture** | layers, width and heads (filled in by the advisor) |
| **4 · Training data** | files, knowledge bases, web sites, Hugging Face datasets |
| **5 · Training** | tokens, learning rate, distillation and speed settings |
| **6 · Output** | name, GGUF quantization, folder – and **Build** |
| **Builds** | running and finished builds |

The sidebar also has **My models** (the finished builds) and the **Inspector**.

## Hardware and *Plan for*

[[fig:builder-hardware|The detected GPU. *Plan for* sizes a model for another machine.|75%]]

The Builder detects your GPU, its video memory and its speed. With **Plan for** you can size a model for another
machine instead – pick a GPU from the list (RTX 30/40/50 series, laptop GPUs, T4, L4, A100, H100…) or type its VRAM
and bf16 TFLOPS. Every number below then follows that choice. All the numbers are estimates.

# Designing the model

## 1 · How it starts

[[fig:builder-start|The three start modes, the architecture and the teacher.]]

| Mode | What happens | Best for |
|---|---|---|
| **Inherit layers** | The new model keeps the teacher's width, tokenizer and its **most influential layers**, then is healed by distillation. | The most capable small model per training hour. |
| **Distill into a new model** | A new, randomly initialised model with **your own width, depth and heads**. It uses the teacher's tokenizer and learns to reproduce the teacher's output distribution. | A new shape, a dense model from a hybrid teacher, experiments. |
| **From scratch (mini)** | Its own small **tokenizer** trained on your text (4K–32K tokens), the Llama layout and random weights. | Truly tiny models of a few million parameters, full control. |

**How layers are chosen when inheriting.** The Builder runs the teacher on samples of your data and measures, for
every layer, how much it changes the hidden state (*block influence*, as in ShortGPT). Layers that change little are
dropped first; the first and the last blocks always stay. The cut model is damaged at first – the training afterwards
heals it, using the teacher's answers as targets (as in NVIDIA Minitron: prune, then distill).

### Architectures

| Architecture | Layers | Teachers |
|---|---|---|
| **Qwen 3.5 / 3.6 hybrid** (default) | Gated DeltaNet (linear attention) and gated full attention, 3:1, in blocks of 4. Long context with a small KV cache. | Qwen3.5-0.8B / 2B / 4B |
| **Qwen 3 (dense)** | Standard attention with QK-norm and grouped-query attention. Simple and widely supported. | Qwen3-0.6B / 1.7B |
| **Llama (mini)** | Standard attention, own tokenizer. Only for *From scratch*. | – |

Qwen 3.6 itself only exists as large models, too big to teach on a home GPU; it shares its architecture with Qwen 3.5,
so a hybrid Builder model is a "Qwen 3.6-type" model taught by a small Qwen 3.5.

!!! note "Why small models are not smaller"
    Qwen's tokenizer has about 248 000 tokens, and a model that learns from the teacher's outputs must use the same
    tokenizer. In a small model the embedding table is then a large share of all parameters – 60 % in the example below.
    That is why the smallest practical *inherit* and *distill* models are about 100–150 million parameters, while
    *from scratch* minis can be a few million.

## 2 · Size advisor

The advisor lists ready-made sizes for the chosen mode and teacher and evaluates your own design as well.

[[fig:builder-advisor|The size advisor for inheriting from Qwen3.5-0.8B on a 6 GB GPU, and the architecture fields below it.]]

| Column | Meaning |
|---|---|
| **Parameters** | Exact count, and the share of the embedding. |
| **VRAM need** | Weights, gradients, optimizer state, activations and the teacher. *fits*, *tight* or *too big* for the GPU. |
| **Recommended data** | Tokens to train on. From scratch: about 20 per parameter. Distill: about 60 % of that. Inherit: enough to heal, at least 50 million. |
| **Time** | The training compute divided by your GPU's measured throughput. |

**Use** copies a size into the architecture fields. The line **Your design** below the table always shows the numbers
for what is in the fields now.

In the example, *8 of 24 layers* is recommended: 420 million parameters, 4.4 GB of video memory (*fits*), 105 million
tokens, about 16 hours. *12 of 24 layers* would be stronger but *tight* on 6 GB and take about 22 hours.

## 3 · Architecture

The fields below the advisor hold the exact shape: **layers** (a multiple of 4 for the hybrid), **hidden size**, **FFN
size**, **attention heads**, **KV heads**, **head dim**, the linear-attention heads, the **vocabulary** and the
**context length**. When inheriting, only the number of layers is yours – the width is the teacher's. In *Distill* and
*From scratch* every field can be changed; the advisor recalculates as you type.

[[fig:builder-architecture|The architecture fields.]]

# Training data

## Sources

[[fig:builder-data|Section 4: the sources of the text the model learns from.]]

Any combination of:

- **Your files and folders** – txt, md, pdf, docx and source code, read the same way as in Flintbox RAG.
- **Knowledge bases (Flintbox RAG)** – the already extracted text of their documents and web sites.
- **Web sites** – paste an address; the site below it is crawled the way Flintbox RAG does it. Per site you choose the
  link depth and the most pages to read.
- **Hugging Face datasets** – streamed, so only as much as needed is downloaded. Each has a **weight**: weights 3 and 1
  give 75 % and 25 % of the text. Presets: FineWeb-Edu, TinyStories, Hungarian and English Wikipedia, Cosmopedia.
- **Documents written by the teacher** – before training, the teacher writes explanations of topics taken from your
  text. This is how a *From scratch* model can learn from a teacher.

**Chat fine-tuning** (optional, after the text phase) teaches the model to answer: choose a dataset from Flintbox LoRA
(the same formats). Only the answers are trained on; **Teacher answers per question** adds extra answers written by the
teacher.

## Data quality

[[fig:builder-quality|Cleaning, duplicate removal and the prepared data folder.|70%]]

| Option | Default | What it does |
|---|---|---|
| **Clean with rules** | on | Normalises characters and spacing, joins broken lines, removes cookie notices and menus, removes lines repeated on many pages of a site, drops too short, broken or table-like documents. |
| **Remove duplicates** | on | The same document twice, and long paragraphs that appeared elsewhere. |
| **Clean with the language model** | off | Your Flintbox model rewrites each web page (or all text) into clean running text, word for word. Thorough but slow: one model call per ~6 000 characters. |
| **Shortest document** | 200 characters | Shorter documents are dropped. |

## Preparing the data

**Prepare data** collects every source, cleans it and saves all the training text to a folder
(`%USERPROFILE%\.flintbox\train\prepared\<name>` by default) – one JSONL file per source type, the raw crawled pages,
and a `manifest.json` that says what was removed and why. The panel shows the number of documents and the estimated
tokens.

A build uses the folder when it is **ready and up to date**. Change a source or a setting and the panel says so; press
**Prepare again** – the language model's earlier answers come from a cache.

!!! tip "When to prepare"
    Model-based cleaning only happens here, because no language model may run while the model trains. With it on, the
    build waits until the data is prepared. Without it, preparing is optional – but it lets you check the text before
    spending a night on training.

# Training and output

## 5 · Training

[[fig:builder-training|Section 5: training settings.]]

| Setting | Meaning |
|---|---|
| **Training tokens** | How much text the model sees. The advisor's recommendation is a good start; fewer tokens finish sooner. |
| **Learning rate** | Step size. Inheriting halves it automatically. |
| **Distillation weight** (α) and temperature | With a teacher, the loss is α × the difference from the teacher's distribution + (1 − α) × the ordinary next-token loss. Defaults 0.7 and 2. |
| **Speed optimizer** | On by default. Before training it tries several micro-batch sizes, with and without activation checkpointing, and keeps the fastest that fits. The training result does not change. |
| **Layer-wise training** | Only a few randomly chosen layers learn at a time (as in LISA), so a bigger model fits in the same memory. It does not make training faster. |

If a step runs out of video memory, the Builder turns on checkpointing, shrinks the loss chunks, then halves the
micro-batch while doubling accumulation – the effective batch stays the same. The model is saved every 20 minutes.

## 6 · Output

[[fig:builder-output|Section 6: the name, the GGUF quantization, the folder and the *Build* button.]]

- **Name** – used for the folder and the file names.
- **GGUF quantization** – **Q8_0** by default, because tiny models lose a lot at 4 bits. F16, Q6_K, Q5_K_M and Q4_K_M
  are also available.
- **Save to** – the folder of the build. The result is `<folder>\<name>\model` (Hugging Face format) and
  `<folder>\<name>\<name>-Q8_0.gguf`.

Press **Build**. Like Flintbox LoRA, the Builder first frees the GPU: it stops Flintbox's own llama.cpp models, unloads
Ollama's models, and lists any other program still computing on the GPU, which you can close yourself, stop with **Stop it**, or ignore.

## Following a build

[[fig:builder-job|The finished *pump-mini* build: the kept layers, the speed trials, the loss curve and the files.|80%]]

| Part | Meaning |
|---|---|
| **Kept layers** | Which teacher layers were kept – here 0–3 and 20–23 of 24. |
| **Speed** | The micro-batch trials and the chosen setting – here batch 2 with checkpointing, about 2 000 tokens/s; batch 4 did not fit. |
| **Progress** | Step, tokens/s, video memory, the time left. |
| **Loss** | Total loss, and its two parts: cross-entropy (*ce*) and the distance from the teacher (*kl*). Both should fall and flatten. |
| **Files** | The GGUF and the Hugging Face folder; **Open in My models** to run the model. |

A stopped build can still be exported: *My models* › **Export GGUF**.

## Using the result

Finished builds appear in **My models**, with the same engines as LoRA trainings: Flintbox's **llama.cpp** engine or
**Ollama** (models built from scratch get their chat template in the Ollama Modelfile automatically). **Add to
Flintbox** puts the model in Flintbox's model picker.

[[fig:builder-mymodels|*pump-mini* in My models.]]

# The design assistant

The panel on the right uses **the model set in Flintbox** – for example your local model. It sees the current design,
the hardware and the advisor's numbers. It never calculates these numbers itself; the program does, so even a small
local model gives accurate figures. When it suggests changes, **Apply these changes** merges them into the form.

## Example: the best model in one night

Ask: `What is the best model I can train in one night?`

[[fig:builder-assistant|The design assistant's answer for a 6 GB GPU.|75%]]

The assistant notes that the current design (12 of 24 layers) needs about 22 hours, and suggests inheriting **8 of 24
layers** from Qwen3.5-0.8B (420 million parameters, 4.4 GB), about **45 million training tokens** (≈ 6.5 hours at
2 000 tokens/s) and Q8_0 for the GGUF. Apply the changes, check the advisor line, and press **Build** before you go to
bed.

Other good questions:

- `I want a Hungarian story-writer – which start mode?`
- `My data is 30 MB of manuals. How many tokens is that, and is it enough?`
- `Why is my model's embedding 60 % of its parameters?`

# Model inspector

The **Inspector** shows what happens inside a language model. Open it from the sidebar, or with **Look inside** on a
model in *My models*.

[[fig:builder-inspector|The Inspector. Choose a built model, a downloaded model, a GGUF file or a model folder.|70%]]

| Source | Live view and attention | Weights |
|---|---|---|
| Built models, downloaded Hugging Face models, folders with `config.json` and safetensors | yes | yes |
| GGUF files (Flintbox engine, Ollama, any `.gguf`, any quantization) | no | yes |

- **Layer strip.** Every layer from input to output; after a run, the colour shows how strongly each layer reacted.
- **Live view.** Type a sentence and press *Run*. Hover a token to see the three tokens the model expected next. For
  the chosen layer, a heat map shows which neurons react to which token; click a column to follow one neuron.
- **Attention.** One small map per head showing which earlier tokens each token reads, with a guess of the head's role.
  Linear-attention layers keep a running memory instead, so they have no map.
- **Weights.** Every weight matrix as a block map with statistics and a histogram.

The Inspector runs **on the CPU only**, so it never disturbs a build on the GPU. The live view handles models up to
about 9 billion parameters; the weight view handles any size, because it reads only the matrix you look at.

### Example: what did *pump-mini* learn?

Open *pump-mini*, type `The pump stops when the flow drops below` and press *Run*. Hover the last token: if training
worked, the expected next tokens are about the dry-run limit rather than random words. Compare with the teacher on the
same sentence.

# Troubleshooting

| Symptom | Cause and solution |
|---|---|
| *too big* in the advisor | Choose fewer layers, a smaller teacher, or turn on layer-wise training. |
| The build stops with *out of memory* | Another program uses the GPU – close it. Turn on the speed optimizer, or choose a smaller design. |
| The first steps are very slow | The fast kernels of the hybrid layers are being compiled; they are cached for the next build. |
| The build waits for the data | *Clean with the language model* is on: press **Prepare data** first. |
| The result writes nonsense | Too few training tokens for the size; train longer, choose *Inherit layers*, or a smaller design. |
| The GGUF is missing | The export failed or the build was stopped: *My models* › **Export GGUF**. |

Each build writes a log, shown at the bottom of the build view.

# Glossary

| Term | Meaning |
|---|---|
| **Block influence** | How much a layer changes the hidden state; low-influence layers are dropped when inheriting. |
| **Distillation** | Training a model to reproduce a teacher's output distribution (soft targets). |
| **Embedding** | The table that turns tokens into vectors; large when the vocabulary is large. |
| **GGUF** | The file format of llama.cpp and Ollama. |
| **Teacher** | The existing model the new one learns from. |
| **Token** | A piece of a word; models read and write tokens. |
| **Tokenizer** | Splits text into tokens; a model and its teacher must share it for distillation. |
| **VRAM** | The memory of the graphics card. |
