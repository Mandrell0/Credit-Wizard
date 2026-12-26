"""Which Projection Building questions are asked: few, about what moves the numbers, and never more than 15 on one topic."""
import collections

import pytest

import test_model_fit as TF
from engine import cost_build as C
from engine import events as E
from engine import question_pick as P
from engine import questionnaire as Q
from engine import segment_build as B
from engine import segments as S
from engine import statements as T
from test_statements import xpo as xpo_reading


@pytest.fixture(scope="module")
def asked():
    from test_segment_build import xpo_guides, xpo_history
    h, g = xpo_history(), xpo_guides()
    f = TF.fitted()
    a = B.build(h, g)
    c = C.build(h, a, g)
    da = B.downside(a)
    qs = Q.questions(a, c, g, da, C.downside(c, da), b=f.b, fit=f)
    return qs, a, c, f, P.pick(qs, a, c, f.b, f, [])


def test_the_list_is_short_and_no_topic_takes_over(asked):
    qs, a, c, f, got = asked
    assert P.LOW <= len(got) <= P.HIGH < len(qs)
    assert max(collections.Counter(q.section for q in got).values()) <= P.PER_TOPIC
    assert not [q for q in got if q.section == Q.SMALL_LINES]                       # lines under 1% of revenue
    assert sum(q.section == Q.WORKING for q in got) <= P.WORKING_MOST
    assert [q.id for q in got] == [q.id for q in qs if q in got]                    # still in their order
    assert {q.targets[0][0] for q in got if q.targets} >= {"rev", "cost"}           # they move both builds


def test_the_question_that_matters_most_is_kept_and_says_why(asked):
    qs, a, c, f, got = asked
    said = [q for q in got if q.matters]
    assert len(said) > len(got) / 2
    big = max((q for q in qs if q.case == Q.BASE and q.id.startswith("rev|")), key=lambda q: P.build_impact(q, a, c)[0])
    assert big.id in {q.id for q in got}


def test_an_answer_already_given_is_never_hidden(asked):
    qs, a, c, f, got = asked
    left = next(q for q in qs if q.id not in {x.id for x in got})
    again = P.pick(qs, a, c, f.b, f, [], {left.id: {"pick": "x"}})
    assert left.id in {q.id for q in again}
    assert left.id not in {q.id for q in P.pick(qs, a, c, f.b, f, [], {left.id: {"pick": Q.DECIDE}})}


def test_the_built_model_groups_its_lines_as_the_consolidations_tab_says():
    f = TF.fitted()
    st, mine = f.got.statements, xpo_reading()[0]
    built = T.follow(T.layout(st, None), st, mine)
    same = T._same_lines(st, mine)
    where = {}
    for g in T.layout(mine, None):
        for m, _ in g.members:
            where[(m.statement, m.item)] = g.name
    tab, own = {}, {}                                     # {the tab's line: the built model's lines}, and the other way round
    for g in built:
        for m, _ in g.members:
            x = same.get((m.statement, m.item))
            line = where.get((x.statement, x.item)) if x else None
            if line:
                tab.setdefault(line, set()).add(g.name)
                own.setdefault(g.name, set()).add(line)
    assert len(tab) > 20
    assert not {k: v for k, v in tab.items() if len(v) > 1} and not {k: v for k, v in own.items() if len(v) > 1}
    assert {(m.statement, m.item) for g in built for m, _ in g.members} == {
        (m.statement, m.item) for g in T.layout(st, None) for m, _ in g.members}          # no line is lost
