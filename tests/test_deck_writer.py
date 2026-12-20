"""The AI writing of the full presentation (Milestone 11 step 4): the file for the AI and the checking of replies."""
import io
import json
from pathlib import Path

import pytest
from pptx import Presentation

from engine import deck_full, deck_writer as DW, documents as D, slides

ROOT = Path(__file__).resolve().parents[1]
FACTS = {"issuer": "XPO, Inc.", "security": "Senior unsecured", "coupon": "7.125%", "maturity": "06/01/2031",
         "amount": "$450mm"}
PAL = {"green": ("C6EFCE", "006100"), "yellow": ("FFEB9C", "9C5700"), "red": ("FFC7CE", "9C0006"),
       "grey": ("EDEDED", "595959")}
TENK = "XPO 2025 10-K.pdf"


@pytest.fixture(scope="module")
def docs():
    return [D.load(ROOT / f, p.stem) for f in ("fixtures/segments/docs", "fixtures/guidance/docs")
            for p in sorted((ROOT / f).glob("*.json"))]


@pytest.fixture(scope="module")
def secs():
    ex = json.loads((ROOT / "fixtures" / "xpo_export.json").read_text(encoding="utf-8"))
    return slides.sections(ex["tables"], ex["notes"], ex["charts"])


@pytest.fixture(scope="module")
def built(secs):
    reqs = [slides.SlideRequest(s, slides.FULL, False) for s in secs if s.default]
    return deck_full.build("1", reqs, PAL, "XPO, Inc.", "Bond", "December 2026", FACTS), reqs


def _check(reply, built, docs, secs):
    return DW.read_part(json.dumps(reply), built[0].slots, docs, DW.allowed_numbers(secs, FACTS))


def _text(sid, text, *sources):
    return {"id": sid, "text": text, "sources": [dict(zip(("document", "page", "quote"), s)) for s in sources]}


def test_the_useful_pages_of_each_document(docs):
    tenk = next(d for d in docs if d.name == TENK)
    pages = DW.doc_pages(tenk)
    assert 5 in pages and pages[5] == "Business"                 # Item 1 starts on p.5
    assert 4 not in pages                                        # the table of contents
    assert pages[20] == "Risk Factors" and pages[43].startswith("Management's Discussion and Analysis")
    outlook = [n for n, w in pages.items() if w.endswith("outlook")]
    assert outlook and len(outlook) <= DW.PAGE_CAPS["outlook"]   # the MD&A pages on what comes next
    assert 60 not in pages                                       # the financial statements are not needed
    picked = [d.name for d in DW.pick_documents(docs)]
    assert picked[0] == TENK and picked[-1] == "XPO 2023 10-K.pdf"   # the newest 10-K first, older ones last
    assert len(picked) == 5


def test_an_older_10k_gives_its_event_pages(docs):
    """The key event (Yellow, Dec 2023) is told in the 2023 10-K: its deal and financing pages go to the AI."""
    old = next(d for d in docs if d.name == "XPO 2023 10-K.pdf")
    pages = DW.event_pages(old)
    assert {11, 54, 85, 109}.issubset(pages) and len(pages) <= DW.PAGE_CAPS["events"]
    assert 135 not in pages                                       # the exhibit list names every old deal


def test_parts_cover_every_box_once_in_order(built):
    slots = built[0].slots
    ps = DW.parts(slots)
    keys = [k for p in ps for k in p]
    assert len(keys) == len(set(keys)) and len(ps) >= 3
    assert set(keys) == {s.slide for s in DW.ai_slots(slots)}
    assert not any(s.owner == "user" for s in DW.ai_slots(slots))
    assert not any(s.example.strip().lower() == "issuer" for s in DW.ai_slots(slots))   # key terms: the app's


def test_the_file_for_the_ai(built, docs, secs):
    slots = built[0].slots
    f = DW.writing_file("1", slots, "XPO, Inc.", "7.125% Senior Notes due 2031", docs, secs, FACTS)
    assert f.startswith("INSTRUCTIONS FOR THE AI") and "TAKE YOUR TIME" in f
    assert "word for word" in f.lower() and "Do not make the buy / sell / hold call" in f
    for i in range(1, len(DW.parts(slots)) + 1):
        assert f"----- PART {i} of" in f
    for s in DW.ai_slots(slots):
        if s.kind != "cell":
            assert s.id in f
    assert f'<document name="{TENK}"' in f and '<page number="5"' in f
    assert "**Same scale, similar business: **" in f            # bold lead-ins are shown to the AI
    assert "Covenant tests and headroom" in f                    # the Credit Wizard results


def test_only_checked_boxes_go_on_the_slides(built, docs, secs):
    reply = {"part": 1, "slides": [
        {"slide": "thesis", "texts": [
            {"id": "thesis.title", "text": "Why the 2031 Notes Work"},
            _text("thesis.51", "Base case FCCR is lowest at 4.88x in 2026P.", ("Credit Wizard", None, "Your FCCR")),
            _text("thesis.55", "XPO moved about 18 billion pounds of freight in 2025.",
                  (TENK, 8, "we moved approximately 16 billion pounds of freight 772 million miles")),
            _text("thesis.47", "**Room to grow:** more than 30% excess door capacity.",
                  ("XPO 2025 10-K", 9, "building more than 30% excess door capacity into our network")),
            _text("thesis.43", "XPO is the largest LTL carrier in the world by every measure there is.",
                  (TENK, 7, "we are the largest LTL carrier in the world")),
            _text("thesis.46", "Interest is covered 4.88 times over by free cash flow in every year.",
                  (TENK, 8, "we moved approximately 16 billion pounds of freight 772 million miles")),
            {"id": "thesis.999", "text": "a box that is not on the list"}],
         "to_verify": ["The documents give no peer spread."]},
        {"slide": "risks", "tables": [{"id": "risks.6", "rows": [
            {"r": 1, "cells": {"c0": "**Fleet**\nTractors bought in 2025", "c1": "Average age about 3.7 years"},
             "sources": [{"document": TENK, "page": 8, "quote": "In 2025, we purchased over 1,200 tractors in North "
                                                               "America, reducing our average tractor age to "
                                                               "approximately 3.7 years"}]}]}]}]}
    w = _check(reply, built, docs, secs)
    assert w.part == 1
    assert set(w.texts) == {"thesis.title", "thesis.51", "thesis.47", "risks.6.r1c0", "risks.6.r1c1"}
    why = {t[:20]: r for _, t, r in w.left_out}
    assert "18 not in its quotes" in why["XPO moved about 18 b"]                 # a number not in its quote
    assert "quote is not in" in why["XPO is the largest L"]                      # a made-up quote
    assert "4.88 not in its quotes" in why["Interest is covered "]               # Credit Wizard number, not cited
    assert w.verify == {"thesis": ["The documents give no peer spread."]}
    assert w.problems and "wrong id" in w.problems[0]
    texts, extra = DW.combine([w])
    b = deck_full.build("1", built[1], PAL, "XPO, Inc.", "Bond", "December 2026", FACTS, texts=texts, extra=extra)
    prs = Presentation(io.BytesIO(b.data))
    assert "Why the 2031 Notes Work" in b.titles
    box = next(sh for s in prs.slides for sh in s.shapes if sh.has_text_frame
               and sh.text_frame.text.startswith("Room to grow:"))
    runs = [r for p in box.text_frame.paragraphs for r in p.runs]
    assert runs[0].font.bold and not runs[-1].font.bold                  # the bold lead-in, then plain text
    checks = " ".join(what for _, what in b.verify)
    assert "The AI says: The documents give no peer spread." in checks
    assert "Left empty (18 not in its quotes" in checks
    # every accepted fact keeps where it came from (the page its quote is really on: the AI said p.9, it is p.6):
    # a source line on the slide, the pages in its notes
    assert w.sources == {"thesis": [("Credit Wizard", None), (TENK, 6)], "risks": [(TENK, 8)]}
    b = deck_full.build("1", built[1], PAL, "XPO, Inc.", "Bond", "December 2026", FACTS, texts=texts,
                        sources=DW.sources_of([w]))
    prs = Presentation(io.BytesIO(b.data))
    lines = [(s, sh) for s in prs.slides for sh in s.shapes if sh.name == "Sources"
             and sh.text_frame.text != "Sources: Credit Wizard."]          # the app's own slides say only that
    assert {sh.text_frame.text for _, sh in lines} == {"Sources: Credit Wizard; XPO 2025 10-K, p. 6.",
                                                       "Sources: XPO 2025 10-K, p. 8."}
    s, _ = lines[0]
    assert "Where the facts on this slide come from" in s.notes_slide.notes_text_frame.text
    assert not [x for x in b.report if "Sources" in x]                   # it sits above the footer


def test_the_source_line():
    items = [("XPO 10-K FY2025 (SEC EDGAR)", 45), ("XPO 10-K FY2025 (SEC EDGAR)", 12), ("Credit Wizard", None),
             ("XPO 8-K 2024-01-15 (SEC EDGAR)", 3)]
    assert DW.source_line(items) == ("Sources: XPO 10-K FY2025, pp. 12, 45; Credit Wizard; XPO 8-K 2024-01-15, "
                                     "p. 3.")
    many = [(f"Document number {i} with a long name.pdf", i) for i in range(1, 9)]
    assert DW.source_line(many).endswith("(pages in the notes).") and "p. " not in DW.source_line(many)
    assert DW.source_line([]) == ""


def test_coverage_lists_what_was_found(docs):
    rows = {what: (ok, where) for what, ok, where in DW.coverage(docs)}
    assert all(ok for ok, _ in rows.values())
    assert rows["Debt footnote"] == (True, "pages 96-97")
    assert rows["Liquidity and capital resources"] == (True, "pages 47, 48, 50")      # p.49 is its outlook page
    assert rows["Management's outlook in the MD&A"][0]


def test_coverage_flags_what_is_missing(docs):
    only = [d for d in docs if d.name == TENK]
    rows = {what: (ok, where) for what, ok, where in DW.coverage(only)}
    assert rows["Latest 10-K"][0] and not rows["Latest 10-Q"][0]
    assert not rows["Older 10-K (five years of history)"][0]
    assert not rows["Earnings call or investor presentation"][0]
    assert rows["Deal history (8-Ks, the five-year look back or an older 10-K)"] == (
        False, "run the five-year look back and pull its 8-Ks")
    assert DW.coverage(only, lookback_done=True)[-1][1]
    none = {what: ok for what, ok, _ in DW.coverage([d for d in docs if d.doc_type != "10k"])}
    assert not none["Latest 10-K"] and "Debt footnote" not in none


def test_the_10k_outlook_feeds_the_guidance_check(docs):
    from engine import guidance as G
    tenk = next(d for d in docs if d.name == TENK)
    pages = G.relevant_pages(tenk)
    mdna = D.mdna_pages(tenk)
    assert pages and set(pages) <= set(mdna) and 20 not in pages      # the MD&A only, never the risk factors
    assert all(w.endswith("outlook") for w in pages.values())


def test_charts_from_the_reply(built, docs, secs):
    chart = next(s for s in DW.ai_slots(built[0].slots) if s.kind == "chart")
    reply = {"part": 2, "slides": [{"slide": chart.slide, "charts": [
        {"id": chart.id, "categories": ["2023", "2024"], "series": [{"name": "Tractors bought", "values": [1200, 3.7]}],
         "sources": [{"document": TENK, "page": 8, "quote": "In 2025, we purchased over 1,200 tractors in North "
                                                            "America, reducing our average tractor age to "
                                                            "approximately 3.7 years"}]}]}]}
    w = _check(reply, built, docs, secs)
    assert w.texts[chart.id] == {"categories": ["2023", "2024"], "series": {"Tractors bought": [1200.0, 3.7]}}
    b = deck_full.build("1", built[1], PAL, "XPO, Inc.", "Bond", "December 2026", FACTS, texts=w.texts)
    prs = Presentation(io.BytesIO(b.data))
    names = [sr.name for s in prs.slides for sh in s.shapes if sh.has_chart for sr in sh.chart.plots[0].series]
    assert "Tractors bought" in names


@pytest.mark.parametrize("reply, problem", [
    ("", "empty"), ("INSTRUCTIONS FOR THE AI ...", "file the app made"), ("no json here", "no JSON"),
    ('{"part": 1, "slides": [{"slide": "x"', "stops partway"), ('{"answer": 1}', "no \"slides\" list")])
def test_replies_that_cannot_be_used(reply, problem, built, docs, secs):
    with pytest.raises(DW.ReplyError) as e:
        DW.read_part(reply, built[0].slots, docs, DW.allowed_numbers(secs, FACTS))
    assert problem in e.value.problems[0]


def test_numbers_a_box_states():
    nums = [v for v, _ in DW.numbers_in("In Q3 2025 the 10-K shows 3 segments, $4.8bn revenue, 22.1% margin, 1,234 "
                                        "trucks and leverage of 2.2x")]
    assert nums == [4.8, 22.1, 1234.0, 2.2]
    assert DW.numbers_in("ratio of 0.3% in 2025, from 1.2% in Q3 2026, and 37,000 staff") == [(0.3, 1), (1.2, 1), (37000.0, 0)]
    assert DW.supported(4.8, 1, {4832.0}) and DW.supported(22.1, 1, {22.1}) and not DW.supported(5.1, 1, {4832.0})


def test_lines_keep_the_looks_of_the_example(built, docs, secs):
    f = DW.writing_file("1", built[0].slots, "XPO, Inc.", "Bond", docs, secs, FACTS)
    assert "[4] **When we sell**" in f                                  # a sub-heading is marked for the AI
    text = "[0] **The credit story**\n**Leverage: **falling.\n[4] **What to watch**\n**Recovery: **near zero."
    b = deck_full.build("1", built[1], PAL, "XPO, Inc.", "Bond", "December 2026", FACTS,
                        texts={"exec_summary.21": text})
    prs = Presentation(io.BytesIO(b.data))
    box = next(sh for sh in prs.slides[1].shapes if sh.has_text_frame and sh.text_frame.text.startswith("The credit"))
    paras = box.text_frame.paragraphs
    heading = lambda p: str(p.runs[0].font.color.rgb) if p.runs[0].font.color and p.runs[0].font.color.type else ""  # noqa: E731
    assert [p.text for p in paras] == ["The credit story", "Leverage: falling.", "What to watch", "Recovery: near zero."]
    assert heading(paras[0]) == heading(paras[2]) != heading(paras[1])  # both sub-headings look alike, not like a bullet


def test_the_credit_pages_get_past_the_caps(docs):
    q = next(d for d in docs if d.doc_type == "10q")
    pages = DW.doc_pages(q)
    assert pages[39].endswith("Liquidity and Capital Resources")           # after the MD&A cap: still given
    assert pages[24] == "Notes to the financial statements: Debt"          # every facility, rate and maturity
    tenk = next(d for d in docs if d.name == TENK)
    pages = DW.doc_pages(tenk)
    assert pages[47].endswith("Liquidity and Capital Resources") and pages[96].endswith("Debt")
    assert 60 not in pages and 115 not in pages                            # the rest of the statements stay out


def test_the_file_asks_for_a_credit_pitch(built, docs, secs):
    f = DW.writing_file("1", built[0].slots, "XPO, Inc.", "Bond", docs, secs, FACTS)
    assert "will this company pay the coupon and the principal" in f and '"storyline"' in f
    assert "1.50x in the base case" in f and '"calcs"' in f
    assert "What a strong slide does: " + DW.BRIEFS["risks"] in f
    assert "storyline" in DW.first_message(5) and "storyline" in DW.next_message(2, 5)


def test_calcs_are_redone(built, docs, secs):
    cw = {"document": "Credit Wizard", "page": None, "quote": "Your FCCR"}
    q = {"document": "XPO 2026 Q3 10Q.pdf", "page": 24, "quote": "Total debt 3,207 3,124 3,407 3,313"}
    reply = {"part": 1, "slides": [{"slide": "thesis", "texts": [
        {"id": "thesis.43", "text": "Downside FCCR of 2.45x clears the 1.25x hurdle by 1.20x.", "sources": [cw],
         "calcs": [{"result": "1.20x", "formula": "2.45 - 1.25"}]},
        {"id": "thesis.47", "text": "Total debt of $3,207mm is down 3% from $3,313mm.", "sources": [q],
         "calcs": [{"result": "3%", "formula": "(3313 - 3207) / 3313 * 100"}]},
        {"id": "thesis.51", "text": "Total debt of $3,207mm is down 9% from $3,313mm.", "sources": [q],
         "calcs": [{"result": "9%", "formula": "(3313 - 3207) / 3313 * 100"}]},
        {"id": "thesis.55", "text": "Total debt of $3,207mm is 12.3x the 260 of cash.", "sources": [q],
         "calcs": [{"result": "12.3x", "formula": "3207 / 260"}]},
        {"id": "thesis.42", "text": "Debt fell by about $106mm.", "sources": [q],
         "calcs": [{"result": "$106mm", "formula": "__import__('os')"}]}]}]}
    w = _check(reply, built, docs, secs)
    assert {"thesis.43", "thesis.47"} <= set(w.texts)
    why = {t: r for _, t, r in w.left_out}
    assert "gives 3.2, not 9%" in why["Total debt of $3,207mm is down 9% from $3,313mm."]     # a wrong sum
    assert "260 in the calc" in why["Total debt of $3,207mm is 12.3x the 260 of cash."]       # a number with no source
    assert "cannot be worked out" in why["Debt fell by about $106mm."]                        # only numbers and + - * /


def test_periods_are_not_figures():
    vals = lambda t: [n[0] if isinstance(n, tuple) else n for n in DW.numbers_in(t)]
    assert vals("LTM Q3'26 2.01x") == [2.01]
    assert vals("2021-27 target 600 bps") == [600]
    assert vals("2026P-31P 74%") == [74]
    assert vals("up 12-19% a year") == [12, 19]


def test_the_story_is_bullets_for_each_position(built, docs, secs):
    q = {"document": "XPO 2026 Q3 10Q.pdf", "page": 24, "quote": "Total debt 3,207 3,124 3,407 3,313"}
    reply = {"part": 1, "slides": [], "storyline": {
        "driver": "Debt paid down from $3,313mm to $3,207mm while LTL margins widen.",
        "cases": {"buy": ["Total debt fell to $3,207mm from $3,313mm.", "- Margins are widening."],
                  "Hold": "Debt of $3,207mm is still high for a trucker.",
                  "SELL": ["Debt was $9,999mm at its peak.", "", "Freight is still in a slump."]},
        "would_change": ["A debt-funded buyback."], "sources": [q]}}
    w = _check(reply, built, docs, secs)
    assert w.cases == {"Buy": ["Total debt fell to $3,207mm from $3,313mm.", "Margins are widening."],
                       "Hold": ["Debt of $3,207mm is still high for a trucker."],
                       "Sell": ["Debt was $9,999mm at its peak.", "Freight is still in a slump."]}
    assert w.would_change == ["A debt-funded buyback."]
    assert len(w.story_problems) == 1 and w.story_problems[0].startswith("Sell, bullet 1: 9999")  # not in the quote
    s = DW.story_of([w])
    assert s and s.driver.startswith("Debt paid down") and s.problems == w.story_problems
    both = DW.story_notes(s.driver, s.cases, s.would_change)
    assert "The case for Buy:\n- Total debt fell" in both and "The case for Sell:" in both
    sell = DW.story_notes(s.driver, s.cases, s.would_change, call="Sell")
    assert "The case for Sell (the team's call):" in sell and "Buy" not in sell
    assert sell.startswith("What drives this credit: Debt paid down") and sell.endswith("- A debt-funded buyback.")


def test_a_story_paragraph_from_an_older_reply_still_works(built, docs, secs):
    q = {"document": "XPO 2026 Q3 10Q.pdf", "page": 24, "quote": "Total debt 3,207 3,124 3,407 3,313"}
    w = _check({"part": 1, "slides": [], "storyline": {"story": "Debt fell to $3,207mm.", "sources": [q]}}, built, docs, secs)
    s = DW.story_of([w])
    assert s.paragraph == "Debt fell to $3,207mm." and not s.cases and not s.problems
    assert DW.story_notes("", {}, [], "Buy", s.paragraph) == "Debt fell to $3,207mm."
    assert not DW.story_of([])


def test_the_file_asks_for_all_three_cases(built, docs, secs):
    for call in ("", "Sell"):
        f = DW.writing_file("1", built[0].slots, "XPO, Inc.", "Bond", docs, secs, FACTS, call=call)
        assert '"cases": {"Buy"' in f and '"would_change"' in f and "Never say which side you would pick" in f
