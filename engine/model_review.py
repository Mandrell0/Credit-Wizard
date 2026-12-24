"""Milestone 9 step b: checks on a team model by itself (no documents needed).

The workbook is only read, never changed. Each check returns Findings: the tab, the cells, the row's name, what
looks wrong and what to change, in plain English. Nothing here is company-specific: the checks look at the
shape of the model (year columns, actual vs. projected years, formulas vs. typed numbers).

    review(source, name) -> Review       source: a path or bytes of an .xlsx file
"""
from __future__ import annotations

import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.utils import get_column_letter, range_boundaries

from .model_schedules import ours

ERRORS = ("Errors", "Cells that show an Excel error instead of a number.")
STOPS = ("Projections that stop or fall to zero",
         "Rows with actual years that stop being projected part-way, and totals that drop to zero or by more than "
         "half in one projected year.")
LINKS = ("Rows that do not link up",
         "Rows whose actual years come from other tabs but whose projections are typed in, so the two can disagree.")
LINE = ("Projections out of line with history",
        "Margins and \"% of revenue\" lines projected well outside their own past range.")
LABEL = ("Things to label or make consistent",
         "Hidden adjustments inside formulas, and the same ratio averaged over different years on different tabs.")
GROUPS = (ERRORS, STOPS, LINKS, LINE, LABEL)

EXCEL_ERRORS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#NUM!", "#NULL!", "#N/A")
YEAR = re.compile(r"^\s*(?:FY\s*)?((?:19|20)\d{2})\s*([APEFB])?\s*$", re.I)
SHEET_REF = re.compile(r"(?:'([^']+)'|\b([A-Za-z_][\w.]*))!")
CELL_REF = re.compile(r"(?<![A-Za-z!'])\$?([A-Z]{1,3})\$?(\d+)\b")
AVERAGE_ROW = re.compile(r"AVERAGE\(\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)\)", re.I)
ANNUALIZE = re.compile(r"\*\s*1\.333|\*\s*\(?4\s*/\s*3\)?|1\.333[0-9]*\s*\*")
TOTALISH = re.compile(r"\b(total|revenue|sales|ebitda|production|gross profit)\b", re.I)
RATIOISH = re.compile(r"margin|% of|as a % |percent of", re.I)


@dataclass
class Finding:
    group: str           # one of the GROUPS titles
    sheet: str
    cells: str           # e.g. "H7" or "H7:K7"
    row: str             # the row's name in the model
    what: str            # what looks wrong
    fix: str             # the suggested change (the model is not changed)


@dataclass
class Sheet:
    name: str
    years: list          # [(column number, "2026P")] across the top
    first_projected: Optional[int]      # column number of the first projected year, if known
    how_split: str       # how actual and projected years were told apart, for the hover text


@dataclass
class Review:
    name: str
    findings: list = field(default_factory=list)
    sheets: list = field(default_factory=list)
    problems: list = field(default_factory=list)      # could not read the file, etc.

    def by_group(self) -> list:
        return [(g, d, [f for f in self.findings if f.group == g]) for g, d in GROUPS]


# ------------------------------------------------------------------------------------------------ reading

def _year(v) -> Optional[tuple]:
    """(year, suffix) for a year header cell: 2026, '2026P', 'FY2025'. Dates are not headers."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and float(v).is_integer() and 1990 <= v <= 2100:
        return int(v), ""
    if isinstance(v, str):
        m = YEAR.match(v)
        if m:
            return int(m.group(1)), (m.group(2) or "").upper()
    return None


def _label(ws, r: int, before: int) -> str:
    """The row's name: the first text in the columns left of the first year."""
    for c in range(1, max(before, 2)):
        v = ws.cell(r, c).value
        if isinstance(v, str) and v.strip() and not v.startswith("="):
            return re.sub(r"\s+", " ", v).strip()
    return ""


def _is_formula(v) -> bool:
    return (isinstance(v, str) and v.startswith("=")) or (v is not None and not isinstance(v, (str, int, float))
                                                           and v.__class__.__name__.endswith("Formula"))


def _num(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _header(ws) -> list:
    """The row of years across the top: the first row (of the first 40) with the most year cells. ws holds the
    values (years are often formulas such as =C3+1)."""
    best = []
    for r in range(1, min(ws.max_row, 40) + 1):
        cols = []
        for c in range(1, min(ws.max_column, 60) + 1):
            y = _year(ws.cell(r, c).value)
            if y:
                cols.append((c, y))
        ys = [y for _, (y, _) in cols]
        if len(cols) >= 4 and ys == sorted(ys) and len(set(ys)) == len(ys) and len(cols) > len(best):
            best = cols
    return best


def _year_rows(wv) -> dict:
    """Every row that is a row of years ({row: [(column, (year, suffix))]}): blocks lower down the tab often
    have their own, sometimes shifted a column or two."""
    out = {}
    for r in range(1, wv.max_row + 1):
        cols = []
        for c in range(1, min(wv.max_column, 60) + 1):
            y = _year(wv.cell(r, c).value)
            if y:
                cols.append((c, y))
        ys = [y for _, (y, _) in cols]
        if len(cols) >= 4 and ys == sorted(ys) and len(set(ys)) == len(ys):
            out[r] = cols
    return out


def _first_projected(f, header) -> tuple:
    """Where projections start: years marked P/E/F/B; otherwise the column where most rows switch from typed-in
    numbers to formulas."""
    marked = [c for c, (_, s) in header if s in ("P", "E", "F", "B")]
    if marked:
        return marked[0], "years marked P (projected) or A (actual) in the header"
    cols = [c for c, _ in header]
    switches = Counter()
    for r in range(1, f.max_row + 1):
        vals = [f.cell(r, c).value for c in cols]
        typed = [i for i, v in enumerate(vals) if _num(v) is not None]
        if len(typed) < 2:
            continue
        last = max(typed)
        if typed != list(range(min(typed), last + 1)):
            continue
        if last + 1 < len(cols) and _is_formula(vals[last + 1]):
            switches[cols[last + 1]] += 1
    if switches:
        col, n = switches.most_common(1)[0]
        if n >= 3:
            return col, "the column where most rows switch from typed-in numbers to formulas"
    return None, ""


def _load(source):
    data = source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    return (openpyxl.load_workbook(io.BytesIO(data), data_only=False),
            openpyxl.load_workbook(io.BytesIO(data), data_only=True))


def _span(cols: list) -> str:
    """'H7:K7' style text for cells in one row."""
    return ", ".join(cols) if len(cols) <= 2 else f"{cols[0]}:{cols[-1]}"


def _money(v: Optional[float]) -> str:
    if v is None:
        return "n.a."
    a = abs(v)
    if a >= 1e9:
        s = f"{a / 1e9:,.2f}bn"
    elif a >= 1e6:
        s = f"{a / 1e6:,.1f}mm"
    else:
        s = f"{a:,.0f}"
    return ("-" if v < 0 else "") + s


def _pct(v: float) -> str:
    return f"{v * 100:.1f}%"


# -------------------------------------------------------------------------------------------------- checks
DUE_SOON = re.compile(r"(current portion|total current liabilities)", re.I)


def _errors(f, v, out: list) -> None:
    for ws in f.worksheets:
        wv = v[ws.title]
        by_row = defaultdict(list)
        for row in ws.iter_rows():
            for c in row:
                val = wv[c.coordinate].value
                formula = c.value if isinstance(c.value, str) else ""
                if "NA()" in formula.upper().replace(" ", ""):
                    continue                                  # a deliberate #N/A (e.g. chart gaps)
                err = val if isinstance(val, str) and val in EXCEL_ERRORS else (
                    "#REF!" if "#REF!" in formula else None)
                if err:
                    by_row[(c.row, err)].append(c)
        for (r, err), cells in sorted(by_row.items()):
            first_year = min((c.column for c in cells), default=2)
            name = _label(ws, r, first_year) or f"row {r}"
            refs = [c.coordinate for c in cells]
            why = {"#REF!": "a formula points at a cell or tab that was deleted",
                   "#DIV/0!": "a formula divides by zero or by an empty cell",
                   "#VALUE!": "a formula uses text where it needs a number",
                   "#NAME?": "a formula uses a name Excel does not know (often a typo or a missing add-in)",
                   "#N/A": "a lookup did not find what it was looking for"}.get(err, "Excel could not work it out")
            fix = {"#REF!": "Re-point the formula at the right cell, or delete the row if it is no longer used.",
                   "#DIV/0!": "Check the row it divides by; if that row should be blank, wrap the formula in "
                              "IFERROR or an IF that returns \"n.a.\"."}.get(
                err, "Fix the formula so it returns a number.")
            out.append(Finding(ERRORS[0], ws.title, _span(refs), name,
                               f"Shows {err} in {len(refs)} cell{'s' if len(refs) != 1 else ''}: {why}.", fix))


def _layout(header: list, first_year: Optional[int], marked: bool) -> tuple:
    """(columns, {column: label}, actual columns, projected columns) for one row of years."""
    cols = [c for c, _ in header]
    label = {c: _txt(y) for c, y in header}
    if marked:
        proj = [c for c, (_, s) in header if s in ("P", "E", "F", "B")]
    else:
        proj = [c for c, (y, _) in header if first_year is not None and y >= first_year]
    return cols, label, [c for c in cols if c not in proj], proj


def _sheet_checks(ws, wv, sheet: Sheet, year_rows: dict, first_year: Optional[int], marked: bool, out: list,
                  averages: dict, projecting: set) -> None:
    layouts = {r: _layout(h, first_year, marked) for r, h in year_rows.items()}
    by_maturity = any(ours(s) for s in ws.parent.worksheets)
    main = _layout([(c, _year_from(lab)) for c, lab in sheet.years], first_year, marked)
    stops = defaultdict(list)                     # last projected year filled -> [(row, name)]
    annualized = []
    current = main
    for r in range(1, ws.max_row + 1):
        if r in layouts:                          # a row of years: the rows below follow its columns
            current = layouts[r]
            continue
        cols, label, actual, projected = current
        name = _label(ws, r, cols[0])
        fvals = {c: ws.cell(r, c).value for c in cols}
        vals = {c: _num(wv.cell(r, c).value) for c in cols}
        for c in cols:
            if isinstance(fvals[c], str) and ANNUALIZE.search(fvals[c]):
                annualized.append((r, name, ws.cell(r, c).coordinate))
        for c in cols:                              # averages of the same row, for the cross-tab comparison
            m = AVERAGE_ROW.search(fvals[c]) if isinstance(fvals[c], str) else None
            if m and m.group(2) == m.group(4) and name:
                lo, hi = range_boundaries(f"{m.group(1)}1:{m.group(3)}1")[0::2]
                span = [label[k] for k in cols if lo <= k <= hi]
                if span:
                    averages[re.sub(r"[^a-z]+", " ", name.lower()).strip()].append(
                        (ws.title, name, ws.cell(r, c).coordinate, f"{span[0]}-{span[-1]}"))
                break
        if not name or not projected or name.lower().startswith("fiscal year"):
            continue
        # 3. actual years come from other tabs, projections are typed-in growth on the row itself
        hist_tabs = set()
        for c in actual:
            if isinstance(fvals[c], str):
                hist_tabs |= {a or b for a, b in SHEET_REF.findall(fvals[c])}
        hist_tabs.discard(ws.title)
        hist_tabs &= projecting                  # only tabs that have projections of their own can disagree
        if hist_tabs and projected:
            own = 0
            for c in projected:
                fx = fvals[c]
                if not isinstance(fx, str) or SHEET_REF.search(fx):
                    continue
                prev = get_column_letter(c - 1) + str(r)
                if prev in {a + b for a, b in CELL_REF.findall(fx.replace("$", ""))}:
                    own += 1
            if own >= max(1, len(projected) // 2):
                out.append(Finding(LINKS[0], ws.title, f"{ws.cell(r, projected[0]).coordinate}:"
                                                       f"{ws.cell(r, projected[-1]).coordinate}", name,
                                   f"The actual years add up other tabs ({', '.join(sorted(hist_tabs))}), but the "
                                   "projected years grow the last figure by typed-in rates, so this row can "
                                   "disagree with those tabs' own projections.",
                                   "Link the projected years to the same tabs (add up their projections), or "
                                   "explain why the totals are projected separately."))
        hist = [vals[c] for c in actual if vals[c] is not None]
        if len(hist) < 2:
            continue
        # 1. stops being projected part-way
        filled = [c for c in projected if vals[c] is not None or _is_formula(fvals[c])]
        if filled and projected[-1] not in filled:
            last = max(filled)
            if all(c not in filled for c in projected if c > last):
                stops[label[last]].append((r, name))
        if by_maturity and DUE_SOON.match(name):     # it moves with the bonds' due years, not with its own past
            continue
        # 2. a total that drops to zero or by more than half
        if TOTALISH.search(name) and not re.search(r"%|change|growth|margin|ratio|per\b", name, re.I):
            seq = [(c, vals[c]) for c in cols if vals[c] is not None]
            past = [b / a - 1 for (_, a), (cb, b) in zip(seq, seq[1:]) if a and cb in actual]
            for (ca, a), (cb, b) in zip(seq, seq[1:]):
                if cb not in projected or not a or a <= 0:
                    continue
                if b == 0:
                    out.append(Finding(STOPS[0], ws.title, ws.cell(r, cb).coordinate, name,
                                       f"Falls from {_money(a)} in {label[ca]} to zero in {label[cb]}.",
                                       "Usually an input row above stops being projected; fill in its projections "
                                       "so this line carries on."))
                    break
                change = b / a - 1
                if change < -0.4 and (not past or change < min(past) - 0.1):
                    out.append(Finding(STOPS[0], ws.title, ws.cell(r, cb).coordinate, name,
                                       f"Falls {_pct(-change)} in {label[cb]} ({_money(a)} to {_money(b)}); in the "
                                       f"actual years it never fell more than {_pct(-min(past)) if past and min(past) < 0 else '0%'}.",
                                       "Check whether some rows feeding it stop being projected; if the drop is "
                                       "intended, explain why next to the row."))
                    break
        # 4. margins and % of revenue outside their own range
        if RATIOISH.search(name):
            proj = [(c, vals[c]) for c in projected if vals[c] is not None]
            if len(hist) >= 3 and proj and all(abs(x) < 5 for x in hist):
                lo, hi = min(hist), max(hist)
                tol = max(0.02, 0.25 * (hi - lo))
                off = [(c, x) for c, x in proj if x > hi + tol or x < lo - tol]
                if off:
                    c, x = max(off, key=lambda t: abs(t[1] - (hi + lo) / 2))
                    out.append(Finding(LINE[0], ws.title, ws.cell(r, c).coordinate, name,
                                       f"Projected at {_pct(x)} in {label[c]}, against "
                                       + (f"{_pct(lo)} in every actual year." if hi - lo < 1e-9 else
                                          f"{_pct(lo)} to {_pct(hi)} in the actual years."),
                                       "If this is intended (a downside, a new contract, a cost programme), say why "
                                       "next to the row; otherwise bring it back towards the past range."))
    for last, rows in stops.items():
        names = "; ".join(f"{n} (row {r})" for r, n in rows[:8]) + (f"; and {len(rows) - 8} more" if len(rows) > 8
                                                                     else "")
        out.append(Finding(STOPS[0], ws.title, ", ".join(f"row {r}" for r, _ in rows[:8]),
                           f"{len(rows)} row{'s' if len(rows) != 1 else ''}",
                           f"Stop being projected after {last}: {names}. Anything built on them (revenue, "
                           "totals) is understated in the later years.",
                           f"Fill in the projected years after {last} for these rows, the same way as the rows "
                           "that carry on."))
    if annualized:
        rows = sorted({(r, n) for r, n, _ in annualized})
        out.append(Finding(LABEL[0], ws.title, _span([c for _, _, c in annualized][:3] + (
            [annualized[-1][2]] if len(annualized) > 3 else [])),
                           "; ".join(n or f"row {r}" for r, n in rows[:5]) + (" ..." if len(rows) > 5 else ""),
                           f"{len(annualized)} cell{'s' if len(annualized) != 1 else ''} multiply by 1.33 (4/3), "
                           "which usually turns 9 months into a full year. Nothing says so on the row.",
                           "Label these as annualized 9-month figures, and swap in the full-year numbers once "
                           "the 10-K is out."))


def _averages(averages: dict, out: list) -> None:
    for key, uses in averages.items():
        spans = {span for *_, span in uses}
        if len(spans) < 2:
            continue
        where = "; ".join(f"{sheet} {cell}: {span}" for sheet, _, cell, span in uses[:6])
        out.append(Finding(LABEL[0], ", ".join(sorted({s for s, *_ in uses})), ", ".join(c for _, _, c, _ in uses[:6]),
                           uses[0][1],
                           f"The same ratio is averaged over different years on different tabs ({where}).",
                           "Use the same years everywhere, unless a tab has fewer years of history (then say so)."))


def review(source, name: str = "") -> Review:
    """Read the workbook (never changing it) and run every check."""
    res = Review(name or (Path(source).name if not isinstance(source, (bytes, bytearray)) else "model"))
    try:
        f, v = _load(source)
    except Exception as e:                                    # not a workbook, password-protected, damaged
        res.problems.append(f"Could not open the file as an Excel workbook ({type(e).__name__}).")
        return res
    _errors(f, v, res.findings)
    averages = defaultdict(list)
    plans = []
    for ws in f.worksheets:                      # first: where each tab's years and projections are
        if ours(ws):                             # Credit Wizard's schedules: built, not projected by hand
            continue
        header = _header(v[ws.title])
        if not header:
            continue
        fp, how = _first_projected(ws, header)
        marked = any(s in ("P", "E", "F", "B") for _, (_, s) in header)
        first_year = next((y for c, (y, _) in header if c == fp), None)
        sheet = Sheet(ws.title, [(c, _txt(y)) for c, y in header], fp, how)
        res.sheets.append(sheet)
        plans.append((ws, sheet, first_year, marked))
    projecting = {s.name for _, s, *_ in plans if s.first_projected is not None}
    for ws, sheet, first_year, marked in plans:  # then the checks, row by row
        _sheet_checks(ws, v[ws.title], sheet, _year_rows(v[ws.title]), first_year, marked, res.findings,
                      averages, projecting)
    _averages(averages, res.findings)
    order = {g: i for i, (g, _) in enumerate(GROUPS)}
    res.findings.sort(key=lambda x: order[x.group])
    return res


def _year_from(label: str) -> tuple:
    m = YEAR.match(label)
    return int(m.group(1)), (m.group(2) or "").upper()


def _txt(y: tuple) -> str:
    return f"{y[0]}{y[1]}"
