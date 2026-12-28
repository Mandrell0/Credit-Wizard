"""Milestone 10 step b: the income statement and balance sheet from the 10-Ks, and which lines to keep separate
or combine, judged against the team's model.

    collect(readings)                     -> Statements      lines from every 10-K reading, newest filing first
    calls(statements, source)             -> list[Call]      one call per line, with what the model does now

The 10-K lines come from the same AI reading as the segment numbers (engine/segments.py: kinds
"income_statement" and "balance_sheet"), each number checked against its page and quote. The workbook is only read,
never changed.
"""
from __future__ import annotations

import math
import re
import dataclasses
from dataclasses import dataclass, field
from itertools import combinations
from typing import Optional

from . import model_compare as C
from . import model_review as R
from . import projection_ways as W
from . import segments as S

IS, BS = "income_statement", "balance_sheet"
ROLES = ("revenue", "operating_cost", "d_and_a", "one_off", "interest", "other_income", "tax", "discontinued",
         "subtotal", "cash", "receivables", "inventory", "other_current_asset", "ppe", "lease_asset", "goodwill",
         "intangibles", "other_asset", "payables", "accrued", "debt", "lease_liability", "deferred_tax", "pension",
         "other_liability", "equity", "retained_earnings")

# a role guessed from the line's name, when the reading gives none
GUESS = [
    (r"^total|^income from continuing operations|before income tax|^net income|^operating income|gross profit", "subtotal"),
    (r"^revenue|^net sales|^sales(?!( and|,| &) (marketing|general|administrative|distribution)| commissions?\b| "
     r"incentives?\b| expenses?\b)", "revenue"),
    (r"^(\(?(gain|loss)\)?[a-z() ]*) (on|from) [a-z ]*(retirement|repurchase|redemption|modification)[a-z ]* of [a-z ]*"
     r"(debt|notes)", "one_off"),
    (r"^\(?(gain|loss)\)?[a-z() ]* (on|from) (the )?(early )?debt [a-z ]*(refinancing|modification|retirement|repayment|repurchase)",
     "one_off"),                                          # Blue Bird's "Loss on debt refinancing or modification"
    (r"depreciation|amortization", "d_and_a"),
    (r"restructuring|business consolidation|transaction|integration|impairment|litigation|legal matter|environmental|"
     r"(?<!subscriber )(?<!customer )(?<!policy )acquisition(?! of (customers|subscribers))", "one_off"),
    (r"extinguishment|reorganization|bankruptcy|legal settlement|(gains?|loss(?:es)?|\(gain\)|\(gain\) loss)( \(loss\))? on "
     r"(asset sales?\b|(the )?sale of (a )?(business|non-vehicle|assets|capital assets|propert|real estate))|fair value of (public )?warrants", "one_off"),
    (r"^(net )?(\(?gains?\)?|\(?loss(es)?\)?)( ?\(?(gains?|loss(es)?)\)?)?,?( net,?)? (on|from) (the )?"
     r"(sales?|disposals?|dispositions?|divestitures?|deconsolidation)\b[a-z, ]*"
     r"(facilit|hospital|business|subsidiar|deconsolidation)", "one_off"),        # Tenet's $2.9bn from selling hospitals
    (r"interest expense|^(non-?)?vehicle interest", "interest"),
    (r"other income|other expense|other \(income\)", "other_income"),
    (r"income tax", "tax"),
    (r"discontinued", "discontinued"),
    (r"^cash(?!.*(collateral|margin|deposits? (paid|posted)))", "cash"),       # NRG's collateral for its hedges
    (r"\btax(es)?\b[a-z ,]*(receivable|refundable)|refundable [a-z ]*tax", "other_current_asset"),   # not owed by customers
    (r"receivable", "receivables"),
    (r"inventor", "inventory"),
    (r"property|equipment", "ppe"),
    (r"lease assets|right[- ]of[- ]use", "lease_asset"),
    (r"lease liabilit", "lease_liability"),
    (r"goodwill", "goodwill"),
    (r"intangible|trade ?names?|trademarks?|customer relationships", "intangibles"),
    # borrowings that are called "payable": Churchill Downs' $3.1bn of senior notes is its "Notes payable" line
    (r"^(?!.*\b(accounts|trade|vendor|supplier)\b).*\b(notes?|loans?|bonds?|mortgages?|debentures?|borrowings?)"
     r"( and (notes?|loans?|bonds?|mortgages?))? payable", "debt"),
    (r"^(?!.*\b(costs?|fees|issuance|receivable)\b).*(\b(senior|convertible|exchangeable|subordinated|secured|unsecured)\b"
     r"[a-z -]*\bnotes?\b|\bterm loans?\b|\bcredit facilit)", "debt"),
    # owed to the tax office, shareholders, lenders or staff, not to suppliers: no days of cost of sales in them
    (r"^(?!accounts|revenues?).*\b(dividends?|distributions?|tax(es)?|interest|compensation|wages|salaries|payroll)\b[a-z ,]*payable",
     "accrued"),
    (r"payable", "payables"),
    (r"accrued", "accrued"),
    (r"debt|borrowing|notes payable", "debt"),
    (r"deferred tax", "deferred_tax"),
    (r"pension|employee benefit obligation", "pension"),
    (r"retained earnings|accumulated deficit", "retained_earnings"),
    (r"paid-in|common stock|treasury|comprehensive", "equity"),
    (r"current assets", "other_current_asset"),
    (r"long-term assets|other assets", "other_asset"),
    (r"liabilities", "other_liability"),
]

BS_ROLES = {"cash", "receivables", "inventory", "other_current_asset", "ppe", "lease_asset", "goodwill",
            "intangibles", "other_asset", "payables", "accrued", "lease_liability", "pension", "other_liability",
            "equity", "retained_earnings"}

KEEP_ALWAYS = {
    "revenue": "the top line",
    "d_and_a": "needed to get from operating income to EBITDA",
    "interest": "a lender's first question: can the company pay it",
    "tax": "needed for cash flow",
    "cash": "liquidity: the first thing a lender checks",
    "debt": "every kind of debt stays visible for leverage and maturities",
    "lease_liability": "leases count as debt in lease-adjusted leverage",
    "lease_asset": "pairs with the lease liabilities",
    "ppe": "drives capex and depreciation",
    "receivables": "a working-capital driver (days of sales)",
    "payables": "a working-capital driver (days payable)",
    "inventory": "a working-capital driver (days of inventory)",
    "retained_earnings": "links net income to the balance sheet",
    "other_income": "it sits below operating income, apart from the running costs",
}


@dataclass
class Line:
    statement: str               # IS or BS
    item: str
    role: str
    values: dict = field(default_factory=dict)        # {year: value}, the 10-K's units
    sources: dict = field(default_factory=dict)       # {year: (document, page, quote)}
    order: int = 0                                    # position in the statement


@dataclass
class Statements:
    units: str
    years: list
    lines: list
    problems: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    segment_costs: list = field(default_factory=list)     # the costs the 10-K reports by segment (names)

    def of(self, statement: str) -> list:
        return sorted([x for x in self.lines if x.statement == statement], key=lambda x: x.order)


NOT_DA = re.compile(r"(exclud|exclusive)\w* (of )?(items|[a-z, ]*(depreciation|amortization))|before depreciation", re.I)


def role_of(item: str, given: str = "", statement: str = IS) -> str:
    g = (given or "").strip().lower()
    if g in ROLES:
        return g
    if statement == IS and NOT_DA.search(item):
        return "operating_cost"                       # Lamar: "Corporate expenses (exclusive of depreciation ...)"
    for pat, role in GUESS:
        either = role in ("subtotal", "discontinued", "deferred_tax") or (role == "debt" and statement == BS)
        if re.search(pat, item, re.I) and (either or (statement == BS) == (role in BS_ROLES)):
            return role
    return "operating_cost" if statement == IS else "other_asset"


def _name(item: str) -> str:
    """'Retained earnings (accumulated deficit)' and 'Retained earnings' are the same line."""
    return re.sub(r"\s*\((?:accumulated deficit|loss|income|deficit)\)\s*", " ", item).strip()


def _cost_name(name: str, it, rd) -> str:
    """OpenText prints "Customer support" twice, under revenues and under cost of revenues: the second is "Cost of customer
    support", as SEC's data names it, so the cost is not lost in the revenue line."""
    if it.kind != IS or role_of(name, it.role, IS) != "operating_cost":
        return name
    twin = any(o is not it and o.kind == IS and S._key(_name(o.item)) == S._key(name) and role_of(_name(o.item), o.role, IS) == "revenue"
               for o in rd.items)
    return f"Cost of {name[0].lower()}{name[1:]}" if twin and name else name


def collect(readings: list) -> Statements:
    """The statement lines of every reading, the newer filing winning for a year both give."""
    readings = sorted(readings, key=lambda r: max(r.years or [0]), reverse=True)
    lines, problems = [], []
    newest = next((r.units for r in readings if r.units), "")
    for rd in readings:
        times = S.to_units("", "", rd.units, "", newest)     # an older 10-K in thousands, the newest in millions
        prev = {IS: 0.0, BS: 0.0}                 # a line only an older filing has goes after the line before it
        for it in rd.items:
            if it.kind not in (IS, BS) or not it.checked:
                continue
            name = _cost_name(_name(it.item), it, rd)
            ln = next((x for x in lines if x.statement == it.kind and S._key(x.item) == S._key(name)), None)
            if ln is None:
                ln = next((x for x in lines if x.statement == it.kind and x.role == role_of(name, it.role, it.kind)
                           and x.role != "subtotal" and (shared := [y for y in it.values if y in x.values])
                           and any(it.values[y] for y in shared)
                           and all(abs(it.values[y] * times - x.values[y]) < (0.51 if times != 1 else 1e-6) for y in shared)), None)
            if ln is None:
                after = [x.order for x in lines if x.statement == it.kind and x.order > prev[it.kind]]
                nxt = min(after) if after else prev[it.kind] + 2
                ln = Line(it.kind, name, role_of(name, getattr(it, "role", ""), it.kind),
                          order=(prev[it.kind] + nxt) / 2)
                lines.append(ln)
            prev[it.kind] = ln.order
            for y, v in it.values.items():
                src = next((s for s in it.sources if s["check"] in ("found", "other page")
                            and (v in S._numbers(s["quote"]) or abs(v) in S._numbers(s["quote"]))),
                           it.sources[0] if it.sources else {"page": None, "quote": ""})
                v *= times
                if y in ln.values:
                    if abs(ln.values[y] - v) > (0.51 if times != 1 else 1e-6):
                        problems.append(f"{ln.item} for {y} is {ln.values[y]:,.0f} in {ln.sources[y][0]} but "
                                        f"{v:,.0f} in {rd.document}; the newer filing is used.")
                    continue
                ln.values[y] = v
                ln.sources[y] = (rd.document, src.get("page"), src.get("quote", ""))
    st = Statements(next((r.units for r in readings if r.units), ""), sorted({y for x in lines for y in x.values}),
                    lines, problems)
    st.segment_costs = sorted({it.item for rd in readings for it in rd.items if it.kind == "cost" and it.checked
                               and S._key(it.segment) not in (S._key(S.TOTAL), "corporate")})
    _add_up(st)
    return st


def _find(st: Statements, pattern: str, statement: str) -> Optional[Line]:
    return next((x for x in st.of(statement) if re.search(pattern, x.item, re.I)), None)


def _revenue(st: Statements) -> Optional[Line]:
    """Total revenue: the 'Revenue' line, or the total of several revenue lines (a line of its own, or added up)."""
    tot = _find(st, r"^total (net )?(revenues?|sales)\b|^(net )?revenues?, net$", IS)
    if tot is not None:
        return tot
    revs = [x for x in st.of(IS) if x.role == "revenue"]
    if len(revs) > 1:
        vals = {}
        for x in revs:
            for y, v in x.values.items():
                vals[y] = vals.get(y, 0.0) + v
        return Line(IS, "Total revenue", "subtotal", vals)
    return _find(st, r"^revenue|^net sales", IS) or (revs[0] if revs else None)


def _add_up(st: Statements) -> None:
    ta = _find(st, r"^total assets", BS)
    tle = _find(st, r"^total liabilities and (stockholders.? )?equity", BS)
    if ta and tle:
        bad = [y for y in ta.values if y in tle.values and abs(ta.values[y] - tle.values[y]) > 1]
        (st.problems if bad else st.checks).append(
            f"Total assets do not equal liabilities and equity in {', '.join(map(str, bad))}." if bad else
            "Total assets equal total liabilities and equity in every year.")
    rev, oi = _revenue(st), _find(st, r"^operating income", IS)
    if rev and oi:
        costs = [x for x in st.of(IS) if rev.order < x.order < oi.order and x.role != "subtotal"]
        bad = []
        for y in oi.values:
            got = [x.values.get(y, 0) for x in costs]
            if y in rev.values and abs(rev.values[y] - sum(got) - oi.values[y]) > 0.5 * len(costs) + 1:
                bad.append(y)
        (st.problems if bad else st.checks).append(
            f"Revenue less the costs does not give operating income in {', '.join(map(str, bad))}: a line may be "
            "missing." if bad else "Revenue less the costs gives operating income in every year.")


# ------------------------------------------------------------------------------------------------ the model

@dataclass
class Call:
    statement: str
    item: str
    size: str
    behaviour: str
    in_model: str
    call: str
    why: str
    agrees: bool
    source: str = ""


def _model_rows(source, years: set) -> list:
    f, v = R._load(source)
    return C._rows(f, v, years)


def _sections(st: Statements) -> dict:
    """{(statement, item key): section number}: lines between two subtotals are one section (e.g. current assets)."""
    out = {}
    for statement in (IS, BS):
        n = 0
        for x in st.of(statement):
            if x.role == "subtotal":
                n += 1
                continue
            out[(statement, S._key(x.item))] = n
    return out


def _sum_fit(parts: list, row, exact: bool = False) -> Optional[tuple]:
    """(scale, sign) when the row equals the sum of these lines (a line a filing does not show counts as zero), within
    the rounding of the parts, in every year the row and the lines share but at most one in four (a typo in the
    model). Every part must be non-zero in one of those years."""
    years = [y for y in row.values if any(y in p.values for p in parts)]
    if len(years) < 2 or any(not any(p.values.get(y) for y in years) for p in parts):
        return None
    summed = {y: sum(p.values.get(y, 0.0) for p in parts) for y in years}
    if not any(summed.values()):
        return None
    for scale in C.SCALES:
        if max(abs(row.values[y]) for y in years) / scale < 5 * len(parts):
            continue
        for sign in (1, -1):
            ok = [y for y in years if abs(row.values[y] / scale * sign - summed[y]) <= 0.5 * len(parts) + 1e-6]
            if len(ok) >= 2 and len(years) - len(ok) <= (0 if exact else len(years) // 4):
                return scale, sign
    return None


def _match(st: Statements, rows: list) -> dict:
    """{(statement, item key): (state, words, tab, (tab, row))}: each model row matched to one 10-K line ('own'), or to the sum of
    several lines of one section of a statement ('combined'; 'folded' for the big line that small ones were added
    to)."""
    out, taken = {}, set()
    members = {}                            # {(tab, row): [item keys the row adds up]}
    out["__rows__"] = members
    lines = [x for x in st.lines if x.role != "subtotal" and any(x.values.values())]
    combinable = [x for x in lines if x.role not in ("revenue",)]
    fits = []
    for row in rows:
        for ln in lines:
            fit = C._fit(ln.values, row)
            if fit:
                fits.append((len(fit[3]), len(fit[2]), row, ln))
    fits.sort(key=lambda t: (t[0], t[1]), reverse=True)
    for _, _, row, ln in fits:
        key = (ln.statement, S._key(ln.item))
        if (row.sheet, row.row) in taken or key in out:
            continue
        taken.add((row.sheet, row.row))
        members[(row.sheet, row.row)] = [key]
        out[key] = ("own", f"its own row ('{row.sheet}' row {row.row}, {row.label})", row.sheet,
                    (row.sheet, row.row))
    own = {k for k in out if k != "__rows__"}
    sheets = {}
    for k, v in out.items():
        if k == "__rows__":
            continue
        sheets[v[2]] = sheets.get(v[2], 0) + 1
    rows = sorted(rows, key=lambda r: -sheets.get(r.sheet, 0))          # the model's main statement tab first
    sec = _sections(st)
    groups = {}
    for ln in combinable:
        groups.setdefault((ln.statement, sec.get((ln.statement, S._key(ln.item)))), []).append(ln)
    for (statement, _), pool in groups.items():
        # whole roles first (e.g. every one-off together, whatever each filing calls them), then 2-4 lines
        cands = []
        by_role = {}
        for ln in pool:
            by_role.setdefault(ln.role, []).append(ln)
        cands += [grp for grp in by_role.values() if len(grp) >= 2]
        cands += [list(c) for k in (2, 3, 4) for c in combinations(pool, k)]
        sums_of = []
        for c in cands:
            ys = {y for q in c for y in q.values}
            sums_of.append((c, {y: sum(q.values.get(y, 0.0) for q in c) for y in ys}))
        for row in rows:
            if (row.sheet, row.row) in taken:
                continue
            # a quick look at one year first; a line the model already has on its own row only joins a sum that
            # fits every year
            y = max(row.values)
            targets = [abs(row.values[y]) / sc for sc in C.SCALES]
            best = next((c for c, sums in sums_of if y in sums and any(abs(t - abs(sums[y])) <= 0.5 * len(c) + 1e-6
                                                                        for t in targets)
                         and _sum_fit(c, row, exact=any((q.statement, S._key(q.item)) in own for q in c))), None)
            if not best:
                continue
            taken.add((row.sheet, row.row))
            members[(row.sheet, row.row)] = [(q.statement, S._key(q.item)) for q in best]
            year = max(row.values)
            total = sum(abs(p.values.get(year, 0)) for p in best) or 1
            for p in best:
                key = (p.statement, S._key(p.item))
                if key in own or key in out:
                    continue
                others = [q.item for q in best if q is not p]
                if abs(p.values.get(year, 0)) >= 0.8 * total:
                    out[key] = ("folded", f"its own row with small items folded in ('{row.sheet}' row {row.row}, "
                                          f"{row.label})", row.sheet, (row.sheet, row.row))
                else:
                    out[key] = ("combined", f"combined with {', '.join(others[:4])} ('{row.sheet}' row {row.row}, "
                                            f"{row.label})", row.sheet, (row.sheet, row.row))
    return out


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%" if abs(x) >= 0.1 else f"{x * 100:.1f}%"


def calls(st: Statements, source, matched: dict = None) -> list:
    """One call per income statement and balance sheet line (subtotals left out)."""
    if matched is None:
        matched = _match(st, _model_rows(source, set(st.years)))
    rev = _revenue(st)
    ta = _find(st, r"^total assets", BS)
    out = []
    for ln in st.of(IS) + st.of(BS):
        if ln.role == "subtotal":
            continue
        base = rev if ln.statement == IS else ta
        ys = sorted(y for y in ln.values if base and base.values.get(y))
        shares = [ln.values[y] / base.values[y] for y in ys]
        avg = sum(abs(s) for s in shares) / len(shares) if shares else 0
        moved = (max(shares) - min(shares)) * 100 if shares else 0
        what = "revenue" if ln.statement == IS else "total assets"
        size = f"{_pct(avg)} of {what}" if shares else ""
        state, words = matched.get((ln.statement, S._key(ln.item)), ("none", "not in the model"))[:2]
        if not any(ln.values.values()):
            continue
        role = ln.role
        if role == "discontinued":
            split, call_word, why = None, "Leave it out of the projections", "the business is gone"
        elif role in KEEP_ALWAYS:
            split, why = True, KEEP_ALWAYS[role]
        elif role == "one_off":
            split, why = False, ("a one-off: combine with the other one-offs into one \"special items\" line, kept "
                                 "apart from running costs because it is added back to adjusted EBITDA")
        elif role == "goodwill" or role == "intangibles":
            split, why = False, "goodwill and intangibles can be one line: neither drives cash"
        elif role == "equity":
            split, why = False, "equity detail matters little to a lender: one line is enough"
        elif role == "deferred_tax" and avg < 0.05:
            split, why = False, "small, and it does not drive cash: combine with other liabilities or assets"
        elif avg >= 0.05:
            split, why = True, f"big: {_pct(avg)} of {what}"
        elif re.match(r"other\b", ln.item, re.I) and state in ("own", "folded", "combined"):
            split, why = True, f"the catch-all line ({_pct(avg)} of {what}): other small lines go into it"
        elif ln.statement == IS and moved >= 1.0:
            split, why = True, f"small, but its share of revenue moved {moved:.1f} points, so it does not follow revenue"
        else:
            split, why = False, f"small ({_pct(avg)} of {what}): combine with a related line"
        if split is None:
            call, agrees = call_word, state == "none"
            if state != "none":
                call = "Leave it out of the projections (the model has a row for it)"
        elif split:
            call, agrees = (("Keep it separate ✓", True) if state in ("own", "folded") or "catch-all" in why
                            else ("Keep it separate: split it out", False))
        elif state == "own":
            call, agrees = "Could be combined (optional)", False
        elif state in ("combined", "folded"):
            call, agrees = "Combine it ✓", True
        else:
            call, agrees = "Combine it ✓ (no row of its own in the model)", True
        yy = ys
        behaviour = (f"{_pct(shares[0])} in {yy[0]} to {_pct(shares[-1])} in {yy[-1]}" if len(yy) >= 2 else size)
        if role == "revenue" and len(yy) >= 2 and ln.values[yy[0]] > 0:
            cagr = (ln.values[yy[-1]] / ln.values[yy[0]]) ** (1 / (yy[-1] - yy[0])) - 1
            behaviour = f"grew {cagr * 100:.1f}% a year, {yy[0]} to {yy[-1]}"
            size = f"{ln.values[yy[-1]]:,.0f} in {yy[-1]}"
        src = "; ".join(f"{d}, p.{p}: \"{q}\"" for d, p, q in list({v[:2]: v for v in ln.sources.values()}.values())[:2])
        out.append(Call("Income statement" if ln.statement == IS else "Balance sheet", ln.item, size, behaviour,
                        words, call, why, agrees, src))
    return out


# ------------------------------------------------------------------------------------------------ the layout

KEEP, COMBINED, LEAVE = "keep", "combined", "leave out"

# how to project a line, by its role: (the method, in simple terms)
METHODS = {
    "revenue": ("Segment build", "build it by segment in the Segment analysis tab: volume × price where the 10-K "
                                 "gives them, otherwise growth"),
    "operating_cost": ("Grow with revenue", "keep it at its recent share of revenue"),
    "d_and_a": ("Separate schedule", "from the PP&E schedule: depreciation as a share of PP&E or of capex"),
    "one_off": ("Zero it out", "one-offs should not repeat; project zero unless management has announced more"),
    "interest": ("Separate schedule", "from the debt schedule: each piece of debt times its interest rate"),
    "other_income": ("Straight line", "keep it flat at a normal level (often zero)"),
    "tax": ("% of pre-tax profit", "the tax rate times pre-tax profit (management's guided rate if it gives one)"),
    "discontinued": ("Zero it out", "the business is gone"),
    "cash": ("From the cash flow", "last year's cash plus the year's cash flow: the balancing line"),
    "receivables": ("Grow with revenue", "keep the same days of revenue owed by customers"),
    "inventory": ("Grow with COGS", "keep the same days of cost of sales in stock"),
    "payables": ("Grow with COGS", "keep the same days of costs owed to suppliers"),
    "accrued": ("Grow with revenue", "keep it at its recent share of revenue"),
    "other_current_asset": ("Grow with revenue", "keep it at its recent share of revenue"),
    "ppe": ("Separate schedule", "last year plus capex less depreciation"),
    "lease_asset": ("Straight line", "keep it flat unless the company is adding leases"),
    "lease_liability": ("Straight line", "keep it flat unless the company is adding leases"),
    "goodwill": ("Straight line", "keep goodwill flat; intangibles fall by their amortization"),
    "intangibles": ("Straight line", "keep goodwill flat; intangibles fall by their amortization"),
    "other_asset": ("Straight line", "keep it flat"),
    "debt": ("Separate schedule", "the debt schedule: maturities, paydowns and new borrowing"),
    "deferred_tax": ("Straight line", "keep it flat"),
    "pension": ("Straight line", "keep it flat"),
    "other_liability": ("Straight line", "keep it flat"),
    "equity": ("Straight line", "keep it flat; take off share buybacks if the company buys back shares"),
    "retained_earnings": ("Roll forward", "last year plus net income less dividends"),
}

# a new line for lines that are combined but none of them is kept: (name, role)
NEW_LINE = {"one_off": ("Special items", "one_off"),
            "goodwill": ("Goodwill and intangible assets", "goodwill"),
            "intangibles": ("Goodwill and intangible assets", "goodwill"),
            "equity": ("Paid-in capital and other equity", "equity")}


@dataclass
class Group:
    """One line of the statement as the model should have it: a 10-K line kept on its own, or several added together
    (indented under it), or a line to leave out."""
    statement: str
    name: str
    kind: str                        # KEEP, COMBINED or LEAVE
    role: str
    members: list                    # [(Line, Call)], the line it is named after first
    method: str = ""
    how: str = ""
    why: str = ""
    model: str = ""                  # what the model does now
    agrees: bool = True
    notes: dict = field(default_factory=dict)       # {item: what the model does with that line}, for the indented lines
    new_name: bool = False           # a name the 10-K does not use (e.g. "Special items")
    row: Optional[tuple] = None      # (tab, row) of the model's row for this line
    ways: Optional[W.Ways] = None    # the simple and the more accurate way, and which is recommended
    named: bool = False              # the model's row was found by its name: its past numbers are not the 10-K's
    read: Optional[W.Read] = None    # what the model does in its first projected year
    fit: str = ""                    # "best": the model does the recommended thing; "other": the other way

    def values(self) -> dict:
        out = {}
        for ln, _ in self.members:
            for y, v in ln.values.items():
                out[y] = out.get(y, 0.0) + v
        return out


def _method(role: str, name: str, st: Statements, section_current: bool) -> tuple:
    method, how = METHODS.get(role, ("Straight line", "keep it flat"))
    if role in ("payables", "inventory") and not any(re.search(r"cost of (sales|goods|revenue)", x.item, re.I)
                                                     for x in st.of(IS)):
        method, how = "Grow with costs", how.replace("cost of sales", "operating costs").replace(
            "costs owed", "operating costs owed")
    if role in ("other_liability", "other_asset") and section_current:
        method, how = "Grow with revenue", "keep it at its recent share of revenue"
    return method, how[0].upper() + how[1:] + "."


def layout(st: Statements, source) -> list:
    """The income statement and balance sheet as the model should have them, each kept line with the lines to add
    into it, how to project it, and what the model does now."""
    if source is None:                    # no team model (the Full model export): "Other ..." lines are the
        f, v, rows, by_row = None, None, [], {}    # catch-alls that small lines go into, as most models have them
        matched = {(ln.statement, S._key(ln.item)): (("own", "its own row", "", None)
                                                     if re.match(r"other\b", ln.item, re.I) else
                                                     ("none", "not in the model", "", None)) for ln in st.lines}
        matched["__rows__"] = {}
    else:
        f, v = R._load(source)
        rows = C._rows(f, v, set(st.years))
        by_row = {(r.sheet, r.row): r for r in rows}
        matched = _match(st, rows)
    cs = {(c.statement, c.item): c for c in calls(st, source, matched)}
    labels = {(r.sheet, r.row): r.label for r in rows}
    sec = _sections(st)
    groups = []
    for statement, title in ((IS, "Income statement"), (BS, "Balance sheet")):
        lines = [(ln, cs[(title, ln.item)]) for ln in st.of(statement) if (title, ln.item) in cs]
        kept = {S._key(ln.item) for ln, c in lines if c.call.startswith("Keep it separate")}
        state = {S._key(ln.item): matched.get((statement, S._key(ln.item)), ("none", "", "", None)) for ln, _ in lines}
        by_key, out = {}, []

        def section(ln):
            return sec.get((statement, S._key(ln.item)))

        oi_line = next((x for x in st.of(statement) if x.role == "subtotal" and
                        re.match(r"(total )?operating (income|profit|loss)|(income|earnings|loss)( \(loss\))? from "
                                 r"operations|income \(loss\) from operations", x.item, re.I)), None)

        def below_oi(ln):
            """Below operating income (debt extinguishment, other non-operating one-offs)."""
            return ln.order > oi_line.order if oi_line is not None else False

        def current(ln):
            names = [x.item for x in st.of(statement) if x.role == "subtotal"]
            n = section(ln) or 0
            nxt = names[n] if n < len(names) else ""
            return statement == BS and "current" in nxt.lower() and "long" not in nxt.lower()

        ta = next((x for x in st.of(BS) if x.role == "subtotal" and re.match(r"total assets", x.item, re.I)), None)

        def asset(ln):
            """Which side of the balance sheet the line is printed on; its kind where there is no total to tell
            (a deferred tax asset and a deferred tax liability are the same kind)."""
            if ta is not None:
                return ln.order < ta.order
            return ln.role in BS_ROLES - {"payables", "accrued", "lease_liability", "pension", "other_liability"}

        def add(key, name, role, ln, c, kind, new=False):
            if key not in by_key:
                g = Group(statement, name, kind, role, [], new_name=new)
                by_key[key] = g
                out.append(g)
            by_key[key].members.append((ln, c))
            return by_key[key]

        for ln, c in lines:                                   # kept lines and lines to leave out first
            if S._key(ln.item) in kept:
                add(S._key(ln.item), ln.item, ln.role, ln, c, KEEP)
        for ln, c in lines:
            k = S._key(ln.item)
            if k in kept:
                continue
            if c.call.startswith("Leave it out"):
                add(("leave", k), ln.item, ln.role, ln, c, LEAVE)
                continue
            # the line to add it into: the kept line the model already adds it to, then by its kind and section
            parent = None
            st_, _, _, rowkey = state[k]
            if st_ in ("combined", "folded") and rowkey:
                mates = [m for m, _ in lines if state[S._key(m.item)][3] == rowkey]
                big = [m for m in mates if S._key(m.item) in kept]
                if big:
                    parent = max(big, key=lambda m: abs(m.values.get(max(m.values), 0)))
            if parent is None and ln.role == "one_off" and below_oi(ln):
                near = [m for m, _ in lines if m.role == "other_income" and S._key(m.item) in kept]
                near = [m for m in near if not re.search(r"interest income", m.item, re.I)] or \
                    [m for m, _ in lines if S._key(m.item) in kept and below_oi(m) and re.match(r"other\b", m.item, re.I)
                     and m.role in ("operating_cost", "other_income")]
                parent = near[0] if near else None           # (a gain on bought-back debt isn't interest: Transocean)
            if parent is None and ln.role not in NEW_LINE:
                same = [m for m, _ in lines if S._key(m.item) in kept and section(m) == section(ln)
                        and re.match(r"other\b", m.item, re.I)]
                parent = same[0] if same else None
            if parent is not None:
                g = by_key[S._key(parent.item)]
                g.kind = COMBINED
                g.members.append((ln, c))
                continue
            if ln.role in NEW_LINE:
                name, role = NEW_LINE[ln.role]
            elif statement == IS:
                name, role = "Other operating costs", "operating_cost"
            else:
                side = "assets" if asset(ln) else "liabilities"
                name = f"Other {'current' if current(ln) else 'long-term'} {side}"
                role = "other_asset" if side == "assets" else "other_liability"
            g = add(("new", name), name, role, ln, c, COMBINED, new=True)
        # the order of the statement, each line where its first member is
        out.sort(key=lambda g: min(m.order for m, _ in g.members) if g.new_name else g.members[0][0].order)
        for g in out:
            first, c0 = g.members[0]
            g.method, g.how = _method(g.role, g.name, st, current(first))
            if g.kind == LEAVE:
                g.method, g.how = "Zero it out", "The business is gone: project zero."
            g.why = (c0.why if not g.new_name else
                     {"one_off": "one-offs kept apart from running costs, because they are added back to adjusted "
                                 "EBITDA",
                      "goodwill": "neither drives cash, so one line is enough",
                      "equity": "equity detail matters little to a lender: one line is enough"}.get(
                         g.role, "small lines that follow the business: one line is enough"))
            if source is not None:
                _model_status(g, state, labels, matched["__rows__"])
            _ways(g, st, current(first), f, by_row)
            if g.kind == LEAVE and g.row in by_row:           # a row kept for its past years, zero from now on
                later = [y for y in by_row[g.row].cols if y > max(st.years)]
                if later and all(_zero(v, g.row, by_row[g.row].cols[y]) for y in later):
                    g.agrees, g.model = True, f"Its past years only, projected at zero ✓ ('{g.row[0]}' row {g.row[1]}, {labels.get(g.row, '')})"
        groups += out
    if source is not None:
        _by_name(groups, st, f, rows, labels)
    return groups


# ------------------------------------------------------------------------------------------------ rows by name
# A model of a combined company, a restated year or a typing slip has other past numbers than the 10-K, so its rows
# can't be told by their numbers. Their names still say what they are.
_STOP = {"and", "of", "the", "net", "total", "other", "enter", "as", "from", "on", "in", "for", "a", "an", "loss", "gain",
         "expense", "expenses", "cost", "costs", "current", "non", "long", "term", "excluding", "portion", "income"}
# kinds with one row each in a model: the kind alone is enough. The others also need a word in common.
_ONE_ROW = {"revenue", "d_and_a", "interest", "tax", "cash", "receivables", "inventory", "ppe", "goodwill", "intangibles",
            "payables", "deferred_tax", "retained_earnings", "lease_asset", "lease_liability", "pension", "equity"}
_CURRENT = re.compile(r"\bcurrent\b|short[- ]term", re.I)
_LONG = re.compile(r"non[- ]?current|long[- ]term|excluding current|less current|net of current", re.I)
_REVOLVER = re.compile(r"revolv|commercial paper|credit facilit", re.I)


def _zero(values, row: tuple, col) -> bool:
    try:
        v = values[row[0]].cell(row[1], col).value
    except Exception:                                     # noqa: BLE001  (no number there)
        return False
    return v in (None, "") or (isinstance(v, (int, float)) and abs(v) < 0.5)


# ------------------------------------------------------------------------------------------------ one logic for both

def _same_lines(st: Statements, mine: Statements) -> dict:
    """{(statement, item) of st: the line of mine that is the same one}: by name, then by its numbers in every year
    both have (the two can be in different units)."""
    a, b = _revenue(st), _revenue(mine)
    both = [y for y in (a.values if a else {}) if b and b.values.get(y) and a.values[y]]
    if not both:
        return {}
    ratio = abs(a.values[max(both)] / b.values[max(both)])
    k = min((1e-6, 1e-3, 1.0, 1e3, 1e6), key=lambda x: abs(math.log10(ratio / x)))
    if abs(ratio / k - 1) > 0.02:                         # not the same company, or not the same revenue
        return {}
    out, taken = {}, set()

    def fits(x, y):
        ys = [n for n in x.values if n in y.values and (x.values[n] or y.values[n])]
        return bool(ys) and all(abs(abs(x.values[n]) - abs(y.values[n]) * k) <= 0.51 * max(k, 1.0) + 1e-6 for n in ys)

    for by_name in (True, False):
        for x in st.lines:
            if x.role == "subtotal" or (x.statement, x.item) in out:
                continue
            hit = [y for y in mine.lines if y.statement == x.statement and y.role != "subtotal" and id(y) not in taken and
                   (S._key(y.item) == S._key(x.item) if by_name else fits(x, y))]
            if len(hit) > 1:                              # the same number twice: the name that has more in common
                hit.sort(key=lambda y: -len(_words(y.item) & _words(x.item)))
            if hit:
                out[(x.statement, x.item)] = hit[0]
                taken.add(id(hit[0]))
    return out


def follow(groups: list, st: Statements, mine: Statements) -> list:
    """The export's lines (groups, from the statements SEC publishes: st) put together the way the Model Check and
    Consolidations tab recommends from the 10-Ks the person had read (mine), so the model has that tab's consolidations.
    A line the reading doesn't have stays where it was."""
    same = _same_lines(st, mine)
    if not same:
        return groups
    from .sec_statements import sections
    stage = sections(st.of(BS))
    oi = next((x for x in st.of(IS) if x.role == "subtotal" and re.match(r"(total )?operating \(?(income|profit|loss)|"
                                                                          r"\(?(income|earnings|loss)\)?.* from operations",
                                                                          x.item, re.I)), None)

    def place(ln):
        return stage.get(ln.item) if ln.statement == BS else (oi is not None and ln.order > oi.order)

    home = {}                                             # the tab's group of each of its lines
    for n, g in enumerate(layout(mine, None)):
        for m, _ in g.members:
            home[id(m)] = (n, g)
    at = {(m.statement, m.item): n for n, g in enumerate(groups) for m, _ in g.members}
    out = [dataclasses.replace(g, members=list(g.members)) for g in groups]
    call = {(m.statement, m.item): c for g in groups for m, c in g.members}
    lines = {(m.statement, m.item): m for g in groups for m, _ in g.members}
    never = {"revenue", "cash", "debt", "retained_earnings", "ppe", "tax", "interest", "d_and_a", "discontinued"}
    tab = {}                                              # {tab group: [the export's lines in it]}
    for key, y in same.items():
        if key in at and id(y) in home:
            tab.setdefault(home[id(y)][0], []).append(key)

    def leave(key):
        g = out[at[key]]
        g.members = [m for m in g.members if (m[0].statement, m[0].item) != key]

    for n, keys in tab.items():
        theirs = home[id(same[keys[0]])][1]
        keys.sort(key=lambda k_: lines[k_].order)
        if theirs.kind == COMBINED and len(keys) > 1 and not any(lines[k_].role in never for k_ in keys):
            lead = next((k_ for k_ in keys if same[k_] is theirs.members[0][0]), None) or \
                max(keys, key=lambda k_: abs(lines[k_].values.get(max(lines[k_].values), 0.0)))
            t = at[lead]
            for k_ in keys:
                if at[k_] == t or place(lines[k_]) != place(lines[lead]):
                    continue
                leave(k_)
                out[t].members.append((lines[k_], call[k_]))
                at[k_] = t
            if len(out[t].members) > 1 and out[t].kind != COMBINED:
                out[t].kind = COMBINED
                if theirs.new_name:
                    out[t].name, out[t].role, out[t].new_name, out[t].why = theirs.name, theirs.role, True, theirs.why
                    out[t].ways = None
        elif theirs.kind == KEEP and len(keys) == 1 and len(out[at[keys[0]]].members) > 1:
            key, g = keys[0], out[at[keys[0]]]
            if not g.new_name and (g.members[0][0].statement, g.members[0][0].item) == key:
                continue                                  # it already leads its line; the small ones join it
            leave(key)
            ln = lines[key]
            out.append(Group(ln.statement, ln.item, KEEP, ln.role, [(ln, call[key])], why=theirs.why))
            at[key] = len(out) - 1
    out = [g for g in out if g.members]
    names = [x.item for x in st.of(BS) if x.role == "subtotal"]
    sec = _sections(st)
    for g in out:
        if g.ways is None:
            n = sec.get((g.statement, S._key(g.members[0][0].item))) or 0
            nxt = names[n].lower() if g.statement == BS and n < len(names) else ""
            cur = "current" in nxt and "long" not in nxt
            g.method, g.how = _method(g.role, g.name, st, cur)
            _ways(g, st, cur, None, {})
    out.sort(key=lambda g: (g.statement != IS, min(m.order for m, _ in g.members) if g.new_name else g.members[0][0].order))
    return out


def _plain(label: str) -> str:
    return re.sub(r"\(\s*(enter|excluding|current and)[^)]*\)", " ", label, flags=re.I).strip()


def _words(name: str) -> set:
    out = set()
    for w in re.findall(r"[a-z&]+", name.lower().replace("&", " ")):
        if w not in _STOP and len(w) > 2:
            out.add(re.sub(r"(ies|es|s|y|ive|ion|ing)$", "", w)[:9])
    return out


def _name_role(name: str, given: str, statement: str) -> str:
    """The line's kind for matching names: a producer's wells and its accumulated depletion are its PP&E."""
    if statement == BS and re.search(r"accumulated (depletion|depreciation)|propert(y|ies)|wells in progress|"
                                     r"\bPP&E\b|construction in progress", name, re.I):
        return "ppe"
    if statement == BS and (_REVOLVER.search(name) or re.search(r"\bdebt\b|\bnotes?\b(?!.*receivable)", name, re.I)):
        return "debt"
    if statement == IS and re.match(r"(provision for )?(income )?tax(es)?\b", name, re.I):
        return "tax"
    return role_of(name, given, statement)


def _main_rows(rows: list) -> dict:
    """{statement: [rows]} of the tab that holds the model's income statement and balance sheet, in its order; else of
    the tabs that hold one each."""
    best, alone = {IS: [], BS: []}, {IS: [], BS: []}
    for sheet in dict.fromkeys(r.sheet for r in rows):
        mine = [r for r in rows if r.sheet == sheet]

        def first(pat, after=0):
            return next((r.row for r in mine if r.row > after and re.match(pat, _plain(r.label), re.I)), None)

        a = first(r"(total |net )?(operating )?(revenues?|sales)\b(?!.*(growth|%))")
        b = first(r"net (income|loss|earnings)", a) if a else None
        c = first(r"(total )?cash\b", b or 0)
        d = first(r"total (stockholders|shareholders|liabilities and|equity|liabilities &)", c) if c else None
        one = {IS: [r for r in mine if a <= r.row < b] if b else [], BS: [r for r in mine if c <= r.row < d] if d else []}
        alone = {k: max(alone[k], one[k], key=len) for k in alone}
        if b and d:
            got = {IS: [r for r in mine if a <= r.row < b], BS: [r for r in mine if c <= r.row < d]}
            if len(got[IS]) + len(got[BS]) > len(best[IS]) + len(best[BS]):
                best = got
    return best if best[IS] else alone


def _name_score(g: Group, r) -> float:
    """How well the row's name says it is this line; 0: it doesn't."""
    label, first = _plain(r.label), g.members[0][0].item
    if re.match(r"total\b|gross profit|operating (profit|income)|ebit|pre-?tax", label, re.I) and g.role != "revenue":
        return 0.0
    names = [g.name] + ([m.item for m, _ in g.members] if g.new_name else [first])
    role, mine = _name_role(label, "", g.statement), _name_role(first if not g.new_name else g.name, g.role, g.statement)
    shared = max(len(_words(n) & _words(label)) / max(1, min(len(_words(n)), len(_words(label)))) for n in names)
    income = [bool(re.search(r"interest", n, re.I)) and bool(re.search(r"income", n, re.I)) for n in (g.name, label)]
    if income[0] != income[1]:
        return 0.0
    if income[0]:
        return 3.0
    if mine == "debt" or role == "debt":
        if role != mine:
            return 0.0
        rev = [bool(_REVOLVER.search(n)) for n in (g.name, label)]
        cur = [bool(_CURRENT.search(n)) and not _LONG.search(n) for n in (g.name, r.label)]
        return 0.0 if rev[0] != rev[1] or (not rev[0] and cur[0] != cur[1]) else 2.0 + shared
    others = [bool(re.match(r"other\b", n, re.I)) for n in (g.name, label)]
    if all(others):
        cur = [bool(_CURRENT.search(n)) and not _LONG.search(n) for n in (g.name, label)]
        side = ["liabilit" in n.lower() for n in (g.name, label)]
        below = [bool(re.search(r"non[- ]?operating", n, re.I)) for n in (g.name, label)]
        return 4.0 if cur[0] == cur[1] and side[0] == side[1] and below[0] == below[1] else 0.0
    if mine == "revenue" and not re.search(r"revenue|sales", first, re.I):       # "Other operating income"
        return 0.0
    if role == mine and mine in _ONE_ROW:
        return 2.0 + shared
    if g.statement == IS and mine == "operating_cost":
        cogs = [bool(re.search(r"cost of (goods|sales|revenue|service|product)", n, re.I)) for n in (g.name, label)]
        if all(cogs):
            return 3.0
        return 1.0 + shared if shared >= 0.5 and role in ("operating_cost", "one_off") else 0.0
    return 1.0 + shared if shared >= 0.6 and (role == mine or g.statement == BS) else 0.0


def _by_name(groups: list, st: Statements, f, rows: list, labels: dict) -> None:
    """Lines whose past numbers match no row: the row that has their name, so its projection can be read."""
    todo = [g for g in groups if g.kind != LEAVE and g.ways and (g.row is None or g.read is None or not g.read.text)]
    main = _main_rows(rows) if todo else {IS: [], BS: []}
    if not main[IS]:
        return
    taken = {g.row for g in groups if g.row and g not in todo}
    rev = next((g for g in groups if g.role == "revenue"), None)
    scale = _scale(rev, main[IS][0]) if rev else 1.0
    for g in todo:
        ranked = [(s, r) for r in main[g.statement] if (r.sheet, r.row) not in taken for s in [_name_score(g, r)] if s > 0]
        later = [y for y in (ranked and max(ranked, key=lambda x: x[0])[1].cols or {}) if y > max(st.years)]
        if not later:
            continue
        r = max(ranked, key=lambda x: x[0])[1]
        g.row, g.named, g.agrees = (r.sheet, r.row), True, True
        g.read = W.read_projection(f, r.sheet, r.row, r.cols[min(later)])
        g.fit = W.matches(g.read, g.ways)
        g.notes = {}
        g.model = f"Found by its name ('{r.sheet}' row {r.row}, {labels.get(g.row, r.label)})"
        own, y = g.values(), max((y for y in r.values if y in st.years), default=None)
        if y and own.get(y) is not None:
            g.model += f": its {y} is {abs(r.values[y]) * scale:,.0f}, the 10-K's is {abs(own[y]):,.0f}"


def _scale(rev: Group, row) -> float:
    """What turns the model's units into the 10-K's (thousands against millions), judged on revenue."""
    own = rev.values()
    y = max((y for y in row.values if own.get(y) and row.values[y]), default=None)
    if y is None:
        return 1.0
    ratio = abs(own[y] / row.values[y])
    return min((1e-6, 1e-3, 1.0, 1e3, 1e6), key=lambda k: abs(math.log10(ratio / k)))


def _ways(g: Group, st: Statements, current: bool, f, by_row: dict) -> None:
    """How to project the line (simple, more accurate, recommended) and what the model does now."""
    rev = next((x for x in st.of(IS) if x.role == "revenue"), None)
    has_cogs = any(re.search(r"cost of (sales|goods|revenue)", x.item, re.I) for x in st.of(IS))
    leases = [x for x in st.of(BS) if x.role == "lease_asset"] or [x for x in st.of(BS) if x.role == "lease_liability"]
    total = {}
    for x in leases:
        for y, v in x.values.items():
            total[y] = total.get(y, 0.0) + v
    ctx = {"revenue": rev.values if rev else {}, "segment_costs": st.segment_costs, "has_cogs": has_cogs,
           "current": current, "lease_growth": W._growth(total)}
    g.ways = (W.Ways("zero", None, "simple", "The business is gone: project zero.") if g.kind == LEAVE else
              W.ways_for(g.role, g.name, g.values(), ctx))
    if g.ways:
        g.method, g.how = W.WAY[g.ways.best][0], W.WAY[g.ways.best][1][0].upper() + W.WAY[g.ways.best][1][1:] + "."
    r = by_row.get(g.row) if g.row else None
    if r is None or g.kind == LEAVE:
        return
    later = sorted(y for y in r.cols if y > max(st.years))
    if not later:
        return
    g.read = W.read_projection(f, r.sheet, r.row, r.cols[later[0]])
    g.fit = W.matches(g.read, g.ways)


def _model_status(g: Group, state: dict, labels: dict, rows: dict) -> None:
    """What the model does now with this line, and whether that is the suggested way. rows: {(tab, row): [the
    (statement, item key) of each 10-K line the row adds up]}."""
    keys = [S._key(m.item) for m, _ in g.members]
    mine = {(g.statement, k) for k in keys}
    first = state[keys[0]]

    def where(rk):
        return f"'{rk[0]}' row {rk[1]}, {labels.get(rk, '')}"

    g.row = first[3]
    if g.kind == LEAVE:
        g.agrees = first[0] == "none"
        g.model = ("Not in your model ✓" if g.agrees else
                   f"Your model has a row for it: project it as zero ({where(first[3])})")
        return
    if g.kind == KEEP:
        g.agrees = first[0] in ("own", "folded")
        if first[0] == "combined" and "catch-all" in g.why:
            g.agrees, g.model = True, f"Combined with other small lines ✓ ({where(first[3])})"
            return
        g.model = ("Its own row ✓" if g.agrees else
                   "Your model combines it with other lines: keep it separate." if first[0] == "combined" else
                   "Not in your model: add a row.")
        if first[0] != "none":
            g.model += f" ({where(first[3])})"
        return
    whole = next((rk for rk, ks in rows.items() if set(ks) == mine), None)
    if whole:
        g.row = whole
        g.agrees, g.model = True, f"Already one row ✓ ({where(whole)})"
        for k, (m, _) in zip(keys, g.members):
            if state[k][0] == "own" and state[k][3] != whole:
                g.notes[m.item] = f"Also on a row of its own: fine as a memo line ({where(state[k][3])})"
        return
    g.agrees = True
    for k, (m, _) in zip(keys, g.members):
        s_ = state[k]
        inside = s_[3] is not None and set(rows.get(s_[3], [])) <= mine
        if m is g.members[0][0] and not g.new_name:
            ok = s_[0] in ("own", "folded") or (s_[0] == "combined" and inside)
            g.notes[m.item] = "In your model ✓" if ok else "Not in your model: add a row."
        elif s_[0] == "own":
            ok = False
            g.notes[m.item] = f"On its own row: could be added into {g.name}, optional ({where(s_[3])})"
        elif s_[0] in ("combined", "folded"):
            ok = inside
            g.notes[m.item] = (f"Combined in your model ✓ ({where(s_[3])})" if inside else
                               f"Your model adds it to other lines: it belongs in {g.name} ({where(s_[3])})")
        else:
            ok = True
            g.notes[m.item] = "No row of its own in your model ✓"
        g.agrees &= ok
    g.model = "Lines added the suggested way ✓" if g.agrees else "Some lines could be added in: see below."
