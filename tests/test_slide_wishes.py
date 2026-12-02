"""The optional slide instructions: the prompt for Claude and how its pasted reply is checked and used."""

import json

from engine import slide_wishes as wishes
from engine import slides as deck
from test_slides import TABLES

NOTES = {"Company-wide | Altman Z-score": ["Score 1,020 is safe."]}


def secs():
    return deck.sections(TABLES, NOTES)


def reply(slides, request="Only the Z-score", notes=None):
    return "Here you go:\n```json\n" + json.dumps({"request": request, "slides": slides, "notes": notes or []}) + "\n```"


def test_the_prompt_lists_every_slide_with_its_numbers_and_the_request():
    s = secs()
    p = wishes.build_prompt("Only the Z-score", s, "Acme Corp", "5% Notes due 2030")
    assert "Only the Z-score" in p and "[title]" in p
    for i, sec in enumerate(s):
        assert f"[s{i + 1}] {sec.name}" in p
    assert "$1,000mm" in p and "Score 1,020 is safe." in p


def test_the_reply_picks_and_orders_slides():
    s = secs()
    z = next(i for i, x in enumerate(s) if x.title == "Altman Z-score")
    plan = wishes.read_reply(reply([{"id": f"s{z + 1}", "detail": "Headings only", "commentary": False},
                                    {"id": "title"}, {"id": "s99"}]), s)
    assert [r.section.title if r.section else "title" for r in plan.requests] == ["Altman Z-score", "title"]
    assert plan.requests[0].detail == deck.HEADINGS and not plan.requests[0].commentary
    assert any("s99" in p for p in plan.problems)                       # unknown slides are not guessed


def test_rewritten_commentary_may_only_use_numbers_on_the_slide():
    s = secs()
    z = next(i for i, x in enumerate(s) if x.title == "Altman Z-score")
    good = wishes.read_reply(reply([{"id": f"s{z + 1}", "title": "Z-score: a safe zone",
                                     "bullets": ["The score of 1,020 sits well clear of distress."]}]), s)
    sec = good.requests[0].section
    assert sec.title == "Z-score: a safe zone" and sec.commentary == ["The score of 1,020 sits well clear of distress."]
    assert s[z].title == "Altman Z-score"                                 # the original section is unchanged
    bad = wishes.read_reply(reply([{"id": f"s{z + 1}", "bullets": ["The score is 9.9, far above peers."]}]), s)
    assert bad.requests[0].section.commentary == NOTES["Company-wide | Altman Z-score"]
    assert any("not on the slide" in p for p in bad.problems)


def test_unreadable_or_stale_replies():
    assert wishes.read_reply("I can't help with that.", secs()) is None
    assert not wishes.same_request("Only the Z-score", "Recovery first")
    assert wishes.same_request("Only the Z-score!", "only the z-score")
