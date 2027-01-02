"""Starting recovery assumptions for any company, following the approach S&P describes in its recovery criteria
("Recovery Rating Criteria For Corporate Issuers", March 31, 2026), worked out from the team's model and the 10-Q
debt table. Used when no S&P recovery report has been entered: S&P's own numbers, when typed in, always win.

- EBITDA at default: S&P lets EBITDA fall until it only just covers the fixed charges at default: interest (on the
  debt then, with the revolver mostly drawn), required term loan repayments and maintenance capital spending
  (half of capex, never more than depreciation, held between S&P's 2% and 6% of three-year average revenue, p.6 and p.15;
  "half" is the app's own assumption).
- Multiple: S&P's for the company's business (engine/recovery_multiples.py), or the app's own where S&P gives none.
- Admin costs 5%, revolver 85% drawn (60% for an asset-based revolver): S&P's standard figures.
- Priority claims: finance leases (paid ahead of the lenders in S&P's waterfall, p.20), from the debt table, or from the
  company's SEC filing when the table lists none.
- Unpaid interest: six months of it is added to every debt claim (p.9). A missing rate takes the other debt's average.
- Rebound: 0% until S&P's score for the industry is known (p.7); picked by hand.
- Assets valued on their own: 0 (a judgment, e.g. property S&P values apart from the business).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Optional

from . import recovery_multiples as rm

ADMIN = 0.05
REVOLVER_DRAW = 0.85
ABL_DRAW = 0.60
TERM_LOAN_AMORTIZATION = 0.01            # a year, the usual for institutional term loans
MAINTENANCE_SHARE = 0.5                  # of capex: the rest is assumed to be growth spending a distressed company stops
DEFAULT_SOFR = 0.04                      # when the model has no SOFR row
YEARS_TO_DEFAULT = 3
CAPEX_LOW, CAPEX_HIGH, CAPEX_STEP = 0.02, 0.06, 0.005     # of three-year average revenue: S&P, p.6 and p.15
UNPAID_MONTHS = 6                        # of interest owed when a company files: S&P, p.9
REBOUNDS = (0.0, 0.05, 0.10, 0.15)       # S&P's four levels, by how cyclical the industry is: p.7
LEASES_LARGE = 0.10                      # of debt: above this S&P may add claims from canceled leases, p.14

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


def _is_lease(i) -> bool:
    return "lease" in i.name.lower()


def _sofr(model) -> float:
    sofr = None
    if model is not None and model.lines.get("sofr") and model.projected:
        sofr = model.value("sofr", model.projected[0].key)
    return sofr if sofr is not None else DEFAULT_SOFR


def _draw(cap) -> tuple:
    """(share of the revolver drawn at default, whether it is an asset-based one)."""
    abl = any(i.is_revolver and any(w in i.name.lower() for w in ("abl", "asset-based", "asset based"))
              for i in cap.instruments)
    return (ABL_DRAW if abl else REVOLVER_DRAW), abl


def _owed(i, draw: float) -> float:
    return max((i.commitment or 0.0) * draw, i.principal or 0.0) if i.is_revolver else (i.principal or 0.0)


def _rate(i, sofr: float) -> Optional[float]:
    """What the debt pays, or None when the table doesn't say."""
    if i.sofr_margin is not None and (i.rate_type == "floating" or i.rate is None):
        return sofr + i.sofr_margin
    return i.rate


def unpaid_interest(cap, model=None, draw: Optional[float] = None) -> dict:
    """What run_recovery needs to add six months of interest to every claim: each debt's rate, the average for those that
    give none, and how much of the debt that is."""
    sofr, draw = _sofr(model), _draw(cap)[0] if draw is None else draw
    debt = [(i, _owed(i, draw), _rate(i, sofr)) for i in cap.instruments if not _is_lease(i)]
    known = sum(o for _, o, r in debt if r is not None)
    unknown = [i for i, _, r in debt if r is None and i.principal]         # (an undrawn revolver is not owed today)
    total = sum(i.principal or 0.0 for i, _, _ in debt)
    average = sum(o * r for _, o, r in debt if r is not None) / known if known else 0.0
    return {"unpaid_months": UNPAID_MONTHS, "average_rate": average,
            "claim_rates": {i.id: average if r is None else r for i, _, r in debt},
            "rates_filled": [i.name for i, o, r in debt if r is None and o],
            "rates_missing": [i.name for i in unknown],
            "rates_missing_share": sum(i.principal for i in unknown) / total if total else 0.0}


def _average_revenue(model) -> Optional[float]:
    """The last three full years' average revenue (fewer when the model has fewer)."""
    if model is None or not model.lines.get("revenue"):
        return None
    years = [model.value("revenue", p.key) for p in model.periods if p.kind == "A" and p.key != "LTM"]
    years = [v for v in years if v][-3:]
    return sum(years) / len(years) if years else _ltm(model, "revenue")


def _leases(cap, found: Optional[dict]) -> tuple:
    """(finance leases paid first, where the figure is from). found: the filing's own totals ({"finance", "operating",
    "form", "inside_debt"}), used only when the debt table lists no leases, so none is counted twice."""
    rows = [i for i in cap.instruments if _is_lease(i)]
    if rows:
        return sum(i.principal or 0.0 for i in rows), "finance leases in the debt table, paid ahead of lenders (S&P, p.20)."
    if not found:
        return 0.0, "no finance leases in the debt table, and the company's SEC filing could not be checked."
    amount = found.get("finance") or 0.0
    if not amount:
        return 0.0, f"no finance leases found in the company's {found.get('form') or 'SEC filing'}."
    if found.get("inside_debt") and any(re.search(r"\bother\b", i.name, re.I) and (i.principal or 0.0) >= amount
                                        for i in cap.instruments):
        return 0.0, f"the filing's {_money(amount)} of finance leases are already inside its other debt."
    return amount, (f"finance leases from the company's {found.get('form') or 'SEC filing'} (the debt table lists none), paid "
                    "ahead of lenders (S&P, p.20).")


def lease_note(cap, found: Optional[dict]) -> str:
    """A warning when all leases are over 10% of the debt: S&P may then add claims from canceled ones."""
    debt = sum(i.principal or 0.0 for i in cap.instruments if not _is_lease(i))
    total = (_leases(cap, found)[0] or (found or {}).get("finance") or 0.0) + ((found or {}).get("operating") or 0.0)
    if not debt or total <= LEASES_LARGE * debt:
        return ""
    return (f"Leases are large ({_money(total)}, {total / debt:.0%} of debt). Claims from leases canceled in bankruptcy are "
            "not counted, so recovery could be lower.")


def rate_note(claims: dict) -> str:
    """What to say about debt whose interest rate is not known."""
    names, share = claims.get("rates_missing") or [], claims.get("rates_missing_share") or 0.0
    if not names:
        return ""
    if share > 0.5:
        return (f"Don't rely on this recovery: {share:.0%} of the debt gives no interest rate. "
                + ("The rest's average was used." if claims.get("average_rate") else "Its interest was left out."))
    return (f"No interest rate found for {', '.join(names[:3])}{' and others' if len(names) > 3 else ''}: the average of "
            f"the other debt ({claims['average_rate']:.1%}) was used.")


def estimate(cap, model=None, industry: Optional[str] = None, today: Optional[dt.date] = None, sic=None,
             company: str = "", business: Optional[str] = None, leases_found: Optional[dict] = None) -> Estimate:
    """business: picked by hand (engine/recovery_multiples.py). leases_found: the filing's lease totals, $000."""
    today = today or dt.date.today()
    sofr = _sofr(model)
    draw, abl = _draw(cap)
    claims = unpaid_interest(cap, model, draw)
    leases, lease_why = _leases(cap, leases_found)
    interest, amort = 0.0, 0.0
    for i in cap.instruments:
        if _is_lease(i):
            continue
        interest += _owed(i, draw) * claims["claim_rates"][i.id]
        if "term loan" in i.name.lower():
            amort += i.principal * TERM_LOAN_AMORTIZATION
    capex, dna = _ltm(model, "capex"), _ltm(model, "dna")
    base = abs(capex) if capex is not None else abs(dna or 0.0)
    maint = base * MAINTENANCE_SHARE
    if dna is not None:
        maint = min(maint, abs(dna))                  # never more than depreciation
    sales = _average_revenue(model)
    if sales and sales > 0:
        share = min(CAPEX_HIGH, max(CAPEX_LOW, round(maint / sales / CAPEX_STEP) * CAPEX_STEP))
        maint = share * sales
        capex_text = (f"{share:.1%} of three-year average revenue: {MAINTENANCE_SHARE:.0%} of capex, kept between S&P's "
                      f"{CAPEX_LOW:.0%} and {CAPEX_HIGH:.0%}")
    else:
        capex_text = f"{MAINTENANCE_SHARE:.0%} of the latest year's capex: no revenue to apply S&P's 2% to 6% limits to"
    parts = [("Interest at default (revolver " + f"{draw:.0%} drawn, floating debt at SOFR {sofr:.2%} + margin)",
              interest), ("Required term loan repayments (1% a year)", amort),
             (f"Maintenance capital spending ({capex_text})", maint)]
    ebitda = interest + amort + maint
    now = _ltm(model, "adj_ebitda") or _ltm(model, "ebitda")
    capped = bool(now and 0 < now < ebitda)                # Sabre doesn't cover its fixed charges even today
    if capped:
        ebitda = now
    found = rm.find(sic, company, industry, business)
    mult = found.value
    homes, homes_note = 0.0, ""                       # a homebuilder is worth its homes and land, not a multiple of EBITDA
    stock, revenue = _ltm(model, "inventories"), _ltm(model, "revenue")
    builder = found.business == "Homebuilders" if business else (industry or "").startswith("Homebuilding")
    if builder and stock and revenue and stock > 0.4 * revenue:
        homes = max(0.0, HOMES_SHARE * stock - ebitda * mult)
        homes_note = (f"Homes and land at {HOMES_SHARE:.0%} of their {_money(stock)} book value, counted above what the "
                      "EBITDA is worth: the app's assumption.") if homes else ""
    a = {"default_year": today.year + YEARS_TO_DEFAULT, "default_scenario": "Estimated by the app (S&P method)",
         "ebitda_at_emergence": ebitda, "ebitda_multiple": mult, "multiple_why": found.why,
         "multiple_from_sp": found.from_sp, "discrete_asset_value": homes,
         "discrete_asset_note": homes_note, "admin_cost_pct": ADMIN, "priority_claims": leases,
         "revolver_draw_at_default": draw, "rebound": 0.0, "business": found.business, "priority_why": lease_why,
         "ebitda_parts": [[n, v] for n, v in parts], "ebitda_capped": capped, **claims}
    how = {
        "ebitda_at_emergence": f"{_money(ebitda)}: the latest twelve months' EBITDA. Fixed charges at default "
                               f"({_money(interest + amort + maint)}) are already above it, and a company in default "
                               "wouldn't be earning more than today." if capped else
                               f"{_money(ebitda)}: the EBITDA that only just covers fixed charges at default "
                               "(interest + required repayments + maintenance capex), as S&P does.",
        "ebitda_multiple": found.why,
        "discrete_asset_value": f"{_money(homes)}: {homes_note}" if homes else "$0mm: assets S&P values on their own (e.g. property) need judgment; add any here.",
        "admin_cost_pct": "5%: S&P's standard bankruptcy costs.",
        "priority_claims": f"{_money(leases)}: {lease_why}",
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
SHOWN = ("priority_why", "ebitda_parts", "ebitda_capped")           # how the two were worked out, for the explanation


def refresh_old_report(sp: dict, cap, model=None, leases_found: Optional[dict] = None) -> Optional[Estimate]:
    """When S&P's report is more than a year older than the 10-Q debt table, redo the two figures that follow the
    debt: EBITDA at default (S&P sets it where EBITDA only just covers the fixed charges, so it moves with the debt)
    and priority claims (finance leases on today's debt table). S&P's multiple, discrete asset value, admin costs and
    revolver draw stay as S&P set them: they describe the business and the market, not the debt. Changes sp in
    place and returns the estimate behind the new figures, or None when the report is recent (or not S&P's)."""
    from .recovery import stale_note
    if not has_sp_assumptions(sp) or not stale_note(sp, getattr(cap, "as_of", None)):
        return None
    est = estimate(cap, model, leases_found=leases_found)
    old = {k: sp["assumptions"].get(k) for k in REFRESHED}
    for k in REFRESHED:
        sp["assumptions"][k] = est.assumptions[k]
    sp["assumptions"].update({k: est.assumptions[k] for k in SHOWN})
    sp["source"]["refreshed"] = cap.as_of.isoformat()
    est.how = {k: est.how[k] + f" S&P's {sp['source'].get('date', '')[:4]} figure was {_money(old[k] or 0)}."
               for k in REFRESHED}
    return est
