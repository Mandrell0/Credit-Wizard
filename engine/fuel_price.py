"""The price of fuel, for fuel costs and the fuel surcharge (CREDIT's XPO model: fuel = volume x diesel price).

Diesel for trucking and hauling, jet fuel for airlines: FRED's weekly prices, which are the EIA's. A past year is its average. A year
under way is the weeks seen, with the latest price for the rest; the years after hold the latest price: nobody forecasts fuel well.
Other fuels (a power plant's gas, a ship's fuel oil) have no price here, so those lines keep their usual method."""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

SAVED = Path(__file__).resolve().parent.parent / "defaults" / "fuel_price.json"      # yearly averages, for when FRED can't be reached
SERIES = {"GASDESW": "US diesel price", "WJFUELUSGULF": "US jet fuel price"}
PAGE = "https://fred.stlouisfed.org/series/"
FUEL = re.compile(r"\bfuel\b(?!\s+surcharge)", re.I)
JET = re.compile(r"\b(?:aircraft|jet|aviation) fuel|\bairlines?\b|\bair transport", re.I)
ROAD = re.compile(r"truck|freight|less-than-truckload|\bltl\b|\bdiesel\b|waste|hauling|fuel surcharge|school bus", re.I)
# what may stand beside "fuel" in a line that is fuel only: "Aircraft fuel and related taxes"
ALONE = re.compile(r"\b(?:aircraft|jet|aviation|diesel|vehicle|truck|fuel|expenses?|costs?|and|related|taxes|of|oil|total|net)\b|[^a-z]", re.I)
MIXED = 0.40                                     # the XPO model's estimate of the fuel inside "Fuel, operating expenses and supplies"


@dataclass
class Price:
    sid: str
    name: str
    past: dict = field(default_factory=dict)     # {year: average, $ a gallon}
    latest: float = 0.0
    day: str = ""

    def at(self, year: int) -> Optional[float]:
        return self.past[year] if year in self.past else self.latest if self.past and year > max(self.past) else None

    def source(self) -> str:
        return f"FRED, {self.name} ({self.sid}), {self.day}: {PAGE}{self.sid}"


def which(h) -> Optional[str]:
    """The fuel this company buys: jet fuel, diesel, or None when the 10-K's lines don't say."""
    words = " ".join([h.company or ""] + [f"{x.segment} {x.item}" for x in h.lines])
    return None if not any(x.kind == "cost" and FUEL.search(x.item) for x in h.lines) else \
        "WJFUELUSGULF" if JET.search(words) else "GASDESW" if ROAD.search(words) else None


def fuel_only(item: str) -> bool:
    return bool(FUEL.search(item)) and not ALONE.sub("", item.split(": ")[-1])


def from_weeks(sid: str, obs: dict) -> Optional[Price]:
    """obs: {"YYYY-MM-DD": $ a gallon}. A year with less than half its weeks at the start is left out."""
    by = {}
    for day, v in obs.items():
        by.setdefault(int(day[:4]), {})[day] = v
    if not by:
        return None
    end, now = max(obs), max(by)
    past = {y: sum(v.values()) / len(v) for y, v in by.items() if y < now and len(v) >= 26}
    done = min(1.0, dt.date.fromisoformat(end).timetuple().tm_yday / 365)
    past[now] = done * sum(by[now].values()) / len(by[now]) + (1 - done) * obs[end]
    return Price(sid, SERIES[sid], {y: round(v, 4) for y, v in past.items()}, obs[end], end)


def saved(sid: str) -> Optional[Price]:
    try:
        d = json.loads(SAVED.read_text(encoding="utf-8"))[sid]
    except (OSError, ValueError, KeyError):
        return None
    return Price(sid, SERIES[sid], {int(y): v for y, v in d["past"].items()}, d["latest"], d["day"])


def attach(h, live: Optional[dict] = None):
    """h.fuel_price, when the company reports fuel the app has a price for. live: {series: fred.Series}, where FRED answered."""
    sid = which(h)
    got = (live or {}).get(sid) if sid else None
    new, old = from_weeks(sid, got.obs) if got is not None and got.obs else None, saved(sid) if sid else None
    if new and old:
        new.past = {**old.past, **new.past} if new.day >= old.day else {**new.past, **old.past}
        new = new if new.day >= old.day else old
    h.fuel_price = new or old
    return h


def ahead(price: Optional[Price], last: int, years: list) -> dict:
    """{last: , each year in years: } $ a gallon, or {} when one is missing."""
    out = {y: price.at(y) for y in [last, *years]} if price is not None else {}
    return out if out and all(out.values()) and last in price.past else {}
