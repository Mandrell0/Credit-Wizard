"""The 'Send the findings to Claude' box: every result in one file with a first message, in both kinds of slides."""
from pathlib import Path

from test_app import run_app


def test_the_findings_file_has_every_result_the_call_and_the_rules():
    from engine import findings
    at = run_app()
    assert not at.exception, at.exception
    text = at.session_state["findings_text"]
    assert text.startswith("CREDIT WIZARD FINDINGS: XPO, Inc.")
    assert "Use only the numbers in this file" in text and "THE TEAM'S CALL: not made yet" in text
    for what in ("## Covenant tests and headroom", "## EBITDA: issuer vs. yours", "Altman"):
        assert what in text
    assert "## Fair Price and Bond Terms" not in text            # the combined slides repeat what is here
    msg = " ".join(str(c.value) for c in at.code)
    assert "The attached file holds our Credit Wizard findings for XPO, Inc." in msg
    at.radio(key="slide_what").set_value("The full presentation").run()
    assert not at.exception, at.exception
    assert at.session_state["findings_text"].startswith("CREDIT WIZARD FINDINGS")
    assert findings.first_message("XPO", "").startswith("The attached file holds our Credit Wizard findings for XPO:")


def test_the_call_and_storyline_are_picked_on_the_slides_tab(monkeypatch, tmp_path):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    from engine import credit_story as cs
    at = run_app()
    at.radio(key="slide_call").set_value("Sell").run()
    assert not at.exception, at.exception
    assert at.radio(key="deck_call").value == "Sell"                     # the Credit story tab shows the same call
    assert "THE TEAM'S CALL: Sell" in at.session_state["findings_text"]
    at.radio(key="deck_call").set_value("Hold").run()                     # and back the other way
    assert at.radio(key="slide_call").value == "Hold"
    at2 = run_app()
    at2.session_state["story_example"] = False           # write the story, not the XPO example
    from test_deck_saved import _deck
    _deck(at2)                                                  # the XPO sample documents, for the story
    fx = Path(__file__).resolve().parent.parent / "fixtures" / "credit_story"
    for n in (1, 2):
        at2.text_area(key=f"story_reply_{n}").set_value((fx / f"xpo_part{n}.json").read_text(encoding="utf-8"))
        at2.run()
    at2.radio(key="slide_call").set_value("Buy").run()
    assert not at2.exception, at2.exception
    lines = cs.storylines(at2.session_state["credit_story_obj"], "Buy")
    pick = at2.radio(key="deck_lead_Buy")
    assert pick.options == ["All of them, as the story tells it"] + lines and len(lines) >= 2
    pick.set_value(lines[1]).run()
    assert not at2.exception, at2.exception
    text = at2.session_state["findings_text"]
    assert f"THE STORYLINE THE DECK LEADS WITH (the team's BUY call): {cs.plain(lines[1])}" in text
