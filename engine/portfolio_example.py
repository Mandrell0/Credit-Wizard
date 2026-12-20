"""Prices for the example high yield portfolio (fixtures/portfolio_example), and nothing else.

    build(positions, finra_points, today) -> Example
        For each example bond: FINRA's trades when the app got some for its CUSIP (and then the purchase price is
        FINRA's price around the purchase date), otherwise a MADE-UP weekly price path from the example purchase
        price to the example end price in example_price_paths.csv. Made-up prices are labelled as such everywhere.

Used ONLY when the team ticks "Use the example high yield portfolio". Real holdings never get made-up prices: the
screen calls build() only for the example sheet, and build() refuses CUSIPs that are not in the example.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import random
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional

from . import bond_math as bm

FOLDER = Path(__file__).resolve().parent.parent / "fixtures" / "portfolio_example"
PATHS = FOLDER / "example_price_paths.csv"
MADE_UP = "example price path (made up, not a real trade)"
FINRA = "FINRA TRACE trades"
WEEKLY_MOVE = 0.35          # typical week-to-week wiggle of a made-up path, in price points
NEAR_DAYS = 10              # a FINRA trade this close to the purchase date sets the example's purchase price


def end_prices(path: Path = PATHS) -> dict:
    """{CUSIP: the made-up example price at the end of its path (today)}."""
    rows = csv.reader(io.StringIO(path.read_text(encoding="utf-8")))
    next(rows, None)
    return {r[0].strip().upper(): float(r[1]) for r in rows if len(r) >= 2 and r[0].strip()}


def made_up_path(cusip: str, start_day: dt.date, start_price: float, end_price: float, today: dt.date,
                 step_days: int = 7) -> list:
    """A made-up weekly path of clean prices: starts at the purchase price on the purchase date, ends at the end
    price today, with a repeatable wiggle in between (the same CUSIP always draws the same path)."""
    if start_day >= today:
        return []
    days, d = [], start_day
    while d < today:
        days.append(d)
        d += dt.timedelta(days=step_days)
    days.append(today)
    rng = random.Random(f"credit-example-{cusip}")
    walk = [0.0]
    for _ in days[1:]:
        walk.append(walk[-1] + rng.gauss(0, WEEKLY_MOVE))
    n = len(days) - 1
    out = []
    for i, day in enumerate(days):
        t = i / n if n else 1.0
        bridge = walk[i] - t * walk[-1]                         # pinned to 0 at both ends
        px = start_price + (end_price - start_price) * t + bridge
        out.append(bm.PricePoint(day.isoformat(), round(px, 3), cusip, None, MADE_UP))
    return out


def _price_near(points: list, day: dt.date) -> Optional[float]:
    """FINRA's price on or just before `day` (else just after), within NEAR_DAYS days."""
    best = None
    for pt in points:
        gap = abs((dt.date.fromisoformat(pt.day) - day).days)
        if gap <= NEAR_DAYS and (best is None or gap < best[0] or (gap == best[0] and pt.day <= day.isoformat())):
            best = (gap, pt.price)
    return best[1] if best else None


@dataclass
class Example:
    positions: list                                    # the example holdings, purchase prices set from FINRA if any
    points: list                                       # [PricePoint]: FINRA's trades and the made-up paths
    sources: dict = field(default_factory=dict)        # {first 8 of the CUSIP: where its prices came from}
    real: list = field(default_factory=list)           # companies priced by real trades (FINRA or a price file)
    made_up: list = field(default_factory=list)        # companies on a made-up path


def build(positions: list, finra_points: Optional[dict] = None, today: Optional[dt.date] = None,
          ends: Optional[dict] = None) -> Example:
    """The example's prices. finra_points: {CUSIP: [PricePoint]} of real trades the app has (FINRA's, or the team's
    price file), possibly empty. Real trades always win over the made-up path."""
    today = today or dt.date.today()
    ends = end_prices() if ends is None else ends
    finra_points = {k.upper()[:8]: v for k, v in (finra_points or {}).items()}
    out = Example([], [])
    for p in positions:
        cusip = (p.cusip or "").upper()
        if cusip not in ends:                                  # not an example bond: never made up
            out.positions.append(p)
            continue
        got = sorted(finra_points.get(cusip[:8]) or [], key=lambda x: x.day)
        if len(got) >= 2:
            buy = _price_near(got, p.purchase_date) if p.purchase_date else None
            out.positions.append(replace(p, purchase_price=round(buy, 3)) if buy else p)
            out.points += [replace(pt, cusip=cusip, source=pt.source or FINRA) for pt in got]
            out.sources[cusip[:8]] = got[-1].source or FINRA
            out.real.append(p.company)
            continue
        out.positions.append(p)
        if p.purchase_date and p.purchase_price:
            out.points += made_up_path(cusip, p.purchase_date, p.purchase_price, ends[cusip], today)
            out.sources[cusip[:8]] = MADE_UP
            out.made_up.append(p.company)
    return out
