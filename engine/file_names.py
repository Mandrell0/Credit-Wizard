"""Names for the files the person downloads for their AI: the ticker first, then the words that tell the files apart.

    ai_file(d, what, ticker, year_end)   -> "XPO_10-K_2025_numbers.txt", "XPO_10-Q_2026_Q3_last_12_months.txt",
                                            "XPO_earnings_2026_Q3_outlook.txt", "XPO_indenture_2019-07-03_Ex_4.1_terms.txt"
    fiscal_quarter(day, year_end, ...)   -> (fiscal year, quarter) of a date
    year_end: (the last day of a fiscal year, that fiscal year), from the newest 10-K, or None."""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

_FORM = re.compile(r"^(.*?)\s*\b((?:10-?[KQ]|8-?K|Ex\. ?\d|earnings release|investor presentation).*)$", re.I)
_AGREEMENT = {"indenture": "indenture", "term_loan": "term_loan", "revolver": "revolver"}
_TOLD = re.compile(r"\b(first|second|third|fourth)[ -]quarter(?: of)?(?: fiscal(?: year)?)?,? (20\d\d)\b", re.I)
_ORDER = ("first", "second", "third", "fourth")
RELEASE_LAG = 10                         # results come out at least this many days after the quarter ends


def clean(text: str) -> str:
    return re.sub(r"_{2,}", "_", re.sub(r"[^A-Za-z0-9.-]+", "_", str(text or ""))).strip("_.-")


def _date(text) -> Optional[dt.date]:
    try:
        return dt.date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def fiscal_year(end: dt.date) -> int:
    """The fiscal year a year-end belongs to: one that ends in January is mostly the year before."""
    return end.year - (end.month == 1 or (end.month == 2 and end.day <= 7))


def fiscal_quarter(day: dt.date, year_end: tuple, release: bool = False) -> tuple:
    """(fiscal year, quarter 1-4) of the quarter that ends on this day, or that a release on this day reports."""
    end, year = year_end
    days = (day - end).days
    n = int((days - RELEASE_LAG) // 91.31) if release else round(days / 91.31)      # quarters after that year-end
    return (year + n // 4, 4) if n % 4 == 0 else (year + n // 4 + 1, n % 4)


def _head(d, pages: int = 0) -> str:
    ps = getattr(d, "pages", None) or []
    return " ".join(p.text for p in (ps[:pages] if pages else ps))


def _quarter(d, day: dt.date, year_end, release: bool) -> Optional[tuple]:
    if year_end:
        return fiscal_quarter(day, year_end, release)
    if release:                                               # the company's own words: "third quarter 2026"
        m = _TOLD.search(" ".join(_head(d, 3).split()))
        return (int(m.group(2)), _ORDER.index(m.group(1).lower()) + 1) if m else None
    text = _head(d).lower()                                   # a 10-Q: "nine months ended" is the third quarter
    if not text:
        return None
    count = {q: len(re.findall(rf"\b(?:{w}) (?:months|weeks) ended", text)) for q, w in ((3, "nine|thirty-nine"), (2, "six|twenty-six"))}
    q = next((x for x in (3, 2) if count[x] >= 3), 1)
    m = day.month - 1 + 3 * (4 - q)
    return fiscal_year(dt.date(day.year + m // 12, m % 12 + 1, 28)), q


def ai_file(d, what: str, ticker: str = "", year_end: Optional[tuple] = None) -> str:
    """The name of a document's file for the AI."""
    name = re.sub(r"\.(pdf|html?|txt|json|docx?|xlsx?)$", "", d.name.strip(), flags=re.I)
    name = re.sub(r"\s*\(SEC EDGAR[^)]*\)", "", name).replace("_", " ")
    m = _FORM.match(name)
    who, form = (m.group(1), m.group(2)) if m else ("", name)
    before = re.search(r"\s*\b(?:Q[1-4] ?)?(?:FY ?)?20\d\d(?: ?Q[1-4])?$", who, re.I)
    if before:                                                # "XPO 2025 10-K.pdf"
        who = who[:before.start()]
        form = form if re.search(r"20\d\d", form) else f"{form} {before.group(0).strip()}"
    day, kind = _date(getattr(d, "date", None)), form.lower()
    year = next(iter(re.findall(r"20\d\d", form)), "")
    told = re.search(r"\bQ([1-4])\b", form, re.I)
    label = form
    if re.match(r"10-?k", kind):
        year = year or (str(fiscal_year(day)) if day else "")
        label = f"10-K {year}"
    elif re.match(r"10-?q|earnings release", kind):
        release = kind.startswith("e")
        got = (int(year), int(told.group(1))) if told and year else _quarter(d, day, year_end, release) if day else None
        label = ("earnings " if release else "10-Q ") + (f"{got[0]} Q{got[1]}" if got else str(day or year))
    elif kind.startswith("ex"):
        number = re.match(r"ex\. ?([\d.]+\d)", kind)
        agreement = _AGREEMENT.get(getattr(d, "doc_type", ""))
        if agreement and day and number:
            label = f"{agreement} {day} Ex {number.group(1)}"
        elif day and str(day) not in form:                    # two amendments can share a title
            label = f"{form} {day}"
    first = clean(ticker).upper() or clean(who)
    if ticker and not m:                                      # the person's own file name: not the ticker twice
        label = re.sub(rf"^{re.escape(ticker)}\b[\s,.-]*", "", label, flags=re.I) or label
    return "_".join(p for p in (first, clean(label), clean(what)) if p) + ".txt"
