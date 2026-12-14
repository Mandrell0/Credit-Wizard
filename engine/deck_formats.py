"""CREDIT's two slide formats, used as they are (Milestone 11).

Format 1 is the team's XPO deck and Format 2 its SM Energy deck (templates/format1_xpo.pptx, format2_sm.pptx). A new
deck is made from the format file itself: its slides are copied, put in order, and the text, tables and charts on
them are replaced. Nothing is drawn from scratch, so every font, size, colour, box and spacing is the original's.

This module holds the mechanics:
  - what each shape on a slide is (role): the title, text written for the company, a table, a chart, a picture
    to paste, or a fixed part of the frame (logo, rules, page number, "VT Confidential")
  - reading a text shape or table as plain content and writing new content back in the same formatting
  - copying, removing and reordering slides (charts and pictures go with a copied slide)
  - Format 1 only: spreading the content to the full slide width (the XPO deck leaves about an inch on each side)
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.oxml.ns import qn
from pptx.parts.chart import ChartPart
from pptx.util import Emu

ROOT = Path(__file__).resolve().parent.parent
EMU = 914400                                   # per inch


@dataclass(frozen=True)
class Format:
    id: str
    name: str
    file: str
    widen: bool                                # spread the content to the full slide width

    @property
    def path(self) -> Path:
        return ROOT / "templates" / self.file


FORMATS = {
    "1": Format("1", "Format 1 (the XPO deck)", "format1_xpo.pptx", widen=True),
    "2": Format("2", "Format 2 (the SM Energy deck)", "format2_sm.pptx", widen=False),
}


def load(fmt: str) -> Presentation:
    return Presentation(str(FORMATS[fmt].path))


# ------------------------------------------------------------------------------------------------ roles

FIXED, TITLE, TEXT, TABLE, CHART, PICTURE, DRAWING, PAGE = (
    "fixed", "title", "text", "table", "chart", "picture", "drawing", "page number")


def inches(sh) -> tuple:
    """(left, top, width, height) in inches (0 for a shape that has no position of its own)."""
    return tuple((v or 0) / EMU for v in (sh.left, sh.top, sh.width, sh.height))


def text_of(sh) -> str:
    return sh.text_frame.text if sh.has_text_frame else ""


def _font_pt(sh) -> float:
    """The largest font size set on a run of the shape (0 if none is set)."""
    best = 0.0
    if sh.has_text_frame:
        for p in sh.text_frame.paragraphs:
            for r in p.runs:
                if r.font.size:
                    best = max(best, r.font.size.pt)
    return best


def is_rule(sh) -> bool:
    """A thin bar across the slide (the rule under the title, the rule above the footer): part of the frame."""
    if sh.left is None or sh.width is None or text_of(sh).strip():
        return False
    x, y, w, h = inches(sh)
    return w > 8 and h < 0.06


FIXED_WORDS = re.compile(r"^\s*(vt confidential|confidential|virginia tech)\s*$", re.I)


def role(sh, slide_w: float = 13.333, slide_h: float = 7.5) -> str:
    """What a shape is, from its kind, place and text. Hand corrections are in ROLE_FIXES."""
    x, y, w, h = inches(sh)
    t = text_of(sh).strip()
    if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
        corner = (x + w > slide_w - 1.6 and y < 1.2 and w < 1.3) or (y > slide_h - 0.9 and h < 0.9)
        return FIXED if corner else PICTURE
    if getattr(sh, "has_table", False) and sh.has_table:
        return TABLE
    if getattr(sh, "has_chart", False) and sh.has_chart:
        return CHART
    if sh.shape_type in (MSO_SHAPE_TYPE.LINE,) or (not t and sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE
                                                    and (w < 0.02 or h < 0.02)) or is_rule(sh):
        return FIXED
    if not t:
        return DRAWING
    if re.fullmatch(r"\d{1,2}", t) and y > slide_h - 1.0:
        return PAGE
    if FIXED_WORDS.match(t):
        return FIXED
    if y < 1.0 and h < 1.5 and _font_pt(sh) >= 20:
        return TITLE
    return TEXT


ROLE_FIXES: dict = {}          # {(format, slide number, shape id): role}, set where the rules above get one wrong


def slide_roles(slide, slide_w: float = 13.333, slide_h: float = 7.5, fixes: Optional[dict] = None) -> list:
    """[(shape id, shape name, role)] for a slide. One title only: the highest one (others are text boxes)."""
    fixes = fixes or {}
    got = [(sh.shape_id, sh.name, fixes.get(sh.shape_id, role(sh, slide_w, slide_h))) for sh in slide.shapes]
    titles = [g for g in got if g[2] == TITLE and g[0] not in fixes]
    if len(titles) > 1:
        top = min(titles, key=lambda g: (inches(shape_by_id(slide, g[0]))[1], inches(shape_by_id(slide, g[0]))[0]))
        got = [(i, nm, TEXT if (r == TITLE and (i, nm, r) != top and i not in fixes) else r) for i, nm, r in got]
    return got


def roles(fmt: str, prs=None) -> dict:
    """{slide number: [(shape id, shape name, role)]} for a whole format."""
    prs = prs or load(fmt)
    sw, sh_ = prs.slide_width / EMU, prs.slide_height / EMU
    return {n: slide_roles(s, sw, sh_, {k[2]: v for k, v in ROLE_FIXES.items() if k[:2] == (fmt, n)})
            for n, s in enumerate(prs.slides, 1)}


def shape_by_id(slide, shape_id: int):
    return next((sh for sh in slide.shapes if sh.shape_id == shape_id), None)


# ------------------------------------------------------------------------------------------------ text

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


@dataclass
class Run:
    text: str
    bold: Optional[bool] = None                # None: as the style has it


@dataclass
class Para:
    runs: list
    style: int = 0                             # which of the shape's paragraph styles it takes (see text_styles)


@dataclass
class _Style:
    p: etree._Element                          # a sample paragraph: its pPr, its runs' rPr and its endParaRPr


def _body(x):
    """The txBody of a shape or a table cell (or a txBody itself)."""
    if hasattr(x, "text_frame"):
        return x.text_frame._txBody
    return x


def _paras(sh) -> list:
    return _body(sh).findall(A + "p")


def _style_key(p) -> str:
    """A paragraph's look: its pPr, the rPr of each run and line break, its endParaRPr, as XML (text left out)."""
    q = copy.deepcopy(p)
    for t in q.iter(A + "t"):
        t.text = ""
    return etree.tostring(q, encoding="unicode")


def text_styles(sh) -> list:
    """The distinct paragraph looks of a text shape, in the order they first appear. Writing a paragraph in
    style k copies the k-th look (bullets, indent, spacing, and each run's font, size, colour and boldness by
    position: a bold lead-in then plain text keeps that pattern)."""
    seen, out = set(), []
    for p in _paras(sh):
        k = _style_key(p)
        if k not in seen:
            seen.add(k)
            out.append(_Style(copy.deepcopy(p)))
    return out


def read_text(sh) -> list:
    """The text of a shape as [Para]: each paragraph with its style number and runs (a line break is "\n")."""
    styles = [_style_key(s.p) for s in text_styles(sh)]
    out = []
    for p in _paras(sh):
        runs = []
        for el in p:
            if el.tag == A + "r":
                runs.append(Run(el.findtext(A + "t") or "", _bold_of(el.find(A + "rPr"))))
            elif el.tag == A + "br":
                runs.append(Run("\n"))
            elif el.tag == A + "fld":
                runs.append(Run(el.findtext(A + "t") or ""))
        out.append(Para(runs, styles.index(_style_key(p))))
    return out


def _bold_of(rpr) -> bool:
    return rpr is not None and rpr.get("b") in ("1", "true")


def _clean(rpr):
    rpr = copy.deepcopy(rpr)
    rpr.tag = A + "rPr"
    for k in ("dirty", "err", "smtClean"):
        rpr.attrib.pop(k, None)
    return rpr


def _run_rpr(sample, k: int, bold: Optional[bool]):
    """The rPr for the k-th run of a new paragraph: the sample's k-th run (the last one past its end); if the
    boldness asked for differs, another of the sample's runs that has it, or the same one made bold / plain."""
    rs = [r.find(A + "rPr") for r in sample.findall(A + "r")]
    rs = [r if r is not None else etree.Element(A + "rPr") for r in rs]
    if not rs:
        end = sample.find(A + "endParaRPr")
        rs = [end if end is not None else etree.Element(A + "rPr")]
    src = rs[min(k, len(rs) - 1)]
    if bold is not None and _bold_of(src) != bold:
        src = next((r for r in rs if _bold_of(r) == bold), src)
    rpr = _clean(src)
    if bold is not None and _bold_of(rpr) != bold:
        if bold:
            rpr.set("b", "1")
        else:
            rpr.attrib.pop("b", None) if rpr.get("b") is None else rpr.set("b", "0")
    return rpr


def _br_rpr(sample, k: int, fallback):
    brs = [b.find(A + "rPr") for b in sample.findall(A + "br")]
    brs = [b for b in brs if b is not None]
    return _clean(brs[min(k, len(brs) - 1)]) if brs else copy.deepcopy(fallback)


def write_text(sh, paras: list, styles: Optional[list] = None) -> None:
    """Replace a shape's text with paras ([Para], or plain strings: one paragraph each), each in its style.
    Paragraph properties, run fonts, bullets and spacing are copied from the shape's own paragraphs."""
    styles = styles or text_styles(sh)
    body = _body(sh)
    olds = body.findall(A + "p")
    prev = olds[0].getprevious() if olds else None
    for p in olds:
        body.remove(p)
    if not paras:
        paras = [Para([Run("")], 0)]
    for para in paras:
        if isinstance(para, str):
            para = Para([Run(para)], 0)
        sample = styles[min(para.style, len(styles) - 1)].p
        p = etree.Element(A + "p")
        ppr = sample.find(A + "pPr")
        if ppr is not None:
            p.append(copy.deepcopy(ppr))
        ri = bi = 0
        last = None
        for r in para.runs:
            parts = r.text.split("\n")
            for j, part in enumerate(parts):
                if j:
                    br = etree.SubElement(p, A + "br")
                    br.append(_br_rpr(sample, bi, last if last is not None else _run_rpr(sample, ri, r.bold)))
                    bi += 1
                if part or (len(parts) == 1 and r.text == ""):
                    run = etree.SubElement(p, A + "r")
                    last = _run_rpr(sample, ri, r.bold)
                    run.append(last)
                    etree.SubElement(run, A + "t").text = part
                    ri += 1
        end = sample.find(A + "endParaRPr")
        if end is not None:
            p.append(copy.deepcopy(end))
        if prev is None:
            lst = body.find(A + "lstStyle")
            anchor = lst if lst is not None else body.find(A + "bodyPr")
            if anchor is None:
                body.insert(0, p)
            else:
                anchor.addnext(p)
        else:
            prev.addnext(p)
        prev = p


def paras_from_text(text: str) -> list:
    """Plain text to [Para]: one paragraph per line; '**lead:** rest' makes the lead bold; a leading
    '[k]' picks paragraph style k (e.g. '[1] a sub-bullet')."""
    out = []
    for line in text.split("\n"):
        m = re.match(r"\s*\[(\d+)\]\s?(.*)$", line)
        style, line = (int(m.group(1)), m.group(2)) if m else (0, line)
        runs = []
        for k, part in enumerate(re.split(r"\*\*", line)):
            if part:
                runs.append(Run(part, k % 2 == 1))
        out.append(Para(runs or [Run("")], style))
    return out


# ------------------------------------------------------------------------------------------------ tables

def read_table(sh) -> list:
    """The table as rows of cell text (a line break or a new paragraph is "\n")."""
    return [["\n".join("".join(r.text for r in p.runs) for p in read_text(c._tc.txBody)) for c in r.cells]
            for r in sh.table.rows]


def read_table_rich(sh) -> list:
    """The table as rows of cells, each cell a [Para] (with bold runs and paragraph styles kept)."""
    return [[read_text(c._tc.txBody) for c in r.cells] for r in sh.table.rows]


def _cell_set(cell, content) -> None:
    """New content in a cell, in the cell's own formatting: a [Para], or text ('**bold**' and one paragraph per
    line, as paras_from_text)."""
    body = cell._tc.txBody
    styles = text_styles(body)
    if not styles:
        etree.SubElement(body, A + "p")
        styles = text_styles(body)
    paras = paras_from_text(content) if isinstance(content, str) else content
    write_text(body, paras, styles)


def write_table(sh, rows: list, row_styles: Optional[list] = None, col_style: Optional[int] = None) -> None:
    """Fill a table with rows of text. Rows are added or removed as needed: a new row copies the template row
    row_styles[i] (default: the header for row 0, then the body rows in turn, so banding carries on); columns are
    added by copying column col_style (default the last) and the widths rescaled to keep the table's width."""
    tbl = sh.table._tbl
    trs = tbl.findall(A + "tr")
    ncols = max(len(r) for r in rows) if rows else len(tbl.find(A + "tblGrid"))
    _set_columns(tbl, ncols, col_style)
    trs = tbl.findall(A + "tr")
    body = list(range(1, len(trs))) or [0]
    if row_styles is None:
        row_styles = [0] + [body[(i - 1) % len(body)] for i in range(1, len(rows))]
    news = [copy.deepcopy(trs[min(k, len(trs) - 1)]) for k in row_styles]
    for tr in trs:
        tbl.remove(tr)
    for tr in news:
        tbl.append(tr)
    from pptx.table import _Row
    for i, tr in enumerate(news):
        row = _Row(tr, sh.table)
        for j, cell in enumerate(row.cells):
            _cell_set(cell, rows[i][j] if j < len(rows[i]) else "")


def _set_columns(tbl, n: int, col_style: Optional[int]) -> None:
    grid = tbl.find(A + "tblGrid")
    cols = grid.findall(A + "gridCol")
    if n == len(cols):
        return
    total = sum(int(c.get("w")) for c in cols)
    src = len(cols) - 1 if col_style is None else col_style
    trs = tbl.findall(A + "tr")
    while len(grid.findall(A + "gridCol")) < n:
        grid.append(copy.deepcopy(cols[src]))
        for tr in trs:
            tcs = tr.findall(A + "tc")
            tr.append(copy.deepcopy(tcs[min(src, len(tcs) - 1)]))
    while len(grid.findall(A + "gridCol")) > n:
        grid.remove(grid.findall(A + "gridCol")[-1])
        for tr in trs:
            tr.remove(tr.findall(A + "tc")[-1])
    cols = grid.findall(A + "gridCol")
    now = sum(int(c.get("w")) for c in cols)
    for c in cols:
        c.set("w", str(int(int(c.get("w")) * total / now)))


# ------------------------------------------------------------------------------------------------ charts

def read_chart(sh) -> dict:
    """{"categories": [...], "series": {name: [values]}} of a chart."""
    ch = sh.chart
    plot = ch.plots[0]
    return {"categories": [str(c) for c in plot.categories],
            "series": {s.name: list(s.values) for p in ch.plots for s in p.series}}


def write_chart(sh, categories: list, series: dict) -> None:
    """New numbers in a chart, keeping its look (series beyond the original count copy the last one's look)."""
    data = CategoryChartData()
    data.categories = categories
    for name, values in series.items():
        data.add_series(name, values)
    sh.chart.replace_data(data)
    _drop_empty_groups(sh.chart)


def _drop_empty_groups(chart) -> None:
    """A chart drawn as two types (bars and a line) given fewer series than it had: a type left with no series, and
    the axes only it used, are taken out (PowerPoint refuses to open a chart with a type or axes left empty)."""
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
    plot = chart._chartSpace.find(f"{ns}chart/{ns}plotArea")
    if plot is None:
        return
    groups = [el for el in plot if el.tag.endswith("Chart")]
    for g in groups:
        if g.find(f"{ns}ser") is None and len(groups) > 1:
            plot.remove(g)
    used = {a.get("val") for g in plot if g.tag.endswith("Chart") for a in g.findall(f"{ns}axId")}
    for ax in [el for el in plot if el.tag.endswith(("valAx", "catAx", "dateAx", "serAx"))]:
        aid = ax.find(f"{ns}axId")
        if aid is not None and aid.get("val") not in used:
            plot.remove(ax)


# ------------------------------------------------------------------------------------------------ slides

def _clone_part(package, part: Part) -> Part:
    """A copy of a part (and, for a chart, of its own parts: the workbook, style and colour parts)."""
    pattern = re.sub(r"\d+(?=\.\w+$)", "%d", str(part.partname))
    if "%d" not in pattern:
        pattern = pattern.replace(".", "%d.", 1)
    name = package.next_partname(pattern)
    blob = part.blob
    if isinstance(part, ChartPart):
        new = ChartPart.load(name, part.content_type, package, blob)
    else:
        new = Part.load(name, part.content_type, package, blob)
    for rid, rel in list(part.rels.items()):
        if rel.is_external:
            new.rels._rels[rid] = type(rel)(new.rels._base_uri, rid, rel.reltype, rel._target_mode,
                                            rel._target)
        else:
            new.rels._rels[rid] = type(rel)(new.rels._base_uri, rid, rel.reltype, rel._target_mode,
                                            _clone_part(package, rel.target_part))
    return new


def duplicate_slide(prs, slide, index: Optional[int] = None):
    """A copy of a slide (same layout, shapes, background, pictures; charts copied so they can change on their
    own), put at index (default: the end). Returns the new slide."""
    new = prs.slides.add_slide(slide.slide_layout)
    for sh in list(new.shapes):                       # the layout's empty placeholders
        sh._element.getparent().remove(sh._element)
    new_csld = copy.deepcopy(slide._element.find(qn("p:cSld")))
    old_csld = new._element.find(qn("p:cSld"))
    new._element.replace(old_csld, new_csld)
    new.__dict__.pop("shapes", None)                  # python-pptx keeps the old (empty) shape tree otherwise
    for tag in ("p:clrMapOvr", "p:transition", "p:timing"):
        el = slide._element.find(qn(tag))
        mine = new._element.find(qn(tag))
        if mine is not None:
            new._element.remove(mine)
        if el is not None:
            new._element.append(copy.deepcopy(el))
    remap = {}
    for rid, rel in slide.part.rels.items():
        if rel.reltype in (RT.SLIDE_LAYOUT, RT.NOTES_SLIDE):
            continue
        if rel.is_external:
            remap[rid] = new.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
        elif rel.reltype == RT.CHART:
            remap[rid] = new.part.relate_to(_clone_part(prs.part.package, rel.target_part), rel.reltype)
        else:
            remap[rid] = new.part.relate_to(rel.target_part, rel.reltype)
    R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    for el in new._element.iter():
        for att in ("embed", "link", "id", "pict"):
            v = el.get(R + att)
            if v is not None and v in remap:
                el.set(R + att, remap[v])
    if index is not None:
        move_slide(prs, new, index)
    return new


def move_slide(prs, slide, index: int) -> None:
    lst = prs.slides._sldIdLst
    el = next(s for s in lst if s.get(qn("r:id")) and prs.part.related_part(s.get(qn("r:id"))) is slide.part)
    lst.remove(el)
    lst.insert(index, el)


def delete_slide(prs, slide) -> None:
    lst = prs.slides._sldIdLst
    for s in list(lst):
        rid = s.get(qn("r:id"))
        if prs.part.related_part(rid) is slide.part:
            lst.remove(s)
            prs.part.drop_rel(rid)
            return


def keep_slides(prs, order: list) -> list:
    """Keep only the slides at the given 0-based positions, in that order (a position may repeat: the slide is
    copied). Returns the slides in their new order."""
    old = list(prs.slides)
    used, out = set(), []
    for i in order:
        if i in used:
            out.append(duplicate_slide(prs, old[i]))
        else:
            used.add(i)
            out.append(old[i])
    for i, s in enumerate(old):
        if i not in used:
            delete_slide(prs, s)
    for k, s in enumerate(out):
        move_slide(prs, s, k)
    return out


# ------------------------------------------------------------------------------------------------ Format 1 width

OLD_SPAN = (1.04, 12.28)          # where the XPO deck's content sits (inches)
NEW_SPAN = (0.45, 12.88)          # the full slide, with Format 2's margins
FOOTER_TOP = 6.62                 # content stays above the footer rule


def _map(x: float) -> float:
    (a, b), (c, d) = OLD_SPAN, NEW_SPAN
    return c + (x - a) * (d - c) / (b - a)


def _beyond(x: float, w: float) -> bool:
    return x < OLD_SPAN[0] - 0.1 or x + w > OLD_SPAN[1] + 0.1


def designed_full_width(slide) -> bool:
    """A slide whose picture, table or chart already reaches past the old margins (e.g. Output Base): it already
    uses the full slide, so only its title, logo and page number move."""
    return any(role(sh) in (PICTURE, TABLE, CHART) and _beyond(*inches(sh)[::2]) for sh in slide.shapes
               if sh.left is not None and sh.width is not None)


def widen_slide(slide, slide_h: float = 7.5) -> None:
    """Spread a Format 1 slide's content from OLD_SPAN to NEW_SPAN. Text and tables get wider (fonts unchanged);
    pictures keep their shape and grow as far as there is room; the logo and page number keep their size and
    move with their centre; the frame's corner rules stay; a side that already reached past the old margin stays
    where it is."""
    frame_only = designed_full_width(slide)       # still move the title, logo and page number, like every slide
    k = (NEW_SPAN[1] - NEW_SPAN[0]) / (OLD_SPAN[1] - OLD_SPAN[0])
    lo, hi = NEW_SPAN

    def clamp(v):
        return min(max(v, lo), hi)

    for sh in slide.shapes:
        if sh.left is None or sh.width is None:
            continue
        x, y, w, h = inches(sh)
        if x + w < OLD_SPAN[0] - 0.05 or x > OLD_SPAN[1] + 0.3:
            continue
        r = role(sh)
        if frame_only and r not in (TITLE, PAGE) and not is_rule(sh) and not (
                r == FIXED and sh.shape_type == MSO_SHAPE_TYPE.PICTURE):
            continue
        if sh.shape_type == MSO_SHAPE_TYPE.PICTURE or r == PAGE:
            if r in (FIXED, PAGE):
                grow = 1.0
            else:
                grow = max(1.0, min(k, (FOOTER_TOP - y) / h if h else 1.0, (hi - lo) / w if w else 1.0))
            nw, nh = w * grow, h * grow
            cx = _map(x + w / 2)
            left = min(max(cx - nw / 2, lo), hi - nw) if r not in (FIXED, PAGE) else cx - nw / 2
            sh.left, sh.width = Emu(int(left * EMU)), Emu(int(nw * EMU))
            if grow != 1.0:
                sh.height = Emu(int(nh * EMU))
            continue
        left_out, right_out = x < OLD_SPAN[0] - 0.1, x + w > OLD_SPAN[1] + 0.1
        nl = x if left_out else clamp(_map(x))
        nr = x + w if right_out else clamp(_map(x + w))
        sh.left, sh.width = Emu(int(nl * EMU)), Emu(int((nr - nl) * EMU))
        if r == TABLE:
            grid = sh.table._tbl.find(A + "tblGrid")
            cols = grid.findall(A + "gridCol")
            total = sum(int(c.get("w")) for c in cols)
            for c in cols:
                c.set("w", str(int(int(c.get("w")) * sh.width / total)))


def widen(prs) -> None:
    for s in prs.slides:
        if s.slide_layout.name.lower().startswith("title slide"):
            continue
        widen_slide(s, prs.slide_height / EMU)
