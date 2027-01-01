"""A term loan goes down by the yearly payment the 10-K shows; without one the debt schedule stays as it was."""
import io
from types import SimpleNamespace as NS

import openpyxl
import pytest

from engine import model_fit as mf, model_schedules as sch, model_values as mv
from test_model_fit import fitted

LABEL = "Required yearly payment on the term loan"


def _list(*loans):
    return {"instruments": [NS(name=n, amount=a, floating=f) for n, a, f in loans]}


def test_only_a_term_loan_with_a_payment_of_its_size_counts():
    loan, bond, abl = ("Term Loan B", 1000.0, True), ("5% Senior Notes", 800.0, False), ("ABL Facility", 500.0, True)
    assert sch.term_payment(NS(installment=10.0), _list(bond, loan, abl)) == ([1], 10.0)
    assert sch.term_payment(NS(installment=0.0), _list(loan)) == ([], 0.0)
    assert sch.term_payment(NS(installment=10.0), _list(bond, abl)) == ([], 0.0)            # never the revolver
    assert sch.term_payment(NS(installment=300.0), _list(loan)) == ([], 0.0)                 # not a loan's yearly payment


def _rows(f):
    raw = mv.calculate(mf.workbook(f, 2032, schedules=True))
    assert not mv.unbalanced(raw)
    ws, rows = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)["Financial model input"], {}
    start = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 3).value == "DEBT SCHEDULE")
    for r in range(start, ws.max_row + 1):
        rows.setdefault(str(ws.cell(r, 3).value or "").strip(), [ws.cell(r, c).value for c in range(9, 16)])      # 2026 to 2032
    return rows


@pytest.mark.parametrize("two", [False, True])
def test_the_loan_falls_each_year_until_it_is_due(two):
    pytest.importorskip("formulas")
    f = fitted(builds=False)
    loans = [i for i in f.debt["instruments"] if i.floating][:2 if two else 1]
    for i in f.debt["instruments"]:
        if i.floating:
            i.name = ("Term Loan " if i in loans else "Other facility ") + str(f.debt["instruments"].index(i))
    for i in loans:
        i.due = 2030
    before = _rows(f)
    assert not any(k.startswith(LABEL) for k in before)
    owed = sum(i.amount for i in loans)
    f.b.installment = pay = round(0.01 * owed)
    after = _rows(f)
    first = next(v for k, v in after.items() if k.startswith(LABEL))[0]
    for i in loans:
        v, part = after[i.name], i.amount / owed
        assert v[0] == pytest.approx(i.amount - first * part, abs=1)
        assert all(a - b == pytest.approx(pay * part, abs=1) for a, b in zip(v[:3], v[1:4])) and v[4] == 0
    assert after["of which due within a year"][1] == pytest.approx(before["of which due within a year"][1] + pay, abs=2)
    assert after["Came due in the year"][1] == pytest.approx(before["Came due in the year"][1] + pay, abs=2)
