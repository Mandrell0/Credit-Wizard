"""A model built by the app, worked out without Excel so the bond function can read it (engine/model_values)."""
import io

import openpyxl
import pytest

from engine import model_fit as mf, model_values as mv
from engine.model_loader import load_team_model

pytest.importorskip("formulas")


@pytest.fixture(scope="module")
def calculated():
    from test_model_fit import fitted
    f = fitted(builds=False)
    return mf.workbook(f), mv.calculate(mf.workbook(f))


def _rows(ws):
    out = {}
    for r in range(1, ws.max_row + 1):
        if ws.cell(r, 3).value:
            out.setdefault(str(ws.cell(r, 3).value).strip(), r)
    return out


def test_every_formula_becomes_a_number_and_the_model_balances(calculated):
    _, data = calculated
    wb = openpyxl.load_workbook(io.BytesIO(data))
    left = [(ws.title, c.coordinate) for ws in wb.worksheets for row in ws.iter_rows() for c in row
            if isinstance(c.value, str) and c.value.startswith("=")]
    assert not left
    ws = wb["Financial model input"]
    row = _rows(ws)
    for c in "DEFGHIJKLM":
        assert abs(ws[f"{c}{row['Balance check']}"].value or 0) < 1, c
    total = row["Total interest expense (from I/S)"]
    paid = [ws[f"{c}{total}"].value for c in "IJKLM"]
    assert all(p and p > 100_000 for p in paid)                    # the loop settled on real interest
    ni = row["Net income"]
    assert all(isinstance(ws[f"{c}{ni}"].value, float) for c in "IJKLM")


def test_the_bond_function_reads_the_calculated_model(calculated, tmp_path):
    _, data = calculated
    path = tmp_path / "XPO model built by Credit Wizard.xlsx"
    path.write_bytes(data)
    m = load_team_model(str(path))
    assert m.company.startswith("XPO") and not [r for r in m.read if r.need == "core" and r.status == "missing"]
    assert m.lines["revenue"]["2026P"] > m.lines["revenue"]["2025A"] > 0
    assert m.lines["interest"]["2026P"] > 100_000
