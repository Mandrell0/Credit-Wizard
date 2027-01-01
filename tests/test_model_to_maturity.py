"""The built model: no interest loop, projections until the bond matures, a finished Output tab, and the checks without an
uploaded model."""
import io

import openpyxl
import pytest

from engine import (debt_stack as ds, model_build as mb, model_compare as mc, model_fit as mf, model_stretch as ms,
                    model_values as mv, sec_history as sh, statements as T)
from engine.model_loader import load_team_model
from test_model_build import xpo as gathered
from test_model_fit import _rows, fitted

IN = "Financial model input"


@pytest.fixture(scope="module")
def long():
    pytest.importorskip("formulas")
    f = fitted(builds=False)
    raw = mf.workbook(f, 2033)
    return f, raw, mv.calculate(raw)


def _num(ws, c, r):
    v = ws[f"{c}{r}"].value
    return v if isinstance(v, (int, float)) else None


def test_eight_projected_years_that_balance(long):
    f, raw, vals = long
    assert not mv.unbalanced(vals)
    ws = openpyxl.load_workbook(io.BytesIO(vals), data_only=True)[IN]
    R = _rows(ws)
    assert mv.projected(ws) == list("IJKLMNOP") and ws[f"P{R['Fiscal year  ']}"].value == 2033
    assert ws[f"R{R['Fiscal year  ']}"].value == "LTM"                        # the gap, then the last twelve months
    for c in "NOP":
        assert _num(ws, c, R["Revenue"]) > _num(ws, "M", R["Revenue"])
    m = load_team_model(io.BytesIO(mv.with_values(raw, vals)), "x")
    assert m.periods[-1].key == "2033P" and "LTM" in m.lines["adj_ebitda"]


def test_the_bonds_due_after_the_fifth_year_come_due_and_are_refinanced(long):
    f, _, vals = long
    ws = openpyxl.load_workbook(io.BytesIO(vals), data_only=True)[IN]
    R = _rows(ws)
    due = sum(i.amount for i in f.debt["instruments"] if i.due == 2032)
    if due:
        assert _num(ws, "N", R["Current portion of LT debt"]) == pytest.approx(due, rel=.02)
    total = R["Total debt (including current portion)"]
    assert _num(ws, "P", total) == pytest.approx(_num(ws, "M", total), rel=.001)


def test_no_circular_reference_and_the_switch_still_works(long):
    _, raw, _ = long
    ws = openpyxl.load_workbook(io.BytesIO(raw))[IN]
    assert ws["F7"].value == 0
    text = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and "$F$7" in c.value]
    assert text and all("IF($F$7=1,AVERAGE(" in t and not t.endswith(",0)") for t in text)


def test_past_cash_flows_are_the_10ks(long):
    f, _, vals = long
    ws = openpyxl.load_workbook(io.BytesIO(vals), data_only=True)[IN]
    R = _rows(ws)
    for key, label in (("cfo", "Cash from operating activities"), ("cfi", "Cash from investing activities"),
                       ("cff", "Cash from financing activities")):
        for c, v in f.b.hist[key].items():
            if c in f.cols:
                assert _num(ws, c, R[label]) == pytest.approx(v, abs=1)


def test_the_output_page_is_finished(long):
    _, _, vals = long
    ws = openpyxl.load_workbook(io.BytesIO(vals), data_only=True)["Output"]
    for r in range(5, 10):
        for c in "CGHIJ":
            if (c, r) == ("J", 8):                       # a pension liability has no interest rate
                assert ws["J8"].value == "NA"
                continue
            assert isinstance(ws[f"{c}{r}"].value, (int, float)), f"{c}{r}"
    assert ws["H9"].value == pytest.approx(ws["C9"].value / ws["H4"].value)
    for r in (18, 22, 26, 28, 32, 37, 42, 54, 60, 68, 73):
        assert all(ws.cell(r, c).value is not None for c in range(3, 15)), r
    assert all(ws.cell(74, c).value == 0 for c in range(3, 15))
    assert all(ws[f"F{r}"].border.right.style == "thin" for r in range(16, 79))


def test_stored_numbers_stand_beside_the_formulas(long):
    _, raw, vals = long
    assert mv.no_numbers(raw)
    both = mv.with_values(raw, vals)
    assert not mv.no_numbers(both)
    f, n = (openpyxl.load_workbook(io.BytesIO(both), data_only=x)[IN] for x in (False, True))
    r = _rows(f)["Revenue"]
    assert str(f[f"I{r}"].value).startswith("=") and n[f"I{r}"].value > 0


def test_the_checks_work_with_sec_numbers_and_no_upload(long):
    f, raw, vals = long
    both = mv.with_values(raw, vals)
    assert sh.company_of(both, [("XPO", "XPO, Inc.", 1166003)]) == ("XPO", "XPO, Inc.", 1166003)
    h = sh.history(f.got.statements, "XPO, Inc.")
    res = mc.compare(both, h, "x")
    assert not res.problems and sum(x.group == mc.MATCHES[0] for x in res.findings) > 15
    assert T.layout(f.got.statements, both)


def test_the_template_layout_stretches_too():
    pytest.importorskip("formulas")
    vals = mv.calculate(mb.workbook(gathered(), 2032))
    assert not mv.unbalanced(vals)
    wb = openpyxl.load_workbook(io.BytesIO(vals), data_only=True)
    assert mv.projected(wb[IN]) == list("IJKLMNO")
    assert wb["Segment analysis"]["B1"].value == mb.NO_SEGMENTS


def test_years_and_revolver_sizes():
    assert ms.years_needed(2025, 2028) == 0 and ms.years_needed(2025, 2033) == 3 and ms.years_needed(2025, 2050) == ms.MOST
    fact = ("LineOfCreditFacilityMaximumBorrowingCapacity", "2026-09-30")
    all_ = (*fact, ["us-gaap:RevolvingCreditFacilityMember", "us-gaap:LineOfCreditMember"], "10939000000")
    own = (*fact, ["us-gaap:RevolvingCreditFacilityMember", "gt:FirstLienRevolvingCreditFacilityDue2030Member"], "2750000000")
    assert [v for _, v in ds._revolver_sizes([all_, own], "2026-09-30").values()] == [2750000.0]
    assert [v for _, v in ds._revolver_sizes([all_], "2026-09-30").values()] == [10939000.0]


def test_a_bond_tagged_whole_and_in_parts_is_counted_once_with_its_coupon():
    st = ds.Stack("2026-09-30", "")
    st.instruments = [ds.Instrument("SeniorNotesDue2028Member", "Senior Notes Due 2028", 700e3, due=2028),
                      ds.Instrument("SeniorNotesDue2028ExistingMember", "x", 500e3, coupon=.0475, due=2028),
                      ds.Instrument("SeniorNotesDue2028AdditionalMember", "y", 200e3, due=2028)]
    ds._parts_of(st)
    assert [(i.amount, i.coupon) for i in st.instruments] == [(700e3, .0475)]


def test_stock_with_its_paid_in_capital_is_dollars_and_leases_inside_debt_are_seen():
    from engine.sec_statements import _per_share
    assert not _per_share("Common stock including paid-in capital, 674.3 and 609.7 shares outstanding")
    assert _per_share("Preferred equity, shares outstanding")
    x = ('<context id="a"><entity/><period><instant>2025-12-31</instant></period></context>'
         '<us-gaap:FinanceLeaseLiabilityStatementOfFinancialPositionExtensibleList contextRef="a">'
         'http://fasb.org/us-gaap/2025#{}</us-gaap:FinanceLeaseLiabilityStatementOfFinancialPositionExtensibleList>')
    assert ds.parse(x.format("LongTermDebtNoncurrent"), "2025-12-31").leases_in_debt
    assert not ds.parse(x.format("OtherLiabilitiesNoncurrent"), "2025-12-31").leases_in_debt


def test_a_finished_building_programme_is_not_projected_for_ever():
    b = gathered()
    rev = b.hist["revenue"]
    b.hist["capex"] = {**b.hist["capex"], "F": .27 * rev["F"], "G": .20 * rev["G"], "H": .09 * rev["H"], "O": .07 * rev["O"]}
    mb.capex_assumptions(b)
    assert b.assumptions["capex"].values[0] == pytest.approx(.09)
    b.hist["capex"]["O"] = .2 * rev["O"]                                      # building again: the middle year
    mb.capex_assumptions(b)
    assert b.assumptions["capex"].values[0] == pytest.approx(.20)
