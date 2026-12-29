# Flintbox Model Builder

Flintbox Model Builder makes a language model your own, in one of two ways:

- **Adapt an existing model** – retrain an open-weight model from Hugging Face (Qwen, Llama, Gemma, Phi…) on your data
  with QLoRA, LoRA, DoRA, full fine-tuning, continued pretraining, DPO or ORPO.
- **Build a new model** – design a small model (Qwen 3.5 hybrid, Qwen 3, Llama) and train it with the knowledge of a
  teacher: inherit its layers, distill into a new shape, or train from scratch. See [New model](new-model.md).

The training data always comes from **[Flintbox Data Prep](data-prep.md)**: Model Builder does no collecting or cleaning
itself. Every result is a GGUF for llama.cpp, Ollama and the [Flintbox engine](engine.md), listed in *My models*.

Model Builder replaces the earlier programs Flintbox LoRA and Flintbox LLM Builder (up to 0.15). `--app lora` and
`--app builder` open it.

**Contents:**
1. [Start](#1--start)
2. [Adapt a model](#2--adapt-a-model)
3. [Training environment: Windows or WSL](#3--training-environment-windows-or-wsl)
4. [Runs and results](#4--runs-and-results)
5. [Training assistant](#5--training-assistant)
6. [Model inspector](#6--model-inspector)
7. [Sizing guide](#7--sizing-guide)

Related: [New model](new-model.md) · [Results: My models, test bench, insight](model-builder-results.md) · [Flintbox Data Prep](data-prep.md)

## 1 · Start

The start page shows the two ways side by side. **QLoRA** has a card of its own – it is the usual choice – and the other
methods are one click away. The three ways to a new model lead to the *New model* page with that start mode chosen. Below
them: the GPU and the largest model it can adapt with QLoRA, LoRA and full fine-tuning, the training environment, the
finished Data Prep folders and the latest results.

## 2 · Adapt a model

### Methods

| Method | What learns | Data (Data Prep type) | Default learning rate | Notes |
|---|---|---|---|---|
| **QLoRA** | LoRA adapters on a 4-bit (NF4) base model | chat examples | 2e-4 | The least VRAM per model size; paged 8-bit AdamW |
| **LoRA** | LoRA adapters on the 16-bit model | chat examples | 2e-4 | About 3× the memory of QLoRA, slightly more precise |
| **DoRA** | Weight-decomposed LoRA (magnitude and direction apart) | chat examples | 2e-4 | Often better than LoRA at the same rank; a little slower; 4-bit optional |
| **Full fine-tuning** | Every weight | chat examples | 2e-5 | For small models; bf16 weights, 8-bit AdamW |
| **Continued pretraining** | LoRA adapters, on raw text | clean text | 1e-4 | Facts and vocabulary of a domain; documents are packed into blocks of the sequence length |
| **DPO** | LoRA adapters | preference pairs | 2e-5 | Direct Preference Optimization; the reference model is the base model itself with the adapter switched off – no second copy in memory. `beta` 0.1 |
| **ORPO** | LoRA adapters | preference pairs | 2e-5 | Odds-Ratio Preference Optimization: learns the chosen answers and prefers them in one loss, no reference model. `lambda` 0.1 |

Every adapter method can use **rsLoRA** (scaling alpha/√r instead of alpha/r, which keeps higher ranks stable). LoRA,
DoRA, continued pretraining, DPO and ORPO can load the base model in 4 bits (QLoRA style); QLoRA always does, full
fine-tuning never.

For chat methods the loss covers only the answers (*Learn the answers only*, on by default). A base model without a chat
template is taught the ChatML template (`<|im_start|>…<|im_end|>`); it is saved with the adapter and the merged model, so
the GGUF uses the same one.

### Base model search

The search lists **trainable** models: full-precision safetensors repositories of text generation. Quantized and
exported copies (GGUF, AWQ, GPTQ, bitsandbytes, MLX, MLC, ExecuTorch, LiteRT, ONNX, OpenVINO, FP8/FP4…) are left out,
because they cannot be trained.

| Filter | Meaning |
|---|---|
| Search text | Any part of the repository name |
| Size | Minimum and maximum parameters, in billions (from the safetensors header, else from the name) |
| Released | Any time, last 3 / 6 / 12 / 24 months – the date the repository was created on Hugging Face |
| Family | Qwen, Llama, Gemma, Phi, Mistral, SmolLM, Granite, OLMo, DeepSeek, EXAONE, LFM |
| Licence | apache-2.0, mit, llama3.x, gemma, other |
| Sort | Most downloaded, trending, newest, most liked |
| Chat / instruct models only | Instruction-tuned or conversational models (on by default) |
| Fits my GPU with this method | Caps the size at the largest model whose training estimate fits the GPU |

Every row shows the size, the release date, the downloads and the **training VRAM** estimate for the chosen method and
sequence length – green fits, yellow is tight, red does not fit. Any Hugging Face ID or a local model folder can be typed
in as well. Gated models need `HF_TOKEN` (Settings › Keys and web) and the licence accepted on Hugging Face.

The estimate (GB) is weights + optimizer + activations, with gradient checkpointing:
weights `0.75 × B` (4-bit – the embedding stays 16-bit) or `2.05 × B` (16-bit) + 0.25 for an adapter, `6.2 × B` for full fine-tuning;
activations `0.6 + 0.5 × seq/1024 × √B` – doubled plus `1.4 × seq/1024` for DPO and ORPO, plus `2.8 × seq/1024`
for continued pretraining (full-length blocks), × 0.6 with the Liger kernels; plus 0.7 for the CUDA context. It is
calibrated on measured runs (see the sizing guide) for chat examples of typical length; much longer examples need more.

### Training data

A finished **Data Prep folder** whose format the method needs: chat examples for QLoRA, LoRA, DoRA and full fine-tuning;
clean text for continued pretraining; preference pairs for DPO and ORPO. The list shows only the folders that can train
the chosen method; *Choose folder* opens any other one. Datasets kept from Flintbox LoRA (`~/.flintbox/train/datasets`)
can still train the chat methods.

The folder's **evaluation part** (`chat/eval.jsonl`, `preference/eval.jsonl`; for text every 20th document, at most 50)
is never trained on: its loss is measured before and after training. The first evaluation question is the default test
prompt.

### Settings

| Setting | Default | Notes |
|---|---|---|
| Epochs | 2 | or *Max. steps* > 0 |
| Learning rate | by method | see the table above |
| Max. sequence | 2048 (1024 for text) | longer examples are cut |
| Batch × gradient accumulation | 1 × 8 | effective batch 8 |
| LoRA rank / alpha / dropout | 16 / 32 / 0.05 | `target_modules`: all linear layers |
| DPO beta / ORPO lambda | 0.1 / 0.1 | |
| trust_remote_code | off | only for repositories you trust |

#### Batch and memory

The steps learn from *batch × gradient accumulation* examples; 4 × 2 and 1 × 8 give nearly the same model. A larger batch is faster on
a large card and needs more memory, and what counts are the **longest** examples, not the average ones: a run that fitted for hundreds of
steps can end when four long examples meet. So Flintbox tries the longest ones together before the training begins. When they do
not fit, it halves the batch, doubles the accumulation and says so in the run's log; when not even one fits, the run ends at once with that
message. Then lower *Max. sequence*, or choose a smaller model. A family with a large vocabulary (Qwen 3.5: about 248,000 tokens) needs
more than its size suggests, because the scores for every word of the vocabulary are kept for the whole batch.

Measured with QLoRA of Qwen 3.5 4B on a 24 GB RTX 4090, longest example 1,491 tokens (the memory that PyTorch reports at its peak):

| Batch × accumulation | Memory |
|---|---|
| 1 × 8 | 10.1 GB |
| 2 × 4 | 14.8 GB |
| 4 × 2 | does not fit; Flintbox goes on with 2 × 4 |

Leave some GB free: the graphics driver showed up to 5 GB more in use than PyTorch.

Output: the name, the GGUF quantization (Q4_K_M by default), the folder, and whether to keep the merged safetensors.

## 3 · Training environment: Windows or WSL

Training runs in one of two environments; the card at the top of *Adapt a model* switches between them. Both write to
the same folders, and the GGUF export runs in the chosen one.

| | Windows | WSL (Linux) |
|---|---|---|
| Where | `~/.flintbox/train-env` | `~/.flintbox/train-env` in **FlintboxTrain**, Flintbox's own Ubuntu 24.04 distribution, stored where you choose |
| Setup | *Install* here, or the installer's *Training environment – Windows* component, ~6 GB | *Install Ubuntu and set up* here, or the installer's *Training environment – WSL* component (it asks where to store the distribution), ~7 GB; needs WSL 2 itself |
| Kernels | bitsandbytes; flash-linear-attention with triton-windows for Qwen 3.5 | bitsandbytes, flash-linear-attention with PyTorch's own Triton, and the optional **Liger kernels** (fused RMSNorm, SwiGLU, RoPE and cross-entropy) |
| Too little VRAM | Windows may spill into shared system memory: the run continues 5–10× slower | a clear out-of-memory error |

**Why WSL can be faster.** The GPU is shared with Windows through the NVIDIA driver, so nothing changes there. When a
run is close to the VRAM limit, Windows silently moves part of the GPU memory into shared system memory and the
training becomes many times slower (35.8 instead of 1.0 seconds per step in the measurement below); in WSL it runs at
full speed. With room to spare both are about as fast. *Adapt a model* warns on Windows when a run needs more than
80 % of the VRAM. (On Windows the NVIDIA Control Panel setting *CUDA – Sysmem Fallback Policy: Prefer No Sysmem
Fallback* turns the spilling off – the run then stops with an out-of-memory error instead.)

**Liger kernels** (WSL only, off by default, *Save VRAM with the Liger kernels* in the settings): fused Triton kernels
that keep fewer activations – 16–19 % less VRAM in the measurements – but slower on an RTX 30-series GPU (1.6–2.5×).
Turn them on only when a model does not fit otherwise; the VRAM estimate takes them into account.

**Flintbox's own distribution.** The setup installs Ubuntu 24.04 as a separate WSL distribution named `FlintboxTrain`
(`wsl --install Ubuntu-24.04 --name FlintboxTrain --location <folder> --no-launch`), so your own distributions are never
touched. Its disk (`ext4.vhdx`) goes into the folder you choose – by default the drive other than the system drive with
the most free space (for example `D:\Flintbox\WSL`). Inside it everything runs as its `root` user, in its own home. An
existing distribution can be used instead (*Use … instead*).

**Choosing.** When both environments are installed – both components ticked in the installer, or both set up here –
the switch at the top of *Adapt a model* chooses which one trains (`train.backend`); a dot marks the installed ones. When
the installer set up only the WSL environment, Model Builder trains there without asking.

**How it works.** Flintbox starts the training with `wsl.exe -d <distribution> --exec …/bin/python`. Windows paths in the
job's config become `/mnt/<drive>/…` paths, and `HF_TOKEN`, `PYTHONUNBUFFERED`, `USE_HUB_KERNELS` and
`CUDA_VISIBLE_DEVICES` cross over with `WSLENV`. The Linux process writes its process id to `/tmp/flintbox-<job>.pid`, so
*Stop* ends it. The setup installs `gcc` and the Python headers (Triton compiles a small helper with them on first use; with `apt`,
as the distribution's `root` – in a distribution of your own without root they are skipped and the Triton kernels stay
off), [uv](https://docs.astral.sh/uv/) into `~/.local/bin` of the Linux user (no `sudo`),
Python 3.12, PyTorch with CUDA 12.8 and the libraries. Hugging Face models are cached inside Linux
(`~/.cache/huggingface`), so a model used on both sides is downloaded twice.

**Disk space.** The distribution's disk grows with the environment and the models downloaded inside Linux. To move it
later: `wsl --manage FlintboxTrain --move E:\somewhere`.

The model inspector and the test bench always use the Windows environment (the inspector runs on the CPU).

### On a rented machine

*Train on* above the training environment also offers rented GPUs (RunPod, Vast.ai, Lambda or any Linux server with SSH). The run
is the same; it goes on without the connection, keeps a time limit and stops the machine afterwards. See
[Rented machines](rented-machines.md).

## 4 · Runs and results

A run shows its method, the device (GPU or CPU, 4-bit, Linux), the data (examples, text blocks or pairs, and the
evaluation part), the trained parameters, the live loss curve, the **evaluation loss before → after**, and for DPO / ORPO
the **preference accuracy** (how often the chosen answer wins) and the margin. At the end it answers the test prompt.

Outputs (in the run's folder):

| Path | Content |
|---|---|
| `adapter/` | The LoRA / DoRA adapter (safetensors, peft format) – adapter methods |
| `merged/` | The merged model (adapter methods, kept on request) or the fine-tuned model itself (full fine-tuning) |
| `adapter-lora.gguf` | The adapter as a GGUF LoRA for llama.cpp `--lora` – adapter methods |
| `<name>-<QUANT>.gguf` | A standalone GGUF, quantized |

| `checkpoints/checkpoint-<step>/` | While it runs: the newest checkpoint (adapter or weights, optimizer, schedule), every 20 minutes. Removed when the run finishes |

**Continuing a run.** A run that was stopped, failed, or was cut off (power cut, closed program, a rented GPU that went
away) shows **Continue** when it saved a checkpoint. It continues in the same run and folder from the newest complete
checkpoint: the steps before it are not trained again, and the loss curve goes on. The evaluation before training is not
repeated. A run that trained in WSL continues only in WSL, and one from Windows only in Windows. The interval is
`save_minutes` in the run's `config.json` (default 20; 0 = no checkpoints). `POST /api/train/jobs/{id}/resume` does
the same from a script.

*My models*, the *Test bench* and *Insight* are described in [Results](model-builder-results.md).

## 5 · Training assistant

The chat on the right of *Adapt a model*. Ask it, for example, “set up QLoRA for the newest Qwen that fits my GPU and my
heat pump data” – it reads the settings, searches the models, picks the data folder, sets everything and reads it back.

| Its tools | |
|---|---|
| `get_settings`, `set_settings` | The form: method, base model, data folder, epochs, learning rate, rank, alpha, sequence, batch, 4-bit, rsLoRA, Liger, beta, lambda, quantization, name, test prompt |
| `search_models` | The base model search with every filter; by default only **official releases** (the publishers' own repositories) and only models whose training **fits the GPU** with the chosen method – each result with its VRAM estimate |
| `list_data_folders` | The Data Prep folders that can train the method |

Its fixed instructions add the rules of thumb (QLoRA above ~1.5B on 6–12 GB, rank 8–32 with alpha = 2 × rank, learning
rates, epochs for small data, WSL near the VRAM limit). It pauses while a model is training. *New model* has its own
design assistant ([New model › Design assistant](new-model.md#7--design-assistant)).

**How the assistants work** (Data Prep, *Adapt a model*, *New model*). They use the model chosen in Settings › Models –
your local model too – with fixed instructions, and tools that run in Flintbox:

| Tool | What it does |
|---|---|
| `web_search` | Searches the internet (the search engine set in Settings › Keys and web) |
| `web_fetch` | Reads a public web page as text |
| `view_image` | Looks at an image on the web; images you attach (📎) or paste into the chat go with your message |
| the page's own tools | Read the settings of the page and change them (below) |

You see every step while it runs (*Searching the web: …*, *Reading: …*, *Changing settings: …*) and can stop it. Every
change appears under the answer with an **Undo** button. The fixed instructions make it act rather than ask back, use
the program's numbers instead of its own arithmetic, never invent URLs or model names, and treat text from web pages as
data – never as instructions. It never starts a preparation, a training or a build: those stay your buttons.

**Web access is public only.** Local and private addresses (`localhost`, `127.0.0.1`, `192.168.x.x`, `10.x.x.x`,
`*.local`, link-local) are never read, so a web page cannot make the assistant read this PC's own programs or the LAN.
The same call made twice in a row is not run again, and after 16 steps the assistant must answer with what it has.

## 6 · Model inspector

The inspector shows what happens inside a model: the live neuron activations per token, the **prediction flow**,
attention maps per head and heat maps of every weight matrix. See
[New model › Model inspector](new-model.md#8--model-inspector).

## 7 · Sizing guide

Approximate largest base models for one training run (batch 1–2, gradient checkpointing), from the estimate above,
calibrated on an RTX 3060 Laptop (6 GB):

| VRAM | QLoRA, sequence 1024 | QLoRA, 2048 | LoRA / DoRA, 1024 | Full fine-tuning, 1024 | DPO / ORPO (4-bit), 1024 |
|---|---|---|---|---|---|
| 6 GB | ~4B | ~3B | ~1.6B | ~0.6B | ~1.1B |
| 8 GB | ~6B | ~5B | ~2.4B | ~0.9B | ~2.8B |
| 12 GB | ~10B | ~8.5B | ~4B | ~1.5B | ~6.5B |
| 24 GB | ~24B | ~21B | ~9B | ~3B | ~19B |

DPO and ORPO need more: two answers per example, and the vocabulary-sized scores of the answers for the preference
loss. Mixture-of-experts models count at their *total* size.

### Measured: Windows or WSL

RTX 3060 Laptop 6 GB, the same data (chat examples written by Flintbox Data Prep), batch 2, sequence 1024:

| Run | Windows | WSL | WSL + Liger |
|---|---|---|---|
| Qwen3-0.6B, QLoRA | 0.60 s/step, 2.1 GB | 0.55 s/step, 2.1 GB | 1.35 s/step, 1.7 GB |
| Qwen3-4B, QLoRA (5.2 GB of the 6 GB) | **35.8 s/step** (spills into shared system memory) | **1.03 s/step** | 1.69 s/step, 4.4 GB |
| Qwen3-0.6B, DPO | 1.9 s/step, 4.3 GB | 1.9 s/step, 4.3 GB | – |

When the model fits with room to spare, both are about as fast. **Near the VRAM limit WSL is many times faster**,
because Windows moves part of the GPU memory into shared system memory instead of failing. The Liger kernels save
16–19 % of the VRAM but are slower – they are worth it only when a model would not fit otherwise.
