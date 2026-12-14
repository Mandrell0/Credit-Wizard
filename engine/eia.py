"""EIA's Short-Term Energy Outlook (STEO): the US government's forecasts of oil and gas prices and production for
this year and next, updated every month. FRED has only the past; this is the forward view for energy companies'
price decks and volumes.

Free key from eia.gov/opendata (EIA_API_KEY in the environment, the Streamlit secrets or .env). Saved in
data/eia_cache.json with the day fetched, so the app works offline (tests use the saved copy only).
Only series names are sent.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import keys

CACHE = Path(__file__).resolve().parent.parent / "data" / "eia_cache.json"
API = "https://api.eia.gov/v2/steo/data/"
PAGE = "https://www.eia.gov/outlooks/steo/"
SERIES = {
    "WTIPUUS": "WTI crude oil price",
    "NGHHUUS": "Henry Hub natural gas price",
    "COPRPUS": "US crude oil production",
    "NGMPPUS": "US natural gas production (marketed)",
}
FIRST_YEAR = 2019


@dataclass
class Outlook:
    values: dict = field(default_factory=dict)      # {series id: {year: value}}
    units: dict = field(default_factory=dict)       # {series id: "dollars per barrel"}
    fetched: str = ""

    def source(self) -> str:
        return f"EIA Short-Term Energy Outlook (fetched {self.fetched}): {PAGE}"

    def forecast_years(self, today: dt.date) -> list:
        """This year (still partly a forecast) and the years after it."""
        ys = {y for v in self.values.values() for y in v}
        return sorted(y for y in ys if y >= today.year)


def _fetch(key: str, timeout: float) -> Outlook:
    q = [("api_key", key), ("frequency", "annual"), ("data[0]", "value"), ("start", str(FIRST_YEAR))]
    q += [("facets[seriesId][]", s) for s in SERIES]
    url = API + "?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"User-Agent": "CreditWizard research script"})
    rows = json.loads(urllib.request.urlopen(req, timeout=timeout).read())["response"]["data"]
    o = Outlook()
    for r in rows:
        if r.get("value") in (None, ""):
            continue
        o.values.setdefault(r["seriesId"], {})[int(r["period"])] = float(r["value"])
        o.units[r["seriesId"]] = r.get("unit", "")
    return o


def load(today: Optional[dt.date] = None, cache: Path = CACHE, fetch: Optional[bool] = None,
         timeout: float = 15.0) -> tuple:
    """(Outlook or None, message): the saved copy, refreshed once a day when a key is set."""
    today = today or dt.date.today()
    if fetch is None:
        fetch = not os.environ.get("CREDIT_OFFLINE_RATES")
    saved = None
    if cache.exists():
        d = json.loads(cache.read_text(encoding="utf-8"))
        saved = Outlook({k: {int(y): v for y, v in s.items()} for k, s in d["values"].items()}, d["units"],
                        d["fetched"])
    key = keys.secret(keys.EIA)
    if fetch and key and (saved is None or saved.fetched < today.isoformat()):
        try:
            o = _fetch(key, timeout)
            if o.values:
                o.fetched = today.isoformat()
                try:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_text(json.dumps({"values": o.values, "units": o.units, "fetched": o.fetched}),
                                     encoding="utf-8")
                except OSError:
                    pass
                return o, ""
        except Exception:
            pass
    if saved is None:
        return None, ("Add a free EIA key (EIA_API_KEY) to the secrets to see EIA's forecasts." if not key else
                      "EIA's forecasts could not be fetched right now.")
    return saved, ("" if saved.fetched >= today.isoformat() or not fetch else
                   f"EIA could not be reached{'' if key else ' (no EIA_API_KEY set)'}: the copy from "
                   f"{saved.fetched} is shown.")
