"""What a slide deck looks like underneath the slides.

Most decks do not write colours, fonts and sizes on each slide. They set them once, in the theme (a palette
of colours and two fonts) and in the slide master and layouts that every slide inherits from. This module
reads those, so the app sees the deck the way PowerPoint draws it:
  - the theme colours and fonts
  - the text style a shape really shows (its own setting, else its layout's, else its master's)
  - the colour behind a part of a slide (the background, or a big picture or shape on top of it)
  - the contrast check that keeps text readable: dark text on light colours, light text on dark ones
Nothing company-specific here.
"""

from __future__ import annotations

import colorsys
import io
from typing import Optional

from lxml import etree
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Emu

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
COLOUR_TAGS = ("srgbClr", "schemeClr", "sysClr", "prstClr", "scrgbClr", "hslClr")
PRESET = {"black": "000000", "white": "FFFFFF", "red": "FF0000", "green": "008000", "blue": "0000FF",
          "gray": "808080", "grey": "808080", "darkGray": "A9A9A9", "lightGray": "D3D3D3", "yellow": "FFFF00"}
DEFAULT_MAP = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}
TEXT_NEED, LARGE_NEED, GRAPHIC_NEED = 4.5, 3.0, 3.0      # the usual accessibility contrast levels


def local(el) -> str:
    return etree.QName(el).localname if el is not None and isinstance(el.tag, str) else ""


# ---------------------------------------------------------------- colours

def _hex(r, g, b) -> str:
    return "".join(f"{max(0, min(255, round(v))):02X}" for v in (r, g, b))


def _rgb(h: str) -> tuple:
    h = (h or "000000").lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a: str, b: str, t: float) -> str:
    """a moved a share t of the way to b."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex(*(x + (y - x) * t for x, y in zip(ra, rb)))


def luminance(h: str) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def is_dark(h: str) -> bool:
    """Darker than the middle grey: white text reads better on it than black."""
    return luminance(h) < 0.179


def colourful(h: str) -> bool:
    """A real colour, not black, white or grey."""
    r, g, b = (v / 255 for v in _rgb(h))
    _, light, sat = colorsys.rgb_to_hls(r, g, b)
    return sat > 0.25 and 0.12 < light < 0.88


def readable(fg: str, bg: Optional[str], need: float = TEXT_NEED) -> str:
    """fg as it is if it reads on bg; else fg made darker (on a light bg) or lighter (on a dark bg), keeping its
    hue, just far enough to read."""
    fg = (fg or "000000").lstrip("#").upper()
    if not bg:
        return fg
    bg = bg.lstrip("#").upper()
    if contrast(fg, bg) >= need:
        return fg
    to = "000000" if contrast("000000", bg) >= contrast("FFFFFF", bg) else "FFFFFF"
    for k in range(1, 11):
        c = mix(fg, to, k / 10)
        if contrast(c, bg) >= need:
            return c
    return to


def _apply_mods(h: str, el) -> str:
    r, g, b = (v / 255 for v in _rgb(h))
    for m in el:
        name, val = local(m), m.get("val")
        if val is None:
            continue
        v = int(val) / 100000
        if name in ("lumMod", "lumOff"):
            hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
            ll = ll * v if name == "lumMod" else min(1.0, max(0.0, ll + v))
            r, g, b = colorsys.hls_to_rgb(hh, min(1.0, ll), ss)
        elif name == "tint":
            r, g, b = (c + (1 - c) * (1 - v) for c in (r, g, b))
        elif name == "shade":
            r, g, b = (c * v for c in (r, g, b))
    return _hex(r * 255, g * 255, b * 255)


class Theme:
    def __init__(self, colours: dict, major: str, minor: str, clrmap: dict):
        self.colours, self.major, self.minor, self.clrmap = colours, major, minor, clrmap

    def font(self, typeface: Optional[str]) -> Optional[str]:
        if not typeface:
            return None
        if typeface.startswith("+mj"):
            return self.major
        if typeface.startswith("+mn"):
            return self.minor
        return typeface

    def accents(self) -> list:
        return [self.colours[k] for k in ("accent1", "accent2", "accent3", "accent4", "accent5", "accent6")
                if self.colours.get(k)]

    def resolve(self, el, clrmap: Optional[dict] = None) -> Optional[str]:
        """The colour (hex) of a colour element, or of the first colour inside a fill element."""
        if el is None:
            return None
        if local(el) not in COLOUR_TAGS:
            el = next((c for c in el.iter() if local(c) in COLOUR_TAGS), None)
            if el is None:
                return None
        name, val = local(el), el.get("val") or ""
        base = None
        if name == "srgbClr":
            base = val
        elif name == "sysClr":
            base = el.get("lastClr") or ("FFFFFF" if val == "window" else "000000")
        elif name == "prstClr":
            base = PRESET.get(val)
        elif name == "schemeClr":
            m = dict(self.clrmap)
            m.update(clrmap or {})
            base = self.colours.get(m.get(val, val))
        elif name == "scrgbClr":
            base = _hex(*(int(el.get(k, 0)) / 100000 * 255 for k in ("r", "g", "b")))
        if not base or len(base) != 6:
            return None
        return _apply_mods(base.upper(), el)


def read_theme(prs) -> Theme:
    colours, major, minor = {}, None, None
    master = prs.slide_master
    try:
        root = etree.fromstring(master.part.part_related_by(RT.THEME).blob)
        scheme = root.find(f".//{{{A}}}clrScheme")
        for child in scheme if scheme is not None else []:
            c = next(iter(child), None)
            if c is not None:
                if local(c) == "srgbClr":
                    colours[local(child)] = c.get("val", "").upper()
                elif local(c) == "sysClr":
                    colours[local(child)] = (c.get("lastClr") or
                                             ("FFFFFF" if c.get("val") == "window" else "000000")).upper()
        mj = root.find(f".//{{{A}}}majorFont/{{{A}}}latin")
        mn = root.find(f".//{{{A}}}minorFont/{{{A}}}latin")
        major = mj.get("typeface") if mj is not None else None
        minor = mn.get("typeface") if mn is not None else None
    except (KeyError, ValueError, etree.XMLSyntaxError):
        pass
    cm = master._element.find(qn("p:clrMap"))
    clrmap = dict(cm.attrib) if cm is not None else dict(DEFAULT_MAP)
    return Theme(colours, major or None, minor or None, clrmap)


def slide_clrmap(slide) -> dict:
    """A slide (or layout) can swap the light and dark colours (e.g. a dark title slide)."""
    for el in (slide, getattr(slide, "slide_layout", None)):
        if el is None:
            continue
        o = el._element.find(f"{qn('p:clrMapOvr')}/{{{A}}}overrideClrMapping")
        if o is not None:
            return dict(o.attrib)
    return {}


# ---------------------------------------------------------------- fills and backgrounds

def picture_colour(blob: bytes) -> Optional[str]:
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(blob)).convert("RGBA").resize((24, 24))
        px = [p for p in im.getdata() if p[3] > 30]
        if not px:
            return None
        return _hex(*(sum(p[i] for p in px) / len(px) for i in range(3)))
    except Exception:                                   # SVG, EMF and other formats Pillow cannot open
        return None


def _fill_colour(fill_parent, theme: Theme, part, clrmap) -> Optional[str]:
    """Colour of a spPr / bgPr / tcPr fill: solid, gradient (average), picture (average) or pattern."""
    if fill_parent is None:
        return None
    for f in fill_parent:
        n = local(f)
        if n == "noFill":
            return None
        if n == "solidFill":
            return theme.resolve(f, clrmap)
        if n == "gradFill":
            cs = [theme.resolve(gs, clrmap) for gs in f.iter(f"{{{A}}}gs")]
            cs = [c for c in cs if c]
            if cs:
                rgb = [_rgb(c) for c in cs]
                return _hex(*(sum(x[i] for x in rgb) / len(rgb) for i in range(3)))
        if n == "blipFill" and part is not None:
            blip = f.find(f"{{{A}}}blip")
            rid = blip.get(f"{{{R}}}embed") if blip is not None else None
            try:
                return picture_colour(part.related_part(rid).blob) if rid else None
            except (KeyError, AttributeError):
                return None
        if n == "pattFill":
            return theme.resolve(f.find(f"{{{A}}}fgClr"), clrmap)
    return None


def shape_fill(el, theme: Theme, part=None, clrmap=None) -> Optional[str]:
    """The fill colour of a shape element, also when it comes from the theme style (fillRef)."""
    sp = el.find(qn("p:spPr"))
    if sp is not None:
        if sp.find(f"{{{A}}}noFill") is not None:
            return None
        c = _fill_colour(sp, theme, part, clrmap)
        if c:
            return c
    ref = el.find(f"{qn('p:style')}/{{{A}}}fillRef")
    if ref is not None and ref.get("idx", "0") != "0":
        return theme.resolve(ref, clrmap)
    return None


def _bg_of(obj, theme: Theme, clrmap) -> Optional[str]:
    bg = obj._element.find(f"{qn('p:cSld')}/{qn('p:bg')}")
    if bg is None:
        return None
    pr = bg.find(qn("p:bgPr"))
    if pr is not None:
        return _fill_colour(pr, theme, obj.part, clrmap)
    ref = bg.find(qn("p:bgRef"))
    return theme.resolve(ref, clrmap) if ref is not None else None


def _box(el_shape) -> tuple:
    return tuple(Emu(v or 0).inches for v in (el_shape.left, el_shape.top, el_shape.width, el_shape.height))


def _overlap(a: tuple, b: tuple) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, h)


def colour_behind(slide, box: tuple, theme: Theme, shapes=None) -> str:
    """The colour behind a part of a slide (x, y, w, h in inches): the background, unless a picture or a
    filled shape of the master, the layout or the slide (`shapes`, default: all of the slide's) covers
    most of that part."""
    layout = slide.slide_layout if hasattr(slide, "slide_layout") else None
    master = layout.slide_master if layout is not None else None
    clrmap = slide_clrmap(slide)
    colour = None
    for obj in (slide, layout, master):
        if obj is not None:
            colour = _bg_of(obj, theme, clrmap)
            if colour:
                break
    colour = colour or theme.resolve(etree.fromstring(f'<a:schemeClr xmlns:a="{A}" val="bg1"/>'), clrmap) \
        or "FFFFFF"
    area = max(box[2] * box[3], 1e-6)
    layers = []
    if master is not None and (layout is None or layout._element.get("showMasterSp", "1") != "0"):
        layers.append((master, list(master.shapes)))
    if layout is not None:
        layers.append((layout, list(layout.shapes)))
    layers.append((slide, list(slide.shapes) if shapes is None else list(shapes)))
    for obj, shs in layers:
        for sh in shs:
            if getattr(sh, "is_placeholder", False):
                continue
            if _overlap(_box(sh), box) < 0.5 * area:
                continue
            if sh.shape_type == 13:                    # picture
                try:
                    c = picture_colour(sh.image.blob)
                except (AttributeError, ValueError, KeyError):
                    c = None
            else:
                c = shape_fill(sh._element, theme, obj.part, clrmap)
            colour = c or colour
    return colour.upper()


# ---------------------------------------------------------------- the text style a shape really shows

_TITLE_TYPES = {"title", "ctrTitle"}
_BODY_TYPES = {"body", "subTitle", "obj", ""}


def _ph(el):
    return el.find(f"{qn('p:nvSpPr')}/{qn('p:nvPr')}/{qn('p:ph')}")


def _lvl_def(el, lvl: int):
    """a:defRPr of level lvl in an lstStyle or txStyles element."""
    if el is None:
        return None
    p = el.find(f"{{{A}}}lvl{lvl}pPr")
    return p.find(f"{{{A}}}defRPr") if p is not None else None


def _match_ph(shapes_owner, ph) -> Optional[object]:
    idx, typ = ph.get("idx"), ph.get("type", "")
    found = None
    for sh in shapes_owner.shapes:
        other = _ph(sh._element)
        if other is None:
            continue
        if idx is not None and other.get("idx") == idx:
            return sh._element
        t = other.get("type", "")
        if found is None and (t == typ or ({t, typ} <= _TITLE_TYPES) or (t in _BODY_TYPES and typ in _BODY_TYPES)):
            found = sh._element
    return found


def _chain(shape_el, slide, prs, lvl: int) -> tuple:
    """(rPr-like elements from nearest to furthest, is title, theme fontRef colour element)."""
    out = []
    lst = shape_el.find(f"{qn('p:txBody')}/{{{A}}}lstStyle")
    out.append(_lvl_def(lst, lvl))
    ph = _ph(shape_el)
    is_title = False
    font_ref = None
    layout = getattr(slide, "slide_layout", None)
    master = layout.slide_master if layout is not None else getattr(slide, "slide_master", None)
    if ph is not None:
        typ = ph.get("type", "")
        is_title = typ in _TITLE_TYPES
        for owner in (layout, master):
            if owner is None:
                continue
            m = _match_ph(owner, ph)
            if m is not None:
                out.append(_lvl_def(m.find(f"{qn('p:txBody')}/{{{A}}}lstStyle"), lvl))
        if master is not None:
            styles = master._element.find(qn("p:txStyles"))
            key = "p:titleStyle" if is_title else "p:bodyStyle" if typ in _BODY_TYPES else "p:otherStyle"
            out.append(_lvl_def(styles.find(qn(key)) if styles is not None else None, lvl))
    else:
        font_ref = shape_el.find(f"{qn('p:style')}/{{{A}}}fontRef")
        if prs is not None:
            out.append(_lvl_def(prs.element.find(qn("p:defaultTextStyle")), lvl))
        if master is not None:
            styles = master._element.find(qn("p:txStyles"))
            out.append(_lvl_def(styles.find(qn("p:otherStyle")) if styles is not None else None, lvl))
    return [e for e in out if e is not None], is_title, font_ref


def run_style(run_el, para_el, shape_el, slide, prs, theme: Theme) -> dict:
    """{"size", "colour", "font", "bold"} as PowerPoint shows this run."""
    ppr = para_el.find(f"{{{A}}}pPr") if para_el is not None else None
    lvl = int(ppr.get("lvl", "0")) + 1 if ppr is not None else 1
    chain, is_title, font_ref = _chain(shape_el, slide, prs, lvl)
    rpr = run_el.find(f"{{{A}}}rPr") if run_el is not None else None
    if ppr is not None and ppr.find(f"{{{A}}}defRPr") is not None:
        chain.insert(0, ppr.find(f"{{{A}}}defRPr"))
    if rpr is not None:
        chain.insert(0, rpr)
    clrmap = slide_clrmap(slide)
    size = colour = font = bold = None
    for el in chain:
        if size is None and el.get("sz"):
            size = int(el.get("sz")) / 100
        if bold is None and el.get("b") is not None:
            bold = el.get("b") in ("1", "true")
        if font is None:
            lat = el.find(f"{{{A}}}latin")
            if lat is not None and lat.get("typeface"):
                font = theme.font(lat.get("typeface"))
        if colour is None:
            fill = el.find(f"{{{A}}}solidFill")
            if fill is not None:
                colour = theme.resolve(fill, clrmap)
    if colour is None and font_ref is not None:
        colour = theme.resolve(font_ref, clrmap)
    if font is None and font_ref is not None:
        font = theme.major if font_ref.get("idx") == "major" else theme.minor
    if colour is None:
        colour = theme.resolve(etree.fromstring(f'<a:schemeClr xmlns:a="{A}" val="tx1"/>'), clrmap) or "000000"
    return {"size": size or 18.0, "colour": colour.upper(), "font": font or (theme.major if is_title else theme.minor),
            "bold": bool(bold)}


def first_run_style(shape, slide, prs, theme: Theme) -> Optional[dict]:
    """The style of the first non-empty run (or field) of a shape; None if it has no text."""
    if not getattr(shape, "has_text_frame", False):
        return None
    for p in shape.text_frame.paragraphs:
        for r in p._p:
            if local(r) in ("r", "fld"):
                t = r.find(f"{{{A}}}t")
                if t is not None and (t.text or "").strip():
                    return run_style(r, p._p, shape._element, slide, prs, theme)
    return None


def related_blobs(el, part) -> dict:
    """rId -> picture bytes, for every picture an element points to (so a copy can carry them)."""
    out = {}
    for node in el.iter():
        rid = node.get(f"{{{R}}}embed")
        if rid:
            try:
                out[rid] = part.related_part(rid).blob
            except (KeyError, AttributeError):
                pass
    return out
