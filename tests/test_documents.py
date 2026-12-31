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


DOC = f"<w:document {W}><w:body><w:p><w:r><w:t>Notice period: 60 days</w:t></w:r></w:p></w:body></w:document>"
SHEET = '<worksheet><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>{}</t></is></c><c r="B1"><v>5</v></c></row></sheetData></worksheet>'
SLIDE = '<p:sld xmlns:p="p" xmlns:a="a"><p:sp><a:p><a:r><a:t>{}</a:t></a:r></a:p></p:sp></p:sld>'


@pytest.mark.parametrize("target", ["word/document2.xml", "/word/document2.xml"])
def test_a_word_file_whose_main_part_has_another_name(target):
    """Allowed, and written by Word for the web: it was indexed as empty, without a message."""
    notes = f"<w:footnotes {W}><w:footnote><w:p><w:r><w:t>See annex 4</w:t></w:r></w:p></w:footnote></w:footnotes>"
    text = doctext.extract_bytes("a.docx", packed({"_rels/.rels": rels(("officeDocument", target)), "word/document2.xml": DOC,
                                                   "word/_rels/document2.xml.rels": rels(("footnotes", "footnotes3.xml")), "word/footnotes3.xml": notes}))
    assert text == "Notice period: 60 days\n\nSee annex 4"


def test_sheets_and_slides_with_other_names():
    book = packed({"xl/workbook.xml": '<workbook xmlns:r="r"><sheets><sheet name="A" r:id="r1"/><sheet name="B" r:id="r2"/></sheets></workbook>',
                   "xl/_rels/workbook.xml.rels": rels(("worksheet", "worksheets/sheet.xml"), ("worksheet", "/xl/worksheets/prices.xml"), ("styles", "styles.xml"), ("worksheet", "gone.xml")),
                   "xl/worksheets/sheet.xml": SHEET.format("Pump"), "xl/worksheets/prices.xml": SHEET.format("Valve")})
    assert doctext.extract_bytes("a.xlsx", book) == "[sheet A]\n\n| Pump | 5 |\n\n[sheet B]\n\n| Valve | 5 |"
    show = packed({"ppt/presentation.xml": "<p/>", "ppt/_rels/presentation.xml.rels": rels(("slide", "slides/intro.xml"), ("slideMaster", "m.xml")), "ppt/slides/intro.xml": SLIDE.format("Welcome")})
    assert doctext.extract_bytes("a.pptx", show) == "[slide 1]\nWelcome"


def test_the_usual_names_are_read_as_before():
    """Also without .rels files, or with broken ones that name parts that are not there."""
    for extra in ({}, {"_rels/.rels": rels(("officeDocument", "word/none.xml"))}, {"_rels/.rels": rels(("officeDocument", "word/document.xml"))}):
        assert doctext.extract_bytes("a.docx", packed({"word/document.xml": DOC, **extra})) == "Notice period: 60 days"
    two = {"xl/worksheets/sheet2.xml": SHEET.format("two"), "xl/worksheets/sheet10.xml": SHEET.format("ten"), "xl/workbook.xml": '<workbook xmlns:r="r"><sheets><sheet name="T" r:id="r2"/>'
           '<sheet name="Z" r:id="r1"/></sheets></workbook>', "xl/_rels/workbook.xml.rels": rels(("worksheet", "worksheets/sheet10.xml"), ("worksheet", "worksheets/sheet2.xml"))}
    assert doctext.extract_bytes("a.xlsx", packed(two)) == "[sheet T]\n\n| two | 5 |\n\n[sheet Z]\n\n| ten | 5 |"


def test_content_controls_in_a_word_table():
    """Date pickers, drop-downs and repeating rows of forms: their values were missing."""
    c = lambda t: f"<w:tc><w:p><w:r><w:t>{t}</w:t></w:r></w:p></w:tc>"  # noqa: E731
    control = lambda x: f"<w:sdt><w:sdtPr><w:alias w:val='hidden'/></w:sdtPr><w:sdtContent>{x}</w:sdtContent></w:sdt>"  # noqa: E731
    inner = f"<w:tc><w:p>{control('<w:r><w:t>in</w:t></w:r>')}</w:p></w:tc>"
    table = (f"<w:tbl><w:tr>{c('Name')}{c('Price')}{c('Date')}</w:tr><w:tr>{c('KX')}{control(c('12500'))}{inner}</w:tr>"
             + control(f"<w:tr>{c('KY')}{c('777')}{c('x')}</w:tr>" + control(f"<w:tr>{c('KZ')}{c('1')}{c('y')}</w:tr>")) + "</w:tbl>")
    text = doctext.extract_bytes("a.docx", packed({"word/document.xml": f"<w:document {W}><w:body>{table}</w:body></w:document>"}))
    assert text == "| Name | Price | Date |\n| KX | 12500 | in |\n| KY | 777 | x |\n| KZ | 1 | y |"


def test_a_table_in_a_cell_does_not_add_rows_to_the_outer_one():
    c = lambda t: f"<w:tc>{t}</w:tc>"  # noqa: E731
    p = lambda t: f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>"  # noqa: E731
    inner = f"<w:tbl><w:tr>{c(p('i1'))}{c(p('i2'))}</w:tr></w:tbl>"
    text = doctext.extract_bytes("a.docx", packed({"word/document.xml": f"<w:document {W}><w:body><w:tbl><w:tr>{c(p('A'))}{c(p('B'))}</w:tr><w:tr>{c(p('1'))}{c(inner)}</w:tr></w:tbl></w:body></w:document>"}))
    assert text.count("\n") == 1 and "i1" in text and "i2" in text
