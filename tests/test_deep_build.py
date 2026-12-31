"""Four numbers for every large segment: the industry playbooks, the research file, the checks on its reply, and the build itself."""
import copy
import json

import pytest
from streamlit.testing.v1 import AppTest

from engine import auto_builds, build_excel as X, cost_build as C, deep_build as D, documents as Doc, events, line_help, playbooks as PB
from engine import price_index as P, questionnaire as Q, research as R, segment_build as B, segments as S

from test_volume_price import APP, _mismatches

YS = (2025, 2024, 2023, 2022)


def ln(seg, item, kind, vals, unit="$ millions", **k):
    vals = vals if isinstance(vals, dict) else dict(zip(YS, vals))
    return S.Line(seg, item, kind, unit, vals, {y: ("10-K", 40, item) for y in vals}, **k)


def num(item, slot, style, unit, vals, seg="Truckload", **k):
    vals = vals if isinstance(vals, dict) else dict(zip(YS, vals))
    return D.Driver(seg, item, "driver", unit, vals, {y: ("Release", 11, f"{item} {v}") for y, v in vals.items()}, slot=slot, style=style, **k)


TRUCKS = num("Average trucks", "size", "level", "trucks", (21400, 22300, 22500, 23000))
MILES = num("Miles per truck", "busy", "level", "miles", (79800, 78500, 77000, 78000))
RATE = num("Revenue per mile before fuel", "charge", "level", "$ per mile", (2.12, 2.10, 2.08, 2.12))
FUEL = num("Fuel surcharge", "lift", "share", "%", (13.8, 14.5, 15.0, 16.0))


def trucking(*extra, deep=True):
    rev = (4270, 4400, 4320, 4531)
    h = S.History("Test Trucking", "$ millions", sorted(YS), ["Truckload", "Repair"], [
        ln("Truckload", "Revenue", "revenue", rev), ln("Repair", "Revenue", "revenue", (300, 290, 280, 270)),
        ln("Total", "Revenue", "revenue", tuple(r + x for r, x in zip(rev, (300, 290, 280, 270)))),
        ln("Truckload", "Operating expenses", "cost", (4050, 4100, 3900, 4000)), ln("Repair", "Operating expenses", "cost", (270, 260, 250, 240)),
        *copy.deepcopy(list(extra))], descriptions={"Truckload": "truckload freight"})
    h.deep = deep
    return P.attach(h, "Transportation")


def row(s, name):
    return next(r for r in s.rows if r.name == name)


# ------------------------------------------------------------------------------------------------ the playbooks

@pytest.mark.parametrize("name,about,sic,key", [
    ("Environmental Services", "collects hazardous waste and runs incinerators", 4955, "hazwaste"), ("Less-Than-Truckload", "", 4213, "ltl"),
    ("Truckload", "", 4213, "truckload"), ("Live and Historical Racing", "", 7948, "racing"), ("Gaming", "casinos with slot machines", 7948, "casino"),
    ("Bus", "school buses", 3711, "vehicles"), ("Americas Paperboard Packaging", "", 2650, "packaging"), ("Exploration and Production", "oil", 1311, "upstream"),
    ("U.S. dialysis", "", 8090, "dialysis"), ("Homebuilding", "homes closed", 1531, "homebuild"), ("Widgets", "", None, "general")])
def test_each_segment_gets_the_way_of_its_own_industry(name, about, sic, key):
    assert PB.pick(name, about, "", sic).key == key


def test_every_playbook_is_complete_and_its_market_is_saved():
    vol, price = PB._saved(), P._saved()
    assert len({b.key for b in PB.BOOKS}) == len(PB.BOOKS) >= 35
    for b in [*PB.BOOKS, PB.GENERAL]:
        assert all(b.slot(s) for s in PB.SLOTS) and b.trap and b.market in PB.VOLUME
        assert {"2022", "2023", "2024", "2025"} <= set(vol[b.market])
        assert not b.price or b.price in P.SERIES and "2025" in price[b.price]


# ------------------------------------------------------------------------------------------------ the build

def test_a_large_segment_has_two_volume_and_two_price_lines_even_with_nothing_published():
    a = B.build(trucking())
    s = a.segments[0]
    slots = [i.slot for i in s.inputs]
    assert slots == ["size", "busy", "charge", "lift"] and {r.basis for r in s.rows if r.basis} == {B.ESTIMATED}
    assert D.badge(a, "Truckload") == "0 of 4 numbers from the company, 4 from US market data"
    assert [s.revenue[y] for y in sorted(YS)] == [4531, 4320, 4400, 4270]
    assert not [i for i in a.segments[1].inputs if i.slot]             # 7% of the company: as before
    for y in a.projected:
        g = [1 + i.values[y] for i in s.inputs]
        assert s.revenue[y] / s.revenue[y - 1] == pytest.approx(g[0] * g[1] * g[2] * g[3])


def test_the_four_published_numbers_and_what_they_leave_over():
    a = B.build(trucking(TRUCKS, MILES, RATE, FUEL))
    s = a.segments[0]
    assert D.badge(a, "Truckload") == "4 of 4 numbers from the company"
    assert row(s, "Average trucks").values[2025] == 21400 and row(s, "Fuel surcharge, % of revenue").values[2025] == pytest.approx(0.138)
    rest = row(s, D.REST)
    want = (4400 / 4270) / ((22300 * 78500 * 2.10 / (1 - 0.145)) / (21400 * 79800 * 2.12 / (1 - 0.138))) * 100
    assert rest.values[2024] == pytest.approx(want) and rest.values[2030] == 100
    assert "Release" in row(s, "Average trucks").source


def test_a_number_that_is_not_what_the_revenue_is_made_of_is_left_out_and_said():
    wrong = num("Drivers in training", "busy", "level", "drivers", (400, 900, 950, 1000))
    h = trucking(TRUCKS, wrong, RATE, FUEL)
    a = B.build(h)
    assert not any("training" in r.name.lower() for r in a.segments[0].rows)
    assert any("Drivers in training" in x and "does not fit" in x for x in R.unused(h, a))
    assert D.badge(a, "Truckload").startswith("3 of 4 numbers from the company")


@pytest.mark.parametrize("drivers", [(TRUCKS,), (RATE,), (FUEL,), (MILES,), (TRUCKS, RATE), (RATE, FUEL), (TRUCKS, MILES),
                                     (num("Volume", "busy", "change", "%", {2025: -3.0, 2024: 1.0, 2023: -3.0}),),
                                     (num("Price", "charge", "change", "%", {2025: 1.0, 2024: 1.0, 2023: -1.5}),),
                                     (TRUCKS, num("Loaded miles", "busy", "total", "millions", (1708, 1750, 1733, 1794)), RATE, FUEL)])
def test_any_mix_of_numbers_gives_the_reported_revenue_and_the_same_excel(drivers):
    h = trucking(*drivers)
    a = B.build(h)
    s = a.segments[0]
    assert [i.slot for i in s.inputs] == ["size", "busy", "charge", "lift"]
    for y in (2024, 2025):
        parts = [r.values for r in s.rows if r.f and r.note in ("how big × how busy", "price × what lifts or lowers it") or r.name == D.REST]
        got = 1.0
        for v in parts:
            got *= v[y] / v[y - 1] if y - 1 in v else 1
        if y == 2025:
            assert got == pytest.approx(4270 / 4400, abs=1e-6)
    c = C.build(h, a)
    down = B.downside(a)
    for aa, cc in ((a, c), (down, C.downside(c, down))):
        bad, n = _mismatches(aa, cc, X.workbook(aa, cc, "Test Trucking"))
        assert n > 100 and not bad, bad[:4]


def test_in_a_recession_the_fleet_stays_and_works_less():
    a = B.build(trucking(TRUCKS, MILES, RATE, FUEL))
    d = B.downside(a)
    trucks, miles, rate, fuel = (row(d.segments[0], n).values for n in ("Average trucks", "Miles per truck", "Revenue per mile before fuel", "Fuel surcharge"))
    assert trucks[2028] == trucks[2027] == trucks[2026] and miles[2028] < miles[2027] < miles[2026]
    assert fuel[2028] == fuel[2025] and rate[2028] <= rate[2026]
    assert d.total[2028] < a.total[2028]


def test_costs_guidance_events_and_questions_work_on_the_four():
    h = trucking(TRUCKS, MILES, RATE, FUEL)
    a = B.build(h)
    idx = C.volume_index(a.segments[0], a.actual, a.projected)
    assert idx[2026] / 100 == pytest.approx((1 + a.segments[0].inputs[0].values[2026]) * (1 + a.segments[0].inputs[1].values[2026]))
    qs = [q for q in Q.revenue_questions(a) if q.id.split("|")[2] == "Truckload"]
    assert len([q for q in qs if q.case == Q.BASE]) == 4 and len([q for q in qs if q.case != Q.BASE]) == 2
    before = a.segments[0].revenue[2027]
    eff = events.Effects()
    eff.volume = {"Truckload": {2027: 0.05}}
    events.apply_builds(a, None, eff)
    trucks = a.segments[0].inputs[0]
    assert a.segments[0].revenue[2027] > before * 1.04 and "new capacity" in trucks.reasons[2027]


def test_the_build_of_a_whole_company_still_grows_as_the_export_does():
    h = trucking(TRUCKS, MILES, RATE, FUEL)
    a, app = B.build(h), B.build(trucking(deep=False))
    assert auto_builds.follow_revenue(a, (app, None))
    assert [a.total[y] for y in a.projected] == pytest.approx([app.total[y] for y in a.projected])


def test_what_already_has_volume_and_price_twice_stays_as_it_is():
    from test_segment_build import xpo_history
    h = P.attach(xpo_history(), "Transportation")
    plain = B.build(copy.deepcopy(h))
    h.deep = True
    deep = B.build(h)
    ltl = lambda a: next(s for s in a.segments if "LTL" in s.name)            # noqa: E731
    assert [i.key for i in ltl(plain).inputs] == [i.key for i in ltl(deep).inputs]


# ------------------------------------------------------------------------------------------------ the research

def doc(name="Earnings release for the year ended 2025-12-31, filed 2026-01-21", text=None):
    text = text or ("Truckload operating statistics 2025 2024 2023 2022\nAverage trucks 21,400 22,300 22,500 23,000\n"
                    "Fuel surcharge as % of revenue 13.8 % 14.5 % 15.0 % 16.0 %\nVolume and price per mile")
    return Doc.Document(name, "r" * 20, "earnings", "2026-01-21", [Doc.Page(1, "Cover page " * 9, "x" * 90), Doc.Page(2, text, text)], "test")


def reply(quote="Average trucks 21,400 22,300 22,500 23,000", page=2, **k):
    return {"company": "Test Trucking", "items": [{"segment": "Truckload", "of": "", "slot": "size", "style": "level", "item": "Average trucks", "unit": "trucks",
            "values": {"2025": 21400, "2024": 22300, "2023": 22500, "2022": 23000},
            "sources": [{"year": 2025, "document": doc().name, "page": page, "quote": quote, **k}]}], "not_found": ["Truckload, busy: nothing"]}


def test_the_file_asks_for_this_industrys_four_numbers_and_holds_the_release():
    h = trucking()
    want = R.wanted(h, B.build(h))
    assert [(w.segment, w.missing) for w in want] == [("Truckload", ["size", "busy", "charge", "lift"])]
    text = R.research_file(h, want, [doc()])
    assert "average tractors" in text and "fuel surcharge as % of revenue" in text and "Average trucks 21,400" in text and "Cover page" not in text
    h = trucking(TRUCKS, FUEL)
    want = R.wanted(h, B.build(h))
    assert want[0].missing == ["busy", "charge"] and "Average trucks (size)" in R.research_file(h, want, [], before="- x")
    full = trucking(TRUCKS, MILES, RATE, FUEL)
    assert R.wanted(full, B.build(full)) == []


def test_a_quote_from_a_filing_is_looked_up_on_its_page():
    h = trucking()
    got, left = R.attach(R.verify(reply(page=1), [doc()]), h)          # the wrong page: found on the right one
    assert got[0].label == B.REPORTED and got[0].sources[2025][1] == 2 and len(got[0].values) == 4 and not left
    for bad in (reply(quote="Average trucks 21,400 25,000"), reply(quote="nowhere to be found")):
        got, left = R.attach(R.verify(bad, [doc()]), trucking())
        assert not got and left
    got, _ = R.attach(R.verify(reply(kind="filing", quote="made up 21,400 words"), [doc()]), trucking())
    assert not got                                                      # a reply cannot call itself checked
    web = reply(document="", url="https://example.com/a", title="Call")
    got, _ = R.attach(R.verify(web, [doc()]), trucking())
    assert got[0].label == B.FROM_WEB and got[0].sources[2025][1] == "https://example.com/a"


def test_growth_that_is_volume_and_price_together_is_refused():
    bad = reply()
    bad["items"][0].update(slot="busy", style="change", item="Organic growth", unit="%")
    got, left = R.attach(R.verify(bad, [doc()]), trucking())
    assert not got and "volume and price together" in left[0]


def test_a_second_reply_adds_to_the_first():
    first = R.merge(None, R.verify(reply(), [doc()]))
    second = R.verify({"items": [{"segment": "Truckload", "slot": "lift", "style": "share", "item": "Fuel surcharge", "unit": "%",
                                  "values": {"2025": 13.8, "2024": 14.5, "2023": 15, "2022": 16},
                                  "sources": [{"document": doc().name, "page": 2, "quote": "Fuel surcharge as % of revenue 13.8 % 14.5 % 15.0 % 16.0 %"}]}]}, [doc()])
    both = R.merge(first, second)
    h = trucking()
    h.lines += R.attach(both, h)[0]
    a = B.build(h)
    assert both["rounds"] == 2 and D.badge(a, "Truckload").startswith("2 of 4 numbers from the company")


def test_the_year_end_releases_are_told_from_the_quarters():
    from types import SimpleNamespace as N
    fs = [N(form="8-K", items="2.02,9.01", filed="2026-04-22"), N(form="10-K", items="", filed="2026-02-19", period="2025-12-31"),
          N(form="8-K", items="2.02", filed="2026-01-21"), N(form="8-K", items="2.02", filed="2026-01-05"), N(form="8-K", items="2.02", filed="2025-10-22"),
          N(form="10-K", items="", filed="2025-02-20", period="2024-12-31"), N(form="8-K", items="2.02", filed="2025-01-22")]
    assert [(e, f.filed) for e, f in R.release_filings(fs)] == [("2025-12-31", "2026-01-21"), ("2024-12-31", "2025-01-22")]


def test_every_line_says_what_it_is():
    for drivers in ((), (TRUCKS, MILES, RATE, FUEL)):
        for r in B.build(trucking(*drivers)).segments[0].rows:
            assert len(line_help.explain_build(r.name, "Truckload", r.unit)) > 20
    assert "government number" in line_help.explain_build("US truck tonnage", "Truckload", "2025 = 100")


def test_the_research_step_on_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    text = ("Truckload segments 2025 2024 2023\nTruckload revenue 4,270 4,400 4,320\nTruckload operating expenses 4,050 4,100 3,900\nTotal revenue 4,270 4,400 4,320\n"
            "Average trucks 21,400 22,300 22,500")
    d = Doc.Document("Test 10-K", "c" * 20, "10k", "2025-12-31", [Doc.Page(1, text, text)], "test")

    def item(seg, name, kind, quote, *v):
        return {"segment": seg, "item": name, "kind": kind, "unit": "$ millions", "values": dict(zip(("2025", "2024", "2023"), v)), "sources": [{"page": 1, "quote": quote}]}
    S.save_reading(tmp_path, d.fingerprint, {"company": "Test Trucking", "units": "$ millions", "years": [2025, 2024, 2023], "segments": ["Truckload"], "items": [
        item("Truckload", "Revenue", "revenue", "Truckload revenue 4,270 4,400 4,320", 4270, 4400, 4320),
        item("Total", "Revenue", "revenue", "Total revenue 4,270 4,400 4,320", 4270, 4400, 4320),
        item("Truckload", "Operating expenses", "cost", "Truckload operating expenses 4,050 4,100 3,900", 4050, 4100, 3900)]})
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Build and Improve the Model"
    at.session_state["sec_core"] = {"cik": 1, "ticker": "TT", "name": "Test Trucking", "since": "2021-12-24", "tenks": [d], "guides": [], "eightks": [], "eight_list": []}
    at.run()
    assert not at.exception, at.exception
    said = lambda: " ".join(str(c.value) for c in at.caption)                      # noqa: E731
    assert "0 of 4 numbers from the company" in said() and any(e.label.startswith("Research this build: Truckload") for e in at.expander)
    ans = {"items": [{"segment": "Truckload", "of": "", "slot": "size", "style": "level", "item": "Average trucks", "unit": "trucks",
                      "values": {"2025": 21400, "2024": 22300, "2023": 22500},
                      "sources": [{"document": "Test 10-K", "page": 1, "quote": "Average trucks 21,400 22,300 22,500"}]}], "not_found": []}
    next(t for t in at.text_area if t.key.startswith("web_paste_")).set_value(json.dumps(ans)).run()
    next(b for b in at.button if b.key.startswith("web_check_")).click().run()
    assert not at.exception, at.exception
    assert "1 of 4 numbers from the company" in said() and any(e.label.startswith("Look again") for e in at.expander)
    next(b for b in at.button if b.key.startswith("web_again_")).click().run()
    assert not at.exception and "0 of 4 numbers from the company" in said()


def test_revenue_for_each_truck_is_not_multiplied_by_its_miles():
    per = num("Average revenue per truck", "charge", "level", "$", (172000, 170000, 166000, 166500))
    a = B.build(trucking(TRUCKS, MILES, per, FUEL))
    names = [r.name for r in a.segments[0].rows]
    assert not {"Miles per truck", "Average revenue per truck"} <= set(names) and "Average trucks" in names


def test_a_pandemic_cuts_the_history_there_and_keeps_the_numbers():
    trucks = num("Average trucks", "size", "level", "trucks", (21400, 22300, 22500, 9000))
    a = B.build(trucking(trucks, MILES))
    assert "2 of 4 numbers from the company" in D.badge(a, "Truckload") and row(a.segments[0], "Average trucks").values[2022] == 9000


def test_the_companys_own_volume_and_price_are_shown_as_printed():
    h = trucking(num("Loads", "busy", "total", "loads", (1000, 1040, 1030, 1090)), num("Average price per load", "charge", "level", "$", (4270, 4230.8, 4194.2, 4156.9)))
    a = B.build(h)
    s = a.segments[0]
    assert row(s, "Loads").basis == row(s, "Average price per load").basis == B.REPORTED and "Release" in row(s, "Loads").source
    assert row(s, "Loads").values[2024] == 1040 and row(s, "Average price per load").values[2025] == 4270
    assert D.badge(a, "Truckload") == "2 of 4 numbers from the company, 2 from US market data"


def test_a_number_that_did_not_fit_is_asked_for_again():
    h = trucking(TRUCKS, MILES, num("Average revenue per truck", "charge", "level", "$", (172000, 170000, 166000, 166500)))
    a = B.build(h)
    assert R.wanted(h, a)[0].missing == ["charge", "lift"] and any("revenue per truck" in x for x in R.unused(h, a))
