# Flintbox Model Builder – results: My models, test bench, insight

Flintbox LoRA is part of [Flintbox Model Builder](model-builder.md) since 0.16: adapting a model (methods, base model
search, data, settings, the training environment) is described there. This page covers what happens with the results:
the output files, *My models*, the test bench and insight.

- [Outputs](#outputs)
- [My models](#my-models)
- [Test bench](#test-bench)
- [Insight](#insight)
- [Model inspector](#model-inspector)

## Outputs

Each run writes into its output folder: the training folder you chose, or `~/.flintbox/train/jobs/<id>`.

| Path | Content |
|---|---|
| `adapter/` | The LoRA / DoRA adapter (safetensors, peft format) – adapter methods |
| `merged/` | Base model with the adapter merged in (safetensors), the input for GGUF conversion; for full fine-tuning the model itself |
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

- **Test sets** come from three places:
  - a **Data Prep folder**: its evaluation part, which no training sees (the folder is not changed). *All examples* also
    takes the training part, for a folder that none of the tested models was trained on;
  - a dataset: held-out items are removed from it, so the next training runs without them;
  - your own questions, with reference answers and required keywords.
- **A run** answers every item with every chosen variant:
  - the base model;
  - the adapters of one or more trainings, with one model load and adapter switching;
  - any connected model, for example the Ollama export.
- **Think before answering** is off at first: every model answers at once, which is quick and easy to compare. On, a model that can think
  gets up to 2,048 more tokens per answer for it; only the answer is scored. When the thoughts reach the limit, the question counts as not
  answered. Compare runs with the same setting only: a model often answers better after thinking, and takes several times as long.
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

The model inspector shows the live internals of a model: neuron activations per token, the prediction flow layer by
layer, attention maps per head, and weight heat maps of any matrix, including GGUF files of very large models. It runs
on the CPU in the training environment. See [New model › Model inspector](new-model.md#8--model-inspector).

## Sizing guide

See [Model Builder › Sizing guide](model-builder.md#7--sizing-guide).
