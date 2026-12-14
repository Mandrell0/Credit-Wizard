"""Debt maturity profile: how much debt comes due each year, by kind of debt, with the revolver's full commitment
(drawn and undrawn) in the year it matures. The same view as a debt distribution screen (Bloomberg DDIS), drawn
from the debt table, so it follows any change made there.

Amounts are in $ thousands, like the rest of the capital structure."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .explain import money

SECURED_BONDS, UNSECURED_BONDS, OUR_BOND = "Secured bonds", "Unsecured bonds", "Our bond"
TERM_LOANS, REVOLVER_DRAWN, REVOLVER_UNDRAWN = "Term loans", "Revolver (drawn)", "Revolver (undrawn)"
KINDS = (OUR_BOND, UNSECURED_BONDS, SECURED_BONDS, TERM_LOANS, REVOLVER_DRAWN, REVOLVER_UNDRAWN)
# maroon family for bonds (our bond in gold), blue for loans, greys for the revolver
COLOURS = {OUR_BOND: "#F2C230", UNSECURED_BONDS: "#C9879D", SECURED_BONDS: "#861F41", TERM_LOANS: "#3C6FB4",
           REVOLVER_DRAWN: "#555B66", REVOLVER_UNDRAWN: "#C6CAD1"}


@dataclass
class Profile:
    years: list                                   # every year from the debt table's date to the last maturity
    amounts: dict                                 # kind -> [amount due each year] ($ thousands)
    items: dict = field(default_factory=dict)     # year -> ["Term Loan A $500mm", ...]
    undated: list = field(default_factory=list)   # debt with no maturity date (not on the chart)
    as_of: Optional[object] = None

    @property
    def kinds(self) -> list:
        """The kinds that have any amount, in drawing order."""
        return [k for k in KINDS if any(self.amounts.get(k, []))]

    def total(self, year: int) -> float:
        j = self.years.index(year)
        return sum(v[j] for k, v in self.amounts.items() if k != REVOLVER_UNDRAWN)

    def chart(self) -> dict:
        """For the slide deck: stacked bars in $mm, one series per kind."""
        return {"kind": "stacked", "categories": [str(y) for y in self.years],
                "series": [(k, [round(v / 1000.0, 1) for v in self.amounts[k]]) for k in self.kinds],
                "colours": [COLOURS[k] for k in self.kinds], "unit": "$mm"}


def kind_of(i) -> str:
    if getattr(i, "is_revolver", False):
        return REVOLVER_DRAWN
    if getattr(i, "is_our_bond", False):
        return OUR_BOND
    name = (i.name or "").lower()
    if "term loan" in name or "loan" in name or (i.rate_type == "floating" and "note" not in name):
        return TERM_LOANS
    return SECURED_BONDS if i.secured else UNSECURED_BONDS


def profile(cap) -> Optional[Profile]:
    """None when no debt has a maturity date."""
    dated = [i for i in cap.instruments if i.maturity_date and (i.principal or i.commitment)]
    if not dated:
        return None
    start = min([cap.as_of.year] + [i.maturity_date.year for i in dated])
    years = list(range(start, max(i.maturity_date.year for i in dated) + 1))
    amounts = {k: [0.0] * len(years) for k in KINDS}
    items = {y: [] for y in years}
    for i in dated:
        j = years.index(i.maturity_date.year)
        k = kind_of(i)
        drawn = i.principal or 0.0
        amounts[k][j] += drawn
        if k == REVOLVER_DRAWN:
            undrawn = max(0.0, (i.commitment or 0.0) - drawn)
            amounts[REVOLVER_UNDRAWN][j] += undrawn
            items[i.maturity_date.year].append(
                f"{i.name} {money(i.commitment or drawn)} commitment ({money(drawn)} drawn)")
        else:
            items[i.maturity_date.year].append(f"{i.name} {money(drawn)}")
    undated = [f"{i.name} {money(i.principal)}" for i in cap.instruments
               if not i.maturity_date and i.principal]
    return Profile(years, amounts, items, undated, cap.as_of)
