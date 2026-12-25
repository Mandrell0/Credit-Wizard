"""Quarterly pitch update: reading the team's pitch, picking the new quarter's filings, price, yield and call
likelihood since the pitch, the AI file and the AI's reply. SEC is never called: the filings are made up."""
import datetime as dt
import io
import json

import pytest

from engine import documents as D
from engine import pitch_update as U
from engine.sec_filings import Filing

COUPON, MAT = 7.125, dt.date(2031, 6, 1)
CALLS = "2026 103.563%; 2027 101.781%; 2028 100.000%"


def _deck_bytes() -> bytes:
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Executive Summary"
    s.placeholders[1].text = "BUY the 7.125% notes due 2031. Net leverage of 2.1x and falling"
    s.notes_slide.notes_text_frame.text = "Pitched on October 15, 2026"
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "Risks"
    t = s2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1)).table
    t.cell(0, 0).text, t.cell(0, 1).text = "Risk", "Mitigant"
    t.cell(1, 0).text, t.cell(1, 1).text = "Freight recession", "Liquidity of $860mm"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _doc(name, pages, kind="other", date=None):
    return D.Document(name, name, kind, date, [D.Page(i + 1, t, t) for i, t in enumerate(pages)], "test")


def _f(form, filed, period="", items="", acc=None):
    return Filing(form, acc or (form + filed).replace("-", ""), period, filed, "main.htm", items)


FILINGS = [_f("8-K", "2027-02-20", items="1.01,2.03,9.01"), _f("10-K", "2027-02-14", "2026-12-31"),
           _f("8-K", "2027-02-05", items="2.02,9.01"), _f("8-K", "2026-11-30", items="5.07"),
           _f("10-Q", "2026-10-30", "2026-09-30"), _f("8-K", "2026-10-29", items="2.02,9.01")]


# ------------------------------------------------------------------ the pitch

def test_the_deck_reads_one_page_per_slide_with_tables_and_notes():
    doc = U.read_deck(_deck_bytes(), "XPO pitch.pptx")
    assert doc.page_count == 2
    assert "Net leverage of 2.1x and falling" in doc.page(1).text
    assert "Speaker notes: Pitched on October 15, 2026" in doc.page(1).text
    assert "Freight recession | Liquidity of $860mm" in doc.page(2).text
    assert doc.date == "2026-10-15"
    assert U.pitch_date_guess([doc]) == "2026-10-15"
    with pytest.raises(D.DocumentError):
        U.read_deck(b"not a pptx", "bad.pptx")


# ------------------------------------------------------------------ which filing

def test_a_fiscal_year_end_quarter_picks_the_10k():
    f, why = U.quarter_filing(FILINGS, "2026-11-05")
    assert f.form == "10-K" and "ends the fiscal year" in why
    assert [x.form for x in U.quarter_options(FILINGS, "2026-11-05")] == ["10-K"]


def test_a_mid_year_quarter_picks_the_10q():
    f, why = U.quarter_filing(FILINGS[3:], "2026-10-01")
    assert f.form == "10-Q" and "period ended 2026-09-30" in why


def test_no_new_filing_since_the_pitch_says_so():
    f, why = U.quarter_filing(FILINGS, "2027-03-01")
    assert f.form == "10-K" and "No 10-Q or 10-K has been filed since the pitch" in why
    assert U.quarter_filing([], "2027-03-01")[0] is None


def test_the_earnings_release_is_the_one_for_that_quarter():
    tenk = FILINGS[1]
    assert U.results_8k(FILINGS, tenk).filed == "2027-02-05"
    tenq = FILINGS[4]
    assert U.results_8k(FILINGS, tenq).filed == "2026-10-29"
    assert U.results_8k([tenk], tenk) is None


def test_events_since_the_pitch_leave_out_the_release_and_put_credit_8ks_first():
    rel = U.results_8k(FILINGS, FILINGS[1])
    ev = U.events_since(FILINGS, "2026-11-05", rel)
    assert [f.filed for f in ev] == ["2027-02-20", "2026-11-30"]
    key = U.key_events(ev)
    assert [f.filed for f in key] == ["2027-02-20"]          # the shareholder vote (5.07) is left out


def test_filing_pages_keep_mdna_debt_and_risk_factors():
    pages = ["Table of contents Item 1. Item 1A. Item 2. Item 3. Item 4. Item 5.",
             "Item 1. Financial statements. Revenue 2,000",
             "Note 7 Debt. Our senior notes and the credit agreement; the term loan is secured.",
             "Item 1A. Risk factors. Our indebtedness could limit us.",
             "Item 2. Management's discussion. Liquidity and capital resources.",
             "Results of operations continued.",
             "Item 3. Market risk."]
    doc = _doc("10-Q", pages, "10q")
    got = U.filing_pages(doc)
    assert got == [3, 4, 5, 6]


# ------------------------------------------------------------------ price, yield, call

def test_price_and_yield_change_since_the_pitch():
    m = U.market_change(COUPON, MAT, CALLS, dt.date(2026, 10, 15), 101.0, 98.0, today=dt.date(2027, 2, 20))
    assert m.price_change == pytest.approx(-3.0)
    assert m.ytw_change_bp > 50
    assert m.now.ytm > m.pitch.ytm
    text = " ".join(m.readings())
    assert "fell 3.00 points" in text and "yield to worst rose" in text


def test_no_price_now_asks_for_one():
    m = U.market_change(COUPON, MAT, CALLS, dt.date(2026, 10, 15), 101.0, None, today=dt.date(2027, 2, 20))
    assert m.now is None and m.price_change is None
    assert "Enter today's price" in m.readings()[0]


def test_call_likelihood_high_when_the_bond_trades_above_its_call_price():
    m = U.market_change(COUPON, MAT, CALLS, dt.date(2026, 10, 15), 101.0, 102.5, today=dt.date(2028, 12, 20))
    odds = U.call_odds(COUPON, MAT, m.calls, m.now, m.today)
    assert odds.level == "High" and 0.40 <= odds.year1 < 0.8 and odds.year2 is None
    assert "current call price of 100" in odds.reasons[1]                    # par since June 2028
    assert odds.words == f"High ({odds.year1:.0%})"


def test_call_likelihood_low_when_refinancing_would_cost_more():
    m = U.market_change(COUPON, MAT, CALLS, dt.date(2026, 10, 15), 101.0, 92.0, today=dt.date(2027, 2, 20))
    odds = U.call_odds(COUPON, MAT, m.calls, m.now, m.today)
    assert odds.level == "Low" and odds.year1 < 0.15 and odds.year1 < odds.year2 < 0.6
    dear = U.call_odds(COUPON, MAT, m.calls, m.now, m.today, index=9.5)
    assert dear.year1 < odds.year1 and "Its 7.125% coupon is about 1.5 points below" in " ".join(dear.reasons)
    before = U.call_odds(COUPON, MAT, m.calls, U.market_change(COUPON, MAT, CALLS, dt.date(2026, 10, 15), 104.5,
                                                               None).pitch, dt.date(2026, 10, 15))
    assert "fell from Medium to Low" in U.call_reading(before, odds)


def test_a_call_gets_likelier_near_maturity_and_waits_for_the_first_call_date():
    from engine import call_chance as CC
    day = dt.date(2026, 10, 15)

    def one(years, wait=-1.0, price=100.5):
        on = lambda y: day + dt.timedelta(days=int(365.25 * y))                      # noqa: E731
        return CC.chance(price, 6.5, on(years), [(on(wait), 100.0)], day, 7.0)[0]
    assert one(2.2) > one(3.5) > one(6)
    assert one(6, wait=2.5) < 0.05 < one(6)
    assert one(3, price=88) < one(3, price=97) < one(3)
    assert one(1.0) == one(2.1)                                # nearer than the study reaches: held at its edge
    assert abs(CC.market_yield(dt.date(2026, 8, 1)) - CC.market_yield(dt.date(2026, 8, 1), 7.28)) < 0.2


def test_a_redemption_notice_beats_the_estimate_and_boilerplate_does_not():
    from engine import call_chance as CC
    may = "We may redeem the 7.125% Senior Notes due 2031 at any time at the prices below."
    other = "On January 5 the Company issued a notice of redemption for its 6.250% Senior Notes due 2028."
    says = "On January 5, 2027, the Company issued a notice of redemption for all of its 7 1/8% Senior Notes due 2031."
    assert CC.call_notice(COUPON, 2031, [_doc("10-Q", [may, other], "10q")]) is None
    m = U.market_change(COUPON, MAT, CALLS, dt.date(2026, 10, 15), 101.0, 98.0, today=dt.date(2027, 2, 20))
    odds = U.call_odds(COUPON, MAT, m.calls, m.now, m.today)
    assert U.announced(odds, COUPON, MAT, [_doc("10-Q", [may], "10q")]) is odds
    got = U.announced(odds, COUPON, MAT, [_doc("8-K", ["Item 8.01.", "Other events. " + says], "8k")])
    assert got.level == "High" and got.words == "Announced" and got.notice == (says, "8-K", 2)
    assert "page 2" in got.reasons[0]


def test_no_call_schedule_says_so():
    odds = U.call_odds(COUPON, MAT, [], None)
    assert odds.level == "No call" and "make-whole" in odds.reasons[0]


# ------------------------------------------------------------------ the AI file and reply

def _setup():
    deck = U.read_deck(_deck_bytes(), "XPO pitch.pptx")
    tenk = _doc("XPO 10-K FY2026 (SEC EDGAR)", ["Item 7. Management's discussion. Adjusted EBITDA was $1,610 "
                                                 "million for the year, up 9%.", "Item 8. Statements"], "10k")
    m = U.market_change(COUPON, MAT, CALLS, dt.date(2026, 10, 15), 101.0, 98.0, today=dt.date(2027, 2, 20))
    before = U.call_odds(COUPON, MAT, m.calls, m.pitch, m.pitch_date)
    after = U.call_odds(COUPON, MAT, m.calls, m.now, m.today)
    return deck, tenk, m, before, after


def test_the_reading_file_holds_the_pitch_the_filing_the_events_and_the_numbers():
    deck, tenk, m, before, after = _setup()
    nums = U.numbers_block("7.125% notes due 2031", m, before, after)
    text = U.reading_file([deck], tenk, None, None, [FILINGS[0]], [], nums)
    assert text.startswith("INSTRUCTIONS FOR THE AI")
    assert '<document file="XPO pitch.pptx"' in text and '<page number="2">' in text
    assert "Adjusted EBITDA was $1,610 million" in text
    assert "No earnings call transcript was provided" in text
    assert "8-K filed 2027-02-20: Material agreement, New debt" in text
    assert "yield to worst" in text and "Call likelihood now" in text


REPLY = {
    "company": "XPO", "bond": "7.125% notes due 2031", "pitch_date": "October 15, 2026", "new_period": "FY2026",
    "pitch_call": "Buy", "headline": "Still holds: EBITDA grew.", "thesis_changed": "no",
    "thesis_points": [{"point": "Leverage falling", "status": "holds", "evidence": "EBITDA up 9%: good for us.",
                       "sources": [{"file": "XPO pitch.pptx", "page": 1, "quote": "Net leverage of 2.1x and falling"},
                                   {"file": "XPO 10-K FY2026 (SEC EDGAR)", "page": 1,
                                    "quote": "Adjusted EBITDA was $1,610 million for the year"}]}],
    "risks": [{"risk": "Freight recession", "status": "unchanged", "what_changed": "nothing", "credit_impact": "none",
               "sources": [{"file": "XPO pitch.pptx", "page": 2, "quote": "Net leverage of 2.1x"}]}],
    "events": [], "metrics": [{"name": "EBITDA", "at_pitch": "1,552", "now": "1,610", "reading": "better",
                               "sources": [{"file": "web", "page": None, "quote": "x"}]}],
    "confidence": {"direction": "unchanged", "why": ["Numbers in line"]},
    "call_check": {"still_fits": True, "suggested": "Buy", "why": "Cheap and improving."},
    "watch_next": ["Q1 tonnage"]}


def test_the_reply_is_read_and_each_quote_checked_on_its_page():
    deck, tenk, m, before, after = _setup()
    u = U.read_reply("Here it is:\n```json\n" + json.dumps(REPLY) + "\n```", [deck, tenk])
    checks = [s.check for s in u.sources]
    assert checks == ["found", "found", "found on page 1", "web"]
    assert u.checked == (3, 3)
    assert u.problems == []
    memo = U.memo(u, m, before, after, "XPO", "7.125% notes due 2031", "10-K FY2026")
    assert "[HOLDS] Leverage falling" in memo and "fell 3.00 points" in memo and "3 of 3 quotes" in memo


def test_a_bad_quote_or_missing_section_is_flagged():
    deck, tenk, *_ = _setup()
    bad = dict(REPLY, risks=[], thesis_changed="maybe")
    bad["thesis_points"] = [dict(REPLY["thesis_points"][0], sources=[{"file": "XPO pitch.pptx", "page": 1,
                                                                    "quote": "Leverage of 5.0x and rising"}])]
    u = U.read_reply(json.dumps(bad), [deck, tenk])
    assert any("risks" in p for p in u.problems)
    assert any("thesis changed" in p for p in u.problems)
    assert any("1 of 2 quotes could not be found" in p for p in u.problems)


def test_wrong_pastes_get_plain_errors():
    with pytest.raises(U.ReplyError, match="empty"):
        U.read_reply("  ", [])
    with pytest.raises(U.ReplyError, match="file the app made"):
        U.read_reply(U.INSTRUCTIONS, [])
    with pytest.raises(U.ReplyError, match="stops partway"):
        U.read_reply('{"thesis_points": [{"point": "a"', [])


# ------------------------------------------------------------------ the Quarterly Review

def _update_report():
    from engine import pitch_update_pdf as P
    deck, tenk, m, before, after = _setup()
    reply = dict(REPLY, analysts=["A. Analyst", "B. Analyst"], metrics=[
        {"name": "Net leverage", "at_pitch": "2.1x", "now": "1.9x", "reading": "better", "sources": []},
        {"name": "FCCR", "at_pitch": "2.4x", "now": "2.2x", "reading": "worse", "sources": []},
        {"name": "Liquidity", "at_pitch": "$860mm", "now": "$900mm", "reading": "better", "sources": []}])
    u = U.read_reply(json.dumps(reply), [deck, tenk])
    return P, P.report(u, m, before, after, "Acme Freight", "7.125% notes due 2031", calls_text=CALLS,
                       today=dt.date(2027, 2, 20))


def test_the_report_has_the_facts_strip_and_sections_with_missing_info_marked():
    P, (h, sections) = _update_report()
    facts = dict(h.facts)
    assert facts["Analysts"] == "A. Analyst, B. Analyst"
    assert facts["Industry"] == P.MISSING and facts["CUSIP"] == P.MISSING and facts["Rating"] == P.MISSING
    assert facts["Price then / now"] == "101.00 / 98.00"
    assert facts["Our pitch"] == "BUY on Oct 15, 2026"
    assert h.report_name == "Quarterly Review" and h.date == "February 20, 2027"
    titles = [s.title for s in sections]
    assert titles == ["Investment Thesis, Then and Now", "Risks and Mitigants", "What This Quarter Changed",
                      "Price, Yield and Call Likelihood", "What It Means for the Pitch"]
    assert any("The thesis still holds." in p for p in sections[0].paragraphs)
    assert any("Missing info" in p for p in sections[0].paragraphs)           # no thesis_summary in the reply
    chart = sections[1].figures()[1]
    assert chart.categories == ["Net leverage", "FCCR"] and "hurdle for a buy is 1.50x" in chart.note
    assert sections[0].figures()[1].fmt == "{:.2f}%"
    assert P.number("$1,552mm") == 1552 and P.unit_of("2.1x") == "x" and P.unit_of("6.1%") == "%"


def test_the_update_pdf_fits_two_pages():
    P, (h, sections) = _update_report()
    made = P.render(h, sections)
    assert made.pdf.startswith(b"%PDF") and made.fits and made.pages <= 2
    long = sections + [P.RP.Section(f"Extra {i}", ["A long paragraph about the credit. " * 40] * 4)
                       for i in range(8)]
    made = P.render(h, long)
    assert made.pages <= 2                                     # the extra sections were shortened, then dropped


def test_the_reading_file_adds_the_quarters_other_uploaded_documents():
    deck, tenk, m, before, after = _setup()
    nums = U.numbers_block("7.125% notes due 2031", m, before, after)
    deckp = _doc("Q4 investor presentation.pdf", ["Investor presentation. Net leverage 1.9x at year end."],
                 "presentation")
    text = U.reading_file([deck], tenk, None, None, [], [], nums, extra=[deckp])
    assert '<document file="Q4 investor presentation.pdf"' in text and "Net leverage 1.9x" in text
    assert text.index("Net leverage 1.9x") < text.index("=== EVENTS SINCE THE PITCH ===")


def test_a_call_today_is_reported_on_its_own_not_as_the_yield_change():
    """XPO pitched at 104.50 in January (not callable yet), at 105.25 now (callable at 103.563 since June): the
    change since the pitch compares yields to the next call or maturity, and the call today gets its own line."""
    import datetime as dt
    from engine import pitch_update as U
    m = U.market_change(7.125, dt.date(2031, 6, 1), "2026-06-01 103.563%; 2027-06-01 101.781%; 2028-06-01 100%",
                        dt.date(2026, 1, 14), 104.5, 105.25, today=dt.date(2026, 12, 21))
    assert not m.now.worst.startswith("call today") and m.now.ytw > -0.02          # to June 2027: about -0.2%
    assert m.call_today is not None and m.call_today.ytw < -0.10
    text = " ".join(m.readings())
    assert "if the company called it today" in text and "1748" not in text
    assert abs(m.ytw_change_bp) < 600


FULL = dict(REPLY, thesis_changed="partly", thesis_summary="Falling leverage.",
            thesis_now="Leverage fell a year early. We should hold the bond. The yield is lower.",
            quarter_results=[{"name": "Revenue", "year_ago": "$1.92bn", "now": "$1,985 million", "sources": []},
                             {"name": "Adjusted EBITDA", "year_ago": "$303mm", "now": "$342mm", "sources": []},
                             {"name": "Net income", "year_ago": "-$5mm", "now": "$40mm", "sources": []}],
            deep_dive=[{"topic": "Margins grew", "finding": "Pricing covered lost volume. Cash rose. " * 3, "sources": []}] * 5,
            risks=[{"risk": "Labor cost", "status": "unchanged", "what_changed": "Flat.", "mitigant": "Insourcing.",
                    "mitigant_status": "holds", "mitigant_now": "Still in place.", "sources": []},
                   {"risk": "Freight recession", "status": "worse", "what_changed": "Tonnage fell 4%.",
                    "credit_impact": "Less cash.", "mitigant": "Liquidity of $860mm.", "mitigant_status": "stronger",
                    "mitigant_now": "Liquidity is $900mm.", "sources": []}],
            decision={"supports": ["Leverage is 1.9x"], "against": ["Tonnage fell 4%"]},
            recommendation={"action": "Add", "why": "Cheap for its rating. Leverage is falling. A third sentence."})


def _review(reply, **kw):
    from engine import pitch_update_pdf as P
    deck, tenk, m, before, after = _setup()
    u = U.read_reply(json.dumps(reply), [deck, tenk])
    return P, u, (u, m, before, after, "Acme Freight", "7.125% notes due 2031")


def test_the_review_covers_the_thesis_the_mitigants_and_the_quarter_without_an_opinion():
    from engine import report_docx as RD
    P, u, args = _review(FULL)
    header, made = P.make(*args, today=dt.date(2027, 2, 20))
    assert made.fits and made.pages <= 2
    text = RD.text_of(P.word(header, made))
    assert "At the pitch: Falling leverage." in text and "Leverage fell a year early. The yield is lower." in text
    assert text.index("Freight recession (worse)") < text.index("Labor cost (unchanged)")       # what moved comes first
    assert "Mitigant (stronger): Liquidity of $860mm. Liquidity is $900mm." in text
    assert "Margins grew: Pricing covered lost volume." in text
    assert "Supports the pitch's BUY call: Leverage is 1.9x." in text and "Tonnage fell 4%" in text
    for opinion in ("should hold", "Cheap for its rating", "suggested", "Confidence", "Add more", "opinion"):
        assert opinion not in text, opinion
    assert U.opinion(u) == ("Add more", "Cheap for its rating. Leverage is falling.")
    memo = U.memo(*args[:4], "Acme", "bond")
    assert "Cheap for its rating" not in memo and "suggest" not in memo.lower()


def test_a_reply_saved_before_the_new_questions_still_makes_the_review():
    P, u, args = _review(REPLY)
    header, made = P.make(*args)
    assert made.fits and U.opinion(u) == ("Add more", "Cheap and improving.")
    assert "Leverage falling (holds)" in made.sections[-1].paragraphs[0]              # from the reasons' own statuses


def test_results_against_a_year_ago_share_one_percent_scale():
    P, u, _ = _review(FULL)
    ch = P.year_chart(u)
    assert ch.categories == ["Revenue", "Adj. EBITDA"]                               # a loss a year ago has no % change
    assert [round(v, 1) for v in ch.series[0][1]] == [3.4, 12.9]
    assert P.amount("$1.2bn") == 1.2e9 and P.amount("$1,204 million") == 1.204e9 and P.amount("($45mm)") == -45e6


def test_advice_is_left_out_but_facts_about_the_fund_stay():
    assert U.no_advice("We should sell. Leverage rose.") == "Leverage rose."
    assert U.no_advice("Hold the bond. We would be repaid first.") == "We would be repaid first."
    assert U.no_advice("Management recommended a dividend.") == "Management recommended a dividend."
    assert U.no_advice("The buyback adds risk.") == "The buyback adds risk."


def test_a_long_review_is_shortened_to_two_pages_in_word_sizes():
    from engine import report_docx as RD
    long = "Pricing more than covered the volume the company lost in the quarter. " * 5
    reply = dict(FULL, thesis_points=[dict(REPLY["thesis_points"][0], evidence=long)] * 8,
                 deep_dive=[{"topic": "T", "finding": long}] * 8,
                 risks=[dict(FULL["risks"][1], what_changed=long, mitigant_now=long)] * 8)
    P, u, args = _review(reply)
    header, made = P.make(*args)
    assert made.fits and made.pages == 2 and made.body_size >= P.READABLE - 0.01 and len(made.sections) == 5
    look = RD.fitted(made)
    assert look.word_body == made.body_size and look.word_fitted and P.word(header, made)[:2] == b"PK"


def test_key_numbers_put_each_figure_on_one_row():
    deck, tenk, *_ = _setup()
    raw = dict(REPLY, metrics=[{"name": "Adj. EBITDA (LTM)", "at_pitch": "$1,248mm", "now": "$1,331mm", "reading": "better",
                                "sources": []},
                               {"name": "EBITDA margin", "at_pitch": "15%", "now": "16%", "reading": "better", "sources": []},
                               {"name": "Net leverage", "at_pitch": "2.4x", "now": "1.9x", "reading": "better", "sources": []}],
               quarter_results=[{"name": "Adjusted EBITDA", "year_ago": "$303mm", "now": "$342mm", "sources": []},
                                {"name": "Revenue", "year_ago": "$1.9bn", "now": "$2.0bn", "sources": []}])
    rows = U.key_numbers(U.read_reply(json.dumps(raw), [deck, tenk]))
    assert [r["name"] for r in rows] == ["Adj. EBITDA (LTM)", "EBITDA margin", "Net leverage", "Revenue"]
    assert (rows[0]["now"], rows[0]["year_ago"], rows[0]["quarter"]) == ("$1,331mm", "$303mm", "$342mm")
    assert rows[1]["quarter"] is None and rows[3]["at_pitch"] is None and rows[3]["quarter"] == "$2.0bn"


def test_new_is_blue_not_red_in_the_review():
    from engine import pitch_update_pdf as P
    deck, tenk, *_ = _setup()
    raw = dict(REPLY, risks=[dict(REPLY["risks"][0], status="new", mitigant_status="new")])
    t = P.risk_table(U.read_reply(json.dumps(raw), [deck, tenk]))
    assert t.colours == {(0, 1): "new", (0, 2): "new"}


@pytest.mark.parametrize("said, want", [
    ("Ba1 / BB+ / BBB-", "Ba1 / BB+ / BBB-"),
    ("Ba1 / BB+ / NR", "Ba1 / BB+ / NR"),
    ("Ba1 / BB+ (upgraded from Ba2 in January 2027)", "Ba1 / BB+"),
    ("Ba2 (Moody's), BB (S&P) and BB+ (Fitch) at the pitch; S&P raised it to BB+ in January", "Ba2 / BB+ / BB+"),
    ("Moody's Ba2, S&P BB, Fitch BB+ at the pitch. Moody's upgraded it to Ba1 on January 9, 2027.", "Ba1 / BB / BB+"),
    ("Ba2/BB at the pitch, now Ba1/BB+", "Ba1 / BB+"),
    ("Fitch: BB-. A downgrade is possible.", "– / – / BB-"),
    ("NR / B+ / NR", "NR / B+ / NR"), ("not stated", ""), ("", "")])
def test_the_rating_line_holds_only_the_ratings(said, want):
    assert U.ratings(U.Update({"rating": said}, [], [])) == want


def test_a_rating_change_is_told_later_in_the_review():
    why = "Moody's raised the notes to Ba1 from Ba2 on January 9, 2027 because leverage fell."
    from engine import report_docx as RD
    for reply in (dict(FULL, rating="Ba1 / BB+ / BBB-", rating_change={"what": why, "sources": []}),
                  dict(FULL, rating="Ba2 / BB+ / BBB- at the pitch. " + why)):
        P, u, args = _review(reply)
        header, made = P.make(*args)
        assert dict(header.facts)["Rating"] == "Ba1 / BB+ / BBB-"
        text = RD.text_of(P.word(header, made))
        assert text.index("What This Quarter Changed") < text.index(why) and text.count(why) == 1
    assert U.rating_change(U.Update({"rating": "Ba1 / BB+", "rating_change": {"what": "No change"}}, [], [])) == ""
