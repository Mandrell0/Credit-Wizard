"""The export's projections against the last twelve months, both builds in every model, and lines that must not drop to zero or go
below it (found reviewing Clean Harbors' model)."""
import copy
import io
from types import SimpleNamespace as NS

import openpyxl
import pytest

from engine import auto_builds, model_build as mb, model_fit as mf, model_values as mv

IN = "Financial model input"


def test_the_first_year_follows_the_last_twelve_months_by_quarters_reported():
    assert mb.toward(0.10, 0.04, 3) == pytest.approx([0.085, 0.07, 0.055, 0.04, 0.04])      # the quarter still to come is at its usual level
    assert mb.toward(0.10, 0.04, 2)[0] == pytest.approx(0.07)
    assert mb.toward(0.10, 0.04, 1) == [0.04] * 5
    b = NS(years=["2025-12-31"], ltm_end="2026-09-30", hist={"revenue": {mb.LTM: 1.0}})
    assert mb.quarters_out(b) == 3
    b.ltm_end = "2025-12-31"
    assert mb.quarters_out(b) == 0


def test_a_term_loan_keeps_paying_its_yearly_installment():
    b = NS(maturities=[12.6, 12.6, 12.6, 1400.0, None], years=["2023", "2024", "2025"], hist={"st_debt": {}})
    assert mb.installment(b, 2776.0, 12.6) == 12.6
    b = NS(maturities=[], years=["2023", "2024", "2025"], hist={"st_debt": dict(zip(mb._cols(["2023", "2024", "2025"]), (10.0, 15.0, 12.6)))})
    assert mb.installment(b, 2776.0, 12.6) == 12.6
    b.maturities, b.hist = [900.0, 1500.0], {"st_debt": {}}
    assert mb.installment(b, 2776.0, 0.0) == 0.0


def test_gross_profit_is_worked_out_when_the_10k_gives_only_its_costs():
    def line(name, kind, v, role=""):
        return NS(name=name, kind=kind, role=role, hist={"H": v}, group=NS(members=[]))
    f = NS(cols=["H"], is_items=[line("Revenues", "rev", 100.0), line("Cost of revenues: service revenues", "cost", -55.0),
                                 line("Cost of revenues: product revenues", "cost", -11.0),
                                 line("Selling, general and administrative expenses", "cost", -12.0)], has_gp=False, gp_ours=False)
    mf._own_gross_profit(f)
    assert f.has_gp and [i.kind for i in f.is_items] == ["rev", "cogs", "cogs", "cost"]


def _table(data):
    wb = openpyxl.load_workbook(io.BytesIO(mv.calculate(data)), data_only=True)
    ws, out = wb[IN], {}
    for r in range(13, ws.max_row + 1):
        if ws.cell(r, 3).value:
            out.setdefault(str(ws.cell(r, 3).value), {c: ws[f"{c}{r}"].value for c in "DEFGHIJKLMO"})
    return wb, out


@pytest.fixture(scope="module")
def models():
    """The XPO sample model without your builds, then with the ones made for it."""
    from test_model_fit import fitted
    f = fitted(builds=False)
    b, got = copy.deepcopy(f.b), f.got
    assert auto_builds.into(b, got, f) == "both"
    f2 = mf.build(b, got, f.groups, b.rev_build, b.cost_build, stack=f.stack, extra=f.extra)
    assert all(ok for ok, _ in f2.checks)
    return _table(mf.workbook(f)), _table(mf.workbook(f2)), _table(mf.workbook(f2, schedules=True)), f2


def test_every_model_has_both_builds_in_both_formats_and_they_change_no_number(models):
    (_, plain), (wb, auto), (wb2, _), _ = models
    for book in (wb, wb2):
        text = {str(c.value) for row in book["Segment analysis"].iter_rows() for c in row if c.value}
        assert any("Revenue" in x for x in text) and any("EBITDA" in x for x in text)
    for c in "IJKLM":
        assert auto["Adj. EBITDA"][c] == pytest.approx(plain["Adj. EBITDA"][c], rel=0.01)
        assert abs(auto["Balance check"][c]) < 1


def test_adjusted_ebitda_is_the_adjusted_ebitda_tab(models):
    _, (wb, t), _, _ = models
    tab = wb["Adjusted EBITDA"]
    for col, src in (("G", "D"), ("H", "E")) + ((("O", "F"),) if isinstance(tab["F18"].value, (int, float)) else ()):
        assert t["Adj. EBITDA"][col] == pytest.approx(tab[f"{src}18"].value, abs=1)
    names = [str(wb[IN].cell(r, 3).value) for r in range(13, 60)]
    assert "Stock based compensation" not in names[:names.index("Adj. EBITDA")]


def test_paid_in_capital_stops_at_zero_and_buybacks_are_not_borrowed(models):
    _, (_, t), _, f = models
    way = next(i for i in f.bs_items if i.way == "equity_roll")
    row = t[way.name]
    assert all(row[c] >= min(row["H"], 0) - 1 for c in "IJKLM")
    assert all(abs(t["Balance check"][c]) < 1 for c in "IJKLM")


def test_the_ltm_changes_come_from_last_years_same_quarter(models):
    (wb, t), f = models[1], models[3]
    assert f.got.ltm_end[:10] == "2026-09-30" and f.got.ago_end[:10] == "2025-09-30"
    ago = {k[1]: v for k, v in f.got.ago.items()}
    ar = next(i for i in f.bs_items if i.role == "receivables")
    names = [ln.item for ln, _ in ar.group.members]
    moved = -(ar.ltm - sum(ago[n] for n in names))
    ws, out = wb[IN], wb["Output"]
    rows = [r for r in range(13, ws.max_row + 1) if ws.cell(r, 3).value == ar.name]
    assert ws[f"O{rows[1]}"].value == pytest.approx(moved, abs=1) and moved
    label = next(r for r in range(18, 40) if out.cell(r, 2).value == "Change in Working Capital")
    assert isinstance(out[f"F{label}"].value, (int, float)) and out[f"F{label}"].value
    # the sample has no cash flow page for the newest 10-Q: what needs it says n.a. and not zero
    assert t["Cash from operating activities"]["O"] == t["Capital expenditures"]["O"] == "n.a."
    assert out[f"F{label + 1}"].value == out[f"F{label + 2}"].value == "n.a." and out["F37"].value > 0
    for name in ("SOFR (Secured Overnight Financing Rate) (S)", "Beginning long term debt", "End of period"):
        assert t[name]["O"] not in (None, 0, "n.a."), name


def test_without_last_years_10q_the_ltm_says_na_and_nothing_breaks(models):
    f = copy.deepcopy(models[3])
    f.got.ago = {}
    wb, t = _table(mf.workbook(f))
    out = wb["Output"]
    label = next(r for r in range(18, 40) if out.cell(r, 2).value == "Change in Working Capital")
    assert out[f"F{label}"].value == "n.a."
    assert out["J8"].value == "NA"                                       # a pension pays no coupon
    assert t["Beginning long term debt"]["O"] == "n.a."
    assert t["Accounts receivable"]["O"] > 0 and out["F37"].value > 0
    assert not [c.coordinate for ws in wb for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("#")]
