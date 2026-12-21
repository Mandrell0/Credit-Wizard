"""Milestone 19 part A: one AI file and one paste box for many boxes."""
import json
from pathlib import Path

from engine import one_file as one

ROOT = Path(__file__).resolve().parent.parent


def _blocks():
    return [one.Block("tenk_aaa", "10-K segment numbers: A 10-K.pdf", "INSTRUCTIONS A\n<page number=\"3\">x</page>"),
            one.Block("gd_bbb", "Management's guidance: B.pdf", "INSTRUCTIONS B"),
            one.Block("story", "The credit story", "INSTRUCTIONS S", answers=("story_1", "story_2")),
            one.Block("lookback", "Five-year look back", "PROMPT L", note="use web search for this block")]


# ------------------------------------------------------------------------------------------------ the file

def test_the_combined_file_holds_every_pending_block_with_its_own_text():
    blocks = _blocks()
    text = one.combined_file(blocks)
    for b in blocks:
        assert one.start(b.id) in text and one.end(b.id) in text
        assert b.body in text                                     # each box's own file, unchanged
        assert b.title in text
    assert "INSTRUCTIONS A\n<page number=\"3\">x</page>" in text
    assert "page number and the exact quote" in text              # the rule: a page and a quote for every fact
    assert "tenk_aaa, gd_bbb, story_1, story_2, lookback" in text    # every answer label, in order
    assert "use web search for this block" in text
    assert text.index(one.start("tenk_aaa")) < text.index(one.start("gd_bbb")) < text.index(one.start("story"))
    assert one.files(blocks) == [text]                            # small: one file


def test_the_first_message_names_the_labels():
    m = one.first_message(1)
    assert "===== BLOCK" in m and "page and a quote" in m and "files one at a time" not in m
    assert "3 files one at a time" in one.first_message(3)


# ------------------------------------------------------------------------------------------------ the reply

def test_a_combined_reply_splits_into_its_blocks():
    reply = ("Here are the answers.\n\n===== BLOCK: tenk_aaa =====\n```json\n{\"company\": \"A\"}\n```\n\n"
             "**===== BLOCK: gd_bbb =====**\n{\"company\": \"B\"}\n===== END OF BLOCK: gd_bbb =====\n"
             "===== BLOCK: story_1 =====\n{\"part\": 1}\n")
    got = one.split_reply(reply, ["tenk_aaa", "gd_bbb", "story_1", "story_2", "lookback"])
    assert json.loads(got.answers["tenk_aaa"].strip("`json\n")) == {"company": "A"}
    assert got.answers["gd_bbb"] == '{"company": "B"}'
    assert got.answers["story_1"] == '{"part": 1}'
    assert got.missing == ["story_2", "lookback"]                  # a missing block is flagged
    assert got.unknown == []


def test_several_messages_pasted_together_and_a_resent_answer():
    first = "===== BLOCK: tenk_aaa =====\n{\"v\": 1}\n"
    second = "===== BLOCK: gd_bbb =====\n{\"v\": 2}\n===== BLOCK: tenk_aaa =====\n{\"v\": 3}\n"
    got = one.split_reply(first + "\n" + second, ["tenk_aaa", "gd_bbb", "other"])
    assert got.answers == {"tenk_aaa": '{"v": 3}', "gd_bbb": '{"v": 2}'}     # the last one counts
    assert got.missing == ["other"]
    got = one.split_reply("===== BLOCK: zzz =====\n{}\n", ["tenk_aaa"])
    assert got.unknown == ["zzz"] and got.missing == ["tenk_aaa"]


def test_a_reply_with_no_labels_or_the_file_itself():
    assert one.split_reply('{"company": "A"}', ["tenk_aaa"]).answers == {}
    assert one.is_the_file(one.combined_file(_blocks()))
    assert not one.is_the_file("===== BLOCK: tenk_aaa =====\n{}")


# ------------------------------------------------------------------------------------------------ big files

def test_big_files_split_into_as_few_parts_as_possible():
    big = "x" * 4 * 50_000                                         # about 50,000 tokens each
    blocks = [one.Block(f"b{i}", f"Box {i}", big) for i in range(5)]
    ps = one.parts(blocks, most=120_000)
    assert len(ps) == 3                                            # 2 + 2 + 1, never one per box
    assert [b.id for p in ps for b in p] == ["b0", "b1", "b2", "b3", "b4"]
    texts = one.files(blocks, most=120_000)
    assert len(texts) == 3 and "This is file 2 of 3" in texts[1]
    assert all(one.tokens(t) <= 120_000 for t in texts)
    assert one.start("b2") in texts[1] and one.start("b2") not in texts[0]


def test_first_fit_fills_earlier_parts_and_a_huge_block_gets_its_own():
    blocks = [one.Block("a", "A", "x" * 4 * 70_000), one.Block("b", "B", "x" * 4 * 70_000),
              one.Block("c", "C", "x" * 4 * 30_000), one.Block("huge", "H", "x" * 4 * 200_000)]
    ps = one.parts(blocks, most=120_000)
    assert [[b.id for b in p] for p in ps] == [["a", "c"], ["b"], ["huge"]]


# ------------------------------------------------------------------------------------------------ the screens

def _answers():
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    from test_app import answers_by_type
    return answers_by_type()


def _one_reply(blocks: dict) -> str:
    return "\n\n".join(f"{one.start(k)}\n```json\n{v}\n```" for k, v in blocks.items())


def test_a_pasted_combined_reply_fills_the_documents_boxes(monkeypatch, tmp_path):
    from test_app import ai_app, free_rows
    answers = _answers()
    at = ai_app(monkeypatch, tmp_path, samples=True)
    assert not at.exception, at.exception
    first = at.tabs[0]
    assert any("One AI file for everything still to read" in str(m.value) for m in first.markdown)
    assert any(b.label.startswith("(1) Download the AI file") for b in at.get("download_button"))
    rows = free_rows(at)
    assert len(rows) == 4
    labels = {kind: "doc_" + box.split("free_paste_", 1)[1] for kind, box in rows}
    # one block left out: it is flagged, the rest fill their boxes
    left_out = rows[3][0]
    reply = _one_reply({labels[k]: json.dumps(answers[k]) for k, _ in rows[:3]})
    at.text_area(key="one_reply_docs").set_value(reply)
    at.button(key="one_fill_docs").click().run()
    assert not at.exception, at.exception
    for kind, box in rows[:3]:
        assert json.loads(at.session_state[box].strip("`json\n")) == answers[kind]     # the box's own key
    assert [k for k, _ in free_rows(at)] == [left_out]            # the three were read; one still to read
    text = " ".join(str(m.value) for m in at.markdown)
    assert "What the reply filled" in text and "✅" in text
    assert "⚠️" in text and "missing from the reply" in text
    # the missing one, pasted afterwards in the same box
    at.text_area(key="one_reply_docs").set_value(_one_reply({labels[left_out]: json.dumps(answers[left_out])}))
    at.button(key="one_fill_docs").click().run()
    assert not at.exception, at.exception
    assert not free_rows(at)
    assert not any(t.label.startswith("Read your documents first") for t in at.tabs)
    text = " ".join(str(m.value) for m in at.markdown)
    assert "missing from the reply" not in text and text.count("✅") >= 4


def test_one_reply_fills_the_story_and_the_slides(monkeypatch, tmp_path):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    from test_app import run_app
    from test_deck_saved import PART1, _deck
    fx = ROOT / "fixtures" / "credit_story"
    at = run_app()
    at.checkbox(key="story_example").uncheck().run()      # the XPO example story would fill the story already
    deck_box = _deck(at)
    assert not at.exception, at.exception
    assert any("the slides and the credit story in one AI file" in str(m.value) for m in at.markdown)
    part1 = (fx / "xpo_part1.json").read_text(encoding="utf-8")
    part2 = (fx / "xpo_part2.json").read_text(encoding="utf-8")
    reply = _one_reply({"story_1": part1, "story_2": part2, "deck_1": PART1})
    at.text_area(key="one_reply_deck").set_value(reply)
    at.button(key="one_fill_deck").click().run()
    assert not at.exception, at.exception
    assert json.loads(at.session_state["story_reply_1"].strip("`json\n")) == json.loads(part1)
    assert json.loads(at.session_state["story_reply_2"].strip("`json\n")) == json.loads(part2)
    assert json.loads(at.session_state[deck_box.key].strip("`json\n")) == json.loads(PART1)
    assert any("Part 1: 2 boxes filled" in str(s.value) for s in at.success)      # the deck box checked it
    assert not [t for t in at.text_area if (t.key or "").startswith("story_reply_")]   # the story is in
