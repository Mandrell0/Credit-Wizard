"""Refinancing estimate for the next large maturity, and the general new-debt rate builder.

Next large maturity estimate (BUILD_PLAN section 10; the rate used is chosen in rate_options: the market yield for
the company's rating comes before this loan-based estimate):
  low  = rate on the company's most recent secured borrowing (term loan B)
  high = today's coupon on the maturing debt, or the estimate when that is higher
  mid  = low + a premium for a fixed-rate bond over a term loan. It is not capped at today's coupon: debt issued when
         rates were low (Organon's 4.125% notes) costs more to replace.
  With no newer loan to price from, today's coupon is used, and shown as the low end.
A Bloomberg yield to worst, if the user enters one, overrides the estimate.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Optional

from .explain import Explanation, money, pct
from .terms import CapitalStructure, Instrument

FIXED_OVER_FLOATING_PREMIUM = 0.0040   # default; editable
LARGE_SHARE = 0.10                     # "large" = at least 10% of total debt


def next_large_maturity(cap: CapitalStructure, after: Optional[dt.date] = None) -> Optional[Instrument]:
    after = after or cap.as_of
    candidates = [i for i in cap.instruments
                  if i.maturity_date and i.maturity_date > after and not i.is_revolver
                  and i.principal >= LARGE_SHARE * cap.total_debt]
    return min(candidates, key=lambda i: i.maturity_date) if candidates else None


@dataclass
class RefinancingEstimate:
    instrument: Instrument
    low: float
    high: float
    estimate: float
    used_rate: float
    used_source: str
    current_interest: float
    new_interest: float
    change: float
    explanation: Explanation


DEFAULT_TERM = 7                       # years, for a new bond when the maturing debt's original term is unknown


@dataclass
class RateOption:
    """One way to set the new rate (Addendum 3 j), in the order the app prefers them."""
    key: str                  # bloomberg / spread / rating / loan
    label: str
    rate: Optional[float]     # None: not available (why says so)
    how: str
    source: str
    short: str = ""           # one line for the table (how is the full working)
    check: bool = False       # shown for comparison only, never used on its own


def _years(a: dt.date, b: dt.date) -> float:
    return (b - a).days / 365.25


def rate_options(cap: CapitalStructure, rates, today: dt.date, target: Optional[Instrument] = None,
                 bloomberg_ytw: Optional[float] = None, rating: str = "",
                 premium: float = FIXED_OVER_FLOATING_PREMIUM) -> list:
    """Every way to set the refinancing rate. Used, best first:
    1. Bloomberg yield to worst, if typed in;
    2. the market yield for the company's rating today (ICE BofA index): what a new bond would cost in today's market
       (conservative for secured debt, which usually prices a little lower);
    3. the company's newest secured loan rate plus a fixed-rate premium, when there is no rating or index yield (a
       term loan's rate plus 40bp can make refinancing look cheaper than the bond market would be).
    Shown as a check only:
    4. the company's spread at issue on today's rates: each fixed-rate bond's coupon less the Treasury yield for its
       term on the day it was issued, averaged by amount (bonds ranking like the maturing debt first), added to today's
       Treasury yield for the new bond's term. Spreads at issue can be years old, so this is a check, not the rate."""
    from .rates import INDEX_NAME, grade_of
    target = target or next_large_maturity(cap)
    out = [RateOption("bloomberg", "Bloomberg yield to worst", bloomberg_ytw,
                      "Typed in from Bloomberg YAS." if bloomberg_ytw else "Not typed in (the box below).",
                      "Bloomberg (you)", "Typed in" if bloomberg_ytw else "Not typed in")]
    est = _loan_estimate(cap, target, premium)
    if est:
        low, latest = est
        rate = low + premium if target.rate_type == "fixed" and latest else low
        name = latest.name if latest else "The maturing debt"
        if latest and latest.rate_type == "fixed":               # a newer secured bond: its own coupon
            low, premium, rate = latest.rate, 0.0, latest.rate
        why = "its newest secured loan" if latest else "no newer loan, so the maturing debt's own rate"
        if latest and target.rate_type == "fixed":
            label, how = ("Newest loan rate + a fixed-rate premium", f" + {premium * 10000:.0f}bp for a fixed-rate bond.") \
                if premium else ("Newest secured bond's coupon", ".")
            why = why if premium else "its newest secured borrowing"
            short = f"{name} {pct(low, 2)} + {premium * 10000:.0f}bp"
        elif latest:
            label, how, short = "Newest loan rate", ".", f"{name} {pct(low, 2)}"
        else:
            label, short = "Today's coupon (no newer loan)", f"{name} {pct(low, 2)}"
            how = ". Treat it as the low end: type the bond's yield to worst or your own rate for a better one."
        out.append(RateOption("loan", label, rate, f"{name} {pct(low, 2)} ({why}){how}", f"Debt table ({name})", short))
    term = DEFAULT_TERM
    if target is not None and target.issue_date and target.maturity_date:
        term = max(1, round(_years(target.issue_date, target.maturity_date)))
    bonds = [i for i in cap.instruments if i.rate_type == "fixed" and i.rate and i.issue_date and i.maturity_date
             and not i.is_revolver and i.issue_date < i.maturity_date]
    if target is not None and target.secured is not None:
        same = [i for i in bonds if i.secured == target.secured]
        mixed = bool(bonds) and not same
        bonds = same or bonds
    else:
        mixed = False
    spreads, used = [], []
    for i in bonds:
        t = rates.treasury_yield(i.issue_date, _years(i.issue_date, i.maturity_date)) if rates else None
        if t:
            spreads.append((i.principal or 1.0, i.rate - t[0]))
            used.append(f"{i.name}: {pct(i.rate, 3)} − {pct(t[0], 2)} Treasury on {i.issue_date:%b %d, %Y} = "
                        f"{(i.rate - t[0]) * 10000:.0f}bp")
    now = rates.treasury_yield(today, term) if rates else None
    if spreads and now:
        spread = sum(w * x for w, x in spreads) / sum(w for w, _ in spreads)
        how = (f"Today's {term}-year Treasury {pct(now[0], 2)} + the company's spread at issue "
               f"{spread * 10000:.0f}bp ({'; '.join(used)}{'; averaged by amount' if len(used) > 1 else ''}).")
        if mixed:
            how += (f" No {'secured' if target.secured else 'unsecured'} bond has an issue date, so the spread comes "
                    "from bonds ranking differently from the maturing debt.")
        how += " A check only: the spread is as old as the bond."
        out.append(RateOption("spread", "Check: spread at issue on today's Treasury", now[0] + spread, how,
                              f"US Treasury yield curve, {now[1]}",
                              f"{term}-year Treasury {pct(now[0], 2)} + spread at issue {spread * 10000:.0f}bp",
                              check=True))
    else:
        why = ("no fixed-rate bond in the debt table has an issue date (type it in the Issued column)" if not bonds
               else "the Treasury yields could not be reached and none are saved")
        out.append(RateOption("spread", "Check: spread at issue on today's Treasury", None,
                              f"Not available: {why}.", "US Treasury yield curve",
                              "No bond with an issue date" if not bonds else "Rates not reachable", check=True))
    grade = grade_of(rating)
    got = rates.index_yield(grade, today) if rates and grade else None
    if got:
        out.append(RateOption("rating", f"Market yield for a {grade} rating", got[0],
                              f"{INDEX_NAME[grade]}, effective yield on {got[1]} (the company's rating is {rating}): "
                              "what a new bond would cost today. Conservative for secured debt, which usually prices "
                              "a little lower.",
                              f"ICE BofA via FRED, {got[1]}", f"{grade} index yield (S&P rating {rating})"))
    else:
        why = ("no S&P rating entered" if not grade else
               f"the {grade} index yield could not be reached and none is saved")
        out.append(RateOption("rating", "Market yield for the company's rating", None,
                              f"Not available: {why}.", "ICE BofA via FRED",
                              "No S&P rating entered" if not grade else "Not reachable"))
    order = ["bloomberg", "rating", "loan", "spread"]
    return sorted(out, key=lambda o: order.index(o.key))


def choose(options: list, own: Optional[float] = None) -> tuple:
    """(rate, label) used: your own rate if typed, else the first available option."""
    if own:
        return own, "Your own rate"
    for o in options:
        if o.rate is not None and not o.check:
            return o.rate, o.label
    return None, ""


def _year_of(i: Instrument) -> float:
    """When it was borrowed: its issue date, or the year its name starts with ("2025 Term Loan B1"). 0: not known."""
    if i.issue_date:
        return i.issue_date.year + (i.issue_date.timetuple().tm_yday - 1) / 366
    m = re.match(r"(20\d\d) (?!to\b)", i.name) or re.search(r"\bissued (?:in )?(20\d\d)\b", i.name, re.I)
    return float(m.group(1)) if m else 0.0


def _newest_secured(cap: CapitalStructure, target: Optional[Instrument]) -> Optional[Instrument]:
    """The company's latest secured borrowing: the newest loan, or a secured bond issued after it (then its coupon is
    already a fixed rate). With no dates to go by, the first secured loan in the table."""
    loans = [i for i in cap.instruments if i.secured and i.rate_type == "floating" and i.rate and not i.is_revolver] or \
        [i for i in cap.instruments if i.secured and i.rate_type == "floating" and i.rate]
    loan = max(loans, key=_year_of) if loans else None          # (max keeps the first of equals)
    bonds = [i for i in cap.instruments if i.secured and i.rate_type == "fixed" and i.rate and i.issue_date and
             i is not target]
    bond = max(bonds, key=_year_of) if bonds else None
    if bond and (loan is None or 0 < _year_of(loan) < _year_of(bond)):
        return bond
    return loan


def _newest_unsecured(cap: CapitalStructure, target: Optional[Instrument]) -> Optional[Instrument]:
    """For an unsecured bond of a company with no secured loan to price from: its newest unsecured bond by issue date,
    else the longest of ten years or less, when it costs more than the maturing one (Match Group: 6.125% notes due 2033
    against 5.00% due 2027). Without dates a lower coupon may just be an older bond's, so it isn't used."""
    if target is None or target.secured or not target.maturity_date:
        return None
    bonds = [i for i in cap.instruments if i is not target and not i.secured and i.rate_type == "fixed" and i.rate and
             i.maturity_date and i.maturity_date > target.maturity_date and
             not re.search(r"convert|exchang", i.name, re.I)]
    dated = [i for i in bonds if _year_of(i)]
    if dated:
        return max(dated, key=_year_of)
    last = max((i for i in bonds if (i.maturity_date - target.maturity_date).days <= 3653),
               key=lambda i: i.maturity_date, default=None)
    return last if last and target.rate and last.rate > target.rate else None


def _loan_estimate(cap: CapitalStructure, target: Optional[Instrument], premium: float):
    if target is None or target.rate is None:
        return None
    latest = next((i for i in cap.instruments if i.is_latest_secured_borrowing and i.rate is not None), None)
    if latest is None:
        latest = _newest_secured(cap, target) or _newest_unsecured(cap, target)
    if latest is not None and latest.rate_type == "fixed":       # a bond's coupon is a fixed rate already
        return latest.rate - premium, latest
    return (latest.rate if latest else target.rate), latest


def refinancing_estimate(cap: CapitalStructure, target: Optional[Instrument] = None,
                         premium: float = FIXED_OVER_FLOATING_PREMIUM,
                         bloomberg_ytw: Optional[float] = None, rate: Optional[float] = None,
                         rate_source: str = "") -> Optional[RefinancingEstimate]:
    """rate / rate_source: the rate chosen in the Refinancing section (rate_options + choose); it replaces the
    estimate. bloomberg_ytw does the same (kept for older callers)."""
    if rate is None and bloomberg_ytw:
        rate, rate_source = bloomberg_ytw, "Bloomberg yield to worst (entered by user)"
    target = target or next_large_maturity(cap)
    if target is None or target.rate is None:      # no coupon on the maturing debt: nothing to compare with
        return None
    latest = next((i for i in cap.instruments if i.is_latest_secured_borrowing and i.rate is not None), None)
    if latest is None:
        latest = _newest_secured(cap, target) or _newest_unsecured(cap, target)
    low = latest.rate if latest else target.rate
    if latest is not None and latest.rate_type == "fixed":
        premium = 0.0
    estimate = low + premium if target.rate_type == "fixed" and latest else low
    high = max(target.rate, estimate)
    used, used_src = (rate, rate_source or "chosen rate") if rate else (estimate, "engine estimate")
    current = target.principal * target.rate
    new = target.principal * used
    steps = [
        f"Target: {target.name}, {money(target.principal)} due "
        f"{target.maturity_date.strftime('%Y' if getattr(target, 'maturity_year_only', False) else '%b %d, %Y')} "
        f"(the next maturity of at least {pct(LARGE_SHARE, 0)} of total debt).",
        f"Low end {pct(low, 2)}: {latest.name if latest else 'n.a.'} rate, the most recent "
        f"{'unsecured bond' if latest and not latest.secured else 'secured borrowing'}.",
        f"High end {pct(high, 2)}: " + ("today's coupon." if high == target.rate else
                                        f"the estimate, above today's coupon of {pct(target.rate, 2)}."),
        f"Estimate {pct(estimate, 2)} = " + (
            f"low end + {pct(premium, 2)} premium for a fixed-rate bond over a term loan."
            if target.rate_type == "fixed" and latest else
            "the loan's rate." if latest else "today's coupon, as there is no newer loan to price from: the low end."),
    ]
    if rate:
        steps.append(f"{used_src} {pct(rate, 2)} replaces the estimate.")
    steps.append(f"Interest: {money(target.principal)} x {pct(used, 2)} = {money(new)} a year vs. {money(current)} "
                 f"today -> {'saves' if new < current else 'adds'} {money(abs(new - current))} a year.")
    exp = Explanation(
        title=f"Refinancing estimate: {target.name}",
        inputs={"Principal": money(target.principal), "Current coupon": pct(target.rate, 2),
                "Range": f"{pct(low, 2)} - {pct(high, 2)}"},
        steps=steps,
        assumptions=["Same size and secured status; fees and call premiums ignored.",
                     "The fixed-over-floating premium is a judgement and can be changed."],
        sources=[target.source] + ([latest.source] if latest else []),
        is_estimate=True,
    )
    return RefinancingEstimate(target, low, high, estimate, used, used_src, current, new, new - current, exp)


@dataclass
class NewDebtRate:
    kind: str
    rate: float
    built_from: str


def new_debt_rates(cap: CapitalStructure, sofr: float, market_adjustment: float = 0.0,
                   leverage_spread: float = 0.0) -> dict:
    """How each new-debt rate is built.
    - floating secured: SOFR (user enters) + margin from the loan's pricing grid
    - fixed notes: coupon on the most similar existing bond + market adjustment
    - optional extra spread if leverage is now materially higher than at issue."""
    rates = {}
    for i in cap.instruments:
        if i.rate_type == "floating" and i.sofr_margin is not None and sofr is not None:
            r = sofr + i.sofr_margin + leverage_spread
            rates[f"secured_floating_{i.id}"] = NewDebtRate(
                f"Secured floating (like {i.name})", r,
                f"SOFR {pct(sofr, 2)} + {i.name} margin {pct(i.sofr_margin, 2)}"
                + (f" + leverage spread {pct(leverage_spread, 2)}" if leverage_spread else "") + f" = {pct(r, 2)}")
    unsecured = [i for i in cap.instruments if not i.secured and i.rate_type == "fixed" and i.rate]
    if unsecured:
        comp = next((i for i in unsecured if i.is_our_bond), unsecured[0])
        r = comp.rate + market_adjustment + leverage_spread
        rates["unsecured_fixed"] = NewDebtRate(
            "Unsecured fixed-rate notes", r,
            f"{comp.name} coupon {pct(comp.rate, 3)} + market adjustment {pct(market_adjustment, 2)}"
            + (f" + leverage spread {pct(leverage_spread, 2)}" if leverage_spread else "") + f" = {pct(r, 3)}")
    secured_fixed = [i for i in cap.instruments if i.secured and i.rate_type == "fixed" and i.rate]
    if secured_fixed:
        comp = secured_fixed[0]
        r = comp.rate + market_adjustment + leverage_spread
        rates["secured_fixed"] = NewDebtRate(
            "Secured fixed-rate notes", r,
            f"{comp.name} coupon {pct(comp.rate, 2)} + market adjustment {pct(market_adjustment, 2)} = {pct(r, 2)}")
    return rates
