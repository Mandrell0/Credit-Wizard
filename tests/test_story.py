"""One story for the whole model (engine/story.py): the questionnaire's answers move every line together."""
import io

import openpyxl
import pytest

from engine import cost_build as C, debt_stack as ds, model_fit as mf, model_values, questionnaire as Q, sec_statements as ss, segment_build as B
from engine import statements as T, story
from test_model_fit import PAGES, _gather

HIST = {2015: (0.05, 0.10), 2016: (0.06, 0.11), 2017: (0.04, 0.12), 2018: (0.05, 0.13), 2019: (0.00, 0.12), 2020: (-0.10, 0.09),
        2021: (0.12, 0.10)}


def _fitted(b, a=None, c=None):
    got = ss.annual(1166003, b.years, fetch=False, cache=PAGES)
    return mf.build(b, got, T.layout(got.statements, None), a, c, stack=ds.read(1166003, fetch=False, cache=PAGES))


def _slow(year, kind="mild"):
    return {"eco|base|slowdown": {"pick": f"{kind}_{year}"}}


def _sheet(f, to_year=None):
    wb = openpyxl.load_workbook(io.BytesIO(model_values.calculate(mf.workbook(f, to_year))), data_only=True)
    ws, row = wb["Financial model input"], {}
    for r in range(13, ws.max_row + 1):
        row.setdefault(str(ws.cell(r, 3).value), [ws.cell(r, k).value for k in range(9, 21)])
    return wb, row


def test_the_size_comes_from_its_own_slow_years():
    mild, why = story.margin_loss(HIST, 1)                    # 1 and 3 points lost, against 1 point gained in its other years
    assert mild == pytest.approx(0.03) and "2019 and 2020" in why
    assert story.margin_loss(HIST, 2)[0] == pytest.approx(0.03)
    assert story.margin_loss({}, 1)[0] == 0.005 and "XPO" in story.margin_loss({}, 1)[1]      # nothing to copy: CREDIT's own step
    better = {y: (g, 0.1 + 0.01 * (y - 2015)) for y, (g, _) in HIST.items()}
    assert story.margin_loss(better, 1)[0] == 0.0
    assert story.cut(HIST, {2018: (0.05, 100.0), 2019: (0.04, 50.0), 2020: (0.03, 0.0)}, "buybacks", 1)[0] == 0.25
    assert story.cut({}, {}, "capex", 1)[0] == 0.9
    assert story._by_year({2028: 1}, [2026, 2027, 2028, 2029, 2030], {1: 0.02}) == [0, 0, 0.02, 0.01, 0]


def test_a_slowdown_moves_every_line_and_an_answer_wins():
    b, *_ = _gather(False)
    b.own_history, b.own_cash = HIST, {2018: (0.05, 100.0), 2019: (0.04, 50.0), 2020: (0.03, 40.0)}
    ys = [b.last_year + n for n in range(1, 6)]
    qs, ans = Q.economy_questions(ys), _slow(ys[2])
    story.revenue(b, qs, ans)
    assert b.segments[0][2][2] == 0.0 and b.segments[0][2][3] > 0
    b.assumptions["buybacks"].answered = True
    f = _fitted(b)
    fq = Q.fitted_questions(f, ys)
    q = next(q for q in fq if any(i.key == q.targets[0][1] and i.kind in ("cogs", "cost") for i in f.is_items))
    mine = {str(y): round(q.refs["app"] + 0.01 * n, 4) for n, y in enumerate(ys)}
    ans[q.id] = {"pick": Q.OTHER, "values": mine, "text": "costs creep up"}
    Q.apply_fitted(f, fq, ans)
    st = story.into(b, f, qs, ans)
    line = next(i for i in f.is_items if i.key == q.targets[0][1])
    assert [mf._at(line, n) for n in range(5)] == pytest.approx(list(mine.values()))          # each year as answered, no average
    assert 0 < st.loss[2] < 0.03 and st.loss[3] == pytest.approx(st.loss[2] / 2, abs=1e-5) and st.loss[4] == 0
    assert st.capex[2] < 1 and st.buybacks == [1.0] * 5                                        # capex is cut, their own buybacks aren't
    wb, row = _sheet(f)
    cx = row["Capex as a % of revenue"]
    assert cx[2] < cx[3] and row[f"{line.name} % of revenue"][:5] == pytest.approx(list(mine.values()), abs=1e-4)
    assert all(abs(x) < 1 for x in row["Balance check"][:5])
    text = " ".join(str(v) for r in wb["Projection Explanations"].iter_rows(max_row=22, values_only=True) for v in r if v)
    assert text.startswith("THE STORY") and f"mild slowdown in {ys[2]}" in text and "Buybacks follow your own answer" in text
    assert line.name in text and "Recovery" in text


def test_no_slowdown_moves_nothing_and_says_so():
    b, *_ = _gather(False)
    f = _fitted(b)
    before = [[mf._at(i, n) for n in range(5)] for i in f.is_items if isinstance(i.value, float)]
    st = story.into(b, f)
    assert before == [[mf._at(i, n) for n in range(5)] for i in f.is_items if isinstance(i.value, float)]
    assert st.loss == [0.0] * 5 and st.capex == [1.0] * 5
    assert any("No slowdown (Credit Wizard's pick" in t for t in story.sentences(b))


def test_a_slowdown_in_the_last_year_ends_there():
    b, *_ = _gather(False)
    b.own_history = HIST
    ys = [b.last_year + n for n in range(1, 6)]
    qs, ans = Q.economy_questions(ys), _slow(ys[4])
    story.revenue(b, qs, ans)
    f = _fitted(b)
    story.into(b, f, qs, ans)
    _, row = _sheet(f, ys[4] + 3)
    rev, eb = row["Revenue"], row["Adj. EBITDA"]
    m = [e / r for e, r in zip(eb[:8], rev[:8])]
    assert rev[4] == pytest.approx(rev[3]) and rev[5] > rev[4] * 1.02 and rev[7] > rev[6] * 1.02
    assert m[4] < m[5] < m[6] and m[6] == pytest.approx(m[7], abs=1e-3) and m[6] - m[4] == pytest.approx(0.03, abs=2e-3)


def test_your_own_cost_build_has_it_and_so_does_its_downside():
    b, a, c = _gather(True)
    ys = list(c.projected)
    before = c.total("Adjusted EBITDA")
    qs = Q.economy_questions(ys) + Q.cost_questions(c)
    ans = _slow(ys[2])
    assert story.slow_costs(c, a, qs, ans, HIST)
    C.compute(c, a)
    after = c.total("Adjusted EBITDA")
    assert after[ys[2]] < before[ys[2]] and after[ys[1]] == pytest.approx(before[ys[1]]) and after[ys[4]] == pytest.approx(before[ys[4]])
    d = C.downside(c, B.downside(a))
    for s in d.segments:
        own = [i for i in s.inputs if i.key.endswith("|deleverage")]
        assert len(own) <= 1
        if own:
            assert own[0].values[ys[2]] == pytest.approx(0.01 + 0.03) and own[0].values[ys[1]] == pytest.approx(0.005)
    b.own_history = HIST
    f = _fitted(b, a, c)
    st = story.into(b, f, qs, ans)
    assert st.loss[2] > 0.02 and not any(getattr(i, "path", None) for i in f.is_items if i.kind == "cost")    # once, not twice
    _, row = _sheet(f)
    assert all(abs(x) < 1 for x in row["Balance check"][:5])


def test_the_template_model_opens_with_the_story_too():
    from engine import model_build as MB
    b, *_ = _gather(False)
    ys = [b.last_year + n for n in range(1, 6)]
    story.into(b, None, Q.economy_questions(ys), _slow(ys[2]))
    ws = openpyxl.load_workbook(io.BytesIO(MB.workbook(b)))["Projection Explanations"]
    first = [ws.cell(r, 2).value for r in range(1, 60)]
    assert first[2] == "THE STORY BEHIND THE PROJECTIONS" and "Revenue % change" in first
