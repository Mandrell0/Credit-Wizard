"""Slides: the template's format is copied, and every section of the results can become a slide."""

import io

import pytest
from pptx import Presentation

from conftest import ROOT
from engine import slides as deck

TEMPLATE = ROOT / "templates" / "credit_slide_template.pptx"
PALETTE = {"red": ("#f5c6cb", "#721c24"), "green": ("#c3e6cb", "#155724")}
YEARS = ["2024A", "2025A", "LTM", "2026P", "2027P"]


def year_table(sheet, title, n_rows=3, colour="green"):
    return {"sheet": sheet, "title": title, "first": "", "columns": YEARS,
            "rows": [{"label": f"Line {i}", "formula": "", "cls": "total" if i == n_rows - 1 else "",
                      "cells": [{"text": f"${1000 + 10 * i + j:,}mm", "color": colour, "under": ""}
                                for j in range(len(YEARS))]} for i in range(n_rows)]}


def cards(sheet, title):
    return {"sheet": sheet, "title": title, "first": "", "columns": ["Value", "Note"],
            "rows": [{"label": "Today", "formula": "", "cls": "",
                      "cells": [{"text": "64.0%", "color": "", "under": ""},
                                {"text": "S&P grade '3'", "color": "", "under": ""}]}]}


TABLES = [cards("EBITDA", "EBITDA: issuer vs. CREDIT"),
          year_table("Base case", "Covenant test: Interest coverage ratio (from the revolver)"),
          year_table("Downside case", "Covenant test: Interest coverage ratio (from the revolver)", colour="red"),
          year_table("Company-wide", "Altman Z-score", 2),
          cards("Company-wide", "Recovery (S&P method)")]


@pytest.fixture(scope="module")
def template():
    if not TEMPLATE.exists():
        pytest.skip("CREDIT slide template not in the project")
    return TEMPLATE.read_bytes()


def titles(pptx_bytes):
    prs = Presentation(io.BytesIO(pptx_bytes))
    return prs, [next((sh.text_frame.text for sh in s.shapes if sh.name in ("Title", "Company")), "")
                 for s in prs.slides]


def test_the_credit_format_is_read(template):
    s = deck.read_template(template)
    assert s.accent.upper() == "861F41" and s.font == "Calibri" and s.title_size == 28
    kinds = [f[0] for f in s.frame]
    assert "picture" in kinds and kinds.count("shape") >= 2           # logo, top and bottom lines
    assert any("Table header" in x for x in s.found)


def test_base_and_downside_share_one_slide_line_by_line():
    secs = deck.sections(TABLES)
    cov = next(x for x in secs if x.title == "Covenant test: Interest coverage ratio")   # reference dropped
    assert cov.default and cov.subtitle == "Base case vs. Downside case"
    assert sum(x.title == cov.title for x in secs) == 1
    labels = [r["label"] for r in cov.tables[0]["rows"]]
    assert labels[:2] == ["Line 0 (base)", "Line 0 (downside)"] and len(labels) == 6


def test_other_scenario_sections_still_pick_the_first_scenario():
    tabs = [year_table("Base case", "Liquidity vs. maturities"), year_table("Downside case", "Liquidity vs. maturities")]
    base, down = deck.sections(tabs)
    assert base.default and not down.default and base.subtitle == "Base case"


def test_deck_in_the_template_format(template):
    style = deck.read_template(template)
    secs = deck.sections(TABLES)
    reqs = [deck.SlideRequest(None)] + [deck.SlideRequest(x, deck.FULL) for x in secs]
    out = deck.build_deck(template, style, reqs, PALETTE, "Acme Corp", "5.0% Notes due 2030", "November 2026")
    prs, t = titles(out)
    assert len(prs.slides) == 1 + len(secs)                          # the template's own slides are gone
    assert t[0] == "Acme Corp" and t[1] == "EBITDA: issuer vs. CREDIT"
    for slide in prs.slides:
        pics = [sh for sh in slide.shapes if sh.shape_type == 13]
        assert pics, "every slide carries the template's logo"
    z = prs.slides[t.index("Altman Z-score")]
    assert any(sh.has_chart for sh in z.shapes)                     # a real PowerPoint chart
    cov = prs.slides[t.index("Covenant test: Interest coverage ratio")]
    tbl = next(sh.table for sh in cov.shapes if sh.has_table)
    assert tbl.cell(0, 1).text == "2024A" and tbl.cell(1, 1).text == "$1,000mm"
    assert str(tbl.cell(0, 0).fill.fore_color.rgb).upper() == "861F41"          # header in the template colour
    assert str(tbl.cell(1, 1).fill.fore_color.rgb).upper() == "C3E6CB"          # green, as on screen
    pages = [next(sh.text_frame.text for sh in s.shapes if sh.name == "Page number") for s in list(prs.slides)[1:]]
    assert pages == [str(i) for i in range(2, len(prs.slides) + 1)]


def test_headings_only_keeps_the_names_and_the_main_number(template):
    style = deck.read_template(template)
    sec = next(x for x in deck.sections(TABLES) if x.title.startswith("Covenant"))
    out = deck.build_deck(template, style, [deck.SlideRequest(sec, deck.HEADINGS)], PALETTE, "Acme", "", "")
    prs, _ = titles(out)
    slide = prs.slides[0]
    assert not any(sh.has_table for sh in slide.shapes)
    text = next(sh.text_frame.text for sh in slide.shapes if sh.name == "Main points")
    assert "Line 0 (base): $1,002mm (LTM)" in text


def test_a_long_table_carries_on_to_a_second_slide(template):
    style = deck.read_template(template)
    long = deck.sections([year_table("Company-wide", "Liquidity vs. maturities", 40)])[0]
    out = deck.build_deck(template, style, [deck.SlideRequest(long)], PALETTE, "Acme", "", "")
    prs, t = titles(out)
    assert len(prs.slides) >= 2 and t[1] == "Liquidity vs. maturities (continued)"
    rows = sum(len(next(sh.table for sh in s.shapes if sh.has_table).rows) - 1 for s in prs.slides)
    assert rows == 40                                                # nothing lost, nothing repeated


def test_any_pptx_works_even_one_with_no_format():
    blank = io.BytesIO()
    Presentation().save(blank)
    data = blank.getvalue()
    style = deck.read_template(data)
    assert style.found and style.accent == deck.Style().accent        # falls back to the default colours
    sec = deck.sections(TABLES)[1]
    out = deck.build_deck(data, style, [deck.SlideRequest(None), deck.SlideRequest(sec)], PALETTE, "Acme",
                          "5% Notes", "Nov 2026")
    assert len(Presentation(io.BytesIO(out)).slides) == 2


def test_commentary_sits_beside_a_narrow_table(template):
    style = deck.read_template(template)
    notes = {"EBITDA | EBITDA: issuer vs. CREDIT": ["Ours is $70mm lower.", "Leverage 2.2x vs. 2.1x."]}
    secs = deck.sections(TABLES + [dict(year_table("EBITDA", "EBITDA: issuer vs. CREDIT", 4), columns=["A", "B"],
                                        first="Add-back")], notes)
    sec = secs[0]
    assert sec.commentary == notes["EBITDA | EBITDA: issuer vs. CREDIT"]
    for r in sec.tables[1]["rows"]:
        r["cells"] = r["cells"][:2]
    out = deck.build_deck(template, style, [deck.SlideRequest(sec)], PALETTE, "Acme", "", "")
    prs, _ = titles(out)
    assert len(prs.slides) == 1
    slide = prs.slides[0]
    box = next(sh for sh in slide.shapes if sh.name == "Commentary")
    tbl = next(sh for sh in slide.shapes if sh.has_table)
    assert "2.2x vs. 2.1x" in box.text_frame.text
    assert box.left > tbl.left + tbl.width                            # beside the table, not on top of it
    off = deck.build_deck(template, style, [deck.SlideRequest(sec, commentary=False)], PALETTE, "Acme", "", "")
    assert not any(sh.name == "Commentary" for sh in Presentation(io.BytesIO(off)).slides[0].shapes)


def test_commentary_under_headings_only_and_recommendation_on_the_title(template):
    style = deck.read_template(template)
    sec = next(x for x in deck.sections(TABLES, {"Company-wide | Altman Z-score": ["Score 4.79: grey zone."]})
               if x.title == "Altman Z-score")
    out = deck.build_deck(template, style, [deck.SlideRequest(None), deck.SlideRequest(sec, deck.HEADINGS)],
                          PALETTE, "Acme", "5% Notes", "Nov 2026")
    prs, _ = titles(out)
    shapes = {sh.name: sh for sh in prs.slides[1].shapes}
    assert shapes["Commentary"].top > shapes["Main points"].top
    rec = next(sh for sh in prs.slides[0].shapes if sh.name == "Recommendation")
    assert "BUY / HOLD / SELL" in rec.text_frame.text


def test_long_sections_fit_one_slide_and_slide_only_columns_drop():
    from pptx import Presentation as P
    style = deck.read_template(TEMPLATE.read_bytes()) if TEMPLATE.exists() else deck.Style()
    t = year_table("Company-wide", "New debt capacity", 12)
    t["slide_drop"] = ["2027P"]
    sec = deck.sections([t], {"Company-wide | New debt capacity": ["Capacity grows."]})[0]
    data = TEMPLATE.read_bytes()
    prs = P(io.BytesIO(deck.build_deck(data, style, [deck.SlideRequest(sec)], PALETTE, "Acme", "", "")))
    assert len(prs.slides) == 1                                        # table shrinks; commentary underneath
    tbl = next(sh.table for sh in prs.slides[0].shapes if sh.has_table)
    assert [tbl.cell(0, j).text for j in range(len(tbl.columns))][1:] == [c for c in YEARS if c != "2027P"]
    assert any(sh.name == "Commentary" for sh in prs.slides[0].shapes)


def test_terms_four_per_slide_with_their_own_commentary(template):
    style = deck.read_template(template)
    t = {"sheet": "Covenant terms", "title": "Covenant terms", "first": "Term", "rows_per_slide": 4,
         "columns": ["What it means for us", "Page and quote"], "slide_drop": ["Page and quote"],
         "rows": [{"label": f"Term {i}", "formula": "", "cls": "", "cells": [{"text": "Long text " * 12},
                                                                         {"text": "p.1"}]} for i in range(6)]}
    notes = {"Covenant terms | Covenant terms": {"per_row": [f"Point {i}" for i in range(6)]}}
    sec = deck.sections([t], notes)[0]
    prs = Presentation(io.BytesIO(deck.build_deck(template, style, [deck.SlideRequest(sec)], PALETTE, "A", "", "")))
    assert len(prs.slides) == 2
    first = prs.slides[0]
    tbl = next(sh.table for sh in first.shapes if sh.has_table)
    assert len(tbl.rows) == 5 and len(tbl.columns) == 2                # 4 terms, no page and quote
    box = next(sh for sh in first.shapes if sh.name == "Commentary").text_frame.text
    assert "Point 3" in box and "Point 4" not in box
