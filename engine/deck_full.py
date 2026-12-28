"""The full presentation (Milestone 11 step 3, Choice B): every slide of the chosen format, in its order and look.

Each slide of the format's deck is copied, then:
- its words become slots: the title, every text box, every table cell, every chart. A slot holds the text given for
  it (step 4: written by the AI from the company's documents and the app's numbers, each fact with a source) or,
  until then, a grey "[to write]" in the box's own style. The original deck's text is kept with each slot as the
  example of what goes there and how long it can be.
- pictures (headshots, maps, Bloomberg screens, model pages) become dashed "Paste ... here" boxes of the same size,
  and charts drawn with shapes (bars and labels) become one box each, so no old company's number is left behind.
- the team's own slides (mispricing, peers, relative value, scorecard...) keep their layout, emptied.
- the Credit Wizard slides the user ticked replace the slide on the same topic, or follow it (engine/deck_cw.py
  makes them in the same format).
- the Executive Summary's key terms table is filled from the bond's terms.
Then a "To verify" list closes the appendix: everything left to paste, fill or check.
"""

from __future__ import annotations

import dataclasses
import io
import re
from dataclasses import dataclass
from typing import Callable, Optional

from . import deck_catalog as C
from . import deck_cw as W
from . import deck_formats as F
from . import slides as old

PLACEHOLDER = "[to write]"
SHORT = "[ ]"
GREY = "7F7F7F"
SMALL_PICTURE = 0.3                 # square inches: arrows, ticks and icons stay

# step 3 titles: the topic of each slide (the AI writes the real, specific titles in step 4)
TOPIC = {
    "1": {"business": "Business Overview", "margin_drivers": "Margin Drivers", "industry_structure":
          "Industry Structure", "industry_cycle": "Industry Cycle", "market_factors": "Market Factors",
          "key_event": "Key Event", "key_event_financing": "Financing the Key Event",
          "mispricing": "Mispricing and Fair Spread", "peers": "Peer Comparison", "relative_value": "Relative Value",
          "liquidity": "Liquidity and Maturities", "appendix_segment_build": "Appendix C | Segment Build",
          "appendix_segment_build_2": "Appendix D | Segment Build", "appendix_chart_1": "Appendix H | Company Chart",
          "appendix_chart_2": "Appendix I | Company Chart", "appendix_chart_3": "Appendix J | Company Chart"},
    "2": {"business": "Business Overview", "key_event": "Key Event", "footprint": "Operating Footprint",
          "market": "Market Overview", "share_price": "Share Price Performance", "guidance": "Guidance vs. Actual",
          "price_outlook": "Pricing Outlook", "segment_revenue": "Segmented Revenue Outlook",
          "segment_revenue_2": "Segmented Revenue Outlook", "segment_revenue_3": "Segmented Revenue Outlook",
          "hedging": "Hedging Summary", "hedging_adjustment": "Hedging Adjustment", "ratios": "Ratio Analysis"},
}

# charts drawn with shapes: (shape ids, the box that takes their place). A "Chart to fill" box becomes a chart the
# AI fills ({slide key}.region{n}.chart; its example names the series to give); a box it leaves empty is pasted
REGIONS = {
    ("1", 4): [(range(200, 231), "Chart to fill: revenue and growth by year"),
               (range(300, 332), "Chart to fill: adjusted EBITDA and margin by year"),
               ((9, 12, 120, 6, 10, 13, 14, 15, 17, 18), "Chart to fill: revenue and EBITDA margin by segment")],
    ("1", 5): [(range(9, 24), "Chart to fill: adjusted EBITDA bridge"),
               (range(26, 41), "Chart to fill: adjusted EBITDA margin by year and segment")],
    ("1", 21): [(range(8, 36), "Chart to fill: net debt / EBITDA by year")],
    ("2", 6): [(range(6, 27), "Paste a map of where the company operates here"),
               (range(27, 42), "Paste a detail map here")],
    ("2", 9): [(range(22, 61), "Chart to fill: what the key event delivered")],
    ("2", 16): [(range(11, 80), "Chart to fill: guidance vs. actual by year")],
    ("2", 31): [(range(11, 52), "Chart to fill: debt maturities by year")],
}
CHART_TO_FILL = "Chart to fill: "

# what each chart box shows: the series to give (what the AI reads as the chart's example)
REGION_SERIES = {
    "revenue and growth by year": "Revenue ($mm) | Growth YoY (%); one category per year",
    "adjusted EBITDA and margin by year": "Adj. EBITDA ($mm) | Margin (%); one category per year",
    "revenue and EBITDA margin by segment": "Revenue ($mm) | Adj. EBITDA margin (%); one category per segment",
    "adjusted EBITDA bridge": "EBITDA bridge ($mm); the first category is the start, then each driver (+ or -), "
                              "the last is the end",
    "adjusted EBITDA margin by year and segment": "one series per segment and the total, each a margin (%); one "
                                                 "category per year",
    "net debt / EBITDA by year": "Net debt / EBITDA (x) | Adj. EBITDA / interest (x); one category per year",
    "what the key event delivered": "the numbers the key event changed (for example production, synergies or debt "
                                    "repaid), one series per measure",
    "guidance vs. actual by year": "Guidance | Actual; one category per year",
    "debt maturities by year": "Maturities ($mm); one category per year",
}

# the story slides' pictures: a chart the AI can draw in their place (the example: what the picture showed)
PICTURE_CHARTS = {
    ("1", "key_event"): "Spend ($mm), one category per buyer, the company first (the template: the largest buyers "
                        "at the event's asset auction); or any measure the event moved, by year",
    ("1", "key_event_financing"): "Net debt / EBITDA (x) | Adj. EBITDA / interest (x); one category per year, before "
                                  "and after the event (a P or E after the year marks a projection)",
}

# what each slide's pictures are
PASTE = {
    "output_base": "Paste the model's base case output page here",
    "output_downside": "Paste the model's downside case output page here",
    "appendix_bs": "Paste the model's balance sheet here", "appendix_is": "Paste the model's income statement here",
    "appendix_yas": "Paste the Bloomberg YAS screen here",
    "relative_value": "Paste the relative value chart (Bloomberg) here",
    "liquidity": "Paste the Bloomberg DDIS maturity chart here",
    "management": "Paste photo", "exec_summary": "Paste the company logo here",
    "footprint": "Paste a map here", "hedging_adjustment": "Paste the model page here",
    "segments": "Paste the model's segment analysis here",
    "appendix_segment_build": "Paste the model's segment build here",
    "appendix_segment_build_2": "Paste the model's segment build here",
    "appendix_cost_build": "Paste the model's cost build here",
    "appendix_chart_1": "Paste a chart from the company's presentation that backs the thesis",
    "appendix_chart_2": "Paste a chart from the company's presentation that backs the thesis",
    "appendix_chart_3": "Paste a chart from the company's presentation that backs the thesis",
}

# the old companies' names: a table heading or first column that names them belongs to the old deck
OLD_NAMES = {
    "1": r"\b(XPO|Yellow|FedEx|Old Dominion|Saia|ArcBest|Estes|GXO|RXO|LTL|FTL|R\+L|TFI|ABF|Europe)\b",
    "2": r"\b(SM|Civitas|Chord|Magnolia|Matador|Crescent|Uinta|Permian|Oil|Gas|NGL|WTI|Henry Hub|Ovintiv)\b",
}
OWN_NAME = {"1": r"\bXPO\b", "2": r"\bSM Energy\b|\bSM\b"}      # the format's own company: becomes the new one
KEEP_COLUMNS = re.compile(r"^(category|factor|weight|metric|input|term|item)$", re.I)   # the team's tables keep these
KEEP_FIRST = {"exec_summary", "expected_loss", "ratios", "appendix_snapshot",       # tables whose row names are
              "2:business", "2:capital_structure"}                                  # standard measures ("fmt:key": one format only)
BOND_OR_FIGURE = re.compile(r"\d\.\d|[\u00bc-\u00be\u215b-\u215e]|['\u2019]\d\d\b")   # "7.125", "6\u215e", "'31": an old bond or figure
FIGURE_NOTE = re.compile(r"\s*\([^)]*(\$\s?\d|\d\.\d|\u00d7)[^)]*\)")                  # "(117.1mm \u00d7 $179.92)"
NUMBERING = re.compile(r"^(\d{1,2}|[A-Z])$")                       # numbered circles and map keys stay
RATING = re.compile(r"^(Aaa|Aa\d?|A\d?|Baa\d?|Ba\d?|B\d?|Caa\d?|Ca|C)$")
GENERIC_HEADING = re.compile(r"^(key takeaways?|overall takeaway|commentary|overview|background|experience|"
                             r"selected leaders|site key|risks?|mitigants?|catalyst|when we sell)$", re.I)

# where the Credit Wizard slides go: (title start, {format: slide key}, "replace" or "after")
PLACE = [
    ("Default history:", {"1": "risks", "2": "risks"}, "after"),
    # the standard credit approach's combined slides (engine/deck_standard.py). The fair price and bond terms go
    # into the Executive Summary's key terms table and its "Fair value" line, so they are no slide of their own
    ("Fair Price and Bond Terms", {"1": "exec_summary", "2": "exec_summary"}, "fold"),
    ("Free Cash Flow: Base and Downside", {"1": "downside", "2": "output_downside"}, "after"),
    ("Debt Maturities and Liquidity", {"1": "liquidity", "2": "liquidity"}, "replace"),
    ("Debt Capacity and Recovery", {"1": "liquidity", "2": "liquidity"}, "after"),
    # the fair price sits with the spread slides (Format 1's mispricing slide, Format 2's relative value)
    ("Fair price", {"1": "mispricing", "2": "relative_value"}, "after"),
    ("EBITDA", {"1": "ebitda", "2": "ebitda"}, "replace"),
    ("Covenant", {"1": "covenants", "2": "covenants"}, "replace"),
    ("What the bond lets", {"1": "covenants", "2": "covenants"}, "replace"),
    ("FCCR", {"1": "downside", "2": "output_downside"}, "after"),
    ("Free cash flow", {"1": "downside", "2": "output_downside"}, "after"),
    ("New debt capacity", {"1": "capital_structure", "2": "capital_structure"}, "after"),
    ("Liquidity", {"1": "liquidity", "2": "liquidity"}, "replace"),
    ("Refinancing", {"1": "liquidity", "2": "liquidity"}, "replace"),
    ("Debt maturities", {"1": "liquidity", "2": "liquidity"}, "replace"),
    ("Altman", {"1": "expected_loss", "2": "expected_loss"}, "after"),
    ("Recovery", {"1": "expected_loss", "2": "expected_loss"}, "after"),
    ("Segment Analysis", {"1": "segments", "2": "segment_revenue"}, "replace"),
    ("Revenue Build: All Segments", {"1": "segments", "2": "segment_revenue"}, "replace"),
    ("Revenue Build", {"1": "appendix_segment_build", "2": "segment_revenue"}, "replace"),
    ("Cost Build", {"1": "appendix_segment_build", "2": "segment_revenue"}, "replace"),
    # the pre-made deck's slides from the SEC filings (engine/deck_premake.py)
    ("Income Statement", {"1": "appendix_is", "2": "appendix_is"}, "replace"),
    ("Balance Sheet", {"1": "appendix_bs", "2": "appendix_bs"}, "replace"),
    ("Financial Snapshot", {"1": "appendix_snapshot", "2": "ratios"}, "replace"),
    ("Peer Comparison", {"1": "peers", "2": "peers"}, "replace"),
]
# the standard credit approach's order (the team's feedback on the XPO deck), checked before PLACE: capital
# structure, then maturities and liquidity, then debt capacity and recovery; output downside, then free cash flow,
# then the covenant slides; Expected Loss + Altman Z stays the format's own (no separate Altman slide)
STANDARD_PLACE = [
    ("Default history:", {"1": "risks", "2": "risks"}, "after"),
    ("Debt Maturities and Liquidity", {"1": "capital_structure", "2": "capital_structure"}, "after"),
    ("Debt Capacity and Recovery", {"1": "capital_structure", "2": "capital_structure"}, "after"),
    ("Free Cash Flow: Base and Downside", {"1": "output_downside", "2": "output_downside"}, "after"),
    ("Covenants: key findings", {"1": "output_downside", "2": "output_downside"}, "after"),
    ("Covenant", {"1": "output_downside", "2": "output_downside"}, "after"),
    ("What the bond lets", {"1": "output_downside", "2": "output_downside"}, "after"),
    ("Altman Z-Score and Loan to Value", {"1": "expected_loss", "2": "expected_loss"}, "fold"),
    ("Segment Analysis", {"1": "segments", "2": "segment_revenue"}, "replace"),
    ("Revenue Build: All Segments", {"1": "appendix_segment_build", "2": "appendix"}, {"1": "replace", "2": "after"}),
    ("Cost Build: All Segments", {"1": "appendix_segment_build", "2": "appendix"}, {"1": "replace", "2": "after"}),
]
# the format's slides the standard deck leaves out when their Credit Wizard slides moved elsewhere ({slide: the
# titles that stand in for it}); "mispricing" goes when there is no fair value to show
STANDARD_DROP = {"liquidity": ("Debt Maturities and Liquidity",), "covenants": ("Covenant",)}

# slides covered by another one's Credit Wizard slides (dropped when that one has any)
COVERED = {"1": {"appendix_segment_build_2": "appendix_segment_build",
                 "appendix_cost_build": "appendix_segment_build"},
           "2": {"segment_revenue_2": "segment_revenue", "segment_revenue_3": "segment_revenue"}}

# the key terms table: its row labels and the bond fact each takes
TERM_ROWS = [
    (r"^issuer", "issuer"), (r"security|ranking", "security"), (r"cap(ital)? structure", "capital_structure"),
    (r"^coupon", "coupon"),
    (r"^maturity", "maturity"), (r"amount outstanding|debt issued", "amount"), (r"^issued", "issued"),
    (r"price", "price"), (r"ytw|yield to worst", "ytw"), (r"yield to maturity", "ytm"), (r"^spread", "spread"),
    (r"rating", "ratings"), (r"call", "call"), (r"duration", "duration"), (r"cusip", "cusip"),
    (r"amortization", "amortization"),
]


@dataclass
class Slot:
    """A place on a slide that takes words."""
    id: str                  # "thesis.title", "thesis.103", "risks.44.r2c1", "industry_cycle.12.chart"
    slide: str               # the catalog key
    kind: str                # title | text | cell | chart
    example: str             # the original deck's text there: what kind of words go here, and how many
    owner: str = "ai"        # ai (written in step 4) | user (left for the team)
    kept: bool = False       # a heading or row name that stays as it is unless the AI rewords it
    look: str = ""           # the example with its bold parts marked "**...**" (what the AI is shown)


@dataclass
class Built:
    data: bytes
    slots: list
    verify: list             # (slide title, what to check)
    report: list
    titles: list             # every slide's title, in order
    origins: list = dataclasses.field(default_factory=list)   # each slide's source: (format slide no, "copy" |
                                                              # "title" | "cw"), or None (no slide of its own)


# ------------------------------------------------------------------------------------------------ placing

def place(fmt: str, requests: list, standard: bool = False) -> tuple:
    """({slide key: {"replace": [requests], "after": [requests]}}, [requests with no place]). standard: the
    standard credit approach's order first (STANDARD_PLACE), its slides in that list's order."""
    out, rest = {}, []
    rules = (STANDARD_PLACE if standard else []) + PLACE
    for r in requests:
        if r.section is None:
            continue
        t = r.section.title
        hit = next(((k[fmt], how.get(fmt) if isinstance(how, dict) else how) for start, k, how in rules
                    if t.startswith(start) and fmt in k), None)
        if hit is None:
            rest.append(r)
            continue
        if hit[1] == "fold":                 # its content goes into the slide's own boxes (key terms, fair value)
            continue
        out.setdefault(hit[0], {"replace": [], "after": []})[hit[1]].append(r)
    if standard:
        def rank(r):
            return next((i for i, (start, _, _) in enumerate(STANDARD_PLACE) if r.section.title.startswith(start)),
                        len(STANDARD_PLACE))
        for v in out.values():
            v["after"].sort(key=rank)                    # stable: slides of one kind keep their order
    return out, rest


def _retitle(fmt: str, key: str, r) -> object:
    """A Credit Wizard slide's title in the deck's own naming."""
    t = r.section.title
    if fmt == "1" and key == "segments":
        t = "Segment Analysis"
    elif fmt == "1" and key in ("appendix_segment_build", "appendix_bs", "appendix_is", "appendix_snapshot"):
        t = "Appendix C | " + t                          # lettered in order at the end
    elif fmt == "2" and key in ("appendix_bs", "appendix_is"):
        t = "Appendix: " + t
    elif fmt == "2" and key == "segment_revenue":
        m = re.match(r"(Revenue|Cost) Build: (.+?)( \(downside\))?$", t)
        if m:
            what = "Segmented Revenue Outlook" if m.group(1) == "Revenue" else "Segment Cost Outlook"
            t = f"{what} ({m.group(2)}){m.group(3) or ''}"
    return dataclasses.replace(r, section=dataclasses.replace(r.section, title=t))


# ------------------------------------------------------------------------------------------------ slots

def _grey(sh) -> None:
    W._colour_runs(sh._element, GREY)


def _body_style(ex: list) -> int:
    """The look most lines of a box have (after its first line): plain lines take it."""
    rest = [p.style for p in ex[1:] if "".join(r.text for r in p.runs).strip()] or [p.style for p in ex] or [0]
    return max(set(rest), key=rest.count)


def _marked(target) -> str:
    """A box's or cell's text as the AI is shown it: bold parts marked '**...**', and lines in a look other than
    the body's (a sub-heading, a note) marked '[k] '."""
    ex = F.read_text(target)
    body = _body_style(ex)
    lines = []
    for i, p in enumerate(ex):
        line = ""
        for r in p.runs:
            line += f"**{r.text}**" if r.bold and r.text.strip() else r.text
        line = line.replace("****", "")
        if p.style != body and line.strip():
            line = f"[{p.style}] " + line
        lines.append(line)
    return "\n".join(lines)


def _paras_like(text: str, target) -> list:
    """Text to paragraphs in the target's own looks: a line starting '[k] ' takes look k, the first line takes the
    look of the example's first line, the others the body look; '**bold**' parts are bold; a line with no '**'
    takes the look of the body text (so it is not set bold just because the example starts with a bold lead-in)."""
    ex = F.read_text(target)
    seq = [p.style for p in ex] or [0]
    body_style = _body_style(ex) if ex else 0
    n_styles = max(seq) + 1
    body = {}
    for p in ex:
        runs = [r for r in p.runs if r.text.strip()]
        if runs and p.style not in body:
            mixed = len({bool(r.bold) for r in runs}) > 1
            body[p.style] = bool(runs[-1].bold) if mixed else None
    out = []
    for i, line in enumerate(str(text).split("\n")):
        para = F.paras_from_text(line)[0]
        if re.match(r"\s*\[\d+\]", line):
            style = min(para.style, n_styles - 1)
        else:
            style = seq[0] if i == 0 else body_style
        if "**" in line:
            runs = para.runs
        else:
            runs = [F.Run(r.text, body.get(style)) for r in para.runs]
        out.append(F.Para(runs, style))
    return out


def _write(sh, text: str, placeholder: bool) -> None:
    before = _lines_high(sh)
    F.write_text(sh, _paras_like(text, sh), F.text_styles(sh))
    if placeholder:
        _grey(sh)
    if NO_CALL_YET in str(text):                      # the call's banner, before the team has made it
        _shrink(sh, before, title=True)
    elif text and not placeholder:
        _shrink(sh, before)


def _size_of(sh, para) -> float:
    """The points a paragraph is set in: its own, else its box's, else the layout's or master's for a title."""
    A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    for r in para.runs:
        if r.font.size:
            return r.font.size.pt
    where = [sh._element]
    if sh.is_placeholder:
        kind = sh.placeholder_format.type
        layout = sh.part.slide_layout
        for holder in (layout, layout.slide_master):
            where += [p._element for p in holder.placeholders if p.placeholder_format.type == kind]
        if str(kind).startswith(("TITLE", "CENTER_TITLE")):
            where += list(layout.slide_master._element.iter("{http://schemas.openxmlformats.org/presentationml/2006/main}titleStyle"))
    for el in where:
        for lvl in el.iter(f"{A}lvl1pPr"):
            d = lvl.find(f"{A}defRPr")
            if d is not None and d.get("sz"):
                return int(d.get("sz")) / 100
    return 18.0


def _lines_high(sh, scale: float = 1.0) -> tuple:
    """(how high a box's words stand in inches, whether a word is wider than the box), at a scale of their size."""
    room = max(0.3, F.inches(sh)[2] - 0.2)
    high, broken = 0.0, False
    for p in sh.text_frame.paragraphs:
        size = _size_of(sh, p) * scale
        line, lines = 0.0, 1
        for w in p.text.split():
            wide = old._text_in(w + " ", size)
            broken = broken or wide > room * 1.08
            if line and line + wide > room:
                line, lines = 0.0, lines + 1
            line += wide
        high += lines * size * 1.2 / 72
    return high, broken


def _one_line(sh) -> float:
    """The scale at which a title (a wide, bold typeface) stays on one line."""
    room = max(0.3, F.inches(sh)[2] - 0.2)
    wide = max((1.2 * old._text_in(p.text, _size_of(sh, p)) for p in sh.text_frame.paragraphs), default=0.0)
    return 1.0 if wide <= room else max(0.6, room / wide)


def _shrink(sh, before: tuple, title: bool = False) -> None:
    """Words that don't fit their box are set smaller (PowerPoint's own "shrink text on overflow"): a long answer in a
    box whose example was a short figure ran over the boxes below it."""
    room = max(F.inches(sh)[3] - 0.06, before[0])
    scale = _one_line(sh) if title else 1.0
    while scale > 0.45:
        high, broken = _lines_high(sh, scale)
        if high <= room and not (broken and not before[1]):
            break
        scale -= 0.05
    if scale > 0.97:
        return
    body = sh.text_frame._txBody.bodyPr
    for child in list(body):
        if child.tag.endswith(("}noAutofit", "}normAutofit", "}spAutoFit")):
            body.remove(child)
    from pptx.oxml import parse_xml
    fit = parse_xml('<a:normAutofit xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                    f'fontScale="{round(scale * 100) * 1000}"/>')
    warp = [c for c in body if c.tag.endswith("}prstTxWarp")]
    if warp:
        warp[0].addnext(fit)
    else:
        body.insert(0, fit)


def _placeholder(example: str) -> str:
    """'[to write]' for a long example, '[ ]' for a short one; a short figure over a caption ("4.58x" over "FCCR,
    LTM") gets one of each, so the big figure line is not filled by a long placeholder."""
    lines = [ln for ln in example.strip().split("\n") if ln.strip()]
    if len(lines) > 1 and len(lines[0].strip()) <= 8:
        return SHORT + "\n" + PLACEHOLDER
    return PLACEHOLDER if len(example.strip()) > 8 else SHORT


def _what_to_write(example: str, fmt: str = "1") -> str:
    """A box nobody wrote: what goes in it, from the format's own example: its lead-in ("Ownership: ...") when that
    names no company and holds no figure, so no old company's words stay on the slide; never a bare
    '[to write]'."""
    ph = _placeholder(example)
    if ph != PLACEHOLDER:
        return ph
    first = " ".join(example.strip().split("\n")[0].split())
    m = re.match(r"^([^:]{3,40}):", first)
    lead = m.group(1).strip() if m else ""
    if lead and not (re.search(OLD_NAMES[fmt], lead) or re.search(OWN_NAME[fmt], lead) or re.search(r"\d", lead)
                     or re.search(r"\b[A-Z]{2,5}\b", lead)):
        return f"[to write: {lead}: ...]"
    words = len(example.split())
    return f"[to write: about {max(5, round(words, -1) or words)} words]"


def _set_cell(cell, text: str) -> None:
    F._cell_set(cell, _paras_like(text, cell._tc.txBody))


def _clear_cell(cell) -> None:
    for p in cell.text_frame.paragraphs:
        for r in p.runs:
            r.text = ""


def _union(shapes: list) -> tuple:
    """The box around shapes, kept on the slide and above the footer."""
    boxes = [F.inches(sh) for sh in shapes]
    x0, y0 = max(0.3, min(b[0] for b in boxes)), max(0.9, min(b[1] for b in boxes))
    x1, y1 = min(13.03, max(b[0] + b[2] for b in boxes)), min(F.FOOTER_TOP - 0.05, max(b[1] + b[3] for b in boxes))
    return x0, y0, x1 - x0, y1 - y0


def _clear_of(slide, box: tuple) -> tuple:
    """A paste box made smaller where the old picture ran under a table or text (its empty margin did)."""
    x, y, w, h = box
    for sh in slide.shapes:
        if sh.left is None or sh.width is None or F.role(sh) not in (F.TABLE, F.TEXT, F.CHART):
            continue
        a, b, c, d = F.inches(sh)
        if a < x + w and a + c > x and b < y + h and b + d > y:
            if b > y + 0.3:
                h = min(h, b - y - 0.05)
            elif a > x + 0.3:
                w = min(w, a - x - 0.05)
    return x, y, w, h


# The formats' own industry measures: names only a trucker (1) or an oil and gas producer (2) would use. They stay for
# a company of that industry (one the format itself names, or whose name says so).
INDUSTRY_ROWS = {"1": re.compile(r"\bcwt\b|tonnage|shipments? per|cargo claims|\bOR (guide|delivered)\b", re.I),
                 "2": re.compile(r"daily production|proved developed|\bPD reserves|full-cycle|^E&P debt", re.I)}
INDUSTRY_NAMES = {"1": r"freight|truck|logistic|transport|express|\blines?\b",
                  "2": r"energy|petrol|\boil\b|\bgas\b|resources|exploration|operating"}


def _of_industry(fmt: str, company: str) -> bool:
    return bool(re.search(f"{OLD_NAMES[fmt]}|{INDUSTRY_NAMES[fmt]}", company, re.I))


def _label(text: str, fmt: str, company: str, numbers: bool = False, heading: bool = False) -> Optional[str]:
    """A table heading or row name as it can stay (the format's own company renamed), or None when it belongs to
    the old deck: it names another old company or an old bond ("XPO 7.125 '31"), or it is a number (numbers=True:
    numbers may stay, e.g. weights). An old figure in brackets goes: "Market cap (117.1mm x $179.92)" -> "Market cap".
    A heading with no digits stays however short ("$M")."""
    t = FIGURE_NOTE.sub("", text.strip()).strip()
    if not t:
        return ""
    a_number = len(re.findall(r"[A-Za-z]", t)) < 3 and not (heading and not re.search(r"\d", t))
    if (re.search(OLD_NAMES[fmt], re.sub(OWN_NAME[fmt], "", t)) or (BOND_OR_FIGURE.search(t) and not a_number)
            or (a_number and not numbers)):
        return None
    if fmt in INDUSTRY_ROWS and INDUSTRY_ROWS[fmt].search(t) and not _of_industry(fmt, company):
        return re.sub(r"^OR ", "Margin ", t) if t.startswith("OR ") else "[industry KPI]"
    return re.sub(OWN_NAME[fmt], company, t)


def _filled(sh) -> bool:
    """The shape shows a fill: its own, or one from its theme style."""
    if sh.fill.type == 1:
        return True
    ref = sh._element.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}fillRef")
    return sh.fill.type is None and ref is not None and ref.get("idx", "0") != "0"


def _drop_chart_notes(s, boxes: list) -> None:
    """Labels, lines and bands drawn over an emptied chart ("COVID crash", a dashed marker) go with its data."""
    for bx, by, bw, bh in boxes:
        for sh in list(s.shapes):
            if getattr(sh, "has_chart", False) and sh.has_chart or getattr(sh, "has_table", False) and sh.has_table:
                continue
            if sh.shape_type == 13 or (sh.has_text_frame and F.text_of(sh).strip()):
                continue                                       # pictures and boxes still to fill stay
            x, y, w, h = F.inches(sh)
            if x >= bx - 0.05 and y >= by - 0.6 and x + w <= bx + bw + 0.05 and y + h <= by + bh + 0.3:
                sh._element.getparent().remove(sh._element)


# ------------------------------------------------------------------------------------------------ the call

REC_BOX = re.compile(r"\s*(?:Recommendation:\s*)?(BUY|HOLD|SELL)\b", re.I)


NO_CALL_YET = "[BUY / HOLD / SELL]"


def rec_text(example: str, call: str, fair: str = "", ytw: str = "") -> str:
    """The recommendation box with the team's call and the bond's yield: Format 1's "BUY   Fair value ..." keeps its
    layout; Format 2's "Recommendation: Buy" takes the call. No call yet: it says where to pick it."""
    m = REC_BOX.match(example)
    word = m.group(1)
    said = (call.upper() if word.isupper() else call.capitalize()) if call else NO_CALL_YET
    rest = example[m.end(1):]
    if re.search(r"fair value", rest, re.I):
        rest = "   Fair value" + (" " + fair if fair else ": " + PLACEHOLDER)
        rest += "   YTW " + (ytw or "[fill in]")
    elif not rest.strip():                          # Format 2's "Recommendation: Buy": the yield joins it
        rest = ("   |   Fair value " + (fair or "[fill in]") if fair else "") \
            + "   |   YTW " + (ytw or "[fill in]")
    return example[:m.start(1)] + said + rest


def _cover_call(slide, call: str) -> None:
    for sh in slide.shapes:
        if not sh.has_text_frame:
            continue
        for para in sh.text_frame.paragraphs:
            if para.runs and "".join(r.text for r in para.runs).startswith("Recommendation: [fill in]"):
                para.runs[0].text = f"Recommendation: {call.capitalize()}"
                for r in para.runs[1:]:
                    r.text = ""


# ------------------------------------------------------------------------------------------------ new charts
# A chart the AI gives for a box drawn with shapes, or for a story slide's picture: drawn in the deck's colours, in
# the look of the format's own charts (bars with their values inside, no gridlines or value axis, a ratio or margin
# as a line above the bars, a projection shaded, the company's own bar highlighted against grey peers).

CHART_COLOURS = {"1": ("861F41", "E5751F", "7F7F7F", "F4B183"), "2": ("7B2841", "D97D3A", "7F7F7F", "C9A3AE")}
SHADE = {"1": "E3B8C5", "2": "DDBFC7"}             # a projection's bar
GREY, INK, AXIS = "C8C8C8", "404040", "BFBFBF"
LINE_ON_BARS, AXIS_TEXT = "EFEAE4", "7F7F7F"         # an off-white line: seen on maroon bars and (dark-rimmed) on white
CHART_FONT = "Georgia"
RATE = re.compile(r"%|margin|growth|yoy|\bOR\b|operating ratio|yield", re.I)
TIMES = re.compile(r"\(x\)|/\s*(adj\.?\s*)?ebitda|/\s*interest|leverage|coverage|multiple", re.I)
LINE_KIND = re.compile(RATE.pattern + r"|coverage|/\s*interest", re.I)    # drawn as a line beside bars
PROJECTED = re.compile(r"\d{2}\s*[PE]$|\b(?:proj|est|guid)", re.I)


DOWNSIDE_CHART = "Adj. EBITDA, base vs. downside ($mm)"
APP_CHARTS = {"downside": DOWNSIDE_CHART}       # slide key -> the app's own chart for the format's chart there


def downside_chart(result) -> Optional[dict]:
    """The team's Adj. EBITDA, base case against downside case, in $mm, from the last actual year through the
    projections: for the format's downside slide when the AI gave no chart. None without both cases."""
    from .ebitda import CREDIT
    sc = getattr(result, "scenarios", None) or []
    base = next((x for x in sc if x.kind == "base"), None)
    down = next((x for x in sc if x.kind == "downside"), None)
    if base is None or down is None:
        return None
    keys = [k for k in base.pdata if k != "LTM" and k in down.pdata]
    actual = [k for k in keys if k.endswith("A")]
    keys = actual[-1:] + [k for k in keys if k.endswith("P")]

    def mm(x, k):
        v = x.pdata[k].ebitda.get(CREDIT)
        return None if v is None else round(v / 1000.0)
    if len(keys) < 2:
        return None
    return {"categories": [k[:4] for k in keys], "series": {base.name: [mm(base, k) for k in keys],
                                           down.name: [mm(down, k) for k in keys]}}


def _chart_given(given) -> bool:
    return isinstance(given, dict) and bool(given.get("categories")) and bool(given.get("series"))


def _number_format(name: str, values: list) -> str:
    if RATE.search(name):
        return '0.0"%"'
    if TIMES.search(name):                                 # a ratio prints as the source gives it: 3.00x, 2.01x
        two = any(v is not None and abs(round(v * 100) - round(v * 10) * 10) > 0 for v in values)
        return '0.00"x"' if two else '0.0"x"'
    big = max([abs(v) for v in values if v is not None] or [0]) >= 100
    money = "$" in name
    return ('"$"' if money else "") + ("#,##0" if big else "#,##0.0")


def _labels(series, fmt_code: str, colour: str, pos, bold: bool = True, size: float = 10) -> None:
    from pptx.util import Pt
    dl = series.data_labels if hasattr(series, "data_labels") else None
    if dl is None:
        return
    dl.show_value = True
    dl.number_format = fmt_code
    dl.number_format_is_linked = False
    dl.position = pos
    dl.font.size = Pt(size)
    dl.font.bold = bold
    dl.font.name = CHART_FONT
    dl.font.color.rgb = W.RGBColor.from_string(colour)


def _axes_look(chart, show_values: bool = False) -> None:
    from pptx.util import Pt
    from pptx.enum.chart import XL_TICK_MARK
    from pptx.chart.axis import ValueAxis
    ca = chart.category_axis
    va = ValueAxis(chart._chartSpace.findall(f".//{W.C_NS}valAx")[0])     # the bars' axis, not a line's own
    ca.tick_labels.font.size = Pt(10)
    ca.tick_labels.font.name = CHART_FONT
    ca.tick_labels.font.color.rgb = W.RGBColor.from_string(INK)
    ca.format.line.color.rgb = W.RGBColor.from_string(AXIS)
    ca.major_tick_mark = XL_TICK_MARK.NONE
    ca.has_major_gridlines = False
    va.has_major_gridlines = False
    va.has_minor_gridlines = False
    va.visible = show_values
    va.major_tick_mark = XL_TICK_MARK.NONE
    if show_values:
        va.tick_labels.number_format = "#,##0"
        va.tick_labels.number_format_is_linked = False
        va.tick_labels.font.size = Pt(9)
        va.tick_labels.font.name = CHART_FONT
        va.tick_labels.font.color.rgb = W.RGBColor.from_string(AXIS_TEXT)
        va.format.line.color.rgb = W.RGBColor.from_string(AXIS)


def _legend(chart, n: int, height: float = 3.0) -> None:
    from pptx.util import Pt
    from pptx.enum.chart import XL_LEGEND_POSITION
    chart.has_legend = n > 1
    if n > 1:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM      # below the chart, never on the bars
        chart.legend.include_in_layout = False
        _plot_room(chart, 0.06, bottom=min(0.34, max(0.22, 0.75 / height)))   # the year labels, then the legend
        chart.legend.font.size = Pt(10)
        chart.legend.font.name = CHART_FONT
        chart.legend.font.color.rgb = W.RGBColor.from_string(INK)


def _plot_room(chart, top: float, bottom: float = 0.14) -> None:
    """Fix the plot area's place (a share of the chart from the top), so the legend never sits on the plot."""
    from lxml import etree
    ns = W.C_NS
    plot = chart._chartSpace.find(f"{ns}chart/{ns}plotArea")
    old = plot.find(ns + "layout")
    if old is not None:
        plot.remove(old)
    lay = etree.fromstring(
        f'<c:layout xmlns:c="{ns[1:-1]}"><c:manualLayout><c:layoutTarget val="inner"/><c:xMode val="edge"/>'
        f'<c:yMode val="edge"/><c:x val="0.03"/><c:y val="{top:g}"/><c:w val="0.94"/><c:h val="{1 - bottom - top:g}"/>'
        f'</c:manualLayout></c:layout>')
    plot.insert(0, lay)


def _fill(fmt_obj, colour: str) -> None:
    fmt_obj.fill.solid()
    fmt_obj.fill.fore_color.rgb = W.RGBColor.from_string(colour)
    fmt_obj.line.fill.background()


def new_chart(fmt: str, slide, box: tuple, data: dict, what: str = ""):
    """Draw the chart the AI gave in a box (x, y, w, h in inches): bars, bars with a line, a bridge, or horizontal bars
    for named categories (the first, the company, highlighted)."""
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
    from pptx.util import Inches, Pt
    x, y, w, h = box
    cats = [str(c) for c in data["categories"]]
    series = [(str(k), [None if v is None else float(v) for v in vals]) for k, vals in dict(data["series"]).items()]
    colours = CHART_COLOURS.get(fmt, CHART_COLOURS["1"])
    yearly = any(re.search(r"\d", c) for c in cats)
    bridge = "bridge" in (what + " " + " ".join(n for n, _ in series)).lower() and len(series) == 1 and len(cats) >= 3
    rates = [i for i, (n, _) in enumerate(series) if LINE_KIND.search(n)]
    combo = len(series) == 2 and len(rates) == 1 and not bridge
    cd = CategoryChartData()
    cd.categories = cats
    if bridge:
        name, vals = series[0]
        vals = [v or 0.0 for v in vals]
        base, up, down, total, level = [], [], [], [], 0.0
        for i, v in enumerate(vals):
            if i == 0 or i == len(vals) - 1:
                base.append(None); up.append(None); down.append(None); total.append(v); level = v
            else:
                lo = level + min(v, 0.0)
                base.append(lo); up.append(v if v >= 0 else None); down.append(-v if v < 0 else None)
                total.append(None); level += v
        for n, vv in (("base", base), ("Increase", up), ("Decrease", down), (name, total)):
            cd.add_series(n, vv)
        kind = XL_CHART_TYPE.COLUMN_STACKED
    else:
        for n, vv in series:
            cd.add_series(n, vv)
        kind = XL_CHART_TYPE.COLUMN_CLUSTERED if yearly or combo else XL_CHART_TYPE.BAR_CLUSTERED
    if combo:
        yearly = True                                       # bars with a line read across, whatever the categories
    gf = slide.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), cd)
    gf.name = "Chart"
    ch = gf.chart
    ch.font.name = CHART_FONT
    ch.font.size = Pt(10)
    title = str(data.get("title") or "").strip()
    ch.has_title = bool(title)
    if title:
        ch.chart_title.text_frame.text = title
        r = ch.chart_title.text_frame.paragraphs[0].runs[0]
        r.font.size, r.font.bold, r.font.name = Pt(12), True, CHART_FONT
        r.font.color.rgb = W.RGBColor.from_string(colours[0])
    plot = ch.plots[0]
    plot.gap_width = 60 if yearly else 45
    if bridge:
        plot.overlap = 100
        s_base, s_up, s_down, s_tot = plot.series
        s_base.format.fill.background()
        s_base.format.line.fill.background()
        code = _number_format(series[0][0], vals)
        for sr, col in ((s_up, colours[1]), (s_down, colours[2]), (s_tot, colours[0])):
            _fill(sr.format, col)
            _labels(sr, ('"-"' + code) if sr is s_down else code, "FFFFFF" if sr is s_tot else INK,
                    XL_LABEL_POSITION.INSIDE_END if sr is s_tot else XL_LABEL_POSITION.INSIDE_BASE)
        _axes_look(ch)
        ch.has_legend = False
        return gf
    if combo:
        _to_combo(ch, rates[0])
    bars = [p for p in ch.plots][0]
    for k, sr in enumerate(bars.series):
        name = sr.name
        vals = dict(series)[name]
        col = colours[k % len(colours)]
        _fill(sr.format, col)
        if not yearly and len(bars.series) == 1:            # peers in grey, the first (the company) highlighted
            for i in range(1, len(cats)):
                _fill(sr.points[i].format, GREY)
        if yearly and len(bars.series) == 1:
            for i, c in enumerate(cats):
                if PROJECTED.search(c):
                    _fill(sr.points[i].format, SHADE.get(fmt, SHADE["1"]) if k == 0 else GREY)
        inside = yearly and len(bars.series) == 1
        crowded = len(cats) > 7 or len(bars.series) > 1          # narrow bars: smaller labels, no "$", so they fit
        code = _number_format(name, vals)
        if crowded:
            code = code.replace('"$"', "").replace("$", "")
        _labels(sr, code, "FFFFFF" if inside else INK,
                XL_LABEL_POSITION.INSIDE_END if inside else XL_LABEL_POSITION.OUTSIDE_END,
                size=(8 if crowded else 10) if inside else (8 if crowded else 9))
    if not yearly:
        ch.category_axis.reverse_order = True               # the first category on top
    if combo:
        line = ch.plots[1]
        sr = line.series[0]
        sr.smooth = False
        sr.format.line.color.rgb = W.RGBColor.from_string(LINE_ON_BARS)   # shows on maroon bars and on white
        sr.format.line.width = Pt(2.5)
        sr.marker.style = 8                                  # circle
        sr.marker.size = 8
        sr.marker.format.fill.solid()
        sr.marker.format.fill.fore_color.rgb = W.RGBColor.from_string(LINE_ON_BARS)
        sr.marker.format.line.color.rgb = W.RGBColor.from_string(INK)    # a dark rim: the points read on white
        sr.marker.format.line.width = Pt(1.25)
        _labels(sr, _number_format(sr.name, dict(series)[sr.name]), INK, XL_LABEL_POSITION.ABOVE, size=10)
        _stack_line_above(ch, [v for v in dict(series)[bars.series[0].name] if v is not None],
                          [v for v in dict(series)[sr.name] if v is not None])
    elif yearly:                                            # room above the tallest bar for its value
        tops = [v for _, vals in series for v in vals if v is not None]
        if tops and max(tops) > 0:
            ax = ch._chartSpace.findall(f".//{W.C_NS}valAx")[0]
            _scale(ax, min(0.0, min(tops)), max(tops) * (1.12 if len(series) == 1 else 1.3))
    _axes_look(ch, show_values=yearly)                   # a y-axis on charts by year
    _legend(ch, len(series), h)
    return gf


def _to_combo(chart, idx: int) -> None:
    """Move series idx of a bar chart to a line on its own (hidden) axis: bars with a line, as in the format's charts."""
    from lxml import etree
    ns = W.C_NS
    plot = chart._chartSpace.find(f"{ns}chart/{ns}plotArea")
    bar = plot.find(f"{ns}barChart")
    ser = bar.findall(f"{ns}ser")[idx]
    bar.remove(ser)
    for tag in ("invertIfNegative", "shape"):
        for el in ser.findall(ns + tag):
            ser.remove(el)
    line = etree.SubElement(plot, ns + "lineChart")
    plot.remove(line)
    bar.addnext(line)
    etree.SubElement(line, ns + "grouping").set("val", "standard")
    etree.SubElement(line, ns + "varyColors").set("val", "0")
    line.append(ser)
    etree.SubElement(ser, ns + "smooth").set("val", "0")
    etree.SubElement(line, ns + "marker").set("val", "1")
    etree.SubElement(line, ns + "axId").set("val", "50050")
    etree.SubElement(line, ns + "axId").set("val", "50051")
    last_ax = [el for el in plot if el.tag.endswith(("catAx", "valAx", "dateAx"))][-1]
    cat = etree.fromstring(
        f'<c:catAx xmlns:c="{ns[1:-1]}"><c:axId val="50050"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
        f'<c:delete val="1"/><c:axPos val="b"/><c:majorTickMark val="none"/><c:minorTickMark val="none"/>'
        f'<c:tickLblPos val="none"/><c:crossAx val="50051"/><c:crosses val="autoZero"/></c:catAx>')
    val = etree.fromstring(
        f'<c:valAx xmlns:c="{ns[1:-1]}"><c:axId val="50051"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
        f'<c:delete val="0"/><c:axPos val="r"/><c:numFmt formatCode="General" sourceLinked="0"/>'
        f'<c:majorTickMark val="none"/><c:minorTickMark val="none"/><c:tickLblPos val="none"/>'
        f'<c:spPr><a:ln xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:noFill/></a:ln></c:spPr>'
        f'<c:crossAx val="50050"/><c:crosses val="max"/><c:crossBetween val="between"/></c:valAx>')
    last_ax.addnext(cat)
    cat.addnext(val)


def _scale(ax, lo: float, hi: float) -> None:
    ns = W.C_NS
    from lxml import etree
    sc = ax.find(ns + "scaling")
    if sc.find(ns + "orientation") is None:
        sc.insert(0, etree.Element(ns + "orientation", val="minMax"))
    for t in ("max", "min"):
        for el in sc.findall(ns + t):
            sc.remove(el)
    etree.SubElement(sc, ns + "max").set("val", f"{hi:g}")
    etree.SubElement(sc, ns + "min").set("val", f"{lo:g}")


def _stack_line_above(chart, bars: list, line: list) -> None:
    """Scale the axes so the bars use the lower part of the chart and the line runs above them."""
    ns = W.C_NS
    axes = chart._chartSpace.findall(f".//{ns}valAx")
    scale = _scale
    if bars and len(axes) >= 2:
        top = max(bars)
        scale(axes[0], min(0.0, min(bars)), top * 2.0 if top > 0 else 1.0)
    if line and len(axes) >= 2:
        lo, hi = min(line), max(line)
        span = max(hi - lo, abs(hi) * 0.15, 1e-6)
        scale(axes[1], lo - span * 2.6, hi + span * 1.2)      # room for the labels and the legend above


def _blank_slide(fmt: str, spec: C.SlideSpec, s, texts: dict, slots: list, verify: list, title: str,
                 company: str, call: str = "", charts: Optional[dict] = None, fair: str = "",
                 ytw: str = "") -> None:
    """Turn a copy of the format's slide into its slots, paste boxes and emptied tables."""
    owner = "user" if spec.fill in (C.USER,) else "ai"
    roles = F.slide_roles(s, fixes={k[2]: v for k, v in F.ROLE_FIXES.items() if k[:2] == (fmt, spec.no)})
    by_id = {sh.shape_id: sh for sh in s.shapes}
    gone = set()
    region = 0
    for ids, label in REGIONS.get((fmt, spec.no), []):
        shapes = [by_id[i] for i in ids if i in by_id]
        if not shapes:
            continue
        x, y, w, h = _union(shapes)
        for sh in shapes:
            sh._element.getparent().remove(sh._element)
            gone.add(sh.shape_id)
        if label.startswith(CHART_TO_FILL):
            region += 1
            what = label[len(CHART_TO_FILL):]
            sid_ = f"{spec.key}.region{region}.chart"
            slots.append(Slot(sid_, spec.key, "chart", REGION_SERIES.get(what, what), owner))
            if _chart_given(texts.get(sid_)):
                new_chart(fmt, s, (x, y, w, h), texts[sid_], what)
                continue
        W.paste_box(s, x, y, w, h, label)
        verify.append((title, label + "."))
    pasted = 0
    emptied = []
    for sid, _, role in roles:
        if sid in gone:
            continue
        sh = by_id[sid]
        example = F.text_of(sh)
        if role == F.TITLE:
            sid_ = f"{spec.key}.title"
            slots.append(Slot(sid_, spec.key, "title", example, owner))
            given = texts.get(sid_)
            if "\n" in example.strip():                     # a title over a subtitle: each line keeps its look
                _write(sh, given or f"{title}\n{PLACEHOLDER}", False)
            else:
                before = _lines_high(sh)
                W._plain(sh, given or title)
                _shrink(sh, before, title=F.inches(sh)[3] < 2.1 * _size_of(sh, sh.text_frame.paragraphs[0]) * 1.2 / 72)
        elif role == F.TEXT:
            ex = example.strip()
            if GENERIC_HEADING.match(ex) or (NUMBERING.match(ex) and not (owner == "user" and RATING.match(ex))):
                continue
            sid_ = f"{spec.key}.{sid}"
            slots.append(Slot(sid_, spec.key, "text", example, owner, look=_marked(sh)))
            given = texts.get(sid_)
            if given is None and spec.key == "exec_summary" and REC_BOX.match(example):
                given = rec_text(example, call, fair, ytw)
            if given is not None:
                _write(sh, given, False)
            elif owner == "user":
                _write(sh, "", False)
                if RATING.match(example.strip()):                         # a score badge: its old colour goes,
                    box = F.inches(sh)                                     # on the text or on the shape under it
                    for other in [sh] + [o for o in s.shapes if o.shape_id != sh.shape_id and not
                                         (o.has_text_frame and F.text_of(o).strip())]:
                        if other is sh or all(abs(a - b) < 0.06 for a, b in zip(F.inches(other), box)):
                            if _filled(other):
                                other.fill.solid()
                                other.fill.fore_color.rgb = W.RGBColor.from_string("D9D9D9")
            else:
                _write(sh, _what_to_write(example, fmt), True)
        elif role == F.TABLE:
            _blank_table(fmt, spec, sh, texts, slots, owner, company)
        elif role == F.CHART:
            sid_ = f"{spec.key}.{sid}.chart"
            old_series = F.read_chart(sh)["series"]
            slots.append(Slot(sid_, spec.key, "chart", " | ".join(old_series), owner))
            given = texts.get(sid_)
            if not _chart_given(given):                   # the AI gave none: the app's own numbers, where it has them
                given = (charts or {}).get(APP_CHARTS.get(spec.key, ""))
            if isinstance(given, dict) and given.get("categories") and given.get("series"):
                F.write_chart(sh, list(given["categories"]), dict(given["series"]))
                W.clean_chart(sh.chart, len(given["series"]))
            else:
                n = max(1, len(old_series))
                F.write_chart(sh, ["", "", "", ""], {f"Series {k + 1}": [None] * 4 for k in range(n)})
                W.clean_chart(sh.chart, n)
                emptied.append(F.inches(sh))
                verify.append((title, "A chart to fill (right-click, Edit Data)."))
        elif role == F.PICTURE:
            x, y, w, h = F.inches(sh)
            if w * h < SMALL_PICTURE:
                continue
            sh._element.getparent().remove(sh._element)
            x, y, w, h = _clear_of(s, (x, y, w, h))
            if (fmt, spec.key) in PICTURE_CHARTS:                 # a story slide: a chart can take the picture's place
                sid_ = f"{spec.key}.pic{sid}.chart"
                slots.append(Slot(sid_, spec.key, "chart", PICTURE_CHARTS[(fmt, spec.key)], owner))
                if _chart_given(texts.get(sid_)):
                    new_chart(fmt, s, (x, y, w, h), texts[sid_], "")
                    continue
            W.paste_box(s, x, y, w, h, PASTE.get(spec.key, "Paste the picture here"))
            pasted += 1
    _drop_chart_notes(s, emptied)
    if pasted:
        verify.append((title, f"{pasted} picture{'s' if pasted != 1 else ''} to paste."))
    if owner == "user":
        what = (spec.note or "this slide").split(":")[0].rstrip(".")
        verify.append((title, f"For the team: {what[0].lower() + what[1:]}."))


def _blank_table(fmt: str, spec: C.SlideSpec, sh, texts: dict, slots: list, owner: str, company: str) -> None:
    """Empty a table, keeping its headings and, in the team's tables and tables of standard measures, its row
    names and the Category / Factor / Weight columns: the layout stays, the old company's facts go."""
    rows = list(sh.table.rows)
    heads = [c.text.strip() for c in rows[0].cells]
    keep_cols = {ci for ci, h in enumerate(heads) if KEEP_COLUMNS.match(h)} if owner == "user" else set()
    if owner == "user" or spec.key in KEEP_FIRST or f"{fmt}:{spec.key}" in KEEP_FIRST:
        keep_cols.add(0)
    for ri, row in enumerate(rows):
        for ci, cell in enumerate(row.cells):
            if ri == 0 or ci in keep_cols:
                kept = _label(cell.text, fmt, company, numbers=ri > 0 and ci > 0 and owner == "user", heading=ri == 0)
                if kept is not None:                         # stays, unless the AI words it for this company
                    sid_ = f"{spec.key}.{sh.shape_id}.r{ri}c{ci}"
                    slots.append(Slot(sid_, spec.key, "cell", cell.text, owner, kept=True,
                                      look=_marked(cell._tc.txBody)))
                    if sid_ in texts or kept != cell.text.strip():
                        _set_cell(cell, texts.get(sid_, kept))
                    continue
            sid_ = f"{spec.key}.{sh.shape_id}.r{ri}c{ci}"
            slots.append(Slot(sid_, spec.key, "cell", cell.text, owner, look=_marked(cell._tc.txBody)))
            if sid_ in texts:
                _set_cell(cell, texts[sid_])
            else:
                _clear_cell(cell)
                if owner == "user" and ri > 0 and re.search(r"rating|score", heads[ci], re.I) and cell.text == "":
                    cell.fill.solid()                            # the old company's rating colour goes too
                    cell.fill.fore_color.rgb = W.RGBColor.from_string("D9D9D9")


def _fill_terms(s, facts: dict, verify: list, title: str) -> None:
    """The Executive Summary's key terms table, from the bond's terms."""
    for sh in s.shapes:
        if not getattr(sh, "has_table", False) or not sh.has_table:
            continue
        rows = list(sh.table.rows)
        labels = [r.cells[0].text.strip() for r in rows]
        if not any(lb.lower().startswith("issuer") for lb in labels):
            continue
        missing = []
        for r, lb in zip(rows, labels):
            key = next((k for pat, k in TERM_ROWS if re.search(pat, lb, re.I)), None)
            if key is None or len(r.cells) < 2:
                continue
            value = facts.get(key)
            _set_cell(r.cells[1], value if value else "[fill in]")
            if not value:
                missing.append(lb)
        if missing:
            verify.append((title, "Key terms to fill in: " + ", ".join(missing) + "."))


# ------------------------------------------------------------------------------------------------ building

def _title_of(slide) -> str:
    for sh in slide.shapes:
        if sh.name == "Title" or F.role(sh) == F.TITLE:
            return F.text_of(sh).strip()
    return ""


def _letters(slides: list) -> None:
    """Appendix slides lettered A, B, C... in their order."""
    n = 0
    for s in slides:
        for sh in s.shapes:
            if sh.has_text_frame and re.match(r"^Appendix [A-Z] \|", F.text_of(sh).strip()):
                t = F.text_of(sh).strip()
                W._plain(sh, f"Appendix {chr(65 + n)} |" + t.split("|", 1)[1])
                n += 1
                break


def _pages(slides: list) -> None:
    for k, s in enumerate(slides, 1):
        for sh in s.shapes:
            if sh.has_text_frame and F.role(sh) == F.PAGE:
                W._plain(sh, str(k))


def _verify_section(verify: list) -> old.Section:
    rows = [{"label": t, "formula": "", "cls": "", "cells": [{"text": what, "color": "", "under": ""}]}
            for t, what in verify]
    table = {"sheet": "To verify", "title": "To verify", "first": "Slide", "columns": ["What to check"],
             "rows": rows}
    return old.Section("to verify", "To verify", "Appendix | To verify", "", [table], commentary=[])


def short_name(company: str) -> str:
    """'XPO, Inc.' -> 'XPO'; 'SM Energy Company' -> 'SM Energy'."""
    t = re.split(r",", company)[0]
    t = re.sub(r"\s+(Inc\.?|Corp\.?|Corporation|Company|Co\.?|Ltd\.?|LLC|plc|L\.P\.|Holdings)$", "", t.strip(), flags=re.I)
    return t.strip() or company


HEADLINE, HEADLINE_KEY = "cw:", "cw_headlines"          # as in deck_writer (texts key; To verify key)
STORY_SLIDES = ("exec_summary", "key_event", "key_event_financing")



_NOTES_BODY = (
    '<p:sp xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
    '<p:nvSpPr><p:cNvPr id="%d" name="Notes Placeholder"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
    '<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/>'
    '<p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody></p:sp>')


def _set_notes(slide, text: str):
    """Write the speaker notes. Copied template slides can have a notes page with no notes box: add one."""
    from lxml import etree
    notes = slide.notes_slide
    if notes.notes_text_frame is None:
        tree = notes.shapes._spTree
        ids = [int(x) for x in tree.xpath(".//p:cNvPr/@id")] or [1]
        tree.append(etree.fromstring(_NOTES_BODY % (max(ids) + 1)))
    notes.notes_text_frame.text = text

SOURCE_BOX = {"1": (1.05, 6.63, 10.05, 0.26), "2": (3.30, 6.79, 8.20, 0.26)}   # above the rule / beside the logo


def _source_line(fmt: str, slide, items: list) -> None:
    """A small grey source line at the foot of the slide, like a bank's pitch: the documents and pages behind it."""
    from . import deck_writer as DW
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    line = DW.source_line(items)
    if not line:
        return
    x, y, w, h = SOURCE_BOX[fmt]
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    box.name = "Sources"
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    r = tf.paragraphs[0].add_run()
    r.text = line
    r.font.size, r.font.name, r.font.italic = Pt(7), CHART_FONT, True
    r.font.color.rgb = RGBColor.from_string("7F7F7F")


def build(fmt: str, requests: list, palette: dict, company: str, bond: str, when: str, facts: dict,
          texts: Optional[dict] = None, progress: Optional[Callable[[int, int], None]] = None,
          extra: Optional[dict] = None, story: str = "", call: str = "",
          sources: Optional[dict] = None, charts: Optional[dict] = None, standard: bool = False) -> Built:
    """The full deck in Format 1 or 2. requests: the Credit Wizard slides ticked (slides.SlideRequest; the title
    slide is always made). facts: the bond's terms for the key terms table. texts: {slot id: text, or for a chart
    {"categories": [...], "series": {name: [values]}}}, and "cw:" + a Credit Wizard slide's title: its headline
    (step 4). extra: {slide key: [what to check]} (step 4). story: the bond's story (bullets or a paragraph), put in the speaker
    notes of the executive summary and the key event slides. call: the team's call (Buy, Hold or Sell), on the cover and
    in the executive summary's recommendation box (the fair value stays the team's). sources: {slide key:
    [(document, page)]} behind the AI's boxes (deck_writer.sources_of): a source line at the foot of the slide and
    every page in its speaker notes. charts: the app's own charts by name (DOWNSIDE_CHART), for a format chart the
    AI left empty."""
    texts, extra, sources = texts or {}, extra or {}, sources or {}
    prs = F.load(fmt)
    if F.FORMATS[fmt].widen:
        F.widen(prs)
    kit = W.KITS[fmt]
    m = W.Made(prs, kit, list(prs.slides), W._row_kit(prs, kit), palette)
    placed, rest = place(fmt, requests, standard)
    moved = {r.section.title for v in placed.values() for r in v["after"]}
    drop = {k for k, titles in STANDARD_DROP.items()
            if standard and any(t.startswith(titles) for t in moved)}
    if standard and not facts.get("fair_value"):
        drop.add("mispricing")                                   # only when there is a fair value to show
    slots, verify = [], []
    copies = set()                                               # the format's own slides, as copied
    specs = C.CATALOG[fmt]
    topics = TOPIC[fmt]

    origins = []

    def cw(reqs: list, key: str, no: Optional[int] = None) -> None:
        for r in reqs:
            head = texts.get(HEADLINE + r.section.title)
            if isinstance(head, str) and head.strip():
                r = dataclasses.replace(r, section=dataclasses.replace(r.section, headline=head.strip()))
            r = _retitle(fmt, key, r)
            r = dataclasses.replace(r, section=dataclasses.replace(r.section, title=W.title_case(r.section.title)))
            n0 = len(m.slides)
            W._section(m, r.section, r.detail, r.commentary)
            origins.extend([(no, "cw") if no else None] * (len(m.slides) - n0))
            if r.section.key != "to verify":                     # the app's numbers: say so, as the other slides do
                for s in m.slides[n0:]:
                    _source_line(fmt, s, [("Credit Wizard", None)])

    for i, spec in enumerate(specs):
        here = placed.get(spec.key, {"replace": [], "after": []})
        covered_by = COVERED[fmt].get(spec.key)
        if covered_by and placed.get(covered_by, {}).get("replace"):
            pass                                                 # its slides came with the slide it belongs to
        elif spec.key in drop and not here["replace"]:
            pass                                                 # the standard deck shows it elsewhere, or not
        elif spec.fill == C.TITLE:
            W._title_slide(m, company, bond, when)
            if call:
                _cover_call(m.slides[-1], call)
            origins.append((spec.no, "title"))
        elif spec.fill == C.DIVIDER:
            cw(rest, "")                                         # Credit Wizard slides with no topic of their own
            s = F.duplicate_slide(prs, m.src[spec.no - 1])
            m.slides.append(s)
            copies.add(s.part)
            origins.append((spec.no, "copy"))
        elif here["replace"]:
            cw(here["replace"], spec.key, spec.no)
        else:
            s = F.duplicate_slide(prs, m.src[spec.no - 1])
            m.slides.append(s)
            copies.add(s.part)
            origins.append((spec.no, "copy"))
            title = texts.get(f"{spec.key}.title") or topics.get(spec.key, spec.title)
            _blank_slide(fmt, spec, s, texts, slots, verify, title, short_name(company), call, charts,
                         facts.get("fair_value", ""), facts.get("ytw", ""))
            verify.extend((title, what) for what in extra.get(spec.key, []))
            if spec.key == "exec_summary":
                _fill_terms(s, facts, verify, title)
            notes = ([story if "\n" in story else "The story: " + story]        # bullets carry their own labels
                     if story and spec.key in STORY_SLIDES else [])
            if sources.get(spec.key):
                _source_line(fmt, s, sources[spec.key])
                notes.append("Where the facts on this slide come from:\n" + "\n".join(
                    f"- {d}" + (f", page {p}" if p else "") for d, p in sources[spec.key]))
            if notes:
                _set_notes(s, "\n\n".join(notes))
        cw(here["after"], spec.key)
        if progress:
            progress(i + 1, len(specs) + 1)
    if not any(sp.fill == C.DIVIDER for sp in specs):
        cw(rest, "")
    verify.extend(("Credit Wizard slide headlines", what) for what in extra.get(HEADLINE_KEY, []))
    if verify:
        cw([old.SlideRequest(_verify_section(verify), old.FULL, False)], "")
    for s in m.src:
        F.delete_slide(prs, s)
    W.even_fonts(prs, fmt)
    slides = list(prs.slides)
    _letters(slides)
    _pages(slides)
    report = [f"{len(slides)} slides in {F.FORMATS[fmt].name}: the full presentation."]
    # the format's own slides keep their own layout (some of their boxes sit low or past the edge by design):
    # only what the app added to them is checked
    own = {k for k, s in enumerate(slides, 1) if s.part in copies}
    problems = [x for x in W.check(prs) if int(re.match(r"Slide (\d+)", x).group(1)) not in own
                or "Paste" in x or "Chart to fill" in x]
    report.extend(problems or ["Nothing runs off the slide, into the title or into the footer."])
    if progress:
        progress(len(specs) + 1, len(specs) + 1)
    out = io.BytesIO()
    prs.save(out)
    assert len(origins) == len(slides), (len(origins), len(slides))
    return Built(out.getvalue(), slots, verify, report, [_title_of(s) for s in slides], origins)


def estimate_seconds(fmt: str, requests: list) -> int:
    return W.estimate_seconds(requests) + (4 if fmt == "1" else 3)
