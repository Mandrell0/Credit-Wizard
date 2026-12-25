"""The clean price from funds' reports to SEC (engine/fund_prices.py). No network: the reports are written here."""
import datetime as dt
import json

import pytest

from engine import fund_prices as F
from engine import pitch_update as U
from engine.sec_filings import SecError

TODAY = dt.date(2026, 12, 24)


def bond(name="XPO INC", cusip="98379KAB8", rate="7.125", due="2031-06-01", price=102.0, cur="USD", face=2_000_000):
    return (f"<invstOrSec><name>{name}</name><title>{name}</title><cusip>{cusip}</cusip><balance>{face}</balance><units>PA</units>"
            f"<curCd>{cur}</curCd><valUSD>{face * price / 100}</valUSD><maturityDt>{due}</maturityDt>"
            f"<annualizedRt>{rate}</annualizedRt></invstOrSec>")


def sec(reports: list, fail: int = 0):
    """A made-up SEC: [(month-end, [bonds])]. fail: how many searches answer with an error first."""
    left = [fail]

    def download(url):
        if "search-index" in url:
            if left[0]:
                left[0] -= 1
                raise SecError("SEC answered 500")
            return json.dumps({"hits": {"hits": [{"_id": f"0000-26-{i}:primary_doc.xml", "_source": {
                "period_ending": d, "ciks": ["0000000007"]}} for i, (d, _) in enumerate(reports)]}}).encode()
        i = int(url.split("/")[-2].replace("000026", "", 1))
        return ("<x>" + "".join(reports[i][1]) + "</x>").encode()
    return download


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(F, "RETRY_WAIT", 0)


def test_the_middle_of_the_latest_month_end_with_the_cusip_and_exact_maturity():
    got, msg = F.find("XPO, Inc.", 7.125, 2031, today=TODAY, download=sec([
        ("2026-09-30", [bond(price=99)]), ("2026-10-31", [bond(price=102.0)]), ("2026-10-31", [bond(price=102.2)]),
        ("2026-10-31", [bond("ACME", "111111AA1"), bond(price=102.1), bond(rate="6.25", cusip="98379KAA0", price=80)])], fail=2))
    assert (got.price, got.day, got.funds, msg) == (pytest.approx(102.1), dt.date(2026, 10, 31), 3, "")
    assert got.cusip == "98379KAB8" and got.maturity == dt.date(2031, 6, 1)
    assert got.line == "102.10 on 2026-10-31, from 3 fund reports to SEC, 102.00 to 102.20"


def test_at_the_pitch_it_is_the_nearest_month_end_and_never_a_far_one():
    reports = sec([("2026-06-30", [bond(price=98)]), ("2026-07-31", [bond(price=100)]), ("2026-10-31", [bond(price=102)])])
    got, _ = F.find("XPO, Inc.", 7.125, 2031, dt.date(2026, 8, 10), today=TODAY, download=reports)
    assert (got.price, got.day) == (100, dt.date(2026, 7, 31))
    got, msg = F.find("XPO, Inc.", 7.125, 2031, dt.date(2025, 1, 10), today=TODAY, download=reports)
    assert got is None and "near that date" in msg


def test_two_bonds_that_fit_give_no_price_and_neither_does_a_failure():
    two = [bond("UNITED AIRLINES", "111111AA1", "6", "2029-01-15"), bond("UNITED RENTALS", "911365BQ6", "6", "2029-12-15")]
    got, msg = F.find("United Co", 6.0, 2029, today=TODAY, download=sec([("2026-10-31", two)]))
    assert got is None and "More than one bond fits" in msg
    got, _ = F.find("United Rentals", 6.0, 2029, cusip="911365BQ6", today=TODAY, download=sec([("2026-10-31", two)]))
    assert got.cusip == "911365BQ6"
    got, msg = F.find("XPO, Inc.", 7.125, 2031, today=TODAY, download=sec([], fail=9))
    assert got is None and "could not be searched" in msg
    assert F.find("XPO, Inc.", None, 2031) == (None, "")
    foreign = sec([("2026-10-31", [bond(cur="EUR"), bond(face=0)])])
    assert F.find("XPO, Inc.", 7.125, 2031, today=TODAY, download=foreign)[0] is None


def test_the_bonds_name_in_parts_and_its_date_from_the_year():
    assert U.security_of("7.125% Senior Notes due 2031") == "Senior Notes"
    assert U.bond_name(7.125, "Senior Notes", 2031) == "7.125% Senior Notes due 2031"
    assert U.bond_name(None, "", None) == "Notes"
    exact = dt.date(2031, 6, 1)
    assert U.due_date(2031, (None, exact), TODAY) == exact and U.due_date(2032, (exact,), TODAY) == dt.date(2032, 6, 30)
    assert U.due_date(2026, (), TODAY) == dt.date(2026, 12, 31)                          # the middle of the year has passed


def test_the_price_the_pitch_prints():
    from engine import documents as D
    deck = D.Document("deck.pptx", "x", "pitch_deck", None, [D.Page(1, "Title", "Title"),
                                                             D.Page(2, "Coupon: 7.125%\nPrice: 101.50", "")], "t")
    assert U.deck_price([deck]) == (101.5, "slide 2 of deck.pptx") and U.deck_price([]) == (None, "")


def test_the_quarterly_form_fills_blank_prices_and_measures_to_the_prices_own_date(monkeypatch):
    from test_portfolio_app import open_portfolio, page
    at = open_portfolio(monkeypatch, prices=False)
    monkeypatch.delenv("CREDIT_OFFLINE_FUNDS", raising=False)
    asked = []

    def find(company, coupon, year, day=None, cusip="", **k):
        asked.append((coupon, year, day))
        when = dt.date(2026, 7, 31) if day else dt.date(2026, 10, 31)
        return F.Found(100.0 if day else 102.0, when, dt.date(2031, 6, 1), "98379KAB8", 3, 99, 103, "u"), ""
    monkeypatch.setattr(F, "find", find)
    at.selectbox(key="pu_holding").set_value(0).run()
    at.button(key="pu_fill").click().run()
    at.date_input(key="pu_pitch_date").set_value(dt.date(2026, 8, 5))
    at.number_input(key="pu_pitch_price").set_value(None)
    at.number_input(key="pu_price_now").set_value(None).run()
    assert not at.exception, at.exception
    text = page(at)
    assert "100.00 on 2026-07-31, from 3 fund reports to SEC" in text and "102.00 on 2026-10-31" in text
    assert "+2.00 pts" in text and (7.125, 2031, dt.date(2026, 8, 5)) in asked
    at.date_input(key="pu_pitch_date").set_value(dt.date(2026, 11, 20)).run()             # after the latest reports
    assert "from before the pitch" in page(at)
