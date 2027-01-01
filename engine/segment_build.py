"""Milestone 10 step c: the segment analysis: revenue by segment, built from volume x price where the 10-Ks give a
volume and a price, otherwise from growth by piece (e.g. by country), with the app's own projections that the user
can change.

    build(history, guides, years=5, simple=False) -> Analysis   the app's starting projections, with the reason for
                                                                 every input in every year
    downside(base) -> Analysis                         a recession like the XPO model's downside case
    compute(analysis, edits=None) -> Analysis          every row worked out again after the user changes inputs
    explain(input, edits) -> [(years, value, reason)]  the reasons by year, years with the same reason together

simple=True keeps volume x price but with fewer inputs: one volume (e.g. pounds per day) instead of the pieces that
multiply to it (shipments per day x weight per shipment), and one price for a segment built from pieces that have no volumes
of their own (e.g. countries), with a volume for each of its two to six largest pieces.

Every projected value is chained from the last actual year, so the first projected year continues the reported
numbers: level(year) = level(year before) x (1 + growth). The 10-K numbers keep their page and quote.
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from itertools import permutations
from typing import Optional

from . import segments as S
from . import fuel_price as FP
from .number_format import parentheses

WITHOUT_DEALS = "Growth without acquisitions"
GROWTH, LEVEL = "growth", "level"           # an input is a yearly growth rate, or the value itself (days, a %)
MAX_SPREAD = 0.03                           # a factor that moves less than this (spread / average) counts as steady
RECESSION = (0.75, 1.25, 0.4)               # downside years 2-4: shares of the worst year in the 10-Ks (trough harsher)
PRICE_RECESSION = (0.5, 0.25, 0.5)          # downside price growth: shares of its slowest year in the 10-Ks
JUMP = 1.5                                 # a year that moved more than this much (up or down) is not a usual year
FASTEST, STEEPEST = 0.12, -0.15            # growth above the first or below the second does not go on for five years
LONG_RUN = 0.03                              # about long-run nominal GDP growth, as in engine/model_build.py
MIN_FALL = -0.01                            # a volume that never fell in the 10-Ks still falls 1% in a recession
PRICE_WORDS = re.compile(r"\$|price|revenue per|yield|per hundredweight|per cwt|per unit|per barrel|per boe|"
                         r"per mcf|realized", re.I)
SURCHARGE = re.compile(r"fuel surcharge|surcharge", re.I)
ADJUSTABLE = re.compile(r"shipment|unit|production|volume|count|tons|boe|barrel|passeng|customer|store", re.I)
NOT_A_COUNT = re.compile(r"average|weight|per shipment|per unit|size|length", re.I)


# volume x price when the 10-K does not print both (see _driver)
REPORTED, WORKED_OUT, FROM_WEB, ESTIMATED = "Reported", "Worked out", "From the web", "Estimated"
NOT_VOLUME = re.compile(r"average|weight|per shipment|size|length|employee|headcount|capacity|square f|acres|backlog|market share|"
                        r"airspace|number of [\w -]*(incinerators|refineries|landfills)|percent|%|\bdays\b|utiliz|\bage\b|electric|dealer|location|facilit|plants?\b|\$|margin|ratio|rate\b", re.I)
PAID_FOR_A_DEAL = re.compile(r"purchase price|acquisition price|price paid", re.I)               # not a price the company sells at
SOLD_BY_DAY = re.compile(r"\b(passenger|guest|patient|resident|rental|transaction|capacity)\s+(cruise\s+)?days\b", re.I)     # days that are sold
A_SHARE = re.compile(r"^(revenue|sales)\b.*\b(attributable|from|to)\b|\bshare of (revenue|sales)\b|% of (revenue|sales)", re.I)
FILLED = re.compile(r"occupancy|load factor|utili[sz]ation", re.I)            # a % that does multiply to a volume
BETWEEN = re.compile(r"\binter-?\s?(segment|company)|between segments|\beliminations?\b", re.I)      # what the segments sell each other
CUSTOMERS = re.compile(r"\b(customers?|clients?|accounts?|members?|users?)\b", re.I)
RAW = re.compile(r"collected|gathered|purchased|bought|processed|received", re.I)      # what goes in, not what is sold
SOLD_ROW, EVENTS, BETWEEN_NAME = "Sales to outside customers", "one-off events", "Sales between segments"
BIG_PIECE = 0.10                            # a piece under this share of its segment may stay on the price index
PRICE_START, VOLUME_START = (-0.03, 0.06), (-0.05, 0.08)      # a trend steeper than this can't go on: held inside it
PRICE_LONG_RUN, VOLUME_LONG_RUN = 0.02, 0.01                  # together LONG_RUN


def _rounded_count(ln) -> bool:
    """A customer count the company only gives as "over 300,000": it moves when it reaches the next round number, not when sales do."""
    vals = [f"{abs(v):.10g}".replace(".", "").strip("0") for v in ln.values.values() if v]
    return bool(CUSTOMERS.search(ln.item + " " + ln.unit)) and bool(vals) and all(len(v) <= 2 for v in vals)


def _is_count(name: str) -> bool:
    """A volume that counts things (shipments per day, barrels produced), rather than a size per thing."""
    return bool(ADJUSTABLE.search(name)) and not NOT_A_COUNT.search(name)


@dataclass
class Input:
    """One row the user can change: a yearly growth rate or a level, for each projected year."""
    key: str
    segment: str
    name: str
    unit: str
    mode: str                                # GROWTH or LEVEL
    history: dict                            # {year: the reported or worked-out value}
    values: dict                             # {projected year: growth rate (0.03 = 3%) or level}
    why: str                                 # how the app set it (shown on hover)
    source: str = ""                         # the 10-K page and quote behind the latest year
    worked_out: bool = False                 # a value the 10-K does not give directly (e.g. working days)
    pct: bool = False                        # a LEVEL that is a share (shown as %)
    reasons: dict = field(default_factory=dict)   # {projected year: why this year's number}
    follows: str = ""                        # the key of the input this one copies (a business bought this year)
    own: dict = field(default_factory=dict)  # the history without acquisitions, when the 10-Ks say what they added
    usual: list = field(default_factory=list)    # a share's years that are a guide to the next (usual_years); [] = all
    lift: dict = field(default_factory=dict) # {year: extra growth on top of that input}: its first full year
    slot: str = ""                           # size / busy / charge / lift: one of the four numbers (engine/deep_build.py)
    whole: dict = field(default_factory=dict)    # the volume (busy) or price (charge) the four make: what a recession is sized from

    def label(self) -> str:
        if self.mode == GROWTH:
            return f"{self.name}: growth, % a year"
        return f"{self.name}" + (", %" if self.pct else f" ({self.unit})" if self.unit else "")


@dataclass
class Row:
    """A line of the build as shown: history and projections."""
    name: str
    unit: str
    values: dict                             # {year: value}
    kind: str = "calc"                       # input / calc / total / growth
    input_key: str = ""
    source: str = ""
    note: str = ""
    f: tuple = None                          # how the projected years are worked out, for the Excel download:
                                             # ("input",) ("grow", rates) ("chain", rows) ("mul", a, b) ("sum", rows)
                                             # ("growth", row) ... (see build_excel)
    basis: str = ""                          # where the past numbers come from: REPORTED, WORKED_OUT, FROM_WEB, ESTIMATED
    math: tuple = None                       # the math for the hover when the Excel file only holds the number (engine/cell_math.py)


@dataclass
class Segment:
    name: str
    method: str                              # "volume x price" or "growth"
    how: str                                 # the build in one sentence
    inputs: list                             # [Input]
    rows: list = field(default_factory=list)
    revenue: dict = field(default_factory=dict)
    plan: dict = field(default_factory=dict)  # what compute() needs (internal)


@dataclass
class Analysis:
    units: str
    actual: list                             # actual years
    projected: list                          # projected years
    segments: list
    other: dict = field(default_factory=dict)        # reported total less the segments (rounding or eliminations)
    other_share: Optional[float] = None              # projected "other" as a share of the segments' revenue
    total: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    case: str = "base"                               # "base" or "downside"
    simple: bool = False
    # deals from Projection building (engine/events.py): {segment: [(label, {year: revenue added (+) or removed (-)},
    # EBITDA margin of that revenue or None for the segment's own)]}
    deals: dict = field(default_factory=dict)
    # the reported segment whose lines of revenue are the segments above (or the whole company, when only its costs are
    # known): the Cost build works from it, as the 10-K gives its costs once for all of them
    joined: Optional[Segment] = None

    @property
    def years(self) -> list:
        return self.actual + self.projected


# ------------------------------------------------------------------------------------------------ reasons by year

def pct_text(v: float) -> str:
    """A share as %: one decimal, two when the second one counts (0.75 points stays 0.75%)."""
    x = v * 100
    exact_two = abs(x - round(x, 2)) < 1e-9 and abs(x - round(x, 1)) > 1e-9     # e.g. 0.75 set by the app
    t = f"{x:.2f}%" if exact_two else f"{x:.1f}%"
    return "0.0%" if t in ("-0.0%", "-0.00%") else t


def cell_text(v, unit: str, kind: str, money: str = "") -> str:
    """A number of a build table as shown (the Revenue and Cost build tabs, the slides)."""
    if v is None:
        return ""
    if kind == "growth" or unit == "%":
        return parentheses(pct_text(v))
    if unit == money:
        return "–" if abs(v) < 0.5 else parentheses(f"{v:,.0f}")
    if abs(v) >= 100:
        return parentheses(f"{v:,.0f}")
    return parentheses(f"{v:,.2f}")


def unit_label(r: Row, money: str) -> str:
    """The unit after a row's name ("(shipments a day)"), left out when the name or the table says it already."""
    first = (r.unit or "").lower().split(" ")[0].strip("()$")
    if r.unit in ("%", money) or not r.unit or (first and first in r.name.lower()):
        return ""
    return f" ({r.unit})"


def fmt(i: Input, v: float) -> str:
    if v is None:
        return ""
    if i.mode == GROWTH or i.pct:
        return pct_text(v)
    if cost_amount(i) and v:
        v = -v
    return f"{v:,.1f}" + (f" {i.unit}" if i.unit else "")


def _span(ys: list) -> str:
    return str(ys[0]) if len(ys) == 1 else f"{ys[0]}-{ys[-1]}"


def _years(ys: list) -> str:
    """'2021-2023 and 2026'"""
    runs = []
    for y in sorted(ys):
        if runs and runs[-1][-1] == y - 1:
            runs[-1].append(y)
        else:
            runs.append([y])
    said = [_span(r) for r in runs]
    return " and ".join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said)


def cost_amount(i) -> bool:
    """A dollar amount in the Cost build: kept as a positive cost, shown and typed as a negative one."""
    return i.key.startswith("cost|") and not i.pct and i.mode == LEVEL


def explain(i: Input, edits: dict = None) -> list:
    """[(years, value(s), reason)] for every projected year; following years with the same reason are put together
    ("2027-2030"). A year the user changed says so."""
    edits = edits or {}
    groups = []
    for y in sorted(i.values):
        text = (f"you changed it (the app had {fmt(i, i.values[y])}: {i.reasons.get(y) or i.why})" if y in edits
                else i.reasons.get(y) or i.why)
        if groups and groups[-1][1] == text and groups[-1][0][-1] == y - 1:
            groups[-1][0].append(y)
        else:
            groups.append(([y], text))
    out = []
    for ys, text in groups:
        vals = [edits.get(y, i.values[y]) for y in ys]
        same = all(abs(v - vals[0]) < 1e-9 for v in vals)
        out.append((_span(ys), fmt(i, vals[0]) if same else ", ".join(fmt(i, v) for v in vals), text))
    return out


def summary(i: Input) -> str:
    return " ".join(f"{ys}: {text}" for ys, _, text in explain(i))


def _set_reasons(inputs: list, years: list) -> None:
    for i in inputs:
        for y in years:
            i.reasons.setdefault(y, i.why)


# ------------------------------------------------------------------------------------------------ helpers

def usual_years(vals: dict) -> list:
    """The years up to the newest one that are a guide to the next: back to the last time the number moved by more than half in
    one year (a pandemic, a big purchase). Norwegian Cruise Line's 2021 and 2022 say nothing about 2026."""
    ys = sorted(y for y, v in vals.items() if v and v > 0)
    out = ys[-1:]
    while out and out[0] - 1 in ys and 1 / JUMP <= vals[out[0]] / vals[out[0] - 1] <= JUMP:
        out.insert(0, out[0] - 1)
    return out


def _left_out(vals: dict, used: list) -> str:
    """" 2021-2022 are left out: ..." when usual_years drops years, else ""."""
    gone = [y for y in sorted(vals) if vals[y] and y < min(used, default=0)]
    return f" {_span(gone)} {'is' if len(gone) == 1 else 'are'} left out: revenue moved by more than half in a year." if gone else ""


def _cagr(vals: dict) -> Optional[float]:
    ys = sorted(y for y, v in vals.items() if v)
    if len(ys) < 2 or vals[ys[0]] <= 0 or vals[ys[-1]] <= 0:
        return None
    return (vals[ys[-1]] / vals[ys[0]]) ** (1 / (ys[-1] - ys[0])) - 1


def _src(ln) -> str:
    if not ln or not ln.sources:
        return ""
    y = max(ln.sources)
    doc, page, quote = ln.sources[y]
    if str(page).startswith("http"):
        return f"{doc} ({page}): \"{quote}\""
    return f"{doc}, p.{page}: \"{quote}\""


def _pct(x: float, d: int = 1) -> str:
    return f"{x * 100:+.{d}f}%".replace("+-", "-")


def _scale(text: str) -> float:
    """1,000 for 'thousands' or oil and gas 'MBbl'; 1,000,000 for 'millions' or 'MMcf'."""
    t = text.lower()
    if re.search(r"\bbcf|billion", t):
        return 1e9
    if re.search(r"\bmm(bbl|boe|cf|btu)|million", t):
        return 1e6
    if re.search(r"\bm(bbl|boe|cf)|thousand", t):
        return 1e3
    return 1.0


def _per(text: str) -> float:
    """The size of the price's unit: 100 for per hundredweight, 1,000 for per Mcf, 1,000,000 for per MMBtu."""
    t = text.lower()
    if re.search(r"hundredweight|cwt", t):
        return 100.0
    if re.search(r"(per|/)\s*mmbtu|(per|/)\s*mmcf", t):
        return 1e6
    if re.search(r"(per|/)\s*mcf|(per|/)\s*thousand", t):
        return 1e3
    return 1.0


def _is_price(ln) -> bool:
    return bool(PRICE_WORDS.search(ln.item + " " + ln.unit))


def _steady(factors: dict) -> Optional[float]:
    vals = list(factors.values())
    if len(vals) < 3:
        return None
    avg = sum(vals) / len(vals)
    if avg <= 0:
        return None
    spread = (max(vals) - min(vals)) / avg
    return spread if spread <= MAX_SPREAD else None


# ------------------------------------------------------------------------------------------------ finding the build

def _chain(vols: list) -> Optional[tuple]:
    """(a, b, c, s): c = a x b x s in every year both give (s a power of ten), e.g. pounds per day = shipments per day
    x weight per shipment / 1,000."""
    for a, b, c in permutations(vols, 3):
        if a.item > b.item:
            continue
        ys = [y for y in c.values if y in a.values and y in b.values and a.values[y] and b.values[y]]
        if len(ys) < 3:
            continue
        ratios = [c.values[y] / (a.values[y] * b.values[y]) for y in ys]
        avg = sum(ratios) / len(ratios)
        if avg <= 0:
            continue
        power = 10 ** round(math.log10(avg))
        if all(abs(r / power - 1) < 0.01 for r in ratios):
            if _is_count(b.item) and not _is_count(a.item):
                a, b = b, a                              # the count first: shipments per day x weight per shipment
            return a, b, c, power
    return None


def _fit(target: dict, vols: list, prices: list, now: int) -> Optional[tuple]:
    """(spread, volume, price, factors) for the steadiest target = volume x price x factor. now: the last actual year,
    which all three must have, since the projections start from it."""
    best = None
    if not target.get(now):
        return None
    vols, prices = [x for x in vols if x.values.get(now)], [x for x in prices if x.values.get(now)]
    for v in vols:
        for p in prices:
            ys = [y for y in target if y in v.values and y in p.values and v.values[y] and p.values[y]]
            factors = {y: target[y] / (v.values[y] * p.values[y]) for y in ys}
            spread = _steady(factors)
            if spread is not None and (best is None or spread < best[0]):
                best = (spread, v, p, factors)
    return best


def _factor_meaning(v, p, units: str, factors: dict) -> tuple:
    """(name, unit, {year: value}, conversion) for the factor: working days when the volume is per day, otherwise
    the share of volume x price that shows up as revenue."""
    conv = _scale(units) / (_scale(v.item + " " + v.unit) / _per(p.item + " " + p.unit))
    vals = {y: f * conv for y, f in factors.items()}
    if re.search(r"per day|/day|daily|/d\b", v.item + " " + v.unit, re.I):
        avg = sum(vals.values()) / len(vals)
        return ("Working days" if avg < 300 else "Days a year"), "days", vals, conv
    return "Revenue as a share of volume x price", "%", vals, conv


def _shape(vals: dict, now: int, to: int) -> dict:
    """The values as an index: `now` = `to`."""
    return {y: v / vals[now] * to for y, v in vals.items()}


@dataclass
class Bought:
    """How much of a segment's growth came from acquisitions, as the 10-Ks say it."""
    share: dict = field(default_factory=dict)    # {year: share of the year before's revenue, less businesses sold}
    organic: dict = field(default_factory=dict)  # {year: growth without them}
    source: str = ""


def bought_growth(h, seg: str, name: str = "") -> Bought:
    """What the 10-Ks say acquisitions added to the segment's sales each year (its own piece first, when they give one), or the
    reported growth less the organic growth and currency they give."""
    alone = len([s for s in h.segments or [] if S._key(s) not in ("total", "corporate")]) == 1
    where = {S._key(seg)} | ({"total"} if alone else set())
    mine = [x for x in h.lines if x.kind == "change" and S._key(x.segment) in where and not x.basis]
    piece = "" if name in ("", seg) else S._key(name)
    whole = [x for x in mine if S._key(x.of) in ("", S._key(seg))]
    own = [x for x in mine if piece and S._key(x.of) == piece]
    lines = own if any(S.DEAL_ITEM.match(x.item) for x in own) else whole
    rev = next((x.values for x in h.lines if S._key(x.segment) == S._key(seg) and (S._key(_piece_name(x)) == piece and x.kind == "revenue_part"
                                                                                   if lines is own else x.kind == "revenue")), {})
    get = lambda word: next((x for x in lines if S._key(x.item).startswith(word)), None)       # noqa: E731
    acq, org, cur = get("acquisition"), get("organic"), get("currency")
    out, used = Bought(), None
    for y in sorted(rev):
        grew = rev[y] / rev[y - 1] - 1 if rev.get(y - 1) and rev[y - 1] > 0 else None
        if grew is None:
            continue
        fx = cur.values.get(y, 0.0) / 100 if cur else 0.0
        if acq is not None and acq.values.get(y) is not None:
            share, used = acq.values[y] / 100, acq
        elif org is not None and org.values.get(y) is not None:
            share, used = grew - org.values[y] / 100 - fx, org
            share = 0.0 if abs(share) < 0.0075 else share               # the 10-K rounds to whole percents
        else:
            continue
        if abs(share) > max(0.9, abs(grew) + 0.5):
            continue
        out.share[y] = share
        out.organic[y] = org.values[y] / 100 if org is not None and org.values.get(y) is not None else grew - share - fx
    shown = org if org is not None and any(y in org.values for y in out.share) else used
    out.source = _src(shown) if shown is not None else ""
    return out


def _in_units(h, ln, y: int) -> float:
    """An amount from the text ("$220.4 million") in the build's units."""
    k = _scale(ln.unit)
    return ln.values[y] * (k if k > 1 or "$" in ln.unit else _scale(h.units)) / _scale(h.units)


def _amounts(h, seg: str, group: list, kind: str) -> dict:
    """{id of a line of revenue: [(name, year, amount, source line)]}: bought businesses ("acquired") or one-off events ("event") whose
    sales the 10-Ks give. One that is not said to be of a line belongs to the only line that grew by about as much, else to none."""
    out = {}
    for x in h.lines:
        if x.kind != kind or S._key(x.segment) != S._key(seg) or x.basis:
            continue
        own = [p for p in group if S._key(x.of) and S._key(_piece_name(p)) == S._key(x.of)]
        for y in sorted(x.values):
            amount = _in_units(h, x, y) if x.values[y] else 0
            fits = [p for p in own or group if p.values.get(y) and p.values.get(y - 1) and 0 < amount < p.values[y]
                    and (own or p.values[y] - p.values[y - 1] >= 0.9 * amount)]
            if len(fits) == 1:
                out.setdefault(id(fits[0]), []).append((x.item, y, amount, x))
    return out


def _without_deals(vals: dict, share: dict) -> tuple:
    """(the history as if nothing was bought or sold, the years changed): each year's growth less what the deals added."""
    ys = sorted(vals)
    if not ys:
        return {}, []
    out, changed = {ys[-1]: vals[ys[-1]]}, []
    for a, b in zip(reversed(ys[:-1]), reversed(ys[1:])):
        step = vals[b] / vals[a] if vals[a] else 1.0
        d = share.get(b, 0.0) if b == a + 1 else 0.0
        if d and step - d > 0.3:
            step, changed = step - d, [b] + changed
        out[a] = out[b] / step if step else vals[a]
    return dict(sorted(out.items())), changed


def _trend(vals: dict, now: int, span: tuple, long_run: float, years_out: list, what: str, share: dict = None) -> tuple:
    """({year: growth}, why): the last three years' growth, held inside `span`, easing in even steps to the long-run rate.
    share: what acquisitions added each year, taken out first, because growth that was bought does not repeat."""
    if share:
        clean, changed = _without_deals(vals, share)
        changed = [y for y in changed if y > now - 3]
        if changed:
            full = _trend(vals, now, span, long_run, years_out, what)[1]
            got, why = _trend(clean, now, span, long_run, years_out, what)
            seen = re.search(r"growth of (\S+) a year", full)
            return got, why.replace(" a year", f" a year without acquisitions ({seen.group(1)} with them; they are taken out of "
                                               f"{_years(changed)})", 1) if seen else why
    ys = usual_years({y: v for y, v in vals.items() if y <= now})[-4:]
    if not ys or ys[-1] != now:
        ys = [now]
    seen = (vals[now] / vals[ys[0]]) ** (1 / (now - ys[0])) - 1 if len(ys) > 1 else long_run
    start, n = min(max(seen, span[0]), span[1]), max(1, len(years_out) - 1)
    why = (f"Starts at the {ys[0]}-{now} growth of {_pct(seen)} a year" if len(ys) > 1 else f"Starts at {_pct(seen)}") + (
        f", held at {_pct(start)}" if abs(start - seen) > 1e-9 else "") + f", and eases to {_pct(long_run)} by {years_out[-1]} ({what})."
    return {y: start + (long_run - start) * k / n for k, y in enumerate(years_out)}, why


def _join_names(lines: list) -> list:
    """The same count under two names (one in each 10-K) is one line: they agree in a year both give."""
    out = []
    for x in lines:
        same = next((o for o in out if o.of == x.of and o.basis == x.basis and (shared := set(o.values) & set(x.values)) and all(
            abs(o.values[y] - x.values[y]) <= 0.005 * abs(o.values[y]) for y in shared)), None)
        if same is None:
            out.append(copy.copy(x))
        else:
            same.values, same.sources = {**x.values, **same.values}, {**x.sources, **same.sources}
    return out


def _believable(vals: dict) -> bool:
    """No price or volume moves by more than this in one year: a count that isn't what the revenue is made of does."""
    ys = sorted(vals)
    return all(v > 0 for v in vals.values()) and all(0.55 <= vals[b] / vals[a] <= 1.8 for a, b in zip(ys, ys[1:]) if b == a + 1)


def _driver(h, seg: str, name: str, rev, years_out: list, estimate: bool) -> Optional[tuple]:
    """(inputs, pieces, how) for one revenue line as volume x price when the 10-K does not print a pair that fits it. One side
    is found and the other is the revenue divided by it, so together they always give the reported revenue:
      1. units (or an average price) in the 10-K, 2. how much volume or price changed sales, in %, 3. the same two from the web,
      4. estimate=True: a government price index for the price, and the rest of the growth is volume."""
    now = years_out[0] - 1
    target = {y: v for y, v in rev.values.items() if v and v > 0 and y <= now}
    if now not in target or now - 1 not in target:
        return None
    piece = "" if name == seg else S._key(name)
    alone = len([s for s in h.segments or [] if S._key(s) not in ("total", "corporate")]) == 1
    where = {S._key(seg)} | ({"total"} if alone else set())
    mine = [x for x in h.lines if S._key(x.segment) in where and x.kind in ("measure", "change")]

    def goes(x, bought=None):
        of = S._key(x.of)
        if bought is not None:
            return of.startswith("without") and S._key(bought.item) in of
        return of == piece or (not piece and of in (S._key(seg), S._key(rev.item)))

    bought = next((x for x in h.lines if x.kind == "acquired" and S._key(x.segment) in where and not piece and x.values.get(now)), None)
    extra = 0.0                                  # revenue of a business bought this year, in the build's units
    if bought is not None:
        extra = bought.values[now] * (_scale(bought.unit) if _scale(bought.unit) > 1 or "$" in bought.unit else _scale(h.units)) / _scale(h.units)
        if not 0 < extra < 0.9 * target[now]:
            bought, extra = None, 0.0
    from . import price_index
    ix = price_index.of(h, seg, name if piece else "")
    filled = {}                                  # {web line: the years it does not give, from the price index}
    for basis in ("", "web"):
        got = [x for x in mine if x.basis == basis]
        if basis:
            got = [_fill(x, target, ix, now, filled) if goes(x) else x for x in got]
        if bought is not None:                   # before the deal, the count with and without the business is the same
            got = [x if not goes(x, bought) else S.Line(x.segment, x.item, x.kind, x.unit, {
                **{y: v for o in got if o.kind == x.kind and goes(o) and S._key(o.item) == S._key(x.item) for y, v in o.values.items() if y < now},
                **x.values}, {**{y: v for o in got if o.kind == x.kind and goes(o) and S._key(o.item) == S._key(x.item)
                                 for y, v in o.sources.items() if y < now}, **x.sources}, x.of, basis=x.basis) for x in got]
        for apart in ([bought] if bought is not None else []) + [None]:
            own = {**target, now: target[now] - extra} if apart is not None else target
            hit = _found(got, lambda x, a=apart: goes(x, a), own, now, h.units)
            if hit:
                years = next((ys for item, ys in filled.items() if basis and item in (hit[0].item, hit[1].item, hit[0].item.split()[0],
                                                                                    hit[1].item.split()[0])), None)
                if years:
                    hit = (*hit[:4], hit[4] + f" The search gives no number for {_years(years)}: the price there follows US {ix.label}.")
                return _pv(h, seg, name, rev, own, hit, FROM_WEB if basis else WORKED_OUT, years_out,
                           bought, extra, apart is not None, _all_units(got, goes, now) if apart is not None else None)
    if not estimate:
        return None
    ys = [y for y in target if ix is not None and ix.values.get(y)]
    if now not in ys or now - 1 not in ys:
        return None
    unit = f"{now} = 100"
    price = S.Line(seg, "Price index", "measure", unit, _shape({y: ix.values[y] for y in ys}, now, 100),
                   {now: (f"US {ix.label}, FRED", ix.url, ix.sid)})
    vol = S.Line(seg, "Volume index", "measure", unit, _shape({y: target[y] / ix.values[y] for y in ys}, now, 100))
    hit = (vol, price, ESTIMATED, ESTIMATED, f"The 10-Ks give no volume or price for it, so the price is estimated from US {ix.label} "
                                              "(a government index) and the rest of its growth is volume.")
    return _pv(h, seg, name, rev, target, hit, ESTIMATED, years_out, bought, extra, False, None)


def follow(a, changed) -> None:
    """A business bought this year moves with the rest of its segment: after an answer changed the lead input."""
    for s in a.segments:
        for i in s.inputs:
            lead = next((x for x in s.inputs if x.key == i.follows and x.key in changed), None) if i.follows else None
            for y in lead.values if lead else []:
                i.values[y] = (1 + lead.values[y]) * (1 + i.lift.get(y, 0.0)) - 1
                i.reasons[y] = f"Moves with {lead.name[0].lower() + lead.name[1:]}." + (
                    " Plus the rest of its first full year." if i.lift.get(y) else "")


def _fill(x, target: dict, ix, now: int, filled: dict):
    """A web number that stops before the newest year, or gives one year only, is still used: the years it needs (the newest two)
    take their price growth from the price index, and volume is the rest."""
    real = {y: v for y, v in x.values.items() if y in target and v is not None}
    if ix is None or not real or max(real) < now - 3 or x.kind == "measure" and not all(v > 0 for v in real.values()):
        return x
    vals, new = dict(real), []
    price = lambda y: ix.values[y] / ix.values[y - 1] if ix.values.get(y) and ix.values.get(y - 1) else None
    growth = lambda y: (price(y) if up else target[y] / target[y - 1] / price(y)) if price(y) and y in target and y - 1 in target else None
    if x.kind == "change":
        up = S._key(x.item).startswith("price")
        for y in range(max(real) + 1, now + 1):
            g = growth(y)
            if g is None:
                return x
            vals[y], new = (g - 1) * 100, new + [y]
    else:
        up = _is_price(x)
        for y in range(max(real) + 1, now + 1):
            g = growth(y)
            if g is None:
                return x
            vals[y], new = vals[y - 1] * g, new + [y]
        for y in range(now - 1, min(real) - 1, -1) if now - 1 not in vals or min(real) < now - 1 else ():
            if y not in vals:                               # a gap between two years, or the year before the only one
                g = growth(y + 1)
                if g is None:
                    return x
                vals[y], new = vals[y + 1] / g, new + [y]
        if now - 1 not in vals:
            g = growth(now)
            if g is None:
                return x
            vals[now - 1], new = vals[now] / g, new + [now - 1]
    first = min(vals)                          # an index keeps its older years; a count of real things is not made up for them
    while x.kind == "change":
        g = growth(first - 1)
        if g is None or not 0.55 <= g <= 1.8:
            break
        vals[first - 1] = (g - 1) * 100
        first -= 1
        new.append(first)
    if new:
        filled[x.item] = sorted(new)
        doc, page, quote = x.sources.get(max(real), ("Web page", "", ""))
        x = S.Line(x.segment, x.item, x.kind, x.unit, vals, {**x.sources, max(real): (
            doc, page, f"{quote} [estimated from US {ix.label}: {_years(new)}]")}, x.of, x.months, basis=x.basis)
    return x


def _all_units(lines: list, goes, now: int):
    """The count that takes in the bought business as well."""
    return next((x for x in lines if x.kind == "measure" and goes(x) and x.values.get(now) and not _is_price(x)
                 and not NOT_VOLUME.search(x.item + " " + x.unit)), None)


def _found(lines: list, goes, target: dict, now: int, units: str) -> Optional[tuple]:
    """(volume line, price line, where the volume is from, where the price is from, how), or None."""
    def years(x):
        return {y: v for y, v in x.values.items() if y in target and v}

    counts, prices = [], []
    for x in _join_names([x for x in lines if x.kind == "measure" and goes(x) and not PAID_FOR_A_DEAL.search(x.item)]):
        vals = years(x)
        if now not in vals or now - 1 not in vals or not all(v > 0 for v in vals.values()):
            continue
        if _rounded_count(x):
            continue
        if _is_price(x):
            if "%" not in x.unit and _believable({y: target[y] / v for y, v in vals.items()}):
                prices.append((x, vals))
        elif not NOT_VOLUME.search("" if SOLD_BY_DAY.search(x.item) else x.item + " " + x.unit) and _believable({y: target[y] / v for y, v in vals.items()}):
            counts.append((x, vals))
    if counts:                                   # the longest history; then the largest count (all buses, not one kind)
        x, vals = max(counts, key=lambda t: (not RAW.search(t[0].item), len([y for y in t[1] if not t[0].basis or y in t[0].sources]), t[1][now] * _scale(t[0].item + " " + t[0].unit)))
        k = _scale(units) / _scale(x.item + " " + x.unit)
        v = S.Line(x.segment, x.item, "measure", x.unit, vals, x.sources, x.of, basis=x.basis)
        p = S.Line(x.segment, "Average price", "measure", "$", {y: target[y] / vals[y] * k for y in vals})
        return v, p, REPORTED, WORKED_OUT, f"{x.item} × average price (revenue ÷ {x.item[0].lower() + x.item[1:]})."
    if prices:
        x, vals = max(prices, key=lambda t: len(t[1]))
        p = S.Line(x.segment, x.item, "measure", x.unit, vals, x.sources, x.of, basis=x.basis)
        v = S.Line(x.segment, "Volume index", "measure", f"{now} = 100", _shape({y: target[y] / vals[y] for y in vals}, now, 100))
        return v, p, WORKED_OUT, REPORTED, f"{x.item} × volume (revenue ÷ {x.item[0].lower() + x.item[1:]})."
    for word, other in (("volume", "price"), ("price", "volume")):
        x = next((x for x in lines if x.kind == "change" and goes(x) and S._key(x.item).startswith(word)
                  and x.values.get(now) is not None), None)
        if x is None:
            continue
        index, y = {now: 100.0}, now
        while x.values.get(y) is not None and y - 1 in target and abs(x.values[y]) < 60:
            index[y - 1] = index[y] / (1 + x.values[y] / 100)
            y -= 1
        if len(index) < 2:
            continue
        rest = _shape({y: target[y] / v for y, v in index.items()}, now, 100)
        a = S.Line(x.segment, f"{word.capitalize()} index", "measure", f"{now} = 100", index, x.sources, x.of, basis=x.basis)
        b = S.Line(x.segment, f"{other.capitalize()} index", "measure", f"{now} = 100", rest)
        how = (f"The {word} change {'the search found' if x.basis else 'the 10-K gives'}; {other} is the rest of the growth"
               + (" (so it includes mix, currency and deals)." if other == "price" else " (so it includes deals and currency)."))
        return (a, b, WORKED_OUT, WORKED_OUT, how) if word == "volume" else (b, a, WORKED_OUT, WORKED_OUT, how)
    return None


def _pv(h, seg, name, rev, target, hit, basis, years_out, bought, extra, apart, every) -> tuple:
    """The inputs and pieces of a volume x price line: the business itself, then one bought this year when the 10-K gives the
    volume without it (every: the count with it)."""
    v, p, v_basis, p_basis, how = hit
    if basis == FROM_WEB:
        v_basis, p_basis = (FROM_WEB if b == REPORTED or (b == WORKED_OUT and x.basis) else b for b, x in ((v_basis, v), (p_basis, p)))
    now, single = years_out[0] - 1, name == seg
    v, p = copy.copy(v), copy.copy(p)
    for x in (v, p):
        x.segment = seg
        x.item = x.item if single else f"{name}: {x.item[0].lower() + x.item[1:]}"
    past = dict(v.values)
    if bought is not None and not apart and now - 1 in past:           # the deal's volume is not growth that repeats
        past = {y: (q if y == now else q * target[now] / (target[now] - extra)) for y, q in past.items()}
    deals = bought_growth(h, seg, name).share                          # the 10-K's own % (a deal with its own numbers is out already)
    deals = {y: d for y, d in deals.items() if not (bought is not None and y == now)}
    rest = bool(v.sources) and "= 100" in v.unit and not p.sources    # the 10-K gives the volume change: the deals are in the price
    vg, v_why = _trend(past, now, VOLUME_START, VOLUME_LONG_RUN, years_out, "a mature business's pace", None if rest else deals)
    pg, p_why = _trend(p.values, now, PRICE_START, PRICE_LONG_RUN, years_out, "about long-run inflation", deals if rest else None)
    first = 12 / bought.months - 1 if bought is not None and 0 < bought.months < 12 else 0.0
    reasons = {}
    if first and not apart:
        add = extra * first / target[now]
        vg = {**vg, years_out[0]: (1 + vg[years_out[0]]) * (1 + add) - 1}
        reasons = {years_out[0]: v_why + f" Plus {_pct(add)}: {bought.item} was owned for {bought.months:g} months of {now}, "
                                         f"so {years_out[0]} is its first full year."}
    keys = [f"{seg}|{x.item}" for x in (v, p)]
    inputs = [Input(keys[0], seg, v.item, v.unit, GROWTH, dict(v.values), vg, v_why, _src(v), worked_out=v_basis != REPORTED, reasons=reasons),
              Input(keys[1], seg, p.item, p.unit, GROWTH, dict(p.values), pg, p_why, _src(p), worked_out=p_basis != REPORTED)]
    said = next((x for x in h.lines if x.kind == "change" and S._key(x.segment) == S._key(seg) and S._key(x.item).startswith("price")
                 and x.values.get(now) is not None and (S._key(x.of).startswith("without") if apart else not x.of)), None)
    if said is not None and p.item.endswith("verage price") and now - 1 in p.values:
        got = (p.values[now] / p.values[now - 1] - 1) * 100
        how += (f" The price growth matches the 10-K's own {said.values[now]:g}% for {now}." if abs(got - said.values[now]) <= 0.15 else
                f" The price grew {got:.1f}% in {now}; the 10-K says {said.values[now]:g}%, which can leave out mix, currency or deals.")
    old = {"type": "vxp", "name": name, "rev": rev, "v": v, "p": p, "chain": None, "target": target, "sp": None,
           "vol_keys": [keys[0]], "fkey": None, "skey": None, "how": how, "basis": basis, "labels": (v_basis, p_basis)}
    if not apart:
        return inputs, [old], how
    old["name"] = f"{seg} without {bought.item}"
    count = every.values[now] - v.values[now] if every is not None else 0
    pair = v_basis == REPORTED and count > 0
    k = _scale(h.units) / _scale(v.item + " " + v.unit)
    nv = S.Line(seg, f"{bought.item}: {v.item[0].lower() + v.item[1:]}" if pair else f"{bought.item}: volume index", "measure",
                v.unit if pair else f"{now} = 100", {now: count if pair else 100.0}, dict(every.sources) if pair else {})
    np = S.Line(seg, f"{bought.item}: average price" if pair else f"{bought.item}: price index", "measure", "$" if pair else f"{now} = 100",
                {now: extra / count * k if pair else 100.0})
    y1 = years_out[0]
    nk = [f"{seg}|{x.item}" for x in (nv, np)]
    inputs += [Input(nk[0], seg, nv.item, nv.unit, GROWTH, dict(nv.values), {**vg, y1: (1 + first) * (1 + vg[y1]) - 1},
                     f"Grows with {v.item[0].lower() + v.item[1:]}.", _src(nv), worked_out=True, follows=keys[0], lift={y1: first} if first else {},
                     reasons={y1: f"{bought.item} was owned for {bought.months:g} months of {now}, so {y1} is its first full year: "
                                  f"{now} ÷ {bought.months:g} × 12, then the same growth as the rest."} if first else {}),
               Input(nk[1], seg, np.item, np.unit, GROWTH, dict(np.values), dict(pg), f"Grows with {p.item[0].lower() + p.item[1:]}.",
                     _src(np), worked_out=True, follows=keys[1])]
    part = S.Line(seg, bought.item, "revenue_part", h.units, {now: extra}, bought.sources)
    new = {**old, "name": bought.item, "rev": part, "v": nv, "p": np, "target": {now: extra}, "vol_keys": [nk[0]],
           "labels": (WORKED_OUT, WORKED_OUT)}
    old["rev"] = S.Line(seg, old["name"], "revenue_part", h.units, dict(target), rev.sources)
    return inputs, [old, new], how + f" {bought.item}, bought in {now}, has its own lines."


GENERIC = {"revenue", "sales", "service", "product", "other", "total", "sold", "number", "volume", "million", "thousand", "and", "the", "for", "per", "from"}


def _words(text: str) -> set:
    return {re.sub(r"s$", "", w) for w in re.findall(r"[a-z]{3,}", text.lower())} - GENERIC


def _on_their_lines(h, seg: str, group: list):
    """The history with each volume or price of the whole segment put on the line it belongs to, when its name says which one (used oil
    collected: the oil line, not the services beside it)."""
    names = {_piece_name(p): _words(_piece_name(p)) for p in group}
    out, moved = copy.copy(h), False
    out.lines = []
    for x in h.lines:
        if x.kind == "measure" and S._key(x.segment) == S._key(seg) and S._key(x.of) in ("", S._key(seg)):
            hit = [n for n, w in names.items() if w & _words(x.item)]
            if len(hit) == 1:
                x, moved = copy.copy(x), True
                x.of = hit[0]
        out.lines.append(x)
    return (out if moved else h), moved


def _fill_sold(h, seg: str, now: int):
    """The history with a last year for a volume sold that the newest 10-K leaves out, when the volume collected is given for it: it
    moves as that did, and says so."""
    out = copy.copy(h)
    out.lines = list(h.lines)
    mine = [x for x in h.lines if x.kind == "measure" and S._key(x.segment) == S._key(seg) and not _is_price(x)
            and not NOT_VOLUME.search(x.item + " " + x.unit)]
    for n, x in enumerate(h.lines):
        if not any(x is m for m in mine) or RAW.search(x.item) or x.values.get(now) or not x.values.get(now - 1):
            continue
        raw = next((r for r in mine if RAW.search(r.item) and r.of == x.of and r.values.get(now) and r.values.get(now - 1)
                    and _words(r.item) & _words(x.item)), None)
        if raw is None:
            continue
        x = copy.copy(x)
        x.values = {**x.values, now: x.values[now - 1] * raw.values[now] / raw.values[now - 1]}
        x.sources = {**x.sources, now: (f"Estimated: no {now} number was found, so it moves as {raw.item[0].lower() + raw.item[1:]} did", "", "")}
        out.lines[n] = x
    return out


def _own_lines(h, seg: str, rev, group: list, between, years_out: list) -> Segment:
    """A segment built from the lines of revenue the company reports for it: volume x price where the line has its own volume, its own
    growth where it does not; one-off events and what the segments sell each other are apart."""
    now = years_out[0] - 1
    bought, events = _amounts(h, seg, group, "acquired"), _amounts(h, seg, group, "event")
    placed = {y for got in bought.values() for _, y, _, _ in got}
    inputs, pieces = [], []
    for x in group:
        name, once = _piece_name(x), {}
        for _, y, amount, _ in events.get(id(x), []):
            once[y] = once.get(y, 0.0) + amount
        line = copy.copy(x)
        line.values = {y: v - once.get(y, 0.0) for y, v in x.values.items()}
        got = _driver(h, seg, name, line, years_out, False)
        if got:
            ins, piece = got[0], got[1][0]
        else:
            share = {y: d for y, d in bought_growth(h, seg, name).share.items() if y not in placed}
            for _, y, amount, _ in bought.get(id(x), []):
                share[y] = share.get(y, 0.0) + amount / line.values[y - 1]
            i, _ = _grow_input(seg, line, name, h.units, share)
            _ease(i, years_out)
            ins, piece = [i], {"type": "growth", "name": name, "line": line, "key": i.key}
        piece["memo"] = [(f"of which {what}, bought in {y}", {y: amount}, src) for what, y, amount, src in bought.get(id(x), [])]
        inputs += ins
        pieces.append(piece)
        if once:
            label, src = f"{name}: {EVENTS}", events[id(x)][0][3]
            inputs.append(Input(f"{seg}|{label}", seg, label, h.units, LEVEL, once, {y: 0.0 for y in years_out},
                                "One-off work (" + ", ".join(f"{what} in {y}" for what, y, _, _ in events[id(x)]) + ") is not expected again.", _src(src)))
            pieces.append({"type": "growth", "name": label, "line": S.Line(seg, label, "revenue_part", h.units, once, dict(src.sources)),
                           "key": f"{seg}|{label}"})
    if between is not None:
        share = {y: v / (rev.values[y] - v) for y, v in between.values.items() if rev.values.get(y) and rev.values[y] != v}
        key = f"{seg}|{between.item}"
        inputs.append(Input(key, seg, f"{BETWEEN_NAME}, % of {SOLD_ROW[0].lower() + SOLD_ROW[1:]}", "", LEVEL, share, {y: share[now] for y in years_out},
                            f"What the segments sell each other, held at its {now} share ({_pct(share[now])}).", _src(between), pct=True))
        pieces.append({"type": "between", "name": BETWEEN_NAME, "line": between, "key": key})
    vxp = [pc["name"] for pc in pieces if pc["type"] == "vxp"]
    plan = {"pieces": pieces, "rev": rev, "own": True}
    if any(pc["type"] == "growth" for pc in pieces):
        plan["price"] = _price_row(h, seg, years_out)
    how = "The company's own lines of revenue" + (f", with {' and '.join(vxp)} from volume × price and the others at their own growth." if vxp
                                                  else ", each growing at its own rate.")
    return Segment(seg, "volume x price" if vxp else "growth", how, inputs, plan=plan)


PRICE_ROW = "Price growth of lines with no volume"


def _price_row(h, seg: str, years_out: list) -> Row:
    """What a line's prices grow at when the 10-K gives it no volume; the rest of its growth is volume. Only the costs use it."""
    from . import price_index
    ix, now = price_index.of(h, seg), years_out[0] - 1
    past = {y: ix.values[y] / ix.values[y - 1] - 1 for y in range(now - 4, now + 1)
            if y - 1 in h.years and ix.values.get(y) and ix.values.get(y - 1)} if ix else {}
    ahead = _trend({y: v for y, v in ix.values.items() if y <= now}, now, PRICE_START, PRICE_LONG_RUN, years_out, "")[0] if now in past else \
        {y: PRICE_LONG_RUN for y in years_out}
    return Row(PRICE_ROW, "%", {**past, **ahead}, "calc", note=f"estimated from US {ix.label}, easing to long-run inflation; the rest of their "
               "growth is volume" if past else "long-run inflation; the rest of their growth is volume", f=("input",))


def _reported_lines(h, seg: str, rev, years_out: list) -> Optional[Segment]:
    """The segment from the product or service lines the company reports, when it has more than one segment and its lines add up to the
    segment's revenue, with or without what the segments sell each other; else None."""
    now = years_out[0] - 1
    if rev is None or not rev.values.get(now) or getattr(h, "whole", False) or \
            len([s for s in h.segments or [] if S._key(s) not in ("total", "corporate")]) < 2:
        return None
    lines = [x for x in h.lines if x.segment == seg]
    parts = [x for x in lines if x.kind == "revenue_part" and not SURCHARGE.search(x.item) and not BETWEEN.search(x.item)]
    sold = [x for x in lines if x.kind in ("revenue_part", "other") and BETWEEN.search(x.item) and "%" not in x.unit and x.values.get(now)]
    for between in [None, *sold]:
        target = {y: v - (between.values.get(y, 0.0) if between else 0.0) for y, v in rev.values.items()}
        for group in _part_groups(parts, target):
            if len(group) < 2 or _split_rank(group) or not all(x.values.get(now) and x.values.get(now - 1) for x in group):
                continue
            if any(abs(sum(x.values[y] for x in group) - target[y]) > 0.5 * (len(group) + 1) + 1e-6 for y in target if all(y in x.values for x in group)):
                continue
            put, moved = _on_their_lines(h, seg, group)
            whole = None if moved else _driver(h, seg, seg, rev, years_out, False)
            if whole and whole[1][0]["basis"] != FROM_WEB:                 # the 10-K's own units for the whole segment say more
                return None
            return _own_lines(_fill_sold(put, seg, now), seg, rev, group if len(group) <= SIMPLE_MOST else _few(group, now, seg), between, years_out)
    return None


def _plan_segment(h, seg: str, years_out: list, simple: bool = False) -> Segment:
    lines = [x for x in h.lines if x.segment == seg]
    rev = next((x for x in lines if x.kind == "revenue" and x.values), None)
    parts = [x for x in lines if x.kind == "revenue_part"]
    measures = [x for x in lines if x.kind == "measure" and not PAID_FOR_A_DEAL.search(x.item)]
    prices = [x for x in measures if _is_price(x)]
    vols = [x for x in measures if not _is_price(x) and not (("%" in x.unit or "percent" in x.unit.lower() or A_SHARE.search(x.item))
                                                             and not FILLED.search(x.item))]     # a share of sales isn't a volume
    revenue = dict(rev.values) if rev else {}
    now = years_out[0] - 1
    if revenue and now not in revenue:                  # sold, closed or merged into another: nothing to grow from
        ins, piece = _growth_piece(h, seg, rev)
        return Segment(seg, "growth", f"The 10-Ks give no checked revenue for this segment after {max(revenue)}, so it is not "
                                      "projected.", ins, plan={"pieces": [piece], "rev": rev})
    # 1. volume x price for the whole segment, or for it less a surcharge (when the price leaves the surcharge out)
    fits = []
    if revenue:
        for target, sp in [(revenue, None)] + [({y: revenue[y] - x.values[y] for y in revenue if y in x.values}, x)
                                               for x in parts if SURCHARGE.search(x.item)]:
            f = _fit(target, vols, prices, now)
            if f:
                fits.append((f, target, sp))
    if fits:
        (spread, v, pr, factors), target, sp = min(fits, key=lambda t: t[0][0])
        inputs, piece = _volume_price(h, seg, seg, rev, v, pr, factors, target, sp, vols, years_out, simple)
        return Segment(seg, "volume x price", piece["how"], inputs, plan={"pieces": [piece], "rev": rev})
    # 2. the lines of revenue the company reports for the segment
    own = _reported_lines(h, seg, rev, years_out)
    if own is not None:
        return own
    #    or other pieces that add up to the segment (e.g. oil, gas, NGLs; or countries): each one built from
    #    volume x price where a pair fits it, otherwise grown at its own rate
    plain = [x for x in parts if not SURCHARGE.search(x.item)]
    whole = _driver(h, seg, seg, rev, years_out, False) if revenue else None       # the 10-K's own units for the whole segment
    for group in _part_groups(plain, revenue):
        if len(group) < 2 or not revenue or not all(now in x.values for x in group) or not all(
                abs(sum(x.values.get(y, 0) for x in group) - revenue[y]) <= 0.5 * len(group) + 1e-6
                for y in revenue if all(y in x.values for x in group)):
            continue
        inputs, pieces, used = [], [], set()
        for x in group:
            f = _fit(x.values, [v for v in vols if id(v) not in used], [q for q in prices if id(q) not in used],
                     now)
            if f:
                spread, v, pr, factors = f
                used |= {id(v), id(pr)}
                ins, piece = _volume_price(h, seg, _piece_name(x), x, v, pr, factors, dict(x.values), None,
                                           [v], years_out, simple)
            else:
                got = _driver(h, seg, _piece_name(x), x, years_out, True)
                ins, piece = (got[0], got[1][0]) if got else _growth_piece(h, seg, x)
            inputs += ins
            pieces.append(piece)
        vxp = [pc for pc in pieces if pc["type"] == "vxp"]
        if simple and not whole and _split_rank(group) < 2 and all(pc.get("basis") in (None, ESTIMATED) and not pc.get("fkey") for pc in pieces):
            return _one_price(h, seg, rev, group, years_out)
        weak = [x for x, pc in zip(group, pieces) if pc.get("basis") == ESTIMATED and x.values[now] >= BIG_PIECE * revenue[now]]
        if weak and (whole or _split_rank(group) == 2):       # real units for the segment beat an estimate per piece
            continue
        same = {pc["how"] for pc in vxp}
        how = (("Each piece of revenue is built from its own volume × price: " + (
            "; ".join(pc["name"] for pc in vxp) + ". " + next(iter(same)).replace(" for it,", " for them,").rstrip(".") if len(same) == 1 else
            "; ".join((f"{pc['name']}: " if pc.get("basis") else "") + pc["how"].rstrip(".") for pc in vxp)) + "." + (" The other pieces grow at their own rates." if len(vxp) <
                                                          len(pieces) else "")) if vxp else
               "The 10-Ks give no volumes and prices for this segment, so each piece of its revenue ("
               + ", ".join(pc["name"] for pc in pieces) + ") grows at its own rate.")
        return Segment(seg, "volume x price" if vxp else "growth", how, inputs, plan={"pieces": pieces, "rev": rev})
    # 3. the segment's own volume x price, one side worked out from the other, or from a price index
    got = whole or (_driver(h, seg, seg, rev, years_out, True) if revenue else None)
    if got:
        return Segment(seg, "volume x price", got[2], got[0], plan={"pieces": got[1], "rev": rev})
    # 4. one growth rate for the segment
    ins, piece = _growth_piece(h, seg, rev) if rev else ([], None)
    return Segment(seg, "growth", "Simple version: this segment's revenue grows at one rate." if simple and plain else
                   "The 10-Ks give no volumes, prices or pieces for this segment, so its revenue grows at one rate.", ins, plan={"pieces": [piece] if piece else [], "rev": rev})


SIMPLE_MOST, SIMPLE_SHARE = 6, 0.05          # simple version: at most six pieces, none under 5% of the segment


def _few(group: list, now: int, seg: str) -> list:
    """The largest pieces, and the rest added into "Other"."""
    total = sum(abs(x.values[now]) for x in group)
    big = [x for x in sorted(group, key=lambda x: -abs(x.values[now])) if abs(x.values[now]) >= SIMPLE_SHARE * total]
    keep = big if len(big) == len(group) <= SIMPLE_MOST else big[:SIMPLE_MOST - 1]
    rest = [x for x in group if not any(x is k for k in keep)]
    keep = [x for x in group if any(x is k for k in keep)]
    if len(rest) == 1:
        return keep + rest
    if rest:
        years = sorted(set.intersection(*[set(x.values) for x in rest]))
        keep.append(S.Line(seg, "Revenue: Other (" + ", ".join(_piece_name(x) for x in rest) + ")" if len(rest) < 4 else "Revenue: Other (smaller lines)",
                           "revenue_part", rest[0].unit, {y: sum(x.values[y] for x in rest) for y in years}))
    return keep


def _one_price(h, seg, rev, group, years_out) -> Segment:
    """Simple version of a segment whose pieces have no volumes: one price for all of them and a volume for each."""
    from . import price_index
    now, ix = years_out[0] - 1, price_index.of(h, seg)
    biggest = max(group, key=lambda x: abs(x.values.get(now) or 0))
    if S._key(seg) not in {k[0] for k in getattr(h, "price_index", {}) if not k[1]}:       # none picked for the segment: its largest piece's
        ix = price_index.of(h, seg, _piece_name(biggest)) or ix
    group = _few(group, now, seg)
    ys = [y for y in rev.values if ix is not None and ix.values.get(y)]
    if now not in ys or now - 1 not in ys or any((x.values.get(y) or 0) <= 0 for x in group for y in (now, now - 1)):
        got = [_growth_piece(h, seg, x) for x in group]
        return Segment(seg, "growth", "Simple version: each main piece of this segment's revenue grows at its own rate.",
                       [i for ins, _ in got for i in ins], plan={"pieces": [pc for _, pc in got], "rev": rev})
    unit = f"{now} = 100"
    p = S.Line(seg, "Price index", "measure", unit, _shape({y: ix.values[y] for y in ys}, now, 100), {now: (f"US {ix.label}, FRED", ix.url, ix.sid)})
    pg, p_why = _trend(p.values, now, PRICE_START, PRICE_LONG_RUN, years_out, "about long-run inflation")
    how = (f"Simple version: one price for the whole segment, estimated from US {ix.label} (a government index), and a volume for each "
           f"of its {len(group)} main lines of revenue (the rest of its growth).")
    inputs, pieces = [Input(f"{seg}|{p.item}", seg, p.item, unit, GROWTH, dict(p.values), pg, p_why, _src(p), worked_out=True)], []
    for x in group:
        name, target = _piece_name(x), {y: x.values[y] for y in ys if (x.values.get(y) or 0) > 0}
        v = S.Line(seg, f"{name}: volume index", "measure", unit, _shape({y: target[y] / ix.values[y] for y in target}, now, 100))
        vg, v_why = _trend(v.values, now, VOLUME_START, VOLUME_LONG_RUN, years_out, "a mature business's pace",
                           bought_growth(h, seg, _piece_name(x)).share)
        key = f"{seg}|{v.item}"
        inputs.append(Input(key, seg, v.item, unit, GROWTH, dict(v.values), vg, v_why, "", worked_out=True))
        pieces.append({"type": "vxp", "name": name, "rev": x, "v": v, "p": p, "chain": None, "target": target, "sp": None, "vol_keys": [key],
                       "fkey": None, "skey": None, "how": how, "basis": ESTIMATED, "labels": (ESTIMATED, ESTIMATED), "one_price": True})
    return Segment(seg, "volume x price", how, inputs, plan={"pieces": pieces, "rev": rev})


def _piece_name(x) -> str:
    return re.sub(r"^revenue(?: by [\w -]+)?:\s*", "", x.item, flags=re.I)


BY_PLACE = re.compile(r"\b(united states|u\.?s\.?a?|international|europe\w*|asia\w*|americas?|canada|mexico|china|japan|germany|"
                      r"france|united kingdom|emea|apac|foreign|countr\w+|geograph\w*|region\w*|domestic)\b", re.I)
BY_TIMING = re.compile(r"\b(timing|point in time|over time)\b", re.I)


def _split_rank(group: list) -> int:
    """What a split says about the business: by product first, then by country, then by when revenue is booked."""
    timing, place = (sum(bool(rx.search(x.item)) for x in group) for rx in (BY_TIMING, BY_PLACE))
    return 2 if timing * 2 >= len(group) else 1 if place * 2 >= len(group) else 0


def _part_groups(parts: list, revenue: dict) -> list:
    """Pieces of revenue that make one split (e.g. by product), the most useful split first. Pieces of several splits listed
    together without saying which is which are taken apart: neighbours that add up to the segment's revenue are one split."""
    def adds_up(g):
        ys = [y for y in revenue if all(y in x.values for x in g)]
        return bool(ys) and all(abs(sum(x.values[y] for x in g) - revenue[y]) <= 0.5 * len(g) + 1e-6 for y in ys)

    groups = {}
    for x in parts:
        if any(abs(v) > 1e-9 for v in x.values.values()):
            split = x.item.split(":")[0].lower() if ":" in x.item else ""
            groups.setdefault((tuple(sorted(x.values)), split), []).append(x)
    out = []
    for g in groups.values():
        runs, i = [], 0
        while len(g) > 3 and not adds_up(g) and i < len(g):
            end = next((j for j in range(len(g), i + 1, -1) if adds_up(g[i:j])), None)
            if end:
                runs.append(g[i:end])
            i = end or i + 1
        out += runs or [g]
    return sorted(out, key=lambda g: (_split_rank(g), -len(g)))


def _grow_input(seg, x, name=None, units="", share: dict = None) -> Input:
    used = usual_years(x.values)
    past = {y: x.values[y] for y in used} if len(used) > 1 else x.values
    g = _cagr(past)
    why = f"Its average growth {min(past)}-{max(past)} in the 10-Ks: {_pct(g or 0)} a year." + (_left_out(x.values, used) if past is not x.values else "")
    clean, changed = _without_deals({y: v for y, v in past.items() if v}, share or {})
    if changed and _cagr(clean) is not None:
        why = (f"Its average growth {min(past)}-{max(past)} in the 10-Ks without acquisitions: {_pct(_cagr(clean))} a year "
               f"({_pct(g or 0)} with them; they are taken out of {_years(changed)}).")
        g = _cagr(clean)
    return Input(f"{seg}|{x.item}", seg, name or x.item, units or x.unit, GROWTH, dict(x.values),
                 {}, why, _src(x), own=clean if changed else {}), (g or 0.0)


def _steps(i: Input, g: float, years_out: list) -> dict:
    """The average growth in every year, as long as a company can keep it up: faster growth starts at the most and eases to the
    long-run rate, a steeper fall slows to none."""
    if STEEPEST <= g <= FASTEST:
        return {y: g for y in years_out}
    start, end, n = (FASTEST, LONG_RUN, max(1, len(years_out) - 1)) if g > 0 else (STEEPEST, 0.0, max(1, len(years_out) - 1))
    i.why += f" That can't go on for {len(years_out)} years, so it starts at {_pct(start, 0)} and eases to {_pct(end, 0)} by {years_out[-1]}."
    return {y: start + (end - start) * k / n for k, y in enumerate(years_out)}


def _volume_price(h, seg, name, rev, v, p, factors, target, sp, vols, years_out, simple=False) -> tuple:
    """The inputs and the plan for one piece built as volume x price (x a steady factor) (+ a surcharge share)."""
    last = max(target)
    fname, funit, fvals, conv = _factor_meaning(v, p, h.units, factors)
    pct = funit == "%"
    chain = None if simple else _chain([x for x in vols if x.values.get(last)])
    chain = chain if chain and chain[2] is v else None
    inputs, vol_keys = [], []
    for x in ((chain[0], chain[1]) if chain else (v,)):
        i, g = _grow_input(seg, x, share=bought_growth(h, seg, name).share if not inputs else None)
        i.values = _steps(i, g, years_out)
        inputs.append(i)
        vol_keys.append(i.key)
    avg_f = sum(fvals.values()) / len(fvals)
    fkey = f"{seg}|{name}|factor"
    inputs.append(Input(fkey, seg, fname + ("" if name == seg else f" ({name})"), "" if pct else funit, LEVEL,
                        dict(fvals), {y: avg_f for y in years_out},
                        f"Worked out from the 10-K: {('revenue' if sp is None else 'revenue less ' + sp.item.lower())} "
                        f"÷ ({v.item.lower()} × {p.item.lower()}). Held at its {min(fvals)}-{max(fvals)} average "
                        f"({avg_f * 100:.1f}%)." if pct else
                        f"Worked out from the 10-K: {('revenue' if sp is None else 'revenue less ' + sp.item.lower())} "
                        f"÷ ({v.item.lower()} × {p.item.lower()}). Held at its {min(fvals)}-{max(fvals)} average "
                        f"({avg_f:,.1f}).", "", worked_out=True, pct=pct))
    i, g = _grow_input(seg, p)
    i.values = _steps(i, g, years_out)
    inputs.append(i)
    skey = None
    if sp is not None:
        share = {y: sp.values[y] / target[y] for y in target if y in sp.values and target[y]}
        skey = f"{seg}|{sp.item}"
        fuel = FP.ahead(getattr(h, "fuel_price", None), last, years_out) if "fuel" in sp.item.lower() else {}
        inputs.append(Input(skey, seg, f"{sp.item} as a share of revenue before it", "", LEVEL, share,
                            {y: share[last] * (fuel[y] / fuel[last] if fuel else 1.0) for y in years_out},
                            f"Its {last} share ({share[last] * 100:.1f}%) moves with the {h.fuel_price.name}: ${fuel[last]:,.2f} a gallon in {last}, "
                            f"${h.fuel_price.latest:,.2f} on {h.fuel_price.day}, held after that. The fuel cost in the Cost Build starts from the same prices. "
                            f"{h.fuel_price.source()}" if fuel else
                            f"Held at its {last} share ({share[last] * 100:.1f}%): it follows fuel prices, which are "
                            f"hard to forecast. It ranged {min(share.values()) * 100:.1f}% to "
                            f"{max(share.values()) * 100:.1f}% in {min(share)}-{max(share)}.", _src(sp), pct=True))
    how = (f"{v.item}" + (f" ({chain[0].item.lower()} × {chain[1].item.lower()})" if chain else "")
           + f" × {fname.lower()} × {p.item.lower()} gives " + ("revenue" if name == seg else name.lower() + " revenue")
           + (f" before {sp.item.lower()}; {sp.item.lower()} is added as a share of it." if sp else "."))
    return inputs, {"type": "vxp", "name": name, "rev": rev, "v": v, "p": p, "chain": chain, "target": target,
                    "sp": sp, "vol_keys": vol_keys, "fkey": fkey, "skey": skey, "how": how}


def _growth_piece(h, seg, x) -> tuple:
    i, g = _grow_input(seg, x, _piece_name(x), h.units, bought_growth(h, seg, _piece_name(x) if x.kind == "revenue_part" else "").share)
    return [i], {"type": "growth", "name": _piece_name(x), "line": x, "key": i.key}


# ------------------------------------------------------------------------------------------------ working it out

def compute(a: Analysis, edits: dict = None) -> Analysis:
    """Work out every row from the inputs. edits: {input key: {year: value}} replacing the app's values."""
    edits = edits or {}
    last = a.actual[-1]
    for s in a.segments:
        by = {i.key: i for i in s.inputs}
        val = {i.key: {**i.values, **edits.get(i.key, {})} for i in s.inputs}
        s.rows, s.revenue = [], {}

        def chained(key):
            i = by[key]
            out = {y: i.history[y] for y in a.actual if y in i.history}
            prev = i.history.get(last)
            for y in a.projected:
                if i.mode == GROWTH:
                    prev = None if prev is None else prev * (1 + val[key][y])
                    out[y] = prev
                else:
                    out[y] = val[key][y]
            return out

        def how(key):                                    # the Excel formula behind an input row
            i = by[key]
            return ("grow", {y: val[key][y] for y in a.projected}) if i.mode == GROWTH else ("input",)

        pieces = s.plan["pieces"]
        single = len(pieces) == 1
        total = {}
        piece_rows = []
        for pc in pieces:
            if pc["type"] == "between":                         # a share of everything above it
                s.rows.append(Row(SOLD_ROW, a.units, dict(total), "calc", f=("sum", list(piece_rows))))
                sold, share = s.rows[-1], Row(by[pc["key"]].name, "%", chained(pc["key"]), "input", pc["key"], by[pc["key"]].source, f=how(pc["key"]))
                rev = {y: pc["line"].values[y] for y in a.actual if y in pc["line"].values} | {y: total[y] * share.values[y] for y in a.projected}
                s.rows += [share, Row(pc["name"], a.units, rev, "calc", source=_src(pc["line"]), f=("mul", sold, share))]
                piece_rows = [sold, s.rows[-1]]
            elif pc["type"] == "growth":
                vals = chained(pc["key"])
                rev = vals
                s.rows.append(Row(pc["name"] if not single else f"{s.name} revenue", a.units, vals, "input",
                                  pc["key"], by[pc["key"]].source, f=how(pc["key"])))
                piece_rows.append(s.rows[-1])
            elif pc.get("four"):
                from . import deep_build
                rows, rev = deep_build.rows(a, s, pc, chained, how, single)
                s.rows += rows
                piece_rows.append(rows[-1])
            else:
                rows, rev = (_pv_rows if pc.get("basis") else _vxp_rows)(a, s, pc, chained, by, single, how)
                s.rows += rows
                piece_rows.append(rows[-1])
            for y, v in rev.items():
                if v is not None:
                    total[y] = total.get(y, 0.0) + v
            s.rows += [Row(name, a.units, vals, "calc", source=_src(src), note="part of the line above") for name, vals, src in pc.get("memo") or []]
        if not single:
            s.rows.append(Row(f"{s.name} revenue", a.units, total, "total", source=_src(s.plan.get("rev")),
                              f=("sum", piece_rows)))
        total = _deal_rows(a, s, total)
        s.revenue = total
        s.rows.append(Row("Growth", "%", {y: total[y] / total[y - 1] - 1 for y in total
                                          if y - 1 in total and total[y - 1]}, "growth", f=("growth", s.rows[-1])))
        deals = s.plan.get("bought")
        if deals is not None and any(deals.share.values()):
            s.rows.append(Row(WITHOUT_DEALS, "%", {y: v for y, v in deals.organic.items() if y in a.actual}, "growth", source=deals.source,
                              basis=REPORTED))
    if a.other_share is not None:
        for y in a.projected:
            a.other[y] = sum(s.revenue.get(y, 0) for s in a.segments) * a.other_share / (1 - a.other_share)
    a.total = {y: sum(s.revenue.get(y, 0.0) for s in a.segments) + a.other.get(y, 0.0) for y in a.years}
    if a.joined is not None:
        join(a, a.joined.name)
    return a


def join(a: Analysis, name: str) -> Segment:
    """One segment holding all of the company's revenue, for costs that are given once for all of it."""
    if a.joined is None:
        a.joined = Segment(name, "sum", "The lines of revenue added up.", [], plan={"pieces": []})
    s = a.joined
    parts = [r for x in a.segments for r in x.rows if r.name == f"{x.name} revenue"]
    exact = len(parts) == len(a.segments) and all(abs(v or 0) <= 0.5 for v in a.other.values())
    s.revenue = dict(a.total)
    s.rows = [Row(f"{name} revenue", a.units, s.revenue, "calc", f=("sum", parts) if exact else ("input",))]
    s.deal_share = None
    return s


def revenue_share(a: Analysis, name: str) -> Optional[tuple]:
    """(the last 10-K's year, this segment's share of the company's revenue in it), or None for one with no revenue (corporate)."""
    y, s = a.actual[-1], cost_segments(a).get(name)
    if s is None or not s.revenue.get(y) or not a.total.get(y):
        return None
    return y, s.revenue[y] / a.total[y]


def cost_segments(a: Analysis) -> dict:
    """{name: segment} the costs can belong to."""
    out = {s.name: s for s in a.segments}
    if a.joined is not None:
        out[a.joined.name] = a.joined
    return out


LINES_MOST = 6


def by_line(h) -> tuple:
    """(the history with a segment for each line of revenue, the segment they come from) when the company reports one segment and
    its 10-Ks split that segment's revenue by product or type (Norwegian Cruise Line: passenger tickets, and onboard); else (h, "")."""
    segs = [x for x in (h.segments or []) if S._key(x) not in ("total", "corporate")]
    if len(segs) != 1 or getattr(h, "whole", False):
        return h, ""
    seg = segs[0]
    mine = [x for x in h.lines if x.segment == seg]
    rev = next((x for x in mine if x.kind == "revenue" and x.values), None)
    if rev is None:
        return h, ""
    now = max(rev.values)
    parts = [x for x in mine if x.kind == "revenue_part" and not SURCHARGE.search(x.item)]
    group = next((g for g in _part_groups(parts, rev.values) if _split_rank(g) == 0 and 2 <= len(g) <= LINES_MOST and all(
        x.values.get(now, 0) > 0 and x.values.get(now - 1, 0) > 0 for x in g) and all(
        abs(sum(x.values[y] for x in g) - rev.values[y]) <= 0.5 * len(g) + 1e-6 for y in rev.values if all(y in x.values for x in g))), None)
    if group is None:
        return h, ""
    names = {_piece_name(x): x for x in group}
    if len(names) < len(group):
        return h, ""
    ahead = list(range(now + 1, now + 6))
    pieces = _plan_segment(h, seg, ahead).plan["pieces"]
    if len(pieces) > 1 and any(pc["type"] == "vxp" and pc.get("basis") != ESTIMATED for pc in pieces):                         # each line already has its own volume and price (oil, gas)
        return h, ""
    whole = _driver(h, seg, seg, rev, ahead, False)
    vol = whole[1][0]["v"] if whole else next((pc["v"] for pc in pieces if pc["type"] == "vxp" and pc.get("basis") != ESTIMATED), None)
    units = [m for m in h.lines if vol is not None and m.kind == "measure" and (m.item, m.basis) == (vol.item, vol.basis)]     # the whole segment's volume (cruise days): each line sells it
    out = copy.copy(h)
    out.segments = list(names) + [x for x in h.segments if x != seg]
    lines = []
    for name, x in names.items():
        lines.append(S.Line(name, "Revenue", "revenue", x.unit, dict(x.values), dict(x.sources)))
        for m in units:
            m = copy.copy(m)
            m.segment, m.of = name, ""
            lines.append(m)
        for m in h.lines:                            # its own volumes and prices come along
            if m.kind in ("measure", "change", "acquired") and S._key(m.segment) in (S._key(seg), "total") and S._key(m.of) == S._key(name):
                m = copy.copy(m)
                m.segment, m.of = name, ""
                lines.append(m)
    out.lines = lines + [x for x in h.lines if x.segment != seg and not (x.kind in ("measure", "change", "acquired") and x.segment == "Total")]
    if getattr(h, "price_index", None):
        out.price_index = dict(h.price_index)
        for name in names:
            got = h.price_index.get((S._key(seg), S._key(name))) or h.price_index.get((S._key(seg), ""))
            if got is not None:
                out.price_index[(S._key(name), "")] = got
    return out, seg


def _deal_rows(a: Analysis, s: Segment, total: dict) -> dict:
    """A business bought or sold (Projection building): its revenue joins or leaves the segment from the year the deal
    closes. The total before it is renamed '... before deals' so the segment's revenue line stays last."""
    deals = a.deals.get(s.name) or []
    s.deal_share = {}
    if not deals:
        return total
    before = s.rows[-1]
    before.name = f"{s.name} revenue before deals"
    rows = [before]
    out = dict(total)
    for d in deals:
        label, amounts = d[0], d[1]
        share = len(d) > 3 and d[3]                # amounts are shares of the segment's revenue (a sale of part of it)
        vals = {y: (total.get(y, 0.0) * amounts.get(y, 0.0) if share else amounts.get(y, 0.0)) for y in a.projected}
        s.rows.append(Row(label, a.units, vals, "input", note="from Projection building", f=("input",),
                          math=("part", before, amounts) if share else None))
        rows.append(s.rows[-1])
        for y, v in vals.items():
            out[y] = out.get(y, 0.0) + v
    s.rows.append(Row(f"{s.name} revenue", a.units, out, "total", f=("sum", rows)))
    s.deal_share = {y: out[y] / total[y] for y in a.projected if total.get(y)}
    return out


def _pv_rows(a, s, pc, chained, by, single, how) -> tuple:
    """The rows of a volume x price line where one side is worked out from the other."""
    rows, last = [], a.actual[-1]
    for x, basis in zip((pc["v"], pc["p"]), pc["labels"]):
        k = f"{s.name}|{x.item}"
        rows.append(Row(x.item, x.unit, chained(k), "input", k, _src(x), f=how(k), basis=basis))
    show = rows
    if pc.get("one_price"):                                  # the price is on the table once, above the first piece
        there = next((r for r in s.rows if r.input_key == rows[1].input_key), None)
        rows = [rows[0], there or rows[1]]
        show = rows[:1] if there else rows[::-1]
    vols, prices = rows[0].values, rows[1].values
    rev = {y: pc["rev"].values[y] for y in a.actual if y in pc["rev"].values}
    rev[last] = pc["target"][last]
    for y in a.projected:
        rev[y] = rev[y - 1] * (vols[y] / vols[y - 1]) * (prices[y] / prices[y - 1])
    return show + [Row(f"{s.name} revenue" if single else f"{pc['name']} revenue", a.units, rev, "total" if single else "sub",
                       source=_src(pc["rev"]), note="volume × price", f=("chain", rows[:2]))], rev


def _vxp_rows(a, s, pc, chained, by, single, how) -> tuple:
    """The rows of one volume x price piece and its revenue."""
    rows = []
    if pc["chain"]:
        a_, b_, c_, power = pc["chain"]
        ra, rb = chained(f"{s.name}|{a_.item}"), chained(f"{s.name}|{b_.item}")
        vols = {y: c_.values[y] for y in a.actual if y in c_.values}
        for y in a.projected:
            vols[y] = vols[y - 1] * (ra[y] / ra[y - 1]) * (rb[y] / rb[y - 1])
        rows += [Row(a_.item, a_.unit, ra, "input", f"{s.name}|{a_.item}", _src(a_), f=how(f"{s.name}|{a_.item}")),
                 Row(b_.item, b_.unit, rb, "input", f"{s.name}|{b_.item}", _src(b_), f=how(f"{s.name}|{b_.item}"))]
        rows.append(Row(c_.item, c_.unit, vols, "calc", source=_src(c_),
                        note=f"{a_.item} × {b_.item.lower()}" + (f" ÷ {1 / power:,.0f}" if power < 1 else ""),
                        f=("chain", [rows[0], rows[1]])))
    else:
        v = pc["v"]
        vols = chained(f"{s.name}|{v.item}")
        rows.append(Row(v.item, v.unit, vols, "input", f"{s.name}|{v.item}", _src(v), f=how(f"{s.name}|{v.item}")))
    vol_row = rows[-1]
    fi = by[pc["fkey"]]
    fac = chained(pc["fkey"])
    p = pc["p"]
    prices = chained(f"{s.name}|{p.item}")
    base = {y: pc["target"][y] for y in a.actual if y in pc["target"]}
    for y in a.projected:
        base[y] = base[y - 1] * (vols[y] / vols[y - 1]) * (prices[y] / prices[y - 1]) * (fac[y] / fac[y - 1])
    sp = pc["sp"]
    own = f"{s.name} revenue" if single else f"{pc['name']} revenue"
    rows += [Row(fi.name, "%" if fi.pct else fi.unit, fac, "input", fi.key, note="worked out from the 10-K",
                 f=how(fi.key)),
             Row(p.item, p.unit, prices, "input", f"{s.name}|{p.item}", _src(p), f=how(f"{s.name}|{p.item}"))]
    fac_row, price_row = rows[-2], rows[-1]
    grows = ("chain", [vol_row, fac_row, price_row])
    if sp is None:
        rev = {y: pc["rev"].values[y] for y in a.actual if y in pc["rev"].values} | {y: base[y] for y in a.projected}
        last = a.actual[-1]
        start = base.get(last)                      # the projection grows from the fitted target, not the reported
        rows.append(Row(own, a.units, rev, "total" if single else "sub", source=_src(pc["rev"]),
                        note=f"{rows[-3].name if pc['chain'] else rows[0].name} × {fi.name.lower()} × {p.item.lower()}",
                        f=grows if start is None or abs(start - rev.get(last, start)) < 1e-9
                        else ("chain_from", start, [vol_row, fac_row, price_row])))
        return rows, rev
    rows.append(Row(f"Revenue before {sp.item.lower()}", a.units, base, "calc",
                    note=f"{(rows[2] if pc['chain'] else rows[0]).name} × {fi.name.lower()} × {p.item.lower()}",
                    f=grows))
    base_row = rows[-1]
    share = chained(pc["skey"])
    extra = {y: sp.values[y] for y in a.actual if y in sp.values} | {y: base[y] * share[y] for y in a.projected}
    rev = {y: pc["rev"].values[y] for y in a.actual if y in pc["rev"].values} | {
        y: base[y] + extra[y] for y in a.projected}
    rows.append(Row(by[pc["skey"]].name, "%", share, "input", pc["skey"], _src(sp), f=how(pc["skey"])))
    rows.append(Row(sp.item, a.units, extra, "calc", source=_src(sp), f=("mul", base_row, rows[-1])))
    rows.append(Row(own, a.units, rev, "total" if single else "sub", source=_src(pc["rev"]),
                    f=("sum", [base_row, rows[-1]])))
    return rows, rev


def is_driver(row: Row) -> bool:
    """A percent or rate behind a line (its % of revenue, its growth): shown indented under it."""
    return row.kind not in ("total", "sub") and not (row.f and row.f[0] == "ref") and (
        row.kind == "growth" or row.unit == "%" or bool(row.f and row.f[0] in ("growth", "div", "share", "or", "staffed_gap")))


def shown(rows: list) -> list:
    """The rows as shown: compute() lists a line's drivers just before it, and each goes just below the line it drives. A result
    (growth, a margin, the operating ratio) already follows its line."""
    out, pending = [], []
    for row in rows:
        if row.name.endswith(", % of revenue"):          # first, right under its line
            pending.insert(0, row)
        elif is_driver(row) and row.kind != "growth" and not (row.f and row.f[0] in ("growth", "or")) and not row.name.endswith("margin"):
            pending.append(row)
        elif is_driver(row):
            out.append(row)
        elif row.kind in ("total", "sub"):
            out += pending + [row]
            pending = []
        else:
            out += [row] + pending
            pending = []
    return out + pending


def share_row(name: str, values: dict, revenue: dict, f: tuple = None) -> Row:
    """A line as a percent of revenue."""
    return Row(f"{name}, % of revenue", "%", {y: v / revenue[y] for y, v in values.items() if v is not None and revenue.get(y)}, "calc", f=f)


# ------------------------------------------------------------------------------------------------ guidance

def _guided(seg: str, guides: list) -> list:
    """Management's numeric revenue guidance for this segment (or the whole company when there is one segment)."""
    out = []
    for g in guides or []:
        if not g.checked or not g.has_numbers or g.metric not in ("revenue_growth", "revenue"):
            continue
        a, b = S._key(g.segment or "Total"), S._key(seg)
        if a == b or (a and b and (a in b or b in a)):
            out.append(g)
    return out


def _measure(g, rev: dict) -> Optional[float]:
    """The guided number as the projection gives it (a CAGR, a growth or a level), in the guide's units."""
    b = g.to_year
    if b is None or b not in rev:
        return None
    if g.metric == "revenue":
        return rev[b]
    a = g.from_year if g.basis in ("CAGR", "average", "change") and g.from_year else b - 1
    if a not in rev or rev[a] <= 0:
        return None
    return ((rev[b] / rev[a]) ** (1 / (b - a)) - 1) * 100


def _target(g, now: float) -> Optional[float]:
    lo, hi = g.low, g.high
    if g.bound == "about" or (lo is not None and hi is not None and lo == hi):
        return lo if lo is not None else hi
    if lo is not None and now < lo:
        return lo
    if hi is not None and now > hi and g.bound != "at least":
        return hi
    return None


def _apply_guidance(a: Analysis, s: Segment, guides: list) -> None:
    """Move the segment's volume growth (or every piece's growth) in the guided years just enough to land inside
    management's range, and say so."""
    for g in _guided(s.name, guides):
        compute(a)
        now = _measure(g, s.revenue)
        if now is None or g.to_year <= a.actual[-1]:
            continue
        aim = _target(g, now)
        src = (g.sources[0]["document"] + ", p." + str(g.sources[0]["page"]) + ": \"" + g.sources[0]["quote"] + "\""
               if g.sources else "")
        what = f"{s.name} revenue {g.period_text()}: {g.range_text()}"
        vxp = [pc for pc in s.plan["pieces"] if pc["type"] == "vxp"]
        if vxp:                                   # the count in each volume x price piece (shipments, barrels)
            keys = []
            for pc in vxp:
                pick = [pc["slots"]["busy"]] if pc.get("four") else [k for k in pc["vol_keys"] if _is_count(k.split("|", 1)[1])]
                keys += pick[:1] or pc["vol_keys"][:1]
            if s.plan.get("own"):                 # the lines beside it move too
                keys += [pc["key"] for pc in s.plan["pieces"] if pc["type"] == "growth" and not pc["name"].endswith(EVENTS)]
        else:
            keys = [i.key for i in s.inputs if i.mode == GROWTH]
        if aim is None:
            for i in s.inputs:
                if i.key in keys:
                    extra = (f" Gives {now:.1f}" + ("%" if g.metric != "revenue" else "") +
                             f", inside management's guidance ({what}), so no change. From {src}.")
                    i.why += extra
                    for y in a.projected:
                        if y <= g.to_year:
                            i.reasons[y] = i.reasons.get(y, "") + extra
            continue
        years = [y for y in a.projected if y <= g.to_year]
        base = {k: {y: next(i for i in s.inputs if i.key == k).values[y] for y in years} for k in keys}

        def at(d):
            for k in keys:
                inp = next(i for i in s.inputs if i.key == k)
                for y in years:
                    inp.values[y] = base[k][y] + d
            compute(a)
            return _measure(g, s.revenue)

        lo_d, hi_d = -0.5, 0.5
        for _ in range(60):
            mid = (lo_d + hi_d) / 2
            if at(mid) < aim:
                lo_d = mid
            else:
                hi_d = mid
        d = (lo_d + hi_d) / 2
        at(d)
        side = "low" if g.low is not None and abs(aim - g.low) < 1e-9 and g.low != g.high else \
               "high" if g.high is not None and abs(aim - g.high) < 1e-9 and g.low != g.high else "middle"
        for k in keys:
            inp = next(i for i in s.inputs if i.key == k)
            u = "%" if g.metric != "revenue" else ""
            moved = (f"{'raised' if d > 0 else 'lowered'} by {abs(d) * 100:.1f} points a year to meet management's "
                     f"guidance at its {side} end: {what} ({src}). That gives {aim:.1f}{u}; history alone gave "
                     f"{now:.1f}{u}.")
            inp.why += f" In {_span(years)} it is {moved} Later years go back to the history."
            for y in years:
                inp.reasons[y] = inp.reasons.get(y, inp.why) + " It is " + moved
        a.notes.append(f"{s.name}: projections moved to meet management's guidance ({what}).")


# ------------------------------------------------------------------------------------------------ the analysis

def _with_revenue(h) -> list:
    """The revenue lines of the company's segments (not its total or corporate)."""
    names = {s for s in (h.segments or []) if S._key(s) not in ("total", "corporate")}
    return [x for x in h.lines if x.kind == "revenue" and x.segment in names and x.values]


def _ease(i, projected: list) -> None:
    """The whole company on one line: its last three years' growth (a year of purchases can't go on: held between -5%
    and 12%), easing in even steps to the long-run rate, as the exported model does."""
    past = i.own or i.history
    ys = usual_years(past)[-4:]
    if len(ys) < 2:                                       # the newest year is the odd one: all there is
        ys = sorted(y for y, v in past.items() if v)[-4:]
    if len(ys) < 2 or past[ys[0]] <= 0 or past[ys[-1]] <= 0:
        return
    seen = (past[ys[-1]] / past[ys[0]]) ** (1 / (ys[-1] - ys[0])) - 1
    start, n = min(max(seen, -0.05), 0.12), max(1, len(projected) - 1)
    i.values = {y: start + (LONG_RUN - start) * k / n for k, y in enumerate(projected)}
    i.why = (f"Starts at the {ys[0]}-{ys[-1]} growth of {seen * 100:.1f}% a year"
             + (" without acquisitions" if i.own else "") + (f", held at {start * 100:.0f}%" if abs(start - seen) > 1e-9 else "")
             + f", and eases to {LONG_RUN * 100:.0f}% (the economy's long-run pace) by {projected[-1]}.")


def buildable(h) -> bool:
    """Whether the 10-Ks gave any segment revenue that could be checked: without it there is nothing to project."""
    return bool(_with_revenue(h))


def build(h, guides: list = None, n_years: int = 5, simple: bool = False) -> Analysis:
    """The app's starting segment analysis from the 10-K history (and management's guidance, when read)."""
    if not buildable(h):
        raise ValueError("The 10-Ks give no checked segment revenue to build from.")
    deep = getattr(h, "deep", False) and not simple
    h, whole_seg = by_line(h)
    newest = max(y for x in _with_revenue(h) for y in x.values)       # a later year with only the total can't be split
    actual = [y for y in sorted(h.years) if y <= newest]
    last = actual[-1]
    projected = [last + i for i in range(1, n_years + 1)]
    segs = [x for x in (h.segments or []) if S._key(x) not in ("total", "corporate")]
    a = Analysis(h.units, actual, projected, [_plan_segment(h, s, projected, simple) for s in segs], simple=simple)
    if deep:
        from . import deep_build
        deep_build.improve(h, a)                  # two volume and two price lines for the large segments
    for s in a.segments:
        s.plan["bought"] = bought_growth(h, s.name)
        for i in s.inputs:
            if not i.values:                      # a growth input: its average growth in every projected year
                past = i.own or i.history
                used = usual_years(past)
                i.values = _steps(i, _cagr({y: past[y] for y in used} if len(used) > 1 else past) or 0.0, projected)
            if getattr(h, "whole", False) and i.mode == GROWTH and s.method == "growth":
                _ease(i, projected)
        _set_reasons(s.inputs, projected)
    total = next((x for x in h.lines if x.segment == "Total" and x.kind == "revenue"), None)
    if max(h.years) > last:
        a.notes.append(f"The 10-Ks' segment numbers that could be checked stop at {last}, so the projections start "
                       f"from {last}.")
    compute(a)
    if total:
        diff = {y: total.values[y] - sum(s.revenue.get(y, 0) for s in a.segments) for y in actual if y in total.values}
        small = all(abs(v) <= max(1.0, 0.005 * total.values[y]) for y, v in diff.items())
        share = (diff[last] / total.values[last]) if last in diff and total.values[last] else 0
        a.other = dict(diff)
        none = not small and last in diff and abs(total.values[last] - diff[last]) < 1e-9     # the segments have no revenue to tie the rest to
        for y in projected:
            a.other[y] = diff.get(last, 0.0) if none else 0.0
        a.notes.append("The segments add up to the reported total apart from rounding." if small else
                       f"The segments add up to no revenue in {last}, so the rest of the reported total is held at its {last} level."
                       if none else
                       f"Corporate and eliminations: the reported total less the segments, held at {share * 100:.1f}% "
                       "of the segments' revenue.")
        if not small and not none:
            a.other_share = share
    if whole_seg:
        s = join(a, whole_seg)                    # guidance for the whole segment moves all of its lines
        s.inputs, s.plan["pieces"] = [i for x in a.segments for i in x.inputs], [pc for x in a.segments for pc in x.plan["pieces"]]
        _apply_guidance(a, s, guides)
        s.inputs, s.plan["pieces"] = [], []
    for s in a.segments:
        _apply_guidance(a, s, [g for g in guides or [] if not whole_seg or S._key(g.segment or "Total") == S._key(s.name)])
    return compute(a)


# ------------------------------------------------------------------------------------------------ the downside

def _yoy(hist: dict) -> dict:
    ys = sorted(y for y in hist if hist[y])
    return {b: hist[b] / hist[a] - 1 for a, b in zip(ys, ys[1:]) if hist[a] > 0 and hist[b] > 0}


def downside(base: Analysis) -> Analysis:
    """A recession like the XPO model's downside ("freight recession 2027-29, harsher than 2023; recovery 2030"): the
    first projected year as in the base case; the next three a recession sized from the company's own worst year in
    the 10-Ks (75% of it, then 125% at the trough, then 40%); price growth at half its slowest year (a quarter at the
    trough); from the fifth year back to the base case. Management's guidance is not used for the recession years."""
    a = copy.deepcopy(base)
    a.case = "downside"
    a.notes = []
    rec = a.projected[1:4]
    after = a.projected[4:]
    for s in a.segments:
        prices = {f"{s.name}|{pc['p'].item}" for pc in s.plan["pieces"] if pc["type"] == "vxp"} | {i.key for i in s.inputs if i.slot == "charge"}
        for i in s.inputs:
            for y in a.projected:
                if y not in rec:
                    i.reasons[y] = ("Recovery: back to the base case. " if y in after else
                                    "Same as the base case. ") + i.reasons.get(y, i.why)
            if i.slot in ("size", "lift"):            # the fleet stays and works less; the price itself takes the slowdown
                for y in rec:
                    i.values[y] = 0.0
                    i.reasons[y] = "Downside: stays level. " + ("The whole fall in volume is in the line below." if i.slot == "size" else
                                                                "The whole slowdown in price is in the line above.")
                i.why = "Downside case. " + summary(i)
                continue
            yoy = _yoy(i.whole or i.history) if i.mode == GROWTH else {}
            if not yoy:
                for y in rec:
                    i.reasons[y] = "Same as the base case (the recession moves volumes and prices, not this). " + \
                                   i.reasons.get(y, i.why)
                continue
            wy = min(yoy, key=yoy.get)
            w = yoy[wy]
            seen = f"its {'slowest' if w > 0 else 'worst'} year in the 10-Ks ({wy}: {_pct(w)})"
            if i.key in prices and w > 0:
                steps, words = PRICE_RECESSION, ("half of", "a quarter of", "half of")
            else:
                if w > MIN_FALL:
                    seen += "; it never fell more than 1%, so a 1% fall is used instead"
                    w = MIN_FALL
                steps, words = RECESSION, ("75% of", "125% of", "40% of")
            labels = ("first recession year", "the trough, harsher than anything in the 10-Ks", "last recession year")
            for y, k, wd, lab in zip(rec, steps, words, labels):
                i.values[y] = w * k
                i.reasons[y] = (f"Downside, {lab}: {wd} {seen}, like the XPO model's downside case (a freight "
                                "recession harsher than 2023).")
            i.why = "Downside case. " + summary(i)
        for i in s.inputs:                            # a business bought this year falls with the rest of the segment
            lead = next((x for x in s.inputs if x.key == i.follows), None) if i.follows else None
            for y in rec if lead else []:
                i.values[y], i.reasons[y] = lead.values[y], lead.reasons[y]
            if lead:
                i.why = ""
            if not i.why.startswith("Downside case."):
                i.why = "Downside case. " + summary(i)
    a.notes.append(f"Downside: {a.projected[0]} as in the base case; {_span(rec)} a recession sized from each "
                   f"segment's worst year in the 10-Ks (harsher at the trough, like the XPO model's downside); "
                   f"{_span(after)} back to the base case.")
    return compute(a)
