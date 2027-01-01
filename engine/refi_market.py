"""What it would cost a company to borrow again today: every reference there is, the best one first.

A new note is priced as today's Treasury yield for its length (NEW_LIFE years) plus the company's own spread. The spread comes from,
in order (references):
  typed    the yield a person typed for one of its bonds (Bloomberg, FINRA), and the date that yield runs to
  market   what its own bond trades at: the price funds reported to SEC (engine/fund_prices.py), its yield less the Treasury of the
           same life that day, moved by how much the spread of its rating's index has changed since
  bond     the coupon of a bond it sold in the last two years, moved by the change in Treasury yields since
  rating   the index spread for its exact S&P rating (BB-, not just BB)
  older    an older bond's coupon, when it pays at least what BBB companies pay today
  guess    the index for a rating guessed from leverage: it can be far off (Sabre: 18.2%, while its newest bond pays 9.875%)
Secured and unsecured debt each have their own list. Secured debt with no secured bond to go by uses the unsecured bond's rate, which
is a little high for it; unsecured debt uses a secured bond's only when the rating isn't known, since it is a little low.

The model the app builds (model_fit._refi_rate) and the Refinancing section (refinancing.rate_options) both use this list. All of it
is an estimate. Nothing typed is saved to a file."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import bond_math, fred
from .explain import pct

NEW_LIFE = 7.0            # years: the usual length of a new high yield note
MIN_LIFE = 3.0            # a bond due sooner says little about a new note
HIGH_PRICE = 103.0        # above this a bond may well be called early, so its yield to maturity is too high
WORST_LIFE = 1.0          # a yield to a call less than a year away says little either
LOOKS = 3                 # bonds looked up for one rate
APART = 0.01              # a point: references further apart than this are pointed out
CURVE_DAYS = 10           # a Treasury curve further than this from the day wanted is not that day's


@dataclass
class RateOption:
    """One way to set the new rate, in the order the app prefers them."""
    key: str                  # typed / market / bond / rating / older / guess / loan
    label: str
    rate: Optional[float]     # None: not available (why says so)
    how: str
    source: str
    short: str = ""           # one line for the table (how is the full working)
    check: bool = False       # shown for comparison only, never used on its own
    words: str = ""           # the same in the middle of a sentence


@dataclass(frozen=True)
class Own:
    """One of the company's own fixed-rate bonds."""
    name: str
    coupon: float                       # a fraction
    due: int
    secured: bool = False
    sold: Optional[dt.date] = None
    recent: bool = False                # sold in the last two years, or since the 10-K
    first: Optional[float] = None       # the coupon it was sold with, when rating cuts have raised it since
    calls: str = ""                     # its call dates and prices, when its indenture was read
    source: str = ""


@dataclass
class Market:
    """What is known about the market that day. Everything is optional: what is missing is left out of the list."""
    today: dt.date
    rates: object = None                # rates.Rates: the Treasury curve by day and the index yields
    oas: dict = field(default_factory=dict)          # {"HY" / "BBB" / "BB" / "B" / "CCC": fred.Series}
    price: Optional[Callable] = None    # (coupon, year due) -> fund_prices.Found or None
    rating: str = ""                    # the company's S&P rating
    typed: Optional[dict] = None        # {"yield": fraction, "worst": "YYYY-MM-DD" or "", "secured": bool}
    calls: dict = field(default_factory=dict)        # {(coupon, year due): call dates and prices}

    def treasury(self, day: dt.date, years: float) -> Optional[float]:
        got = self.rates.treasury_yield(day, years) if self.rates is not None and day else None
        if got is None or (day - dt.date.fromisoformat(got[1])).days > CURVE_DAYS and day != self.today:
            return None
        return got[0]

    @property
    def base(self) -> Optional[float]:
        """Today's Treasury yield for a new note's length."""
        return self.treasury(self.today, NEW_LIFE)

    @property
    def base_day(self) -> str:
        got = self.rates.treasury_yield(self.today, NEW_LIFE) if self.rates is not None else None
        return got[1] if got else ""

    def moved(self, day: dt.date) -> tuple:
        """(how many times as wide the rating's index spread is as on that day, which index); (1, "") when not known."""
        from .rates import grade_of
        band = grade_of(self.rating) or "HY"
        s = self.oas.get(band)
        then, now = (s.on_or_before(day), s.latest()) if s is not None else (None, None)
        if not then or not now or then[1] <= 0 or now[1] <= 0 or (day - dt.date.fromisoformat(then[0])).days > CURVE_DAYS:
            return 1.0, ""
        return now[1] / then[1], "high yield" if band == "HY" else band


def _new_note(m: Market, spread: float) -> str:
    return (f"{pct(m.base, 2)} (the {NEW_LIFE:.0f}-year Treasury on {m.base_day}) + {pct(spread, 2)} = "
            f"{pct(m.base + spread, 2)} for a new {NEW_LIFE:.0f}-year note")


def _typed(m: Market, secured: bool) -> Optional[RateOption]:
    t = m.typed
    if not t or not t.get("yield") or bool(t.get("secured")) != secured:
        return None
    y, words, rate, how = t["yield"], "the bond yield you typed", t["yield"], "Used as typed: no date was given for it."
    if t.get("worst"):
        worst = dt.date.fromisoformat(t["worst"])
        life = (worst - m.today).days / 365.25
        own = m.treasury(m.today, life) if life > 0 else None
        if own is not None and m.base is not None and y > own:
            rate = m.base + y - own
            how = (f"{pct(y, 2)} to {worst:%B %d, %Y} less {pct(own, 2)}, the {life:.1f}-year Treasury, is a spread of "
                   f"{pct(y - own, 2)}. {_new_note(m, y - own)}.")
        else:
            how = "Used as typed: its spread over Treasuries could not be worked out from that date."
    return RateOption("typed", "The bond yield you typed", rate, how, "Typed in Credit Wizard", f"{pct(y, 2)} today, as typed", words=words)


def _market(bonds: list, m: Market, secured: bool) -> tuple:
    """(option or None, why the bonds looked up were not used): from the bond whose life is nearest a new note's."""
    said = []
    if m.price is None or m.base is None:
        return None, said
    fits = [b for b in bonds if b.secured == secured and b.coupon and b.due - m.today.year >= MIN_LIFE]
    for b in sorted(fits, key=lambda b: abs(b.due - m.today.year - NEW_LIFE))[:LOOKS]:
        got = m.price(b.coupon, b.due)
        if got is None:
            said.append(f"{b.name}: no fund reported a price")
            continue
        if (got.maturity - m.today).days / 365.25 < MIN_LIFE:
            continue
        calls = bond_math.parse_calls(b.calls or m.calls.get((round(b.coupon, 5), b.due), ""), got.maturity)
        if got.price > HIGH_PRICE and not calls:
            said.append(f"{b.name}: at {got.price:.2f} it may be called early, so its yield to maturity is too high")
            continue
        try:
            y = bond_math.yields(got.price, b.coupon * 100, got.maturity, calls, trade=got.day, call_today=False)
        except ValueError:
            continue
        life = (y.worst_date - y.settle).days / 365.25
        then = m.treasury(got.day, life)
        if life < WORST_LIFE or then is None or y.ytw <= then:
            said.append(f"{b.name}: its yield runs to a date less than a year away" if life < WORST_LIFE else
                        f"{b.name}: no spread over Treasuries could be worked out")
            continue
        spread = y.ytw - then
        times, index = m.moved(got.day)
        kind = "yield to worst" if calls else "yield to maturity"
        how = (f"{b.name} was worth {got.line}: a {kind} of {pct(y.ytw, 2)}, {pct(spread, 2)} over the {life:.1f}-year Treasury that day" +
               (f". The {index} index's spread is now {times:.2f} times what it was, so {pct(spread * times, 2)}" if index else "") +
               f". {_new_note(m, spread * times)}." + ("" if calls else " Its call dates are not counted."))
        short = f"{b.name}: {got.price:.2f} on {got.day.isoformat()}, {pct(y.ytw, 2)} yield (fund reports to SEC)"
        return RateOption("market", "What its own bond trades at", m.base + spread * times, how, got.url, short,
                          words=f"what its own bond trades at ({b.name}, {got.price:.2f} on {got.day.isoformat()} in fund reports to SEC), "
                                f"as a spread over today's {NEW_LIFE:.0f}-year Treasury"), said
    return None, said


def _coupon(b: Own, m: Market, bbb: Optional[float]) -> RateOption:
    """Its own bond's coupon: moved with Treasuries when it was sold lately; an old one as it is, and only when it isn't a cheap one."""
    when = f"sold {b.sold:%B %Y}" if b.sold else "new since the 10-K" if b.recent else "the filings don't say when it was sold"
    source = b.source or "10-K and 10-Q debt data"
    named = f"the coupon of the company's own newest bond ({b.name}" + (f", sold {b.sold:%B %Y}" if b.sold else "") + ")"
    if b.recent:
        then = m.treasury(b.sold, max(b.due - b.sold.year, 1)) if b.sold else None
        first = b.first or b.coupon
        if then is not None and m.base is not None and first > then:
            return RateOption("bond", "The company's newest bond", m.base + first - then,
                              f"{b.name} was sold in {b.sold:%B %Y} at {pct(first, 3)}, {pct(first - then, 2)} over the Treasury of its "
                              f"length that day. {_new_note(m, first - then)}.", source,
                              f"{b.name} ({when}), moved with Treasury yields since", words=named + ", moved with Treasury yields since")
        return RateOption("bond", "The company's newest bond", b.coupon,
                          f"{b.name}, {pct(b.coupon, 3)}, {when}. Sold in the last two years, so it is close to today's cost.", source,
                          f"{b.name} ({when})", words=named)
    cheap = bool(bbb and b.coupon < bbb)
    why = ("Not used: it pays less than BBB companies pay today, so it dates from cheaper times." if cheap else
           "More than two years old, so what its bonds trade at and the market yield for its rating come first.")
    return RateOption("bond", "The company's newest bond", b.coupon, f"{b.name}, {pct(b.coupon, 3)}, {when}. {why}", source,
                      f"{b.name} ({when})", check=cheap, words=named)


def _rating(m: Market) -> Optional[RateOption]:
    """The index spread for the exact rating over today's Treasury; the letter index's own yield when that can't be worked out."""
    from .rates import INDEX_NAME, grade_of
    grade = grade_of(m.rating)
    if not grade:
        return None
    n = fred.notch_spread(m.rating, m.oas)
    now = n.series.latest() if n is not None else None
    label = f"Market yield for a {m.rating if now and m.base is not None else grade} rating"
    words = f"today's {label[0].lower()}{label[1:]}"
    if now and m.base is not None:
        s = now[1] / 100.0
        return RateOption("rating", label, m.base + s, f"{n.how} That is {pct(s, 2)} on {now[0]}. {_new_note(m, s)}. Conservative for "
                          "secured debt, which usually prices a little lower.", f"ICE BofA via FRED, {now[0]}",
                          f"{m.rating} index spread, {now[0]}", words=words)
    got = m.rates.index_yield(grade, m.today) if m.rates is not None else None
    if got:
        return RateOption("rating", label, got[0], f"{INDEX_NAME[grade]}, effective yield on {got[1]} (the company's rating is {m.rating}): "
                          "what a new bond would cost today. Conservative for secured debt, which usually prices a little lower.",
                          f"ICE BofA via FRED, {got[1]}", f"{grade} index yield (S&P rating {m.rating})", words=words)
    return RateOption("rating", "Market yield for the company's rating", None,
                      f"Not available: the {grade} index yield could not be reached and none is saved.", "ICE BofA via FRED", "Not reachable")


def references(bonds: list, newest: dict, m: Market, secured: bool = False, guess: Optional[tuple] = None,
               bbb: Optional[float] = None) -> list:
    """[RateOption], the one used first. bonds: every Own there is; newest: {True: its newest secured bond, False: unsecured, None: of
    any kind}; guess: (yield, band, date) for the rating leverage points to; bbb: today's BBB yield."""
    from .rates import grade_of
    out = [_typed(m, secured)]
    market, said = _market(bonds, m, secured)
    out.append(market)
    own = newest.get(secured)
    if own is not None and own.recent:
        out.append(_coupon(own, m, bbb))
    if not any(out[1:]) and (secured or not grade_of(m.rating)):       # nothing of its own rank: the other kind of bond
        other, _ = _market(bonds, m, not secured)
        un = newest.get(not secured)
        for o in (other, _coupon(un, m, bbb) if un is not None and un.recent else None):
            if o is not None:
                o.how += (" It is an unsecured bond's, so a little high for secured debt." if secured else
                          " It is a secured bond's, so a little low for unsecured debt.")
                o.short += ", unsecured" if secured else ", secured"
                out.append(o)
    rated = _rating(m)
    out.append(rated)
    if rated is None and not guess:
        out.append(RateOption("rating", "Market yield for the company's rating", None, "Not available: no S&P rating entered.",
                              "ICE BofA via FRED", "No S&P rating entered"))
    if not any(o is not None and o.key == "bond" for o in out):
        last = own or newest.get(None)
        if last is not None:
            o = _coupon(last, m, bbb)
            if last.secured != secured:
                o.how += f" It is {'a secured' if last.secured else 'an unsecured'} bond's."
                o.short += ", secured" if last.secured else ", unsecured"
            out.append(o)
    if guess and (rated is None or rated.rate is None):
        out.append(RateOption("guess", f"Market yield for a {guess[1]} rating (a guess)", guess[0],
                              f"The rating is guessed from the company's leverage; {guess[1]} yield on {guess[2]}. Enter its S&P rating "
                              "for a better one.", f"ICE BofA via FRED, {guess[2]}", "Rating guessed from leverage",
                              words=f"today's market yield for a {guess[1]} rating, guessed from leverage"))
    out = [o for o in out if o is not None]
    if said and market is None:
        out.append(RateOption("market", "What its own bond trades at", None, "Not available: " + "; ".join(said) + ".",
                              "Fund reports to SEC", "; ".join(said), check=True))
    return out


def choose(options: list) -> Optional[RateOption]:
    return next((o for o in options if o.rate is not None and not o.check), None)


def far_apart(options: list) -> str:
    """Which references are more than a point from the one used, in words ("" when none is). Old, cheap coupons don't count."""
    used = choose(options)
    far = [o for o in options if used is not None and o is not used and o.rate is not None and not o.check and
           abs(o.rate - used.rate) > APART]
    if not far:
        return ""
    return (f"Check this rate: {pct(used.rate, 2)} is more than a point from " +
            " and ".join(f"{o.label[0].lower()}{o.label[1:]} ({pct(o.rate, 2)})" for o in far) + ".")
