"""The market in numbers, and what the numbers do to the fund's targets (Milestone 21, steps 2 and 3).

    load(ids)                     {FRED series: fred.Series} with long histories, saved for the day
    market(data, on)              [Signal]: pay for risk, economy, credit stress, rates
    tranches(data, on)            [Signal]: is the extra pay of each step down in rating worth its defaults
    mix_target(signals)           {"Corporate bonds": 66, "Treasuries": 26, "Cash": 8}
    tranche_target(market, own)   {"BBB": 42, "BB": 46, "B": 12}

How a target is set: every signal gets a score from -2 (be careful) to +2 (take more) by the fixed cut-offs written beside it.
The scores are averaged inside their group, then the groups are averaged, so ten numbers on one subject never outvote another
subject. When the economy and credit stress together are a warning, cheap prices and low rates can't offset it: without that
rule the target stayed near 70% bonds through late 2008. The average moves the starting point, by at most TILT points, and the maximums are applied last. No signal is guessed: a
series that is missing is left out, and the screen says so. The cut-offs are judgment; tests/test_market_read.py runs them
on 2006, 2008, 2016, 2020 and 2022."""
from __future__ import annotations

import datetime as dt
import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import allocation as A
from . import cache_files, fred
from .rates import _get, fred_key

CACHE = Path(__file__).resolve().parent.parent / "data" / "market_read_cache.json"
START = "2000-01-01"
PAUSE = 0.55                       # seconds between requests: FRED refuses more than about 120 a minute
TILT = 10                          # the most a target moves from its starting point (bonds, tranches)

# the mix before the market moves it
MIX_START = {A.BONDS: 70, A.TREASURIES: 23, A.CASH: 7}
TRANCHE_START = {"BBB": 40, "BB": 45, "B": 15}
CASH_SWING = 3                     # cash moves at most this much either way
# S&P's average first-year defaults of US issuers, 1981-2024 (defaults/sp_default_rates.json), %
RATES_FILE = Path(__file__).resolve().parent.parent / "defaults" / "sp_default_rates.json"
LOSS = 0.60                        # lost in a default when 40% is recovered

MARKET_IDS = ["BAMLH0A0HYM2", "BAMLC0A4CBBB", "BAMLH0A1HYBB", "BAMLH0A2HYB", "BAMLH0A3HYC", "BAMLC0A4CBBBEY", "BAMLH0A1HYBBEY",
              "BAMLH0A2HYBEY", "BAA10Y", "DGS3MO", "DGS5", "T10Y3M", "DFF", "PCEPILFE", "SAHMREALTIME", "UNRATE", "ICSA", "GDPC1",
              "CP", "DRTSCILM", "NFCI", "VIXCLS", "DRBLACBS"]


# ------------------------------------------------------------------------------------------------ the data
def load(ids: list, today: Optional[dt.date] = None, cache: Path = CACHE, get: Optional[Callable] = None,
         tick: Optional[Callable] = None, pause: float = PAUSE) -> dict:
    """{series: fred.Series}, each fetched once a day. tick(share done) after each one. A series FRED does not give keeps its saved
    copy; one never saved is left out. Only the series' names are sent."""
    import os
    today = today or dt.date.today()
    saved = cache_files.read(cache, {})
    old = [s for s in dict.fromkeys(ids) if (saved.get(s) or {}).get("fetched", "") < today.isoformat()]
    key = fred_key()
    online = get is not None or (key and not os.environ.get("CREDIT_OFFLINE_RATES"))
    get = get or (lambda sid: _get(fred.API.format(what="series/observations", sid=sid, key=key) + f"&observation_start={START}", 15))

    def one(job):
        n, sid = job
        for wait in (0, 6):
            time.sleep(wait or (n % 2) * pause)
            began = time.time()
            try:
                obs = {o["date"]: float(o["value"]) for o in json.loads(get(sid))["observations"] if o["value"] not in ("", ".")}
                time.sleep(max(0.0, 2 * pause - (time.time() - began)))          # two at a time
                return sid, obs
            except Exception:                                    # noqa: BLE001  (busy or offline: once more, then the saved copy)
                continue
        return sid, {}

    if online and old:
        with ThreadPoolExecutor(2) as pool:
            for n, (sid, obs) in enumerate(pool.map(one, enumerate(old)), 1):
                if obs:
                    saved[sid] = {"fetched": today.isoformat(), "obs": obs}
                if tick:
                    tick(n / len(old))
        try:
            cache_files.write(cache, json.dumps(saved))
        except OSError:
            pass
    return {s: fred.Series(s, obs=saved[s]["obs"], fetched=saved[s]["fetched"]) for s in ids if s in saved}


@dataclass
class At:
    """A series as it was known on a day."""
    s: fred.Series
    on: dt.date

    def now(self) -> Optional[tuple]:
        return self.s.on_or_before(self.on)

    def ago(self, months: int, slack: int = 45) -> Optional[float]:
        """The value that many months before the latest one, None when the series does not reach back."""
        n = self.now()
        if not n:
            return None
        y, m, d = (int(x) for x in n[0].split("-"))
        k = y * 12 + m - 1 - months
        day = dt.date(k // 12, k % 12 + 1, min(d, 28))
        got = self.s.on_or_before(day)
        return got[1] if got and (day - dt.date.fromisoformat(got[0])).days <= slack else None

    def change(self, months: int) -> Optional[float]:
        a = self.ago(months)
        return None if a is None else self.now()[1] - a

    def growth(self, months: int = 12) -> Optional[float]:
        """% change."""
        a = self.ago(months)
        return (self.now()[1] / a - 1) * 100 if a else None

    def mean(self, days: int, back: int = 0) -> Optional[float]:
        """The average of the last `days`, `back` days earlier."""
        n = self.now()
        if not n:
            return None
        end = dt.date.fromisoformat(n[0]) - dt.timedelta(days=back)
        a, b = (end - dt.timedelta(days=days)).isoformat(), end.isoformat()
        xs = [v for k, v in self.s.obs.items() if a < k <= b]
        return sum(xs) / len(xs) if xs else None


# ------------------------------------------------------------------------------------------------ signals
@dataclass
class Signal:
    key: str
    group: str
    name: str
    value: float
    score: int                      # -2 be careful ... +2 take more
    happening: str                  # what is happening in the market
    impact: str                     # what it does to our portfolio
    cuts: str = ""                  # the cut-offs, in words
    date: str = ""
    source: str = ""                # a link
    checked: bool = True            # research whose quote was not found on its page is shown, never counted


def score(v: float, cuts: list, top: int) -> int:
    """cuts: [(below this, this score)], rising; `top` from the last one up."""
    return next((s for limit, s in cuts if v < limit), top)


def cut_words(cuts: list, top: int, unit: str = "") -> str:
    return "; ".join(f"below {c:g}{unit}: {s:+d}" for c, s in cuts) + f"; higher: {top:+d}"


def average(signals: list) -> Optional[float]:
    """The groups' average of their signals' averages (-2 to 2); None when nothing is known."""
    groups = {}
    for s in signals:
        if s.checked:
            groups.setdefault(s.group, []).append(s.score)
    avg = {g: sum(v) / len(v) for g, v in groups.items()}
    danger = [avg[g] for g in (ECONOMY, STRESS) if g in avg]
    if danger and sum(danger) / len(danger) < 0:             # cheap prices and low rates never cancel a warning
        avg = {g: v if g in (ECONOMY, STRESS) else min(v, 0.0) for g, v in avg.items()}
    return sum(avg.values()) / len(avg) if avg else None


PAY, ECONOMY, STRESS, RATES, RESEARCH = "Pay for risk", "Economy", "Credit stress", "Interest rates", "Web research"
RESEARCH_B, RESEARCH_BB = "Web research: B", "Web research: BB and BBB"


class _Book:
    """Collects signals, skipping any whose numbers are missing."""

    def __init__(self, data: dict, on: dt.date):
        self.data, self.on, self.out = data, on, []

    def at(self, sid: str) -> Optional[At]:
        s = self.data.get(sid)
        a = At(s, self.on) if s is not None else None
        return a if a and a.now() else None

    def add(self, key, group, name, sid, v, cuts, top, happening, impacts, unit="%"):
        """impacts: (careful, neutral, good) in words."""
        if v is None:
            return
        n = score(v, cuts, top)
        self.out.append(Signal(key, group, name, v, n, happening, impacts[0 if n < 0 else 2 if n > 0 else 1], cut_words(cuts, top, unit),
                               self.at(sid).now()[0], fred.PAGE.format(sid=sid)))


def _way(v: float, up: str = "up", down: str = "down") -> str:
    return up if v >= 0 else down


def market(data: dict, on: dt.date) -> list:
    b = _Book(data, on)
    # ---- pay for risk
    hy = b.at("BAMLH0A0HYM2")
    if hy:
        v, old = hy.now()[1], hy.ago(12)
        b.add("hy", PAY, "High yield spread", "BAMLH0A0HYM2", v, [(3, -2), (3.5, -1), (5, 0), (7, 1)], 2,
              f"High yield bonds pay {v:.2f}% over Treasuries" + (f", against {old:.2f}% a year ago." if old is not None else "."),
              ("That is thin pay: little is left if defaults rise, so we should not stretch for yield.",
               "That is ordinary pay for the risk: enough to own bonds, not enough to load up.",
               "That is generous pay: new bonds we buy now earn more for the same rating."))
    baa = b.at("BAA10Y")
    if baa:
        v = baa.now()[1]
        pct = baa.s.percentile(v, dt.date(2000, 1, 1)) if baa.now()[0] == max(baa.s.obs) else _pct(baa, v)
        b.add("baa", PAY, "BBB-type spread against history", "BAA10Y", pct, [(10, -2), (30, -1), (70, 0), (90, 1)], 2,
              f"Corporate bonds rated Baa (the same as BBB) pay {v:.2f}% over 10-year Treasuries, more than on {pct:.0f}% of the days since 2000.",
              ("Safer corporate bonds are expensive, so Treasuries give up little next to them.",
               "BBB pay is near its usual level: no reason to favor or avoid it.",
               "BBB bonds are cheap against their own history, which helps our safest tranche."), " of 100")
        move = baa.change(6)
        b.add("baa_move", STRESS, "Spread move over six months", "BAA10Y", move, [(-.5, 1), (.25, 0), (.75, -1)], -2,
              f"That spread has moved {move:+.2f} points in six months." if move is not None else "",
              ("Spreads are widening, which lowers the price of every corporate bond we hold.",
               "Spreads are steady, so our bonds' prices are moving mostly with Treasury rates.",
               "Spreads are narrowing, which lifts the price of the bonds we hold."), " points")
    # ---- economy
    u, sahm = b.at("UNRATE"), b.at("SAHMREALTIME")
    if sahm:
        v = sahm.now()[1]
        b.add("sahm", ECONOMY, "Recession signal from jobs (Sahm rule)", "SAHMREALTIME", v, [(.1, 1), (.3, 0), (.5, -1)], -2,
              (f"Unemployment is {u.now()[1]:.1f}%. " if u else "") + f"The Sahm rule reads {v:.2f}; 0.50 has marked the start of past recessions.",
              ("Recessions are when B companies default most, so we should lean to BBB, BB and Treasuries.",
               "Jobs are softening but not signaling a recession yet: worth watching before adding B bonds.",
               "No recession signal from jobs, so most companies should keep earning enough to pay us."), "")
    claims = b.at("ICSA")
    if claims:
        now, old = claims.mean(28), claims.mean(28, 364)
        g = (now / old - 1) * 100 if now and old else None
        b.add("claims", ECONOMY, "New unemployment claims", "ICSA", g, [(-5, 1), (10, 0), (20, -1)], -2,
              f"New unemployment claims average {now / 1000:,.0f},000 a week, {_way(g)} {abs(g):.0f}% from a year ago." if g is not None else "",
              ("Layoffs are climbing. Consumer companies feel it first.", "Layoffs are about where they were: neutral for us.",
               "Layoffs are falling, which supports spending and the consumer bonds we hold."))
    gdp = b.at("GDPC1")
    if gdp:
        g = gdp.growth()
        b.add("gdp", ECONOMY, "Economic growth", "GDPC1", g, [(0, -2), (1, -1), (2.5, 0)], 1,
              f"The economy grew {g:.1f}% over the last year, after inflation." if g is not None else "",
              ("A shrinking or stalling economy cuts the earnings that pay our coupons.",
               "Growth is moderate: enough to service debt, not enough to rescue weak companies.",
               "Solid growth lifts earnings and makes our companies' debt easier to carry."))
    cp = b.at("CP")
    if cp:
        g = cp.growth()
        b.add("profits", ECONOMY, "Corporate profits", "CP", g, [(-10, -2), (0, -1), (5, 0)], 1,
              f"Corporate profits are {_way(g)} {abs(g):.0f}% from a year ago." if g is not None else "",
              ("Falling profits mean thinner interest coverage across the portfolio.", "Flat profits leave coverage about where it was.",
               "Rising profits give companies more room to cover interest and pay down debt."))
    # ---- credit stress
    ccc = b.at("BAMLH0A3HYC")
    if ccc:
        v, old = ccc.now()[1], ccc.ago(12)
        b.add("ccc", STRESS, "Stress in the weakest bonds (CCC)", "BAMLH0A3HYC", v, [(8, 1), (10, 0), (12, -1)], -2,
              f"CCC bonds pay {v:.2f}% over Treasuries" + (f", against {old:.2f}% a year ago." if old is not None else "."),
              ("The weakest companies are losing access to money. We can't buy CCC, but a B bond that is cut falls into that market.",
               "The weakest companies can still borrow, at a price: watch our B bonds for cuts.",
               "Even the weakest companies can borrow, so few should be forced into default."))
    banks = b.at("DRTSCILM")
    if banks:
        v = banks.now()[1]
        b.add("banks", STRESS, "Bank lending standards", "DRTSCILM", v, [(-10, 1), (10, 0), (30, -1)], -2,
              (f"{abs(v):.0f}% more banks are {'tightening' if v >= 0 else 'loosening'} business loan standards than "
               f"{'loosening' if v >= 0 else 'tightening'} them." if abs(v) >= 1 else "As many banks are loosening business loan standards as tightening."),
              ("Tighter banks make it harder to replace a maturing bond or loan. Check the next maturities of our B names.",
               "Banks are lending about as before, so our companies can still lean on their revolvers.",
               "Banks are easing, which gives our companies a second way to refinance."))
    fci = b.at("NFCI")
    if fci:
        v = fci.now()[1]
        b.add("nfci", STRESS, "Financial conditions", "NFCI", v, [(-.5, 1), (-.1, 0), (.3, -1)], -2,
              f"The Chicago Fed's index of financial conditions is {v:+.2f} (0 is average, below 0 is easier than average).",
              ("Money is tighter than usual, which raises the odds of forced selling and wider spreads.",
               "Money is easier than average: the market is open to our companies.",
               "Money is very easy. That helps refinancing now, though easy money is also when weak deals get done."), "")
    vix = b.at("VIXCLS")
    if vix:
        v = vix.mean(30)
        b.add("vix", STRESS, "Market fear (VIX)", "VIXCLS", v, [(15, 1), (20, 0), (30, -1)], -2,
              f"The VIX, the stock market's fear gauge, averaged {v:.0f} over the last month (about 20 is usual).",
              ("Investors are nervous, and high yield falls with stocks when they sell.", "Nerves are normal.",
               "Markets are calm, so our bonds can be sold near their quoted prices."), "")
    late = b.at("DRBLACBS")
    if late:
        v = late.change(12)
        b.add("late", STRESS, "Late business loans", "DRBLACBS", v, [(-.1, 1), (.1, 0), (.4, -1)], -2,
              f"{late.now()[1]:.2f}% of bank loans to companies are late, {v:+.2f} points from a year ago." if v is not None else "",
              ("More companies are missing payments. Defaults in bonds tend to follow.", "Late payments are steady: no new warning.",
               "Fewer companies are missing payments, a good sign for defaults."), " points")
    # ---- rates
    ff = b.at("DFF")
    if ff:
        now, v = ff.mean(14), ff.change(12)
        b.add("fed", RATES, "The Fed's rate", "DFF", v, [(-.25, 1), (.25, 0), (1.5, -1)], -2,
              f"The Fed's rate is about {now:.2f}%, {v:+.2f} points from a year ago." if v is not None else "",
              ("Rising rates lower the price of bonds we own and make each refinancing cost more.",
               "The Fed is on hold, so refinancing costs are not being pushed either way.",
               "Falling rates lift our bonds' prices and cut our companies' interest cost, though more bonds may be called."), " points")
    pce = b.at("PCEPILFE")
    if pce:
        v = pce.growth()
        b.add("inflation", RATES, "Inflation", "PCEPILFE", v, [(2.3, 1), (3, 0), (4, -1)], -2,
              f"Inflation without food and energy is {v:.1f}% a year; the Fed wants 2%." if v is not None else "",
              ("Inflation this high keeps rates up, which hurts our longer bonds most.", "Inflation is above target but not alarming: rate cuts may take a while.",
               "Inflation is near target, which gives the Fed room to cut."))
    five, three = b.at("DGS5"), b.at("DGS3MO")
    if five and pce and pce.growth() is not None:
        v = five.now()[1] - pce.growth()
        b.add("wait", RATES, "What Treasuries pay after inflation", "DGS5", v, [(0, 2), (1, 1), (1.75, 0)], -1,
              f"The 5-year Treasury pays {five.now()[1]:.2f}%, about {v:.1f} points more than inflation"
              + (f"; 3-month bills pay {three.now()[1]:.2f}%." if three else "."),
              ("We are paid to wait: Treasuries earn a real return with no default risk, so a bond has to beat that.",
               "Treasuries pay a fair return while we look for bonds.", "Treasuries barely keep up with inflation, so holding many of them costs us."),
              " points")
    curve = b.at("T10Y3M")
    if curve:
        v = curve.mean(30)
        b.add("curve", RATES, "Yield curve", "T10Y3M", v, [(-.5, -2), (0, -1), (1, 0)], 1,
              f"10-year Treasuries pay {abs(v):.2f} points {'more' if v >= 0 else 'less'} than 3-month bills.",
              ("When short rates are above long rates, a recession has often followed within two years.",
               "The curve is fairly flat: no clear message about the economy.", "A normal, rising curve: no recession warning here."), " points")
    return b.out


def _pct(a: At, v: float) -> Optional[float]:
    xs = [x for k, x in a.s.obs.items() if k <= a.on.isoformat()]
    return 100.0 * sum(x < v for x in xs) / len(xs) if xs else None


def default_rates() -> dict:
    """{"BBB": % defaulting in the first year, ...} from S&P's table."""
    d = json.loads(RATES_FILE.read_text(encoding="utf-8"))["by_category"]["rates"]
    return {k: d[k][0] for k in ("BBB", "BB", "B")}


def after_losses(data: dict, on: dt.date) -> dict:
    """{tranche: (spread, spread left after an average first year of default losses, yield)} in %."""
    out, rates = {}, default_rates()
    for t, oas, ey in (("BBB", "BAMLC0A4CBBB", "BAMLC0A4CBBBEY"), ("BB", "BAMLH0A1HYBB", "BAMLH0A1HYBBEY"), ("B", "BAMLH0A2HYB", "BAMLH0A2HYBEY")):
        s, y = data.get(oas), data.get(ey)
        a = At(s, on).now() if s else None
        if a:
            e = At(y, on).now() if y else None
            out[t] = (a[1], a[1] - rates[t] * LOSS, e[1] if e else None)
    return out


STEP_B, STEP_BB, WARNING = "BB to B", "BBB to BB", "B's own risks"


def tranches(data: dict, on: dt.date) -> list:
    """Signals about the steps between the tranches: + means the riskier one of the two."""
    b, net = _Book(data, on), after_losses(data, on)
    if "B" in net and "BB" in net:
        v = net["B"][1] - net["BB"][1]
        b.add("b_over_bb", STEP_B, "Extra pay for B over BB", "BAMLH0A2HYB", v, [(.25, -2), (.75, -1), (1.5, 0), (2.5, 1)], 2,
              f"B bonds pay {net['B'][0]:.2f}% over Treasuries and BB {net['BB'][0]:.2f}%. After an average year of defaults, B keeps {v:.2f} points more.",
              ("B's extra pay is mostly used up by its defaults, so a BB bond is the better deal for us.",
               "B is paid fairly for its extra defaults: fine for names we know well.",
               "B is paid well for its extra defaults, so a strong B pitch is worth more than usual."), " points")
    if "BB" in net and "BBB" in net:
        v = net["BB"][1] - net["BBB"][1]
        b.add("bb_over_bbb", STEP_BB, "Extra pay for BB over BBB", "BAMLH0A1HYBB", v, [(.25, -2), (.5, -1), (1.25, 0), (2, 1)], 2,
              f"BB bonds pay {net['BB'][0]:.2f}% over Treasuries and BBB {net['BBB'][0]:.2f}%. After an average year of defaults, BB keeps {v:.2f} points more.",
              ("The step down to BB earns little extra, so BBB is the better home for new money.",
               "BB is paid fairly for stepping below investment grade: keep it our core.",
               "BB is paid well for stepping below investment grade: the best place for new money."), " points")
    for t, sid, group in (("B", "BAMLH0A2HYB", STEP_B), ("BB", "BAMLH0A1HYBB", STEP_BB)):
        a = b.at(sid)
        if a and len(a.s.obs) > 200:
            p, v = _pct(a, a.now()[1]), a.now()[1]
            b.add(f"{t.lower()}_range", group, f"{t} spread in its own range", sid, p, [(20, -1), (80, 0)], 1,
                  f"{t} spreads are {v:.2f}%, wider than on {p:.0f}% of days in the last {fred.SPREAD_YEARS} years (all FRED gives).",
                  (f"{t} bonds are expensive against their recent past: more to lose than to gain.",
                   f"{t} bonds are neither cheap nor expensive against their recent past.",
                   f"{t} bonds are cheap against their recent past: new buys lock in more pay."), " of 100")
    ccc = b.at("BAMLH0A3HYC")
    if ccc:
        v, old = ccc.now()[1], ccc.ago(12)
        b.add("ccc_step", WARNING, "The step below B", "BAMLH0A3HYC", v, [(8, 1), (10, 0), (12, -1)], -2,
              f"CCC bonds, one step below B, pay {v:.2f}% over Treasuries" + (f", against {old:.2f}% a year ago." if old is not None else "."),
              ("A B bond that is cut to CCC would lose a lot of its price. Keep to B+ and B names with no near maturity.",
               "A cut from B to CCC would hurt, but the market is not in panic.", "The market is treating weak companies gently, so a cut would cost less than usual."))
    ey = b.at("BAMLH0A2HYBEY")
    if ey:
        v = ey.change(12)
        b.add("b_cost", WARNING, "What B companies pay to borrow", "BAMLH0A2HYBEY", v, [(-.5, 1), (.75, 0), (2.5, -1)], -2,
              f"B companies now pay about {ey.now()[1]:.2f}% on new bonds, {v:+.2f} points from a year ago." if v is not None else "",
              ("B companies with debt due soon must replace cheap bonds with expensive ones. Check each B name's maturities.",
               "Borrowing costs for B companies are steady.", "Refinancing is getting cheaper for B companies, which lowers their default risk."), " points")
    return b.out


# ------------------------------------------------------------------------------------------------ targets
def _tilt(avg: Optional[float], most: float = TILT) -> int:
    """Whole points to move: an average of +1 or more moves the full `most`."""
    return 0 if avg is None else round(max(-1.0, min(1.0, avg)) * most)


def mix_target(signals: list) -> dict:
    """Whole percents of the portfolio, adding to 100, none above its maximum."""
    avg = average(signals)
    bonds = min(MIX_START[A.BONDS] + _tilt(avg), round(A.MIX_MAX[A.BONDS] * 100))
    cash = min(MIX_START[A.CASH] - _tilt(avg, CASH_SWING), round(A.MIX_MAX[A.CASH] * 100))
    treasuries = 100 - bonds - cash
    over = treasuries - round(A.MIX_MAX[A.TREASURIES] * 100)
    if over > 0:                                             # only if the maximums are changed: the rest goes to bonds
        bonds, treasuries = bonds + over, treasuries - over
    return {A.BONDS: bonds, A.TREASURIES: treasuries, A.CASH: cash}


def tranche_target(market_signals: list, own: list) -> dict:
    """Whole percents of the bonds, adding to 100. B moves with its own signals and the market as a whole; then BB against BBB."""
    whole = average([s for s in market_signals if s.group != PAY])
    half = lambda xs: _mean([average(xs), whole])                                          # noqa: E731
    most = {k: round(v * 100) for k, v in A.TRANCHE_MAX.items()}
    b = max(0, min(TRANCHE_START["B"] + _tilt(half([s for s in own if s.group not in (STEP_BB, RESEARCH_BB)])), most["B"]))
    rest = 100 - b
    bb = round(rest * TRANCHE_START["BB"] / (TRANCHE_START["BB"] + TRANCHE_START["BBB"])) + _tilt(half([s for s in own if s.group in (STEP_BB, RESEARCH_BB)]))
    bb = max(rest - most["BBB"], min(bb, most["BB"]))
    return {"BBB": rest - bb, "BB": bb, "B": b}


def _mean(xs: list) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None
