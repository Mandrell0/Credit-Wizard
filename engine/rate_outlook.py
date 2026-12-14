"""Where interest rates are expected to go, from FRED, for the model's SOFR row and its refinancing rate.

- The Fed's own projections (the Summary of Economic Projections, published after four FOMC meetings a year): the
  median Fed funds rate expected at the end of this year and the next few (FRED FEDTARMD) and in the longer run
  (FEDTARMDLR). The path between today and each year-end is a straight line; past the last year it moves to the
  longer-run rate a year later and stays there.
- Today's Fed funds target range (DFEDTARU / DFEDTARL): SOFR trades a few basis points from its midpoint, and that
  gap (SOFR's last 20 days less the midpoint) is added to the Fed's path to give expected SOFR.
- ICE BofA effective yields by rating (BBB, BB, B, CCC): what a company with that rating pays on new bonds today.

Each fiscal year's SOFR is the average over its 365 days: actual SOFR for the days already past, the expected path
after. Only series names are sent to FRED.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

SEP, LONG_RUN, UPPER, LOWER = "FEDTARMD", "FEDTARMDLR", "DFEDTARU", "DFEDTARL"
YIELDS = {"BBB": "BAMLC0A4CBBBEY", "BB": "BAMLH0A1HYBBEY", "B": "BAMLH0A2HYBEY", "CCC": "BAMLH0A3HYCEY"}
YIELD_NAMES = {"BBB": "ICE BofA BBB US Corporate Index", "BB": "ICE BofA BB US High Yield Index",
               "B": "ICE BofA Single-B US High Yield Index", "CCC": "ICE BofA CCC & Lower US High Yield Index"}


@dataclass
class Outlook:
    sep: dict                        # {year: median Fed funds rate expected at year-end, %}
    sep_date: str                    # the FOMC meeting the projections come from
    long_run: Optional[float]        # %
    mid_now: float                   # today's target range midpoint, %
    mid_date: str
    changed: str = ""                # the day the target range last moved
    yields: dict = field(default_factory=dict)      # {"BB": (date, %)}

    def as_json(self) -> dict:
        return self.__dict__


def from_json(d: dict) -> Outlook:
    d = dict(d)
    d["sep"] = {int(k): v for k, v in d["sep"].items()}
    d["yields"] = {k: tuple(v) for k, v in d.get("yields", {}).items()}
    return Outlook(**d)


def load(fetch: Optional[bool] = None, today: Optional[dt.date] = None) -> Optional[Outlook]:
    """The outlook from FRED (saved copy when FRED can't be reached), or None when the Fed's projections are
    missing."""
    from . import fred
    s = fred.load([SEP, LONG_RUN, UPPER, LOWER] + list(YIELDS.values()), today=today, fetch=fetch)
    if SEP not in s or UPPER not in s or LOWER not in s or not s[SEP].obs:
        return None
    up, lo = s[UPPER].latest(), s[LOWER].latest()
    ups = sorted(s[UPPER].obs.items())
    changed = next((d for (d, v), (_, w) in zip(reversed(ups), reversed(ups[:-1])) if v != w), ups[0][0])
    lr = s[LONG_RUN].latest() if LONG_RUN in s and s[LONG_RUN].obs else (None, None)
    return Outlook(sep={int(k[:4]): v for k, v in s[SEP].obs.items()},
                   sep_date=lr[0] or max(s[SEP].obs), long_run=lr[1], mid_now=(up[1] + lo[1]) / 2,
                   mid_date=up[0], changed=changed,
                   yields={b: s[sid].latest() for b, sid in YIELDS.items() if sid in s and s[sid].obs})


def _policy_points(o: Outlook, today: dt.date) -> list:
    pts = [(today, o.mid_now)]
    for y in sorted(o.sep):
        d = dt.date(y, 12, 31)
        if d > today:
            pts.append((d, o.sep[y]))
    last = max(o.sep)
    if o.long_run is not None:
        pts.append((dt.date(last + 1, 12, 31), o.long_run))
    return pts


def _on(pts: list, d: dt.date) -> float:
    if d <= pts[0][0]:
        return pts[0][1]
    for (a, x), (b, y) in zip(pts, pts[1:]):
        if d <= b:
            return x + (y - x) * (d - a).days / (b - a).days
    return pts[-1][1]


def sofr_gap(sofr, o: Outlook) -> float:
    """SOFR's last 20 days less today's target midpoint (%), e.g. -0.02: only days since the target last moved."""
    xs = [v for k, v in sorted(sofr.obs.items()) if k >= (o.changed or "")][-20:]
    return (sum(xs) / len(xs) - o.mid_now) if xs else 0.0


def fiscal_sofr(sofr, o: Outlook, fy_ends: list, today: Optional[dt.date] = None) -> dict:
    """{fiscal year end (ISO): average SOFR over that year, decimal}."""
    today = today or dt.date.today()
    obs = sorted(sofr.obs.items()) if sofr is not None else []
    last_seen = dt.date.fromisoformat(obs[-1][0]) if obs else today
    start = max(today, last_seen)
    pts = _policy_points(o, start)
    gap = sofr_gap(sofr, o) if obs else 0.0
    known = dict(obs)
    out = {}
    for end in fy_ends:
        e = dt.date.fromisoformat(end)
        xs, carry = [], None
        for i in range(365):
            d = e - dt.timedelta(days=364 - i)
            k = d.isoformat()
            if d <= last_seen:
                carry = known.get(k, carry)
                if carry is None:                      # before the first saved day: the nearest one after
                    carry = next((v for kk, v in obs if kk >= k), None)
                xs.append(carry)
            else:
                xs.append(_on(pts, d) + gap)
        xs = [x for x in xs if x is not None]
        out[end] = round(sum(xs) / len(xs) / 100.0, 6) if xs else None
    return out


def band_for(leverage: Optional[float]) -> str:
    """A rating band from debt / EBITDA, as the agencies' leverage ranges roughly run (a starting point: the
    company's actual rating, where known, is better)."""
    if leverage is None:
        return "BB"
    return "BBB" if leverage < 2.0 else "BB" if leverage < 4.0 else "B" if leverage < 6.0 else "CCC"


def save_sample(o: Outlook, path: Path) -> None:
    path.write_text(json.dumps(o.as_json(), indent=1), encoding="utf-8")
