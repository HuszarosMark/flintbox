# User manuals

Illustrated user manuals (PDF, English) for every program of the suite:

| Manual | Covers |
|---|---|
| [Flintbox User Manual](Flintbox-User-Manual.pdf) | The coding agent: chats, tools and approvals, permission modes, memory and skills, model connections, extensions |
| [Flintbox RAG User Manual](Flintbox-RAG-User-Manual.pdf) | Knowledge bases, research chat with citations, search modes, embeddings, folder watching |
| [Flintbox Data Prep User Manual](Flintbox-Data-Prep-User-Manual.pdf) | Sources, training types, rule and model cleaning, example writing and its checks, preference pairs, the result, the data assistant, the folder format |
| [Flintbox Model Builder User Manual](Flintbox-Model-Builder-User-Manual.pdf) | Adapting a model (QLoRA, LoRA, DoRA, full, continued pretraining, DPO, ORPO), base model search, every setting, Windows or WSL, runs, the training assistant, New model, My models, the test bench, Insight, the Inspector |
| [Flintbox Serve User Manual](Flintbox-Serve-User-Manual.pdf) | Setting up a model server, connecting computers, access keys and limits, names for models, encryption, running without anybody signed in, usage and monitoring |

The reference documentation for developers and power users is in [`docs/`](../README.md).

## How the manuals are made

The manuals are generated, so they can be rebuilt after every UI change:

```
src/*.md          the text (Markdown; [[fig:name|caption|width]] inserts a numbered figure)
images/*.png      screenshots taken from the running programs
scripts/manuals/  mock_server.py, demo_data.py, capture.py, render.py, diagrams.py
```

1. **Screenshots** – `capture.py` creates a demonstration data folder in `build/manual-demo`, starts a scripted
   OpenAI-compatible model server (`mock_server.py`) and the five programs in browser mode, and drives them with
   Playwright in Microsoft Edge:

   ```
   PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 uv run --with playwright python scripts/manuals/capture.py [core rag dataprep modelbuilder serve]
   ```

2. **PDFs** – `render.py` turns each Markdown file into HTML (cover, contents, numbered figures, page numbers) and
   prints it to PDF with Edge:

   ```
   PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 uv run --with playwright --with markdown python scripts/manuals/render.py [flintbox rag dataprep modelbuilder serve]
   ```

3. **Architecture diagrams** – `diagrams.py` describes them once for the manuals (`[[arch:rag]]`) and the README. Run it to make the
   pictures in `docs/images/` again; GitHub's *Social preview* takes `social-preview.png` only by hand (*Settings › General*).

## Privacy

Screenshots must never show real user data. The capture script therefore uses its own `FLINTBOX_HOME` with synthetic
content only (a demo Python project, a fictional pump-station handbook, a prepared Data Prep folder, fabricated
training records), answers model requests – the assistants' too – from the mock server, stubs the local engine
detection and the training environment check (so no local WSL distribution appears), and rewrites file paths on screen to neutral examples
such as `C:\Users\demo`. Review new screenshots before committing them.
