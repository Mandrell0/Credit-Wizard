"""Whether the builds' projections stay near the company's own past, and when they don't, whether there is a reason.

    revenue(a, edits) -> [Break]            each segment's growth against its usual years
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
SHARE_ROOM = 0.25         # a cost's share of revenue: this part of the range's edge, and at least ...
SHARE_LEAST = 0.015       # ... this many points of revenue
REASONS = [(r"management's\s+guidance|to meet", "management's guidance"), (r"Projection building", "your answers or a deal"),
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


def revenue(a, edits: dict = None) -> list:
    out = []
    if a.case != "base":
        return out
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
