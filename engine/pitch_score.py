"""Score past pitches: what the team projected against what the company went on to report.

    plan_from_models(models)      the pitch's yearly projections, frozen with the holding (positions.Holding.plan)
    actuals(facts, base_year)     what the company reported since, from SEC's tagged numbers
    score(holding, got, today)    -> Score: every closed year, figure by figure, and how this year is going
    call_score(...)               was BUY (or passing) right? The bond's return against the high-yield index
    summary(scores)               is the team usually too optimistic? Nothing is claimed on fewer than 3 pitches

A team's EBITDA and SEC's tagged one are seldom defined the same way, so levels are never compared. Both sides are
measured as the change since the pitch's last actual year, each on its own basis: a pitch that said +10% against a
company that did +4% was too optimistic by 5.5%, whatever each calls EBITDA. Money is in $ millions."""
from __future__ import annotations

import datetime as dt
import re
import statistics
from dataclasses import dataclass, field
from typing import Optional

from . import model_build as mb

BASE, DOWN = "base", "downside"
HIGH, LOW, RIGHT = "too optimistic", "too cautious", "about right"
MIN_PITCHES = 3                    # fewer than this says nothing about the team
KINDS = {"growth": "%", "share": "% of revenue", "turns": "x"}


@dataclass(frozen=True)
class Figure:
    key: str
    name: str
    kind: str                      # growth: change since the pitch | share: of base-year revenue | turns: x
    tol: float                     # how far off still counts as about right, in the first year
    good_up: bool = True           # higher than projected is better for a bondholder


FIGURES = (Figure("revenue", "Revenue", "growth", 0.03), Figure("ebitda", "Adj. EBITDA", "growth", 0.075),
           Figure("fcf", "Free cash flow", "share", 0.02), Figure("leverage", "Net leverage", "turns", 0.5, False))
LATER = 1.5                        # the second year on is harder to call: its tolerance is wider


# ------------------------------------------------------------------------------------------- the frozen projections
def _mm(x) -> Optional[float]:
    return None if x is None else round(float(x) / 1000.0, 3)


def _case(m) -> dict:
    out = {}
    for p in m.periods:
        if p.kind not in ("A", "P") or p.year < m.last_fiscal_year:
            continue
        g = lambda k: m.lines.get(k, {}).get(p.key)                       # noqa: E731
        debt = m.total_debt(p.key)
        got = dict(revenue=_mm(g("revenue")), ebitda=_mm(g("adj_ebitda")), fcf=_mm(g("free_cash_flow")),
                   debt=_mm(debt), cash=_mm(g("cash")), interest=_mm(g("interest")), capex=_mm(g("capex")))
        out[str(p.year)] = {k: v for k, v in got.items() if v is not None}
    return out


def plan_from_models(models: list) -> dict:
    """{"base_year", "year_end_month", "cases": {"base": {"2025": {...}, "2026": {...}}, "downside": {...}}}, or {} when
    no model has projections. The first model of each kind is used."""
    cases, first = {}, None
    for m in models:
        kind = DOWN if m.scenario_kind == "downside" else BASE
        got = _case(m)
        if kind not in cases and len(got) > 1:
            cases[kind], first = got, first or m
    if not cases:
        return {}
    return {"base_year": first.last_fiscal_year, "year_end_month": first.year_end_month, "cases": cases}


# ------------------------------------------------------------------------------------------- what happened
@dataclass
class Actual:
    years: dict = field(default_factory=dict)          # {fiscal year: {figure: $mm}}
    ltm: dict = field(default_factory=dict)            # the last twelve months, when newer than the last year
    ltm_end: str = ""


def _read(v: dict) -> dict:
    one_offs = v.get("one_offs")
    adds = sum(one_offs.values()) if isinstance(one_offs, dict) else v.get("addbacks") or 0.0
    out = {"revenue": v.get("revenue"), "capex": abs(v["capex"]) if v.get("capex") is not None else None,
           "cash": v.get("cash"), "interest": abs(v.get("int_expense") or 0.0) or None}
    if v.get("ebit") is not None:
        out["ebitda"] = v["ebit"] + (v.get("dna") or 0.0) + (v.get("sbc") or 0.0) + adds
    if v.get("cfo") is not None and v.get("capex") is not None:
        out["fcf"] = v["cfo"] - abs(v["capex"])
    debts = [v.get(k) for k in ("st_debt", "revolver", "lt_debt")]
    if any(d is not None for d in debts):
        out["debt"] = sum(d or 0.0 for d in debts)
    return {k: _mm(x) for k, x in out.items() if x is not None}


def actuals(facts, base_year: int) -> Actual:
    """Every fiscal year since the pitch's last actual one (that one included: the starting point), as reported now."""
    b = mb.gather(facts, "")
    out = Actual()
    for end in facts.year_ends(12):
        y = int(mb.fiscal_end(end)[:4])
        v, _ = mb._period(facts, end, end) if y >= base_year else (None, None)
        if v is not None:
            out.years[y] = _read(v)
    if b.ltm_end > b.years[-1] and b.hist.get("revenue", {}).get(mb.LTM) is not None:
        out.ltm, out.ltm_end = _read({k: x[mb.LTM] for k, x in b.hist.items() if x.get(mb.LTM) is not None}), b.ltm_end
    return out


# ------------------------------------------------------------------------------------------- one pitch
@dataclass
class Line:
    figure: Figure
    year: int
    projected: Optional[float]     # the change since the pitch (growth: 0.10 = +10%; share; turns)
    actual: Optional[float]
    miss: Optional[float]          # actual against projected; above 0: better than the pitch for a bondholder
    verdict: str = ""              # HIGH / LOW / RIGHT, "" when it can't be worked out
    below_downside: bool = False   # worse than even the pitch's downside case
    why_not: str = ""


@dataclass
class Score:
    company: str
    ticker: str
    call: str
    date: str
    base_year: int
    lines: list = field(default_factory=list)          # closed fiscal years
    early: list = field(default_factory=list)          # this year so far: shown, never counted
    early_to: str = ""
    problem: str = ""
    call_line: str = ""
    call_right: Optional[bool] = None

    def first_year(self) -> list:
        return [x for x in self.lines if x.year == self.base_year + 1 and x.verdict]

    def verdict(self) -> str:
        got = [x.verdict for x in self.first_year()]
        if not got:
            return ""
        n = {v: got.count(v) for v in (HIGH, LOW, RIGHT)}
        top = max(n, key=n.get)
        return top if n[top] * 2 > len(got) else "mixed"


def _leverage(v: dict) -> Optional[float]:
    if v.get("debt") is None or not v.get("ebitda") or v["ebitda"] <= 0:
        return None
    return (v["debt"] - (v.get("cash") or 0.0)) / v["ebitda"]


def _change(fig: Figure, now: dict, base: dict) -> Optional[float]:
    if fig.kind == "turns":
        a, b = _leverage(now), _leverage(base)
        return None if a is None or b is None else a - b
    a, b = now.get(fig.key), base.get(fig.key)
    if a is None or b is None:
        return None
    if fig.kind == "share":
        return (a - b) / base["revenue"] if base.get("revenue") else None
    return a / b - 1 if b > 0 else None


def _miss(fig: Figure, got: float, said: float) -> float:
    m = (1 + got) / (1 + said) - 1 if fig.kind == "growth" and 1 + said > 0 else got - said
    return m if fig.good_up else -m


def _why_not(fig: Figure, got, said) -> str:
    if fig.kind == "growth" and (got is None or said is None):
        return "it was zero or below in the pitch's last actual year, or isn't reported"
    return "needs debt, cash and a positive EBITDA" if fig.kind == "turns" else "not in the numbers"


def _line(fig: Figure, year: int, n: int, now: dict, base: dict, plan: dict, plan_base: dict, down: Optional[dict],
          down_base: Optional[dict]) -> Line:
    got, said = _change(fig, now, base), _change(fig, plan, plan_base)
    if got is None or said is None:
        return Line(fig, year, said, got, None, why_not=_why_not(fig, got, said))
    miss, tol = _miss(fig, got, said), fig.tol * (LATER if n > 1 else 1.0)
    out = Line(fig, year, said, got, miss, HIGH if miss < -tol else LOW if miss > tol else RIGHT)
    if down and down_base:
        low = _change(fig, down, down_base)
        out.below_downside = low is not None and _miss(fig, got, low) < 0 and _miss(fig, low, said) < 0
    return out


def _between(a: dict, b: dict, w: float) -> dict:
    return {k: a[k] + (b[k] - a[k]) * w for k in a if k in b}


def score(h, got: Actual, today: Optional[dt.date] = None) -> Score:
    """The pitch in a positions.Holding (its plan) against what was reported."""
    plan = getattr(h, "plan", None) or {}
    cases = plan.get("cases") or {}
    main = cases.get(BASE) or cases.get(DOWN)
    out = Score(h.company, h.ticker, h.call, h.purchase_date, int(plan.get("base_year") or 0))
    if not main:
        out.problem = "This holding was saved without its projections. Upload the pitch's model below to add them."
        return out
    base_y = out.base_year
    base, plan_base = got.years.get(base_y), main.get(str(base_y))
    if not base or not plan_base:
        out.problem = f"SEC's numbers don't show fiscal {base_y}, the pitch's last actual year, so there is no starting point."
        return out
    down = cases.get(DOWN) if BASE in cases else None
    for y in sorted(got.years):
        said = main.get(str(y))
        if y <= base_y or not said:
            continue
        for fig in FIGURES:
            out.lines.append(_line(fig, y, y - base_y, got.years[y], base, said, plan_base,
                                   (down or {}).get(str(y)), (down or {}).get(str(base_y))))
    last = max(got.years)
    if got.ltm and str(last + 1) in main and str(last) in main:
        m = int(plan.get("year_end_month") or 12)
        end = dt.date.fromisoformat(got.ltm_end)
        months = (end.year - last) * 12 + end.month - m
        if 0 < months < 12:                              # part way through: the pitch's path at the same point
            said = _between(main[str(last)], main[str(last + 1)], months / 12.0)
            out.early = [_line(fig, last + 1, last + 1 - base_y, got.ltm, base, said, plan_base, None, None)
                         for fig in FIGURES]
            out.early_to = got.ltm_end
    if not out.lines and not out.early:
        out.problem = f"No year has closed since the pitch: the first score comes with the fiscal {base_y + 1} 10-K."
    return out


# ------------------------------------------------------------------------------------------- the call
def coupon_of(bond: str) -> Optional[float]:
    m = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", bond or "")
    return float(m.group(1)) if m else None


def _index_on(obs: dict, day: str) -> Optional[float]:
    days = [d for d in obs if d <= day]
    return obs[max(days)] if days and (dt.date.fromisoformat(day) - dt.date.fromisoformat(max(days))).days <= 10 else None


def call_score(h, price: Optional[float], index: dict, today: dt.date) -> tuple:
    """(a sentence, True / False / None): the bond's return since the pitch (price change plus coupons, no reinvesting)
    against the high-yield index. BUY is right when it did better; HOLD and SELL when it did not."""
    coupon = coupon_of(h.bond)
    if price is None or not h.purchase_price or not h.purchase_date or coupon is None:
        return "Not scored: it needs the price at the pitch, today's price and the bond's coupon.", None
    start = dt.date.fromisoformat(h.purchase_date[:10])
    years = (today - start).days / 365.25
    if years < 0.25:
        return "Not scored yet: less than three months since the pitch.", None
    mine = (price - h.purchase_price + coupon * years) / h.purchase_price
    a, b = _index_on(index, start.isoformat()), _index_on(index, today.isoformat())
    if not a or not b:
        return f"The bond returned {mine:+.1%} since the pitch. No high-yield index to compare it with.", None
    hy = b / a - 1
    right = mine > hy if h.call == "BUY" else mine <= hy
    return (f"The bond returned {mine:+.1%} since the pitch, the high-yield index {hy:+.1%}: {h.call or 'the call'} was "
            f"{'right' if right else 'wrong'}."), right


# ------------------------------------------------------------------------------------------- the team
@dataclass
class Habit:
    figure: Figure
    n: int                         # pitches with a first year that closed
    optimistic: int
    cautious: int
    middle: Optional[float]        # the middle miss, in the figure's own units

    def text(self) -> str:
        if self.n < MIN_PITCHES:
            return f"Too few pitches to judge ({self.n} of the {MIN_PITCHES} needed)"
        way = ("Usually too optimistic" if self.optimistic * 2 > self.n else
               "Usually too cautious" if self.cautious * 2 > self.n else "No clear lean")
        return f"{way}: {self.optimistic} of {self.n} too optimistic, {self.cautious} too cautious"


def show(x: Optional[float], kind: str) -> str:
    if x is None:
        return "n.a."
    return f"{x:+.1f}x" if kind == "turns" else f"{x * 100:+.1f}%"


def summary(scores: list) -> list:
    """The team's habits, one per figure, from each pitch's FIRST closed year (one vote a pitch)."""
    out = []
    for fig in FIGURES:
        got = [x for s in scores for x in s.first_year() if x.figure.key == fig.key]
        out.append(Habit(fig, len(got), sum(x.verdict == HIGH for x in got), sum(x.verdict == LOW for x in got),
                         statistics.median(x.miss for x in got) if got else None))
    return out


def calls(scores: list) -> tuple:
    """(right, scored)."""
    got = [s.call_right for s in scores if s.call_right is not None]
    return sum(got), len(got)
