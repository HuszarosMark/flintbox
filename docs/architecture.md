# Architecture

This document describes how the five Flintbox programs are put together, where they keep their data, which processes
they start, and what crosses the network.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/architecture-dark.png">
  <img src="images/architecture-light.png" alt="Map of the five programs. On your computer: Flintbox RAG and Data Prep read your files and websites and fill knowledge bases and training data; Model Builder makes your own models from the training data; models also come from Hugging Face and Ollama; the engines (llama.cpp, PolyStrata) run them for every program. Web pages and connectors reach the Flintbox agent only through its guard, and other computers reach the models only through Flintbox Serve with a key.">
</picture>

Each [manual](manuals/README.md) starts with a map like this of its own program.

## Process model

Each program is the same executable code with a different *app* setting. A program runs as **one process** that
holds both the user interface and the API server:

```
Flintbox Model Builder.exe
 ├─ WebView2 window (pywebview) ───────────── http://127.0.0.1:7880 ─┐
 └─ uvicorn + FastAPI (same process) ◄──────────────────────────────┘
     ├─ background tasks (asyncio): indexing, downloads, data preparation
     ├─ child process: training / build / inspector worker  (Python in ~/.flintbox/train-env)
     ├─ child process: llama-server per running Flintbox engine model
     └─ child process: MCP servers (stdio)
```

| Program | `--app` | Exe | Port | Views |
|---|---|---|---|---|
| Flintbox | `core` | `Flintbox.exe` | 7860 | chat, extensions |
| Flintbox RAG | `rag` | `Flintbox RAG.exe` | 7870 | research chat, knowledge bases |
| Flintbox Data Prep | `dataprep` | `Flintbox Data Prep.exe` | 7900 | data preparation |
| Flintbox Model Builder | `modelbuilder` | `Flintbox Model Builder.exe` | 7880 | start, adapt a model, new model, My models, test bench, insight, inspector |
| Flintbox Serve | `serve` | `Flintbox Serve.exe` | 7890 | server, models offered, access keys, usage, network and security, models hub |

Flintbox LoRA (`lora`, 7880) and Flintbox LLM Builder (`builder`, 7890) were merged into Flintbox Model Builder in 0.16;
`--app lora` and `--app builder` open it, and the installer removes the old programs and their shortcuts.

- If the preferred port is taken, the program uses a free port. `FLINTBOX_PORT` overrides the port.
- Each program allows **one instance** (a named mutex per program).
- On Windows the process puts its children in a **job object**. Closing the window ends every child process:
  training, llama-server, MCP servers and background shell commands. A sibling program started from the sidebar
  is launched detached, so it outlives the program that started it.
- **Headless mode.** `<any exe> --headless [--port N] [--parent-pid P]` runs the Flintbox (core) server without a window
  and without the single-instance lock. Its port is the first free one from 7895 upwards unless `--port` is given.
  It exits when process `P` ends. The VS Code extension starts one per VS Code window. See [VS Code](vscode.md).
- **Flintbox Serve is two processes.** The window only shows the pages of a background process (`Flintbox Serve.exe --server`),
  which holds the local API on 7890 and the model server for the network on 7850 (`share.py`, `serve.py`). A locked file,
  `serve/serve.lock`, makes sure there is one per data folder; the Flintbox window looks at it and does not share models
  meanwhile. `serve/serve.json` says where the pages are.
- The UI is static HTML/CSS and vanilla JavaScript served by the same server. There is no build step and no external
  web assets.

## The shared data folder

All five programs read and write one folder: `~/.flintbox` (`%USERPROFILE%\.flintbox`), or the folder named by `FLINTBOX_HOME`.
When one program saves `config.json`, the others notice the new modification time and reload it.

```
~/.flintbox/
  config.json            providers, active model, permissions, secrets, engine and training settings
  flintbox.db                sessions, messages (FTS5), file checkpoints
  SOUL.md                the agent's identity
  memory/                USER.md (about you), MEMORY.md (the agent's notes)
  skills/                skills written by the agent (SKILL.md format)
  personas/              personas (Markdown with front matter)
  plugins/  marketplaces/  installed plugins and marketplace caches
  rag/rag.db             knowledge bases: collections, documents, chunks, vectors, FTS5 index
  rag/watch.lock, watch.json   folder watcher: which process runs it, and its state
  models/gguf/           shared base-model GGUFs for the Flintbox engine (when no training folder is set)
  train/
    datasets/            JSONL datasets kept from Flintbox LoRA (Model Builder can still train on them)
    jobs/<id>/           one folder per training, build or export job: job.json, log.txt, metrics.jsonl
  dataprep/
    folders/<name>/      Data Prep output folders (default location; format in data-prep.md)
    projects.json        saved Data Prep setups
    folders.json         finished Data Prep folders (the Builder lists them)
  train-env/             Python 3.12 virtual environment for training and inspection
  tools/                 llama.cpp converter sources, an optional llama.cpp binary folder
  serve/                 Flintbox Serve: usage.db (figures), server.crt and server.key (certificate made here)
  backups/               copies of flintbox.db, rag.db, usage.db and config.json (see below)
  logs/                  program and llama-server logs
```

Training and build results can be written to a folder you choose (Model Builder › Adapt a model › Output; New model ›
Output). Job metadata always stays under `train/jobs`, so *My models* finds every result.

### Database changes, backups and recovery

`flintbox/datafiles.py` is the only place that opens the three SQLite files.

- **Migrations.** `store.py`, `rag.py` and `serve.py` each have a list `MIGRATIONS`; the file's `PRAGMA user_version` says how
  many of them it has. Opening a file with fewer runs the missing ones in one transaction, after a backup: all of them take
  effect or none. Several programs may start at once; one migrates, the others wait. A file made by a newer Flintbox is
  refused with a message instead of being changed.
- **Backups.** Made with SQLite's backup function, so a copy taken while a program writes is complete. Reasons: `upgrade`,
  `daily`, `manual`, `restore` (what was there before a restore) and `damaged`; the last few of each are kept.
- **Recovery.** A file that fails SQLite's check at the start is renamed and kept, and the newest good backup takes its place;
  the window says so. `config.json` is handled the same way.

## Runtimes

| Runtime | Used for | Installed by |
|---|---|---|
| Embedded Python (PyInstaller) | The four programs | The installer |
| Bundled tools (`<install folder>/tools`) | uv/uvx, MinGit, Node.js, ripgrep, llama.cpp (Vulkan + CPU), GGUF converters | The installer; put at the front of `PATH` at start-up (llama.cpp excepted, see below) |
| `~/.flintbox/train-env` (~6 GB) | Training and building (when Windows is the chosen backend), the test bench, the model inspector, Hugging Face dataset streaming | **Downloaded by the installer** when the *Training environment* component is selected (only useful with Flintbox Model Builder), or later with one click in it. Contents: Python 3.12, PyTorch (CUDA 12.8 or CPU build), transformers, peft, accelerate, datasets, bitsandbytes; flash-linear-attention and triton-windows for Qwen 3.5 models |
| WSL: `~/.flintbox/train-env` in `FlintboxTrain`, Flintbox's own Ubuntu 24.04 distribution (~7 GB) | Training, building and the GGUF export when WSL is the chosen backend (Model Builder › Adapt a model › Training environment) | The installer's *Training environment – WSL* component (it asks where the distribution goes) or *Install Ubuntu and set up* in Model Builder: the distribution, uv into `~/.local/bin`, Python 3.12, PyTorch (CUDA 12.8), the training libraries, Liger kernels, flash-linear-attention. Started with `wsl.exe -d <distribution> --exec`; see [Model Builder › Training environment](model-builder.md#3--training-environment-windows-or-wsl) |
| `llama-server` | Flintbox engine (GGUF inference) | The first that sees a GPU of: your own llama.cpp folder, `PATH`, Ollama's CUDA build, the bundled Vulkan build |
| llama.cpp converters | GGUF export | Your own checkout in `~/.flintbox/tools/llama.cpp` if present, otherwise the bundled copy |
| Ollama | Optional runtime and model store | You |

The application never imports PyTorch. Everything that needs it runs as a child process in the training
environment and reports progress as JSON lines. A failed training therefore cannot take the program down with it.

## Jobs and tasks

- **Tasks** are in-process asyncio jobs: indexing, downloads, dataset generation, data preparation. Each has
  progress, a detail line and a stop flag that is checked between units of work.
- **Training jobs** are child processes with a folder under `train/jobs/<id>`. The folder holds `job.json`
  (configuration and state), `log.txt` (the full log) and `metrics.jsonl` (one JSON object per reported step). Jobs keep running when you switch views. Stopping a
  job kills the whole process tree.

## GPU ownership

Before a training or build job starts, Flintbox:

1. stops the models that Flintbox's own engine is running;
2. asks Ollama to unload its loaded models (`keep_alive: 0`);
3. lists every other process that still holds GPU memory, so you can close it.

The Builder's design assistant uses your chat model, so it is refused while a build is running. Flintbox Data Prep
also uses the chat model (cleaning, writing examples) and runs in its own process: prepare the data before a build, not
during one. The model inspector runs on the CPU and never competes for the GPU.

## Network and security model

- The servers bind to `127.0.0.1` only. Nothing listens on other network interfaces.
- The API and WebSockets need the access token from `~/.flintbox/.api-token` (header, bearer, the desktop window's
  HttpOnly cookie, or `?token=` for WebSockets); engine model ports need their own API keys. See
  [Security](security.md#the-local-server-and-its-access-token).
- Browser access is limited to the programs' own pages and VS Code. Cross-origin requests (CORS) are allowed only
  from `vscode-webview://` origins, and state-changing requests or WebSockets from any other origin, including
  another local port, are refused. Pages carry a strict Content-Security-Policy.
- Text the agent reads passes the prompt-injection guard (`guard.py`); actions after outside content ask first; the
  audit log (`audit.py`) records tool calls and approvals; `policy.py` applies an organization policy from
  `%ProgramData%\Flintbox\policy.json`. See [Security](security.md).
- Incognito conversations (`incognito.py`, `store.py`) live in a database in memory. Their ids have a prefix, so code that
  uses an ended one gets an error and never reaches the database on the disk.
- Outbound traffic happens only when you cause it:
  - requests to the model providers you configure;
  - web search and web fetch (agent tools, the research chat);
  - crawling the websites you add as sources;
  - Hugging Face API calls and downloads;
  - plugin and marketplace downloads from GitHub;
  - the *Extensions* page: the MCP registry, and the logos of the items on screen (GitHub, DuckDuckGo's icon service, the
    address a connector names; public addresses only, kept in `~/.flintbox/cache/logos`);
  - remote MCP servers you enable.
- Secrets and provider API keys live in `config.json`, encrypted with Windows DPAPI, and are referenced as `${NAME}`
  in provider headers and MCP configurations. The settings API returns them masked (`••••••••`). Saving a masked value
  keeps the stored one.
- The agent's power is limited by the permission mode. *Plan* is read-only. *Ask* requires approval for every
  write, command and MCP call. *Auto-edit* allows file edits, and commands that stay in the folder (`cmdcheck.py`), inside the working folder only. *YOLO* allows everything.
  A chat can also be limited to its working folder (`file_scope`, used by the VS Code extension): writes outside it
  are refused, and in YOLO commands are checked as in Auto-edit.
  Every file change is checkpointed and can be rewound.
- Hugging Face models are loaded with `trust_remote_code` **off**. It runs a repository's own Python code, so it is
  a per-training switch in Model Builder's settings, and you turn it on yourself.

## Environment variables

| Variable | Effect |
|---|---|
| `FLINTBOX_HOME` | Data folder instead of `~/.flintbox` |
| `FLINTBOX_APP` | Program for `python -m flintbox`: `core`, `rag`, `dataprep`, `modelbuilder`, `serve` (`lora` and `builder` open Model Builder) |
| `FLINTBOX_PORT` | Port override for the desktop programs |
| `FLINTBOX_GGUF_PY` | Path to a llama.cpp `gguf-py` folder, for the inspector |
| `OLLAMA_HOST` | Ollama address (default `http://127.0.0.1:11434`) |
| `HF_TOKEN`, `HF_HOME`, `HF_HUB_CACHE` | Hugging Face authentication and cache location (also settable under Secrets) |
| `CUDA_VISIBLE_DEVICES` | Restricts training jobs to particular GPUs |
