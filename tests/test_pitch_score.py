"""Scoring past pitches: projections kept with a holding against what the company reported."""
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from engine import pitch_score as S, positions as P, sec_facts as sf
from test_positions import holding

DATA = Path(__file__).parent / "data"


def year(rev, ebitda, fcf=50.0, debt=400.0, cash=0.0):
    return dict(revenue=rev, ebitda=ebitda, fcf=fcf, debt=debt, cash=cash)


def plan(**cases):
    return {"base_year": 2024, "year_end_month": 12, "cases": cases}


BASE = {"2024": year(1000, 100), "2025": year(1100, 120), "2026": year(1200, 140)}
DOWN = {"2024": year(1000, 100), "2025": year(950, 80), "2026": year(950, 80)}


def by(s, fig, y=2025):
    return next(x for x in s.lines + s.early if x.figure.key == fig and x.year == y)


def test_misses_are_changes_since_the_pitch():
    # the company's own EBITDA is on another basis (200, not 100): only the growth is compared
    s = S.score(holding(plan=plan(base=BASE, downside=DOWN)),
                S.Actual({2024: year(1000, 200, debt=800), 2025: year(1040, 150, fcf=30, debt=800)}))
    assert by(s, "revenue").miss == pytest.approx(1.04 / 1.10 - 1) and by(s, "revenue").verdict == S.HIGH
    assert not by(s, "revenue").below_downside
    e = by(s, "ebitda")
    assert (e.projected, e.actual) == (pytest.approx(.2), pytest.approx(-.25)) and e.below_downside    # downside: -20%
    lev = by(s, "leverage")                                                  # 4.0x to 3.3x said; 4.0x to 5.3x came
    assert lev.miss == pytest.approx(-(4 / 3 + 2 / 3)) and lev.verdict == S.HIGH
    assert by(s, "fcf").verdict == S.RIGHT                                   # -2.0% of revenue: inside the tolerance
    assert s.verdict() == S.HIGH and not s.problem


def test_this_year_so_far_is_shown_but_not_counted():
    s = S.score(holding(plan=plan(base=BASE)), S.Actual({2024: year(1000, 100), 2025: year(1100, 120)},
                                                        year(1150, 130), "2026-06-30"))
    assert by(s, "revenue", 2026).projected == pytest.approx(.15)            # half way from 1,100 to 1,200
    assert s.early and s.early_to == "2026-06-30" and {x.year for x in s.lines} == {2025}
    assert s.verdict() == S.RIGHT


def test_what_cannot_be_scored_says_why():
    assert "without its projections" in S.score(holding(), S.Actual()).problem
    assert "No year has closed" in S.score(holding(plan=plan(base=BASE)), S.Actual({2024: year(1000, 100)})).problem
    assert "starting point" in S.score(holding(plan=plan(base=BASE)), S.Actual({2025: year(1, 1)})).problem
    loss = S.score(holding(plan=plan(base=BASE)), S.Actual({2024: year(1000, -5), 2025: year(1100, 20)}))
    assert by(loss, "ebitda").verdict == "" and by(loss, "ebitda").why_not


def full(rev, ebitda, **more):
    return {**year(rev, ebitda), "interest": 40.0, "capex": 30.0, "ebit": ebitda - 20, "net_income": 30.0, "cfo": 80.0, **more}


FULL = {"2024": full(1000, 100), "2025": full(1100, 120), "2026": full(1200, 140)}


def test_every_line_the_pitch_has_is_scored_with_coverage_and_credits_own_fccr():
    s = S.score(holding(plan=plan(base=FULL)), S.Actual({2024: full(1000, 100), 2025: full(1100, 120, interest=60.0, capex=60.0)}))
    assert [x.figure.key for x in s.lines] == [f.key for f in S.FIGURES]
    cov, fccr = by(s, "coverage"), by(s, "fccr")
    assert (cov.said, cov.came) == (pytest.approx(3.0), pytest.approx(2.0)) and cov.verdict == S.HIGH
    # (EBITDA - capex) / interest on both sides, never the indenture's EBITDA / fixed charges on one of them
    assert (fccr.said, fccr.came) == (pytest.approx(90 / 40), pytest.approx(60 / 60)) and fccr.verdict == S.HIGH
    assert by(s, "capex").verdict == by(s, "interest").verdict == S.HIGH                 # spending more is worse for a bondholder
    old = S.score(holding(plan=plan(base=BASE)), S.Actual({2024: full(1000, 100), 2025: full(1100, 120)}))
    assert not {"coverage", "fccr", "capex", "ebit"} & {x.figure.key for x in old.lines}     # a pitch saved with fewer lines


def test_the_score_is_about_accuracy_and_five_is_a_typical_miss():
    def score(**now):
        return S.score(holding(plan=plan(base=FULL)), S.Actual({2024: full(1000, 100), 2025: {**FULL["2025"], **now}}))
    assert score().points() == pytest.approx(10)
    line = by(score(revenue=1100 * 1.03), "revenue")
    assert line.points == pytest.approx(5)                                               # exactly a typical miss
    assert by(score(revenue=1100 * .97), "revenue").points == pytest.approx(5)           # too low costs as much as too high
    assert by(score(revenue=1100 * 1.5), "revenue").points < 1
    assert 5 < score(revenue=1100 * .97).points() < 10
    assert S.score(holding(plan=plan(base=FULL)), S.Actual({2024: full(1000, 100)})).points() is None       # no year closed
    later = S.score(holding(plan=plan(base=FULL)), S.Actual({2024: full(1000, 100), 2026: full(1200 * 1.045, 140)}))
    assert by(later, "revenue", 2026).points == pytest.approx(5)                         # the second year is harder to call


def test_the_main_lines_count_double():
    s = S.score(holding(plan=plan(base=FULL)), S.Actual({2024: full(1000, 100), 2025: full(1100, 120, cash=1e6)}))
    n = sum(2 if x.figure.main else 1 for x in s.lines)
    bad = [x for x in s.lines if x.points < 1]
    assert {x.figure.key for x in bad} == {"cash", "leverage"} and s.points() == pytest.approx(10 * (n - 3) / n, abs=.1)


@pytest.mark.parametrize("call, price, right", [("BUY", 110.0, True), ("BUY", 90.0, False), ("SELL", 90.0, True)])
def test_the_call_against_the_index(call, price, right):
    h = holding(call=call, purchase_date="2025-08-15", purchase_price=100.0)
    line, got = S.call_score(h, price, {"2025-08-15": 100.0, "2026-08-14": 107.0}, dt.date(2026, 8, 15))
    assert got is right and "high-yield index +7.0%" in line
    assert S.call_score(h, None, {}, dt.date(2026, 8, 15))[1] is None


def test_the_projections_are_kept_in_the_file():
    per = [NS(kind="A", year=2024, key="2024A"), NS(kind="A", year=2025, key="2025A"), NS(kind="LTM", year=2026, key="LTM"),
           NS(kind="P", year=2026, key="2026P")]
    m = NS(periods=per, last_fiscal_year=2025, year_end_month=12, scenario_kind="base", total_debt=lambda k: 400000.0,
           lines={"revenue": {"2024A": 9e5, "2025A": 1e6, "2026P": 1.1e6}, "adj_ebitda": {"2025A": 1e5, "2026P": 1.2e5}})
    got = S.plan_from_models([m])
    assert list(got["cases"]["base"]) == ["2025", "2026"] and got["cases"]["base"]["2026"]["revenue"] == 1100.0
    [back] = P.from_bytes(P.to_bytes(holding(plan=got)))
    assert back.plan == got
    old = json.loads(P.to_bytes(holding()).decode())                         # a file from before this feature
    del old["holdings"][0]["plan"]
    assert P.from_bytes(json.dumps(old))[0].plan == {}


def test_what_the_company_reported():
    facts = sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"])
    got = S.actuals(facts, 2023)
    assert sorted(got.years) == [2023, 2024, 2025] and got.ltm_end == "2026-09-30"
    assert got.years[2025]["revenue"] == pytest.approx(8157, abs=1) and got.years[2025]["ebitda"] > 1000
    assert got.years[2025]["fcf"] < got.years[2025]["ebitda"] and got.years[2025]["debt"] > 2000


def test_the_tab(monkeypatch):
    from test_positions_app import open_positions, text, upload
    raw = json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"]
    monkeypatch.setattr(P, "load_facts", lambda cik, fetch=True, **k: (sf.Facts(raw), ""))
    at = open_positions()
    assert any("No pitches yet" in str(i.value) for i in at.info)
    p = {"base_year": 2024, "year_end_month": 12, "cases": {"base": {
        "2024": year(8072, 1270), "2025": year(9000, 1500), "2026": year(9600, 1700)}}}
    at = upload(at, P.to_bytes([holding(plan=p), holding(company="Beta Corp", ticker="BETA", cusip="1")]))
    assert not at.exception, at.exception
    page = text(at)
    assert "Team's Record" not in page and "Too optimistic" in page and " / 10" in page
    assert any(" / 10" in e.label for e in at.expander) and "$9,000m (+11.5%)" in page
    assert not [b for b in at.get("download_button") if b.key == "score_download"]
    assert "without its projections" in page and "2026, so far (to 2026-09-30)" in page
