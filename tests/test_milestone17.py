"""Milestone 17: every figure the analysts' forecasts can give, from one saved reply."""
import json

from engine import analysts as an
from engine import market

RAW = {"estimates": [
    {"date": "2026-12-31", "horizon": "fiscal year", "revenue_estimate_average": "9000000000",
     "revenue_estimate_low": "8800000000", "revenue_estimate_high": "9200000000",
     "revenue_estimate_analyst_count": "20", "eps_estimate_average": "5.00", "eps_estimate_low": "4.80",
     "eps_estimate_high": "5.20", "eps_estimate_analyst_count": "22", "eps_estimate_average_7_days_ago": "4.98",
     "eps_estimate_average_30_days_ago": "4.90", "eps_estimate_average_60_days_ago": "4.80",
     "eps_estimate_average_90_days_ago": "4.70", "eps_estimate_revision_up_trailing_7_days": "3",
     "eps_estimate_revision_down_trailing_7_days": None, "eps_estimate_revision_up_trailing_30_days": "12",
     "eps_estimate_revision_down_trailing_30_days": "1"},
    {"date": "2027-12-31", "horizon": "fiscal year", "revenue_estimate_average": "9900000000",
     "revenue_estimate_low": "9000000000", "revenue_estimate_high": "10800000000",
     "revenue_estimate_analyst_count": "18", "eps_estimate_average": "6.00", "eps_estimate_low": "5.00",
     "eps_estimate_high": "7.00", "eps_estimate_analyst_count": "20"},
    {"date": "2026-12-31", "horizon": "fiscal quarter", "revenue_estimate_average": "2300000000",
     "eps_estimate_average": "1.40", "revenue_estimate_analyst_count": "15", "eps_estimate_analyst_count": "16"},
    {"date": "2027-03-31", "horizon": "fiscal quarter", "revenue_estimate_average": "2310000000",
     "eps_estimate_average": "1.42"}]}                       # made-up numbers


def test_every_figure_comes_from_the_one_reply():
    e = an.parse(RAW)
    y = an.years(e)
    assert [x.year for x in y] == [2026, 2027] and y[0].revenue == 9000 and y[0].eps_analysts == 22
    assert round(y[0].spread("revenue"), 3) == 0.044 and round(y[1].spread("eps"), 3) == 0.333
    assert round(y[0].change(90), 4) == round(5.0 / 4.7 - 1, 4) and y[1].change(90) is None
    assert y[0].up == {7: 3, 30: 12} and y[0].down == {7: 0, 30: 1}
    assert round(an.growth(e)[2027], 3) == 0.1
    q = an.quarters(e, "2026-12-01")
    assert [x.label for x in q] == ["Q ending Dec 2026", "Q ending Mar 2027"] and q[0].revenue == 2300
    assert an.implied_net_income(y[0], 120.0) == 600.0


def test_the_readings_say_what_it_means():
    e = an.parse(RAW)
    assert "growing more confident" in an.trend_reading(e) and "12 analysts raised and 1 cut" in an.trend_reading(e)
    assert "disagree most on 2027 EPS (range 33%" in an.spread_reading(e)
    g = an.growth(e)
    assert "more hopeful" in an.growth_reading(g, {2027: 0.16})
    assert "in line with the Street" in an.growth_reading(g, {2027: 0.105})


def test_saved_estimates_take_the_shares_from_the_market_copy(tmp_path):
    est, mkt = tmp_path / "e.json", tmp_path / "m.json"
    est.write_text(json.dumps({"1166003": {"ticker": "XPO", "fetched": "2026-12-14", "raw": RAW}}))
    mkt.write_text(json.dumps({"1166003": {"shares": 117e6, "shares_date": "2026-10-24", "shares_form": "10-Q"}}))
    hit = market.saved_estimates("1166003", est, mkt)
    assert hit["shares"] == 117e6 and hit["shares_form"] == "10-Q" and hit["raw"] == RAW
    assert market.saved_estimates("", est, mkt) == {}
