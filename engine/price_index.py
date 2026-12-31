"""Government price indexes that stand in for a segment's price when neither the 10-K nor the web gives one.

    attach(history, industry, live)     puts an index on every segment, for engine/segment_build.py
    annual(observations)                {year: average}, from FRED's monthly numbers

The index comes from the list below: the one the AI picked for the segment when it read the 10-K, otherwise the industry's.
The yearly averages are saved in defaults/price_index.json (made 2026-12-26), so a build never waits for FRED; live numbers
replace them when FRED answers. Calendar years are used for fiscal years, so these prices are estimates.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import segments as S

SAVED = Path(__file__).resolve().parent.parent / "defaults" / "price_index.json"
GENERAL = "CPIAUCSL"
MIN_MONTHS = 10                  # a year with this many months is averaged (October 2025 was never published)
SERIES = {
    "CPIAUCSL": "consumer prices", "CUSR0000SAF11": "grocery prices", "CUSR0000SEFV": "restaurant prices",
    "CUSR0000SEHB": "hotel prices", "CUSR0000SAM2": "medical care prices", "CUSR0000SETA01": "new vehicle prices",
    "PCU622622": "hospital prices", "WPU156": "medical device prices", "WPU06": "chemical prices",
    "WPU061": "industrial chemical prices", "WPU091": "paper and packaging prices", "WPU101": "iron and steel prices",
    "WPU1017": "steel mill product prices", "WPU102": "nonferrous metal prices", "WPU10": "metal product prices",
    "WPU114": "general machinery prices", "WPU1141": "pump and compressor prices", "WPU112": "construction machinery prices",
    "WPU117": "electrical equipment prices", "WPU1178": "electronic component prices",
    "PCU334513334513": "industrial instrument prices", "PCU334413334413": "semiconductor prices",
    "WPU1411": "motor vehicle prices", "WPU1412": "motor vehicle parts prices", "WPU1413": "truck and bus body prices",
    "WPU142": "aircraft and aircraft equipment prices", "WPU0712": "tire prices", "WPU072": "plastic product prices",
    "WPU08": "lumber and wood prices", "WPU13": "cement, glass and concrete prices", "WPU02": "processed food prices",
    "WPU03": "textile and apparel prices", "WPU12": "furniture and appliance prices", "WPU0543": "electricity prices",
    "WPU0531": "natural gas prices", "WPU0561": "crude oil prices", "WPU057": "refined fuel prices",
    "PCU484484": "trucking prices", "PCU4841224841221": "less-than-truckload prices", "PCU482482": "rail freight prices",
    "PCU481481": "airline prices", "PCU483483": "shipping prices", "PCU492492": "parcel delivery prices",
    "PCU493493": "warehousing prices", "PCU518210518210": "data hosting prices", "PCU5112105112105": "software prices",
    "PCU5324125324121": "construction equipment rental prices",
    "PCU562111562111": "solid waste collection prices", "PCU488510488510": "freight broker prices",
    "PCU721120721120": "casino hotel prices", "PCU713110713110": "theme park prices", "PCU713940713940": "fitness club prices",
    "PCU622210622210": "psychiatric hospital prices", "PCU623110623110": "nursing home prices",
    "PCU621511621511": "medical laboratory prices", "PCU32543254": "medicine prices", "PCU517312517312": "wireless prices",
    "PCU517311517311": "wired telecom prices", "PCU515120515120": "TV station prices", "PCU561612561612": "security service prices",
    "PCU5239205239201": "fund management prices", "WPU571": "machinery and parts wholesale prices",
    "PCU486110486110": "oil pipeline prices", "PCU213111213111": "well drilling prices", "PCU213112213112": "oilfield service prices",
    "WPU132": "cement, sand and stone prices", "CSUSHPISA": "home prices", "CES0500000003": "hourly pay",
}
INDUSTRY = {
    "Transportation": "PCU484484", "Industrials and manufacturing": "WPU114", "Chemicals": "WPU06", "Oil and gas": "WPU0561",
    "Metals and mining": "WPU10", "Retail and restaurants": "CPIAUCSL", "Homebuilding and building materials": "WPU13",
    "Autos": "WPU1412", "Paper and packaging": "WPU091", "Food, beverage and agriculture": "WPU02",
    "Utilities and power": "WPU0543", "Technology": "WPU117", "Software": "PCU5112105112105", "Aerospace and defense": "WPU142", "Healthcare": "PCU622622",
    "Leisure, gaming and hotels": "CUSR0000SEHB",
}


@dataclass
class Index:
    sid: str
    label: str
    values: dict                 # {year: average}

    @property
    def url(self) -> str:
        return f"https://fred.stlouisfed.org/series/{self.sid}"


def menu() -> str:
    """The list the AI picks from."""
    return "; ".join(f"{k} = {v}" for k, v in SERIES.items())


def annual(obs: dict) -> dict:
    by = {}
    for day, v in obs.items():
        by.setdefault(int(day[:4]), []).append(v)
    return {y: sum(v) / len(v) for y, v in by.items() if len(v) >= MIN_MONTHS}


def _saved() -> dict:
    try:
        return json.loads(SAVED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def picks(h, industry: Optional[str]) -> dict:
    """{(segment, piece): series}: the AI's picks from the list, and ("", "") for everything else."""
    out = {k: sid for k, sid in getattr(h, "price_series", {}).items() if sid in SERIES}
    out[("", "")] = INDUSTRY.get(industry, GENERAL)
    return out


def missing(h, industry: Optional[str] = None) -> tuple:
    """The indexes whose saved averages stop before the history's last year: only these need FRED."""
    saved, last = _saved(), str(h.years[-1]) if h.years else ""
    return tuple(sorted({sid for sid in picks(h, industry).values() if last not in (saved.get(sid) or {})}))


def attach(h, industry: Optional[str] = None, live: Optional[dict] = None):
    """The history with an index for every segment. live: {series: fred.Series}, where FRED answered."""
    saved, out = _saved(), {}
    for key, sid in picks(h, industry).items():
        vals = {int(y): v for y, v in (saved.get(sid) or {}).items()}
        got = (live or {}).get(sid)
        if got is not None:
            vals.update(annual(got.obs))
        if vals:
            out[key] = Index(sid, SERIES[sid], vals)
    h.price_index = out
    return h


def of(h, segment: str, piece: str = "") -> Optional[Index]:
    got = getattr(h, "price_index", None) or {}
    for key in ((S._key(segment), S._key(piece)), (S._key(segment), ""), ("", "")):
        if key in got:
            return got[key]
    return None


def general(h) -> Optional[Index]:
    """Consumer prices: what a market's prices are measured against (engine/deep_build.py)."""
    vals = {int(y): v for y, v in (_saved().get(GENERAL) or {}).items()}
    return Index(GENERAL, SERIES[GENERAL], vals) if h.years and h.years[-1] in vals else None
