"""Issuer EBITDA vs CREDIT EBITDA, and a SUGGESTED Adjusted EBITDA.

Rules (BUILD_PLAN section 4):
- Historical and LTM years: compare the issuer's EBITDA (reported EBITDA plus the
  issuer's own add-backs) with CREDIT's Adjusted EBITDA from the 'Adjusted EBITDA' tab.
- Projected years: only the model's own Adj. EBITDA and reported EBITDA.
- The engine never applies its suggested percentages on its own. It shows them
  next to the team's, and the user chooses which EBITDA to use.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .explain import Explanation, money, pct
from .model_loader import TeamModel

# The EBITDA choices a user can make.
CREDIT = "credit"          # the team model's Adj. EBITDA (what the Output tab uses)
SUGGESTED = "suggested"    # reported EBITDA + add-backs at the engine's suggested %
REPORTED = "reported"      # plain reported EBITDA, no add-backs
ISSUER = "issuer"          # the company's own Adjusted EBITDA
BASIS_LABELS = {
    CREDIT: "Your Adj. EBITDA (your model)",
    SUGGESTED: "Suggested Adj. EBITDA",
    REPORTED: "Reported EBITDA",
    ISSUER: "Issuer Adj. EBITDA",
}


@dataclass
class AddbackSuggestion:
    name: str
    amount: Optional[float]          # amount in the period being adjusted (LTM)
    team_pct: Optional[float]
    team_value: Optional[float]
    suggested_pct: float
    suggested_value: float
    difference: float                # suggested - team
    reason: str


@dataclass
class EbitdaComparison:
    period: str
    reported: Optional[float]
    issuer: Optional[float]
    credit: Optional[float]
    suggested: Optional[float]
    items: list = field(default_factory=list)
    explanation: Optional[Explanation] = None

    @property
    def difference_suggested_vs_credit(self) -> Optional[float]:
        if self.suggested is None or self.credit is None:
            return None
        return self.suggested - self.credit


# ------------------------------------------------------- suggestion rules

def _nonzero_years(item, fiscal_keys) -> int:
    return sum(1 for k in fiscal_keys if (item.amounts.get(k) or 0) != 0)


def suggest(item, fiscal_keys) -> tuple:
    """Return (suggested %, one-line reason) for one add-back line.

    `fiscal_keys` are the full fiscal years on the tab (not LTM, which overlaps
    the latest year). An item is 'recurring' if it shows up in two or more of them.
    """
    n = " ".join(item.name.lower().split())
    recurring = _nonzero_years(item, fiscal_keys) >= 2
    amount = item.amounts.get("LTM")

    if "rounding" in n:
        return 1.0, "Reconciliation rounding; keep as reported."
    if not amount:
        return 1.0, "No amount in this period, so the % has no effect."
    if amount < 0 or "gain" in n:
        return 1.0, "Gains are not operating earnings, so they are subtracted in full."
    if "extinguishment" in n:
        return 0.0, "Financing cost that sits below operating profit, so it is not in EBITDA to begin with; adding it back would double count."
    if "other income" in n or "pension" in n:
        return 0.0, "Non-operating income outside EBITDA; not a cost to add back."
    is_comp = any(w in n for w in ("stock-based", "stock based", "sbc", "equity award", "non-cash equity", "share-based"))
    if is_comp:
        if recurring:
            return 0.0, "Recurring non-cash compensation is a real cost of running the business."
        return 1.0, "One-time equity awards tied to a specific event; revisit if it shows up again next year."
    if any(w in n for w in ("restructuring", "severance", "transaction", "integration", "acquisition")):
        if recurring:
            return 0.5, "Shows up every year, so treat half as a normal cost of doing business."
        return 1.0, "Appears only once in the years shown; a real one-off."
    if re.search(r"impairment|write-?(down|off)", n) and not re.search(r"restructuring|inventor|receivable", n):
        return 1.0, "A write-down of an asset's book value: no cash leaves the company, so all of it is added back."
    if any(w in n for w in ("environmental", "legal", "litigation", "settlement", "impairment")):
        if recurring:
            return 0.5, "Recurs across years; only half is treated as one-off."
        return 1.0, "A one-off matter that does not appear in other years."
    return 0.0, "No rule matched this add-back; not applied until someone reviews it."


def build_comparison(model: TeamModel, period: str) -> EbitdaComparison:
    """EBITDA comparison for one historical / LTM period, or a projected one."""
    reported = model.value("ebitda", period)
    p = model.period(period)

    if p.is_projected or model.adj_tab is None or period not in model.adj_tab.reported:
        credit = model.value("adj_ebitda", period)
        why = ("Projected year: only your model's own figures are used. No issuer Covenant EBITDA is "
               "projected, and no suggested % is applied." if p.is_projected else
               "The 'Adjusted EBITDA' tab has no column for this year, so only the model's own figures are used.")
        exp = Explanation(
            title=f"EBITDA for {period}",
            inputs={"Reported EBITDA": money(reported), "Model Adj. EBITDA": money(credit)},
            steps=[why],
        )
        return EbitdaComparison(period, reported, None, credit, None, [], exp)

    tab = model.adj_tab
    fiscal_keys = [k for k in tab.reported if k.endswith("A")]
    reported = tab.reported.get(period, reported)
    issuer = tab.issuer_reported.get(period)
    credit = tab.credit_total if tab.credit_period == period else model.value("adj_ebitda", period)

    items, suggested_total = [], reported or 0.0
    for it in tab.items:
        amount = it.amounts.get(period)
        s_pct, reason = suggest(it, fiscal_keys)
        team_pct = it.team_pct if tab.credit_period == period else 1.0
        team_value = (amount or 0.0) * (team_pct if team_pct is not None else 0.0)
        s_val = (amount or 0.0) * s_pct
        suggested_total += s_val
        items.append(AddbackSuggestion(it.name, amount, team_pct, team_value, s_pct, s_val,
                                       s_val - team_value, reason))

    steps = [f"Start from reported EBITDA: {money(reported)}."]
    steps += [f"{i.name}: {money(i.amount)} x {pct(i.suggested_pct, 0)} = {money(i.suggested_value)} "
              f"(yours: {pct(i.team_pct, 0)}). {i.reason}" for i in items if i.amount]
    steps.append(f"Suggested Adj. EBITDA = {money(suggested_total)} vs. yours {money(credit)} "
                 f"(difference {money(suggested_total - (credit or 0))}).")
    if issuer is not None:
        steps.append(f"The issuer's own Adj. EBITDA is {money(issuer)}, {money(issuer - (credit or 0))} above yours.")
    exp = Explanation(
        title=f"EBITDA comparison and suggested add-backs, {period}",
        inputs={"Reported EBITDA": money(reported), "Issuer Adj. EBITDA": money(issuer),
                "Your Adj. EBITDA": money(credit)},
        steps=steps,
        assumptions=["An add-back is 'recurring' if it appears in two or more full fiscal years on the tab.",
                     "Suggested % are only applied if you choose 'Suggested Adj. EBITDA'."],
    )
    return EbitdaComparison(period, reported, issuer, credit, suggested_total, items, exp)


def ebitda_by_basis(model: TeamModel, comparisons: dict, period: str) -> dict:
    """All EBITDA numbers available for a period, keyed by basis."""
    c = comparisons[period]
    out = {CREDIT: c.credit, REPORTED: c.reported}
    if c.suggested is not None:
        out[SUGGESTED] = c.suggested
    if c.issuer is not None:
        out[ISSUER] = c.issuer
    return out


def chosen_ebitda(model: TeamModel, comparisons: dict, period: str, choice: str) -> tuple:
    """(value, basis actually used, note). Falls back to CREDIT where the choice does not exist."""
    options = ebitda_by_basis(model, comparisons, period)
    if choice in options and options[choice] is not None:
        return options[choice], choice, ""
    note = (f"{BASIS_LABELS.get(choice, choice)} is not available for {period}; "
            f"used {BASIS_LABELS[CREDIT]} instead.")
    return options[CREDIT], CREDIT, note
