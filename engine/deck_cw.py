"""The Credit Wizard slides in CREDIT's two formats (Milestone 11, choice A: only the Credit Wizard slides).

Every slide is made from the format's own slides, never drawn from scratch:
  - the frame (title, logo, rules, page number, "VT Confidential") is a copy of one of the format's content slides;
  - each part placed on it is a copy of a part of the format: its table (header row, banded rows and total row are
    copies of the format's own rows), its side panel or "Key Takeaways" boxes, its number tiles, its chart, its
    section bars;
  - text goes in with each box's own paragraph look (bold lead-ins, bullets), and only the size steps down when the
    text would not fit.
Format 1 is first spread to the full slide width (deck_formats.widen).

The results come in as the export's sections (engine/slides.py: sections, blocks_for), the same ones the Results
tab draws, so the slides hold exactly the app's numbers. The Revenue and Cost builds become sections here too
(segment_sections).
"""

from __future__ import annotations

import copy
import io
import math
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from lxml import etree
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from . import deck_formats as F
from . import slides as old

A = F.A
EMU = F.EMU
GEORGIA = 1.12          # tables: Georgia figures are wider than the widths old.* measure in
TEXT_K = 1.08           # running text in Georgia
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


# ------------------------------------------------------------------------------------------------ the kits

@dataclass(frozen=True)
class Kit:
    """Where each part of a format comes from: (slide number, shape id) in the format file."""
    fmt: str
    frame: int                       # the content slide copied for every Credit Wizard slide
    title: int                       # its title
    page: Optional[int]              # its page number (None: the format has none on these slides)
    keep: tuple                      # its fixed parts (logo, rules, "VT Confidential")
    table: tuple                     # (slide, shape) the table every table is made from
    rows: dict                       # "header" / "body" (a list, banded in turn) / "total": (slide, shape, row)
    top: float                       # where content starts under the title (inches)
    kicker: Optional[tuple] = None   # (slide, shape) a one-line subtitle under the title
    bar: Optional[tuple] = None      # (slide, box, text) a section bar over a table or chart
    side: dict = field(default_factory=dict)       # the commentary beside the content
    tile: dict = field(default_factory=dict)       # a number tile: "box", "label", "value", "note"
    tile_size: tuple = (1.51, 0.96)
    chart: Optional[tuple] = None    # (slide, chart shape, caption shape or None)
    below: Optional[tuple] = None    # (slide, shape) commentary under a wide table
    bullets: Optional[tuple] = None  # (slide, shape) a list of headings (the "Headings only" detail)
    title_slide: int = 1


KITS = {
    "1": Kit("1", frame=34, title=2, page=15, keep=(3, 4, 11), table=(16, 5),
             rows={"header": (16, 5, 0), "body": [(16, 5, 2), (16, 5, 3)], "total": (16, 5, 10)},
             top=1.05, kicker=(3, 5),            # the banner the format's own slides carry (Georgia)
             side={"slide": 34, "box": 7, "head": 8, "body": 9, "inset": (0.14, 0.51)},
             tile={"slide": 16, "box": 8, "label": 9, "value": 10, "note": 11},
             chart=(19, 50, 43), below=(34, 9), bullets=(15, 11)),
    "2": Kit("2", frame=19, title=2, page=None, keep=(3, 4, 16, 17, 18, 19, 20), table=(21, 10),
             rows={"header": (21, 10, 0), "body": [(21, 10, 1), (21, 10, 2)], "total": (18, 9, 1)},
             top=1.35, bar=(19, 5, 6),
             side={"slide": 19, "head_box": 7, "head": 8, "body": 11},
             tile={"slide": 18, "value": 11, "label": 12}, tile_size=(2.0, 1.0),
             chart=(13, 8, None), below=(19, 11), bullets=(19, 11)),
}

LEFT, RIGHT = F.NEW_SPAN                     # 0.45" to 12.88": both formats, Format 1 once widened
BOTTOM = 6.60                                # content stays above the footer
SIDE_SHARE = 0.64                            # the table or chart's share of the width when commentary is beside it
GAP = 0.25
MIN_TABLE_PT = 9.0
SIDE_HEAD = "Key Takeaways"


# one look across the deck: the format's own fonts and chart colours (Format 1's slide 34, where the kit's side panel
# and commentary come from, is set in EB Garamond, which most machines lack, so it shows as a sans serif)
BODY_FONT = {"1": "Georgia", "2": "Georgia"}
ODD_FONTS = {"1": ("EB Garamond", "Roboto"), "2": ()}
CHART_COLOURS = {"1": ("861F41", "E5751F", "A6A6A6"), "2": ("7B2841", "D97D3A", "7F7F7F")}   # maroon, orange, grey
SMALL_WORDS = {"a", "an", "and", "as", "at", "but", "by", "for", "from", "in", "into", "of", "on", "or", "per",
               "the", "to", "vs", "vs.", "with"}


def even_fonts(prs, fmt: str) -> int:
    """Every run in the format's odd fonts set in its body font, so the slides read as one deck. Returns how many."""
    odd = set(ODD_FONTS.get(fmt, ()))
    n = 0
    if not odd:
        return n
    for slide in prs.slides:
        for el in slide.shapes._spTree.iter():
            if el.tag in (A + "latin", A + "ea", A + "cs") and el.get("typeface") in odd:
                el.set("typeface", BODY_FONT[fmt])
                n += 1
    return n


def title_case(t: str) -> str:
    """'Liquidity vs. maturities' -> 'Liquidity vs. Maturities', as the formats' own titles are written. Words that
    already have a capital (S&P, FCCR, EBITDA) stay as they are; small words stay small unless they open the title or
    follow a colon or a bar."""
    out, start = [], True
    for w in t.split(" "):
        core = w.lstrip("(\"'\u201c")
        lead = w[:len(w) - len(core)]
        if core and core[0].isalpha() and (start or core.lower() not in SMALL_WORDS):
            core = "-".join(p if any(c.isupper() for c in p) or (k and p in SMALL_WORDS) else p[:1].upper() + p[1:]
                            for k, p in enumerate(core.split("-")))
        out.append(lead + core)
        start = w.endswith(":") or w in ("|", "\u2013", "-")
    return " ".join(out)


def stack_colours(fmt: str, kinds: list) -> list:
    """The debt maturity chart's colours from the format's own chart colours: our bond picked out in the accent."""
    from . import maturities as MT
    maroon, accent, grey = CHART_COLOURS[fmt]
    mix = lambda a, k: "".join(f"{round(int(a[i:i + 2], 16) * (1 - k) + 255 * k):02X}" for i in (0, 2, 4))  # noqa
    by = {MT.OUR_BOND: accent, MT.SECURED_BONDS: maroon, MT.TERM_LOANS: mix(maroon, 0.45),
          MT.UNSECURED_BONDS: grey, MT.OTHER_DEBT: mix(grey, 0.5), MT.REVOLVER_DRAWN: "595959",
          MT.REVOLVER_UNDRAWN: mix(grey, 0.75)}
    return [by.get(k, grey) for k in kinds]


# ------------------------------------------------------------------------------------------------ shape helpers

def _el(prs, slide_no: int, shape_id: int):
    return F.shape_by_id(prs.slides[slide_no - 1], shape_id)._element


def _next_id(slide) -> int:
    ids = [int(e.get("id")) for e in slide._element.iter(qn("p:cNvPr")) if (e.get("id") or "").isdigit()]
    return max(ids + [1]) + 1


def _xfrm(el):
    """The a:xfrm (shapes) or p:xfrm (tables, charts) of a shape element."""
    x = el.find(".//" + A + "xfrm")
    return x if x is not None else el.find(qn("p:xfrm"))


def _place(el, x: float, y: float, w: Optional[float] = None, h: Optional[float] = None) -> None:
    xf = _xfrm(el)
    off, ext = xf.find(A + "off"), xf.find(A + "ext")
    off.set("x", str(int(x * EMU)))
    off.set("y", str(int(y * EMU)))
    if w is not None:
        ext.set("cx", str(int(w * EMU)))
    if h is not None:
        ext.set("cy", str(int(h * EMU)))


def _box(el) -> tuple:
    xf = _xfrm(el)
    off, ext = xf.find(A + "off"), xf.find(A + "ext")
    return tuple(int(v) / EMU for v in (off.get("x"), off.get("y"), ext.get("cx"), ext.get("cy")))


def _add(slide, el):
    """A copy of a shape element on the slide (a fresh shape id). Returns the python-pptx shape."""
    new = copy.deepcopy(el)
    for c in new.iter(qn("p:cNvPr")):
        c.set("id", str(_next_id(slide)))
    slide.shapes._spTree.append(new)
    return slide.shapes[-1]


def _add_chart(prs, slide, src_slide, el):
    """A copy of a chart (its own chart part) on the slide."""
    new = _add(slide, el)
    c = new._element.find(".//{http://schemas.openxmlformats.org/drawingml/2006/chart}chart")
    rid = c.get(R_NS + "id")
    part = src_slide.part.related_part(rid)
    c.set(R_NS + "id", slide.part.relate_to(F._clone_part(prs.part.package, part), RT.CHART))
    return new


def _sizes(el, pt: float) -> None:
    """Every run (and end-of-paragraph mark) of a shape or table at one font size."""
    for tag in ("rPr", "endParaRPr", "defRPr"):
        for r in el.iter(A + tag):
            r.set("sz", str(int(round(pt * 100))))


def _scale_sizes(el, k: float, low: float = 8.0) -> None:
    for tag in ("rPr", "endParaRPr"):
        for r in el.iter(A + tag):
            if r.get("sz"):
                r.set("sz", str(int(round(max(low * 100, int(r.get("sz")) * k)))))


def _run_size(sh, default: float = 12.0) -> float:
    for r in sh._element.iter(A + "rPr"):
        if r.get("sz"):
            return int(r.get("sz")) / 100
    return default


def _colour_runs(el, rgb: str) -> None:
    for r in list(el.iter(A + "rPr")) + list(el.iter(A + "endParaRPr")):
        for old_fill in r.findall(A + "solidFill"):
            r.remove(old_fill)
        fill = etree.Element(A + "solidFill")
        etree.SubElement(fill, A + "srgbClr").set("val", rgb)
        ln = r.find(A + "ln")
        (ln.addnext(fill) if ln is not None else r.insert(0, fill))


def _lead_runs(line: str) -> list:
    """'Lead: the rest' -> a bold lead-in and plain text, as the formats write their takeaways. Text marked
    '**bold**' keeps exactly that bold instead."""
    if "**" in line:
        parts = line.strip().split("**")
        return [F.Run(p, i % 2 == 1) for i, p in enumerate(parts) if p]
    m = re.match(r"^([^:]{2,55}?):\s+(.*)$", line.strip(), re.S)
    if m and not re.search(r"\d{3,}", m.group(1)):
        return [F.Run(m.group(1) + ": ", True), F.Run(m.group(2), False)]
    return [F.Run(line.strip(), False)]


def _lines_needed(text: str, width: float, pt: float) -> int:
    return sum(old._wrapped_lines(p, width / TEXT_K, pt) for p in str(text).split("\n") or [""])


def _text_height(paras: list, width: float, pt: float, space: float = 0.5) -> float:
    """Inches a list of paragraph texts needs at pt (each paragraph followed by space x the line height)."""
    line = pt * 1.2 / 72
    return sum(_lines_needed(t, width, pt) * line + space * line for t in paras)


def _fit_pt(paras: list, width: float, height: float, start: float, low: float = 9.0, space: float = 0.5) -> float:
    pt = start
    while pt > low and _text_height(paras, width, pt, space) > height:
        pt -= 0.5
    return pt


def _write(sh, paras: list, pt: Optional[float] = None, style: int = 0) -> None:
    """Lines into a text shape in its own look: 'Lead: rest' lines get the bold lead-in."""
    styles = F.text_styles(sh)
    F.write_text(sh, [F.Para(_lead_runs(t) if isinstance(t, str) else t, style) for t in paras], styles)
    if pt:
        _sizes(sh._element.find(".//" + A + "txBody") if sh._element.find(".//" + A + "txBody") is not None
               else sh._element, pt)


def _plain(sh, text: str) -> None:
    """One line of text in a shape's own look (no lead-in)."""
    F.write_text(sh, [F.Para([F.Run(text)], 0)])


# ------------------------------------------------------------------------------------------------ tables

def _row_kit(prs, kit: Kit) -> dict:
    out = {}
    for k, v in kit.rows.items():
        refs = v if isinstance(v, list) else [v]
        trs = []
        for no, sid, r in refs:
            tbl = F.shape_by_id(prs.slides[no - 1], sid).table._tbl
            trs.append(copy.deepcopy(tbl.findall(A + "tr")[r]))
        out[k] = trs if isinstance(v, list) else trs[0]
    return out


def _kit_pt(tr) -> float:
    for r in tr.iter(A + "rPr"):
        if r.get("sz"):
            return int(r.get("sz")) / 100
    return 11.0


def _make_tr(kit_tr, cells: list, height: float):
    tr = copy.deepcopy(kit_tr)
    tcs = tr.findall(A + "tc")
    first, rest = tcs[0], tcs[1] if len(tcs) > 1 else tcs[0]
    for el in list(tr):                       # the cells, and the row's id (the order must be cells first)
        tr.remove(el)
    for j, text in enumerate(cells):
        tc = copy.deepcopy(first if j == 0 else rest)
        for att in ("gridSpan", "hMerge", "vMerge", "rowSpan"):
            tc.attrib.pop(att, None)
        tr.append(tc)
        body = tc.find(A + "txBody")
        F.write_text(body, F.paras_from_text(text.replace("**", "")) if text else [F.Para([F.Run("")], 0)],
                     F.text_styles(body))
    tr.set("h", str(int(height * EMU)))
    return tr


def table_layout(block: old.Block, width: float, start_pt: float, force: Optional[float] = None):
    """(font size, column widths, row heights, header height) for a table in a width (inches), measured for
    Georgia; None when the numbers cannot fit at force."""
    st = old.Style(width=width / GEORGIA, table_size=start_pt, body_size=start_pt)
    got = old._table_layout(st, block, force)
    if got is None:
        return None
    size, widths, texts, heights, head_h = got
    return size, [w * GEORGIA for w in widths], texts, heights, head_h


def put_table(prs, slide, kit: Kit, rows_kit: dict, block: old.Block, rows_idx: list, x: float, y: float,
              width: float, lay, palette: dict):
    """The table (the given rows) at (x, y), made from the format's table and rows. Returns its height."""
    size, widths, texts, heights, head_h = lay
    gf = _add(slide, _el(prs, *kit.table))
    tbl = gf._element.find(".//" + A + "tbl")
    for tr in tbl.findall(A + "tr"):
        tbl.remove(tr)
    grid = tbl.find(A + "tblGrid")
    for gc in grid.findall(A + "gridCol"):
        grid.remove(gc)
    for w in widths:
        etree.SubElement(grid, A + "gridCol").set("w", str(int(w * EMU)))
    header = [block.data.get("first", "")] + list(block.data["columns"])
    tbl.append(_make_tr(rows_kit["header"], header, head_h))
    for k, i in enumerate(rows_idx):
        r = block.data["rows"][i]
        total = "total" in (r.get("cls") or "")
        kit_tr = rows_kit["total"] if total else rows_kit["body"][k % len(rows_kit["body"])]
        tr = _make_tr(kit_tr, texts[i], heights[i])
        tbl.append(tr)
        tcs = tr.findall(A + "tc")
        for j, c in enumerate(r["cells"], 1):
            if j >= len(tcs):
                break
            bg, fg = palette.get(c.get("color") or "", (None, None))
            if bg:
                _fill_cell(tcs[j], bg.lstrip("#"))
                _colour_runs(tcs[j], fg.lstrip("#"))
    # a column of words (not figures) reads from the left, its heading too. A table by year that mixes words and
    # figures ("nothing due" beside "$830mm") is centred throughout instead, so its years line up as one row
    wordy = [_wordy([texts[i][j] for i in rows_idx if j < len(texts[i])]) for j in range(len(header))]
    if (not block.data.get("left") and len(header) > 2 and all(PERIOD.match(str(c).strip()) for c in header[1:])
            and any(wordy[1:])):
        for tr in tbl.findall(A + "tr"):
            for tc in tr.findall(A + "tc")[1:]:
                for ppr in tc.iter(A + "pPr"):
                    ppr.set("algn", "ctr")
        wordy = [False] * len(header)
    for j in range(1, len(header)):
        if block.data.get("left") or wordy[j]:
            for tr in tbl.findall(A + "tr"):
                tcs = tr.findall(A + "tc")
                if j < len(tcs):
                    for ppr in tcs[j].iter(A + "pPr"):
                        ppr.set("algn", "l")
    for r_ in tbl.iter(A + "rPr"):
        r_.attrib.pop("i", None)
    _sizes(tbl, size)
    h = head_h + sum(heights[i] for i in rows_idx)
    _place(gf._element, x, y, sum(widths), h)
    return h


PERIOD = re.compile(r"^(?:(?:19|20)\d\d[APE]?|LTM|FY\s?\d{2,4}[APE]?|Q[1-4]\W?\d{2,4}[APE]?)$", re.I)


def _wordy(cells: list) -> bool:
    """A column of words: some cell is long, or most cells have no figure in them."""
    cells = [c for c in cells if c and c not in ("–", "-", "—")]
    if not cells:
        return False
    if any(len(c) > 40 for c in cells):
        return True
    return sum(not re.search(r"\d", c) for c in cells) > len(cells) / 2


def _fill_cell(tc, rgb: str) -> None:
    tcpr = tc.find(A + "tcPr")
    if tcpr is None:
        tcpr = etree.SubElement(tc, A + "tcPr")
    for f in list(tcpr):
        if f.tag in (A + "solidFill", A + "noFill", A + "gradFill", A + "pattFill"):
            tcpr.remove(f)
    fill = etree.Element(A + "solidFill")
    etree.SubElement(fill, A + "srgbClr").set("val", rgb)
    # fills come after the borders in a tcPr
    borders = [c for c in tcpr if c.tag.split("}")[1].startswith("ln")]
    (borders[-1].addnext(fill) if borders else tcpr.insert(0, fill))


# ------------------------------------------------------------------------------------------------ the deck

@dataclass
class Made:
    """A deck being made."""
    prs: object
    kit: Kit
    src: list                       # the format's own slides (removed at the end)
    rows: dict
    palette: dict
    page: int = 0
    slides: list = field(default_factory=list)
    report: list = field(default_factory=list)


def _frame(m: Made, title: str, subtitle: str = ""):
    """A new slide: a copy of the format's frame slide with only its frame left, the title written in."""
    m.page += 1
    s = F.duplicate_slide(m.prs, m.src[m.kit.frame - 1])
    keep = set(m.kit.keep) | {m.kit.title} | ({m.kit.page} if m.kit.page else set())
    for sh in list(s.shapes):
        if sh.shape_id not in keep:
            sh._element.getparent().remove(sh._element)
    t = F.shape_by_id(s, m.kit.title)
    _plain(t, title)
    t.name = "Title"                                            # named, so a script (or a test) can find it
    x, y, w, h = F.inches(t)
    pt = _run_size(t, 22.0)
    while pt > 14 and _lines_needed(title, w / 1.18, pt) > 1:      # titles are bold: wider letters
        pt -= 1
    _sizes(t._element, pt)
    if m.kit.page:
        _plain(F.shape_by_id(s, m.kit.page), str(m.page))
    m.slides.append(s)
    return s


def _kicker(m: Made, slide, text: str) -> float:
    """The one-line subtitle under the title (Format 1). Returns where the content starts."""
    if not text or not m.kit.kicker:
        return m.kit.top
    sh = _add(slide, _el(m.prs, *m.kit.kicker))
    _plain(sh, text)
    _place(sh._element, LEFT, 1.00, RIGHT - LEFT, 0.25)
    return 1.40


def _bar(m: Made, slide, text: str, x: float, y: float, w: float) -> float:
    """A section bar (Format 2) over a table or chart. Returns its height with the gap under it."""
    if not m.kit.bar or not text:
        return 0.0
    no, box, txt = m.kit.bar
    b = _add(slide, _el(m.prs, no, box))
    _place(b._element, x, y, w, 0.42)
    t = _add(slide, _el(m.prs, no, txt))
    _plain(t, text)
    pt = _fit_pt([text], w - 0.2, 0.42, _run_size(t, 16.0), 11.0, space=0)
    _sizes(t._element, pt)
    _place(t._element, x, y, w, 0.42)
    return 0.50


def _tiles(m: Made, slide, tiles: list, x: float, y: float, w: float) -> float:
    """A row of number tiles in the format's own tile. Returns the height used."""
    k, n = m.kit.tile, len(tiles)
    tw, th = m.kit.tile_size
    gap = 0.12
    tw = min((w - gap * (n - 1)) / n, max(tw, (w - gap * (n - 1)) / max(n, 3)))
    if "box" in k:                                              # a long note makes the row of tiles taller
        extra = max(0, max(_lines_needed(t[2] or "", tw - 0.1, 9.0) for t in tiles) - 2) * 0.15
        th += min(extra, 0.45)
    src = m.src[k["slide"] - 1]
    for i, (label, value, note) in enumerate(tiles):
        tx = x + i * (tw + gap)
        if "box" in k:                                          # Format 1: box, label on top, value, note
            b = _add(slide, F.shape_by_id(src, k["box"])._element)
            _place(b._element, tx, y, tw, th)
            parts = (("label", label, 0.04, 0.24), ("value", value, 0.27, 0.38), ("note", note, 0.62, th - 0.64))
        else:                                                   # Format 2: the big number over its label
            text = label + (f" ({note})" if note and len(note) <= 30 else "")
            parts = (("value", value, 0.0, 0.58), ("label", text, 0.58, 0.40))
        for key, text, dy, h in parts:
            sh = _add(slide, F.shape_by_id(src, k[key])._element)
            _plain(sh, text or "")
            pt = _run_size(sh, 12.0)
            most = 1 if key == "value" or (key == "label" and "box" in k) else max(2, int((th - 0.64) / 0.15))
            while pt > 7.5 and (_lines_needed(text or "", tw - 0.1, pt) > most or
                                key == "value" and old._text_in(text or "", pt) * 1.2 > tw - 0.2):
                pt -= 0.5
            _sizes(sh._element, pt)
            _place(sh._element, tx, y + dy, tw, h)
    return th


def _chart(m: Made, slide, data: dict, x: float, y: float, w: float, h: float, caption: str) -> None:
    no, cid, cap = m.kit.chart
    src = m.src[no - 1]
    top = y
    if cap and caption:
        c = _add(slide, F.shape_by_id(src, cap)._element)
        _plain(c, caption)
        _place(c._element, x, y, w, 0.25)
        top += 0.27
    if data.get("kind") == "stacked":                # bars by kind (the debt maturity chart): drawn fresh
        data = dict(data, colours=stack_colours(m.kit.fmt, [k for k, _ in data.get("series", [])]))
        old.add_stacked_chart(slide, data, x, top, w, h - (top - y))
        return
    ch = _add_chart(m.prs, slide, src, F.shape_by_id(src, cid)._element)
    _place(ch._element, x, top, w, h - (top - y))
    series = {}
    for name, vals in data.get("series", []):
        series[name if name not in series else f"{name} ({len(series) + 1})"] = vals
    F.write_chart(ch, [str(c) for c in data.get("categories", [])], series)
    clean_chart(ch.chart, len(series))


C_NS = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


def clean_chart(chart, n_series: int) -> None:
    """The format's chart look (lines, colours, fonts) without what belonged to the old numbers: a fixed scale and
    number format, labels on single points, skipped category labels. A legend when there is more than one line."""
    cs = chart._chartSpace
    for tag in ("dLbls", "dPt"):
        for el in list(cs.iter(C_NS + tag)):
            el.getparent().remove(el)
    for ax in list(cs.iter(C_NS + "valAx")):
        sc = ax.find(C_NS + "scaling")
        for t in ("max", "min"):
            for el in sc.findall(C_NS + t):
                sc.remove(el)
        for t in ("majorUnit", "minorUnit"):
            for el in ax.findall(C_NS + t):
                ax.remove(el)
        nf = ax.find(C_NS + "numFmt")
        if nf is not None:
            nf.set("formatCode", "General")
            nf.set("sourceLinked", "0")
    for ax in list(cs.iter(C_NS + "catAx")) + list(cs.iter(C_NS + "dateAx")):
        for t in ("tickLblSkip", "tickMarkSkip"):
            for el in ax.findall(C_NS + t):
                ax.remove(el)
    chart.has_legend = n_series > 1
    if n_series > 1:
        from pptx.enum.chart import XL_LEGEND_POSITION
        chart.legend.position = XL_LEGEND_POSITION.TOP
        chart.legend.include_in_layout = False


def _side(m: Made, slide, lines: list, x: float, y: float, w: float, bottom: float) -> None:
    """The commentary beside the content: Format 1's panel, or Format 2's "Key Takeaways" boxes."""
    k = m.kit.side
    src = m.src[k["slide"] - 1]
    if "box" in k:                                              # Format 1: a panel with a heading and bullets
        h = bottom - y
        b = _add(slide, F.shape_by_id(src, k["box"])._element)
        _place(b._element, x, y, w, h)
        hd = _add(slide, F.shape_by_id(src, k["head"])._element)
        _plain(hd, SIDE_HEAD)
        _place(hd._element, x, y + 0.13, w, 0.40)
        dx, dy = k["inset"]
        body = _add(slide, F.shape_by_id(src, k["body"])._element)
        bw, bh = w - 2 * dx, h - dy - 0.15
        pt = _fit_pt(lines, bw - 0.25, bh, _run_size(body, 14.0), 9.0)
        _write(body, lines, pt)
        body.name = "Commentary"
        _place(body._element, x + dx, y + dy, bw, bh)
        return
    hb = _add(slide, F.shape_by_id(src, k["head_box"])._element)
    _place(hb._element, x, y, w, 0.42)
    hd = _add(slide, F.shape_by_id(src, k["head"])._element)
    _plain(hd, SIDE_HEAD)
    _place(hd._element, x, y, w, 0.42)
    _boxes(m, slide, lines, x + 0.25, y + 0.62, w - 0.5, bottom - y - 0.62, cols=1)


def _boxes(m: Made, slide, lines: list, x: float, y: float, w: float, h: float, cols: int = 1) -> None:
    """Takeaway boxes (Format 2): one per line, in cols columns, the same size of text in all of them."""
    src = m.src[m.kit.side["slide"] - 1]
    el = F.shape_by_id(src, m.kit.side["body"])._element
    per_col = math.ceil(len(lines) / cols)
    cw = (w - 0.3 * (cols - 1)) / cols
    start = int(_run_size(F.shape_by_id(src, m.kit.side["body"]), 12.0))
    pt = start
    while pt > 9:
        need = max(sum(_text_height([t], cw, pt, 0.0) + 0.12 for t in lines[c * per_col:(c + 1) * per_col])
                   for c in range(cols))
        if need <= h:
            break
        pt -= 0.5
    for c in range(cols):
        col = lines[c * per_col:(c + 1) * per_col]
        hs = [_text_height([t], cw, pt, 0.0) + 0.04 for t in col]
        gap = 0.12
        if col and cols == 1:                                   # spread out evenly, as the format's boxes are
            gap = min(0.45, max(0.12, (h - sum(hs)) / max(1, len(col))))
        yy = y
        for t, bh in zip(col, hs):
            sh = _add(slide, el)
            _write(sh, [t], pt)
            sh.name = "Commentary"
            _place(sh._element, x + c * (cw + 0.3), yy, cw, bh)
            yy += bh + gap


def _below(m: Made, slide, lines: list, y: float, bottom: float) -> None:
    """Commentary under a wide table: Format 1 a bullet list, Format 2 takeaway boxes in two columns."""
    w = RIGHT - LEFT
    if m.kit.bar:                                               # Format 2
        y += _bar(m, slide, SIDE_HEAD, LEFT, y, w)
        _boxes(m, slide, lines, LEFT + 0.2, y + 0.05, w - 0.4, bottom - y - 0.05, cols=2)
        return
    no, sid = m.kit.below
    sh = _add(slide, F.shape_by_id(m.src[no - 1], sid)._element)
    pt = _fit_pt(lines, w - 0.3, bottom - y, min(_run_size(sh, 14.0), 13.0), 9.0)
    _write(sh, lines, pt)
    sh.name = "Commentary"
    _place(sh._element, LEFT, y, w, bottom - y)


def _below_need(m: Made, lines: list, pt: float) -> float:
    w = RIGHT - LEFT
    if m.kit.bar:
        per = math.ceil(len(lines) / 2)
        cw = (w - 0.4 - 0.3) / 2
        return 0.55 + max(sum(_text_height([t], cw, pt, 0.0) + 0.16 for t in lines[c * per:(c + 1) * per])
                          for c in range(2))
    return _text_height(lines, w - 0.3, pt) + 0.1


def _bullet_list(m: Made, slide, items: list, x: float, y: float, w: float, h: float) -> None:
    no, sid = m.kit.bullets
    texts = [f"{a}: {b}" if b else a for a, b in items]
    if m.kit.bar:
        _boxes(m, slide, texts, x, y, w, h, cols=2 if len(texts) > 6 else 1)
        return
    sh = _add(slide, F.shape_by_id(m.src[no - 1], sid)._element)
    pt = _fit_pt(texts, w - 0.6, h - 0.35, _run_size(sh, 12.5), 9.0)
    _write(sh, texts, pt)
    _place(sh._element, x, y, w, min(h, _text_height(texts, w - 0.6, pt) + 0.45))


# ------------------------------------------------------------------------------------------------ one section

def _halves(m: Made, slide, halves: list, top: float, start_pt: float) -> None:
    """Two tables side by side (left, right), each with its own notes under it: the Segment Analysis slide."""
    hw = (RIGHT - LEFT - GAP) / 2
    room = BOTTOM - top
    def fit(b):
        for p in [None] + [q / 2 for q in range(int(start_pt * 2) - 1, 15, -1)]:     # down to 8pt
            lay = table_layout(b, hw, start_pt, p)
            if lay and lay[4] + sum(lay[3]) <= room * 0.56:
                return lay
        return table_layout(b, hw, start_pt, 8.0)
    pt = min(fit(b)[0] for b in halves)                       # both halves in the same size of type
    for b in sorted(halves, key=lambda b: b.data["half"] != "left"):
        x = LEFT if b.data["half"] == "left" else LEFT + hw + GAP
        lay = table_layout(b, hw, start_pt, pt) or fit(b)
        h = put_table(m.prs, slide, m.kit, m.rows, b, list(range(len(b.data["rows"]))), x, top, hw, lay,
                      m.palette)
        notes = b.data.get("notes") or []
        y = top + h + 0.15
        if not notes or BOTTOM - y < 0.5:
            continue
        if m.kit.bar:                                            # Format 2: takeaway boxes
            _boxes(m, slide, notes, x + 0.1, y, hw - 0.2, BOTTOM - y, cols=1)
            continue
        no, sid = m.kit.below
        sh = _add(slide, F.shape_by_id(m.src[no - 1], sid)._element)
        pt = _fit_pt(notes, hw - 0.3, BOTTOM - y, min(_run_size(sh, 14.0), 12.0), 8.0)
        _write(sh, notes, pt)
        sh.name = "Commentary"
        _place(sh._element, x, y, hw, BOTTOM - y)


def _headline_title(m: Made, sec: old.Section) -> str:
    """The slide's title: its headline where the format has no bar under the title for it (Format 2)."""
    return sec.headline if sec.headline and not m.kit.kicker else sec.title


def _section(m: Made, sec: old.Section, detail: str, with_commentary: bool) -> None:
    blocks = old.blocks_for(sec, detail)
    lines = list(sec.commentary) if with_commentary else []
    per_row = list(sec.row_commentary) if with_commentary and detail == old.FULL else []
    width = RIGHT - LEFT
    main_w = round(width * SIDE_SHARE, 2)
    side_x, side_w = LEFT + main_w + GAP, width - main_w - GAP
    start_pt = _kit_pt(m.rows["body"][0])

    def fits_side() -> bool:
        for b in blocks:
            if b.kind == "table":
                lay = table_layout(b, main_w, start_pt)
                if lay[0] < MIN_TABLE_PT or len(b.data["columns"]) > 7:
                    return False
            if (b.kind == "tiles" and len(b.data["tiles"]) > 4) or b.kind == "chart":
                return False
        return True

    side = bool(lines or per_row) and detail == old.FULL and bool(blocks) and (bool(per_row) or fits_side())
    cw = main_w if side else width
    caption = sec.subtitle                   # a bar only says something the title does not

    state = {"slide": None, "y": 0.0, "n": 0}

    def new_slide(cont: bool = False):
        title = _headline_title(m, sec) + (" (continued)" if cont else "")
        s = _frame(m, title)
        state["slide"], state["n"] = s, state["n"] + 1
        state["y"] = _kicker(m, s, (sec.headline or sec.subtitle) if m.kit.kicker else "")
        return s

    new_slide()
    first = state["slide"]
    top = state["y"]

    halves = [b for b in blocks if b.kind == "table" and b.data.get("half")]
    if len(halves) == 2 and detail == old.FULL:
        _halves(m, first, halves, top, start_pt)
        return

    if not blocks:
        _bullet_list(m, first, [("Nothing to show for this section", "")], LEFT, top, width, 1.0)
        if lines:
            _below(m, first, lines, top + 1.2, BOTTOM)
        return

    # how much room the commentary needs under the content (when it is not beside it)
    below_sizes = (11.0, 10.5, 10.0, 9.5) if lines and not side else (0.0,)

    def block_need(b, lay=None, chart_h=2.4) -> float:
        bar = 0.5 if m.kit.bar and caption and b.kind in ("table", "chart") else 0.0
        if b.kind == "tiles" and any(t is b for t in beside.values()):
            return 0.0                                   # beside its table: the table's need covers it
        if b.kind == "tiles":
            n = math.ceil(len(b.data["tiles"]) / 4)
            return n * (m.kit.tile_size[1] + 0.15)
        if b.kind == "chart":
            return bar + chart_h + 0.15
        if b.kind == "bullets":
            return min(BOTTOM - top, len(b.data["items"]) * 0.32 + 0.5)
        size, widths, texts, heights, head_h = lay
        return bar + max(head_h + sum(heights), corner_h if id(b) in beside else 0.0) + 0.2

    # tiles marked "beside" sit in the corner to the right of the table just before them (one slide only)
    beside = {id(a): b for a, b in zip(blocks, blocks[1:])
              if a.kind == "table" and b.kind == "tiles" and b.data.get("beside") and len(b.data["tiles"]) <= 2}
    beside_w = 1.75 * 2 + 0.12
    corner_h = m.kit.tile_size[1] + 0.45

    def width_of(b) -> float:
        return cw - beside_w - GAP if id(b) in beside else cw

    # try one slide: tables at the format's size, then smaller (not under MIN_TABLE_PT), charts lower
    plan = None
    tables = [b for b in blocks if b.kind == "table"]
    if not any(b.data.get("per_slide") for b in tables):
        # the table keeps its size longest: the commentary gets smaller first, then the chart, then the table
        pts = [None] + [p / 2 for p in range(int(start_pt * 2) - 1, int(MIN_TABLE_PT * 2) - 1, -1)]
        for force in pts:
            lays = {id(b): table_layout(b, width_of(b), start_pt, force) for b in tables}
            if any(v is None for v in lays.values()):
                continue
            for chart_h in ((2.4, 2.0, 1.7) if any(b.kind == "chart" for b in blocks) else (2.4,)):
                for below_pt in below_sizes:
                    below_need = (_below_need(m, lines, below_pt) + GAP) if below_pt else 0.0
                    need = sum(block_need(b, lays.get(id(b)), chart_h) for b in blocks) + below_need
                    if need <= BOTTOM - top:
                        plan = (chart_h, lays)
                        break
                if plan:
                    break
            if plan:
                break

    def place_commentary(slide, y):
        if not lines:
            return
        if side:
            _side(m, first, lines, side_x, top, side_w, BOTTOM)
            return
        if BOTTOM - y < _below_need(m, lines, 9.5) + 0.1:       # no room: a slide of its own, in larger type
            s = _frame(m, _headline_title(m, sec) + ": commentary")
            yy = _kicker(m, s, (sec.headline or sec.subtitle) if m.kit.kicker else "")
            _below(m, s, lines, yy, BOTTOM)
            return
        _below(m, slide, lines, y + 0.1, BOTTOM)

    if plan:
        chart_h, lays = plan
        y = top
        for b in blocks:
            if b.kind == "tiles" and any(t is b for t in beside.values()):
                continue                                 # drawn with its table
            if b.kind == "tiles":
                for i in range(0, len(b.data["tiles"]), 4):
                    y += _tiles(m, first, b.data["tiles"][i:i + 4], LEFT, y, cw) + 0.15
            elif b.kind == "chart":
                y += _bar(m, first, caption, LEFT, y, cw)
                _chart(m, first, b.data, LEFT, y, cw, chart_h, "" if m.kit.bar else caption)
                y += chart_h + 0.15
            elif b.kind == "bullets":
                h = block_need(b)
                _bullet_list(m, first, b.data["items"], LEFT, y, cw, h)
                y += h + 0.15
            else:
                lay = lays[id(b)]
                tw = width_of(b)
                y0 = y
                y += _bar(m, first, caption, LEFT, y, tw)
                y += put_table(m.prs, first, m.kit, m.rows, b, list(range(len(b.data["rows"]))), LEFT, y, tw, lay,
                               m.palette) + 0.2
                if id(b) in beside:
                    th = _tiles(m, first, beside[id(b)].data["tiles"], LEFT + tw + GAP, y0, beside_w)
                    y = max(y, y0 + th + 0.2)
        if per_row:
            _side(m, first, [t for t in per_row if t], side_x, top, side_w, BOTTOM)
        else:
            place_commentary(first, y)
        return

    # more than one slide: tables continue on the next slide with their header row again
    y = top
    for b in blocks:
        slide = state["slide"]
        if b.kind == "tiles":
            for i in range(0, len(b.data["tiles"]), 4):
                if y + m.kit.tile_size[1] > BOTTOM:
                    new_slide(True)
                    slide, y = state["slide"], state["y"]
                y += _tiles(m, slide, b.data["tiles"][i:i + 4], LEFT, y, cw) + 0.15
        elif b.kind == "chart":
            if BOTTOM - y < 2.4 + 0.5:
                new_slide(True)
                slide, y = state["slide"], state["y"]
            y += _bar(m, slide, caption, LEFT, y, cw)
            _chart(m, slide, b.data, LEFT, y, cw, 2.4, "" if m.kit.bar else caption)
            y += 2.55
        elif b.kind == "bullets":
            items = b.data["items"]
            per = max(4, int((BOTTOM - y - 0.5) / 0.32))
            while items:
                chunk, items = items[:per], items[per:]
                h = min(BOTTOM - y, len(chunk) * 0.32 + 0.5)
                _bullet_list(m, slide, chunk, LEFT, y, cw, h)
                y += h + 0.15
                if items:
                    new_slide(True)
                    slide, y = state["slide"], state["y"]
                    per = max(4, int((BOTTOM - y - 0.5) / 0.32))
        else:
            lay = table_layout(b, cw, start_pt) or table_layout(b, cw, start_pt, MIN_TABLE_PT)
            size, widths, texts, heights, head_h = lay
            cap = b.data.get("per_slide") or 10 ** 6
            todo = list(range(len(b.data["rows"])))
            while todo:
                bar = 0.5 if m.kit.bar and caption else 0.0
                room = BOTTOM - y - head_h - bar - 0.1
                chunk, used = [], 0.0
                for i in todo:
                    if len(chunk) >= cap or (used + heights[i] > room and chunk):
                        break
                    chunk.append(i)
                    used += heights[i]
                if used > room and y > state["y"] + 0.01:      # not even one row fits under what is there
                    new_slide(True)
                    slide, y = state["slide"], state["y"]
                    continue
                y += _bar(m, slide, caption, LEFT, y, cw)
                y += put_table(m.prs, slide, m.kit, m.rows, b, chunk, LEFT, y, cw, lay, m.palette) + 0.2
                if per_row:
                    _side(m, slide, [per_row[i] for i in chunk if i < len(per_row) and per_row[i]], side_x,
                          state["y"], side_w, BOTTOM)
                todo = todo[len(chunk):]
                if todo:
                    new_slide(True)
                    slide, y = state["slide"], state["y"]
    if not per_row:
        place_commentary(state["slide"], y)


# ------------------------------------------------------------------------------------------------ title slide

PASTE_FILL, PASTE_LINE = "F2F2F2", "A6A6A6"


def paste_box(slide, x: float, y: float, w: float, h: float, text: str, font: str = "Georgia"):
    """An empty box where the user pastes a picture (a logo, a screenshot)."""
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.name = "Paste here"
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor.from_string(PASTE_FILL)
    sh.line.color.rgb = RGBColor.from_string(PASTE_LINE)
    sh.line.width = Pt(1)
    sh.line.dash_style = 4                                # dashed
    sh.shadow.inherit = False
    tf = sh.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = text
    r.font.size = Pt(12)
    r.font.name = font
    r.font.italic = True
    r.font.color.rgb = RGBColor.from_string("7F7F7F")
    return sh


def _name_size(company: str, width: float, start: float) -> tuple:
    """(size, lines) for the company's name on the cover: no word broken in two, and two lines at most."""
    pt = start
    while pt > 20:
        wide = [old._text_in(w + " ", pt) * 1.2 for w in company.split()]
        lines, used = 1, 0.0
        for w in wide:
            lines, used = (lines + 1, w) if used and used + w > width else (lines, used + w)
        if max(wide, default=0) <= width and lines <= 2:
            break
        pt -= 2
    return pt, lines


def _title_slide(m: Made, company: str, bond: str, when: str) -> None:
    s = F.duplicate_slide(m.prs, m.src[m.kit.title_slide - 1])
    m.page += 1
    m.slides.append(s)
    by_text = {sh.shape_id: F.text_of(sh) for sh in s.shapes}
    names, bottom = None, 0.0
    for sh in list(s.shapes):
        t = by_text[sh.shape_id]
        if t.startswith("Recommendation"):
            F.write_text(sh, [F.Para([F.Run(x)], 0) for x in (
                "Recommendation: [fill in]", "Sector: [fill in]", "Industry: [fill in]", "",
                "Deal Team: [fill in]", f"Date: {when}")], F.text_styles(sh))
        elif "Senior Notes" in t or "Notes due" in t:
            styles = F.text_styles(sh)
            if m.kit.fmt == "1":
                F.write_text(sh, [F.Para([F.Run(company)], 0), F.Para([F.Run(bond)], min(1, len(styles) - 1))],
                             styles)
            else:                                         # Format 2: the company was its logo; its name goes here
                F.write_text(sh, [F.Para([F.Run(company), F.Run("\n" + bond)], 0)], styles)
                runs = sh._element.findall(".//" + A + "r")
                if runs:
                    rpr = runs[0].find(A + "rPr")
                    if rpr is not None:
                        rpr.set("sz", str(int(_name_size(company, F.inches(sh)[2] - 0.2, 36) [0] * 100)))
                        rpr.set("b", "1")
                        _colour_runs(runs[0], "861F41")
            width = F.inches(sh)[2] - 0.2
            pt, lines = _name_size(company, width, 44 if m.kit.fmt == "1" else 36)
            if m.kit.fmt == "1":
                for r in sh.text_frame.paragraphs[0].runs:
                    r.font.size = Pt(pt)
            bottom = F.inches(sh)[1] + 0.1 + lines * pt * 1.2 / 72 + _lines_needed(bond, width, 21) * 0.32
        elif sh.has_text_frame and len(t.split("\n")) >= 3 and not t.startswith("VT"):
            F.write_text(sh, [F.Para([F.Run("[Team member names]")], 0)], F.text_styles(sh))
            names = sh
    if names is not None and bottom:                          # under the name and the bond, however long they are
        names.top = max(names.top, int((bottom + 0.05) * 914400))
    # the old company's logo: an empty box to paste the new one
    for sh in list(s.shapes):
        if sh.shape_type == 13 and F.role(sh) == F.PICTURE:
            x, y, w, h = F.inches(sh)
            if m.kit.fmt == "1" and x < 2.5 and y < 1.5:      # the Virginia Tech mark (top left) stays
                continue
            if m.kit.fmt == "2" and x > 11:                    # the CREDIT logo (top right) stays
                continue
            sh._element.getparent().remove(sh._element)
            if m.kit.fmt == "1":
                paste_box(s, x, y, w, max(h, 0.8), "Paste the company logo here")
            else:
                paste_box(s, 1.45, 1.40, 4.2, 1.2, "Paste the company logo here")


# ------------------------------------------------------------------------------------------------ building

def build(fmt: str, requests: list, palette: dict, company: str, bond: str, when: str,
          progress: Optional[Callable[[int, int], None]] = None, report: Optional[list] = None) -> bytes:
    """The Credit Wizard slides (requests: slides.SlideRequest, section None = the title slide) in Format 1 or 2.
    progress(done, total) is called after each request."""
    prs = F.load(fmt)
    if F.FORMATS[fmt].widen:
        F.widen(prs)
    kit = KITS[fmt]
    m = Made(prs, kit, list(prs.slides), _row_kit(prs, kit), palette)
    for i, req in enumerate(requests):
        if req.section is None:
            _title_slide(m, company, bond, when)
        else:
            _section(m, req.section, req.detail, req.commentary)
        if progress:
            progress(i + 1, len(requests))
    for s in m.src:
        F.delete_slide(prs, s)
    even_fonts(prs, fmt)
    problems = check(prs)
    if report is not None:
        report.append(f"{len(prs.slides)} slide{'s' if len(prs.slides) != 1 else ''} in {F.FORMATS[fmt].name}.")
        report.extend(problems or ["Nothing runs off the slide, into the title or into the footer."])
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def check(prs) -> list:
    """Plain notes on anything placed off the slide or across the footer."""
    out = []
    w, h = prs.slide_width / EMU, prs.slide_height / EMU
    for n, s in enumerate(prs.slides, 1):
        for sh in s.shapes:
            if sh.left is None or sh.width is None:
                continue
            x, y, sw, sht = F.inches(sh)
            if x < -0.05 or y < -0.05 or x + sw > w + 0.05 or y + sht > h + 0.05:
                out.append(f"Slide {n}: '{F.text_of(sh)[:40] or sh.name}' runs off the slide.")
            elif F.role(sh) in (F.TABLE, F.TEXT, F.CHART) and y < 6.6 < y + sht - 0.05 and sh.name != "Paste here":
                out.append(f"Slide {n}: '{F.text_of(sh)[:40] or sh.name}' runs into the footer.")
    return out


def estimate_seconds(requests: list) -> int:
    """About how long making the slides takes: measured at about a tenth of a second a slide (copying the slide and
    its parts, writing every cell), plus loading the format."""
    secs = 1.0
    for r in requests:
        rows = sum(len(t.get("rows", [])) for t in r.section.tables) if r.section else 0
        secs += 0.12 + rows * 0.004
    return max(2, int(math.ceil(secs)))


# ------------------------------------------------------------------------------------------------ the builds

def _build_table(a, rows: list, title: str, sheet: str) -> dict:
    """A Revenue or Cost build table in the export's form: actual years, then projected years (marked E)."""
    from . import segment_build as sb
    cols = [str(y) for y in a.actual] + [f"{y}E" for y in a.projected]
    out = []
    for r in sb.shown(rows):
        cells = [{"text": sb.cell_text(r.values.get(y), r.unit, r.kind, a.units), "color": "", "under": ""}
                 for y in a.actual + a.projected]
        out.append({"label": ("\u2003" if sb.is_driver(r) else "") + r.name + sb.unit_label(r, a.units), "formula": "",
                    "cls": "total" if r.kind == "total" else "", "cells": cells})
    return {"sheet": sheet, "title": title, "first": f"({a.units})" if a.units else "", "columns": cols,
            "rows": out}


def _first_sentence(text: str, most: int = 170) -> str:
    t = re.split(r"(?<=[.;])\s", text.strip(), maxsplit=1)[0].rstrip(";")
    return t if len(t) <= most else t[:most - 1].rstrip() + "…"


def _all_segments(rev) -> list:
    """The whole-company revenue slide: each segment's share and where it goes, and what the mix means for us."""
    out = []
    first, last = rev.actual[-1], ([y for y in rev.projected if y <= 2030] or rev.projected or rev.actual)[-1]
    tot0, tot1 = rev.total.get(first), rev.total.get(last)
    for s in rev.segments[:4]:
        a, b = s.revenue.get(first), s.revenue.get(last)
        if not a or b is None or not tot0:
            out.append(f"{s.name}: {_first_sentence(s.how, 140)}")
            continue
        cagr = (b / a) ** (1 / max(1, last - first)) - 1
        out.append(f"{s.name}: {a / tot0:.0%} of revenue in {first}; we expect it to "
                   f"{'grow' if cagr > 0.005 else 'shrink' if cagr < -0.005 else 'hold'} about {cagr:+.1%} a year "
                   f"to {last}. {_first_sentence(s.how, 110)}")
    if tot0 and tot1:
        g = (tot1 / tot0) ** (1 / max(1, last - first)) - 1
        out.append(f"For the credit: total revenue {'grows' if g > 0 else 'falls'} {g:+.1%} a year to {last}, "
                   + ("so earnings rise to carry the debt." if g > 0 else "so the same debt weighs more each year.")
                   + (" One segment is most of revenue, so its cycle is the credit's cycle." if
                      max((s.revenue.get(first) or 0) / tot0 for s in rev.segments) > 0.6 else ""))
    return out[:5]


def _reasons(seg, edits: dict) -> list:
    """One line per input of a segment: its first projected years and why (the "Why these numbers" reasons)."""
    from . import segment_build as sb
    out = []
    for i in seg.inputs[:6]:
        groups = sb.explain(i, edits.get(i.key))
        if not groups:
            continue
        ys, v, why = groups[0]
        more = f"; then {groups[1][1]} from {groups[1][0]}" if len(groups) > 1 else ""
        line = f"{i.name}: {v} in {ys}{more}. {_first_sentence(why)}"
        verb = _direction(i, 2030)
        if verb:
            line += f" {_credit_meaning(i.name, verb)}"
        out.append(line)
    return out


COST_WORDS = re.compile(r"cost|expense|salar|wage|fuel|rent|purchased|transport|maint|depreciation|insurance|"
                        r"operating ratio|capex", re.I)


def _credit_meaning(name: str, verb: str) -> str:
    """What a driver's direction means for bondholders: rising revenue drivers and falling costs help."""
    if verb == "hold steady":
        return "Steady: little change to the cash that covers our interest."
    cost = bool(COST_WORDS.search(name))
    good = (verb in ("grow", "rise")) != cost
    return ("Good for the credit: more cash to cover interest and pay down debt." if good else
            "A drag on the credit: less cash to cover interest, so leverage falls more slowly.")


def segment_sections(rev, cost=None, rev_edits: Optional[dict] = None, cost_edits: Optional[dict] = None,
                     case: str = "base") -> list:
    """The Revenue build and Cost build as slide sections (slides.Section): one per segment, and the whole company.
    rev and cost are computed builds (segment_build.Analysis, cost_build.Costs)."""
    from . import cost_build as cb, segment_build as sb
    rev_edits, cost_edits = rev_edits or {}, cost_edits or {}
    tag = "" if case == "base" else " (downside)"
    sheet = "Revenue build" + tag
    out = []
    tot = [sb.Row(s.name + " revenue", rev.units, s.revenue, "calc") for s in rev.segments]
    if any(abs(v or 0) > 1e-9 for v in rev.other.values()):
        tot.append(sb.Row("Other (reported total less the segments)", rev.units, rev.other, "calc"))
    tot.append(sb.Row("Total revenue", rev.units, rev.total, "total"))
    tot.append(sb.Row("Growth", "%", {y: rev.total[y] / rev.total[y - 1] - 1 for y in rev.total
                                     if y - 1 in rev.total and rev.total[y - 1]}, "growth"))
    title = "Revenue Build: All Segments"
    out.append(old.Section(f"{sheet} | all", title + tag, title + tag, "",
                           [_build_table(rev, tot, title, sheet)], default=not tag,
                           commentary=_all_segments(rev)))
    for s in rev.segments:
        title = f"Revenue Build: {s.name}"
        out.append(old.Section(f"{sheet} | {s.name}", title + tag, title + tag, "",
                               [_build_table(rev, s.rows, title, sheet)], default=not tag,
                               commentary=_reasons(s, rev_edits)))
    if cost is None or not cost.segments:
        return out
    sheet = "Cost build" + tag
    items = list(dict.fromkeys(k for s in cost.segments for k in s.costs))
    ebitda = cost.total("Adjusted EBITDA")
    rows = [sb.Row("Total revenue", cost.units, rev.total, "calc")]
    for item in items:
        vals = cost.total(item)
        vals, share = cb.shown_sign(item, vals, rev.total)
        rows += [sb.share_row(item, share, rev.total), sb.Row(item, cost.units, vals, "calc")]
    rows.append(sb.Row("Adjusted EBITDA", cost.units, ebitda, "total"))
    rows.append(sb.Row("Adjusted EBITDA margin", "%", {y: ebitda[y] / rev.total[y] for y in ebitda
                                                       if rev.total.get(y)}, "calc"))
    title = "Cost Build: All Segments"
    notes = []
    for s in cost.segments[:4]:
        ys = sorted(y for y in s.margin if y <= 2030)
        a, b = (s.margin.get(cost.actual[-1]), s.margin.get(ys[-1])) if ys else (None, None)
        if a is None or b is None:
            notes.append(f"{s.name}: {_first_sentence(s.how)}")
            continue
        verb = "widens" if b > a + 0.005 else "narrows" if b < a - 0.005 else "holds"
        notes.append(f"{s.name}: adjusted EBITDA margin {verb}, {a:.1%} to {b:.1%} by {ys[-1]}: "
                     + ("more of each dollar of revenue is left to cover interest, good for us." if verb == "widens"
                        else "less is left to cover interest, a drag on the credit." if verb == "narrows" else
                        "earnings move with revenue."))
    for what, v, unit, met, src in (cost.checks or [])[:2]:
        notes.append(f"Guidance, {what}: the build gives {v:,.1f}{unit}, which "
                     f"{'meets' if met else 'misses'} it: "
                     + ("our projection is no more hopeful than management's." if met else
                        "we are off management's own number, so check that line before relying on it."))
    out.append(old.Section(f"{sheet} | all", title + tag, title + tag, "",
                           [_build_table(cost, rows, title, sheet)], default=not tag, commentary=notes))
    for s in cost.segments:
        title = f"Cost Build: {s.name}"
        out.append(old.Section(f"{sheet} | {s.name}", title + tag, title + tag, "",
                               [_build_table(cost, s.rows, title, sheet)], default=False,
                               commentary=_reasons(s, cost_edits)))
    return out


# ------------------------------------------------------------------------------------------------ segment analysis

SEGMENT_ANALYSIS = "Segment Analysis"


def _direction(i, upto: int) -> str:
    """'grow' / 'fall' / 'hold steady' / 'rise' for an input over its projected years up to upto."""
    from . import segment_build as sb
    ys = sorted(y for y in i.values if y <= upto)
    if not ys:
        return ""
    if i.mode == sb.GROWTH:
        avg = sum(i.values[y] for y in ys) / len(ys)
        return "grow" if avg > 0.005 else "fall" if avg < -0.005 else "hold steady"
    last_h = i.history.get(max(i.history)) if i.history else None
    end = i.values[ys[-1]]
    if last_h in (None, 0):
        return ""
    ch = end / last_h - 1
    return "rise" if ch > 0.01 else "fall" if ch < -0.01 else "hold steady"


def _expect(i, upto: int, edits: dict) -> str:
    verb = _direction(i, upto)
    if not verb:
        return ""
    from . import segment_build as sb
    groups = [(ys, why) for ys, _, why in sb.explain(i, edits) if int(str(ys)[:4]) <= upto]
    bits = []
    for ys, why in groups[:2]:
        w = _first_sentence(str(why or "").strip(), 110).rstrip(".")
        if w and not any(w == b[1] for b in bits):
            bits.append((ys, w))
    if len(bits) == 1:
        why = bits[0][1]
        why = ": " + why[0].lower() + why[1:]
    elif bits:
        why = ". " + "; ".join(f"{ys}: {w[0].lower() + w[1:]}" for ys, w in bits)
    else:
        why = ""
    return f"**{i.name}:** we expect it to {verb} through {upto}{why}."


def segment_analysis(rev, cost=None, rev_edits: Optional[dict] = None, upto: int = 2030,
                     case: str = "base") -> Optional[old.Section]:
    """The Segment Analysis slide: one segment on the left, the other on the right. Each side has its main lines
    (the revenue build's drivers, revenue, and adjusted EBITDA and margin from the cost build) from the last actual
    year to upto, how the build works, and what we expect each driver to do through upto and why."""
    from . import segment_build as sb
    if rev is None or not rev.segments:
        return None
    segs = sorted(rev.segments, key=lambda s: -(s.revenue.get(rev.actual[-1]) or 0))[:2]
    years = rev.actual[-1:] + [y for y in rev.projected if y <= upto]
    cols = [str(y) for y in rev.actual[-1:]] + [f"{y}E" for y in years[1:]]
    by_cost = {c.name: c for c in (cost.segments if cost else [])}
    tables = []
    for side, s in zip(("left", "right"), segs):
        rows = sb.shown(s.rows)
        c = by_cost.get(s.name)
        if c and c.ebitda:
            rows.append(sb.Row("Adjusted EBITDA", rev.units, c.ebitda, "total"))
            if c.margin:
                rows.append(sb.Row("Adjusted EBITDA margin", "%", c.margin, "calc"))
        out = []
        for r in rows:
            if r.kind == "growth" and r.name != "Growth":
                continue
            cells = [{"text": sb.cell_text(r.values.get(y), r.unit, r.kind, rev.units), "color": "", "under": ""}
                     for y in years]
            out.append({"label": ("\u2003" if sb.is_driver(r) else "") + r.name + sb.unit_label(r, rev.units), "formula": "",
                        "cls": "total" if r.kind == "total" else "", "cells": cells})
        notes = [f"**How it is built:** {_first_sentence(s.how, 200)}"]
        notes += [e for e in (_expect(i, upto, (rev_edits or {})) for i in s.inputs[:5]) if e]
        if c and c.margin:
            m0 = c.margin.get(rev.actual[-1])
            m1 = c.margin.get(max(y for y in c.margin if y <= upto))
            if m0 is not None and m1 is not None:
                verb = "widen" if m1 > m0 + 0.005 else "narrow" if m1 < m0 - 0.005 else "hold"
                notes.append(f"**Adjusted EBITDA margin:** we expect it to {verb} through {upto}, "
                             f"{m0:.1%} to {m1:.1%}: {_first_sentence(c.how, 140).rstrip('.')}.")
        tables.append({"sheet": "Revenue build", "title": SEGMENT_ANALYSIS, "first": s.name, "columns": cols,
                       "rows": out, "half": side, "notes": notes})
    others = [s.name for s in rev.segments if s not in segs]
    comm = []
    if others:
        tables[-1]["notes"].append(f"Other segments ({', '.join(others)}) are in the Revenue build appendix.")
    if len(tables) == 1:                       # one segment: the whole slide, its notes beside the table
        t = tables[0]
        comm = t.pop("notes")
        t.pop("half")
    tag = "" if case == "base" else " (downside)"
    return old.Section(f"Revenue build{tag} | analysis", SEGMENT_ANALYSIS + tag, SEGMENT_ANALYSIS + tag, "",
                       tables, default=False, commentary=comm)
