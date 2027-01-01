"""The revolver is a last resort, maturities are refinanced, and every line is checked against its own history (found in Open Text's model:
cash held at $956mm, debt paid off and 95% of net income bought back, all on a revolver it never uses)."""
import io
from types import SimpleNamespace as NS

import openpyxl
import pytest

from engine import line_check as LC, model_build as MB, model_fit as F


def item(name, tag, kind, hist, ltm=0.0, way=""):
    return NS(name=name, tag=tag, kind=kind, hist=hist, ltm=ltm, way=way, role="", group=None, key=name)


C = ["D", "E", "F", "G", "H"]


def fitted(rv=(0, 0, 0, 0, 0), debt=1000.0, **hist):
    b = NS(hist={k: dict(zip(C, v)) for k, v in hist.items()}, years=[f"{y}-06-30" for y in range(2022, 2027)], last_year=2026)
    return NS(b=b, cols=C, ltm_ok=True, debt={}, stack=None, disposal=None, got=NS(cf={}, cf_ltm={}), is_items=[],
              bs_items=[item("Revolver", "revolver", "cl", dict(zip(C, rv)), rv[-1]), item("Debt", "debt", "ncl", dict.fromkeys(C, debt), debt),
                        item("Current debt", "debt", "cl", dict.fromkeys(C, 36.0), 36.0)])


def test_only_a_company_that_draws_it_most_years_keeps_using_the_revolver(monkeypatch):
    monkeypatch.setattr(F, "_revolver_inside", lambda f: 120.0)          # drawn since the last year end, and in no 10-K
    assert not F.uses_revolver(fitted())
    assert not F.uses_revolver(fitted((0, 50, 0, 0, 0)))
    assert F.uses_revolver(fitted((40, 50, 0, 60, 0))) and F.uses_revolver(fitted((0, 0, 0, 0, 80)))


def test_the_share_refinanced_leaves_out_years_with_a_deal(monkeypatch):
    monkeypatch.setattr(F, "_yr", lambda f: dict(zip(C, f.b.years)))
    monkeypatch.setattr(F, "_bought", lambda f: {"E": 900.0})
    f = fitted(debt_repaid=(0, 500, 400, 10, 200), debt_issued=(0, 5000, 300, 0, 200), sold_business=(0, 0, 0, 0, 0))
    share, why = F.refinanced(f)                                              # 2023 bought a business; 2025 repaid too little to say anything
    assert share == pytest.approx(0.83) and "2024, 2026" in why
    f = fitted(debt_repaid=(0, 500, 400, 0, 0), debt_issued=(0, 5000, 0, 0, 0), sold_business=(0, 0, 2200, 0, 0))
    assert F.refinanced(f)[0] == 1.0 and "bought or sold" in F.refinanced(f)[1]


def test_notes_due_after_the_fiscal_year_ends_are_due_in_the_next_one():
    def note(due, amount=1000.0, month=None):
        return NS(name="n", due=due, amount=amount, due_month=month, source="")
    f = fitted()
    assert [i.due for i in F._fiscal_dues(f, [note(2027), note(2028), note(2029, month=12), note(2029, month=2)], "2026-06-30")] == [2028, 2028, 2030, 2029]
    assert [i.due for i in F._fiscal_dues(f, [note(2027)], "2026-12-31")] == [2027]


def test_a_business_sold_once_is_not_an_income(monkeypatch):
    monkeypatch.setattr(F, "_yr", lambda f: dict(zip(C, f.b.years)))
    monkeypatch.setattr(F, "_bought", lambda f: {"D": 100.0})
    monkeypatch.setattr(F, "_rev", lambda f: dict.fromkeys(C, 10000.0))
    f = fitted(cfi=(-250, -120, 2080, -130, -110), capex=(100,) * 5, sold_business=(0, 0, 2200, 0, 0))
    f.bs_items.append(item("Retained earnings", "re", "eq", {}, way="re_roll"))
    share, why = F._other_investing(f)
    assert share == pytest.approx(-0.002) and "sold once" in why


def test_lines_outside_their_history_are_listed_with_the_reason():
    wb = openpyxl.Workbook()
    ws, ex = wb.active, wb.create_sheet("Projection Explanations")
    ws.title = MB.IN
    rows = [("Fiscal year", list(range(2022, 2032))), ("Revenue", [100000.0] * 10), ("Rent", [5000, 5100, 5200, 5100, 5000] + [5100] * 5),
            ("Marketing", [5000, 5100, 5200, 5100, 5000] + [9000] * 5), ("Goods for resale", [4000, 4100, 4200, 4300, 4100] + [0] * 5)]
    for r, (name, v) in enumerate(rows, 1):
        ws.cell(r, 3).value = name
        for k, x in enumerate(v):
            ws.cell(r, 4 + k).value = x
    ex["C1"], ex["C2"], ex["D2"] = "Marketing % of revenue", "Explanation", "Projection building: a campaign."
    raw = io.BytesIO()
    wb.save(raw)
    got = {o.name: o for o in LC.odd(raw.getvalue())}
    assert set(got) == {"Marketing", "Goods for resale"}
    assert got["Marketing"].why.startswith("Projection building") and not got["Goods for resale"].why and got["Goods for resale"].stops
    assert LC.rows([got["Goods for resale"]])[0]["Reason"].startswith("None given")
