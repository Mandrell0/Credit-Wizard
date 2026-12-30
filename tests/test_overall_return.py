"""The portfolio's return since the very first buy: what was sold and what was added count for exactly the days they were held."""
import datetime as dt

import pytest

from engine import bond_math as bm
from engine import portfolio as P
from engine import portfolio_perf as F
from engine import portfolio_trades as T
from engine import timeframe as TF

D = dt.date
TODAY = D(2026, 12, 29)


def bond(name, cusip, cpn, par, price, day, **k):
    return P.Position(name, name.upper(), cusip, "notes", cpn, D(2033, 3, 15), par, price, day, industry=k.pop("industry", "X"), **k)


def pts(cusip, *rows):
    return [bm.PricePoint(d, p, cusip, None, "s") for d, p in rows]


# no coupons, so every figure can be worked out by hand: KEEP goes 100, 110 (Sep 29), 121 (Dec 29); GONE is sold at half price in April
KEEP = bond("Keep", "00000AAA1", 0.0, 100000, 100.0, D(2025, 12, 1))
GONE = bond("Gone", "11111BBB2", 0.0, 100000, 100.0, D(2025, 12, 1), sold_date=D(2026, 4, 29), sold_price=50.0, industry="Y")
PRICES = pts("00000AAA1", ("2025-12-01", 100), ("2026-09-29", 110), ("2026-12-29", 121)) + pts("11111BBB2", ("2025-12-01", 100))


def by_period(positions, prices=PRICES):
    return {g.name: g for g in F.periods(F.growth_line(positions, prices, TODAY), TODAY)}


def test_a_bond_sold_eight_months_ago_is_in_the_year_to_date_but_not_in_three_months():
    got = by_period([KEEP, GONE])
    assert got["Year to date"].ret == pytest.approx((150 / 200 * 1.21 - 1) * 100)          # the loss counts
    assert got["Since the first purchase"].ret == pytest.approx((150 / 200 * 1.21 - 1) * 100)
    assert got["Last 6 months"].ret == pytest.approx(21.0) and got["Last 3 months"].ret == pytest.approx(10.0)      # it does not
    alone = by_period([KEEP])
    assert got["Last 3 months"].ret == pytest.approx(alone["Last 3 months"].ret) and alone["Year to date"].ret == pytest.approx(21.0)
    assert F.held_during([KEEP, GONE], D(2025, 12, 31), TODAY) == (2, 1) and F.held_during([KEEP, GONE], D(2026, 9, 29), TODAY) == (1, 0)
    assert F.held_during([KEEP, GONE], D(2026, 4, 29), TODAY) == (1, 0)                       # sold the day the stretch starts


def test_the_chart_and_the_table_say_the_same_for_every_time_frame():
    line = F.growth_line([KEEP, GONE], PRICES, TODAY)
    got = {g.name: g.ret for g in F.periods(line, TODAY)}
    index = {(dt.date(2025, 11, 1) + dt.timedelta(days=i)): 100.0 + i for i in range(0, 424) if (dt.date(2025, 11, 1) + dt.timedelta(days=i)).weekday() < 5}
    for preset, name in (("3M", "Last 3 months"), ("6M", "Last 6 months"), ("YTD", "Year to date"), ("Max", "Since the first purchase")):
        start, end = TF.bounds(preset, TODAY)
        shown = TF.window({"Portfolio": F.as_return(line), "Index": sorted(index.items())}, start, end)
        assert shown["Portfolio"][0][0] == shown["Index"][0][0] == (start or D(2025, 12, 1))              # the same first day, weekends too
        assert TF.reindex(shown["Portfolio"])[-1][1] - 100 == pytest.approx(got[name])


def test_buying_more_counts_from_the_day_it_is_bought_at_the_price_paid():
    more = bond("Keep", "00000AAA1", 0.0, 300000, 88.0, D(2026, 9, 29))                       # bought under the market's 110
    got = by_period([KEEP, more])
    assert got["Last 3 months"].ret == pytest.approx((400 * 121 / (100 * 110 + 300 * 88) - 1) * 100)
    assert got["Year to date"].ret == pytest.approx((1.1 * 400 * 121 / (100 * 110 + 300 * 88) - 1) * 100)      # before it: the old lot alone
    old = pts("00000AAA1", ("2026-06-01", 60))                                               # a price from before a buy never values it
    late = bond("Late", "00000AAA1", 0.0, 100000, 100.0, D(2026, 12, 1))
    assert F.growth_line([late], old, TODAY)[-1][1] == pytest.approx(0.0)


def slow(positions, points, today):
    """The same return the long way round, straight from bond_math: dirty prices each day, coupons put back the day they settle."""
    day, level = min(p.purchase_date for p in positions), 1.0
    known = lambda p, d: max([(x.day, x.price) for x in points if x.cusip == p.cusip and p.purchase_date.isoformat() <= x.day <= d.isoformat()],     # noqa: E731
                             default=("", p.purchase_price))[1]

    def dirty(p, d):
        px = p.purchase_price if d == p.purchase_date else p.sold_price if d == p.sold_date else known(p, d)
        return px + bm.accrued(p.coupon, p.maturity, bm.settlement(d))
    while day < today:
        nxt = day + dt.timedelta(days=1)
        mine = [p for p in positions if p.purchase_date <= day and (p.sold_date is None or p.sold_date >= nxt)]
        a = sum(p.par * dirty(p, day) for p in mine)
        b = sum(p.par * (dirty(p, nxt) + F.coupons_between(p, bm.settlement(day), bm.settlement(nxt))) for p in mine)
        level *= b / a if a else 1.0
        day = nxt
    return (level - 1) * 100


def test_with_coupons_it_matches_the_long_way_round():
    book = [bond("A", "00000AAA1", 7.0, 100000, 99.0, D(2025, 11, 14)), bond("A", "00000AAA1", 7.0, 250000, 103.5, D(2026, 5, 30)),
            bond("B", "11111BBB2", 9.25, 400000, 101.0, D(2025, 12, 5), sold_date=D(2026, 8, 7), sold_price=96.25),
            bond("C", "22222CCC3", 5.5, 50000, 92.0, D(2026, 3, 2), sold_date=D(2026, 12, 11), sold_price=95.0)]
    prices = pts("00000AAA1", ("2025-11-30", 98), ("2026-02-28", 101), ("2026-09-15", 104), ("2026-12-29", 105)) + pts(
        "11111BBB2", ("2026-01-31", 100), ("2026-06-30", 97)) + pts("22222CCC3", ("2026-07-01", 94))
    line = dict(F.growth_line(book, prices, TODAY))
    assert len(line) == (TODAY - D(2025, 11, 14)).days + 1
    for day in (D(2026, 3, 16), D(2026, 8, 7), D(2026, 12, 11), TODAY):
        assert line[day] == pytest.approx(slow(book, prices, day), abs=1e-6), day


def test_the_dollars_made_add_up():
    held = F.bond_return(bond("A", "00000AAA1", 8.0, 100000, 100.0, D(2026, 3, 13)), 104.0, TODAY)
    sold = bond("B", "11111BBB2", 8.0, 200000, 100.0, D(2026, 3, 13), sold_date=D(2026, 9, 14), sold_price=99.0)
    o = F.overall([held], [sold])
    assert o.sold == pytest.approx(200000 * (-1 + 4) / 100, rel=0.02)                      # half a year's coupon, less a point
    assert o.held == pytest.approx(held.total_return * held.cost / 100) and o.made == pytest.approx(o.held + o.sold)


def test_what_cannot_be_counted_is_named():
    none = bond("Nocusip", "", 5.0, 1000, 100.0, D(2026, 1, 5))
    unpriced = bond("Gone2", "33333DDD4", 0.0, 100000, 100.0, D(2026, 1, 5), sold_date=D(2026, 3, 5), sold_price=110.0)
    assert F.left_out([KEEP, none, unpriced], PRICES, TODAY) == ["Nocusip: notes"]              # a sale is enough to count
    assert dict(F.growth_line([unpriced], PRICES, TODAY))[D(2026, 3, 5)] == pytest.approx(10.0)


def test_presets_start_on_the_same_day_of_the_month():
    assert [TF.start_of(c, TODAY) for c in ("3M", "6M", "YTD", "1Y")] == [D(2026, 9, 29), D(2026, 6, 29), D(2025, 12, 31), D(2025, 12, 29)]
    assert TF.start_of("3M", D(2026, 5, 31)) == D(2026, 2, 28) and TF.start_of("3M", D(2026, 1, 31)) == D(2025, 10, 31)


def test_the_sheet_takes_bonds_already_sold():
    head = "Company,CUSIP,Bond,Coupon (%),Maturity,Par held ($),Purchase price,Purchase date,Price now,Sale date,Sale price\n"
    row = "Acme,00000AAA1,7% notes,7,2031-06-01,100000,{},{},{},{},{}\n"
    raw = (head + row.format(100, "2026-01-05", 101, "", "") + row.format(98, "2025-06-02", "", "2026-03-02", 99.5) + row.format(98, "2025-06-02", "", "", 99.5)
           + row.format(98, "2025-06-02", "", "2025-01-02", 99.5)).encode()
    got, problems = P.read_sheet(raw, "s.csv")
    assert [(p.purchase_price, p.price, p.sold_date, p.sold_price) for p in got[:3]] == [
        (100, 101, None, None), (98, None, D(2026, 3, 2), 99.5), (98, None, None, None)]
    assert len(problems) == 2 and "no sale date" in problems[0] and "later sale date" in problems[1]
    now, sold = T.apply(got[:3], [])
    assert [p.par for p in now] == [100000, 100000] and [p.sold_price for p in sold] == [99.5]
    assert T.unpack(T.pack(got[:3], [], [], False, TODAY)).positions[1] == got[1]
    assert b"Sale date,Sale price" in P.template_csv()


def test_a_past_sell_only_takes_what_was_held_that_day():
    late = bond("Keep", "00000AAA1", 0.0, 50000, 105.0, D(2026, 10, 1))
    now, sold = T.apply([KEEP, late], [T.Trade("sell", D(2026, 5, 1), T.key_of(KEEP), 500000, 100)])
    assert [p.par for p in now] == [50000] and [(p.par, p.sold_date) for p in sold] == [(100000, D(2026, 5, 1))]
    assert T.price_on(PRICES, T.key_of(KEEP), D(2026, 10, 3)) == 110 and T.price_on(PRICES, T.key_of(KEEP), D(2026, 11, 20)) is None
