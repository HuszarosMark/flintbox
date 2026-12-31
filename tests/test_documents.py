"""doctext: Word, Excel and PowerPoint files as other programs write them, and hostile ones."""
import io
import time
import zipfile

import pytest

from flintbox import doctext

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


def packed(parts):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in parts.items():
            z.writestr(k, v)
    return b.getvalue()


def rels(*targets):
    return '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
        f'<Relationship Id="r{i}" Type="{REL}{kind}" Target="{to}"/>' for i, (kind, to) in enumerate(targets, 1)) + "</Relationships>"


def test_a_small_workbook_does_not_become_huge():
    """One long shared text, named by many cells: 1.5 kB gave 100 MB of text, and ten times the cells ten times as much."""
    data = packed({"xl/sharedStrings.xml": f"<sst><si><t>{'x' * 1_000_000}</t></si></sst>",
                   "xl/worksheets/sheet1.xml": "<worksheet>" + "".join(f'<row><c t="s"><v>0</v></c><c><v>{i}</v></c></row>' for i in range(100)) + "</worksheet>"})
    with pytest.raises(ValueError, match="too much text"):
        doctext.extract_bytes("a.xlsx", data)


def test_a_part_of_millions_of_empty_elements_is_refused(monkeypatch):
    monkeypatch.setattr(doctext, "MAX_ELEMENTS", 100_000)
    doc = lambda n: packed({"word/document.xml": f"<w:document {W}><w:body><w:p><w:r><w:t>Text</w:t></w:r></w:p>{'<w:p/>' * n}</w:body></w:document>"})  # noqa: E731
    t = time.perf_counter()
    with pytest.raises(ValueError, match="too large"):
        doctext.extract_bytes("a.docx", doc(200_000))
    assert time.perf_counter() - t < 1 and doctext.extract_bytes("a.docx", doc(1000)) == "Text"


def test_a_big_ordinary_workbook_is_read():
    """100,000 rows are no attack."""
    rows = "".join(f'<row r="{i}"><c r="A{i}" t="s"><v>{i % 50}</v></c><c r="B{i}"><v>{i}</v></c></row>' for i in range(1, 100_001))
    text = doctext.extract_bytes("a.xlsx", packed({"xl/sharedStrings.xml": "<sst>" + "".join(f"<si><t>Part {i}</t></si>" for i in range(50)) + "</sst>",
                                                   "xl/worksheets/sheet1.xml": f"<worksheet><sheetData>{rows}</sheetData></worksheet>"}))
    assert text.count("\n") == 99_999 and text.endswith("| Part 0 | 100000 |")
