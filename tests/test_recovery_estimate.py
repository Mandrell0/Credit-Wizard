"""Recovery assumptions worked out by the app (S&P's approach) when no S&P report is entered."""
import json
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
    assert "Transportation" in e.how["ebitda_multiple"]


def test_unknown_industry_and_abl_revolver():
    cap, model = xpo()
    cap.instruments[0].name = "ABL revolving credit facility"
    e = rec.estimate(cap, model, None)
    assert e.assumptions["ebitda_multiple"] == rec.DEFAULT_MULTIPLE and e.assumptions["revolver_draw_at_default"] == 0.6


def test_sp_report_wins():
    saved = json.loads((ROOT / "fixtures/xpo_sp_recovery.json").read_text())
    assert rec.has_sp_assumptions(saved)
    blank = {"assumptions": {"ebitda_at_emergence": 0}, "source": {"date": "not entered"}}
    assert not rec.has_sp_assumptions(blank)
