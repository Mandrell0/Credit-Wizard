"""Expected loss until maturity, 'If broken' clauses, the debt capacity verdict, the hidden Z-score chart, the
section order and the most similar defaults."""
import json
import re

import pytest

from conftest import ROOT
from engine import breach, commentary as cm, default_history as dh
from engine.recovery import loss_to_maturity
from conftest import needs_bloomberg, _bloomberg


def test_loss_to_maturity_compounds_instead_of_multiplying():
    life = loss_to_maturity(5, 40.0, 100000, one_year_prob=0.10)
    assert life.cumulative_prob == pytest.approx(1 - 0.9 ** 5)          # 40.95%, not 50%
    assert life.expected_loss_rate == pytest.approx((1 - 0.9 ** 5) * 0.60)
    assert life.expected_loss_dollars == pytest.approx(100000 * (1 - 0.9 ** 5) * 0.60)


def test_a_different_bloomberg_time_frame_is_used_when_given():
    life = loss_to_maturity(5, 40.0, one_year_prob=0.01, other_prob=0.06, other_years=5)
    assert life.cumulative_prob == pytest.approx(0.06)                  # 5-year chance over 5 years
    assert "5-year" in life.source
    assert loss_to_maturity(3, 40.0) is None                            # nothing entered
    assert loss_to_maturity(0, 40.0, one_year_prob=0.01) is None        # already matured


def test_every_if_broken_quote_is_on_its_page():
    docs = {"revolver": "XPO Revolver CA.pdf", "indenture": "XPO - 7.125% Bond Indenture.pdf"}
    pages = {}
    for f in (ROOT / "document_cache").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        for key, name in docs.items():
            if d.get("name") == name:
                pages[key] = [p if isinstance(p, str) else (p.get("text") or "") for p in d["pages"]]
    if len(pages) < 2:
        pytest.skip("the sample documents have not been read on this computer")
    squash = lambda s: re.sub(r"\s+", "", s)
    for it in json.loads((ROOT / "fixtures" / "xpo_breach.json").read_text(encoding="utf-8"))["items"]:
        s = it["source"]
        assert squash(s["quote"]) in squash(pages[s["document"]][s["page"] - 1]), it["text"]


def test_if_broken_differs_for_bank_tests_and_the_bond_test(terms):
    by_kind = {c.kind: c for c in terms.covenants}
    bank, sourced = breach.if_broken(by_kind["maintenance"], terms)
    assert sourced and any("event of default" in t for t, _ in bank)
    assert all(s.page and s.quote for _, s in bank)
    bond, _ = breach.if_broken(by_kind["incurrence"], terms)
    assert bond[0][0].startswith("Not a default")


def test_a_company_without_sourced_clauses_gets_the_general_rule(terms):
    c = next(c for c in terms.covenants if c.kind == "maintenance")
    items, sourced = breach.if_broken(c, terms, clauses=[])
    assert not sourced and items[0][1] is None


def test_capacity_reading_explains_this_case_without_a_label(result, terms):
    s = result.scenarios[0]
    text = " ".join(cm.capacity_reading(s, terms))
    assert "for credit" not in text and "Watch" not in text              # no good/bad label any more
    assert "ratio debt" in text and "leverage would go from 2.2x" in text
    assert "could be secured" in text and "% of its cash" in text


@needs_bloomberg
def test_similar_defaults_rank_by_points():
    d = dh.load_defaults()
    picks = dh.similar(d, "Transportation", "Trucking and logistics", "BB+", 2.2, 4.5)
    assert len(picks) == 3
    assert [p.points for p in picks] == sorted((p.points for p in picks), reverse=True)
    assert picks[0].default.company == "Yellow Corp"                   # trucking like XPO, leverage 4.5x
    air = dh.similar(d, "Transportation", "Airlines", None, None, None)
    assert all(p.default.business == "Airlines" for p in air)
    assert dh.business_of_sic(4700) == "Trucking and logistics" and dh.business_of_sic(4512) == "Airlines"


streamlit_testing = pytest.importorskip("streamlit.testing.v1")


def test_results_order_maturity_cards_hidden_z_chart_and_similar_table():
    at = streamlit_testing.AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    at.session_state["drsk"] = 1.5
    at.run()
    assert not at.exception
    heads = [s.value for s in at.subheader]
    el = next(i for i, h in enumerate(heads) if h.startswith("Expected loss"))
    fair = next(i for i, h in enumerate(heads) if h.startswith("Fair price"))
    assert el < fair
    text = [str(m.value) for m in at.markdown]
    assert any(t.startswith("**Until maturity") for t in text)
    assert any("If broken:" in t and "p.133" in t for t in text)
    assert any("What this means for" in t for t in text)
    assert _bloomberg.hidden() or any("Why similar" in t for t in text)     # from the Bloomberg default list
    assert at.toggle(key="graph_zscore").value is False
    # the industry (Bloomberg default list), maturity and index spread charts until a graph is asked for
    assert len(at.get("vega_lite_chart")) == (2 if _bloomberg.hidden() else 3)
    at.toggle(key="graph_zscore").set_value(True).run()
    assert len(at.get("vega_lite_chart")) >= 2


def test_capacity_commentary_follows_each_case(terms, cap, sp):
    from conftest import BASE, DOWNSIDE
    from engine.analysis import Options, analyze
    from engine.model_loader import load_team_model
    res = analyze([load_team_model(BASE), load_team_model(DOWNSIDE)], terms, cap, sp, Options())
    base, down = (" ".join(cm.capacity_reading(s, terms)) for s in res.scenarios)
    assert "buybacks" in base and "paying down debt" in down               # each case gets its own reading
    trend = cm.capacity(res.scenarios[1], terms)[1]
    assert "falls to" in trend and "2028P" in trend and "recovers to" in trend   # the dip is not skipped


def test_expected_yield_until_maturity_uses_the_yearly_loss():
    one = loss_to_maturity(4.5, 40.0, one_year_prob=0.015)
    assert one.yearly_loss_rate == pytest.approx(0.015 * 0.60)        # same as the 1-year card
    five = loss_to_maturity(4.5, 40.0, one_year_prob=0.015, other_prob=0.10, other_years=5)
    assert five.yearly_loss_rate == pytest.approx((1 - 0.9 ** 0.2) * 0.60)
    assert five.yearly_loss_rate > one.yearly_loss_rate               # more risk later lowers the yield


def test_recovery_switch_changes_the_expected_loss():
    at = streamlit_testing.AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    at.session_state["drsk"] = 1.5
    at.run()
    assert not at.exception

    def loss_card():
        html = " ".join(str(m.value) for m in at.markdown)
        m = re.search(r"Expected loss a year.*?×\s*[\d.]+%\s+(\d+\.\d\d)%", re.sub(r"<[^>]+>", " ", html), re.S)
        return float(m.group(1))

    assert at.radio(key="el_recovery").value == "sp"                  # S&P method by default
    # the sample's S&P report is from 2023, so the app redoes it for today's debt: 24.3% recovery
    assert loss_card() == pytest.approx(1.14, abs=0.01)                # 1.5% x 75.7% loss
    at.radio(key="el_recovery").set_value("historical").run()
    assert loss_card() == pytest.approx(0.90, abs=0.01)                # 1.5% x 60% loss
    # S&P's own published recovery for our bond (the sample has grade '6' and 0%)
    assert at.radio(key="el_recovery").options == ["S&P method (24.3%)", "S&P published (0%)", "Historical average (40%)"]
    at.radio(key="el_recovery").set_value("sp_published").run()
    assert loss_card() == pytest.approx(1.50, abs=0.01)                # 1.5% x 100% loss
    grade = next(b for b in at.selectbox if str(b.key).startswith("sp_grade_"))
    grade.set_value("3").run()                                         # a grade alone: the middle of 50-70%
    assert not at.exception, at.exception
    assert loss_card() == pytest.approx(0.60, abs=0.01)                # 1.5% x 40% loss
    assert any("recovery grade (50-70%)" in str(m.value) for m in at.markdown)          # said in the card's note


def test_missing_interest_rates_do_not_crash_the_analysis(terms, sp, tmp_path):
    """Documents read by the AI sometimes give a debt list with no interest rates."""
    from conftest import BASE, FIX
    from engine.analysis import Options, analyze
    from engine.model_loader import load_team_model
    from engine.refinancing import next_large_maturity, refinancing_estimate
    from engine.terms import load_capital_structure
    raw = json.loads((FIX / "xpo_capital_structure.json").read_text(encoding="utf-8"))
    for i in raw["instruments"]:
        i["rate"] = None
    f = tmp_path / "no_rates.json"
    f.write_text(json.dumps(raw), encoding="utf-8")
    cap = load_capital_structure(f)
    assert next_large_maturity(cap) is not None
    assert refinancing_estimate(cap) is None                          # no coupon: no estimate, no crash
    res = analyze([load_team_model(BASE)], terms, cap, sp, Options())
    assert res.refinancing is None


def test_blank_heavy_inputs_still_run_and_list_the_gaps(sp):
    """Blanks everywhere: no rates, no cash, no as-of date, an instrument with no principal, a covenant with no
    source and one with no limit. The analysis still runs and lists what was skipped."""
    from conftest import BASE, FIX
    from engine.analysis import Options, analyze
    from engine.model_loader import load_team_model
    from engine.terms import capital_structure_from_dict, terms_from_dict
    raw_t = json.loads((FIX / "xpo_terms.json").read_text(encoding="utf-8"))
    raw_c = json.loads((FIX / "xpo_capital_structure.json").read_text(encoding="utf-8"))
    for i in raw_c["instruments"]:
        i["rate"] = None
    raw_c["instruments"][0]["principal"] = None
    raw_c.pop("cash", None)
    raw_c.pop("as_of", None)
    covs = raw_t["covenants"]
    covs[0].pop("source", None)
    if len(covs) > 1:
        covs[1]["threshold"] = None
    problems = []
    terms = terms_from_dict(raw_t, "test", problems=problems)
    cap = capital_structure_from_dict(raw_c, problems=problems)
    assert any("cash" in p.lower() for p in problems)
    res = analyze([load_team_model(BASE)], terms, cap, sp, Options())
    assert res.scenarios                                        # it ran
    assert res.refinancing is None
    assert any("rate" in p.lower() for p in res.open_items)


def test_strict_loading_still_refuses_bad_terms():
    from conftest import FIX
    from engine.terms import TermsError, terms_from_dict
    raw = json.loads((FIX / "xpo_terms.json").read_text(encoding="utf-8"))
    raw["covenants"][0].pop("source", None)
    with pytest.raises((TermsError, KeyError, ValueError, TypeError)):
        terms_from_dict(raw, "test")


def test_app_runs_with_a_blank_heavy_company_and_shows_whats_missing():
    from streamlit.testing.v1 import AppTest
    from conftest import FIX
    raw_c = json.loads((FIX / "xpo_capital_structure.json").read_text(encoding="utf-8"))
    for i in raw_c["instruments"]:
        i["rate"] = None
    raw_c.pop("cash", None)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=300)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    at.run()
    assert not at.exception
    at.session_state["base_bundle"]["capital_structure"] = raw_c
    at.session_state["bundle_version"] = at.session_state["bundle_version"] + 1
    at.run()
    assert not at.exception
    labels = [e.label for e in at.expander]
    assert any(l.startswith("What's missing or didn't work") for l in labels), labels


def test_whats_missing_leaves_out_what_the_user_types_in(result):
    text = " ".join(result.open_items)
    assert "DRSK" not in text and "YAS" not in text and "S&P" not in text
