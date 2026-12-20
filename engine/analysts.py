"""Everything the analysts' forecasts can tell us, from the one saved Alpha Vantage reply (EARNINGS_ESTIMATES):
revenue and EPS consensus with ranges, growth, where the estimates are heading, revisions, how much analysts
disagree, the coming quarters, and the net income the EPS implies. No extra requests.

Every number is the source's or worked out from it here; nothing is written for one company."""

from dataclasses import dataclass, field
from typing import Optional

YEAR, QUARTER = "fiscal year", "fiscal quarter"
AGO = (7, 30, 60, 90)                     # the source keeps the EPS average from these many days ago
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
    eps: Optional[float] = None              # $ a share, the average
    eps_low: Optional[float] = None
    eps_high: Optional[float] = None
    eps_analysts: Optional[int] = None
    eps_ago: dict = field(default_factory=dict)       # {days: the EPS average then}
    up: dict = field(default_factory=dict)            # {7: analysts who raised it in the last 7 days, 30: ...}
    down: dict = field(default_factory=dict)

    @property
    def year(self) -> int:
        return int(self.date[:4])

    @property
    def label(self) -> str:
        if self.horizon == YEAR:
            return str(self.year)
        m = int(self.date[5:7])
        return f"Q ending {('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec').split()[m - 1]} {self.year}"

    def spread(self, what: str) -> Optional[float]:
        """The high-to-low range as a share of the average (how much analysts disagree)."""
        lo, hi, avg = ((self.revenue_low, self.revenue_high, self.revenue) if what == "revenue" else
                       (self.eps_low, self.eps_high, self.eps))
        if lo is None or hi is None or not avg:
            return None
        return (hi - lo) / abs(avg)

    def change(self, days: int) -> Optional[float]:
        """The EPS average today against `days` ago, as a share."""
        then = self.eps_ago.get(days)
        if then in (None, 0) or self.eps is None:
            return None
        return self.eps / then - 1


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
            _mm(e.get("revenue_estimate_high")), _int(e.get("revenue_estimate_analyst_count")),
            _f(e.get("eps_estimate_average")), _f(e.get("eps_estimate_low")), _f(e.get("eps_estimate_high")),
            _int(e.get("eps_estimate_analyst_count")),
            {d: _f(e.get(f"eps_estimate_average_{d}_days_ago")) for d in AGO},
            {d: _int(e.get(f"eps_estimate_revision_up_trailing_{d}_days")) or 0 for d in (7, 30)},
            {d: _int(e.get(f"eps_estimate_revision_down_trailing_{d}_days")) or 0 for d in (7, 30)}))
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


def implied_net_income(e: Estimate, shares_mm: Optional[float]) -> Optional[float]:
    """$mm: the EPS consensus times the shares outstanding (the latest filing's cover page)."""
    if e.eps is None or not shares_mm:
        return None
    return e.eps * shares_mm


# ------------------------------------------------------------------------------------------------ what it means

def trend_reading(ests: list) -> str:
    """Where the EPS estimates are heading, in one line."""
    ys = [e for e in years(ests) if e.change(90) is not None]
    if not ys:
        return ""
    e = ys[0]
    c90, c30 = e.change(90), e.change(30)
    up, down = e.up.get(30, 0), e.down.get(30, 0)
    if c90 > 0.02 and up >= down:
        verdict = ("analysts are growing more confident in earnings: supportive for the credit, but check the "
                   "model is not more hopeful still.")
    elif c90 < -0.02 and down >= up:
        verdict = ("analysts are cutting earnings: a warning sign; a model above the consensus needs a strong "
                   "reason.")
    else:
        verdict = "estimates are broadly steady."
    return (f"{e.year} EPS estimate {c90:+.1%} over 90 days ({c30:+.1%} over 30); in the last 30 days {up} "
            f"analyst{'s' if up != 1 else ''} raised and {down} cut: {verdict}")


def spread_reading(ests: list) -> str:
    wide = [(e.year, what, e.spread(what)) for e in years(ests) for what in ("revenue", "eps")
            if (e.spread(what) or 0) > WIDE]
    if not wide:
        return ("Analysts broadly agree (every range is within 15% of the average): the consensus is a firm "
                "check on the model.")
    y, what, s = max(wide, key=lambda x: x[2])
    return (f"Analysts disagree most on {y} {'EPS' if what == 'eps' else 'revenue'} (range {s:.0%} of the "
            "average): the outlook is uncertain, so the model's assumptions for those years need more support.")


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
