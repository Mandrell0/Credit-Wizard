"""Works out a built model's numbers the way Excel would, so the bond function can use a model the app built from
the company's documents (it reads numbers, and a file written by the app holds only formulas until Excel opens it).

The `formulas` library calculates every formula. The model has one loop on purpose, as the template does: interest
depends on the debt and cash balances, and those depend on net income, which depends on interest. Excel settles it
by calculating again and again; here the income statement's interest lines are held at a guess, the rest of the
model is calculated (no loop is left), and the guess is replaced by what the debt schedule then gives, until it
stops changing. Checked against Excel for XPO, United Rentals and Hertz: every number on the model, Output and
Adjusted EBITDA tabs matched.

Excel data tables (the sensitivity grid's TABLE()) can't be worked out outside Excel: they are left blank here.
"""
from __future__ import annotations

import io
import re
import tempfile
from pathlib import Path

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

FMI = "Financial model input"
PROJ = "IJKLM"
TOTAL_INTEREST = "Total interest expense (from I/S)"
SHIFT = 30                                   # columns to the right where each loop cell's formula is copied


class CalcError(Exception):
    pass


def _labels(ws) -> dict:
    out = {}
    for r in range(1, ws.max_row + 1):
        v = ws.cell(r, 3).value
        if v:
            out.setdefault(str(v).strip(), r)
    return out


def _plain(v):
    if hasattr(v, "value"):
        v = v.value[0, 0]
    if isinstance(v, (bool, int, float)):
        return float(v)
    s = str(v)
    if s.startswith("#") or s in ("<empty>", "empty", ""):
        return None
    try:
        return float(s)
    except ValueError:
        return s


_OFFSET = re.compile(r"OFFSET\(([A-Z]+)\$(\d+),(.+),0\)$")


def _no_offset(data: bytes) -> bytes:
    """The template picks its scenario rows with Excel's OFFSET, which this calculator doesn't have: every projection
    came out blank. The same cell is found with INDEX here (the workbook people download keeps OFFSET)."""
    wb = openpyxl.load_workbook(io.BytesIO(data))
    hit = False
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                m = _OFFSET.match(c.value[1:]) if isinstance(c.value, str) and c.value.startswith("=OFFSET(") else None
                if m:
                    col, r, rows = m.group(1), int(m.group(2)), m.group(3)
                    ends = [int(x) for x in re.findall(r":\$[A-Z]+\$(\d+)", rows)]   # only the scenario block:
                    end = max(ends + [r])                                              # more rows make a loop
                    c.value, hit = f"=INDEX({col}${r}:{col}${end},{rows}+1)", True
    if not hit:
        return data
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def unbalanced(values: bytes) -> dict:
    """{year or "LTM": how far off, in the sheet's thousands} where the model's own Balance check is not zero (beyond
    rounding). Lamar and Charter were built with balance sheets that didn't balance and nothing said so."""
    ws = openpyxl.load_workbook(io.BytesIO(values), data_only=True)[FMI]
    heads, out = {}, {}
    for r in range(1, ws.max_row + 1):
        name = str(ws.cell(r, 3).value or "").strip()
        if name.startswith("Fiscal year") and not name.startswith("Fiscal year end"):
            heads = {c: ws.cell(r, c).value for c in range(4, ws.max_column + 1)}
        elif name == "Balance check":
            out = {(int(h) if isinstance(h, (int, float)) else h): ws.cell(r, c).value for c, h in heads.items()
                   if h and isinstance(ws.cell(r, c).value, (int, float)) and abs(ws.cell(r, c).value) > 1000}
    return out


def calculate(data: bytes, rounds: int = 40, tolerance: float = 0.5) -> bytes:
    """The workbook with every formula replaced by its value (formats and notes kept)."""
    data = _no_offset(data)
    import formulas                                           # only needed here

    wb = openpyxl.load_workbook(io.BytesIO(data))
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, DataTableFormula):
                    c.value = None
                elif isinstance(c.value, ArrayFormula):
                    c.value = c.value.text
    if FMI not in wb.sheetnames:
        raise CalcError("this file has no 'Financial model input' tab")
    ws = wb[FMI]
    lab = _labels(ws)
    if TOTAL_INTEREST not in lab:
        raise CalcError("the interest schedule wasn't found")
    earned = [r for r in range(1, ws.max_row + 1) if str(ws.cell(r, 3).value or "").strip() == "Interest income"]
    refs = [f"I{lab[TOTAL_INTEREST]}"] + ([f"I{earned[-1]}"] if earned else [])    # the interest schedule's row: the
    #                                       income statement above can have a line of the same name (Performance Food)
    loop = [r for r in range(1, lab[TOTAL_INTEREST])
            if isinstance(ws[f"I{r}"].value, str) and any(re.search(rf"\b{x}\b", ws[f"I{r}"].value) for x in refs)]
    shadow = {}
    for r in loop:
        for c in PROJ:
            s = get_column_letter(column_index_from_string(c) + SHIFT)
            ws[f"{s}{r}"] = ws[f"{c}{r}"].value                 # the same formula, off to the side
            shadow[f"{c}{r}"] = f"{s}{r}"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "model.xlsx"
        wb.save(path)
        xl = formulas.ExcelModel().loads(str(path)).finish()
        key = (lambda sheet, a: f"'[model.xlsx]{sheet.upper()}'!{a}")
        guess = {a: 0.0 for a in shadow}
        sol = None
        for _ in range(rounds):
            sol = xl.calculate(inputs={key(FMI, a): v for a, v in guess.items()})
            new = {a: _plain(sol[key(FMI, s)]) or 0.0 for a, s in shadow.items()}
            moved = max((abs(new[a] - guess[a]) for a in guess), default=0.0)
            guess = new
            if moved < tolerance:
                break
        else:
            raise CalcError("the interest and cash loop did not settle")
    vals = {}
    for k, v in sol.items():
        m = re.match(r"'\[[^\]]+\](.+)'!([A-Z]+\d+)$", k)
        if m:
            vals[(m.group(1), m.group(2))] = _plain(v)
    for a, v in guess.items():
        vals[(FMI.upper(), a)] = v
    for name in ("EBITDA", "Net income"):                 # an error here would show as a blank projection on every slide
        r = lab.get(name)
        if r and all(isinstance(ws[f"{c}{r}"].value, str) and vals.get((FMI.upper(), f"{c}{r}")) is None for c in PROJ):
            raise CalcError(f"every projected year of '{name}' (row {r}) comes out as an error, so the projections "
                            "would be blank")
    out = openpyxl.load_workbook(io.BytesIO(data))
    for ws in out.worksheets:
        name = ws.title.upper()
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, (DataTableFormula, ArrayFormula)) or \
                        (isinstance(c.value, str) and c.value.startswith("=")):
                    c.value = vals.get((name, c.coordinate))
    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue()
