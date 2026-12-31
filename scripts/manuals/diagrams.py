"""The architecture diagrams: nodes and arrows, drawn as SVG for the PDF manuals and as pictures for the README.

The shape and the colour of a node say what it is (KINDS); an arrow is something that really goes from one to the other.
render.py puts a diagram into a manual ([[arch:rag]] in a source file). Run as a program, this file makes the pictures of the
repository's front page in docs/images/: the overview in the colours of the covers, the covers of the manuals and the picture
that websites show for a link to the repository (GitHub › Settings › Social preview; it has to be uploaded there).

    uv run --no-project --with playwright --with markdown python scripts/manuals/diagrams.py

What is written here must be true of the code: check it when a program changes.
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "docs" / "images"

# kind: (shape, fill, line, name in the legend)
KINDS = {
    "program": ("box", "#dff3e8", "#2f7d5b", "Flintbox program"),
    "step": ("box", "#f1f3f5", "#8a939d", "step"),
    "store": ("cylinder", "#dfeafb", "#3d6fb6", "stored on your computer"),
    "model": ("hexagon", "#ece6fb", "#6b5bb5", "language model"),
    "gate": ("diamond", "#fdeacb", "#c27c0e", "check"),
    "outside": ("cloud", "#fbe3df", "#b9503f", "outside your computer"),
    "person": ("pill", "#d9f1f5", "#2a8796", "you, and what you get"),
    "file": ("page", "#fffbe6", "#a08a1f", "your files"),
}
# The front page wears the colours of the manuals' covers: black, grey and green. It has its own background, because GitHub shows
# it on light, dark and dimmed pages. Green is what belongs to Flintbox; everything else is grey and told apart by its shape.
COVER_KINDS = KINDS | {
    "program": ("box", "#1b3a2d", "#4fb286", "Flintbox program"),
    "store": ("cylinder", "#24282e", "#7d8691", "stored on your computer"),
    "model": ("hexagon", "#24282e", "#7d8691", "runs the models"),
    "gate": ("diamond", "#16181c", "#7fd1a8", "security check"),
    "outside": ("outline", "none", "#7d8691", "outside your computer"),
    "file": ("page", "#24282e", "#7d8691", "your files"),
}
PRINT = {"kinds": KINDS, "ink": "#1d2127", "soft": "#4d5560", "back": "#ffffff", "arrow": "#5b6570", "area": "#c3c9d0", "inside": "none", "letters": (16, 13), "line": 2}
FRONT = {"kinds": COVER_KINDS, "ink": "#f2f3f5", "soft": "#b9bec7", "back": "#16181c", "arrow": "#8d96a1", "area": "#2f7d5b", "inside": "#1a1d21", "letters": (18, 14.5), "line": 1.6}

# Each diagram: width, height, its areas (x, y, w, h, label), nodes and arrows.
# node: name: (kind, centre x, centre y, w, h, title, text); arrow: (from, side, to, side, label, options).
# Sides: l r t b, with an offset along the side: "r-12". Options: via=[(x, y), …] corners, dash, at=(x, y) place of the label.
DIAGRAMS = {
    "overview": ("How the five Flintbox programs work together", 1240, 690, [(196, 18, 806, 654, "Your computer · closed to the network until you share something")], {
        "web": ("outside", 92, 130, 150, 64, "Websites", ""),
        "docs": ("file", 278, 223, 118, 60, "Your files", ""),
        "rag": ("program", 440, 130, 164, 72, "Flintbox RAG", "search with sources"),
        "kb": ("store", 648, 130, 140, 84, "Knowledge\nbases", ""),
        "agent": ("program", 836, 130, 164, 72, "Flintbox", "agent, also in VS Code"),
        "guard": ("gate", 1002, 130, 92, 82, "Guard", ""),
        "mcp": ("outside", 1160, 130, 140, 72, "Web pages,\nconnectors", ""),
        "prep": ("program", 440, 316, 164, 72, "Data Prep", "cleans and checks"),
        "data": ("store", 648, 316, 140, 84, "Training\ndata", ""),
        "builder": ("program", 836, 316, 164, 72, "Model Builder", "adapts, builds, tests"),
        "hf": ("outside", 92, 478, 150, 72, "Hugging Face,\nOllama", ""),
        "models": ("store", 648, 478, 140, 84, "Models", "GGUF"),
        "engine": ("model", 836, 478, 176, 84, "Engines", "llama.cpp,\nPolyStrata"),
        "serve": ("program", 836, 610, 164, 72, "Flintbox Serve", "shares the models"),
        "key": ("gate", 1002, 610, 92, 82, "Key", ""),
        "lan": ("outside", 1160, 610, 140, 72, "Other\ncomputers", ""),
    }, [
        ("web", "r-10", "rag", "l-10", "", {}), ("web", "b", "prep", "l+14", "", {"via": [(92, 330)]}),
        ("docs", "t", "rag", "l+14", "", {"via": [(278, 144)]}), ("docs", "b", "prep", "l-14", "", {"via": [(278, 302)]}),
        ("rag", "r", "kb", "l", "", {}), ("kb", "r", "agent", "l", "", {}), ("kb", "b", "prep", "t+20", "", {"via": [(648, 226), (460, 226)]}),
        ("mcp", "l", "guard", "r", "", {}), ("guard", "l", "agent", "r", "", {}),
        ("prep", "r", "data", "l", "", {}), ("data", "r", "builder", "l", "", {}),
        ("hf", "r", "models", "l", "download a model", {"at": (384, 466)}), ("builder", "b-40", "models", "t+20", "your own model", {"via": [(796, 394), (668, 394)], "at": (732, 384)}),
        ("models", "r", "engine", "l", "", {}), ("engine", "r", "agent", "b+50", "answers for\nevery program", {"via": [(956, 478), (956, 226), (886, 226)], "at": (949, 388)}),
        ("engine", "b", "serve", "t", "", {}), ("serve", "r", "key", "l", "", {}), ("key", "r", "lan", "l", "", {}),
    ]),
    "flintbox": ("How Flintbox works on a request", 1000, 700, [], {
        "you": ("person", 110, 300, 170, 74, "You", "ask, approve, stop"),
        "mem": ("store", 330, 80, 150, 84, "Memory", "skills, project rules"),
        "kb": ("store", 530, 80, 150, 84, "Knowledge\nbases", ""),
        "llm": ("model", 430, 300, 216, 120, "Language model", "thinks, then answers\nor asks for a tool"),
        "guard": ("gate", 720, 300, 168, 140, "Allowed?", "guard +\npermissions"),
        "undo": ("store", 910, 130, 150, 84, "Copies", "to undo edits"),
        "files": ("step", 910, 300, 150, 62, "Files", "and commands"),
        "web": ("outside", 900, 440, 160, 96, "Web,\nconnectors", "MCP"),
        "sub": ("model", 720, 560, 176, 84, "Subagents", "work in parallel"),
        "clean": ("gate", 430, 500, 168, 130, "Clean and\nmark", "injection\ncheck"),
        "verify": ("model", 110, 500, 176, 84, "Verifier", "if switched on"),
        "answer": ("person", 110, 630, 170, 62, "Answer", ""),
    }, [
        ("you", "r", "llm", "l", "request", {"at": (258, 286)}), ("mem", "b", "llm", "t-40", "", {}), ("kb", "b", "llm", "t+40", "", {}),
        ("llm", "r", "guard", "l", "tool call", {"at": (587, 286)}),
        ("guard", "t", "you", "t", "asks you when it matters", {"via": [(720, 176), (110, 176)], "at": (222, 164), "dash": True}),
        ("guard", "r", "files", "l", "yes", {"at": (818, 288)}), ("guard", "b+30", "web", "l", "", {}), ("guard", "b-4", "sub", "t", "", {}),
        ("files", "r", "clean", "r+20", "", {"via": [(994, 300), (994, 640), (560, 640), (560, 520)]}),
        ("files", "t", "undo", "b", "", {}), ("web", "b", "clean", "r+20", "results", {"via": [(900, 640), (560, 640), (560, 520)], "at": (650, 654)}),
        ("sub", "l", "clean", "r-10", "", {}), ("clean", "t", "llm", "b", "next step", {"at": (474, 398)}),
        ("llm", "b-70", "verify", "t+30", "finished", {"at": (232, 404)}), ("verify", "b", "answer", "t", "", {}),
        ("verify", "r", "llm", "b-40", "not right yet", {"at": (282, 508), "dash": True}),
    ]),
    "rag": ("How Flintbox RAG finds an answer", 1000, 720, [], {
        "files": ("file", 100, 70, 140, 72, "Your files", "66 types"),
        "web": ("outside", 100, 190, 160, 84, "Websites", ""),
        "read": ("step", 310, 130, 150, 68, "Read", "text, tables, OCR"),
        "chunk": ("step", 510, 130, 150, 68, "Cut", "along headings"),
        "graph": ("person", 780, 60, 230, 64, "Knowledge graph", "topics and connections"),
        "embed": ("model", 780, 170, 210, 78, "Embedding model", "optional: text to numbers"),
        "words": ("store", 510, 300, 160, 92, "Word index", "BM25 + exact codes"),
        "sense": ("store", 780, 300, 160, 92, "Meaning index", "vectors"),
        "ask": ("person", 110, 300, 170, 70, "Your question", ""),
        "fuse": ("step", 645, 440, 190, 68, "Join the lists", "rank fusion (RRF)"),
        "rank": ("model", 645, 560, 210, 82, "Ranking model", "optional: re-reads up\nto the best 24"),
        "chat": ("model", 330, 560, 210, 100, "Chat model", "writes from the\nbest passages"),
        "answer": ("person", 110, 660, 170, 70, "Answer", "with sources [1] [2]"),
        "net": ("outside", 110, 480, 150, 84, "The web", "only if allowed"),
    }, [
        ("files", "r", "read", "l-12", "", {}), ("web", "r", "read", "l+12", "", {}), ("read", "r", "chunk", "l", "", {}),
        ("chunk", "b", "words", "t", "", {}), ("chunk", "r+8", "embed", "l", "", {}), ("chunk", "r-12", "graph", "l", "", {}), ("embed", "b", "sense", "t", "", {}),
        ("ask", "r", "words", "l", "searches by words…", {"at": (318, 288)}), ("ask", "b+30", "sense", "b", "…and by meaning", {"via": [(140, 392), (780, 392)], "at": (290, 380)}),
        ("words", "b", "fuse", "l", "", {}), ("sense", "b+40", "fuse", "r", "", {}), ("fuse", "b", "rank", "t", "", {}),
        ("rank", "l", "chat", "r", "best 8", {"at": (488, 546)}), ("chat", "t", "ask", "b-20", "searches again in other words", {"via": [(330, 432), (90, 432)], "at": (322, 420), "dash": True}),
        ("net", "r", "chat", "l-16", "", {}), ("chat", "b", "answer", "r", "", {}),
    ]),
    "ragindex": ("How Flintbox RAG indexes documents", 1000, 370, [], {
        "files": ("file", 90, 70, 130, 66, "Files", ""),
        "web": ("outside", 90, 190, 150, 80, "Websites", "6 pages at a time"),
        "new": ("gate", 280, 130, 150, 116, "Changed?", "time, SHA-1"),
        "read": ("step", 470, 130, 140, 72, "Read", "headings, tables,\nplaces, OCR"),
        "cut": ("step", 660, 130, 140, 72, "Cut", "400 characters\n(800 without vectors)"),
        "embed": ("model", 870, 130, 200, 82, "Embedding model", "32 chunks per request"),
        "skip": ("person", 280, 300, 150, 56, "Skipped", ""),
        "words": ("store", 660, 300, 170, 92, "Text + word index", "SQLite, FTS5"),
        "sense": ("store", 870, 300, 160, 92, "Vectors", "in the same file"),
    }, [
        ("files", "r", "new", "l-14", "", {}), ("web", "r", "new", "l+14", "", {}), ("new", "r", "read", "l", "yes", {"at": (378, 120)}),
        ("new", "b", "skip", "t", "no", {"at": (298, 232), "dash": True}), ("read", "r", "cut", "l", "", {}), ("cut", "r", "embed", "l", "", {}),
        ("cut", "b", "words", "t", "", {}), ("embed", "b", "sense", "t", "", {}),
    ]),
    "ragsearch": ("How Flintbox RAG searches", 1000, 640, [], {
        "ask": ("person", 500, 45, 190, 56, "Your question", ""),
        "words": ("step", 170, 170, 200, 76, "1. By words", "BM25: best 40"),
        "code": ("step", 500, 170, 200, 76, "2. By identifier", "as written: best 10"),
        "sense": ("model", 830, 170, 230, 82, "3. By meaning", "vectors: best 40 of each"),
        "fuse": ("step", 500, 300, 220, 76, "4. Join", "weight / (60 + rank)"),
        "rank": ("model", 500, 430, 240, 88, "5. Rank again", "reads question + chunk,\nup to 24, on the processor"),
        "wide": ("step", 200, 430, 210, 76, "6. Widen", "best 8 + neighbours,\nup to 9,000 characters"),
        "chat": ("model", 200, 570, 200, 78, "Chat model", "reads the excerpts"),
        "answer": ("person", 500, 570, 190, 60, "Answer", "with sources [1] [2]"),
    }, [
        ("ask", "l", "words", "t", "", {}), ("ask", "b", "code", "t", "", {}), ("ask", "r", "sense", "t", "", {}),
        ("words", "b", "fuse", "l", "weight 1", {"at": (238, 262)}), ("code", "b", "fuse", "t", "weight 2", {"at": (536, 240)}), ("sense", "b", "fuse", "r", "weight 1.5", {"at": (768, 262)}),
        ("fuse", "b", "rank", "t", "", {}), ("rank", "l", "wide", "r", "", {}), ("wide", "b", "chat", "t", "", {}), ("chat", "r", "answer", "l", "", {}),
        ("fuse", "l+20", "wide", "t", "without the ranking model", {"via": [(200, 320)], "at": (296, 342), "dash": True}),
        ("chat", "l", "words", "l", "again, in\nother words", {"via": [(40, 570), (40, 170)], "at": (92, 300), "dash": True}),
    ]),
    "dataprep": ("How Flintbox Data Prep makes training data", 1000, 700, [], {
        "web": ("outside", 100, 80, 160, 84, "Websites", ""),
        "docs": ("file", 100, 200, 140, 72, "Your files", ""),
        "kb": ("store", 100, 320, 150, 84, "Knowledge\nbases", ""),
        "hf": ("outside", 100, 450, 164, 92, "Hugging Face", "datasets"),
        "chats": ("store", 100, 590, 160, 84, "Conversations", "with the agent"),
        "rules": ("step", 330, 200, 176, 76, "Rules", "menus, cookie notices,\nduplicates out"),
        "bin": ("person", 560, 60, 210, 66, "Left out", "counted, with the reason"),
        "clean": ("model", 560, 200, 200, 92, "Your model", "cleans the text"),
        "text": ("store", 830, 200, 150, 92, "Clean text", ""),
        "write": ("model", 830, 380, 210, 92, "Your model", "writes questions\nand answers"),
        "check": ("gate", 560, 380, 190, 140, "In the\nsource?", "every example"),
        "judge": ("gate", 560, 550, 190, 124, "Clearly\nbetter?", "only for pairs"),
        "folder": ("store", 830, 590, 170, 92, "Training folder", "with a test part"),
        "mb": ("program", 330, 640, 180, 72, "Model Builder", ""),
    }, [
        ("web", "r", "rules", "l-20", "", {}), ("docs", "r", "rules", "l", "", {}), ("kb", "r", "rules", "l+20", "", {}), ("hf", "r", "rules", "b", "", {}),
        ("rules", "t", "bin", "l", "", {"dash": True}), ("rules", "r", "clean", "l", "", {}), ("clean", "t", "bin", "b", "", {"dash": True}), ("clean", "r", "text", "l", "", {}),
        ("text", "b", "write", "t", "", {}), ("write", "l", "check", "r", "", {}), ("check", "t", "bin", "l+18", "no", {"via": [(560, 286), (440, 286), (440, 78)], "at": (428, 300), "dash": True}),
        ("text", "r", "folder", "r", "", {"via": [(962, 200), (962, 590)]}),
        ("check", "b", "judge", "t", "yes", {"at": (580, 470)}), ("judge", "r", "folder", "l", "", {}),
        ("chats", "r", "folder", "b", "as they are", {"via": [(230, 590), (230, 688), (830, 688)], "at": (560, 682)}), ("folder", "l+22", "mb", "r", "", {}),
    ]),
    "modelbuilder": ("How Flintbox Model Builder makes a model", 1000, 720, [], {
        "hf": ("outside", 110, 80, 180, 96, "Hugging Face", "base or teacher model"),
        "data": ("store", 110, 250, 170, 92, "Training data", "from Data Prep"),
        "way": ("gate", 330, 165, 180, 130, "Which\nway?", ""),
        "adapt": ("step", 560, 80, 230, 76, "Adapt a model", "QLoRA, LoRA, DoRA, DPO, ORPO"),
        "build": ("step", 560, 250, 230, 76, "Build a new one", "keep the best layers, distill"),
        "train": ("model", 840, 165, 220, 116, "Training", "PyTorch, in a\nprocess of its own"),
        "where": ("person", 840, 330, 210, 70, "Windows or WSL", "your graphics card"),
        "rent": ("outside", 840, 450, 190, 100, "Rented GPU", "SSH, time limit"),
        "save": ("store", 560, 370, 170, 84, "Checkpoints", "stop and continue"),
        "model": ("store", 560, 520, 170, 92, "Your model", "GGUF + safetensors"),
        "test": ("gate", 330, 450, 190, 140, "Better than\nbefore?", "test bench"),
        "look": ("person", 330, 640, 200, 70, "Look inside", "Insight, Inspector"),
        "run": ("model", 560, 650, 200, 84, "Engine", "llama.cpp, Ollama"),
        "use": ("program", 840, 650, 180, 72, "Flintbox", "and every other program"),
        "set": ("person", 110, 450, 170, 70, "You", "change data or settings"),
    }, [
        ("hf", "r", "way", "l-14", "", {}), ("data", "r", "way", "l+14", "", {}), ("way", "t", "adapt", "l", "", {}), ("way", "b", "build", "l", "", {}),
        ("adapt", "r", "train", "l-20", "", {}), ("build", "r", "train", "l+20", "", {}), ("where", "t", "train", "b", "runs on", {"at": (872, 262)}),
        ("rent", "r", "train", "r", "or on", {"via": [(975, 450), (975, 165)], "at": (950, 388), "dash": True}),
        ("train", "b-80", "save", "r-12", "", {"via": [(760, 264), (700, 264), (700, 358)]}), ("save", "b", "model", "t", "", {}), ("model", "l", "test", "r", "", {}),
        ("test", "l", "set", "r", "no", {"at": (220, 438), "dash": True}), ("set", "t", "data", "b", "", {"dash": True}), ("model", "l+26", "look", "t+40", "", {}),
        ("model", "b", "run", "t", "", {}), ("run", "r", "use", "l", "", {}),
    ]),
    "serve": ("How Flintbox Serve answers a request", 1000, 620, [(250, 20, 730, 580, "The server")], {
        "pc": ("person", 115, 110, 180, 72, "Flintbox", "on another computer"),
        "app": ("person", 115, 230, 180, 72, "Any program", "with the OpenAI API"),
        "tls": ("gate", 330, 170, 130, 120, "HTTPS", "if switched\non"),
        "key": ("gate", 510, 170, 170, 130, "Key and\nlimits", ""),
        "no": ("person", 510, 330, 200, 66, "Refused", "with the reason"),
        "line": ("step", 720, 170, 180, 92, "Waiting line", "priority, then fair\nfor everyone"),
        "name": ("step", 860, 300, 190, 76, "Your model names", "company-chat → model"),
        "first": ("model", 860, 430, 200, 86, "Engine", "llama.cpp, PolyStrata"),
        "second": ("model", 860, 545, 200, 76, "Second model", "if the first fails"),
        "use": ("store", 510, 500, 170, 92, "Usage", "numbers, never texts"),
        "mon": ("person", 115, 500, 190, 72, "Monitoring", "Prometheus, CSV"),
    }, [
        ("pc", "r", "tls", "l-12", "", {}), ("app", "r", "tls", "l+12", "", {}), ("tls", "r", "key", "l", "", {}), ("key", "b", "no", "t", "no", {"at": (528, 266), "dash": True}),
        ("key", "r", "line", "l", "yes", {"at": (610, 158)}), ("line", "r", "name", "t", "", {}), ("name", "b", "first", "t", "", {}), ("first", "b", "second", "t", "", {"dash": True}),
        ("first", "l-14", "app", "b", "the answer, word by word", {"via": [(690, 416), (115, 416)], "at": (300, 404)}),
        ("first", "l+22", "use", "r", "", {}), ("use", "l", "mon", "r", "", {}),
    ]),
}

FONT = "'Segoe UI','Helvetica Neue',Arial,sans-serif"


def _shape(kind: str, x: float, y: float, w: float, h: float, style: dict) -> str:
    shape, fill, line, _ = style["kinds"][kind]
    x0, y0, a = x - w / 2, y - h / 2, f'fill="{fill}" stroke="{line}" stroke-width="{style["line"]}" stroke-linejoin="round"'
    if shape == "cylinder":
        r = min(10, h / 4)
        return (f'<path d="M{x0},{y0 + r} v{h - 2 * r} a{w / 2},{r} 0 0 0 {w},0 v{-(h - 2 * r)}" {a}/>'
                f'<ellipse cx="{x}" cy="{y0 + r}" rx="{w / 2}" ry="{r}" {a}/>')
    if shape == "hexagon":
        c = min(22, w / 6)
        return f'<path d="M{x0 + c},{y0} h{w - 2 * c} l{c},{h / 2} l{-c},{h / 2} h{-(w - 2 * c)} l{-c},{-h / 2} z" {a}/>'
    if shape == "diamond":
        return f'<path d="M{x},{y0} L{x + w / 2},{y} L{x},{y + h / 2} L{x0},{y} z" {a}/>'
    if shape == "cloud":
        s = f"translate({x0} {y0}) scale({w / 100} {h / 60})"
        return (f'<path transform="{s}" vector-effect="non-scaling-stroke" d="M22,58 C4,60 -4,42 8,33 C0,18 18,6 31,13 C39,-3 66,-3 73,11 '
                f'C90,6 104,22 95,35 C106,48 92,61 78,57 C66,63 36,63 22,58 z" {a}/>')
    if shape == "page":
        c = min(16, h / 3)
        return f'<path d="M{x0},{y0} h{w - c} l{c},{c} v{h - c} h{-w} z M{x0 + w - c},{y0} v{c} h{c}" {a}/>'
    if shape == "outline":
        a += ' stroke-dasharray="5 4"'
    return f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" rx="{h / 2 if shape == "pill" else 9}" {a}/>'


def _port(node, side: str):
    """(x, y, direction) of a place on the edge of a node: "r" the middle of the right side, "r-12" 12 above it."""
    kind, x, y, w, h = node[:5]
    s, off = side[0], float(side[1:] or 0)
    cut = abs(off) / (h if s in "lr" else w) * (w if s in "lr" else h) if KINDS[kind][0] == "diamond" else 0  # its sides are slanted
    if KINDS[kind][0] == "hexagon" and s in "lr":
        cut = abs(off) / (h / 2) * min(22, w / 6)
    return {"l": (x - w / 2 + cut, y + off, (-1, 0)), "r": (x + w / 2 - cut, y + off, (1, 0)),
            "t": (x + off, y - h / 2 + cut, (0, -1)), "b": (x + off, y + h / 2 - cut, (0, 1))}[s]


def _path(a, b, via) -> str:
    (x1, y1, d1), (x2, y2, d2) = a, b
    if not via:
        if abs(x1 - x2) < 1 or abs(y1 - y2) < 1:
            return f"M{x1},{y1} L{x2},{y2}"
        k = max(28, (abs(x2 - x1) + abs(y2 - y1)) * .3)
        return f"M{x1},{y1} C{x1 + d1[0] * k},{y1 + d1[1] * k} {x2 + d2[0] * k},{y2 + d2[1] * k} {x2},{y2}"
    pts, out, r = [(x1, y1), *via, (x2, y2)], f"M{x1},{y1}", 14
    for (px, py), (cx, cy), (nx, ny) in zip(pts, pts[1:], pts[2:]):  # round corners
        def towards(tx, ty, cx=cx, cy=cy):
            d = max(1e-6, ((tx - cx) ** 2 + (ty - cy) ** 2) ** .5)
            q = min(r, d / 2)
            return cx + (tx - cx) / d * q, cy + (ty - cy) / d * q
        (ax, ay), (bx, by) = towards(px, py), towards(nx, ny)
        out += f" L{ax:.1f},{ay:.1f} Q{cx},{cy} {bx:.1f},{by:.1f}"
    return out + f" L{x2},{y2}"


def _text(x: float, y: float, title: str, text: str, style: dict) -> str:
    big, small = style["letters"]
    rows = [(t, big, 600, style["ink"]) for t in title.split("\n")] + [(t, small, 400, style["soft"]) for t in text.split("\n") if t]
    high = sum(s * 1.22 for _, s, _, _ in rows)
    y, out = y - high / 2, ""
    for t, size, weight, colour in rows:
        y += size * 1.22
        out += f'<text x="{x}" y="{y - size * .3:.1f}" font-size="{size}" font-weight="{weight}" fill="{colour}" text-anchor="middle">{html.escape(t)}</text>'
    return out


def draw(key: str, style: dict = PRINT) -> str:
    title, w, h, areas, nodes, edges = DIAGRAMS[key]
    kinds, soft, back, arrow, small = style["kinds"], style["soft"], style["back"], style["arrow"], style["letters"][1]
    mark = f"a-{key}"
    out = [f'<defs><marker id="{mark}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
           f'<path d="M0,0 L10,5 L0,10 z" fill="{arrow}"/></marker></defs>']
    for x, y, aw, ah, label in areas:
        out.append(f'<rect x="{x}" y="{y}" width="{aw}" height="{ah}" rx="18" fill="{style["inside"]}" stroke="{style["area"]}" stroke-width="{style["line"]}" stroke-dasharray="8 7"/>'
                   f'<text x="{x + 22}" y="{y + 28}" font-size="{small + 1}" font-weight="600" fill="{soft}">{html.escape(label)}</text>')
    labels = []
    for a, sa, b, sb, label, o in edges:
        d = _path(_port(nodes[a], sa), _port(nodes[b], sb), o.get("via"))
        out.append(f'<path d="{d}" fill="none" stroke="{arrow}" stroke-width="{style["line"]}"{" stroke-dasharray=" + chr(34) + "6 5" + chr(34) if o.get("dash") else ""} marker-end="url(#{mark})"/>')
        if label:
            x, y = o["at"]
            for n, t in enumerate(label.split("\n")):
                labels.append(f'<text x="{x}" y="{y + n * 17}" font-size="{small}" font-style="italic" fill="{soft}" text-anchor="middle" stroke="{style["inside"] if areas and style["inside"] != "none" else back}" '
                              f'stroke-width="5" stroke-linejoin="round" paint-order="stroke">{html.escape(t)}</text>')
    for kind, x, y, nw, nh, name, text in nodes.values():
        out.append(_shape(kind, x, y, nw, nh, style) + _text(x, y + (6 if kinds[kind][0] == "cylinder" else 0), name, text, style))
    out += labels
    used = [k for k in KINDS if any(n[0] == k for n in nodes.values())]
    wide = {k: 48 + len(kinds[k][3]) * small * .515 for k in used}
    lines = [used] if sum(wide.values()) < w - 20 else [used[:(len(used) + 1) // 2], used[(len(used) + 1) // 2:]]
    for n, some in enumerate(lines):
        x, y = (w - sum(wide[k] for k in some)) / 2 + 12, h + 22 + n * 26
        for k in some:
            out.append(_shape(k, x + 11, y, 26, 18, style) + f'<text x="{x + 31}" y="{y + 5}" font-size="{small}" fill="{soft}">{kinds[k][3]}</text>')
            x += wide[k]
    h += 18 + 26 * len(lines)
    bg = f'<rect width="{w}" height="{h}" rx="18" fill="{back}"/>' if style is FRONT else ""
    return (f'<svg class="arch" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(title)}" font-family="{FONT}">'
            f"{bg}{''.join(out)}</svg>")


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

        def shot(body: str, name: str, width: int, height: int = 100, scale: float = 2):
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=scale)
            page.set_content(f"<!DOCTYPE html><meta charset='utf-8'><style>body{{margin:0}} svg{{display:block}}</style>{body}")
            page.locator("body > *").first.screenshot(path=str(OUT / name), omit_background=True)
            page.close()
            print(f"docs/images/{name}  {(OUT / name).stat().st_size / 1000:.0f} kB")
        shot(draw("overview", FRONT), "architecture.png", DIAGRAMS["overview"][1])
        for key in render.BOOKS:
            title, about, _ = render.BOOKS[key]
            shot(COVER % (title.removeprefix("Flintbox ") if title != "Flintbox" else "The agent", about), f"manual-{key}.png", 360, 480, 1.5)
        tags = "".join(f'<span style="background:#12352a;color:#8fe0bb;border-radius:10px;padding:8px 18px;font-size:25px;font-weight:600">{t}</span>'
                       for t in ("AI agent + MCP", "Hybrid RAG", "QLoRA · DPO", "Distillation", "llama.cpp", "MoE on small GPUs", "Local and private"))
        shot(SOCIAL % tags, "social-preview.png", 1280, 640, 1)
        browser.close()


if __name__ == "__main__":
    main()
