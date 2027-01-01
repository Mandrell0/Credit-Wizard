"""Credit Wizard's schedules in the exported model: rows inside Financial model input, what they feed, and the typical format left alone without them."""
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


def _tab(ws, under=""):
    """{label: row}, the first of each (under this heading)."""
    out, first = {}, next((r for r in range(1, ws.max_row + 1) if ws[f"C{r}"].value == under), 1) if under else 1
    for r in range(first, ws.max_row + 1):
        out.setdefault(str(ws[f"C{r}"].value or "").strip(), r)
    return out


def test_without_the_box_the_typical_schedules_stay():
    wb = openpyxl.load_workbook(io.BytesIO(mf.workbook(fitted(builds=False))))
    assert not sch.built_in(wb) and "DEBT SCHEDULE" not in _tab(wb[IN])


def test_every_schedule_is_in_the_models_own_tab_under_its_section(built):
    _, raw, _, _ = built
    wb = openpyxl.load_workbook(io.BytesIO(raw))
    T = _tab(wb[IN])
    assert sch.built_in(wb) and sch.TAB not in wb.sheetnames and sch.OUT not in wb.sheetnames
    order = ["PROPERTY, PLANT & EQUIPMENT", "Depreciation, by when the money was spent", "GOODWILL & INTANGIBLE ASSETS",
             "Amortization expected", "RETAINED EARNINGS", "SHARE REPURCHASES", "DEBT IN THE COMPANY'S DEBT NOTE", "DEBT SCHEDULE"]
    assert [T[x] for x in order] == sorted(T[x] for x in order)
    assert not any("#REF" in str(c.value) or sch.OUT + "!" in str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row)


def test_the_model_balances_and_reads_back(built):
    f, raw, vals, wb = built
    assert not mv.unbalanced(vals)
    assert {"PP&E and depreciation", "Debt and interest"} <= set(f.schedules[0])
    m = load_team_model(io.BytesIO(mv.with_values(raw, vals)), "x")
    assert m.periods[-1].key == "2033P" and "adj_ebitda" in m.lines


def test_the_apps_review_does_not_call_maturities_mistakes(built):
    from engine import model_review
    _, raw, vals, _ = built
    res = model_review.review(mv.with_values(raw, vals))
    assert not res.problems
    assert not [x for x in res.findings if x.row in ("DEBT SCHEDULE", "Total debt") or x.row.lower().startswith("current portion")]


def test_the_projections_tab_sees_the_schedules_it_recommends(built):
    from engine import projection_ways as W
    _, raw, _, wb = built
    f, R = openpyxl.load_workbook(io.BytesIO(raw)), _rows(wb[IN])
    read = lambda label: W.read_projection(f, IN, R[label], 9)
    assert read("Less: Depreciation").way == "ppe_schedule"
    dep = next(k for k in R if k.startswith("Depreciation and amortization") and "%" not in k)
    assert read(dep).way == "ppe_schedule"


def test_property_wears_out_and_never_more_than_there_is(built):
    f, _, _, wb = built
    ws = main = wb[IN]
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
    ws = main = wb[IN]
    T, R = _tab(ws, "DEBT SCHEDULE"), _rows(main)
    for i in f.debt["instruments"]:
        for n, c in enumerate("IJKLMNOP"):
            left = ws[f"{c}{T[i.name]}"].value
            assert left == (0 if i.due and i.due <= f.b.last_year + 1 + n else pytest.approx(i.amount, abs=1)), (i.name, c)
    total = R["Total debt (including current portion)"]
    for c in "IJKLMNOP":
        assert main[f"{c}{total}"].value == pytest.approx(ws[f"{c}{T['Total debt']}"].value, abs=1)


def test_an_input_on_the_tab_moves_the_statements_and_they_still_balance(built):
    f, raw, _, wb = built
    ws = wb[IN]
    T = _tab(ws)
    changed = openpyxl.load_workbook(io.BytesIO(raw))
    for c in "IJKLMNOP":
        changed[IN][f"{c}{T['Share refinanced (the rest is repaid in cash)']}"] = 0.5
    buf = io.BytesIO()
    changed.save(buf)
    vals = mv.calculate(buf.getvalue())
    assert not mv.unbalanced(vals)
    after = openpyxl.load_workbook(io.BytesIO(vals), data_only=True)[IN]
    due = sum(ws[f"{c}{T['Came due in the year']}"].value for c in "IJKLMNOP")
    r = T["Total debt"]
    fell = ws[f"P{r}"].value - after[f"P{r}"].value
    assert 100 < fell <= due / 2 + 2                                          # repaid out of spare cash only, never on the revolver
    assert all(abs(after[f"{c}{T['Commercial paper / revolver']}"].value or 0) < 1 for c in "IJKLMNOP")


def test_an_answer_from_projection_building_is_kept():
    f = fitted(builds=False)
    f.b.assumptions["dep_capex"].answered = True
    f.b.assumptions["payout"].answered = True
    wb = openpyxl.load_workbook(io.BytesIO(mf.workbook(f, schedules=True)))
    assert "Debt and interest" in f.schedules[0]
    assert not {"PP&E and depreciation", "Dividends and shares"} & set(f.schedules[0])
    assert sum("you answered" in k for k in f.schedules[1]) == 2
    R = _rows(wb[IN])
    assert not any(k.startswith("On property owned") for k in R)


def test_buybacks_come_off_paid_in_capital_before_retained_earnings(built):
    _, _, _, wb = built
    main = wb[IN]
    T = _tab(main)
    bought = [main[f"{c}{T['Total repurchases']}"].value for c in "IJKLMNOP"]
    taken = [main[f"{c}{T['Less: Share repurchases and other changes']}"].value for c in "IJKLMNOP"]
    assert max(bought[:3]) > 0 and taken[0] == pytest.approx(0, abs=1)              # XPO still has paid-in capital to use
    assert all(x <= 0.5 for x in taken) and not main[f"I{T['Balance check']}"].value
