"""Takes the lines out of a built model that are zero (or n.a.) in every year, actual and projected.

A line goes only when that is certain. Its formulas are worked out as algebra, not as numbers: a cell is zero when its formula comes to
zero whatever the rest of the model does (0 x net income, or a change that cancels out), so the line would also be zero in the Best and
Weak cases. A line with one number anywhere, a link to another tab, a total, or that `keep` names stays.

    remove(wb, sheet, keep, stop) -> ([labels removed], ..)  changes the open workbook; every formula, name, list and note that points
                                                           at a row follows it to its new place, and a link to a line taken out is 0
"""
from __future__ import annotations

import re
from fractions import Fraction
from typing import Optional

from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import Token
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

NOTHING = (None, "", "n.a.")
LABEL = 3                                             # the column with the lines' names
ONCE = Fraction(1)
ONE = ""                                              # the constant's key in a linear form
MOST = 400                                            # a form longer than this is kept as one unknown
CELL = re.compile(r"^\$?([A-Z]{1,3})\$?(\d+)$")


def _tokens(formula: str) -> list:
    return [t for t in Tokenizer(formula).items if t.type != Token.WSPACE]


def _split(ref: str) -> tuple:
    """("sheet or ''", "A1" or "A1:B2")"""
    if "!" not in ref:
        return "", ref
    sheet, cells = ref.rsplit("!", 1)
    return sheet.strip("'").replace("''", "'"), cells


class _Algebra:
    """Every cell as a linear form {unknown: coefficient}: {} is certainly zero. Exact fractions: no rounding dust."""

    def __init__(self, wb, filed=lambda *a: False, gone=()):
        self.gone = set(gone)                         # {(tab, row)} already known to be zero
        self.loop = set()
        self.wb, self.known, self.open, self.numbered, self.filed = wb, {}, set(), {}, filed

    def unknown(self, *what) -> dict:
        """A step that isn't plain algebra (a product, a MAX) as one unknown. The same step gets the same short number: spelled out,
        steps inside steps would grow without end."""
        return {("step", self.numbered.setdefault(what, len(self.numbered))): ONCE}

    def cell(self, sheet: str, col: str, row: int) -> dict:
        at = (sheet, col, row)
        if at in self.known:
            return self.known[at]
        if (sheet, row) in self.gone:
            return {}
        if at in self.open:                           # the model's one loop (interest and cash): this cell is an unknown everywhere
            self.loop.add(at)
            return {at: ONCE}
        v = self.wb[sheet][f"{col}{row}"].value if sheet in self.wb.sheetnames else "?"
        if v in NOTHING:
            out = {}
        elif isinstance(v, bool):
            out = {at: ONCE}
        elif isinstance(v, (int, float)):
            # a filed number is a fact; an assumption can change, so two that are equal today don't cancel
            out = {} if not v else {ONE: Fraction(str(v))} if self.filed(*at) else {at: ONCE}
        elif isinstance(v, str) and v.startswith("="):
            self.open.add(at)
            try:
                out = _Reader(self, sheet, _tokens(v)).whole()
            except (_Unsure, RecursionError):
                out = {at: ONCE}
            self.open.discard(at)
            if len(out) > MOST or at in self.loop and out:
                out = {at: ONCE}
        else:
            out = {at: ONCE}
        self.known[at] = out
        return out


class _Unsure(Exception):
    pass


def _add(a: dict, b: dict, k: int = 1) -> dict:
    out = dict(a)
    for x, v in b.items():
        out[x] = out.get(x, 0) + k * v
    return {x: v for x, v in out.items() if v}


def _number(a: dict) -> Optional[Fraction]:
    return Fraction(0) if not a else a[ONE] if set(a) == {ONE} else None


def _name(a: dict) -> tuple:
    return tuple(sorted(((str(x), v) for x, v in a.items())))


class _Reader:
    """Reads one formula (+ - * / and the functions the model uses); anything else is an unknown."""

    def __init__(self, algebra: _Algebra, sheet: str, tokens: list):
        self.a, self.sheet, self.t, self.i = algebra, sheet, tokens, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self):
        self.i += 1
        return self.t[self.i - 1]

    def whole(self) -> dict:
        out = self.compare()
        if self.peek() is not None:
            raise _Unsure
        return out

    def compare(self) -> dict:
        out = self.sum()
        while (t := self.peek()) is not None and t.type == Token.OP_IN and t.value in ("=", "<", ">", "<=", ">=", "<>", "&"):
            op = self.take().value
            out = self.a.unknown(op, _name(out), _name(self.sum()))
        return out

    def sum(self) -> dict:
        out = self.product()
        while (t := self.peek()) is not None and t.type == Token.OP_IN and t.value in "+-":
            k = 1 if self.take().value == "+" else -1
            out = _add(out, self.product(), k)
        return out

    def product(self) -> dict:
        out = self.unary()
        while (t := self.peek()) is not None and t.type == Token.OP_IN and t.value in "*/^":
            op = self.take().value
            right = self.unary()
            a, b = _number(out), _number(right)
            if op == "*" and (a is not None or b is not None):
                k, form = (a, right) if a is not None else (b, out)
                out = {x: v * k for x, v in form.items()} if k else {}
            elif op == "/" and (not out or b):
                out = {x: v / b for x, v in out.items()} if out else {}
            else:
                out = self.a.unknown(op, _name(out), _name(right))
        return out

    def unary(self) -> dict:
        t = self.peek()
        if t is not None and t.type == Token.OP_PRE:
            k = -1 if self.take().value == "-" else 1
            return {x: v * k for x, v in self.unary().items()}
        out = self.atom()
        while (t := self.peek()) is not None and t.type == Token.OP_POST:
            self.take()
            out = {x: v / 100 for x, v in out.items()}
        return out

    def atom(self) -> dict:
        t = self.peek()
        if t is None:
            raise _Unsure
        self.take()
        if t.type == Token.PAREN and t.subtype == Token.OPEN:
            out = self.compare()
            self.close()
            return out
        if t.type == Token.OPERAND:
            if t.subtype == Token.NUMBER:
                v = Fraction(t.value)
                return {ONE: v} if v else {}
            if t.subtype == Token.RANGE:
                sheet, cells = _split(t.value)
                m = CELL.match(cells)
                if m:
                    return self.a.cell(sheet or self.sheet, m[1], int(m[2]))
            return {("text", t.value, self.sheet): ONCE}
        if t.type == Token.FUNC and t.subtype == Token.OPEN:
            return self.function(t.value.rstrip("(").upper())
        raise _Unsure

    def close(self) -> None:
        t = self.peek()
        if t is None or t.subtype != Token.CLOSE:
            raise _Unsure
        self.take()

    def function(self, name: str) -> dict:
        args = []
        while (t := self.peek()) is not None and t.subtype != Token.CLOSE:
            if t.type == Token.SEP:
                self.take()
                continue
            if t.type == Token.OPERAND and t.subtype == Token.RANGE and ":" in t.value and name in ("SUM", "AVERAGE", "MIN", "MAX"):
                self.take()
                sheet, cells = _split(t.value)
                ends = [CELL.match(x) for x in cells.split(":")]
                if len(ends) != 2 or not all(ends):
                    raise _Unsure
                cols = [column_index_from_string(m[1]) for m in ends]
                args += [self.a.cell(sheet or self.sheet, get_column_letter(c), r) for c in range(min(cols), max(cols) + 1)
                         for r in range(int(ends[0][2]), int(ends[1][2]) + 1)]
                continue
            args.append(self.compare())
        self.close()
        if name == "SUM" or name in ("N", "ROUND", "ABS", "IFERROR") and args and not args[0] and (name != "IFERROR" or len(args) < 2 or not args[1]):
            out = {}
            for x in args if name == "SUM" else []:
                out = _add(out, x)
            return out
        if name in ("AVERAGE", "MIN", "MAX"):
            if not any(args):
                return {}
            nums = [_number(x) for x in args]
            if name != "AVERAGE" and all(n is not None for n in nums):
                v = (min if name == "MIN" else max)(nums)
                return {ONE: v} if v else {}
        if name == "N" and len(args) == 1:
            return args[0]
        if name == "IF" and len(args) == 3 and not args[1] and not args[2]:
            return {}
        return self.a.unknown(name, tuple(_name(x) for x in args))


def _empty(wb, ws, algebra: _Algebra, r: int) -> bool:
    """True when the row holds a line that is zero or n.a. in every column."""
    cells = [(get_column_letter(c), v) for c in range(LABEL + 1, ws.max_column + 1) if (v := ws.cell(r, c).value) not in (None, "n.a.")]
    for _, v in cells:                                # the numbers first: most lines stop here
        if isinstance(v, str) and ("!" in v or not v.startswith("=")) or not isinstance(v, (str, int, float)) or v and not isinstance(v, str):
            return False
    for c, _ in cells:                                # a form met inside the model's loop can hide a zero: worked out again on its own
        if algebra.cell(ws.title, c, r) and _Algebra(wb, algebra.filed, algebra.gone).cell(ws.title, c, r):
            return False
    return any(ws.cell(r, c).value is not None for c in range(LABEL + 1, ws.max_column + 1))


def _new_row(gone: list, r: int) -> int:
    return r - sum(1 for g in gone if g < r)


def _cells(cells: str, gone: list) -> str:
    """One reference (A1 or A1:B9, with or without $) after the rows in gone are out: "0" for a cell that is gone."""
    out = set(gone)
    ends = [re.match(r"^(\$?[A-Z]{1,3}\$?)(\d+)$", x) for x in cells.split(":")]
    if not all(ends):
        return cells
    rows = [int(m[2]) for m in ends]
    if len(rows) == 1:
        return "0" if rows[0] in out else f"{ends[0][1]}{_new_row(gone, rows[0])}"
    left = [r for r in range(min(rows), max(rows) + 1) if r not in out]
    if not left:
        return "0"
    return f"{ends[0][1]}{_new_row(gone, left[0])}:{ends[1][1]}{_new_row(gone, left[-1])}"


def _moved(formula: str, here: str, gone: dict, change=None) -> str:
    """A formula on the tab `here` after the rows in gone ({tab: rows}) are out. change: what happens to one reference (_cells)."""
    change = change or _cells
    if not any(n == here or n in formula for n in gone):
        return formula
    t = Tokenizer(formula)
    for x in t.items:
        if x.type == Token.OPERAND and x.subtype == Token.RANGE:
            sheet, cells = _split(x.value)
            if (sheet or here) in gone:
                new = change(cells, gone[sheet or here])
                x.value = new if not sheet or new == "0" else x.value.rsplit("!", 1)[0] + "!" + new
    return "=" + "".join(x.value for x in t.items)


def _points_only_at(formula, here: str, sheet: str, rows: set) -> bool:
    if not (isinstance(formula, str) and formula.startswith("=")):
        return False
    refs = [_split(x.value) for x in Tokenizer(formula).items if x.type == Token.OPERAND and x.subtype == Token.RANGE]
    return bool(refs) and all((s or here) == sheet and (m := CELL.match(c)) and int(m[2]) in rows for s, c in refs)


def _take_out(ws, gone: list) -> None:
    out, cells = set(gone), {}
    for (r, c), cell in sorted(ws._cells.items()):
        if r in out:
            continue
        cell.row = _new_row(gone, r)
        cells[(cell.row, c)] = cell
    ws._cells = cells


def _everywhere(wb, sheet: str, rows: dict, change, said) -> None:
    """Every formula, list, name, table and "(row 57 of ...)" that points at a row that moves. rows: {tab: what `change` needs}."""
    for w in wb.worksheets:
        for row in w.iter_rows():
            for c in row:
                v = c.value
                if isinstance(v, str) and v.startswith("="):
                    c.value = _moved(v, w.title, rows, change)
                elif isinstance(v, ArrayFormula):
                    v.text = _moved(v.text, w.title, rows, change)
                    v.ref = change(v.ref, rows[w.title]) if w.title in rows else v.ref
                elif isinstance(v, DataTableFormula) and w.title in rows:
                    for k in ("ref", "r1", "r2"):
                        if getattr(v, k, None):
                            setattr(v, k, change(getattr(v, k), rows[w.title]))
                elif isinstance(v, str) and "(row " in v:
                    c.value = said(v)
        if w.title in rows:
            for d in w.data_validations.dataValidation:
                for k in ("formula1", "formula2"):
                    x = getattr(d, k, None)
                    if x and re.match(r"^\$?[A-Z]", x):
                        setattr(d, k, change(x, rows[w.title]))
    for name in list(wb.defined_names):
        d = wb.defined_names[name]
        if f"'{sheet}'!" not in (d.attr_text or ""):
            continue
        left = [f"'{sheet}'!{x}" for p in d.attr_text.split(",") if (x := change(_split(p)[1], rows[sheet])) != "0"]
        if left:
            d.attr_text = ",".join(left)
        else:
            del wb.defined_names[name]


def _down(r: int, room: dict) -> int:
    return r + sum(n for at, n in room.items() if at < r)


def make_room(wb, sheet: str, room: dict):
    """Empty rows put into a tab: room is {row: how many after it}. Everything that points at a row below follows it. Returns the
    function that gives a row's new number."""
    ws = wb[sheet]
    new = lambda r: _down(r, room)                                # noqa: E731

    def change(cells: str, _) -> str:
        return ":".join(f"{m[1]}{new(int(m[2]))}" if (m := re.match(r"^(\$?[A-Z]{1,3}\$?)(\d+)$", x)) else x for x in cells.split(":"))

    def said(text: str) -> str:
        return re.sub(rf"\(row (\d+) of '{re.escape(sheet)}'\)", lambda m: m[0].replace(m[1], str(new(int(m[1])))), text)

    _everywhere(wb, sheet, {sheet: room}, change, said)
    cells = {}
    for (r, c), cell in sorted(ws._cells.items()):
        cell.row = new(r)
        cells[(cell.row, c)] = cell
    ws._cells = cells
    return new, said


def remove(wb, sheet: str, keep: set, stop: int, lists: tuple = (), ahead: tuple = (), also: set = frozenset()) -> tuple:
    """keep: rows that stay whatever they hold. stop: the first row not looked at (the sensitivity and scenario tables). lists: tabs
    that give one row to each line (its assumption): the row goes with the line. ahead: the projected columns. also: rows that go whatever
    they hold. Returns (the names of the lines taken
    out, a function that corrects the row numbers in a sentence)."""
    ws = wb[sheet]
    first = next((r for r in range(1, stop) if str(ws.cell(r, LABEL).value or "").startswith("Fiscal year")), 1)
    lines = [r for r in range(first, stop) if r not in keep and (n := ws.cell(r, LABEL)).value and not n.font.bold
             and not str(n.value).startswith("Fiscal year")]
    gone, more = [], True
    while more:                                       # a line can hang on one that has just gone
        algebra = _Algebra(wb, lambda s, c, r: s == sheet and r > first and c not in ahead, {(sheet, r) for r in gone})
        more = [r for r in lines if r not in gone and _empty(wb, ws, algebra, r)]
        gone = sorted(gone + more)
    if not gone and not also:
        return [], str
    names = [str(ws.cell(r, LABEL).value).strip() for r in gone]
    out = set(gone) | set(also)
    # a heading with no line left under it goes too, with the empty row after it
    blank = lambda r: all(ws.cell(r, c).value is None for c in range(LABEL, ws.max_column + 1))     # noqa: E731
    alone = lambda r: ws.cell(r, LABEL).value and all(ws.cell(r, c).value is None for c in range(LABEL + 1, ws.max_column + 1))     # noqa: E731
    for r in range(first, stop):
        if r in out or r in keep or not alone(r):
            continue
        n = r + 1
        while n < stop and n in out:
            n += 1
        if n > r + 1 and (n >= stop or blank(n)):
            out |= {r} | ({n} if n < stop else set())
    kept_blank = False                                # never two empty rows in a row where a group of lines went
    for r in range(first, stop):
        if r in out:
            continue
        if blank(r) and kept_blank and r - 1 in out:
            out.add(r)
        kept_blank = blank(r)
    rows = {sheet: sorted(out)}
    for t in lists:
        if t in wb.sheetnames:
            mine = [r for r in range(1, wb[t].max_row + 1) if any(_points_only_at(wb[t].cell(r, c).value, t, sheet, set(gone))
                                                                 for c in range(1, wb[t].max_column + 1))]
            if mine:                                   # the line's row, "Explanation" under it, and the empty row after
                rows[t] = sorted({n for r in mine for n in ([r, r + 1, r + 2] if wb[t].cell(r + 1, 2).value == "Explanation" else [r])})

    def said(text: str) -> str:                       # "(row 57 of 'Financial model input')"
        return re.sub(rf"\s?\(row (\d+) of '{re.escape(sheet)}'\)", lambda m: "" if int(m[1]) in out else
                      m[0].replace(m[1], str(_new_row(rows[sheet], int(m[1])))), text)

    _everywhere(wb, sheet, rows, _cells, said)
    for t, g in rows.items():
        _take_out(wb[t], g)
    return names, said
