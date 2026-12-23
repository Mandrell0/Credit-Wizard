"""Milestone 19 part D: yield, yield to worst, duration and spread from a price, and price files.
Known values are Excel's own documented examples for PRICE, YIELD and MDURATION (30/360, semi-annual)."""
import datetime as dt

import pytest

from engine import bond_math as b

D = dt.date
XPO_CALLS = "2027: 103.563%\n2028: 101.781%\n2029 and thereafter: 100.000%"


# ------------------------------------------------------------------ day count and coupon dates

def test_30_360_bond_basis():
    assert b._d360(D(2026, 6, 1), D(2026, 12, 1)) == 180
    assert b._d360(D(2026, 1, 31), D(2026, 3, 31)) == 60         # both 31sts count as the 30th
    assert b._d360(D(2026, 1, 15), D(2026, 3, 31)) == 76         # end 31st kept when start is before the 30th
    assert b._d360(D(2026, 2, 28), D(2026, 3, 31)) == 33         # February not adjusted (bond basis)
    assert b._d360(D(2026, 1, 30), D(2026, 2, 28)) == 28
    assert b._d360(D(2025, 12, 15), D(2026, 1, 15)) == 30        # across a year end


def test_coupon_dates_month_ends_and_february():
    prev, nxt = b.coupon_dates(D(2031, 8, 31), D(2026, 12, 20))
    assert prev == D(2026, 8, 31) and nxt[0] == D(2027, 2, 28) and nxt[-1] == D(2031, 8, 31)
    prev, nxt = b.coupon_dates(D(2030, 8, 31), D(2028, 1, 10))
    assert nxt[0] == D(2028, 2, 29)                              # leap year
    prev, nxt = b.coupon_dates(D(2031, 6, 1), D(2026, 12, 1))   # settle on a coupon date
    assert prev == D(2026, 12, 1) and nxt[0] == D(2027, 6, 1) and len(nxt) == 9


def test_accrued_on_known_dates():
    assert b.accrued(7.125, D(2031, 6, 1), D(2026, 12, 1)) == 0                 # on the coupon date
    assert b.accrued(7.125, D(2031, 6, 1), D(2026, 12, 21)) == pytest.approx(7.125 / 2 * 20 / 180)
    assert b.accrued(6.0, D(2031, 6, 1), D(2027, 5, 31)) == pytest.approx(3.0 * 180 / 180)  # 31st -> 30th
    assert b.accrued(8.0, D(2031, 8, 31), D(2027, 2, 28)) == 0                  # Feb-end coupon date


def test_settlement_is_next_business_day():
    assert b.settlement(D(2026, 12, 17)) == D(2026, 12, 18)     # Thursday -> Friday
    assert b.settlement(D(2026, 12, 18)) == D(2026, 12, 21)     # Friday -> Monday
    assert b.settlement(D(2026, 12, 19)) == D(2026, 12, 21)     # Saturday -> Monday


# ------------------------------------------------------------------ price and yield against Excel

def test_price_matches_excel_price_example():
    # Excel: PRICE(15-Feb-2008, 15-Nov-2017, 5.75%, 6.5%, 100, 2, 0) = 94.63436162
    assert b.clean_price(0.065, 5.75, D(2017, 11, 15), D(2008, 2, 15)) == pytest.approx(94.63436162, abs=1e-7)


def test_yield_matches_excel_yield_example():
    # Excel: YIELD(15-Feb-2008, 15-Nov-2016, 5.75%, 95.04287, 100, 2, 0) = 6.50%
    assert b.yield_from_price(95.04287, 5.75, D(2016, 11, 15), D(2008, 2, 15)) == pytest.approx(0.065, abs=1e-7)


def test_duration_matches_excel_mduration_example():
    # Excel: MDURATION(1-Jan-2008, 1-Jan-2016, 8%, 9%, 2, 1) = 5.73567
    assert b.mod_duration(0.09, 8.0, D(2016, 1, 1), D(2008, 1, 1)) == pytest.approx(5.73567, abs=1e-5)


def test_round_trip_and_par_bond():
    for y in (0.03, 0.0725, 0.15, 0.40):
        p = b.clean_price(y, 7.125, D(2031, 6, 1), D(2026, 12, 21))
        assert b.yield_from_price(p, 7.125, D(2031, 6, 1), D(2026, 12, 21)) == pytest.approx(y, abs=1e-9)
    assert b.yield_from_price(100, 7.125, D(2031, 6, 1), D(2026, 12, 1)) == pytest.approx(0.07125, abs=1e-9)
    # between coupon dates a par bond yields a hair under its coupon (street convention; Excel agrees)
    assert 0.0711 < b.yield_from_price(100, 7.125, D(2031, 6, 1), D(2026, 12, 21)) < 0.07125
    assert b.yield_from_price(100, 5, D(2030, 6, 1), D(2030, 6, 1)) is None     # matured


def test_call_on_an_odd_day_pays_the_part_coupon():
    # a call on 1 Sep 2028, between coupons: three full coupons, then half a coupon plus the call price
    v = 1 + 0.08 / 2
    want = 3 / v + 3 / v ** 2 + 3 / v ** 3 + (1.5 + 102) / v ** 3.5
    assert b._price_at(0.08, 6.0, D(2031, 6, 1), D(2026, 12, 1), 102, D(2028, 9, 1)) == pytest.approx(want)
    # called before the first coupon: one part coupon plus the price, a part period away
    want = (1.5 + 101) / (1 + 0.5 * 0.08 / 2)          # one payment left: simple interest
    assert b._price_at(0.08, 6.0, D(2031, 6, 1), D(2026, 12, 1), 101, D(2027, 3, 1)) == pytest.approx(want)
    y = b.yield_from_price(100, 6.0, D(2031, 6, 1), D(2026, 12, 1), 100, D(2028, 9, 1))
    assert y == pytest.approx(0.06, abs=1e-4)


# ------------------------------------------------------------------ calls and yield to worst

def test_parse_calls():
    calls = b.parse_calls(XPO_CALLS, D(2031, 6, 1))
    assert calls == [(D(2027, 6, 1), 103.563), (D(2028, 6, 1), 101.781), (D(2029, 6, 1), 100.0)]
    text = "twelve-month period beginning on June 1 of the years indicated: 2026 ... 105.25%; 2031 ... 100%"
    assert b.parse_calls(text, D(2031, 6, 1)) == [(D(2026, 6, 1), 105.25)]       # maturity year ignored
    assert b.parse_calls("2027: 102%", D(2032, 2, 29)) == [(D(2027, 2, 28), 102.0)]
    assert b.parse_calls("", D(2031, 6, 1)) == [] and b.parse_calls(None, D(2031, 6, 1)) == []


def test_yield_to_worst_picks_the_lowest():
    calls = b.parse_calls(XPO_CALLS, D(2031, 6, 1))
    y = b.yields(101.5, 7.125, D(2031, 6, 1), calls, D(2026, 12, 18))
    assert y.settle == D(2026, 12, 21)
    assert y.ytm == pytest.approx(0.06727, abs=1e-5)
    assert y.ytw == min(r[2] for r in y.by_date) == pytest.approx(0.06449, abs=1e-5)
    assert y.worst_date == D(2029, 6, 1) and y.worst.startswith("call 2029-06-01")
    assert len(y.by_date) == 4
    # a deep discount bond: maturity is the worst
    y = b.yields(85, 7.125, D(2031, 6, 1), calls, D(2026, 12, 18))
    assert y.worst_date == D(2031, 6, 1) and y.ytw == y.ytm


def test_the_last_coupon_period_is_simple_interest_like_excel():
    # Excel: =YIELD(settle, DATE(2027,6,1), 7%, 99, 100, 2, 0)
    for settle, excel in ((D(2027, 4, 1), 0.12828947368), (D(2027, 2, 1), 0.09983361065)):
        y = b.yield_from_price(99, 7.0, D(2027, 6, 1), settle)
        assert y == pytest.approx(excel, abs=1e-7)
        assert b.clean_price(y, 7.0, D(2027, 6, 1), settle) == pytest.approx(99)
    assert b.yield_from_price(40, 7.0, D(2027, 6, 1), D(2027, 4, 1)) > 8          # distressed: not cut off at 300%


CALLABLE = "2025 103.5%; 2026 101.75%; 2027 100%"


def test_a_bond_callable_already_counts_a_call_today():
    mat, day = D(2031, 6, 1), D(2026, 12, 18)
    calls = b.parse_calls(CALLABLE, mat)
    y = b.yields(104, 7.125, mat, calls, day)
    assert y.worst == "call today (paid 2027-01-20) at 101.75" and y.worst_price == 101.75
    # by hand: 101.75 plus 49 days' coupon, 30 days from now (29 on 30/360), simple interest
    t = 29 / 180
    want = ((101.75 + 7.125 / 2 * 49 / 180) / (104 + 7.125 / 2 * 20 / 180) - 1) * 2 / t
    assert y.ytw == pytest.approx(want) and y.ytw < 0
    assert b.yields(104, 7.125, mat, calls, day, call_today=False).worst.startswith("call 2027-06-01")
    assert b.yields(95, 7.125, mat, calls, day).worst.startswith("maturity")        # below the call: no change
    late = b.parse_calls("2027 103.5%; 2028 100%", mat)                              # not callable yet
    assert not any("today" in r[0] for r in b.yields(104, 7.125, mat, late, day).by_date)


def test_a_negative_yield_to_worst_is_explained_and_not_put_in_the_boxes():
    f = b.fill_from_price(104, 7.125, D(2031, 6, 1), CALLABLE, D(2026, 12, 18), {2: 4.0, 5: 4.3})
    assert f["px_clean"] == 104 and f["our_ytw"] is f["px_duration"] is f["px_oas"] is None
    assert "call today" in f["note"] and any("a call today counts too" in x for x in f["explain"])


def test_calls_past_or_after_maturity_ignored():
    calls = [(D(2026, 6, 1), 104.0), (D(2032, 6, 1), 90.0), (D(2031, 6, 1), 50.0), (D(2029, 6, 1), 100.0)]
    y = b.yields(101.5, 7.125, D(2031, 6, 1), calls, D(2026, 12, 18))
    assert [r[1] for r in y.by_date] == [D(2031, 6, 1), D(2027, 1, 20), D(2029, 6, 1)]   # the past one: a call today


def test_matured_bond_raises_plainly():
    with pytest.raises(ValueError, match="matured"):
        b.yields(100, 5, D(2026, 12, 1), [], D(2026, 12, 18))


def test_spread_to_interpolated_treasury():
    assert b.interpolate({"2": 4.0, "5": 4.3}, 3.0) == pytest.approx(4.1)
    assert b.interpolate({1: 4.0, 5: 4.3}, 0.5) == 4.0 and b.interpolate({1: 4.0, 5: 4.3}, 9) == 4.3
    assert b.interpolate({}, 3) is None
    y = b.yields(100, 7.0, D(2031, 6, 1), [], D(2026, 12, 18), {1: 4.0, 10: 4.0})
    assert y.spread_bp == pytest.approx((y.ytw * 100 - 4.0) * 100)
    assert "Treasury 4.00%" in y.treasury


# ------------------------------------------------------------------ the helper the app calls

def test_fill_from_price():
    f = b.fill_from_price(101.5, 7.125, D(2031, 6, 1), XPO_CALLS, D(2026, 12, 18), {"2": 0.040, "3": 0.041})
    assert f["problem"] is None
    assert f["px_clean"] == 101.5
    assert f["px_accrued"] == pytest.approx(7.125 / 2 * 20 / 180, abs=1e-3)
    assert f["our_ytw"] == pytest.approx(6.449, abs=1e-3)                       # percent, not decimal
    assert 2.0 < f["px_duration"] < 2.5
    life = (D(2029, 6, 1) - D(2026, 12, 21)).days / 365.25
    assert f["px_oas"] == round((6.449 - (4.0 + 0.1 * (life - 2))) * 100)       # decimal curve read as percent
    text = " ".join(f["explain"])
    assert "Accrued interest" in text and "Yield to worst" in text and "not a true option-adjusted spread" in text
    pct = b.fill_from_price(101.5, 7.125, D(2031, 6, 1), XPO_CALLS, D(2026, 12, 18), {"2": 4.0, "3": 4.1})
    assert pct["px_oas"] == f["px_oas"]


def test_fill_from_price_without_curve_or_calls_and_bad_input():
    f = b.fill_from_price(100, 7.125, D(2031, 6, 1), "", D(2026, 12, 18))
    assert f["px_oas"] is None and 7.11 < f["our_ytw"] <= 7.125
    assert any("No call schedule" in x for x in f["explain"])
    assert b.fill_from_price(None, 7.125, D(2031, 6, 1))["problem"]
    assert b.fill_from_price(100, 7.125, D(2026, 1, 1), "", D(2026, 12, 18))["problem"].startswith("the bond matured")
    assert b.fill_from_price(100, 7.125, D(2031, 6, 1), "callable at par", D(2026, 12, 18))["explain"]


# ------------------------------------------------------------------ price files

def test_bloomberg_export_with_title_rows():
    raw = (b"Security,XPO 7.125 06/01/31 Corp\n\nDate,PX_BID,PX_ASK,PX_LAST,YLD_YTM_MID\n"
           b"12/16/2026,100.9,101.4,101.10,6.85\n12/17/2026,101.0,101.5,101.25,6.80\n")
    pts = b.read_price_file(raw, "bbg.csv")
    assert [(p.day, p.price) for p in pts] == [("2026-12-16", 101.10), ("2026-12-17", 101.25)]
    assert pts[0].source == "bbg.csv"


def test_trace_via_wrds_and_cusip_filter():
    raw = (b"cusip_id,bond_sym_id,trd_exctn_dt,trd_exctn_tm,rptd_pr,entrd_vol_qt,yld_pt\n"
           b"98379KAB8,XPO5000000,2026-12-17,10:01:02,101.25,2000000,6.8\n"
           b"98379KAB8,XPO5000000,2026-12-18,15:30:00,101.75,1000000,6.7\n"
           b"12345678X,OTHER,2026-12-18,15:31:00,88.00,500000,9.1\n")
    pts = b.read_price_file(raw, cusip="98379KAB")
    assert [p.price for p in pts] == [101.25, 101.75] and pts[0].size == 2000000 and pts[0].cusip == "98379KAB8"
    last, vwap = b.latest(pts)
    assert last.price == 101.75 and vwap == pytest.approx((101.25 * 2 + 101.75) / 3)
    assert len(b.read_price_file(raw)) == 3                                    # no CUSIP given: all rows
    with pytest.raises(b.PriceFileProblem, match="other bonds"):
        b.read_price_file(raw, cusip="000000000")


def test_broker_sheet_and_date_forms():
    raw = (b"CUSIP,Trade Date,Maturity Date,Price,Size\n"
           b"98379KAB8,18-Dec-2026,06/01/2031,\"$101.50\",\"1,000,000\"\n"
           b"98379KAB8,\"Dec 17, 2026\",06/01/2031,101.00,\n")
    pts = b.read_price_file(raw)
    assert [(p.day, p.price, p.size) for p in pts] == [("2026-12-17", 101.0, None), ("2026-12-18", 101.5, 1e6)]
    for v, want in [("2026-12-18", "2026-12-18"), ("12/18/2026", "2026-12-18"), ("12/18/26", "2026-12-18"),
                    ("20261218", "2026-12-18"), ("18-Dec-2026", "2026-12-18"), ("18-Dec-26", "2026-12-18"),
                    ("2026-12-18 14:05:00", "2026-12-18"), ("2026-12-18T14:05", "2026-12-18"),
                    ("12/18/2026 2:05 PM", "2026-12-18"), ("", None), ("next Tuesday", None)]:
        assert b._day(v) == want, v


def test_distressed_prices_kept():
    pts = b.read_price_file(b"Date,Price\n2026-12-18,12.5\n2026-12-19,abc\n")
    assert [p.price for p in pts] == [12.5]


@pytest.mark.parametrize("raw, words", [
    (b"", "empty"),
    (b"Date,Price\n", "no rows"),
    (b"Name,Coupon\nXPO,7.125\n", "date column and a price column"),
    (b"Date,Price\nsoon,cheap\n", "no rows with a readable date"),
])
def test_bad_files_raise_plain_problem(raw, words):
    with pytest.raises(b.PriceFileProblem, match=words):
        b.read_price_file(raw)


def test_latest_without_sizes_and_empty():
    pts = [b.PricePoint("2026-12-01", 99.0), b.PricePoint("2026-12-18", 101.0)]
    assert b.latest(pts) == (pts[1], None)
    with pytest.raises(b.PriceFileProblem):
        b.latest([])


def test_calls_written_in_words_are_read():
    """A reader's summary puts the price before the date: all three XPO calls come through."""
    import datetime as dt
    from engine import bond_math as b
    m = dt.date(2031, 6, 1)
    text = ("No call until June 1, 2026 (3 years for this 8-year bond); then 103.563% (par + half the coupon), "
            "101.781% from June 2027, and par from June 2028. Callable now at 103.563%.")
    assert b.parse_calls(text, m) == [(dt.date(2026, 6, 1), 103.563), (dt.date(2027, 6, 1), 101.781),
                                      (dt.date(2028, 6, 1), 100.0)]
    y = b.yields(101.5, 7.125, m, b.parse_calls(text, m), dt.date(2026, 12, 18))
    assert y.worst == "call 2028-06-01 at 100.00"


def test_a_table_still_reads_year_by_year():
    import datetime as dt
    from engine import bond_math as b
    assert b.parse_calls("2027: 103.563%  2028: 101.781%  2029 and thereafter: 100.000%", dt.date(2031, 6, 1)) == [
        (dt.date(2027, 6, 1), 103.563), (dt.date(2028, 6, 1), 101.781), (dt.date(2029, 6, 1), 100.0)]


def test_the_reviews_two_examples_checked_by_hand():
    """The two bonds from the Dec 21 review, worked by hand (30/360, T+1, simple interest over the 30-day notice)."""
    day = D(2026, 12, 21)                                                    # settles Tue 22 Dec
    # 6.5% due 15 Jun 2029 at 102, callable at par since Jun 2026: paid 21 Jan 2027 (29 days on 30/360)
    y = b.yields(102, 6.5, D(2029, 6, 15), b.parse_calls("2026-06-15 100%", D(2029, 6, 15)), day)
    want = ((100 + 3.25 * 36 / 180) / (102 + 3.25 * 7 / 180) - 1) * 2 / (29 / 180)
    assert y.worst.startswith("call today") and y.ytw == pytest.approx(want) and round(y.ytw * 100, 2) == -17.95
    v = (1 + y.ytm / 2)                                                      # to maturity: 5 coupons, first 173/180 away
    dirty = sum((3.25 + (100 if k == 4 else 0)) / v ** (173 / 180 + k) for k in range(5))
    assert dirty == pytest.approx(102 + 3.25 * 7 / 180) and round(y.ytm * 100, 2) == 5.62
    # XPO 7.125% 2031 at 105, callable at 103.563 since Jun 2026: paid 21 Jan 2027 at 103.563 plus 50 days' coupon
    xpo = b.parse_calls("2026: 103.563% 2027: 101.781% 2028: 100%", D(2031, 6, 1))
    y = b.yields(105, 7.125, D(2031, 6, 1), xpo, day)
    want = ((103.563 + 3.5625 * 50 / 180) / (105 + 3.5625 * 21 / 180) - 1) * 2 / (29 / 180)
    assert y.worst_price == 103.563 and y.ytw == pytest.approx(want) and round(y.ytw * 100, 2) == -10.16
    assert b.yields(101, 7.125, D(2031, 6, 1), xpo, day).worst == "call 2028-06-01 at 100.00"   # below every call price


def test_price_files_from_a_european_excel_a_screen_copy_or_bid_and_ask_only():
    semi = b.read_price_file("Date;Price;Size\n2026-12-18;105,25;1.000.000\n2026-12-11;104,90;250.000\n".encode())
    assert [(p.day, p.price, p.size) for p in semi] == [("2026-12-11", 104.90, 250000.0),
                                                         ("2026-12-18", 105.25, 1000000.0)]
    assert b.read_price_file(b"Date\tPrice\n2026-12-18\t105.25\n")[0].price == 105.25      # tab separated
    assert b.read_price_file(b"Date,Price\n2026-12-18,105.25%\n")[0].price == 105.25       # a % sign after it
    mid = b.read_price_file(b"Date,PX_BID,PX_ASK\n2026-12-18,105.0,105.5\n")              # no price column
    assert mid[0].price == 105.25
