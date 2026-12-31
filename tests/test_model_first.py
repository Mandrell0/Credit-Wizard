"""What compares with the team's model waits for it, each topic of guidance is one row, and the analysts' forecasts say what
they mean for the debt. Nothing of the last company stays when the 10-Ks change."""
import html
import json
from pathlib import Path

import pytest

from engine import analysts as A, assumptions, guidance as G, model_loader
from test_app import run_app

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"


def guide(metric, segment, year, low, high=None, about="", basis="full year", page=1):
    unit = {"%": "%", "$": "$ millions", "bps": "bps"}.get(G.METRICS[metric][1], "")
    return G.Guide(metric, segment, about, basis, None, year, low, high if high is not None else low, "range", unit, False, "none",
                   [{"document": "call.pdf", "page": page, "quote": "words", "check": "found"}], True)


def estimate(year, earnings, ago=None, raised=0, cut=0):
    return A.Estimate(f"{year}-12-31", A.YEAR, 9000, 8900, 9100, 20, earnings, {90: ago, 30: ago}, raised, cut)


def test_capex_is_one_topic_with_its_years_and_segments_inside():
    got = G.by_topic([guide("capex", "Total", 2026, 600), guide("capex_pct_revenue", "Total", 2026, 8, 10), guide("capex", "LTL", 2026, 500),
                      guide("capex", "total", 2026, 600, page=4), guide("capex", "Total", None, 700, basis="long term"),
                      guide("revenue_growth", "Total", 2026, 6), guide("other", "Total", 2026, 30, about="pension income")])
    assert [t for t, _ in got] == ["Revenue", "Capital expenditures", "Pension income"]
    capex = dict(got[1][1])
    assert list(capex) == ["Whole company, 2026", "LTL, 2026", "Whole company, long term"]
    says = capex["Whole company, 2026"]
    assert [t for t, _ in says] == ["about $600m", "8% to 10% of revenue"] and [s["page"] for s in says[0][1]] == [1, 4]


def test_the_same_check_made_twice_is_shown_once():
    v = lambda scope, model="8%": assumptions.Verdict("g", "p", model, "6%", "s", "w", "f", topic="Capital expenditures", scope=scope)  # noqa: E731
    got = assumptions.by_topic([v("LTL, 2026"), v("LTL, 2026"), v("Whole company, 2026"), v("LTL, 2026", "9%")])
    assert len(got) == 1 and len(got[0][1]) == 3


def test_leverage_and_coverage_come_from_the_analysts_earnings():
    m = model_loader.load_team_model(str(BASE))
    p = m.projected[0]
    own = m.value("net_income", p.key) / 1000 / 100                   # the model's own net income, on 100mm shares
    c = A.credit_years([estimate(p.year, own)], m, 100)[0]
    assert c.theirs == pytest.approx(m.value("ebitda", p.key) / 1000)   # the same profit gives the model's own EBITDA back
    assert c.leverage(c.theirs) == pytest.approx(m.total_debt(p.key) / 1000 / c.theirs)
    assert c.coverage(c.ours) == pytest.approx(m.value("adj_ebitda", p.key) / m.value("interest", p.key))
    loss = A.credit_years([estimate(p.year, -30)], m, 100)[0]
    assert loss.theirs < 0 and loss.leverage(loss.theirs) is None and A.credit_reading([loss])
    assert A.credit_years([estimate(p.year, own)], m, 0) == [] and A.credit_years([estimate(2050, 5)], m, 100) == []


def test_the_credit_reading_says_which_way_it_matters():
    c = lambda theirs, interest=100: A.CreditYear(2026, theirs, 1000, 3000, interest)                    # noqa: E731
    assert "don't expect" in A.credit_reading([c(800)])[0] and "cushion" in A.credit_reading([c(1200)])[0]
    assert "holds on" in A.credit_reading([c(1010)])[0]
    assert "below the 2.0x" in A.credit_reading([c(900, 600)])[1] and "above the 2.0x" in A.credit_reading([c(900)])[1]
    assert "share count" in A.credit_reading([c(100)])[0]


def test_the_direction_is_a_warning_only_when_forecasts_are_cut():
    assert "early warning" in A.direction_reading([estimate(2026, 4.0, 5.0, 1, 9)])
    assert "supportive" in A.direction_reading([estimate(2026, 6.0, 5.0, 9, 1)])
    assert "steady" in A.direction_reading([estimate(2026, 5.0, 5.0)]) and A.direction_reading([estimate(2026, 5.0)]) == ""
    assert estimate(2026, -2.0, -1.0).change(90) == -1                              # a bigger loss is a cut


def text(tab) -> str:
    return html.unescape(" ".join(str(x.value) for x in [*tab.markdown, *tab.info, *tab.caption, *tab.subheader]))


def tab(at, label):
    return next(t for t in at.tabs if t.label == label)


def test_without_a_model_the_comparisons_ask_for_one(tmp_path, monkeypatch):
    from engine import market
    raw = {"estimates": [{"date": "2026-12-31", "horizon": "fiscal year", "revenue_estimate_average": "9000000000", "eps_estimate_average": "5"}]}
    (tmp_path / "e.json").write_text(json.dumps({"1166003": {"ticker": "XPO", "fetched": "2026-12-14", "raw": raw}}))
    monkeypatch.setattr(market, "ESTIMATES_CACHE", tmp_path / "e.json")
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    assert text(tab(at, "Projections")).count("Upload your model first.") == 1
    at.checkbox(key="seg_sample").check().run()
    at.checkbox(key="gd_sample").check().run()
    assert not at.exception, at.exception
    said, check = text(tab(at, "Projections")), text(tab(at, "Model Check and Consolidations"))
    assert said.count("Upload your model first.") == 2 and "guidance read and used where they fit" in said
    assert "Analysts' average" not in said and "Your Revenue build" not in said
    assert "The 10-K numbers" not in check
    labels = [e.label for e in at.expander]
    assert "What management said" in labels and not any(x.startswith("Check a number") for x in labels)
    first = tab(at, "Model Check and Consolidations").subheader[0].value
    assert first == "Income statement and balance sheet: keep separate or combine"
    table = next(str(m.value) for m in at.markdown if "Management says</th>" in str(m.value))
    assert table.count(">Capital expenditures</td>") <= 1 and table.count(">Revenue</td>") == 1
    at.checkbox(key="review_sample").check().run()
    assert not at.exception, at.exception
    said = text(tab(at, "Projections"))
    assert "Upload your model first." not in said and "Analysts' average" in said
    heads = [s.value for s in tab(at, "Model Check and Consolidations").subheader]       # the consolidation leads, with a model too
    assert heads[0] == "Income statement and balance sheet: keep separate or combine" and "Against the 10-Ks" in heads


def test_the_last_companys_build_and_model_go_when_the_10ks_change():
    at = run_app()
    at.radio(key="function").set_value("Build and Improve the Model").run()
    at.checkbox(key="seg_sample").check().run()
    assert at.session_state["export_rev_build"] is not None
    at.checkbox(key="seg_sample").uncheck().run()
    assert not at.exception, at.exception
    assert "export_rev_build" not in at.session_state and "export_cost_build" not in at.session_state


def test_another_companys_built_model_is_not_checked_against_these_10ks(monkeypatch):
    from types import SimpleNamespace as N
    from engine import documents
    folder = ROOT / "fixtures" / "segments" / "docs"
    doc = documents.load(folder, next(folder.glob("*.json")).stem)
    at = run_app()
    at.session_state["sec_core"] = {"cik": 1166003, "ticker": "XPO", "name": "XPO, Inc.", "tenks": [doc], "guides": [], "eightks": [], "since": "2025-12-31"}
    at.session_state["mx_result"] = (999, N(company="Acme"), BASE.read_bytes(), None, "")
    at.radio(key="function").set_value("Build and Improve the Model").run()
    assert not at.exception, at.exception
    assert "Upload your model first." in text(tab(at, "Projections"))
    at.session_state["mx_result"] = (1166003, N(company="XPO, Inc."), BASE.read_bytes(), None, "")
    at.run()
    assert "Upload your model first." not in text(tab(at, "Projections"))


def test_a_check_says_when_it_is_growth_or_a_share_of_revenue():
    assert G.scope(guide("capex_pct_revenue", "Total", 2026, 8), True) == "Whole company, 2026, % of revenue"
    assert G.scope(guide("revenue_growth", "LTL", 2026, 8), True) == "LTL, 2026, growth"
    assert G.scope(guide("capex", "LTL", 2026, 8), True) == "LTL, 2026"
