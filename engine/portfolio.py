"""The fund's whole portfolio: the holdings sheet, the schedule of quarterly releases, and the portfolio's figures.

    read_sheet(raw, name)              -> ([Position], [problems])   the holdings sheet (.csv or .xlsx), one row a bond
    template_csv()                     -> bytes                       an empty sheet with the columns, to fill in
    next_release(fs, info, today)      -> Release                     the next 10-Q / 10-K and earnings date of one company
    calendar_ics(releases)             -> bytes                       the dates as a calendar file (Outlook, Google)
    value(positions, prices, today)    -> [Valued]                    each bond's price, yield, value and duration
    summary(valued)                    -> Summary                     the portfolio's totals, averages, mix and risks
    what_if(valued, sell, buy)         -> (Summary before, Summary after)   a trade tried on paper

Dates: an estimated date is never shown as confirmed. The surest source wins: "filed" when SEC already has the
filing; "confirmed" when the team typed the company's announced date into the sheet; "announced" when the company
announced it in an 8-K on SEC; "expected" from Alpha Vantage's earnings calendar; otherwise estimated from when the
company reported the same quarter a year earlier (52 weeks later, so the same weekday), with SEC's deadline as the
latest it can legally be. Quarters follow each company's own fiscal calendar (month ends, or 52/53-week years).
Money in dollars of face value as the sheet gives it; yields and coupons in percent; prices per 100 of face.
"""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import io
import math
import json
import re
import statistics
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Optional

from . import allocation
from . import bond_math as bm
from . import sec_filings as S

# ----------------------------------------------------------------------------------------------- the sheet
COLUMNS = ["Company", "Ticker", "CUSIP", "Bond", "Coupon (%)", "Maturity", "Par held ($)", "Purchase price",
           "Purchase date", "Price now", "Rating", "Industry", "Analyst", "Call schedule", "Confirmed earnings date",
           "Expected loss (% of par)", "FCCR (x)", "Leverage (x)"]
EXAMPLE = ["Example Co.", "EXMP", "123456AB7", "6.500% Senior Notes due 2030", "6.5", "2030-06-15", "250000",
           "99.25", "2026-10-15", "", "BB", "Industrials", "First Last", "2027 103.250%; 2028 101.625%; 2029 100%",
           "", "1.2%", "2.8x", "3.4x"]
SOLD_COLUMNS = ["Sale date", "Sale price"]          # optional: a bond sold already, kept for the past returns
# which header words fill which field (first match wins)
HEADS = {"company": ("company", "issuer", "name"), "ticker": ("ticker", "symbol"), "cusip": ("cusip",),
         "bond": ("bond", "security", "description", "issue"), "coupon": ("coupon", "cpn"),
         "maturity": ("maturity", "matures", "due date"), "par": ("par", "face", "amount", "quantity", "position",
                                                                "notional"),
         "purchase_price": ("purchase price", "cost", "price paid", "buy price", "purchase px", "price at purchase",
                            "entry price"),
         "purchase_date": ("purchase date", "bought", "trade date", "date bought", "date acquired", "acquired"),
         "sold_date": ("sale date", "sold date", "sell date", "date sold", "sold on"),
         "sold_price": ("sale price", "sold price", "sell price", "price sold", "sold at", "exit price"),
         "price": ("price now", "current price", "market price", "last price", "px", "mark price", "bid price",
                   "latest price", "price today", "today's price"),
         "rating": ("rating", "s&p", "moody", "fitch", "rtg"), "industry": ("industry", "sector"),
         "analyst": ("analyst",),
         "calls": ("call",), "confirmed": ("confirmed",),
         "expected_loss": ("expected loss", "exp. loss", "exp loss"),
         "fccr": ("fccr", "fixed charge", "fixed-charge"),
         "leverage": ("leverage", "debt / ebitda", "debt/ebitda", "debt to ebitda")}
DATED = "latest dated price"         # where a price now comes from when the sheet has no Price now
SHEET = "holdings sheet"            # where a credit figure typed into the sheet comes from

# The fund invests in bonds rated B to BBB (each with its + and -): anything outside is flagged, never changed
MANDATE = ("BBB+", "B-")
SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-",
         "CCC+", "CCC", "CCC-", "CC", "C", "SD", "D"]
CONCENTRATION_INDUSTRY = allocation.INDUSTRY_MAX       # one industry above this share of the bonds is flagged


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
    price: Optional[float] = None           # clean price now, from the sheet (else its latest dated price)
    rating: str = ""
    industry: str = ""
    analyst: str = ""
    calls: str = ""                         # call schedule text, e.g. "2027 103.250%; 2028 101.625%"
    confirmed: Optional[dt.date] = None     # the earnings date the company announced, typed in by the team
    # the team's credit figures, each with where it came from: {"expected_loss" | "fccr" | "leverage": Figure}.
    # Expected loss in % of par, FCCR and leverage as multiples (x). Read, never calculated (engine/portfolio_credit)
    credit: dict = field(default_factory=dict)
    sold_date: Optional[dt.date] = None     # a lot sold in the app (engine/portfolio_trades): kept for the past returns only
    sold_price: Optional[float] = None

    @property
    def label(self) -> str:
        return f"{self.company}: {self.bond}" if self.bond else self.company


def _num(v) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    t = str(v).strip().replace(",", "").replace("$", "").replace("%", "")
    if t.startswith("(") and t.endswith(")"):
        t = "-" + t[1:-1]
    try:
        n = float(t) if t else None
    except ValueError:
        return None
    return n if n is not None and math.isfinite(n) else None       # "nan" and "inf" are not amounts


def _times(v) -> Optional[float]:
    """A multiple as the team writes it: 3.2, "3.2x", "3.2 x", "3.2X"."""
    if isinstance(v, str):
        v = re.sub(r"\s*[xX×]\s*$", "", v.strip())
    return _num(v)


def _loss(v, head: str = "") -> Optional[float]:
    """Expected loss in % of par: "1.2%" or 1.2 -> 1.2; "120 bp" -> 1.2; a decimal (0.012) only when the header says
    so ("decimal", "fraction") or the Excel cell is formatted as a percent (read as "1.2%")."""
    if v is None or str(v).strip() == "":
        return None
    t = str(v).strip().lower()
    m = re.match(r"^(-?[\d.,]+)\s*(bps?|basis points?)$", t)
    if m:
        n = _num(m.group(1))
        return None if n is None else n / 100
    n = _num(v)
    if n is None:
        return None
    if "%" not in t and re.search(r"decimal|fraction", head.lower()):
        n *= 100
    return n


def _date(v) -> Optional[dt.date]:
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    t = " ".join(re.split(r"[T ](?=\d{1,2}:)", str(v).strip())[0].replace(",", " ").split())     # no time of day
    for f in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d-%b-%Y", "%d-%b-%y", "%Y%m%d", "%Y/%m/%d", "%m-%d-%Y",
              "%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return dt.datetime.strptime(t, f).date()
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
        out = []
        for r in ws.iter_rows():
            row = []
            for c in r:
                v = getattr(c, "value", None)
                fmt = getattr(c, "number_format", "") or ""
                if isinstance(v, (int, float)) and not isinstance(v, bool) and "%" in fmt:
                    v = f"{round(v * 100, 10):g}%"         # a cell formatted as a percent: 0.012 shown as 1.2%
                row.append("" if v is None else v)
            out.append(row)
        return out
    text = raw.decode("utf-8-sig", errors="replace")
    from .bond_math import _delimiter
    delim = _delimiter(text)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if delim == ";":                          # a European Excel: "7,125" is 7.125 and "100.000" is 100000
        fix = lambda c: (c.replace(".", "").replace(",", ".") if re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?%?", c.strip())
                         else c.replace(",", ".") if re.fullmatch(r"-?\d+,\d+%?", c.strip()) else c)
        rows = [[fix(c) for c in r] for r in rows]
    return rows


def _map(heads: list) -> dict:
    """{field: column index} from the header row."""
    low = [str(h or "").strip().lower() for h in heads]
    out, used = {}, set()
    for fld in ("expected_loss", "fccr", "leverage", "sold_date", "sold_price", "purchase_price", "purchase_date", "price", "confirmed",
                "company", "ticker", "cusip", "coupon", "maturity", "par", "rating", "industry", "analyst", "calls",
                "bond"):
        for i, h in enumerate(low):
            if i in used or not h:
                continue
            if any(w in h for w in HEADS[fld]):
                if fld == "par" and ("price" in h or "date" in h):
                    continue
                out[fld] = i
                used.add(i)
                break
    if "price" not in out:                    # a column called just "Price" (or Bloomberg's PX_LAST) is today's price
        i = next((i for i, h in enumerate(low) if i not in used and h in ("price", "clean price", "px_last", "px last",
                                                                          "last", "mark")), None)
        if i is not None:
            out["price"] = i
    return out


MOODYS_TOKEN = re.compile(r"\b(?:Aaa|Aa[123]|A[123]|Baa[123]?|Ba[123]?|B[123]|Caa[123]?|Ca)\b")


def _rating_text(v) -> str:
    """The rating as typed, S&P's letters in capitals ("bb-" -> "BB-"); a Moody's rating keeps its own case ("Ba2")."""
    t = str(v or "").strip()
    return t if MOODYS_TOKEN.search(t) else t.upper()


def _call_text(v) -> str:
    """The call schedule as typed, with the % sign people leave out put back ("2028: 103.563" -> "2028: 103.563%")
    and "at par" as 100%, so the dates and prices can be read."""
    t = re.sub(r"(?<![\d./-])(1[0-4]\d\.\d+|100)(?![\d.%/-]|\s*%)", r"\1%", str(v or "").strip())
    return re.sub(r"((?:19|20)\d\d\D{0,3})\bat par\b", r"\1at 100%", t, flags=re.I)


def _price_day(head) -> Optional[dt.date]:
    """The day of a column that holds prices on one date: "2026-11-30", "11/30/2026" or "Price 11/30/2026"."""
    if isinstance(head, (dt.date, dt.datetime)):
        return _date(head)
    t = re.sub(r"^(?:(?:clean|market|closing|bid|mid)\s+)?(?:price|px|close)\s*(?:on|at|as of)?[\s:(]*", "", str(head or "").strip(), flags=re.I)
    return _date(t.strip(" ()"))


def _header_at(rows: list) -> int:
    return next((i for i, r in enumerate(rows[:10]) if any("company" in str(c).lower() or "issuer" in str(c).lower() for c in r)), 0)


def sheet_prices(raw: bytes, name: str = "holdings.csv") -> tuple:
    """([PricePoint], [problems]): the holdings sheet's prices with dates. Either a column per date next to the bonds, or in an
    Excel file a second sheet called Prices with CUSIP, Date and Price columns."""
    points, problems = [], []
    try:
        numbered = [(i, r) for i, r in enumerate(_rows(raw, name), start=1) if any(str(c if c is not None else "").strip() for c in r)]
    except Exception:                         # noqa: BLE001  (read_sheet says so)
        return [], []
    if not numbered:
        return [], []
    at = _header_at([r for _, r in numbered])
    heads = numbered[at][1]
    days = {i: d for i, d in ((i, _price_day(h)) for i, h in enumerate(heads)) if d}
    cols = _map(["" if i in days else h for i, h in enumerate(heads)])
    for n, r in numbered[at + 1:] if days and "company" in cols else []:
        get = lambda f: str(r[cols[f]] if f in cols and cols[f] < len(r) else "").strip()      # noqa: E731, B023
        given = {d: r[i] for i, d in days.items() if i < len(r) and str(r[i] if r[i] is not None else "").strip()
                 not in ("", "-", "n/a", "N/A", "#N/A")}
        if not given or not get("company") or get("company") == EXAMPLE[0]:
            continue
        if not get("cusip"):
            problems.append(f"Row {n} ({get('company')}): no CUSIP, so its prices by date can't be used.")
            continue
        for d, v in given.items():
            px = _num(v)
            if px is None or not 1 <= px <= 300:
                problems.append(f"Row {n} ({get('company')}): couldn't read the {d} price \"{v}\", so it is left out.")
            else:
                points.append(bm.PricePoint(d.isoformat(), px, get("cusip").upper(), None, SHEET))
    if name.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        for ws in wb.worksheets[1:]:
            if "price" not in ws.title.lower():
                continue
            buf = io.StringIO()
            csv.writer(buf).writerows([[c.date().isoformat() if isinstance(c, dt.datetime) else "" if c is None else c for c in r]
                                       for r in ws.iter_rows(values_only=True)])
            try:
                points += bm.read_price_file(buf.getvalue().encode("utf-8"), SHEET)
            except bm.PriceFileProblem as e:
                problems.append(f"The {ws.title} sheet's prices could not be read: {e}.")
    return sorted(points, key=lambda p: p.day), problems


def read_sheet(raw: bytes, name: str = "holdings.csv") -> tuple:
    """([Position], [problems]) from the holdings sheet: a header row, then one row per bond. Only the company
    is required; a missing figure stays empty and is shown as missing, never guessed."""
    try:
        numbered = [(i, r) for i, r in enumerate(_rows(raw, name), start=1)      # the sheet's own row numbers
                    if any(str(c if c is not None else "").strip() for c in r)]
        rows = [r for _, r in numbered]
    except Exception:                         # noqa: BLE001  (damaged, password-protected, or another kind of file)
        return [], [f"{name} could not be read. Open it in Excel, save it as .xlsx or CSV without a password, and "
                    "upload it again."]
    if len(rows) < 2:
        return [], ["The sheet has no holdings under its header row."]
    head_at = _header_at(rows)
    cols = _map(["" if _price_day(h) else h for h in rows[head_at]])            # a column per date: sheet_prices
    if "company" not in cols:
        return [], ["The sheet needs a Company column (download the template to see the columns)."]
    out, problems = [], []
    par_head = str(rows[head_at][cols["par"]]).lower() if "par" in cols else ""
    par_unit = 1000.0 if re.search(r"\b000s?\b|thousand", par_head) else \
        1e6 if re.search(r"million|\bmm\b", par_head) else 1.0
    for n, r in numbered[head_at + 1:]:
        get = lambda f: r[cols[f]] if f in cols and cols[f] < len(r) else None     # noqa: E731
        company = str(get("company") or "").strip()
        if not company or company == EXAMPLE[0]:
            continue
        p = Position(company, str(get("ticker") or "").strip().upper(), str(get("cusip") or "").strip().upper(),
                     str(get("bond") or "").strip(), _num(get("coupon")), _date(get("maturity")), _num(get("par")),
                     _num(get("purchase_price")), _date(get("purchase_date")), _num(get("price")),
                     _rating_text(get("rating")), str(get("industry") or "").strip(),
                     str(get("analyst") or "").strip(), _call_text(get("calls")), _date(get("confirmed")),
                     sold_date=_date(get("sold_date")), sold_price=_num(get("sold_price")))
        if re.match(r"(grand |sub-?|portfolio )?totals?\b|sum$|average|weighted", company, re.I) and p.coupon is None \
                and p.maturity is None and not p.cusip:
            continue                                             # the sheet's own total row, not a bond
        if p.par is not None:
            p.par *= par_unit
        if p.coupon is None and p.bond:
            m = re.search(r"(\d+(?:\.\d+)?)\s*%", p.bond)
            p.coupon = float(m.group(1)) if m else None
        if p.coupon is not None and 0 < p.coupon < 0.25:         # 0.065 written for 6.5%
            p.coupon = round(p.coupon * 100, 6)
        for fld, what in (("coupon", "coupon"), ("maturity", "maturity"), ("par", "par held"), ("price", "price"),
                          ("purchase_price", "purchase price"), ("purchase_date", "purchase date"),
                          ("sold_date", "sale date"), ("sold_price", "sale price")):
            written = str(get(fld) if get(fld) is not None else "").strip()
            if getattr(p, fld) is None and written and written.lower() not in ("-", "n/a", "na", "n.a.", "none"):
                problems.append(f"Row {n} ({company}): couldn't read the {what} \"{written}\", so it is left out.")
        missing = [w for w, v in (("coupon", p.coupon), ("maturity", p.maturity), ("par held", p.par)) if v is None]
        if missing:
            problems.append(f"Row {n} ({company}): no {', '.join(missing)}, so its value and yield can't be worked "
                            "out.")
        if p.sold_price is not None and p.sold_date is None:
            problems.append(f"Row {n} ({company}): a sale price but no sale date, so it counts as still held.")
            p.sold_price = None
        elif p.sold_date is not None and (p.sold_price is None or p.purchase_price is None or p.purchase_date is None or p.sold_date < p.purchase_date):
            problems.append(f"Row {n} ({company}): sold, but its return needs a purchase date and price, and a later sale date and price.")
        el_head = str(rows[head_at][cols["expected_loss"]]) if "expected_loss" in cols else ""
        for fld, read in (("expected_loss", lambda v: _loss(v, el_head)),
                          ("fccr", _times), ("leverage", _times)):
            raw_v = get(fld)
            v = read(raw_v)
            if v is None:
                if fld in cols and str(raw_v if raw_v is not None else "").strip():
                    problems.append(f"Row {n} ({company}): couldn't read the {CREDIT_NAMES[fld]} "
                                    f"\"{str(raw_v).strip()}\", so it is left out.")
                continue
            if fld == "expected_loss" and not 0 <= v <= 100:
                problems.append(f"Row {n} ({company}): an expected loss of {v:g}% of par can't be right, so it is "
                                "left out.")
                continue
            p.credit[fld] = Figure(v, SHEET)
        out.append(p)
    return out, problems


CREDIT_NAMES = {"expected_loss": "expected loss", "fccr": "FCCR", "leverage": "leverage"}


@dataclass
class Figure:
    """One credit figure for one holding, and where it came from (the sheet, a model or a deck, or made up for the
    example)."""
    value: float
    source: str
    made_up: bool = False


# The example portfolio: 20 real public 144A bonds rated B to BBB in five sectors, with made-up position sizes and
# purchase prices (fixtures/portfolio_example/SOURCES.md says where each figure comes from)
EXAMPLE_SHEET = Path(__file__).resolve().parent.parent / "fixtures" / "portfolio_example" / "example_holdings.csv"


def example_sheet() -> bytes:
    """The example holdings sheet, as the team would upload it."""
    return EXAMPLE_SHEET.read_bytes()


def template_csv(today: Optional[dt.date] = None) -> bytes:
    """The sheet's columns with an example row, and a price column for each of the last three month ends."""
    first = (today or dt.date.today()).replace(day=1)
    days = []
    for _ in range(3):
        first = (first - dt.timedelta(days=1))
        days.insert(0, first)
        first = first.replace(day=1)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLUMNS + SOLD_COLUMNS + [d.isoformat() for d in days])
    w.writerow(EXAMPLE + ["", ""] + ["98.75", "99.50", "100.25"])
    return buf.getvalue().encode("utf-8")


# ----------------------------------------------------------------------------------------------- the schedule
# SEC's deadlines (days after the quarter or year ends), by the filer category SEC lists for the company
DEADLINES = {"large accelerated filer": (40, 60), "accelerated filer": (40, 75)}
DEADLINE_OTHER = (45, 90)
CONCEPT = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/us-gaap/StockholdersEquity.json"


@dataclass
class Company:
    cik: int
    category: str = ""                      # e.g. "Large accelerated filer" (SEC's submissions list)
    fiscal_year_end: str = ""               # "MMDD", e.g. "1231"
    website: str = ""                       # the company's own site as SEC's record lists it (investor site first)
    year_before: bool = False               # its fiscal year is named for the year it starts in (Macy's: the year to
                                            # January 2026 is "2025"; Walmart calls the same year "2026")


def company_info(cik, cache=None, download: Optional[Callable[[str], bytes]] = None) -> Company:
    """The filer category and fiscal year end SEC lists for the company (the same file the filings list reads)."""
    cache = cache or S.CACHE
    raw = json.loads(S._get(S.SUBMISSIONS.format(cik=int(cik)), cache / str(int(cik)) / "submissions.json", 1,
                            download))
    fye = str(raw.get("fiscalYearEnd") or "")
    return Company(int(cik), str(raw.get("category") or ""), fye,
                   site_link(raw.get("investorWebsite") or raw.get("website") or ""),
                   year_before=fye[:2] in ("01", "02", "03", "04", "05") and _year_before(cik, cache, download))


def _year_before(cik, cache, download=None) -> bool:
    """Whether the company's last 10-K calls its year by the calendar year before the one it ends in (each figure in
    SEC's data carries the fiscal year the filing gives itself)."""
    try:
        raw = json.loads(S._get(CONCEPT.format(cik=int(cik)), cache / str(int(cik)) / "fiscal_year_name.json", 30,
                                download))
        rows = [r for v in raw["units"].values() for r in v if r.get("form") == "10-K" and r.get("fy")]
        last = max(r["filed"] for r in rows)
        end, fy = max((r["end"], int(r["fy"])) for r in rows if r["filed"] == last)
        return int(end[:4]) - fy == 1
    except (S.SecError, KeyError, ValueError, TypeError):
        return False


def site_link(v) -> str:
    """The company's web address from SEC's record, as a safe https link ("" when it isn't a plain web address)."""
    v = str(v or "").strip()
    if not v or any(c in v for c in " <>\"'`"):
        return ""
    if not re.match(r"^https?://", v, re.I):
        v = "https://" + v
    m = re.match(r"^https?://([A-Za-z0-9.-]+\.[A-Za-z]{2,})(/[^\s]*)?$", v)
    return f"https://{m.group(1)}{m.group(2) or ''}" if m else ""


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
    status: str                     # "filed", "confirmed", "announced", "expected", "estimated", "unknown"
    basis: str = ""                 # how the date was found, in words
    link: str = ""                  # the filing that announced it (status "announced")

    def show(self) -> str:
        if self.day is None:
            return "Unknown"
        return f"{self.day.isoformat()} ({STATUS_WORDS.get(self.status, self.status)})"


# How each kind of date reads on screen, surest first
STATUS_WORDS = {"filed": "filed", "confirmed": "confirmed", "announced": "confirmed: company announcement, SEC",
                "expected": "Alpha Vantage's expected date", "estimated": "estimated", "unknown": "unknown"}
SURE = ("filed", "confirmed", "announced")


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
    fiscal: str = ""                # "Fiscal Q1 2027": the company's own name for the quarter
    period_basis: str = ""          # how the quarter's end date was worked out

    @property
    def quarter(self) -> str:
        if not self.period_end:
            return "?"
        what = self.fiscal or ("Fiscal year" if self.form == "10-K" else "Quarter")
        return f"{what}, ends {self.period_end.isoformat()}"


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


# ----------------------------------------------------------------------------------------------- fiscal calendars
def is_month_end(d: dt.date) -> bool:
    return d.day == calendar.monthrange(d.year, d.month)[1]


def _last_weekday(year: int, month: int, weekday: int) -> dt.date:
    d = dt.date(year, month, calendar.monthrange(year, month)[1])
    return d - dt.timedelta(days=(d.weekday() - weekday) % 7)


def _nearest_weekday(year: int, month: int, weekday: int) -> dt.date:
    """The `weekday` closest to the last day of the month (52/53-week years ending 'on the Saturday nearest
    December 31')."""
    end = dt.date(year, month, calendar.monthrange(year, month)[1])
    back = (end.weekday() - weekday) % 7
    return end - dt.timedelta(days=back) if back <= 3 else end + dt.timedelta(days=7 - back)


def _anchor_month(d: dt.date) -> tuple:
    """(year, month) a 52/53-week year end belongs to: an end in the first week of a month belongs to the month
    before (a year 'ending the Saturday nearest December 31' can end on January 2)."""
    if d.day <= 7:
        prev = d.replace(day=1) - dt.timedelta(days=1)
        return prev.year, prev.month
    return d.year, d.month


def _year_end_rule(year_ends: list):
    """For a company on a 52/53-week year: the rule its fiscal years end by, worked out from the year ends SEC has
    ("last Saturday of September" or "Saturday nearest December 31"), as a function year -> end date. None when
    neither rule fits every known year end, or there is none to learn from."""
    if not year_ends:
        return None
    w = year_ends[0].weekday()
    if any(d.weekday() != w for d in year_ends):
        return None
    _, month = _anchor_month(year_ends[0])
    rules = []
    for name, f in (("nearest", _nearest_weekday), ("last", _last_weekday)):
        if all(f(_anchor_month(d)[0], month, w) == d for d in year_ends):
            rules.append(lambda y, f=f: f(y, month, w))
    return rules[0] if len(rules) == 1 else (rules[0] if rules and all(
        r(year_ends[0].year + 1) == rules[0](year_ends[0].year + 1) for r in rules) else None)


def next_period(fs: list, info: "Company") -> tuple:
    """(end date of the next quarter to be reported, "10-Q" or "10-K", how the end was worked out, fiscal label).

    Companies whose quarters end on the last day of a month (most, including fiscal years ending in September or
    June) keep doing so: three month ends later. Companies on a 52/53-week year (quarters ending on a Saturday or
    Friday, like Performance Food Group or US Foods) end 13 weeks later, or 14 when the year has a 53rd week; their
    year end follows the rule their past year ends follow. Whether it is the 10-K comes from the same quarter a year
    earlier, otherwise from the fiscal year end SEC lists."""
    per = sorted(_periodic(fs), key=lambda f: f.period, reverse=True)
    last_end = dt.date.fromisoformat(per[0].period)
    ends = [dt.date.fromisoformat(f.period) for f in per[:6]]
    year_ends = sorted({dt.date.fromisoformat(f.period) for f in per if f.form.startswith("10-K")}, reverse=True)
    if all(is_month_end(d) for d in ends):
        end = month_end(last_end, 3)
        basis = "three month ends after the last quarter SEC has (the company's quarters end on month ends)"
        yr_end = None
    else:
        end = last_end + dt.timedelta(weeks=13)
        basis = "13 weeks after the last quarter SEC has (a 52/53-week fiscal year)"
        rule = _year_end_rule(year_ends)
        yr_end = None
        ago_q = _near(fs, end - dt.timedelta(days=364), days=10)
        ends_up = sorted(dt.date.fromisoformat(f.period) for f in per)
        then = next((k for k, d in enumerate(ends_up) if abs((last_end - dt.timedelta(days=364) - d).days) <= 10), None)
        gap = (ends_up[then + 1] - ends_up[then]).days if then is not None and then + 1 < len(ends_up) else 0
        if 105 < gap <= 119 or gap == 84:         # quarters of 16 and 12 weeks (Albertsons, Advance Auto Parts)
            end, ago_q = last_end + dt.timedelta(days=gap), None
            basis = f"{gap // 7} weeks after the last quarter SEC has, as long as the same quarter a year earlier"
        if ago_q is not None:                     # the same quarter last year: 52 weeks on, or its month end
            ago_end = dt.date.fromisoformat(ago_q.period)
            if is_month_end(ago_end):
                end = month_end(ago_end, 12)
                basis = "the same quarter a year earlier ended on a month end, so this one does too"
            else:
                end = ago_end + dt.timedelta(weeks=52)
                basis = "52 weeks after the same quarter a year earlier (a 52/53-week fiscal calendar)"
        if rule is not None:
            for y in (end.year - 1, end.year, end.year + 1):
                cand = rule(y)
                if 0 <= (cand - end).days <= 7:
                    end, yr_end = cand, cand
                    if (cand - last_end).days == 98:
                        basis = ("14 weeks after the last quarter SEC has: the fiscal year has a 53rd week (it "
                                 "ends by the same rule as its past years)")
                    break
        elif year_ends:
            basis += " (it may end a week later if this fiscal year has a 53rd week)"
    ago = _near(fs, end - dt.timedelta(days=364), days=10)
    fye = info.fiscal_year_end
    if ago is not None:
        form = "10-K" if ago.form.startswith("10-K") else "10-Q"
    elif yr_end is not None:
        form = "10-K"
    elif fye and is_month_end(end):
        form = "10-K" if f"{end.month:02d}{end.day:02d}" == fye else "10-Q"
    else:
        form = "10-Q"
    return end, form, basis, fiscal_label(end, form, year_ends, info.year_before)


def fiscal_label(end: dt.date, form: str, year_ends: list, year_before: bool = False) -> str:
    """"Fiscal Q1 2027": quarters counted from the last fiscal year end. A fiscal year is named for the calendar
    year it ends in (an end in the first week of January counts as the year before, as companies name it), or the year before
    for a company that names its years by their start (Company.year_before)."""
    if form == "10-K":
        q = 4
    elif year_ends:
        q = round((end - year_ends[0]).days / 91.3)
        while q > 4:
            q -= 4
        if q < 1:
            return ""
    else:
        return ""
    fy_end = end if form == "10-K" else end + dt.timedelta(days=round((4 - q) * 91.3))
    year = fy_end.year - 1 if year_before or (fy_end.month == 1 and fy_end.day <= 7) else fy_end.year
    return f"Fiscal Q{q} {year}"


# ----------------------------------------------------------------------------------------------- the next release
def next_release(fs: list, info: Company, company: str = "", ticker: str = "", today: Optional[dt.date] = None,
                 confirmed: Optional[dt.date] = None, announced: Optional[Dated] = None,
                 expected: Optional[dt.date] = None) -> Release:
    """The next quarter to be reported: the first quarter end with no 10-Q / 10-K on file yet, on the company's own
    fiscal calendar. Its earnings release date (the call is usually the same day) and its 10-Q / 10-K date, the
    surest source first:
        filed      SEC has the results 8-K
        confirmed  the team typed the announced date in the sheet
        announced  the company announced the date in an 8-K on SEC (found by `announced_date`)
        expected   Alpha Vantage's earnings calendar (`engine.earnings_calendar`)
        estimated  52 weeks after last year's release for the same quarter, or the company's usual gap."""
    today = today or dt.date.today()
    per = sorted(_periodic(fs), key=lambda f: f.period, reverse=True)
    if not per:
        return Release(company, ticker, None, "10-Q", Dated(confirmed, "confirmed" if confirmed else "unknown"),
                       Dated(None, "unknown"), None, ["SEC lists no 10-Q or 10-K for this company in the last two "
                                                      "years."])
    end, form, period_basis, fiscal = next_period(fs, info)
    notes = []
    due = deadline(end, form, info.category)
    year_ago = _near(fs, end - dt.timedelta(days=364), days=10)
    # the earnings release
    released = [f for f in fs if f.form.startswith("8-K") and "2.02" in (f.items or "") and f.filed > end.isoformat()]
    if released:
        r = min(released, key=lambda f: f.filed)
        earnings = Dated(dt.date.fromisoformat(r.filed), "filed", "results 8-K on SEC EDGAR")
    elif confirmed:
        earnings = Dated(confirmed, "confirmed", "the date the company announced, as typed in the sheet")
    elif announced is not None and announced.day and announced.day >= end:
        earnings = announced
    elif expected and end < expected <= due + dt.timedelta(days=21):
        earnings = Dated(expected, "expected", "Alpha Vantage's earnings calendar (its expected date; the company "
                                               "has not confirmed it on SEC)")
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
    if earnings.status in ("estimated", "expected") and earnings.day and earnings.day < today:
        notes.append("The expected earnings date has passed with no results 8-K on SEC yet: check the company's "
                     "investor relations page.")
    if today > due:
        notes.append(f"Past SEC's {form} deadline ({due.isoformat()}) with no {form} on file: a late filing can "
                     "be a warning sign (check for an NT 10-Q / NT 10-K notice).")
    if not info.category:
        notes.append("SEC lists no filer category, so the deadline assumes the longest (smaller companies).")
    return Release(company, ticker, end, form, earnings, filing, due, notes, fiscal, period_basis)


# ----------------------------------------------------------------------------------------------- announced dates
MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december|jan\\.?|feb\\.?|"
          "mar\\.?|apr\\.?|jun\\.?|jul\\.?|aug\\.?|sept?\\.?|oct\\.?|nov\\.?|dec\\.?")
DATE_WORDS = re.compile(rf"(?:(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday),?\s+)?({MONTHS})\s+"
                        r"(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", re.I)
ANNOUNCE = re.compile(r"(?:report|release|announce|issue|publish)\w*\s+(?:its\s+|their\s+)?[^.]{0,90}?"
                      r"(?:results|earnings)|(?:conference\s+call|webcast|earnings\s+call)", re.I)
ANNOUNCE_ITEMS = ("7.01", "8.01")
EARLIEST_ANNOUNCE = 30      # days before the quarter ends: some companies announce the date before it closes


def _month(word: str) -> int:
    w = word.lower().rstrip(".")[:3]
    return ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].index(w) + 1


def find_announced(text: str, after: dt.date, before: dt.date) -> Optional[dt.date]:
    """The results date a company's announcement gives ("XYZ will report fourth quarter results on February 5,
    2027 ... conference call ..."): a date between `after` and `before` written in the same sentence as words about
    reporting results or a conference call. None when no sentence says so."""
    for sentence in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text or "")):
        if not ANNOUNCE.search(sentence):
            continue
        for m in DATE_WORDS.finditer(sentence):
            try:
                d = dt.date(int(m.group(3)), _month(m.group(1)), int(m.group(2)))
            except (ValueError, IndexError):
                continue
            if after < d <= before:
                return d
    return None


def announced_date(cik, fs: list, end: dt.date, due: dt.date, today: dt.date,
                   read: Optional[Callable[[S.Filing], str]] = None, most: int = 3) -> Optional[Dated]:
    """The earnings date the company announced in an 8-K on SEC (items 7.01 / 8.01 filed from a month before the
    quarter ends, newest first, at most `most` read: each filing is read once and saved). Many companies announce
    the date only in a press release on their own site, not on SEC; then this finds nothing."""
    start = (end - dt.timedelta(days=EARLIEST_ANNOUNCE)).isoformat()
    cands = [f for f in fs if f.form.startswith("8-K") and f.filed >= start and f.filed <= today.isoformat()
             and any(i in (f.items or "") for i in ANNOUNCE_ITEMS) and "2.02" not in (f.items or "")]
    cands.sort(key=lambda f: f.filed, reverse=True)
    if read is None:
        def read(f):
            doc = S.fetch_document(cik, f)
            return " ".join(p.text for p in doc.pages)
    for f in cands[:most]:
        try:
            text = read(f)
        except Exception:                                    # noqa: BLE001
            continue
        day = find_announced(text, max(end, dt.date.fromisoformat(f.filed) - dt.timedelta(days=1)),
                             due + dt.timedelta(days=21))
        if day:
            link = S.ARCHIVE.format(cik=int(cik), acc=f.acc, name=f.primary)
            return Dated(day, "announced", f"the company's announcement in its 8-K filed {f.filed} on SEC EDGAR",
                         link)
    return None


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
            tag = {"confirmed": "", "announced": "", "expected": " (expected)"}.get(d.status, " (estimated)")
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
    price_source: str = ""          # "sheet", DATED, "purchase price (no price now)", ""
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
    """Each bond's price now (the sheet's, else the latest dated one by CUSIP, else the purchase price, flagged), its
    yields to maturity and to worst, duration, market value, gain since purchase and weight. sources: {first 8 of the
    CUSIP: where that price came from}, when it isn't DATED (the example's FINRA or made-up prices)."""
    today = today or dt.date.today()
    prices = prices or {}
    sources = sources or {}
    out = []
    for p in positions:
        v = Valued(p)
        if p.price is not None:
            v.price, v.price_source = p.price, "sheet"
        elif p.cusip and p.cusip[:8] in prices:
            v.price, v.price_source = prices[p.cusip[:8]], sources.get(p.cusip[:8], DATED)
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
        if p.maturity is not None and p.maturity <= bm.settlement(today):
            v.problem = f"matured on {p.maturity.isoformat()}, so it is left out of the totals"
            out.append(v)
            continue
        if p.par is None:
            v.problem = (v.problem + "; " if v.problem else "") + "no par held, so it is left out of the totals"
        matured = p.maturity is not None and p.maturity <= bm.settlement(today)
        if matured:                                  # repaid already: listed, but not part of the portfolio's value
            v.problem = f"it matured on {p.maturity.isoformat()}, so it is left out of the totals (take it off the sheet)"
        if p.par is not None and v.price is not None and not matured:
            v.market_value = p.par * (v.price + (v.accrued or 0.0)) / 100
            if p.purchase_price is not None:
                v.gain = p.par * (v.price - p.purchase_price) / 100
        out.append(v)
    total = sum(v.market_value for v in out if v.market_value)
    for v in out:
        v.weight = v.market_value / total if total and v.market_value else None
    return out


# ----------------------------------------------------------------------------------------------- calls
FIRST_CALL = re.compile(r"first call\s+((?:19|20)\d\d-\d\d-\d\d)", re.I)


@dataclass
class CallStatus:
    callable_now: bool
    since: Optional[dt.date]         # callable now: the call date it became callable on (its current price's date)
    price: Optional[float]           # callable now: today's call price; otherwise the next call's price
    next_date: Optional[dt.date]     # the next date the call price steps (down) or the first call
    next_price: Optional[float]
    text: str                        # one line for the screen
    given: bool = True               # False: the sheet gives no call schedule


def call_status(p: "Position", today: Optional[dt.date] = None) -> CallStatus:
    """Whether the bond can be called today, since when and at what price, or when it first can be and at what
    price, from the call schedule in the sheet. Nothing is guessed: no schedule reads "Not given"."""
    today = today or dt.date.today()
    calls = bm.parse_calls(p.calls, p.maturity) if p.calls and p.maturity else []
    first_only = FIRST_CALL.search(p.calls or "") if not calls else None
    if first_only:                                   # the source gives the first call date but not the prices
        d = dt.date.fromisoformat(first_only.group(1))
        if d <= today:
            return CallStatus(True, d, None, None, None, f"Callable now (callable since {d.isoformat()}); the "
                              "call prices are not given in the sheet's source: see the indenture")
        return CallStatus(False, None, None, d, None, f"Not callable yet: first call {d.isoformat()}, price not "
                          "given in the sheet's source (see the indenture); before then only a make-whole call")
    if not calls:
        why = "Not given: add the call schedule from the indenture (e.g. 2028-06-01 103.563%)" if not p.calls \
            else "Not given: the call schedule text could not be read (write e.g. 2028-06-01 103.563%)"
        return CallStatus(False, None, None, None, None, why, False)
    past = [(d, px) for d, px in calls if d <= today]
    future = [(d, px) for d, px in calls if d > today]
    nxt = future[0] if future else (None, None)
    if past:
        since_d, px = past[-1]
        first = past[0][0]
        line = f"Callable now at {px:.3f}% (callable since {first.isoformat()}"
        line += f"; this price since {since_d.isoformat()})" if since_d != first else ")"
        if nxt[0]:
            line += f"; steps to {nxt[1]:.3f}% on {nxt[0].isoformat()}"
        return CallStatus(True, first, px, nxt[0], nxt[1], line)
    d, px = calls[0]
    mw = "make-whole" in (p.calls or "").lower().replace(" ", "-")
    line = f"Not callable yet: first call {d.isoformat()} at {px:.3f}%"
    line += " (before then only a make-whole call, costly for the company)" if mw else ""
    return CallStatus(False, None, px, d, px, line)


def life_ytw(valued: list, today: Optional[dt.date] = None) -> Optional[float]:
    """The average yield to worst (%, weighted by market value) with each bond priced to a call today counted at its
    yield to worst over its life instead (the next call date or maturity): a call today's yield, often negative,
    holds for a month. None when no bond is priced to a call today (the plain average already says it)."""
    today = today or dt.date.today()
    if not any(v.worst.startswith(bm.CALL_TODAY) for v in valued):
        return None
    pairs = []
    for v in valued:
        y = v.ytw
        if v.worst.startswith(bm.CALL_TODAY):
            try:
                y = bm.yields(v.price, v.p.coupon, v.p.maturity, bm.parse_calls(v.p.calls, v.p.maturity), trade=today,
                              call_today=False).ytw * 100
            except (ValueError, ZeroDivisionError, TypeError):
                y = None
        pairs.append((y, v.market_value))
    return _weighted(pairs)


def calls_unpriced(valued: list) -> list:
    """Labels of bonds whose yield to worst could only be worked out to maturity: the sheet gives the first call
    date but no call prices, and the bond trades above par (where a call could be the worst date)."""
    out = []
    for v in valued:
        p = v.p
        if v.price is None or v.price <= 100 or not p.calls or not p.maturity:
            continue
        if not bm.parse_calls(p.calls, p.maturity) and FIRST_CALL.search(p.calls):
            out.append(p.label)
    return out


# Moody's scale to S&P's, for a sheet that gives Moody's rating only ("Ba2" reads as BB)
MOODYS = {"AAA": "AAA", "AA1": "AA+", "AA2": "AA", "AA3": "AA-", "A1": "A+", "A2": "A", "A3": "A-", "BAA1": "BBB+",
          "BAA2": "BBB", "BAA3": "BBB-", "BAA": "BBB", "BA1": "BB+", "BA2": "BB", "BA3": "BB-", "BA": "BB", "B1": "B+",
          "B2": "B", "B3": "B-", "CAA1": "CCC+", "CAA2": "CCC", "CAA3": "CCC-", "CAA": "CCC", "CA": "CC"}


def notch(rating: str) -> Optional[int]:
    first = re.sub(r"[^A-Z0-9+\-]", "", (rating or "").upper().split("/")[0])
    r = MOODYS.get(first, first) if re.search(r"\d|^BAA$|^BA$|^CAA$|^CA$", first) else first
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


def summary(valued: list, other: Optional[float] = None) -> Summary:
    """The portfolio as one: value, gain, average yield and duration (weighted by market value), how much it
    loses if yields rise 1%, and the mix by rating, industry, issuer and maturity, with what to look at. other: the
    Treasuries and cash in $ (None: not known), for the limit on one company."""
    mv = [v for v in valued if v.market_value]
    total = sum(v.market_value for v in mv)
    dv01 = sum(v.dv01 or 0.0 for v in mv)
    by_rating, by_industry, by_issuer, ladder = {}, {}, {}, {}
    for v in mv:
        w = v.market_value / total if total else 0.0
        by_rating[bucket(v.p.rating)] = by_rating.get(bucket(v.p.rating), 0.0) + w
        ind = v.p.industry or "Not given"
        by_industry[ind] = by_industry.get(ind, 0.0) + w
        by_issuer[v.p.company] = by_issuer.get(v.p.company, 0.0) + w
        if v.p.maturity:
            ladder[v.p.maturity.year] = ladder.get(v.p.maturity.year, 0.0) + v.market_value
    flags = []
    big, limit, of = allocation.over_companies(by_issuer, total, other)
    if len(big) == 1:
        flags.append(f"{big[0][0]} is {big[0][1]:.1%} of the {of}, above the {limit * 100:g}% maximum for one company: "
                     "one default would hurt a lot.")
    elif big:                                                # one line, not a warning for each
        flags.append(f"{len(big)} companies are above the maximum for one company ({limit * 100:g}% of the {of}): "
                     + ", ".join(f"{n} ({w:.1%})" for n, w in big) + ". One default would hurt a lot.")
    for name, w in sorted(allocation.grouped(by_industry).items(), key=lambda x: -x[1]):
        if round(w, 3) > CONCENTRATION_INDUSTRY and name != "Not given":
            flags.append(f"{name} is {w:.1%} of the bonds, above the {CONCENTRATION_INDUSTRY:.0%} maximum for one "
                         "industry: one downturn hits several bonds at once.")
    hi, lo = SCALE.index(MANDATE[0]), SCALE.index(MANDATE[1])
    for v in valued:
        n = notch(v.p.rating)
        if n is not None and not hi <= n <= lo:
            flags.append(f"{v.p.label} is rated {v.p.rating}, outside the fund's B to BBB range.")
        if v.price_source.startswith("purchase"):
            flags.append(f"{v.p.label} has no price now: valued at its purchase price.")
    missing = list(dict.fromkeys(f"{v.p.label}: {v.problem}" for v in valued if v.problem))
    flags = list(dict.fromkeys(flags))                       # a bond bought twice is said once
    return Summary(len(valued), total, sum(v.p.par or 0.0 for v in valued), sum(v.gain or 0.0 for v in valued),
                   _weighted([(v.ytw, v.market_value) for v in mv]), _weighted([(v.ytm, v.market_value) for v in mv]),
                   _weighted([(v.duration, v.market_value) for v in mv]),
                   _weighted([(v.p.coupon, v.p.par) for v in valued]), dv01, -dv01 * 100,
                   by_rating, by_industry, by_issuer, dict(sorted(ladder.items())), flags, missing)


def what_if(positions: list, sell: dict, buy: Optional[Position], prices: Optional[dict] = None,
            today: Optional[dt.date] = None, other: Optional[float] = None) -> tuple:
    """(Summary now, Summary after the trade). sell: {holding index: face value sold}; buy: a new bond (or more of
    one already held, by the same company and bond name)."""
    before = summary(value(positions, prices, today), other)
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
            old = after_pos[same]
            par = (old.par or 0.0) + buy.par
            cost = old.purchase_price
            if cost is not None and buy.purchase_price is not None and par:       # the average price paid
                cost = ((old.par or 0.0) * cost + buy.par * buy.purchase_price) / par
            after_pos[same] = replace(old, par=par, purchase_price=cost)
        else:
            after_pos.append(buy)
    return before, summary(value(after_pos, prices, today), other)
