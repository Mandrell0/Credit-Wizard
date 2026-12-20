"""Milestone 19 on screen: the One AI file box (part A) and Monitor a Position (part B)."""
import json
from pathlib import Path

from test_app import find_table, row_cells, run_app
from test_peers_app import _offline

from engine import one_file

DATA = Path(__file__).parent / "data"


def test_one_pasted_reply_fills_the_competitor_kpi_boxes(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    at = run_app()
    at.checkbox(key="peer_on").check().run()
    at.checkbox(key="peer_kpi_on").check().run()
    at.run()                                         # the sidebar's box lists what the boxes listed on the last run
    assert not at.exception, at.exception
    tasks = [t for t, _ in at.session_state["ai_tasks"].values() if t.kind == "Competitor KPIs"]
    assert len(tasks) == 2                           # the company and its competitor: the KPIs not found
    assert any(e.label.startswith("One AI file for everything left") for e in at.sidebar.expander)
    answer = json.dumps({"file": "x", "company": "XPO", "items": [
        {"kpi": "claims_ratio", "value": 0.3, "unit": "%", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "Cargo claims ratio 0.3%"}]}]})
    reply = f"{one_file.start(tasks[0].key)}\n{answer}\n{one_file.end(tasks[0].key)}"
    at.text_area(key="one_file").set_value(reply).run()
    at.button(key="one_file_fill").click().run()
    assert not at.exception, at.exception
    marks = at.session_state["one_file_marks"]
    assert sum(1 for *_, ok in marks if ok) == 1 and len(marks) == 2          # one filled, one flagged
    assert at.session_state[f"kpi_paste_{tasks[0].key[4:]}"] == answer       # into the company's own box
    t = find_table(at, "Shipments per day")
    assert row_cells(t, "Cargo claims ratio")[0] == "n/d"                     # checked: its quote isn't on the page


def _offline_sec(monkeypatch, tmp_path):
    from engine import positions, sec_facts as sf, sec_filings
    facts = lambda: sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"])   # noqa: E731
    monkeypatch.setattr(sf, "companies", lambda fetch=True: [("XPO", "XPO, Inc.", 1166003)])
    monkeypatch.setattr(sf, "load", lambda cik, fetch=True, keep=None, **k: (facts(), ""))
    monkeypatch.setattr(sec_filings, "filings", lambda cik, forms=(), since=None, **k: [])
    monkeypatch.setattr(positions, "FOLDER", tmp_path / "positions")


def test_a_holding_is_saved_and_checked_with_no_change(monkeypatch, tmp_path):
    from engine import positions
    _offline_sec(monkeypatch, tmp_path)
    at = run_app()
    at.session_state["team_call"] = "Buy"
    at.run()
    at.text_area(key="holding_reasons").set_value("Leverage near 2x\nFCCR well above 1.50x").run()
    at.button(key="holding_save").click().run()
    assert not at.exception, at.exception
    saved = positions.load_all(tmp_path / "positions")
    assert len(saved) == 1 and saved[0].call == "Buy" and saved[0].reasons == ["Leverage near 2x",
                                                                               "FCCR well above 1.50x"]
    assert saved[0].pitch_sec.get("leverage") and saved[0].pitch_model.get("fccr")
    at.radio(key="function").set_value("Monitor a Position").run()
    assert not at.exception, at.exception
    key = saved[0].key
    at.button(key=f"holding_check_{key}").click().run()
    assert not at.exception, at.exception
    got = at.session_state[f"holding_result_{key}"]
    assert got["alerts"] == [] and got["action"] == "keep"
    assert "No alerts." in [s.value for s in at.success]


def test_a_typed_price_gives_the_ytw_and_fills_only_the_empty_boxes(monkeypatch):
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    at = run_app()
    at.number_input(key="px_duration").set_value(3.10).run()            # typed from Bloomberg: stays
    at.number_input(key="px_typed").set_value(101.10).run()
    assert not at.exception, at.exception
    t = find_table(at, "Yield to worst")
    assert "%" in row_cells(t, "Yield to worst")[0]
    at.button(key="px_use").click().run()
    assert not at.exception, at.exception
    assert at.session_state["px_clean"] == 101.1 and at.session_state["px_duration"] == 3.10
    assert at.session_state["px_accrued"] is not None and at.session_state["our_ytw"] is not None
