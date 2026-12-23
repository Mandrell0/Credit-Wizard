"""Rate scenario test: what a move in interest rates (and, if wanted, in high yield spreads) does to each bond and to
the whole portfolio.

    run(valued, rate_bp, spread_bp, today) -> Scenario     each bond's price and dollar change, and the total
    ladder(valued, shifts, spread_bp, today) -> {shift: $} the portfolio's change at several shifts

How a bond is repriced. A bond's yield = Treasury rate + spread, so a rate move of r bp and a spread move of s bp move
its yield by r + s bp. Each bond is repriced exactly at its new yield:
- to maturity, using the yield that today's price gives to maturity plus the move; and to each call that can still
  happen (one today included, when the bond is callable already), at today's yield to worst plus the move. The lowest
  of those prices counts (price to worst), the way the market prices a callable bond. So when yields fall, a bond
  already priced to an early call gains little: the call caps it. A bond trading below its call price can still rise
  towards that price.
- Beside that, the textbook estimate from modified duration and convexity to today's worst date:
  % change = -D x dy + C x dy^2 / 2. Close to the exact repricing for small moves; it drifts for big moves and for
  callable bonds whose worst date changes.
Accrued interest does not change, so a position's dollar change = par x (new clean price - clean price now) / 100.

Limits (said on screen): a parallel shift of the whole Treasury curve; every bond's spread moves by the same amount;
no change in a company's own credit; prices from the sheet, price file or FINRA (or the purchase price when there's
no price now). High yield bonds often move less than one for one with Treasuries, because spreads tend to widen when
rates fall in a scare and tighten when rates rise with a strong economy; the spread box tests that.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Optional

from . import bond_math as bm

PRESETS = (-100, -50, -25, 25, 50, 100)              # basis points
FEDWATCH_URL = "https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool"
FOMC_CALENDAR_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"


@dataclass
class Move:
    label: str
    company: str
    cusip: str
    par: float
    price: float                    # clean price now
    new_price: float                # clean price after the move (price to worst)
    market_value: float             # $ now (clean + accrued) x par / 100
    change: float                   # $ change, exact repricing
    change_pct: float               # % of the position's market value
    duration: float                 # modified duration to today's worst date
    convexity: float
    estimate: float                 # $ change from duration and convexity
    worst_now: str                  # "maturity 2031-06-01" or "call 2027-06-01 at 103.56"
    worst_after: str
    note: str = ""                  # e.g. "no price now: repriced from its purchase price"


@dataclass
class Scenario:
    rate_bp: float
    spread_bp: float
    moves: list = field(default_factory=list)
    value_now: float = 0.0
    value_after: float = 0.0
    change: float = 0.0
    change_pct: Optional[float] = None
    estimate: float = 0.0           # $ change from duration and convexity, summed
    left_out: list = field(default_factory=list)    # "label: why"

    @property
    def shift_bp(self) -> float:
        return self.rate_bp + self.spread_bp


def _dates(calls_text: str, maturity: dt.date, settle: dt.date) -> list:
    """[(label, date, redemption price)]: maturity, then each call that can still happen (bond_math.call_rows)."""
    calls = bm.parse_calls(calls_text, maturity)
    return [(f"maturity {maturity.isoformat()}", maturity, 100.0)] + bm.call_rows(calls, maturity, settle)


def reprice(clean: float, coupon_pct: float, maturity: dt.date, calls_text: str, shift_bp: float,
            trade: Optional[dt.date] = None) -> tuple:
    """(new clean price, its worst date's label, worst date now's label, duration, convexity) after yields move
    shift_bp. Raises ValueError when the bond has matured."""
    settle = bm.settlement(trade or dt.date.today())
    if maturity <= settle:
        raise ValueError(f"the bond matured on {maturity.isoformat()}")
    rows = _dates(calls_text, maturity, settle)
    dy = shift_bp / 10000
    now = []
    for label, d, redeem in rows:
        y = bm.yield_from_price(clean, coupon_pct, maturity, settle, redeem, d)
        if y is None:
            continue
        now.append((y, label, d, redeem))
    worst = min(now)                                  # today's worst: the lowest yield
    # maturity at its own yield plus the move; a call at the worst yield plus the move: it caps the price near the
    # call price, and never stops a bond below that price from rising to it
    after = [(bm.clean_price((y if d == maturity else worst[0]) + dy, coupon_pct, maturity, settle, redeem, d), label)
             for y, label, d, redeem in now]
    new_price, worst_after = min(after)
    dur = bm.mod_duration(worst[0], coupon_pct, maturity, settle, worst[3], worst[2])
    cvx = bm.convexity(worst[0], coupon_pct, maturity, settle, worst[3], worst[2])
    return new_price, worst_after, worst[1], dur, cvx


def run(valued: list, rate_bp: float, spread_bp: float = 0.0, today: Optional[dt.date] = None) -> Scenario:
    """Each bond (engine.portfolio.value's Valued) repriced after rates move rate_bp and spreads spread_bp."""
    today = today or dt.date.today()
    out = Scenario(rate_bp, spread_bp)
    shift = rate_bp + spread_bp
    dy = shift / 10000
    for v in valued:
        p = v.p
        if v.price is None or p.coupon is None or p.maturity is None or not p.par or v.market_value is None:
            why = "no price" if v.price is None else "no coupon or maturity" if p.coupon is None or \
                p.maturity is None else "no par held" if not p.par else (v.problem or "no market value")
            out.left_out.append(f"{p.label}: {why}")
            continue
        try:
            new_price, worst_after, worst_now, dur, cvx = reprice(v.price, p.coupon, p.maturity, p.calls, shift, today)
        except (ValueError, ZeroDivisionError) as e:
            out.left_out.append(f"{p.label}: {e}")
            continue
        change = p.par * (new_price - v.price) / 100
        estimate = v.market_value * (-dur * dy + cvx * dy * dy / 2)
        note = "no price now: repriced from its purchase price" if v.price_source.startswith("purchase") else ""
        out.moves.append(Move(p.label, p.company, p.cusip, p.par, v.price, new_price, v.market_value, change,
                              change / v.market_value * 100, dur, cvx, estimate, worst_now, worst_after, note))
    out.value_now = sum(m.market_value for m in out.moves)
    out.change = sum(m.change for m in out.moves)
    out.estimate = sum(m.estimate for m in out.moves)
    out.value_after = out.value_now + out.change
    out.change_pct = out.change / out.value_now * 100 if out.value_now else None
    return out


def ladder(valued: list, shifts=PRESETS, spread_bp: float = 0.0, today: Optional[dt.date] = None) -> dict:
    """{rate shift in bp: the portfolio's $ change}, the same spread move at each."""
    return {s: run(valued, s, spread_bp, today).change for s in shifts}


def shift_words(rate_bp: float, spread_bp: float = 0.0) -> str:
    """'rates +50 bp' or 'rates -25 bp and spreads +100 bp'."""
    words = f"rates {rate_bp:+.0f} bp"
    if spread_bp:
        words += f" and spreads {spread_bp:+.0f} bp"
    return words
