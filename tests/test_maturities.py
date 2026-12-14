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
    # finance leases: no maturity date, split in the shares of the 10-K's lease schedule (62, 59, 46, 36, 28,
    # then 63 for every year after 2030, shown in 2031)
    leases = dict(zip(p.years, p.amounts[M.OTHER_DEBT]))
    assert sum(leases.values()) == 257000 and leases[2026] == round(257000 * 62 / 294)
    assert leases[2031] == 257000 - sum(leases[y] for y in range(2026, 2031)) and leases[2032] == 0
    assert p.total(2030) == leases[2030]                                       # undrawn revolver is not debt due
    assert p.total(2031) == 735000 + leases[2031]
    assert p.undated == [] and M.NO_DATE not in p.years and "p.93" in p.notes[0]
    assert any("all years after 2030" in x for x in p.items[2031])
    # every dollar of debt in the table is on the chart
    assert sum(sum(v) for k, v in p.amounts.items() if k != M.REVOLVER_UNDRAWN) == \
        sum(i.principal for i in CAP.instruments)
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


def test_debt_with_no_date_and_no_schedule_gets_its_own_bar():
    import copy
    cap = copy.deepcopy(CAP)
    leases = next(i for i in cap.instruments if i.id == "finance_leases")
    leases.schedule = None
    p = M.profile(cap)
    assert p.years[-1] == M.NO_DATE and p.amounts[M.OTHER_DEBT][-1] == 257000
    assert p.total(M.NO_DATE) == 257000 and p.undated == ["Finance leases and other debt $257mm"]
    assert M.profile(cap).chart()["categories"][-1] == M.NO_DATE


def test_a_readings_repayment_table_reaches_the_chart():
    """The 10-Q reading for the XPO sample carries the 10-K's finance lease table; the bundle passes it on."""
    from engine import extraction as X
    from engine.terms import capital_structure_from_dict
    reading = json.loads((ROOT / "fixtures" / "sample_readings" / "d1b5a29b3b219b74.json").read_text(encoding="utf-8"))
    leases = next(i for i in reading["answer"]["debt"]["instruments"] if i["name"].startswith("Finance leases"))
    assert not X.validate(leases, X.INSTRUMENT, "leases")                   # the layout the AI is asked for
    old = {k: v for k, v in leases.items() if k != "schedule"}
    assert not X.validate(old, X.INSTRUMENT, "old")                         # readings made before it still pass
    sch = X.to_bundle.__globals__                                            # same module
    assert "schedule" in sch["MAY_BE_MISSING"]
    raw = json.loads((ROOT / "fixtures" / "xpo_capital_structure.json").read_text(encoding="utf-8"))
    cap = capital_structure_from_dict(raw)
    assert cap.get("finance_leases").schedule["years"][2026] == 62
