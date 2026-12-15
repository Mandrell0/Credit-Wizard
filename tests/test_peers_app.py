"""The 'Closest competitors' section of the bond function (SEC calls replaced by the saved XPO numbers)."""
import json
from pathlib import Path

from test_app import find_table, row_cells, run_app, all_text

DATA = Path(__file__).parent / "data"
RELEASE = ("XPO Reports Third Quarter 2026 Results\nNorth American Less-Than-Truckload\nShipments per day\n52,988\n"
           "Pounds per day (thousands)\n68,494\nGross revenue per hundredweight (excluding fuel surcharges)\n$ | 26.70")


def _offline(monkeypatch, tmp_path):
    from engine import deck_premake, peers, sec_facts as sf
    facts = lambda: sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"])   # noqa: E731
    monkeypatch.setattr(sf, "companies", lambda fetch=True: [("XPO", "XPO, Inc.", 1166003),
                                                              ("PEER", "Peer Freight Inc.", 1802156)])
    monkeypatch.setattr(sf, "load", lambda cik, fetch=True, keep=None, **k: (facts(), ""))
    monkeypatch.setattr(deck_premake, "revenues", lambda year, fetch=True: {1802156: 7.0e9})
    monkeypatch.setattr(deck_premake, "sic_of", lambda cik, fetch=True: "4213")
    monkeypatch.setattr(deck_premake, "peer_candidates",
                        lambda cik, rev, rows, revs, most=8, sic="": [("PEER", "Peer Freight Inc.", 1802156)])
    monkeypatch.setattr(peers, "LISTS", tmp_path / "peer_lists.json")
    monkeypatch.setattr(peers, "latest_filings", lambda cik, fetch=True, cache=None: [
        peers.Filing("earnings release filed 2026-10-30", "https://www.sec.gov/x", [RELEASE])])
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path / "readings"))


def test_competitors_are_compared_over_the_last_12_months(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    at = run_app()
    box = at.checkbox(key="peer_on")
    assert not box.value                                            # nothing is fetched until ticked
    box.check().run()
    assert not at.exception, at.exception
    assert at.text_input(key="peer_tickers_1166003").value == "PEER"  # the suggestion, editable
    t = find_table(at, "Net debt / Adj. EBITDA")
    assert row_cells(t, "Period")[:2] == ["LTM to 2026-09-30", "LTM to 2026-09-30"]
    assert row_cells(t, "Net debt / Adj. EBITDA") == ["1.8x", "1.8x", "1st of 2"]
    assert row_cells(t, "FCCR")[0] == "5.2x"
    assert ">XPO</th>" in t and ">PEER</th>" in t and "XPO, Inc. (XPO)" not in t   # short headings fit
    assert any(str(c.value).startswith("XPO: XPO, Inc.;") for c in at.caption)           # full names below
    assert row_cells(t, "Operating ratio, whole company")[0] == "90.1%"   # trucking's extra ratio
    text = all_text(at)
    assert "Closest competitors" in text
    from engine import peers
    assert peers.saved_list(1166003) is None                        # a suggestion left as it is isn't kept
    at.text_input(key="peer_tickers_1166003").set_value("peer").run()
    assert peers.saved_list(1166003) == ["PEER"]                    # a list the user typed is remembered
    at.text_input(key="peer_rating_XPO").set_value("Ba1/BB+").run()
    assert row_cells(find_table(at, "Net debt / Adj. EBITDA"), "Ratings")[0] == "Ba1/BB+"


def test_kpis_read_by_the_ai_are_shown_only_when_checked(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    at = run_app()
    at.checkbox(key="peer_on").check().run()
    at.checkbox(key="peer_kpi_on").check().run()
    assert not at.exception, at.exception
    boxes = [a for a in at.text_area if str(a.key).startswith("kpi_paste_")]
    assert len(boxes) == 2                                          # the company and its competitor
    reply = "```json\n" + json.dumps({"file": "XPO_Inc_XPO_KPIs.txt", "company": "XPO", "items": [
        {"kpi": "shipments_per_day", "value": 52988, "unit": "shipments", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "Shipments per day 52,988"}]},
        {"kpi": "yield", "value": 27.0, "unit": "$ per cwt", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "Gross revenue per hundredweight (excluding fuel surcharges) $ 26.70"}]},
    ]}) + "\n```"
    boxes[0].set_value(reply).run()
    next(b for b in at.button if str(b.key).startswith("kpi_check_")).click().run()
    assert not at.exception, at.exception
    t = find_table(at, "Shipments per day")
    assert row_cells(t, "Shipments per day") == ["52,988 shipments (Q3 2026)", "n/d"]
    assert row_cells(t, "Yield ex-fuel")[0] == "n/d"               # 27.0 is not in its quote
    assert "the value is not in the quote" in " ".join(str(c.value) for c in at.caption)
