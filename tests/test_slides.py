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
    assert not cov.default and cov.subtitle == "Base case vs. Downside case"     # unticked: on the tests slide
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


# ---------------------------------------------------------------- other decks: theme, dark backgrounds, title slide

from pptx.dml.color import RGBColor                                   # noqa: E402
from pptx.util import Inches, Pt                                      # noqa: E402

from engine import deck_look as look                                  # noqa: E402


def dark_deck() -> bytes:
    """A deck with a navy background on every slide and white titles."""
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    for i, t in enumerate(["Navy Corp", "Overview", "Leverage"]):
        sl = prs.slides.add_slide(prs.slide_layouts[0 if i == 0 else 5])
        sl.background.fill.solid()
        sl.background.fill.fore_color.rgb = RGBColor(0x10, 0x1B, 0x33)
        sl.shapes.title.text = t
        sl.shapes.title.text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def test_contrast_rule():
    assert look.readable("FFFFFF", "FFFFFF") != "FFFFFF"                      # white on white is changed...
    assert look.contrast(look.readable("FFFFFF", "FFFFFF"), "FFFFFF") >= 4.5   # ...to something that reads
    assert look.contrast(look.readable("262626", "101B33"), "101B33") >= 4.5   # dark text on navy is lightened
    assert look.readable("262626", "FFFFFF") == "262626"                      # already fine: left alone
    assert look.is_dark("101B33") and not look.is_dark("F2F2F2")


def test_a_dark_deck_gets_light_text_everywhere():
    data = dark_deck()
    style = deck.read_template(data)
    assert style.background == "101B33" and look.is_dark(style.background)
    secs = deck.sections(TABLES, {"EBITDA | EBITDA: issuer vs. CREDIT": ["Ours is lower."]})
    report = []
    out = deck.build_deck(data, style, [deck.SlideRequest(None)] + [deck.SlideRequest(x) for x in secs], PALETTE,
                          "Acme Corp", "5.0% Notes due 2030", "November 2026", report)
    prs = Presentation(io.BytesIO(out))
    theme = look.read_theme(prs)
    checked = 0
    for slide in prs.slides:
        shapes = list(slide.shapes)
        for sh in shapes:
            cells = [(c, c._tc) for row in sh.table.rows for c in row.cells] if sh.has_table else \
                [(sh, sh.text_frame._txBody)] if sh.has_text_frame else []
            for owner, el in cells:
                behind = deck._fill_rgb(owner) or (deck._behind(sh, shapes, style) if not sh.has_table
                                                   else style.background)
                for r in el.iter(deck.qn("a:r")):
                    if not (r.findtext(deck.qn("a:t")) or "").strip():
                        continue
                    fg = deck._explicit(r.find(deck.qn("a:rPr"))) or \
                        look.run_style(r, r.getparent(), sh._element, slide, prs, theme)["colour"]
                    assert look.contrast(fg, behind) >= 3.0, (sh.name, r.findtext(deck.qn("a:t")), fg, behind)
                    checked += 1
    assert checked > 40
    assert report[0].startswith("Checked") and any("Nothing runs off" in x for x in report)


def test_styles_set_in_the_theme_and_master_are_read():
    prs = Presentation()                                  # titles take their size and font from the master
    for t in ("Cover", "One", "Two"):
        prs.slides.add_slide(prs.slide_layouts[5]).shapes.title.text = t
    buf = io.BytesIO()
    prs.save(buf)
    style = deck.read_template(buf.getvalue())
    assert style.title_size == 44 and style.font == look.read_theme(prs).major       # the theme heading font
    assert "title" in style.clones
    sec = deck.sections(TABLES)[1]
    slide = Presentation(io.BytesIO(deck.build_deck(buf.getvalue(), style, [deck.SlideRequest(sec)], PALETTE,
                                                    "A", "", ""))).slides[0]
    title = next(sh for sh in slide.shapes if sh.name == "Title")
    assert title.is_placeholder and title.text_frame.text == sec.title       # the deck's own title box


def test_the_deck_title_slide_is_reused_for_another_company(template):
    style = deck.read_template(template)
    assert style.title_index == 0 and deck.same_company(style.deck_company, "XPO, Inc.")
    report = []
    out = deck.build_deck(template, style, [deck.SlideRequest(None)], PALETTE, "Acme Corp", "5.0% Notes due 2030",
                          "November 2026", report)
    slide = Presentation(io.BytesIO(out)).slides[0]
    text = " | ".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame)
    assert "Acme Corp" in text and "5.0% Notes due 2030" in text and "November 2026" in text
    assert "XPO" not in text and "101.13" not in text                         # the other company's numbers go
    assert "Firstname Lastname" in text                                       # the team's names are reused
    assert "BUY / HOLD / SELL" in text
    assert any("Dropped from the title slide" in x for x in report)
    assert any("Removed a picture" in x for x in report)
    same = Presentation(io.BytesIO(deck.build_deck(template, style, [deck.SlideRequest(None)], PALETTE, "XPO, Inc.",
                                                   "7.125% Notes", "November 2026"))).slides[0]
    kept = " | ".join(sh.text_frame.text for sh in same.shapes if sh.has_text_frame)
    assert "101.13" in kept                                                   # same company: its numbers stay


def test_the_check_moves_things_back_onto_the_slide_and_reports(template):
    style = deck.read_template(template)
    prs = Presentation(io.BytesIO(template))
    deck._clear(prs)
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    tb = slide.shapes.add_textbox(Inches(12.5), Inches(3), Inches(3), Inches(1))
    tb.name = "Main points"
    tb.text_frame.text = "Off the edge"
    s = deck.copy.copy(style)
    s.tally = deck.Counter()
    deck.check_deck(prs, s)
    assert deck._inches(tb)[0] + deck._inches(tb)[2] <= s.slide_w + 0.01 and s.tally["moved"] == 1


def test_detailed_covenant_sections_start_unticked():
    def t(sheet, title):
        return {"sheet": sheet, "title": title, "first": "", "columns": ["LTM"],
                "rows": [{"label": "x", "formula": "", "cls": "", "cells": [{"text": "1.0x"}]}]}
    secs = deck.sections([t("Covenant terms", "Covenants: key findings"),
                          t("Covenant terms", "Covenant tests and headroom"),
                          t("Covenant terms", "Covenant scorecard"),
                          t("Base case", "FCCR (fixed charge coverage)"),
                          t("Base case", "Covenant test: Interest coverage ratio"),
                          t("Base case", "What the bond lets XPO do: payouts"),
                          t("Base case", "Free cash flow")])
    on = {s.title for s in secs if s.default}
    assert on == {"Covenants: key findings", "Covenant tests and headroom", "Free cash flow"}
