"""How likely a high yield bond is to be called early, from what really happened to bonds like it.

Fitted on SEC's free fund reports (Form N-PORT) from late 2019 to mid-2026: every quarter's holdings of three broad high yield
funds (USHY, SPHY, HYG). A bond that left every fund read (investment grade ones too, for upgrades) at a healthy price and
more than a year before maturity was called, tendered for or bought back. About 2,500 bonds and 19,800 bond-quarters for
the one-year chance, 1,600 bonds and 12,800 for two years. Former investment grade bonds were left out (mostly not
callable); where the reports don't give the call schedule, the usual one for the bond's life was assumed.

Checked on companies left out of the fit, the chances match what happened (said 45%: 43% were called; said 68%: 67%).
Fitted on 2020-2023 alone and tried on bonds from mid-2024 on, those rated Low / Medium / High were called within a
year 8% / 33% / 57% of the time. It can't know a company's own plans: call_notice reads the filings for those."""
from __future__ import annotations

import bisect
import datetime as dt
import math
import re
from typing import Optional

MEDIUM, HIGH = 0.15, 0.40                  # the one-year chance from which a call is Medium, High
HY_YIELD = "BAMLH0A0HYM2EY"                # FRED: ICE BofA US High Yield Index effective yield
HY_GAP = 0.85                              # points: that index over the fit's own market yield (2024-2026, steady)
SHORTEST = 1.1                             # years left at the end of the horizon: the fit saw nothing shorter
# the fit's market yield (%): the median yield of the bonds studied, used when FRED's index can't be read
MARKET = {"2020-04-30": 6.08, "2020-07-31": 4.49, "2020-10-31": 4.91, "2021-01-31": 4.09, "2021-04-30": 4.17,
          "2021-07-31": 4.04, "2021-10-31": 4.36, "2022-01-31": 5.12, "2022-04-30": 6.47, "2022-07-31": 6.55,
          "2022-10-31": 7.62, "2023-01-31": 7.1, "2023-04-30": 7.07, "2023-07-31": 7.25, "2023-10-31": 8.15,
          "2024-01-31": 6.68, "2024-04-30": 6.98, "2024-07-31": 6.43, "2024-10-31": 6.42, "2025-01-31": 6.34,
          "2025-04-30": 6.65, "2025-07-31": 6.11, "2025-10-31": 5.88, "2026-01-31": 5.76, "2026-04-30": 6.05,
          "2026-07-31": 6.35}
# {years ahead: weights}, in the order _signals gives them
WEIGHTS = {1: (-0.2143, 0.067, -0.0231, 0.3958, 0.3352, 0.3416, -0.5182, -0.7753, -0.3553, 0.2607, 0.286),
           2: (-0.27, 0.0474, 0.0393, 0.291, 1.0173, 0.0089, -0.6182, -0.5334, -0.387, 0.3931, 0.401)}


def market_yield(day: dt.date, index: Optional[float] = None) -> float:
    """What the market asked of high yield bonds that day (%), as the fit measured it. index: FRED's HY_YIELD (%)."""
    if index is not None:
        return index - HY_GAP
    days = sorted(MARKET)
    return MARKET[days[max(bisect.bisect_right(days, day.isoformat()) - 1, 0)]]


def next_call(calls: list, day: dt.date) -> tuple:
    """(years until the first call, 0 or less when callable now; the call price now, or at that first call)."""
    passed = [p for d, p in calls if d <= day]
    return (calls[0][0] - day).days / 365.25, passed[-1] if passed else calls[0][1]


def _signals(price: float, coupon: float, years: float, wait: float, call: float, market: float, h: int) -> tuple:
    can = min(max((h - max(wait, 0.0)) / h, 0.0), 1.0)              # the part of the horizon in which it can be called
    above = max(min(price - call, 3.0), -15.0)
    near, over = min(max(above, -3.0), 0.0), max(above, 0.0)
    left = max(min(years, 8.0) - h, SHORTEST)
    return (1.0, min(above + 3, 0.0), near, over, can, can * (near + 3), can * over, min(left, 3.0), max(left - 3, 0.0),
            max(min(coupon - market, 4.0), -4.0) * can, 1.0 if wait <= 0 else 0.0)


def chance(price: float, coupon: float, maturity: dt.date, calls: list, day: dt.date,
           index: Optional[float] = None) -> tuple:
    """(chance of a call within one year, within two), 0 to 1; None for two when the bond is due too soon to tell a call
    from maturity. calls: [(date, price)], at least one."""
    calls = sorted(calls)
    wait, call = next_call(calls, day)
    years, market = (maturity - day).days / 365.25, market_yield(day, index)
    out = []
    for h, w in WEIGHTS.items():
        x = sum(a * b for a, b in zip(w, _signals(price, coupon, years, wait, call, market, h)))
        out.append(1 / (1 + math.exp(-x)))
    return out[0], max(out) if years >= 2 + SHORTEST else None


def level_of(p: float) -> str:
    return "High" if p >= HIGH else "Medium" if p >= MEDIUM else "Low"


# ------------------------------------------------------------------------------------------- the company's own word
_SAYS = re.compile(r"\bnotices? of (?:\w+ ){0,3}redemption|\bcalled (?:\w+ ){0,3}for redemption|"
                   r"\b(?:will|intends? to|expects? to|plans? to|elected to|announced (?:\w+ ){0,6}to) (?:\w+ ){0,2}redeem\b|"
                   r"\b(?:we|company|issuer|has|have|were|was) (?:\w+ ){0,2}redeemed\b|"
                   r"\b(?:commenced|launched|announced) (?:\w+ ){0,5}tender offers?\b", re.I)
_BOILERPLATE = re.compile(r"\b(?:may|might|could|would|if|option|right|unless|any time|prior to the)\b", re.I)
_EIGHTHS = {.125: "1/8", .25: "1/4", .375: "3/8", .5: "1/2", .625: "5/8", .75: "3/4", .875: "7/8"}


def _coupon_words(coupon: float) -> str:
    whole, part = int(coupon), round(coupon - int(coupon), 3)
    forms = {f"{coupon:g}", f"{coupon:.2f}", f"{coupon:.3f}"} if round(coupon, 2) == round(coupon, 3) else \
        {f"{coupon:g}", f"{coupon:.3f}"}
    pats = [re.escape(f) for f in forms]
    if part in _EIGHTHS:
        pats.append(rf"{whole}[\s-]+{_EIGHTHS[part]}")
    return rf"(?<![\d.])(?:{'|'.join(pats)})\s*(?:%|percent)"


def call_notice(coupon: float, year: int, docs: list) -> Optional[tuple]:
    """(the sentence, document name, page) where a filing says this bond is being, or was, redeemed or tendered for;
    None when none does. A sentence about what the company may do is not one."""
    bond = re.compile(_coupon_words(coupon), re.I)
    for doc in docs:
        for page in doc.pages:
            for s in re.split(r"(?<=[.;])\s+(?=[A-Z(])", re.sub(r"\s+", " ", page.text or "")):
                if len(s) < 900 and str(year) in s and bond.search(s) and _SAYS.search(s) and not _BOILERPLATE.search(s):
                    return re.sub(r"^\([^)]*\),?\s*", "", s.strip()), doc.name, page.number      # (not "(the "Issuer")")
    return None
