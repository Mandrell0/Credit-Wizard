"""The 'Closest competitors' section of the bond function (SEC calls replaced by the saved XPO numbers)."""
import json
from pathlib import Path

import pytest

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
    monkeypatch.setattr(peers, "latest_10k_pages", lambda cik, fetch=True, cache=None: [
        "Item 1. Business 3\nItem 1A. Risk Factors 9",
        "ITEM 1. BUSINESS\nOverview\nThe company is a leading provider of freight transportation services in North "
        "America. It moves goods for about 55,000 customers from 300 terminals.\nItem 1A. Risk Factors"])
    monkeypatch.setattr(peers, "COST_CACHE", tmp_path / "costs")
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
    assert "XPO<span class='tt'>" in t and "PEER<span class='tt'>" in t and "XPO, Inc. (XPO)" not in t   # short
    assert "leading provider of freight transportation services in North America" in t    # headings, with Item 1
    assert not any(str(c.value).startswith("XPO: XPO, Inc.;") for c in at.caption)       # no captions under it
    assert not any("Bond yields, spreads and ratings are not on SEC EDGAR" in str(c.value) for c in at.caption)
    assert row_cells(t, "Operating ratio, whole company")[0] == "90.1%"   # trucking's extra ratio
    for gone in ("EBITDA ($mm)", "Total debt", "Cash (", "Debt / Adj. EBITDA"):  # one line each
        with pytest.raises(AssertionError):
            row_cells(t, gone)
    assert row_cells(t, "Net debt, excl. leases")[0].startswith("2,73")
    assert "Total debt $2,995mm − cash $260mm" in t.replace("&#36;", "$")   # its hover gives both
    for new in ("Interest rate paid", "Return on capital", "Dividends and buybacks % of free cash flow",
                "Capex / D&amp;A", "Days to collect", "Revenue growth a year, last 3"):
        assert new in t, new
    assert "<tr class='indent'><td class='lab'>Adj. EBITDA margin" in t      # sub-lines sit under their line
    assert "<tr class='indent'><td class='lab'>Operating ratio" in t
    assert "Lower is better for a bondholder" in t                          # every line explains itself
    text = all_text(at)
    assert "Closest competitors" in text
    from engine import peers
    assert peers.saved_list(1166003) is None                        # a suggestion left as it is isn't kept
    at.text_input(key="peer_tickers_1166003").set_value("peer").run()
    assert peers.saved_list(1166003) == ["PEER"]                    # a list the user typed is remembered
    at.text_input(key="peer_rating_XPO").set_value("Ba1/BB+").run()
    assert row_cells(find_table(at, "Net debt / Adj. EBITDA"), "Ratings")[0] == "Ba1/BB+"


def test_kpis_are_read_from_the_filings_and_the_rest_by_the_ai(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    at = run_app()
    at.checkbox(key="peer_on").check().run()
    at.checkbox(key="peer_kpi_on").check().run()
    assert not at.exception, at.exception
    t = find_table(at, "Shipments per day")                     # found in the release's own lines, no AI
    assert row_cells(t, "Shipments per day") == ["52,988 (Q3 2026)", "52,988 (Q3 2026)"]
    assert row_cells(t, "Yield ex-fuel")[0] == "$26.7 (Q3 2026)"
    assert "Shipments per day 52,988" in t                      # the quote, on hover
    assert row_cells(t, "Cargo claims ratio") == ["n/d", "n/d"]  # not in the filings
    text = all_text(at) + " ".join(str(m.value) for m in at.markdown)
    assert "Not found automatically: read the rest with your AI" in text
    boxes = [a for a in at.text_area if str(a.key).startswith("kpi_paste_")]
    assert len(boxes) == 2                                      # the company and its competitor, for the rest
    reply = "```json\n" + json.dumps({"file": "XPO_Inc_XPO_KPIs.txt", "company": "XPO", "items": [
        {"kpi": "claims_ratio", "value": 0.3, "unit": "%", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "Cargo claims ratio 0.3%"}]},
    ]}) + "\n```"
    boxes[0].set_value(reply).run()
    next(b for b in at.button if str(b.key).startswith("kpi_check_")).click().run()
    assert not at.exception, at.exception
    t = find_table(at, "Shipments per day")
    assert row_cells(t, "Shipments per day")[0] == "52,988 (Q3 2026)"   # the app's reading stays
    assert row_cells(t, "Cargo claims ratio")[0] == "n/d"
    assert "the quote is not on its page" in " ".join(str(c.value) for c in at.caption)
