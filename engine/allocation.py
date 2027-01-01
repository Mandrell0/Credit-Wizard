"""How much the fund may hold of each thing (Milestone 21): bonds, Treasuries and cash, each rating tranche, each industry and
any one company. These numbers are the fund's to decide: change them here and every screen and flag follows.

    group_of("Oil and gas")        -> "Energy"      one of the fund's five industries (another name stays as written)
    check(summary, treasuries, cash) -> [Section]   each limit beside what is held now

A share that can't be known (Treasuries or cash not typed in, no bonds) is None, never 0."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

BONDS, TREASURIES, CASH = "Corporate bonds", "Treasuries", "Cash"
# the most the fund may hold, as a share of the whole portfolio
MIX_MAX = {BONDS: 0.80, TREASURIES: 0.40, CASH: 0.10}
COMPANY_MAX = 0.05
# the most, as a share of the corporate bonds
TRANCHE_MAX = {"BBB": 0.50, "BB": 0.50, "B": 0.20}
INDUSTRIES = ("Industrials", "Energy", "Healthcare", "Consumer", "TMT")
INDUSTRY_MAX = 0.25
# Treasuries and cash unknown: a company is checked as if bonds were at their own maximum (5% of the portfolio is then 6.25% of
# the bonds), so an evenly spread bond list is not flagged for money nobody typed in
COMPANY_MAX_OF_BONDS = COMPANY_MAX / MIX_MAX[BONDS]
NEAR = 0.10                        # within 10% of the limit: close to it (0.18 of a 0.20 limit)
NOT_GIVEN = "Not given"

# the sheet's own words -> the five industries, first match wins ("Biotech" is not tech, "Oil transport" is energy)
GROUPS = [("Healthcare", r"health|pharma|hospital|medical|biotech|life science"),
          ("Industrials", r"\bindustrial"),
          ("Energy", r"energy|\boil\b|\bgas\b|midstream|pipeline|drilling|refining|\blng\b"),
          ("TMT", r"\btmt\b|tech|software|semiconductor|media|telecom|communication|cable|broadcast|internet|data cent"),
          ("Consumer", r"consumer|retail|restaurant|food|beverage|grocer|leisure|gaming|casino|hotel|lodging|travel|cruise|"
                       r"\bautos?\b|automotive|homebuild|household|apparel"),
          ("Industrials", r"transport|freight|truck|airline|\brail|shipping|logistic|aerospace|defense|chemical|metal|mining|steel|"
                          r"paper|packag|building|construction|machinery|manufactur|materials|business services|waste|rental|capital goods")]


def group_of(industry: str) -> str:
    text = (industry or "").strip()
    if not text:
        return NOT_GIVEN
    return next((name for name, pat in GROUPS if re.search(pat, text, re.I)), text)


def grouped(by_industry: dict) -> dict:
    """{one of the five, or a name that fits none: share}."""
    out = {}
    for name, w in by_industry.items():
        g = group_of(name)
        out[g] = out.get(g, 0.0) + w
    return out


@dataclass
class Row:
    name: str
    limit: Optional[float]          # None: no limit is set (a bond with no rating or industry)
    held: Optional[float]           # None: not known
    note: str = ""                  # shown on hover

    @property
    def status(self) -> str:
        """"over", "near", "ok", or "" when it can't be told. Compared as shown (to 0.1%), so 5.0% is never over 5%."""
        if self.limit is None or self.held is None:
            return ""
        held = round(self.held, 3)
        if held > self.limit:
            return "over"
        return "near" if held and held >= self.limit * (1 - NEAR) - 1e-9 else "ok"

    @property
    def room(self) -> Optional[float]:
        return None if self.limit is None or self.held is None else self.limit - self.held


@dataclass
class Section:
    title: str
    of: str                         # what the shares are a share of
    rows: list = field(default_factory=list)


def total(bonds: Optional[float], treasuries: Optional[float], cash: Optional[float]) -> Optional[float]:
    """The whole portfolio in $, or None while a part of it is not known."""
    if bonds is None or treasuries is None or cash is None:
        return None
    return (bonds + treasuries + cash) or None


def over_companies(by_issuer: dict, bonds: float, other: Optional[float]) -> tuple:
    """([(company, share)] above the limit, largest first; the limit used; of what). by_issuer: shares of the bonds. other:
    Treasuries and cash in $, None when not known."""
    known = other is not None and bonds + other > 0
    scale, limit = (bonds / (bonds + other), COMPANY_MAX) if known else (1.0, COMPANY_MAX_OF_BONDS)
    hits = [(n, w * scale) for n, w in by_issuer.items() if round(w * scale, 3) > limit]
    return sorted(hits, key=lambda x: -x[1]), limit, "portfolio" if known else "bonds"


def check(s=None, treasuries: Optional[float] = None, cash: Optional[float] = None) -> list:
    """Every limit beside what is held now. s: engine.portfolio.Summary of the bonds, None when no portfolio is open."""
    bonds = s.market_value if s is not None else None
    whole = total(bonds, treasuries, cash)
    parts = {BONDS: bonds, TREASURIES: treasuries, CASH: cash}
    mix = Section("Bonds, Treasuries and Cash", "portfolio",
                  [Row(n, m, parts[n] / whole if whole else None) for n, m in MIX_MAX.items()])
    some = bool(bonds)                                               # shares of the bonds need bonds
    company = Row("Any one company", COMPANY_MAX, None)
    if some and whole:
        name, w = max(s.by_issuer.items(), key=lambda x: x[1])
        hits, *_ = over_companies(s.by_issuer, bonds, treasuries + cash)
        company = Row(company.name, COMPANY_MAX, w * bonds / whole,
                      "Above the maximum: " + ", ".join(f"{n} {x:.1%}" for n, x in hits) if hits else f"The largest: {name}")
    mix.rows.append(company)

    ratings = s.by_rating if some else {}
    tranche = Section("Rating Tranches", "bonds", [Row(n, m, ratings.get(n, 0.0) if some else None) for n, m in TRANCHE_MAX.items()])
    for n, w in ratings.items():
        if n == "Not rated":
            tranche.rows.append(Row(n, None, w, "Add its rating to the holdings sheet"))
        elif n not in TRANCHE_MAX:
            tranche.rows.append(Row(n, 0.0, w, "Outside the fund's B to BBB range"))

    held = grouped(s.by_industry) if some else {}
    industry = Section("Industries", "bonds", [Row(n, INDUSTRY_MAX, held.get(n, 0.0) if some else None) for n in INDUSTRIES])
    for n, w in sorted(held.items(), key=lambda x: -x[1]):
        if n not in INDUSTRIES:
            industry.rows.append(Row(n, None if n == NOT_GIVEN else INDUSTRY_MAX, w, "Add its industry to the holdings sheet"
                                     if n == NOT_GIVEN else "Not one of the fund's five industries"))
    return [mix, tranche, industry]
