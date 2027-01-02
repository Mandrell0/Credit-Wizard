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
    sales = sum(model.value("revenue", p.key) for p in [p for p in model.periods if p.kind == "A" and p.key != "LTM"][-3:]) / 3
    assert maint == pytest.approx(0.03 * sales) and abs(maint - 0.5 * 475000) < 0.0025 * sales     # half of capex, to 0.5%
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
    for today's debt; S&P's multiple and $587mm terminal value stay. The result, 23.9% (grade '5', BB), matches
    S&P raising the unsecured notes to BB (one notch under the BB+ issuer) in Aug 2026."""
    import copy
    from engine.recovery import run_recovery
    old = copy.deepcopy(sp)
    est = rec.refresh_old_report(old, cap, base)
    assert est is not None and old["source"]["refreshed"] == "2026-09-30"
    a = old["assumptions"]
    assert a["ebitda_at_emergence"] == pytest.approx(sum(x for _, x in est.parts))
    assert a["ebitda_at_emergence"] == pytest.approx(466927.286, abs=1)
    assert a["priority_claims"] == pytest.approx(257000)                 # finance leases on the 10-Q
    assert (a["ebitda_multiple"], a["discrete_asset_value"]) == (5.0, 587000)   # S&P's, kept
    assert "S&P's 2023 figure was $408mm" in est.how["ebitda_at_emergence"]
    a.update(rec.unpaid_interest(cap, base))
    r = run_recovery(cap, old, "today")
    half = {i.id: 1 + a["claim_rates"][i.id] / 2 for i in cap.instruments if i.id != "finance_leases"}
    secured = 510000 * half["revolver"] + sum(i.principal * half[i.id] for i in cap.instruments if i.secured and not i.is_revolver)
    unsecured = sum(i.principal * half[i.id] for i in cap.instruments if i.secured is False)
    left = (466927.286 * 5.0 + 587000) * 0.95 - 257000 - secured
    assert r.recovery_pct == pytest.approx(100 * left / unsecured, abs=0.01)
    assert round(r.recovery_pct, 1) == 23.9 and r.grade == "5" and r.issue_rating == "BB"
    assert "the app redid EBITDA at default ($467mm)" in r.stale

    fresh = copy.deepcopy(sp)
    fresh["source"]["date"] = "2026-08-20"
    assert rec.refresh_old_report(fresh, cap, base) is None and fresh["assumptions"] == sp["assumptions"]


# ------------------------------------------------------- S&P's other steps (Milestone 22)

def _result(cap, assumptions, **k):
    from engine.recovery import run_recovery
    return run_recovery(cap, {"assumptions": assumptions, "source": {"document": "Estimated", "criteria": "", "url": "", "date": "today"},
                              "published": {}}, "today", **k)


@pytest.mark.parametrize("capex, dna, share", [(0, 500, 0.02), (600, 900, 0.03), (580, 900, 0.03), (5000, 9000, 0.06), (5000, 400, 0.04)])
def test_maintenance_capex_stays_between_sps_limits(capex, dna, share, monkeypatch):
    cap, model = xpo()
    figures = {"capex": capex, "dna": dna}
    monkeypatch.setattr(rec, "_ltm", lambda m, k: figures.get(k))
    monkeypatch.setattr(rec, "_average_revenue", lambda m: 10000)
    assert rec.estimate(cap, model).parts[2][1] == pytest.approx(share * 10000)
    monkeypatch.setattr(rec, "_average_revenue", lambda m: None)              # no revenue: half of capex, and it says so
    name, amount = rec.estimate(cap, model).parts[2]
    assert amount == min(capex / 2, dna) and "no revenue" in name


def test_finance_leases_from_the_filing_are_used_only_when_the_table_lists_none():
    cap, model = xpo()
    found = {"finance": 400000, "operating": 50000, "form": "10-K for 2025-12-31"}
    assert rec.estimate(cap, model, leases_found=found).assumptions["priority_claims"] == 257000        # listed: not twice
    cap.instruments = [i for i in cap.instruments if "lease" not in i.name.lower()]
    a = rec.estimate(cap, model, leases_found=found).assumptions
    assert a["priority_claims"] == 400000 and "10-K for 2025-12-31" in a["priority_why"]
    none = rec.estimate(cap, model, leases_found={"finance": None, "form": "10-K"}).assumptions
    assert none["priority_claims"] == 0 and "no finance leases found" in none["priority_why"]
    assert "could not be checked" in rec.estimate(cap, model).assumptions["priority_why"]
    cap.instruments[-1].name = "Other debt"
    cap.instruments[-1].principal = 450000
    assert rec.estimate(cap, model, leases_found=dict(found, inside_debt=True)).assumptions["priority_claims"] == 0


def test_a_lease_marked_secured_is_paid_once():
    cap, model = xpo()
    a = rec.estimate(cap, model).assumptions
    before = _result(cap, a).recovery_pct
    lease = next(i for i in cap.instruments if "lease" in i.name.lower())
    for said in (True, False):
        lease.secured = said
        assert _result(cap, a).recovery_pct == before


def test_a_note_when_leases_are_large():
    cap, _ = xpo()
    assert rec.lease_note(cap, {"finance": 1, "operating": 10000}) == ""
    assert "Leases are large" in rec.lease_note(cap, {"finance": 1, "operating": 900000})


def test_six_months_of_unpaid_interest_joins_every_claim():
    cap, model = xpo()
    a = rec.estimate(cap, model).assumptions
    r, off = _result(cap, a), _result(cap, dict(a, unpaid_months=0))
    extra = sum(rec._owed(i, 0.85) * a["claim_rates"][i.id] / 2 for i in cap.instruments if i.secured)
    assert r.secured_claims - off.secured_claims == pytest.approx(extra) and r.unsecured_claims > off.unsecured_claims
    assert r.recovery_pct <= off.recovery_pct
    assert any("6 months of unpaid interest" in s for s in r.explanation.steps)


def test_a_missing_rate_takes_the_others_average_and_is_said():
    cap, model = xpo()
    one = next(i for i in cap.instruments if i.id == "notes_2032")
    one.rate = None
    c = rec.unpaid_interest(cap, model)
    assert c["claim_rates"]["notes_2032"] == c["average_rate"] > 0.05 and c["rates_missing"] == [one.name]
    assert "average of the other debt" in rec.rate_note(c)
    one.rate = 0.0                                                           # a real 0% note is not a missing rate
    assert rec.unpaid_interest(cap, model)["claim_rates"]["notes_2032"] == 0
    for i in cap.instruments:
        i.rate = i.sofr_margin = None
    assert "Don't rely on this recovery: 100%" in rec.rate_note(rec.unpaid_interest(cap, model))


def test_the_rebound_raises_only_the_value():
    cap, model = xpo()
    a = rec.estimate(cap, model).assumptions
    assert a["rebound"] == 0
    r, up = _result(cap, a), _result(cap, dict(a, rebound=0.15))
    assert up.net_ev == pytest.approx(r.net_ev * 1.15) and up.secured_claims == r.secured_claims
    assert up.at_lower == _result(cap, dict(a, rebound=0.15), multiple=a["ebitda_multiple"] - 0.5).recovery_pct


def test_lease_totals_come_from_the_newest_filing_that_gives_them():
    from engine import filing_terms
    from engine.sec_facts import Facts
    def one(end, val, form, start=None, fp="FY"):
        return {"end": end, "val": val, "form": form, "fp": fp, "filed": end, **({"start": start} if start else {})}
    usd = lambda *xs: {"units": {"USD": list(xs)}}
    got = filing_terms.lease_totals(Facts({"facts": {"us-gaap": {
        "NetIncomeLoss": usd(one("2025-12-31", 1, "10-K", "2025-01-01"), one("2026-06-30", 1, "10-Q", "2026-01-01", "Q2")),
        "FinanceLeaseLiability": usd(one("2025-12-31", 402e6, "10-K")),
        "OperatingLeaseLiabilityCurrent": usd(one("2026-06-30", 10e6, "10-Q")),
        "OperatingLeaseLiabilityNoncurrent": usd(one("2026-06-30", 90e6, "10-Q"))}}}))
    assert (got["finance"], got["operating"], got["form"]) == (402000, 100000, "10-K for 2025-12-31")
