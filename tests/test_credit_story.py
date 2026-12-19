"""Milestone 13: the credit story, written by the user's AI chat and checked bullet by bullet (XPO sample replies
written from the sample documents, as an AI would)."""
from pathlib import Path

import pytest

from engine import credit_story as CS
from engine import deck_writer as W
from engine import documents as D

ROOT = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.fixture(scope="module")
def docs():
    out = []
    for f in ("segments/docs", "guidance/docs"):
        for p in sorted((ROOT / f).glob("*.json")):
            out.append(D.load(ROOT / f, p.stem))
    return out


def reply(n: int) -> str:
    return (ROOT / "credit_story" / f"xpo_part{n}.json").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def story(docs):
    return CS.combine([CS.read_part(reply(n), docs, (set(), set())) for n in (1, 2)])


def test_the_file_has_the_instructions_results_and_pages(docs):
    f = CS.story_file("XPO, Inc.", "7.125% Senior Notes due 2031", docs, [], {"issuer": "XPO, Inc."})
    assert f.startswith("INSTRUCTIONS FOR THE AI: THE CREDIT STORY FOR XPO, Inc.")
    assert "THE CREDIT WIZARD RESULTS" in f and "issuer: XPO, Inc." in f
    assert f.count("<document ") == 5 and 'name="XPO 2026 Q3 10Q.pdf"' in f
    for t in ("Management incentives", "End markets", "Concentration", "drawbacks", "would_change", "Never say which"):
        assert t in f
    assert "Northfield" not in f and "Yellow" in f                    # the made-up example names no company
    assert "part 1 of 2" in CS.first_message() and "Hold and Sell" in CS.next_message(2)


def test_covenant_documents_are_left_out(docs):
    import copy
    ind = copy.copy(docs[0])
    ind.doc_type, ind.fingerprint = "indenture", "x" * 40
    assert ind not in CS.story_documents(docs + [ind])


def test_the_xpo_story_reads_like_the_deck(story):
    assert "Yellow" in story.driver.text and "1.9x" in story.driver.text
    assert [k.label for k in story.key_numbers] == ["Net leverage", "Liquidity", "LTL adjusted operating ratio"]
    buy = story.cases["Buy"]
    assert len(buy.stories) == 2 and buy.stories[0].title.startswith("Yellow's terminals")
    assert {p.topic for s in buy.stories for p in s.points} >= {"Acquisitions", "Margins", "Concentration",
                                                                   "Advancements", "Leverage", "Pricing"}
    assert buy.drawbacks and buy.would_change
    assert [r.risk for r in story.risks] == ["Buybacks", "Freight recession"]
    assert story.risks[0].likelihood == "High" and "cash on hand" in story.risks[0].mitigants
    assert any("Europe" in e.event.text for e in story.events)
    assert set(story.cases) == {"Buy", "Hold", "Sell"} and story.parts == (1, 2)
    p = buy.stories[0].points[0]
    assert p.sources[0][:2] == ("XPO 2023 10-K.pdf", 85) and "$918 million" in p.sources[0][2]


def test_every_bullet_is_checked(story):
    probs = story.problems()
    assert [(w, why) for w, _, why in probs] == [("The story, bullet 2",
                                                 "7.125 not in its quotes or the Credit Wizard results")]
    assert all(not p.problem for _, p in story.points() if "bullet 2" not in _)


def test_bad_replies_say_what_to_do(docs):
    with pytest.raises(CS.ReplyError, match="empty"):
        CS.read_part("", docs, (set(), set()))
    with pytest.raises(CS.ReplyError) as e:
        CS.read_part('{"part": 1, "story": {"driver": {"text": "XPO', docs, (set(), set()))
    assert "continue" in e.value.message
    with pytest.raises(CS.ReplyError, match="does not look like"):
        CS.read_part('{"slides": []}', docs, (set(), set()))
    bad = '{"part": 2, "cases": {"Sell": {"stories": [{"title": "Debt", "points": [{"topic": "ratio", "text": ' \
          '"Leverage will reach 9.9x next year on our numbers.", "sources": [{"document": "XPO 2026 Q3 10Q.pdf", ' \
          '"page": 28, "quote": "not on the page"}]}]}]}}}'
    p = CS.read_part(bad, docs, (set(), set())).cases["Sell"].stories[0].points[0]
    assert p.topic == "Ratios" and "9.9" in p.problem


def test_credit_wizard_numbers_count_when_cited(docs):
    secs_text = {4.58}
    raw = ('{"part": 2, "cases": {"Hold": {"stories": [{"title": "Coverage", "points": [{"topic": "Ratios", "text": '
           '"FCCR of 4.58x is far above the 1.5x hurdle.", "sources": [{"document": "Credit Wizard", "page": null, '
           '"quote": "Output: FCCR"}]}]}]}}}')
    got = CS.read_part(raw, docs, (secs_text | {1.5}, set())).cases["Hold"].stories[0].points[0]
    assert got.problem == ""


def test_the_deck_gets_the_story(story):
    ds = CS.deck_story(story)
    assert ds.driver.startswith("XPO bought 28 Yellow") and "**" not in " ".join(ds.cases["Buy"])
    assert ds.cases["Buy"][0].startswith("Yellow's terminals bought scarce capacity")
    notes = W.story_notes(ds.driver, ds.cases, ds.would_change, "Buy")
    assert "The case for Buy (the team's call)" in notes and "The case for Sell" not in notes
    mine = CS.deck_story(story, {"Buy": ["Our own bullet"], "driver": "Our driver"})
    assert mine.cases["Buy"] == ["Our own bullet"] and mine.driver == "Our driver"
    t = CS.writer_text(story)
    assert "THE TEAM'S CREDIT STORY" in t and "Buybacks" in t and "The case for Sell" in t


def test_an_old_deck_storyline_still_shows(story):
    old = W.Story("Deleveraging", {"Buy": ["a", "b"], "Sell": ["c"]}, ["d"])
    s = CS.from_deck(old)
    assert s.driver.text == "Deleveraging" and [p.text for p in s.cases["Buy"].stories[0].points] == ["a", "b"]
