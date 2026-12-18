# Flintbox engine

The Flintbox engine runs GGUF models with llama.cpp's `llama-server`, and registers each one as an OpenAI-compatible
model in Flintbox. It is the default runtime for models trained in Flintbox LoRA and built in the LLM Builder, and it can
run any downloaded GGUF.

## Finding llama-server

Flintbox looks for `llama-server` in this order, and uses the first one that can see a GPU:

1. the llama.cpp folder set under Settings › Engine;
2. `PATH`;
3. `~/.flintbox/tools/llama.cpp-bin`;
4. the copy bundled with **Ollama** (`%LOCALAPPDATA%\Programs\Ollama\lib\ollama`), which is a CUDA build;
5. the copy **shipped with Flintbox** (`<install folder>\tools\llama.cpp`), a Vulkan + CPU build.

Nothing has to be installed: the shipped Vulkan build runs on NVIDIA, AMD and Intel GPUs. If Ollama is installed, its
CUDA build is preferred, because on NVIDIA GPUs it is usually faster.

Within a folder, the GPU backend subfolders are tried in this order:
1. CUDA, newest version first;
2. ROCm;
3. Vulkan;
4. CPU.

For each candidate, Flintbox runs `llama-server --list-devices` with that backend on `PATH` and `GGML_BACKEND_PATH`.
The first backend that reports a device wins. The result, with the llama.cpp version, is shown under Settings › Engine.

## Deployment modes

| Mode | Files | When to use |
|---|---|---|
| Standalone | One GGUF (a merged model, a built model, or any download) | Simplest; one file per model |
| Base + adapter | A shared quantized base GGUF + `adapter-lora.gguf` | Several LoRA trainings of the same base: the base is stored once; the adapter strength can be adjusted |

Base-model GGUFs are made once per base model and quantization (Q4_K_M, Q5_K_M, Q6_K, Q8_0, F16) and reused by every
run. They are stored in `<training folder>/base-models` when a training folder is set (they are large), otherwise in
`~/.flintbox/models/gguf`.

## Launch

A model starts on its first request and stops when the program exits. Each model gets its own port, starting at
**8190**. The command line is written at the top of `~/.flintbox/logs/engine-<id>.log`:

```
llama-server -m <model.gguf> --host 127.0.0.1 --port <port> -c <context> -np 1 --jinja -fa auto
             -a <alias> --no-webui
             [--fit on | -ngl <layers>]
             [-ctk q8_0 -ctv q8_0]
             [--n-cpu-moe <n>]
             [--lora <adapter.gguf> | --lora-scaled <adapter.gguf>:<scale>]
             [-md <draft.gguf>]
             [extra arguments]
```

| Setting | Flag | Default | Notes |
|---|---|---|---|
| Context | `-c` | 8192 | |
| GPU layers | `--fit on` / `-ngl` | automatic | `--fit` lets llama.cpp split the model between GPU and CPU to fit the free VRAM |
| KV cache | `-ctk` / `-ctv` | f16 | `q8_0` roughly halves the KV cache with negligible loss; `q4_0` cuts it to under a third |
| MoE experts on CPU | `--n-cpu-moe` | 0 | Keeps the expert weights of the first *n* layers in RAM, so large MoE models run on small GPUs |
| LoRA | `--lora`, `--lora-scaled` | scale 1 | Base + adapter mode |
| Draft model | `-md` | none | Speculative decoding with a small model of the same tokenizer |
| Chat template | `--jinja` | always | Uses the template embedded in the GGUF |
| Flash attention | `-fa auto` | always | |
| Parallel slots | `-np 1` | always | One request at a time per model |

Flintbox waits up to 240 seconds for the server to report healthy. If it fails to start, the tail of its log is shown in
the error.

## GGUF export

Training and build results are converted with llama.cpp's Python converters, which run in the training environment.
Flintbox ships them in `<install folder>\tools\llama.cpp-convert`, from the same llama.cpp build as the bundled
`llama-server`. A checkout of your own in `~/.flintbox/tools/llama.cpp` takes precedence, so a newer converter can be
used for a brand-new architecture without waiting for a Flintbox release.

| Step | Tool |
|---|---|
| safetensors → GGUF (F16 / Q8_0 directly) | `convert_hf_to_gguf.py` |
| LoRA adapter → GGUF | `convert_lora_to_gguf.py` |
| F16 → Q4_K_M / Q5_K_M / Q6_K | `llama-quantize` (from the same folder as `llama-server`) |

Models built in the LLM Builder with the Qwen 3.5 / 3.6 architecture are converted with `--no-mtp`: the
multi-token-prediction head is not used by llama.cpp inference.

## Ollama

Any GGUF produced by Flintbox can also be imported into Ollama (*My models* › engine *Ollama*). Flintbox writes a Modelfile
with the model's chat template and runs `ollama create`. Ollama and the Flintbox engine can both serve the same file.
