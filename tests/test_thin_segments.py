"""The revenue and cost builds on 10-K readings with holes in them: a message or a build, never a crash."""
import copy
import io
import json
from pathlib import Path

import openpyxl
import pytest

from engine import cost_build, documents, questionnaire, segment_build, segments

FOLDER = Path(__file__).resolve().parents[1] / "fixtures" / "segments"


@pytest.fixture(scope="module")
def readings():
    out = []
    for p in sorted((FOLDER / "docs").glob("*.json")):
        d = documents.load(p.parent, p.stem)
        r = FOLDER / f"{Path(d.name).stem}.json"
        if r.exists():
            out.append(segments.check_reading(json.loads(r.read_text(encoding="utf-8")), d))
    assert len(out) == 2
    return out


def history(readings, change):
    rs = copy.deepcopy(readings)
    for r in rs:
        r.items = [i for i in r.items if change(i) is not False]
    return segments.combine(rs)


def names(readings):
    return list(dict.fromkeys(i.segment for i in readings[0].items
                              if i.kind == "revenue" and i.segment not in ("Total", "Corporate")))


def unchecked(i):
    i.checked = False


@pytest.mark.parametrize("change", [
    unchecked, lambda i: i.kind in segments.STATEMENT_KINDS, lambda i: i.kind != "revenue",
    lambda i: i.segment == "Total"])
def test_no_checked_segment_revenue_is_not_buildable(readings, change):
    h = history(readings, change)
    assert not segment_build.buildable(h)
    with pytest.raises(ValueError):
        segment_build.build(h)


def built(h):
    a = segment_build.build(h, [])
    c = cost_build.build(h, a, [])
    da = segment_build.downside(a)
    assert questionnaire.questions(a, c, [], da, cost_build.downside(c, da), events=[])
    return a


def test_a_segment_no_longer_reported_is_shown_but_not_projected(readings):
    gone = names(readings)[0]

    def change(i):
        if i.segment == gone:
            i.values = {y: v for y, v in i.values.items() if y < 2025}
    a = built(history(readings, change))
    s = next(x for x in a.segments if x.name == gone)
    assert "not projected" in s.how and a.total[2030] > 0
    assert not any(s.revenue.get(y) for y in a.projected)
    from engine import build_excel
    from xl_eval import Sheets
    h = history(readings, change)
    data = build_excel.workbook(a, cost_build.build(h, a, []), "XPO")
    wb = openpyxl.load_workbook(io.BytesIO(data))
    sheets = Sheets(data)
    for ws in wb:
        for r in ws.iter_rows():
            for c in r:
                if isinstance(c.value, str) and c.value.startswith("="):
                    sheets.value(ws.title, c.coordinate)            # a division by an empty cell would stop here


def test_a_measure_missing_the_last_year_is_not_used_for_volume_times_price(readings):
    def change(i):
        if i.kind == "measure":
            i.values = {y: v for y, v in i.values.items() if y < 2025}
    a = built(history(readings, change))
    assert all(s.method == "growth" for s in a.segments) and a.total[2030] > a.total[2025]


def test_only_the_total_in_the_last_year_starts_the_projections_a_year_earlier(readings):
    def change(i):
        if i.segment != "Total" and i.kind not in segments.STATEMENT_KINDS:
            i.values = {y: v for y, v in i.values.items() if y < 2025}
    a = built(history(readings, change))
    assert a.actual[-1] == 2024 and a.projected[0] == 2025 and any("stop at 2024" in n for n in a.notes)


def test_segments_with_no_revenue_in_the_last_year_leave_the_rest_at_its_level(readings):
    def change(i):
        if i.kind == "revenue" and i.segment != "Total":
            i.values = {y: 0.0 if y == 2025 else v for y, v in i.values.items()}
    a = built(history(readings, change))
    assert a.other_share is None and a.total[2025] > 0 and all(a.other[y] == a.other[2025] for y in a.projected)
    assert any("held at its 2025 level" in n for n in a.notes)


@pytest.mark.parametrize("year", [2023, 2024, 2025])
def test_a_year_with_no_salary_cost_gives_no_growth_rate(readings, year):
    def change(i):
        if i.kind == "cost" and "Salaries" in i.item and i.segment == "North American LTL":
            i.values = {y: 0.0 if y == year else v for y, v in i.values.items()}
    h = history(readings, change)
    c = cost_build.build(h, segment_build.build(h, []), [])
    wage = next(i for s in c.segments if s.name == "North American LTL" for i in s.inputs if i.name == "Wage inflation")
    assert all(-0.5 < g < 0.5 for g in [*wage.values.values(), *wage.history.values()])


def test_a_segment_listed_with_no_revenue_figures_is_left_without_a_projection(readings):
    h = history(readings, lambda i: True)
    for x in h.lines:
        if x.segment == "European Transportation":
            x.values = {} if x.kind == "revenue" else x.values
    a = segment_build.build(h, [])
    assert not next(s for s in a.segments if s.name == "European Transportation").revenue and a.total[2030] > 0
