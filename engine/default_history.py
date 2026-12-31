"""Milestone 7: why companies in your industry defaulted.

Reads the default dataset built outside the app (defaults/*_dataset.csv, one row per default, made by
defaults/scripts/build_dataset.py) and S&P's default rate table (defaults/sp_default_rates.json), and works out
what the Results tab shows:
  - the default rate by S&P letter grade, with the bond's grade marked;
  - the top 5 reasons companies in the bond's industry defaulted (main reason only), with % and count;
  - the 5 most recent defaults in that industry, each with the paragraph on why it defaulted.

The bond's industry comes from the company's SIC code on SEC EDGAR, mapped to about 15 groups. Codes already
looked up are kept in defaults/company_sic.json, so the app only asks EDGAR once per company.
"""
from __future__ import annotations

import csv
import json
import re
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import cache_files, keys

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "defaults"
SIC_CACHE = DATA / "company_sic.json"
START_YEAR = 2010
HIST_RECOVERY_PCT = 40.0   # average recovery on senior unsecured bonds, also used for expected loss at issue
SMALL_SAMPLE = 10           # below this many defaults, the % come with a warning

# Why companies default: the same list the transportation research used (defaults/scripts/build_dataset.py).
REASONS = ["Too much debt / LBO", "Revenue collapse or industry decline", "Commodity price swing",
           "Couldn't refinance (maturity wall)", "Ran out of cash", "Fraud or accounting", "Litigation or regulation",
           "Outside shock (e.g. COVID)", "Aggressive liability-management deal", "Failed acquisition or expansion",
           "High costs vs. competitors (labor, pensions)"]

GRADES = ["AAA", "AA", "A", "BBB", "BB", "B", "CCC/C"]
HORIZONS = [1, 3, 5, 10]    # years shown in the rate table

# SIC code ranges -> industry group. Checked in order: the first range that holds the code wins.
SIC_GROUPS = [
    (1300, 1399, "Oil and gas"), (2900, 2999, "Oil and gas"), (4600, 4699, "Oil and gas"),
    (1000, 1099, "Metals and mining"), (1200, 1299, "Metals and mining"), (1400, 1499, "Metals and mining"),
    (3300, 3399, "Metals and mining"),
    (100, 999, "Food, beverage and agriculture"), (2000, 2199, "Food, beverage and agriculture"),
    (2830, 2836, "Healthcare"), (3840, 3851, "Healthcare"), (8000, 8099, "Healthcare"),
    (2800, 2899, "Chemicals"),
    (2600, 2699, "Paper and packaging"),
    (1500, 1799, "Homebuilding and building materials"), (2400, 2499, "Homebuilding and building materials"),
    (3200, 3299, "Homebuilding and building materials"),
    (2700, 2799, "Media and telecom"), (4800, 4899, "Media and telecom"), (7800, 7899, "Media and telecom"),
    (3570, 3579, "Technology"), (3600, 3699, "Technology"), (7370, 7379, "Technology"),
    (3720, 3729, "Aerospace and defense"), (3760, 3769, "Aerospace and defense"), (3812, 3812, "Aerospace and defense"),
    (3710, 3716, "Autos"),
    (2200, 2399, "Consumer products"), (2500, 2599, "Consumer products"), (3100, 3199, "Consumer products"),
    (3900, 3999, "Consumer products"),
    (3000, 3999, "Industrials and manufacturing"),
    (4000, 4599, "Transportation"), (4700, 4799, "Transportation"), (7510, 7519, "Transportation"),
    (4950, 4959, "Business services"),           # waste collection, hazardous waste (Clean Harbors, Waste Management)
    (4900, 4999, "Utilities and power"),
    (5000, 5199, "Wholesale and distribution"),
    (5200, 5999, "Retail and restaurants"),
    (6000, 6799, "Financial services"),
    (7000, 7099, "Leisure, gaming and hotels"), (7900, 7999, "Leisure, gaming and hotels"),
    (7000, 8999, "Business services"),
]
INDUSTRIES = sorted({g for _, _, g in SIC_GROUPS})

# Finer business type inside an industry, used to find the defaults most like our bond.
SIC_BUSINESS = [
    (4000, 4099, "Railroads"), (4100, 4199, "Ground transport services"), (4200, 4299, "Trucking and logistics"),
    (4400, 4499, "Shipping"), (4500, 4599, "Airlines"), (4700, 4799, "Trucking and logistics"),
    (7510, 7519, "Car rental and leasing"), (4950, 4959, "Waste and environmental services"),
]


def business_of_sic(sic) -> str | None:
    try:
        code = int(sic)
    except (TypeError, ValueError):
        return None
    return next((b for lo, hi, b in SIC_BUSINESS if lo <= code <= hi), None)


def industry_of_sic(sic) -> str | None:
    try:
        code = int(sic)
    except (TypeError, ValueError):
        return None
    return next((g for lo, hi, g in SIC_GROUPS if lo <= code <= hi), None)


# ------------------------------------------------------------------ the company's SIC code

def _norm(name: str) -> str:
    """'XPO, Inc.' -> 'xpo'. Drops punctuation and words like Inc, Corp, Holdings, The."""
    words = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower()).split()
    drop = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "llc", "lp", "plc", "the",
            "holdings", "holding", "group"}
    return " ".join(w for w in words if w not in drop)


def _get_json(url: str):
    req = urllib.request.Request(url, headers=keys.agent(url))   # SEC: the SEC_USER_AGENT setting
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def lookup_sic(company: str, online: bool = True) -> dict | None:
    """{'sic': '4731', 'sic_name': ..., 'edgar_name': ..., 'cik': ...} for the company, or None.
    Uses the saved codes first; asks EDGAR (company list, then the company's filing summary) only if needed."""
    cache = cache_files.read(SIC_CACHE, {})
    key = _norm(company)
    if not key:
        return None
    if key in cache:
        return cache[key]
    first = re.split(r"\s*\+\s*", company.strip())[0]           # "SM ENERGY CO + CIVITAS RESOURCES": the buyer's industry
    if first and first != company.strip():
        return lookup_sic(first, online)
    if not online:
        return None
    try:
        tickers = _get_json("https://www.sec.gov/files/company_tickers.json")
        hit = next((t for t in tickers.values() if _norm(t["title"]) == key), None)
        if not hit:                 # "SM Energy + Civitas", "Cleveland-Cliffs Steel": the one company it can only be
            from . import sec_facts
            got = sec_facts.match("", company, [(t["ticker"], t["title"], int(t["cik_str"])) for t in tickers.values()])
            hit = next((t for t in tickers.values() if got and int(t["cik_str"]) == got[2]), None)
        if not hit:
            return None
        cik = str(hit["cik_str"]).zfill(10)
        sub = _get_json(f"https://data.sec.gov/submissions/CIK{cik}.json")
        found = {"sic": sub.get("sic", ""), "sic_name": sub.get("sicDescription", ""),
                 "edgar_name": sub.get("name", hit["title"]), "cik": cik}
    except Exception:           # no internet, EDGAR busy: the user picks the industry instead
        return None
    cache[key] = found
    try:
        cache_files.write(SIC_CACHE, json.dumps(cache, indent=1, sort_keys=True))
    except OSError:
        pass                    # a read-only server: looked up again next time
    return found


# ------------------------------------------------------------------ the data

@dataclass
class Default:
    company: str
    industry: str
    date: str
    default_type: str
    main_reason: str
    secondary_reasons: str
    paragraph: str
    reason_quote: str
    reason_source: str
    reason_url: str
    recovery_pct: float | None
    recovery_basis: str
    recovery_source: str
    economy: str
    leverage: str
    fccr: str
    rating_at_issue: str
    expected_loss_pct: float | None
    pe_owned: str
    re_default: str
    business: str = ""
    extra: dict = field(default_factory=dict)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def sheet_coverage(path: Path = DATA / "bloomberg_issuers.csv") -> dict | None:
    """What happened to every issuer in the Bloomberg sheet (written by bloomberg_dataset.py):
    {'issuers', 'bonds', 'kept', 'left_out': {group: issuers}}, or None if the file is missing."""
    if not path.exists():
        return None
    outcome, bonds, left = {}, 0, {}
    for r in csv.DictReader(path.open(encoding="utf-8-sig")):
        bonds += int(r["bonds"])
        if r["outcome"] == "in the list":
            outcome[r["issuer"]] = "kept"
        else:
            outcome.setdefault(r["issuer"], r["detail"])
    for v in outcome.values():
        if v != "kept":
            left[v] = left.get(v, 0) + 1
    return {"issuers": len(outcome), "bonds": bonds, "kept": sum(v == "kept" for v in outcome.values()),
            "left_out": left}


def load_defaults(folder: Path = DATA) -> list:
    """Every default in the dataset files, newest first."""
    out = []
    for path in sorted(folder.glob("*_dataset.csv")):
        for r in csv.DictReader(path.open(encoding="utf-8-sig")):
            if int(r["default_date"][:4]) < START_YEAR:
                continue
            out.append(Default(
                company=r["company"], industry=r["industry"], date=r["default_date"],
                default_type=r["default_type"], main_reason=r["main_reason"],
                secondary_reasons=r["secondary_reasons"], paragraph=r["paragraph"],
                reason_quote=r["reason_quote"], reason_source=r["reason_source"], reason_url=r.get("reason_url", ""),
                recovery_pct=_num(r["recovery_pct"]), recovery_basis=r["recovery_basis"],
                recovery_source=r["recovery_source"], economy=r["economy"], leverage=r["leverage"], fccr=r["fccr"],
                rating_at_issue=r["rating_at_issue"], expected_loss_pct=_num(r["expected_loss_at_issue_pct"]),
                pe_owned=r["pe_owned"], re_default=r["re_default"], business=r.get("business", ""), extra=r))
    out.sort(key=lambda d: d.date, reverse=True)
    return out


def industries_with_data(defaults: list) -> list:
    return sorted({d.industry for d in defaults})


def sp_table(path: Path = DATA / "sp_default_rates.json") -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ what the section shows

def grade_of(rating: str) -> str | None:
    """S&P letter grade of a rating: 'BB+' -> 'BB', 'CCC-' -> 'CCC/C'. None if not rated."""
    r = (rating or "").strip().upper()
    m = re.match(r"(AAA|AA|A|BBB|BB|B|CCC|CC|C|SD|D)(?=[+-]|$)", r)
    if not m:
        return None
    g = m.group(1)
    return "CCC/C" if g in ("CCC", "CC", "C") else (g if g in GRADES else None)


def rate_rows(table: dict) -> list:
    """[(grade, {years: % defaulted})] for the letter grades, from S&P's table by category."""
    cat = table["by_category"]
    years = cat["horizons_years"]
    return [(g, {h: cat["rates"][g][years.index(h)] for h in HORIZONS}) for g in GRADES]


def modifier_rates(table: dict, rating: str) -> dict | None:
    """{years: %} for the exact rating (e.g. BB+), from S&P's table by modifier, or None."""
    mod = table["by_modifier"]
    key = "CCC/C" if grade_of(rating) == "CCC/C" else (rating or "").strip().upper()
    if key not in mod["rates"]:
        return None
    return {h: mod["rates"][key][mod["horizons_years"].index(h)] for h in HORIZONS}


def notch_of(rating: str) -> str | None:
    """The row of S&P's table by modifier for a rating: 'BB+' -> 'BB+', 'CCC-' -> 'CCC/C'. None if not rated."""
    g = grade_of(rating or "")
    if g is None:
        return None
    return "CCC/C" if g == "CCC/C" else (rating or "").strip().upper()


def modifier_rows(table: dict) -> list:
    """[(rating, {years: % defaulted})] for every notch from AAA to CCC/C, from S&P's table by modifier."""
    mod = table["by_modifier"]
    years = mod["horizons_years"]
    return [(r, {h: v[years.index(h)] for h in HORIZONS}) for r, v in mod["rates"].items()]


def top_reasons(defaults: list, industry: str, n: int = 5) -> tuple:
    """([(reason, count, % of the researched defaults)], number of researched defaults) from each default's main
    reason. Defaults whose reason has not been researched yet are not counted."""
    mine = [d for d in defaults if d.industry == industry and d.main_reason]
    counts = Counter(d.main_reason for d in mine)
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n]
    total = len(mine)
    return [(reason, k, 100.0 * k / total) for reason, k in ranked], total


def recent(defaults: list, industry: str, n: int = 5) -> list:
    return [d for d in defaults if d.industry == industry][:n]


# ------------------------------------------------------------------ the defaults most like our bond

def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


@dataclass
class Similar:
    default: Default
    points: int                # out of 100
    matches: list              # plain-English reasons it is like our bond
    differences: list          # and how it is not


def same_business(d, business: str | None, sic: str | None) -> bool:
    """Same business type: the same named type (transportation), or SEC codes that share their first 3 digits."""
    if business and d.business == business:
        return True
    theirs = str(d.extra.get("sic") or "")
    return bool(sic and len(theirs) >= 3 and str(sic)[:3] == theirs[:3])


def similar(defaults: list, industry: str, business: str | None, rating: str | None,
            leverage: float | None, fccr: float | None, n: int = 3, sic: str | None = None) -> list:
    """The n defaults in the industry most like our bond. Points (out of 100):
    same business type 40; S&P grade at issue the same 25 (one grade apart 12); leverage within 1x 20 (within
    2.5x 10); FCCR within 1x 15 (within 2x 7). Missing figures score nothing. Ties go to the newer default."""
    g = grade_of(rating or "")
    out = []
    for d in defaults:
        if d.industry != industry:
            continue
        pts, yes, no = 0, [], []
        if same_business(d, business, sic):
            pts += 40
            yes.append(f"same business ({(business or d.business or 'SEC code ' + str(sic)[:3] + 'x').lower()})"
                       .replace("sec code", "SEC code"))
        elif d.business:
            no.append(f"{d.business.lower()}, not {(business or 'our business').lower()}")
        elif d.extra.get("sic"):
            no.append(f"another kind of business (SEC code {d.extra['sic']})")
        dg = grade_of(d.rating_at_issue.replace(" (Moody's)", "") if d.rating_at_issue else "")
        if g and dg:
            gap = abs(GRADES.index(g) - GRADES.index(dg))
            if gap == 0:
                pts += 25
                yes.append(f"same rating grade at issue ({dg})")
            elif gap == 1:
                pts += 12
                yes.append(f"rated one grade apart at issue ({dg} vs. our {g})")
            else:
                no.append(f"rated {dg} at issue vs. our {g}")
        for label, mine, theirs, close, near, p1, p2 in (
                ("leverage", leverage, _float(d.leverage), 1.0, 2.5, 20, 10),
                ("FCCR", fccr, _float(d.fccr), 1.0, 2.0, 15, 7)):
            if mine is None or theirs is None:
                continue
            gap = abs(mine - theirs)
            text = f"{label} {theirs:.1f}x vs. our {mine:.1f}x"
            if gap <= close:
                pts += p1
                yes.append(text)
            elif gap <= near:
                pts += p2
                yes.append(text + " (fairly close)")
            else:
                no.append(text)
        out.append(Similar(d, pts, yes, no))
    out.sort(key=lambda s: (-s.points, [-ord(c) for c in s.default.date]))
    return out[:n]
