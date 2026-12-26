"""How the portfolio did, how spread out it is, the market's lines and the recommendations. FRED and Alpha Vantage
are never called: their answers are made up."""
import datetime as dt
import json

import pytest

from engine import bond_math as bm
from engine import fred
from engine import portfolio as P
from engine import portfolio_perf as F

TODAY = dt.date(2026, 12, 20)


def _pos(company, cusip, coupon, mat, par, buy, bought, price=None, rating="BB", industry="Transport", calls=""):
    return P.Position(company, company[:4].upper(), cusip, f"{coupon}% notes due {mat.year}", coupon, mat, par, buy,
                      bought, price, rating, industry, "", calls)


def _book():
    return [_pos("Acme Freight", "00000AAA1", 7.125, dt.date(2031, 6, 1), 400000, 101.0, dt.date(2025, 12, 1), 90.0),
            _pos("Beta Retail", "11111BBB2", 5.75, dt.date(2029, 6, 30), 300000, 95.0, dt.date(2025, 6, 1), 99.0,
                 "B", "Retail"),
            _pos("Gamma Chem", "22222CCC3", 8.0, dt.date(2032, 3, 15), 200000, 100.0, dt.date(2026, 3, 1), 100.5,
                 "BB-", "Chemicals")]


def test_total_return_counts_price_coupons_and_accrued_interest():
    p = _book()[1]
    b = F.bond_return(p, 99.0, TODAY)
    assert b.price_change == pytest.approx((99 / 95 - 1) * 100)
    paid = F.coupons_between(p, bm.settlement(p.purchase_date), bm.settlement(TODAY))
    assert paid == pytest.approx(8.625)                      # Jun 30 2025, Dec 30 2025, Jun 30 2026: 2.875 each
    a0 = bm.accrued(5.75, p.maturity, bm.settlement(p.purchase_date))
    a1 = bm.accrued(5.75, p.maturity, bm.settlement(TODAY))
    assert b.total_return == pytest.approx(((99 + a1 + paid) / (95 + a0) - 1) * 100)
    assert b.yearly is not None and b.years == pytest.approx((TODAY - p.purchase_date).days / 365.25)
    assert F.bond_return(p, None, TODAY).total_return is None


def test_best_worst_and_the_portfolio_total():
    v = P.value(_book(), {}, TODAY)
    perfs = F.performance(v, TODAY)
    best, worst = F.best_worst(perfs)
    assert best.company == "Beta Retail" and worst.company == "Acme Freight"
    total, yearly = F.portfolio_total(perfs)
    cost = sum(b.cost for b in perfs)
    assert total == pytest.approx(sum(b.total_return * b.cost for b in perfs) / cost)
    assert yearly is not None


def test_history_from_a_price_file_by_cusip():
    pts = [bm.PricePoint("2026-01-15", 100.0, "00000AAA1"), bm.PricePoint("2026-06-15", 103.0, "00000AAA1"),
           bm.PricePoint("2026-12-15", 98.0, "00000AAA1"), bm.PricePoint("2026-06-15", 97.0, "11111BBB2")]
    h = F.history(_book(), pts, TODAY)
    assert set(h) == {"Portfolio", "Transport", "Retail"}       # Gamma has no prices in the file
    port = h["Portfolio"]
    assert port[0][0] == dt.date(2025, 6, 1) and port[-1][0] == TODAY
    assert port[0][1] == pytest.approx(0.0, abs=0.01)            # day one: bought at the purchase price
    years = F.calendar_years(port)
    assert set(years) == {2025, 2026}
    end = (1 + years[2025] / 100) * (1 + years[2026] / 100) - 1
    assert end * 100 == pytest.approx(port[-1][1], abs=1e-6)
    assert F.history(_book(), [], TODAY) == {}


def test_diversification_counts_equal_size_issuers():
    s = P.summary(P.value(_book(), {}, TODAY))
    d = F.diversification(s)
    assert d.issuer_hhi == pytest.approx(sum(w * w for w in s.by_issuer.values()))
    assert 2.5 < d.issuer_effective < 3.0 and d.verdict.startswith("Concentrated")
    assert d.largest_issuer[0] == "Acme Freight"


def test_rebased_benchmark_and_the_industry_lookups():
    obs = {"2026-01-02": 200.0, "2026-06-01": 210.0, "2025-12-01": 190.0}
    assert F.rebased(obs, dt.date(2026, 1, 1)) == [(dt.date(2026, 1, 2), 100.0), (dt.date(2026, 6, 1), 105.0)]
    assert F.sector_for("Transportation & logistics")[0] == "IYT"
    assert F.sector_for("Specialty chemicals")[0] == "XLB"
    assert F.activity_for("Chemicals")[0] == fred.DEMAND["Chemicals"][0]
    assert F.activity_for("Trucking")[0] == fred.DEMAND["Transportation"][0]      # through the stock fund's group
    assert F.sector_for("Something odd") is None


def test_sector_prices_need_a_key_and_use_the_saved_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(F.keys, "secret", lambda name: "")
    closes, msg = F.sector_prices("XLI", TODAY, cache=tmp_path / "s.json")
    assert closes == {} and "ALPHAVANTAGE_API_KEY" in msg
    (tmp_path / "s.json").write_text(json.dumps({"XLI": {"fetched": "2026-12-18", "closes": {"2026-12-12": 140.0}}}))
    closes, msg = F.sector_prices("XLI", TODAY, cache=tmp_path / "s.json")
    assert closes == {"2026-12-12": 140.0} and msg == ""


def _series(sid, start_value, end_value):
    return fred.Series(sid, obs={"2025-06-02": start_value, "2025-12-01": start_value, "2026-03-02": start_value,
                                 "2026-12-18": end_value})


def test_a_loser_is_looked_back_on_against_its_rating_tranche():
    v = P.value(_book(), {}, TODAY)
    perfs = F.performance(v, TODAY)
    flat = _series("BAMLH0A1HYBBEY", 6.5, 6.5)                  # BB yields did not move: the loss is the company's
    rec = F.look_back(v[0], perfs[0], flat, TODAY)
    assert rec.level == "act" and "came from this company" in rec.text and rec.lesson
    up = _series("BAMLH0A1HYBBEY", 6.0, 9.0)                    # BB yields rose more than Acme's: the market
    rec = F.look_back(v[0], perfs[0], up, TODAY)
    assert "mostly the market" in rec.text
    assert F.look_back(v[1], perfs[1], flat, TODAY) is None     # Beta made money


def test_recommendations_put_actions_first():
    v = P.value(_book(), {}, TODAY)
    s = P.summary(v)
    perfs = F.performance(v, TODAY)
    yields = {"BB": _series("BB", 6.5, 6.5), "B": _series("B", 8.0, 8.0)}
    recs = F.recommendations(v, s, perfs, yields, F.diversification(s), TODAY)
    levels = [r.level for r in recs]
    assert levels == sorted(levels, key={"act": 0, "watch": 1, "good": 2}.get)
    text = " ".join(r.text for r in recs)
    assert "equal-size issuers" in text
    assert "Best so far: Beta Retail" in text
    assert "below bonds rated B" in text                          # Beta yields ~6% against B at 8%
    assert F.lessons(recs)


def test_gone_wrong_leads_with_losers_and_says_why():
    v = P.value(_book(), {}, TODAY)
    perfs = F.performance(v, TODAY)
    flat = _series("BAMLH0A1HYBBEY", 6.5, 6.5)
    wrong = F.gone_wrong(v, perfs, {"BB": flat}, {}, TODAY)
    assert [g.company for g in wrong][:1] == ["Acme Freight"]                    # bought at 101, now 90
    acme = wrong[0]
    assert acme.kind == "Losing money" and acme.level == "act" and acme.total_return < 0
    assert "this company, not the market" in acme.why and "Recheck what the pitch missed" in acme.next_time
    assert acme.made < 0 and acme.expected and acme.dollars > 0
    assert "Beta Retail" not in [g.company for g in wrong]                    # bought at 95, now 99: ahead of plan


def test_a_bond_that_makes_money_but_less_than_its_yield_is_flagged():
    book = [_pos("Delta Foods", "33333DDD4", 6.0, dt.date(2030, 6, 1), 100000, 100.0, dt.date(2026, 1, 15), 97.5,
                 "BB", "Food")]
    v = P.value(book, {}, TODAY)
    perfs = F.performance(v, TODAY)
    assert 0 < perfs[0].total_return
    exp = F.expected_return(book[0], perfs[0].years)
    assert 5 < exp < 6.5                                                      # ~6% a year for most of a year
    wrong = F.gone_wrong(v, perfs, {}, {}, TODAY)
    assert len(wrong) == 1 and wrong[0].kind == "Earning less than expected" and wrong[0].level == "watch"
    peers = fred.Series("BAMLHYH0A1BBTRIV", obs={"2026-01-15": 1000.0, "2026-12-18": 1080.0})
    wrong = F.gone_wrong(v, perfs, {}, {"BB": peers}, TODAY)
    assert abs(wrong[0].peers - 8.0) < 0.01 and "returned +8.0%" in wrong[0].why


def test_recommendations_can_leave_the_look_backs_out():
    v = P.value(_book(), {}, TODAY)
    s = P.summary(v)
    perfs = F.performance(v, TODAY)
    yields = {"BB": _series("BB", 6.5, 6.5), "B": _series("B", 8.0, 8.0)}
    recs = F.recommendations(v, s, perfs, yields, F.diversification(s), TODAY, look_backs=False)
    assert not [r for r in recs if r.area == "Look back" and r.level != "good"]


def test_industry_bonds_draw_our_bonds_and_their_average():
    book = _book() + [_pos("Echo Rail", "44444EEE5", 6.0, dt.date(2030, 1, 1), 100000, 100.0, dt.date(2026, 2, 1),
                           None)]
    pts = [bm.PricePoint("2026-06-01", 100.0, "00000AAA1"), bm.PricePoint("2026-12-18", 90.0, "00000AAA1"),
           bm.PricePoint("2026-06-01", 100.0, "44444EEE5"), bm.PricePoint("2026-12-18", 102.0, "44444EEE5"),
           bm.PricePoint("2026-06-01", 95.0, "11111BBB2"), bm.PricePoint("2026-12-18", 99.0, "11111BBB2")]
    lines = F.industry_bonds(book, pts, "Transport", TODAY)
    assert set(lines) == {"Acme Freight", "Echo Rail", "Average of our bonds"}    # Beta is Retail
    assert abs(lines["Acme Freight"][-1][1] + 10.0) < 1e-9 and abs(lines["Echo Rail"][-1][1] - 2.0) < 1e-9
    assert abs(lines["Average of our bonds"][-1][1] + 4.0) < 1e-9
    assert F.industry_bonds(book, pts[:1], "Transport", TODAY) == {}           # one price is not a line


# ----------------------------------------------------------------------------------------------- time frames, funds
def test_weekly_closes_prefer_the_adjusted_close_and_say_when_it_is_missing():
    raw = {"Meta Data": {}, "Weekly Adjusted Time Series": {
        "2026-12-18": {"1. open": "21.0", "4. close": "21.10", "5. adjusted close": "21.10", "7. dividend amount": "0"},
        "2026-12-11": {"4. close": "21.00", "5. adjusted close": "20.90", "7. dividend amount": "0.11"},
        "2010-01-01": {"4. close": "18.0", "5. adjusted close": "9.0"}}}
    closes, plain = F.weekly_closes(raw, True, TODAY)
    assert closes == {"2026-12-18": 21.10, "2026-12-11": 20.90} and not plain
    plain_raw = {"Weekly Time Series": {"2026-12-18": {"4. close": "21.10"}}}
    assert F.weekly_closes(plain_raw, True, TODAY) == ({"2026-12-18": 21.10}, True)
    assert F.weekly_closes(plain_raw, False, TODAY) == ({"2026-12-18": 21.10}, False)


def test_fund_benchmarks_are_saved_apart_from_the_plain_closes(tmp_path):
    cache = tmp_path / "sector.json"
    cache.write_text(json.dumps({"BKLN": {"fetched": "2026-12-19", "closes": {"2026-12-18": 1.0}},
                                 "BKLN:adjusted": {"fetched": "2026-12-19", "closes": {"2026-12-18": 2.0},
                                                   "plain": False}}))
    name = next(k for k, t in F.ETF_BENCHMARKS.items() if t == "BKLN")
    assert "Morningstar LSTA" in name
    assert F.etf_benchmark(name, TODAY, cache, fetch=False) == ({"2026-12-18": 2.0}, "")
    assert F.sector_prices("BKLN", TODAY, cache, fetch=False)[0] == {"2026-12-18": 1.0}
    assert F.sector_prices("HYG", TODAY, cache, fetch=False, adjusted=True) == ({}, "Not saved yet.")


def test_the_bond_market_view_follows_the_time_frame():
    book = _book()
    pts = [bm.PricePoint("2025-06-01", 100.0, "00000AAA1"), bm.PricePoint("2026-06-01", 95.0, "00000AAA1"),
           bm.PricePoint("2026-12-01", 97.0, "00000AAA1")]
    year = F.industry_bonds(book, pts, "Transport", TODAY)
    assert year["Acme Freight"][0] == (dt.date(2026, 6, 1), 0.0)
    longer = F.industry_bonds(book, pts, "Transport", TODAY, start=dt.date(2025, 1, 1))
    assert longer["Acme Freight"][0][0] == dt.date(2025, 6, 1)
    assert longer["Acme Freight"][-1][1] == pytest.approx(-3.0)


def test_relative_value_leaves_out_a_call_today():
    """A bond priced to a call today yields about -13% for a month; set against its tranche's yield to worst that
    would read as 20 points 'rich'. The comparison uses the bond's yield to worst over its life instead."""
    callable_now = _pos("Xray Freight", "55555XXX5", 7.125, dt.date(2031, 6, 1), 100000, 104.5, dt.date(2026, 1, 14),
                        105.25, "BB", "Transport", "2026-06-01 103.563%; 2027-06-01 101.781%; 2028-06-01 100%")
    v = P.value([callable_now], {}, TODAY)
    assert v[0].ytw < 0                                                       # the screen still shows the call today
    perfs = F.performance(v, TODAY)
    recs = F.recommendations(v, P.summary(v), perfs, {"BB": _series("BB", 6.5, 6.5)}, F.diversification(P.summary(v)),
                             TODAY)
    rv = [r.text for r in recs if r.area == "Relative value"]
    life = bm.yields(105.25, 7.125, dt.date(2031, 6, 1), bm.parse_calls(callable_now.calls, callable_now.maturity),
                     TODAY, call_today=False)
    assert life.worst.startswith("call 2027-06-01") and life.ytw * 100 > -2   # still rich, but not -13%
    assert rv == [rv[0]] and f"yields {life.ytw * 100:.2f}%" in rv[0], rv


def _bills(rate=4.0, start=dt.date(2025, 5, 1), days=500):
    return fred.Series(F.RISK_FREE, obs={(start + dt.timedelta(days=i)).isoformat(): rate for i in range(days)})


def test_treasury_bills_earn_their_yield():
    i = F.risk_free_index(_bills(), dt.date(2026, 12, 19))
    assert F.index_return(i, dt.date(2025, 6, 1), dt.date(2026, 6, 1)) == pytest.approx(4.04, abs=0.001)   # (1 + 2%)^2
    assert i.latest()[0] == "2026-12-19"                         # carried to today at the last yield
    assert F.risk_free_index(None) is None and F.risk_free_index(fred.Series("x")) is None


def test_an_index_is_not_compared_outside_its_history_or_when_the_copy_is_old():
    s = fred.Series("x", obs={"2026-01-02": 100.0, "2026-06-01": 110.0})
    assert F.index_return(s, dt.date(2026, 1, 5), dt.date(2026, 6, 3)) == pytest.approx(10.0)
    assert F.index_return(s, dt.date(2025, 12, 1), dt.date(2026, 6, 3)) is None
    assert F.index_return(s, dt.date(2026, 1, 5), dt.date(2026, 9, 1)) is None
    assert F.index_return(None, dt.date(2026, 1, 5), TODAY) is None


def test_the_growth_line_reinvests_coupons_and_ignores_new_purchases():
    a = P.Position(company="A", cusip="00000AAA1", coupon=8.0, maturity=dt.date(2033, 1, 15), par=1e6, purchase_price=100.0,
                   purchase_date=dt.date(2024, 12, 16), industry="X")
    pts = [bm.PricePoint("2024-12-16", 100.0, "00000AAA1")]
    alone = F.growth_line([a], pts, TODAY)
    assert alone[-1][1] == pytest.approx(((1.04 ** 2) ** ((TODAY - dt.date(2024, 12, 16)).days / 365.25) - 1) * 100, abs=0.25)
    b = P.Position(company="B", cusip="00000BBB1", coupon=8.0, maturity=dt.date(2033, 1, 15), par=5e6, purchase_price=100.0,
                   purchase_date=dt.date(2026, 12, 7), industry="Y")
    both = F.growth_line([a, b], pts + [bm.PricePoint("2026-12-07", 100.0, "00000BBB1")], TODAY)
    assert both[-1][1] == pytest.approx(alone[-1][1], abs=0.05)               # the big new bond does not dilute it
    assert set(F.growth_lines([a, b], pts, TODAY)) == {"Portfolio", "X"}


def test_each_bond_against_its_ratings_index_and_bills():
    book = _book()
    valued = P.value(book, {}, TODAY)
    perfs = F.performance(valued, TODAY)
    idx = {k: fred.Series(k, obs={(dt.date(2025, 1, 1) + dt.timedelta(days=i)).isoformat(): 100 + i / 100 for i in range(720)})
           for k in ("BBB", "BB", "B")}
    rows = F.against_rating(valued, perfs, idx, F.risk_free_index(_bills(days=600), TODAY), TODAY)
    assert rows and all(x.gap is None or x.gap == pytest.approx(x.ret - x.index_ret) for x in rows)
    gaps = [x.gap for x in rows if x.gap is not None]
    assert gaps and gaps == sorted(gaps, reverse=True)
    assert all(x.gap is None for x in F.against_rating(valued, perfs, {}, None, TODAY))


def test_a_share_split_is_not_a_fall():
    got = F.without_splits({"2025-11-21": 230.0, "2025-11-28": 236.0, "2025-12-05": 119.0, "2025-12-12": 121.0})
    assert got == {"2025-11-21": 115.0, "2025-11-28": 118.0, "2025-12-05": 119.0, "2025-12-12": 121.0}
    crash = {"2020-03-06": 100.0, "2020-03-13": 80.0, "2020-03-20": 65.0}            # a real fall stays
    assert F.without_splits(crash) == crash and F.without_splits({}) == {}
    assert F.without_splits({"2025-01-03": 10.0, "2025-01-10": 41.0})["2025-01-03"] == 40.0       # a reverse split
