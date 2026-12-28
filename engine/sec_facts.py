"""A company's reported numbers from SEC EDGAR's XBRL feed (free, every US-listed company, no key):
https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json

    load(cik, fetch=True) -> Facts           the saved copy, refreshed from SEC when asked (once a day at most)
    Facts.annual(tags, year_end)             a fiscal year's value (duration ~1 year), the newest filing's figure
    Facts.instant(tags, day)                 a balance on a day
    Facts.ltm(tags, ...)                     the last twelve months: fiscal year + this year's quarters - last year's

Each value comes back with where it was found (the tag, the form, the period and the day it was filed), so the app
can show its source. The 10-K's own tagged numbers are used: nothing is read by AI.
"""
from __future__ import annotations

import datetime as dt
import json
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import cache_files, keys

URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
def agent() -> dict:
    """SEC asks automated tools for a name and email: the SEC_USER_AGENT setting (engine.keys.agent)."""
    return keys.agent("https://www.sec.gov/")
CACHE = Path(__file__).resolve().parent.parent / "data" / "sec_facts"
FORMS = ("10-K", "10-K/A", "10-KT", "10-Q", "10-Q/A", "20-F", "40-F")


@dataclass
class Value:
    value: float
    tag: str
    form: str
    start: str
    end: str
    filed: str
    accn: str

    def source(self) -> str:
        period = f"{self.start} to {self.end}" if self.start else f"at {self.end}"
        return f"{self.form} filed {self.filed}, {self.tag} ({period})"


def fiscal_end(day: str) -> str:
    """A 52-week year that ends in the first days of January is the year before's (Darling's year to 3 January 2026 is
    its fiscal 2025; its years to 1 January and 31 December 2022 were both "2022")."""
    d = dt.date.fromisoformat(day[:10])
    return dt.date(d.year - 1, 12, 31).isoformat() if d.month == 1 and d.day <= 7 else day


def _days(a: str, b: str) -> int:
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


class Facts:
    def __init__(self, raw: dict, fetched: str = ""):
        self.name = raw.get("entityName", "")
        self.cik = raw.get("cik")
        self.fetched = fetched
        self._f = {}
        for ns in ("us-gaap", "ifrs-full", "dei"):
            for tag, v in (raw.get("facts", {}).get(ns) or {}).items():
                for unit, xs in (v.get("units") or {}).items():
                    if unit in ("USD", "shares", "USD/shares"):
                        self._f.setdefault(tag, []).extend(x for x in xs if x.get("form") in FORMS)
        self._drop_part_revenues()

    def _drop_part_revenues(self) -> None:
        """Some companies tag one PART of their sales as "Revenues" and the total as revenue from contracts (Verra
        Mobility: $133mm against $979mm). The total can't be far below its contract part, so those are left out
        (a small gap is normal: hedging losses come off an oil company's total). Only figures from the same filing are
        compared: a year restated after a spin-off is rightly far below what the older filing showed (XPO's 2021)."""
        contract = {}
        for tag in ("RevenueFromContractWithCustomerExcludingAssessedTax",
                    "RevenueFromContractWithCustomerIncludingAssessedTax"):
            for x in self._f.get(tag, []):
                k = (x.get("accn"), x.get("start"), x["end"])
                contract[k] = max(contract.get(k, 0.0), float(x["val"]))
        if contract and "Revenues" in self._f:
            self._f["Revenues"] = [x for x in self._f["Revenues"] if float(x["val"]) >=
                                   0.6 * contract.get((x.get("accn"), x.get("start"), x["end"]),
                                                      float("-inf"))]

    def has(self, tag: str) -> bool:
        return bool(self._f.get(tag))

    def _pick(self, xs: list) -> Optional[dict]:
        """The newest filing's figure (restated years take the latest number)."""
        return max(xs, key=lambda x: (x.get("filed", ""), x.get("form", "") != "10-K/A")) if xs else None

    def _val(self, tag: str, x: dict, sign: float = 1.0) -> Value:
        return Value(sign * float(x["val"]), tag, x.get("form", ""), x.get("start", ""), x["end"], x.get("filed", ""),
                     x.get("accn", ""))

    def duration(self, tags, start: str, end: str, slack: int = 10) -> Optional[Value]:
        """A flow (income, cash flow) for the period start..end, from the first tag that has it."""
        for tag in ([tags] if isinstance(tags, str) else tags):
            xs = [x for x in self._f.get(tag, []) if x.get("start") and abs(_days(x["end"], end)) <= slack
                  and abs(_days(x["start"], start)) <= slack]
            if xs:
                return self._val(tag, self._pick(xs))
        return None

    def annual(self, tags, year_end: str) -> Optional[Value]:
        for tag in ([tags] if isinstance(tags, str) else tags):
            xs = [x for x in self._f.get(tag, []) if x.get("start") and abs(_days(x["end"], year_end)) <= 10
                  and 350 <= _days(x["start"], x["end"]) <= 380]
            if xs:
                return self._val(tag, self._pick(xs))
        return None

    def instant(self, tags, day: str) -> Optional[Value]:
        for tag in ([tags] if isinstance(tags, str) else tags):
            xs = [x for x in self._f.get(tag, []) if not x.get("start") and abs(_days(x["end"], day)) <= 10]
            if xs:
                return self._val(tag, self._pick(xs))
        return None

    def year_ends(self, n: int = 5) -> list:
        """The last n fiscal year-end dates, oldest first, from the 10-Ks' revenue or net income periods."""
        ends = set()
        for tag in ("NetIncomeLoss", "ProfitLoss", "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                    "Assets"):
            for x in self._f.get(tag, []):
                if x.get("form", "").startswith(("10-K", "20-F", "40-F")) and x.get("fp") == "FY":
                    if not x.get("start") or 350 <= _days(x["start"], x["end"]) <= 380:
                        ends.add(x["end"])
        out = []
        for e in sorted(ends, reverse=True):                  # one end per fiscal year (52/53-week years vary)
            if all(abs(_days(e, o)) > 300 for o in out):
                out.append(e)
        return sorted(out[:n])

    def latest_quarter(self, fy_end: str) -> Optional[tuple]:
        """(quarter end, its year-to-date start) of the newest 10-Q after the fiscal year end, if any."""
        best = None
        for tag in ("NetIncomeLoss", "ProfitLoss", "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"):
            for x in self._f.get(tag, []):
                if x.get("form", "").startswith("10-Q") and x.get("start") and x["end"] > fy_end \
                        and abs(_days(fy_end, x["start"]) - 1) <= 10:
                    if best is None or x["end"] > best[0]:
                        best = (x["end"], x["start"])
        return best

    def ltm(self, tags, fy_start: str, fy_end: str, quarter: Optional[tuple], one_off: bool = False) -> Optional[Value]:
        """Fiscal year + year to date - the same months a year earlier. With no newer 10-Q, the fiscal year."""
        fy = self.annual(tags, fy_end)
        if quarter is None or fy is None:
            return fy
        q_end, q_start = quarter
        tags = [fy.tag] + [t for t in ([tags] if isinstance(tags, str) else tags) if t != fy.tag]
        now = self.duration(tags, q_start, q_end)          # a 10-Q may use another of the tags than the 10-K
        prior_start = (dt.date.fromisoformat(q_start) - dt.timedelta(days=364)).isoformat()
        prior_end = (dt.date.fromisoformat(q_end) - dt.timedelta(days=364)).isoformat()
        before = self.duration([now.tag] + tags if now else tags, prior_start, prior_end, slack=12)
        if one_off and now is None and before is None:       # this year's 10-Qs don't show it, nor last year's: all
            return fy                                        # of it fell in last year's fourth quarter
        if one_off and (now is None or before is None):
            return Value(fy.value + (now.value if now else -before.value), fy.tag, fy.form + " + 10-Q", fy.start, q_end,
                         fy.filed, fy.accn) if now or fy.value >= before.value else None
        if now is None or before is None:
            return None
        return Value(fy.value + now.value - before.value, fy.tag, f"{fy.form} + {now.form}", prior_end, q_end,
                     now.filed, now.accn)


def _cache_file(cik: int, cache: Path) -> Path:
    return cache / f"{int(cik):010d}.json"


KEEP = None        # set by model_build: the tags worth saving (the full feed is several MB a company)


def _trim(raw: dict, keep) -> dict:
    if not keep:
        return raw
    facts = {ns: {t: v for t, v in tags.items() if t in keep} for ns, tags in raw.get("facts", {}).items()}
    return {"cik": raw.get("cik"), "entityName": raw.get("entityName"), "facts": facts}


def _add_older(raw: dict, cik: int, timeout: float) -> None:
    """The figures the same company filed under its older number (engine/predecessor.py) join its own, for the years before."""
    since = (dt.date.today() - dt.timedelta(days=366 * 6)).isoformat()
    filed = [x.get("filed", "") for tag in ("Assets", "NetIncomeLoss", "ProfitLoss") for xs in
             ((raw.get("facts", {}).get("us-gaap") or {}).get(tag) or {}).get("units", {}).values() for x in xs]
    if not filed or min(filed) <= since:
        return
    from . import predecessor, sec_filings
    for b in predecessor.before(cik, sec_filings.reader(sec_filings.CACHE), since):
        try:
            req = urllib.request.Request(URL.format(cik=b.cik), headers=agent())
            with urllib.request.urlopen(req, timeout=timeout) as r:
                old = json.loads(r.read().decode("utf-8"))
        except Exception:                                      # noqa: BLE001  (the company's own figures still work)
            continue
        for ns, tags in old.get("facts", {}).items():
            for tag, v in tags.items():
                mine = raw["facts"].setdefault(ns, {}).setdefault(tag, {**v, "units": {}})
                for unit, xs in (v.get("units") or {}).items():
                    mine["units"][unit] = xs + mine["units"].get(unit, [])
        time.sleep(0.15)


def load(cik, fetch: bool = True, cache: Path = CACHE, timeout: float = 30.0, keep=None) -> tuple:
    """(Facts or None, message). The saved copy is used when it is from today or SEC can't be reached."""
    if not cik:
        return None, "The company was not found on SEC EDGAR (only US-listed companies file there)."
    path = _cache_file(int(cik), cache)
    saved = cache_files.read(path)
    today = dt.date.today().isoformat()
    want = sorted(keep) if keep else None                    # a saved copy trimmed to other tags is fetched again
    stale = saved is None or saved.get("fetched", "") < today or saved.get("keep") != want
    if fetch and stale:
        try:
            req = urllib.request.Request(URL.format(cik=int(cik)), headers=agent())
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = json.loads(r.read().decode("utf-8"))
            _add_older(raw, int(cik), timeout)
            saved = {"fetched": today, "raw": _trim(raw, keep), "keep": want}
            try:
                cache_files.write(path, json.dumps(saved))
            except OSError:
                pass
            time.sleep(0.15)                                   # SEC asks for no more than 10 requests a second
        except Exception as e:                                 # noqa: BLE001
            if saved is None:
                return None, f"SEC EDGAR could not be reached ({e})."
    if saved is None:
        return None, "Not saved yet: press the button to get the numbers from SEC EDGAR."
    return Facts(saved["raw"], saved.get("fetched", "")), ""


# --------------------------------------------------------------------------------------------- finding the company
TICKERS = "https://www.sec.gov/files/company_tickers.json"
TICKER_CACHE = Path(__file__).resolve().parent.parent / "data" / "company_tickers.json"


def _norm(s: str) -> str:
    s = "".join(ch for ch in s.lower() if ch.isalnum() or ch == " ")
    words = [w for w in s.split() if w not in ("inc", "corp", "corporation", "co", "company", "ltd", "plc", "llc",
                                                  "the", "holdings", "group", "lp", "sa", "nv")]
    return " ".join(words)


def companies(fetch: bool = True, cache: Path = TICKER_CACHE, timeout: float = 20.0) -> list:
    """[(ticker, name, cik)] of every company SEC lists, saved for a week."""
    saved = cache_files.read(cache)
    week_old = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    if fetch and (saved is None or saved.get("fetched", "") < week_old):
        try:
            req = urllib.request.Request(TICKERS, headers=agent())
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = json.loads(r.read().decode("utf-8"))
            saved = {"fetched": dt.date.today().isoformat(),
                     "rows": [(t["ticker"], t["title"], int(t["cik_str"])) for t in raw.values()]}
            try:
                cache_files.write(cache, json.dumps(saved))
            except OSError:
                pass
        except Exception:                                    # noqa: BLE001
            pass
    return [tuple(r) for r in saved["rows"]] if saved else []


def match(ticker: str, company: str, rows: list) -> Optional[tuple]:
    """The one company a holding is, or None when that isn't certain: its exact ticker, else its exact name, else the
    only company whose name starts with those words. For places where nobody picks from a list: a ticker SEC doesn't
    have must not turn into some other company whose name merely contains it."""
    t, key = (ticker or "").strip().upper().replace(".", "-"), _norm(company or "")
    for hit in ([r for r in rows if t and r[0].upper().replace(".", "-") == t],
                [r for r in rows if key and _norm(r[1]) == key],
                [r for r in rows if key and _norm(r[1]).startswith(key + " ")]):
        if len({r[2] for r in hit}) == 1:
            return hit[0]
    return None


def find(text: str, rows: list) -> list:
    """Companies matching a ticker or a name: an exact ticker first, then exact names, then names that start
    with or contain the words typed. Up to 8."""
    t = text.strip()
    if not t:
        return []
    exact = [r for r in rows if r[0].upper() == t.upper()]
    key = _norm(t)
    same = [r for r in rows if _norm(r[1]) == key and r not in exact]
    start = [r for r in rows if _norm(r[1]).startswith(key) and r not in exact + same] if key else []
    inside = [r for r in rows if key and f" {key}" in f" {_norm(r[1])}" and r not in exact + same + start]
    out, seen = [], set()
    for r in exact + same + start + inside:                 # one line per company (share classes share a CIK)
        if r[2] not in seen:
            seen.add(r[2])
            out.append(r)
    return out[:8]
