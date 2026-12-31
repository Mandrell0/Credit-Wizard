"""Everything the analysts' forecasts can tell us, from the one saved Alpha Vantage reply (EARNINGS_ESTIMATES):
the revenue consensus with its range, growth, how much analysts disagree, what their earnings mean for leverage and interest
coverage, and whether they are raising or cutting them. No extra requests.

Every number is the source's or worked out from it here; nothing is written for one company."""

from dataclasses import dataclass, field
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
    earnings: Optional[float] = None         # $ a share, the average
    before: dict = field(default_factory=dict)       # {days: the average that many days ago}
    raised: int = 0                          # analysts who raised / cut it in the last 30 days
    cut: int = 0

    def change(self, days: int) -> Optional[float]:
        """The earnings forecast now against `days` ago, as a share."""
        then = self.before.get(days)
        return None if not then or self.earnings is None else (self.earnings - then) / abs(then)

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
            _mm(e.get("revenue_estimate_high")), _int(e.get("revenue_estimate_analyst_count")),
            _f(e.get("eps_estimate_average")), {d: _f(e.get(f"eps_estimate_average_{d}_days_ago")) for d in (30, 90)},
            _int(e.get("eps_estimate_revision_up_trailing_30_days")) or 0,
            _int(e.get("eps_estimate_revision_down_trailing_30_days")) or 0))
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


# ------------------------------------------------------------------------------------------------ the credit side

USUAL_TAX = 0.25                          # when the model's own rate can't be worked out: 21% federal plus state
CLOSE = 0.05                              # EBITDA within 5% is the same
INDENTURE = 2.0                           # the coverage most high yield bonds ask for before new debt


@dataclass
class CreditYear:
    """One projected year on the analysts' earnings and on the model's own. $mm; the debt and interest are the model's."""
    year: int
    theirs: float                            # EBITDA the analysts' earnings imply
    ours: float                              # the model's (adjusted) EBITDA
    debt: Optional[float]
    interest: Optional[float]
    how: str = ""

    def leverage(self, ebitda: float) -> Optional[float]:
        return self.debt / ebitda if self.debt is not None and ebitda > 0 else None

    def coverage(self, ebitda: float) -> Optional[float]:
        return ebitda / self.interest if self.interest else None


def credit_years(ests: list, m, shares_mm: Optional[float]) -> list:
    """[CreditYear] for the years both cover: earnings a share x shares, plus the taxes, interest and depreciation taken
    off before them (the model's own)."""
    out, by = [], {e.year: e for e in years(ests) if e.earnings is not None}
    if not shares_mm:
        return out

    def v(key, p):
        x = (m.lines.get(key) or {}).get(p)
        return None if x is None else x / 1000.0
    for p in m.projected:
        e = by.get(p.year)
        interest, ebitda, ebit = (v(k, p.key) for k in ("interest", "ebitda", "ebit"))
        if e is None or interest is None or ebitda is None:
            continue
        da = ebitda - ebit if ebit is not None else v("dna", p.key)
        if da is None:
            continue
        ni, pre = v("net_income", p.key), (ebitda - da - interest)
        tax = 1 - ni / pre if ni is not None and pre > 0 else USUAL_TAX
        tax = tax if 0 <= tax <= 0.5 else USUAL_TAX
        profit = e.earnings * shares_mm
        before = profit / (1 - tax) if profit > 0 else profit              # no tax is assumed back on a loss
        debt = m.total_debt(p.key)
        out.append(CreditYear(p.year, before + interest + da, v("adj_ebitda", p.key) or ebitda, None if debt is None else debt / 1000.0, interest,
                              f"Their earnings forecast × {shares_mm:,.0f}mm shares = ${profit:,.0f}mm; before {tax:.0%} tax ${before:,.0f}mm; plus "
                              f"your model's interest (${interest:,.0f}mm) and depreciation and amortization (${da:,.0f}mm)."))
    return out


def credit_reading(cs: list) -> list:
    """What it means for the bondholder, in one or two lines."""
    if not cs:
        return []
    odd = [c for c in cs if c.ours > 0 and not 0.5 <= c.theirs / c.ours <= 2]
    if odd:
        return [f"Their EBITDA for {odd[0].year} comes out far from your model's: the share count, or items one of the two leaves out, may "
                "be the reason. Don't rely on it before you know which."]
    out, y = [], max(cs, key=lambda c: abs(c.theirs / c.ours - 1) if c.ours > 0 else 0)
    a, b = y.leverage(y.theirs), y.leverage(y.ours)
    if a is not None and b is not None:
        gap = y.theirs / y.ours - 1
        out.append(f"Largest gap {y.year}: debt is {a:.1f}x EBITDA on their earnings against your {b:.1f}x. " + (
            "Your leverage relies on profit the analysts don't expect: it needs a reason." if gap < -CLOSE else
            "Your model is more cautious than the analysts, which leaves a cushion." if gap > CLOSE else
            "Your leverage holds on the analysts' earnings too."))
    low = min((c for c in cs if c.coverage(c.theirs) is not None), key=lambda c: c.coverage(c.theirs), default=None)
    if low is not None:
        x = low.coverage(low.theirs)
        out.append(f"On their earnings, EBITDA covers interest {x:.1f}x at the lowest ({low.year}), " + (
            f"below the {INDENTURE:.1f}x most high yield bonds ask for before new debt: little room for a miss." if x < INDENTURE else
            f"above the {INDENTURE:.1f}x most high yield bonds ask for before new debt."))
    return out


def direction_reading(ests: list) -> str:
    e = next((e for e in years(ests) if e.change(90) is not None), None)
    if e is None:
        return ""
    c = e.change(90)
    if c < -0.02 and e.cut >= e.raised:
        return f"Analysts are cutting {e.year} earnings: an early warning for the bond, so test your model on lower profit."
    if c > 0.02 and e.raised >= e.cut:
        return f"Analysts are raising {e.year} earnings: supportive for the bond."
    return f"Forecasts for {e.year} are broadly steady: no warning from the analysts."
