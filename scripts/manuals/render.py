"""Render the user manuals (docs/manuals/src/*.md) to PDF.

Markdown → HTML (Python-Markdown) → PDF (headless Microsoft Edge through Playwright, A4, page numbers from CSS).

    uv run --with playwright --with markdown python scripts/manuals/render.py            # all manuals
    uv run --with playwright --with markdown python scripts/manuals/render.py rag        # one

Besides standard Markdown (tables, `!!! note` admonitions) the sources use one shortcode:

    [[fig:image-name|Caption text]]          a screenshot from docs/manuals/images, full width
    [[fig:image-name|Caption text|60%]]      the same, at most as wide as given
    [[arch:rag]]                             an architecture diagram (diagrams.py: rag, ragindex, ragsearch, …)
"""
from __future__ import annotations

import html
import re
import struct
import sys
import tomllib
from datetime import date
from pathlib import Path

import markdown
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diagrams  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
MANUALS = REPO / "docs" / "manuals"
SRC = MANUALS / "src"
VERSION = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]

BOOKS = {
    "flintbox": ("Flintbox", "The agent for local language models", "Flintbox-User-Manual.pdf"),
    "rag": ("Flintbox RAG", "Knowledge bases and research chat", "Flintbox-RAG-User-Manual.pdf"),
    "dataprep": ("Flintbox Data Prep", "Training data from websites, documents and datasets",
                 "Flintbox-Data-Prep-User-Manual.pdf"),
    "modelbuilder": ("Flintbox Model Builder", "Adapting, building, testing and inspecting models",
                     "Flintbox-Model-Builder-User-Manual.pdf"),
    "serve": ("Flintbox Serve", "A model server for the computers on your network", "Flintbox-Serve-User-Manual.pdf"),
}

CSS = """
@page { size: A4; margin: 20mm 18mm 20mm 18mm;
  @bottom-left { content: "%(title)s User Manual · version %(version)s"; font: 8pt 'Segoe UI', sans-serif; color: #8a8f98; }
  @bottom-right { content: counter(page); font: 8pt 'Segoe UI', sans-serif; color: #8a8f98; } }
@page :first { margin: 0; @bottom-left { content: none; } @bottom-right { content: none; } }
* { box-sizing: border-box; }
html { font: 10pt/1.55 'Segoe UI', 'Helvetica Neue', Arial, sans-serif; color: #1d2127; }
body { margin: 0; }
.cover { height: 297mm; padding: 46mm 22mm 24mm; background: #16181c; color: #f2f3f5; display: flex;
  flex-direction: column; page-break-after: always; position: relative; overflow: hidden; }
.cover .mark { width: 22mm; height: 22mm; border: 2.2mm solid #f2f3f5; border-radius: 5mm; display: grid;
  place-items: center; font: 700 13mm/1 'Segoe UI', sans-serif; margin-bottom: 18mm; }
.cover h1 { font-size: 34pt; line-height: 1.1; margin: 0 0 4mm; font-weight: 700; letter-spacing: -0.5pt; border: 0; }
.cover .sub { font-size: 15pt; color: #b9bec7; margin: 0 0 3mm; }
.cover .kind { font-size: 11pt; color: #7fd1a8; text-transform: uppercase; letter-spacing: 2pt; margin-bottom: 6mm; }
.cover .spacer { flex: 1; }
.cover .meta { font-size: 9.5pt; color: #9aa0a9; line-height: 1.7; border-top: 0.3mm solid #3a3f47; padding-top: 6mm; }
.cover .band { position: absolute; right: -30mm; top: 120mm; width: 150mm; height: 150mm; border-radius: 50%%;
  border: 0.5mm solid #2b3038; }
.cover .band.b2 { right: -10mm; top: 150mm; width: 100mm; height: 100mm; border-color: #2f7d5b; }
nav.toc { page-break-after: always; }
nav.toc h2 { border: 0; margin-top: 0; }
nav.toc ul { list-style: none; padding-left: 0; margin: 0; }
nav.toc > ul > li { margin: 2.2mm 0 0; font-weight: 600; }
nav.toc ul ul { padding-left: 6mm; font-weight: 400; }
nav.toc ul ul li { margin: 0.6mm 0; }
nav.toc a { color: #1d2127; text-decoration: none; }
h1 { font-size: 21pt; margin: 0 0 5mm; padding-bottom: 2.5mm; border-bottom: 0.6mm solid #2f7d5b;
  page-break-before: always; letter-spacing: -0.3pt; }
h2 { font-size: 14pt; margin: 8mm 0 2.5mm; color: #16181c; page-break-after: avoid; }
h3 { font-size: 11.5pt; margin: 6mm 0 2mm; color: #2f7d5b; page-break-after: avoid; }
p { margin: 0 0 2.6mm; orphans: 3; widows: 3; }
ul, ol { margin: 0 0 3mm; padding-left: 6mm; }
li { margin: 0.8mm 0; }
a { color: #2f7d5b; }
code { font: 8.8pt Consolas, 'Cascadia Mono', monospace; background: #eef0f3; padding: 0.2mm 1.2mm; border-radius: 1mm; }
pre { background: #16181c; color: #e6e8eb; padding: 3mm 4mm; border-radius: 2mm; font-size: 8.6pt; line-height: 1.45;
  white-space: pre-wrap; page-break-inside: avoid; }
pre code { background: none; padding: 0; color: inherit; }
table { border-collapse: collapse; width: 100%%; margin: 2mm 0 4mm; font-size: 9pt; page-break-inside: avoid; }
th { text-align: left; background: #eef0f3; font-weight: 600; }
th, td { padding: 1.6mm 2.4mm; border-bottom: 0.25mm solid #d9dde2; vertical-align: top; }
figure { margin: 3mm 0 5mm; page-break-inside: avoid; text-align: center; }
figure img { height: auto; border-radius: 2mm; border: 0.3mm solid #c9ced5;
  box-shadow: 0 0.6mm 2mm rgba(0,0,0,.12); }
figcaption { font-size: 8.6pt; color: #5d636c; margin-top: 1.8mm; }
figcaption b { color: #2f7d5b; }
.admonition { border-left: 1.2mm solid #2f7d5b; background: #f1f7f4; padding: 2.6mm 4mm 1mm; margin: 3mm 0 4mm;
  border-radius: 0 2mm 2mm 0; page-break-inside: avoid; }
.admonition-title { font-weight: 700; margin-bottom: 1.2mm; }
.admonition.warning { border-color: #c27c0e; background: #fbf5ea; }
.admonition.tip { border-color: #3d6fb6; background: #eef3fa; }
.admonition.example { border-color: #6b5bb5; background: #f3f1fa; }
.lead { font-size: 11pt; color: #3a3f47; }
kbd { font: 8.5pt Consolas, monospace; border: 0.3mm solid #b9bec7; border-bottom-width: 0.6mm; border-radius: 1mm;
  padding: 0 1.2mm; background: #fafbfc; }
"""


PAGE = 174.0    # mm: the width of the text
TALLEST = 150.0  # mm: a picture leaves room for its caption and some text
LARGEST = 0.2   # mm per pixel of the program's window: a small detail is not blown up beyond readable letters
SCALE = 1.5     # capture.py takes the screenshots at this many pixels per pixel of the window


def width_of(png: Path, share: float) -> float:
    """How wide a screenshot is printed, in mm. The height follows from it, so nothing is ever stretched."""
    w, h = struct.unpack(">II", png.read_bytes()[16:24])
    return round(min(PAGE * share, TALLEST * w / h, w / SCALE * LARGEST), 1)


def css(key: str) -> str:
    return CSS % {"title": BOOKS[key][0], "version": VERSION} + ".arch { display: block; width: 100%; margin: 3mm 0 5mm; page-break-inside: avoid; }\n"


def figures(text: str, base: str) -> str:
    n = 0
    text = re.sub(r"\[\[arch:(\w+)\]\]", lambda m: "\n" + diagrams.draw(m.group(1)) + "\n", text)

    def fig(m):
        nonlocal n
        n += 1
        name, cap = m.group(1), m.group(2)
        png = MANUALS / "images" / f"{name}.png"
        width = width_of(png, float((m.group(3) or "100%")[:-1]) / 100)
        cap_html = markdown.markdown(cap).removeprefix("<p>").removesuffix("</p>")
        return (f'\n<figure><img src="{png.as_uri()}" style="width:{width}mm" alt="{html.escape(cap)}">'
                f"<figcaption><b>Figure {n}.</b> {cap_html}</figcaption></figure>\n")
    return re.sub(r"\[\[fig:([\w-]+)\|([^|\]]+)(?:\|([\d.]+%))?\]\]", fig, text)


def build_html(key: str) -> str:
    title, sub, _ = BOOKS[key]
    src = (SRC / f"{key}.md").read_text(encoding="utf-8")
    md = markdown.Markdown(extensions=["tables", "admonition", "toc", "attr_list", "fenced_code", "sane_lists"],
                           extension_configs={"toc": {"toc_depth": "1-2"}})
    body = md.convert(figures(src, key))
    toc = md.toc.replace('<div class="toc">', '<nav class="toc"><h2>Contents</h2>').replace("</div>", "</nav>")
    cover = f"""<section class="cover"><div class="band"></div><div class="band b2"></div>
      <div class="mark">F</div><div class="kind">User manual</div><h1>{html.escape(title)}</h1>
      <p class="sub">{html.escape(sub)}</p><div class="spacer"></div>
      <div class="meta">Version {VERSION} · {date.today():%B %Y}<br>Windows 10 / 11<br>
      github.com/HuszarosMark/flintbox · MIT License</div></section>"""
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)} – User Manual'
            f"</title><style>{css(key)}</style></head><body>{cover}{toc}{body}</body></html>")


def main():
    keys = [k for k in sys.argv[1:] if k in BOOKS] or list(BOOKS)
    out_html = REPO / "build" / "manuals"
    out_html.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        for key in keys:
            f = out_html / f"{key}.html"
            f.write_text(build_html(key), encoding="utf-8")
            page.goto(f.as_uri())
            page.wait_for_load_state("networkidle")
            pdf = MANUALS / BOOKS[key][2]
            page.pdf(path=str(pdf), format="A4", print_background=True, prefer_css_page_size=True,
                     tagged=True, outline=True)
            print(f"{pdf.relative_to(REPO)}  {pdf.stat().st_size / 1e6:.1f} MB")
        browser.close()


if __name__ == "__main__":
    main()
