"""Milestone 10 step d2: the cost build: each segment's costs, line by line as the 10-K reports them, projected the
way CREDIT's XPO model does it, down to each segment's adjusted EBITDA and operating ratio.

    build(history, revenue, guides, simple=False) -> Costs   the app's starting projections, with the reason for
                                                             every input in every year
    downside(base, revenue) -> Costs              the XPO model's downside: no productivity gain, labor flex, fixed-cost
                                                  deleverage
    compute(costs, revenue, edits=None) -> Costs  every row worked out again (after the user's changes, or after the
                                                  revenue build changed)

simple=True combines the lines of a kind (payroll, operating costs, overhead, gains and pension) and projects each with one number,
its share of revenue; corporate becomes one line. Nothing is left out: the combined lines add up to the detailed version's costs and
EBITDA in every year (simplify).

How each line is projected:
- salaries, when the revenue build has a volume (e.g. shipments): last year x (1 + wage inflation) x (volume growth)
  x (1 - productivity gain), as the XPO model does for LTL salaries. Wage inflation starts at the history's growth of
  salaries per unit of volume; management's margin or operating ratio guidance moves the productivity gain.
- gains, pension and other (income) expense: held at the average of the years the 10-K gives (they swing).
- where the revenue build works out a price or a volume itself (segment_build._driver), costs follow the volume too:
  materials, labor and other running costs = last year x (1 + growth of the cost per unit) x volume growth; the cost per unit
  starts at the segment's price growth, so the margin holds until the user changes a price, a cost or a volume. Overhead
  (selling, administration, rent, insurance) = last year x (1 + inflation) x half of the volume growth.
- fuel, when its price is known (engine/fuel_price.py) and there is a volume: last year x volume growth x fuel price growth, as the XPO
  model does. In a line that holds other costs too (XPO), 40% is taken as fuel, that model's estimate, and the rest is a share of revenue.
- overhead with no volume, once its schedule is asked for: half grows with inflation, half with revenue (fixed and variable).
- every other cost: a share of the segment's revenue, the last year's share when the share has moved one way every
  year (e.g. purchased transportation falling as work is brought in-house), otherwise the average share.
- a segment with no revenue (corporate): every line held at last year, like the XPO model's flat corporate cost; where the whole
  company's volume is known from the lines above, it grows like overhead instead, with inflation and half of that volume.
The 10-K numbers keep their page and quote. Nothing here changes the team's model.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Optional

from . import fuel_price as FP
from . import segment_build as B
from . import segments as S

SALARIES = re.compile(r"salar|wage|employee|compensation|labou?r|personnel", re.I)
SWINGS = re.compile(r"gain|pension|other \(income\)|other income|other expense|\(income\) expense", re.I)
DEPRECIATION = re.compile(r"depreciation|amortization", re.I)
GUIDED = ("ebitda_growth", "ebitda", "ebitda_margin", "operating_ratio", "operating_ratio_change")
AFTER_DA = re.compile(r"operating (?:income|profit|earnings|loss|\(loss\))|\bebit\b|(?:income|profit|earnings|loss) from operations|"
                      r"^(?:total )?segment (?:income|profit|earnings)", re.I)     # a profit with D&A already taken out
BEFORE_DA = re.compile(r"ebitda|before (?:interest|depreciation|amortization)|excluding (?:depreciation|amortization)|oibda", re.I)
DA_INSIDE = "D&A included in the costs above"
PAYROLL = re.compile(r"payroll|salar|wage|employee|compensation|labou?r\b|personnel", re.I)
LABOR_FLEX = 0.5                              # the XPO model: half of a volume decline is cut from staffing
DELEVERAGE = (0.0, 0.005, 0.01, 0.0075, 0.0025)   # the XPO model's downside fixed-cost add-on, % of revenue
DELEVERAGE_ITEM = "Fixed-cost deleverage"
OVERHEAD = re.compile(r"selling|general|administrati|\bsg&?a\b|overhead|corporate|marketing|advertis|research|development|\brent\b|lease|"
                      r"occupancy|insurance|professional", re.I)
OVERHEAD_INFLATION, OVERHEAD_FOLLOWS = 0.03, 0.5       # half of overhead moves with volume, like the XPO model's labor flex
VOLUME_ROW = "Volume index"
# every way a cost line is projected, the best first (MODEL_CHECKLIST.md, part 3, says when each is used)
METHODS = {"fuel": "volume × fuel price", "volume": "wage inflation × volume, less productivity", "unit": "cost per unit × volume",
           "overhead": "inflation, and half of the volume growth", "split": "half fixed (inflation), half with revenue", "share": "share of revenue",
           "average": "average of past years", "flat": "held at last year", "ended": "not projected"}
COST_OF_SALES = re.compile(r"^(?:total )?(?:costs?|expenses?) (?:of|to|for) (?!.*(?:restructur|acqui|debt|capital|borrow|integrat|litigat))|\bcosts? of "
                           r"(?:sales|revenues?|goods|products?|services?)\b|\bcogs\b", re.I)
MISS = 0.10                    # a realistic miss on a cost line, when its own history doesn't swing by more
RATING = ((0.05, "High"), (0.015, "Medium"))       # that miss as a share of the company's EBITDA
RATING_REVENUE = ((0.01, "High"), (0.003, "Medium"))   # and of its revenue, when it has no EBITDA to compare with


def volume_index(rev_seg, actual: list, projected: list) -> dict:
    """The segment's volume (the last actual year = 100): each piece's volume growth weighted by its revenue the year before. One of the
    company's own lines with no volume counts with its revenue growth less price growth (segment_build._price_row). Empty when another
    piece has no volume, or both sides are printed in the 10-K (then the costs stay as in the XPO model)."""
    if rev_seg is None:
        return {}
    if rev_seg.plan.get("volumes") is not None:
        return dict(rev_seg.plan["volumes"])
    return _index(_pairs(rev_seg), actual, projected)


def volume_growth(rev, vol, price, y) -> Optional[float]:
    """1 + a line's volume growth in a year: its own volume's, or its revenue growth over price growth."""
    if vol is not None:
        a, b = vol.values.get(y - 1), vol.values.get(y)
        return b / a if a and b else None
    was, now, p = rev.values.get(y - 1), rev.values.get(y), price.values.get(y)
    return now / was / (1 + p) if was and now is not None and p is not None else None


def _index(pairs: list, actual: list, projected: list) -> dict:
    if not pairs:
        return {}
    out, last = {actual[-1]: 100.0}, actual[-1]

    def grow(y):
        got = [(r.values.get(y - 1), volume_growth(r, v, p, y)) for r, v, p in pairs if r.values.get(y - 1)]
        base = sum(r for r, _ in got)
        return sum(r * g for r, g in got) / base if got and base and all(g is not None for _, g in got) else None

    for y in projected:
        g = grow(y)
        if g is None:
            return {}
        out[y] = out[y - 1] * g
    for y in range(last, actual[0], -1):
        g = grow(y)
        if not g:
            break
        if y == last:                            # a business bought this year: its volume is new
            g *= sum(r.values.get(y) or 0 for r, *_ in pairs) / sum(r.values.get(y) or 0 for r, *_ in pairs if r.values.get(y - 1))
        out[y - 1] = out[y] / g
    return dict(sorted(out.items()))


def count_pairs(rev_seg) -> list:
    """[(revenue row, count row, None)] of a segment whose volume and price are both printed in the 10-K (XPO's shipments a day): what a
    cost line's own schedule grows with there."""
    vol = _volume(rev_seg)
    count = next((r for r in rev_seg.rows if r.input_key == vol[0]), None) if vol else None
    rev = next((r for r in rev_seg.rows if r.name in (f"{rev_seg.name} revenue before deals", f"{rev_seg.name} revenue")), None)
    return [(rev, count, None)] if count is not None and rev is not None else []


def schedule_index(rev_seg, actual: list, projected: list) -> dict:
    """The volume index a cost line's schedule grows with: the segment's own, else the count the 10-K prints."""
    return volume_index(rev_seg, actual, projected) or (_index(count_pairs(rev_seg), actual, projected) if rev_seg is not None else {})


def company_pairs(a) -> list:
    got = [_pairs(s) for s in a.segments]
    return [p for g in got for p in g] if got and all(got) else []


def company_volumes(a) -> dict:
    """The whole company's volume index, when every segment has one."""
    return _index(company_pairs(a), a.actual, a.projected)


def _pairs(rev_seg) -> list:
    """[(revenue row, volume row, None)] of every piece, or (revenue row, None, price growth row) for one of the company's own lines that
    has no volume; [] when another kind of piece has none, or none was worked out."""
    pieces = rev_seg.plan.get("pieces") or []
    price = rev_seg.plan.get("price")
    if price is not None:                            # what the segments sell each other is neither
        out = []
        for pc in pieces:
            if pc["type"] == "between":
                continue
            vol = next((r for r in rev_seg.rows if r.input_key == f"{rev_seg.name}|{pc['v'].item}" or r.name == pc["v"].item), None) \
                if pc["type"] == "vxp" and not pc.get("sp") else None
            rev = next((r for r in rev_seg.rows if r.name in (pc["name"], f"{pc['name']} revenue")), None)
            if rev is None:
                return []
            out.append((rev, vol, None if vol is not None else price))
        return out
    if not any(pc.get("basis") for pc in pieces) or any(pc["type"] != "vxp" or pc.get("sp") for pc in pieces):
        return []
    out = []
    for pc in pieces:
        vk = f"{rev_seg.name}|{pc['v'].item}"
        vol = next((r for r in rev_seg.rows if r.input_key == vk or r.name == pc["v"].item), None)
        name = f"{rev_seg.name} revenue" if len(pieces) == 1 else f"{pc['name']} revenue"
        rev = next((r for r in rev_seg.rows if r.name in (name, f"{name} before deals")), None)
        if vol is None or rev is None:
            return []
        out.append((rev, vol, None))
    return out


def price_growth(rev_seg, index: dict, projected: list) -> dict:
    """The segment's price growth: its revenue growth (before deals) over its volume growth."""
    total = next((r for r in rev_seg.rows if r.name == f"{rev_seg.name} revenue before deals"), None)
    rev = total.values if total else rev_seg.revenue
    return {y: (rev[y] / rev[y - 1]) / (index[y] / index[y - 1]) - 1 for y in projected if rev.get(y - 1) and index.get(y - 1)}


def _da(lines: list) -> tuple:
    """(line, [the lines it is made of]): a segment's depreciation and amortization, from one line that gives both or from
    the separate lines added up."""
    got = [x for x in lines if x.kind in ("other", "cost") and DEPRECIATION.search(x.item) and x.values
           and not re.search(r"accumulated|capital|before|excluding|% ", x.item, re.I)]
    both = next((x for x in got if re.search(r"depreciation", x.item, re.I) and re.search(r"amortization", x.item, re.I)), None)
    if len(got) < 2:
        return (got[0] if got else None), got
    apart = [x for x in got if x is not both]
    whole = len(apart) > 1 or (both and all(abs(v - both.values.get(y, v)) < 1e-6 for y, v in apart[0].values.items()))
    ys = set.intersection(*[set(x.values) for x in apart]) if whole else set()
    if both:                                     # a year only the separate lines give is their sum
        more = {y: sum(x.values[y] for x in apart) for y in ys - set(both.values)}
        if more:
            both = copy.copy(both)
            both.values = {**both.values, **more}
            both.sources = {**both.sources, **{y: apart[0].sources[y] for y in more if y in apart[0].sources}}
        return both, got
    if not ys:
        return got[0], got[:1]
    return S.Line(got[0].segment, "Depreciation and amortization", "other", got[0].unit,
                  {y: sum(x.values[y] for x in got) for y in ys}, {y: got[0].sources[y] for y in ys if y in got[0].sources}), got


OTHER_NAME = re.compile(r"\b(?:adjusted|reported)\b", re.I)


def one_name(h):
    """The history with each cost once. A company that starts to report "Adjusted payroll" where its older 10-K said "Payroll"
    gives the same cost under two names: the newer name's numbers are kept, and the other name's fill the years before. When both
    run to the newest year, the one the segment's profit is worked out from (adjusted or not) is kept."""
    groups = {}
    for x in h.lines:
        if x.kind == "cost" and x.values:
            groups.setdefault((S._key(x.segment), S._key(OTHER_NAME.sub(" ", x.item))), []).append(x)
    twins = [g for g in groups.values() if len({S._key(x.item) for x in g}) > 1]
    if not twins:
        return h
    drop, new = set(), {}
    for g in twins:
        p = _profit([x for x in h.lines if S._key(x.segment) == S._key(g[0].segment)])
        adjusted = bool(p and OTHER_NAME.search(p.item))
        keep = max(g, key=lambda x: (max(x.values), bool(OTHER_NAME.search(x.item)) == adjusted, len(x.values)))
        line = copy.copy(keep)
        line.values, line.sources = dict(keep.values), dict(keep.sources)
        for x in g:
            if x is keep:
                continue
            drop.add(id(x))
            older = [y for y in x.values if y < min(keep.values)]
            line.values.update({y: x.values[y] for y in older})
            line.sources.update({y: x.sources[y] for y in older if y in x.sources})
        new[id(keep)] = line
    h = copy.copy(h)
    h.lines = [new.get(id(x), x) for x in h.lines if id(x) not in drop]
    return h


def to_ebitda(h):
    """The history with every segment's profit as EBITDA. Many companies (AMETEK, for one) report segment operating income,
    which has depreciation and amortization taken out: the D&A the 10-K gives for the segment is added back, as a line of its
    own, so the costs are without it and it is not taken out twice."""
    names = {S._key(x.segment) for x in h.lines} - {"total"}
    first = {n: _profit([x for x in h.lines if S._key(x.segment) == n]) for n in names}
    after = {n for n, p in first.items() if p and AFTER_DA.search(p.item) and not BEFORE_DA.search(p.item)}
    if not after:
        return h
    h, changed = copy.copy(h), False
    lines = list(h.lines)
    for n in names:
        own, p = [x for x in lines if S._key(x.segment) == n], first[n]
        if n not in after and not (n == "corporate" and p is None):
            continue
        da, parts = _da(own)
        costs = [x for x in own if x.kind == "cost" and x not in parts]
        if da is None or not costs:
            continue
        top = max(max(x.values) for x in costs)
        ys = [y for y in da.values if all(y in x.values for x in costs if top in x.values)]     # a cost no longer reported aside
        if top not in ys:
            continue
        if any(x.kind == "cost" for x in parts):                     # D&A is a cost line of its own: simply not a running cost
            lines = [x for x in lines if x not in parts]
        else:
            at = max(i for i, x in enumerate(lines) if x in costs)
            lines.insert(at + 1, S.Line(costs[0].segment, DA_INSIDE, "cost", costs[0].unit, {y: -da.values[y] for y in ys},
                                        {y: v for y, v in da.sources.items() if y in ys}))
        lines = [x for x in lines if not (S._key(x.segment) == n and (x.kind == "profit" or x in parts))]
        lines.append(S.Line(costs[0].segment, "Depreciation and amortization", "other", da.unit, dict(da.values), dict(da.sources)))
        if p:
            lines.append(S.Line(p.segment, "Adjusted EBITDA", "profit", p.unit,
                                {y: v + da.values[y] for y, v in p.values.items() if y in da.values},
                                {y: v for y, v in p.sources.items() if y in da.values}))
        changed = True
    if not changed:
        return h
    h.lines = [x for x in lines if not (S._key(x.segment) == "total" and x.kind == "profit")]       # added up instead
    return h


def _profit(lines: list):
    """A segment's profit line: its EBITDA where the 10-K gives one, otherwise the first profit it gives."""
    got = [x for x in lines if x.kind == "profit" and x.values]
    return next((x for x in got if BEFORE_DA.search(x.item)), got[0] if got else None)


@dataclass
class _Folded:
    """Several small 10-K lines added together (simple version)."""
    segment: str
    item: str
    kind: str
    unit: str
    values: dict
    sources: dict
    parts: list


@dataclass
class CostSegment:
    name: str
    how: str
    inputs: list                              # [segment_build.Input]
    lines: list                               # [(10-K line, method)] method: volume / share / average / flat
    rows: list = field(default_factory=list)
    revenue: dict = field(default_factory=dict)
    costs: dict = field(default_factory=dict)  # {item: {year: value}}
    ebitda: dict = field(default_factory=dict)
    margin: dict = field(default_factory=dict)
    da: dict = field(default_factory=dict)
    operating_ratio: dict = field(default_factory=dict)
    plan: dict = field(default_factory=dict)


@dataclass
class Costs:
    units: str
    actual: list
    projected: list
    segments: list
    notes: list = field(default_factory=list)
    checks: list = field(default_factory=list)    # [(guide, value, unit, met?, source)] after the aiming
    reported: dict = field(default_factory=dict)  # {item: the 10-K's company total line} for the actual years
    case: str = "base"
    simple: bool = False
    detail: Optional["Costs"] = None              # simple version: the detailed build it was made from
    extra: dict = field(default_factory=dict)     # {segment: [(label, {year: cost})]} e.g. restructuring savings (-)

    @property
    def years(self) -> list:
        return self.actual + self.projected

    def total(self, item: str) -> dict:
        """The line for the whole company: the 10-K's own total in actual years, the segments added up after."""
        out = {}
        for s in self.segments:
            vals = s.ebitda if item == "Adjusted EBITDA" else s.costs.get(item, {})
            for y, v in vals.items():
                out[y] = out.get(y, 0.0) + v
        rep = None if self.simple else self.reported.get(item)     # simple: corporate is one line, so add up
        if rep:
            out |= {y: v for y, v in rep.values.items() if y in self.actual}
        return out

    def source(self, item: str) -> str:
        return B._src(self.reported.get(item))


def _avg(vals) -> float:
    vals = list(vals)
    return sum(vals) / len(vals) if vals else 0.0


def _one_way(shares: dict) -> bool:
    ys = sorted(shares)
    steps = [shares[b] - shares[a] for a, b in zip(ys, ys[1:])]
    return len(steps) >= 2 and (all(s < 0 for s in steps) or all(s > 0 for s in steps))


def _volume(rev_seg) -> Optional[tuple]:
    """(input key, name, uses working days) of the count the revenue build grows (shipments per day, barrels)."""
    if rev_seg is None:
        return None
    for pc in rev_seg.plan.get("pieces", []):
        if pc["type"] != "vxp":
            continue
        keys = [f"{rev_seg.name}|{pc['v'].item}"] if pc.get("four") else [k for k in pc["vol_keys"] if B._is_count(k.split("|", 1)[1])] or pc["vol_keys"][:1]
        if keys:
            days = next((i for i in rev_seg.inputs if i.key == pc["fkey"]), None)
            return keys[0], keys[0].split("|", 1)[1], bool(days and days.unit == "days"), pc["fkey"]
    return None


def _volume_series(rev_seg, vol) -> dict:
    """The volume in every year, from the revenue build's rows (x working days when the count is per day)."""
    key, _, per_day, fkey = vol
    count = next((r.values for r in rev_seg.rows if r.input_key == key), {})
    days = next((r.values for r in rev_seg.rows if r.input_key == fkey), {}) if per_day else {}
    return {y: v * (days.get(y, 1.0) if per_day else 1.0) for y, v in count.items() if v}


def _share_input(key: str, seg: str, name: str, values: dict, revenue: dict, projected: list, src: str,
                 lead: str = "", recent: bool = False) -> B.Input:
    """recent: the last two years only (the whole company, or a segment of several service lines: the mix changes, so older years
    are a poor guide)."""
    ys = sorted(values)
    last = ys[-1]
    share = {y: values[y] / revenue[y] for y in ys if revenue.get(y)}
    usual = [y for y in B.usual_years(revenue) if y in share]
    past, share = share, {y: share[y] for y in usual} if last in usual else share
    each = ", ".join(f"{y}: {share[y] * 100:.1f}%" for y in sorted(share))
    if _one_way(share):
        start = share[last]
        why = (f"Held at its {last} share of revenue ({start * 100:.1f}%): the share moved one way every year ({each}), "
               "so the latest year is the best guide; going back to the average would undo the change.")
    elif recent:
        two = sorted(share)[-2:]
        start = _avg(share[y] for y in two)
        why = f"Held at its {' and '.join(map(str, two))} average share of revenue ({start * 100:.1f}%; {each})."
    else:
        start = _avg(share.values())
        why = (f"Held at its {min(share)}-{max(share)} average share of revenue ({start * 100:.1f}%; {each})." if len(share) > 1 else
               f"Held at its {last} share of revenue ({start * 100:.1f}%).")
    return B.Input(key + "|share", seg, f"{name}, % of revenue", "", B.LEVEL, past, {y: start for y in projected},
                   lead + why + (B._left_out(past, sorted(share)) if len(share) < len(past) else ""), src, pct=True, usual=sorted(share))


def _fold(seg: str, name: str, lines: list) -> _Folded:
    years = set.intersection(*[set(x.values) for x in lines])
    return _Folded(seg, name, "cost", lines[0].unit, {y: sum(x.values[y] for x in lines) for y in sorted(years)}, {},
                   [x.item for x in lines])


def main_lines(lines: list) -> list:
    """The names of a segment's cost of sales lines; its biggest running cost when the 10-K gives none (XPO)."""
    named = [x.item for x in lines if COST_OF_SALES.search(x.item.split(": ")[-1])]
    running = [x for x in lines if not SWINGS.search(x.item)] or lines
    rest = [x for x in running if not OVERHEAD.search(x.item) or SALARIES.search(x.item)] or running
    return named or [max(rest, key=lambda x: x.values[max(x.values)]).item]


def _fuel(h, seg: str, ln, rev_seg, index: dict, revenue: dict, projected: list, src: str) -> Optional[tuple]:
    """(inputs, {"part": the share of the line that is fuel}) for a fuel line, or None when it has no price or no volume."""
    now = projected[0] - 1
    price = FP.ahead(getattr(h, "fuel_price", None), now, projected)
    if not price or not index or getattr(h, "whole", False) or not FP.FUEL.search(ln.item) or max(ln.values) != now or ln.values[now] <= 0:
        return None
    alone = FP.fuel_only(ln.item)
    if not alone and not any(pc.get("sp") is not None for pc in rev_seg.plan.get("pieces", [])):
        return None                                  # how much of it is fuel isn't known; the XPO model's 40% is for trucking
    p, key = h.fuel_price, f"cost|{seg}|{ln.item}"
    inputs = [B.Input(key + "|fuel", seg, p.name, "$ a gallon", B.LEVEL, {y: p.past[y] for y in sorted(ln.values) if y in p.past},
                      {y: price[y] for y in projected},
                      f"The average of each year; later years hold the latest price (${p.latest:,.2f} on {p.day}). Fuel cost moves with it and with "
                      "volume, as in CREDIT's XPO model. The fuel surcharge in the Revenue Build starts from the same prices: change both together.",
                      p.source())]
    if not alone:
        rest = (1 - FP.MIXED) * ln.values[now] / revenue[now]
        inputs.append(B.Input(key + "|rest|share", seg, f"{ln.item}: other than fuel, % of revenue", "", B.LEVEL, {now: rest},
                              {y: rest for y in projected},
                              f"Held at {now}. The 10-K doesn't split the line: {FP.MIXED:.0%} is taken as fuel, the estimate in CREDIT's XPO model.",
                              src, pct=True))
    return inputs, {"part": 1.0 if alone else FP.MIXED}


def _plan(h, seg: str, rev_seg, projected: list, company: dict = None, built=None) -> Optional[CostSegment]:
    """built: the cost lines ("segment|line") with a schedule of their own besides the cost of sales; the others are held at their
    share of revenue. None: a schedule for every line."""
    lines = [x for x in h.lines if x.segment == seg and x.kind == "cost" and any(abs(v) > 1e-9 for v in x.values.values())]
    if not lines:
        return None
    newest = max(max(x.values) for x in lines)
    ended = [x for x in lines if newest not in x.values]         # renamed or merged into another line: nothing left to project
    lines = [x for x in lines if newest in x.values]
    revenue = dict(rev_seg.revenue) if rev_seg else {}
    has_rev = any(revenue.get(y) for y in h.years)
    vol = _volume(rev_seg) if has_rev else None
    vols = _volume_series(rev_seg, vol) if vol else {}
    actual = sorted(y for y in revenue if y < projected[0])
    units = volume_index(rev_seg, actual, projected) if has_rev and actual else {}
    own = {} if units or not has_rev or not actual else schedule_index(rev_seg, actual, projected)
    prices = price_growth(rev_seg, units or own, projected) if units or own else {}
    if not has_rev and company:
        units = company
    now = projected[0] - 1
    company_units = units
    inputs, plan, optional, fuels = [], [], {}, {}
    main = main_lines(lines) if has_rev and lines else []
    for ln in lines:
        ys = sorted(ln.values)
        last = ys[-1]
        key = f"cost|{seg}|{ln.item}"
        src = B._src(ln)
        lead = ""
        units = company_units
        fuel = _fuel(h, seg, ln, rev_seg, units or own, revenue, projected, src) if has_rev else None
        if fuel:
            inputs += fuel[0]
            fuels[ln.item] = fuel[1]["part"]
            plan.append((ln, "fuel"))
            continue
        if has_rev and ln.item not in main and not SWINGS.search(ln.item):
            by_staff = bool(SALARIES.search(ln.item) and vol and all(vols.get(y) for y in ys))
            optional[ln.item] = by_staff or bool((units or own) and last == now and ln.values[last] > 0)     # can it be built?
            split = not optional[ln.item] and bool(OVERHEAD.search(ln.item)) and not SALARIES.search(ln.item) and last == now and \
                ln.values[last] > 0 and bool(revenue.get(now))
            optional[ln.item] = optional[ln.item] or split
            if split and f"{seg}|{ln.item}" in (built or ()):
                inputs += [B.Input(key + "|infl", seg, f"{ln.item}: inflation", "", B.LEVEL, {}, {y: OVERHEAD_INFLATION for y in projected},
                                   f"The fixed part grows with inflation ({OVERHEAD_INFLATION:.0%} a year).", src, pct=True),
                           B.Input(key + "|follow", seg, f"{ln.item}: share that follows revenue", "", B.LEVEL, {},
                                   {y: OVERHEAD_FOLLOWS for y in projected},
                                   f"The 10-K gives no volume, so {OVERHEAD_FOLLOWS:.0%} of it moves with revenue and the rest is fixed. Credit Wizard's "
                                   "assumption.", "", pct=True)]
                plan.append((ln, "split"))
                continue
            if f"{seg}|{ln.item}" in (built or ()):
                units = units or ({} if by_staff else own)
            elif built is not None and optional[ln.item]:
                inputs.append(_share_input(key, seg, ln.item, ln.values, revenue, projected, src, "No schedule built for it. ",
                                           getattr(h, "whole", False) or bool(rev_seg.plan.get("own"))))
                plan.append((ln, "share"))
                continue
        if not has_rev and not (units and last == now and ln.values[last] > 0 and not SWINGS.search(ln.item)):
            inputs.append(B.Input(key, seg, ln.item, "", B.LEVEL, dict(ln.values), {y: ln.values[last] for y in projected},
                                  f"Held at its {last} level ({-ln.values[last]:,.0f}): this part of the company has no "
                                  "revenue to tie it to, and CREDIT's XPO model holds corporate costs flat.", src))
            plan.append((ln, "flat"))
        elif SWINGS.search(ln.item):
            usual = [y for y in ys if y in B.usual_years(revenue)] if has_rev else ys
            ys = usual if last in usual else ys
            avg = _avg(ln.values[y] for y in ys)
            inputs.append(B.Input(key, seg, ln.item, "", B.LEVEL, dict(ln.values), {y: avg for y in projected},
                                  f"Held at its {ys[0]}-{last} average ({-avg:,.1f}): it swings from year to year "
                                  f"({', '.join(f'{y}: {-ln.values[y]:,.0f}' for y in ys)}), so no trend is assumed.",
                                  src))
            plan.append((ln, "average"))
        elif units and last == now and ln.values[last] > 0 and (not has_rev or OVERHEAD.search(ln.item) and not SALARIES.search(ln.item)):
            inputs += [B.Input(key + "|infl", seg, f"{ln.item}: inflation", "", B.LEVEL, {},
                               {y: OVERHEAD_INFLATION for y in projected},
                               lead + f"Overhead grows with inflation ({OVERHEAD_INFLATION * 100:.0f}% a year)."
                               + (f" The whole line grew {B._pct(B._cagr(ln.values))} a year in {ys[0]}-{last}, volume included."
                                  if len(ys) > 1 and ln.values[ys[0]] > 0 else ""), src, pct=True),
                       B.Input(key + "|follow", seg, f"{ln.item}: share that follows volume", "", B.LEVEL, {},
                               {y: OVERHEAD_FOLLOWS for y in projected},
                               f"{OVERHEAD_FOLLOWS * 100:.0f}% of it moves with volume; the rest is fixed. Credit Wizard's assumption.",
                               "", pct=True)]
            plan.append((ln, "overhead"))
        elif units and last == now and ln.values[last] > 0:
            per = {y: ln.values[y] / units[y] for y in ys if units.get(y) and ln.values[y] > 0}
            seen = f" It grew {B._pct(B._cagr(per))} a year in {min(per)}-{last}." if len(per) > 1 else ""
            inputs.append(B.Input(key + "|unit", seg, f"{ln.item}, per unit: growth", "", B.LEVEL, B._yoy(per),
                                  {y: prices.get(y, OVERHEAD_INFLATION) for y in projected},
                                  lead + "The cost of one unit starts at the segment's price growth, so the margin holds; change either "
                                  "one to move the margin." + seen, src, pct=True))
            plan.append((ln, "unit"))
        elif SALARIES.search(ln.item) and vol and all(vols.get(y) for y in ys):
            per = {y: ln.values[y] / vols[y] for y in ys}
            paid = [y for y in ys if per[y] > 0]                    # a year with no salary cost gives no growth rate
            g = (per[last] / per[paid[0]]) ** (1 / (last - paid[0])) - 1 if last in paid and len(paid) > 1 else 0.0
            vname = vol[1].lower() + (" × working days" if vol[2] else "")
            growth = {b: per[b] / per[a] - 1 for a, b in zip(paid, paid[1:])}
            inputs.append(B.Input(key + "|wage", seg, "Wage inflation", "", B.LEVEL, growth, {y: g for y in projected},
                                  f"Salary cost per unit of volume ({vname}) grew {g * 100:.1f}% a year in "
                                  f"{paid[0] if paid else ys[0]}-{last} in the 10-K: the starting point for pay rises.", src, pct=True))
            inputs.append(B.Input(key + "|prod", seg, "Productivity gain", "", B.LEVEL, {}, {y: 0.0 for y in projected},
                                  "Fewer hours for the same volume. Starts at zero: the history's salary growth already "
                                  "includes past productivity.", "", pct=True))
            inputs.append(B.Input(key + "|flex", seg, "Labor flex", "", B.LEVEL, {},
                                  {y: LABOR_FLEX for y in projected},
                                  f"The share of a volume drop cut from staffing: {LABOR_FLEX * 100:.0f}%, as in the XPO "
                                  "model (staff are kept for the recovery, and no one is hired back until volume passes "
                                  "the staff kept). It only matters in years volume falls.", "", pct=True))
            plan.append((ln, "volume"))
        else:
            inputs.append(_share_input(key, seg, ln.item, ln.values, revenue, projected, src, lead,
                                       getattr(h, "whole", False) or bool(rev_seg and rev_seg.plan.get("own"))))
            plan.append((ln, "share"))
    plan += [(x, "ended") for x in ended]
    if not has_rev and any(m == "overhead" for _, m in plan):
        how = "Overhead with no revenue of its own: it grows with inflation and half of the whole company's volume growth."
    elif not has_rev:
        how = "No revenue, so every line is held at last year."
    else:
        how = ("Each cost the 10-K reports for this segment: running costs as cost per unit × volume, and overhead with inflation and "
               "half of the volume growth." if units else
               "Each cost the 10-K reports for this segment, projected on its own"
               + (f": salaries from wage inflation × {vol[1].lower()} growth less productivity (as the XPO model does "
                  "for LTL), " if vol and any(m == "volume" for _, m in plan) else ": ")
               + "the other costs as a share of the segment's revenue"
               + ", and the lines that swing (gains, pension) at their average.")
    special = [f"{ln.item}: {METHODS[m]}" for ln, m in plan if m in ("fuel", "split")]
    how += " " + "; ".join(special) + "." if special else ""
    profit = _profit([x for x in h.lines if x.segment == seg])
    da = _da([x for x in h.lines if x.segment == seg and x.kind == "other"])[0]
    if any(DA_INSIDE in (x.item, *getattr(x, "parts", [])) for x in lines):
        how += (" The 10-K gives this segment's profit after depreciation and amortization, so its D&A is added back to get "
                "EBITDA.")
    B._set_reasons(inputs, projected)
    return CostSegment(seg, how, inputs, plan, plan={"profit": profit, "da": da, "vol": vol, "has_rev": has_rev, "optional": optional, "fuels": fuels,
                                                        "units": any(m in ("unit", "overhead", "fuel") for _, m in plan)})


def _staffed(vols: dict, flex: Optional[dict], c: Costs) -> dict:
    """The volume the staff is sized for, as the XPO model does it: when volume falls, only the labor-flex share of
    the drop is cut; when it grows, no one is hired until volume passes the staff kept."""
    last = c.actual[-1]
    out = {last: vols.get(last)}
    for y in c.projected:
        v, vp, prev = vols.get(y), vols.get(y - 1), out.get(y - 1)
        if v is None or vp is None or prev is None:
            out[y] = v
        elif v < vp:
            out[y] = prev + (flex[y] if flex else 1.0) * (v - vp)
        else:
            out[y] = max(prev, v)
    return out


def same_kind(vals: dict) -> list:
    """The past years an average can use: only the last three when the amounts before them were at least ten times as large, because then the
    company changed what it counts (Clean Harbors kept stock pay out of its corporate costs until 2022: 27,351, then 447)."""
    ys = sorted(vals)
    old, new = ys[:-3], ys[-3:]
    return new if old and max(abs(vals[y]) for y in new) < 0.1 * min(abs(vals[y]) for y in old) else ys


def compute(c: Costs, a, edits: dict = None) -> Costs:
    """Work out every row. a: the revenue build (segment_build.Analysis) as it stands, edits included."""
    edits = edits or {}
    revs = B.cost_segments(a)
    for s in c.segments:
        by = {i.key: i for i in s.inputs}
        val = {i.key: {**i.values, **edits.get(i.key, {})} for i in s.inputs}
        rseg = revs.get(s.name)
        s.revenue = dict(rseg.revenue) if rseg else {}
        vols = _volume_series(rseg, s.plan["vol"]) if s.plan["vol"] and rseg else {}
        s.rows, s.costs, shares = [], {}, []
        rev_row, cost_rows, inside = None, [], []
        bought = getattr(rseg, "deal_share", None) or {} if rseg else {}       # _deal_costs scales the lines below by it: not twice
        own_rev = {y: v / (bought.get(y) or 1.0) for y, v in s.revenue.items() if v is not None}
        if s.plan["has_rev"]:
            src = next((r for r in (rseg.rows if rseg else []) if r.name == f"{s.name} revenue"), None)
            s.rows.append(B.Row(f"{s.name} revenue", c.units, s.revenue, "calc", note="from the Revenue build tab",
                                f=src.f if src and rseg is a.joined else ("ref", src) if src else None))
            rev_row = s.rows[-1]
        index, index_row = {}, None
        if s.plan.get("units"):
            index = schedule_index(rseg, c.actual, c.projected) if s.plan["has_rev"] and rseg is not a.joined else company_volumes(a)
            pairs = company_pairs(a) if not s.plan["has_rev"] or rseg is a.joined else [] if rseg.plan.get("volumes") else _pairs(rseg) or count_pairs(rseg)
            price = rseg.plan.get("price") if rseg is not None and rseg is not a.joined and s.plan["has_rev"] else None
            if price is not None:
                s.rows.append(price)
            s.rows.append(B.Row(VOLUME_ROW, f"{c.actual[-1]} = 100", index, "calc", note="volume growth from the Revenue build tab",
                                f=("vindex", pairs) if pairs else ("input",)))
            index_row = s.rows[-1]
        for ln, method in s.lines:
            key = f"cost|{s.name}|{ln.item}"
            vals = {y: ln.values[y] for y in c.actual if y in ln.values}
            if method == "ended":
                s.rows.append(B.Row(ln.item, c.units, vals, "calc", source=B._src(ln),
                                    note=f"the 10-Ks stop giving this line after {max(vals, default='')}, so it is not projected", f=("input",)))
            elif method in ("flat", "average"):
                for y in c.projected:
                    vals[y] = val[key][y]
                s.rows.append(B.Row(ln.item, c.units, vals, "input", key, B._src(ln), f=("input",)))
            elif method == "fuel":
                kp, kr, part, now = key + "|fuel", key + "|rest|share", s.plan["fuels"][ln.item], c.actual[-1]
                cost = {**by[kp].history, **{y: val[kp][y] for y in c.projected}}
                s.rows.append(B.Row(by[kp].name, by[kp].unit, cost, "input", kp, by[kp].source, f=("input",)))
                moves = ("chain", [index_row, s.rows[-1]])
                fuel = {now: part * ln.values[now]}
                for y in c.projected:
                    fuel[y] = fuel[y - 1] * (index[y] / index[y - 1]) * (cost[y] / cost[y - 1])
                if part == 1.0:
                    vals |= fuel
                    how = moves
                else:
                    share = {**by[kr].history, **{y: val[kr][y] for y in c.projected}}
                    s.rows.append(B.Row(f"{ln.item}: fuel (estimate)", c.units, fuel, "calc", note="last year × volume growth × fuel price growth", f=moves))
                    rows = [s.rows[-1]]
                    s.rows.append(B.Row(by[kr].name, "%", share, "input", kr, f=("input",)))
                    rest = {y: share[y] * own_rev[y] for y in [now, *c.projected]}
                    s.rows.append(B.Row(f"{ln.item}: other than fuel", c.units, rest, "calc", note="revenue × the share above",
                                        f=("input",) if bought else ("mul", rev_row, s.rows[-1])))
                    rows.append(s.rows[-1])
                    inside += rows
                    vals |= {y: fuel[y] + rest[y] for y in c.projected}
                    how = ("sum", rows)
                s.rows.append(B.Row(ln.item, c.units, vals, "calc", source=B._src(ln), note="fuel follows volume and the fuel price", f=how))
            elif method == "split":
                ki, kf, prev = key + "|infl", key + "|follow", ln.values[max(ln.values)]
                for y in c.projected:
                    prev = prev * ((1 - val[kf][y]) * (1 + val[ki][y]) + val[kf][y] * own_rev[y] / own_rev[y - 1])
                    vals[y] = prev
                s.rows += [B.Row(by[k].name, "%", {y: val[k][y] for y in c.projected}, "input", k, f=("input",)) for k in (ki, kf)]
                s.rows.append(B.Row(ln.item, c.units, vals, "calc", source=B._src(ln), note="the fixed part with inflation, the rest with revenue",
                                    f=("split", s.rows[-2], s.rows[-1], rev_row)))
            elif method in ("unit", "overhead"):
                k = key + ("|unit" if method == "unit" else "|infl")
                kf, prev = key + "|follow", ln.values[max(ln.values)]
                for y in c.projected:
                    g = index[y] / index[y - 1]
                    prev = prev * (1 + val[k][y]) * (g if method == "unit" else 1 + val[kf][y] * (g - 1))
                    vals[y] = prev
                s.rows.append(B.Row(by[k].name, "%", dict(by[k].history) | {y: val[k][y] for y in c.projected}, "input", k, f=("input",)))
                rate, follow = s.rows[-1], None
                if method == "overhead":
                    s.rows.append(B.Row(by[kf].name, "%", {y: val[kf][y] for y in c.projected}, "input", kf, f=("input",)))
                    follow = s.rows[-1]
                s.rows.append(B.Row(ln.item, c.units, vals, "calc", source=B._src(ln),
                                    note="cost per unit × volume" if method == "unit" else "inflation, and part of the volume growth",
                                    f=("unit", rate, index_row, follow)))
            elif method == "share":
                k = key + "|share"
                for y in c.projected:
                    vals[y] = val[k][y] * s.revenue.get(y, 0.0)
                share = {y: by[k].history[y] for y in by[k].history} | {y: val[k][y] for y in c.projected}
                s.rows.append(B.Row(by[k].name, "%", share, "input", k, f=("input",)))
                s.rows.append(B.Row(ln.item, c.units, vals, "calc", source=B._src(ln), note="revenue × the share above",
                                    f=("mul", rev_row, s.rows[-1])))
            else:
                kw, kp, kf = key + "|wage", key + "|prod", key + "|flex"
                staffed = _staffed(vols, val.get(kf), c)
                prev = ln.values[max(ln.values)]
                for y in c.projected:
                    g = staffed[y] / staffed[y - 1] if staffed.get(y - 1) else 1.0
                    prev = prev * (1 + val[kw][y]) * g * (1 - val[kp][y])
                    vals[y] = prev
                wage = dict(by[kw].history) | {y: val[kw][y] for y in c.projected}
                vname = s.plan["vol"][1].lower()
                s.rows += [B.Row("Wage inflation", "%", wage, "input", kw, f=("input",)),
                           B.Row("Productivity gain", "%", {y: val[kp][y] for y in c.projected}, "input", kp,
                                 f=("input",))]
                wage_row, prod_row, flex_row = s.rows[-2], s.rows[-1], None
                if kf in val:
                    s.rows.append(B.Row("Labor flex", "%", {y: val[kf][y] for y in c.projected}, "input", kf,
                                        f=("input",)))
                    flex_row = s.rows[-1]
                vkey, _, per_day, fkey = s.plan["vol"]
                count_row = next((r for r in rseg.rows if r.input_key == vkey), None)
                days_row = next((r for r in rseg.rows if r.input_key == fkey), None) if per_day else None
                volume = ("volume", count_row, days_row, flex_row)
                if any(abs(staffed[y] / vols[y] - 1) > 1e-9 for y in c.projected if vols.get(y)):
                    s.rows.append(B.Row("Staffed volume vs actual volume", "%",
                                        {y: staffed[y] / vols[y] - 1 for y in c.projected if vols.get(y)}, "calc",
                                        note="staff kept above the volume after a drop (labor flex)",
                                        f=("staffed_gap", volume)))
                s.rows.append(B.Row(ln.item, c.units, vals, "calc", source=B._src(ln),
                                    note=f"last year × (1 + wage inflation) × staffed {vname} growth × "
                                         "(1 − productivity)", f=("salary", wage_row, prod_row, volume)))
            s.costs[ln.item] = vals
            cost_rows.append(s.rows[-1])
            if rev_row and method != "share":                 # its % of revenue, under it
                s.rows.insert(-1, B.share_row(ln.item, vals, s.revenue, ("div", cost_rows[-1], rev_row)))
                shares.append((s.rows[-2], vals))
        _deal_costs(c, a, s, rseg, cost_rows)
        for row, vals in shares:                              # the deals can have changed the line
            row.values = {y: v / s.revenue[y] for y, v in vals.items() if s.revenue.get(y)}
        k = s.plan.get("delev")
        if k in val:
            vals = {y: val[k][y] * s.revenue.get(y, 0.0) for y in c.projected}
            s.rows.append(B.Row(by[k].name, "%", dict(val[k]), "input", k, f=("input",)))
            s.rows.append(B.Row(DELEVERAGE_ITEM, c.units, vals, "calc",
                                note="costs that do not shrink with volume (terminals, equipment, overhead)",
                                f=("mul", rev_row, s.rows[-1])))
            s.costs[DELEVERAGE_ITEM] = vals
            cost_rows.append(s.rows[-1])
        live, gone = [ln for ln, m in s.lines if m != "ended"], [ln for ln, m in s.lines if m == "ended"]
        cost_years = [y for y in c.actual if all(y in ln.values for ln in live)]
        profit = s.plan["profit"]
        reported = dict(profit.values) if profit else {}
        total = {y: sum(v.get(y, 0.0) for v in s.costs.values()) for y in cost_years + c.projected}
        for y in cost_years if gone else []:                  # a line that has ended can be the same cost under its older name
            less = total[y] - sum(x.values.get(y, 0.0) for x in gone)
            if y not in reported or abs(s.revenue.get(y, 0.0) - less - reported[y]) < abs(s.revenue.get(y, 0.0) - total[y] - reported[y]):
                total[y] = less
        # what the 10-K's EBITDA leaves out of revenue less these costs (other adjustments), projected at its average
        other = {y: s.revenue.get(y, 0.0) - total[y] - reported[y] for y in cost_years if y in reported}
        other_how = None
        if other:
            if s.plan["has_rev"]:
                usual = [y for y in other if y in B.usual_years({k: s.revenue.get(k) for k in c.actual})]
                usual = max(other) in usual and usual or list(other)
                usual = [y for y in usual if y in same_kind(other)]
                sh = _avg(other[y] / s.revenue[y] for y in (usual[-1:] if s.plan.get("in_line") else usual) if s.revenue.get(y))
                other |= {y: sh * s.revenue.get(y, 0.0) for y in c.projected}
                other_how = ("times", rev_row, sh)
            else:
                flat = _avg(other[y] for y in same_kind(other))
                other |= {y: flat for y in c.projected}
                other_how = ("const", flat)
        s.ebitda = {y: reported[y] for y in c.actual if y in reported}
        if not reported and not s.plan["has_rev"]:            # corporate with no profit line: less its costs
            s.ebitda = {y: -total[y] for y in cost_years}
        for y in c.projected:
            s.ebitda[y] = s.revenue.get(y, 0.0) - total[y] - other.get(y, 0.0)
        s.rows.append(B.Row("Total costs", c.units, total, "sub", f=("sum", cost_rows)))
        total_row, other_row = s.rows[-1], None
        if any(abs(v) > 0.5 for y, v in other.items() if y in c.actual):
            s.rows.append(B.Row("Other adjustments", c.units, other, "calc",
                                note="revenue less costs less the reported EBITDA; projected at its average",
                                f=other_how))
            other_row = s.rows[-1]
        s.rows.append(B.Row("Adjusted EBITDA", c.units, s.ebitda, "total", source=B._src(profit),
                            f=("ebitda", rev_row, total_row, other_row, None if other_row else other_how)))
        ebitda_row = s.rows[-1]
        if s.plan["has_rev"]:
            s.margin = {y: s.ebitda[y] / s.revenue[y] for y in s.ebitda if s.revenue.get(y)}
            s.rows.append(B.Row("Adjusted EBITDA margin", "%", s.margin, "calc", f=("div", ebitda_row, rev_row)))
        da = s.plan["da"]
        if da and s.plan["has_rev"]:
            dl = max(da.values)
            share = da.values[dl] / s.revenue[dl] if s.revenue.get(dl) else 0.0
            s.da = {y: da.values[y] for y in c.actual if y in da.values} | {
                y: share * s.revenue.get(y, 0.0) for y in c.projected}
            s.operating_ratio = {y: 1 - (s.ebitda[y] - s.da[y]) / s.revenue[y] for y in s.ebitda
                                 if y in s.da and s.revenue.get(y)}
            s.rows.append(B.Row(da.item, c.units, s.da, "calc", source=B._src(da),
                                note=f"held at its {dl} share of revenue ({share * 100:.1f}%)",
                                f=("times", rev_row, share)))
            s.rows.append(B.Row("Adjusted operating ratio", "%", s.operating_ratio, "calc",
                                note="1 − (EBITDA − D&A) ÷ revenue", f=("or", ebitda_row, s.rows[-1], rev_row)))
        _signs(s, inside + cost_rows + [total_row] + ([other_row] if other_row else []), {id(r) for r, _ in shares} | {
            id(r) for r in s.rows if r.input_key.endswith("|share")})
    return c


def _signs(s: CostSegment, rows: list, share_rows: set) -> None:
    """The rows as shown: costs are negative, and a gain or income inside them is positive. CostSegment.costs stays positive."""
    for r in rows:
        r.values = {y: -v if v else v for y, v in r.values.items()}
        if r.f and r.f[0] == "mul":
            r.f = ("nmul", *r.f[1:])
        elif r.f and r.f[0] in ("times", "const"):
            r.f = (*r.f[:-1], -r.f[-1])
    for r in s.rows:                                      # a cost's share stays positive; a gain's has the sign of its line
        if id(r) in share_rows and r.f and r.f[0] == "div":
            if SWINGS.search(r.name):
                r.values = {y: -v if v else v for y, v in r.values.items()}
            else:
                r.f = ("share", *r.f[1:])


def shown_sign(item: str, values: dict, revenue: dict) -> tuple:
    """(the line, its % of revenue) for the whole company, with the signs of _signs."""
    neg = {y: -v if v else v for y, v in values.items() if v is not None}
    return neg, neg if SWINGS.search(item) else values


def _parts(ln) -> list:
    return list(getattr(ln, "parts", None) or [ln.item])


def simplify(c: Costs, a) -> Costs:
    """The simple version of a computed detailed build: lines of a kind are combined, and each combined line is projected with one
    number (its share of revenue; an amount for corporate), which is what its lines add up to in the detailed version."""
    out = copy.copy(c)
    out.detail, out.simple, out.segments = c, True, []
    for s in c.segments:
        live, gone = [ln for ln, m in s.lines if m != "ended"], [(ln, m) for ln, m in s.lines if m == "ended"]
        has_rev = s.plan["has_rev"]
        kinds = {}
        for ln in live:
            kind = f"{s.name} costs" if not has_rev else "Gains, pension and other" if SWINGS.search(ln.item) else "Payroll" \
                if PAYROLL.search(ln.item) else "Overhead" if OVERHEAD.search(ln.item) else "Operating costs"
            kinds.setdefault(kind, []).append(ln)
        inputs, lines, weights = [], [], {}
        for kind, group in kinds.items():
            if len(group) == 1:
                ln = group[0]
            else:
                name = kind if not any(kind == x.item for x in live) else kind + " (combined)"
                ln = _fold(s.name, name, group)
            ahead = {y: sum(s.costs[x.item].get(y, 0.0) for x in group) for y in c.projected}
            weights[ln.item] = {x.item: {y: s.costs[x.item].get(y, 0.0) / ahead[y] if ahead[y] else 1.0 / len(group) for y in c.projected}
                                for x in group}
            src = B._src(ln)
            each = "" if len(group) == 1 else (f"{', '.join(x.item for x in group[:-1])} and {group[-1].item}, combined. ")
            key = f"cost|{s.name}|{ln.item}"
            if has_rev and kind == "Gains, pension and other":        # a gain is an amount, not a share of sales
                deal = getattr(B.cost_segments(a).get(s.name), "deal_share", None) or {}
                vals = {y: ahead[y] / (deal.get(y) or 1.0) for y in c.projected}
                inputs.append(B.Input(key, s.name, ln.item, "", B.LEVEL, dict(ln.values), vals,
                                      f"{each}One amount, the average of its past years, as in the detailed version.", src))
                lines.append((ln, "average"))
            elif has_rev:
                past = {y: v / s.revenue[y] for y, v in ln.values.items() if s.revenue.get(y)}
                vals = {y: ahead[y] / s.revenue[y] if s.revenue.get(y) else 0.0 for y in c.projected}
                why = (f"{each}One number, its share of revenue ({vals[c.projected[0]] * 100:.1f}% in {c.projected[0]}): the same dollars as "
                       "in the detailed version.")
                inputs.append(B.Input(key + "|share", s.name, f"{ln.item}, % of revenue", "", B.LEVEL, past, vals, why, src, pct=True,
                                      usual=[y for y in B.usual_years({y: s.revenue.get(y) for y in c.actual}) if y in past]))
                lines.append((ln, "share"))
            else:
                inputs.append(B.Input(key, s.name, ln.item, "", B.LEVEL, dict(ln.values), ahead,
                                      f"{each}One amount, the same as in the detailed version.", src))
                lines.append((ln, "flat"))
        keep = s.plan.get("delev")
        inputs += [i for i in s.inputs if keep and i.key == keep]
        B._set_reasons(inputs, c.projected)
        combined = [f"{x.item} = {', '.join(x.parts)}" for x, _ in lines if len(_parts(x)) > 1]
        how = ("Lines of a kind are combined and projected with one number each" + (": " + "; ".join(combined) if combined else "") + "."
               if has_rev or combined else s.how)
        n = CostSegment(s.name, how, inputs, lines + gone, plan={**s.plan, "vol": None, "units": False, "weights": weights})
        out.segments.append(n)
    return compute(out, a)


def _deal_costs(c: Costs, a, s: CostSegment, rseg, cost_rows: list) -> None:
    """Deals and savings from Projection building (engine/events.py). A business bought or sold scales the lines that
    don't already follow revenue (salaries, swings) by the segment's revenue after the deal ÷ before it; a margin
    given for the business adds the difference from the segment's own margin; savings are a cost line of their own."""
    share = getattr(rseg, "deal_share", None) or {} if rseg else {}
    if share:
        for ln, method in s.lines:
            if method == "share":
                continue
            vals = s.costs.get(ln.item)
            if not vals:
                continue
            for y in c.projected:
                if y in vals:
                    vals[y] = vals[y] * share.get(y, 1.0)
            row = next((r for r in reversed(cost_rows) if r.values is vals), None)
            if row is not None:
                row.f, row.math = ("input",), ("after_deals", share)
                row.note = (row.note + "; " if row.note else "") + "× revenue after the deals ÷ before (Projection " \
                                                                    "building)"
    profit = s.plan.get("profit")
    last = c.actual[-1]
    rev_last = s.revenue.get(last)
    m_seg = profit.values.get(last) / rev_last if profit and rev_last and profit.values.get(last) is not None else None
    deals = getattr(a, "deals", {}) or {}
    for d in [x for v in deals.values() for x in v] if rseg is not None and rseg is a.joined else deals.get(s.name, []):
        label, amounts, m = d[0], d[1], d[2]
        if m is None or m_seg is None or (len(d) > 3 and d[3]):
            continue
        vals = {y: amounts.get(y, 0.0) * (m_seg - m) for y in c.projected}
        name = f"Margin difference: {label}"
        s.rows.append(B.Row(name, c.units, vals, "input", note=f"its revenue × ({last} segment margin "
                                                                f"{m_seg * 100:.1f}% − its {m * 100:.1f}%)",
                            f=("input",), math=("margin_gap", amounts, m_seg, m)))
        s.costs[name] = vals
        cost_rows.append(s.rows[-1])
    for label, vals in c.extra.get(s.name, []):
        vals = {y: vals.get(y, 0.0) for y in c.projected}
        s.rows.append(B.Row(label, c.units, vals, "input", note="from Projection building", f=("input",)))
        s.costs[label] = vals
        cost_rows.append(s.rows[-1])


# ------------------------------------------------------------------------------------------------ guidance

def _guides_for(seg: str, guides: list, c: Costs) -> list:
    out = []
    for g in guides or []:
        if (not g.checked or not g.has_numbers or g.metric not in GUIDED or g.basis in ("quarter", "long term")
                or not g.to_year or g.to_year not in c.projected):
            continue
        a, b = S._key(g.segment or "Total"), S._key(seg)
        if a == b or (a and b and (a in b or b in a)):
            out.append(g)
    return sorted(out, key=lambda g: g.to_year)


def measure(g, s: CostSegment) -> Optional[float]:
    """The guided number as the cost build gives it, in the guide's units."""
    b = g.to_year
    if g.metric in ("ebitda", "ebitda_growth", "ebitda_margin") and b not in s.ebitda:
        return None
    if g.metric == "ebitda":
        return s.ebitda[b]
    if g.metric == "ebitda_margin":
        return s.margin.get(b, 0.0) * 100 if b in s.margin else None
    if g.metric == "ebitda_growth":
        a_ = g.from_year if g.basis in ("CAGR", "average", "change") and g.from_year else b - 1
        if a_ not in s.ebitda or s.ebitda[a_] <= 0 or s.ebitda[b] <= 0:
            return None
        return ((s.ebitda[b] / s.ebitda[a_]) ** (1 / (b - a_)) - 1) * 100
    if g.metric == "operating_ratio":
        return s.operating_ratio[b] * 100 if b in s.operating_ratio else None
    a_ = g.from_year or b - 1
    if a_ not in s.operating_ratio or b not in s.operating_ratio:
        return None
    return (s.operating_ratio[a_] - s.operating_ratio[b]) * 1e4


def _lever(s: CostSegment) -> list:
    """The inputs guidance moves: the productivity gain, else the share of the biggest cost."""
    prod = [i for i in s.inputs if i.key.endswith("|prod")]
    if prod:
        return prod
    per_unit = [i for i in s.inputs if i.key.endswith("|unit")]
    if per_unit:
        biggest = {f"cost|{s.name}|{ln.item}|unit": max(ln.values.values()) for ln, _ in s.lines}
        return [max(per_unit, key=lambda i: biggest.get(i.key, 0))]
    shares = [i for i in s.inputs if i.key.endswith("|share")]
    return [max(shares, key=lambda i: max(i.history.values(), default=0))] if shares else []


def _what(g, seg: str) -> str:
    n = g.name
    return f"{seg} {n[0].lower() + n[1:]} {g.period_text()}: {g.range_text()}"


def _unit(g) -> str:
    return {"%": "%", "bps": " bps"}.get(g.unit, "")


def _years(ys: list) -> str:
    return f"In {ys[0]}" if len(ys) == 1 else f"In {ys[0]}-{ys[-1]}"


def _src_text(g) -> str:
    return (g.sources[0]["document"] + ", p." + str(g.sources[0]["page"]) + ": \"" + g.sources[0]["quote"] + "\""
            if g.sources else "")


def _aim(c: Costs, a, s: CostSegment, guides: list) -> None:
    done_to, aimed = c.actual[-1], []
    for g in _guides_for(s.name, guides, c):
        compute(c, a)
        now = measure(g, s)
        levers = _lever(s)
        if now is None or not levers:
            continue
        what = _what(g, s.name)
        aim = B._target(g, now)
        if aim is None:
            extra = f" Gives {now:,.1f}{_unit(g)} for {what}: inside management's guidance, so no change ({_src_text(g)})."
            for i in levers:
                i.why += extra
                for y in c.projected:
                    if y <= g.to_year:
                        i.reasons[y] = i.reasons.get(y, "") + extra
            continue
        years = [y for y in c.projected if done_to < y <= g.to_year] or [g.to_year]   # earlier years are set
        base = {i.key: dict(i.values) for i in levers}
        cut = levers[0].key.endswith("|prod")          # productivity: more = lower costs; a share: more = higher
        up = g.metric != "operating_ratio"             # a higher measure is better, except the operating ratio

        def at(d):
            for i in levers:
                for y in years:
                    i.values[y] = base[i.key][y] + (d if cut else -d)
            compute(c, a)
            return measure(g, s)

        lo, hi = -0.3, 0.3
        for _ in range(60):
            mid = (lo + hi) / 2
            v = at(mid)
            if v is None:
                break
            if (v < aim) == up:
                lo = mid
            else:
                hi = mid
        d = (lo + hi) / 2
        at(d)
        moved = (f"{'raised' if (d > 0) == cut else 'lowered'} by {abs(d) * 100:.2f} points to meet management's "
                 f"guidance: {what} ({_src_text(g)}). Before that it gave {now:,.1f}{_unit(g)}.")
        for i in levers:
            i.why += f" {_years(years)} it is {moved}"
            for y in years:
                i.reasons[y] = i.reasons.get(y, i.why) + " It is " + moved
        aimed.append(what)
        done_to = g.to_year
    if aimed:
        c.notes.append(f"{s.name}: costs aimed at management's guidance (" + "; ".join(
            w[len(s.name) + 1:] for w in aimed) + ").")


def recommended(c: Costs, a) -> list:
    """[(segment, cost line, "High" / "Medium" / "Low", why, can it be built?)], the most important first: the cost lines besides the
    cost of sales. Rated by what a realistic miss does to the company's EBITDA: 10% of the line, or its usual yearly move as a share of
    revenue when that is more."""
    last, out = c.actual[-1], []
    ebitda, revenue = c.total("Adjusted EBITDA").get(last) or 0.0, a.total.get(last) or 0.0
    for s in c.segments:
        for ln in [x for x, m in s.lines if m != "ended" and x.item in s.plan.get("optional", {})]:
            v, rev = ln.values, s.revenue.get(last) or 0.0
            if not rev or not v.get(last):
                continue
            share = {y: v[y] / s.revenue[y] for y in sorted(v) if s.revenue.get(y)}
            moves = [abs(share[y] - share[y - 1]) for y in share if y - 1 in share]
            swing, flat = _avg(moves) * rev, MISS * abs(v[last])
            miss = max(swing, flat)
            size = miss / ebitda if ebitda > 0 else miss / revenue if revenue else 0.0
            level = next((w for x, w in (RATING if ebitda > 0 else RATING_REVENUE) if size >= x), "Low")
            was = v.get(last - 1)
            grew = f", and it {'rose' if v[last] >= was else 'fell'} {abs(v[last] / was - 1) * 100:.0f}% in {last}" if was and was > 0 else ""
            cash = f"${miss * S.dollars(c.units) / 1e6:,.0f}M" + (f", {size * 100:.0f}% of EBITDA" if ebitda > 0 and size >= 0.005 else "")
            why = f"{share[last] * 100:.0f}% of {last} revenue{grew}. " + (
                f"Its share of revenue usually moves {_avg(moves) * 100:.1f} points a year: {cash}." if swing > flat else
                f"A {MISS * 100:.0f}% miss moves EBITDA by {cash}.")
            if OVERHEAD.search(ln.item) and not SALARIES.search(ln.item):
                why += " Much of it is fixed, so margins shrink if sales fall."
            out.append((s.name, ln.item, level, why, s.plan["optional"][ln.item], size))
    return [x[:5] for x in sorted(out, key=lambda x: -x[5])]


def build(h, a, guides: list = None, simple: bool = False, built=None) -> Costs:
    """The app's starting cost build. a: the revenue build (segment_build.Analysis). built: see _plan."""
    h = to_ebitda(one_name(h))
    revs = B.cost_segments(a)
    segs = [x for x in (h.segments or []) if S._key(x) != "total"]
    if not any(S._key(x) == "corporate" for x in segs) and any(x.segment.lower() == "corporate" for x in h.lines):
        segs.append(next(x.segment for x in h.lines if x.segment.lower() == "corporate"))
    company = company_volumes(a)
    if a.joined is not None:                              # one segment's costs on its lines of revenue: all of their volumes
        a.joined.plan["volumes"] = company
    planned = [_plan(h, seg, revs.get(seg), a.projected, company, built) for seg in segs]
    c = Costs(a.units, a.actual, a.projected, [p for p in planned if p])
    for x in h.lines:
        if S._key(x.segment) == "total" and x.kind in ("cost", "profit"):
            c.reported["Adjusted EBITDA" if x.kind == "profit" else x.item] = x
    compute(c, a)
    for s in c.segments:
        _in_line(c, a, s)
    for s in c.segments:
        _aim(c, a, s, guides)
    compute(c, a)
    c.checks = check(c, guides)
    return simplify(c, a) if simple else c


IN_LINE = 0.03                 # a margin this far outside its usual years' range has no reason to be there


def _in_line(c: Costs, a, s: CostSegment) -> None:
    """The first projected margin belongs in the range of the segment's usual years. When the average shares put it outside, the
    costs start from the last year's shares instead, which give the last year's margin."""
    first = c.projected[0]
    past = [s.margin[y] for y in B.usual_years({y: s.revenue.get(y) for y in c.actual}) if y in s.margin]
    if not past or first not in s.margin or min(past) - IN_LINE <= s.margin[first] <= max(past) + IN_LINE:
        return
    before = s.margin[first]
    s.plan["in_line"] = True
    for i in s.inputs:
        last = max(i.history, default=None)
        if i.key.endswith("|share") and last is not None:
            i.values = {y: i.history[last] for y in c.projected}
            i.why = (f"Held at its {last} share of revenue ({i.history[last] * 100:.1f}%): the average shares gave a {first} margin of "
                     f"{before * 100:.1f}%, outside the {min(past) * 100:.1f}% to {max(past) * 100:.1f}% of its past years.")
            i.reasons = {y: i.why for y in c.projected}
    compute(c, a)


def check(c: Costs, guides: list) -> list:
    """[(guidance, what the build gives, unit, met?, page and quote)] for the build as it stands."""
    out = []
    for s in c.segments:
        for g in _guides_for(s.name, guides, c):
            v = measure(g, s)
            if v is not None:
                out.append((_what(g, s.name), v, _unit(g), B._target(g, round(v, 6)) is None, _src_text(g)))
    return out


# ------------------------------------------------------------------------------------------------ the downside

def downside(base: Costs, a) -> Costs:
    """The XPO model's downside for costs, on the downside revenue (a): the first projected year as in the base case;
    then no productivity gain (management's targets are not assumed in a downturn), labor flex (only half of a volume
    drop is cut from staffing) and a fixed-cost deleverage add-on of 0.5 / 1.0 / 0.75 / 0.25 points of revenue."""
    if base.simple and base.detail is not None:
        base.detail.extra = base.extra
        return simplify(downside(base.detail, a), a)
    c = copy.deepcopy(base)
    c.case, c.notes, c.checks = "downside", [], []
    first, rest = c.projected[0], c.projected[1:]
    steps = dict(zip(c.projected, DELEVERAGE))
    revs = B.cost_segments(a)
    for s in c.segments:
        prices = {}
        if s.plan.get("units") and s.plan["has_rev"] and s.name in revs:
            prices = price_growth(revs[s.name], schedule_index(revs[s.name], c.actual, c.projected), c.projected)
        for i in s.inputs:
            i.reasons[first] = "Same as the base case. " + i.reasons.get(first, i.why)
            for y in rest:
                if i.key.endswith("|unit") and y in prices:
                    i.values[y] = prices[y]
                    i.reasons[y] = ("Downside: suppliers' prices slow with the segment's own. What it can't cut is in the fixed-cost "
                                    "deleverage below.")
                elif i.key.endswith("|prod"):
                    i.values[y] = 0.0
                    i.reasons[y] = ("Downside: no productivity gain. Management's productivity targets are not assumed "
                                    "in a downturn; the cost cuts come only from labor flex.")
                elif i.key.endswith("|flex"):
                    r = i.reasons.get(y, i.why)
                    i.reasons[y] = ("Downside: " + r[0].lower() + r[1:] + " Volume falls in the recession years, so "
                                    "salaries fall by less than volume.")
                else:
                    i.reasons[y] = ("Same as the base case (as a share of the smaller downside revenue). " if i.pct
                                    else "Same as the base case. ") + i.reasons.get(y, i.why)
            i.why = "Downside case. " + B.summary(i)
        if not s.plan["has_rev"]:
            continue
        k = f"cost|{s.name}|deleverage"
        had = next((i.values for i in s.inputs if i.key == k), {})             # a slowdown in the base case (engine/story.py)
        s.inputs = [i for i in s.inputs if i.key != k]
        inp = B.Input(k, s.name, f"{DELEVERAGE_ITEM}, % of revenue", "", B.LEVEL, {},
                      {y: steps.get(y, 0.0) + had.get(y, 0.0) for y in c.projected}, "", pct=True)
        words = {0: "None in the first year: as in the base case.",
                 1: "First recession year: costs that do not shrink with volume (terminals, equipment, overhead) "
                    "add 0.5 points of revenue, the XPO model's downside step.",
                 2: "The trough: 1.0 point of revenue, the XPO model's downside step.",
                 3: "Last recession year: 0.75 points, the XPO model's downside step.",
                 4: "Recovery: 0.25 points, the last of it (the XPO model's downside step)."}
        for n, y in enumerate(c.projected):
            inp.reasons[y] = words.get(n, "Gone by now: none.")
        inp.why = "Downside case. " + B.summary(inp)
        s.inputs.append(inp)
        s.plan["delev"] = k
    c.notes.append(f"Downside: {first} as in the base case; from {rest[0]} no productivity gain, labor flex and a "
                   "fixed-cost deleverage add-on, like the XPO model's downside case.")
    return compute(c, a)
