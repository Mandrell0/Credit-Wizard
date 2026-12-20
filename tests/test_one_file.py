"""Milestone 19 A: one AI file for every open paste box, and one pasted reply that fills them all."""
from engine import one_file as O


def _tasks():
    return [O.Task("doc:aaa", "Indenture: 2031 notes", "Document", "READ THE INDENTURE\npage 1..."),
            O.Task("kpi:bbb", "Peer Freight", "Competitor KPIs", "FIND THE KPIS\n..."),
            O.Task("story", "The credit story", "Credit story", "WRITE THE STORY",
                   answers=(("story-1", "Credit story, part 1"), ("story-2", "Credit story, part 2")))]


def test_the_file_holds_every_task_with_its_markers():
    text = O.combined(_tasks())
    for key in ("doc:aaa", "kpi:bbb", "story"):
        assert f"##### TASK {key} #####" in text and f"##### END TASK {key} #####" in text
    for key in ("doc:aaa", "kpi:bbb", "story-1", "story-2"):
        assert O.start(key) in text and O.end(key) in text
    assert "READ THE INDENTURE" in text and "WRITE THE STORY" in text
    assert text.index(O.start("story-1")) < text.index(O.start("story-2"))
    assert O.all_keys(_tasks()) == ["doc:aaa", "kpi:bbb", "story-1", "story-2"]


def test_a_combined_reply_fills_each_box():
    reply = (f"Here you go.\n{O.start('doc:aaa')}\n```json\n{{\"company\": \"Acme\"}}\n```\n{O.end('doc:aaa')}\n"
             f"{O.start('kpi:bbb')}\n{{\"items\": []}}\n{O.end('kpi:bbb')}\n"
             f"{O.start('story-1')}\n{{\"part\": 1}}\n{O.end('story-1')}")
    got = O.split_reply(reply, O.all_keys(_tasks()))
    assert got["doc:aaa"] == '```json\n{"company": "Acme"}\n```'
    assert got["kpi:bbb"] == '{"items": []}' and got["story-1"] == '{"part": 1}'
    assert "story-2" not in got                                   # missing: flagged, the rest still filled
    marks = O.checklist(_tasks(), got)
    assert ("Credit story, part 2", "Credit story", False) in marks
    assert sum(1 for *_, ok in marks if ok) == 3


def test_replies_pasted_one_after_another_and_missing_end_lines():
    reply = (f"{O.start('doc:aaa')}\n{{\"a\": 1}}\n"                 # no end line: runs to the next answer
             f"{O.start('kpi:bbb')}\n{{\"b\": 2}}\n{O.end('kpi:bbb')}\n\nnext\n\n"
             f"{O.start('doc:aaa')}\n{{\"a\": 3}}\n{O.end('doc:aaa')}")  # the AI redid it: the later one wins
    got = O.split_reply(reply, ["doc:aaa", "kpi:bbb"])
    assert got == {"doc:aaa": '{"a": 3}', "kpi:bbb": '{"b": 2}'}
    assert O.split_reply("no markers at all", ["doc:aaa"]) == {}
    assert O.split_reply(f"{O.start('other')}\nx\n{O.end('other')}", ["doc:aaa"]) == {}


def test_big_files_are_split_into_as_few_parts_as_possible():
    big = [O.Task(f"doc:{i}", f"Doc {i}", "Document", "x" * 250_000) for i in range(5)]
    ps = O.parts(big)
    assert [len(p) for p in ps] == [2, 2, 1]                        # 3 parts, never one per box
    assert O.parts([O.Task("huge", "Huge", "Document", "x" * 900_000)]) == [[O.Task("huge", "Huge", "Document",
                                                                                     "x" * 900_000)]]
    text = O.combined(ps[0], 1, 3)
    assert "part 1 of 3" in text
    assert len(O.parts(_tasks())) == 1
