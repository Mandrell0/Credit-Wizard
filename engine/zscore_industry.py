"""The Altman Z-score judged against the company's own industry.

1. Which Altman version: from the company's SEC industry code (SIC). Manufacturers (codes 2000-3999) get the
   original Z (Altman built it on public manufacturers); banks, insurers and other financial companies (6000-6799)
   get none (Altman's models leave them out: their balance sheets are mostly loans and deposits); everyone else
   gets Z" (built for non-manufacturers and service companies).
2. Where the company ranks among its industry's US public companies with at least MIN_ASSETS_MM of assets (the
   size of a high-yield issuer; smaller ones, such as drug researchers with no sales yet, would drag the industry
   down), each one's newest full year, from SEC figures.
3. The industry's own lines, from the industry's past defaults (each defaulted company's score in its last
   fiscal year before default):
     distress line = the score that three in four of the industry's defaults were at or below;
     safe line     = the industry's median company, when that is above the distress line.
   With fewer than MIN_DEFAULTS defaults in the industry, Altman's standard lines are kept.

The figures are built outside the app by defaults/scripts/zscore_industry.py into defaults/zscore_industry.json.
"""

from __future__ import annotations

import bisect
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import zscore as zs
from .default_history import industry_of_sic

DATA = Path(__file__).resolve().parents[1] / "defaults" / "zscore_industry.json"
MIN_DEFAULTS = 10
MIN_ASSETS_MM = 500                   # peers: total assets of at least $500mm
KEY = {zs.Z_DOUBLE_PRIME: "zpp", zs.Z_ORIGINAL: "z"}
FINANCIAL = "n.a. (financial company)"


def formula_for_sic(sic) -> tuple:
    """(formula or None, why in plain words)."""
    try:
        code = int(sic)
    except (TypeError, ValueError):
        return zs.Z_DOUBLE_PRIME, ("no SEC industry code was found, so the general version for non-manufacturers "
                                   "is used")
    if code == 6798:
        return None, (f"its industry code {code} is a real estate investment trust (REIT), which Altman's models leave out "
                      "with the financial companies")
    if 6000 <= code <= 6799:
        return None, (f"its industry code {code} is a bank, insurer or other financial company, which Altman's "
                      "models leave out")
    if 2000 <= code <= 3999:
        return zs.Z_ORIGINAL, f"its industry code {code} is manufacturing, the kind of company the original Z was built on"
    return zs.Z_DOUBLE_PRIME, (f"its industry code {code} is not manufacturing, and Z\" was built for "
                               "non-manufacturers and service companies")


@lru_cache(maxsize=1)
def _data() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}


def _quantile(xs: list, q: float) -> Optional[float]:
    if not xs:
        return None
    xs = sorted(xs)
    i = q * (len(xs) - 1)
    lo = int(i)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


@dataclass
class IndustryLines:
    industry: str
    formula: str
    n_peers: int
    peer_median: Optional[float]
    n_defaults: int
    default_median: Optional[float]
    distress: float                   # below: distress
    safe: float                       # above: safe
    own_lines: bool                   # True: the industry's lines; False: Altman's standard lines
    built: str = ""
    peer_years: tuple = ()

    def zone(self, score: float) -> str:
        if score > self.safe:
            return zs.SAFE
        if score < self.distress:
            return zs.DISTRESS
        return zs.GREY

    def rank(self, score: float) -> Optional[float]:
        """Share of the industry's companies with a lower score (0-100)."""
        peers = _peers(self.industry, self.formula)
        if not peers:
            return None
        return 100.0 * bisect.bisect_left(sorted(peers), score) / len(peers)


def _peers(industry: Optional[str], formula: str) -> list:
    """The industry's scores for this formula, companies with at least MIN_ASSETS_MM of assets."""
    rows = _data().get("industries", {}).get(industry or "", {}).get("peers", {}).get(KEY[formula]) or []
    return sorted(r[0] for r in rows if isinstance(r, list) and (r[1] or 0) >= MIN_ASSETS_MM)


def lines_for(industry: Optional[str], formula: str) -> Optional[IndustryLines]:
    """The industry's peers and lines for this formula; None when there is no industry data."""
    d = _data()
    g = d.get("industries", {}).get(industry or "")
    if not g:
        return None
    k = KEY[formula]
    peers = _peers(industry, formula)
    defs = [x[k] for x in g.get("defaults", []) if x.get(k) is not None]
    std_safe, std_distress = zs.ZONES[formula]
    med = _quantile(peers, 0.5)
    own = len(defs) >= MIN_DEFAULTS
    distress = _quantile(defs, 0.75) if own else std_distress
    safe = med if own and med is not None else std_safe
    if own and (med is None or med <= distress):      # the typical company sits below the defaults' line:
        own, distress, safe = False, std_distress, std_safe    # no clean split, so Altman's standard lines
    return IndustryLines(industry, formula, len(peers), med, len(defs), _quantile(defs, 0.5), round(distress, 2),
                         round(safe, 2), own, d.get("built", ""), tuple(d.get("peer_years", ())))


def industry_for_sic(sic) -> Optional[str]:
    return industry_of_sic(sic)
