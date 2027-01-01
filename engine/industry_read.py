"""The fund's five industries in numbers (Milestone 21, step 4): how each does now against its own history, how its companies
carry their debt, and what that does to the targets. Whole industries only, never a company by name.

    activity(data, on)               {industry: [Signal]} from FRED, each measure against its own history since 2000
    companies(year, ...)             {industry: Books} the middle company's debt figures, from SEC's data on every filer
    debt_signals(now, before, past)  {industry: [Signal]}
    default_signals()                {industry: [Signal]} from how often each industry defaulted since 2010
    spread_signals(spreads)          {industry: [Signal]} from spreads the team typed in
    target(signals)                  {industry: whole % of the bonds}, adding to 100, none above its maximum

Scores and averages work as in engine/market_read.py. A target moves with how an industry scores AGAINST THE OTHER FOUR, by at most TILT
points: a recession that hits all five alike moves the bonds' share of the portfolio, not this split."""
from __future__ import annotations

import datetime as dt
import json
import statistics
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import allocation as A
from . import cache_files, fred
from . import default_history as dh
from . import market_read as M
from . import sec_facts

START_SHARE = 100 // len(A.INDUSTRIES)
TILT = 5
ACTIVITY, CYCLE, DEFAULTS, BOOKS, SPREAD = "Business now", "Past downturns", "Past defaults", "Company debts", "Pay for risk"
ROOT = Path(__file__).resolve().parent.parent
PAST = ROOT / "defaults" / "industry_debt_history.json"       # earlier years' middle figures: public SEC data, whole industries
CACHE = ROOT / "data" / "sec_frames"
CIK_SIC = ROOT / "defaults" / "cik_sic.json"

# industry -> [(FRED series, name, "growth" over a year or "level", +1 when more is better for lenders else -1, unit, good, bad)]
MEASURES = {
    "Industrials": [
        ("IPMAN", "Factory output", "growth", 1, "%", "Fuller factories spread fixed costs and lift coverage.", "Slower factories cut earnings quickly, because plants cost the same to run."),
        ("MCUMFN", "Share of factory capacity in use", "level", 1, "%", "Tight capacity lets producers hold prices.", "Spare capacity means price cuts, which squeeze margins at chemical, metal and packaging companies."),
        ("NEWORDER", "Orders for business equipment", "growth", 1, "%", "Orders today are next year's revenue for machinery and rental companies.", "Falling orders warn of weaker revenue over the next year."),
        ("TRUCKD11", "Truck freight", "growth", 1, "%", "More freight supports truckers and shows goods are moving.", "Weak freight hurts truckers first and the rest of the group next."),
        ("TLNRESCONS", "Nonresidential building", "growth", 1, "%", "Projects keep building products and equipment rental busy.", "Fewer projects leave building and rental companies with idle equipment."),
        ("HOUST", "Housing starts", "growth", 1, "%", "More homes help building product makers.", "Fewer homes hurt building product makers, which carry a lot of debt.")],
    "Energy": [
        ("DCOILWTICO", "Oil price", "level", 1, "$", "High oil prices let producers pay down debt.", "Low oil prices drain producers' cash. That is how the 2015 and 2020 default waves began."),
        ("DHHNGSP", "Natural gas price", "level", 1, "$", "Higher gas prices lift gas producers' cash.", "Low gas prices hurt gas producers and can slow the pipes that serve them."),
        ("IPG211S", "Oil and gas output", "growth", 1, "%", "More volume means more fees for pipeline companies, our steadiest energy names.", "Falling volume cuts pipeline fees."),
        ("IPN213111S", "Drilling", "growth", 1, "%", "More drilling lifts service and offshore rig companies.", "Less drilling hits service and rig companies hardest.")],
    "Healthcare": [
        ("DHLCRC1Q027SBEA", "Health care spending", "growth", 1, "%", "Spending is growing, which supports hospitals and clinics.", "Spending growth is slow for this industry, so fixed costs weigh more."),
        ("PCU622622", "Hospital prices", "growth", 1, "%", "Better payment rates flow straight into margins.", "Payment rates are growing slowly while costs are not."),
        ("CES6500000003", "Health and education wages", "growth", -1, "%", "Labor, the largest cost, is growing slowly.", "Labor, the largest cost, is growing fast and squeezes margins."),
        ("JTS6200JOL", "Unfilled health care jobs", "level", -1, ",000", "Fewer open jobs mean less costly temporary staff.", "Many open jobs push hospitals to costly temporary staff.")],
    "Consumer": [
        ("RRSFS", "Retail and restaurant sales after inflation", "growth", 1, "%", "People are buying more, not just paying more.", "Sales are barely keeping up with prices, so volumes are weak."),
        ("UMCSENT", "Consumer confidence", "level", 1, "", "Confident people spend on travel, gaming and eating out.", "People feel poor. Travel, gaming and restaurants are cut first; food makers hold up better."),
        ("PSAVERT", "Share of income saved", "level", 1, "%", "Households have a cushion if jobs weaken.", "Households have little cushion, so spending would fall fast if jobs weaken."),
        ("DRCCLACBS", "Late credit card payments", "level", -1, "%", "Few people are behind on their cards.", "More people are behind on their cards, a warning for lower-income shoppers."),
        ("GASREGW", "Gasoline price", "growth", -1, "%", "Cheaper gasoline leaves more to spend.", "Dearer gasoline takes money from stores and restaurants.")],
    "TMT": [
        ("IPG334S", "Computer and electronics output", "growth", 1, "%", "Strong demand for equipment supports technology companies.", "Weak equipment demand warns of slower technology spending."),
        ("A679RC1Q027SBEA", "Business spending on technology", "growth", 1, "%", "Companies are spending heavily on technology. Much of it is AI, so a pause would be felt.", "Companies are cutting technology spending."),
        ("PCU517311517311", "Wired telecom prices", "growth", 1, "%", "Cable and phone companies can still raise prices, which covers for lost customers.", "Cable and phone companies can't raise prices much while they lose customers.")],
}
# the series whose yearly average shows how hard past downturns hit: (series, in words)
HEADLINE = {"Industrials": ("IPMAN", "factory output"), "Energy": ("DCOILWTICO", "the oil price"), "Healthcare": ("DHLCRC1Q027SBEA", "health care spending"),
            "Consumer": ("RRSFS", "retail sales after inflation"), "TMT": ("IPG334S", "computer and electronics output")}
DOWN_YEARS = (2001, 2009, 2015, 2016, 2020)
CURVE = {0.25: "DGS3MO", 2: "DGS2", 5: "DGS5", 10: "DGS10"}         # Treasury yields, for the industries' spreads
IDS = list(dict.fromkeys(list(CURVE.values()) + [m[0] for v in MEASURES.values() for m in v] + [h[0] for h in HEADLINE.values()]))

PERCENTILES = [(10, -2), (30, -1), (70, 0), (90, 1)]


# ------------------------------------------------------------------------------------------------ how business is
def monthly(s: fred.Series) -> dict:
    """{"YYYY-MM": average of the month}: daily and weekly prices made steady."""
    by = {}
    for k, v in s.obs.items():
        by.setdefault(k[:7], []).append(v)
    return {k: sum(v) / len(v) for k, v in sorted(by.items())}


def _readings(s: fred.Series, kind: str, on: dt.date) -> list:
    """[(month, reading)] up to the day: the level, or its growth over a year in %."""
    m = {k: v for k, v in monthly(s).items() if k <= on.isoformat()[:7]}
    if kind == "level":
        return list(m.items())
    back = lambda k: f"{int(k[:4]) - 1}{k[4:]}"                                         # noqa: E731
    return [(k, (v / m[back(k)] - 1) * 100) for k, v in m.items() if m.get(back(k))]


def _say(v: float, unit: str) -> str:
    return f"${v:,.2f}" if unit == "$" else f"{v * 1000:,.0f}" if unit == ",000" else f"{v:,.1f}{unit}"


def activity(data: dict, on: dt.date) -> dict:
    out = {}
    for ind, rows in MEASURES.items():
        out[ind] = []
        for sid, name, kind, good_way, unit, good, bad in rows:
            r = _readings(data[sid], kind, on) if sid in data else []
            if len(r) < 60:                                       # under five years of history says nothing
                continue
            month, v = r[-1]
            pct = 100.0 * sum(x < v for _, x in r) / len(r)
            n = M.score(pct if good_way > 0 else 100 - pct, PERCENTILES, 2)
            what = f"{name}: {_way(v)} {abs(v):.1f}% from a year ago" if kind == "growth" else f"{name}: {_say(v, unit)}"
            out[ind].append(M.Signal(sid, ACTIVITY, name, v, n, f"{what}, higher than in {pct:.0f}% of months since {r[0][0][:4]}.",
                                     good if n > 0 else bad if n < 0 else "About usual for this industry: neutral for its bonds.",
                                     "place in its own history: worst 10%: -2; worst 30%: -1; middle: 0; best 30%: +1; best 10%: +2", month, fred.PAGE.format(sid=sid)))
    for ind, (sid, words) in HEADLINE.items():
        if sid not in data:
            continue
        year = {}
        for k, v in monthly(data[sid]).items():
            if k <= on.isoformat()[:7]:
                year.setdefault(int(k[:4]), []).append(v)
        mean = {y: sum(v) / len(v) for y, v in year.items() if y < on.year}
        falls = {y: (mean[y] / mean[y - 1] - 1) * 100 for y in DOWN_YEARS if y in mean and y - 1 in mean}
        if falls:
            y = min(falls, key=falls.get)
            v = falls[y]
            n = M.score(v, [(-15, -2), (-5, -1), (0, 0)], 1)
            out[ind].append(M.Signal("worst", CYCLE, "Worst past downturn", v, n, f"Worst case so far: in {y}, {words} {'fell' if v < 0 else 'still grew'} {abs(v):.0f}%.",
                                     ("This industry falls hard in a downturn, so keep room for a bad year." if n < 0 else
                                      "It bends in a downturn but has not broken." if n == 0 else "It held up when others fell, which steadies our bonds."),
                                     "below -15%: -2; below -5%: -1; below 0%: 0; higher: +1", str(y), fred.PAGE.format(sid=sid)))
    return out


def _way(v: float) -> str:
    return "up" if v >= 0 else "down"


# ------------------------------------------------------------------------------------------------ how companies carry their debt
FRAME = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/{period}.json"
TAGS = {"ebit": ("OperatingIncomeLoss",), "da": ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"),
        "interest": ("InterestPaidNet", "InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"),
        "cash": ("NetCashProvidedByUsedInOperatingActivities",), "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
        "oil_capex": ("PaymentsToExploreAndDevelopOilAndGasProperties", "PaymentsToAcquireOilAndGasPropertyAndEquipment"),      # wells, kept apart from
        "other_capex": ("PaymentsToAcquireOtherPropertyPlantAndEquipment",),                                                    # offices and trucks
        "dep": ("Depreciation",), "amort": ("AmortizationOfIntangibleAssets",),
        "buybacks": ("PaymentsForRepurchaseOfCommonStock",)}
DEBT = ("LongTermDebt", "LongTermDebtAndCapitalLeaseObligations", "LongTermDebtNoncurrent")      # the first one a company gives in BOTH periods
CURRENT = "LongTermDebtCurrent"
LEAST_DEBT = 300e6                 # about the smallest company with a 144A bond
LEAST_LEVERAGE = 2.0               # below it a company is mostly A-rated or better: not our market
LEAST_COMPANIES = 15
GROUP = {"Oil and gas": "Energy", "Healthcare": "Healthcare", "Media and telecom": "TMT", "Technology": "TMT",
         "Food, beverage and agriculture": "Consumer", "Autos": "Consumer", "Consumer products": "Consumer", "Retail and restaurants": "Consumer",
         "Leisure, gaming and hotels": "Consumer", "Metals and mining": "Industrials", "Chemicals": "Industrials", "Paper and packaging": "Industrials",
         "Homebuilding and building materials": "Industrials", "Aerospace and defense": "Industrials", "Industrials and manufacturing": "Industrials",
         "Transportation": "Industrials", "Business services": "Industrials", "Wholesale and distribution": "Industrials"}
# the SEC's own codes put these elsewhere: gas pipelines with the utilities, oilfield equipment with machinery, cruise lines with freight ships
CODES = {"4922": "Energy", "3533": "Energy"}
NAMES = {"oneok": "Energy", "cheniere": "Energy", "new fortress": "Energy", "excelerate": "Energy", "venture global": "Energy", "nextdecade": "Energy",
         "carnival corp": "Consumer", "royal caribbean": "Consumer", "ncl corp": "Consumer", "norwegian cruise": "Consumer"}


def industry_of(company: dict) -> Optional[str]:
    """One of the five for a row of cik_sic.json ({"name", "sic"}), or None."""
    name, sic = (company.get("name") or "").lower(), str(company.get("sic"))
    return next((v for k, v in NAMES.items() if name.startswith(k)), None) or CODES.get(sic) or GROUP.get(dh.industry_of_sic(sic))


@dataclass
class Books:
    """One industry's indebted companies in one year: middle values and shares of companies (0-1)."""
    n: int
    leverage: float                # debt / EBITDA
    coverage: float                # EBITDA / interest
    weak: float                    # share whose EBITDA covers interest less than twice
    free_cash: Optional[float]     # (operating cash - capex) / debt; None: too few companies give both
    buybacks: float                # buybacks / operating cash, middle company
    cutting: Optional[float] = None     # share that lowered debt over the year
    change: Optional[float] = None      # middle change in debt


def frame(tag: str, period: str, cache: Path = CACHE, days: int = 7) -> dict:
    """{company number: $}, saved for a week. {} when SEC has none or can't be reached."""
    path = cache / f"{tag}_{period}.json"
    saved = cache_files.read(path)
    if saved is None or saved.get("fetched", "") < (dt.date.today() - dt.timedelta(days=days)).isoformat():
        try:
            with urllib.request.urlopen(urllib.request.Request(FRAME.format(tag=tag, period=period), headers=sec_facts.agent()), timeout=40) as r:
                rows = {str(d["cik"]): d["val"] for d in json.loads(r.read())["data"]}
            saved = {"fetched": dt.date.today().isoformat(), "rows": rows}
            cache_files.write(path, json.dumps(saved))
        except Exception:                                        # noqa: BLE001  (SEC busy or a read-only server: the saved copy, if any)
            pass
    return (saved or {}).get("rows", {})


def periods(today: dt.date) -> tuple:
    """(the last year most companies have reported, the last quarter end they have): reports take up to 75 and 45 days."""
    year = today.year - 1 if today >= dt.date(today.year, 3, 20) else today.year - 2
    q = today - dt.timedelta(days=55)
    y, n = (q.year, (q.month - 1) // 3) if q.month > 3 else (q.year - 1, 4)
    return year, f"CY{y}Q{n}I", f"CY{y - 1}Q{n}I"


def companies(year: int, debt_now: str, debt_before: str, get: Callable = frame, tick: Optional[Callable] = None) -> dict:
    """{industry: Books} for the year's earnings, with the change in debt between the two quarter ends."""
    ends = (f"CY{year}Q4I", debt_now, debt_before)
    jobs = [(t, f"CY{year}") for v in TAGS.values() for t in v] + [(t, p) for p in dict.fromkeys(ends) for t in (*DEBT, CURRENT)]
    got = {}
    with ThreadPoolExecutor(4) as pool:
        for n, (job, rows) in enumerate(zip(jobs, pool.map(lambda j: get(*j), jobs)), 1):
            got[job] = rows
            if tick:
                tick(n / len(jobs))
    pick = lambda key, c: next((got[(t, f"CY{year}")][c] for t in TAGS[key] if c in got[(t, f"CY{year}")]), None)    # noqa: E731
    most = lambda key, c: max((got[(t, f"CY{year}")][c] for t in TAGS[key] if c in got[(t, f"CY{year}")]), default=None)   # noqa: E731

    def spent(c):
        """Investment in the business. Oil companies report wells under their own headings, sometimes beside a small general one."""
        wells = most("oil_capex", c)
        found = [x for x in (most("capex", c), None if wells is None else wells + (pick("other_capex", c) or 0.0)) if x is not None]
        return max(found, default=None)

    def worn(c):
        """Depreciation and amortization: under one heading (the fullest), else added from its two parts."""
        whole, dep = most("da", c), pick("dep", c)
        return whole if whole is not None or dep is None else dep + (pick("amort", c) or 0.0)

    def debt(c, a, b=None):
        """The company's long-term debt at a (and b), under one and the same heading."""
        for t in DEBT:
            if c in got[(t, a)] and (b is None or c in got[(t, b)]):
                more = (lambda p: got[(CURRENT, p)].get(c, 0.0)) if t == DEBT[2] else (lambda p: 0.0)
                return got[(t, a)][c] + more(a), (got[(t, b)][c] + more(b) if b else None)
        return None, None
    rows = {}
    for cik, r in json.loads(CIK_SIC.read_text(encoding="utf-8")).items():
        c, ind = str(int(cik)), industry_of(r)
        ebit, da, interest = pick("ebit", c), worn(c), pick("interest", c)
        owed, _ = debt(c, ends[0])
        if not ind or owed is None or owed < LEAST_DEBT or ebit is None or da is None or not interest or interest < 0:
            continue
        ebitda = ebit + da
        if ebitda > 0 and owed / ebitda < LEAST_LEVERAGE:
            continue
        cash, capex = pick("cash", c), spent(c)
        a, b = debt(c, ends[1], ends[2])
        rows.setdefault(ind, []).append({
            "leverage": owed / ebitda if ebitda > 0 else 99.0, "coverage": ebitda / interest, "free_cash": None if cash is None or capex is None else (cash - capex) / owed,
            "buybacks": (pick("buybacks", c) or 0.0) / cash if cash and cash > 0 else None, "change": a / b - 1 if a is not None and b else None})
    out = {}
    for ind, xs in rows.items():
        if len(xs) < LEAST_COMPANIES:
            continue
        mid = lambda k: statistics.median([x[k] for x in xs if x[k] is not None]) if any(x[k] is not None for x in xs) else None   # noqa: E731
        moved = [x["change"] for x in xs if x["change"] is not None]
        out[ind] = Books(len(xs), mid("leverage"), mid("coverage"), sum(x["coverage"] < 2 for x in xs) / len(xs), mid("free_cash") if sum(x["free_cash"] is not None for x in xs) >= LEAST_COMPANIES else None, mid("buybacks") or 0.0,
                         sum(m < -0.01 for m in moved) / len(moved) if len(moved) >= LEAST_COMPANIES else None,
                         statistics.median(moved) if len(moved) >= LEAST_COMPANIES else None)
    return out


def past() -> dict:
    """{industry: {year: Books}} for earlier years."""
    d = cache_files.read(PAST, {}).get("years", {})
    return {ind: {int(y): Books(**v[ind]) for y, v in d.items() if ind in v} for ind in A.INDUSTRIES}


def debt_signals(now: dict, year: int, history: Optional[dict] = None, source: str = "https://www.sec.gov/edgar/sec-api-documentation") -> dict:
    out = {}
    for ind, b in now.items():
        old = {y: x for y, x in ((history or {}).get(ind) or {}).items() if y < year}
        rows = out.setdefault(ind, [])

        def add(key, name, v, cuts, top, happening, good, bad, unit="", same="Ordinary for a high yield company: no reason to favor or avoid it."):
            n = M.score(v, cuts, top)
            rows.append(M.Signal(key, BOOKS, name, v, n, happening, good if n > 0 else bad if n < 0 else same,
                                 M.cut_words(cuts, top, unit), str(year), source))
        usual = f", against {statistics.median(x.coverage for x in old.values()):.1f} times in a usual year" if old else ""
        add("coverage", "Interest coverage", b.coverage, [(2, -2), (3, -1), (5, 0), (7, 1)], 2,
            f"The middle indebted company earned {b.coverage:.1f} times its interest in {year}{usual}.",
            "There is a good cushion before coupons are at risk.", "The cushion is thin: a bad year could put coupons at risk.", " times")
        add("weak", "Companies close to trouble", b.weak * 100, [(8, 2), (15, 1), (25, 0), (35, -1)], -2,
            f"{b.weak:.0%} of its {b.n} indebted companies earned less than twice their interest in {year}.",
            "Few companies are close to trouble, so a random pick is safer here.", "Many companies are close to trouble, so the choice of company matters most here.", "%")
        if old:
            base = statistics.median(x.leverage for x in old.values())
            v = b.leverage - base
            add("leverage", "Debt against history", v, [(-.5, 1), (.3, 0), (.8, -1)], -2,
                f"The middle indebted company owed {b.leverage:.1f} times its EBITDA in {year}, against {base:.1f} in a usual year.",
                "Companies enter the next downturn with less debt than usual.", "Companies enter the next downturn with more debt than usual.", " turns",
                "About the usual amount of debt for this industry.")
        if b.cutting is not None:
            add("cutting", "Paying down debt", b.cutting * 100, [(30, -1), (45, 0), (60, 1)], 2,
                f"{b.cutting:.0%} of them cut their debt over the last year. The middle company's debt moved {b.change:+.1%}.",
                "Paying lenders comes first here, which is what we want.", "Most are adding debt or standing still, which pushes lenders like us further from repayment.", "%")
        if b.free_cash is not None:
            add("free_cash", "Cash left to pay debt", b.free_cash * 100, [(0, -2), (4, -1), (9, 0), (15, 1)], 2,
                f"After running the business and investing, the middle company had cash equal to {b.free_cash:.0%} of its debt, and put {b.buybacks:.0%} of operating cash into buybacks.",
                "Companies could pay debt down from their own cash, without asking the market.", "Little cash is left to repay debt, so these companies depend on refinancing.", "%")
    return out


# ------------------------------------------------------------------------------------------------ past defaults
# -1: the industry's share of US company defaults since 2010 was at least 1.4 times its share of high yield bonds. Worked out on 2027-01-01 from a list licensed to
# the fund's university, so only the score may be here: never its counts, names or file. An industry below the line gets no score at all: a 0 would pull its
# average up, and a list of defaults (not a default rate) is no proof that an industry is safe.
PAST_DEFAULTS = {"Energy": -1}


def default_signals() -> dict:
    return {i: [M.Signal("defaults", DEFAULTS, "Defaults since 2010", float(n), n, "It had clearly more defaults than its size suggests.",
                         "Lenders have been hurt here more often, so hold less and only the stronger companies.",
                         "share of defaults at least 1.4 times its share of high yield bonds: -1; else not scored", "2026")] for i, n in PAST_DEFAULTS.items()}


# ------------------------------------------------------------------------------------------------ what the industry pays
def spread_signals(spreads: dict, date: str = "", source: str = "", before: Optional[dict] = None) -> dict:
    """spreads: {industry: % over Treasuries}; before: a year earlier. Each against the average of those given (at least three)."""
    got = {k: v for k, v in spreads.items() if v}
    if len(got) < 3:
        return {}
    avg, out = sum(got.values()) / len(got), {}
    for ind, v in got.items():
        gap = v - avg
        n = M.score(gap, [(-.75, -1), (.5, 0), (1.5, 1)], 0)           # far above the rest is a warning as much as a bargain
        out[ind] = [M.Signal("spread", SPREAD, "Spread against the others", gap, n, f"Its bonds pay {v:.2f}% over Treasuries, {gap:+.2f} points against the average of our industries"
                             + (f", and {before[ind]:.2f}% a year earlier." if (before or {}).get(ind) else "."),
                             ("Lenders are paid more here. Some of that may be for weaker ratings, so compare bonds with the same rating." if n > 0 else "Little extra is paid here, so other industries may use our money better." if n < 0 else
                              "A spread this far above the rest usually warns of trouble: look for the reason before buying." if gap >= 1.5 else "It pays about what the others pay."),
                             "below -0.75 points: -1; below 0.5: 0; below 1.5: +1; higher: 0 (a warning)", date, source)]
    return out


# ------------------------------------------------------------------------------------------------ targets
def verdict(avg: Optional[float]) -> tuple:
    """(is it smart to add debt here now, colour) from the industry's average score."""
    if avg is None:
        return "Not enough data", ""
    if avg >= 0.25:
        return "Yes, but pick carefully", "green"
    return ("Only its stronger companies", "yellow") if avg > -0.5 else ("Hold off for now", "red")


def target(signals: dict) -> dict:
    """Whole percents of the bonds, adding to 100."""
    most = round(A.INDUSTRY_MAX * 100)
    avg = {i: M.average(signals.get(i) or []) for i in A.INDUSTRIES}
    known = [v for v in avg.values() if v is not None]
    mean = sum(known) / len(known) if known else 0.0
    gap = {i: 0.0 if v is None else (v - mean) * TILT for i, v in avg.items()}
    shrink = min(1.0, TILT / (max(abs(g) for g in gap.values()) or 1.0))         # all in proportion, so they still add to 100
    want = {i: START_SHARE + g * shrink for i, g in gap.items()}
    out = {i: min(int(w), most) for i, w in want.items()}
    while sum(out.values()) < 100:                            # the largest remainders first, never past the maximum
        room = [i for i in out if out[i] < most]
        if not room:
            break
        out[max(room, key=lambda i: (want[i] - out[i], -A.INDUSTRIES.index(i)))] += 1
    return out
