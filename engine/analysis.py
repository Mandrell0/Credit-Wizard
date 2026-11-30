"""One entry point that runs every engine output for every scenario.

    result = analyze([base_path, downside_path], terms, cap, sp, Options())

Any number of scenario files can be passed (Base, Downside, and later more).
"""

from __future__ import annotations

import datetime as dt

from dataclasses import dataclass, field
from typing import Optional

from . import calculations as calc
from .ebitda import BASIS_LABELS, CREDIT, ISSUER, REPORTED, SUGGESTED, build_comparison, chosen_ebitda
from .explain import Explanation, money, pct, times
from .model_loader import TeamModel, extend_to_year, load_team_model
from .notes import payout_note, payout_table, tiered_notes
from .recovery import expected_loss, run_recovery
from .refinancing import FIXED_OVER_FLOATING_PREMIUM, new_debt_rates, refinancing_estimate
from .sensitivity import FLOATING, rate_shock
from .terms import CapitalStructure, CovenantTerms
from .zscore import Z_DOUBLE_PRIME, Z_ORIGINAL, z_scores


@dataclass
class Options:
    ebitda_choice: str = CREDIT          # which EBITDA the user picked for headroom / capacity
    shock_bp: float = 100.0              # rate sensitivity
    shock_mode: str = FLOATING
    sofr: Optional[float] = None         # None -> the model's SOFR for the first projected year
    market_adjustment: float = 0.0       # for fixed-rate new debt
    leverage_spread: float = 0.0
    refi_premium: float = FIXED_OVER_FLOATING_PREMIUM
    bloomberg_ytw: Optional[float] = None
    recovery_ebitda: Optional[float] = None
    recovery_multiple: Optional[float] = None
    assume_revolver_extended: bool = True
    default_prob: Optional[float] = None    # Bloomberg DRSK 1-year default probability
    bond_ytw: Optional[float] = None        # our bond's yield to worst (Bloomberg YAS); None -> the coupon
    position: float = 100000.0


@dataclass
class ScenarioResult:
    name: str
    kind: str
    model: TeamModel
    periods: list
    warnings: list
    ebitda: dict = field(default_factory=dict)
    fccr: dict = field(default_factory=dict)
    sensitivity: dict = field(default_factory=dict)
    covenant_tests: dict = field(default_factory=dict)
    permissions: dict = field(default_factory=dict)
    capacity: dict = field(default_factory=dict)
    liquidity: list = field(default_factory=list)
    recovery: list = field(default_factory=list)
    payout_note: Optional[Explanation] = None
    choice_notes: list = field(default_factory=list)
    pdata: dict = field(default_factory=dict)          # inputs per period (for on-screen rate shocks)
    bases: dict = field(default_factory=dict)          # EBITDA basis used per period
    expected_loss: object = None
    payout_rows: list = field(default_factory=list)
    zscores: dict = field(default_factory=dict)         # formula -> {period: ZScore}


@dataclass
class AnalysisResult:
    company: str
    scenarios: list
    refinancing: object
    new_debt_rates: dict
    tiered_notes: list
    springing: Optional[list]
    springing_note: str
    data_notes: list
    open_items: list
    capacity_rate: float = 0.0
    capacity_rate_text: str = ""


def open_items(terms: CovenantTerms, cap: CapitalStructure, sp: dict, opts: Options) -> list:
    """What is still missing or may be out of date, from the inputs themselves (nothing company-specific)."""
    out = []
    if opts.default_prob is None:
        out.append("Bloomberg DRSK default rate not entered, so the expected loss is not worked out.")
    if opts.bond_ytw is None:
        out.append(f"Yield to worst on the {terms.bond_short_name} not entered (Bloomberg YAS); the expected yield "
                   "uses the coupon instead.")
    pub = (sp or {}).get("published") or {}
    if pub.get("unsecured_recovery_grade") in (None, "", "n.a."):
        out.append("S&P's recovery rating on our bond not entered.")
    date = str(((sp or {}).get("source") or {}).get("date") or "")[:10]
    try:
        old = dt.date.fromisoformat(date) < cap.as_of - dt.timedelta(days=365)
    except ValueError:
        old = False
    if old:
        out.append(f"The S&P report ({date}) is more than a year older than the {cap.as_of:%m/%d/%Y} 10-Q; debt may "
                   "have changed since, so check for a newer report.")
    if not any(c.kind == "maintenance" and c.active for c in terms.covenants):
        out.append("No bank maintenance test was found. If the company has a revolver or term loan, read its credit "
                   "agreement too.")
    return out


def _analysis_periods(model: TeamModel) -> list:
    fccr_keys = set(model.output_rows.get("FCCR", {}).keys())
    return [p.key for p in model.periods if p.kind != "A" or p.key in fccr_keys]


def analyze_scenario(model: TeamModel, terms: CovenantTerms, cap: CapitalStructure, sp: dict,
                     opts: Options, capacity_rate: float, rate_text: str) -> ScenarioResult:
    extend_to_year(model, terms.bond_maturity.year)
    periods = _analysis_periods(model)
    res = ScenarioResult(model.scenario_name, model.scenario_kind, model, periods, list(model.warnings))

    res.ebitda = {p.key: build_comparison(model, p.key) for p in model.periods}
    pdata = calc.build_period_data(model, res.ebitda, cap)
    res.pdata = pdata

    for k in periods:
        pd = pdata[k]
        bases = [b for b in (CREDIT, REPORTED, ISSUER, SUGGESTED) if pd.ebitda.get(b) is not None]
        _, basis, note = chosen_ebitda(model, res.ebitda, k, opts.ebitda_choice)
        res.bases[k] = basis
        if note:
            res.choice_notes.append(note)
        res.fccr[k] = {
            "credit": calc.credit_fccr(pd, model.scenario_kind, basis=basis),
            "credit_team": calc.credit_fccr(pd, model.scenario_kind),     # always CREDIT (Output-tab check)
            "indenture": calc.indenture_fccr(pd, terms, basis),
            "indenture_reported": calc.indenture_fccr(pd, terms, REPORTED),
        }
        res.sensitivity[k] = rate_shock(pd, terms, cap, model.scenario_kind, opts.shock_bp, opts.shock_mode, basis)
        res.covenant_tests[k] = calc.covenant_tests(pd, terms, bases)
        res.permissions[k] = calc.permission_checks(pd, terms, basis)
        res.capacity[k] = calc.debt_capacity(pd, terms, cap, basis, capacity_rate, rate_text)

    res.liquidity = calc.liquidity_vs_maturities(model, cap, terms, opts.assume_revolver_extended)

    ltm = "LTM" if "LTM" in pdata else periods[0]
    extra_secured = (res.capacity[ltm].secured if ltm in res.capacity else 0.0) or 0.0
    res.recovery = [
        run_recovery(cap, sp, "today", 0.0, opts.recovery_ebitda, opts.recovery_multiple),
        run_recovery(cap, sp, "issuer maxes out secured debt capacity", extra_secured,
                     opts.recovery_ebitda, opts.recovery_multiple),
    ]

    if opts.default_prob is not None:
        coupon = terms.our_bond.get("coupon") or 0.0
        y, label = (opts.bond_ytw, "yield to worst") if opts.bond_ytw is not None else (coupon, "coupon")
        res.expected_loss = expected_loss(opts.default_prob, res.recovery[0].recovery_pct, y, opts.position,
                                          yield_label=label)

    rp_status, tnl = {}, {}
    for k in periods:
        for m in res.permissions[k]:
            if m.label.lower().startswith("unlimited restricted payments"):
                rp_status[k], tnl[k] = m.color, m.value
    res.payout_note = payout_note(model, cap, rp_status, tnl)
    res.payout_rows = payout_table(model, rp_status, tnl, cap)
    res.zscores = {f: z_scores(model, periods, f) for f in (Z_DOUBLE_PRIME, Z_ORIGINAL)}
    return res


def analyze(models_or_paths: list, terms: CovenantTerms, cap: CapitalStructure, sp: dict,
            opts: Optional[Options] = None) -> AnalysisResult:
    opts = opts or Options()
    models = [m if isinstance(m, TeamModel) else load_team_model(m) for m in models_or_paths]
    if not models:
        raise ValueError("At least one of your models is needed.")

    first = models[0]
    sofr = opts.sofr
    sofr_text = "entered by user"
    if sofr is None:
        p0 = first.projected[0].key
        sofr = first.value("sofr", p0) if first.lines.get("sofr") else None
        sofr_text = f"your model's SOFR for {p0}"
        if sofr is None:
            raise ValueError("No SOFR given and none found in the model; please enter SOFR.")
    rates = new_debt_rates(cap, sofr, opts.market_adjustment, opts.leverage_spread)
    unsecured = rates.get("unsecured_fixed")
    capacity_rate = unsecured.rate if unsecured else 0.0
    rate_text = f"New-debt rate built as: {unsecured.built_from} (SOFR {pct(sofr, 2)} from the {sofr_text})." \
        if unsecured else ""

    scenarios = [analyze_scenario(m, terms, cap, sp, opts, capacity_rate, rate_text) for m in models]

    refi = refinancing_estimate(cap, premium=opts.refi_premium, bloomberg_ytw=opts.bloomberg_ytw)

    # Springing covenants only if the documents have one (XPO does not).
    springing = [c for c in terms.covenants if c.kind == "springing"]
    springing_note = "" if springing else (
        "No springing covenant in the documents provided. The banks test their covenants every quarter "
        "(maintenance), so there is no springing section.")

    data_notes = []
    for m in models:
        if m.output_debt_total and abs(m.output_debt_total - cap.total_debt) > 0.005 * cap.total_debt:
            data_notes.append(
                f"{m.scenario_name} model: Output tab: debt table totals {money(m.output_debt_total)} "
                f"('{m.output_debt_title}'); the {cap.as_of:%m/%d/%Y} 10-Q shows {money(cap.total_debt)}, "
                "which the app uses.")

    base = scenarios[0]
    ltm = "LTM" if "LTM" in base.periods else base.periods[0]
    rp = next((m for m in base.permissions[ltm] if m.label.lower().startswith("unlimited restricted")), None)
    sec_main = next((c for c in terms.covenants if c.family == "secured_leverage" and c.kind == "maintenance"), None)
    icr_main = next((c for c in terms.covenants if c.family == "coverage" and c.kind == "maintenance"), None)
    tot_main = next((c for c in terms.covenants if c.family in ("total_leverage", "gross_leverage")
                     and c.kind == "maintenance" and c.active), None)
    rp_cov = next((c for c in terms.covenants if c.id == "bond_unlimited_rp"), None)
    ltm_ebitda = base.ebitda[ltm].credit
    ltm_tests = {t.family: t for t in base.covenant_tests.get(ltm, [])}
    def _ltm(family):
        t = ltm_tests.get(family)
        m = t.results.get(CREDIT) if t else None
        return m.display if m else "n.a."
    liens_cov = next((c for c in terms.covenants if c.family == "secured_leverage" and c.is_our_bond), None)
    context = {
        "ltm_secured_net_leverage": _ltm("secured_leverage"),
        "ltm_interest_coverage": _ltm("coverage"),
        "liens_limit": times(liens_cov.limit) if liens_cov else "n.a.",
        "secured_limit": times(sec_main.limit) if sec_main else "n.a.",
        "icr_limit": times(icr_main.limit) if icr_main else "n.a.",
        "bank_total_limit": times(tot_main.limit) if tot_main else "n.a.",
        "ltm_bank_total_leverage": _ltm(tot_main.family) if tot_main else "n.a.",
        "ltm_total_net_leverage": rp.display.split(" ")[0] if rp else "n.a.",
        "rp_limit": times(rp_cov.limit) if rp_cov else "n.a.",
        "secured_debt": money(cap.secured_debt),
        "sp_recovery_grade": sp["published"]["unsecured_recovery_grade"],
        "general_debt_basket": money(terms.baskets["general_debt"].size(ltm_ebitda)) if "general_debt" in terms.baskets else "n.a.",
        "general_rp_basket": money(terms.baskets["general_rp"].size(ltm_ebitda)) if "general_rp" in terms.baskets else "n.a.",
        "jv_basket": money(terms.baskets["jv_unrestricted_investments"].size(ltm_ebitda))
        if "jv_unrestricted_investments" in terms.baskets else "n.a.",
    }
    notes = tiered_notes(terms, context)

    return AnalysisResult(terms.company, scenarios, refi, rates, notes, springing or None,
                          springing_note, data_notes, open_items(terms, cap, sp, opts), capacity_rate, rate_text)
