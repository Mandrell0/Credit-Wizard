"""The closest competitors, side by side.

Two parts:
  * credit numbers for the last 12 months (LTM), worked out the same way for every company from its own
    XBRL-tagged 10-K and 10-Q numbers on SEC EDGAR (engine/model_build.gather): revenue, EBITDA, margins, free
    cash flow, debt, leverage, coverage and the team's FCCR, plus ratios for the industry that the statements
    give (e.g. the operating ratio for trucking);
  * the industry's operating KPIs (e.g. tonnage per day, yield per hundredweight, same-store sales), which are not
    in the tagged numbers: the app takes each company's latest 10-Q (or 10-K) and earnings release from SEC EDGAR,
    makes a file for the user's AI that names the KPIs to find, and checks every number the AI gives against a
    word-for-word quote on its page. A number that cannot be checked is shown as "n/d", never guessed.

Adj. EBITDA is worked out the same way for every company, as in the model the app builds: EBIT + D&A + one-off
charges + stock pay. It can differ from each company's own "adjusted EBITDA".

Bond yields, spreads and ratings are not on SEC EDGAR: they stay with Bloomberg (ratings can be typed in).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import documents as D
from . import model_build as mb
from . import segments as S
from .default_research import to_pages
from .guidance import _in
from .sec_statements import CACHE, _get

PEERS = 5                                   # competitors shown next to the company
PROMPT_VERSION = 1                          # raise when the AI's instructions change
MAX_PAGES = 12                              # pages of each company's filings put in the AI's file
MAX_CHARS = 60_000
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{name}"
LISTS = Path(__file__).resolve().parent.parent / "data" / "peer_lists.json"

# ------------------------------------------------------------------------------------------------ the metrics
# (key, label, kind, better): kind says how it is shown; better says which way ranks first ("" = not ranked)
MONEY, PCT, TIMES, LEV = "money", "pct", "times", "lev"
CREDIT = [
    ("revenue", "Revenue ($mm)", MONEY, ""),
    ("revenue_growth", "Revenue growth, last fiscal year", PCT, "high"),
    ("ebitda", "EBITDA ($mm)", MONEY, ""),
    ("adj_ebitda", "Adj. EBITDA ($mm)", MONEY, ""),
    ("adj_margin", "Adj. EBITDA margin", PCT, "high"),
    ("fcf", "Free cash flow ($mm)", MONEY, ""),
    ("fcf_margin", "Free cash flow % of revenue", PCT, "high"),
    ("debt", "Total debt, excl. leases ($mm)", MONEY, ""),
    ("cash", "Cash ($mm)", MONEY, ""),
    ("gross_lev", "Debt / Adj. EBITDA", LEV, "low"),
    ("net_lev", "Net debt / Adj. EBITDA", LEV, "low"),
    ("coverage", "Adj. EBITDA / interest", TIMES, "high"),
    ("fccr", "FCCR: (Adj. EBITDA - capex) / interest", TIMES, "high"),
]

# ratios the financial statements give for each industry (default_history.SIC_GROUPS names)
STATEMENT_KPIS = {
    "operating_ratio": ("Operating ratio, whole company, GAAP (lower is better)", PCT, "low"),
    "capex_pct": ("Capex % of revenue", PCT, ""),
    "dna_pct": ("D&A % of revenue", PCT, ""),
    "gross_margin": ("Gross margin", PCT, "high"),
    "sga_pct": ("SG&A % of revenue", PCT, "low"),
    "inventory_turns": ("Inventory turns (cost of sales / inventory)", TIMES, "high"),
    "rnd_pct": ("R&D % of revenue", PCT, ""),
    "sbc_pct": ("Stock pay % of revenue", PCT, "low"),
    "capex_pct_ebitda": ("Capex % of Adj. EBITDA", PCT, "low"),
}
TRANSPORT = ("Trucking and logistics", "Railroads", "Airlines", "Shipping", "Ground transport services",
             "Transportation", "Car rental and leasing")
INDUSTRY_STATEMENT = {
    **{g: ["operating_ratio", "capex_pct", "dna_pct"] for g in TRANSPORT},
    "Retail and restaurants": ["gross_margin", "sga_pct", "inventory_turns", "capex_pct"],
    "Wholesale and distribution": ["gross_margin", "sga_pct", "inventory_turns"],
    "Consumer products": ["gross_margin", "sga_pct", "inventory_turns"],
    "Food, beverage and agriculture": ["gross_margin", "sga_pct", "inventory_turns"],
    "Oil and gas": ["capex_pct_ebitda", "capex_pct", "dna_pct"],
    "Metals and mining": ["capex_pct_ebitda", "capex_pct", "dna_pct"],
    "Utilities and power": ["capex_pct_ebitda", "capex_pct", "dna_pct"],
    "Technology": ["gross_margin", "rnd_pct", "sbc_pct"],
    "Media and telecom": ["capex_pct", "gross_margin", "sbc_pct"],
    "Healthcare": ["gross_margin", "rnd_pct", "sga_pct"],
    "Chemicals": ["gross_margin", "capex_pct", "inventory_turns"],
    "Paper and packaging": ["gross_margin", "capex_pct", "inventory_turns"],
    "Industrials and manufacturing": ["gross_margin", "sga_pct", "capex_pct"],
    "Aerospace and defense": ["gross_margin", "rnd_pct", "capex_pct"],
    "Autos": ["gross_margin", "rnd_pct", "capex_pct"],
    "Homebuilding and building materials": ["gross_margin", "sga_pct", "inventory_turns"],
    "Leisure, gaming and hotels": ["capex_pct", "dna_pct", "sga_pct"],
    "Business services": ["gross_margin", "sga_pct", "sbc_pct"],
}
DEFAULT_STATEMENT = ["gross_margin", "sga_pct", "capex_pct"]

# the operating KPIs the AI reads, by industry: (key, label, words that mark the pages that report it)
OPERATING_KPIS = {
    "Trucking and logistics": [
        ("yield", "Yield ex-fuel (revenue per hundredweight)", "yield|per hundredweight|/cwt|per cwt|revenue per"),
        ("tonnage_per_day", "Tonnage (or pounds) per day", "tonnage|tons per|pounds per day|per workday"),
        ("shipments_per_day", "Shipments per day", "shipments per (?:day|workday)|shipments"),
        ("weight_per_shipment", "Weight per shipment (lbs)", "weight per shipment|pounds/shipment|pounds per shipment"),
        ("adj_operating_ratio", "Adjusted operating ratio (company's own)", "operating ratio"),
        ("claims_ratio", "Cargo claims ratio", "claims ratio|cargo claims"),
    ],
    "Railroads": [
        ("carloads", "Carloads / units", "carloads|units|volume"),
        ("revenue_per_unit", "Revenue per carload / unit", "revenue per (?:car|unit)|average revenue per"),
        ("adj_operating_ratio", "Operating ratio (company's own)", "operating ratio"),
        ("train_speed", "Train speed (mph)", "train speed|velocity"),
    ],
    "Airlines": [
        ("asm", "Available seat miles", "available seat miles|ASMs?"),
        ("rasm", "Revenue per ASM (TRASM/RASM)", "RASM|revenue per available seat mile"),
        ("casm_ex", "Cost per ASM ex-fuel (CASM-ex)", "CASM|cost per available seat mile"),
        ("load_factor", "Load factor", "load factor"),
    ],
    "Shipping": [
        ("tce", "Time charter equivalent rate ($/day)", "time charter equivalent|TCE"),
        ("fleet", "Vessels in fleet", "vessels|fleet"),
        ("utilization", "Fleet utilization", "utilization"),
    ],
    "Ground transport services": [
        ("volume", "Volume (loads, shipments or units)", "loads|shipments|volume"),
        ("revenue_per_unit", "Revenue per load / unit", "revenue per"),
        ("gross_margin_pct", "Gross margin / net revenue margin", "gross margin|net revenue"),
    ],
    "Car rental and leasing": [
        ("fleet", "Average fleet (vehicles)", "average (?:rentable )?fleet|vehicles"),
        ("rpd", "Revenue per day", "revenue per day|RPD"),
        ("utilization", "Fleet utilization", "utilization"),
        ("depreciation_per_unit", "Depreciation per unit per month", "depreciation per unit|per unit per month"),
    ],
    "Retail and restaurants": [
        ("same_store_sales", "Same-store (comparable) sales growth", "same[- ]store|comparable (?:store )?sales|comps?"),
        ("stores", "Store / restaurant count", "stores|restaurants|locations"),
        ("traffic", "Traffic / transactions growth", "traffic|transactions"),
        ("average_ticket", "Average ticket / check", "average (?:ticket|check|transaction)"),
    ],
    "Oil and gas": [
        ("production", "Production (boe per day)", "boe|barrels of oil equivalent|production"),
        ("realized_price", "Realized price ($ per boe)", "realized price|per boe|per barrel"),
        ("lifting_cost", "Lease operating / lifting cost ($ per boe)", "lease operating|lifting cost|LOE"),
        ("reserves", "Proved reserves", "proved reserves|reserves"),
    ],
    "Metals and mining": [
        ("production", "Production / shipments (tons or ounces)", "production|shipments|tons|ounces"),
        ("realized_price", "Realized price per unit", "realized price|average (?:selling )?price"),
        ("cash_cost", "Cash cost per unit", "cash cost|all-in sustaining|AISC|cost per ton"),
    ],
    "Utilities and power": [
        ("rate_base", "Rate base", "rate base"),
        ("customers", "Customers", "customers"),
        ("allowed_roe", "Allowed return on equity", "allowed (?:return|ROE)|authorized"),
        ("generation", "Generation / sales volume (MWh)", "MWh|megawatt|generation"),
    ],
    "Media and telecom": [
        ("subscribers", "Subscribers / connections", "subscribers|connections|customers"),
        ("arpu", "Average revenue per user (ARPU)", "ARPU|average revenue per"),
        ("churn", "Churn", "churn"),
    ],
    "Technology": [
        ("arr", "Annual recurring revenue (ARR)", "annual recurring revenue|ARR"),
        ("net_retention", "Net revenue retention", "net (?:revenue|dollar) retention|NRR"),
        ("customers", "Customers", "customers"),
        ("rpo", "Remaining performance obligations / backlog", "remaining performance obligations|RPO|backlog"),
    ],
    "Healthcare": [
        ("admissions", "Admissions / patient volume", "admissions|patient|visits|volume"),
        ("same_facility", "Same-facility revenue growth", "same[- ]facility|same[- ]store"),
        ("occupancy", "Occupancy", "occupancy"),
    ],
    "Leisure, gaming and hotels": [
        ("revpar", "RevPAR", "RevPAR|revenue per available room"),
        ("occupancy", "Occupancy", "occupancy"),
        ("adr", "Average daily rate (ADR)", "ADR|average daily rate"),
    ],
    "Homebuilding and building materials": [
        ("closings", "Homes closed / volume", "closings|homes (?:closed|delivered)|deliveries|volume"),
        ("asp", "Average selling price", "average (?:selling|sales) price"),
        ("orders", "Net new orders", "net (?:new )?orders"),
        ("backlog", "Backlog", "backlog"),
    ],
    "Chemicals": [
        ("volume", "Volume growth", "volume"),
        ("price_mix", "Price / mix", "price|mix"),
    ],
    "Autos": [
        ("units", "Units sold / delivered", "units|deliveries|vehicles sold"),
        ("asp", "Average selling price", "average (?:transaction|selling) price"),
    ],
    "Aerospace and defense": [
        ("backlog", "Backlog", "backlog"),
        ("book_to_bill", "Book-to-bill", "book[- ]to[- ]bill"),
        ("deliveries", "Deliveries", "deliveries"),
    ],
}
DEFAULT_OPERATING = [
    ("volume", "Volume / units growth", "volume|units|shipments"),
    ("price_mix", "Price / mix", "price|pricing|mix"),
    ("backlog", "Backlog / orders", "backlog|orders|bookings"),
]


# what the app says under the table
NOTES = [
    "Credit numbers for the last 12 months, worked out the same way for every company from its own 10-K and 10-Q "
    "numbers on SEC EDGAR, so they can differ from each company's own adjusted figures.",
    "Adj. EBITDA = EBIT + D&A + one-off charges + stock pay, as in the model the app builds. FCCR is the team's: "
    "(Adj. EBITDA - capex) / interest.",
    "Capex is the cash paid for property and equipment: a company that finances its equipment with notes or leases "
    "shows lower capex and higher free cash flow, and repays that debt instead.",
    "Total debt excludes operating and finance leases. Bond yields, spreads and ratings are not on SEC EDGAR: take "
    "them from Bloomberg.",
]


TRANSPORT_SIC = [(4011, 4019, "Railroads"), (4100, 4199, "Ground transport services"),
                 (4200, 4231, "Trucking and logistics"), (4400, 4499, "Shipping"), (4500, 4599, "Airlines"),
                 (4700, 4799, "Trucking and logistics"), (7510, 7519, "Car rental and leasing")]


def industry_of(sic) -> Optional[str]:
    """The industry group for the company's SEC industry code, with transportation split by mode (SEC's broad
    group puts railroads, truckers and airlines together, and their KPIs differ)."""
    from .default_history import industry_of_sic
    group = industry_of_sic(sic)
    try:
        code = int(sic)
    except (TypeError, ValueError):
        return group
    return next((g for lo, hi, g in TRANSPORT_SIC if lo <= code <= hi), group)


def peer_sic(sic) -> str:
    """The industry code to look for competitors under: SEC files many truckers and logistics companies under the
    vague 4700 ('transportation services', which also holds travel sites), so those look among the trucking
    companies (4213) first."""
    return "4213" if str(sic or "").strip() == "4700" else str(sic or "")


def statement_kpis(industry: Optional[str]) -> list:
    """[(key, label, kind, better)]: the industry's ratios that the financial statements give."""
    return [(k, *STATEMENT_KPIS[k]) for k in INDUSTRY_STATEMENT.get(industry or "", DEFAULT_STATEMENT)]


def operating_kpis(industry: Optional[str]) -> list:
    """[(key, label, words)]: the industry's operating KPIs for the AI to read."""
    return OPERATING_KPIS.get(industry or "", DEFAULT_OPERATING)


# ------------------------------------------------------------------------------------------------ the numbers

@dataclass
class Figures:
    company: str
    ticker: str
    period: str                       # "LTM to 2026-09-30" or "FY 2025"
    ltm: bool
    values: dict                      # metric key -> number (money in $ millions, percent as a fraction) or None
    notes: list = field(default_factory=list)


def _h(b: mb.Build, key: str, c: str) -> Optional[float]:
    v = b.hist.get(key, {}).get(c)
    return None if v is None else v / 1000.0                 # $000s -> $ millions


def _div(n: Optional[float], d: Optional[float]) -> Optional[float]:
    return n / d if n is not None and d not in (None, 0) else None


def figures(b: mb.Build) -> Figures:
    """The company's numbers for the last 12 months (the latest fiscal year when there are no 10-Q numbers)."""
    cols = mb._cols(b.years)
    fy = cols[-1]
    ltm = b.hist.get("revenue", {}).get(mb.LTM) is not None and b.ltm_end != b.years[-1]
    c = mb.LTM if ltm else fy
    notes = [] if ltm else [f"No 10-Q numbers since the {b.years[-1][:4]} 10-K: the fiscal year is shown."]
    g = lambda k: _h(b, k, c)                                 # noqa: E731
    rev = g("revenue")
    ebit, dna = g("ebit"), g("dna")
    ebitda = None if ebit is None else ebit + (dna or 0.0)
    adj = None if ebitda is None else ebitda + (g("addbacks") or 0.0) + (g("sbc") or 0.0)
    capex = abs(g("capex")) if g("capex") is not None else None
    cfo = g("cfo")
    fcf = cfo - capex if cfo is not None and capex is not None else None
    debt = sum(g(k) or 0.0 for k in ("st_debt", "revolver", "lt_debt"))
    cash = g("cash")
    interest = -(g("int_expense") or 0.0)
    interest = interest if interest > 0 else None
    cogs = -(g("cogs") or 0.0) or None
    prev = _h(b, "revenue", cols[-2]) if len(cols) > 1 else None
    last = _h(b, "revenue", fy)
    v = {
        "revenue": rev,
        "revenue_growth": _div(last, prev) - 1.0 if _div(last, prev) is not None else None,
        "ebitda": ebitda,
        "adj_ebitda": adj,
        "adj_margin": _div(adj, rev),
        "fcf": fcf,
        "fcf_margin": _div(fcf, rev),
        "debt": debt,
        "cash": cash,
        "gross_lev": _div(debt, adj) if adj and adj > 0 else None,
        "net_lev": _div(debt - (cash or 0.0), adj) if adj and adj > 0 else None,
        "coverage": _div(adj, interest),
        "fccr": _div(adj - capex, interest) if adj is not None and capex is not None else None,
        "operating_ratio": 1.0 - _div(ebit, rev) if _div(ebit, rev) is not None else None,
        "capex_pct": _div(capex, rev),
        "dna_pct": _div(dna, rev),
        "gross_margin": _div(rev - cogs, rev) if rev and cogs else None,
        "sga_pct": _div(-(g("sga") or 0.0) or None, rev),
        "inventory_turns": _div(cogs, g("inventory") or None),
        "rnd_pct": _div(-(g("rnd") or 0.0) or None, rev),
        "sbc_pct": _div(g("sbc"), rev),
        "capex_pct_ebitda": _div(capex, adj) if adj and adj > 0 else None,
    }
    if interest is None:
        notes.append("No interest expense in the period, so coverage and FCCR are not meaningful.")
    fy_debt = sum(_h(b, k, fy) or 0.0 for k in ("st_debt", "revolver", "lt_debt"))
    if ltm and fy_debt > 0 and debt < 0.4 * fy_debt:
        notes.append(f"Debt in the latest 10-Q (${debt:,.0f}mm) is far below the {b.years[-1][:4]} 10-K's "
                     f"(${fy_debt:,.0f}mm): it may have been repaid, or the 10-Q tags it differently. Check the "
                     "10-Q's balance sheet.")
    if capex in (None, 0.0) and (dna or 0.0) > 0.02 * (rev or 0.0):
        notes.append("No capex was found in SEC's tagged numbers, so free cash flow and FCCR are too high: check "
                     "the cash flow statement.")
    if rev is not None and adj is not None and adj > rev > 0:
        notes.append("SEC's tagged revenue looks incomplete (Adj. EBITDA is bigger than revenue): check this "
                     "company's numbers in its filings before using them.")
    if adj is not None and adj <= 0:
        notes.append("Adj. EBITDA is negative, so leverage is not meaningful.")
    period = f"LTM to {b.ltm_end}" if ltm else f"FY {b.years[-1][:4]}"
    return Figures(b.company, b.ticker, period, ltm, v, notes)


def show(x: Optional[float], kind: str) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/m"
    if kind == MONEY:
        return f"({abs(x):,.0f})" if x < 0 else f"{x:,.0f}"
    if kind == PCT:
        return f"{x * 100:.1f}%"
    if kind == LEV and x < 0:
        return "Net cash"
    if x > 100:
        return ">100x"                                     # almost no debt: the exact multiple means nothing
    return f"{x:.1f}x"


def rank(key: str, better: str, rows: list, i: int = 0) -> str:
    """'2nd of 6': where row i stands on the metric among the rows that have it ("" if not ranked)."""
    if not better:
        return ""
    vals = [(r.values.get(key), j) for j, r in enumerate(rows)]
    have = [(v, j) for v, j in vals if v is not None]
    mine = rows[i].values.get(key)
    if mine is None or len(have) < 2:
        return ""
    if key in ("gross_lev", "net_lev"):                         # net cash is the best leverage
        order = sorted(have, key=lambda t: t[0])
    else:
        order = sorted(have, key=lambda t: t[0], reverse=better == "high")
    place = 1 + sum(1 for v, _ in order if (v < mine if better == "low" else v > mine))
    return f"{_ordinal(place)} of {len(have)}"


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def table(rows: list, industry: Optional[str]) -> tuple:
    """(column heads, [(label, [cell per company], rank of the first company)]): the credit numbers and the
    industry's statement ratios, the company first."""
    heads = [f"{r.company} ({r.ticker})" if r.ticker else r.company for r in rows]
    out = [("Period", [r.period for r in rows], "")]
    for key, label, kind, better in CREDIT + statement_kpis(industry):
        out.append((label, [show(r.values.get(key), kind) for r in rows], rank(key, better, rows)))
    return heads, out


def closest(own: mb.Build, builds: list, n: int = PEERS) -> list:
    """The n builds closest to the company in revenue (log scale: 2x bigger and 2x smaller count alike)."""
    r0 = figures(own).values.get("revenue") or 0.0

    def gap(b):
        r = figures(b).values.get("revenue") or 0.0
        return abs(math.log(r / r0)) if r > 0 and r0 > 0 else 99.0
    return sorted(builds, key=gap)[:n]


# ------------------------------------------------------------------------------------------------ saved peer lists

def saved_list(cik, path: Optional[Path] = None) -> Optional[list]:
    """The tickers the user picked for this company last time, or None."""
    path = path or LISTS
    try:
        return json.loads(path.read_text(encoding="utf-8")).get(str(int(cik)))
    except (OSError, ValueError, TypeError):
        return None


def save_list(cik, tickers: list, path: Optional[Path] = None) -> None:
    path = path or LISTS
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        data[str(int(cik))] = [t.upper() for t in tickers]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except (OSError, ValueError, TypeError):
        pass                                                   # remembering the list is a nicety


# ------------------------------------------------------------------------------------------------ the filings

@dataclass
class Filing:
    what: str                         # "10-Q for the quarter ended 2026-09-30", "earnings release filed 2026-10-30"
    url: str
    pages: list                       # plain-text pages


def _recent(cik: int, fetch: bool, cache: Path) -> list:
    text = _get(SUBMISSIONS.format(cik=cik), cache / str(cik) / "submissions.json", fetch, max_age_days=1)
    if not text:
        return []
    r = json.loads(text).get("filings", {}).get("recent", {})
    n = len(r.get("form", []))
    col = lambda k: r.get(k) or [""] * n                       # noqa: E731
    return [{"form": f, "filed": d, "acc": a.replace("-", ""), "doc": p, "items": i or "", "period": rp}
            for f, d, a, p, i, rp in zip(col("form"), col("filingDate"), col("accessionNumber"),
                                         col("primaryDocument"), col("items"), col("reportDate"))]


def latest_filings(cik, fetch: bool = True, cache: Path = CACHE) -> list:
    """[Filing]: the company's latest 10-Q or 10-K, and the earnings release (exhibit 99 of the 8-K under item
    2.02, 'Results of Operations') filed for the same period, newest first. Saved on disk: filings never change."""
    cik = int(cik)
    rows = _recent(cik, fetch, cache)
    out = []
    periodic = next((f for f in rows if f["form"] in ("10-Q", "10-K")), None)
    if periodic:
        raw = _get(ARCHIVE.format(cik=cik, acc=periodic["acc"], name=periodic["doc"]),
                   cache / str(cik) / periodic["acc"] / periodic["doc"], fetch)
        if raw:
            kind = "quarter" if periodic["form"] == "10-Q" else "year"
            out.append(Filing(f"{periodic['form']} for the {kind} ended {periodic['period']}",
                              ARCHIVE.format(cik=cik, acc=periodic["acc"], name=periodic["doc"]), to_pages(raw)))
    release = next((f for f in rows if f["form"] == "8-K" and "2.02" in f["items"]), None)
    if release:
        index = _get(ARCHIVE.format(cik=cik, acc=release["acc"], name="index.json"),
                     cache / str(cik) / release["acc"] / "index.json", fetch)
        names = []
        if index:
            try:
                names = [i["name"] for i in json.loads(index)["directory"]["item"]
                         if re.search(r"(?i)ex(?:hibit)?[-_]?99", i["name"])
                         and i["name"].lower().endswith((".htm", ".html"))]
            except (ValueError, KeyError, TypeError):
                names = []
        first = lambda n: (not re.search(r"(?i)99[-_.]?0?1", n), n)          # noqa: E731  (99.1: the release)
        for name in sorted(names, key=first)[:1]:
            raw = _get(ARCHIVE.format(cik=cik, acc=release["acc"], name=name),
                       cache / str(cik) / release["acc"] / name, fetch)
            if raw:
                out.insert(0, Filing(f"earnings release filed {release['filed']}",
                                     ARCHIVE.format(cik=cik, acc=release["acc"], name=name), to_pages(raw)))
    return out


# ------------------------------------------------------------------------------------------------ the AI's file

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are reading pages from a company's latest earnings release and 10-Q (or 10-K) for a student credit fund. Only
the pages most likely to report the company's operating KPIs are included, each marked <page number="N">, with
the filing it comes from. Find each KPI listed below for the LATEST period the pages report, with the page and an
exact quote.

Reply with ONE JSON object for this file, in its own code block:
{
  "file": "the file name given on the DOCUMENT line at the end of these instructions",
  "company": "the company's name",
  "items": [
    {"kpi": "one of the KPI keys below",
     "label": "the company's own name for it, e.g. LTL revenue per hundredweight, excluding fuel surcharges",
     "value": 26.09,
     "unit": "e.g. $, %, tons, shipments, $ per cwt, boe per day",
     "period": "the period it is for, e.g. Q3 2026 or nine months ended Sept. 30, 2026",
     "basis": "quarter | year to date | LTM | full year | point in time",
     "change": "the change on a year earlier as printed, e.g. +4.4%, or null",
     "segment": "the segment it is for in the company's words, or Total",
     "sources": [{"page": 5, "quote": "the table row or sentence copied exactly, with the number"}]}
  ],
  "not_found": ["each KPI key that these pages do not report"]
}

How to fill it in:
- value: the number as printed. Percentages as percent: 79.9% is 79.9. Thousands as printed: "34.2K" or "34,200"
  is what the page shows; copy the page's form into the quote and put the plain number in value.
- Units: give the KPI in the company's own units and say them in unit, e.g. "thousand pounds per day" when the
  company reports pounds instead of tons, or "thousand tons per workday". Never convert units yourself.
- Take the latest period: a quarter's number when the release reports the quarter. When the KPI is reported for
  one segment only (e.g. the North American LTL segment), give it with that segment.
- Each quote must be copied word for word from the page it cites (a table row may be copied as its label and its
  numbers in order) and must contain the value.
- Do not work anything out yourself and do not use numbers from pages that are not in this file. A KPI the pages
  do not report goes in not_found: never estimate it.
"""


def _score(text: str, words: list) -> int:
    low = text.lower()
    return sum(min(len(re.findall(w, low, re.I)), 6) for w in words)


def document(company: str, filings: list, kpis: list) -> Optional[D.Document]:
    """One document of the pages most likely to report the KPIs, the earnings release first. Its pages are
    numbered 1, 2, 3 ... across the filings; each page's text is the filing's own, so quotes can be checked."""
    words = [k[2] for k in kpis]
    picked = []
    for f in filings:
        scored = sorted(((_score(p, words), i) for i, p in enumerate(f.pages) if p.strip()), reverse=True)
        keep = sorted(i for s, i in scored[:MAX_PAGES] if s > 0)
        picked += [(f, f.pages[i]) for i in keep]
    total, pages, sources = 0, [], {}
    for f, text in picked:
        if total + len(text) > MAX_CHARS and pages:
            break
        total += len(text)
        pages.append(D.Page(len(pages) + 1, text, text))
        sources[len(pages)] = f.what
    if not pages:
        return None
    fp = D.fingerprint(("kpis|" + company + "|" + "\n".join(p.text for p in pages)).encode("utf-8"))
    doc = D.Document(f"{company} KPIs", fp, "kpis", None, pages, "sec", [], type_guessed=False)
    doc.sources = sources                                      # page -> the filing it comes from
    return doc


def file_name(company: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", company).strip("_") + "_KPIs.txt"


def reading_file(company: str, doc: D.Document, kpis: list) -> str:
    keys = "\n".join(f"- {k}: {label}" for k, label, _ in kpis)
    sources = getattr(doc, "sources", {})
    body = "".join(f'<page number="{p.number}" from="{sources.get(p.number, "")}">\n{p.text.strip()}\n</page>\n'
                   for p in doc.pages)
    return (f"{INSTRUCTIONS}\nKPIs to find:\n{keys}\n\nDOCUMENT: {file_name(company)} ({company}: "
            f"{len(doc.pages)} pages of its latest filings)\n\n{body}")


def parse_reply(text: str, document: str = "") -> dict:
    """The AI's JSON (the same checks as the other readings)."""
    return S.parse_reply(text, document)


@dataclass
class Kpi:
    key: str
    label: str
    value: Optional[float]
    unit: str
    period: str
    basis: str
    change: str
    segment: str
    sources: list                     # [{"page", "quote", "check", "from"}]
    ok: bool
    problem: str = ""

    def text(self) -> str:
        if not self.ok or self.value is None:
            return "n/d"
        v = self.value
        u = self.unit.strip()
        num = f"{v:,.2f}".rstrip("0").rstrip(".") if abs(v) < 100 else f"{v:,.0f}"
        if u == "%":
            return f"{num}%"
        if u.startswith("$") and not u.startswith("$ per"):
            return f"${num}" + (u[1:] if len(u) > 1 else "")
        return f"{num} {u}".strip()


def check_reading(answer: dict, doc: D.Document, kpis: list) -> list:
    """[Kpi] for the KPIs asked for: each one only if its quote is on its page and holds its value."""
    wanted = {k: label for k, label, _ in kpis}
    sources_of = getattr(doc, "sources", {})
    out = {}
    for raw in answer.get("items") or []:
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("kpi") or "").strip()
        if key not in wanted or key in out:
            continue
        value = S._value(raw.get("value"))
        srcs, nums = [], set()
        for s in raw.get("sources") or []:
            if not isinstance(s, dict):
                continue
            q = str(s.get("quote") or "")
            try:
                page = int(s.get("page"))
            except (TypeError, ValueError):
                page = None
            result, found_on = D.check_citation(q, page, doc)
            if result == D.OTHER_PAGE and found_on:
                page = found_on[0]
            srcs.append({"page": page, "quote": q, "check": result, "from": sources_of.get(page, "")})
            if result in (D.FOUND, D.OTHER_PAGE):
                nums |= S._numbers(q) | _scaled(q)
        if value is None:
            problem = "no value given"
        elif not srcs:
            problem = "no page and quote given"
        elif not any(s["check"] in (D.FOUND, D.OTHER_PAGE) for s in srcs):
            problem = "the quote is not on its page"
        elif not _in(value, nums):
            problem = "the value is not in the quote"
        else:
            problem = ""
        out[key] = Kpi(key, str(raw.get("label") or wanted[key]).strip(), value,
                       str(raw.get("unit") or "").strip(), str(raw.get("period") or "").strip(),
                       str(raw.get("basis") or "").strip(), str(raw.get("change") or "").strip()
                       if raw.get("change") is not None else "", str(raw.get("segment") or S.TOTAL).strip(),
                       srcs, not problem, problem)
    return [out[k] for k in wanted if k in out]


def _scaled(quote: str) -> set:
    """'34.2K' or '1.4 million' also count as 34,200 and 1,400,000 (the AI may give either form)."""
    out = set()
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|m|mm|million|b|bn|billion)\b", quote, re.I):
        n = float(m.group(1).replace(",", ""))
        mult = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9,
                "billion": 1e9}[m.group(2).lower()]
        out.add(round(n * mult, 6))
    return out


def kpi_table(companies: list, readings: dict, kpis: list) -> tuple:
    """(heads, rows) for the operating KPIs: readings {company: [Kpi]}; a KPI not read or not checked is n/d."""
    rows = []
    for key, label, _ in kpis:
        cells = []
        for c in companies:
            k = next((x for x in readings.get(c, []) if x.key == key), None)
            cell = k.text() if k else "n/d"
            if k and k.ok and k.period:
                cell += f" ({k.period})"
            cells.append(cell)
        rows.append((label, cells))
    return companies, rows


def save_reading(folder: Path, fingerprint: str, answer: dict) -> None:
    """Keep the AI's answer for these pages (the same pages are not read twice)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"kpis_{fingerprint}.json").write_text(json.dumps(
        {"prompt_version": PROMPT_VERSION, "answer": answer}, indent=1), encoding="utf-8")


def load_reading(folder: Path, fingerprint: str) -> Optional[dict]:
    """The saved answer for these pages, or None (also when the AI's instructions have changed since)."""
    try:
        got = json.loads((Path(folder) / f"kpis_{fingerprint}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got.get("answer") if got.get("prompt_version") == PROMPT_VERSION else None


def forget_reading(folder: Path, fingerprint: str) -> None:
    try:
        (Path(folder) / f"kpis_{fingerprint}.json").unlink()
    except OSError:
        pass
