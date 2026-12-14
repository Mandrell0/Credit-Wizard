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

# charts drawn with shapes: (shape ids, the box that takes their place)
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
    ("Revenue Build: All Segments", {"1": "segments", "2": "segment_revenue"}, "replace"),
    ("Revenue Build", {"1": "appendix_segment_build", "2": "segment_revenue"}, "replace"),
    ("Cost Build", {"1": "appendix_segment_build", "2": "segment_revenue"}, "replace"),
    # the pre-made deck's slides from the SEC filings (engine/deck_premake.py)
    ("Income Statement", {"1": "appendix_is", "2": "appendix_is"}, "replace"),
    ("Balance Sheet", {"1": "appendix_bs", "2": "appendix_bs"}, "replace"),
    ("Financial Snapshot", {"1": "appendix_snapshot", "2": "ratios"}, "replace"),
    ("Peer Comparison", {"1": "peers", "2": "peers"}, "replace"),
]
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

def place(fmt: str, requests: list) -> tuple:
    """({slide key: {"replace": [requests], "after": [requests]}}, [requests with no place])."""
    out, rest = {}, []
    for r in requests:
        if r.section is None:
            continue
        t = r.section.title
        hit = next(((k[fmt], how) for start, k, how in PLACE if t.startswith(start)), None)
        if hit is None:
            rest.append(r)
            continue
        out.setdefault(hit[0], {"replace": [], "after": []})[hit[1]].append(r)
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
    F.write_text(sh, _paras_like(text, sh), F.text_styles(sh))
    if placeholder:
        _grey(sh)


def _placeholder(example: str) -> str:
    """'[to write]' for a long example, '[ ]' for a short one; a short figure over a caption ("4.58x" over "FCCR,
    LTM") gets one of each, so the big figure line is not filled by a long placeholder."""
    lines = [ln for ln in example.strip().split("\n") if ln.strip()]
    if len(lines) > 1 and len(lines[0].strip()) <= 8:
        return SHORT + "\n" + PLACEHOLDER
    return PLACEHOLDER if len(example.strip()) > 8 else SHORT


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


def _blank_slide(fmt: str, spec: C.SlideSpec, s, texts: dict, slots: list, verify: list, title: str,
                 company: str) -> None:
    """Turn a copy of the format's slide into its slots, paste boxes and emptied tables."""
    owner = "user" if spec.fill in (C.USER,) else "ai"
    roles = F.slide_roles(s, fixes={k[2]: v for k, v in F.ROLE_FIXES.items() if k[:2] == (fmt, spec.no)})
    by_id = {sh.shape_id: sh for sh in s.shapes}
    gone = set()
    for ids, label in REGIONS.get((fmt, spec.no), []):
        shapes = [by_id[i] for i in ids if i in by_id]
        if not shapes:
            continue
        x, y, w, h = _union(shapes)
        for sh in shapes:
            sh._element.getparent().remove(sh._element)
            gone.add(sh.shape_id)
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
                W._plain(sh, given or title)
        elif role == F.TEXT:
            ex = example.strip()
            if GENERIC_HEADING.match(ex) or (NUMBERING.match(ex) and not (owner == "user" and RATING.match(ex))):
                continue
            sid_ = f"{spec.key}.{sid}"
            slots.append(Slot(sid_, spec.key, "text", example, owner, look=_marked(sh)))
            given = texts.get(sid_)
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
                _write(sh, _placeholder(example), True)
        elif role == F.TABLE:
            _blank_table(fmt, spec, sh, texts, slots, owner, company)
        elif role == F.CHART:
            sid_ = f"{spec.key}.{sid}.chart"
            old_series = F.read_chart(sh)["series"]
            slots.append(Slot(sid_, spec.key, "chart", " | ".join(old_series), owner))
            given = texts.get(sid_)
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


def build(fmt: str, requests: list, palette: dict, company: str, bond: str, when: str, facts: dict,
          texts: Optional[dict] = None, progress: Optional[Callable[[int, int], None]] = None,
          extra: Optional[dict] = None) -> Built:
    """The full deck in Format 1 or 2. requests: the Credit Wizard slides ticked (slides.SlideRequest; the title
    slide is always made). facts: the bond's terms for the key terms table. texts: {slot id: text, or for a chart
    {"categories": [...], "series": {name: [values]}}} (step 4). extra: {slide key: [what to check]} (step 4)."""
    texts, extra = texts or {}, extra or {}
    prs = F.load(fmt)
    if F.FORMATS[fmt].widen:
        F.widen(prs)
    kit = W.KITS[fmt]
    m = W.Made(prs, kit, list(prs.slides), W._row_kit(prs, kit), palette)
    placed, rest = place(fmt, requests)
    slots, verify = [], []
    copies = set()                                               # the format's own slides, as copied
    specs = C.CATALOG[fmt]
    topics = TOPIC[fmt]

    origins = []

    def cw(reqs: list, key: str, no: Optional[int] = None) -> None:
        for r in reqs:
            r = _retitle(fmt, key, r)
            n0 = len(m.slides)
            W._section(m, r.section, r.detail, r.commentary)
            origins.extend([(no, "cw") if no else None] * (len(m.slides) - n0))

    for i, spec in enumerate(specs):
        here = placed.get(spec.key, {"replace": [], "after": []})
        covered_by = COVERED[fmt].get(spec.key)
        if covered_by and placed.get(covered_by, {}).get("replace"):
            pass                                                 # its slides came with the slide it belongs to
        elif spec.fill == C.TITLE:
            W._title_slide(m, company, bond, when)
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
            _blank_slide(fmt, spec, s, texts, slots, verify, title, short_name(company))
            verify.extend((title, what) for what in extra.get(spec.key, []))
            if spec.key == "exec_summary":
                _fill_terms(s, facts, verify, title)
        cw(here["after"], spec.key)
        if progress:
            progress(i + 1, len(specs) + 1)
    if not any(sp.fill == C.DIVIDER for sp in specs):
        cw(rest, "")
    if verify:
        cw([old.SlideRequest(_verify_section(verify), old.FULL, False)], "")
    for s in m.src:
        F.delete_slide(prs, s)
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
