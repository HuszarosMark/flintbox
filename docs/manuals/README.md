# User manuals

Illustrated user manuals (PDF, English) for every program of the suite:

| Manual | Covers |
|---|---|
| [Flintbox User Manual](Flintbox-User-Manual.pdf) | The coding agent: chats, tools and approvals, permission modes, memory and skills, model connections, extensions |
| [Flintbox RAG User Manual](Flintbox-RAG-User-Manual.pdf) | Knowledge bases, research chat with citations, search modes, embeddings, folder watching |
| [Flintbox LoRA User Manual](Flintbox-LoRA-User-Manual.pdf) | Datasets, LoRA/QLoRA training, My models, the test bench, Insight, the model inspector |
| [Flintbox LLM Builder User Manual](Flintbox-LLM-Builder-User-Manual.pdf) | Building small models: start modes, size advisor, training data, training, design assistant |

The reference documentation for developers and power users is in [`docs/`](../README.md).

## How the manuals are made

The manuals are generated, so they can be rebuilt after every UI change:

```
src/*.md          the text (Markdown; [[fig:name|caption|width]] inserts a numbered figure)
images/*.png      screenshots taken from the running programs
scripts/manuals/  mock_server.py, demo_data.py, capture.py, render.py
```

1. **Screenshots** – `capture.py` creates a demonstration data folder in `build/manual-demo`, starts a scripted
   OpenAI-compatible model server (`mock_server.py`) and the four programs in browser mode, and drives them with
   Playwright in Microsoft Edge:

   ```
   PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 uv run --with playwright python scripts/manuals/capture.py [core rag lora builder]
   ```

2. **PDFs** – `render.py` turns each Markdown file into HTML (cover, contents, numbered figures, page numbers) and
   prints it to PDF with Edge:

   ```
   PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 uv run --with playwright --with markdown python scripts/manuals/render.py [flintbox rag lora builder]
   ```

## Privacy

Screenshots must never show real user data. The capture script therefore uses its own `FLINTBOX_HOME` with synthetic
content only (a demo Python project, a fictional pump-station handbook, fabricated training records), answers model
requests from the mock server, stubs the local engine detection, and rewrites file paths on screen to neutral examples
such as `C:\Users\demo`. Review new screenshots before committing them.
