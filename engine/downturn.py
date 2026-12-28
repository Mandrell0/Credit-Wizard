"""A downturn the size of the company's own worst one, for the Weak case. The template's Weak case takes 2.5 points off
revenue growth and adds a point of costs every year, for every company. That is nothing like a bad year at a steel maker
or a tire maker, so a company whose own 10-Ks show a real downturn gets that one instead, year by year.

    history(facts, ends) -> {fiscal year: (revenue growth, EBITDA margin)}
    worst(history)       -> Downturn or None (no real downturn on record: the template's steps stay)

Growth compares two years in the SAME filing, so a business sold or spun off (restated in later 10-Ks) isn't a fall.
Years before a merger that remade the company (Cleveland-Cliffs before 2021) are left out."""
from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass
from typing import Optional

MIN_REV_FALL = 0.08        # a real downturn: revenue down this much from its peak...
MIN_PROFIT_FALL = 0.25     # ...and EBITDA down this much
LONGEST = 3                # years from peak to trough
REMADE = 1.6               # revenue this many times any of the three years before: a different company
AFTER = (0.5, 0.25)        # how much of the lost margin is still missing one and two years after the trough
MIN_LOSS = 0.01            # points of margin: never milder than the template's Weak case


@dataclass
class Downturn:
    peak: int                  # fiscal years
    trough: int
    growth: list               # revenue growth in each year from the peak to the trough
    lost: list                 # share of the margin loss reached by each of those years (1 at the trough)
    rev_fall: float            # peak to trough
    profit_fall: float         # EBITDA, peak to trough (above 1: it turned negative)
    margin_peak: float
    margin_trough: float
    margin_now: float          # the middle of the last three years, as the projections use
    already: float             # how far revenue is below its recent peak today

    @property
    def scale(self) -> float:
        """How much of that revenue fall is applied: less when the company is already part way down, at least half."""
        return min(1.0, max(0.5, (self.rev_fall - self.already) / self.rev_fall))

    @property
    def loss(self) -> float:
        """Points of margin lost at the trough: from today's margin down to the worst year's."""
        return max(self.margin_now - self.margin_trough, MIN_LOSS)

    def text(self) -> str:
        lost = "EBITDA fell to a loss" if self.profit_fall >= 1 else f"EBITDA fell {self.profit_fall:.0%}"
        out = (f"the company's own worst downturn, {self.peak} to {self.trough}: revenue fell {self.rev_fall:.0%} and {lost} "
               f"(margin {self.margin_peak:.1%} to {self.margin_trough:.1%})")
        if self.scale < 1:
            out += (f". Revenue is already {self.already:.0%} below its recent peak, so {self.scale:.0%} of that revenue fall "
                    "is applied")
        return out


def _span(x: dict) -> int:
    return (dt.date.fromisoformat(x["end"]) - dt.date.fromisoformat(x["start"])).days


def like_for_like(facts, tags: list, end: str) -> Optional[float]:
    """Revenue growth in the fiscal year to `end`, both years from one filing (the newest that has both)."""
    day = dt.date.fromisoformat(end)
    for tag in tags:
        by = {}
        for x in facts._f.get(tag, []):
            if x.get("start") and 350 <= _span(x) <= 380:
                ago = (day - dt.date.fromisoformat(x["end"])).days
                which = "now" if abs(ago) <= 10 else "before" if 354 <= ago <= 376 else ""
                if which:
                    by.setdefault((x.get("filed", ""), x.get("accn", "")), {})[which] = float(x["val"])
        both = {k: v for k, v in by.items() if len(v) == 2 and v["before"] > 0 and v["now"] > 0}
        if both:
            v = both[max(both)]
            return v["now"] / v["before"] - 1
    return None


def history(rows: list) -> dict:
    """rows: [(fiscal year, like-for-like growth or None, revenue, EBITDA)], oldest first -> {year: (growth, margin)},
    from the last time a merger remade the company."""
    out, seen = {}, []
    for y, g, rev, profit in rows:
        if len(seen) >= 1 and g is not None and g > REMADE - 1 and rev > REMADE * max(seen[-3:]):
            out = {}                                     # a merger: the years before are another company's
            g = None
        out[y] = (g, profit / rev)
        seen.append(rev)
    return out


def worst(hist: dict) -> Optional[Downturn]:
    """The fall in EBITDA, peak to trough within three years, that hurt most."""
    years = sorted(hist)
    if len(years) < 3:
        return None
    found = []
    for p in years:
        level, growth = 1.0, []
        if hist[p][1] <= 0:
            continue
        for t in range(p + 1, p + LONGEST + 1):
            g, m = hist.get(t, (None, None))
            if g is None:
                break
            level, growth = level * (1 + g), growth + [g]
            fall, profit = 1 - level, 1 - level * m / hist[p][1]
            if fall < MIN_REV_FALL or profit < MIN_PROFIT_FALL or m >= hist[p][1]:
                continue
            found.append((profit, p, t, fall, list(growth)))
    if not found:
        return None
    most = max(x[0] for x in found)                      # the shortest one nearly as deep: where the fall itself began
    profit, p, t, fall, growth = min((x for x in found if x[0] >= 0.85 * most), key=lambda x: (x[2] - x[1], -x[0]))
    mp, mt = hist[p][1], hist[t][1]
    lost = [min(1.0, max(0.0, (mp - hist[y][1]) / (mp - mt))) for y in range(p + 1, t + 1)]
    now, level, top = years[-1], 1.0, 1.0                # today against the best of the last three years
    for y in years[-LONGEST:]:
        level *= 1 + (hist[y][0] or 0.0)
        top = max(top, level)
    return Downturn(p, t, growth, lost, fall, profit, mp, mt, statistics.median(hist[y][1] for y in years[-3:]),
                    1 - level / top)


def weak_steps(d: Downturn, base_growth: list) -> dict:
    """{"rev", "margin"}: the change from the Base case in each projected year (margin: points lost). The downturn starts
    in the second projected year, as in CREDIT's XPO downside. Revenue is never above the Base case's: Gray Television's
    worst three years had an election year, up 11%, in the middle."""
    n = len(base_growth)
    rev, lost = [0.0] * n, [0.0] * n
    base = own = weak = 1.0                              # revenue against the first projected year's
    for k, (g, s) in enumerate(zip(d.growth, d.lost), start=1):
        if k < n:
            base, own, before = base * (1 + base_growth[k]), own * (1 + g * d.scale), weak
            weak = min(own, base)
            rev[k] = round(weak / before - 1 - base_growth[k], 6)
            lost[k] = round(d.loss * s, 6)
    for k, s in enumerate(AFTER, start=len(d.growth) + 1):
        if k < n:
            lost[k] = round(d.loss * s, 6)
    return {"rev": rev, "margin": lost}
