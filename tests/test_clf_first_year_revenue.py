"""The first projected year's revenue starts from the months already reported (Cleveland-Cliffs)."""
from types import SimpleNamespace as NS

import pytest

from engine import model_build as mb, questionnaire as Q


def _company(ltm_end="2026-09-30", ltm=20.073):
    b = NS(hist={"revenue": dict(zip(mb._cols([1] * 5) + [mb.LTM], (20, 23, 22, 19.2, 18.61, ltm)))},
           break_at=0, years=[f"{y}-12-31" for y in range(2021, 2026)], ltm_end=ltm_end, last_year=2025, assumptions={})
    mb._segments(b, None)
    return b, b.segments[0][2]


def test_the_first_projected_year_starts_from_the_months_reported():
    own, known = mb._clamp((18.61 / 23) ** (1 / 3) - 1, -0.05, 0.12), 20.073 / 18.61 - 1
    before = _company(ltm=30.0)[1]                                    # a merger-sized jump is not a growth rate: the usual rates
    assert before[0] == pytest.approx(own)
    assert _company("2026-03-31")[1][0] == pytest.approx(mb.first_year(known, own, 1))
    b, g = _company()
    assert g[0] == pytest.approx(mb.first_year(known, own, 3)) and g[0] > before[0]
    assert g[1:] == before[1:]                                        # one strong year is not carried on
    assert "latest" in b.segment_why or "already reported" in b.segment_why


def test_your_own_growth_answers_replace_it(monkeypatch):
    b, g = _company()
    q = NS(id="model|base|rev_total", case=Q.BASE, years=[2026, 2027, 2028, 2029, 2030], targets=[("model_rev", "total")])
    monkeypatch.setattr(Q, "resolve", lambda q_, a: ({2026: 0.01, 2027: 0.02}, "your numbers."))
    assert "rev_total" in Q.apply_model(b, [q], {q.id: "x"})
    assert b.segments[0][2] == pytest.approx([0.01, 0.02] + g[2:])
