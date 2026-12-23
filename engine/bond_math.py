"""Milestone 19 part D: a bond's yield, yield to worst, duration and spread from its price alone, so the Bloomberg
boxes can be filled from a price (typed in, from a price file, or from FINRA TRACE when a key is set).

Standard US corporate bond conventions: semi-annual coupons, 30/360 day count, settlement one business day after
the trade (T+1; weekends skipped, holidays not). Call prices come from the indenture's call schedule as read by the app
(text such as "2027: 103.563%"). A bond that can be called already counts a call today, paid NOTICE_DAYS later. When
only one payment is left, the yield is simple interest, as the street and Excel's YIELD do. Nothing here is written
for one bond."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, field
from typing import Optional

FREQ = 2
NOTICE_DAYS = 30        # a call today pays out this many days later: indentures ask for 10 to 60 days' notice


def _d360(a: dt.date, b: dt.date) -> int:
    """30/360 days from a to b (the US "bond basis": a 31st counts as the 30th; a 31st end date counts as the 30th
    only when the start is the 30th or 31st; February is not adjusted)."""
    d1, d2 = min(a.day, 30), b.day
    if d1 == 30 and d2 == 31:
        d2 = 30
    return (b.year - a.year) * 360 + (b.month - a.month) * 30 + (d2 - d1)


def _add_months(d: dt.date, n: int) -> dt.date:
    """The same day n months later (or earlier); a day the month lacks becomes the month's last day."""
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return dt.date(y, m, day)
        except ValueError:
            continue
    raise ValueError(d)


def settlement(trade: dt.date) -> dt.date:
    """US corporate bonds settle one business day after the trade (T+1 since May 2024). Weekends are skipped;
    market holidays are not, a difference of a day's accrued interest at most."""
    d = trade + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def coupon_dates(maturity: dt.date, settle: dt.date) -> tuple:
    """(previous coupon date on or before settle, [coupon dates after settle up to maturity]). Coupons fall every
    12/FREQ months counting back from maturity."""
    k, nxt = 0, []
    while True:
        d = _add_months(maturity, -12 // FREQ * k)
        if d <= settle:
            return d, sorted(nxt)
        nxt.append(d)
        k += 1


def accrued(coupon_pct: float, maturity: dt.date, settle: dt.date) -> float:
    """Accrued interest per 100 of face: the coupon earned since the last coupon date, on 30/360."""
    prev, _ = coupon_dates(maturity, settle)
    return coupon_pct / FREQ * _d360(prev, settle) / (360 / FREQ)


def _flows(coupon_pct: float, maturity: dt.date, settle: dt.date, redeem: float, end: dt.date) -> list:
    """[(periods from settle, cash)] for a bond held to `end` and redeemed there at `redeem`. Full coupons on coupon
    dates; if `end` falls between coupon dates (a call on an odd day), the part coupon earned up to it."""
    prev, dates = coupon_dates(maturity, settle)
    period = 360 / FREQ
    c = coupon_pct / FREQ
    w = _d360(settle, dates[0]) / period if dates else 0.0      # part of a period to the first coupon
    out, last, t = [], prev, w - 1
    for d in dates:
        if d > end:
            break
        t += 1
        out.append([t, c])
        last = d
    if last != end:                                              # redeemed between coupon dates
        t = (t if out else w - 1) + _d360(last, end) / period
        out.append([t, c * _d360(last, end) / period])
    out[-1][1] += redeem
    return out


def _price_at(y: float, coupon_pct: float, maturity: dt.date, settle: dt.date, redeem: float = 100.0,
              end: Optional[dt.date] = None) -> float:
    """Dirty price (clean + accrued) for yield y (decimal, compounded twice a year), redeemed at `redeem` on `end`
    (default maturity). This is the street formula Excel's PRICE function uses (basis 0)."""
    flows = _flows(coupon_pct, maturity, settle, redeem, end or maturity)
    if len(flows) == 1:                              # the last coupon period: simple interest, not compounded
        t, cash = flows[0]
        return cash / (1 + t * y / FREQ)
    return sum(cash / (1 + y / FREQ) ** t for t, cash in flows)


def clean_price(y: float, coupon_pct: float, maturity: dt.date, settle: dt.date, redeem: float = 100.0,
                end: Optional[dt.date] = None) -> float:
    """Clean price (what is quoted) for yield y (decimal)."""
    return _price_at(y, coupon_pct, maturity, settle, redeem, end) - accrued(coupon_pct, maturity, settle)


def yield_from_price(clean: float, coupon_pct: float, maturity: dt.date, settle: dt.date, redeem: float = 100.0,
                     end: Optional[dt.date] = None) -> Optional[float]:
    """Yield (decimal) that gives this clean price: worked out directly when one payment is left (simple interest),
    otherwise by halving the search range. None if the date has passed."""
    end = end or maturity
    if end <= settle:
        return None
    target = clean + accrued(coupon_pct, maturity, settle)
    flows = _flows(coupon_pct, maturity, settle, redeem, end)
    if len(flows) == 1:
        t, cash = flows[0]
        return (cash / target - 1) * FREQ / t if t > 0 else None
    lo, hi = -1.9, 10.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if _price_at(mid, coupon_pct, maturity, settle, redeem, end) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def mod_duration(y: float, coupon_pct: float, maturity: dt.date, settle: dt.date, redeem: float = 100.0,
                 end: Optional[dt.date] = None) -> float:
    """Modified duration: the % price change for a 1-point (100bp) change in yield, from a tiny move each way."""
    h = 0.0001
    p0 = _price_at(y, coupon_pct, maturity, settle, redeem, end)
    up, dn = (_price_at(y + h, coupon_pct, maturity, settle, redeem, end),
              _price_at(y - h, coupon_pct, maturity, settle, redeem, end))
    return (dn - up) / (2 * h * p0)


def convexity(y: float, coupon_pct: float, maturity: dt.date, settle: dt.date, redeem: float = 100.0,
              end: Optional[dt.date] = None) -> float:
    """Convexity: how much the duration itself changes as yields move, from a small move each way. With modified
    duration D and convexity C, a yield change dy (decimal) moves the price by about -D*dy + C*dy^2/2."""
    h = 0.001
    p0 = _price_at(y, coupon_pct, maturity, settle, redeem, end)
    up, dn = (_price_at(y + h, coupon_pct, maturity, settle, redeem, end),
              _price_at(y - h, coupon_pct, maturity, settle, redeem, end))
    return (up + dn - 2 * p0) / (h * h * p0)


CALL_LINE = re.compile(r"((?:19|20)\d\d)[^0-9%]{0,40}?(1\d\d(?:\.\d+)?|100(?:\.0+)?)\s*%")
# a full call date and its price: "2028-06-01 101.781%", "06/01/2028: 101.781%", "June 1, 2028 at 101.781%"
_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
CALL_DATED = re.compile(r"(?:((?:19|20)\d\d)-(\d{1,2})-(\d{1,2})|(\d{1,2})/(\d{1,2})/((?:19|20)\d\d)|"
                        rf"({_MONTHS})\s+(\d{{1,2}}),?\s+((?:19|20)\d\d))"
                        r"[^0-9%]{0,40}?(1\d\d(?:\.\d+)?|100(?:\.0+)?)\s*%", re.I)


def _dated_calls(text: str) -> dict:
    out = {}
    for m in CALL_DATED.finditer(text or ""):
        try:
            if m.group(1):
                d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            elif m.group(4):
                d = dt.date(int(m.group(6)), int(m.group(4)), int(m.group(5)))
            else:
                d = dt.date(int(m.group(9)), _MONTHS.split("|").index(m.group(7).lower()) + 1, int(m.group(8)))
        except ValueError:
            continue
        out.setdefault(d, float(m.group(10)))
    return out


_PRICE = r"(1\d\d(?:\.\d+)?|100(?:\.0+)?)\s*%"
# a price before its date, as summaries write it: "101.781% from June 2027", "par from June 1, 2028"
CALL_PRICE_FIRST = re.compile(rf"(?:{_PRICE}|\b(par)\b)[^0-9%;.]{{0,30}}?\b(?:from|on or after|on|after|beginning|"
                              rf"starting(?: on)?)\s+(?:({_MONTHS})\s+(?:(\d{{1,2}}),?\s+)?)?((?:19|20)\d\d)", re.I)
# the first call after a no-call period: "No call until June 1, 2026 (...); then 103.563%"
CALL_UNTIL = re.compile(rf"\b(?:until|before)\s+({_MONTHS})\s+(\d{{1,2}}),?\s+((?:19|20)\d\d)[^%]{{0,80}}?"
                        rf"\bthen\s+(?:at\s+)?{_PRICE}", re.I)


def _month(name: str) -> int:
    return _MONTHS.split("|").index(name.lower()) + 1


def _worded_calls(text: str, maturity: dt.date) -> dict:
    """Calls written in words (a reader's summary): the price first, or "until <date> ... then <price>"."""
    out = {}
    for m in CALL_UNTIL.finditer(text or ""):
        try:
            out.setdefault(dt.date(int(m.group(3)), _month(m.group(1)), int(m.group(2))), float(m.group(4)))
        except ValueError:
            continue
    for m in CALL_PRICE_FIRST.finditer(text or ""):
        price = 100.0 if m.group(2) else float(m.group(1))
        year = int(m.group(5))
        try:
            d = (dt.date(year, _month(m.group(3)), int(m.group(4) or maturity.day)) if m.group(3)
                 else _add_months(maturity, -12 * (maturity.year - year)))
        except ValueError:
            d = _add_months(maturity, -12 * (maturity.year - year))
        out.setdefault(d, price)
    return out


def parse_calls(text: str, maturity: dt.date) -> list:
    """[(call date, price)] from call schedule text. Full dates are used as written ("2028-06-01 101.781%",
    "06/01/2028 101.781%"); a year alone ("2027 ... 103.563%") calls on the bond's coupon anniversary (maturity's
    month and day) in that year. Summaries in words work too ("101.781% from June 2027, and par from June 2028";
    "no call until June 1, 2026; then 103.563%")."""
    dated = {d: p for d, p in {**_worded_calls(text, maturity), **_dated_calls(text)}.items() if d < maturity}
    if dated:
        return sorted(dated.items())
    out = {}
    for y, p in CALL_LINE.findall(text or ""):
        year = int(y)
        if year >= maturity.year:
            continue
        d = _add_months(maturity, -12 * (maturity.year - year))     # a 29 Feb maturity calls on 28 Feb
        out.setdefault(d, float(p))
    return sorted(out.items())


def call_rows(calls: list, maturity: dt.date, settle: dt.date, call_today: bool = True) -> list:
    """[(label, date paid, price)] for every call that can still happen: a call today when the bond is callable
    already (paid NOTICE_DAYS after settlement, at the price in force that day), then each later date on the
    schedule."""
    rows = [(f"call {d.isoformat()} at {p:.2f}", d, p) for d, p in calls if settle < d < maturity]
    paid = settle + dt.timedelta(days=NOTICE_DAYS)
    if call_today and paid < maturity and any(d <= settle for d, _ in calls):
        price = max((d, p) for d, p in calls if d <= paid)[1]
        rows.insert(0, (f"{CALL_TODAY} (paid {paid.isoformat()}) at {price:.2f}", paid, price))
    return rows


CALL_TODAY = "call today"                          # how the label of a call today starts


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
    worst_price: float = 100.0                     # what is paid on the worst date


def yields(clean: float, coupon_pct: float, maturity: dt.date, calls: list = (), trade: Optional[dt.date] = None,
           treasuries: Optional[dict] = None, call_today: bool = True) -> Yields:
    """Yield to maturity and to each call, the worst of them, its duration, and the spread to Treasuries
    (treasuries: {years: yield %}, e.g. from FRED's DGS series). A bond already callable counts a call today
    (call_rows). call_today=False leaves that one out: for what a bond earns over years, where a yield that only
    holds for a month means nothing. Raises ValueError if the bond has matured by settlement."""
    settle = settlement(trade or dt.date.today())
    if maturity <= settle:
        raise ValueError(f"the bond matured on {maturity.isoformat()}, before settlement on {settle.isoformat()}")
    rows = [(f"maturity {maturity.isoformat()}", maturity, 100.0)] + call_rows(calls, maturity, settle, call_today)
    by = [(label, d, yield_from_price(clean, coupon_pct, maturity, settle, p, d), p) for label, d, p in rows]
    ytm = by[0][2]
    worst = min(by, key=lambda r: r[2])
    dur = mod_duration(worst[2], coupon_pct, maturity, settle, worst[3], worst[1])
    out = Yields(clean, settle, accrued(coupon_pct, maturity, settle), ytm, worst[2], worst[0], worst[1], dur,
                 [r[:3] for r in by], worst_price=worst[3])
    if treasuries:
        life = (worst[1] - settle).days / 365.25
        t = interpolate(treasuries, life)
        if t is not None:
            out.spread_bp = (worst[2] * 100 - t) * 100
            out.treasury = f"{life:.1f}-year Treasury {t:.2f}%"
    return out


def interpolate(curve: dict, years: float) -> Optional[float]:
    """The Treasury yield (%) for a life in years, read along a straight line between the two nearest points of
    the curve (flat beyond its ends). Keys may be numbers or text like "5"."""
    pts = sorted((float(k), float(v)) for k, v in curve.items() if v is not None)
    if not pts:
        return None
    if years <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= years <= x1:
            return y0 + (y1 - y0) * (years - x0) / (x1 - x0)
    return pts[-1][1]


def fill_from_price(clean: float, coupon_pct: float, maturity: dt.date, call_text: str = "",
                    trade_date: Optional[dt.date] = None, treasuries: Optional[dict] = None) -> dict:
    """The pricing boxes worked out from the clean price alone, keyed like the app's inputs:
    px_clean, px_accrued, px_duration, our_ytw (percent), px_oas (bp; a spread to the Treasury curve, not a true
    option-adjusted spread), plus `explain` (plain-English lines) and `problem` (None, or why nothing was filled).
    treasuries: {years: yield} in percent (4.10) or decimal (0.041), as engine.rates stores it."""
    out = {"px_clean": None, "px_accrued": None, "px_duration": None, "our_ytw": None, "px_oas": None,
           "explain": [], "problem": None, "note": ""}
    try:
        clean = float(clean)
        coupon_pct = float(coupon_pct)
    except (TypeError, ValueError):
        out["problem"] = "type a clean price and the coupon first"
        return out
    if not 0 < clean < 1000 or coupon_pct < 0 or maturity is None:
        out["problem"] = "the price, coupon or maturity is missing or not sensible"
        return out
    curve = None
    if treasuries:
        vals = [v for v in treasuries.values() if v is not None]
        scale = 100 if vals and max(vals) < 1 else 1
        curve = {k: v * scale for k, v in treasuries.items() if v is not None}
    calls = parse_calls(call_text, maturity)
    try:
        y = yields(clean, coupon_pct, maturity, calls, trade_date, curve)
    except ValueError as e:
        out["problem"] = str(e)
        return out
    trade = trade_date or dt.date.today()
    out.update(px_clean=round(clean, 3), px_accrued=round(y.accrued, 3), px_duration=round(y.duration, 2),
               our_ytw=round(y.ytw * 100, 3),
               px_oas=round(y.spread_bp) if y.spread_bp is not None else None)
    if y.ytw < 0:                                    # above a call price it could be redeemed at within weeks
        out.update(px_duration=None, our_ytw=None, px_oas=None)
        out["note"] = (f"The price is above what the company could pay to call the bond now, so the yield to worst is "
                       f"{y.ytw * 100:.1f}% a year (to the {y.worst}). The yield, duration and spread boxes were left "
                       "alone: a figure that only holds for a few weeks would distort the fair value.")
    prev, _ = coupon_dates(maturity, y.settle)
    lines = [
        f"Price {clean:.3f} (clean) traded {trade.isoformat()}, settling {y.settle.isoformat()} (one business day "
        "later, the US rule for corporate bonds).",
        f"Accrued interest {y.accrued:.3f}: the {coupon_pct:g}% coupon earned since the last coupon on "
        f"{prev.isoformat()}, counted on 30/360 days.",
        f"Yield to maturity {y.ytm * 100:.3f}% (redeemed at 100 on {maturity.isoformat()}).",
    ]
    for label, d, yy in y.by_date[1:]:
        lines.append(f"Yield to {label}: {yy * 100:.3f}%.")
    if any(label.startswith(CALL_TODAY) for label, _, _ in y.by_date):
        lines.append(f"The bond can be called already, so a call today counts too, paid {NOTICE_DAYS} days after "
                     "settlement (indentures ask for 10 to 60 days' notice).")
    if len(_flows(coupon_pct, maturity, y.settle, 100.0, maturity)) == 1:
        lines.append("Only one payment is left, so its yield is simple interest, as Excel's YIELD does.")
    if not calls and call_text:
        lines.append("No call dates could be read from the call schedule text, so only maturity was used.")
    elif not call_text:
        lines.append("No call schedule given, so only maturity was used.")
    lines.append(f"Yield to worst {y.ytw * 100:.3f}%: the lowest of these, to {y.worst}.")
    lines.append(f"Modified duration {y.duration:.2f} to that date: the price moves about {y.duration:.2f}% for a "
                 "1-point change in yield.")
    if y.spread_bp is not None:
        lines.append(f"Spread {y.spread_bp:.0f} bp: yield to worst minus the {y.treasury} (read off the Treasury "
                     "curve for the same life). An approximation of OAS, not a true option-adjusted spread.")
    else:
        lines.append("No Treasury curve given, so the spread was left blank.")
    lines.append("Estimates from the price alone; Bloomberg figures you type in take priority.")
    out["explain"] = lines
    return out


# ------------------------------------------------------------------ price files

@dataclass
class PricePoint:
    day: str                      # trade date, YYYY-MM-DD
    price: float                  # clean price per 100 of face
    cusip: str = ""
    size: Optional[float] = None  # trade size (face), when the file has one
    source: str = ""


class PriceFileProblem(ValueError):
    """A price file or feed that cannot be read; the message is plain English for the screen."""


# Column names in priority order: the first word that matches any column wins, so "PX_LAST" beats "PX_BID" and
# "Trade Date" beats "Maturity Date".
DATE_WORDS = ("trd_exctn_dt", "executiondate", "execution date", "trade date", "trade dt", "trade_date", "tradedate",
              "date", "day")
PRICE_WORDS = ("rptd_pr", "px_last", "last price", "close", "price", "px_mid", "mid", "px", "last")
CUSIP_WORDS = ("cusip",)
SIZE_WORDS = ("entrd_vol_qt", "entrd_vol", "size", "volume", "quantity", "qty", "amount")
NOT_DATE = ("maturity", "settle", "issue", "call")
NOT_PRICE = ("yield", "yld", "spread", "date", "time", "change", "chg")


def _col(heads: list, words: tuple, avoid: tuple = ()) -> Optional[int]:
    low = [h.lower().strip() for h in heads]
    for w in words:
        for i, h in enumerate(low):
            if w in h and not any(a in h for a in avoid if a not in w):
                return i
    return None


def _header(rows: list, avoid: tuple = NOT_PRICE) -> tuple:
    """(header row index, date column, price column): Bloomberg exports often put a few title rows on top."""
    for k, r in enumerate(rows[:15]):
        di, pi = _col(r, DATE_WORDS, NOT_DATE), _col(r, PRICE_WORDS, avoid)
        if di is not None and pi is not None and di != pi:
            return k, di, pi
    raise PriceFileProblem("it needs a date column and a price column (e.g. 'Date' and 'Price')")


def _bid_ask_header(rows: list) -> tuple:
    """(header row, date column, (bid column, ask column)) for a file with bid and ask but no price column."""
    for k, r in enumerate(rows[:15]):
        di = _col(r, DATE_WORDS, NOT_DATE)
        bi, ai = _col(r, ("px_bid", "bid"), NOT_PRICE), _col(r, ("px_ask", "ask", "offer"), NOT_PRICE)
        if di is not None and bi is not None and ai is not None and len({di, bi, ai}) == 3:
            return k, di, (bi, ai)
    raise PriceFileProblem("it needs a date column and a price column (e.g. 'Date' and 'Price')")


def _number(v: str, decimal_comma: bool = False) -> Optional[float]:
    v = (v or "").replace("$", "").replace("%", "").strip()
    if decimal_comma:                                  # "105,25" in a semicolon file saved by a European Excel
        v = v.replace(".", "").replace(",", ".")
    try:
        return float(v.replace(",", ""))
    except ValueError:
        return None


def _delimiter(text: str) -> str:
    """',' as usual; ';' (a European Excel) or a tab (copied from a screen) when the first lines use that instead."""
    head = [ln for ln in text.splitlines()[:15] if ln.strip()]
    counts = {d: sum(ln.count(d) for ln in head) for d in (",", ";", "\t")}
    best = max(counts, key=counts.get)
    return best if counts[best] > counts[","] else ","


def _excel_rows(raw: bytes) -> list:
    """The first sheet of an .xlsx as rows of text, the way the CSV reader gives them."""
    import openpyxl
    try:
        ws = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True).worksheets[0]
        rows = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]
    except Exception as e:                                       # noqa: BLE001  (a damaged or protected workbook)
        raise PriceFileProblem("the Excel file could not be opened (save it as a CSV and try again)") from e
    return [r for r in rows if any(c.strip() for c in r)]


def read_price_file(raw: bytes, name: str = "", cusip: str = "") -> list:
    """[PricePoint], oldest first, from a CSV or .xlsx with a date column and a price column (Bloomberg export, TRACE via
    WRDS, a broker sheet), or bid and ask columns (their middle is used). Commas, semicolons (a European Excel, with
    decimal commas) and tabs all work. Optional CUSIP column (rows for other bonds are dropped when our CUSIP is known; the
    first 8 characters are compared, so a 9-character CUSIP with its check digit matches) and size column.
    Raises PriceFileProblem with a plain message when nothing can be read."""
    if not raw:
        raise PriceFileProblem("the file is empty")
    decimal_comma = False
    if raw[:4] == b"PK\x03\x04":                              # an Excel workbook (.xlsx): its first sheet
        rows = _excel_rows(raw)
    else:
        text = raw.decode("utf-8-sig", errors="replace")
        delim = _delimiter(text)
        decimal_comma = delim == ";"
        try:
            rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
        except csv.Error:
            raise PriceFileProblem("it is not a CSV file (save it from Excel as 'CSV UTF-8')")
    if len(rows) < 2:
        raise PriceFileProblem("the file has no rows of prices")
    bid_ask = None
    try:                                              # a price column that isn't a bid or an ask
        k, di, pi = _header(rows, NOT_PRICE + ("bid", "ask", "offer"))
    except PriceFileProblem:
        try:                                          # bid and ask columns: their middle is the price
            k, di, bid_ask = _bid_ask_header(rows)
            pi = bid_ask[0]
        except PriceFileProblem:                      # a bid (or ask) column alone
            k, di, pi = _header(rows)
    heads = rows[k]
    ci = _col(heads, CUSIP_WORDS)
    si = _col(heads, SIZE_WORDS)
    want = (cusip or "").strip().upper()[:8]
    out, other = [], 0
    for r in rows[k + 1:]:
        if bid_ask:
            b, a = (_number(r[j], decimal_comma) if j < len(r) else None for j in bid_ask)
            price = (b + a) / 2 if b is not None and a is not None else None
        else:
            price = _number(r[pi], decimal_comma) if pi < len(r) else None
        day = _day(r[di]) if di < len(r) else None
        if price is None or day is None or not 1 <= price <= 300:
            continue
        cu = r[ci].strip().upper() if ci is not None and ci < len(r) else ""
        if want and cu and cu[:8] != want:
            other += 1
            continue
        size = _number(r[si], decimal_comma) if si is not None and si < len(r) else None
        out.append(PricePoint(day, price, cu, size, name))
    if not out:
        extra = f" for CUSIP {cusip}" + (f" ({other} rows were for other bonds)" if other else "") if want else ""
        raise PriceFileProblem("no rows with a readable date and a price between 1 and 300" + extra)
    return sorted(out, key=lambda p: p.day)


DAY_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y%m%d", "%d-%b-%Y", "%d-%b-%y", "%Y/%m/%d", "%d %b %Y",
               "%b %d %Y", "%B %d %Y", "%m-%d-%Y")


def _day(v: str) -> Optional[str]:
    """A date in any of the usual spreadsheet forms -> "YYYY-MM-DD"; a time after it is ignored. None if unreadable.
    Day-first forms like 18/12/2026 are not read (ambiguous with US month-first)."""
    v = (v or "").strip().replace(",", " ")
    if not v:
        return None
    v = re.split(r"[T ](?=\d{1,2}:)", v)[0].strip()          # drop a time part ("2026-12-18 14:05", "...T14:05")
    v = " ".join(v.split())
    for f in DAY_FORMATS:
        try:
            return dt.datetime.strptime(v, f).date().isoformat()
        except ValueError:
            continue
    return None


def latest(points: list, days: int = 5) -> tuple:
    """(last trade, size-weighted price of the last `days` calendar days ending at the last trade, or None when no
    trade there has a size). Raises PriceFileProblem when there are no prices."""
    if not points:
        raise PriceFileProblem("there are no prices")
    pts = sorted(points, key=lambda p: p.day)
    last = pts[-1]
    cut = (dt.date.fromisoformat(last.day) - dt.timedelta(days=days)).isoformat()
    w = [(p.price, p.size) for p in pts if p.day > cut and p.size]
    vwap = sum(p * s for p, s in w) / sum(s for _, s in w) if w else None
    return last, vwap
