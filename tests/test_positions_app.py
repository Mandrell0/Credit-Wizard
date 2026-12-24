"""The "Monitor a Position" function and the first tab's "Save as a holding" box (Milestone 19 part B).
No network: SEC's numbers come from the saved XPO test file and the filings list is written here."""
import json
from pathlib import Path

import streamlit as st
from streamlit.testing.v1 import AppTest

from engine import positions as P
from engine import sec_facts as sf
from test_app import APP, all_text, run_app
from test_positions import holding, no_network, write_submissions

DATA = Path(__file__).parent / "data"
POSITION = "Monitor a Position"


def open_positions():
    at = AppTest.from_file(APP, default_timeout=90)
    at.session_state["function"] = POSITION
    at.run()
    return at


def upload(at, raw: bytes, name: str = "credit_holdings.json"):
    at.file_uploader(key="holdings_upload").set_value((name, raw, "application/json")).run()
    return at


def text(at) -> str:
    return all_text(at) + "\n".join(str(e.value) for e in list(at.error) + list(at.warning) + list(at.success)
                                    + list(at.info) + list(at.caption))


def test_the_third_function_shows_and_starts_empty():
    at = open_positions()
    assert not at.exception, at.exception
    assert POSITION in at.radio(key="function").options
    assert any("No holdings yet" in str(i.value) for i in at.info)
    assert [t.label for t in at.tabs] == ["Read your documents first (1)", "Manage the Portfolio", "Where Can We Improve",       # the portfolio
                                          "Schedule of Quarterly Releases",                        # tabs, none of
                                          "Quarterly Review: Check Holdings and Build the Report",
                                          "New 8-Ks", "Score Past Pitches"]  # the bond's


def test_uploading_a_holdings_file_lists_it():
    at = upload(open_positions(), P.to_bytes([holding(), holding(company="Beta Corp", ticker="BETA",
                                                                 cusip="11111CD34")]))
    assert not at.exception, at.exception
    page = text(at)
    assert "Acme Freight Inc.: 7.125% Senior Notes due 2031" in page and "Beta Corp" in page
    assert "2 holdings" in page
    assert at.button(key="hold_check_0") and at.button(key="hold_check_all")
    assert P.from_bytes(at.session_state["holdings"][0].to_json()) == [holding()]

    bad = upload(open_positions(), b"not json", "notes.json")
    assert any("not a holdings file" in str(e.value) for e in bad.error)


def test_a_check_shows_alerts_new_filings_and_the_thesis(monkeypatch, tmp_path):
    raw = json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"]
    monkeypatch.setattr(P, "load_facts", lambda cik, fetch=True, **k: (sf.Facts(raw), ""))
    write_submissions(tmp_path, 1234567)
    real = P.new_filings
    monkeypatch.setattr(P, "new_filings", lambda cik, since, **k: real(cik, since, cache=tmp_path,
                                                                        download=no_network))
    h = holding(pitch=P.Snapshot(**{**holding().pitch.__dict__, "leverage": 1.0}))   # SEC now shows ~1.8x
    at = upload(open_positions(), P.to_bytes(h))
    at.number_input(key=f"hold_px_{h.file_name}").set_value(94.0)
    at.button(key="hold_check_0").click().run()
    assert not at.exception, at.exception
    alerts = " ".join(str(e.value) for e in at.error)
    assert "Leverage rose" in alerts                              # 1.0x at the pitch, 1.8x in the 10-Q
    assert "item 2.03" in alerts                                  # the 8-K with new debt
    assert "Price down 7.5 points" in alerts
    page = text(at)
    assert "Suggested action: Consider selling." in page and "the team decides" in page
    assert "Item 2.03" in page and "acme-8k.htm" in page          # flagged, with its link
    assert "Leverage (net debt / EBITDA) rose from 1.0x to 1.8x: worse for us" in page
    assert "broken" in page                                       # the leverage reason
    assert at.session_state["holdings"][0].last_checked == __import__("datetime").date.today().isoformat()
    assert at.download_button(key="holdings_download").label == "Download updated holdings"


def test_a_price_file_gives_the_latest_price(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "load_facts", lambda cik, fetch=True, **k: (None, "SEC is not reachable."))
    write_submissions(tmp_path, 1234567)
    monkeypatch.setattr(P, "new_filings", lambda cik, since, **k: [])
    at = upload(open_positions(), P.to_bytes(holding()))
    csv = b"CUSIP,Date,Price\n00000AB12,2026-12-01,99.0\n00000AB12,2026-12-18,95.5\nOTHER0000,2026-12-18,50\n"
    at.file_uploader(key="holdings_prices").set_value(("prices.csv", csv, "text/csv")).run()
    at.button(key="hold_check_all").click().run()
    assert not at.exception, at.exception
    page = text(at)
    assert "Price 95.50 on 2026-12-18, from the price file" in page
    assert "SEC is not reachable." in page
    assert "Price down 6.0 points" in " ".join(str(e.value) for e in at.error)


def test_the_first_tab_saves_a_holding_that_loads_back(monkeypatch):
    raw = json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"]
    monkeypatch.setattr(sf, "companies", lambda fetch=True, **k: [("XPO", "XPO, Inc.", 1166003)])
    monkeypatch.setattr(sf, "load", lambda cik, fetch=True, keep=None, **k: (sf.Facts(raw), ""))
    st.cache_data.clear()                                         # the SEC look-ups are cached between runs
    at = run_app()
    assert not at.exception, at.exception
    home = at.tabs[0]
    assert [b.label for b in home.get("download_button")] == ["Save as a holding (download)"]
    at.text_input(key="hold_new_cusip").set_value("98379kab8")
    at.text_input(key="hold_new_reason_0").set_value("Leverage is low for the rating")
    at.selectbox(key="hold_new_fig_0").set_value("leverage")
    at.number_input(key="hold_new_price").set_value(101.25).run()
    assert not at.exception, at.exception
    [h] = P.from_bytes(at.session_state["hold_new_bytes"])
    assert h.company and h.ticker == "XPO" and h.cik == "1166003" and h.cusip == "98379KAB8"
    assert "Notes" in h.bond and h.purchase_price == 101.25
    assert [(r.text, r.figure) for r in h.reasons] == [("Leverage is low for the rating", "leverage")]
    p = h.pitch
    assert p.headroom_pct is not None and 0 < p.headroom_pct < 100      # the lowest covenant cushion, in %
    assert p.debt_room and p.recovery_pct is not None
    assert p.leverage is not None and abs(p.leverage - 1.76) < 0.01    # SEC basis, as the check reads it
    assert p.period_end == "2026-09-30"
    assert h.file_name == "XPO_98379KAB8.json"
