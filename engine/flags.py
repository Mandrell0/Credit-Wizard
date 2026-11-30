"""Colour rules (BUILD_PLAN section 6).

- CREDIT FCCR uses CREDIT's own bands (Base: red < 1.50x, yellow < 2.00x;
  Downside: red < 1.25x, yellow < 1.75x).
- Every covenant ratio (indenture FCCR included) is red ONLY if it breaks the
  covenant, yellow if it is within 10% of the limit, green otherwise.
- Ratios that only grant a permission show "Available" / "Not available".
- A ratio that cannot be computed (divide by zero) is "n.a.", never 0.
"""

from __future__ import annotations

from typing import Optional

RED, YELLOW, GREEN, NA = "red", "yellow", "green", "n.a."
AVAILABLE, NOT_AVAILABLE = "Available", "Not available"

FCCR_BANDS = {
    # scenario kind: (red below, yellow below)
    "base": (1.50, 2.00),
    "downside": (1.25, 1.75),
}
NEAR_LIMIT = 0.10   # "within 10% of the limit" -> yellow


def _r(x: float) -> float:
    """Round away float noise (e.g. 2.0 * 1.1 = 2.2000000000000002) before comparing."""
    return round(x, 9)


def credit_fccr_color(value: Optional[float], scenario_kind: str) -> str:
    if value is None:
        return NA
    red_below, yellow_below = FCCR_BANDS[scenario_kind]
    if _r(value) < red_below:
        return RED
    if _r(value) < yellow_below:
        return YELLOW
    return GREEN


def breaches(value: float, limit: float, direction: str, strict: bool = False) -> bool:
    """True if the ratio breaks the covenant.
    direction 'min': ratio must be >= limit.  direction 'max': ratio must be <= limit
    (or < limit when the text says 'less than', strict=True)."""
    v, lim = _r(value), _r(limit)
    if direction == "min":
        return v < lim
    return v >= lim if strict else v > lim


def covenant_color(value: Optional[float], limit: float, direction: str, strict: bool = False) -> str:
    if value is None:
        return NA
    if breaches(value, limit, direction, strict):
        return RED
    if direction == "min" and _r(value) < _r(limit * (1 + NEAR_LIMIT)):
        return YELLOW
    if direction == "max" and _r(value) > _r(limit * (1 - NEAR_LIMIT)):
        return YELLOW
    return GREEN


def permission_status(value: Optional[float], limit: float, direction: str, strict: bool = False) -> str:
    """For tests that only unlock something (e.g. unlimited restricted payments)."""
    if value is None:
        return NA
    return NOT_AVAILABLE if breaches(value, limit, direction, strict) else AVAILABLE
