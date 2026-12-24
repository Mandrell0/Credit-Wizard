"""The portfolio function on screen: the holdings sheet, Manage the Portfolio, Where Can We Improve, the schedule
and the quarterly report tab. No network: FRED's answers are the saved copy (or none), SEC's filings are made up."""
import datetime as dt

from streamlit.testing.v1 import AppTest

from engine import documents as D
from engine.sec_filings import Filing
from test_app import APP, all_text
from test_portfolio import SHEET

PRICES = ("CUSIP,Date,Price\n00000AAA1,2026-10-20,100.5\n00000AAA1,2026-11-20,99.0\n00000AAA1,2026-12-18,98.0\n"
          "11111BBB2,2026-11-01,95.5\n11111BBB2,2026-12-18,97.0\n")


def open_portfolio(monkeypatch, prices: bool = True):
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.session_state["pf_sheet_given"] = (SHEET.encode(), "holdings.csv")
    if prices:
        at.session_state["pf_prices_given"] = (PRICES.encode(), "prices.csv")
    at.run()
    return at


def page(at) -> str:
    return all_text(at) + "\n".join(str(e.value) for e in list(at.error) + list(at.warning) + list(at.success)
                                    + list(at.info) + list(at.caption) + list(at.metric))


def test_manage_the_portfolio_shows_every_bond_returns_and_the_mix(monkeypatch):
    at = open_portfolio(monkeypatch)
    assert not at.exception, at.exception
    text = page(at)
    for bit in ("00000AAA1", "11111BBB2", "Price change", "Total return", "Best performing", "Worst performing",
                "Portfolio Returns Over Time", "Allocation by industry", "Diversification", "equal-size issuers",
                "Spreads by Rating Tranche", "Industry Performance"):
        assert bit in text, bit
    assert "Gamma Chem" in text and "outside the fund's B to BBB range" in text
    assert at.selectbox(key="pf_benchmark") and at.selectbox(key="pf_tranche") and at.selectbox(key="pf_industry")
    at.selectbox(key="pf_industry").set_value("Retail").run()
    assert not at.exception, at.exception


def test_a_trade_on_paper_and_the_recommendations(monkeypatch):
    at = open_portfolio(monkeypatch)
    at.selectbox(key="pf_sell").set_value(0).run()
    at.number_input(key="pf_sell_amt").set_value(200000.0).run()
    assert not at.exception, at.exception
    assert "After the trade" in page(at)
    assert "Act on it" in page(at) or "Keep an eye on it" in page(at)


def test_the_schedule_reads_sec_and_marks_estimates(monkeypatch):
    from engine import portfolio as pf, sec_facts as sf, sec_filings
    monkeypatch.setattr(sf, "companies", lambda fetch=True: [("ACME", "Acme Freight", 1), ("BETA", "Beta Retail", 2)])
    fs = [Filing("10-Q", "a", "2026-09-30", "2026-10-30", "q.htm"), Filing("8-K", "b", "", "2026-10-29", "r", "2.02"),
          Filing("10-K", "c", "2025-12-31", "2026-02-10", "k.htm"), Filing("8-K", "d", "", "2026-02-05", "r", "2.02")]
    monkeypatch.setattr(sec_filings, "filings", lambda cik, forms=(), since=None, **k: fs)
    monkeypatch.setattr(pf, "company_info", lambda cik, **k: pf.Company(cik, "Large accelerated filer", "1231"))
    at = open_portfolio(monkeypatch, prices=False)
    at.button(key="pf_schedule_go").click().run()
    assert not at.exception, at.exception
    text = page(at)
    assert "2027-02-04 (estimated)" in text and "Fiscal Q4 2026, ends 2026-12-31" in text
    assert "2027-02-05 (confirmed (typed in))" in text            # Acme's announced date from the sheet
    assert at.get("download_button")


def test_the_report_tab_fills_from_the_sheet(monkeypatch):
    at = open_portfolio(monkeypatch, prices=False)
    at.selectbox(key="pu_holding").set_value(0).run()
    at.button(key="pu_fill").click().run()
    assert not at.exception, at.exception
    assert at.session_state["pu_coupon"] == 7.125 and at.session_state["pu_pitch_price"] == 101
    assert "Price, yield and call likelihood" in page(at)


def test_the_rate_scenario_test_and_the_fedwatch_link(monkeypatch):
    at = open_portfolio(monkeypatch)
    assert not at.exception, at.exception
    text = page(at)
    for bit in ("Will the Fed move at its next meeting?", "Price after",
                "Convexity"):
        assert bit in text, bit
    assert any(e.label == "How this is worked out, and its limits" for e in at.expander)
    assert "Change if rates +50 bp" in [m.label for m in at.metric]
    rates = next(e for e in at.expander if e.label.startswith("Rate Scenario Test"))     # a dropdown, closed
    assert rates.proto.expanded is False
    assert at.radio(key="pf_rate_pick").value == "+50 bp"
    at.radio(key="pf_rate_pick").set_value("-100 bp").run()
    assert not at.exception, at.exception
    assert "Change if rates -100 bp" in [m.label for m in at.metric]
    at.radio(key="pf_rate_pick").set_value("Custom").run()
    at.number_input(key="pf_rate_custom").set_value(-75).run()
    at.number_input(key="pf_spread_shock").set_value(150).run()
    assert not at.exception, at.exception
    assert "Change if rates -75 bp and spreads +150 bp" in [m.label for m in at.metric]


def test_every_line_chart_has_a_time_frame(monkeypatch):
    at = open_portfolio(monkeypatch)
    keys = {r.key for r in at.radio}
    for k in ("pf_returns_tf", "pf_by_industry_tf", "pf_bond_view_tf"):
        assert k in keys, k
    assert at.radio(key="pf_returns_tf").options == ["3M", "6M", "1Y", "3Y", "5Y", "Max", "Custom"]
    at.radio(key="pf_returns_tf").set_value("3M").run()
    at.radio(key="pf_bond_view_tf").set_value("5Y").run()
    assert not at.exception, at.exception
    assert "You asked for" not in page(at) and "our first price for these bonds" not in page(at)
    at.radio(key="pf_by_industry_tf").set_value("Custom").run()
    at.date_input(key="pf_by_industry_from").set_value(dt.date(2026, 11, 1)).run()
    assert not at.exception, at.exception
    if "pf_spreads_tf" in {r.key for r in at.radio}:            # only when FRED's saved spreads are there
        at.radio(key="pf_spreads_tf").set_value("5Y").run()
        assert not at.exception, at.exception
        assert "but the data starts later" not in page(at)            # the chart just starts where data starts


def test_a_fund_benchmark_stands_in_for_the_loan_index(monkeypatch):
    from engine import portfolio_perf as perf
    today = dt.date.today()
    closes = {(today - dt.timedelta(days=7 * i)).isoformat(): 20 + i * 0.01 for i in range(0, 200)}
    monkeypatch.setattr(perf, "etf_benchmark", lambda name, *a, **k: (closes, ""))
    at = open_portfolio(monkeypatch)
    name = next(k for k in perf.ETF_BENCHMARKS if "BKLN" in k)
    assert name in at.selectbox(key="pf_benchmark").options
    at.selectbox(key="pf_benchmark").set_value(name).run()
    assert not at.exception, at.exception
    text = page(at)
    assert "A stand-in" in text and "the portfolio is" in text


def test_when_sec_does_not_answer_the_schedule_says_so_once(monkeypatch):
    """No company list from SEC means SEC didn't answer, not that every ticker is wrong: one line, not twenty."""
    from engine import sec_facts
    monkeypatch.setattr(sec_facts, "companies", lambda fetch=True: [])
    at = open_portfolio(monkeypatch, prices=False)
    at.button(key="pf_schedule_go").click().run()
    assert not at.exception, at.exception
    warns = [str(w.value) for w in at.warning]
    assert sum("could not be read just now" in w for w in warns) == 1
    assert not any("check the ticker" in w.lower() for w in warns)
