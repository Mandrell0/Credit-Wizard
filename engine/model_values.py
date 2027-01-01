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

import datetime as dt
import io
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Optional
from xml.sax.saxutils import escape

import openpyxl
from openpyxl.utils.datetime import to_excel
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

FMI = "Financial model input"
TOTAL_INTEREST = "Total interest expense (from I/S)"
SHIFT = 30                                   # columns to the right where each loop cell's formula is copied


class CalcError(Exception):
    pass


def projected(ws) -> list:
    """The projected years' columns: from I to the gap before the LTM column (five, or more when the bond matures later)."""
    r = next((r for r in range(1, ws.max_row + 1) if str(ws.cell(r, 3).value or "").strip() == "Fiscal year"), None)
    out, c = [], 9
    while r and ws.cell(r, c).value not in (None, "LTM"):
        out.append(get_column_letter(c))
        c += 1
    return out or list("IJKLM")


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


_SHEET = re.compile(r"<c ([^>]*)>(\s*<f[^>]*(?:/>|>.*?</f>))\s*(?:<v\s*/>|<v>[^<]*</v>)?\s*</c>", re.S)


def with_values(data: bytes, values: Optional[bytes] = None) -> bytes:
    """The workbook with its formulas and, beside each one, the number it gives, as Excel saves it. A file made by the app
    held only formulas until Excel saved it, so a program that reads numbers (this app's model check, a preview) found every
    projection, total and ratio empty. Excel still works everything out again when it opens the file."""
    values = values if values is not None else calculate(data)
    nums = openpyxl.load_workbook(io.BytesIO(values), data_only=True)
    book = openpyxl.load_workbook(io.BytesIO(data), read_only=False)
    paths = {}
    zin = zipfile.ZipFile(io.BytesIO(data))
    rels = dict(re.findall(r'Target="([^"]+)"[^>]*Id="([^"]+)"', zin.read("xl/_rels/workbook.xml.rels").decode("utf-8")))
    rels = {v: k for k, v in rels.items()}
    rels.update({i: t for i, t in re.findall(r'Id="([^"]+)"[^>]*Target="([^"]+)"',
                                             zin.read("xl/_rels/workbook.xml.rels").decode("utf-8"))})
    names = re.findall(r'<sheet [^>]*?r:id="([^"]+)"', zin.read("xl/workbook.xml").decode("utf-8"))
    for name, rid in zip(book.sheetnames, names):
        t = rels[rid]
        paths[t.lstrip("/") if t.startswith("/") else "xl/" + t] = nums[name]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            ws = paths.get(item.filename)
            if ws is not None:
                def put(m, ws=ws):
                    at, f = m.group(1), m.group(2)
                    ref = re.search(r'\br="([A-Z]+\d+)"', at)
                    v = ws[ref.group(1)].value if ref else None
                    if isinstance(v, (dt.datetime, dt.date)):
                        v = to_excel(v)
                    at = re.sub(r'\s*\bt="[^"]*"', "", at)
                    if v is None or 't="dataTable"' in f:
                        return f"<c {at}>{f}</c>"
                    if isinstance(v, str):
                        return f'<c {at} t="str">{f}<v>{escape(v)}</v></c>'
                    return f"<c {at}>{f}<v>{float(v)!r}</v></c>"
                raw = _SHEET.sub(put, raw.decode("utf-8")).encode("utf-8")
            z.writestr(item, raw)
    return out.getvalue()


def no_numbers(data: bytes) -> bool:
    """True for a model whose formulas were never calculated: every projection reads as empty."""
    wb = openpyxl.load_workbook(io.BytesIO(data))
    if FMI not in wb.sheetnames:
        return False
    nums = openpyxl.load_workbook(io.BytesIO(data), data_only=True)[FMI]
    made = [c.coordinate for row in wb[FMI].iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")]
    return len(made) > 50 and all(nums[a].value is None for a in made)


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
    # buybacks held to the cash at hand: the cash pays dividends, which follow the shares left after the buybacks
    shares = [r for r in range(1, ws.max_row + 1) if str(ws.cell(r, 3).value or ws.cell(r, 2).value or "").startswith("Shares at the end of the year")]
    loop += [r for r in range(1, lab[TOTAL_INTEREST]) if shares and r not in loop and isinstance(ws[f"I{r}"].value, str)
             and re.search(rf"\bI{shares[0]}\b.*\*1000", ws[f"I{r}"].value)]
    shadow, years = {}, projected(ws)
    for r in loop:
        for c in years:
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
        if r and all(isinstance(ws[f"{c}{r}"].value, str) and vals.get((FMI.upper(), f"{c}{r}")) is None for c in years):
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
