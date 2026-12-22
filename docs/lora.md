# Flintbox LoRA

Flintbox LoRA adapts existing open-weight models to your data with LoRA / QLoRA. It also measures what the training
changed, and writes every result as GGUF files that run in llama.cpp, Ollama or the Flintbox engine.

- [Training environment](#training-environment)
- [Choosing a base model](#choosing-a-base-model)
- [Datasets](#datasets)
- [Quick training](#quick-training)
- [Training parameters](#training-parameters)
- [Outputs](#outputs)
- [My models](#my-models)
- [Test bench](#test-bench)
- [Insight](#insight)
- [Model inspector](#model-inspector)
- [Sizing guide](#sizing-guide)

## Training environment

Training runs in an isolated Python 3.12 virtual environment, `~/.flintbox/train-env`, created with the
[uv](https://docs.astral.sh/uv/) that ships with Flintbox. It is a **one-time download of about 6 GB** (the CUDA variant;
the CPU variant is about 1 GB), and it is installed in one of two ways:

- **By the installer:** the *Training environment* component, part of the *Everything* setup type. It downloads
  after the files are copied and shows its progress in a console window. A setup without Flintbox LoRA and Flintbox LLM
  Builder does not need it and does not download it.
- **From the program:** *Install – NVIDIA GPU (~6 GB download)* in Flintbox LoRA › Training, or *Install training
  environment* in the LLM Builder.

The size is disk space and download, not GPU memory. The variant is chosen automatically by the installer (CUDA when
an NVIDIA driver is present) and by hand in the program:

| Variant | PyTorch | Extra |
|---|---|---|
| NVIDIA GPU | CUDA 12.8 wheels | bitsandbytes (4-bit and 8-bit) |
| CPU | CPU wheels | — |

Both variants install transformers, peft, accelerate, datasets, safetensors, sentencepiece, huggingface_hub and
protobuf. The LLM Builder adds flash-linear-attention and triton-windows when a Qwen 3.5 model needs them. The
environment is shared by Flintbox LoRA, the LLM Builder, the test bench and the model inspector.

Flintbox sets `USE_HUB_KERNELS=NO` for every child process. Without it, newer transformers versions download Triton-based
kernels while loading a model, and that fails on Windows.

## Choosing a base model

The base model picker searches Hugging Face for trainable models:
- safetensors checkpoints with a known architecture;
- sorted by downloads, likes or recency;
- filtered by parameter count.

A *fits* badge compares the model's estimated training memory with your GPU, so you can see what will run. Gated
models need `HF_TOKEN` (Settings › Secrets).

## Datasets

Datasets are JSONL files in `~/.flintbox/train/datasets/`, shared with the LLM Builder's chat fine-tuning.

| Source | How |
|---|---|
| Your conversations | Select Flintbox sessions; tool calls and tool results are kept, so the model learns your tool workflow |
| JSONL import | `messages` (OpenAI chat format), ShareGPT (`conversations` with `from` / `value`), Alpaca (`instruction`, `input`, `output`); converted to `messages` |
| From a knowledge base | The active model writes question–answer pairs from the chunks of a Flintbox RAG knowledge base (default: 2 pairs per chunk, up to 60 chunks) |
| From Flintbox Data Prep | Checked chat examples from web sites, files and knowledge bases: *Add to Flintbox LoRA datasets* in Data Prep ([data-prep.md](data-prep.md)) |
| Hugging Face | Any chat dataset, by repo id |

Every record ends up as `{"messages": [...]}`, optionally with `tools`. An optional system prompt can be put in front
of every example.

## Quick training

The quick wizard asks three questions and sets every parameter itself:
1. **Base model.** Models that fit your machine are suggested.
2. **Data.**
3. **Goal:**

| Goal | Epochs | LoRA r / α | Steps |
|---|---|---|---|
| Quick try | 2 | 8 / 16 | 60 |
| Normal (recommended) | 2 | 16 / 32 | by epochs |
| Thorough | 3 | 32 / 64 | by epochs |

The wizard also sets these:
- **4-bit loading:** on CUDA for models above 1.2B parameters.
- **Sequence length:** 2048 with ≥ 12 GB VRAM or a model ≤ 1.5B; 1024 otherwise.
- **Learning rate:** 3e-4 below 1B parameters, 2e-4 above.

## Training parameters

| Parameter | Default | Notes |
|---|---|---|
| `load_in_4bit` | on (CUDA) | QLoRA: NF4 weights with bf16/fp16 compute; paged 8-bit AdamW |
| `lora_r` / `lora_alpha` / `lora_dropout` | 16 / 32 / 0.05 | |
| `target_modules` | `all-linear` | Every linear layer except the output head |
| `learning_rate` | 2e-4 | |
| `epochs` | 2 | or `max_steps` > 0 |
| `batch_size` × `grad_accum` | 1 × 8 | effective batch 8 |
| `max_seq_len` | 2048 | longer examples are truncated |
| `assistant_only_loss` | on | the loss covers only the assistant's replies, not the prompts |
| `gradient_checkpointing` | on | trades compute for memory |
| `seed` | 42 | |
| `trust_remote_code` | off | turn on only for repositories you trust |

The training view shows a live loss chart and the log. When the run finishes, it generates an answer to a test prompt
with the trained adapter.

## Outputs

Each run writes into its output folder: the training folder you chose, or `~/.flintbox/train/jobs/<id>`.

| Path | Content |
|---|---|
| `adapter/` | The LoRA adapter (safetensors, peft format) |
| `merged/` | Base model with the LoRA merged in (safetensors), the input for GGUF conversion |
| `adapter-lora.gguf` | The adapter as a GGUF LoRA, for llama.cpp `--lora` |
| `<name>-<QUANT>.gguf` | A standalone GGUF of the merged model, quantized (Q4_K_M by default; Q5_K_M, Q6_K, Q8_0, F16) |

GGUF conversion uses llama.cpp's `convert_hf_to_gguf.py` and `convert_lora_to_gguf.py` (cloned on first use) and
`llama-quantize`. A failed export can be repeated from *My models* › **Export GGUF** without training again.

## My models

Every finished training is a model of its own. For each one you choose an engine:

| Engine | What runs |
|---|---|
| llama.cpp: standalone | The merged, quantized GGUF |
| llama.cpp: base + adapter | A shared quantized base-model GGUF (in `<training folder>/base-models`, or `~/.flintbox/models/gguf` without a training folder; reused by every run of that base) plus `adapter-lora.gguf`, with adjustable LoRA strength |
| Ollama | Imported with `ollama create` from the GGUF |

Nothing enters Flintbox's model picker by itself. *Add to Flintbox* and *Remove from Flintbox* work per engine. See
[Flintbox engine](engine.md).

## Test bench

The test bench measures what a training changed, on questions the model did not train on.

- **Test sets** are written by hand or split off a dataset. Held-out items are removed from training.
- **A run** answers every item with every chosen variant:
  - the base model;
  - the adapters of one or more trainings, with one model load and adapter switching;
  - any connected model, for example the Ollama export.
- **Scores per answer:**
  - token F1 and ROUGE-L against the reference;
  - keyword hits;
  - change from the base model's answer;
  - negative log-likelihood of the reference answer (local variants);
  - optionally an LLM judge (the active model).
- **Results:**
  - per-item win/loss against the base model;
  - word-level diff highlighting;
  - a chart across runs.

## Insight

Insight reads a model's structure from file headers, without downloading its weights. It works on:
- a Hugging Face repo (HTTP range requests);
- a local folder;
- a GGUF file;
- an Ollama model;
- a training run.

| Tab | Shows |
|---|---|
| Layers | Every layer by component: attention, linear attention / SSM, MLP, MoE experts and router, per-layer embeddings, multi-token prediction, norms. Colour by component or by quantization type; tensor list per layer |
| Quantization | Bits per weight by tensor type; the size of the other quantizations with a *fits* badge |
| Memory | Weights + KV cache for a chosen context, f16 / q8_0 KV, MoE CPU-offload advice with the matching llama.cpp flags |
| LoRA change | ‖ΔW‖ or relative change per layer × module, singular-value spectrum and effective rank, comparison of two runs by cosine similarity |
| Vector space | A knowledge base's embeddings projected to 2-D (PCA), a question's position and its nearest chunks |

## Model inspector

The model inspector shows the live internals of a model: neuron activations per token, attention maps per head, and
weight heat maps of any matrix, including GGUF files of very large models. It runs on the CPU in the training
environment. See [LLM Builder › Model inspector](llm-builder.md#8--model-inspector).

## Sizing guide

Approximate trainable sizes with QLoRA, batch 1, sequence 1024–2048, gradient checkpointing:

| VRAM | Base model |
|---|---|
| 6 GB | up to ~4B |
| 8 GB | up to ~7–8B |
| 12 GB | up to ~13–14B |
| 24 GB | up to ~32B |

MoE models are trained at their *total* parameter count. A 35B-A3B model does not fit a consumer GPU for training;
train a dense 1–4B relative instead, or use the same configuration on a rented GPU.
