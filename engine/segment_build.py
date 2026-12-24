"""Milestone 10 step c: the segment analysis: revenue by segment, built from volume x price where the 10-Ks give a
volume and a price, otherwise from growth by piece (e.g. by country), with the app's own projections that the user
can change.

    build(history, guides, years=5, simple=False) -> Analysis   the app's starting projections, with the reason for
                                                                 every input in every year
    downside(base) -> Analysis                         a recession like the XPO model's downside case
    compute(analysis, edits=None) -> Analysis          every row worked out again after the user changes inputs
    explain(input, edits) -> [(years, value, reason)]  the reasons by year, years with the same reason together

simple=True keeps volume x price but with fewer inputs: one volume (e.g. pounds per day) instead of the pieces that
multiply to it (shipments per day x weight per shipment), and one growth rate for a segment built from pieces that have
no volumes (e.g. countries).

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

GROWTH, LEVEL = "growth", "level"           # an input is a yearly growth rate, or the value itself (days, a %)
MAX_SPREAD = 0.03                           # a factor that moves less than this (spread / average) counts as steady
RECESSION = (0.75, 1.25, 0.4)               # downside years 2-4: shares of the worst year in the 10-Ks (trough harsher)
PRICE_RECESSION = (0.5, 0.25, 0.5)          # downside price growth: shares of its slowest year in the 10-Ks
LONG_RUN = 0.03                              # about long-run nominal GDP growth, as in engine/model_build.py
MIN_FALL = -0.01                            # a volume that never fell in the 10-Ks still falls 1% in a recession
PRICE_WORDS = re.compile(r"\$|price|revenue per|yield|per hundredweight|per cwt|per unit|per barrel|per boe|"
                         r"per mcf|realized", re.I)
SURCHARGE = re.compile(r"fuel surcharge|surcharge", re.I)
ADJUSTABLE = re.compile(r"shipment|unit|production|volume|count|tons|boe|barrel|passeng|customer|store", re.I)
NOT_A_COUNT = re.compile(r"average|weight|per shipment|per unit|size|length", re.I)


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
        return pct_text(v)
    if unit == money:
        return "–" if abs(v) < 0.5 else f"{v:,.0f}"
    if abs(v) >= 100:
        return f"{v:,.0f}"
    return f"{v:,.2f}"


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
    return f"{v:,.1f}" + (f" {i.unit}" if i.unit else "")


def _span(ys: list) -> str:
    return str(ys[0]) if len(ys) == 1 else f"{ys[0]}-{ys[-1]}"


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


def _plan_segment(h, seg: str, years_out: list, simple: bool = False) -> Segment:
    lines = [x for x in h.lines if x.segment == seg]
    rev = next((x for x in lines if x.kind == "revenue"), None)
    parts = [x for x in lines if x.kind == "revenue_part"]
    measures = [x for x in lines if x.kind == "measure"]
    prices = [x for x in measures if _is_price(x)]
    vols = [x for x in measures if not _is_price(x)]
    revenue = dict(rev.values) if rev else {}
    now = years_out[0] - 1
    if revenue and now not in revenue:                  # sold, closed or merged into another: nothing to grow from
        ins, piece = _growth_piece(seg, rev, h.units)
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
    # 2. pieces of revenue that add up to the segment (e.g. oil, gas, NGLs; or countries): each one built from
    #    volume x price where a pair fits it, otherwise grown at its own rate
    plain = [x for x in parts if not SURCHARGE.search(x.item)]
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
                ins, piece = _growth_piece(seg, x, h.units)
            inputs += ins
            pieces.append(piece)
        vxp = [pc for pc in pieces if pc["type"] == "vxp"]
        if simple and not vxp:
            break                                # simple: one growth rate instead of one per piece
        how = (("Each piece of revenue is built from its own volume × price: " + "; ".join(
            pc["how"].rstrip(".") for pc in vxp) + "." + (" The other pieces grow at their own rates." if len(vxp) <
                                                          len(pieces) else "")) if vxp else
               "The 10-Ks give no volumes and prices for this segment, so each piece of its revenue ("
               + ", ".join(pc["name"] for pc in pieces) + ") grows at its own rate.")
        return Segment(seg, "volume x price" if vxp else "growth", how, inputs, plan={"pieces": pieces, "rev": rev})
    # 3. one growth rate for the segment
    ins, piece = _growth_piece(seg, rev, h.units) if rev else ([], None)
    return Segment(seg, "growth", "Simple version: this segment's revenue grows at one rate." if simple and plain else
                   "The 10-Ks give no volumes, prices or pieces for this segment, so its revenue grows at one rate.", ins, plan={"pieces": [piece] if piece else [], "rev": rev})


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


def _grow_input(seg, x, name=None, units="") -> Input:
    g = _cagr(x.values)
    return Input(f"{seg}|{x.item}", seg, name or x.item, units or x.unit, GROWTH, dict(x.values),
                 {}, f"Its average growth {min(x.values)}-{max(x.values)} in the 10-Ks: {_pct(g or 0)} a year.",
                 _src(x)), (g or 0.0)


def _volume_price(h, seg, name, rev, v, p, factors, target, sp, vols, years_out, simple=False) -> tuple:
    """The inputs and the plan for one piece built as volume x price (x a steady factor) (+ a surcharge share)."""
    last = max(target)
    fname, funit, fvals, conv = _factor_meaning(v, p, h.units, factors)
    pct = funit == "%"
    chain = None if simple else _chain([x for x in vols if x.values.get(last)])
    chain = chain if chain and chain[2] is v else None
    inputs, vol_keys = [], []
    for x in ((chain[0], chain[1]) if chain else (v,)):
        i, g = _grow_input(seg, x)
        i.values = {y: g for y in years_out}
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
    i.values = {y: g for y in years_out}
    inputs.append(i)
    skey = None
    if sp is not None:
        share = {y: sp.values[y] / target[y] for y in target if y in sp.values and target[y]}
        skey = f"{seg}|{sp.item}"
        inputs.append(Input(skey, seg, f"{sp.item} as a share of revenue before it", "", LEVEL, share,
                            {y: share[last] for y in years_out},
                            f"Held at its {last} share ({share[last] * 100:.1f}%): it follows fuel prices, which are "
                            f"hard to forecast. It ranged {min(share.values()) * 100:.1f}% to "
                            f"{max(share.values()) * 100:.1f}% in {min(share)}-{max(share)}.", _src(sp), pct=True))
    how = (f"{v.item}" + (f" ({chain[0].item.lower()} × {chain[1].item.lower()})" if chain else "")
           + f" × {fname.lower()} × {p.item.lower()} gives " + ("revenue" if name == seg else name.lower() + " revenue")
           + (f" before {sp.item.lower()}; {sp.item.lower()} is added as a share of it." if sp else "."))
    return inputs, {"type": "vxp", "name": name, "rev": rev, "v": v, "p": p, "chain": chain, "target": target,
                    "sp": sp, "vol_keys": vol_keys, "fkey": fkey, "skey": skey, "how": how}


def _growth_piece(seg, x, units) -> tuple:
    i, g = _grow_input(seg, x, _piece_name(x), units)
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
            if pc["type"] == "growth":
                vals = chained(pc["key"])
                rev = vals
                s.rows.append(Row(pc["name"] if not single else f"{s.name} revenue", a.units, vals, "input",
                                  pc["key"], by[pc["key"]].source, f=how(pc["key"])))
                piece_rows.append(s.rows[-1])
            else:
                rows, rev = _vxp_rows(a, s, pc, chained, by, single, how)
                s.rows += rows
                piece_rows.append(rows[-1])
            for y, v in rev.items():
                if v is not None:
                    total[y] = total.get(y, 0.0) + v
        if not single:
            s.rows.append(Row(f"{s.name} revenue", a.units, total, "total", source=_src(s.plan.get("rev")),
                              f=("sum", piece_rows)))
        total = _deal_rows(a, s, total)
        s.revenue = total
        s.rows.append(Row("Growth", "%", {y: total[y] / total[y - 1] - 1 for y in total
                                          if y - 1 in total and total[y - 1]}, "growth", f=("growth", s.rows[-1])))
    if a.other_share is not None:
        for y in a.projected:
            a.other[y] = sum(s.revenue.get(y, 0) for s in a.segments) * a.other_share / (1 - a.other_share)
    a.total = {y: sum(s.revenue.get(y, 0.0) for s in a.segments) + a.other.get(y, 0.0) for y in a.years}
    return a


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
        s.rows.append(Row(label, a.units, vals, "input", note="from Projection building", f=("input",)))
        rows.append(s.rows[-1])
        for y, v in vals.items():
            out[y] = out.get(y, 0.0) + v
    s.rows.append(Row(f"{s.name} revenue", a.units, out, "total", f=("sum", rows)))
    s.deal_share = {y: out[y] / total[y] for y in a.projected if total.get(y)}
    return out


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
                pick = [k for k in pc["vol_keys"] if _is_count(k.split("|", 1)[1])]
                keys += pick[:1] or pc["vol_keys"][:1]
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
    ys = sorted(y for y, v in i.history.items() if v)[-4:]
    if len(ys) < 2 or i.history[ys[0]] <= 0 or i.history[ys[-1]] <= 0:
        return
    seen = (i.history[ys[-1]] / i.history[ys[0]]) ** (1 / (ys[-1] - ys[0])) - 1
    start, n = min(max(seen, -0.05), 0.12), max(1, len(projected) - 1)
    i.values = {y: start + (LONG_RUN - start) * k / n for k, y in enumerate(projected)}
    i.why = (f"Starts at the {ys[0]}-{ys[-1]} growth of {seen * 100:.1f}% a year"
             + (f", held at {start * 100:.0f}%" if abs(start - seen) > 1e-9 else "")
             + f", and eases to {LONG_RUN * 100:.0f}% (the economy's long-run pace) by {projected[-1]}.")


def buildable(h) -> bool:
    """Whether the 10-Ks gave any segment revenue that could be checked: without it there is nothing to project."""
    return bool(_with_revenue(h))


def build(h, guides: list = None, n_years: int = 5, simple: bool = False) -> Analysis:
    """The app's starting segment analysis from the 10-K history (and management's guidance, when read)."""
    if not buildable(h):
        raise ValueError("The 10-Ks give no checked segment revenue to build from.")
    newest = max(y for x in _with_revenue(h) for y in x.values)       # a later year with only the total can't be split
    actual = [y for y in sorted(h.years) if y <= newest]
    last = actual[-1]
    projected = [last + i for i in range(1, n_years + 1)]
    segs = [x for x in (h.segments or []) if S._key(x) not in ("total", "corporate")]
    a = Analysis(h.units, actual, projected, [_plan_segment(h, s, projected, simple) for s in segs], simple=simple)
    for s in a.segments:
        for i in s.inputs:
            if not i.values:                      # a growth input: its average growth in every projected year
                i.values = {y: _cagr(i.history) or 0.0 for y in projected}
            if getattr(h, "whole", False) and i.mode == GROWTH:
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
        for y in projected:
            a.other[y] = 0.0
        a.notes.append("The segments add up to the reported total apart from rounding." if small else
                       f"Corporate and eliminations: the reported total less the segments, held at {share * 100:.1f}% "
                       "of the segments' revenue.")
        if not small:
            a.other_share = share
    for s in a.segments:
        _apply_guidance(a, s, guides)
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
        prices = {f"{s.name}|{pc['p'].item}" for pc in s.plan["pieces"] if pc["type"] == "vxp"}
        for i in s.inputs:
            for y in a.projected:
                if y not in rec:
                    i.reasons[y] = ("Recovery: back to the base case. " if y in after else
                                    "Same as the base case. ") + i.reasons.get(y, i.why)
            yoy = _yoy(i.history) if i.mode == GROWTH else {}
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
        for i in s.inputs:
            if not i.why.startswith("Downside case."):
                i.why = "Downside case. " + summary(i)
    a.notes.append(f"Downside: {a.projected[0]} as in the base case; {_span(rec)} a recession sized from each "
                   f"segment's worst year in the 10-Ks (harsher at the trough, like the XPO model's downside); "
                   f"{_span(after)} back to the base case.")
    return compute(a)
