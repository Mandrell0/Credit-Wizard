"""Milestone 12: Projection building, a questionnaire behind every projected number.

Every input the app projects (each segment's volume, price, weight per shipment, working days and surcharge share in
the Revenue build; each cost line, wage inflation, productivity and labor flex in the Cost build; capex, D&A, tax,
dividends, buybacks, working-capital days, cash, debt and every fitted line in the Full model export) gets at least
one Base-case question, and the ones a downturn moves get Downside questions too. Questions about the economy shape
the downturn (start, length, depth, recovery) and recent events (deals, sales, restructurings) get their own.

Each question offers management's guidance when the documents give it, ranges around guidance and history, the
history itself, "Let Credit Wizard decide" (the app's own rule: what the build tabs show with no answers) and "Other",
where the user writes their view in their own words (engine/stance.py turns it into numbers).

    questions(a, c, guides, down_a, down_c, b, fit, events) -> [Question]
    resolve(q, answer) -> (values, why) | None                  None = the app's own rule
    apply_revenue(a, qs, answers)                               Base answers onto the Revenue build
    downside_revenue(down, base, qs, answers)                   Downside answers (and the downturn's shape)
    apply_costs(c, qs, answers) / downside_costs(down_c, base_c, down_a, qs, answers)
    apply_model(b, qs, answers) / apply_fitted(fit, qs, answers)  the Full model export

Answers are plain dicts, so they save as JSON: {question id: {"pick": option id, "text": ..., "values": {year: v},
"why": ...}}. Hand edits in the build tabs still win over answers (the app applies them after).
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, field
from typing import Optional

from . import segment_build as B

BASE, DOWN = "base", "downside"
DECIDE, OTHER = "decide", "other"
DECIDE_LABEL = "Let Credit Wizard decide"

# kinds of answer: what the numbers mean
GROWTH = "growth"        # a yearly growth rate, decimal
SHARE = "share"          # a level that is a share or rate, decimal (e.g. 18% of revenue, a 24% tax rate)
DAYS = "days"            # days (working days, DSO)
MONEY = "money"          # an amount in the build's units
SCALE = "scale"          # a multiplier (how deep a downturn is, relative to the app's default)
YEAR = "year"            # a calendar year
COUNT = "count"          # a number of years
CHOICE = "choice"        # a pick with no number of its own

ECONOMY = "The economy"
CASH = "Cash, balance sheet and capital"
EVENTS = "Recent events"

# the downturn's yearly weights by length (1 = the trough): CREDIT's XPO model is 75% / 125% / 40% of the worst year
WEIGHTS = {1: (1.0,), 2: (0.6, 1.0), 3: (0.6, 1.0, 0.32), 4: (0.6, 1.0, 0.6, 0.32), 5: (0.4, 0.8, 1.0, 0.6, 0.32)}
XPO_STEPS = (0.75, 1.25, 0.4)                 # segment_build.RECESSION
XPO_PRICE = (0.5, 0.25, 0.5)                  # segment_build.PRICE_RECESSION
DEPTHS = (("mild", "Mild: about half as deep as CREDIT's XPO downside", 0.5),
          ("xpo", "Like CREDIT's XPO downside: 75% of the worst year in the 10-Ks, 125% at the trough, 40%", 1.0),
          ("harsh", "Harsher: one and a half times that", 1.5),
          ("severe", "Severe, 2008-like: twice that", 2.0))


@dataclass
class Option:
    id: str
    label: str
    values: dict                       # {projected year: value} in the question's kind; {} for a pure choice
    why: str                           # the reason that goes on Projection Explanations
    source: str = ""                   # page and quote, for guidance


@dataclass
class Question:
    id: str
    case: str                          # BASE or DOWN
    section: str
    text: str
    research: str                      # where to look before answering
    kind: str
    years: list                        # the projected years the answer covers
    options: list                      # [Option]; the first is always "Let Credit Wizard decide"
    history: dict = field(default_factory=dict)   # {year: value} shown next to the question, in its kind
    targets: list = field(default_factory=list)   # [(where, key)]: "rev", "cost", "model", "fit", "economy", "event"
    band: tuple = (None, None)         # a realistic range for "Other" (low, high), in its kind
    refs: dict = field(default_factory=dict)      # reference numbers "Other" can be relative to: {name: value}
    unit: str = ""                     # for money: the build's units ("millions of US dollars")
    note: str = ""                     # one line under the question (e.g. what it can't do)
    one_value: bool = False            # the model holds this one number in every year

    def option(self, oid: str) -> Optional[Option]:
        return next((o for o in self.options if o.id == oid), None)

    @property
    def decide(self) -> Option:
        return self.options[0]


# ------------------------------------------------------------------------------------------------ formatting

def pct(v: Optional[float], d: int = 1) -> str:
    if v is None:
        return "n/a"
    t = f"{v * 100:.{d}f}"
    if t in ("-0.0", "-0"):
        t = t[1:]
    return t + "%"


def show(kind: str, v, unit: str = "") -> str:
    """One number as the question shows it."""
    if v is None:
        return "n/a"
    if kind in (GROWTH, SHARE):
        return pct(v, 2 if abs(v) < 0.1 and round(v * 1000) != v * 1000 else 1)
    if kind == DAYS:
        return f"{v:,.1f} days"
    if kind == SCALE:
        return f"{v:.2f}×"
    if kind == YEAR:
        return str(int(v))
    if kind == COUNT:
        return f"{int(v)} year{'s' if int(v) != 1 else ''}"
    if kind == MONEY:
        return f"{v:,.0f}" + (f" ({short_unit(unit)})" if unit else "")
    return f"{v:,.2f}"


def _unit_dollars(unit: str) -> float:
    u = (unit or "").lower()
    return 1e9 if "billion" in u else 1e6 if "million" in u else 1e3 if "thousand" in u else 1.0


def short_unit(unit: str) -> str:
    u = (unit or "").lower()
    return "$mm" if "million" in u else "$bn" if "billion" in u else "$000s" if "thousand" in u else unit


def show_values(q: Question, values: dict) -> str:
    """'5.6% in 2026-2027, then -0.5%' or one number when every year is the same."""
    if not values:
        return ""
    ys = [y for y in q.years if y in values] or sorted(values)
    groups = []
    for y in ys:
        v = values[y]
        if groups and abs(groups[-1][1] - v) < 1e-9:
            groups[-1][0].append(y)
        else:
            groups.append(([y], v))
    if len(groups) == 1:
        return show(q.kind, groups[0][1], q.unit) + (" a year" if q.kind == GROWTH and len(ys) > 1 else "")
    parts = []
    for yy, v in groups:
        span = str(yy[0]) if len(yy) == 1 else f"{yy[0]}-{yy[-1]}"
        parts.append(f"{show(q.kind, v, q.unit)} in {span}")
    return ", ".join(parts)


def _flat(years: list, v: float) -> dict:
    return {y: v for y in years}


def _r(v: float) -> float:
    return round(v, 6)


def _dedupe(options: list) -> list:
    """Drop options that give the same numbers as one before them (the first label wins)."""
    seen, out = [], []
    for o in options:
        sig = tuple(round(v, 5) if isinstance(v, (int, float)) else repr(v)
                    for v in (o.values[y] for y in sorted(o.values))) if o.values else (o.id,)
        if o.id != DECIDE and not o.id.startswith("guide_") and sig in seen and o.values:
            continue
        seen.append(sig)
        out.append(o)
    return out


def _yoy(hist: dict) -> dict:
    ys = sorted(y for y in hist if hist[y] is not None)
    return {b: hist[b] / hist[a] - 1 for a, b in zip(ys, ys[1:]) if hist[a] and hist[a] > 0 and hist[b] > 0
            and b - a == 1}


def _cagr(hist: dict, n: Optional[int] = None) -> Optional[float]:
    ys = sorted(y for y in hist if hist[y] and hist[y] > 0)
    if n:
        ys = [y for y in ys if y >= ys[-1] - n] if ys else ys
    if len(ys) < 2:
        return None
    return (hist[ys[-1]] / hist[ys[0]]) ** (1 / (ys[-1] - ys[0])) - 1


def _median(xs: list) -> Optional[float]:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def _src(g) -> str:
    if not getattr(g, "sources", None):
        return ""
    s = g.sources[0]
    return f"{s.get('document', '')}, p.{s.get('page', '?')}: \"{s.get('quote', '')}\""


# ------------------------------------------------------------------------------------------------ where to look

RESEARCH = {
    "volume": "The 10-K's results discussion (MD&A) for why volumes moved; the last two earnings calls for what "
              "management sees now (tonnage, shipments, production, units); the industry's demand series in the "
              "Revenue build tab; peers' calls for the same trend.",
    "price": "Earnings calls and the investor presentation for pricing (contract renewals, yield, realized price); "
             "the 10-K's MD&A for past price moves; inflation and the industry's price series; whether the company "
             "has pricing power against competitors.",
    "mix": "The 10-K's operating statistics table and MD&A (why the average weight, size or mix changed); management's "
           "comments on mix, customer type and new products.",
    "days": "The 10-K's operating statistics (working days, selling days, production days) and the calendar for each "
            "projected year.",
    "surcharge": "The fuel surcharge tables in the 10-K or on the company's website; the EIA's diesel price outlook "
                 "(STEO); how fast surcharges reset.",
    "piece": "The 10-K's segment or geography note and MD&A for what drove this piece; management's comments on the "
             "region or product; its economy (GDP, industrial production) and currency.",
    "wage": "Union contracts and pay-rise announcements in the 10-K and calls; the BLS average hourly earnings for the "
            "industry (Cost build tab's wage check); headcount plans.",
    "productivity": "Management's operating ratio or margin targets (investor presentation), automation and network "
                    "projects named on calls, hours per shipment or unit in past years.",
    "flex": "How the company cut staff in its last downturn (the 10-K and calls from that year); union rules; whether "
            "management says it keeps staff for the recovery.",
    "cost_share": "The 10-K's MD&A for why this cost moved as a share of revenue; management's margin targets; "
                  "contracts (leases, purchased transport), fuel and insurance trends.",
    "cost_flat": "The 10-K note or MD&A that explains this line (pension, gains on sales, corporate costs); whether it "
                 "repeats.",
    "deleverage": "The share of costs that is fixed (terminals, rent, equipment, overhead): the 10-K's cost table and "
                  "how margins fell in the last downturn.",
    "capex": "The capex guidance in the investor presentation and calls (gross and net of sales); the 10-K's liquidity "
             "section; growth projects (new terminals, fleet) versus maintenance.",
    "da": "The 10-K's property note (useful lives) and D&A history against capex.",
    "tax": "Management's tax-rate guidance (calls), the 10-K's tax note (rate reconciliation, credits, foreign mix).",
    "payout": "The dividend policy in the 10-K and calls; the board's recent announcements; covenant limits on "
              "restricted payments.",
    "buybacks": "The remaining buyback authorization (10-K, 10-Q equity note, press releases); management's capital "
                "allocation priorities on calls; leverage targets; restricted payment covenants.",
    "wc": "The 10-K's receivables, inventory and payables history; customer and supplier terms; management's comments "
          "on working capital and cash conversion.",
    "cash": "The 10-K's liquidity section: how much cash management keeps; the revolver's size and terms.",
    "debt": "The 10-K's debt note (maturities, coupons, floating vs fixed), management's leverage target, new debt in "
            "recent 8-Ks, and where the company's bonds trade today.",
    "line": "The 10-K note behind this line and its history; whether it grows with the business or stays put.",
    "economy": "The Fed's projections (FRED), economists' recession odds, the industry's leading indicators (freight "
               "volumes, PMIs, housing starts, oil prices) and what management says about demand.",
    "event": "The 8-K and press release for the deal, the earnings call where management discussed it, and the "
             "investor presentation (expected revenue, margins, savings, timing, use of money).",
}


# ------------------------------------------------------------------------------------------------ the economy

def economy_questions(projected: list) -> list:
    """The downturn's shape (Downside) and whether the base case has a slowdown."""
    ys = list(projected)
    later = ys[1:] or ys
    qs = []
    slow = [Option(DECIDE, f"{DECIDE_LABEL}: no slowdown in the base case", {}, "No slowdown in the base case: the "
                   "Base case follows guidance and history.")]
    slow.append(Option("none", "No slowdown before the bond matures", {}, "No slowdown expected in the base case."))
    for y in ys:
        slow.append(Option(f"mild_{y}", f"A mild slowdown in {y}: volumes flat that year, prices rise half as fast",
                           {y: 1.0}, f"A mild slowdown in {y} in the base case: volumes flat, price growth halved."))
    for y in later:
        slow.append(Option(f"dip_{y}", f"A short dip in {y}: volumes fall about half as much as their worst year",
                           {y: 2.0}, f"A short dip in {y} in the base case: volumes fall half as much as in their "
                                     "worst year in the 10-Ks, prices rise half as fast."))
    qs.append(Question("eco|base|slowdown", BASE, ECONOMY,
                       f"Do you expect a slowdown in the economy or the industry in the base case ({ys[0]}-{ys[-1]})?",
                       RESEARCH["economy"], CHOICE, ys, slow, targets=[("economy", "slowdown")]))
    start = [Option(DECIDE, f"{DECIDE_LABEL}: {later[0]}, as in CREDIT's XPO downside", {ys[0]: later[0]},
                    f"The downturn starts in {later[0]}, as in CREDIT's XPO model (the first year as in the base "
                    "case).")]
    for y in ys:
        start.append(Option(f"y{y}", f"{y}" + (" (right away)" if y == ys[0] else ""), {ys[0]: y},
                            f"The downturn starts in {y}."))
    qs.append(Question("eco|down|start", DOWN, ECONOMY, "In the downside case, which year does the downturn start?",
                       RESEARCH["economy"], YEAR, ys, start, targets=[("economy", "start")], band=(ys[0], ys[-1])))
    length = [Option(DECIDE, f"{DECIDE_LABEL}: 3 years, as in CREDIT's XPO downside", {ys[0]: 3},
                     "Three years of downturn, as in CREDIT's XPO model.")]
    for n, words in ((1, "1 year (a short, sharp drop like 2020)"), (2, "2 years (like 2008-09)"),
                     (3, "3 years (a long freight or industrial recession)"), (4, "4 years (a long slump)")):
        length.append(Option(f"n{n}", words, {ys[0]: n}, f"The downturn lasts {n} year{'s' if n > 1 else ''}."))
    qs.append(Question("eco|down|length", DOWN, ECONOMY, "How long does the downturn last?", RESEARCH["economy"],
                       COUNT, ys, length, targets=[("economy", "length")], band=(1, len(ys))))
    depth = [Option(DECIDE, f"{DECIDE_LABEL}: like CREDIT's XPO downside", {ys[0]: 1.0},
                    "As deep as CREDIT's XPO downside: 75% of each line's worst year in the 10-Ks, 125% at the trough, "
                    "then 40%.")]
    for oid, words, k in DEPTHS:
        depth.append(Option(oid, words, {ys[0]: k}, words + "."))
    qs.append(Question("eco|down|depth", DOWN, ECONOMY,
                       "How bad is the downturn? (Each line's own answers below can still set its own fall.)",
                       RESEARCH["economy"], SCALE, ys, depth, targets=[("economy", "depth")], band=(0.25, 3.0),
                       refs={"xpo": 1.0}))
    rec = [Option(DECIDE, f"{DECIDE_LABEL}: back to base-case growth (revenue stays below the base case)", {},
                  "After the downturn, growth goes back to the base case's rates, so the level stays below it.")]
    rec += [Option("catch1", "A quick recovery: back to the base case's level within 1 year", {ys[0]: 1},
                   "A quick recovery: back to the base case's level within a year."),
            Option("catch2", "Back to the base case's level within 2 years", {ys[0]: 2},
                   "Back to the base case's level within two years."),
            Option("slow", "A slow recovery: half the base case's growth for 2 years, then the base case", {ys[0]: -1},
                   "A slow recovery: half the base case's growth for two years.")]
    qs.append(Question("eco|down|recovery", DOWN, ECONOMY, "How fast does the business recover after the downturn?",
                       RESEARCH["economy"], CHOICE, ys, rec, targets=[("economy", "recovery")]))
    return qs


@dataclass
class Shape:
    """The downturn the answers describe."""
    years: list                        # the downturn's years
    weights: tuple                     # how hard each year is hit (1 = the trough)
    depth: float
    recovery: str                      # "base", "catch1", "catch2", "slow"
    default: bool                      # exactly CREDIT's XPO downside (nothing to change)
    slowdown: dict = field(default_factory=dict)   # base case: {year: 1 mild | 2 dip}


def _num(answer, q) -> Optional[float]:
    got = resolve(q, answer)
    if not got:
        return None
    vals, _ = got
    return next(iter(vals.values()), None) if vals else None


def shape(qs: list, answers: dict, projected: list) -> Shape:
    by = {q.id: q for q in qs}
    ys = list(projected)

    def val(qid, default):
        q = by.get(qid)
        if q is None or qid not in answers:
            return default
        v = _num(answers[qid], q)
        return default if v is None else v

    start = int(val("eco|down|start", ys[1] if len(ys) > 1 else ys[0]))
    n = max(1, min(int(round(val("eco|down|length", 3))), 5))
    depth = float(val("eco|down|depth", 1.0))
    rec = "base"
    if "eco|down|recovery" in answers and by.get("eco|down|recovery"):
        pick = answers["eco|down|recovery"].get("pick")
        rec = pick if pick in ("catch1", "catch2", "slow") else "base"
    years = [y for y in ys if start <= y < start + n]
    weights = WEIGHTS[n][:len(years)] if years else ()
    default = (start == (ys[1] if len(ys) > 1 else ys[0]) and n == 3 and abs(depth - 1.0) < 1e-9 and rec == "base")
    slow = {}
    q = by.get("eco|base|slowdown")
    if q and "eco|base|slowdown" in answers:
        got = resolve(q, answers["eco|base|slowdown"])
        if got:
            slow = {int(y): v for y, v in got[0].items()}
    return Shape(years, tuple(weights), depth, rec, default, slow)


# ------------------------------------------------------------------------------------------------ revenue

def _role(i) -> str:
    n = (i.name or "").lower()
    if i.key.endswith("|factor") or "working days" in n or "days" in (i.unit or "").lower():
        return "days"
    if "surcharge" in n:
        return "surcharge"
    if B.PRICE_WORDS.search(n) or "price" in n:
        return "price"
    if B._is_count(n.split("|")[-1]) or B.ADJUSTABLE.search(n):
        return "volume" if not B.NOT_A_COUNT.search(n) else "mix"
    if B.NOT_A_COUNT.search(n):
        return "mix"
    return "piece"


def _guide_options(a, s, i, guides: list) -> list:
    """Management's revenue guidance for the segment, as the growth this input needs to land at its low end, middle
    and high end (the other inputs as the app has them)."""
    out = []
    for g in B._guided(s.name, guides or []):
        if g.metric != "revenue_growth" or g.to_year is None or g.to_year <= a.actual[-1]:
            continue
        lo, hi = g.low, g.high
        aims = []
        if lo is not None and hi is not None and lo != hi:
            aims = [("low", lo), ("mid", (lo + hi) / 2), ("high", hi)]
        elif lo is not None or hi is not None:
            aims = [("about", lo if lo is not None else hi)]
        years = [y for y in a.projected if y <= g.to_year]
        for tag, aim in aims:
            d = _solve(a, s, i, g, years, aim)
            if d is None:
                continue
            vals = {y: _r(i.values[y] + (d if y in years else 0.0)) for y in a.projected}
            words = {"low": "the low end of", "mid": "the middle of", "high": "the high end of",
                     "about": ""}[tag]
            label = (f"Management's guidance, {words} {s.name} revenue {g.period_text()} {g.range_text()}: "
                     f"{show_values_kind(GROWTH, vals, a.projected)}").replace("  ", " ")
            out.append(Option(f"guide_{tag}_{g.to_year}", label, vals,
                              f"Set to reach {words} management's guidance ({s.name} revenue {g.period_text()}: "
                              f"{g.range_text()}).".replace("  ", " "), _src(g)))
    return out


def show_values_kind(kind, values, years) -> str:
    return show_values(Question("", BASE, "", "", "", kind, list(years), []), values)


def _solve(a, s, i, g, years: list, aim: float) -> Optional[float]:
    """How many points a year this input must move in the guided years to make the segment hit `aim`."""
    work = copy.deepcopy(a)
    seg = next(x for x in work.segments if x.name == s.name)
    inp = next(x for x in seg.inputs if x.key == i.key)
    base = {y: inp.values[y] for y in years}

    def at(d):
        for y in years:
            inp.values[y] = base[y] + d
        B.compute(work)
        return B._measure(g, seg.revenue)

    lo_v, hi_v = at(-0.5), at(0.5)
    if lo_v is None or hi_v is None or not (min(lo_v, hi_v) <= aim <= max(lo_v, hi_v)):
        return None
    lo_d, hi_d = -0.5, 0.5
    for _ in range(50):
        mid = (lo_d + hi_d) / 2
        if (at(mid) < aim) == (lo_v < hi_v):
            lo_d = mid
        else:
            hi_d = mid
    return (lo_d + hi_d) / 2


def _guide_refs(opts: list) -> dict:
    """The guidance options as references for "Other": {"guidance": values, "guidance_low", "guidance_high"}."""
    out = {}
    for o in opts:
        if not o.id.startswith("guide_"):
            continue
        tag = o.id.split("_")[-2] if o.id.count("_") >= 2 else ""
        if tag in ("mid", "about") and "guidance" not in out:
            out["guidance"] = dict(o.values)
        elif tag == "low":
            out.setdefault("guidance_low", dict(o.values))
        elif tag == "high":
            out.setdefault("guidance_high", dict(o.values))
    if "guidance" not in out and ("guidance_low" in out or "guidance_high" in out):
        out["guidance"] = out.get("guidance_low") or out.get("guidance_high")
    lo, hi = out.get("guidance_low"), out.get("guidance_high")
    if lo and hi:                         # only the years the guidance covers (the low and high ends differ there)
        guided = {y for y in lo if y in hi and abs(lo[y] - hi[y]) > 1e-9}
        if guided:
            out = {k: {y: v for y, v in d.items() if y in guided} for k, d in out.items()}
    return out


def _growth_options(i, years: list) -> list:
    hist = {y: v for y, v in i.history.items() if v}
    yoy = _yoy(hist)
    out = []
    c_all, c3 = _cagr(hist), _cagr(hist, 3)
    last = yoy[max(yoy)] if yoy else None
    med = _median(list(yoy.values()))
    for oid, label, v in (("cagr", "Its average growth in the 10-Ks", c_all), ("cagr3", "Its last 3 years' average", c3),
                          ("median", "Its typical (median) year", med), ("last", "Last year's growth", last)):
        if v is not None:
            out.append(Option(oid, f"{label}: {pct(v)} a year", _flat(years, _r(v)),
                              f"{label} ({pct(v)} a year)."))
    ref = c_all if c_all is not None else (med or 0.0)
    for d in (0.02, 0.01, -0.01, -0.02):
        v = ref + d
        word = "Faster" if d > 0 else "Slower"
        out.append(Option(f"ref{d:+.2f}", f"{word} than its history by {abs(d) * 100:.0f} point{'s' if abs(d) >= 0.015 else ''}"
                                          f": {pct(v)} a year", _flat(years, _r(v)),
                          f"{word} than its history ({pct(ref)}) by {abs(d) * 100:.0f} point(s): {pct(v)} a year."))
    if last is not None and c_all is not None and abs(last - c_all) > 0.005:
        n = len(years)
        vals = {y: _r(last + (c_all - last) * (k + 1) / n) for k, y in enumerate(years)}
        out.append(Option("fade", f"Fades from last year's {pct(last)} to its average {pct(c_all)}", vals,
                          f"Fades from last year's growth ({pct(last)}) to its long-run average ({pct(c_all)})."))
    out.append(Option("flat", "Flat: 0% a year", _flat(years, 0.0), "Held flat (0% growth)."))
    return out, {"history": ref, "last": last, "median": med}


def _level_options(i, years: list, kind: str) -> list:
    hist = {y: v for y, v in i.history.items() if v is not None}
    if not hist:
        return [], {}
    ys = sorted(hist)
    last = hist[ys[-1]]
    avg = sum(hist.values()) / len(hist)
    lo, hi = min(hist.values()), max(hist.values())
    out = [Option("last", f"Last year's level: {show(kind, last)}", _flat(years, _r(last)),
                  f"Held at {ys[-1]}'s level ({show(kind, last)})."),
           Option("avg", f"Its {ys[0]}-{ys[-1]} average: {show(kind, avg)}", _flat(years, _r(avg)),
                  f"Held at its {ys[0]}-{ys[-1]} average ({show(kind, avg)})."),
           Option("low", f"Its lowest year: {show(kind, lo)}", _flat(years, _r(lo)),
                  f"At its lowest level in the 10-Ks ({show(kind, lo)})."),
           Option("high", f"Its highest year: {show(kind, hi)}", _flat(years, _r(hi)),
                  f"At its highest level in the 10-Ks ({show(kind, hi)}).")]
    if len(ys) >= 3:
        step = (hist[ys[-1]] - hist[ys[-3]]) / (ys[-1] - ys[-3])
        if abs(step) > 1e-9:
            vals = {y: _r(last + step * (k + 1)) for k, y in enumerate(years)}
            if kind in (SHARE,):
                vals = {y: max(0.0, v) for y, v in vals.items()}
            st = f"{step * 100:+.2f} points" if kind == SHARE else show(kind, step)
            out.append(Option("trend", f"Its recent trend continues ({st} a year)", vals,
                              f"Its last three years' trend continues ({st} a year)."))
    return out, {"last": last, "history": avg, "low": lo, "high": hi}


def _band(kind: str, hist_vals: list, pad: float) -> tuple:
    xs = [x for x in hist_vals if x is not None]
    if not xs:
        return (None, None)
    return (min(xs) - pad, max(xs) + pad)


ROLE_TEXT = {
    "volume": "Where will {name} move each year?",
    "price": "How fast will {name} rise each year?",
    "mix": "Where will {name} move each year?",
    "days": "What will {name} be each year?",
    "surcharge": "What share of revenue will {name_short} be?",
    "piece": "How fast will {name} revenue grow each year?",
}


def revenue_questions(a, guides: list = None, down=None) -> list:
    qs = []
    ys = list(a.projected)
    for s in a.segments:
        sec = f"Revenue: {s.name}"
        for i in s.inputs:
            role = _role(i)
            kind = GROWTH if i.mode == B.GROWTH else (SHARE if i.pct else DAYS if role == "days" else SHARE)
            decide = Option(DECIDE, f"{DECIDE_LABEL}: {show_values_kind(kind, i.values, ys)}", dict(i.values),
                            "The app's own projection: " + B.summary(i), i.source)
            if i.mode == B.GROWTH:
                opts, refs = _growth_options(i, ys)
                opts = _guide_options(a, s, i, guides) + opts if role in ("volume", "piece") else opts
                yoy = list(_yoy(i.history).values())
                band = _band(GROWTH, yoy + [0.0], 0.03)
                hist = _yoy(i.history)
            else:
                opts, refs = _level_options(i, ys, kind)
                band = _band(kind, list(i.history.values()), (0.05 if kind == SHARE else 3.0))
                hist = dict(i.history)
            refs["app"] = next(iter(i.values.values()), None)
            refs.update(_guide_refs(opts))
            name = i.name.lower() if role != "piece" else i.name
            text = ROLE_TEXT.get(role, "Where will {name} move each year?").format(
                name=name, name_short=re.sub(r" as a share of revenue before it", "", i.name.lower()))
            text = text[0].upper() + text[1:]
            qs.append(Question(f"rev|base|{i.key}", BASE, sec, f"{s.name}: {text}", RESEARCH[role], kind, ys,
                               _dedupe([decide] + opts), hist, [("rev", i.key)], band, refs, a.units,
                               note=("Worked out from the 10-K (revenue ÷ the other drivers), so it absorbs anything "
                                     "the drivers miss." if i.worked_out else "")))
            if i.mode == B.GROWTH:
                qs.append(_down_growth_q(a, s, i, role, down))
            elif role in ("surcharge",) or (kind == SHARE and i.history):
                qs.append(_down_level_q(s, i, kind, ys))
    return qs


def _worst(i) -> tuple:
    yoy = _yoy(i.history)
    if not yoy:
        return None, None
    wy = min(yoy, key=yoy.get)
    return wy, yoy[wy]


def _down_growth_q(a, s, i, role, down) -> Question:
    ys = list(a.projected)
    wy, w = _worst(i)
    sec = f"Revenue: {s.name}"
    di = None
    if down is not None:
        ds = next((x for x in down.segments if x.name == s.name), None)
        di = next((x for x in ds.inputs if x.key == i.key), None) if ds else None
    trough_app = min(di.values.values()) if di else None
    decide = Option(DECIDE, f"{DECIDE_LABEL}: the XPO-style downside" + (
        f", {pct(trough_app)} at the trough" if trough_app is not None else ""), {},
                    "CREDIT's XPO-style downside: " + (B.summary(di) if di else "sized from its worst year."))
    opts = [decide]
    price = role == "price" and w is not None and w > 0
    if w is not None:
        if price:
            for oid, words, v in (("slow_half", f"Price growth slows to half its slowest year ({wy}: {pct(w)})", w / 2),
                                  ("flat", "Price stops rising (0%)", 0.0),
                                  ("fall2", "Price falls 2% at the trough", -0.02),
                                  ("fall5", "Price falls 5% at the trough", -0.05)):
                opts.append(Option(oid, f"{words}: {pct(v)} at the worst point", {ys[0]: _r(v)}, words + "."))
        else:
            ww = min(w, B.MIN_FALL)
            for oid, words, v in (("worst", f"As bad as its worst year in the 10-Ks ({wy}: {pct(w)})", ww),
                                  ("half", "Half as bad as its worst year", ww / 2),
                                  ("onehalf", "One and a half times its worst year", ww * 1.5),
                                  ("double", "Twice its worst year (2008-like)", ww * 2),
                                  ("flat", "It holds flat (0%)", 0.0)):
                opts.append(Option(oid, f"{words}: {pct(v)} at the worst point", {ys[0]: _r(v)}, words + "."))
            for v in (-0.05, -0.10, -0.15, -0.20):
                opts.append(Option(f"fall{int(-v * 100)}", f"Falls {int(-v * 100)}% at the worst point",
                                   {ys[0]: v}, f"Falls {int(-v * 100)}% at the worst point of the downturn."))
    text = (f"{s.name}: in the downturn, how much does {i.name.lower() if role != 'piece' else i.name + ' revenue'} "
            f"{'grow (or fall)' if price else 'fall'} in the worst year?")
    yoy = list(_yoy(i.history).values())
    return Question(f"rev|down|{i.key}", DOWN, sec, text, RESEARCH[role], GROWTH, ys, _dedupe(opts),
                    _yoy(i.history), [("rev", i.key)], _band(GROWTH, yoy + [0.0], 0.10),
                    {"worst": w, "history": _cagr(i.history), "app": trough_app}, a.units,
                    note="The other downturn years are set from this one and the downturn's shape (the economy "
                         "questions).")


def _down_level_q(s, i, kind, ys) -> Question:
    hist = {y: v for y, v in i.history.items() if v is not None}
    opts = [Option(DECIDE, f"{DECIDE_LABEL}: the same as the base case", {}, "Same as the base case.")]
    if hist:
        lo, hi = min(hist.values()), max(hist.values())
        opts += [Option("low", f"Its lowest year in the 10-Ks: {show(kind, lo)}", {ys[0]: _r(lo)},
                        f"In the downturn years at its lowest level in the 10-Ks ({show(kind, lo)})."),
                 Option("high", f"Its highest year in the 10-Ks: {show(kind, hi)}", {ys[0]: _r(hi)},
                        f"In the downturn years at its highest level in the 10-Ks ({show(kind, hi)}).")]
    return Question(f"rev|down|{i.key}", DOWN, f"Revenue: {s.name}",
                    f"{s.name}: does {i.name.lower()} change in the downturn?", RESEARCH[_role(i)], kind, ys,
                    _dedupe(opts), hist, [("rev", i.key)], _band(kind, list(hist.values()), 0.05), {}, "")


# ------------------------------------------------------------------------------------------------ costs

def _cost_kind(i) -> str:
    k = i.key
    if k.endswith("|wage"):
        return "wage"
    if k.endswith("|prod"):
        return "productivity"
    if k.endswith("|flex"):
        return "flex"
    if k.endswith("|share"):
        return "cost_share"
    if k.endswith("|deleverage"):
        return "deleverage"
    return "cost_flat"


def cost_questions(c, down_c=None, wage_trend: Optional[float] = None) -> list:
    qs = []
    ys = list(c.projected)
    for s in c.segments:
        sec = f"Costs: {s.name}"
        for i in s.inputs:
            role = _cost_kind(i)
            if role == "deleverage":
                continue
            line = i.key.split("|")[2] if i.key.count("|") >= 2 else i.name
            if role == "cost_flat":
                kind = MONEY
            else:
                kind = SHARE
            decide = Option(DECIDE, f"{DECIDE_LABEL}: {show_values_kind(kind, i.values, ys)}", dict(i.values),
                            "The app's own projection: " + B.summary(i), i.source)
            opts, refs = [], {"app": next(iter(i.values.values()), None)}
            hist = dict(i.history)
            band = (None, None)
            if role == "wage":
                text = f"{s.name}: what will wage inflation (pay per unit of work) be each year?"
                h = [v for v in i.history.values() if v is not None]
                if wage_trend is not None:
                    opts.append(Option("bls", f"The BLS average-hourly-earnings trend: {pct(wage_trend)} a year",
                                       _flat(ys, _r(wage_trend)), f"The BLS wage trend ({pct(wage_trend)} a year)."))
                for v in (0.02, 0.03, 0.035, 0.04, 0.05):
                    opts.append(Option(f"w{v}", f"{pct(v)} a year", _flat(ys, v), f"Wage inflation of {pct(v)} a year."))
                if h:
                    med = _median(h)
                    opts.insert(0, Option("median", f"Its typical year in the 10-Ks: {pct(med)}", _flat(ys, _r(med)),
                                          f"Its typical year ({pct(med)})."))
                band = (-0.02, 0.10)
                refs["history"] = _median(h) if h else None
            elif role == "productivity":
                text = f"{s.name}: how much productivity gain (fewer hours for the same volume) each year?"
                for v in (0.0, 0.005, 0.01, 0.015, 0.02, 0.03):
                    opts.append(Option(f"p{v}", f"{pct(v)} a year" + (" (none)" if v == 0 else ""), _flat(ys, v),
                                       f"Productivity gain of {pct(v)} a year."))
                cur = list(i.values.values())
                if cur and len(set(round(x, 5) for x in cur)) > 1:
                    pass
                band = (-0.02, 0.06)
            elif role == "flex":
                text = (f"{s.name}: when volume falls, how much of the drop is cut from staff (labor flex)? It only "
                        "matters in years volume falls.")
                for v, words in ((0.25, "25%: keeps most staff for the recovery"), (0.5, "50%: half, as in CREDIT's XPO model"),
                                 (0.75, "75%: cuts most of it"), (1.0, "100%: staff fall as fast as volume")):
                    opts.append(Option(f"f{v}", words, _flat(ys, v), f"Labor flex of {pct(v, 0)}."))
                band = (0.0, 1.0)
            elif role == "cost_share":
                text = f"{s.name}: what share of revenue will {line.lower()} be?"
                o, refs2 = _level_options(i, ys, SHARE)
                opts += o
                refs.update(refs2)
                hv = [v for v in i.history.values() if v is not None]
                if hv:
                    last = i.history[max(i.history)]
                    for d in (-0.005, 0.005):
                        vals = {y: _r(max(0.0, last + d * (k + 1))) for k, y in enumerate(ys)}
                        opts.append(Option(f"step{d:+.3f}", f"{'Improves' if d < 0 else 'Worsens'} by half a point a "
                                                            f"year from {pct(last)}", vals,
                                           f"{'Falls' if d < 0 else 'Rises'} by 0.5 points of revenue a year from "
                                           f"{pct(last)}."))
                band = _band(SHARE, hv, max(0.02, 0.25 * (max(hv) if hv else 0)))
                if s.revenue:
                    ly = max(y for y in s.revenue if y in c.actual) if any(y in c.actual for y in s.revenue) else None
                    if ly and s.revenue.get(ly):
                        refs["per"] = (s.revenue[ly] * _unit_dollars(c.units), f"{s.name}'s {ly} revenue")
            else:
                text = f"{s.name}: what will {line.lower()} be each year ({short_unit(c.units)})?"
                o, refs2 = _level_options(i, ys, MONEY)
                opts += o
                refs.update(refs2)
                hv = [v for v in i.history.values() if v is not None]
                if hv:
                    last = i.history[max(i.history)]
                    opts.append(Option("infl", f"Last year's {last:,.0f} growing with inflation (3% a year)",
                                       {y: _r(last * 1.03 ** (k + 1)) for k, y in enumerate(ys)},
                                       f"Last year's amount growing 3% a year with inflation."))
                    opts.append(Option("zero", "Zero: it doesn't repeat", _flat(ys, 0.0), "Projected at zero: it "
                                                                                          "doesn't repeat."))
                    span = max(abs(x) for x in hv) or 1.0
                    band = (min(hv) - span, max(hv) + span)
            qs.append(Question(f"cost|base|{i.key}", BASE, sec, text, RESEARCH[role], kind, ys,
                               _dedupe([decide] + opts), hist, [("cost", i.key)], band, refs, c.units))
            dq = _down_cost_q(s, i, role, line, kind, ys)
            if dq:
                qs.append(dq)
        if any(_cost_kind(i) != "cost_flat" for i in s.inputs):
            qs.append(_deleverage_q(s, ys))
    return qs


def _down_cost_q(s, i, role, line, kind, ys) -> Optional[Question]:
    sec = f"Costs: {s.name}"
    if role == "wage":
        opts = [Option(DECIDE, f"{DECIDE_LABEL}: the same as the base case", {}, "Same as the base case."),
                Option("less1", "One point lower in the downturn years", {ys[0]: -0.01},
                       "One point lower in the downturn years."),
                Option("half", "Half the base case's rise in the downturn years", {ys[0]: 0.5},
                       "Half the base case's rise in the downturn years."),
                Option("freeze", "A pay freeze (0%) in the downturn years", {ys[0]: 0.0},
                       "A pay freeze in the downturn years.")]
        return Question(f"cost|down|{i.key}", DOWN, sec, f"{s.name}: do pay rises slow in the downturn?",
                        RESEARCH["wage"], CHOICE, ys, opts, {}, [("cost", i.key)])
    if role == "productivity":
        opts = [Option(DECIDE, f"{DECIDE_LABEL}: no productivity gain after the first year (CREDIT's XPO downside)",
                       {}, "No productivity gain in the downside after the first year: management's targets are not "
                           "assumed in a downturn."),
                Option("half", "Half the base case's gain", {ys[0]: 0.5}, "Half the base case's productivity gain."),
                Option("same", "The same gain as the base case", {ys[0]: 1.0}, "The base case's productivity gain.")]
        return Question(f"cost|down|{i.key}", DOWN, sec,
                        f"{s.name}: does the productivity gain keep coming in the downturn?", RESEARCH["productivity"],
                        CHOICE, ys, opts, {}, [("cost", i.key)])
    if role == "flex":
        opts = [Option(DECIDE, f"{DECIDE_LABEL}: the same as your base-case answer", {}, "Same as the base case.")]
        for v, words in ((0.25, "25%: keeps most staff"), (0.5, "50%: half"), (0.75, "75%: cuts most of it"),
                         (1.0, "100%: staff fall as fast as volume")):
            opts.append(Option(f"f{v}", words, _flat(ys, v), f"Labor flex of {pct(v, 0)} in the downturn."))
        return Question(f"cost|down|{i.key}", DOWN, sec,
                        f"{s.name}: in the downturn, how much of the volume drop is cut from staff?", RESEARCH["flex"],
                        SHARE, ys, opts, {}, [("cost", i.key)], (0.0, 1.0))
    if role == "cost_share":
        hv = {y: v for y, v in i.history.items() if v is not None}
        opts = [Option(DECIDE, f"{DECIDE_LABEL}: the same share as the base case", {}, "The same share of the "
                                                                                     "(smaller) revenue as the base "
                                                                                     "case.")]
        for d in (0.005, 0.01, 0.02):
            opts.append(Option(f"up{d}", f"{d * 100:.1f} points of revenue higher at the trough", {ys[0]: d},
                               f"{d * 100:.1f} points of revenue higher at the downturn's trough."))
        opts.append(Option("down0.005", "Half a point lower (it is cut in a downturn)", {ys[0]: -0.005},
                           "Half a point of revenue lower: cut in a downturn."))
        if hv:
            hi = max(hv.values())
            opts.append(Option("high", f"Back to its highest share in the 10-Ks ({pct(hi)}) at the trough",
                               {ys[0]: ("level", hi)}, f"At its highest share in the 10-Ks ({pct(hi)}) at the trough."))
        return Question(f"cost|down|{i.key}", DOWN, sec,
                        f"{s.name}: in the downturn, does {line.lower()} take a bigger share of revenue?",
                        RESEARCH["cost_share"], SHARE, ys, opts, hv, [("cost", i.key)], (-0.05, 0.10),
                        {"base": i.history.get(max(i.history)) if i.history else None})
    return None


def _deleverage_q(s, ys) -> Question:
    opts = [Option(DECIDE, f"{DECIDE_LABEL}: CREDIT's XPO steps (0.5, 1.0, 0.75 points of revenue, then 0.25)", {},
                   "Fixed costs that don't shrink with volume add 0.5 / 1.0 / 0.75 / 0.25 points of revenue, as in "
                   "CREDIT's XPO model.")]
    for v, words in ((0.0, "None: costs fall with revenue"), (0.005, "Half a point at the trough"),
                     (0.02, "2 points at the trough"), (0.03, "3 points at the trough (a heavy fixed-cost business)")):
        opts.append(Option(f"d{v}", words, {ys[0]: v}, f"Fixed-cost deleverage: {words.lower()}."))
    return Question(f"cost|down|cost|{s.name}|deleverage", DOWN, f"Costs: {s.name}",
                    f"{s.name}: in the downturn, how much fixed cost can't be cut (points of revenue at the trough)?",
                    RESEARCH["deleverage"], SHARE, ys, opts, {}, [("cost", f"cost|{s.name}|deleverage")], (0.0, 0.08),
                    {"xpo": 0.01})


# ------------------------------------------------------------------------------------------------ the model export

MODEL_Q = {
    # key: (question, research, kind, band, sign)   sign -1: the template stores it negative
    "capex": ("What will capex be, as a share of revenue?", "capex", SHARE, (0.0, 0.40), 1),
    "dep_capex": ("How big will depreciation be compared with capex?", "da", SHARE, (0.2, 2.0), 1),
    "other_da": ("What will amortization and other D&A be, as a share of revenue?", "da", SHARE, (0.0, 0.10), 1),
    "tax": ("What will the effective tax rate be?", "tax", SHARE, (0.0, 0.40), 1),
    "payout": ("How much of net income will go to dividends?", "payout", SHARE, (0.0, 1.5), -1),
    "buybacks": ("How much of net income will go to share buybacks?", "buybacks", SHARE, (0.0, 2.0), -1),
    "dso": ("How many days of sales will receivables be (DSO)?", "wc", DAYS, (0.0, 180.0), 1),
    "dio": ("How many days of cost of sales will inventory be (DIO)?", "wc", DAYS, (0.0, 365.0), 1),
    "dpo": ("How many days of cost of sales will payables be (DPO)?", "wc", DAYS, (0.0, 180.0), 1),
    "min_cash": ("How much cash will the company keep (below it, the revolver is drawn)?", "cash", MONEY,
                 (0.0, None), 1),
    "debt_rate": ("What interest rate will the company pay on its debt?", "debt", SHARE, (0.0, 0.15), 1),
    "issuance": ("Will the company pay down debt or add debt each year (% of debt)?", "debt", SHARE, (-0.5, 0.5), 1),
}
MODEL_GUIDES = {"capex": ("capex_pct_revenue", "capex"), "tax": ("tax_rate",), "debt_rate": ("interest_expense",)}


def model_questions(b, guides: list = None, fit=None) -> list:
    """The Full model export's own assumptions (engine/model_build.Build.assumptions) and every fitted line."""
    if b is None:
        return []
    ys = [b.last_year + k for k in range(1, 6)]
    A = b.assumptions
    qs = []
    fitted_has = {"tax", "dso", "dio", "dpo"} if fit is not None else set()   # asked on the fitted lines instead
    for key, (text, res, kind, band, sign) in MODEL_Q.items():
        if key in fitted_has:
            continue
        a = A.get(key)
        if a is None or all(v is None for v in a.values):
            continue
        if key in ("dio",) and not any(b.hist.get("inventory", {}).values()):
            continue
        if key == "payout" and not a.values[0] and not any(b.hist.get("dividends", {}).values()):
            text = "Will the company start paying dividends? (share of net income)"
        if key == "buybacks" and not a.values[0] and not any(b.hist.get("buybacks", {}).values()):
            text = "Will the company start buying back shares? (share of net income)"
        vals = {y: sign * v for y, v in zip(ys, a.values) if v is not None}
        unit = "thousands of US dollars" if kind == MONEY else ""
        decide = Option(DECIDE, f"{DECIDE_LABEL}: " + show_values_kind(kind, vals, ys).replace(
            " a year", "") + (f" ({short_unit(unit)})" if unit else ""), vals, a.why[0].upper() + a.why[1:] + ".")
        opts = _model_guides(key, b, guides, ys) + _model_options(key, b, vals, ys, kind)
        hist = _model_history(key, b)
        refs = {"app": next(iter(vals.values()), None), **_guide_refs(opts)}
        hv = [v for v in hist.values() if v is not None]
        if hv:
            refs.update({"history": sum(hv) / len(hv), "last": hist[max(hist)], "high": max(hv), "low": min(hv)})
            pad = 0.25 * max(abs(x) for x in hv + [refs["app"] or 0.0]) or 0.05
            band = (max(band[0], min(hv) - pad) if band[0] is not None else min(hv) - pad,
                    max(hv + [refs["app"] or 0.0]) + pad)
        per = _model_per(key, b)
        if per:
            refs["per"] = per                          # (dollars, what they are), as on the cost questions
        qs.append(Question(f"model|base|{key}", BASE, CASH, text, RESEARCH[res], kind, ys, _dedupe([decide] + opts),
                           hist, [("model", key)], band, refs, unit))
    qs += _model_revenue(b, ys)
    qs += _model_down(b, ys)
    if fit is not None:
        qs += fitted_questions(fit, ys)
    return qs


def _model_per(key, b) -> Optional[tuple]:
    """What a share is a share of, in dollars, so "Other" can take an amount: (dollars, its name)."""
    from engine.model_build import _cols
    h = b.hist
    cols = [c for c in _cols(b.years) if h.get("revenue", {}).get(c)]
    if not cols:
        return None
    last = cols[-1]
    if key in ("capex", "other_da"):
        return h["revenue"][last] * 1000.0, f"{b.last_year} revenue"
    if key in ("payout", "buybacks"):
        ni = [h.get("pretax", {}).get(c, 0.0) + h.get("tax", {}).get(c, 0.0) for c in cols[-3:]]
        ni = [x for x in ni if x > 0]
        return (sum(ni) / len(ni) * 1000.0, "average net income of recent years") if ni else None
    if key == "debt_rate":
        debt = sum(h.get(k, {}).get(last, 0.0) for k in ("st_debt", "lt_debt", "revolver"))
        return (debt * 1000.0, f"{b.last_year} debt") if debt else None
    if key == "issuance":
        debt = sum(h.get(k, {}).get(last, 0.0) for k in ("st_debt", "lt_debt", "revolver"))
        return (debt * 1000.0, f"{b.last_year} debt") if debt else None
    return None


def _model_history(key, b) -> dict:
    from engine.model_build import _cols
    h, cols = b.hist, _cols(b.years)                    # the template's history columns, oldest first
    yr = {c: int(e[:4]) for c, e in zip(cols, b.years)}
    rev = h.get("revenue", {})
    out = {}
    for c in cols:
        r = rev.get(c)
        if not r:
            continue
        if key == "capex" and h.get("capex", {}).get(c):
            out[yr[c]] = abs(h["capex"][c]) / r
        elif key == "other_da" and c in h.get("dna", {}):
            out[yr[c]] = (h["dna"][c] - h.get("depreciation", {}).get(c, 0.0)) / r
        elif key == "dep_capex" and h.get("capex", {}).get(c):
            out[yr[c]] = abs(h.get("depreciation", {}).get(c, 0.0) / h["capex"][c])
        elif key == "tax":
            pre = h.get("pretax", {}).get(c)
            if pre and pre > 0:
                out[yr[c]] = -h.get("tax", {}).get(c, 0.0) / pre
        elif key in ("payout", "buybacks"):
            ni = h.get("pretax", {}).get(c, 0.0) + h.get("tax", {}).get(c, 0.0)
            src = h.get("dividends" if key == "payout" else "buybacks", {}).get(c)
            if ni > 0 and src is not None:
                out[yr[c]] = -src / ni
    return out


def _model_options(key, b, vals, ys, kind) -> list:
    hist = _model_history(key, b)
    out = []
    v0 = next(iter(vals.values()), 0.0) or 0.0
    if hist:
        hv = list(hist.values())
        last = hist[max(hist)]
        avg = sum(hv) / len(hv)
        out += [Option("last", f"Last year: {show(kind, last)}", _flat(ys, _r(last)), f"Last year's level "
                                                                                      f"({show(kind, last)})."),
                Option("avg", f"Its {min(hist)}-{max(hist)} average: {show(kind, avg)}", _flat(ys, _r(avg)),
                       f"Its average ({show(kind, avg)})."),
                Option("high", f"Its highest year: {show(kind, max(hv))}", _flat(ys, _r(max(hv))),
                       f"Its highest year ({show(kind, max(hv))})."),
                Option("low", f"Its lowest year: {show(kind, min(hv))}", _flat(ys, _r(min(hv))),
                       f"Its lowest year ({show(kind, min(hv))}).")]
    if key in ("payout", "buybacks"):
        out += [Option("zero", "None (0%)", _flat(ys, 0.0), "None."),
                Option("more25", f"A quarter more than the app's {pct(v0)}: {pct(v0 * 1.25)}",
                       _flat(ys, _r(v0 * 1.25)), "A quarter more than recent years."),
                Option("less50", f"Half the app's {pct(v0)}: {pct(v0 * 0.5)}", _flat(ys, _r(v0 * 0.5)),
                       "Half of recent years.")]
        if key == "buybacks":
            out.append(Option("ramp", "Rising: 25% of net income growing to 75% by the last year",
                              {y: _r(0.25 + 0.5 * k / max(1, len(ys) - 1)) for k, y in enumerate(ys)},
                              "Buybacks rising from 25% to 75% of net income."))
    elif key in ("dso", "dio", "dpo"):
        out += [Option(f"d{d:+d}", f"{abs(d)} days {'longer' if d > 0 else 'shorter'}: {v0 + d:,.1f} days",
                       _flat(ys, _r(v0 + d)), f"{abs(d)} days {'longer' if d > 0 else 'shorter'} than recent years.")
                for d in (-5, -2, 2, 5)]
    elif key == "tax":
        out += [Option("t21", "The US federal rate plus state taxes: 25%", _flat(ys, 0.25), "25% (21% federal plus "
                                                                                            "state)."),
                Option("t21f", "The US federal rate alone: 21%", _flat(ys, 0.21), "21%, the US federal rate.")]
    elif key == "debt_rate":
        out += [Option(f"r{d:+.3f}", f"{abs(d) * 100:.1f} points {'higher' if d > 0 else 'lower'}: {pct(v0 + d, 2)}",
                       _flat(ys, _r(v0 + d)), f"{abs(d) * 100:.1f} points {'higher' if d > 0 else 'lower'} than the "
                                              "recent rate (refinancing at today's yields).")
                for d in (-0.01, -0.005, 0.005, 0.01, 0.02)]
    elif key == "issuance":
        out += [Option(f"i{d:+.2f}", ("Pays down " if d < 0 else "Adds ") + f"{abs(d) * 100:.0f}% of its debt a year",
                       _flat(ys, d), ("Pays down " if d < 0 else "Adds ") + f"{abs(d) * 100:.0f}% of its debt a year.")
                for d in (-0.10, -0.05, 0.0, 0.05)]
    elif key == "capex":
        out += [Option(f"c{d:+.3f}", f"{abs(d) * 100:.1f} points of revenue {'more' if d > 0 else 'less'}: "
                                     f"{pct(v0 + d)}", _flat(ys, _r(max(0.0, v0 + d))),
                       f"{abs(d) * 100:.1f} points of revenue {'more' if d > 0 else 'less'} than recent years.")
                for d in (-0.02, -0.01, 0.01, 0.02)]
    elif key == "min_cash":
        out += [Option(f"m{k}", f"{k:.0%} of today's: {v0 * k:,.0f} ($000s)", _flat(ys, _r(v0 * k)),
                       f"{k:.0%} of the app's minimum cash.") for k in (0.5, 1.5, 2.0)]
    return out


def _model_guides(key, b, guides, ys) -> list:
    out = []
    for g in guides or []:
        if not getattr(g, "checked", False) or not g.has_numbers or g.metric not in MODEL_GUIDES.get(key, ()):
            continue
        lo, hi = g.low, g.high
        pts = [("low", lo), ("mid", (lo + hi) / 2 if lo is not None and hi is not None else None), ("high", hi)]
        for tag, v in pts:
            if v is None or (tag != "mid" and lo == hi and tag == "high"):
                continue
            if g.metric in ("capex_pct_revenue", "tax_rate"):
                val = v / 100
            elif g.metric == "capex":
                rev = b.hist.get("revenue", {})
                from engine.model_build import _cols
                last_rev = rev.get(_cols(b.years)[-1])
                if not last_rev:
                    continue
                scale = 1000.0 if "million" in (g.unit or "$ millions") else 1.0
                val = v * scale / last_rev
            elif g.metric == "interest_expense":
                continue
            else:
                continue
            words = {"low": "low end", "mid": "middle", "high": "high end"}[tag]
            out.append(Option(f"guide_{g.metric}_{tag}", f"Management's guidance, {words} ({g.name} "
                                                         f"{g.period_text()}: {g.range_text()}): {pct(val)}",
                              _flat(ys, _r(val)), f"Management's guidance at its {words}: {g.name} "
                                                  f"{g.period_text()} {g.range_text()}.", _src(g)))
    return out


def _model_revenue(b, ys) -> list:
    """Without the Revenue build, the export grows the whole company's revenue on one line: a Base question for that
    growth and a Downside question for its worst year."""
    if getattr(b, "rev_build", None) is not None or len(getattr(b, "segments", None) or []) != 1:
        return []
    from engine.model_build import _cols
    from types import SimpleNamespace
    name, _, g = b.segments[0]
    rev = b.hist.get("revenue", {})
    hist = {int(e[:4]): rev[c] for c, e in zip(_cols(b.years), b.years) if rev.get(c)}
    vals = {y: _r(v) for y, v in zip(ys, g)}
    opts, refs = _growth_options(SimpleNamespace(history=hist), ys)
    decide = Option(DECIDE, f"{DECIDE_LABEL}: {show_values_kind(GROWTH, vals, ys)}", vals,
                    (getattr(b, "segment_why", "") or "The app's own growth").rstrip(".") + ".")
    yoy = _yoy(hist)
    worst = min(yoy.values()) if yoy else -0.05
    refs = {**refs, "app": vals[ys[0]]}
    qs = [Question("model|base|rev_total", BASE, CASH, "How fast will the company's total revenue grow each year? "
                   "(read the 10-Ks in the first tab for a segment-by-segment build instead)", RESEARCH["volume"],
                   GROWTH, ys, _dedupe([decide] + opts), {y: v for y, v in yoy.items()}, [("model_rev", "total")],
                   (-0.25, 0.30), refs)]
    down = [Option(DECIDE, f"{DECIDE_LABEL}: falls as much as its worst year in the 10-Ks ({pct(min(worst, 0.0))})",
                   {ys[0]: _r(min(worst, 0.0))}, "The trough repeats the worst year in the 10-Ks.")]
    for f_ in (0.05, 0.10, 0.20, 0.30):
        down.append(Option(f"fall{int(f_ * 100)}", f"Falls {f_:.0%} in the worst year", {ys[0]: -f_},
                           f"Revenue falls {f_:.0%} in the worst year of the downturn."))
    down.append(Option("flat", "Flat in the worst year", {ys[0]: 0.0}, "Revenue flat in the worst year."))
    qs.append(Question("model|down|rev_total", DOWN, CASH, "In the downturn's worst year, how much does total revenue "
                       "fall?", RESEARCH["volume"], GROWTH, ys, down, {y: v for y, v in yoy.items()},
                       [("model_rev", "total")], (-0.6, 0.1), {"worst": worst, "app": min(worst, 0.0)},
                       one_value=True))
    return qs


def _model_down(b, ys) -> list:
    """Downside questions for the cash items: they feed the export's Weak case."""
    qs = []
    capex = [Option(DECIDE, f"{DECIDE_LABEL}: the same share of revenue as the base case", {}, "Same as the base case."),
             Option("cut10", "Cut by 10% in the downturn years", {ys[0]: 0.9}, "Capex cut by 10% in the downturn."),
             Option("cut25", "Cut by 25% (growth projects stop)", {ys[0]: 0.75}, "Capex cut by 25% in the downturn: "
                                                                                 "growth projects stop."),
             Option("cut40", "Cut by 40% (maintenance only)", {ys[0]: 0.6}, "Capex cut to maintenance (-40%) in the "
                                                                            "downturn.")]
    qs.append(Question("model|down|capex", DOWN, CASH, "In the downturn, how much does the company cut capex?",
                       RESEARCH["capex"], SCALE, ys, capex, {}, [("model", "capex")], (0.3, 1.2)))
    if any(b.hist.get("buybacks", {}).values()) or (b.assumptions.get("buybacks") and b.assumptions["buybacks"].values[0]):
        bb = [Option(DECIDE, f"{DECIDE_LABEL}: buybacks stop in the downturn", {ys[0]: 0.0}, "Buybacks stop in the "
                                                                                           "downturn: they are "
                                                                                           "discretionary."),
              Option("half", "Halved", {ys[0]: 0.5}, "Buybacks halved in the downturn."),
              Option("same", "Kept up", {ys[0]: 1.0}, "Buybacks kept at the base case's share of net income.")]
        qs.append(Question("model|down|buybacks", DOWN, CASH, "In the downturn, what happens to share buybacks?",
                           RESEARCH["buybacks"], SCALE, ys, bb, {}, [("model", "buybacks")], (0.0, 1.5)))
    return qs


FIT_WAYS = {"pct_revenue": SHARE, "history_avg": MONEY, "days_sales": DAYS, "days_inventory": DAYS,
            "days_payable": DAYS, "grow_rate": GROWTH, "tax_avg": SHARE, "tax_last": SHARE}


def fitted_questions(fit, ys) -> list:
    """Every line of the fitted model that is projected with its own number (a share, days, an average, a rate)."""
    qs = []
    rev = None
    try:
        from . import model_fit as F
        rev = F._rev(fit)
    except Exception:                                   # noqa: BLE001
        rev = {}
    yr = {c: int(e[:4]) for c, e in zip(fit.cols, fit.b.years)}
    for i in fit.is_items + fit.bs_items:
        kind = FIT_WAYS.get(i.way)
        on_bs = i in fit.bs_items
        last_c = max((c for c in i.hist if c in yr and i.hist[c]), key=lambda c: yr[c], default=None)
        if (on_bs or i.kind == "below") and i.way in ("grow_revenue", "flat") and last_c is not None \
                and (on_bs or i.way == "flat"):
            kind = SHARE if i.way == "grow_revenue" else GROWTH     # the line's own pace: asked, then a driver row
        elif kind is None or not isinstance(i.value, (int, float)):
            continue
        if i.kind == "rev" or (i.kind in ("cogs", "cost") and i.key in fit.cost_map):
            continue                                    # driven by the Revenue / Cost builds: asked there
        where = "income statement" if i in fit.is_items else "balance sheet"
        of_rev = i.way in ("pct_revenue", "grow_revenue")
        hist = {}
        for c, v in i.hist.items():
            if c not in yr:
                continue
            if kind == SHARE and of_rev and rev.get(c):
                hist[yr[c]] = abs(v) / abs(rev[c])
            elif kind == MONEY:
                hist[yr[c]] = v / 1000.0
            elif kind == GROWTH and i.way == "flat":
                prev = next((p_ for p_ in i.hist if p_ in yr and yr[p_] == yr[c] - 1), None)
                if prev is not None and i.hist[prev]:
                    hist[yr[c]] = v / i.hist[prev] - 1
        if i.way == "grow_revenue":
            v0 = hist.get(yr[last_c], 0.0)
        elif i.way == "flat" and kind == GROWTH:
            v0 = 0.0
        else:
            v0 = abs(i.value) if kind == SHARE and of_rev else (i.value / 1000.0 if kind == MONEY else i.value)
        dlab = {"grow_revenue": " (grows with revenue)", "flat": " (held at last year's amount)"}.get(i.way, "")
        decide = Option(DECIDE, f"{DECIDE_LABEL}: {show(kind, v0, 'millions of US dollars' if kind == MONEY else '')}"
                        f"{dlab}", _flat(ys, _r(v0)), (i.why or "The app's own projection") + ".")
        opts = []
        hv = [v for v in hist.values() if v is not None]
        if hv:
            last = hist[max(hist)]
            avg = sum(hv) / len(hv)
            opts += [Option("last", f"Last year: {show(kind, last)}", _flat(ys, _r(last)), "Last year's level."),
                     Option("avg", f"Its average: {show(kind, avg)}", _flat(ys, _r(avg)), "Its average."),
                     Option("high", f"Its highest year: {show(kind, max(hv))}", _flat(ys, _r(max(hv))),
                            "Its highest year."),
                     Option("low", f"Its lowest year: {show(kind, min(hv))}", _flat(ys, _r(min(hv))),
                            "Its lowest year.")]
        if kind == MONEY:
            opts.append(Option("zero", "Zero", _flat(ys, 0.0), "Projected at zero."))
        if kind == DAYS:
            opts += [Option(f"d{d:+d}", f"{abs(d)} days {'longer' if d > 0 else 'shorter'}", _flat(ys, _r(v0 + d)),
                            f"{abs(d)} days {'longer' if d > 0 else 'shorter'}.") for d in (-5, 5)]
        if kind == GROWTH:
            opts += [Option(f"g{g_:+.0%}", f"{'Grows' if g_ > 0 else 'Shrinks'} {abs(g_):.0%} a year", _flat(ys, g_),
                            f"{'Grows' if g_ > 0 else 'Shrinks'} {abs(g_):.0%} a year.") for g_ in (0.02, 0.05, -0.05)]
        text = (f"{i.name} ({where}): " + {SHARE: "what share of revenue will it be?" if of_rev
                                           else "what rate?", MONEY: "what amount each year ($mm)?",
                                           DAYS: "how many days?", GROWTH: "how fast will it grow?"}[kind])
        band = _band(kind, hv + [v0], (0.05 if kind == SHARE else 10.0 if kind == DAYS else max(abs(v0), 1.0)))
        qs.append(Question(f"fit|base|{i.key}", BASE, CASH, text, RESEARCH["line"], kind, ys,
                           _dedupe([decide] + opts), hist, [("fit", i.key)], band,
                           {"app": v0, **({"history": sum(hv) / len(hv), "last": hist[max(hist)]} if hv else {})},
                           "millions of US dollars" if kind == MONEY else "", one_value=True,
                           note="The model holds this one number in every year (an answer by year uses its average)."))
    return qs


# ------------------------------------------------------------------------------------------------ all of them

def questions(a, c=None, guides: list = None, down_a=None, down_c=None, b=None, fit=None, events: list = None,
              wage_trend: Optional[float] = None) -> list:
    qs = economy_questions(a.projected)
    qs += revenue_questions(a, guides, down_a)
    if c is not None:
        qs += cost_questions(c, down_c, wage_trend)
    qs += model_questions(b, guides, fit)
    for e in events or []:
        qs += e.questions
    return qs


def counts(qs: list) -> dict:
    out = {BASE: 0, DOWN: 0, "sections": {}}
    for q in qs:
        out[q.case] += 1
        out["sections"].setdefault(q.section, {BASE: 0, DOWN: 0})[q.case] += 1
    return out


def covered(qs: list) -> set:
    return {t for q in qs for t in q.targets}


# ------------------------------------------------------------------------------------------------ answers

def resolve(q: Question, ans: Optional[dict]) -> Optional[tuple]:
    """(values, why) for an answer, or None for no answer or "Let Credit Wizard decide" (the app's own rule)."""
    if not ans:
        return None
    pick = ans.get("pick")
    if pick in (None, DECIDE):
        return None
    if pick == OTHER:
        vals = ans.get("values") or {}
        if not vals:
            return None
        vals = {int(y): v for y, v in vals.items()}
        if q.one_value and len(vals) > 1:
            m = sum(vals.values()) / len(vals)
            vals = _flat(q.years, m)
        return vals, "Your view: \"" + (ans.get("text") or "").strip() + "\". " + (ans.get("why") or "")
    o = q.option(pick)
    if o is None:
        return None
    return dict(o.values), o.why + (f" Source: {o.source}" if o.source else "")


def answered(qs: list, answers: dict) -> dict:
    """{"answered": n, "decide": n, "left": n} (a pick of "Let Credit Wizard decide" counts as answered)."""
    n_ans = sum(1 for q in qs if (answers.get(q.id) or {}).get("pick"))
    n_dec = sum(1 for q in qs if (answers.get(q.id) or {}).get("pick") == DECIDE)
    return {"answered": n_ans, "decide": n_dec, "left": len(qs) - n_ans}


def _set(inp, vals: dict, why: str, years: list) -> None:
    for y in years:
        if y in vals:
            inp.values[y] = vals[y]
            inp.reasons[y] = "Projection building: " + why
    inp.why = "Projection building: " + why


def _by_target(qs: list, where: str, case: str) -> dict:
    return {t[1]: q for q in qs if q.case == case for t in q.targets if t[0] == where}


def apply_revenue(a, qs: list, answers: dict) -> list:
    """Base-case answers onto the Revenue build (in place); returns the keys changed."""
    sh = shape(qs, answers, a.projected)
    by = _by_target(qs, "rev", BASE)
    changed = []
    for s in a.segments:
        for i in s.inputs:
            if sh.slowdown and i.mode == B.GROWTH:
                role = _role(i)
                for y, kind in sh.slowdown.items():
                    if y not in i.values:
                        continue
                    if role == "price":
                        i.values[y] = i.values[y] / 2
                        i.reasons[y] = "Projection building: a slowdown this year, so price rises half as fast."
                    elif role in ("volume", "piece"):
                        wy, w = _worst(i)
                        i.values[y] = 0.0 if kind == 1 or w is None else min(0.0, w / 2)
                        i.reasons[y] = ("Projection building: a mild slowdown this year, so volume is flat." if
                                        kind == 1 else "Projection building: a short dip this year, half as deep as "
                                                       "its worst year in the 10-Ks.")
                    changed.append(i.key)
            q = by.get(i.key)
            got = resolve(q, answers.get(q.id)) if q else None
            if got:
                _set(i, got[0], got[1], a.projected)
                changed.append(i.key)
    if changed:
        B.compute(a)
    return changed


def _shape_values(base_vals: dict, trough: float, sh: Shape, years: list) -> dict:
    out = dict(base_vals)
    for y, w in zip(sh.years, sh.weights):
        out[y] = base_vals[y] + (trough - base_vals[y]) * w
    return out


def downside_revenue(down, base, qs: list, answers: dict) -> list:
    """Downside answers onto the Revenue build's downside (made from the answered base case, in place)."""
    sh = shape(qs, answers, down.projected)
    by = _by_target(qs, "rev", DOWN)
    bases = {i.key: i for s in base.segments for i in s.inputs}
    changed = []
    for s in down.segments:
        for i in s.inputs:
            q = by.get(i.key)
            got = resolve(q, answers.get(q.id)) if q else None
            bi = bases.get(i.key)
            if bi is None:
                continue
            if i.mode == B.GROWTH:
                if not got and sh.default:
                    continue                             # exactly the app's own downside
                wy, w = _worst(i)
                if got:
                    trough = next(iter(got[0].values()))
                    why = got[1]
                elif w is None:
                    continue
                else:
                    role = _role(i)
                    if role == "price" and w > 0:
                        trough = w * (1 - (1 - min(XPO_PRICE)) * sh.depth)
                    else:
                        trough = min(w, B.MIN_FALL) * max(XPO_STEPS) * sh.depth
                    why = (f"the downturn you described ({len(sh.years)} year{'s' if len(sh.years) != 1 else ''} "
                           f"from {sh.years[0] if sh.years else '-'}, {sh.depth:.2f}× CREDIT's XPO depth), sized from "
                           f"its worst year in the 10-Ks ({wy}: {pct(w)}).")
                vals = _shape_values({y: bi.values[y] for y in down.projected}, trough, sh, down.projected)
                vals = _recover(vals, {y: bi.values[y] for y in down.projected}, sh, down.projected)
                for y in down.projected:
                    i.values[y] = vals[y]
                    i.reasons[y] = ("Downside, the downturn: " if y in sh.years else
                                    "Downside, the recovery: " if any(y > x for x in sh.years) else
                                    "Downside, before the downturn: ") + why
                i.why = "Downside case. Projection building: " + why
                changed.append(i.key)
            elif got:
                v = next(iter(got[0].values()))
                for y in sh.years:
                    i.values[y] = v
                    i.reasons[y] = "Downside, the downturn: " + got[1]
                changed.append(i.key)
            elif not sh.default:
                for y in down.projected:                 # the app's downside moves only growth inputs
                    i.values[y] = bi.values[y]
    if changed or not sh.default:
        if not sh.default:
            down.notes = [f"Downside from your answers: the downturn runs {', '.join(map(str, sh.years)) or 'no year'}"
                          f" at {sh.depth:.2f}× CREDIT's XPO depth; recovery: "
                          + {"base": "back to base-case growth", "catch1": "back to the base case's level within a "
                                                                          "year",
                             "catch2": "back to the base case's level within two years",
                             "slow": "half the base case's growth for two years"}[sh.recovery] + "."]
        B.compute(down)
    return changed


def _recover(vals: dict, base: dict, sh: Shape, years: list) -> dict:
    if not sh.years:
        return vals
    after = [y for y in years if y > sh.years[-1]]
    if not after or sh.recovery == "base":
        return vals
    out = dict(vals)
    if sh.recovery == "slow":
        for y in after[:2]:
            out[y] = base[y] / 2
        return out
    n = 1 if sh.recovery == "catch1" else 2
    k = len(after[:n])                                  # the projection may end before the recovery does
    span = [y for y in years if y <= after[k - 1]]
    lvl_base = math.prod(1 + base[y] for y in span)
    lvl_down = math.prod(1 + out[y] for y in span if y not in after[:n])
    gap = (lvl_base / lvl_down) ** (k / n) if lvl_down > 0 else 1.0    # only the part of the gap these years close
    r = gap ** (1 / k) - 1 if lvl_down > 0 else base[after[0]]
    for y in after[:n]:
        out[y] = r
    return out


def apply_costs(c, qs: list, answers: dict) -> list:
    by = _by_target(qs, "cost", BASE)
    changed = []
    for s in c.segments:
        for i in s.inputs:
            q = by.get(i.key)
            got = resolve(q, answers.get(q.id)) if q else None
            if got:
                _set(i, got[0], got[1], c.projected)
                changed.append(i.key)
    return changed


def downside_costs(down_c, base_c, qs: list, answers: dict) -> list:
    """Downside answers onto the Cost build's downside (made from the answered base case); also moves the fixed-cost
    deleverage to the downturn's years."""
    sh = shape(qs, answers, down_c.projected)
    by = _by_target(qs, "cost", DOWN)
    bases = {i.key: i for s in base_c.segments for i in s.inputs}
    ys = list(down_c.projected)
    changed = []
    for s in down_c.segments:
        for i in s.inputs:
            q = by.get(i.key)
            got = resolve(q, answers.get(q.id)) if q else None
            bi = bases.get(i.key)
            role = _cost_kind(i)
            if role == "deleverage":
                if got or not sh.default:
                    peak = next(iter(got[0].values())) if got else 0.01
                    why = got[1] if got else "CREDIT's XPO steps, moved to your downturn's years."
                    for y in ys:
                        i.values[y] = 0.0
                        i.reasons[y] = "No fixed-cost deleverage outside the downturn."
                    for y, w in zip(sh.years, sh.weights):
                        i.values[y] = peak * w
                        i.reasons[y] = "Downside, the downturn: " + why
                    after = [y for y in ys if sh.years and y > sh.years[-1]]
                    if after and (not got or peak):
                        i.values[after[0]] = peak * 0.25
                        i.reasons[after[0]] = "Recovery: the last of it (a quarter of the trough)."
                    changed.append(i.key)
                continue
            if not got or bi is None:
                continue
            v = next(iter(got[0].values()), None) if got[0] else None
            pick = (answers.get(q.id) or {}).get("pick")
            if role == "wage":
                for y in sh.years:
                    b = bi.values[y]
                    i.values[y] = (b - 0.01 if pick == "less1" else b * 0.5 if pick == "half" else
                                   0.0 if pick == "freeze" else b + (v or 0.0) if pick == OTHER else b)
                    i.reasons[y] = "Downside, the downturn: " + got[1]
            elif role == "productivity":
                k = 0.5 if pick == "half" else 1.0 if pick == "same" else (v if v is not None else 0.0)
                for y in ys[1:]:
                    i.values[y] = bi.values[y] * k
                    i.reasons[y] = "Downside: " + got[1]
            elif role == "flex":
                for y in ys:
                    i.values[y] = v
                    i.reasons[y] = "Downside: " + got[1]
            elif role == "cost_share":
                for y, w in zip(sh.years, sh.weights):
                    b = bi.values[y]
                    if isinstance(v, (list, tuple)) and v and v[0] == "level":
                        i.values[y] = b + (v[1] - b) * w
                    else:
                        i.values[y] = b + (v or 0.0) * w
                    i.reasons[y] = "Downside, the downturn: " + got[1]
            else:
                for y in sh.years:
                    if v is not None:
                        i.values[y] = v
                        i.reasons[y] = "Downside, the downturn: " + got[1]
            i.why = "Downside case. Projection building: " + got[1]
            changed.append(i.key)
    return changed


def apply_model(b, qs: list, answers: dict) -> list:
    """Base answers onto the Full model export's assumptions (engine/model_build.Build.assumptions)."""
    changed = []
    for q in qs:
        if q.case != BASE:
            continue
        for where, key in q.targets:
            if where == "model_rev" and getattr(b, "segments", None):
                got = resolve(q, answers.get(q.id))
                if got:
                    name, vals, g = b.segments[0]
                    b.segments[0] = (name, vals, [got[0].get(y, g[k]) for k, y in enumerate(q.years)])
                    b.segment_why = "Projection building: " + got[1].rstrip(".")
                    changed.append("rev_total")
                continue
            if where != "model" or key not in b.assumptions:
                continue
            got = resolve(q, answers.get(q.id))
            if not got:
                continue
            sign = MODEL_Q.get(key, (None, None, None, None, 1))[4]
            a = b.assumptions[key]
            ys = q.years
            a.values = [sign * got[0].get(y, got[0].get(ys[0])) for y in ys]
            a.why = "Projection building: " + got[1].rstrip(".")
            a.answered = True
            changed.append(key)
    return changed


def weak_case(b, qs: list, answers: dict) -> dict:
    """The Downside answers for the export's cash items, as multipliers of the Base case by year: {"capex": [k, ...],
    "buybacks": [k, ...]} (1 outside the downturn), for the Weak case of the Full model export."""
    ys = [b.last_year + k for k in range(1, 6)]
    sh = shape(qs, answers, ys)
    out = {}
    for q in qs:
        if q.case != DOWN or not q.id.startswith("model|down|"):
            continue
        key = q.targets[0][1]
        if q.id == "model|down|rev_total" and getattr(b, "segments", None):
            got = resolve(q, answers.get(q.id))
            trough = next(iter((got[0] if got else q.decide.values).values()))
            if not got:
                trough *= sh.depth                       # the depth answer scales the app's own trough
            base_g = dict(zip(ys, b.segments[0][2]))
            w = dict(zip(sh.years, sh.weights))
            out["rev"] = [round((trough - base_g[y]) * w[y], 6) if y in w else 0.0 for y in ys]
            continue
        if key not in ("capex", "buybacks") or key not in b.assumptions:
            continue
        got = resolve(q, answers.get(q.id))
        vals = got[0] if got else q.decide.values
        if not vals:
            continue
        k = next(iter(vals.values()))
        out[key] = [k if y in sh.years else 1.0 for y in ys]
    return out


def apply_fitted(fit, qs: list, answers: dict) -> list:
    changed = []
    items = {i.key: i for i in fit.is_items + fit.bs_items}
    for q in qs:
        if q.case != BASE:
            continue
        for where, key in q.targets:
            if where != "fit" or key not in items:
                continue
            got = resolve(q, answers.get(q.id))
            if not got:
                continue
            i = items[key]
            v = sum(got[0].values()) / len(got[0])
            if i.way == "grow_revenue" and q.kind == SHARE:       # its own share of revenue: a driver row
                i.way = "pct_revenue"
            elif i.way == "flat" and q.kind == GROWTH:            # its own growth: a driver row
                i.way = "grow_rate"
            if q.kind == SHARE and i.way == "pct_revenue":
                v = math.copysign(v, i.value) if i.value else v
            elif q.kind == MONEY:
                v = v * 1000.0
            i.value = v
            i.why = "Projection building: " + got[1].rstrip(".")
            i.answered = True
            changed.append(key)
    return changed


def explanations(qs: list, answers: dict) -> list:
    """[(section, question, answer shown, reason)] for every answered question (Projection Explanations)."""
    out = []
    for q in qs:
        ans = answers.get(q.id)
        if not ans or not ans.get("pick"):
            continue
        got = resolve(q, ans)
        if got:
            out.append((q.section, q.text, show_values(q, got[0]) if q.kind not in (CHOICE,) else "", got[1]))
        else:
            out.append((q.section, q.text, DECIDE_LABEL, q.decide.why))
    return out
