"""Recovery estimate following S&P's method (labelled as an ESTIMATE).

Steps (BUILD_PLAN section 9):
 1. EBITDA at default, plus a rebound in cyclical industries, x multiple (default 5.0x; editable)
 2. + discrete asset value
 3. - admin costs (5%)
 4. - priority claims
 5. - secured claims (revolver assumed 85% drawn at default), each with six months of unpaid interest
 6. what is left is shared pro rata by unsecured claims
 7. recovery % mapped to S&P's recovery grade
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Optional

from . import recovery_multiples as rm
from .explain import Explanation, Source, money, pct
from .terms import CapitalStructure

# S&P recovery scale: (grade, lowest recovery % for the grade, notches vs. issuer rating), as in Table 1 (para. 22) of
# S&P's "Recovery Rating Criteria For Corporate Issuers" (March 31, 2026; the December 7, 2016 speculative-grade
# criteria it replaced had the same table) for Group A countries such as the US. Grade 1+ needs full (100%) recovery.
CRITERIA = "S&P Global Ratings, Recovery Rating Criteria For Corporate Issuers (March 31, 2026)"
SP_SCALE = [
    ("1+", 100.0, +3),
    ("1", 90.0, +2),
    ("2", 70.0, +1),
    ("3", 50.0, 0),
    ("4", 30.0, 0),
    ("5", 10.0, -1),
    ("6", 0.0, -2),
]

STALE_AFTER_DAYS = 365      # S&P reviews a rated issuer about once a year: an older report has likely moved


def report_date(sp: dict) -> Optional[dt.date]:
    """The date of the S&P report the assumptions came from, or None when it is not a real date (an estimate)."""
    try:
        return dt.date.fromisoformat(str((sp.get("source") or {}).get("date", ""))[:10])
    except ValueError:
        return None


def stale_note(sp: dict, as_of: Optional[dt.date]) -> Optional[str]:
    """A warning when S&P's report is more than a year older than the debt table it is run against, else None.
    S&P set its EBITDA at default, multiple and asset values for the business and debt of that day, so mixing an
    old report with today's debt can give a recovery S&P itself no longer holds."""
    when = report_date(sp)
    if when is None or as_of is None or (as_of - when).days <= STALE_AFTER_DAYS:
        return None
    years = (as_of - when).days / 365.25
    day = lambda d: f"{d:%b} {d.day}, {d.year}"
    a = sp.get("assumptions") or {}
    if (sp.get("source") or {}).get("refreshed"):
        return (f"S&P's recovery report is from {day(when)}, {years:.1f} years before the debt table "
                f"({day(as_of)}), so the app redid EBITDA at default ({money(a.get('ebitda_at_emergence', 0))}) and "
                f"priority claims ({money(a.get('priority_claims', 0))}) for today's debt the way S&P's criteria "
                f"do, keeping S&P's {a.get('ebitda_multiple', 0):.1f}x multiple and "
                f"{money(a.get('discrete_asset_value', 0))} asset value. Enter S&P's latest report when you have it.")
    return (f"S&P's recovery report is from {day(when)}, {years:.1f} years before the debt table "
            f"({day(as_of)}). Its EBITDA at default, multiple and asset values were set for the business "
            "then, so this recovery may be out of date: enter S&P's latest report.")


RATING_LADDER = ["CCC-", "CCC", "CCC+", "B-", "B", "B+", "BB-", "BB", "BB+",
                 "BBB-", "BBB", "BBB+", "A-", "A", "A+", "AA-", "AA", "AA+", "AAA"]


def sp_grade(recovery_pct: float) -> tuple:
    """Recovery % (0-100) -> (grade, notches). Band edges belong to the higher grade
    (e.g. exactly 90% is '1', exactly 70% is '2')."""
    for grade, floor, notch in SP_SCALE:
        if recovery_pct >= floor:
            return grade, notch
    return "6", -2


def grade_range(grade: str) -> str:
    """S&P's recovery % band for a grade, e.g. '2' -> '70-90%'."""
    for k, (g, floor, _) in enumerate(SP_SCALE):
        if g == grade:
            return "100%" if k == 0 else f"{floor:.0f}-{SP_SCALE[k - 1][1]:.0f}%"
    return ""


def grade_mid(grade: str) -> Optional[float]:
    """The middle of a recovery grade's % band ('2' -> 80.0; '1+' -> 100.0), for when only the grade is known."""
    for k, (g, floor, _) in enumerate(SP_SCALE):
        if g == grade:
            return floor if k == 0 else (floor + SP_SCALE[k - 1][1]) / 2
    return None


def _grade_rank(grade: str) -> int:
    return [g for g, _, _ in SP_SCALE].index(grade)


# S&P caps the recovery rating on unsecured debt by the issuer's rating category (para. 90, Table 5), because a
# company usually adds secured debt on the way to default: '3' for an issuer in the 'BB' category, '2' for 'B' or
# lower. Regulated utilities and asset-intensive companies with diversified assets (REITs and the like) get '2' and
# no cap. Investment-grade issuers rarely get recovery ratings, so no cap is applied to them.
UNSECURED_CAP = {"BB": "3", "B": "2", "CCC": "2"}
UNSECURED_CAP_ASSET_HEAVY = {"BB": "2"}


def unsecured_cap(issuer_rating: str, asset_heavy: bool = False) -> Optional[str]:
    """The best recovery rating S&P allows on unsecured debt for this issuer rating, or None (no cap)."""
    r = (issuer_rating or "").strip().upper()
    if r not in RATING_LADDER:
        return None
    cat = "CCC" if r.startswith("CCC") else r.rstrip("+-")
    return (UNSECURED_CAP_ASSET_HEAVY if asset_heavy else UNSECURED_CAP).get(cat)


def capped_grade(grade: str, issuer_rating: str, asset_heavy: bool = False) -> tuple:
    """(grade after S&P's unsecured cap, notches, the cap when it bit or None)."""
    cap = unsecured_cap(issuer_rating, asset_heavy)
    if cap and _grade_rank(grade) < _grade_rank(cap):
        return cap, dict((g, n) for g, _, n in SP_SCALE)[cap], cap
    return grade, dict((g, n) for g, _, n in SP_SCALE)[grade], None


def rounded_for_sp(recovery_pct: float) -> int:
    """The recovery % as S&P publishes it: rounded down to the nearest 5% (para. 21: 49% shows as 45%)."""
    return int(recovery_pct // 5 * 5)


def notch_rating(issuer_rating: str, notches: int) -> Optional[str]:
    if issuer_rating not in RATING_LADDER:
        return None
    i = max(0, min(len(RATING_LADDER) - 1, RATING_LADDER.index(issuer_rating) + notches))
    return RATING_LADDER[i]


@dataclass
class RecoveryResult:
    case: str
    net_ev: float
    secured_claims: float
    unsecured_claims: float
    left_for_unsecured: float
    recovery_pct: float
    grade: str
    notches: int
    issue_rating: Optional[str]
    explanation: Explanation
    stale: Optional[str] = None     # set when S&P's report is much older than the debt table
    bond_secured: bool = False      # our bond shares in the secured claims (Caesars' 7% senior secured notes)
    multiple: Optional[float] = None
    at_lower: Optional[float] = None    # recovery % with the multiple 0.5x lower and higher
    at_higher: Optional[float] = None


def published_for(pub: Optional[dict], secured: bool) -> tuple:
    """S&P's own (grade, %) for our bond: the first-lien pair when it is secured and S&P's report gave one."""
    pub = pub or {}
    if secured and pub.get("first_lien_recovery_grade") not in (None, "", "n.a."):
        return pub["first_lien_recovery_grade"], pub.get("first_lien_recovery_pct")
    return pub.get("unsecured_recovery_grade"), pub.get("unsecured_recovery_pct")


_JUNIOR = re.compile(r"second|third|junior|subordinated|1\.5|\b2nd\b|\b2L\b", re.I)


def _is_lease(i) -> bool:
    return "lease" in i.name.lower()


def run_recovery(cap: CapitalStructure, sp: dict, case: str = "today", extra_secured: float = 0.0,
                 ebitda_at_default: Optional[float] = None, multiple: Optional[float] = None,
                 our_bond: Optional[dict] = None, _range: bool = True) -> RecoveryResult:
    """our_bond: the bond we hold ({"name", "secured"}); None or not secured: it ranks with the unsecured claims."""
    ours_secured = bool((our_bond or {}).get("secured"))
    junior = ours_secured and bool(_JUNIOR.search(str((our_bond or {}).get("name") or "")))
    a = sp["assumptions"]
    ebitda = a["ebitda_at_emergence"] if ebitda_at_default is None else ebitda_at_default
    mult = a["ebitda_multiple"] if multiple is None else multiple

    rebound = a.get("rebound") or 0.0                # S&P adds 0-15% for a cyclical industry (p.7)
    valued = ebitda * (1 + rebound)
    gross = valued * mult
    with_assets = gross + a.get("discrete_asset_value", 0)
    admin = with_assets * a["admin_cost_pct"]
    net_ev = with_assets - admin
    after_priority = max(0.0, net_ev - a["priority_claims"])

    draw = a.get("revolver_draw_at_default", 0.85)
    months, average = a.get("unpaid_months") or 0, a.get("average_rate") or 0.0
    rates, unpaid = a.get("claim_rates") or {}, 0.0

    def with_interest(i, amount: float) -> float:
        """The claim with its unpaid interest: S&P adds six months (p.9)."""
        nonlocal unpaid
        extra = amount * rates.get(i.id, average) * months / 12
        unpaid += extra
        return amount + extra

    secured_parts, second = [], 0.0
    for i in cap.instruments:
        if not i.secured or (_is_lease(i) and a["priority_claims"]):      # (leases: paid once, in the priority claims)
            continue
        line = i.is_revolver and i.commitment          # (a credit line whose size is not given: what is drawn on it)
        amount = max(i.commitment * draw, i.principal or 0.0) if line else (i.principal or 0.0)
        secured_parts.append((i.name + (f" ({pct(draw, 0)} of {money(i.commitment)} commitment)"
                                        if line and amount == i.commitment * draw else ""), with_interest(i, amount)))
        amount = secured_parts[-1][1]
        second += amount if _JUNIOR.search(i.name) else 0.0
    if extra_secured:
        extra_secured *= 1 + average * months / 12
        secured_parts.append(("Extra secured debt the liens test allows (max-secured case)", extra_secured))
    secured = sum(v for _, v in secured_parts)
    left = max(0.0, after_priority - secured)

    unsecured_parts, unknown = [], []
    for i in cap.instruments:
        if i.secured or (_is_lease(i) and (i.secured is None or a["priority_claims"])):
            continue                      # secured: paid above; leases: inside the priority claims
        if i.secured is None:
            unknown.append(i.name)
        if i.is_revolver and i.commitment:
            unsecured_parts.append((f"{i.name} ({pct(draw, 0)} of {money(i.commitment)} commitment)",
                                    with_interest(i, max(i.commitment * draw, i.principal or 0.0))))
        else:
            unsecured_parts.append((i.name + (" (security not stated: treated as unsecured)"
                                              if i.secured is None else ""), with_interest(i, i.principal or 0.0)))
    unsecured = sum(v for _, v in unsecured_parts)
    recovery = min(100.0, 100.0 * left / unsecured) if unsecured else 0.0
    ours_left, ours_claims, ours_what = left, unsecured, "unsecured"
    if ours_secured and secured:
        first = secured - second if junior and second else 0.0           # a second lien waits for the first...
        ours_left, ours_claims = max(0.0, after_priority - first), secured - first
        ours_what = "second-lien" if first else "secured"
        if second and not junior:                                         # ...so a first lien doesn't share with it
            ours_claims, ours_what = secured - second, "first-lien"
        recovery = min(100.0, 100.0 * ours_left / ours_claims) if ours_claims else 0.0
    raw_grade, _ = sp_grade(recovery)
    low = high = None
    if _range:                                       # the same sum with the multiple a step lower and higher
        low, high = (run_recovery(cap, sp, case, extra_secured, ebitda, max(0.0, mult + d), our_bond,
                                  _range=False).recovery_pct for d in (-rm.STEP, rm.STEP))
    pub = sp.get("published") or {}
    grade, notches, capped_at = capped_grade(raw_grade, "" if ours_secured else pub.get("issuer_rating", ""),
                                             bool(a.get("asset_heavy")))         # (the cap is only for unsecured debt)
    issue_rating = notch_rating(pub.get("issuer_rating", ""), notches)

    steps = [
        f"EBITDA at default {money(ebitda)}" + (f" + {pct(rebound, 0)} rebound = {money(valued)} (S&P, p.7)"
                                                if rebound else "") + f" x {mult:.1f}x = {money(gross)}.",
        f"+ discrete asset value {money(a.get('discrete_asset_value', 0))} = {money(with_assets)}. "
        f"{a.get('discrete_asset_note', '')}",
        f"- admin costs {pct(a['admin_cost_pct'], 0)} ({money(admin)}) = net enterprise value {money(net_ev)}.",
        f"- priority claims {money(a['priority_claims'])} = {money(after_priority)}."
        + (f" {a['priority_why'][:1].upper()}{a['priority_why'][1:]}" if a.get("priority_why") else ""),
        "- secured claims: " + ("; ".join(f"{n} {money(v)}" for n, v in secured_parts) or "none") +
        f" = {money(secured)} -> {money(left)} left for unsecured.",
        "Unsecured claims sharing pro rata: " + "; ".join(f"{n} {money(v)}" for n, v in unsecured_parts) +
        f" = {money(unsecured)}.",
        (f"Our bond is secured, so it shares in the {ours_what} claims. " if ours_secured else "") +
        f"Recovery = {money(ours_left)} / {money(ours_claims)} = {recovery:.1f}% (S&P would publish {rounded_for_sp(recovery)}%, "
        f"rounded down to the nearest 5%) -> S&P grade '{raw_grade}'"
        + (f", capped at '{capped_at}' because S&P caps unsecured debt at '{capped_at}' for an issuer rated "
           f"{pub.get('issuer_rating')} ({CRITERIA}, para. 90, Table 5)" if capped_at else "")
        + f" ({notches:+d} notches vs. issuer {pub.get('issuer_rating', '?')} = {issue_rating or 'n.a.'}).",
    ]
    if _range:
        steps.append(f"With the multiple at {mult - rm.STEP:.1f}x the recovery is {low:.1f}%, at {mult + rm.STEP:.1f}x it is "
                     f"{high:.1f}%. S&P typically moves a company's multiple by 0.5x or 1.0x (para. 85).")
    if unpaid:
        steps.insert(6, f"The claims include {months} months of unpaid interest ({money(unpaid)}), as S&P adds (p.9)."
                     + (f" No rate was given for {', '.join(a['rates_filled'])}, so the other debt's average ({average:.1%}) "
                        "was used." if a.get("rates_filled") and average else ""))
    if a.get("ebitda_parts") and ebitda == a["ebitda_at_emergence"]:
        steps.insert(0, "EBITDA at default: " + ("the latest twelve months' EBITDA, as the fixed charges are already above it. "
                                                  if a.get("ebitda_capped") else "") + "Fixed charges: " +
                     "; ".join(f"{n} {money(v)}" for n, v in a["ebitda_parts"]) + " (S&P, p.5-6, p.15).")
        at = 2
    else:
        at = 1
    if a.get("multiple_why") and mult == a["ebitda_multiple"]:
        steps.insert(at, f"Multiple: {a['multiple_why']}")
    if pub.get("net_enterprise_value"):
        steps.append(
            f"S&P's published view ({sp['source']['date']}): {'our bond' if ours_secured else 'unsecured'} "
            f"'{published_for(pub, ours_secured)[0] or 'n.a.'}' "
            f"({published_for(pub, ours_secured)[1] if published_for(pub, ours_secured)[1] is not None else 'n.a.'}%), net EV {money(pub['net_enterprise_value'])}, first-lien claims "
            f"{money(pub.get('first_lien_claims'))}. Secured debt is now about {money(cap.secured_debt)} (10-Q); "
            f"this estimate points to about '{grade}'.")
    stale = stale_note(sp, getattr(cap, "as_of", None))
    if stale:
        steps.append("CHECK: " + stale)
    exp = Explanation(
        title=f"Recovery estimate ({case})",
        inputs={"EBITDA at default": money(ebitda), "Multiple": f"{mult:.1f}x",
                "Default year (S&P)": a.get("default_year"), "Scenario": a.get("default_scenario")},
        steps=steps,
        assumptions=[("No S&P report was entered: the app worked out each assumption the way S&P's criteria do; "
                      "all are editable." if str(sp["source"].get("document", "")).startswith("Estimated") else
                      "S&P's own assumptions are used as defaults; EBITDA and multiple are editable."),
                     "Finance leases are treated as part of S&P's priority claims, not as unsecured claims.",
                     (f"{months} months of unpaid interest is added to every debt claim (S&P, p.9)" if months else
                      "No pre-petition interest is added to claims") + "; secured deficiency claims are ignored.",
                     f"S&P splits value {pct(a.get('obligor_share', 1), 0)} obligor / "
                     f"{pct(a.get('non_obligor_share', 0), 0)} non-obligor; this simple version does not.",
                     "Unsecured claims without a guarantee are pooled with the other unsecured claims.",
                     f"Grades, notches and the unsecured cap ('3' for 'BB' issuers, '2' for 'B' and lower; "
                     f"'2' and none for utilities and REIT-like companies) follow {CRITERIA}, Table 1 and para. 90.",
                     f"Revolvers are assumed {pct(draw, 0)} drawn at default, secured or not."]
        + ([f"The documents do not say whether these are secured, so they are treated as unsecured "
            f"(the usual case for senior notes): {', '.join(unknown)}."] if unknown else []),
        sources=[Source(sp["source"]["document"], None, sp["source"]["criteria"], sp["source"]["url"])],
        is_estimate=True,
    )
    if stale:
        exp.assumptions.insert(0, stale)
    return RecoveryResult(case, net_ev, secured, unsecured, left, recovery, grade, notches, issue_rating, exp, stale,
                          ours_secured, mult, low, high)


# ------------------------------------------------- expected loss and yield

@dataclass
class ExpectedLoss:
    default_prob: float        # 1-year probability of default (e.g. Bloomberg DRSK), 0.02 = 2%
    recovery_pct: float        # our recovery estimate, 0-100
    loss_given_default: float  # 1 - recovery
    expected_loss_rate: float  # default_prob x loss given default (per year)
    position: float            # $ face amount we hold
    expected_loss_dollars: float
    bond_yield: float
    expected_yield: float      # bond yield - expected loss rate
    expected_income_dollars: float
    explanation: Explanation
    yield_label: str = "coupon"     # what bond_yield is: "yield to worst" (Bloomberg) or "coupon"


def expected_loss(default_prob: float, recovery_pct: float, bond_yield: float,
                  position: float = 100000.0, yield_label: str = "coupon") -> ExpectedLoss:
    """Expected loss = chance of default x share we lose if it happens.
    Expected yield = what the bond pays - expected loss."""
    lgd = 1 - recovery_pct / 100.0
    el = default_prob * lgd
    exp_yield = bond_yield - el
    steps = [
        f"Chance of default in a year (Bloomberg DRSK): {default_prob * 100:.2f}%.",
        f"If it defaults, we lose {lgd * 100:.1f}% of the bond (100% - {recovery_pct:.1f}% recovery).",
        f"Expected loss = {default_prob * 100:.2f}% x {lgd * 100:.1f}% = {el * 100:.3f}% a year "
        f"= ${position * el:,.0f} a year on a ${position:,.0f} position.",
        f"Expected yield = {bond_yield * 100:.3f}% ({yield_label}) - {el * 100:.3f}% = {exp_yield * 100:.3f}% "
        f"= ${position * exp_yield:,.0f} a year.",
    ]
    exp = Explanation(
        title="Expected loss and expected yield",
        inputs={"Default probability (1 year)": f"{default_prob * 100:.2f}%", "Recovery": f"{recovery_pct:.1f}%",
                "Position": f"${position:,.0f}"},
        steps=steps,
        assumptions=[("Uses the bond's yield to worst from Bloomberg." if yield_label == "yield to worst" else
                      f"Uses the bond's {yield_label} as its yield; enter the yield to worst for a market view."),
                     "One-year view; the recovery is the 'today' estimate."],
        is_estimate=True,
    )
    return ExpectedLoss(default_prob, recovery_pct, lgd, el, position, position * el, bond_yield, exp_yield,
                        position * exp_yield, exp, yield_label)


@dataclass
class LossToMaturity:
    years: float               # years from today to the bond's maturity
    annual_prob: float         # yearly default chance used to roll forward
    source: str                # where the yearly chance came from
    cumulative_prob: float     # chance of default at some point before maturity
    loss_given_default: float
    expected_loss_rate: float  # cumulative_prob x loss given default, over the whole life
    expected_loss_dollars: float
    steps: list
    yearly_loss_rate: float = 0.0   # yearly chance x loss if default: the loss to take off the yield each year


def loss_to_maturity(years: float, recovery_pct: float, position: float = 100000.0,
                     one_year_prob: Optional[float] = None, other_prob: Optional[float] = None,
                     other_years: Optional[float] = None) -> Optional[LossToMaturity]:
    """Expected loss over the bond's remaining life. A company can only default once, so the yearly chances are
    compounded, not added: chance by maturity = 1 - (1 - yearly chance) ^ years.
    The yearly chance comes from Bloomberg's default probability for another time frame when one is given
    (e.g. DRSK 5-year: yearly = 1 - (1 - 5-year chance) ^ (1/5)), otherwise from the 1-year DRSK."""
    if years is None or years <= 0:
        return None
    steps = []
    if other_prob is not None and other_years:
        annual = 1 - (1 - other_prob) ** (1 / other_years)
        source = f"Bloomberg {other_years:g}-year default probability"
        steps.append(f"Yearly chance from the {other_years:g}-year figure: 1 − (1 − {other_prob * 100:.2f}%)^(1/"
                     f"{other_years:g}) = {annual * 100:.2f}% a year.")
    elif one_year_prob is not None:
        annual, source = one_year_prob, "Bloomberg DRSK 1-year default probability"
        steps.append(f"Yearly chance: {annual * 100:.2f}% (Bloomberg DRSK, 1 year).")
    else:
        return None
    cum = 1 - (1 - annual) ** years
    lgd = 1 - recovery_pct / 100.0
    el = cum * lgd
    steps += [f"Chance of default by maturity: 1 − (1 − {annual * 100:.2f}%)^{years:.1f} years = {cum * 100:.2f}%. "
              "Compounded, not multiplied, because a company can only default once.",
              f"Expected loss by maturity = {cum * 100:.2f}% × {lgd * 100:.1f}% loss if it defaults = "
              f"{el * 100:.2f}% = ${position * el:,.0f} on ${position:,.0f}."]
    return LossToMaturity(years, annual, source, cum, lgd, el, position * el, steps, annual * lgd)
