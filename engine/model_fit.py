"""The Full model export, fitted to the company: CREDIT's template with its own lines.

The template's Financial model input tab has the same lines for every company (cost of sales, SG&A, R&D, ...). Here
the income statement and balance sheet have the company's own lines instead: the lines of its 10-K, kept separate or
combined by the same rules as the Model Check and Consolidations tab (engine/statements.py), each projected the way
that tab recommends (engine/projection_ways.py). The template's schedules stay (PP&E, D&A, retained earnings, share
repurchases, deferred tax, revolver, interest, scenarios, sensitivity), as do its Output, Adjusted EBITDA and
Projection Explanations tabs. The cash flow statement is worked out from the balance sheet: every balance sheet line
has its place in it, so a new line on the balance sheet changes the cash flow, and the balance sheet balances in
every projected year by construction.

    build(b, got, groups, a=None, c=None) -> Fitted        the plan: rows, inputs and the reasons
    workbook(fitted) -> bytes                              the .xlsx

Notes (Excel's cell notes) are only on lines the template does not have and on schedules that differ from it: what
the line is and why it is there.
"""
from __future__ import annotations

import io
import re
from copy import copy
import statistics
from dataclasses import dataclass, field
from typing import Callable, Optional

import openpyxl
from openpyxl.comments import Comment
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.styles import Border, Font, Side
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.formula import DataTableFormula

from . import line_help
from . import model_build as MB
from . import projection_ways as W
from . import statements as T

IN = MB.IN
PROJ = MB.PROJ
LTM = MB.LTM
MONEY, PCT, DAYS = MB.MONEY, MB.PCT, MB.DAYS
BLUE = MB.BLUE
THIN = Side(style="thin")
AUTHOR = "Credit Wizard"
CASES = ("Best case", "Base case", "Weak case")
REV_STEP = 0.025                     # the template's best / weak case steps
COST_STEP = 0.01
TAX_STEP = 0.01

# the template's own lines: no note for these (a combined line gets one, listing what is in it)
TEMPLATE_LINES = re.compile(
    r"^((total |net )?(revenues?|sales)|cost of (sales|goods|revenues?|products|services)|research|selling, general|"
    r"sg&a|interest (income|expense)|other (income|expense)|income tax|provision for income tax|(income )?tax(es)? "
    r"(provision|expense)|cash|accounts receivable|receivables|inventor|other current assets|property|"
    r"deferred (income )?tax|other (non-?current|long-term) (assets|liabilities)|accounts payable|short-term "
    r"(debt|borrowings)|current (portion|maturities)|other current liabilities|deferred revenue|revolv|commercial "
    r"paper|long-term debt|common stock|treasury|retained earnings|(accumulated )?other comprehensive)", re.I)
ACCUM = re.compile(r"accumulated (depreciation|depletion|amortization)|less accumulated", re.I)
NETLINE = re.compile(r",\s*net\b|\bnet of\b|\bnet\s*$", re.I)
REVOLVER = re.compile(r"revolv|line of credit|credit facilit|commercial paper", re.I)
COGS = re.compile(r"cost of (sales|goods|revenues?|products|services|rental|equipment|operations)|cost of [a-z ]+ "
                  r"(sales|revenues?)", re.I)


# ------------------------------------------------------------------------------------------------------ the plan
@dataclass
class Item:
    """One line of the fitted income statement or balance sheet."""
    key: str
    name: str
    role: str
    kind: str                         # the statement's part: rev, cogs, cost, da, special, below, tax, disc,
    #                                   ca, nca, cl, ncl, eq
    hist: dict                        # {column: value, $000s, template signs}
    ltm: Optional[float]
    way: str                          # how it is projected (a projection_ways.WAY id)
    group: Optional[T.Group] = None
    note: str = ""
    why: str = ""                     # for the Projection Explanations tab
    value: object = None              # the input the way needs (share, days, rate, ...)
    weight: float = 1.0               # its share of a schedule's total (several PP&E or debt lines)
    tag: str = ""                     # cf: "wc", "other", "ppe", "gwi", "debt", "revolver", "re", "equity", "dt",
    #                                   "cash"


@dataclass
class Fitted:
    b: MB.Build
    got: object
    groups: list
    a: object = None
    c: object = None
    cols: list = field(default_factory=list)
    is_items: list = field(default_factory=list)
    bs_items: list = field(default_factory=list)
    has_gp: bool = False
    inputs: dict = field(default_factory=dict)       # key -> (values [5], why)
    checks: list = field(default_factory=list)       # (ok, text)
    notes: list = field(default_factory=list)        # app notes (not in Excel)
    cost_map: dict = field(default_factory=dict)     # item key -> ([build items], uncovered share)
    disposal: Optional[tuple] = None                 # (sales revenue item, its cost item): used equipment sold
    fleet_keys: list = field(default_factory=list)   # the fleet's PP&E lines, when vehicle debt follows the fleet
    fleet_debt: list = field(default_factory=list)
    bs_cols: set = field(default_factory=set)
    ppe_ratio: float = 0.0                           # accumulated depreciation ÷ gross PP&E, last year
    ppe_gshare: float = 1.0                          # gross + accumulated lines' share of all PP&E
    net_capex: bool = False                          # capex less the money from selling used vehicles / equipment
    ltm_ok: bool = True                              # the LTM column ties out to the 10-Qs (else left blank)
    cost_fallback: dict = field(default_factory=dict)  # {model line key: [Cost build items put there by default]}
    judgment: list = field(default_factory=list)     # [(title, what to check)], most important first
    stack: object = None                             # engine/debt_stack.Stack, or None
    debt: dict = field(default_factory=dict)         # the debt plan: instruments, refinancing yield... (_debt_plan)


def _yr(f: Fitted) -> dict:
    return {c: int(e[:4]) for c, e in zip(f.cols, f.b.years)}


def _median(xs: list) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def _pct(x: Optional[float], d: int = 1) -> str:
    return "n.a." if x is None else f"{x * 100:.{d}f}%"


def _group_hist(f: Fitted, g: T.Group) -> tuple:
    """({column: value} in the template's signs, the last twelve months or None)."""
    yr = _yr(f)
    out = {}
    for c in f.cols:
        y = yr[c]
        vals = [(ln, ln.values.get(y)) for ln, _ in g.members]
        if all(v is None for _, v in vals):
            continue
        out[c] = sum((v or 0.0) * f.got.signs.get((g.statement, ln.item), 1) for ln, v in vals)
    ltm, last = 0.0, yr[f.cols[-1]]
    for ln, _ in g.members:
        v = f.got.ltm.get((g.statement, ln.item))
        if v is None:
            if abs(ln.values.get(last) or 0.0) > 0.5:
                ltm = None
                break
            continue
        ltm += v * f.got.signs.get((g.statement, ln.item), 1)
    return out, ltm


def build(b: MB.Build, got, groups: list, a=None, c=None, stack=None) -> Fitted:
    """stack: engine/debt_stack.Stack (the 10-K's debt, instrument by instrument) or None."""
    f = Fitted(b, got, groups, a, c, cols=MB._cols(b.years))
    f.stack = stack
    _cash_history(f)
    st = got.statements
    order = {(ln.statement, ln.item): ln.order for ln in st.lines}
    subs = [x for x in st.of(T.IS) if x.role == "subtotal"]
    oi = next((x for x in subs if re.match(r"(total )?operating (income|profit|loss)|(income|earnings|loss)"
                                            r"( \(loss\))? from operations|income \(loss\) from operations",
                                            x.item, re.I)), None)
    gp = next((x for x in subs if re.match(r"gross (profit|margin)", x.item, re.I)), None)
    stage = _bs_stages(st)
    used = set()
    for g in groups:
        first = g.members[0][0]
        hist, ltm = _group_hist(f, g)
        if not hist:
            continue
        key = f"{'is' if g.statement == T.IS else 'bs'}{len(used)}"
        used.add(key)
        way = g.ways.best if g.ways else "flat"
        if g.statement == T.IS:
            pos = order[(T.IS, first.item)]
            above = (pos < oi.order) if oi else g.role not in ("interest", "other_income", "tax", "discontinued")
            if g.kind == T.LEAVE or g.role == "discontinued":
                kind = "disc"
            elif g.role == "revenue":
                kind = "rev"
            elif g.role == "tax":
                kind = "tax"
            elif not above:
                kind = "below"
            elif g.role == "d_and_a":
                kind = "da"
            elif g.role == "one_off":
                kind = "special"
            elif gp is not None and pos < gp.order:
                kind = "cogs"
            else:
                kind = "cost"
            it = Item(key, g.name, g.role, kind, hist, ltm, way, g)
            f.is_items.append(it)
        else:
            kind = stage.get(first.item, "nca")
            if g.kind == T.LEAVE or g.role == "discontinued":
                way = "zero"
            it = Item(key, g.name, g.role, kind, hist, ltm, way, g)
            f.bs_items.append(it)
    f.has_gp = gp is not None and any(i.kind == "cogs" for i in f.is_items)
    f.ltm_ok = bool(f.got.ltm)
    if not f.ltm_ok:                                 # the 10-Qs can't give an accurate LTM: no LTM anywhere
        for i in f.is_items + f.bs_items:
            i.ltm = None
        f.b.hist = {k: {c: v for c, v in d.items() if c != LTM} if isinstance(d, dict) else d
                    for k, d in f.b.hist.items()}
    _rounding(f)
    _fit_is(f)
    _interest_split(f)
    _fit_bs(f)
    _map_costs(f)
    _disposals(f)
    _fleet(f)
    _bs_columns(f)
    _debt_plan(f)
    _notes(f)
    _check(f)
    return f


def _cash_history(f: Fitted) -> None:
    """The actual years' operating, investing and financing cash flows and capex, from the 10-Ks' cash flow
    statements where they show them (the XBRL facts miss some capex: URI's rental equipment purchases)."""
    b = f.b
    b.hist = dict(b.hist)
    yr = _yr(f)
    f.net_capex = False
    for key, sign in (("cfo", 1), ("cfi", 1), ("cff", 1), ("capex", -1)):
        page = f.got.cf.get(key, {})
        if not page:
            continue
        new = dict(b.hist.get(key, {}))
        for c in f.cols:
            if yr[c] in page:
                new[c] = sign * page[yr[c]]
        b.hist[key] = new
    sales, capex = f.got.cf.get("asset_sales", {}), f.got.cf.get("capex", {})
    ly = yr[f.cols[-1]]
    fleet = any(SOLD_REV.search(i.item) for i in f.got.statements.of(T.IS))
    if not fleet and sales.get(ly) and capex.get(ly) and sales[ly] > 0.2 * -capex[ly]:
        f.net_capex = True                               # a fleet company (Hertz) sells its used vehicles every year
        b.hist["capex"] = {c: v - sales.get(yr[c], 0.0) if c in f.cols else v for c, v in b.hist["capex"].items()}


SOLD_REV = re.compile(r"sales? of (rental|used|leased|fleet|off-lease) (equipment|vehicles|assets)|"
                      r"(rental|used) equipment sales", re.I)
SOLD_COST = re.compile(r"cost of (sales of )?(rental|used|leased|fleet|off-lease) (equipment|vehicles|assets)|"
                       r"cost of (rental|used) equipment sales", re.I)


def _disposals(f: Fitted) -> None:
    """A company that sells its used rental fleet (URI) shows the sales as revenue and the fleet's book value as a
    cost. That cost is not cash: it is PP&E leaving the balance sheet. The PP&E schedule takes it off, and the cash
    flow shows the sales as investing cash (as the 10-K does), not operating."""
    rev = next((i for i in f.is_items if i.kind == "rev" and SOLD_REV.search(i.name)), None)
    cost = next((i for i in f.is_items if i.kind in ("cogs", "cost") and i.group and
                 any(SOLD_COST.search(m.item) for m, _ in i.group.members)), None)
    if rev is None or cost is None or not any(x.tag == "ppe" for x in f.bs_items):
        return
    if len(cost.group.members) > 1:
        return                                           # the cost is mixed with other costs: no clean split
    f.disposal = (rev, cost)
    share = _median([-cost.hist[c] / rev.hist[c] for c in f.cols[-3:] if rev.hist.get(c) and c in cost.hist])
    cost.way, cost.value = "pct_sales", share or 0.0
    cost.why = (f"the book value of the equipment sold, held at the middle of {_span(f)}'s share of those sales "
                f"({_pct(share)}): what is left is the gain on the sales")
    cost.note = (line_help.explain(cost.name, cost.role) + " This is the book value of the used equipment the company "
                 "sold: not cash, but equipment leaving PP&E. The PP&E schedule takes it off, and the cash flow adds "
                 "it back. Projection: " + cost.why[0].upper() + cost.why[1:] + ".")


FLEET = re.compile(r"vehicle|fleet|rental equipment|aircraft|railcar", re.I)
NOT_FLEET = re.compile(r"non-?\s?(vehicle|fleet)|^(other )?property(,| and| plant)|^other property", re.I)


def _fleet(f: Fitted) -> None:
    """A company whose fleet is paid for with its own debt (Hertz: asset-backed vehicle debt) borrows more as the
    fleet grows. That debt is held at its share of the fleet's book value, and its interest at last year's rate on
    it; the other debt stays in the template's debt schedule."""
    last = f.cols[-1]
    fleet = [x for x in f.bs_items if x.tag == "ppe" and not NOT_FLEET.search(x.name)]
    debt = [x for x in f.bs_items if x.tag == "debt" and FLEET.search(x.name) and not NOT_FLEET.search(x.name)]
    if not debt or not any(FLEET.search(x.name) for x in fleet):
        return
    net = sum(x.hist.get(last, 0.0) for x in fleet)
    if net <= 0:
        return
    f.fleet_keys = [x.key for x in fleet]
    for x in debt:
        x.tag, x.way = "fdebt", "fleet_debt"
        x.value = x.hist.get(last, 0.0) / net
        x.why = (f"held at {_pct(x.value)} of the fleet's book value, its {f.b.last_year} share: the company borrows "
                 "against its vehicles, so this debt grows and shrinks with the fleet")
        x.note = (line_help.explain(x.name, "debt") + " Debt secured by the vehicles themselves (asset-backed): it "
                  "rises and falls with the fleet. Changed from the template's debt schedule: it is held at its share "
                  "of the fleet's book value, and the debt schedule below covers the company's other debt.")
    rest = [x for x in f.bs_items if x.tag == "debt"]
    for kind_ncl in (True, False):
        grp = [x for x in rest if (x.kind == "ncl") == kind_ncl]
        tot = sum(x.hist.get(last, 0.0) for x in grp)
        for x in grp:
            x.weight = x.hist.get(last, 0.0) / tot if tot else 1.0 / len(grp)
            x.why = re.sub(r" \([\d.]+% of it, its share in \d{4}\)", "" if len(grp) == 1 else
                           f" ({_pct(x.weight)} of it, its share in {f.b.last_year})", x.why or "")
    ints = [i for i in f.is_items if i.way == "debt_schedule"]
    fi = next((i for i in ints if FLEET.search(i.name) and not NOT_FLEET.search(i.name)), None)
    if fi is None:
        return
    prev = f.cols[-2]
    avg = sum((x.hist.get(last, 0.0) + x.hist.get(prev, x.hist.get(last, 0.0))) / 2 for x in debt)
    fi.way, fi.value = "fleet_interest", (-fi.hist.get(last, 0.0) / avg) if avg else 0.06
    fi.why = (f"last year's rate on the vehicle debt ({_pct(fi.value, 2)}: {f.b.last_year} vehicle interest ÷ the "
              "average vehicle debt) times this year's average vehicle debt")
    fi.note = (line_help.explain(fi.name, "interest") + " Interest on the debt secured by the vehicles. Changed from "
               "the template: it is worked out from the vehicle debt and its own rate, apart from the debt schedule.")
    f.fleet_debt = [x.key for x in debt]
    _interest_split(f)


def _bs_columns(f: Fitted) -> None:
    """Actual years whose balance sheet the 10-Ks give in full (the first year sometimes isn't: only a line or two
    from an older 10-K). A year that isn't keeps no balance sheet, and the cash flow starts after it."""
    ta = next((x for x in f.got.statements.of(T.BS) if x.role == "subtotal" and re.match(r"total assets", x.item,
                                                                                         re.I)), None)
    yr = _yr(f)
    f.bs_cols = {c for c in f.cols if ta is None or yr[c] in ta.values}
    for i in f.bs_items:
        for c in f.cols:
            if c not in f.bs_cols:
                i.hist.pop(c, None)


def _rounding(f: Fitted) -> None:
    """A 10-K in millions rounds every line, so its lines can add up to a million or two less or more than the
    totals it reports. That rounding goes into an 'other' line (assets: other assets; equity: paid-in capital or
    other equity; liabilities: other liabilities) so the model's balance sheet balances to the reported totals."""
    st = f.got.statements
    subs = [x for x in st.of(T.BS) if x.role == "subtotal"]

    def find(pat):
        return next((x for x in subs if re.match(pat, x.item, re.I)), None)

    ta = find(r"total assets")
    tle = find(r"total liabilities(,)? (and|&)")
    te = find(r"total (stockholders|shareholders|equity)|total [a-z.,' ]*equity$") or \
        next((x for x in subs if re.search(r"equity$", x.item, re.I) and x is not tle), None)
    yr = _yr(f)

    def pick(kinds, prefer):
        xs = [i for i in f.bs_items if i.kind in kinds and i.tag not in ("cash", "re", "revolver")]
        for pat in prefer:
            hit = next((i for i in xs if re.search(pat, i.name, re.I)), None)
            if hit:
                return hit
        return max(xs, key=lambda i: abs(i.hist.get(f.cols[-1], 0.0)), default=None)

    def fix(item, total, kinds):
        if item is None or total is None:
            return
        for c in f.cols:
            if yr[c] not in total.values or c not in item.hist:
                continue
            have = sum(i.hist.get(c, 0.0) for i in f.bs_items if i.kind in kinds)
            gap = total.values[yr[c]] - have
            if 0 < abs(gap) <= max(5000, 0.001 * abs(total.values[yr[c]])):
                item.hist[c] += gap
                f.notes.append(f"{f.b.years[f.cols.index(c)][:4]}: {gap / 1000:+,.0f}mm of the 10-K's rounding put "
                               f"into {item.name}")

    fix(pick(("nca", "ca"), [r"^other (long|non)", r"^other"]), ta, ("ca", "nca"))
    eq = pick(("eq",), [r"paid-in|other equity"])
    fix(eq, te, ("eq",))
    if tle is not None:
        fix(pick(("ncl", "cl"), [r"^other (long|non)", r"^other"]), tle, ("cl", "ncl", "eq"))
    # the latest quarter: a combined line with a piece the 10-Q doesn't show starts from last year's value, and
    # the gap to the 10-Q's totals goes into it (or, if none, the same 'other' lines)
    if not f.ltm_ok:
        return
    lt = f.got.ltm
    last = f.cols[-1]
    filled = []
    for i in f.bs_items:
        if i.ltm is None and i.tag not in ("cash", "revolver"):
            i.ltm = i.hist.get(last, 0.0)
            filled.append(i)

    def fix_ltm(kinds, total, prefer):
        tv = lt.get((T.BS, total.item)) if total is not None else None
        if tv is None:
            return
        have = sum(i.ltm or 0.0 for i in f.bs_items if i.kind in kinds)
        gap = tv - have
        if abs(gap) < 0.5:
            return
        tgt = next((i for i in filled if i.kind in kinds and i.kind in prefer), None) or \
            next((i for i in filled if i.kind in kinds), None)
        if tgt is None and abs(gap) <= max(5000, 0.001 * abs(tv)):
            tgt = pick(prefer, [r"^other (long|non)", r"^other", r"paid-in|other equity"])
        if tgt is not None:
            tgt.ltm = (tgt.ltm or 0.0) + gap

    fix_ltm(("ca", "nca"), ta, ("nca", "ca"))
    if te is not None and lt.get((T.BS, te.item)) is not None:
        fix_ltm(("eq",), te, ("eq",))
    if tle is not None:
        fix_ltm(("cl", "ncl", "eq"), tle, ("ncl", "cl", "eq"))


def _bs_stages(st: T.Statements) -> dict:
    from .sec_statements import sections
    return sections(st.of(T.BS))


def _rev(f: Fitted) -> dict:
    out = {}
    for i in f.is_items:
        if i.kind == "rev":
            for c, v in i.hist.items():
                out[c] = out.get(c, 0.0) + v
    return out


def _span(f: Fitted, n: int = 3) -> str:
    cs = f.cols[-n:]
    return f"{int(f.b.years[f.cols.index(cs[0])][:4])}-{f.b.last_year}"


def _fit_is(f: Fitted) -> None:
    rev = _rev(f)
    last3 = f.cols[-3:]
    yrs = _span(f)
    for i in f.is_items:
        g = i.group
        if i.kind == "rev":
            i.way = "revenue_build" if f.b.rev_build is not None else "growth"
            continue
        if i.role == "d_and_a" and i.kind in ("cogs", "cost", "da"):
            i.way = "ppe_schedule"
            continue
        if i.kind in ("cogs", "cost") and re.search(r"derivative|hedg|warrant|fair value", i.name, re.I):
            i.way, i.value = "zero", 0.0
            i.why = ("gains and losses on hedges depend on future oil and gas prices and are mostly not cash yet: "
                     "zero, the usual credit-model treatment")
            continue
        if i.kind in ("cogs", "cost"):
            share = _median([-i.hist[c] / rev[c] for c in last3 if c in i.hist and rev.get(c)])
            i.way, i.value = "pct_revenue", share or 0.0
            i.why = f"held at the middle of {yrs}'s share of revenue, {_pct(share)}"
            continue
        if i.kind == "da":
            i.way = "ppe_schedule"
            continue
        if i.kind == "special":
            shares3 = [-i.hist[c] / rev[c] for c in last3 if c in i.hist and rev.get(c)]
            if g.ways and g.ways.best == "pct_revenue" and len(shares3) == 3 and all(x > 0 for x in shares3):
                share = _median(shares3)
                i.way, i.value = "pct_revenue", max(share or 0.0, 0.0)
                i.why = (f"they came up every year, so they are kept at the middle of {yrs}'s share of revenue "
                         f"({_pct(i.value)}) instead of zero; Adj. EBITDA adds them back, so it is not affected")
            else:
                i.way, i.value = "zero", 0.0
                i.why = "one-offs should not repeat: zero unless management has announced more"
            continue
        if i.kind == "below":
            if g.role == "interest":
                i.way = "debt_schedule"
            elif re.search(r"interest income", i.name, re.I):
                i.way = "cash_interest"
            elif g.role == "one_off":
                i.way, i.value, i.why = "zero", 0.0, "a one-off below operating profit: zero"
            elif g.ways and g.ways.best == "history_avg":
                avg = sum(i.hist.values()) / len(i.hist)
                i.way, i.value = "history_avg", avg
                i.why = (f"held at the average of {len(i.hist)} years ({avg / 1000:,.1f}mm a year): one year can "
                         "be lumpy (pension income, gains)")
            else:
                i.way, i.why = "flat", "held at last year's amount"
            continue
        if i.kind == "tax":
            pre = _pretax(f)
            ys = [c for c in f.cols if c in pre and c in i.hist]
            tp = sum(pre[c] for c in ys)
            rate = -sum(i.hist[c] for c in ys) / tp if tp > 0 else None
            if rate is None or not 0.10 <= rate <= 0.35:
                i.value = 0.25
                i.why = (f"25%, about the US federal 21% plus state taxes: the company's own {len(ys)}-year rate "
                         f"({_pct(rate)}) is outside a normal 10-35% range")
            else:
                i.value = rate
                i.why = f"the {len(ys)}-year effective tax rate: taxes ÷ pre-tax profit, {_pct(rate)}"
            i.way = "tax_avg"
            continue
        if i.kind == "disc":
            i.way, i.why = "zero", "the business is gone: zero"


def _map_costs(f: Fitted) -> None:
    """With the app's Cost build: each of its cost lines goes to the model line that holds it (by name; the build's
    pension and other income to other income, its catch-all lines to the model's other costs), so the model's cost
    lines are the Cost build's. {model line key: ([build items], share of revenue of the line's parts the build
    doesn't have)}."""
    c = f.b.cost_build
    if c is None or f.b.rev_build is None:
        return
    items = list(dict.fromkeys(k for s in c.segments for k in s.costs))
    targets = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue"]
    below = [i for i in f.is_items if i.kind == "below" and i.role == "other_income" and i.way != "cash_interest"]
    if not targets:
        return
    assign, fallback = {}, set()

    def named(i, it):
        return any(T.S._key(m.item) == T.S._key(it) or W._close(m.item, it) for m, _ in i.group.members)

    def exact(i, it):
        return any(T.S._key(m.item) == T.S._key(it) for m, _ in i.group.members)

    for it in items:
        hit = next((i for i in targets + below if exact(i, it)), None) or \
            next((i for i in targets + below if named(i, it)), None)
        if hit is None:
            if below and re.search(r"pension|\(income\)|other income", it, re.I):
                hit = below[0]
            else:
                hit = next((i for i in targets if re.match(r"other", i.name, re.I)), None) or \
                    max(targets, key=lambda i: i.value)
            fallback.add(hit.key)
        assign.setdefault(hit.key, []).append(it)
    rev = _rev(f)
    last = f.cols[-1]
    for key, its in assign.items():
        i = next(x for x in f.is_items if x.key == key)
        unc = 0.0
        if key not in fallback and i.kind != "below" and rev.get(last):
            yr = _yr(f)[last]
            for m, _ in i.group.members:
                if not any(T.S._key(m.item) == T.S._key(x) for x in its):
                    unc += -(m.values.get(yr) or 0.0) * f.got.signs.get((T.IS, m.item), -1) / rev[last]
        f.cost_map[key] = (its, round(unc, 6))
        if key in fallback:
            f.cost_fallback[key] = [x for x in its if not named(i, x)]
        if i.kind == "below":
            i.way, i.why = "cost_build", "from the app's Cost build (the Segment analysis tab)"
        else:
            i.why = ("from the app's Cost build (the Segment analysis tab): each segment's cost on its own driver, "
                     "added up" + (", plus the parts of the line the build doesn't have at their "
                                   f"{f.b.last_year} share of revenue" if unc else ""))


def _interest_split(f: Fitted) -> None:
    """Several interest lines (Hertz: vehicle and non-vehicle): the debt schedule's interest is split by each
    line's share of last year's interest."""
    ints = [i for i in f.is_items if i.way == "debt_schedule"]
    last = f.cols[-1]
    tot = sum(i.hist.get(last, 0.0) for i in ints)
    for i in ints:
        i.weight = (i.hist.get(last, 0.0) / tot) if tot else (1.0 / len(ints))
        if len(ints) > 1:
            i.why = f"{_pct(i.weight)} of the debt schedule's interest, its share in {f.b.last_year}"
        else:
            i.weight, i.why = 1.0, "the debt schedule's interest: average debt times its interest rate"


def _pretax(f: Fitted) -> dict:
    out = {}
    for i in f.is_items:
        if i.kind in ("tax", "disc"):
            continue
        for c, v in i.hist.items():
            out[c] = out.get(c, 0.0) + v
    return out


def _costs(f: Fitted) -> dict:
    """The costs payables and inventory are measured against: cost of sales, or every running cost when the 10-K
    has no cost of sales (positive)."""
    kinds = ("cogs",) if f.has_gp else ("cogs", "cost")
    out = {}
    for i in f.is_items:
        if i.kind in kinds:
            for c, v in i.hist.items():
                out[c] = out.get(c, 0.0) - v
    return out


def _days(bal: dict, base: dict, cols: list) -> list:
    xs = []
    for k, c in enumerate(cols[1:], 1):
        p = cols[k - 1]
        if c in bal and p in bal and base.get(c):
            xs.append(365 * (bal[c] + bal[p]) / 2 / abs(base[c]))
    return xs[-3:]


def _fit_bs(f: Fitted) -> None:
    rev, costs = _rev(f), _costs(f)
    yrs = _span(f)
    last = f.cols[-1]
    ppe = [i for i in f.bs_items if i.role == "ppe"]
    debt = [i for i in f.bs_items if i.role == "debt" and not REVOLVER.search(i.name)]
    for i in f.bs_items:
        g = i.group
        if i.role == "cash":
            i.way, i.tag = "cash_flow", "cash"
            i.why = "last year's cash + the year's net cash flow; the revolver tops it up to the minimum cash balance"
        elif i.role == "debt":
            i.way = "debt_schedule"
            i.tag = "revolver" if REVOLVER.search(i.name) else "debt"
        elif i.role == "ppe":
            i.way, i.tag = "ppe_schedule", "ppe"
            gross = [x for x in ppe if not ACCUM.search(x.name)]
            nets = [x for x in gross if NETLINE.search(x.name)]
            accum = [x for x in ppe if ACCUM.search(x.name)]
            if accum and (f.net_capex or nets):                # gross + accumulated lines held in their last-year
                tot = sum(x.hist.get(last, 0.0) for x in ppe) # proportion (vehicles sold take their depreciation
                g_ = [x for x in gross if x not in nets]       # with them), net lines by their share
                gt = sum(x.hist.get(last, 0.0) for x in g_)
                f.ppe_ratio = (sum(x.hist.get(last, 0.0) for x in accum) / gt) if gt else 0.0
                f.ppe_gshare = ((gt + sum(x.hist.get(last, 0.0) for x in accum)) / tot) if tot else 1.0
                if i in nets:
                    i.weight = i.hist.get(last, 0.0) / tot if tot else 0.0
                    i.why = f"its {f.b.last_year} share ({_pct(i.weight)}) of PP&E in the PP&E schedule"
                elif ACCUM.search(i.name):
                    i.way = "ppe_accum_r"
                    i.why = (f"held at {_pct(-f.ppe_ratio)} of the gross lines, its {f.b.last_year} share: assets "
                             "sold each year take their accumulated depreciation with them")
                else:
                    i.way = "ppe_gross_r"
                    i.weight = i.hist.get(last, 0.0) / gt if gt else 1.0
                    i.why = (f"its share of the PP&E schedule, before accumulated depreciation (held at "
                             f"{_pct(-f.ppe_ratio)} of the gross amount, its {f.b.last_year} share)")
            elif accum:                                        # gross lines and accumulated depreciation
                gross = [x for x in gross if x not in nets]
                if ACCUM.search(i.name):
                    i.way, i.why = "ppe_accum", "last year's balance plus the year's depreciation (from the schedule)"
                else:
                    tot = sum(x.hist.get(last, 0.0) for x in gross)
                    i.way = "ppe_gross"
                    i.weight = i.hist.get(last, 0.0) / tot if tot else 1.0 / len(gross)
                    i.why = (f"last year's balance plus {_pct(i.weight)} of capex (its {f.b.last_year} share of the "
                             "gross property lines)")
            else:
                tot = sum(x.hist.get(last, 0.0) for x in ppe)
                i.weight = i.hist.get(last, 0.0) / tot if tot else 1.0 / len(ppe)
                i.why = "from the PP&E schedule: last year + capex − depreciation"
        elif i.role in ("goodwill", "intangibles"):
            i.way, i.tag = "amortize" if _has_intangibles(i) else "flat", "gwi"
            i.why = ("from the goodwill and intangibles schedule: goodwill held flat, intangible assets less their "
                     "amortization" if i.way == "amortize" else "goodwill is held flat")
        elif i.role == "retained_earnings":
            i.way, i.tag = "re_roll", "re"
            i.why = "last year + net income − dividends (the retained earnings schedule)"
        elif i.role == "equity":
            i.tag = "equity"
            if re.search(r"treasury", i.name, re.I):
                i.way, i.why = "buybacks", "grows by the share repurchases"
            elif re.search(r"comprehensive|noncontrolling", i.name, re.I) and len(i.group.members) == 1:
                i.way, i.why = "flat", "held flat"
            else:
                i.way, i.why = "equity_roll", "last year + stock-based compensation − share repurchases"
        elif i.role == "deferred_tax" or (g and all(m.role == "deferred_tax" for m, _ in g.members)):
            i.way, i.tag = "pct_revenue", "dt"
            i.value = (i.hist.get(last, 0.0) / rev[last]) if rev.get(last) else 0.0
            i.why = f"held at {f.b.last_year}'s share of revenue ({_pct(i.value, 2)}), the template's deferred tax schedule"
        elif i.way == "zero" or i.role == "discontinued":
            i.way, i.tag, i.why = "zero", "other", "the business is gone: zero"
        else:
            i.tag = "wc" if i.kind in ("ca", "cl") or i.role in ("receivables", "inventory", "payables", "accrued",
                                                                   "other_current_asset") else "other"
            if i.way == "days_sales":
                xs = _days(i.hist, rev, f.cols)
                i.value = _median(xs) or 0.0
                i.why = f"days of sales outstanding held at the middle of the last {len(xs)} years ({i.value:,.1f} days)"
            elif i.way in ("days_inventory", "days_payable"):
                xs = _days(i.hist, costs, f.cols)
                i.value = _median(xs) or 0.0
                base = "cost of sales" if f.has_gp else "operating costs (the 10-K shows no cost of sales)"
                i.why = (f"days of {base} held at the middle of the last {len(xs)} years ({i.value:,.1f} days)")
            elif i.way == "grow_rate":
                yr_ = _yr(f)
                gr = max(0.0, min(W._growth({yr_[c]: v for c, v in i.hist.items() if v}), 0.10))
                i.value = gr
                i.why = f"grows {_pct(gr)} a year, its pace over {yrs} (capped at 10%)"
            elif i.way == "grow_revenue":
                i.why = "grows with revenue: its share of revenue stays the same"
            elif i.way == "grow_cost":
                i.way, i.why = "grow_revenue", "grows with revenue"
            elif i.way == "pct_revenue":
                i.value = (i.hist.get(last, 0.0) / rev[last]) if rev.get(last) else 0.0
                i.why = f"held at {f.b.last_year}'s share of revenue ({_pct(i.value, 2)})"
            else:
                i.way, i.why = "flat", "held flat at last year's amount"
    tot = sum(x.hist.get(last, 0.0) for x in debt if x.kind == "ncl")
    cur = sum(x.hist.get(last, 0.0) for x in debt if x.kind != "ncl")
    for x in debt:
        base = tot if x.kind == "ncl" else cur
        n = len([y for y in debt if (y.kind == "ncl") == (x.kind == "ncl")])
        x.weight = x.hist.get(last, 0.0) / base if base else 1.0 / n
        x.why = ("from the debt schedule: the current portion of long-term debt" if x.kind != "ncl" else
                 "from the debt schedule: long-term debt less what becomes current, plus refinancing")
        if n > 1:
            x.why += f" ({_pct(x.weight)} of it, its share in {f.b.last_year})"
    for x in f.bs_items:
        if x.tag == "revolver":
            x.why = "the revolver: drawn when cash would fall below the minimum, repaid when there is cash to spare"


def _has_intangibles(i: Item) -> bool:
    return any(m.role == "intangibles" for m, _ in i.group.members) if i.group else i.role == "intangibles"


def _cost_note(f: Fitted, i: Item) -> str:
    g = i.group
    parts = [m.item for m, _ in g.members]
    inside = f" It adds together: {', '.join(parts)}." if len(parts) > 1 else ""
    return inside


def _notes(f: Fitted) -> None:
    """Notes for lines the template does not have (what the line is, why it is its own line or combined, how it is
    projected)."""
    for i in f.is_items + f.bs_items:
        if i.note:
            continue
        g = i.group
        combined = g is not None and len(g.members) > 1
        if TEMPLATE_LINES.match(i.name) and not combined and i.kind != "da":
            continue
        what = line_help.explain(i.name, i.role)
        inside = _cost_note(f, i) if g else ""
        why = (g.why[0].upper() + g.why[1:] + ".") if g and g.why else ""
        how = (i.why[0].upper() + i.why[1:] + ".") if i.why else ""
        if i.kind == "da":
            how = ("Projected from the PP&E and intangibles schedules (total D&A), times this line's share of total "
                   "D&A, so depreciation follows capex and PP&E. The template has D&A only as a memo line under the "
                   "income statement; here it is a line of its own because the 10-K shows it as one.")
        i.note = " ".join(x for x in (what, inside, "Why: " + why if why else "", "Projection: " + how if how else "")
                          if x)


def _check(f: Fitted) -> None:
    st = f.got.statements
    yr = _yr(f)
    subs = {x.item: x for x in st.lines if x.role == "subtotal"}
    ni = next((x for x in st.of(T.IS) if x.role == "subtotal" and re.match(r"net (income|earnings|loss)", x.item,
                                                                          re.I)), None)
    rev = _rev(f)
    tot = {}
    for i in f.is_items:
        for c, v in i.hist.items():
            tot[c] = tot.get(c, 0.0) + v
    if ni:
        bad = [yr[c] for c in f.cols if yr[c] in ni.values and
               abs(tot.get(c, 0.0) - ni.values[yr[c]]) > max(1500, 0.002 * abs(rev.get(c, 0.0)))]
        f.checks.append((not bad, ("The lines add up to the 10-K's net income in every year." if not bad else
                                   f"The lines don't add up to the 10-K's net income in {', '.join(map(str, bad))}.")))
    ta = next((x for x in subs.values() if re.match(r"total assets", x.item, re.I)), None)
    assets = {}
    for i in f.bs_items:
        if i.kind in ("ca", "nca"):
            for c, v in i.hist.items():
                assets[c] = assets.get(c, 0.0) + v
    if ta:
        bad = [yr[c] for c in f.cols if yr[c] in ta.values and
               abs(assets.get(c, 0.0) - ta.values[yr[c]]) > max(1500, 0.001 * abs(ta.values[yr[c]]))]
        f.checks.append((not bad, ("The balance sheet lines add up to the 10-K's total assets in every year." if not
                                   bad else f"The asset lines don't add up to total assets in "
                                            f"{', '.join(map(str, bad))}.")))


# --------------------------------------------------------------------------------------------------- the sheet
def _prev(c: str) -> str:
    return get_column_letter(column_index_from_string(c) - 1)


class Sheet:
    """Rows are laid out first (each gets its number), then written, so a formula can point at a row below it."""

    def __init__(self, ws, f: Fitted, start: int = 14):
        self.ws, self.f, self.r = ws, f, start
        self.rows, self.specs = {}, []
        self.looks = {}                              # the template's own fills (input, sensitivity, scenario)
        self.underline = set()                       # label rows underlined, as in the template
        self.hist = f.cols
        self.allc = f.cols + PROJ

    def __getitem__(self, key: str) -> int:
        return self.rows[key]

    def has(self, key: str) -> bool:
        return key in self.rows

    def skip(self, n: int = 1) -> None:
        self.r += n

    def add(self, key, label, hist=None, proj=None, ltm=None, fmt=MONEY, bold=False, italic=False, indent=0,
            note="", top=False, bottom=False, label_only=False, blue_hist=True, extra=None) -> int:
        """hist: {col: number} or a function (col, prev col or None) -> formula / number / None.
        proj: a function (col, prev col, index) -> formula / number (a number is a blue input).
        ltm: a number, a formula, or a function () -> either."""
        r = self.r
        if key:
            self.rows[key] = r
        self.specs.append(dict(r=r, label=label, hist=hist, proj=proj, ltm=ltm, fmt=fmt, bold=bold, italic=italic,
                               indent=indent, note=note, top=top, bottom=bottom, label_only=label_only,
                               blue_hist=blue_hist, extra=extra))
        self.r += 1
        return r

    def title(self, text: str, note: str = "") -> None:
        self.add(None, text, bold=True, bottom=True, label_only=True, note=note)

    def years(self) -> None:
        h = self.hist[-1]
        self.add("fy" + str(self.r), "Fiscal year  ",
                 hist=lambda c, p, h=h: "=YEAR($F$10)" if c == h else f"={get_column_letter(column_index_from_string(c) + 1)}{{r}}-1",
                 proj=lambda c, p, i: f"={p}{{r}}+1", ltm="LTM", fmt="0", bold=True)
        self.add("fd" + str(self.r), "Fiscal year end date",
                 hist=lambda c, p, h=h: "=$F$10" if c == h else
                 f"=EOMONTH({get_column_letter(column_index_from_string(c) + 1)}{{r}},-12)",
                 proj=lambda c, p, i: f"=EOMONTH({p}{{r}},12)", ltm=MB._date(self.f.b.ltm_end), fmt="m/d/yy;@",
                 italic=True, bottom=True)

    def _levels(self) -> None:
        """Indents, as on the Segment analysis tab: totals and headings at the left; the lines that make them up
        one step in; a rate or % that drives the line just above it a step further. The sensitivity and scenario
        tables keep their own."""
        section, prev = "", None
        rows = {s["r"]: s for s in self.specs}
        for s in self.specs:
            if s["bold"] and s["bottom"] and s["label_only"]:
                section = s["label"]
            lab = str(s["label"] or "")
            if section in ("SENSITIVITY ANALYSIS", "SCENARIO ANALYSIS") or s["indent"] or s["bold"] or \
                    lab.startswith("Fiscal year") or lab == "Balance check":
                prev = s
                continue
            if s["label_only"]:
                self.underline.add(s["r"])           # a plain heading, underlined like "Growth rates & margins"
                prev = s
                continue
            ratio = s["fmt"] in (PCT, "0.00%", "0.0") or re.search(r"%|\bas a\b|ratio|Days |Cycle|: growth", lab)
            above = rows.get(s["r"] - 1)
            under_line = above is not None and not above["label_only"] and not str(above["label"]).startswith(
                "Fiscal year") and above["fmt"] == MONEY
            if re.match(r"less: accumulated", lab, re.I) or (ratio and under_line and above["indent"] <= 1):
                s["indent"] = (above["indent"] if above is not None else 0) + 1
            else:
                s["indent"] = 1
            prev = s
        del prev

    def write(self) -> None:
        ws = self.ws
        self._levels()
        for s in self.specs:
            r = s["r"]
            lab = ws.cell(r, 3, s["label"])
            lab.font = Font(name="Calibri", size=11, bold=s["bold"], italic=s["italic"],
                            underline="single" if r in self.underline else None)
            if s["indent"]:
                lab.alignment = openpyxl.styles.Alignment(indent=s["indent"])
            if s["bottom"] or s["top"]:                  # the template's lines run from C to M
                for col in range(3, 14):
                    ws.cell(r, col).border = Border(bottom=THIN if s["bottom"] else None,
                                                    top=THIN if s["top"] else None)
            if s["note"]:
                cm = Comment(s["note"], AUTHOR)
                cm.width, cm.height = 420, max(120, 18 * (len(s["note"]) // 60 + 2))
                lab.comment = cm
            if s["extra"]:
                for cell, v, fmt, blue in s["extra"]:
                    self._put_cell(cell.replace("{r}", str(r)), v.replace("{r}", str(r)) if isinstance(v, str) else v,
                                   fmt, blue, s["bold"])
            if s["label_only"]:
                continue
            for k, c in enumerate(self.allc):
                p = _prev(c) if c != self.hist[0] else None
                if c in PROJ:
                    fn = s["proj"]
                    v = fn(c, p, PROJ.index(c)) if fn else None
                else:
                    h = s["hist"]
                    v = (h(c, p) if callable(h) else (h or {}).get(c))
                self._put(r, c, v, s, blue=(c not in PROJ and s["blue_hist"]))
            if s["label"].startswith("Fiscal year  "):  # the template's 2021A ... 2026P
                for c in self.allc:
                    ws[f"{c}{r}"].number_format = ("0\\P_);\\(0\\P\\)" if c in PROJ else "0\\A;[Red]0\\A")
            if s["ltm"] is not None and (self.f.ltm_ok or s["label"].startswith("Fiscal year")):
                v = s["ltm"]() if callable(s["ltm"]) else s["ltm"]
                if not self.f.ltm_ok and s["label"].startswith("Fiscal year end"):
                    v = "not built"
                self._put(r, LTM, v, s, blue=s["blue_hist"])

    def _put(self, r: int, c: str, v, s, blue: bool) -> None:
        if v is None:
            return
        if isinstance(v, str):
            v = v.replace("{r}", str(r))
        self._put_cell(f"{c}{r}", v, s["fmt"], blue and not (isinstance(v, str) and v.startswith("=")), s["bold"],
                       italic=s["italic"])

    def _put_cell(self, cell: str, v, fmt, blue: bool, bold: bool = False, italic: bool = False) -> None:
        ws = self.ws
        if isinstance(v, float):
            v = round(v, 6)
        x = ws[cell]
        x.value = v
        x.number_format = fmt
        num_input = blue or (not isinstance(v, str))
        x.font = Font(name="Calibri", size=11, bold=bold, italic=italic,
                      color=BLUE if num_input and not isinstance(v, str) else "FF000000")
        if num_input and not isinstance(v, str) and v is not None and "input" in self.looks:
            x.fill = copy(self.looks["input"])               # the template's light blue: a number typed in

    def shade(self, rows: list, cols: list, look: str) -> None:
        """The template's shading on a block (the sensitivity grid, the active scenario rows)."""
        if look not in self.looks:
            return
        for r in rows:
            for c in cols:
                self.ws[f"{c}{r}"].fill = copy(self.looks[look])


def _judgment(f: Fitted, R: dict) -> list:
    """Where this model needed the most judgment, most important first: [(title, what to check, with the row)].
    Each point is sized by how much it can move the numbers (in $000s of a year's EBITDA or net income)."""
    last = f.cols[-1]
    rev = _rev(f).get(last, 0.0) or 1.0
    row = (lambda k: f" (row {R[k]} of 'Financial model input')" if k in R else "")
    out = []                                         # (size, title, text)
    if not f.ltm_ok:
        out.append((1e12, "The LTM column is blank",
                    f"An accurate last twelve months couldn't be built: {f.got.ltm_why}. Use the latest 10-K year "
                    "for leverage and coverage, or fill the LTM column in from the 10-Qs by hand."))
    shares = sorted([i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue"],
                    key=lambda i: -i.value)
    for i in shares[:2]:
        hist = [-i.hist[c] / _rev(f)[c] for c in f.cols if c in i.hist and _rev(f).get(c)]
        spread = (max(hist) - min(hist)) if hist else 0.0
        out.append((0.01 * rev * max(1.0, spread * 100), f"{i.name}: the biggest cost assumption",
                    (f"Comes from your Cost build (the Segment analysis tab); it ran {_pct(min(hist))}–"
                     f"{_pct(max(hist))} of revenue over five years. " if i.key in f.cost_map else
                     f"Held at {_pct(i.value)} of revenue (the middle of the last 3 years; it ran "
                     f"{_pct(min(hist))}–{_pct(max(hist))} over five years). ") + "Each point of revenue is about "
                    f"{rev * 0.01 / 1000:,.0f}mm of EBITDA a year. Compare it with management's margin guidance"
                    f"{row('a_' + i.key)}."))
    if f.b.rev_build is None:
        out.append((0.02 * rev, "Revenue growth",
                    "Revenue isn't built from segments here (no Revenue build was made), so it grows on the "
                    f"company's own trend{row('a_rev')}. Build it on the Revenue build tab for a segment-by-segment "
                    "view, then export again."))
    capex = f.inputs.get("capex")
    if capex:
        cx = [f.b.hist.get("capex", {}).get(c, 0.0) / _rev(f)[c] for c in f.cols if _rev(f).get(c)]
        if cx and max(cx) - min(cx) > 0.5 * max(abs(capex[0]), 1e-9):
            out.append((0.01 * rev * (max(cx) - min(cx)) * 100, "Capex",
                        f"Capex has moved a lot ({_pct(min(cx))}–{_pct(max(cx))} of revenue); the model holds it at "
                        f"{_pct(capex[0])}{row('capex_pct')}. Check the company's capex guidance: it drives free cash "
                        "flow, debt and PP&E."))
    if f.net_capex:
        out.append((0.03 * rev, "Fleet: capex net of vehicle sales",
                    "The company buys and sells much of its fleet each year, so capex is net of what the used "
                    f"vehicles sell for{row('capex')} and depreciation is a share of the fleet{row('dep_pct')}. Used-"
                    "vehicle prices drive both: check them against the latest earnings call."))
    if f.fleet_debt:
        out.append((0.03 * rev, "Vehicle debt follows the fleet",
                    "Debt secured by the vehicles is held at its share of the fleet's book value, with its own "
                    "interest rate. Check the share against the fleet financing's advance rates in the 10-K's debt "
                    "note."))
    if f.disposal:
        out.append((0.01 * rev, "Sales of used equipment",
                    f"{f.disposal[0].name} grows with revenue and its cost is held at its share of those sales"
                    f"{row('s_' + f.disposal[1].key)}. Used-equipment prices swing with the cycle: a downside case "
                    "should lower that margin."))
    tax = next((i for i in f.is_items if i.kind == "tax"), None)
    if tax is not None and "outside" in (tax.why or ""):
        out.append((0.002 * rev, "Tax rate",
                    f"The company's own tax rate was outside a normal 10–35% range, so the model uses 25%"
                    f"{row('a_tax')}. Check the effective-tax-rate guidance or the 10-K's tax note."))
    zeroed = []
    for i in f.is_items:
        if i.way == "zero" and i.kind in ("special", "below", "cost"):
            v = abs(i.hist.get(last, 0.0))
            if v > 0.005 * rev:
                zeroed.append((v, i.name))
    if zeroed:
        out.append((sum(v for v, _ in zeroed), "One-offs set to zero",
                    "These lines had amounts last year but are projected at zero: " +
                    ", ".join(f"{n} ({v / 1000:,.0f}mm)" for v, n in sorted(zeroed, reverse=True)[:4]) +
                    ". If management expects more (restructuring programs, settlements, hedging gains or losses), "
                    "add them back."))
    for key, its in f.cost_fallback.items():
        if its:
            i = next(x for x in f.is_items if x.key == key)
            out.append((0.005 * rev, f"Cost build lines put into {i.name}",
                        "These Cost build lines have no line of the same name in the 10-K, so they were put into "
                        f"{i.name}{row(key)}: " + ", ".join(its[:5]) + ". Check that's where they belong."))
    big_other = [i for i in f.bs_items if i.kind != "eq" and len(i.group.members) > 2 and abs(i.hist.get(last, 0.0)) > 0.1 *
                 sum(abs(x.hist.get(last, 0.0)) for x in f.bs_items if x.kind in ("ca", "nca"))]
    for i in big_other[:2]:
        out.append((0.002 * abs(i.hist.get(last, 0.0)), f"{i.name} combines {len(i.group.members)} lines",
                    f"It is {abs(i.hist.get(last, 0.0)) / 1000:,.0f}mm, a big share of the balance sheet{row(i.key)}. "
                    "Its note lists what's inside; split out any piece that behaves differently."))
    d = f.debt
    debt_size = 0.01 * (d.get("debt_bs") or 0.0)             # a point of rate on all the debt
    if d.get("used"):
        lev = f"{d['leverage']:.1f}x" if d.get("leverage") else "unknown"
        out.append((debt_size * 0.75, "Refinancing yield: the rating is a guess",
                    f"Debt that comes due is refinanced at {_pct(d['refi'], 2)}, today's yield for a {d['band']} "
                    f"rating, picked from leverage of {lev} debt to EBITDA{row('dn_refi')}. If the company's actual "
                    "rating is different, change it to that rating's yield (FRED: BAMLC0A4CBBBEY for BBB, "
                    "BAMLH0A1HYBBEY for BB, BAMLH0A2HYBEY for B)."))
        undated = [i for i in d["instruments"] if not i.due]
        if undated:
            out.append((debt_size * 0.3 * sum(i.amount for i in undated) / (d["total"] or 1.0),
                        "Debt with no due year in the 10-K's data",
                        f"{len(undated)} of the {len(d['instruments'])} instruments have no due year tagged ("
                        + ", ".join(i.name for i in undated[:4]) + ("…" if len(undated) > 4 else "") +
                        "), so they keep today's rate through 2030. Fill their due years in from the 10-K's debt note"
                        f"{row('dn_0')}."))
        guessed = [i for i in d["instruments"] if i.floating and ("implies" in i.source or "template" in i.source)]
        if guessed:
            how = (f"the margin last year's interest expense implies ({_pct(d['implied'], 2)})" if d.get("implied")
                   is not None else "the template's 2%")
            out.append((debt_size * 0.3, "Loan margins not in the 10-K's data",
                        "These loans' margins over SOFR aren't tagged, so they use " + how + ": " +
                        ", ".join(i.name for i in guessed[:4]) + ". Check them in the debt note."))
        if not 0.9 <= d["cover"] <= 1.1:
            out.append((debt_size * 0.2, "Debt table vs. the balance sheet",
                        f"The instruments read add up to {d['cover']:.0%} of the balance sheet's debt; the weighted "
                        "rate is applied to all of it."))
    elif f.stack is not None and d:
        out.append((debt_size, "Interest rate on debt held at last year's",
                    f"Only {d.get('cover', 0):.0%} of the balance sheet's debt could be read instrument by instrument "
                    "from the 10-K's data" + (" (the vehicle debt is modeled on its own)" if f.fleet_debt else "") +
                    f", so the rate stays at last year's{row('ltd_rate')}. Check it against the debt note's coupons."))
    if f.notes:
        into = sorted({n.split(" put into ")[-1] for n in f.notes if " put into " in n})
        out.append((0.0, "10-K rounding",
                    "The 10-K's lines add up to a million or two less or more than its totals in "
                    f"{len(f.notes)} places; that rounding was put into " + " and ".join(into) +
                    " so the balance sheet balances. Nothing to change."))
    out.sort(key=lambda x: -x[0])
    return [(t, x) for _, t, x in out]


FLEET_DEBT = re.compile(r"vehicle|fleet|\bhvf|\babs\b|rental car|series \d{4}", re.I)


def _debt_plan(f: Fitted) -> None:
    """Which of the 10-K's instruments the debt schedule's rate is built from, and at what rates. Used only when
    the instruments read cover most of the balance sheet's debt (else the rate stays at last year's)."""
    st = f.stack
    if st is None:
        return
    from . import debt_stack as DS, rate_outlook as RO
    last = f.cols[-1]
    debt_bs = sum(i.hist.get(last, 0.0) for i in f.bs_items if i.tag == "debt")
    rv_bs = sum(i.hist.get(last, 0.0) for i in f.bs_items if i.tag == "revolver")
    ins = [i for i in st.instruments if not (f.fleet_debt and FLEET_DEBT.search(i.name))]
    if rv_bs > 0:                                   # the revolver has its own line and rate
        ins = [i for i in ins if not DS.REVOLVER.search(i.name)]
    no_rate = [i for i in ins if not i.floating and i.coupon is None]
    ins = [i for i in ins if i not in no_rate]
    total = sum(i.amount for i in ins)
    if debt_bs and total > 1.03 * debt_bs:          # the same notes tagged twice (by issuer, say)
        seen, keep = [], []
        for i in sorted(ins, key=lambda x: (x.due is None, -x.amount)):
            twin = next((k for k in seen if k.coupon == i.coupon and k.floating == i.floating and
                         abs(k.amount - i.amount) <= 0.02 * max(k.amount, i.amount)), None)
            if twin is None:
                seen.append(i)
                keep.append(i)
        ins = [i for i in ins if i in keep]
        total = sum(i.amount for i in ins)
    cover = total / debt_bs if debt_bs else 0.0
    plan = dict(instruments=[], cover=cover, debt_bs=debt_bs, total=total, no_rate=no_rate, fiscal_end=st.fiscal_end,
                revolver=st.revolver_spread, revolver_why=st.revolver_why, used=False)
    f.debt = plan
    if not ins or not 0.6 <= cover <= 1.25:
        return
    # floating loans with no margin in the file: the margin last year's interest expense implies
    sofr = f.b.sofr.get(last)
    unknown = [i for i in ins if i.floating and i.spread is None]
    implied = None
    if unknown and sofr is not None:
        paid = -f.b.hist.get("int_expense", {}).get(last, 0.0)
        fixed = sum(i.amount * i.coupon for i in ins if not i.floating)
        known = sum(i.amount * (sofr + i.spread) for i in ins if i.floating and i.spread is not None)
        fl = sum(i.amount for i in unknown)
        if paid and fl:
            x = (paid * (total / max(total, debt_bs)) - fixed - known) / fl - sofr
            implied = x if 0.005 <= x <= 0.06 else None
    for i in unknown:
        i.spread = implied if implied is not None else 0.02
        i.source = (f"the margin {f.b.last_year}'s interest expense implies" if implied is not None else
                    "not in the 10-K's data: the template's 2% (check the debt note)")
    ebitda = None
    h = f.b.hist
    if h.get("pretax", {}).get(last) is not None:
        ebitda = (h["pretax"][last] - h.get("int_expense", {}).get(last, 0.0) - h.get("int_income", {}).get(last, 0.0)
                  + h.get("dna", {}).get(last, 0.0) + h.get("addbacks", {}).get(last, 0.0))
    lev = (debt_bs + rv_bs) / ebitda if ebitda and ebitda > 0 else None
    band = RO.band_for(lev)
    o = f.b.outlook
    y = (o.yields.get(band) if o is not None else None)
    plan.update(instruments=ins, band=band, leverage=lev, used=True,
                refi=(y[1] / 100.0 if y else None), refi_date=(y[0] if y else ""),
                refi_name=RO.YIELD_NAMES.get(band, ""), implied=implied)
    if plan["refi"] is None:                         # no market yield saved: the company's newest coupon
        newest = max((i for i in ins if not i.floating and i.due), key=lambda i: i.due, default=None)
        plan["refi"] = newest.coupon if newest else 0.07
        plan["refi_name"] = ""


def _debt_table(f: Fitted, sh: "Sheet", fy: int) -> None:
    """New schedule: the 10-K's debt instrument by instrument, and each one's rate in each projected year."""
    d = f.debt
    ins = d["instruments"]
    sh.title("DEBT IN THE 10-K'S DEBT NOTE", note=(
        "New schedule (not in the template): the company's debt at its 10-K date, read from the 10-K's tagged data "
        "(XBRL), one row per bond or loan. Columns D to G: amount ($000s), rate type, coupon (fixed) or margin over "
        "SOFR (floating), and the year it is due. Columns I to M: its rate in each projected year: a fixed coupon "
        "until it is due, SOFR plus the margin for loans, and the refinancing yield below once it is due (half the "
        "year in its due year). The weighted average feeds the long-term debt's interest rate above. All blue cells "
        "can be changed."))
    sh.add(None, f"Instrument (at {d['fiscal_end']})", bold=True, label_only=True,
           extra=[("D{r}", "Amount", "General", False), ("E{r}", "Type", "General", False),
                  ("F{r}", "Rate / margin", "General", False), ("G{r}", "Due", "General", False)] +
                 [(f"{c}{{r}}", f"={c}{fy}", "0\\P_);\\(0\\P\\)", False) for c in PROJ])
    first = sh.r
    refi = first + len(ins) + 1
    for k, i in enumerate(ins):
        r = sh.r
        old = (f'IF($E{r}="Fixed",$F{r},{{c}}{sh["sofr"]}+$F{r})')
        cells = [("D{r}", round(i.amount, 0), MONEY, True), ("E{r}", "Fixed" if not i.floating else "SOFR +",
                                                             "General", False),
                 ("F{r}", round(i.coupon if not i.floating else i.spread, 5), "0.000%", True),
                 ("G{r}", i.due if i.due else "", "0", True)]
        for c in PROJ:
            o = old.replace("{c}", c)
            cells.append((f"{c}{{r}}", f'=IF(ISNUMBER($G{r}),IF($G{r}<{c}${fy},$F${refi},IF($G{r}={c}${fy},'
                                       f'({o}+$F${refi})/2,{o})),{o})', "0.00%", False))
        why = i.source + ("" if i.due else "; no due year in the 10-K's data, so it is kept to 2030")
        sh.add("dn_" + str(k), i.name, label_only=True, indent=1, extra=cells,
               note=(f"From the 10-K's debt note: {why}." if i.source else ""))
    last_row = sh.r - 1
    sh.add("dn_avg", "Weighted average rate", bold=True, top=True, label_only=True,
           extra=[("D{r}", f"=SUM(D{first}:D{last_row})", MONEY, False)] +
                 [(f"{c}{{r}}", f"=SUMPRODUCT($D${first}:$D${last_row},{c}{first}:{c}{last_row})/"
                                f"SUM($D${first}:$D${last_row})", "0.00%", False) for c in PROJ])
    src = (f"{d['refi_name']} effective yield, FRED, {d['refi_date']}" if d.get("refi_name") else
           "the company's newest bond coupon")
    lev = f"{d['leverage']:.1f}x" if d.get("leverage") else "n/a"
    sh.add("dn_refi", "Refinancing yield on debt that comes due", label_only=True, indent=1,
           extra=[("F{r}", round(d["refi"], 5), "0.00%", True)],
           note=(f"New row: what the company would pay to refinance today: the {src} for a {d.get('band', 'BB')} "
                 f"rating, picked from its leverage ({lev} debt to EBITDA). If you know its actual rating, change this "
                 "to that rating's yield."))
    sh.add(None, "Debt in the table vs. the balance sheet", label_only=True, indent=1,
           extra=[("D{r}", f"=D{sh['dn_avg']}/{round(d['debt_bs'], 0)}", "0%", False)])
    sh.skip()


def _sum(cells: list) -> str:
    return "=" + ("+".join(cells) if cells else "0")


# --------------------------------------------------------------------------------------------- writing the model
def workbook(f: Fitted) -> bytes:
    b = f.b
    wb = openpyxl.load_workbook(MB.TEMPLATE)
    ws = wb[IN]
    looks = {k: copy(ws[a].fill) for k, a in (("input", "D18"), ("sens", "F203"), ("scen", "F215"))}
    for row in ws.iter_rows(min_row=13, max_row=ws.max_row):
        for cell in row:
            cell.value = None
            cell.comment = None
            cell.style = "Normal"
    ws.conditional_formatting = ConditionalFormattingList()
    ws.data_validations.dataValidation = [d for d in ws.data_validations.dataValidation if str(d.sqref) == "F7"]
    MB._put(ws, "F5", b.company, blue=True)
    MB._put(ws, "F6", b.ticker or "n.a.", blue=True)
    MB._put(ws, "F7", 1, blue=True)
    if b.price:
        MB._put(ws, "F8", b.price, blue=True)
        MB._put(ws, "F9", MB._date(b.price_date), "m/d/yy;@", blue=True)
    MB._put(ws, "F10", MB._date(b.years[-1]), "m/d/yy;@", blue=True)
    if b.shares_mm:
        MB._put(ws, "F11", round(b.shares_mm, 3), blue=True)
    MB._put(ws, "F12", "Base case", blue=True)
    if b.rev_build is not None:
        prepare_builds(wb, f)
    sh = Sheet(ws, f)
    sh.looks = looks
    M = _lay_out(sh, f, wb)
    sh.write()
    f.judgment = _judgment(f, M["rows"])
    if "sens" in M:
        head, _, last_ = M["sens"]
        sh.shade(range(head - 1, last_ + 1), list("FGHIJK"), "sens")
    sh.shade([r for k_, r in sh.rows.items() if k_.startswith("a_")], PROJ, "scen")
    head, first, last = M["sens"]
    ws[f"G{first}"] = DataTableFormula(ref=f"G{first}:K{last}", dt2D="1", dtr="1", r1=f"F{M['sens_g']}",
                                       r2=f"F{M['sens_c']}")
    for r in range(first, last + 1):
        for col in "GHIJK":
            ws[f"{col}{r}"].number_format = MONEY
    dv = DataValidation(type="list", formula1=f"$C${M['case_best']}:$C${M['case_weak']}", allow_blank=False)
    ws.add_data_validation(dv)
    dv.add("F12")
    ws.freeze_panes = "D17"
    _segments_tab(wb, f, M)
    _ebitda_tab(wb, f, M)
    _output_tab(wb, f, M)
    _explanations_tab(wb, f, M)
    wb.calculation.iterate = True
    wb.calculation.iterateCount = 100
    wb.calculation.iterateDelta = 0.001
    wb.calculation.fullCalcOnLoad = True
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _lay_out(sh: Sheet, f: Fitted, wb) -> dict:
    """Every row of the Financial model input tab, top to bottom. Returns the rows other tabs need."""
    b = f.b
    M = {}

    def X(key, c):
        return f"{c}{sh[key]}"

    # ---------------------------------------------------------------- income statement
    sh.title("INCOME STATEMENT")
    sh.years()
    sh.skip()
    revs = [i for i in f.is_items if i.kind == "rev"]
    many = len(revs) > 1
    rev_note = ("The 10-K shows revenue on several lines, so each has its own line here (the template has one). Each "
                "grows at the revenue growth rate below." if many else "")
    for i in revs:
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=lambda c, p, n, i=i: f"={p}{{r}}*(1+{X('g_rev', c)})",
               note=(i.note + " " + rev_note).strip() if many else "")
    if many:
        sh.add("rev", "Total revenue", hist=lambda c, p: _sum([X(i.key, c) for i in revs]),
               proj=lambda c, p, n: _sum([X(i.key, c) for i in revs]),
               ltm=lambda: _sum([X(i.key, LTM) for i in revs]), bold=True, blue_hist=False)
    else:
        sh.rows["rev"] = sh[revs[0].key]

    def cost_row(i):
        if i.way == "pct_revenue":
            return lambda c, p, n: f"=-{X('s_' + i.key, c)}*{X('rev', c)}"
        if i.way == "pct_sales":
            return lambda c, p, n: f"=-{X('s_' + i.key, c)}*{X(f.disposal[0].key, c)}"
        return lambda c, p, n: 0.0

    op_rows = []
    cogs = [i for i in f.is_items if i.kind == "cogs"]
    for i in cogs + ([] if f.has_gp else []):
        proj = (lambda c, p, n, i=i: f"=-{X('da_total', c)}*{X('w_' + i.key, c)}") if i.role == "d_and_a" else \
            cost_row(i)
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=proj, note=i.note)
        op_rows.append(i.key)
    if f.has_gp:
        gp_parts = ["rev"] + [i.key for i in cogs]
        sh.add("gp", "Gross Profit", hist=lambda c, p: _sum([X(x, c) for x in gp_parts]),
               proj=lambda c, p, n: _sum([X(x, c) for x in gp_parts]),
               ltm=lambda: _sum([X(x, LTM) for x in gp_parts]), bold=True, blue_hist=False)
    for i in [i for i in f.is_items if i.kind in ("cost", "da", "special")]:
        if i.kind == "da":
            proj = (lambda c, p, n, i=i: f"=-{X('da_total', c)}*{X('w_' + i.key, c)}")
        elif i.kind == "special":
            proj = ((lambda c, p, n, i=i: f"=-{X('s_' + i.key, c)}*{X('rev', c)}") if i.way == "pct_revenue" else
                    (lambda c, p, n: 0.0))
        else:
            proj = cost_row(i)
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=proj, note=i.note)
        op_rows.append(i.key)
    ebit_parts = ["rev"] + op_rows
    sh.add("ebit", "Operating profit (EBIT)", hist=lambda c, p: _sum([X(x, c) for x in ebit_parts]),
           proj=lambda c, p, n: _sum([X(x, c) for x in ebit_parts]),
           ltm=lambda: _sum([X(x, LTM) for x in ebit_parts]), bold=True, blue_hist=False)
    below = [i for i in f.is_items if i.kind == "below"]
    has_int = any(i.way == "debt_schedule" for i in below)
    ints = [i for i in below if i.way in ("debt_schedule", "fleet_interest")]
    int_group = ints if len(ints) > 1 and not all(re.search(r"interest", i.name, re.I) for i in ints) else []
    if int_group:                                        # the interest lines together, under one heading
        k = below.index(int_group[0])
        rest = [i for i in below if i not in int_group]
        below = rest[:k] + int_group + rest[k:]
    for i in below:
        if i.way == "fleet_interest":
            proj = (lambda c, p, n, i=i: f"=IF($F$7=1,-{X('fi_' + i.key, c)}*AVERAGE(" + ",".join(
                X(k_, c) + "," + X(k_, p) for k_ in f.fleet_debt) + "),0)")
        elif i.way == "debt_schedule":
            proj = (lambda c, p, n, i=i: f"=IFERROR(-{X('int_total', c)},0)" +
                    (f"*{round(i.weight, 6)}" if abs(i.weight - 1) > 1e-9 else ""))
        elif i.way == "cash_interest":
            proj = (lambda c, p, n: f"=IFERROR({X('int_cash', c)},0)")
        elif i.way == "history_avg" and getattr(i, "answered", False):     # Projection building: your amount
            proj = (lambda c, p, n, i=i: round(i.value, 1))
        elif i.way == "history_avg":
            proj = (lambda c, p, n, i=i: f"=AVERAGE({f.cols[0]}{{r}}:{f.cols[-1]}{{r}})" if n == 0 else f"={p}{{r}}")
        elif i.way == "grow_rate":                                          # Projection building: your growth
            proj = (lambda c, p, n, i=i: f"={p}{{r}}*(1+{round(i.value, 5)})")
        elif i.way == "zero":
            proj = (lambda c, p, n: 0.0)
        else:
            proj = (lambda c, p, n: f"={p}{{r}}")
        if i.key in f.cost_map:
            proj = _build_below(f, i, sh, X)
        if int_group and i is int_group[0]:
            sh.add(None, "Interest expense:", label_only=True, indent=1)
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=proj, note=i.note, indent=2 if i in int_group else 0)
    if not has_int:                                       # the 10-K has no interest line: the template's own
        sh.add("int_line", "Interest expense", hist={}, proj=lambda c, p, n: f"=IFERROR(-{X('int_total', c)},0)",
               note="The 10-K shows no interest expense line (it is inside another line). The template's interest "
                    "line is kept so the debt schedule's interest reaches net income.")
        below = below + [Item("int_line", "Interest expense", "interest", "below", {}, None, "debt_schedule")]
    pre_parts = ["ebit"] + [i.key for i in below]
    sh.add("pretax", "Pretax profit", hist=lambda c, p: _sum([X(x, c) for x in pre_parts]),
           proj=lambda c, p, n: _sum([X(x, c) for x in pre_parts]),
           ltm=lambda: _sum([X(x, LTM) for x in pre_parts]), bold=True, blue_hist=False)
    tax = next((i for i in f.is_items if i.kind == "tax"), None)
    if tax:
        sh.add(tax.key, tax.name, hist=tax.hist, ltm=tax.ltm,
               proj=lambda c, p, n: f"=-{X('g_tax', c)}*{X('pretax', c)}", note=tax.note)
        sh.rows["tax"] = sh[tax.key]
    else:
        sh.add("tax", "Taxes", hist={}, proj=lambda c, p, n: f"=-{X('g_tax', c)}*{X('pretax', c)}")
    disc = [i for i in f.is_items if i.kind == "disc"]
    for i in disc:
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=lambda c, p, n: 0.0, note=i.note)
    ni_parts = ["pretax", "tax"] + [i.key for i in disc]
    sh.add("ni", "Net income", hist=lambda c, p: _sum([X(x, c) for x in ni_parts]),
           proj=lambda c, p, n: _sum([X(x, c) for x in ni_parts]),
           ltm=lambda: _sum([X(x, LTM) for x in ni_parts]), bold=True, blue_hist=False)
    sh.skip()
    dna = b.hist.get("dna", {})
    sh.add("da", "Depreciation & amortization", hist=dna, ltm=dna.get(LTM),
           proj=lambda c, p, n: f"={X('da_total', c)}")
    sh.add("ebitda", "EBITDA", hist=lambda c, p: f"={X('ebit', c)}+{X('da', c)}",
           proj=lambda c, p, n: f"={X('ebit', c)}+{X('da', c)}", ltm=f"={LTM}{{r}}", bold=True, blue_hist=False)
    sh.specs[-1]["ltm"] = lambda: f"={X('ebit', LTM)}+{X('da', LTM)}"
    sbc = b.hist.get("sbc", {})
    sh.add("sbc", "Stock based compensation", hist=sbc, ltm=sbc.get(LTM),
           proj=lambda c, p, n: f"={p}{{r}}*(1+{X('g_rev', c)})")
    specials = [i.key for i in f.is_items if i.kind == "special"]
    sh.add("addbacks", "EBITDA addbacks", hist=lambda c, p: _sum([f"-{X(x, c)}" for x in specials]),
           proj=lambda c, p, n: _sum([f"-{X(x, c)}" for x in specials]),
           ltm=lambda: _sum([f"-{X(x, LTM)}" for x in specials]), blue_hist=False,
           note=("The special items line above, added back (the template takes them from the company's own list). "
                 "Adjusted EBITDA leaves out one-offs." if specials else ""))
    sh.add("adj", "Adj. EBITDA", hist=lambda c, p: f"=SUM({c}{sh['ebitda']}:{c}{sh['addbacks']})",
           proj=lambda c, p, n: f"=SUM({c}{sh['ebitda']}:{c}{sh['addbacks']})",
           ltm=lambda: f"=SUM({LTM}{sh['ebitda']}:{LTM}{sh['addbacks']})", bold=True, blue_hist=False)
    sh.skip()
    # ---------------------------------------------------------------- growth rates and margins
    sh.add(None, "Growth rates & margins", label_only=True)
    sh.underline.add(sh.r - 1)                       # the template underlines this heading
    sens_col = PROJ[0]
    sh.add("g_rev", "Revenue growth", indent=1, fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"={X('rev', c)}/{X('rev', p)}-1" if p else None,
           proj=lambda c, p, n: f"={X('a_rev', c)}" + (f"+$F${sh['sens_g']}" if c == sens_col else ""))
    if f.has_gp:
        sh.add("g_gp", "Gross profit margin", indent=1, fmt=PCT, blue_hist=False,
               hist=lambda c, p: f"={X('gp', c)}/{X('rev', c)}", proj=lambda c, p, n: f"={X('gp', c)}/{X('rev', c)}")
    shares = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue"]
    tot_share = sum(i.value for i in shares) or 1.0
    for i in shares:
        w = i.value / tot_share
        sh.add("s_" + i.key, f"{i.name} % of revenue", indent=1, fmt=PCT, blue_hist=False,
               hist=lambda c, p, i=i: f"=-{X(i.key, c)}/{X('rev', c)}",
               proj=lambda c, p, n, i=i, w=w: f"={X('a_' + i.key, c)}" + (
                   f"+$F${sh['sens_c']}*{round(w, 6)}" if c == sens_col else ""))
    for i in [i for i in f.is_items if i.way == "pct_sales"]:
        rv = f.disposal[0]
        sh.add("s_" + i.key, f"{i.name} % of {rv.name.lower()}", indent=1, fmt=PCT, blue_hist=False,
               hist=lambda c, p, i=i, rv=rv: f"=IFERROR(-{X(i.key, c)}/{X(rv.key, c)},0)",
               proj=lambda c, p, n, i=i: round(i.value, 5),
               note="New row: the book value of the equipment sold as a share of the money the sales bring in. "
                    "The rest is the gain on the sales.")
    for i in [i for i in f.is_items if i.kind == "special" and i.way == "pct_revenue"]:
        sh.add("s_" + i.key, f"{i.name} % of revenue", indent=1, fmt=PCT, blue_hist=False,
               hist=lambda c, p, i=i: f"=-{X(i.key, c)}/{X('rev', c)}", proj=lambda c, p, n, i=i: round(i.value, 5))
    da_lines = [i for i in f.is_items if i.role == "d_and_a" and i.kind in ("da", "cogs")]
    last = f.cols[-1]
    face = sum(-i.hist.get(last, 0.0) for i in da_lines)
    for i in da_lines:
        w = (-i.hist.get(last, 0.0) / dna[last]) if dna.get(last) else (1.0 / len(da_lines))
        w = min(max(w, 0.0), 1.0) if face <= (dna.get(last) or face) else -i.hist.get(last, 0.0) / face
        sh.add("w_" + i.key, f"{i.name} % of total D&A", indent=1, fmt=PCT, blue_hist=False,
               hist=lambda c, p, i=i: f"=IFERROR(-{X(i.key, c)}/{X('da', c)},0)", proj=lambda c, p, n, w=w: round(w, 5),
               note="New row: the share of total D&A (the memo line below the income statement) that the 10-K shows "
                    "on this line; the rest sits inside the running costs. It splits the schedule's D&A.")
    sh.add("g_tax", "Tax rate", indent=1, fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR(-{X('tax', c)}/{X('pretax', c)},0)", proj=lambda c, p, n: f"={X('a_tax', c)}")
    sh.add("cash_tax", "Cash tax amount", indent=1, blue_hist=False,
           hist=lambda c, p: f"={X('tax', c)}" + "".join(       # the cash flow is blank in actual years
               f"{'-' if i.kind in ('ca', 'nca') else '+'}({X(i.key, c)}-{X(i.key, p)})"
               for i in f.bs_items if i.tag == "dt" and p and c in i.hist and p in i.hist),
           proj=lambda c, p, n: f"={X('tax', c)}+{X('cf_dt', c)}" if sh.has("cf_dt") else f"={X('tax', c)}",
           ltm=lambda: f"={X('tax', LTM)}")
    sh.add("cash_tax_pct", "as a % of pretax income", indent=2, fmt=PCT, blue_hist=False, italic=True,
           hist=lambda c, p: f"=IFERROR(-{X('cash_tax', c)}/{X('pretax', c)},0)",
           proj=lambda c, p, n: f"=IFERROR(-{X('cash_tax', c)}/{X('pretax', c)},0)")
    sh.skip()
    # ---------------------------------------------------------------- balance sheet
    sh.title("BALANCE SHEET")
    sh.years()
    sh.skip()
    BS = f.bs_items
    by = {k_: [i for i in BS if i.kind == k_] for k_ in ("ca", "nca", "cl", "ncl", "eq")}
    classified_a = bool(by["ca"]) and any(re.match(r"total current assets", x.item, re.I)
                                          for x in f.got.statements.of(T.BS))
    classified_l = bool(by["cl"]) and any(re.match(r"total current liabilities", x.item, re.I)
                                          for x in f.got.statements.of(T.BS))
    revolver = next((i for i in BS if i.tag == "revolver"), None)

    def bs_row(i):
        return lambda c, p, n: _bs_formula(f, sh, i, c, p, n, X)

    for i in by["ca"]:
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=bs_row(i), note=i.note)
    if classified_a:
        sh.add("tca", "Total current assets", bold=True, blue_hist=False,
               hist=lambda c, p: _sum([X(i.key, c) for i in by["ca"]]),
               proj=lambda c, p, n: _sum([X(i.key, c) for i in by["ca"]]),
               ltm=lambda: _sum([X(i.key, LTM) for i in by["ca"]]))
    for i in by["nca"]:
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=bs_row(i), note=i.note)
    assets = by["ca"] + by["nca"]
    sh.add("ta", "Total assets", bold=True, blue_hist=False, hist=lambda c, p: _sum([X(i.key, c) for i in assets]),
           proj=lambda c, p, n: _sum([X(i.key, c) for i in assets]), ltm=lambda: _sum([X(i.key, LTM) for i in assets]))
    sh.skip()
    for i in by["cl"]:
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=bs_row(i), note=i.note)
    if revolver is None:
        sh.add("revolver", "Commercial paper / revolver", hist={c: 0.0 for c in f.cols}, ltm=0.0,
               proj=lambda c, p, n: f"={X('rev_end', c)}")
        rev_key = "revolver"
    else:
        rev_key = revolver.key
    cl_keys = [i.key for i in by["cl"]] + (["revolver"] if revolver is None else [])
    if classified_l:
        sh.add("tcl", "Total current liabilities", bold=True, blue_hist=False,
               hist=lambda c, p: _sum([X(x, c) for x in cl_keys]),
               proj=lambda c, p, n: _sum([X(x, c) for x in cl_keys]), ltm=lambda: _sum([X(x, LTM) for x in cl_keys]))
    for i in by["ncl"]:
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=bs_row(i), note=i.note)
    liab = cl_keys + [i.key for i in by["ncl"]]
    sh.add("tl", "Total liabilities", bold=True, blue_hist=False, hist=lambda c, p: _sum([X(x, c) for x in liab]),
           proj=lambda c, p, n: _sum([X(x, c) for x in liab]), ltm=lambda: _sum([X(x, LTM) for x in liab]))
    sh.skip()
    for i in by["eq"]:
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=bs_row(i), note=i.note)
    sh.rows["rv"] = sh[rev_key]
    sh.add("te", "Total equity", bold=True, blue_hist=False, hist=lambda c, p: _sum([X(i.key, c) for i in by["eq"]]),
           proj=lambda c, p, n: _sum([X(i.key, c) for i in by["eq"]]),
           ltm=lambda: _sum([X(i.key, LTM) for i in by["eq"]]))
    sh.skip()
    sh.add("check", "Balance check", italic=True, blue_hist=False,
           hist=lambda c, p: f"=ROUND({X('ta', c)}-{X('tl', c)}-{X('te', c)},3)",
           proj=lambda c, p, n: f"=ROUND({X('ta', c)}-{X('tl', c)}-{X('te', c)},3)",
           ltm=lambda: f"=ROUND({X('ta', LTM)}-{X('tl', LTM)}-{X('te', LTM)},3)")
    sh.skip()
    # working-capital days, the template's way: average balance over the year's revenue or costs
    ar = [i for i in BS if i.way == "days_sales"]
    inv = [i for i in BS if i.way == "days_inventory"]
    ap = [i for i in BS if i.way == "days_payable"]
    cost_keys = [i.key for i in f.is_items if i.kind == ("cogs" if f.has_gp else "cost") or
                 (not f.has_gp and i.kind == "cogs")]
    cost_keys = [x for x in cost_keys if next(i for i in f.is_items if i.key == x).role != "d_and_a"]
    M["cost_keys"] = cost_keys

    def base(c):
        return "(" + "+".join(f"-{X(x, c)}" for x in cost_keys) + ")" if cost_keys else "1"

    for i, label, den in [(x, "Trade A/R Days Sales Outstanding", "rev") for x in ar] + \
                         [(x, "Days Inventory Outstanding", "cost") for x in inv] + \
                         [(x, "Days Payable Outstanding", "cost") for x in ap]:
        lab = label if (len(ar) + len(inv) + len(ap)) == 3 or label.startswith("Trade") else label
        if (den == "rev" and len(ar) > 1) or (den == "cost" and (len(inv) > 1 or len(ap) > 1)):
            lab = f"{label} ({i.name})"
        note = ("" if f.has_gp or den == "rev" else
                "Measured against operating costs: the 10-K shows no cost of sales, so the days use every running "
                "cost (the template uses cost of sales).")
        sh.add("d_" + i.key, lab, italic=True, fmt=DAYS, blue_hist=False, note=note,
               hist=lambda c, p, i=i, den=den: (f"=365*AVERAGE({X(i.key, p)},{X(i.key, c)})/" +
                                                (X('rev', c) if den == "rev" else base(c))) if p else None,
               proj=lambda c, p, n, i=i: round(i.value, 2))
    if ar or ap or inv:
        parts = [("+", "d_" + x.key) for x in ar[:1] + inv[:1]] + [("-", "d_" + x.key) for x in ap[:1]]
        sh.add("ccc", "Cash Conversion Cycle", italic=True, fmt=DAYS, blue_hist=False,
               hist=lambda c, p: ("=" + "".join(f"{s}{X(k_, c)}" for s, k_ in parts).lstrip("+")) if p else None,
               proj=lambda c, p, n: "=" + "".join(f"{s}{X(k_, c)}" for s, k_ in parts).lstrip("+"))
    drivers = [i for i in BS if i.way in ("grow_rate", "pct_revenue", "fleet_debt") and i.tag != "dt"]
    if drivers:
        sh.skip()
        sh.add(None, "Other balance sheet drivers", bold=True, label_only=True,
               note="New rows: the inputs for balance sheet lines the template doesn't have (a growth rate for "
                    "leases that keep growing, a share of revenue for others).")
        for i in drivers:
            if i.way == "fleet_debt":
                sh.add("v_" + i.key, f"{i.name} % of the fleet (net vehicles)", indent=1, fmt=PCT,
                       blue_hist=False,
                       hist=lambda c, p, i=i: "=IFERROR(" + X(i.key, c) + "/(" + "+".join(
                           X(k_, c) for k_ in f.fleet_keys) + "),0)",
                       proj=lambda c, p, n, i=i: round(i.value, 5))
                continue
            lab = f"{i.name}: growth" if i.way == "grow_rate" else f"{i.name} % of revenue"
            sh.add("v_" + i.key, lab, indent=1, fmt=PCT, blue_hist=False,
                   hist=(lambda c, p, i=i: f"=IFERROR({X(i.key, c)}/{X(i.key, p)}-1,0)" if p else None)
                   if i.way == "grow_rate" else (lambda c, p, i=i: f"=IFERROR({X(i.key, c)}/{X('rev', c)},0)"),
                   proj=lambda c, p, n, i=i: round(i.value, 5))
        for i in [i for i in f.is_items if i.way == "fleet_interest"]:
            fd = f.fleet_debt
            sh.add("fi_" + i.key, f"{i.name}: interest rate on the vehicle debt", indent=1, fmt="0.00%",
                   blue_hist=False,
                   hist=lambda c, p, i=i, fd=fd: ("=IFERROR(-" + X(i.key, c) + "/AVERAGE(" + ",".join(
                       X(k_, c) + "," + X(k_, p) for k_ in fd) + "),0)") if p else None,
                   proj=lambda c, p, n, i=i: round(i.value, 5))
    sh.skip()
    # ---------------------------------------------------------------- cash flow statement
    sh.title("CASH FLOW STATEMENT", note=(
        "Worked out from the income statement and the balance sheet: every balance sheet line has its row here (the "
        "change in it), so a line added to the balance sheet adds a row to the cash flow and the balance sheet "
        "balances every projected year. The template has fixed groups (working capital assets, liabilities, other). "
        "As in the template, the actual years are left blank."))
    sh.years()
    sh.skip()
    _cash_flow(f, sh, X, M)
    sh.skip()
    _schedules(f, sh, X, M)
    return M


def _build_below(f: Fitted, i: Item, sh: Sheet, X) -> Callable:
    items, share = f.cost_map[i.key]
    return lambda c, p, n: "=" + _build_sum(f, items, c, sh) + (f"-{share!r}*{X('rev', c)}" if share else "")


def _build_sum(f: Fitted, items: list, c: str, sh: Sheet) -> str:
    """Minus the Cost build's items (the Segment analysis tab), in $000s, for a projected column."""
    at = f._builds_at
    y = f.b.last_year + 1 + PROJ.index(c)
    col = at["col"].get(y)
    k = MB._units(f.a.units)
    cells = [f"'Segment analysis'!{col}{r}" for it in items for r in at["items"].get(it, [])]
    return f"-({'+'.join(cells)})*{k!r}" if cells and col else "0"


def _bs_formula(f: Fitted, sh: Sheet, i: Item, c: str, p: str, n: int, X) -> object:
    way = i.way
    if way == "cash_flow":
        return f"={p}{{r}}+{X('cf_net', c)}"
    if way == "days_sales":
        return f"={X('d_' + i.key, c)}*{X('rev', c)}/365"
    if way in ("days_inventory", "days_payable"):
        keys = [x for x in f.is_items if x.kind == ("cogs" if f.has_gp else "cost") and x.role != "d_and_a"] or \
               [x for x in f.is_items if x.kind == "cogs" and x.role != "d_and_a"]
        base = "+".join(f"-{X(x.key, c)}" for x in keys) or "0"
        return f"={X('d_' + i.key, c)}*({base})/365"
    if way == "grow_revenue":
        return f"={p}{{r}}*(1+{X('g_rev', c)})"
    if way == "grow_rate":
        return f"={p}{{r}}*(1+{X('v_' + i.key, c)})"
    if way == "pct_revenue":
        if i.tag == "dt":
            return f"={X('dt_' + i.key, c)}*{X('rev', c)}"
        return f"={X('v_' + i.key, c)}*{X('rev', c)}"
    if way == "fleet_debt":
        return f"={X('v_' + i.key, c)}*(" + "+".join(X(k_, c) for k_ in f.fleet_keys) + ")"
    if way == "ppe_accum":
        return f"={p}{{r}}+{X('dep', c)}"
    if way == "ppe_gross_r":
        return f"={X('ppe_end', c)}*{round(f.ppe_gshare, 6)}/(1+({round(f.ppe_ratio, 6)}))*{round(i.weight, 6)}"
    if way == "ppe_accum_r":
        return f"=({round(f.ppe_ratio, 6)})*(" + "+".join(X(x.key, c) for x in f.bs_items
                                                         if x.way == "ppe_gross_r") + ")"
    if way == "ppe_gross":
        sold = f"+{X('ppe_sold', c)}" if f.disposal else ""
        return f"={p}{{r}}+({X('capex', c)}{sold})*{round(i.weight, 6)}"
    if way == "ppe_schedule":
        return f"={X('ppe_end', c)}" + (f"*{round(i.weight, 6)}" if abs(i.weight - 1) > 1e-9 else "")
    if way in ("amortize",) or i.tag == "gwi":
        parts = []
        if any(m.role == "goodwill" for m, _ in i.group.members):
            parts.append(X("gw_end", c))
        if any(m.role == "intangibles" for m, _ in i.group.members):
            parts.append(X("in_end", c))
        return "=" + ("+".join(parts) if parts else f"{p}{{r}}")
    if way == "debt_schedule":
        if i.tag == "revolver":
            return f"={X('rev_end', c)}"
        w = f"*{round(i.weight, 6)}" if abs(i.weight - 1) > 1e-9 else ""
        if i.kind == "ncl" and not any(x.tag == "debt" and x.kind != "ncl" for x in f.bs_items):
            return f"=({X('ltd_end', c)}+{X('ltd_cur', c)}){w}"      # no current debt line: it stays in this one
        return f"={X('ltd_end' if i.kind == 'ncl' else 'ltd_cur', c)}{w}"
    if way == "re_roll":
        return f"={X('re_end', c)}"
    if way == "equity_roll":
        sep_treasury = any(x.way == "buybacks" for x in f.bs_items)
        return f"={p}{{r}}+{X('sbc', c)}" + ("" if sep_treasury else f"+{X('bb_total', c)}")
    if way == "buybacks":
        return f"={p}{{r}}+{X('bb_total', c)}"
    if way == "zero":
        return 0.0
    return f"={p}{{r}}"


def _cash_flow(f: Fitted, sh: Sheet, X, M: dict) -> None:
    b = f.b
    BS = f.bs_items

    def delta(i, c, p, sign):
        return f"{'' if sign > 0 else '-'}({X(i.key, c)}-{X(i.key, p)})"

    op = []
    sh.add("cf_ni", "Net income", hist=None,
           proj=lambda c, p, n: f"={X('ni', c)}", blue_hist=False)
    sh.add("cf_da", "Depreciation and amortization", hist=None,
           proj=lambda c, p, n: f"={X('da', c)}", blue_hist=False)
    sh.add("cf_sbc", "Stock based compensation", hist=None,
           proj=lambda c, p, n: f"={X('sbc', c)}", blue_hist=False)
    op += ["cf_ni", "cf_da", "cf_sbc"]
    if f.disposal:
        rv, cs = f.disposal
        sh.add("cf_gain", f"Gain on {rv.name.lower()}", blue_hist=False,
               hist=None,
               proj=lambda c, p, n: f"=-({X(rv.key, c)}+{X(cs.key, c)})",
               note="New row: the company sells used equipment from its fleet. Net income includes the gain on those "
                    "sales, but the cash from them is investing cash (the next section), as in the 10-K's cash flow "
                    "statement, so the gain comes off here.")
        op.append("cf_gain")
    dts = [i for i in BS if i.tag == "dt"]
    if dts:
        def dt(c, p):
            return "=" + "+".join(delta(i, c, p, -1 if i.kind in ("ca", "nca") else 1) for i in dts)
        sh.add("cf_dt", "Deferred taxes", hist=None,
               proj=lambda c, p, n: dt(c, p), blue_hist=False)
        op.append("cf_dt")
    moves = [x for tag in ("wc", "other") for x in BS if x.tag == tag]
    if moves:
        sh.add(None, "Changes in operating assets and liabilities:", label_only=True, indent=1)
    for tag in ("wc", "other"):
        for i in [x for x in BS if x.tag == tag]:
            asset = i.kind in ("ca", "nca")
            lab = i.name
            sh.add("cf_" + i.key, lab, blue_hist=False, indent=2,
                   hist=None,
                   proj=lambda c, p, n, i=i, asset=asset: "=" + delta(i, c, p, -1 if asset else 1))
            op.append("cf_" + i.key)
    cfo = b.hist.get("cfo", {})
    sh.add("cfo", "Cash from operating activities", bold=True, blue_hist=False,
           hist=None,
           proj=lambda c, p, n: f"=SUM({c}{sh[op[0]]}:{c}{sh[op[-1]]})",
           ltm=cfo.get(LTM))
    sh.skip()
    capex = b.hist.get("capex", {})
    inv = ["cf_capex"]
    sh.add("cf_capex", "Capital expenditures", hist=None,
           proj=lambda c, p, n: f"=-{X('capex', c)}", ltm=-capex.get(LTM, 0.0) if capex.get(LTM) else None)
    if f.disposal:
        rv = f.disposal[0]
        sh.add("cf_sold", f"Proceeds from {rv.name.lower()}", blue_hist=False,
               hist=None, proj=lambda c, p, n: f"={X(rv.key, c)}",
               note="New row: the money from selling used equipment, the revenue line of the same name (the 10-K "
                    "shows it as investing cash).")
        inv.append("cf_sold")
    gwi = [i for i in BS if i.tag == "gwi"]
    if gwi:
        def acq(c, p):
            return "=-(" + "+".join(f"{X(i.key, c)}-{X(i.key, p)}" for i in gwi) + f"+{X('amort', c)})"
        sh.add("cf_acq", "Acquisitions and intangible assets", blue_hist=False,
               hist=None, proj=lambda c, p, n: f"=-{X('in_add', c)}",
               note="New row: cash spent on acquisitions and intangible assets. It comes from the additions in the "
                    "goodwill and intangibles schedule (zero unless you add some there).")
        inv.append("cf_acq")
    sh.add("cfi", "Cash from investing activities", bold=True, blue_hist=False,
           hist=None,
           proj=lambda c, p, n: f"=SUM({c}{sh[inv[0]]}:{c}{sh[inv[-1]]})")
    sh.skip()
    fin = []
    debts = [i for i in BS if i.tag in ("debt", "fdebt")]
    if debts:
        sh.add("cf_debt", "Long term debt", blue_hist=False,
               hist=None,
               proj=lambda c, p, n: "=" + "+".join(delta(i, c, p, 1) for i in debts))
        fin.append("cf_debt")
    sh.add("cf_rev", "Revolver", blue_hist=False, hist=None,
           proj=lambda c, p, n: f"={X('rv', c)}-{X('rv', p)}")
    fin.append("cf_rev")
    bb, dv = b.hist.get("buybacks", {}), b.hist.get("dividends", {})
    sh.add("cf_bb", "Share repurchases", hist=None,
           proj=lambda c, p, n: f"={X('bb_total', c)}", ltm=bb.get(LTM))
    sh.add("cf_div", "Common dividends", hist=None,
           proj=lambda c, p, n: f"={X('re_div', c)}", ltm=dv.get(LTM))
    fin += ["cf_bb", "cf_div"]
    eqs = [i for i in BS if i.tag in ("equity", "re")]

    def other_eq(c, p):
        moves = "+".join(f"{X(i.key, c)}-{X(i.key, p)}" for i in eqs) or "0"
        return f"=({moves})-{X('ni', c)}-{X('sbc', c)}-{X('cf_bb', c)}-{X('cf_div', c)}"
    sh.add("cf_eq", "Other equity changes", blue_hist=False, hist=None,
           proj=lambda c, p, n: other_eq(c, p),
           note="New row: equity changes that are not net income, stock-based compensation, buybacks or dividends "
                "(currency moves in other comprehensive income, for example). Zero in projections.")
    fin.append("cf_eq")
    sh.add("cff", "Cash from financing activities", bold=True, blue_hist=False,
           hist=None,
           proj=lambda c, p, n: f"=SUM({c}{sh[fin[0]]}:{c}{sh[fin[-1]]})")
    sh.skip()
    sh.add("cf_net", "Net change in cash during period", bold=True, blue_hist=False,
           hist=None,
           proj=lambda c, p, n: f"={X('cfo', c)}+{X('cfi', c)}+{X('cff', c)}")
    M["wc_rows"] = ["cf_" + i.key for i in BS if i.tag == "wc"]
    M["fin_ex_rev"] = [x for x in fin if x != "cf_rev"]


def _schedules(f: Fitted, sh: Sheet, X, M: dict) -> None:
    b, A = f.b, f.b.assumptions
    last = f.cols[-1]
    dna, dep, capex = b.hist.get("dna", {}), b.hist.get("depreciation", {}), b.hist.get("capex", {})
    gwi = [i for i in f.bs_items if i.tag == "gwi"]
    has_int = any(m.role == "intangibles" for i in gwi for m, _ in i.group.members)
    ppe = [i for i in f.bs_items if i.tag == "ppe"]
    # depreciation of PP&E: all of D&A when there are no intangibles to amortize
    is_dep = {c: sum(-i.hist.get(c, 0.0) for i in f.is_items if i.kind == "da" and
                     re.search(r"depreciation|depletion", i.name, re.I) and
                     not re.search(r"amortization of (acquired |purchased )?intangible", i.name, re.I))
              for c in f.cols}
    dep_h = {c: (min(max(dep.get(c, 0.0), is_dep[c]) or dna.get(c, 0.0), dna.get(c, 0.0)) if has_int
                 else dna.get(c, 0.0)) for c in f.cols}
    am_h = {c: dna.get(c, 0.0) - dep_h[c] for c in f.cols}
    # ---- PP&E
    sh.title("PROPERTY, PLANT & EQUIPMENT", note=(
        "" if has_int else "Changed from the template: the company has no intangible assets on its balance sheet, so "
        "all of D&A is depreciation of PP&E (the template splits off D&A not related to PP&E)."))
    sh.years()
    sh.add(None, "", label_only=True, extra=[(f"{PROJ[0]}{{r}}", "Forecast", "General", False)])
    sh.add("ppe_beg", "Beginning of period", blue_hist=False, hist=lambda c, p: f"={X('ppe_end', p)}" if p else None,
           proj=lambda c, p, n: f"={X('ppe_end', p)}")
    sh.add("capex", "Plus: Capital expenditures" + (" (net of vehicle / equipment sales)" if f.net_capex else ""),
           hist={c: capex.get(c, 0.0) for c in f.cols},
           proj=lambda c, p, n: f"={X('capex_pct', c)}*{X('rev', c)}",
           note=("Changed from the template: capex less the money from selling used vehicles or equipment. The "
                 "company buys and sells a large part of its fleet every year, so what it spends net of sales is what "
                 "drives PP&E and cash; gross purchases would overstate both." if f.net_capex else ""))
    sh.add("dep", "Less: Depreciation", hist={c: -dep_h[c] for c in f.cols},
           proj=(lambda c, p, n: f"=-({X('dep_pct', c)}*{X('ppe_beg', c)})") if f.net_capex else
           (lambda c, p, n: f"=-({X('dep_pct', c)}*{X('capex', c)})"))
    last_ppe = "dep"
    if f.disposal:
        cs = f.disposal[1]
        sh.add("ppe_sold", "Less: Book value of equipment sold", blue_hist=False,
               hist=lambda c, p: f"={X(cs.key, c)}", proj=lambda c, p, n: f"={X(cs.key, c)}",
               note="New row: used equipment the company sold leaves PP&E at its book value (the cost line of the "
                    "same name on the income statement).")
        last_ppe = "ppe_sold"
    ppe_cells = (lambda c: "+".join(X(i.key, c) for i in ppe) or "0")
    sh.add("ppe_end", "End of period", bold=True, blue_hist=False, hist=lambda c, p: f"={ppe_cells(c)}",
           proj=lambda c, p, n: f"=SUM({c}{sh['ppe_beg']}:{c}{sh[last_ppe]})",
           note=(("The 10-K shows gross property lines and accumulated depreciation separately: capex goes into the "
                  "gross lines (each by its share) and depreciation into accumulated depreciation, so the lines add up "
                  "to this total." if any(i.way == "ppe_accum" for i in ppe) else
                  "Several PP&E lines on the balance sheet: the schedule runs on their total and each line keeps its "
                  f"{f.b.last_year} share.") if len(ppe) > 1 else ""))
    sh.skip()
    dc = A["dep_capex"].values[0]
    ratio = (dep_h[last] / capex[last]) if capex.get(last) else (dc if dc is not None else 1.0)
    if f.net_capex:                                  # a fleet: depreciation follows the fleet, not the year's buying
        ends = {c: sum(i.hist.get(c, 0.0) for i in ppe) for c in f.cols}
        rates = [dep_h[c] / ends[pc] for pc, c in zip(f.cols, f.cols[1:]) if ends.get(pc)][-3:]
        rate = _median(rates) or 0.15
        f.inputs["dep"] = (rate, f"held at the middle of {_span(f)}'s depreciation as a share of the fleet at the "
                                 f"start of the year, {_pct(rate)}")
        sh.add("dep_pct", "Depreciation as a % of beginning PP&E", fmt=PCT, blue_hist=False,
               hist=lambda c, p: f"=IFERROR(-{X('dep', c)}/{X('ppe_beg', c)},0)" if p else None,
               proj=lambda c, p, n, rate=rate: round(rate, 5),
               note="Changed from the template's 'D&A as a % of capex': the company's vehicles lose value every year "
                    "whether or not it buys new ones, so depreciation is a share of the fleet it owns at the start of "
                    "the year.")
    elif getattr(A["dep_capex"], "answered", False):         # Projection building: your answer, year by year
        dvals = [v if v is not None else ratio for v in A["dep_capex"].values]
        f.inputs["dep"] = (dvals[0], A["dep_capex"].why)
        sh.add("dep_pct", "D&A related to PP&E as a % of capex", fmt=PCT, blue_hist=False,
               hist=lambda c, p: f"=IFERROR(-{X('dep', c)}/{X('capex', c)},0)",
               proj=lambda c, p, n: round(dvals[n], 5))
    else:
        f.inputs["dep"] = (ratio, A["dep_capex"].why)
        sh.add("dep_pct", "D&A related to PP&E as a % of capex", fmt=PCT, blue_hist=False,
               hist=lambda c, p: f"=IFERROR(-{X('dep', c)}/{X('capex', c)},0)",
               proj=lambda c, p, n: round(ratio, 5) if n == 0 else f"={p}{{r}}")
    rv = _rev(f)
    cx = _median([capex.get(c, 0.0) / rv[c] for c in f.cols[-3:] if rv.get(c) and capex.get(c)])
    if cx is None:
        cx = A["capex"].values[0] or 0.0
    cxs = [cx] * 5
    if getattr(A["capex"], "answered", False):               # Projection building: your answer, year by year
        cxs = [v if v is not None else cx for v in A["capex"].values]
        cx = cxs[0]
        f.inputs["capex"] = (cx, A["capex"].why)
    else:
        f.inputs["capex"] = (cx, f"held at the middle of {_span(f)}'s capex as a share of revenue, {_pct(cx)}" +
                             (" (net of the money from selling used vehicles / equipment)" if f.net_capex else ""))
    f._capex_base = cxs
    weak_cx = (getattr(b, "weak", None) or {}).get("capex")
    sh.add("capex_pct", "Capex as a % of revenue", fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR({X('capex', c)}/{X('rev', c)},0)",
           proj=(lambda c, p, n: f"={X('a_capex', c)}") if weak_cx else (lambda c, p, n: round(cxs[n], 5)))
    sh.skip()
    # ---- total D&A
    sh.title("IMPUTING TOTAL DEPRECIATION & AMORTIZATION")
    rev = _rev(f)
    am_pct = _median([am_h[c] / rev[c] for c in f.cols[-3:] if rev.get(c)]) or 0.0
    am_vals = [am_pct] * 5
    if "other_da" in A and getattr(A["other_da"], "answered", False):    # Projection building
        am_vals = [v if v is not None else am_pct for v in A["other_da"].values]
        am_pct = am_vals[0]
    f.inputs["amort"] = am_pct
    if has_int:
        sh.add("amort", "Amortization of intangible assets", hist=am_h,
               proj=lambda c, p, n: f"=MIN({X('in_beg', c)},{X('amort_pct', c)}*{X('rev', c)})",
               note="Changed from the template's 'D&A not related to PP&E': it is the amortization of the intangible "
                    "assets, and it stops when they are used up (it can't take them below zero).")
        sh.add("amort_pct", "as % of revenue", fmt=PCT, indent=1, blue_hist=False,
               hist=lambda c, p: f"=IFERROR({X('amort', c)}/{X('rev', c)},0)", proj=lambda c, p, n: round(am_vals[n], 5))
    else:
        sh.add("amort", "D&A not related to PP&E", hist={c: 0.0 for c in f.cols}, proj=lambda c, p, n: 0.0)
    sh.add("da_total", "Depreciation & Amortization - Total", bold=True, blue_hist=False,
           hist=lambda c, p: f"={X('da', c)}", proj=lambda c, p, n: f"=-{X('dep', c)}+{X('amort', c)}")
    sh.skip()
    # ---- goodwill and intangibles (replaces the template's other non-current assets schedule)
    if gwi:
        gw = {c: sum((ln.values.get(_yr(f)[c]) or 0.0) for i in gwi for ln, _ in i.group.members
                     if ln.role == "goodwill") for c in f.cols}
        ia = {c: sum((ln.values.get(_yr(f)[c]) or 0.0) for i in gwi for ln, _ in i.group.members
                     if ln.role == "intangibles") for c in f.cols}
        sh.title("GOODWILL & INTANGIBLE ASSETS", note=(
            "Changed from the template's 'Other non-current assets' schedule: goodwill and intangibles have their own "
            "schedule. Goodwill is held flat (it only changes with acquisitions or write-downs); intangible assets "
            "fall by their amortization, which is part of D&A, plus any additions you enter."))
        sh.years()
        sh.add("gw_end", "Goodwill", hist=gw, proj=lambda c, p, n: f"={p}{{r}}")
        sh.add("in_beg", "Intangible assets: beginning of period", blue_hist=False,
               hist=lambda c, p: f"={X('in_end', p)}" if p else None, proj=lambda c, p, n: f"={X('in_end', p)}")
        sh.add("in_am", "Less: Amortization", blue_hist=False, hist=lambda c, p: f"=-{X('amort', c)}",
               proj=lambda c, p, n: f"=-{X('amort', c)}")
        deals = getattr(b, "deals", None) or {}
        sh.add("in_add", "Plus: Additions (acquisitions, purchased intangibles)", blue_hist=False,
               hist=lambda c, p: f"={X('in_end', c)}-{X('in_beg', c)}-{X('in_am', c)}" if p else None,
               proj=lambda c, p, n: round(deals.get(b.last_year + 1 + n, 0.0), 0),
               note=("Projection building: the deals you answered. A purchase adds its price here (paid in cash "
                     "through 'Acquisitions and intangible assets'); a sale takes the money received out of goodwill "
                     "and intangibles (a simplification: the business's book value leaves at the price)."
                     if any(deals.values()) else ""))
        sh.add("in_end", "Intangible assets: end of period", bold=True, hist=ia,
               proj=lambda c, p, n: f"=SUM({c}{sh['in_beg']}:{c}{sh['in_add']})")
        sh.skip()
    # ---- retained earnings
    sh.title("RETAINED EARNINGS")
    sh.years()
    re_i = next((i for i in f.bs_items if i.tag == "re"), None)
    dv = b.hist.get("dividends", {})
    sh.add("re_beg", "Beginning of period", blue_hist=False, hist=lambda c, p: f"={X('re_end', p)}" if p else None,
           proj=lambda c, p, n: f"={X('re_end', p)}")
    sh.add("re_ni", "Plus: Net income", blue_hist=False, hist=lambda c, p: f"={X('ni', c)}",
           proj=lambda c, p, n: f"={X('ni', c)}")
    sh.add("re_div", "Less: Dividends", hist={c: dv.get(c, 0.0) for c in f.cols},
           proj=lambda c, p, n: f"={X('re_ni', c)}*{X('payout', c)}")
    sh.add("re_end", "End of period", bold=True, blue_hist=False,
           hist=(lambda c, p: f"={X(re_i.key, c)}") if re_i else {c: 0.0 for c in f.cols},
           proj=lambda c, p, n: f"=SUM({c}{sh['re_beg']}:{c}{sh['re_div']})")
    sh.skip()
    sh.add("payout", "Dividend payout ratio", fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR({X('re_div', c)}/{X('re_ni', c)},0)",
           proj=lambda c, p, n: round(A["payout"].values[n], 4))
    sh.skip()
    # ---- share repurchases
    bb = b.hist.get("buybacks", {})
    sh.title("SHARE REPURCHASES")
    sh.add("bb_total", "Total repurchases", hist={c: bb.get(c, 0.0) for c in f.cols},
           proj=lambda c, p, n: f"={X('bb_pct', c)}*{X('ni', c)}")
    weak_bb = (getattr(b, "weak", None) or {}).get("buybacks")
    sh.add("bb_pct", "% of NI", fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR({X('bb_total', c)}/{X('ni', c)},0)",
           proj=(lambda c, p, n: f"={X('a_bb', c)}") if weak_bb else
           (lambda c, p, n: round(A["buybacks"].values[n], 4)))
    sh.skip()
    # ---- deferred tax
    dts = [i for i in f.bs_items if i.tag == "dt"]
    if dts:
        sh.title("Deferred Tax")
        for i in dts:
            sh.add("dt_" + i.key, f"{i.name} (% of revenue)", fmt=PCT, blue_hist=False,
                   hist=lambda c, p, i=i: f"=IFERROR({X(i.key, c)}/{X('rev', c)},0)",
                   proj=lambda c, p, n, i=i: round(i.value, 5))
        sh.skip()
    # ---- revolver
    sh.title("REVOLVER (MODEL PLUG)")
    sh.years()
    sh.skip()
    sh.add(None, "Revolver needs analysis", label_only=True)
    cash = [i for i in f.bs_items if i.tag == "cash"]
    cash_cells = (lambda c: "+".join(X(i.key, c) for i in cash) or "0")
    sh.add("rn_bop", "Cash at beginning of period (BOP)", blue_hist=False, proj=lambda c, p, n: f"={cash_cells(p)}")
    sh.add("rn_ops", "Cash from operating and investing activities", blue_hist=False,
           proj=lambda c, p, n: f"={X('cfo', c)}+{X('cfi', c)}")
    sh.add("rn_fin", "Cash from financing activities without LOC", blue_hist=False,
           proj=lambda c, p, n: "=" + "+".join(X(x, c) for x in M["fin_ex_rev"]))
    sh.add("min_cash", "Less: Minimum cash balance", proj=lambda c, p, n: round(A["min_cash"].values[n], 0))
    sh.add("rn_avail", "Cash available to pay down (draw from) revolver", blue_hist=False,
           proj=lambda c, p, n: f"={X('rn_bop', c)}+{X('rn_ops', c)}+{X('rn_fin', c)}-{X('min_cash', c)}")
    sh.skip()
    sh.add(None, "Commercial paper / Revolver", bold=True, label_only=True)
    sh.add("rev_beg", "Beginning of period", blue_hist=False, proj=lambda c, p, n: f"={X('rev_end', p)}")
    sh.add("rev_draw", "Draw / (paydown)", blue_hist=False,
           proj=lambda c, p, n: f"=-MIN(0,{X('rn_avail', c)}-{X('rev_beg', c)})-{X('rev_beg', c)}")
    sh.add("rev_disc", "Discretionary borrowing / (paydown)", proj=lambda c, p, n: 0.0)
    sh.add("rev_end", "End of period", bold=True, blue_hist=False,
           hist=lambda c, p: f"={X('rv', c)}", proj=lambda c, p, n: f"=IF($F$7=1,SUM({c}{sh['rev_beg']}:"
                                                                    f"{c}{sh['rev_disc']}),0)")
    sh.add(None, "Debt balance:", italic=True, label_only=False, blue_hist=False,
           proj=lambda c, p, n: f'=IF({X("rev_end", c)}<0,"Negative Debt","OK")', fmt="General")
    sh.skip()
    # ---- interest
    sh.title("INTEREST EXPENSE AND INTEREST INCOME")
    fy_int = sh.r                                    # this section's fiscal year row
    sh.years()
    sh.skip()
    debts = [i for i in f.bs_items if i.tag == "debt"]
    lt = [i for i in debts if i.kind == "ncl"]
    cur = [i for i in debts if i.kind != "ncl"]
    int_keys = [i.key for i in f.is_items if i.way == "debt_schedule"] or ["int_line"]
    int_key = int_keys[0]
    sh.add("int_total", "Total interest expense (from I/S)", blue_hist=False,
           hist=lambda c, p: "=-(" + "+".join(X(k_, c) for k_ in int_keys) + ")" if sh.has(int_key) else None,
           proj=lambda c, p, n: f"={X('rv_int', c)}+{X('ltd_int', c)}")
    sh.skip()
    sofr = b.sofr
    fed_path = all(c in sofr for c in PROJ)
    sh.add("sofr", "SOFR (Secured Overnight Financing Rate) (S)", fmt="0.00%",
           hist={c: sofr[c] for c in f.cols if c in sofr},
           proj=lambda c, p, n: (round(sofr[c], 5) if fed_path or (n == 0 and "I" in sofr) else f"={p}{{r}}+$P${{r}}"),
           extra=[("P{r}", 0.0 if fed_path else MB.SOFR_STEP, "0.00%", True)],
           note=("Changed from the template: instead of today's SOFR stepping down 0.25% a year, each projected year "
                 "is the average SOFR expected over that fiscal year, from the Fed's own projections (FRED). "
                 + b.sofr_why[0].upper() + b.sofr_why[1:] + ". The step in column P is 0; type over any year to use "
                 "your own view." if fed_path else ""))
    sh.skip()
    sh.add(None, "Commercial Paper/ Revolver", bold=True, label_only=True)
    sh.add("rv_rate", "Weighted average interest rate", fmt="0.00%", blue_hist=False,
           hist=lambda c, p: f"={X('sofr', c)}+$P${{r}}", proj=lambda c, p, n: f"={X('sofr', c)}+$P${{r}}",
           extra=[("P{r}", round(f.debt["revolver"], 5) if f.debt.get("revolver") else 0.02, "0.00%", True)],
           note=("Changed from the template: the margin over SOFR in column P is the revolver's own, from the 10-K's "
                 f"debt note ({f.debt['revolver_why'][f.debt['revolver_why'].index(':') + 2:]}), not the template's 2%."
                 if f.debt.get("revolver") else ""))
    sh.add("rv_bal", "End of period balance (from B/S)", blue_hist=False, hist=lambda c, p: f"={X('rv', c)}",
           proj=lambda c, p, n: f"={X('rv', c)}")
    sh.add("rv_int", "Interest expense", blue_hist=False,
           proj=lambda c, p, n: f"=IF($F$7=1,AVERAGE({X('rv_bal', p)},{X('rv_bal', c)})*{X('rv_rate', c)},0)")
    sh.skip()
    sh.add(None, "Long term debt", bold=True, label_only=True)
    lt_cells = (lambda c: "+".join(X(i.key, c) for i in lt) or "0")
    cur_cells = (lambda c: "+".join(X(i.key, c) for i in cur) or "0")
    sh.add("ltd_beg", "Beginning long term debt", blue_hist=False,
           hist=lambda c, p: f"={X('ltd_end', p)}" if p else None, proj=lambda c, p, n: f"={X('ltd_end', p)}")
    sh.add("ltd_am", "Amortization payments", blue_hist=False,
           proj=lambda c, p, n: f"={X('ltd_beg', c)}*{X('ltd_am_pct', c)}")
    sh.add("ltd_cur", "Current portion of LT debt", blue_hist=False, hist=lambda c, p: f"={cur_cells(c)}",
           proj=lambda c, p, n: f"={X('ltd_beg', c)}*{X('ltd_cur_pct', c)}")
    sh.add("ltd_iss", "Issuance (retirement)", blue_hist=False,
           hist=lambda c, p: (f"={X('ltd_end', c)}-{X('ltd_beg', c)}+{X('ltd_cur', c)}+{X('ltd_am', c)}"
                              if p else None),
           proj=lambda c, p, n: f"={X('ltd_beg', c)}*{X('ltd_iss_pct', c)}")
    sh.add("ltd_end", "Ending long term debt", bold=True, blue_hist=False, hist=lambda c, p: f"={lt_cells(c)}",
           proj=lambda c, p, n: f"={X('ltd_beg', c)}-{X('ltd_am', c)}-{X('ltd_cur', c)}+{X('ltd_iss', c)}",
           note=("Several debt lines on the balance sheet: the schedule runs on their total and each line keeps its "
                 f"{f.b.last_year} share." if len(lt) > 1 or len(cur) > 1 else ""))
    sh.skip()
    sh.add("ltd_am_pct", "Amortization as a % of debt", fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR({X('ltd_am', c)}/{X('ltd_beg', c)},0)" if p else None,
           proj=lambda c, p, n: round(A["amortization"].values[n], 5))
    sh.add("ltd_iss_pct", "Issuance (retirement)", fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR({X('ltd_iss', c)}/{X('ltd_beg', c)},0)" if p else None,
           proj=lambda c, p, n: round(A["issuance"].values[n], 5))
    sh.add("ltd_cur_pct", "Current portion as % of debt", fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR({X('ltd_cur', c)}/{X('ltd_beg', c)},0)" if p else None,
           proj=lambda c, p, n: round(A["current_portion"].values[n], 5))
    sh.skip()
    sh.add("debt_total", "Total debt (including current portion)", blue_hist=False,
           hist=lambda c, p: f"={X('ltd_end', c)}+{X('ltd_cur', c)}",
           proj=lambda c, p, n: f"={X('ltd_end', c)}+{X('ltd_cur', c)}")
    rate = A["debt_rate"].values[0]
    used = bool(f.debt.get("used"))
    rates = None
    if getattr(A["debt_rate"], "answered", False):           # Projection building: your rate, year by year
        rates = [v if v is not None else rate for v in A["debt_rate"].values]
        used = False
    sh.add("ltd_rate", "Weighted average interest rate", fmt="0.00%", blue_hist=False,
           hist=lambda c, p: (f"=IFERROR({X('ltd_int', c)}/AVERAGE({X('debt_total', p)},{X('debt_total', c)}),0)"
                              if p else None),
           proj=lambda c, p, n: (round(rates[n], 5) if rates else f"={c}{sh['dn_avg']}+$P${{r}}" if used else
                                 round(rate, 5) if n == 0 else f"={p}{{r}}+$P${{r}}"),
           extra=[("P{r}", 0.0, "0.00%", True)],
           note=("Changed from the template: each projected year's rate is the weighted rate of the company's own "
                 "debt that year, from the table below (DEBT IN THE 10-K'S DEBT NOTE): bonds at their coupons until "
                 "due, loans at that year's SOFR plus their margin, and debt that comes due refinanced at today's "
                 "market yield. Column P adds a change of your own." if used else ""))
    sh.add("ltd_int", "Interest expense", blue_hist=False,
           hist=lambda c, p: f"={X('int_total', c)}" if sh.has(int_key) else None,
           proj=lambda c, p, n: f"=IF($F$7=1,{X('ltd_rate', c)}*AVERAGE({X('debt_total', p)},{X('debt_total', c)}),0)")
    sh.skip()
    if any(i.way == "cash_interest" for i in f.is_items):
        ci = next(i for i in f.is_items if i.way == "cash_interest")
        sh.add(None, "Interest rate on cash", bold=True, label_only=True)
        sh.add("cash_rate", "Weighted average interest rate on cash", fmt="0.00%", blue_hist=False,
               hist=lambda c, p: (f"=IFERROR({X(ci.key, c)}/AVERAGE({cash_cells(p)},{cash_cells(c)}),0)"
                                  if p else None),
               proj=lambda c, p, n: f"=MAX(0,{X('sofr', c)}+$P${{r}})",
               extra=[("P{r}", round(A["cash_spread"].values[0], 5), "0.00%", True)])
        sh.add("int_cash", "Interest income", blue_hist=False, hist=lambda c, p: f"={X(ci.key, c)}",
               proj=lambda c, p, n: f"=IF($F$7=1,AVERAGE({cash_cells(p)},{cash_cells(c)})*{X('cash_rate', c)},0)")
        sh.skip()
    if used:
        _debt_table(f, sh, fy_int)
    # ---- sensitivity
    sh.title("SENSITIVITY ANALYSIS", note=(
        "Changed from the template: net income in the first forecast year as revenue growth and operating costs "
        "(as a share of revenue) move from the case selected above (the template moved gross margin, which a 10-K "
        "with costs by type doesn't have). The two blue cells at the left are the table's inputs: leave them at 0."))
    sh.skip()
    sh.add("sens_g", "First forecast year: revenue growth change", fmt=PCT, label_only=True,
           extra=[("F{r}", 0.0, PCT, True)])
    sh.add("sens_c", "First forecast year: operating costs change (% of revenue)", fmt=PCT, label_only=True,
           extra=[("F{r}", 0.0, PCT, True)])
    sh.skip()
    sh.add(None, "First forecast year net income  sensitivity", label_only=True,
           extra=[("G{r}", "Revenue growth change", "General", False)])
    growth = [-0.05, -0.025, 0.0, 0.025, 0.05]
    cost = [-0.02, -0.01, 0.0, 0.01, 0.02]
    cells = [("F{r}", f"={PROJ[0]}{{NI}}", MONEY, False)] + [
        (f"{get_column_letter(7 + j)}{{r}}", g, "0.0%;\\(0.0%\\)", True) for j, g in enumerate(growth)]
    sh.add("sens_head", "", label_only=True, extra=cells)
    for k_, d in enumerate(cost):
        lab = "Operating costs change" if k_ == 2 else ""
        sh.add("sens_" + str(k_), lab, label_only=True, extra=[("F{r}", d, "0.0%;\\ \\(0.0%\\)", True)])
    M["sens"] = (sh["sens_head"], sh["sens_0"], sh["sens_" + str(len(cost) - 1)])
    M["sens_g"], M["sens_c"] = sh["sens_g"], sh["sens_c"]
    sh.skip()
    # ---- scenarios
    sh.title("SCENARIO ANALYSIS", note=(
        "Changed from the template: the cases are under the years they apply to, and there is a case block for each "
        "of the company's cost lines (the template had gross margin, R&D and SG&A). Pick the case in cell F12."))
    sh.skip()
    sh.add("active", "Active case:", label_only=True, extra=[("D{r}", "=$F$12", "General", False)])
    sh.years()
    blocks = _scenario_blocks(f, sh, X)
    for key, label, *_ in blocks:
        sh.add("a_" + key, label, fmt=PCT, indent=1, blue_hist=False,
               proj=lambda c, p, n, key=key: f"=INDEX({c}{sh['b_' + key]}:{c}{sh['w_' + key + '_c']},"
                                             f"MATCH($F$12,$C${sh['b_' + key]}:$C${sh['w_' + key + '_c']},0))")
    sh.skip()
    first = True
    for key, label, base_fn, step, *rest in blocks:
        weak = rest[0] if rest else None
        sh.add(None, label, bold=True, indent=1, label_only=True)
        sh.add("b_" + key, CASES[0], fmt=PCT, indent=2, blue_hist=False,
               proj=lambda c, p, n, key=key: f"={X('base_' + key, c)}+$F${{r}}", extra=[("F{r}", step[0], PCT, True)])
        sh.add("base_" + key, CASES[1], fmt=PCT, indent=2, blue_hist=False, proj=base_fn)
        if weak:                                      # the downside you answered in Projection building
            sh.add("w_" + key + "_c", CASES[2], fmt=PCT, indent=2, blue_hist=False,
                   proj=lambda c, p, n, key=key, weak=weak: f"={X('base_' + key, c)}+({round(weak[n], 5)})+$F${{r}}",
                   extra=[("F{r}", 0.0, PCT, True)],
                   note="Projection building: the Weak case is your Downside answers (the change from the Base case "
                        "in each year); column F adds a change of your own.")
        else:
            sh.add("w_" + key + "_c", CASES[2], fmt=PCT, indent=2, blue_hist=False,
                   proj=lambda c, p, n, key=key: f"={X('base_' + key, c)}+$F${{r}}",
                   extra=[("F{r}", step[1], PCT, True)])
        if first:
            M["case_best"], M["case_weak"] = sh["b_" + key], sh["w_" + key + "_c"]
            first = False
    for k_ in ("sens_head",):
        for s in sh.specs:
            if s["r"] == sh[k_]:
                s["extra"] = [(cell, (v.replace("{NI}", str(sh["ni"])) if isinstance(v, str) else v), fmt, bl)
                              for cell, v, fmt, bl in s["extra"]]
    M["rows"] = sh.rows
    M["sheet"] = sh


def _scenario_blocks(f: Fitted, sh: Sheet, X) -> list:
    """[(key, label, base case formula, (best step, weak step))]."""
    out = []
    if f.b.rev_build is not None:
        at = f._builds_at

        def rev_base(c, p, n):
            y = f.b.last_year + 1 + n
            col = at["col"].get(y)
            return f"='Segment analysis'!{col}{at['growth']}" if col else MB.LONG_RUN_GROWTH
    else:
        seg_cols = ["H", "I", "J", "K", "L"]

        def rev_base(c, p, n):
            return f"='Segment analysis'!{seg_cols[n]}27"
    weak = getattr(f.b, "weak", None) or {}
    out.append(("rev", "Revenue growth", rev_base, (REV_STEP, -REV_STEP), weak.get("rev")))
    shares = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue"]
    tot = sum(i.value for i in shares) or 1.0
    for i in shares:
        step = round(COST_STEP * i.value / tot, 5)
        if i.key in f.cost_map:
            items, unc = f.cost_map[i.key]

            def base(c, p, n, items=items, unc=unc):
                got = _build_sum(f, items, c, sh)
                cost = got[1:] if got.startswith("-") else "0"
                return f"=({cost})/{X('rev', c)}" + (f"+{unc!r}" if unc else "")
        else:
            def base(c, p, n, i=i):
                return round(i.value, 5)
        wm = weak.get("margin")
        out.append((i.key, f"{i.name} % of revenue", base, (-step, step),
                    [round(d * i.value / tot, 6) for d in wm] if wm else None))
    tax = next((i for i in f.is_items if i.kind == "tax"), None)
    rate = tax.value if tax else 0.25
    out.append(("tax", "Effective Tax", lambda c, p, n: round(rate, 5), (-TAX_STEP, TAX_STEP)))
    if weak.get("capex"):
        cxs = getattr(f, "_capex_base", None) or [f.inputs["capex"][0]] * 5
        out.append(("capex", "Capex % of revenue", lambda c, p, n, cxs=cxs: round(cxs[n], 5), (0.0, 0.0),
                    [b_ * (k - 1.0) for k, b_ in zip(weak["capex"], cxs)]))
    if weak.get("buybacks"):
        bbs = [v or 0.0 for v in f.b.assumptions["buybacks"].values]
        out.append(("bb", "Repurchases % of net income", lambda c, p, n, bbs=bbs: round(bbs[n], 4), (0.0, 0.0),
                    [b_ * (k - 1.0) for k, b_ in zip(weak["buybacks"], bbs)]))
    return out


# --------------------------------------------------------------------------------------------- the other tabs
def _segments_tab(wb, f: Fitted, M: dict) -> None:
    if f.b.rev_build is None:
        MB._segment_tab(wb, f.b)


def prepare_builds(wb, f: Fitted) -> None:
    """The Segment analysis tab from the Revenue and Cost builds (written before the model, which links to it)."""
    from . import build_excel
    name = "Segment analysis"
    at_index = wb.sheetnames.index(name)
    wb.remove(wb[name])
    ws = wb.create_sheet(name, at_index)
    f._builds_at = build_excel.one_sheet(ws, f.b.rev_build, f.b.cost_build, f.b.company)


def _ebitda_tab(wb, f: Fitted, M: dict) -> None:
    ws = wb["Adjusted EBITDA"]
    R = M["rows"]
    q = f"'{IN}'!"
    h = f.cols[-2:]
    fy = next(v for k_, v in R.items() if k_.startswith("fy"))
    fd = next(v for k_, v in R.items() if k_.startswith("fd"))
    ws["D3"], ws["E3"] = f"={q}{h[0]}{fy}", f"={q}{h[1]}{fy}"
    ws["D4"], ws["E4"], ws["F4"] = f"={q}{h[0]}{fd}", f"={q}{h[1]}{fd}", f"={q}{LTM}{fd}"
    if not f.ltm_ok:
        ws["F4"] = "not built"
    for c in ("D4", "E4", "F4"):
        ws[c].number_format = "m/d/yy;@"
    ws["D6"], ws["E6"], ws["F6"] = (f"={q}{h[0]}{R['ebitda']}", f"={q}{h[1]}{R['ebitda']}",
                                    f"={q}{LTM}{R['ebitda']}")
    sbc = f.b.hist.get("sbc", {})
    items = [("Stock-based compensation", {c: sbc.get(c, 0.0) for c in h + [LTM]})]
    yr = _yr(f)
    for i in f.is_items:
        if i.kind != "special":
            continue
        for ln, _ in i.group.members:
            s = f.got.signs.get((T.IS, ln.item), -1)
            vals = {c: -(ln.values.get(yr[c]) or 0.0) * s for c in h}
            lt = f.got.ltm.get((T.IS, ln.item))
            vals[LTM] = -(lt or 0.0) * s
            if any(abs(v) > 0 for v in vals.values()):
                items.append((ln.item, vals))
    for k_ in range(10):
        r = 7 + k_
        for col in ("C", "D", "E", "F"):
            ws[f"{col}{r}"] = None
        if k_ < len(items):
            name, vals = items[k_]
            MB._put(ws, f"C{r}", name, blue=True)
            for col, src in (("D", h[0]), ("E", h[1]), ("F", LTM)):
                if col == "F" and not f.ltm_ok:
                    continue
                MB._put(ws, f"{col}{r}", round(vals.get(src, 0.0), 3), MONEY, blue=True)
    for col in ("D", "E", "F"):
        ws[f"{col}18"] = f"=SUM({col}6:{col}16)"
        ws[f"{col}18"].number_format = MONEY
        ws[f"{col}6"].number_format = MONEY
    if not f.ltm_ok:                                 # the LTM columns (F, and CREDIT's LTM in H) stay empty
        ws["F6"] = ws["F18"] = ws["F20"] = None
        for r in (4, 6, 18, 20) + tuple(range(7, 17)):
            ws[f"H{r}"] = None


def _sum_rows(q: str, c: str, keys: list, R: dict) -> str:
    return "+".join(f"{q}{c}{R[k_]}" for k_ in keys) or "0"


def _output_tab(wb, f: Fitted, M: dict) -> None:
    ws = wb["Output"]
    R = M["rows"]
    q = f"'{IN}'!"
    BS = f.bs_items
    keys = lambda pred: [i.key for i in BS if pred(i)]   # noqa: E731
    cash = keys(lambda i: i.tag == "cash")
    debt = keys(lambda i: i.tag in ("debt", "fdebt"))
    ar = keys(lambda i: i.role == "receivables")
    inv = keys(lambda i: i.role == "inventory")
    ap = keys(lambda i: i.role == "payables")
    ppe = keys(lambda i: i.tag == "ppe")
    defrev = keys(lambda i: re.search(r"deferred revenue|contract liabilit|unearned", i.name, re.I) is not None)
    re_ = keys(lambda i: i.tag == "re")
    oci = keys(lambda i: re.search(r"comprehensive", i.name, re.I) is not None and len(i.group.members) == 1)
    common = keys(lambda i: i.tag == "equity" and i.key not in oci)
    pension = keys(lambda i: i.role == "pension")
    ca = keys(lambda i: i.kind == "ca") or ar + inv + cash
    cl = keys(lambda i: i.kind == "cl") + (["revolver"] if "revolver" in R else [])

    def s(c, ks):
        return _sum_rows(q, c, ks, R)

    LT = LTM if f.ltm_ok else f.cols[-1]             # no LTM: the latest 10-K's balances
    ws["C3"] = "PF Balance (LTM)" if f.ltm_ok else f"Balance ({f.b.last_year} 10-K)"
    ws["C4"] = f"={s(LT, cash)}"
    ws["C5"] = f"={q}{LT}{R['rv']}"
    ws["C6"] = f"={s(LT, debt)}"
    MB._put(ws, "C7", 0, MONEY, blue=True)
    pen = sum(((next(i for i in BS if i.key == k_).ltm if f.ltm_ok else
                next(i for i in BS if i.key == k_).hist.get(LT)) or 0.0) for k_ in pension)
    MB._put(ws, "C8", round(pen, 3), MONEY, blue=True)
    ws["C11"] = f"=IFERROR({q}F8*{q}F11*1000,0)"
    for r in (4, 5, 6, 9, 11, 13):
        ws[f"C{r}"].number_format = MONEY
    ws["E4"] = None
    ws["G4"], ws["H4"] = f"={q}{LT}{R['adj']}", f"={q}{LT}{R['adj']}"
    ws["I4"] = (f"={q}{LTM}{R['adj']}+{q}{LTM}{R['cf_capex']}" if f.ltm_ok else
                f"={q}{LT}{R['adj']}-{q}{LT}{R['capex']}")
    h3 = f.cols[-3:]
    ws["J4"] = None
    for c in ("G4", "H4", "I4"):
        ws[c].number_format = MONEY
    m = dict(zip(["C", "D", "E", "F", "G", "H", "I", "J", "K"], h3 + [LTM] + PROJ))
    if not f.ltm_ok:
        del m["F"]
        for r in range(18, 81):                      # the template's own LTM formulas would point at wrong rows
            if not isinstance(ws[f"F{r}"], openpyxl.cell.cell.MergedCell):
                ws[f"F{r}"] = None
    fy = next(v for k_, v in R.items() if k_.startswith("fy"))
    fd = next(v for k_, v in R.items() if k_.startswith("fd"))
    for oc, ic in m.items():
        if oc != "F":
            ws[f"{oc}16"] = f"={q}{ic}{fy}"
        ws[f"{oc}17"] = f"={q}{ic}{fd}"
        ws[f"{oc}17"].number_format = "m/d/yy;@"
    ws["F16"] = "LTM"
    ws["F55"] = f"={q}{LTM}{fd}"
    if not f.ltm_ok:
        ws["F17"] = ws["F55"] = "not built"
    ws["F55"].number_format = "m/d/yy;@"
    int_keys = [i.key for i in f.is_items if i.way in ("debt_schedule", "fleet_interest")] or ["int_line"]
    for oc, ic in m.items():
        ws[f"{oc}18"] = f"={q}{ic}{R['rev']}"
        ws[f"{oc}20"] = f"={q}{ic}{R['gp']}" if "gp" in R else None
        ws[f"{oc}21"] = f"=IFERROR({oc}20/{oc}18,0)" if "gp" in R else None
        ws[f"{oc}22"] = f"={q}{ic}{R['adj']}"
        for r in (18, 20, 22):
            ws[f"{oc}{r}"].number_format = MONEY
        if oc not in ("D", "E", "F"):
            ws[f"{oc}25"] = f"={q}{ic}{R['adj']}"
        hist_col = ic in f.cols                      # actual years: the cash flow is blank, so the 10-K's numbers
        cx_cell = f"-{q}{ic}{R['capex']}" if hist_col else f"{q}{ic}{R['cf_capex']}"
        ws[f"{oc}26"] = "=" + cx_cell
        ws[f"{oc}28"] = "=" + "+".join(f"{q}{ic}{R[k_]}" for k_ in int_keys)
        ws[f"{oc}29"] = f"={q}{ic}{R['cash_tax']}"
        wc = M["wc_rows"]
        if hist_col:
            pc = _prev(ic)
            moves = [f"{'-' if i.kind in ('ca', 'nca') else ''}({q}{ic}{R[i.key]}-{q}{pc}{R[i.key]})"
                     for i in f.bs_items if i.tag == "wc" and i.key in R]
            ws[f"{oc}30"] = ("=" + "+".join(moves)) if moves else 0
        else:
            ws[f"{oc}30"] = ("=" + "+".join(f"{q}{ic}{R[x]}" for x in wc)) if wc and ic != LTM else 0
        ws[f"{oc}27"] = f"=SUM({oc}25:{oc}26)"
        cfo_v = f.b.hist.get("cfo", {}).get(ic) if hist_col else None
        cfo_cell = repr(round(cfo_v, 3)) if cfo_v is not None else f"{q}{ic}{R['cfo']}"
        ws[f"{oc}31"] = (f"=IFERROR({cfo_cell}-({oc}25+{oc}28+{oc}29+{oc}30),0)")
        ws[f"{oc}32"] = f"=SUM({oc}27:{oc}31)"
        for r in range(25, 33):
            ws[f"{oc}{r}"].number_format = MONEY
        dsum = "(" + "+".join([f"{q}{ic}{R[x]}" for x in debt] + [f"{q}{ic}{R['rv']}"]) + ")"
        ebitda, intr, capex = f"{oc}25", f"-{oc}28", cx_cell
        cash_s = s(ic, cash)
        ws[f"{oc}37"] = f"=IFERROR({dsum}/{ebitda},0)"
        ws[f"{oc}38"] = f"=IFERROR(({s(ic, debt)})/{ebitda},0)"
        ws[f"{oc}40"] = f"=IFERROR({ebitda}/({intr}),0)"
        ws[f"{oc}41"] = f"=IFERROR(({ebitda}+{capex})/({intr}),0)"
        ws[f"{oc}43"] = f"=IFERROR({dsum}/{ebitda},0)"
        ws[f"{oc}44"] = f"=IFERROR(({dsum}-({cash_s}))/{ebitda},0)"
        ws[f"{oc}46"] = f"=IFERROR(({s(ic, ca)})/({s(ic, cl)}),0)" if cl else None
        ws[f"{oc}47"] = f"=IFERROR(({s(ic, cash + ar)})/({s(ic, cl)}),0)" if cl else None
        ws[f"{oc}49"] = f"=IFERROR({oc}32/{dsum},0)"
        cur_debt = s(ic, [i.key for i in BS if i.tag in ("debt", "fdebt") and i.kind != "ncl"])
        ws[f"{oc}50"] = f"=IFERROR(({oc}27+{oc}29+{oc}30)/({intr}+{oc}52+{cur_debt}),0)"
        ws[f"{oc}51"] = f"=IFERROR(({oc}27+{oc}29+{oc}30)/({intr}+{cur_debt}),0)"
        for r in (37, 38, 40, 41, 43, 44, 46, 47, 50, 51):
            ws[f"{oc}{r}"].number_format = '0.00"x"'
        ws[f"{oc}49"].number_format = PCT
        # balance sheet, in the template's groups
        other_ca = f"({s(ic, ca)})-({s(ic, cash + ar + inv)})"
        rows = {56: s(ic, cash), 57: s(ic, ar), 58: s(ic, inv), 59: other_ca, 60: s(ic, ppe),
                61: f"{q}{ic}{R['ta']}-({s(ic, ca)})-({s(ic, ppe)})", 62: f"{q}{ic}{R['ta']}",
                64: s(ic, ap), 65: f"({s(ic, cl)})-({s(ic, ap + defrev + [i.key for i in BS if i.tag in ('debt', 'fdebt') and i.kind != 'ncl'])})-{q}{ic}{R['rv']}",
                66: s(ic, defrev), 67: f"{q}{ic}{R['rv']}", 68: s(ic, debt),
                69: f"{q}{ic}{R['tl']}-({s(ic, cl)})-({s(ic, [i.key for i in BS if i.tag in ('debt', 'fdebt') and i.kind == 'ncl'])})",
                70: f"{q}{ic}{R['tl']}", 72: s(ic, common), 73: s(ic, re_), 74: s(ic, oci), 75: f"{q}{ic}{R['te']}"}
        if not cl:
            rows[65] = "0"
        for orow, expr in rows.items():
            ws[f"{oc}{orow}"] = "=" + expr
            ws[f"{oc}{orow}"].number_format = MONEY
        for orow, key in ((77, "d_" + ar[0] if ar else None), (78, "d_" + inv[0] if inv else None),
                          (79, "d_" + ap[0] if ap else None), (80, "ccc" if "ccc" in R else None)):
            ws[f"{oc}{orow}"] = f"={q}{ic}{R[key]}" if key and key in R and oc != "F" else None
            ws[f"{oc}{orow}"].number_format = DAYS
    if "gp" not in R:
        ws["B20"] = "Gross Profit (n.a.: the 10-K shows no cost of sales)"
    ws["B52"] = "Lease payments (operating leases)"
    lp = f.b.hist.get("lease_payments", {})
    last_lp = lp.get(LTM, lp.get(f.cols[-1]))
    for oc, ic in m.items():
        x = lp.get(ic) if ic in f.cols + [LTM] else last_lp
        if x is not None:
            MB._put(ws, f"{oc}52", round(x, 3), MONEY, blue=True)
    ws["C25"] = f"={q}{h3[0]}{R['adj']}"
    ws["F25"] = "='Adjusted EBITDA'!F18" if f.ltm_ok else None
    if not f.ltm_ok:
        ws["G19"] = "=IFERROR(G18/E18-1,0)"         # growth from the last actual year (no LTM column)
    ws["G13"] = "=IFERROR(C9/C13,0)"


def _explanations_tab(wb, f: Fitted, M: dict) -> None:
    ws = wb["Projection Explanations"]
    for rng in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(rng))
    for row in ws.iter_rows(min_row=3, max_row=max(ws.max_row, 3)):
        for cell in row:
            cell.value = None
    R = M["rows"]
    q = f"'{IN}'!"
    cols = ["C", "D", "E", "F", "G", "H"]
    in_cols = [f.cols[-1]] + PROJ
    fy = next(v for k_, v in R.items() if k_.startswith("fy"))
    ws["C3"] = "For Reference"
    for c, ic in zip(cols, in_cols):
        ws[f"{c}4"] = f"={q}{ic}{fy}"
    b, A = f.b, f.b.assumptions
    rows = [("Revenue % change", "g_rev", PCT, b.segment_why if b.rev_build is not None else b.segment_why)]
    for i in f.is_items:
        if i.kind in ("cogs", "cost") and i.way == "pct_revenue":
            why = i.why if i.key not in f.cost_map else (
                "from the app's Cost build (the Segment analysis tab): each segment's cost on its own driver, added up")
            rows.append((f"{i.name} % of revenue", "s_" + i.key, PCT, why))
        elif i.way == "pct_sales":
            rows.append((f"{i.name} % of {f.disposal[0].name.lower()}", "s_" + i.key, PCT, i.why))
        elif i.kind == "special":
            rows.append((f"{i.name} % of revenue" if i.way == "pct_revenue" else i.name,
                         ("s_" + i.key) if i.way == "pct_revenue" else i.key, PCT if i.way == "pct_revenue" else MONEY,
                         i.why))
        elif i.kind == "below" and i.way not in ("debt_schedule", "cash_interest"):
            rows.append((i.name, i.key, MONEY, i.why))
        elif i.kind == "da":
            rows.append((f"{i.name} % of total D&A", "w_" + i.key, PCT,
                         f"held at {b.last_year}'s share of total D&A: the rest is inside the running costs"))
    tax = next((i for i in f.is_items if i.kind == "tax"), None)
    rows.append(("Effective tax rate", "g_tax", PCT, tax.why if tax else "25%"))
    for i in f.bs_items:
        if i.way in ("days_sales", "days_inventory", "days_payable"):
            rows.append((f"{i.name}: days", "d_" + i.key, DAYS, i.why))
        elif i.tag in ("cash", "debt", "revolver", "ppe", "re", "gwi") or not i.why:
            continue
        else:
            rows.append((i.name, i.key, MONEY, i.why))
    rows += [("Capex % of revenue", "capex_pct", PCT, f.inputs["capex"][1]),
             ("Depreciation % of beginning PP&E" if f.net_capex else "PP&E depreciation % of capex", "dep_pct", PCT,
              f.inputs["dep"][1])]
    if "amort_pct" in R:
        rows.append(("Amortization % of revenue", "amort_pct", PCT,
                     f"held at the middle of {_span(f)}'s share of revenue, {_pct(f.inputs.get('amort'), 2)}"))
    rows += [("Dividends % of net income", "payout", PCT, A["payout"].why),
             ("Repurchases % of net income", "bb_pct", PCT, A["buybacks"].why),
             ("Minimum cash", "min_cash", MONEY, A["min_cash"].why),
             ("Debt amortization % of debt", "ltd_am_pct", PCT, A["amortization"].why),
             ("Debt issuance / (retirement) % of debt", "ltd_iss_pct", PCT, A["issuance"].why),
             ("Current portion of debt % of debt", "ltd_cur_pct", PCT, A["current_portion"].why),
             ("Interest rate on debt", "ltd_rate", "0.00%", A["debt_rate"].why),
             ("SOFR", "sofr", "0.00%", b.sofr_why)]
    r = 5
    for label, key, fmt, why in rows:
        if key not in R:
            continue
        ws[f"B{r}"] = label
        ws[f"B{r}"].font = Font(bold=True)
        for c, ic in zip(cols, in_cols):
            ws[f"{c}{r}"] = f"={q}{ic}{R[key]}"
            ws[f"{c}{r}"].number_format = fmt
        ws[f"B{r + 1}"] = "Explanation"
        text = (why or "")
        ws[f"D{r + 1}"] = (text[0].upper() + text[1:] + ".") if text else ""
        r += 3
    answers = getattr(b, "answers_explained", None) or []
    if answers:                                       # Projection building: every answer and its reason
        ws[f"B{r}"] = "PROJECTION BUILDING: THE TEAM'S ANSWERS"
        ws[f"B{r}"].font = Font(bold=True, underline="single")
        r += 2
        for section, question, answer, why in answers:
            ws[f"B{r}"] = f"{section}: {question}"
            ws[f"B{r}"].font = Font(bold=True)
            ws[f"B{r + 1}"] = "Answer"
            ws[f"D{r + 1}"] = answer or ""
            ws[f"B{r + 2}"] = "Reason"
            ws[f"D{r + 2}"] = why or ""
            r += 4
