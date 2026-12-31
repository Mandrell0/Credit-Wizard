"""Every segment as volume x price: read, worked out, from the web or estimated from a government price index; and the costs on
that volume."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from engine import build_excel as X
from engine import cost_build as C
from engine import documents as D
from engine import price_index as P
from engine import segment_build as B
from engine import segments as S
from engine import web_drivers as W
from test_build_excel import _mismatches

APP = str(Path(__file__).resolve().parent.parent / "app.py")
YEARS = (2025, 2024, 2023, 2022)


def ln(seg, item, kind, vals, unit="$ thousands", **k):
    vals = dict(zip(YEARS, vals)) if isinstance(vals, tuple) else vals
    return S.Line(seg, item, kind, unit, vals, {y: ("10-K", 1, "quote") for y in vals}, **k)


def buses(*more, parts=True):
    """Blue Bird's own numbers, before it bought Micro Bird."""
    lines = [ln("Bus", "Net sales", "revenue", (1377125, 1242885, 1034625, 723505)),
             ln("Bus", "Cost of goods sold", "cost", (1125377, 1039094, 943622, 718440)),
             ln("Corporate", "Selling, general and administrative expenses", "cost", (136347, 116825, 87193, 77246))]
    if parts:
        lines += [ln("Parts", "Net sales", "revenue", (102974, 104269, 98168, 77132)),
                  ln("Parts", "Cost of goods sold", "cost", (51209, 51904, 50000, 40000))]
    return S.History("Blue Bird", "thousands of US dollars", sorted(YEARS), ["Bus", "Parts"] if parts else ["Bus"], lines + list(more))


SOLD = ln("Bus", "Buses sold", "measure", (9409, 9000, 8514, 6822), "buses")


def built(h, industry="Autos"):
    a = B.build(P.attach(h, industry))
    return a, C.build(h, a)


def row(s, name):
    return next(r for r in s.rows if r.name == name)


def test_units_in_the_text_give_the_price():
    a, _ = built(buses(SOLD, ln("Bus", "Price", "change", {2025: 6.0}, "%")))
    bus = a.segments[0]
    assert bus.method == "volume x price" and "matches the 10-K's own 6%" in bus.how
    units, price = row(bus, "Buses sold"), row(bus, "Average price")
    assert (units.basis, price.basis) == (B.REPORTED, B.WORKED_OUT)
    assert price.values[2025] == pytest.approx(1377125000 / 9409)
    for y in a.years:
        assert units.values[y] * price.values[y] / 1000 == pytest.approx(bus.revenue[y])


@pytest.mark.parametrize("bad", [ln("Bus", "Employees", "measure", (2000, 1900, 1800, 1700), "people"),
                                 ln("Bus", "Electric buses sold", "measure", (900, 700, 500, 100), "buses"),
                                 ln("Bus", "Backlog", "measure", (4000, 4500, 5000, 5200), "units")])
def test_a_count_that_is_not_the_volume_is_not_used(bad):
    a, _ = built(buses(bad))
    assert row(a.segments[0], "Price index").basis == B.ESTIMATED


def test_a_volume_or_price_change_in_percent_is_enough():
    a, _ = built(buses(ln("Bus", "Volume", "change", {2025: 4.5, 2024: 5.7}, "%")))
    v, p = row(a.segments[0], "Volume index"), row(a.segments[0], "Price index")
    assert v.values[2025] / v.values[2024] == pytest.approx(1.045) and v.values[2025] == 100
    assert p.values[2025] / p.values[2024] == pytest.approx(1377125 / 1242885 / 1.045)


def test_no_segment_is_left_on_one_growth_rate():
    a, _ = built(buses())
    assert all(s.method == "volume x price" for s in a.segments)
    parts = a.segments[1]
    assert {r.basis for r in parts.rows if r.basis} == {B.ESTIMATED} and "motor vehicle parts" in parts.how
    assert parts.revenue[2025] == 102974


def test_a_bought_business_has_its_own_lines_and_a_full_first_year():
    h = buses(ln("Bus", "Buses sold", "measure", {2025: 9000, 2024: 9000}, "buses", of="without Mini"),
              ln("Bus", "Buses sold", "measure", (9900, 9000, 8514, 6822), "buses"),
              ln("Bus", "Mini", "acquired", {2025: 77.125}, "$ millions", months=6))
    a, c = built(h)
    bus = a.segments[0]
    mini = row(bus, "Mini: buses sold")
    assert mini.values[2025] == 900 and row(bus, "Mini revenue").values[2025] == pytest.approx(77125)
    grow = row(bus, "Buses sold")
    assert mini.values[2026] / 900 == pytest.approx(2 * grow.values[2026] / grow.values[2025])
    assert bus.revenue[2025] == pytest.approx(1377125)
    down = B.downside(a)
    m, g = row(down.segments[0], "Mini: buses sold").values, row(down.segments[0], "Buses sold").values
    assert m[2028] / m[2027] == pytest.approx(g[2028] / g[2027])
    assert not _mismatches(a, c, X.workbook(a, c, "Blue Bird"))[0]


def test_costs_follow_the_volume_and_the_margin_holds():
    a, c = built(buses(SOLD))
    bus, corp = c.segments[0], c.segments[-1]
    share = [bus.costs["Cost of goods sold"][y] / bus.revenue[y] for y in (2025, 2026, 2030)]
    assert share == pytest.approx([share[0]] * 3)
    index, sga = row(corp, "Volume index").values, corp.costs["Selling, general and administrative expenses"]
    assert sga[2026] / sga[2025] == pytest.approx(1.03 * (1 + 0.5 * (index[2026] / index[2025] - 1)))
    down = B.downside(a)
    for aa, cc in ((a, c), (down, C.downside(c, down))):
        bad, n = _mismatches(aa, cc, X.workbook(aa, cc, "Blue Bird"))
        assert n > 100 and not bad, bad[:4]


def test_a_cost_without_the_last_year_is_not_put_on_the_volume():
    h = buses(SOLD, ln("Bus", "Freight", "cost", {2023: 5000}))
    a, c = built(h)
    assert not any(i.key.endswith("Freight|unit") for i in c.segments[0].inputs)
    assert not _mismatches(a, c, X.workbook(a, c, "Blue Bird"))[0]


def test_every_index_is_saved_for_every_industry():
    saved = P._saved()
    assert set(saved) == set(P.SERIES) and set(P.INDUSTRY.values()) <= set(P.SERIES)
    assert all({"2021", "2022", "2023", "2024", "2025"} <= set(v) for v in saved.values())


def web(quote="Blue Bird sold 9,409 buses in fiscal 2025", url="https://example.com/a"):
    return {"items": [{"segment": "Bus", "of": "", "item": "Buses sold", "kind": "measure", "unit": "buses",
                       "values": {"2025": 9409, "2024": 9000},
                       "sources": [{"year": 2025, "title": "Investor day", "url": url, "quote": quote},
                                   {"year": 2024, "title": "Investor day", "url": url, "quote": "9,000 buses in 2024"}]}]}


def test_only_large_lines_on_the_index_are_searched_for():
    h = buses()
    a, _ = built(h)
    assert [g[:2] for g in W.gaps(h, a)] == [("Bus", "")]              # parts are under 10%
    assert 'segment "Bus"' in W.search_file(h, W.gaps(h, a))


def test_web_numbers_need_a_link_and_their_quote():
    h = buses()
    got, left = W.lines(web(), h)
    assert got[0].values == {2025: 9409, 2024: 9000} and not left
    h.lines += got
    a, _ = built(h)
    assert row(a.segments[0], "Buses sold").basis == B.FROM_WEB and not W.gaps(h, a)
    assert "https://example.com/a" in row(a.segments[0], "Buses sold").source
    for bad in (web(quote="thousands of buses"), web(url="javascript:alert(1)"), web(url="")):
        got, left = W.lines(bad, buses())
        assert left and 2025 not in (got[0].values if got else {})
    assert W.parse('{"items": [], "not_found": ["Bus"]}')["items"] == []


def test_the_text_pages_are_sent_and_an_old_reading_is_offered_again():
    pages = ["Cover " * 20, "In fiscal 2025, 9,409 units were booked compared to 9,000 units booked for fiscal 2024. " * 2]
    d = D.Document("10-K", "f" * 20, "10k", "2025-10-01", [D.Page(n, t, t) for n, t in enumerate(pages, 1)], "test")
    assert 2 in S.relevant_pages(d)
    old = {"rules": 2, "answer": {"items": [{"kind": "revenue"}]}}
    assert S.thin(old, d) and not S.thin({**old, "rules": S.RULES}, d)
    assert not S.thin({"rules": 2, "answer": {"items": [{"kind": "measure"}]}}, d)
    assert "PRICE_MENU" not in S.reading_file(d) and "WPU1413" in S.reading_file(d)


def test_the_web_step_on_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    text = ("Blue Bird segments 2025 2024 2023\nBus net sales 1,377,125 1,242,885 1,034,625\nBus cost of goods sold 1,125,377 1,039,094 943,622\n"
            "Total net sales 1,377,125 1,242,885 1,034,625")
    d = D.Document("Blue Bird 10-K", "b" * 20, "10k", "2025-10-01", [D.Page(1, text, text)], "test")

    def item(seg, name, kind, row_, *v):
        return {"segment": seg, "item": name, "kind": kind, "unit": "$ thousands", "values": dict(zip(("2025", "2024", "2023"), v)),
                "sources": [{"page": 1, "quote": row_}]}
    S.save_reading(tmp_path, d.fingerprint, {"company": "Blue Bird", "units": "$ thousands", "years": [2025, 2024, 2023], "segments": ["Bus"], "items": [
        item("Bus", "Net sales", "revenue", "Bus net sales 1,377,125 1,242,885 1,034,625", 1377125, 1242885, 1034625),
        item("Total", "Net sales", "revenue", "Total net sales 1,377,125 1,242,885 1,034,625", 1377125, 1242885, 1034625),
        item("Bus", "Cost of goods sold", "cost", "Bus cost of goods sold 1,125,377 1,039,094 943,622", 1125377, 1039094, 943622)]})
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Build and Improve the Model"
    at.session_state["sec_core"] = {"cik": 1, "ticker": "BLBD", "name": "Blue Bird", "since": "2021-12-24", "tenks": [d], "guides": [],
                                    "eightks": [], "eight_list": []}
    at.run()
    assert not at.exception, at.exception
    tables = lambda: " ".join(str(m.value) for m in at.markdown if "ct build" in str(m.value))
    assert "Estimated" in tables() and any("Research this build: Bus" in e.label for e in at.expander)
    next(t for t in at.text_area if t.key.startswith("web_paste_")).set_value(json.dumps(web())).run()
    next(b for b in at.button if b.key.startswith("web_check_")).click().run()
    assert not at.exception, at.exception
    assert "From the web" in tables() and "Buses sold" in tables()
    assert any("not the web pages" in str(c.value) for c in at.caption)
    next(b for b in at.button if b.key.startswith("web_again_")).click().run()
    assert not at.exception and "Estimated" in tables()
