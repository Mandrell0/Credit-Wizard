"""The company's market value of equity today: the share price from Alpha Vantage (free key,
ALPHAVANTAGE_API_KEY) times the shares outstanding from the company's latest SEC filing cover page (no key).

Used for the equity cushion under the debt (loan-to-value) and as a check on the share price typed into the model
(the original Z-score's market-value piece). Public companies only. Saved in data/market_cache.json per ticker and
day (the free key allows 25 requests a day). Only the ticker and the SEC company number are sent.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import keys

CACHE = Path(__file__).resolve().parent.parent / "data" / "market_cache.json"
UA = "CreditWizard research script admin@example.com"
QUOTE = "https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol={t}&apikey={k}"
FACTS = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/dei/EntityCommonStockSharesOutstanding.json"
TICKERS = "https://www.sec.gov/files/company_tickers.json"


@dataclass
class MarketValue:
    ticker: str
    price: float
    price_date: str
    shares: float              # shares outstanding
    shares_date: str           # the date on the filing's cover page
    shares_form: str           # 10-K / 10-Q

    @property
    def value_mm(self) -> float:
        return self.price * self.shares / 1e6

    def source(self) -> str:
        return (f"Share price: Alpha Vantage, {self.ticker} close {self.price_date}. Shares: the company's "
                f"{self.shares_form} cover page, as of {self.shares_date} (SEC EDGAR).")


def _get(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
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


def _quote(ticker: str, key: str, timeout: float) -> tuple:
    q = _get(QUOTE.format(t=ticker, k=key), timeout).get("Global Quote") or {}
    if not q.get("05. price"):
        raise RuntimeError("no quote (daily limit reached or unknown ticker)")
    return float(q["05. price"]), q["07. latest trading day"]


def load(cik: Optional[str], today: Optional[dt.date] = None, cache: Path = CACHE, fetch: Optional[bool] = None,
         timeout: float = 15.0) -> tuple:
    """(MarketValue or None, message)."""
    if not cik:
        return None, "The company was not found on SEC EDGAR (private companies have no share price)."
    today = today or dt.date.today()
    if fetch is None:
        fetch = not os.environ.get("CREDIT_OFFLINE_RATES")
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    hit = saved.get(str(int(cik)))
    key = keys.secret(keys.ALPHA_VANTAGE)
    if fetch and key and (hit is None or hit.get("fetched", "") < today.isoformat()):
        try:
            ticker = (hit or {}).get("ticker") or _ticker(cik, timeout)
            if not ticker:
                return None, "The company has no stock ticker on SEC EDGAR (it may not be listed)."
            price, day = _quote(ticker, key, timeout)
            shares, sdate, form = _shares(cik, timeout)
            hit = {"ticker": ticker, "price": price, "price_date": day, "shares": shares, "shares_date": sdate,
                   "shares_form": form, "fetched": today.isoformat()}
            saved[str(int(cik))] = hit
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(saved, indent=1), encoding="utf-8")
            except OSError:
                pass
            return MarketValue(**{k: v for k, v in hit.items() if k != "fetched"}), ""
        except Exception:
            pass
    if hit is None:
        return None, ("Add a free Alpha Vantage key (ALPHAVANTAGE_API_KEY) to the secrets to see the market value."
                      if not key else "The share price could not be fetched right now (the free key allows 25 a "
                                      "day).")
    note = "" if hit.get("fetched", "") >= today.isoformat() or not fetch else \
        f"The share price could not be refreshed: the copy from {hit['price_date']} is shown."
    return MarketValue(**{k: v for k, v in hit.items() if k != "fetched"}), note


def loan_to_value(debt_mm: float, mv: MarketValue) -> float:
    """Debt ÷ (debt + market value of equity): how much of the company's market value the debt takes up."""
    return debt_mm / (debt_mm + mv.value_mm) if debt_mm + mv.value_mm > 0 else float("nan")
