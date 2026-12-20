"""Alpha Vantage's earnings calendar: the date each company is expected to report its next results.

    expected_dates(today, fetch)  -> ({TICKER: [(report date, fiscal period end)]}, message)
    expected_for(calendar, ticker, period_end) -> date or None   the date for that quarter

One request brings the whole US market for the next three months (function EARNINGS_CALENDAR, horizon 3month), so the
app asks once a day at most, whatever the number of holdings, and saves the answer. It uses the free key in
ALPHAVANTAGE_API_KEY, shared with the rest of the app's 25 requests a day (engine.market counts them).

Alpha Vantage's date is an expectation: when the company has announced its date, Alpha Vantage usually shows it, but
it does not say which dates are confirmed. The schedule therefore ranks it below a date the company confirmed (typed
in the sheet, or announced on SEC) and labels it "Alpha Vantage's expected date".
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from . import keys

URL = "https://www.alphavantage.co/query?function=EARNINGS_CALENDAR&horizon=3month&apikey={k}"
CACHE = Path(__file__).resolve().parent.parent / "data" / "earnings_calendar.json"
MATCH_DAYS = 12            # Alpha Vantage's fiscal period end may be the month end of a 52/53-week quarter


def _parse(raw: str) -> dict:
    out = {}
    rows = csv.DictReader(io.StringIO(raw))
    if not rows.fieldnames or "reportDate" not in rows.fieldnames:
        raise ValueError(raw.strip()[:200] or "empty answer")
    for r in rows:
        sym = (r.get("symbol") or "").strip().upper()
        rep = (r.get("reportDate") or "").strip()
        if not sym or not rep:
            continue
        out.setdefault(sym, []).append([rep, (r.get("fiscalDateEnding") or "").strip()])
    return out


def expected_dates(today: Optional[dt.date] = None, fetch: bool = True, cache: Path = CACHE,
                   download: Optional[Callable[[str], str]] = None, usage: Optional[Path] = None) -> tuple:
    """({TICKER: [[report date, fiscal period end], ...]}, message). The saved calendar is used when it was read
    today (or when Alpha Vantage can't be asked); otherwise one request refreshes it."""
    from . import market
    today = today or dt.date.today()
    usage = usage or market.USAGE
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    rows = saved.get("rows") or {}
    if saved.get("fetched") == today.isoformat() or not fetch:
        return rows, "" if rows else "Not saved yet."
    key = keys.secret(keys.ALPHA_VANTAGE)
    if not key:
        return rows, "Add a free Alpha Vantage key (ALPHAVANTAGE_API_KEY) for expected earnings dates."
    if market.uses_left(usage) <= 0:
        return rows, "Alpha Vantage's 25 free requests for today are used up, so its earnings calendar was not read."
    try:
        if download is not None:
            raw = download(URL.format(k=key))
        else:
            req = urllib.request.Request(URL.format(k=key), headers=keys.agent(URL))
            raw = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace")
        market._count_use(usage)
        rows = _parse(raw)
    except Exception as e:                                   # noqa: BLE001
        return rows, f"Alpha Vantage's earnings calendar could not be read ({type(e).__name__})."
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"fetched": today.isoformat(), "rows": rows}), encoding="utf-8")
    except OSError:
        pass
    return rows, ""


def expected_for(rows: dict, ticker: str, period_end: Optional[dt.date]) -> Optional[dt.date]:
    """Alpha Vantage's expected report date for the quarter ending `period_end`: its row whose fiscal period end is
    within MATCH_DAYS of it (or, when Alpha Vantage gives none, the first report date after the quarter ends)."""
    if not ticker or period_end is None:
        return None
    best = None
    for rep, fpe in rows.get(ticker.strip().upper().replace(".", "-"), []) or rows.get(ticker.strip().upper(), []):
        try:
            rd = dt.date.fromisoformat(rep)
        except ValueError:
            continue
        if rd <= period_end:
            continue
        if fpe:
            try:
                if abs((dt.date.fromisoformat(fpe) - period_end).days) > MATCH_DAYS:
                    continue
            except ValueError:
                pass
        if best is None or rd < best:
            best = rd
    return best
