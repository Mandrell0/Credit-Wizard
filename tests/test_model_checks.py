"""The model review: label-based checks of the team's spreadsheet."""

import datetime as dt

from conftest import ROOT

from engine import model_checks as mc
from engine import zscore as zs
from engine.model_loader import load_team_model
from engine.notes import payout_table
from engine.terms import load_capital_structure

BASE = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"


def findings():
    cap = load_capital_structure(ROOT / "fixtures" / "xpo_capital_structure.json")
    return mc.review_model(BASE, load_team_model(BASE), cap)


def test_model_issues_found():
    f = findings()
    model = " ".join(x.text for x in f if x.kind == mc.MODEL)
    app = " ".join(x.text for x in f if x.kind == mc.APP)
    assert "-$83.5mm (2024), -$38.5mm (2025), -$53.5mm (LTM)" in model     # Adjusted EBITDA check row
    assert "1st lien" in model                                               # high priority only:
    assert "restructuring" not in model and "placeholder" not in model      # under $10mm / labels left out
    assert "#REF!" not in model and "Debt Service Coverage" not in model
    assert "$125mm bought back" in model                                     # past buybacks missing
    assert app == ""                                                         # no projection judgement calls
    assert "could not run" not in model
    assert all(len(x.text) < 200 for x in f)                                # one line each


def test_stale_price_uses_the_date():
    m = load_team_model(BASE)
    assert mc.stale_price(m, today=dt.date(2026, 10, 1)) == []
    assert "days old" in mc.stale_price(m, today=dt.date(2026, 12, 1))[0].text


def test_cash_uses_add_up():
    m = load_team_model(BASE)
    rows = payout_table(m, {}, {})
    assert rows[0].period == "2023A"
    for y in rows:
        assert abs(y.debt_repaid + y.total + y.added_to_cash + y.other_uses - y.cash_generated) < 1


def test_rating_position():
    assert zs.rating_position(4.79, zs.Z_DOUBLE_PRIME).startswith("Between the BBB- median (5.05) and the BB+")
    assert zs.zone(4.79, zs.Z_DOUBLE_PRIME) == zs.GREY and zs.zone(4.30, zs.Z_DOUBLE_PRIME) == zs.DISTRESS
