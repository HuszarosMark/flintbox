# Flintbox documentation

New to Flintbox? Start with the **user manuals** in [manuals/](manuals/README.md): one PDF per program, step by step,
with screenshots and worked examples. The guides below are the reference: how each part works and every option.

| Document | Contents |
|---|---|
| [Architecture](architecture.md) | Processes, ports, the shared data folder, runtimes, jobs, GPU ownership, security model, environment variables |
| [Flintbox](flintbox.md) | Model connections, the agent loop, tools, permission modes, rewind, context management, memory and skills, subagents, MCP and extensions |
| [Flintbox RAG](rag.md) | Sources and extraction, website crawler, chunking, embeddings, hybrid search, research chat, database schema and queries |
| [Flintbox Model Builder](model-builder.md) | Start, adapting a model (QLoRA, LoRA, DoRA, full, continued pretraining, DPO, ORPO), base model search, the training environment (Windows or WSL), runs, the training assistant, sizing |
| [Model Builder › Results](model-builder-results.md) | Output files, My models, test bench, insight |
| [Flintbox engine](engine.md) | llama-server discovery, deployment modes, launch flags, the memory planner (VRAM / RAM), GGUF export, Ollama |
| [Speed test](speed-test.md) | Five models bigger than the graphics card with Flintbox's engine and PolyStrata: speed and right answers in Flintbox and Flintbox RAG on an RTX 3060 laptop |
| [Search test](search-test.md) | How often Flintbox RAG finds the passage with the answer and how often a model answers right: ranking model, passage sizes, versions, pictures |
| [Stability test](stability-test.md) | The finished program under load with a real model: what is checked, and the results |
| [Security](security.md) | Prompt-injection guard, access token, keys at rest, audit log, organization policy, a checklist for company use |
| [Flintbox Data Prep](data-prep.md) | Sources, training types, cleaning, example writing and its checks, the output folder format |
| [Rented machines](rented-machines.md) | Training and Data Prep on a rented GPU (RunPod, Vast.ai, Lambda, any SSH server): setup, costs and limits, security |
| [Flintbox Serve](serve.md) | A model server for other computers: keys, limits, waiting line, HTTPS, start without sign-in, usage, monitoring, API |
| [Model Builder › New model](new-model.md) | Start modes, architectures, size advisor, training data, speed optimizer, output, model inspector (prediction flow) |
| [VS Code](vscode.md) | The VS Code extension: headless server, session settings, security model, building and developing |
| [Local API](api.md) | Using Flintbox from your own scripts and without a window: the token, conversations over a WebSocket, knowledge bases, trainings |
| [Writing a plugin](plugins.md) | Skills, commands, agents and MCP servers in a plugin folder; checking it with `--check-plugin` |
| [Configuration](configuration.md) | `config.json` reference and files on disk |
| [Troubleshooting](troubleshooting.md) | Symptoms, causes and fixes |
| [Release builds](signing.md) | The release workflow on GitHub Actions and the prepared code signing |

Release history: [CHANGELOG.md](../CHANGELOG.md). What the version numbers mean: [VERSIONING.md](../VERSIONING.md). Working on Flintbox itself: [CONTRIBUTING.md](../CONTRIBUTING.md).
