"""Milestone 19 D: yield, yield to worst, duration and spread from a price; price files; FINRA's reply."""
import datetime as dt

import pytest

from engine import bond_math as B
from engine import finra

XPO_CALLS = ("No call until June 1, 2026 (3 years for this 8-year bond); then 103.563% (par + half the coupon), "
             "101.781% from June 2027, and par from June 2028. Callable now at 103.563%.")


def test_yield_from_price_matches_a_known_bond():
    settle = dt.date(2026, 6, 1)                                        # on a coupon date: no accrued interest
    mat = dt.date(2031, 6, 1)                                           # 10 half-years
    price = 3 * (1 - 1.04 ** -10) / 0.04 + 100 * 1.04 ** -10            # 6% coupon at an 8% yield = 91.889
    assert B.yield_from_price(price, 6.0, mat, settle) == pytest.approx(0.08, abs=1e-6)
    assert B.yield_from_price(100.0, 7.125, mat, settle) == pytest.approx(0.07125, abs=1e-6)   # par: the coupon
    assert B.yield_from_price(100.0, 7.125, mat, dt.date(2031, 6, 2)) is None
    assert B.accrued(7.125, mat, dt.date(2026, 9, 1)) == pytest.approx(7.125 / 2 * 90 / 180)


def test_the_call_schedule_is_read_from_the_terms_sentence():
    calls = B.parse_calls(XPO_CALLS, dt.date(2031, 6, 1))
    assert calls == [(dt.date(2026, 6, 1), 103.563), (dt.date(2027, 6, 1), 101.781), (dt.date(2028, 6, 1), 100.0)]
    table = "2027 ......... 103.563%\n2028 ......... 101.781%\n2029 and thereafter ...... 100.000%"
    assert B.parse_calls(table, dt.date(2031, 6, 1))[0] == (dt.date(2027, 6, 1), 103.563)


def test_yield_to_worst_is_the_lowest_and_the_spread_is_over_treasuries():
    calls = B.parse_calls(XPO_CALLS, dt.date(2031, 6, 1))
    y = B.yields(103.0, 7.125, dt.date(2031, 6, 1), calls, trade=dt.date(2026, 12, 14),
                 treasuries={1: 4.0, 2: 4.0, 5: 4.2})
    assert y.ytw <= y.ytm and y.worst.startswith("call 2027-06-01")    # priced above the call: called early
    assert y.duration > 0 and y.spread_bp == pytest.approx((y.ytw * 100 - 4.0) * 100, abs=1)
    cheap = B.yields(95.0, 7.125, dt.date(2031, 6, 1), calls, trade=dt.date(2026, 12, 14))
    assert cheap.worst.startswith("maturity") and cheap.ytw == cheap.ytm and cheap.spread_bp is None


def test_a_price_file_gives_the_last_trade_and_the_5_day_average():
    csv = ("Date,CUSIP,Price,Volume\n2026-12-01,98379KAB8,100.50,1000000\n2026-12-10,98379KAB8,101.00,2000000\n"
           "2026-12-11,98379KAB8,101.30,1000000\n2026-12-11,OTHERBOND,90.00,5000000\n").encode()
    pts = B.read_price_file(csv, "trades.csv", cusip="98379KAB8")
    assert [p.day for p in pts] == ["2026-12-01", "2026-12-10", "2026-12-11"]
    last, vwap = B.latest(pts)
    assert last.price == 101.30 and vwap == pytest.approx((101.0 * 2 + 101.3) / 3)
    with pytest.raises(B.PriceFileProblem):
        B.read_price_file(b"Name,Value\nx,1\n")


def test_a_saved_finra_reply_fills_the_prices(monkeypatch):
    reply = [{"cusip": "98379KAB8", "tradeDate": "2026-12-10", "lastSalePrice": "101.25", "quantity": "500000"},
             {"cusip": "98379KAB8", "tradeDate": "2026-12-09", "lastSalePrice": "100.75", "quantity": "250000"},
             {"cusip": "XXXXXXXXX", "tradeDate": "2026-12-10", "lastSalePrice": "50"}]
    pts = finra.read_reply(reply, "98379KAB8")
    assert [(p.day, p.price) for p in pts] == [("2026-12-09", 100.75), ("2026-12-10", 101.25)]
    assert pts[0].source == "FINRA TRACE"
    monkeypatch.delenv("FINRA_CLIENT_ID", raising=False)
    monkeypatch.delenv("FINRA_CLIENT_SECRET", raising=False)
    assert not finra.is_on()
    assert finra.trades("98379KAB8", "2026-12-01")[0] == []             # off without the keys: nothing is sent
