"""What the default history says about our bond, as arguments: each lesson is a Risk or a Mitigant with its numbers,
from the Defaults tab's data (engine/default_history.py): how often our industry defaulted next to the others, why
companies in it defaulted, what the economy was doing then, and the defaults most like our bond.

Counts, not default rates: the Bloomberg list holds only bonds that defaulted, so the lessons say so where it
matters. Nothing here is written for one company or industry."""
from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

RISK, MITIGANT, CONTEXT = "Risk", "Mitigant", "Context"
OURS, OTHERS = "Our industry", "Other industries"         # the chart's two series (ours in the deck's accent)
CHART_INDUSTRIES = 8                                       # the industries with most defaults shown on the slide
# The industry chart goes on the slide only when this is True: with the look-alikes table and 4-5 takeaways it may
# not fit one slide, which could not be checked by eye yet (the Defaults tab shows the same chart on screen).
CHART_ON_SLIDE = False
TITLE = "Default history: what it says about our bond"
SHEET = "Default history"

# economy labels in the dataset that mean a downturn or a shock (the rest are calm or recovering markets)
STRESS = re.compile(r"crash|recession|hikes|tariffs|slowing|shock|crisis(?!.*recovery)", re.I)


@dataclass
class Lesson:
    kind: str                 # RISK, MITIGANT or CONTEXT
    text: str

    def line(self) -> str:
        return f"{self.kind}: {self.text}"


@dataclass
class Lessons:
    industry: str
    lessons: list = field(default_factory=list)          # [Lesson]
    lookalikes: list = field(default_factory=list)       # [(company, year, why, their leverage, their FCCR, recovery)]

    def lines(self) -> list:
        return [x.line() for x in self.lessons]

    def risks(self) -> list:
        return [x.text for x in self.lessons if x.kind == RISK]

    def mitigants(self) -> list:
        return [x.text for x in self.lessons if x.kind == MITIGANT]


def _num(v) -> Optional[float]:
    m = re.search(r"-?\d+(?:\.\d+)?", str(v or "").replace(",", ""))
    return float(m.group()) if m else None


def _x(v: Optional[float]) -> str:
    return "n.a." if v is None else f"{v:.2f}x"


def industry_record(defaults: list, industry: str) -> Optional[Lesson]:
    counts = Counter(d.industry for d in defaults)
    if industry not in counts:
        return Lesson(MITIGANT, f"no US defaults in {industry.lower()} in the Bloomberg list: a sector that has "
                                "not defaulted recently.") if counts else None
    order = [g for g, _ in counts.most_common()]
    n, mine, total = len(order), counts[industry], sum(counts.values())
    place = order.index(industry) + 1
    share = mine / total
    since = min(d.date[:4] for d in defaults)
    base = (f"{industry} had {mine} of the {total} US defaults since {since} ({share:.1%}), number {place} of "
            f"{n} industries")
    if place > n - 3:
        return Lesson(MITIGANT, base + (": the fewest of any industry" if place == n else ": among the fewest")
                      + ", so defaults are rare in this sector (counts, not rates, but the pattern supports the credit).")
    if place <= 3:
        return Lesson(RISK, base + ": among the most, so the sector itself is a source of default risk and needs a "
                                   "wider spread.")
    return Lesson(CONTEXT, base + ": in the middle of the pack.")


def reasons(defaults: list, industry: str, lev: Optional[float], fccr: Optional[float]) -> list:
    """The industry's most common default reason, set against our company."""
    mine = [d for d in defaults if d.industry == industry and d.main_reason]
    if not mine:
        return []
    top, k = Counter(d.main_reason for d in mine).most_common(1)[0]
    share = k / len(mine)
    head = f"the most common reason {industry.lower()} companies defaulted is \"{top.lower()}\" ({k} of {len(mine)}, {share:.0%})"
    theirs_lev = [x for x in (_num(d.leverage) for d in mine if d.main_reason == top) if x is not None]
    out = []
    if re.search(r"debt|LBO|refinanc|maturity|liability", top, re.I) and lev is not None:
        med = statistics.median(theirs_lev) if theirs_lev else None
        if med is not None:
            out.append(Lesson(MITIGANT if lev < med else RISK,
                              head + f": they had {med:.1f}x leverage before default vs our {lev:.1f}x, so "
                              + ("we are far from that path." if lev < med * 0.7 else
                                 "we are not far from that path: watch new debt." if lev < med else
                                 "we are already on that path.")))
        else:
            out.append(Lesson(RISK if lev > 4 else MITIGANT, head + f"; our leverage is {lev:.1f}x."))
    elif re.search(r"revenue|decline|commodity|shock|COVID|costs", top, re.I):
        out.append(Lesson(RISK, head + ": a business downturn, not a balance-sheet choice, so the Downside case "
                          + (f"(FCCR low {fccr:.2f}x) " if fccr is not None else "") + "is the test that matters."))
    elif re.search(r"cash", top, re.I):
        out.append(Lesson(RISK, head + ": liquidity is the thing to watch (cash and the revolver against "
                                       "maturities)."))
    else:
        out.append(Lesson(CONTEXT, head + "."))
    return out


def economy(defaults: list, industry: str) -> Optional[Lesson]:
    mine = [d for d in defaults if d.industry == industry and d.economy]
    if len(mine) < 3:
        return None
    stress = [d for d in mine if STRESS.search(d.economy) and "recovery" not in d.economy.lower()]
    share = len(stress) / len(mine)
    common = re.split(r"[;(]", Counter(d.economy for d in mine).most_common(1)[0][0])[0].strip()
    if share >= 0.5:
        return Lesson(RISK, f"{share:.0%} of {industry.lower()} defaults came in a downturn or shock (most often: "
                            f"{common.lower()}): a cyclical risk, so the cycle is what to watch and the Downside case "
                            "is the test.")
    return Lesson(CONTEXT,
                  f"only {share:.0%} of {industry.lower()} defaults came in a downturn (most often: {common.lower()}): "
                  "most failed in normal times, so company-specific choices (leverage, buyouts, management) drove "
                  "them, which is where to look for us.")


def lookalikes(picks: list, lev: Optional[float], fccr: Optional[float], recovery: Optional[float]) -> tuple:
    """([rows], [Lesson]) for the defaults most like our bond (default_history.Similar)."""
    rows, their_lev, their_fccr, their_rec, why = [], [], [], [], Counter()
    for sm in picks:
        d = sm.default
        lv, fc = _num(d.leverage), _num(d.fccr)
        rows.append((d.company, d.date[:4], d.main_reason or "not looked up yet", lv, fc, d.recovery_pct))
        if lv is not None:
            their_lev.append(lv)
        if fc is not None:
            their_fccr.append(fc)
        if d.recovery_pct is not None:
            their_rec.append(d.recovery_pct)
        if d.main_reason:
            why[d.main_reason] += 1
    out = []
    n = len(picks)
    if not n:
        return rows, out
    if their_fccr and fccr is not None:
        med = statistics.median(their_fccr)
        out.append(Lesson(MITIGANT if fccr > med else RISK,
                          f"the {n} defaults most like our bond had FCCR of {med:.2f}x (median) before default vs our "
                          f"{fccr:.2f}x: " + ("we cover our fixed charges far better than they did." if fccr > med * 1.3
                                               else "we cover them better, but not by much." if fccr > med else
                                               "we look like them on coverage, a warning.")))
    if their_lev and lev is not None:
        med = statistics.median(their_lev)
        out.append(Lesson(MITIGANT if lev < med else RISK,
                          f"they carried {med:.1f}x leverage (median) vs our {lev:.1f}x: "
                          + ("much less debt than the companies that failed." if lev < med * 0.7 else
                             "somewhat less debt." if lev < med else "as much debt or more, a warning.")))
    top, k = why.most_common(1)[0] if why else ("", 0)
    if k >= 2:
        out.append(Lesson(RISK, f"{k} of the {n} look-alikes defaulted on \"{top.lower()}\": the risk to rule out "
                                "for our bond."))
    if their_rec:
        med = statistics.median(their_rec)
        out.append(Lesson(CONTEXT if recovery is None else (MITIGANT if recovery >= med else RISK),
                          f"bondholders of the look-alikes recovered {med:.0f}% (median)"
                          + ("" if recovery is None else f" vs our estimate of {recovery:.1f}%") + "."))
    return rows, out


def build(defaults: list, industry: str, picks: list, lev: Optional[float], fccr: Optional[float],
          recovery: Optional[float] = None) -> Lessons:
    out = Lessons(industry)
    for x in [industry_record(defaults, industry)] + reasons(defaults, industry, lev, fccr) + \
            [economy(defaults, industry)]:
        if x is not None:
            out.lessons.append(x)
    out.lookalikes, more = lookalikes(picks, lev, fccr, recovery)
    out.lessons += more
    return out


def slide_bullets(ls: Lessons, most: int = 5) -> list:
    """The slide's takeaways: mitigants and risks first (the arguments), context last."""
    order = sorted(ls.lessons, key=lambda x: {RISK: 0, MITIGANT: 0, CONTEXT: 1}[x.kind])
    return [f"**{x.kind}:** {x.text[0].upper() + x.text[1:]}" for x in order][:most]


def _ratio(v: Optional[float]) -> str:
    return "n.a." if v is None else f"{v:.1f}x"


def lookalike_rows(ls: Lessons, lev: Optional[float], fccr: Optional[float]) -> list:
    """[(company, year, why, "their leverage vs ours", "their FCCR vs ours", recovery)] for the slide's table."""
    return [(c, y, why, f"{_ratio(lv)} vs {_ratio(lev)}", f"{_ratio(fc)} vs {_ratio(fccr)}",
             "n.a." if rec is None else f"{rec:.0f}%") for c, y, why, lv, fc, rec in ls.lookalikes]


def chart(defaults: list, industry: str, most: int = CHART_INDUSTRIES) -> Optional[dict]:
    """The industry rank chart for the slide: US defaults by industry (the most first, ours always shown), as
    stacked bars with our industry in its own series so the deck colours it."""
    counts = Counter(d.industry for d in defaults)
    if not counts:
        return None
    order = [g for g, _ in counts.most_common()]
    shown = order[:most] + ([industry] if industry in counts and industry not in order[:most] else [])
    return {"kind": "stacked", "categories": shown, "unit": "defaults", "colours": ["861F41", "B9BCC2"],
            "series": [(OURS, [counts[g] if g == industry else 0 for g in shown]),
                       (OTHERS, [0 if g == industry else counts[g] for g in shown])]}
