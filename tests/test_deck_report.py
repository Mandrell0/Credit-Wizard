"""The pitch report from the team's own slide deck (engine/deck_report.py): reading .pptx and PDF decks, pulling
what the report needs, the optional AI reading (checked against the slides), and the report built through the same
builder as the Pitch Report tab. The sample decks are made in tests/deck_samples.py for a made-up company."""

import io
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from deck_samples import SLIDES, make_pdf, make_pptx
from engine import deck_report as DR
from engine import documents as D
from engine import pitch_report as P

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module", params=["pptx", "pdf"])
def deck(request):
    data = make_pptx() if request.param == "pptx" else make_pdf()
    return DR.read(data, f"acme_pitch.{request.param}")


@pytest.fixture(scope="module")
def pptx_deck():
    return DR.read(make_pptx(), "acme_pitch.pptx")


def text_of(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)


# ------------------------------------------------------------------------------------------------ reading

def test_both_formats_read_one_page_per_slide_with_titles(deck):
    assert deck.doc.page_count == len(SLIDES)
    assert deck.titles[0].startswith("Acme Freight, Inc. 6.875% Senior Notes due 2030")
    assert deck.titles[12] == "Key Risks and Mitigants"
    assert deck.kind in ("PowerPoint", "PDF")


def test_pdf_tables_keep_their_cells_apart():
    d = DR.read(make_pdf(), "acme.pdf")
    assert "Coupon | 6.875%" in d.doc.page(3).text
    assert "CREDIT | Virginia Tech" not in d.doc.page(3).text        # the footer on every slide is taken out


def test_files_it_cannot_read_get_a_plain_reason():
    with pytest.raises(D.DocumentError, match="old PowerPoint"):
        DR.read(b"\xd0\xcf\x11\xe0" + b"0" * 100, "old.ppt")
    with pytest.raises(D.DocumentError, match="not a PowerPoint"):
        DR.read(b"hello world", "notes.txt")
    with pytest.raises(D.DocumentError):
        DR.read(b"PK\x03\x04 not really a pptx", "broken.pptx")


def test_slide_titles_say_what_each_slide_is_for():
    assert DR.kind_of("Key Risks and Mitigants") == "risks"
    assert DR.kind_of("Investment Thesis") == "thesis"
    assert DR.kind_of("Management Team") == "management"
    assert DR.kind_of("Revenue Breakdown") == "revenue"
    assert DR.kind_of("Peer Comparison") == "peers"
    assert DR.kind_of("Company Overview") == "company"
    assert DR.kind_of("Appendix: Covenant Detail") == ""


def test_periods_read_as_the_report_reads_them():
    assert DR.period("2026E") == "2026P"
    assert DR.period("FY25A") == "2025A"
    assert DR.period("LTM") == "LTM"
    assert DR.period("2027P") == "2027P"
    assert DR.period("Metric") == ""


# ------------------------------------------------------------------------------------------------ the app's reading

def test_the_bond_and_team_inputs_are_pulled(deck):
    v = DR.pull(deck).values
    assert v["company"] == "Acme Freight, Inc."
    assert v["bond"] == "6.875% Senior Notes due 2030"
    assert v["call"] == "Buy"
    assert v["coupon"] == "6.875%"
    assert v["amount"] == "$500mm"
    assert v["maturity"] == "06/15/2030"                 # the labelled date beats the year in the bond's name
    assert v["security"] == "Senior unsecured"
    assert v["price"] == "98.50"
    assert v["ytw"] == "7.210%"
    assert v["spread"] == "+285 bp OAS"
    assert v["ratings"] == "Moody's B1 / S&P BB-"
    assert v["call_schedule"].startswith("Non-call until 06/15/2027")
    assert v["analysts"] == "Jane Doe, Raj Patel"
    assert v["industry"] == "Trucking and logistics"
    assert v["scorecard"] == "Ba3"


def test_the_paragraphs_thesis_risks_and_events_are_pulled(deck):
    p = DR.pull(deck)
    assert p.texts["company"].startswith("Acme Freight is the fourth largest")
    assert "78% of revenue" in p.texts["revenue"]
    assert "Pat Smith" in p.texts["management"]
    assert "buybacks" in p.texts["capital_allocation"]
    assert "3% a year" in p.texts["outlook"]                  # not the projections table
    assert "84%" in p.texts["outperforms"] and "1.0x" in p.texts["lags"]
    assert all(len(t.split()) <= DR.WORDS + 1 for t in p.texts.values())
    assert p.thesis[0] == "**Strong free cash flow.** FCF of $410mm covers interest 3.2 times."
    assert [r["risk"] for r in p.risks] == ["Freight recession", "Debt-funded acquisition", "Labor costs"]
    assert [r["likelihood"] for r in p.risks] == ["Medium", "Low", "High"]
    assert p.risks[0]["mitigant"].startswith("Variable cost base")
    assert [e["when"] for e in p.events] == ["March 2026", "August 2026"]
    assert p.where["risks"] == 13 and p.where["texts.management"] == 7


def test_figures_are_pulled_by_case_and_year(deck):
    f = DR.pull(deck).figures
    assert f["fccr"]["Base case"] == {"2025A": 2.9, "2026P": 3.1, "2027P": 3.4, "2028P": 3.7}
    assert f["fccr"]["Downside case"]["2027P"] == 1.8
    assert f["net_leverage"]["Downside case"]["2027P"] == 4.2
    assert f["recovery"] == 45.0
    assert f["default_chance"] == "1.5%" and f["expected_loss"] == "0.8%"


def test_a_risk_slide_in_bullets_is_read_too():
    risks = DR.risks_of(["Freight recession: volumes fall and EBITDA drops", "Mitigant: variable cost base",
                         "Likelihood: Medium", "Labor costs: wages rise faster than prices"], [])
    assert risks[0] == {"risk": "Freight recession", "text": "Volumes fall and EBITDA drops.",
                        "likelihood": "Medium", "mitigant": "Variable cost base."}
    assert risks[1]["risk"] == "Labor costs" and risks[1]["likelihood"] == ""


def test_a_thin_slide_uses_its_speaker_notes():
    slides = [("Management", ["Pat Smith, CEO"], None,
               "Pat Smith has run the company since 2019 and owns 1.2% of the shares. The CFO joined in 2021.")]
    p = DR.pull(DR.read(make_pptx(slides), "thin.pptx"))
    assert "Pat Smith has run the company since 2019" in p.texts["management"]


def test_a_deck_with_nothing_the_report_uses_finds_nothing_and_does_not_fail():
    p = DR.pull(DR.read(make_pptx([("Thank you", ["Questions?"], None, "")]), "empty.pptx"))
    assert not (p.texts or p.thesis or p.risks or p.figures)
    made = DR.build(p)
    assert made.pages >= 1 and "Missing info" in text_of(made.pdf)


def test_no_company_wording_in_the_code():
    src = open(DR.__file__, encoding="utf-8").read()
    for word in ("Acme", "XPO", "LTL", "Freight"):
        assert word not in src


# ------------------------------------------------------------------------------------------------ the AI's reading

def reply(**over) -> str:
    rep = {"deck": {
        "company": "Acme Freight, Inc.", "bond": "6.875% Senior Notes due 2030", "analysts": "Jane Doe, Raj Patel",
        "industry": "Trucking", "call": "buy", "scorecard": "Ba3", "scorecard_note": "",
        "terms": {"security": "Senior unsecured", "coupon": "6.875%", "amount": "$500mm", "maturity": "06/15/2030",
                  "price": "98.50", "ytw": "7.21%", "spread": "+285 bp OAS", "ratings": "Moody's B1 / S&P BB-"},
        "texts": {"company": {"text": "Acme Freight is the fourth largest LTL carrier, with **290** terminals.",
                              "sources": [{"document": "acme_pitch.pptx", "page": 4,
                                           "quote": "carrier in North America with 290 terminals"}]},
                  "revenue": {"text": "LTL is **78%** of revenue.",
                              "sources": [{"document": "acme_pitch.pptx", "page": 4,
                                           "quote": "Revenue of $5.2bn in 2025"}]}},
        "thesis": [{"text": "FCF of **$410mm** covers interest 3.2 times.",
                    "sources": [{"document": "acme_pitch.pptx", "page": 2,
                                 "quote": "FCF of $410mm covers interest 3.2 times"}]}],
        "risks": [{"risk": "Freight recession", "text": "EBITDA drops by $300mm.", "likelihood": "Medium",
                   "mitigant": "Variable cost base",
                   "sources": [{"document": "acme_pitch.pptx", "page": 13, "quote": "EBITDA drops by $300mm"}]}],
        "events": [],
        "figures": {"fccr": {"base": {"2026E": 3.1, "2027E": 3.4}, "downside": {"2026E": 2.1, "2027E": 1.8}},
                    "net_leverage": {}, "recovery": 45, "expected_loss": "0.8%"},
        "slides": {"coupon": 3, "fccr": 10}}}
    rep["deck"].update(over)
    return "```json\n" + json.dumps(rep) + "\n```"


def test_the_ai_file_holds_every_slide_numbered(pptx_deck):
    f = DR.deck_file(pptx_deck, "Acme Freight, Inc.", "6.875% Senior Notes due 2030")
    assert f.startswith("INSTRUCTIONS FOR THE AI: A PITCH REPORT FROM THE TEAM'S SLIDE DECK FOR Acme Freight")
    assert f.count("<page number=") == len(SLIDES)
    assert '<page number="13" title="Key Risks and Mitigants">' in f
    assert "acme_pitch.pptx" in f


def test_the_ai_reply_is_checked_against_the_slides(pptx_deck):
    got = DR.read_reply(reply(), pptx_deck)
    assert got.by == "ai" and got.values["call"] == "Buy"
    assert got.texts["company"].startswith("Acme Freight is the fourth largest")
    assert "texts.company" not in got.problems                    # 290 is in its quote, on slide 4
    assert "78" in got.problems["texts.revenue"]                   # 78% is not in the quote it gave
    assert got.thesis == ["FCF of **$410mm** covers interest 3.2 times."] and "thesis.0" not in got.problems
    assert got.figures["fccr"]["Base case"] == {"2026P": 3.1, "2027P": 3.4}
    assert got.where["coupon"] == 3 and got.where["figures.fccr"] == 10
    assert not [k for k in got.problems if k.startswith("figures") or k in DR.FACT_KEYS]


def test_numbers_the_ai_made_up_are_flagged(pptx_deck):
    bad = reply(terms={"coupon": "7.250%"}, figures={"recovery": 61})
    got = DR.read_reply(bad, pptx_deck)
    assert got.problems["coupon"] == "this number is not on any slide"
    assert got.problems["figures.recovery"] == "this number is not on any slide"


def test_replies_that_cannot_be_used_say_why(pptx_deck):
    with pytest.raises(DR.ReplyError, match="empty"):
        DR.read_reply("  ", pptx_deck)
    with pytest.raises(DR.ReplyError):
        DR.read_reply(DR.deck_file(pptx_deck), pptx_deck)
    with pytest.raises(DR.ReplyError) as e:
        DR.read_reply('{"deck": {"company": "Acme", "texts": {"company": {"text": "abc"', pptx_deck)
    assert "stops partway" in e.value.problems[0]
    with pytest.raises(DR.ReplyError, match="no \"deck\""):
        DR.read_reply('{"report": {}}', pptx_deck)


def test_the_ai_reading_wins_and_the_apps_fills_the_rest(pptx_deck):
    app = DR.pull(pptx_deck)
    both = DR.merge(app, DR.read_reply(reply(), pptx_deck))
    assert both.values["industry"] == "Trucking"                       # the AI's
    assert both.texts["management"] == app.texts["management"]         # the app's (the AI left it out)
    assert both.thesis == ["FCF of **$410mm** covers interest 3.2 times."]
    assert both.risks[0]["risk"] == "Freight recession" and len(both.risks) == 1
    assert both.figures["net_leverage"] == app.figures["net_leverage"]
    assert DR.merge(app, None) is app


# ------------------------------------------------------------------------------------------------ the report

def test_the_report_is_built_from_the_deck_alone(pptx_deck):
    made = DR.build(DR.pull(pptx_deck))
    assert made.pages == 2 and made.fits
    t = text_of(made.pdf)
    assert "Acme Freight, Inc. 6.875% Senior Notes due 2030" in t
    assert "Jane Doe, Raj Patel" in t and "BUY" in t and "Ba3" in t
    assert "Strong free cash flow" in t                         # the thesis
    assert "Freight recession" in t and "Yearly contract repricing" in t   # the risks table
    assert "March 2026" in t                                    # recent events
    assert "1.80x" in t and "passes" in t                       # FCCR against the 1.50x floor, from the deck
    assert "45.0%" in t and "0.8% a year" in t                  # recovery and expected loss
    assert "Non-call until 06/15/2027" in t                     # call schedule
    assert "Pat Smith" in t and "Operating ratio of 84%" in t


def test_the_apps_own_results_come_first(pptx_deck):
    export = json.loads((ROOT / "fixtures" / "pitch_report" / "xpo_export.json").read_text(encoding="utf-8"))
    p = DR.pull(pptx_deck)
    merged = DR.export_from(p.figures, export, p.values["call_schedule"])
    added = merged["tables"][len(export["tables"]):]             # only what the app has none of
    assert [t["title"] for t in added] == ["Expected loss and market-implied default"]
    assert [r["cells"][0]["text"] for r in added[0]["rows"]] == ["1.5%", "55.0%", "0.8%"]
    t = text_of(DR.build(p, app_export=export).pdf)
    assert "the team's estimate, from its deck" not in t         # the app's recovery, not the deck's
    assert "24.3%" in t


def test_fccr_shows_only_with_both_cases():
    only_base = {"fccr": {"Base case": {"2026P": 3.0, "2027P": 3.2}}}
    assert DR.export_from(only_base)["tables"] == []
    both = {"fccr": {"Base case": {"2026P": 3.0}, "Downside case": {"2026P": 2.0}}}
    tabs = DR.export_from(both)["tables"]
    assert [t["sheet"] for t in tabs] == ["Base case", "Downside case"]
    assert P.fccr_view(P.Results({"tables": tabs}))["Downside case"]["low"] == 2.0


def test_the_checked_fields_become_the_builders_inputs():
    vals = {"company": "Acme", "bond": "6.875% Notes due 2030", "call": "hold", "price": "98.5 (clean)",
            "coupon": "6.875%", "analysts": " A.  Analyst "}
    facts = DR.facts_from(vals)
    assert facts == {"issuer": "Acme", "coupon": "6.875%", "price": "98.5 (clean)", "clean_price": 98.5}
    team = DR.team_from(vals)
    assert team.call == "Hold" and team.analysts == "A. Analyst"
    w = DR.writing_from({"company": "Does things.", "lags": ""}, ["One", ""], [{"risk": "R", "text": "T",
                                                                             "likelihood": "high"}],
                        {"texts.company": "not in its quote"})
    assert list(w.texts) == ["company"] and w.problems()[0][2] == "not in its quote"
    assert [p.text for p in w.thesis] == ["One"] and w.risks[0].likelihood == "High"
    assert DR.story_from([]) is None
    assert DR.story_from([{"when": "May 2026", "what": "refinanced", "meaning": ""}]).events[0].when == "May 2026"
