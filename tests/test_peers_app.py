"""The 'Closest competitors' section of the bond function (SEC calls replaced by the saved XPO numbers)."""
import html
import json
import re
from pathlib import Path

from test_app import find_table, row_cells, run_app, all_text

DATA = Path(__file__).parent / "data"
RELEASE = ("XPO Reports Third Quarter 2026 Results\nNorth American Less-Than-Truckload\nShipments per day\n52,988\n"
           "Pounds per day (thousands)\n68,494\nGross revenue per hundredweight (excluding fuel surcharges)\n$ | 26.70\n"
           "The average shipment was 1,293 pounds.\nWe believe our operating ratio, 80.1% this quarter, leads the industry.")
PROFILES = {1166003: "It provides freight transportation services in North America.",
            1802156: "It runs less-than-truckload freight terminals."}


def _offline(monkeypatch, tmp_path):
    from engine import company_profile, deck_premake, peers, sec_facts as sf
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
    monkeypatch.setattr(company_profile, "describe", lambda cik, fetch=True, **k: PROFILES.get(int(cik), ""))
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path / "readings"))


def _rows(table_html: str) -> list:
    """(row class, row name) for each row of a table, hover text dropped."""
    out = []
    for cls, tr in re.findall(r"<tr class='([^']*)'>(.*?)</tr>", table_html):
        name = re.sub(r"<span class='(tt|fx)'>.*?</span>", "", re.findall(r"<td[^>]*>(.*?)</td>", tr)[0])
        out.append((cls, html.unescape(re.sub(r"<[^>]+>", "", name)).replace("▸", "").strip()))
    return out


def _row_html(table_html: str, label: str) -> str:
    return next(tr for tr in re.findall(r"<tr class='[^']*'>(.*?)</tr>", table_html)
                if html.unescape(re.sub(r"<[^>]+>", "", tr.split("</td>")[0])).strip().startswith(label))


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
    assert ">XPO<span class='tt'>" in t and ">PEER<span class='tt'>" in t   # short headings fit
    assert row_cells(t, "Operating ratio, whole company")[0] == "90.1%"   # trucking's extra ratio
    text = all_text(at)
    assert "Closest competitors" in text
    from engine import peers
    assert peers.saved_list(1166003) is None                        # a suggestion left as it is isn't kept
    at.text_input(key="peer_tickers_1166003").set_value("peer").run()
    assert peers.saved_list(1166003) == ["PEER"]                    # a list the user typed is remembered
    at.text_input(key="peer_rating_XPO").set_value("Ba1/BB+").run()
    assert row_cells(find_table(at, "Net debt / Adj. EBITDA"), "Ratings")[0] == "Ba1/BB+"


def test_kpis_not_found_automatically_are_read_by_the_ai_and_shown_only_when_checked(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    at = run_app()
    at.checkbox(key="peer_on").check().run()
    at.checkbox(key="peer_kpi_on").check().run()
    assert not at.exception, at.exception
    boxes = [a for a in at.text_area if str(a.key).startswith("kpi_paste_")]
    assert len(boxes) == 2                                          # the company and its competitor
    seen = [e for e in at.session_state["one_file_seen"].values() if e["kind"] == "kpi"]
    assert len(seen) == 2 and all(e["kpis"] for e in seen)          # the one AI file asks for them too
    assert "shipments_per_day" not in {k[0] for k in seen[0]["kpis"]}   # but not for what the app found itself
    t = find_table(at, "Shipments per day")
    assert row_cells(t, "Adjusted operating ratio")[0] == "n/d"     # not found automatically, not read yet
    reply = "```json\n" + json.dumps({"file": "XPO_Inc_XPO_KPIs.txt", "company": "XPO", "items": [
        {"kpi": "adj_operating_ratio", "value": 80.1, "unit": "%", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "We believe our operating ratio, 80.1% this quarter, leads the industry."}]},
        {"kpi": "weight_per_shipment", "value": 1300, "unit": "lbs", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "The average shipment was 1,293 pounds."}]},
        {"kpi": "shipments_per_day", "value": 1, "unit": "shipments", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "Shipments per day 52,988"}]},
    ]}) + "\n```"
    boxes[0].set_value(reply).run()
    next(b for b in at.button if str(b.key).startswith("kpi_check_")).click().run()
    assert not at.exception, at.exception
    t = find_table(at, "Shipments per day")
    assert row_cells(t, "Adjusted operating ratio")[:2] == ["80.1% (Q3 2026)", "n/d"]
    assert "read by your AI and checked" in _row_html(t, "Adjusted operating ratio")
    assert row_cells(t, "Weight per shipment")[0] == "n/d"          # 1,300 is not in its quote
    assert row_cells(t, "Shipments per day")[0] == "52,988 (Q3 2026)"   # only the KPIs left go to the AI
    assert "the value is not in the quote" in " ".join(str(c.value) for c in at.caption)


def test_competitor_table_has_one_line_each_indented_sub_lines_and_hovers(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    at = run_app()
    at.checkbox(key="peer_on").check().run()
    assert not at.exception, at.exception
    t = find_table(at, "Net debt / Adj. EBITDA")
    rows = _rows(t)
    names = [n for _, n in rows]
    # one line each: Adj. EBITDA only, net debt instead of debt and cash, net leverage only
    assert sum(n.startswith("Adj. EBITDA ($mm)") for n in names) == 1
    assert not any(n.startswith("EBITDA ($mm)") for n in names)
    assert sum(n.startswith("Net debt, excl. leases") for n in names) == 1
    assert not any(n.startswith(("Total debt", "Cash ($mm)", "Debt / Adj. EBITDA")) for n in names)
    assert sum(n.startswith("Net debt / Adj. EBITDA") for n in names) == 1
    # sub-lines sit indented under their line; the main lines don't
    cls = dict((n, c) for c, n in rows)
    for sub in ("Adj. EBITDA margin", "Free cash flow % of revenue", "Net debt / Adj. EBITDA",
                "Revenue growth, last fiscal year", "Operating ratio, whole company"):
        name = next(n for n in names if n.startswith(sub))
        assert cls[name] == "indent", sub
    for main in ("Revenue ($mm)", "Adj. EBITDA ($mm)", "Free cash flow ($mm)", "Net debt, excl. leases"):
        assert cls[next(n for n in names if n.startswith(main))] == "", main
    assert names.index(next(n for n in names if n.startswith("Adj. EBITDA margin"))) == \
        names.index("Adj. EBITDA ($mm)") + 1
    # the new KPIs, and the industry's cost lines (n/m here: the saved facts have no cost tags)
    for line in ("Return on capital", "Interest rate paid", "Days to collect receivables", "Capex / D&A"):
        assert any(n.startswith(line) for n in names), line
    assert row_cells(t, "Salaries, wages and benefits")[:2] == ["n/m", "n/m"]
    assert cls[next(n for n in names if n.startswith("Salaries, wages and benefits"))] == "indent"
    # a hover on each line's ▸ (what it is and which way is better), and on a number (what it is made of)
    assert "Higher is better for a bondholder" in _row_html(t, "Adj. EBITDA margin")
    nd = _row_html(t, "Net debt, excl. leases")
    assert "<span class='arw'>▸</span>" in nd and "less cash" in nd
    # each company heading: its full name and what it does, from its 10-K
    assert "XPO, Inc. (XPO). It provides freight transportation services in North America." in t
    assert "(PEER). It runs less-than-truckload freight terminals." in t   # (its numbers are the saved XPO ones)
    # the text under the table is gone: no names list, no notes
    captions = " ".join(str(c.value) for c in at.caption)
    assert "XPO: XPO, Inc." not in captions
    from engine import peers
    for n in peers.NOTES:
        assert n[:60] not in captions


def test_operating_kpis_are_read_automatically_with_their_quote(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    at = run_app()
    at.checkbox(key="peer_on").check().run()
    at.checkbox(key="peer_kpi_on").check().run()
    assert not at.exception, at.exception
    t = find_table(at, "Shipments per day")
    assert row_cells(t, "Shipments per day") == ["52,988 (Q3 2026)", "52,988 (Q3 2026)"]
    assert row_cells(t, "Tonnage (or pounds) per day")[0] == "68,494 (Q3 2026)"
    assert row_cells(t, "Yield ex-fuel")[0] == "$26.7 (Q3 2026)"
    row = _row_html(t, "Shipments per day")
    assert "Shipments per day | 52,988" in row and "found automatically" in row   # the quote, on hover
    text = all_text(at)
    assert "Not found automatically: read the rest with your AI" in text
    downloads = [d for d in at.get("download_button") if str(d.key).startswith("kpi_dl_")]
    assert len(downloads) == 2


def test_when_sec_does_not_answer_the_competitors_say_so(monkeypatch):
    """No company list from SEC means SEC didn't answer: the company isn't 'not found'."""
    from engine import sec_facts
    from test_app import all_text, run_app
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [])
    at = run_app()
    assert not at.exception, at.exception
    text = all_text(at)
    assert "SEC did not answer" in text and "was not found on SEC EDGAR" not in text


def test_when_sec_does_not_answer_a_company_lookup_says_so(monkeypatch):
    """The SEC pull box in the left column: no list from SEC is not 'no SEC filer by that name'."""
    from engine import sec_facts
    from test_app import run_app
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [])
    at = run_app()
    at.sidebar.text_input(key="bd_sec_q").set_value("XPO").run()
    assert not at.exception, at.exception
    side = " ".join(str(c.value) for c in at.sidebar.caption)
    assert "could not be reached just now" in side and "No SEC filer by that ticker" not in side
