"""The AI's replies for the full presentation are kept with the documents, so a new visit (or an app restart with a
saved company) does not need the AI again."""
import json

from test_app import run_app

PART1 = json.dumps({"part": 1, "slides": [{"slide": "thesis", "texts": [
    {"id": "thesis.title", "text": "Why the 2031 Notes Work"},
    {"id": "thesis.47", "text": "**Room to grow:** more than 30% excess door capacity.",
     "sources": [{"document": "XPO 2025 10-K.pdf", "page": 7,
                  "quote": "building more than 30% excess door capacity"}]}]}]})


def _deck(at):
    at.radio(key="slide_what").set_value("The full presentation")
    at.run()
    at.checkbox(key="slide_seg_sample").check()
    at.checkbox(key="slide_gd_sample").check()
    at.run()
    return next(t for t in at.text_area if (t.key or "").startswith("deck_reply_") and t.key.endswith("_1"))


def test_the_ais_deck_replies_come_back_on_the_next_visit(monkeypatch, tmp_path):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    at = run_app()
    _deck(at).set_value(PART1)
    at.run()
    assert not at.exception, at.exception
    kept = list(tmp_path.glob("deck_*.json"))
    assert len(kept) == 1 and json.loads(kept[0].read_text(encoding="utf-8"))["1"] == PART1

    again = run_app()                                       # a new visit: nothing typed in this session
    box = _deck(again)
    assert not again.exception, again.exception
    assert box.value == PART1
    assert any("1 of" in str(c.value) and "already written by your AI" in str(c.value) for c in again.caption)
    assert any("Part 1: 2 boxes filled" in str(s.value) for s in again.success)


def test_a_reply_that_fails_its_check_is_not_kept(monkeypatch, tmp_path):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    at = run_app()
    _deck(at).set_value("not the AI's reply")
    at.run()
    assert not list(tmp_path.glob("deck_*.json"))


def test_the_story_shows_as_bullets_for_each_position(monkeypatch, tmp_path):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    q = {"document": "XPO 2025 10-K.pdf", "page": 7, "quote": "building more than 30% excess door capacity"}
    reply = json.loads(PART1)
    reply["storyline"] = {"driver": "More than 30% spare door capacity.", "sources": [q],
                          "cases": {"Buy": ["More than 30% spare door capacity.", "Room to grow."],
                                    "Hold": ["Growth is already priced."], "Sell": ["Freight is weak."]},
                          "would_change": ["A debt-funded deal."]}
    at = run_app()
    _deck(at).set_value(json.dumps(reply))
    at.radio(key="deck_call").set_value("Sell")
    at.run()
    assert not at.exception, at.exception
    boxes = {t.label: t.value for t in at.text_area if (t.key or "").startswith("deck_story_")}
    assert boxes["The case for Buy"] == "- More than 30% spare door capacity.\n- Room to grow."
    assert boxes["The case for Sell (the team's call)"] == "- Freight is weak."
    assert list(boxes)[:1] == ["The case for Sell (the team's call)"]          # the team's call comes first
    assert boxes["What would change the call"] == "- A debt-funded deal."
    assert at.text_input(key=next(t.key for t in at.text_input if t.key.startswith("deck_story_driver_"))).value \
        == "More than 30% spare door capacity."
