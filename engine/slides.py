"""Results as PowerPoint slides, in the format of a template deck.

The template is any .pptx in the team's format. Its slides are NOT copied. What is copied:
  - the frame that repeats on most slides (logo, lines and other shapes without text)
  - the title style (font, size, colour, position), the subtitle, the "Source:" footer and the page number
  - the body text style, the panel colour and the table style (header fill, banded rows)
Anything the template does not show falls back to a plain default (the CREDIT colours).

Slides are built from the tables recorded on the Results tab (the same ones as the Excel download), so every
section of the results can become a slide, with no company-specific code.
"""

from __future__ import annotations

import copy
import io
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

FULL, HEADINGS = "Full detail", "Headings only"
DETAILS = [FULL, HEADINGS]
TITLE_SLIDE = "Title slide"
FIXED_SHEETS = ("Terms and sources", "EBITDA", "Company-wide", "Covenant terms")
SOURCE_TEXT = "Source: company filings, team model, CREDIT covenant analysis"


# ---------------------------------------------------------------- what is copied from the template

@dataclass
class Style:
    font: str = "Calibri"
    accent: str = "861F41"          # titles, table headers, big numbers
    text: str = "262626"
    muted: str = "7F7F7F"
    panel: str = "F2F2F2"           # stat tiles, banded rows
    header_text: str = "FFFFFF"
    title_size: float = 28.0
    title_box: tuple = (1.05, 0.20, 9.30, 0.58)      # inches: x, y, w, h
    subtitle_size: float = 14.0
    subtitle_y: float = 1.00
    body_size: float = 13.0
    table_size: float = 11.0
    footer_box: tuple = (1.05, 6.66, 8.00, 0.20)
    footer_size: float = 9.0
    page_box: Optional[tuple] = (11.28, 6.66, 1.00, 0.30)
    content_top: float = 1.45
    content_bottom: float = 6.45
    left: float = 1.05
    width: float = 11.23
    slide_w: float = 13.333
    slide_h: float = 7.5
    layout_name: str = ""
    frame: list = field(default_factory=list)          # ("picture", blob, box) or ("shape", xml element)
    found: list = field(default_factory=list)          # plain words: what was copied


def _rgb(font_or_fill) -> Optional[str]:
    try:
        c = font_or_fill.color if hasattr(font_or_fill, "color") else font_or_fill.fore_color
        return str(c.rgb) if c is not None and c.type is not None and c.rgb is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def _fill_rgb(shape) -> Optional[str]:
    try:
        if shape.fill.type == 1:                       # MSO_FILL.SOLID
            return str(shape.fill.fore_color.rgb)
    except (AttributeError, TypeError, ValueError, KeyError):
        pass
    return None


def _inches(shape) -> tuple:
    return tuple(round(Emu(v or 0).inches, 2) for v in (shape.left, shape.top, shape.width, shape.height))


def _first_run(shape):
    if not getattr(shape, "has_text_frame", True):      # table cells always have a text frame
        return None
    for p in shape.text_frame.paragraphs:
        for r in p.runs:
            if r.text.strip():
                return r
    return None


def _size(run) -> Optional[float]:
    return run.font.size.pt if run is not None and run.font.size else None


def _has_rel(el) -> bool:
    return any(a.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}")
               for node in el.iter() for a in node.attrib)


def _most(counter: Counter, default):
    return counter.most_common(1)[0][0] if counter else default


def read_template(data: bytes) -> Style:
    """Work out the format of a template deck (bytes of a .pptx)."""
    prs = Presentation(io.BytesIO(data))
    s = Style()
    s.slide_w, s.slide_h = Emu(prs.slide_width).inches, Emu(prs.slide_height).inches
    slides = list(prs.slides)
    if not slides:
        s.layout_name = prs.slide_layouts[0].name if len(prs.slide_layouts) else ""
        s.found.append("The template has no slides, so only its slide size and master are used.")
        return s
    s.layout_name = _most(Counter(sl.slide_layout.name for sl in slides), "")

    # 1. the frame: shapes without text in the same place on most slides
    seen, first = Counter(), {}
    for sl in slides:
        sigs = set()
        for sh in sl.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                continue
            if sh.shape_type not in (MSO_SHAPE_TYPE.PICTURE, MSO_SHAPE_TYPE.AUTO_SHAPE, MSO_SHAPE_TYPE.LINE,
                                     MSO_SHAPE_TYPE.FREEFORM):
                continue
            sig = (sh.shape_type, _inches(sh))
            if sig in sigs:
                continue
            sigs.add(sig)
            seen[sig] += 1
            first.setdefault(sig, sh)
    need = max(2, math.ceil(0.5 * len(slides))) if len(slides) > 1 else 1
    for sig, n in seen.items():
        if n < need:
            continue
        sh = first[sig]
        if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
            try:
                s.frame.append(("picture", sh.image.blob, _inches(sh)))
                s.found.append(f"Picture '{sh.name}' (on {n} of {len(slides)} slides)")
            except (AttributeError, ValueError, KeyError):
                pass
        elif not _has_rel(sh._element):
            s.frame.append(("shape", copy.deepcopy(sh._element), _inches(sh)))
            s.found.append(f"Shape '{sh.name}' (on {n} of {len(slides)} slides)")

    # 2. title, subtitle, footer, page number, body text
    titles, subs, foots, pages, body, colours = Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
    for i, sl in enumerate(slides, 1):
        texts = [sh for sh in sl.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
        top = [sh for sh in texts if Emu(sh.top or 0).inches < 0.2 * s.slide_h and _size(_first_run(sh))]
        title = max(top, key=lambda sh: _size(_first_run(sh)), default=None)
        if title is not None:
            r = _first_run(title)
            titles[(r.font.name, _size(r), _rgb(r.font), _inches(title))] += 1
        for sh in texts:
            r, (x, y, w, h) = _first_run(sh), _inches(sh)
            if r is None or sh is title:
                continue
            txt = sh.text_frame.text.strip()
            if y > 0.85 * s.slide_h and txt.lower().startswith("source"):
                foots[((x, y, w, max(h, 0.2)), _size(r), _rgb(r.font))] += 1
            elif y > 0.85 * s.slide_h and txt == str(i):
                pages[(x, y, w, max(h, 0.25))] += 1
            elif title is not None and 0 < y - Emu(title.top).inches < 1.1 and not r.font.bold:
                subs[(y, _size(r), _rgb(r.font))] += 1
            else:
                for p in sh.text_frame.paragraphs:
                    for run in p.runs:
                        if run.text.strip() and _size(run):
                            body[(_size(run), _rgb(run.font))] += len(run.text)
                            if run.font.name:
                                colours["font:" + run.font.name] += len(run.text)
    if titles:
        name, size, colour, box = _most(titles, None)
        s.font = name or s.font
        s.title_size, s.title_box = size or s.title_size, box
        s.accent = colour or s.accent
        s.found.append(f"Title: {s.font} {s.title_size:.0f}pt, colour #{s.accent}")
    if subs:
        y, size, colour = _most(subs, None)
        s.subtitle_y, s.subtitle_size = y, size or s.subtitle_size
        s.muted = colour or s.muted
        s.found.append(f"Subtitle: {s.subtitle_size:.0f}pt, colour #{s.muted}")
    if foots:
        box, size, colour = _most(foots, None)
        s.footer_box, s.footer_size = box, size or s.footer_size
        s.found.append(f"'Source:' footer: {s.footer_size:.0f}pt")
    if pages:
        s.page_box = _most(pages, None)
        s.found.append("Page number")
    if body:
        sized = Counter({k: v for k, v in body.items() if 11 <= k[0] <= 18})
        size, colour = _most(sized or body, (s.body_size, None))
        s.body_size, s.text = size, colour or s.text
        s.found.append(f"Body text: {s.body_size:.0f}pt, colour #{s.text}")

    # 3. panel colour and table style
    fills = Counter()
    for sl in slides:
        for sh in sl.shapes:
            if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
                f, (x, y, w, h) = _fill_rgb(sh), _inches(sh)
                if f and f.upper() not in ("FFFFFF", s.accent.upper()) and w * h > 1.0:
                    fills[f] += 1
    if fills:
        s.panel = _most(fills, s.panel)
        s.found.append(f"Panel colour #{s.panel}")
    for sl in slides:
        tbl = next((sh.table for sh in sl.shapes if sh.has_table), None)
        if tbl is None or len(tbl.rows) < 2:
            continue
        head = tbl.cell(0, 0)
        hf = _fill_rgb(head)
        bf = next((f for f in (_fill_rgb(tbl.cell(i, 0)) for i in range(1, min(5, len(tbl.rows))))
                   if f and f.upper() != "FFFFFF"), None)
        hr = _first_run(head)
        if hf:
            s.found.append(f"Table header #{hf}" + (f", banded rows #{bf}" if bf else ""))
            s.accent_table = hf
        if bf:
            s.panel_table = bf
        if hr is not None and _rgb(hr.font):
            s.header_text = _rgb(hr.font)
        br = _first_run(tbl.cell(1, 0))
        if _size(br):
            s.table_size = min(_size(br), 12.0)
        break

    # 4. where content goes
    s.left = s.title_box[0]
    s.width = s.slide_w - 2 * s.left
    s.content_top = max(s.subtitle_y + 0.45, s.title_box[1] + s.title_box[3] + 0.5)
    s.content_bottom = s.footer_box[1] - 0.2
    if not s.found:
        s.found.append("Nothing could be read from the template; a plain default format is used.")
    return s


# ---------------------------------------------------------------- sections of the results

@dataclass
class Section:
    key: str
    name: str            # shown in the checklist
    title: str           # slide title
    subtitle: str
    tables: list
    default: bool = True
    commentary: list = field(default_factory=list)     # bullets written from the numbers (engine/commentary.py)
    row_commentary: list = field(default_factory=list)  # one bullet per table row (shown beside those rows)
    chart: Optional[dict] = None                         # {"categories", "series"}: lines picked on screen


# Sections shown for every scenario on one slide (base rows, then the downside rows, line by line)
MERGE_SCENARIOS = ("FCCR", "Covenant test:")


def _scenario_tag(sheet: str) -> str:
    return re.sub(r"\s+case$", "", sheet.strip(), flags=re.I).lower()


def _stack(tables: list) -> list:
    """Per-scenario tables with the same columns become one table: each line, then the same line in the
    next scenario ("Ratio (base)", "Ratio (downside)")."""
    by_scn = {}
    for t in tables:
        by_scn.setdefault(t["sheet"], []).append(t)
    scns = list(by_scn)
    out = []
    for i, t0 in enumerate(by_scn[scns[0]]):
        group = [by_scn[s][i] for s in scns if i < len(by_scn[s])]
        if len(group) < 2 or any(g["columns"] != t0["columns"] for g in group):
            out.extend(group)
            continue
        rows = []
        for j, r in enumerate(t0["rows"]):
            for g in group:
                if j < len(g["rows"]):
                    rr = dict(g["rows"][j])
                    rr["label"] = f"{rr['label']} ({_scenario_tag(g['sheet'])})"
                    rows.append(rr)
        merged = dict(t0)
        merged["rows"] = rows
        out.append(merged)
    return out


def sections(tables: list, notes: Optional[dict] = None, charts: Optional[dict] = None) -> list:
    """Group the recorded tables by (sheet, section title), in the order they appear on screen. FCCR and
    covenant tests put every scenario on one slide.
    notes: "sheet | title" -> commentary bullets (or {"lines": [...], "per_row": [...]}).
    charts: section title -> chart picked on screen."""
    notes, charts = notes or {}, charts or {}
    out, by_key, scenarios = [], {}, []
    for t in tables:
        if t.get("slide") is False:
            continue
        sheet, title = t.get("sheet", ""), t.get("title", "") or "Results"
        scenario = sheet not in FIXED_SHEETS
        if scenario and sheet not in scenarios:
            scenarios.append(sheet)
        merge = scenario and title.startswith(MERGE_SCENARIOS)
        key = f"All scenarios | {title}" if merge else f"{sheet} | {title}"
        if key not in by_key:
            name = title + ("" if not scenario else " (all scenarios)" if merge else f" ({sheet})")
            sec = Section(key, name, _short_title(title), "" if merge or not scenario else sheet, [],
                          default=(not scenario or merge or sheet == scenarios[0]) and sheet != "Terms and sources")
            note = notes.get(f"{sheet} | {title}", [])
            if isinstance(note, dict):
                sec.commentary, sec.row_commentary = list(note.get("lines", [])), list(note.get("per_row", []))
            else:
                sec.commentary = list(note)
            sec.chart = charts.get(title)
            by_key[key] = sec
            out.append(sec)
        by_key[key].tables.append(t)
    for sec in out:
        if sec.key.startswith("All scenarios | "):
            sheets = list(dict.fromkeys(t["sheet"] for t in sec.tables))
            sec.subtitle = " vs. ".join(sheets)
            sec.tables = _stack(sec.tables)
    return out


def _short_title(title: str) -> str:
    """Slide titles stay on one line: drop the bracketed document reference."""
    t = re.sub(r"\s*\((from |permissions)[^)]*\)\s*$", "", title).strip()
    return t if len(t) <= 60 else t[:57].rstrip() + "…"


def _is_cards(t: dict) -> bool:
    return not t.get("first") and t.get("columns") == ["Value", "Note"]


_NUM = re.compile(r"^\(?(-?)\$?([\d,]*\.?\d+)\)?\s*(x|%|mm|bn|bp)?$")


def _number(text: str) -> Optional[float]:
    m = _NUM.match(str(text).strip().replace("−", "-"))
    if not m or not m.group(2):
        return None
    return float(m.group(1) + m.group(2).replace(",", ""))


# ---------------------------------------------------------------- blocks on a slide

@dataclass
class Block:
    kind: str              # "tiles" | "table" | "bullets" | "chart"
    data: dict


def _slide_table(t: dict) -> dict:
    """The table as it goes on a slide: columns marked slide-only-off are dropped; formulas under the names
    when asked for."""
    drop = set(t.get("slide_drop") or [])
    keep = [j for j, c in enumerate(t["columns"]) if c not in drop]
    rows = []
    for r in t["rows"]:
        rr = dict(r)
        rr["cells"] = [r["cells"][j] for j in keep if j < len(r["cells"])]
        if t.get("formulas") and r.get("formula"):
            rr["label"] = f"{r['label']}\n{r['formula']}"
        rows.append(rr)
    return {"first": t.get("first", ""), "columns": [t["columns"][j] for j in keep], "rows": rows,
            "per_slide": t.get("rows_per_slide")}


def blocks_for(sec: Section, detail: str) -> list:
    out = []
    if detail == FULL and sec.chart and sec.chart.get("series"):
        out.append(Block("chart", sec.chart))
    for t in sec.tables:
        if not t.get("rows"):
            continue
        if detail == HEADINGS:
            out.append(Block("bullets", {"items": _heading_lines(t)}))
        elif _is_cards(t):
            out.append(Block("tiles", {"tiles": [(r["label"], r["cells"][0]["text"],
                                                   r["cells"][1]["text"] if len(r["cells"]) > 1 else "")
                                                  for r in t["rows"]]}))
        else:
            if "z-score" in sec.title.lower() and not sec.chart:
                chart = _chart_data(t)
                if chart:
                    out.append(Block("chart", chart))
            out.append(Block("table", _slide_table(t)))
    if detail == HEADINGS:              # one list for the section
        items = [i for b in out for i in b.data["items"]]
        out = [Block("bullets", {"items": items})] if items else []
    return out


def _heading_lines(t: dict) -> list:
    """Each row's name with its main number: the LTM column if there is one, else the first column.
    Long text (e.g. what a covenant term means) is left out: only the name is kept."""
    cols, cards = t.get("columns", []), _is_cards(t)
    j = cols.index("LTM") if "LTM" in cols else 0
    lines = []
    for r in t["rows"]:
        cells = r.get("cells", [])
        v = (cells[j].get("text") or "") if j < len(cells) else ""
        if cards and v:
            lines.append((r["label"], v))
        elif v and len(v) <= 24:
            lines.append((r["label"], f"{v} ({cols[j]})" if cols else v))
        else:
            lines.append((r["label"], ""))
    return lines


def line_series(t: dict) -> list:
    """(row name, values) for every row of a year table that has at least two numbers."""
    out = []
    for r in t.get("rows", []):
        vals = [_number(c.get("text", "")) for c in r.get("cells", [])]
        if sum(v is not None for v in vals) >= 2:
            out.append((r["label"], vals))
    return out


def _chart_data(t: dict) -> Optional[dict]:
    cats = t.get("columns", [])
    series = []
    for r in t["rows"]:
        vals = [_number(c["text"]) for c in r["cells"]]
        if sum(v is not None for v in vals) >= 2:
            series.append((r["label"], vals))
    return {"categories": cats, "series": series} if series and len(cats) >= 3 else None


# ---------------------------------------------------------------- drawing

def _font(run, style: Style, size: float, colour: str, bold: bool = False, italic: bool = False):
    run.font.name = style.font
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = RGBColor.from_string(colour)


def _textbox(slide, box, text, style: Style, size, colour, bold=False, align=PP_ALIGN.LEFT,
             anchor=MSO_ANCHOR.TOP, name=None):
    x, y, w, h = box
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    for side in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, side, 0)
    lines = text if isinstance(text, list) else [text]
    for k, line in enumerate(lines):
        p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
        p.alignment = align
        r = p.add_run()
        r.text = line
        _font(r, style, size, colour, bold)
    return tb


def _bullet(p, colour: str):
    pPr = p._p.get_or_add_pPr()
    pPr.set("marL", str(Inches(0.22)))
    pPr.set("indent", str(-Inches(0.22)))
    for tag in ("a:buClr", "a:buChar", "a:buNone"):
        for old in pPr.findall(qn(tag)):
            pPr.remove(old)
    clr = pPr.makeelement(qn("a:buClr"), {})
    srgb = clr.makeelement(qn("a:srgbClr"), {"val": colour})
    clr.append(srgb)
    pPr.append(clr)
    pPr.append(pPr.makeelement(qn("a:buChar"), {"char": "•"}))


def _frame(slide, style: Style):
    for item in style.frame:
        if item[0] == "picture":
            _, blob, (x, y, w, h) = item
            slide.shapes.add_picture(io.BytesIO(blob), Inches(x), Inches(y), Inches(w), Inches(h))
        else:
            el = copy.deepcopy(item[1])
            for c in el.iter(qn("p:cNvPr")):
                c.set("id", str(slide.shapes._next_shape_id))
            slide.shapes._spTree.append(el)


def _new_slide(prs, style: Style, layout, title: str, subtitle: str, page: int):
    slide = prs.slides.add_slide(layout)
    for ph in list(slide.placeholders):
        ph._element.getparent().remove(ph._element)
    _frame(slide, style)
    x, y, w, h = style.title_box
    _textbox(slide, (x, y, max(w, style.width - 1.2), h), title, style, style.title_size, style.accent, bold=True,
             anchor=MSO_ANCHOR.BOTTOM, name="Title")
    if subtitle:
        _textbox(slide, (style.left, style.subtitle_y, style.width, 0.3), subtitle, style, style.subtitle_size,
                 style.muted, name="Subtitle")
    fx, fy, fw, fh = style.footer_box
    _textbox(slide, (fx, fy, fw, fh), SOURCE_TEXT, style, style.footer_size, style.muted, name="Source")
    if style.page_box:
        _textbox(slide, style.page_box, str(page), style, style.footer_size, style.muted, align=PP_ALIGN.RIGHT,
                 name="Page number")
    return slide


CHAR_EM = 0.53          # average character width (Calibri-like), as a share of the font size


def _char_in(size: float) -> float:
    return size * CHAR_EM / 72


def _row_lines(texts: list, widths: list, size: float) -> int:
    """How many lines the tallest cell of a row needs, wrapping at word boundaries."""
    best = 1
    for t, w in zip(texts, widths):
        per_line = max(1, int((w - 0.14) / _char_in(size)))
        lines = 0
        for para in str(t).splitlines() or [""]:
            n, cur = 1, 0
            for word in para.split():
                add = len(word) + (1 if cur else 0)
                if cur + add > per_line and cur:
                    n, cur = n + 1, len(word)
                else:
                    cur += add
            lines += n
        best = max(best, lines)
    return best


def _cell_text(c: dict, long_ok: bool) -> str:
    t = c.get("text", "") or ""
    under = c.get("under", "") or ""
    if under and long_ok:
        under = under if len(under) <= 220 else under[:217].rstrip() + "…"
        return t + "\n" + under if t else under
    return t


_WIDE = set("mwMW%@")
_NARROW = set("ilI.,:;!|'()[] ")


def _text_in(text: str, size: float) -> float:
    """Width of one line of text in inches (Calibri-like: m and % are wide, i and . are narrow)."""
    em = sum(0.86 if ch in _WIDE else 0.27 if ch in _NARROW else 0.53 for ch in str(text))
    return em * size / 72 * 1.05          # a little extra for bold totals


def _widths(style: Style, texts: list, header: list, size: float):
    """Column widths: number columns get what their longest value (or header word) needs, so figures never
    break; the name column and any text columns share the rest. None if the table cannot fit at this size."""
    n, cw = len(header), _char_in(size)
    longest = [max(len(header[j].split()[-1]) if header[j].split() else 0,
                   *(max((len(x) for x in str(t[j]).splitlines()), default=0) for t in texts)) for j in range(n)]
    words = [max([len(w) for w in header[j].split()] + [0]) for j in range(n)]
    text_col = [j > 0 and longest[j] > 40 for j in range(n)]
    need = [max([_text_in(w, size) for w in header[j].split()] +
                [_text_in(x, size) for t in texts for x in str(t[j]).splitlines()] + [0]) + 0.18
            if j > 0 and not text_col[j] else max(longest[j], words[j]) * cw + 0.18 for j in range(n)]
    fixed = sum(need[j] for j in range(1, n) if not text_col[j])
    flex = [0] + [j for j in range(1, n) if text_col[j]]
    room = style.width - fixed
    first_min = min(need[0], 1.6)
    if room < first_min + 1.8 * (len(flex) - 1):
        return None
    w = list(need)
    if len(flex) == 1:
        w[0] = room
    else:
        w[0] = min(need[0], max(first_min, room * 0.3))
        rest = room - w[0]
        tot = sum(longest[j] for j in flex[1:])
        for j in flex[1:]:
            w[j] = rest * longest[j] / tot
    if w[0] > need[0] + 0.3 and len(flex) == 1:          # spare room: spread it over the number columns
        spare = w[0] - (need[0] + 0.3)
        w[0] -= spare
        for j in range(1, n):
            w[j] += spare / (n - 1)
    return w


def _table_layout(style: Style, b: Block, force: Optional[float] = None):
    """Font size, column widths, cell texts, row heights and header height. force: use this font size
    (to fit a section on one slide)."""
    cols, rows = b.data["columns"], b.data["rows"]
    text_heavy = any(len(_cell_text(c, True)) > 40 for r in rows for c in r["cells"])
    texts = [[r["label"]] + [_cell_text(c, text_heavy) for c in r["cells"]] for r in rows]
    header = [b.data.get("first", "")] + list(cols)
    few = len(rows) <= 6 and not text_heavy
    start = max(style.table_size, min(style.body_size, 13.0)) if few else style.table_size
    size, widths = (force or start), None
    while size >= 7.5:
        widths = _widths(style, texts, header, size)
        if widths:
            break
        if force:
            return None                       # numbers would break at this size
        size -= 0.5
    if widths is None:
        size = max(size, 7.5)
        widths = [style.width / len(header)] * len(header)
    line_h = size * 1.25 / 72
    pad = (0.18 if few else 0.1) if not force else (0.1 if few else 0.06)
    heights = [_row_lines(t, widths, size) * line_h + pad for t in texts]
    head_h = _row_lines(header, widths, size) * line_h + (0.16 if not force else 0.1)
    return size, widths, texts, heights, head_h


def _draw_table(slide, style: Style, top: float, b: Block, rows_idx: list, palette: dict):
    size, widths, texts, heights, head_h = b.data["_layout"]
    cols = b.data["columns"]
    n_rows = len(rows_idx) + 1
    shape = slide.shapes.add_table(n_rows, len(cols) + 1, Inches(style.left), Inches(top), Inches(style.width),
                                   Inches(head_h + sum(heights[i] for i in rows_idx)))
    shape.name = "Results table"
    tbl = shape.table
    tbl.first_row = True
    tbl.horz_banding = False
    for j, w in enumerate(widths):
        tbl.columns[j].width = Inches(w)
    header = [b.data.get("first", "")] + list(cols)
    head_fill = getattr(style, "accent_table", style.accent)
    band = getattr(style, "panel_table", style.panel)

    def put(cell, text, colour, bold=False, fill=None, align=PP_ALIGN.LEFT, sz=size):
        cell.margin_left = cell.margin_right = Inches(0.06)
        cell.margin_top = cell.margin_bottom = Inches(0.03)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = cell.text_frame
        tf.word_wrap = True
        parts = str(text).split("\n")
        for k, part in enumerate(parts):
            p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
            p.alignment = align
            r = p.add_run()
            r.text = part
            small = k > 0
            _font(r, style, sz - 1.5 if small else sz, style.muted if small else colour, bold and not small,
                  italic=small)
        if fill:
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor.from_string(fill)
        else:
            cell.fill.background()

    for j, h in enumerate(header):
        put(tbl.cell(0, j), h, style.header_text, bold=True, fill=head_fill,
            align=PP_ALIGN.LEFT if j == 0 else PP_ALIGN.CENTER)
    tbl.rows[0].height = Inches(head_h)
    for k, i in enumerate(rows_idx, 1):
        r = b.data["rows"][i]
        stripe = band if k % 2 == 0 else None
        total = "total" in (r.get("cls") or "")
        put(tbl.cell(k, 0), texts[i][0], style.text, bold=total, fill=stripe)
        for j, c in enumerate(r["cells"], 1):
            bg, fg = palette.get(c.get("color") or "", (None, None))
            put(tbl.cell(k, j), texts[i][j], (fg or style.text).lstrip("#"), bold=total,
                fill=(bg.lstrip("#") if bg else stripe),
                align=PP_ALIGN.LEFT if len(texts[i][j]) > 40 else PP_ALIGN.CENTER)
        tbl.rows[k].height = Inches(heights[i])


def _draw_tiles(slide, style: Style, top: float, tiles: list) -> float:
    n = len(tiles)
    gap = 0.2
    w = (style.width - gap * (n - 1)) / n
    h = 1.15
    for k, (label, value, note) in enumerate(tiles):
        x = style.left + k * (w + gap)
        box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(top), Inches(w), Inches(h))
        box.name = f"Stat tile {k + 1}"
        box.fill.solid()
        box.fill.fore_color.rgb = RGBColor.from_string(style.panel)
        box.line.fill.background()
        box.shadow.inherit = False
        tf = box.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        for side in ("margin_left", "margin_right"):
            setattr(tf, side, Inches(0.1))
        big = min(24.0, (w - 0.25) / max(1, len(value)) / CHAR_EM * 72 / 1.05)
        lines = [(value, max(12.0, math.floor(big)), style.accent, True), (label, 11, style.text, True)]
        if note:
            lines.append((note if len(note) <= 90 else note[:87].rstrip() + "…", 9, style.muted, False))
        for j, (t, sz, col, bold) in enumerate(lines):
            p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
            p.alignment = PP_ALIGN.CENTER
            r = p.add_run()
            r.text = t
            _font(r, style, sz, col, bold)
    return h


def _draw_bullets(slide, style: Style, top: float, items: list, height: float):
    tb = slide.shapes.add_textbox(Inches(style.left), Inches(top), Inches(style.width), Inches(height))
    tb.name = "Main points"
    tf = tb.text_frame
    tf.word_wrap = True
    for side in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, side, 0)
    for k, (label, value) in enumerate(items):
        p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
        _bullet(p, style.accent)
        p.space_after = Pt(6)
        r = p.add_run()
        r.text = label + (": " if value else "")
        _font(r, style, style.body_size, style.text, bold=bool(value))
        if value:
            r2 = p.add_run()
            r2.text = value
            _font(r2, style, style.body_size, style.text)


def _draw_chart(slide, style: Style, top: float, data: dict, height: float):
    cd = CategoryChartData()
    cd.categories = data["categories"]
    for name, vals in data["series"]:
        cd.add_series(name, vals)
    gf = slide.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, Inches(style.left), Inches(top), Inches(style.width),
                                Inches(height), cd)
    gf.name = "Trend chart"
    ch = gf.chart
    ch.has_legend = len(data["series"]) > 1
    if ch.has_legend:
        ch.legend.position = XL_LEGEND_POSITION.TOP
        ch.legend.include_in_layout = False
        ch.legend.font.size = Pt(10)
        ch.legend.font.color.rgb = RGBColor.from_string(style.muted)
    colours = [style.accent, style.muted, style.text, "BF9000"]
    for k, s in enumerate(ch.series):
        s.format.line.color.rgb = RGBColor.from_string(colours[k % len(colours)])
        s.format.line.width = Pt(2.25)
        s.smooth = False
        s.marker.format.fill.solid()
        s.marker.format.fill.fore_color.rgb = RGBColor.from_string(colours[k % len(colours)])
        s.marker.format.line.color.rgb = RGBColor.from_string(colours[k % len(colours)])
    for ax in (ch.category_axis, ch.value_axis):
        ax.tick_labels.font.size = Pt(10)
        ax.tick_labels.font.color.rgb = RGBColor.from_string(style.muted)
        ax.format.line.color.rgb = RGBColor.from_string("D9D9D9")
    ch.value_axis.has_major_gridlines = True
    ch.value_axis.major_gridlines.format.line.color.rgb = RGBColor.from_string("E7E6E6")
    ch.category_axis.has_major_gridlines = False


# ---------------------------------------------------------------- the deck

@dataclass
class SlideRequest:
    section: Optional[Section]          # None = title slide
    detail: str = FULL
    commentary: bool = True             # add the section's commentary bullets


SIDE_SHARE = 0.64          # with commentary, the table or chart takes this share of the width
SIDE_GAP = 0.3
RECOMMENDATION = ("Recommendation: BUY / HOLD / SELL   ·   Outlook: Improving / Stable / Deteriorating   ·   "
                  "Weighting: Underweight / Market weight / Overweight")


def _wrapped_lines(text: str, width: float, size: float) -> int:
    per_line = max(1, int(width / _char_in(size)))
    n, cur = 1, 0
    for word in str(text).split():
        add = len(word) + (1 if cur else 0)
        if cur + add > per_line and cur:
            n, cur = n + 1, len(word)
        else:
            cur += add
    return n


def _commentary_fit(lines: list, width: float, height: float, start: float) -> tuple:
    """(font size, height needed) for the commentary bullets in a box; the font steps down until it fits."""
    size = start
    while True:
        line_h = size * 1.2 / 72
        need = 0.42 + sum(_wrapped_lines(t, width - 0.5, size) * line_h + size * 0.5 / 72 for t in lines)
        if need <= height or size <= 9.0:
            return size, need
        size -= 0.5


def _draw_commentary(slide, style: Style, box: tuple, lines: list, size: float):
    x, y, w, h = box
    panel = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    panel.name = "Commentary panel"
    panel.fill.solid()
    panel.fill.fore_color.rgb = RGBColor.from_string(style.panel)
    panel.line.fill.background()
    panel.shadow.inherit = False
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(0.06), Inches(h))
    bar.name = "Commentary bar"
    bar.fill.solid()
    bar.fill.fore_color.rgb = RGBColor.from_string(style.accent)
    bar.line.fill.background()
    bar.shadow.inherit = False
    tb = slide.shapes.add_textbox(Inches(x + 0.2), Inches(y + 0.12), Inches(w - 0.32), Inches(h - 0.2))
    tb.name = "Commentary"
    tf = tb.text_frame
    tf.word_wrap = True
    for side in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, side, 0)
    p = tf.paragraphs[0]
    r = p.add_run()
    r.text = "Commentary"
    _font(r, style, size + 1.5, style.accent, bold=True)
    p.space_after = Pt(4)
    for t in lines:
        p = tf.add_paragraph()
        _bullet(p, style.accent)
        p.space_after = Pt(size * 0.5)
        r = p.add_run()
        r.text = t
        _font(r, style, size, style.text)


def _narrow(style: Style) -> Style:
    out = copy.copy(style)
    out.width = round(style.width * SIDE_SHARE, 3)
    return out


def _layout(prs, style: Style):
    return next((l for l in prs.slide_layouts if l.name == style.layout_name), prs.slide_layouts[0])


def _clear(prs):
    ids = prs.slides._sldIdLst
    for sid in list(ids):
        prs.part.drop_rel(sid.rId)
        ids.remove(sid)


def _title_slide(prs, style: Style, layout, company: str, bond: str, when: str):
    slide = prs.slides.add_slide(layout)
    for ph in list(slide.placeholders):
        ph._element.getparent().remove(ph._element)
    _frame(slide, style)
    _textbox(slide, (style.left, 0.28 * style.slide_h, style.width - 1.5, 0.9), company, style,
             max(40.0, style.title_size * 1.6), style.accent, bold=True, anchor=MSO_ANCHOR.BOTTOM, name="Company")
    _textbox(slide, (style.left, 0.28 * style.slide_h + 1.0, style.width - 1.5, 0.9), bond, style,
             min(22.0, style.title_size * 0.8), style.text, name="Bond")
    _textbox(slide, (style.left, 0.68 * style.slide_h, style.width - 1.5, 0.3), when, style,
             style.subtitle_size, style.muted, name="Date")
    _textbox(slide, (style.left, 0.68 * style.slide_h + 0.45, style.width - 0.5, 0.3), RECOMMENDATION, style,
             max(11.0, style.subtitle_size - 2), style.text, name="Recommendation")


def build_deck(template: bytes, style: Style, requests: list, palette: dict, company: str, bond: str,
               when: str) -> bytes:
    """One .pptx: the requested slides, in order, in the template's format."""
    prs = Presentation(io.BytesIO(template))
    _clear(prs)
    layout = _layout(prs, style)
    page = 0
    for req in requests:
        page += 1
        if req.section is None:
            _title_slide(prs, style, layout, company, bond, when)
            continue
        page = _section_slides(prs, style, layout, req.section, req.detail, palette, page, req.commentary)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def _fits_side(narrow: Style, blocks: list) -> bool:
    """Commentary goes beside the content unless that would squeeze a wide or wordy table too much."""
    for b in blocks:
        if b.kind == "table":
            size, widths, *_ = _table_layout(narrow, b)
            if size < 9.0 or len(b.data["columns"]) > 7:
                return False
        if b.kind == "tiles" and len(b.data["tiles"]) > 4:
            return False
        if b.kind == "chart":
            return False
    return True


def _bullet_h(style: Style) -> float:
    return style.body_size * 1.25 / 72 + 0.09


def _fit_plan(cs: Style, blocks: list, area: float, gap: float):
    """(chart height, table layouts) that put the whole section on one slide, shrinking tables down to 8pt
    and the chart down to 1.7in if needed; None if it cannot fit."""
    if any(b.kind == "table" and b.data.get("per_slide") for b in blocks):
        return None
    fixed = 0.0
    for b in blocks:
        if b.kind == "tiles":
            n = math.ceil(len(b.data["tiles"]) / 4)
            fixed += n * (1.15 + gap)
        elif b.kind == "bullets":
            fixed += len(b.data["items"]) * _bullet_h(cs) + gap
    n_chart = sum(b.kind == "chart" for b in blocks)
    tables = [b for b in blocks if b.kind == "table"]
    normal = [_table_layout(cs, b) for b in tables]

    def total(lays, ch):
        if any(l is None for l in lays):
            return 10 ** 6
        return fixed + n_chart * (ch + 0.15) + sum(l[4] + sum(l[3]) + gap for l in lays) - gap

    for ch in ((2.4, 2.0, 1.7) if n_chart else (0.0,)):
        if total(normal, ch) <= area:
            return ch, normal
        s = (min(l[0] for l in normal) - 0.5) if normal else 0
        s = math.floor(s * 2) / 2
        while normal and s >= 8.0:
            lays = [_table_layout(cs, b, force=s) for b in tables]
            if total(lays, ch) <= area:
                return ch, lays
            s -= 0.5
    return None


def _section_slides(prs, style: Style, layout, sec: Section, detail: str, palette: dict, page: int,
                    with_commentary: bool = True) -> int:
    """Draw one section. It stays on one slide when it can (tables shrink down to 8pt); otherwise long
    sections continue on more slides. Commentary goes beside the content when it fits there, otherwise in
    a panel underneath (or on a slide of its own). Returns the last page number used."""
    blocks = blocks_for(sec, detail)
    top, bottom, gap = style.content_top, style.content_bottom, 0.3
    frame = style
    lines = list(sec.commentary) if with_commentary else []
    per_row = list(sec.row_commentary) if with_commentary and detail == FULL else []
    side = bool(lines or per_row) and detail == FULL and bool(blocks) and \
        (bool(per_row) or _fits_side(_narrow(style), blocks))
    cs = _narrow(style) if side else style
    side_x = frame.left + cs.width + SIDE_GAP
    side_w = frame.width - cs.width - SIDE_GAP
    slide = _new_slide(prs, frame, layout, sec.title, sec.subtitle, page)
    first_slide = slide
    y = top

    def next_slide():
        nonlocal slide, y, page
        page += 1
        slide = _new_slide(prs, frame, layout, sec.title + " (continued)", sec.subtitle, page)
        y = top

    def side_panel(on, bullets):
        size, need = _commentary_fit(bullets, side_w, bottom - top, 12.0)
        _draw_commentary(on, frame, (side_x, top, side_w, min(bottom - top, max(need + 0.15, 2.0))), bullets, size)

    def add_commentary():
        nonlocal slide, y, page
        if not lines:
            return
        if side:
            side_panel(first_slide, lines)
            return
        size, need = _commentary_fit(lines, frame.width, bottom - top, c_size or 12.0)
        if bottom - y < need - 0.01 and y > top:              # no room left: a slide of its own, in larger type
            page += 1
            slide = _new_slide(prs, frame, layout, sec.title + ": commentary", sec.subtitle, page)
            y = top
            size, need = _commentary_fit(lines, frame.width, bottom - y, 16.0)
        else:
            size, need = _commentary_fit(lines, frame.width, bottom - y, c_size or 12.0)
        _draw_commentary(slide, frame, (frame.left, y, frame.width, min(need + 0.1, bottom - y)), lines, size)

    if not blocks:
        _textbox(slide, (style.left, y, style.width, 0.4), "Nothing to show for this section.", style,
                 style.body_size, style.muted)
        y += 0.6
        add_commentary()
        return page

    # one slide if it can be done
    plan, c_size = None, None
    if detail == FULL:
        if lines and not side:                         # leave room underneath for the commentary
            for c_size in (11.0, 10.5, 10.0, 9.5, 9.0):
                _, need = _commentary_fit(lines, frame.width, 99.0, c_size)
                plan = _fit_plan(cs, blocks, bottom - top - need - gap, gap)
                if plan:
                    break
        else:
            plan = _fit_plan(cs, blocks, bottom - top, gap)
    if plan:
        chart_h, lays = plan
        lays = iter(lays)
        for b in blocks:
            if b.kind == "tiles":
                for i in range(0, len(b.data["tiles"]), 4):
                    y += _draw_tiles(slide, cs, y, b.data["tiles"][i:i + 4]) + gap
            elif b.kind == "chart":
                _draw_chart(slide, cs, y, b.data, chart_h)
                y += chart_h + 0.15
            elif b.kind == "bullets":
                h = len(b.data["items"]) * _bullet_h(cs)
                _draw_bullets(slide, cs, y, b.data["items"], h)
                y += h + gap
            elif b.kind == "table":
                b.data["_layout"] = next(lays)
                _draw_table(slide, cs, y, b, list(range(len(b.data["rows"]))), palette)
                y += b.data["_layout"][4] + sum(b.data["_layout"][3]) + gap
        add_commentary()
        return page

    for b in blocks:
        if b.kind == "tiles":
            for i in range(0, len(b.data["tiles"]), 4):
                if y + 1.15 > bottom and y > top:
                    next_slide()
                y += _draw_tiles(slide, cs, y, b.data["tiles"][i:i + 4]) + gap
        elif b.kind == "chart":
            h = min(2.4, bottom - y - 1.0)
            if h < 1.6:
                next_slide()
                h = 2.4
            _draw_chart(slide, cs, y, b.data, h)
            y += h + 0.15
        elif b.kind == "bullets":
            per = max(1, int((bottom - y) / _bullet_h(cs)))
            items = b.data["items"]
            while items:
                if per < 3 and y > top:
                    next_slide()
                    per = max(1, int((bottom - y) / _bullet_h(cs)))
                chunk, items = items[:per], items[per:]
                h = len(chunk) * _bullet_h(cs)
                _draw_bullets(slide, cs, y, chunk, h)
                y += h + gap
                if items:
                    next_slide()
                    per = max(1, int((bottom - y) / _bullet_h(cs)))
        elif b.kind == "table":
            b.data["_layout"] = _table_layout(cs, b)
            heights, head_h = b.data["_layout"][3], b.data["_layout"][4]
            cap = b.data.get("per_slide") or 10 ** 6
            todo = list(range(len(b.data["rows"])))
            while todo:
                room = bottom - y - head_h
                chunk, used = [], 0.0
                for i in todo:
                    if len(chunk) >= cap:
                        break
                    if used + heights[i] > room and (chunk or y > top):
                        break
                    chunk.append(i)
                    used += heights[i]
                if not chunk:
                    next_slide()
                    continue
                _draw_table(slide, cs, y, b, chunk, palette)
                if per_row:
                    side_panel(slide, [per_row[i] for i in chunk if i < len(per_row) and per_row[i]])
                y += head_h + used + gap
                todo = todo[len(chunk):]
                if todo:
                    next_slide()
    if not per_row:
        add_commentary()
    return page
