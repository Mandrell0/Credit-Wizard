"""The example high yield portfolio: the sheet itself (20 public 144A bonds, four per sector, all inside the fund's
B to BBB range) and the checkbox in the portfolio function's left column."""
import collections
import csv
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
        assert p.coupon and p.maturity and p.par == 100000 and p.purchase_price == 100.0
        assert p.price is None                                   # prices come from a price file or FINRA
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
                "Example: real bonds", "TMT", "Healthcare", "20 bonds have no price now"):
        assert bit in text, bit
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
