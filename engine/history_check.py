"""Whether the builds' projections stay near the company's own past, and when they don't, whether there is a reason.

    revenue(a, edits, ltm) -> [Break]       each segment's growth against its usual years, and the first year against the last twelve months
    costs(c, a, edits, ltm) -> [Break]      each cost's share of revenue and each margin against theirs

A Break with a reason (management's guidance, your own change, an answer in Projection building, a deal) is fine and only said;
one without is a warning. The usual years leave out a year revenue moved by more than half (segment_build.usual_years). The
downside case is not checked: a recession is meant to leave the past."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from . import segment_build as B

GROWTH_ROOM = 0.05        # growth may be this far outside its past range
MARGIN_ROOM = 0.05        # and a margin
REST_ROOM = 0.10          # the quarters still to come may grow this much faster or slower than the ones reported
SHARE_ROOM = 0.25         # a cost's share of revenue: this part of the range's edge, and at least ...
SHARE_LEAST = 0.015       # ... this many points of revenue
REASONS = [(r"a gallon", "the price of fuel"), (r"management's\s+guidance|to meet", "management's guidance"), (r"Projection building", "your answers or a deal"),
           (r"first full year", "the first full year of a business it bought")]


@dataclass
class Break:
    text: str
    reason: str = ""          # why it is fine; "" when nothing explains it


def _why(inputs: list, edits: dict, ys: list) -> str:
    if any(y in (edits or {}).get(i.key, {}) for i in inputs for y in range(min(ys) - 4, max(ys) + 1)):
        return "you changed it"
    said = " ".join(i.reasons.get(y, "") for i in inputs for y in ys)
    return next((words for rx, words in REASONS if re.search(rx, said)), "")


def _out(values: dict, past: list, years: list, below: float, above: float) -> list:
    """The projected years outside the past range and its room."""
    return [y for y in years if values.get(y) is not None and not min(past) - below - 1e-9 <= values[y] <= max(past) + above + 1e-9]


def _said(name: str, values: dict, ys: list, past: dict) -> str:
    worst = max(ys, key=lambda y: max(min(past.values()) - values[y], values[y] - max(past.values())))
    lo, hi, span = min(past.values()), max(past.values()), B._span(sorted(past))
    was = f"{lo * 100:.1f}%" if round(lo, 3) == round(hi, 3) else f"{lo * 100:.1f}% to {hi * 100:.1f}%"
    return f"{name} is {values[worst] * 100:.1f}% in {worst}E, against {was} in {span}"


def first_year(a, edits: dict = None, ltm=None) -> list:
    """The first projected year against the quarters of it already reported: what the quarters still to come would have to do."""
    last, n = a.actual[-1], getattr(ltm, "quarters", 0) if ltm else 0
    now = ltm.get("All", "Total revenue") if n else None
    if not now or not a.total.get(last) or not a.total.get(last + 1):
        return []
    known, grows, left = now / a.total[last] - 1, a.total[last + 1] / a.total[last] - 1, 1 - n / 4
    rest, pace = (grows - known) / left, known / (n / 4)
    if abs(rest - pace) <= REST_ROOM:
        return []
    many = f"{4 - n} quarters" if n < 3 else "quarter"
    return [Break(f"Total revenue {'grows' if grows >= 0 else 'falls'} {abs(grows) * 100:.1f}% in {last + 1}E, but the {n} quarter{'s' if n > 1 else ''} reported "
                  f"{'are' if n > 1 else 'is'} {'up' if pace >= 0 else 'down'} {abs(pace) * 100:.1f}% on a year earlier. The last {many} would have to "
                  f"{'grow' if rest >= 0 else 'fall'} {abs(rest) * 100:.1f}%", _why([i for s in a.segments for i in s.inputs], edits, [last + 1]))]


def revenue(a, edits: dict = None, ltm=None) -> list:
    out = []
    if a.case != "base":
        return out
    out += first_year(a, edits, ltm)
    for s in a.segments:
        used = B.usual_years({y: s.revenue.get(y) for y in a.actual})
        growth = {y: s.revenue[y] / s.revenue[y - 1] - 1 for y in a.years if s.revenue.get(y - 1) and s.revenue.get(y) is not None}
        past = {y: growth[y] for y in used if y - 1 in used and y in growth}
        if not past:                                       # one usual year: only growth no company keeps up
            ys = [y for y in a.projected if y in growth and not B.STEEPEST - 1e-9 <= growth[y] <= B.FASTEST + GROWTH_ROOM]
            if ys:
                out.append(Break(f"{s.name} revenue growth is {growth[ys[0]] * 100:.1f}% in {ys[0]}E, with no steady past to compare it with",
                                 _why(s.inputs, edits, ys)))
            continue
        ys = _out(growth, [*past.values(), B.LONG_RUN], a.projected, GROWTH_ROOM, GROWTH_ROOM)
        if ys:
            deal = "a deal" if getattr(s, "deal_share", None) else ""
            out.append(Break(_said(f"{s.name} revenue growth", growth, ys, past), _why(s.inputs, edits, ys) or deal))
    return out


def costs(c, a, edits: dict = None, ltm=None, rev_edits: dict = None) -> list:
    out = []
    if c.case != "base":
        return out
    revs = B.cost_segments(a)
    for s in c.segments:
        used = [y for y in B.usual_years({y: s.revenue.get(y) for y in c.actual})]
        if not s.plan.get("has_rev") or not used:
            continue
        rev = revs.get(s.name)
        deal = "a deal" if rev is not None and getattr(rev, "deal_share", None) or c.extra.get(s.name) else ""
        moved = _why(rev.inputs, rev_edits, c.projected) if rev is not None else ""       # the revenue under it was changed
        for ln, method in s.lines:
            if method == "ended":
                continue
            vals = s.costs.get(ln.item, {})
            share = {y: v / s.revenue[y] for y, v in vals.items() if s.revenue.get(y)}
            past = {y: share[y] for y in used if y in share}
            if not past:
                continue
            lo, hi = min(past.values()), max(past.values())
            ys = _out(share, list(past.values()), c.projected, max(SHARE_LEAST, SHARE_ROOM * abs(lo)), max(SHARE_LEAST, SHARE_ROOM * abs(hi)))
            if ys:
                mine = [i for i in s.inputs if i.key.startswith(f"cost|{s.name}|{ln.item}")]
                out.append(Break(_said(f"{s.name}: {ln.item}, % of revenue,", share, ys, past), _why(mine, edits, ys) or deal or moved))
        past = {y: s.margin[y] for y in used if y in s.margin}
        now = ltm.get(s.name, "Adjusted EBITDA margin") if ltm else None
        ys = _out(s.margin, [*past.values(), *([now] if now is not None else [])], c.projected, MARGIN_ROOM, MARGIN_ROOM) if past else []
        if ys:
            text = _said(f"{s.name} adjusted EBITDA margin", s.margin, ys, past) + (f" and {now * 100:.1f}% in the last twelve months" if now is not None else "")
            out.append(Break(text, _why(s.inputs, edits, ys) or deal or moved))
    return out


def summary(breaks: list) -> Optional[tuple]:
    """([the unexplained ones], [the explained ones with their reason])."""
    return [b.text + "." for b in breaks if not b.reason], [f"{b.text}: {b.reason}." for b in breaks if b.reason]
