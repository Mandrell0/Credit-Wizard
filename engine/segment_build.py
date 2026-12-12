"""Milestone 10 step c: the segment analysis: revenue by segment, built from volume x price where the 10-Ks give a
volume and a price, otherwise from growth by piece (e.g. by country), with the app's own projections that the user
can change.

    build(history, guides, years=5) -> Analysis        the app's starting projections, each with the reason why
    compute(analysis, edits=None) -> Analysis          every row worked out again after the user changes inputs

Every projected value is chained from the last actual year, so the first projected year continues the reported
numbers: level(year) = level(year before) x (1 + growth). The 10-K numbers keep their page and quote.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from itertools import permutations
from typing import Optional

from . import segments as S

GROWTH, LEVEL = "growth", "level"           # an input is a yearly growth rate, or the value itself (days, a %)
MAX_SPREAD = 0.03                           # a factor that moves less than this (spread / average) counts as steady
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

    @property
    def years(self) -> list:
        return self.actual + self.projected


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


def _fit(target: dict, vols: list, prices: list) -> Optional[tuple]:
    """(spread, volume, price, factors) for the steadiest target = volume x price x factor."""
    best = None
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


def _plan_segment(h, seg: str, years_out: list) -> Segment:
    lines = [x for x in h.lines if x.segment == seg]
    rev = next((x for x in lines if x.kind == "revenue"), None)
    parts = [x for x in lines if x.kind == "revenue_part"]
    measures = [x for x in lines if x.kind == "measure"]
    prices = [x for x in measures if _is_price(x)]
    vols = [x for x in measures if not _is_price(x)]
    revenue = dict(rev.values) if rev else {}
    # 1. volume x price for the whole segment, or for it less a surcharge (when the price leaves the surcharge out)
    fits = []
    if revenue:
        for target, sp in [(revenue, None)] + [({y: revenue[y] - x.values[y] for y in revenue if y in x.values}, x)
                                               for x in parts if SURCHARGE.search(x.item)]:
            f = _fit(target, vols, prices)
            if f:
                fits.append((f, target, sp))
    if fits:
        (spread, v, pr, factors), target, sp = min(fits, key=lambda t: t[0][0])
        inputs, piece = _volume_price(h, seg, seg, rev, v, pr, factors, target, sp, vols, years_out)
        return Segment(seg, "volume x price", piece["how"], inputs, plan={"pieces": [piece], "rev": rev})
    # 2. pieces of revenue that add up to the segment (e.g. oil, gas, NGLs; or countries): each one built from
    #    volume x price where a pair fits it, otherwise grown at its own rate
    plain = [x for x in parts if not SURCHARGE.search(x.item)]
    for group in _part_groups(plain):
        if len(group) < 2 or not revenue or not all(
                abs(sum(x.values.get(y, 0) for x in group) - revenue[y]) <= 0.5 * len(group) + 1e-6
                for y in revenue if all(y in x.values for x in group)):
            continue
        inputs, pieces, used = [], [], set()
        for x in group:
            f = _fit(x.values, [v for v in vols if id(v) not in used], [q for q in prices if id(q) not in used])
            if f:
                spread, v, pr, factors = f
                used |= {id(v), id(pr)}
                ins, piece = _volume_price(h, seg, _piece_name(x), x, v, pr, factors, dict(x.values), None,
                                           [v], years_out)
            else:
                ins, piece = _growth_piece(seg, x, h.units)
            inputs += ins
            pieces.append(piece)
        vxp = [pc for pc in pieces if pc["type"] == "vxp"]
        how = (("Each piece of revenue is built from its own volume × price: " + "; ".join(
            pc["how"].rstrip(".") for pc in vxp) + "." + (" The other pieces grow at their own rates." if len(vxp) <
                                                          len(pieces) else "")) if vxp else
               "The 10-Ks give no volumes and prices for this segment, so each piece of its revenue ("
               + ", ".join(pc["name"] for pc in pieces) + ") grows at its own rate.")
        return Segment(seg, "volume x price" if vxp else "growth", how, inputs, plan={"pieces": pieces, "rev": rev})
    # 3. one growth rate for the segment
    ins, piece = _growth_piece(seg, rev, h.units) if rev else ([], None)
    return Segment(seg, "growth", "The 10-Ks give no volumes, prices or pieces for this segment, so its revenue grows "
                                  "at one rate.", ins, plan={"pieces": [piece] if piece else [], "rev": rev})


def _piece_name(x) -> str:
    return re.sub(r"^revenue:\s*", "", x.item, flags=re.I)


def _part_groups(parts: list) -> list:
    """Pieces of revenue that give the same years (one split, e.g. by country), biggest split first."""
    groups = {}
    for x in parts:
        groups.setdefault(tuple(sorted(x.values)), []).append(x)
    return sorted(groups.values(), key=len, reverse=True)


def _grow_input(seg, x, name=None, units="") -> Input:
    g = _cagr(x.values)
    return Input(f"{seg}|{x.item}", seg, name or x.item, units or x.unit, GROWTH, dict(x.values),
                 {}, f"Its average growth {min(x.values)}-{max(x.values)} in the 10-Ks: {_pct(g or 0)} a year.",
                 _src(x)), (g or 0.0)


def _volume_price(h, seg, name, rev, v, p, factors, target, sp, vols, years_out) -> tuple:
    """The inputs and the plan for one piece built as volume x price (x a steady factor) (+ a surcharge share)."""
    last = max(target)
    fname, funit, fvals, conv = _factor_meaning(v, p, h.units, factors)
    pct = funit == "%"
    chain = _chain(vols)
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

        pieces = s.plan["pieces"]
        single = len(pieces) == 1
        total = {}
        for pc in pieces:
            if pc["type"] == "growth":
                vals = chained(pc["key"])
                rev = vals
                s.rows.append(Row(pc["name"] if not single else f"{s.name} revenue", a.units, vals, "input",
                                  pc["key"], by[pc["key"]].source))
            else:
                rows, rev = _vxp_rows(a, s, pc, chained, by, single)
                s.rows += rows
            for y, v in rev.items():
                if v is not None:
                    total[y] = total.get(y, 0.0) + v
        if not single:
            s.rows.append(Row(f"{s.name} revenue", a.units, total, "total", source=_src(s.plan.get("rev"))))
        s.revenue = total
        s.rows.append(Row("Growth", "%", {y: total[y] / total[y - 1] - 1 for y in total
                                          if y - 1 in total and total[y - 1]}, "growth"))
    if a.other_share is not None:
        for y in a.projected:
            a.other[y] = sum(s.revenue.get(y, 0) for s in a.segments) * a.other_share / (1 - a.other_share)
    a.total = {y: sum(s.revenue.get(y, 0.0) for s in a.segments) + a.other.get(y, 0.0) for y in a.years}
    return a


def _vxp_rows(a, s, pc, chained, by, single) -> tuple:
    """The rows of one volume x price piece and its revenue."""
    rows = []
    if pc["chain"]:
        a_, b_, c_, power = pc["chain"]
        ra, rb = chained(f"{s.name}|{a_.item}"), chained(f"{s.name}|{b_.item}")
        vols = {y: c_.values[y] for y in a.actual if y in c_.values}
        for y in a.projected:
            vols[y] = vols[y - 1] * (ra[y] / ra[y - 1]) * (rb[y] / rb[y - 1])
        rows += [Row(a_.item, a_.unit, ra, "input", f"{s.name}|{a_.item}", _src(a_)),
                 Row(b_.item, b_.unit, rb, "input", f"{s.name}|{b_.item}", _src(b_)),
                 Row(c_.item, c_.unit, vols, "calc", source=_src(c_),
                     note=f"{a_.item} × {b_.item.lower()}" + (f" ÷ {1 / power:,.0f}" if power < 1 else ""))]
    else:
        v = pc["v"]
        vols = chained(f"{s.name}|{v.item}")
        rows.append(Row(v.item, v.unit, vols, "input", f"{s.name}|{v.item}", _src(v)))
    fi = by[pc["fkey"]]
    fac = chained(pc["fkey"])
    p = pc["p"]
    prices = chained(f"{s.name}|{p.item}")
    base = {y: pc["target"][y] for y in a.actual if y in pc["target"]}
    for y in a.projected:
        base[y] = base[y - 1] * (vols[y] / vols[y - 1]) * (prices[y] / prices[y - 1]) * (fac[y] / fac[y - 1])
    sp = pc["sp"]
    own = f"{s.name} revenue" if single else f"{pc['name']} revenue"
    rows += [Row(fi.name, "%" if fi.pct else fi.unit, fac, "input", fi.key, note="worked out from the 10-K"),
             Row(p.item, p.unit, prices, "input", f"{s.name}|{p.item}", _src(p))]
    if sp is None:
        rev = {y: pc["rev"].values[y] for y in a.actual if y in pc["rev"].values} | {y: base[y] for y in a.projected}
        rows.append(Row(own, a.units, rev, "total" if single else "sub", source=_src(pc["rev"]),
                        note=f"{rows[-3].name if pc['chain'] else rows[0].name} × {fi.name.lower()} × {p.item.lower()}"))
        return rows, rev
    rows.append(Row(f"Revenue before {sp.item.lower()}", a.units, base, "calc",
                    note=f"{(rows[2] if pc['chain'] else rows[0]).name} × {fi.name.lower()} × {p.item.lower()}"))
    share = chained(pc["skey"])
    extra = {y: sp.values[y] for y in a.actual if y in sp.values} | {y: base[y] * share[y] for y in a.projected}
    rev = {y: pc["rev"].values[y] for y in a.actual if y in pc["rev"].values} | {
        y: base[y] + extra[y] for y in a.projected}
    rows += [Row(by[pc["skey"]].name, "%", share, "input", pc["skey"], _src(sp)),
             Row(sp.item, a.units, extra, "calc", source=_src(sp)),
             Row(own, a.units, rev, "total" if single else "sub", source=_src(pc["rev"]))]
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
                    i.why += f" Gives {now:.1f}" + ("%" if g.metric != "revenue" else "") + \
                             f", inside management's guidance ({what}), so no change. From {src}."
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
            inp.why += (f" In {years[0]}-{years[-1]} it is {'raised' if d > 0 else 'lowered'} by {abs(d) * 100:.1f} "
                        f"points a year to meet management's guidance at its {side} end: {what} ({src}). That gives "
                        f"{aim:.1f}{u}; history alone gave {now:.1f}{u}. Later years go back to the history.")
        a.notes.append(f"{s.name}: projections moved to meet management's guidance ({what}).")


# ------------------------------------------------------------------------------------------------ the analysis

def build(h, guides: list = None, n_years: int = 5) -> Analysis:
    """The app's starting segment analysis from the 10-K history (and management's guidance, when read)."""
    actual = sorted(h.years)
    last = actual[-1]
    projected = [last + i for i in range(1, n_years + 1)]
    segs = [x for x in (h.segments or []) if S._key(x) not in ("total", "corporate")]
    a = Analysis(h.units, actual, projected, [_plan_segment(h, s, projected) for s in segs])
    for s in a.segments:
        for i in s.inputs:
            if not i.values:                      # a growth input: its average growth in every projected year
                i.values = {y: _cagr(i.history) or 0.0 for y in projected}
    total = next((x for x in h.lines if x.segment == "Total" and x.kind == "revenue"), None)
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
