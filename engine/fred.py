"""FRED (Federal Reserve Bank of St. Louis) data used across the app, beyond the refinancing check in rates.py:

- spreads: the ICE BofA option-adjusted spread (OAS) for each rating band, daily (relative value). FRED may only
  publish the last 3 years of ICE BofA data, so ranges are over SPREAD_YEARS;
- SOFR, today's floating-rate base (a check on the model's SOFR);
- Treasury yields (constant maturity), a backup when the Treasury's own site does not answer;
- industry demand: one series per industry (e.g. truck tonnage for transportation), monthly or quarterly from 2005,
  to put next to the revenue build's volume growth and to show how far the industry fell in 2009 and 2020;
- wages: average hourly earnings for the industry's workers (a check on the cost build's wage inflation).

Every series is saved in data/fred_cache.json with the day it was fetched, so the app still works (with the date
shown) when FRED cannot be reached; tests use the saved copy only (CREDIT_OFFLINE_RATES). Only series names are sent.
The key is read by rates.fred_key() and never shown.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .rates import _get, fred_key

CACHE = Path(__file__).resolve().parent.parent / "data" / "fred_cache.json"
API = "https://api.stlouisfed.org/fred/{what}?series_id={sid}&api_key={key}&file_type=json"
PAGE = "https://fred.stlouisfed.org/series/{sid}"

# rating band -> OAS series
OAS = {"HY": "BAMLH0A0HYM2", "BBB": "BAMLC0A4CBBB", "BB": "BAMLH0A1HYBB", "B": "BAMLH0A2HYB", "CCC": "BAMLH0A3HYC"}
SOFR = "SOFR"
TREASURY = {1: "DGS1", 2: "DGS2", 3: "DGS3", 5: "DGS5", 7: "DGS7", 10: "DGS10", 20: "DGS20", 30: "DGS30"}

# industry (engine.default_history groups) -> (demand series, what it measures in plain words)
DEMAND = {
    "Transportation": ("TRUCKD11", "truck tonnage (freight hauled by trucks)"),
    "Industrials and manufacturing": ("IPMAN", "US manufacturing output"),
    "Chemicals": ("IPG325S", "US chemical output"),
    "Oil and gas": ("IPG211S", "US oil and gas production"),
    "Metals and mining": ("IPG331S", "US primary metals output"),
    "Retail and restaurants": ("RSXFS", "US retail sales (in dollars)"),
    "Homebuilding and building materials": ("HOUST", "US housing starts"),
    "Autos": ("TOTALSA", "US vehicle sales"),
    "Paper and packaging": ("IPG322S", "US paper output"),
    "Food, beverage and agriculture": ("IPG311A2S", "US food, beverage and tobacco output"),
    "Utilities and power": ("IPUTIL", "US electric and gas utility output"),
    "Technology": ("IPG334S", "US computer and electronics output"),
    "Aerospace and defense": ("IPG3364S", "US aerospace output"),
    "Consumer products": ("IPCONGD", "US consumer goods output"),
    "Healthcare": ("DHLCRC1Q027SBEA", "US health care spending (in dollars)"),
}
# industries whose revenue follows prices more than volume -> (price series, what it is), shown with the demand
PRICES = {
    "Oil and gas": [("DCOILWTICO", "WTI crude oil price ($ a barrel)"),
                    ("DHHNGSP", "Henry Hub natural gas price ($ per million BTU)")],
}
# extra downturn years for an industry (the 2015-16 oil price collapse hit energy, not the whole economy)
EXTRA_DOWNTURNS = {"Oil and gas": (2015, 2016)}
# industry -> average hourly earnings series (all employees) for its workers
WAGES = {
    "Transportation": "CES4300000003", "Retail and restaurants": "CES4200000003",
    "Oil and gas": "CES1000000003", "Metals and mining": "CES1000000003",
    "Homebuilding and building materials": "CES2000000003", "Utilities and power": "CES4422000003",
    "Media and telecom": "CES5000000003", "Leisure, gaming and hotels": "CES7000000003",
    "Healthcare": "CES6500000003", "Wholesale and distribution": "CES4142000003",
    "Business services": "CES6000000003", "Financial services": "CES5500000003",
}
MANUFACTURING_WAGES = "CES3000000003"        # every other manufacturing group
ALL_WAGES = "CES0500000003"                  # no industry: all private-sector workers
DOWNTURNS = (2009, 2020)
SPREAD_YEARS = 3                             # the ICE BofA history FRED publishes


def wage_series(industry: Optional[str]) -> str:
    if industry in WAGES:
        return WAGES[industry]
    return MANUFACTURING_WAGES if industry in DEMAND else ALL_WAGES


@dataclass
class Series:
    sid: str
    title: str = ""
    units: str = ""
    frequency: str = ""
    obs: dict = field(default_factory=dict)          # {"YYYY-MM-DD": value as FRED gives it}
    fetched: str = ""

    @property
    def url(self) -> str:
        return PAGE.format(sid=self.sid)

    def source(self) -> str:
        d = self.latest()
        return (f"FRED, {self.title or self.sid} ({self.sid})" + (f", latest {d[0]}" if d else "") +
                f": {self.url}")

    def latest(self) -> Optional[tuple]:
        return (max(self.obs), self.obs[max(self.obs)]) if self.obs else None

    def on_or_before(self, day: dt.date) -> Optional[tuple]:
        keys = [k for k in self.obs if k <= day.isoformat()]
        return (max(keys), self.obs[max(keys)]) if keys else None

    def since(self, day: dt.date) -> list:
        return [v for k, v in sorted(self.obs.items()) if k >= day.isoformat()]

    def annual(self) -> dict:
        """Calendar-year averages, full years only (12 months, 4 quarters or most trading days)."""
        by = {}
        for k, v in self.obs.items():
            by.setdefault(int(k[:4]), []).append(v)
        need = {"Monthly": 12, "Quarterly": 4}.get(self.frequency, 200)
        return {y: statistics.fmean(v) for y, v in by.items() if len(v) >= need}

    def growth(self) -> dict:
        """Year-over-year change of the calendar-year average (0.05 = +5%)."""
        a = self.annual()
        return {y: a[y] / a[y - 1] - 1 for y in a if y - 1 in a and a[y - 1]}

    def last12_growth(self) -> Optional[tuple]:
        """(latest date, change of the latest 12 months' average over the 12 before), for the year in progress."""
        ks = sorted(self.obs)
        n = {"Monthly": 12, "Quarterly": 4}.get(self.frequency)
        if not n or len(ks) < 2 * n:
            return None
        now, before = ks[-n:], ks[-2 * n:-n]
        b = statistics.fmean(self.obs[k] for k in before)
        return ks[-1], (statistics.fmean(self.obs[k] for k in now) / b - 1) if b else None

    def percentile(self, value: float, day: dt.date) -> Optional[float]:
        """Share of the readings since `day` below `value` (0-100)."""
        xs = self.since(day)
        return 100.0 * sum(1 for x in xs if x < value) / len(xs) if xs else None


def _fetch(sid: str, start: str, timeout: float) -> Series:
    key = fred_key()
    if not key:
        raise RuntimeError("no FRED key")
    meta = json.loads(_get(API.format(what="series", sid=sid, key=key), timeout))["seriess"][0]
    obs = json.loads(_get(API.format(what="series/observations", sid=sid, key=key) + f"&observation_start={start}",
                          timeout)).get("observations", [])
    return Series(sid, meta.get("title", ""), meta.get("units_short", ""), meta.get("frequency", ""),
                  {o["date"]: float(o["value"]) for o in obs if o.get("value") not in (None, "", ".")})


def start_for(sid: str, today: dt.date) -> str:
    if sid in OAS.values():
        return (today - dt.timedelta(days=round(365.25 * SPREAD_YEARS) + 7)).isoformat()
    if sid in TREASURY.values() or sid == SOFR:
        return (today - dt.timedelta(days=60)).isoformat()
    return "2005-01-01"                                            # back past 2009 for the downturns


def load(sids: list, today: Optional[dt.date] = None, cache: Path = CACHE, fetch: Optional[bool] = None,
         timeout: float = 10.0) -> dict:
    """{series id: Series}: the saved copy, refreshed once a day where FRED answers. A series that is neither
    saved nor reachable is left out (the caller says so)."""
    today = today or dt.date.today()
    if fetch is None:
        fetch = not os.environ.get("CREDIT_OFFLINE_RATES")
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    out, changed = {}, False
    for sid in dict.fromkeys(sids):
        s = Series(**saved[sid]) if sid in saved else None
        if fetch and (s is None or s.fetched < today.isoformat()):
            try:
                new = _fetch(sid, start_for(sid, today), timeout)
                if new.obs:
                    new.fetched = today.isoformat()
                    s, changed = new, True
            except Exception:
                pass                                    # offline or FRED busy: keep the saved copy
        if s is not None:
            out[sid] = s
    if changed:
        try:
            saved.update({k: v.__dict__ for k, v in out.items()})
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(saved), encoding="utf-8")
        except OSError:
            pass
    return out


def downturn_years(industry: Optional[str] = None) -> tuple:
    return tuple(sorted(set(DOWNTURNS) | set(EXTRA_DOWNTURNS.get(industry, ()))))


def downturn_falls(s: Series, industry: Optional[str] = None) -> dict:
    """How far the series' yearly average changed in each downturn year (negative = fell)."""
    g = s.growth()
    return {y: g[y] for y in downturn_years(industry) if y in g}


# ------------------------------------------------------------------------------- spread for a single rating notch
# FRED only has the ICE BofA spreads by letter grade. Each letter index is about the middle notch of its three
# (BB = BB+, BB, BB-), so a notch's spread is estimated between the two neighbouring letter indices, the same
# proportion wider per notch (geometric: spreads widen by a ratio, not by a fixed number of bp, down the scale).
NOTCHES = ["BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-", "CCC+"]
CENTRE = {"BBB": 1, "BB": 4, "B": 7, "CCC": 10}          # positions in NOTCHES (CCC as if one past CCC+)


@dataclass
class NotchSpread:
    rating: str
    series: Series                 # the estimate every day both indices have a value (percent, as FRED gives)
    between: tuple                 # the letter indices used, e.g. ("BBB", "BB"); one only when it is the index
    weight: float                  # share of the way from between[0] to between[1]
    how: str                       # plain words, shown under the number


def notch_key(rating: str) -> Optional[str]:
    r = (rating or "").upper().replace(" ", "")
    if r in NOTCHES:
        return r
    if r.startswith("C"):
        return "CCC"
    return None


def notch_spread(rating: str, series: dict) -> Optional[NotchSpread]:
    """The rating's spread estimated from the letter indices in `series` ({band: Series}); None when it can't be.
    Middle notches (BBB, BB, B) are their index; BBB+ and higher use the BBB index (there is no A index here);
    CCC+ and lower use the CCC index (ICE and S&P don't split CCC meaningfully)."""
    key = notch_key(rating)
    if key is None:
        return None
    if key == "CCC" or key == "CCC+":
        lo = hi = "CCC"
    elif key == "BBB+":
        lo = hi = "BBB"
    else:
        pos = NOTCHES.index(key)
        lo = max((g for g, c in CENTRE.items() if c <= pos), key=CENTRE.get)
        hi = min((g for g, c in CENTRE.items() if c >= pos), key=CENTRE.get)
    a, b = series.get(lo), series.get(hi)
    if not a or not a.obs or not b or not b.obs:
        return None
    if lo == hi:
        why = ("its own letter index" if key in CENTRE else
               "the BBB index (there is no A index to estimate from)" if lo == "BBB" else
               "the CCC index (CCC ratings aren't split by notch)")
        return NotchSpread(rating, a, (lo,), 0.0, f"{rating} uses {why}.")
    w = (NOTCHES.index(key) - CENTRE[lo]) / (CENTRE[hi] - CENTRE[lo])
    obs = {d: a.obs[d] ** (1 - w) * b.obs[d] ** w for d in a.obs if d in b.obs and a.obs[d] > 0 and b.obs[d] > 0}
    est = Series(f"{rating} estimate", f"{rating} spread estimated from the ICE BofA {lo} and {hi} indices",
                 "Percent", a.frequency, obs, a.fetched)
    near = hi if w > 0.5 else lo
    how = (f"Estimated: {rating} is {'one notch' if min(w, 1 - w) < 0.5 else 'two notches'} from the {near} "
           f"index, so it sits {w:.0%} of the way from the {lo} index to the {hi} index (each notch the same "
           f"proportion wider). FRED only publishes the indices by letter grade.")
    return NotchSpread(rating, est, (lo, hi), w, how)
