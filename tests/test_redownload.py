"""The "download it again" messages: a file is old when what goes into it changed since it was taken."""
import datetime as dt
from dataclasses import dataclass, field

import pandas as pd

from engine.redownload import signature, stale


@dataclass
class Rec:
    a: int = 1
    b: list = field(default_factory=list)


def test_the_same_content_has_the_same_signature_and_a_change_a_new_one():
    make = lambda n: {"r": Rec(n, ["x", dt.date(2026, 1, 2)]), "t": pd.DataFrame({"c": [1.5, 2.5]}), "b": b"z"}
    assert signature(make(1)) == signature(make(1)) != signature(make(2))
    assert signature(["ab", "c"]) != signature(["a", "bc"])
    assert signature(1) != signature("1")


def test_a_chart_drawn_twice_is_the_same_chart():
    import altair as alt
    draw = lambda v: alt.Chart(pd.DataFrame({"x": [1, 2], "y": [3, v]})).mark_line().encode(x="x", y="y").interactive()
    assert signature(draw(4)) == signature(draw(4)) != signature(draw(5))


def test_a_part_already_answered_is_no_change_but_a_new_one_is():
    taken = {"10-K": "1", "story": "2"}
    assert not stale(taken, {"story": "2"})
    assert stale(taken, {"story": "3"}) and stale(taken, {"story": "2", "deck": "4"})
