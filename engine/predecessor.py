"""The same company under an older SEC registration: a new holding company, or a partnership that became a corporation, files under
a new number (CIK) and often a new ticker, and its older 10-Ks stay under the old one. Summit Midstream Corp (SMC) files since
August 2024; its 10-Ks for 2023 and before are Summit Midstream Partners, LP's (SMLP).

    before(cik, get)              -> [Before]   the older registrations, newest first ([] when there is none, or none is certain)
    old_ticker(ticker, rows, get) -> [row]      the company today for a ticker SEC no longer lists

get(url, path, days) -> bytes or None: reads a page, keeping it under `path` for `days` (None: for good).

An older registration counts only when its last 10-K comes just before the new one's first, it has stopped filing them, and either
the new company's own succession notice (8-K12B) names it or both have the same phone or street address."""
from __future__ import annotations

import datetime as dt
import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import Callable, Optional

SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{name}"
SEARCH = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&company={name}&type=10-K&output=atom&count=20"
FULL_TEXT = "https://efts.sec.gov/LATEST/search-index?q=%22{ticker}%22&forms=10-K"
ANNUAL = ("10-K", "10-KT")
NOTICE = ("8-K12B", "8-K12G3")
YEARS = 6                          # a company whose own list goes back this far needs no older one
MOST = 8                           # companies checked at most
ENDINGS = re.compile(r"[,.]|\b(?:the|inc|incorporated|corp|corporation|co|company|companies|lp|l p|llc|ltd|limited|plc|partners|holdings?|holdco|"
                     r"group|trust|new|de|md|nv|sa)\b", re.I)
ENTITY = re.compile(r"((?:[A-Z][\w&'’.-]*,?\s+){1,6}?(?:Inc\.?|Incorporated|Corp\.?|Corporation|Company|Co\.|L\.?P\.?|LLC|L\.L\.C\.|Ltd\.?|plc|PLC|N\.V\.|"
                    r"Limited|Trust))(?=[\s,.;)(“\"’]|$)")


@dataclass
class Before:
    cik: int
    name: str
    last: str                      # the year end of its last 10-K


def _core(name: str) -> str:
    """The words of a name that say who it is: "Summit Midstream Partners, LP" -> "summit midstream"."""
    return re.sub(r"\s+", " ", ENDINGS.sub(" ", re.sub(r"\bL\.\s?P\.?|\bL\.L\.C\.?|/[A-Z]{2}/?", " ", name or ""))).strip().lower()


def _json(raw) -> dict:
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def _submissions(cik: int, get) -> dict:
    return _json(get(SUBMISSIONS.format(cik=cik), f"{cik}/submissions.json", 1))


def _tens(sub: dict) -> list:
    """The year ends of the 10-Ks, newest first."""
    r = (sub.get("filings") or {}).get("recent") or {}
    return sorted((p for f, p in zip(r.get("form") or [], r.get("reportDate") or []) if f in ANNUAL and p), reverse=True)


def is_young(sub: dict, since: str) -> bool:
    """Its own list of filings starts after `since`, so older ones can only be under another registration."""
    r = (sub.get("filings") or {}).get("recent") or {}
    days = [d for d in r.get("filingDate") or [] if d]
    return bool(days) and not (sub.get("filings") or {}).get("files") and min(days) > since


def _notice_names(cik: int, sub: dict, get) -> list:
    """The companies its succession notice names (it says whose filings the new company carries on)."""
    r = sub["filings"]["recent"]
    for form, acc, main in zip(r["form"], r["accessionNumber"], r["primaryDocument"]):
        if form in NOTICE and main:
            raw = get(ARCHIVE.format(cik=cik, acc=acc.replace("-", ""), name=main), f"{cik}/{acc.replace('-', '')}/{main}", None)
            import html
            text = re.sub(r"\s+", " ", html.unescape(re.sub(rb"<[^>]+>", b" ", raw or b"").decode("utf-8", "ignore")))
            names = list(dict.fromkeys(re.sub(r"^(?:The|By|Of|And|Between|Among)\s+", "", m.group(1)).strip(" ,") for m in ENTITY.finditer(text[:12000])))
            return [n for n in names if _core(n)]
    return []


def _search(name: str, get) -> list:
    """The numbers (CIKs) of the companies SEC has filing 10-Ks under a name that starts with these words."""
    raw = get(SEARCH.format(name=urllib.parse.quote_plus(name)), f"names/{re.sub(r'[^a-z0-9]+', '_', name.lower())[:60]}.xml", 30)
    return list(dict.fromkeys(int(x) for x in re.findall(rb"<cik>(\d+)</cik>", raw or b"")))


def _where(sub: dict) -> tuple:
    a = (sub.get("addresses") or {}).get("business") or {}
    phone = re.sub(r"\D", "", str(sub.get("phone") or ""))[-10:]
    street = re.sub(r"[^a-z0-9]", "", str(a.get("street1") or "").lower())[:12]
    return phone if len(phone) == 10 else "", f"{street}|{str(a.get('zipCode') or '')[:5]}" if len(street) >= 8 and a.get("zipCode") else ""


def _gap(a: str, b: str) -> int:
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def _one(cik: int, sub: dict, get, today: dt.date) -> Optional[Before]:
    tens = _tens(sub)
    first = tens[-1] if tens else today.isoformat()
    core = _core(sub.get("name", ""))
    told = {_core(n): n for n in _notice_names(cik, sub, get)}
    asks = list(dict.fromkeys([" ".join(core.split()[:2])] + [k for k in told if k != core]))
    seen, best = {cik}, None
    for ask in [a for a in asks if len(a) >= 3][:5]:
        for c in _search(ask, get):
            if c in seen or len(seen) > MOST:
                continue
            seen.add(c)
            old = _submissions(c, get)
            theirs = _tens(old)
            if not theirs or not 0 <= _gap(theirs[0], first) <= (400 if tens else 550):
                continue
            named = _core(old.get("name", "")) in told
            same = any(x and x == y for x, y in zip(_where(sub), _where(old)))
            if (named or same) and (best is None or (named, theirs[0]) > best[0]):
                best = (named, theirs[0]), Before(c, old.get("name", ""), theirs[0])
    return best[1] if best else None


def before(cik, get: Callable, since: str = "", today: Optional[dt.date] = None) -> list:
    """The older registrations of a company whose own filings start after `since` (default: six years ago)."""
    today = today or dt.date.today()
    since = since or (today - dt.timedelta(days=366 * YEARS)).isoformat()
    out, at = [], int(cik)
    try:
        for _ in range(2):
            sub = _submissions(at, get)
            hit = _one(at, sub, get, today) if is_young(sub, since) else None
            if hit is None or hit.cik in {int(cik)} | {b.cik for b in out}:
                break
            out.append(hit)
            at = hit.cik
    except (KeyError, TypeError, ValueError, AttributeError):      # a page SEC wrote another way: as if there were none
        pass
    return out


def old_ticker(ticker: str, rows: list, get: Callable) -> list:
    """[(ticker, name, cik)] of the company today for a ticker SEC's list no longer has. Companies start their 10-K's file name
    with their ticker (smlp-20231231.htm), which outlives it."""
    t = ticker.strip().lower()
    if not re.fullmatch(r"[a-z]{2,5}", t):
        return []
    raw = _json(get(FULL_TEXT.format(ticker=t.upper()), f"names/ticker_{t}.json", 30))
    count = {}
    for h in ((raw.get("hits") or {}).get("hits") or []):
        file = str(h.get("_id", "")).partition(":")[2].lower()
        if re.match(rf"{t}[-_]?\d*[-_]", file):
            for c in (h.get("_source") or {}).get("ciks") or []:
                count[int(c)] = count.get(int(c), 0) + 1
    listed = {int(r[2]): r for r in rows}
    now = [listed[c] for c in sorted(count, key=count.get, reverse=True) if c in listed]
    if now:
        return now[:1]
    for c in sorted(count, key=count.get, reverse=True)[:2]:       # its successor: a company of the same name whose older self it is
        core = " ".join(_core(_submissions(c, get).get("name", "")).split()[:2])
        for r in [r for r in rows if core and _core(r[1]).startswith(core)][:4]:
            if any(b.cik == c for b in before(r[2], get)):
                return [r]
    return []
