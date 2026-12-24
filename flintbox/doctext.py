"""Text of documents for the knowledge bases: PDF, Word, PowerPoint, Excel, OpenDocument, notebooks, HTML and plain text.

What search and the model need is kept: headings ("# …"), tables ("| a | b |", first row = column names) and the place
("[page 3]", "[slide 2]", "[sheet Prices]"). rag.chunk_text() uses these to cut the text."""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

MAX_PART = 200 * 1024 * 1024  # one unpacked part of an Office file: more is a damaged or hostile file
OCR_PAGES = 300  # per PDF
HEADED = {".md", ".markdown", ".html", ".htm", ".docx", ".odt", ".pptx"}  # "#" at the start of a line is a heading


def _read(z: zipfile.ZipFile, name: str):
    if z.getinfo(name).file_size > MAX_PART:
        raise ValueError(f"{name} is too large")
    data = z.read(name)
    if b"<!DOCTYPE" in data[:2000] or b"<!ENTITY" in data[:2000]:  # Office never writes these
        raise ValueError(f"{name} contains a document type definition")
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as e:
        raise ValueError(f"{name} cannot be read: {e}") from e


_tag = lambda e: e.tag.rsplit("}", 1)[-1]
_attr = lambda e, name: next((v for k, v in e.attrib.items() if k.rsplit("}", 1)[-1] == name), "")


def table(rows: list[list[str]]) -> str:
    """Rows as "| a | b |" lines. Titles above the column names (rows with few cells) stay plain lines."""
    rows = [[re.sub(r"\s+", " ", c).strip().replace("|", "/") for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    if not rows:
        return ""
    filled = lambda r: sum(map(bool, r))
    most = max(map(filled, rows))
    if most < 2:
        return "\n".join(" ".join(filter(None, r)) for r in rows)
    first = next(i for i, r in enumerate(rows[:10] + rows) if filled(r) * 2 > most)
    head = [" ".join(filter(None, r)) for r in rows[:first]]
    keep = [i for i in range(max(map(len, rows))) if any(i < len(r) and r[i] for r in rows[first:])]
    line = lambda r: "| " + " | ".join(r[i] if i < len(r) else "" for i in keep) + " |"
    return "\n".join(head + ([""] if head else []) + [line(r) for r in rows[first:]])


# ------------------------------------------------------------------ Word, OpenDocument, PowerPoint
def _run_text(e) -> str:
    out = []
    for x in e.iter():
        t = _tag(x)
        if t == "t":
            out.append(x.text or "")
        elif t in ("tab", "br", "cr"):
            out.append(" ")
    return "".join(out).strip()


def _word(body, styles: dict[str, int]) -> list[str]:
    out = []
    for e in body:
        t = _tag(e)
        if t == "p":
            text = _run_text(e)
            style = next((_attr(x, "val") for x in e.iter() if _tag(x) == "pStyle"), "")
            level = styles.get(style, 0)
            if text:
                out.append("#" * level + " " + text if level else text)
        elif t == "tbl":
            out.append(table([[_run_text(c) for c in r if _tag(c) == "tc"] for r in e if _tag(r) == "tr"]))
        elif t in ("sdt", "sdtContent", "ins", "customXml", "smartTag"):
            out += _word(e, styles)
    return out


def _docx(z: zipfile.ZipFile) -> str:
    levels = {"Title": 1, **{f"Heading{i}": i for i in range(1, 7)}}
    if "word/styles.xml" in z.namelist():  # other languages name the styles differently ("Cmsor1"): the outline level tells
        for s in _read(z, "word/styles.xml"):
            if _tag(s) != "style":
                continue
            name = next((_attr(x, "val") for x in s if _tag(x) == "name"), "").lower()
            lvl = next((_attr(x, "val") for x in s.iter() if _tag(x) == "outlineLvl"), "")
            m = re.fullmatch(r"heading (\d)", name)
            if m or lvl.isdigit() and int(lvl) < 6 or name == "title":
                levels[_attr(s, "styleId")] = min(6, int(m.group(1)) if m else int(lvl) + 1 if lvl.isdigit() else 1)
    out = []
    for part in ("word/document.xml", "word/footnotes.xml"):
        if part in z.namelist():
            for body in _read(z, part) if part.endswith("document.xml") else [_read(z, part)]:
                if _tag(body) == "body":
                    out += _word(body, levels)
                elif part.endswith("footnotes.xml"):
                    out += [x for n in body if (x := _run_text(n))]
    return "\n\n".join(filter(None, out))


def _odt(z: zipfile.ZipFile) -> str:
    out = []

    def walk(e):
        for x in e:
            t = _tag(x)
            if t in ("p", "h"):
                text = re.sub(r"\s+", " ", "".join(x.itertext())).strip()
                if text:
                    out.append("#" * min(6, int(_attr(x, "outline-level") or 1)) + " " + text if t == "h" else text)
            elif t == "table":
                out.append(table([["".join(c.itertext()) for c in r if _tag(c) == "table-cell"]
                                  for r in x.iter() if _tag(r) == "table-row"]))
            else:
                walk(x)
    walk(_read(z, "content.xml"))
    return "\n\n".join(filter(None, out))


def _pptx(z: zipfile.ZipFile) -> str:
    number = lambda n: int(re.findall(r"\d+", n)[-1])
    names = z.namelist()
    out = []
    for i, n in enumerate(sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=number), 1):
        root, parts = _read(z, n), []
        in_table = {id(p) for t in root.iter() if _tag(t) == "tbl" for p in t.iter() if _tag(p) == "p"}
        title = {id(p) for s in root.iter() if _tag(s) == "sp" and any(
            _tag(x) == "ph" and _attr(x, "type") in ("title", "ctrTitle") for x in s.iter()) for p in s.iter() if _tag(p) == "p"}
        for e in root.iter():
            if _tag(e) == "p" and id(e) not in in_table and (text := _run_text(e)):
                parts.append(("## " if id(e) in title else "") + text)
            elif _tag(e) == "tbl":
                parts.append("\n" + table([[_run_text(c) for c in r if _tag(c) == "tc"] for r in e if _tag(r) == "tr"]) + "\n")
        notes = f"ppt/notesSlides/notesSlide{number(n)}.xml"
        if notes in names:
            text = "\n".join(t for p in _read(z, notes).iter() if _tag(p) == "p" and (t := _run_text(p)) and not t.isdigit())
            parts += ["", "Notes: " + text] if text else []
        out.append(f"[slide {i}]\n" + "\n".join(parts))
    return "\n\n".join(out)


# ------------------------------------------------------------------ Excel
def _date_styles(z: zipfile.ZipFile) -> set[int]:
    """The cell styles that show a number as a date."""
    if "xl/styles.xml" not in z.namelist():
        return set()
    root = _read(z, "xl/styles.xml")
    custom = {_attr(e, "numFmtId") for e in root.iter() if _tag(e) == "numFmt" and
              re.search(r"[yd]", re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", _attr(e, "formatCode")).lower())}
    xfs = next((e for e in root if _tag(e) == "cellXfs"), [])
    return {i for i, x in enumerate(xfs) if _attr(x, "numFmtId") in custom | {str(n) for n in range(14, 18)} | {"22"}}


def _column(ref: str) -> int:
    n = 0
    for c in re.match(r"[A-Z]*", ref).group():
        n = n * 26 + ord(c) - 64
    return n - 1


def _xlsx(z: zipfile.ZipFile) -> str:
    names = z.namelist()
    text = lambda e: "".join(x.text or "" for x in e.iter() if _tag(x) == "t")
    shared = [text(e) for e in _read(z, "xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in names else []
    dates = _date_styles(z)
    files = sorted((n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[-1]))
    titles = {}
    if "xl/workbook.xml" in names:
        target = {}
        if "xl/_rels/workbook.xml.rels" in names:
            target = {_attr(e, "Id"): "xl/" + _attr(e, "Target").removeprefix("/xl/") for e in _read(z, "xl/_rels/workbook.xml.rels")}
        sheets = [e for e in _read(z, "xl/workbook.xml").iter() if _tag(e) == "sheet"]
        titles = {target.get(_attr(e, "id")) or (files[i] if i < len(files) else ""): e.get("name", "") for i, e in enumerate(sheets)}
    out = []
    for n in files:
        rows = []
        for row in (e for e in _read(z, n).iter() if _tag(e) == "row"):
            cells: list[str] = []
            for c in row:
                kind, v = c.get("t", ""), next((x.text or "" for x in c if _tag(x) == "v"), "")
                if kind == "s":
                    v = shared[int(v)] if v.isdigit() and int(v) < len(shared) else v
                elif kind == "inlineStr":
                    v = text(c)
                elif kind == "b":
                    v = "yes" if v == "1" else "no"
                elif v and not kind and (c.get("s") or "0").isdigit() and int(c.get("s") or 0) in dates:
                    try:
                        d = datetime(1899, 12, 30) + timedelta(days=float(v))
                        v = d.strftime("%Y-%m-%d %H:%M" if float(v) % 1 else "%Y-%m-%d")
                    except (ValueError, OverflowError):
                        pass
                at = _column(c.get("r", ""))
                cells += [""] * (min(at, 500) - len(cells))
                cells.append(v)
            rows.append(cells)
        if t := table(rows):
            out.append((f"[sheet {titles[n]}]\n\n" if titles.get(n) else "") + t)
    return "\n\n".join(out)


# ------------------------------------------------------------------ PDF
def _without_running_lines(pages: list[str]) -> list[str]:
    """Drop headers and footers: a first or last line that most pages share, apart from the page's own number."""
    if len(pages) < 4:
        return pages
    from collections import Counter
    split = [[x for x in t.splitlines() if x.strip()] for t in pages]
    key = lambda line, n: re.sub(rf"\b({n}|{len(pages)})\b", "#", line.strip())
    seen = Counter(k for n, x in enumerate(split, 1) if x for k in {key(x[0], n), key(x[-1], n)})
    drop = {k for k, c in seen.items() if c > len(pages) * 0.6}
    if not drop:
        return pages
    out = []
    for n, x in enumerate(split, 1):
        while x and key(x[0], n) in drop:
            x = x[1:]
        while x and key(x[-1], n) in drop:
            x = x[:-1]
        out.append("\n".join(x))
    return out


def _pdf(p: Path) -> tuple[str, str]:
    from pypdf import PdfReader
    pages = [(pg.extract_text() or "") for pg in PdfReader(str(p)).pages]
    bare = [i for i, t in enumerate(pages) if len(re.sub(r"\W", "", t)) < 15]
    note = ""
    if bare:
        from . import winocr
        try:
            found = winocr.pdf_pages(p, bare[:OCR_PAGES])
            pages = [found.get(i, t) for i, t in enumerate(pages)]
            if len(bare) > OCR_PAGES:
                note = f"only the first {OCR_PAGES} of {len(bare)} scanned pages were read"
        except RuntimeError as e:
            note = f"{len(bare)} of {len(pages)} pages have no text (scanned?): {e}"
    pages = _without_running_lines(pages)
    return "\n\n".join(f"[page {i}]\n{t}" for i, t in enumerate(pages, 1) if t.strip()), note


# ------------------------------------------------------------------
def extract_bytes(name: str, data: bytes) -> str:
    """Text of a document that is only in memory (attachments of incognito conversations). Scanned pages stay empty: Windows'
    text recognition needs a file."""
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        pages = _without_running_lines([(pg.extract_text() or "") for pg in PdfReader(io.BytesIO(data)).pages])
        return "\n\n".join(f"[page {i}]\n{t}" for i, t in enumerate(pages, 1) if t.strip())
    if ext in (".docx", ".odt", ".pptx", ".xlsx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return {".docx": _docx, ".odt": _odt, ".pptx": _pptx, ".xlsx": _xlsx}[ext](z)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if b"\0" in data[:4096]:
        raise ValueError("this kind of file cannot be read")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1250", "replace")


def extract(p: Path) -> tuple[str, str]:
    """(text, what is missing from it and why – usually empty)"""
    ext = p.suffix.lower()
    if ext == ".pdf":
        return _pdf(p)
    if ext in (".docx", ".odt", ".pptx", ".xlsx"):
        with zipfile.ZipFile(p) as z:
            return {".docx": _docx, ".odt": _odt, ".pptx": _pptx, ".xlsx": _xlsx}[ext](z), ""
    raw = p.read_bytes()
    if ext == ".ipynb":
        nb = json.loads(raw.decode("utf-8", "replace"))
        return "\n\n".join("".join(c.get("source", [])) for c in nb.get("cells", [])), ""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        txt = raw.decode("utf-16", "replace")
    else:
        try:
            txt = raw.decode("utf-8-sig")
        except UnicodeDecodeError:  # older Windows files; cp1250 has the Hungarian ő and ű
            txt = raw.decode("cp1250", "replace")
    if ext in (".html", ".htm"):
        from .tools.web import _Text
        t = _Text(str(p))
        t.feed(txt)
        return t.text(), ""
    if ext in (".csv", ".tsv"):
        import csv
        try:
            dialect = csv.Sniffer().sniff(txt[:5000], ",;\t")
            return table(list(csv.reader(txt.splitlines(), dialect))), ""
        except csv.Error:
            pass
    return txt, ""
