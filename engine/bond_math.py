"""Milestone 19 part D: a bond's yield, yield to worst, duration and spread from its price alone, so the Bloomberg
boxes can be filled from a price (typed in, from a price file, or from FINRA TRACE when a key is set).

Standard US corporate bond conventions: semi-annual coupons, 30/360 day count, settlement two business days after
trade (here simply the trade date + 2 days). Call prices come from the indenture's call schedule as read by the app
(text such as "2027: 103.563%"). Nothing here is written for one bond."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, field
from typing import Optional

FREQ = 2


def _d360(a: dt.date, b: dt.date) -> int:
    """30/360 days from a to b."""
    d1, d2 = min(a.day, 30), b.day
    if d1 == 30 and d2 == 31:
        d2 = 30
    return (b.year - a.year) * 360 + (b.month - a.month) * 30 + (d2 - d1)


def _add_months(d: dt.date, n: int) -> dt.date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return dt.date(y, m, day)
        except ValueError:
            continue
    raise ValueError(d)


def coupon_dates(maturity: dt.date, settle: dt.date) -> tuple:
    """(previous coupon date, [coupon dates after settle up to maturity])."""
    k, nxt = 0, []
    while True:
        d = _add_months(maturity, -12 // FREQ * k)
        if d <= settle:
            return d, sorted(nxt)
        nxt.append(d)
        k += 1


def accrued(coupon_pct: float, maturity: dt.date, settle: dt.date) -> float:
    prev, _ = coupon_dates(maturity, settle)
    return coupon_pct / FREQ * _d360(prev, settle) / (360 / FREQ)


def _price_at(y: float, coupon_pct: float, maturity: dt.date, settle: dt.date, redeem: float = 100.0,
              end: Optional[dt.date] = None) -> float:
    """Dirty price for yield y (decimal), redeemed at `redeem` on `end` (default maturity)."""
    end = end or maturity
    prev, flows = coupon_dates(maturity, settle)
    flows = [d for d in flows if d <= end] or [end]
    if flows[-1] != end:
        flows.append(end)
    first = flows[0]
    w = _d360(settle, first) / (360 / FREQ)          # fraction of a period to the first flow
    c = coupon_pct / FREQ
    pv = 0.0
    for i, d in enumerate(flows):
        t = w + i
        cash = (c if d in coupon_dates(maturity, settle)[1] else c * _d360(flows[i - 1] if i else prev, d) /
                (360 / FREQ))
        if d == end:
            cash += redeem
        pv += cash / (1 + y / FREQ) ** t
    return pv


def yield_from_price(clean: float, coupon_pct: float, maturity: dt.date, settle: dt.date, redeem: float = 100.0,
                     end: Optional[dt.date] = None) -> Optional[float]:
    """Yield (decimal) that gives this clean price, by bisection. None if the date has passed."""
    end = end or maturity
    if end <= settle:
        return None
    target = clean + accrued(coupon_pct, maturity, settle)
    lo, hi = -0.5, 2.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if _price_at(mid, coupon_pct, maturity, settle, redeem, end) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def mod_duration(y: float, coupon_pct: float, maturity: dt.date, settle: dt.date, redeem: float = 100.0,
                 end: Optional[dt.date] = None) -> float:
    h = 0.0001
    p0 = _price_at(y, coupon_pct, maturity, settle, redeem, end)
    up, dn = (_price_at(y + h, coupon_pct, maturity, settle, redeem, end),
              _price_at(y - h, coupon_pct, maturity, settle, redeem, end))
    return (dn - up) / (2 * h * p0)


CALL_LINE = re.compile(r"((?:19|20)\d\d)[^0-9%]{0,40}?(1\d\d(?:\.\d+)?|100(?:\.0+)?)\s*%")
_WHEN = r"(?:from|on|after|beginning|starting)\s+(?:[A-Z][a-z]+\s+(?:\d{1,2},\s*)?)?((?:19|20)\d\d)"
PRICE_FROM = re.compile(r"(1\d\d(?:\.\d+)?|100(?:\.0+)?)\s*%[^.;%]{0,30}?" + _WHEN)          # "101.781% from June 2027"
PAR_FROM = re.compile(r"\bpar\b[^.;%]{0,20}?" + _WHEN, re.I)                               # "par from June 2028"
UNTIL_THEN = re.compile(r"until\s+(?:[A-Z][a-z]+\s+(?:\d{1,2},\s*)?)?((?:19|20)\d\d)[^%]{0,80}?then\s+"
                        r"(1\d\d(?:\.\d+)?)\s*%")                                          # "until June 1, 2026 ... then 103.563%"


def parse_calls(text: str, maturity: dt.date) -> list:
    """[(call date, price)] from the call schedule as the app read it: a table ("2027 ... 103.563%") or a sentence
    ("No call until June 1, 2026; then 103.563%, 101.781% from June 2027, and par from June 2028"). Each year's call
    starts on the bond's coupon anniversary (maturity's month and day) in that year."""
    text = text or ""
    found = []
    for y, p in UNTIL_THEN.findall(text):
        found.append((int(y), float(p)))
    for p, y in PRICE_FROM.findall(text):
        found.append((int(y), float(p)))
    for y in PAR_FROM.findall(text):
        found.append((int(y), 100.0))
    if not found:
        found = [(int(y), float(p)) for y, p in CALL_LINE.findall(text)]
    out = {}
    for year, price in found:
        if year >= maturity.year:
            continue
        try:
            d = dt.date(year, maturity.month, min(maturity.day, 28 if maturity.month == 2 else maturity.day))
        except ValueError:
            continue
        out.setdefault(d, price)
    return sorted(out.items())


@dataclass
class Yields:
    clean: float
    settle: dt.date
    accrued: float
    ytm: float                     # decimal
    ytw: float                     # decimal
    worst: str                     # "maturity 2031-06-01" or "call 2027-06-01 at 103.56"
    worst_date: dt.date
    duration: float                # modified duration to the worst date
    by_date: list = field(default_factory=list)    # [(label, date, yield)]
    spread_bp: Optional[float] = None              # yield to worst minus the Treasury of the same life
    treasury: Optional[str] = None                 # "5-year Treasury 4.10%"


def yields(clean: float, coupon_pct: float, maturity: dt.date, calls: list = (), trade: Optional[dt.date] = None,
           treasuries: Optional[dict] = None) -> Yields:
    """Yield to maturity and to each call, the worst of them, its duration, and the spread to Treasuries
    (treasuries: {years: yield %}, e.g. from FRED's DGS series)."""
    settle = (trade or dt.date.today()) + dt.timedelta(days=2)
    rows = [("maturity", maturity, 100.0)] + [(f"call {d.isoformat()} at {p:.2f}", d, p) for d, p in calls
                                               if d > settle]
    by = []
    for label, d, p in rows:
        y = yield_from_price(clean, coupon_pct, maturity, settle, p, d)
        if y is not None:
            by.append((label if label != "maturity" else f"maturity {d.isoformat()}", d, y))
    ytm = by[0][2]
    worst = min(by, key=lambda r: r[2])
    dur = mod_duration(worst[2], coupon_pct, maturity, settle,
                       100.0 if worst[1] == maturity else dict(calls)[worst[1]], worst[1])
    out = Yields(clean, settle, accrued(coupon_pct, maturity, settle), ytm, worst[2], worst[0], worst[1], dur, by)
    if treasuries:
        life = (worst[1] - settle).days / 365.25
        t = interpolate(treasuries, life)
        if t is not None:
            out.spread_bp = (worst[2] * 100 - t) * 100
            out.treasury = f"{life:.1f}-year Treasury {t:.2f}%"
    return out


def interpolate(curve: dict, years: float) -> Optional[float]:
    pts = sorted((float(k), v) for k, v in curve.items() if v is not None)
    if not pts:
        return None
    if years <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= years <= x1:
            return y0 + (y1 - y0) * (years - x0) / (x1 - x0)
    return pts[-1][1]


# ------------------------------------------------------------------ price files

@dataclass
class PricePoint:
    day: str
    price: float
    cusip: str = ""
    size: Optional[float] = None
    source: str = ""


class PriceFileProblem(ValueError):
    pass


def _col(heads: list, *words) -> Optional[int]:
    for i, h in enumerate(heads):
        hl = h.lower().strip()
        if any(w in hl for w in words):
            return i
    return None


def read_price_file(raw: bytes, name: str = "", cusip: str = "") -> list:
    """[PricePoint] from a CSV with a date column and a price column (Bloomberg export, TRACE via WRDS, a broker
    sheet). Optional CUSIP column (rows for other bonds are dropped when our CUSIP is known) and size column."""
    text = raw.decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise PriceFileProblem("the file has no rows of prices")
    heads = rows[0]
    di = _col(heads, "date", "trd_exctn_dt", "trade dt", "day")
    pi = _col(heads, "rptd_pr", "price", "px", "last")
    ci = _col(heads, "cusip")
    si = _col(heads, "entrd_vol", "size", "volume", "qty", "quantity")
    if di is None or pi is None:
        raise PriceFileProblem("it needs a date column and a price column (e.g. 'Date' and 'Price')")
    out = []
    for r in rows[1:]:
        try:
            price = float(r[pi].replace(",", "").replace("$", ""))
        except (ValueError, IndexError):
            continue
        day = _day(r[di])
        if day is None or not 20 <= price <= 200:
            continue
        cu = r[ci].strip().upper() if ci is not None and ci < len(r) else ""
        if cusip and cu and cu[:8] != cusip.upper()[:8]:
            continue
        size = None
        if si is not None and si < len(r):
            try:
                size = float(r[si].replace(",", ""))
            except ValueError:
                pass
        out.append(PricePoint(day, price, cu, size, name))
    if not out:
        raise PriceFileProblem("no rows with a readable date and a price between 20 and 200"
                               + (f" for CUSIP {cusip}" if cusip else ""))
    return sorted(out, key=lambda p: p.day)


def _day(v: str) -> Optional[str]:
    v = (v or "").strip()
    for f in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y%m%d", "%d-%b-%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return dt.datetime.strptime(v[:19] if "%H" in f else v[:10] if "-" in f[:3] else v, f).date().isoformat()
        except ValueError:
            continue
    return None


def latest(points: list, days: int = 5) -> tuple:
    """(last trade, size-weighted price of the last `days` calendar days ending at the last trade or None)."""
    last = points[-1]
    cut = (dt.date.fromisoformat(last.day) - dt.timedelta(days=days)).isoformat()
    recent = [p for p in points if p.day > cut]
    w = [(p.price, p.size) for p in recent if p.size]
    vwap = sum(p * s for p, s in w) / sum(s for _, s in w) if w else None
    return last, vwap
