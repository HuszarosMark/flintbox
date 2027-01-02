# Flintbox engine

The Flintbox engine runs GGUF models with llama.cpp's `llama-server`, and registers each one as an OpenAI-compatible
model in Flintbox. It is the default runtime for models adapted and built in Flintbox Model Builder, and it can
run any downloaded GGUF.

- [Which models run](#which-models-run)
- [Adding a model](#adding-a-model)
- [Finding llama-server](#finding-llama-server)
- [Deployment modes](#deployment-modes)
- [Launch](#launch)
- [Memory](#memory)
- [Measured speeds](#measured-speeds)
- [Compared with PolyStrata](#compared-with-polystrata)
- [GGUF export](#gguf-export)
- [Ollama](#ollama)

## Which models run

The engine runs **GGUF files of every architecture that the llama-server it found supports**. Flintbox adds no list of
its own: a newer llama.cpp (set its folder in *Settings › Models*) brings its new architectures with it.

| | Supported |
|---|---|
| Families | Among many others Llama, Qwen, Mistral, Gemma, Phi, GLM, DeepSeek, gpt-oss, Granite, LFM, MiniMax, Kimi, Falcon, Command R, ERNIE and Hunyuan, in the versions the llama.cpp build knows |
| Kinds | Dense and Mixture-of-Experts models; hybrid models with linear-attention or state-space layers |
| Files | One GGUF or a sharded one (choose the first shard); any quantization llama.cpp reads |
| Additions | LoRA adapters in GGUF format with adjustable strength; a draft model with the same tokenizer |
| Not directly | Safetensors models: convert them first (Model Builder does it for its results), or serve them with another server (vLLM…) and connect to that |
| Images | Models with a vision projector (`mmproj` file): switch on *It should also see pictures* before the download, accept the file Flintbox finds beside a model you add, or give it in the model's settings |

For the agent, choose a model with native tool calling and a chat template in the GGUF.

What the engine does *for* a model depends on the hardware:

| Hardware | Automatic memory plan | Expert cache and MTP drafting |
|---|---|---|
| NVIDIA with a CUDA llama-server (comes with Ollama) | yes | yes: the cache for MoE models that do not fit, drafting when the GGUF has a prediction layer and the cache is in use |
| NVIDIA with the bundled Vulkan build | yes | no (slower there) |
| AMD, Intel | llama.cpp's own `--fit` | no |

## Adding a model

- **Quick download** in *New connection › Flintbox engine › Download a model* (in Flintbox Serve also the *Models* page; `POST /api/hub/download` with `"engine": true`) downloads a GGUF and registers it.
  The registration is part of the download task on the server, so it does not depend on the open page.
- ***New model connection* › Flintbox engine** lists the registered models and the downloaded files, and takes a path.
- *My models* in Model Builder.

A file is registered once: adding it again returns the existing model with its settings. The context is 16,384 tokens,
or the trained length when that is shorter. The model starts when it is chosen in the picker of the app, or with the
first request (VS Code, other Flintbox programs).

Quick download picks the largest quantization from Q4 to Q8 of at most 80% of the video memory. If there is none, it takes
Q4_K_M, then other Q4 variants, within VRAM + 70% of RAM, then larger ones, and below Q4 only when nothing else fits.

**Pictures:** when the repository also holds the file a model sees with (`mmproj`), the page offers *It should also see pictures*
(`"eyes": "<path in the repository>"` in the request). Flintbox then downloads that file too, F16 when there are several, and starts the
model with it. The switch counts for quick download and the *Flintbox* buttons of the list. The choice of the quantization and the memory plan
leave room for the file and for 300 MiB of work memory. Such a model
does not draft with its own prediction layer (MTP), because the two together have not been tested. For a model that is already here, download it again with the switch on: only the missing
file is fetched, and the settings stay.

A model you add from your own folders is asked about too: when an `mmproj` file lies beside it, Flintbox offers to use it, and *File for
seeing pictures* in the model's settings has a *Fill in* button for it. In a folder with several models, the file has to name the model.
Text only is the faster choice: with the file there is less room on the card, and the model does not draft.

## Finding llama-server

Flintbox looks for `llama-server` in this order, and uses the first one that can see a GPU:

1. the llama.cpp folder set under *Settings › Models › Memory and llama.cpp*;
2. the newest version fetched with *Get llama.cpp* (`~/.flintbox/tools/llama.cpp-bin/b<build>-<cuda|vulkan>`);
3. `PATH`;
4. `~/.flintbox/tools/llama.cpp-bin`;
5. the copy bundled with **Ollama** (`%LOCALAPPDATA%\Programs\Ollama\lib\ollama`), which is a CUDA build;
6. the copy **shipped with Flintbox** (`<install folder>\tools\llama.cpp`), a Vulkan + CPU build.

Nothing has to be installed: the shipped Vulkan build runs on NVIDIA, AMD and Intel GPUs. If Ollama is installed, its
CUDA build is preferred, because on NVIDIA GPUs it is usually faster.

Within a folder, the GPU backend subfolders are tried in this order:
1. CUDA, newest version first;
2. ROCm;
3. Vulkan;
4. CPU.

For each candidate, Flintbox runs `llama-server --list-devices` with that backend on `PATH` and `GGML_BACKEND_PATH`.
The first backend that reports a device wins. The result, with the llama.cpp version, is shown under Settings › Models.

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
needs its VRAM. With several NVIDIA cards llama.cpp divides the model between them; the memory plan below is made for one
card. Each model gets its own port, starting at **8190**, and its own API key. The command line and the
memory plan are written to `~/.flintbox/logs/engine-<id>.log` (above 5 MB a new file begins and the last one is kept as
`.old.log`):

```
llama-server -m <model.gguf> --host 127.0.0.1 --port <port> -np 1 --jinja -fa auto -a <alias> --no-webui
             <memory switches: see below>
             [--lora <adapter.gguf> | --lora-scaled <adapter.gguf>:<scale>]
             [-md <draft.gguf>]
             [extra arguments]
flintbox plan: MoE split: experts of 40 layers in RAM · context 16384 · KV f16 · GPU 3748 MiB (weights 2884, KV 400,
               work 464) of 5244 MiB budget · RAM 15664 MiB · expert cache 1495 MiB · drafting (MTP) ·
               prompt cache 2560 MiB
```

| Setting | Flag | Default | Notes |
|---|---|---|---|
| Memory | see [Memory](#memory) | Automatic | *Manual* gives the choice back to llama.cpp's `--fit` and the fields below |
| Context | `-c` | 16384 (8192 for models from Model Builder) | Capped at the context the model was trained for |
| Conversation memory (KV cache) | `-ctk` / `-ctv` | Automatic | What the model remembers of the conversation; its precision has nothing to do with the quantization of the file (Q4, Q5 …). *Automatic*: f16, or q8_0 when that makes the model fit, brings more layers onto the card, or makes room for drafting or much more of the expert cache; `q8_0` halves the KV cache with negligible loss; `q4_0` cuts it to under a third |
| MoE experts on CPU | `--n-cpu-moe` | planned | Manual memory only: keeps the expert weights of the first *n* layers in RAM |
| LoRA | `--lora`, `--lora-scaled` | scale 1 | Base + adapter mode |
| Draft model | `-md` | none | Speculative decoding with a small model of the same tokenizer |
| Chat template | `--jinja` | always | Uses the template embedded in the GGUF |
| Flash attention | `-fa auto` | always | |
| Parallel slots | `-np` | 1 | Requests answered at the same time, up to 32 (`parallel`; in Flintbox Serve *Requests at once*). They share the context |
| API key | `LLAMA_API_KEY` (environment) | random per model | Other programs and users on the computer cannot use the model; the key is in the model's connection and never on the command line |

Flintbox waits up to 240 seconds for the server to report healthy. If it fails to start, the tail of its log is shown in
the error.

## Memory

With **automatic memory** (the default) Flintbox decides where every part of the model goes before llama-server
starts. The approach follows [PolyStrata](https://github.com/simplexai-labs/PolyStrata)'s engine, carried over to
llama-server's switches (`flintbox/memplan.py`):

1. **Read the model.** The GGUF header (all shards) gives each tensor's size, so Flintbox knows how much is attention
   and dense FFN, MoE experts, the embedding table, the output head, and how many layers really keep a KV cache
   (linear-attention / SSM layers keep a small state instead; sliding-window layers keep only their window; layers that a
   looped model runs several times have one for every pass).
2. **Read the machine.** Free VRAM comes from the NVIDIA driver (`nvidia-smi`, the same figure Task Manager shows),
   not from CUDA. On Windows CUDA reports a per-program budget that can be far off: with another model server holding
   5.1 GB of a 6 GB laptop card, CUDA still reported 4.6 GB free where the card had 0.9 GB. A plan made from CUDA's
   figure overfills the card, and Windows then moves VRAM to system RAM: the model runs, but many times slower. A
   reserve stays free: 512 MiB on a card that drives a display, 256 MiB otherwise (`engine.vram_reserve_mib`).
3. **Place the parts**, first plan that fits wins:

| Plan | When | What goes where |
|---|---|---|
| All on the GPU | the whole model, KV cache and work buffers fit | `-ngl 999`; KV in f16, or q8_0 if only that fits |
| Expert cache | a Mixture-of-Experts model that does not fit, on a CUDA llama-server with `--moe-cache-mib` and `--moe-cache-cpu-share`, with VRAM for at least 0.4 times the experts one token uses, but for less than half of all experts | Everything needed for every token on the GPU; **all** experts in RAM; the rest of the card caches the most-used experts of every layer. The CPU computes about 80 % of the experts that are not in the cache in place, because copying them to the card would take longer |
| + drafting | the expert cache is used, the GGUF has a multi-token-prediction (MTP) layer, and the cache still holds a quarter of one token's experts next to it. The layer's own experts stay in RAM when the card is short of room, and the KV cache is made smaller (q8_0) when that makes the room | The model's own MTP layer guesses one token ahead and the model checks it in the same step (`--spec-type draft-mtp --spec-draft-n-max 1`). A guess is kept only when the model itself agrees, so the quality does not change, only the speed |
| MoE split | any other Mixture-of-Experts model that does not fit | Everything needed for every token (attention, routers, shared experts, norms, head, KV cache) on the GPU; the experts of the first *n* layers in RAM, computed by the CPU (`--n-cpu-moe n`, smallest *n* that fits) |
| Layers | a dense model that does not fit | The output layer and the last *k* layers (with their KV cache) on the GPU, the rest on the CPU (`-ngl k+1`: llama.cpp counts the output layer) |
| CPU | not even one layer fits | `-ngl 0 --device none`; the context is halved until its KV cache fits in RAM |

   A llama-server that has the cache but not `--moe-cache-cpu-share` gets it next to the MoE split, and only when the
   VRAM left over holds at least 1.4 times the experts one token uses: a smaller one only swaps experts and slows the
   answers down. The cache and drafting can be switched off in *Settings › Models* (`engine.moe_cache`, `engine.mtp`).
   Drafting is also left out when the model has a draft model, a LoRA adapter or its own `--spec-type` flag, and
   a server that does not start with it is started once more without it.
   Before the plan is final, Flintbox asks llama.cpp how much the model will really take (`llama-fit-params`, under a
   second, nothing is loaded) and plans again when that is more. The work memory grows with the experts in RAM, because
   they are copied to the card to read a prompt. A llama.cpp without this tool is planned with the estimate.
4. **Size the prompt cache.** llama-server keeps earlier prompts in RAM so a follow-up does not re-read the whole
   conversation (`--cache-ram`). Its default is 8 GiB; Flintbox gives it half of what is free after the model and
   `engine.ram_keep_gib` (4 GB) for your own programs, at most 8 GiB, nothing below 1 GB spare.
5. **Check after the start.** When the model is up, Flintbox reads the card again. Less than 192 MiB free means the
   driver is about to page: the model is restarted with a bigger reserve. A start that fails with an out-of-memory
   error is retried with 1 GB more reserve, then once more with llama.cpp's own `--fit`.
6. **Make room.** When the plan is not "all on the GPU" and other Flintbox engine models are running idle, the least
   recently used ones are stopped first, as long as that frees enough VRAM for the whole model (`engine.evict`).
   After stopping a model Flintbox waits until the driver has really given the memory back before it plans the next one.
7. **Say who holds the card.** Each Flintbox program stops only its own models. When other programs hold a good part of
   the card, the plan names them. A model that had to start on the CPU for that reason is marked in the list, and moves
   to the card by itself at one of its next requests once there is room.

The plan is shown in *Settings › Models* (*Show the memory plan* works before a start too) and in the model's log.
Fixing *GPU layers* or *MoE experts on CPU* by hand, or choosing *Manual* memory, turns the planner off for that model.

Only NVIDIA cards are planned this way (the driver figure comes from `nvidia-smi`). With an AMD or Intel card, or a
GGUF whose header cannot be read, llama.cpp's own `--fit` decides, as before.

**Tip for a laptop with an NVIDIA card:** in the NVIDIA Control Panel set *CUDA - Sysmem Fallback Policy* to *Prefer
No Sysmem Fallback* for `llama-server.exe`. A start that overfills the card then fails (and Flintbox retries with
more room) instead of silently running slowly.

## Measured speeds

Five models at real work, one of them also with PolyStrata, in Flintbox and Flintbox RAG: [Speed test](speed-test.md).

An RTX 3060 Laptop (6 GB VRAM) with an i7-11800H, Qwen4-35B-A3B at about 3 bits (UD-Q3_K_XL: 15 GB of experts), 16k of
context, llama.cpp from Ollama's CUDA build. One machine and one model: take the ratios, not the numbers.

| Setup | Tokens per second |
|---|---|
| The experts of 2 layers on the GPU, the rest on the CPU (Flintbox's earlier plan) | 25-26 |
| All experts on the CPU, no cache | 22 |
| Cache of 250 / 600 / 1000 / 1500 MiB, CPU computes 80 % of the misses | 30 / 31 / 35 / 38 |
| Cache of 1500 MiB, CPU computes all misses | 27 |
| Drafting (MTP) without the cache: 1 / 2 / 3 tokens ahead | 24 / 22 / 20 |
| **Cache of 1000 MiB and drafting one token ahead** | **40-42** |
| llama.cpp's own `--moe-cache-fit` | 33 |
| Bundled Vulkan build: MoE split / with the cache | 11 / 8 |

Started by Flintbox itself with the finished planner: 37-42 tokens per second with 16k of context, and 29-32 with 65k,
where the larger KV cache left less room for experts and, until 1.8.0, none for drafting.

**After 1.8.0** the planner drafts beside a much smaller cache. When the card is short of room it keeps the experts of the prediction layer, about
nine tenths of that layer, in RAM with all the others. It also takes a q8_0 KV cache when that brings much more room for experts. Measured on
2 January 2027 on the same laptop with llama.cpp b13726: the plan of 1.8.0 and the new one for the same free VRAM, tokens per second, mean of three
answers of 300 tokens, all files UD-Q3_K_XL from Unsloth:

| Model | Free VRAM | Context | 1.8.0 | Now | |
|---|---|---|---|---|---|
| Nemotron-3.5-Lightning-30B-A3B | 4.4 GB | 16k | 29.3 | **33.2** | +13 % |
| Nemotron-3.5-Lightning-30B-A3B | 5.0 GB | 16k | 31.0 | **33.9** | +9 % |
| Nemotron-3.5-Lightning-30B-A3B | 5.0 GB | 32k | 30.5 | **33.8** | +11 % |
| Nemotron-3.5-Lightning-30B-A3B | 5.0 GB | 64k | 30.5 | **32.6** | +7 % |
| Qwen4-35B-A3B | 4.4 GB | 16k | 30.0 | **33.2** | +11 % |
| Qwen4-35B-A3B | 5.0 GB | 16k | 35.4 | 35.4 | same plan |
| Qwen4-35B-A3B | 5.0 GB | 32k | 31.7 | **35.3** | +11 % |
| Qwen4-35B-A3B | 4.8 GB | 64k | 29.8 | **30.9** | +4 % |
| Qwen4-35B-A3B | 5.0 GB | 64k | 31.4 | **32.1** | +2 % |
| Inkling-2-Mini (no prediction layer) | 5.0 GB | 64k | 16.9 | **18.3** | +8 % |

Most settings were measured once; differences of 2 to 4 % are within what two runs of the same setting can differ. Inkling-2-Mini keeps its plan with
16k and 32k: a q8_0 KV cache made it 2 to 3 % slower there, because it has a KV cache in every layer and Qwen4 only in every fourth. Guessing two
tokens instead of one brought nothing with either model.

Drafting alone does not pay here: checking a guessed token needs other experts, and those are computed by the slow
part of the machine. The cache makes that check cheap enough.

### A dense model that does not fit

The same computer, a Qwen3.5 9B at Q4_K_M with 16k of context. This family keeps a KV cache only in every fourth layer.

| File and plan | Layers on the GPU | Tokens per second |
|---|---|---|
| Output layer left in BF16 (1.9 GB, 6.8 GB file) | output + 16 of 32 | 12 |
| The same, output layer in RAM | 27 of 32 | 11 |
| **The same model with a usual output layer** (Q6_K, 0.8 GB, 5.6 GB file), Flintbox 0.17.0 | output + 22 | 19 |
| **The same, Flintbox 0.17.1** | output + 26 | 27 |

Files with an uncompressed output layer (often called *MAX*) cost a small card more than half of the speed. The memory plan
says so, and quick download warns about such repositories.

The speed under every answer in the chat comes from llama-server's own measurement (`timings`); for other servers it is
the number of tokens over the time the answer took to arrive.

## Compared with PolyStrata

[PolyStrata](https://github.com/simplexai-labs/PolyStrata) is an inference engine written for MoE models larger than
the graphics card. Flintbox takes over **ideas** from it, no code, and applies them through llama-server's switches:

| Idea | In Flintbox |
|---|---|
| Trust the driver's free VRAM, keep a reserve | `nvidia-smi`, 512 / 256 MiB |
| Read the model's header and place parts by how often they are used | Per-token parts on the GPU first, experts first to RAM |
| Keep the hottest experts of all layers in the VRAM left over, compute misses on the CPU | `--moe-cache-mib`, `--moe-cache-cpu-share` |
| Draft with the model's own MTP layer | `--spec-type draft-mtp`, one token ahead |
| Size caches to the free RAM; give memory back | `--cache-ram`; idle stop and eviction |

What it does beyond that is part of its own engine, and llama-server has no switch for it: the CPU's share of the
experts overlaps with the GPU's next layer; the least important experts of a token can be skipped when they are not in
VRAM (a small approximation); the cache starts from a saved profile of the experts in use. This makes checking a
drafted token much cheaper, so it can draft several tokens ahead. For a model on its list, on a small NVIDIA card, it
is therefore still the faster choice.

| | Flintbox engine | PolyStrata |
|---|---|---|
| Models | every architecture llama.cpp supports | its own list of models |
| Hardware | NVIDIA, AMD, Intel, CPU | see its documentation |
| LoRA adapters, GGUFs from Model Builder | yes | - |
| Speed of a large MoE model on a small NVIDIA card | faster than plain llama.cpp | faster still |

### Using PolyStrata from Flintbox

*New connection › PolyStrata* has its panel, in every program; in Flintbox Serve it is also on the *Models* page. *Install PolyStrata* fetches the newest stable
release from the project's GitHub page and sets it up in a folder you choose (by default `Flintbox\PolyStrata` on the drive with the
most room). *Download* on a model installs PolyStrata too when it is missing, runs PolyStrata's own setup, which checks
every file's SHA-256, and puts the model into the model picker as `PolyStrata · …`. An interrupted download continues.

- **Requirements:** NVIDIA RTX 20 series or newer, driver 580+, a processor with AVX2. PolyStrata recommends 8 GB of
  graphics memory; with 6 GB, close other programs that use the card.
- **More sizes:** the size list of a model also has the quantizations of its Hugging Face repository that PolyStrata's own
  setup does not offer, `UD-Q4_K_M` of Qwen4 for example. The suggested size stays one that PolyStrata lists.
- **One list of every compatible model:** PolyStrata's own and all repositories on Hugging Face that are built like them (about
  2,900 in December 2026; asked again after 12 hours, `cache/polystrata-models.json`). The filter takes words and sizes and works
  while you type.
- **More models from Hugging Face:** *Search Hugging Face* looks further, for example by words, with a quantization
  (`qwen4 abliterated q4_k_m`), or by a repository's name or address. Flintbox reads the beginning of a file of each result
  and shows what PolyStrata can run, with its size and estimated speed, and why it cannot run the rest. It runs files built like
  Qwen4 35B-A3B, Qwen3.6 35B-A3B, Gemma 4 26B-A4B, LFM2.5 24B-A2B, Flint 40B and Inkling 2 Mini. Before the download starts, the
  complete header is checked, and afterwards every file is compared with the SHA-256 that Hugging Face publishes. PolyStrata
  has not tested these files: that the structure fits is no promise about speed or answers.
- **A GGUF file on this computer** is used where it is (of a model in several parts, give any part). For images, keep its
  `mmproj` file in the same folder. Removing the model leaves the file alone.
- **Folder:** its path can have 100 characters at most, because Windows does not load programs from very long paths.
- **Updates:** Flintbox looks for a newer release when the panel is open. *Update*, or the next model you download,
  installs it beside the old one, sets your models up in it without downloading them again, and then removes the old one.
  If something fails, the old version stays in use.
- **Trust:** the release is fetched over HTTPS at the commit its tag names. For the release Flintbox was tested with
  the content is also compared with a stored hash; for newer ones you rely on the PolyStrata project and GitHub.
- **Order:** every order has the same models. *Best models first* shows each in its most exact size that still writes
  comfortably fast (40 tokens/s), *Fastest first* in its fastest size, and sorts by that. With a size in the filter
  (`q4_k_m`) the speed of that size counts. What does not run well on this computer, and 1-bit sizes, come last.
- **Size:** only downloads of so many GB, for example up to 20. A model stays when one of its sizes is in the range.
- **Two programs never install at the same time:** the second one waits for the first.
- **Qwen4 on a card that does not hold it** gets `--kv q8_0 --tail-skip 4 --defer-rank 4`, the settings PolyStrata measured
  small cards with. They skip or defer the least important experts of a token, a small loss of accuracy for speed;
  remove them in *Settings › Models* if you prefer.
- **Never system software:** when a release has no ready-made engine for a computer, PolyStrata's setup would install the
  CUDA Toolkit and Visual Studio's build tools for the whole computer. Flintbox does not let it and says so instead.
- **Windows' memory limit:** PolyStrata 0.2.20-poly.16 can mistake a routine change of Windows' video memory budget for a
  hard limit (its issue 906). Flintbox notices this in the engine's log and starts it again with a larger
  `--vram-reserve-mib`, which it remembers for the model.
- **Other programs on the same card:** PolyStrata refuses a longer conversation when less than half its reserve would stay
  free. Flintbox then starts the model once more with a reserve of 512 MiB and repeats the message. This holds until the
  model stops; the setting is not changed. If it still does not fit, the message names the programs that use the most
  graphics memory (on Windows). A model that is answering another request is not restarted, and neither is one whose
  requests come from another computer over *Network sharing*.
- **Speeds are estimates.** They start from PolyStrata's published measurements on two computers and are scaled by the
  share of the model your card holds, the card's memory bandwidth and the speed of your RAM. `GPU+RAM` means larger than
  the card, `tight` that it may not start, `little RAM` that parts are read from the disk all the time.
- **Running:** it starts when chosen, listens on this computer only with a key, and stops when idle. *Settings › Models*
  has the context length and extra engine flags. Other idle Flintbox models are stopped first, because PolyStrata fills
  the card.
- **Your own PolyStrata** is found through its settings file. *Use now* runs its models as they are;
  *Use with <version>* sets the same model files up with the newest engine and your own flags, without a download. Your
  installation is not changed. While it runs outside Flintbox it holds the graphics memory, so Flintbox says so instead
  of starting a second one.
- The installation log is `~/.flintbox/logs/polystrata-install.log`.

The model list comes from the installed release itself; `scripts/polystrata_catalog.py` refreshes the built-in list that
is shown before the first installation.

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

Models built in Model Builder › New model with the Qwen 3.5 / 3.6 architecture are converted with `--no-mtp`,
so they do not draft with a multi-token-prediction layer.

## Ollama

Any GGUF produced by Flintbox can also be imported into Ollama (*My models* › engine *Ollama*). Flintbox writes a Modelfile
with the model's chat template and runs `ollama create`. Ollama and the Flintbox engine can both serve the same file.
