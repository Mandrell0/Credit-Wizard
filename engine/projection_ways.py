"""Milestone 10 step d1: how to project each income statement and balance sheet line, the way CREDIT's models do it.

    ways_for(role, name, values, context)   -> Ways      a simple way, a more accurate way, which one is recommended
                                                          and why (from the XPO, SM Energy and 2026 template models)
    read_projection(f, v, sheet, row, col)  -> Read      what the team's model does in its first projected year

Every way has an id, so what the model does can be compared with the recommendation. The workbook is only read.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# id -> (short name, in simple terms)
WAY = {
    "growth": ("Grow at a rate", "last year × (1 + a growth %), from the history or management's guidance"),
    "revenue_build": ("Revenue build", "each segment as volume × price (the Revenue build tab), added up"),
    "pct_revenue": ("% of revenue", "revenue × its recent share of revenue"),
    "gross_margin": ("Through the gross margin", "revenue × (1 − gross margin %)"),
    "cost_build": ("Cost build", "each segment's cost on its own driver (the Cost build tab), added up"),
    "ppe_schedule": ("PP&E schedule", "depreciation as a % of capex (or of last year's PP&E), plus other D&A as a "
                                      "% of revenue"),
    "rate_on_debt": ("Last year's rate × debt", "last year's interest ÷ debt, times this year's debt"),
    "debt_schedule": ("Debt schedule", "average debt × interest rate, each piece of debt on its own (revolver at "
                                       "SOFR + a spread)"),
    "zero": ("Zero it out", "project zero"),
    "flat": ("Hold flat", "the same as last year"),
    "history_avg": ("History average", "held at the average of the past years"),
    "tax_last": ("Last year's tax rate", "pre-tax profit × last year's effective rate"),
    "tax_avg": ("Average tax rate", "pre-tax profit × the 5-year average effective rate (or management's guided "
                                    "rate)"),
    "cash_flow": ("From the cash flow", "last year's cash + the year's net cash flow (the revolver tops it up to a "
                                        "minimum cash balance)"),
    "days_sales": ("Days receivable (DSO)", "revenue × average days of sales outstanding ÷ 365"),
    "days_inventory": ("Days inventory (DIO)", "cost of sales × average days of inventory ÷ 365"),
    "days_payable": ("Days payable (DPO)", "cost of sales × average days payable ÷ 365"),
    "grow_revenue": ("Grow with revenue", "last year × (1 + revenue growth)"),
    "grow_cost": ("Grow with cost of sales", "last year × (1 + cost of sales growth)"),
    "grow_rate": ("Grow at a set rate", "last year × (1 + a fixed %)"),
    "amortize": ("Less amortization", "last year less the year's amortization (from the D&A schedule)"),
    "equity_roll": ("Stock comp less buybacks", "last year + stock-based compensation − share buybacks"),
    "buybacks": ("Buybacks schedule", "share buybacks as a % of net income"),
    "re_roll": ("Retained earnings schedule", "last year + net income − dividends (a payout ratio)"),
}

XPO, SM, TEMPLATE = "the XPO model", "the SM Energy model", "the 2026 CREDIT template"


def _cap(s: str) -> str:
    return s[0].upper() + s[1:]


@dataclass
class Ways:
    simple: str                       # way ids
    accurate: Optional[str]           # None: one way only
    recommended: str                  # "simple" or "accurate"
    why: str

    @property
    def best(self) -> str:
        return self.accurate if self.recommended == "accurate" and self.accurate else self.simple


def _share_moves(values: dict, revenue: dict) -> float:
    """The range of the line's share of revenue over the years, in points."""
    shares = [abs(values[y]) / revenue[y] for y in values if revenue.get(y)]
    return (max(shares) - min(shares)) * 100 if len(shares) >= 2 else 0.0


def _growth(values: dict) -> float:
    ys = sorted(y for y in values if values[y])
    if len(ys) < 2 or values[ys[0]] <= 0 or values[ys[-1]] <= 0:
        return 0.0
    return (values[ys[-1]] / values[ys[0]]) ** (1 / (int(ys[-1]) - int(ys[0]))) - 1


def ways_for(role: str, name: str, values: dict, ctx: dict) -> Optional[Ways]:
    """ctx: revenue {year: value}, segment_costs (names of the costs the 10-K reports by segment), has_cogs."""
    n = name.lower()
    rev = ctx.get("revenue") or {}
    last = max(values, default=None)
    share = abs(values[last]) / rev[last] * 100 if last and rev.get(last) else 0.0
    if role == "revenue":
        return Ways("growth", "revenue_build", "accurate",
                    "Every CREDIT model builds revenue from volume × price: " + XPO + " from shipments, weight and "
                    "price per hundredweight, " + SM + " from production × realized price for oil, gas and NGLs. It "
                    "shows what has to happen for revenue to grow and lets you stress volume and price apart.")
    if role == "operating_cost":
        if re.search(r"selling|general|administrative|research|sg&a|r&d", n):
            return Ways("pct_revenue", "cost_build", "simple",
                        f"{_cap(TEMPLATE)} and {SM} project SG&A and R&D as a share of revenue. It moves "
                        "slowly, so a build adds little.")
        by_segment = any(_close(name, c) for c in ctx.get("segment_costs", ()))
        if by_segment and share >= 10:
            return Ways("pct_revenue", "cost_build", "accurate",
                        f"About {share:.0f}% of revenue, and the 10-K reports it by segment, so it can be built the "
                        f"way {XPO} does (purchased transportation as a share of each segment's revenue, salaries "
                        "from wage inflation and volume less productivity). A cost this big decides the margin.")
        if by_segment:
            return Ways("pct_revenue", "cost_build", "simple",
                        f"Small (about {share:.0f}% of revenue): a share of revenue is close enough, as in "
                        f"{TEMPLATE}.")
        return Ways("pct_revenue", "cost_build", "simple",
                    f"The 10-K does not report it by segment, so there is nothing to build from: hold its recent "
                    f"share of revenue, as {TEMPLATE} and {SM} do.")
    if role == "d_and_a":
        return Ways("pct_revenue", "ppe_schedule", "accurate",
                    "Depreciation follows the assets, not sales. Every CREDIT model takes D&A from the PP&E "
                    "schedule (beginning PP&E + capex − depreciation), so a capex plan flows through to both D&A and "
                    "PP&E.")
    if role == "one_off":
        every_year = len(values) >= 3 and all(abs(v) > 0 for v in values.values())
        if every_year:
            return Ways("zero", "pct_revenue", "accurate",
                        "It has come up every year, so it is not really a one-off: " + XPO + " keeps special items "
                        "at a small share of revenue (0.5%) instead of zero.")
        return Ways("zero", "pct_revenue", "simple",
                    "It does not come up every year: a one-off should not repeat, so project zero unless "
                    "management has announced more.")
    if role == "interest":
        return Ways("rate_on_debt", "debt_schedule", "accurate",
                    "Every CREDIT model has a debt schedule: interest = average debt × each piece's rate, with the "
                    "revolver at SOFR + a spread. It moves with paydowns and new borrowing, which a lender needs.")
    if role == "other_income":
        if "interest income" in n:
            return Ways("flat", "debt_schedule", "accurate",
                        "CREDIT's models earn interest on average cash × a rate, next to the debt schedule.")
        return Ways("flat", "history_avg", "accurate",
                    "One year can be lumpy (pension income, gains). " + XPO + " holds it at the average of the past "
                    "years; " + TEMPLATE + " holds last year.")
    if role == "tax":
        return Ways("tax_last", "tax_avg", "accurate",
                    "One year's rate can be skewed by one-off tax benefits. " + XPO + " uses the 5-year average "
                    "effective rate; " + SM + " uses the guided rate.")
    if role == "discontinued":
        return Ways("zero", None, "simple", "The business is gone.")
    if role == "cash":
        return Ways("cash_flow", None, "simple",
                    "Cash is the balancing line in every CREDIT model: last year + the year's cash flow, with the "
                    "revolver as the plug above a minimum cash balance.")
    if role == "receivables":
        return Ways("grow_revenue", "days_sales", "accurate",
                    "CREDIT's standard: every model (" + XPO + ", " + SM + ", " + TEMPLATE + ") projects "
                    "receivables from days sales outstanding, the average of past years. It shows whether customers "
                    "pay faster or slower, which drives cash flow.")
    if role == "inventory":
        return Ways("grow_cost", "days_inventory", "accurate",
                    "CREDIT's standard: " + TEMPLATE + " projects inventory from days inventory outstanding × cost "
                    "of sales ÷ 365.")
    if role == "payables":
        base = "cost of sales" if ctx.get("has_cogs", True) else "operating costs"
        return Ways("grow_cost", "days_payable", "accurate",
                    f"CREDIT's standard: every model projects payables from days payable outstanding × {base} ÷ "
                    "365, the average of past years.")
    if role in ("accrued", "other_current_asset"):
        return Ways("flat", "grow_revenue", "accurate",
                    "It follows the size of the business: every CREDIT model grows it with revenue.")
    if role == "ppe":
        return Ways("grow_revenue", "ppe_schedule", "accurate",
                    "Every CREDIT model runs a PP&E schedule: last year + capex (a share of revenue) − depreciation.")
    if role in ("lease_asset", "lease_liability"):
        g = ctx.get("lease_growth", _growth(values))
        if g > .03:
            return Ways("flat", "grow_rate", "accurate",
                        f"Leases have grown about {g * 100:.0f}% a year, so {XPO} grows them at a set rate rather "
                        "than holding them flat.")
        return Ways("flat", "grow_rate", "simple",
                    "Leases change in steps when the company signs new ones; with little growth in the past, hold "
                    "them flat (" + TEMPLATE + ").")
    if role == "goodwill":
        return Ways("flat", None, "simple", "Every CREDIT model holds goodwill flat: it only changes with "
                                            "acquisitions or write-downs.")
    if role == "intangibles":
        return Ways("flat", "amortize", "accurate",
                    "Intangibles shrink by their amortization, which CREDIT's models take from the D&A schedule.")
    if role == "other_asset":
        return Ways("flat", "grow_revenue", "accurate",
                    "The formulas of every CREDIT model (" + XPO + ", " + SM + ", " + TEMPLATE + ") grow other "
                    "assets with revenue.")
    if role in ("other_liability", "pension"):
        if role == "pension":
            return Ways("flat", None, "simple", "Pension obligations move with interest rates and plan changes, not "
                                                "with the business: hold them flat.")
        return Ways("flat", "grow_revenue", "accurate",
                    "Every CREDIT model (" + XPO + ", " + SM + ", " + TEMPLATE + ") grows other liabilities with "
                    "revenue.")
    if role == "debt":
        return Ways("debt_schedule", None, "simple",
                    "Every CREDIT model takes debt from the debt schedule: repay last year's current portion, "
                    "maturities, paydowns and new borrowing.")
    if role == "deferred_tax":
        return Ways("flat", "pct_revenue", "accurate",
                    "Every CREDIT model holds deferred taxes at a share of revenue.")
    if role == "equity":
        if "comprehensive" in n:
            return Ways("flat", None, "simple", "Every CREDIT model holds other comprehensive income flat.")
        if "treasury" in n:
            return Ways("flat", "buybacks", "accurate",
                        "CREDIT's models set buybacks as a share of net income; treasury stock grows by them.")
        return Ways("flat", "equity_roll", "accurate",
                    _cap(XPO) + " and " + SM + " add stock-based compensation and take off share buybacks.")
    if role == "retained_earnings":
        return Ways("re_roll", None, "simple",
                    "Every CREDIT model rolls retained earnings forward: last year + net income − dividends.")
    return None


def _close(a: str, b: str) -> bool:
    words = lambda s: {w for w in re.findall(r"[a-z]+", s.lower()) if len(w) > 3}
    wa, wb = words(a), words(b)
    return bool(wa and wb) and len(wa & wb) >= max(1, min(len(wa), len(wb)) // 2)


# ---------------------------------------------------------------- what the model does

@dataclass
class Read:
    way: str                          # a WAY id, "typed" (a typed-in number), "formula" (not recognised) or ""
    text: str                         # in plain words
    fed_by: str = ""                  # another tab the projection comes from (e.g. 'Segment analysis')


SHEET_REF = re.compile(r"(?:'([^']+)'|([A-Za-z][A-Za-z0-9_]*))!\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?")
CELL_REF = re.compile(r"(?<![A-Za-z0-9_!'])\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?(?![A-Za-z0-9_(])")


def _col(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def refs(formula: str, sheet: str) -> list:
    """[(sheet, row, col, row_end, col_end)] for every cell or range the formula points at."""
    text = re.sub(r'"[^"]*"', '""', formula)
    out = []
    for m in SHEET_REF.finditer(text):
        sh = m.group(1) or m.group(2)
        r, c = int(m.group(4)), _col(m.group(3))
        out.append((sh, r, c, int(m.group(6)) if m.group(6) else r, _col(m.group(5)) if m.group(5) else c))
    text = SHEET_REF.sub(" ", text)
    for m in CELL_REF.finditer(text):
        r, c = int(m.group(2)), _col(m.group(1))
        out.append((sheet, r, c, int(m.group(4)) if m.group(4) else r, _col(m.group(3)) if m.group(3) else c))
    return out


def label(ws, row: int) -> str:
    for c in range(1, 8):
        v = ws.cell(row, c).value
        if isinstance(v, str) and v.strip() and not v.startswith("="):
            return v.strip()
    return ""


def _header(ws, row: int) -> str:
    """The schedule a row sits in: the nearest all-capitals title above it."""
    for r in range(row, max(row - 40, 0), -1):
        t = label(ws, r)
        if t and len(t) > 4 and t.upper() == t and re.search(r"[A-Z]{3}", t):
            return t
    return ""


def _own_tab(ws) -> bool:
    """Credit Wizard's Schedules tab (engine/model_schedules.py): the model's own schedules, not a build that feeds a line."""
    return str(ws["C2"].value or "").startswith("Credit Wizard's schedules for")


def _fed_by(f, sheet: str, row: int, col: int, depth: int = 0, seen=None) -> str:
    """Another tab the cell's projection comes from, following the formulas a few steps. Revenue rows are not
    followed (every share of revenue would look fed by the revenue build). A scenario block (OFFSET) is followed to
    the block named like the row."""
    seen = seen if seen is not None else set()
    if depth > 6 or (sheet, row, col) in seen or sheet not in f.sheetnames:
        return ""
    seen.add((sheet, row, col))
    ws = f[sheet]
    if depth and REVENUE.search(label(ws, row)):
        return ""
    v = ws.cell(row, col).value
    if not isinstance(v, str) or not v.startswith("="):
        return ""
    rs = refs(v, sheet)
    for sh, r, c, r2, c2 in rs:
        if sh != sheet and sh in f.sheetnames and not REVENUE.search(label(f[sh], r)) and not _own_tab(f[sh]):
            return sh
    cells = []
    if "OFFSET(" in v.upper():
        name = label(ws, row).lower()
        block = next((r for r in range(row + 1, row + 80) if label(ws, r).lower() == name), None)
        if block:
            cells += [(block + k, col) for k in (1, 2, 3) if "base" in label(ws, block + k).lower()]
    else:
        for sh, r, c, r2, c2 in rs:
            if sh == sheet and r2 - r <= 6:
                cells += [(rr, c) for rr in range(r, r2 + 1) if not (rr == row and c != col)]
    for rr, cc in cells:
        got = _fed_by(f, sheet, rr, cc, depth + 1, seen)
        if got:
            return got
    return ""


REVENUE = re.compile(r"^(total )?(net )?(revenue|sales)s?\b(?!.*(growth|%|change|margin|per\b|share))", re.I)
GROWTH = re.compile(r"growth|% change|change in", re.I)


def read_projection(f, sheet: str, row: int, col: int, depth: int = 0) -> Read:
    """What the model does in a projected year: its formula in plain words, as a WAY id where it is one."""
    if sheet not in f.sheetnames:
        return Read("", "")
    ws = f[sheet]
    v = ws.cell(row, col).value
    if v is None:
        return Read("", "Empty in the projected years")
    if not isinstance(v, str) or not v.startswith("="):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return Read("", "")
        return Read("zero", "Zero (typed in)") if x == 0 else Read("typed", "A typed-in number")
    body = v[1:]
    rs = refs(v, sheet)
    link = SHEET_REF.fullmatch(body.strip())
    if link and depth < 3:                   # a row that only shows another tab's cell: read that cell
        sh, r, c, _, _ = rs[0]
        if sh in f.sheetnames and _own_tab(f[sh]):
            head = _header(f[sh], r)
            way = ("ppe_schedule" if re.search(r"PROPERTY|INTANGIBLE", head) else "debt_schedule" if "DEBT" in head else
                   "re_roll")
            return Read(way, f"From Credit Wizard's schedules ('{sh}' row {r}, {label(f[sh], r)})")
        return read_projection(f, sh, r, c, depth + 1)
    if (depth < 3 and len(rs) > 1 and all(sh != sheet for sh, *_ in rs)
            and not SHEET_REF.sub("", body).strip(" +-")):      # adds up other tabs' cells
        parts = [(sh, r, read_projection(f, sh, r, c, depth + 1)) for sh, r, c, _, _ in rs]
        if len({x.way for _, _, x in parts}) == 1:
            return Read(parts[0][2].way, parts[0][2].text + f" (adds '{parts[0][0]}' rows "
                        + ", ".join(str(r) for _, r, _ in parts) + ")")
        return Read("formula", f"Adds '{parts[0][0]}' rows " + " and ".join(
            f"{r} ({x.text[0].lower() + x.text[1:]})" for _, r, x in parts))
    if not rs:
        return Read("zero", "Zero") if re.fullmatch(r"[\s0.+\-]*", body) else Read("typed", "A typed-in number")
    prev = any(sh == sheet and r == row and c != col for sh, r, c, _, _ in rs)
    others = [(sh, r, c) for sh, r, c, _, _ in rs if not (sh == sheet and r == row)]
    labs = [label(f[sh], r) if sh in f.sheetnames else "" for sh, r, c in others]
    joined = " | ".join(labs).lower()
    fed = _fed_by(f, sheet, row, col)

    def where(i=0):
        sh, r, _ = others[i]
        return f"'{sh}' row {r}" + (f", {labs[i]}" if labs[i] else "")

    if re.search(r"\b36[05]\b", body):
        if re.search(r"receivable|sales outstanding|\bdso\b", joined):
            return Read("days_sales", "Days receivable × revenue ÷ 365")
        if re.search(r"inventor|\bdio\b", joined):
            return Read("days_inventory", "Days inventory × cost of sales ÷ 365")
        if re.search(r"payable|\bdpo\b", joined):
            return Read("days_payable", "Days payable × cost of sales ÷ 365")
        return Read("days_sales", "Days × a driver ÷ 365")
    if "AVERAGE(" in body.upper() and any(sh == sheet and r == row and r2 == row and c2 > c
                                          for sh, r, c, r2, c2 in rs):
        grown = re.search(r"\*\s*1\.(\d+)", body)
        return Read("history_avg", "Average of past years" + (f", grown {int(grown.group(1)) / 10 ** (len(grown.group(1)) - 2):g}%"
                                                              if grown else ""))
    if prev and not others and re.fullmatch(r"\s*\$?[A-Z]{1,3}\$?\d+\s*", body):
        return Read("flat", "Held flat")
    if prev and re.search(r"net change|change in cash", joined):
        return Read("cash_flow", "Last year + the year's cash flow")
    if prev and re.search(r"stock[- ]based|repurchase|buyback", joined):
        return Read("equity_roll", "Last year + stock comp − buybacks")
    if prev and not others and re.search(r"\(\s*1\s*\+", body):
        return Read("grow_rate", "Grows at a set rate")
    if prev and others:
        if GROWTH.search(joined):
            if re.search(r"revenue|sales", joined):
                if REVENUE.search(label(ws, row)):
                    return (Read("revenue_build", f"Grows at the rate from the '{fed}' tab", fed) if fed else
                            Read("growth", "Grows at a rate (" + where() + ")"))
                return Read("grow_revenue", "Grows with revenue")
            if re.search(r"cost", joined):
                return Read("grow_cost", "Grows with cost of sales")
            return Read("grow_rate", "Grows at a rate (" + where() + ")")
        if re.search(r"\$[A-Z]+\$\d+", body):
            return Read("grow_rate", "Grows at a set rate")
        if re.search(r"amortiz", joined):
            return Read("amortize", "Last year less amortization")
    rev_ref = [i for i, x in enumerate(labs) if REVENUE.search(x)]
    if re.search(r"tax rate|effective tax|\btax\b", joined) and re.search(r"pre-?tax", joined):
        return Read("tax_avg", "Tax rate × pre-tax profit")
    if rev_ref and re.search(r"gross profit|margin", joined):
        return Read("gross_margin", "Revenue less gross profit (gross margin)")
    if rev_ref and len(others) >= 2:
        if fed:
            return Read("cost_build", f"A share of revenue set in the '{fed}' tab", fed)
        return Read("pct_revenue", "A share of revenue")
    if len(others) == 1 or len({r for _, r, _ in others}) == 1:
        sh, r, c = others[0]
        ws2 = f[sh] if sh in f.sheetnames else ws
        head, lab = _header(ws2, r).lower(), (labs[0] or "").lower()
        text = f"From the schedule ({where()})"
        if re.search(r"depreciation|amortiz|property|pp&e", head + " " + lab):
            return Read("ppe_schedule", "From the PP&E / D&A schedule" + f" ({where()})")
        if re.search(r"retained", head):
            return Read("re_roll", "From the retained earnings schedule" + f" ({where()})")
        if re.search(r"repurchase|buyback", head + " " + lab):
            return Read("buybacks", "From the buybacks schedule" + f" ({where()})")
        if re.search(r"interest|debt|revolver|commercial paper", head + " " + lab):
            return Read("debt_schedule", "From the debt schedule" + f" ({where()})")
        if fed:
            return Read("formula", f"From the '{fed}' tab", fed)
        return Read("formula", text)
    if re.search(r"on property owned at the end of", joined):            # Credit Wizard's own depreciation (engine/model_schedules.py)
        return Read("ppe_schedule", "Today's property and each year's capex wear out over their own lives")
    if labs and all(re.search(r"depreciation|amortiz|\bd&a\b", x, re.I) for x in labs):      # its part of the year's total
        return Read("ppe_schedule", "From the PP&E / D&A schedule" + f" ({where()})")
    if fed:
        return Read("formula", f"A formula fed by the '{fed}' tab", fed)
    return Read("formula", "A formula")


def matches(read: Read, ways: Ways) -> str:
    """'best' when the model does the recommended thing, 'other' when it does the other of the two ways, '' else."""
    if not read.way or not ways:
        return ""
    same = {"tax_avg": {"tax_avg", "tax_last"}, "tax_last": {"tax_avg", "tax_last"},
            "pct_revenue": {"pct_revenue", "gross_margin"}, "gross_margin": {"pct_revenue", "gross_margin"},
            "growth": {"growth"}, "flat": {"flat", "zero"}}

    def eq(a, b):
        return a == b or b in same.get(a, set())

    if eq(ways.best, read.way):
        return "best"
    other = ways.simple if ways.best != ways.simple else ways.accurate
    if other and eq(other, read.way):
        return "other"
    return ""
