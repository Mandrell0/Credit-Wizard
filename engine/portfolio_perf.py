"""How the portfolio has done, how it compares with the market, and where it can improve.

    performance(valued, today)            -> [BondPerf]   each bond's price change, total return (with the coupons
                                                          received) and yearly return since purchase
    portfolio_total(perfs)                -> (total return, yearly return)   weighted by what each bond cost
    history(positions, points, today)     -> {"Portfolio" or an industry: [(date, cumulative return %)]}
                                             from a price file with dates (or FINRA trades)
    calendar_years(series)                -> {year: return %}   year-over-year growth from a history line
    diversification(summary)              -> Diversity   how spread out the money is (issuers and industries)
    benchmark / tranche / industry series -> FRED (free key) and Alpha Vantage (free key) lines over time
    recommendations(...)                  -> [Rec]       where the portfolio can improve, and what each loser teaches

Plain arithmetic on the app's bond math; no AI. Returns are in percent. A figure that can't be worked out is None.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import statistics
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

from . import bond_math as bm
from . import cache_files
from . import fred
from . import keys
from . import portfolio as P
from . import timeframe

# ICE BofA indexes on FRED (free key: FRED_API_KEY). Total return indexes are the benchmarks; option-adjusted spreads
# and effective yields are by rating tranche. FRED publishes about the last 3 years of ICE BofA data.
BENCHMARKS = {"US High Yield (ICE BofA)": "BAMLHYH0A0HYM2TRIV",
              "US Investment Grade Corporates (ICE BofA)": "BAMLCC0A0CMTRIV",
              "BBB Corporates (ICE BofA)": "BAMLCC0A4BBBTRIV", "BB High Yield (ICE BofA)": "BAMLHYH0A1BBTRIV",
              "B High Yield (ICE BofA)": "BAMLHYH0A2BTRIV", "CCC and Lower (ICE BofA)": "BAMLHYH0A3CMTRIV"}
RISK_FREE = "DGS3MO"                             # 3-month Treasury bill yield (constant maturity, bond-equivalent)
RISK_FREE_NAME = "3-Month Treasury Bills"
STALE_DAYS = 10
TRANCHE_SPREAD = {"High yield (all)": fred.OAS["HY"], "BBB": fred.OAS["BBB"], "BB": fred.OAS["BB"],
                  "B": fred.OAS["B"], "CCC and below": fred.OAS["CCC"]}
TRANCHE_YIELD = {"HY": "BAMLH0A0HYM2EY", "BBB": "BAMLC0A4CBBBEY", "BB": "BAMLH0A1HYBBEY", "B": "BAMLH0A2HYBEY",
                 "CCC and below": "BAMLH0A3HYCEY"}
# the industry's stock market fund (SPDR sector ETFs; iShares for transport), as a market view of the industry
SECTOR_ETF = [(r"transport|freight|truck|airline|rail|shipping|logistic", "IYT", "iShares Transportation"),
              (r"energy|oil|gas|midstream|pipeline", "XLE", "Energy Select Sector SPDR"),
              (r"chemical|metal|mining|material|paper|packag|steel", "XLB", "Materials Select Sector SPDR"),
              (r"retail|restaurant|auto|leisure|hotel|apparel|homebuild|consumer(?! staples)|gaming|cruise",
               "XLY", "Consumer Discretionary Select Sector SPDR"),
              (r"food|beverage|grocery|staples|household|tobacco|agri", "XLP", "Consumer Staples Select Sector SPDR"),
              (r"health|pharma|hospital|medical|biotech", "XLV", "Health Care Select Sector SPDR"),
              (r"tech|software|semiconductor|computer|data|electronic", "XLK", "Technology Select Sector SPDR"),
              (r"telecom|media|cable|communication|wireless|entertain|\btmt\b", "XLC",
               "Communication Services Select Sector SPDR"),
              (r"utilit|power|electric", "XLU", "Utilities Select Sector SPDR"),
              (r"bank|financ|insur|lend", "XLF", "Financial Select Sector SPDR"),
              (r"real estate|reit|propert", "XLRE", "Real Estate Select Sector SPDR"),
              (r"industr|aerospace|defense|machinery|manufactur|building|construction|services", "XLI",
               "Industrial Select Sector SPDR")]
WEEKLY = "https://www.alphavantage.co/query?function=TIME_SERIES_WEEKLY&symbol={t}&apikey={k}"
# weekly closes adjusted for distributions (a bond fund's monthly interest payouts), so the line is a total return
WEEKLY_ADJUSTED = "https://www.alphavantage.co/query?function=TIME_SERIES_WEEKLY_ADJUSTED&symbol={t}&apikey={k}"
HISTORY_YEARS = 10           # weekly closes kept per fund (the charts' Max)
# Benchmarks from exchange-traded funds (Alpha Vantage's free key), stand-ins for indexes that aren't free. Their
# returns are after the fund's fee, and the fund holds a sample of the index, so they track it closely, not exactly.
ETF_BENCHMARKS = {
    "Leveraged loans: BKLN ETF (Morningstar LSTA US Leveraged Loan 100 stand-in)": "BKLN",
    "US High Yield: HYG ETF (iBoxx USD Liquid High Yield stand-in, longer history)": "HYG",
}
SECTOR_CACHE = Path(__file__).resolve().parent.parent / "data" / "sector_cache.json"
SECTOR_REFRESH_DAYS = 7

LOSER = -2.0                   # a total return below -2% since purchase gets a look back
SELECTION_GAP = 0.75           # the bond's yield rose this much (points) more than its rating tranche: the credit
MARKET_MOVE = 0.25             # the tranche's yield moved this much: the market
RICH, CHEAP = -0.5, 2.0        # yield to worst against its tranche's yield (points)


# ----------------------------------------------------------------------------------------------- returns
def coupons_between(p: P.Position, start: dt.date, end: dt.date) -> float:
    """Coupon paid (per 100 of face) on the coupon dates after `start` up to and including `end`."""
    if p.coupon is None or p.maturity is None or end <= start:
        return 0.0
    _, dates = bm.coupon_dates(p.maturity, start)
    return sum(p.coupon / bm.FREQ for d in dates if d <= end)


@dataclass
class BondPerf:
    label: str
    company: str
    cusip: str
    industry: str
    purchase_price: Optional[float]
    price: Optional[float]
    price_change: Optional[float]      # % change in clean price
    total_return: Optional[float]      # %: price change + coupons received + accrued interest change
    yearly: Optional[float]            # % a year: the total return annualized (when held at least MIN_DAYS)
    years: Optional[float]
    cost: Optional[float] = None       # $ paid (dirty), the weight in the portfolio's return
    days: Optional[int] = None         # days held


# ----------------------------------------------------------------------------------------------- annualizing
MIN_DAYS = 30                 # shorter than this, an annualized figure is mostly noise: not shown
SHORT_DAYS = 180              # shorter than this, it is shown with a warning that it can exaggerate
ANNUALIZE_NOTE = ("Annualized = (1 + return) ^ (365 / days) - 1: the yearly rate that, compounded, gives the same "
                  "return over the same days. It assumes the trend keeps going for a full year, so a short period "
                  "can exaggerate it (a 2% month becomes about 27% a year). Under 30 days it is not shown.")


def annualize(r_pct: Optional[float], days: Optional[int]) -> Optional[float]:
    """A return over `days` days as a yearly rate, compounded: (1 + r) ^ (365 / days) - 1, in %. None for under
    MIN_DAYS days, where one week's move would be blown up into a yearly figure."""
    if r_pct is None or not days or days < MIN_DAYS or r_pct <= -100:
        return None
    return ((1 + r_pct / 100) ** (365 / days) - 1) * 100


@dataclass
class Period:
    name: str                          # "Last 3 months", "Year to date", "Since the first purchase"
    start: dt.date
    end: dt.date
    days: int
    ret: float                         # % over the period
    annualized: Optional[float]        # % a year (None under MIN_DAYS)

    @property
    def short(self) -> bool:
        return self.days < SHORT_DAYS


def _usable(positions: list, prices: dict, today: dt.date) -> list:
    """The lots the returns over time can count: bought on a known day at a known price, with prices since (by CUSIP) or a sale."""
    return [p for p in positions if p.purchase_date and p.purchase_date <= today and p.par and p.purchase_price and p.coupon is not None
            and p.maturity and ((p.cusip and p.cusip.upper()[:8] in prices) or (p.sold_date and p.sold_price))
            and (p.sold_date is None or p.sold_date >= p.purchase_date)]


def left_out(positions: list, points: list, today: Optional[dt.date] = None) -> list:
    """The bonds growth_line can't count, by name."""
    ok = {id(p) for p in _usable(positions, _by_cusip(points), today or dt.date.today())}
    return list(dict.fromkeys(p.label for p in positions if id(p) not in ok and p.par))


def growth_line(positions: list, points: list, today: Optional[dt.date] = None) -> list:
    """[(date, cumulative %)], one a day: the portfolio's time-weighted return, the standard way to measure a fund's growth.
    Each day's return is the change in value of the bonds held over that day (price, accrued interest and coupons received),
    so money put in or taken out is not growth; the days are then chained: (1 + r1) x (1 + r2) x ... - 1. Coupons already
    received are left out of both ends of a day, as if put back into the portfolio: a total return index does the same, so the
    two can be compared. A lot counts from the day it was bought, at its purchase price, to the day it was sold (sold_date), at
    its sale price: any stretch of the line holds only what was held during it."""
    today = today or dt.date.today()
    prices = _by_cusip(points)
    usable = _usable(positions, prices, today)
    if not usable:
        return []
    first = min(p.purchase_date for p in usable)
    last = min(today, max(p.sold_date or today for p in usable))            # everything sold: the line stops there
    n = (last - first).days
    if n <= 0:
        return [(first, 0.0)]
    days = [first + dt.timedelta(days=i) for i in range(n + 1)]
    settle = [bm.settlement(d) for d in days]
    before, after = [0.0] * (n + 1), [0.0] * (n + 1)                          # by day: the value it began and ended with
    for p in usable:
        i0 = (p.purchase_date - first).days
        i1 = min(n, (min(p.sold_date or last, p.maturity - dt.timedelta(days=1)) - first).days)
        series = [x for x in prices.get((p.cusip or "").upper()[:8], []) if x.day >= p.purchase_date.isoformat()]
        prev, coupons = bm.coupon_dates(p.maturity, settle[i0])
        each, px, k, got, worth = p.coupon / bm.FREQ, p.purchase_price, 0, 0.0, None
        for i in range(i0, i1 + 1):
            if i > i0:
                while k < len(series) and series[k].day <= days[i].isoformat():
                    px, k = series[k].price, k + 1
            if p.sold_price and days[i] == p.sold_date:
                px = p.sold_price
            new = 0.0
            while coupons and coupons[0] <= settle[i]:
                prev, new = coupons.pop(0), new + each
            now = px + each * bm._d360(prev, settle[i]) / (360 / bm.FREQ)
            if worth is not None:
                before[i] += p.par * worth / 100
                after[i] += p.par * (now + new) / 100
            worth = now
    line, level = [(first, 0.0)], 1.0
    for i in range(1, n + 1):
        if before[i] > 0:
            level *= after[i] / before[i]
        line.append((days[i], (level - 1) * 100))
    return line


def growth_lines(positions: list, points: list, today: Optional[dt.date] = None) -> dict:
    """{"Portfolio": growth_line, industry: growth_line}: the whole portfolio, and the bonds of each industry."""
    groups = {"Portfolio": list(positions)}
    for p in positions:
        groups.setdefault(p.industry or "Not given", []).append(p)
    lines = {k: growth_line(v, points, today) for k, v in groups.items()}
    return {k: v for k, v in lines.items() if len(v) > 1}


@dataclass
class Overall:
    held: float                        # $ made on the bonds held now, coupons included
    sold: float                        # $ made on what was sold, coupons included
    sales: list                        # [BondPerf] of each lot sold, over the days it was held

    @property
    def made(self) -> float:
        return self.held + self.sold


def overall(perfs: list, sold: list) -> Overall:
    """The $ made since the first buy: price change, coupons received and accrued interest, on the bonds held and those sold."""
    sales = [bond_return(p, p.sold_price, p.sold_date) for p in sold if p.sold_date]
    money = lambda rows: sum(b.total_return * b.cost / 100 for b in rows if b.total_return is not None and b.cost)      # noqa: E731
    return Overall(money(perfs), money(sales), sales)


def held_during(positions: list, start: dt.date, end: dt.date) -> tuple:
    """(bonds held at any time in the stretch, how many of them were sold in it). A bond bought twice is one bond."""
    name = lambda p: (p.cusip or "").upper()[:8] or p.label               # noqa: E731
    mine = [p for p in positions if p.purchase_date and p.purchase_date < end and (p.sold_date is None or p.sold_date > start)
            and (p.maturity is None or p.maturity > start)]
    return len({name(p) for p in mine}), len({name(p) for p in mine if p.sold_date and p.sold_date <= end})


# ------------------------------------------------------------------------- against an index and Treasury bills
def risk_free_index(bills: Optional[fred.Series], today: Optional[dt.date] = None) -> Optional[fred.Series]:
    """Money kept in 3-month Treasury bills, as an index: each day earns that day's yield (a bond-equivalent yield, so
    (1 + y/2) ^ (2 x days / 365)). Runs to today at the last yield."""
    if bills is None or not bills.obs:
        return None
    today = today or dt.date.today()
    days = [dt.date.fromisoformat(k) for k in sorted(bills.obs)]
    level, obs = 100.0, {days[0].isoformat(): 100.0}
    for a, b in zip(days, days[1:] + ([today] if days[-1] < today else [])):
        level *= (1 + bills.obs[a.isoformat()] / 200) ** (2 * (b - a).days / 365)
        obs[b.isoformat()] = level
    return replace(bills, title=RISK_FREE_NAME, units="Index", obs=obs)


def index_return(series: Optional[fred.Series], start: Optional[dt.date], end: dt.date) -> Optional[float]:
    """% an index moved between two days, or None when it has no reading within STALE_DAYS before either one (its
    history starts later, or the saved copy is old)."""
    if series is None or start is None:
        return None
    a, b = series.on_or_before(start), series.on_or_before(end)
    late = lambda got, day: got is None or (day - dt.date.fromisoformat(got[0])).days > STALE_DAYS
    if late(a, start) or late(b, end) or not a[1] or a[0] == b[0]:
        return None
    return (b[1] / a[1] - 1) * 100


@dataclass
class Against:
    label: str
    start: Optional[dt.date]
    ret: float                       # the bond's total return since purchase, %
    index: str                       # its rating's index ("BB"), "" without one
    index_ret: Optional[float]
    bills_ret: Optional[float]

    @property
    def gap(self) -> Optional[float]:
        return None if self.index_ret is None else self.ret - self.index_ret

    @property
    def over_bills(self) -> Optional[float]:
        return None if self.bills_ret is None else self.ret - self.bills_ret


def against_rating(valued: list, perfs: list, returns: dict, bills: Optional[fred.Series],
                   today: Optional[dt.date] = None) -> list:
    """[Against]: each bond's total return since purchase next to its rating's index and Treasury bills over the same
    days, the biggest lead first; bonds without an index to compare with come last."""
    today = today or dt.date.today()
    out = []
    for v, b in zip(valued, perfs):
        if b.total_return is None or not b.days:
            continue
        key = _tranche_key(v.p.rating) or ""
        out.append(Against(b.label, v.p.purchase_date, b.total_return, key,
                           index_return(returns.get(key), v.p.purchase_date, today),
                           index_return(bills, v.p.purchase_date, today)))
    return sorted(out, key=lambda x: (x.gap is None, -(x.gap or 0)))


def periods(line: list, today: Optional[dt.date] = None) -> list:
    """[Period]: the portfolio's growth over the last 3 and 6 months, the year to date and since the first
    purchase, each with its annualized rate, from a growth_line. A period starting before the line is left out."""
    if len(line) < 2:
        return []
    today = today or line[-1][0]
    first, end_d, end_r = line[0][0], line[-1][0], line[-1][1]

    def at(day):
        best = None
        for d, r in line:
            if d <= day:
                best = (d, r)
        return best

    out = []
    for name, start in (("Last 3 months", timeframe.start_of("3M", today)),
                        ("Last 6 months", timeframe.start_of("6M", today)),
                        ("Year to date", timeframe.start_of("YTD", today)),
                        ("Since the first purchase", first)):
        if start < first:
            continue
        got = at(start)
        if got is None:
            continue
        d0, r0 = got
        ret = ((1 + end_r / 100) / (1 + r0 / 100) - 1) * 100
        n = (end_d - d0).days
        if n <= 0:
            continue
        out.append(Period(name, d0, end_d, n, ret, annualize(ret, n)))
    return out


def bond_return(p: P.Position, price: Optional[float], today: dt.date) -> BondPerf:
    out = BondPerf(p.label, p.company, p.cusip, p.industry or "Not given", p.purchase_price, price, None, None,
                   None, None)
    if price is None or p.purchase_price is None or not p.purchase_price:
        return out
    out.price_change = (price / p.purchase_price - 1) * 100
    if p.purchase_date is None or p.coupon is None or p.maturity is None:
        return out
    if p.maturity <= bm.settlement(today):           # repaid already: no coupons or accrued interest after maturity
        return out
    try:
        a0 = bm.accrued(p.coupon, p.maturity, bm.settlement(p.purchase_date))
        a1 = bm.accrued(p.coupon, p.maturity, bm.settlement(today))
    except (ValueError, ZeroDivisionError):
        return out
    paid = coupons_between(p, bm.settlement(p.purchase_date), bm.settlement(today))
    cost = p.purchase_price + a0
    out.total_return = ((price + a1 + paid) / cost - 1) * 100
    out.days = max((today - p.purchase_date).days, 0)
    out.years = out.days / 365.25
    out.yearly = annualize(out.total_return, out.days)
    if p.par:
        out.cost = p.par * cost / 100
    return out


def performance(valued: list, today: Optional[dt.date] = None) -> list:
    today = today or dt.date.today()
    return [bond_return(v.p, v.price if not v.price_source.startswith("purchase") else None, today) for v in valued]


def best_worst(perfs: list) -> tuple:
    """The best and worst bond held (a line with no par held is not a holding, so it is never named)."""
    held = [b for b in perfs if b.cost] or perfs
    ranked = [b for b in held if b.total_return is not None] or [b for b in held if b.price_change is not None]
    if not ranked:
        return None, None
    key = (lambda b: b.total_return) if ranked[0].total_return is not None else (lambda b: b.price_change)
    return max(ranked, key=key), min(ranked, key=key)


def portfolio_total(perfs: list) -> tuple:
    """(total return %, yearly return %) of the bonds with a cost, weighted by what each cost."""
    rows = [b for b in perfs if b.total_return is not None and b.cost]
    if not rows:
        return None, None
    cost = sum(b.cost for b in rows)
    total = sum(b.total_return * b.cost for b in rows) / cost
    yr = [(b.yearly, b.cost) for b in rows if b.yearly is not None]
    yearly = sum(y * c for y, c in yr) / sum(c for _, c in yr) if yr else None
    return total, yearly


# ----------------------------------------------------------------------------------------------- history
def _by_cusip(points: list) -> dict:
    out = {}
    for pt in points:
        if pt.cusip:
            out.setdefault(pt.cusip.upper()[:8], []).append(pt)
    for v in out.values():
        v.sort(key=lambda x: x.day)
    return out


def _price_on(series: list, day: str) -> Optional[float]:
    last = None
    for pt in series:
        if pt.day > day:
            break
        last = pt.price
    return last


def history(positions: list, points: list, today: Optional[dt.date] = None, step_days: int = 7) -> dict:
    """{"Portfolio": [(date, %)], industry: [(date, %)]}: the cumulative return on each date (every week) of the
    bonds held that day, against what they cost: (prices + accrued + coupons received) / cost - 1. Before a bond's
    first price in the file its purchase price is used. Needs the price file's dates and each bond's CUSIP,
    purchase date and price, coupon, maturity and par."""
    today = today or dt.date.today()
    prices = _by_cusip(points)
    usable = [p for p in positions if p.cusip and p.cusip.upper()[:8] in prices and p.purchase_date and p.par
              and p.purchase_price and p.coupon is not None and p.maturity]
    if not usable:
        return {}
    start = min(p.purchase_date for p in usable)
    days, d = [], start
    while d < today:
        days.append(d)
        d += dt.timedelta(days=step_days)
    days.append(today)
    groups = {"Portfolio": usable}
    for p in usable:
        groups.setdefault(p.industry or "Not given", []).append(p)
    out = {}
    for name, members in groups.items():
        line = []
        for day in days:
            held = [p for p in members if p.purchase_date <= day and p.maturity > day]
            if not held:
                continue
            value = cost = 0.0
            for p in held:
                px = _price_on(prices[p.cusip.upper()[:8]], day.isoformat()) or p.purchase_price
                s0, s1 = bm.settlement(p.purchase_date), bm.settlement(day)
                a0, a1 = bm.accrued(p.coupon, p.maturity, s0), bm.accrued(p.coupon, p.maturity, s1)
                value += p.par * (px + a1 + coupons_between(p, s0, s1)) / 100
                cost += p.par * (p.purchase_price + a0) / 100
            line.append((day, (value / cost - 1) * 100))
        if len(line) > 1:
            out[name] = line
    return out


def calendar_years(line: list) -> dict:
    """{year: % growth in that calendar year} from a cumulative-return line (the first and last reading of each
    year; the first year counts from the start of the line)."""
    if len(line) < 2:
        return {}
    out, prev = {}, (line[0][0], line[0][1])
    by = {}
    for d, r in line:
        by.setdefault(d.year, []).append((d, r))
    for y in sorted(by):
        end = by[y][-1][1]
        out[y] = ((1 + end / 100) / (1 + prev[1] / 100) - 1) * 100
        prev = by[y][-1]
    return out


def rebased(obs: dict, start: dt.date) -> list:
    """[(date, index = 100 at `start`)] from a FRED series (date text -> value)."""
    pts = sorted((dt.date.fromisoformat(k), v) for k, v in obs.items() if v is not None)
    pts = [(d, v) for d, v in pts if d >= start]
    if not pts or not pts[0][1]:
        return []
    base = pts[0][1]
    return [(d, v / base * 100) for d, v in pts]


def as_return(line: list) -> list:
    """A cumulative-return line (%) as an index (100 = start), to sit on the same chart as a benchmark."""
    return [(d, 100 + r) for d, r in line]


def industry_bonds(positions: list, points: list, industry: str, today: Optional[dt.date] = None,
                   days: int = 365, step_days: int = 7, start: Optional[dt.date] = None) -> dict:
    """A bond-market view of one industry from the bonds the fund holds in it: {company: [(date, % price change)]}
    plus "Average of our bonds" when there are two or more. Each line starts at 0 on its first price in the last
    `days` days, or since `start` when given (price file, FINRA trades or, for the example only, its made-up path).
    Bonds with fewer than two prices are left out. `today` is also the window's end."""
    today = today or dt.date.today()
    since = (start or (today - dt.timedelta(days=days))).isoformat()
    prices = _by_cusip(points)
    out = {}
    for p in positions:
        if (p.industry or "Not given") != industry or not p.cusip:
            continue
        series = [pt for pt in prices.get(p.cusip.upper()[:8], []) if since <= pt.day <= today.isoformat()]
        if len(series) < 2:
            continue
        first = dt.date.fromisoformat(series[0].day)
        line, d = [], first
        while d <= today:
            px = _price_on(series, d.isoformat())
            if px is not None:
                line.append((d, (px / series[0].price - 1) * 100))
            d += dt.timedelta(days=step_days)
        if line and line[-1][0] != today:
            line.append((today, (series[-1].price / series[0].price - 1) * 100))
        name = p.company if p.company not in out else p.label
        out[name] = line
    if len(out) >= 2:
        by_day = {}
        for line in out.values():
            for d, v in line:
                by_day.setdefault(d, []).append(v)
        avg = [(d, statistics.fmean(v)) for d, v in sorted(by_day.items()) if len(v) >= 2]
        if len(avg) >= 2:
            out["Average of our bonds"] = avg
    return out


# ----------------------------------------------------------------------------------------------- the market's lines
def sector_for(industry: str) -> Optional[tuple]:
    """(ETF ticker, its name) for an industry written in the sheet, or None."""
    for pat, etf, name in SECTOR_ETF:
        if re.search(pat, industry or "", re.I):
            return etf, name
    return None


def activity_for(industry: str) -> Optional[tuple]:
    """(FRED series, what it measures) of the industry's activity (output, sales, tonnage), or None."""
    words = set(re.findall(r"[a-z]+", (industry or "").lower()))
    best = None
    for group, (sid, what) in fred.DEMAND.items():
        overlap = words & set(re.findall(r"[a-z]+", group.lower())) - {"and"}
        if overlap and (best is None or len(overlap) > best[0]):
            best = (len(overlap), sid, what)
    if best is None:
        hit = sector_for(industry)
        alias = {"IYT": "Transportation", "XLE": "Oil and gas", "XLB": "Chemicals", "XLY": "Retail and restaurants",
                 "XLP": "Food, beverage and agriculture", "XLV": "Healthcare", "XLK": "Technology",
                 "XLU": "Utilities and power", "XLI": "Industrials and manufacturing"}.get(hit[0] if hit else "")
        if alias:
            sid, what = fred.DEMAND[alias]
            return sid, what
        return None
    return best[1], best[2]


def without_splits(closes: dict) -> dict:
    """A fund's closes with share splits taken out: a week that ends at a half, a third... of the last one (or 2, 3... times it)
    is a split, never a sector's return, so the earlier prices are put on today's share count."""
    days, out, k = sorted(closes), {}, 1.0
    for i in range(len(days) - 1, -1, -1):
        out[days[i]] = closes[days[i]] * k
        if i and closes[days[i - 1]]:
            r = closes[days[i]] / closes[days[i - 1]]
            for n in range(2, 11):
                if abs(r * n - 1) < 0.08:
                    k /= n
                    break
                if abs(r / n - 1) < 0.08:
                    k *= n
                    break
    return {d: out[d] for d in days}


def sector_prices(etf: str, today: Optional[dt.date] = None, cache: Path = SECTOR_CACHE,
                  fetch: bool = True, adjusted: bool = False) -> tuple:
    """sector_closes, with share splits taken out."""
    closes, msg = sector_closes(etf, today, cache, fetch, adjusted)
    return without_splits(closes), msg


def sector_closes(etf: str, today: Optional[dt.date] = None, cache: Path = SECTOR_CACHE,
                  fetch: bool = True, adjusted: bool = False) -> tuple:
    """({date text: weekly close}, message). Alpha Vantage's free key (ALPHAVANTAGE_API_KEY), shared with the rest of
    the app's 25 requests a day; each fund is saved and refreshed once a week, up to HISTORY_YEARS back.
    adjusted: closes adjusted for distributions (a total return line, for the bond fund benchmarks); when the answer
    has no adjusted close, the plain close is used and the message says so."""
    from . import market
    today = today or dt.date.today()
    saved = cache_files.read(cache, {})
    name = f"{etf}:adjusted" if adjusted else etf
    got = saved.get(name)
    fresh = got and (today - dt.date.fromisoformat(got["fetched"])).days < SECTOR_REFRESH_DAYS
    if fresh or not fetch:
        return (got or {}).get("closes", {}), (PLAIN_NOTE if got.get("plain") else "") if got else "Not saved yet."
    key = keys.secret(keys.ALPHA_VANTAGE)
    if not key:
        return (got or {}).get("closes", {}), "Add a free Alpha Vantage key (ALPHAVANTAGE_API_KEY) to see the " \
                                              "industry's stock fund."
    if market.uses_left() <= 0:
        return (got or {}).get("closes", {}), "Alpha Vantage's 25 free requests for today are used up."
    try:
        req = urllib.request.Request((WEEKLY_ADJUSTED if adjusted else WEEKLY).format(t=etf, k=key))
        raw = json.loads(urllib.request.urlopen(req, timeout=15).read())
        market._count_use(market.USAGE)
        closes, plain = weekly_closes(raw, adjusted, today)
        if not closes:
            raise ValueError(raw.get("Note") or raw.get("Information") or "no prices in the answer")
    except Exception as e:                                   # noqa: BLE001
        return (got or {}).get("closes", {}), f"Alpha Vantage could not be read ({type(e).__name__})."
    saved[name] = {"fetched": today.isoformat(), "closes": closes, "plain": plain}
    try:
        cache_files.write(cache, json.dumps(saved))
    except OSError:
        pass
    return closes, PLAIN_NOTE if plain else ""


PLAIN_NOTE = "Alpha Vantage gave prices without distributions here, so this line leaves out the fund's payouts."


def weekly_closes(raw: dict, adjusted: bool, today: dt.date) -> tuple:
    """({date text: close}, plain) from an Alpha Vantage weekly answer, HISTORY_YEARS back. plain is True when an
    adjusted close was wanted but missing, so the plain close was used."""
    weekly = next((v for k, v in raw.items() if "time series" in k.lower() and isinstance(v, dict)), {})
    since = (today - dt.timedelta(days=round(HISTORY_YEARS * 365.25))).isoformat()
    out, plain = {}, False
    for d, v in weekly.items():
        if d < since or not isinstance(v, dict):
            continue
        adj = next((x for k, x in v.items() if "adjusted close" in k), None) if adjusted else None
        if adjusted and adj is None:
            plain = True
        close = adj if adj is not None else next((x for k, x in v.items() if k.endswith(" close")
                                                  and "adjusted" not in k), None)
        if close is not None:
            out[d] = float(close)
    return out, plain


def etf_benchmark(name: str, today: Optional[dt.date] = None, cache: Path = SECTOR_CACHE,
                  fetch: bool = True) -> tuple:
    """({date text: weekly close adjusted for distributions}, message) for one of ETF_BENCHMARKS."""
    return sector_prices(ETF_BENCHMARKS[name], today, cache, fetch, adjusted=True)


# ----------------------------------------------------------------------------------------------- diversification
@dataclass
class Diversity:
    issuer_hhi: float
    issuer_effective: float          # the number of equal-size issuers that would be as spread out
    industry_hhi: float
    industry_effective: float
    largest_issuer: tuple            # (name, weight)
    largest_industry: tuple
    verdict: str


def hhi(weights: dict) -> float:
    """Herfindahl-Hirschman index: the sum of squared weights (1 = all in one; 1/n = n equal parts)."""
    return sum(w * w for w in weights.values() if w)


def diversification(s: P.Summary) -> Optional[Diversity]:
    if not s.by_issuer:
        return None
    hi, hd = hhi(s.by_issuer), hhi(s.by_industry)
    ei, ed = (1 / hi if hi else 0.0), (1 / hd if hd else 0.0)
    top_i = max(s.by_issuer.items(), key=lambda x: x[1])
    top_d = max(s.by_industry.items(), key=lambda x: x[1])
    if ei >= 15 and ed >= 6:
        verdict = "Well spread: no single issuer or industry can sink the portfolio."
    elif ei >= 8 and ed >= 4:
        verdict = "Fairly spread, with room to add issuers or industries."
    else:
        verdict = "Concentrated: a few issuers or industries carry most of the risk."
    return Diversity(hi, ei, hd, ed, top_i, top_d, verdict)


# ----------------------------------------------------------------------------------------------- recommendations
@dataclass
class Rec:
    area: str                        # Diversification, Mandate, Relative value, Look back, Call, Maturities, Rates
    level: str                       # "act", "watch" or "good"
    text: str
    lesson: str = ""                 # what to do next time (look backs)


def _tranche_key(rating: str) -> Optional[str]:
    b = P.bucket(rating)
    return {"BBB": "BBB", "BB": "BB", "B": "B", "CCC and below": "CCC and below"}.get(b)


def _yield_at(p: P.Position, price: float, day: dt.date) -> Optional[float]:
    """Yield to worst (%) for looking back over the time held. A call that very day is left out: its yield holds for
    a month, so it can't be compounded over years or set against a rating's yield."""
    try:
        return bm.yields(price, p.coupon, p.maturity, bm.parse_calls(p.calls, p.maturity), trade=day,
                         call_today=False).ytw * 100
    except (ValueError, ZeroDivisionError, TypeError):
        return None


def look_back(v: P.Valued, perf: BondPerf, tranche: Optional[fred.Series], today: dt.date) -> Optional[Rec]:
    """Why a bond lost money: its yield to worst moved from purchase to now against its rating tranche's yield over
    the same days. Much more than the tranche: the credit (our pick); about the same: the market (rates and spreads);
    less: it held up better than its peers."""
    p = v.p
    if perf.total_return is None or perf.total_return >= LOSER or v.ytw is None or not p.purchase_date:
        return None
    y0 = _yield_at(p, p.purchase_price, p.purchase_date)
    y1 = _yield_at(p, v.price, today)
    if y0 is None or y1 is None:
        return None
    moved = y1 - y0
    t0 = tranche.on_or_before(p.purchase_date) if tranche else None
    t1 = tranche.on_or_before(today) if tranche else None
    head = f"{p.label} returned {perf.total_return:.1f}% since purchase: its yield to worst moved {moved:+.2f} points"
    if not (t0 and t1):
        return Rec("Look back", "watch", head + ". The rating tranche's yields aren't available (FRED key or rating "
                   "missing), so the app can't tell the market's part from the company's.")
    tmove = t1[1] - t0[1]
    gap = moved - tmove
    head += f" while bonds rated like it moved {tmove:+.2f} points."
    if gap > SELECTION_GAP:
        return Rec("Look back", "act", head + f" Most of the loss ({gap:.2f} points of yield) came from this company, "
                   "not the market: the market lost confidence in the credit.",
                   f"Recheck what the pitch missed on {p.company} (the quarterly update's thesis check shows which "
                   "reason broke), and weigh that risk harder in the next pitch in "
                   f"{p.industry or 'this industry'}.")
    if tmove > MARKET_MOVE:
        return Rec("Look back", "watch", head + " The loss is mostly the market (rates and credit spreads rose for "
                   "every bond of this rating), not the pick.",
                   "Timing, not selection: a shorter bond or a higher rating would have lost less in a market sell-off.")
    return Rec("Look back", "watch", head + " The move is mostly this bond's own (small), with the market flat.",
               "Watch the next quarter's numbers before deciding.")


def recommendations(valued: list, s: P.Summary, perfs: list, tranche_yields: dict, div: Optional[Diversity],
                    today: Optional[dt.date] = None, look_backs: bool = True) -> list:
    """Brief, checkable suggestions, the most pressing first. tranche_yields: {tranche: fred.Series} of effective
    yields (TRANCHE_YIELD). look_backs=False leaves out the losers' look backs (the screen shows them in
    gone_wrong's list instead)."""
    from . import pitch_update as U
    today = today or dt.date.today()
    out = []
    hy = tranche_yields.get("HY")
    hy = (hy.on_or_before(today) or (None, None))[1] if hy is not None else None
    for f in s.flags:
        area = "Mandate" if "outside the fund" in f else "Pricing" if "no price" in f else "Diversification"
        out.append(Rec(area, "act" if area != "Pricing" else "watch", f))
    if div is not None:
        if div.issuer_effective < 8:
            out.append(Rec("Diversification", "act", f"The portfolio is as spread out as {div.issuer_effective:.1f} "
                           "equal-size issuers: add issuers, or trim the largest "
                           f"({div.largest_issuer[0]}, {div.largest_issuer[1]:.0%}), so one default costs less."))
        if div.industry_effective < 4 and len(s.by_industry) > 0:
            out.append(Rec("Diversification", "watch", f"Industries: as spread as {div.industry_effective:.1f} equal "
                           f"ones. The next pitch could come from an industry the fund doesn't hold yet."))
    if s.ladder and s.market_value:
        year, mv = max(s.ladder.items(), key=lambda x: x[1])
        if mv / s.market_value > 0.40 and len(s.ladder) > 1:
            out.append(Rec("Maturities", "watch", f"{mv / s.market_value:.0%} of the value matures in {year}: the "
                           "fund will have a lot to reinvest at once. Spread new buys across other years."))
    if s.duration is not None and s.duration > 5:
        out.append(Rec("Rates", "watch", f"Average duration is {s.duration:.1f}: a 1% rise in yields costs about "
                       f"{s.duration:.1f}% of the portfolio's value (${-s.shock_up:,.0f}). Shorter bonds would cut that."))
    share_b = sum(w for k, w in s.by_rating.items() if k in ("B", "CCC and below"))
    if share_b > 0.6:
        out.append(Rec("Ratings", "watch", f"{share_b:.0%} of the value is rated B or lower: more yield, but more "
                       "default risk if the economy turns. BB names would steady it."))
    rich = []
    for v, b in zip(valued, perfs):
        key = _tranche_key(v.p.rating)
        ser = tranche_yields.get(key) if key else None
        rec = look_back(v, b, ser, today) if look_backs else None
        if rec:
            out.append(rec)
        # against the tranche, a call today is left out: its yield (often negative) holds for a month, while the
        # tranche's yield is a yield to worst over years
        yv = _yield_at(v.p, v.price, today) if v.price is not None else None
        yv = v.ytw if yv is None else yv
        if yv is not None and ser is not None and ser.on_or_before(today):
            ty = ser.on_or_before(today)[1]
            gap = yv - ty
            if gap < RICH:
                rich.append((gap, v))
                out.append(Rec("Relative value", "watch", f"{v.p.label} yields {yv:.2f}%, {abs(gap):.2f} points "
                               f"below bonds rated {v.p.rating} ({ty:.2f}%): the fund is paid less than its peers for "
                               "the same rating. A candidate to sell or swap if the price is high."))
            elif gap > CHEAP:
                out.append(Rec("Relative value", "act", f"{v.p.label} yields {yv:.2f}%, {gap:.2f} points above "
                               f"bonds rated {v.p.rating} ({ty:.2f}%): the market prices it like a weaker credit. "
                               "Recheck the thesis before the next quarter."))
        if v.price is not None and v.p.coupon is not None and v.p.maturity and v.p.calls:
            try:
                y = bm.yields(v.price, v.p.coupon, v.p.maturity, bm.parse_calls(v.p.calls, v.p.maturity), trade=today)
                odds = U.call_odds(v.p.coupon, v.p.maturity, bm.parse_calls(v.p.calls, v.p.maturity), y, today, hy)
            except (ValueError, ZeroDivisionError):
                odds = None
            if odds is not None and odds.level == "High":
                out.append(Rec("Call", "watch", f"{v.p.label} has about a {odds.year1:.0%} chance of being called within a year (it trades at {v.price:.2f}): its "
                               "price can't rise much past the call price. Consider taking the gain and reinvesting."))
    if len(rich) > 3:                    # one line, not a bullet per bond
        out = [r for r in out if not (r.area == "Relative value" and r.level == "watch" and "points below" in r.text)]
        rich.sort(key=lambda x: x[0])
        names = ", ".join(f"{v.p.company} ({g:+.2f})" for g, v in rich)
        out.append(Rec("Relative value", "watch", f"{len(rich)} bonds yield less than bonds of the same rating "
                       f"(points of yield against their tranche): {names}. The fund is paid less than its peers "
                       "for the same risk; the furthest below are candidates to sell or swap if their prices are "
                       "high."))
    best, worst = best_worst(perfs)
    if best is not None and best.total_return is not None and best.total_return > 0:
        out.append(Rec("Look back", "good", f"Best so far: {best.label}, {best.total_return:.1f}% since purchase. "
                       "Note what the pitch got right, to repeat it."))
    order = {"act": 0, "watch": 1, "good": 2}
    return sorted(out, key=lambda r: order.get(r.level, 3))


# ----------------------------------------------------------------------------------------------- what went wrong
# ICE BofA total return indexes by rating (FRED): what bonds rated like ours returned over the same days
TRANCHE_RETURN = {"BBB": "BAMLCC0A4BBBTRIV", "BB": "BAMLHYH0A1BBTRIV", "B": "BAMLHYH0A2BTRIV",
                  "CCC and below": "BAMLHYH0A3CMTRIV"}
SHORT_OF_PLAN = 1.0          # points of total return below what the purchase yield promised over the same time
BEHIND_PEERS = 1.5           # points of total return below bonds rated like it


@dataclass
class GoneWrong:
    label: str
    company: str
    industry: str
    kind: str                        # "Losing money" or "Earning less than expected"
    level: str                       # "act" or "watch"
    total_return: float              # % since purchase
    expected: Optional[float]        # % the purchase yield promised over the same time (the carry the pitch bought)
    peers: Optional[float]           # % bonds rated like it returned over the same time (FRED), when known
    dollars: Optional[float]         # $ short of what the purchase yield promised (None when not known)
    made: Optional[float]            # $ made (+) or lost (-) since purchase, all in
    why: str
    next_time: str


def expected_return(p: P.Position, years: Optional[float]) -> Optional[float]:
    """% the bond was set to earn from purchase to now if nothing moved: its yield to worst at the purchase price,
    compounded twice a year over the years held. That's what the pitch bought."""
    if years is None or not p.purchase_date or p.purchase_price is None or p.coupon is None or p.maturity is None:
        return None
    y0 = _yield_at(p, p.purchase_price, p.purchase_date)
    if y0 is None:
        return None
    return ((1 + y0 / 200) ** (2 * years) - 1) * 100


def peer_return(p: P.Position, series: Optional[fred.Series], today: dt.date) -> Optional[float]:
    """% the rating tranche's total return index moved from the purchase date to today."""
    if series is None or not p.purchase_date:
        return None
    a, b = series.on_or_before(p.purchase_date), series.on_or_before(today)
    if not a or not b or not a[1] or a[0] == b[0]:
        return None
    return (b[1] / a[1] - 1) * 100


def _why(v: P.Valued, perf: BondPerf, tranche: Optional[fred.Series], today: dt.date) -> tuple:
    """(why it went wrong, what to do next time, True when the company's own credit drove it), from how its yield to
    worst moved against its rating tranche's yield."""
    p = v.p
    y0 = _yield_at(p, p.purchase_price, p.purchase_date) if p.purchase_date and p.purchase_price else None
    y1 = _yield_at(p, v.price, today) if v.price is not None else None
    if y0 is None or y1 is None:
        return ("Its price fell, but the app can't work out its yields (check the coupon, maturity and dates).",
                "Watch the next quarter's numbers before deciding.", False)
    moved = y1 - y0
    t0 = tranche.on_or_before(p.purchase_date) if tranche else None
    t1 = tranche.on_or_before(today) if tranche else None
    if not (t0 and t1):
        if moved > SELECTION_GAP:
            return (f"Its yield to worst rose {moved:+.2f} points since purchase. Without the rating tranche's yields "
                    "(FRED key or rating missing) the app can't split the market's part from the company's.",
                    f"Recheck the thesis on {p.company} in the quarterly report.", False)
        return (f"Its yield to worst moved {moved:+.2f} points since purchase: the price drifted, and the coupons "
                "haven't made up for it yet.", "Watch the next quarter's numbers before deciding.", False)
    tmove = t1[1] - t0[1]
    gap = moved - tmove
    if gap > SELECTION_GAP:
        return (f"Its yield to worst rose {moved:+.2f} points while bonds rated {p.rating or 'like it'} moved "
                f"{tmove:+.2f}: {gap:.2f} points of that is this company, not the market. The market lost "
                "confidence in the credit.",
                f"Recheck what the pitch missed on {p.company} (the quarterly report shows which reason broke), and "
                f"weigh that risk harder in the next {p.industry or 'industry'} pitch.", True)
    if tmove > MARKET_MOVE:
        if gap < -MARKET_MOVE:
            return (f"Its yield to worst rose {moved:+.2f} points, less than bonds rated {p.rating or 'like it'} "
                    f"({tmove:+.2f}): the whole market sold off (rates and spreads) and this bond held up better than "
                    "its peers. The shortfall is the market, not the pick.",
                    "Timing, not selection: a shorter bond or a higher rating would have lost less in a sell-off.",
                    False)
        return (f"Its yield to worst rose {moved:+.2f} points, about the same as bonds rated {p.rating or 'like it'} "
                f"({tmove:+.2f}): mostly the market (rates and spreads), not the pick.",
                "Timing, not selection: a shorter bond or a higher rating would have lost less in a sell-off.", False)
    if p.purchase_price > 100.5:
        return (f"Its yield moved little ({moved:+.2f} points), but it was bought above par at "
                f"{p.purchase_price:.2f} and the premium wears away as it nears its call or maturity.",
                "Count the premium's pull back toward par (or the call price) in the expected return when buying "
                "above 100.", False)
    return (f"Its yield moved {moved:+.2f} points against {tmove:+.2f} for bonds rated {p.rating or 'like it'}: "
            "a small move of its own, with the market flat.", "Watch the next quarter's numbers before deciding.",
            False)


def gone_wrong(valued: list, perfs: list, tranche_yields: dict, tranche_returns: Optional[dict] = None,
               today: Optional[dt.date] = None) -> list:
    """The bonds that have gone wrong, the most pressing first (the most dollars lost or short of plan):
    losing money since purchase, or earning clearly less than the purchase yield promised over the same time
    (or than bonds rated like it). Each says why, from the yields, and what to do next time."""
    today = today or dt.date.today()
    tranche_returns = tranche_returns or {}
    out = []
    for v, b in zip(valued, perfs):
        if b.total_return is None:
            continue
        p = v.p
        key = _tranche_key(p.rating)
        exp = expected_return(p, b.years)
        peers = peer_return(p, tranche_returns.get(key) if key else None, today)
        short = None if exp is None else exp - b.total_return
        behind = None if peers is None else peers - b.total_return
        if b.total_return < 0:
            kind, level = "Losing money", "act"
        elif (short is not None and short > SHORT_OF_PLAN) or (behind is not None and behind > BEHIND_PEERS):
            kind, level = "Earning less than expected", "watch"
        else:
            continue
        why, lesson, company = _why(v, b, tranche_yields.get(key) if key else None, today)
        if company:
            level = "act"                    # the market lost confidence in this credit: look at it now
        if behind is not None and behind > BEHIND_PEERS:
            why += f" Bonds rated {p.rating} returned {peers:+.1f}% over the same time."
        dollars = b.cost * short / 100 if b.cost and short is not None else None
        made = b.cost * b.total_return / 100 if b.cost else None
        out.append(GoneWrong(p.label, p.company, p.industry or "Not given", kind, level, b.total_return, exp, peers,
                             dollars, made, why, lesson))
    return sorted(out, key=lambda g: (g.kind != "Losing money", {"act": 0, "watch": 1}[g.level],
                                      g.made if g.kind == "Losing money" and g.made is not None else 0,
                                      -(g.dollars or 0)))


def lessons(recs: list) -> list:
    """The "next time" lines of the look backs, without repeats."""
    return list(dict.fromkeys(r.lesson for r in recs if r.lesson))
