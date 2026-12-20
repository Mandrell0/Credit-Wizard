"""The company's market value of equity today: the share price from Alpha Vantage (free key,
ALPHAVANTAGE_API_KEY) times the shares outstanding from the company's latest SEC filing cover page (no key).

Used for the equity cushion under the debt (loan-to-value) and as a check on the share price typed into the model
(the original Z-score's market-value piece). Public companies only. Saved in data/market_cache.json per ticker and
day (the free key allows 25 requests a day). Only the ticker and the SEC company number are sent.
"""
from __future__ import annotations

import datetime as dt
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import keys

CACHE = Path(__file__).resolve().parent.parent / "data" / "market_cache.json"
QUOTE = "https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol={t}&apikey={k}"
FACTS = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/dei/EntityCommonStockSharesOutstanding.json"
TICKERS = "https://www.sec.gov/files/company_tickers.json"
USAGE = Path(__file__).resolve().parent.parent / "data" / "alpha_vantage_usage.json"
DAILY_LIMIT = 25                 # Alpha Vantage's free key: requests a day, shared by everyone using the app


def _today_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).date().isoformat()


def uses_left(usage: Path = USAGE) -> int:
    """Requests left today on the shared key, as counted by this app (the free key resets daily)."""
    try:
        u = json.loads(usage.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DAILY_LIMIT
    return max(0, DAILY_LIMIT - u.get("used", 0)) if u.get("date") == _today_utc() else DAILY_LIMIT


def _count_use(usage: Path, all_gone: bool = False) -> None:
    used = DAILY_LIMIT if all_gone else DAILY_LIMIT - uses_left(usage) + 1
    try:
        usage.parent.mkdir(parents=True, exist_ok=True)
        usage.write_text(json.dumps({"date": _today_utc(), "used": used}), encoding="utf-8")
    except OSError:
        pass


@dataclass
class MarketValue:
    ticker: str
    price: float
    price_date: str
    shares: float              # shares outstanding
    shares_date: str           # the date on the filing's cover page
    shares_form: str           # 10-K / 10-Q
    fetched: str = ""          # the day the app asked Alpha Vantage

    @property
    def value_mm(self) -> float:
        return self.price * self.shares / 1e6

    def source(self) -> str:
        return (f"Share price: Alpha Vantage, {self.ticker} close {self.price_date}. Shares: the company's "
                f"{self.shares_form} cover page, as of {self.shares_date} (SEC EDGAR).")


def _get(url: str, timeout: float):
    req = urllib.request.Request(url, headers=keys.agent(url))       # the email goes to SEC only
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def _ticker(cik: str, timeout: float) -> Optional[str]:
    n = int(cik)
    for t in _get(TICKERS, timeout).values():
        if int(t["cik_str"]) == n:
            return t["ticker"]
    return None


def _shares(cik: str, timeout: float) -> tuple:
    units = _get(FACTS.format(cik=str(cik).zfill(10)), timeout)["units"]
    rows = [r for u in units.values() for r in u if r.get("form") in ("10-K", "10-Q", "10-K/A", "10-Q/A")]
    r = max(rows, key=lambda r: (r["end"], r.get("filed", "")))
    return float(r["val"]), r["end"], r["form"]


class LimitReached(RuntimeError):
    pass


def _quote(ticker: str, key: str, timeout: float) -> tuple:
    got = _get(QUOTE.format(t=ticker, k=key), timeout)
    q = got.get("Global Quote") or {}
    if not q.get("05. price"):
        if "Information" in got or "Note" in got:            # Alpha Vantage's daily-limit message
            raise LimitReached("the daily limit is used up")
        raise RuntimeError("no quote for this ticker")
    return float(q["05. price"]), q["07. latest trading day"]


def load(cik: Optional[str], today: Optional[dt.date] = None, cache: Path = CACHE, fetch: Optional[bool] = None,
         timeout: float = 15.0, usage: Path = USAGE) -> tuple:
    """(MarketValue or None, message). fetch=True asks Alpha Vantage (one of the day's requests), otherwise the
    saved price is used: the app fetches only when the user presses the button."""
    if not cik:
        return None, "The company was not found on SEC EDGAR (private companies have no share price)."
    today = today or dt.date.today()
    fetch = bool(fetch)
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    hit = saved.get(str(int(cik)))
    key = keys.secret(keys.ALPHA_VANTAGE)
    if fetch and key and uses_left(usage) > 0:
        try:
            ticker = (hit or {}).get("ticker") or _ticker(cik, timeout)
            if not ticker:
                return None, "The company has no stock ticker on SEC EDGAR (it may not be listed)."
            try:
                price, day = _quote(ticker, key, timeout)
                _count_use(usage)
            except LimitReached:
                _count_use(usage, all_gone=True)
                raise
            shares, sdate, form = _shares(cik, timeout)
            hit = {"ticker": ticker, "price": price, "price_date": day, "shares": shares, "shares_date": sdate,
                   "shares_form": form, "fetched": today.isoformat()}
            saved[str(int(cik))] = hit
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(saved, indent=1), encoding="utf-8")
            except OSError:
                pass
            return MarketValue(**hit), ""
        except Exception:
            pass
    if hit is None:
        return None, ("Add a free Alpha Vantage key (ALPHAVANTAGE_API_KEY) to the secrets to see the market value."
                      if not key else "No share price saved yet for this company: press the button to get it."
                      if not fetch else "The share price could not be fetched (the daily limit may be used up).")
    note = "" if not fetch else f"The share price could not be refreshed: the copy from {hit['price_date']} is shown."
    return MarketValue(**hit), note


def loan_to_value(debt_mm: float, mv: MarketValue) -> float:
    """Debt ÷ (debt + market value of equity): how much of the company's market value the debt takes up."""
    return debt_mm / (debt_mm + mv.value_mm) if debt_mm + mv.value_mm > 0 else float("nan")


# ------------------------------------------------------------------ analysts' estimates (same key, same daily count)

ESTIMATES = "https://www.alphavantage.co/query?function=EARNINGS_ESTIMATES&symbol={t}&apikey={k}"
ESTIMATES_CACHE = Path(__file__).resolve().parent.parent / "data" / "estimates_cache.json"


@dataclass
class Forecast:
    year: int                  # the fiscal year (the year its period ends)
    revenue_mm: Optional[float]
    low_mm: Optional[float]
    high_mm: Optional[float]
    analysts: Optional[int]
    eps: Optional[float]


def _f(v) -> Optional[float]:
    try:
        return None if v in (None, "", "None") else float(v)
    except (TypeError, ValueError):
        return None


def parse_estimates(got: dict) -> list:
    out = []
    for e in got.get("estimates") or []:
        if e.get("horizon") != "fiscal year":
            continue
        rev, lo, hi = (_f(e.get(k)) for k in ("revenue_estimate_average", "revenue_estimate_low",
                                                "revenue_estimate_high"))
        n = _f(e.get("revenue_estimate_analyst_count"))
        out.append(Forecast(int(e["date"][:4]), rev / 1e6 if rev else None, lo / 1e6 if lo else None,
                            hi / 1e6 if hi else None, int(n) if n else None, _f(e.get("eps_estimate_average"))))
    return sorted(out, key=lambda f: f.year)


def load_estimates(cik: Optional[str], fetch: bool = False, cache: Optional[Path] = None,
                   usage: Optional[Path] = None, timeout: float = 15.0) -> tuple:
    """([Forecast], ticker, the day fetched, message): the saved copy, or a new one when fetch=True (one of the
    day's requests on the shared key)."""
    cache, usage = cache or ESTIMATES_CACHE, usage or USAGE
    if not cik:
        return [], "", "", "The company was not found on SEC EDGAR (private companies have no analyst coverage)."
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    hit = saved.get(str(int(cik)))
    key = keys.secret(keys.ALPHA_VANTAGE)
    if fetch and key and uses_left(usage) > 0:
        try:
            ticker = (hit or {}).get("ticker") or _ticker(cik, timeout)
            if not ticker:
                return [], "", "", "The company has no stock ticker on SEC EDGAR (it may not be listed)."
            got = _get(ESTIMATES.format(t=ticker, k=key), timeout)
            if "estimates" not in got:
                if "Information" in got or "Note" in got:
                    _count_use(usage, all_gone=True)
                    raise LimitReached("the daily limit is used up")
                raise RuntimeError("no estimates for this ticker")
            _count_use(usage)
            hit = {"ticker": ticker, "fetched": _today_utc(), "raw": got}
            try:                                     # for the net income the EPS implies (SEC, no Alpha Vantage use)
                shares, sdate, form = _shares(cik, timeout)
                hit.update(shares=shares, shares_date=sdate, shares_form=form)
            except Exception:
                pass
            saved[str(int(cik))] = hit
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(saved), encoding="utf-8")
            except OSError:
                pass
        except Exception as e:
            if hit is None:
                return [], "", "", f"The analysts' forecasts could not be fetched ({e})."
    if hit is None:
        return [], "", "", ("Add a free Alpha Vantage key (ALPHAVANTAGE_API_KEY) to the secrets to see analysts' "
                            "forecasts." if not key else "No forecasts saved yet for this company: press the button "
                                                        "to get them.")
    return parse_estimates(hit["raw"]), hit["ticker"], hit["fetched"], ""


def saved_estimates(cik: Optional[str], cache: Optional[Path] = None, market_cache: Optional[Path] = None) -> dict:
    """The saved analysts' reply for a company ({"raw", "ticker", "fetched", "shares", "shares_date", ...}), or
    {}. The shares come from the market value's saved copy when the estimates were saved without them."""
    if not cik:
        return {}
    cache, market_cache = cache or ESTIMATES_CACHE, market_cache or CACHE
    try:
        hit = dict(json.loads(cache.read_text(encoding="utf-8")).get(str(int(cik))) or {})
    except (OSError, ValueError):
        return {}
    if hit and not hit.get("shares"):
        try:
            mv = json.loads(market_cache.read_text(encoding="utf-8")).get(str(int(cik))) or {}
            if mv.get("shares"):
                hit.update(shares=mv["shares"], shares_date=mv.get("shares_date", ""),
                           shares_form=mv.get("shares_form", ""))
        except (OSError, ValueError):
            pass
    return hit
