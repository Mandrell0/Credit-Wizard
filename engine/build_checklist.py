"""The checklist every built model is held to, the same for each company. MODEL_CHECKLIST.md has the same rules with where each came from.

    run(data, b, fit, schedules, odd) -> [Tick]        data: the built workbook with its numbers worked out

A tick is True (met), False (missed) or None (it doesn't apply to this company, or can't be told from the file)."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Callable, Optional

import openpyxl

from . import model_build as MB
from .model_stretch import MOST
from .model_values import projected

HIST, LTM = ["D", "E", "F", "G", "H"], "LTM"


@dataclass
class Tick:
    id: str
    part: str
    rule: str
    ok: Optional[bool]
    found: str = ""


class Model:
    """The workbook's Financial model input tab, looked up by section and line."""

    def __init__(self, data: bytes, b, fit, schedules: bool, odd: list):
        self.b, self.fit, self.schedules, self.odd = b, fit, schedules, odd or []
        self.v = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        self.f = openpyxl.load_workbook(io.BytesIO(data))
        self.ws, self.wf = self.v[MB.IN], self.f[MB.IN]
        self.proj = projected(self.ws)
        self.names = [(r, str(self.ws[f"C{r}"].value or self.ws[f"B{r}"].value or "").strip()) for r in range(1, self.ws.max_row + 1)]
        year = self.row("Fiscal year")
        self.ltm = next((c.column_letter for c in self.ws[year] if c.value == LTM), None) if year else None
        self.years = {c: self.ws[f"{c}{year}"].value for c in HIST + self.proj} if year else {}
        self.last = HIST[-1]
        self.revenue = self.row("total (net )?(revenue|sales)") or self.row("(net )?(revenue|sales)")      # the total, not its first line

    def row(self, name: str, after: str = "") -> Optional[int]:
        on = not after
        for r, n in self.names:
            if not on:
                on = n.upper().startswith(after.upper())
            elif re.match(name, n, re.I):
                return r
        return None

    def at(self, r: Optional[int], c: str) -> Optional[float]:
        x = self.ws[f"{c}{r}"].value if r and c else None
        return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None

    def line(self, name: str, after: str = "", cols: Optional[list] = None) -> list:
        r = self.row(name, after)
        return [self.at(r, c) for c in (self.proj if cols is None else cols)]

    def answered(self, *keys) -> bool:
        return any(getattr(self.b.assumptions.get(k), "answered", False) for k in keys)


mm = lambda x: f"${abs(x) / 1000:,.0f}mm"      # noqa: E731


def _yr(m: Model, c: str) -> str:
    x = m.years.get(c)
    return str(int(x)) if isinstance(x, (int, float)) else str(x)


def balances(m):
    r = m.row("Balance check")
    off = [c for c in HIST + m.proj + [m.ltm] if c and abs(m.at(r, c) or 0) > 1000]
    return (not off, ", ".join(_yr(m, c) if c != m.ltm else LTM for c in off)) if r else (None, "")


def cash_ties(m):
    cash, net = m.row("Cash( and|$)", "BALANCE SHEET"), m.row("Net change in cash")
    if not cash or not net:
        return None, ""
    off = [c for p, c in zip([m.last] + m.proj, m.proj) if None not in (m.at(cash, p), m.at(cash, c), m.at(net, c)) and
           abs(m.at(cash, c) - m.at(cash, p) - m.at(net, c)) > 1000]
    return not off, ", ".join(_yr(m, c) for c in off)


def no_errors(m):
    bad = [f"{ws.title} {c.coordinate}" for ws in m.v for row in ws.iter_rows() for c in row
           if isinstance(c.value, str) and re.match(r"#(REF|DIV/0|VALUE|NAME|N/A|NUM|NULL)", c.value)]
    return not bad, ", ".join(bad[:4])


def no_circle(m):
    return m.wf["F7"].value in (0, None), ""


def five_years(m):
    return [m.years.get(c) for c in HIST][-1] == m.b.last_year and all(m.years.get(c) for c in HIST), ""


def to_maturity(m):
    due, end = getattr(m.b, "to_year", None), m.b.last_year + len(m.proj)
    due = min(due, m.b.last_year + 5 + MOST) if due else None            # the model stops at 12 projected years
    return len(m.proj) >= 5 and (not due or end >= due), "" if not due or end >= due else f"ends in {end}, the last debt is due in {due}"


def both_builds(m):
    return m.b.rev_build is not None and m.b.cost_build is not None and "Segment analysis" in m.v.sheetnames, ""


def builds_feed(m):
    a = m.b.rev_build
    if a is None:
        return False, "no Revenue Build"
    total, rev, off = getattr(a, "total", None) or {}, m.revenue, []
    for c in m.proj[:5]:
        want, got = total.get(m.b.last_year + 1 + m.proj.index(c)), m.at(rev, c)
        if want and got:
            k = want / got
            k = min(k, 1 / k, abs(k * 1000), abs(k / 1000), key=lambda x: abs(x - 1)) if k > 0 else 0      # the build may be in millions
            if abs(k - 1) > 0.02:
                off.append(c)
    return not off, ", ".join(_yr(m, c) for c in off)


def ltm_real(m):
    if m.fit is None or not m.fit.ltm_ok:
        return None, "the 10-Qs needed don't tie out"
    bad = [n for n, r in (("Revenue", m.revenue), ("Total assets", m.row("Total assets"))) if not m.at(r, m.ltm)]
    flow = m.row("Cash from operating")
    if flow and m.ws[f"{m.ltm}{flow}"].value in (None, "", 0):           # unknown is written n.a., never left blank or 0
        bad.append("Cash from operating activities")
    return not bad, ", ".join(bad)


def first_year(m):
    q, known = MB.quarters_out(m.b), MB._year_so_far(m.b)
    rev = m.revenue
    a, z = m.at(rev, m.last), m.at(rev, m.proj[0])
    if not q or known is None or not a or not z:
        return None, "no quarter reported yet" if not q else ""
    if q >= 4:
        return None, ""
    now, left = z / a - 1, 1 - q / 4
    rest, pace = (now - known) / left, known / (q / 4)
    return abs(rest - pace) <= 0.15, f"the other {4 - q} quarter{'s' if q < 3 else ''} would have to grow {rest:.0%} against {pace:.0%} so far"


def revolver_last(m):
    from . import model_fit as F
    if m.fit is None or m.answered("issuance"):
        return None, "your answer" if m.fit is not None else ""
    got = m.line("End of period", "REVOLVER (MODEL PLUG)")
    if F.uses_revolver(m.fit):
        return None, "the company uses its revolver most years"
    drawn = [(c, x) for c, x in zip(m.proj, got) if x and x > 1000]
    return not drawn, ", ".join(f"{_yr(m, c)}: {mm(x)}" for c, x in drawn[:3])


def revolver_fits(m):
    r = m.row("Debt balance:")
    over = [c for c in m.proj if r and m.ws[f"{c}{r}"].value in ("Over capacity", "Negative Debt")]
    return (not over, ", ".join(_yr(m, c) for c in over)) if r else (None, "")


def min_cash(m):
    got = [x for x in m.line("Less: Minimum cash") if x is not None]
    if m.answered("min_cash"):
        return None, "your answer"
    low = min([x for x in m.line("Cash( and|$)", "BALANCE SHEET", HIST) if x] or [MB.MIN_CASH])
    return (max(got) <= min(low, MB.MIN_CASH) + 1, mm(max(got))) if got else (None, "")


def refinances(m):
    if m.answered("issuance", "current_portion", "amortization"):
        return None, "your answer"
    got = m.line("Total debt", "INTEREST EXPENSE")
    fell = [(c, x / p - 1) for c, p, x in zip(m.proj[1:], got, got[1:]) if p and x is not None and x < 0.85 * p]
    return not fell, ", ".join(f"{_yr(m, c)}: {g:.0%}" for c, g in fell)


def buybacks(m):
    was, now = m.line("Total repurchases", cols=HIST), m.line("Total repurchases")
    rev = m.revenue
    top, a = max([x or 0 for x in was] + [0]), m.at(rev, m.last)
    if not any(now):
        return None, "no buybacks projected"
    if m.answered("buybacks") and not top:
        return None, "your answer"
    done = -(getattr(getattr(m.fit, "got", None), "cf_ytd", None) or {}).get("buybacks", 0.0) if m.fit is not None else 0.0   # bought already
    over = [(c, x) for c, x in zip(m.proj, now) if x and a and not (c == m.proj[0] and x <= done + 1000) and x > 1.02 * top * max((m.at(rev, c) or a) / a, 1.0) + 1000]
    return not over or (None if m.answered("buybacks") else False), ", ".join(f"{_yr(m, c)}: {mm(x)}" for c, x in over[:2])


def leases_move(m):
    rows = [r for r, n in m.names if re.search(r"operating lease|right[- ]of[- ]use", n, re.I) and not re.search("financ", n, re.I)
            and m.row("BALANCE SHEET") < r < (m.row("CASH FLOW") or 0) and (m.at(r, m.last) or 0) > 1000]
    still = [r for r in rows if len({round(m.at(r, c) or 0) for c in [m.last] + m.proj}) == 1]
    return (not still, "") if rows else (None, "no operating leases on their own line")


def history(m):
    bare = [o.name for o in m.odd if not o.why]
    return not bare, ", ".join(bare[:4])


def pension_na(m):
    return m.v["Output"]["J8"].value == "NA" if m.fit is not None and "Output" in m.v.sheetnames else None, ""


def other_small(m):
    if m.fit is None or "Output" not in m.v.sheetnames:
        return None, ""
    o = m.v["Output"]
    rows = {str(o[f"B{r}"].value or "").strip(): r for r in range(14, 60)}
    if "Other" not in rows or "Revenue" not in rows:
        return None, ""
    big = [c for c in "GHIJK" if isinstance(o[f"{c}{rows['Other']}"].value, (int, float)) and (o[f"{c}{rows['Revenue']}"].value or 0) and
           abs(o[f"{c}{rows['Other']}"].value) > 0.05 * o[f"{c}{rows['Revenue']}"].value]
    return not big, ", ".join(f"{abs(o[f'{c}' + str(rows['Other'])].value) / 1000:,.0f}mm" for c in big[:2])


def parentheses(m):
    bad = [f"{ws.title} {c.coordinate}" for ws in m.v for row in ws.iter_rows() for c in row
           if isinstance(c.value, (int, float)) and not isinstance(c.value, bool) and c.value < 0 and "(" not in c.number_format]
    return not bad, ", ".join(bad[:3])


def costs_negative(m):
    its = [i for i in (m.fit.is_items if m.fit is not None else []) if i.kind == "cogs"]
    bad = [i.name for i in its if any((x or 0) > 1000 for x in m.line(re.escape(i.name) + "$"))]
    return (not bad, ", ".join(bad[:3])) if its else (None, "")


def debt_place(m):
    if m.fit is None:
        return None, ""
    if "Schedules" in m.v.sheetnames:
        return False, "on a tab of their own"
    table = m.row("DEBT IN THE COMPANY'S DEBT NOTE")
    return (None if m.schedules and not m.row("DEBT SCHEDULE") else bool(m.schedules) or not table), \
        "the debt list doesn't match the balance sheet" if m.schedules and not m.row("DEBT SCHEDULE") else ""


def no_empty(m):
    end = m.row("CASH FLOW") or 0
    bad = [n for r, n in m.names if n and m.row("BALANCE SHEET") and m.row("BALANCE SHEET") < r < end and not re.search("revolver|check", n, re.I) and
           all(m.at(r, c) == 0 for c in HIST + m.proj)]
    return not bad, ", ".join(bad[:3])


def explained(m):
    if "Projection Explanations" not in m.v.sheetnames:
        return False, ""
    ws, bare = m.v["Projection Explanations"], []
    for r in range(2, ws.max_row + 1):
        if str(ws[f"B{r}"].value or "") == "Explanation" and not (ws[f"C{r}"].value or ws[f"D{r}"].value):
            bare.append(str(ws[f"B{r - 1}"].value))
    return not bare, ", ".join(bare[:3])


def cycle(m):
    r = m.row("Cash Conversion Cycle")
    if not r:
        return None, ""
    day = lambda n, c: m.at(m.row(n), c) or 0.0      # noqa: E731
    bad = [c for c in m.proj if abs((m.at(r, c) or 0) - day("Trade A/R Days", c) - day("Days Inventory", c) + day("Days Payable", c)) > 0.5]
    return not bad, ""


CHECKS: list = [
    ("balance", "Ties out", "The balance sheet balances in every year and the LTM", balances),
    ("cash", "Ties out", "Each year's change in cash is the cash flow statement's", cash_ties),
    ("errors", "Ties out", "No cell shows an error", no_errors),
    ("circle", "Ties out", "No circular reference through interest", no_circle),
    ("five", "Years", "Five actual years, ending with the latest 10-K", five_years),
    ("maturity", "Years", "At least five projected years, out to the last maturity", to_maturity),
    ("ltm", "Years", "The LTM column has real numbers (n.a. when unknown), or is left out", ltm_real),
    ("first", "Years", "The first projected year fits the quarters already reported", first_year),
    ("builds", "Revenue and costs", "The Revenue and Cost Builds are both in the model", both_builds),
    ("feed", "Revenue and costs", "Revenue is the Revenue Build's", builds_feed),
    ("negative", "Revenue and costs", "Costs are negative", costs_negative),
    ("history", "Projections", "Every line outside its own history has a reason", history),
    ("explained", "Projections", "Every projection is explained", explained),
    ("cycle", "Projections", "Cash conversion cycle = receivable days + inventory days - payable days", cycle),
    ("leases", "Projections", "Operating leases are projected, not held flat", leases_move),
    ("min_cash", "Cash and debt", "Minimum cash is $200mm, or the company's own low when less", min_cash),
    ("revolver", "Cash and debt", "A company that doesn't use its revolver stays off it", revolver_last),
    ("capacity", "Cash and debt", "The revolver is never drawn past its size", revolver_fits),
    ("refinance", "Cash and debt", "Maturities are refinanced, not paid off in one go", refinances),
    ("buybacks", "Cash and debt", "Buybacks stay within the company's biggest year, growing with revenue", buybacks),
    ("debt_place", "Cash and debt", "Schedules sit inside Financial model input; no debt-note table in the typical format", debt_place),
    ("pension", "Output", "The pension liability's rate is NA", pension_na),
    ("other", "Output", "'Other' in free cash flow is small", other_small),
    ("format", "Look", "Negatives are in parentheses everywhere", parentheses),
    ("empty", "Look", "No balance sheet line is zero in every year", no_empty),
]


def run(data: bytes, b, fit=None, schedules: bool = False, odd: Optional[list] = None) -> list:
    try:
        m = Model(data, b, fit, schedules, odd or [])
    except Exception:                                    # noqa: BLE001  (not a model this can read)
        return []
    out = []
    for key, part, rule, check in CHECKS:
        check: Callable
        try:
            ok, found = check(m)
        except Exception:                                # noqa: BLE001  (one check that can't run doesn't stop the rest)
            ok, found = None, "couldn't be checked"
        out.append(Tick(key, part, rule, ok, found if ok is not True else ""))
    return out


def rows(ticks: list) -> list:
    """For a table: one dictionary a rule."""
    return [{"": {True: "✓", False: "✗", None: "–"}[t.ok], "Part": t.part, "Rule": t.rule, "Found": t.found} for t in ticks]
