"""The architecture diagrams: one description of each program, drawn for the PDF manuals and for the README.

render.py puts them into the manuals ([[arch:rag]] in a source file). Run as a program, this file makes the pictures of the
repository's front page in docs/images/: the diagrams in a light and a dark version, the covers of the manuals and the
picture that websites show for a link to the repository (GitHub › Settings › Social preview; it has to be uploaded there).

    uv run --no-project --with playwright --with markdown python scripts/manuals/diagrams.py

What is written here must be true of the code: check it when a program changes.
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "docs" / "images"

# key: (title, [row, …], what holds for all rows). Row: (step, [(box, text, techniques), …]); the rows are read from top to bottom.
DIAGRAMS = {
    "overview": ("Flintbox: from your material to a model at work", [
        ("Material", [
            ("Your documents", "Files, folders, whole websites", []),
            ("Hugging Face", "Open-weight models and datasets", []),
            ("Your conversations", "What the agent did for you, as examples", [])]),
        ("Knowledge and data", [
            ("Flintbox RAG", "Knowledge bases with sources. They attach directly to every chat below", ["hybrid search", "rank fusion", "reranking", "knowledge graph"]),
            ("Flintbox Data Prep", "Clean text, chat examples and preference pairs, each one checked", ["LLM cleaning", "grounding check"])]),
        ("Models of your own", [
            ("Adapt", "Flintbox Model Builder retrains an open model", ["QLoRA", "DoRA", "DPO", "ORPO"]),
            ("Build", "A new small model that learns from a teacher", ["block influence", "distillation"]),
            ("Test and inspect", "Same questions before and after; a look inside", ["logit lens", "attention maps"])]),
        ("Run", [
            ("Flintbox engine", "llama.cpp with a plan for your graphics card", ["MoE split", "expert cache", "MTP drafting"]),
            ("PolyStrata", "Mixture-of-experts models larger than the card", ["MoE offloading"]),
            ("Any other server", "Ollama, LM Studio, vLLM, cloud services", ["OpenAI API"])]),
        ("Use", [
            ("Flintbox", "An agent with tools, on your files", ["MCP", "skills", "subagents"]),
            ("VS Code", "The same agent in the open folder", ["diffs", "approvals"]),
            ("Flintbox Serve", "The models for your whole network", ["keys", "fair queue", "HTTPS"])]),
    ], "Runs on your computer · no telemetry · every server on 127.0.0.1 until you share it · keys encrypted · prompt-injection guard"),
    "flintbox": ("How Flintbox works on a request", [
        ("Request", [
            ("You", "A task in plain language, with files or pictures", []),
            ("Context", "Identity, memory, project rules, attached knowledge bases", ["AGENTS.md", "personas"])]),
        ("Think", [
            ("Language model", "Local or in the cloud; answers, or asks for a tool", ["native tool calls", "Hermes parser"]),
            ("Context management", "Long conversations keep fitting", ["compaction by the model", "tools on demand"])]),
        ("Check", [
            ("Prompt-injection guard", "Cleans and marks what was read; risky actions ask", ["taint tracking", "secret filter"]),
            ("Permission mode", "Plan, ask, edit freely or fully automatic", ["approval cards"]),
            ("Repetition check", "Stops a model that goes in circles", [])]),
        ("Act", [
            ("Built-in tools", "Files, commands, web, knowledge, memory", ["checkpoints", "rewind"]),
            ("Connectors", "Other programs and services", ["MCP: stdio, HTTP, SSE", "OAuth"]),
            ("Subagents", "Parallel work, each with a fresh context", ["worker", "explorer"])]),
        ("Verify", [
            ("Independent verifier", "When switched on: checks the result against the real files; a failure goes back to the agent", ["self-check"]),
            ("Answer", "Every step stays visible; edits by the file tools can be undone", [])]),
    ], "Audit log with a hash chain · incognito chats in memory only · organization policy"),
    "rag": ("How Flintbox RAG finds an answer", [
        ("Read", [
            ("Files and folders", "56 file types; scanned pages are read too", ["OCR", "folder watching"]),
            ("Websites", "Every page below an address", ["sitemaps", "robots.txt"])]),
        ("Index", [
            ("Chunking", "Along headings and pages; every part of a table keeps its column names", ["structure-aware", "source line in every chunk"]),
            ("Word index", "Always there, needs no model", ["SQLite FTS5", "BM25"]),
            ("Meaning index", "With an embedding model of your choice", ["embeddings", "1-bit pre-search"])]),
        ("Search", [
            ("By words", "The 40 best passages, also inflected forms", ["BM25"]),
            ("By code or number", "KX-40 or E12 exactly as written", ["counts double"]),
            ("By meaning", "The 40 nearest passages", ["cosine similarity"])]),
        ("Rank", [
            ("Fusion", "The three lists become one; a passage high in several wins", ["reciprocal rank fusion"]),
            ("Second look", "A small model reads question and passage together", ["cross-encoder reranking", "on the processor"])]),
        ("Answer", [
            ("Research chat", "Thinks, searches, rewords the question, then the web if allowed", ["agentic RAG", "citations [n]"]),
            ("Knowledge graph", "Terms, connections and topics, counted without a model", ["NPMI", "Louvain"])]),
    ], "Everything in one local SQLite file · works without an embedding model · shared with Flintbox and Data Prep"),
    "dataprep": ("How Flintbox Data Prep makes training data", [
        ("Collect", [
            ("Websites and files", "The same reader as Flintbox RAG", ["crawler", "OCR"]),
            ("Datasets", "Streamed from Hugging Face, mixed by weight", ["streaming"]),
            ("Conversations", "The agent's real work, with its tool calls", [])]),
        ("Clean", [
            ("Rules", "Menus, cookie notices and broken lines out", ["boilerplate detection"]),
            ("Duplicates", "The same document or paragraph only once", ["deduplication"]),
            ("Your model", "Rewrites a page into clean running text, content unchanged", ["LLM cleaning", "answer cache"])]),
        ("Write", [
            ("Chat examples", "Questions and answers from every piece of text", ["synthetic data", "JSON output"]),
            ("Preference pairs", "The grounded answer against one written without the source", ["for DPO and ORPO"])]),
        ("Check", [
            ("Grounding", "The answer must be found in the source", ["word overlap"]),
            ("Judge", "A pair stays only when one answer is clearly worse", ["LLM as a judge"]),
            ("Split", "Test questions never appear in training", ["held-out set"])]),
        ("Hand over", [
            ("One folder", "Text, examples, pairs and a manifest that says what was dropped and why", ["JSONL", "manifest"]),
            ("Flintbox Model Builder", "Lists the folder for every method it suits", [])]),
    ], "The model can be local, on a rented GPU or a paid service · your own files go to another computer only after you allow it"),
    "modelbuilder": ("How Flintbox Model Builder makes a model", [
        ("Start", [
            ("Base or teacher model", "Search with a memory estimate for your card", ["Hugging Face"]),
            ("Training data", "A folder from Flintbox Data Prep", ["chat", "pairs", "text"]),
            ("Computer", "Windows, WSL or a rented GPU over SSH", ["pinned host key", "time limit"])]),
        ("Adapt or build", [
            ("Adapters", "Small additions to a frozen model", ["QLoRA 4-bit NF4", "LoRA", "DoRA", "rsLoRA"]),
            ("Preferences", "From better and worse answers", ["DPO", "ORPO"]),
            ("New model", "Inherits the most influential layers, or learns from scratch", ["block influence", "logit distillation", "Gated DeltaNet"])]),
        ("Fit the card", [
            ("Less memory", "Large models on a small card", ["gradient checkpointing", "8-bit AdamW", "layer-wise training"]),
            ("More speed", "Kernels for the slow parts", ["Liger", "Triton"]),
            ("Safe runs", "A stopped training goes on", ["checkpoints", "Continue"])]),
        ("Judge", [
            ("Test bench", "Base model and trainings side by side", ["token F1", "ROUGE-L", "perplexity", "LLM judge"]),
            ("Insight", "What the training changed", ["ΔW heat maps", "effective rank"]),
            ("Inspector", "What happens while it reads", ["logit lens", "attention maps"])]),
        ("Run", [
            ("Standard files", "Use them anywhere, also without Flintbox", ["GGUF", "safetensors"]),
            ("My models", "One click into Flintbox, llama.cpp or Ollama", ["merged", "base + adapter"])]),
    ], "PyTorch runs as a process of its own: a failed training cannot take the program down"),
    "serve": ("How Flintbox Serve answers a request", [
        ("Clients", [
            ("Flintbox", "On the other computers of the network", ["certificate pinning"]),
            ("Any program", "That can use an OpenAI-compatible server", ["/v1", "streaming"])]),
        ("Gate", [
            ("Encryption", "Your certificate, or one made here", ["HTTPS"]),
            ("Access key", "Per person, with an end date and allowed models", ["SHA-256 hashed"]),
            ("Limits", "Requests per minute, tokens per day, networks", ["429 with Retry-After"])]),
        ("Queue", [
            ("Waiting line", "Priority first, then whoever has the fewest running", ["fair scheduling"]),
            ("Names of your own", "company-chat stays, the model behind it can change", ["fallback model"])]),
        ("Run", [
            ("Flintbox engine", "llama.cpp, several requests at once", ["parallel slots", "shared KV cache"]),
            ("PolyStrata", "Mixture-of-experts models larger than the card", ["MoE offloading"]),
            ("Other servers", "Ollama, LM Studio, another Flintbox", [])]),
        ("Watch", [
            ("Usage", "Tokens, waiting time and speed per key; never the texts", ["CSV export"]),
            ("Monitoring", "For your own dashboards", ["Prometheus /metrics", "/health"])]),
    ], "One background process without a window · starts with the computer · no cloud account"),
}

CSS = """
.arch { --bg:#fff; --row:#f4f6f8; --box:#fff; --line:#d5dae0; --text:#1d2127; --soft:#59616b; --acc:#2f7d5b; --tag:#e6f2ec; --tagt:#1f6446;
  font-family:'Segoe UI','Helvetica Neue',Arial,sans-serif; color:var(--text); background:var(--bg); text-align:left; }
.arch.dark { --bg:#0d1117; --row:#161b22; --box:#0d1117; --line:#30363d; --text:#e6edf3; --soft:#9aa4af; --acc:#4fb286; --tag:#12352a; --tagt:#8fe0bb; }
.arch .r { display:grid; grid-template-columns:8.6em 1fr; background:var(--row); border:1px solid var(--line); border-radius:.7em; break-inside:avoid; }
.arch .s { display:flex; align-items:center; gap:.6em; padding:.7em .4em .7em .8em; font-weight:700; line-height:1.2; }
.arch .s i { flex:none; width:1.75em; height:1.75em; border-radius:50%; background:var(--acc); color:var(--bg); font-style:normal; display:grid; place-items:center; font-size:.86em; }
.arch .b { display:grid; grid-auto-flow:column; grid-auto-columns:1fr; gap:.6em; padding:.6em; }
.arch .x { background:var(--box); border:1px solid var(--line); border-radius:.5em; padding:.55em .7em .6em; }
.arch .x b { display:block; } .arch .x p { margin:.1em 0 0; color:var(--soft); font-size:.9em; line-height:1.38; }
.arch .t { display:flex; flex-wrap:wrap; gap:.3em; margin-top:.45em; }
.arch .t span { background:var(--tag); color:var(--tagt); border-radius:.35em; padding:.1em .5em; font-size:.79em; font-weight:600; line-height:1.45; }
.arch .a { height:1em; margin-left:4.3em; width:2px; background:var(--acc); position:relative; }
.arch .a::after { content:""; position:absolute; left:-.25em; bottom:-1px; border:.33em solid transparent; border-top-color:var(--acc); border-bottom:0; }
.arch .f { margin-top:.7em; border:1px dashed var(--acc); border-radius:.6em; padding:.5em .8em; color:var(--soft); font-size:.88em; text-align:center; }
"""


def draw(key: str, dark: bool = False) -> str:
    _, rows, foot = DIAGRAMS[key]
    e = html.escape
    out = []
    for n, (step, boxes) in enumerate(rows, 1):
        cells = "".join(f'<div class="x"><b>{e(name)}</b><p>{e(text)}</p>' + (
            '<div class="t">' + "".join(f"<span>{e(t)}</span>" for t in tags) + "</div>" if tags else "") + "</div>" for name, text, tags in boxes)
        out.append(f'<div class="r"><div class="s"><i>{n}</i>{e(step)}</div><div class="b">{cells}</div></div>')
    return f'<div class="arch{" dark" if dark else ""}">' + '<div class="a"></div>'.join(out) + f'<div class="f">{e(foot)}</div></div>'


def in_words(key: str) -> str:
    """The diagram as a sentence, for those who do not see the picture."""
    title, rows, _ = DIAGRAMS[key]
    return title + ". " + " ".join(f"{n}. {step}: {', '.join(b[0] for b in boxes)}." for n, (step, boxes) in enumerate(rows, 1))


SOCIAL = """<div style="width:1280px;height:640px;background:#0d1117;color:#e6edf3;font-family:'Segoe UI',sans-serif;padding:70px 80px;box-sizing:border-box;
 display:flex;flex-direction:column;position:relative;overflow:hidden"><div style="position:absolute;right:-330px;top:-330px;width:640px;height:640px;border:3px solid #1f3b31;border-radius:50%%"></div>
 <div style="position:absolute;right:-230px;top:-230px;width:440px;height:440px;border:3px solid #2f7d5b;border-radius:50%%"></div>
 <div style="display:flex;align-items:center;gap:30px"><div style="width:92px;height:92px;border:9px solid #e6edf3;border-radius:22px;display:grid;place-items:center;font:700 56px 'Segoe UI'">F</div>
 <div style="font-size:84px;font-weight:700;letter-spacing:-2px">Flintbox</div></div>
 <div style="font-size:39px;line-height:1.32;margin-top:44px;max-width:1010px">Run, ground, fine-tune, build and serve open-weight language models on your own Windows PC</div>
 <div style="flex:1"></div><div style="display:flex;flex-wrap:wrap;gap:14px">%s</div></div>"""

# the covers on the front page are shown 160 pixels wide: larger letters than on the real ones
COVER = """<div style="width:360px;height:480px;background:#16181c;color:#f2f3f5;font-family:'Segoe UI',sans-serif;padding:34px 30px;box-sizing:border-box;
 display:flex;flex-direction:column;border-radius:14px"><div style="display:flex;align-items:center;gap:14px;font-size:30px;font-weight:600">
 <div style="width:44px;height:44px;border:5px solid #f2f3f5;border-radius:11px;display:grid;place-items:center;font:700 26px 'Segoe UI'">F</div>Flintbox</div>
 <div style="font-size:52px;font-weight:700;line-height:1.05;letter-spacing:-1px;margin-top:62px">%s</div>
 <div style="font-size:24px;line-height:1.3;color:#b9bec7;margin-top:18px">%s</div><div style="flex:1"></div>
 <div style="font-size:25px;font-weight:600;color:#7fd1a8;border-top:3px solid #2f7d5b;padding-top:16px">User manual · PDF</div></div>"""


def main():
    from playwright.sync_api import sync_playwright
    sys.path.insert(0, str(HERE))
    import render
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)

        def shot(body: str, name: str, width: int, height: int = 100, scale: float = 2, css: str = "", what: str = "body > *"):
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=scale)
            page.set_content(f"<!DOCTYPE html><meta charset='utf-8'><style>{css}\nbody{{margin:0}}</style>{body}")
            page.locator(what).first.screenshot(path=str(OUT / name), omit_background=True)
            page.close()
            print(f"docs/images/{name}  {(OUT / name).stat().st_size / 1000:.0f} kB")
        for key in DIAGRAMS:
            for dark in (False, True):
                shot(draw(key, dark), f"architecture-{key}-{'dark' if dark else 'light'}.png", 1000, css=CSS + ".arch{font-size:15px;padding:4px}")
        for key in render.BOOKS:
            title, about, _ = render.BOOKS[key]
            shot(COVER % (title.removeprefix("Flintbox ") if title != "Flintbox" else "The agent", about), f"manual-{key}.png", 360, 480, 1.5)
        tags = "".join(f'<span style="background:#12352a;color:#8fe0bb;border-radius:10px;padding:8px 18px;font-size:25px;font-weight:600">{t}</span>'
                       for t in ("AI agent + MCP", "Hybrid RAG", "QLoRA · DPO", "Distillation", "llama.cpp", "MoE on small GPUs", "Local and private"))
        shot(SOCIAL % tags, "social-preview.png", 1280, 640, 1)
        browser.close()


if __name__ == "__main__":
    main()
