# Flintbox

[![Tests](https://github.com/HuszarosMark/flintbox/actions/workflows/tests.yml/badge.svg)](https://github.com/HuszarosMark/flintbox/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/HuszarosMark/flintbox)](https://github.com/HuszarosMark/flintbox/releases/latest)
[![VS Code extension](https://img.shields.io/badge/VS_Code-extension-0a7bbb)](https://marketplace.visualstudio.com/items?itemName=flintbox.flintbox)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Flintbox is a set of five Windows programs for working with open-weight language models on your own computer. You can chat with a model
that edits files and runs commands, ask questions about your documents, prepare training data, fine-tune a model or build a small one,
and share your models with other computers on the network.

It is free and open source, and it is written with ordinary graphics cards in mind: most of it was developed and measured on a laptop with
6 GB of video memory. Your files and conversations stay on your computer unless you connect a service that needs them.

**[Download for Windows](https://github.com/HuszarosMark/flintbox/releases/latest)** ·
**[User manuals](#user-manuals)** ·
**[Quick start](#quick-start)** ·
**[Documentation](#documentation)** ·
**[VS Code extension](https://marketplace.visualstudio.com/items?itemName=flintbox.flintbox)**

<img src="docs/images/architecture.png" alt="Map of the five programs. On your computer: Flintbox RAG and Data Prep read your files and websites and fill knowledge bases and training data; Model Builder makes your own models from the training data; models also come from Hugging Face and Ollama; the engines (llama.cpp, PolyStrata) run them for every program. Web pages and connectors reach the Flintbox agent only through its guard, and other computers reach the models only through Flintbox Serve with a key.">

## User manuals

Step by step, with screenshots and worked examples. Each one starts with a map of how its program works. Click a cover to open the PDF.

<p align="center">
  <a href="docs/manuals/Flintbox-User-Manual.pdf"><img src="docs/images/manual-flintbox.png" width="18%" alt="Flintbox user manual (PDF)"></a>
  <a href="docs/manuals/Flintbox-RAG-User-Manual.pdf"><img src="docs/images/manual-rag.png" width="18%" alt="Flintbox RAG user manual (PDF)"></a>
  <a href="docs/manuals/Flintbox-Data-Prep-User-Manual.pdf"><img src="docs/images/manual-dataprep.png" width="18%" alt="Flintbox Data Prep user manual (PDF)"></a>
  <a href="docs/manuals/Flintbox-Model-Builder-User-Manual.pdf"><img src="docs/images/manual-modelbuilder.png" width="18%" alt="Flintbox Model Builder user manual (PDF)"></a>
  <a href="docs/manuals/Flintbox-Serve-User-Manual.pdf"><img src="docs/images/manual-serve.png" width="18%" alt="Flintbox Serve user manual (PDF)"></a>
</p>

## The programs

| Program | What you do with it | Guide |
|---|---|---|
| **Flintbox** | Work with an agent that reads and changes files, runs commands, searches the web and uses MCP connectors | [Guide](docs/flintbox.md) |
| **Flintbox RAG** | Make knowledge bases from files, network folders and websites, and get answers that name their sources | [Guide](docs/rag.md) |
| **Flintbox Data Prep** | Turn websites, documents and datasets into clean, checked training data | [Guide](docs/data-prep.md) |
| **Flintbox Model Builder** | Fine-tune an open model on that data, or build a small one of your own, and compare the results | [Guide](docs/model-builder.md) |
| **Flintbox Serve** | Offer the models of one computer to others, with access keys, limits and usage figures | [Guide](docs/serve.md) |

They share their settings, models and data, so a knowledge base made in one program can be used in the others right away. The agent is also
available as a chat panel in VS Code ([guide](docs/vscode.md)).

## What is in it

**Models.** Flintbox runs GGUF models itself with llama.cpp, and large mixture-of-experts models with
[PolyStrata](https://github.com/simplexai-labs/PolyStrata). Before a model starts, it looks at the free video memory and RAM and decides what
goes where. Ollama, LM Studio, vLLM and other servers that speak the OpenAI API work as well, and so do cloud services if you want them.

**Agent.** There are 23 built-in tools, MCP connectors, skills, plugins and subagents. Four permission modes range from *Plan*, which only
reads, to *Fully automatic*. Edits the agent makes to files can be undone, and incognito chats are kept in memory only.

**Documents.** Flintbox RAG reads 56 file types, scanned PDFs and the text in pictures. It combines search by words with search by meaning,
and an optional ranking model sorts the results again. A knowledge graph shows which terms of a collection belong together.

**Training.** QLoRA, LoRA, DoRA, full fine-tuning, continued pretraining, DPO and ORPO, on Windows, in WSL or on a rented GPU. A new small model
can inherit layers from a larger one, learn from its output, or start from nothing. The result is always a standard GGUF file that
runs without Flintbox too.

**Looking inside.** The test bench compares a trained model with its base model on questions it has not seen. The inspector shows
neuron activations, attention and how a prediction takes shape from layer to layer.

**Security.** Text from web pages and connectors is treated as untrusted. Once a conversation has read some, commands and other risky
actions ask first, unless you change that setting. Keys are stored encrypted, the agent's actions are written to an audit log, and a company can set its own rules with a
policy file. What this does not protect against is described just as openly in [SECURITY.md](SECURITY.md).

## Measured results

All of this was measured on a laptop with an RTX 3060 (6 GB) and 64 GB of RAM. The linked pages say how, and where the numbers are weak.

| What | Result |
|---|---|
| Speed of Qwen4-35B-A3B at about 3 bits with 16k of context, a model that does not fit on the card | 37 to 42 tokens per second ([engine](docs/engine.md#measured-speeds)) |
| Questions to Hungarian and English documents: the search finds the passage with the answer | 97 % of 225 questions ([search test](docs/search-test.md)) |
| The same questions: the model answers correctly | 94 %, or 96 % when it thinks first ([search test](docs/search-test.md#are-the-answers-right)) |
| Qwen 3.5 4B after a training on PCB knowledge, 80 new questions | 48 correct, 38 before the training ([example](docs/model-builder-results.md#an-example-what-a-training-on-pcb-knowledge-changed)) |

Five models and two engines are compared in the [speed test](docs/speed-test.md).

## System requirements

| | Minimum | Developed and tested on |
|---|---|---|
| Windows | 10 or 11, 64-bit, with the Microsoft Edge WebView2 Runtime (part of Windows 11) | Windows 11 Pro |
| Chat and documents | Any computer that can run a model or reach a model server | RTX 3060 Laptop, 6 GB |
| Training | NVIDIA card with 6 GB of video memory, 16 GB of RAM, about 8 GB of free disk space | RTX 3060 Laptop, 6 GB; 64 GB of RAM |

## Install

1. Download `Flintbox-Setup-<version>.exe` from the [latest release](https://github.com/HuszarosMark/flintbox/releases/latest) (about 120 MB).
2. Run it. It needs no administrator rights and installs into `%LOCALAPPDATA%\Programs\Flintbox`. The installer is not code-signed yet, so
   Windows warns about an *Unknown publisher*. You can compare the file with the SHA-256 checksum on the release page.
3. Choose what you need:

| Setup type | Programs | Downloaded during setup |
|---|---|---|
| **Everything** (default) | All five | About 6 GB for training |
| **Flintbox and Flintbox RAG only** | Flintbox, Flintbox RAG | Nothing |
| **Model server only** | Flintbox Serve | Nothing |
| **Custom** | Your choice | About 6 GB for training on Windows, about 7 GB for training in WSL |

The large download is PyTorch with CUDA and the training libraries. Only Model Builder needs it. You can skip it and install it later
from Model Builder. Without an NVIDIA card, setup takes the much smaller CPU version. Training in WSL is worth a look when a model
barely fits on your card, because it is then many times faster than on Windows ([why](docs/model-builder.md#3--training-environment-windows-or-wsl)).

To update, install the new version over the old one. Your settings, conversations, knowledge bases and models are kept. They are in
`%USERPROFILE%\.flintbox` and also stay there when you uninstall Flintbox, until you delete the folder.

<details>
<summary>Tools that come with the installer</summary>

| Tool | Version | Used for |
|---|---|---|
| llama.cpp (Vulkan and CPU) | b13726 | Running models on NVIDIA, AMD and Intel cards, quantizing |
| llama.cpp converters | b13726 | GGUF files of trained models |
| uv | 0.14.0 | The training environment, MCP servers started with `uvx` |
| Node.js | 26.15.1 | MCP servers started with `npx` |
| MinGit | 2.56.1 | Installing plugins |
| ripgrep | 16.0.0 | The agent's text search |

If Ollama is installed, Flintbox uses its CUDA version of llama.cpp, which is usually faster on NVIDIA cards.

</details>

### VS Code

Install Flintbox first, then search for *Flintbox* in the Extensions view. For editors without Microsoft's marketplace, such as VSCodium or
Cursor, each release has a `flintbox-<version>.vsix` file (*Extensions* › **…** › *Install from VSIX…*). The [extension's guide](vscode/README.md)
describes its settings.

## Quick start

1. **Get a model.** In Flintbox, open *Settings › Models › New connection*. Flintbox finds model servers that are already running, or downloads
   a model that suits your card.
2. **Start a chat.** Choose a working folder and leave the mode on *Ask before changes*: the agent then asks before every change.
3. **Add your documents.** In Flintbox RAG, choose *New knowledge base*, add a folder or a website and an embedding model (`bge-m3` is a good
   choice, also for languages other than English). You can ask questions there, or attach the knowledge base to a chat in Flintbox.
4. **Train, if you want to.** Collect the data in Data Prep and choose QLoRA. Then open the folder in Model Builder, pick a base model that fits
   your card and start.

## Documentation

The [user manuals](#user-manuals) explain the programs step by step. The guides below go into detail.

- **Using it:** [Flintbox](docs/flintbox.md), [Flintbox RAG](docs/rag.md), [Data Prep](docs/data-prep.md), [Model Builder](docs/model-builder.md)
  ([new models](docs/new-model.md), [results](docs/model-builder-results.md), [rented machines](docs/rented-machines.md)),
  [Flintbox Serve](docs/serve.md), [VS Code](docs/vscode.md)
- **When something does not work:** [Troubleshooting](docs/troubleshooting.md)
- **How it works:** [Architecture](docs/architecture.md), [Flintbox engine](docs/engine.md), [Security](docs/security.md),
  [Configuration](docs/configuration.md)
- **Extending it:** [Local API](docs/api.md), [Writing a plugin](docs/plugins.md)
- **Measurements:** [Speed](docs/speed-test.md), [Search](docs/search-test.md), [Stability](docs/stability-test.md)
- **The project:** [Changelog](CHANGELOG.md), [Versioning policy](VERSIONING.md), [Contributing](CONTRIBUTING.md), [Release builds](docs/signing.md)

## Building from source

You need Python 3.12 and [uv](https://docs.astral.sh/uv/). The installer also needs Inno Setup 6 and the GitHub CLI.

```powershell
uv sync
uv run flintbox-desktop                 # also: flintbox-rag, flintbox-dataprep, flintbox-modelbuilder, flintbox-serve
uv run flintbox --app rag --port 7870   # in the browser: core, rag, dataprep, modelbuilder or serve
powershell -File packaging\build.ps1    # programs, installer and VS Code extension, in build\installer
```

[CONTRIBUTING.md](CONTRIBUTING.md) covers the tests and the rules for changes. Releases are built by a public
[workflow](.github/workflows/release.yml) on GitHub, which also installs and starts each one on a clean Windows before it is published.

## Repository layout

| Folder | Contents |
|---|---|
| `flintbox/` | The five programs: one Python package ([source tree](docs/architecture.md#source-tree)). The interface is in `static/`, plain JavaScript without a build step |
| `vscode/` | The VS Code extension |
| `tests/` | Python tests, and JavaScript tests in `tests/js/` |
| `docs/` | The guides; the PDF manuals and their sources are in `docs/manuals/` |
| `packaging/` | Everything for the installer |
| `scripts/` | Measurements, the stability test and the tools that make the manuals |
| `site/` | The [website](https://huszarosmark.github.io/flintbox/) |

## Versions

Flintbox follows [Semantic Versioning](https://semver.org) and has been stable since 1.0.0. A third-digit update only corrects faults, a
second-digit update adds something, and only a new first digit may break what you rely on. The release page offers the newest two
versions. Details are in the [versioning policy](VERSIONING.md), and all changes are in the [changelog](CHANGELOG.md).

## Privacy

Flintbox has no telemetry and does not look for updates of itself. It does not transfer any information to other networked systems unless
you ask for it. It connects to

- the model services you set up, on another computer or online;
- websites, when the agent searches the web or you add a site as a source;
- MCP servers and plugin marketplaces you add;
- the MCP registry, when you open the *Extensions* page. The logos there come from GitHub, DuckDuckGo's icon service and the address a
  connector names;
- Hugging Face, Ollama, PyPI, pytorch.org and GitHub, for downloads you start, and GitHub for the newest PolyStrata version when its page is open;
- a GPU machine you rented, when you train or prepare data on it.

## Security

The agent runs commands and changes files with the rights of your Windows account. How much it may do without asking is your choice, and
the default is to ask. Please read [SECURITY.md](SECURITY.md) to learn what Flintbox protects against, what it does not, and how to report a
vulnerability. Companies find a checklist in the [security guide](docs/security.md#checklist-for-company-use).

## License

Flintbox is released under the [MIT License](LICENSE).

The installer contains other software under its own licences: the Python runtime and libraries, uv, MinGit (Git for Windows, GPL-2.0),
Node.js, ripgrep and llama.cpp. They are listed with their licence texts in `THIRD-PARTY-NOTICES.txt` in the install folder. Models, datasets
and plugins that you download with Flintbox come under the terms of their makers.

Flintbox is an independent project. It is not affiliated with or endorsed by Anthropic, Microsoft, Ollama, Hugging Face, Alibaba (Qwen), Meta
(Llama), Block (Goose) or the other companies and projects named in this repository. Their names only say what Flintbox works with.

## Acknowledgements

Flintbox runs and converts models with [llama.cpp](https://github.com/ggml-org/llama.cpp). Its memory planner follows ideas from
[PolyStrata](https://github.com/simplexai-labs/PolyStrata) ([which ones](docs/engine.md#compared-with-polystrata)). The tools for memory, skills and
searching earlier conversations follow the design of [Hermes Agent](https://github.com/NousResearch/hermes-agent) by Nous Research, and plugins
use the format of Claude Code.
