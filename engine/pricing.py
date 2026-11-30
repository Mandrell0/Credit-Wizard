"""Fair value of the bond (hold to maturity) and the market-implied default probability.

Fair value follows CREDIT's six steps:
  1. Dirty price      = clean price (YAS) + accrued interest (YAS invoice)
  2. Spread change    = fair spread (your RV analysis) - current spread (YAS)
  3. % price change   = -modified duration (YAS) x spread change
  4. Fair dirty price = dirty price x (1 + % price change)
  5. Fair clean price = fair dirty price - accrued interest
  6. Mispricing       = fair clean price - clean price  (positive = the bond looks cheap)

Market-implied PD = OAS / (1 - recovery). If it is higher than Bloomberg's PD
(DRSK), the market is charging more for default risk than the model sees, which
supports a buy.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .explain import Explanation


@dataclass
class FairValue:
    clean_price: float
    accrued: float
    dirty_price: float
    current_spread_bp: float
    fair_spread_bp: float
    spread_change_bp: float
    mod_duration: float
    price_change_pct: float      # 0.0172 = +1.72%
    fair_dirty: float
    fair_clean: float
    mispricing: float            # points
    explanation: Explanation

    @property
    def verdict(self) -> str:
        if abs(self.mispricing) < 0.005:
            return "fairly priced"
        return "cheap (trading below fair value)" if self.mispricing > 0 else "rich (trading above fair value)"


def fair_value(clean_price: float, accrued: float, mod_duration: float, current_spread_bp: float,
               fair_spread_bp: float) -> FairValue:
    dirty = clean_price + accrued
    d_spread = fair_spread_bp - current_spread_bp
    chg = -mod_duration * d_spread / 10000.0
    fair_dirty = dirty * (1 + chg)
    fair_clean = fair_dirty - accrued
    mis = fair_clean - clean_price
    steps = [
        f"Dirty price = clean {clean_price:.2f} + accrued {accrued:.2f} = {dirty:.2f}.",
        f"Spread change = fair {fair_spread_bp:.0f}bp - current {current_spread_bp:.0f}bp = {d_spread:+.0f}bp.",
        f"% price change = -{mod_duration:.2f} x {d_spread / 100:+.2f}% = {chg * 100:+.2f}%.",
        f"Fair dirty price = {dirty:.2f} x (1 {chg * 100:+.2f}%) = {fair_dirty:.2f}.",
        f"Fair clean price = {fair_dirty:.2f} - accrued {accrued:.2f} = {fair_clean:.2f}.",
        f"Mispricing = {fair_clean:.2f} - {clean_price:.2f} = {mis:+.2f} points.",
    ]
    exp = Explanation(title="Fair value (hold to maturity)", steps=steps,
                      assumptions=["Duration approximation: good for small spread moves; ignores convexity.",
                                   "Rates (Treasuries) are held constant; only the spread moves."],
                      is_estimate=True)
    return FairValue(clean_price, accrued, dirty, current_spread_bp, fair_spread_bp, d_spread, mod_duration, chg,
                     fair_dirty, fair_clean, mis, exp)


@dataclass
class ImpliedDefault:
    oas_bp: float
    recovery_pct: float
    implied_pd: Optional[float]      # 0.045 = 4.5% a year
    bloomberg_pd: Optional[float]
    verdict: str
    explanation: Explanation


def market_implied_pd(oas_bp: float, recovery_pct: float, bloomberg_pd: Optional[float]) -> ImpliedDefault:
    loss = 1 - recovery_pct / 100.0
    pd_ = (oas_bp / 10000.0) / loss if loss > 0 else None
    if pd_ is None or bloomberg_pd is None:
        verdict = "Enter the Bloomberg DRSK default rate to compare."
    elif pd_ > bloomberg_pd:
        verdict = ("The market prices in more default risk than Bloomberg's model, so the bond may be "
                   "overpricing the risk. This supports a buy.")
    elif pd_ < bloomberg_pd:
        verdict = ("The market prices in less default risk than Bloomberg's model, so the spread may not pay "
                   "enough for the risk. This argues against buying.")
    else:
        verdict = "The market and Bloomberg agree on the default risk."
    steps = [f"Market-implied PD = OAS {oas_bp:.0f}bp / (1 - {recovery_pct:.1f}% recovery) = "
             f"{'n.a.' if pd_ is None else f'{pd_ * 100:.2f}%'} a year."]
    if bloomberg_pd is not None and pd_ is not None:
        steps.append(f"Bloomberg DRSK PD {bloomberg_pd * 100:.2f}% -> {verdict}")
    exp = Explanation(title="Market-implied default probability", steps=steps,
                      assumptions=["Rough rule: the whole spread is treated as payment for default risk "
                                   "(no liquidity premium)."], is_estimate=True)
    return ImpliedDefault(oas_bp, recovery_pct, pd_, bloomberg_pd, verdict, exp)
