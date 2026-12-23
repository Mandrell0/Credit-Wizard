"""What is typed for one company must not be used for the next one, and must come back with its own."""
import copy

from test_app import run_app


def test_typed_prices_and_the_call_stay_with_their_company():
    at = run_app()
    at.number_input(key="px_clean").set_value(94.0)
    at.number_input(key="our_ytw").set_value(8.4)
    at.number_input(key="drsk").set_value(1.5)
    at.text_input(key="hold_new_cusip").set_value("98379KAB8")
    at.run()
    at.radio(key="slide_call").set_value("Buy")
    at.run()
    assert not at.exception, at.exception
    schedule = at.text_input(key="px_call_text").value
    assert schedule and at.session_state["team_call"] == "Buy"

    xpo = at.session_state["base_bundle"]
    other = copy.deepcopy(xpo)
    other["terms"]["company"] = other["capital_structure"]["company"] = "Acme Freight"
    for t in other["terms"].get("handbook_terms", []):
        if t["id"] == "call_schedule":
            t["text"], t["source"]["quote"] = "2028 102.000%", "2028 102.000%"
    at.session_state["story_reply_1"] = "XPO's story"
    at.session_state["default_industry"] = "Retail"
    at.session_state["base_bundle"] = other
    at.run()
    assert not at.exception, at.exception                    # XPO's model with Acme's bond: no results until you say so
    assert any("results are not shown" in str(e.value) for e in at.error)
    next(c for c in at.checkbox if str(c.key).startswith("same_co_")).check().run()
    assert not at.exception, at.exception
    for key in ("px_clean", "our_ytw", "drsk"):
        assert at.number_input(key=key).value is None, key
    assert at.text_input(key="hold_new_cusip").value == ""
    assert at.text_input(key="px_call_text").value != schedule
    assert at.session_state["team_call"] != "Buy"
    assert not at.session_state["story_reply_1"]             # or it would be saved as the next company's story

    at.session_state["base_bundle"] = xpo
    at.run()
    assert not at.exception, at.exception
    assert at.number_input(key="px_clean").value == 94.0 and at.number_input(key="drsk").value == 1.5
    assert at.text_input(key="px_call_text").value == schedule
    assert at.session_state["team_call"] == "Buy"
