# Flintbox – local agent harness

An agent tuned for local models (Qwen, Llama, Mistral… anything behind an OpenAI-compatible endpoint), with Claude
Desktop-style workflow and Hermes-style capabilities. A native desktop application (Windows) that ships as four programs:

| Program | What it is for |
|---|---|
| **Flintbox** | The agent: chat, tools, plugins/MCP, skills, orchestration, Hugging Face model browser, model connections. |
| **Flintbox RAG** | Knowledge bases and research chat: index documents and whole websites, then ask questions – the model reasons, searches the knowledge base first, goes to the web when the knowledge base is not enough, and answers with citations. |
| **Flintbox LoRA** | LoRA/QLoRA training for small models: base model picker (Hugging Face), datasets, training into a folder of your choice, every result as a standalone GGUF + LoRA adapter, "My models" to pick the engine (llama.cpp / Ollama) and add a model to Flintbox by hand; a test bench (what changed after retraining) and model insight (layers, quantization, memory, LoRA change, vector space). |
| **Flintbox LLM Builder** | Build your own small language model: inherit the most important layers of a small model, distill a teacher into a new shape, or train a mini model fully from scratch with its own tokenizer. A size advisor shows what fits and how long it takes on your GPU (or any other), a design assistant (your Flintbox model) helps choose, and the result is one GGUF for Ollama and llama.cpp. See [docs/llm-builder.md](docs/llm-builder.md). |

The four programs share one data folder (`~/.flintbox`): a knowledge base built in Flintbox RAG can be attached to any Flintbox chat
on the right panel's Context tab, and Flintbox LoRA can generate a training dataset from it. Model connections and keys are
shared too. The "Programs" section of the sidebar starts the other programs in one click.

## Install

Download `Flintbox-Setup-x.y.z.exe` from the [Releases](../../releases) page and run it (no admin rights needed: it installs
into your user folder, with Start menu and desktop shortcuts). The installer lets you pick which programs to install
(all four by default; they share one runtime, so all of them together are not bigger). Requires the Microsoft Edge
WebView2 Runtime, which ships with Windows 11.

Optional external tools: [uv](https://docs.astral.sh/uv/) (for `uvx` MCP servers and the LoRA training environment),
Node.js (for `npx` MCP servers), git (plugin catalog refresh, plugin install), Ollama (its bundled `llama-server` powers
the Flintbox engine if you have no llama.cpp of your own).

## Running from source

```powershell
.\start.ps1                       # browser mode: http://127.0.0.1:7860
uv run flintbox-desktop               # Flintbox desktop window from source
uv run flintbox-rag                   # Flintbox RAG
uv run flintbox-lora                  # Flintbox LoRA
uv run flintbox-builder               # Flintbox LLM Builder
uv run flintbox --app rag --port 7870 # any program in browser mode (core | rag | lora | builder)
powershell -File packaging\build.ps1   # exe + installer → build\installer
```

Data lives in `~/.flintbox` (config, sessions, memory, skills); set `FLINTBOX_HOME` to use another folder.
On first start Flintbox imports your Goose providers automatically.

## Features

| Area | What it does |
|---|---|
| **Models** | Any OpenAI-compatible server (llama.cpp, Ollama, LM Studio, vLLM, OpenRouter). Native tool calling plus a fallback parser for Hermes/Qwen `<tool_call>` and `<function=…>` text, `<think>` / `reasoning_content` on a separate channel. A separate subagent model can be set. |
| **Tools** | read/write/edit_file, list_dir, glob, grep (ripgrep when available), run_command (PowerShell/bash, timeouts, background processes: process_output/kill), web_search (DuckDuckGo without a key, optionally Tavily/Brave/SearXNG), web_fetch (HTML → text, paging). |
| **Model connections** | Goose-style wizard: finds running local servers by itself (Ollama, LM Studio, llama.cpp, vLLM, Jan, KoboldCpp…), cloud presets (OpenRouter, OpenAI, Anthropic, Gemini, Groq, Mistral, DeepSeek, Together) or any OpenAI-compatible URL. Model list, context size detection, test message with latency, custom HTTP headers. |
| **Knowledge bases (Flintbox RAG)** | Indexes PDF, Word, PowerPoint, Excel, Markdown, code, HTML and websites (incrementally). Given a web address it crawls the whole site under that path, down to the deepest subpage (links + sitemap.xml, PDF/DOCX attachments, robots.txt respected, adjustable depth and page limit); a refresh only re-processes pages that changed. Keyword (BM25) search with no setup, hybrid semantic search with an embedding model (e.g. `bge-m3` in Ollama). |
| **Research chat (Flintbox RAG)** | A centered chat built for questions: the model thinks first (reasoning shown as a collapsible block), searches the selected knowledge bases with `knowledge_search`, and when they don't cover the question it searches and reads the web (`web_search`, `web_fetch`). Answers cite knowledge base sources as [n] and web pages by URL, in the language of the question. Pick the knowledge bases and switch web access on or off per conversation from the bar above the input. |
| **Models (Hugging Face)** | Browse trending / newest / most popular models with filters for parameter count, format (GGUF, MLX, AWQ, GPTQ, EXL, FP8…), quantization (Q4_K_M, Q8_0…) and "does it fit my machine" (GPU VRAM + RAM). One click: download into Ollama or as GGUF; README and quantization table with real file sizes. |
| **Plugins (MCP)** | stdio, streamable HTTP, SSE. Claude Desktop-compatible `mcpServers` format, one-click import from Claude Desktop, Claude Code, Cursor, VS Code and Goose. **GitHub MCP built in** (official remote server – only needs `GITHUB_TOKEN` under Settings › Secrets). |
| **Lazy tool loading** | With many MCP tools (default: above 12) the schemas stay out of the prompt; the agent loads what it needs with `tool_search`, so a 32k context does not fill up (a technique borrowed from Claude Code). |
| **Permissions** | Plan (read only) · Ask · Auto-edit (edits freely in the working folder) · YOLO. Inline approval cards with diff preview, "always allow" per session, feedback to the agent on rejection. |
| **Rewind** | A checkpoint before every file change; the ↶ button next to your message restores the files and the conversation. |
| **Context management** | Real token usage from the server (ring in the header), automatic trimming of old tool outputs, then LLM summary compaction. |
| **Hermes features** | Persistent memory (USER.md about the user, MEMORY.md for the agent's notes, size-limited) · SOUL.md identity · self-improving **skills** (the agent writes and fixes them itself, SKILL.md format, `~/.claude/skills` is loaded too) · FTS5 search across all past conversations (`session_search`) · `ask_user` clarifying questions. |
| **Orchestration** | `delegate_task`: independent subtasks run in parallel subagents (worker / explorer / verifier roles with limited tool sets), live subagent cards in the UI. `todo_write` plan on the right panel. |
| **Self-check** | "Verify" switch: after every task that changes something, an independent, skeptical verifier subagent runs the tests / checks the files; on FAIL the main agent fixes it (adjustable rounds). Also callable as the `verify_work` tool. |
| **Session context** | Per session: persona, custom instructions ("what to base answers on"), knowledge source files/folders, live session notes (the agent writes them too, they survive compaction). From the project folder automatically: `AGENTS.md`, `CLAUDE.md`, `.flintbox.md`, `.cursorrules`. |
| **Extensions** | Claude Desktop-style browser: 4800+ Claude plugins (the official `claude-plugins-official` marketplace + the Claude directory cache), Anthropic skills (`anthropics/skills`), MCP registry (connectors). One-click install; a plugin's skills, `/commands`, agents (as `delegate_task` roles) and `.mcp.json` servers go live automatically. Custom marketplaces in the config (`marketplaces`). Hooks are not supported. |
| **Slash commands** | `/` in the input: plugin commands and every skill (`$ARGUMENTS`, `$1`… substitution). |
| **LoRA training (Flintbox LoRA)** | **Quick wizard for small models** (base model sized for your machine → data → target, Flintbox picks the parameters), dataset generation from a knowledge base (the local model writes question–answer pairs from your documents), results go to a folder you choose. Training tab: isolated environment (`~/.flintbox/train-env`, GPU/CPU torch in one click), datasets from your own conversations (including tool calls) or JSONL import (messages / ShareGPT / Alpaca), QLoRA 4-bit, trains on assistant replies only, live loss chart, test prompt. On 6 GB VRAM, realistically up to ~4B models. |
| **My models (Flintbox LoRA)** | Every finished training is a model of its own, in its own folder: the LoRA adapter (safetensors and GGUF) and a standalone GGUF (base model + LoRA merged, Q4_K_M…F16). Pick the engine per model – llama.cpp with the standalone GGUF, llama.cpp with a shared base-model GGUF + the adapter, or Ollama – and switch any time. Nothing enters Flintbox's model picker by itself: "Add to Flintbox" / "Remove from Flintbox" per engine. |
| **Test bench (Flintbox LoRA)** | Test sets by hand or from a dataset – held-out examples are removed from training, so it measures on questions the model did not memorize. One run covers the base model, adapters of several training runs (one model load, adapter switching) and any connected model (e.g. the version exported to Ollama). Scores: match with the reference (token F1, ROUGE-L), keywords, reference perplexity, change versus the base model, optional LLM judge; wins/losses against the base, word-level diff highlighting, run-over-run chart. |
| **Flintbox engine (llama.cpp)** | Built-in runner: `llama-server` (bundled with Ollama, or your own llama.cpp folder) with GPU backend detection (CUDA > ROCm > Vulkan). Trained models can run here as a standalone GGUF or as a shared, quantized base-model GGUF (Q4_K_M…F16, reused by every training run) + the LoRA as a separate adapter GGUF with adjustable strength. Starts on first use and stops with the program; `--fit` automatic GPU split, KV-cache quantization, MoE experts on CPU (`--n-cpu-moe`), speculative decoding with a draft model. Downloaded GGUFs run in one click. Settings › Engine. |
| **Insight (Flintbox LoRA)** | Recognizes a model (Hugging Face repo, GGUF, Ollama, local folder, training run) from file headers – without downloading weights. Layer map by component (attention, linear/SSM, MLP, MoE experts, PLE, MTP…) or by quantization type, tensor list per layer; quantization breakdown and size versus other quantizations with a "fits" badge; memory calculator (context, KV-cache f16/q8, MoE offload advice with llama.cpp flags); after LoRA a layer × module heatmap of ‖ΔW‖ or relative change, singular value spectrum and effective rank, comparison of two training runs (cosine similarity per module); a knowledge base's vector space in 2D (PCA) with a question's position and nearest excerpts. |
| **LLM Builder** | Three start modes – *inherit* (keep the most influential layers of a Qwen teacher, chosen by block influence, then heal with distillation), *distill* (new random model with the teacher's tokenizer, trained on its soft targets) and *scratch* (own SentencePiece tokenizer, Llama layout). Architectures: Qwen 3.5 / 3.6 hybrid (Gated DeltaNet + gated attention), Qwen 3 dense, Llama mini. Data: your files and folders, Flintbox RAG knowledge bases, whole web sites (crawled like Flintbox RAG), any number of streamed Hugging Face datasets mixed by weight, teacher-written texts and answers, then optional chat fine-tuning on the Flintbox LoRA datasets. Data quality: rule-based cleaning (site-wide boilerplate, page furniture, broken lines, short or garbled pages, duplicates) and optional cleaning by your Flintbox model; **Prepare data** saves all the training text into a folder you choose. A speed optimizer picks the fastest micro-batch and checkpointing setting that fits (up to 3× faster for small models). Layer-wise (LISA-style) training for bigger models in the same VRAM, 8-bit optimizer, size advisor for any GPU, GPU check (Flintbox's own engines and Ollama models are unloaded; other GPU users are listed), live loss/KL chart, GGUF export (Q8_0 default), My models for Ollama / llama.cpp. |
| **Model inspector (LLM Builder, Flintbox LoRA)** | Look inside a model. *Live view*: type a sentence and see, per layer, which FFN neurons fire for each token (tokens × neurons heat map, a neuron's reactions on click, the model's expected next tokens). *Attention*: a token × token map per head with a guess of its role (previous token, itself, first token, broad context). *Weights*: every matrix as a block heat map with statistics and a value histogram – also for GGUF files (Ollama, llama.cpp, split and MoE models, any quantization), so even a 35B model can be inspected. Runs on the CPU in the training environment, never on the GPU. See [docs/llm-builder.md](docs/llm-builder.md#8--model-inspector). |
| **UI** | Neutral dark/light theme, streaming markdown, collapsible reasoning and tool cards, image paste (for vision models), file drag & drop, working folder picker with a native dialog, search across all conversations, Ctrl+K new session. |

## Layout

```
flintbox/
  agent.py        agent loop, prompt assembly, permissions, compaction, subagents, verification, research mode
  llm.py          OpenAI-compatible streaming client + Hermes/Qwen tool-call parser
  mcp_manager.py  MCP client (stdio / http / sse)
  store.py        SQLite: sessions, messages, FTS5 search, checkpoints
  server.py       FastAPI REST + WebSocket
  desktop.py      desktop shell (pywebview / WebView2), the server runs in the same process
  apps.py         the four programs (Flintbox / Flintbox RAG / Flintbox LoRA / Flintbox LLM Builder), launching each other
  plugins.py      Claude plugin/skill marketplace, MCP registry, slash commands
  connect.py      model connections: local server detection, test, context detection
  rag.py          knowledge bases: text extraction, chunking, site crawler, FTS5 + embedding hybrid search
  hub.py          Hugging Face browser, filters, Ollama pull, GGUF download
  insight.py      model insight: safetensors/GGUF headers, layers, quantization, LoRA ΔW, vector space
  engine.py       Flintbox engine: find/start llama-server, GGUF + LoRA export
  evals.py        test bench: test sets, runs, scoring (eval_script.py runs in the training environment)
  tasks.py        background tasks (indexing, downloads, dataset generation)
  train.py        LoRA environment, datasets, training jobs (train_script.py runs in a separate venv)
  builder.py      LLM Builder: hardware, size advisor, GPU check, data, build jobs, GGUF export, design assistant
  build_script.py LLM Builder training (teacher, tokenizer, layer selection, distillation, layer-wise) – in the venv
  dataprep.py     LLM Builder data preparation: sources, web crawl, model-based cleaning, the prepared data folder
  textclean.py    rule-based text quality (normalising, boilerplate, filters, duplicates) – app and venv
  hf_export.py    Hugging Face datasets mixed by weight – in the venv
  probe.py        model inspector: CPU worker, model sources (built, Hugging Face cache, GGUF, Ollama)
  probe_script.py model inspector worker (activations, attention, weight maps; gguf-py for GGUF) – in the venv
  importers.py    Goose / Claude Desktop / Claude Code / Cursor / VS Code import
  tools/          fs, shell, web, knowledge, hermes (memory, skills, todo…), orchestration
  static/         web UI (vanilla JS, no build step)
docs/             llm-builder.md
packaging/        PyInstaller spec (4 exes, shared _internal), Inno Setup script (selectable components), icons, build.ps1
```

## Tips for local models

- With a 32k context keep lazy tool loading on; for GitHub MCP the `X-MCP-Toolsets` header narrows the tool set.
- On a slow machine give subagents a smaller model (Settings › Models) and set parallel subagents to 1 if the server is single-slot.
- stdio MCP servers need Node.js for `npx` and uv for `uvx`.
- Large MoE models cannot be trained on a small GPU; train a smaller (1–4B) sibling, or the same script on a rented GPU.
- Research chat works best with a model that reasons (Qwen3 / QwQ-style `<think>` output); smaller models benefit from a knowledge base with an embedding model.
