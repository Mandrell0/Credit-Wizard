"""Recovery assumptions worked out by the app (S&P's approach) when no S&P report is entered."""
import json
import pytest
from pathlib import Path

from engine import recovery_estimate as rec
from engine.model_loader import load_team_model
from engine.terms import capital_structure_from_dict

ROOT = Path(__file__).resolve().parent.parent


def xpo():
    cap = capital_structure_from_dict(json.loads((ROOT / "fixtures/xpo_capital_structure.json").read_text()))
    return cap, load_team_model(str(ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"))


def test_ebitda_at_default_covers_fixed_charges_and_lands_near_sp():
    cap, model = xpo()
    e = rec.estimate(cap, model, "Transportation")
    a = e.assumptions
    assert abs(sum(v for _, v in e.parts) - a["ebitda_at_emergence"]) < 1e-6
    interest, amort, maint = (v for _, v in e.parts)
    assert round(amort) == round(0.01 * (500000 + 285000))                  # term loans A and B, 1% a year
    assert round(maint) == round(0.5 * 475000)                              # half of capex (below depreciation)
    assert 380000 < a["ebitda_at_emergence"] < 480000                       # S&P's own figure was $408mm
    assert a["ebitda_multiple"] == 5.0 and a["admin_cost_pct"] == 0.05 and a["revolver_draw_at_default"] == 0.85
    assert a["priority_claims"] == 257000                                   # finance leases
    assert "S&P's multiple for transportation, cyclical (Table 11" in e.how["ebitda_multiple"]


def test_unknown_industry_and_abl_revolver():
    cap, model = xpo()
    cap.instruments[0].name = "ABL revolving credit facility"
    e = rec.estimate(cap, model, None)
    assert e.assumptions["ebitda_multiple"] == rec.rm.UNKNOWN and e.assumptions["revolver_draw_at_default"] == 0.6


def test_sp_report_wins():
    saved = json.loads((ROOT / "fixtures/xpo_sp_recovery.json").read_text())
    assert rec.has_sp_assumptions(saved)
    blank = {"assumptions": {"ebitda_at_emergence": 0}, "source": {"date": "not entered"}}
    assert not rec.has_sp_assumptions(blank)


def test_old_sp_report_is_refreshed_for_todays_debt(cap, sp, base):
    """S&P's XPO report is from Dec 2023; the 10-Q is Sep 2026. EBITDA at default and priority claims are redone
    for today's debt; S&P's multiple and $587mm terminal value stay. The result, 24.3% (grade '5', BB), matches
    S&P raising the unsecured notes to BB (one notch under the BB+ issuer) in Aug 2026."""
    import copy
    from engine.recovery import run_recovery
    old = copy.deepcopy(sp)
    est = rec.refresh_old_report(old, cap, base)
    assert est is not None and old["source"]["refreshed"] == "2026-09-30"
    a = old["assumptions"]
    assert a["ebitda_at_emergence"] == pytest.approx(sum(x for _, x in est.parts))
    assert a["ebitda_at_emergence"] == pytest.approx(452357.75)
    assert a["priority_claims"] == pytest.approx(257000)                 # finance leases on the 10-Q
    assert (a["ebitda_multiple"], a["discrete_asset_value"]) == (5.0, 587000)   # S&P's, kept
    assert "S&P's 2023 figure was $408mm" in est.how["ebitda_at_emergence"]
    r = run_recovery(cap, old, "today")
    left = (452357.75 * 5.0 + 587000) * 0.95 - 257000 - 2125000
    assert r.recovery_pct == pytest.approx(100 * left / 1335000)
    assert round(r.recovery_pct, 1) == 24.3 and r.grade == "5" and r.issue_rating == "BB"
    assert "the app redid EBITDA at default ($452mm)" in r.stale

    fresh = copy.deepcopy(sp)
    fresh["source"]["date"] = "2026-08-20"
    assert rec.refresh_old_report(fresh, cap, base) is None and fresh["assumptions"] == sp["assumptions"]
