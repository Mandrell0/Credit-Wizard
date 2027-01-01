"""Refinancing estimate for the next large maturity, and the general new-debt rate builder.

Next large maturity estimate (BUILD_PLAN section 10; the rate used is chosen in rate_options: what the company's
own bonds trade at and the other market references come before this loan-based estimate):
  low  = rate on the company's most recent secured borrowing (term loan B)
  high = today's coupon on the maturing debt, or the estimate when that is higher
  mid  = low + a premium for a fixed-rate bond over a term loan. It is not capped at today's coupon: debt issued when
         rates were low (Organon's 4.125% notes) costs more to replace.
  With no newer loan to price from, today's coupon is used, and shown as the low end.
A Bloomberg yield to worst, if the user enters one, overrides the estimate.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Optional

from . import refi_market
from .explain import Explanation, money, pct
from .refi_market import RateOption
from .terms import CapitalStructure, Instrument

FIXED_OVER_FLOATING_PREMIUM = 0.0040   # default; editable
LARGE_SHARE = 0.10                     # "large" = at least 10% of total debt


def next_large_maturity(cap: CapitalStructure, after: Optional[dt.date] = None) -> Optional[Instrument]:
    after = after or cap.as_of
    candidates = [i for i in cap.instruments
                  if i.maturity_date and i.maturity_date > after and not i.is_revolver
                  and i.principal >= LARGE_SHARE * cap.total_debt]
    return min(candidates, key=lambda i: i.maturity_date) if candidates else None


def none_large(cap: CapitalStructure) -> str:
    """Why there is no next large maturity, for a company that does have bonds and loans to refinance."""
    due = [i for i in cap.instruments if i.maturity_date and cap.as_of and i.maturity_date > cap.as_of and not i.is_revolver
           and (i.maturity_date - cap.as_of).days <= 5 * 366]
    if not due:
        return "No large maturity found in the company's debt."
    top = max(due, key=lambda i: i.principal)
    return (f"No single maturity is {pct(LARGE_SHARE, 0)} or more of total debt. The largest in the next five years is "
            f"{top.name}, {money(top.principal)} due {top.maturity_date:%Y}.")


@dataclass
class RefinancingEstimate:
    instrument: Instrument
    low: float
    high: float
    estimate: float
    used_rate: float
    used_source: str
    current_interest: float
    new_interest: float
    change: float
    explanation: Explanation


RECENT_DAYS = 730                      # a bond sold in the last two years: its coupon is still about today's cost


def _bonds(cap: CapitalStructure) -> list:
    return [i for i in cap.instruments if i.rate_type == "fixed" and i.rate and i.maturity_date and
            not i.is_revolver and not re.search(
                r"convert|exchang|lease|loan|municipal|tax.?exempt|\beuros?\b|sterling", i.name, re.I)]


def _own_bond(cap: CapitalStructure, target: Optional[Instrument], secured: Optional[bool] = None) -> Optional[dict]:
    """The company's newest fixed-rate bond in the debt table (of that rank, when one is given); without issue dates, the
    longest one of a usual length."""
    bonds = [i for i in _bonds(cap) if i is not target and (secured is None or bool(i.secured) == secured)]
    dated = [i for i in bonds if i.issue_date and (i.maturity_date - i.issue_date).days > 3 * 365]
    if dated:
        b = max(dated, key=lambda i: (i.issue_date, i.maturity_date))
    else:
        b = max([i for i in bonds if i.maturity_date.year <= cap.as_of.year + 10] or bonds,
                key=lambda i: (i.maturity_date, i.principal), default=None)
    if b is None:
        return None
    return dict(bond=b, name=b.name, rate=b.rate, sold=b.issue_date,
                recent=bool(b.issue_date) and (cap.as_of - b.issue_date).days <= RECENT_DAYS)


def _owned(cap: CapitalStructure, target: Optional[Instrument]) -> tuple:
    """(every fixed-rate bond in the debt table, {secured / unsecured / either: the newest one}), for refi_market."""
    def own(i):
        return refi_market.Own(i.name, i.rate, i.maturity_date.year, bool(i.secured), i.issue_date,
                               bool(i.issue_date) and (cap.as_of - i.issue_date).days <= RECENT_DAYS, source=f"Debt table ({i.name})")
    got = {k: _own_bond(cap, target, k) for k in (True, False, None)}
    return [own(i) for i in _bonds(cap)], {k: own(v["bond"]) for k, v in got.items() if v}


def rate_options(cap: CapitalStructure, rates, today: dt.date, target: Optional[Instrument] = None, rating: str = "",
                 model: Optional[dict] = None, market=None, secured: Optional[bool] = None) -> list:
    """Every way to set the refinancing rate, the one used first (refi_market.references), for debt that ranks like the next large
    maturity. A loan is replaced by a loan at its own rate (today's SOFR plus its margin).
    model: {"bonds", "newest", "guess", "bbb"}: what the model the app built knows from the filings; used instead of the debt
    table's bonds, so both give one rate. market: a refi_market.Market (fund prices, index spreads, a typed yield)."""
    target = target or next_large_maturity(cap)
    model = model or {}
    m = market or refi_market.Market(today, rates, rating=rating)
    bonds, newest = (model["bonds"], model["newest"]) if model.get("bonds") else _owned(cap, target)
    bbb = rates.index_yield("BBB", today) if rates else None
    rank = secured if secured is not None else bool(target and target.secured)
    out = refi_market.references(bonds, newest, m, rank, model.get("guess"), bbb[0] if bbb else model.get("bbb"))
    if secured is None and target is not None and target.rate_type == "floating" and target.rate and not (out and out[0].key == "typed"):
        for o in out:
            o.check = True
        out.insert(0, RateOption("loan", "SOFR plus the loan's own margin", target.rate,
                                 f"{target.name} is a loan, so a new loan at the same margin replaces it: {pct(target.rate, 2)} today.",
                                 "Debt table", f"{target.name}", words="SOFR plus the loan's own margin"))
    return out


def choose(options: list) -> tuple:
    """(rate, label) used: the first option there is."""
    o = refi_market.choose(options)
    return (o.rate, o.label) if o else (None, "")


def _year_of(i: Instrument) -> float:
    """When it was borrowed: its issue date, or the year its name starts with ("2025 Term Loan B1"). 0: not known."""
    if i.issue_date:
        return i.issue_date.year + (i.issue_date.timetuple().tm_yday - 1) / 366
    m = re.match(r"(20\d\d) (?!to\b)", i.name) or re.search(r"\bissued (?:in )?(20\d\d)\b", i.name, re.I)
    return float(m.group(1)) if m else 0.0


def _newest_secured(cap: CapitalStructure, target: Optional[Instrument]) -> Optional[Instrument]:
    """The company's latest secured borrowing: the newest loan, or a secured bond issued after it (then its coupon is
    already a fixed rate). With no dates to go by, the first secured loan in the table."""
    loans = [i for i in cap.instruments if i.secured and i.rate_type == "floating" and i.rate and not i.is_revolver] or \
        [i for i in cap.instruments if i.secured and i.rate_type == "floating" and i.rate]
    loan = max(loans, key=_year_of) if loans else None          # (max keeps the first of equals)
    bonds = [i for i in cap.instruments if i.secured and i.rate_type == "fixed" and i.rate and i.issue_date and
             i is not target]
    bond = max(bonds, key=_year_of) if bonds else None
    if bond and (loan is None or 0 < _year_of(loan) < _year_of(bond)):
        return bond
    return loan


def _newest_unsecured(cap: CapitalStructure, target: Optional[Instrument]) -> Optional[Instrument]:
    """For an unsecured bond of a company with no secured loan to price from: its newest unsecured bond by issue date,
    else the longest of ten years or less, when it costs more than the maturing one (Match Group: 6.125% notes due 2033
    against 5.00% due 2027). Without dates a lower coupon may just be an older bond's, so it isn't used."""
    if target is None or target.secured or not target.maturity_date:
        return None
    bonds = [i for i in cap.instruments if i is not target and not i.secured and i.rate_type == "fixed" and i.rate and
             i.maturity_date and i.maturity_date > target.maturity_date and
             not re.search(r"convert|exchang", i.name, re.I)]
    dated = [i for i in bonds if _year_of(i)]
    if dated:
        return max(dated, key=_year_of)
    last = max((i for i in bonds if (i.maturity_date - target.maturity_date).days <= 3653),
               key=lambda i: i.maturity_date, default=None)
    return last if last and target.rate and last.rate > target.rate else None


def refinancing_estimate(cap: CapitalStructure, target: Optional[Instrument] = None,
                         premium: float = FIXED_OVER_FLOATING_PREMIUM,
                         bloomberg_ytw: Optional[float] = None, rate: Optional[float] = None,
                         rate_source: str = "") -> Optional[RefinancingEstimate]:
    """rate / rate_source: the rate chosen in the Refinancing section (rate_options + choose); it replaces the
    estimate. bloomberg_ytw does the same (kept for older callers)."""
    if rate is None and bloomberg_ytw:
        rate, rate_source = bloomberg_ytw, "Bloomberg yield to worst (entered by user)"
    target = target or next_large_maturity(cap)
    if target is None or target.rate is None:      # no coupon on the maturing debt: nothing to compare with
        return None
    latest = next((i for i in cap.instruments if i.is_latest_secured_borrowing and i.rate is not None), None)
    if latest is None:
        latest = _newest_secured(cap, target) or _newest_unsecured(cap, target)
    low = latest.rate if latest else target.rate
    if latest is not None and latest.rate_type == "fixed":
        premium = 0.0
    estimate = low + premium if target.rate_type == "fixed" and latest else low
    high = max(target.rate, estimate)
    used, used_src = (rate, rate_source or "chosen rate") if rate else (estimate, "engine estimate")
    current = target.principal * target.rate
    new = target.principal * used
    steps = [
        f"Target: {target.name}, {money(target.principal)} due "
        f"{target.maturity_date.strftime('%Y' if getattr(target, 'maturity_year_only', False) else '%b %d, %Y')} "
        f"(the next maturity of at least {pct(LARGE_SHARE, 0)} of total debt).",
        f"Low end {pct(low, 2)}: {latest.name if latest else 'n.a.'} rate, the most recent "
        f"{'unsecured bond' if latest and not latest.secured else 'secured borrowing'}.",
        f"High end {pct(high, 2)}: " + ("today's coupon." if high == target.rate else
                                        f"the estimate, above today's coupon of {pct(target.rate, 2)}."),
        f"Estimate {pct(estimate, 2)} = " + (
            f"low end + {pct(premium, 2)} premium for a fixed-rate bond over a term loan."
            if target.rate_type == "fixed" and latest else
            "the loan's rate." if latest else "today's coupon, as there is no newer loan to price from: the low end."),
    ]
    if rate:
        steps.append(f"{used_src} {pct(rate, 2)} replaces the estimate.")
    steps.append(f"Interest: {money(target.principal)} x {pct(used, 2)} = {money(new)} a year vs. {money(current)} "
                 f"today -> {'saves' if new < current else 'adds'} {money(abs(new - current))} a year.")
    exp = Explanation(
        title=f"Refinancing estimate: {target.name}",
        inputs={"Principal": money(target.principal), "Current coupon": pct(target.rate, 2),
                "Range": f"{pct(low, 2)} - {pct(high, 2)}"},
        steps=steps,
        assumptions=["Same size and secured status; fees and call premiums ignored.",
                     "The fixed-over-floating premium is a judgement and can be changed."],
        sources=[target.source] + ([latest.source] if latest else []),
        is_estimate=True,
    )
    return RefinancingEstimate(target, low, high, estimate, used, used_src, current, new, new - current, exp)


@dataclass
class NewDebtRate:
    kind: str
    rate: float
    built_from: str


def new_debt_rates(cap: CapitalStructure, sofr: float, market_adjustment: float = 0.0,
                   leverage_spread: float = 0.0) -> dict:
    """How each new-debt rate is built.
    - floating secured: SOFR (user enters) + margin from the loan's pricing grid
    - fixed notes: coupon on the most similar existing bond + market adjustment
    - optional extra spread if leverage is now materially higher than at issue."""
    rates = {}
    for i in cap.instruments:
        if i.rate_type == "floating" and i.sofr_margin is not None and sofr is not None:
            r = sofr + i.sofr_margin + leverage_spread
            rates[f"secured_floating_{i.id}"] = NewDebtRate(
                f"Secured floating (like {i.name})", r,
                f"SOFR {pct(sofr, 2)} + {i.name} margin {pct(i.sofr_margin, 2)}"
                + (f" + leverage spread {pct(leverage_spread, 2)}" if leverage_spread else "") + f" = {pct(r, 2)}")
    unsecured = [i for i in cap.instruments if not i.secured and i.rate_type == "fixed" and i.rate]
    if unsecured:
        comp = next((i for i in unsecured if i.is_our_bond), unsecured[0])
        r = comp.rate + market_adjustment + leverage_spread
        rates["unsecured_fixed"] = NewDebtRate(
            "Unsecured fixed-rate notes", r,
            f"{comp.name} coupon {pct(comp.rate, 3)} + market adjustment {pct(market_adjustment, 2)}"
            + (f" + leverage spread {pct(leverage_spread, 2)}" if leverage_spread else "") + f" = {pct(r, 3)}")
    secured_fixed = [i for i in cap.instruments if i.secured and i.rate_type == "fixed" and i.rate]
    if secured_fixed:
        comp = secured_fixed[0]
        r = comp.rate + market_adjustment + leverage_spread
        rates["secured_fixed"] = NewDebtRate(
            "Secured fixed-rate notes", r,
            f"{comp.name} coupon {pct(comp.rate, 2)} + market adjustment {pct(market_adjustment, 2)} = {pct(r, 2)}")
    return rates
