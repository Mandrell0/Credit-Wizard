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
TOTAL_REV = "Total revenue"
MARGIN = "Costs and margins"
INVEST = "Capex, D&A and tax"
PAYOUTS = "Dividends and buybacks"
DEBT = "Debt and cash"
WORKING = "Working capital and other balance sheet lines"
SMALL_LINES = "Small lines (each under 1% of revenue)"
SMALL_SHARE = 0.01                            # a line this small, as a share of revenue, is asked last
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
    old: bool = False                # no longer offered; kept so an answer saved with it still works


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
    retired: list = field(default_factory=list)   # options no longer offered; answers saved with one still count
    matters: str = ""                  # what a step on it moves, in dollars (engine/question_pick.py)

    def __post_init__(self):
        old = [o for o in self.options if o.old]
        self.options, dropped = _tidy([o for o in self.options if not o.old], self.kind, self.years, self.unit)
        self.retired = self.retired + old + dropped
        lo, hi = self.band                            # every option offered counts as realistic for "Other" too
        nums = [v for o in self.options for v in o.values.values() if isinstance(v, (int, float))
                and not (self.kind == GROWTH and abs(v) > 0.5)]       # but nobody plans on 330% a year
        if self.kind == GROWTH:
            lo, hi = lo if lo is None else max(lo, -0.6), hi if hi is None else min(hi, 0.5)
        if nums and self.kind != CHOICE:
            self.band = (None if lo is None else min(lo, *nums, lo), None if hi is None else max(hi, *nums, hi))

    def option(self, oid: str) -> Optional[Option]:
        return next((o for o in self.options + self.retired if o.id == oid), None)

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
    if kind == MONEY and "thousand" in (unit or ""):
        return _money(v)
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
    """Stop offering options that give the same numbers as one before them (the first label wins)."""
    seen, out = [], []
    for o in options:
        sig = tuple(round(v, 5) if isinstance(v, (int, float)) else repr(v)
                    for v in (o.values[y] for y in sorted(o.values))) if o.values else (o.id,)
        if o.id != DECIDE and not o.id.startswith("guide_") and sig in seen and o.values:
            o.old = True
        elif not o.old:
            seen.append(sig)
        out.append(o)
    return out


def _tidy(options: list, kind: str, years: list, unit: str) -> tuple:
    """(options offered, options dropped). Dropped: one that shows the same numbers as an option before it, and days
    below zero."""
    keep, dropped, seen = [], [], set()
    for o in options:
        nums = [o.values[y] for y in sorted(o.values)]
        if o.id != DECIDE and nums and all(isinstance(v, (int, float)) for v in nums) and kind != CHOICE:
            sig = tuple(show(kind, v, unit) for v in nums)
            if (sig in seen and not o.id.startswith("guide_")) or (kind == DAYS and min(nums) < 0):
                dropped.append(o)
                continue
            seen.add(sig)
        elif o.id == DECIDE and len(nums) == len(years) > 1 and all(isinstance(v, (int, float)) for v in nums):
            seen.add(tuple(show(kind, v, unit) for v in nums))
        keep.append(o)
    return keep, dropped


def _money(thousands: float) -> str:
    """$000s as '$620mm' (or '$1.2bn')."""
    m = thousands / 1000.0
    return f"-{_money(-thousands)}" if m < 0 else f"${m / 1000:,.1f}bn" if m >= 1000 else \
        f"${m:,.0f}mm" if m >= 10 or m == 0 else f"${m:,.1f}mm"


def _in_dollars(options: list, base: Optional[float], what: str) -> None:
    """Adds what a share comes to in dollars to each option's label ("4.3% (about $560mm a year)")."""
    for o in options:
        vs = [v for v in o.values.values() if isinstance(v, (int, float))]
        if base and vs and max(vs) - min(vs) < 1e-9 and vs[0]:
            o.label += f" (about {_money(abs(vs[0] * base))}{what})"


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
              "management sees now (tonnage, shipments, production, units); the industry's demand data on "
              "FRED; peers' calls for the same trend.",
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
    "unit_cost": "The 10-K's MD&A for why the cost of each unit moved (materials, labor, tariffs, mix); supplier "
                 "contracts and commodity prices; whether the price per unit is keeping up with it.",
    "overhead": "The 10-K's MD&A for why overhead moved (pay, systems, deals, savings programs); management's cost targets on calls; "
                "pay-rise announcements.",
    "follow": "How overhead moved in years when volume jumped or fell (the 10-K's MD&A); which parts are fixed (head office, systems) "
              "and which grow with sales (commissions, support staff).",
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
                     (3, "3 years (a long industry recession)"), (4, "4 years (a long slump)")):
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
    if i.slot:                                       # one of the four numbers (engine/deep_build.py)
        return "volume" if i.slot in ("size", "busy") else "price"
    n, unit = (i.name or "").lower(), (i.unit or "").lower()
    if i.key.endswith("|factor") or "working days" in n or "days" in unit:
        return "days"
    if i.pct and "surcharge" in n:
        return "surcharge"
    if i.mode == B.GROWTH and ("dollars" in unit or "united " in n and not B.PRICE_WORDS.search(n)):
        return "piece"                               # "United Kingdom" isn't a count of units
    if B.PRICE_WORDS.search(n) or "price" in n:
        return "price"
    if B._is_count(n.split("|")[-1]) or B.ADJUSTABLE.search(n):
        return "volume" if not B.NOT_A_COUNT.search(n) else "mix"
    if B.NOT_A_COUNT.search(n):
        return "mix"
    if i.mode == B.GROWTH and unit and unit not in ("$", "%") and "$" not in unit:
        return "volume"                              # "Buses sold (buses)"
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


STEADY = (-0.03, 0.08)      # long-run growth outside this range is deals, price spikes or a rebound, not a trend


def _growth_options(i, years: list, app: dict = None) -> tuple:
    """app: the app's own path {year: growth}. When the long-run average isn't a trend to extend (STEADY), "faster" and
    "slower" are measured from the app's path instead of from the average."""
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
    odd = bool(app) and not STEADY[0] <= ref <= STEADY[1]
    for d in (0.02, 0.01, -0.01, -0.02) if odd and not _extends(app) else ():
        out.append(Option(f"app{d:+.2f}", f"{abs(d) * 100:.0f} point{'s' if abs(d) >= 0.015 else ''} a year "
                                          f"{'faster' if d > 0 else 'slower'} than Credit Wizard's path",
                          {y: _r(app[y] + d) for y in years}, f"{abs(d) * 100:.0f} point(s) a year "
                          f"{'faster' if d > 0 else 'slower'} than Credit Wizard's own path."))
    if odd:
        top = max(-0.12, min(0.12, ref))              # the same cap and landing point as the total-revenue projection
        n = len(years)
        vals = {y: _r(top + (0.03 - top) * k / max(1, n - 1)) for k, y in enumerate(years)}
        if any(abs(vals[y] - (app or {}).get(y, 9)) > 0.002 for y in years):
            out.append(Option("ease", f"Eases to 3% a year by {years[-1]} (about long-run growth of the economy), from "
                                      f"{pct(top)}", vals, f"Starts at {pct(top)} and eases to 3% a year by {years[-1]}."))
    for d in (0.02, 0.01, -0.01, -0.02):
        v = ref + d
        word = "Faster" if d > 0 else "Slower"
        out.append(Option(f"ref{d:+.2f}", f"{word} than its history by {abs(d) * 100:.0f} point{'s' if abs(d) >= 0.015 else ''}"
                                          f": {pct(v)} a year", _flat(years, _r(v)),
                          f"{word} than its history ({pct(ref)}) by {abs(d) * 100:.0f} point(s): {pct(v)} a year.",
                          old=odd))
    if last is not None and c_all is not None and abs(last - c_all) > 0.005:
        n = len(years)
        vals = {y: _r(last + (c_all - last) * (k + 1) / n) for k, y in enumerate(years)}
        out.append(Option("fade", f"Fades from last year's {pct(last)} to its average {pct(c_all)}", vals,
                          f"Fades from last year's growth ({pct(last)}) to its long-run average ({pct(c_all)})."))
    out.append(Option("flat", "Flat: 0% a year", _flat(years, 0.0), "Held flat (0% growth)."))
    return out, {"history": ref, "last": last, "median": med}


def _jumpy(yoy: dict) -> str:
    """A warning when past growth holds years that shouldn't be extended."""
    big = [str(y) for y, v in sorted(yoy.items()) if abs(v) > 0.15]
    return (f"It moved more than 15% in {', '.join(big)}: find out why (an acquisition or sale, a price spike, a rebound) "
            "before extending its average.") if big else ""


def _extends(values: dict) -> str:
    """A warning when the app's own path is a growth rate no business keeps up for five years."""
    v = max(values.values(), key=abs, default=0.0)
    return (f"Credit Wizard's number extends the average of a few 10-K years: {pct(v)} a year can't last. Pick an "
            "easing path, or your own numbers. ") if abs(v) > 0.15 and len(set(values.values())) == 1 else ""


def _step(level: float) -> float:
    """A step that fits the line: half a point for a cost near 10% of revenue or more, less for a small one."""
    a = abs(level or 0.0)
    return 0.005 if a >= 0.08 else 0.0025 if a >= 0.03 else 0.001 if a >= 0.01 else 0.0005


def _pts(v: float) -> str:
    return f"{abs(v) * 100:.2f}".rstrip("0").rstrip(".")


def _level_options(i, years: list, kind: str) -> list:
    hist = {y: v for y, v in i.history.items() if v is not None and (not i.usual or y in i.usual)}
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
            if kind == SHARE and last >= 0:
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
    "piece": "How fast will {name} grow each year?",
}


def revenue_questions(a, guides: list = None, down=None) -> list:
    qs = []
    ys = list(a.projected)
    for s in a.segments:
        sec = f"Revenue: {s.name}"
        for i in s.inputs:
            if i.follows:                        # a business bought this year moves with its segment
                continue
            role = _role(i)
            kind = GROWTH if i.mode == B.GROWTH else (SHARE if i.pct else DAYS if role == "days" else SHARE)
            decide = Option(DECIDE, f"{DECIDE_LABEL}: {show_values_kind(kind, i.values, ys)}", dict(i.values),
                            "The app's own projection: " + B.summary(i), i.source)
            if i.mode == B.GROWTH:
                opts, refs = _growth_options(i, ys, dict(i.values))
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
            name = i.name[0].lower() + i.name[1:] if role != "piece" else i.name
            whole = role == "piece" and i.name.lower() in ("revenue", s.name.lower())   # the segment as one line
            if role == "piece" and not re.search(r"revenues?$|sales$", name, re.I):
                name += " revenue"
            text = "How fast will its revenue grow each year?" if whole else ROLE_TEXT.get(role, "Where will {name} move each year?").format(
                name=name, name_short=re.sub(r" as a share of revenue before it", "", i.name.lower()))
            text = text[0].upper() + text[1:]
            qs.append(Question(f"rev|base|{i.key}", BASE, sec, f"{s.name}: {text}", RESEARCH[role], kind, ys,
                               _dedupe([decide] + opts), hist, [("rev", i.key)], band, refs, a.units,
                               note=((_extends(i.values) + _jumpy(hist)).strip() if kind == GROWTH else "") or (
                                     "Worked out from the 10-K (revenue ÷ the other drivers), so it absorbs anything "
                                     "the drivers miss." if i.worked_out else "")))
            if i.slot in ("size", "lift"):
                pass                             # level in a downturn: busy and the price take it
            elif i.mode == B.GROWTH:
                qs.append(_down_growth_q(a, s, i, role, down))
            elif role in ("surcharge",) or (kind == SHARE and i.history):
                qs.append(_down_level_q(s, i, kind, ys))
    return qs


def _worst(i) -> tuple:
    yoy = _yoy(i.whole or i.history)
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
    opts, old = [decide], []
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
                # a line that never fell has no worst year to scale: those choices only stay for old answers
                (old if w > B.MIN_FALL and oid != "flat" else opts).append(
                    Option(oid, "It holds flat (0%)" if oid == "flat" else f"{words}: {pct(v)} at the worst point",
                           {ys[0]: _r(v)}, words + "."))
            for v in ((-0.02,) if w > B.MIN_FALL else ()) + (-0.05, -0.10, -0.15, -0.20):
                opts.append(Option(f"fall{int(-v * 100)}", f"Falls {int(-v * 100)}% at the worst point",
                                   {ys[0]: v}, f"Falls {int(-v * 100)}% at the worst point of the downturn."))
    whole = role == "piece" and i.name.lower() in ("revenue", s.name.lower())
    piece = "its revenue" if whole else i.name if re.search(r"revenues?$|sales$", i.name, re.I) else i.name + " revenue"
    text = (f"{s.name}: in the downturn, how much does {i.name[0].lower() + i.name[1:] if role != 'piece' else piece} "
            f"{'grow (or fall)' if price else 'fall'} in the worst year?")
    yoy = list(_yoy(i.history).values())
    return Question(f"rev|down|{i.key}", DOWN, sec, text, RESEARCH[role], GROWTH, ys, _dedupe(opts),
                    _yoy(i.history), [("rev", i.key)], _band(GROWTH, yoy + [0.0], 0.10),
                    {"worst": w, "history": _cagr(i.history), "app": trough_app}, a.units,
                    note=("It never fell more than 1% in these 10-Ks, so there is no bad year to copy: look at 2009 and "
                          "2020, for this company or its peers. " if w is not None and w > B.MIN_FALL and not price
                          else "") + "The other downturn years are set from this one and the downturn's shape (the "
                                     "economy questions).", retired=old)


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
    if k.endswith("|unit"):
        return "unit_cost"
    if k.endswith("|infl"):
        return "overhead"
    if k.endswith("|follow"):
        return "follow"
    if k.endswith("|deleverage"):
        return "deleverage"
    if k.endswith("|fuel"):
        return "fuel_price"
    return "cost_flat"


def cost_questions(c, down_c=None, wage_trend: Optional[float] = None) -> list:
    qs = []
    ys = list(c.projected)
    for s in c.segments:
        sec = f"Costs: {s.name}"
        for i in s.inputs:
            role = _cost_kind(i)
            if role in ("deleverage", "fuel_price"):       # a market price: changed in the Cost Build, not asked
                continue
            line = i.key.split("|")[2] if i.key.count("|") >= 2 else i.name
            if role == "cost_flat":
                kind = MONEY
            else:
                kind = GROWTH if role in ("unit_cost", "overhead") else SHARE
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
            elif role == "unit_cost":
                text = f"{s.name}: how much will {line.lower()} per unit sold rise each year?"
                h = {y: v for y, v in i.history.items() if v is not None}
                if h:
                    med, last = _median(list(h.values())), h[max(h)]
                    opts += [Option("last", f"As fast as in {max(h)}: {pct(last)} a year", _flat(ys, _r(last)),
                                    f"As fast as in {max(h)} ({pct(last)} a year)."),
                             Option("median", f"Its typical year: {pct(med)}", _flat(ys, _r(med)), f"Its typical year ({pct(med)}).")]
                    refs.update({"history": med, "last": last})
                for v in (0.0, 0.02, 0.03, 0.04, 0.05):
                    opts.append(Option(f"u{v}", f"{pct(v)} a year" + (" (savings cancel inflation)" if not v else ""),
                                       _flat(ys, v), f"Cost per unit rising {pct(v)} a year."))
                band = _band(GROWTH, list(h.values()) + [0.0, 0.05], 0.03)
            elif role == "overhead":
                text = f"{s.name}: how fast will {line.lower()} rise with inflation each year, before any volume growth?"
                for v in (0.0, 0.02, 0.03, 0.04, 0.05):
                    opts.append(Option(f"o{v}", f"{pct(v)} a year" + (" (savings cancel inflation)" if not v else ""),
                                       _flat(ys, v), f"Overhead inflation of {pct(v)} a year."))
                band = (-0.10, 0.12)
            elif role == "follow":
                text = f"{s.name}: how much of {line.lower()} moves with volume?"
                for v, words in ((0.0, "0%: all of it is fixed"), (0.25, "25%: most of it is fixed"), (0.5, "50%: half"),
                                 (0.75, "75%: most of it moves with volume"), (1.0, "100%: it moves as fast as volume")):
                    opts.append(Option(f"v{v}", words, _flat(ys, v), f"{pct(v, 0)} of it moves with volume."))
                band = (0.0, 1.0)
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
                    st = _step(last)
                    for d in (-st, st):
                        vals = {y: _r(max(0.0, last + d * (k + 1)) if last >= 0 else last + d * (k + 1))
                                for k, y in enumerate(ys)}
                        w_ = ("Improves" if d < 0 else "Worsens") + (
                            " by half a point a year" if st == 0.005 else f" by {_pts(d)} points a year")
                        opts.append(Option(f"step{d:+.3f}" if st == 0.005 else f"step{d:+.4f}", f"{w_} from {pct(last)}",
                                           vals, f"{'Falls' if d < 0 else 'Rises'} by {_pts(d)} points of revenue a "
                                                 f"year from {pct(last)}."))
                    for d in (-0.005, 0.005) if st != 0.005 else ():
                        opts.append(Option(f"step{d:+.3f}", f"{'Improves' if d < 0 else 'Worsens'} by half a point a year "
                                           f"from {pct(last)}", {y: _r(max(0.0, last + d * (k + 1)))
                                                                 for k, y in enumerate(ys)},
                                           f"{'Falls' if d < 0 else 'Rises'} by 0.5 points of revenue a year from "
                                           f"{pct(last)}.", old=True))
                big = max((abs(x) for x in hv), default=0.0)
                band = _band(SHARE, hv, max(4 * _step(big), 0.25 * big))
                if hv and min(hv) >= 0:
                    band = (max(0.0, band[0]), band[1])
                if s.revenue:
                    ly = max(y for y in s.revenue if y in c.actual) if any(y in c.actual for y in s.revenue) else None
                    if ly and s.revenue.get(ly):
                        refs["per"] = (s.revenue[ly] * _unit_dollars(c.units), f"{s.name}'s {ly} revenue")
                        _in_dollars([decide] + opts, refs["per"][0] / 1000.0, f" on {ly} revenue")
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
                                       "Last year's amount growing 3% a year with inflation."))
                    opts.append(Option("zero", "Zero: it doesn't repeat", _flat(ys, 0.0), "Projected at zero: it "
                                                                                          "doesn't repeat."))
                    span = max(abs(x) for x in hv) or 1.0
                    band = (min(hv) - span, max(hv) + span)
            qs.append(Question(f"cost|base|{i.key}", BASE, sec, text, RESEARCH[role], kind, ys,
                               _dedupe([decide] + opts), hist, [("cost", i.key)], band, refs, c.units))
            dq = _down_cost_q(s, i, role, line, kind, ys)
            if dq:
                qs.append(dq)
        if any(_cost_kind(i) not in ("cost_flat", "unit_cost", "overhead", "follow") for i in s.inputs):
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
        now = i.history.get(max(i.history)) if i.history else None
        st = _step(now if now is not None else 0.1)
        now_t = f" (it was {pct(now)} last year)" if now is not None else ""
        for d in (st, 2 * st, 4 * st):
            opts.append(Option(f"up{_r(d)}", f"{_pts(d)} point{'' if _pts(d) == '1' else 's'} of revenue higher at the trough", {ys[0]: _r(d)},
                               f"{_pts(d)} point{'' if _pts(d) == '1' else 's'} of revenue higher at the downturn's trough."))
        low_w = "Half a point" if st == 0.005 else f"{_pts(st)} points"
        opts.append(Option(f"down{_r(st)}", f"{low_w} lower (it is cut in a downturn)", {ys[0]: -_r(st)},
                           f"{low_w} of revenue lower: cut in a downturn."))
        have = {o.id for o in opts}
        for oid, d in (("up0.005", 0.005), ("up0.01", 0.01), ("up0.02", 0.02), ("down0.005", -0.005)):
            if oid not in have:
                opts.append(Option(oid, f"{_pts(d)} points of revenue {'higher' if d > 0 else 'lower'} at the trough",
                                   {ys[0]: d}, f"{_pts(d)} points of revenue {'higher' if d > 0 else 'lower'} at the "
                                               "downturn's trough.", old=True))
        if hv:
            hi = max(hv.values())
            opts.append(Option("high", f"Back to its highest share in the 10-Ks ({pct(hi)}) at the trough",
                               {ys[0]: ("level", hi)}, f"At its highest share in the 10-Ks ({pct(hi)}) at the trough."))
        return Question(f"cost|down|{i.key}", DOWN, sec,
                        f"{s.name}: in the downturn, will {line.lower()} take a bigger share of revenue?{now_t}",
                        RESEARCH["cost_share"], SHARE, ys, opts, hv, [("cost", i.key)], (-10 * st, 20 * st),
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
    "min_cash": ("How much cash will the company always keep on hand (below it, the revolver is drawn)?", "cash", MONEY,
                 (0.0, None), 1),
    "debt_rate": ("What interest rate will the company pay on its debt?", "debt", SHARE, (0.0, 0.15), 1),
    "issuance": ("After refinancing what comes due, how much will total debt grow or shrink each year?", "debt", SHARE,
                 (-0.25, 0.25), 1),
}
MODEL_PART = {"capex": INVEST, "dep_capex": INVEST, "other_da": INVEST, "tax": INVEST, "payout": PAYOUTS,
              "buybacks": PAYOUTS, "dso": WORKING, "dio": WORKING, "dpo": WORKING, "min_cash": DEBT, "debt_rate": DEBT,
              "issuance": DEBT}
PARTS = (TOTAL_REV, MARGIN, INVEST, PAYOUTS, DEBT, WORKING, SMALL_LINES)
MODEL_GUIDES = {"capex": ("capex_pct_revenue", "capex"), "tax": ("tax_rate",), "debt_rate": ("interest_expense",)}


def model_questions(b, guides: list = None, fit=None) -> list:
    """The Full model export's own assumptions (engine/model_build.Build.assumptions) and every fitted line."""
    if b is None:
        return []
    ys = [b.last_year + k for k in range(1, 6)]
    A = b.assumptions
    qs = []
    fitted_has = {"tax", "dso", "dio", "dpo"} if fit is not None else set()   # asked on the fitted lines instead
    if fit is not None and not any(i.tag == "gwi" and any(m.role == "intangibles" for m, _ in i.group.members)
                                   for i in fit.bs_items if i.group):
        fitted_has.add("other_da")                   # no intangibles to amortize: the answer would change nothing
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
        note = ""
        if key == "issuance":                        # the model's number is new debt before repayments: ask the net
            vals = _flat(ys, 0.0)
            due = [(y, v) for y, v in zip(ys, a.values) if v and v >= 0.05]
            note = "0% means every maturity is refinanced and total debt stays the same." + (
                " Coming due: " + ", ".join(f"{pct(v, 0)} of long-term debt in {y}" for y, v in due) + "." if due else "")
        unit = "thousands of US dollars" if kind == MONEY else ""
        decide = Option(DECIDE, f"{DECIDE_LABEL}: " + show_values(Question("", BASE, "", "", "", kind, ys, [], unit=unit), vals).replace(
            " a year", ""), vals, a.why[0].upper() + a.why[1:] + ".")
        opts = _model_guides(key, b, guides, ys) + _model_options(key, b, vals, ys, kind)
        hist = _model_history(key, b)
        refs = {"app": next(iter(vals.values()), None), **_guide_refs(opts)}
        hv = [v for v in hist.values() if v is not None]
        if hv:
            refs.update({"history": sum(hv) / len(hv), "last": hist[max(hist)], "high": max(hv), "low": min(hv)})
            pad = 0.25 * max(abs(x) for x in hv + [refs["app"] or 0.0]) or 0.05
            if key in ("payout", "buybacks"):          # a start, or a year above all of net income, is realistic
                pad = max(pad, 0.5)
            elif key == "min_cash":
                pad = max(hv)
            elif key == "debt_rate":
                pad = 0.03
            elif key == "tax":
                hv = [min(0.5, max(0.0, v)) for v in hv]
        if hv and key != "issuance":
            band = (max(band[0], min(hv) - pad) if band[0] is not None else min(hv) - pad,
                    max(hv + [refs["app"] or 0.0]) + pad)
        per = _model_per(key, b)
        if per:
            refs["per"] = per                          # (dollars, what they are), as on the cost questions
            if key in ("capex", "payout", "buybacks", "issuance"):
                _in_dollars([decide] + opts, per[0] / 1000.0, " a year")
        if key == "debt_rate" and vals[ys[0]] > 0.11:
            note = ("Interest ÷ debt looks too high to be the bonds' own rate: the interest line may include leases or "
                    "financing obligations. Use the coupons in the 10-K's debt note.")
        if key in ("payout", "buybacks") and len(hist) < len(b.years):
            note = (f"Years with a loss are left out ({len(b.years) - len(hist)} of {len(b.years)}): payouts can't be "
                    "measured against a loss.")
        part = SMALL_LINES if key == "other_da" and max(hv + list(vals.values()), default=0) < SMALL_SHARE else \
            MODEL_PART[key]
        qs.append(Question(f"model|base|{key}", BASE, part, text, RESEARCH[res], kind, ys, _dedupe([decide] + opts),
                           hist, [("model", key)], band, refs, unit, note))
    qs += _model_revenue(b, ys)
    qs += _model_down(b, ys)
    if fit is not None:
        qs += fitted_questions(fit, ys)
    at = {name: n for n, name in enumerate(PARTS)}
    return sorted(qs, key=lambda q: at.get(q.section, len(PARTS)))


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


DAYS_OF = {"dso": ("receivables", "revenue"), "dio": ("inventory", "cogs"), "dpo": ("payables", "cogs")}


def _day_steps(v0: float) -> tuple:
    """Steps that make sense for the balance: 2 and 5 days around 60 days, a day around 5, 20 around 200."""
    for top, steps in ((8, (1, 2)), (25, (2, 5)), (90, (5, 10)), (float("inf"), (10, 20))):
        if v0 < top:
            return steps


def _old_days(v0: float, ys: list, steps: tuple) -> list:
    return [Option(f"d{d:+d}", f"{abs(d)} days {'longer' if d > 0 else 'shorter'}: {max(0.0, v0 + d):,.1f} days",
                   _flat(ys, _r(max(0.0, v0 + d))), f"{abs(d)} days {'longer' if d > 0 else 'shorter'}.", old=True)
            for d in steps if abs(d) not in _day_steps(v0)]


def _model_history(key, b) -> dict:
    from engine.model_build import _cols
    h, cols = b.hist, _cols(b.years)                    # the template's history columns, oldest first
    yr = {c: int(e[:4]) for c, e in zip(cols, b.years)}
    rev = h.get("revenue", {})
    out = {}
    debt = {c: sum(h.get(k, {}).get(c, 0.0) for k in ("st_debt", "lt_debt", "revolver")) for c in cols}
    for p, c in zip([None] + cols, cols):
        if key == "min_cash" and h.get("cash", {}).get(c):
            out[yr[c]] = h["cash"][c]
        elif key == "debt_rate" and p and debt[p] and debt[c] and h.get("int_expense", {}).get(c):
            out[yr[c]] = -h["int_expense"][c] / ((debt[p] + debt[c]) / 2)
        elif key == "issuance" and p and debt[p] and debt[c]:
            out[yr[c]] = debt[c] / debt[p] - 1
        elif key in DAYS_OF and p:
            num, den = (h.get(x, {}) for x in DAYS_OF[key])
            if den.get(c) and c in num and p in num:
                out[yr[c]] = 365 * (num[c] + num[p]) / 2 / abs(den[c])
    if key in ("min_cash", "debt_rate", "issuance") or key in DAYS_OF:
        return out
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
    if hist and key not in ("min_cash", "issuance"):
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
    if key == "tax":                                  # a one-off benefit or charge isn't a rate to project
        out = [o for o in out if 0.0 <= o.values[ys[0]] <= 0.5]
    if key in ("payout", "buybacks"):
        out += [Option("zero", "None (0%)", _flat(ys, 0.0), "None."),
                Option("more25", f"A quarter more than the app's {pct(v0)}: {pct(v0 * 1.25)}",
                       _flat(ys, _r(v0 * 1.25)), "A quarter more than recent years."),
                Option("less50", f"Half the app's {pct(v0)}: {pct(v0 * 0.5)}", _flat(ys, _r(v0 * 0.5)),
                       "Half of recent years.")] if v0 else [
                Option(f"start{k}", f"{k}% of net income", _flat(ys, k / 100), f"{k}% of net income.")
                for k in (10, 25, 50)]
        if key == "buybacks":
            out.append(Option("ramp", "Rising: 25% of net income growing to 75% by the last year",
                              {y: _r(0.25 + 0.5 * k / max(1, len(ys) - 1)) for k, y in enumerate(ys)},
                              "Buybacks rising from 25% to 75% of net income."))
    elif key in ("dso", "dio", "dpo"):
        out += [Option(f"d{d:+d}", f"{abs(d)} day{'s' if abs(d) != 1 else ''} {'longer' if d > 0 else 'shorter'}: {v0 + d:,.1f} days",
                       _flat(ys, _r(v0 + d)), f"{abs(d)} days {'longer' if d > 0 else 'shorter'} than recent years.")
                for d in sorted((-_day_steps(v0)[1], -_day_steps(v0)[0]) + _day_steps(v0))]
        out += _old_days(v0, ys, (-5, -2, 2, 5))
    elif key == "tax":
        out += [Option("t21", "The US federal rate plus state taxes: 25%", _flat(ys, 0.25), "25% (21% federal plus "
                                                                                            "state)."),
                Option("t21f", "The US federal rate alone: 21%", _flat(ys, 0.21), "21%, the US federal rate.")]
    elif key == "debt_rate":
        out += [Option(f"r{d:+.3f}", f"{abs(d) * 100:.1f} points {'higher' if d > 0 else 'lower'}: {pct(v0 + d, 2)}",
                       _flat(ys, _r(v0 + d)), f"{abs(d) * 100:.1f} points {'higher' if d > 0 else 'lower'} than the "
                                              "recent rate (refinancing at today's yields).")
                for d in (-0.01, -0.005, 0.005, 0.01, 0.02)]
        ylds = getattr(getattr(b, "outlook", None), "yields", None) or {}
        out += [Option(f"mkt_{r}", f"Today's average {r} bond yield (FRED, {ylds[r][0]}): {pct(ylds[r][1] / 100, 2)}",
                       _flat(ys, _r(ylds[r][1] / 100)), f"Refinanced at today's average {r} bond yield "
                                                        f"({pct(ylds[r][1] / 100, 2)}, {ylds[r][0]}).")
                for r in ("BB", "B") if ylds.get(r)]
    elif key == "issuance":
        out += [Option(f"i{d:+.2f}", ("Pays down " if d < 0 else "Adds ") + f"{abs(d) * 100:.0f}% of its debt a year",
                       _flat(ys, d), ("Pays down " if d < 0 else "Adds ") + f"{abs(d) * 100:.0f}% of its debt a year, "
                                                                           "after refinancing what comes due.")
                for d in (-0.10, -0.05, -0.02, 0.02, 0.05, 0.10)]
        out.append(Option("i+0.00", "Total debt stays the same", _flat(ys, 0.0), "Total debt stays the same.", old=True))
    elif key == "capex":
        out += [Option(f"cx{d:+.2f}", f"{abs(d):.0%} {'more' if d > 0 else 'less'} than Credit Wizard's number: "
                                      f"{pct(v0 * (1 + d))}", _flat(ys, _r(v0 * (1 + d))),
                       f"{abs(d):.0%} {'more' if d > 0 else 'less'} than recent years.")
                for d in (-0.25, -0.10, 0.10, 0.25)]
        out += [Option(f"c{d:+.3f}", f"{abs(d) * 100:.1f} points of revenue {'more' if d > 0 else 'less'}: "
                                     f"{pct(max(0.0, v0 + d))}", _flat(ys, _r(max(0.0, v0 + d))),
                       f"{abs(d) * 100:.1f} points of revenue {'more' if d > 0 else 'less'} than recent years.", old=True)
                for d in (-0.02, -0.01, 0.01, 0.02)]
    elif key == "min_cash":
        out += [Option(f"m{k}", f"{k:.0%} of Credit Wizard's number: {_money(v0 * k)}", _flat(ys, _r(v0 * k)),
                       f"{k:.0%} of the app's minimum cash.") for k in (0.5, 1.5, 2.0)]
        rev = b.hist.get("revenue", {}).get("H") or 0.0        # H: the last actual year
        if v0 < 0.01 * rev:                            # almost no cash on the last balance sheet: shares of it say little
            out += [Option(f"rev{k}", f"{k}% of last year's revenue: {_money(rev * k / 100)}", _flat(ys, _r(rev * k / 100)),
                           f"{k}% of last year's revenue.") for k in (1, 2, 5)]
        if hist:
            low = min(hist, key=hist.get)
            from engine.model_build import MIN_CASH          # a year-end balance of $956mm isn't what Open Text needs to run
            if hist[low] > MIN_CASH:
                out.append(Option("lowcash", f"The usual minimum: {_money(MIN_CASH)} (it has never held less than {_money(hist[low])})",
                                  _flat(ys, _r(MIN_CASH)), f"The usual minimum, {_money(MIN_CASH)}: its lowest year-end cash "
                                  f"({low}, {_money(hist[low])}) is far more than it needs to keep."))
            else:
                out.append(Option("lowcash", f"The least it has held at a year end ({low}): {_money(hist[low])}",
                                  _flat(ys, _r(hist[low])), f"Its lowest year-end cash ({low}, {_money(hist[low])})."))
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


MILD_FALL = 0.05       # a downturn in which revenue falls by less than this hardly differs from the base case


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
    opts, refs = _growth_options(SimpleNamespace(history=hist), ys, vals)
    decide = Option(DECIDE, f"{DECIDE_LABEL}: {show_values_kind(GROWTH, vals, ys)}", vals,
                    (getattr(b, "segment_why", "") or "The app's own growth").rstrip(".") + ".")
    yoy = _yoy(hist)
    worst = min(yoy.values()) if yoy else -0.05
    refs = {**refs, "app": vals[ys[0]]}
    qs = [Question("model|base|rev_total", BASE, TOTAL_REV, "How fast will the company's total revenue grow each year? "
                   "(read the 10-Ks in the first tab for a segment-by-segment build instead)", RESEARCH["volume"],
                   GROWTH, ys, _dedupe([decide] + opts), {y: v for y, v in yoy.items()}, [("model_rev", "total")],
                   (-0.25, 0.30), refs, note=_jumpy(yoy))]
    first = min(yoy) if yoy else ys[0]
    trough = min(worst, -MILD_FALL)
    own = getattr(b, "own_downturn", None)
    down = [Option(DECIDE, f"{DECIDE_LABEL}: repeats its own worst downturn, {own.peak} to {own.trough} (revenue "
                           f"{pct(-own.rev_fall)} in all, {pct(min(own.growth))} in the worst year)",
                   {ys[0]: _r(min(own.growth) * own.scale)}, f"The downturn repeats {own.text()}.")] if own else [Option(DECIDE, f"{DECIDE_LABEL}: " + (
        f"falls as much as its worst year since {first} ({pct(worst)})" if worst <= -MILD_FALL else
        f"falls {MILD_FALL:.0%}, because " + (
            f"its worst year since {first} ({pct(worst)}) is too mild to test the bond" if worst < 0 else
            f"revenue rose every year since {first} and a downturn needs a fall")), {ys[0]: _r(trough)},
                   "The trough repeats the worst year in the 10-Ks." if worst <= -MILD_FALL else
                   f"Revenue falls {MILD_FALL:.0%} at the trough: the 10-Ks show no real downturn to copy.")]
    long = {**_yoy(getattr(b, "rev_long", None) or {}), **yoy}        # back to about 2009
    falls = sorted((v, y) for y, v in long.items() if v < 0)
    old = [(v, y) for v, y in falls if y < first][:2]
    down += [Option(f"yr{y}", f"As bad as {y}: {pct(v)}", {ys[0]: _r(v)}, f"The trough repeats {y}, when revenue fell "
                                                                           f"{pct(-v)}.") for v, y in old]
    for f_ in (0.05, 0.10, 0.20, 0.30):
        down.append(Option(f"fall{int(f_ * 100)}", f"Falls {f_:.0%} in the worst year", {ys[0]: -f_},
                           f"Revenue falls {f_:.0%} in the worst year of the downturn."))
    down.append(Option("flat", "Flat in the worst year", {ys[0]: 0.0}, "Revenue flat in the worst year."))
    note = "" if not long else (
        f"Years revenue fell since {min(long)}: " + ", ".join(f"{y} ({pct(v)})" for v, y in falls[:4]) +
        ". A fall can also be a sale or spin-off, not a downturn: check the 10-K." if falls else
        f"Revenue hasn't fallen in any year since {min(long)}: look at how its peers did in 2009 and 2020.")
    qs.append(Question("model|down|rev_total", DOWN, TOTAL_REV, "In the downturn's worst year, how much does total "
                       "revenue fall?", RESEARCH["volume"], GROWTH, ys, down, {y: v for y, v in yoy.items()},
                       [("model_rev", "total")], (-0.6, 0.1), {"worst": falls[0][0] if falls else worst,
                                                              "app": trough}, note=note, one_value=True))
    if getattr(b, "cost_build", None) is None:
        q = _margin_down(b, ys)
        if q is not None:
            qs.append(q)
    return qs


def _margin_down(b, ys) -> Optional[Question]:
    """Without the Cost build: how much of the profit margin a downturn takes. It moves the Weak case's costs."""
    from engine.model_build import _cols
    h = b.hist
    m = {}
    for c, e in zip(_cols(b.years), b.years):
        r_ = h.get("revenue", {}).get(c)
        if r_ and c in h.get("pretax", {}):
            m[int(e[:4])] = (h["pretax"][c] - h.get("int_expense", {}).get(c, 0.0) - h.get("int_income", {}).get(c, 0.0)
                             - h.get("other", {}).get(c, 0.0) + h.get("dna", {}).get(c, 0.0)
                             + h.get("addbacks", {}).get(c, 0.0)) / r_
    yrs = sorted(m)
    if len(yrs) < 2:
        return None
    moves = {y: m[y] - m[p] for p, y in zip(yrs, yrs[1:]) if y - p == 1}
    odd = sorted(y for y, v in moves.items() if v < -0.25)        # a merger or a start-up year, not a downturn
    moves = {y: v for y, v in moves.items() if v >= -0.25}
    wy = min(moves, key=moves.get) if moves else None
    own = getattr(b, "own_downturn", None)
    opts = [Option(DECIDE, f"{DECIDE_LABEL}: down to its margin in {own.trough}, its own worst downturn "
                           f"({own.loss * 100:.1f} points lower)", {}, f"The downturn repeats {own.text()}.")] if own else \
        [Option(DECIDE, f"{DECIDE_LABEL}: the template's Weak case, 1 point of revenue every year", {},
                   "The template's Weak case: costs one point of revenue higher every year.")]
    if wy and moves[wy] < -0.002:
        opts.append(Option("worst", f"As much as its worst year ({wy}): {-moves[wy] * 100:.1f} points",
                           {ys[0]: _r(-moves[wy])}, f"The margin falls as much as in {wy} ({-moves[wy] * 100:.1f} points) "
                                                    "at the trough."))
    for v in (0.0, 0.02, 0.03, 0.05, 0.08):
        opts.append(Option(f"m{v}", "None: costs fall as fast as revenue" if not v else f"{v * 100:.0f} points at the "
                                                                                       "trough", {ys[0]: v},
                           f"The margin falls {v * 100:.0f} points of revenue at the trough."))
    return Question("model|down|margin", DOWN, MARGIN, "In the downturn's worst year, how many points of EBITDA margin "
                    "does the company lose?", RESEARCH["deleverage"], SHARE, ys, opts, m, [("model", "margin")],
                    (0.0, 0.25), {"app": 0.01, **({"worst": -moves[wy]} if wy and moves[wy] < 0 else {})},
                    note="The history is EBITDA margin (before one-offs). The other downturn years follow the downturn's "
                         "shape." + (f" The fall in {', '.join(map(str, odd))} is too big to be a downturn (a merger, a "
                                     "start-up year or one-offs), so it isn't offered." if odd else ""), one_value=True)


def _model_down(b, ys) -> list:
    """Downside questions for the cash items: they feed the export's Weak case."""
    qs = []
    capex = [Option(DECIDE, f"{DECIDE_LABEL}: the same share of revenue as the base case", {}, "Same as the base case."),
             Option("cut10", "Cut by 10% in the downturn years", {ys[0]: 0.9}, "Capex cut by 10% in the downturn."),
             Option("cut25", "Cut by 25% (growth projects stop)", {ys[0]: 0.75}, "Capex cut by 25% in the downturn: "
                                                                                 "growth projects stop."),
             Option("cut40", "Cut by 40% (maintenance only)", {ys[0]: 0.6}, "Capex cut to maintenance (-40%) in the "
                                                                            "downturn.")]
    qs.append(Question("model|down|capex", DOWN, INVEST, "In the downturn, how much does the company cut capex?",
                       RESEARCH["capex"], SCALE, ys, capex, {}, [("model", "capex")], (0.3, 1.2)))
    if any(b.hist.get("buybacks", {}).values()) or (b.assumptions.get("buybacks") and b.assumptions["buybacks"].values[0]):
        bb = [Option(DECIDE, f"{DECIDE_LABEL}: buybacks stop in the downturn", {ys[0]: 0.0}, "Buybacks stop in the "
                                                                                           "downturn: they are "
                                                                                           "discretionary."),
              Option("half", "Halved", {ys[0]: 0.5}, "Buybacks halved in the downturn."),
              Option("same", "Kept up", {ys[0]: 1.0}, "Buybacks kept at the base case's share of net income.")]
        qs.append(Question("model|down|buybacks", DOWN, PAYOUTS, "In the downturn, what happens to share buybacks?",
                           RESEARCH["buybacks"], SCALE, ys, bb, {}, [("model", "buybacks")], (0.0, 1.5)))
    return qs


FIT_WAYS = {"pct_revenue": SHARE, "history_avg": MONEY, "days_sales": DAYS, "days_inventory": DAYS,
            "days_payable": DAYS, "grow_rate": GROWTH, "tax_avg": SHARE, "tax_last": SHARE}
FIT_RESEARCH = {"receivables": "wc", "inventory": "wc", "payables": "wc", "operating_cost": "cost_share"}


def _plain(name: str) -> str:
    """A 10-K line's name as a person would write it: 'COST OF SALES' -> 'Cost of sales'."""
    n = re.sub(r"\s+([,;])", r"\1", " ".join((name or "").split()))
    if n.isupper() and len(n) > 5:
        n = n[0] + n[1:].lower()
    return n


def _fit_text(i, kind: str, of_rev: bool, on_bs: bool) -> str:
    """What the question asks, in words that fit the line."""
    if kind == DAYS:
        other = re.search(r"dividend|tax|interest|borrow|securiti|contract", i.name, re.I) or i.kind in ("cl", "ncl")
        return ("how many days of sales will customers owe?" if i.role == "receivables" and not other else
                "how many days of costs will it hold in stock?" if i.role == "inventory" else
                "how many days of costs will it owe suppliers?" if re.search(r"accounts? payable|trade payable", i.name,
                                                                             re.I) else
                "how many days of sales will it be?" if i.way == "days_sales" else "how many days of costs will it be?")
    if kind == SHARE:
        return "what share of revenue will it be?" if of_rev else "what tax rate will it pay?"
    if kind == MONEY:
        return ("what amount each year ($mm)? Positive adds to profit, negative takes away from it." if not on_bs else
                "what amount each year ($mm)?")
    return "how fast will it grow each year?"


def fitted_questions(fit, ys) -> list:
    """Every line of the fitted model that is projected with its own number (a share, days, an average, a rate). Lines
    under 1% of revenue come last, in a part of their own."""
    qs = []
    rev, costs, pre = {}, {}, {}
    try:
        from . import model_fit as F
        rev, costs, pre = F._rev(fit), F._costs(fit), F._pretax(fit)
    except Exception:                                   # noqa: BLE001
        pass
    yr = {c: int(e[:4]) for c, e in zip(fit.cols, fit.b.years)}
    last_rev = abs(rev.get(fit.cols[-1]) or 0.0)
    for i in fit.is_items + fit.bs_items:
        kind = FIT_WAYS.get(i.way)
        on_bs = i in fit.bs_items
        last_c = max((c for c in i.hist if c in yr and i.hist[c]), key=lambda c: yr[c], default=None)
        qid = f"fit|base|{i.key}"
        if i.kind == "below" and i.way == "flat" and last_c is not None:
            kind, qid = MONEY, qid + "|amount"          # gains, swaps, equity income: an amount, not a growth rate
        elif on_bs and i.way in ("grow_revenue", "flat") and last_c is not None:
            # the line's own pace: asked, then a driver row (leases always by their growth, as answers saved before are)
            kind = SHARE if i.way == "grow_revenue" and not F.OP_LEASE.search(i.name) else GROWTH
            if kind == GROWTH and not i.hist.get(fit.cols[-1]):
                continue                                # gone from the latest balance sheet: nothing to grow
        elif kind is None or not isinstance(i.value, (int, float)):
            continue
        if i.kind == "rev" or (i.kind in ("cogs", "cost") and i.key in fit.cost_map):
            continue                                    # driven by the Revenue / Cost builds: asked there
        where = "balance sheet" if on_bs else "income statement"
        its = F._pay_costs(fit, i) if i.way == "days_payable" and F._with_accrued(i) else costs
        of_rev = i.way in ("pct_revenue", "grow_revenue") and kind != GROWTH
        hist = {}
        for p, c in zip([None] + fit.cols, fit.cols):
            v = i.hist.get(c)
            if v is None or c not in yr:
                continue
            if kind == SHARE and of_rev and rev.get(c):
                # costs are stored negative: shown as positive shares, and a year of the opposite sign as negative
                hist[yr[c]] = v / rev[c] * (1 if on_bs else -1)
            elif kind == SHARE and not of_rev and (pre.get(c) or 0.0) > 0:
                hist[yr[c]] = -v / pre[c]
            elif kind == MONEY:
                hist[yr[c]] = v / 1000.0
            elif kind == DAYS:
                base = (rev if i.way == "days_sales" else its).get(c)
                if base:
                    hist[yr[c]] = 365 * v / abs(base)      # on the year-end balance, as model_fit._days
            elif kind == GROWTH and p in i.hist and i.hist[p] and v / i.hist[p] > 0:
                hist[yr[c]] = v / i.hist[p] - 1
        if kind == SHARE and of_rev and on_bs and sum(hist.values()) < 0:
            hist = {y: -v for y, v in hist.items()}
        if i.way == "grow_revenue" and kind == GROWTH:
            try:
                pace = F._base_growth(fit.b)
            except Exception:                           # noqa: BLE001
                pace = []
            v0 = sum(pace) / len(pace) if pace else 0.03
        elif i.way == "grow_revenue":
            v0 = hist.get(yr[last_c], 0.0)
        elif i.way == "flat":
            v0 = i.hist[last_c] / 1000.0 if kind == MONEY and last_c == fit.cols[-1] else 0.0
        else:
            v0 = (i.value if not on_bs else abs(i.value)) if kind == SHARE and of_rev else (
                i.value / 1000.0 if kind == MONEY else i.value)
        unit = "millions of US dollars" if kind == MONEY else ""
        dlab = {"grow_revenue": ", growing with revenue", "flat": " (held at last year's amount)"}.get(i.way, "")
        decide = Option(DECIDE, f"{DECIDE_LABEL}: {show(kind, v0, unit)}"
                        f"{dlab}", _flat(ys, _r(v0)), (i.why or "The app's own projection") + ".")
        opts = []
        hv = [v for v in hist.values() if v is not None]
        note = "One number for every year, unless you give each year its own."
        if hv:
            last = hist[max(hist)]
            avg = sum(hv) / len(hv)
            opts += [Option("last", f"Last year: {show(kind, last)}", _flat(ys, _r(last)), "Last year's level."),
                     Option("avg", f"Its average: {show(kind, avg)}", _flat(ys, _r(avg)), "Its average."),
                     Option("high", f"Its highest year: {show(kind, max(hv))}", _flat(ys, _r(max(hv))),
                            "Its highest year."),
                     Option("low", f"Its lowest year: {show(kind, min(hv))}", _flat(ys, _r(min(hv))),
                            "Its lowest year.")]
        if kind == SHARE and not of_rev:                # a one-off benefit or charge isn't a rate to project
            opts = [o for o in opts if 0.0 <= o.values[ys[0]] <= 0.5]
            hv = [min(0.5, max(0.0, v)) for v in hv]
        if kind == MONEY:
            opts.append(Option("zero", "Zero: it doesn't repeat", _flat(ys, 0.0), "Projected at zero."))
        if kind == DAYS:
            a_, b_ = _day_steps(v0)
            opts += [Option(f"d{d:+d}", f"{abs(d)} day{'s' if abs(d) != 1 else ''} {'longer' if d > 0 else 'shorter'}: "
                                        f"{show(kind, v0 + d)}", _flat(ys, _r(v0 + d)),
                            f"{abs(d)} days {'longer' if d > 0 else 'shorter'}.") for d in (-b_, -a_, a_, b_)]
            opts += _old_days(v0, ys, (-5, 5))
        if kind == GROWTH:
            opts += [Option(f"g{g_:+.0%}", f"{'Grows' if g_ > 0 else 'Shrinks'} {abs(g_):.0%} a year", _flat(ys, g_),
                            f"{'Grows' if g_ > 0 else 'Shrinks'} {abs(g_):.0%} a year.") for g_ in (0.02, 0.05, -0.05)]
        there = [c for c in fit.cols if abs(i.hist.get(c) or 0.0) > 0]
        if on_bs and len(there) == 1 and len(fit.cols) > 2:
            opts.append(Option("zero", "Zero: it was a one-year item", _flat(ys, 0.0), "It was on the balance sheet in "
                                                                                      "one year only: zero."))
            note = (f"It is on the balance sheet in {yr[there[0]]} only: check whether it was paid or received since "
                    "(then choose zero). " + note)
        if kind == SHARE and not of_rev:
            opts.append(Option("t25", "The US federal rate plus state taxes: 25%", _flat(ys, 0.25), "25% (21% federal "
                                                                                                    "plus state)."))
        text = f"{_plain(i.name)} ({where}): " + _fit_text(i, kind, of_rev, on_bs)
        if kind == SHARE and of_rev and last_rev:
            _in_dollars([decide] + opts, last_rev, f" on {fit.b.last_year} revenue")
        # how far "Other" can go before Credit Wizard asks: in line with how much the line has moved
        xs = hv + [v0]
        if kind == SHARE:
            pad = 0.10 if not of_rev else max(0.25 * max(abs(x) for x in xs), max(xs) - min(xs), 0.002)
            band = (max(0.0, min(xs) - pad) if min(xs) >= 0 else min(xs) - pad, max(xs) + pad)
        elif kind == DAYS:
            pad = max(_day_steps(v0)[1], 0.25 * v0)
            band = (max(0.0, min(xs) - pad), max(xs) + pad)
        elif kind == GROWTH:
            band = (max(-0.5, min(xs) - 0.10), min(0.5, max(xs) + 0.10))
        else:
            band = _band(kind, xs, max(max(abs(x) for x in xs), 1.0))
        # how big the line is, to ask the small ones last
        size = abs(i.hist.get(last_c) or 0.0) / last_rev if last_c and last_rev else 1.0
        size = max([size] + [abs(v) / abs(rev[c]) for c, v in i.hist.items() if rev.get(c) and v])
        part = (SMALL_LINES if size < SMALL_SHARE else WORKING if on_bs else
                INVEST if i.kind == "tax" else MARGIN)
        qs.append(Question(qid, BASE, part, text, RESEARCH[FIT_RESEARCH.get(i.role, "line") if i.kind != "tax" else
                                                          "tax"], kind, ys,
                           _dedupe([decide] + opts), hist, [("fit", i.key)], band,
                           {"app": v0, **({"history": sum(hv) / len(hv), "last": hist[max(hist)]} if hv else {}),
                            **({"per": (last_rev * 1000.0, f"{fit.b.last_year} revenue")} if kind == SHARE and of_rev
                               and last_rev else {})},
                           unit, note=note))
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
        if q.targets and str(q.targets[0][1]).endswith(("|infl", "|follow")) and any(abs(v) > 2 for v in vals.values()):
            return None                              # typed in dollars when this question wrongly asked for them (until January 1, 2027)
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


def unfinished(qs: list, answers: dict) -> list:
    """The questions still to answer: no pick, or "Other" picked and no view of one's own saved yet."""
    def is_open(q) -> bool:
        a = answers.get(q.id) or {}
        return not a.get("pick") or a["pick"] == OTHER and not a.get("values") and not (q.kind == CHOICE and a.get("why"))
    return [q for q in qs if is_open(q)]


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
                    if i.slot in ("size", "lift"):       # busy and the price itself take the slowdown
                        i.values[y] = min(i.values[y], 0.0) if i.slot == "size" else i.values[y] / 2
                        i.reasons[y] = "Projection building: a slowdown this year, so it does not grow."
                    elif role == "price":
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
        B.follow(a, changed)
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
                elif i.slot in ("size", "lift"):
                    trough, why = 0.0, "it stays level: the fall is in how busy it is and what it charges."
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
                    base = bases[i.key].values if i.key in bases else {}       # a slowdown in the base case is in both
                    for y in ys:
                        i.values[y] = base.get(y, 0.0)
                    for y, w in zip(sh.years, sh.weights):
                        i.values[y] = base.get(y, 0.0) + peak * w
                        i.reasons[y] = "Downside, the downturn: " + why
                    after = [y for y in ys if sh.years and y > sh.years[-1]]
                    if after and (not got or peak):
                        i.values[after[0]] = base.get(after[0], 0.0) + peak * 0.25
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


def _new_debt(b, net: list) -> list:
    """New debt each year as a share of long-term debt (what the model takes), so that total debt, long-term plus the
    part coming due, changes by `net` after every maturity is refinanced."""
    last = "H"                                             # the last actual year's column
    lt, cur = b.hist.get("lt_debt", {}).get(last, 0.0), b.hist.get("st_debt", {}).get(last, 0.0)
    due = b.assumptions["current_portion"].values if "current_portion" in b.assumptions else [0.0] * len(net)
    out = []
    start = getattr(b, "debt_start", 1.0)                  # the first year starts from the newest 10-Q's debt
    for k, (g, d) in enumerate(zip(net, due)):
        if lt <= 0:
            out.append(g)
            continue
        new = (lt + cur) * (start if k == 0 else 1.0) * (1 + g) - lt
        out.append(new / lt)
        cur, lt = (d or 0.0) * lt, lt * (1 - (d or 0.0)) + new
    return out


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
            new = [sign * got[0].get(y, got[0].get(ys[0])) for y in ys]
            if key == "issuance":
                b.debt_net = list(new)                     # model_fit works it out again from the 10-Q's own bonds
            a.values = _new_debt(b, new) if key == "issuance" else new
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
    d, steps = getattr(b, "own_downturn", None), {}
    if d is not None and getattr(b, "segments", None):
        from .downturn import weak_steps
        steps = weak_steps(d, list(b.segments[0][2]))
    for q in qs:
        if q.case != DOWN or not q.id.startswith("model|down|"):
            continue
        key = q.targets[0][1]
        if key == "margin":
            got = resolve(q, answers.get(q.id))
            if got and got[0]:                           # no answer: the template's own step
                w, v = dict(zip(sh.years, sh.weights)), next(iter(got[0].values()))
                out["margin"] = [round(v * w.get(y, 0.0), 6) for y in ys]
            elif steps and not sh.default:               # its own worst margin, in the downturn's years you chose
                w = dict(zip(sh.years, sh.weights))
                out["margin"] = [round(d.loss * sh.depth * w.get(y, 0.0), 6) for y in ys]
            elif steps:
                out["margin"] = steps["margin"]
            continue
        if q.id == "model|down|rev_total" and getattr(b, "segments", None):
            got = resolve(q, answers.get(q.id))
            if steps and sh.default and (not got or (answers.get(q.id) or {}).get("pick") == DECIDE):
                out["rev"] = steps["rev"]                # its own worst downturn, year by year
                continue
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
            v, k = sum(got[0].values()) / len(got[0]), 1.0
            if i.way == "grow_revenue" and q.kind == SHARE:       # its own share of revenue: a driver row
                i.way = "pct_revenue"
            elif i.way in ("flat", "grow_revenue") and q.kind == GROWTH:            # its own growth: a driver row
                i.way = "grow_rate"
            elif i.way == "flat" and q.kind == MONEY:             # its own amount, the same every year
                i.way = "history_avg"
            if q.kind == SHARE and i.way == "pct_revenue" and i in fit.bs_items:
                k = -1.0 if (i.value or 0.0) < 0 else 1.0         # asked as a positive share
            elif q.kind == MONEY:
                k = 1000.0
            i.value = v * k
            i.path = [got[0].get(y, v) * k for y in q.years]      # each year as you answered it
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
