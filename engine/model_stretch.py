"""More projected years: the model is built for five, and a bond can mature later.

    stretch(wb, extra, rows, blocks=...) -> None

The template has five projected years (columns I to M), a gap, the LTM column and the step columns. The extra years go in
right after the fifth: everything from column N on moves right, every formula that points there follows it, and each new
year is a copy of the year before it, one column on, exactly as when a cell is dragged right in Excel. So a number typed
for the fifth year (a margin, a growth rate, a minimum cash balance) is held after it. Debt is the exception: what falls
due in each extra year comes from the company's list of bonds, and is refinanced."""
from __future__ import annotations

import re
from copy import copy

from openpyxl.comments import Comment
from openpyxl.formula.tokenizer import Token, Tokenizer
from openpyxl.formula.translate import Translator
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

IN = "Financial model input"
FIRST_MOVED = 14                                 # column N: the gap after the fifth projected year (M)
MOST = 7                                         # extra years at most (12 in all): projections further out say little
_REF = re.compile(r"(\$?)([A-Z]{1,3})(\$?\d+)")


def years_needed(last_year: int, maturity) -> int:
    """How many years past the fifth the model needs to reach the bond's maturity year."""
    return min(max(int(maturity) - (last_year + 5), 0), MOST) if maturity else 0


def last_due(stack, last_year: int):
    """The year the company's last bond or loan matures, within reach of the model, or None. stack: debt_stack.Stack."""
    dues = [i.due for i in (stack.instruments if stack is not None else []) if i.due]
    near = [d for d in dues if last_year < d <= last_year + 5 + MOST]
    return max(near) if near else None


def _shift(formula: str, on_input: bool, by: int) -> str:
    """The formula with every reference to the input tab's columns N and beyond moved right."""
    tok = Tokenizer(formula)
    for t in tok.items:
        if t.type != Token.OPERAND or t.subtype != Token.RANGE:
            continue
        sheet, bang, ref = t.value.rpartition("!")
        if (sheet.strip("'") == IN) if bang else on_input:
            t.value = sheet + bang + _REF.sub(
                lambda m: m.group(1) + (get_column_letter(column_index_from_string(m.group(2)) + by)
                                        if column_index_from_string(m.group(2)) >= FIRST_MOVED else m.group(2)) + m.group(3),
                ref)
    return "=" + "".join(t.value for t in tok.items)


def _copy(src, dst, value) -> None:
    dst.value = value
    if src.has_style:
        dst._style = copy(src._style)


def _next(cell, col: int):
    """The cell's content one or more columns on, as Excel fills it right."""
    v = cell.value
    if isinstance(v, str) and v.startswith("="):
        return Translator(v, origin=cell.coordinate).translate_formula(f"{get_column_letter(col)}{cell.row}")
    return v


def _fill(ws, rows, last: int, extra: int, hold: bool = False) -> None:
    """Rows filled right from their last column, `extra` columns on. hold: the app's builds on the Segment analysis tab
    stop at the fifth year, so a cell that reads them keeps its last value."""
    for r in rows:
        src = ws.cell(r, last)
        stay = hold and isinstance(src.value, str) and "'Segment analysis'!" in src.value
        for n in range(1, extra + 1):
            _copy(src, ws.cell(r, last + n), f"={get_column_letter(last + n - 1)}{r}" if stay else _next(src, last + n))


def stretch(wb, extra: int, rows: dict, blocks=(), back: dict = None) -> None:
    """rows: the model's rows by name (rev, ltd_beg, ltd_cur, ltd_cur_pct, ltd_iss_pct, ltd_am, fy; dn = (first, last) row
    of the debt list, or None; early = True when a year holds what falls due in the calendar year before).
    blocks: (tab, first row, last row, last column letter) also filled right (the template's scenario rows and Segment tab).
    back: {row: (its fifth year's column, change in the first extra year, change in the second)}: a slowdown in the last projected
    year ends there instead of being held (engine/story.py)."""
    if extra <= 0:
        return
    ws = wb[IN]
    for sheet in wb.worksheets:                              # 1. every formula follows the columns that move
        for line in sheet.iter_rows():
            for c in line:
                if isinstance(c.value, str) and c.value.startswith("="):
                    c.value = _shift(c.value, sheet is ws, extra)
    top = max(ws.max_column, FIRST_MOVED)                    # 2. the columns move
    for line in range(1, ws.max_row + 1):
        for col in range(top, FIRST_MOVED - 1, -1):
            src = ws.cell(line, col)
            if isinstance(src.value, (ArrayFormula, DataTableFormula)):
                continue
            if src.value is None and not src.has_style and src.comment is None:
                continue
            _copy(src, ws.cell(line, col + extra), src.value)
            if src.comment is not None:
                note = Comment(src.comment.text, src.comment.author, src.comment.height, src.comment.width)
                src.comment = None
                ws.cell(line, col + extra).comment = note
            src.value, src.style = None, "Normal"
    dims = ws.column_dimensions
    for col in range(top, FIRST_MOVED - 1, -1):
        a, b_ = get_column_letter(col), get_column_letter(col + extra)
        if a in dims:
            dims[b_].width = dims[a].width
    last, hold = FIRST_MOVED - 1, not any(t == "Segment analysis" for t, *_ in blocks)
    for n in range(1, extra + 1):
        dims[get_column_letter(last + n)].width = max(dims["M"].width or 0, 13.0)
    _fill(ws, [r for r in range(13, ws.max_row + 1) if ws.cell(r, last).value is not None or ws.cell(r, last).has_style],
          last, extra, hold)                                 # 3. the new years
    for tab, r0, r1, col in blocks:
        _fill(wb[tab], range(r0, r1 + 1), column_index_from_string(col), extra, hold and tab == IN)
    for r, (col, *steps) in (back or {}).items():
        at = column_index_from_string(col)
        for n in range(1, extra + 1):
            step = steps[n - 1] if n <= len(steps) else 0.0
            ws.cell(r, at + n).value = f"={get_column_letter(at + n - 1)}{r}" + (f"+({round(step, 6)})" if step else "")
    R = rows
    for n in range(1, extra + 1):                            # 4. the debt that falls due, and its refinancing
        c, p = get_column_letter(last + n), get_column_letter(last + n - 1)
        due = "0"
        if R.get("dn"):
            a, z = R["dn"]
            due = f"SUMIF($G${a}:$G${z},{c}{R['fy']}{'' if R.get('early') else '+1'},$D${a}:$D${z})"
        pays = round(R.get("installment") or 0.0, 0)           # the term loan's yearly payment goes on
        if pays:
            due = f"MAX({due},{pays})"
        ws[f"{c}{R['ltd_cur_pct']}"] = f"=IFERROR(MIN(1,{due}/{c}{R['ltd_beg']}),0)" if due != "0" else 0
        ws[f"{c}{R['ltd_iss_pct']}"] = f"=IFERROR(({p}{R['ltd_cur']}+{c}{R['ltd_am']})/{c}{R['ltd_beg']},0)"
    out = wb["Output"]                                       # 5. the Output and Projection Explanations tabs
    _fill(out, range(14, out.max_row + 1), 11, extra)
    for n in range(1, extra + 1):
        out.column_dimensions[get_column_letter(11 + n)].width = out.column_dimensions["K"].width
    ex = wb["Projection Explanations"]
    _fill(ex, [r for r in range(3, ex.max_row + 1) if isinstance(ex.cell(r, 8).value, str)
               and ex.cell(r, 8).value.startswith("=")], 8, extra)
