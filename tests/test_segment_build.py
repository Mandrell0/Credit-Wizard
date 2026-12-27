"""Milestone 10 step c: the segment analysis (revenue) with the app's projections, from history and guidance."""
import json
from pathlib import Path

import pytest

from engine import documents as D
from engine import guidance as G
from engine import segment_build as B
from engine import segments as S

ROOT = Path(__file__).resolve().parent.parent / "fixtures"


def xpo_history():
    rds = []
    for f in sorted((ROOT / "segments" / "docs").glob("*.json")):
        d = D.load(ROOT / "segments" / "docs", f.stem)
        rds.append(S.check_reading(json.loads((ROOT / "segments" / f"{Path(d.name).stem}.json").read_text("utf-8")), d))
    return S.combine(rds)


def xpo_guides():
    lists = []
    for f in sorted((ROOT / "guidance" / "docs").glob("*.json")):
        d = D.load(ROOT / "guidance" / "docs", f.stem)
        lists.append(G.check_reading(json.loads((ROOT / "guidance" / f"{Path(d.name).stem}.json").read_text("utf-8")),
                                     d))
    return G.combine(lists)


def seg(a, name):
    return next(s for s in a.segments if s.name == name)


def row(s, name):
    return next(r for r in s.rows if r.name == name)


def test_xpo_ltl_is_built_from_volume_times_price():
    a = B.build(xpo_history())
    ltl = seg(a, "North American LTL")
    assert ltl.method == "volume x price"
    names = [r.name for r in ltl.rows]
    assert names[:3] == ["Shipments per day", "Average weight per shipment", "Pounds per day (thousands)"]
    assert "Working days" in names and "Fuel surcharge revenue" in names
    days = row(ltl, "Working days").values
    assert all(240 < days[y] < 250 for y in (2021, 2023, 2024, 2025))           # worked out from the 10-K
    rev = row(ltl, "North American LTL revenue").values
    assert [rev[y] for y in a.actual] == [4125, 4645, 4671, 4899, 4832]         # the actual years are the 10-K's
    assert a.projected == [2026, 2027, 2028, 2029, 2030]


def test_without_guidance_projections_follow_the_history():
    a = B.build(xpo_history())
    ltl = seg(a, "North American LTL")
    ship = next(i for i in ltl.inputs if i.name == "Shipments per day")
    assert ship.values[2026] == pytest.approx((49420 / 50392) ** 0.25 - 1)
    assert "average growth 2021-2025" in ship.why
    days = next(i for i in ltl.inputs if i.name == "Working days")
    assert days.worked_out and days.mode == B.LEVEL
    fuel = next(i for i in ltl.inputs if "Fuel surcharge" in i.name)
    assert fuel.values[2026] == pytest.approx(731 / (4832 - 731))


def test_guidance_moves_shipments_to_the_low_end_of_the_guided_range():
    a = B.build(xpo_history(), xpo_guides())
    ltl = seg(a, "North American LTL")
    rev = ltl.revenue
    assert ((rev[2027] / rev[2021]) ** (1 / 6) - 1) * 100 == pytest.approx(6.0, abs=0.01)
    ship = next(i for i in ltl.inputs if i.name == "Shipments per day")
    assert ship.values[2026] > 0.05 and ship.values[2028] < 0                    # later years go back to history
    assert "low end" in ship.why and "Revenue CAGR of 6% to 8%" in ship.why
    weight = next(i for i in ltl.inputs if i.name == "Average weight per shipment")
    assert "guidance" not in weight.why                                           # only the count is moved


def test_europe_grows_by_country_and_the_total_adds_up():
    a = B.build(xpo_history())
    eu = seg(a, "European Transportation")
    assert eu.method == "growth" and [i.name for i in eu.inputs][:2] == ["France", "United Kingdom"]
    assert eu.revenue[2025] == 3324
    assert a.total[2025] == 8157 and a.other[2025] == 1 and a.other[2026] == 0     # rounding only
    assert a.total[2026] == pytest.approx(seg(a, "North American LTL").revenue[2026] + eu.revenue[2026])


def test_changing_an_input_changes_the_projections_only():
    a = B.build(xpo_history())
    before = dict(seg(a, "European Transportation").revenue)
    B.compute(a, {"European Transportation|Revenue: France": {2026: 0.10}})
    after = seg(a, "European Transportation").revenue
    assert after[2025] == before[2025] and after[2026] == pytest.approx(before[2026] + 1305 * (0.10 + 0.0092), 0.01)
    B.compute(a)
    assert seg(a, "European Transportation").revenue[2026] == pytest.approx(before[2026])


def basin_history():
    """An oil and gas segment like SM Energy's: oil and gas revenue, each production x realized price."""
    L = S.Line
    yrs = (2023, 2024, 2025)
    oil_p, oil_px = (100.0, 110.0, 120.0), (78.0, 75.0, 66.0)
    gas_p, gas_px = (300.0, 320.0, 330.0), (2.5, 2.1, 3.0)
    oil = [p * 365 * x / 1000 for p, x in zip(oil_p, oil_px)]
    gas = [p * 365 * x / 1000 for p, x in zip(gas_p, gas_px)]
    lines = [L("Midland Basin", "Revenue", "revenue", "$ millions", {y: o + g for y, o, g in zip(yrs, oil, gas)}),
             L("Midland Basin", "Revenue: Oil", "revenue_part", "$ millions", dict(zip(yrs, oil))),
             L("Midland Basin", "Revenue: Natural gas", "revenue_part", "$ millions", dict(zip(yrs, gas))),
             L("Midland Basin", "Oil production (MBbl/d)", "measure", "MBbl/d", dict(zip(yrs, oil_p))),
             L("Midland Basin", "Realized oil price ($/Bbl)", "measure", "$/Bbl", dict(zip(yrs, oil_px))),
             L("Midland Basin", "Gas production (MMcf/d)", "measure", "MMcf/d", dict(zip(yrs, gas_p))),
             L("Midland Basin", "Realized gas price ($/Mcf)", "measure", "$/Mcf", dict(zip(yrs, gas_px)))]
    return S.History("SM", "millions of US dollars", list(yrs), ["Midland Basin"], lines)


def test_an_oil_and_gas_segment_is_built_product_by_product():
    a = B.build(basin_history())
    s = seg(a, "Midland Basin")
    assert s.method == "volume x price"
    names = [r.name for r in s.rows]
    for n in ("Oil production (MBbl/d)", "Realized oil price ($/Bbl)", "Gas production (MMcf/d)",
              "Realized gas price ($/Mcf)", "Oil revenue", "Natural gas revenue", "Midland Basin revenue"):
        assert n in names, n
    days = [i for i in s.inputs if i.name.startswith("Days a year")]
    assert len(days) == 2 and all(i.values[2026] == pytest.approx(365) for i in days)
    oil = row(s, "Oil revenue").values
    assert oil[2026] == pytest.approx(oil[2025] * (120 / 100) ** 0.5 * (66 / 78) ** 0.5)


def test_the_downside_follows_the_worst_year_in_the_10ks():
    a = B.build(xpo_history(), xpo_guides())
    d = B.downside(a)
    ltl = seg(d, "North American LTL")
    ships = next(i for i in ltl.inputs if i.name == "Shipments per day")
    worst = 49420 / 51508 - 1                                       # 2025, the worst year in the 10-Ks
    assert ships.values[2026] == next(i for i in seg(a, ltl.name).inputs if i.name == "Shipments per day").values[2026]
    assert [round(ships.values[y], 6) for y in (2027, 2028, 2029)] == [round(worst * k, 6) for k in B.RECESSION]
    price = next(i for i in ltl.inputs if "hundredweight" in i.name)
    assert 0 < price.values[2028] < price.values[2027] < price.history[2025] / price.history[2024] - 1
    assert d.total[2026] == a.total[2026] and d.total[2028] < a.total[2028] * 0.9
    uk = next(i for i in seg(d, "European Transportation").inputs if i.name == "United Kingdom")
    assert uk.values[2027] == B.MIN_FALL * B.RECESSION[0]           # never fell 1% in the 10-Ks
    assert "never fell more than 1%" in uk.reasons[2027]
    years = [ys for ys, _, _ in B.explain(ships)]
    assert years == ["2026", "2027", "2028", "2029", "2030"]


def test_the_simple_revenue_build_keeps_volume_times_price_with_fewer_inputs():
    a = B.build(xpo_history(), xpo_guides(), simple=True)
    ltl = seg(a, "North American LTL")
    assert ltl.method == "volume x price"
    names = [i.name for i in ltl.inputs]
    assert "Pounds per day (thousands)" in names and "Shipments per day" not in names
    eu = seg(a, "European Transportation")
    assert eu.method == "growth" and len(eu.inputs) == 3            # its three countries, not one rate for all
    full = B.build(xpo_history(), xpo_guides())
    assert all(abs(a.total[y] - full.total[y]) < 1e-6 for y in a.actual)
