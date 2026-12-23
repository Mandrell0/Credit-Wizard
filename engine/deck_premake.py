"""Pre-make the whole deck: the slides the full presentation used to leave empty, filled from what the app can
get on its own (no AI, no cost).

- the income statement, balance sheet and financial snapshot: five years from the company's 10-Ks and the last
  twelve months from its latest 10-Q (SEC EDGAR's tagged numbers, engine/model_build.py, the same consolidation as
  the Full model export)
- the peer comparison: the same numbers for companies in the same industry (SEC's industry code), or the tickers
  the team types
- the industry charts: the FRED demand series for the company's industry (and oil and gas prices for producers)

Each becomes a slides.Section, put in the deck where the format had that slide (deck_full.PLACE), so the AI that
writes the words gets the same numbers to quote."""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import re
from pathlib import Path
from typing import Optional

from . import cache_files
from . import default_history as dh
from . import fred
from . import model_build as mb
from . import sec_facts as sf
from . import sec_statements as ss
from . import slides as old
from . import statements as stmts

SHEET = "SEC filings"
CIK_SIC = Path(__file__).resolve().parents[1] / "defaults" / "cik_sic.json"
PEERS = 5
CHART_YEARS = 10

# the slide sections' titles: deck_full.PLACE puts each where the format had that slide
INCOME = "Income Statement"
BALANCE = "Balance Sheet"
SNAPSHOT = "Financial Snapshot"
PEER = "Peer Comparison"


# --------------------------------------------------------------------------------------------- tables

def _money(x: Optional[float]) -> str:
    """$000s in, $ millions out."""
    if x is None:
        return "n.a."
    v = x / 1000.0
    if abs(v) < 0.5:
        return "0"
    return f"({abs(v):,.0f})" if v < 0 else f"{v:,.0f}"


def _pct(x: Optional[float]) -> str:
    return "n.a." if x is None else f"{x * 100:.1f}%"


def _found(b: mb.Build, key: str, c: str) -> str:
    """A balance the 10-K may show under another name: 'n.a.' when no year has it, not a zero that isn't there."""
    x = _get(b, key, c)
    return _money(x or None)


def _net(b: mb.Build, c: str) -> Optional[float]:
    d = debt(b, c)
    return None if d is None else d - (_get(b, "cash", c) or 0.0)


def _times(x: Optional[float]) -> str:
    if x is None:
        return "n.a."
    if x < 0:                                              # a loss, or negative equity: the multiple means nothing
        return "n.m."
    return ">50x" if x > 50 else f"{x:.1f}x"


def _trend(first, last, ltm, prev=None) -> str:
    """What the revenue path means, judged over the whole period and on the latest twelve months."""
    if prev and last and ltm and abs(last / prev - 1) < 0.01 and abs(ltm / last - 1) < 0.01:
        return ": it has stopped growing, so the debt gets easier to carry only if it is paid down."
    up, now = (last or 0) > (first or 0), None if not ltm or not last else ltm / last - 1
    if now is not None and up and now < -0.01:
        return ": it grew over the period but is falling now, which makes the same debt heavier."
    if now is not None and not up and now > 0.01:
        return ": it shrank over the period but is growing again, which helps it carry its debt."
    return ": a growing business carries its debt more easily." if up else \
        ": a shrinking top line makes the same debt heavier."


def _cov(x: Optional[float]) -> str:
    """Coverage: a negative one is a real shortfall (EBITDA is a loss), so it is shown."""
    return f"{x:.1f}x" if x is not None and x < 0 else _times(x)


def _lev(net: Optional[float], e: Optional[float]) -> str:
    """Net debt / EBITDA: 'net cash' only when there is more cash than debt; 'n.m.' when EBITDA is zero or negative."""
    if net is None or e is None:
        return "n.a."
    return "net cash" if net <= 0 else "n.m." if e <= 0 else _times(net / e)


def _row(label: str, cells: list, total: bool = False) -> dict:
    return {"label": label, "formula": "", "cls": "total" if total else "",
            "cells": [{"text": c, "color": "", "under": ""} for c in cells]}


def _cols(b: mb.Build) -> tuple:
    cols = mb._cols(b.years) + [mb.LTM]
    heads = [y[:4] for y in b.years] + [f"LTM {dt.date.fromisoformat(b.ltm_end):%b-%y}"]
    return cols, heads


def _get(b: mb.Build, key: str, c: str) -> Optional[float]:
    return b.hist.get(key, {}).get(c)


FLEET_NAME = re.compile(r"(?<!non-)(?<!non )\b(vehicles?|fleet)\b", re.I)


def own_basis(b: mb.Build) -> mb.Build:
    """The same numbers with debt, D&A and capex taken from the 10-K's own statement lines (the copy on disk) where
    SEC's tags don't fit them: a "line of credit" tag can hold a whole vehicle program (Avis: 19,259mm). For a company
    whose vehicles have their own debt, debt, interest, EBITDA and capex are the company's own, as in the model:
    vehicle depreciation and vehicle interest are running costs. The statements as they were when they can't be read."""
    done = getattr(b, "_own_basis", None)
    if done is not None:
        return done
    first = b                                                # (the answer is kept on the numbers it was asked for)
    first._own_basis = b
    try:
        got = ss.annual(int(b.cik), b.years, fetch=False)
    except Exception:                                        # noqa: BLE001  (nothing saved: the tags are used)
        got = None
    if not got:
        return b
    cols = mb._cols(b.years)
    year = {c: int(y[:4]) for c, y in zip(cols, b.years)}

    def total(statement, keep, sign=1.0):
        rows = [x for x in got.statements.of(statement) if x.role != "subtotal" and keep(x)]
        out = {c: sum(x.values.get(year[c]) or 0.0 for x in rows) * sign for c in cols
               if any(x.values.get(year[c]) is not None for x in rows)}
        lt = [got.ltm.get((statement, x.item)) for x in rows]
        if got.ltm and rows and any(v is not None for v in lt):
            out[mb.LTM] = sum(v or 0.0 for v in lt) * sign
        return out

    def fleet(x):
        return bool(FLEET_NAME.search(x.item))
    cars = total(stmts.BS, lambda x: x.role == "debt" and fleet(x))
    mine = total(stmts.BS, lambda x: x.role == "debt" and not fleet(x))
    # capex SEC's tags miss (United Rentals changed its tag in 2025) comes from the cash flow statement
    hist = {k: dict(v) if isinstance(v, dict) else v for k, v in b.hist.items()}
    spent = {**{c: got.cf.get("capex", {}).get(year[c]) for c in cols}, mb.LTM: got.cf_ltm.get("capex")}
    missed = {c: abs(v) for c, v in spent.items() if v and not hist.get("capex", {}).get(c)}
    if missed:
        hist.setdefault("capex", {}).update(missed)
        b = dataclasses.replace(b, hist=hist)
        first._own_basis = b._own_basis = b
    # D&A is at least what the income statement's own lines show, as in the model (Match Group's tag leaves out
    # "impairments and amortization of intangibles": 67mm against 106mm in 2025)
    shown = {c: abs(v) for c, v in total(stmts.IS, lambda x: x.role == "d_and_a" and not re.search(
        r"debt|financing|discount|premium|contract cost", x.item, re.I)).items()}
    more = {c: v for c, v in shown.items() if v > 1.01 * (hist.get("dna", {}).get(c) or 0.0)}
    if more and not cars:
        hist = dict(hist, dna={**hist.get("dna", {}), **more})
        b = dataclasses.replace(b, hist=hist)
        first._own_basis = b._own_basis = b
    tagged = {c: debt(b, c) for c in mine}
    last = cols[-1]
    if not mine.get(last) or (not cars and abs(tagged[last] - mine[last]) <= 0.02 * mine[last]):
        return b
    if not cars and abs(tagged[last] - mine[last]) > 0.02 * mine[last] and tagged[last] < 1.25 * mine[last]:
        return b                                             # leases or a revolver on another line: the tags stand
    hist = {k: dict(v) if isinstance(v, dict) else v for k, v in b.hist.items()}
    cols_ = [c for c in cols + [mb.LTM] if c in mine]
    for c in cols_:
        hist.setdefault("lt_debt", {})[c] = mine[c]
        for k in ("st_debt", "revolver"):
            hist.setdefault(k, {})[c] = 0.0
    new = dataclasses.replace(b, hist=hist)
    if cars:
        def cost(role, pick):
            return {c: abs(v) for c, v in total(stmts.IS, lambda x: x.role == role and pick(x)).items()}
        interest, da = cost("interest", lambda x: not fleet(x)), cost("d_and_a", lambda x: not fleet(x))
        hist["fleet_debt"] = cars
        for c in cols + [mb.LTM]:
            if c in interest and c in hist.get("pretax", {}):
                hist["ebit"][c] = hist["pretax"][c] + interest[c]
                hist["int_expense"][c] = -interest[c]
                hist["dna"][c] = da.get(c, 0.0)
        cf = {c: {k: v.get(year[c]) for k, v in got.cf.items()} for c in cols}
        cf[mb.LTM] = dict(got.cf_ltm)
        for c, row in cf.items():
            if row.get("capex") is None or row.get("fleet_capex") is None:
                continue
            hist.setdefault("capex", {})[c] = -(row["capex"] - row["fleet_capex"])
            net = row.get("fleet_inv")
            net = net if net is not None else row["fleet_capex"] + (row.get("fleet_asset_sales") or 0.0)
            i = cols.index(c) if c in cols else None
            paid = row.get("fleet_fin")
            if paid is None and i and c in cars and cols[i - 1] in cars:
                paid = cars[c] - cars[cols[i - 1]]
            if paid is not None:
                hist.setdefault("fleet_net", {})[c] = net + paid
    first._own_basis = new._own_basis = new
    return new


def ebitda(b: mb.Build, c: str) -> Optional[float]:
    e, d = _get(b, "ebit", c), _get(b, "dna", c)
    return None if e is None else e + (d or 0.0)


def debt(b: mb.Build, c: str) -> Optional[float]:
    """Total debt. None for a year whose company and vehicle debt aren't told apart in the filings on hand."""
    cars = b.hist.get("fleet_debt")
    if cars and cars.get(c) is None:
        return None
    return sum(_get(b, k, c) or 0.0 for k in ("st_debt", "revolver", "lt_debt"))


def _ratio(n: Optional[float], d: Optional[float]) -> Optional[float]:
    return n / d if n is not None and d else None


def _table(title: str, heads: list, rows: list) -> dict:
    return {"sheet": SHEET, "title": title, "first": "($ millions)", "columns": heads, "rows": rows}


def statement_sections(b: mb.Build) -> list:
    """The income statement, balance sheet and financial snapshot as slide sections."""
    b = own_basis(b)
    cars = b.hist.get("fleet_debt")                          # the vehicles have their own debt
    cols, heads = _cols(b)
    rev = {c: _get(b, "revenue", c) for c in cols}
    years = mb._cols(b.years)

    cut = getattr(b, "break_at", 0)

    def growth(c):
        i = years.index(c) if c in years else None
        if i and i == cut:
            return None                                    # not the same business as the year before
        return _ratio(rev[c], rev[years[i - 1]]) - 1 if i and rev.get(years[i - 1]) and rev[c] else None
    gp = {c: (rev[c] or 0.0) + (_get(b, "cogs", c) or 0.0) for c in cols}
    eb = {c: ebitda(b, c) for c in cols}
    ni = {c: (_get(b, "pretax", c) or 0.0) + (_get(b, "tax", c) or 0.0) for c in cols}
    inc = [_row("Revenue", [_money(rev[c]) for c in cols], True),
           _row("Growth", [_pct(growth(c)) for c in cols]),
           _row("Gross profit", [_money(gp[c]) for c in cols]),
           _row("Gross margin", [_pct(_ratio(gp[c], rev[c])) for c in cols]),
           _row("SG&A and other operating costs", [_money(None if eb[c] is None else eb[c] - gp[c]) for c in cols]),
           _row("EBITDA", [_money(eb[c]) for c in cols], True),
           _row("EBITDA margin", [_pct(_ratio(eb[c], rev[c])) for c in cols]),
           _row("D&A", [_money(-(_get(b, "dna", c) or 0.0)) for c in cols]),
           _row("Operating profit (EBIT)", [_money(_get(b, "ebit", c)) for c in cols]),
           _row("Interest expense", [_money(_get(b, "int_expense", c)) for c in cols]),
           _row("Pre-tax profit", [_money(_get(b, "pretax", c)) for c in cols]),
           _row("Taxes", [_money(_get(b, "tax", c)) for c in cols]),
           _row("Net income" + (" (continuing operations)" if any(b.hist.get("discontinued", {}).values()) else ""), [_money(ni[c]) for c in cols], True)]
    bal = [_row("Cash", [_money(_get(b, "cash", c)) for c in cols]),
           _row("Receivables", [_found(b, "receivables", c) for c in cols]),
           _row("Inventory", [_money(_get(b, "inventory", c)) for c in cols]),
           _row("Property, plant and equipment", [_found(b, "ppe", c) for c in cols]),
           _row("Total assets", [_money(_get(b, "assets", c)) for c in cols], True),
           _row("Accounts payable", [_found(b, "payables", c) for c in cols]),
           _row("Company debt (vehicle debt apart)" if cars else "Total debt", [_money(debt(b, c)) for c in cols]),
           *([_row("Vehicle debt", [_money(cars.get(c)) for c in cols])] if cars else []),
           _row("Total liabilities", [_money((_get(b, "assets", c) or 0.0) - (_get(b, "equity", c) or 0.0))
                                      for c in cols]),
           _row("Shareholders' equity", [_money(_get(b, "equity", c)) for c in cols], True)]
    fcf = {c: (_get(b, "cfo", c) or 0.0) - (_get(b, "capex", c) or 0.0) + (_get(b, "fleet_net", c) or 0.0)
           if _get(b, "cfo", c) is not None and (not cars or _get(b, "fleet_net", c) is not None) else None for c in cols}
    capital = "after capex, vehicles bought and vehicle debt" if cars else "cash from operations less capex"
    snap = [_row("EBITDA", [_money(eb[c]) for c in cols], True),
            _row("Total debt / EBITDA", [_times(_ratio(debt(b, c), eb[c])) for c in cols]),
            _row("Net debt / EBITDA", [_lev(_net(b, c), eb[c])
                                       for c in cols]),
            _row("EBITDA / interest", [_cov(_ratio(eb[c], -(_get(b, "int_expense", c) or 0.0))) for c in cols]),
            _row("(EBITDA - capex) / interest",
                 [_cov(_ratio((eb[c] or 0.0) - (_get(b, "capex", c) or 0.0), -(_get(b, "int_expense", c) or 0.0)))
                  for c in cols]),
            _row("Debt / equity", [_times(_ratio(debt(b, c), _get(b, "equity", c))) for c in cols]),
            _row("Cash from operations", [_money(_get(b, "cfo", c)) for c in cols]),
            _row("Capex (vehicles apart)" if cars else "Capex", [_money(-(_get(b, "capex", c) or 0.0)) for c in cols]),
            *([_row("Vehicles bought, less sales and vehicle debt", [_money(_get(b, "fleet_net", c)) for c in cols])]
              if cars else []),
            _row("Free cash flow", [_money(fcf[c]) for c in cols], True),
            _row("Dividends", [_money(_get(b, "dividends", c)) for c in cols]),
            _row("Share buybacks", [_money(_get(b, "buybacks", c)) for c in cols])]
    last, first = cols[-2], cols[0]
    yl, yf = b.years[-1][:4], b.years[0][:4]
    # the sentences use Adj. EBITDA (one-offs and stock pay added back, as in the model) and the latest column: write-downs
    # put Newell's debt at 13.4x EBITDA when it is 5.7x
    ad = {c: None if eb[c] is None else eb[c] + sum(_get(b, k, c) or 0.0 for k in ("addbacks", "sbc")) for c in cols}
    new = mb.LTM if None not in (ad.get(mb.LTM), rev.get(mb.LTM), debt(b, mb.LTM)) and debt(b, mb.LTM) else last
    yn = f"the twelve months to {b.ltm_end}" if new == mb.LTM else yl
    lev = [_ratio(debt(b, c), ad[c]) for c in (first, new)]
    fair, yr = (years[cut], b.years[cut][:4]) if cut and cut < len(years) - 1 else (first, yf)   # same business
    was = (f"A later 10-K restated {yr} onward (usually because a business was sold), so growth and margins are compared "
           f"from {yr}; {b.years[cut - 1][:4]} and before are on the old basis." if yr != yf else "")
    src = (f"Source: {b.company}'s 10-Ks (fiscal {yf}-{yl}) and latest 10-Q (LTM to {b.ltm_end}), as tagged on "
           "SEC EDGAR; lines the template has no row for are in 'other'.")
    out = [
        old.Section(f"{SHEET} | {INCOME}", INCOME, INCOME, "", [_table(INCOME, heads, inc)],
                    commentary=[x for x in (
                        f"Revenue went from ${_money(rev[fair])}mm in {yr} to ${_money(rev[last])}mm in {yl}"
                        + (f", ${_money(rev[mb.LTM])}mm over the last twelve months" if rev.get(mb.LTM) else "")
                         + _trend(rev[fair], rev[last], rev.get(mb.LTM), rev.get(cols[-3]) if len(cols) > 2 else None),
                         f"Adj. EBITDA margin (one-offs and stock pay added back) {_pct(_ratio(ad[fair], rev[fair]))} in {yr}, "
                        f"{_pct(_ratio(ad[new], rev[new]))} in {yn}: "
                        + ("about the same, so the cash to cover interest moves with sales."
                           if abs(_ratio(ad[new], rev[new]) - _ratio(ad[fair], rev[fair])) < 0.005 else
                           "wider margins mean more cash to cover interest." if _ratio(ad[new], rev[new]) >
                           _ratio(ad[fair], rev[fair]) else "thinner margins leave less cash to cover interest.")
                        if ad[fair] and ad[new] and rev[fair] and rev[new] else "",
                        was,
                        src) if x]),
        old.Section(f"{SHEET} | {BALANCE}", BALANCE, BALANCE, "", [_table(BALANCE, heads, bal)],
                    commentary=[f"{'Company debt' if cars else 'Total debt'} ${_money(debt(b, new))}mm and cash ${_money(_get(b, 'cash', new))}mm "
                                f"{'on ' + b.ltm_end if new == mb.LTM else 'at the end of ' + yl}: the cash is the first cushion for maturities, the debt is "
                                "what ranks with or ahead of us.",
                                *([f"Vehicle debt of ${_money(cars.get(last))}mm is left out of leverage: the vehicles secure "
                                   "it, and their depreciation and interest are already costs in EBITDA."] if cars else []),
                                src]),
        old.Section(f"{SHEET} | {SNAPSHOT}", SNAPSHOT + ": Leverage, Coverage and Cash Flow",
                    SNAPSHOT + ": Leverage, Coverage and Cash Flow", "", [_table(SNAPSHOT, heads, snap)],
                    commentary=[x for x in (
                        f"Adj. EBITDA was negative in {yf}; total debt / Adj. EBITDA is {_times(lev[1])} in {yn}."
                        if None not in lev and lev[0] < 0 <= lev[1] else
                        f"Adj. EBITDA is negative in {yn}, so there is nothing to carry the debt: a warning for us."
                        if None not in lev and lev[1] < 0 else
                        f"Total debt / Adj. EBITDA went from {_times(lev[0])} in {yf} to {_times(lev[1])} in {yn}: "
                        + ("little changed." if abs(lev[1] - lev[0]) < 0.25 else
                           "deleveraging, good for us." if lev[1] < lev[0] else "more leverage, worse for us.")
                        if None not in lev else "",
                        f"Free cash flow ({capital}) of ${_money(fcf[last])}mm in {yl}: "
                        + ("cash the company can use to pay down debt, or send to shareholders instead."
                           if (fcf[last] or 0) > 0 else "the company burns cash, so it needs funding to meet debt.")
                        if fcf[last] is not None else "", src) if x]),
    ]
    return out


# --------------------------------------------------------------------------------------------- peers

SIC_CACHE = Path(__file__).resolve().parents[1] / "data" / "sec_sic.json"


def sic_of(cik, fetch: bool = True) -> Optional[str]:
    """The company's SEC industry code: the saved list, else SEC's company page (saved)."""
    try:
        rows = json.loads(CIK_SIC.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rows = {}
    got = rows.get(str(cik).zfill(10))
    if got and got.get("sic"):
        return got["sic"]
    extra = cache_files.read(SIC_CACHE, {})
    if str(int(cik)) in extra:
        return extra[str(int(cik))]
    if not fetch:
        return None
    import urllib.request
    try:
        req = urllib.request.Request(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", headers=sf.agent())
        with urllib.request.urlopen(req, timeout=20) as r:
            sic = json.loads(r.read().decode("utf-8")).get("sic") or None
    except Exception:                                        # noqa: BLE001
        return None
    extra[str(int(cik))] = sic
    try:
        cache_files.write(SIC_CACHE, json.dumps(extra))
    except OSError:
        pass
    return sic


FRAMES = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{year}.json"
FRAMES_CACHE = Path(__file__).resolve().parents[1] / "data" / "sec_frames"
REVENUE_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax")


def revenues(year: int, fetch: bool = True, cache: Path = FRAMES_CACHE) -> dict:
    """{cik: revenue in $} for every company that tagged a revenue for calendar year `year` (SEC's frames: one
    file per tag for all companies). Saved for a week."""
    import urllib.request
    out = {}
    for tag in REVENUE_TAGS:
        path = cache / f"{tag}_{year}.json"
        saved = cache_files.read(path)
        week_old = (dt.date.today() - dt.timedelta(days=7)).isoformat()
        if fetch and (saved is None or saved.get("fetched", "") < week_old):
            try:
                req = urllib.request.Request(FRAMES.format(tag=tag, year=year), headers=sf.agent())
                with urllib.request.urlopen(req, timeout=30) as r:
                    raw = json.loads(r.read().decode("utf-8"))
                saved = {"fetched": dt.date.today().isoformat(),
                         "rows": {str(d["cik"]): d["val"] for d in raw.get("data", [])}}
                try:
                    cache_files.write(path, json.dumps(saved))
                except OSError:
                    pass
            except Exception:                                # noqa: BLE001  (SEC busy: the saved copy, if any)
                pass
        for k, v in (saved or {}).get("rows", {}).items():
            out[int(k)] = max(out.get(int(k), 0.0), float(v))
    return out


def peer_candidates(cik, revenue: float, tickers: list, revs: dict, most: int = 8, sic: str = "") -> list:
    """[(ticker, name, cik)]: listed companies with a third to three times the company's revenue, the closest
    industry first: the same SEC industry code, then the same first 3 digits, then 2, then the same industry group
    (as the default research uses); within each, the closest in revenue first."""
    import math
    try:
        rows = json.loads(CIK_SIC.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    own = int(cik)
    sic = str(sic or (rows.get(str(own).zfill(10)) or {}).get("sic") or "")
    group = dh.industry_of_sic(sic)
    if not sic or not revenue:
        return []
    by_cik = {}
    for t in tickers:
        by_cik.setdefault(int(t[2]), t)
    ranked = []
    for k, v in rows.items():
        c, other = int(k), str(v.get("sic") or "")
        r = revs.get(c)
        if c == own or c not in by_cik or not r:
            continue
        tier = next((n for n, d in enumerate((4, 3, 2)) if other[:d] == sic[:d]), None)
        wide = 10 if tier == 0 else 3                        # the same business: a much smaller rival still fits
        if not revenue / wide <= r <= revenue * wide:
            continue
        if tier is None and group and dh.industry_of_sic(other) == group:
            tier = 3
        if tier is not None:
            ranked.append((tier, abs(math.log(r / revenue)), c))
    return [by_cik[c] for *_, c in sorted(ranked)[:most]]


def frame_year(fy_end: str) -> int:
    """The calendar year SEC files a fiscal year under: a year ending in January 2026 is mostly 2025."""
    d = dt.date.fromisoformat(fy_end[:10])
    return d.year if d.month > 6 else d.year - 1


def peer_section(own: mb.Build, peers: list) -> Optional[old.Section]:
    """The company and its peers: size, margin, leverage and coverage, latest fiscal year."""
    own, peers = own_basis(own), [own_basis(p) for p in peers]
    if not peers:
        return None
    heads = ["Revenue ($mm)", "EBITDA ($mm)", "EBITDA margin", "Debt / EBITDA", "Net debt / EBITDA",
             "EBITDA / interest", "Fiscal year"]
    rows = []
    for k, b in enumerate([own] + peers):
        c = mb._cols(b.years)[-1]
        e, r = ebitda(b, c), _get(b, "revenue", c)
        rows.append(_row(f"{b.company} ({b.ticker})" if b.ticker else b.company,
                         [_money(r), _money(e), _pct(_ratio(e, r)), _times(_ratio(debt(b, c), e)),
                          _lev(_net(b, c), e),
                          _cov(_ratio(e, -(_get(b, "int_expense", c) or 0.0))), b.years[-1][:4]], total=k == 0))
    lev = [_ratio(debt(b, mb._cols(b.years)[-1]), ebitda(b, mb._cols(b.years)[-1])) for b in peers]
    lev = sorted(x for x in lev if x is not None)
    mine = _ratio(debt(own, mb._cols(own.years)[-1]), ebitda(own, mb._cols(own.years)[-1]))
    notes = []
    if lev and mine is not None:
        mid = lev[len(lev) // 2]
        notes.append(f"{own.company}'s debt / EBITDA of {_times(mine)} against the peers' middle of {_times(mid)}.")
    notes.append("Peers: listed companies with the same SEC industry code and the closest revenue; check the list "
                 "and change the tickers if a closer competitor is missing. Numbers from each company's latest 10-K "
                 "on SEC EDGAR.")
    t = {"sheet": SHEET, "title": PEER, "first": "", "columns": heads, "rows": rows}
    return old.Section(f"{SHEET} | {PEER}", PEER, PEER, "", [t], commentary=notes)


def closest(own: mb.Build, builds: list, n: int = PEERS) -> list:
    """The n peers closest to the company in revenue (on a log scale, so 2x bigger and 2x smaller count alike)."""
    import math
    r0 = _get(own, "revenue", mb._cols(own.years)[-1]) or 1.0

    def gap(b):
        r = _get(b, "revenue", mb._cols(b.years)[-1]) or 0.0
        return abs(math.log(r / r0)) if r > 0 and r0 > 0 else 99.0
    return sorted(builds, key=gap)[:n]


def load_peers(own: mb.Build, chosen: list, fetch: bool = True) -> tuple:
    """(builds, problems) for the peers [(ticker, name, cik)]: each from its own SEC numbers (saved a day)."""
    out, problems = [], []
    for t, name, cik in chosen:
        facts, msg = sf.load(cik, fetch=fetch, keep=mb.KEEP_TAGS)
        if facts is None:
            problems.append(f"{name}: {msg}")
            continue
        try:
            out.append(mb.gather(facts, t))
        except Exception as e:                               # noqa: BLE001  (a company with too few tagged years)
            problems.append(f"{name}: not enough tagged 10-K numbers ({e})")
    return out, problems


# --------------------------------------------------------------------------------------------- industry charts

def industry_of(cik) -> Optional[str]:     # noqa: E302
    return dh.industry_of_sic(sic_of(cik))


def industry_charts(industry: Optional[str], series: Optional[dict] = None, today: Optional[dt.date] = None) -> list:
    """[(what it shows, chart {"categories", "series"})]: the industry's FRED demand series (year-over-year change
    of the yearly average, last CHART_YEARS full years), then its price series (yearly average)."""
    want = []
    if industry in fred.DEMAND:
        want.append(("growth",) + fred.DEMAND[industry])
    for sid, what in fred.PRICES.get(industry, []):
        want.append(("level", sid, what))
    if not want:
        return []
    got = series if series is not None else fred.load([w[1] for w in want], today=today)
    out = []
    for how, sid, what in want:
        s = got.get(sid)
        if s is None:
            continue
        data = s.growth() if how == "growth" else s.annual()
        ys = sorted(data)[-CHART_YEARS:]
        if len(ys) < 3:
            continue
        name = f"{what[0].upper() + what[1:]}" + (", change on the year (%)" if how == "growth" else "")
        vals = [round(data[y] * 100, 1) if how == "growth" else round(data[y], 2) for y in ys]
        label = {"title": f"{what[0].upper() + what[1:]}, {ys[0]}-{ys[-1]}",
                 "units": ("Change in the yearly average, %" if how == "growth" else "Yearly average"),
                 "source": f"Source: FRED, {s.title or sid} ({sid}), through {s.latest()[0] if s.obs else ys[-1]}"}
        out.append((f"{name} (FRED, {sid})", {"categories": [str(y) for y in ys], "series": {name: vals}}, label))
    return out


# each chart's box, and the boxes for its title, units and source line in the format
CHART_SLOTS = {"1": [("industry_cycle.11.chart", {"units": "industry_cycle.10"}),
                     ("industry_cycle.14.chart", {"units": "industry_cycle.13"})],
               "2": [("market.12.chart", {"title": "market.10", "units": "market.11", "source": "market.13"}),
                     ("market.17.chart", {"title": "market.15", "units": "market.16", "source": "market.18"})]}


def chart_texts(fmt: str, charts: list) -> tuple:
    """({slot id: chart or text}, [(slide key, what was put there)]) for deck_full.build's texts. A format with no
    title box under the chart gets the title and source in its one caption box."""
    texts, done = {}, []
    for (slot, boxes), (what, chart, label) in zip(CHART_SLOTS.get(fmt, []), charts):
        texts[slot] = chart
        for part, sid in boxes.items():
            texts[sid] = label[part]
        if "title" not in boxes:
            texts[boxes["units"]] = f"{label['title']}: {label['units'].lower()} ({label['source'][8:]})"
        done.append((slot.split(".")[0], what))
    return texts, done
