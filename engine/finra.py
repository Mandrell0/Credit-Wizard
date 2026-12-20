"""Milestone 19 part D: recent bond trades (TRACE) from FINRA's free Query API, switched on only when the
FINRA_CLIENT_ID and FINRA_CLIENT_SECRET settings are set (in .env or Streamlit secrets). The user makes the free
FINRA developer account; the app never makes one. Which TRACE dataset a free key can read must be checked with a
real key, so the dataset is a setting too (FINRA_DATASET); the reply is read field by field, whatever its names, into
the same price points as a price file. Without the keys, the price file and typed prices are the route.

How to get the keys: make a free account at https://developer.finra.org, create a "Public" API credential, and put
its client ID and secret in FINRA_CLIENT_ID and FINRA_CLIENT_SECRET."""
from __future__ import annotations

import base64
import json
import urllib.parse
import urllib.request
from typing import Optional

from . import keys
from .bond_math import PricePoint, _day

TOKEN_URL = "https://ews.fip.finra.org/fip/rest/ews/oauth2/access_token?grant_type=client_credentials"
DATA_URL = "https://api.finra.org/data/group/fixedIncomeMarket/name/{dataset}"
DATASET = "corporateAndAgencySecuritiesTradeHistory"         # to confirm with a real key (FINRA_DATASET overrides)


def is_on() -> bool:
    return bool(keys.secret("FINRA_CLIENT_ID") and keys.secret("FINRA_CLIENT_SECRET"))


def _field(rec: dict, *words) -> Optional[str]:
    for k, v in rec.items():
        if any(w in k.lower() for w in words):
            return v
    return None


def read_reply(raw, cusip: str = "") -> list:
    """[PricePoint] from FINRA's reply (a JSON list of trades), oldest first."""
    rows = raw if isinstance(raw, list) else (raw or {}).get("data") or []
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        cu = str(_field(r, "cusip") or "").upper()
        if cusip and cu and cu[:8] != cusip.upper()[:8]:
            continue
        try:
            price = float(_field(r, "price", "rptdpr") or "")
        except ValueError:
            continue
        day = _day(str(_field(r, "tradedate", "trd_exctn", "executiondate", "date") or ""))
        if day is None or not 20 <= price <= 200:
            continue
        size = _field(r, "quantity", "volume", "entrd_vol", "size")
        try:
            size = float(size) if size not in (None, "") else None
        except ValueError:
            size = None
        out.append(PricePoint(day, price, cu, size, "FINRA TRACE"))
    return sorted(out, key=lambda p: p.day)


def trades(cusip: str, since: str, timeout: float = 20.0) -> tuple:
    """([PricePoint], message): the bond's trades since `since` (ISO date). Only the CUSIP goes to FINRA."""
    if not is_on():
        return [], "FINRA keys are not set (FINRA_CLIENT_ID and FINRA_CLIENT_SECRET)."
    if not cusip:
        return [], "The bond's CUSIP is needed to look up its trades."
    try:
        who = base64.b64encode(f"{keys.secret('FINRA_CLIENT_ID')}:{keys.secret('FINRA_CLIENT_SECRET')}".encode())
        req = urllib.request.Request(TOKEN_URL, method="POST", headers={"Authorization": b"Basic " + who})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            token = json.loads(r.read().decode("utf-8"))["access_token"]
        body = json.dumps({"limit": 500, "compareFilters": [
            {"compareType": "EQUAL", "fieldName": "cusip", "fieldValue": cusip},
            {"compareType": "GREATER", "fieldName": "tradeDate", "fieldValue": since}]}).encode("utf-8")
        dataset = keys.secret("FINRA_DATASET") or DATASET
        req = urllib.request.Request(DATA_URL.format(dataset=urllib.parse.quote(dataset)), data=body, method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                                              "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            got = read_reply(json.loads(r.read().decode("utf-8") or "[]"), cusip)
    except Exception as e:                                     # noqa: BLE001
        return [], f"FINRA could not be read ({type(e).__name__}: {e})."
    return got, "" if got else "FINRA returned no trades for this CUSIP since " + since + "."
