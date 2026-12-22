"""The rate scenario test: each bond repriced at its yield plus a move, the price to worst for callable bonds, and the
duration and convexity estimate beside it. No network."""
import datetime as dt

import pytest

from engine import bond_math as bm
from engine import portfolio as P
from engine import rate_scenario as RS

TODAY = dt.date(2026, 12, 20)


def _pos(company, coupon, mat, par=100000.0, price=100.0, calls=""):
    return P.Position(company, company[:4].upper(), f"{company[:6].upper():0<8}1", f"{coupon}% notes due {mat.year}",
                      coupon, mat, par, price, dt.date(2026, 1, 15), price, "BB", "Industrials", "", calls)


def _valued(*pos):
    return P.value(list(pos), today=TODAY)


def test_no_move_changes_nothing():
    sc = RS.run(_valued(_pos("Plain Co", 6.5, dt.date(2031, 6, 15), price=98.0)), 0, today=TODAY)
    assert abs(sc.change) < 0.01 and abs(sc.moves[0].new_price - 98.0) < 1e-6


def test_a_bullet_bond_is_repriced_exactly_and_duration_convexity_agree_for_small_moves():
    v = _valued(_pos("Plain Co", 6.5, dt.date(2031, 6, 15), par=1_000_000, price=98.0))
    up = RS.run(v, 25, today=TODAY)
    settle = bm.settlement(TODAY)
    y = bm.yield_from_price(98.0, 6.5, dt.date(2031, 6, 15), settle)
    exact = bm.clean_price(y + 0.0025, 6.5, dt.date(2031, 6, 15), settle)
    assert up.moves[0].new_price == pytest.approx(exact, abs=1e-6)
    assert up.change == pytest.approx(1_000_000 * (exact - 98.0) / 100, abs=0.01)
    assert up.change < 0 and up.estimate == pytest.approx(up.change, rel=0.002)
    m = up.moves[0]
    assert 3.0 < m.duration < 4.5 and m.convexity > 0


def test_convexity_makes_gains_bigger_than_losses():
    v = _valued(_pos("Long Co", 6.0, dt.date(2036, 3, 1), price=97.0))
    assert RS.run(v, -100, today=TODAY).change > -RS.run(v, 100, today=TODAY).change > 0


def test_a_callable_bond_priced_to_its_call_gains_little_when_rates_fall():
    calls = "2027 103.500%; 2028 101.750%; 2029 100%"
    callable_ = _valued(_pos("Call Co", 8.0, dt.date(2031, 6, 15), price=104.0, calls=calls))
    bullet = _valued(_pos("Bull Co", 8.0, dt.date(2031, 6, 15), price=104.0))
    c, b = RS.run(callable_, -100, today=TODAY), RS.run(bullet, -100, today=TODAY)
    assert c.moves[0].worst_now.startswith("call")
    assert c.moves[0].worst_after.startswith("call")
    assert c.change < 0.5 * b.change                 # the call caps the gain
    # rising rates can push the worst date out to maturity
    up = RS.run(callable_, 300, today=TODAY)
    assert up.change < 0


def test_a_bond_below_a_call_open_today_can_rise_to_it_but_not_far_past():
    calls = "2025 103.5%; 2026 100%"
    v = _valued(_pos("Now Co", 7.0, dt.date(2031, 6, 15), price=96.0, calls=calls))
    b = _valued(_pos("Bull Co", 7.0, dt.date(2031, 6, 15), price=96.0))
    small, big = RS.run(v, -50, today=TODAY).moves[0], RS.run(v, -300, today=TODAY).moves[0]
    assert small.new_price == pytest.approx(RS.run(b, -50, today=TODAY).moves[0].new_price)
    assert 100 < big.new_price < 100.6 and big.worst_after.startswith("call today")
    assert RS.run(v, 0, today=TODAY).moves[0].new_price == pytest.approx(96.0)


def test_a_spread_move_adds_to_the_rate_move():
    v = _valued(_pos("Plain Co", 6.5, dt.date(2031, 6, 15), price=98.0), _pos("Two Co", 5.0, dt.date(2029, 1, 15)))
    assert RS.run(v, 50, 50, today=TODAY).change == pytest.approx(RS.run(v, 100, 0, today=TODAY).change)
    assert RS.run(v, -50, 50, today=TODAY).change == pytest.approx(0, abs=0.01)
    assert RS.shift_words(-50, 150) == "rates -50 bp and spreads +150 bp"


def test_totals_ladder_and_bonds_left_out():
    p = _pos("Plain Co", 6.5, dt.date(2031, 6, 15), price=98.0)
    no_price = P.Position("No Price Co", coupon=7.0, maturity=dt.date(2030, 1, 1), par=100000.0)
    v = _valued(p, no_price)
    sc = RS.run(v, 50, today=TODAY)
    assert len(sc.moves) == 1 and sc.left_out == ["No Price Co: no price"]
    assert sc.value_after == pytest.approx(sc.value_now + sc.change)
    assert sc.change_pct == pytest.approx(sc.change / sc.value_now * 100)
    lad = RS.ladder(v, today=TODAY)
    assert list(lad) == list(RS.PRESETS) and lad[50] == pytest.approx(sc.change)
    assert lad[-100] > lad[-25] > 0 > lad[25] > lad[100]


def test_a_bond_valued_at_its_purchase_price_says_so():
    p = P.Position("Old Co", coupon=6.0, maturity=dt.date(2030, 1, 1), par=100000.0, purchase_price=99.0)
    sc = RS.run(_valued(p), 25, today=TODAY)
    assert "purchase price" in sc.moves[0].note


def test_links_are_the_official_pages():
    assert RS.FEDWATCH_URL.startswith("https://www.cmegroup.com/")
    assert RS.FOMC_CALENDAR_URL.startswith("https://www.federalreserve.gov/")


def test_convexity_matches_a_zero_coupon_bond():
    # a zero coupon bond paying in n half-years at yield y: convexity = n(n+1) / (4 (1+y/2)^2)
    settle = dt.date(2026, 1, 1)
    c = bm.convexity(0.06, 0.0, dt.date(2036, 1, 1), settle)
    assert c == pytest.approx(20 * 21 / (4 * 1.03 ** 2), rel=1e-3)
