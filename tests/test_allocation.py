"""The fund's maximums (engine/allocation.py) and the Portfolio Allocation tab."""
import datetime as dt

import pytest
from streamlit.testing.v1 import AppTest

from engine import allocation as A, portfolio as P, portfolio_trades as T
from test_app import APP, all_text
from test_portfolio_app import open_portfolio, page

DAY = dt.date(2026, 12, 30)


def bond(company, rating="BB", industry="Energy", par=100_000.0):
    return P.Position(company, bond="6% notes due 2031", coupon=6.0, maturity=dt.date(2031, 12, 30), par=par, price=100.0,
                      rating=rating, industry=industry)


def rows(s=None, *money):
    return {r.name: r for sec in A.check(s, *money) for r in sec.rows}


def test_the_maximums_leave_room_to_be_fully_invested():
    for group in (A.MIX_MAX, A.TRANCHE_MAX, dict.fromkeys(A.INDUSTRIES, A.INDUSTRY_MAX)):
        assert sum(group.values()) >= 1.0


@pytest.mark.parametrize("words, group", [
    ("Oil and gas", "Energy"), ("Biotech", "Healthcare"), ("Industrials", "Industrials"), ("Industrial Gases", "Industrials"),
    ("Media and telecom", "TMT"), ("Information Technology", "TMT"), ("Retail", "Consumer"), ("Food, beverage and agriculture", "Consumer"),
    ("Transportation", "Industrials"), ("Chemicals", "Industrials"), ("Utilities", "Utilities"), ("", "Not given"), ("TMT", "TMT")])
def test_the_sheets_own_words_go_to_the_five_industries(words, group):
    assert A.group_of(words) == group


def test_what_is_held_is_checked_against_each_limit():
    book = [bond("A", "BB"), bond("B", "B"), bond("C", "B+", "Oil"), bond("D", "BBB-", "Retail"), bond("E", "CCC", "Utilities")]
    s = P.summary(P.value(book, {}, DAY))
    m = s.market_value
    r = rows(s, m * 0.6, m * 0.4)                                        # bonds are half of the portfolio
    assert r["Corporate bonds"].held == pytest.approx(0.5) and r["Corporate bonds"].status == "ok"
    assert r["Treasuries"].held == pytest.approx(0.3) and r["Cash"].held == pytest.approx(0.2) and r["Cash"].status == "over"
    assert r["Cash"].room == pytest.approx(-0.1)
    assert r["Any one company"].held == pytest.approx(0.1) and r["Any one company"].status == "over"
    assert r["B"].held == pytest.approx(0.4) and r["B"].status == "over" and r["BBB"].status == "ok"
    assert r["Energy"].held == pytest.approx(0.6) and r["Healthcare"].held == 0
    assert r["CCC and below"].limit == 0 and r["CCC and below"].status == "over" and r["Utilities"].limit == A.INDUSTRY_MAX
    assert any("Energy is 60.0% of the bonds, above the 25% maximum" in f for f in s.flags)     # "Energy" and "Oil" together


def test_exactly_at_the_limit_is_not_over():
    assert A.Row("x", 0.20, 0.20).status == "near" and A.Row("x", 0.20, 0.2004).status == "near"
    assert A.Row("x", 0.20, 0.201).status == "over" and A.Row("x", 0.20, 0.18).status == "near" and A.Row("x", 0.20, 0.17).status == "ok"


@pytest.mark.parametrize("money", [(None, None), (100.0, None), (None, 0.0)])
def test_money_not_typed_in_is_never_taken_as_zero(money):
    s = P.summary(P.value([bond("A")], {}, DAY))
    r = rows(s, *money)
    assert r["Corporate bonds"].held is None and r["Any one company"].held is None and r["BB"].held == pytest.approx(1.0)


def test_with_no_portfolio_only_the_limits_are_known():
    assert all(r.held is None and r.status == "" for r in rows().values())


def test_one_company_is_checked_against_the_whole_portfolio():
    book = [bond(f"Co {i}") for i in range(10)]                          # 10% of the bonds each
    v = P.value(book, {}, DAY)
    m = P.summary(v).market_value
    assert "10 companies are above the maximum for one company (6.25% of the bonds)" in " ".join(P.summary(v).flags)
    assert "10 companies are above the maximum for one company (5% of the portfolio)" in " ".join(P.summary(v, m * 0.5).flags)
    assert "one company" not in " ".join(P.summary(v, m).flags)          # 5.0% of the portfolio each


def test_treasuries_and_cash_are_saved_with_the_portfolio():
    got = T.unpack(T.pack([bond("A")], [], [], today=DAY, money=(5000.0, 0.0)))
    assert (got.treasuries, got.cash) == (5000.0, 0.0)
    old = T.pack([bond("A")], [], [], today=DAY).replace(b'"treasuries": null,', b"").replace(b'"cash": null,', b"")
    assert b"treasuries" not in old and T.unpack(old).treasuries is None        # a file saved before it was asked


def test_the_tab_shows_the_limits_before_a_portfolio_is_open(monkeypatch):
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.run()
    assert not at.exception, at.exception
    text = all_text(at)
    assert "Our Maximums" in text and "Any one company" in text and "We hold now" not in text


def test_the_tab_checks_the_holdings_and_keeps_the_amounts(monkeypatch):
    at = open_portfolio(monkeypatch)
    assert not at.exception, at.exception
    assert at.number_input(key="pa_cash").value is None and "Type in Treasuries and cash" in page(at)
    at.number_input(key="pa_treasuries").set_value(300000.0).run()
    at.number_input(key="pa_cash").set_value(900000.0).run()
    assert not at.exception, at.exception
    assert "Over by" in page(at) and "Type in Treasuries and cash" not in page(at)
    assert "(5% of the portfolio)" in page(at)                              # the flags on the other tabs follow
    at.session_state["pf_sheet_given"] = (b"Company,Coupon,Maturity,Par held,Price now\nNew Co,6,2031-06-15,100000,99\n", "other.csv")
    at.run()
    assert not at.exception, at.exception
    assert at.number_input(key="pa_cash").value is None                   # another portfolio: not the old one's cash
