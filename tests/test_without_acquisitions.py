"""Growth without acquisitions: read from the 10-Ks, shown, and what the projections start from."""
import copy

import pytest

from engine import build_excel as X
from engine import cost_build as C
from engine import documents as D
from engine import segment_build as B
from engine import segments as S
from test_build_excel import _mismatches
from test_volume_price import buses, ln

TEXT = "Net sales for EIG rose 5.6%. The net sales increase was due to a 6% increase from acquisitions, partially offset by a 1% organic sales decrease. "


def first(h, seg=0, **k):
    s = B.build(h, **k).segments[seg]
    return s, s.inputs[0]


def test_bought_growth_is_taken_out():
    plain, i0 = first(buses())
    s, i = first(buses(ln("Bus", "Acquisitions", "change", {2025: 6.0, 2024: 5.0}, "%")))
    assert B._cagr({y: i.own[y] for y in (2023, 2024, 2025)}) < B._cagr({y: i0.history[y] for y in (2023, 2024, 2025)}) - 0.02 and "without acquisitions" in i.why and "2024-2025" in i.why
    assert i.history == i0.history and s.revenue[2025] == plain.revenue[2025]
    row = next(r for r in s.rows if r.name == B.WITHOUT_DEALS)
    assert row.values[2025] == pytest.approx(1377125 / 1242885 - 1 - 0.06) and "10-K" in row.source and 2026 not in row.values
    assert not any(r.name == B.WITHOUT_DEALS for r in plain.rows)


def test_organic_growth_alone_is_enough():
    h = buses(ln("Bus", "Organic growth", "change", {2025: 2.0}, "%"), ln("Bus", "Currency", "change", {2025: 1.0}, "%"))
    b = B.bought_growth(h, "Bus")
    assert b.share[2025] == pytest.approx(1377125 / 1242885 - 1 - 0.03) and b.organic[2025] == pytest.approx(0.02)
    near = buses(ln("Bus", "Organic growth", "change", {2025: 11.0}, "%"))       # 10.8%, rounded: nothing was bought
    assert B.bought_growth(near, "Bus").share[2025] == 0 and not any(r.name == B.WITHOUT_DEALS for r in first(near)[0].rows)
    assert not B.bought_growth(h, "Parts").share


def test_a_volume_change_leaves_the_deals_in_the_price():
    vol, acq = ln("Bus", "Volume", "change", {2025: 2.0, 2024: 2.0}, "%"), ln("Bus", "Acquisitions", "change", {2025: 6.0, 2024: 6.0}, "%")
    a, b = first(buses(vol))[0].inputs, first(buses(vol, acq))[0].inputs
    assert a[0].values == b[0].values and b[1].values[2026] <= a[1].values[2026] and "without acquisitions" in b[1].why


@pytest.mark.parametrize("simple", [False, True])
def test_the_excel_and_downside_still_work(simple):
    h = buses(ln("Bus", "Acquisitions", "change", {2025: 6.0}, "%"))
    a = B.build(h, simple=simple)
    c = C.build(h, a, simple=simple)
    assert B.downside(copy.deepcopy(a)).total and not _mismatches(a, c, X.workbook(a, c, "Blue Bird"))[0]
    assert B.compute(a) and [r.name for r in a.segments[0].rows].count(B.WITHOUT_DEALS) == 1


def test_an_old_reading_is_offered_again_once():
    d = D.Document("10-K", "e" * 20, "10k", "2025-10-01", [D.Page(1, "Cover " * 20, ""), D.Page(2, TEXT * 2, TEXT * 2)], "test")
    old = {"rules": 3, "answer": {"items": [{"kind": "measure", "item": "Units"}]}}
    assert S.thin(old, d) and not S.thin({**old, "rules": S.RULES}, d) and 2 in S.relevant_pages(d)
    assert not S.thin({"rules": 3, "answer": {"items": [{"kind": "change", "item": "Organic growth"}]}}, d)
    answer = {"units": "millions", "years": [2025], "segments": ["EIG"], "items": [
        {"segment": "EIG", "item": "Organic growth", "kind": "change", "unit": "%", "values": {"2025": -1},
         "sources": [{"page": 2, "quote": "partially offset by a 1% organic sales decrease"}]}]}
    assert S.check_reading(answer, d).items[0].checked
