"""The Excel download of the Revenue build and Cost build (Milestone 10 step e).

One sheet per segment (its revenue build, then its cost build) and a Summary sheet. The projected years are live
formulas, so changing an input in Excel recalculates everything below it, as in the app. Inputs are light blue;
actual years are the 10-K's numbers. No notes or explanations: those stay in the app (decided 2026-12-10).

Each row of the builds carries `f`, how its projected years are worked out (set in segment_build.compute and
cost_build.compute); this module turns that into cell formulas.
"""
from __future__ import annotations

import io
import re
from copy import copy
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

INPUT_FILL = PatternFill("solid", fgColor="DDEBF7")          # light blue: change these
HEAD_FILL = PatternFill("solid", fgColor="861F41")           # CREDIT maroon
TOTAL_FILL = PatternFill("solid", fgColor="F2F2F2")
BOLD = Font(bold=True)
WHITE = Font(bold=True, color="FFFFFF")
TOP = Border(top=Side(style="thin", color="808080"))
TOP_DOUBLE = Border(top=Side(style="thin", color="808080"), bottom=Side(style="double", color="808080"))
BAND_FILL = PatternFill("solid", fgColor="F2E4E9")          # a light CREDIT maroon: where revenue / costs start
BAND_FONT = Font(bold=True, color="861F41")
BAND_TOP = Border(top=Side(style="medium", color="861F41"))


def _level(row) -> int:
    """How far a line is indented: totals at the left, the lines that make them up one step in, and the
    percentages and rates that drive those lines one step further."""
    if row.kind in ("total", "sub"):
        return 0
    if row.f and row.f[0] == "ref":                  # the segment's revenue at the top of its cost build
        return 0
    if row.kind == "growth" or row.unit == "%" or (row.f and row.f[0] in ("growth", "div", "or", "staffed_gap")):
        return 2
    return 1


def _label(ws, r: int, text: str, level: int = 0, bold: bool = False, italic: bool = False):
    c = ws.cell(r, 1, text)
    c.alignment = Alignment(indent=level * 2)
    c.font = Font(bold=bold, italic=italic)
    return c
FIRST_ROW = 6                                                 # the year headings are on row 5


def _sheet_name(name: str, used: set) -> str:
    base = re.sub(r"[\[\]:*?/\\]", "", name)[:31] or "Segment"
    out, n = base, 2
    while out.lower() in used:
        out = f"{base[:28]} {n}"
        n += 1
    used.add(out.lower())
    return out


class _Book:
    """Where every row of the builds sits, so formulas can point at it."""

    def __init__(self, years: list, actual: list, ltm: bool = False):
        self.ltm = get_column_letter(2 + len(actual)) if ltm else ""      # the LTM column, between actual and projected
        self.years, self.actual = years, actual
        self.projected = [y for y in years if y not in actual]
        self.at = {}                                        # id(row) -> (sheet title, Excel row)
        self.growth_at = {}                                 # id(row) -> Excel row of its growth-rate inputs
        self.helpers = {}                                   # id(volume spec) -> (volume row, staffed row)

    def col(self, y) -> str:
        return get_column_letter(2 + self.years.index(y) + (1 if self.ltm and y not in self.actual else 0))

    @property
    def width(self) -> int:
        return len(self.years) + (1 if self.ltm else 0)

    def ref(self, row, y, here: str) -> str:
        sheet, r = self.at[id(row)]
        cell = f"{self.col(y)}{r}"
        return cell if sheet == here else f"'{sheet}'!{cell}"


def _number_format(row, money: str) -> str:
    if row.unit == "%" or (row.f and row.f[0] in ("growth", "div", "or", "staffed_gap")):
        return "0.0%"
    vals = [abs(v) for v in row.values.values() if isinstance(v, (int, float))]
    if row.unit == money or (vals and min(vals) >= 100):
        return "#,##0"
    return "#,##0.00"


def _ratio_of(b: _Book, rows: list, y, here: str) -> str:
    return "*".join(f"({b.ref(r, y, here)}/{b.ref(r, y - 1, here)})" for r in rows)


def _formula(b: _Book, row, y, here: str, r: int) -> Optional[str]:
    """The formula for a projected year, or None to write the number itself."""
    f = row.f
    kind = f[0]
    prev = f"{b.col(y - 1)}{r}" if y - 1 in b.years else None
    if kind == "input" or kind == "const":
        return None
    if kind == "grow":
        return f"={prev}*(1+{b.col(y)}{b.growth_at[id(row)]})"
    if kind == "chain":
        return f"={prev}*{_ratio_of(b, f[1], y, here)}"
    if kind == "chain_from":
        start = repr(f[1]) if y == b.projected[0] else prev
        return f"={start}*{_ratio_of(b, f[2], y, here)}"
    if kind == "vindex":                            # each piece's volume growth, weighted by its revenue the year before
        top = "+".join(f"{b.ref(r, y - 1, here)}*{b.ref(v, y, here)}/{b.ref(v, y - 1, here)}" for r, v in f[1])
        return f"={prev}*({top})/({'+'.join(b.ref(r, y - 1, here) for r, _ in f[1])})"
    if kind == "unit":
        _, rate, index, follow = f
        g = f"{b.ref(index, y, here)}/{b.ref(index, y - 1, here)}"
        return f"={prev}*(1+{b.ref(rate, y, here)})*" + (f"(1+{b.ref(follow, y, here)}*({g}-1))" if follow else f"{g}")
    if kind == "mul":
        return f"={b.ref(f[1], y, here)}*{b.ref(f[2], y, here)}"
    if kind == "sum":
        return "=" + "+".join(b.ref(x, y, here) for x in f[1])
    if kind == "times":
        return f"={b.ref(f[1], y, here)}*{f[2]!r}"
    if kind == "salary":
        _, wage, prod, volume = f
        _, staffed = b.helpers[id(volume)]
        s, sp = f"{b.col(y)}{staffed}", f"{b.col(y - 1)}{staffed}"
        return (f"={prev}*(1+{b.ref(wage, y, here)})*IF({sp}=0,1,{s}/{sp})*(1-{b.ref(prod, y, here)})")
    if kind == "staffed_gap":
        vol, staffed = b.helpers[id(f[1])]
        return f"={b.col(y)}{staffed}/{b.col(y)}{vol}-1"
    if kind == "ebitda":
        _, rev, total, other_row, other_how = f
        out = (b.ref(rev, y, here) if rev else "0") + f"-{b.ref(total, y, here)}"
        if other_row:
            out += f"-{b.ref(other_row, y, here)}"
        elif other_how and other_how[0] == "times":
            out += f"-{b.ref(other_how[1], y, here)}*{other_how[2]!r}"
        elif other_how:
            out += f"-{other_how[1]!r}"
        return "=" + out
    return None


def _all_years_formula(b: _Book, row, y, here: str) -> Optional[str]:
    """Rows worked out in every year (growth, margins, references), not only the projected ones."""
    f = row.f
    kind = f[0]
    if kind == "growth":
        return f"={b.ref(f[1], y, here)}/{b.ref(f[1], y - 1, here)}-1" \
            if f[1].values.get(y - 1) and f[1].values.get(y) is not None else None
    if kind == "div" and not f[2].values.get(y):          # e.g. a segment that has ended: no revenue to divide by
        return None
    if kind == "or" and not f[3].values.get(y):
        return None
    if kind == "div":
        return f"={b.ref(f[1], y, here)}/{b.ref(f[2], y, here)}"
    if kind == "or":
        return f"=1-({b.ref(f[1], y, here)}-{b.ref(f[2], y, here)})/{b.ref(f[3], y, here)}"
    if kind == "ref" and f[1] is not None and id(f[1]) in b.at:
        return f"={b.ref(f[1], y, here)}"
    return None


def _volume_specs(rows: list) -> list:
    out, seen = [], set()
    for row in rows:
        if row.f and row.f[0] in ("salary", "staffed_gap"):
            v = row.f[-1] if row.f[0] == "salary" else row.f[1]
            if id(v) not in seen:
                seen.add(id(v))
                out.append(v)
    return out


def _drivers_below(rows: list) -> list:
    """The builds list a line's drivers (its % of revenue, wage inflation...) just before it; in the sheet each
    driver goes just below the line it drives, indented under it."""
    out, pending = [], []
    for row in rows:
        lv = _level(row)
        if lv == 2 and row.kind != "growth" and not (row.f and row.f[0] == "growth"):
            pending.append(row)
            continue
        if lv == 0:
            out += pending
            pending = []
            out.append(row)
            continue
        out.append(row)
        if lv == 1:
            out += pending
            pending = []
    return out + pending


def _lay_out(b: _Book, title: str, rows: list, start: int = FIRST_ROW) -> list:
    """Give every row (and each growth-rate row under a growing input) its Excel row; return the plan of lines."""
    plan, r = [], start
    for row in _drivers_below(rows):
        b.at[id(row)] = (title, r)
        plan.append(("row", row, r))
        r += 1
        if row.f and row.f[0] == "grow":
            b.growth_at[id(row)] = r
            plan.append(("growth", row, r))
            r += 1
    specs = _volume_specs(rows)
    if specs:
        r += 1
        plan.append(("heading", "Workings", r))
        r += 1
        for v in specs:
            b.helpers[id(v)] = (r, r + 1)
            plan += [("volume", v, r), ("staffed", v, r + 1)]
            r += 2
    return plan


def _write_value(ws, cell: str, v, fmt: str, blue: bool = False) -> None:
    ws[cell] = v
    ws[cell].number_format = fmt
    if blue:
        ws[cell].fill = INPUT_FILL


def _write_sheet(ws, b: _Book, plan: list, money: str) -> None:
    here = ws.title
    for kind, item, r in plan:
        if kind == "heading":
            ws.cell(r, 1, item).font = Font(bold=True, underline="single")
            continue
        if kind == "band":                           # REVENUE / COSTS: where each block starts
            for col in range(1, b.width + 2):
                ws.cell(r, col).fill = BAND_FILL
                if item == "COSTS":
                    ws.cell(r, col).border = BAND_TOP
            ws.cell(r, 1, item).font = BAND_FONT
            continue
        if kind == "section":
            ws.cell(r, 1, item).font = BOLD
            continue
        if kind == "row":
            row = item
            fmt = _number_format(row, money)
            lv = _level(row)
            told = f" ({row.basis[0].lower() + row.basis[1:]})" if row.basis and row.basis != "Reported" else ""
            _label(ws, r, row.name + told, lv, bold=row.kind in ("total", "sub"),
                   italic=lv == 2 or (row.f is not None and row.f[0] == "ref"))
            for y in b.years:
                cell = f"{b.col(y)}{r}"
                v = row.values.get(y)
                f = _all_years_formula(b, row, y, here) if row.f else None
                if f is None and row.f and y in b.projected and v is not None:
                    f = _formula(b, row, y, here, r)
                    if f is None:                            # an input or a held number: the number, light blue
                        _write_value(ws, cell, v, fmt, blue=row.f[0] == "input")
                        continue
                if f is not None:
                    ws[cell] = f
                    ws[cell].number_format = fmt
                elif v is not None:
                    _write_value(ws, cell, v, fmt)
                if row.kind in ("total", "sub"):
                    ws[cell].font = BOLD
                    ws[cell].border = TOP_DOUBLE if row.f and row.f[0] == "ebitda" else TOP
                elif lv == 2:
                    ws[cell].font = Font(italic=True)
            if row.kind == "total":
                for c in range(1, b.width + 2):
                    ws.cell(r, c).fill = TOTAL_FILL
        elif kind == "growth":
            row = item
            _label(ws, r, f"{row.name}: growth", 2, italic=True)
            line = b.at[id(row)][1]
            for y in b.years:
                cell = f"{b.col(y)}{r}"
                if y in b.projected:
                    _write_value(ws, cell, row.f[1][y], "0.0%", blue=True)
                elif y - 1 in row.values and y in row.values:
                    ws[cell] = f"={b.col(y)}{line}/{b.col(y - 1)}{line}-1"
                    ws[cell].number_format = "0.0%"
        elif kind == "volume":
            count, days = item[1], item[2]
            _label(ws, r, "Volume" + (f" ({count.name.lower()} × {days.name.lower()})" if days else ""), 1)
            for y in b.years:
                if y in count.values and (days is None or y in days.values):
                    cell = f"{b.col(y)}{r}"
                    ws[cell] = f"={b.ref(count, y, here)}" + (f"*{b.ref(days, y, here)}" if days else "")
                    ws[cell].number_format = "#,##0"
        elif kind == "staffed":
            flex = item[3]
            vol_r = r - 1
            _label(ws, r, "Staffed volume", 1)
            last = b.actual[-1]
            ws[f"{b.col(last)}{r}"] = f"={b.col(last)}{vol_r}"
            ws[f"{b.col(last)}{r}"].number_format = "#,##0"
            for y in b.projected:
                v, vp, sp = f"{b.col(y)}{vol_r}", f"{b.col(y - 1)}{vol_r}", f"{b.col(y - 1)}{r}"
                fl = b.ref(flex, y, here) if flex else "1"
                cell = f"{b.col(y)}{r}"
                ws[cell] = f"=IF({v}<{vp},{sp}+{fl}*({v}-{vp}),MAX({sp},{v}))"
                ws[cell].number_format = "#,##0"


def _head(ws, b: _Book, title: str, case: str, units: str) -> None:
    ws["A1"] = title
    ws["A1"].font = Font(bold=True, size=14, color="861F41")
    ws["A2"] = case
    ws["A3"] = units
    ws.cell(5, 1, "").fill = HEAD_FILL
    for y in b.years:
        c = ws[f"{b.col(y)}5"]
        c.value = f"{y}{'A' if y in b.actual else 'E'}"
        c.font, c.fill, c.alignment = WHITE, HEAD_FILL, Alignment(horizontal="right")
    ws.column_dimensions["A"].width = 52
    for i in range(b.width):
        ws.column_dimensions[get_column_letter(2 + i)].width = 12
    ws.freeze_panes = "B6"


def _case(a, c) -> str:
    out = "Downside case" if a.case == "downside" else "Base case"
    return out + (", simple version" if a.simple or (c is not None and c.simple) else "")


def _write_ltm(ws, b: _Book, ltm, seg: str, rows: dict) -> None:
    """The LTM column of one sheet. rows: {Excel row: the line's name}."""
    head, last = ws[f"{b.ltm}5"], b.col(b.actual[-1])
    head.value, head.font, head.fill, head.alignment = ltm.label, WHITE, HEAD_FILL, Alignment(horizontal="right")
    for r, name in rows.items():
        v, like, cell = ltm.get(seg, name), ws[f"{last}{r}"], ws[f"{b.ltm}{r}"]
        if v is None:
            continue
        cell.value = v
        cell.number_format, cell.font, cell.border = like.number_format, copy(like.font), copy(like.border)


def workbook(a, c=None, company: str = "", ltm=None) -> bytes:
    """The Excel file: a = segment_build.Analysis (computed), c = cost_build.Costs (computed) or None, ltm = ltm.Ltm or
    None."""
    years = list(a.years)
    b = _Book(years, list(a.actual), ltm is not None)
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    used = {"summary"}
    costs = {s.name: s for s in (c.segments if c else [])}
    names = [s.name for s in a.segments] + [n for n in costs if n not in {s.name for s in a.segments}]
    revs = {s.name: s for s in a.segments}
    units = f"{a.units}" if a.units else ""
    sheets = []
    for name in names:
        rs, cs = revs.get(name), costs.get(name)
        title = _sheet_name(name, used)
        rows = (rs.rows if rs else []) + (cs.rows if cs else [])
        plan = _lay_out(b, title, rows)
        if rs and cs:                                        # a blank line between the revenue and the cost build
            k = next(i for i, p in enumerate(plan) if p[0] == "row" and p[1] is cs.rows[0])
            plan = plan[:k] + [(p[0], p[1], p[2] + 1) for p in plan[k:]]
            for p in plan[k:]:
                if p[0] in ("row",):
                    b.at[id(p[1])] = (title, p[2])
                elif p[0] == "growth":
                    b.growth_at[id(p[1])] = p[2]
                elif p[0] == "volume":
                    b.helpers[id(p[1])] = (p[2], p[2] + 1)
        sheets.append((title, plan, name))
    for title, plan, name in sheets:
        ws = wb.create_sheet(title)
        _head(ws, b, f"{company} {name}".strip(), _case(a, c), units)
        _write_sheet(ws, b, plan, a.units)
        if ltm is not None:
            _write_ltm(ws, b, ltm, name, {p[2]: p[1].name for p in plan if p[0] == "row"})
    _write_summary(summary, b, a, c, company, units, revs, costs)
    if ltm is not None:
        _write_ltm(summary, b, ltm, "All", _summary_rows(summary, costs))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _write_summary(ws, b: _Book, a, c, company: str, units: str, revs: dict, costs: dict,
                   start: int = FIRST_ROW, head: bool = True) -> dict:
    """The whole company: each segment's revenue and adjusted EBITDA, linked to its build. Returns the Excel rows
    of the totals: {"rev_total", "growth", "eb_total", "eb_margin"} (the last two only with a cost build)."""
    if head:
        _head(ws, b, f"{company} summary".strip(), _case(a, c), units)
    here = ws.title
    r = start
    seg_rows = []
    for s in a.segments:
        total = next((x for x in s.rows if x.name == f"{s.name} revenue"), None)
        if total is None:
            continue
        _label(ws, r, f"{s.name} revenue", 1)
        for y in b.years:
            if y in total.values:
                ws[f"{b.col(y)}{r}"] = f"={b.ref(total, y, here)}"
                ws[f"{b.col(y)}{r}"].number_format = "#,##0"
        seg_rows.append(r)
        r += 1
    if any(abs(v) > 0.5 for v in a.other.values()):
        _label(ws, r, "Other (reported total less the segments)", 1)
        for y in b.years:
            cell = f"{b.col(y)}{r}"
            if y in b.projected and a.other_share is not None:
                segs = "+".join(f"{b.col(y)}{k}" for k in seg_rows)
                ws[cell] = f"=({segs})*{a.other_share!r}/(1-{a.other_share!r})"
                ws[cell].number_format = "#,##0"
            elif y in a.other:
                _write_value(ws, cell, a.other[y], "#,##0")
        seg_rows.append(r)
        r += 1
    rev_total = r
    ws.cell(r, 1, "Total revenue").font = BOLD
    for y in b.years:
        cell = f"{b.col(y)}{r}"
        ws[cell] = "=" + "+".join(f"{b.col(y)}{k}" for k in seg_rows)
        ws[cell].number_format, ws[cell].font, ws[cell].border = "#,##0", BOLD, TOP
    r += 1
    _label(ws, r, "Growth", 2, italic=True)
    for y in b.years[1:]:
        ws[f"{b.col(y)}{r}"] = f"={b.col(y)}{rev_total}/{b.col(y - 1)}{rev_total}-1"
        ws[f"{b.col(y)}{r}"].number_format = "0.0%"
        ws[f"{b.col(y)}{r}"].font = Font(italic=True)
    out = {"rev_total": rev_total, "growth": r}
    if not c:
        return out
    r += 2
    _label(ws, r - 1, "Adjusted EBITDA by segment", 0, bold=True).font = Font(bold=True, underline="single")
    eb_rows = []
    for name, s in costs.items():
        row = next((x for x in s.rows if x.name == "Adjusted EBITDA"), None)
        if row is None:
            continue
        _label(ws, r, f"{name} adjusted EBITDA", 1)
        for y in b.years:
            if y in row.values:
                ws[f"{b.col(y)}{r}"] = f"={b.ref(row, y, here)}"
                ws[f"{b.col(y)}{r}"].number_format = "#,##0"
        eb_rows.append(r)
        r += 1
    total = c.total("Adjusted EBITDA")
    eb_total = r
    ws.cell(r, 1, "Total adjusted EBITDA").font = BOLD
    for y in b.years:
        cell = f"{b.col(y)}{r}"
        if y in b.actual:
            if y in total:
                _write_value(ws, cell, total[y], "#,##0")       # the 10-K's own total in the actual years
        else:
            ws[cell] = "=" + "+".join(f"{b.col(y)}{k}" for k in eb_rows)
            ws[cell].number_format = "#,##0"
        ws[cell].font, ws[cell].border = BOLD, TOP_DOUBLE
    r += 1
    _label(ws, r, "Adjusted EBITDA margin", 2, italic=True)
    for y in b.years:
        if y in total or y in b.projected:
            ws[f"{b.col(y)}{r}"] = f"={b.col(y)}{eb_total}/{b.col(y)}{rev_total}"
            ws[f"{b.col(y)}{r}"].number_format = "0.0%"
    out.update(eb_total=eb_total, eb_margin=r)
    return out


def _summary_rows(ws, costs: dict) -> dict:
    """{Excel row: the line's name in the app's "All segments" table}."""
    named = {"Other (reported total less the segments)": "Other (the reported total less the segments)",
             "Total adjusted EBITDA": "Adjusted EBITDA"}
    return {r: named.get(t, t) for r in range(FIRST_ROW, ws.max_row + 1) if (t := ws.cell(r, 1).value)}


def _summary_height(a, c) -> int:
    """How many rows _write_summary takes."""
    n = sum(1 for s in a.segments if any(x.name == f"{s.name} revenue" for x in s.rows))
    n += 1 if any(abs(v) > 0.5 for v in a.other.values()) else 0
    n += 2                                                   # total revenue, growth
    if c:
        n += 2 + sum(1 for s in c.segments if any(x.name == "Adjusted EBITDA" for x in s.rows)) + 2
    return n


def one_sheet(ws, a, c=None, company: str = "") -> dict:
    """The Revenue build and Cost build on one sheet: the whole company first (each segment's revenue and adjusted
    EBITDA, the totals, growth and margin), then each segment's revenue build and cost build, every projected year a
    live formula. Returns {"col": {year: column letter}, "rev_total", "growth", "eb_total", "eb_margin"} (Excel
    rows), for other sheets to link to."""
    years = list(a.years)
    b = _Book(years, list(a.actual))
    here = ws.title
    costs = {s.name: s for s in (c.segments if c else [])}
    revs = {s.name: s for s in a.segments}
    names = [s.name for s in a.segments] + [n for n in costs if n not in revs]
    units = f"{a.units}" if a.units else ""
    r = FIRST_ROW + _summary_height(a, c) + 2
    plans = []
    for name in names:
        rs, cs = revs.get(name), costs.get(name)
        rows = (rs.rows if rs else []) + (cs.rows if cs else [])
        if not rows:
            continue
        plan = [("section", name, r), ("band", "REVENUE" if rs else "COSTS", r + 1)] + _lay_out(b, here, rows, r + 2)
        if rs and cs:                                        # a blank line, then the COSTS band
            k = next(i for i, p in enumerate(plan) if p[0] == "row" and p[1] is cs.rows[0])
            band = plan[k][2] + 1
            plan = plan[:k] + [("band", "COSTS", band)] + [(p[0], p[1], p[2] + 2) for p in plan[k:]]
            k += 1
            for p in plan[k:]:
                if p[0] == "row":
                    b.at[id(p[1])] = (here, p[2])
                elif p[0] == "growth":
                    b.growth_at[id(p[1])] = p[2]
                elif p[0] == "volume":
                    b.helpers[id(p[1])] = (p[2], p[2] + 1)
        plans.append(plan)
        r = max(p[2] for p in plan) + 3
    _head(ws, b, f"{company} Segment Analysis: Revenue and Cost Builds".strip(), _case(a, c), units)
    ws.cell(FIRST_ROW - 1, 1, "Whole company").font = WHITE
    out = _write_summary(ws, b, a, c, company, units, revs, costs, head=False)
    for plan in plans:
        _write_sheet(ws, b, plan, a.units)
        for kind, item, row in plan:
            if kind == "section":
                ws.cell(row, 1).font = Font(bold=True, size=12, color="861F41", underline="single")
    out["col"] = {y: b.col(y) for y in years}
    out["items"] = {}                                        # {cost item: [its row in each segment's cost build]}
    for s in (c.segments if c else []):
        for row in s.rows:
            if row.name in s.costs and id(row) in b.at:
                out["items"].setdefault(row.name, []).append(b.at[id(row)][1])
    return out
