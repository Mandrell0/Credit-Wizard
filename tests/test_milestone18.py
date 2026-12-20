"""Milestone 18 A: the default history as Risk / Mitigant lessons, on their own slide (both formats, the standard
set), given to the AI that writes the risks, mitigants and thesis, in the story's inputs, the findings and the app's
own commentary. (Part B, the competitor table, is tested in test_peers.py and test_peers_app.py.)"""
import pytest

from engine import commentary as cm
from engine import credit_story as cstory
from engine import deck_full, deck_standard, deck_writer
from engine import default_history as dh
from engine import default_lessons as DL
from engine import default_research as dres
from engine import findings
from engine import slides as deck


@pytest.fixture(scope="module")
def defaults():
    return dres.apply_saved(dh.load_defaults())


def _lessons(defaults, industry, lev=2.1, fccr=2.45, rec=24.0):
    picks = dh.similar(defaults, industry, None, None, lev, fccr, n=5)
    return DL.build(defaults, industry, picks, lev, fccr, rec)


def test_few_defaults_is_a_mitigant_and_many_a_risk(defaults):
    few = DL.industry_record(defaults, "Aerospace and defense")
    assert few.kind == DL.MITIGANT and "the fewest of any industry" in few.text
    many = DL.industry_record(defaults, "Oil and gas")
    assert many.kind == DL.RISK and "number 1 of" in many.text
    mid = DL.industry_record(defaults, "Chemicals")
    assert mid.kind == DL.CONTEXT
    assert "counts, not rates" in few.text


def test_lessons_for_three_industries_say_risk_or_mitigant_with_numbers(defaults):
    for industry in ("Transportation", "Oil and gas", "Retail and restaurants"):
        ls = _lessons(defaults, industry)
        assert ls.lessons, industry
        assert all(x.line().startswith((DL.RISK, DL.MITIGANT, DL.CONTEXT)) for x in ls.lessons)
        assert any(ch.isdigit() for ch in " ".join(ls.lines()))
        assert len(ls.lookalikes) <= 5
        for b in DL.slide_bullets(ls):
            assert b.startswith(("**Risk:**", "**Mitigant:**", "**Context:**"))
        assert len(DL.slide_bullets(ls)) <= 5


def test_the_recession_share_is_a_cyclical_risk_or_points_to_the_company(defaults):
    oil = DL.economy(defaults, "Oil and gas")
    assert oil is not None and "%" in oil.text
    assert ("cyclical risk" in oil.text) == (oil.kind == DL.RISK)


def test_look_alikes_set_their_ratios_against_ours(defaults):
    ls = _lessons(defaults, "Transportation")
    text = " ".join(ls.lines())
    assert "vs our 2.45x" in text or "vs our 2.1x" in text
    weak = _lessons(defaults, "Transportation", lev=9.0, fccr=0.5)
    assert any(x.kind == DL.RISK for x in weak.lessons if "(median)" in x.text)
    rows = DL.lookalike_rows(ls, 2.1, 2.45)
    assert all(r[3].endswith("vs 2.1x") and r[4].endswith("vs 2.5x") for r in rows)


def test_the_industry_chart_shows_ours_in_its_own_series(defaults):
    ch = DL.chart(defaults, "Aerospace and defense")
    assert ch["kind"] == "stacked" and ch["categories"][-1] == "Aerospace and defense"   # ours, though last
    assert len(ch["categories"]) == DL.CHART_INDUSTRIES + 1
    ours = dict(ch["series"])[DL.OURS]
    assert ours[-1] == 4 and sum(ours) == 4
    assert ch["categories"][0] == "Oil and gas"


def _section(ls):
    table = {"sheet": DL.SHEET, "title": DL.TITLE, "tab": "Defaults", "first": "Defaults most like our bond",
             "columns": ["Year", "Why it defaulted", "Their leverage vs ours", "Their FCCR vs ours", "Recovery"],
             "rows": [{"label": c, "formula": "", "cls": "", "cells": [{"text": str(v), "color": "", "under": ""}
                                                                      for v in rest]}
                      for c, *rest in DL.lookalike_rows(ls, 2.1, 2.45)]}
    notes = {f"{DL.SHEET} | {DL.TITLE}": DL.slide_bullets(ls)}
    return deck.sections([table], notes)[0]


def test_the_slide_is_in_the_standard_set_after_ebitda(defaults):
    sec = _section(_lessons(defaults, "Transportation"))
    assert sec.key == deck_standard.DEFAULTS
    keys = deck_standard.STANDARD_KEYS
    assert keys.index(deck_standard.DEFAULTS) == keys.index("EBITDA | EBITDA: issuer vs. yours") + 1
    assert deck_standard.rank(sec.key) < deck_standard.rank("Covenant terms | Covenants: key findings")
    assert sec.commentary and sec.commentary[0].startswith("**")


@pytest.mark.parametrize("fmt", ["1", "2"])
def test_the_slide_goes_after_the_risks_slide_in_both_formats(defaults, fmt):
    sec = _section(_lessons(defaults, "Transportation"))
    for standard in (False, True):
        placed, rest = deck_full.place(fmt, [deck.SlideRequest(sec)], standard=standard)
        assert placed == {"risks": {"replace": [], "after": [deck.SlideRequest(sec)]}} and not rest


def test_the_ai_gets_the_lessons_as_facts_for_risks_and_mitigants(defaults):
    ls = _lessons(defaults, "Transportation")
    text = deck_writer.cw_results([], {"Issuer": "Acme"}, ls.lines())
    assert "What the default history says about our bond" in text and "Credit Wizard: Defaults tab" in text
    assert all(line in text for line in ls.lines())
    assert "each risk you write gets a mitigant from the default history" in deck_writer.INSTRUCTIONS
    nums, _ = deck_writer.allowed_numbers([], {"Issuer": "Acme"}, ls.lines())
    assert 2.45 in nums                                      # the lessons' numbers may be used
    assert deck_writer.is_cw("Credit Wizard: Defaults tab") and deck_writer.is_cw("Credit Wizard")
    assert not deck_writer.is_cw("XPO 10-K")
    assert deck_writer.cw_results([], {"Issuer": "Acme"}) == "THE BOND'S TERMS: Issuer: Acme"   # none: no block


def test_the_findings_and_the_story_inputs_get_the_lessons(defaults):
    ls = _lessons(defaults, "Transportation")
    f = findings.findings_file("Acme", "7% notes", [], {"Issuer": "Acme"}, lessons=ls.lines())
    assert ls.lines()[0] in f and "Credit Wizard: Defaults tab" in f
    story = cstory.story_file("Acme", "7% notes", [], [], {"Issuer": "Acme"}, lessons=ls.lines())
    assert ls.lines()[0] in story and cstory.LESSONS_RULE in story
    assert cstory.LESSONS_RULE not in cstory.story_file("Acme", "7% notes", [], [], {"Issuer": "Acme"})


def test_the_commentary_uses_the_look_alikes(result):
    look = [{"company": "A", "fccr": 0.8, "recovery": 30.0}, {"company": "B", "fccr": 1.0, "recovery": 40.0},
            {"company": "C", "fccr": None, "recovery": None}]
    line = cm.lookalike_fccr(look, 2.45)
    assert "FCCR of 0.90x (median) before default; ours is 2.45x" in line and "far better" in line
    assert cm.lookalike_fccr(look, None) == "" and cm.lookalike_fccr([], 2.0) == ""
    rec = " ".join(cm.recovery(result, {}, look))
    assert "recovered 35% (median)" in rec
    assert "recovered" not in " ".join(cm.recovery(result, {}))
