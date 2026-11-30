"""Rate sensitivity: the user enters a basis-point change and picks which debt it hits.

mode "floating": SOFR / floating-rate debt only (term loans and any revolver draw)
mode "all":      all debt, i.e. a change in the weighted average rate
FCCR (CREDIT and indenture) is recalculated with the extra interest.
"""

from __future__ import annotations

from dataclasses import dataclass

from .calculations import PeriodData, credit_fccr, debt_mix_assumption, indenture_fccr
from .ebitda import CREDIT
from .explain import Explanation, money
from .terms import CapitalStructure, CovenantTerms

FLOATING, ALL_DEBT = "floating", "all"
MODE_LABELS = {FLOATING: "SOFR / floating-rate debt only", ALL_DEBT: "All debt (weighted average rate)"}


@dataclass
class SensitivityRow:
    period: str
    bp: float
    mode: str
    debt_affected: float
    extra_interest: float
    credit_fccr_before: object
    credit_fccr_after: object
    indenture_fccr_before: object
    indenture_fccr_after: object
    explanation: Explanation


def rate_shock(pdata: PeriodData, terms: CovenantTerms, cap: CapitalStructure, scenario_kind: str,
               bp: float, mode: str, basis: str = CREDIT) -> SensitivityRow:
    if mode not in MODE_LABELS:
        raise ValueError(f"mode must be one of {list(MODE_LABELS)}")
    debt = (pdata.floating_debt if mode == FLOATING else pdata.total_debt) or 0.0
    extra = debt * bp / 10000.0
    before_c = credit_fccr(pdata, scenario_kind)
    after_c = credit_fccr(pdata, scenario_kind, extra)
    before_i = indenture_fccr(pdata, terms, basis)
    after_i = indenture_fccr(pdata, terms, basis, extra)
    exp = Explanation(
        title=f"Rate sensitivity, {pdata.period}: {bp:+.0f}bp on {MODE_LABELS[mode]}",
        inputs={"Change": f"{bp:+.0f}bp", "Debt affected": money(debt)},
        steps=[f"Extra interest = {money(debt)} x {bp:+.0f}bp = {money(extra)}.",
               f"CREDIT FCCR: {before_c.display} -> {after_c.display}.",
               f"Indenture FCCR: {before_i.display} -> {after_i.display}."],
        assumptions=[debt_mix_assumption(cap) if mode == FLOATING else
                     "All debt (model total debt) reprices by the same amount.",
                     "Full-year effect; hedges are ignored. EBITDA and capex do not change."],
    )
    return SensitivityRow(pdata.period, bp, mode, debt, extra, before_c, after_c, before_i, after_i, exp)
