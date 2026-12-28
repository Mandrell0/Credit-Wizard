"""Starting recovery assumptions for any company, following the approach S&P describes in its recovery criteria
("Recovery Rating Criteria For Corporate Issuers", March 31, 2026), worked out from the team's model and the 10-Q
debt table. Used when no S&P recovery report has been entered: S&P's own numbers, when typed in, always win.

- EBITDA at default: S&P lets EBITDA fall until it only just covers the fixed charges at default: interest (on the
  debt then, with the revolver mostly drawn), required term loan repayments and maintenance capital spending
  (assumed half of capex, never more than depreciation: a common rule of thumb, adjustable).
- Multiple: a typical distressed-sale multiple for the industry (a starting point: S&P's own sector table is not
  public, so this one is the app's).
- Admin costs 5%, revolver 85% drawn (60% for an asset-based revolver): S&P's standard figures.
- Priority claims: finance leases (paid ahead of the lenders in S&P's waterfall).
- Assets valued on their own: 0 (a judgment, e.g. property S&P values apart from the business).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Optional

ADMIN = 0.05
REVOLVER_DRAW = 0.85
ABL_DRAW = 0.60
TERM_LOAN_AMORTIZATION = 0.01            # a year, the usual for institutional term loans
MAINTENANCE_SHARE = 0.5                  # of capex: the rest is assumed to be growth spending a distressed company stops
DEFAULT_SOFR = 0.04                      # when the model has no SOFR row
YEARS_TO_DEFAULT = 3

# industry (engine.default_history groups) -> a typical distressed EBITDA multiple
MULTIPLES = {
    "Transportation": 5.0, "Industrials and manufacturing": 5.5, "Chemicals": 5.5, "Metals and mining": 4.5,
    "Oil and gas": 4.5, "Retail and restaurants": 5.0, "Homebuilding and building materials": 5.5, "Autos": 4.5,
    "Paper and packaging": 5.5, "Food, beverage and agriculture": 6.0, "Utilities and power": 6.5,
    "Technology": 6.5, "Aerospace and defense": 6.0, "Consumer products": 5.5, "Healthcare": 6.5,
    "Media and telecom": 6.0, "Leisure, gaming and hotels": 6.0, "Wholesale and distribution": 5.0,
    "Business services": 6.0,
}
DEFAULT_MULTIPLE = 5.5
HOMES_SHARE = 0.5              # a homebuilder's homes and land in a default: half their book value


@dataclass
class Estimate:
    assumptions: dict
    how: dict = field(default_factory=dict)          # assumption -> how it was worked out, in plain words
    parts: list = field(default_factory=list)        # EBITDA at default, piece by piece: (name, $000)


def _ltm(model, key: str) -> Optional[float]:
    if model is None or not model.lines.get(key):
        return None
    for k in ("LTM",) + tuple(p.key for p in reversed(model.periods) if p.kind == "A"):
        try:
            v = model.value(key, k)
        except KeyError:
            continue
        if v is not None:
            return v
    return None


def _money(v: float) -> str:
    return f"${v / 1000:,.0f}mm"


def estimate(cap, model=None, industry: Optional[str] = None, today: Optional[dt.date] = None) -> Estimate:
    today = today or dt.date.today()
    sofr = None
    if model is not None and model.lines.get("sofr") and model.projected:
        sofr = model.value("sofr", model.projected[0].key)
    sofr = sofr if sofr is not None else DEFAULT_SOFR

    abl = any(i.is_revolver and any(w in i.name.lower() for w in ("abl", "asset-based", "asset based"))
              for i in cap.instruments)
    draw = ABL_DRAW if abl else REVOLVER_DRAW
    interest, amort, leases = 0.0, 0.0, 0.0
    for i in cap.instruments:
        if "lease" in i.name.lower():
            leases += i.principal
            continue
        owed = max((i.commitment or 0.0) * draw, i.principal or 0.0) if i.is_revolver else i.principal
        if i.rate_type == "floating" or (i.rate is None and i.sofr_margin is not None):
            rate = sofr + (i.sofr_margin or 0.0)
        else:
            rate = i.rate or 0.0
        interest += owed * rate
        if "term loan" in i.name.lower():
            amort += i.principal * TERM_LOAN_AMORTIZATION
    capex, dna = _ltm(model, "capex"), _ltm(model, "dna")
    base = abs(capex) if capex is not None else abs(dna or 0.0)
    maint = base * MAINTENANCE_SHARE
    if dna is not None:
        maint = min(maint, abs(dna))                  # never more than depreciation
    parts = [("Interest at default (revolver " + f"{draw:.0%} drawn, floating debt at SOFR {sofr:.2%} + margin)",
              interest), ("Required term loan repayments (1% a year)", amort),
             (f"Maintenance capital spending ({MAINTENANCE_SHARE:.0%} of the latest year's capex, the rest assumed "
              "to be growth spending that stops)", maint)]
    ebitda = interest + amort + maint
    now = _ltm(model, "adj_ebitda") or _ltm(model, "ebitda")
    capped = bool(now and 0 < now < ebitda)                # Sabre doesn't cover its fixed charges even today
    if capped:
        ebitda = now
    mult = MULTIPLES.get(industry or "", DEFAULT_MULTIPLE)
    homes, homes_note = 0.0, ""                       # a homebuilder is worth its homes and land, not a multiple of EBITDA
    stock, revenue = _ltm(model, "inventories"), _ltm(model, "revenue")
    if (industry or "").startswith("Homebuilding") and stock and revenue and stock > 0.4 * revenue:
        homes = max(0.0, HOMES_SHARE * stock - ebitda * mult)
        homes_note = (f"Homes and land at {HOMES_SHARE:.0%} of their {_money(stock)} book value, counted above what the "
                      "EBITDA is worth: the app's assumption.") if homes else ""
    a = {"default_year": today.year + YEARS_TO_DEFAULT, "default_scenario": "Estimated by the app (S&P method)",
         "ebitda_at_emergence": ebitda, "ebitda_multiple": mult, "discrete_asset_value": homes,
         "discrete_asset_note": homes_note, "admin_cost_pct": ADMIN, "priority_claims": leases,
         "revolver_draw_at_default": draw}
    how = {
        "ebitda_at_emergence": f"{_money(ebitda)}: the latest twelve months' EBITDA. Fixed charges at default "
                               f"({_money(interest + amort + maint)}) are already above it, and a company in default "
                               "wouldn't be earning more than today." if capped else
                               f"{_money(ebitda)}: the EBITDA that only just covers fixed charges at default "
                               "(interest + required repayments + maintenance capex), as S&P does.",
        "ebitda_multiple": (f"{mult:.1f}x: a typical distressed multiple for {industry}" if industry in MULTIPLES
                            else f"{mult:.1f}x: a middle-of-the-range multiple (industry not known)")
                           + ". A starting point: S&P's own sector table is not public.",
        "discrete_asset_value": f"{_money(homes)}: {homes_note}" if homes else "$0mm: assets S&P values on their own (e.g. property) need judgment; add any here.",
        "admin_cost_pct": "5%: S&P's standard bankruptcy costs.",
        "priority_claims": f"{_money(leases)}: finance leases in the debt table, paid ahead of lenders.",
        "revolver_draw_at_default": f"{draw:.0%}: S&P's standard for "
                                    + ("an asset-based revolver." if abl else "a cash-flow revolver."),
    }
    return Estimate(a, how, parts)


def has_sp_assumptions(recovery: dict) -> bool:
    """True when S&P's own recovery assumptions were entered (an S&P report), which then win over the estimate."""
    a = recovery.get("assumptions") or {}
    date = (recovery.get("source") or {}).get("date", "not entered")
    return bool(a.get("ebitda_at_emergence")) and date not in ("", "not entered")


REFRESHED = ("ebitda_at_emergence", "priority_claims")


def refresh_old_report(sp: dict, cap, model=None) -> Optional[Estimate]:
    """When S&P's report is more than a year older than the 10-Q debt table, redo the two figures that follow the
    debt: EBITDA at default (S&P sets it where EBITDA only just covers the fixed charges, so it moves with the debt)
    and priority claims (finance leases on today's debt table). S&P's multiple, discrete asset value, admin costs and
    revolver draw stay as S&P set them: they describe the business and the market, not the debt. Changes sp in
    place and returns the estimate behind the new figures, or None when the report is recent (or not S&P's)."""
    from .recovery import stale_note
    if not has_sp_assumptions(sp) or not stale_note(sp, getattr(cap, "as_of", None)):
        return None
    est = estimate(cap, model)
    old = {k: sp["assumptions"].get(k) for k in REFRESHED}
    for k in REFRESHED:
        sp["assumptions"][k] = est.assumptions[k]
    sp["source"]["refreshed"] = cap.as_of.isoformat()
    est.how = {k: est.how[k] + f" S&P's {sp['source'].get('date', '')[:4]} figure was {_money(old[k] or 0)}."
               for k in REFRESHED}
    return est
