"""Text of documents for the knowledge bases: PDF, Word, PowerPoint, Excel, OpenDocument, notebooks, HTML and plain text.

What search and the model need is kept: headings ("# …"), tables ("| a | b |", first row = column names) and the place
("[page 3]", "[slide 2]", "[sheet Prices]"). rag.chunk_text() uses these to cut the text."""
from __future__ import annotations

import codecs
import io
import json
import posixpath
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

MAX_PART = 200 * 1024 * 1024  # one unpacked part of an Office file: more is a damaged or hostile file
MAX_ELEMENTS = 12_000_000  # in one part; each takes about 100 bytes of memory, however short it is in the file
MAX_TEXT = 50_000_000  # characters of one workbook: its cells can name the same long text again and again
OCR_PAGES = 300  # per PDF
HEADED = {".md", ".markdown", ".html", ".htm", ".docx", ".odt", ".pptx"}  # "#" at the start of a line is a heading


def _read(z: zipfile.ZipFile, name: str):
    if z.getinfo(name).file_size > MAX_PART:
        raise ValueError(f"{name} is too large")
    data = z.read(name)
    if b"<!DOCTYPE" in data[:2000] or b"<!ENTITY" in data[:2000]:  # Office never writes these
        raise ValueError(f"{name} contains a document type definition")
    if data.count(b"<") - data.count(b"</") > MAX_ELEMENTS:
        raise ValueError(f"{name} is too large")
    try:
        root = ElementTree.fromstring(data)
        if b"Fallback" in data:  # the same text box once more, for older programs
            for e in list(root.iter()):
                for x in [x for x in e if _tag(x) == "Fallback"]:
                    e.remove(x)
        return root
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
    first = next(i for i, r in enumerate(rows) if filled(r) * 2 > most)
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
        elif t == "noBreakHyphen":  # KX-40
            out.append("-")
        elif t in ("tab", "br", "cr") or t == "p" and x is not e:  # also between the paragraphs of a cell or footnote
            out.append(" ")
    return "".join(out).strip()


def _cells(c) -> list[str]:
    """A table cell, with an empty one for every further column it spans: the values after it stay under their names."""
    span = next((_attr(x, "val") for p in c if _tag(p) == "tcPr" for x in p if _tag(x) == "gridSpan"), "") or c.get("gridSpan") or "1"
    return [_run_text(c)] + [""] * (min(int(span), 100) - 1 if span.isdigit() else 0)


_WRAPS = ("sdt", "sdtContent", "ins", "customXml", "smartTag")  # content controls of forms, tracked insertions: what is in them counts


def _within(e, tag: str):
    """The rows of a table or the cells of a row, also those inside a content control."""
    for x in e:
        if _tag(x) == tag:
            yield x
        elif _tag(x) in _WRAPS:
            yield from _within(x, tag)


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
            out.append(table([[x for c in _within(r, "tc") for x in _cells(c)] for r in _within(e, "tr")]))
        elif t in _WRAPS:
            out += _word(e, styles)
    return out


def _targets(z: zipfile.ZipFile, part: str, kind: str) -> list[str]:
    """The parts that `part` ("" = the file itself) names as its `kind` in its .rels file, in that order."""
    folder, _, name = part.rpartition("/")
    file = f"{folder}/_rels/{name}.rels" if folder else f"_rels/{name}.rels"
    if file not in z.namelist():
        return []
    out = []
    for e in _read(z, file):
        if _attr(e, "Type").endswith("/" + kind) and _attr(e, "TargetMode") != "External":
            to = _attr(e, "Target")
            to = to.lstrip("/") if to.startswith("/") else posixpath.normpath(posixpath.join(folder, to))
            if to in z.namelist() and to not in out:
                out.append(to)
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
    main = next(iter(_targets(z, "", "officeDocument")), "word/document.xml")  # Word for the web calls it document2.xml
    notes = next(iter(_targets(z, main, "footnotes")), "word/footnotes.xml")
    for part in (main, notes):
        if part in z.namelist():
            for body in _read(z, part) if part == main else [_read(z, part)]:
                if _tag(body) == "body":
                    out += _word(body, levels)
                elif part == notes:
                    out += [x for n in body if (x := _run_text(n))]
    return "\n\n".join(filter(None, out))


def _odt_text(e) -> str:
    """Tabs, line breaks and several spaces are empty elements in OpenDocument."""
    out = [e.text or ""]
    for x in e:
        t = _tag(x)
        out += [" " if t in ("tab", "line-break", "s", "p", "h") else "", _odt_text(x), x.tail or ""]
    return "".join(out)


def _odt(z: zipfile.ZipFile) -> str:
    out = []

    def walk(e):
        for x in e:
            t = _tag(x)
            if t in ("p", "h"):
                text = re.sub(r"\s+", " ", _odt_text(x)).strip()
                if text:
                    out.append("#" * min(6, int(_attr(x, "outline-level") or 1)) + " " + text if t == "h" else text)
            elif t == "table":
                out.append(table([[_odt_text(c) if _tag(c) == "table-cell" else "" for c in r if _tag(c) in ("table-cell", "covered-table-cell")]
                                  for r in x.iter() if _tag(r) == "table-row"]))
            elif t != "tracked-changes":  # deleted text
                walk(x)
    walk(_read(z, "content.xml"))
    return "\n\n".join(filter(None, out))


def _pptx(z: zipfile.ZipFile) -> str:
    number = lambda n: int(re.findall(r"\d+", n)[-1])
    names = z.namelist()
    out = []
    slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=number)
    slides += [n for n in _targets(z, "ppt/presentation.xml", "slide") if n not in slides]  # other names are allowed
    for i, n in enumerate(slides, 1):
        root, parts = _read(z, n), []
        in_table = {id(p) for t in root.iter() if _tag(t) == "tbl" for p in t.iter() if _tag(p) == "p"}
        title = {id(p) for s in root.iter() if _tag(s) == "sp" and any(
            _tag(x) == "ph" and _attr(x, "type") in ("title", "ctrTitle") for x in s.iter()) for p in s.iter() if _tag(p) == "p"}
        for e in root.iter():
            if _tag(e) == "p" and id(e) not in in_table and (text := _run_text(e)):
                parts.append(("## " if id(e) in title else "") + text)
            elif _tag(e) == "tbl":
                parts.append("\n" + table([[_run_text(c) for c in r if _tag(c) == "tc"] for r in e if _tag(r) == "tr"]) + "\n")
        rels = f"{n.rpartition('/')[0]}/_rels/{n.rsplit('/', 1)[-1]}.rels"  # the notes files have numbers of their own
        notes = next((_attr(x, "Target").replace("../", "ppt/").lstrip("/") for x in _read(z, rels) if _attr(x, "Type").endswith("/notesSlide")),
                     "") if rels in names else ""
        if notes in names:
            text = "\n".join(t for p in _read(z, notes).iter() if _tag(p) == "p" and (t := _run_text(p)) and not t.isdigit())
            parts += ["", "Notes: " + text] if text else []
        out.append(f"[slide {i}]\n" + "\n".join(parts))
    return "\n\n".join(out)


# ------------------------------------------------------------------ Excel
def _date_styles(z: zipfile.ZipFile) -> dict[int, str]:
    """The cell styles that show a number as a "date" or a "time"."""
    if "xl/styles.xml" not in z.namelist():
        return {}
    root = _read(z, "xl/styles.xml")
    kinds = {**{str(n): "date" for n in (14, 15, 16, 17, 22)}, **{str(n): "time" for n in (18, 19, 20, 21, 45, 46, 47)}}
    for e in root.iter():
        if _tag(e) == "numFmt":
            code = re.sub(r'"[^"]*"|\[(?![hms]+\])[^\]]*\]|\\.', "", _attr(e, "formatCode").lower())
            kinds[_attr(e, "numFmtId")] = "date" if re.search(r"[yd]", code) else "time" if re.search(r"h\]?:|:\[?[ms]", code) else ""
    xfs = next((e for e in root if _tag(e) == "cellXfs"), [])
    return {i: k for i, x in enumerate(xfs) if (k := kinds.get(_attr(x, "numFmtId")))}


def _shown(v: str, kind: str) -> str:
    """The number of a cell as Excel shows it: days since 1900, or a time or duration."""
    try:
        if kind == "time" and 0 <= float(v) < 1000:
            s = round(float(v) * 86400)
            return f"{s // 3600}:{s // 60 % 60:02}" + (f":{s % 60:02}" if s % 60 else "")
        d = datetime(1899, 12, 30) + timedelta(days=float(v))
        return d.strftime("%Y-%m-%d %H:%M" if float(v) % 1 else "%Y-%m-%d")
    except (ValueError, OverflowError):
        return v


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
        files += [n for n in titles if n in names and n not in files]  # other names than sheet1.xml are allowed
    out, size = [], 0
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
                elif v and not kind and (c.get("s") or "0").isdigit() and (as_ := dates.get(int(c.get("s") or 0))):
                    v = _shown(v, as_)
                elif kind in ("", "n") and re.fullmatch(r"-?\d+\.\d{8,}(?:[eE][+-]?\d+)?", v):
                    v = f"{float(v):.15g}"  # 19.989999999999998 in the file is 19.99 in Excel
                at = _column(c.get("r", ""))
                cells += [""] * (min(at, 500) - len(cells))
                cells.append(v)
                size += len(v)
            if size > MAX_TEXT:
                raise ValueError("the workbook holds too much text")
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
    key = lambda line, n: re.subn(rf"\b({n}|{len(pages)})\b", "#", line.strip())
    seen = Counter(k for n, x in enumerate(split, 1) if x for k in {key(x[0], n), key(x[-1], n)})
    drop = {k for k, c in seen.items() if c > len(pages) * 0.6}
    if not drop:
        return pages
    out, kept = [], set()

    def once(line: str, n: int) -> list[str]:  # the first time it stays: it can be the column names of a table
        k = key(line, n)
        if k in kept or k[1]:  # k[1]: it has a page number
            return []
        kept.add(k)
        return [line]

    for n, x in enumerate(split, 1):
        head, tail = [], []
        while x and key(x[0], n) in drop:
            head += once(x[0], n)
            x = x[1:]
        while x and key(x[-1], n) in drop:
            tail = once(x[-1], n) + tail
            x = x[:-1]
        out.append("\n".join(head + x + tail))
    return out


def _pdf(p: Path, stopped) -> tuple[str, str]:
    from pypdf import PdfReader
    pages = [(pg.extract_text() or "") for pg in PdfReader(str(p)).pages]
    bare = [i for i, t in enumerate(pages) if len(re.sub(r"\W", "", t)) < 15]
    note = ""
    if bare:
        from . import winocr
        try:
            found = winocr.pdf_pages(p, bare[:OCR_PAGES], stopped)
            pages = [found.get(i, t) for i, t in enumerate(pages)]
            lost = [str(i + 1) for i in bare[:OCR_PAGES] if i not in found]
            if len(bare) > OCR_PAGES:
                note = f"only the first {OCR_PAGES} of {len(bare)} scanned pages were read"
            if lost:
                note += ("; " if note else "") + (f"text recognition could not read {len(lost)} of {len(bare)} scanned pages "
                                                  f"(page {', '.join(lost[:8])}{' …' if len(lost) > 8 else ''})")
        except RuntimeError as e:
            note = f"{len(bare)} of {len(pages)} pages have no text (scanned?): {e}"
    pages = _without_running_lines(pages)
    return "\n\n".join(f"[page {i}]\n{t}" for i, t in enumerate(pages, 1) if t.strip()), note


# ------------------------------------------------------------------ plain text and web pages
def binary(raw: bytes) -> bool:
    return raw[:2] not in (b"\xff\xfe", b"\xfe\xff") and b"\0" in raw[:4096]


def decode_html(raw: bytes, charset: str | None = None) -> str:
    """A web page as text: the encoding from the HTTP header, else the one the page names itself, else UTF-8, else cp1250."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    named = re.search(rb"<meta[^>]{0,200}?charset\s*=\s*[\"']?\s*([\w.:-]+)", raw[:4096], re.I)
    for enc in (charset, named and named[1].decode("ascii")):
        try:
            if enc and not (enc.lower().startswith("utf-16") and b"\0" not in raw[:200]):  # it was readable, so it is not UTF-16
                return raw.decode(codecs.lookup(enc).name, "replace")
        except (LookupError, ValueError):
            pass
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1250", "replace")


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
    if binary(data):
        raise ValueError("this kind of file cannot be read")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1250", "replace")


def extract(p: Path, stopped=lambda: False) -> tuple[str, str]:
    """(text, what is missing from it and why – usually empty). `stopped`: asked during long work, whether to give up"""
    ext = p.suffix.lower()
    if ext == ".pdf":
        return _pdf(p, stopped)
    if ext in (".docx", ".odt", ".pptx", ".xlsx"):
        with zipfile.ZipFile(p) as z:
            return {".docx": _docx, ".odt": _odt, ".pptx": _pptx, ".xlsx": _xlsx}[ext](z), ""
    raw = p.read_bytes()
    if ext == ".ipynb":
        nb = json.loads(raw.decode("utf-8", "replace"))
        return "\n\n".join("".join(c.get("source", [])) for c in nb.get("cells", [])), ""
    if binary(raw):
        raise ValueError("this kind of file cannot be read")
    if ext in (".html", ".htm"):
        from .tools.web import _Text
        t = _Text(str(p))
        t.feed(decode_html(raw))
        return t.text(), ""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        txt = raw.decode("utf-16", "replace")
    else:
        try:
            txt = raw.decode("utf-8-sig")
        except UnicodeDecodeError:  # older Windows files; cp1250 has the Hungarian ő and ű
            txt = raw.decode("cp1250", "replace")
    if ext in (".csv", ".tsv"):
        import csv
        try:
            kind = {"dialect": csv.Sniffer().sniff(txt[:5000], ",;\t")}
        except csv.Error:  # it cannot tell from short files or fields with line breaks
            first = txt.partition("\n")[0]
            kind = {"delimiter": max(",;\t", key=first.count)}
        try:
            return table(list(csv.reader(io.StringIO(txt, newline=""), **kind))), ""
        except csv.Error:
            pass
    return txt, ""
