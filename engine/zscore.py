"""Altman Z-scores, following the CREDIT Altman Z-Score guide (CREDIT Altman Z Score.pdf).

Two formulas:
  Z"  (Z double prime) - non-manufacturers, private firms, developed and emerging market credits
      Z" = 3.25 + 6.56 X1 + 3.26 X2 + 6.72 X3 + 1.05 X4
      X1 = (current assets - current liabilities) / total assets
      X2 = retained earnings / total assets
      X3 = EBIT / total assets
      X4 = book value of equity / total liabilities
  Z   (original, 1968) - public manufacturing companies
      Z = 1.2 X1 + 1.4 X2 + 3.3 X3 + 0.6 X4 + 1.0 X5
      X4 = market value of equity / total liabilities, X5 = sales / total assets

Each score gets a zone (safe / grey / distress) and the S&P rating whose median
score (2022 column of the guide's tables) is closest.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .explain import Explanation, Source, money

Z_DOUBLE_PRIME = "z_double_prime"
Z_ORIGINAL = "z_original"
FORMULA_LABELS = {Z_DOUBLE_PRIME: 'Z"-score (non-manufacturers)', Z_ORIGINAL: "Z-score (public manufacturers)"}

GUIDE = "CREDIT Altman Z Score guide"
SOURCES = {
    Z_DOUBLE_PRIME: [Source(GUIDE, 3, 'Z"-Score Model', 'Z" = 3.25 + 6.56X1 + 3.26X2 + 6.72X3 + 1.05X4'),
                     Source(GUIDE, 4, 'US Bond Rating Equivalents Based on Z"-Score Model',
                            'find the corresponding rating from the Median 2022 column'),
                     Source(GUIDE, 7, "Zones", 'Safe: Above 5.85; Grey: 4.35 to 5.85; Distress: Below 4.35')],
    Z_ORIGINAL: [Source(GUIDE, 2, 'Altman Z-Score vs. Z"-Score', "Z = 1.2X1 + 1.4X2 + 3.3X3 + 0.6X4 + 1.0X5"),
                 Source(GUIDE, 5, "U.S. Non-Finance firms Z-Score by S&P Bond Rating: 1992-2022", "2022 (No.)"),
                 Source(GUIDE, 7, "Zones of Discrimination: Original Z-Score Model (1968)",
                        'Safe: Above 2.99; Grey: 1.81 to 2.99; Distress: Below 1.81')],
}

# Median 2022 scores by S&P rating (guide p.4 for Z", p.5 for Z).
RATING_MEDIANS = {
    Z_DOUBLE_PRIME: [("AAA/AA+", 7.86), ("AA/AA-", 7.20), ("A+", 6.84), ("A", 6.25), ("A-", 5.95),
                     ("BBB+", 5.50), ("BBB", 5.25), ("BBB-", 5.05), ("BB+", 4.65), ("BB", 4.30),
                     ("BB-", 4.05), ("B+", 3.80), ("B", 3.35), ("B-", 3.06), ("CCC+", 2.86),
                     ("CCC", 1.65), ("CCC-", 0.60), ("D", 0.20)],
    Z_ORIGINAL: [("AAA/AA", 6.32), ("A", 4.33), ("BBB", 3.63), ("BB", 3.13), ("B", 1.80),
                 ("CCC/CC", 0.43), ("D", -0.24)],
}
# (safe above, distress below)
ZONES = {Z_DOUBLE_PRIME: (5.85, 4.35), Z_ORIGINAL: (2.99, 1.81)}
SAFE, GREY, DISTRESS = "Safe", "Grey zone", "Distress"


def zone(score: float, formula: str) -> str:
    safe, distress = ZONES[formula]
    if score > safe:
        return SAFE
    if score < distress:
        return DISTRESS
    return GREY


def rating_for(score: float, formula: str) -> str:
    """The rating whose median score is closest to this score."""
    return min(RATING_MEDIANS[formula], key=lambda r: abs(r[1] - score))[0]


def rating_neighbours(score: float, formula: str) -> tuple:
    """(rating just above, its median, rating just below, its median); None where the score is off the scale."""
    meds = RATING_MEDIANS[formula]               # highest first
    above = [r for r in meds if r[1] >= score]
    below = [r for r in meds if r[1] < score]
    a = above[-1] if above else (None, None)
    b = below[0] if below else (None, None)
    return a[0], a[1], b[0], b[1]


def rating_position(score: float, formula: str) -> str:
    """Plain words: which two rating medians the score sits between."""
    a, av, b, bv = rating_neighbours(score, formula)
    if a is None:
        return f"Above the highest median ({b} {bv:.2f})."
    if b is None:
        return f"Below the lowest median ({a} {av:.2f})."
    return f"Between the {a} median ({av:.2f}) and the {b} median ({bv:.2f}); closest: {rating_for(score, formula)}."


ZONE_NOTE = ("The zone and the rating are two separate readings. The zones are Altman's cut-offs for the chance of "
             "distress; the rating is the S&P rating whose 2022 median score is closest. So a company can sit in "
             "the distress zone while its closest median is still a BB rating.")


@dataclass
class ZScore:
    period: str
    formula: str
    value: Optional[float]
    zone: str
    rating: str
    parts: dict = field(default_factory=dict)       # X1.. -> value
    inputs: dict = field(default_factory=dict)      # balance sheet inputs ($000)
    missing: list = field(default_factory=list)
    explanation: Optional[Explanation] = None


def _div(a, b):
    return None if a is None or not b else a / b


def z_score(model, period: str, formula: str = Z_DOUBLE_PRIME) -> ZScore:
    v = lambda k: model.lines.get(k, {}).get(period)
    ca, cl = model.current_assets(period), model.current_liabilities(period)
    ta, re_, ebit = v("total_assets"), v("retained_earnings"), v("ebit")
    tl, eq, sales = v("total_liabilities"), v("total_equity"), v("revenue")
    mve = model.market_cap
    inputs = {"Current assets": ca, "Current liabilities": cl, "Total assets": ta, "Retained earnings": re_,
              "EBIT": ebit, "Total liabilities": tl}
    if formula == Z_DOUBLE_PRIME:
        inputs["Book equity"] = eq
    else:
        inputs["Market value of equity (today)"] = mve
        inputs["Sales"] = sales
    missing = [k for k, x in inputs.items() if x is None]
    if missing or not ta or not tl:
        return ZScore(period, formula, None, "n.a.", "n.a.", {}, inputs, missing or ["Total assets / liabilities"],
                      Explanation(title=f"{FORMULA_LABELS[formula]}, {period}",
                                  steps=["n.a.: missing " + ", ".join(missing) + " in the model."]))
    x1, x2, x3 = (ca - cl) / ta, re_ / ta, ebit / ta
    if formula == Z_DOUBLE_PRIME:
        x4 = eq / tl
        parts = {"X1": x1, "X2": x2, "X3": x3, "X4": x4}
        value = 3.25 + 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4
        terms = (f"3.25 + 6.56 x {x1:.3f} + 3.26 x {x2:.3f} + 6.72 x {x3:.3f} + 1.05 x {x4:.3f}")
    else:
        x4, x5 = mve / tl, sales / ta
        parts = {"X1": x1, "X2": x2, "X3": x3, "X4": x4, "X5": x5}
        value = 1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * x4 + 1.0 * x5
        terms = f"1.2 x {x1:.3f} + 1.4 x {x2:.3f} + 3.3 x {x3:.3f} + 0.6 x {x4:.3f} + 1.0 x {x5:.3f}"
    z, rating = zone(value, formula), rating_for(value, formula)
    steps = [f"X1 = (current assets {money(ca)} - current liabilities {money(cl)}) / total assets {money(ta)} = {x1:.3f}",
             f"X2 = retained earnings {money(re_)} / total assets = {x2:.3f}",
             f"X3 = EBIT {money(ebit)} / total assets = {x3:.3f}"]
    if formula == Z_DOUBLE_PRIME:
        steps.append(f"X4 = book equity {money(eq)} / total liabilities {money(tl)} = {x4:.3f}")
    else:
        steps.append(f"X4 = market value of equity {money(mve)} / total liabilities {money(tl)} = {x4:.3f}")
        steps.append(f"X5 = sales {money(sales)} / total assets = {x5:.3f}")
    steps.append(f"Score = {terms} = {value:.2f} -> {z} zone. {rating_position(value, formula)}")
    assumptions = ["Current assets = cash + receivables + other current assets; current liabilities = payables "
                   "+ current debt + short-term operating leases + accrued expenses + deferred revenue + revolver "
                   "(each only if the model has the row)."]
    dr = next((r for r in getattr(model, "read", []) if r.key == "deferred_revenue" and r.row), None)
    if dr and "non" in dr.label.lower():
        assumptions.append(f"The model's '{dr.label.strip()}' row also holds the non-current part; all of it is "
                           "counted as current, so working capital (X1) may be slightly too low.")
    if formula == Z_ORIGINAL:
        assumptions.append("Market value of equity uses today's share price x shares outstanding for every year "
                           "(the model has no price history).")
    exp = Explanation(title=f"{FORMULA_LABELS[formula]}, {period}", inputs={k: money(x) for k, x in inputs.items()},
                      steps=steps, assumptions=assumptions, sources=list(SOURCES[formula]))
    return ZScore(period, formula, value, z, rating, parts, inputs, [], exp)


def z_scores(model, periods: list, formula: str = Z_DOUBLE_PRIME) -> dict:
    return {k: z_score(model, k, formula) for k in periods}
