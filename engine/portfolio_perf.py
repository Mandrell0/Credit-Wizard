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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import bond_math as bm
from . import fred
from . import keys
from . import portfolio as P

# ICE BofA indexes on FRED (free key: FRED_API_KEY). Total return indexes are the benchmarks; option-adjusted spreads
# and effective yields are by rating tranche. FRED publishes about the last 3 years of ICE BofA data.
BENCHMARKS = {"US High Yield (ICE BofA)": "BAMLHYH0A0HYM2TRIV",
              "US Investment Grade Corporates (ICE BofA)": "BAMLCC0A0CMTRIV",
              "BBB Corporates (ICE BofA)": "BAMLCC0A4BBBTRIV", "BB High Yield (ICE BofA)": "BAMLHYH0A1BBTRIV",
              "B High Yield (ICE BofA)": "BAMLHYH0A2BTRIV", "CCC and Lower (ICE BofA)": "BAMLHYH0A3CMTRIV"}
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
    yearly: Optional[float]            # % a year (when held at least a month)
    years: Optional[float]
    cost: Optional[float] = None       # $ paid (dirty), the weight in the portfolio's return


def bond_return(p: P.Position, price: Optional[float], today: dt.date) -> BondPerf:
    out = BondPerf(p.label, p.company, p.cusip, p.industry or "Not given", p.purchase_price, price, None, None,
                   None, None)
    if price is None or p.purchase_price is None or not p.purchase_price:
        return out
    out.price_change = (price / p.purchase_price - 1) * 100
    if p.purchase_date is None or p.coupon is None or p.maturity is None:
        return out
    try:
        a0 = bm.accrued(p.coupon, p.maturity, bm.settlement(p.purchase_date))
        a1 = bm.accrued(p.coupon, p.maturity, bm.settlement(today))
    except (ValueError, ZeroDivisionError):
        return out
    paid = coupons_between(p, bm.settlement(p.purchase_date), bm.settlement(today))
    cost = p.purchase_price + a0
    out.total_return = ((price + a1 + paid) / cost - 1) * 100
    out.years = max((today - p.purchase_date).days / 365.25, 0.0)
    if out.years >= 1 / 12:
        out.yearly = ((1 + out.total_return / 100) ** (1 / out.years) - 1) * 100
    if p.par:
        out.cost = p.par * cost / 100
    return out


def performance(valued: list, today: Optional[dt.date] = None) -> list:
    today = today or dt.date.today()
    return [bond_return(v.p, v.price if not v.price_source.startswith("purchase") else None, today) for v in valued]


def best_worst(perfs: list) -> tuple:
    ranked = [b for b in perfs if b.total_return is not None] or [b for b in perfs if b.price_change is not None]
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


def sector_prices(etf: str, today: Optional[dt.date] = None, cache: Path = SECTOR_CACHE,
                  fetch: bool = True) -> tuple:
    """({date text: weekly close}, message). Alpha Vantage's free key (ALPHAVANTAGE_API_KEY), shared with the rest of
    the app's 25 requests a day; each fund is saved and refreshed once a week."""
    from . import market
    today = today or dt.date.today()
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    got = saved.get(etf)
    fresh = got and (today - dt.date.fromisoformat(got["fetched"])).days < SECTOR_REFRESH_DAYS
    if fresh or not fetch:
        return (got or {}).get("closes", {}), "" if got else "Not saved yet."
    key = keys.secret(keys.ALPHA_VANTAGE)
    if not key:
        return (got or {}).get("closes", {}), "Add a free Alpha Vantage key (ALPHAVANTAGE_API_KEY) to see the " \
                                              "industry's stock fund."
    if market.uses_left() <= 0:
        return (got or {}).get("closes", {}), "Alpha Vantage's 25 free requests for today are used up."
    try:
        req = urllib.request.Request(WEEKLY.format(t=etf, k=key))
        raw = json.loads(urllib.request.urlopen(req, timeout=15).read())
        market._count_use(market.USAGE)
        weekly = raw.get("Weekly Time Series") or {}
        closes = {d: float(v["4. close"]) for d, v in weekly.items() if d >= (today - dt.timedelta(days=5 * 366))
                  .isoformat()}
        if not closes:
            raise ValueError(raw.get("Note") or raw.get("Information") or "no prices in the answer")
    except Exception as e:                                   # noqa: BLE001
        return (got or {}).get("closes", {}), f"Alpha Vantage could not be read ({type(e).__name__})."
    saved[etf] = {"fetched": today.isoformat(), "closes": closes}
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(saved), encoding="utf-8")
    except OSError:
        pass
    return closes, ""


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
    try:
        return bm.yields(price, p.coupon, p.maturity, bm.parse_calls(p.calls, p.maturity), trade=day).ytw * 100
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
    if y0 is None:
        return None
    moved = v.ytw - y0
    t0 = tranche.on_or_before(p.purchase_date) if tranche else None
    t1 = tranche.on_or_before(today) if tranche else None
    head = f"{p.label} returned {perf.total_return:.1f}% since purchase: its yield to worst rose {moved:+.2f} points"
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
                    today: Optional[dt.date] = None) -> list:
    """Brief, checkable suggestions, the most pressing first. tranche_yields: {tranche: fred.Series} of effective
    yields (TRANCHE_YIELD)."""
    from . import pitch_update as U
    today = today or dt.date.today()
    out = []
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
    for v, b in zip(valued, perfs):
        key = _tranche_key(v.p.rating)
        ser = tranche_yields.get(key) if key else None
        rec = look_back(v, b, ser, today)
        if rec:
            out.append(rec)
        if v.ytw is not None and ser is not None and ser.on_or_before(today):
            ty = ser.on_or_before(today)[1]
            gap = v.ytw - ty
            if gap < RICH:
                out.append(Rec("Relative value", "watch", f"{v.p.label} yields {v.ytw:.2f}%, {abs(gap):.2f} points "
                               f"below bonds rated {v.p.rating} ({ty:.2f}%): the fund is paid less than its peers for "
                               "the same rating. A candidate to sell or swap if the price is high."))
            elif gap > CHEAP:
                out.append(Rec("Relative value", "act", f"{v.p.label} yields {v.ytw:.2f}%, {gap:.2f} points above "
                               f"bonds rated {v.p.rating} ({ty:.2f}%): the market prices it like a weaker credit. "
                               "Recheck the thesis before the next quarter."))
        if v.price is not None and v.p.coupon is not None and v.p.maturity and v.p.calls:
            try:
                y = bm.yields(v.price, v.p.coupon, v.p.maturity, bm.parse_calls(v.p.calls, v.p.maturity), trade=today)
                odds = U.call_odds(v.p.coupon, v.p.maturity, bm.parse_calls(v.p.calls, v.p.maturity), y, today)
            except (ValueError, ZeroDivisionError):
                odds = None
            if odds is not None and odds.level == "High":
                out.append(Rec("Call", "watch", f"{v.p.label} is likely to be called (it trades at {v.price:.2f}): its "
                               "price can't rise much past the call price. Consider taking the gain and reinvesting."))
    best, worst = best_worst(perfs)
    if best is not None and best.total_return is not None and best.total_return > 0:
        out.append(Rec("Look back", "good", f"Best so far: {best.label}, {best.total_return:.1f}% since purchase. "
                       "Note what the pitch got right, to repeat it."))
    order = {"act": 0, "watch": 1, "good": 2}
    return sorted(out, key=lambda r: order.get(r.level, 3))


def lessons(recs: list) -> list:
    """The "next time" lines of the look backs, without repeats."""
    return list(dict.fromkeys(r.lesson for r in recs if r.lesson))
