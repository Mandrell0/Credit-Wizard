"""The projections follow the company's usual years, and the check says when they don't. The numbers are Norwegian Cruise Line's:
two 10-Ks that name payroll and marketing differently, and 2021, when hardly a ship sailed."""
import copy
import io

import openpyxl
import pytest

from engine import build_excel, cost_build as C, history_check as H, segment_build as B, segments as S
from engine.price_index import Index

SEG = "Cruise operations"
Y = (2021, 2022, 2023, 2024, 2025)


def line(item, kind, *v, years=Y, seg=SEG):
    return S.Line(seg, item, kind, "$ thousands", dict(zip(years, map(float, v))), {y: ("10-K", 1, "") for y in years})


def history():
    new = Y[2:]
    return S.History("Norwegian", "thousands of US dollars", list(Y), [SEG], [
        line("Revenue", "revenue", 647986, 4843760, 8549924, 9479651, 9827592),
        line("Revenue", "revenue", 647986, 4843760, 8549924, 9479651, 9827592, seg="Total"),
        line("Commissions, transportation and other", "cost", 143524, 1034629, 1883279, 1917443, 1782004),
        line("Onboard and other", "cost", 54037, 357932, 599904, 661553, 688724),
        line("Adjusted payroll and related", "cost", 1241243, 1322465, 1379864, years=new),
        line("Fuel", "cost", 301852, 686825, 716833, 698050, 675887),
        line("Food", "cost", 62999, 263807, 358310, 312992, 315460),
        line("Other", "cost", 508186, 835254, 648142, 753940, 774032),
        line("Adjusted marketing, general and administrative", "cost", 1241482, 1362404, 1481395, years=new),
        line("Adjusted depreciation and amortization", "cost", 808568, 890242, 983654, years=new),
        line("Adjusted operating income", "profit", 1052163, 1560562, 1746572, years=new),
        line("Payroll and related", "cost", 537439, 1088639, 1262119, years=Y[:3]),
        line("Marketing, general and administrative", "cost", 891452, 1379105, 1341858, years=Y[:3])])


def builds(simple=False, h=None):
    h = h or history()
    a = B.build(h, simple=simple)
    return a, C.build(h, a, simple=simple)


@pytest.mark.parametrize("simple", [False, True])
@pytest.mark.parametrize("volumes", [False, True])
def test_margins_and_growth_carry_on_from_the_usual_years(simple, volumes):
    h = history()
    if volumes:
        h.price_index = {(S._key(SEG), ""): Index("X", "fares", {2021: 85, 2022: 100, 2023: 103, 2024: 104, 2025: 103})}
    a, c = builds(simple, h)
    s = c.segments[0]
    assert s.margin[2025] == pytest.approx(0.278, abs=0.001)
    assert all(0.27 < s.margin[y] < 0.29 for y in c.projected)
    assert all(0 < a.total[y] / a.total[y - 1] - 1 < 0.1 for y in a.projected)
    assert H.revenue(a) == H.costs(c, a) == []


def test_a_cost_named_differently_in_two_10ks_is_one_line():
    _, c = builds()
    s = c.segments[0]
    assert "Payroll and related" not in s.costs and "Marketing, general and administrative" not in s.costs
    assert s.costs["Adjusted payroll and related"][2021] == 537439 and s.costs["Adjusted payroll and related"][2023] == 1241243


def test_a_cost_the_newest_10k_no_longer_gives_is_not_projected():
    h = history()
    h.lines.append(line("Charter costs", "cost", 90000, 80000, years=(2023, 2024)))
    _, c = builds(h=h)
    s = c.segments[0]
    assert not any(y in s.costs["Charter costs"] for y in c.projected) and all(0.27 < s.margin[y] < 0.29 for y in c.projected)


def test_fast_growth_and_steep_falls_ease():
    def growth(*v):
        h = S.History("Co", "$ millions", [2023, 2024, 2025], ["A"], [line("Revenue", "revenue", *v, years=(2023, 2024, 2025), seg="A")])
        a = B.build(h)
        return [round(a.total[y] / a.total[y - 1] - 1, 3) for y in a.projected]
    assert growth(100, 140, 190) == [0.12, 0.097, 0.075, 0.052, 0.03]
    assert growth(300, 220, 160) == [-0.15, -0.113, -0.075, -0.037, 0.0]
    assert growth(100, 105, 110.25) == [0.05] * 5                                      # an ordinary pace is kept


def test_what_leaves_the_past_is_a_warning_unless_there_is_a_reason():
    a, c = builds()
    key = f"cost|{SEG}|Fuel|share"
    odd = copy.deepcopy(c)
    next(i for i in odd.segments[0].inputs if i.key == key).values = {y: 0.30 for y in c.projected}
    C.compute(odd, a)
    bad, fine = H.summary(H.costs(odd, a))
    assert not fine and any("Fuel, % of revenue, is 30.0% in 2026E, against 6.9% to 8.4% in 2023-2025" in x for x in bad)
    assert any("adjusted EBITDA margin" in x for x in bad)
    edits = {key: {y: 0.30 for y in c.projected}}
    bad, fine = H.summary(H.costs(C.compute(copy.deepcopy(c), a, edits), a, edits))
    assert not bad and any("you changed it" in x for x in fine)
    low = B.downside(a)
    assert H.revenue(low) == H.costs(C.downside(c, low), low) == []                    # a recession is meant to


def test_each_percent_is_under_its_line_and_only_it_is_indented():
    a, c = builds()
    names = [r.name for r in B.shown(c.segments[0].rows)]
    for item in ("Fuel", "Food", "Adjusted payroll and related"):
        assert names[names.index(item) + 1] == f"{item}, % of revenue"
    assert names[names.index("Adjusted EBITDA") + 1] == "Adjusted EBITDA margin"
    ws = openpyxl.load_workbook(io.BytesIO(build_excel.workbook(a, c, "Norwegian"))).worksheets[1]
    at = {ws.cell(r, 1).value: ws.cell(r, 1) for r in range(1, ws.max_row + 1)}
    assert at["Fuel, % of revenue"].row == at["Fuel"].row + 1
    assert at["Fuel"].alignment.indent == 0 and at["Fuel, % of revenue"].alignment.indent > 0

