"""Results as PowerPoint slides, in the format of a template deck.

The template is any .pptx in the team's format. Its content slides are NOT copied. What is copied:
  - the frame that repeats on most slides (logo, lines and other shapes without text)
  - the title shape itself (its font, size, colour, position and any badge behind it), the subtitle, the
    "Source:" footer and the page number, the slide background
  - the body text style, the panel colour, the table style (header fill, banded rows) and the chart colours
  - the deck's title slide, with the company, bond and date replaced and its other text reused
Colours, fonts and sizes the deck sets in its theme, master or layouts count too (engine/deck_look.py).
Every piece of text is checked against what is behind it, so it is never dark on dark or light on light,
and a last check moves, shrinks or reports anything that spills off the slide or into the title, footer
or logo. Anything the template does not show falls back to a plain default (the CREDIT colours).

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

from . import deck_look as look

FULL, HEADINGS = "Full detail", "Headings only"
DETAILS = [FULL, HEADINGS]
TITLE_SLIDE = "Title slide"
FIXED_SHEETS = ("Terms and sources", "EBITDA", "Company-wide", "Covenant terms")
SOURCE_TEXT = "Source: company filings, your model, Credit Wizard"


# ---------------------------------------------------------------- what is copied from the template

@dataclass
class Style:
    font: str = "Calibri"
    accent: str = "861F41"          # table headers, big numbers, bullets, chart lines
    text: str = "262626"
    muted: str = "7F7F7F"
    panel: str = "F2F2F2"           # stat tiles, banded rows
    header_text: str = "FFFFFF"
    title_size: float = 28.0
    title_box: tuple = (1.05, 0.20, 9.30, 0.58)      # inches: x, y, w, h
    subtitle_size: float = 14.0
    subtitle_y: float = 1.00
    subtitle_h: float = 0.30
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
    frame: list = field(default_factory=list)          # ("picture", blob, box) or ("shape", xml element, box)
    found: list = field(default_factory=list)          # plain words: what was copied
    title_colour: Optional[str] = None                 # the title text (accent when None)
    background: str = "FFFFFF"                         # the colour behind the content
    title_bg: Optional[str] = None                     # the colour behind the title text (its badge, or the slide)
    chart_colours: list = field(default_factory=list)   # the deck's own chart lines
    theme_accents: list = field(default_factory=list)
    clones: dict = field(default_factory=dict)         # "title" / "subtitle" / "source" / "page": (element, pictures)
    slide_bg: Optional[tuple] = None                   # the content slides' own background: (element, pictures)
    title_index: Optional[int] = None                  # the deck's title slide (kept, with its text updated)
    deck_company: str = ""                             # the company the deck's title slide names
    title_layout: str = ""                             # a layout made for title slides
    tally: Counter = field(default_factory=Counter)    # what the checks changed while building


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


def _only_pictures(el) -> bool:
    """True when every link inside an element is a picture (so a copy can carry them)."""
    for node in el.iter():
        for a in node.attrib:
            if a.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}") and \
                    not a.endswith("}embed"):
                return False
    return True


def _most(counter: Counter, default):
    return counter.most_common(1)[0][0] if counter else default


def _ph_type(sh) -> str:
    try:
        return str(sh.placeholder_format.type).split()[0].lower() if sh.is_placeholder else ""
    except (AttributeError, ValueError):
        return ""


def _is_title_ph(sh) -> bool:
    return _ph_type(sh) in ("title", "center_title")


def _overlap(a: tuple, b: tuple) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, h)


def _touches(a: tuple, b: tuple) -> bool:
    """Boxes that cross (a line, with no height, counts when it runs through the other box)."""
    return (min(a[0] + a[2], b[0] + b[2]) > max(a[0], b[0]) and
            min(a[1] + a[3], b[1] + b[3]) >= max(a[1], b[1]))


def _title_slide_index(slides: list, prs, theme) -> Optional[int]:
    """The deck's title slide: the first slide made on a title layout, or a first slide with big type and no
    'Source:' footer."""
    for i, sl in enumerate(slides[:2]):
        if any(_ph_type(sh) == "center_title" for sh in sl.placeholders) or \
                "title slide" in (sl.slide_layout.name or "").lower():
            return i
    if len(slides) < 2:
        return None
    sl = slides[0]
    styles = [look.first_run_style(sh, sl, prs, theme) for sh in sl.shapes]
    big = max((st["size"] for st in styles if st), default=0)
    source = any(sh.has_text_frame and sh.text_frame.text.strip().lower().startswith("source") for sh in sl.shapes)
    return 0 if big >= 30 and not source else None


_SUFFIX = re.compile(r"\b(inc|corp|corporation|co|company|ltd|plc|llc|lp|holdings?|group|sa|nv|ag)\b\.?", re.I)


def _company_key(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", _SUFFIX.sub(" ", (name or "").lower())).split()
    return words[0] if words else ""


def same_company(a: str, b: str) -> bool:
    ka, kb = _company_key(a), _company_key(b)
    return bool(ka) and ka == kb


def _chart_colours(slides: list, theme) -> list:
    out = []
    for sl in slides:
        for sh in sl.shapes:
            if not getattr(sh, "has_chart", False):
                continue
            space = sh.chart._chartSpace
            for ser in space.iter(qn("c:ser")):
                sp = ser.find(qn("c:spPr"))
                if sp is None:
                    continue
                c = look._fill_colour(sp, theme, None, None) or \
                    look._fill_colour(sp.find(qn("a:ln")), theme, None, None)
                if c and c not in out:
                    out.append(c)
    return out


def _brand_colour(slides: list, theme) -> Optional[str]:
    """The deck's own colour: the colour (not black, white or grey) its lines and shapes use most."""
    seen = Counter()
    for sl in slides:
        cm = look.slide_clrmap(sl)
        for sh in sl.shapes:
            ln = sh._element.find(f"{qn('p:spPr')}/{qn('a:ln')}")
            for c in (theme.resolve(ln, cm) if ln is not None else None,
                      look.shape_fill(sh._element, theme, None, cm)):
                if c and look.colourful(c):
                    seen[c] += 1
    return _most(seen, None)


def read_template(data: bytes) -> Style:
    """Work out the format of a template deck (bytes of a .pptx), the way PowerPoint shows it: the colours,
    fonts and sizes a slide inherits from the deck's theme, master and layouts count too."""
    prs = Presentation(io.BytesIO(data))
    theme = look.read_theme(prs)
    s = Style()
    s.slide_w, s.slide_h = Emu(prs.slide_width).inches, Emu(prs.slide_height).inches
    s.footer_box = (s.left, s.slide_h - 0.84, min(8.0, s.slide_w - 2.5), 0.2)
    s.page_box = (s.slide_w - s.left - 1.0, s.slide_h - 0.84, 1.0, 0.3)
    s.title_layout = next((l.name for l in prs.slide_layouts
                           if any(_ph_type(sh) == "center_title" for sh in l.placeholders)), "")
    slides = list(prs.slides)
    if not slides:
        s.layout_name = prs.slide_layouts[0].name if len(prs.slide_layouts) else ""
        s.found.append("The template has no slides, so only its slide size and master are used.")
        return s
    s.layout_name = _most(Counter(sl.slide_layout.name for sl in slides), "")
    s.title_index = _title_slide_index(slides, prs, theme)
    content = [sl for i, sl in enumerate(slides) if i != s.title_index] or slides
    if s.title_index is not None:
        sl = slides[s.title_index]
        named = [(look.first_run_style(sh, sl, prs, theme), sh) for sh in sl.shapes]
        named = [(st["size"], sh.text_frame.text.strip()) for st, sh in named if st]
        s.deck_company = max(named, key=lambda x: x[0])[1].split("\n")[0] if named else ""
        s.found.append(f"Title slide: slide {s.title_index + 1} is kept as the title slide; its company, bond "
                       "and date are replaced and its other text is reused")

    # 1. the frame: shapes without text in the same place on most content slides
    seen, first = Counter(), {}
    for sl in content:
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
    need = max(2, math.ceil(0.5 * len(content))) if len(content) > 1 else 1
    for sig, n in seen.items():
        if n < need:
            continue
        sh = first[sig]
        if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
            try:
                s.frame.append(("picture", sh.image.blob, _inches(sh)))
                s.found.append(f"Picture '{sh.name}' (on {n} of {len(content)} slides)")
            except (AttributeError, ValueError, KeyError):
                pass
        elif not _has_rel(sh._element):
            s.frame.append(("shape", copy.deepcopy(sh._element), _inches(sh)))
            s.found.append(f"Shape '{sh.name}' (on {n} of {len(content)} slides)")

    # 2. title, subtitle, footer, page number, body text (as shown, inherited styles included)
    titles, subs, foots, pages, body, lefts = Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
    src = {}
    for sl in content:
        i = slides.index(sl) + 1
        texts = [sh for sh in sl.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
        sty = {id(sh): look.first_run_style(sh, sl, prs, theme) for sh in texts}
        texts = [sh for sh in texts if sty[id(sh)]]
        top = [sh for sh in texts if Emu(sh.top or 0).inches < 0.2 * s.slide_h]
        title = next((sh for sh in texts if _is_title_ph(sh)), None) or \
            max(top, key=lambda sh: (sty[id(sh)]["size"], -(sh.top or 0)), default=None)
        if title is not None:
            st = sty[id(title)]
            key = (st["font"], st["size"], st["colour"], _inches(title))
            titles[key] += 1
            src.setdefault(("title", key), (sl, title))
        for sh in texts:
            st, (x, y, w, h) = sty[id(sh)], _inches(sh)
            if sh is title:
                continue
            txt = sh.text_frame.text.strip()
            if y > 0.85 * s.slide_h and txt.lower().startswith("source"):
                key = ((x, y, w, max(h, 0.2)), st["size"], st["colour"])
                foots[key] += 1
                src.setdefault(("source", key), (sl, sh))
            elif y > 0.85 * s.slide_h and txt == str(i):
                key = (x, y, w, max(h, 0.25))
                pages[key] += 1
                src.setdefault(("page", key), (sl, sh))
            elif title is not None and 0 < y - Emu(title.top).inches < 1.1 and not st["bold"] and \
                    w > 0.5 * s.slide_w:
                key = (y, st["size"], st["colour"])
                subs[key] += 1
                src.setdefault(("subtitle", key), (sl, sh))
            else:
                if w > 3.0:
                    lefts[x] += 1
                for p in sh.text_frame.paragraphs:
                    for r in p._p.findall(qn("a:r")):
                        t = r.findtext(qn("a:t")) or ""
                        if t.strip():
                            rs = look.run_style(r, p._p, sh._element, sl, prs, theme)
                            body[(rs["size"], rs["colour"])] += len(t)

    def keep_clone(kind, key):
        sl, sh = src[(kind, key)]
        if _only_pictures(sh._element):
            s.clones[kind] = (copy.deepcopy(sh._element), look.related_blobs(sh._element, sl.part))
        return sl, sh

    rep = content[0]
    if titles:
        key = _most(titles, None)
        name, size, colour, box = key
        rep, sh = keep_clone("title", key)
        s.font = name or theme.minor or s.font
        s.title_size, s.title_box, s.title_colour = size, box, colour
        s.layout_name = rep.slide_layout.name
        fill = look.shape_fill(sh._element, theme, rep.part, look.slide_clrmap(rep))
        s.title_bg = fill or look.colour_behind(rep, box, theme, [x for x in rep.shapes if x is not sh])
        s.accent = fill if fill and look.contrast(fill, "FFFFFF") > 1.6 else colour
        s.found.append(f"Title: {s.font} {s.title_size:.0f}pt, colour #{colour}" +
                       (f", on a #{fill} shape" if fill else ""))
    elif theme.minor:
        s.font = theme.minor
    if subs:
        key = _most(subs, None)
        s.subtitle_h = _inches(keep_clone("subtitle", key)[1])[3]
        y, size, colour = key
        s.subtitle_y, s.subtitle_size, s.muted = y, size or s.subtitle_size, colour or s.muted
        s.found.append(f"Subtitle: {s.subtitle_size:.0f}pt, colour #{s.muted}")
    if foots:
        key = _most(foots, None)
        keep_clone("source", key)
        box, size, colour = key
        s.footer_box, s.footer_size = box, size or s.footer_size
        s.found.append(f"'Source:' footer: {s.footer_size:.0f}pt")
    if pages:
        key = _most(pages, None)
        keep_clone("page", key)
        s.page_box = key
        s.found.append("Page number")
    if body:
        sized = Counter({k: v for k, v in body.items() if 11 <= k[0] <= 18})
        size, colour = _most(sized or body, (s.body_size, None))
        s.body_size, s.text = size, colour or s.text
        s.found.append(f"Body text: {s.body_size:.0f}pt, colour #{s.text}")
    bg_el = rep._element.find(f"{qn('p:cSld')}/{qn('p:bg')}")
    if bg_el is not None and _only_pictures(bg_el):
        s.slide_bg = (copy.deepcopy(bg_el), look.related_blobs(bg_el, rep.part))

    # 3. panel colour, table style and chart colours
    fills = Counter()
    for sl in content:
        for sh in sl.shapes:
            if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and not (sh.has_text_frame and sh.text_frame.text.strip()):
                f, (x, y, w, h) = look.shape_fill(sh._element, theme, sl.part, look.slide_clrmap(sl)), _inches(sh)
                if f and f.upper() not in ("FFFFFF", s.accent.upper()) and w * h > 1.0:
                    fills[f] += 1
    panel_found = bool(fills)
    if fills:
        s.panel = _most(fills, s.panel)
        s.found.append(f"Panel colour #{s.panel}")
    for sl in content:
        tbl = next((sh.table for sh in sl.shapes if sh.has_table), None)
        if tbl is None or len(tbl.rows) < 2:
            continue
        cm = look.slide_clrmap(sl)
        cell_fill = lambda c: look._fill_colour(c._tc.tcPr, theme, sl.part, cm)    # noqa: E731
        hf = cell_fill(tbl.cell(0, 0))
        bf = next((f for f in (cell_fill(tbl.cell(i, 0)) for i in range(1, min(5, len(tbl.rows))))
                   if f and f.upper() != "FFFFFF"), None)
        if hf is None and tbl._tbl.find(f"{qn('a:tblPr')}/{qn('a:tableStyleId')}") is not None and theme.accents():
            hf = theme.accents()[0]                      # a built-in table style: header in the first theme colour
            bf = bf or look.mix(hf, "FFFFFF", 0.8)
        if hf:
            s.found.append(f"Table header #{hf}" + (f", banded rows #{bf}" if bf else ""))
            s.accent_table = hf
        if bf:
            s.panel_table = bf
        hr = _first_run(tbl.cell(0, 0))
        if hr is not None and _rgb(hr.font):
            s.header_text = _rgb(hr.font)
        br = _first_run(tbl.cell(1, 0))
        if _size(br):
            s.table_size = min(_size(br), 12.0)
        break
    s.chart_colours, s.theme_accents = _chart_colours(content, theme), theme.accents()
    if s.chart_colours:
        s.found.append("Chart colours from the deck's own charts")
    elif s.theme_accents:
        s.found.append("Chart colours: the title colour, then the deck's theme colours")

    # 4. where content goes
    title_left = s.title_box[0] < 0.2 * s.slide_w
    s.left = s.title_box[0] if title_left or not lefts else max(0.3, _most(lefts, s.title_box[0]))
    s.width = s.slide_w - 2 * s.left
    title_bottom = s.title_box[1] + s.title_box[3]
    if not subs:
        s.subtitle_y, s.subtitle_h = title_bottom + 0.08, 0.3
    s.subtitle_h = min(s.subtitle_h, s.subtitle_size * 1.2 / 72 + 0.1)     # our subtitle is one short line
    s.content_top = max(title_bottom + 0.5, s.subtitle_y + s.subtitle_h + 0.15)
    s.content_bottom = s.footer_box[1] - 0.2
    _avoid_frame(s)
    if not foots or not pages:
        _place_footer(s, footer=not foots, page=not pages)
    s.background = look.colour_behind(rep, (s.left, s.content_top, s.width, s.content_bottom - s.content_top),
                                      theme, [x for x in rep.shapes if not (x.has_text_frame and x.text_frame.text.strip())])
    s.title_bg = s.title_bg or s.background
    dark = look.is_dark(s.background)
    s.found.append(f"Background: #{s.background} ({'dark' if dark else 'light'}), so text is kept "
                   f"{'light' if dark else 'dark'} where it sits on it")
    if not body:
        s.text = "F2F2F2" if dark else s.text
    if not subs:
        s.muted = look.mix(s.text, s.background, 0.35)
    if not panel_found:
        s.panel = look.mix(s.background, "FFFFFF", 0.12) if dark else s.panel
    if not look.colourful(s.accent) or not titles:      # a black or grey title: use the deck's own colour
        brand = _brand_colour(content, theme) or (theme.accents()[0] if theme.accents() else None)
        if brand:
            s.accent = brand
            s.found.append(f"Highlight colour #{brand} (the colour the deck uses most)")
    if look.contrast(s.accent, s.background) < look.GRAPHIC_NEED:
        s.accent = look.readable(s.accent, s.background, look.GRAPHIC_NEED)
    if not s.found:
        s.found.append("Nothing could be read from the template; a plain default format is used.")
    return s


def _place_footer(s: Style, footer: bool = True, page: bool = True) -> None:
    """Our own 'Source:' footer and page number (where the deck has none): under the content, clear of the
    frame's lines and logo at the bottom of the slide."""
    low = [item[2] for item in s.frame if item[2][1] > s.content_bottom - 0.3]
    if not low:
        return
    y = max(b[1] + b[3] for b in low) + 0.06
    if y + 0.22 > s.slide_h:                               # no room under them: just above
        y = min(b[1] for b in low) - 0.28
    x0, x1 = s.left, s.slide_w - s.left
    for b in low:                                          # stop short of a logo on the same line
        if b[3] > 0.05 and b[1] < y + 0.22 and b[1] + b[3] > y and b[0] > s.slide_w / 2:
            x1 = min(x1, b[0] - 0.15)
    if footer:
        s.footer_box = (x0, y, max(2.0, min(8.0, x1 - x0 - 1.2)), 0.2)
        s.content_bottom = min(s.content_bottom, min(b[1] for b in low) - 0.15, y - 0.2)
    if page:
        s.page_box = (x1 - 1.0, y, 1.0, 0.25)


def _avoid_frame(s: Style) -> None:
    """Keep the content area clear of the logo, lines and other frame shapes that reach into it."""
    for item in s.frame:
        x, y, w, h = item[2]
        area = (s.left, s.content_top, s.width, s.content_bottom - s.content_top)
        if not _touches((x, y, w, h), area):
            continue
        mid = s.content_top + (s.content_bottom - s.content_top) / 2
        if w >= 0.6 * s.width or y + h <= s.content_top + 0.35 * area[3] or y >= s.content_bottom - 0.35 * area[3]:
            if y + h / 2 < mid and s.content_bottom - (y + h + 0.12) >= 3.0:
                s.content_top = y + h + 0.12
            elif y + h / 2 >= mid and (y - 0.12) - s.content_top >= 3.0:
                s.content_bottom = y - 0.12
        elif x >= s.left + 0.6 * s.width and x - 0.15 - s.left >= 7.0:
            s.width = x - 0.15 - s.left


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
    headline: str = ""   # the point the slide makes (full presentation, AI-written): Format 1 shows it under the title


# The covenants go on two compact slides ("Covenants: key findings", "Covenant tests and headroom"). These more
# detailed covenant sections stay in the list, unticked, for anyone who wants them.
COVENANT_DETAIL = ("Covenant scorecard", "FCCR", "What the bond lets", "Covenant test:")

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
            default = (not scenario or merge or sheet == scenarios[0]) and sheet != "Terms and sources"
            if title.startswith(COVENANT_DETAIL):   # covered by the two compact covenant slides: unticked
                default = False
            sec = Section(key, name, _short_title(title), "" if merge or not scenario else sheet, [],
                          default=default)
            note = notes.get(f"{sheet} | {title}", [])
            if isinstance(note, dict):
                sec.commentary, sec.row_commentary = list(note.get("lines", [])), list(note.get("per_row", []))
            else:
                sec.commentary = list(note)
            sec.chart = charts.get(title)
            if sec.chart and sec.chart.get("series"):     # a graph switched on: the user wants this slide
                sec.default = True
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
            "per_slide": t.get("rows_per_slide"), "left": bool(t.get("slide_left")),
            "half": t.get("half", ""), "notes": list(t.get("notes") or [])}      # a two-half slide (segments)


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
                                                  for r in t["rows"]],
                                       "beside": bool(t.get("beside"))}))   # in the corner beside the table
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

def _need(size: float, bold: bool) -> float:
    return look.LARGE_NEED if size >= 18 or (bold and size >= 14) else look.TEXT_NEED


def _font(run, style: Style, size: float, colour: str, bold: bool = False, italic: bool = False,
          bg: Optional[str] = None):
    """Set a run's font. The colour is checked against what is behind the text (bg, else the slide
    background) and made darker or lighter just enough to read."""
    run.font.name = style.font
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    want = colour.lstrip("#").upper()
    got = look.readable(want, bg or style.background, _need(size, bold))
    if got != want and look.contrast(want, bg or style.background) < look.LARGE_NEED:
        style.tally["contrast"] += 1                    # counted when it was really hard to read
    run.font.color.rgb = RGBColor.from_string(got)


def _textbox(slide, box, text, style: Style, size, colour, bold=False, align=PP_ALIGN.LEFT,
             anchor=MSO_ANCHOR.TOP, name=None, bg=None):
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
        _font(r, style, size, colour, bold, bg=bg)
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


def _paste(slide, el, pictures: dict, name: Optional[str] = None):
    """Put a copy of a shape element (from the template) on a slide, with the pictures it points to."""
    el = copy.deepcopy(el)
    for node in el.iter():
        rid = node.get(f"{{{look.R}}}embed")
        if rid and rid in pictures:
            _, new = slide.part.get_or_add_image_part(io.BytesIO(pictures[rid]))
            node.set(f"{{{look.R}}}embed", new)
    for c in el.iter(qn("p:cNvPr")):
        c.set("id", str(slide.shapes._next_shape_id))
        if name:
            c.set("name", name)
        for h in list(c):
            c.remove(h)                                  # hyperlinks point to the template's own parts
    slide.shapes._spTree.append(el)
    return slide.shapes[-1]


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


def _background(slide, style: Style):
    """The content slides' own background (when the deck sets one on each slide rather than in the master)."""
    if not style.slide_bg:
        return
    el, pictures = style.slide_bg
    el = copy.deepcopy(el)
    for node in el.iter():
        rid = node.get(f"{{{look.R}}}embed")
        if rid and rid in pictures:
            _, new = slide.part.get_or_add_image_part(io.BytesIO(pictures[rid]))
            node.set(f"{{{look.R}}}embed", new)
    csld = slide._element.find(qn("p:cSld"))
    old = csld.find(qn("p:bg"))
    if old is not None:
        csld.remove(old)
    csld.insert(0, el)


def set_text(shape, text: str) -> list:
    """Replace a shape's text, keeping the look of its first run (font, size, colour, field). Returns the
    run property elements now in the shape."""
    tf = shape.text_frame
    paras = list(tf.paragraphs)
    p0 = paras[0]._p
    for p in paras[1:]:
        p._p.getparent().remove(p._p)
    keep = next((c for c in p0 if look.local(c) in ("r", "fld")), None)
    for c in list(p0):
        if look.local(c) in ("r", "fld", "br") and c is not keep:
            p0.remove(c)
    if keep is None:
        end = p0.find(qn("a:endParaRPr"))
        keep = p0.makeelement(qn("a:r"), {})
        if end is not None:
            rpr = copy.deepcopy(end)
            rpr.tag = qn("a:rPr")
            keep.append(rpr)
            p0.insert(list(p0).index(end), keep)
        else:
            p0.append(keep)
        keep.append(keep.makeelement(qn("a:t"), {}))
    t = keep.find(qn("a:t"))
    if t is None:
        t = keep.makeelement(qn("a:t"), {})
        keep.append(t)
    t.text = text
    rpr = keep.find(qn("a:rPr"))
    return [rpr] if rpr is not None else []


def set_text_p(p, text: str):
    """Replace one paragraph's text, keeping the look of its first run."""
    keep = next((c for c in p._p if look.local(c) in ("r", "fld")), None)
    for c in list(p._p):
        if look.local(c) in ("r", "fld", "br") and c is not keep:
            p._p.remove(c)
    if keep is None:
        p.add_run().text = text
    else:
        keep.find(qn("a:t")).text = text


def _set_runs(shape, size: Optional[float] = None, colour: Optional[str] = None):
    for p in shape.text_frame.paragraphs:
        for r in p._p:
            if look.local(r) in ("r", "fld"):
                rpr = r.find(qn("a:rPr"))
                if rpr is None:
                    rpr = r.makeelement(qn("a:rPr"), {})
                    r.insert(0, rpr)
                if size:
                    rpr.set("sz", str(int(round(size * 100))))
                if colour:
                    for old in [c for c in rpr if look.local(c) in ("solidFill", "gradFill", "noFill")]:
                        rpr.remove(old)
                    fill = rpr.makeelement(qn("a:solidFill"), {})
                    fill.append(fill.makeelement(qn("a:srgbClr"), {"val": colour}))
                    rpr.insert(0, fill)


def _insets(shape) -> tuple:
    tf = shape.text_frame
    return (Emu(tf.margin_left).inches + Emu(tf.margin_right).inches,
            Emu(tf.margin_top).inches + Emu(tf.margin_bottom).inches)


def _fit_size(text: str, w: float, h: float, size: float, low: float) -> float:
    """The largest size (from `size` down to `low`) at which the text fits the box."""
    while size > low:
        lines = sum(_wrapped_lines(part, w, size) for part in str(text).split("\n"))
        if lines * size * 1.2 / 72 <= h + 0.02:
            break
        size -= 0.5
    return max(size, low)


def _put_copy(slide, style: Style, kind: str, text: str, name: str, size: float, colour: Optional[str],
              bg: Optional[str], low: float):
    """The template's own title / subtitle / footer / page number shape, with new text."""
    el, pictures = style.clones[kind]
    sh = _paste(slide, el, pictures, name)
    set_text(sh, text)
    sh.text_frame.word_wrap = True
    x, y, w, h = _inches(sh)
    dw, dh = _insets(sh)
    fit = _fit_size(text, w - dw, h - dh, size, low)
    want = (colour or "").upper()
    got = look.readable(want, bg or style.background, _need(fit, kind == "title")) if want else None
    if got and got != want and look.contrast(want, bg or style.background) < look.LARGE_NEED:
        style.tally["contrast"] += 1
    _set_runs(sh, fit if fit < size else None, got if got and got != want else None)
    if fit < size:
        style.tally["shrunk"] += 1
    return sh


def _new_slide(prs, style: Style, layout, title: str, subtitle: str, page: int):
    slide = prs.slides.add_slide(layout)
    for ph in list(slide.placeholders):
        ph._element.getparent().remove(ph._element)
    _background(slide, style)
    _frame(slide, style)
    title_colour = style.title_colour or style.accent
    if "title" in style.clones:
        _put_copy(slide, style, "title", title, "Title", style.title_size, title_colour, style.title_bg,
                  max(14.0, style.title_size * 0.6))
    else:
        x, y, w, h = style.title_box
        w = max(w, style.width - 1.2)
        size = _fit_size(title, w, h, style.title_size, max(14.0, style.title_size * 0.6))
        _textbox(slide, (x, y, w, h), title, style, size, title_colour, bold=True,
                 anchor=MSO_ANCHOR.BOTTOM, name="Title", bg=style.title_bg)
    if subtitle:
        if "subtitle" in style.clones:
            sh = _put_copy(slide, style, "subtitle", subtitle, "Subtitle", style.subtitle_size, style.muted,
                           None, 9.0)
            sh.text_frame.vertical_anchor = MSO_ANCHOR.TOP
            sh.height = Inches(style.subtitle_h)
        else:
            _textbox(slide, (style.left, style.subtitle_y, style.width, style.subtitle_h), subtitle, style,
                     style.subtitle_size,
                     style.muted, name="Subtitle")
    if "source" in style.clones:
        _put_copy(slide, style, "source", SOURCE_TEXT, "Source", style.footer_size, style.muted, None, 7.0)
    else:
        fx, fy, fw, fh = style.footer_box
        _textbox(slide, (fx, fy, fw, fh), SOURCE_TEXT, style, style.footer_size, style.muted, name="Source")
    if "page" in style.clones:
        _put_copy(slide, style, "page", str(page), "Page number", style.footer_size, None, None, 7.0)
    elif style.page_box:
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
                  italic=small, bg=fill)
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
                align=PP_ALIGN.LEFT if len(texts[i][j]) > 40 or b.data.get("left") else PP_ALIGN.CENTER)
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
        box.text_frame.text = ""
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
            _font(r, style, sz, col, bold, bg=style.panel)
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
        _bullet(p, look.readable(style.accent, style.background, look.GRAPHIC_NEED))
        p.space_after = Pt(6)
        r = p.add_run()
        r.text = label + (": " if value else "")
        _font(r, style, style.body_size, style.text, bold=bool(value))
        if value:
            r2 = p.add_run()
            r2.text = value
            _font(r2, style, style.body_size, style.text)


def stacked_bars(ch, data: dict, text_rgb: str, grid_rgb: str) -> None:
    """A stacked bar chart's look: each kind in its own colour (data["colours"]), a legend on top, a thin grid."""
    ch.has_legend = True
    ch.legend.position = XL_LEGEND_POSITION.TOP
    ch.legend.include_in_layout = False
    ch.legend.font.size = Pt(10)
    ch.legend.font.color.rgb = RGBColor.from_string(text_rgb)
    plot = ch.plots[0]
    plot.gap_width = 60
    plot.overlap = 100
    for s, col in zip(ch.series, data.get("colours") or []):
        s.format.fill.solid()
        s.format.fill.fore_color.rgb = RGBColor.from_string(col.lstrip("#"))
        s.format.line.color.rgb = RGBColor.from_string("FFFFFF")
        s.format.line.width = Pt(0.75)
    for ax in (ch.category_axis, ch.value_axis):
        ax.tick_labels.font.size = Pt(10)
        ax.tick_labels.font.color.rgb = RGBColor.from_string(text_rgb)
    ch.value_axis.tick_labels.number_format = '"$"#,##0"mm"' if data.get("unit", "$mm") == "$mm" else "#,##0"
    ch.value_axis.tick_labels.number_format_is_linked = False
    ch.value_axis.has_major_gridlines = True
    ch.value_axis.major_gridlines.format.line.color.rgb = RGBColor.from_string(grid_rgb)
    ch.category_axis.has_major_gridlines = False


def add_stacked_chart(slide, data: dict, x: float, y: float, w: float, h: float, text_rgb: str = "595959",
                      grid_rgb: str = "E3E3E3"):
    cd = CategoryChartData()
    cd.categories = data["categories"]
    for name, vals in data["series"]:
        cd.add_series(name, vals)
    gf = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, Inches(x), Inches(y), Inches(w), Inches(h), cd)
    gf.name = "Maturity chart"
    stacked_bars(gf.chart, data, text_rgb, grid_rgb)
    return gf


def _draw_chart(slide, style: Style, top: float, data: dict, height: float):
    if data.get("kind") == "stacked":
        bg = style.background
        return add_stacked_chart(slide, data, style.left, top, style.width, height,
                                 look.readable(style.muted, bg), look.mix(bg, style.text, 0.12))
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
        ch.legend.font.color.rgb = RGBColor.from_string(look.readable(style.muted, style.background))
    bg = style.background
    picks = list(style.chart_colours) or [style.accent] + list(style.theme_accents)
    picks += [style.accent, style.muted, style.text, "BF9000"]
    colours = []
    for c in picks:                                      # lines that show on the background, none twice
        c = look.readable(c, bg, look.GRAPHIC_NEED)
        if all(look.contrast(c, o) > 1.25 for o in colours):
            colours.append(c)
    for k, s in enumerate(ch.series):
        col = colours[k % len(colours)]
        s.format.line.color.rgb = RGBColor.from_string(col)
        s.format.line.width = Pt(2.25)
        s.smooth = False
        s.marker.format.fill.solid()
        s.marker.format.fill.fore_color.rgb = RGBColor.from_string(col)
        s.marker.format.line.color.rgb = RGBColor.from_string(col)
    for ax in (ch.category_axis, ch.value_axis):
        ax.tick_labels.font.size = Pt(10)
        ax.tick_labels.font.color.rgb = RGBColor.from_string(look.readable(style.muted, bg))
        ax.format.line.color.rgb = RGBColor.from_string(look.mix(bg, style.text, 0.25))
    ch.value_axis.has_major_gridlines = True
    ch.value_axis.major_gridlines.format.line.color.rgb = RGBColor.from_string(look.mix(bg, style.text, 0.12))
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
    _font(r, style, size + 1.5, style.accent, bold=True, bg=style.panel)
    p.space_after = Pt(4)
    for t in lines:
        p = tf.add_paragraph()
        _bullet(p, look.readable(style.accent, style.panel, look.GRAPHIC_NEED))
        p.space_after = Pt(size * 0.5)
        r = p.add_run()
        r.text = t
        _font(r, style, size, style.text, bg=style.panel)


def _narrow(style: Style) -> Style:
    out = copy.copy(style)
    out.width = round(style.width * SIDE_SHARE, 3)
    return out


def _layout(prs, style: Style):
    return next((l for l in prs.slide_layouts if l.name == style.layout_name), prs.slide_layouts[0])


def _clear(prs, keep=None):
    """Remove the template's slides (all but `keep`)."""
    ids = prs.slides._sldIdLst
    for sid in list(ids):
        if keep is not None and prs.part.related_part(sid.rId) is keep.part:
            continue
        prs.part.drop_rel(sid.rId)
        ids.remove(sid)


def _title_slide(prs, style: Style, layout, company: str, bond: str, when: str):
    """A title slide drawn from scratch, on the deck's title layout when it has one."""
    tl = next((l for l in prs.slide_layouts if l.name == style.title_layout), None) if style.title_layout else None
    if tl is not None:
        slide = prs.slides.add_slide(tl)
        filled = set()
        for ph in list(slide.placeholders):
            kind = _ph_type(ph)
            if kind == "center_title":
                ph.text_frame.text = company
                ph.name = "Company"
                filled.add(kind)
            elif kind == "subtitle":
                ph.text_frame.text = bond
                p = ph.text_frame.add_paragraph()
                p.text = when
                ph.name = "Bond"
                filled.add(kind)
            else:
                ph._element.getparent().remove(ph._element)
        if "center_title" in filled:
            theme = look.read_theme(prs)
            low = max((_inches(sh)[1] + _inches(sh)[3] for sh in slide.placeholders), default=0.68 * style.slide_h)
            y = min(low + 0.25, style.slide_h - 0.8)
            bg = look.colour_behind(slide, (style.left, y, style.width, 0.4), theme)
            _textbox(slide, (style.left, y, style.width, 0.4), RECOMMENDATION, style,
                     max(11.0, style.subtitle_size - 2), style.text, name="Recommendation", bg=bg)
            if "subtitle" not in filled:
                _textbox(slide, (style.left, y - 0.45, style.width, 0.35), f"{bond}  ·  {when}", style,
                         style.subtitle_size, style.muted, name="Bond", bg=bg)
            return slide
        last = prs.slides._sldIdLst[-1]
        prs.part.drop_rel(last.rId)
        prs.slides._sldIdLst.remove(last)
    slide = prs.slides.add_slide(layout)
    for ph in list(slide.placeholders):
        ph._element.getparent().remove(ph._element)
    _background(slide, style)
    _frame(slide, style)
    _textbox(slide, (style.left, 0.28 * style.slide_h, style.width - 1.5, 0.9), company, style,
             max(40.0, style.title_size * 1.6), style.accent, bold=True, anchor=MSO_ANCHOR.BOTTOM, name="Company")
    _textbox(slide, (style.left, 0.28 * style.slide_h + 1.0, style.width - 1.5, 0.9), bond, style,
             min(22.0, style.title_size * 0.8), style.text, name="Bond")
    _textbox(slide, (style.left, 0.68 * style.slide_h, style.width - 1.5, 0.3), when, style,
             style.subtitle_size, style.muted, name="Date")
    _textbox(slide, (style.left, 0.68 * style.slide_h + 0.45, style.width - 0.5, 0.3), RECOMMENDATION, style,
             max(11.0, style.subtitle_size - 2), style.text, name="Recommendation")
    return slide


# ---------------------------------------------------------------- the deck's own title slide, reused

_MONTHS = r"(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(t(ember)?)?|oct(ober)?|" \
          r"nov(ember)?|dec(ember)?)"
DATE = re.compile(rf"\b{_MONTHS}\.?\s+(\d{{1,2}},?\s+)?\d{{4}}\b|\b\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}}\b|"
                  rf"\b(19|20)\d{{2}}-\d{{2}}-\d{{2}}\b|\b\d{{1,2}}/\d{{2}}\b", re.I)
BOND_WORDS = re.compile(r"%|\bnotes?\b|\bbonds?\b|\bdue\b|\bsenior\b|\bsecured\b", re.I)
VIEW = re.compile(r"\b(recommend\w*|buy|hold|sell|outlook|overweight|underweight|market\s*weight)\b", re.I)


def _lines(p):
    """A paragraph's runs, split into the lines that line breaks make."""
    out, cur = [], []
    for c in list(p):
        n = look.local(c)
        if n == "br":
            out.append((cur, c))
            cur = []
        elif n in ("r", "fld"):
            cur.append(c)
    out.append((cur, None))
    return out


def _line_text(runs) -> str:
    return "".join(r.findtext(qn("a:t")) or "" for r in runs)


def _put_line(runs, text: str):
    first = runs[0]
    first.find(qn("a:t")).text = text
    for r in runs[1:]:
        r.getparent().remove(r)


def _reuse_text(sh, same: bool, company: str, deck_company: str, when: str) -> dict:
    """Update one text shape of the deck's title slide, line by line: dates become today's month, the
    deck's company name becomes ours, and, when the deck was about another company, its view (BUY/HOLD/
    SELL...) becomes the blank recommendation line and lines with that company's numbers are dropped."""
    seen = {"date": False, "view": False, "dropped": [], "kept": []}
    for p in list(sh.text_frame.paragraphs):
        for runs, br in _lines(p._p):
            text = _line_text(runs)
            if not runs or not text.strip():
                continue
            new = text
            if deck_company and not same:
                new = re.sub(re.escape(deck_company), company, new, flags=re.I)
            if DATE.search(new):
                new = DATE.sub(when, new, count=1)
                seen["date"] = True
            if VIEW.search(new):
                seen["view"] = True
                if not same:
                    new = RECOMMENDATION
            elif not same and re.search(r"\d", DATE.sub("", new)):
                for r in runs:
                    r.getparent().remove(r)
                if br is not None:
                    br.getparent().remove(br)
                seen["dropped"].append(text.strip())
                continue
            if new != text:
                _put_line(runs, new)
            seen["kept"].append(new.strip())
        if not "".join(c.findtext(qn("a:t")) or "" for c in p._p if look.local(c) in ("r", "fld")).strip() \
                and len(sh.text_frame.paragraphs) > 1:
            p._p.getparent().remove(p._p)
    return seen


def _fill_title_slide(prs, slide, style: Style, company: str, bond: str, when: str) -> list:
    """The deck's own title slide with our company, bond and date; the rest of its text reused. Returns plain
    notes on what was kept and changed."""
    theme = look.read_theme(prs)
    texts = [(sh, look.first_run_style(sh, slide, prs, theme)) for sh in slide.shapes]
    texts = [(sh, st) for sh, st in texts if st]
    notes = []
    if not texts:
        return notes
    same = same_company(style.deck_company, company)
    comp, cst = max(texts, key=lambda x: (x[1]["size"], -(x[0].top or 0)))
    set_text(comp, company)
    comp.name = "Company"
    x, y, w, h = _inches(comp)
    dw, dh = _insets(comp)
    fit = _fit_size(company, w - dw, h - dh, cst["size"], max(18.0, cst["size"] * 0.55))
    if fit < cst["size"]:
        _set_runs(comp, fit)
    seen = {"date": False, "view": False}
    below = sorted([t for t in texts if t[0] is not comp and (t[0].top or 0) >= (comp.top or 0) and
                    t[1]["size"] >= 12 and not VIEW.search(t[0].text_frame.text)], key=lambda t: t[0].top or 0)
    bond_sh = next((sh for sh, _ in below if BOND_WORDS.search(sh.text_frame.text)), None) or \
        next((sh for sh, _ in below if not DATE.search(sh.text_frame.text) and "," not in sh.text_frame.text), None)
    bond_done = not bond
    for sh, st in [t for t in texts if t[0] is not comp]:
        if not bond_done and sh is bond_sh:
            set_text(sh, bond)
            sh.name = "Bond"
            bond_done = True
            continue
        got = _reuse_text(sh, same, company, style.deck_company, when)
        seen["date"] |= got["date"]
        seen["view"] |= got["view"]
        if got["view"] and not same:
            sh.name = "Recommendation"
        notes += [f"Dropped from the title slide (it was about {style.deck_company}): '{d}'" for d in got["dropped"]]
        if not same:
            notes += [f"Reused from the title slide: '{k}'" for k in got["kept"] if k != RECOMMENDATION]
        if not sh.text_frame.text.strip():
            sh._element.getparent().remove(sh._element)
    if not bond_done:                    # a second line under the company name, in the same style
        src_p = comp.text_frame.paragraphs[0]._p
        new_p = copy.deepcopy(src_p)
        src_p.addnext(new_p)
        p = comp.text_frame.paragraphs[1]
        set_text_p(p, bond)
        b_size = max(14.0, round(fit * 0.45))
        for r in p.runs:
            r.font.size = Pt(b_size)
            r.font.bold = False
        need = dh + (_wrapped_lines(company, w - dw, fit) * fit + _wrapped_lines(bond, w - dw, b_size) * b_size)             * 1.2 / 72
        extra = need - h
        if extra > 0.02:                 # make room: the box grows and the text under it moves down
            bottom = y + h
            comp.height = Inches(need)
            for sh in slide.shapes:
                if sh is not comp and _inches(sh)[1] >= bottom - 0.1 and _inches(sh)[1] + extra + 0.3 < style.slide_h:
                    sh.top = Inches(_inches(sh)[1] + extra)
    if not same:                    # pictures that are not the deck's logo belong to the other company
        logos = {item[1] for item in style.frame if item[0] == "picture"}
        for sh in list(slide.shapes):
            if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                try:
                    mine = sh.image.blob in logos
                except (AttributeError, ValueError, KeyError):
                    mine = False
                if not mine and _inches(sh)[2] * _inches(sh)[3] > 0.8:
                    notes.append(f"Removed a picture from the title slide (it showed {style.deck_company})")
                    sh._element.getparent().remove(sh._element)
    for ph in list(slide.placeholders):                 # empty boxes would show "Click to add text"
        if ph.has_text_frame and not ph.text_frame.text.strip():
            ph._element.getparent().remove(ph._element)
    low = max((_inches(sh)[1] + _inches(sh)[3] for sh in slide.shapes if sh.has_text_frame and
               sh.text_frame.text.strip()), default=0.6 * style.slide_h)
    align = comp.text_frame.paragraphs[0].alignment
    if align is None and (_ph_type(comp) == "center_title" or abs(x + w / 2 - style.slide_w / 2) < 0.3):
        align = PP_ALIGN.CENTER
    adds = ([("Date", when)] if not seen["date"] else []) + \
        ([("Recommendation", RECOMMENDATION)] if not seen["view"] else [])
    font_from = next((st for sh, st in texts if sh is not comp and sh.name != "Bond"), cst)
    for name, text in adds:
        y = min(low + 0.15, style.slide_h - 0.45)
        box = (x, y, w, 0.3) if align == PP_ALIGN.CENTER else             (x + Emu(comp.text_frame.margin_left).inches, y,
             style.slide_w - x - Emu(comp.text_frame.margin_left).inches - 0.5, 0.3)
        bg = look.colour_behind(slide, box, theme)
        size = max(11.0, min(16.0, font_from["size"]))
        _textbox(slide, box, text, style, size, font_from["colour"], name=name, bg=bg,
                 align=PP_ALIGN.CENTER if align == PP_ALIGN.CENTER else PP_ALIGN.LEFT)
        low = y + 0.35
    if same:
        notes.append(f"The deck is about {company}, so its title slide text is kept as it is")
    return notes


# ---------------------------------------------------------------- the check after building

OURS = ("Title", "Subtitle", "Source", "Page number", "Results table", "Stat tile", "Main points", "Trend chart",
        "Commentary", "Company", "Bond", "Date", "Recommendation")
CONTENT = ("Results table", "Stat tile", "Main points", "Trend chart", "Commentary panel")
PROTECTED = ("Title", "Subtitle", "Source", "Page number")
WHAT = {"Results table": "the table", "Stat tile": "a number box", "Main points": "the main points",
        "Trend chart": "the chart", "Commentary panel": "the commentary", "Title": "the title",
        "Subtitle": "the subtitle", "Source": "the 'Source:' footer", "Page number": "the page number"}


def _what(name: str) -> str:
    return next((v for k, v in WHAT.items() if name.startswith(k)), "the logo or a frame shape")


def _text_need(sh) -> float:
    """Inches of height the text of a shape needs, wrapped to its width."""
    x, y, w, h = _inches(sh)
    dw, dh = _insets(sh)
    need = dh
    paras = list(sh.text_frame.paragraphs)
    for p in paras:
        size = next((r.font.size.pt for r in p.runs if r.font.size), 12.0)
        text = "".join(r.text for r in p.runs)
        need += _wrapped_lines(text or " ", max(0.3, w - dw - (0.22 if p._p.find(f"{qn('a:pPr')}/{qn('a:buChar')}")
                                                             is not None else 0)), size) * size * 1.2 / 72
        if p.space_after is not None and p is not paras[-1]:
            need += p.space_after.pt / 72
    return need


def _room(sh) -> float:
    """The height text can use: the box, but never less than one line (a one-line footer always fits)."""
    size = next((r.font.size.pt for p in sh.text_frame.paragraphs for r in p.runs if r.font.size), 12.0)
    return max(_inches(sh)[3], _insets(sh)[1] + size * 1.2 / 72)


def _shrink(sh, low: float = 8.0) -> bool:
    """Make the text smaller, half a point at a time, until it fits its box (not below `low`)."""
    h = _room(sh)
    for _ in range(40):
        if _text_need(sh) <= h + 0.03:
            return True
        sizes = [r.font.size.pt for p in sh.text_frame.paragraphs for r in p.runs if r.font.size]
        if not sizes or min(sizes) - 0.5 < low:
            return False
        for p in sh.text_frame.paragraphs:
            for r in p.runs:
                if r.font.size:
                    r.font.size = Pt(r.font.size.pt - 0.5)
    return _text_need(sh) <= h + 0.03


def _explicit(rpr) -> Optional[str]:
    if rpr is None:
        return None
    c = rpr.find(f"{qn('a:solidFill')}/{qn('a:srgbClr')}")
    return c.get("val") if c is not None else None


def _recolour(runs_parent, bg: str, style: Style, shape_el=None, slide=None, prs=None, theme=None):
    """Every run readable on bg. A run with no colour of its own is checked with the colour it inherits from
    the deck (when shape_el, slide, prs and theme are given)."""
    for r in runs_parent.iter(qn("a:r")):
        if not (r.findtext(qn("a:t")) or "").strip():
            continue
        rpr = r.find(qn("a:rPr"))
        fg = _explicit(rpr)
        size = int(rpr.get("sz", "0")) / 100 if rpr is not None and rpr.get("sz") else None
        bold = rpr is not None and rpr.get("b") == "1"
        if (not fg or not size) and shape_el is not None and theme is not None:
            st = look.run_style(r, r.getparent(), shape_el, slide, prs, theme)
            fg, size, bold = fg or st["colour"], size or st["size"], bold or st["bold"]
        if not fg:
            continue
        size = size or 12.0
        good = look.readable(fg, bg, _need(size, bold))
        if good == fg.upper():
            continue
        if rpr is None:
            rpr = r.makeelement(qn("a:rPr"), {})
            r.insert(0, rpr)
        for old in [c for c in rpr if look.local(c) in ("solidFill", "gradFill", "noFill")]:
            rpr.remove(old)
        fill = rpr.makeelement(qn("a:solidFill"), {})
        fill.append(fill.makeelement(qn("a:srgbClr"), {"val": good}))
        rpr.insert(0, fill)
        if look.contrast(fg, bg) < look.LARGE_NEED:
            style.tally["contrast"] += 1


def _behind(sh, shapes: list, style: Style) -> str:
    """The colour behind a shape's text: its own fill, else the last filled shape under it, else the slide."""
    own = _fill_rgb(sh)
    if own:
        return own
    if sh.name == "Title" and style.title_bg:
        return style.title_bg
    box = _inches(sh)
    area = max(box[2] * box[3], 1e-6)
    colour = style.background
    for other in shapes:
        if other is sh:
            break
        f = _fill_rgb(other)
        if f and _overlap(_inches(other), box) >= 0.5 * area:
            colour = f
    return colour


def check_deck(prs, style: Style, title_slides=()) -> list:
    """Look over every slide made: move anything off the edge back on, shrink text that spills out of its
    box, re-check every text colour against what is behind it, and list anything that runs into the
    title, the footer or the logo. Returns plain notes; what was fixed is counted in style.tally."""
    warn = []
    W, H = style.slide_w, style.slide_h
    theme = look.read_theme(prs)
    for n, slide in enumerate(prs.slides, 1):
        shapes = list(slide.shapes)
        if any(slide.part is t.part for t in title_slides):        # title slides: the deck's own text
            for sh in shapes:
                if sh.has_text_frame and sh.text_frame.text.strip():
                    bg = look.colour_behind(slide, _inches(sh), theme, [x for x in shapes if x is not sh])
                    _recolour(sh.text_frame._txBody, bg, style, sh._element, slide, prs, theme)
            continue
        ours = [sh for sh in shapes if sh.name.startswith(OURS)]
        for sh in ours:                                          # 1. on the slide
            x, y, w, h = _inches(sh)
            nx, ny = min(max(0.0, x), max(0.0, W - w)), min(max(0.0, y), max(0.0, H - h))
            if (nx, ny) != (x, y):
                sh.left, sh.top = Inches(nx), Inches(ny)
                style.tally["moved"] += 1
        for sh in ours:                                          # 2. text fits its box
            if not sh.has_text_frame or not sh.text_frame.text.strip() or sh.name.startswith(("Stat tile",)):
                continue
            if _text_need(sh) > _room(sh) + 0.03:
                if _shrink(sh, 9.0 if not sh.name.startswith(("Source", "Page")) else 7.0):
                    style.tally["shrunk"] += 1
                else:
                    warn.append(f"Slide {n}: the text in {_what(sh.name)} may not fit its box. "
                                "Check it in PowerPoint.")
        for sh in ours:                                          # 3. readable on what is behind it
            if sh.has_text_frame:
                _recolour(sh.text_frame._txBody, _behind(sh, shapes, style), style, sh._element, slide, prs,
                          theme)
            elif getattr(sh, "has_table", False):
                for row in sh.table.rows:
                    for cell in row.cells:
                        _recolour(cell._tc, _fill_rgb(cell) or style.background, style)
        guards = [sh for sh in shapes if sh.name.startswith(PROTECTED)] + \
            [sh for sh in shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE and not sh.name.startswith(OURS)]
        for c in (sh for sh in ours if sh.name.startswith(CONTENT)):     # 4. clear of the title, footer, logo
            for g in guards:
                if g is not c and _overlap(_inches(c), _inches(g)) > 0.04:
                    warn.append(f"Slide {n}: {_what(c.name)} runs into {_what(g.name)}.")
                    break
    return list(dict.fromkeys(warn))


def build_deck(template: bytes, style: Style, requests: list, palette: dict, company: str, bond: str,
               when: str, report: Optional[list] = None) -> bytes:
    """One .pptx: the requested slides, in order, in the template's format. `report` (a list) gets plain
    notes: what was reused from the deck, what the check fixed and what to look at."""
    prs = Presentation(io.BytesIO(template))
    style = copy.copy(style)
    style.tally = Counter()
    keep = None
    if any(r.section is None for r in requests) and style.title_index is not None and \
            style.title_index < len(prs.slides):
        keep = prs.slides[style.title_index]
    _clear(prs, keep)
    layout = _layout(prs, style)
    page, title_at, notes, made = 0, None, [], []
    for req in requests:
        page += 1
        if req.section is None:
            if keep is not None and title_at is None:
                title_at = len(prs.slides) - 1           # slides made so far (the kept slide is first)
                notes += _fill_title_slide(prs, keep, style, company, bond, when)
            else:
                made.append(_title_slide(prs, style, layout, company, bond, when))
            continue
        page = _section_slides(prs, style, layout, req.section, req.detail, palette, page, req.commentary)
    if keep is not None:
        ids = prs.slides._sldIdLst
        el = ids[0]
        ids.remove(el)
        ids.insert(title_at or 0, el)
    warn = check_deck(prs, style, made + ([keep] if keep is not None else []))
    if report is not None:
        t = style.tally
        report.append(f"Checked {len(prs.slides)} slide{'s' if len(prs.slides) != 1 else ''}.")
        if t["contrast"]:
            report.append(f"Changed {t['contrast']} text colour{'s' if t['contrast'] != 1 else ''} that would have "
                          "been hard to read on what is behind them.")
        if t["shrunk"]:
            report.append(f"Made the text smaller in {t['shrunk']} place{'s' if t['shrunk'] != 1 else ''} so it "
                          "fits its box.")
        if t["moved"]:
            report.append(f"Moved {t['moved']} item{'s' if t['moved'] != 1 else ''} back onto the slide.")
        report.extend(notes)
        report.extend(warn)
        if not warn:
            report.append("Nothing runs off the slide or into the title, the footer or the logo.")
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
