"""The look of CREDIT's two-page PDF reports (the pitch report, and the quarterly pitch update that uses the same page).

One page style, in Virginia Tech colours, shared by every report so they all read the same:
  - a title band on page 1: the title, a line under it, the CREDIT logo on the left and the company logo on the right
    (an empty box saying "Company logo: missing info" when there is none), then a strip of facts (analysts, industry,
    company, bond...);
  - sections: a heading with an orange rule, then two columns, the writing on the left and a chart or small table on
    the right (or the writing across the page when a section has no chart);
  - a footer on every page: "Virginia Tech CREDIT", the report's name and "Page 1 of 2".

Anything the report does not have is written as MISSING ("Missing info"), in grey italics, so the team sees the gap.

The text shrinks a little, step by step, until the report fits its page limit (two pages); if it still does not fit,
the smallest size is kept and `Made.pages` says how many pages it took.

To change the look (when the team's reference design arrives), change LOOK below: colours, fonts, sizes, the column
split and the spacing are all there. Nothing else in the report code needs to change.

Uses reportlab only (its own fonts and its own drawing), so it runs the same on Streamlit Cloud.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Union

from reportlab.graphics.shapes import Drawing, Line, Rect, String, PolyLine, Circle
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle,
                                KeepTogether, Flowable, CondPageBreak)

ROOT = Path(__file__).resolve().parent.parent
CREDIT_LOGO = ROOT / "assets" / "credit_logo.png"
MISSING = "Missing info"


# ------------------------------------------------------------------------------------------------ the look

@dataclass(frozen=True)
class Look:
    maroon: str = "#861F41"         # Virginia Tech Chicago Maroon: headings, title, first chart series
    orange: str = "#E5751F"         # Virginia Tech Burnt Orange: rules, second series, highlights
    grey: str = "#75787B"           # Hokie Stone: third series, captions, missing info
    light: str = "#F4ECEF"          # a light maroon: table header rows and the fact strip
    rule: str = "#D9D9D9"           # thin lines
    ink: str = "#222222"            # body text
    good: str = "#2E7D32"
    new: str = "#1F5FA8"            # blue: neither good nor bad by itself
    warn: str = "#C77700"
    bad: str = "#B71C1C"
    body_font: str = "Helvetica"
    bold_font: str = "Helvetica-Bold"
    italic_font: str = "Helvetica-Oblique"
    title_font: str = "Times-Bold"   # a serif title, like the decks' Georgia
    body_size: float = 8.8           # the largest size tried; it steps down until the report fits
    smallest: float = 7.2
    step: float = 0.3
    title_size: float = 17.0
    heading_size: float = 10.0
    text_share: float = 0.58         # the writing column's share of the page width
    gutter: float = 0.18 * inch
    margin: float = 0.45 * inch
    top_band: float = 1.05 * inch    # page 1 title band
    running_head: float = 0.38 * inch
    footer: float = 0.38 * inch
    para_gap: float = 2.5            # points between paragraphs
    section_gap: float = 3.5         # points before each section heading
    word_body: float = 9.5           # the Word copy's text size (engine/report_docx.py), its charts' share of their
    word_chart: float = 1.0          # height, and whether it must keep to the PDF's pages (smaller gaps and margins)
    word_fitted: bool = False


LOOK = Look()


def hexc(h: str):
    return colors.HexColor(h)


# ------------------------------------------------------------------------------------------------ what goes in

@dataclass
class Chart:
    """A small chart for the right column.
    kind: "bar" (grouped bars), "stacked" (stacked bars with the total on top), "line", or "barline" (the first
    series as bars, the rest as lines).
    series: [(name, [value or None per category])]. fmt: how a value is written ("{:.2f}x", "${:,.0f}mm", "{:.0%}").
    refs: dashed lines across the chart, [(value, label)] (e.g. the 1.50x buy hurdle).
    highlight: categories to shade (e.g. the bond's maturity year)."""
    title: str
    categories: list
    series: list
    fmt: str = "{:,.1f}"
    refs: list = field(default_factory=list)
    kind: str = "bar"
    highlight: list = field(default_factory=list)
    note: str = ""                   # a line under the chart (its source or what it shows)
    height: float = 1.75 * inch
    labels: bool = True              # write each value on its bar or point
    colours: list = field(default_factory=list)    # one colour per series ("#861F41"), else the report's own

    def has_data(self) -> bool:
        return any(v is not None for _, vals in self.series for v in vals)


@dataclass
class SmallTable:
    """A small table for the right column (or across the page). rows: [[cell text]]; the first column is the label.
    colours: {(row, col): "good" / "warn" / "bad" / "new"} to colour a cell's text."""
    title: str
    header: list
    rows: list
    colours: dict = field(default_factory=dict)
    note: str = ""
    widths: Optional[list] = None    # shares of the column width, adding to 1


@dataclass
class Tiles:
    """A few big numbers side by side (e.g. the scorecard rating, FCCR, expected loss)."""
    title: str
    tiles: list                      # [(label, value, small note)]
    note: str = ""


Figure = Union[Chart, SmallTable, Tiles, None]


@dataclass
class Section:
    """One topic: a heading, paragraphs on the left and a figure (or several, stacked) on the right.
    A paragraph may start with "**lead:** " to bold its first words. Text "Missing info" anywhere is shown greyed."""
    title: str
    paragraphs: list
    figure: Union[Figure, list] = None
    wide: bool = False               # True: the figure goes under the text, across the page
    flow: bool = False               # True: the section may run on to the next page instead of moving there whole

    def figures(self) -> list:
        f = self.figure
        return [x for x in (f if isinstance(f, list) else [f]) if x is not None]


@dataclass
class Header:
    title: str                       # e.g. "XPO, Inc. 7.125% Senior Notes due 2031"
    subtitle: str = ""               # e.g. "Pitch report · Recommendation: BUY"
    facts: list = field(default_factory=list)      # [(label, value)] in the strip under the title
    company_logo: Optional[bytes] = None
    report_name: str = "Pitch Report"              # in the footer
    date: str = ""


@dataclass
class Made:
    pdf: bytes
    pages: int
    body_size: float
    fits: bool
    sections: list = field(default_factory=list)   # the sections this PDF holds (a Word copy uses the same ones)
    chart_k: float = 1.0                           # the share of their height the charts were given


# ------------------------------------------------------------------------------------------------ text

def missing(what: str = "") -> str:
    """The marker for a gap, e.g. missing("price") -> "Missing info (price)"."""
    return f"{MISSING} ({what})" if what else MISSING


def value_or_missing(v, what: str = "") -> str:
    if v is None:
        return missing(what)
    s = str(v).strip()
    return s if s and s not in ("—", "-", "n.a.", "None") else missing(what)


def _esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def markup(text: str, look: Look = LOOK) -> str:
    """Plain text with **bold** and Missing info, made safe for a reportlab Paragraph."""
    t = _esc(str(text))
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(Missing info(?: \([^)]*\))?)",
               rf'<font color="{look.grey}"><i>\1</i></font>', t)
    return t


@dataclass
class _Styles:
    body: ParagraphStyle
    small: ParagraphStyle
    caption: ParagraphStyle
    heading: ParagraphStyle
    cell: ParagraphStyle
    cell_bold: ParagraphStyle
    fact_label: ParagraphStyle
    fact_value: ParagraphStyle


def _styles(look: Look, size: float) -> _Styles:
    lead = size * 1.22
    body = ParagraphStyle("body", fontName=look.body_font, fontSize=size, leading=lead, textColor=hexc(look.ink),
                          alignment=TA_LEFT, spaceAfter=look.para_gap)
    small = replace_style(body, "small", fontSize=size - 1, leading=(size - 1) * 1.2, spaceAfter=0)
    caption = replace_style(small, "caption", textColor=hexc(look.grey), fontName=look.italic_font)
    heading = ParagraphStyle("heading", fontName=look.bold_font, fontSize=look.heading_size,
                             leading=look.heading_size * 1.2, textColor=hexc(look.maroon), spaceAfter=0)
    cell = replace_style(small, "cell", fontSize=size - 1.2, leading=(size - 1.2) * 1.18)
    cell_bold = replace_style(cell, "cell_bold", fontName=look.bold_font)
    fact_label = ParagraphStyle("fact_label", fontName=look.bold_font, fontSize=6.6, leading=8,
                                textColor=hexc(look.maroon))
    fact_value = ParagraphStyle("fact_value", fontName=look.body_font, fontSize=8, leading=9.6,
                                textColor=hexc(look.ink))
    return _Styles(body, small, caption, heading, cell, cell_bold, fact_label, fact_value)


def replace_style(s: ParagraphStyle, name: str, **kw) -> ParagraphStyle:
    n = ParagraphStyle(name, parent=s)
    for k, v in kw.items():
        setattr(n, k, v)
    return n


# ------------------------------------------------------------------------------------------------ charts

def _fmt(fmt: str, v) -> str:
    try:
        return fmt.format(v)
    except (ValueError, TypeError):
        return str(v)


def _nice(lo: float, hi: float) -> tuple:
    """Axis bounds and a step that read well."""
    if hi == lo:
        hi = lo + 1
    span = hi - lo
    raw = span / 4
    mag = 10 ** len(str(int(abs(raw)))) / 10 if raw >= 1 else 10 ** -len(f"{raw:.10f}".split(".")[1].rstrip("0")[:1] or "1")
    for m in (0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5, 10):
        step = m * mag if raw >= 1 else m
        if span / step <= 5:
            break
    if raw < 1:
        for step in (0.05, 0.1, 0.2, 0.25, 0.5, 1.0):
            if span / step <= 5:
                break
    import math
    return math.floor(lo / step) * step, math.ceil(hi / step) * step, step


def chart_drawing(c: Chart, width: float, look: Look = LOOK, k: float = 1.0) -> Drawing:
    """The chart as a reportlab Drawing, width points wide (k: a share of its height, to fit the page)."""
    pal = list(c.colours) or [look.maroon, look.orange, look.grey, "#C9879D", "#F4B183"]
    h = c.height * k
    d = Drawing(width, h)
    names = [n for n, _ in c.series]
    refs = {label: v for v, label in c.refs}               # the dashed lines are named beside the series, clear of the bars
    legend_rows = _legend_rows((names if len(names) > 1 else []) + list(refs), width - 30, look) if len(names) > 1 or refs else []
    legend_h = 10 * len(legend_rows)
    left, right, bottom, top = 30, 6, 14, 6 + legend_h
    pw, ph = width - left - right, h - bottom - top
    vals = [v for _, vs in c.series for v in vs if v is not None] + [r[0] for r in c.refs]
    if c.kind == "stacked":
        vals += [sum((vs[i] or 0) for _, vs in c.series if i < len(vs)) for i in range(len(c.categories))]
    if not vals:
        d.add(String(width / 2, h / 2, MISSING, fontName=look.italic_font, fontSize=8, fillColor=hexc(look.grey),
                     textAnchor="middle"))
        return d
    lo, hi = min(0.0, min(vals)), max(0.0, max(vals))
    lo, hi, step = _nice(lo, hi * 1.08 if hi > 0 else hi)
    y = lambda v: bottom + (v - lo) / (hi - lo) * ph
    n = max(len(c.categories), 1)
    slot = pw / n

    # grid and axis labels
    t = lo
    axis_fmt = re.sub(r"\{:[^}]*\}", "{:,.%df}" % (0 if step >= 1 else (1 if step >= 0.1 else 2)), c.fmt)
    while t <= hi + 1e-9:
        d.add(Line(left, y(t), left + pw, y(t), strokeColor=hexc(look.rule), strokeWidth=0.4))
        d.add(String(left - 3, y(t) - 2.5, _fmt(axis_fmt, t), fontName=look.body_font, fontSize=6,
                     fillColor=hexc(look.grey), textAnchor="end"))
        t += step
    d.add(Line(left, y(0), left + pw, y(0), strokeColor=hexc(look.grey), strokeWidth=0.6))

    for i, cat in enumerate(c.categories):
        x0 = left + i * slot
        if cat in c.highlight:
            d.add(Rect(x0, bottom, slot, ph, fillColor=hexc(look.light), strokeColor=None))
        d.add(String(x0 + slot / 2, 4, str(cat), fontName=look.body_font, fontSize=6.2, fillColor=hexc(look.ink),
                     textAnchor="middle"))

    if c.kind == "stacked":
        bw = slot * 0.6
        for i in range(len(c.categories)):
            x, base = left + i * slot + slot * 0.2, 0.0
            for j, (name, vs) in enumerate(c.series):
                v = vs[i] if i < len(vs) else None
                if not v:
                    continue
                d.add(Rect(x, y(base), bw, y(base + v) - y(base), fillColor=hexc(pal[j % len(pal)]),
                           strokeColor=colors.white, strokeWidth=0.3))
                base += v
            if base and c.labels:
                d.add(String(x + bw / 2, y(base) + 2, _fmt(c.fmt, base), fontName=look.body_font, fontSize=5.8,
                             fillColor=hexc(look.ink), textAnchor="middle"))
    bars = [] if c.kind == "stacked" else c.series if c.kind == "bar" else (c.series[:1] if c.kind == "barline" else [])
    lines = c.series[1:] if c.kind == "barline" else (c.series if c.kind == "line" else [])
    nb = max(len(bars), 1)
    bw = slot * 0.7 / nb
    for j, (name, vs) in enumerate(bars):
        colour = hexc(pal[j % len(pal)])
        for i, v in enumerate(vs):
            if v is None:
                continue
            x = left + i * slot + slot * 0.15 + j * bw
            y0, y1 = y(0), y(v)
            d.add(Rect(x, min(y0, y1), bw, abs(y1 - y0), fillColor=colour, strokeColor=None))
            if c.labels:
                d.add(String(x + bw / 2, (y1 + 2) if v >= 0 else (y1 - 7), _fmt(c.fmt, v),
                             fontName=look.body_font, fontSize=5.6 if nb > 1 else 6, fillColor=hexc(look.ink),
                             textAnchor="middle"))
    for j, (name, vs) in enumerate(lines):
        colour = hexc(pal[(j + len(bars)) % len(pal)])
        pts = [(left + i * slot + slot / 2, y(v)) for i, v in enumerate(vs) if v is not None]
        under = [any(o is not vs and i < len(o) and o[i] is not None and o[i] > v for _, o in lines)
                 for i, v in enumerate(vs) if v is not None]      # the lower of two lines has its numbers beneath it
        if len(pts) > 1:
            d.add(PolyLine([p for xy in pts for p in xy], strokeColor=colour, strokeWidth=1.4))
        for (px, py), v, low in zip(pts, [v for v in vs if v is not None], under):
            d.add(Circle(px, py, 1.8, fillColor=colour, strokeColor=colour))
            if c.labels:
                d.add(String(px, py - 8 if low else py + 3.5, _fmt(c.fmt, v), fontName=look.body_font, fontSize=5.6,
                             fillColor=colour, textAnchor="middle"))
    for v, label in c.refs:
        d.add(Line(left, y(v), left + pw, y(v), strokeColor=hexc(look.bad), strokeWidth=0.8,
                   strokeDashArray=[3, 2]))

    # legend across the top (one or two rows)
    j = 0
    for r, row in enumerate(legend_rows):
        x, yy = left, h - 8 - 10 * r
        for name in row:
            if name in refs:
                d.add(Line(x - 1, yy + 3, x + 7, yy + 3, strokeColor=hexc(look.bad), strokeWidth=0.8, strokeDashArray=[3, 2]))
            else:
                d.add(Rect(x, yy, 6, 6, fillColor=hexc(pal[j % len(pal)]), strokeColor=None))
            d.add(String(x + 8, yy + 0.5, name, fontName=look.body_font, fontSize=6.2, fillColor=hexc(look.ink)))
            x += 14 + stringWidth(name, look.body_font, 6.2)
            j += 1
    return d


def _legend_rows(names: list, width: float, look: Look) -> list:
    rows, row, used = [], [], 0.0
    for n in names:
        w = 14 + stringWidth(n, look.body_font, 6.2)
        if row and used + w > width:
            rows.append(row)
            row, used = [], 0.0
        row.append(n)
        used += w
    return rows + ([row] if row else [])


# ------------------------------------------------------------------------------------------------ figures

_CHART_K = [1.0]                     # charts' share of their height, for this build (see build)


def _figure_flowables(f, width: float, st: _Styles, look: Look) -> list:
    out = []
    title = Paragraph(f"<b>{markup(f.title, look)}</b>", replace_style(st.small, "ft", textColor=hexc(look.maroon)))
    out.append(title)
    out.append(Spacer(1, 2))
    if isinstance(f, Chart):
        if f.has_data():
            out.append(_DrawingFlowable(chart_drawing(f, width, look, _CHART_K[0])))
        else:
            out.append(Paragraph(markup(missing(), look), st.caption))
    elif isinstance(f, SmallTable):
        out.append(_small_table(f, width, st, look))
    elif isinstance(f, Tiles):
        out.append(_tiles(f, width, st, look))
    if getattr(f, "note", ""):
        out.append(Spacer(1, 1))
        out.append(Paragraph(markup(f.note, look), st.caption))
    return out


class _DrawingFlowable(Flowable):
    def __init__(self, d: Drawing):
        super().__init__()
        self.d = d
        self.width, self.height = d.width, d.height

    def wrap(self, aw, ah):
        return self.width, self.height

    def draw(self):
        from reportlab.graphics import renderPDF
        renderPDF.draw(self.d, self.canv, 0, 0)


def _small_table(t: SmallTable, width: float, st: _Styles, look: Look) -> Table:
    ncol = max([len(t.header)] + [len(r) for r in t.rows]) if (t.header or t.rows) else 1
    shares = t.widths or ([0.4] + [0.6 / max(ncol - 1, 1)] * (ncol - 1) if ncol > 1 else [1.0])
    cw = [width * s for s in shares]
    data = []
    if t.header:
        data.append([Paragraph(f"<b>{markup(h, look)}</b>", st.cell) for h in t.header])
    for ri, r in enumerate(t.rows):
        row = []
        for ci in range(ncol):
            text = r[ci] if ci < len(r) else ""
            style = st.cell_bold if ci == 0 else st.cell
            tone = t.colours.get((ri, ci))
            body = markup(text, look)
            if tone:
                body = f'<font color="{getattr(look, tone, look.ink)}">{body}</font>'
            row.append(Paragraph(body, style))
        data.append(row)
    if not data:
        data = [[Paragraph(markup(missing(), look), st.caption)]]
        cw = [width]
    tab = Table(data, colWidths=cw, hAlign="LEFT", repeatRows=1 if t.header else 0)
    cmds = [("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2.5), ("RIGHTPADDING", (0, 0), (-1, -1), 2.5),
            ("TOPPADDING", (0, 0), (-1, -1), 1.3), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.3),
            ("LINEBELOW", (0, 0), (-1, -1), 0.3, hexc(look.rule))]
    if t.header:
        cmds += [("BACKGROUND", (0, 0), (-1, 0), hexc(look.light)),
                 ("LINEBELOW", (0, 0), (-1, 0), 0.6, hexc(look.maroon))]
    tab.setStyle(TableStyle(cmds))
    return tab


def _tiles(t: Tiles, width: float, st: _Styles, look: Look) -> Table:
    if len(t.tiles) > 3 and width / len(t.tiles) < 1.0 * inch:       # too narrow: two rows of tiles
        half = (len(t.tiles) + 1) // 2
        rows = [_tiles(Tiles("", t.tiles[:half]), width, st, look), _tiles(Tiles("", t.tiles[half:]), width, st, look)]
        tab = Table([[r] for r in rows], colWidths=[width])
        tab.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        return tab
    n = max(len(t.tiles), 1)
    big = ParagraphStyle("big", fontName=look.bold_font, fontSize=12, leading=13.5, textColor=hexc(look.maroon),
                         alignment=TA_CENTER)
    lab = replace_style(st.cell, "tl", alignment=TA_CENTER, textColor=hexc(look.grey))
    note = replace_style(st.cell, "tn", alignment=TA_CENTER, fontSize=st.cell.fontSize - 0.4)
    cells = []
    for label, value, sub in t.tiles:
        v = str(value)
        size = big.fontSize                       # a long value shrinks to fit its tile on one line
        while size > 8 and stringWidth(v, look.bold_font, size) > width / n - 10:
            size -= 0.5
        fit = replace_style(big, "bf", fontSize=size, leading=max(size * 1.12, 9))
        vs = fit if MISSING not in v else replace_style(big, "bm", fontSize=7.5, leading=13.5, textColor=hexc(look.grey),
                                                        fontName=look.italic_font)
        cells.append([Paragraph(markup(label, look), lab), Paragraph(_esc(v), vs),
                      Paragraph(markup(sub, look), note)])
    tab = Table([cells], colWidths=[width / n] * n)
    inner = []
    for i in range(n):
        inner.append(Table([[c] for c in cells[i]], colWidths=[width / n - 6]))
        inner[-1].setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"),
                                       ("TOPPADDING", (0, 0), (-1, -1), 0.5),
                                       ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5)]))
    tab = Table([inner], colWidths=[width / n] * n)
    tab.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, hexc(look.rule)),
                             ("INNERGRID", (0, 0), (-1, -1), 0.4, hexc(look.rule)),
                             ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                             ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    return tab


# ------------------------------------------------------------------------------------------------ the page

def _logo(img: Optional[bytes], path: Optional[Path] = None):
    try:
        if img:
            return ImageReader(io.BytesIO(img))
        if path and path.exists():
            return ImageReader(str(path))
    except Exception:              # a file that is not a picture: leave the box empty
        return None
    return None


def _draw_logo(canv, reader, x: float, y: float, w: float, h: float, look: Look, label: str) -> None:
    """Fit the picture in the box (keeping its shape); an empty labelled box when there is none."""
    if reader is None:
        canv.setStrokeColor(hexc(look.rule))
        canv.setDash(2, 2)
        canv.rect(x, y, w, h, stroke=1, fill=0)
        canv.setDash()
        canv.setFillColor(hexc(look.grey))
        canv.setFont(look.italic_font, 6.5)
        canv.drawCentredString(x + w / 2, y + h / 2 + 2, label)
        canv.drawCentredString(x + w / 2, y + h / 2 - 6, MISSING)
        return
    iw, ih = reader.getSize()
    k = min(w / iw, h / ih)
    dw, dh = iw * k, ih * k
    canv.drawImage(reader, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh, mask="auto")


def _first_page(header: Header, look: Look):
    credit = _logo(None, CREDIT_LOGO)
    company = _logo(header.company_logo)

    def draw(canv, doc):
        W, H = doc.pagesize
        m = look.margin
        top = H - m
        band = look.top_band
        logo_h = band - 0.12 * inch
        _draw_logo(canv, credit, m, top - logo_h, logo_h * 1.02, logo_h, look, "CREDIT logo")
        _draw_logo(canv, company, W - m - 1.45 * inch, top - logo_h + 0.12 * inch, 1.45 * inch, logo_h - 0.24 * inch,
                   look, "Company logo")
        canv.setFillColor(hexc(look.maroon))
        size, lines = look.title_size, [header.title]
        maxw = W - 2 * m - 3.1 * inch
        while stringWidth(header.title, look.title_font, size) > maxw and size > 13:
            size -= 0.5
        if stringWidth(header.title, look.title_font, size) > maxw:          # still too long: two lines
            words, lines = header.title.split(), ["", ""]
            for w in words:
                k = 0 if not lines[1] and stringWidth((lines[0] + " " + w).strip(), look.title_font, size) <= maxw \
                    else 1
                lines[k] = (lines[k] + " " + w).strip()
            while max(stringWidth(t, look.title_font, size) for t in lines) > maxw and size > 9:
                size -= 0.5
        canv.setFont(look.title_font, size)
        if len(lines) == 1:
            canv.drawCentredString(W / 2, top - 0.42 * inch, lines[0])
        else:
            canv.drawCentredString(W / 2, top - 0.22 * inch, lines[0])             # (clear of the line below them)
            canv.drawCentredString(W / 2, top - 0.22 * inch - size * 1.1, lines[1])
        if header.subtitle:
            canv.setFillColor(hexc(look.ink))
            canv.setFont(look.body_font, 9)
            canv.drawCentredString(W / 2, top - 0.62 * inch, header.subtitle)
        canv.setFillColor(hexc(look.grey))
        canv.setFont(look.body_font, 7.5)
        canv.drawCentredString(W / 2, top - 0.79 * inch,
                               "Virginia Tech CREDIT" + (f"  ·  {header.date}" if header.date else ""))
        canv.setStrokeColor(hexc(look.orange))
        canv.setLineWidth(1.6)
        canv.line(m, top - band, W - m, top - band)
        _footer(canv, doc, header, look)
    return draw


def _later_page(header: Header, look: Look):
    credit = _logo(None, CREDIT_LOGO)

    def draw(canv, doc):
        W, H = doc.pagesize
        m = look.margin
        top = H - m
        if credit:
            _draw_logo(canv, credit, m, top - 0.3 * inch, 0.31 * inch, 0.3 * inch, look, "")
        canv.setFillColor(hexc(look.maroon))
        canv.setFont(look.title_font, 10.5)
        canv.drawString(m + 0.4 * inch, top - 0.2 * inch, header.title)
        canv.setStrokeColor(hexc(look.orange))
        canv.setLineWidth(1.0)
        canv.line(m, top - look.running_head + 0.02 * inch, W - m, top - look.running_head + 0.02 * inch)
        _footer(canv, doc, header, look)
    return draw


def _footer(canv, doc, header: Header, look: Look) -> None:
    W, H = doc.pagesize
    m = look.margin
    y = m - 0.12 * inch
    canv.setStrokeColor(hexc(look.maroon))
    canv.setLineWidth(0.6)
    canv.line(m, y + 0.16 * inch, W - m, y + 0.16 * inch)
    canv.setFillColor(hexc(look.grey))
    canv.setFont(look.body_font, 7)
    canv.drawString(m, y, f"Virginia Tech CREDIT  ·  {header.report_name}")
    canv.drawRightString(W - m, y, f"Page {doc.page} of {getattr(doc, 'total_pages', '?')}")


def _fact_strip(facts: list, width: float, st: _Styles, look: Look) -> Table:
    """The analysts / industry / company / bond strip under the title: label over value, in up to 4 columns."""
    per_row = 4
    cells = [[Paragraph(markup(lab, look).upper(), st.fact_label), Paragraph(markup(val, look), st.fact_value)]
             for lab, val in facts]
    rows = []
    for i in range(0, len(cells), per_row):
        chunk = cells[i:i + per_row]
        chunk += [["", ""]] * (per_row - len(chunk))
        rows.append([Table([[c[0]], [c[1]]], colWidths=[width / per_row - 8]) for c in chunk])
    for r in rows:
        for t in r:
            if isinstance(t, Table):
                t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                       ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    tab = Table(rows, colWidths=[width / per_row] * per_row)
    tab.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), hexc(look.light)),
                             ("VALIGN", (0, 0), (-1, -1), "TOP"),
                             ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 3),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return tab


def _heading(title: str, width: float, st: _Styles, look: Look) -> Table:
    t = Table([[Paragraph(markup(title, look), st.heading)]], colWidths=[width])
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 1.1, hexc(look.orange)),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                           ("TOPPADDING", (0, 0), (-1, -1), 0)]))
    return t


def _section(sec: Section, width: float, st: _Styles, look: Look) -> list:
    figs = sec.figures()
    paras = [Paragraph(markup(p, look), st.body) for p in sec.paragraphs if str(p).strip()] or \
        ([] if figs else [Paragraph(markup(missing(), look), st.body)])
    out = [Spacer(1, look.section_gap), _heading(sec.title, width, st, look), Spacer(1, 2.5)]
    if not figs:
        return [KeepTogether(out[:3] + paras[:1])] + paras[1:]
    if sec.wide:                                     # writing, then the figures across the page
        body = paras + ([Spacer(1, 2)] if paras else [])
        for f in figs:
            parts = _figure_flowables(f, width, st, look)
            if not getattr(f, "title", ""):
                parts = parts[2:]                    # no empty title line
            body += parts + [Spacer(1, 3)]
        # the heading never ends a page alone, but a long table may carry on to the next page (its header repeats)
        return [_Headed(out, body)]
    if not paras:
        paras = [Spacer(1, 1)]
    left_w = width * look.text_share - look.gutter / 2
    right_w = width - left_w - look.gutter
    right = []
    for f in figs:                                   # each figure in one block, so its title never parts from it
        block = Table([[x] for x in _figure_flowables(f, right_w, st, look)], colWidths=[right_w])
        block.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                   ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        right += [block, Spacer(1, 4)]
    tab = Table([[paras, right]], colWidths=[left_w + look.gutter / 2, right_w + look.gutter / 2],
                splitInRow=1)
    tab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                             ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (0, -1), look.gutter),
                             ("RIGHTPADDING", (1, 0), (1, -1), 0),
                             ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    if sec.flow:
        return [CondPageBreak(1.6 * inch)] + out + [tab]
    return [KeepTogether(out + [tab])]          # the heading, the writing and the figure stay on one page


class _Headed(Flowable):
    """A heading and what follows it: kept together when it fits, otherwise split inside the body (a table breaks
    between rows) as long as the heading and the first part of the body fit on this page."""

    def __init__(self, head: list, body: list):
        super().__init__()
        self.head, self.body = head, body
        self._sizes = []

    def wrap(self, aw, ah):
        self._sizes = [f.wrap(aw, ah) for f in self.head + self.body]
        self.width = aw
        self.height = sum(h for _, h in self._sizes)
        return aw, self.height

    def drawOn(self, canv, x, y, _sW=0):
        top = y + self.height
        for f, (_, h) in zip(self.head + self.body, self._sizes):
            top -= h
            f.drawOn(canv, x, top, _sW)

    def split(self, aw, ah):
        used = sum(f.wrap(aw, ah)[1] for f in self.head)
        room = ah - used
        out = list(self.head)
        for i, f in enumerate(self.body):
            h = f.wrap(aw, room)[1]
            if h <= room:
                out.append(f)
                room -= h
                continue
            parts = f.split(aw, room)
            if len(parts) < 2 or (i == 0 and not parts):
                break
            first_h = parts[0].wrap(aw, room)[1]
            if first_h > room:
                break
            return out + [parts[0], _Rest(parts[1:] + self.body[i + 1:])]
        return []                                   # nothing useful fits here: the whole section moves on


class _Rest(Flowable):
    """What is left of a split section, placed as ordinary flowables."""

    def __init__(self, items: list):
        super().__init__()
        self.items = items

    def wrap(self, aw, ah):
        self._sizes = [f.wrap(aw, ah) for f in self.items]
        self.width, self.height = aw, sum(h for _, h in self._sizes)
        return aw, self.height

    def drawOn(self, canv, x, y, _sW=0):
        top = y + self.height
        for f, (_, h) in zip(self.items, self._sizes):
            top -= h
            f.drawOn(canv, x, top, _sW)

    def split(self, aw, ah):
        if not self.items:
            return []
        first = self.items[0]
        if first.wrap(aw, ah)[1] <= ah:
            return list(self.items)
        parts = first.split(aw, ah)
        if len(parts) >= 2 and parts[0].wrap(aw, ah)[1] <= ah:
            return [parts[0], _Rest(parts[1:] + self.items[1:])]
        return []                                   # nothing fits here: carry on at the top of the next page


class _Doc(BaseDocTemplate):
    total_pages = "?"


def _build(header: Header, sections: list, look: Look, size: float, total: Union[int, str]) -> tuple:
    buf = io.BytesIO()
    W, H = letter
    m = look.margin
    doc = _Doc(buf, pagesize=letter, leftMargin=m, rightMargin=m, topMargin=m, bottomMargin=m,
               title=header.title, author="Virginia Tech CREDIT", subject=header.report_name)
    doc.total_pages = total
    width = W - 2 * m
    first = Frame(m, m + look.footer - 0.1 * inch, width, H - 2 * m - look.top_band - look.footer + 0.04 * inch,
                  id="first", leftPadding=0, rightPadding=0, topPadding=4, bottomPadding=0)
    later = Frame(m, m + look.footer - 0.1 * inch, width, H - 2 * m - look.running_head - look.footer + 0.06 * inch,
                  id="later", leftPadding=0, rightPadding=0, topPadding=4, bottomPadding=0)
    doc.addPageTemplates([PageTemplate("first", [first], onPage=_first_page(header, look)),
                          PageTemplate("later", [later], onPage=_later_page(header, look))])
    from reportlab.platypus import NextPageTemplate
    st = _styles(look, size)
    story = [NextPageTemplate("later")]
    if header.facts:
        story.append(_fact_strip(header.facts, width, st, look))
    for sec in sections:
        story += _section(sec, width, st, look)
    doc.build(story)
    return buf.getvalue(), doc.page


def build(header: Header, sections: list, max_pages: int = 2, look: Look = LOOK) -> Made:
    """The report as PDF bytes. Shrinks the text step by step until it fits max_pages; if the smallest text still
    runs over, the charts get a little shorter too (down to 75% of their height)."""
    size, k = look.body_size, 1.0
    while True:
        _CHART_K[0] = k
        pdf, pages = _build(header, sections, look, size, "?")
        if pages <= max_pages:
            break
        if size - look.step >= look.smallest - 1e-9:
            size = round(size - look.step, 2)
        elif k > 0.76:
            k = round(k - 0.08, 2)
        else:
            break
    pdf, pages = _build(header, sections, look, size, pages)       # again, now that "Page n of N" knows N
    _CHART_K[0] = 1.0
    return Made(pdf, pages, size, pages <= max_pages, list(sections), k)
