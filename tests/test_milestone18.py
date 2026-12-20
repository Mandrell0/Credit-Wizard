"""Milestone 18: the default history as arguments (Risk / Mitigant lessons) in the Defaults tab, the slides, the AI
files, the story and the commentary."""
import pytest

from engine import commentary as cm
from engine import credit_story, deck_full, deck_standard, deck_writer, findings
from engine import default_history as dh, default_lessons as L
from engine import default_research as dres
from conftest import needs_bloomberg


@pytest.fixture(scope="module")
def defaults():
    return dres.apply_saved(dh.load_defaults())


def lessons(defaults, industry, business=None):
    picks = dh.similar(defaults, industry, business, "BB-", 2.1, 2.45, n=5)
    return L.build(defaults, industry, picks, 2.1, 2.45, 24.3)


@needs_bloomberg
def test_fewest_defaults_is_a_mitigant(defaults):
    ls = lessons(defaults, "Aerospace and defense")
    first = ls.lessons[0]
    assert first.kind == L.MITIGANT and "the fewest of any industry" in first.text


@needs_bloomberg
def test_most_defaults_is_a_risk(defaults):
    ls = lessons(defaults, "Oil and gas")
    first = ls.lessons[0]
    assert first.kind == L.RISK and "number 1 of" in first.text


@needs_bloomberg
def test_look_alikes_set_against_our_numbers(defaults):
    ls = lessons(defaults, "Transportation", "Trucking and logistics")
    assert len(ls.lookalikes) == 5
    text = " ".join(ls.lines())
    assert "most like our bond had FCCR" in text and "vs our 2.45x" in text
    m = L.medians(ls, 2.45)
    assert m["n"] == 5 and m["our_fccr"] == 2.45
    bullets = L.slide_bullets(ls)
    assert bullets and all(b.startswith(("**Risk:**", "**Mitigant:**", "**Context:**")) for b in bullets)


def test_lessons_go_into_the_ai_files():
    lines = ["Mitigant: aerospace had the fewest defaults of any industry."]
    for text in (deck_writer.lessons_block(lines), findings.findings_file("Acme", "8% notes", [], {}, lessons=lines)):
        assert "(1c) DEFAULT HISTORY" in text and "aerospace had the fewest" in text
        assert "Credit Wizard: Defaults tab" in text
    assert deck_writer.lessons_block([]) == ""


def test_lessons_go_into_the_story_file():
    import inspect
    assert "lessons" in inspect.signature(credit_story.story_file).parameters


def test_commentary_uses_the_look_alikes(result):
    h = {"n": 5, "fccr": 0.9, "recovery": 40.0, "our_fccr": 2.45}
    z = " ".join(cm.zscore(result, "z_double_prime", 2.6, 1.1, history=h) or [])
    rec = " ".join(cm.recovery(result, {}, history=h))
    assert "Default history: bondholders of the 5 look-alikes recovered 40%" in rec
    if z:
        assert "Default history: the 5 defaults most like our bond had FCCR of 0.90x" in z


def test_default_history_slide_is_in_the_standard_set_both_formats():
    assert deck_standard.DEFAULTS in deck_standard.STANDARD_KEYS
    for place in (deck_full.STANDARD_PLACE, deck_full.PLACE):
        hit = [p for p in place if p[0] == "Default history:"]
        assert hit and hit[0][1] == {"1": "risks", "2": "risks"}
