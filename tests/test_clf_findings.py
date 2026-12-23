"""Cleveland-Cliffs (CLF), a steel maker at the bottom of its cycle, showed these: each test is one fix."""
import re
from types import SimpleNamespace as NS

import pytest

from engine import commentary, debt_stack as ds, deck_premake, deck_report as dr, interpret, model_build as mb
from engine import model_fit as mf, sec_statements as ss, statements as T


def _line(name, role, values, order):
    ln = T.Line(T.IS, name, role, values)
    ln.order = order
    return ln


def test_costs_shown_as_negative_numbers_still_come_off_revenue():
    ys = {2024: 1.0, 2025: 1.1}
    lines = [_line("Revenues", "revenue", {y: 1000 * k for y, k in ys.items()}, 0),
             _line("Cost of goods sold", "operating_cost", {y: -900 * k for y, k in ys.items()}, 1),
             _line("Selling, general and administrative expenses", "operating_cost", {y: -50 * k for y, k in ys.items()}, 2),
             _line("Total operating costs", "subtotal", {y: -950 * k for y, k in ys.items()}, 3),
             _line("Operating income", "subtotal", {y: 50 * k for y, k in ys.items()}, 4)]
    signs = ss._signs(lines)
    assert signs["Cost of goods sold"] == 1 and signs["Selling, general and administrative expenses"] == 1
    for x in lines[1:3]:                                              # and the usual way round, costs shown positive
        x.values = {y: -v for y, v in x.values.items()}
    lines[3].values = {y: -v for y, v in lines[3].values.items()}
    signs = ss._signs(lines)
    assert signs["Cost of goods sold"] == -1


@pytest.mark.parametrize("label, per_share", [
    ("Common shares - par value $0.125 per share", False),
    ("Common stock, $0.01 par value; 200 shares authorized, 100 shares outstanding", False),
    ("Common stock, par value (in dollars per share)", True),
    ("Common stock, shares outstanding (in shares)", True),
    ("Diluted earnings per share", True)])
def test_a_par_value_line_is_dollars_not_a_per_share_figure(label, per_share):
    assert ss._per_share(label) is per_share


END = "2025-12-31"


def _xbrl(facts):
    out = ["<xbrl>"]
    for k, (tag, end, member, v) in enumerate(facts):
        dim = f'<segment><explicitMember dimension="a:X">clf:{member}</explicitMember></segment>' if member else ""
        out.append(f'<context id="c{k}">{dim}<period><instant>{end}</instant></period></context>'
                   f'<us-gaap:{tag} contextRef="c{k}">{v}</us-gaap:{tag}>')
    return "".join(out) + "</xbrl>"


RATE, AMT = "DebtInstrumentInterestRateStatedPercentage", "DebtInstrumentCarryingAmount"
FACTS = [(AMT, END, None, 2_320e6),
         (RATE, END, "A46252029SeniorNotesMember", 0.04625), (AMT, END, "A46252029SeniorNotesMember", 368e6),
         (RATE, END, "A6.8752029SeniorNotesMember", 0.06875), (AMT, "2024-10-22", "A6.8752029SeniorNotesMember", 900e6),
         (RATE, END, "A7.6252034SeniorNotesMember", 0.07625), (AMT, "2025-09-08", "A7.6252034SeniorNotesMember", 500e6),
         (AMT, "2025-10-10", "A7.6252034SeniorNotesMember", 100e6), (AMT, "2024-10-22", "A7.6252034SeniorNotesMember", 600e6),
         ("LineOfCredit", END, "RevolvingCreditFacilityMember", 452e6)]


def test_debt_dated_wrong_in_the_filing_is_found_when_it_makes_the_total():
    st = ds.parse(_xbrl(FACTS), END)
    got = {i.name: (i.amount / 1e3, i.due) for i in st.instruments}
    assert got["4.625% Senior Notes Due 2029"] == (368, 2029)
    assert got["6.875% Senior Notes Due 2029"] == (900, 2029)
    assert got["7.625% Senior Notes Due 2034"] == (600, 2034)
    assert st.total() / 1e3 == 2320 and any(i.floating and i.amount == 452e3 for i in st.instruments)


def test_nothing_is_added_when_the_total_is_not_met():
    st = ds.parse(_xbrl([(AMT, END, None, 2_000e6)] + FACTS[1:]), END)
    assert st.total() / 1e3 == 368


def test_a_due_year_between_the_rate_and_the_word_notes():
    assert ds._label_due(["4.625% 2029 Senior Notes [Member]"], END) == 2029
    assert ds._label_due(["2025 Credit Agreement"], END) is None


def _fit(costs, ltm_cost, rev=1000.0, ltm_rev=1000.0):
    cols = ["D", "E", "F", "G", "H"]
    items = [mf.Item("r", "Revenues", "revenue", "rev", {c: rev for c in cols}, ltm_rev, "growth"),
             mf.Item("c", "Cost of goods sold", "operating_cost", "cost", {c: -rev * x for c, x in zip(cols, costs)},
                     -ltm_rev * ltm_cost, "pct_revenue")]
    b = NS(years=[f"{y}-12-31" for y in range(2021, 2026)], last_year=2025, rev_build=None)
    return mf.Fitted(b, None, [], cols=cols, is_items=items)


def test_a_cost_of_goods_line_is_used_without_a_gross_profit_subtotal():
    f = _fit([0.9] * 5, 0.9)
    f.is_items.append(mf.Item("s", "Selling expenses", "operating_cost", "cost", {"H": -50.0}, None, "pct_revenue"))
    assert mf._costs(f)["H"] == pytest.approx(900) and not mf._no_sales_cost(f)


def test_a_table_cell_that_is_not_a_number_keeps_its_year():
    assert dr.period("LTM Sep-26") == "LTM"
    label, vals = dr._row("Net debt / EBITDA | 1.1x | 1.8x | net cash | 9.8x")
    assert label == "Net debt / EBITDA" and vals == [1.1, 1.8, None, 9.8]


def test_unknown_leverage_is_not_called_deleveraging():
    assert interpret._deleveraging(NS(lev_end=None, lev_ltm=3.0)) is None
    assert interpret._deleveraging(NS(lev_end=2.0, lev_ltm=3.0)) is True
    assert "keeps deleveraging" not in interpret._liens(NS(lev_end=None, lev_ltm=None, secured_room=None, bank_room=None,
                                                            recovery=None, recovery_max=None))


def test_liquidity_that_does_not_move_is_not_called_shrinking():
    y = [NS(year=k, liquidity=1_000_000.0, maturing=0.0, coverage=None) for k in (2026, 2032)]
    text = " ".join(commentary.liquidity(NS(liquidity=y), NS(bond_maturity=NS(year=2032))))
    assert "stays at" in text and "shrinks" not in text


def test_the_revenue_sentence_looks_at_the_last_twelve_months_too():
    assert "growing again" in deck_premake._trend(20444, 18610, 20073)
    assert "falling now" in deck_premake._trend(9313, 11652, 11000)
    assert re.search("shrinking", deck_premake._trend(100, 80, 80))


def test_a_failed_fit_leaves_the_build_as_it_was(monkeypatch):
    b = NS(hist={"revenue": {"H": 1.0, mb.LTM: 2.0}}, notes=[])

    def spoil(b_, *a):
        b_.hist["revenue"].pop(mb.LTM)
        b_.notes.append("x")
        return NS(b=b_, checks=[(False, "no")])
    monkeypatch.setattr(mf, "_build", spoil)
    f = mf.build(b, None, [])
    assert b.hist["revenue"][mb.LTM] == 2.0 and b.notes == [] and mb.LTM not in f.b.hist["revenue"]


def test_inventory_counts_in_current_assets():
    from engine.model_loader import TeamModel
    lines = {k: {"2025A": v} for k, v in (("cash", 57.0), ("receivables", 1442.0), ("other_current_assets", 164.0))}
    m = TeamModel("", "", "", 2025, [], lines, None, {})
    assert m.current_assets("2025A") == 1663
    lines["inventories"] = {"2025A": 4772.0}
    assert m.current_assets("2025A") == 6435


def test_the_template_pays_nothing_out_of_a_loss():
    import io, openpyxl
    from test_model_build import xpo
    ws = openpyxl.load_workbook(io.BytesIO(mb.workbook(xpo())))[mb.IN]
    assert ws["I135"].value == "=MAX(I134,0)*I138" and ws["I141"].value == "=I142*MAX(I29,0)"
