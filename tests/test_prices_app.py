"""Milestone 19 part D on screen: "No Bloomberg? Fill the boxes from a price" in the Fair price section.

A price (typed, from a price file, or from FINRA TRACE) fills ONLY the empty pricing boxes and the yield to worst
box in Expected loss; values typed from Bloomberg always win."""

import datetime as dt

import pytest

from test_app import all_text, run_app

from engine import bond_math, finra

BOXES = ("px_clean", "px_accrued", "px_duration", "px_oas", "our_ytw")
MATURITY = dt.date(2031, 6, 1)          # the XPO sample bond: 7.125% notes due 2031
COUPON = 7.125


@pytest.fixture
def finra_off(monkeypatch):
    monkeypatch.setattr(finra, "enabled", lambda: False)


def expected(price, day, call_text):
    """The engine's numbers for the same price (no Treasury curve: the spread is checked separately)."""
    return bond_math.fill_from_price(price, COUPON, MATURITY, call_text, day)


def test_typed_price_fills_empty_boxes_and_keeps_typed_ones(finra_off):
    at = run_app()
    assert at.text_input(key="px_call_text").value          # the indenture's call schedule is filled in
    at.number_input(key="px_duration").set_value(3.43)      # typed from Bloomberg: must stay
    at.number_input(key="px_fill_price").set_value(94.0)
    at.run()
    at.button(key="px_fill_typed").click()
    at.run()
    ss = at.session_state
    want = expected(94.0, dt.date.today(), at.text_input(key="px_call_text").value)
    assert ss["px_clean"] == 94.0
    assert ss["px_accrued"] == pytest.approx(want["px_accrued"])
    assert ss["our_ytw"] == pytest.approx(want["our_ytw"])
    assert ss["px_duration"] == 3.43                         # typed value wins
    assert ss["px_oas"] is not None                          # spread to the saved Treasury curve
    assert at.number_input(key="our_ytw").value == pytest.approx(want["our_ytw"])   # the Expected loss box
    text = all_text(at)
    assert "Filled from the price you typed" in text
    assert "Kept what you typed" in text and "Modified duration" in text
    assert not at.exception


def test_a_second_price_updates_our_own_fills_but_not_typed_ones(finra_off):
    at = run_app()
    at.number_input(key="px_oas").set_value(450.0)           # typed
    at.number_input(key="px_fill_price").set_value(94.0)
    at.run()
    at.button(key="px_fill_typed").click()
    at.run()
    at.number_input(key="px_fill_price").set_value(96.0)
    at.run()
    at.button(key="px_fill_typed").click()
    at.run()
    assert at.session_state["px_clean"] == 96.0              # our own earlier fill is replaced
    assert at.session_state["px_oas"] == 450.0               # still the typed one


def test_price_file_fills_the_boxes_with_its_trade_date(finra_off):
    at = run_app()
    last = dt.date.today() - dt.timedelta(days=1)
    rows = ["Trade Date,CUSIP,Price,Size"] + [
        f"{(last - dt.timedelta(days=d)).isoformat()},98379KAB8,{p},{s}"
        for d, p, s in ((3, 93.5, 1_000_000), (1, 94.0, 3_000_000), (0, 94.5, 1_000_000))]
    at.session_state["px_price_file_given"] = ("\n".join(rows).encode(), "trace.csv")
    at.run()
    assert "Last trade 94.500" in all_text(at)
    at.radio(key="px_fill_which").set_value("5-day size-weighted price")
    at.run()
    at.button(key="px_fill_file").click()
    at.run()
    vwap = (93.5 * 1 + 94.0 * 3 + 94.5 * 1) / 5
    want = expected(vwap, last, at.text_input(key="px_call_text").value)
    ss = at.session_state
    assert ss["px_clean"] == pytest.approx(round(vwap, 3))
    assert ss["px_accrued"] == pytest.approx(want["px_accrued"])
    assert ss["our_ytw"] == pytest.approx(want["our_ytw"])
    text = all_text(at)
    assert f"Trade date **{last.isoformat()}**" in text or last.isoformat() in text
    assert "days old" not in text                             # yesterday's price is not stale


def test_an_old_price_file_is_flagged(finra_off):
    at = run_app()
    old = dt.date.today() - dt.timedelta(days=40)
    at.session_state["px_price_file_given"] = (f"Date,Price\n{old.isoformat()},92.25\n".encode(), "old.csv")
    at.run()
    at.button(key="px_fill_file").click()
    at.run()
    assert at.session_state["px_clean"] == 92.25
    assert any("40 days old" in w.value for w in at.warning)


def test_unreadable_price_file_says_why(finra_off):
    at = run_app()
    at.session_state["px_price_file_given"] = (b"hello,world\nno,prices\n", "junk.csv")
    at.run()
    assert any("Could not read the price file" in w.value for w in at.warning)
    assert at.session_state["px_clean"] is None


def test_finra_off_shows_how_to_get_the_free_key(finra_off):
    at = run_app()
    text = all_text(at)
    assert "FINRA&#x27;s free key is not set up" in text or "FINRA's free key is not set up" in text
    assert "developer.finra.org" in text
    assert not any(b.key == "px_fill_finra" for b in at.button)


def test_finra_on_fills_from_the_latest_trace_price(monkeypatch):
    day = (dt.date.today() - dt.timedelta(days=2)).isoformat()
    asked = []
    monkeypatch.setattr(finra, "enabled", lambda: True)
    monkeypatch.setattr(finra, "latest_price", lambda cusip, *a, **k: asked.append(cusip) or
                        {"price": 95.5, "day": day, "vwap_5d": 95.2, "trades": 12, "message": ""})
    at = run_app()
    assert at.button(key="px_fill_finra").disabled            # needs the CUSIP first
    at.text_input(key="px_cusip").set_value("98379KAB8")
    at.run()
    at.button(key="px_fill_finra").click()
    at.run()
    assert asked == ["98379KAB8"]
    ss = at.session_state
    assert ss["px_clean"] == 95.5                              # the last trade (the default choice)
    assert ss["our_ytw"] == pytest.approx(expected(95.5, dt.date.fromisoformat(day),
                                                   at.text_input(key="px_call_text").value)["our_ytw"])
    text = all_text(at)
    assert "Filled from FINRA TRACE" in text and day in text and "12 trades" in text
