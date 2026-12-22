# About this manual

<p class="lead">Flintbox Model Builder makes a language model your own. Adapt an existing open-weight model to your data
– QLoRA is the usual way – or build a new small model with the knowledge of a teacher. Then test what changed, look
inside, and run the result in Flintbox, llama.cpp or Ollama.</p>

Model Builder covers the whole path from data to a running model:

1. **Adapt a model** – retrain a model from Hugging Face (Qwen, Llama, Gemma, Phi…) with QLoRA, LoRA, DoRA, full
   fine-tuning, continued pretraining, DPO or ORPO, on a folder made by Flintbox Data Prep.
2. **New model** – design a small model (Qwen 3.5 hybrid, Qwen 3 or Llama) and train it: inherit the best layers of a
   teacher, distill into a new shape, or start from scratch.
3. **My models** – every result is a model of its own: choose the engine that runs it and add it to Flintbox.
4. **Test bench** – the same questions to the base model and your trainings, with scores and a word-level diff.
5. **Insight** and **Inspector** – a model's structure, memory needs and what a training changed; and what happens
   inside a model while it reads a sentence.

Model Builder replaces the earlier programs Flintbox LoRA and Flintbox LLM Builder (up to version 0.15). Datasets and
trainings made with them are still listed and can still be used.

| Program | What it is for | Manual |
|---|---|---|
| **Flintbox** | The agent: chat with a model that can work on your files and tools | *Flintbox User Manual* |
| **Flintbox RAG** | Knowledge bases from your documents and websites, and a research chat | *Flintbox RAG User Manual* |
| **Flintbox Data Prep** | Training data from websites, documents and datasets | *Flintbox Data Prep User Manual* |
| **Flintbox Model Builder** | Adapting existing models and building new small ones | this manual |

!!! note "About the examples"
    The screenshots use demonstration data: a Data Prep folder **Pump station QA** with 48 chat examples about a
    fictional water pumping station, a finished QLoRA training **pump-assistant** on *Qwen/Qwen3-1.7B*, and a new model
    **pump-mini** inherited from *Qwen3.5-0.8B*. The GPU is an NVIDIA GeForce RTX 3060 Laptop GPU with 6 GB. The
    assistants' answers come from a scripted demo model. Your models, numbers and times will differ.

**Conventions.** Buttons and fields are written in **bold** or *italics* as they appear on screen. Text you type is
shown `like this`.

# Getting started

## What you need

- Flintbox Model Builder, installed with Flintbox (setup type *Everything*, or *Custom* with Model Builder).
- The **training environment**: PyTorch and the training libraries, about 6 GB, downloaded once. The setup type
  *Everything* downloads it; otherwise Model Builder offers an **Install** button (see *The training environment*).
- An **NVIDIA graphics card** with CUDA for real training. 6 GB of video memory (VRAM) is enough for QLoRA on models up
  to about 3–4B parameters. Without an NVIDIA GPU, training runs on the CPU – for tiny tests only.
- **Training data** prepared in Flintbox Data Prep (see the *Flintbox Data Prep User Manual*).
- Disk space: base models are downloaded from Hugging Face (a 4B model is about 8 GB), and every result has a GGUF.

## The start page

[[fig:mb-start|The start page: the two ways to a model of your own, the hardware, the training data and the latest
results.]]

The start page shows the two ways side by side:

- **Adapt an existing model.** The **QLoRA** card is the usual choice; the chips below it open the other methods.
  Each one opens *Adapt a model* with that method chosen.
- **Build a new model.** *Inherit layers*, *Distill into a new shape* and *From scratch (mini)* open *New model* with
  that start mode chosen.

Below them:

| Card | What it shows |
|---|---|
| **Hardware** | The GPU and its VRAM; where training runs (Windows or WSL) and whether that environment is ready; and the **largest model** your GPU can adapt with QLoRA, LoRA and full fine-tuning, from the program's memory estimate |
| **Training data** | The finished Data Prep folders, with their format and age; **Open Flintbox Data Prep** |
| **Latest results** | The last five trainings and builds, with their method, base model and whether the GGUF is ready |

The sidebar opens the pages of Model Builder; *Programs* at the bottom opens the other Flintbox programs.

## Your first QLoRA training in six steps

1. Prepare your data in Flintbox Data Prep with the training type **QLoRA**.
2. In Model Builder, click **QLoRA** on the start page.
3. Under **2 · Base model**, type `qwen3` and pick a model whose *Training VRAM* badge is green.
4. Under **3 · Training data**, choose your Data Prep folder.
5. Under **5 · Output**, give the result a **Name**.
6. Press **Start QLoRA**, and follow the run under **Runs**.

When it is done, open it in **My models**, set up an engine and press **Add to Flintbox** to chat with it.

# Adapt a model

[[fig:mb-adapt-top|*Adapt a model*: the steps in the middle, the training assistant on the right.]]

*Adapt a model* retrains an existing open-weight model on your data. The page has five numbered steps, a start bar,
the list of runs, and the training assistant on the right. Everything you set is remembered.

## The training environment

[[fig:mb-env|The training environment card: Windows is chosen and ready.]]

The card at the top says where training runs and whether that environment is ready:

| Part | Meaning |
|---|---|
| **Windows / WSL (Linux)** | Which environment trains. A dot marks an installed one. *WSL* is greyed out when WSL is not available on the PC. |
| Status badge | *ready*, *incomplete* (something is missing) or *not installed* |
| Details | PyTorch version, whether CUDA (the GPU) is used, whether 4-bit loading is available, and the environment's folder |
| **Install / Reinstall – NVIDIA GPU (~6 GB)** | Installs PyTorch with CUDA and the training libraries. The log appears under *Runs*. |
| **CPU only (~1 GB)** | A small environment without GPU support – for tests on a PC without an NVIDIA card. |
| ⟳ | Checks the environment again. |

### Windows or WSL?

[[fig:mb-env-wsl|WSL is chosen: Flintbox's own distribution *FlintboxTrain* is ready, with the Liger kernels.]]

Both environments train the same way and write to the same folders. With room to spare in the VRAM they are about as
fast. **Near the VRAM limit WSL is many times faster**: when a run needs almost all of the GPU's memory, Windows
silently moves part of it into shared system memory and the training slows down dramatically. Measured on an RTX 3060
with 6 GB, Qwen3-4B with QLoRA: **35.8 seconds per step on Windows, 1.0 second in WSL**.

When you choose WSL:

- If Flintbox's own Linux is not installed yet, you get **Install Ubuntu and set up – NVIDIA GPU (~7 GB)**: Ubuntu 24.04
  is installed as a separate WSL distribution called **FlintboxTrain**, in the folder you choose under *Store it in*
  (by default the roomiest drive that is not the system drive). Your other WSL distributions are not touched.
- If you already have other distributions, you can use one of them instead (*Use “…” instead*), and choose it under
  **Distribution**.
- **Check** starts the distribution and checks the environment inside it; **Set up / Reinstall** installs it.
- In WSL an extra switch appears under *Settings*: the **Liger kernels** (see *Settings*).

[[fig:mb-settings-wsl|In WSL, *4 · Settings* has one more switch: *Save VRAM with the Liger kernels*.]]

The test bench and the model inspector always use the Windows environment.

## 1 · Method

[[fig:mb-methods|The methods. Each card says what the method learns from and whether it trains an adapter or all the
weights.]]

| Method | What learns | Learns from | Default learning rate | Choose it when |
|---|---|---|---|---|
| **QLoRA** *(most used)* | A small adapter; the base model is loaded in 4 bits | chat examples | 2e-4 | The usual choice: the largest model your GPU can adapt |
| **LoRA** | A small adapter; the base model in 16 bits | chat examples | 2e-4 | Slightly more precise than QLoRA, needs about 3× the memory |
| **DoRA** | An adapter that learns the size and the direction of each weight apart | chat examples | 2e-4 | Often a bit better than LoRA at the same rank; a bit slower |
| **Full fine-tuning** | Every weight | chat examples | 2e-5 | Small models (up to ~0.5B on 6 GB, ~1.5B on 8 GB); the most capacity |
| **Continued pretraining** | An adapter, on plain text | clean text | 1e-4 | The model should learn the facts, names and vocabulary of a field |
| **DPO** | An adapter, on preference pairs | preference pairs | 2e-5 | Make the grounded answers more likely than the worse ones – after a chat fine-tuning |
| **ORPO** | An adapter; learns the answers and the preference in one pass | preference pairs | 2e-5 | Preference tuning without a separate fine-tuning step |

### What is an adapter?

LoRA and its relatives do not change the model's weights. They add a small set of new weights – the **adapter**, about
1 % of the model – next to the attention and feed-forward layers, and only those learn. The base model stays as it
was. That is why adapter training needs much less memory than full fine-tuning, and why one base model can carry
several adapters. After training, Model Builder **merges** the adapter into the base model to make a standalone GGUF,
and also keeps the adapter on its own.

### DPO and ORPO

Both learn from **preference pairs**: a question with a better (*chosen*) and a worse (*rejected*) answer, as Data
Prep writes them with *Preference tuning*.

- **DPO** compares the model with a reference – the base model itself (Model Builder switches the adapter off to get
  it, so no second copy is loaded). It pushes the chosen answers up and the rejected ones down. Run it on a model that
  is already fine-tuned for chat: train QLoRA first with **Also keep the merged weights** on, then choose that
  `merged` folder as the base model of the DPO run (*Folder…* under the model list).
- **ORPO** needs no reference and no separate fine-tuning: it learns the chosen answers and the preference together.

The run reports the **preference accuracy**: the share of pairs where the model already prefers the chosen answer.

Next to the methods, *New model* links to the other way: building a new small model.

## 2 · Base model

[[fig:mb-base|Searching for `qwen3` with *Official releases only* and *Fits my GPU with this method*. Each row shows the
training VRAM estimate for the chosen method.]]

The base model is the open-weight model you adapt. The search finds **trainable** models on Hugging Face: original
safetensors weights, text-only, without the quantized and exported copies (GGUF, AWQ, GPTQ, MLX, ExecuTorch…) that
cannot be trained.

| Filter | What it does |
|---|---|
| **Search** | Words of the model's name, for example `qwen3`, `gemma`, `llama 3.2`. |
| **size min – max B** | The size in billions of parameters, for example 1 to 4. |
| **released** | *any time*, *last 3 months*, *last 6 months*, *last year*, *last 2 years* – by the date the model appeared on Hugging Face. |
| **family** | Qwen, Llama, Gemma, Phi, Mistral, SmolLM, Granite, OLMo, DeepSeek, EXAONE, LFM. |
| **licence** | apache-2.0, mit, the Llama licences, gemma, other. Check the licence before you use a model commercially. |
| **sort** | *most downloaded*, *trending*, *newest*, *most liked*. |
| **Chat / instruct models only** | Hides base (pretrained-only) models. For an assistant, start from an instruct model. |
| **Fits my GPU with this method** | Hides models whose training estimate does not fit your VRAM with the chosen method and settings. The count line shows the largest size that fits. |
| **Official releases only** | Only the original publishers (Qwen, meta-llama, google, microsoft, mistralai, HuggingFaceTB, ibm-granite…), not the many re-uploads and fine-tunes of others. |

Each result shows its size, release date, downloads and the **Training VRAM** estimate as a badge:

| Badge | Meaning |
|---|---|
| green | fits with room to spare |
| yellow *tight* | fits only just – close other GPU programs, or train in WSL |
| red *too big* | does not fit; choose a smaller model, a shorter sequence, or another method |
| *CPU only* | no NVIDIA GPU was found |
| *gated* | the publisher requires you to accept a licence on Hugging Face; add your token as `HF_TOKEN` in *Settings › Keys* |

Below the list you can also type any **Hugging Face ID** or a **local model folder** (*Use*, *Folder…*) – for example
the `merged` folder of an earlier training. The line at the bottom repeats the chosen model, its size and the estimate.

!!! note "How the estimate is made"
    Weights (4-bit or 16-bit) + the adapter and its optimizer state + activations with gradient checkpointing + the
    CUDA context, calibrated on measured runs on an RTX 3060 Laptop GPU. It is an estimate: the real peak depends on
    the data and the model's architecture. Preference methods need more (two answers per example), continued
    pretraining too (every token is learned); a longer sequence needs more.

## 3 · Training data

[[fig:mb-data|The chosen Data Prep folder: its path, the number of chat examples and the model that wrote them.]]

The training data is always a folder made by **Flintbox Data Prep**. The list shows only the finished folders that
can train the chosen method: chat examples for QLoRA, LoRA, DoRA and full fine-tuning; text for continued pretraining;
preference pairs for DPO and ORPO.

| Control | What it does |
|---|---|
| **Data Prep folder** | The finished folders of this PC, with their size and age. |
| **Choose folder** | Any other Data Prep folder, for example one copied from another PC. A folder that is unfinished or holds the wrong format is refused with the reason. |
| **Open Flintbox Data Prep** | Starts Data Prep to prepare new data. |
| **Datasets kept from Flintbox LoRA** | Datasets made with the earlier Flintbox LoRA; used only when no folder is chosen (chat methods). |

[[fig:mb-data-dpo|With DPO chosen, only folders with preference pairs are offered.]]

If no folder fits the method yet, the card says which Data Prep training type to prepare.

## 4 · Settings

[[fig:mb-settings|The settings of QLoRA.]]

The defaults suit most runs. The settings that appear depend on the method.

| Setting | Default | What it does |
|---|---|---|
| **Epochs** | 2 | How many times the model goes through all the data. 1–3 is usual; with fewer than ~300 examples, 3. |
| **Learning rate** | by method | How big each learning step is. Lower is safer, higher learns faster but can make the model forget what it knew. |
| **Max. sequence (tokens)** | 2048 (1024 for continued pretraining) | Longer examples are cut. A shorter sequence needs less VRAM. |
| **Max. steps** | 0 | Stops after this many steps; 0 = run all the epochs. Good for a quick test. |
| **Batch** | 1 | Examples per step on the GPU. More needs more VRAM. |
| **Gradient accumulation** | 8 | Steps whose learning is added up before the weights change. *Batch × accumulation* is the effective batch (8 by default). |
| **LoRA rank (r)** | 16 | The adapter's capacity. 8–32 is usual; small data → small rank. |
| **LoRA alpha** | 32 | How strongly the adapter acts; usually 2 × rank. |
| **DPO beta** | 0.1 | DPO only: how far the model may move from the reference. Lower lets it move more. |
| **ORPO lambda** | 0.1 | ORPO only: the weight of the preference part of the loss. |
| **4-bit base model** | by method | LoRA, DoRA, continued pretraining, DPO and ORPO: load the base model in 4 bits, as QLoRA does – far less VRAM. QLoRA is always 4-bit, full fine-tuning never. |
| **rsLoRA** | off | Scales the adapter by alpha / √r instead of alpha / r, which keeps higher ranks (64+) stable. |
| **Learn the answers only** | on | Chat methods: the model learns to write the answers, not to repeat the questions and the system message. Leave it on. |
| **trust_remote_code** | off | Lets a model repository run its own Python code. Only for models from publishers you trust. |
| **Save VRAM with the Liger kernels** | off | WSL only: fused kernels that save 16–19 % VRAM but are 1.6–2.5× slower (measured on an RTX 3060 6 GB). Turn it on only when a model does not fit otherwise. |
| **Test prompt at the end** | the first evaluation question | After training, the model answers this question; the answer is shown on the run. |

[[fig:mb-settings-dpo|DPO adds *DPO beta* and offers 4-bit loading; there is no *Learn the answers only*, because
preference pairs always compare answers.]]

Fixed choices, for the curious: the adapter is attached to every linear layer, with a dropout of 0.05; the learning
rate follows a cosine curve after a warm-up of 5 % of the steps; runs with a 4-bit base model use the paged 8-bit
AdamW optimizer, full fine-tuning the 8-bit AdamW when available, the others the standard AdamW; gradient
checkpointing is on. A base model without a chat template is taught
the widely understood ChatML template, which is saved with the result.

## 5 · Output

[[fig:mb-output|The output settings.]]

| Setting | Default | What it does |
|---|---|---|
| **Name** | flintbox-model | The name of the result and its files. |
| **GGUF quantization** | Q4_K_M | How the standalone GGUF is compressed: *Q4_K_M* (~4.8 bits per weight, the usual choice), *Q5_K_M*, *Q6_K*, *Q8_0* (nearly lossless), *F16* (not compressed). |
| **Save to** | `~/.flintbox/train/jobs` | The folder for the results; every training gets its own subfolder. Choose a large drive. |
| **Also keep the merged weights** | off | Keeps the base model with the adapter merged in (safetensors) – needed if you want to train further on it, for example DPO after QLoRA. It is as large as the base model in 16 bits. |

## Starting a run

[[fig:mb-go|The start bar.]]

**Start QLoRA** (the button names the method) is available once a base model and the training data are chosen; the
line next to it says what is missing. Two notes may appear below it:

- **This run needs ~X GB of the Y GB** – on Windows, when the estimate is above 80 % of the VRAM: near the limit
  Windows spills into shared system memory and training gets many times slower. Train in WSL, or turn off
  *CUDA – Sysmem Fallback Policy* in the NVIDIA Control Panel.
- **These programs are using the GPU now** – other programs holding GPU memory. The training shares the memory with
  them; close them for the most room.

## Following a run

[[fig:mb-job|A finished QLoRA run.]]

Click a run under **Runs** to see it. While it runs, the view updates every few seconds and **Stop** ends it.

| Line | Meaning |
|---|---|
| **Base model**, **Device** | The model, the GPU, and whether 4-bit loading and Linux (WSL) were used |
| **Data** | Training examples (or text blocks, or pairs), their average length in tokens, and how many are kept for evaluation |
| **Trained parameters** | The size of the adapter, and its share of the model (here 17.4 million, 1 %) |
| **Progress** | Step, current loss, VRAM used; for DPO and ORPO also the preference accuracy and the margin |
| **Evaluation loss** | The loss on the evaluation examples **before → after** training: on questions the model never learned from |
| **Loss curve** | How wrong the model still is on the training data, step by step |
| **Test answer** | The model's answer to the test prompt after training |
| **Result** | The folder, the standalone GGUF and the LoRA adapter |
| **Log** | Everything the training printed |

### Reading the numbers

- The **loss curve** should fall and then flatten. Typical end values for chat data are 0.3–1.0.
- The **evaluation loss** is the honest number: it should fall clearly. If the training loss keeps falling but the
  evaluation loss rises again, the model memorises the examples (**overfitting**): use fewer epochs, a smaller rank or
  more data.
- A loss that **stays high** means very varied data or a too low learning rate: train longer.
- A loss that drops to **almost 0** means memorising: check with the test bench whether it still answers new questions
  well.

The buttons lead on: **Test bench: what changed?** and **Insight: which layers changed?** open those pages with this
run selected, and **Open in My models** sets it up to run.

### What a run produces

| File | Content |
|---|---|
| `adapter/` | The adapter in safetensors (PEFT format), for Python tools |
| `adapter-lora.gguf` | The adapter as a GGUF LoRA for llama.cpp's `--lora` |
| `<name>-<QUANT>.gguf` | The standalone model: base and adapter merged and quantized |
| `merged/` | Only with *Also keep the merged weights*, or for full fine-tuning (where it is the model itself) |

The GGUF export uses llama.cpp's converters, which ship with Flintbox. If it fails (a full disk, a brand-new
architecture), the run stays *done*, the error is shown, and **My models** offers **Retry GGUF export** – the training
does not have to run again.

## The training assistant

[[fig:mb-assistant|The training assistant set up a QLoRA run: every change is listed with an *Undo* button.]]

The training assistant is a chat with **your Flintbox model**, with fixed instructions for this page. It reads and
changes the settings (method, base model, data folder, epochs, rank…), searches base models with the same filters and
the same VRAM estimate as the page, lists your Data Prep folders, reads the web (model cards, papers) and looks at
images. It uses the program's numbers – GPU memory, estimates, data counts – instead of inventing its own.

Ask, for example:

- `Which method and base model fit my GPU for a Hungarian support assistant?`
- `Set up QLoRA for the newest Qwen around 4B and my pump station data.`
- `Is 2 epochs enough for 400 examples?`

Every change is listed under the answer with **Undo**. The assistant **never starts the training** – that is your
button – and it pauses while a model trains, because the GPU then belongs to the training.

# New model

[[fig:mb-new-top|*New model*: the hardware at the top, then the six steps; the design assistant on the right.]]

*New model* builds a **small language model** on your PC: you choose how it starts, how big it is and what it learns
from. The result is one GGUF that runs in Flintbox, llama.cpp and Ollama.

!!! warning "Set your expectations"
    Small models are for narrow tasks and experiments. A 100–500M-parameter model can write fluent text in a narrow
    field, but it will not be a general assistant. If you want a capable assistant, **adapt** an existing model instead.
    The size advisor tells you honestly what your hardware can do in what time.

## Hardware

[[fig:mb-new-hardware|The hardware card.]]

The card shows the detected GPU and memory, and whether the training environment is ready. **Plan for** lets you size
a model for another machine: pick a GPU from the list (RTX 30, 40 and 50 series, laptop parts, T4, L4, A100, H100…) or
*Custom…* with its VRAM and bf16 TFLOPS. All the numbers on the page then refer to that GPU.

## 1 · How it starts

[[fig:mb-new-start|The three start modes, the architecture and the teacher.]]

Recent small open models know a lot for their size, so New model reuses that knowledge: a **teacher** model passes it
on through its layers, its output distribution or its writing.

| Start mode | What happens | Best for |
|---|---|---|
| **Inherit layers** | The new model keeps the teacher's width, tokenizer and its **most influential layers**, then is healed by training with the teacher. | The most capable small model per training hour |
| **Distill into a new shape** | A new, randomly initialised model with **your own** width, depth and heads, using the teacher's tokenizer, learns to reproduce the teacher's output distribution. | A new shape, experiments |
| **From scratch (mini)** | Its own tokenizer, trained on your text (4K–32K tokens), the Llama layout and random weights. The teacher can only write extra text before training. | Truly tiny models of a few million parameters, full control |

**How the layers are chosen when inheriting.** The program runs the teacher on samples of your data and measures how
much each layer changes the hidden state (*block influence*, the ShortGPT method). The layers that change it least are
dropped first; the first and the last always stay. In the Qwen 3.5 hybrid, layers come in blocks of 4 (3 linear
attention + 1 full attention) and are kept or dropped as whole blocks, so the result still runs in llama.cpp and Ollama.

| Field | Meaning |
|---|---|
| **Architecture** | *Qwen 3.5 / 3.6 hybrid* (Gated DeltaNet + full attention, 3:1 – small KV cache for long contexts; teachers Qwen3.5-0.8B / 2B / 4B), *Qwen 3 (dense)* (standard attention; teachers Qwen3-0.6B / 1.7B), or *Llama (mini)* (only for *From scratch*). |
| **Teacher model** | The model whose knowledge is used. Downloaded from Hugging Face on first use. For *From scratch* it is optional and only writes extra text. |

## 2 · Size advisor

[[fig:mb-new-advisor|The size advisor for the current design on a 6 GB GPU.]]

The advisor lists ready-made sizes for the chosen start mode and architecture and evaluates your own design:

| Column | Meaning |
|---|---|
| **Size** | The preset's name; *recommended* marks the best one that fits |
| **Parameters** | The parameter count, and the share of the embedding (with a large vocabulary it is a big part of a small model) |
| **VRAM need** | With a badge: fits, tight, does not fit |
| **Recommended data** | Tokens to train on: about 20 per parameter from scratch, about 12 when distilling, and only enough to heal when inheriting (at least 50M) |
| **Time** | The estimated training time for the recommended data on this GPU |
| **Use** | Copies the preset's sizes into *3 · Architecture* |

**Your design** sums up the current design: parameters, VRAM, the token count and the hours. When it does not fit, the
advisor says what to try: layer-wise training, a shorter sequence, a smaller batch, fewer layers or a smaller size.
All the times are estimates, calibrated on real builds.

## 3 · Architecture

[[fig:mb-new-architecture|The architecture of an inherited model: only the number of layers can be changed.]]

| Field | Meaning |
|---|---|
| **Layers** | The depth. When inheriting: how many of the teacher's layers stay (a multiple of 4 for Qwen 3.5). |
| **Hidden size** | The width of the model. |
| **FFN size** | The width of the feed-forward layers. |
| **Attention heads**, **KV heads**, **Head dim** | The attention layout (KV heads < heads: grouped-query attention, a smaller KV cache). |
| **Linear key / value heads**, **Linear head dim** | Qwen 3.5 only: the linear-attention layers. |
| **Vocabulary** | The teacher's when it has a teacher; your own tokenizer's size from scratch. |
| **Context length** | The longest text the model handles. |

When inheriting, the width comes from the teacher and cannot be changed – only the number of layers.

## 4 · Training data

[[fig:mb-new-data|The training data of a new model.]]

| Field | Meaning |
|---|---|
| **Data Prep folder** | The text to learn the language and knowledge from – any finished Data Prep folder (every folder holds text). |
| **Chat fine-tuning dataset** | Optional, after the text phase: a dataset kept from Flintbox LoRA. Only the answers are learned. |
| **Documents written by the teacher** | Before training, the teacher writes explanations of topics taken from your text, which join the data (sequence-level distillation). 0 = off. The way a *from scratch* model can learn from a teacher. |
| **Teacher answers per question** | Extra answers the teacher writes to the fine-tuning questions (0–4). |

## 5 · Training

[[fig:mb-new-training|The training settings.]]

| Setting | What it does |
|---|---|
| **Training tokens** | How much text to train on; 0 = the advisor's recommendation. The hint shows the time. |
| **Sequence length** | Tokens per training example. |
| **Batch size**, **Gradient accumulation** | As in *Adapt a model*; the effective batch is their product. |
| **Learning rate** | Halved automatically when inheriting. |
| **Fine-tuning epochs** | Passes over the chat fine-tuning dataset. |
| **Distillation weight** | How much the teacher's distribution counts against plain next-token learning (default 0.7; 0 = no distillation). |
| **Distillation temperature** | How soft the teacher's distribution is made (default 2). |
| **Train the embedding** | Off by default when inheriting: the inherited embedding stays frozen and shared with the teacher, which saves VRAM. |
| **8-bit optimizer** | Less VRAM for the optimizer state. |
| **Speed optimizer** | On by default: tries a few batch sizes for some steps and keeps the fastest that fits, uses activation checkpointing only when needed, and sizes the loss computation for the vocabulary. The effective batch – and so the result – does not change. |
| **Layer-wise training** | Only *N* random layers learn at a time, a new set every *K* steps (like LISA). A bigger model fits in the same VRAM; it is **not** faster. |

When a step does not fit in the VRAM, the training turns on checkpointing, makes the loss chunks smaller and halves the
micro-batch (doubling the accumulation, so the result stays the same) by itself. The model is saved every 20 minutes;
a stopped build can still be exported from *My models*.

## 6 · Output and building

[[fig:mb-new-output|The output of a new model.]]

| Setting | What it does |
|---|---|
| **Name** | The name of the result. |
| **GGUF quantization** | **Q8_0** by default – tiny models lose a lot at 4 bits. F16, Q6_K, Q5_K_M and Q4_K_M are also available. |
| **Save to** | The folder for the result. |

**Build the model** starts. A local LLM must not share the GPU with the training: Flintbox stops its own llama.cpp
engines and unloads the Ollama models first. If other programs are still computing on the GPU, a dialog lists them:
close them and press **Check again**, press **Stop it** (with a confirmation – unsaved work in that program is lost),
or **Start anyway**.

[[fig:mb-new-job|A finished build: the inherited layers, the speed optimizer's choice, the loss curve with its phases.]]

The build view shows the design, the parameter count, which layers were inherited, the speed optimizer's choice with
its trials, and the progress: phase, step, loss (with its cross-entropy and distillation parts), tokens per second, VRAM
and the time left.

## The design assistant

[[fig:mb-new-assistant|The design assistant answers *What is the best model I can train in one night?* with the size
advisor's numbers.]]

Like the training assistant, but for the design: it reads and changes the start mode, architecture, teacher, sizes,
training settings and the data folder, and it asks the size advisor for its numbers. Give it a time limit – *in one
night*, *in 10 hours* – and the advisor itself works out which sizes finish in time and how many tokens each reaches,
so the answer does not depend on the model's arithmetic. It never starts the build.

# My models

[[fig:mb-mymodels|*My models*: every training and build with its files and engines.]]

Every finished training and build is a model of its own. Each card shows its base model (or how it was built), its
folder with **Open**, and its files with their sizes. **Folder for new models › Change** sets where new results go.

For each model you choose an **engine** with **Set up**:

| Engine | What runs | When to choose it |
|---|---|---|
| **llama.cpp · standalone GGUF** | The merged, quantized GGUF on Flintbox's own llama.cpp engine | The simplest: one file |
| **llama.cpp · base model + LoRA** | A shared, quantized GGUF of the base model with the small adapter on top; the adapter strength can be tuned. Choose the base model's quantization next to *Set up*. | Several trainings of the same base model, or comparing adapter strengths |
| **Ollama** | The GGUF imported into Ollama (`ollama create`) | You already use Ollama, or want the model in other tools (shown only when Ollama is installed) |

A model enters Flintbox's model picker **only** when you press **Add to Flintbox** for an engine; **Remove from
Flintbox** takes it out again, and 🗑 removes the engine setup (the files stay). **Evaluate** and **Insight** open those
pages for the model; **Look inside** (built models) opens it in the Inspector.

### Example: chatting with *pump-assistant*

1. *My models* › *pump-assistant* › **llama.cpp · standalone GGUF** › **Set up**.
2. **Add to Flintbox**.
3. In Flintbox, choose *llama.cpp · pump-assistant* in the model picker and ask `How long may a pump run below the
   dry-run flow?`

# The test bench

[[fig:mb-evals|The test bench: test sets on the left, a set with the form for a new run.]]

The test bench measures what a training changed: the base model and one or more trainings – and any connected model –
answer the same questions.

## Test sets

**New test set** makes one:

- **From a dataset** – takes questions from a dataset kept from Flintbox LoRA. With **Hold out from training** on
  (recommended), those examples are removed from the dataset, so you measure the model on questions it has not seen.
- **Manually** – one question per line; a reference answer follows a tab or ` || `, for example
  `What is the notice period? || 60 days`.

*Edit questions* changes a set later: the question, a **reference answer** and **required keywords** for each item.

!!! tip "Data Prep folders measure themselves"
    A Data Prep folder keeps its own evaluation part, and every run measures it before and after training (*Evaluation
    loss*). The test bench adds what a single number cannot: the answers themselves, side by side.

## Running a test

| Choice | Meaning |
|---|---|
| **Trained models (LoRA)** | One or more trainings of the **same** base model. They are tested with one model load, switching adapters. |
| **Include the base model** | The untrained model, for comparison. Recommended. Its ID is filled in from the trainings. |
| **Connected models** | Any model from *Settings › Models* – for example the Ollama export of a training, or a larger model as a yardstick. |
| **Max. answer length** | Tokens per answer (default 256). |
| **Judge** | The active chat model scores every answer from 1 to 10. **Judge** on a finished run adds it later. |

## Reading the results

[[fig:mb-eval-run|A run: the scores per model and the answers per question, with the words that changed compared with
the base model highlighted.]]

| Column | Meaning |
|---|---|
| **Judge** | The judge's score as a percentage |
| **Match** | Word overlap with the reference answer (token F1) |
| **ROUGE-L** | The longest common word sequence with the reference |
| **Keywords** | The share of the required keywords that appear |
| **Ref. perplexity** | How natural the reference answer is to the model – lower is better (local models only) |
| **Change** | How much the answer differs from the base model's |
| **Length**, **Time** | Average answer length and time |
| **vs. base** | Questions won / lost / tied against the base model |

The best value of each column is marked. Below the table every question is listed with all the answers side by side;
for the model chosen under *Difference from the base model*, new words are green and dropped words struck through.
With two or more runs on a set, a chart shows how the scores changed from run to run.

!!! tip "Trust the comparison, not one number"
    Automatic scores reward word overlap. Read a few answers yourself, and use the judge for open-ended questions.

# Insight

[[fig:mb-insight-model|Insight for *Qwen/Qwen3-1.7B*: architecture, size, the share of each component, and the layers.]]

Insight shows a model's structure from the headers of its files – **without downloading its weights**. Enter a Hugging
Face ID, a GGUF file, an Ollama model, a local folder or one of your trainings, and press **Analyze**.

| Tab | Shows |
|---|---|
| **Layers** | Every layer by component – attention, linear attention, MLP, the experts of mixture-of-experts models and more – coloured by component or by quantization. Click a layer to see its tensors. |
| **Quantization** | Bits per weight, and the file size of other quantizations with a *fits* badge for your GPU. |
| **Memory** | The weights plus the KV cache at a chosen context length, with llama.cpp settings for moving experts to the CPU. |
| **LoRA change** | For a training: how much each layer and module changed, the singular-value spectrum and effective rank, and a comparison of two trainings. |
| **Vector space** | A knowledge base's embeddings projected onto a plane, and where a question lands. |

### Example: will a model fit?

Analyze `Qwen/Qwen3-14B`, open **Memory**, set the context to 16 384 tokens and the KV cache to *q8_0*. The total shows
whether it fits in 6 GB, and how much would run from system memory.

[[fig:mb-vector-space|The vector space of the *Pump station handbook*: every dot is a passage, ⊕ is the question, and
below are the nearest passages.]]

# The Inspector

[[fig:mb-inspector|The Inspector before a model is chosen.]]

The Inspector shows what happens inside a language model while it reads a sentence. Open a model: one of your built
models, a downloaded Hugging Face model, a folder, or any GGUF file (*GGUF file…*, *Model folder…*).

| View | What it shows |
|---|---|
| **Layer strip** | Every layer from input to output, as bars as tall as the layer's parameter count; after a run, coloured by how strongly its neurons reacted. *Step through the layers* walks through them. |
| **Live view** | Type a sentence and press *Run*. For the chosen layer, a heat map of the most active neurons per token; hover a token to see the three tokens the model expected next. Click a neuron to see its reaction to every token. |
| **Prediction flow** | The *logit lens*: what the model would answer if it stopped after each layer. Early layers guess something generic; somewhere in the middle the right kind of word appears, and the top layers grow sure of it. *Play from the bottom* reveals it layer by layer. |
| **Attention** | For full-attention layers, one small map per head of which earlier tokens each token reads, with a guess of the head's role (*previous token*, *first token*, *broad context*…). |
| **Weights** | Any weight matrix as a map, with statistics and a histogram – also of GGUF files of very large models, because only the matrix you look at is read. |

The Inspector runs **on the CPU** in the training environment, with half of the CPU threads, so it never disturbs a
training on the GPU. The live view handles models up to about 9B parameters; the weight view any size.

# Sizing guide

Rough limits for **QLoRA** (batch 1, sequence 2048), from the program's estimate. A sequence of 1024 tokens leaves room
for a somewhat larger model.

| Video memory | Largest base model |
|---|---|
| 6 GB | about 3B parameters (4B with a 1024-token sequence, near the limit: train in WSL) |
| 8 GB | about 4–5B |
| 12 GB | about 8B |
| 16 GB | about 12B |
| 24 GB | about 20B |

LoRA needs about three times the memory of QLoRA for the weights; full fine-tuning about eight times. Mixture-of-experts
models are trained at their **total** size: a 35B-A3B model does not fit a consumer card for training – train a dense
1–4B relative instead. The start page shows the limits for your own GPU.

# Troubleshooting

| Symptom | Cause and solution |
|---|---|
| *Training environment not installed* | Install it in *Adapt a model* › *Training environment* (about 6 GB). |
| *Choose the training data* | No Data Prep folder is chosen, or none fits the method. Prepare one in Data Prep with the matching training type. |
| *This folder holds …, which cannot train …* | The folder's format does not fit the method (for example chat examples for DPO). |
| *CUDA out of memory* | A smaller base model, 4-bit loading, a shorter *Max. sequence*, or close other programs using the GPU. In WSL, the Liger kernels save 16–19 %. |
| Training is very slow | The run does not fit and Windows uses shared system memory. Train in WSL, or use a smaller model or sequence. |
| The loss does not fall | Learning rate too low or very varied data; train longer, or check the data with *Look at examples* in Data Prep. |
| The model repeats itself or rambles | Overfitting: fewer epochs, a smaller rank, more data. |
| *GGUF export failed* | Check the disk space; *My models* › **Retry GGUF export**. |
| A gated model cannot be downloaded | Accept its licence on Hugging Face and set `HF_TOKEN` in *Settings › Keys*. |
| WSL: *wsl --install failed* | WSL itself is not enabled: in an administrator PowerShell run `wsl --install --no-distribution`, restart Windows, try again. |
| WSL: *no GPU seen* | Update the NVIDIA driver in Windows (not inside Linux). |
| *The assistant is paused while a model is training* | The GPU belongs to the training; ask again when it is done. |

Every run writes a log (shown on the run) and keeps its files in its folder, which **Open** shows in Explorer.

# Glossary

| Term | Meaning |
|---|---|
| **Adapter** | The small set of weights LoRA-type methods train; it is added to the frozen base model. |
| **Base model** | The existing model that is adapted. |
| **Distillation** | Training a model to reproduce a teacher model's output distribution. |
| **DoRA** | Weight-decomposed LoRA: learns the size and the direction of each weight apart. |
| **DPO / ORPO** | Preference tuning methods that learn from pairs of a better and a worse answer. |
| **Epoch** | One pass through all the training data. |
| **Evaluation loss** | The loss on examples kept out of training – how well the model does on questions it has not seen. |
| **GGUF** | The model file format of llama.cpp and Ollama. |
| **Learning rate** | How big each training step is. |
| **Loss** | How wrong the model is on the training examples; training lowers it. |
| **LoRA rank (r)** | The capacity of the adapter. |
| **Overfitting** | Memorising the training examples instead of learning from them. |
| **QLoRA** | LoRA with the base model loaded in 4 bits. |
| **Quantization** | Storing weights with fewer bits (Q4_K_M ≈ 4.8 bits) so a model is smaller and faster. |
| **Teacher** | The existing model whose knowledge a new model inherits or learns. |
| **VRAM** | The memory of the graphics card. |
| **WSL** | Windows Subsystem for Linux: Linux inside Windows, with access to the GPU. |
