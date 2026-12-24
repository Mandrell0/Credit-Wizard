"""Credit Wizard's schedules in the exported model: the tab, what it feeds, and the typical format left alone without it."""
import io

import openpyxl
import pytest

from engine import model_build as mb, model_fit as mf, model_schedules as sch, model_values as mv
from engine.model_loader import load_team_model
from test_model_fit import _rows, fitted

IN = mb.IN


@pytest.fixture(scope="module")
def built():
    pytest.importorskip("formulas")
    f = fitted(builds=False)
    raw = mf.workbook(f, 2033, schedules=True)
    vals = mv.calculate(raw)
    return f, raw, vals, openpyxl.load_workbook(io.BytesIO(vals), data_only=True)


def _tab(ws):
    """{label: row}, the first of each."""
    out = {}
    for r in range(1, ws.max_row + 1):
        out.setdefault(str(ws[f"C{r}"].value or "").strip(), r)
    return out


def test_without_the_box_there_is_no_schedules_tab():
    wb = openpyxl.load_workbook(io.BytesIO(mf.workbook(fitted(builds=False))))
    assert sch.TAB not in wb.sheetnames
    assert not any("Schedules!" in str(c.value) for row in wb[IN].iter_rows() for c in row)


def test_the_model_balances_and_reads_back(built):
    f, raw, vals, wb = built
    assert not mv.unbalanced(vals)
    assert {"PP&E and depreciation", "Debt and interest"} <= set(f.schedules[0])
    m = load_team_model(io.BytesIO(mv.with_values(raw, vals)), "x")
    assert m.periods[-1].key == "2033P" and "adj_ebitda" in m.lines


def test_the_apps_review_does_not_call_maturities_or_the_new_tab_mistakes(built):
    from engine import model_review
    _, raw, vals, _ = built
    res = model_review.review(mv.with_values(raw, vals))
    assert not res.problems
    assert not [x for x in res.findings if x.sheet == sch.TAB or x.row.lower().startswith("current portion")]


def test_the_projections_tab_sees_the_schedules_it_recommends(built):
    from engine import projection_ways as W
    _, raw, _, wb = built
    f, R = openpyxl.load_workbook(io.BytesIO(raw)), _rows(wb[IN])
    read = lambda label: W.read_projection(f, IN, R[label], 9)
    assert read("Less: Depreciation").way == "ppe_schedule"
    dep = next(k for k in R if k.startswith("Depreciation and amortization") and "%" not in k)
    assert read(dep).way == "ppe_schedule"
    assert not any(W.read_projection(f, IN, r, 9).fed_by == sch.TAB for r in R.values())


def test_property_wears_out_and_never_more_than_there_is(built):
    f, _, _, wb = built
    ws, main = wb[sch.TAB], wb[IN]
    T, R = _tab(ws), _rows(main)
    old = T[f"On property owned at the end of {f.b.last_year}"]
    years = "IJKLMNOP"
    worn = [ws[f"{c}{old}"].value for c in years]
    assert worn == sorted(worn, reverse=True) and worn[-1] >= 0
    assert sum(worn) <= ws[f"H{T['End of period']}"].value + 1
    for c in years:
        parts = sum(ws[f"{c}{r}"].value or 0 for r in range(old, old + 9))
        assert -ws[f"{c}{T['Less: Depreciation']}"].value == pytest.approx(parts, abs=1)
        assert ws[f"{c}{T['End of period']}"].value == pytest.approx(main[f"{c}{R['End of period']}"].value, abs=1)


def test_every_bond_leaves_when_due_and_its_replacement_costs_the_refinancing_rate(built):
    f, _, _, wb = built
    ws, main = wb[sch.TAB], wb[IN]
    T, R = _tab(ws), _rows(main)
    for i in f.debt["instruments"]:
        for n, c in enumerate("IJKLMNOP"):
            left = ws[f"{c}{T[i.name]}"].value
            assert left == (0 if i.due and i.due <= f.b.last_year + 1 + n else pytest.approx(i.amount, abs=1)), (i.name, c)
    total = R["Total debt (including current portion)"]
    for c in "IJKLMNOP":
        assert main[f"{c}{total}"].value == pytest.approx(ws[f"{c}{T['Total debt']}"].value, abs=1)


def test_an_input_on_the_tab_moves_the_statements_and_they_still_balance(built):
    f, raw, _, wb = built
    ws = wb[sch.TAB]
    T = _tab(ws)
    changed = openpyxl.load_workbook(io.BytesIO(raw))
    for c in "IJKLMNOP":
        changed[sch.TAB][f"{c}{T['Share refinanced (the rest is repaid in cash)']}"] = 0.5
    buf = io.BytesIO()
    changed.save(buf)
    vals = mv.calculate(buf.getvalue())
    assert not mv.unbalanced(vals)
    after = openpyxl.load_workbook(io.BytesIO(vals), data_only=True)[sch.TAB]
    due = sum(ws[f"{c}{T['Came due in the year']}"].value for c in "IJKLMNOP")
    r = T["Total debt"]
    assert ws[f"P{r}"].value - after[f"P{r}"].value == pytest.approx(due / 2, abs=2)


def test_an_answer_from_projection_building_is_kept():
    f = fitted(builds=False)
    f.b.assumptions["dep_capex"].answered = True
    f.b.assumptions["payout"].answered = True
    wb = openpyxl.load_workbook(io.BytesIO(mf.workbook(f, schedules=True)))
    assert "Debt and interest" in f.schedules[0]
    assert not {"PP&E and depreciation", "Dividends and shares"} & set(f.schedules[0])
    assert sum("you answered" in k for k in f.schedules[1]) == 2
    R = _rows(wb[IN])
    assert "Schedules!" not in str(wb[IN][f"I{R['Less: Depreciation']}"].value)
