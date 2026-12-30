"""The search for more accurate volumes and prices: what an AI really sends back is used, or the app says why not."""
import pytest

from engine import price_index as P, segment_build as B, segments as S, web_drivers as W, whole_company as C

YEARS = (2023, 2024, 2025)


def history(pieces=True):
    rows = [("Cloud", 100, 110, 125), ("Support", 200, 195, 190)]
    out = [S.Line(n, "Revenue", "revenue", "$ millions", dict(zip(YEARS, (300, 305, 315)))) for n in (C.NAME, S.TOTAL)]
    out += [S.Line(C.NAME, f"Revenue: {n}", "revenue_part", "$ millions", dict(zip(YEARS, v))) for n, *v in rows] if pieces else []
    h = S.History("Acme Software Inc", "$ millions", list(YEARS), [C.NAME], out, whole=True)
    h.price_index = {("", ""): P.Index("CPIAUCSL", "consumer prices", {2023: 100, 2024: 103, 2025: 106})}
    return h


def found(values, quote, item="Units sold", unit="units", kind="measure", of="", segment="Acme Software", **more):
    return {"items": [{"segment": segment, "of": of, "item": item, "kind": kind, "unit": unit, "values": values, **more,
                       "sources": [{"year": int(y), "title": "Results", "url": "https://example.com/a", "quote": quote} for y in values]}]}


def use(answer, h):
    got, left = W.lines(answer, h)
    h.lines += got
    a = B.build(h)
    return W.used(a), left, a


def test_a_company_built_as_a_whole_is_searched_for_and_its_name_is_understood():
    h = history(False)
    assert len(W.gaps(h, B.build(h))) == 1
    in_use, left, a = use(found({"2025": 1100, "2024": 1050}, "1,100 units and 1,050 units"), h)
    assert in_use and not left and not W.gaps(h, a)


@pytest.mark.parametrize("pieces, lines", [(False, [""]), (True, ["Cloud", "Support"])])
def test_revenue_grown_at_one_rate_is_searched_for_too(pieces, lines):
    """No volume, no price and no price index: the line has only its growth (this stopped the page with KeyError 'rev')."""
    h = history(pieces)
    h.price_index = {}
    for x in h.lines:
        x.item = "Net sales" if x.kind == "revenue" else x.item
    a = B.build(h)
    assert {pc["type"] for s in a.segments for pc in s.plan["pieces"]} == {"growth"}
    got = W.gaps(h, a)
    assert [p for _, p, _, _ in got] == lines and all(share > 0.1 for _, _, share, _ in got)
    assert "2025: " in W.search_file(h, got)
    in_use, left, _ = use(found({"2025": 1100, "2024": 1050}, "1,100 units and 1,050 units", of=lines[0]), h)
    assert in_use and not left


@pytest.mark.parametrize("values", [{"2025": 1100}, {"2024": 1050}, {"2023": 1000, "2024": 1050}])
def test_a_missing_year_does_not_throw_the_number_away(values):
    in_use, left, a = use(found(values, "1,100 units, 1,050 units, 1,000 units"), history(False))
    pc = a.segments[0].plan["pieces"][0]
    assert in_use and not left and "price there follows US consumer prices" in pc["how"]
    assert all(pc["v"].values[int(y)] == v for y, v in values.items())
    assert a.total[2025] == 315


@pytest.mark.parametrize("value,unit,quote,ok", [
    (13.6, "billion trips", "13.6 billion trips", True), (13600000000, "trips", "13.6 billion trips", True), (13.567, "billion trips", "Trips 13,567", True),
    (158.7, "million tires", "volumes of 158,700 thousand", True), (4, "%", "a 4% increase", True), (5, "%", "a 4% increase", False),
    (1100, "units", "many units", False)])
def test_a_number_written_with_another_scale_is_still_in_its_quote(value, unit, quote, ok):
    assert W._quoted(value, unit, quote) is ok


def test_an_announced_price_increase_for_one_line_is_used_and_says_what_it_is():
    in_use, left, a = use(found({"2025": 4}, "a 4% list price increase on cloud", "List price increase", "%", "change", "Revenue: Cloud", announced=True), history())
    assert in_use == [(C.NAME, "Cloud", "Cloud: price index")] and not left
    row = next(r for r in a.segments[0].rows if r.name == "Cloud: price index")
    assert row.values[2024] == pytest.approx(100 / 1.04) and "customers may have paid less" in row.source


def test_organic_growth_and_unknown_lines_are_left_out_with_a_reason():
    _, left, _ = use(found({"2025": 4}, "4% organic volume growth", "Organic volume", "%", "change", "Cloud"), history())
    assert "not volume alone" in left[0]
    _, left, _ = use(found({"2025": 4}, "4 units", of="Robots"), history())
    assert "not one of the lines" in left[0]


def test_the_next_search_is_told_what_was_missing():
    h = history()
    assert "Robots: nothing" in W.search_file(h, W.gaps(h, B.build(h)), "- Robots: nothing") and "web search" in W.MESSAGE


def test_older_years_stay_for_an_index_but_are_not_made_up_for_a_count():
    *_, a = use(found({"2025": 4}, "a 4% price increase", "Price", "%", "change", "Cloud"), history())
    pc = a.segments[0].plan["pieces"][0]
    assert set(pc["p"].values) == set(YEARS) and pc["p"].values[2024] == pytest.approx(100 / 1.04)
    *_, a = use(found({"2025": 1100, "2024": 1050}, "1,100 units and 1,050 units"), history(False))
    assert set(a.segments[0].plan["pieces"][0]["v"].values) == {2024, 2025}


def test_what_was_estimated_beside_a_found_number_is_in_its_source():
    *_, a = use(found({"2025": 1100}, "1,100 units"), history(False))
    assert "[estimated from US consumer prices: 2024]" in next(r for r in a.segments[0].rows if r.name == "Units sold").source


def test_the_simple_version_keeps_what_was_found():
    h = history()
    h.lines += W.lines(found({"2025": 4}, "a 4% price increase", "Price", "%", "change", "Cloud"), h)[0]
    assert W.used(B.build(h, simple=True)) == W.used(B.build(h)) != []
