"""The Revenue and Cost Builds for a model that has none yet, so that every exported model carries both.

They are made from the company's own income statement (whole_company.history: each line of revenue, each running cost) and start
from the model's own projections: the same total revenue growth, the same cost shares. Builds by segment, made from the 10-Ks in
the first tab, always come first."""
from __future__ import annotations

import math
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
    """The lines of revenue grow so that their total grows as the model's revenue does. In a year already under way each line takes
    its own reported quarters, and the rest is projected."""
    target = b.segments[0][2] if len(b.segments) == 1 else None
    if not target:
        return
    last, ltm = a.actual[-1], getattr(got, "ltm", None) or {}
    lines = [(s, i) for s in a.segments for i in s.inputs if i.mode == B.GROWTH]
    prev = {i.key: (i.history.get(last) or 0.0) for _, i in lines}
    out = MB.quarters_out(b)
    for n, y in enumerate(a.projected[:5]):
        own = {}
        for _, i in lines:
            own[i.key] = i.values.get(y, 0.0)
            now = ltm.get((T.IS, i.name.split("Revenue: ", 1)[-1].split(":  ")[0]))
            if n == 0 and out and now and prev[i.key] > 0 and abs(now / prev[i.key] - 1) <= 0.5:
                own[i.key] = MB.first_year(now / prev[i.key] - 1, own[i.key], out)
        total = sum(prev.values())
        if total <= 0:
            return
        gap = target[n] - sum(prev[k] * g for k, g in own.items()) / total
        for _, i in lines:
            g = own[i.key] + gap
            i.values[y] = round(g, 6)
            i.reasons[y] = (f"{b.last_year + 1}: the {out} quarter{'s' if out > 1 else ''} reported, and the rest projected." if n == 0 and out else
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


# ------------------------------------------------------------------------------------------------ the build tabs start from the same numbers

def app_model(facts, ticker: str, got, stack=None, extra=None, sofr=None, outlook=None) -> Optional[tuple]:
    """(Revenue Build, Cost Build) of the model as the export makes it before anyone changes anything, or None."""
    import copy
    from . import model_fit as F
    b = MB.gather(facts, ticker, sofr=sofr, outlook=outlook)
    before, fit = copy.deepcopy(b), None
    if got is not None and got.statements.of(T.IS) and got.statements.of(T.BS):
        fit = F.build(b, got, T.layout(got.statements, None), None, None, stack=stack, extra=extra)
        fit = fit if all(ok for ok, _ in fit.checks) else None
    a, c = make(before, got, fit)
    return (a, c) if a is not None and c is not None else None


def _same(a, app) -> bool:
    """The same company and the same last year: the app's model can stand behind this build."""
    last = a.actual[-1]
    if app is None or app[0].actual[-1] != last or a.projected != app[0].projected:
        return False
    k = MB._units(a.units) / MB._units(app[0].units)
    x, y = (a.total.get(last) or 0.0) * k, app[0].total.get(last) or 0.0
    return y > 0 and abs(x / y - 1) <= 0.01


def follow_revenue(a, app, guides: list = None) -> bool:
    """A whole-company Revenue Build (in place) grows as the export's own model does: the first year on the last twelve months. The
    price stays; the volume takes the difference. Management's revenue guidance, when read, comes first."""
    if not _same(a, app) or any(str(g.metric).startswith("revenue") for g in guides or []):
        return False
    theirs, ys = app[0], a.projected
    why = "Follows the export's own growth (the quarters reported, and the rest projected): the price is as it was, the volume takes the rest."
    inputs = [i for s in a.segments for i in s.inputs if i.mode == B.GROWTH]
    price = [i for i in inputs if (i.slot != "busy" if i.slot else B.PRICE_WORDS.search(i.name) or "price" in i.name.lower())]
    moving = [i for i in inputs if i not in price]
    if not moving:
        return False
    own = {}                                             # line of revenue -> its growth in the app's model
    for s in theirs.segments:
        for i in s.inputs:
            own[S._key(i.name.split("Revenue: ", 1)[-1])] = i.values

    def line(i):
        return S._key(i.name.rsplit(":", 1)[0]) if ":" in i.name else S._key(i.segment) if i.slot else ""
    for i in moving:
        g = own.get(line(i))
        ps = [x for x in price if line(x) == line(i)]
        if g and line(i):
            for y in ys:
                i.values[y] = (1 + g[y]) / math.prod(1 + p.values[y] for p in ps) - 1
    B.compute(a)
    for y in ys:                                         # and the total: whatever the lines' names didn't settle
        for _ in range(12):
            want, have = theirs.total[y] / theirs.total[y - 1], a.total[y] / a.total[y - 1]
            if abs(want / have - 1) < 1e-7:
                break
            for i in moving:
                i.values[y] = (1 + i.values[y]) * want / have - 1
            B.compute(a)
    for i in moving:
        i.values = {y: round(v, 6) for y, v in i.values.items()}
        i.reasons = {y: why for y in i.values}
        i.why = why
    B.compute(a)
    return True


def cost_moves(a, c, app) -> dict:
    """{input key: {year: change}} that brings a whole-company Cost Build (on Revenue Build a) to the export's own costs. Changes, so
    that they also fit a build with the person's answers in it."""
    if not _same(a, app):
        return {}
    k, out = MB._units(app[1].units) / MB._units(c.units), {}
    want = {S._key(it.removesuffix(PLAIN)): v for s in app[1].segments for it, v in s.costs.items()}
    for s in c.segments:
        by = {i.key: i for i in s.inputs}
        for ln, method in s.lines:
            aim, have = want.get(S._key(ln.item.removesuffix(PLAIN))), s.costs.get(ln.item)
            key = f"cost|{s.name}|{ln.item}"
            i = next((by[key + x] for x in ("|share", "|unit", "|infl", "|wage", "") if key + x in by), None)
            if not aim or not have or i is None or method == "ended":
                continue
            before, moves = 1.0, {}
            for y in c.projected:
                if not have.get(y) or aim.get(y) is None or aim[y] / have[y] <= 0:
                    moves = {}
                    break
                r = aim[y] * k / have[y]
                if i.key.endswith("|share"):
                    moves[y] = i.values[y] * (r - 1)
                elif i.key == key:
                    moves[y] = have[y] * (r - 1)
                else:                                    # a yearly rate: each year's own step
                    moves[y] = (1 + i.values[y]) * (r / before - 1)
                before = r
            if moves:
                out[i.key] = moves
    return out


def move_costs(c, moves: dict) -> None:
    for s in c.segments:
        for i in s.inputs:
            for y, d in moves.get(i.key, {}).items():
                i.values[y] = round(i.values[y] + d, 6)
                i.reasons[y] = "Set so the cost follows the last twelve months and the export's own share of revenue."
            if i.key in moves:
                i.why = "Follows the last twelve months, then its usual share of revenue, as the export does."
