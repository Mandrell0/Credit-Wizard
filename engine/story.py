"""One story for the whole model, made from the questionnaire's answers (Projection Building).

A slowdown you expect in the base case moves more than sales: some costs don't shrink with them, and the company cuts capex and
buybacks. How far each one moves is the middle of the company's own slow years. A direct answer on a line always wins, and nothing
moves when no slowdown was chosen. The same story, in words, opens the Projection Explanations tab.

    revenue(b, qs, ans)            the slowdown on total revenue, when there is no Revenue build of the person's own
    slow_costs(c, a, qs, ans, h)   the slowdown on the person's own Cost build
    into(b, fit, qs, ans)          the slowdown on everything else; leaves b.story
    write(ws, r, b, fit, links)    the story at the top of Projection Explanations"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Optional

from . import questionnaire as Q

SLOW = 0.02                    # sales grew less than this: a slow year
JUMP = 0.25                    # a year that moves more than this is a deal or a start-up year, not the economy
XPO_LOSS = {1: 0.005, 2: 0.01}      # no slow year on record: the first and the worst step of CREDIT's XPO downside
RULE = {"capex": {1: 0.9, 2: 0.75}, "buybacks": {1: 0.5, 2: 0.0}}       # the same, for the cash items: the app's own rule
MOST_LOSS, LEFT = 0.05, 0.5    # points of margin at most; how much is still missing the year after
MOST_DAYS = 0.15
ITEM = "slow"                  # Costs.segments[..].plan key


@dataclass
class Story:
    slow: dict = field(default_factory=dict)              # {year: 1 a mild slowdown | 2 a short dip}
    loss: list = field(default_factory=lambda: [0.0] * 5)         # points of Adj. EBITDA margin lost, by projected year
    capex: list = field(default_factory=lambda: [1.0] * 5)        # × the usual share of revenue
    buybacks: list = field(default_factory=lambda: [1.0] * 5)     # × the usual share of net income
    days: list = field(default_factory=list)              # working capital lines that move
    why: dict = field(default_factory=dict)               # {"loss" | "capex" | "buybacks": where its size comes from}
    said: set = field(default_factory=set)                # what the person answered directly
    lines: list = field(default_factory=list)             # the cost lines they answered


# ------------------------------------------------------------------------------------------------ what they answered

def slowdown(qs: list, ans: dict) -> dict:
    q = next((q for q in qs or [] if q.id == "eco|base|slowdown"), None)
    got = Q.resolve(q, (ans or {}).get(q.id)) if q else None
    return {int(y): int(v) for y, v in got[0].items()} if got else {}


def given(ans: dict, *starts) -> bool:
    """Did the person answer one of these questions themselves (not "Let Credit Wizard decide")?"""
    return any(k.startswith(starts) and (v or {}).get("pick") not in (None, Q.DECIDE) for k, v in (ans or {}).items())


# ------------------------------------------------------------------------------------------------ the company's own slow years

def _pairs(hist: dict) -> list:
    """[(year, growth, points of margin lost)] of its slow years."""
    out = []
    for y in sorted(hist):
        g, m = hist[y]
        if g is None or y - 1 not in hist or not -JUMP <= g <= SLOW:
            continue
        lost = hist[y - 1][1] - m
        if abs(lost) <= JUMP:
            out.append((y, g, lost))
    return out


def _years(ys: list) -> str:
    ys = [str(y) for y in ys]
    return ys[0] if len(ys) == 1 else ", ".join(ys[:-1]) + " and " + ys[-1]


def margin_loss(hist: dict, kind: int) -> tuple:
    """(points of margin a slowdown takes, where that comes from). kind: 1 mild, 2 a short dip (half as deep as its worst)."""
    rows = _pairs(hist or {})
    if not rows:
        return XPO_LOSS[kind], "the 10-Ks show no slow year, so this is the step in CREDIT's XPO downside"
    slow = {x[0] for x in rows}
    gains = [m - hist[y - 1][1] for y, (g, m) in hist.items() if y not in slow and y - 1 in hist and g is not None and abs(g) <= JUMP
             and abs(m - hist[y - 1][1]) <= JUMP]
    usual = statistics.median(gains) if len(gains) >= 3 else 0.0     # a margin that rises every year hides what a slow year costs
    mid = statistics.median(x[2] for x in rows) + usual
    v = max(mid, (max(x[2] for x in rows) + usual) / 2) if kind == 2 else mid
    ys = _years([x[0] for x in rows])
    if v < 0.001:
        return 0.0, f"its margin did no worse in its own slow years ({ys}) than in its other years"
    if v > MOST_LOSS:
        return MOST_LOSS, f"it lost more than that in its own slow years ({ys}); held at {MOST_LOSS * 100:.0f} points for a slowdown"
    return round(v, 5), (f"half of what its worst slow year cost, from {ys}" if kind == 2 and v > mid else f"how much worse its margin did in its own slow years, {ys}, "
                         "than in its other years")


def cut(hist: dict, cash: dict, what: str, kind: int) -> tuple:
    """(× its usual level, where that comes from) for capex or buybacks in a slowdown."""
    n, got = 0 if what == "capex" else 1, []
    for y, _, _ in _pairs(hist or {}):
        now, was = (cash.get(k, (0.0, 0.0))[n] for k in (y, y - 1))
        if was > 0 and now >= 0 and (now or what == "buybacks"):
            got.append((y, now / was))
    if not got:
        return RULE[what][kind], "Credit Wizard's own rule: no slow year on record to copy"
    v = statistics.median(x for _, x in got)
    if kind == 2:
        v = (v + min(x for _, x in got)) / 2
    low = 0.5 if what == "capex" else 0.0
    v = round(min(1.0, max(low, v)), 3)
    return (1.0 if v > 0.98 else v), "from its own slow years: " + _years([y for y, _ in got])


def _by_year(slow: dict, ys: list, size: dict) -> list:
    """Points of margin lost by year: all of it in the slow year, half still missing the year after, then none."""
    out = [size.get(slow.get(y), 0.0) for y in ys]
    return [max(v, out[n - 1] * LEFT if n and ys[n - 1] in slow else 0.0) for n, v in enumerate(out)]


# ------------------------------------------------------------------------------------------------ onto the numbers

def revenue(b, qs: list, ans: dict) -> None:
    """Total revenue in a slowdown year: flat, or (a dip) half as deep as its worst year. An answer on total revenue wins."""
    slow = slowdown(qs, ans)
    if not slow or b.rev_build is not None or len(b.segments or []) != 1 or given(ans, "model|base|rev_total"):
        return
    name, vals, g = b.segments[0]
    falls = [x[0] for x in (getattr(b, "own_history", None) or {}).values() if x[0] is not None and -JUMP <= x[0] < 0]
    g = list(g)
    for n in range(len(g)):
        kind = slow.get(b.last_year + 1 + n)
        if kind:
            g[n] = min(g[n], 0.0 if kind == 1 or not falls else round(min(falls) / 2, 5))
    b.segments[0] = (name, vals, g)
    b.segment_why = (b.segment_why or "").rstrip(".") + f". Your slowdown in {_years(sorted(slow))} holds revenue back that year"


def slow_costs(c, a, qs: list, ans: dict, hist: dict = None) -> bool:
    """The slowdown on the person's own Cost build, as its fixed-cost line (the one the downside uses). Costs they answered
    themselves carry none of it. hist: {year: (growth, margin)}; None: the build's own years."""
    from . import cost_build as C, segment_build as B
    slow = {y: k for y, k in slowdown(qs, ans).items() if y in c.projected}
    if not slow:
        return False
    if not hist:
        eb, rev = c.total("Adjusted EBITDA"), a.total
        hist = {y: (rev[y] / rev[y - 1] - 1 if rev.get(y - 1) else None, eb[y] / rev[y]) for y in c.actual if rev.get(y) and y in eb}
    size = {k: margin_loss(hist, k) for k in set(slow.values())}
    points = _by_year(slow, list(c.projected), {k: v[0] for k, v in size.items()})
    why = size[max(slow.values())][1]
    if not any(points):
        return False
    done = False
    for s in c.segments:
        if not s.plan.get("has_rev") or s.plan.get("delev"):
            continue
        mine = {i.key.rsplit("|", 1)[0] if i.key.count("|") > 2 else i.key for i in s.inputs if i.why.startswith("Projection building: ")}
        last = {ln.item: abs(ln.values.get(c.actual[-1]) or 0.0) for ln, _ in s.lines}
        total = sum(last.values())
        free = sum(v for it, v in last.items() if f"cost|{s.name}|{it}" not in mine) / total if total else 1.0
        if free <= 0:
            continue
        k = f"cost|{s.name}|deleverage"
        inp = B.Input(k, s.name, f"{C.DELEVERAGE_ITEM}, % of revenue", "", B.LEVEL, {},
                      {y: round(p * free, 6) for y, p in zip(c.projected, points)}, "", pct=True)
        for y, p in zip(c.projected, points):
            inp.reasons[y] = (f"Your slowdown: costs that do not shrink with sales ({why})." if y in slow else
                              "Half of the slowdown's lost margin is still missing." if p else "None outside the slowdown.")
        inp.why = f"Your slowdown in {_years(sorted(slow))}: costs that do not shrink with sales ({why})."
        s.inputs.append(inp)
        s.plan["delev"], s.plan[ITEM] = k, True
        done = True
    return done


def _path(i, moves: list) -> None:
    from .model_fit import _at
    i.path = [round(_at(i, n) + m, 6) for n, m in enumerate(moves)]


def _days(fit, st: Story, ys: list, hist: dict) -> None:
    """Receivables, inventory and payables days move in a slowdown as they did in the company's own slow years."""
    from . import model_fit as F
    rev, yr, slow_then = F._rev(fit), F._yr(fit), {y for y, _, _ in _pairs(hist)}
    costs = {c: sum(abs(F._cost(fit, i, c) or 0.0) for i in fit.is_items if i.kind == "cogs") for c in fit.cols}
    for i in fit.bs_items:
        if i.way not in ("days_sales", "days_inventory", "days_payable") or getattr(i, "answered", False):
            continue
        base = rev if i.way == "days_sales" else costs
        d = {yr[c]: i.hist[c] / base[c] for c in fit.cols if i.hist.get(c) and base.get(c)}
        got = [d[y] / d[y - 1] - 1 for y in sorted(slow_then) if y in d and y - 1 in d and d[y - 1]]
        if not got:
            continue
        m = min(MOST_DAYS, max(-MOST_DAYS, statistics.median(got)))
        if abs(m) < 0.01:
            continue
        _path(i, [F._at(i, n) * m if y in st.slow else 0.0 for n, y in enumerate(ys)])
        i.why = f"{(i.why or '').rstrip('.')}. In your slowdown its days move {m:+.0%}, as in its own slow years"
        st.days.append((i.name, m))


def into(b, fit, qs: list = None, ans: dict = None, first=None) -> Story:
    """The story onto the export (after the answers themselves). fit: the fitted model, or None for the template's.
    first: the model the app's own builds were made from; the costs answered there are inside the builds now."""
    if first is not None and fit is not None:
        mine = {i.key for i in first.is_items if getattr(i, "answered", False)}
        for i in fit.is_items:
            i.answered = getattr(i, "answered", False) or i.key in mine
    qs, ans = qs or [], ans or {}
    ys = [b.last_year + n for n in range(1, 6)]
    st = Story(slow={y: k for y, k in slowdown(qs, ans).items() if y in ys})
    hist, cash = getattr(b, "own_history", None) or {}, getattr(b, "own_cash", None) or {}
    A = b.assumptions
    shares = [i for i in (fit.is_items if fit is not None else []) if i.kind in ("cogs", "cost") and i.way == "pct_revenue"]
    st.lines = [i.name for i in shares if getattr(i, "answered", False)]
    st.said = {k for k in ("capex", "buybacks") if k in A and getattr(A[k], "answered", False)}
    for k, starts in (("revenue", ("rev|base|", "model|base|rev_total")), ("costs", ("cost|base|",)), ("slowdown", ("eco|base|slowdown",))):
        if given(ans, *starts):
            st.said.add(k)
    if st.lines:
        st.said.add("costs")
    b.story = st
    if not st.slow:
        return st
    size = {k: margin_loss(hist, k) for k in set(st.slow.values())}
    st.why["loss"] = size[max(st.slow.values())][1]
    points = _by_year(st.slow, ys, {k: v[0] for k, v in size.items()})
    own = b.cost_build if b.cost_build is not None and not getattr(b, "auto_builds", "") else None
    if own is not None:                                  # the person's own Cost build has it already (slow_costs)
        rev = b.rev_build.total
        lost = [sum(s.costs.get("Fixed-cost deleverage", {}).get(y, 0.0) for s in own.segments) / rev[y] if rev.get(y) else 0.0 for y in ys]
        st.loss = [round(x, 5) for x in lost]
        st.why["loss"] = next((i.why.split("(", 1)[-1].rstrip(").") for s in own.segments for i in s.inputs
                               if s.plan.get(ITEM) and i.key == s.plan["delev"]),
                              st.why["loss"] if not any(points) else "your Cost Build has no slowdown cost of its own")
    elif fit is None:                                    # the template's model: the builds the app made hold the costs
        if getattr(b.cost_build, "from_fit", False):
            st.loss = points
        elif b.cost_build is not None and slow_costs(b.cost_build, b.rev_build, qs, ans, hist):
            from . import cost_build as C
            C.compute(b.cost_build, b.rev_build)
            st.loss = points
    else:
        if fit.fleet_debt:                               # its fleet's cost is an amount: a fall in revenue takes the margin itself
            points = [0.0 if st.slow.get(y) == 2 else p for y, p in zip(ys, points)]
        total = sum(i.value for i in shares) or 1.0
        free = [i for i in shares if not getattr(i, "answered", False)]
        st.loss = [round(p * sum(i.value for i in free) / total, 5) for p in points]
        for i in free:
            if i.key not in fit.cost_map and any(points):
                _path(i, [p * i.value / total for p in points])
                i.why = f"{(i.why or '').rstrip('.')}. Your slowdown adds costs that do not shrink with sales ({st.why['loss']})"
    for key in ("capex", "buybacks"):
        if key in st.said or key not in A or not any(A[key].values or []) or key == "capex" and fit is not None and fit.net_capex:
            continue                                     # (a fleet's purchases follow its sales already)
        k = {n: cut(hist, cash, key, n) for n in set(st.slow.values())}
        setattr(st, key, [k[st.slow[y]][0] if y in st.slow else 1.0 for y in ys])
        st.why[key] = k[max(st.slow.values())][1]
    if fit is not None:
        _days(fit, st, ys, hist)
    return st


def times(b, key: str, n: int) -> float:
    """What a slowdown leaves of capex or buybacks in projected year n (1.0: nothing changes)."""
    st = getattr(b, "story", None)
    return getattr(st, key)[min(n, 4)] if st else 1.0


def note(b, key: str) -> str:
    """The sentence the line's own explanation gets, or ""."""
    st = getattr(b, "story", None)
    if not st or all(x == 1.0 for x in getattr(st, key)):
        return ""
    ys = [b.last_year + 1 + n for n, x in enumerate(getattr(st, key)) if x != 1.0]
    return f". Your slowdown: {min(getattr(st, key)):.0%} of that in {_years(ys)} ({st.why[key]})"


def after(b, growth, costs: dict, capex: tuple = None, buybacks: tuple = None, days: list = ()) -> dict:
    """What the years added after the fifth take back when the slowdown reaches the fifth (model_stretch.stretch's `back`).
    growth: the growth rows; costs: {row: its share of all costs}; capex, buybacks: (row, the fifth year's value);
    days: [(row, the fifth year's value, its move)]."""
    from .model_build import LONG_RUN_GROWTH
    st, out = b.story, {}
    if not st or not st.slow:
        return out
    last = b.last_year + 5
    g = _growth(b)
    if last in st.slow and "revenue" not in st.said and len(g) == 5:
        for row in growth:
            out[row] = ("M", LONG_RUN_GROWTH - g[4])
    if st.loss[4]:
        half = [st.loss[4] * (1 - LEFT), st.loss[4] * LEFT] if last in st.slow else [st.loss[4]]
        for row, w in costs.items():
            out[row] = ("M", *(-x * w for x in half))
    for key, at in (("capex", capex), ("buybacks", buybacks)):
        k = getattr(st, key)[4]
        if at and k < 1.0:
            out[at[0]] = ("M", at[1] / k - at[1] if k else at[2] - at[1])
    if last in st.slow:
        for row, v, m in days:
            out[row] = ("M", v / (1 + m) - v)
    return out


# ------------------------------------------------------------------------------------------------ in words

PICK = "Credit Wizard's pick"


def _growth(b) -> list:
    from .model_fit import _base_growth
    return _base_growth(b)[:5]


def _moves(g: list, first: int) -> str:
    def one(x):
        return "is flat" if abs(x) < 0.0005 else f"grows {x:.1%}" if x > 0 else f"falls {-x:.1%}"
    return ", ".join(f"{one(x)} in {first + n}" for n, x in enumerate(g))


def sentences(b) -> list:
    st, first = b.story, b.last_year + 1
    who = "your answers" if "revenue" in st.said else PICK + ", from its own history, last twelve months and guidance"
    out = []
    g = _growth(b)
    if g:
        out.append(f"Revenue {_moves(g, first)} ({who}).")
    if st.slow:
        kinds = [f"a {'mild slowdown' if k == 1 else 'short dip'} in {y}" for y, k in sorted(st.slow.items())]
        out.append(f"You expect {' and '.join(kinds)}. The rest of the model reacts to it.")
        if any(st.loss):
            worst = max(range(5), key=lambda n: st.loss[n])
            out.append(f"Some costs do not shrink with sales, so the Adj. EBITDA margin loses {st.loss[worst] * 100:.1f} points in "
                       f"{first + worst} and wins them back over the next two years ({st.why['loss']}).")
        else:
            out.append("The margin is not cut: " + ("your own answers set the costs." if st.lines or "costs" in st.said else st.why["loss"] + "."))
        for key, name, of in (("capex", "capex", "share of revenue"), ("buybacks", "buybacks", "share of net income")):
            x = min(getattr(st, key))
            if key in st.said:
                out.append(f"{name.capitalize()} follow{'s' if key == 'capex' else ''} your own answer, not the slowdown.")
            elif key in st.why and x == 1.0:
                out.append(f"{name.capitalize()} keep{'s' if key == 'capex' else ''} the usual {of}, as in its own slow years "
                           f"({st.why[key].split(': ')[-1]}).")
            elif x < 1.0:
                out.append((f"The company stops {name} that year" if x < 0.005 else f"The company cuts {name} to {x:.0%} of its usual {of}") +
                           f" ({st.why[key]}).")
        for name, m in st.days[:3]:
            out.append(f"{name}: its days {'rise' if m > 0 else 'fall'} {abs(m):.0%} that year, as in its own slow years.")
    else:
        out.append("You expect no slowdown before the bond matures." if "slowdown" in st.said else
                   f"No slowdown ({PICK}: the questionnaire asks whether you expect one).")
    if "costs" in st.said:
        out.append("Costs you set: " + (", ".join(st.lines[:5]) + (" and others" if len(st.lines) > 5 else "") if st.lines else
                                        "see the Cost Build") + ". Your answers win over the story.")
    out.append("Everything you did not answer is Credit Wizard's pick, from the company's 10-Ks, last twelve months and guidance.")
    return out


def reasons(b, fit) -> list:
    """Why each projected year's margin is what it is."""
    from . import model_build as MB
    st, out = b.story, []
    own = b.cost_build is not None and not getattr(b, "auto_builds", "")
    usual = "Each cost moves as in your Cost Build." if own else "Costs you set, and the rest at their usual share of revenue." if st.lines else \
        "Costs at their usual share of revenue."
    for n in range(5):
        y = b.last_year + 1 + n
        if y in st.slow:
            t = f"Your slowdown: costs that do not shrink with sales take {st.loss[n] * 100:.1f} points." if st.loss[n] else \
                "Your slowdown: sales stall, the margin holds."
        elif st.loss[n]:
            t = f"Recovery: {st.loss[n] * 100:.1f} points of the slowdown's loss are still missing."
        elif not own and fit is not None and n < 3 and MB.quarters_out(b) >= 2:
            t = "Starts near the last twelve months." if n == 0 else "Moves from the last twelve months toward its usual level."
            t += " Costs you set are as you set them." if st.lines else ""
        else:
            t = usual
        out.append(t)
    return out


def box(ws, first: str, last: str, top: int, bottom: int, text: str, wide: int, center: bool = False) -> None:
    """Text in one merged, wrapped box, tall enough to show all of it. wide: how many letters fit across it."""
    from openpyxl.styles import Alignment, Border, Side
    lines = sum(-(-len(t) // wide) or 1 for t in text.split("\n"))
    ws[f"{first}{top}"] = text
    if first != last or top != bottom:
        ws.merge_cells(f"{first}{top}:{last}{bottom}")
    ws[f"{first}{top}"].alignment = Alignment(wrap_text=True, horizontal="center" if center else "left", vertical="center")
    tall = max(15.0, 15.5 * (lines + (1 if center else 0)) / (bottom - top + 1))
    for r in range(top, bottom + 1):
        ws.row_dimensions[r].height = tall
    if center:
        thin = Side(style="thin")
        cells = ws[f"{first}{top}:{last}{bottom}"]
        for a, row in enumerate(cells):
            for z, c in enumerate(row):
                c.border = Border(top=thin if a == 0 else None, bottom=thin if a == len(cells) - 1 else None,
                                  left=thin if z == 0 else None, right=thin if z == len(row) - 1 else None)


def write(ws, r: int, b, fit, sheet: str, cols: list, rows: tuple) -> int:
    """The story from row r down, in one large box, then the year table. cols: the model's projected columns; rows: (year, growth, Adj.
    EBITDA, revenue) rows on `sheet`. Returns the next free row."""
    from openpyxl.styles import Alignment, Font
    q, bold = f"'{sheet}'!", Font(bold=True)
    fy, g, e, v = rows
    for c in "EFGH":                                 # room for the words, and for the numbers below
        ws.column_dimensions[c].width = max(ws.column_dimensions[c].width or 0, 14.0)
    for rng in list(ws.merged_cells.ranges):         # the template's own merged cells would cut into the box
        if rng.min_row <= r + 19 and rng.max_row >= r:
            ws.unmerge_cells(str(rng))
    ws[f"B{r}"], ws[f"B{r}"].font = "THE STORY BEHIND THE PROJECTIONS", Font(bold=True, underline="single")
    box(ws, "B", "H", r + 1, r + 10, "\n".join(sentences(b)), 120, center=True)
    ws.row_dimensions[r + 11].height = None
    r += 12
    for c, t in zip("BCDE", ("Year", "Revenue growth", "Adj. EBITDA margin", "Why the margin is there")):
        ws[f"{c}{r}"], ws[f"{c}{r}"].font = t, bold
        ws[f"{c}{r}"].alignment = Alignment(horizontal="right" if c in "CD" else "left", wrap_text=c in "CD", vertical="bottom")
    ws.row_dimensions[r].height = 31                 # two lines: "Adj. EBITDA margin" over a narrow column
    for c, why in zip(cols, reasons(b, fit)):
        r += 1
        ws[f"B{r}"] = f"={q}{c}{fy}"
        ws[f"B{r}"].alignment = Alignment(horizontal="left")
        ws[f"C{r}"], ws[f"C{r}"].number_format = f"={q}{c}{g}", "0.0%"
        ws[f"D{r}"], ws[f"D{r}"].number_format = f"=IFERROR({q}{c}{e}/{q}{c}{v},0)", "0.0%"
        box(ws, "E", "H", r, r, why, 54)
    return r + 2
