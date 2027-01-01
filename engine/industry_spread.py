"""What high yield bonds of each industry pay over Treasuries, free: worked out from the holdings a large index fund reports to SEC.

State Street's SPDR Portfolio High Yield Bond ETF (SPHY) lists every bond it owns (about 1,900) with its value. Value / face amount
is the clean price, which gives the yield to maturity; the Treasury yield of the same length is taken off. The fund follows the whole US high
yield market, so the middle bond of an industry stands for it. An estimate: calls are left out, the report is one to four months
old, and a bond counts only when its company is found in SEC's list of industries.

    read(curve_on)  -> Spreads or None          curve_on(day) -> {years: Treasury yield in %}"""
from __future__ import annotations

import datetime as dt
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
import json
from typing import Callable, Optional

from . import allocation as A
from . import bond_math as bm
from . import default_history as dh
from . import industry_read as I
from . import sec_filings

SERIES = "S000036938"              # SPHY at SEC
LIST = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={s}&type=NPORT-P&dateb=&owner=include&count=10&output=atom"
LEAST_BONDS = 15
FIRST, LAST = 1.5, 12.0            # years left: very short bonds' yields jump on small price moves
DROP = {"inc", "corp", "corporation", "co", "company", "companies", "plc", "ltd", "llc", "lp", "the", "sa", "nv", "limited", "group", "holdings", "holding",
        "hldgs", "hldg", "de", "new", "international", "intl", "and", "finance", "financing", "funding", "issuer", "capital", "operating", "borrower", "us", "usa", "sec", "sub", "intermediate", "communications"}
# large issuers whose bonds carry a subsidiary's name, or that SEC files under a holding company's code
KNOWN = {"cco": "TMT", "csc": "TMT", "dish": "TMT", "directv": "TMT", "level 3": "TMT", "sirius": "TMT", "echostar": "TMT", "univision": "TMT", "iheart": "TMT",
         "cloud software": "TMT", "mcafee": "TMT", "zayo": "TMT", "frontier": "TMT", "windstream": "TMT", "uniti": "TMT", "altice": "TMT", "virgin media": "TMT", "ziggo": "TMT",
         "venture global": "Energy", "civitas": "Energy", "hilcorp": "Energy", "blue racer": "Energy", "sunoco": "Energy", "nfe": "Energy", "ascent resources": "Energy",
         "harvest midstream": "Energy", "tallgrass": "Energy", "chs": "Healthcare", "centene": "Healthcare", "molina": "Healthcare", "discovery": "TMT", "vmed": "TMT", "neptune bidco": "TMT", "hilton": "Consumer", "nissan": "Consumer", "goodyear": "Consumer", "herc": "Industrials", "clydesdale": "Industrials", "olympus water": "Industrials", "ball corp": "Industrials", "gfl": "Industrials", "energy transfer": "Energy", "medline": "Healthcare", "mozart": "Healthcare", "organon": "Healthcare", "bausch": "Healthcare",
         "1261229": "Healthcare", "lifepoint": "Healthcare", "1011778": "Consumer", "caesars": "Consumer", "ncl": "Consumer", "staples": "Consumer", "albertsons": "Consumer",
         "petsmart": "Consumer", "post": "Consumer", "us foods": "Consumer", "transdigm": "Industrials", "mauser": "Industrials", "ardagh": "Industrials", "novelis": "Industrials",
         "united rentals": "Industrials", "standard industries": "Industrials", "quikrete": "Industrials", "wesco": "Industrials", "allied universal": "Industrials", "bombardier": "Industrials"}


@dataclass
class Spreads:
    day: dt.date
    now: dict                      # {industry: % over Treasuries}
    bonds: dict                    # {industry: how many bonds}
    market: float                  # the middle bond of the whole fund
    url: str
    before: dict = field(default_factory=dict)      # a year earlier
    before_day: Optional[dt.date] = None


def words(name: str) -> tuple:
    w = re.findall(r"[a-z0-9]+", re.sub(r"[.'’]|\(.*?\)", "", (name or "").lower()))
    return tuple(x for x in w if x not in DROP)


@lru_cache(maxsize=1)
def _names() -> dict:
    """{first two words of a company's name: industry}, only where every company sharing them agrees."""
    seen = defaultdict(Counter)
    for r in json.loads(I.CIK_SIC.read_text(encoding="utf-8")).values():
        w = words(r.get("name"))
        g = dh.industry_of_sic(r.get("sic"))
        for k in {w[:2], w[:3]} if w else ():
            seen[k][I.GROUP.get(g, "-")] += 1
    return {k: next(iter(c)) for k, c in seen.items() if len(c) == 1}


def industry_of(*names: str) -> Optional[str]:
    for n in names:
        low = re.sub(r"[^a-z0-9]+", " ", (n or "").lower()).strip()
        hit = next((v for k, v in KNOWN.items() if re.match(rf"{re.escape(k)}\b", low)), None)
        if hit:
            return hit
    for n in names:
        w = words(n)
        for k in (w[:3], w[:2]):
            got = _names().get(k)
            if got:
                return got if got in A.INDUSTRIES else None
    return None


def _tag(block: str, tag: str) -> str:
    m = re.search(rf"<{tag}>(.*?)</{tag}>", block, re.S)
    return m.group(1).strip().replace("&amp;", "&") if m else ""


def bonds(xml: str, curve: dict) -> tuple:
    """(the report's day, {industry: [spread]}, [every bond's spread])."""
    day, by, every = dt.date.fromisoformat(_tag(xml, "repPdDate")), defaultdict(list), []
    for b in re.findall(r"<invstOrSec>(.*?)</invstOrSec>", xml, re.S):
        if _tag(b, "assetCat") != "DBT" or _tag(b, "couponKind") != "Fixed" or _tag(b, "units") != "PA" or _tag(b, "curCd") != "USD" or _tag(b, "isDefault") == "Y":
            continue
        try:
            price = float(_tag(b, "valUSD")) / float(_tag(b, "balance")) * 100
            end, coupon = dt.date.fromisoformat(_tag(b, "maturityDt")), float(_tag(b, "annualizedRt"))
            left = (end - day).days / 365.25
            if not FIRST <= left <= LAST or not 20 < price < 140:
                continue
            spread = bm.yield_from_price(price, coupon, end, day) * 100 - bm.interpolate(curve, left)
        except (ValueError, TypeError, ZeroDivisionError, ArithmeticError):
            continue
        every.append(spread)
        ind = industry_of(_tag(b, "title"), _tag(b, "name"))
        if ind:
            by[ind].append(spread)
    return day, dict(by), every


def read(curve_on: Callable, download: Optional[Callable] = None) -> Optional[Spreads]:
    get = lambda u: (download or sec_filings._download)(u).decode("utf-8", "replace")                     # noqa: E731
    try:
        listed = re.findall(r"<filing-href>(.*?)</filing-href>", get(LIST.format(s=SERIES)))
        urls = [h.rsplit("/", 1)[0] + "/primary_doc.xml" for h in listed if h.startswith("https://www.sec.gov/")]
        out = None
        for n in (0, 4):                                         # four reports a year
            if n >= len(urls):
                break
            xml = get(urls[n])
            day, by, every = bonds(xml, curve_on(dt.date.fromisoformat(_tag(xml, "repPdDate"))))
            mid = {k: statistics.median(v) for k, v in by.items() if len(v) >= LEAST_BONDS}
            if n == 0:
                if not mid:
                    return None
                out = Spreads(day, mid, {k: len(by[k]) for k in mid}, statistics.median(every), urls[0])
            else:
                out.before, out.before_day = mid, day
        return out
    except Exception:                                            # noqa: BLE001  (SEC busy or a changed page: no spreads, said on screen)
        return None
