# Flintbox engine

The Flintbox engine runs GGUF models with llama.cpp's `llama-server`, and registers each one as an OpenAI-compatible
model in Flintbox. It is the default runtime for models adapted and built in Flintbox Model Builder, and it can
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

A model starts on its first request. It stops when the program exits, when it has been idle for
`engine.idle_unload_min` minutes (20 by default; per model `idle_min`, 0 = never), or when another Flintbox model
needs its VRAM. Each model gets its own port, starting at **8190**, and its own API key. The command line and the
memory plan are written to `~/.flintbox/logs/engine-<id>.log`:

```
llama-server -m <model.gguf> --host 127.0.0.1 --port <port> -np 1 --jinja -fa auto -a <alias> --no-webui
             <memory switches: see below>
             [--lora <adapter.gguf> | --lora-scaled <adapter.gguf>:<scale>]
             [-md <draft.gguf>]
             [extra arguments]
flintbox plan: MoE split: experts of 38 layers in RAM · context 32768 · KV f16 · GPU 5121 MiB (weights 3716, KV 704,
               work 701) of 5244 MiB budget · RAM 14832 MiB · prompt cache 3328 MiB
```

| Setting | Flag | Default | Notes |
|---|---|---|---|
| Memory | see [Memory](#memory) | Automatic | *Manual* gives the choice back to llama.cpp's `--fit` and the fields below |
| Context | `-c` | 8192 | Capped at the context the model was trained for |
| KV cache | `-ctk` / `-ctv` | auto | `auto`: f16, or q8_0 when that is what makes the model fit; `q8_0` halves the KV cache with negligible loss; `q4_0` cuts it to under a third |
| MoE experts on CPU | `--n-cpu-moe` | planned | Manual memory only: keeps the expert weights of the first *n* layers in RAM |
| LoRA | `--lora`, `--lora-scaled` | scale 1 | Base + adapter mode |
| Draft model | `-md` | none | Speculative decoding with a small model of the same tokenizer |
| Chat template | `--jinja` | always | Uses the template embedded in the GGUF |
| Flash attention | `-fa auto` | always | |
| Parallel slots | `-np 1` | always | One request at a time per model |
| API key | `LLAMA_API_KEY` (environment) | random per model | Other programs and users on the computer cannot use the model; the key is in the model's connection and never on the command line |

Flintbox waits up to 240 seconds for the server to report healthy. If it fails to start, the tail of its log is shown in
the error.

## Memory

With **automatic memory** (the default) Flintbox decides where every part of the model goes before llama-server
starts. The approach follows [PolyStrata](https://github.com/simplexai-labs/PolyStrata)'s engine, carried over to
llama-server's switches (`flintbox/memplan.py`):

1. **Read the model.** The GGUF header (all shards) gives each tensor's size, so Flintbox knows how much is attention
   and dense FFN, MoE experts, the embedding table, the output head, and how many layers really keep a KV cache
   (linear-attention / SSM layers keep a small state instead; sliding-window layers keep only their window).
2. **Read the machine.** Free VRAM comes from the NVIDIA driver (`nvidia-smi`, the same figure Task Manager shows),
   not from CUDA. On Windows CUDA reports a per-program budget that can be far off: with another model server holding
   5.1 GB of a 6 GB laptop card, CUDA still reported 4.6 GB free where the card had 0.9 GB. A plan made from CUDA's
   figure overfills the card, and Windows then moves VRAM to system RAM: the model runs, but many times slower. A
   reserve stays free: 512 MiB on a card that drives a display, 256 MiB otherwise (`engine.vram_reserve_mib`).
3. **Place the parts**, first plan that fits wins:

| Plan | When | What goes where |
|---|---|---|
| All on the GPU | the whole model, KV cache and work buffers fit | `-ngl 999`; KV in f16, or q8_0 if only that fits |
| MoE split | a Mixture-of-Experts model that does not fit | Everything needed for every token (attention, routers, shared experts, norms, head, KV cache) on the GPU; the experts of the first *n* layers in RAM, computed by the CPU (`--n-cpu-moe n`, smallest *n* that fits) |
| Expert cache | MoE split, llama-server has `--moe-cache-mib`, and the VRAM left over holds at least 1.4 times the experts one token uses | The rest of the card caches the experts kept in RAM, so the most-used ones run on the GPU. A smaller cache would only swap experts and slow the answers down, so it is left out |
| Layers | a dense model that does not fit | The last layers (and their KV cache) on the GPU, the rest on the CPU (`-ngl k`) |
| CPU | not even one layer fits | `-ngl 0 --device none`; the context is halved until its KV cache fits in RAM |

4. **Size the prompt cache.** llama-server keeps earlier prompts in RAM so a follow-up does not re-read the whole
   conversation (`--cache-ram`). Its default is 8 GiB; Flintbox gives it half of what is free after the model and
   `engine.ram_keep_gib` (4 GB) for your own programs, at most 8 GiB, nothing below 1 GB spare.
5. **Check after the start.** When the model is up, Flintbox reads the card again. Less than 192 MiB free means the
   driver is about to page: the model is restarted with a bigger reserve. A start that fails with an out-of-memory
   error is retried with 1 GB more reserve, then once more with llama.cpp's own `--fit`.
6. **Make room.** When the plan is not "all on the GPU" and other Flintbox engine models are running idle, the least
   recently used ones are stopped first, as long as that frees enough VRAM for the whole model (`engine.evict`).

The plan is shown in *Settings › Engine* (*Show the memory plan* works before a start too) and in the model's log.
Fixing *GPU layers* or *MoE experts on CPU* by hand, or choosing *Manual* memory, turns the planner off for that model.

Only NVIDIA cards are planned this way (the driver figure comes from `nvidia-smi`). With an AMD or Intel card, or a
GGUF whose header cannot be read, llama.cpp's own `--fit` decides, as before.

**Tip for a laptop with an NVIDIA card:** in the NVIDIA Control Panel set *CUDA - Sysmem Fallback Policy* to *Prefer
No Sysmem Fallback* for `llama-server.exe`. A start that overfills the card then fails (and Flintbox retries with
more room) instead of silently running slowly.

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

Models built in Model Builder › New model with the Qwen 3.5 / 3.6 architecture are converted with `--no-mtp`: the
multi-token-prediction head is not used by llama.cpp inference.

## Ollama

Any GGUF produced by Flintbox can also be imported into Ollama (*My models* › engine *Ollama*). Flintbox writes a Modelfile
with the model's chat template and runs `ollama create`. Ollama and the Flintbox engine can both serve the same file.
