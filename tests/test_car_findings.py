"""What the Avis Budget check of December 2026 found. A company whose vehicles have debt of their own (told by the lines
of its statements, not by name): leverage counts the company's own debt, and the vehicles' depreciation and interest are
costs in EBITDA. Also: due years from the debt note's table, cash in added years, one-offs with no quarterly tag."""
import copy
import html
import io
from types import SimpleNamespace as NS

import openpyxl
import pytest
from test_model_fit import _gather, fitted, ds, mf, ss, PAGES

from conftest import Options, analyze
from engine import calculations as calc
from engine import commentary as cm
from engine import company_ebitda as ce
from engine import model_checks
from engine import model_loader as ml
from engine import sec_facts as sf
from engine import statements as T

pytest.importorskip("formulas")


def _with_vehicles():
    """XPO's own statements, with half of its property, long-term debt, interest and depreciation renamed as a
    vehicle program's: every total still ties."""
    b, _, _ = _gather(False)
    got = ss.annual(1166003, b.years, fetch=False, cache=PAGES)
    lines = got.statements.lines
    for old, new in (("Property and equipment", "Vehicles, net"), ("Long-term debt", "Vehicle debt"),
                     ("Interest expense", "Vehicle interest, net"),
                     ("Depreciation and amortization expense", "Vehicle depreciation")):
        x = next(x for x in lines if x.item == old)
        x.values = {y: v / 2 for y, v in x.values.items()}
        lines.append(T.Line(x.statement, new, x.role, dict(x.values), order=x.order + 0.5))
        for d in (got.ltm, got.signs, got.tags):
            if (x.statement, old) in d:
                d[(x.statement, new)] = d[(x.statement, old)]
        if (x.statement, old) in got.ltm:
            got.ltm[(x.statement, old)] /= 2
            got.ltm[(x.statement, new)] /= 2
    got.cf["fleet_capex"] = {y: v / 2 for y, v in got.cf["capex"].items()}
    return mf.build(b, got, T.layout(got.statements, None), stack=ds.read(1166003, fetch=False, cache=PAGES))


def _loaded(fit):
    from engine import model_values as mv
    data = mv.calculate(mf.workbook(fit))
    return ml.load_team_model(io.BytesIO(data), "x.xlsx"), openpyxl.load_workbook(io.BytesIO(data), data_only=True)


@pytest.fixture(scope="module")
def fleet():
    return _loaded(_with_vehicles())


@pytest.fixture(scope="module")
def plain():
    return _loaded(fitted(False))


def test_leverage_counts_the_companys_own_debt_only(fleet, plain):
    (m, _), (p, _) = fleet, plain
    for k in ("2024A", "2025A"):
        cars = m.lines["vehicle_debt"][k]
        assert cars > 0 and m.total_debt(k) + cars == pytest.approx(p.total_debt(k))
        cost = m.lines["vehicle_interest"][k] + m.lines["vehicle_depreciation"][k]
        assert m.lines["adj_ebitda"][k] + cost == pytest.approx(p.lines["adj_ebitda"][k])
        assert m.lines["interest"][k] + m.lines["vehicle_interest"][k] == pytest.approx(p.lines["interest"][k])
        assert m.lines["capex"][k] == pytest.approx(p.lines["capex"][k] / 2)


def test_the_fleet_model_still_ties_every_year(fleet):
    m, wb = fleet
    assert all(abs(v or 0.0) < 1 for v in m.lines["balance_check"].values())
    assert not model_checks.income_statement_ties(m)                     # EBITDA ties and cash rolls forward
    for a, b in zip(("2026P", "2027P", "2028P"), ("2027P", "2028P", "2029P")):
        moved = m.lines["vehicle_debt"][b] - m.lines["vehicle_debt"][a]
        assert m.lines["vehicle_debt_flow"][b] == pytest.approx(moved, abs=1)
        own = (m.lines["debt_flow"][b] or 0.0) + (m.lines["revolver_flow"][b] or 0.0)
        assert own == pytest.approx(m.total_debt(b) - m.total_debt(a), abs=1)


def test_the_screen_says_what_leverage_leaves_out(fleet, plain):
    for (m, _), some in ((fleet, True), (plain, False)):
        said = cm.vehicle_debt(NS(model=m, periods=[p.key for p in m.periods]))
        assert bool(said) == some
    said = cm.vehicle_debt(NS(model=fleet[0], periods=[p.key for p in fleet[0].periods]))
    assert said.startswith("Leverage here leaves out vehicle debt") and "with vehicle debt included" in said


def test_a_company_without_vehicle_debt_has_no_new_rows(plain):
    m, wb = plain
    ws = wb["Financial model input"]
    labels = {str(ws.cell(r, 3).value) for r in range(1, ws.max_row + 1)}
    assert not [x for x in labels if "ehicle" in x]
    assert not m.lines["vehicle_debt"] and not [r for r in m.read if "ehicle" in r.title]


def _table(*rows):
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return "<us-gaap:LongTermDebtTextBlock contextRef='c'>" + html.escape(f"<table>{body}</table>") + "<"


def _ins(member, name, amount, **kw):
    return ds.Instrument(member, name, amount, **kw)


def _stack(*items):
    st = ds.parse("", "2025-12-31")
    st.instruments = list(items)
    return st


def test_maturities_come_from_the_debt_table():
    rows = ds._table_rows(_table(["", "Maturity Date", "2025"],
                                 ["7.000% euro-denominated Senior Notes", "February 2029", "705"],
                                 ["7.250% euro-denominated Senior Notes", "July 2030", "705"],
                                 ["Floating Rate Term Loan (a)", "July 2032", "1,131"]))
    assert [(r.label, r.due) for r in rows][-1] == ("Floating Rate Term Loan", 2032)
    st = _stack(_ins("A", "7% Euro Notes", 705000.0, coupon=0.07), _ins("B", "7.25% Euro Notes", 705000.0, coupon=0.0725),
                _ins("C", "Floating Term Loan Due August 2027", 1131000.0, floating=True, due=2027))
    ds._from_table(st, rows)
    assert [i.due for i in st.instruments] == [2029, 2030, 2032]      # same amount twice: told apart by the rate
    assert st.instruments[2].name == "Floating Term Loan Due 2032"


def test_an_unclear_table_changes_nothing():
    rows = ds._table_rows(_table(["", "Maturity", "2025"], ["First notes", "May 2028", "500"], ["Second", "May 2031", "500"]))
    st = _stack(_ins("A", "Senior Notes", 500000.0, due=2029))
    ds._from_table(st, rows)
    assert st.instruments[0].due == 2029


def test_subtotals_and_vehicle_debt_are_not_the_companys_own():
    st = _stack(*[_ins(f"N{n}", f"Notes {n}", 1000.0, coupon=0.05 + n / 100, due=2028 + n) for n in range(3)],
                _ins("DebtInsturmentsMember", "Debt Insturments", 3010.0),
                _ins("DebtDueToRentalCarFundingMember", "Debt Due To Rental Car Funding", 14447.0))
    ds._company_only(st, [("LiabilitiesUnderVehiclePrograms", "2025-12-31", [], "1")])
    assert [i.name for i in st.instruments] == ["Notes 0", "Notes 1", "Notes 2"]
    assert [i.name for i in st.fleet] == ["Debt Due To Rental Car Funding"]


def _facts(q_now=None, q_before=None):
    def x(start, end, val, form, fp):
        return dict(start=start, end=end, val=val, form=form, fp=fp, filed="2026-02-20", accn="a", fy=2025)
    rows = [x("2025-01-01", "2025-12-31", 518.0, "10-K", "FY")]
    if q_now is not None:
        rows.append(x("2026-01-01", "2026-09-30", q_now, "10-Q", "Q3"))
    if q_before is not None:
        rows.append(x("2025-01-01", "2025-09-30", q_before, "10-Q", "Q3"))
    return sf.Facts({"cik": 1, "entityName": "X", "facts": {"us-gaap": {"Loss": {"units": {"USD": rows}}}}})


def test_a_fourth_quarter_one_off_stays_in_the_last_twelve_months():
    q = ("2026-09-30", "2026-01-01")
    args = ("Loss", "2025-01-01", "2025-12-31", q)
    assert _facts().ltm(*args) is None                                 # an ordinary line still needs both quarters
    assert _facts().ltm(*args, one_off=True).value == 518.0
    assert _facts(q_before=500.0).ltm(*args, one_off=True).value == 18.0
    assert _facts(q_now=10.0, q_before=500.0).ltm(*args, one_off=True).value == 28.0


class _Model:
    def __init__(self, lines, debt):
        self.lines, self._d = lines, debt

    def total_debt(self, k):
        return self._d.get(k)


def test_cash_in_added_years_follows_the_cash_flow():
    lines = {"cash": {"2030P": 800.0, "2031P": 900.0}, "net_change_cash": {"2031P": 100.0},
             "free_cash_flow": {"2031P": 100.0, "2032P": 120.0, "2033P": 140.0}}
    m = _Model(lines, {k: 5000.0 for k in ("2030P", "2031P", "2032P", "2033P")})
    ml._carry_cash(m, "2031P", "2030P", [2032, 2033])
    assert lines["cash"]["2032P"] == 1020.0 and lines["cash"]["2033P"] == 1160.0


def test_a_failed_test_does_not_say_ebitda_could_fall_a_negative_amount():
    s = NS(periods=["LTM"], name="Base case", kind="base", covenant_tests={"LTM": [NS(
        covenant=NS(name="Interest coverage ratio", direction="min", limit=2.0, kind="maintenance",
                    family="coverage"), family="coverage")]})
    old = cm._test_values
    cm._test_values = lambda *_: ({"LTM": 1.54}, {"LTM": -0.30})
    try:
        said = " ".join(cm.covenant_test(s, NS(scenarios=[s]), 0))
    finally:
        cm._test_values = old
    assert "already fails" in said and "rise 30%" in said and "fall -" not in said


def test_a_blank_ltm_starts_from_the_last_year_with_figures(base, terms, cap, sp):
    m = copy.deepcopy(base)
    for line in m.lines.values():
        if "LTM" in line:
            line["LTM"] = None
    years = calc.liquidity_vs_maturities(m, cap, terms, False)
    last = max(p.key for p in m.periods if p.kind == "A")
    first = years[0]
    assert first.liquidity and first.liquidity >= m.lines["cash"][last]       # not the undrawn revolver alone
    res = analyze([m], terms, cap, sp, Options())
    s = res.scenarios[0]
    assert s.capacity[last].secured and len(s.recovery) == 2
    assert s.recovery[1].recovery_pct < s.recovery[0].recovery_pct            # new secured debt still hurts us


def test_loans_only_the_debt_table_shows_are_added():
    rows = ds._table_rows(_table(["", "Rate", "Maturity", "2025"], ["Non-Vehicle Debt"],
                                 ["Term B Loan", "7.52%", "6/2028", "1,242"], ["First Lien Notes", "12.63%", "7/2029", "1,250"],
                                 ["Exchangeable Notes Due 2030", "5.50%", "10/2030", "425"], ["Vehicle Debt"],
                                 ["Series 2025-1", "5.36%", "6/2028", "500"]))
    st = _stack(_ins("A", "5.5% Exchangeable Notes Due 2030", 360000.0, coupon=0.055, due=2030))
    ds._fill_from_table(st, rows)
    assert [(i.name, i.amount, i.due, i.floating) for i in st.instruments[1:]] == [
        ("Term B Loan Due 2028", 1242000.0, 2028, True), ("First Lien Notes Due 2029", 1250000.0, 2029, False)]
    full = _stack(_ins("A", "First Lien Notes", 1250000.0, due=2029), _ins("B", "Term B Loan", 1242000.0, due=2028))
    ds._fill_from_table(full, rows)
    assert len(full.instruments) == 2                                  # a list that is nearly whole is left alone


def test_an_amount_alone_does_not_move_a_known_year():
    rows = ds._table_rows(_table(["", "Maturity", "2025"], ["Notes", "2029", "2,000"]))
    st = _stack(_ins("A", "6.13% Notes Payable Due February 2033", 2000000.0, coupon=0.06125, due=2033))
    ds._from_table(st, rows)                                           # Carnival has two issues of this size
    assert st.instruments[0].due == 2033


def _release(net, adj):
    rows = [["", "Three Months Ended September 30, |Nine Months Ended September 30,"], ["2026", "2025", "2026", "2025"],
            ["Net income (loss)", *net], ["Adjusted EBITDA (d)", *adj]]
    cells = "".join("<tr>" + "".join(f"<td>{x}</td>" for c in r for x in c.split("|")) + "</tr>" for r in rows)
    return f"<p>(In millions)</p><table>{cells}</table>"


def test_the_companys_own_ebitda_is_read_only_when_net_income_ties(tmp_path):
    full = ("<p>in millions</p><table><tr><td>Year Ended December 31,</td></tr><tr><td>2025</td><td>2024</td></tr>"
            "<tr><td>Net loss</td><td>(995</td><td>)</td><td>(1,817</td><td>)</td></tr>"
            "<tr><td>Adjusted EBITDA (e)</td><td>$</td><td>748</td><td>628</td></tr></table>")
    for name, page in (("a", full), ("b", _release(["199", "360", "28", "(139)"], ["513", "559", "686", "743"]))):
        (tmp_path / "1" / name).mkdir(parents=True)
        (tmp_path / "1" / name / "release.htm").write_text(page, encoding="utf-8")
    years, net = ["2024-12-31", "2025-12-31"], {"2024-12-31": -1817000.0, "2025-12-31": -995000.0}
    assert ce.read(1, years, "2026-09-30", net, tmp_path) == {
        "2024-12-31": 628000.0, "2025-12-31": 748000.0, "LTM": 691000.0}
    assert ce.read(1, years, "2026-09-30", {**net, "2025-12-31": -500000.0}, tmp_path) == {"2024-12-31": 628000.0}


def _inside(lines, one_offs, tag="RestructuringCharges"):
    st = NS(of=lambda _: [NS(item=n, role=r, values={2025: v}) for n, r, v in lines])
    f = NS(b=NS(one_offs=one_offs, sources={"one_off:Restructuring": {"H": f"10-K filed 2026, {tag} (2025)"}}),
           got=NS(statements=st, ltm={}), cols=["H"], ltm_ok=True, inside={})
    old, mf._yr = mf._yr, lambda _: {"H": 2025}
    try:
        mf._inside(f)
    finally:
        mf._yr = old
    return f.inside


def test_restructuring_inside_a_cost_line_is_added_back_once():
    one = [("Restructuring", {"H": 18000.0, mf.LTM: 9000.0})]
    cost = [("Selling, general and administrative", "operating_cost", 957000.0)]
    assert _inside(cost, one) == {"H": 18000.0, mf.LTM: 9000.0}
    assert not _inside(cost + [("Restructuring and other related charges", "one_off", 131000.0)], one)
    assert _inside(cost + [("Reorganization items, net", "one_off", None)], one)   # Hertz's empty old line
    same = [("Restructuring", {"H": 18000.0})]
    assert not _inside(cost + [("Other charges", "one_off", 18000.0)], same)        # the same amount, another name
    assert not _inside(cost, one, "RestructuringCostsAndAssetImpairmentCharges")


def test_the_note_gives_the_companys_own_figure_beside_ours(fleet):
    m = copy.deepcopy(fleet[0])
    m.adj_tab.issuer_reported["2025A"] = 748000.0
    m.lines["vehicle_debt"]["LTM"] = None
    said = cm.vehicle_debt(NS(model=m, periods=[p.key for p in m.periods]))
    assert "the company reports $748mm on its own definition" in said and said.count("x with vehicle debt") == 1
    m.adj_tab.issuer_reported.clear()
    assert "the company reports" not in cm.vehicle_debt(NS(model=m, periods=[p.key for p in m.periods]))
