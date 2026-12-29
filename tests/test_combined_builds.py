"""One reported segment is built by its lines of revenue; the simple version combines costs and loses none; costs are negative; the
export's empty lines come out without moving any other number."""
import io

import openpyxl
import pytest

from engine import build_excel, cost_build as C, empty_rows as E, segment_build as B, segments as S

Y = (2021, 2022, 2023, 2024, 2025)
SEG = "Cruise operations"


def line(item, kind, *v, seg=SEG, unit="$ thousands", of=""):
    years = Y[-len(v):]
    return S.Line(seg, item, kind, unit, dict(zip(years, map(float, v))), {y: ("10-K", 1, "") for y in years}, of)


def history(*more):
    return S.History("Norwegian", "thousands of US dollars", list(Y), [SEG], [
        line("Revenue", "revenue", 647986, 4843760, 8549924, 9479651, 9827592),
        line("Revenue", "revenue", 647986, 4843760, 8549924, 9479651, 9827592, seg="Total"),
        line("Revenue by type: Passenger ticket", "revenue_part", 392752, 3253799, 5753966, 6415545, 6687667),
        line("Revenue by type: Onboard and other", "revenue_part", 255234, 1589961, 2795958, 3064106, 3139925),
        line("Revenue by destination: North America", "revenue_part", 424377, 3076788, 5002796, 5318676, 5649039),
        line("Revenue by destination: Europe and other", "revenue_part", 223609, 1766972, 3547128, 4160975, 4178553),
        line("Revenue attributable to U.S.-sourced guests", "measure", 87, 85, 84, 84, 84, unit="%"),
        line("Commissions, transportation and other", "cost", 143524, 1034629, 1883279, 1917443, 1782004),
        line("Payroll and related", "cost", 537439, 1088639, 1241243, 1322465, 1379864),
        line("Fuel", "cost", 301852, 686825, 716833, 698050, 675887),
        line("Food", "cost", 62999, 263807, 358310, 312992, 315460),
        line("Gain on sale of ships", "cost", 0, -2000, -1000, -3000, -4000),
        line("Marketing, general and administrative", "cost", 891452, 1379105, 1241482, 1362404, 1481395), *more])


def test_one_segment_is_built_by_its_lines_of_revenue():
    a = B.build(history())
    assert [s.name for s in a.segments] == ["Passenger ticket", "Onboard and other"] and a.joined.name == SEG
    assert not any("U.S.-sourced" in i.name for s in a.segments for i in s.inputs)              # a share of guests isn't a volume
    assert a.total[2025] == 9827592 and all(abs(a.total[y] - a.joined.revenue[y]) < 1e-6 for y in a.years)
    c = C.build(history(), a)
    assert [s.name for s in c.segments] == [SEG]
    a.segments[0].inputs[0].values[2026] += 0.05                                               # a change in one line reaches the costs
    before = c.segments[0].ebitda[2026]
    B.compute(a)
    C.compute(c, a)
    assert c.segments[0].revenue[2026] == a.total[2026] and c.segments[0].ebitda[2026] > before


def test_the_days_a_ship_sells_are_the_volume_of_both_lines():
    a = B.build(history(line("Capacity Days", "measure", 23000000, 23400000, 24300000, unit="days")))
    assert all(s.method == "volume x price" and any(r.name == "Capacity Days" for r in s.rows) for s in a.segments)


def test_a_segment_whose_lines_have_their_own_volumes_stays_whole():
    lines = [line("Revenue", "revenue", 1000, 1100, 1300), line("Revenue", "revenue", 1000, 1100, 1300, seg="Total"),
             line("Revenue: Oil", "revenue_part", 600, 700, 800), line("Revenue: Gas", "revenue_part", 400, 400, 500),
             line("Oil production", "measure", 10, 11, 12, unit="MBbl", of="Oil"), line("Gas production", "measure", 80, 81, 90, unit="MMcf", of="Gas")]
    a = B.build(S.History("Co", "$ thousands", [2023, 2024, 2025], [SEG], lines))
    assert [s.name for s in a.segments] == [SEG] and a.joined is None


@pytest.mark.parametrize("case", ["base", "downside"])
def test_the_simple_costs_add_up_to_the_detailed_ones(case):
    a = B.build(history())
    full, simple = C.build(history(), a), C.build(history(), a, simple=True)
    if case == "downside":
        a = B.downside(a)
        full, simple = C.downside(full, a), C.downside(simple, a)
    s, t = simple.segments[0], full.segments[0]
    assert len(s.lines) < len(t.lines)
    assert sorted(p for ln, _ in s.lines for p in C._parts(ln)) == sorted(ln.item for ln, _ in t.lines)
    for y in a.years:
        assert sum(v.get(y, 0) for v in s.costs.values()) == pytest.approx(sum(v.get(y, 0) for v in t.costs.values()))
    assert s.ebitda == pytest.approx(t.ebitda)
    assert len([i for i in s.inputs if "Operating costs" in i.name]) == 1                       # one number for all it holds


@pytest.mark.parametrize("simple", [False, True])
def test_costs_are_negative_and_gains_positive_on_screen_and_in_excel(simple):
    a = B.build(history())
    c = C.build(history(), a, simple=simple)
    rows = {r.name: r for r in c.segments[0].rows}
    gain = next(r for n, r in rows.items() if "ain" in n and not n.endswith("% of revenue"))
    assert all(gain.values[y] > 0 for y in (2024, 2025, 2026, 2030)) and all(v < 0 for v in rows["Total costs"].values.values())
    pay = rows["Payroll and related"]
    assert pay.values[2025] == -1379864 and rows["Payroll and related, % of revenue"].values[2025] > 0
    assert rows["Adjusted EBITDA"].values[2026] == pytest.approx(rows[f"{SEG} revenue"].values[2026] + rows["Total costs"].values[2026])
    ws = openpyxl.load_workbook(io.BytesIO(build_excel.workbook(a, c, "N")))[SEG]
    at = {ws.cell(r, 1).value: r for r in range(6, ws.max_row + 1)}
    assert ws.cell(at["Payroll and related"], 6).value == -1379864 and str(ws.cell(at["Payroll and related"], 7).value).startswith("=-")


def test_a_line_goes_only_when_it_is_certainly_zero():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "M"
    rows = [("Fiscal year", 1, 2), ("Net income", 5, 6), ("Payout", 0, 0), ("Dividends", 0, "=MIN(0,MAX(E2,0)*E3)"),
            ("Acquisitions", "n.a.", "=-E6"), ("Additions", None, 0), ("One year only", 0, 3), ("Cancels today", 0, "=E2-6"),
            ("Change that cancels", "n.a.", "=ROUND((E10-D10)-E2,3)"), ("Balance", 7, "=D10+E2"), ("Total", 12, "=SUM(E2:E6)"), ("Last", 1, "=E11+E4")]
    for r, (name, *v) in enumerate(rows, 1):
        ws.cell(r, 3, name)
        for c, x in enumerate(v, 4):
            ws.cell(r, c, x)
    o = wb.create_sheet("Output")
    o["A1"], o["A2"] = "=M!E4+M!E11", "=SUM(M!E3:E6)"
    gone, said = E.remove(wb, "M", set(), 20, ahead=("E",))
    assert gone == ["Payout", "Dividends", "Acquisitions", "Additions", "Change that cancels"]      # "Cancels today" depends on a number
    names = [ws.cell(r, 3).value for r in range(1, 8)]
    assert names == ["Fiscal year", "Net income", "One year only", "Cancels today", "Balance", "Total", "Last"]
    assert ws["E6"].value == "=SUM(E2:E2)" and ws["E7"].value == "=E6+0"
    assert o["A1"].value == "=0+M!E6" and o["A2"].value == "=SUM(0)"
    assert said("See it (row 11 of 'M').") == "See it (row 6 of 'M')."
