"""Credit Wizard's schedules, inside the 'Financial model input' tab: they drive the exported model when the box on the Full Model
Export tab is ticked. Without it the model keeps the typical format's schedules (shares of revenue, of capex, of debt).

    add(wb, f, rows, M, years) -> (names of the schedules built, [why the others were not])

The recommended ways (engine/projection_ways.py) that need rows of their own:
- PP&E: what the company owns today wears out over its remaining life; each year's capex wears out over its useful life.
- Intangibles: the 10-K's own list of amortization to come, or last year's amount until nothing is left.
- Debt: every bond and loan on its own row until it is due or repaid, with what replaces it, and the interest on each.
- Dividends and shares: a dividend per share times the shares left after buybacks.

Each one's rows go right under the section of the model they feed, and only rows the model doesn't have yet: the section's own
beginning, end and total rows read them. The rows are first written on a tab of their own, then moved in (_fold), so every formula
that points at a row below follows it. An answer given in Projection Building is never replaced: PP&E, amortization and
dividends stay as they are, and the debt schedule is built around the answer.

Models exported before December 31, 2026 have these rows on a Schedules tab (TAB, ours)."""
from __future__ import annotations

import re
from copy import copy
from typing import Optional

from openpyxl.comments import Comment
from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import Token
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.utils import column_index_from_string, get_column_letter

from . import empty_rows, model_build as MB, story
from .projection_ways import _own_tab

IN, TAB, LTM = MB.IN, "Schedules", MB.LTM
OUT = "_cw"                                          # the tab the rows are first written on; it never leaves this module
MONEY, PCT, BLUE = MB.MONEY, MB.PCT, MB.BLUE
THIN, AUTHOR = Side(style="thin"), "Credit Wizard"
Q = f"'{IN}'!"
FIRST = column_index_from_string(MB.PROJ[0])
MARK = "CreditWizardSchedules"                       # a hidden name in the workbook: its schedules are Credit Wizard's
LIFE = (3.0, 40.0)                                   # a useful life outside this is a reading problem, not a fact


def ours(ws) -> bool:
    """Is this the tab older exports have (not a team's own tab of that name)?"""
    return ws.title == TAB and _own_tab(ws)


def built_in(wb) -> bool:
    """Is this a model Credit Wizard's schedules drive: in the model's own tab, or on the Schedules tab of older exports?"""
    return MARK in wb.defined_names or any(ours(ws) for ws in wb.worksheets)


def _next(c: str, by: int = 1) -> str:
    return get_column_letter(column_index_from_string(c) + by)


class Tab:
    """Rows written one after another, with a name for each so a formula can point at it."""

    def __init__(self, ws, hist: list, proj: list, fill):
        self.ws, self.hist, self.proj, self.fill = ws, hist, proj, fill
        self.r, self.at = 1, {}

    def put(self, cell: str, v, fmt="General", bold=False, italic=False, typed=False) -> None:
        if v is None:
            return
        x = self.ws[cell]
        x.value = round(v, 6) if isinstance(v, float) else v
        x.number_format = fmt
        x.font = Font(name="Calibri", size=11, bold=bold, italic=italic, color=BLUE if typed else "FF000000")
        if typed:
            x.fill = copy(self.fill)

    def row(self, key, label, hist=None, proj=None, fmt=MONEY, bold=False, indent=1, note="", top=False,
            typed=False, extra=None, italic=False) -> int:
        """hist, proj: a function (column, column before) -> formula or number. typed: the projected cells are inputs.
        extra: {column: (value, format)}, inputs of the row itself."""
        r = self.r
        if key:
            self.at[key] = r
        self.put(f"C{r}", label, bold=bold, italic=italic)
        c = self.ws[f"C{r}"]
        if not bold:
            c.alignment = Alignment(indent=indent)
        if note:
            cm = Comment(note, AUTHOR)
            cm.width, cm.height = 420, max(100, 18 * (len(note) // 60 + 2))
            c.comment = cm
        for cols, fn in ((self.hist, hist), (self.proj, proj)):
            for k in cols if fn else ():
                v = fn(k, _next(k, -1))
                self.put(f"{k}{r}", v, fmt, bold=bold, italic=italic,
                         typed=typed and cols is self.proj and not (isinstance(v, str) and v.startswith("=")))
        for k, (v, fm) in (extra or {}).items():
            self.put(f"{k}{r}", v, fm, typed=not (isinstance(v, str)))
        if top:
            for k in ["C", *self.hist, *self.proj]:
                self.ws[f"{k}{r}"].border = Border(top=THIN)
        self.r += 1
        return r

    def head(self, text: str) -> None:
        """A heading inside a section, underlined as the model's are."""
        self.put(f"C{self.r}", text)
        self.ws[f"C{self.r}"].font = Font(name="Calibri", size=11, underline="single")
        self.r += 1

    def section(self, title: str, how: str, fy: int) -> None:
        """A section of its own: title and years look like every other section's."""
        cols = ["C", *(get_column_letter(n) for n in range(4, column_index_from_string(self.proj[-1]) + 1))]
        self.put(f"C{self.r}", title, bold=True)
        note = Comment(how, AUTHOR)
        note.width, note.height = 420, 120
        self.ws[f"C{self.r}"].comment = note
        self.r += 1
        self.row(None, "Fiscal year  ", lambda c, p: f"={Q}{c}{fy}", lambda c, p: f"={Q}{c}{fy}", fmt="0\\A;[Red]0\\A", bold=True, indent=0)
        for k in self.proj:
            self.ws[f"{k}{self.r - 1}"].number_format = "0\\P_);\\(0\\P\\)"
        self.row(None, "Fiscal year end date", lambda c, p: f"={Q}{c}{fy + 1}", lambda c, p: f"={Q}{c}{fy + 1}", fmt="m/d/yy;@", italic=True, indent=0)
        for k in cols:
            self.ws[f"{k}{self.r - 3}"].border = Border(bottom=THIN)
            self.ws[f"{k}{self.r - 1}"].border = Border(bottom=THIN)

    def X(self, key: str, c: str, fixed: bool = False) -> str:
        return f"${c}${self.at[key]}" if fixed else f"{c}{self.at[key]}"


def _answered(b, *keys) -> bool:
    return any(getattr(b.assumptions.get(k), "answered", False) for k in keys)


def add(wb, f, M: dict, extra: int = 0) -> tuple:
    """M: the model's rows by name (M["rows"]) and places; both follow the rows put in. extra: projected years past the fifth, already
    in the model."""
    ws, b, R = wb[IN], f.b, M["rows"]
    hist = list(f.cols)
    proj = [get_column_letter(FIRST + n) for n in range(5 + extra)]
    fy = next(v for k, v in R.items() if k.startswith("fy"))
    out = wb.create_sheet(OUT)
    t = Tab(out, hist, proj, (M["sheet"].looks or {}).get("input") or PatternFill("solid", fgColor="FFDDEBF7"))
    done, kept, whys, blocks = [], [], {}, []
    for name, fn in (("PP&E and depreciation", _ppe), ("Intangible assets", _intangibles), ("Operating leases", _leases), ("Dividends and shares", _payouts),
                     ("Debt and interest", _debt)):
        top = t.r
        after, why = fn(t, f, ws, R, fy, whys)
        if after:
            done.append(name)
            blocks.append((after, top, t.r - 1))
        elif why:
            kept.append(f"{name}: {why}")
    if blocks:
        _fold(wb, f, t, M, blocks)
        wb.defined_names[MARK] = DefinedName(MARK, hidden=True, attr_text=f"'{IN}'!$C$1")
        _explain(wb, whys)
    del wb[OUT]
    return done, kept


def _fold(wb, f, t: Tab, M: dict, blocks: list) -> None:
    """The rows written so far move into the model. blocks: [(the model's row they go under, first, last)]."""
    ws, out = wb[IN], wb[OUT]
    new, said = empty_rows.make_room(wb, IN, {after: z - a + 1 for after, a, z in blocks})
    at = {r: new(after) + 1 + r - a for after, a, z in blocks for r in range(a, z + 1)}
    edge = t.hist[-1]

    def here(v):                                     # both tabs' references are now this tab's
        if not (isinstance(v, str) and v.startswith("=")):
            return v
        tok = Tokenizer(v)
        for x in tok.items:
            if x.type == Token.OPERAND and x.subtype == Token.RANGE:
                sheet, bang, cells = x.value.rpartition("!")
                if sheet.strip("'") == IN:
                    x.value = cells
                elif sheet == OUT or not bang and inside:
                    x.value = re.sub(r"(\d+)", lambda m: str(at[int(m[1])]), cells)
        return "=" + "".join(x.value for x in tok.items)

    inside = False
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and OUT + "!" in c.value:
                c.value = here(c.value)
    inside = True
    for after, a, z in blocks:
        for r in range(a, z + 1):
            for col in range(3, out.max_column + 1):
                src, dst = out.cell(r, col), ws.cell(at[r], col)
                dst.value = here(src.value)
                if src.has_style:
                    dst.number_format, dst.font, dst.fill = src.number_format, copy(src.font), copy(src.fill)
                    dst.alignment, dst.border = copy(src.alignment), copy(src.border)
                if src.comment is not None:
                    cm = Comment(src.comment.text, AUTHOR)
                    cm.width, cm.height = src.comment.width, src.comment.height
                    dst.comment = cm
            x = ws[f"{edge}{at[r]}"]
            x.border = Border(right=THIN, top=copy(x.border.top), bottom=copy(x.border.bottom))
    R = M["rows"]
    for k in list(R):
        R[k] = new(R[k])
    names = {r: k for k, r in t.at.items()}
    for r, n in at.items():                          # an input that is zero to start is still a line of the schedule
        R["cw_" + names.get(r, str(r))] = n
    for k in ("sens_title", "case_best", "case_weak", "sens_g", "sens_c"):
        if k in M:
            M[k] = new(M[k])
    f.judgment = [tuple(said(x) if isinstance(x, str) else x for x in j) if isinstance(j, tuple) else said(j) if isinstance(j, str) else j
                  for j in f.judgment]


def _link(ws, row: int, cols: list, fn) -> None:
    """A projected row of the model, turned from an input into a formula: black on white, as every formula is."""
    for c in cols:
        x = ws[f"{c}{row}"]
        x.value = fn(c, _next(c, -1))
        x.font = Font(name="Calibri", size=11, bold=x.font.bold, italic=x.font.italic, color="FF000000")
        x.fill = PatternFill()


def _explain(wb, whys: dict) -> None:
    ex = wb["Projection Explanations"]
    for r in range(5, ex.max_row + 1):
        if ex[f"B{r}"].value in whys:
            story.box(ex, "C", "H", r + 1, r + 1, whys[ex[f"B{r}"].value], 98)


# ------------------------------------------------------------------------------------------------ PP&E
def _ppe(t: Tab, f, ws, R, fy, whys) -> tuple:
    b, last = f.b, f.cols[-1]
    if f.net_capex:
        return 0, "the company buys and sells its fleet every year, so depreciation stays a share of the fleet it owns."
    if _answered(b, "dep_capex"):
        return 0, "you answered depreciation in Projection Building."
    own = sum(i.hist.get(last, 0.0) for i in f.bs_items if i.tag == "ppe")
    dep = -(ws[f"{last}{R['dep']}"].value or 0.0)
    if own <= 0 or dep <= 0:
        return 0, "the 10-K gives no property or no depreciation."
    left = min(max(2 * own / dep, LIFE[0]), 2 * LIFE[1])
    gross = _gross(f)
    life = gross / dep if gross and gross > own else None
    given = life is not None and LIFE[0] <= life <= min(LIFE[1], left)
    #        longer than that: worn-out assets still in use are in the gross number but no longer depreciate (DaVita)
    life = round(life if given else min(max(left, LIFE[0]), LIFE[1]), 1)
    t.r += 1
    t.head("Depreciation, by when the money was spent")
    t.row("life", "Useful life of new spending (years)", fmt="0.0", extra={"D": (life, "0.0")}, note=(
        f"Property before depreciation, {gross / 1000:,.0f}mm, divided by {b.last_year}'s depreciation, {dep / 1000:,.0f}mm: how "
        "many years an average asset lasts." if given else
        "Net property divided by the year's depreciation, times two: assets are taken to be half worn out. " + (
            "Property before depreciation would give longer, but it still holds old assets that no longer depreciate."
            if gross and gross > own else "The 10-K's data doesn't give property before depreciation.")) + " Type over it if the 10-K's accounting policies say otherwise.")
    t.row("left", "Years until today's property is fully worn out", extra={"D": (
        f"=MAX(1,2*{Q}{last}{R['ppe_end']}/-{Q}{last}{R['dep']})", "0.0")}, note=(
        "Net property divided by last year's depreciation, times two. Old assets drop out a few at a time, so their "
        "depreciation falls evenly to zero, and by then exactly today's net property has been written off."))
    n = lambda c: f"({Q}{c}${fy}-{Q}${last}${fy})"
    gone = lambda k: f"MAX(0,1-{k}/$D${t.at['left']})^2"
    a = t.row("old", f"On property owned at the end of {b.last_year}", None,
              lambda c, p: f"={Q}${last}${R['ppe_end']}*({gone(f'({n(c)}-1)')}-{gone(n(c))})")
    for k, v in enumerate(t.proj):
        t.row(None, f"On {b.last_year + 1 + k}'s capex", None,
              lambda c, p, v=v, k=k: None if t.proj.index(c) < k else
              f"={Q}{v}${R['capex']}*(MIN(1,({n(c)}-{n(v)}+0.5)/$D${t.at['life']})-MIN(1,MAX(0,{n(c)}-{n(v)}-0.5)/$D${t.at['life']}))")
    z = t.r - 1
    _link(ws, R["dep"], t.proj, lambda c, p: f"=-MIN(SUM({OUT}!{c}{a}:{c}{z}),{c}{R['ppe_beg']}+{c}{R['capex']}" + (
        f"+{c}{R['ppe_sold']}" if "ppe_sold" in R else "") + ")")
    _link(ws, R["dep_pct"], t.proj, lambda c, p: f"=IFERROR(-{c}{R['dep']}/{c}{R['capex']},0)")
    whys["PP&E depreciation % of capex"] = (
        f"From the PP&E schedule in Financial model input: property owned today wears out over about {left:.0f} more years, and new "
        f"spending over {life:.0f} years. The % shown is the result, not an input.")
    return R["capex_pct"], None


def _gross(f) -> Optional[float]:
    """Property before accumulated depreciation, $000s: from the balance sheet's own lines, or the property note."""
    last = f.cols[-1]
    items = [(i, i.hist.get(last, 0.0)) for i in f.bs_items if i.tag == "ppe"]
    if any(v < 0 for _, v in items):
        return sum(v for _, v in items if v > 0)
    return (f.b.hist.get("ppe_gross") or {}).get(last)


# ------------------------------------------------------------------------------------------------ intangibles
def _intangibles(t: Tab, f, ws, R, fy, whys) -> tuple:
    b, last = f.b, f.cols[-1]
    if "in_beg" not in R or "amort_pct" not in R:
        return 0, ""                                 # no intangible assets: nothing to say
    if _answered(b, "other_da"):
        return 0, "you answered amortization in Projection Building."
    if f.deal or f.win_share or any((getattr(b, "deals", None) or {}).values()):
        return 0, "purchases still to come add to them, so amortization stays a share of revenue."
    now = ws[f"{last}{R['amort']}"].value or 0.0
    if now <= 0:
        return 0, ""
    usual = sorted(x for x in (ws[f"{c}{R['amort']}"].value or 0.0 for c in f.cols[-3:]) if x > 0)
    usual = usual[(len(usual) - 1) // 2]             # the middle of three years: Coty's last one was far above the others
    own = list(getattr(b, "amortize", None) or [])
    own = own if len(own) == 5 and None not in own and 0.5 <= own[0] / now <= 1.5 else None
    t.row("plan", "Amortization expected", None,
          lambda c, p: round((own[min(t.proj.index(c), 4)] if own else usual), 0), typed=True,
          note="From the 10-K's table of amortization in each of the next five years; later years keep the fifth." if own else
          "The middle of the last three years, until nothing is left. The 10-K's data gives no list of its own.")
    _link(ws, R["amort"], t.proj, lambda c, p: f"=MIN({c}{R['in_beg']},{OUT}!{c}{t.at['plan']})")
    _link(ws, R["amort_pct"], t.proj, lambda c, p: f"=IFERROR({c}{R['amort']}/{c}{R['rev']},0)")
    whys["Amortization % of revenue"] = ("From the intangible assets schedule in Financial model input: " + (
        "the 10-K's own amortization to come" if own else "the middle of the last three years' amount until nothing is left") +
        ". The % shown is the result, not an input.")
    return R["in_end"], None


# ------------------------------------------------------------------------------------------------ operating leases
def _leases(t: Tab, f, ws, R, fy, whys) -> tuple:
    """New leases add to what is owed and the year's payments take it down; the right-of-use asset keeps its share of what is owed."""
    from .model_fit import OP_LEASE
    its = [i for i in f.bs_items if OP_LEASE.search(i.name) and i.key in R and i.way in ("grow_revenue", "flat", "pct_revenue", "grow_rate")]
    asset = [i for i in its if i.kind in ("ca", "nca")]
    owed = [i for i in its if i.kind not in ("ca", "nca", "eq")]
    if not asset or not owed:
        return 0, ""
    if any(getattr(i, "answered", False) for i in its):
        return 0, "you answered the lease lines in Projection Building."
    new, rev = f.b.hist.get("new_leases", {}), f.b.hist["revenue"]
    bal = {c: sum(i.hist.get(c) or 0.0 for i in owed) for c in f.cols}
    had = {c: sum(i.hist.get(c) or 0.0 for i in asset) for c in f.cols}
    shares = [new[c] / rev[c] for c in f.cols if new.get(c) and rev.get(c)][-3:]
    rates = [(bal[p] + new[c] - bal[c]) / bal[p] for p, c in zip(f.cols, f.cols[1:]) if new.get(c) and bal[p]]
    rates = [x for x in rates if 0.05 < x < 0.8][-3:]       # (leases that came with a business bought are no payments)
    last = f.cols[-1]
    if len(shares) < 2 or len(rates) < 2 or not bal[last] or not had[last]:
        return 0, "the 10-K's data doesn't give the leases signed each year, so they grow with revenue."
    mid = lambda xs: sorted(xs)[len(xs) // 2] if len(xs) % 2 else sum(xs) / 2      # noqa: E731
    share, rate = round(mid(shares), 5), round(mid(rates), 4)
    sums = lambda c, xs: "+".join(f"{Q}{c}{R[i.key]}" for i in xs)      # noqa: E731
    t.r += 1
    t.section("OPERATING LEASES", "Offices and equipment rented. New leases add to what is owed and the year's payments take it down, each at its "
              "middle year of the last three.", fy)
    t.row("ol_beg", "Operating lease liabilities: beginning of period", lambda c, p: f"={sums(p, owed)}" if p in t.hist else None,
          lambda c, p: f"={sums(p, owed)}")
    r = t.r
    t.row("ol_new", "Plus: New leases and renewals", lambda c, p: new.get(c), lambda c, p: f"={c}{r + 4}*{Q}{c}{R['rev']}")
    t.row("ol_paid", "Less: Paid down (and leases ended early)", lambda c, p: f"={c}{r + 2}-{c}{r - 1}-{c}{r}" if p in t.hist and new.get(c) else None,
          lambda c, p: f"=-{c}{r + 5}*{c}{r - 1}")
    t.row("ol_end", "Operating lease liabilities: end of period", lambda c, p: f"={sums(c, owed)}", lambda c, p: f"=SUM({c}{r - 1}:{c}{r + 1})",
          bold=True, top=True)
    t.r += 1
    t.row("ol_share", "New leases % of revenue", lambda c, p: f"={c}{r}/{Q}{c}{R['rev']}" if new.get(c) else None, lambda c, p: share, fmt="0.00%",
          typed=True, note="The middle of the last three years the 10-K gives.")
    t.row("ol_rate", "Paid down % of the beginning balance", lambda c, p: f"=-{c}{r + 1}/{c}{r - 1}" if p in t.hist and new.get(c) else None,
          lambda c, p: rate, fmt=PCT, typed=True, note="The middle of the last three years. Years when leases came with a business bought are left out.")
    assert (t.at["ol_end"], t.at["ol_share"], t.at["ol_rate"]) == (r + 2, r + 4, r + 5)
    for xs, whole in ((owed, bal[last]), (asset, bal[last])):
        for i in xs:
            _link(ws, R[i.key], t.proj, lambda c, p, w=round((i.hist.get(last) or 0.0) / whole, 6): f"={OUT}!{c}{r + 2}*{w}")
            if "v_" + i.key in R:                    # the growth or share of revenue it had of its own is now a result
                _link(ws, R["v_" + i.key], t.proj, lambda c, p, i=i: (f"=IFERROR({c}{R[i.key]}/{p}{R[i.key]}-1,0)" if i.way == "grow_rate" else
                                                                      f"=IFERROR({c}{R[i.key]}/{c}{R['rev']},0)"))
            whys[i.name] = (f"From the operating leases schedule in Financial model input: new leases of {share:.2%} of revenue a year, less {rate:.0%} of "
                            f"what was owed paid down, both the middle of recent years. This line keeps its {f.b.last_year} proportion to what is owed.")
    dts = [v for k, v in R.items() if k.startswith("dt_")]
    return max(dts) if dts else R["payout"], None


# ------------------------------------------------------------------------------------------------ debt
TERM_LOAN = re.compile(r"term (loan|facility|a\b|b\b)|tl[ab]\b", re.I)


def term_payment(b, d: dict) -> tuple:
    """(places of the term loans in the list, what they must pay off together each year), or ([], 0.0) when the filings don't show it.
    The yearly amount is the 10-K's own (model_build.installment); more than 10% of the loans a year is not their payment."""
    loans = [k for k, i in enumerate(d["instruments"]) if i.floating and TERM_LOAN.search(i.name) and i.amount > 0]
    pay, owed = getattr(b, "installment", 0.0) or 0.0, sum(d["instruments"][k].amount for k in loans)
    return (loans, round(pay, 0)) if loans and 0 < pay <= 0.10 * owed else ([], 0.0)


def _debt(t: Tab, f, ws, R, fy, whys) -> tuple:
    """With no answer about debt, what comes due is refinanced and the model's debt and interest follow the list. When you answered how
    debt changes, your total stays and the list shows what is repaid: what replaced other debt first, then loans (they can be repaid
    at any time), then the bond due next. When you answered the rate, it stays and the list's own interest is there to compare."""
    from .model_fit import refinanced, uses_revolver
    b, d = f.b, f.debt or {}
    if not d.get("used") or "dn_0" not in R:
        return 0, "the bonds and loans in the 10-K's data don't add up to the balance sheet's debt."
    net, deals = list(getattr(b, "debt_net", None) or []), getattr(b, "debt_deals", None) or {}
    if _answered(b, "current_portion", "amortization") or _answered(b, "issuance") and not net and not deals:
        return 0, "you answered debt in Projection Building."
    path = _answered(b, "issuance") or any(net) or any(deals.values())
    rated = _answered(b, "debt_rate")
    ins, first, last = d["instruments"], t.proj[0], f.cols[-1]
    a0, z0 = R["dn_0"], R[f"dn_{len(ins) - 1}"]
    early = 1 <= int(str(d["year_end"])[5:7] or 12) <= 4 and int(str(d["year_end"])[8:10] or 31) > 7
    t.r += 1
    t.section("DEBT SCHEDULE", f"Every bond and loan at {d['fiscal_end']} until it is due, what replaces it, and its interest. The list, its "
              "rates and due years are in the table above." + (
                  " The total is what you answered in Projection Building; repayments go to debt that replaced other debt first, then to loans, "
                  "which can be repaid at any time, then to the bond due next." if path else ""), fy)
    Y = lambda c: f"{Q}{c}${fy}"
    habit = uses_revolver(f)
    cash = [i.key for i in f.bs_items if i.tag == "cash"]
    spare = lambda c: "MAX(0," + ("+".join(f"{Q}{_next(c, -1)}{R[k]}" for k in cash) or "0") + f"-{Q}{c}{R['min_cash']})"     # cash above the minimum as the year starts
    t.head("Balance at year end")
    a = t.r
    amt = lambda k: f"{Q}$D${a0 + k}"
    due = lambda k: f"{Q}$G${a0 + k}"
    before = lambda k, c, p: amt(k) if c == first else f"{p}{a + k}"
    span = lambda c, p, k: f"{Q}$D${a0}:$D${a0 + k}" if c == first else f"{p}{a}:{p}{a + k}"     # the first k+1 balances a year before
    still = lambda c, p, k: (f"(SUM({span(c, p, k)})-SUMIF({Q}$G${a0}:$G${a0 + k},\"<=\"&({Y(c)}{'-1' if early else ''}),{span(c, p, k)}))")
    z, other = a + len(ins) - 1, a + len(ins)
    if path:                                         # rows: the list, other, new, total, due within a year, blank, the change, deals, due, early
        repaid = other + 8
        for k, i in enumerate(ins):
            left = lambda c, p, k=k: f"{c}{repaid}" if k == 0 else f"MAX(0,{c}{repaid}-{still(c, p, k - 1)})"
            t.row(None, i.name, None, lambda c, p, k=k, left=left:
                  f"=IF(AND(ISNUMBER({due(k)}),{due(k)}{'+1' if early else ''}<={Y(c)}),0,MAX(0,{before(k, c, p)}-{left(c, p)}))")
    else:
        loans, pay = term_payment(b, d)              # the payments' row is below: the list, other, new, total, due within a year, blank, here
        pay_row = other + 5
        part = lambda c, k: f"{c}{pay_row}" + (f"*{amt(k)}/({'+'.join(amt(j) for j in loans)})" if len(loans) > 1 else "")
        for k, i in enumerate(ins):
            left = (lambda c, p, k=k: f"MAX(0,{before(k, c, p)}-{part(c, k)})") if k in loans else (lambda c, p, k=k: amt(k))
            t.row(None, i.name, None, lambda c, p, k=k, left=left: f"=IF(AND(ISNUMBER({due(k)}),{due(k)}{'+1' if early else ''}<={Y(c)}),0,{left(c, p)})")
    listed, whole = d["total"], d["debt_bs"]
    t.row("other", "Other debt, less fees and discounts not yet written off", None,
          lambda c, p: round(whole - listed, 0) if c == first else f"={p}{t.r}", typed=True,
          note="The balance sheet's debt less the bonds and loans listed. Held flat.")
    if path:
        start = f"{Q}${get_column_letter(15 + len(t.proj) - 5)}${R['debt_total']}" if getattr(b, "debt_start", 1.0) != 1.0 else f"{Q}{last}{R['debt_total']}"
        total = other + 2
        was_ = lambda c: start if c == first else _next(c, -1) + str(total)
        goal = lambda c: f"({was_(c)}*(1+{c}{total + 3})+{c}{total + 4})" if habit or any(deals.values()) else (
            f"(MAX({was_(c)}*(1+{c}{total + 3}),{was_(c)}-{spare(c)})+{c}{total + 4})")
        t.row("new", "New notes that refinance what came due", None,
              lambda c, p: f"=MAX(0,{goal(c)}-{still(c, p, len(ins) - 1)}-{c}{t.at['other']})")
        t.row("total", "Total debt", lambda c, p: f"={Q}{c}{R['debt_total']}", lambda c, p: f"=SUM({c}{a}:{c}{t.at['new']})", bold=True, top=True, indent=0)
        t.row("cur", "of which due within a year", lambda c, p: f"={Q}{c}{R['ltd_cur']}",
              lambda c, p: f"=SUMIF({Q}$G${a0}:$G${z0},{Y(c)}{'' if early else '+1'},{c}{a}:{c}{z})", indent=2)
        t.r += 1
        at = lambda c: t.proj.index(c)
        t.row("net", "Change in total debt in the year (your answer)", None, lambda c, p: float(net[at(c)] or 0.0) if at(c) < len(net) else 0.0,
              fmt=PCT, typed=True, note="From Projection Building" + (
                  f"; the first year starts from the {b.ltm_end} balance sheet" if getattr(b, "debt_start", 1.0) != 1.0 else "") + ". No change in the years after.")
        t.row("deals", "Debt added or repaid with the deals you answered", None, lambda c, p: float(deals.get(at(c)) or 0.0), typed=True)
        t.row("due", "Came due in the year", None, lambda c, p: f"=SUM({span(c, p, len(ins) - 1)})-{still(c, p, len(ins) - 1)}")
        t.row("repaid", "Repaid early", None, lambda c, p: f"=MAX(0,{still(c, p, len(ins) - 1)}+{c}{t.at['other']}-{goal(c)})",
              note="What has to be repaid before it is due for total debt to be what you answered.")
        assert (t.at["total"], t.at["repaid"]) == (total, repaid)
        t.row("issued", "New notes issued in the year", None, lambda c, p: f"=MAX(0,{c}{t.at['new']}" + (f"-{p}{t.at['new']})" if c != first else ")"))
    else:
        t.row("new", "New notes that refinance what came due", None, lambda c, p: "=0")
        t.row("total", "Total debt", lambda c, p: f"={Q}{c}{R['debt_total']}", lambda c, p: f"=SUM({c}{a}:{c}{t.at['new']})", bold=True,
              top=True, indent=0)
        t.row("cur", "of which due within a year", lambda c, p: f"={Q}{c}{R['ltd_cur']}",
              lambda c, p: f"=SUMIF({Q}$G${a0}:$G${z0},{Y(c)}{'' if early else '+1'}," + (
                  f"{c}{a}:{c}{z})" if loans else f"{Q}$D${a0}:$D${z0})") + "".join(     # and next year's payment on the loans not due then
                  f"+IF(AND(ISNUMBER({due(k)}),{due(k)}<={Y(c)}{'' if early else '+1'}),0,MIN({c}{a + k},{part(_next(c, 1) if c != t.proj[-1] else c, k)}))"
                  for k in loans), indent=2)
        t.r += 1
        if loans:
            from .model_build import quarters_out
            out = quarters_out(b) if d.get("form") == "10-Q" else 0
            t.row("pay", "Required yearly payment on the term loan" + ("s" if len(loans) > 1 else ""), None,
                  lambda c, p: round(pay * (4 - out) / 4, 0) if c == first else pay, typed=True,
                  note="What the 10-K shows is paid off every year before the loan is due. It counts as debt that came due, so the share refinanced "
                       "below covers it too." + (f" {b.last_year + 1}: only the quarters after the 10-Q." if out else "") + " Zero leaves the loan whole.")
            assert t.at["pay"] == pay_row
        t.row("due", "Came due in the year", None, lambda c, p: f"=SUM({p}{a}:{p}{z})-SUM({c}{a}:{c}{z})" if c != first else
              f"=SUM({Q}$D${a0}:$D${z0})-SUM({c}{a}:{c}{z})")
        again, how = refinanced(f)
        t.row("share", "Share refinanced (the rest is repaid in cash)", None, lambda c, p: again, fmt=PCT, typed=True, indent=2,
              note=how + " Lower it to have the company repay more out of cash" + (
                  ", or out of the revolver when cash runs short." if habit else "; what its cash can't cover is refinanced anyway."))
        was, start = sum(i.hist.get(last, 0.0) for i in f.bs_items if i.tag == "debt"), getattr(b, "debt_start", 1.0)
        since = round(start * was - whole, 0) if start != 1.0 else 0.0
        t.row("extra", "New borrowing on top (or repayment, as a minus)", None, lambda c, p: since if c == first else 0.0, typed=True,
              note=f"The debt on the {b.ltm_end} balance sheet less the list above: borrowed or repaid since." if since else "")
        for c in t.proj:
            p = _next(c, -1)
            t.put(f"{c}{t.at['new']}", "=" + (f"{p}{t.at['new']}+" if c != first else "") +
                  (f"{c}{t.at['due']}*{c}{t.at['share']}" if habit else
                                 f"MAX({c}{t.at['due']}*{c}{t.at['share']},{c}{t.at['due']}-{spare(c)})") + f"+{c}{t.at['extra']}", MONEY)
        t.row("issued", "New notes issued in the year", None, lambda c, p: f"={c}{t.at['new']}" + (f"-{p}{t.at['new']}" if c != first else ""))
    refi, kinds = f"{Q}$F${R['dn_refi']}", {"Secured": "dn_refi_sec", "Loan": "dn_refi_loan"}
    kinds = {k: v for k, v in kinds.items() if v in R}
    if kinds:                                        # what came due so far, each kind replaced at its own rate
        was_due = lambda c, k: (f"SUMIFS({Q}$D${a0}:$D${z0},{Q}$G${a0}:$G${z0},\"<=\"&({Y(c)}{'-1' if early else ''})," +
                                f"{Q}$H${a0}:$H${z0},\"{k}\")")
        price = lambda c, k: f"{Q}$F${R[kinds[k]]}" if k == "Secured" else f"({Q}{c}${R['sofr']}+{Q}$F${R[kinds[k]]})"
        every = ["Unsecured", *kinds]
        t.row("new_rate", "Rate on the new debt", None, lambda c, p: "=IFERROR((" + "+".join(
            f"{was_due(c, k)}*{refi if k == 'Unsecured' else price(c, k)}" for k in every) + ")/(" + "+".join(
            was_due(c, k) for k in every) + f"),{refi})", fmt="0.00%", indent=2,
            note="What came due so far, each part at the refinancing rate of its kind in the table above: unsecured notes, secured notes, "
                 "or SOFR plus the margin for loans.")
    t.r += 1
    t.head("Interest for the year")
    ia = t.r
    for k, i in enumerate(ins):
        t.row(None, i.name, None, lambda c, p, k=k: f"=({before(k, c, p)}+{c}{a + k})/2*IF({Q}$E${a0 + k}=\"Fixed\",{Q}$F${a0 + k},"
                                                    f"{Q}{c}${R['sofr']}+{Q}$F${a0 + k})")
    t.row("i_new", "New notes that refinance what came due", None,
          lambda c, p: f"=({p + str(t.at['new']) if c != first else '0'}+{c}{t.at['new']})/2*" +
          (f"{c}{t.at['new_rate']}" if kinds else refi),
          note="At the rate on the new debt above." if kinds else "At the refinancing yield in the table above.")
    iz = t.r - 1
    t.row("i_other", "Other debt", None, lambda c, p:
          f"=MAX(0,{c}{t.at['other']})*IFERROR(SUM({c}{ia}:{c}{iz})/(({'SUM(' + Q + '$D$' + str(a0) + ':$D$' + str(z0) + ')' if c == first else f'SUM({p}{a}:{p}{z})+{p}' + str(t.at['new'])}"
          f"+SUM({c}{a}:{c}{z})+{c}{t.at['new']})/2),0)", note="At the average rate of the debt above.")
    t.row("int", "Interest on debt at its own rates" if rated else "Interest on debt (without the revolver)",
          None if rated else lambda c, p: f"={Q}{c}{R['ltd_int']}",
          lambda c, p: f"=SUM({c}{ia}:{c}{t.at['i_other']})", bold=True, top=True, indent=0,
          note="To compare: the model's interest uses the rate you answered in Projection Building." if rated else "")
    held = lambda c, p: f"AVERAGE({Q}{p}{R['debt_total']},{Q}{c}{R['debt_total']})"
    t.row("avg", "Average rate", None, lambda c, p: f"=IFERROR({c}{t.at['int']}/{held(c, p)},0)", fmt="0.00%")
    if rated:
        t.row("gap", "Interest in the model less this", None, lambda c, p: f"={Q}{c}{R['ltd_int']}-{c}{t.at['int']}",
              note="Below zero: the rate you answered is lower than what these bonds and loans cost.")
    src = "10-Q" if d.get("form") == "10-Q" else "10-K"
    _link(ws, R["ltd_cur"], t.proj, lambda c, p: f"=MIN({c}{R['ltd_beg']}+{c}{R['ltd_iss']},{OUT}!{c}{t.at['cur']})")
    _link(ws, R["ltd_iss"], t.proj, lambda c, p: f"={OUT}!{c}{t.at['total']}-{c}{R['ltd_beg']}")
    _link(ws, R["ltd_cur_pct"], t.proj, lambda c, p: f"=IFERROR({c}{R['ltd_cur']}/{c}{R['ltd_beg']},0)")
    _link(ws, R["ltd_iss_pct"], t.proj, lambda c, p: f"=IFERROR({c}{R['ltd_iss']}/{c}{R['ltd_beg']},0)")
    _link(ws, R["ltd_am_pct"], t.proj, lambda c, p: 0)
    whys["Current portion of debt % of debt"] = (
        "From the debt schedule in Financial model input: the bonds and loans due in the following year. The % shown is the "
        "result, not an input.")
    if not path:
        whys["Debt issuance / (retirement) % of debt"] = (
            f"From the debt schedule in Financial model input: each bond and loan in the latest {src} is refinanced when it comes due, as "
            "much of it as 'Share refinanced' says ({refinanced(f)[0]:.0%} to start: {refinanced(f)[1]}) The % shown is the result, not an input.")
    if not rated:
        step = get_column_letter(column_index_from_string("P") + len(t.proj) - 5)
        base = lambda c, p: f"{c}{R['debt_total']}" if f.deal > 0 and c == first else f"AVERAGE({p}{R['debt_total']},{c}{R['debt_total']})"
        _link(ws, R["ltd_rate"], t.proj, lambda c, p: f"=IFERROR({OUT}!{c}{t.at['int']}/{base(c, p)},0)+${step}{R['ltd_rate']}")
        whys["Interest rate on debt"] = ("From the debt schedule in Financial model input: the interest on every bond and loan, divided "
                                         "by the year's average debt.")
    return max(v for k, v in R.items() if k.startswith("dn_refi")) + 1, None


def _changed(f) -> bool:
    from .model_fit import _grew_since
    return bool(_grew_since(f, f.cols[-1]))


# ------------------------------------------------------------------------------------------------ dividends and shares
def _payouts(t: Tab, f, ws, R, fy, whys) -> tuple:
    b, first = f.b, t.proj[0]
    if _answered(b, "payout"):
        return 0, "you answered dividends in Projection Building."
    if not b.shares_mm:
        return 0, "the number of shares isn't in the 10-K's data."
    dv = {c: -(v or 0.0) for c, v in (b.hist.get("dividends") or {}).items()}
    recent = [dv.get(c, 0.0) for c in f.cols[-3:]]
    paid = dv[LTM] if dv.get(LTM) is not None and f.ltm_ok else recent[-1]
    if not b.assumptions["payout"].values[0] and not getattr(b, "steady_dividend", False):
        paid = 0.0                                   # none, or stopped
    normal = sorted(x for x in recent if x > 0)
    if normal and len(normal) == 3 and paid > 1.5 * normal[1]:
        paid = normal[1]                             # a one-time dividend isn't a habit
    if not paid and not any((b.hist.get("buybacks") or {}).get(c) for c in f.cols[-3:]):
        return 0, ""                                 # nothing paid out: nothing to schedule
    per = paid / 1000.0 / b.shares_mm
    t.r += 1
    t.section("DIVIDENDS AND SHARES" if paid else "SHARES", "The dividend is paid per share whether or not the year is good, on the shares "
              "left after buybacks." if paid else "The shares left after buybacks. The company pays no regular dividend.", fy)
    t.row("price", "Share price paid", None, lambda c, p: f"={Q}$F$8" if c == first else f"={p}{t.r}", fmt="0.00",
          note="Today's price from cell F8, held flat. With no price there, the number of shares stays the same.")
    t.row("sh_beg", "Shares at the beginning of the year (millions)", None,
          lambda c, p: f"={Q}$F$11" if c == first else f"={p}{t.r + 2}", fmt="#,##0.0")
    t.row("sh_out", "Less: Shares bought back (millions)", None,
          lambda c, p: f"=IF(N({c}{t.at['price']})>0,-MIN({c}{t.at['sh_beg']}*0.5,{Q}{c}{R['bb_total']}/1000/{c}{t.at['price']}),0)",
          fmt="#,##0.0;\\(#,##0.0\\);0.0")
    t.row("sh_end", "Shares at the end of the year (millions)", None,
          lambda c, p: f"={c}{t.at['sh_beg']}+{c}{t.at['sh_out']}", fmt="#,##0.0", bold=True, top=True, indent=0)
    where = R["sh_tax"] if "sh_tax" in R else R["bb_plan"] if "bb_plan" in R else R["bb_pct"]
    if not paid:
        whys["Dividends % of net income"] = "None: the company pays no regular dividend."
        return where, None
    t.r += 1
    steady = getattr(b, "steady_dividend", False)
    t.row("g_dps", "Growth in the dividend per share", None,
          (lambda c, p: f"=MAX(0,{Q}{c}{R['g_rev']})") if steady else (lambda c, p: 0.0), fmt=PCT, typed=not steady,
          note="With revenue: the company pays out more than it earns, as a REIT or a pipeline company often does." if steady else
          "Flat to start. Type the growth management has announced.")
    t.row("dps", "Dividend per share ($ a year)", None,
          lambda c, p: (f"=$H{t.r}" if c == first else f"={p}{t.r}") + f"*(1+{c}{t.at['g_dps']})", fmt="0.00", extra={"H": (round(per, 4), "0.00")},
          note=f"The dividends paid over the latest {'twelve months' if dv.get(LTM) is not None and f.ltm_ok else 'fiscal year'}, "
               f"{paid / 1000:,.0f}mm, divided by {b.shares_mm:,.1f}mm shares. Dividends to minority owners of subsidiaries are in it."
               + (" The company has more or fewer shares since a deal, so this can differ from the dividend it declares; the "
                  "dollars are what it paid." if _changed(f) else ""))
    _link(ws, R["re_div"], t.proj, lambda c, p: f"=-{OUT}!{c}{t.at['dps']}*{OUT}!{c}{t.at['sh_beg']}*1000")
    _link(ws, R["payout"], t.proj, lambda c, p: f"=IFERROR({c}{R['re_div']}/{c}{R['re_ni']},0)")
    whys["Dividends % of net income"] = (
        f"From the dividends schedule in Financial model input: ${per:,.2f} a share on the shares there are as each year starts. The % shown is "
        "the result, not an input.")
    return where, None
