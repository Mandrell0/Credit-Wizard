"""Credit Wizard's schedules: a Schedules tab that drives the exported model, used when the box on the Full Model Export
tab is ticked. Without it the model keeps the typical format's schedules (shares of revenue, of capex, of debt).

    add(wb, f, rows, years) -> (names of the schedules built, [why the others were not])

The recommended ways (engine/projection_ways.py) that need a schedule of their own:
- PP&E: what the company owns today wears out over its remaining life; each year's capex wears out over its useful life.
- Intangibles: the 10-K's own list of amortization to come, or last year's amount until nothing is left.
- Debt: every bond and loan on its own row until it is due, with what replaces it, and the interest on each.
- Dividends and shares: a dividend per share times the shares left after buybacks.

The tab uses the same columns for the same years as 'Financial model input', so I is the first projected year on both. Only
the projected cells of the model's own schedule rows change: each becomes a link to this tab, and everything that read
those rows before (the income statement, balance sheet, cash flow, Output) follows. An answer given in Projection Building is
never replaced: that schedule stays as it is."""
from __future__ import annotations

from copy import copy
from typing import Optional

from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter

from . import model_build as MB
from .projection_ways import _own_tab

IN, TAB, LTM = MB.IN, "Schedules", MB.LTM
MONEY, PCT, BLUE = MB.MONEY, MB.PCT, MB.BLUE
THIN, AUTHOR = Side(style="thin"), "Credit Wizard"
Q = f"'{IN}'!"
FIRST = column_index_from_string(MB.PROJ[0])
LIFE = (3.0, 40.0)                                   # a useful life outside this is a reading problem, not a fact


def ours(ws) -> bool:
    """Is this the tab written here (not a team's own tab of that name)?"""
    return ws.title == TAB and _own_tab(ws)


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
            typed=False, extra=None) -> int:
        """hist, proj: a function (column, column before) -> formula or number. typed: the projected cells are inputs.
        extra: {column: (value, format)}, inputs of the row itself."""
        r = self.r
        if key:
            self.at[key] = r
        self.put(f"C{r}", label, bold=bold)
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
                self.put(f"{k}{r}", v, fmt, bold=bold,
                         typed=typed and cols is self.proj and not (isinstance(v, str) and v.startswith("=")))
        for k, (v, fm) in (extra or {}).items():
            self.put(f"{k}{r}", v, fm, typed=not (isinstance(v, str)))
        if top:
            for k in ["C", *self.hist, *self.proj]:
                self.ws[f"{k}{r}"].border = Border(top=THIN)
        self.r += 1
        return r

    def section(self, title: str, how: str, fy: int) -> None:
        self.r += 1
        self.put(f"C{self.r}", title, bold=True)
        for k in ["C", *self.hist, *self.proj]:
            self.ws[f"{k}{self.r}"].border = Border(bottom=THIN)
        self.put(f"C{self.r + 1}", how, italic=True)
        self.r += 2
        self.row(None, "Fiscal year", lambda c, p: f"={Q}{c}{fy}", lambda c, p: f"={Q}{c}{fy}", fmt='0"A"', bold=True)
        for k in self.proj:
            self.ws[f"{k}{self.r - 1}"].number_format = '0"P"'

    def X(self, key: str, c: str, fixed: bool = False) -> str:
        return f"${c}${self.at[key]}" if fixed else f"{c}{self.at[key]}"


def _answered(b, *keys) -> bool:
    return any(getattr(b.assumptions.get(k), "answered", False) for k in keys)


def add(wb, f, R: dict, extra: int = 0) -> tuple:
    """R: the model's rows by name. extra: projected years past the fifth, already in the model."""
    ws, b = wb[IN], f.b
    hist = list(f.cols)
    proj = [get_column_letter(FIRST + n) for n in range(5 + extra)]
    fy = next(v for k, v in R.items() if k.startswith("fy"))
    out = wb.create_sheet(TAB, wb.sheetnames.index("Segment analysis") + 1)
    out.sheet_view.showGridLines = False
    out.column_dimensions["A"].width = out.column_dimensions["B"].width = 2
    out.column_dimensions["C"].width = 58
    for c in hist + proj:
        out.column_dimensions[c].width = 13.5
    t = Tab(out, hist, proj, PatternFill("solid", fgColor="FFDDEBF7"))
    t.r = 2
    t.put("C2", f"Credit Wizard's schedules for {b.company}", bold=True)
    t.put("C3", "$ in thousands. Blue cells are inputs. The projected years feed the 'Financial model input' tab.", italic=True)
    t.r = 4
    done, kept, whys = [], [], {}
    for name, fn in (("PP&E and depreciation", _ppe), ("Intangible assets", _intangibles), ("Debt and interest", _debt),
                     ("Dividends and shares", _payouts)):
        why = fn(t, f, ws, R, fy, whys)
        if why is None:
            done.append(name)
        elif why:
            kept.append(f"{name}: {why}")
    if not done:
        del wb[TAB]
        return done, kept
    if kept:
        t.r += 1
        t.put(f"C{t.r}", "Kept in the typical format", bold=True)
        for k in kept:
            t.r += 1
            t.put(f"C{t.r}", k)
    col = hist[-1]
    for r in range(6, t.r):                          # the line between the actual and the projected years
        x = out[f"{col}{r}"]
        x.border = Border(right=THIN, top=copy(x.border.top), bottom=copy(x.border.bottom))
    out.freeze_panes = "D5"
    _explain(wb, whys)
    return done, kept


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
            ex[f"D{r + 1}"] = whys[ex[f"B{r}"].value]


# ------------------------------------------------------------------------------------------------ PP&E
def _ppe(t: Tab, f, ws, R, fy, whys) -> Optional[str]:
    b, last, first = f.b, f.cols[-1], t.proj[0]
    if f.net_capex:
        return "the company buys and sells its fleet every year, so depreciation stays a share of the fleet it owns."
    if _answered(b, "dep_capex"):
        return "you answered depreciation in Projection Building."
    own = sum(i.hist.get(last, 0.0) for i in f.bs_items if i.tag == "ppe")
    dep = -(ws[f"{last}{R['dep']}"].value or 0.0)
    if own <= 0 or dep <= 0:
        return "the 10-K gives no property or no depreciation."
    left = min(max(2 * own / dep, LIFE[0]), 2 * LIFE[1])
    gross = _gross(f)
    life = gross / dep if gross and gross > own else None
    given = life is not None and LIFE[0] <= life <= min(LIFE[1], left)
    #        longer than that: worn-out assets still in use are in the gross number but no longer depreciate (DaVita)
    life = round(life if given else min(max(left, LIFE[0]), LIFE[1]), 1)
    t.section("PROPERTY, PLANT & EQUIPMENT", "What the company owns today wears out over its remaining life; each year's "
              "capex wears out over its useful life, starting with half a year.", fy)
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
    t.r += 1
    t.row("beg", "Beginning of period", lambda c, p: f"={Q}{c}{R['ppe_beg']}" if c != t.hist[0] else None,
          lambda c, p: f"={Q}{c}{R['ppe_beg']}")
    t.row("capex", "Plus: Capital expenditures", *[lambda c, p: f"={Q}{c}{R['capex']}"] * 2)
    if "ppe_sold" in R:
        t.row("sold", "Less: Book value of equipment sold", *[lambda c, p: f"={Q}{c}{R['ppe_sold']}"] * 2)
    top = t.r                                        # the depreciation total sits above its parts
    t.r += 2
    t.r += 1
    t.put(f"C{t.r}", "Depreciation, by when the money was spent", bold=True)
    t.r += 1
    n = lambda c: f"({c}${t.at['year']}-${last}${t.at['year']})"
    t.at["year"] = next(r for r in range(top, 0, -1) if out_label(t, r) == "Fiscal year")
    a = t.r
    gone = lambda k: f"MAX(0,1-{k}/$D${t.at['left']})^2"
    t.row("old", f"On property owned at the end of {b.last_year}", None,
          lambda c, p: f"={Q}${last}${R['ppe_end']}*({gone(f'({n(c)}-1)')}-{gone(n(c))})")
    for k, v in enumerate(t.proj):
        t.row(None, f"On {b.last_year + 1 + k}'s capex", None,
              lambda c, p, v=v, k=k: None if t.proj.index(c) < k else
              f"={v}${t.at['capex']}*(MIN(1,({n(c)}-{n(v)}+0.5)/$D${t.at['life']})-MIN(1,MAX(0,{n(c)}-{n(v)}-0.5)/$D${t.at['life']}))")
    z, end = t.r - 1, t.r
    t.r = top
    t.row("dep", "Less: Depreciation", lambda c, p: f"={Q}{c}{R['dep']}",
          lambda c, p: f"=-MIN(SUM({c}{a}:{c}{z}),{c}{t.at['beg']}+{c}{t.at['capex']}" + (f"+{c}{t.at['sold']}" if "sold" in t.at else "") + ")")
    t.row("end", "End of period", lambda c, p: f"={Q}{c}{R['ppe_end']}",
          lambda c, p: f"=SUM({c}{t.at['beg']}:{c}{t.at['dep']})", bold=True, top=True)
    t.r = end + 1
    t.row(None, "Capex ÷ depreciation", *[lambda c, p: f"=IFERROR(-{c}{t.at['capex']}/{c}{t.at['dep']},0)"] * 2, fmt='0.00"x"',
          note="Below 1.0x for years, the company is spending less than what wears out.")
    _link(ws, R["dep"], t.proj, lambda c, p: f"={TAB}!{c}{t.at['dep']}")
    _link(ws, R["dep_pct"], t.proj, lambda c, p: f"=IFERROR(-{c}{R['dep']}/{c}{R['capex']},0)")
    whys["PP&E depreciation % of capex"] = (
        f"From the PP&E schedule on the Schedules tab: property owned today wears out over about {left:.0f} more years, and new "
        f"spending over {life:.0f} years. The % shown is the result, not an input.")
    return None


def out_label(t: Tab, r: int) -> str:
    return str(t.ws[f"C{r}"].value or "")


def _gross(f) -> Optional[float]:
    """Property before accumulated depreciation, $000s: from the balance sheet's own lines, or the property note."""
    last = f.cols[-1]
    items = [(i, i.hist.get(last, 0.0)) for i in f.bs_items if i.tag == "ppe"]
    if any(v < 0 for _, v in items):
        return sum(v for _, v in items if v > 0)
    return (f.b.hist.get("ppe_gross") or {}).get(last)


# ------------------------------------------------------------------------------------------------ intangibles
def _intangibles(t: Tab, f, ws, R, fy, whys) -> Optional[str]:
    b, last = f.b, f.cols[-1]
    if "in_beg" not in R or "amort_pct" not in R:
        return ""                                    # no intangible assets: nothing to say
    if _answered(b, "other_da"):
        return "you answered amortization in Projection Building."
    if f.deal or f.win_share or any((getattr(b, "deals", None) or {}).values()):
        return "purchases still to come add to them, so amortization stays a share of revenue."
    now = ws[f"{last}{R['amort']}"].value or 0.0
    if now <= 0:
        return ""
    usual = sorted(x for x in (ws[f"{c}{R['amort']}"].value or 0.0 for c in f.cols[-3:]) if x > 0)
    usual = usual[(len(usual) - 1) // 2]             # the middle of three years: Coty's last one was far above the others
    own = list(getattr(b, "amortize", None) or [])
    own = own if len(own) == 5 and None not in own and 0.5 <= own[0] / now <= 1.5 else None
    t.section("INTANGIBLE ASSETS", "Goodwill is not amortized. The rest falls by " + (
        "the amortization the 10-K itself expects in each coming year." if own else
        "the usual year's amortization until nothing is left (the 10-K's data gives no list of its own)."), fy)
    t.row("in_beg", "Beginning of period", lambda c, p: f"={Q}{c}{R['in_beg']}" if c != t.hist[0] else None,
          lambda c, p: f"={Q}{c}{R['in_beg']}")
    t.row("plan", "Amortization expected", None,
          lambda c, p: round((own[min(t.proj.index(c), 4)] if own else usual), 0), typed=True,
          note="From the 10-K's table of amortization in each of the next five years; later years keep the fifth." if own else
          "The middle of the last three years.")
    t.row("am", "Less: Amortization", lambda c, p: f"=-{Q}{c}{R['amort']}",
          lambda c, p: f"=-MIN({c}{t.at['in_beg']},{c}{t.at['plan']})")
    t.row("in_add", "Plus: Additions", *[lambda c, p: f"={Q}{c}{R['in_add']}"] * 2)
    t.row("in_end", "End of period", lambda c, p: f"={Q}{c}{R['in_end']}",
          lambda c, p: f"={c}{t.at['in_beg']}+{c}{t.at['am']}+{c}{t.at['in_add']}", bold=True, top=True)
    _link(ws, R["amort"], t.proj, lambda c, p: f"=-{TAB}!{c}{t.at['am']}")
    _link(ws, R["amort_pct"], t.proj, lambda c, p: f"=IFERROR({c}{R['amort']}/{c}{R['rev']},0)")
    whys["Amortization % of revenue"] = ("From the intangible assets schedule on the Schedules tab: " + (
        "the 10-K's own amortization to come" if own else "the middle of the last three years' amount until nothing is left") +
        ". The % shown is the result, not an input.")
    return None


# ------------------------------------------------------------------------------------------------ debt
def _debt(t: Tab, f, ws, R, fy, whys) -> Optional[str]:
    b, d = f.b, f.debt or {}
    if not d.get("used") or "dn_0" not in R:
        return "the bonds and loans in the 10-K's data don't add up to the balance sheet's debt."
    if _answered(b, "debt_rate", "current_portion", "issuance", "amortization") or \
            any(getattr(b, "debt_net", None) or []) or any((getattr(b, "debt_deals", None) or {}).values()):
        return "you answered debt in Projection Building."
    ins, first, last = d["instruments"], t.proj[0], f.cols[-1]
    a0, z0 = R["dn_0"], R[f"dn_{len(ins) - 1}"]
    early = "+1" if 1 <= int(str(d["year_end"])[5:7] or 12) <= 4 and int(str(d["year_end"])[8:10] or 31) > 7 else ""
    quarter = d.get("form") == "10-Q"
    t.section("DEBT AND INTEREST", f"Every bond and loan at {d['fiscal_end']} until it is due, what replaces it, and its interest. "
              "The list, its rates and due years are on 'Financial model input'.", fy)
    Y = t.r - 1
    t.put(f"C{t.r}", "Balance at year end", bold=True)
    t.r += 1
    a = t.r
    amt = lambda k: f"{Q}$D${a0 + k}"
    due = lambda k: f"{Q}$G${a0 + k}"
    for k, i in enumerate(ins):
        t.row(None, i.name, None, lambda c, p, k=k: f"=IF(AND(ISNUMBER({due(k)}),{due(k)}{early}<={c}${Y}),0,{amt(k)})")
    z = t.r - 1
    listed, whole = d["total"], d["debt_bs"]
    t.row("other", "Other debt, less fees and discounts not yet written off", None,
          lambda c, p: round(whole - listed, 0) if c == first else f"={p}{{r}}".replace("{r}", str(t.r)), typed=True,
          note="The balance sheet's debt less the bonds and loans listed. Held flat.")
    t.row("new", "Debt that replaces what came due", None, lambda c, p: "=0")
    t.row("total", "Total debt", lambda c, p: f"={Q}{c}{R['debt_total']}", lambda c, p: f"=SUM({c}{a}:{c}{t.at['new']})", bold=True,
          top=True)
    t.row("cur", "of which due within a year", lambda c, p: f"={Q}{c}{R['ltd_cur']}",
          lambda c, p: f"=SUMIF({Q}$G${a0}:$G${z0},{c}${Y}{'' if early else '+1'},{Q}$D${a0}:$D${z0})", indent=2)
    t.r += 1
    t.row("due", "Came due in the year", None, lambda c, p: f"=SUM({p}{a}:{p}{z})-SUM({c}{a}:{c}{z})" if c != first else
          f"=SUM({Q}$D${a0}:$D${z0})-SUM({c}{a}:{c}{z})")
    t.row("share", "Share refinanced (the rest is repaid in cash)", None, lambda c, p: 1.0, fmt=PCT, typed=True, indent=2,
          note="100%: every maturity is replaced with new debt. Lower it to have the company repay out of cash, or out of the "
               "revolver when cash runs short.")
    was, start = sum(i.hist.get(last, 0.0) for i in f.bs_items if i.tag == "debt"), getattr(b, "debt_start", 1.0)
    since = round(start * was - whole, 0) if start != 1.0 else 0.0
    t.row("extra", "New borrowing on top (or repayment, as a minus)", None, lambda c, p: since if c == first else 0.0, typed=True,
          note=f"The debt on the {b.ltm_end} balance sheet less the list above: borrowed or repaid since." if since else "")
    for c in t.proj:
        p = _next(c, -1)
        t.put(f"{c}{t.at['new']}", "=" + (f"{p}{t.at['new']}+" if c != first else "") +
              f"{c}{t.at['due']}*{c}{t.at['share']}+{c}{t.at['extra']}", MONEY)
    t.r += 1
    t.put(f"C{t.r}", "Interest for the year", bold=True)
    t.r += 1
    ia = t.r
    before = lambda k, c, p: amt(k) if c == first else f"{p}{a + k}"
    for k, i in enumerate(ins):
        t.row(None, i.name, None, lambda c, p, k=k: f"=({before(k, c, p)}+{c}{a + k})/2*IF({Q}$E${a0 + k}=\"Fixed\",{Q}$F${a0 + k},"
                                                    f"{Q}{c}${R['sofr']}+{Q}$F${a0 + k})")
    refi = f"{Q}$F${R['dn_refi']}"
    t.row("i_new", "Debt that replaces what came due", None,
          lambda c, p: f"=({p + str(t.at['new']) if c != first else '0'}+{c}{t.at['new']})/2*{refi}",
          note="At the refinancing yield in the debt table of 'Financial model input'.")
    iz = t.r - 1
    t.row("i_other", "Other debt", None, lambda c, p:
          f"=MAX(0,{c}{t.at['other']})*IFERROR(SUM({c}{ia}:{c}{iz})/(({'SUM(' + Q + '$D$' + str(a0) + ':$D$' + str(z0) + ')' if c == first else f'SUM({p}{a}:{p}{z})+{p}' + str(t.at['new'])}"
          f"+SUM({c}{a}:{c}{z})+{c}{t.at['new']})/2),0)", note="At the average rate of the debt above.")
    t.row("int", "Interest on debt (without the revolver)", lambda c, p: f"={Q}{c}{R['ltd_int']}",
          lambda c, p: f"=SUM({c}{ia}:{c}{t.at['i_other']})", bold=True, top=True)
    t.row(None, "Average rate", None, lambda c, p: f"=IFERROR({c}{t.at['int']}/AVERAGE({p}{t.at['total']},{c}{t.at['total']}),0)",
          fmt="0.00%")
    _link(ws, R["ltd_cur"], t.proj, lambda c, p: f"=MIN({c}{R['ltd_beg']}+{c}{R['ltd_iss']},{TAB}!{c}{t.at['cur']})")
    _link(ws, R["ltd_iss"], t.proj, lambda c, p: f"={TAB}!{c}{t.at['total']}-{c}{R['ltd_beg']}")
    _link(ws, R["ltd_cur_pct"], t.proj, lambda c, p: f"=IFERROR({c}{R['ltd_cur']}/{c}{R['ltd_beg']},0)")
    _link(ws, R["ltd_iss_pct"], t.proj, lambda c, p: f"=IFERROR({c}{R['ltd_iss']}/{c}{R['ltd_beg']},0)")
    _link(ws, R["ltd_am_pct"], t.proj, lambda c, p: 0)
    step = get_column_letter(column_index_from_string("P") + len(t.proj) - 5)
    base = lambda c, p: f"{c}{R['debt_total']}" if f.deal > 0 and c == first else f"AVERAGE({p}{R['debt_total']},{c}{R['debt_total']})"
    _link(ws, R["ltd_rate"], t.proj, lambda c, p: f"=IFERROR({TAB}!{c}{t.at['int']}/{base(c, p)},0)+${step}{R['ltd_rate']}")
    src = "10-Q" if quarter else "10-K"
    whys["Debt issuance / (retirement) % of debt"] = (
        f"From the debt schedule on the Schedules tab: each bond and loan in the latest {src} is refinanced when it comes due, as "
        "much of it as 'Share refinanced' says (100% to start). The % shown is the result, not an input.")
    whys["Current portion of debt % of debt"] = (
        "From the debt schedule on the Schedules tab: the bonds and loans due in the following year. The % shown is the "
        "result, not an input.")
    whys["Interest rate on debt"] = ("From the debt schedule on the Schedules tab: the interest on every bond and loan, divided "
                                     "by the year's average debt.")
    return None


def _changed(f) -> bool:
    from .model_fit import _grew_since
    return bool(_grew_since(f, f.cols[-1]))


# ------------------------------------------------------------------------------------------------ dividends and shares
def _payouts(t: Tab, f, ws, R, fy, whys) -> Optional[str]:
    b, first = f.b, t.proj[0]
    if _answered(b, "payout"):
        return "you answered dividends in Projection Building."
    if not b.shares_mm:
        return "the number of shares isn't in the 10-K's data."
    dv = {c: -(v or 0.0) for c, v in (b.hist.get("dividends") or {}).items()}
    recent = [dv.get(c, 0.0) for c in f.cols[-3:]]
    paid = dv[LTM] if dv.get(LTM) is not None and f.ltm_ok else recent[-1]
    if not b.assumptions["payout"].values[0] and not getattr(b, "steady_dividend", False):
        paid = 0.0                                   # none, or stopped
    normal = sorted(x for x in recent if x > 0)
    if normal and len(normal) == 3 and paid > 1.5 * normal[1]:
        paid = normal[1]                             # a one-time dividend isn't a habit
    if not paid and not any((b.hist.get("buybacks") or {}).get(c) for c in f.cols[-3:]):
        return ""                                    # nothing paid out: nothing to schedule
    per = paid / 1000.0 / b.shares_mm
    t.section("DIVIDENDS AND SHARES", "The dividend is paid per share whether or not the year is good, on the shares left after "
              "buybacks.", fy)
    t.row("bought", "Share repurchases ($000s)", *[lambda c, p: f"={Q}{c}{R['bb_total']}"] * 2,
          note="From the share repurchases schedule: a share of net income, set on 'Financial model input'.")
    t.row("price", "Share price paid", None, lambda c, p: f"={Q}$F$8" if c == first else f"={p}{t.r}", fmt="0.00",
          note="Today's price from cell F8, held flat. With no price there, the number of shares stays the same.")
    t.row("sh_beg", "Shares at the beginning of the year (millions)", None,
          lambda c, p: f"={Q}$F$11" if c == first else f"={p}{t.r + 2}", fmt="#,##0.0")
    t.row("sh_out", "Less: Shares bought back (millions)", None,
          lambda c, p: f"=IF(N({c}{t.at['price']})>0,-MIN({c}{t.at['sh_beg']}*0.5,{c}{t.at['bought']}/1000/{c}{t.at['price']}),0)",
          fmt="#,##0.0;\\(#,##0.0\\);0.0")
    t.row("sh_end", "Shares at the end of the year (millions)", None,
          lambda c, p: f"={c}{t.at['sh_beg']}+{c}{t.at['sh_out']}", fmt="#,##0.0", bold=True, top=True)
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
    t.row("div", "Dividends paid ($000s)", lambda c, p: f"=-{Q}{c}{R['re_div']}",
          lambda c, p: f"={c}{t.at['dps']}*AVERAGE({c}{t.at['sh_beg']},{c}{t.at['sh_end']})*1000", bold=True, top=True)
    _link(ws, R["re_div"], t.proj, lambda c, p: f"=-{TAB}!{c}{t.at['div']}")
    _link(ws, R["payout"], t.proj, lambda c, p: f"=IFERROR({c}{R['re_div']}/{c}{R['re_ni']},0)")
    whys["Dividends % of net income"] = (
        f"From the dividends schedule on the Schedules tab: ${per:,.2f} a share on the shares left after buybacks. The % shown is "
        "the result, not an input." if paid else "None: the company pays no regular dividend.")
    return None
