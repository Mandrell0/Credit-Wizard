"""Every line of a built model against its own history: which ones leave the range of the last five years, and the reason the model gives.

    odd(data) -> [Odd]        data: the built workbook with its numbers worked out

Dollar lines are compared as a share of revenue, so growth alone is not a difference."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

import openpyxl

from . import model_build as MB
from .model_values import projected

SKIP = re.compile(r"^(total|revenue|fiscal year|gross profit|net change|cash from|balance check|net income|.*margin|.*ebitda.*|cash and|cash$|.*revolver|"
                  r"cash conversion|% growth|retained earnings|pre-?tax|.*before (income )?tax|operating (income|profit)|ebit)", re.I)
END = re.compile(r"^PROPERTY, PLANT")
MOVES, AFTER = "Changes in operating assets", "Other operating items"       # these lines only follow the balance sheet above them


@dataclass
class Odd:
    name: str
    low: float                       # the lowest and highest of the actual years
    high: float
    first: float                     # the projected year furthest outside them
    year: int
    share: bool                      # a share of revenue (else the line's own number: a rate or days)
    why: str                         # the model's own explanation, "" when it gives none
    stops: bool = False


def _reasons(wb) -> dict:
    """{line: its explanation} from the Projection Explanations tab."""
    if "Projection Explanations" not in wb.sheetnames:
        return {}
    ws, out, name = wb["Projection Explanations"], {}, None
    for row in ws.iter_rows(values_only=True):
        cells = [str(x).strip() for x in row if x is not None]
        if not cells:
            continue
        if cells[0] == "Explanation" and name and len(cells) > 1:
            out[name.lower()] = cells[1]
        else:
            name = cells[0]
    return out


# lines worked out from others: where to look for what moves them
WORKED_OUT = ((r"deprec|amortiz", "Worked out from the PP&E and intangible assets schedules: it falls as what was bought finishes being written off."),
              (r"tax", "Worked out: the tax rate times pre-tax income, so it moves with profit."),
              (r"interest", "Worked out from the debt schedule: what is owed each year at its own rates."),
              (r"debt|notes", "Worked out from the debt schedule: notes move to current debt in the year before they are due, then are refinanced."),
              (r"goodwill|intangible", "Worked out from the goodwill and intangible assets schedule: last year less amortization, plus purchases."),
              (r"property|equipment", "Worked out from the PP&E schedule: last year plus capex less depreciation."),
              (r"capital|equity|treasury|deficit", "Worked out: last year plus stock-based pay and profit kept, less buybacks."))


def _why(name: str, reasons: dict) -> str:
    return _given(name, reasons) or next((t for x, t in WORKED_OUT if re.search(x, name, re.I)), "")


def _given(name: str, reasons: dict) -> str:
    name = re.sub(r" \(with acquisitions\)$", "", name)
    n = name.lower()
    for k in (n, n + " % of revenue", n + ": days at year end", n.replace("share ", "") + " % of net income"):
        if k in reasons:
            return reasons[k]
    return next((v for k, v in reasons.items() if k.startswith(n + " ") or n.startswith(k + " ")), "")


def odd(data: bytes) -> list:
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    ws = wb[MB.IN]
    hist, proj, reasons = ["D", "E", "F", "G", "H"], projected(ws)[:5], _reasons(wb)
    num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None      # noqa: E731
    label = lambda r: str(ws[f"C{r}"].value or ws[f"B{r}"].value or "").strip()      # noqa: E731
    rev = next((r for x in (r"total (net )?(revenue|sales)", r"(net )?(revenue|sales)") for r in range(1, ws.max_row + 1)
                if re.match(x, label(r), re.I) and (num(ws[f"H{r}"].value) or 0) > 1000), None)
    year = next((r for r in range(1, ws.max_row + 1) if label(r) == "Fiscal year"), None)
    if rev is None or year is None:
        return []
    out, moving, seen = [], False, set()
    for r in range(rev + 1, ws.max_row + 1):
        name = label(r)
        if END.match(name):
            break
        if name.startswith((MOVES, AFTER)):
            moving = name.startswith(MOVES)
        if not name or moving or SKIP.match(name) or name in seen:
            continue
        was = {c: num(ws[f"{c}{r}"].value) for c in hist}
        now = {c: num(ws[f"{c}{r}"].value) for c in proj}
        if sum(v is not None for v in was.values()) < 3 or None in now.values():
            continue
        share = max(abs(v) for v in [*was.values(), *now.values()] if v is not None) > 1000
        of = lambda c, v: v / ws[f"{c}{rev}"].value if share else v      # noqa: E731
        a = [of(c, v) for c, v in was.items() if v is not None and ws[f"{c}{rev}"].value]
        b = {c: of(c, v) for c, v in now.items()}
        lo, hi, mid = min(a), max(a), sorted(a)[len(a) // 2]
        pad = max(0.15 * (hi - lo), 0.1 * abs(mid), 0.003 if share or hi <= 1 else 1.0)
        far = max(b, key=lambda c: max(lo - b[c], b[c] - hi))
        stops = not any(b.values()) and abs(mid) > 0.002 and sum(x * mid > 0 for x in a) >= 3
        if stops or max(lo - b[far], b[far] - hi) > pad:
            seen.add(name)
            end = ws[f"{far}{year}"].value
            out.append(Odd(name, lo, hi, b[far], int(num(end) or 0), share, _why(name, reasons), stops))
    return out


def rows(found: list) -> list:
    """For a table: one dictionary a line."""
    def show(o, v):
        return f"{v:.1%} of revenue" if o.share else f"{v:.1%}" if abs(v) <= 1.5 else f"{v:,.1f}"
    return [{"Line": o.name, "Last five years": f"{show(o, o.low).replace(' of revenue', '')} to {show(o, o.high)}",
             "Projected": f"{show(o, o.first)} in {o.year}", "Reason": o.why or "None given: check this line."} for o in found]
