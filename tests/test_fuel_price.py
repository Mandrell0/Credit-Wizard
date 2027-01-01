"""Fuel costs and the fuel surcharge follow the price of fuel; overhead with no volume has a fixed and a variable part."""
import copy

import pytest

from engine import build_excel, cost_build as C, fuel_price as F, segment_build as B
from test_build_excel import _mismatches
from test_cost_build import row, seg
from test_cost_schedules import FUEL, LTL, methods
from test_segment_build import xpo_history

DIESEL = F.Price("GASDESW", F.SERIES["GASDESW"], {2021: 3.281, 2022: 4.998, 2023: 4.214, 2024: 3.761, 2025: 3.662, 2026: 5.19}, 4.49, "2026-12-28")


def priced(built=()):
    h = xpo_history()
    h.fuel_price = copy.deepcopy(DIESEL)
    a = B.build(h)
    return h, a, C.build(h, a, built=built)


def test_no_price_changes_nothing():
    h, g = xpo_history(), xpo_history()
    g.fuel_price = None
    x, y = C.build(h, B.build(h), built=()), C.build(g, B.build(g), built=())
    assert x.total("Adjusted EBITDA") == y.total("Adjusted EBITDA") and methods(seg(x, LTL))[FUEL] == "share"


def test_fuel_is_volume_times_price_as_in_the_xpo_model():
    _, a, c = priced()
    s = seg(c, LTL)
    assert methods(s)[FUEL] == "fuel"
    fuel, rest = row(s, f"{FUEL}: fuel (estimate)").values, row(s, f"{FUEL}: other than fuel").values
    vol = row(s, C.VOLUME_ROW).values
    assert fuel[2025] == pytest.approx(0.4 * s.costs[FUEL][2025] * -1)
    for y in c.projected:
        assert fuel[y] / fuel[y - 1] == pytest.approx(vol[y] / vol[y - 1] * DIESEL.at(y) / DIESEL.at(y - 1))
        assert rest[y] / s.revenue[y] == pytest.approx(rest[2025] / s.revenue[2025])
        assert s.costs[FUEL][y] == pytest.approx(-fuel[y] - rest[y])
    assert DIESEL.at(2030) == 4.49
    assert FUEL not in s.plan["optional"]                                    # always built: no button for it


def test_the_surcharge_moves_with_the_same_price_near_the_xpo_models_own():
    _, a, _ = priced()
    i = next(i for s in a.segments for i in s.inputs if "surcharge" in i.name and "as a share" in i.name)
    assert i.values[2026] == pytest.approx(i.history[2025] * 5.19 / 3.662)
    assert 0.24 < i.values[2026] < 0.28                                      # the team's model has 27.3%
    past = [i.history[y] / DIESEL.past[y] for y in i.history if y in DIESEL.past]
    assert len(past) >= 3
    assert max(past) / min(past) < 1.16                                      # the rule held in every past year


@pytest.mark.parametrize("item,alone", [("Aircraft fuel and related taxes", True), ("Fuel expense", True), ("Fuel", True), (FUEL, False),
                                        ("Fuel and utilities", False), ("Fuel surcharge revenue", False)])
def test_which_lines_are_fuel_only(item, alone):
    assert F.fuel_only(item) == alone


def test_only_fuel_with_a_price_of_its_own():
    h = xpo_history()
    assert F.which(h) == "GASDESW"
    for x in h.lines:
        x.segment, x.item = "Power", x.item.replace("surcharge", "").replace("LTL", "").replace("ransportation", "")
    h.company = "A utility"
    assert F.which(h) is None


def test_a_year_under_way_takes_the_latest_price_for_its_rest():
    p = F.from_weeks("GASDESW", {**{f"2025-{m:02d}-{d:02d}": 3.0 for m in range(1, 13) for d in (1, 8, 15)}, "2026-07-02": 5.0, "2026-01-05": 4.0})
    assert p.past[2025] == 3.0 and p.past[2026] == pytest.approx(183 / 365 * 4.5 + 182 / 365 * 5.0, abs=1e-3)
    assert p.at(2029) == 5.0 and p.at(2020) is None


@pytest.mark.parametrize("downside", [False, True])
def test_excel_and_the_hovers_agree(downside):
    from engine import cell_math
    eu = "European Transportation"
    line = next(x.item for x in xpo_history().lines if x.segment == eu and x.kind == "cost" and C.OVERHEAD.search(x.item) and not C.SALARIES.search(x.item))
    _, a, c = priced((f"{eu}|{line}",))
    if downside:
        a = B.downside(a)
        c = C.compute(C.downside(c, a), a)
    s = seg(c, eu)
    assert methods(s)[line] == "split"
    bad, n = _mismatches(a, c, build_excel.workbook(a, c, "XPO"))
    assert n > 100 and not bad, bad[:5]
    got = cell_math.Table(c, s, {}, a).explain(row(s, line), 2027)
    assert got.steps and got.value() == pytest.approx(row(s, line).values[2027])


def test_overhead_without_a_volume_is_half_fixed():
    eu = "European Transportation"
    line = next(x.item for x in xpo_history().lines if x.segment == eu and x.kind == "cost" and C.OVERHEAD.search(x.item) and not C.SALARIES.search(x.item))
    _, a, c = priced((f"{eu}|{line}",))
    s, held = seg(c, eu), seg(priced()[2], eu)
    assert methods(held)[line] == "share" and held.plan["optional"][line]                # offered, not built by itself
    v, r = s.costs[line], s.revenue
    for y in c.projected:
        assert v[y] / v[y - 1] == pytest.approx(0.5 * 1.03 + 0.5 * r[y] / r[y - 1])


def test_a_business_bought_is_counted_once():
    _, a, c = priced()
    before = dict(seg(c, LTL).costs[FUEL])
    s = next(x for x in a.segments if x.name == LTL)
    s.revenue = {y: v * (1.1 if y > 2025 else 1) for y, v in s.revenue.items()}
    s.deal_share = {y: 1.1 for y in c.projected}
    C.compute(c, a)
    assert seg(c, LTL).costs[FUEL][2027] == pytest.approx(1.1 * before[2027])


def test_the_method_guide_covers_every_method():
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / "MODEL_CHECKLIST.md").read_text(encoding="utf-8").split("## 3.")[1]
    assert not [m for m in C.METHODS if m != "ended" and f"`{m}`" not in text]
    _, _, c = priced()
    assert {m for s in c.segments for _, m in s.lines} <= set(C.METHODS)
    assert "volume × fuel price" in seg(c, LTL).how
