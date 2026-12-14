"""Market rates for the refinancing estimate (Addendum 3 j): the US Treasury yield curve and the market yield for
a rating, both free and with no key.

- Treasury: the Treasury's daily par yield curve (home.treasury.gov), one file per year; if that site does not
  answer, the same constant-maturity yields from FRED (DGS1 ... DGS30).
- Rating yields: the ICE BofA US High Yield indices' effective yields on FRED (BB, B, CCC; BBB for comparison).

FRED's keyless download does not answer from every network; with a free FRED API key (FRED_API_KEY in the
environment, the Streamlit secrets or .env) the official API is used instead.

Both are saved in data/rates_cache.json with the day they were fetched, so the app still works (with the date shown)
when the internet is not reachable. Nothing about the user or the company is sent: only the series names.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

CACHE = Path(__file__).resolve().parent.parent / "data" / "rates_cache.json"
AGENT = {"User-Agent": "CreditWizard research script"}
TREASURY_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                "{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv")
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={start}"
FRED_API = ("https://api.stlouisfed.org/fred/series/observations?series_id={sid}&api_key={key}&file_type=json"
            "&observation_start={start}")
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
TENORS = {"1 Yr": 1, "2 Yr": 2, "3 Yr": 3, "5 Yr": 5, "7 Yr": 7, "10 Yr": 10, "20 Yr": 20, "30 Yr": 30}
FRED_TREASURY = {1: "DGS1", 2: "DGS2", 3: "DGS3", 5: "DGS5", 7: "DGS7", 10: "DGS10", 20: "DGS20", 30: "DGS30"}
INDEX = {"BBB": "BAMLC0A4CBBBEY", "BB": "BAMLH0A1HYBBEY", "B": "BAMLH0A2HYBEY", "CCC": "BAMLH0A3HYCEY"}
INDEX_NAME = {"BBB": "ICE BofA BBB US Corporate Index", "BB": "ICE BofA BB US High Yield Index",
              "B": "ICE BofA Single-B US High Yield Index", "CCC": "ICE BofA CCC & Lower US High Yield Index"}


@dataclass
class Rates:
    treasury: dict = field(default_factory=dict)     # {"YYYY-MM-DD": {years: yield as a fraction}}
    index: dict = field(default_factory=dict)        # {"BB": {"YYYY-MM-DD": yield as a fraction}}
    fetched: dict = field(default_factory=dict)      # {"treasury 2026": "YYYY-MM-DD", "index BB": ...}
    offline: list = field(default_factory=list)      # what could not be fetched this time (the saved copy is used)

    def _on_or_before(self, series: dict, day: dt.date) -> Optional[str]:
        keys = [k for k in series if k <= day.isoformat()]
        return max(keys) if keys else None

    def treasury_yield(self, day: dt.date, years: float) -> Optional[tuple]:
        """(yield, the date it is from) for a term in years on a day (the last trading day on or before it),
        read along the curve between the published terms."""
        k = self._on_or_before(self.treasury, day)
        if k is None:
            return None
        curve = sorted((float(t), v) for t, v in self.treasury[k].items())
        if not curve:
            return None
        if years <= curve[0][0]:
            return curve[0][1], k
        for (t0, y0), (t1, y1) in zip(curve, curve[1:]):
            if t0 <= years <= t1:
                return y0 + (y1 - y0) * (years - t0) / (t1 - t0), k
        return curve[-1][1], k

    def index_yield(self, grade: str, day: dt.date) -> Optional[tuple]:
        series = self.index.get(grade) or {}
        k = self._on_or_before(series, day)
        return (series[k], k) if k else None


def grade_of(rating: str) -> Optional[str]:
    """'BB-' -> 'BB'; 'BBB+' -> 'BBB'; 'B' -> 'B'; 'CCC+' / 'CC' -> 'CCC'."""
    r = (rating or "").upper().rstrip("+-").strip()
    if r.startswith("BBB"):
        return "BBB"
    if r.startswith("BB"):
        return "BB"
    if r == "B":
        return "B"
    if r.startswith("C"):
        return "CCC"
    return None


def _get(url: str, timeout: float) -> str:
    return urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout).read().decode("utf-8")


def _treasury_year(year: int, timeout: float) -> dict:
    out = {}
    for row in csv.DictReader(io.StringIO(_get(TREASURY_URL.format(y=year), timeout))):
        try:
            day = dt.datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        curve = {str(t): float(row[c]) / 100 for c, t in TENORS.items() if row.get(c) not in (None, "", "N/A")}
        if curve:
            out[day] = curve
    return out


def fred_key() -> str:
    """The free FRED API key, if one is set: the environment, then the Streamlit secrets (the live app), then .env.
    Never shown or logged."""
    key = os.environ.get("FRED_API_KEY", "").strip()
    if key:
        return key
    try:
        import streamlit as st
        key = str(st.secrets.get("FRED_API_KEY", "")).strip()
        if key:
            return key
    except Exception:
        pass
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "FRED_API_KEY":
                return value.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _fred(sid: str, start: str, timeout: float) -> dict:
    key = fred_key()
    if key:
        out = {}
        for o in json.loads(_get(FRED_API.format(sid=sid, key=key, start=start), timeout)).get("observations", []):
            if o.get("value") not in (None, "", "."):
                out[o["date"]] = float(o["value"]) / 100
        return out
    out = {}
    for row in csv.reader(io.StringIO(_get(FRED_URL.format(sid=sid, start=start), timeout))):
        if len(row) == 2 and row[0][:1].isdigit() and row[1] not in ("", "."):
            out[row[0]] = float(row[1]) / 100
    return out


def _treasury_year_fred(year: int, timeout: float) -> dict:
    """The same constant-maturity yields from FRED (the Fed's copy of the Treasury's numbers): the backup when the
    Treasury's site does not answer. Needs the FRED key."""
    if not fred_key():
        raise RuntimeError("no FRED key")
    out = {}
    for years, sid in FRED_TREASURY.items():
        for day, v in _fred(sid, f"{year}-01-01", timeout).items():
            if day.startswith(str(year)):
                out.setdefault(day, {})[str(years)] = v
    if not out:
        raise RuntimeError("no Treasury yields on FRED")
    return out


def load(years: list, grades: list, today: Optional[dt.date] = None, cache: Path = CACHE,
         fetch: Optional[bool] = None, timeout: float = 8.0) -> Rates:
    """The rates for the years and rating grades asked for: from the saved copy, refreshed from the internet where
    the copy is missing or (for the current year) older than today. fetch=False: the saved copy only."""
    today = today or dt.date.today()
    if fetch is None:
        fetch = not os.environ.get("CREDIT_OFFLINE_RATES")
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    r = Rates(saved.get("treasury", {}), saved.get("index", {}), saved.get("fetched", {}))
    changed = False
    for y in sorted(set(years)):
        tag = f"treasury {y}"
        stale = tag not in r.fetched or (y >= today.year and r.fetched[tag] < today.isoformat())
        if fetch and stale:
            for get in (_treasury_year, _treasury_year_fred):     # the Treasury's site, else FRED
                try:
                    r.treasury.update(get(y, timeout))
                    r.fetched[tag] = today.isoformat()
                    changed = True
                    break
                except Exception:
                    pass
            else:
                r.offline.append(f"Treasury yields for {y}")
        elif stale:
            r.offline.append(f"Treasury yields for {y}")
    for g in sorted(set(x for x in grades if x in INDEX)):
        tag = f"index {g}"
        stale = r.fetched.get(tag, "") < today.isoformat()
        if fetch and stale:
            try:
                got = _fred(INDEX[g], (today - dt.timedelta(days=45)).isoformat(), timeout)
                if got:
                    r.index.setdefault(g, {}).update(got)
                    r.fetched[tag] = today.isoformat()
                    changed = True
            except Exception:
                r.offline.append(f"the {g} index yield")
        elif stale:
            r.offline.append(f"the {g} index yield")
    if changed:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"treasury": r.treasury, "index": r.index, "fetched": r.fetched}),
                             encoding="utf-8")
        except OSError:
            pass                                     # a read-only server: the rates still work for this run
    return r
