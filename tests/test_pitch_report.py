"""The pitch report: a standard two-page PDF of the whole pitch (engine/pitch_report.py on the shared page look in
engine/report_pdf.py). Every part comes from the app's results, the credit story, the AI's checked paragraphs or the
team's own inputs; anything missing says "Missing info"."""

import io
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from engine import credit_story as cs
from engine import deck_writer as W
from engine import documents as D
from engine import pitch_report as P
from engine import report_pdf as R
from engine import slides as deck

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures"
DOCS_DIRS = [FIX / "segments" / "docs", FIX / "guidance" / "docs"]
FACTS = {"issuer": "XPO, Inc.", "security": "Senior unsecured", "coupon": "7.125%", "maturity": "06/01/2031",
         "amount": "$450mm", "ratings": "S&P BB+"}


@pytest.fixture(scope="module")
def docs():
    return [D.load(d, p.stem) for d in DOCS_DIRS for p in sorted(d.glob("*.json"))]


@pytest.fixture(scope="module")
def export():
    return json.loads((FIX / "pitch_report" / "xpo_export.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def story(docs):
    return cs.combine([cs.read_part((FIX / "credit_story" / f"xpo_part{n}.json").read_text(encoding="utf-8"),
                                    docs, (set(), set())) for n in (1, 2)])


@pytest.fixture(scope="module")
def allowed(export):
    secs = deck.sections(list(export["tables"]), dict(export["notes"]), dict(export["charts"]))
    return W.allowed_numbers(secs, FACTS)


@pytest.fixture(scope="module")
def writing(docs, allowed):
    return P.read_reply((FIX / "pitch_report" / "xpo_report.json").read_text(encoding="utf-8"), docs, allowed)


def text_of(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)


def test_numbers_are_read_from_the_apps_cells():
    assert P.number("4.58x") == 4.58
    assert P.number("-$718mm") == -718
    assert P.number("$1,406mm") == 1406
    assert P.number("24.3%") == 24.3
    assert P.number("$1.2bn") == 1200
    assert P.number("nothing due") is None
    assert P.number("—") is None


def test_the_xpo_example_paragraphs_all_check_out(writing):
    assert set(writing.texts) >= {"company", "revenue", "industry", "management", "capital_allocation", "outlook",
                                  "outperforms", "lags"}
    assert writing.problems() == []


def test_a_wrong_number_is_marked_to_check(docs, allowed):
    bad = {"report": {"company": {"text": "XPO serves about 99,000 customers.", "sources": [
        {"document": "XPO 2025 10-K.pdf", "page": 5, "quote": "approximately 55,000 customers"}]}}}
    w = P.read_reply(json.dumps(bad), docs, allowed)
    assert w.problems() and w.problems()[0][0] == "company"


def test_a_reply_that_is_not_the_reports_is_refused(docs, allowed):
    with pytest.raises(cs.ReplyError):
        P.read_reply("hello", docs, allowed)
    with pytest.raises(cs.ReplyError):
        P.read_reply('{"part": 1, "story": {}}', docs, allowed)


def test_the_full_xpo_report_is_two_pages_with_every_section(export, story, writing):
    team = P.Team(analysts="A. Analyst, B. Analyst", industry="Trucking: LTL", company="XPO, Inc.",
                  bond="7.125% Senior Notes due 2031", call="Buy", scorecard="Ba1")
    made = P.build(export, FACTS, story, writing, team)
    assert made.fits and made.pages == 2
    text = text_of(made.pdf)
    for title in ("Recommendation, Thesis and Scorecard", "Company Overview and Revenue", "Recent Events",
                  "Bond Terms and Covenants", "FCCR, Key Ratios and the Downside", "Major Risks and Mitigants",
                  "Debt Maturities and Liquidity", "Recovery and Expected Loss", "Fair Price and Relative Value",
                  "Industry and Peers", "Management and Capital Allocation", "Until Maturity"):
        assert title in text
    assert "Page 1 of 2" in text and "Page 2 of 2" in text
    assert "Virginia Tech CREDIT" in text
    assert "A. Analyst" in text and "Trucking: LTL" in text
    flat = " ".join(text.split())                           # the PDF breaks lines anywhere
    assert "FCCR test (passes)" in text and "1.50x in the base case and 1.25x in the downside" in flat
    assert "1.25x downside floor" in flat                   # the downside judged on its own floor, not 1.50x
    assert "24.3%" in text and "publish as 20%" in text     # recovery, from the app's results; S&P rounds down to 5%
    assert "Callable now at 103.563%" in text or "No call until" in text   # the call schedule as it stands, not cut
    assert "Ba1" in text and "high yield" in text           # the scorecard and what it means
    assert "Yellow" in text                                 # a recent event, from the credit story
    assert "183bp" in text and "94th percentile" in text    # fair price: the BB+ benchmark and its 3 years


def test_the_buy_test_uses_the_lowest_fccr_ahead_in_each_case(export):
    v = P.fccr_view(P.Results(export))
    assert v["Base case"]["low"] == pytest.approx(4.58) and v["Base case"]["when"] == "LTM"
    assert v["Downside case"]["low"] == pytest.approx(2.45) and v["Downside case"]["when"] == "2028P"
    assert "2023A" not in v["Base case"]["cols"]           # history does not count against a buy


def test_what_is_missing_says_missing_info(export):
    secs = P.sections(export, {}, None, None, P.Team())
    gaps = P.gaps(secs)
    where = {g[0] for g in gaps}
    assert "Recommendation, Thesis and Scorecard" in where   # no story, no AI reply, no scorecard
    assert "Company Overview and Revenue" in where
    assert "Recent Events" in where                          # no credit story
    assert "Fair Price and Relative Value" in where          # no OAS or Bloomberg inputs typed
    made = P.build(export, {}, None, None, P.Team())
    assert made.fits
    assert "Missing info" in text_of(made.pdf)


def test_an_empty_app_still_makes_a_report():
    made = P.build({}, {}, None, None, P.Team(company="Acme Corp"))
    assert made.pages >= 1 and made.pdf.startswith(b"%PDF")
    assert "Missing info" in text_of(made.pdf)


def test_the_shared_page_look_marks_gaps_and_numbers_pages():
    h = R.Header("Acme Corp 6% Notes due 2030", "Quarterly Pitch Update", [("Analysts", R.missing())],
                 report_name="Quarterly Pitch Update")
    secs = [R.Section("One", ["**Lead:** words " * 40, R.missing("price")],
                      R.Chart("FCCR", ["2026P", "2027P"], [("Base", [2.0, 2.5])], fmt="{:.1f}x",
                              refs=[(1.5, "1.50x")])),
            R.Section("Two", ["Text"], R.SmallTable("T", ["A", "B"], [["x", "y"]])),
            R.Section("Three", ["Text"], R.Tiles("", [("a", "1", ""), ("b", R.missing(), "")])),
            R.Section("Four", ["Text"], R.Chart("Stack", ["2028", "2029"], [("x", [1, None]), ("y", [2, 3])],
                                                kind="stacked"))]
    made = R.build(h, secs)
    text = text_of(made.pdf)
    assert "Missing info (price)" in text and "Page 1 of 1" in text and "Quarterly Pitch Update" in text


def test_the_page_look_lives_in_one_place():
    look = R.Look(maroon="#000000", body_size=8.0)
    made = R.build(R.Header("T"), [R.Section("S", ["x"])], look=look)
    assert made.body_size == 8.0


def test_a_long_report_shrinks_to_fit_two_pages():
    secs = [R.Section(f"S{i}", ["words " * 160]) for i in range(16)]
    made = R.build(R.Header("T"), secs)
    assert made.body_size < R.LOOK.body_size and made.pages <= 3


def test_ratings_are_explained_in_plain_words():
    assert "high yield" in P.rating_meaning("Ba1")
    assert "high yield" in P.rating_meaning("BB+")
    assert "investment grade" in P.rating_meaning("Baa3")
    assert P.rating_meaning("") == ""


def test_the_ai_file_carries_the_instructions_results_and_documents(docs, story, export):
    secs = deck.sections(list(export["tables"]), dict(export["notes"]), dict(export["charts"]))
    text = P.report_file("XPO, Inc.", "7.125% Senior Notes due 2031", docs, secs, FACTS, call="Buy",
                         maturity="06/01/2031", story=story)
    assert text.startswith("INSTRUCTIONS FOR THE AI: THE PITCH REPORT FOR XPO, Inc.")
    assert "THE CREDIT WIZARD RESULTS" in text and "<document name=" in text
    assert "THE TEAM'S CREDIT STORY" in text
    assert "THE CREDIT STORY FOR" not in text                # the story's own instructions are not repeated


def test_fair_price_uses_the_teams_bloomberg_inputs_when_typed(export):
    facts = dict(FACTS, spread="+215 bp OAS", clean_price=98.5)
    sec = P.fair_price_section(P.Results(export), facts)
    text = " ".join(sec.paragraphs)
    assert "+215 bp OAS against 183bp" in text and "32bp wider" in text
    rows = dict((r[0], r[1]) for r in sec.figure.rows)
    assert rows["Our bond's spread"] == "+215 bp OAS"
    assert "Missing info" in rows["Fair vs. today's clean price"]      # the five inputs not all typed


def test_a_long_report_makes_the_charts_shorter_before_giving_up():
    secs = [R.Section(f"S{i}", ["words " * 70], R.Chart("C", ["a", "b"], [("x", [1, 2])], height=2.0 * R.inch))
            for i in range(9)]
    made = R.build(R.Header("T"), secs)
    assert made.body_size < R.LOOK.smallest + R.LOOK.step      # the text went as small as it goes first
    assert R._CHART_K[0] == 1.0                                  # and the charts are back to full size after


def test_the_call_schedule_box_says_where_the_calls_stand_today():
    import datetime as dt
    text = ("No call until June 1, 2026 (3 years for this 8-year bond); then 103.563% (par + half the coupon), "
            "101.781% from June 2027, and par from June 2028. Callable now at 103.563%.")
    assert P.call_summary(text, "06/01/2031", dt.date(2026, 12, 23)) == \
        "Callable now at 103.563%; 101.781% from Jun 2027, par from Jun 2028"
    assert P.call_summary(text, "06/01/2031", dt.date(2025, 12, 23)) == \
        "No call until Jun 1, 2026, then 103.563%; 101.781% from Jun 2027, par from Jun 2028"
    assert P.call_summary(text, "06/01/2031", dt.date(2029, 1, 1)) == "Callable now at par"
    words = P.call_summary("Make-whole at T+50 until the first call date, then a declining premium as set out", "")
    assert words.endswith("then a...") and len(words) <= 65          # no dates: cut at a word, not mid-word


def test_the_downside_is_judged_against_1_25x_and_the_base_against_1_50x():
    assert P.BUY_FCCR == {"base": 1.50, "downside": 1.25}
    from engine import commentary
    assert P.BUY_FCCR == commentary.FCCR_BUY                # the same floors as every other tab


def test_a_reply_at_every_word_limit_still_fits_two_pages(export, story):
    """The AI is told how long each text may be: with all of them that long the report must keep its two pages."""
    from engine import credit_story as C
    line = "Revenue grew **4%** in 2025 as pricing held while volumes slipped, so free cash flow still covered interest and " \
           "lenders keep a cushion if demand weakens further next year. "
    words = lambda n: " ".join((line * 5).split()[:n]) + "."
    pt = lambda n: C.Point(text=words(n))
    w = P.Writing({k: pt(P.WORDS) for k in P.TEXTS}, [pt(25) for _ in range(4)],
                  [P.ReportRisk(r, pt(25), "Medium", words(15)) for r in ("Refinancing", "Demand", "Payouts", "Competition")])
    made = P.build(export, FACTS, story, w, P.Team("A. Analyst", "Trucking", "XPO, Inc.", "7.125% Senior Notes due 2031", "Buy", "Ba1"))
    assert made.fits and made.pages == 2
