"""Core ratio math: FCCR (CREDIT and indenture), covenant tests, cushions,
new debt capacity and liquidity vs. maturities.

All amounts are $ thousands. Interest and capex are positive numbers.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Optional

from . import flags
from .ebitda import BASIS_LABELS, CREDIT, REPORTED, ebitda_by_basis
from .explain import Explanation, Metric, money, pct, times
from .model_loader import TeamModel
from .terms import CapitalStructure, Covenant, CovenantTerms


def safe_div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    """a / b, or None when it cannot be computed (shown as 'n.a.', never as 0)."""
    if a is None or b is None or b == 0:
        return None
    return a / b


# ------------------------------------------------------------ period inputs

@dataclass
class PeriodData:
    period: str
    kind: str
    year: int
    extended: bool
    ebitda: dict               # basis -> value
    interest: Optional[float]
    capex: Optional[float]
    cash: Optional[float]
    total_debt: Optional[float]
    secured_debt: Optional[float]
    floating_debt: Optional[float]
    revolver_drawn: float
    notes: list = field(default_factory=list)
    principal_gap: float = 0.0   # unamortized discounts and issuance costs added back: debt at principal


PRINCIPAL_GAP_MAX = 0.05          # a larger gap is not discounts and costs: the model counts different debt


def principal_gap(model: TeamModel, cap: CapitalStructure) -> float:
    """Principal on the 10-Q debt table minus the model's debt (balance sheet carrying value) for the same date
    (LTM). The gap is unamortized discounts and issuance costs: indentures and credit agreements count debt at
    principal, so the app adds it back in every period. 0 when there is no LTM, the gap is negative, or it is more
    than 5% of the debt (then it is not a discount: the model and the 10-Q count different debt)."""
    if not any(p.key == "LTM" for p in model.periods) or not cap.instruments:
        return 0.0
    book = model.total_debt("LTM")
    if not book:
        return 0.0
    gap = cap.total_debt - book
    return gap if 0 < gap <= PRINCIPAL_GAP_MAX * cap.total_debt else 0.0


def build_period_data(model: TeamModel, comparisons: dict, cap: CapitalStructure) -> dict:
    out = {}
    gap = principal_gap(model, cap)
    for p in model.periods:
        total = model.total_debt(p.key)
        if total is not None:
            total += gap
        revolver = model.value("revolver", p.key) or 0.0
        term_debt = (total - revolver) if total is not None else None
        secured = None if term_debt is None else term_debt * cap.secured_share + revolver
        floating = None if term_debt is None else term_debt * cap.floating_share + revolver
        out[p.key] = PeriodData(
            period=p.key, kind=p.kind, year=p.year, extended=p.extended,
            ebitda=ebitda_by_basis(model, comparisons, p.key),
            interest=model.value("interest", p.key), capex=model.value("capex", p.key),
            cash=model.value("cash", p.key), total_debt=total, secured_debt=secured,
            floating_debt=floating, revolver_drawn=revolver, principal_gap=gap,
        )
    return out


def debt_mix_assumption(cap: CapitalStructure) -> str:
    return (f"Secured debt = model total debt x {pct(cap.secured_share)} secured share, and floating debt = "
            f"x {pct(cap.floating_share)} floating share, both from the {cap.as_of:%m/%d/%Y} 10-Q debt table "
            f"(secured {money(cap.secured_debt)}, floating {money(cap.floating_debt)} of {money(cap.total_debt)}). "
            "Any revolver draw in the model counts as secured and floating. The mix is held constant in "
            "projected years.")


# ------------------------------------------------------------------- FCCR

def credit_fccr(pdata: PeriodData, scenario_kind: str, extra_interest: float = 0.0,
                basis: str = CREDIT) -> Metric:
    """CREDIT FCCR = (Adj. EBITDA - Capex) / Interest, exactly as the team model's Output tab
    when basis is CREDIT. Another EBITDA basis can be swapped in (the user's choice)."""
    adj = pdata.ebitda.get(basis)
    if adj is None:
        basis, adj = CREDIT, pdata.ebitda.get(CREDIT)
    interest = None if pdata.interest is None else pdata.interest + extra_interest
    value = safe_div(None if adj is None or pdata.capex is None else adj - pdata.capex, interest)
    red, yellow = flags.FCCR_BANDS[scenario_kind]
    steps = [f"Adj. EBITDA {money(adj)} - capex {money(pdata.capex)} = {money(None if value is None else adj - pdata.capex)}.",
             f"Divide by interest {money(interest)} = {times(value)}."]
    if extra_interest:
        steps.insert(1, f"Interest includes {money(extra_interest)} of extra interest from the rate shock.")
    if value is None:
        steps.append("Interest is zero or missing, so the ratio cannot be computed (n.a.). This is not a failed test.")
    exp = Explanation(
        title=f"Your FCCR, {pdata.period} ({BASIS_LABELS[basis]})",
        inputs={"Adj. EBITDA": money(adj), "Capex": money(pdata.capex), "Interest": money(interest)},
        steps=steps,
        assumptions=[f"{scenario_kind.title()} colour bands: red below {red:.2f}x, yellow below {yellow:.2f}x.",
                     "Formula is unchanged from your model's Output tab."],
    )
    return Metric("Your FCCR", value, times(value), flags.credit_fccr_color(value, scenario_kind), exp)


def bond_coverage_covenant(terms: CovenantTerms) -> Optional[Covenant]:
    return next((c for c in terms.covenants if c.family == "coverage" and c.is_our_bond and c.active), None)


def indenture_fccr(pdata: PeriodData, terms: CovenantTerms, basis: str = CREDIT,
                   extra_interest: float = 0.0) -> Metric:
    """Indenture FCCR = EBITDA / Fixed Charges. Red only if it fails the indenture's test."""
    cov = bond_coverage_covenant(terms)
    ebitda = pdata.ebitda.get(basis)
    fixed_charges = None if pdata.interest is None else pdata.interest + extra_interest
    value = safe_div(ebitda, fixed_charges)
    limit = cov.limit if cov else None
    color = flags.covenant_color(value, limit, "min") if cov else flags.NA
    steps = [f"EBITDA ({BASIS_LABELS[basis]}) {money(ebitda)} / fixed charges {money(fixed_charges)} = {times(value)}."]
    if value is None:
        steps.append("Fixed charges are zero or missing, so the ratio is n.a. (not a failed test).")
    elif cov:
        verdict = "FAILS" if value < limit else "passes"
        steps.append(f"Compare with the {limit:.2f}x ratio debt test: {verdict}. Below {limit:.2f}x the company "
                     "cannot add debt under the ratio; it is not a default.")
    sources = [terms.definitions[k].source for k in ("fccr_definition", "fixed_charges_definition")
               if k in terms.definitions]
    if cov:
        sources.append(cov.source)
    exp = Explanation(
        title=f"Indenture FCCR, {pdata.period}",
        inputs={"EBITDA": money(ebitda), "Fixed charges (interest)": money(fixed_charges)},
        steps=steps,
        assumptions=["Fixed charges = model interest expense. The model does not split out deferred financing "
                     "cost amortization (excluded by the definition) or preferred dividends. If the company pays any, add "
                     "them: most indentures count them as fixed charges.",
                     "Red only if it fails the test; yellow if within 10% of the limit."],
        sources=sources,
    )
    return Metric(f"Indenture FCCR ({BASIS_LABELS[basis]})", value, times(value), color, exp)


# --------------------------------------------------------- covenant tests

def netted_cash(pdata: PeriodData, cash_cap: Optional[float] = None) -> Optional[float]:
    """Cash the ratio takes off the debt: all of it, or up to the agreement's cap."""
    if pdata.cash is None:
        return None
    return pdata.cash if cash_cap is None else min(pdata.cash, cash_cap)


def _why_no_leverage(ebitda: Optional[float], debt: Optional[float], name: str) -> str:
    """Why a leverage ratio is n.a.: a figure the model lacks, or EBITDA that isn't positive."""
    if ebitda is None:
        return "EBITDA is missing from the model"
    if ebitda <= 0:
        return "EBITDA is zero or negative, so leverage is not meaningful"
    return f"{name} is missing from the model" if debt is None else "cash is missing from the model"


def ratio_value(family: str, pdata: PeriodData, ebitda: Optional[float], cash_cap: Optional[float] = None) -> tuple:
    """(value, formula text, reason if n.a.)"""
    if family == "coverage":
        v = safe_div(ebitda, pdata.interest)
        return v, f"EBITDA {money(ebitda)} / interest {money(pdata.interest)}", \
            ("" if v is not None else "interest is zero or missing")
    debt = pdata.secured_debt if family == "secured_leverage" else pdata.total_debt
    name = "secured debt" if family == "secured_leverage" else "total debt"
    if pdata.principal_gap:
        name += " at principal"
    if family == "gross_leverage":            # debt with no cash taken off
        if ebitda is None or ebitda <= 0 or debt is None:
            return None, f"{name} / EBITDA", _why_no_leverage(ebitda, debt, name)
        return debt / ebitda, f"{name} {money(debt)} / EBITDA {money(ebitda)}", ""
    cash = netted_cash(pdata, cash_cap)
    if ebitda is None or ebitda <= 0 or debt is None or cash is None:
        return None, f"({name} - cash) / EBITDA", _why_no_leverage(ebitda, debt, name)
    v = (debt - cash) / ebitda
    capped = f" (capped at {money(cash_cap)})" if cash_cap is not None and pdata.cash > cash_cap else ""
    return v, f"({name} {money(debt)} - cash {money(cash)}{capped}) / EBITDA {money(ebitda)}", ""


def ebitda_cushion(family: str, value: Optional[float], limit: float, pdata: PeriodData,
                   ebitda: Optional[float]) -> tuple:
    """How far EBITDA can fall before the test fails (debt and interest held constant)."""
    if value is None:
        return None, "n.a. because the ratio itself is n.a."
    if family == "coverage":
        if not ebitda or ebitda <= 0:              # dividing by it would show a large, false cushion
            return None, "n.a.: EBITDA is zero or negative, so there is nothing left to fall"
        c = 1 - limit * pdata.interest / ebitda
        return c, f"1 - {limit:.2f} x interest {money(pdata.interest)} / EBITDA {money(ebitda)} = {pct(c)}"
    c = 1 - value / limit
    return c, f"1 - {value:.2f}x / {limit:.2f}x = {pct(c)}"


@dataclass
class CovenantTest:
    family: str
    period: str
    covenant: Covenant
    side_note: str
    results: dict          # basis -> Metric
    cushions: dict         # basis -> Metric


def _strictest(tests: list) -> Optional[Covenant]:
    if not tests:
        return None
    direction = tests[0].direction
    order = {"maintenance": 0, "springing": 1, "incurrence": 2}
    key = (lambda c: (-c.limit, order.get(c.kind, 3))) if direction == "min" else \
          (lambda c: (c.limit, order.get(c.kind, 3)))
    return sorted(tests, key=key)[0]


def side_note_for(family: str, main: Covenant, terms: CovenantTerms) -> str:
    bond = [c for c in terms.covenants if c.family == family and c.is_our_bond and c.active and c is not main]
    if not bond:
        return ""
    parts = []
    for c in bond:
        if c.kind == "permission":
            effect = "It only limits what the company may do, so failing it is not a default."
        elif c.kind == "incurrence":
            effect = "It only limits new borrowing, so failing it is not a default."
        else:
            effect = f"It is a {c.kind} test."
        parts.append(f"{c.limit:.2f}x: {c.name[0].lower() + c.name[1:]}. {effect}")
    return f"From the {terms.bond_short_name}, the covenant is " + " Also ".join(parts)


def covenant_tests(pdata: PeriodData, terms: CovenantTerms, bases: list) -> list:
    families = []
    for c in terms.covenants:
        if c.family not in families:
            families.append(c.family)
    results = []
    for fam in families:
        tests = [c for c in terms.covenants if c.family == fam and c.active and c.is_test]
        main = _strictest(tests)
        if main is None:
            continue
        side = side_note_for(fam, main, terms)
        res, cush = {}, {}
        for basis in bases:
            ebitda = pdata.ebitda.get(basis)
            if ebitda is None:
                continue
            value, formula, reason = ratio_value(fam, pdata, ebitda, main.cash_cap)
            color = flags.covenant_color(value, main.limit, main.direction, main.strict)
            op = ">=" if main.direction == "min" else ("<" if main.strict else "<=")
            steps = [f"{formula} = {times(value)}."]
            if value is None:
                steps.append(f"n.a.: {reason}. This is not a failed test.")
            else:
                ok = not flags.breaches(value, main.limit, main.direction, main.strict)
                steps.append(f"Test: must be {op} {main.limit:.2f}x -> {'passes' if ok else 'BREACH'}.")
            assumptions = []
            if main.kind == "maintenance":
                assumptions.append(f"This is a {main.frequency or 'quarterly'} maintenance test, but the model is "
                                   "annual, so it is tested at year-end only.")
            if fam in ("secured_leverage", "total_leverage"):
                assumptions.append("Cash is the model's year-end cash (the covenant nets unrestricted cash)"
                                   + (f", up to {money(main.cash_cap)}." if main.cash_cap is not None else "."))
            if fam == "gross_leverage":
                assumptions.append("Gross leverage: the covenant does not take cash off the debt.")
            if fam == "secured_leverage":
                assumptions.append("Secured debt is estimated from the 10-Q secured share of total debt.")
            if pdata.extended:
                assumptions.append("This year was added by the engine (the model ended earlier).")
            docs = ", ".join([terms.doc_name(main.document)] + [terms.doc_name(d) for d in main.also_in])
            exp = Explanation(
                title=f"{main.name}, {pdata.period} ({BASIS_LABELS[basis]})",
                inputs={"EBITDA": money(ebitda), "Limit": f"{op} {main.limit:.2f}x", "Documents": docs},
                steps=steps + ([side] if side else []), assumptions=assumptions,
                sources=[main.source] + [c.source for c in terms.covenants
                                         if c.family == fam and c.is_our_bond and c is not main],
            )
            res[basis] = Metric(main.name, value, times(value), color, exp)
            c_val, c_text = ebitda_cushion(fam, value, main.limit, pdata, ebitda)
            cush[basis] = Metric(
                f"EBITDA cushion: {main.name}", c_val, pct(c_val),
                flags.NA if c_val is None else (flags.RED if c_val < 0 else flags.GREEN),
                Explanation(title=f"EBITDA cushion, {main.name}, {pdata.period}", steps=[c_text],
                            assumptions=["Debt and interest are held where they are; only EBITDA falls.",
                                         "Negative means the test already fails."]))
        results.append(CovenantTest(fam, pdata.period, main, side, res, cush))
    return results


def permission_checks(pdata: PeriodData, terms: CovenantTerms, basis: str) -> list:
    """Tests that only unlock something: show Available / Not available, never red/green."""
    out = []
    ebitda = pdata.ebitda.get(basis)
    for c in terms.covenants:
        if c.kind != "permission" or not c.active:
            continue
        value, formula, reason = ratio_value(c.family, pdata, ebitda, c.cash_cap)
        status = flags.permission_status(value, c.limit, c.direction, c.strict)
        op = "<" if c.strict else "<="
        exp = Explanation(
            title=f"{c.name}, {pdata.period}",
            steps=[f"{formula} = {times(value)}.",
                   f"{c.permission_text} while the ratio is {op} {c.limit:.2f}x -> {status}."
                   if value is not None else f"n.a.: {reason}."],
            assumptions=["This is a permission, not a covenant breach. 'Available' means the company may do more."],
            sources=[c.source],
        )
        out.append(Metric(c.name, value, f"{times(value)} -> {status}", status, exp))
    inactive = [c for c in terms.covenants if not c.active]
    for c in inactive:
        out.append(Metric(c.name, None, "Not in force", flags.NA,
                          Explanation(title=c.name, steps=[c.inactive_reason], sources=[c.source])))
    return out


# --------------------------------------------------------- debt capacity

@dataclass
class DebtCapacity(Metric):
    """New debt capacity, plus the secured part shown separately."""
    secured: Optional[float] = None
    secured_display: str = "n.a."
    bank_secured_room: Optional[float] = None
    ratio_debt: Optional[float] = None          # (1) debt the ratio test allows
    credit_facilities_left: Optional[float] = None   # (2)
    general_basket_left: Optional[float] = None      # (3)


def credit_facilities_used(cap: CapitalStructure) -> float:
    return sum((i.commitment if i.is_revolver else i.principal)
               for i in cap.instruments if i.basket == "credit_facilities")


def debt_capacity(pdata: PeriodData, terms: CovenantTerms, cap: CapitalStructure, basis: str,
                  new_debt_rate: float, rate_text: str = "") -> DebtCapacity:
    """New debt the company could add: ratio debt + remaining baskets. Secured part shown separately."""
    ebitda = pdata.ebitda.get(basis)
    cov = bond_coverage_covenant(terms)
    if ebitda is None or pdata.interest is None or cov is None or not new_debt_rate:
        return DebtCapacity("New debt capacity", None, "n.a.", flags.NA,
                            Explanation(title="New debt capacity",
                                        steps=["n.a.: missing EBITDA, interest, the bond's ratio test or a new-debt rate."]))
    room = max(0.0, ebitda / cov.limit - pdata.interest)
    ratio_debt = room / new_debt_rate

    cf = terms.baskets.get("credit_facilities")
    cf_used = credit_facilities_used(cap)
    cf_rem = max(0.0, cf.size(ebitda) - cf_used) if cf else 0.0
    gen = terms.baskets.get("general_debt")
    gen_used = terms.basket_usage.get("general_debt", {}).get("used", 0) or 0
    gen_rem = max(0.0, gen.size(ebitda) - gen_used) if gen else 0.0
    total = ratio_debt + cf_rem + gen_rem

    liens = next((c for c in terms.covenants if c.family == "secured_leverage" and c.is_our_bond), None)
    gl = terms.baskets.get("general_liens")
    net_secured = (pdata.secured_debt or 0) - (pdata.cash or 0)
    ratio_liens = max(0.0, liens.limit * ebitda - net_secured) if liens else 0.0
    secured = min(total, max(cf_rem + (gl.size(ebitda) if gl else 0.0), ratio_liens))

    bank = next((c for c in terms.covenants if c.family == "secured_leverage" and c.kind == "maintenance"
                 and c.active), None)
    bank_room = max(0.0, bank.limit * ebitda - net_secured) if bank else None

    steps = [
        f"Ratio debt: EBITDA {money(ebitda)} / {cov.limit:.2f}x = {money(ebitda / cov.limit)} of interest allowed; "
        f"less current interest {money(pdata.interest)} = {money(room)} of room; / new-debt rate {pct(new_debt_rate, 3)} "
        f"= {money(ratio_debt)}.",
    ]
    if cf:
        steps.append(f"Credit facilities basket: {cf.formula_text} = {money(cf.size(ebitda))}; used {money(cf_used)} "
                     f"(revolver at full commitment plus term loans) -> {money(cf_rem)} left.")
    if gen:
        steps.append(f"General debt basket: {gen.formula_text} = {money(gen.size(ebitda))}; used {money(gen_used)} "
                     f"-> {money(gen_rem)} left.")
    steps.append(f"Total new debt capacity = {money(total)}.")
    if liens:
        steps.append(f"Secured portion (liens test): the larger of credit facilities room plus the general lien "
                     f"basket ({money(cf_rem + (gl.size(ebitda) if gl else 0))}) and {liens.limit:.2f}x x EBITDA "
                     f"- net secured debt {money(net_secured)} ({money(ratio_liens)}), capped at the total "
                     f"-> {money(secured)}.")
    if bank_room is not None:
        steps.append(f"But the bank maintenance test ({bank.limit:.2f}x secured net leverage) only leaves room for "
                     f"about {money(bank_room)} of extra secured debt, so in practice the banks bind first.")
    exp = Explanation(
        title=f"New debt capacity, {pdata.period} ({BASIS_LABELS[basis]})",
        inputs={"EBITDA": money(ebitda), "Interest": money(pdata.interest), "New-debt rate": pct(new_debt_rate, 3)},
        steps=steps + ([rate_text] if rate_text else []),
        assumptions=["Each piece is computed separately and added up; basket debt would also add interest and "
                     "shrink the ratio room, so the total is an upper bound.",
                     "Basket usage is held at today's level in every year.",
                     "A Borrowing Base, where the documents have one, is not modelled: the basket's fixed amount "
                     "is used."],
        sources=[s for s in (cov.source, cf.source if cf else None, gen.source if gen else None,
                             liens.source if liens else None) if s],
        is_estimate=True,
    )
    return DebtCapacity("New debt capacity", total, money(total), flags.NA, exp,
                        secured=secured, secured_display=money(secured), bank_secured_room=bank_room,
                        ratio_debt=ratio_debt, credit_facilities_left=cf_rem, general_basket_left=gen_rem)


# --------------------------------------------------- liquidity vs maturities

def _undrawn_revolver(cap: CapitalStructure, model: TeamModel, period: str, on_date: dt.date,
                      extended: bool = True) -> float:
    rv = cap.revolver
    if rv is None or (not extended and rv.maturity_date and rv.maturity_date < on_date):
        return 0.0
    drawn = model.value("revolver", period) or 0.0
    return max(0.0, rv.commitment - drawn)


@dataclass
class LiquidityYear:
    year: int
    cash: float
    undrawn_revolver: float
    liquidity: float
    maturing: float
    instruments: list
    coverage: Optional[float]
    color: str
    notes: list
    explanation: Explanation


def liquidity_vs_maturities(model: TeamModel, cap: CapitalStructure, terms: CovenantTerms,
                            assume_revolver_extended: bool = True) -> list:
    """For each year from today to the bond's maturity: liquidity going into the year
    (cash + undrawn revolver) vs. debt maturing that year. By default the revolver is
    assumed to be extended on the same terms when it matures."""
    ext = assume_revolver_extended
    end_year = terms.bond_maturity.year
    years = [y for y in range(cap.as_of.year, end_year + 1)]
    by_year = {p.year: p.key for p in model.periods if p.kind in ("A", "P")}
    # a year ending in January to March (Macy's: 31 January 2027) is the balance going into that same calendar year
    back = 0 if getattr(model, "year_end_month", 12) <= 3 else 1

    def start_period(y):          # balance sheet going into year y
        if y == cap.as_of.year:
            if "LTM" in model.period_keys and model.value("cash", "LTM") is not None:
                return "LTM"
            return by_year.get(y - back) or by_year.get(y)      # no LTM was built: the last year end
        return by_year.get(y - back)

    # TLA-style springing maturities
    sprung = {}
    for inst in cap.instruments:
        s = inst.springing
        if not s:
            continue
        linked = next((i for i in cap.instruments if i.id == s.get("linked_instrument")), None)
        if linked is None or not linked.maturity_date or s.get("days_before") is None:
            continue                       # the other debt is no longer in the table: nothing can spring on it
        spring_date = linked.maturity_date - dt.timedelta(days=s["days_before"])
        sp = start_period(spring_date.year)
        liq = (model.value("cash", sp) or 0) + _undrawn_revolver(cap, model, sp, spring_date, ext) if sp else None
        safe_size = linked.principal <= s.get("max_linked_outstanding", 0)
        safe_liq = s.get("liquidity_test") and liq is not None and liq >= linked.principal
        sprung[inst.id] = {
            "date": spring_date, "springs": not (safe_size or safe_liq), "liquidity": liq,
            "linked": linked,
            "text": (f"{inst.name} springing maturity: on {spring_date:%b %d, %Y} ({s['days_before']} days before the "
                     f"{linked.name}) it becomes due unless those notes are {money(s.get('max_linked_outstanding'))} "
                     f"or less, or liquidity is at least {money(linked.principal)}. Liquidity going into "
                     f"{spring_date.year} is about {money(liq)} (year-end cash + undrawn revolver), so it "
                     f"{'WOULD spring' if not (safe_size or safe_liq) else 'would not spring'}"
                     f"{' (thin margin)' if liq is not None and not safe_size and abs(liq - linked.principal) < 0.15 * linked.principal else ''}."),
        }

    rows = []
    for y in years:
        sp = start_period(y)
        notes = []
        due = []
        for inst in cap.instruments:
            mdate = inst.maturity_date
            if inst.id in sprung and sprung[inst.id]["springs"]:
                mdate = sprung[inst.id]["date"]
            if mdate and mdate.year == y and (inst.principal > 0 or inst.is_revolver):
                due.append((inst, mdate))
        maturing = sum(i.principal for i, _ in due)
        first_due = min((d for _, d in due), default=dt.date(y, 12, 31))
        cash = model.value("cash", sp) if sp else None
        undrawn = _undrawn_revolver(cap, model, sp, first_due, ext) if sp else 0.0
        liquidity = (cash or 0.0) + undrawn
        coverage = safe_div(liquidity, maturing)

        if maturing == 0:
            notes.append(f"No debt matures in {y}. Nothing has to be repaid or refinanced this year, so liquidity "
                         "is not tested against maturities.")
        for inst, d in due:
            if inst.is_revolver:
                if ext:
                    notes.append(f"ASSUMPTION: the revolver matures {d:%b %d, %Y}; it is assumed to be extended on "
                                 "the same terms, so it still counts in later years.")
                else:
                    notes.append(f"FLAG: the revolver matures {d:%b %d, %Y} ({money(inst.principal)} drawn today). "
                                 "After that date liquidity is cash only unless it is renewed.")
        for inst in cap.instruments:
            if inst.id in sprung and sprung[inst.id]["date"].year == y:
                notes.append("FLAG: " + sprung[inst.id]["text"])
        rv = cap.revolver
        if not ext and rv and rv.maturity_date and rv.maturity_date.year < y:
            notes.append(f"Revolver assumed not renewed after {rv.maturity_date:%b %Y}; if renewed, liquidity would be "
                         f"{money(liquidity + rv.commitment)}.")

        color = flags.NA if coverage is None else (flags.RED if coverage < 1 else
                                                   flags.YELLOW if coverage < 1.25 else flags.GREEN)
        steps = [f"Cash at {sp} {money(cash)} + undrawn revolver {money(undrawn)} = {money(liquidity)}."]
        if due:
            steps.append("Maturing: " + "; ".join(f"{i.name} {money(i.principal)} on {d:%b %d, %Y}"
                                                   f"{' (year only)' if i.maturity_year_only else ''}" for i, d in due) + ".")
            steps.append(f"Coverage = {money(liquidity)} / {money(maturing)} = {times(coverage)}."
                         if coverage is not None else "Nothing drawn is maturing.")
        exp = Explanation(
            title=f"Liquidity vs. maturities, {y}",
            inputs={"Liquidity going into the year": money(liquidity), "Debt maturing": money(maturing)},
            steps=steps + notes,
            assumptions=["Liquidity = model cash at the prior year-end "
                         f"({cap.as_of:%m/%d/%Y} for the current year) plus undrawn "
                         + ("revolver (assumed extended when it matures)." if ext else
                            "revolver if the revolver is still alive on the first maturity date."),
                         "Maturities use 10-Q principal amounts; finance leases have no single maturity and are "
                         "left out. Term loan payments due before the final maturity are not included.",
                         "Red if liquidity is below maturities, yellow below 1.25x."],
            sources=[i.source for i, _ in due],
        )
        rows.append(LiquidityYear(y, cash or 0.0, undrawn, liquidity, maturing, [i.name for i, _ in due], coverage, color, notes, exp))
    return rows
