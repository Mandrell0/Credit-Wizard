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
    source: str = ""                 # where the rule comes from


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
# Where each rule comes from. The papers say what to accept, doubt or reject; none prints a % for each
# add-back, so the 50% for a repeated cost is this app's own middle ground.

MOODYS = 'Moody\'s, "EBITDA: Used and Abused" (2014), p.5'
SEC = "SEC staff, Non-GAAP Financial Measures, Question 102.03"
SEC_GAINS = "SEC staff, Non-GAAP Financial Measures, Question 100.03"
FTI = 'FTI Consulting, "Adjusted EBITDA Is in the Eye of the Beholder" (2023)'
OWN = "This app's own rule"
HALF = f"{SEC} (the two-year test); {MOODYS}. The 50% is this app's own middle ground"

WINDOW = 2              # years before or after: a similar cost this close means it is not a one-off
HIGH_SHARE = 0.25       # add-backs above this share of Adj. EBITDA get a warning
HIGH_SHARE_WHY = ("The 25% line is a judgment. It is the cap on total projected add-backs in a loan agreement shown in "
                  "the Federal Reserve Bank of St. Louis study of EBITDA add-backs (2021), p.53-55.")

# The type of a cost, so that a new name for the same kind of cost does not make it look like a first time.
KINDS = [
    ("environmental", r"environmental"),
    ("legal", r"legal|litigation|settlement"),
    ("restructuring", r"restructuring|severance"),
    ("deal", r"transaction|integration|acquisition"),
]
COMP = r"stock-based|stock based|\bsbc\b|equity award|non-cash equity|share-based"
FUTURE = r"synerg|cost[- ]savings?|run[- ]rate"
SALE_LOSS = r"\bloss(es)?\b.*\b(sales?|disposals?|dispositions?|divestitures?)\b"      # a loss on selling an asset
NOT_ASSET = r"inventor|receivable|securiti[sz]ation|discontinued"      # not the sale of a long-lived asset
SPENT = r"costs? to achieve|integration|restructuring|severance"      # money already spent, not a hoped-for saving


def kind(name: str) -> str:
    """The type of cost an add-back is; its own name when it is none of the known types."""
    n = " ".join(name.lower().split())
    if re.search(COMP, n):
        return "event equity" if re.search(r"restructuring|severance|transaction|acquisition", n) else "stock pay"
    return next((k for k, words in KINDS if re.search(words, n)), n)


def _year(key: str) -> Optional[int]:
    m = re.match(r"(\d{4})A$", str(key))
    return int(m.group(1)) if m else None


def similar_years(item, items, fiscal_keys, period: str) -> list:
    """The OTHER fiscal years within two years of `period` that carry the same type of cost (on any line).
    The last twelve months overlap the latest fiscal year, so that year is not counted as another one."""
    years = {k: _year(k) for k in fiscal_keys if _year(k)}
    here = years.get(period) or max(years.values(), default=None)
    if here is None:
        return []
    same = [i for i in items if kind(i.name) == kind(item.name)]
    return [k for k, y in sorted(years.items(), key=lambda x: x[1])
            if y != here and abs(y - here) <= WINDOW and any((i.amounts.get(k) or 0) > 0 for i in same)]


def rule(item, items, fiscal_keys, period: str = "LTM") -> tuple:
    """(suggested %, one-line reason, source) for one add-back line in one period.
    `fiscal_keys` are the full fiscal years on the tab; `items` are all its add-back lines."""
    n = " ".join(item.name.lower().split())
    amount = item.amounts.get(period)
    others = similar_years(item, items, fiscal_keys, period)
    also = " and ".join(k.rstrip("A") for k in others)

    if "rounding" in n:
        return 1.0, "Reconciliation rounding; keep as reported.", OWN
    if not amount:
        return 1.0, "No amount in this period, so the % has no effect.", OWN
    if amount > 0 and re.search(SALE_LOSS, n) and not re.search(NOT_ASSET, n):
        return 1.0, "A loss on selling an asset is not part of running the business, so all of it is added back.", MOODYS
    if amount < 0 or "gain" in n:
        return 1.0, "Gains are not operating earnings, so they are subtracted in full.", f"{SEC_GAINS}; {MOODYS}"
    if "extinguishment" in n:
        return 0.0, ("Financing cost that sits below operating profit, so it is not in EBITDA to begin with; adding it "
                     "back would double count."), OWN
    if "other income" in n or "pension" in n:
        return 0.0, "Non-operating income outside EBITDA; not a cost to add back.", OWN
    if re.search(FUTURE, n) and not re.search(SPENT, n):
        return 0.0, "A saving the company hopes for, not one it has earned; it may never fully arrive.", MOODYS
    if kind(n) in ("stock pay", "event equity"):
        if others:
            return 0.0, "Recurring non-cash compensation is a real cost of running the business.", FTI
        return 1.0, "One-time equity awards tied to a specific event; revisit if it shows up again next year.", OWN
    if re.search(r"inventor|receivable", n) and re.search(r"impairment|write-?\s?(down|off)|reserve", n):
        return 0.0, "Unsold stock and unpaid bills are normal costs of doing business.", OWN
    if re.search(r"impairment|write-?(down|off)", n) and "restructuring" not in n:
        return 1.0, ("A write-down of an asset's book value: no cash leaves the company, so all of it is added "
                     "back."), f"{MOODYS}; {FTI}"
    if kind(n) in [k for k, _ in KINDS]:
        if others:
            return 0.5, f"A similar cost also hit {also}, so only half is treated as one-off.", HALF
        return 1.0, "No similar cost within two years, so it is treated as a real one-off.", SEC
    return 0.0, "No rule matched this add-back; not applied until someone reviews it.", OWN


def suggest(item, fiscal_keys, items=None, period: str = "LTM") -> tuple:
    """(suggested %, one-line reason) for one add-back line."""
    return rule(item, items or [item], fiscal_keys, period)[:2]


def addback_share(adjusted: Optional[float], reported: Optional[float]) -> Optional[float]:
    """Net add-backs as a share of Adjusted EBITDA; None when there is no positive Adjusted EBITDA."""
    if adjusted is None or reported is None or adjusted <= 0:
        return None
    return (adjusted - reported) / adjusted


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
        s_pct, reason, source = rule(it, tab.items, fiscal_keys, period)
        team_pct = it.team_pct if tab.credit_period == period else 1.0
        team_value = (amount or 0.0) * (team_pct if team_pct is not None else 0.0)
        s_val = (amount or 0.0) * s_pct
        suggested_total += s_val
        items.append(AddbackSuggestion(it.name, amount, team_pct, team_value, s_pct, s_val,
                                       s_val - team_value, reason, source))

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
        assumptions=["A cost is 'repeated' if the same type of cost also shows up in another fiscal year within two years.",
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
