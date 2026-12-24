"""Everything the analysts' forecasts can tell us, from the one saved Alpha Vantage reply (EARNINGS_ESTIMATES):
the revenue consensus with its range, growth, how much analysts disagree, and the coming quarters. No extra requests.

Every number is the source's or worked out from it here; nothing is written for one company."""

from dataclasses import dataclass
from typing import Optional

YEAR, QUARTER = "fiscal year", "fiscal quarter"
WIDE = 0.15                               # a high-to-low range above 15% of the average: analysts disagree


def _f(v) -> Optional[float]:
    try:
        return None if v in (None, "", "None") else float(v)
    except (TypeError, ValueError):
        return None


def _mm(v) -> Optional[float]:
    v = _f(v)
    return v / 1e6 if v else None


@dataclass
class Estimate:
    date: str                                # the period's end, e.g. "2027-12-31"
    horizon: str                             # YEAR or QUARTER
    revenue: Optional[float] = None          # $mm, the average
    revenue_low: Optional[float] = None
    revenue_high: Optional[float] = None
    revenue_analysts: Optional[int] = None

    @property
    def year(self) -> int:
        return int(self.date[:4])

    @property
    def label(self) -> str:
        if self.horizon == YEAR:
            return str(self.year)
        m = int(self.date[5:7])
        return f"Q ending {('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec').split()[m - 1]} {self.year}"

    @property
    def spread(self) -> Optional[float]:
        """The high-to-low range as a share of the average (how much analysts disagree)."""
        if self.revenue_low is None or self.revenue_high is None or not self.revenue:
            return None
        return (self.revenue_high - self.revenue_low) / abs(self.revenue)


def _int(v) -> Optional[int]:
    v = _f(v)
    return int(v) if v is not None else None


def parse(raw: dict) -> list:
    """[Estimate] for every period in the reply, years and quarters, in date order."""
    out = []
    for e in (raw or {}).get("estimates") or []:
        if e.get("horizon") not in (YEAR, QUARTER) or not e.get("date"):
            continue
        out.append(Estimate(
            e["date"], e["horizon"],
            _mm(e.get("revenue_estimate_average")), _mm(e.get("revenue_estimate_low")),
            _mm(e.get("revenue_estimate_high")), _int(e.get("revenue_estimate_analyst_count"))))
    return sorted(out, key=lambda x: (x.date, x.horizon))


def years(ests: list) -> list:
    return [e for e in ests if e.horizon == YEAR]


def quarters(ests: list, today: str = "") -> list:
    """The coming quarters (ending on or after today, when given)."""
    return [e for e in ests if e.horizon == QUARTER and (not today or e.date >= today)]


def growth(ests: list) -> dict:
    """{year: consensus revenue growth on the year before}, where both years have a consensus."""
    by = {e.year: e.revenue for e in years(ests) if e.revenue}
    return {y: by[y] / by[y - 1] - 1 for y in by if y - 1 in by}


# ------------------------------------------------------------------------------------------------ what it means

def spread_reading(ests: list) -> str:
    wide = [e for e in years(ests) if (e.spread or 0) > WIDE]
    if not any(e.spread is not None for e in years(ests)):
        return ""
    if not wide:
        return ("Analysts broadly agree (every range is within 15% of the average): the consensus is a firm "
                "check on the model.")
    e = max(wide, key=lambda x: x.spread)
    return (f"Analysts disagree most on {e.year} (range {e.spread:.0%} of the average): the outlook is uncertain, so the "
            "model's assumptions for those years need more support.")


def growth_reading(cons: dict, ours: dict) -> str:
    both = [y for y in cons if y in ours]
    if not both:
        return ""
    gaps = {y: ours[y] - cons[y] for y in both}
    y = max(gaps, key=lambda k: abs(gaps[k]))
    if abs(gaps[y]) < 0.02:
        return "Your growth rates are within 2 points of the consensus every year: in line with the Street."
    return (f"Largest gap {y}: you grow {ours[y]:+.1%} against the consensus {cons[y]:+.1%} "
            + ("(more hopeful: needs a reason, as it flatters the credit)." if gaps[y] > 0 else
               "(more cautious: fine for a credit view, if the reason is clear)."))
