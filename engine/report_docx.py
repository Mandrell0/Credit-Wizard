"""The same reports as engine/report_pdf.py, as a Word document (.docx) the team can edit.

It takes the very same Header and Sections the PDF is built from, so the Word file and the PDF always say the same
thing, in the same order:
  - page 1: the CREDIT logo on the left, the title (and subtitle, "Virginia Tech CREDIT · date") in the middle, the
    company logo on the right (or a box saying "Company logo: Missing info"), an orange rule, then the strip of facts;
  - every section: its heading with an orange rule, then two columns (the writing on the left, the chart, table or
    tiles on the right), or the writing across the page with the figure under it when the section is "wide";
  - later pages carry a small running head (logo and title); every page has the footer "Virginia Tech CREDIT ·
    <report>" and "Page n of N".

Charts are drawn by report_pdf's own chart code and placed as pictures, so they look exactly like the PDF's. Tables
and tiles are real Word tables, so the team can change any number. "Missing info" is grey italics, as in the PDF.

Word has no page limit here, so the document may run a little longer than the PDF, unless it is given a look from
fitted(): that takes the text and chart sizes the PDF needed for its page limit, so Word keeps to it too (used by the
Quarterly Review, engine/pitch_update_pdf.py). The colours and fonts come from report_pdf.LOOK, so a change to the look changes both files.
"""

from __future__ import annotations

import io
import re
from dataclasses import replace
from typing import Optional

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from . import report_pdf as RP
from .report_pdf import Chart, SmallTable, Tiles, Section, Header, Look, LOOK, MISSING, CREDIT_LOGO

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

PAGE_W = 8.5                      # inches (US Letter, as the PDF)
PAGE_H = 11.0
MARGIN = 0.6
BODY = LOOK.word_body             # points; captions and table cells are a little smaller (_small, _cell)

# reportlab's built-in fonts, as the fonts every copy of Word has
FONTS = {"Helvetica": "Arial", "Helvetica-Bold": "Arial", "Helvetica-Oblique": "Arial",
         "Times-Bold": "Times New Roman", "Times-Roman": "Times New Roman"}

_MARK = re.compile(r"(\*\*.+?\*\*|Missing info(?: \([^)]*\))?)")


def _small(look: Look) -> float:
    return look.word_body - 1.5


def _cell(look: Look) -> float:
    return look.word_body - 1.7


def _font(name: str) -> str:
    return FONTS.get(name, name)


def _rgb(h: str) -> RGBColor:
    return RGBColor.from_string(h.lstrip("#").upper())


# ------------------------------------------------------------------------------------------------ low-level XML

def _shade(cell, colour: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), colour.lstrip("#").upper())
    tcPr.append(shd)


def _cell_borders(cell, **sides) -> None:
    """sides: top/bottom/left/right = (size in eighths of a point, colour) or None for no line."""
    tcPr = cell._tc.get_or_add_tcPr()
    b = OxmlElement("w:tcBorders")
    for side in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{side}")
        v = sides.get(side)
        if v:
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), str(v[0]))
            el.set(qn("w:color"), v[1].lstrip("#").upper())
        else:
            el.set(qn("w:val"), "nil")
        b.append(el)
    tcPr.append(b)


def _table_borders(table, inside: Optional[tuple] = None, box: Optional[tuple] = None) -> None:
    """No lines at all, unless inside / box = (size in eighths of a point, colour)."""
    tblPr = table._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        v = inside if side.startswith("inside") else box
        if v:
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), str(v[0]))
            el.set(qn("w:color"), v[1].lstrip("#").upper())
        else:
            el.set(qn("w:val"), "nil")
        b.append(el)
    tblPr.append(b)


def _cell_margins(table, top=20, bottom=20, left=60, right=60) -> None:
    """Padding inside every cell, in twentieths of a point."""
    tblPr = table._tbl.tblPr
    m = OxmlElement("w:tblCellMar")
    for side, v in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(v))
        el.set(qn("w:type"), "dxa")
        m.append(el)
    tblPr.append(m)


def _fixed(table, widths: list) -> None:
    """Column widths (inches) that Word keeps."""
    table.autofit = False
    tblPr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblPr.append(layout)
    for row in table.rows:
        for cell, w in zip(row.cells, widths):
            cell.width = Inches(w)
    for col, w in zip(table.columns, widths):
        col.width = Inches(w)


def _rule_under(par, colour: str, size: int = 12, space: int = 2) -> None:
    """A line under a paragraph (size in eighths of a point)."""
    pPr = par._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), str(space))
    bottom.set(qn("w:color"), colour.lstrip("#").upper())
    bdr.append(bottom)
    pPr.append(bdr)


def _keep_with_next(par) -> None:
    par.paragraph_format.keep_with_next = True


def _no_split(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:cantSplit")
    trPr.append(el)


def _repeat_header(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    trPr.append(el)


def _field(par, code: str, size: float, colour: str, font: str) -> None:
    """A Word field (PAGE, NUMPAGES), so the page numbers fill themselves in."""
    def run_with(child):
        r = par.add_run()
        _style_run(r, size=size, colour=colour, font=font)
        r._r.append(child)
        return r
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    run_with(begin)
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {code} "
    run_with(instr)
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    run_with(sep)
    r = par.add_run("1")
    _style_run(r, size=size, colour=colour, font=font)
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run_with(end)


# ------------------------------------------------------------------------------------------------ text

def _style_run(run, size: float = BODY, colour: Optional[str] = None, font: str = "Arial", bold: bool = False,
               italic: bool = False) -> None:
    run.font.size = Pt(size)
    run.font.name = font
    rPr = run._r.get_or_add_rPr()
    fonts = rPr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rPr.insert(0, fonts)
    for k in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(k), font)
    run.bold = bold or None
    run.italic = italic or None
    if colour:
        run.font.color.rgb = _rgb(colour)


def pieces(text) -> list:
    """Text with **bold** and Missing info, as [(words, "bold" / "missing" / "")] (the PDF's markup, for Word)."""
    out = []
    for part in _MARK.split(str(text)):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append((part[2:-2], "bold"))
        elif part.startswith(MISSING):
            out.append((part, "missing"))
        else:
            out.append((part, ""))
    return out


def write(par, text, size: float = BODY, colour: Optional[str] = None, bold: bool = False, look: Look = LOOK,
          font: Optional[str] = None) -> None:
    """Add text to a paragraph, with **bold** in bold and Missing info in grey italics."""
    font = font or _font(look.body_font)
    for words, kind in pieces(text):
        r = par.add_run(words)
        if kind == "missing":
            _style_run(r, size, look.grey, font, bold=bold, italic=True)
        else:
            _style_run(r, size, colour or look.ink, font, bold=bold or kind == "bold")


def _para(container, text="", size: float = BODY, colour: Optional[str] = None, bold: bool = False,
          align=None, after: float = 3, before: float = 0, look: Look = LOOK, first: bool = False):
    """A new paragraph in a document or cell (first=True reuses a cell's empty first paragraph)."""
    reuse = first and hasattr(container, "_tc") and len(container.paragraphs) == 1 \
        and not container.paragraphs[0].runs and not container.tables
    par = container.paragraphs[0] if reuse else container.add_paragraph()
    fmt = par.paragraph_format
    fmt.space_after = Pt(after)
    fmt.space_before = Pt(before)
    fmt.line_spacing = 1.0 if look.word_fitted else 1.12
    if align is not None:
        par.alignment = align
    if text != "":
        write(par, text, size, colour, bold, look)
    return par


# ------------------------------------------------------------------------------------------------ figures

def chart_png(c: Chart, width_in: float, look: Look = LOOK, dpi: int = 220) -> Optional[bytes]:
    """The PDF's own chart, drawn as a picture (reportlab draws it, pdfium turns it into pixels)."""
    try:
        from reportlab.graphics import renderPDF
        import pypdfium2 as pdfium
        d = RP.chart_drawing(c, width_in * 72, look, look.word_chart)
        pdf = renderPDF.drawToString(d)
        doc = pdfium.PdfDocument(pdf)
        try:
            img = doc[0].render(scale=dpi / 72).to_pil()
        finally:
            doc.close()
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:              # noqa: BLE001  (no picture: the chart's numbers go in a table instead)
        return None


def _chart_as_table(c: Chart) -> SmallTable:
    rows = [[str(cat)] + [RP._fmt(c.fmt, vs[i]) if i < len(vs) and vs[i] is not None else "" for _, vs in c.series]
            for i, cat in enumerate(c.categories)]
    return SmallTable("", [""] + [n for n, _ in c.series], rows)


def _figure(container, f, width_in: float, look: Look) -> None:
    if getattr(f, "title", ""):
        p = _para(container, "", _small(look), after=2, look=look, first=True)
        write(p, f.title, _small(look), look.maroon, bold=True, look=look)
        _keep_with_next(p)
    if isinstance(f, Chart):
        if not f.has_data():
            _para(container, MISSING, _small(look), after=2, look=look, first=True)
        else:
            png = chart_png(f, width_in, look)
            if png:
                p = _para(container, after=2, look=look, first=True)
                p.add_run().add_picture(io.BytesIO(png), width=Inches(width_in))
            else:
                _small_table(container, _chart_as_table(f), width_in, look)
    elif isinstance(f, SmallTable):
        _small_table(container, f, width_in, look)
    elif isinstance(f, Tiles):
        _tiles(container, f, width_in, look)
    if getattr(f, "note", ""):
        p = _para(container, "", _small(look) - 0.5, after=4, look=look, first=True)
        for words, kind in pieces(f.note):
            r = p.add_run(words)
            _style_run(r, _small(look) - 0.5, look.grey, _font(look.body_font), bold=kind == "bold", italic=True)


def _small_table(container, t: SmallTable, width_in: float, look: Look) -> None:
    ncol = max([len(t.header)] + [len(r) for r in t.rows]) if (t.header or t.rows) else 1
    if not (t.header or t.rows):
        _para(container, MISSING, _cell(look), look=look, first=True)
        return
    shares = t.widths or ([0.4] + [0.6 / max(ncol - 1, 1)] * (ncol - 1) if ncol > 1 else [1.0])
    widths = [width_in * s for s in shares][:ncol] + [width_in / ncol] * max(0, ncol - len(shares))
    nrows = len(t.rows) + (1 if t.header else 0)
    tab = container.add_table(rows=nrows, cols=ncol)
    tab.alignment = WD_TABLE_ALIGNMENT.LEFT
    _table_borders(tab, inside=None, box=None)
    _cell_margins(tab, 15, 15, 50, 50)
    _fixed(tab, widths)
    r0 = 0
    if t.header:
        row = tab.rows[0]
        _repeat_header(row)
        for ci in range(ncol):
            cell = row.cells[ci]
            _shade(cell, look.light)
            _cell_borders(cell, bottom=(6, look.maroon))
            _para(cell, t.header[ci] if ci < len(t.header) else "", _cell(look), bold=True, after=0, look=look, first=True)
        r0 = 1
    for ri, r in enumerate(t.rows):
        row = tab.rows[ri + r0]
        _no_split(row)
        for ci in range(ncol):
            cell = row.cells[ci]
            _cell_borders(cell, bottom=(3, look.rule))
            tone = t.colours.get((ri, ci))
            colour = getattr(look, tone, look.ink) if tone else None
            _para(cell, r[ci] if ci < len(r) else "", _cell(look), colour, bold=ci == 0, after=0, look=look, first=True)
    _para(container, "", 2, after=2, look=look)          # a little room after the table


def _tiles(container, t: Tiles, width_in: float, look: Look) -> None:
    n = max(len(t.tiles), 1)
    per_row = n if n <= 3 or width_in / n >= 1.0 else (n + 1) // 2
    rows = [t.tiles[i:i + per_row] for i in range(0, len(t.tiles), per_row)] or [[]]
    tab = container.add_table(rows=len(rows), cols=per_row)
    tab.alignment = WD_TABLE_ALIGNMENT.LEFT
    _table_borders(tab, inside=(4, look.rule), box=(4, look.rule))
    _cell_margins(tab, 40, 40, 40, 40)
    _fixed(tab, [width_in / per_row] * per_row)
    for ri, chunk in enumerate(rows):
        _no_split(tab.rows[ri])
        for ci in range(per_row):
            cell = tab.rows[ri].cells[ci]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            if ci >= len(chunk):
                continue
            label, value, sub = chunk[ci]
            _para(cell, label, _cell(look), look.grey, after=0, align=WD_ALIGN_PARAGRAPH.CENTER, look=look, first=True)
            v = str(value)
            p = _para(cell, after=0, align=WD_ALIGN_PARAGRAPH.CENTER, look=look)
            if MISSING in v:
                write(p, v, 8, look.grey, look=look)
            else:
                r = p.add_run(v)
                _style_run(r, 13 if len(v) <= 10 else 10.5, look.maroon, _font(look.bold_font), bold=True)
            if sub:
                _para(cell, sub, _cell(look) - 0.4, after=0, align=WD_ALIGN_PARAGRAPH.CENTER, look=look)
    _para(container, "", 2, after=2, look=look)


# ------------------------------------------------------------------------------------------------ the page

def _picture_ok(data: Optional[bytes]) -> bool:
    if not data:
        return False
    try:
        from PIL import Image
        Image.open(io.BytesIO(data)).verify()
        return True
    except Exception:              # noqa: BLE001  (not a picture: the empty box instead)
        return False


def _logo_cell(cell, data: Optional[bytes], width_in: float, height_in: float, label: str, look: Look,
               align) -> None:
    p = _para(cell, after=0, align=align, look=look, first=True)
    if _picture_ok(data):
        try:
            from PIL import Image
            iw, ih = Image.open(io.BytesIO(data)).size
            k = min(width_in / iw, height_in / ih)
            p.add_run().add_picture(io.BytesIO(data), width=Inches(iw * k), height=Inches(ih * k))
            return
        except Exception:          # noqa: BLE001  (a picture Word cannot take: the empty box instead)
            p.clear()
    write(p, f"{label}: {MISSING}", 7, look.grey, look=look)
    _shade(cell, "#FFFFFF")
    _cell_borders(cell, top=(4, look.rule), bottom=(4, look.rule), left=(4, look.rule), right=(4, look.rule))


def _title_band(doc, header: Header, width_in: float, look: Look) -> None:
    credit = CREDIT_LOGO.read_bytes() if CREDIT_LOGO.exists() else None
    tab = doc.add_table(rows=1, cols=3)
    _table_borders(tab)
    _cell_margins(tab, 0, 0, 40, 40)
    side = 1.45
    _fixed(tab, [side, width_in - 2 * side, side])
    left, mid, right = tab.rows[0].cells
    for c in (left, mid, right):
        c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    _logo_cell(left, credit, 0.95, 0.9, "CREDIT logo", look, WD_ALIGN_PARAGRAPH.LEFT)
    p = _para(mid, after=1, align=WD_ALIGN_PARAGRAPH.CENTER, look=look, first=True)
    r = p.add_run(header.title)
    _style_run(r, look.title_size if len(header.title) <= 48 else 14, look.maroon, _font(look.title_font), bold=True)
    if header.subtitle:
        _para(mid, header.subtitle, 9.5, after=1, align=WD_ALIGN_PARAGRAPH.CENTER, look=look)
    _para(mid, "Virginia Tech CREDIT" + (f"  ·  {header.date}" if header.date else ""), 8, look.grey, after=0,
          align=WD_ALIGN_PARAGRAPH.CENTER, look=look)
    _logo_cell(right, header.company_logo, 1.35, 0.75, "Company logo", look, WD_ALIGN_PARAGRAPH.RIGHT)
    rule = _para(doc, "", 2, after=4, look=look)
    _rule_under(rule, look.orange, 14, 1)


def _fact_strip(doc, facts: list, width_in: float, look: Look) -> None:
    per_row = 4
    nrows = (len(facts) + per_row - 1) // per_row
    tab = doc.add_table(rows=nrows, cols=per_row)
    _table_borders(tab)
    _cell_margins(tab, 40, 40, 90, 60)
    _fixed(tab, [width_in / per_row] * per_row)
    for i in range(nrows * per_row):
        cell = tab.rows[i // per_row].cells[i % per_row]
        _shade(cell, look.light)
        if i < len(facts):
            label, value = facts[i]
            p = _para(cell, after=0, look=look, first=True)
            r = p.add_run(str(label).upper())
            _style_run(r, 6.8, look.maroon, _font(look.bold_font), bold=True)
            _para(cell, value, 8.5, after=0, look=look)
    for row in tab.rows:
        _no_split(row)


def _heading(doc, title: str, look: Look) -> None:
    p = _para(doc, "", look.heading_size + 1, after=2 if look.word_fitted else 4,
              before=4 if look.word_fitted else 8, look=look)
    write(p, title, look.heading_size + 1, look.maroon, bold=True, look=look)
    _rule_under(p, look.orange, 9, 1)
    _keep_with_next(p)


def _section(doc, sec: Section, width_in: float, look: Look) -> None:
    _heading(doc, sec.title, look)
    gap = 2.5 if look.word_fitted else 4
    figs = sec.figures()
    paras = [p for p in sec.paragraphs if str(p).strip()] or ([] if figs else [MISSING])
    if not figs or sec.wide:
        for i, text in enumerate(paras):
            p = _para(doc, text, look.word_body, after=gap, look=look)
            if i == 0 and len(paras) == 1 and figs:
                _keep_with_next(p)
        for f in figs:
            _figure(doc, f, width_in, look)
        return
    gutter = 0.2
    left_w = width_in * look.text_share - gutter / 2
    right_w = width_in - left_w - gutter
    tab = doc.add_table(rows=1, cols=2)
    _table_borders(tab)
    _cell_margins(tab, 0, 0, 0, 0)
    _fixed(tab, [left_w + gutter, right_w])
    if not sec.flow:
        _no_split(tab.rows[0])                     # the writing and its figure stay on one page, as in the PDF
    left, right = tab.rows[0].cells
    tcm = left._tc.get_or_add_tcPr()                # room between the two columns
    mar = OxmlElement("w:tcMar")
    el = OxmlElement("w:right")
    el.set(qn("w:w"), str(int(gutter * 1440)))
    el.set(qn("w:type"), "dxa")
    mar.append(el)
    tcm.append(mar)
    for i, text in enumerate(paras or [""]):
        _para(left, text, look.word_body, after=gap, look=look, first=i == 0)
    for f in figs:
        _figure(right, f, right_w, look)


def _footer(section, header: Header, width_in: float, look: Look) -> None:
    for footer in (section.footer, section.first_page_footer):
        footer.is_linked_to_previous = False
        p = footer.paragraphs[0]
        stops = p.paragraph_format.tab_stops
        for clear in (3.25, 6.5):                          # Word's own footer stops, so the page number goes right
            stops.add_tab_stop(Inches(clear), WD_TAB_ALIGNMENT.CLEAR)
        stops.add_tab_stop(Inches(width_in), WD_TAB_ALIGNMENT.RIGHT)
        pPr = p._p.get_or_add_pPr()
        bdr = OxmlElement("w:pBdr")
        top = OxmlElement("w:top")
        top.set(qn("w:val"), "single")
        top.set(qn("w:sz"), "5")
        top.set(qn("w:space"), "3")
        top.set(qn("w:color"), look.maroon.lstrip("#").upper())
        bdr.append(top)
        pPr.append(bdr)
        font = _font(look.body_font)
        r = p.add_run(f"Virginia Tech CREDIT  ·  {header.report_name}\tPage ")
        _style_run(r, 7.5, look.grey, font)
        _field(p, "PAGE", 7.5, look.grey, font)
        r = p.add_run(" of ")
        _style_run(r, 7.5, look.grey, font)
        _field(p, "NUMPAGES", 7.5, look.grey, font)


def _running_head(section, header: Header, look: Look) -> None:
    """Later pages: the small CREDIT logo and the title over an orange line (page 1 has the title band instead)."""
    section.different_first_page_header_footer = True
    head = section.header
    head.is_linked_to_previous = False
    p = head.paragraphs[0]
    if CREDIT_LOGO.exists():
        try:
            p.add_run().add_picture(str(CREDIT_LOGO), height=Inches(0.28))
            p.add_run("  ")
        except Exception:          # noqa: BLE001
            pass
    r = p.add_run(header.title)
    _style_run(r, 10.5, look.maroon, _font(look.title_font), bold=True)
    _rule_under(p, look.orange, 8, 2)
    section.first_page_header.is_linked_to_previous = False


def fitted(made, look: Look = LOOK) -> Look:
    """The look that keeps the Word file to the pages this PDF took: its text size and chart heights."""
    return replace(look, word_body=made.body_size, word_chart=made.chart_k, word_fitted=True)


def build(header: Header, sections: list, look: Look = LOOK) -> bytes:
    """The report as a Word document (bytes), from the same Header and Sections as report_pdf.build."""
    doc = Document()
    margin = 0.5 if look.word_fitted else MARGIN
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(PAGE_W), Inches(PAGE_H)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Inches(margin))
    sec.header_distance = Inches(0.3)
    sec.footer_distance = Inches(0.3)
    width_in = PAGE_W - 2 * margin

    normal = doc.styles["Normal"]
    normal.font.name = _font(look.body_font)
    normal.font.size = Pt(look.word_body)
    normal.paragraph_format.space_after = Pt(3)

    props = doc.core_properties
    props.title = header.title
    props.author = "Virginia Tech CREDIT"
    props.subject = header.report_name
    props.comments = "Made by Credit Wizard"

    _running_head(sec, header, look)
    _footer(sec, header, width_in, look)
    first = doc.paragraphs[0] if doc.paragraphs else None
    _title_band(doc, header, width_in, look)
    if first is not None and not first.text:               # the blank paragraph a new document starts with
        first._p.getparent().remove(first._p)
    if header.facts:
        _fact_strip(doc, header.facts, width_in, look)
    for s in sections:
        _section(doc, s, width_in, look)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def text_of(data: bytes) -> str:
    """Every word in a .docx (body, tables, headers and footers), for tests and checks."""
    doc = Document(io.BytesIO(data))
    out = []

    def cells(tables):
        for t in tables:
            for row in t.rows:
                seen = set()
                for c in row.cells:
                    if id(c._tc) in seen:
                        continue
                    seen.add(id(c._tc))
                    out.extend(p.text for p in c.paragraphs)
                    cells(c.tables)

    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            out.append("".join(t.text or "" for t in child.iter(qn("w:t"))))
        elif child.tag == qn("w:tbl"):
            from docx.table import Table
            cells([Table(child, doc)])
    for s in doc.sections:
        for part in (s.header, s.first_page_header, s.footer, s.first_page_footer):
            out.extend(p.text for p in part.paragraphs)
    return "\n".join(x for x in out if x)
