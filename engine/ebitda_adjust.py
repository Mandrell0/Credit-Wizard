"""The company's own EBITDA adjustments, for the built model's Adjusted EBITDA tab.

Companies print a table from net income to Adjusted EBITDA in the 10-Q, or else in the investor presentation; many
10-Ks have it too. The person's own AI chat reads it (free), and every number is checked against its page and quote.

    pages(doc)                       -> the pages that have the table (none: ask for the next document)
    reading_file(docs)               -> the one file for the AI
    read(answer, docs)               -> Adjustments: the checked lines, and what is missing
    into_sheet(ws, adj, ends, model) -> the lines on the Adjusted EBITDA tab, in place of the app's own

The aim is the two latest fiscal years. The 10-Q's year to date (this year and last) gives the last twelve months.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass, field
from typing import Optional

from . import documents as D
from . import segments as S

TAG = "_adj"
YTD, PRIOR, LTM = "ytd", "ytd_prior", "ltm"
ROWS = range(7, 17)                       # the tab's ten rows for adjustments
MAX_PAGES = 8
KINDS = ("net_income", "interest", "tax", "d_and_a", "ebitda", "adjustment", "adjusted_ebitda")
ADJ = re.compile(r"(?:adjusted|normalized|comparable|covenant|recurring)\s+(?:consolidated\s+)?EBITDA\w*|EBITDA\w*,?\s+as\s+(?:defined|adjusted|further adjusted)\b", re.I)
FROM = re.compile(r"net\s+(?:income|loss|earnings|\(loss\))|(?:income|earnings|loss)[a-z ()]* (?:from|before)|operating\s+(?:income|profit)", re.I)
STEPS = re.compile(r"interest expense|interest,? net|income tax|provision for|depreciation|restructuring|stock[- ]based|share[- ]based|"
                   r"transaction|integration|impairment", re.I)

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are reading pages from a company's filings for a student credit fund. Find the table that goes from net income (or
operating income) to ADJUSTED EBITDA (some companies call it Normalized EBITDA or EBITDA As Defined), and copy its lines. Each page is marked <page number="N"> under its DOCUMENT line.

Reply with ONE JSON object for this file, in its own code block:
{
  "file": "ebitda adjustments",
  "company": "the company's name",
  "units": "the units of the dollar amounts, e.g. millions of US dollars",
  "periods": {"2025": "2025-12-31", "2024": "2024-12-31", "ytd": "2026-09-30", "ytd_prior": "2025-09-30"},
  "items": [
    {"item": "the line's name, as printed",
     "kind": "net_income | interest | tax | d_and_a | ebitda | adjustment | adjusted_ebitda",
     "values": {"2025": 14.8, "2024": 8.6, "ytd": 5.1, "ytd_prior": 9.9},
     "sources": [{"document": "the DOCUMENT's name", "page": 44, "quote": "the table row copied exactly, with its numbers"}]}
  ]
}

Which columns to read:
- THE TWO LATEST FULL FISCAL YEARS matter most: use the year as the key ("2025"), and give the day it ended in "periods".
- "ytd" and "ytd_prior": the 10-Q's year-to-date columns (this year's months so far, and the same months last year). Never the
  three-month columns when there are longer ones.
- "ltm": a column for the twelve months to a quarter's end ("Twelve Months Ended September 30, 2026"), the latest one only, with
  that day in "periods". Twelve months that end with the fiscal year are that year.
- The same table may be in two documents: one item per line, with the columns of both and a source for each.
- Leave out a column that is not printed. Do not work anything out yourself.

Kinds:
- net_income: where the table starts. If it starts from operating income, use net_income for that line.
- interest, tax, d_and_a: the usual lines that turn it into EBITDA.
- ebitda: the EBITDA subtotal, and any other subtotal before the last one (e.g. "Consolidated EBITDA" when "Adjusted Consolidated
  EBITDA" follows).
- adjustment: every line between EBITDA and Adjusted EBITDA (stock compensation, restructuring, deal costs, impairments, gains...).
- adjusted_ebitda: the total for the whole company, not for a segment. Leave out the lines after it that split it between owners
  (noncontrolling interests, common stockholders).

Rules:
- One item per line of the table. Give every line, also the small ones.
- Copy every number exactly as printed, with its sign: (16) is -16 and a dash is 0.
- Each quote must be copied word for word from the page it cites and contain the numbers it supports. When two periods are in
  separate tables, give a source for each.
"""

@dataclass
class Line:
    name: str
    kind: str
    values: dict                          # {"2025" | "ytd" | "ytd_prior" | "ltm": $000s}
    source: str = ""


@dataclass
class Adjustments:
    company: str
    periods: dict                         # {key: ISO date the period ended}
    lines: list = field(default_factory=list)
    problems: list = field(default_factory=list)       # lines left out: their quote or number wasn't found
    odd: list = field(default_factory=list)            # periods whose lines don't add up to the total printed

    @property
    def years(self) -> list:
        """The full fiscal years with a total and at least one adjustment, newest first."""
        tot = self.total()
        return sorted((k for k in tot if k.isdigit() and any(k in x.values for x in self.of("adjustment"))), reverse=True)

    def of(self, kind: str) -> list:
        return [x for x in self.lines if x.kind == kind]

    def total(self) -> dict:
        x = self.of("adjusted_ebitda")
        return dict(x[0].values) if x else {}

    def ltm(self, values: dict) -> Optional[float]:
        """The last twelve months: as printed, else the latest full year + this year so far - the same months last year."""
        if self.printed():
            return values.get(LTM)
        y = max((k for k in self.periods if k.isdigit()), default=None)
        if y is None or any(k not in values for k in (y, YTD, PRIOR)):
            return None
        return values[y] + values[YTD] - values[PRIOR]

    def printed(self) -> bool:
        """The company prints the last twelve months itself, to a day after its latest fiscal year."""
        end, years = _day(self.periods.get(LTM)), [d for k in self.periods if k.isdigit() and (d := _day(self.periods[k]))]
        return bool(end and years and 60 < (end - max(years)).days < 300 and LTM in self.total())

    def ltm_end(self) -> Optional[dt.date]:
        return _day(self.periods.get(LTM if self.printed() else YTD))

    def ltm_ok(self) -> bool:
        """The last twelve months are printed, or the total has all three pieces and the year to date follows the year."""
        if self.printed():
            return True
        ends = {k: _day(v) for k, v in self.periods.items()}
        y = max((k for k in ends if k.isdigit()), default=None)
        if y is None or not ends.get(y) or not ends.get(YTD) or not 60 < (ends[YTD] - ends[y]).days < 300:
            return False
        return self.ltm(self.total()) is not None


def _day(v) -> Optional[dt.date]:
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------------ the file

def pages(doc) -> list:
    """The pages that look like the table: Adjusted EBITDA, where it starts, and the steps in between with numbers."""
    scored = []
    for p in doc.pages:
        t = p.text or ""
        if not ADJ.search(t) or not FROM.search(t):
            continue
        steps = {m.group(0).lower() for m in STEPS.finditer(t)}
        rows = len(re.findall(r"^.{0,120}?\(?\$?\s?\d[\d,.]*\)?\s+\$?\s?\(?\$?\d[\d,.]*\)?.*$", t, re.M))
        if len(steps) < 3 or rows < 4:
            continue
        n = len(steps) + (6 if re.search(r"reconcil", t, re.I) else 0) + min(rows, 10) / 2
        scored.append((n, p.number))
    return sorted(n for _, n in sorted(scored, reverse=True)[:MAX_PAGES])


def candidates(tenks: list, others: list, year_end=None) -> list:
    """The documents that have the table: the newest 10-K, 10-Q, presentation and earnings release (one of each), and year_end:
    the fourth quarter's earnings release, whose table has the two fiscal years when the 10-K's does not."""
    newest = {}
    for d in sorted([*tenks, *others], key=lambda d: d.date or ""):
        if pages(d):
            newest[d.doc_type] = d
    out = list(newest.values())
    if year_end is not None and pages(year_end) and all(d.fingerprint != year_end.fingerprint for d in out):
        out.insert(0, year_end)
    return out


def fingerprint(tenk, docs: list) -> str:
    """The reading's file name: the 10-K's, so it is saved with the company, and which documents were read together."""
    return tenk.fingerprint + TAG + "_" + hashlib.sha256("|".join(sorted(d.fingerprint for d in docs)).encode()).hexdigest()[:8]


def reading_file(docs: list) -> str:
    out = [INSTRUCTIONS]
    for d in docs:
        ns = pages(d)
        if not ns:
            continue
        out.append(f"\nDOCUMENT: {d.name} ({D.TYPE_LABELS.get(d.doc_type, d.doc_type)}; {len(ns)} pages included)\n\n" + "".join(
            f'<page number="{n}">\n{d.page(n).text.strip()}\n</page>\n' for n in ns))
    return "".join(out)


# ------------------------------------------------------------------------------------------------ the reply

def _thousands(units: str) -> float:
    u = (units or "").lower()
    return 1e6 if "billion" in u else 1e3 if "million" in u else 1.0 if "thousand" in u else 1e-3


def _which(name: str, docs: list) -> list:
    """The documents to look for a quote in: the one it names first."""
    key = re.sub(r"\W", "", str(name or "")).lower()
    named = [d for d in docs if key and (re.sub(r"\W", "", d.name).lower() in key or key in re.sub(r"\W", "", d.name).lower())]
    return named + [d for d in docs if d not in named]


def read(answer: dict, docs: list) -> Adjustments:
    """The lines whose every number is in a quote found in the documents."""
    k = _thousands(S.plain_units(str(answer.get("units") or "")))
    ends = {str(p).strip().lower(): str(v)[:10] for p, v in (answer.get("periods") or {}).items() if _day(v)}
    out = Adjustments(str(answer.get("company") or ""), ends)
    for raw in answer.get("items") or []:
        if not isinstance(raw, dict):
            continue
        name, kind = str(raw.get("item") or "").strip(), str(raw.get("kind") or "").strip().lower()
        if not name or kind not in KINDS:
            continue
        nums, src = set(), []
        for s in raw.get("sources") or []:
            q = str(s.get("quote") or "") if isinstance(s, dict) else ""
            try:
                page = int(s.get("page"))
            except (TypeError, ValueError, AttributeError):
                page = None
            for d in _which(s.get("document"), docs) if q else []:
                got, on = D.check_citation(q, page, d)
                if got in (D.FOUND, D.OTHER_PAGE):
                    nums |= S._numbers(q)
                    src.append(f'{d.name}, p.{on[0] if got == D.OTHER_PAGE and on else page}: "{q}"')
                    break
        vals = {}
        for p, v in (raw.get("values") or {}).items():
            p, x = str(p).strip().lower(), S._value(v)
            p = p if p in (YTD, PRIOR, LTM) else re.sub(r"\D", "", p)[:4]
            if x is None or not (p in (YTD, PRIOR, LTM) or len(p) == 4):
                continue
            if src and (x == 0 or any(abs(abs(x) - abs(n)) < 1e-9 for n in nums)):
                vals[p] = x * k
        lost = [p for p in raw.get("values") or {} if S._value((raw.get("values") or {})[p]) is not None]
        if len(vals) < len(lost):
            out.problems.append(name)
        if vals:
            out.lines.append(Line(name, kind, vals, " | ".join(src)))
    # several totals ("Consolidated EBITDA", then "Adjusted Consolidated EBITDA"): the one its lines add up to, else the first
    totals = out.of("adjusted_ebitda")
    best = min(totals, key=lambda t: len(_odd(out, t, k)), default=None)
    if best is not None:
        owners = OWNERS.search(best.name)
        out.lines = [x for x in out.lines if x is best or x.kind != "adjusted_ebitda" and (owners or not OWNERS.search(x.name)
                                                                                         or x.kind != "adjustment")]
        out.odd = _odd(out, best, k)
    return out


OWNERS = re.compile(r"EBITDA\b.*\battributable to", re.I)              # the total split between owners, printed under it


def _odd(adj: Adjustments, total: Line, k: float) -> list:
    """The periods whose lines don't add up to this total."""
    out, owners = [], OWNERS.search(total.name)
    for p, t in total.values.items():
        parts = [x for x in adj.lines if x.kind not in ("ebitda", "adjusted_ebitda") and p in x.values
                 and (owners or not OWNERS.search(x.name))]
        got = sum(x.values[p] for x in parts)
        if parts and any(x.kind == "net_income" for x in parts) and abs(got - t) > max(0.6 * k * len(parts), 0.005 * abs(t)):
            out.append(p)
    return out


def problem(adj: Adjustments) -> str:
    """Why the reply can't be used, or ""."""
    if not adj.of("adjusted_ebitda") or not adj.of("adjustment"):
        return "The Adjusted EBITDA total and its adjustments were not both found in the documents' own words." + (
            f" Not found: {', '.join(adj.problems[:6])}." if adj.problems else "")
    if adj.odd:
        return ("The lines don't add up to the Adjusted EBITDA printed for " + ", ".join(
            {YTD: "the year to date", PRIOR: "last year's same months", LTM: "the last twelve months"}.get(p, p) for p in adj.odd) +
            ". A line is missing, or a number is from another column.")
    return ""


# ------------------------------------------------------------------------------------------------ the tab

def year_keys(adj: Adjustments, ends: list) -> list:
    """The reading's key for each of the model's fiscal year ends (ISO dates), or None."""
    out = []
    for e in ends:
        day = _day(e)
        hit = next((k for k in adj.years if (d := _day(adj.periods.get(k))) and day and abs((d - day).days) <= 10), None)
        if hit is None and e[:4] in adj.years and not _day(adj.periods.get(e[:4])):
            hit = e[:4]
        out.append(hit)
    return out


PLUG = "Difference from the income statement (net)"
KEPT = "Adjustments found in the 10-Qs (no table for the last twelve months)"


def into_sheet(ws, adj: Adjustments, ends: list, put, money: str, ltm: bool = True, ltm_end: str = "", starts: list = None) -> bool:
    """Put the company's adjustments on the Adjusted EBITDA tab. ends: the two fiscal year ends in columns D and E. A year
    the reading doesn't have keeps the app's own adjustments, added up on one row. ltm_end: the day column F ends; on the year's own last day (no 10-Q
    since the 10-K) it is the year itself. put(ws, cell, value, format, blue). starts: the places the list can start from, each
    (label, {column: (formula, amount)}): the one the company's own lines lead from to its total is used, so nothing is left over (a list
    that starts at net income has gains and other income in it, which operating profit never had)."""
    keys = dict(zip("DE", year_keys(adj, ends)))
    if not any(keys.values()):
        return False
    the_year = bool(ltm and keys["E"] and ltm_end and ltm_end[:10] == ends[-1][:10])
    ytd_end, col_f = adj.ltm_end(), _day(ltm_end)
    use_ltm = the_year or bool(ltm and keys["E"] and adj.ltm_ok() and (not (ytd_end and col_f) or abs((ytd_end - col_f).days) <= 10))
    last = keys["E"]
    keys = {c: k for c, k in keys.items() if k}
    kept = {c: sum(v for r in ROWS if isinstance(v := ws[f"{c}{r}"].value, (int, float)))
            for c in "DEF" if c not in keys and not (c == "F" and use_ltm) and (c != "F" or ltm)}
    kept = {c: v for c, v in kept.items() if abs(v) >= 0.5}

    def cells(x) -> dict:
        got = {c: x.values.get(k, 0.0) for c, k in keys.items()}
        if use_ltm:
            got["F"] = (x.values.get(last, 0.0) if the_year else x.values.get(LTM, 0.0) if adj.printed() else
                        x.values.get(last, 0.0) + x.values.get(YTD, 0.0) - x.values.get(PRIOR, 0.0))
        return got

    rows = [(x.name, cells(x)) for x in adj.of("adjustment")]
    rows = [(n, v) for n, v in rows if any(abs(a) >= 0.5 for a in v.values())]
    total = {c: adj.total().get(k) for c, k in keys.items()}
    if use_ltm:
        total["F"] = adj.total().get(last) if the_year else adj.ltm(adj.total())
    total = {c: t for c, t in total.items() if t is not None}

    def left(start) -> float:
        """What the company's lines leave unexplained, the largest column."""
        return max((abs(t - start[1][c][1] - sum(v.get(c, 0.0) for _, v in rows)) if c in start[1] else float("inf")
                    for c, t in total.items()), default=0.0)
    start = min(starts or [], key=left, default=None)
    if start is not None and left(start) != float("inf"):
        put(ws, "B6", start[0])
        for c, (formula, _) in start[1].items():
            if c != "F" or ltm:
                ws[f"{c}6"] = formula
    whole = start is not None and left(start) <= max(1.0, 0.0001 * max((abs(t) for t in total.values()), default=0.0))
    room = len(ROWS) - (not whole) - bool(kept)
    if len(rows) > room:                                   # the smallest go together, named
        big = sorted(rows, key=lambda r: -max(abs(a) for a in r[1].values()))[:room - 1]
        rest = [r for r in rows if r not in big]
        cols = {c for r in rest for c in r[1]}
        rows = [r for r in rows if r in big] + [(f"Other ({len(rest)} smaller: " + "; ".join(n for n, _ in rest)[:90] + ")",
                                                 {c: sum(r[1].get(c, 0.0) for r in rest) for c in cols})]
    if kept:
        rows.append((KEPT if list(kept) == ["F"] else "Adjustments found in the filings", kept))
    for r in ROWS:
        for c in "CDEF":
            ws[f"{c}{r}"] = None
    n = ROWS[0]
    for name, vals in rows:
        put(ws, f"C{n}", name[:120], None, True)
        for c, v in vals.items():
            put(ws, f"{c}{n}", round(v, 3), money, True)
        n += 1
    # only when the company's lines don't lead to its total from any start: the rest, so the tab still ends on it
    if not whole:
        put(ws, f"C{n}", PLUG, None, True)
    for c, t in total.items() if not whole else ():
        ws[f"{c}{n}"] = f"={round(t, 3)}-{c}6-SUM({c}{ROWS[0]}:{c}{n - 1})"
        ws[f"{c}{n}"].number_format = money
    put(ws, "C22", "Reported Adj. EBITDA (the company's own figure)", None, True)
    for c, t in total.items():
        put(ws, f"{c}22", round(t, 3), money, True)
    return True
