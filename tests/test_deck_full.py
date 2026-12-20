"""The full presentation (Milestone 11 step 3): every slide of Format 1 or 2, emptied of the old company."""
import io
import json
import re
from pathlib import Path

import pytest
from pptx import Presentation

from engine import deck_cw, deck_full, slides

ROOT = Path(__file__).resolve().parents[1]
FACTS = {"issuer": "Acme Corp", "security": "Senior unsecured", "coupon": "7.125%", "maturity": "06/01/2031",
         "amount": "$450mm", "capital_structure": "$3,207mm total debt, $1,615mm secured"}
PAL = {"green": ("C6EFCE", "006100"), "yellow": ("FFEB9C", "9C5700"), "red": ("FFC7CE", "9C0006"),
       "grey": ("EDEDED", "595959")}


def _requests():
    ex = json.loads((ROOT / "fixtures" / "xpo_export.json").read_text(encoding="utf-8"))
    secs = slides.sections(ex["tables"], ex["notes"], ex["charts"])
    return [slides.SlideRequest(s, slides.FULL, bool(s.commentary or s.row_commentary)) for s in secs if s.default]


@pytest.fixture(scope="module", params=["1", "2"])
def made(request):
    fmt = request.param
    b = deck_full.build(fmt, _requests(), PAL, "Acme Corp", "7.125% Senior Notes due 2031", "December 2026", FACTS)
    return fmt, b, Presentation(io.BytesIO(b.data))


def _words(prs, app_text=True):
    """Every word on the slides. app_text=False leaves out the Credit Wizard commentary, which is about the sample
    results (XPO's) whatever the company is called here."""
    out = []
    for s in prs.slides:
        for sh in s.shapes:
            if sh.name == "Commentary" and not app_text:
                continue
            if sh.has_text_frame:
                out.append(sh.text_frame.text)
            if sh.has_table:
                out += [c.text for r in sh.table.rows for c in r.cells]
    return " ".join(out)


def test_builds_and_fits(made):
    fmt, b, prs = made
    assert len(prs.slides) > 30 and len(b.titles) == len(prs.slides)
    assert any("Nothing runs off the slide" in x for x in b.report)


def test_no_old_company_left(made):
    fmt, b, prs = made
    words = _words(prs, app_text=False)
    assert not re.search(r"\bXPO\b|\bSM Energy\b", words), "the old company's name is still on a slide"
    assert "Acme Corp" in words


def test_credit_wizard_slides_are_placed(made):
    fmt, b, prs = made
    t = b.titles
    assert "Covenants: Key Findings" in t and "Covenant Tests and Headroom" in t     # titled as the format's own
    assert t[-1].startswith("Appendix | To Verify")
    assert t.index("New Debt Capacity") < next(i for i, x in enumerate(t) if x.startswith("Appendix"))


def test_the_deck_reads_as_one(made):
    """The app's slides take the format's look: its font, its banner, a source line, its chart colours."""
    import re as _re
    fmt, b, prs = made
    fonts = {f for s in prs.slides for f in _re.findall(r'<a:latin typeface="([^"+]+)"', s.shapes._spTree.xml)}
    assert not fonts & set(deck_cw.ODD_FONTS[fmt]), fonts
    cw = [s for s, o in zip(prs.slides, b.origins) if o is None or o[1] == "cw"]
    titled = [s for s in cw if not any(sh.name == "Title" and sh.text_frame.text.startswith("Appendix | To")
                                       for sh in s.shapes)]
    assert titled and all(any(sh.name == "Sources" and sh.text_frame.text == "Sources: Credit Wizard."
                              for sh in s.shapes) for s in titled)


def test_title_case_and_maturity_colours():
    assert deck_cw.title_case("Liquidity vs. maturities") == "Liquidity vs. Maturities"
    assert deck_cw.title_case("Recovery (S&P method)") == "Recovery (S&P Method)"
    assert deck_cw.title_case("EBITDA: issuer vs. yours") == "EBITDA: Issuer vs. Yours"
    assert deck_cw.title_case("Altman Z-score and loan-to-value") == "Altman Z-Score and Loan-to-Value"
    from engine import maturities as MT
    cols = deck_cw.stack_colours("1", [MT.OUR_BOND, MT.SECURED_BONDS, MT.UNSECURED_BONDS])
    assert cols == ["E5751F", "861F41", "A6A6A6"]                     # the format's accent, maroon and grey


def test_fair_price_sits_with_the_spread_slides():
    sec = slides.Section("x", "Fair price", "Fair price (hold to maturity)", "", [])
    placed, rest = deck_full.place("1", [slides.SlideRequest(sec, slides.FULL, True)])
    assert not rest and placed["mispricing"]["after"]


def test_key_terms_are_filled(made):
    fmt, b, prs = made
    words = _words(prs)
    for v in ("7.125%", "06/01/2031", "$450mm") + (("Senior unsecured",) if fmt == "1" else ()):
        assert v in words                                           # Format 2's table has no ranking row
    assert "[fill in]" in words                                     # what the documents do not give


def test_slots_paste_boxes_and_to_verify(made):
    fmt, b, prs = made
    assert len(b.slots) > 300 and len({s.id for s in b.slots}) == len(b.slots)
    assert all(s.kind in ("title", "text", "cell", "chart") for s in b.slots)
    assert {s.owner for s in b.slots} >= {"ai", "user"}
    names = [sh.name for s in prs.slides for sh in s.shapes]
    assert sum(1 for n in names if n.startswith("Paste")) >= 3
    assert len(b.verify) >= 10 and all(len(v) == 2 for v in b.verify)
    assert "[to write]" in _words(prs)


def test_texts_fill_the_slots():
    reqs = _requests()
    first = deck_full.build("1", reqs, PAL, "Acme Corp", "Bond", "December 2026", FACTS)
    slot = next(s for s in first.slots if s.owner == "ai" and s.kind == "text")
    b = deck_full.build("1", reqs, PAL, "Acme Corp", "Bond", "December 2026", FACTS,
                        texts={slot.id: "Acme has a strong market position."})
    assert "Acme has a strong market position." in _words(Presentation(io.BytesIO(b.data)))


def test_short_name_and_estimate():
    assert deck_full.short_name("XPO, Inc.") == "XPO"
    assert deck_full.short_name("SM Energy Company") == "SM Energy"
    assert 3 <= deck_full.estimate_seconds("1", _requests()) < 60
    assert deck_cw is not None


def test_labels_drop_old_bonds_and_figures():
    assert deck_full._label("Market cap (117.1mm \u00d7 $179.92)", "1", "Acme") == "Market cap"
    assert deck_full._label("XPO 7.125 '31", "1", "Acme") is None                 # an old bond
    assert deck_full._label("CHRD 6\u215e '30", "2", "Acme") is None
    assert deck_full._label("Revolver ($2,500M commitment)", "2", "Acme") == "Revolver"
    assert deck_full._label("PD (1-year)", "1", "Acme") == "PD (1-year)"
    assert deck_full._label("7.5%", "2", "Acme", numbers=True) == "7.5%"          # a weight stays
    assert deck_full._label("$M", "1", "Acme", heading=True) == "$M"              # a short heading stays
    assert deck_full._label("2027P / 2028P", "1", "Acme", heading=True) is None   # an old period goes
    assert deck_full._placeholder("4.58x\nFCCR, LTM") == "[ ]\n[to write]"


def test_each_slide_knows_its_original(made):
    fmt, b, prs = made
    assert len(b.origins) == len(prs.slides)
    assert b.origins[0] == (1, "title")
    assert sum(1 for o in b.origins if o and o[1] == "copy") > 15


def test_side_by_side_fixes_format_2():
    b = deck_full.build("2", _requests(), PAL, "Acme Corp", "Bond", "December 2026", FACTS)
    prs = Presentation(io.BytesIO(b.data))
    words = _words(prs)
    for label in ("Share Price (USD)", "Beta (5Y Monthly)", "Senior Debt", "Enterprise Value"):
        assert label in words, label                                             # standard row names stay
    assert "Uinta" not in words and "CHRD" not in words
    share = next(s for s in prs.slides if any(sh.has_text_frame and sh.text_frame.text == "Share Price Performance"
                                              for sh in s.shapes))
    chart = next(sh for sh in share.shapes if sh.has_chart)
    over = [sh for sh in share.shapes if not sh.has_chart and sh.left >= chart.left and sh.top >= chart.top - 548640
            and sh.left + sh.width <= chart.left + chart.width and sh.top + sh.height <= chart.top + chart.height
            and not (sh.has_text_frame and sh.text_frame.text.strip())]
    assert not over, "labels drawn over the emptied chart are still there"
    risks = next(s for s in prs.slides if any(sh.has_text_frame and sh.text_frame.text.startswith("Key Credit Risks")
                                              for sh in s.shapes))
    title = next(sh for sh in risks.shapes if sh.has_text_frame and sh.text_frame.text.startswith("Key Credit Risks"))
    assert title.text_frame.text == "Key Credit Risks\n[to write]"                # the subtitle line stays


def _charts(prs):
    return [sh for s in prs.slides for sh in s.shapes if sh.has_chart]


def test_chart_boxes_become_charts_when_the_ai_gives_data():
    """A box drawn with shapes ("Chart to fill") and a story slide's picture take a chart the AI gives; left
    empty, they stay paste boxes."""
    reqs = _requests()
    b0 = deck_full.build("1", reqs, PAL, "Acme Corp", "Notes", "December 2026", FACTS)
    ids = [s.id for s in b0.slots if s.kind == "chart"]
    assert "business.region1.chart" in ids and "margin_drivers.region1.chart" in ids
    assert any(i.startswith("key_event_financing.pic") for i in ids)
    pic = next(i for i in ids if i.startswith("key_event_financing.pic"))
    texts = {
        "business.region1.chart": {"categories": ["2024", "2025", "LTM"], "series": {"Revenue ($mm)": [8072, 8157, 8834]}},
        "business.region2.chart": {"categories": ["2025", "LTM"],
                                   "series": {"Adj. EBITDA ($mm)": [1272, 1498], "Margin (%)": [15.6, 17.0]}},
        "margin_drivers.region1.chart": {"categories": ["Q3'25", "LTL", "Europe", "Q3'26"],
                                         "series": {"Adj. EBITDA bridge ($mm)": [342, 81, 10, 433]}},
        pic: {"categories": ["2023A", "2024A", "2026P"], "title": "Leverage fell",
              "series": {"Total net leverage (x)": [3.0, 2.66, 1.7], "Interest coverage (x)": [5.93, 5.3, 7.5]}},
    }
    b = deck_full.build("1", reqs, PAL, "Acme Corp", "Notes", "December 2026", FACTS, texts=texts)
    prs = Presentation(io.BytesIO(b.data))
    before = len(_charts(Presentation(io.BytesIO(b0.data))))
    assert len(_charts(prs)) == before + 4
    kinds = {}
    for sh in _charts(prs):
        tags = {el.tag.rsplit("}", 1)[1] for el in sh.chart._chartSpace.iter() if el.tag.endswith("Chart")}
        kinds[tuple(sorted(s.name for p in sh.chart.plots for s in p.series))] = tags
    assert {"barChart", "lineChart"} <= kinds[("Adj. EBITDA ($mm)", "Margin (%)")]      # bars with a line
    assert {"barChart", "lineChart"} <= kinds[("Interest coverage (x)", "Total net leverage (x)")]
    assert "Increase" in next(k for k in kinds if "base" in k)                           # a bridge
    left = [v for v in b.verify if "Chart to fill: revenue and growth" in v[1]]
    assert not left                                                                       # drawn, not to verify
    assert any("Chart to fill" in v[1] for v in b0.verify)


def test_the_call_fills_the_cover_and_the_recommendation():
    reqs = _requests()
    for fmt in ("1", "2"):
        b = deck_full.build(fmt, reqs, PAL, "Acme Corp", "Notes", "December 2026", FACTS, call="Buy")
        words = _words(Presentation(io.BytesIO(b.data)))
        assert "Recommendation: Buy" in words or "BUY" in words
    assert deck_full.rec_text("BUY   Fair value 101.77 vs 101.10 today", "Hold") == \
        "HOLD   Fair value: " + deck_full.PLACEHOLDER + "   YTW [fill in from Bloomberg]"
    assert deck_full.rec_text("BUY   Fair value 101.77", "Buy", "101.34 vs 101.10 today", "6.850%") == \
        "BUY   Fair value 101.34 vs 101.10 today   YTW 6.850%"
    assert deck_full.rec_text("BUY   Fair value 101.77", "").startswith(deck_full.NO_CALL_YET)
    assert deck_full.rec_text("Recommendation: Buy", "Sell") == "Recommendation: Sell   |   YTW [fill in from Bloomberg]"
    assert deck_full.rec_text("Recommendation: Buy", "Buy", "101.3", "6.2%") == "Recommendation: Buy   |   Fair value 101.3   |   YTW 6.2%"


def test_the_story_goes_in_the_notes():
    b = deck_full.build("1", _requests(), PAL, "Acme Corp", "Notes", "December 2026", FACTS, story="XPO bought it.")
    prs = Presentation(io.BytesIO(b.data))
    notes = [s.notes_slide.notes_text_frame.text for s in prs.slides if s.has_notes_slide
             and s.notes_slide.notes_text_frame is not None]
    assert sum("The story: XPO bought it." in n for n in notes) >= 3


def test_story_bullets_go_in_the_notes_as_they_are():
    story = "What drives this credit: debt.\n\nThe case for Buy:\n- Debt is falling."
    b = deck_full.build("1", _requests(), PAL, "Acme Corp", "Notes", "December 2026", FACTS, story=story)
    notes = [s.notes_slide.notes_text_frame.text for s in Presentation(io.BytesIO(b.data)).slides
             if s.has_notes_slide]
    assert sum(story in n for n in notes) >= 3 and not any("The story: What drives" in n for n in notes)


def test_downside_slide_chart_takes_the_models_ebitda(result):
    """Format 1's 'What is a Downside?' chart was left as an empty Series1 when the AI gave no numbers. It now
    takes the team's Adj. EBITDA, base case against downside case, from the models."""
    chart = deck_full.downside_chart(result)
    assert chart["categories"] == ["2025", "2026", "2027", "2028", "2029", "2030", "2031"]
    assert chart["series"]["Downside case"] == [1234, 1576, 1261, 926, 931, 1238, 1460]
    assert chart["series"]["Base case"][3] == 1868
    b = deck_full.build("1", _requests(), PAL, "Acme Corp", "7.125% Senior Notes due 2031", "December 2026", FACTS,
                        charts={deck_full.DOWNSIDE_CHART: chart})
    prs = Presentation(io.BytesIO(b.data))
    s = next(s for s in prs.slides if any(sh.has_text_frame and sh.text_frame.text == "What is a Downside?"
                                          for sh in s.shapes))
    ch = next(sh for sh in s.shapes if getattr(sh, "has_chart", False) and sh.has_chart).chart
    got = {sr.name: list(sr.values) for p in ch.plots for sr in p.series}
    assert got == {"Base case": [1234, 1576, 1726, 1868, 2055, 2252, 2465],
                   "Downside case": [1234, 1576, 1261, 926, 931, 1238, 1460]}
    assert deck_full.downside_chart(type("R", (), {"scenarios": result.scenarios[:1]})()) is None
