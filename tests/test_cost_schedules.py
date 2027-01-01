"""The Cost Build always builds the cost of sales; the other cost lines are rated and built when asked for."""
import pytest

from engine import build_excel, cost_build as C, segment_build as B
from test_build_excel import _mismatches
from test_cost_build import seg
from test_one_segment import built as open_text, reading
from test_reported_lines import ES, clh
from test_segment_build import xpo_history

LTL, FUEL, SGA = "North American LTL", "Fuel, operating expenses and supplies", "Selling, general and administrative expenses"


def methods(s):
    return {ln.item: m for ln, m in s.lines}


def test_only_the_cost_of_sales_is_built_until_asked():
    h = clh()
    a = B.build(h)
    c, one = C.build(h, a, built=()), C.build(h, a, built=(f"{ES}|{SGA}",))
    assert all(methods(s) == {"Cost of revenues": "unit", SGA: "share"} for s in c.segments)
    assert [methods(s)[SGA] for s in one.segments] == ["overhead", "share"]
    assert all(s.costs[SGA][y] > 0 for s in c.segments for y in c.projected)              # held, never left out
    assert C.build(h, a).total("Adjusted EBITDA") != c.total("Adjusted EBITDA")


def test_the_biggest_running_cost_stands_in_for_a_cost_of_sales():
    h = xpo_history()
    c = C.build(h, B.build(h), built=())
    assert methods(seg(c, LTL))["Salaries, wages and employee benefits"] == "volume"
    assert "Salaries, wages and employee benefits" not in seg(c, LTL).plan["optional"]


def test_lines_are_rated_by_what_a_miss_does_to_ebitda():
    _, w, a, _ = open_text(reading(), False)
    got = C.recommended(C.build(w, a, built=()), a)
    assert [(x[1], x[2]) for x in got] == [("Sales and marketing", "High"), ("Research and development", "Medium"), ("General and administrative", "Medium")]
    assert got[0][3].startswith("22% of 2026 revenue, and it rose 7% in 2026. A 10% miss moves EBITDA by $114M, 6% of EBITDA.")
    assert not any("cost of" in x[1].lower() for x in got)


@pytest.mark.parametrize("name,main", [("Cost of sales", True), ("Costs of goods sold", True), ("Total cost of revenues", True), ("Cost of license", True),
                                       ("Selling and marketing", False), ("Cost of acquisitions", False), ("Operating costs", False)])
def test_what_counts_as_cost_of_sales(name, main):
    assert bool(C.COST_OF_SALES.search(name)) == main


@pytest.mark.parametrize("downside", [False, True])
def test_a_schedule_grows_with_the_count_the_10k_prints_and_excel_agrees(downside):
    h = xpo_history()
    a = B.build(h)
    c = C.build(h, a, built=(f"{LTL}|{FUEL}", f"{LTL}|Insurance and claims"))
    if downside:
        a = B.downside(a)
        c = C.compute(C.downside(c, a), a)
    assert methods(seg(c, LTL))[FUEL] == "unit" and methods(seg(c, LTL))["Insurance and claims"] == "overhead"
    bad, n = _mismatches(a, c, build_excel.workbook(a, c, "XPO"))
    assert n > 100 and not bad, bad[:5]
