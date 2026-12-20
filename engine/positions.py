"""Milestone 19 part B: watching a bond after the fund buys it ("Monitor a position").

A holding keeps what the team saw at the pitch: the call, its top reasons, fair value, YTW and price, the team
model's numbers (covenant headroom, FCCR, leverage, debt room, liquidity, recovery, secured debt, rating) and the
same figures worked out from SEC EDGAR's tagged numbers for the same last 12 months. A check works the SEC figures
out again from the latest 10-Q or 10-K, so pitch and now are compared like for like (the team's model and SEC's tags
define EBITDA a little differently), lists the filings since the last check (flagging the 8-K items that matter to
bondholders), raises the alerts the plan sets, and marks each reason of the call still holds / weaker / broken. It
only suggests: the team decides. No AI is used.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from . import model_build as mb

FOLDER = Path(__file__).resolve().parent.parent / "data" / "positions"
SECURED_TAGS = frozenset({"SecuredDebt", "SecuredLongTermDebt", "SecuredDebtCurrent"})

# the 8-K items that matter to bondholders (SEC's item numbers)
WATCH_ITEMS = {"2.03": "new debt or other obligation", "2.01": "an acquisition or sale of assets",
               "2.04": "a default or acceleration (triggering event)", "5.02": "a change of directors or officers",
               "1.03": "bankruptcy or receivership", "2.06": "an impairment", "4.02": "restated financial statements"}

# the alerts (the plan's thresholds)
HEADROOM_MIN = 0.25          # covenant headroom under 25%
FCCR_DROP, FCCR_FLOOR = 0.5, 2.0
LEVERAGE_RISE = 0.5
PRICE_DROP = 5.0             # points
LIQUIDITY_YEARS = 2          # liquidity below the next 2 years of maturities

# each figure: (label, kind, which way is better for us)
FIGURES = {
    "headroom": ("Covenant headroom (tightest test)", "pct", "high"),
    "fccr": ("FCCR: (EBITDA - capex) / interest", "x", "high"),
    "leverage": ("Total debt / EBITDA", "x", "low"),
    "net_leverage": ("Net debt / EBITDA", "x", "low"),
    "debt_room": ("Debt room under the tightest leverage test ($mm)", "mm", "low"),
    "liquidity": ("Liquidity: cash + undrawn revolver ($mm)", "mm", "high"),
    "secured": ("Secured debt ($mm)", "mm", "low"),
    "recovery": ("Recovery (S&P method, at the pitch)", "pct100", "high"),
    "price": ("Bond price", "px", "high"),
    "rating": ("Rating", "text", ""),
}
RATING_ORDER = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B",
                "B-", "CCC+", "CCC", "CCC-", "CC", "C", "D"]


@dataclass
class Holding:
    company: str
    bond: str
    cik: int = 0
    ticker: str = ""
    cusip: str = ""
    call: str = ""                                   # Buy / Hold / Sell
    reasons: list = field(default_factory=list)       # the call's top 3 reasons
    fair_value: Optional[float] = None
    ytw: Optional[float] = None                       # %
    price: Optional[float] = None
    saved_on: str = ""
    pitch_model: dict = field(default_factory=dict)  # the team model's figures at the pitch (FIGURES keys)
    pitch_sec: dict = field(default_factory=dict)    # the same figures from SEC's numbers at the pitch
    covenant: dict = field(default_factory=dict)     # the tightest test: {"family", "direction", "limit", "name"}
    revolver: float = 0.0                            # the revolver's size ($mm), for liquidity
    maturities: dict = field(default_factory=dict)   # {year: $mm maturing}, from the pitch's debt table
    last_check: str = ""
    last_seen: str = ""                              # the newest filing date seen at the last check

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1)

    @staticmethod
    def from_json(text: str) -> "Holding":
        raw = json.loads(text)
        known = {k: v for k, v in raw.items() if k in Holding.__dataclass_fields__}
        if not known.get("company") or "bond" not in known:
            raise ValueError("this file is not a saved holding (it has no company and bond)")
        return Holding(**known)

    @property
    def key(self) -> str:
        return re.sub(r"[^a-z0-9]+", "_", f"{self.company} {self.bond}".lower()).strip("_") or "holding"


def save(h: Holding, folder: Path = FOLDER) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{h.key}.json"
    path.write_text(h.to_json(), encoding="utf-8")
    return path


def load_all(folder: Path = FOLDER) -> list:
    out = []
    for p in sorted(Path(folder).glob("*.json")) if Path(folder).exists() else []:
        try:
            out.append(Holding.from_json(p.read_text(encoding="utf-8")))
        except (ValueError, TypeError, OSError):
            continue
    return out


def remove(h: Holding, folder: Path = FOLDER) -> None:
    try:
        (Path(folder) / f"{h.key}.json").unlink()
    except OSError:
        pass


# ------------------------------------------------------------------------------------------------ the figures

def _h(b: mb.Build, key: str, c: str) -> Optional[float]:
    v = b.hist.get(key, {}).get(c)
    return None if v is None else v / 1000.0


def ratio_value(family: str, debt: float, cash: float, secured: Optional[float], ebitda: float,
                interest: Optional[float]) -> Optional[float]:
    if not ebitda or ebitda <= 0:
        return None
    if family == "coverage":
        return ebitda / interest if interest else None
    if family == "secured_leverage":
        return None if secured is None else (secured - cash) / ebitda
    if family == "gross_leverage":
        return debt / ebitda
    return (debt - cash) / ebitda                     # total_leverage (net of cash)


def headroom(value: Optional[float], limit: Optional[float], direction: str) -> Optional[float]:
    if value is None or not limit:
        return None
    return 1 - value / limit if direction == "max" else 1 - limit / value if value else None


def sec_figures(b: mb.Build, covenant: dict, revolver: float = 0.0, secured: Optional[float] = None) -> dict:
    """The figures from SEC's tagged numbers for the build's last 12 months (or latest fiscal year): EBITDA as in the
    competitor table (EBIT + D&A + one-offs + stock pay), debt excluding leases, the team's FCCR, liquidity (cash +
    the undrawn revolver), and headroom and debt room against the pitch's tightest test."""
    cols = mb._cols(b.years)
    ltm = b.hist.get("revenue", {}).get(mb.LTM) is not None and b.ltm_end != b.years[-1]
    c = mb.LTM if ltm else cols[-1]
    g = lambda k: _h(b, k, c)                                        # noqa: E731
    ebit, dna = g("ebit"), g("dna") or 0.0
    ebitda = None if ebit is None else ebit + dna + (g("addbacks") or 0.0) + (g("sbc") or 0.0)
    debt = sum(g(k) or 0.0 for k in ("st_debt", "revolver", "lt_debt"))
    cash = g("cash") or 0.0
    interest = -(g("int_expense") or 0.0) or None
    capex = abs(g("capex") or 0.0)
    out = {"period": f"LTM to {b.ltm_end}" if ltm else f"FY {b.years[-1][:4]}", "ebitda": ebitda, "debt": debt,
           "cash": cash, "interest": interest}
    good = ebitda is not None and ebitda > 0
    out["leverage"] = debt / ebitda if good else None
    out["net_leverage"] = (debt - cash) / ebitda if good else None
    out["fccr"] = (ebitda - capex) / interest if good and interest else None
    drawn = g("revolver") or 0.0
    out["liquidity"] = cash + max((revolver or 0.0) - drawn, 0.0)
    out["secured"] = secured
    fam, lim, dirn = covenant.get("family"), covenant.get("limit"), covenant.get("direction", "max")
    if fam and lim:
        v = ratio_value(fam, debt, cash, secured, ebitda or 0.0, interest)
        out["covenant_value"] = v
        out["headroom"] = headroom(v, lim, dirn)
        if dirn == "max" and fam != "coverage" and good:
            base = {"secured_leverage": (secured or 0.0) - cash, "gross_leverage": debt}.get(fam, debt - cash)
            out["debt_room"] = max(lim * ebitda - base, 0.0)
    return out


# ------------------------------------------------------------------------------------------------ what changed

@dataclass
class Change:
    key: str
    label: str
    pitch: Optional[float]
    now: Optional[float]
    worse: Optional[bool]          # None: no change or not comparable
    reading: str


def show(v, kind: str) -> str:
    if v is None:
        return "n.a."
    if kind == "text":
        return str(v)
    if kind == "pct":
        return f"{v * 100:.0f}%"
    if kind == "pct100":
        return f"{v:.1f}%"
    if kind == "x":
        return f"{v:.2f}x"
    if kind == "px":
        return f"{v:.2f}"
    return f"${v:,.0f}mm"


def compare(pitch: dict, now: dict) -> list:
    """[Change] for each figure that has a pitch and a now value: the plain reading says whether it is worse for us."""
    out = []
    for key, (label, kind, better) in FIGURES.items():
        a, b = pitch.get(key), now.get(key)
        if a is None or b is None:
            continue
        if kind == "text":
            worse = rating_cut(a, b)
            moved = a != b
            reading = (f"{label} moved from {a} to {b}: " + ("worse for us." if worse else "better for us.")
                       if moved else f"{label} unchanged at {a}.")
            out.append(Change(key, label, None, None, worse if moved else None, reading))
            continue
        tiny = {"pct": 0.005, "pct100": 0.05, "x": 0.005, "px": 0.005}.get(kind, 0.5)
        if abs(b - a) < tiny:
            out.append(Change(key, label, a, b, None, f"{label} unchanged at {show(b, kind)}."))
            continue
        up = b > a
        worse = (not up) if better == "high" else up if better == "low" else None
        verb = "rose" if up else "fell"
        out.append(Change(key, label, a, b, worse, f"{label} {verb} from {show(a, kind)} to {show(b, kind)}: "
                          + ("worse for us." if worse else "better for us." if worse is False else "")))
    return out


def rating_cut(before: str, after: str) -> bool:
    a, b = (re.sub(r"[^A-Z+-]", "", str(x).upper().split("/")[-1].strip()) for x in (before, after))
    return a in RATING_ORDER and b in RATING_ORDER and RATING_ORDER.index(b) > RATING_ORDER.index(a)


def filings_since(filings: list, since: str) -> list:
    """[(filing, [why it matters])] for the 10-Qs, 10-Ks and 8-Ks filed after `since`, newest first."""
    out = []
    for f in filings:
        if since and f.filed <= since:
            continue
        if not f.form.startswith(("10-Q", "10-K", "8-K")):
            continue
        why = [f"{i.strip()}: {WATCH_ITEMS[i.strip()]}" for i in (f.items or "").split(",") if i.strip() in WATCH_ITEMS]
        out.append((f, why))
    return sorted(out, key=lambda x: x[0].filed, reverse=True)


def maturing(maturities: dict, today: dt.date, years: int = LIQUIDITY_YEARS) -> float:
    return sum(v or 0.0 for y, v in maturities.items() if today.year <= int(y) < today.year + years)


@dataclass
class Alert:
    key: str
    text: str


def alerts(h: Holding, now: dict, filings: list, today: Optional[dt.date] = None,
           price_now: Optional[float] = None, rating_now: str = "") -> list:
    """[Alert], red at the top of the check."""
    today = today or dt.date.today()
    p = h.pitch_sec
    out = []
    hr = now.get("headroom")
    if hr is not None and hr < HEADROOM_MIN:
        out.append(Alert("headroom", f"Covenant headroom is {hr:.0%}, under {HEADROOM_MIN:.0%}"
                                     f" ({h.covenant.get('name') or 'the tightest test'})."))
    f0, f1 = p.get("fccr"), now.get("fccr")
    if f1 is not None and (f1 < FCCR_FLOOR or (f0 is not None and f0 - f1 > FCCR_DROP)):
        out.append(Alert("fccr", f"FCCR is {f1:.2f}x" + (f", down from {f0:.2f}x at the pitch" if f0 is not None
                                                          else "") + (f", under {FCCR_FLOOR:.1f}x" if f1 < FCCR_FLOOR
                                                                      else "") + "."))
    l0, l1 = p.get("leverage"), now.get("leverage")
    if l0 is not None and l1 is not None and l1 - l0 > LEVERAGE_RISE:
        out.append(Alert("leverage", f"Leverage rose from {l0:.2f}x to {l1:.2f}x, more than {LEVERAGE_RISE:.1f}x."))
    s0, s1 = p.get("secured"), now.get("secured")
    new_debt_8k = [f for f, why in filings if any(w.startswith("2.03") for w in why)]
    if s0 is not None and s1 is not None and s1 > s0 + 1:
        out.append(Alert("secured", f"Secured debt rose from ${s0:,.0f}mm to ${s1:,.0f}mm: debt that ranks ahead of "
                                    "us (the priming risk)."))
    if new_debt_8k:
        out.append(Alert("secured", f"New debt reported in an 8-K (item 2.03) filed {new_debt_8k[0].filed}: check "
                                    "whether it is secured, which would rank ahead of us."))
    due = maturing(h.maturities, today)
    liq = now.get("liquidity")
    if liq is not None and due > 0 and liq < due:
        out.append(Alert("liquidity", f"Liquidity of ${liq:,.0f}mm is below the ${due:,.0f}mm maturing in the next "
                                      f"{LIQUIDITY_YEARS} years."))
    if price_now is not None and h.price is not None and h.price - price_now > PRICE_DROP:
        out.append(Alert("price", f"The price fell {h.price - price_now:.2f} points since purchase "
                                  f"({h.price:.2f} to {price_now:.2f})."))
    if rating_now and h.pitch_model.get("rating") and rating_cut(h.pitch_model["rating"], rating_now):
        out.append(Alert("rating", f"Rating cut from {h.pitch_model['rating']} to {rating_now}."))
    if any(w.startswith(("2.04", "1.03")) for _, why in filings for w in why):
        out.append(Alert("default", "An 8-K reports a default, acceleration or bankruptcy: read it now."))
    return out


# which figures each reason of the call rests on, by its words
REASON_WORDS = [("leverage", r"leverag|deleverag|debt.{0,20}ebitda|net debt"),
                ("fccr", r"fccr|coverage|interest"),
                ("liquidity", r"liquidity|cash|revolver|maturit|refinanc"),
                ("headroom", r"covenant|headroom"),
                ("secured", r"secured|lien|prim|ranks?"),
                ("recovery", r"recover"),
                ("price", r"price|spread|yield|cheap|value|ytw")]


def thesis_check(reasons: list, changes: list, alert_list: list) -> tuple:
    """([(reason, "still holds" | "weaker" | "broken", why)], suggested action). A reason is broken when a figure it
    rests on raised an alert, weaker when one got worse, else it still holds; one that names no figure is judged on
    all of them."""
    worse = {c.key for c in changes if c.worse}
    alarmed = {a.key for a in alert_list}
    out = []
    for r in reasons:
        keys = {k for k, pat in REASON_WORDS if re.search(pat, r, re.I)} or set(FIGURES)
        if keys & alarmed:
            out.append((r, "broken", ", ".join(sorted(keys & alarmed)) + " raised an alert"))
        elif keys & worse:
            out.append((r, "weaker", ", ".join(sorted(keys & worse)) + " got worse"))
        else:
            out.append((r, "still holds", "nothing it rests on got worse"))
    broken = sum(1 for _, s, _ in out if s == "broken")
    if broken >= 2 or "default" in alarmed:
        action = "consider selling"
    elif alert_list or any(s != "still holds" for _, s, _ in out):
        action = "review"
    else:
        action = "keep"
    return out, action
