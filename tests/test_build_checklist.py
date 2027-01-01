"""The checklist every built model is held to, the days payable base, and the story's box."""
import io
from types import SimpleNamespace as NS

import openpyxl
import pytest

from engine import build_checklist as BC, model_fit as F, story


def item(name, hist, kind="cost", role="", way=""):
    return NS(name=name, key=name, hist=hist, kind=kind, role=role, way=way, group=None)


def test_payables_with_accrued_costs_are_measured_against_every_running_cost():
    both = item("Accounts payable and accrued liabilities", {"H": 969.0}, "cl", way="days_payable")
    alone = item("Accounts payable", {"H": 100.0}, "cl", way="days_payable")
    f = NS(has_gp=True, is_items=[item("Cost of sales", {"H": -1200.0}, "cogs"), item("Payroll", {"H": -2140.0}),
                     item("Depreciation", {"H": -600.0}, role="d_and_a")], bs_items=[both, alone])
    assert F._pay_costs(f, both) == {"H": 3340.0} and 365 * 969 / 3340 == pytest.approx(106, abs=0.5)
    assert F._pay_costs(f, alone) == {"H": 1200.0}


def test_the_story_is_one_box_and_nothing_runs_into_the_next_cells():
    ws = openpyxl.Workbook().active
    ws.merge_cells("B4:C6")                                      # the template's own, in the way
    story.box(ws, "B", "H", 20, 29, "word " * 200, 120, center=True)
    a = ws["B20"].alignment
    assert "B20:H29" in [str(r) for r in ws.merged_cells.ranges] and (a.horizontal, a.vertical, a.wrap_text) == ("center", "center", True)
    assert 10 * ws.row_dimensions[20].height >= 15 * (1000 / 120)           # tall enough for all of it
    assert ws["B20"].border.left.style == ws["H29"].border.right.style == "thin"


def model(**rows):
    """A small Financial model input tab: label -> five actual and five projected numbers."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Financial model input"
    for c, y in zip("DEFGHIJKLM", range(2021, 2031)):
        ws[f"{c}15"] = y
        ws[f"{c}15"].number_format = '0"A"' if y < 2026 else '0"P"'
    ws["C15"], ws["F7"] = "Fiscal year", 0
    r = 16
    for name, xs in rows.items():
        ws[f"C{r}"] = name.replace("_", " ")
        for c, x in zip("DEFGHIJKLM", xs or []):
            ws[f"{c}{r}"] = x
            ws[f"{c}{r}"].number_format = "#,##0_);\\(#,##0\\)"
        r += 1
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def ticks(data, **b):
    build = NS(**{**dict(last_year=2025, assumptions={}, rev_build=None, cost_build=None, years=[]), **b})
    return {t.id: t.ok for t in BC.run(data, build)}


def test_the_checklist_sees_what_went_wrong_in_open_text():
    rev = [5e6] * 10
    good = dict(Total_revenue=rev, Cash=[1e6] * 10, Balance_check=[0] * 10, Total_repurchases=[0, 1e5, 2e5, 5e5, 4e5] + [4e5] * 5,
                INTEREST_EXPENSE=None, Total_debt=[6e6] * 10)
    good["Less: Minimum cash balance"] = [None] * 5 + [2e5] * 5
    t = ticks(model(**good))
    assert t["balance"] and t["min_cash"] and t["buybacks"] and t["refinance"] and t["format"] and t["circle"]
    bad = {**good, "Balance_check": [0] * 9 + [5e4], "Less: Minimum cash balance": [None] * 5 + [9.56e5] * 5,
           "Total_repurchases": good["Total_repurchases"][:5] + [9e5] * 5, "Total_debt": [6e6] * 5 + [6e6, 4e6, 3e6, 2e6, 1e6]}
    t = ticks(model(**bad))
    assert [t[k] for k in ("balance", "min_cash", "buybacks", "refinance")] == [False] * 4
    t = ticks(model(**bad), assumptions={k: NS(answered=True) for k in ("min_cash", "buybacks", "issuance")})
    assert [t[k] for k in ("min_cash", "buybacks", "refinance")] == [None] * 3           # what you answered is yours


def test_every_rule_in_the_checklist_is_in_the_reference_table():
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / "MODEL_CHECKLIST.md").read_text(encoding="utf-8")
    assert all(rule in text for _, _, rule, _ in BC.CHECKS) and len({k for k, *_ in BC.CHECKS}) == len(BC.CHECKS)
