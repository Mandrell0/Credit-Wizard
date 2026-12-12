"""Refinancing estimate for the next large maturity, and the general new-debt rate builder.

Next large maturity estimate (BUILD_PLAN section 10):
  low  = rate on the company's most recent secured borrowing (term loan B)
  high = today's coupon on the maturing debt
  mid  = low + a premium for a fixed-rate bond over a term loan
A Bloomberg yield to worst, if the user enters one, overrides the estimate.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Optional

from .explain import Explanation, money, pct
from .terms import CapitalStructure, Instrument

FIXED_OVER_FLOATING_PREMIUM = 0.0040   # default; editable
LARGE_SHARE = 0.10                     # "large" = at least 10% of total debt


def next_large_maturity(cap: CapitalStructure, after: Optional[dt.date] = None) -> Optional[Instrument]:
    after = after or cap.as_of
    candidates = [i for i in cap.instruments
                  if i.maturity_date and i.maturity_date > after and not i.is_revolver
                  and i.principal >= LARGE_SHARE * cap.total_debt]
    return min(candidates, key=lambda i: i.maturity_date) if candidates else None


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


def refinancing_estimate(cap: CapitalStructure, target: Optional[Instrument] = None,
                         premium: float = FIXED_OVER_FLOATING_PREMIUM,
                         bloomberg_ytw: Optional[float] = None) -> Optional[RefinancingEstimate]:
    target = target or next_large_maturity(cap)
    if target is None or target.rate is None:      # no coupon on the maturing debt: nothing to compare with
        return None
    latest = next((i for i in cap.instruments if i.is_latest_secured_borrowing and i.rate is not None), None)
    if latest is None:
        secured_floating = [i for i in cap.instruments if i.secured and i.rate_type == "floating" and i.rate]
        latest = secured_floating[0] if secured_floating else None
    low = latest.rate if latest else target.rate
    high = target.rate
    estimate = min(high, low + premium) if target.rate_type == "fixed" else low
    used, used_src = (bloomberg_ytw, "Bloomberg yield to worst (entered by user)") if bloomberg_ytw \
        else (estimate, "engine estimate")
    current = target.principal * target.rate
    new = target.principal * used
    steps = [
        f"Target: {target.name}, {money(target.principal)} due {target.maturity_date:%b %d, %Y} "
        f"(the next maturity of at least {pct(LARGE_SHARE, 0)} of total debt).",
        f"Low end {pct(low, 2)}: {latest.name if latest else 'n.a.'} rate, the most recent secured borrowing.",
        f"High end {pct(high, 2)}: today's coupon.",
        f"Estimate {pct(estimate, 2)} = low end + {pct(premium, 2)} premium for a fixed-rate bond over a term loan.",
    ]
    if bloomberg_ytw:
        steps.append(f"Bloomberg yield to worst {pct(bloomberg_ytw, 2)} overrides the estimate.")
    steps.append(f"Interest: {money(target.principal)} x {pct(used, 2)} = {money(new)} a year vs. {money(current)} "
                 f"today -> {'saves' if new < current else 'adds'} {money(abs(new - current))} a year.")
    exp = Explanation(
        title=f"Refinancing estimate: {target.name}",
        inputs={"Principal": money(target.principal), "Current coupon": pct(high, 2),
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
