"""One entry point that runs every engine output for every scenario.

    result = analyze([base_path, downside_path], terms, cap, sp, Options())

Any number of scenario files can be passed (Base, Downside, and later more).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Optional

from . import calculations as calc
from .ebitda import BASIS_LABELS, CREDIT, ISSUER, REPORTED, SUGGESTED, build_comparison, chosen_ebitda
from .explain import Explanation, money, pct, times
from .model_loader import TeamModel, extend_to_year, load_team_model
from .notes import payout_note, payout_table, tiered_notes
from .recovery import expected_loss, published_for, run_recovery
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
    refi_rate: Optional[float] = None      # the rate chosen in the Refinancing section (refinancing.choose)
    refi_source: str = ""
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
    problems: list = field(default_factory=list)        # parts that could not be worked out, in plain English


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
    problems: list = field(default_factory=list)        # parts that could not be worked out, in plain English


def plain_reason(e: Exception) -> str:
    """A short plain reason for a failure; most come from a blank input."""
    text = str(e)
    if isinstance(e, TypeError) and "NoneType" in text:
        return "a number it needs is empty"
    if isinstance(e, ZeroDivisionError):
        return "a number it divides by is zero or empty"
    if isinstance(e, KeyError):
        return f"'{text.strip(chr(39))}' is missing"
    return text or type(e).__name__


def _attempt(problems: list, what: str, fn, default=None):
    """Run one part of the analysis; if it fails, note why and carry on with the default."""
    try:
        return fn()
    except Exception as e:          # noqa: BLE001 - any failure in one part must not stop the others
        problems.append(f"{what} could not be worked out: {plain_reason(e)}.")
        return default


def open_items(terms: CovenantTerms, cap: CapitalStructure, sp: dict, opts: Options) -> list:
    """What was not found in the documents or models. Values the user types in (Bloomberg DRSK and yield, the S&P
    report) are not listed: their own boxes ask for them."""
    out = []
    no_rate = [i.name for i in cap.instruments if i.rate is None and i.principal]      # (not an undrawn revolver)
    if no_rate:
        out.append("No interest rate found for " + ", ".join(no_rate) + ". Enter them in the Rate % column of the "
                   "debt table; until then the cost of refinancing that debt can't be worked out.")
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

    P = res.problems
    for k in periods:
        pd = pdata[k]
        bases = [b for b in (CREDIT, REPORTED, ISSUER, SUGGESTED) if pd.ebitda.get(b) is not None]
        _, basis, note = chosen_ebitda(model, res.ebitda, k, opts.ebitda_choice)
        res.bases[k] = basis
        if note:
            res.choice_notes.append(note)
        res.fccr[k] = _attempt(P, f"FCCR ({k})", lambda: {
            "credit": calc.credit_fccr(pd, model.scenario_kind, basis=basis),
            "credit_team": calc.credit_fccr(pd, model.scenario_kind),     # always CREDIT (Output-tab check)
            "indenture": calc.indenture_fccr(pd, terms, basis),
            "indenture_reported": calc.indenture_fccr(pd, terms, REPORTED),
        }, {})
        res.sensitivity[k] = _attempt(P, f"Rate sensitivity ({k})", lambda: rate_shock(
            pd, terms, cap, model.scenario_kind, opts.shock_bp, opts.shock_mode, basis))
        res.covenant_tests[k] = _attempt(P, f"Covenant tests ({k})", lambda: calc.covenant_tests(pd, terms, bases), [])
        res.permissions[k] = _attempt(P, f"What the bond lets the company do ({k})",
                                      lambda: calc.permission_checks(pd, terms, basis), [])
        res.capacity[k] = _attempt(P, f"New debt capacity ({k})", lambda: calc.debt_capacity(
            pd, terms, cap, basis, capacity_rate, rate_text))

    res.liquidity = _attempt(P, "Liquidity vs. maturities", lambda: calc.liquidity_vs_maturities(
        model, cap, terms, opts.assume_revolver_extended), [])

    actual = [p.key for p in model.periods if p.kind == "A" and p.key in res.capacity]
    ltm = next((k for k in ["LTM"] + actual[::-1] if res.capacity.get(k) and res.capacity[k].secured is not None),
               periods[0])                            # (a blank LTM would read as no room at all)
    extra_secured = (res.capacity[ltm].secured if res.capacity.get(ltm) else 0.0) or 0.0
    known = any(c is not None and c.secured is not None for c in res.capacity.values())
    res.recovery = _attempt(P, "Recovery (S&P method)", lambda: [
        run_recovery(cap, sp, "today", 0.0, opts.recovery_ebitda, opts.recovery_multiple, terms.our_bond)] + ([
        run_recovery(cap, sp, "issuer maxes out secured debt capacity", extra_secured,
                     opts.recovery_ebitda, opts.recovery_multiple, terms.our_bond),
    ] if known else []), [])                         # (covenants not read: how much more it could secure is not known)

    if opts.default_prob is not None and res.recovery:
        coupon = terms.our_bond.get("coupon") or 0.0
        y, label = (opts.bond_ytw, "yield to worst") if opts.bond_ytw is not None else (coupon, "coupon")
        res.expected_loss = _attempt(P, "Expected loss", lambda: expected_loss(
            opts.default_prob, res.recovery[0].recovery_pct, y, opts.position, yield_label=label))
    elif opts.default_prob is not None:
        P.append("Expected loss could not be worked out: it needs the recovery, which is missing.")

    rp_status, tnl = {}, {}
    for k in periods:
        for m in res.permissions.get(k) or []:
            if m.label.lower().startswith("unlimited restricted payments"):
                rp_status[k], tnl[k] = m.color, m.value
        pd = res.pdata.get(k)
        e = pd.ebitda.get(res.bases.get(k, CREDIT)) if pd else None
        if tnl.get(k) is None and e and e > 0 and pd.total_debt is not None:     # the ratio needs no document
            tnl[k] = (pd.total_debt - (pd.cash or 0.0)) / e
    res.payout_note = _attempt(P, "Dividends and buybacks note", lambda: payout_note(model, cap, rp_status, tnl))
    res.payout_rows = _attempt(P, "Dividends and buybacks", lambda: payout_table(model, rp_status, tnl, cap), [])
    res.zscores = _attempt(P, "Altman Z-score", lambda: {f: z_scores(model, periods, f)
                                                         for f in (Z_DOUBLE_PRIME, Z_ORIGINAL)}, {})
    return res


def _named_apart(models: list) -> tuple:
    """(models, notes): two files with the same case in their scenario box would share one name, one set of colour
    bands and one line in every table. The one whose file name says downside or stress is taken as the downside;
    any other is numbered."""
    out, notes, seen = [], [], set()
    for m in models:
        name = m.scenario_name
        same = [k for k in models if k is not m and k.scenario_name.lower() == name.lower()]
        file = re.sub(r".*[\\/]", "", str(m.path or ""))
        if same and re.search(r"down|stress|bear|weak", file, re.I) and m.scenario_kind == "base" and \
                not any(re.search(r"down|stress|bear|weak", re.sub(r".*[\\/]", "", str(k.path or "")), re.I)
                        for k in same):
            notes.append(f"{file}: its scenario box says '{name}', the same as your other model. Its file name says "
                         "it is the downside, so it is shown as the Downside case. Change the scenario box on the "
                         "'Financial model input' tab to make this note go away.")
            name = "Downside case"
        elif name.lower() in seen:
            n = 2
            while f"{name} ({n})".lower() in seen:
                n += 1
            notes.append(f"{file or 'Your second model'}: its scenario box says '{name}', the same as your other "
                         f"model, so it is shown as '{name} ({n})' and graded as a base case. If it is the downside, "
                         "choose the downside in the scenario box on the 'Financial model input' tab.")
            name = f"{name} ({n})"
        seen.add(name.lower())
        out.append(m if name == m.scenario_name else replace(m, scenario_name=name))
    return out, notes


def analyze(models_or_paths: list, terms: CovenantTerms, cap: CapitalStructure, sp: dict,
            opts: Optional[Options] = None) -> AnalysisResult:
    opts = opts or Options()
    models = [m if isinstance(m, TeamModel) else load_team_model(m) for m in models_or_paths]
    if not models:
        raise ValueError("At least one of your models is needed.")
    models, named_apart = _named_apart(models)

    first = models[0]
    sofr = opts.sofr
    sofr_text = "your entry"
    if sofr is None:
        p0 = first.projected[0].key
        sofr = first.value("sofr", p0) if first.lines.get("sofr") else None
        sofr_text = f"your model's SOFR for {p0}"
    problems = []
    if sofr is None:
        problems.append("No SOFR found in your model, so new floating-rate debt (bank loans) cannot be priced. "
                        "Add a SOFR row to the model to include it.")
        sofr_text = "not found"
    rates = _attempt(problems, "New-debt rates", lambda: new_debt_rates(cap, sofr, opts.market_adjustment,
                                                                         opts.leverage_spread), {})
    unsecured = rates.get("unsecured_fixed")
    capacity_rate = unsecured.rate if unsecured else 0.0
    rate_text = f"New-debt rate built as: {unsecured.built_from} (SOFR {pct(sofr, 2)} from {sofr_text})." \
        if unsecured else ""

    scenarios = []
    for m in models:
        s = _attempt(problems, f"The {m.scenario_name or 'scenario'} model", lambda: analyze_scenario(
            m, terms, cap, sp, opts, capacity_rate, rate_text))
        if s is not None:
            scenarios.append(s)
    if not scenarios:
        raise ValueError(" ".join(problems) or "None of the models could be analysed.")

    refi = _attempt(problems, "Refinancing the next large maturity", lambda: refinancing_estimate(
        cap, premium=opts.refi_premium, bloomberg_ytw=opts.bloomberg_ytw, rate=opts.refi_rate,
        rate_source=opts.refi_source))

    # Springing covenants only if the documents have one (XPO does not).
    springing = [c for c in terms.covenants if c.kind == "springing"]
    springing_note = "" if springing else (
        "No springing covenant in the documents provided. The banks test their covenants every quarter "
        "(maintenance), so there is no springing section.")

    data_notes = list(named_apart)
    for m in models:
        if m.output_debt_total and abs(m.output_debt_total - cap.total_debt) > 0.005 * cap.total_debt:
            data_notes.append(
                f"{m.scenario_name} model: Output tab: debt table totals {money(m.output_debt_total)} "
                f"('{m.output_debt_title}'); the {cap.as_of:%m/%d/%Y} 10-Q shows {money(cap.total_debt)}, "
                "which the app uses.")
        gap = calc.principal_gap(m, cap)
        if gap:
            data_notes.append(
                f"{m.scenario_name} model: debt is {money(cap.total_debt - gap)} at carrying value (net of "
                f"unamortized discounts and issuance costs); the {cap.as_of:%m/%d/%Y} 10-Q principal is "
                f"{money(cap.total_debt)}. Leverage and the covenant tests add back the {money(gap)} in every "
                "period, because indentures count debt at principal.")

    def _notes():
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
            "sp_recovery_grade": published_for(sp.get("published"), bool(terms.our_bond.get("secured")))[0] or "n.a.",
            "general_debt_basket": money(terms.baskets["general_debt"].size(ltm_ebitda)) if "general_debt" in terms.baskets else "n.a.",
            "general_rp_basket": money(terms.baskets["general_rp"].size(ltm_ebitda)) if "general_rp" in terms.baskets else "n.a.",
            "jv_basket": money(terms.baskets["jv_unrestricted_investments"].size(ltm_ebitda))
            if "jv_unrestricted_investments" in terms.baskets else "n.a.",
        }
        return tiered_notes(terms, context)

    notes = _attempt(problems, "The notes on covenant terms", _notes, [])

    return AnalysisResult(terms.company, scenarios, refi, rates, notes, springing or None,
                          springing_note, data_notes, _attempt(problems, "The list of open items",
                                                               lambda: open_items(terms, cap, sp, opts), []),
                          capacity_rate, rate_text, problems)
