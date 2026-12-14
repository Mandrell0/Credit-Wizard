"""Pre-making the whole deck: the SEC statements, peers and industry charts put where the format had those slides."""
import dataclasses
import io
import json
from pathlib import Path

from pptx import Presentation

from engine import deck_full as D, deck_premake as P, fred, model_build as mb, sec_facts as sf, slides as old

DATA = Path(__file__).parent / "data"


def xpo():
    return mb.gather(sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"]), "XPO")


def cells(sec, label):
    row = next(r for r in sec.tables[0]["rows"] if r["label"] == label)
    return [c["text"] for c in row["cells"]]


def test_statements_from_the_10k():
    b = xpo()
    inc, bal, snap = P.statement_sections(b)
    assert inc.title == "Income Statement" and inc.tables[0]["columns"] == ["2021", "2022", "2023", "2024", "2025",
                                                                           "LTM Sep-26"]
    assert cells(inc, "Revenue")[4] == "8,157" and cells(inc, "Net income")[4] == "316"      # FY2025, as the 10-K
    assert cells(inc, "EBITDA")[4] == "1,177" and cells(inc, "EBITDA margin")[4] == "14.4%"
    assert cells(bal, "Total debt")[4] == "3,253" and cells(bal, "Cash")[4] == "310"
    assert cells(snap, "Total debt / EBITDA")[4] == "2.8x"
    assert any("SEC EDGAR" in c for c in inc.commentary)


def test_peers_closest_industry_then_size(tmp_path, monkeypatch):
    tickers = [("AAA", "Same Code Small", 1), ("BBB", "Same Code Big", 2), ("CCC", "Near Code", 3),
               ("DDD", "Other Industry", 4), ("XPO", "XPO, Inc.", 1166003), ("EEE", "Too Small", 5)]
    revs = {1: 1.0e9, 2: 9.0e9, 3: 8.0e9, 4: 8.0e9, 1166003: 8.0e9, 5: 0.5e9}
    sics = {"0000000001": {"sic": "4700"}, "0000000002": {"sic": "4700"}, "0000000003": {"sic": "4731"},
            "0000000004": {"sic": "2834"}, "0001166003": {"sic": "4700"}, "0000000005": {"sic": "4700"}}
    f = tmp_path / "cik_sic.json"
    f.write_text(json.dumps(sics))
    monkeypatch.setattr(P, "CIK_SIC", f)
    got = [t[0] for t in P.peer_candidates(1166003, 8.0e9, tickers, revs)]
    assert got == ["BBB", "AAA", "CCC"]           # same code (closest size first; 8x smaller still fits), then 47xx
    b = xpo()
    peer = dataclasses.replace(b, company="Peer Co", ticker="PEER")
    sec = P.peer_section(b, [peer])
    assert [r["label"] for r in sec.tables[0]["rows"]] == ["XPO, Inc. (XPO)", "Peer Co (PEER)"]
    assert cells(sec, "Peer Co (PEER)")[3] == "2.8x" and "change the tickers" in sec.commentary[-1]
    assert P.frame_year("2026-01-31") == 2025 and P.frame_year("2025-12-31") == 2025


def test_industry_chart_from_fred():
    obs = {f"{y}-{m:02d}-01": 100.0 + (y - 2014) * 2 for y in range(2014, 2026) for m in range(1, 13)}
    s = fred.Series("TRUCKD11", "Truck tonnage", "", "Monthly", obs)
    charts = P.industry_charts("Transportation", {"TRUCKD11": s})
    what, chart, label = charts[0]
    assert label["title"] == "Truck tonnage (freight hauled by trucks), 2016-2025" and "TRUCKD11" in label["source"]
    assert "TRUCKD11" in what and chart["categories"][-1] == "2025" and len(chart["categories"]) == 10
    assert list(chart["series"].values())[0][-1] == round(2 / 120 * 100, 1)
    assert P.industry_charts("Not an industry", {}) == []
    texts, done = P.chart_texts("1", charts)
    assert list(texts) == ["industry_cycle.11.chart", "industry_cycle.10"] and done[0][0] == "industry_cycle"
    assert texts["industry_cycle.10"].startswith("Truck tonnage (freight hauled by trucks), 2016-2025: change in the yearly average")
    texts2, _ = P.chart_texts("2", charts)
    assert texts2["market.10"] == "Truck tonnage (freight hauled by trucks), 2016-2025" and texts2["market.13"].startswith("Source: FRED")


def test_premade_slides_take_the_formats_places():
    b = xpo()
    secs = P.statement_sections(b) + [P.peer_section(b, [dataclasses.replace(b, company="Peer Co", ticker="P")])]
    reqs = [old.SlideRequest(s, old.FULL, True) for s in secs]
    obs = {f"{y}-{m:02d}-01": 100.0 + y for y in range(2014, 2026) for m in range(1, 13)}
    texts, _ = P.chart_texts("1", P.industry_charts("Transportation", {"TRUCKD11": fred.Series(
        "TRUCKD11", "", "", "Monthly", obs)}))
    built = D.build("1", reqs, {}, "XPO, Inc.", "7.125% Senior Notes due 2031", "December 2026", {}, texts=texts)
    t = built.titles
    assert "Peer Comparison" in t and "Appendix A | Balance Sheet" in t and "Appendix B | Income Statement" in t
    assert any(x.endswith("Financial Snapshot: Leverage, Coverage and Cash Flow") for x in t)
    assert t.count("Peer Comparison") == 1                          # replaced, not added
    prs = Presentation(io.BytesIO(built.data))
    words = " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    assert "Paste the model's balance sheet" not in words
    chart_todo = [w for s_, w in built.verify if s_ == "Industry Cycle" and "chart to fill" in w.lower()]
    assert len(chart_todo) == 1                                     # one of its two charts filled from FRED
    built2 = D.build("2", reqs, {}, "XPO, Inc.", "", "December 2026", {})
    assert "Appendix: Income Statement" in built2.titles and any(x.startswith("Financial Snapshot") for x in
                                                                   built2.titles)


def test_a_chart_given_fewer_series_keeps_no_empty_parts():
    """Format 1's tonnage chart is bars plus a line on its own axis: given one series, the line and its axes go
    (PowerPoint will not open a chart with a type or axes left empty)."""
    obs = {f"{y}-{m:02d}-01": 100.0 + y for y in range(2014, 2026) for m in range(1, 13)}
    texts, _ = P.chart_texts("1", P.industry_charts("Transportation", {"TRUCKD11": fred.Series(
        "TRUCKD11", "", "", "Monthly", obs)}))
    built = D.build("1", [], {}, "XPO, Inc.", "", "December 2026", {}, texts=texts)
    prs = Presentation(io.BytesIO(built.data))
    ns = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
    checked = 0
    for s in prs.slides:
        for sh in s.shapes:
            if getattr(sh, "has_chart", False) and sh.has_chart:
                plot = sh.chart._chartSpace.find(f"{ns}chart/{ns}plotArea")
                groups = [el for el in plot if el.tag.endswith("Chart")]
                used = {a.get("val") for g in groups for a in g.findall(f"{ns}axId")}
                axes = {el.find(f"{ns}axId").get("val") for el in plot if el.tag.endswith(("valAx", "catAx"))}
                assert all(g.find(f"{ns}ser") is not None for g in groups) and axes == used
                checked += 1
    assert checked >= 2
