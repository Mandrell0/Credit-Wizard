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
    assert "2027-02-04 (estimated)" in text and "Fiscal year ended 2026-12-31" in text
    assert "2027-02-05 (confirmed)" in text                       # Acme's announced date from the sheet
    assert at.get("download_button")


def test_the_report_tab_fills_from_the_sheet(monkeypatch):
    at = open_portfolio(monkeypatch, prices=False)
    at.selectbox(key="pu_holding").set_value(0).run()
    at.button(key="pu_fill").click().run()
    assert not at.exception, at.exception
    assert at.session_state["pu_coupon"] == 7.125 and at.session_state["pu_pitch_price"] == 101
    assert "Price, yield and call likelihood" in page(at)
