"""What the Newell, NRG and Match Group runs of 23 December 2026 found, one test for each kind of mistake."""
import datetime as dt
from types import SimpleNamespace as NS

import pytest

from engine import debt_stack as DS, model_build as MB, model_fit as F

END = "2026-09-30"


def _list(*rows):
    return DS.Stack(END, "", [DS.Instrument(m, m, a, coupon=c, due=d) for m, a, c, d in rows])


def _whole(v):
    return [("LongTermDebt", END, [], str(v * 1000))]


def test_partial_subtotals_are_not_debt():
    st = _list(("NotesA", 600.0, .05, 2030), ("NotesB", 400.0, .06, 2032), ("LoanC", 100.0, .03, 2045),
               ("RecourseDebt", 1000.0, None, None), ("LightningDebt", 100.0, None, None))
    DS._drop_subtotals(st, _whole(1100.0))
    assert st.total() == 1100.0 and "RecourseDebt" in st.notes[0]


def test_unnamed_debt_stays_when_the_total_does_not_say_it_is_a_subtotal():
    rows = ("NotesA", 600.0, .05, 2030), ("OtherDebt", 50.0, None, None)
    for total in (650.0, 900.0):
        st = _list(*rows)
        DS._drop_subtotals(st, _whole(total))
        assert st.total() == 650.0


def test_a_kind_of_debt_beside_its_own_bonds_is_counted_once():
    st = _list(("NRGTaxExemptBondsDue2038", 59.0, .0125, 2038), ("NRGTaxExemptBondsDue2040", 57.0, .0125, 2040),
               ("TaxExemptBondsMember", 116.0, None, None))
    DS._drop_subtotals(st, [])
    assert st.total() == 116.0


def _debt(beg, cur, now, dues=None):
    b = NS(assumptions={}, maturities=[], last_year=2025, ltm_end=END)
    MB.debt_path(b, beg, cur, now, dues)
    iss, cp, out = b.assumptions["issuance"].values, b.assumptions["current_portion"].values, []
    for t in range(5):                                       # as the model's debt schedule works it out
        cur = beg * cp[t]
        beg = beg - cur + beg * iss[t]
        out.append((beg + cur, cur))
    return out, b.assumptions["issuance"].why


def test_the_first_projected_year_ends_at_todays_debt():
    out, why = _debt(3549.0, 424.0, 3553.0, [450.0, 500.0, 350.0, 1075.0, 500.0])
    assert [round(t) for t, _ in out] == [3553] * 5 and [round(c) for _, c in out] == [450, 500, 350, 1075, 500]
    assert END in why
    assert [round(t) for t, _ in _debt(3549.0, 424.0, 3980.0)[0]] == [3973] * 5      # a small move is left alone


def test_your_debt_answers_start_from_todays_debt_and_keep_the_deals():
    """"Pays down 5% a year" once kept the year-end's debt: NRG's $10.6bn purchase vanished with any answer."""
    from engine import questionnaire as Q
    b = NS(assumptions={}, maturities=[], last_year=2025, ltm_end=END,
           hist={"lt_debt": {"H": 16000.0}, "st_debt": {"H": 400.0}})
    MB.debt_path(b, 16000.0, 400.0, 23000.0, [1000.0, 0.0, 0.0, 900.0, 0.0])
    A = b.assumptions

    def totals():
        beg, out = 16000.0, []
        for g, c in zip(A["issuance"].values, A["current_portion"].values):
            cur = beg * c
            beg = beg - cur + beg * g
            out.append(round(beg + cur))
        return out
    want = [round(23000 * 0.95 ** n) for n in range(1, 6)]
    b.debt_net = [-0.05] * 5
    A["issuance"].values, A["issuance"].why, A["issuance"].answered = Q._new_debt(b, b.debt_net), "your answer", True
    assert totals() == want
    MB.debt_path(b, 16000.0, 400.0, 23000.0, [1000.0, 0.0, 0.0, 900.0, 0.0])       # model_fit's own pass
    assert totals() == want and A["issuance"].why == "your answer" and A["issuance"].answered
    b.debt_net, b.debt_deals = None, {1: 500.0}
    MB.debt_path(b, 16000.0, 400.0, 23000.0, [1000.0, 0.0, 0.0, 900.0, 0.0])
    assert totals() == [23000, 23500, 23500, 23500, 23500]


def _payer(div, ltm, net):
    cols = MB._cols([1] * 5)
    h = {"pretax": dict(zip(cols, net)), "tax": {}, "buybacks": {}, "dividends": {c: -x for c, x in zip(cols, div)}}
    h["dividends"][MB.LTM] = -ltm
    b = NS(hist=h, years=[f"{y}-12-31" for y in range(2021, 2026)], last_year=2025, assumptions={})
    MB.payout_assumptions(b)
    return b


@pytest.mark.parametrize("div, ltm, net, steady", [
    ((394, 385, 184, 118, 120), 127, (600, 200, -388, -216, -285), True),       # Newell: paid through losses
    ((0, 0, 0, 0, 186), 182, (278, 362, 651, 551, 610), True),                    # Match Group: begun last year
    ((50, 50, 50, 50, 0), 0, (100, 100, 100, 100, -10), False)])
def test_a_dividend_that_is_being_paid_is_projected(div, ltm, net, steady):
    b = _payer([x * 1000 for x in div], ltm * 1000, [x * 1000 for x in net])
    assert b.steady_dividend is steady


def test_the_newest_bond_is_not_the_longest():
    q = DS.Stack(END, "", [DS.Instrument(n, n, 500.0, coupon=c, due=d) for n, c, d in (
        ("5.5% Senior Notes", .055, 2046), ("8.5% Senior Notes", .085, 2028), ("6.25% Senior Notes", .0625, 2031))])
    q.annual = DS.Stack("2025-12-31", "", [i for i in q.instruments if i.coupon != .0625])
    assert F._newest_bond(q, q.instruments).coupon == .0625
    q.annual = None
    assert F._newest_bond(q, q.instruments).coupon == .0625                         # and never the 2046 one


def test_debt_is_refinanced_at_the_companys_own_newest_bond():
    """Sabre was given the CCC yield, 18.2%, though its newest bond pays 9.875%."""
    bbb = ("2026-12-22", 6.21)

    def rate(bonds, market=("2026-12-22", 18.2), before=None):
        q = DS.Stack(END, "", [DS.Instrument(f"{c:.3%} Notes", f"{c:.3%} Notes", 500.0, coupon=c, due=d) for c, d in bonds])
        q.annual = DS.Stack("2025-12-31", "", [i for i in q.instruments if (i.coupon, i.due) in before]) \
            if before is not None else None
        d = F._refi_rate(q, q.instruments, market, "CCC index", bbb)
        assert F._refi_words(dict(d, band="CCC", leverage=7.8))
        return d["refi"], d["refi_bond"] is not None
    assert rate([(.09875, 2031)]) == (.09875, True)
    assert rate([(.04, 2031)], ("2026-12-22", 6.96)) == (pytest.approx(.0696), False)     # old and cheap: the market
    assert rate([(.055, 2033)], before=[]) == (.055, True)                                # cheap, but sold since the 10-K
    assert rate([]) == (pytest.approx(.182), False)                                       # no bond of its own
    assert rate([(.04, 2031)], None) == (.04, True) and rate([], None) == (.07, False)


def test_income_available_to_common_is_a_subtotal():
    from engine import sec_statements as SS, statements as T
    assert SS._role("us-gaap_NetIncomeLossAvailableToCommonStockholdersDiluted",
                    "Net (Loss)/ Income Available for Common Stockholders", T.IS) == "subtotal"


def test_cash_posted_for_hedges_is_not_cash():
    from engine import statements as T
    assert T.role_of("Cash collateral paid in support of energy risk management activities", "", T.BS) != "cash"
    assert T.role_of("Cash and cash equivalents", "", T.BS) == "cash"


def test_added_years_charge_interest_on_the_debt():
    from engine import model_loader as ML
    m = NS(scenario_name="Base", warnings=[], periods=[], lines={
        "interest": {"2029P": 171.0, "2030P": 188.0}, "long_term_debt": {"2029P": 3553.0, "2030P": 3553.0}})
    m.projected = [NS(key="2029P", year=2029), NS(key="2030P", year=2030)]
    m.total_debt = lambda k: m.lines["long_term_debt"].get(k)
    ML.extend_to_year(m, 2033)
    assert m.lines["interest"]["2033P"] == pytest.approx(188.0)


def test_no_current_debt_is_zero_not_missing():
    from engine import model_loader as ML
    m = NS(lines={"payables": {"2023A": 10.0}, "accrued": {"2023A": 20.0}, "current_debt": {"2025A": 5.0},
                  "long_term_debt": {"2023A": 100.0}})
    m._sum = lambda *a: ML.TeamModel._sum(m, *a)
    assert ML.TeamModel.current_liabilities(m, "2023A") == 30.0


def test_the_tightest_test_is_the_one_ebitda_reaches_first():
    from engine import interpret as I
    row = lambda label, *cells: {"label": label, "cells": [{"text": c} for c in cells]}
    sec = NS(tables=[{"rows": [row("Secured net leverage", "Banks", "\u2264 3.50x", "-0.52x", "-0.90x", "-0.70x"),
                               row("Interest coverage", "Banks", "\u2265 2.00x", "8.19x", "6.11x", "4.75x")]}])
    if not list(I._tables(sec)):
        pytest.skip("another section shape")
    assert "interest coverage" in I._tightest(sec) and "58% headroom" in I._tightest(sec)


def test_wording_of_small_things():
    from engine import explain as X
    assert [X.ordinal(n) for n in (1, 2, 3, 11, 12, 13, 21, 92.6, 100)] == \
        ["1st", "2nd", "3rd", "11th", "12th", "13th", "21st", "93rd", "100th"]
    assert X.money(-0.2) == "$0mm" and X.money(-1500) == "-$2mm"


def test_a_write_down_is_added_back_in_full():
    from engine import ebitda as E
    item = lambda n: NS(name=n, amounts={"2024A": 90.0, "2025A": 60.0, "LTM": 447.0})
    assert E.suggest(item("Impairment of goodwill"), ["2024A", "2025A"])[0] == 1.0
    assert E.suggest(item("Legal settlements"), ["2024A", "2025A"])[0] == 0.5


def test_an_unsecured_bond_is_priced_from_the_newest_unsecured_one():
    from engine import refinancing as R
    bond = lambda n, r, y, issued=None: NS(name=n, rate=r, maturity_date=dt.date(y, 6, 15), secured=False, issue_date=issued,
                                           rate_type="fixed", is_revolver=False, principal=450.0)
    old, new = bond("5% Senior Notes Due 2027", .05, 2027), bond("6.125% Senior Notes Due 2033", .06125, 2033)
    assert R._newest_unsecured(NS(instruments=[old, new]), old) is new
    cheap = bond("3.6% Senior Notes Due 2031", .036, 2031)
    assert R._newest_unsecured(NS(instruments=[old, cheap]), old) is None          # an older bond's low coupon


def test_first_year_cash_far_above_todays_is_said():
    b = NS(hist={"cfo": {MB.LTM: 254e3}, "capex": {MB.LTM: 201e3}, "revenue": {MB.LTM: 7313e3}}, last_year=2025, ltm_end=END)
    assert "2026" in MB.first_year_cash_warning(b, 284e3) and not MB.first_year_cash_warning(b, 60e3)


def test_revenue_that_stalled_is_not_called_growing():
    from engine import deck_premake as DP
    assert "stopped growing" in DP._trend(2983, 3487, 3486, 3479) and "growing business" in DP._trend(2983, 3487, 3600, 3300)
