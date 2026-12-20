"""Milestone 19 on screen: the One AI file box (part A)."""
import json

from test_app import find_table, row_cells, run_app
from test_peers_app import _offline

from engine import one_file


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
