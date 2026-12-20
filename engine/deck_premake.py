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

import datetime as dt
import json
from pathlib import Path
from typing import Optional

from . import default_history as dh
from . import fred
from . import model_build as mb
from . import sec_facts as sf
from . import slides as old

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


def _times(x: Optional[float]) -> str:
    if x is None:
        return "n.a."
    return ">50x" if x > 50 else f"{x:.1f}x"


def _lev(x: Optional[float]) -> str:
    """Debt / EBITDA: below zero (more cash than debt) reads 'net cash'."""
    return "net cash" if x is not None and x <= 0 else _times(x)


def _row(label: str, cells: list, total: bool = False) -> dict:
    return {"label": label, "formula": "", "cls": "total" if total else "",
            "cells": [{"text": c, "color": "", "under": ""} for c in cells]}


def _cols(b: mb.Build) -> tuple:
    cols = mb._cols(b.years) + [mb.LTM]
    heads = [y[:4] for y in b.years] + [f"LTM {dt.date.fromisoformat(b.ltm_end):%b-%y}"]
    return cols, heads


def _get(b: mb.Build, key: str, c: str) -> Optional[float]:
    return b.hist.get(key, {}).get(c)


def ebitda(b: mb.Build, c: str) -> Optional[float]:
    e, d = _get(b, "ebit", c), _get(b, "dna", c)
    return None if e is None else e + (d or 0.0)


def debt(b: mb.Build, c: str) -> float:
    return sum(_get(b, k, c) or 0.0 for k in ("st_debt", "revolver", "lt_debt"))


def _ratio(n: Optional[float], d: Optional[float]) -> Optional[float]:
    return n / d if n is not None and d else None


def _table(title: str, heads: list, rows: list) -> dict:
    return {"sheet": SHEET, "title": title, "first": "($ millions)", "columns": heads, "rows": rows}


def statement_sections(b: mb.Build) -> list:
    """The income statement, balance sheet and financial snapshot as slide sections."""
    cols, heads = _cols(b)
    rev = {c: _get(b, "revenue", c) for c in cols}
    years = mb._cols(b.years)

    def growth(c):
        i = years.index(c) if c in years else None
        return _ratio(rev[c], rev[years[i - 1]]) - 1 if i and rev.get(years[i - 1]) and rev[c] else None
    gp = {c: (rev[c] or 0.0) + (_get(b, "cogs", c) or 0.0) for c in cols}
    eb = {c: ebitda(b, c) for c in cols}
    ni = {c: (_get(b, "pretax", c) or 0.0) + (_get(b, "tax", c) or 0.0) for c in cols}
    inc = [_row("Revenue", [_money(rev[c]) for c in cols], True),
           _row("Growth", [_pct(growth(c)) for c in cols]),
           _row("Gross profit", [_money(gp[c]) for c in cols]),
           _row("Gross margin", [_pct(_ratio(gp[c], rev[c])) for c in cols]),
           _row("SG&A and other operating costs", [_money(_get(b, "sga", c)) for c in cols]),
           _row("EBITDA", [_money(eb[c]) for c in cols], True),
           _row("EBITDA margin", [_pct(_ratio(eb[c], rev[c])) for c in cols]),
           _row("D&A", [_money(-(_get(b, "dna", c) or 0.0)) for c in cols]),
           _row("Operating profit (EBIT)", [_money(_get(b, "ebit", c)) for c in cols]),
           _row("Interest expense", [_money(_get(b, "int_expense", c)) for c in cols]),
           _row("Pre-tax profit", [_money(_get(b, "pretax", c)) for c in cols]),
           _row("Taxes", [_money(_get(b, "tax", c)) for c in cols]),
           _row("Net income", [_money(ni[c]) for c in cols], True)]
    bal = [_row("Cash", [_money(_get(b, "cash", c)) for c in cols]),
           _row("Receivables", [_money(_get(b, "receivables", c)) for c in cols]),
           _row("Inventory", [_money(_get(b, "inventory", c)) for c in cols]),
           _row("Property, plant and equipment", [_money(_get(b, "ppe", c)) for c in cols]),
           _row("Total assets", [_money(_get(b, "assets", c)) for c in cols], True),
           _row("Accounts payable", [_money(_get(b, "payables", c)) for c in cols]),
           _row("Total debt", [_money(debt(b, c)) for c in cols]),
           _row("Total liabilities", [_money((_get(b, "assets", c) or 0.0) - (_get(b, "equity", c) or 0.0))
                                      for c in cols]),
           _row("Shareholders' equity", [_money(_get(b, "equity", c)) for c in cols], True)]
    fcf = {c: (_get(b, "cfo", c) or 0.0) - (_get(b, "capex", c) or 0.0) if _get(b, "cfo", c) is not None else None
           for c in cols}
    snap = [_row("EBITDA", [_money(eb[c]) for c in cols], True),
            _row("Total debt / EBITDA", [_times(_ratio(debt(b, c), eb[c])) for c in cols]),
            _row("Net debt / EBITDA", [_lev(_ratio(debt(b, c) - (_get(b, "cash", c) or 0.0), eb[c]))
                                       for c in cols]),
            _row("EBITDA / interest", [_times(_ratio(eb[c], -(_get(b, "int_expense", c) or 0.0))) for c in cols]),
            _row("(EBITDA - capex) / interest",
                 [_times(_ratio((eb[c] or 0.0) - (_get(b, "capex", c) or 0.0), -(_get(b, "int_expense", c) or 0.0)))
                  for c in cols]),
            _row("Debt / equity", [_times(_ratio(debt(b, c), _get(b, "equity", c))) for c in cols]),
            _row("Cash from operations", [_money(_get(b, "cfo", c)) for c in cols]),
            _row("Capex", [_money(-(_get(b, "capex", c) or 0.0)) for c in cols]),
            _row("Free cash flow", [_money(fcf[c]) for c in cols], True),
            _row("Dividends", [_money(_get(b, "dividends", c)) for c in cols]),
            _row("Share buybacks", [_money(_get(b, "buybacks", c)) for c in cols])]
    last, first = cols[-2], cols[0]
    yl, yf = b.years[-1][:4], b.years[0][:4]
    lev = [_ratio(debt(b, c), eb[c]) for c in (first, last)]
    src = (f"Source: {b.company}'s 10-Ks (fiscal {yf}-{yl}) and latest 10-Q (LTM to {b.ltm_end}), as tagged on "
           "SEC EDGAR; lines the template has no row for are in 'other'.")
    out = [
        old.Section(f"{SHEET} | {INCOME}", INCOME, INCOME, "", [_table(INCOME, heads, inc)],
                    commentary=[x for x in (
                        f"Revenue went from ${_money(rev[first])}mm in {yf} to ${_money(rev[last])}mm in {yl}"
                        + (f", ${_money(rev[mb.LTM])}mm over the last twelve months" if rev.get(mb.LTM) else "")
                        + (": a growing business carries its debt more easily." if (rev[last] or 0) > (rev[first] or 0)
                           else ": a shrinking top line makes the same debt heavier."),
                        f"EBITDA margin {_pct(_ratio(eb[first], rev[first]))} in {yf}, "
                        f"{_pct(_ratio(eb[last], rev[last]))} in {yl}: "
                        + ("wider margins mean more cash to cover interest." if _ratio(eb[last], rev[last]) >
                           _ratio(eb[first], rev[first]) else "thinner margins leave less cash to cover interest.")
                        if eb[first] and eb[last] and rev[first] and rev[last] else "",
                        src) if x]),
        old.Section(f"{SHEET} | {BALANCE}", BALANCE, BALANCE, "", [_table(BALANCE, heads, bal)],
                    commentary=[f"Total debt ${_money(debt(b, last))}mm and cash ${_money(_get(b, 'cash', last))}mm "
                                f"at the end of {yl}: the cash is the first cushion for maturities, the debt is "
                                "what ranks with or ahead of us.", src]),
        old.Section(f"{SHEET} | {SNAPSHOT}", SNAPSHOT + ": Leverage, Coverage and Cash Flow",
                    SNAPSHOT + ": Leverage, Coverage and Cash Flow", "", [_table(SNAPSHOT, heads, snap)],
                    commentary=[x for x in (
                        f"Total debt / EBITDA went from {_times(lev[0])} in {yf} to {_times(lev[1])} in {yl}: "
                        + ("deleveraging, good for us." if lev[1] < lev[0] else "more leverage, worse for us.")
                        if None not in lev else "",
                        f"Free cash flow (cash from operations less capex) of ${_money(fcf[last])}mm in {yl}: "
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
    extra = json.loads(SIC_CACHE.read_text(encoding="utf-8")) if SIC_CACHE.exists() else {}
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
        SIC_CACHE.parent.mkdir(parents=True, exist_ok=True)
        SIC_CACHE.write_text(json.dumps(extra), encoding="utf-8")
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
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        week_old = (dt.date.today() - dt.timedelta(days=7)).isoformat()
        if fetch and (saved is None or saved.get("fetched", "") < week_old):
            try:
                req = urllib.request.Request(FRAMES.format(tag=tag, year=year), headers=sf.agent())
                with urllib.request.urlopen(req, timeout=30) as r:
                    raw = json.loads(r.read().decode("utf-8"))
                saved = {"fetched": dt.date.today().isoformat(),
                         "rows": {str(d["cik"]): d["val"] for d in raw.get("data", [])}}
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(saved), encoding="utf-8")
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
                          _lev(_ratio(debt(b, c) - (_get(b, "cash", c) or 0.0), e)),
                          _times(_ratio(e, -(_get(b, "int_expense", c) or 0.0))), b.years[-1][:4]], total=k == 0))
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
