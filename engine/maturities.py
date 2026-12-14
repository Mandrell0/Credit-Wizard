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
OTHER_DEBT = "Finance leases and other"
KINDS = (OUR_BOND, UNSECURED_BONDS, SECURED_BONDS, TERM_LOANS, OTHER_DEBT, REVOLVER_DRAWN, REVOLVER_UNDRAWN)
NO_DATE = "No set date"         # the last column: debt with no maturity date and no repayment schedule
# maroon family for bonds (our bond in gold), blue for loans, green for leases and other, greys for the revolver
COLOURS = {OUR_BOND: "#F2C230", UNSECURED_BONDS: "#C9879D", SECURED_BONDS: "#861F41", TERM_LOANS: "#3C6FB4",
           OTHER_DEBT: "#5E8C6A", REVOLVER_DRAWN: "#555B66", REVOLVER_UNDRAWN: "#C6CAD1"}


@dataclass
class Profile:
    years: list                                   # every year from the debt table's date to the last maturity,
                                                  # then NO_DATE if some debt has no date and no schedule
    amounts: dict                                 # kind -> [amount due each year] ($ thousands)
    items: dict = field(default_factory=dict)     # year -> ["Term Loan A $500mm", ...]
    undated: list = field(default_factory=list)   # debt with no maturity date and no schedule (the NO_DATE bar)
    as_of: Optional[object] = None
    notes: list = field(default_factory=list)     # how debt with a schedule was split across the years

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


def spread(i, first: int) -> dict:
    """Debt with a repayment schedule: its amount split across the years in the schedule's shares (years before
    the debt table's date go into its first year; the filing's one total for the years after its last listed year
    goes into the year after). The parts add up to the amount exactly."""
    sch = i.schedule
    w = {}
    for y, v in sch["years"].items():
        w[max(y, first)] = w.get(max(y, first), 0.0) + v
    if sch.get("after"):
        y = max(max(sch["years"], default=first), first) + 1
        w[y] = w.get(y, 0.0) + sch["after"]
    total = sum(w.values())
    if not total:
        return {}
    out, left = {}, i.principal
    ys = sorted(w)
    for y in ys[:-1]:
        out[y] = round(i.principal * w[y] / total)
        left -= out[y]
    out[ys[-1]] = left
    return out


def profile(cap) -> Optional[Profile]:
    """None when no debt has a maturity date or a repayment schedule."""
    dated = [i for i in cap.instruments if i.maturity_date and (i.principal or i.commitment)]
    first = cap.as_of.year
    spreads = {i.id: spread(i, first) for i in cap.instruments
               if not i.maturity_date and i.principal and i.schedule}
    spreads = {k: v for k, v in spreads.items() if v}
    if not dated and not spreads:
        return None
    ends = [i.maturity_date.year for i in dated] + [y for v in spreads.values() for y in v]
    start = min([first] + ends)
    years = list(range(start, max(ends) + 1))
    loose = [i for i in cap.instruments if not i.maturity_date and i.principal and i.id not in spreads]
    if loose:
        years.append(NO_DATE)
    amounts = {k: [0.0] * len(years) for k in KINDS}
    items = {y: [] for y in years}
    notes = []
    for i in cap.instruments:
        if i.id not in spreads:
            continue
        last = max(i.schedule["years"], default=first)
        for y, v in spreads[i.id].items():
            amounts[OTHER_DEBT][years.index(y)] += v
            items[y].append(f"{i.name} {money(v)}" + (f" (all years after {last})" if y > last else ""))
        src = i.schedule.get("source")
        where = f" ({src.document}, p.{src.page})" if src and src.page else ""
        notes.append(f"{i.name} ({money(i.principal)}) has no single maturity date: it is split across the years "
                     f"in the shares of the filing's repayment schedule{where}" +
                     (f", with the one total it gives for the years after {last} shown in {last + 1}"
                      if i.schedule.get("after") else "") + ".")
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
    for i in loose:
        amounts[OTHER_DEBT][-1] += i.principal
        items[NO_DATE].append(f"{i.name} {money(i.principal)}")
    undated = [f"{i.name} {money(i.principal)}" for i in loose]
    return Profile(years, amounts, items, undated, cap.as_of, notes)
