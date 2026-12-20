"""Milestone 18 A on screen: the Defaults tab's lessons section, and what it hands to the rest of the app."""
from test_app import all_text, run_app


def test_the_defaults_tab_ends_with_what_the_history_says_about_our_bond():
    at = run_app()
    assert not at.exception, at.exception
    text = all_text(at)
    assert "Default history: what it says about our bond" in text
    assert "**Mitigant:**" in text or "**Risk:**" in text
    assert "Defaults most like our bond" in text                    # the look-alikes table
    lines = at.session_state["default_lessons"]
    assert lines and all(x.startswith(("Risk:", "Mitigant:", "Context:")) for x in lines)
    at.run()                                                         # the next run: the Altman Z line uses them
    assert not at.exception, at.exception
    if any(x.get("fccr") is not None for x in at.session_state["default_lookalikes"]):
        assert "defaults most like our bond had FCCR" in all_text(at)
