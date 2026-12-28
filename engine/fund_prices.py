"""A bond's clean price from the mutual funds that own it, free and public.

Every US fund lists each bond it holds in a report to SEC (Form N-PORT): the CUSIP, coupon, exact maturity date, face
amount and value. Value / face amount is the clean price (accrued interest is reported apart), marked at a month-end by
the fund's pricing service. The reports come out up to 60 days later, so "now" is usually one to three months old: the
app says the date, and a price typed in or in the holdings sheet always comes first.

    find(company, coupon, year, day=None, cusip="") -> (Found or None, message)
        day: the month-end nearest that day (the pitch), or the latest one when None.

It finds the bond from the company's name, the coupon and the maturity year, and gives back the CUSIP and the exact
maturity date. When two different bonds fit, it gives no price rather than a guess. Never raises."""
from __future__ import annotations

import datetime as dt
import json
import re
import statistics
import time
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Optional

from . import sec_filings

SEARCH = "https://efts.sec.gov/LATEST/search-index?q={q}&forms=NPORT-P&dateRange=custom&startdt={a}&enddt={b}"
REPORT = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{file}"
LATEST_DAYS = 110                  # reports filed this recently, for the latest price
PITCH_DAYS = 45                    # a month-end further than this from the pitch is not the pitch's price
BATCH = 5                          # reports read at once (SEC allows 10 requests a second)
MAX_REPORTS = 20                   # read for one search
ENOUGH = 3                         # funds on the same month-end
RETRY_WAIT = 0.5                   # seconds, when SEC's search fails
APART = 1.0                        # points: two bonds that fit and differ by more can't be told apart
SMALL_WORDS = {"inc", "corp", "corporation", "co", "company", "companies", "group", "holdings", "holding", "plc", "ltd",
               "llc", "lp", "the", "sa", "nv", "de", "new", "worldwide", "international", "limited", "and"}


# the bonds are another company's name: the subsidiary that sells them
SELLS_AS = {"norwegian cruise": "NCL Corp", "charter communications": "CCO Holdings", "altice usa": "CSC Holdings",
            "optimum communications": "CSC Holdings", "lumen technologies": "Level 3 Financing"}


@dataclass(frozen=True)
class Found:
    price: float                   # clean, points
    day: dt.date                   # the month-end it is marked at
    maturity: dt.date
    cusip: str
    funds: int
    low: float
    high: float
    url: str                       # one of the reports

    @property
    def line(self) -> str:
        spread = f", {self.low:.2f} to {self.high:.2f}" if self.high - self.low >= 0.01 else ""
        return f"{self.price:.2f} on {self.day.isoformat()}, from {self.funds} fund report{'s' if self.funds != 1 else ''} to SEC{spread}"


@dataclass(frozen=True)
class _Row:
    day: dt.date
    price: float
    maturity: dt.date
    cusip: str
    url: str


def name_words(company: str) -> list:
    """The words that tell the company apart: "Avis Budget Group, Inc." -> ["avis", "budget"]."""
    words = re.findall(r"[a-z0-9&]+", re.sub(r"[.'’]", "", (company or "").lower()))
    return [w for w in words if w not in SMALL_WORDS] or words[:1]


def _tag(block: str, tag: str) -> str:
    m = re.search(rf"<{tag}>([^<]*)</{tag}>", block)
    return m.group(1).strip() if m else ""


def _rows(xml: str, day: dt.date, url: str, first: str, coupon: float, year: int, cusip: str) -> list:
    out = []
    for m in re.finditer(r"<invstOrSec>.*?</invstOrSec>", xml, re.S):
        s = m.group(0)
        code = _tag(s, "cusip").upper()
        try:
            if abs(float(_tag(s, "annualizedRt")) - coupon) > 0.002 or _tag(s, "units") != "PA" or _tag(s, "curCd") != "USD":
                continue
            due = dt.date.fromisoformat(_tag(s, "maturityDt")[:10])
            price = 100 * float(_tag(s, "valUSD")) / float(_tag(s, "balance"))
        except (ValueError, ZeroDivisionError):
            continue
        named = first in re.findall(r"[a-z0-9&]+", re.sub(r"[.'’]", "", (_tag(s, "name") + " " + _tag(s, "title")).lower()))
        if due.year == year and 1 < price < 250 and (code[:8] == cusip[:8] if cusip else named):
            out.append(_Row(day, price, due, code, url))
    return out


def _search(query: str, a: dt.date, b: dt.date, download: Callable) -> list:
    """[(month-end, link)] of the reports that mention every phrase."""
    url = SEARCH.format(q=urllib.parse.quote(query), a=a.isoformat(), b=b.isoformat())
    for again in (True, True, False):                # SEC's search fails now and then
        try:
            raw = download(url)
            break
        except sec_filings.SecError:
            if not again:
                raise
            time.sleep(RETRY_WAIT)
    out = []
    for h in json.loads(raw).get("hits", {}).get("hits", []):
        try:
            acc, file = h["_id"].split(":", 1)
            day = dt.date.fromisoformat(h["_source"]["period_ending"])
            out.append((day, REPORT.format(cik=int(h["_source"]["ciks"][0]), acc=acc.replace("-", ""), file=file)))
        except (KeyError, ValueError, IndexError, TypeError):
            continue
    return out


def _pick(rows: list, far: Callable) -> tuple:
    """(Found or None, message) from the rows on the best month-end."""
    best = min((r.day for r in rows), key=far)
    rows = [r for r in rows if r.day == best]
    home = [r for r in rows if not r.cusip.startswith("U")] or rows          # U...: the same bond's overseas number
    by = {c: statistics.median(r.price for r in home if r.cusip == c) for c in {r.cusip for r in home}}
    if len({c[:6] for c in by}) > 1 or max(by.values()) - min(by.values()) > APART or len({r.maturity for r in home}) > 1:
        return None, "More than one bond fits. Enter the price, or the CUSIP."
    code = Counter(r.cusip for r in home).most_common(1)[0][0]
    prices = [r.price for r in home]
    return Found(round(statistics.median(prices), 3), best, home[0].maturity, code, len(home), min(prices), max(prices),
                 home[0].url), ""


def find(company: str, coupon: Optional[float], year: Optional[int], day: Optional[dt.date] = None, cusip: str = "",
         today: Optional[dt.date] = None, download: Optional[Callable] = None) -> tuple:
    """(Found or None, message in plain English). See the top of this file."""
    today, download = today or dt.date.today(), download or sec_filings._download
    words, cusip = name_words(company), re.sub(r"[^A-Z0-9]", "", (cusip or "").upper())
    cusip = cusip if len(cusip) in (8, 9) else ""
    if not coupon or not year or not (words or cusip):
        return None, ""
    none = "No fund's report to SEC shows this bond" + (" near that date." if day else " in the last few months.")
    a, b = (day - dt.timedelta(days=20), min(day + dt.timedelta(days=LATEST_DAYS), today)) if day else \
        (today - dt.timedelta(days=LATEST_DAYS), today)

    def far(d: dt.date) -> int:
        return abs((d - day).days) if day else (today - d).days
    rate = f'"{coupon:g}"'
    queries = [f'"{cusip}"'] if len(cusip) == 9 else []
    if words:
        queries += list(dict.fromkeys([f'"{" ".join(words[:2])}" "{coupon:.8f}"',     # as most funds write it: "4" finds
                                       f'"{" ".join(words[:2])}" {rate}',              # little of a 4% bond (KB Home)
                                       f'"{words[0]}" {rate}', f'"{" ".join(words[:2])}"']))
    seen, rows = set(), []

    def look(q: str, code: str, enough: int) -> None:
        """Read the reports a search lists, nearest month-end first, until enough funds show the bond."""
        links = [x for x in dict.fromkeys(_search(q, a, b, download)) if x[1] not in seen
                 and far(x[0]) <= (PITCH_DAYS if day else 200)]
        links = sorted(links, key=lambda x: far(x[0]))[:MAX_REPORTS]

        def read(link):
            try:
                xml = download(link[1]).decode("utf-8", "replace")
            except sec_filings.SecError:
                return []
            return _rows(xml, link[0], link[1], words[0] if words else "", coupon, year, code)
        for i in range(0, len(links), BATCH):
            part = links[i:i + BATCH]
            seen.update(x[1] for x in part)
            with ThreadPoolExecutor(BATCH) as pool:
                rows.extend(r for got in pool.map(read, part) for r in got)
            if rows and sum(r.day == min((x.day for x in rows), key=far) for r in rows) >= enough:
                return
    try:
        for q in queries:
            look(q, cusip, ENOUGH if cusip else 1)
            if rows:
                break
        if rows:
            found, why = _pick(rows, far)
            if found is None or found.funds >= ENOUGH or cusip:
                return found, why
            try:                                     # which bond it is, is known now: more funds, by its CUSIP
                look(f'"{found.cusip}"', found.cusip, ENOUGH)
            except sec_filings.SecError:
                return found, ""
            return _pick(rows, far)
    except sec_filings.SecError as e:
        return None, f"SEC's fund reports could not be searched: {e}"
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, "SEC's fund reports could not be read."
    other = SELLS_AS.get(" ".join(words[:2]))
    return find(other, coupon, year, day, cusip, today, download) if other else (None, none)
