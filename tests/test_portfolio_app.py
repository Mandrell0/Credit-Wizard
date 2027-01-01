"""The portfolio function on screen: the holdings sheet, Manage the Portfolio, Where Can We Improve, the schedule
and the quarterly report tab. No network: FRED's answers are the saved copy (or none), SEC's filings are made up."""
import datetime as dt

from streamlit.testing.v1 import AppTest

from engine import documents as D
from engine.sec_filings import Filing
from test_app import APP, all_text
from test_portfolio import SHEET

PRICED = "".join(line + "," + more + "\n" for line, more in zip(SHEET.splitlines(), (
    "2026-10-20,2026-11-01,2026-11-20,Price 12/18/2026", ",,,", "100.5,,99.0,98.0", ",95.5,,97.0", ",,,")))


def open_portfolio(monkeypatch, prices: bool = True):
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.session_state["pf_sheet_given"] = ((PRICED if prices else SHEET).encode(), "holdings.csv")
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
                "Portfolio Returns Over Time", "Allocation by industry", "Diversification", "equal-size issuers"):
        assert bit in text, bit
    folded = {e.label: e.proto.expanded for e in at.expander}                   # in dropdowns, closed until opened
    assert folded["Spreads by Rating Tranche"] is False and folded["Industry Performance"] is False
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
    assert "The release is a summary; the 10-Q (each quarter) or 10-K (each year)" in text     # hover on the header
    assert "How the date was found" not in text and "52 weeks after" not in text


def test_a_late_filing_is_warned_about_above_the_schedule(monkeypatch):
    from engine import portfolio as pf, sec_facts as sf, sec_filings
    monkeypatch.setattr(sf, "companies", lambda fetch=True: [("ACME", "Acme Freight", 1)])
    monkeypatch.setattr(sec_filings, "filings", lambda cik, forms=(), since=None, **k: [
        Filing("10-Q", "a", "2026-03-31", "2026-04-30", "q.htm"), Filing("10-K", "c", "2025-12-31", "2026-02-10", "k.htm")])
    monkeypatch.setattr(pf, "company_info", lambda cik, **k: pf.Company(cik, "Large accelerated filer", "1231"))
    at = open_portfolio(monkeypatch, prices=False)
    at.button(key="pf_schedule_go").click().run()
    assert not at.exception, at.exception
    assert any("Acme Freight" in str(w.value) and "Past SEC's 10-Q deadline" in str(w.value) for w in at.warning)
    assert at.get("download_button")


def test_the_report_tab_fills_from_the_sheet(monkeypatch):
    at = open_portfolio(monkeypatch, prices=False)
    at.selectbox(key="pu_holding").set_value(0).run()
    at.button(key="pu_fill").click().run()
    assert not at.exception, at.exception
    assert at.session_state["pu_coupon"] == 7.125 and at.session_state["pu_pitch_price"] == 101
    assert at.session_state["pu_year"] == 2031 and "%" not in at.session_state["pu_security"]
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
    assert at.radio(key="pf_returns_tf").options == ["3M", "6M", "YTD", "1Y", "3Y", "5Y", "Max", "Custom"]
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
    assert "A stand-in" in text and "The portfolio is" in text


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


def test_the_portfolio_is_compared_with_an_index_and_treasury_bills(monkeypatch):
    """Growth over each period and every bond, beside the benchmark, the bond's own rating's index and Treasury bills."""
    import streamlit as st
    from engine import fred, portfolio_perf as perf
    today = dt.date.today()
    days = [today - dt.timedelta(days=i) for i in range(1200)][::-1]
    def load(sids, *a, **k):
        return {s: fred.Series(s, s, obs={d.isoformat(): 4.0 if s == perf.RISK_FREE else 100 + i / 100
                                          for i, d in enumerate(days)}) for s in sids}
    monkeypatch.setattr(fred, "load", load)
    st.cache_data.clear()
    at = open_portfolio(monkeypatch)
    text = page(at)
    st.cache_data.clear()
    assert at.selectbox(key="pf_benchmark").value == "US High Yield (ICE BofA)"
    for bit in ("vs. benchmark", "vs. bills", "vs. index", "beat the index of their own rating",
                "3-Month Treasury Bills by"):
        assert bit in text, bit
    assert "Each Bond Against Its Rating" in [e.label for e in at.expander]


def test_the_function_starts_with_the_holdings_sheet_and_has_six_tabs():
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.run()
    assert not at.exception, at.exception
    assert [t.label for t in at.tabs] == ["Read your documents first (1)", "Manage the Portfolio", "Portfolio Allocation",
                                          "Where Can We Improve", "Schedule of Quarterly Releases", "Quarterly Review", "New 8-Ks"]
    schedule = at.tabs[4]
    assert any("Email Alerts" in str(m.value) for m in schedule.markdown)     # under the release dates
    assert "pitches" not in page(at).lower()                        # Score Past Pitches is gone
