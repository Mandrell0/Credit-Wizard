"""Milestone 19 part D: recent bond trades (TRACE) from FINRA's Query API, when the user has a free FINRA developer
key. Optional: it switches on only when FINRA_CLIENT_ID and FINRA_CLIENT_SECRET are set (environment, Streamlit
secrets or .env, read by engine.keys). Without them, or on any failure, it returns ([], a plain message) and never
raises, so the app falls back to the price file or a typed price.

How it works:
1. a token from FINRA's FIP sign-in service (OAuth "client credentials": the client ID and secret, sent once);
2. a query of a TRACE dataset filtered to our CUSIP over recent days;
3. the rows are turned into bond_math.PricePoint, the same as a price file.

NOT YET CONFIRMED (no FINRA account exists yet): which TRACE dataset a free "Public" key may read, and its field
names. They are constants below (DATASET, CUSIP_FIELD, DATE_FIELD), and DATASET can also be set without code as
FINRA_DATASET in .env. Check them against the Query API catalog once a key exists. Only the CUSIP and dates are sent;
the key is never shown or logged.
"""
from __future__ import annotations

import base64
import csv
import datetime as dt
import io
import json
import re
import time
import urllib.error
import urllib.request
from typing import Optional

from . import bond_math, keys

CLIENT_ID = "FINRA_CLIENT_ID"
CLIENT_SECRET = "FINRA_CLIENT_SECRET"
DATASET_SETTING = "FINRA_DATASET"

TOKEN_URL = "https://ews.fip.finra.org/fip/rest/ews/oauth2/access_token?grant_type=client_credentials"
QUERY_URL = "https://api.finra.org/data/group/{group}/name/{dataset}"
GROUP = "fixedIncomeMarket"                 # FINRA's fixed income dataset group
DATASET = "corporateBondTrades"             # UNCONFIRMED: the TRACE trade dataset's name; check with a real key
CUSIP_FIELD = "cusip"                       # UNCONFIRMED field names in that dataset
DATE_FIELD = "tradeExecutionDate"
LIMIT = 5000
SOURCE = "FINRA TRACE"

_token: dict = {}                           # {"value": ..., "until": epoch seconds}; kept in memory only


def enabled() -> bool:
    """True when both FINRA settings are present."""
    return bool(keys.secret(CLIENT_ID) and keys.secret(CLIENT_SECRET))


def how_to_get_a_key() -> list:
    """Plain-English steps for the user to make the free FINRA developer key (they must do it themselves)."""
    return [
        "Go to developer.finra.org and choose Sign up (or Log in) to make a free FINRA Developer account with your "
        "own email. FINRA sends a confirmation email.",
        "Once signed in, open the API Console and create a new API credential of type 'Public' (the free kind). "
        "Read and accept FINRA's API terms yourself.",
        "FINRA shows a Client ID and a Client Secret. Copy both; the secret is shown only once.",
        "Add two lines to the .env file in the project folder (or to the Streamlit app's Secrets):\n"
        "FINRA_CLIENT_ID=your client id\nFINRA_CLIENT_SECRET=your client secret",
        "Restart the app. The price section then offers 'Get latest trades from FINRA'. If FINRA says the free key "
        "cannot read trade data, upload a price file instead (Bloomberg, TRACE through WRDS, or a broker sheet).",
        "Never paste the secret into a chat, a slide or a shared file.",
    ]


def _post(url: str, headers: dict, body: Optional[bytes], timeout: float) -> tuple:
    """(HTTP status, response text). The one place that touches the network; tests replace it."""
    req = urllib.request.Request(url, data=body if body is not None else b"", headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace") if e.fp else ""


def _get_token(timeout: float) -> tuple:
    """(token, problem). Reuses a token until a minute before it expires."""
    if _token.get("value") and _token.get("until", 0) > time.time() + 60:
        return _token["value"], None
    basic = base64.b64encode(f"{keys.secret(CLIENT_ID)}:{keys.secret(CLIENT_SECRET)}".encode()).decode()
    status, text = _post(TOKEN_URL, {"Authorization": f"Basic {basic}", **keys.agent(TOKEN_URL)}, None, timeout)
    if status in (400, 401, 403):
        return None, ("FINRA did not accept the key: check FINRA_CLIENT_ID and FINRA_CLIENT_SECRET "
                      "(and that the credential is active in FINRA's API Console)")
    if status != 200:
        return None, f"FINRA's sign-in service answered with an error ({status}); try again later"
    try:
        data = json.loads(text)
        value = data["access_token"]
    except (ValueError, KeyError, TypeError):
        return None, "FINRA's sign-in service gave an answer the app could not read"
    try:
        life = float(data.get("expires_in", 1800))
    except (TypeError, ValueError):
        life = 1800.0
    _token.update(value=value, until=time.time() + life)
    return value, None


def _rows_to_points(rows: list, cusip: str) -> list:
    """JSON rows -> [PricePoint], through the same reader as price files (it finds the date, price, CUSIP and
    size fields by name)."""
    heads = []
    for r in rows:
        for k in r:
            if k not in heads:
                heads.append(k)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(heads)
    for r in rows:
        w.writerow(["" if r.get(h) is None else r.get(h) for h in heads])
    return bond_math.read_price_file(buf.getvalue().encode("utf-8"), SOURCE, cusip)


def fetch_trades(cusip: str, days: int = 30, today: Optional[dt.date] = None, timeout: float = 20) -> tuple:
    """([PricePoint] oldest first, message). On any problem: ([], why, in plain English). Never raises."""
    try:
        if not enabled():
            return [], "FINRA lookup is off: no FINRA key is set (see how_to_get_a_key)"
        cusip = (cusip or "").strip().upper()
        if not re.fullmatch(r"[0-9A-Z]{8,9}", cusip):
            return [], "a CUSIP of 9 letters and numbers is needed for the FINRA lookup"
        token, problem = _get_token(timeout)
        if problem:
            return [], problem
        end = today or dt.date.today()
        start = end - dt.timedelta(days=days)
        dataset = keys.secret(DATASET_SETTING) or DATASET
        body = {"limit": LIMIT,
                "compareFilters": [{"compareType": "EQUAL", "fieldName": CUSIP_FIELD, "fieldValue": cusip}],
                "dateRangeFilters": [{"fieldName": DATE_FIELD, "startDate": start.isoformat(),
                                      "endDate": end.isoformat()}]}
        url = QUERY_URL.format(group=GROUP, dataset=dataset)
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                   "Accept": "application/json", **keys.agent(url)}
        status, text = _post(url, headers, json.dumps(body).encode("utf-8"), timeout)
        if status == 401:
            _token.clear()
            return [], "FINRA's sign-in expired or was refused; try again"
        if status == 403:
            return [], ("the free FINRA key is not allowed to read this trade data (TRACE trade prices may need a "
                        "paid FINRA licence). Upload a price file instead")
        if status == 404:
            return [], (f"FINRA has no dataset named '{dataset}' in group '{GROUP}': the dataset name needs "
                        "checking in FINRA's Query API catalog (set FINRA_DATASET in .env)")
        if status == 400:
            return [], ("FINRA did not accept the query (the CUSIP or date field names may differ for this "
                        "dataset; they need checking in FINRA's catalog)")
        if status == 204 or (status == 200 and not text.strip()):
            return [], f"FINRA has no trades for CUSIP {cusip} in the last {days} days"
        if status != 200:
            return [], f"FINRA answered with an error ({status}); try again later"
        try:
            rows = json.loads(text)
        except ValueError:
            return [], "FINRA's answer could not be read"
        if isinstance(rows, dict):
            rows = rows.get("data") or rows.get("rows") or []
        rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        if not rows:
            return [], f"FINRA has no trades for CUSIP {cusip} in the last {days} days"
        try:
            points = _rows_to_points(rows, cusip)
        except bond_math.PriceFileProblem as e:
            return [], f"FINRA's trades could not be read: {e}"
        return points, f"{len(points)} trades from {SOURCE}, the latest on {points[-1].day}"
    except (urllib.error.URLError, OSError, TimeoutError):
        return [], "FINRA could not be reached (no internet, or the service is down)"
    except Exception as e:                                       # never break the app
        return [], f"the FINRA lookup failed ({type(e).__name__})"


def latest_price(cusip: str, days: int = 30, today: Optional[dt.date] = None) -> dict:
    """The app's one call: {"price", "day", "vwap_5d", "trades", "message"} with price None when nothing came back.
    `price` is the last trade; `vwap_5d` the size-weighted price of the last 5 days, when sizes are given."""
    points, message = fetch_trades(cusip, days, today)
    if not points:
        return {"price": None, "day": None, "vwap_5d": None, "trades": 0, "message": message}
    last, vwap = bond_math.latest(points)
    return {"price": last.price, "day": last.day, "vwap_5d": vwap, "trades": len(points), "message": message}
