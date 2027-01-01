"""The Revenue Build uses the lines of revenue a company reports for its segments. The numbers are Clean Harbors' own (10-Ks for 2023
and 2025, in thousands)."""
import pytest

from engine import build_excel, cost_build as C, segment_build as B, segments as S, web_drivers as W
from test_build_excel import _mismatches

ES, SK = "Environmental Services", "Safety-Kleen Sustainability Solutions"
YEARS = [2021, 2022, 2023, 2024, 2025]


def ln(seg, item, kind, vals, unit="thousands of US dollars", **k):
    if not isinstance(vals, dict):
        vals = dict(zip(YEARS, vals))
    return S.Line(seg, item, kind, unit, vals, {y: ("CLH 10-K FY2025", 68, "quote") for y in vals}, **k)


HEPACO = ln(ES, "HEPACO", "acquired", {2024: 220.4}, "$ millions")
CUSTOMERS = ln(ES, "Customers served", "measure", {2022: 300000, 2023: 300000, 2024: 350000, 2025: 350000}, "customers", basis="web")
COLLECTED = ln(SK, "Used oil collected", "measure", {2022: 232.5, 2023: 235, 2024: 253, 2025: 243}, "million gallons", basis="web")
RETURNED = ln(SK, "Re-refined oil sold", "measure", {2022: 196, 2023: 221, 2024: 249}, "million gallons", basis="web")


def clh(*more, between=True):
    p = "Revenue by product: "
    lines = [ln(ES, "Direct revenues", "revenue", (3032454, 4171706, 4511442, 5004747, 5193290)),
             ln(SK, "Direct revenues", "revenue", (772813, 994392, 897263, 884798, 837361)),
             ln("Total", "Direct revenues", "revenue", (3805566, 5166605, 5409152, 5889952, 6030837)),
             ln(ES, "Revenue by country: United States", "revenue_part", (2631112, 3675880, 4022394, 4510845, 4705709)),
             ln(ES, "Revenue by country: Canada", "revenue_part", (394795, 469093, 447515, 449480, 440645)),
             ln(ES, p + "Technical Services", "revenue_part", (1209624, 1495264, 1563847, 1733550, 1859705)),
             ln(ES, p + "Industrial Services and Other", "revenue_part", (705999, 1311072, 1418938, 1377502, 1327883)),
             ln(ES, p + "Field and Emergency Response Services", "revenue_part", (466380, 575300, 609913, 895120, 937362)),
             ln(ES, p + "Safety-Kleen Environmental Services", "revenue_part", (643904, 763337, 877211, 954153, 1021404)),
             ln(SK, p + "Safety-Kleen Environmental Services", "revenue_part", (161587, 199360, 224830, 229730, 290423)),
             ln(SK, p + "Safety-Kleen Oil", "revenue_part", (617773, 821765, 713966, 699490, 593874)),
             ln(ES, "Cost of revenues", "cost", (2106790, 2902979, 3063043, 3366022, 3461985)),
             ln(SK, "Cost of revenues", "cost", (484662, 615303, 646301, 659217, 626918)),
             ln(ES, "Selling, general and administrative expenses", "cost", (265946, 315674, 346791, 371263, 387529)),
             ln(SK, "Selling, general and administrative expenses", "cost", (60797, 72762, 78089, 78575, 72989)),
             ln(ES, "Adjusted EBITDA", "profit", (659718, 953053, 1101608, 1267462, 1343776)),
             ln(SK, "Adjusted EBITDA", "profit", (227354, 306327, 172873, 147006, 137454))]
    if between:
        sold = (6547, 26733, 41533, 44422, 46936)
        lines += [ln(ES, "Intersegment revenues (expense), net", "revenue_part", sold),
                  ln(SK, "Intersegment revenues (expense), net", "revenue_part", tuple(-v for v in sold))]
    return S.History("Clean Harbors", "thousands of US dollars", YEARS, [ES, SK], lines + list(more))


def seg(a, name):
    return next(s for s in a.segments if s.name == name)


def names(s):
    return [r.name for r in s.rows]


def row(s, name):
    return next(r for r in s.rows if r.name == name)


@pytest.mark.parametrize("simple", [False, True])
def test_a_segment_is_built_from_its_service_lines(simple):
    a = B.build(clh(CUSTOMERS, COLLECTED), simple=simple)
    es = seg(a, ES)
    for line in ("Technical Services", "Industrial Services and Other", "Field and Emergency Response Services",
                 "Safety-Kleen Environmental Services", "Sales between segments"):
        assert line in names(es)
    assert not any("Customers served" in n or "average price" in n for n in names(es))      # no rounded customer count
    for s in a.segments:
        rev = row(s, f"{s.name} revenue").values
        for y in a.years:                                        # every year adds up, past and projected
            assert row(s, B.SOLD_ROW).values[y] + row(s, "Sales between segments").values[y] == pytest.approx(rev[y])
    assert row(es, f"{ES} revenue").values[2025] == pytest.approx(5193290, abs=1)
    assert row(seg(a, SK), "Sales between segments").values[2030] < 0


def test_the_gallons_go_on_the_oil_line_only():
    s = seg(B.build(clh(COLLECTED)), SK)
    price = next(r for r in s.rows if r.name.endswith("average price"))
    assert price.name.startswith("Safety-Kleen Oil") and price.values[2025] == pytest.approx(593.874 / 243, abs=0.001)
    kinds = {pc["name"]: pc["type"] for pc in s.plan["pieces"]}
    assert kinds == {"Safety-Kleen Oil": "vxp", "Safety-Kleen Environmental Services": "growth", "Sales between segments": "between"}


def test_gallons_sold_come_before_gallons_collected_and_a_missing_year_is_said_to_be_estimated():
    s = seg(B.build(clh(COLLECTED, RETURNED)), SK)
    sold = next(r for r in s.rows if "re-refined oil sold" in r.name.lower())
    assert sold.values[2025] == pytest.approx(249 * 243 / 253) and "Estimated" in sold.source
    assert next(r for r in s.rows if r.name.endswith("average price")).values[2024] == pytest.approx(699.49 / 249, abs=0.001)


def test_a_bought_business_is_shown_and_left_out_of_the_growth():
    es, plain = seg(B.build(clh(HEPACO)), ES), seg(B.build(clh()), ES)
    memo = row(es, "of which HEPACO, bought in 2024")
    assert memo.values == {2024: pytest.approx(220400)}
    assert names(es).index(memo.name) == names(es).index("Field and Emergency Response Services") + 1
    assert row(es, f"{ES} revenue").values[2024] == pytest.approx(5004747, abs=1)                       # not counted twice
    field = lambda s: next(i for i in s.inputs if "Field" in i.key)                                      # noqa: E731
    assert field(es).values[2026] < field(plain).values[2026] and "without acquisitions" in field(es).why


def test_a_one_off_event_has_its_own_line_and_does_not_repeat():
    event = ln(ES, "Emergency response at one site", "event", {2025: 120}, "$ millions", of="Field and Emergency Response Services")
    es = seg(B.build(clh(event)), ES)
    once = row(es, f"Field and Emergency Response Services: {B.EVENTS}")
    assert once.values[2025] == pytest.approx(120000) and once.values[2026] == 0
    assert row(es, "Field and Emergency Response Services").values[2025] == pytest.approx(937362 - 120000)
    assert row(es, f"{ES} revenue").values[2025] == pytest.approx(5193290, abs=1)


def test_lines_that_do_not_add_up_are_not_used():
    s = seg(B.build(clh(between=False)), ES)
    assert "Technical Services" not in names(s)


def test_the_web_search_asks_about_the_lines():
    h = clh()
    got = W.gaps(h, B.build(h))
    assert (ES, "Technical Services") in {(s, p) for s, p, _, _ in got} and not any("between" in p for _, p, _, _ in got)
    assert 'line "Technical Services"' in W.search_file(h, got)


@pytest.mark.parametrize("downside", [False, True])
def test_the_excel_file_gives_the_same_numbers(downside):
    event = ln(ES, "Emergency response at one site", "event", {2025: 120}, "$ millions", of="Field and Emergency Response Services")
    h = clh(COLLECTED, HEPACO, event)
    a = B.build(h)
    c = C.compute(C.build(h, a), a)
    if downside:
        a = B.downside(a)
        c = C.compute(C.downside(c, a), a)
    bad, n = _mismatches(a, c, build_excel.workbook(a, c, "Clean Harbors"))
    assert n > 100 and not bad, bad[:5]


def quarter():
    """The nine months to September 30, 2026 (10-Q), as a reading."""
    from types import SimpleNamespace as N
    p = "Revenue by product: "

    def item(seg, name, kind, now, before=None, unit="thousands of US dollars"):
        vals = {2026: now} | ({2025: before} if before is not None else {})
        return N(segment=seg, item=name, kind=kind, unit=unit, values=vals, checked=True, document="10-Q", months=0, of="", role="",
                 sources=[{"page": 31, "quote": " ".join(f"{v:,}" for v in vals.values()), "check": "found"}])
    return N(units="thousands of US dollars", document="10-Q", items=[
        item(ES, "Direct revenues", "revenue", 4260210, 3892448), item(SK, "Direct revenues", "revenue", 803781, 638507),
        item("Total", "Direct revenues", "revenue", 5063991, 4531141),
        item(ES, p + "Technical Services", "revenue_part", 1501164, 1380394),
        item(ES, p + "Industrial Services and Other", "revenue_part", 998350, 1016040),
        item(ES, p + "Field and Emergency Response Services", "revenue_part", 880459, 690755),
        item(ES, p + "Safety-Kleen Environmental Services", "revenue_part", 845445, 768488),
        item(SK, p + "Safety-Kleen Environmental Services", "revenue_part", 254082, 213965),
        item(SK, p + "Safety-Kleen Oil", "revenue_part", 584491, 461313),
        item(ES, "Intersegment revenues (expense), net", "revenue_part", 34792, 36771),
        item(SK, "Intersegment revenues (expense), net", "revenue_part", -34792, -36771),
        item(ES, "A large emergency response event", "event", 120, unit="$ millions")])


def test_every_line_has_its_last_twelve_months_and_the_event_is_said():
    from engine import ltm
    h = clh(COLLECTED)
    got = ltm.columns(h, quarter(), "2026-09-30", 9)
    assert got is not None
    assert got.get(ES, "Field and Emergency Response Services") == pytest.approx(937362 + 880459 - 690755)
    assert got.get(SK, "Safety-Kleen Oil revenue") == pytest.approx(593874 + 584491 - 461313)
    assert got.get(ES, "Sales between segments") == pytest.approx(46936 + 34792 - 36771)
    assert got.get(SK, f"{SK} revenue") == pytest.approx(1002635, abs=1)
    assert any("about $120 million" in n for n in got.notes), got.notes


def test_guidance_moves_every_line():
    from types import SimpleNamespace as N
    g = N(checked=True, has_numbers=True, metric="revenue_growth", segment=SK, low=8.0, high=8.0, bound="", basis="", from_year=None, to_year=2026,
          sources=[], period_text=lambda: "2026", range_text=lambda: "8%")
    was, s = seg(B.build(clh(COLLECTED)), SK), seg(B.build(clh(COLLECTED), [g]), SK)
    assert s.revenue[2026] / s.revenue[2025] - 1 == pytest.approx(0.08, abs=1e-4)
    first = lambda q: {i.key: i.values[2026] for i in q.inputs if i.key.endswith(("collected", "Environmental Services"))}        # noqa: E731
    assert all(abs(first(s)[k] - first(was)[k]) > 1e-4 for k in first(s)) and len(first(s)) == 2


def test_the_margin_does_not_fall_back_to_old_years():
    h = clh(COLLECTED, HEPACO)
    a = B.build(h)
    c = C.compute(C.build(h, a), a)
    es = next(s for s in c.segments if s.name == ES)
    assert es.margin[2025] == pytest.approx(0.2588, abs=0.001) and abs(es.margin[2026] - es.margin[2025]) < 0.01


def test_overhead_is_asked_as_a_rate_not_in_dollars():
    """Overhead grows with inflation and part of the volume: the question once asked for dollars and offered "0"."""
    from engine import question_pick, questionnaire as Q
    h = clh(COLLECTED, HEPACO)
    a = B.build(h)
    c = C.compute(C.build(h, a), a)
    qs = {q.id.split("|")[-1]: q for q in Q.cost_questions(c) if q.case == Q.BASE and f"|{ES}|Selling" in q.id}
    assert set(qs) == {"infl", "follow"} and qs["infl"].kind == Q.GROWTH and qs["follow"].kind == Q.SHARE
    assert qs["infl"].options[0].label.endswith("3.0% a year") and "50" in qs["follow"].options[0].label
    assert "One point a year" in question_pick.build_impact(qs["infl"], a, c)[1]
    assert Q.resolve(qs["infl"], {"pick": Q.OTHER, "values": {"2026": 71000.0}}) is None          # dollars from before
    assert Q.resolve(qs["infl"], {"pick": Q.OTHER, "values": {"2026": 0.04}})[0] == {2026: 0.04}
