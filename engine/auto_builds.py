"""The Revenue and Cost Builds for a model that has none yet, so that every exported model carries both.

They are made from the company's own income statement (whole_company.history: each line of revenue, each running cost) and start
from the model's own projections: the same total revenue growth, the same cost shares. Builds by segment, made from the 10-Ks in
the first tab, always come first."""
from __future__ import annotations

from typing import Optional

from . import cost_build as C, model_build as MB, segment_build as B, segments as S, statements as T, whole_company as W

LTM = MB.LTM
PLAIN = " (without D&A)"


def _from_totals(b) -> Optional[S.History]:
    """Revenue and one running cost from the filings' tagged totals, when the statement pages can't be read."""
    h, cols = b.hist, MB._cols(b.years)
    rev, ebitda = {}, {}
    for c, end in zip(cols, b.years):
        r = h.get("revenue", {}).get(c)
        parts = [h.get(k, {}).get(c) for k in ("pretax", "int_expense", "int_income", "dna")]
        if r and parts[0] is not None and parts[3] is not None:
            rev[int(end[:4])] = r
            ebitda[int(end[:4])] = parts[0] - (parts[1] or 0.0) - (parts[2] or 0.0) + parts[3]
    if len(rev) < 2 or max(rev) != b.last_year:
        return None
    units = "thousands of US dollars"
    lines = [S.Line(W.NAME, "Revenue", "revenue", units, dict(rev), {}), S.Line(S.TOTAL, "Revenue", "revenue", units, dict(rev), {}),
             S.Line(W.NAME, "Operating costs (without D&A)", "cost", units, {y: rev[y] - ebitda[y] for y in rev}, {}),
             S.Line(W.NAME, "Adjusted EBITDA", "profit", units, ebitda, {})]
    return S.History(b.company, units, sorted(rev), [W.NAME], lines, descriptions={}, whole=True)


def _grow(a, b, got) -> None:
    """The lines of revenue grow so that their total grows as the model's revenue does. In a year already under way each line starts
    from its own last twelve months."""
    target = b.segments[0][2] if len(b.segments) == 1 else None
    if not target:
        return
    last, ltm = a.actual[-1], getattr(got, "ltm", None) or {}
    lines = [(s, i) for s in a.segments for i in s.inputs if i.mode == B.GROWTH]
    prev = {i.key: (i.history.get(last) or 0.0) for _, i in lines}
    under_way = MB.quarters_out(b) >= 2
    for n, y in enumerate(a.projected[:5]):
        own = {}
        for _, i in lines:
            own[i.key] = i.values.get(y, 0.0)
            now = ltm.get((T.IS, i.name.split("Revenue: ", 1)[-1].split(":  ")[0]))
            if n == 0 and under_way and now and prev[i.key] > 0 and abs(now / prev[i.key] - 1) <= 0.5:
                own[i.key] = now / prev[i.key] - 1
        total = sum(prev.values())
        if total <= 0:
            return
        gap = target[n] - sum(prev[k] * g for k, g in own.items()) / total
        for _, i in lines:
            g = own[i.key] + gap
            i.values[y] = round(g, 6)
            i.reasons[y] = (f"{b.last_year + 1} follows the last twelve months." if n == 0 and under_way else
                            "The line's own trend, moved so the lines add up to the model's revenue growth.")
            prev[i.key] *= 1 + g
    for _, i in lines:
        i.why = f"All lines together: {b.segment_why}"


def _share(c, fit) -> None:
    """Each cost starts from the share of revenue the model already works with, year by year."""
    from . import model_fit as F
    last = c.actual[-1]
    for s in c.segments if fit.cols else []:
        by_key = {f"cost|{s.name}|{ln.item}|share": ln for ln, _ in s.lines}
        for i in s.inputs:
            ln = by_key.get(i.key)
            if ln is None:
                continue
            name = ln.item.removesuffix(PLAIN)
            it = next((x for x in fit.is_items if x.kind in ("cogs", "cost") and x.way == "pct_revenue" and x.group is not None and
                       any(m.item == name for m, _ in x.group.members)), None)
            if it is None or not ln.values.get(last) or not isinstance(it.value, (int, float)):
                continue
            k, rev = MB._units(c.units), F._rev(fit)[fit.cols[-1]]
            mine, whole = ln.values[last] * k, sum(x.values.get(last) or 0.0 for x in by_key.values() if any(
                m.item == x.item.removesuffix(PLAIN) for m, _ in it.group.members)) * k
            if whole <= 0:
                continue
            for n, y in enumerate(c.projected[:5]):      # what the line holds that the build doesn't (or the other way) stays out
                i.values[y] = round(mine / whole * (F._at(it, n) + (whole - (F._cost(fit, it, fit.cols[-1]) or 0.0)) / rev), 6)
                i.reasons[y] = it.why
            i.why = it.why or i.why


def make(b, got=None, fit=None, a=None) -> tuple:
    """(Revenue Build, Cost Build), or (None, None) when the filings give no revenue. a: the person's own Revenue Build, kept as it is."""
    h = None
    if got is not None and got.statements.of(T.IS):
        h = W.history(got.statements, b.company, W.embedded_depreciation(b.cik, got.statements))
        if h is not None and max(h.years) != b.last_year:
            h = None
    if h is None or not any(x.kind == "cost" for x in h.lines):
        h = _from_totals(b) or h
    if h is None or not B.buildable(h):
        return None, None
    if a is None:
        a = B.build(h)
        if a.projected[0] != b.last_year + 1:
            return None, None
        _grow(a, b, got)
        B.compute(a)
    else:
        B.join(a, W.NAME).plan["volumes"] = C.company_volumes(a)
    c = C.build(h, a)
    if fit is not None:
        _share(c, fit)
        c.from_fit = True                            # a slowdown in the answers came with the shares (engine/story.py)
        C.compute(c, a)
    return a, c if c.segments else None


def into(b, got, fit, a=None) -> str:
    """Puts the missing builds on b. What was made: "both", "costs" or "" (nothing)."""
    a_, c_ = make(b, got, fit, a)
    if a_ is None or c_ is None:
        return ""
    made = "costs" if a is not None else "both"
    b.rev_build, b.cost_build, b.auto_builds = a_, c_, made
    if a is None:
        b.segment_why = ("each line of revenue on its own growth, from the income statement (the Segment analysis tab), adding up to: "
                         + b.segment_why)
    return made
