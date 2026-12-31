"""Milestone 10 step e: the Excel download of the Revenue build and Cost build: live formulas that give the app's
numbers, light-blue inputs, no notes."""
import io

import pytest
from openpyxl import load_workbook

from engine import build_excel as X
from engine import cost_build as C
from engine import segment_build as B
from test_segment_build import xpo_guides, xpo_history
from xl_eval import Sheets


def _built(simple=False, case="base", rev_edits=None, cost_edits=None):
    h, guides = xpo_history(), xpo_guides()
    a = B.build(h, guides, simple=simple)
    c = C.build(h, a, guides, simple=simple)
    B.compute(a, rev_edits or {})
    C.compute(c, a, cost_edits or {})
    if case == "downside":
        a = B.downside(a)
        B.compute(a, rev_edits or {})
        c = C.downside(c, a)
        C.compute(c, a, cost_edits or {})
    return a, c


def _mismatches(a, c, data):
    """Every number the app shows, against what the sheet's formulas give."""
    sh, b, bad, n = Sheets(data), X._Book(list(a.years), list(a.actual)), [], 0
    for ws in sh.wb.worksheets[1:]:
        rows = [r for s in a.segments + c.segments if X._sheet_name(s.name, set()) == ws.title for r in s.rows]
        seen = {}
        for r in range(X.FIRST_ROW, ws.max_row + 1):
            name = ws.cell(r, 1).value
            cand = [x for x in rows if x.name == name]
            k = seen.get(name, 0)
            seen[name] = k + 1
            if k >= len(cand):
                continue
            for y, v in cand[k].values.items():
                if v is None:
                    continue
                got = sh.value(ws.title, f"{b.col(y)}{r}")
                n += 1
                if got is None or abs(got - v) > 1e-6 * max(1, abs(v)):
                    bad.append((ws.title, name, y, v, got))
    return bad, n


@pytest.mark.parametrize("simple,case", [(False, "base"), (False, "downside"), (True, "base"), (True, "downside")])
def test_formulas_give_the_apps_numbers(simple, case):
    a, c = _built(simple, case)
    data = X.workbook(a, c, "XPO, Inc.")
    bad, n = _mismatches(a, c, data)
    assert n > 300 and not bad, bad[:5]
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Summary", "North American LTL", "European Transportation", "Corporate"]
    assert wb["North American LTL"]["A2"].value.startswith("Downside case" if case == "downside" else "Base case")


def test_edits_are_carried_and_inputs_drive_the_sheet():
    a0, _ = _built()
    key = next(i.key for i in a0.segments[0].inputs if i.mode == B.GROWTH)
    edits = {key: {y: 0.10 for y in a0.projected}}
    a, c = _built(rev_edits=edits)
    data = X.workbook(a, c, "XPO")
    assert not _mismatches(a, c, data)[0]                           # the changed numbers, as the app shows them
    # change a growth input in the file: everything below it moves, as in Excel
    wb = load_workbook(io.BytesIO(data))
    ws = wb["North American LTL"]
    blue = [c_ for row in ws.iter_rows(min_row=X.FIRST_ROW) for c_ in row
            if c_.fill.fgColor.rgb.endswith("DDEBF7")]
    assert blue and all(not str(c_.value).startswith("=") for c_ in blue)   # inputs are numbers, light blue
    growth = next(c_ for c_ in blue if "growth" in str(ws.cell(c_.row, 1).value))
    rev_r = next(r for r in range(X.FIRST_ROW, ws.max_row + 1) if ws.cell(r, 1).value == "North American LTL revenue")
    col = growth.column_letter
    before = Sheets(data).value(ws.title, f"{col}{rev_r}")
    growth.value = 0.30
    out = io.BytesIO()
    wb.save(out)
    after = Sheets(out.getvalue()).value(ws.title, f"{col}{rev_r}")
    assert after > before


def test_typed_numbers_are_blue_and_past_totals_are_formulas():
    a, c = _built()
    wb = load_workbook(io.BytesIO(X.workbook(a, c, "XPO")))
    for ws in wb.worksheets:
        for row in ws.iter_rows(min_row=X.FIRST_ROW, min_col=2):
            for x in row:
                if x.value is None:
                    continue
                blue = x.font.color is not None and x.font.color.rgb == X.BLUE and x.fill.fgColor.rgb.endswith("DDEBF7")
                assert blue == X.typed(x), (ws.title, x.coordinate, x.value)
    ws = wb["Summary"]
    total = next(r for r in range(X.FIRST_ROW, ws.max_row + 1) if ws.cell(r, 1).value == "Total revenue")
    assert all(str(ws.cell(total, k).value).startswith("=") for k in range(2, 2 + len(a.years)))
    ws = wb["North American LTL"]
    for name in ("Total costs", "Adjusted EBITDA"):
        r = next(r for r in range(X.FIRST_ROW, ws.max_row + 1) if ws.cell(r, 1).value == name)
        assert str(ws.cell(r, 1 + len(a.actual)).value).startswith("="), name


def test_an_average_leaves_out_years_counted_another_way():
    assert C.same_kind({2021: 19138, 2022: 27351, 2023: 447, 2024: 407, 2025: 186}) == [2023, 2024, 2025]
    assert C.same_kind({2021: 900, 2022: 700, 2023: 447, 2024: 407, 2025: 186}) == [2021, 2022, 2023, 2024, 2025]
    assert C.same_kind({2024: 5, 2025: 9}) == [2024, 2025]


def test_no_notes_in_the_file():
    a, c = _built()
    wb = load_workbook(io.BytesIO(X.workbook(a, c, "XPO")))
    for ws in wb.worksheets:
        assert not any(cell.comment for row in ws.iter_rows() for cell in row)
        words = " ".join(str(cell.value) for row in ws.iter_rows() for cell in row if isinstance(cell.value, str))
        assert "10-K" not in words and "p." not in words and "Held at" not in words   # no sources or reasons


def test_revenue_only_file():
    a, _ = _built()
    wb = load_workbook(io.BytesIO(X.workbook(a, None, "XPO")))
    assert "Corporate" not in wb.sheetnames and "Summary" in wb.sheetnames
