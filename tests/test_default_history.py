"""Milestone 7: why companies in your industry defaulted (engine, data checks and the Results section)."""
import importlib.util
import json
import re

import pytest

from conftest import ROOT
from engine import default_history as dh
from conftest import needs_bloomberg

DEFAULTS = dh.load_defaults()


def test_industry_codes_map_to_groups():
    assert dh.industry_of_sic("4700") == "Transportation"        # XPO on EDGAR
    assert dh.industry_of_sic(4731) == "Transportation"
    assert dh.industry_of_sic(7510) == "Transportation"           # car rental (Hertz)
    assert dh.industry_of_sic(4512) == "Transportation"           # airlines
    assert dh.industry_of_sic(1311) == "Oil and gas"
    assert dh.industry_of_sic(4911) == "Utilities and power"
    assert dh.industry_of_sic(8062) == "Healthcare"
    assert dh.industry_of_sic(None) is None
    assert len(dh.INDUSTRIES) >= 15


def test_xpo_industry_comes_from_the_saved_code_without_internet():
    found = dh.lookup_sic("XPO, Inc.", online=False)
    assert found["sic"] == "4700" and dh.industry_of_sic(found["sic"]) == "Transportation"


def test_rating_marks_the_right_grade():
    assert dh.grade_of("BB+") == "BB"
    assert dh.grade_of("B-") == "B"
    assert dh.grade_of("CCC+") == dh.grade_of("CC") == "CCC/C"
    assert dh.grade_of("n.a.") is None and dh.grade_of("") is None
    rates = dict(dh.rate_rows(dh.sp_table()))
    assert [g for g in rates] == dh.GRADES
    assert rates["BB"][1] == 0.67 and rates["BB"][10] == 12.90      # S&P 2024 study, table 12
    assert dh.modifier_rates(dh.sp_table(), "BB+")[1] == 0.37       # table 13


@needs_bloomberg
def test_top_reasons_add_up_and_show_the_count():
    top, total = dh.top_reasons(DEFAULTS, "Transportation")
    assert total == len([d for d in DEFAULTS if d.industry == "Transportation" and d.main_reason]) == 9
    assert len([d for d in DEFAULTS if d.industry == "Transportation"]) > total          # the rest not yet looked up
    assert len(top) <= 5
    counts = [k for _, k, _ in top]
    assert counts == sorted(counts, reverse=True)
    assert all(abs(p - 100 * k / total) < 1e-9 for _, k, p in top)
    assert sum(counts) <= total


@needs_bloomberg
def test_recent_defaults_are_newest_first_and_in_the_industry():
    rec = dh.recent(DEFAULTS, "Transportation")
    assert len(rec) == 5
    dates = [d.date for d in rec]
    assert dates == sorted(dates, reverse=True)
    newer_elsewhere = [d for d in DEFAULTS if d.industry == "Transportation" and d.date > rec[-1].date]
    assert len(newer_elsewhere) == 4
    assert rec[0].company == "Brightline East LLC"            # a private company: added from bloomberg_extra.csv
    assert any(d.company.startswith("Spirit") for d in rec)


def test_every_default_has_a_paragraph_and_a_quote_found_on_its_page():
    spec = importlib.util.spec_from_file_location("build_dataset", ROOT / "defaults" / "scripts" / "build_dataset.py")
    bd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bd)
    data = json.loads((ROOT / "defaults" / "transport_reasons.json").read_text(encoding="utf-8"))
    problems = []
    for r in data["defaults"]:
        assert len(re.findall(r"[.!?](\s|$)", r["paragraph"])) >= 3, r["id"]        # 3-5 sentences
        assert r["reason_source"]["quote"] and r["reason_source"]["page"], r["id"]
        bd.check(r["reason_source"], problems, r["id"])
        bd.check(r.get("recovery_source"), problems, r["id"] + " recovery")
        for s in r.get("secondary_sources", []):
            bd.check(s, problems, r["id"] + " secondary")
    assert problems == []


def test_every_default_is_since_2010_and_hand_research_has_a_known_reason():
    for d in DEFAULTS:
        assert int(d.date[:4]) >= dh.START_YEAR
        if d.extra.get("paragraph"):                # the hand-researched transportation set
            assert d.main_reason and d.paragraph and d.reason_source


streamlit_testing = pytest.importorskip("streamlit.testing.v1")


def _run(industry=None):
    at = streamlit_testing.AppTest.from_file(str(ROOT / "app.py"), default_timeout=180)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    if industry:
        at.session_state["default_industry"] = industry
    at.run()
    return at


def _text(html):
    html = re.sub(r"<span class='tt'>.*?</span>", "", html)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


@needs_bloomberg
def test_section_has_its_own_tab_with_xpo_rating_marked():
    at = _run()
    assert at.tabs[4].label == "Defaults"
    heads = [s.value for s in at.tabs[4].subheader]
    assert heads[0] == "Why US companies in your industry defaulted"
    assert at.selectbox(key="default_industry").value == "Transportation"
    tables = [str(m.value) for m in at.markdown if str(m.value).startswith("<table class='ct'>")]
    grade = next(t for t in tables if "◀ your bond" in t)
    assert "BB+ ◀ your bond 0.37% 1.89% 3.77% 7.62%" in _text(grade)       # XPO is BB+: its own notch
    assert "AA- " in _text(grade) and "B- " in _text(grade)                # every notch, investment grade too
    assert any("1981 to 2024" in str(c.value) and "table 13" in str(c.value) for c in at.caption)
    reasons = _text(next(t for t in tables if "Main reason" in t))
    assert "Total 100% 9" in reasons
    recent = next(t for t in tables if ">Economy<" in t)
    assert ">Rating at issue<" in recent
    assert "Spirit Airlines" in _text(recent) and "Spirit" in recent and "Source:" in recent    # hover + quote
    assert "Air Methods" in _text(recent) and "not been looked up yet" in recent     # from the Bloomberg list
    book = __import__("engine.export", fromlist=["read_back"]).read_back(at.session_state["export_xlsx_bytes"])
    assert "Default history" in book
    assert any(str(r[0][0] or "").startswith("Spirit") for r in book["Default history"])


@pytest.mark.skipif(not __import__("engine.bloomberg", fromlist=["hidden"]).hidden(), reason="Bloomberg data is on")
def test_defaults_tab_says_bloomberg_is_hidden_and_keeps_the_sp_rates():
    at = _run()
    assert not at.exception
    assert at.tabs[4].label == "Defaults"
    assert [s.value for s in at.tabs[4].subheader][0] == "Why US companies in your industry defaulted"
    assert any("Bloomberg data is hidden for now" in str(i.value) for i in at.info)
    tables = [str(m.value) for m in at.markdown if str(m.value).startswith("<table class='ct'>")]
    grade = next(t for t in tables if "◀ your bond" in t)
    assert "BB+ ◀ your bond 0.37% 1.89% 3.77% 7.62%" in _text(grade)       # S&P's table still shows
    assert not any("Main reason" in t for t in tables)                     # nothing from the Bloomberg list


@needs_bloomberg
def test_another_industry_shows_its_own_defaults():
    at = _run("Oil and gas")
    assert not at.exception
    tables = [str(m.value) for m in at.markdown if str(m.value).startswith("<table class='ct'>")]
    recent = _text(next(t for t in tables if ">Economy<" in t))
    assert "Spirit" not in recent and "Hertz" not in recent
    # tests run offline with nothing saved: the page says the reasons are still to be found, and does not guess
    assert any("has not been found yet" in str(i.value) for i in at.info)
    assert any(t.startswith("The 5 defaults most like your bond") for t in (str(m.value).strip("*") for m in at.markdown))


# ---------------------------------------------------------------- every industry: the free reason-finder

def _docs():
    return [
        {"name": "8-K 2020-06-28", "what": "8-K", "url": "https://example.test/8k",
         "pages": {1: "On June 28, 2020, the Company filed voluntary petitions under Chapter 11 of the Bankruptcy Code.\n"
                      "The Company entered into a Restructuring Support Agreement with holders of its notes to "
                      "reduce its debt by about $7 billion as a result of lower oil prices and its highly leveraged "
                      "balance sheet."}},
        {"name": "10-Q filed 2020-05-11", "what": "last 10-Q", "url": "https://example.test/10q",
         "pages": {20: "As a result of the sharp decline in oil prices and commodity price weakness, management has "
                       "concluded that there is substantial doubt about the Company's ability to continue as a going "
                       "concern.\nRevenue | 1,234 | 2,345 | 3,456\n"
                       "If we are unable to refinance our debt, we may be required to sell assets."}},
    ]


def test_free_reason_finder_quotes_the_company_word_for_word():
    from engine import default_research as dres
    r = dres.find_reasons(_docs())
    assert r["main_reason"] == "Commodity price swing"
    assert r["default_type"] == "Chapter 11 (pre-arranged)"
    pages = {(x["name"], n): p for x in _docs() for n, p in x["pages"].items()}
    for q in r["quotes"]:
        assert q["quote"] in pages[(q["document"], q["page"])].replace("\n", " ")     # exact words, right page
    assert not any(q["quote"].startswith("If we") for q in r["quotes"])                # a risk, not what happened
    assert not any("|" in q["quote"] for q in r["quotes"])                            # no table rows


def test_free_reason_finder_says_unclear_rather_than_guessing():
    from engine import default_research as dres
    docs = [{"name": "8-K 2020-01-01", "what": "8-K", "url": "u",
             "pages": {1: "The Company will continue to operate its business in the ordinary course of business."}}]
    r = dres.find_reasons(docs)
    assert r["main_reason"] == "" and r["quotes"] == []


def test_saved_research_fills_the_default_and_top_reasons_skip_unknown(tmp_path):
    from engine import default_research as dres
    d1 = dh.Default("Acme", "Oil and gas", "2020-06-28", "", "", "", "", "", "", "", None, "", "", "", "", "",
                    "", None, "", "", "", {"cik": "0000000001", "sic": "1311"})
    d2 = dh.Default("Beta", "Oil and gas", "2019-01-01", "", "", "", "", "", "", "", None, "", "", "", "", "",
                    "", None, "", "", "", {"cik": "0000000002", "sic": "1381"})
    saved = {dres.key_of(d1): dres.find_reasons(_docs())}
    dres.apply_saved([d1, d2], saved)
    assert d1.main_reason == "Commodity price swing" and d1.reason_source and d1.reason_quote
    assert d2.main_reason == ""
    top, total = dh.top_reasons([d1, d2], "Oil and gas")
    assert total == 1 and top[0][0] == "Commodity price swing"
    assert dh.same_business(d2, None, "1389") and not dh.same_business(d2, None, "1311")


def test_every_industry_dataset_has_no_reasons_filled_in_and_no_duplicates_of_hand_research():
    import csv
    path = ROOT / "defaults" / "bloomberg_dataset.csv"
    if not path.exists():
        pytest.skip("bloomberg_dataset.csv not built")
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    assert rows and all(r["main_reason"] == "" for r in rows)
    assert all(r["cik"] or "no SEC record" in r["industry_source"] for r in rows)       # private: set by hand
    assert any(r["company"] == "Murray Energy Corp" and r["industry"] == "Metals and mining" for r in rows)
    hand = [d for d in dh.load_defaults() if d.paragraph]           # the hand-researched transportation set
    for d in hand:
        first = d.company.split()[0].lower()
        assert not any(r["company"].lower().startswith(first) and r["default_date"][:4] == d.date[:4]
                       for r in rows), d.company
    assert len({r["industry"] for r in rows}) >= 10


def test_letter_grade_view_is_one_switch_away():
    at = streamlit_testing.AppTest.from_file(str(ROOT / "app.py"), default_timeout=180)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    at.session_state["sp_by_grade"] = True
    at.run()
    tables = [str(m.value) for m in at.markdown if str(m.value).startswith("<table class='ct'>")]
    grade = _text(next(t for t in tables if "◀ your bond" in t))
    assert "BB ◀ your bond 0.67% 3.82% 7.01% 12.90%" in grade and "BB+" not in grade


# ---------------------------------------------------------------- fuller SEC numbers and the claude.ai summary

def _acme(lev="", fccr=""):
    d = dh.Default("Acme", "Oil and gas", "2020-06-28", "", "", "", "", "", "", "", None, "", "", "", "", "",
                   "", None, "", "", "", {"cik": "0000000001", "sic": "1311"})
    d.leverage, d.fccr = lev, fccr
    return d


def test_fuller_numbers_work_out_ratios_like_the_dataset():
    from engine import default_research as dres
    figs = {"2019-12-31": {"IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": 20e6,
                           "InterestExpense": 30e6, "DepreciationDepletionAndAmortization": 50e6,
                           "PaymentsToAcquireOilAndGasPropertyAndEquipment": 40e6,
                           "LongTermNotesPayable": 400e6, "NotesPayableCurrent": 50e6}}
    r = dres.ratios_from(figs, "2020-06-28")
    # no operating line: EBITDA = profit before tax 20 + interest 30 + D&A 50 = 100; debt = 400 + 50 parts
    assert r["leverage"] == 4.5 and r["interest_coverage"] == 3.3 and r["fccr"] == 2.0
    assert r["ebitda_from"] == "profit before tax + interest"
    assert dres.ratios_from(figs, "2023-01-01") == {}                  # more than 2 years old: not used
    assert dres.ratios_from({"2019-12-31": {"OperatingIncomeLoss": -5, "DepreciationAndAmortization": 1,
                                            "LongTermDebt": 9}}, "2020-06-28")["leverage"] == "n.m."


def test_fuller_numbers_fill_only_blanks_and_say_where_they_came_from():
    from engine import default_research as dres
    d1, d2 = _acme(), _acme(lev="3.1")
    saved = {dres.key_of(d1): {**dres.find_reasons(_docs()),
                               "figures": {"fiscal_year": "FY ending 2019-12-31", "leverage": 4.5, "fccr": 2.0}}}
    dres.apply_saved([d1], saved)
    dres.apply_saved([d2], saved)
    assert (d1.leverage, d1.fccr) == ("4.5", "2.0") and "full set of numbers" in d1.extra["ratios_source"]
    assert (d2.leverage, d2.fccr) == ("3.1", "2.0")                   # the dataset's own figure is kept


def _reply(**change):
    good = {"summary": "Acme was an oil producer that borrowed heavily. When oil prices fell in 2020 its cash flow "
                       "collapsed and it could not carry its debt, so it filed for Chapter 11 with a deal from "
                       "its noteholders.",
            "main_reason": "Commodity price swing", "secondary_reasons": ["Too much debt / LBO"],
            "quotes": [{"quote": "As a result of the sharp decline in oil prices and commodity price weakness, "
                                 "management has concluded that there is substantial doubt about the Company’s "
                                 "ability to continue as a going concern.",
                        "document": "10-Q filed 2020-05-11", "page": 7}]}
    good.update(change)
    return "Here it is:\n" + json.dumps(good)


def test_claude_summary_is_kept_only_if_every_quote_is_on_the_page():
    from engine import default_research as dres
    text = dres.summary_file(_acme(), _docs())
    assert "===== DOCUMENT: 10-Q filed 2020-05-11 | PAGE 20 =====" in text and "- Commodity price swing" in text
    result, problems = dres.check_summary(_reply(), _docs())
    assert not problems and result["quotes"][0]["page"] == 20          # wrong page number corrected, curly ’ ok
    assert result["quotes"][0]["url"] == "https://example.test/10q"
    _, problems = dres.check_summary(_reply(quotes=[{"quote": "Oil prices fell and we ran out of money.",
                                                     "document": "10-Q filed 2020-05-11", "page": 20}]), _docs())
    assert problems and "not found word for word" in problems[0]
    _, problems = dres.check_summary(_reply(main_reason="Bad luck"), _docs())
    assert problems and "not one of the reasons" in problems[0]
    _, problems = dres.check_summary("Sorry, I can't open the file.", _docs())
    assert problems and "no {" in problems[0]
    assert "corrected JSON" in dres.fix_message(problems)


def test_saved_summary_replaces_the_key_sentences_and_survives_a_reread(tmp_path, monkeypatch):
    from engine import default_research as dres
    monkeypatch.setattr(dres, "SAVED", tmp_path / "r.json")
    monkeypatch.setattr(dres, "load_saved", lambda path=tmp_path / "r.json": json.loads(path.read_text("utf-8"))
                        if path.exists() else {})
    monkeypatch.setattr(dres, "save", lambda k, r, path=tmp_path / "r.json": path.write_text(
        json.dumps({**dres.load_saved(path), k: r}), "utf-8"))
    d = _acme()
    result, _ = dres.check_summary(_reply(), _docs())
    dres.save_summary(d, result)
    dres.apply_saved([d])
    assert d.paragraph.startswith("Acme was an oil producer") and d.main_reason == "Commodity price swing"
    assert d.reason_source == "10-Q filed 2020-05-11, page 20"
    monkeypatch.setattr(dres, "OFFLINE", False)                       # an older reading is redone online...
    monkeypatch.setattr(dres, "company_figures", lambda cik, fetch: {})
    monkeypatch.setattr(dres, "find_documents", lambda d, fetch: _docs())
    assert dres.research(d)["summary"]["main_reason"] == "Commodity price swing"    # ...and keeps the summary


@needs_bloomberg
def test_summary_steps_show_under_the_closest_defaults():
    at = _run()
    assert any(e.label == "Get a written summary of a default from your AI chat (free)" for e in at.expander)
    assert any(b.label.startswith("(1) Prepare the file") for b in at.button)


@needs_bloomberg
def test_pasting_a_checked_reply_saves_the_summary_on_the_page():
    from engine import default_research as dres
    at = _run()
    label = at.selectbox(key="sum_pick").value                     # the first of the closest defaults
    company = label.rsplit(" (", 1)[0]
    default = next(x for x in dres.apply_saved(dh.load_defaults()) if f"{x.company} ({x.date})" == label)
    docs = [{**_docs()[1], "name": "10-Q filed 2020-05-11"}]
    at.session_state["sum_docs"] = {dres.key_of(default): docs}
    at.run()
    at.text_area(key=f"sum_reply_{dres.key_of(default)}").set_value(_reply())
    at.button(key="sum_check").click().run()
    assert not at.exception and not at.error
    assert dres.load_saved()[dres.key_of(default)]["summary"]["main_reason"] == "Commodity price swing"
    assert any("Written by Claude (" in str(c.value) for c in at.caption), company


def test_ratios_at_the_same_stage_come_from_the_year_that_many_years_before_default(monkeypatch):
    from engine import default_research as dres
    year = {"OperatingIncomeLoss": 80e6, "DepreciationAndAmortization": 20e6, "InterestExpense": 25e6,
            "PaymentsToAcquirePropertyPlantAndEquipment": 30e6, "LongTermDebt": 300e6}
    late = {**year, "OperatingIncomeLoss": -50e6}
    figs = {"2015-12-31": year, "2016-12-31": year, "2019-12-31": late}
    monkeypatch.setattr(dres, "_dataset_figures", lambda: {"0000000001": figs})
    d = _acme()                                                      # defaulted 2020-06-28
    s = dres.stage_ratios(d, 4.5, saved={})
    assert s["fiscal_year"] == "FY ending 2015-12-31" and s["years_before"] == 4.5
    assert (s["leverage"], s["interest_coverage"], s["fccr"]) == (3.0, 4.0, 2.8)
    assert dres.stage_ratios(d, 0.5, saved={})["leverage"] == "n.m."    # the last year: earnings gone negative
    assert dres.stage_ratios(d, 12, saved={}) == {}                       # nothing reported that far back


@needs_bloomberg
def test_page_shows_same_stage_ratios_with_coverage_and_more_recent_defaults():
    at = _run()
    radio = at.radio(key="default_ratio_when")
    assert radio.value.startswith("Same stage as our bond") and "years before the default" in radio.value
    tables = [str(m.value) for m in at.markdown if str(m.value).startswith("<table class='ct'>")]
    recent = next(t for t in tables if ">Economy<" in t)
    assert ">Coverage<" in recent and _text(recent).count(" 20") >= 10           # 10 most recent shown
    assert any("same stage our bond is at today" in str(c.value) for c in at.caption)
    assert at.toggle(key="default_show_all")
    radio.set_value("The last annual report before the default").run()
    assert not at.exception
    assert any("last annual report before the default" in str(c.value) for c in at.caption)


@needs_bloomberg
def test_chart_of_defaults_by_industry_highlights_ours():
    at = _run()
    assert not at.exception
    assert any("Which industries had the most US defaults" in str(m.value) for m in at.markdown)
    cap = next(str(c.value) for c in at.caption if "Defaults by industry in the Bloomberg list" in str(c.value))
    assert "Transportation is highlighted" in cap and "counts, not default rates" in cap


def test_every_issuer_in_the_bloomberg_sheet_is_accounted_for():
    cov = dh.sheet_coverage()
    if cov is None:
        pytest.skip("bloomberg_issuers.csv not built")
    assert cov["kept"] + sum(cov["left_out"].values()) == cov["issuers"]
    assert cov["kept"] == 514 and cov["issuers"] == 1004 and cov["bonds"] == 3174
    at = _run()
    intro = " ".join(str(m.value) for m in at.markdown)
    assert "514 US companies" in intro and "foreign issuers" in intro and "churches, schools" in intro
