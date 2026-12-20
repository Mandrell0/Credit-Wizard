"""The fund's whole portfolio: the holdings sheet, the schedule of quarterly releases, and the portfolio's figures.

    read_sheet(raw, name)              -> ([Position], [problems])   the holdings sheet (.csv or .xlsx), one row a bond
    template_csv()                     -> bytes                       an empty sheet with the columns, to fill in
    next_release(fs, info, today)      -> Release                     the next 10-Q / 10-K and earnings date of one company
    calendar_ics(releases)             -> bytes                       the dates as a calendar file (Outlook, Google)
    value(positions, prices, today)    -> [Valued]                    each bond's price, yield, value and duration
    summary(valued)                    -> Summary                     the portfolio's totals, averages, mix and risks
    what_if(valued, sell, buy)         -> (Summary before, Summary after)   a trade tried on paper

Dates: an estimated date is never shown as confirmed. A date is "confirmed" only when the team types the company's
announced date into the sheet; "filed" when SEC already has the filing; otherwise it is estimated from when the
company filed the same quarter a year earlier (52 weeks later, so the same weekday), with SEC's deadline as the
latest it can legally be.
Money in dollars of face value as the sheet gives it; yields and coupons in percent; prices per 100 of face.
"""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import io
import json
import re
import statistics
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Optional

from . import bond_math as bm
from . import sec_filings as S

# ----------------------------------------------------------------------------------------------- the sheet
COLUMNS = ["Company", "Ticker", "CUSIP", "Bond", "Coupon (%)", "Maturity", "Par held ($)", "Purchase price",
           "Purchase date", "Price now", "Rating", "Industry", "Analyst", "Call schedule", "Confirmed earnings date"]
EXAMPLE = ["Example Co.", "EXMP", "123456AB7", "6.500% Senior Notes due 2030", "6.5", "2030-06-15", "250000",
           "99.25", "2026-10-15", "", "BB", "Industrials", "First Last", "2027 103.250%; 2028 101.625%; 2029 100%",
           ""]
# which header words fill which field (first match wins)
HEADS = {"company": ("company", "issuer", "name"), "ticker": ("ticker", "symbol"), "cusip": ("cusip",),
         "bond": ("bond", "security", "description", "issue"), "coupon": ("coupon",),
         "maturity": ("maturity",), "par": ("par", "face", "amount", "quantity", "position"),
         "purchase_price": ("purchase price", "cost", "price paid", "buy price"),
         "purchase_date": ("purchase date", "bought", "trade date", "date bought"),
         "price": ("price now", "current price", "market price", "last price"),
         "rating": ("rating",), "industry": ("industry", "sector"), "analyst": ("analyst",),
         "calls": ("call",), "confirmed": ("confirmed",)}

# The fund invests in bonds rated B to BBB (each with its + and -): anything outside is flagged, never changed
MANDATE = ("BBB+", "B-")
SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-",
         "CCC+", "CCC", "CCC-", "CC", "C", "SD", "D"]
CONCENTRATION_ISSUER = 0.15        # one issuer above 15% of the portfolio's value is flagged
CONCENTRATION_INDUSTRY = 0.30      # one industry above 30%


@dataclass
class Position:
    company: str
    ticker: str = ""
    cusip: str = ""
    bond: str = ""
    coupon: Optional[float] = None          # %
    maturity: Optional[dt.date] = None
    par: Optional[float] = None             # $ face value held
    purchase_price: Optional[float] = None
    purchase_date: Optional[dt.date] = None
    price: Optional[float] = None           # clean price now, from the sheet (a price file can fill it)
    rating: str = ""
    industry: str = ""
    analyst: str = ""
    calls: str = ""                         # call schedule text, e.g. "2027 103.250%; 2028 101.625%"
    confirmed: Optional[dt.date] = None     # the earnings date the company announced, typed in by the team

    @property
    def label(self) -> str:
        return f"{self.company}: {self.bond}" if self.bond else self.company


def _num(v) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).strip().replace(",", "").replace("$", "").replace("%", "")
    if t.startswith("(") and t.endswith(")"):
        t = "-" + t[1:-1]
    try:
        return float(t) if t else None
    except ValueError:
        return None


def _date(v) -> Optional[dt.date]:
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    t = str(v).strip()[:10]
    for f in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d-%b-%Y", "%Y%m%d"):
        try:
            return dt.datetime.strptime(t if "%y" not in f.lower() or "/" in t else t, f).date()
        except ValueError:
            continue
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", str(v).strip())
    if m:
        y = int(m.group(3))
        try:
            return dt.date(y + 2000 if y < 100 else y, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    return None


def _rows(raw: bytes, name: str) -> list:
    if name.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        ws = wb.worksheets[0]
        return [["" if c is None else c for c in r] for r in ws.iter_rows(values_only=True)]
    text = raw.decode("utf-8-sig", errors="replace")
    return list(csv.reader(io.StringIO(text)))


def _map(heads: list) -> dict:
    """{field: column index} from the header row."""
    low = [str(h or "").strip().lower() for h in heads]
    out, used = {}, set()
    for fld in ("purchase_price", "purchase_date", "price", "confirmed", "company", "ticker", "cusip", "coupon",
                "maturity", "par", "rating", "industry", "analyst", "calls", "bond"):
        for i, h in enumerate(low):
            if i in used or not h:
                continue
            if any(w in h for w in HEADS[fld]):
                if fld == "par" and ("price" in h or "date" in h):
                    continue
                out[fld] = i
                used.add(i)
                break
    return out


def read_sheet(raw: bytes, name: str = "holdings.csv") -> tuple:
    """([Position], [problems]) from the holdings sheet: a header row, then one row per bond. Only the company
    is required; a missing figure stays empty and is shown as missing, never guessed."""
    rows = [r for r in _rows(raw, name) if any(str(c).strip() for c in r)]
    if len(rows) < 2:
        return [], ["The sheet has no holdings under its header row."]
    head_at = next((i for i, r in enumerate(rows[:10]) if any("company" in str(c).lower() or "issuer" in
                                                                 str(c).lower() for c in r)), 0)
    cols = _map(rows[head_at])
    if "company" not in cols:
        return [], ["The sheet needs a Company column (download the template to see the columns)."]
    out, problems = [], []
    for n, r in enumerate(rows[head_at + 1:], start=head_at + 2):
        get = lambda f: r[cols[f]] if f in cols and cols[f] < len(r) else None     # noqa: E731
        company = str(get("company") or "").strip()
        if not company or company == EXAMPLE[0]:
            continue
        p = Position(company, str(get("ticker") or "").strip().upper(), str(get("cusip") or "").strip().upper(),
                     str(get("bond") or "").strip(), _num(get("coupon")), _date(get("maturity")), _num(get("par")),
                     _num(get("purchase_price")), _date(get("purchase_date")), _num(get("price")),
                     str(get("rating") or "").strip().upper(), str(get("industry") or "").strip(),
                     str(get("analyst") or "").strip(), str(get("calls") or "").strip(), _date(get("confirmed")))
        if p.coupon is None and p.bond:
            m = re.search(r"(\d+(?:\.\d+)?)\s*%", p.bond)
            p.coupon = float(m.group(1)) if m else None
        if p.coupon is not None and 0 < p.coupon < 0.25:         # 0.065 written for 6.5%
            p.coupon = round(p.coupon * 100, 6)
        missing = [w for w, v in (("coupon", p.coupon), ("maturity", p.maturity), ("par held", p.par)) if v is None]
        if missing:
            problems.append(f"Row {n} ({company}): no {', '.join(missing)}, so its value and yield can't be worked "
                            "out.")
        out.append(p)
    return out, problems


# The example portfolio: 20 real public 144A bonds rated B to BBB in five sectors, with made-up position sizes and
# purchase prices (fixtures/portfolio_example/SOURCES.md says where each figure comes from)
EXAMPLE_SHEET = Path(__file__).resolve().parent.parent / "fixtures" / "portfolio_example" / "example_holdings.csv"


def example_sheet() -> bytes:
    """The example holdings sheet, as the team would upload it."""
    return EXAMPLE_SHEET.read_bytes()


def template_csv() -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLUMNS)
    w.writerow(EXAMPLE)
    return buf.getvalue().encode("utf-8")


# ----------------------------------------------------------------------------------------------- the schedule
# SEC's deadlines (days after the quarter or year ends), by the filer category SEC lists for the company
DEADLINES = {"large accelerated filer": (40, 60), "accelerated filer": (40, 75)}
DEADLINE_OTHER = (45, 90)


@dataclass
class Company:
    cik: int
    category: str = ""                      # e.g. "Large accelerated filer" (SEC's submissions list)
    fiscal_year_end: str = ""               # "MMDD", e.g. "1231"


def company_info(cik, cache=None, download: Optional[Callable[[str], bytes]] = None) -> Company:
    """The filer category and fiscal year end SEC lists for the company (the same file the filings list reads)."""
    cache = cache or S.CACHE
    raw = json.loads(S._get(S.SUBMISSIONS.format(cik=int(cik)), cache / str(int(cik)) / "submissions.json", 1,
                            download))
    return Company(int(cik), str(raw.get("category") or ""), str(raw.get("fiscalYearEnd") or ""))


def month_end(d: dt.date, months: int) -> dt.date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def weekday_on_or_after(d: dt.date) -> dt.date:
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def deadline(period_end: dt.date, form: str, category: str) -> dt.date:
    q, k = DEADLINES.get(category.strip().lower(), DEADLINE_OTHER)
    return weekday_on_or_after(period_end + dt.timedelta(days=k if form == "10-K" else q))


@dataclass
class Dated:
    day: Optional[dt.date]
    status: str                     # "filed", "confirmed", "estimated", "unknown"
    basis: str = ""                 # how the date was found, in words

    def show(self) -> str:
        if self.day is None:
            return "Unknown"
        return f"{self.day.isoformat()} ({self.status})"


@dataclass
class Release:
    company: str
    ticker: str
    period_end: Optional[dt.date]
    form: str                       # "10-Q" or "10-K"
    earnings: Dated
    filing: Dated
    deadline: Optional[dt.date]
    notes: list = field(default_factory=list)

    @property
    def quarter(self) -> str:
        if not self.period_end:
            return "?"
        return f"{'Fiscal year' if self.form == '10-K' else 'Quarter'} ended {self.period_end.isoformat()}"


def _periodic(fs: list) -> list:
    return [f for f in fs if f.form in ("10-Q", "10-K", "10-KT") and f.period]


def _near(fs: list, day: dt.date, days: int = 12) -> Optional[S.Filing]:
    """The 10-Q or 10-K for the period ending within `days` of `day`."""
    best = None
    for f in _periodic(fs):
        gap = abs((dt.date.fromisoformat(f.period) - day).days)
        if gap <= days and (best is None or gap < best[0]):
            best = (gap, f)
    return best[1] if best else None


def _release_for(fs: list, periodic: S.Filing) -> Optional[S.Filing]:
    """The results 8-K (item 2.02) for that period: filed after the period ended, closest to the 10-Q / 10-K."""
    end = periodic.period
    near = [f for f in fs if f.form.startswith("8-K") and "2.02" in (f.items or "") and f.filed > end
            and f.filed <= (dt.date.fromisoformat(periodic.filed) + dt.timedelta(days=10)).isoformat()]
    if not near:
        return None
    day = dt.date.fromisoformat(periodic.filed)
    return min(near, key=lambda f: abs((dt.date.fromisoformat(f.filed) - day).days))


def next_release(fs: list, info: Company, company: str = "", ticker: str = "", today: Optional[dt.date] = None,
                 confirmed: Optional[dt.date] = None) -> Release:
    """The next quarter to be reported: the first quarter end with no 10-Q / 10-K on file yet. Its earnings
    release (and call, usually the same day) and its 10-Q / 10-K date: filed if SEC has it, confirmed if the team
    typed the announced date, otherwise estimated from the same quarter a year earlier."""
    today = today or dt.date.today()
    per = sorted(_periodic(fs), key=lambda f: f.period, reverse=True)
    if not per:
        return Release(company, ticker, None, "10-Q", Dated(confirmed, "confirmed" if confirmed else "unknown"),
                       Dated(None, "unknown"), None, ["SEC lists no 10-Q or 10-K for this company in the last two "
                                                      "years."])
    last_end = dt.date.fromisoformat(per[0].period)
    end = month_end(last_end, 3)
    fye = info.fiscal_year_end
    form = "10-K" if fye and f"{end.month:02d}{end.day:02d}" == fye else "10-Q"
    if not fye:                                          # no fiscal year end listed: the year-ago form decides
        ago = _near(fs, month_end(end, -12))
        form = "10-K" if ago is not None and ago.form.startswith("10-K") else "10-Q"
    notes = []
    due = deadline(end, form, info.category)
    year_ago = _near(fs, month_end(end, -12))
    # the earnings release
    released = [f for f in fs if f.form.startswith("8-K") and "2.02" in (f.items or "") and f.filed > end.isoformat()]
    if released:
        r = min(released, key=lambda f: f.filed)
        earnings = Dated(dt.date.fromisoformat(r.filed), "filed", "results 8-K on SEC EDGAR")
    elif confirmed:
        earnings = Dated(confirmed, "confirmed", "the date the company announced, as typed in the sheet")
    else:
        ago_rel = _release_for(fs, year_ago) if year_ago else None
        if ago_rel is not None:
            day = dt.date.fromisoformat(ago_rel.filed) + dt.timedelta(days=364)
            earnings = Dated(day, "estimated", f"52 weeks after last year's release for the same quarter "
                                               f"({ago_rel.filed}), so the same weekday")
        else:
            lags = [(dt.date.fromisoformat(r.filed) - dt.date.fromisoformat(p.period)).days
                    for p in per[:4] if (r := _release_for(fs, p)) is not None]
            if lags:
                day = weekday_on_or_after(end + dt.timedelta(days=round(statistics.median(lags))))
                earnings = Dated(day, "estimated", "the company's usual gap between quarter end and results")
            else:
                earnings = Dated(None, "unknown", "no results 8-K (item 2.02) on SEC EDGAR to learn the timing from")
    # the 10-Q / 10-K
    if year_ago is not None:
        day = dt.date.fromisoformat(year_ago.filed) + dt.timedelta(days=364)
        filing = Dated(min(day, due), "estimated", f"52 weeks after last year's {year_ago.form} for the same "
                                                   f"quarter ({year_ago.filed})")
    else:
        lags = [(dt.date.fromisoformat(p.filed) - dt.date.fromisoformat(p.period)).days for p in per[:4]
                if p.form.startswith(form[:4])]
        if lags:
            filing = Dated(min(weekday_on_or_after(end + dt.timedelta(days=round(statistics.median(lags)))), due),
                           "estimated", f"the company's usual gap between period end and its {form}")
        else:
            filing = Dated(due, "estimated", "SEC's deadline (no earlier filing to learn the timing from)")
    if earnings.status == "estimated" and earnings.day and filing.day and earnings.day > filing.day:
        earnings = replace(earnings, day=filing.day, basis=earnings.basis + "; moved to the filing date, since "
                                                                            "results come out by then")
    if earnings.status == "estimated" and earnings.day and earnings.day < today:
        notes.append("The estimated earnings date has passed with no results 8-K on SEC yet: check the company's "
                     "investor relations page.")
    if today > due:
        notes.append(f"Past SEC's {form} deadline ({due.isoformat()}) with no {form} on file: a late filing can "
                     "be a warning sign (check for an NT 10-Q / NT 10-K notice).")
    if not info.category:
        notes.append("SEC lists no filer category, so the deadline assumes the longest (smaller companies).")
    return Release(company, ticker, end, form, earnings, filing, due, notes)


def calendar_ics(releases: list, stamp: Optional[dt.datetime] = None) -> bytes:
    """The earnings and filing dates as an all-day calendar file. Estimated dates say so in their title."""
    stamp = stamp or dt.datetime.now(dt.timezone.utc)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Credit Wizard//Quarterly releases//EN", "CALSCALE:GREGORIAN"]
    n = 0
    for r in releases:
        for what, d in (("earnings release and call", r.earnings), (r.form, r.filing)):
            if d.day is None or d.status == "filed":
                continue
            n += 1
            tag = "" if d.status == "confirmed" else " (estimated)"
            name = r.ticker or r.company
            lines += ["BEGIN:VEVENT", f"UID:cw-{re.sub(r'[^A-Za-z0-9]', '', name)}-{n}-{d.day:%Y%m%d}@credit-wizard",
                      f"DTSTAMP:{stamp:%Y%m%dT%H%M%SZ}", f"DTSTART;VALUE=DATE:{d.day:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{d.day + dt.timedelta(days=1):%Y%m%d}",
                      f"SUMMARY:{_ics(name)} {_ics(what)}{tag}",
                      f"DESCRIPTION:{_ics(r.quarter + '. ' + d.basis)}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def _ics(t: str) -> str:
    return re.sub(r"([,;\\])", r"\\\1", str(t)).replace("\n", " ")


# ----------------------------------------------------------------------------------------------- the figures
@dataclass
class Valued:
    p: Position
    price: Optional[float] = None
    price_source: str = ""          # "sheet", "price file", "purchase price (no price now)", ""
    ytm: Optional[float] = None     # %
    ytw: Optional[float] = None     # %
    worst: str = ""
    duration: Optional[float] = None
    accrued: Optional[float] = None
    market_value: Optional[float] = None    # $ (price + accrued) x par / 100
    gain: Optional[float] = None            # $ (price - purchase price) x par / 100
    weight: Optional[float] = None          # share of the portfolio's market value
    problem: str = ""

    @property
    def dv01(self) -> Optional[float]:
        """$ the position loses if yields rise 0.01%."""
        return None if self.market_value is None or self.duration is None else self.market_value * self.duration \
            * 0.0001


def value(positions: list, prices: Optional[dict] = None, today: Optional[dt.date] = None,
          sources: Optional[dict] = None) -> list:
    """Each bond's price now (the sheet's, else the price file's by CUSIP, else the purchase price, flagged), its
    yields to maturity and to worst, duration, market value, gain since purchase and weight. sources: {first 8 of the
    CUSIP: where that price came from}, when it isn't a price file (the example's FINRA or made-up prices)."""
    today = today or dt.date.today()
    prices = prices or {}
    sources = sources or {}
    out = []
    for p in positions:
        v = Valued(p)
        if p.price is not None:
            v.price, v.price_source = p.price, "sheet"
        elif p.cusip and p.cusip[:8] in prices:
            v.price, v.price_source = prices[p.cusip[:8]], sources.get(p.cusip[:8], "price file")
        elif p.purchase_price is not None:
            v.price, v.price_source = p.purchase_price, "purchase price (no price now)"
        if v.price is not None and p.coupon is not None and p.maturity is not None:
            try:
                y = bm.yields(v.price, p.coupon, p.maturity, bm.parse_calls(p.calls, p.maturity), trade=today)
                v.ytm, v.ytw, v.worst, v.duration, v.accrued = y.ytm * 100, y.ytw * 100, y.worst, y.duration, y.accrued
            except (ValueError, ZeroDivisionError) as e:
                v.problem = str(e)
        elif v.price is None:
            v.problem = "no price"
        else:
            v.problem = "no coupon or maturity"
        if p.par is None:
            v.problem = (v.problem + "; " if v.problem else "") + "no par held, so it is left out of the totals"
        if p.par is not None and v.price is not None:
            v.market_value = p.par * (v.price + (v.accrued or 0.0)) / 100
            if p.purchase_price is not None:
                v.gain = p.par * (v.price - p.purchase_price) / 100
        out.append(v)
    total = sum(v.market_value for v in out if v.market_value)
    for v in out:
        v.weight = v.market_value / total if total and v.market_value else None
    return out


def notch(rating: str) -> Optional[int]:
    r = re.sub(r"[^A-Z+\-]", "", (rating or "").upper().split("/")[0])
    return SCALE.index(r) if r in SCALE else None


def bucket(rating: str) -> str:
    """BBB, BB, B, CCC and below, or Not rated."""
    n = notch(rating)
    if n is None:
        return "Not rated"
    r = SCALE[n].rstrip("+-")
    return r if r in ("AAA", "AA", "A", "BBB", "BB", "B") else "CCC and below"


@dataclass
class Summary:
    count: int
    market_value: float
    par: float
    gain: float
    ytw: Optional[float]             # %, weighted by market value
    ytm: Optional[float]
    duration: Optional[float]
    coupon: Optional[float]          # %, weighted by par
    dv01: float
    shock_up: float                  # $ change if yields rise 1% (duration estimate)
    by_rating: dict
    by_industry: dict
    by_issuer: dict
    ladder: dict                     # {maturity year: market value}
    flags: list
    missing: list                    # holdings left out of the averages, with why


def _weighted(pairs: list) -> Optional[float]:
    pairs = [(x, w) for x, w in pairs if x is not None and w]
    tw = sum(w for _, w in pairs)
    return sum(x * w for x, w in pairs) / tw if tw else None


def summary(valued: list) -> Summary:
    """The portfolio as one: value, gain, average yield and duration (weighted by market value), how much it
    loses if yields rise 1%, and the mix by rating, industry, issuer and maturity, with what to look at."""
    mv = [v for v in valued if v.market_value]
    total = sum(v.market_value for v in mv)
    dv01 = sum(v.dv01 or 0.0 for v in mv)
    by_rating, by_industry, by_issuer, ladder = {}, {}, {}, {}
    for v in mv:
        w = v.market_value / total
        by_rating[bucket(v.p.rating)] = by_rating.get(bucket(v.p.rating), 0.0) + w
        ind = v.p.industry or "Not given"
        by_industry[ind] = by_industry.get(ind, 0.0) + w
        by_issuer[v.p.company] = by_issuer.get(v.p.company, 0.0) + w
        if v.p.maturity:
            ladder[v.p.maturity.year] = ladder.get(v.p.maturity.year, 0.0) + v.market_value
    flags = []
    for name, w in sorted(by_issuer.items(), key=lambda x: -x[1]):
        if w > CONCENTRATION_ISSUER:
            flags.append(f"{name} is {w:.0%} of the portfolio, above the {CONCENTRATION_ISSUER:.0%} guide for one "
                         "issuer: one default would hurt a lot.")
    for name, w in sorted(by_industry.items(), key=lambda x: -x[1]):
        if w > CONCENTRATION_INDUSTRY and name != "Not given":
            flags.append(f"{name} is {w:.0%} of the portfolio, above the {CONCENTRATION_INDUSTRY:.0%} guide for one "
                         "industry: one downturn hits several bonds at once.")
    hi, lo = SCALE.index(MANDATE[0]), SCALE.index(MANDATE[1])
    for v in valued:
        n = notch(v.p.rating)
        if n is not None and not hi <= n <= lo:
            flags.append(f"{v.p.label} is rated {v.p.rating}, outside the fund's B to BBB range.")
        if v.price_source.startswith("purchase"):
            flags.append(f"{v.p.label} has no price now: valued at its purchase price.")
    missing = [f"{v.p.label}: {v.problem}" for v in valued if v.problem]
    return Summary(len(valued), total, sum(v.p.par or 0.0 for v in valued), sum(v.gain or 0.0 for v in valued),
                   _weighted([(v.ytw, v.market_value) for v in mv]), _weighted([(v.ytm, v.market_value) for v in mv]),
                   _weighted([(v.duration, v.market_value) for v in mv]),
                   _weighted([(v.p.coupon, v.p.par) for v in valued]), dv01, -dv01 * 100,
                   by_rating, by_industry, by_issuer, dict(sorted(ladder.items())), flags, missing)


def what_if(positions: list, sell: dict, buy: Optional[Position], prices: Optional[dict] = None,
            today: Optional[dt.date] = None) -> tuple:
    """(Summary now, Summary after the trade). sell: {holding index: face value sold}; buy: a new bond (or more of
    one already held, by the same company and bond name)."""
    before = summary(value(positions, prices, today))
    after_pos = []
    for i, p in enumerate(positions):
        if p.par is None:
            after_pos.append(p)
            continue
        left = p.par - (sell.get(i) or 0.0)
        if left > 0.5:
            after_pos.append(replace(p, par=left))
    if buy is not None and (buy.par or 0) > 0:
        same = next((j for j, p in enumerate(after_pos) if p.company == buy.company and p.bond == buy.bond), None)
        if same is not None:
            after_pos[same] = replace(after_pos[same], par=(after_pos[same].par or 0.0) + buy.par)
        else:
            after_pos.append(buy)
    return before, summary(value(after_pos, prices, today))
