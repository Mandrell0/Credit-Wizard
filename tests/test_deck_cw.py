"""The Credit Wizard slides in CREDIT's two formats (Milestone 11 step 2): every result section becomes slides made
from the format's own slides, with the tables filled in, nothing off the slide or over the footer, commentary beside
or under the numbers, long tables carried onto "(continued)" slides, and the Revenue and Cost builds as sections."""

import io
import json
from pathlib import Path

import pytest
from pptx import Presentation

from engine import deck_cw
from engine import slides as old

ROOT = Path(__file__).resolve().parents[1]
PALETTE = {"red": ("#f5c6cb", "#721c24"), "yellow": ("#ffeeba", "#6b5200"), "green": ("#c3e6cb", "#155724"),
           "grey": ("#c6cacf", "#2b2f33"), "n.a.": ("#e2e3e5", "#383d41")}
NS_C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


def export_sections() -> list:
    d = json.loads((ROOT / "fixtures" / "xpo_export.json").read_text(encoding="utf-8"))
    return old.sections(d["tables"], d["notes"], d["charts"])


def requests(secs: list) -> list:
    return [old.SlideRequest(None, old.FULL, False)] + [
        old.SlideRequest(s, old.FULL, bool(s.commentary or s.row_commentary)) for s in secs if s.default]


def make(fmt: str, reqs: list, report: list = None) -> Presentation:
    data = deck_cw.build(fmt, reqs, PALETTE, "XPO, Inc.", "7.125% Senior Notes due 2031", "December 2026",
                         report=report)
    return Presentation(io.BytesIO(data))


def named(slide, name: str) -> list:
    return [sh for sh in slide.shapes if sh.name == name]


def title_of(slide) -> str:
    t = named(slide, "Title")
    return t[0].text_frame.text if t else ""


def inches(sh) -> tuple:
    return sh.left / 914400, sh.top / 914400, sh.width / 914400, sh.height / 914400


@pytest.fixture(scope="module")
def secs():
    return export_sections()


@pytest.fixture(scope="module", params=["1", "2"])
def deck(request, secs):
    report, progress = [], []
    reqs = requests(secs)
    data = deck_cw.build(request.param, reqs, PALETTE, "XPO, Inc.", "7.125% Senior Notes due 2031",
                         "December 2026", progress=lambda done, total: progress.append((done, total)),
                         report=report)
    return request.param, Presentation(io.BytesIO(data)), report, progress, reqs


def test_every_section_becomes_its_slides_and_nothing_runs_off(deck):
    fmt, prs, report, progress, reqs = deck
    titles = [title_of(s) for s in prs.slides]
    for r in reqs[1:]:
        assert any(t == r.section.title or t.startswith(r.section.title + " (continued)") or
                   t == r.section.title + ": commentary" for t in titles), r.section.title
    assert len(prs.slides) >= len(reqs)
    assert deck_cw.check(prs) == []
    assert report[0].endswith(("(the XPO deck).", "(the SM Energy deck).")) and "Nothing runs off" in report[1]
    assert progress and progress[-1][0] == progress[-1][1]                  # the wheel reaches the end
    assert 2 <= deck_cw.estimate_seconds(reqs) <= 10


def test_the_tables_are_filled_with_the_results(deck, secs):
    fmt, prs, *_ = deck
    z = next(s for s in secs if s.title.startswith("Altman"))
    slide = next(s for s in prs.slides if title_of(s).startswith("Altman"))
    table = next(sh.table for sh in slide.shapes if sh.has_table)
    got = [[c.text for c in r.cells] for r in table.rows]
    want = z.tables[0]
    assert got[0][1:] == [str(c) for c in want["columns"]]
    assert [r[0] for r in got[1:]] == [r["label"] for r in want["rows"]]
    assert [r[1:] for r in got[1:]] == [[c["text"] for c in r["cells"]] for r in want["rows"]]
    italics = [r for row in table.rows for c in row.cells for p in c.text_frame.paragraphs for r in p.runs
               if r.font.italic]
    assert not italics


def test_the_title_slide_leaves_the_team_s_parts_to_fill_in(deck):
    fmt, prs, *_ = deck
    text = " ".join(sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame)
    assert "XPO, Inc." in text and "7.125% Senior Notes due 2031" in text and "December 2026" in text
    assert "Recommendation: [fill in]" in text and "Deal Team: [fill in]" in text
    assert "Paste the company logo here" in text


def test_charts_show_the_new_numbers_on_their_own_scale(deck):
    fmt, prs, *_ = deck
    slide = next(s for s in prs.slides if title_of(s).startswith("Altman"))
    chart = next(sh.chart for sh in slide.shapes if sh.has_chart)
    xml = chart._chartSpace
    assert not xml.findall(f".//{NS_C}dLbls") and not xml.findall(f".//{NS_C}majorUnit")
    for scaling in xml.iter(f"{NS_C}scaling"):
        assert scaling.find(f"{NS_C}max") is None and scaling.find(f"{NS_C}min") is None
    series = chart.plots[0].series
    assert [s.name for s in series] == ["Base case", "Downside case"]
    assert xml.find(f".//{NS_C}legend") is not None                         # two lines: a legend
    assert round(list(series[0].values)[0], 2) == 3.94


def test_commentary_sits_beside_narrow_tables_and_under_wide_ones(deck):
    fmt, prs, *_ = deck
    cov = next(s for s in prs.slides if title_of(s) == "Covenants: key findings")
    table = next(sh for sh in cov.shapes if sh.has_table)
    notes = named(cov, "Commentary")
    assert notes and all(inches(n)[0] > sum(inches(table)[::2]) for n in notes)      # to the right
    fcf = next(s for s in prs.slides if title_of(s) == "Free cash flow")
    table = next(sh for sh in fcf.shapes if sh.has_table)
    notes = named(fcf, "Commentary")
    assert notes and all(inches(n)[1] >= inches(table)[1] + inches(table)[3] for n in notes)   # underneath


@pytest.mark.parametrize("fmt", ["1", "2"])
def test_a_long_table_carries_on_with_its_headings(fmt):
    rows = [{"label": f"Line {i}", "formula": "", "cls": "", "cells": [{"text": f"{i * 10:,}", "color": "",
                                                                         "under": ""} for _ in range(5)]}
            for i in range(1, 46)]
    table = {"sheet": "Test", "title": "A long table", "first": "($mm)", "columns": ["2021", "2022", "2023", "2024", "2025"],
             "rows": rows}
    sec = old.Section("t|long", "A long table", "A long table", "", [table],
                      commentary=["First point: something", "Second point: something else"])
    prs = make(fmt, [old.SlideRequest(sec, old.FULL, True)])
    titles = [title_of(s) for s in prs.slides]
    assert titles[0] == "A long table" and any(t == "A long table (continued)" for t in titles[1:])
    labels = []
    for s in prs.slides:
        for sh in s.shapes:
            if sh.has_table:
                assert sh.table.rows[0].cells[1].text == "2021"               # the headings on every slide
                labels += [r.cells[0].text for r in list(sh.table.rows)[1:]]
    assert labels == [f"Line {i}" for i in range(1, 46)]                     # every row once, in order
    notes = " ".join(sh.text_frame.text for s in prs.slides for sh in named(s, "Commentary"))
    assert "First point" in notes and "Second point" in notes
    assert deck_cw.check(prs) == []


# ------------------------------------------------------------------------------------------------ the builds

@pytest.fixture(scope="module")
def builds():
    from engine import cost_build as cb
    from engine import documents as D
    from engine import guidance as G
    from engine import segment_build as sb
    from engine import segments as segs

    def sample(folder):
        for p in sorted((ROOT / "fixtures" / folder / "docs").glob("*.json")):
            d = D.load(ROOT / "fixtures" / folder / "docs", p.stem)
            yield d, json.loads((ROOT / "fixtures" / folder / f"{Path(d.name).stem}.json").read_text(
                encoding="utf-8"))
    h = segs.combine([segs.check_reading(r, d) for d, r in sample("segments")])
    guides = [g for g in G.combine([G.check_reading(r, d) for d, r in sample("guidance")]) if g.checked]
    out = {}
    for case in ("base", "downside"):                   # as the app's build tabs make them
        a = sb.build(h, guides)
        c = cb.build(h, a, guides)
        if case == "downside":
            a, c = sb.downside(a), cb.downside(c, sb.downside(a))
        sb.compute(a, {})
        cb.compute(c, a, {})
        out[case] = (a, c)
    return out


def test_the_revenue_and_cost_builds_become_sections(builds):
    a, c = builds["base"]
    secs = deck_cw.segment_sections(a, c)
    names = [s.name for s in secs]
    assert names[0] == "Revenue Build: All Segments"
    assert "Revenue Build: North American LTL" in names and "Cost Build: All Segments" in names
    whole = secs[0].tables[0]
    assert whole["columns"] == [str(y) for y in a.actual] + [f"{y}E" for y in a.projected]
    total = next(r for r in whole["rows"] if r["label"] == "Total revenue")
    assert total["cls"] == "total"
    last = a.projected[-1]
    assert total["cells"][-1]["text"] == f"{a.total[last]:,.0f}"
    ltl = next(s for s in secs if s.name == "Revenue Build: North American LTL")
    assert ltl.default and ltl.commentary and all(":" in x for x in ltl.commentary)   # "Input: value. Why"
    assert not next(s for s in secs if s.name == "Cost Build: North American LTL").default   # there to tick
    down = deck_cw.segment_sections(*builds["downside"], case="downside")
    assert all(not s.default and s.title.endswith("(downside)") for s in down)


@pytest.mark.parametrize("fmt", ["1", "2"])
def test_the_build_slides_fit_in_both_formats(builds, fmt):
    a, c = builds["base"]
    secs = deck_cw.segment_sections(a, c)
    prs = make(fmt, [old.SlideRequest(s, old.FULL, True) for s in secs])
    titles = [title_of(s) for s in prs.slides]
    assert titles[0] == "Revenue Build: All Segments"
    assert deck_cw.check(prs) == []
    table = next(sh.table for sh in prs.slides[0].shapes if sh.has_table)
    assert list(table.rows[0].cells)[-1].text == f"{a.projected[-1]}E"
