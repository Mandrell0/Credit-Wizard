"""The example high yield portfolio: the sheet itself (20 public 144A bonds, four per sector, all inside the fund's
B to BBB range) and the checkbox in the portfolio function's left column."""
import collections
import csv
import datetime as dt
import io

from streamlit.testing.v1 import AppTest

from engine import portfolio as pf
from engine import portfolio_perf as perf
from test_app import APP
from test_portfolio_app import page

SECTORS = {"Industrials", "Energy", "Healthcare", "Consumer", "TMT"}


def cusip_ok(c: str) -> bool:
    total = 0
    for i, ch in enumerate(c[:8]):
        v = int(ch) if ch.isdigit() else ord(ch.upper()) - 55
        v = v * 2 if i % 2 else v
        total += v // 10 + v % 10
    return len(c) == 9 and str((10 - total % 10) % 10) == c[8]


def test_the_example_sheet_reads_cleanly():
    positions, problems = pf.read_sheet(pf.example_sheet(), pf.EXAMPLE_SHEET.name)
    assert problems == []
    assert len(positions) == 20
    assert collections.Counter(p.industry for p in positions) == {s: 4 for s in SECTORS}
    assert len({p.company for p in positions}) == 20 and len({p.cusip for p in positions}) == 20
    for p in positions:
        assert cusip_ok(p.cusip), p.cusip
        assert p.coupon and p.maturity and p.par == 100000 and 94 <= p.purchase_price <= 106
        assert dt.date(2026, 1, 1) <= p.purchase_date <= dt.date(2026, 10, 31)
        assert p.price is None                                   # prices come from FINRA or the example's paths
        assert pf.SCALE.index(pf.MANDATE[0]) <= pf.SCALE.index(p.rating) <= pf.SCALE.index(pf.MANDATE[1]), p
        assert f"{p.coupon:.3f}%" in p.bond and str(p.maturity.year) in p.bond
        assert p.ticker and p.analyst == "Firstname Lastname"
        assert perf.sector_for(p.industry)


def test_the_example_sheet_has_the_template_columns_and_a_sources_note():
    head = next(csv.reader(io.StringIO(pf.example_sheet().decode())))
    assert head == pf.COLUMNS
    note = (pf.EXAMPLE_SHEET.parent / "SOURCES.md").read_text()
    assert "Bloomberg" in note and "Example" in note
    for p in pf.read_sheet(pf.example_sheet())[0]:
        assert p.cusip in note


def test_the_example_portfolio_fits_the_mandate_and_spreads_out():
    positions, _ = pf.read_sheet(pf.example_sheet())
    s = pf.summary(pf.value(positions, {}))
    assert abs(s.market_value - 2_000_000) < 100_000                 # $2.0 million of face, plus accrued interest
    assert not [f for f in s.flags if "outside" in f or "%" in f and "issuer" in f.lower()]
    assert max(s.by_industry.values()) <= pf.CONCENTRATION_INDUSTRY


def open_example(monkeypatch):
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.run()
    assert not at.exception, at.exception
    assert at.checkbox(key="pf_example").value is False
    at.checkbox(key="pf_example").check().run()
    assert not at.exception, at.exception
    return at


def test_ticking_the_example_fills_all_four_tabs(monkeypatch):
    at = open_example(monkeypatch)
    text = page(at)
    for bit in ("U9840LAB1", "CoreWeave", "Tenet Healthcare", "Allocation by industry", "Diversification",
                "Example: real bonds", "TMT", "Healthcare", "on a made-up example path", "Example price, made up",
                "Portfolio Returns Over Time", "Bond market view", "Bonds That Went Wrong", "Losing money",
                "Part 1. Check Every Holding", "Part 2. Build One Bond", "price plus accrued interest plus the coupons",
                "Yield to maturity only", "leaving out calls today", "repricing each bond to worst"):
        assert bit in text, bit
    assert sum(e.label == "What this chart shows" for e in at.expander) >= 3      # the long explanations, closed
    assert "have no price now" not in text                       # every example bond has a price (made up here)
    assert len({p.purchase_date for p in at.session_state["pf_positions"]}) > 10
    assert "outside the fund's B to BBB range" not in text
    assert at.button(key="pf_schedule_go")                       # Schedule of Quarterly Releases has the companies
    assert "Get the dates for 20 companies" in at.button(key="pf_schedule_go").label
    labels = at.selectbox(key="pu_holding").options                # the report tab offers the example holdings
    assert len(labels) >= 20


def test_unticking_the_example_clears_it(monkeypatch):
    at = open_example(monkeypatch)
    at.checkbox(key="pf_example").uncheck().run()
    assert not at.exception, at.exception
    assert "U9840LAB1" not in page(at)
    assert "tick the example" in page(at)


def test_an_uploaded_sheet_wins_over_the_example(monkeypatch):
    from test_portfolio import SHEET
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.session_state["pf_sheet_given"] = (SHEET.encode(), "holdings.csv")
    at.run()
    assert not at.exception, at.exception
    assert at.checkbox(key="pf_example").disabled
    assert "00000AAA1" in page(at) and "U9840LAB1" not in page(at)
    assert at.session_state["pf_sources"] == {} and "made-up example path" not in page(at)   # never made up


def test_example_prices_are_made_up_only_for_example_bonds_and_real_trades_win():
    from engine import bond_math as bm
    from engine import portfolio_example as ex
    today = dt.date(2026, 12, 20)
    positions, _ = pf.read_sheet(pf.example_sheet())
    mine = pf.Position("Our Own Co.", cusip="00000AAA1", coupon=6.0, maturity=dt.date(2030, 1, 1), par=100000,
                       purchase_price=100.0, purchase_date=dt.date(2026, 3, 1))
    xpo = positions[0]
    real = {xpo.cusip: [bm.PricePoint("2026-01-13", 103.9, xpo.cusip, None, "FINRA TRACE"),
                        bm.PricePoint("2026-12-18", 106.0, xpo.cusip, None, "FINRA TRACE")]}
    e = ex.build(positions + [mine], real, today)
    assert not [pt for pt in e.points if pt.cusip == "00000AAA1"]          # a real holding never gets made-up prices
    assert e.positions[-1] is mine and "Our Own Co." not in e.made_up
    assert e.real == ["XPO"] and len(e.made_up) == 19
    assert e.positions[0].purchase_price == 103.9                          # bought at FINRA's price near the date
    xpo_pts = [pt for pt in e.points if pt.cusip == xpo.cusip]
    assert [pt.price for pt in xpo_pts] == [103.9, 106.0] and all(pt.source == "FINRA TRACE" for pt in xpo_pts)
    assert e.sources[xpo.cusip[:8]] == "FINRA TRACE"
    ends = ex.end_prices()
    for p in positions[1:]:
        path = [pt for pt in e.points if pt.cusip == p.cusip]
        assert path[0].day == p.purchase_date.isoformat() and path[0].price == p.purchase_price
        assert path[-1].day == today.isoformat() and path[-1].price == ends[p.cusip]
        assert all(pt.source == ex.MADE_UP for pt in path)
        assert all(60 < pt.price < 130 for pt in path)
    again = ex.build(positions, {}, today)                                 # the same path every time
    assert [pt.price for pt in again.points[:30]] == [pt.price for pt in ex.build(positions, {}, today).points[:30]]


def test_the_example_has_winners_losers_and_underperformers():
    from engine import portfolio_example as ex
    today = dt.date(2026, 12, 20)
    positions, _ = pf.read_sheet(pf.example_sheet())
    e = ex.build(positions, {}, today)
    latest = {}
    for pt in sorted(e.points, key=lambda x: x.day):
        latest[pt.cusip[:8]] = pt.price
    v = pf.value(e.positions, latest, today, e.sources)
    perfs = perf.performance(v, today)
    wrong = perf.gone_wrong(v, perfs, {}, {}, today)
    kinds = collections.Counter(g.kind for g in wrong)
    assert kinds["Losing money"] >= 2 and kinds["Earning less than expected"] >= 2
    assert wrong[0].kind == "Losing money" and wrong[0].company == "Acadia Healthcare"      # the biggest $ loss
    assert sum(1 for b in perfs if b.total_return and b.total_return > 0) >= 12
    assert all(x.price_source == ex.MADE_UP for x in v)


def test_the_example_asks_finra_and_marks_what_is_made_up(monkeypatch):
    from engine import bond_math as bm
    from engine import finra
    asked = []

    def trades(cusip, days=30, today=None, timeout=20):
        asked.append(cusip)
        if cusip != "U9840LAB1":
            return [], "FINRA has no trades"
        return [bm.PricePoint("2026-01-12", 104.0, cusip, None, "FINRA TRACE"),
                bm.PricePoint("2026-12-18", 106.25, cusip, None, "FINRA TRACE")], "2 trades"
    monkeypatch.setattr(finra, "enabled", lambda: True)
    monkeypatch.setattr(finra, "fetch_trades", trades)
    at = open_example(monkeypatch)
    text = page(at)
    assert len(asked) == 20
    assert "**1** bond from real trades" in text and "**19** on a made-up example path" in text
    assert "pf_finra" not in [b.key for b in at.button]          # the example asks FINRA by itself
    assert at.session_state["pf_sources"]["U9840LAB"] == "FINRA TRACE"
    assert "106.25" in text


def test_the_quarterly_review_holds_the_holdings_check_and_the_report(monkeypatch):
    at = open_example(monkeypatch)
    assert at.tabs[3].label == "Quarterly Review: Check Holdings and Build the Report"
    text = page(at)
    assert text.index("Part 1. Check Every Holding") < text.index("Part 2. Build One Bond")
    assert "No holdings yet" in text and "Quarterly Portfolio Management Report" in text
    assert not [e for e in at.expander if "Check each holding" in e.label]    # no second copy in Manage


def test_filling_the_quarterly_report_from_the_example_brings_todays_price(monkeypatch):
    """The sheet has no 'Price now', but the portfolio has one (here the example's): Fill in uses it, so the report
    shows the change since the pitch. A schedule with only a first call date is not judged for the call."""
    at = open_example(monkeypatch)
    labels = at.selectbox(key="pu_holding").options
    bldr = next(i for i, x in enumerate(labels) if x.startswith("Builders FirstSource")) - 1     # first: 'Pick a bond'
    at.session_state["pu_holding"] = bldr
    at.run()
    at.button(key="pu_fill").click().run()
    assert not at.exception, at.exception
    assert at.session_state["pu_price_now"] == 100.5                     # the example price, as on Manage the Portfolio
    text = page(at)
    assert "From the holdings' prices" in text and "Enter today's price" not in text
    assert "Not judged" in text and "the call likelihood is not judged" in text
