"""Position monitoring (Milestone 19 part B): keep an eye on a bond the fund already owns.

When the team buys a bond, the app saves a "holding": the call, its top reasons, the price paid and the numbers
at the pitch. Later, one check compares those numbers with the latest quarter on SEC EDGAR, lists the new filings
since the last check (flagging the 8-K items that matter for bondholders), and says whether the thesis still holds.

    Holding, Snapshot, Reason               the saved position (one JSON file per holding in data/positions/)
    to_bytes(holdings) / from_bytes(raw)    the download/upload file (several holdings, versioned): the copy to keep
    save(holding, folder) / load_all(folder) / from_json(text)   local convenience only
    load_facts(cik, fetch)                  SEC company facts with the secured-debt tags kept (own cache folder)
    snapshot_from_sec(facts, ...)           the latest quarter's figures SEC's tagged numbers can give
    new_filings(cik, since)                 10-Q, 10-K and 8-K filed after `since`, 8-K items flagged
    compare(holding, now, filings, price)   -> Check: what changed, alerts, thesis check, suggested action

Units: money in $ millions; covenant headroom and recovery in percent (0-100); leverage and FCCR as multiples (x).
A figure that could not be found is None and is shown as "not available", never guessed. Pure Python, no
Streamlit, no AI: the check only reads the same free SEC sources as the rest of the app.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Callable, Optional

from . import model_build as mb
from . import peers
from . import sec_facts as sf
from . import sec_filings as sfl

FOLDER = Path(__file__).resolve().parent.parent / "data" / "positions"
# SEC facts for holdings, saved apart from data/sec_facts/ so the model's trimmed copies are left alone
FACTS_CACHE = Path(__file__).resolve().parent.parent / "data" / "positions_sec"
SECURED_TAGS = ["SecuredDebt", "SecuredLongTermDebt", "SecuredDebtCurrent"]
CALLS = ("BUY", "HOLD", "SELL")

# Alert thresholds (from the approved plan, Milestone 19 part B)
HEADROOM_FLOOR = 25.0          # covenant headroom under 25%
FCCR_DROP = 0.5                # FCCR down more than 0.5x ...
FCCR_FLOOR = 2.0               # ... or under 2.0x
LEVERAGE_RISE = 0.5            # leverage up more than 0.5x
PRICE_DROP = 5.0               # price down more than 5 points since purchase

# What an 8-K item means for a bondholder, in plain English (SEC Form 8-K item numbers)
WATCH_ITEMS = {
    "1.03": "Bankruptcy or receivership: the most serious event for bondholders",
    "2.01": "Asset sale or acquisition completed: check where the cash goes and whether debt changes",
    "2.03": "New debt or another direct financial obligation: check whether it is secured and ranks ahead of us",
    "2.04": "Triggering event: debt accelerated or a default under a debt agreement",
    "5.02": "Leadership change (CEO, CFO or directors)",
}
SERIOUS_ITEMS = ("1.03", "2.04")          # these alone suggest "consider selling"

# S&P's scale, best first. Notch 0 is AAA; a bigger number is a worse rating
SP_SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-",
            "CCC+", "CCC", "CCC-", "CC", "C", "SD", "D"]


# ----------------------------------------------------------------------------------------------- the saved holding
@dataclass
class Snapshot:
    """The figures that matter to a bondholder, on one date (at the pitch, or now)."""
    headroom_pct: Optional[float] = None       # covenant headroom of the tightest covenant, %
    fccr: Optional[float] = None               # fixed charge coverage, x (from SEC: (Adj. EBITDA - capex) / interest)
    leverage: Optional[float] = None           # net debt / EBITDA, x
    debt_room: Optional[float] = None          # debt the covenants still allow, $mm
    liquidity: Optional[float] = None          # cash (+ undrawn revolver when known), $mm
    maturities_2y: Optional[float] = None      # debt due in the next 2 years, $mm
    recovery_pct: Optional[float] = None       # expected recovery on our bond, %
    secured_debt: Optional[float] = None       # debt that ranks ahead of unsecured bonds, $mm
    total_debt: Optional[float] = None         # $mm
    interest_coverage: Optional[float] = None  # Adj. EBITDA / interest, x
    rating: str = ""                           # S&P issuer rating, e.g. "BB+"
    last_filing: str = ""                      # newest SEC filing date the figures were read from (ISO date)
    period_end: str = ""                       # the quarter (or year) the figures are for
    notes: list = field(default_factory=list)  # what to keep in mind about these figures


@dataclass
class Reason:
    """One of the call's top reasons, tied to the figure it rests on (a Snapshot field name, or "price")."""
    text: str
    figure: str = ""


@dataclass
class Holding:
    company: str
    ticker: str
    cik: str
    cusip: str
    bond: str                                  # e.g. "7.125% Senior Notes due 2031"
    call: str                                  # BUY / HOLD / SELL
    reasons: list = field(default_factory=list)          # up to 3 Reason
    purchase_date: str = ""
    purchase_price: Optional[float] = None     # clean price, points
    ytw: Optional[float] = None                # yield to worst at purchase, %
    fair_value: Optional[float] = None         # fair value price at the pitch, points
    pitch: Snapshot = field(default_factory=Snapshot)
    last_checked: str = ""                     # the last check's date: new filings are looked for after it
    plan: dict = field(default_factory=dict)   # the pitch's yearly projections (engine/pitch_score.plan_from_models)

    def __post_init__(self):
        self.call = (self.call or "").strip().upper()
        self.reasons = [r if isinstance(r, Reason) else Reason(**r) if isinstance(r, dict) else Reason(str(r))
                        for r in (self.reasons or [])][:3]
        self.plan = self.plan if isinstance(self.plan, dict) else {}
        if isinstance(self.pitch, dict):
            self.pitch = _snapshot(self.pitch)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @property
    def file_name(self) -> str:
        """e.g. XPO_98379KAB8.json: one file per ticker and CUSIP."""
        name = "_".join(p for p in (self.ticker, self.cusip) if p) or self.company or "holding"
        return re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-") + ".json"


def _snapshot(d: dict) -> Snapshot:
    known = {f.name for f in fields(Snapshot)}
    return Snapshot(**{k: v for k, v in d.items() if k in known})


def from_json(text) -> Holding:
    """A holding from its saved file (text or bytes), e.g. one a teammate downloaded and passed around."""
    d = json.loads(text.decode("utf-8") if isinstance(text, bytes) else text)
    known = {f.name for f in fields(Holding)}
    return Holding(**{k: v for k, v in d.items() if k in known})


FILE_KIND = "credit-wizard-holdings"
FILE_VERSION = 1


def to_bytes(holdings) -> bytes:
    """The download file: one holding or a list of them, as JSON with a version number. This file is the main
    way to keep holdings (Streamlit Cloud forgets saved files when it restarts): the team downloads it, passes it
    around and uploads it again."""
    hs = [holdings] if isinstance(holdings, Holding) else list(holdings)
    doc = {"kind": FILE_KIND, "version": FILE_VERSION, "holdings": [asdict(h) for h in hs]}
    return json.dumps(doc, indent=2).encode("utf-8")


def from_bytes(raw) -> list:
    """The holdings in an uploaded file (bytes or text). Also reads a single holding saved on its own.
    Raises ValueError, in plain English, when the file is not a holdings file or is from a newer app."""
    try:
        d = json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw)
    except ValueError as e:
        raise ValueError("This is not a holdings file (it isn't readable JSON).") from e
    if isinstance(d, dict) and "holdings" in d:
        if int(d.get("version", 1)) > FILE_VERSION:
            raise ValueError("This holdings file was made by a newer version of the app: update the app first.")
        items = d["holdings"]
    elif isinstance(d, dict) and "company" in d:
        items = [d]                                      # one holding saved on its own (save() / to_json())
    elif isinstance(d, list):
        items = d
    else:
        raise ValueError("This is not a holdings file.")
    known = {f.name for f in fields(Holding)}
    try:
        return [Holding(**{k: v for k, v in x.items() if k in known}) for x in items]
    except (TypeError, AttributeError) as e:
        raise ValueError("A holding in this file is missing its company, ticker, CIK, CUSIP, bond or call.") from e


def save(holding: Holding, folder: Path = FOLDER) -> Path:
    """Local convenience only (a teammate's own computer): Streamlit Cloud forgets these files on restart, so the
    download file (to_bytes) is the copy to keep."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / holding.file_name
    path.write_text(holding.to_json(), encoding="utf-8")
    return path


def load_all(folder: Path = FOLDER) -> list:
    """Every saved holding, by company name. A damaged file is skipped."""
    out = []
    for path in sorted(Path(folder).glob("*.json")):
        try:
            out.append(from_json(path.read_text(encoding="utf-8")))
        except (ValueError, TypeError):
            continue
    return sorted(out, key=lambda h: (h.company.lower(), h.cusip))


# ----------------------------------------------------------------------------------------------- the latest numbers
def load_facts(cik, fetch: bool = True, cache: Path = FACTS_CACHE) -> tuple:
    """(Facts or None, message): SEC company facts with the model's tags plus the secured-debt tags. Saved in its own
    folder because the model's copies are trimmed to its own tags."""
    return sf.load(cik, fetch=fetch, cache=cache, keep=mb.KEEP_TAGS | set(SECURED_TAGS))


def _secured(facts, day: str) -> Optional[float]:
    got = facts.instant(["SecuredDebt"], day)
    if got is not None:
        return got.value / 1e6
    parts = [facts.instant([t], day) for t in ("SecuredLongTermDebt", "SecuredDebtCurrent")]
    parts = [p.value for p in parts if p is not None]
    return sum(parts) / 1e6 if parts else None


def snapshot_from_sec(facts, ticker: str = "", undrawn_revolver: Optional[float] = None,
                      today: Optional[dt.date] = None) -> Snapshot:
    """The latest quarter's figures from SEC's tagged numbers (the last twelve months to the newest 10-Q, or the
    latest fiscal year): leverage, FCCR, interest coverage, cash, total and secured debt, debt due in 2 years.
    Covenant headroom, debt room, recovery and the rating need the covenant terms or a rating agency, so they stay
    None here: the app fills them from its own calculations. undrawn_revolver ($mm) is added to cash when known."""
    b = mb.gather(facts, ticker, today=today)
    fig = peers.figures(b)
    v = fig.values
    notes = list(fig.notes)
    liquidity = v.get("cash")
    if liquidity is not None and undrawn_revolver:
        liquidity += undrawn_revolver
    elif liquidity is not None:
        notes.append("Liquidity is cash only: SEC's tagged numbers don't show the undrawn revolver.")
    due = [m for m in b.maturities[:2] if m is not None]
    secured = _secured(facts, b.ltm_end)
    if secured is None:
        notes.append("The filing does not tag secured debt separately: check the debt note.")
    last = max((x.get("filed", "") for xs in facts._f.values() for x in xs), default="")
    return Snapshot(
        fccr=v.get("fccr"), leverage=v.get("net_lev"), liquidity=liquidity,
        maturities_2y=sum(due) / 1000.0 if due else None,          # model_build keeps $000s
        secured_debt=secured, total_debt=v.get("debt"), interest_coverage=v.get("coverage"),
        last_filing=last, period_end=b.ltm_end, notes=notes)


# ----------------------------------------------------------------------------------------------- new filings
@dataclass
class NewFiling:
    form: str
    filed: str
    period: str
    items: list                       # 8-K item numbers, e.g. ["2.03", "9.01"]
    flags: list                       # [(item, plain-English meaning)] for the items that matter to bondholders
    link: str
    label: str

    @property
    def serious(self) -> bool:
        return any(i in SERIOUS_ITEMS for i, _ in self.flags)


def new_filings(cik, since: str, cache: Optional[Path] = None,
                download: Optional[Callable[[str], bytes]] = None) -> list:
    """10-Q, 10-K and 8-K filings filed after `since` (an ISO date), newest first, with links. SEC's list of
    filings is saved and read again at most once a day; without a connection the saved copy is used. Raises
    sec_filings.SecError (plain English) when SEC can't be reached and nothing is saved."""
    forms = ("10-K", "10-K/A", "10-KT", "10-Q", "10-Q/A", "8-K", "8-K/A")
    out = []
    for f in sfl.filings(cik, forms=forms, since=since or None, cache=cache, download=download):
        if since and f.filed <= since:
            continue
        items = [i.strip() for i in f.items.split(",") if i.strip()]
        flags = [(i, WATCH_ITEMS[i]) for i in items if i in WATCH_ITEMS] if f.form.startswith("8-K") else []
        link = sfl.ARCHIVE.format(cik=int(cik), acc=f.acc, name=f.primary)
        out.append(NewFiling(f.form, f.filed, f.period, items, flags, link, f.label()))
    return out


# ----------------------------------------------------------------------------------------------- the comparison
# (Snapshot field, name, how to show it, True when higher is better for bondholders, change that counts as "moved")
FIGURES = [
    ("headroom_pct", "Covenant headroom (lowest)", "pct", True, 1.0),
    ("fccr", "FCCR", "x", True, 0.05),
    ("leverage", "Leverage (net debt / EBITDA)", "x", False, 0.05),
    ("interest_coverage", "Interest coverage", "x", True, 0.05),
    ("debt_room", "Debt room under the covenants", "mm", True, 1.0),
    ("liquidity", "Liquidity", "mm", True, 1.0),
    ("maturities_2y", "Debt due in the next 2 years", "mm", False, 1.0),
    ("recovery_pct", "Recovery", "pct", True, 0.5),
    ("secured_debt", "Secured debt (ranks ahead of us)", "mm", False, 1.0),
    ("total_debt", "Total debt", "mm", False, 1.0),
]


def show(x: Optional[float], kind: str) -> str:
    if x is None:
        return "not available"
    if kind == "pct":
        return f"{x:.0f}%"
    if kind == "x":
        return f"{x:.1f}x"
    if kind == "pts":
        return f"{x:.2f}"
    return f"${x:,.0f}mm"


def notch(rating: str) -> Optional[int]:
    """Position on S&P's scale (0 = AAA, bigger = worse), or None when it isn't an S&P rating.
    Outlooks and watch words are ignored ("BB+ (stable)" -> BB+)."""
    r = (rating or "").strip().upper().replace(" ", "")
    m = re.match(r"(AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|CCC[+-]?|CC|C|SD|D)(?![A-Z])", r)
    return SP_SCALE.index(m.group(1)) if m else None


@dataclass
class Row:
    key: str
    figure: str
    pitch: str                        # shown values
    now: str
    change: Optional[float]           # now - pitch (None when either is missing)
    verdict: str                      # "better" / "worse" / "same" / "not checked"
    reading: str                      # e.g. "Leverage rose from 2.1x to 2.6x: worse for us"


@dataclass
class Alert:
    key: str                          # the figure it is about (Snapshot field, "price", "rating" or "filing")
    text: str


@dataclass
class ThesisLine:
    reason: str
    figure: str
    status: str                       # "still holds" / "weaker" / "broken" / "not checked"
    why: str


@dataclass
class Check:
    company: str
    bond: str
    call: str
    period_end: str
    rows: list
    alerts: list
    thesis: list
    action: str                       # "no change" / "keep" / "review" / "consider selling" (a suggestion only)
    action_why: str
    filings: list                     # every NewFiling since the last check
    flagged: list                     # the ones with 8-K items that matter
    notes: list = field(default_factory=list)


def _verdict(was, now, higher_better: bool, tol: float) -> str:
    if was is None or now is None:
        return "not checked"
    if abs(now - was) < tol:
        return "same"
    return "better" if (now > was) == higher_better else "worse"


def _reading(name: str, was, now, kind: str, verdict: str) -> str:
    if verdict == "not checked":
        if now is None and was is None:
            return f"{name}: not available"
        return f"{name}: not available now (was {show(was, kind)})" if now is None else \
            f"{name} is {show(now, kind)} (no figure at the pitch to compare)"
    if verdict == "same":
        return f"{name} is unchanged at {show(now, kind)}"
    moved = "rose" if now > was else "fell"
    return f"{name} {moved} from {show(was, kind)} to {show(now, kind)}: {verdict} for us"


def compare(holding: Holding, now: Snapshot, filings: list = (), price: Optional[float] = None) -> Check:
    """Pitch against now: the what-changed table, the alerts, the thesis check and a suggested action.
    price: today's clean price (points), when known (part D's price file or typed in)."""
    p = holding.pitch
    rows, alerts = [], []
    for key, name, kind, higher_better, tol in FIGURES:
        was, cur = getattr(p, key), getattr(now, key)
        if was is None and cur is None:
            continue
        verdict = _verdict(was, cur, higher_better, tol)
        change = cur - was if was is not None and cur is not None else None
        rows.append(Row(key, name, show(was, kind), show(cur, kind), change, verdict,
                        _reading(name, was, cur, kind, verdict)))

    # the rating, compared by notches
    n_was, n_now = notch(p.rating), notch(now.rating)
    if p.rating or now.rating:
        if n_was is None or n_now is None:
            verdict, reading = "not checked", f"S&P rating: {now.rating or 'not available now'} " \
                                              f"(was {p.rating or 'not available'})"
        elif n_now == n_was:
            verdict, reading = "same", f"S&P rating is unchanged at {now.rating}"
        else:
            verdict = "worse" if n_now > n_was else "better"
            steps = abs(n_now - n_was)
            reading = (f"S&P rating {'cut' if verdict == 'worse' else 'raised'} from {p.rating} to {now.rating} "
                       f"({steps} notch{'es' if steps > 1 else ''}): {verdict} for us")
        rows.append(Row("rating", "S&P rating", p.rating or "not available", now.rating or "not available",
                        None if n_was is None or n_now is None else float(n_was - n_now), verdict, reading))
        if verdict == "worse":
            alerts.append(Alert("rating", f"Rating cut: S&P went from {p.rating} to {now.rating}."))

    # the bond's price against what we paid
    if price is not None and holding.purchase_price is not None:
        verdict = _verdict(holding.purchase_price, price, True, 0.25)
        rows.append(Row("price", "Bond price", show(holding.purchase_price, "pts"), show(price, "pts"),
                        price - holding.purchase_price, verdict,
                        _reading("The bond price", holding.purchase_price, price, "pts", verdict)))
        if holding.purchase_price - price > PRICE_DROP:
            alerts.append(Alert("price", f"Price down {holding.purchase_price - price:.1f} points since purchase "
                                         f"({holding.purchase_price:.2f} to {price:.2f})."))

    # alerts from the figures
    if now.headroom_pct is not None and now.headroom_pct < HEADROOM_FLOOR:
        alerts.append(Alert("headroom_pct", f"Covenant headroom is {now.headroom_pct:.0f}%, under "
                                            f"{HEADROOM_FLOOR:.0f}%: a bad quarter could trip a covenant."))
    if now.fccr is not None:
        if p.fccr is not None and p.fccr - now.fccr > FCCR_DROP:
            alerts.append(Alert("fccr", f"FCCR fell {p.fccr - now.fccr:.1f}x (from {p.fccr:.1f}x to "
                                        f"{now.fccr:.1f}x): less cash to cover fixed charges."))
        elif now.fccr < FCCR_FLOOR:
            alerts.append(Alert("fccr", f"FCCR is {now.fccr:.1f}x, under {FCCR_FLOOR:.1f}x: thin cover for fixed "
                                        "charges."))
    if now.leverage is not None and p.leverage is not None and now.leverage - p.leverage > LEVERAGE_RISE:
        alerts.append(Alert("leverage", f"Leverage rose {now.leverage - p.leverage:.1f}x (from {p.leverage:.1f}x "
                                        f"to {now.leverage:.1f}x)."))
    if now.secured_debt is not None and p.secured_debt is not None and now.secured_debt - p.secured_debt >= 1.0:
        alerts.append(Alert("secured_debt", f"New secured debt: up ${now.secured_debt - p.secured_debt:,.0f}mm to "
                                            f"${now.secured_debt:,.0f}mm. It ranks ahead of our bond (priming risk)."))
    due = now.maturities_2y if now.maturities_2y is not None else p.maturities_2y
    if now.liquidity is not None and due is not None and now.liquidity < due:
        alerts.append(Alert("liquidity", f"Liquidity (${now.liquidity:,.0f}mm) is below the next 2 years of "
                                         f"maturities (${due:,.0f}mm): the company must refinance or find cash."))

    # alerts from the filings
    filings = list(filings or [])
    flagged = [f for f in filings if f.flags]
    for f in flagged:
        for item, meaning in f.flags:
            if item == "2.03":
                alerts.append(Alert("secured_debt", f"8-K filed {f.filed} reports new debt (item 2.03): check "
                                                    "whether it is secured and ranks ahead of us."))
            elif item in SERIOUS_ITEMS:
                alerts.append(Alert("filing", f"8-K filed {f.filed}, item {item}: {meaning}."))

    # thesis check: each reason against the figure it rests on
    by_key = {r.key: r for r in rows}
    alert_keys = {a.key for a in alerts}
    thesis = []
    for r in holding.reasons:
        row = by_key.get(r.figure)
        if row is None or row.verdict == "not checked":
            thesis.append(ThesisLine(r.text, r.figure, "not checked",
                                     "No figure to check it against now." if r.figure else
                                     "Not tied to a figure: check it by hand."))
        elif r.figure in alert_keys:
            thesis.append(ThesisLine(r.text, r.figure, "broken", row.reading + " (an alert)."))
        elif row.verdict == "worse":
            thesis.append(ThesisLine(r.text, r.figure, "weaker", row.reading + "."))
        else:
            thesis.append(ThesisLine(r.text, r.figure, "still holds", row.reading + "."))

    # the suggested action (the team decides)
    moved = [r for r in rows if r.verdict in ("better", "worse")]
    worse = [r for r in rows if r.verdict == "worse"]
    broken = [t for t in thesis if t.status == "broken"]
    weaker = [t for t in thesis if t.status == "weaker"]
    serious = [f for f in flagged if f.serious]
    if not moved and not flagged:
        action, why = "no change", "Nothing moved since the pitch and no 8-K needs a look."
    elif serious or broken or len(alerts) >= 2:
        action = "consider selling"
        why = ("A bankruptcy or default 8-K was filed." if serious else
               f"{len(broken)} of the top reasons no longer hold{'s' if len(broken) == 1 else ''}." if broken else
               f"{len(alerts)} alerts at once.")
    elif alerts or weaker or worse or flagged:
        action = "review"
        why = (f"1 alert: {alerts[0].text}" if alerts else
               "A top reason is weaker." if weaker else
               f"{len(worse)} figure(s) got worse." if worse else
               f"{len(flagged)} new 8-K(s) worth reading: {flagged[0].flags[0][1]}.")
    else:
        action, why = "keep", "The figures held up or improved and no alert fired."
    why += " A suggestion only: the team decides."

    notes = list(now.notes)
    if not now.period_end:
        notes.append("No new quarter of numbers was read: only filings and price were checked.")
    return Check(holding.company, holding.bond, holding.call, now.period_end, rows, alerts, thesis, action, why,
                 filings, flagged, notes)
