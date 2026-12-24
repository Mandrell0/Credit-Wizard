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
