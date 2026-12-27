# Flintbox: run, fine-tune and build open-weight LLMs on your own PC

[![Tests](https://github.com/HuszarosMark/flintbox/actions/workflows/tests.yml/badge.svg)](https://github.com/HuszarosMark/flintbox/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/HuszarosMark/flintbox)](https://github.com/HuszarosMark/flintbox/releases/latest)
[![VS Code extension](https://img.shields.io/badge/VS_Code-extension-0a7bbb)](https://marketplace.visualstudio.com/items?itemName=flintbox.flintbox)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**A free, open-source Windows suite for local language models.** An AI agent with tools and MCP, document search with sources (RAG),
training data preparation, fine-tuning (QLoRA, DPO), building small models, and a model server for your network. It is made for the
graphics card you have, from 6 GB, and nothing leaves your computer unless you connect something that does.

**[Download for Windows](https://github.com/HuszarosMark/flintbox/releases/latest)** ·
**[User manuals](#user-manuals)** ·
**[Architecture](#architecture)** ·
**[VS Code extension](https://marketplace.visualstudio.com/items?itemName=flintbox.flintbox)** ·
**[Quick start](#quick-start)**

![Flintbox's agent after a finished task: its plan, the steps it took and the answer](docs/manuals/images/core-done.png)

## User manuals

Step by step, with screenshots and worked examples. Each one starts with the architecture of its program. Click a cover to open the PDF.

<p align="center">
  <a href="docs/manuals/Flintbox-User-Manual.pdf"><img src="docs/images/manual-flintbox.png" width="18%" alt="Flintbox user manual (PDF)"></a>
  <a href="docs/manuals/Flintbox-RAG-User-Manual.pdf"><img src="docs/images/manual-rag.png" width="18%" alt="Flintbox RAG user manual (PDF)"></a>
  <a href="docs/manuals/Flintbox-Data-Prep-User-Manual.pdf"><img src="docs/images/manual-dataprep.png" width="18%" alt="Flintbox Data Prep user manual (PDF)"></a>
  <a href="docs/manuals/Flintbox-Model-Builder-User-Manual.pdf"><img src="docs/images/manual-modelbuilder.png" width="18%" alt="Flintbox Model Builder user manual (PDF)"></a>
  <a href="docs/manuals/Flintbox-Serve-User-Manual.pdf"><img src="docs/images/manual-serve.png" width="18%" alt="Flintbox Serve user manual (PDF)"></a>
</p>

## Five programs, one suite

They share one data folder, one list of models and one training environment, so what one program makes, the others can use at once.

| Program | What it is for | Guide |
|---|---|---|
| **Flintbox** | *Use.* An agent for local models that works on your files: tool calling, MCP connectors, skills, subagents, permissions, memory | [Guide](docs/flintbox.md) |
| **Flintbox RAG** | *Ground.* Knowledge bases from files and whole websites, hybrid search with reranking, answers with citations, a knowledge graph | [Guide](docs/rag.md) |
| **Flintbox Data Prep** | *Prepare.* Training data from websites, documents and datasets, cleaned and written by your own model, every example checked | [Guide](docs/data-prep.md) |
| **Flintbox Model Builder** | *Adapt and build.* QLoRA, LoRA, DoRA, full fine-tuning, continued pretraining, DPO, ORPO, or a new small model; on Windows, in WSL or on a rented GPU; test bench and inspector | [Guide](docs/model-builder.md) |
| **Flintbox Serve** | *Serve.* A model server for the other computers on the network: access keys with limits, a fair queue, HTTPS, usage, monitoring | [Guide](docs/serve.md) |

The agent also works **in VS Code**, as a chat panel for the open folder ([guide](docs/vscode.md)).

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-overview-dark.png">
  <img src="docs/images/architecture-overview-light.png" alt="Flintbox: from your material to a model at work. 1. Material: Your documents, Hugging Face, Your conversations. 2. Knowledge and data: Flintbox RAG, Flintbox Data Prep. 3. Models of your own: Adapt, Build, Test and inspect. 4. Run: Flintbox engine, PolyStrata, Any other server. 5. Use: Flintbox, VS Code, Flintbox Serve.">
</picture>

### Inside each program

<details>
<summary><b>Flintbox</b>: how it works on a request</summary>
<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-flintbox-dark.png">
  <img src="docs/images/architecture-flintbox-light.png" alt="How Flintbox works on a request. 1. Request: You, Context. 2. Think: Language model, Context management. 3. Check: Prompt-injection guard, Permission mode, Repetition check. 4. Act: Built-in tools, Connectors, Subagents. 5. Verify: Independent verifier, Answer.">
</picture>

</details>

<details>
<summary><b>Flintbox RAG</b>: how it finds an answer</summary>
<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-rag-dark.png">
  <img src="docs/images/architecture-rag-light.png" alt="How Flintbox RAG finds an answer. 1. Read: Files and folders, Websites. 2. Index: Chunking, Word index, Meaning index. 3. Search: By words, By code or number, By meaning. 4. Rank: Fusion, Second look. 5. Answer: Research chat, Knowledge graph.">
</picture>

</details>

<details>
<summary><b>Flintbox Data Prep</b>: how it makes training data</summary>
<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-dataprep-dark.png">
  <img src="docs/images/architecture-dataprep-light.png" alt="How Flintbox Data Prep makes training data. 1. Collect: Websites and files, Datasets, Conversations. 2. Clean: Rules, Duplicates, Your model. 3. Write: Chat examples, Preference pairs. 4. Check: Grounding, Judge, Split. 5. Hand over: One folder, Flintbox Model Builder.">
</picture>

</details>

<details>
<summary><b>Flintbox Model Builder</b>: how it makes a model</summary>
<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-modelbuilder-dark.png">
  <img src="docs/images/architecture-modelbuilder-light.png" alt="How Flintbox Model Builder makes a model. 1. Start: Base or teacher model, Training data, Computer. 2. Adapt or build: Adapters, Preferences, New model. 3. Fit the card: Less memory, More speed, Safe runs. 4. Judge: Test bench, Insight, Inspector. 5. Run: Standard files, My models.">
</picture>

</details>

<details>
<summary><b>Flintbox Serve</b>: how it answers a request</summary>
<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-serve-dark.png">
  <img src="docs/images/architecture-serve-light.png" alt="How Flintbox Serve answers a request. 1. Clients: Flintbox, Any program. 2. Gate: Encryption, Access key, Limits. 3. Queue: Waiting line, Names of your own. 4. Run: Flintbox engine, PolyStrata, Other servers. 5. Watch: Usage, Monitoring.">
</picture>

</details>

### Techniques

| Area | What is in it |
|---|---|
| **Retrieval** | Structure-aware chunking · BM25 (SQLite FTS5) + embeddings + exact identifiers · reciprocal rank fusion · cross-encoder reranking on the processor · 1-bit vector pre-search · agentic retrieval with citations · knowledge graph with NPMI and Louvain communities |
| **Agent** | Native tool calls with a Hermes/Qwen fallback parser · MCP (stdio, HTTP, SSE) with browser sign-in · context compaction · tools loaded on demand · parallel subagents · independent verifier · file checkpoints and rewind |
| **Security** | Prompt-injection guard with taint tracking · secret filter · keys encrypted with Windows DPAPI · hash-chained audit log · organization policy · chats kept in memory only |
| **Training data** | Boilerplate detection · cleaning by a language model · synthetic examples with a grounding check · preference pairs chosen by a judge · held-out split |
| **Training** | QLoRA (4-bit NF4), LoRA, DoRA, rsLoRA · DPO, ORPO · gradient checkpointing · Liger and Triton kernels · layer-wise training · checkpoints that continue · rented GPUs over SSH with a pinned host key |
| **New models** | Layer inheritance by block influence · logit distillation · Qwen 3.5 hybrid with Gated DeltaNet, Qwen 3 and Llama layouts |
| **Inference** | A memory planner for real free VRAM and RAM · MoE split with a hot-expert cache · multi-token-prediction drafting · KV-cache quantization · [PolyStrata](https://github.com/simplexai-labs/PolyStrata) for MoE models larger than the card |
| **Looking inside** | Logit lens · attention maps · neuron activations · LoRA ΔW spectra and effective rank |

**Measured, not promised.** A 35B mixture-of-experts model (Qwen4-35B-A3B, about 3 bits, 16k context) writes 37–42 tokens per second on a laptop RTX 3060 with
6 GB ([how](docs/engine.md#measured-speeds)). In our retrieval test the right passage came first for 67 % of the questions with reranking and 55 % without
([how](docs/rag.md#how-good-is-it)).

Processes, ports, the shared data folder and the security model are described in [docs/architecture.md](docs/architecture.md).

## Design principles

- **Local first.** Every server listens on `127.0.0.1` only, unless you switch on
  [network sharing](docs/flintbox.md#network-sharing) to use this computer's models from another one. Nothing leaves the machine unless you connect a cloud
  provider, use a web tool, or download from Hugging Face.
- **No lock-in.** Any OpenAI-compatible endpoint works: llama.cpp, Ollama, LM Studio, vLLM, or a cloud API. Every
  trained or built model is written as a standard **GGUF** (plus safetensors), and runs without Flintbox.
- **Fit the hardware you have.** Size advisors, VRAM checks, 4-bit training, layer-wise training and an automatic
  speed optimizer are built for a 6–24 GB consumer GPU, and they say plainly when something will not fit.
- **The GPU has one owner.** Training jobs unload Flintbox's own engines and Ollama models first, and list any other
  program that is still using the GPU.
- **Transparent.** Every job writes a log and a machine-readable record. Data preparation writes a manifest that says
  what was kept and why the rest was dropped. Model internals can be inspected down to single neurons.

## Capabilities

| Area | Highlights |
|---|---|
| Model connections | Detects local servers (Ollama, LM Studio, llama.cpp, vLLM, Jan, KoboldCpp, text-generation-webui, LocalAI); cloud presets (OpenRouter, OpenAI, Anthropic, Gemini, Groq, Mistral, DeepSeek, Together); context-size detection; test message with latency; custom HTTP headers. |
| Agent | 23 built-in tools (files, shell, web, knowledge, memory, skills, orchestration); native tool calls with a fallback parser for Hermes/Qwen text formats; 4 permission modes; checkpoints and rewind; automatic context compaction; parallel subagents; an independent verifier; incognito chats kept in memory only; a performance bar with writing speed, graphics memory, RAM and processor load. |
| Extensions | MCP over stdio, streamable HTTP and SSE, with pictures for models that read images; the Claude Desktop `mcpServers` format; import from Claude Desktop, Claude Code, Cursor, VS Code and Goose; the Claude plugin and skill marketplaces; lazy tool loading above 12 MCP tools. |
| Knowledge | 56 file types (documents, office formats, code, subtitles); site crawler with sitemaps and robots.txt; incremental re-indexing by modification time and content hash; optional folder watching that re-indexes changed files as they change; SQLite FTS5 (BM25) fused with embedding search by reciprocal rank; a knowledge graph of terms, connections and topics, made without a model. |
| Fine-tuning | QLoRA (4-bit NF4), LoRA, DoRA, rsLoRA, full fine-tuning, continued pretraining, DPO and ORPO; data from Flintbox Data Prep (cleaned web sites and documents, checked chat examples, preference pairs, your conversations); evaluation loss before and after; training on Windows or in WSL with Liger kernels; a standalone GGUF and an adapter GGUF from every run. |
| Model building | Qwen 3.5/3.6 hybrid (Gated DeltaNet + gated attention), Qwen 3 dense and Llama layouts; layer selection by block influence; logit distillation; LISA-style layer-wise training; data from files, knowledge bases, websites and weighted Hugging Face mixes; rule-based and model-based data cleaning. |
| Evaluation | Held-out test sets; token F1, ROUGE-L, keywords, reference perplexity, optional LLM judge; win/loss against the base model across runs. |
| Inspection | Architecture from file headers without downloading weights (safetensors, GGUF, Ollama); quantization and memory calculator; LoRA ΔW heat maps and spectra; neuron activations, the prediction flow layer by layer (logit lens) and attention maps; weight maps of GGUF files of any size; 2-D view of a knowledge base's vector space. |
| Runtime | llama.cpp `llama-server` (bundled Vulkan build, or Ollama's / your own CUDA build) with CUDA > ROCm > Vulkan detection; standalone or base + LoRA adapter deployment; PolyStrata for mixture-of-experts models larger than the card: installation, about 2,900 compatible models, updates; KV-cache quantization; automatic VRAM/RAM plan; MoE experts on the CPU with a hot-expert cache on the GPU (CUDA); speculative decoding, also with the model's own MTP layer. |

## System requirements

| | Minimum | Tested reference |
|---|---|---|
| OS | Windows 10/11 x64 with the Microsoft Edge WebView2 Runtime (part of Windows 11) | Windows 11 Pro |
| Chat and RAG | Any machine that can reach a model server | — |
| Training (Model Builder) | NVIDIA GPU with CUDA, 6 GB VRAM; 16 GB RAM; ~8 GB free disk for the training environment | RTX 3060 Laptop 6 GB, 64 GB RAM |

Nothing else has to be installed. The installer brings every tool the programs use (see below). Ollama remains
optional: if it is present, the Flintbox engine prefers its CUDA build of `llama-server`.

## Install

1. Download `Flintbox-Setup-<version>.exe` from [Releases](../../releases) (about 120 MB).
   The installer is not code-signed yet, so Windows shows *Unknown publisher*; GitHub lists each file's SHA-256
   checksum on the release page.
2. Run it. No administrator rights are needed: it installs into `%LOCALAPPDATA%\Programs\Flintbox`.
3. Choose a setup type:

| Setup type | Programs | Downloaded during setup |
|---|---|---|
| **Everything** (default) | Flintbox, Flintbox RAG, Flintbox Data Prep, Flintbox Model Builder, Flintbox Serve | **+ ~6 GB**: the training environment |
| **Flintbox and Flintbox RAG only** | Flintbox, Flintbox RAG | nothing |
| **Model server only** | Flintbox Serve | nothing |
| **Custom** | your choice | + ~6 GB for *Training environment – Windows*, + ~7 GB for *Training environment – WSL* |

> **About the 6 GB.** Flintbox Model Builder trains with PyTorch, which is too large to ship inside an
> installer. When the *Training environment* component is selected, setup downloads it **once**, after the files are
> copied, and shows its progress in a console window:
> - PyTorch with CUDA and the training libraries;
> - Python 3.12, fetched by uv.
>
> About 6 GB, typically 5–20 minutes, into `%USERPROFILE%\.flintbox\train-env`. The component is only useful together
> with Flintbox Model Builder, and the installer says so if the selection does not match. A setup with only
> Flintbox and Flintbox RAG downloads nothing. If the download is skipped or fails, Model Builder offers it again with an
> *Install* button; it can also set up a Linux environment in WSL, which is often faster. On a later upgrade an existing environment is detected and nothing
> is downloaded again. On a machine without an NVIDIA GPU, the CPU build of PyTorch (~1 GB) is installed instead.
>
> **Training in WSL (Linux).** The *Training environment – WSL* component installs Flintbox's own Ubuntu 24.04 as a
> separate WSL distribution (`FlintboxTrain`) in a folder you choose – by default on the roomiest non-system drive – and
> the same environment inside it. Near the VRAM limit it trains many times faster than Windows, which spills into
> shared system memory. Tick both components and Flintbox Model Builder lets you
> choose which one trains.

**Included in the installer** (`<install folder>\tools`), so nothing has to be installed separately:

| Tool | Version | Used for |
|---|---|---|
| uv / uvx | 0.14.0 | Creating the training environment; `uvx` MCP servers |
| MinGit | 2.56.1 | Plugin and marketplace installs |
| Node.js | 26.15.1 | `npx` MCP servers |
| ripgrep | 16.0.0 | The agent's `grep` tool |
| llama.cpp (Vulkan + CPU) | b13435 | Flintbox engine: `llama-server`, `llama-quantize`; runs on NVIDIA, AMD and Intel GPUs |
| llama.cpp GGUF converters | b13435 | GGUF export of trained and built models |

Upgrades install over the previous version. Settings, conversations, knowledge bases, models and the training
environment are kept. Uninstalling removes the programs and their tools; your data in `%USERPROFILE%\.flintbox`
(including the training environment) stays until you delete it.

### VS Code extension

The Flintbox chat panel for VS Code is **Flintbox** in the Extensions view (Visual Studio Marketplace and Open VSX).
Install Flintbox first, then search for *Flintbox* and install it; each release also has `flintbox-<version>.vsix` for
*Extensions* › **…** › *Install from VSIX…*. The extension starts Flintbox's server itself and uses your models and
settings. You choose whether it may change files only in the open folder or anywhere. Details:
[vscode/README.md](vscode/README.md).

## Quick start

1. **Connect a model.** Flintbox › Settings › Models › *New connection*. Running local servers are found automatically.
2. **Chat.** Pick a working folder and a permission mode, then ask. Start in *Ask* mode: every change waits for your approval.
3. **Add knowledge.** Flintbox RAG › *New knowledge base*, add folders or a website, choose an embedding model
   (`bge-m3` for multilingual text) and index. Attach the knowledge base to any Flintbox chat from the Context tab.
4. **Prepare data.** Flintbox Data Prep: add web sites or documents, choose the training type (QLoRA for most), prepare.
5. **Adapt or build a model.** Flintbox Model Builder › *Start*: QLoRA (pick a base model that fits your GPU and the
   Data Prep folder), or *Build a new model* (start mode, size advisor, the Data Prep folder, *Build*).

## Documentation

**[User manuals (PDF)](#user-manuals)** are at the top of this page. Reference guides:

| Document | Contents |
|---|---|
| [Rented machines](docs/rented-machines.md) | Training and Data Prep on a rented GPU: providers, costs, security |
| [Architecture](docs/architecture.md) | Processes, ports, the shared data folder, runtimes, jobs, security model |
| [Flintbox](docs/flintbox.md) | Agent loop, tools, permissions, context, memory and skills, subagents, MCP and extensions |
| [Flintbox RAG](docs/rag.md) | Sources, extraction, chunking, crawler, embeddings, hybrid search, research chat, knowledge graph, database schema |
| [Flintbox Model Builder](docs/model-builder.md) | Methods, base model search, data, settings, Windows or WSL training, runs, training assistant, sizing |
| [Model Builder › Results](docs/model-builder-results.md) | Outputs, My models, test bench, insight |
| [Flintbox engine](docs/engine.md) | llama.cpp discovery, deployment modes, launch flags, the memory planner (VRAM / RAM), GGUF export |
| [Security](docs/security.md) | Prompt-injection guard, access token, keys at rest, audit log, organization policy, checklist for company use |
| [Flintbox Data Prep](docs/data-prep.md) | Sources, training types, cleaning, example writing and its checks, the output folder format |
| [Flintbox Serve](docs/serve.md) | Setting up a model server, access keys, waiting line, HTTPS, start without sign-in, usage, monitoring, API |
| [Model Builder › New model](docs/new-model.md) | Start modes, architectures, size advisor, training data, speed optimizer, output, model inspector |
| [VS Code](docs/vscode.md) | The VS Code extension: install, settings, file access, how it works |
| [Release builds](docs/signing.md) | Building releases on GitHub Actions, and the prepared (not yet active) code signing |
| [Local API](docs/api.md) | Using Flintbox from scripts and without a window |
| [Writing a plugin](docs/plugins.md) | Skills, commands, agents and MCP servers; `--check-plugin` |
| [Configuration](docs/configuration.md) | `config.json` reference, environment variables, files on disk |
| [Troubleshooting](docs/troubleshooting.md) | Known failure modes and their fixes |
| [Changelog](CHANGELOG.md) | Release history |
| [Contributing](CONTRIBUTING.md) | Development setup, tests, code style, releases |

## Building from source

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/); building the installer also needs Inno Setup 6 and the GitHub
CLI (`gh`, used to verify the checksums of the bundled tools).

```powershell
uv sync
uv run flintbox-desktop                       # Flintbox in a desktop window
uv run flintbox-rag                           # Flintbox RAG
uv run flintbox-dataprep                      # Flintbox Data Prep
uv run flintbox-modelbuilder                  # Flintbox Model Builder
uv run flintbox-serve                         # Flintbox Serve
uv run flintbox --app rag --port 7870         # any program in browser mode: core | rag | dataprep | modelbuilder | serve
powershell -File packaging\build.ps1      # PyInstaller (5 exes, one shared runtime) + bundled tools + Inno Setup → build\installer
uv run python packaging/vsix.py           # VS Code extension only → build\installer\flintbox-<version>.vsix
```

Tests: `uv run pytest`, `uv run ruff check` and `node --test "tests/js/*.test.js"`; see [CONTRIBUTING.md](CONTRIBUTING.md).

The same build also runs on GitHub Actions ([release workflow](.github/workflows/release.yml), see
[docs/signing.md](docs/signing.md)).

## Repository layout

```
flintbox/
  agent.py          agent loop: prompt assembly, tool dispatch, permissions, compaction, subagents, verification
  llm.py            OpenAI-compatible streaming client, Hermes/Qwen tool-call parser, reasoning channel
  server.py         FastAPI REST + WebSocket API (one server per program)
  desktop.py        desktop shell (pywebview / WebView2); the server runs in the same process; --headless mode
  apps.py           the five programs and how they launch each other
  bundled.py        tools shipped with the installer (uv, git, node, rg, llama.cpp, converters)
  config.py         configuration, data paths, secret expansion, keys encrypted at rest (DPAPI)
  auth.py           the local API's access token
  guard.py          prompt-injection guard: cleaning, marking, signals, secrets, sensitive paths
  policy.py         organization policy (%ProgramData%\Flintbox\policy.json)
  audit.py          audit log with a hash chain
  store.py          SQLite: sessions, messages, FTS5 search, checkpoints
  incognito.py      conversations that are kept in memory only
  perf.py           readings of the performance bar (graphics memory, RAM, processor)
  repeats.py        stops a model that repeats the same call without a new result
  mcp_manager.py    MCP client (stdio / streamable HTTP / SSE); mcp_auth.py: sign-in in the browser (OAuth)
  logos.py          logos of plugins, skills and connectors
  plugins.py        plugin and skill marketplaces, MCP registry, slash commands
  mcpb.py           MCP bundles (.mcpb): download, check, unpack, settings
  importers.py      import from Goose, Claude Desktop, Claude Code, Cursor, VS Code
  connect.py        model connection wizard: discovery, test, context detection
  serve.py          Flintbox Serve: keys, limits, waiting line, usage, HTTPS (serve_api.py: its local pages)
  tls.py            certificates of HTTPS model servers
  share.py          network sharing: this computer's models at http://<IP>:<port>/v1 for others
  rag.py            knowledge bases: chunking, crawler, FTS5 + vector search
  doctext.py        text of PDF, Office and other documents; winocr.py reads scanned pages with Windows' OCR
  rerank.py         the ranking model that sorts search results again
  graph.py          the knowledge graph: terms, connections and topics of a knowledge base
  hub.py            Hugging Face browser, Ollama pull, GGUF download
  engine.py         Flintbox engine: llama-server discovery and lifecycle, GGUF export
  polystrata.py     PolyStrata: install, update, recommend and run its models
  polystrata_hub.py PolyStrata: further models from Hugging Face and your own GGUF files
  memplan.py        the engine's memory planner: GGUF sizes + real free VRAM/RAM -> where each part goes
  adapt.py          Model Builder › Adapt: methods, validation, VRAM estimate, model search, training assistant
  train.py          training environment, training jobs, GGUF export, My models (train_script.py runs in the training env)
  machines.py       rented GPU machines over SSH; rented.py: work on them; machine_agent.py runs there
  trainenv.py       where training runs: the Windows environment or WSL (commands, paths, setup)
  evals.py          test bench                                         (eval_script.py runs in the training env)
  insight.py        model insight from file headers, LoRA ΔW, vector space
  builder.py        Model Builder › New model: hardware, size advisor, GPU check, jobs, export, design assistant
  build_script.py   New model training                                 (runs in the training env)
  dataprep.py       Data Prep: sources, cleaning, example writing, the output folder format
  textclean.py      rule-based text quality, shared by the app and the training env
  hf_export.py      weighted Hugging Face dataset mixing               (runs in the training env)
  probe.py          model inspector host     (probe_script.py runs in the training env, on the CPU)
  tools/            agent tools: fs, shell, web, knowledge, hermes (memory, skills, todo…), orchestration
  static/           web UI: vanilla JavaScript, no build step
vscode/             VS Code extension: extension.js (server, editor, diffs), media/ (chat panel)
tests/              pytest suite (one file per module) and tests/js/ (node:test)
docs/               reference guides
docs/manuals/       PDF user manuals, their sources and screenshots; scripts/manuals/ regenerates them
packaging/          PyInstaller spec, Inno Setup script, vendor.ps1 (bundled tools), setup-train-env.ps1, icons, build.ps1
.github/            workflows (tests, release, marketplace), issue and pull request templates
```

## Versioning

Flintbox follows `MAJOR.MINOR.PATCH`. Minor versions add capabilities. Patch versions only fix defects, and their changes
are folded into the next release's notes. Every release ships one installer that contains all five programs. See
[CHANGELOG.md](CHANGELOG.md).

## Privacy

Flintbox does not transfer any information to other networked systems unless you specifically ask for it. It has no
telemetry and no update check. It connects to other systems only for what you set up or start: the model providers
you configure (which may be on another computer or online), web search and web pages the agent fetches when web
access is on, MCP servers and plugin marketplaces you add, the *Extensions* page when you open it (the MCP registry, and the logos of
the items you see: from GitHub, DuckDuckGo's icon service and the address a connector names), and downloads you start (models from Hugging Face or
Ollama, the training environment from PyPI and pytorch.org, llama.cpp converters from GitHub).

Flintbox can be uninstalled from *Windows Settings › Apps*; your data in `~/.flintbox` is kept unless you delete that folder.

## Security

Flintbox runs code and changes files on your machine on a model's behalf; the permission modes decide how much of that
needs your approval. A prompt-injection guard cleans and marks what the agent reads and makes risky actions ask after
it has read outside content; the local API needs an access token; keys are encrypted at rest; an audit log records
what happened; and an administrator can fix settings for a whole computer with a policy file. Read
[docs/security.md](docs/security.md) for the details and a checklist for company use, and [SECURITY.md](SECURITY.md)
for what Flintbox protects against, what it does not, and how to report a vulnerability.

## License

Flintbox is released under the [MIT License](LICENSE).

The installer also contains third-party software – the Python runtime and libraries, uv, MinGit (Git for Windows,
GPL-2.0), Node.js, ripgrep and llama.cpp – each under its own licence. The installed `THIRD-PARTY-NOTICES.txt`
lists them with their licence texts; `packaging/notices.py` generates it during the build. Models, datasets and
other downloads that Flintbox fetches on your request (from Hugging Face, Ollama, plugin marketplaces or the web) are
not part of Flintbox and come under their own licences and terms.

Flintbox is an independent project. It is not affiliated with or endorsed by Anthropic, Microsoft, Ollama, Hugging Face,
Alibaba (Qwen), Meta (Llama), Block (Goose) or the other projects and products whose names appear in this
repository; the names are used only to say what Flintbox works with.

## Acknowledgements

Flintbox's memory, skills and session-search tools follow the design of [Hermes Agent](https://github.com/NousResearch/hermes-agent)
(Nous Research). Plugins and skills use the format of Claude Code plugin marketplaces, so existing marketplaces can
be installed as they are. Model running and conversion rely on [llama.cpp](https://github.com/ggml-org/llama.cpp). The engine's memory planner
follows ideas from [PolyStrata](https://github.com/simplexai-labs/PolyStrata) (reading the card's real free VRAM,
keeping per-token parts on the GPU and moving MoE experts first, an expert cache whose misses the CPU computes, drafting
with the model's own prediction layer, sizing caches to the free RAM).
