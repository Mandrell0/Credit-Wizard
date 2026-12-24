"""Two things a company's data file shows that its statements don't: gains and losses on hedges that no cash has moved
for yet, and what it spends to win customers. Both are read from the 10-K's and 10-Q's own tagged data (the same files
engine/debt_stack.py reads), company-wide figures only.

    read(cik, years, fetch, cache) -> Items     $000s, by fiscal year end, plus "LTM"

NRG's 2025 cost of operations holds a $346mm paper loss on power hedges, and its 2023 one a $2,863mm loss: without
taking them out, EBITDA jumps around for no business reason. And NRG adds back $510mm a year of customer-contract costs
as amortization while the cash it spends to win those customers shows up nowhere in a projection."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import debt_stack as DS
from . import sec_statements as ss

LTM = "LTM"
HEDGE = re.compile(r"^Unrealized(GainLoss|GainsLosses|GainsAndLosses)(On|on|From)?Derivatives?"
                   r"(?=.*(Commodit|EconomicHedg|MarkToMarket|Energy))(?!.*(Trading|InterestRate|Currency|Warrant|"
                   r"Reversal|OpenPosition|ComprehensiveIncome))", re.I)
PLAIN_HEDGE = re.compile(r"^UnrealizedGainLossOnDerivatives$")     # any kind: used only when the company has big hedges
AMORT = "CapitalizedContractCostAmortization"
ASSET = ("CapitalizedContractCostNet",)
ASSET_PARTS = ("CapitalizedContractCostNetCurrent", "CapitalizedContractCostNetNoncurrent")


@dataclass
class Items:
    hedge_loss: dict = field(default_factory=dict)       # {fiscal year end or LTM: paper loss (+) or gain (-)}
    hedge_tag: str = ""
    contract_amort: dict = field(default_factory=dict)   # {fiscal year end or LTM: amortization of contract costs}
    contract_spent: dict = field(default_factory=dict)   # {fiscal year end or LTM: cash spent on them}


def plain_facts(x: str) -> dict:
    """{tag: {(start or "", end): dollars}} for the company as a whole (facts with no member)."""
    ctx = {}
    for m in re.finditer(r'<(?:xbrli:)?context id="([^"]+)"\s*>(.*?)</(?:xbrli:)?context>', x, re.S):
        if "dimension=" in m.group(2):
            continue
        d = dict(re.findall(r"<(?:xbrli:)?(startDate|endDate|instant)>\s*([\d-]{10})", m.group(2)))
        ctx[m.group(1)] = (d.get("startDate", ""), d.get("endDate") or d.get("instant", ""))
    out = {}
    for m in re.finditer(r"<[\w-]+:(\w+)\b([^>]*)>\s*(-?[\d.]+)\s*<", x):
        if not re.search(r"^Unrealized|^CapitalizedContractCost", m.group(1)):
            continue
        c = re.search(r'contextRef="([^"]+)"', m.group(2))
        if c and c.group(1) in ctx:
            out.setdefault(m.group(1), {})[ctx[c.group(1)]] = float(m.group(3))
    return out


def _days(span: tuple) -> int:
    return (dt.date.fromisoformat(span[1]) - dt.date.fromisoformat(span[0])).days if span[0] else 0


def _year(vals: dict) -> dict:
    """{year end: value} for spans of about a year."""
    return {k[1]: v for k, v in vals.items() if 350 <= _days(k) <= 380}


def _so_far(vals: dict, year_end: str) -> tuple:
    """(this year's months so far, the same months last year, days) from a 10-Q; None where missing."""
    first = dt.date.fromisoformat(year_end) + dt.timedelta(days=1)
    now = {k: v for k, v in vals.items() if k[0] and abs((dt.date.fromisoformat(k[0]) - first).days) <= 7}
    if not now:
        return None, None, 0
    k = max(now, key=lambda s: s[1])
    old = next((v for p, v in vals.items() if p[0] and abs(_days(p) - _days(k)) <= 7 and
                350 <= (dt.date.fromisoformat(k[1]) - dt.date.fromisoformat(p[1])).days <= 380), None)
    return now[k], old, _days(k) + 1


def _ltm(year: dict, interim: dict, year_end: str, newer: bool):
    """newer: there is a 10-Q since the 10-K. When it leaves the figure out, there is no LTM figure to use."""
    if not newer:
        return year.get(year_end)
    a, b, _ = _so_far(interim, year_end)
    return year[year_end] + a - b if year_end in year and None not in (a, b) else None


def _asset(f: dict, day: str):
    for tag in ASSET:
        if ("", day) in f.get(tag, {}):
            return f[tag][("", day)]
    parts = [f.get(t, {}).get(("", day)) for t in ASSET_PARTS]
    return sum(p for p in parts if p is not None) if any(p is not None for p in parts) else None


def work_out(annual: dict, interim: dict, years: list, any_hedge: bool = False) -> Items:
    """annual, interim: plain_facts of the 10-K and the newest 10-Q ({} when there is none)."""
    out, last = Items(), years[-1]
    tags = [t for t in annual if HEDGE.search(t) or any_hedge and PLAIN_HEDGE.search(t)]
    if tags:
        tag = max(tags, key=lambda t: sum(abs(v) for v in _year(annual[t]).values()))
        by = _year(annual[tag])
        got = {y: -by[y] / 1000.0 for y in years if y in by}
        now = _ltm(by, interim.get(tag, {}), last, bool(interim))
        if last in got:
            out.hedge_loss, out.hedge_tag = got, tag
            if now is not None:
                out.hedge_loss[LTM] = -now / 1000.0
    am = _year(annual.get(AMORT, {}))
    if last in am:
        out.contract_amort = {y: am[y] / 1000.0 for y in years if y in am}
        now = _ltm(am, interim.get(AMORT, {}), last, bool(interim))
        if now is not None:
            out.contract_amort[LTM] = now / 1000.0
        a1 = _asset(annual, last)
        a0 = _asset(annual, years[-2]) if len(years) > 1 else None
        if None not in (a0, a1):
            out.contract_spent[last] = (a1 - a0 + am[last]) / 1000.0
        so_far, _, days = _so_far(interim.get(AMORT, {}), last) if interim else (None, None, 0)
        ends = [k[1] for t in (*ASSET, *ASSET_PARTS) for k in interim.get(t, {}) if k[1] > last]
        a2 = _asset(interim, max(ends)) if ends else None
        if None not in (so_far, a1, a2) and days > 80:       # the months so far, at a yearly pace
            out.contract_spent[LTM] = (a2 - a1 + so_far) / 1000.0 * 365.0 / days
        elif not interim and last in out.contract_spent:
            out.contract_spent[LTM] = out.contract_spent[last]
    return out


def read(cik, years: list, fetch: bool = True, cache: Path = ss.CACHE, any_hedge: bool = False) -> Items:
    """Empty when the data files can't be read."""
    all_ = ss.filings(int(cik), fetch, cache)
    k = next((x for x in all_ if x.form in ("10-K", "10-KT")), None)
    if k is None or not years:
        return Items()
    x, _ = DS.instance(int(cik), k, fetch, cache)
    if not x:
        return Items()
    q = next((f for f in all_ if f.form == "10-Q" and f.period > k.period), None)
    y = DS.instance(int(cik), q, fetch, cache)[0] if q is not None else None
    annual = plain_facts(x)
    if q is not None and not y:                              # a newer 10-Q that can't be read: no LTM
        return work_out(annual, {"": {}}, years, any_hedge)
    return work_out(annual, plain_facts(y) if y else {}, years, any_hedge)
