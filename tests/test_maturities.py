"""The debt maturity profile (bars by year and kind of debt, revolver commitment included) and its slide chart."""
import io
from pathlib import Path

from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE

from engine import maturities as M
from engine import slides
from engine.terms import load_capital_structure

ROOT = Path(__file__).resolve().parents[1]
CAP = load_capital_structure(ROOT / "fixtures" / "xpo_capital_structure.json")


def test_every_dated_instrument_lands_in_its_year_and_kind():
    p = M.profile(CAP)
    assert p.years == list(range(2026, 2035))
    due = lambda k, y: p.amounts[k][p.years.index(y)]
    assert due(M.SECURED_BONDS, 2028) == 830000 and due(M.TERM_LOANS, 2029) == 500000
    assert due(M.OUR_BOND, 2031) == 450000 and due(M.TERM_LOANS, 2031) == 285000
    assert due(M.UNSECURED_BONDS, 2032) == 585000 and due(M.UNSECURED_BONDS, 2034) == 300000
    assert due(M.REVOLVER_UNDRAWN, 2030) == 600000 and due(M.REVOLVER_DRAWN, 2030) == 0     # undrawn commitment
    assert p.total(2031) == 735000 and p.total(2030) == 0                    # undrawn revolver is not debt due
    assert p.undated == ["Finance leases and other debt $257mm"]               # no date: listed, not drawn
    # the amounts add up to the dated debt in the table
    dated = sum(i.principal for i in CAP.instruments if i.maturity_date)
    assert sum(sum(v) for k, v in p.amounts.items() if k != M.REVOLVER_UNDRAWN) == dated
    assert M.REVOLVER_DRAWN not in p.kinds                                    # nothing drawn: not in the legend


def test_the_maturity_chart_goes_on_a_slide_as_stacked_bars():
    data = M.profile(CAP).chart()
    assert data["kind"] == "stacked" and data["categories"][0] == "2026" and len(data["colours"]) == len(data["series"])
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    gf = slides.add_stacked_chart(slide, data, 0.5, 0.5, 9, 4)
    assert gf.chart.chart_type == XL_CHART_TYPE.COLUMN_STACKED and gf.chart.has_legend
    assert [s.name for s in gf.chart.series] == [n for n, _ in data["series"]]
    buf = io.BytesIO()
    prs.save(buf)                                                              # a valid file
    assert buf.tell() > 0


# ---------------------------------------------------------------- in every deck
import json                                                                    # noqa: E402

import pytest                                                                  # noqa: E402

from engine import deck_cw, deck_full                                         # noqa: E402

PAL = {"green": ("C6EFCE", "006100"), "yellow": ("FFEB9C", "9C5700"), "red": ("FFC7CE", "9C0006"),
       "grey": ("EDEDED", "595959"), "n.a.": ("e2e3e5", "383d41")}
FACTS = {"issuer": "Acme Corp", "security": "Senior unsecured", "coupon": "7.125%", "maturity": "06/01/2031",
         "amount": "$450mm", "capital_structure": "$3,207mm total debt, $1,615mm secured"}
TITLE = "Debt maturities and revolver"


def _requests():
    """The XPO export plus the maturity section, recorded the way the app records it."""
    ex = json.loads((ROOT / "fixtures" / "xpo_export.json").read_text(encoding="utf-8"))
    p = M.profile(CAP)
    years = [str(y) for y in p.years]
    ex["tables"].append({"sheet": "Company-wide", "title": TITLE, "first": "Maturing in", "columns": years,
                         "rows": [{"label": k, "formula": "", "cls": "", "cells": [
                             {"text": f"${v / 1000:,.0f}mm" if v else "—", "color": "", "under": ""}
                             for v in p.amounts[k]]} for k in p.kinds]})
    ex["charts"][TITLE] = p.chart()
    secs = slides.sections(ex["tables"], ex["notes"], ex["charts"])
    mat = next(s for s in secs if s.title == TITLE)
    assert mat.default                                                       # on the deck unless unticked
    return [slides.SlideRequest(s, slides.FULL, bool(s.commentary or s.row_commentary)) for s in secs if s.default]


def _stacked(prs) -> list:
    """Numbers of the slides that hold a stacked bar chart."""
    return [n for n, s in enumerate(prs.slides) for sh in s.shapes
            if getattr(sh, "has_chart", False) and sh.has_chart and sh.chart.chart_type == XL_CHART_TYPE.COLUMN_STACKED]


@pytest.mark.parametrize("fmt", ["1", "2"])
def test_the_maturity_chart_is_on_the_format_decks(fmt):
    reqs = [slides.SlideRequest(None, slides.FULL, False)] + _requests()
    prs = Presentation(io.BytesIO(deck_cw.build(fmt, reqs, PAL, "XPO, Inc.", "Bond", "December 2026")))
    assert len(_stacked(prs)) == 1


@pytest.mark.parametrize("fmt", ["1", "2"])
def test_the_maturity_chart_replaces_the_ddis_picture_in_the_full_decks(fmt):
    b = deck_full.build(fmt, _requests(), PAL, "Acme Corp", "Bond", "December 2026", FACTS)
    prs = Presentation(io.BytesIO(b.data if hasattr(b, "data") else b.pptx))
    assert len(_stacked(prs)) == 1
    text = " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    assert "Paste the Bloomberg DDIS maturity chart here" not in text
