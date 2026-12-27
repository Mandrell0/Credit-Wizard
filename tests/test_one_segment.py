"""A company that reports one segment (OpenText): built from its own lines of revenue and cost, never asked to be read again."""
import copy
from types import SimpleNamespace as NS

import pytest

from engine import build_excel, cost_build as C, price_index, segment_build as B, segments as S, statements as T, whole_company as W
from test_build_excel import _mismatches

YEARS = [2024, 2025, 2026]
ROWS = [("Cloud services", "revenue", 1820, 1856, 1959), ("Customer support", "revenue", 2713, 2334, 2287), ("License", "revenue", 834, 626, 678),
        ("Professional service", "revenue", 402, 352, 322), ("Total revenues", "subtotal", 5769, 5168, 5246),
        ("Cloud services", "operating_cost", 714, 698, 701), ("Customer support", "operating_cost", 293, 250, 232),
        ("License", "operating_cost", 26, 32, 25), ("Professional service", "operating_cost", 303, 265, 246),
        ("Research and development", "operating_cost", 864, 756, 648), ("Sales and marketing", "operating_cost", 1163, 1059, 1136),
        ("General and administrative", "operating_cost", 577, 428, 437), ("Income from operations", "subtotal", 900, 800, 900)]


def item(segment, name, kind, vals, role="", of=""):
    vals = dict(zip(YEARS, vals))
    return NS(segment=segment, item=name, kind=kind, role=role, unit="$ millions", values=vals, checked=True, dropped=[], problem="", of=of, months=0,
              sources=[{"page": 1, "quote": name + " " + " ".join(map(str, vals.values())), "check": "found"}])


def reading(segments=(), more=()):
    return NS(document="10-K FY2026", company="Open Text", units="$ millions", years=YEARS, segments=list(segments), descriptions={}, price_series={},
              items=[item("Total", n, "income_statement", v, r) for n, r, *v in ROWS]
              + [item("Total", "Total revenues", "revenue", ROWS[4][2:])] + list(more))


def built(rd, simple):
    h = S.combine([rd])
    w = W.add_reading(W.history(T.collect([rd]), "Open Text"), h)
    w.price_index = {("", ""): price_index.Index("CPIAUCSL", "consumer prices", {2024: 94, 2025: 97, 2026: 100})}
    a = B.build(w, simple=simple)
    return h, w, a, C.compute(C.build(w, a, simple=simple), a)


def test_costs_that_share_a_name_with_a_revenue_line_are_kept():
    st = T.collect([reading()])
    cost = next(x for x in st.lines if x.item == "Cost of customer support")
    assert cost.role == "operating_cost" and cost.values[2026] == 232
    assert next(x for x in st.lines if x.item == "Customer support").values[2026] == 2287


def test_the_simple_version_has_a_price_and_two_to_six_lines():
    h, w, a, c = built(reading(), True)
    s = a.segments[0]
    assert W.one_segment(h) and s.method == "volume x price"
    assert [i.name for i in s.inputs][0] == "Price index" and len(s.inputs) == 5
    assert len([r for r in s.rows if r.name == "Price index"]) == 1
    assert abs(a.total[2026] - 5246) < 1e-6 and all(a.total[y] for y in a.projected)
    costs = [ln.item for ln, _ in c.segments[0].lines]
    assert len(costs) == 6 and costs[-1] == "Other costs (smaller items)"
    assert abs(sum(c.segments[0].costs[k][2026] for k in costs) - 3425) < 1e-6
    price = s.inputs[0]                                                    # the one price moves every line
    before = dict(a.total)
    B.compute(a, {price.key: {2027: price.values[2027] + 0.1}})
    assert a.total[2027] > before[2027] * 1.09


@pytest.mark.parametrize("simple,downside", [(True, False), (True, True), (False, False)])
def test_the_excel_formulas_give_the_apps_numbers(simple, downside):
    _, _, a, c = built(reading(), simple)
    if downside:
        a = B.downside(a)
        c = C.compute(C.downside(c, a), a)
    bad, n = _mismatches(a, c, build_excel.workbook(a, c, "Open Text"))
    assert n > 100 and not bad, bad[:5]


def test_what_was_read_for_the_company_as_a_whole_is_used():
    h, w, a, _ = built(reading(["Information Management"], [item("Information Management", "Customers", "measure", (100, 104, 108))]), False)
    assert any(x.kind == "measure" and x.segment == W.NAME for x in w.lines) and W.more_detail(w, h)


def test_a_company_with_several_segments_is_not_one():
    h = S.combine([reading(["A", "B"])])
    assert not W.one_segment(h)
    assert S.no_segment_revenue(reading(["A", "B"])) == ["A", "B"]
    assert S.no_segment_revenue(reading(["A"])) == []
    assert S.no_segment_revenue(reading(["A", "B"], [item("A", "Revenue", "revenue", (1, 2, 3))])) == []


def test_many_pieces_become_six_lines():
    pieces = [S.Line("X", f"Revenue: P{n}", "revenue_part", "$", {2025: 10.0 * n, 2026: 11.0 * n}) for n in range(1, 10)]
    got = B._few(copy.deepcopy(pieces), 2026, "X")
    assert len(got) == 6 and sum(x.values[2026] for x in got) == 11.0 * 45
