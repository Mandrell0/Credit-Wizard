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

import datetime as dt
import io
import re
from copy import copy
import statistics
import dataclasses
from dataclasses import dataclass, field
from typing import Callable, Optional

import openpyxl
from openpyxl.comments import Comment
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.formula import DataTableFormula

from . import line_help
from . import model_build as MB
from . import model_schedules as SCH
from . import model_stretch as MS
from . import company_ebitda
from . import projection_ways as W
from . import statements as T
from . import story

IN = MB.IN
from .number_format import accounting  # noqa: E402
from .model_loader import ROW_NAME  # noqa: E402
from .sec_statements import NET_INCOME, TOTAL_ASSETS  # noqa: E402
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
    gp_ours: bool = False            # the 10-K has no gross profit line: worked out from its cost of sales lines
    inputs: dict = field(default_factory=dict)       # key -> (values [5], why)
    checks: list = field(default_factory=list)       # (ok, text)
    notes: list = field(default_factory=list)        # app notes (not in Excel)
    cost_map: dict = field(default_factory=dict)     # item key -> ([build items], uncovered share)
    disposal: Optional[tuple] = None                 # (sales revenue item, its cost item): used equipment sold
    fleet_keys: list = field(default_factory=list)   # the fleet's PP&E lines, when vehicle debt follows the fleet
    fleet_debt: list = field(default_factory=list)
    fleet_da: list = field(default_factory=list)     # the vehicles' depreciation lines
    fleet_int: list = field(default_factory=list)    # the vehicles' interest line
    fleet_capex: dict = field(default_factory=dict)  # {column: vehicles bought less vehicles sold}
    own_capex: dict = field(default_factory=dict)    # {column: capex on everything but vehicles}
    inside: dict = field(default_factory=dict)       # {column: restructuring inside another cost line}: _inside
    company_ebitda: dict = field(default_factory=dict)   # {column: the company's own Adj. EBITDA}, a fleet company's
    fleet_net: dict = field(default_factory=dict)    # {column: the vehicles' investing cash + their borrowing}
    bs_cols: set = field(default_factory=set)
    bs_note: str = ""                                # why the balance sheet starts later than the income statement
    ppe_ratio: float = 0.0                           # accumulated depreciation ÷ gross PP&E, last year
    ppe_gshare: float = 1.0                          # gross + accumulated lines' share of all PP&E
    net_capex: bool = False                          # capex less the money from selling used vehicles / equipment
    ltm_ok: bool = True                              # the LTM column ties out to the 10-Qs (else left blank)
    debt_table: bool = False                          # the file lists the company's bonds and loans (Credit Wizard's schedules)
    removed: list = field(default_factory=list)       # the lines left out of the file: zero in every year
    cost_fallback: dict = field(default_factory=dict)  # {model line key: [Cost build items put there by default]}
    judgment: list = field(default_factory=list)     # [(title, what to check)], most important first
    stack: object = None                             # engine/debt_stack.Stack, or None
    debt: dict = field(default_factory=dict)         # the debt plan: instruments, refinancing yield... (_debt_plan)
    extra: object = None                             # engine/filing_items.Items, or None
    hedges: dict = field(default_factory=dict)       # {column: paper loss (+) or gain (-) on hedges inside a cost line}
    weak_why: dict = field(default_factory=dict)     # {"rev"/"margin": why}: the Weak case is its own worst downturn
    hedge_line: str = ""                             # the key of that cost line
    win_costs: dict = field(default_factory=dict)    # {column: cash spent to win customers, kept as an asset}
    win_share: float = 0.0                           # the same as a share of revenue, projected
    share_tax: dict = field(default_factory=dict)    # {column: tax paid on employees' vesting shares}
    share_tax_x: float = 0.0                         # the same as a multiple of stock-based compensation, projected
    bb_in_re: bool = False                           # share repurchases come out of retained earnings (Churchill Downs)
    deal: float = 0.0                                # cash put into a business bought since the 10-K, $000s (_latest_debt)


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


def build(b: MB.Build, got, groups: list, a=None, c=None, stack=None, extra=None) -> Fitted:
    """stack: engine/debt_stack.Stack (the 10-K's debt, instrument by instrument) or None.
    extra: engine/filing_items.Items (paper losses on hedges, money spent to win customers) or None.
    A fit that fails its checks, or stops half way, leaves b as it was: the template model is built from it next
    (Cleveland-Cliffs' template model had lost its last twelve months this way)."""
    before = {k: {x: dict(y) if isinstance(y, dict) else y for x, y in v.items()} if isinstance(v, dict) else
              list(v) if isinstance(v, list) else v for k, v in vars(b).items()}
    try:
        f = _build(b, got, groups, a, c, stack, extra)
    except Exception:
        vars(b).update(before)
        raise
    if not all(ok for ok, _ in f.checks):
        f.b = copy(b)
        vars(b).update(before)
    return f


def _build(b: MB.Build, got, groups: list, a=None, c=None, stack=None, extra=None) -> Fitted:
    f = Fitted(b, got, groups, a, c, cols=MB._cols(b.years))
    f.extra = extra
    f.stack = stack
    _cash_history(f)
    st = got.statements
    order = {(ln.statement, ln.item): ln.order for ln in st.lines}
    subs = [x for x in st.of(T.IS) if x.role == "subtotal"]
    oi = next((x for x in subs if re.match(r"(total )?operating \(?(income|profit|loss)|\(?(income|earnings|loss)\)?"
                                            r"( \(?(loss|income)\)?)? from operations|(income|earnings|profit)"
                                            r"( \(loss\))? before interest",
                                            x.item, re.I)), None)
    gp = next((x for x in subs if re.match(r"gross (profit|margin)", x.item, re.I)), None)
    stage = _bs_stages(st)
    used = set()
    groups = _by_side(groups, stage)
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
    if gp is None:
        _own_gross_profit(f)
    f.ltm_ok = bool(f.got.ltm)
    if not f.ltm_ok:                                 # the 10-Qs can't give an accurate LTM: no LTM anywhere
        for i in f.is_items + f.bs_items:
            i.ltm = None
        f.b.hist = {k: {c: v for c, v in d.items() if c != LTM} if isinstance(d, dict) else d
                    for k, d in f.b.hist.items()}
    _rounding(f)
    _hedges(f)
    _share_tax(f)
    _fit_is(f)
    _costs_together(f)
    _interest_split(f)
    _fit_bs(f)
    _customer_costs(f)
    _map_costs(f)
    _near_ltm(f)
    _disposals(f)
    _fleet(f)
    _inside(f)
    if not f.company_ebitda:
        _own_figure(f)
    _bs_columns(f)
    f.bb_in_re = _buybacks_in_re(f)
    for i in f.bs_items:
        if f.bb_in_re and i.way == "equity_roll":
            i.why = "last year + stock-based compensation (repurchases come out of retained earnings, as in its 10-Ks)"
        elif f.bb_in_re and i.tag == "re":
            i.why = "last year + net income − dividends − share repurchases (the retained earnings schedule)"
    _debt_plan(f)
    _latest_debt(f)
    _notes(f)
    _check(f)
    _one_segment(f)
    return f


SOLD_LINE = re.compile(r"^(total )?costs? of (goods|products?|sales|revenues?|merchandise|services?|equipment)\b", re.I)


def _own_gross_profit(f: Fitted) -> None:
    """The 10-K gives the cost of what it sells and no gross profit (Clean Harbors: cost of revenues, services and products):
    revenue less those lines is the gross profit."""
    costs = [i for i in f.is_items if i.kind == "cost"]
    sold = [i for i in costs if i.role != "d_and_a" and SOLD_LINE.match(i.name) and
            all(SOLD_LINE.match(m.item) or SOLD_LINE.match(i.name) for m, _ in i.group.members)]
    last, rev = f.cols[-1], _rev(f)
    if not sold or len(sold) == len(costs) or not 0 < -sum(i.hist.get(last, 0.0) for i in sold) < rev.get(last, 0.0):
        return
    for i in sold:
        i.kind = "cogs"
    f.has_gp = f.gp_ours = True


HEDGE_LINE = re.compile(r"derivative|hedg|mark[- ]to[- ]market|risk management", re.I)


def _hedges(f: Fitted) -> None:
    """Paper gains and losses on hedges that sit inside a cost line: no cash has moved yet, so they come out of Adj.
    EBITDA and out of the projected cost ratio (NRG's cost of operations held a $2,863mm loss in 2023, a $206mm gain in
    2024). Only for a company with real hedges on its balance sheet, and not when the income statement has a line for
    them (that one is already projected at zero)."""
    x, rev = f.extra, _rev(f)
    end = dict(zip(f.cols, f.b.years))
    got = {c: x.hedge_loss.get(end[c]) for c in f.cols[-3:]} if x is not None and x.hedge_loss else {}
    costs = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.role != "d_and_a"]
    if not got or None in got.values() or not costs or any(HEDGE_LINE.search(i.name) for i in f.is_items):
        return
    last = f.cols[-1]
    assets = sum(i.hist.get(last, 0.0) for i in f.bs_items if i.kind in ("ca", "nca"))
    held = sum(i.hist.get(last, 0.0) for i in f.bs_items if i.kind in ("ca", "nca") and HEDGE_LINE.search(i.name))
    if held < 0.02 * assets and not re.search(r"Commodit|EconomicHedg|Energy", x.hedge_tag, re.I):
        return
    if max(abs(got[c]) / rev[c] for c in got if rev.get(c)) < 0.002:
        return
    f.hedges, f.hedge_line = got, max(costs, key=lambda i: -i.hist.get(last, 0.0)).key
    if f.ltm_ok and x.hedge_loss.get("LTM") is not None:
        f.hedges[LTM] = x.hedge_loss["LTM"]
    f.b.hist["addbacks"] = {c: v + f.hedges.get(c, 0.0) for c, v in f.b.hist.get("addbacks", {}).items()}
    from .downturn import worst                          # a paper loss is no downturn (NRG in 2023)
    old, by = getattr(f.b, "own_history", None) or {}, {int(end[c][:4]): c for c in f.cols[-3:]}
    f.b.own_downturn = worst({y: (g, m + f.hedges[by[y]] / rev[by[y]]) for y, (g, m) in old.items()
                              if y in by and rev.get(by[y])})


def _customer_costs(f: Fitted) -> None:
    """What the company spends to win customers and keeps as an asset (NRG's home security contracts: $970mm in 2025).
    Its amortization is added back in D&A, so without the spending projected cash flow is too high. Only when that
    amortization is part of the model's D&A: where it is a running cost (Match Group's app store fees), EBITDA already
    pays for it."""
    x, rev, last = f.extra, _rev(f), f.cols[-1]
    end = f.b.years[-1]
    if x is None or not x.contract_spent.get(end) or not rev.get(last):
        return
    am, dna = x.contract_amort.get(end, 0.0), f.b.hist.get("dna", {}).get(last, 0.0)
    other = f.got.cf.get("dna_cf", {}).get(_yr(f)[last])
    if am < 0.02 * dna or other is None or abs(dna - other - am) > 0.01 * dna:
        return
    if not any(m.role == "intangibles" for i in f.bs_items if i.tag == "gwi" for m, _ in i.group.members):
        return                                               # no schedule to carry it
    f.win_costs = {last: x.contract_spent[end]}
    share, ltm_rev = x.contract_spent[end] / rev[last], sum(i.ltm or 0.0 for i in f.is_items if i.kind == "rev")
    if f.ltm_ok and x.contract_spent.get("LTM") and ltm_rev > 0:
        f.win_costs[LTM] = x.contract_spent["LTM"]
        share = (share + x.contract_spent["LTM"] / ltm_rev) / 2.0
    f.win_share = share


def _share_tax(f: Fitted) -> None:
    """Tax paid for employees when their shares vest, with some shares kept back: cash out like a buyback, every year
    (Match Group about $130mm, XPO $50-130mm). Projected as the middle of the last two years and the latest twelve
    months, each against that year's stock-based compensation."""
    page, yr, sbc = f.got.cf.get("share_tax", {}), _yr(f), f.b.hist.get("sbc", {})
    f.share_tax = {c: -page[yr[c]] for c in f.cols if (page.get(yr[c]) or 0.0) < 0}
    if f.ltm_ok and f.got.cf_ltm.get("share_tax", 0.0) < 0:
        f.share_tax[LTM] = -f.got.cf_ltm["share_tax"]
    xs = [f.share_tax.get(c, 0.0) / sbc[c] for c in f.cols[-2:] + ([LTM] if f.ltm_ok else []) if sbc.get(c)]
    x = _median(xs) if len(xs) > 1 else None
    f.share_tax_x = min(x, 1.5) if x and x > 0.02 else 0.0


def _cost(f: Fitted, i, c) -> Optional[float]:
    """A cost line as a positive number for a year (or LTM), without the paper losses on hedges inside it."""
    v = i.ltm if c == LTM else i.hist.get(c)
    return None if v is None else -v - (f.hedges.get(c, 0.0) if i.key == getattr(f, "hedge_line", None) else 0.0)


def _cash_history(f: Fitted) -> None:
    """The actual years' operating, investing and financing cash flows and capex, from the 10-Ks' cash flow
    statements where they show them (the XBRL facts miss some capex: URI's rental equipment purchases)."""
    b = f.b
    b.hist = dict(b.hist)
    yr = _yr(f)
    f.net_capex = False
    for key, sign in (("cfo", 1), ("cfi", 1), ("cff", 1), ("capex", -1), ("dividends", 1), ("buybacks", 1)):
        page = f.got.cf.get(key, {})
        if not page:
            continue
        new = dict(b.hist.get(key, {}))
        for c in f.cols:
            if yr[c] in page:
                new[c] = sign * page[yr[c]]
        if f.ltm_ok:
            if key not in ("dividends", "buybacks"):     # (a 10-Q leaves the line out when nothing was paid)
                new.pop(LTM, None)
            if key in f.got.cf_ltm:
                new[LTM] = sign * f.got.cf_ltm[key]
            elif f.got.ltm_end[:10] == b.years[-1][:10]:     # no 10-Q since the 10-K: the year itself
                new[LTM] = new.get(f.cols[-1], 0.0)
        b.hist[key] = new
    sales, capex = f.got.cf.get("asset_sales", {}), f.got.cf.get("capex", {})
    both = [yr[c] for c in f.cols if capex.get(yr[c])]
    fleet = any(SOLD_REV.search(i.item) for i in f.got.statements.of(T.IS))
    if not fleet and both and all(sales.get(y, 0.0) > 0.2 * -capex[y] for y in both):
        f.net_capex = True                               # a fleet company (Hertz) sells its used vehicles every year
        sold = {**{c: sales.get(yr[c], 0.0) for c in f.cols}, LTM: f.got.cf_ltm.get("asset_sales", 0.0)}
        b.hist["capex"] = {c: v - sold.get(c, 0.0) for c, v in b.hist["capex"].items()}     # (not a one-off sale of
  # a building or a casino)
    # D&A is at least what the income statement's own lines show (Avis's tag leaves out $231mm of non-vehicle D&A)
    lines = [x for x in f.got.statements.of(T.IS) if x.role == "d_and_a" and
             not re.search(r"debt|financing|discount|premium|contract cost", x.item, re.I)]
    dna = dict(b.hist.get("dna", {}))
    for c in f.cols:
        shown = sum(abs(x.values.get(yr[c]) or 0.0) for x in lines)
        if shown > 1.01 * dna.get(c, 0.0) and shown:
            dna[c] = shown
    if LTM in dna and f.got.ltm:
        shown = sum(abs(f.got.ltm.get((T.IS, x.item)) or 0.0) for x in lines)
        if shown > 1.01 * dna[LTM]:
            last = f.cols[-1]                        # American: the 10-K's $2.2bn also has its regional airlines', on
            year = sum(abs(x.values.get(yr[last]) or 0.0) for x in lines)              # no line of their own
            dna[LTM] = shown * min(max(dna.get(last, 0.0) / year, 1.0), 1.5) if year else shown
    b.hist["dna"] = dna
    if f.got.cf.get("capex") and not any(b.assumptions[k].answered for k in ("capex", "dep_capex")):
        MB.capex_assumptions(b)                          # years the data feed missed are known now
    if any(f.got.cf.get(k) for k in ("dividends", "buybacks")) and \
            not any(b.assumptions[k].answered for k in ("payout", "buybacks")):
        MB.payout_assumptions(b)


STAKES = re.compile(r"unconsolidated|investments? in [a-z &-]*joint venture|equity[- ]method|equity investment|investments? in (and advances to )?(the )?"
                    r"(affiliate|joint venture|subsidiar|non-?consolidated|related|equity|partnership)", re.I)
FOR_SALE = re.compile(r"held[- ]for[- ]sale|discontinued|disposal group", re.I)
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


FLEET_DA = re.compile(r"(?=.*depreciation)(?=.*(vehicle|fleet|aircraft|railcar))", re.I)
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
    f.fleet_da = [i.key for i in f.is_items if i.role == "d_and_a" and FLEET_DA.search(i.name) and
                  not NOT_FLEET.search(i.name)]
    f.fleet_int = [fi.key]
    _fleet_cash(f)
    _interest_split(f)


def _own_figure(f: Fitted) -> None:
    """The company's own Adj. EBITDA, from its saved earnings releases: lenders quote it, so it is shown beside ours."""
    end, net = dict(zip(f.cols, f.b.years)), f.b.hist
    ni = {end[c]: net["pretax"][c] + net.get("tax", {}).get(c, 0.0) for c in f.cols if c in net.get("pretax", {})}
    try:
        got = company_ebitda.read(f.b.cik, f.b.years, f.b.ltm_end, ni)
    except (OSError, ValueError, TypeError):             # (only shown, so never a reason to stop)
        got = {}
    f.company_ebitda = {c: got[k] for c, k in list(end.items()) + [(LTM, "LTM")] if k in got}


RESTRUCTURING = re.compile(r"restructur|reorgani[sz]|severance|exit (cost|charge)|transformation|special (item|charge)|"
                           r"unusual|realign", re.I)


def _inside(f: Fitted) -> None:
    """Restructuring the 10-K tags as a company-wide total but keeps inside another cost line (Hertz: $18mm within SG&A).
    It is added back like a line of its own, as the template build does. Not in a year where the statement has such a
    line with a figure on it, nor when the tag also holds impairments."""
    vals = dict(f.b.one_offs).get("Restructuring") or {}
    tags = " ".join(str(x) for x in f.b.sources.get("one_off:Restructuring", {}).values())
    if "Impairment" in tags:
        return
    yr, lines = _yr(f), [ln for ln in f.got.statements.of(T.IS) if RESTRUCTURING.search(ln.item)]
    shown = {c for c in f.cols if any(ln.values.get(yr[c]) for ln in lines)}
    if any(f.got.ltm.get((T.IS, ln.item)) for ln in lines) or f.cols[-1] in shown:
        shown.add(LTM)
    for ln in f.got.statements.of(T.IS):             # the same amount the same year, under another name
        if ln.role == "one_off":
            now = {**{c: ln.values.get(yr[c]) for c in f.cols}, LTM: f.got.ltm.get((T.IS, ln.item))}
            shown |= {c for c, v in vals.items() if now.get(c) and round(abs(now[c])) == round(v)}
    f.inside = {c: v for c, v in vals.items() if v > 0 and c not in shown and
                (c in f.cols or c == LTM and f.ltm_ok)}


def corporate(f: Fitted) -> bool:
    """The vehicles pay for themselves: they have debt, interest and depreciation lines of their own in the 10-K. Then
    leverage and coverage count the company's own debt only, and what the vehicles cost each year (depreciation and
    interest) comes out of EBITDA, as such companies and their lenders count it. Told by the lines, not by name."""
    return bool(f.fleet_debt and f.fleet_da and f.fleet_int)


def _fleet_cash(f: Fitted) -> None:
    """The vehicles' own purchases (net of sales) and borrowing in the actual years, so capex and free cash flow can
    show the company apart from its vehicles: {column: $000s}."""
    yr = _yr(f)

    def of(key, c):
        return f.got.cf_ltm.get(key) if c == LTM else f.got.cf.get(key, {}).get(yr[c])
    for c in f.cols + ([LTM] if f.ltm_ok else []):
        bought, sold = of("fleet_capex", c), of("fleet_asset_sales", c)
        if bought is None:
            continue
        f.fleet_capex[c] = -bought - (sold or 0.0)
        if of("capex", c) is not None:                   # (before any building sold: that isn't yearly spending)
            f.own_capex[c] = -(of("capex", c) - bought)
        inv, fin = of("fleet_inv", c), of("fleet_fin", c)
        if fin is None and c != LTM and f.cols.index(c):     # no such total in the filing: the change in its debt
            p = f.cols[f.cols.index(c) - 1]
            now = [(x.hist.get(c), x.hist.get(p)) for x in f.bs_items if x.key in f.fleet_debt]
            fin = sum(a - b for a, b in now) if all(None not in t for t in now) else None
        if fin is not None:
            f.fleet_net[c] = (inv if inv is not None else -f.fleet_capex[c]) + fin


def _bs_columns(f: Fitted) -> None:
    """Actual years whose balance sheet the 10-Ks give in full (the first year sometimes isn't: only a line or two
    from an older 10-K). A year that isn't keeps no balance sheet, and the cash flow starts after it."""
    ta = next((x for x in f.got.statements.of(T.BS) if x.role == "subtotal" and TOTAL_ASSETS.match(x.item)), None)
    yr = _yr(f)
    f.bs_cols = {c for c in f.cols if ta is None or yr[c] in ta.values}
    if ta is not None:                                # an old year whose lines miss some (Sirius before its merger
        short = [c for c in f.cols[:-2] if c in f.bs_cols and                                 # with Liberty)
                 abs(sum(i.hist.get(c, 0.0) for i in f.bs_items if i.kind in ("ca", "nca")) - ta.values[yr[c]]) >
                 max(1500, 0.001 * abs(ta.values[yr[c]]))]
        if short:
            f.bs_cols = {c for c in f.bs_cols if c > max(short)}
            f.bs_note = (f"The {yr[max(short)]} balance sheet's lines don't add up to its total (the company changed "
                           "how it reports), so the balance sheet starts the year after.")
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

    ta = next((x for x in subs if TOTAL_ASSETS.match(x.item)), None)
    tle = find(r"total liabilities(,)? (and|&)|total liabilities, .*(equity|deficit)")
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
        if tgt is None and "eq" in kinds and len(kinds) > 1 and abs(gap) <= 0.10 * abs(tv):
            tgt = pick(("eq",), [r"paid-in|other equity"])   # a line that was zero at the year end (Charles River:
        #                                                      $323mm of shares bought back since)
        if tgt is not None:
            tgt.ltm = (tgt.ltm or 0.0) + gap

    fix_ltm(("ca", "nca"), ta, ("nca", "ca"))
    if te is not None and lt.get((T.BS, te.item)) is not None:
        fix_ltm(("eq",), te, ("eq",))
    if tle is not None:
        fix_ltm(("cl", "ncl", "eq"), tle, ("ncl", "cl", "eq"))


def _by_side(groups: list, stage: dict) -> list:
    """Small lines are combined by their kind, and one kind can be on both sides: Murphy Oil had a deferred tax asset
    and a deferred tax liability. An asset in a group of liabilities (or the other way round) goes to the "other" line
    of its own side."""
    def asset(ln):
        return stage.get(ln.item, "nca") in ("ca", "nca")
    out, moved = [], []
    for g in groups:
        if g.statement == T.BS and len({asset(m[0]) for m in g.members}) == 2:
            newest = [max(m[0].values, default=0) for m in g.members]
            main = max(((sum(abs(m[0].values.get(max(newest), 0.0)) for m in g.members if asset(m[0]) == s), s)
                        for s in (True, False)))[1]
            moved += [m for m in g.members if asset(m[0]) != main]
            g = dataclasses.replace(g, members=[m for m in g.members if asset(m[0]) == main])
        out.append(g)
    for m in moved:
        side = stage.get(m[0].item, "nca")
        k = next((k for k, g in enumerate(out) if g.statement == T.BS and re.match(r"other\b", g.name, re.I) and
                  stage.get(g.members[0][0].item, "nca") == side), None)
        if k is not None:
            out[k] = dataclasses.replace(out[k], members=list(out[k].members) + [m])
        else:
            src = next(g for g in groups if m in g.members)
            out.append(dataclasses.replace(src, name=m[0].item, role=m[0].role, members=[m]))
    return out


def _bs_stages(st: T.Statements) -> dict:
    from .sec_statements import sections
    return sections(st.of(T.BS))


def _is_accum(i) -> bool:
    """The accumulated depreciation line itself, which takes away from assets; not "Property and equipment, net of
    accumulated depreciation" (DaVita), whose capex would otherwise never reach the balance sheet."""
    return bool(ACCUM.search(i.name)) and sum(i.hist.values()) < 0


def _one_segment(f: Fitted) -> None:
    """With no segment build the Segment analysis tab holds the whole company on one line: the income statement's own
    revenue, not the 10-K's total with its hedge gains inside (Matador, Murphy Oil, Antero Midstream)."""
    segs = f.b.segments or []
    if len(segs) != 1 or segs[0][0] != "Total company":
        return
    rev, (name, vals, g) = _rev(f), segs[0]
    f.b.segments = [(name, {c: rev.get(chr(ord(c) + 1)) or v for c, v in vals.items()}, g)]


def _rev(f: Fitted) -> dict:
    out = {}
    for i in f.is_items:
        if i.kind == "rev":
            for c, v in i.hist.items():
                out[c] = out.get(c, 0.0) + v
    return out


def _own_da(f: Fitted) -> list:
    return [i for i in f.is_items if i.role == "d_and_a" and i.kind in ("da", "cogs")]


def _hidden_da(f: Fitted) -> Optional[tuple]:
    """(cost line, normal share by projected year) when the 10-K keeps depreciation inside its running costs instead of
    on a line of its own (Cleveland-Cliffs). EBITDA adds depreciation back, so the cost line has to move with it: a
    year with less depreciation has lower costs, not lower EBITDA. None when D&A has its own lines."""
    rev, dna = _rev(f), f.b.hist.get("dna", {})
    lines = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue" and i.role != "d_and_a" and
             not getattr(i, "answered", False)]
    if not lines or f.net_capex or f.disposal:
        return None
    face = _own_da(f)
    if any(i.ltm is None for i in face):
        return None
    inside = {c: max(dna[c] + sum(i.hist.get(c, 0.0) for i in face), 0.0) / rev[c]
              for c in f.cols if dna.get(c) and rev.get(c)}
    last = f.cols[-1]
    if not inside.get(last) or inside[last] * rev[last] < 0.05 * dna[last]:
        return None
    i = max(lines, key=lambda x: -x.hist.get(last, 0.0))
    if f.cost_map:                                       # the Cost build's costs, held from the last year
        return i, [inside[last]] * 5
    ltm_rev = sum(x.ltm or 0.0 for x in f.is_items if x.kind == "rev")
    now = max(dna[LTM] + sum(x.ltm for x in face), 0.0) / ltm_rev if dna.get(LTM) and ltm_rev > 0 else inside[last]
    mid = _median([inside[c] for c in f.cols[-3:] if c in inside])
    latest = i.ltm is not None and ltm_rev > 0 and abs(-i.ltm / ltm_rev - (i.value or 0.0)) < 1e-9
    return i, [now if latest else mid] * 5               # the same years as the cost's own share


def _span(f: Fitted, n: int = 3) -> str:
    cs = f.cols[-n:]
    return f"{int(f.b.years[f.cols.index(cs[0])][:4])}-{f.b.last_year}"


def _costs_together(f: Fitted) -> None:
    """When one cost is held at its latest share, the others can't stay at an older one if that makes the margin better
    or worse than in any recent year: HCA's salaries fell and its other costs rose, and only the fall was carried on."""
    rev, last3 = _rev(f), f.cols[-3:]
    costs = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue"]
    ltm_rev = sum(x.ltm or 0.0 for x in f.is_items if x.kind == "rev")
    if not any(getattr(i, "trend", False) for i in costs) or ltm_rev <= 0 or any(i.ltm is None for i in costs):
        return
    past = [sum(_cost(f, i, c) or 0.0 for i in costs) / rev[c] for c in last3 if rev.get(c)]
    now = {i.key: _cost(f, i, LTM) / ltm_rev for i in costs}
    past.append(sum(now.values()))
    if min(past) - 0.002 <= sum(i.value or 0.0 for i in costs) <= max(past) + 0.002:
        return
    for i in costs:
        if not getattr(i, "trend", False):
            i.value = now[i.key]
            i.why = (f"held at its share of revenue over the latest twelve months, {_pct(i.value)}: another cost is held "
                     "at its latest share, and mixing old and new shares gave a margin the company has not had lately")


def _inside_share(f: Fitted) -> float:
    """The share of revenue such restructuring takes in the projections. The projected cost ratios hold it, so when it
    came up in each of the last three years it is added back there too: without that, Charles River's Adj. EBITDA fell
    by $100mm in the first projected year for no business reason. Not above the latest twelve months' share."""
    rev, last3 = _rev(f), f.cols[-3:]
    xs = [f.inside.get(c, 0.0) / rev[c] for c in last3 if rev.get(c)]
    if len(xs) < 3 or min(xs) <= 0:
        return 0.0
    share, ltm_rev = _median(xs), sum(x.ltm or 0.0 for x in f.is_items if x.kind == "rev")
    return min(share, max(f.inside.get(LTM, 0.0), 0.0) / ltm_rev) if f.ltm_ok and ltm_rev > 0 else share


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
        if i.kind in ("cogs", "cost") and re.search(r"derivative|hedg|warrant|fair value", i.name, re.I) and \
                not re.search(r"\bfuel\b|\bpower\b|purchase|\bcosts? of\b|includ|net of", i.name, re.I):     # Alaska: "Aircraft fuel,
            i.way, i.value = "zero", 0.0                     # including hedging gains and losses" is its fuel
            i.why = ("gains and losses on hedges depend on future oil and gas prices and are mostly not cash yet: "
                     "zero, the usual credit-model treatment")
            continue
        if i.kind in ("cogs", "cost"):
            xs = [_cost(f, i, c) / rev[c] for c in last3 if c in i.hist and rev.get(c)]
            share = _median(xs)
            i.way, i.value = "pct_revenue", share or 0.0
            i.why = f"held at the middle of {yrs}'s share of revenue, {_pct(share)}"
            ltm_rev = sum(x.ltm or 0.0 for x in f.is_items if x.kind == "rev")
            now = _cost(f, i, LTM) / ltm_rev if i.ltm is not None and ltm_rev > 0 else None
            if i.key == f.hedge_line and LTM not in f.hedges:
                now = None                               # the 10-Q doesn't say what the hedges did
            size = [rev[c] for c in last3 if rev.get(c)] + ([ltm_rev] if now is not None else [])
            jump = next((k for k in range(len(size) - 1, 0, -1) if size[k] > 1.6 * size[k - 1]), None)
            if jump and xs and size[0] > 0:                  # Uniti with Windstream since 2025: the old company's costs say nothing
                i.value = now if now is not None else xs[-1]
                i.why = (f"held at its latest share of revenue, {_pct(i.value)}: revenue is {size[jump] / size[jump - 1]:.1f}x "
                         "what it was a year before (a merger or acquisition), so the older years are another company's")
                i.trend = True
            elif len(xs) == 3 and now is not None and abs(now - share) > 0.005 and (
                    xs[0] > xs[1] > xs[2] >= now or xs[0] < xs[1] < xs[2] <= now):
                step = abs(xs[2] - xs[1])
                # a fall that had all but stopped and then jumps isn't the trend going on: Newell's costs went 71.1%,
                # 66.4%, 66.2%, then 64.4% with $100mm of one-time tariff refunds. One more step like the last, no more
                i.capped = xs[2] - now > step and step < 0.25 * abs(xs[1] - xs[0])
                if i.capped:
                    now = xs[2] - step
                i.value = now                            # a steady trend the latest quarters confirm: the middle of
                i.why = (f"it has {'fallen' if now < share else 'risen'} every year ({', '.join(_pct(x) for x in xs)})"
                         f" and is {_pct(now)} over the latest twelve months, so it is held there and not at the middle "
                         "of the three years")           # three years would undo it (Sabre's technology costs)
                if i.capped:
                    i.why = (f"it has fallen every year ({', '.join(_pct(x) for x in xs)})"
                             f" and fell more over the latest twelve months ({_pct(-i.ltm / ltm_rev)}). A jump can hold "
                             f"one-time items, so it is held at {_pct(now)}: one more step like {f.b.last_year}'s")
                i.trend = True
            if i.key == f.hedge_line:
                i.why += (", without the paper gains and losses on hedges inside it (" + ", ".join(
                    f"{f.b.years[f.cols.index(c)][:4]}: {f.hedges[c] / 1000:,.0f}mm of losses" if f.hedges[c] > 0 else
                    f"{f.b.years[f.cols.index(c)][:4]}: {-f.hedges[c] / 1000:,.0f}mm of gains" for c in last3) + ")")
            continue
        if i.kind == "da":
            i.way = "ppe_schedule"
            continue
        if i.kind == "special":
            # write-downs (Transocean's rigs) and lawsuits (Acadia) are left out: not a yearly cost
            lost = {c: sum((m.values.get(_yr(f)[c]) or 0.0) * f.got.signs.get((T.IS, m.item), -1) for m, _ in g.members
                           if re.search(r"impairment|write-?(down|off)|legal|litigation|settlement", m.item, re.I)) for c in last3}
            shares3 = [(lost[c] - i.hist[c]) / rev[c] for c in last3 if c in i.hist and rev.get(c)]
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
            elif _one_offs(f, i, last3[-1:]):            # Sabre's 2025 "other" holds a $91mm loss on repaid debt
                left = i.hist.get(last3[-1], 0.0) - _one_offs(f, i, last3[-1:])
                i.way, i.value, i.steady = "history_avg", left, True
                i.why = (f"{f.b.last_year}'s amount without its one-offs ({left / 1000:,.1f}mm a year): gains and losses "
                         "on repaid debt and the like should not repeat")
            elif g.ways and g.ways.best == "history_avg":
                mid, avg = _median(list(i.hist.values())), sum(i.hist.values()) / len(i.hist)
                i.way, i.value = "history_avg", avg
                i.why = (f"held at the average of {len(i.hist)} years ({avg / 1000:,.1f}mm a year): one year can "
                         "be lumpy (pension income, gains)")
                rest = [x for x in i.hist.values() if x != max(i.hist.values(), key=lambda x: abs(x - mid))]
                if len(i.hist) >= 3 and abs(avg - mid) > 2 * (max(rest) - min(rest)):
                    i.value, i.steady = mid, True        # Match Group's 2021 lawsuit, $441mm, was in every year to come
                    i.why = (f"held at the middle year of {len(i.hist)} ({mid / 1000:,.1f}mm a year): one year is far "
                             "from the others (a lawsuit or a sale, say), so an average would repeat it")
            else:
                i.way, i.why = "flat", "held at last year's amount"
            continue
        if i.kind == "tax":
            pre = _pretax(f)
            for ys in ([c for c in last3 if c in pre and c in i.hist], [c for c in f.cols if c in pre and c in i.hist]):
                tp = sum(pre[c] for c in ys)             # three years, as in the template; five when they say nothing
                rate = -sum(i.hist[c] for c in ys) / tp if tp > 0 else None
                if rate is not None and 0.10 <= rate <= 0.35:
                    break
            if rate is None or not 0.10 <= rate <= 0.35:
                i.value = 0.25
                i.why = (f"25%, about the US federal 21% plus state taxes: the company's own {len(ys)}-year rate "
                         f"({_pct(rate)}) is outside a normal 10-35% range")
            else:
                i.value = rate
                i.why = f"the {len(ys)}-year effective tax rate: taxes ÷ pre-tax profit, {_pct(rate)}"
            i.why += "; no tax, and no refund, in a year with a loss"
            i.way = "tax_avg"
            continue
        if i.kind == "disc":
            i.way, i.why = "zero", "the business is gone: zero"


def _one_offs(f: Fitted, i: Item, cols: list) -> float:
    """The one-off lines (a loss on repaid debt) added into this line, in the model's signs; 0 when small."""
    x = sum((m.values.get(_yr(f)[c]) or 0.0) * f.got.signs.get((T.IS, m.item), 1) for c in cols
            for m, _ in i.group.members if m.role == "one_off")
    return x if abs(x) > 1000.0 else 0.0


ADJUSTED = re.compile(r"\b(adjusted|reported)\b", re.I)
CLOSE_VALUE = 0.003                                  # the build's last year and the 10-K line's: the same number, rounded


def _build_items(c) -> dict:
    """{(the Cost build's line, the 10-K line inside it): (its cost by year, its share of the build's line)}. Only the simple version has
    lines made of several; each part's share is last year's."""
    out, last = {}, c.actual[-1]
    for s in c.segments:
        parts = {ln.item: list(getattr(ln, "parts", None) or []) for ln, _ in s.lines}
        full = next((x for x in getattr(c.detail, "segments", None) or [] if x.name == s.name), None)
        for it, vals in s.costs.items():
            inside = [p for p in parts.get(it, []) if full is not None and p in full.costs]
            whole = sum(full.costs[p].get(last, 0.0) for p in inside) if inside else 0.0
            for p, w in ([(p, full.costs[p].get(last, 0.0) / whole) for p in inside] if whole else [(it, 1.0)]):
                got, _ = out.setdefault((it, p), ({}, w))
                for y, v in vals.items():
                    got[y] = got.get(y, 0.0) + v * w
    gap = {}
    for s in c.segments:                             # what the build's EBITDA leaves out besides its costs
        for r in s.rows:
            if r.name == "Other adjustments":
                for y, v in r.values.items():
                    gap[y] = gap.get(y, 0.0) - v
    if gap:
        out[("Other adjustments", "Other adjustments")] = (gap, 1.0)
    return out


def _map_costs(f: Fitted) -> None:
    """With the app's Cost build: each of its cost lines goes to the model line that holds it (by name, then by last year's number; the
    build's pension and other income to other income, what is left to the model's other costs), so the model's costs move as the Cost
    build's do. A 10-K line that holds more than the build's (stock pay in payroll) keeps the difference at last year's share of
    revenue. {model line key: ([(build item, share of it)], the difference's share of revenue)}."""
    c = f.b.cost_build
    if c is None or f.b.rev_build is None:
        return
    items = _build_items(c)
    targets = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue"]
    below = [i for i in f.is_items if i.kind == "below" and i.role == "other_income" and i.way != "cash_interest"]
    if not targets:
        return
    last, year, rev, k = f.cols[-1], f.b.last_year, _rev(f), MB._units(c.units)
    assign, fallback = {}, set()

    def names(i):
        return [(T.S._key(ADJUSTED.sub(" ", m.item)), m.item, m) for m, _ in i.group.members]

    def exact(i, it):
        return any(a == T.S._key(ADJUSTED.sub(" ", it)) for a, _, _ in names(i))

    def named(i, it):
        return exact(i, it) or any(W._close(b, ADJUSTED.sub(" ", it).strip()) for _, b, _ in names(i))

    def same(i, v):                                  # last year's number is the line's, or one of its parts'
        if not v or i.kind == "below":
            return False
        nums = [_cost(f, i, last)] + [-(m.values.get(_yr(f)[last]) or 0.0) * f.got.signs.get((T.IS, m.item), -1) for _, _, m in names(i)]
        return any(n and abs(n / v - 1) <= CLOSE_VALUE for n in nums)

    for (it, part), (vals, w) in items.items():
        v = (vals.get(year) or 0.0) * k
        hit = next((i for i in targets + below if exact(i, part)), None) or next((i for i in targets if same(i, v)), None) or \
            next((i for i in targets + below if named(i, part)), None)
        if hit is None:
            if below and re.search(r"pension|\(income\)|other income", part, re.I):
                hit = below[0]
            else:
                hit = next((i for i in targets if re.match(r"other", i.name, re.I)), None) or max(targets, key=lambda i: i.value)
            fallback.add(hit.key)
        assign.setdefault(hit.key, []).append((it, part, w))
    held = [i for i in targets if i.key not in assign and not getattr(i, "answered", False)]
    for i in held:                                   # the build has this cost inside another line: held as it was in the build's last year
        now = _cost(f, i, last)
        if now is not None and rev.get(last):
            i.value = now / rev[last]
            i.why = f"the Cost build has it inside another line, so it is held at {year}'s share of revenue, {_pct(i.value)}"
    for key, its in assign.items():
        i = next(x for x in f.is_items if x.key == key)
        unc = 0.0
        if i.kind != "below" and rev.get(last):
            unc = ((_cost(f, i, last) or 0.0) - sum((items[(it, p)][0].get(year) or 0.0) * k for it, p, _ in its)) / rev[last]
        refs = {}
        for it, _, w in its:
            refs[it] = refs.get(it, 0.0) + w
        f.cost_map[key] = ([(it, round(w, 6)) for it, w in refs.items()], round(unc, 6))
        if key in fallback:
            f.cost_fallback[key] = [p for _, p, _ in its if not named(i, p) and p != "Other adjustments"]
        if i.kind == "below":
            i.way, i.why = "cost_build", "from the app's Cost build (the Segment analysis tab)"
        else:
            i.why = ("from the app's Cost build (the Segment analysis tab): each segment's cost on its own driver, "
                     "added up" + (f", plus what this line holds beyond the build's at its {year} share of revenue" if abs(unc) > 5e-4 else ""))


def _near_ltm(f: Fitted) -> None:
    """The first projected year against the last twelve months: with two or three quarters of it reported, each cost starts near
    its share of revenue there and eases to its usual one (MB.toward). Not the Cost build's costs, an answer of yours, or a line
    already held at its latest share. At most two points of revenue away: more is usually a one-time item."""
    n, ltm_rev = MB.quarters_out(f.b), sum(x.ltm or 0.0 for x in f.is_items if x.kind == "rev")
    if n < 2 or not f.ltm_ok or ltm_rev <= 0:
        return
    for i in f.is_items:
        if i.kind not in ("cogs", "cost") or i.way != "pct_revenue" or i.ltm is None or i.key in f.cost_map or getattr(i, "answered", False) \
                or getattr(i, "trend", False) or i.key == f.hedge_line and LTM not in f.hedges:
            continue
        now = max(i.value - 0.02, min(i.value + 0.02, _cost(f, i, LTM) / ltm_rev))
        if abs(now - i.value) >= 0.0005:
            i.path = MB.toward(now, i.value, n)
            i.why = f"{f.b.last_year + 1} starts at {_pct(i.path[0])}, near the last twelve months ({_pct(now)}), and eases to its usual level: {i.why}"


def _at(i: Item, n: int) -> float:
    path = getattr(i, "path", None)
    return path[min(n, len(path) - 1)] if path else i.value


def _map_revenue(f: Fitted) -> None:
    """With the app's Revenue build: each revenue line of the 10-K grows as its own line in the build (by name, or by last year's
    number). f.rev_map: {model line key: its row on the Segment analysis tab}."""
    a, f.rev_map = f.b.rev_build, {}
    revs = [i for i in f.is_items if i.kind == "rev"]
    if a is None or len(revs) < 2:
        return
    last, year, k = f.cols[-1], f.b.last_year, MB._units(a.units)
    rows = [r for r in f._builds_at.get("revs", []) if all(r[1].get(y) for y in [year] + [year + n for n in range(1, 6)] if y in f._builds_at["col"])]
    used = set()

    def key(name):
        return T.S._key(re.sub(r"\b(revenues?|sales|net|total)\b", " ", name, flags=re.I))

    for i in revs:
        v = i.hist.get(last)
        near = [r for r in rows if v and r[2] not in used and abs(r[1][year] * k / v - 1) <= (0.03 if key(r[0]) == key(i.name) else CLOSE_VALUE)]
        if near:
            best = min(near, key=lambda r: (key(r[0]) != key(i.name), abs(r[1][year] * k / v - 1)))
            f.rev_map[i.key] = best[2]
            used.add(best[2])


def _line_growth(f: Fitted, i: Item, c: str, X) -> str:
    """One revenue line's growth: its own in the Revenue build, plus any change from the build's total (the case chosen in F12)."""
    at, y = f._builds_at, f.b.last_year + 1 + PROJ.index(c)
    col, was = at["col"].get(y), at["col"].get(y - 1)
    if not col or not was or not f.rev_map:
        return X("g_rev", c)
    q = "'Segment analysis'!"
    row = f.rev_map.get(i.key)
    if row:
        own = f"{q}{col}{row}/{q}{was}{row}-1"
    else:                                            # the build's revenue less the lines matched
        less = lambda x: f"({q}{x}{at['rev_total']}" + "".join(f"-{q}{x}{r}" for r in f.rev_map.values()) + ")"      # noqa: E731
        t, m = f.b.rev_build.total, {r[2]: r[1] for r in at["revs"]}
        left = {n: t[n] - sum(m[r][n] for r in f.rev_map.values()) for n in (y - 1, y)}
        if min(left.values()) < 0.01 * t[y - 1]:
            return X("g_rev", c)
        own = f"{less(col)}/{less(was)}-1"
    return f"{own}+{X('g_rev', c)}-{q}{col}{at['growth']}"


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


COST_OF_SALES = re.compile(r"^(total )?costs? of (goods|products?|sales|revenues?|merchandise)\b", re.I)


def _sales_costs(f: Fitted) -> list:
    """The lines payables and inventory are measured against: cost of sales, or every running cost when the 10-K has
    none. A 10-K can have the line and no gross profit subtotal (Cleveland-Cliffs)."""
    if f.has_gp:
        return [i for i in f.is_items if i.kind == "cogs"]
    named = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.role != "d_and_a" and COST_OF_SALES.match(i.name)]
    return named or [i for i in f.is_items if i.kind in ("cogs", "cost")]


def _no_sales_cost(f: Fitted) -> bool:
    return not f.has_gp and not any(COST_OF_SALES.match(i.name) for i in _sales_costs(f))


def _costs(f: Fitted) -> dict:
    """Those costs by year (positive)."""
    out = {}
    lines = _sales_costs(f)
    for i in f.is_items:
        if any(i is x for x in lines):
            for c, v in i.hist.items():
                out[c] = out.get(c, 0.0) - v
    return out


def _with_accrued(i: Item) -> bool:
    """Is this payables line also what is owed for payroll, overhead and the like? Open Text has one line for both: $969mm against $1.2bn of
    cost of sales read as 294 days to pay suppliers."""
    names = [i.name] + ([m.item for m, _ in i.group.members] if i.group else [])
    return any(re.search(r"accrued|other (current )?liabilit|expenses", n, re.I) for n in names)


def _pay_lines(f: Fitted, i: Item) -> list:
    """The costs a payables or inventory line is measured against: cost of sales, or every running cost when the line has accrued costs."""
    lines = _sales_costs(f)
    if i.way == "days_payable" and _with_accrued(i):
        lines = [x for x in f.is_items if x.kind in ("cogs", "cost")]
    return [x for x in lines if x.role != "d_and_a"] or lines


def _pay_costs(f: Fitted, i: Item) -> dict:
    out = {}
    for x in _pay_lines(f, i):
        for c, v in x.hist.items():
            out[c] = out.get(c, 0.0) - v
    return out


def _days(bal: dict, base: dict, cols: list) -> list:
    """The year-end balance in days of the year's revenue or costs, the last three years: the projected balance is
    days x revenue / 365. The template (December 2026) runs on average-balance days; those are worked out from these
    (_lay_out), because average days held flat make the balance jump up one year and down the next (Charter's
    receivables: cash of +475, -551, +430mm in a row)."""
    return [365 * bal[c] / abs(base[c]) for c in cols if c in bal and base.get(c)][-3:]


def _main_cash(items: list, last: str):
    """The one line the year's cash flow lands on: the biggest cash line among the assets. A 10-K that renamed its cash
    line (Gen Digital) has two, and US Foods has a "cash overdraft" among its debts: neither may take it as well."""
    xs = [i for i in items if i.role == "cash" and i.kind in ("ca", "nca")]
    return max(xs, key=lambda i: i.hist.get(last, 0.0), default=None)


def _buybacks_in_re(f: Fitted) -> bool:
    """True when the company takes share repurchases out of retained earnings: the last three years' other changes in
    retained earnings match them (Churchill Downs 2025: -429mm of other changes, 428mm of repurchases). Taking them off
    paid-in capital instead drove that line far below zero."""
    re_ = [i for i in f.bs_items if i.tag == "re"]
    if not re_ or any(i.way == "buybacks" for i in f.bs_items):
        return False
    h, bb, other = f.b.hist, 0.0, 0.0
    for p, c in list(zip(f.cols, f.cols[1:]))[-3:]:
        if not {p, c} <= f.bs_cols:
            continue
        ni = sum(i.hist.get(c, 0.0) or 0.0 for i in f.is_items)
        other -= sum((i.hist.get(c) or 0.0) - (i.hist.get(p) or 0.0) for i in re_) - ni - h.get("dividends", {}).get(c, 0.0)
        bb -= h.get("buybacks", {}).get(c) or 0.0
    return bb > 0 and 0.5 <= other / bb <= 1.5


def _bought_midyear(f: Fitted) -> float:
    """The first projected year's growth when it is the rest of a purchase made during the last fiscal year (more than 25%, from
    the months already reported), else 0."""
    known = MB._year_so_far(f.b)
    segs = f.b.segments or []
    return known if known is not None and known > 0.25 and len(segs) == 1 and abs(segs[0][2][0] - known) < 1e-9 else 0.0


OP_LEASE = re.compile(r"^(?!.*financ).*(operating lease|right[- ]of[- ]use|lease (liabilit|obligation))", re.I)


def _fit_bs(f: Fitted) -> None:
    rev, costs = _rev(f), _costs(f)
    yrs = _span(f)
    last = f.cols[-1]
    ppe = [i for i in f.bs_items if i.role == "ppe"]
    debt = [i for i in f.bs_items if i.role == "debt" and not REVOLVER.search(i.name)]
    main = _main_cash(f.bs_items, last)
    for i in f.bs_items:
        g = i.group
        if i.role == "cash" and i is not main:
            i.way, i.tag = "flat", "wc" if i.kind in ("ca", "cl") else "other"
            i.why = f"held at {f.b.last_year}'s amount: the year's cash flow goes to {main.name if main else 'cash'}"
        elif i.role == "cash":
            i.way, i.tag = "cash_flow", "cash"
            i.why = "last year's cash + the year's net cash flow; the revolver tops it up to the minimum cash balance"
        elif i.role == "debt":
            i.way = "debt_schedule"
            i.tag = "revolver" if REVOLVER.search(i.name) else "debt"
        elif i.role == "ppe":
            i.way, i.tag = "ppe_schedule", "ppe"
            gross = [x for x in ppe if not _is_accum(x)]
            nets = [x for x in gross if NETLINE.search(x.name)]
            accum = [x for x in ppe if _is_accum(x)]
            if accum and (f.net_capex or nets):                # gross + accumulated lines held in their last-year
                tot = sum(x.hist.get(last, 0.0) for x in ppe) # proportion (vehicles sold take their depreciation
                g_ = [x for x in gross if x not in nets]       # with them), net lines by their share
                gt = sum(x.hist.get(last, 0.0) for x in g_)
                f.ppe_ratio = (sum(x.hist.get(last, 0.0) for x in accum) / gt) if gt else 0.0
                f.ppe_gshare = ((gt + sum(x.hist.get(last, 0.0) for x in accum)) / tot) if tot else 1.0
                if i in nets:
                    i.weight = i.hist.get(last, 0.0) / tot if tot else 0.0
                    i.why = f"its {f.b.last_year} share ({_pct(i.weight)}) of PP&E in the PP&E schedule"
                elif _is_accum(i):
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
                if _is_accum(i):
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
        elif STAKES.search(i.name) and i.kind in ("ca", "nca"):
            # stakes in other businesses don't grow with sales: growing them took $241mm a year of Kinetik's cash
            i.way, i.tag, i.value = "flat", "other", 0.0
            i.why = "held flat: stakes in other businesses don't grow with the company's own revenue"
        else:
            i.tag = "wc" if i.kind in ("ca", "cl") or i.role in ("receivables", "inventory", "payables", "accrued",
                                                                   "other_current_asset") else "other"
            if i.way == "days_sales":
                xs = _days(i.hist, rev, f.cols)
                i.value = xs[-1] if xs else 0.0        # not an average: going back to one would move cash in year one
                i.why = f"days of sales outstanding held at {f.b.last_year}'s level ({i.value:,.1f} days)"
            elif i.way in ("days_inventory", "days_payable"):
                wide = i.way == "days_payable" and _with_accrued(i)
                xs = _days(i.hist, _pay_costs(f, i) if wide else costs, f.cols)
                i.value = xs[-1] if xs else 0.0
                base = "running costs (the line also has accrued costs)" if wide else "cost of sales" if not _no_sales_cost(f) else \
                    "operating costs (the 10-K shows no cost of sales)"
                i.why = f"days of {base} held at {f.b.last_year}'s level ({i.value:,.1f} days)"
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
            elif OP_LEASE.search(i.name):
                i.way, i.why = "grow_revenue", "grows with revenue: leases follow the size of the business"
            else:
                i.way, i.why = "flat", "held flat at last year's amount"
    for i in f.bs_items:
        if i.way in ("days_sales", "days_inventory", "days_payable") and not i.hist.get(last) and i.value:
            i.value = 0.0                                # a special dividend declared in 2024 and paid since, say
            i.why = f"zero: it is not on the {f.b.last_year} balance sheet any more"
    jump = _bought_midyear(f)
    if jump:                                         # Uniti's year-end balances have all of Windstream, its revenue five months of it
        for i in f.bs_items:
            if i.way == "grow_revenue" and rev.get(last):
                i.way, i.value = "pct_revenue", i.hist.get(last, 0.0) / rev[last]
            if i.way in ("days_sales", "days_inventory", "days_payable", "pct_revenue") and i.value:
                i.value /= 1 + jump
                i.why = (f"{f.b.last_year}'s balance against the twelve months to {f.b.ltm_end}: the balance has all of the "
                         f"business bought during {f.b.last_year}, that year's revenue only part of it")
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
    nets = [x for x in st.of(T.IS) if x.role == "subtotal" and (getattr(x, "tag", "").split("_")[-1] in ("ProfitLoss", "NetIncomeLoss") or
                                                                  NET_INCOME.match(x.item))]
    nets = nets or [x for x in st.of(T.IS) if x.role == "subtotal" and re.match(r"net (income|earnings|loss)", x.item, re.I)]
    rev = _rev(f)
    tot = {}
    for i in f.is_items:
        for c, v in i.hist.items():
            tot[c] = tot.get(c, 0.0) + v
    if nets:                                         # not "net income before taxes" (Iron Mountain); before or after minorities
        bad = [yr[c] for c in f.cols if any(yr[c] in x.values for x in nets) and
               min(abs(tot.get(c, 0.0) - x.values[yr[c]]) for x in nets if yr[c] in x.values) > max(1500, 0.002 * abs(rev.get(c, 0.0)))]
        f.checks.append((not bad, ("The lines add up to the 10-K's net income in every year." if not bad else
                                   f"The lines don't add up to the 10-K's net income in {', '.join(map(str, bad))}.")))
    ta = next((x for x in subs.values() if TOTAL_ASSETS.match(x.item)), None)
    assets = {}
    for i in f.bs_items:
        if i.kind in ("ca", "nca"):
            for c, v in i.hist.items():
                assets[c] = assets.get(c, 0.0) + v
    if not ta:                                       # nothing to check against: assets and debts may be mixed up
        f.checks.append((False, "The 10-K's balance sheet page has no total assets line to check the lines against."))
    else:
        bad = [yr[c] for c in f.cols if yr[c] in ta.values and c in f.bs_cols and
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
            if section.startswith(("SENSITIVITY ANALYSIS", "SCENARIO ANALYSIS")) or s["indent"] or s["bold"] or \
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
                for col in range(3, 4 if s["bottom"] == "label" else 14):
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
            if self.f.ltm_ok or s["ltm"] is not None and s["label"].startswith("Fiscal year"):
                v = self._ltm(s)
                if not self.f.ltm_ok and s["label"].startswith("Fiscal year end"):
                    v = "not built"
                self._put(r, LTM, v, s, blue=s["blue_hist"])
        self._carry_na()

    def _carry_na(self) -> None:
        """An LTM formula that needs a cell saying n.a. says n.a. too, not #VALUE! (SUM and N read the words as nothing)."""
        ws, rows = self.ws, [s["r"] for s in self.specs]
        while True:
            hit = False
            for r in rows:
                v = ws[f"{LTM}{r}"].value
                if not isinstance(v, str) or not v.startswith("="):
                    continue
                bare = re.sub(r"\b(SUM|N)\([^()]*\)", "", v)
                if any(ws[f"{LTM}{x}"].value == "n.a." for x in re.findall(rf"\b{LTM}(\d+)\b", bare)):
                    ws[f"{LTM}{r}"].value = "n.a."
                    ws[f"{LTM}{r}"].alignment = openpyxl.styles.Alignment(horizontal="right")
                    hit = True
            if not hit:
                return

    @staticmethod
    def _ltm(s: dict):
        """The LTM cell: its own formula, else the actual years' one with the balance a year earlier as the year before."""
        try:
            if s["ltm"] is not None:
                return s["ltm"]() if callable(s["ltm"]) else s["ltm"]
            return s["hist"](LTM, AGO) if callable(s["hist"]) else None
        except NoData:
            return "n.a."

    def divide(self, last: int) -> None:
        """The line between the actual and the projected years, from the first heading down to this row."""
        col = column_index_from_string(self.hist[-1])
        for r in range(self.specs[0]["r"], last + 1):
            x = self.ws.cell(r, col)
            x.border = Border(right=THIN, top=copy(x.border.top), bottom=copy(x.border.bottom))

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
        if v == "n.a.":
            x.alignment = openpyxl.styles.Alignment(horizontal="right")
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


def _grew_since(f: Fitted, last: str) -> Optional[tuple]:
    """(what, at the year-end, now) when total assets or debt moved by 12% or more since the last 10-K: Charter's
    balance sheet grew by $24bn in one quarter and its projections carried on from before that."""
    if not f.ltm_ok:
        return None
    for what, items in (("Total assets", [i for i in f.bs_items if i.kind in ("ca", "nca")]),
                        ("Debt", [i for i in f.bs_items if i.tag == "debt" or i.role == "debt"])):
        was, now = sum(i.hist.get(last) or 0.0 for i in items), sum(i.ltm or 0.0 for i in items)
        total = sum(i.hist.get(last) or 0.0 for i in f.bs_items if i.kind in ("ca", "nca"))
        if was > 0 and abs(now / was - 1) >= 0.12 and abs(now - was) >= 0.05 * total:
            return what, was, now
    return None


def _judgment(f: Fitted, R: dict) -> list:
    """Where this model needed the most judgment, most important first: [(title, what to check, with the row)].
    Each point is sized by how much it can move the numbers (in $000s of a year's EBITDA or net income)."""
    last = f.cols[-1]
    rev = _rev(f).get(last, 0.0) or 1.0
    row = (lambda k: f" (row {R[k]} of 'Financial model input')" if k in R else "")
    out = []                                         # (size, title, text)
    grew = _grew_since(f, last)
    if grew:
        what, was, now = grew
        out.append((9e11, f"The company has changed since {f.b.last_year}",
                    f"{what} went from {was / 1000:,.0f}mm at the {f.b.last_year} year-end to {now / 1000:,.0f}mm on "
                    f"{f.b.ltm_end}, which usually means a merger, a purchase or a sale. The projections start from the "
                    f"{f.b.last_year} year-end, so they don't have it: the debt, property and earnings that came or went "
                    "need putting in by hand, and leverage on the projected years should not be relied on until then."
                    if not f.deal else
                    f"{what} went from {was / 1000:,.0f}mm at the {f.b.last_year} year-end to {now / 1000:,.0f}mm on "
                    f"{f.b.ltm_end}, which usually means a merger, a purchase or a sale. {f.b.last_year + 1} therefore "
                    f"ends at today's debt, with {f.deal / 1000:,.0f}mm of cash "
                    f"{'spent on' if f.deal > 0 else 'received for'} the business in 'Acquisitions and intangible "
                    "assets'. Check capex, D&A and the cost shares against management's guidance: they still come from "
                    "the years before it."))
    stepped = max((getattr(x, "stepped", 0.0) for x in (f.stack, getattr(f.stack, "annual", None)) if x), default=0.0)
    raised = [i for i in (f.debt.get("instruments") or []) if getattr(i, "first_coupon", None)]
    if stepped > 1000 and raised:
        out.append((8e11, "Coupons raised by rating cuts",
                    f"{', '.join(i.name for i in raised)}: rating cuts have raised these coupons to their limit, so the table "
                    "of debt uses the first coupon plus 2.00%, the usual limit. The filing doesn't print today's rate: "
                    "check it on FINRA or Bloomberg. It falls again if the rating is raised."))
    elif stepped > 1000:
        out.append((8e11, "Some coupons move with the credit rating",
                    f"The company has {stepped / 1000:,.0f}mm of notes whose interest rate goes up when the rating is cut "
                    "(and down when it is raised). The table of debt shows each note's first coupon, because the filing "
                    "doesn't tag today's. Check them in the 10-K's debt note and type over them: Newell's 5.375% notes "
                    "pay 7.375%."))
    if not f.ltm_ok:
        out.append((1e12, "The LTM column is blank",
                    f"An accurate last twelve months couldn't be built: {f.got.ltm_why}. Use the latest 10-K year "
                    "for leverage and coverage, or fill the LTM column in from the 10-Qs by hand."))
    shares = sorted([i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue"],
                    key=lambda i: -i.value)
    for n, i in enumerate(shares[:2]):
        hist = [-i.hist[c] / _rev(f)[c] for c in f.cols if c in i.hist and _rev(f).get(c)]
        spread = (max(hist) - min(hist)) if hist else 0.0
        mid = _median(hist[-3:])                     # else it is held at the latest twelve months' share (_fit_is)
        basis = "see its note" if getattr(i, "capped", False) else "the middle of the last 3 years" if mid is not None and abs(mid - i.value) < 0.0005 else \
            "its share over the latest twelve months" if f.ltm_ok else "see its note"
        out.append((0.01 * rev * max(1.0, spread * 100),
                    f"{i.name}: the {'second-biggest' if n else 'biggest'} cost assumption",
                    (f"Comes from your Cost build (the Segment analysis tab); it ran {_pct(min(hist))}–"
                     f"{_pct(max(hist))} of revenue over five years. " if i.key in f.cost_map else
                     f"Held at {_pct(i.value)} of revenue ({basis}; it ran "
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
        if corporate(f):
            out.append((0.2 * rev, "Vehicle debt is left out of leverage and coverage",
                        "The vehicles have debt of their own, secured by them. Debt, interest and EBITDA here are the "
                        f"company's own: vehicle depreciation and vehicle interest are taken out of EBITDA"
                        f"{row('ebitda_fleet')}. Leverage with vehicle debt included is its own line{row('lev_all')}."))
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
        own = d.get("refi_bond") is not None
        said = {"typed": "the bond yield you typed", "market": "what its own bonds trade at", "rating": "the market yield for its rating",
                }.get(d.get("refi_key", "")) if d.get("refi_words") else None
        out.append((debt_size * 0.75, f"Refinancing yield: {said}" if said else
                    "Refinancing yield: the company's newest bond" if own else
                    "Refinancing yield: the rating is a guess",
                    f"Debt that comes due is refinanced at {_pct(d['refi'], 2)}, {_refi_words(d)}{row('dn_refi')}. " +
                    (f"Secured notes are refinanced at {_pct(d['refi_sec'], 2)}{row('dn_refi_sec')}. " if "Secured" in _replaced_by(d) else "") +
                    (f"Loans are replaced by loans at SOFR plus {_pct(d['refi_loan'], 2)}{row('dn_refi_loan')}. "
                     if "Loan" in _replaced_by(d) else "") +
                    (f"To use another rate, change the interest rate on debt{row('ltd_rate')}." if not f.debt_table else
                     "Change it there and the model follows." if said else
                     "The coupon is from the day the bond was sold: if it trades well below par today, use its yield "
                     "to worst instead." if own else
                     "If the company's actual rating is different, change it to that rating's yield (FRED: "
                     "BAMLC0A4CBBBEY for BBB, BAMLH0A1HYBBEY for BB, BAMLH0A2HYBEY for B).")))
        undated = [i for i in d["instruments"] if not i.due]
        if undated:
            out.append((debt_size * 0.3 * sum(i.amount for i in undated) / (d["total"] or 1.0),
                        f"Debt with no due year in the {d['form']}'s data",
                        f"{len(undated)} of the {len(d['instruments'])} instruments have no due year tagged ("
                        + ", ".join(i.name for i in undated[:4]) + ("…" if len(undated) > 4 else "") +
                        "), so they keep today's rate through 2030." + (
                            f" Fill their due years in from the 10-K's debt note{row('dn_0')}." if f.debt_table else "")))
        guessed = [i for i in d["instruments"] if i.floating and ("implies" in i.source or "template" in i.source)]
        if guessed:
            how = (f"the margin last year's interest expense implies ({_pct(d['implied'], 2)})" if d.get("implied")
                   is not None else "the template's 2%")
            out.append((debt_size * 0.3, f"Loan margins not in the {d['form']}'s data",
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
    for p in f.got.problems:
        out.append((0.0, "Only the total in the 10-K", p + "."))
    if f.bs_note:
        out.append((0.0, "Balance sheet starts later", f.bs_note))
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
    ins, total, no_rate = _usable(f, st.annual or st, debt_bs, rv_bs)
    cover = total / debt_bs if debt_bs else 0.0
    year = st.annual or st
    plan = dict(instruments=[], cover=cover, debt_bs=debt_bs, total=total, no_rate=no_rate, fiscal_end=year.fiscal_end,
                year_end=year.fiscal_end, form="10-K",
                revolver=year.revolver_spread, revolver_why=year.revolver_why, used=False)
    newer = _newer_debt(f, st)
    f.debt = plan
    if not ins or not 0.6 <= cover <= 1.25:
        if newer is None:
            return
        ins, total = [], 0.0                         # only the 10-Q's list adds up
    # floating loans with no margin in the file: the margin last year's interest expense implies
    sofr = f.b.sofr.get(last)
    unknown = [i for i in ins if i.floating and i.spread is None]
    implied = None
    if unknown and sofr is not None and total:
        paid = -f.b.hist.get("int_expense", {}).get(last, 0.0)
        fixed = sum(i.amount * i.coupon for i in ins if not i.floating)
        known = sum(i.amount * (sofr + i.spread) for i in ins if i.floating and i.spread is not None)
        fl = sum(i.amount for i in unknown)
        if paid and fl:
            x = (paid * (total / max(total, debt_bs)) - fixed - known) / fl - sofr
            implied = x if 0.005 <= x <= 0.06 else None
    plan["other_interest"] = _other_interest(f, ins, total, sofr, implied) if ins else 0.0
    if newer is not None:                            # today's debt, from the 10-Q; last year's interest is the 10-K's
        ins = _from_10k(newer["instruments"], st)
        plan.update(newer, form="10-Q", fiscal_end=st.fiscal_end, revolver=st.revolver_spread,
                    revolver_why=st.revolver_why)
        unknown = [i for i in ins if i.floating and i.spread is None]
    for i in unknown:
        i.spread = implied if implied is not None else 0.02
        i.source = (f"the margin {f.b.last_year}'s interest expense implies" if implied is not None else
                    f"not in the {plan['form']}'s data: the template's 2% (check the debt note)")
    ebitda = None
    h = f.b.hist
    at, owed = last, debt_bs + rv_bs                 # the same Adj. EBITDA and debt as the Output tab, the latest there is
    if f.ltm_ok and h.get("pretax", {}).get(LTM) is not None:
        now = sum(i.ltm or 0.0 for i in f.bs_items if i.tag in ("debt", "revolver"))
        at, owed = (LTM, now) if now else (at, owed)
    if h.get("pretax", {}).get(at) is not None:
        ebitda = (h["pretax"][at] - h.get("int_expense", {}).get(at, 0.0) - h.get("int_income", {}).get(at, 0.0)
                  + sum(h.get(k, {}).get(at) or 0.0 for k in ("dna", "addbacks", "sbc")))
    lev = owed / ebitda if ebitda and ebitda > 0 else None
    band = RO.band_for(lev)
    o = f.b.outlook
    y = (o.yields.get(band) if o is not None else None)
    ins = _fiscal_dues(f, ins, year.fiscal_end)
    plan.update(instruments=ins, band=band, leverage=lev, used=True, implied=implied,
                **_refi_rate(st, ins, y, RO.YIELD_NAMES.get(band, ""), o.yields.get("BBB") if o is not None else None,
                             getattr(f.b, "refi_look", None)))


def _fiscal_dues(f: Fitted, ins: list, year_end: str) -> list:
    """Due years as fiscal years, for a year that ends between May and November: Open Text's 6.9% notes are due in December 2027, which is
    its fiscal 2028. The day the filing gives decides; without one, notes due "next year" that the newest balance sheet doesn't have
    in current debt can't be due before the next year end."""
    m = int(str(year_end)[5:7] or 12)
    if not 5 <= m <= 11:                             # (a year ending January to April: the schedule's own rule, `early`)
        return ins
    short = [i for i in f.bs_items if i.tag == "debt" and i.kind != "ncl"]
    soon = sum((i.ltm if f.ltm_ok and i.ltm is not None else i.hist.get(f.cols[-1])) or 0.0 for i in short)
    out = []
    for i in ins:
        late = i.due_month > m if i.due and i.due_month else bool(
            i.due == f.b.last_year + 1 and short and soon < 0.5 * i.amount)
        if late:
            i = copy(i)
            i.due += 1
            i.source = (i.source + "; " if i.source else "") + f"due after the {i.due - 1} fiscal year ends, so in fiscal {i.due}"
        out.append(i)
    return out


def uses_revolver(f: Fitted) -> bool:
    """Is the revolver part of how the company runs (drawn at most year ends, or last year and still)? If not, the projections keep it at
    zero: debt is repaid early, and shares bought back, only with cash the company has."""
    rv = [i for i in f.bs_items if i.tag == "revolver"]
    at = lambda c: sum((i.ltm if c == LTM else i.hist.get(c)) or 0.0 for i in rv)      # noqa: E731
    drawn = [at(c) > 0 for c in f.cols]
    from . import debt_stack as DS
    year_end = getattr(f.stack, "annual", None) or f.stack              # (Clean Harbors' $120mm of 2026 is no habit: none at any year end)
    inside = any(DS.REVOLVER.search(i.name) for i in getattr(year_end, "instruments", None) or []) and _revolver_inside(f) > 0
    return sum(drawn) >= 3 or bool(drawn and drawn[-1] and f.ltm_ok and at(LTM) > 0) or inside


def refinanced(f: Fitted) -> tuple:
    """(share of what it repays that the company borrows again, why), from the years when it really refinanced: years with a purchase or
    a sale of a business say how that was paid for, not what it does with a maturity."""
    h, paid, back, again, yrs = f.b.hist, _bought(f), 0.0, 0.0, []
    debt = lambda c: sum(i.hist.get(c) or 0.0 for i in f.bs_items if i.tag == "debt")      # noqa: E731
    left = 0
    for p, c in zip(f.cols, f.cols[1:]):
        out, new = h.get("debt_repaid", {}).get(c), h.get("debt_issued", {}).get(c)
        if not out or out < 0.05 * max(debt(p), 1.0):
            continue
        if max(paid.get(c, 0.0), h.get("sold_business", {}).get(c) or 0.0) > 0.25 * out:
            left += 1
            continue
        if new is not None:
            back, again = back + out, again + new
            yrs.append(str(_yr(f)[c])[:4])
    if not back or not again:
        return 1.0, ("Every maturity is replaced with new notes. " + (
            f"The {left} year{'s' if left != 1 else ''} with large repayments also had a business bought or sold, so they don't show "
            "what it does with a maturity." if left else "The last five years show no refinancing to go by."))
    share = round(min(max(again / back, 0.5), 1.1), 2)
    return share, (f"In {', '.join(yrs)} the company repaid {back / 1000:,.0f}mm and borrowed {again / 1000:,.0f}mm again: {again / back:.0%}"
                   + (f", held to {share:.0%}" if abs(share - again / back) > 0.006 else "") +
                   ". Years with a business bought or sold are left out.")


def _from_10k(ins: list, st) -> list:
    """A 10-Q's list often leaves out when a loan is due (Clean Harbors: "Term Loans", in its 10-K "2032 Term Loans"): the 10-K's year, and
    its margin, when only one loan there fits. The revolver's margin is the filing's own. The revolver comes first, then loans, then bonds by due year."""
    from . import debt_stack as DS
    old = [i for i in st.annual.instruments if i.floating and not DS.REVOLVER.search(i.name)]
    mine = [i for i in ins if i.floating and not DS.REVOLVER.search(i.name)]
    out = []
    for i in ins:
        if i in mine and (i.due is None or i.spread is None):
            fits = [o for o in old if abs(o.amount - i.amount) <= 0.1 * i.amount and (i.due is None or o.due in (None, i.due))]
            if len(fits) == 1 and sum(abs(x.amount - fits[0].amount) <= 0.1 * x.amount for x in mine) == 1:
                i = copy(i)
                if i.due is None and fits[0].due:
                    i.due, i.source = fits[0].due, (i.source + "; " if i.source else "") + "the due year is the 10-K's"
                i.spread = fits[0].spread if i.spread is None else i.spread
        elif i.floating and i.spread is None and DS.REVOLVER.search(i.name) and st.revolver_spread:
            i = copy(i)
            i.spread, i.source = st.revolver_spread, "the revolver's own margin"
        out.append(i)
    return sorted(out, key=lambda i: (not DS.REVOLVER.search(i.name), not i.floating, i.due or 9999))


def _refi_rate(st, ins: list, market, market_name: str, bbb, look=None) -> dict:
    """What debt that comes due is refinanced at (engine/refi_market.py has the references and their order). Bonds: one rate for
    unsecured notes (refi) and one for secured ones (refi_sec). Loans: today's SOFR plus the company's own margin (refi_loan).
    market and bbb: (date, %) from FRED, the yield for the rating its leverage points to, and for BBB. look: a
    refi_market.Market with fund prices, index spreads, the S&P rating and a typed yield; None: the filings and those yields only."""
    from . import debt_stack as DS, filing_terms as FT, rate_outlook as RO, refi_market as RM
    from .refinancing import RECENT_DAYS
    ranks = dict(zip(map(id, ins), FT.secured(ins)))
    had = {(round(i.coupon or 0.0, 4), i.due) for i in st.annual.instruments} if getattr(st, "annual", None) else None
    end = dt.date.fromisoformat(st.fiscal_end[:10])

    def own(i):
        sold = dt.date.fromisoformat(i.sold[:10]) if i.sold else None
        recent = had is not None and (round(i.coupon, 4), i.due) not in had or sold is not None and (end - sold).days <= RECENT_DAYS
        return RM.Own(i.name, i.coupon, i.due, ranks[id(i)], sold, recent, getattr(i, "first_coupon", None))
    newest = {k: _newest_bond(st, [i for i in ins if k is None or ranks[id(i)] == k]) for k in (True, False, None)}
    facts = {k: own(i) for k, i in newest.items() if i is not None}
    bonds = [own(i) for i in ins if _plain_bond(i)]
    band = next((k for k, v in RO.YIELD_NAMES.items() if v == market_name), market_name)
    guess = (market[1] / 100.0, band, market[0]) if market else None
    m = look or RM.Market(dt.date.today())
    lists = {k: RM.references(bonds, facts, m, k, guess, bbb[1] / 100.0 if bbb else None) for k in (False, True)}
    used, sec = RM.choose(lists[False]), RM.choose(lists[True])
    bond = newest[False] or newest[None]
    bond = bond if used is None or used.key == "bond" else None      # (nothing else to go by: even an old, cheap coupon)
    rate = used.rate if used else bond.coupon if bond is not None else 0.07
    loans = [i for i in ins if i.floating and i.spread is not None]
    loans = [i for i in loans if not DS.REVOLVER.search(i.name)] or loans
    size = sum(i.amount for i in loans)
    last = newest[False] or newest[None]
    stale = last is not None and not own(last).recent and bbb and last.coupon < bbb[1] / 100.0
    return dict(refi=rate, refi_name=market_name if used and used.key == "guess" else "", refi_bond=bond,
                refi_words=used.words if used and look is not None else "", refi_key=used.key if used else "",
                refi_sec=sec.rate if sec else rate, refi_sec_words=sec.words if sec else "",
                refi_loan=(sum(i.amount * i.spread for i in loans) / size if size else loans[0].spread) if loans else None,
                refi_market=market[1] / 100.0 if market else None, refi_date=market[0] if market else "",
                refi_stale=last if stale and market else None, refi_own=last, refi_recent=last is not None and own(last).recent,
                refi_bbb=bbb[1] / 100.0 if bbb else None, refi_bonds=bonds, refi_newest=facts, refi_guess=guess)


def _refi_words(d: dict) -> str:
    """Where the refinancing yield comes from, in a sentence's middle."""
    lev = f"{d['leverage']:.1f}x" if d.get("leverage") else "unknown"
    guess = f"a {d.get('band', 'BB')} rating, picked from leverage of {lev} debt to EBITDA"
    if d.get("refi_words"):
        own = d.get("refi_own")
        return d["refi_words"] + (f"; for comparison, the company's newest bond ({own.name}) pays {_pct(own.coupon, 2)}"
                                  if own is not None and d.get("refi_key") != "bond" else "")
    if d.get("refi_bond") is not None:
        m = d.get("refi_market")
        return (f"the coupon of the company's own newest bond ({d['refi_bond'].name}, due {d['refi_bond'].due}" +
                (f", sold {dt.date.fromisoformat(d['refi_bond'].sold):%B %Y}" if d["refi_bond"].sold else "") + ")" +
                (f"; for comparison, the market yield is {_pct(m, 2)} for {guess}" if m else ""))
    if not d.get("refi_name"):
        return "a placeholder: no bond of its own and no market yield could be read"
    old = d.get("refi_stale")
    return (f"today's market yield for {guess} ({d['refi_name']}, FRED, {d['refi_date']}), because " +
            (f"its newest bond's coupon ({_pct(old.coupon, 2)}, due {old.due}) is below what even a BBB company pays "
             "today, so it dates from cheaper times" if old is not None else "no fixed-rate bond of its own could be read"))


def _plain_bond(i) -> bool:
    """A fixed-rate US dollar bond that isn't convertible or tax-exempt: its rate says what the company pays for a new one."""
    return bool(not i.floating and i.due and i.coupon and re.search(r"note|bond|debenture", i.name, re.I) and not re.search(
        r"convert|exchang|tax.?exempt|municipal|\beuros?\b|sterling|\bGBP\b|\bCAD\b", i.name, re.I))


def _newest_bond(st, ins: list):
    """The fixed-rate bond sold most lately, as far as the filings tell: one in the 10-Q that the 10-K didn't have, else
    the longest one of a usual length (ten years or less: Newell's 2046 notes are from 2016)."""
    old = {(round(i.coupon or 0.0, 4), i.due) for i in st.annual.instruments} if getattr(st, "annual", None) else None
    bonds = [i for i in ins if _plain_bond(i)]
    dated = [i for i in bonds if i.sold]
    if dated:                                        # the filings say when: the latest one sold
        first = max(dated, key=lambda i: (i.sold, i.due, i.amount))
        late = [i for i in bonds if old and not i.sold and (round(i.coupon, 4), i.due) not in old]
        if not late or first.sold > st.annual.fiscal_end:
            return first
    new = [i for i in bonds if old and (round(i.coupon, 4), i.due) not in old]
    year = int(str(st.fiscal_end)[:4])
    return max(new or [i for i in bonds if i.due <= year + 10] or bonds, key=lambda i: (i.due, i.amount), default=None)


def _latest_debt(f: Fitted) -> None:
    """The debt path from the newest 10-Q: the first projected year ends at its debt, what falls due comes from its own
    bonds, and after a purchase or sale the cash that went with it is put through (f.deal). NRG bought $10.6bn of power
    plants in January 2026: its projections kept the debt and the cash from before."""
    b, A, last = f.b, f.b.assumptions, f.cols[-1]
    if not f.ltm_ok or getattr(A["current_portion"], "answered", False):
        return
    debts = [i for i in f.bs_items if i.tag == "debt"]
    if not debts or any(i.ltm is None for i in debts):
        return
    beg = sum(i.hist.get(last, 0.0) for i in debts if i.kind == "ncl")
    cur, now = sum(i.hist.get(last, 0.0) for i in debts) - beg, sum(i.ltm for i in debts)
    if beg <= 0 or now <= 0:
        return
    grew = _grew_since(f, last)
    if grew:
        cash = sum((i.ltm or 0.0) - i.hist.get(last, 0.0) for i in f.bs_items if i.tag == "cash")
        rv = sum((i.ltm or 0.0) - i.hist.get(last, 0.0) for i in f.bs_items if i.tag == "revolver")
        spent = now + rv - beg - cur - cash + (getattr(b, "ytd_free", None) or 0.0)
        big = 0.03 * sum(i.hist.get(last, 0.0) for i in f.bs_items if i.kind in ("ca", "nca"))
        if not any(i.tag == "gwi" for i in f.bs_items) or getattr(b, "deals", None) or f.fleet_debt:
            return                                           # nowhere to put the purchase, or you answered it yourself
        f.deal = round(spent, 0) if abs(spent) > big else 0.0
        now += rv if rv > 0 else 0.0
    dues, fifth, d = None, 0.0, f.debt
    if d.get("used") and d.get("form") == "10-Q" and int(str(d["year_end"])[5:7] or 12) >= 9:
        ins = d["instruments"]
        total, dated = sum(i.amount for i in ins), sum(i.amount for i in ins if i.due)
        if total and dated >= 0.85 * total:
            dues = [sum(i.amount for i in ins if i.due == b.last_year + 2 + t) * now / total for t in range(5)]
    if d.get("used"):                                # the 10-K's schedule stops a year short of the last projected one
        fifth = sum(i.amount for i in d["instruments"] if i.due == b.last_year + 6)
    MB.debt_path(b, beg, cur, now, dues, hold=A["current_portion"].values[0] or 0.0, fifth=fifth)


def _usable(f: Fitted, st, debt_bs: float, rv_bs: float) -> tuple:
    """(instruments the debt schedule can use, their total, those with no rate at all)."""
    from . import debt_stack as DS
    ins = [i for i in st.instruments if not (f.fleet_debt and FLEET_DEBT.search(i.name))]
    if rv_bs > 0:                                   # the revolver has its own line and rate
        ins = [i for i in ins if not DS.REVOLVER.search(i.name)]
    no_rate = [i for i in ins if not i.floating and i.coupon is None]
    ins = [i for i in ins if i not in no_rate]
    total = sum(i.amount for i in ins)
    if debt_bs and total > 1.03 * debt_bs:          # the same notes tagged twice (by issuer, say)
        keep = []
        for i in sorted(ins, key=lambda x: (x.due is None, -x.amount)):
            twin = next((k for k in keep if k.coupon == i.coupon and k.floating == i.floating and
                         (k.due == i.due or None in (k.due, i.due)) and
                         abs(k.amount - i.amount) <= 0.02 * max(k.amount, i.amount)), None)
            if twin is None:
                keep.append(i)
        ins = [i for i in ins if i in keep]
        total = sum(i.amount for i in ins)
    return ins, total, no_rate


def _newer_debt(f: Fitted, st) -> Optional[dict]:
    """The debt in a 10-Q filed since the 10-K, when it lists all of it: its instruments add up to that quarter's
    balance sheet. Many 10-Qs give only what changed (Norwegian Cruise: 4 of 33), and then the 10-K's list is kept."""
    if st.annual is None or not f.ltm_ok or st.fiscal_end[:10] != str(f.got.ltm_end)[:10]:
        return None
    debt = [i.ltm for i in f.bs_items if i.tag == "debt"]
    if not debt or None in debt or not sum(debt) > 0:
        return None
    debt, rv = sum(debt), sum(i.ltm or 0.0 for i in f.bs_items if i.tag == "revolver")
    ins, total, no_rate = _usable(f, st, debt, rv)
    if not 0.9 <= total / debt <= 1.1 or sum(i.amount for i in no_rate) > 0.05 * debt:
        return None
    return dict(instruments=ins, total=total, cover=total / debt, debt_bs=debt, no_rate=no_rate)


def _other_interest(f: Fitted, ins: list, total: float, sofr, implied=None) -> float:
    """Last year's interest expense that the listed debt doesn't explain: interest on finance leases, and the fees
    and discounts written off each year. Performance Food: $414mm paid, about $270mm of it on its notes and loan.
    0.0 when the gap is small (the debt moves during a year, so a small gap means nothing)."""
    last, before = f.cols[-1], f.cols[-2]
    if sofr is None and any(i.floating for i in ins):
        return 0.0
    paid = -sum(i.hist.get(last, 0.0) for i in f.is_items if i.way == "debt_schedule")
    held = [sum(i.hist.get(c, 0.0) for i in f.bs_items if i.tag in ("debt", "revolver")) for c in (before, last)]
    margin = 0.02 if implied is None else implied        # (for a loan whose margin the filing doesn't give)
    rate = sum(i.amount * ((sofr + (margin if i.spread is None else i.spread)) if i.floating else i.coupon)
               for i in ins) / total
    if not all(held) or paid <= 0 or not 0.6 < held[1] / held[0] < 1.6:
        return 0.0                                           # (a year with a big deal: the average says little)
    gap = paid - rate * sum(held) / 2.0
    most = 0.85 if _financing_obligation(f) else 0.60        # Caesars: 1.5bn of its 2.3bn is on the casinos it leases
    return round(gap, 0) if 0.10 <= gap / paid <= most else 0.0


def _property_wear(dep: dict, most: dict, ends: dict, cols: list) -> dict:
    """The depreciation of property alone. When the reported one is more than all the property there was (most: the
    year's opening PP&E plus capex) it holds something else: Gen Digital's has $275mm of software amortization, on
    $71mm of PP&E. Then each year's wear is what the PP&E really lost."""
    if sum(dep[c] > most[c] for c in cols[-3:] if c in most) < 2:
        return dep
    return {c: min(dep[c], max(most[c] - ends[c], 0.0)) if c in most else min(dep[c], ends[c] / 3) for c in cols}


def _revolver_size(f: Fitted) -> Optional[float]:
    """The revolver's size, $000s; None when more is drawn than that (Uniti: two revolvers since its merger, and the
    filing gives the size of only one)."""
    from . import debt_stack as DS
    size = getattr(f.stack, "revolver_size", None)
    drawn = sum(i.amount for i in getattr(f.stack, "instruments", None) or [] if DS.REVOLVER.search(i.name))
    return size if size and size >= 0.99 * drawn else None


def _revolver_inside(f: Fitted) -> float:
    """$000s drawn on the revolver that the balance sheet counts in its long-term debt lines."""
    from . import debt_stack as DS
    return sum(i.amount for i in f.debt.get("instruments") or [] if DS.REVOLVER.search(i.name)) if f.debt.get("used") else 0.0


def _financing_obligation(f: Fitted) -> float:
    """$000s owed on buildings sold and leased back that the balance sheet keeps outside the debt lines."""
    return sum(i.hist.get(f.cols[-1], 0.0) for i in f.bs_items if i.kind in ("cl", "ncl") and i.tag not in ("debt", "revolver")
               and re.search(r"financing (obligation|liabilit)|failed sale", i.name, re.I))


def _replaced_by(d: dict) -> list:
    """What replaces each bond or loan when it comes due, in order: "Loan", "Secured" or "Unsecured" notes."""
    from . import filing_terms as FT
    ins = d["instruments"]
    return ["Loan" if i.floating and d.get("refi_loan") is not None else "Secured" if s else "Unsecured"
            for i, s in zip(ins, FT.secured(ins))]


def _debt_table(f: Fitted, sh: "Sheet", fy: int) -> bool:
    """New schedule: the 10-K's debt instrument by instrument, and each one's rate in each projected year."""
    d = f.debt
    ins = d["instruments"]
    sh.title("DEBT IN THE COMPANY'S DEBT NOTE", note=(
        f"New schedule (not in the template): the company's debt at {d['fiscal_end']}, read from the {d['form']}'s tagged data "
        "(XBRL), one row per bond or loan. Columns D to H: amount ($000s), rate type, coupon (fixed) or margin over "
        "SOFR (floating), the year it is due, and what replaces it then. Columns I to M: its rate in each projected year: a fixed "
        "coupon until it is due, SOFR plus the margin for loans, and the refinancing rate of its kind below once it is due (half the "
        "year in its due year). The weighted average feeds the long-term debt's interest rate above. All blue cells "
        "can be changed."))
    sh.add(None, f"Instrument (at {d['fiscal_end']})", bold=True, label_only=True,
           extra=[("D{r}", "Amount", "General", False), ("E{r}", "Type", "General", False),
                  ("F{r}", "Rate / margin", "General", False), ("G{r}", "Due", "General", False),
                  ("H{r}", "Replaced by", "General", False)] +
                 [(f"{c}{{r}}", f"={c}{fy}", "0\\P_);\\(0\\P\\)", False) for c in PROJ])
    first = sh.r
    kinds = _replaced_by(d)
    refi = first + len(ins) + 1                      # the rates below the average: unsecured notes, then secured ones, then loans
    sec = refi + 1 if "Secured" in kinds else None
    loan = refi + (2 if sec else 1) if "Loan" in kinds else None
    early = 1 <= int(str(d["year_end"])[5:7] or 12) <= 4 and int(str(d["year_end"])[8:10] or 31) > 7
    #        a year ending in January 2031 holds what falls due in 2030 (Macy's)
    for k, i in enumerate(ins):
        r = sh.r
        old = (f'IF($E{r}="Fixed",$F{r},{{c}}{sh["sofr"]}+$F{r})')
        due = f"$G{r}+1" if early else f"$G{r}"
        cells = [("D{r}", round(i.amount, 0), MONEY, True), ("E{r}", "Fixed" if not i.floating else "SOFR +",
                                                             "General", False),
                 ("F{r}", round(i.coupon if not i.floating else i.spread, 5), "0.000%", True),
                 ("G{r}", i.due if i.due else "", "0", True)]
        cells.append(("H{r}", kinds[k], "General", True))
        for c in PROJ:
            o = old.replace("{c}", c)
            new = f"$F${refi}"
            new = f'IF($H{r}="Secured",$F${sec},{new})' if sec else new
            new = f'IF($H{r}="Loan",{c}${sh["sofr"]}+$F${loan},{new})' if loan else new
            cells.append((f"{c}{{r}}", f'=IF(ISNUMBER($G{r}),IF({due}<{c}${fy},{new},IF({due}={c}${fy},'
                                       f'({o}+{new})/2,{o})),{o})', "0.00%", False))
        why = i.source + ("" if i.due else f"; no due year in the {d['form']}'s data, so it stays throughout")
        sh.add("dn_" + str(k), i.name, label_only=True, indent=1, extra=cells,
               note=(f"From the {d['form']}'s debt note: {why}." if i.source else ""))
    last_row = sh.r - 1
    sh.add("dn_avg", "Weighted average rate", bold=True, top=True, label_only=True,
           extra=[("D{r}", f"=SUM(D{first}:D{last_row})", MONEY, False)] +
                 [(f"{c}{{r}}", f"=SUMPRODUCT($D${first}:$D${last_row},{c}{first}:{c}{last_row})/"
                                f"SUM($D${first}:$D${last_row})", "0.00%", False) for c in PROJ])
    sh.add("dn_refi", "Refinancing yield on " + ("unsecured notes that come due" if sec or loan else "debt that comes due"),
           label_only=True, indent=1, extra=[("F{r}", round(d["refi"], 5), "0.00%", True)],
           note=f"New row: what the company would pay to refinance today (an estimate): {_refi_words(d)}. Change it if you know better.")
    if sec:
        sh.add("dn_refi_sec", "Refinancing yield on secured notes that come due", label_only=True, indent=1,
               extra=[("F{r}", round(d["refi_sec"], 5), "0.00%", True)],
               note="New row: what the company would pay on new secured notes today (an estimate)" +
                    (f": {d['refi_sec_words']}" if d.get("refi_sec_words") else "") + ". Change it if you know better.")
    if loan:
        sh.add("dn_refi_loan", "Margin over SOFR on loans that replace loans", label_only=True, indent=1,
               extra=[("F{r}", round(d["refi_loan"], 5), "0.000%", True)],
               note="New row: the average margin on the company's own loans today. Change it if you know better.")
    sh.add(None, "Debt in the table vs. the balance sheet", label_only=True, indent=1,
           extra=[("D{r}", f"=D{sh['dn_avg']}/{round(d['debt_bs'], 0)}", "0%", False)])
    sh.skip()
    return early


def _no_debt_table(wb, f: Fitted, M: dict) -> set:
    """The typical format has no table of the company's bonds and loans: the rate it gives each year is typed into the debt's rate
    row, what falls due into the added years, and the table comes out. Returns its rows (empty when it isn't there)."""
    R, ws = M["rows"], wb[IN]
    if "dn_0" not in R:
        return set()
    a, avg, refi = R["dn_0"], R["dn_avg"], R["dn_refi"]
    end_ = max(v for k, v in R.items() if k.startswith("dn_refi"))
    paid = {k: ws[f"F{R[r]}"].value for k, r in (("Unsecured", "dn_refi"), ("Secured", "dn_refi_sec"), ("Loan", "dn_refi_loan")) if r in R}
    fy = next(v for k, v in R.items() if k.startswith("fy"))
    P = [c for c in (get_column_letter(x) for x in range(9, ws.max_column + 1)) if ws[f"{c}{avg}"].value]
    list_ = [[ws[f"{c}{r}"].value for c in "DEFGH"] for r in range(a, avg)]
    first, late = int(str(f.b.last_year)) + 1, 1 if M.get("early") else 0
    sofr = 0.0
    for n, c in enumerate(P):
        v, year, cost = ws[f"{c}{R['sofr']}"].value, first + n, 0.0
        if isinstance(v, (int, float)):
            sofr = v
        elif n and re.fullmatch(rf"={P[n - 1]}{R['sofr']}\+\$([A-Z]+)\${R['sofr']}", str(v)):
            sofr += ws[f"{re.search(r'[$]([A-Z]+)', v)[1]}{R['sofr']}"].value or 0.0
        elif not (n and str(v) == f"={P[n - 1]}{R['sofr']}"):
            return set()                              # a SOFR row this doesn't know: the table stays, so the rate stays right
        for amount, kind, rate, due, then in list_:
            own = rate if kind == "Fixed" else sofr + rate
            new = paid[then] + (sofr if then == "Loan" else 0.0)
            end = due + late if isinstance(due, (int, float)) else None
            cost += amount * (own if end is None or end > year else new if end < year else (own + new) / 2)
        MB._put(ws, f"{c}{R['ltd_rate']}", round(cost / sum(x[0] for x in list_), 5), "0.00%", blue=True)
        cell = ws[f"{c}{R['ltd_cur_pct']}"]
        if isinstance(cell.value, str) and "SUMIF(" in cell.value:
            owed = sum(x[0] for x in list_ if x[3] == year + (0 if late else 1))
            cell.value = re.sub(r"SUMIF\([^()]*\)", str(round(owed, 0)), cell.value)
    for r in range(1, ws.max_row + 1):
        if ws.cell(r, 3).row == R["ltd_rate"]:
            for c in range(9 + len(P), ws.max_column + 1):            # the step beside the row: each year has its own rate
                if not str(ws.cell(r, c).value).startswith("="):      # (the LTM's rate is a formula: it stays)
                    ws.cell(r, c).value = None
    top = a - 2                                       # its title and headings, down to the empty row after it
    return set(range(top, end_ + 3))


def _sum(cells: list) -> str:
    return "=" + ("+".join(cells) if cells else "0")


# --------------------------------------------------------------------------------------------- writing the model
def workbook(f: Fitted, to_year: Optional[int] = None, schedules: bool = False) -> bytes:
    """to_year: the last year to project (the bond's maturity); at least five years are. schedules: Credit Wizard's own
    schedules (engine/model_schedules.py) drive the model instead of the typical format's."""
    b, f.debt_table = f.b, bool(schedules)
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
    MB.no_loop(ws)
    if b.price:
        MB._put(ws, "F8", b.price, blue=True)
        MB._put(ws, "F9", MB._date(b.price_date), "m/d/yy;@", blue=True)
    MB._put(ws, "F10", MB._date(b.years[-1]), "m/d/yy;@", blue=True)
    if b.shares_mm:
        MB._put(ws, "F11", round(b.shares_mm, 3), blue=True)
    MB._put(ws, "F12", "Base case", blue=True)
    if b.rev_build is not None:
        prepare_builds(wb, f, looks["input"])
    sh = Sheet(ws, f)
    sh.looks = looks
    M = _lay_out(sh, f, wb)
    sh.write()
    sh.divide(M["sens_title"] - 2)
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
    MB.output_line(wb["Output"])
    R = M["rows"]
    fy = next(v for k_, v in R.items() if k_.startswith("fy"))
    ins = f.debt["instruments"] if "dn_0" in R else []
    MS.stretch(wb, MS.years_needed(b.last_year, to_year), dict(
        {k_: R[k_] for k_ in ("ltd_beg", "ltd_cur", "ltd_cur_pct", "ltd_iss_pct", "ltd_am")}, fy=fy,
        installment=0.0 if getattr(b.assumptions["current_portion"], "answered", False) else getattr(b, "installment", 0.0),
        dn=(R["dn_0"], R[f"dn_{len(ins) - 1}"]) if ins else None, early=bool(M.get("early"))),
        blocks=[("Segment analysis", 3, 30, "L")] if b.rev_build is None else [], back=_after_slowdown(f, R))
    f.schedules = SCH.add(wb, f, M, MS.years_needed(b.last_year, to_year)) if schedules else ([], [])
    _name_rows(wb, f, R)
    _no_empty(wb, f, M, set() if f.debt_table else _no_debt_table(wb, f, M))
    wb.calculation.iterate = True
    wb.calculation.iterateCount = 100
    wb.calculation.iterateDelta = 0.001
    wb.calculation.fullCalcOnLoad = True
    accounting(wb)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


CAN_GO = {"ebitda_addbacks", "sbc", "buybacks", "dividends", "receivables", "inventories", "other_current_assets", "payables", "accrued"}
STAY = re.compile(r"^(rv|rev|revolver|rev_(?!disc)\w+|rn_\w+|cf_rev|int_\w+|ltd_(beg|iss|iss_pct|cur|cur_pct|end|rate)|min_cash|cash_rate|sofr|"
                  r"cw_\w+|bb_plan|capex\w*|cf_capex|dep\w*|tax|g_tax|g_rev|d_\w+|ccc|check)$")


def _no_empty(wb, f: Fitted, M: dict, also: set) -> None:
    """Lines that are zero or n.a. in every year, actual and projected, come out (engine/empty_rows.py), and the rows in also."""
    from . import empty_rows
    R = M["rows"]
    keep = {R[k] for k in R if STAY.match(k)} | {r for k, rows in key_rows(f, R).items() if k not in CAN_GO for r in rows}
    f.removed, said = empty_rows.remove(wb, IN, keep, M["sens_title"], ("Projection Explanations",), tuple(PROJ), also)
    f.judgment = [tuple(said(x) if isinstance(x, str) else x for x in j) if isinstance(j, tuple) else said(j) if isinstance(j, str) else j
                  for j in f.judgment]


def key_rows(f: Fitted, R: dict) -> dict:
    """{line item key of model_loader.ITEMS: the rows that make it up}. The rows carry the 10-K's own names, so the
    bond function is told which is which instead of guessing (a company can also have several rows for one item)."""
    BS = f.bs_items

    def bs(pred):
        return [R[i.key] for i in BS if i.key in R and pred(i)]

    plain = {"revenue": "rev", "ebitda": "ebitda", "ebitda_addbacks": "addbacks", "adj_ebitda": "adj",
             "net_income": "ni", "ebit": "ebit", "dna": "da",
             "capex": "capex_own" if "capex_own" in R else "capex", "total_assets": "ta",
             "total_liabilities": "tl", "total_equity": "te", "balance_check": "check", "cfo": "cfo", "cfi": "cfi",
             "buybacks": "cf_bb", "dividends": "cf_div", "revolver_flow": "cf_rev", "debt_flow": "cf_debt",
             "net_change_cash": "cf_net", "sbc": "sbc", "revolver": "rv"}
    out = {k: [R[v]] for k, v in plain.items() if v in R}
    own = "ebitda_fleet" in R                        # the vehicles' debt and costs are kept apart (corporate)
    out["interest"] = [R[i.key] for i in f.is_items if i.key in R and
                       (i.way == "debt_schedule" or i.way == "fleet_interest" and not own)]
    debt = ("debt",) if own else ("debt", "fdebt")
    if own:
        out["vehicle_debt"] = bs(lambda i: i.tag == "fdebt")
        out["vehicle_interest"] = [R[k] for k in f.fleet_int]
        out["vehicle_depreciation"] = [R[k] for k in f.fleet_da]
        out["vehicle_debt_flow"] = [R["cf_fdebt"]] if "cf_fdebt" in R else []
        out["dna"] = [R["da"]] + out["vehicle_depreciation"]     # (a cost line is negative: the company's own D&A)
    out["cash"] = bs(lambda i: i.tag == "cash" or (i.role == "cash" and re.match(r"cash\b(?!.*overdraft)", i.name, re.I)))
    out["current_debt"] = bs(lambda i: i.tag in debt and i.kind == "cl")
    out["long_term_debt"] = bs(lambda i: i.tag in debt and i.kind != "cl")
    out["receivables"] = bs(lambda i: i.role == "receivables")
    out["payables"] = bs(lambda i: i.role == "payables" and i.kind == "cl")
    out["retained_earnings"] = bs(lambda i: i.tag == "re")
    if any(i.kind == "ca" for i in BS):              # the rest of current assets and liabilities (working capital)
        out["inventories"] = bs(lambda i: i.kind == "ca" and i.role == "inventory")
        known = set(out["cash"] + out["receivables"] + out["inventories"])
        out["other_current_assets"] = [r for r in bs(lambda i: i.kind == "ca") if r not in known]
        known = set(out["current_debt"] + out["payables"])
        out["accrued"] = [r for r in bs(lambda i: i.kind == "cl" and i.tag != "fdebt") if r not in known]
    return {k: v for k, v in out.items() if v}


def _name_rows(wb, f: Fitted, R: dict) -> None:
    from openpyxl.workbook.defined_name import DefinedName
    for key, rows in key_rows(f, R).items():
        name = ROW_NAME + key
        wb.defined_names[name] = DefinedName(name, hidden=True,
                                             attr_text=",".join(f"'{IN}'!$C${r}" for r in rows))


def _zeros(f: Fitted) -> None:
    """A line that isn't on a year's statement is 0 that year: the number 0 is written, not an empty cell."""
    for i in f.is_items + f.bs_items:
        for c in f.cols:
            if i.hist.get(c) is None and (i in f.is_items or c in f.bs_cols):
                i.hist[c] = 0.0
        if i.ltm is None and f.ltm_ok:
            i.ltm = 0.0


AGO = "AGO"                                           # in a row's formula: the balance a year before the LTM's


class NoData(Exception):
    """The filings don't give a figure this cell needs: the cell says n.a."""


def _year_ago(f: Fitted) -> dict:
    """{row key: the balance twelve months before the LTM's balance sheet}, from last year's 10-Q for the same quarter."""
    got = getattr(f.got, "ago", None) or {}
    if not f.ltm_ok or not got:
        return {}
    out, sale = {}, getattr(f.got, "for_sale", None) or {}       # put up for sale since: not a change in working capital
    for i in f.bs_items:
        if i.group is None or i.ltm is None:
            continue
        out[i.key] = sum((got.get((T.BS, ln.item), 0.0) + sale.get((T.BS, ln.item), 0.0)) * f.got.signs.get((T.BS, ln.item), 1) for ln, _ in i.group.members)
    total = lambda pred: sum(out.get(i.key, 0.0) for i in f.bs_items if pred(i))      # noqa: E731
    out["rv"] = out["rev_end"] = total(lambda i: i.tag == "revolver")
    out["ppe_end"], out["re_end"] = total(lambda i: i.tag == "ppe"), total(lambda i: i.tag == "re")
    out["ltd_end"] = total(lambda i: i.tag == "debt" and i.kind == "ncl")
    out["debt_total"] = total(lambda i: i.tag == "debt")
    for key, role in (("gw_end", "goodwill"), ("in_end", "intangibles")):
        out[key] = _of_role(f, got, role)
    return out


def _of_role(f: Fitted, values: dict, role: str) -> float:
    """Goodwill or the intangible assets in one balance sheet ({(statement, line): value})."""
    return sum(values.get((T.BS, ln.item)) or 0.0 for i in f.bs_items if i.tag == "gwi" for ln, _ in i.group.members if ln.role == role)


def _lay_out(sh: Sheet, f: Fitted, wb) -> dict:
    """Every row of the Financial model input tab, top to bottom. Returns the rows other tabs need."""
    b = f.b
    M = {}
    _zeros(f)

    ago = _year_ago(f)

    def X(key, c):
        if c != AGO:
            return f"{c}{sh[key]}"
        if ago.get(key) is None:
            raise NoData(key)
        return f"({round(ago[key], 3)})"

    # ---------------------------------------------------------------- income statement
    sh.title("INCOME STATEMENT")
    sh.years()
    sh.skip()
    revs = [i for i in f.is_items if i.kind == "rev"]
    many = len(revs) > 1
    rev_note = ("The 10-K shows revenue on several lines, so each has its own line here (the template has one). Each " + ("grows as in the Revenue build (the Segment analysis tab)." if f.b.rev_build is not None else
                   "grows at the revenue growth rate below.") if many else "")
    for i in revs:
        sh.add(i.key, i.name, hist=i.hist, ltm=i.ltm, proj=lambda c, p, n, i=i: f"={p}{{r}}*(1+{X('g_' + i.key if many else 'g_rev', c)})",
               note=(i.note + " " + rev_note).strip() if many else "")
        if many:
            sh.add("g_" + i.key, f"{i.name}: growth", indent=2, fmt=PCT, blue_hist=False,
                   hist=lambda c, p, i=i: f"=IFERROR({X(i.key, c)}/{X(i.key, p)}-1,0)" if p else None,
                   ltm=lambda i=i: f"=IFERROR({X(i.key, LTM)}/{X(i.key, f.cols[-1])}-1,0)",
                   proj=lambda c, p, n, i=i: "=" + (_line_growth(f, i, c, X) if f.b.rev_build is not None else X("g_rev", c)))
    if many:
        sh.add("rev", "Total revenue", hist=lambda c, p: _sum([X(i.key, c) for i in revs]),
               proj=lambda c, p, n: _sum([X(i.key, c) for i in revs]),
               ltm=lambda: _sum([X(i.key, LTM) for i in revs]), bold=True, blue_hist=False)
    else:
        sh.rows["rev"] = sh[revs[0].key]

    hidden = _hidden_da(f)
    face_da = _own_da(f)
    if hidden:
        hidden[0].note = (hidden[0].note + " Depreciation inside this line: the 10-K has no separate line for it, so the "
                          "cost rises or falls with the depreciation schedule. That way Adj. EBITDA does not depend on "
                          "how much depreciation is projected.").strip()

    def _da_inside(c):                                   # total D&A less the part shown on its own lines
        return f"{X('da_total', c)}" + (f"*(1-{'-'.join(X('w_' + d.key, c) for d in face_da)})" if face_da else "")

    def cost_row(i):
        if hidden and i is hidden[0]:
            return lambda c, p, n: (f"=-{X('s_' + i.key, c)}*{X('rev', c)}"
                                    f"-({_da_inside(c)}-{X('da_in', c)}*{X('rev', c)})")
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
               ltm=lambda: _sum([X(x, LTM) for x in gp_parts]), bold=True, blue_hist=False,
               note="Worked out here: revenue less the cost of what it sells. The 10-K gives those costs and no gross profit line" + (
                    ", and shows depreciation apart, so this is before it." if any(i.kind == "da" for i in f.is_items) else ".")
               if f.gp_ours else "")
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
            proj = (lambda c, p, n, i=i: f"=-{X('fi_' + i.key, c)}*AVERAGE(" + ",".join(
                X(k_, c) + "," + X(k_, p) for k_ in f.fleet_debt) + ")" +
                (f"*{len(f.fleet_debt)}" if len(f.fleet_debt) > 1 else ""))
        elif i.way == "debt_schedule":
            proj = (lambda c, p, n, i=i: f"=IFERROR(-{X('int_total', c)},0)" +
                    (f"*{round(i.weight, 6)}" if abs(i.weight - 1) > 1e-9 else ""))
        elif i.way == "cash_interest":
            proj = (lambda c, p, n: f"=IFERROR({X('int_cash', c)},0)")
        elif i.way == "history_avg" and (getattr(i, "answered", False) or getattr(i, "steady", False)):   # one amount
            proj = (lambda c, p, n, i=i: round(_at(i, n), 1))
        elif i.way == "history_avg":
            proj = (lambda c, p, n, i=i: f"=AVERAGE({f.cols[0]}{{r}}:{f.cols[-1]}{{r}})" if n == 0 else f"={p}{{r}}")
        elif i.way == "grow_rate":                                          # Projection building: your growth
            proj = (lambda c, p, n, i=i: f"={p}{{r}}*(1+{round(_at(i, n), 5)})")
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
               proj=lambda c, p, n: f"=-{X('g_tax', c)}*MAX({X('pretax', c)},0)", note=tax.note)   # a loss gets no refund
        sh.rows["tax"] = sh[tax.key]
    else:
        sh.add("tax", "Taxes", hist={}, proj=lambda c, p, n: f"=-{X('g_tax', c)}*MAX({X('pretax', c)},0)")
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
    own = corporate(f)
    if own:                                          # the vehicles pay for themselves: EBITDA is after their costs
        costs = f.fleet_da + f.fleet_int
        sh.add("ebitda_all", "Total EBITDA before vehicle costs", blue_hist=False,
               hist=lambda c, p: f"={X('ebit', c)}+{X('da', c)}", proj=lambda c, p, n: f"={X('ebit', c)}+{X('da', c)}",
               ltm=lambda: f"={X('ebit', LTM)}+{X('da', LTM)}",
               note="New row: operating profit plus all depreciation. It goes with total debt, vehicle debt included.")
        sh.add("ebitda_fleet", "Less: vehicle depreciation and vehicle interest", blue_hist=False,
               hist=lambda c, p: _sum([X(x, c) for x in costs]), proj=lambda c, p, n: _sum([X(x, c) for x in costs]),
               ltm=lambda: _sum([X(x, LTM) for x in costs]),
               note="New row: the vehicles are bought with their own debt, so their depreciation and interest are "
                    "running costs of the business, as the company and its lenders count them.")
    ep = ("ebitda_all", "ebitda_fleet") if own else ("ebit", "da")
    sh.add("ebitda", "EBITDA", hist=lambda c, p: f"={X(ep[0], c)}+{X(ep[1], c)}",
           proj=lambda c, p, n: f"={X(ep[0], c)}+{X(ep[1], c)}", ltm=f"={LTM}{{r}}", bold=True, blue_hist=False,
           note=("Changed from the template: after vehicle depreciation and vehicle interest, to compare with the "
                 "company's own debt (vehicle debt left out). Total EBITDA is two rows up." if own else ""))
    sh.specs[-1]["ltm"] = lambda: f"={X(ep[0], LTM)}+{X(ep[1], LTM)}"
    with_sbc = _counts_sbc(b)
    on_tab = dict(zip(f.cols[-2:], "DE"))
    if f.ltm_ok:
        on_tab[LTM] = "F"
    specials = [i.key for i in f.is_items if i.kind == "special"]

    kept = _inside_share(f)

    def added(c):
        more = (f.inside.get(c) or 0.0) + (f.hedges.get(c) or 0.0)
        if c in on_tab:                              # the Adjusted EBITDA tab's list: the two always give the same total
            return f"='Adjusted EBITDA'!{on_tab[c]}18-{X('ebitda', c)}"
        return _sum([f"-{X(x, c)}" for x in specials] + ([X("sbc", c)] if with_sbc else [])) + (f"+{round(more, 3)}" if more else "")
    sh.add("addbacks", "EBITDA addbacks", hist=lambda c, p: added(c),
           proj=lambda c, p, n: _sum([f"-{X(x, c)}" for x in specials] + ([X("sbc", c)] if with_sbc else [])) + (
               f"+{X('s_inside', c)}*{X('rev', c)}" if kept else ""),
           ltm=lambda: added(LTM), blue_hist=False,
           note=(f"The last two years and the LTM: the Adjusted EBITDA tab's total less EBITDA. Earlier years: " +
                 ("stock-based compensation and " if with_sbc else "") + "the one-offs in the 10-K. Projected: only what comes back "
                 "every year" + (", stock-based compensation included. " if with_sbc else " (the company's own Adjusted EBITDA leaves stock-based "
                 "compensation in, so it is not added back). ") + "One-offs are not carried on: that would make leverage look lower.") +
           (" Also restructuring that the company reports inside another cost line." if f.inside else "") +
           (" Also paper losses on hedges (less gains), which the 10-K keeps inside its costs: no cash has moved for them "
            "yet. The projected costs leave them out, so nothing is added back for them there." if f.hedges else ""))
    sh.add("adj", "Adj. EBITDA", hist=lambda c, p: f"=SUM({c}{sh['ebitda']}:{c}{sh['addbacks']})",
           proj=lambda c, p, n: f"=SUM({c}{sh['ebitda']}:{c}{sh['addbacks']})",
           ltm=lambda: f"=SUM({LTM}{sh['ebitda']}:{LTM}{sh['addbacks']})", bold=True, blue_hist=False)
    if own:
        def lev(c):
            owed = "+".join(X(i.key, c) for i in f.bs_items if i.tag in ("debt", "fdebt"))
            return f"=IFERROR(({owed}+{X('rv', c)})/({X('adj', c)}-{X('ebitda_fleet', c)}),0)"
        sh.add("lev_all", "All debt, vehicle debt included, / Adj. EBITDA before vehicle costs", fmt='0.00"x"',
               hist=lambda c, p: lev(c) if c in f.bs_cols else None, proj=lambda c, p, n: lev(c),
               ltm=lambda: lev(LTM), blue_hist=False, italic=True,
               note="New row: leverage on the Output tab leaves vehicle debt out. This is what it is with it.")
    sh.skip()
    # ---------------------------------------------------------------- growth rates and margins
    sh.add(None, "Growth rates & margins", label_only=True)
    sh.underline.add(sh.r - 1)                       # the template underlines this heading
    sens_col = PROJ[0]
    sh.add("g_rev", "Revenue growth", indent=1, fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"={X('rev', c)}/{X('rev', p)}-1" if p else None,
           ltm=lambda: f"={X('rev', LTM)}/{X('rev', f.cols[-1])}-1",      # as on the Output tab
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
               proj=lambda c, p, n, i=i: round(_at(i, n), 5),
               note="New row: the book value of the equipment sold as a share of the money the sales bring in. "
                    "The rest is the gain on the sales.")
    for i in [i for i in f.is_items if i.kind == "special" and i.way == "pct_revenue"]:
        sh.add("s_" + i.key, f"{i.name} % of revenue", indent=1, fmt=PCT, blue_hist=False,
               hist=lambda c, p, i=i: f"=-{X(i.key, c)}/{X('rev', c)}", proj=lambda c, p, n, i=i: round(_at(i, n), 5))
    if _inside_share(f):
        sh.add("s_inside", "Restructuring inside other costs, % of revenue", indent=1, fmt=PCT, blue_hist=False,
               hist=lambda c, p: f"={round(f.inside.get(c, 0.0), 3)}/{X('rev', c)}",
               proj=lambda c, p, n: round(_inside_share(f), 5),
               note="New row: it came up in each of the last three years, so the projected costs above still hold it and "
                    "EBITDA addbacks adds the same amount back. Cash flow still pays for it. Set it to zero if the "
                    "program is over, and lower the cost ratios with it.")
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
    if hidden:
        sh.add("da_in", "Usual D&A inside running costs, % of revenue", indent=1, fmt=PCT, blue_hist=False,
               hist=lambda c, p: f"=IFERROR(({'+'.join([X('da', c)] + [X(d.key, c) for d in face_da])})/{X('rev', c)},0)",
               proj=lambda c, p, n: round(hidden[1][n], 5),
               note=f"New row: the depreciation already counted in the share of revenue used for {hidden[0].name}. Only "
                    "the difference from it changes that cost line.")
    sh.add("g_tax", "Tax rate", indent=1, fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR(-{X('tax', c)}/{X('pretax', c)},0)", proj=lambda c, p, n: f"={X('a_tax', c)}")
    sh.add("cash_tax", "Cash tax amount", indent=1, blue_hist=False,
           hist=lambda c, p: f"={X('tax', c)}" + "".join(       # the cash flow is blank in actual years
               f"{'-' if i.kind in ('ca', 'nca') else '+'}({X(i.key, c)}-{X(i.key, p)})"
               for i in f.bs_items if i.tag == "dt" and p and c in i.hist and p in i.hist),
           proj=lambda c, p, n: f"={X('tax', c)}+{X('cf_dt', c)}" if sh.has("cf_dt") else f"={X('tax', c)}",
           ltm=lambda: f"={X('tax', LTM)}" + ("".join(
               f"{'-' if i.kind in ('ca', 'nca') else '+'}({X(i.key, LTM)}-{X(i.key, AGO)})" for i in f.bs_items if i.tag == "dt")
               if ago else ""))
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
    # working-capital days on the year-end balance: held on the average of two year ends (as in the template), the balance jumps up one
    # year and down the next
    ar = [i for i in BS if i.way == "days_sales"]
    inv = [i for i in BS if i.way == "days_inventory"]
    ap = [i for i in BS if i.way == "days_payable"]
    cost_keys = [i.key for i in _sales_costs(f)]
    cost_keys = [x for x in cost_keys if next(i for i in f.is_items if i.key == x).role != "d_and_a"]
    M["cost_keys"] = cost_keys

    def base(c, i=None):
        keys = [x.key for x in _pay_lines(f, i)] if i is not None and i.way == "days_payable" and _with_accrued(i) else cost_keys
        return "(" + "+".join(f"-{X(x, c)}" for x in keys) + ")" if keys else "1"

    for i, label, den in [(x, "Trade A/R Days Sales Outstanding", "rev") for x in ar] + \
                         [(x, "Days Inventory Outstanding", "cost") for x in inv] + \
                         [(x, "Days Payable Outstanding", "cost") for x in ap]:
        lab = label
        if (den == "rev" and len(ar) > 1) or (den == "cost" and (len(inv) > 1 or len(ap) > 1)):
            lab = f"{label} ({i.name})"
        note = "The year-end balance ÷ " + ("revenue" if den == "rev" else "cost of sales") + " × 365. Type your own days in the blue cells."
        if _no_sales_cost(f) and den == "cost":
            note = ("The year-end balance ÷ operating costs × 365: the 10-K shows no cost of sales, so the days use every running "
                    "cost. Type your own days in the blue cells.")
        if i.way == "days_payable" and _with_accrued(i):
            note = ("The year-end balance ÷ every running cost × 365: this line also has accrued payroll and overhead, so cost of sales alone "
                    "would overstate the days. Type your own days in the blue cells.")
        over = (lambda c, den=den, i=i: X('rev', c) if den == "rev" else base(c, i))
        # N(): a line with no balance (a special dividend, paid since) is 0 days, not an error
        sh.add("d_" + i.key, lab, italic=True, fmt=DAYS, blue_hist=False, note=note,
               hist=lambda c, p, i=i, over=over: f"=365*N({X(i.key, c)})/{over(c)}" if c in f.bs_cols | {LTM} else None,
               proj=lambda c, p, n, i=i: round(_at(i, n), 2))
    if ar or ap or inv:
        parts = [("+", "d_" + x.key) for x in ar[:1] + inv[:1]] + [("-", "d_" + x.key) for x in ap[:1]]
        sh.add("ccc", "Cash Conversion Cycle", italic=True, fmt=DAYS, blue_hist=False,
               note="Days customers take to pay + days of inventory - days the company takes to pay. Below zero: it is paid before it pays, "
                    "common for companies with little inventory or paid in advance.",
               hist=lambda c, p: ("=" + "".join(f"{s}{X(k_, c)}" for s, k_ in parts).lstrip("+")) if c in f.bs_cols | {LTM} else None,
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
                       proj=lambda c, p, n, i=i: round(_at(i, n), 5))
                continue
            lab = f"{i.name}: growth" if i.way == "grow_rate" else f"{i.name} % of revenue"
            sh.add("v_" + i.key, lab, indent=1, fmt=PCT, blue_hist=False,
                   hist=(lambda c, p, i=i: f"=IFERROR({X(i.key, c)}/{X(i.key, p)}-1,0)" if p else None)
                   if i.way == "grow_rate" else (lambda c, p, i=i: f"=IFERROR({X(i.key, c)}/{X('rev', c)},0)"),
                   proj=lambda c, p, n, i=i: round(_at(i, n), 5))
        for i in [i for i in f.is_items if i.way == "fleet_interest"]:
            fd = f.fleet_debt
            sh.add("fi_" + i.key, f"{i.name}: interest rate on the vehicle debt", indent=1, fmt="0.00%",
                   blue_hist=False,
                   hist=lambda c, p, i=i, fd=fd: ("=IFERROR(-" + X(i.key, c) + "/AVERAGE(" + ",".join(
                       X(k_, c) + "," + X(k_, p) for k_ in fd) + ")" + (f"/{len(fd)}" if len(fd) > 1 else "") +
                       ",0)") if p else None,
                   proj=lambda c, p, n, i=i: round(_at(i, n), 5))
    sh.skip()
    # ---------------------------------------------------------------- cash flow statement
    sh.title("CASH FLOW STATEMENT", note=(
        "Worked out from the income statement and the balance sheet: every balance sheet line has its row here (the "
        "change in it), so a line added to the balance sheet adds a row to the cash flow and the balance sheet "
        "balances every projected year. The template has fixed groups (working capital assets, liabilities, other). "
        "The actual years show the 10-K's own section totals (they include restricted cash); n.a. is a line the filings "
        "don't give for that period."))
    sh.years()
    sh.skip()
    _cash_flow(f, sh, X, M)
    sh.skip()
    _schedules(f, sh, X, M)
    return M


def _stock_pay_line(f: Fitted) -> Optional[tuple]:
    """(the cost line that holds the stock pay the Cost build leaves out, its share of last year's revenue), when EBITDA adds stock pay
    back: the line then costs exactly what is added back, or Adj. EBITDA would grow by the difference (Clean Harbors' stock pay went from
    $33mm to $46mm in nine months)."""
    last, sbc, rev = f.cols[-1], f.b.hist.get("sbc", {}), _rev(f)
    if not _counts_sbc(f.b) or not sbc.get(last) or not rev.get(last):
        return None
    share = sbc[last] / rev[last]
    held = [(f.cost_map[i.key][1], i) for i in f.is_items if i.key in f.cost_map and i.kind in ("cogs", "cost") and i.way == "pct_revenue"]
    most = max(held, key=lambda x: x[0], default=None)
    return (most[1], share) if most and most[0] >= 0.95 * share else None


def _build_below(f: Fitted, i: Item, sh: Sheet, X) -> Callable:
    items, share = f.cost_map[i.key]
    return lambda c, p, n: "=" + _build_sum(f, items, c, sh) + (f"-{share!r}*{X('rev', c)}" if share else "")


def _build_sum(f: Fitted, items: list, c: str, sh: Sheet) -> str:
    """The Cost build's items (the Segment analysis tab, where costs are negative), in $000s, for a projected column."""
    at = f._builds_at
    y = f.b.last_year + 1 + PROJ.index(c)
    col = at["col"].get(y)
    k = MB._units(f.a.units)
    cells = [f"'Segment analysis'!{col}{r}" + (f"*{w!r}" if w != 1 else "") for it, w in items for r in at["items"].get(it, [])]
    return f"({'+'.join(cells)})*{k!r}" if cells and col else "0"


def _floored(f: Fitted) -> Optional[Item]:
    """The paid-in capital line that buybacks come off. Once it is used up the rest comes off retained earnings, as companies
    book it (Clean Harbors' went from -$10mm to -$1.2bn)."""
    xs = [x for x in f.bs_items if x.way == "equity_roll"]
    re_ = [x for x in f.bs_items if x.tag == "re" and x.way == "re_roll"]
    own = f.bb_in_re or any(x.way == "buybacks" for x in f.bs_items)
    return xs[0] if len(xs) == 1 and re_ and not own else None


PAID_IN = re.compile(r"paid[- ]?in|capital in excess|capital surplus|common (stock|shares)|class [a-c]\b|ordinary shares", re.I)
APART = re.compile(r"comprehensive|treasury|noncontrolling|non-controlling|minority|preferred", re.I)


def _floor(f: Fitted, i: Item, c: str, p: str, X) -> str:
    """How low buybacks can take this line: until its paid-in capital is used up. What else is in it (Clean Harbors' currency losses in
    other comprehensive income, the other cash that comes off it each year) is no paid-in capital, so the line can be below zero while there
    is still some to use."""
    last, yr = f.cols[-1], _yr(f)
    paid = sum(m.values.get(yr[last]) or 0.0 for m, _ in i.group.members if PAID_IN.search(m.item) and not APART.search(m.item)) if i.group else 0.0
    other = i.hist.get(last, 0.0) - paid
    if paid <= 0 or abs(other) <= 0.5 and _other_to(f) is not i:
        return f"MIN({X(i.key, p)},0)"
    since = "" if c == PROJ[0] else "".join(f"+SUM({X(k, '$' + PROJ[0] + '$')}:{X(k, p)})" for k in ("cf_oth", "cf_ofin", "cf_oinv"))
    return f"({round(other, 0):.0f}{since})"


def _other_to(f: Fitted) -> Optional[Item]:
    """The equity line that takes the other operating and financing cash, which is not in net income: never retained earnings when
    the company has another line for it."""
    return next((x for x in f.bs_items if x.way == "equity_roll"), None)


def _past_floor(f: Fitted, c: str, p: str, X) -> str:
    i = _floored(f)
    return "0" if i is None else f"MIN(0,{X(i.key, p)}+{X('sbc', c)}-{X('bb_total', c)}" + (
        f"-{X('sh_tax', c)}" if f.share_tax_x else "") + f"-{_floor(f, i, c, p, X)})"


GOES_OUT = ("What the lines above it leave over. When it took cash in each of the last three years, the middle year's share of revenue goes on; "
            "cash that came in is not counted on, so otherwise it is zero.")


def _goes_out(f: Fitted, sh: Sheet, X, c: str) -> str:
    """Other cash that went out in each of the last three years is carried on at the middle year's share of revenue (at most 1%);
    cash that came in is not counted on. It comes off the other equity line (_other_to), so the balance sheet still balances."""
    if not any(i.way == "re_roll" for i in f.bs_items):
        return "=0"
    a = f.cols[-3:]
    mid = ",".join(f"${x}{{r}}/${x}{sh['rev']}" for x in a)
    return f"=IF(MAX(${a[0]}{{r}}:${a[-1]}{{r}})<0,MAX(-0.01,IFERROR(MEDIAN({mid}),0))*{X('rev', c)},0)"


def _bs_formula(f: Fitted, sh: Sheet, i: Item, c: str, p: str, n: int, X) -> object:
    way = i.way
    if way == "cash_flow":
        return f"={p}{{r}}+{X('cf_net', c)}"
    if way == "days_sales":
        return f"={X('d_' + i.key, c)}*{X('rev', c)}/365"
    if way in ("days_inventory", "days_payable"):
        keys = _pay_lines(f, i) if way == "days_payable" and _with_accrued(i) else [x for x in _sales_costs(f) if x.role != "d_and_a"] or \
               [x for x in f.is_items if x.kind == "cogs" and x.role != "d_and_a"]
        if not keys:
            return 0.0
        base = "+".join(f"-{X(x.key, c)}" for x in keys)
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
        moved = f"{p}{{r}}+{X('sbc', c)}" + ("" if sep_treasury or f.bb_in_re else f"-{X('bb_total', c)}") + (
            f"-{X('sh_tax', c)}" if f.share_tax_x else "")
        other = f"+{X('cf_oth', c)}+{X('cf_ofin', c)}+{X('cf_oinv', c)}" if _other_to(f) is i else ""
        return (f"=MAX({moved},{_floor(f, i, c, p, X)})" if _floored(f) is i else f"={moved}") + other
    if way == "buybacks":
        return f"={p}{{r}}-{X('bb_total', c)}"
    if way == "zero":
        return 0.0
    return f"={p}{{r}}"


STOCK_PAY = re.compile(r"(stock|share|equity|unit)[- ]?(and [a-z]+ )?based|stock comp|equity (award|comp)|(stock|share|equity|incentive) (award|plan|option)", re.I)


def _counts_sbc(b) -> bool:
    """Stock-based compensation is an add-back: always in the app's own list, and in the company's only when it is on it."""
    from . import ebitda_adjust
    adj = getattr(b, "adjust", None)
    if adj is None or len(b.years) < 2 or not any(ebitda_adjust.year_keys(adj, b.years[-2:])):
        return True
    return any(STOCK_PAY.search(x.name) for x in adj.of("adjustment"))


SOON = {                                              # how soon each current line turns into cash, or has to be paid
    True: [r"cash|short[- ]term invest|marketable|securities", r"receivable", r"unbilled|contract asset", r"inventor", r"tax",
           r"prepaid|advances"],
    False: [r"payable(?!.*(tax|dividend|interest))", r"accrued|payroll|compensation|interest", r"tax|dividend",
            r"deferred|unearned|contract liabilit|advance|ticket|deposit|customer", r"lease"]}


def _liquid(i: Item) -> tuple:
    """The order in the cash flow: current assets from the most liquid to the least, current liabilities the same way, then the
    long-term lines."""
    asset = i.kind in ("ca", "nca")
    if not (i.kind in ("ca", "cl") or i.tag == "wc"):
        return (2 if asset else 3, 0)
    rank = ({"receivables": 1, "inventory": 3} if asset else {"payables": 0}).get(i.role)
    if rank is None:
        rank = next((n for n, x in enumerate(SOON[asset]) if re.search(x, i.name, re.I)), 9)
    return (0 if asset else 1, rank)


def _cash_flow(f: Fitted, sh: Sheet, X, M: dict) -> None:
    b = f.b
    ago = _year_ago(f)
    BS = f.bs_items

    def delta(i, c, p, sign):
        return f"{'' if sign > 0 else '-'}({X(i.key, c)}-{X(i.key, p)})"

    # The actual years: the lines the statements give, each section's 10-K total, and what is left on one line
    NA = "n.a."

    def total(key, c):                               # the 10-K's own total for a section
        return (b.hist.get(key, {}).get(c) if b.hist.get(key, {}).get(c) is not None else
                f.got.cf_ltm.get(key) if c == LTM else f.got.cf.get(key, {}).get(_yr(f).get(c)))

    def was(fn):                                     # a change on the balance sheet: needs two year ends
        return lambda c, p: fn(c, p) if p and {c, p} <= f.bs_cols | {LTM, AGO} else NA

    def rest(key, first, last_):                     # the 10-K's total less the lines above
        def at(c, p=None):
            t = total(key, c)
            return NA if t is None else f"={round(t, 3)}-SUM({c}{sh[first]}:{c}{sh[last_]})"
        return at

    def section(key, first, last_):
        def at(c, p=None):
            return NA if total(key, c) is None else f"=SUM({c}{sh[first]}:{c}{sh[last_]})"
        return at

    op = []
    for key, label, src in (("cf_ni", "Net income", "ni"), ("cf_da", "Depreciation and amortization", "da")):
        sh.add(key, label, hist=lambda c, p, src=src: f"={X(src, c)}", ltm=lambda src=src: f"={X(src, LTM)}",
               proj=lambda c, p, n, src=src: f"={X(src, c)}", blue_hist=False)
    sbc = b.hist.get("sbc", {})
    sh.add("sbc", "Stock based compensation", hist=sbc, ltm=sbc.get(LTM),
           proj=lambda c, p, n: (f"={LTM}{{r}}/{X('rev', LTM)}*{X('rev', c)}" if n == 0 and sbc.get(LTM) and f.ltm_ok
                                 else f"={p}{{r}}*(1+{X('g_rev', c)})"))
    op += ["cf_ni", "cf_da", "sbc"]
    if f.disposal:
        rv, cs = f.disposal
        sh.add("cf_gain", f"Gain on {rv.name.lower()}", blue_hist=False,
               hist=lambda c, p: f"=-({X(rv.key, c)}+{X(cs.key, c)})", ltm=lambda: f"=-({X(rv.key, LTM)}+{X(cs.key, LTM)})",
               proj=lambda c, p, n: f"=-({X(rv.key, c)}+{X(cs.key, c)})",
               note="New row: the company sells used equipment from its fleet. Net income includes the gain on those "
                    "sales, but the cash from them is investing cash (the next section), as in the 10-K's cash flow "
                    "statement, so the gain comes off here.")
        op.append("cf_gain")
    dts = [i for i in BS if i.tag == "dt"]
    if dts:
        def dt(c, p):
            return "=" + "+".join(delta(i, c, p, -1 if i.kind in ("ca", "nca") else 1) for i in dts)
        sh.add("cf_dt", "Deferred taxes", hist=was(dt),
               proj=lambda c, p, n: dt(c, p), blue_hist=False)
        op.append("cf_dt")
    for_sale = [x for x in BS if x.tag == "other" and x.way == "zero" and FOR_SALE.search(x.name)]
    moves = [x for tag in ("wc", "other") for x in BS if x.tag == tag and x not in for_sale]
    if moves:
        sh.add(None, "Changes in operating assets and liabilities:", label_only=True, indent=1)
    if moves:
        moves.sort(key=lambda x: _liquid(x))
        now = [x for x in moves if _liquid(x)[0] == 0 and any(x.hist.values())]
        line = now[-1] if now and any(_liquid(x)[0] == 1 for x in moves) else None      # a thin line: current assets | current liabilities
        for i in moves:
            asset = i.kind in ("ca", "nca")
            sh.add("cf_" + i.key, i.name, blue_hist=False, indent=2, bottom=i is line and "label",
                   hist=was(lambda c, p, i=i, asset=asset: "=" + delta(i, c, p, -1 if asset else 1)),
                   proj=lambda c, p, n, i=i, asset=asset: "=" + delta(i, c, p, -1 if asset else 1))
            op.append("cf_" + i.key)
    if f.win_share:
        sh.add("cf_win", "Costs of winning customers (kept as an asset)", blue_hist=False, hist=lambda c, p: NA, ltm=NA,
               proj=lambda c, p, n: f"=-{X('in_win', c)}",
               note="New row: commissions and equipment for new customer contracts. The company keeps them as an asset and "
                    "charges them over the contracts' lives (part of D&A), but pays for them now, as operating cash.")
        op.append("cf_win")
    to_ = op[-1]
    sh.add("cf_oth", "Other operating items", blue_hist=False, hist=rest("cfo", op[0], to_),
           ltm=lambda: rest("cfo", op[0], to_)(LTM), proj=lambda c, p, n: _goes_out(f, sh, X, c),
           note="New row: the 10-K's cash from operating activities less the lines above, so the total is the 10-K's. It holds "
                "non-cash charges and businesses bought (their balances came without operating cash). Projected: when it took cash in each of the last three years, the "
                "middle year's share of revenue; otherwise zero.")
    op.append("cf_oth")
    sh.add("cfo", "Cash from operating activities", bold=True, blue_hist=False, hist=section("cfo", op[0], op[-1]),
           proj=lambda c, p, n: f"=SUM({c}{sh[op[0]]}:{c}{sh[op[-1]]})",
           ltm=lambda: section("cfo", op[0], op[-1])(LTM))
    sh.skip()
    capex = b.hist.get("capex", {})
    inv = ["cf_capex"]
    sh.add("cf_capex", "Capital expenditures", hist=lambda c, p: f"=-{X('capex', c)}", blue_hist=False,
           proj=lambda c, p, n: f"=-{X('capex', c)}", ltm=-capex[LTM] if capex.get(LTM) else NA)
    if f.disposal:
        rv = f.disposal[0]
        sh.add("cf_sold", f"Proceeds from {rv.name.lower()}", blue_hist=False,
               hist=lambda c, p: f"={X(rv.key, c)}", ltm=lambda: f"={X(rv.key, LTM)}",
               proj=lambda c, p, n: f"={X(rv.key, c)}",
               note="New row: the money from selling used equipment, the revenue line of the same name (the 10-K "
                    "shows it as investing cash).")
        inv.append("cf_sold")
    gwi = [i for i in BS if i.tag == "gwi"]
    if gwi:
        def acq(c, p):
            return "=-(" + "+".join(f"{X(i.key, c)}-{X(i.key, p)}" for i in gwi) + f"+{X('amort', c)})"
        paid = _bought(f)
        sh.add("cf_acq", "Acquisitions and intangible assets", blue_hist=False, ltm=-paid[LTM] if LTM in paid else NA,
               hist=lambda c, p: -paid[c] if c in paid else NA, proj=lambda c, p, n: f"=-({X('gw_add', c)}+{X('in_add', c)})",
               note="New row: cash spent on acquisitions, as the 10-K's cash flow statement gives it. The projected years are the "
                    "additions in the goodwill and intangibles schedule.")
        inv.append("cf_acq")
    for k, i in enumerate(for_sale):
        asset = i.kind in ("ca", "nca")
        sh.add("cf_" + i.key, i.name, blue_hist=False, hist=lambda c, p: NA, ltm=NA,
               proj=lambda c, p, n, i=i, asset=asset: "=" + delta(i, c, p, -1 if asset else 1),
               note="New row: businesses for sale at the last balance sheet, taken as sold at that value in the first "
                    "projected year. It is investing cash, so free cash flow leaves it out." if k == 0 else "")
        inv.append("cf_" + i.key)
    to_i = inv[-1]
    oinv, oinv_why = _other_investing(f)
    sh.add("cf_oinv", "Other investing items" + ("" if gwi and _bought(f) else " (with acquisitions)"), blue_hist=False,
           hist=rest("cfi", inv[0], to_i), ltm=lambda: rest("cfi", inv[0], to_i)(LTM), proj=lambda c, p, n: f"={oinv}*{X('rev', c)}" if oinv else "=0",
           note=("New row: the 10-K's cash from investing activities less the lines above. " + oinv_why).strip())
    inv.append("cf_oinv")
    sh.add("cfi", "Cash from investing activities", bold=True, blue_hist=False,
           hist=section("cfi", inv[0], inv[-1]), ltm=lambda: section("cfi", inv[0], inv[-1])(LTM),
           proj=lambda c, p, n: f"=SUM({c}{sh[inv[0]]}:{c}{sh[inv[-1]]})")
    sh.skip()
    fin = []
    cars = [i for i in BS if i.tag == "fdebt"] if corporate(f) else []
    if cars:
        sh.add("cf_fdebt", "Vehicle debt", blue_hist=False,
               hist=was(lambda c, p: "=" + "+".join(delta(i, c, p, 1) for i in cars)),
               proj=lambda c, p, n: "=" + "+".join(delta(i, c, p, 1) for i in cars),
               note="New row: the vehicles' own borrowing, which follows the fleet. The Output tab's free cash flow is "
                    "after it, because it pays for most of the vehicles bought.")
        fin.append("cf_fdebt")
    debts = [i for i in BS if i.tag in ("debt", "fdebt") and i not in cars]
    if debts:
        net = [f.got.cf_ltm[k] for k in ("debt_in", "debt_out") if k in f.got.cf_ltm] if f.ltm_ok else []
        net = net if len(net) == 2 else []             # borrowing without the repayments (or the other way) says nothing
        sh.add("cf_debt", "Long term debt", blue_hist=False,
               ltm=(lambda borrowed=sum(net): f"={round(borrowed, 3)}" + (f"-({X('rv', LTM)}-{X('rv', AGO)})" if ago else "")) if net else None,
               note="The last twelve months are the filings' own borrowing less repayments" + (
                   " (the revolver's is below)." if ago else ", revolver included.") if net else "",
               hist=was(lambda c, p: "=" + "+".join(delta(i, c, p, 1) for i in debts)),
               proj=lambda c, p, n: "=" + "+".join(delta(i, c, p, 1) for i in debts))
        fin.append("cf_debt")
    sh.add("cf_rev", "Revolver", blue_hist=False, hist=was(lambda c, p: f"={X('rv', c)}-{X('rv', p)}"),
           proj=lambda c, p, n: f"={X('rv', c)}-{X('rv', p)}")
    fin.append("cf_rev")
    bb, dv = b.hist.get("buybacks", {}), b.hist.get("dividends", {})

    def paid_ltm(d):                                 # paid last year and not found in the 10-Q: unknown, not zero
        return d[LTM] if d.get(LTM) is not None else NA if d.get(f.cols[-1]) else 0.0
    sh.add("cf_bb", "Share repurchases", hist={c: bb.get(c) or 0.0 for c in f.cols},
           proj=lambda c, p, n: f"=-{X('bb_total', c)}", ltm=paid_ltm(bb))
    sh.add("cf_div", "Common dividends", hist={c: dv.get(c) or 0.0 for c in f.cols},
           proj=lambda c, p, n: f"={X('re_div', c)}", ltm=paid_ltm(dv))
    fin += ["cf_bb", "cf_div"]
    if f.share_tax_x:
        sh.add("cf_stax", "Tax paid on employees' shares", hist={c: -f.share_tax.get(c, 0.0) for c in f.cols},
               proj=lambda c, p, n: f"=-{X('sh_tax', c)}", ltm=-f.share_tax.get(LTM, 0.0),
               note="New row: when employees' shares vest, the company keeps some back and pays their tax in cash. The 10-K "
                    "shows it with share repurchases.")
        fin.append("cf_stax")
    eqs = [i for i in BS if i.tag in ("equity", "re")]

    def other_eq(c, p):
        moves = "+".join(f"{X(i.key, c)}-{X(i.key, p)}" for i in eqs) or "0"
        return f"=ROUND(({moves})-{X('ni', c)}-{X('sbc', c)}-{X('cf_bb', c)}-{X('cf_div', c)}" + (
            f"-{X('cf_stax', c)}" if f.share_tax_x else "") + f"-{X('cf_oth', c)}-{X('cf_ofin', c)}-{X('cf_oinv', c)},3)"
    sh.add("cf_eq", "Other equity changes", blue_hist=False, hist=lambda c, p: NA, ltm=NA,
           proj=lambda c, p, n: other_eq(c, p),
           note="New row: equity changes that are not net income, stock-based compensation, buybacks or dividends "
                "(currency moves in other comprehensive income, for example). Zero in projections.")
    fin.append("cf_eq")
    to_f = fin[-1]
    sh.add("cf_ofin", "Other financing items", blue_hist=False,
           hist=rest("cff", fin[0], to_f), ltm=lambda: rest("cff", fin[0], to_f)(LTM), proj=lambda c, p, n: _goes_out(f, sh, X, c),
           note="New row: the 10-K's cash from financing activities less the lines above (fees, shares sold, other owners). "
                "Projected: when it took cash in each of the last three years, the middle year's share of revenue; otherwise zero.")
    fin.append("cf_ofin")
    sh.add("cff", "Cash from financing activities", bold=True, blue_hist=False,
           hist=section("cff", fin[0], fin[-1]), ltm=lambda: section("cff", fin[0], fin[-1])(LTM),
           proj=lambda c, p, n: f"=SUM({c}{sh[fin[0]]}:{c}{sh[fin[-1]]})")
    sh.skip()
    def net(c, p=None):
        return NA if any(total(k, c) is None for k in ("cfo", "cfi", "cff")) else \
            f"={X('cfo', c)}+{X('cfi', c)}+{X('cff', c)}"
    sh.add("cf_net", "Net change in cash during period", bold=True, blue_hist=False, hist=net, ltm=lambda: net(LTM),
           proj=lambda c, p, n: f"={X('cfo', c)}+{X('cfi', c)}+{X('cff', c)}")
    M["wc_rows"] = ["cf_" + i.key for i in moves]      # the whole section, long-term lines too, so the Output tab's Other stays small
    M["moves"] = [i.key for i in moves]
    M["ago"] = bool(ago)
    M["fin_ex_rev"] = [x for x in fin if x != "cf_rev"]


def _capex_near_ltm(f: Fitted) -> dict:
    """{projected year (0-4): its capex as a multiple of the usual share of revenue}, from the last twelve months' share when two or three
    quarters are out; {} for a fleet, an answer of yours, or spending that has slowed for good."""
    b, A, rv, capex = f.b, f.b.assumptions, _rev(f), f.b.hist.get("capex", {})
    n = MB.quarters_out(b)
    if n < 2 or not f.ltm_ok or f.net_capex or getattr(A["capex"], "answered", False) or MB.capex_slowed(b) or \
            getattr(A["dep_capex"], "answered", False) or not capex.get(LTM) or not b.hist["revenue"].get(LTM):
        return {}
    usual = _median([capex.get(c, 0.0) / rv[c] for c in f.cols[-3:] if rv.get(c) and capex.get(c)])
    now = capex[LTM] / b.hist["revenue"][LTM]
    if not usual or now <= 0 or abs(now / usual - 1) < 0.02:
        return {}
    return {k: v / usual for k, v in enumerate(MB.toward(now, usual, n))}


def _bought(f: Fitted) -> dict:
    """{column: cash paid for businesses, positive} from the cash flow statements; {} when they name no acquisitions."""
    page, yr = f.got.cf.get("acquisitions", {}), _yr(f)
    out = {c: -(page.get(yr[c]) or 0.0) for c in f.cols}
    if f.ltm_ok:
        out[LTM] = -(f.got.cf_ltm.get("acquisitions") or 0.0)
    return out if any(v > 0 for v in out.values()) else {}


BOLT_ON = 0.03                                          # the most of revenue spent on small acquisitions in a projected year


def _additions(f: Fitted, gw: dict, ia: dict, am: dict) -> tuple:
    """([this year's $ or a share of revenue, ...], goodwill's part, why): the businesses the projections buy. The first year is what the
    company has already paid this year; after it, a company that buys in most years goes on at its middle year's share of revenue, at
    most half of last year's free cash flow. Not over a deal you answered, or one already put through (f.deal)."""
    b, rev, paid = f.b, _rev(f), _bought(f)
    zero = [0.0] * 5
    if getattr(b, "deals", None) or f.deal or not paid:
        return zero, 0.0, ""
    up = sum(max(gw[c] - gw[p], 0.0) for p, c in zip(f.cols, f.cols[1:]))
    new = sum(max(ia[c] - ia[p] + am.get(c, 0.0), 0.0) for p, c in zip(f.cols, f.cols[1:]))
    split = round(up / (up + new), 3) if up + new > 0 else 0.6
    if not any(ia.values()):
        split = 1.0
    now = max(-(f.got.cf_ytd.get("acquisitions") or 0.0), 0.0) if f.ltm_ok else 0.0
    shares = [paid[c] / rev[c] for c in f.cols if rev.get(c)]
    last, h = f.cols[-1], b.hist
    free = ((h.get("cfo", {}).get(last) or f.got.cf.get("cfo", {}).get(_yr(f)[last]) or 0.0) - (h.get("capex", {}).get(last) or 0.0)) / rev[last]
    often = sum(s > 0.001 for s in shares) >= 3
    usual = round(max(min(_median(shares), BOLT_ON, 0.5 * free), 0.0), 4) if often else 0.0
    first = round(now, 0) if now else usual
    why = ""
    if now:
        why = f"{b.last_year + 1} is what the company has already paid for businesses this year, {now / 1000:,.0f}mm. "
    if usual:
        why += (f"{'After that, small' if now else 'Small'} acquisitions go on at {_pct(usual)} of revenue: it bought businesses in "
                f"{sum(s > 0.001 for s in shares)} of the last {len(shares)} years (held to half of last year's free cash flow and "
                f"{_pct(BOLT_ON, 0)} of revenue). The growth rates come from years with acquisitions too. Set it to zero for none.")
    if not now and not usual:
        why = (f"None projected: it bought businesses in only {sum(s > 0.001 for s in shares)} of the last {len(shares)} years" +
               (", and last year's free cash flow leaves nothing for them." if often else ". Type an amount if management plans purchases."))
    return [first] + [usual] * 4, split, why.strip()


def _other_investing(f: Fitted) -> tuple:
    """(share of revenue a year, why) for the investing cash that isn't capex or businesses bought. Selling a whole business (Open Text:
    $2.2bn in 2024, $312mm in 2026) is taken out first: it happens once."""
    h, rev, paid = f.b.hist, _rev(f), _bought(f)
    if f.disposal:
        return 0.0, "Zero: what the company sells every year is on a line of its own."
    if not any(i.way == "re_roll" for i in f.bs_items):
        return 0.0, "Zero: the 10-K has no retained earnings line for it to run through."
    sold, usual = h.get("sold_business", {}), {}
    for c in f.cols:
        if h.get("cfi", {}).get(c) is not None and rev.get(c):
            usual[c] = h["cfi"][c] + (h.get("capex", {}).get(c) or 0.0) + paid.get(c, 0.0) - (sold.get(c) or 0.0)
    if len(usual) < 3:
        return 0.0, "Zero: fewer than three years to go by."
    mid = _median([v / rev[c] for c, v in usual.items()])
    same = sum(v * mid > 0 for v in usual.values())
    share = round(min(max(mid, -0.01), 0.005), 5) if same >= (3 if mid < 0 else 4) else 0.0       # cash coming in needs more proof
    if share < 0 and not paid:
        return 0.0, "Zero: the 10-K doesn't say how much of it was for businesses bought, and a purchase should not be assumed."
    big = [(str(_yr(f)[c])[:4], v) for c, v in sold.items() if c in f.cols and v and abs(v) > 0.01 * rev[c]]
    return share, (("Businesses sold are left out, since each is sold once: " + ", ".join(f"{v / 1000:,.0f}mm in {y}" for y, v in big) + ". "
                    if big else "") + (f"What is left runs at {_pct(share, 2)} of revenue in its middle year, and that goes on." if share else
                                       "What is left has no steady direction, so none is projected."))


def _addition(x: float, part: float, c: str, X):
    if not x or not part:
        return 0.0
    return round(x * part, 0) if x > 1 else f"={x}*{round(part, 3)}*{X('rev', c)}"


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
    lone = {c: dep.get(c) or 0.0 for c in f.cols[-3:]}
    wide = any(i.kind == "da" and re.search("amorti", i.name, re.I) for i in f.is_items)
    if has_int and wide and all(lone.values()) and all(capex.get(c) for c in lone) and \
            _median([dep_h[c] / capex[c] for c in lone]) > 1.2 and all(lone[c] < 0.8 * dep_h[c] for c in lone):
        # "Depreciation and amortization" is one line, and most of it isn't wear on the plants (NRG: 284 of 1,406mm):
        # taken whole it used up all the property by 2030
        dep_h = {c: min(dep.get(c) or dep_h[c], dep_h[c]) for c in f.cols}
    ends = {c: sum(i.hist.get(c, 0.0) for i in ppe) for c in f.cols}
    most = {c: ends[p] + capex.get(c, 0.0) for p, c in zip(f.cols, f.cols[1:])}
    if has_int and not f.net_capex:
        dep_h = _property_wear(dep_h, most, ends, f.cols)
    am_h = {c: dna.get(c, 0.0) - dep_h[c] for c in f.cols}
    known = getattr(b, "amortized", {})
    now_da = dna.get(LTM) if f.ltm_ok else None
    if has_int and not any(am_h.values()) and all(0 < known.get(c, 0.0) < 0.8 * dna.get(c, 0.0) for c in f.cols):
        am_h = {c: known[c] for c in f.cols}             # "Depreciation and amortization" is one line: its note gives the split
        dep_h = {c: dna[c] - am_h[c] for c in f.cols}
    am_ltm, split_why = None, ""
    if now_da:                                       # the last twelve months: the 10-Qs' own amortization, else last year's split
        am_ltm = 0.0
        if am_h.get(last):
            own_am = known.get(LTM)
            if own_am and known.get(last) and abs(known[last] / am_h[last] - 1) < 0.05 and own_am < now_da:
                am_ltm = own_am
            else:
                am_ltm = now_da * am_h[last] / dna[last]
                split_why = f"The last twelve months' D&A is split as in {b.last_year}: the 10-Q doesn't give the split. "
    # ---- PP&E
    sh.title("PROPERTY, PLANT & EQUIPMENT", note=(
        "" if has_int else "Changed from the template: the company has no intangible assets on its balance sheet, so "
        "all of D&A is depreciation of PP&E (the template splits off D&A not related to PP&E)."))
    sh.years()
    sh.add(None, "", label_only=True, extra=[(f"{PROJ[0]}{{r}}", "Forecast", "General", False)])
    sh.add("ppe_beg", "Beginning of period", blue_hist=False, hist=lambda c, p: f"={X('ppe_end', p)}" if p else None,
           proj=lambda c, p, n: f"={X('ppe_end', p)}")
    sh.add("capex", "Plus: Capital expenditures" + (" (net of vehicle / equipment sales)" if f.net_capex else ""),
           hist={c: capex.get(c, 0.0) for c in f.cols}, ltm=capex.get(LTM) or "n.a.",
           proj=lambda c, p, n: f"={X('capex_pct', c)}*{X('rev', c)}",
           note=("Changed from the template: capex less the money from selling used vehicles or equipment. The "
                 "company buys and sells a large part of its fleet every year, so what it spends net of sales is what "
                 "drives PP&E and cash; gross purchases would overstate both." if f.net_capex else ""))
    sh.add("dep", "Less: Depreciation", hist={c: -dep_h[c] for c in f.cols}, ltm=None if am_ltm is None else -(now_da - am_ltm),
           note=split_why,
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
    if corporate(f) and f.own_capex:
        rv_, mine = _rev(f), f.own_capex
        part = _median([mine[c] / rv_[c] for c in f.cols[-3:] if c in mine and rv_.get(c)]) or 0.0
        sh.add("capex_own", "Capital expenditures without the vehicles", hist={c: mine.get(c) for c in f.cols},
               ltm=mine.get(LTM), proj=lambda c, p, n: f"={round(part, 5)}*{X('rev', c)}",
               note="New row: spending on everything but vehicles, part of the line above. EBITDA is already after "
                    "vehicle depreciation, so coverage after capex uses this one.")
    sh.skip()
    dc = A["dep_capex"].values[0]
    ratios = [x for x in (dep_h.get(c, 0.0) / capex[c] for c in f.cols[-3:] if capex.get(c)) if x > 0]
    ratio = _median(ratios) if ratios and capex.get(last) and not MB.capex_slowed(b) else (dc if dc is not None else 1.0)
    faded, spend = False, 5 * (_median([capex[c] for c in f.cols[-3:] if capex.get(c)]) or 0.0)
    if spend and not f.net_capex and not getattr(A["dep_capex"], "answered", False) and \
            ends[last] - (ratio - 1.0) * 1.15 * spend < 0.25 * ends[last] and ends[last] > 0:
        ratio, faded = round(1.0 + 0.5 * ends[last] / (1.15 * spend), 4), True         # PTC: its property went below zero in 2030
    now_cx = _capex_near_ltm(f)                      # {} or the first three years' capex over the usual, near the LTM's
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
               proj=lambda c, p, n: round(ratio / now_cx.get(n, 1.0), 5) if n == 0 or now_cx and n < 5 else f"={p}{{r}}",
               note="Depreciation doesn't fall in a year of low spending, so the share is higher in the years capex starts near the last "
                    "twelve months." if now_cx else "")
    if faded:
        f.inputs["dep"] = (ratio, f.inputs["dep"][1] + ". Lowered from its recent share of capex, which would have used up "
                                                       "all the property within five years")
    rv = _rev(f)
    cx = _median([capex.get(c, 0.0) / rv[c] for c in f.cols[-3:] if rv.get(c) and capex.get(c)])
    slowed = MB.capex_slowed(b)
    if cx is None or slowed:
        cx = A["capex"].values[0] or 0.0
    cxs = [cx] * 5
    if getattr(A["capex"], "answered", False):               # Projection building: your answer, year by year
        cxs = [v if v is not None else cx for v in A["capex"].values]
        cx = cxs[0]
        f.inputs["capex"] = (cx, A["capex"].why)
    else:
        f.inputs["capex"] = (cx, A["capex"].why if slowed else f"held at the middle of {_span(f)}'s capex as a share of revenue, {_pct(cx)}" +
                             (" (net of the money from selling used vehicles / equipment)" if f.net_capex else ""))
        if now_cx and cx:
            cxs = [cx * now_cx.get(n, 1.0) for n in range(5)]
            f.inputs["capex"] = (cxs[0], f"{b.last_year + 1} starts at {_pct(cxs[0])}, near the last twelve months, and eases to its usual "
                                         f"level: {f.inputs['capex'][1]}")
    follow = f.net_capex and not getattr(A["capex"], "answered", False)
    if follow:                                               # a fleet: buy what wears out, plus the fleet's growth
        f.inputs["capex"] = (cx, "enough to replace the year's depreciation and let the fleet grow with revenue "
                                 f"({_span(f)}'s own spending, {_pct(cx)} of revenue in the middle year, includes years "
                                 "when the fleet was rebuilt)")
    if not follow:                                           # a slowdown in the answers: capex is cut (engine/story.py)
        cxs = [v * story.times(b, "capex", n) for n, v in enumerate(cxs)]
        f.inputs["capex"] = (cxs[0], f.inputs["capex"][1] + story.note(b, "capex"))
    f._capex_base = cxs
    weak_cx = (getattr(b, "weak", None) or {}).get("capex")
    sh.add("capex_pct", "Capex as a % of revenue", fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR({X('capex', c)}/{X('rev', c)},0)",
           proj=(lambda c, p, n: f"={X('a_capex', c)}") if weak_cx else
           (lambda c, p, n: f"=MAX({-0.5 if f.fleet_debt else 0},IFERROR(({X('dep_pct', c)}+{X('g_rev', c)})*"
                            f"{X('ppe_beg', c)}/{X('rev', c)},0))")          # below zero: it sells vehicles in a slump
           if follow else (lambda c, p, n: round(cxs[n], 5)))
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
    own = [x for x in getattr(b, "amortize", None) or []]
    own = own if has_int and not f.deal and len(own) == 5 and None not in own and am_h.get(last) and \
        0.5 <= own[0] / am_h[last] <= 1.5 and not getattr(A.get("other_da"), "answered", False) else None
    if has_int:
        sh.add("amort", "Amortization of intangible assets", hist=am_h, ltm=am_ltm,
               proj=(lambda c, p, n: f"=MIN({X('in_beg', c)},{round(own[n], 0)})") if own else
               (lambda c, p, n: f"=MIN({X('in_beg', c)},{X('amort_pct', c)}*{X('rev', c)})"),
               note=("The projected years are the 10-K's own schedule of amortization to come. " if own else "") + "Changed from the template's 'D&A not related to PP&E': it is the amortization of the intangible "
                    "assets, and it stops when they are used up (it can't take them below zero).")
        sh.add("amort_pct", "as % of revenue", fmt=PCT, indent=1, blue_hist=False,
               hist=lambda c, p: f"=IFERROR({X('amort', c)}/{X('rev', c)},0)",
               proj=(lambda c, p, n: f"=IFERROR({X('amort', c)}/{X('rev', c)},0)") if own else
               (lambda c, p, n: round(am_vals[n], 5)))
    else:
        sh.add("amort", "D&A not related to PP&E", hist={c: 0.0 for c in f.cols}, ltm=am_ltm, proj=lambda c, p, n: 0.0)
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
            "schedule. Goodwill grows with acquisitions; intangible assets fall by their amortization, which is part of D&A, "
            "and grow with acquisitions."))
        sh.years()
        adds, split, why = _additions(f, gw, ia, am_h)
        f.inputs["adds"] = (adds, why)
        sh.add("gw_add", "Goodwill: additions (acquisitions) and other changes", blue_hist=False,
               hist=lambda c, p: f"={X('gw_end', c)}-{X('gw_end', p)}" if p else None,
               proj=lambda c, p, n: _addition(adds[n], split, c, X), note=why)
        sh.add("gw_end", "Goodwill", hist=gw, ltm=_of_role(f, f.got.ltm, "goodwill"), proj=lambda c, p, n: f"={p}{{r}}+{X('gw_add', c)}")
        sh.add("in_beg", "Intangible assets: beginning of period", blue_hist=False,
               hist=lambda c, p: f"={X('in_end', p)}" if p else None, proj=lambda c, p, n: f"={X('in_end', p)}")
        sh.add("in_am", "Less: Amortization", blue_hist=False, hist=lambda c, p: f"=-{X('amort', c)}",
               proj=lambda c, p, n: f"=-{X('amort', c)}")
        deals = getattr(b, "deals", None) or {}
        sh.add("in_add", "Plus: Additions (acquisitions, purchased intangibles)", blue_hist=False,
               hist=lambda c, p: f"={X('in_end', c)}-{X('in_beg', c)}-{X('in_am', c)}" if p else None,
               proj=lambda c, p, n: _addition(adds[n], 1 - split, c, X) if adds[n] else
               round(deals.get(b.last_year + 1 + n, 0.0) + (f.deal if n == 0 else 0.0), 0),
               note=(f"The company has changed since its 10-K. {f.deal / 1000:,.0f}mm is the cash that went into (or came "
                     f"from) the business bought or sold: the change in debt less cash since the {b.last_year} year-end, "
                     "with this year's free cash flow so far added. Its plants, customers and goodwill are all kept here."
                     if f.deal else "Projection building: the deals you answered. A purchase adds its price here (paid in cash "
                     "through 'Acquisitions and intangible assets'); a sale takes the money received out of goodwill "
                     "and intangibles (a simplification: the business's book value leaves at the price)."
                     if any(deals.values()) else why))
        if f.win_share:
            sh.add("in_win", "Plus: Costs of winning customers", hist=None, ltm=f.win_costs.get(LTM),
                   proj=lambda c, p, n: f"={X('win_pct', c)}*{X('rev', c)}",
                   note=f"New row: spent on new customer contracts and kept as an asset, {f.win_costs[last] / 1000:,.0f}mm in "
                        f"{b.last_year} (its yearly charge is in D&A). Worked out from the 10-K: the change in the asset "
                        "plus the year's charge." + (" The last twelve months are this year's pace so far."
                                                     if LTM in f.win_costs else ""))
        sh.add("in_end", "Intangible assets: end of period", bold=True, hist=ia, ltm=_of_role(f, f.got.ltm, "intangibles"),
               proj=lambda c, p, n: f"=SUM({c}{sh['in_beg']}:{c}{sh['in_win' if f.win_share else 'in_add']})")
        if f.win_share:
            sh.add("win_pct", "Costs of winning customers % of revenue", fmt=PCT, indent=1, blue_hist=False, hist=None,
                   proj=lambda c, p, n: round(f.win_share, 5),
                   note="New row: the middle of last year's share of revenue and this year's so far. Lower it if the "
                        "company says it will add fewer customers.")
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
    steady = getattr(b, "steady_dividend", False) and not A["payout"].answered
    sh.add("re_div", "Less: Dividends", hist={c: dv.get(c, 0.0) for c in f.cols}, ltm=lambda: f"=N({X('cf_div', LTM)})",
           proj=(lambda c, p, n: f"={p}{{r}}*{X('rev', c)}/{X('rev', p)}") if steady else
           (lambda c, p, n: f"=MIN(0,MAX({X('re_ni', c)},0)*{X('payout', c)})"),        # none in a loss-making year
           note="Dividends and distributions paid, minority owners of subsidiaries included. Changed from the "
                "template's share of net income: they are last year's dollars, growing with revenue. A share of net "
                "income would miss them, because net income is a loss, is smaller, or came before the first dividend."
           if steady else "")
    sh.add("re_bb", "Less: Share repurchases and other changes", blue_hist=False,
           hist=lambda c, p: (f"={X('re_end', c)}-{X('re_beg', c)}-{X('re_ni', c)}-{X('re_div', c)}"
                              if p and {c, p} <= f.bs_cols | {LTM, AGO} else None),
           proj=lambda c, p, n: "=" + (f"-{X('bb_total', c)}" if f.bb_in_re else _past_floor(f, c, p, X)) + (
               "" if _other_to(f) else f"+{X('cf_oth', c)}+{X('cf_ofin', c)}+{X('cf_oinv', c)}"),
           note="New row: what else moved retained earnings in the actual years, so the schedule adds up. " + (
               "This company takes its share repurchases out of retained earnings, so the projected ones come off here."
               if f.bb_in_re else "Projected repurchases come off paid-in capital until it is used up, then come off here."
               if _floored(f) else "Projected repurchases come off paid-in capital or treasury stock instead.") + (
               "" if _other_to(f) else " Projected other operating and financing cash comes off here too."))
    sh.add("re_end", "End of period", bold=True, blue_hist=False,
           hist=(lambda c, p: f"={X(re_i.key, c)}") if re_i else {c: 0.0 for c in f.cols},
           proj=lambda c, p, n: f"=SUM({c}{sh['re_beg']}:{c}{sh['re_bb']})")
    sh.skip()
    sh.add("payout", "Dividend payout ratio", fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR({X('re_div', c)}/{X('re_ni', c)},0)",
           proj=(lambda c, p, n: f"=IFERROR({X('re_div', c)}/{X('re_ni', c)},0)") if steady else
           (lambda c, p, n: round(A["payout"].values[n], 4)))
    sh.skip()
    # ---- share repurchases
    bb, has_rv = b.hist.get("buybacks", {}), "fin_ex_rev" in M
    spent = max(-(f.got.cf_ytd.get("buybacks") or 0.0), 0.0) if f.ltm_ok else 0.0      # already bought back this year
    plan = getattr(b, "buyback_plan", None) or {}     # {0-4: $000s of the authorization used}, answered in Projection Building
    if plan:
        A["buybacks"].answered = True
    ni_h = {c: b.hist.get("pretax", {}).get(c, 0.0) + b.hist.get("tax", {}).get(c, 0.0) for c in f.cols}
    most = max([-(bb.get(c) or 0.0) for c in f.cols] + [0.0])
    top = max([-(bb.get(c) or 0.0) / ni_h[c] for c in f.cols if ni_h[c] > 0] + [0.0])

    def _as_before(v) -> bool:                       # a share the company has paid before, not a bigger one you typed
        return not A["buybacks"].answered or abs(v or 0.0) <= top + 0.001
    sh.title("SHARE REPURCHASES")
    sh.add("bb_total", "Total repurchases", hist={c: -(bb.get(c) or 0.0) for c in f.cols}, ltm=lambda: f"=-N({X('cf_bb', LTM)})",
           proj=lambda c, p, n: f"=MAX({round(spent, 0) if n == 0 else 0},MIN(" + (
               f"MAX({X('bb_pct', c)}*MAX({X('ni', c)},0),{X('bb_plan', c)})" if plan else f"{X('bb_pct', c)}*MAX({X('ni', c)},0)") + (
               f",{round(most, 0)}*{X('rev', c)}/${f.cols[-1]}{sh['rev']}" if most and _as_before(A["buybacks"].values[n]) else "") + (
               f",MIN(0,{X('rn_bop', c)}-{X('min_cash', c)})+{X('rn_ops', c)}" + "".join(
                   f"+{X(k, c)}" for k in M["fin_ex_rev"] if k not in ("cf_bb", "cf_eq")) if has_rv else "") + "))",
           note="Projected: the share of net income below" + (", or the buyback plan you answered when that is more (they are the same program)"
                                                              if plan else "") +
                ". Two limits: the cash the year brings in after capex, acquisitions, debt and dividends, so the company never draws the "
                "revolver or runs down its cash to buy shares" + (
                    f"; and its biggest year, {most / 1000:,.0f}mm, growing with revenue." if most else "."))
    weak_bb = (getattr(b, "weak", None) or {}).get("buybacks")
    sh.add("bb_pct", "% of NI", fmt=PCT, blue_hist=False,
           hist=lambda c, p: f"=IFERROR({X('bb_total', c)}/{X('ni', c)},0)",
           proj=(lambda c, p, n: f"={X('a_bb', c)}") if weak_bb else
           (lambda c, p, n: round(-(A["buybacks"].values[n] or 0.0) * story.times(b, "buybacks", n), 4)))
    if plan:
        cut = [k if k is not None else 1.0 for k in weak_bb or [1.0] * 5]
        sh.add("bb_plan", "Buyback plan used each year", proj=lambda c, p, n: (
            f"={amount!r}*IF($F$12=\"{CASES[2]}\",{cut[n]!r},1)" if (amount := round(plan.get(n, 0.0) * story.times(b, "buybacks", n), 0)) and cut[n] != 1 else amount),
            note="New row: how much of the authorization the company uses each year, as you answered in Projection Building.")
    if f.share_tax_x:
        sbc_h = b.hist.get("sbc", {})
        sh.add("sh_tax", "Tax paid on employees' shares", hist={c: f.share_tax.get(c, 0.0) for c in f.cols}, ltm=f.share_tax.get(LTM, 0.0),
               proj=lambda c, p, n: f"={round(f.share_tax_x, 4)}*{X('sbc', c)}",
               note=f"New row: paid in cash when employees' shares vest. Projected at {f.share_tax_x:.0%} of stock-based "
                    f"compensation, the middle of the last two years and the latest twelve months (" + ", ".join(
                        f"{n_}: {f.share_tax.get(c, 0.0) / 1000:,.0f}mm" for n_, c in
                        [(f.b.years[f.cols.index(c)][:4], c) for c in f.cols[-2:] if sbc_h.get(c)] +
                        ([("latest", LTM)] if f.ltm_ok else [])) + ").")
    sh.skip()
    # ---- deferred tax
    dts = [i for i in f.bs_items if i.tag == "dt"]
    if dts:
        sh.title("Deferred Tax")
        for i in dts:
            sh.add("dt_" + i.key, f"{i.name} (% of revenue)", fmt=PCT, blue_hist=False,
                   hist=lambda c, p, i=i: f"=IFERROR({X(i.key, c)}/{X('rev', c)},0)",
                   proj=lambda c, p, n, i=i: round(_at(i, n), 5))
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
    size = _revolver_size(f)
    if size:
        sh.specs[-1]["extra"] = [("P{r}", "Revolver Capacity", "General", False)]
    sh.add("rev_beg", "Beginning of period", blue_hist=False, hist=lambda c, p: f"={X('rev_end', p)}" if p else None,
           proj=lambda c, p, n: f"={X('rev_end', p)}", extra=[("P{r}", round(size, 0), MONEY, True)] if size else None)
    sh.add("rev_draw", "Draw / (paydown)", blue_hist=False,
           hist=lambda c, p: f"={X('rev_end', c)}-{X('rev_beg', c)}-{X('rev_disc', c)}" if p else None,
           proj=lambda c, p, n: f"=-MIN(0,{X('rn_avail', c)}-{X('rev_beg', c)})-{X('rev_beg', c)}")
    sh.add("rev_disc", "Discretionary borrowing / (paydown)", hist=lambda c, p: 0.0 if p else None,
           proj=lambda c, p, n: 0.0)
    sh.add("rev_end", "End of period", bold=True, blue_hist=False,
           hist=lambda c, p: f"={X('rv', c)}", proj=lambda c, p, n: f"=SUM({c}{sh['rev_beg']}:"
                                                                    f"{c}{sh['rev_disc']})")
    sh.add(None, "Debt balance:", italic=True, label_only=False, blue_hist=False,
           proj=(lambda c, p, n: f'=IF({X("rev_end", c)}<0,"Negative Debt",IF({X("rev_end", c)}>$P${sh["rev_beg"]},'
                                 f'"Over capacity","OK"))') if size else
           (lambda c, p, n: f'=IF({X("rev_end", c)}<0,"Negative Debt","OK")'), fmt="General")
    if size:
        inside = _revolver_inside(f)
        sh.add("rev_free", "Undrawn revolver", blue_hist=False,
               proj=lambda c, p, n: f"=MAX(0,$P${sh['rev_beg']}-{X('rev_end', c)}" + (f"-{inside:.0f})" if inside else ")"),
               note=f"New row: the revolver's size, {size / 1000:,.0f}mm from the {f.stack.form}'s debt note (column P), less what "
                    "is drawn" + (f" and the {inside / 1000:,.0f}mm drawn at {f.debt['fiscal_end']}, which the balance sheet has in long-term debt"
                                  if inside else "") + ". It is part of liquidity.")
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
    extra_int = 0.0
    if f.debt.get("used") and not getattr(A["debt_rate"], "answered", False):
        extra_int = f.debt.get("other_interest") or 0.0
    sh.add("int_total", "Total interest expense (from I/S)", blue_hist=False,
           hist=lambda c, p: "=-(" + "+".join(X(k_, c) for k_ in int_keys) + ")" if sh.has(int_key) else None,
           proj=lambda c, p, n: f"={X('rv_int', c)}+{X('ltd_int', c)}" + (f"+{X('int_other', c)}" if extra_int else ""))
    if extra_int:
        sh.add("int_other", "Other interest (finance leases, fees)", proj=lambda c, p, n: extra_int if n == 0 else
               f"={p}{{r}}",
               note=(f"New row: {b.last_year}'s interest expense was {extra_int / 1000:,.0f}mm more than the debt in the "
                     f"{'table below' if f.debt_table else 'debt note'} costs at its own rates. That is mostly interest on "
                     + ("the buildings it sold and leases back (the financing obligations on the balance sheet)"
                        if _financing_obligation(f) else "finance leases") + " and the yearly "
                     "write-off of debt fees and discounts. It is held flat; type over it if the leases change."))
    sh.skip()
    sofr = b.sofr
    fed_path = all(c in sofr for c in PROJ)
    sh.add("sofr", "SOFR (Secured Overnight Financing Rate) (S)", fmt="0.00%",
           hist={c: sofr[c] for c in f.cols if c in sofr}, ltm=round(sofr[LTM], 6) if LTM in sofr else "n.a.",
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
           hist=lambda c, p: 0.0,
           proj=lambda c, p, n: f"=IF($F$7=1,AVERAGE({X('rv_bal', p)},{X('rv_bal', c)}),{X('rv_bal', p)})*{X('rv_rate', c)}",
           note=("Changed from the template: with the circ break on (F7 = 0) the interest is on the balance at the start of "
                 "the year, so there is no circular reference. Set F7 to 1 for the template's average balance."))
    sh.skip()
    sh.add(None, "Long term debt", bold=True, label_only=True)
    habit = uses_revolver(f) or A["issuance"].answered       # a debt path you chose is kept as you chose it
    lt_cells = (lambda c: "+".join(X(i.key, c) for i in lt) or "0")
    cur_cells = (lambda c: "+".join(X(i.key, c) for i in cur) or "0")
    sh.add("ltd_beg", "Beginning long term debt", blue_hist=False,
           hist=lambda c, p: f"={X('ltd_end', p)}" if p else None, proj=lambda c, p, n: f"={X('ltd_end', p)}")
    sh.add("ltd_am", "Amortization payments", blue_hist=False, hist=lambda c, p: 0.0 if p else None,
           proj=lambda c, p, n: f"={X('ltd_beg', c)}*{X('ltd_am_pct', c)}")
    sh.add("ltd_cur", "Current portion of LT debt", blue_hist=False, hist=lambda c, p: f"={cur_cells(c)}",
           proj=lambda c, p, n: f"={X('ltd_beg', c)}*{X('ltd_cur_pct', c)}")
    sh.add("ltd_iss", "Issuance (retirement)", blue_hist=False,
           hist=lambda c, p: (f"={X('ltd_end', c)}-{X('ltd_beg', c)}+{X('ltd_cur', c)}+{X('ltd_am', c)}"
                              if p else None),
           proj=lambda c, p, n: f"={X('ltd_beg', c)}*{X('ltd_iss_pct', c)}" if habit or n in (getattr(b, "debt_deals", None) or {}) or (
               n == 0 and getattr(b, "debt_start", 1.0) != 1.0) else
           f"=MAX({X('ltd_beg', c)}*{X('ltd_iss_pct', c)},{X('ltd_am', c)}+{X('ltd_cur', p)}-MAX(0,({cash_cells(p)})-{X('min_cash', c)}))",
           note="" if habit else "Projected: total debt falls by no more than the cash above the minimum at the start of the year. The rest of "
                                 "what comes due is refinanced, not paid on the revolver, which this company doesn't normally use.")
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
                 "debt that year" + (", from the table below (DEBT IN THE COMPANY'S DEBT NOTE)" if f.debt_table else
                 ", worked out from the 10-K's debt note") + ": bonds at their coupons until "
                 "due, loans at that year's SOFR plus their margin, and debt that comes due refinanced at today's "
                 "market yield." + (" Column P adds a change of your own." if f.debt_table else " Type your own rate over any year.")
                 if used else ""))
    sh.add("ltd_int", "Interest expense", blue_hist=False,
           hist=lambda c, p: f"={X('int_total', c)}" if sh.has(int_key) else None,
           proj=lambda c, p, n: f"={X('ltd_rate', c)}*" + (       # no loop here: this debt doesn't depend on cash
               X('debt_total', c) if f.deal > 0 and n == 0 else        # the new debt was there most of the year
               f"AVERAGE({X('debt_total', p)},{X('debt_total', c)})"))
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
               proj=lambda c, p, n: f"=IF($F$7=1,AVERAGE({cash_cells(p)},{cash_cells(c)}),{cash_cells(p)})*{X('cash_rate', c)}")
        sh.skip()
    if used or f.debt_table and f.debt.get("used"):  # (Credit Wizard's schedules show the debt also when the rate is your answer)
        M["early"] = _debt_table(f, sh, fy_int)
    # ---- sensitivity
    M["sens_title"] = sh.r
    sh.title("SENSITIVITY ANALYSIS (Ignore)", note=(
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
    whys = f.weak_why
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
                   note=whys.get("rev" if key == "rev" else "margin" if key not in ("tax", "capex", "bb") else "") or
                   "Projection building: the Weak case is your Downside answers (the change from the Base case "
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


def _base_growth(b) -> list:
    """Revenue growth in the Base case, by projected year."""
    if b.rev_build is not None:
        t = b.rev_build.total
        ys = [b.last_year + n for n in range(1, 6)]
        return [t[y] / t[y - 1] - 1 if t.get(y) and t.get(y - 1) else MB.LONG_RUN_GROWTH for y in ys]
    return list(b.segments[0][2]) if len(b.segments) == 1 else []


def _weak(f: Fitted) -> dict:
    """The Weak case's change from the Base case: the Downside answers, else the company's own worst downturn, else {}
    (the template's steps)."""
    from . import downturn
    said, d = getattr(f.b, "weak", None), getattr(f.b, "own_downturn", None)
    growth = _base_growth(f.b) if d is not None else []
    own = downturn.weak_steps(d, growth) if growth else {}
    f.weak_why = {}
    if not own:
        return said or {}
    if f.fleet_debt:                                 # the fleet's cost is kept as an amount, so the fall in revenue
        own["margin"] = [0.0 if r < -0.02 else m for r, m in zip(own["rev"], own["margin"])]  # takes the margin itself
    if getattr(f.b, "story", None):                  # the Base case has lost some of that margin already
        own["margin"] = [max(0.0, round(m - x, 6)) for m, x in zip(own["margin"], f.b.story.loss)]
    weak = dict(said or {})
    for k in ("rev", "margin"):
        if k not in weak and not (k == "rev" and said):
            weak[k] = own[k]
            f.weak_why[k] = (f"The Weak case repeats {d.text()}. It starts in {f.b.last_year + 2} (the change from the Base "
                             "case in each year); column F adds a change of your own.")
    return weak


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
    weak = _weak(f)
    out.append(("rev", "Revenue growth", rev_base, (REV_STEP, -REV_STEP), weak.get("rev")))
    shares = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue"]
    tot = sum(i.value for i in shares) or 1.0
    stock = _stock_pay_line(f)
    for i in shares:
        step = round(COST_STEP * i.value / tot, 5)
        if i.key in f.cost_map:
            items, unc = f.cost_map[i.key]

            paid = stock[1] if stock and stock[0] is i else 0.0
            more = round(unc - paid, 6)

            def base(c, p, n, items=items, more=more, paid=paid):
                got = _build_sum(f, items, c, sh)
                return f"=-({got})/{at['total'](c)}" + (f"+{more!r}" if more else "") + (f"+{X('sbc', c)}/{X('rev', c)}" if paid else "")
        else:
            def base(c, p, n, i=i):
                return round(_at(i, n), 5)
        wm = weak.get("margin")
        out.append((i.key, f"{i.name} % of revenue", base, (-step, step),
                    [round(d * i.value / tot, 6) for d in wm] if wm else None))
    tax = next((i for i in f.is_items if i.kind == "tax"), None)
    out.append(("tax", "Effective Tax", lambda c, p, n: round(_at(tax, n) if tax else 0.25, 5), (-TAX_STEP, TAX_STEP)))
    if weak.get("capex"):
        cxs = getattr(f, "_capex_base", None) or [f.inputs["capex"][0]] * 5
        out.append(("capex", "Capex % of revenue", lambda c, p, n, cxs=cxs: round(cxs[n], 5), (0.0, 0.0),
                    [b_ * (k - 1.0) for k, b_ in zip(weak["capex"], cxs)]))
    if weak.get("buybacks"):
        bbs = [-(v or 0.0) * story.times(f.b, "buybacks", n) for n, v in enumerate(f.b.assumptions["buybacks"].values)]
        out.append(("bb", "Repurchases % of net income", lambda c, p, n, bbs=bbs: round(bbs[n], 4), (0.0, 0.0),
                    [b_ * (k - 1.0) for k, b_ in zip(weak["buybacks"], bbs)]))
    return out


# --------------------------------------------------------------------------------------------- the other tabs
def _segments_tab(wb, f: Fitted, M: dict) -> None:
    if f.b.rev_build is None:
        MB._segment_tab(wb, f.b, M["rows"].get("g_gp"))


def prepare_builds(wb, f: Fitted, fill=None) -> None:
    """The Segment analysis tab from the Revenue and Cost builds (written before the model, which links to it)."""
    from . import build_excel
    name = "Segment analysis"
    at_index = wb.sheetnames.index(name)
    wb.remove(wb[name])
    ws = wb.create_sheet(name, at_index)
    f._builds_at = at = build_excel.one_sheet(ws, f.b.rev_build, f.b.cost_build, f.b.company,
                                                   **({"fill": fill} if fill is not None else {}))
    k = MB._units(f.b.rev_build.units)

    def total(c):                                    # the build's own revenue, in $000s, for a projected column
        return f"('Segment analysis'!{at['col'][f.b.last_year + 1 + PROJ.index(c)]}{at['rev_total']}*{k!r})"
    at["total"] = total
    _map_revenue(f)


def _ebitda_starts(f: Fitted, R: dict, h: list) -> list:
    """Where a company's list of adjustments can start: net income + interest + taxes + D&A (its table's own way; interest income inside
    the interest or not), or operating profit + D&A."""
    if corporate(f):                                 # EBITDA after the vehicles' costs: only the model's own fits
        return []
    q, pre, dna = f"'{IN}'!", f.b.hist.get("pretax", {}), f.b.hist.get("dna", {})
    below = [i for i in f.is_items if i.kind == "below" and i.key in R]
    paid = [i for i in below if i.group and i.group.role == "interest" or i.way in ("debt_schedule", "fleet_interest")]
    earned = [i for i in below if i.way == "cash_interest" and i not in paid]
    out = []
    for label, less in (("EBITDA (net income + interest + taxes + D&A)", paid + earned), ("EBITDA (net income + interest expense + taxes + D&A)", paid),
                        ("EBITDA (operating profit + D&A)", below)):
        cols = {}
        for col, c in zip("DEF", h + [LTM]):
            took = [(i.ltm if c == LTM else i.hist.get(c)) or 0.0 for i in less]
            if c not in pre or c not in dna or any(isinstance(x, str) for x in took):
                continue
            cols[col] = (f"={q}{c}{R['pretax']}+{q}{c}{R['da']}" + "".join(f"-{q}{c}{R[i.key]}" for i in less), pre[c] + dna[c] - sum(took))
        out.append((label, cols))
    return out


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
    if any(f.inside.get(c) for c in h + [LTM]):
        items.insert(9 if len(items) > 9 else len(items), ("Restructuring (inside other costs)", f.inside))
    if any(f.hedges.get(c) for c in h + [LTM]):
        items.insert(1, ("Unrealized losses (gains) on hedges", f.hedges))
    if f.company_ebitda:                             # shown beside ours, never used in a ratio
        MB._put(ws, "C22", "Reported Adj. EBITDA (the company's own figure)", blue=True)
        for col, src in (("D", h[0]), ("E", h[1]), ("F", LTM)):
            if src in f.company_ebitda and (src != LTM or f.ltm_ok):
                MB._put(ws, f"{col}22", round(f.company_ebitda[src], 3), MONEY, blue=True)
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
    MB.own_adjustments(ws, f.b, f.ltm_ok, _ebitda_starts(f, R, h))
    if not f.ltm_ok:                                 # the LTM columns (F, and CREDIT's LTM in H) stay empty
        ws["F6"] = ws["F18"] = ws["F20"] = None
        for r in (4, 6, 18, 20) + tuple(range(7, 17)):
            ws[f"H{r}"] = None


def _sum_rows(q: str, c: str, keys: list, R: dict) -> str:
    return "+".join(f"{q}{c}{R[k_]}" for k_ in keys) or "0"


SECOND_LIEN = re.compile(r"(second|2nd|third|junior)[- ](lien|priority)", re.I)


def _lien_mix(f: Fitted, st, owed: float, rv_line: float) -> Optional[tuple]:
    """(share of the debt lines that is first lien, share through the second lien, $000s drawn on the revolver) in one debt list;
    None when the list doesn't cover the balance sheet's debt."""
    from . import debt_stack as DS, filing_terms
    ins = [i for i in st.instruments if not (f.fleet_debt and FLEET_DEBT.search(i.name))]
    drawn = sum(i.amount for i in ins if DS.REVOLVER.search(i.name))
    rest = sum(i.amount for i in ins) - (drawn if rv_line else 0.0)
    if owed <= 0 or not 0.85 <= rest / owed <= 1.15:
        return None
    second = sum(i.amount for i in ins if SECOND_LIEN.search(i.name))
    first = sum(i.amount for i, sec in zip(ins, filing_terms.secured(ins)) if sec and not SECOND_LIEN.search(i.name) and
                not (rv_line and DS.REVOLVER.search(i.name)))
    return min(first / rest, 1.0), min((first + second) / rest, 1.0), drawn


def _liens(f: Fitted, LT: str) -> dict:
    """How the debt ranks, from the debt note's list: {"first", "second": share of today's debt lines through that lien, "past":
    {column: (first, second)} from each past year's own 10-K, "revolver": $000s drawn that the balance sheet keeps in a long-term
    debt line, "note"}. {} when no list covers the balance sheet's debt."""
    from . import debt_stack as DS
    st = f.stack
    if st is None or not st.instruments:
        return {}
    lines, rvs = ([i for i in f.bs_items if i.tag == x] for x in ("debt", "revolver"))
    sums = lambda its, c: sum((i.ltm if c == LTM else i.hist.get(c)) or 0.0 for i in its)     # noqa: E731
    h3 = f.cols[-3:]
    days = {c: str(d)[:10] for c, d in zip(h3, f.b.years[-len(h3):])}
    day = str(f.got.ltm_end if f.ltm_ok else f.b.years[-1])[:10]
    lists = {x.fiscal_end[:10]: x for x in (st.annual, st) if x is not None}
    lists = {**DS.past(st, [d for d in days.values() if d not in lists]), **lists}
    mixes = {c: _lien_mix(f, lists[d], sums(lines, c), sums(rvs, c)) for c, d in days.items() if d in lists}
    mixes = {c: m for c, m in mixes.items() if m}
    if st.fiscal_end[:10] != day and st.annual is not None and st.annual.fiscal_end[:10] == day:
        st = st.annual
    now = _lien_mix(f, st, sums(lines, LT), sums(rvs, LT))
    held = now or (mixes[max(mixes)] if mixes else None)              # today's list falls short: the newest year's that doesn't
    if held is None:
        return {}
    years = {c: d[:4] for c, d in days.items()}
    whose = f"the {st.form}'s debt note" if now else f"the {years[max(mixes)]} 10-K's debt note"
    past, near = {}, []
    for c in reversed(h3):                                            # a year whose list falls short takes the next year's mix
        later = next((x for x in h3 if x > c and x in past), None)
        past[c] = mixes[c][:2] if c in mixes else past[later] if later else held[:2]
        if c not in mixes:
            near.append(years[c])
    return {"first": held[0], "second": held[1], "past": past,
            "revolver": now[2] if now and not sums(rvs, LT) and st.fiscal_end[:10] == day else 0.0,
            "note": (f"First lien: the revolver, term loans and secured notes in {whose}: {held[0]:.0%} of the debt. The projected "
                     "years keep that mix. Each past year uses its own 10-K's debt note" +
                     (f", except {' and '.join(sorted(near))}: that list doesn't add up to the balance sheet, so the next year's mix is "
                      "used" if near else "") + ". Check the ranking in the bond documents.")}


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
    now = lambda i: ((i.ltm if f.ltm_ok else i.hist.get(LT)) or 0.0)         # noqa: E731

    def latest(key):                                 # a figure from the notes: the newest quarter's, else the 10-K's
        h_ = f.b.hist.get(key, {})
        return next((h_[c] for c in ([LTM] if f.ltm_ok else []) + [f.cols[-1]] if h_.get(c) is not None), None)
    ws["C3"] = "PF Balance (LTM)" if f.ltm_ok else f"Balance ({f.b.last_year} 10-K)"
    ws["C4"] = f"={s(LT, cash)}"
    lien = _liens(f, LT)
    drawn = lien.get("revolver") or 0.0              # drawn, but inside a long-term debt line on the balance sheet
    ws["C5"] = f"={q}{LT}{R['rv']}" + (f"+{round(drawn, 0)}" if drawn else "")
    size = _revolver_size(f)
    ws["B5"] = f"Revolving Credit Facility (${size / 1000:,.0f} million)" if size else "Revolving Credit Facility"
    LEASE = re.compile(r"(financ\w*|capital) lease", re.I)
    own_line = [i for i in BS if i.kind in ("cl", "ncl") and i.key in R and i.group and
                all(LEASE.search(m.item) and not re.search(r"debt|borrowing|notes", m.item, re.I) for m, _ in i.group.members)]
    leases = latest("fin_leases") or 0.0
    inside = ""                                      # leases counted in the debt lines come off them, not twice
    if own_line and sum(map(now, own_line)):
        ws["C7"] = f"={s(LT, [i.key for i in own_line])}"
        ws["C7"].number_format = MONEY
        inside = "".join(f"-{q}{LT}{R[i.key]}" for i in own_line if i.key in debt)
    else:
        MB._put(ws, "C7", round(leases, 3), MONEY, blue=True)
        mixed = [i for i in BS if i.key in debt and i.group and any(
            re.search(r"lease", m.item + " " + f.got.tags.get((T.BS, m.item), ""), re.I) for m, _ in i.group.members)]
        st = f.stack
        if leases and (mixed or st is not None and (st.leases_in_debt or getattr(st.annual, "leases_in_debt", False))):
            inside = "-C7"
    ws["C6"] = f"={s(LT, debt)}" + (f"-{round(drawn, 0)}" if drawn else "") + inside
    if pension and sum(now(i) for i in BS if i.key in pension):
        ws["C8"] = f"={s(LT, pension)}"
        ws["C8"].number_format = MONEY
    else:
        MB._put(ws, "C8", round(latest("pension") or 0.0, 3), MONEY, blue=True)
    ws["C11"] = f"=IFERROR({q}F8*{q}F11*1000,0)"
    for r in (4, 5, 6, 9, 11, 13):
        ws[f"C{r}"].number_format = MONEY
    ws["E4"] = None
    ws["G4"], ws["H4"] = f"={q}{LT}{R['adj']}", f"={q}{LT}{R['adj']}"
    ws["I4"] = (f'=IFERROR({q}{LTM}{R["adj"]}+{q}{LTM}{R["cf_capex"]},"n.a.")' if f.ltm_ok else
                f"={q}{LT}{R['adj']}-{q}{LT}{R['capex']}")
    h3 = f.cols[-3:]
    MB.cap_table(ws, revolver=f"={q}{PROJ[0]}{R['rv_rate']}", debt=f"={q}{PROJ[0]}{R['ltd_rate']}",
                 cash=f"={q}{PROJ[0]}{R['cash_rate']}" if "cash_rate" in R else 0, leases=latest("fin_lease_rate"))
    m = dict(zip(["C", "D", "E", "F", "G", "H", "I", "J", "K"], h3 + [LTM] + PROJ))
    if not f.ltm_ok:
        del m["F"]
        for r in range(18, 79):                      # the template's own LTM formulas would point at wrong rows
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
    ws["F53"] = f"={q}{LTM}{fd}"
    if not f.ltm_ok:
        ws["F17"] = ws["F53"] = "not built"
    ws["F53"].number_format = "m/d/yy;@"
    own = "ebitda_fleet" in R                        # ratios on the company's own debt, interest and capex
    int_keys = [i.key for i in f.is_items if i.way == "debt_schedule" or (i.way == "fleet_interest" and not own)] or \
        ["int_line"]
    owed = [i.key for i in BS if i.tag == "debt"] if own else debt
    for oc, ic in m.items():
        ws[f"{oc}18"] = f"={q}{ic}{R['rev']}"
        ws[f"{oc}20"] = f"={q}{ic}{R['gp']}" if "gp" in R else None
        ws[f"{oc}21"] = f"=IFERROR({oc}20/{oc}18,0)" if "gp" in R else None
        ws[f"{oc}22"] = f"={q}{ic}{R['adj']}" if oc != "F" else "='Adjusted EBITDA'!F18"
        if getattr(f.b, "adjust", None) is not None and ic in f.cols[-2:]:        # the company's own, like the LTM beside them
            ws[f"{oc}22"] = f"='Adjusted EBITDA'!{'DE'[f.cols[-2:].index(ic)]}18"
        for r in (18, 20, 22):
            ws[f"{oc}{r}"].number_format = MONEY
        ws[f"{oc}25"] = f"={oc}22"
        hist_col = ic in f.cols                      # actual years: the cash flow is blank, so the 10-K's numbers
        cx_cell = f"-{q}{ic}{R['capex']}" if hist_col else f"{q}{ic}{R['cf_capex']}"
        ws[f"{oc}26"] = "=" + cx_cell
        ws[f"{oc}28"] = "=" + "+".join(f"{q}{ic}{R[k_]}" for k_ in int_keys)
        ws[f"{oc}29"] = f"={q}{ic}{R['cash_tax']}"
        wc = M["wc_rows"]
        if hist_col:
            pc = _prev(ic)
            moves = [f"{'-' if i.kind in ('ca', 'nca') else ''}({q}{ic}{R[i.key]}-{q}{pc}{R[i.key]})"
                     for i in f.bs_items if i.key in M["moves"] and i.key in R]
            ws[f"{oc}30"] = ("=" + "+".join(moves)) if moves else 0
        else:
            ws[f"{oc}30"] = ("=" + "+".join(f"{q}{ic}{R[x]}" for x in wc)) if wc and (ic != LTM or M["ago"]) else "n.a." if wc else 0
            if ws[f"{oc}30"].value == "n.a.":            # no balance sheet from a year earlier: unknown, not zero
                ws[f"{oc}30"].alignment = openpyxl.styles.Alignment(horizontal="right")
        ws[f"{oc}27"] = f"=SUM({oc}25:{oc}26)"
        cfo_v = f.b.hist.get("cfo", {}).get(ic) if hist_col else None
        cfo_cell = repr(round(cfo_v, 3)) if cfo_v is not None else f"{q}{ic}{R['cfo']}"
        cars = ""                                    # what the vehicles' own debt pays for
        if own and ic in PROJ and "cf_fdebt" in R:
            cars = f"+{q}{ic}{R['cf_fdebt']}"
        elif own and f.fleet_net.get(ic) is not None:
            cars = f"+({round(f.fleet_net[ic] + f.fleet_capex[ic], 3)})"
        ws[f"{oc}31"] = (f"=IFERROR({cfo_cell}-({oc}25+{oc}28+{oc}29+N({oc}30)){cars},0)")
        ws[f"{oc}32"] = f"=SUM({oc}27:{oc}31)"
        for r in range(25, 33):
            ws[f"{oc}{r}"].number_format = MONEY
        dsum = "(" + "+".join([f"{q}{ic}{R[x]}" for x in owed] + [f"{q}{ic}{R['rv']}"]) + ")"
        ebitda, intr, capex = f"{oc}25", f"-{oc}28", f"-{q}{ic}{R['capex_own']}" if "capex_own" in R else cx_cell
        cash_s = s(ic, cash)
        for r_, share in ((35, lien.get("first")), (36, lien.get("second"))):      # each past year's own mix; then today's, held
            if lien and hist_col:
                share = lien["past"][ic][r_ - 35]
            ok_ = share is not None
            ws[f"{oc}{r_}"] = (f"=IFERROR(({q}{ic}{R['rv']}+{round(share, 5)}*({dsum}-{q}{ic}{R['rv']}))/{ebitda},0)" if ok_
                               else "n.a.")
            ws[f"{oc}{r_}"].number_format = '0.00"x"'
            ws[f"{oc}{r_}"].alignment = openpyxl.styles.Alignment(horizontal="right")
        ws[f"{oc}37"] = f"=IFERROR({dsum}/{ebitda},0)"
        ws[f"{oc}39"] = f"=IFERROR(({dsum}-({cash_s}))/{ebitda},0)"
        ws[f"{oc}40"] = f"=IFERROR({oc}32/{dsum},0)"
        ws[f"{oc}42"] = f"=IFERROR({ebitda}/({intr}),0)"
        ws[f"{oc}43"] = f"=IFERROR(({ebitda}+{capex})/({intr}),0)"
        ws[f"{oc}45"] = f"=IFERROR(({s(ic, ca)})/({s(ic, cl)}),0)" if cl else None
        ws[f"{oc}46"] = f"=IFERROR(({s(ic, cash + ar)})/({s(ic, cl)}),0)" if cl else None
        cur_debt = s(ic, [i.key for i in BS if i.key in owed and i.kind != "ncl"])
        ws[f"{oc}48"] = f"=IFERROR(({oc}27+{oc}29+N({oc}30))/({intr}+{oc}50+{cur_debt}),0)"
        ws[f"{oc}49"] = f"=IFERROR({q}{ic}{R['ni']}/({intr}+{cur_debt}),0)"       # net income, as the template has it
        for r in (37, 39, 42, 43, 45, 46, 48, 49):
            ws[f"{oc}{r}"].number_format = '0.00"x"'
        ws[f"{oc}40"].number_format = PCT
        if oc == "F":                                # a figure the 10-Q didn't give: n.a., not zero, and so for what needs it
            ws["F27"], ws["F32"] = '=IFERROR(F25+F26,"n.a.")', '=IFERROR(F31+F27+F28+F29+N(F30),"n.a.")'
            for r in (31, 35, 36, 37, 39, 40, 42, 43, 45, 46, 48, 49):
                v = ws[f"F{r}"].value
                if isinstance(v, str) and v.startswith("=IFERROR(") and v.endswith(",0)"):
                    ws[f"F{r}"] = v[:-3] + ',"n.a.")'
            for r in list(range(26, 33)) + list(range(35, 50)):
                if ws[f"F{r}"].value is not None:
                    ws[f"F{r}"].alignment = openpyxl.styles.Alignment(horizontal="right")
        # balance sheet, in the template's groups
        other_ca = f"({s(ic, ca)})-({s(ic, cash + ar + inv)})"
        rows = {54: s(ic, cash), 55: s(ic, ar), 56: s(ic, inv), 57: other_ca, 58: s(ic, ppe),
                59: f"{q}{ic}{R['ta']}-({s(ic, ca)})-({s(ic, ppe)})", 60: f"{q}{ic}{R['ta']}",
                62: s(ic, ap), 63: f"({s(ic, cl)})-({s(ic, ap + defrev + [i.key for i in BS if i.tag in ('debt', 'fdebt') and i.kind != 'ncl'])})-{q}{ic}{R['rv']}",
                64: s(ic, defrev), 65: f"{q}{ic}{R['rv']}", 66: s(ic, debt),
                67: f"{q}{ic}{R['tl']}-({s(ic, cl)})-({s(ic, [i.key for i in BS if i.tag in ('debt', 'fdebt') and i.kind == 'ncl'])})",
                68: f"{q}{ic}{R['tl']}", 70: s(ic, common), 71: s(ic, re_), 72: s(ic, oci), 73: f"{q}{ic}{R['te']}"}
        if not cl:
            rows[63] = "0"
        for orow, expr in rows.items():
            ws[f"{oc}{orow}"] = "=" + expr
            ws[f"{oc}{orow}"].number_format = MONEY
        for orow, ks in ((64, defrev), (72, oci)):    # no line of its own on the balance sheet: inside another one
            if not ks:
                ws[f"{oc}{orow}"] = "n.a."
                ws[f"{oc}{orow}"].alignment = openpyxl.styles.Alignment(horizontal="right")
        for orow, key in ((75, "d_" + ar[0] if ar else None), (76, "d_" + inv[0] if inv else None),
                          (77, "d_" + ap[0] if ap else None), (78, "ccc" if "ccc" in R else None)):
            ws[f"{oc}{orow}"] = (f"={q}{ic}{R[key]}" if key and key in R and
                                 (ic in PROJ or ic in f.bs_cols | {LTM}) else None)
            ws[f"{oc}{orow}"].number_format = DAYS
            if ws[f"{oc}{orow}"].value is None:
                ws[f"{oc}{orow}"] = "n.a."
                ws[f"{oc}{orow}"].alignment = openpyxl.styles.Alignment(horizontal="right")
        ws[f"{oc}74"] = f"=ROUND({oc}60-{oc}68-{oc}73,0)"
        ws[f"{oc}74"].number_format = MONEY
        ws[f"{oc}74"].font = Font(name=ws[f"{oc}73"].font.name, size=ws[f"{oc}73"].font.size, italic=True)
    ws["B31"].comment = Comment("What is left of cash from operations after the lines above, so free cash flow is always cash from operations "
                                "less capex: restructuring and other one-time costs added back to EBITDA but paid in cash, other "
                                "income, and small items.", AUTHOR)
    ws["B31"].comment.width, ws["B31"].comment.height = 360, 110
    ws["B74"] = "Balance check"
    ws["B74"].font = Font(name=ws["B73"].font.name, size=ws["B73"].font.size, italic=True)
    if h3 and _prev(h3[0]) in f.cols:
        ws["C19"] = f"=IFERROR(C18/{q}{_prev(h3[0])}{R['rev']}-1,0)"
    if lien.get("note"):
        ws["B35"].comment = Comment(lien["note"], AUTHOR)
        ws["B35"].comment.width, ws["B35"].comment.height = 420, 130
    if "gp" not in R:
        ws["B20"] = "Gross Profit (n.a.: the 10-K shows no cost of sales)"
        for oc in m:
            for r_ in (20, 21):
                ws[f"{oc}{r_}"] = "n.a."
                ws[f"{oc}{r_}"].alignment = openpyxl.styles.Alignment(horizontal="right")
    ws["B50"] = "Lease payments (operating leases)"
    MB.readable_output(ws)
    lp = f.b.hist.get("lease_payments", {})
    last_lp = lp.get(LTM, lp.get(f.cols[-1]))
    for oc, ic in m.items():
        x = lp.get(ic) if ic in f.cols + [LTM] else last_lp
        if ic == LTM and x is None:                  # the 10-Q doesn't give it: the last full year's
            x = lp.get(f.cols[-1])
        MB._put(ws, f"{oc}50", round(x or 0.0, 3), MONEY, blue=True)
    ws["G19"] = "=IFERROR(G18/E18-1,0)"              # growth on the last full year, not on the LTM column beside it
    ws["G13"] = '=IF(N(C11)>0,IFERROR(C9/C13,0),"n.a.")'        # no share price: no value to compare the debt with


def _after_slowdown(f: Fitted, R: dict) -> dict:
    """The years added after the fifth when a slowdown reaches the fifth (engine/story.py)."""
    shares = [i for i in f.is_items if i.kind in ("cogs", "cost") and i.way == "pct_revenue" and "base_" + i.key in R]
    tot = sum(i.value for i in shares) or 1.0
    bbs = [-(v or 0.0) for v in f.b.assumptions["buybacks"].values]
    moved = {name for name, _ in f.b.story.days} if f.b.story else set()
    return story.after(
        f.b, [R["base_rev"]] + [R["g_" + i.key] for i in f.is_items if i.kind == "rev" and getattr(f, "rev_map", None) and "g_" + i.key in R], {R["base_" + i.key]: i.value / tot for i in shares},
        (R.get("base_capex", R["capex_pct"]), f._capex_base[4]),
        (R.get("base_bb", R["bb_pct"]), bbs[4] * story.times(f.b, "buybacks", 4), bbs[4]),
        [(R["d_" + i.key], _at(i, 4), next(m for n, m in f.b.story.days if n == i.name)) for i in f.bs_items
         if i.name in moved and "d_" + i.key in R])


def _explanations_tab(wb, f: Fitted, M: dict) -> None:
    ws = wb["Projection Explanations"]
    for rng in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(rng))
    for row in ws.iter_rows(min_row=3, max_row=max(ws.max_row, 3)):
        ws.row_dimensions[row[0].row].height = None
        for cell in row:                             # the template's shading and lines belong to its own rows, not to this company's
            cell.value, cell.fill, cell.border, cell.alignment = None, PatternFill(), Border(), Alignment()
            cell.font, cell.number_format = Font(name="Calibri", size=11), "General"
    ws.column_dimensions["B"].width = 52
    shade = PatternFill("solid", fgColor="FFDDEBF7")
    R = M["rows"]
    q = f"'{IN}'!"
    cols = ["C", "D", "E", "F", "G", "H"]
    in_cols = [f.cols[-1]] + PROJ
    fy = next(v for k_, v in R.items() if k_.startswith("fy"))
    b, A = f.b, f.b.assumptions
    if b.story is None:
        story.into(b, None)                          # no answers: the story is the app's own pick
    top = story.write(ws, 3, b, f, IN, PROJ, (fy, R["g_rev"], R["ebitda"], R["rev"]))
    ws[f"C{top}"] = "For Reference"
    for c, ic in zip(cols, in_cols):
        ws[f"{c}{top + 1}"] = f"={q}{ic}{fy}"
        ws[f"{c}{top + 1}"].font, ws[f"{c}{top + 1}"].border = Font(bold=True), Border(bottom=Side(style="thin"))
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
            rows.append((f"{i.name}: days at year end", "d_" + i.key, DAYS, i.why))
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
    for key, label, why in (("cf_oinv", "Other investing items", _other_investing(f)[1]),
                            ("cf_oth", "Other operating items", GOES_OUT), ("cf_ofin", "Other financing items", GOES_OUT)):
        if key in R and why:
            rows.append((label, key, MONEY, why))
    if "gw_add" in R and f.inputs.get("adds", ("", ""))[1]:
        rows.append(("Goodwill additions (acquisitions)", "gw_add", MONEY, f.inputs["adds"][1]))
    rows += [("Dividends % of net income", "payout", PCT, A["payout"].why),
             ("Repurchases % of net income", "bb_pct", PCT, A["buybacks"].why + story.note(b, "buybacks") + (
                 f". {b.last_year + 1} is at least the {-f.got.cf_ytd['buybacks'] / 1000:,.0f}mm already bought back"
                 if f.ltm_ok and (f.got.cf_ytd.get("buybacks") or 0.0) < -1000 else "")),
             ("Minimum cash", "min_cash", MONEY, A["min_cash"].why),
             ("Debt amortization % of debt", "ltd_am_pct", PCT, A["amortization"].why),
             ("Debt issuance / (retirement) % of debt", "ltd_iss_pct", PCT, A["issuance"].why),
             ("Current portion of debt % of debt", "ltd_cur_pct", PCT, A["current_portion"].why),
             ("Interest rate on debt", "ltd_rate", "0.00%",
              "each year's weighted rate of the " + ("debt in the table under the debt schedule" if f.debt_table else
              "bonds and loans in the 10-K's debt note") + ": bonds at their coupons until "
              "due, loans at SOFR plus their margin, debt that comes due at today's market yield"
              if f.debt.get("used") and not getattr(A["debt_rate"], "answered", False) else A["debt_rate"].why),
             ("SOFR", "sofr", "0.00%", b.sofr_why)]
    r = top + 2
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
        text = (text[0].upper() + text[1:] + ("" if text.endswith(".") else ".")) if text else ""
        ws[f"B{r}"].alignment = Alignment(wrap_text=True, vertical="center")
        ws[f"B{r + 1}"].alignment = Alignment(indent=1, vertical="center")
        story.box(ws, "C", "H", r + 1, r + 1, text, 98)
        for c in cols:
            ws[f"{c}{r + 1}"].fill = shade
        r += 3
    answers = getattr(b, "answers_explained", None) or []
    if answers:                                       # Projection building: every answer and its reason
        ws[f"B{r}"] = "PROJECTION BUILDING: THE TEAM'S ANSWERS"
        ws[f"B{r}"].font = Font(bold=True, underline="single")
        r += 2
        for section, question, answer, why in answers:
            story.box(ws, "B", "H", r, r, f"{section}: {question}", 145)
            ws[f"B{r}"].font = Font(bold=True)
            ws[f"B{r + 1}"] = "Answer"
            story.box(ws, "C", "H", r + 1, r + 1, answer or "", 98)
            ws[f"B{r + 2}"] = "Reason"
            story.box(ws, "C", "H", r + 2, r + 2, why or "", 98)
            r += 4
