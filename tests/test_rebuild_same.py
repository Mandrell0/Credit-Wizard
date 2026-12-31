"""The build tabs of a whole-company model start from the export's own numbers, so building again changes nothing."""
import copy

import pytest

from engine import auto_builds as AB, cost_build as C, debt_stack as ds, fred, model_fit as mf, price_index, sec_statements as ss, segment_build as B
from engine import statements as T, whole_company as W
from test_model_fit import PAGES, _gather


@pytest.fixture(scope="module")
def xpo():
    b, *_ = _gather(False)
    before = copy.deepcopy(b)
    got = ss.annual(1166003, b.years, fetch=False, cache=PAGES)
    f = mf.build(b, got, T.layout(got.statements, None), None, None, stack=ds.read(1166003, fetch=False, cache=PAGES))
    app = AB.make(before, got, f)
    h = W.history(got.statements, b.company, W.embedded_depreciation(b.cik, got.statements))
    return b, app, h


def _priced(h):
    h = copy.deepcopy(h)
    late = price_index.missing(h, "Trucking")
    obs = {f"{y}-{m:02d}-01": 100.0 * 1.03 ** (y - 2018) for y in range(2018, 2027) for m in range(1, 13)}
    price_index.attach(h, "Trucking", {s: fred.Series(s, "Price index", "", "", obs) for s in late})
    return h


@pytest.mark.parametrize("priced", [False, True])
def test_the_tabs_start_from_the_exports_own_numbers(xpo, priced):
    b, app, h = xpo
    h = _priced(h) if priced else copy.deepcopy(h)
    a = B.build(h)
    if priced and all(s.method == "growth" for s in a.segments):
        pytest.skip("no price index for this line")
    price = [dict(i.values) for s in a.segments for i in s.inputs if "price" in i.name.lower()]
    assert AB.follow_revenue(a, app)
    for y in a.projected:
        assert a.total[y] / a.total[y - 1] == pytest.approx(app[0].total[y] / app[0].total[y - 1], abs=1e-5)
    assert price == [dict(i.values) for s in a.segments for i in s.inputs if "price" in i.name.lower()]      # the volume takes it
    c = C.build(h, a)
    AB.move_costs(c, AB.cost_moves(a, c, app))
    C.compute(c, a)
    mine, theirs = c.total("Adjusted EBITDA"), app[1].total("Adjusted EBITDA")
    for y in c.projected:
        assert mine[y] / a.total[y] == pytest.approx(theirs[y] / app[0].total[y], abs=5e-4)


def test_guidance_and_another_year_are_left_alone(xpo):
    from types import SimpleNamespace as N
    b, app, h = xpo
    a = B.build(copy.deepcopy(h))
    was = dict(a.total)
    assert not AB.follow_revenue(a, app, [N(metric="revenue_growth")]) and a.total == was
    assert not AB.follow_revenue(a, None) and a.total == was
    a.actual = a.actual[:-1]
    assert not AB.follow_revenue(a, app)
