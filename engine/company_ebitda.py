"""The company's own Adjusted EBITDA, from the reconciliation table in its earnings releases already saved on this
computer (data/sec_filings; nothing is downloaded here). It is shown beside our figure and never used in a ratio.

A table counts only when its net income is the one in the 10-K, so a wrong column, unit or company gives nothing."""
import datetime as dt
import html
import re
from pathlib import Path

from .sec_filings import CACHE

ADJ_ROW = re.compile(r"^(total )?(adjusted|normalized) (corporate )?EBITDA(\s*\(\w{1,2}\))*$", re.I)
NET_ROW = re.compile(r"^net (income|loss|earnings)\b(?!.*\b(per|margin|adjusted|normalized|non-?controlling)\b)", re.I)
SPAN = re.compile(r"(three|six|nine|twelve) months ended|(?:fiscal )?years? ended", re.I)
MONTHS = {"three": 3, "six": 6, "nine": 9, "twelve": 12}
NUMBER = re.compile(r"^\(?\$?\s*\(?\s*\d[\d,]*(\.\d+)?\s*\)?$")


def _number(s: str):
    """A printed amount; None for text. A dash is a zero."""
    if re.fullmatch(r"[\u2013\u2014\u2015-]", s):
        return 0.0
    if not NUMBER.match(s):
        return None
    v = float(re.sub(r"[^\d.]", "", s))
    return -v if "(" in s else v


def tables(page: str) -> list:
    """Every table as rows of non-empty cells."""
    out = []
    for t in re.findall(r"<table.*?</table>", page, re.S | re.I):
        rows = []
        for r in re.findall(r"<tr.*?</tr>", t, re.S | re.I):
            cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                     for c in re.findall(r"<t[dh].*?</t[dh]>", r, re.S | re.I)]
            cells = [c for c in cells if c and c not in ("$", "%", ")", ")%")]
            if cells:
                rows.append(cells)
        out.append(rows)
    return out


def _columns(rows: list) -> list:
    """[(months, month number, year)] for a table headed "Nine Months Ended September 30, | ..." over "2026 | 2025"."""
    for n, r in enumerate(rows[:6]):
        years = [int(c) for c in r if re.fullmatch(r"20\d\d", c)]
        if not years:
            continue
        spans = [c for x in rows[:n] for c in x if SPAN.search(c)]
        if not spans or len(years) % len(spans):
            return []
        each, out = len(years) // len(spans), []
        for k, s in enumerate(spans):
            m = SPAN.search(s)
            month = next((i for i in range(1, 13) if dt.date(2000, i, 1).strftime("%B").lower() in s.lower()), None)
            if month is None:
                return []
            out += [(MONTHS.get((m.group(1) or "twelve").lower()), month, y) for y in years[k * each:(k + 1) * each]]
        return out
    return []


def in_page(page: str) -> dict:
    """{(months, month, year): (Adjusted EBITDA, net income)} in $000s."""
    unit = re.search(r"\bin (millions|thousands)\b", page, re.I)
    if not unit:
        return {}
    k, out = 1000.0 if unit.group(1).lower() == "millions" else 1.0, {}
    for rows in tables(page):
        cols = _columns(rows)
        net = next((r for r in rows if NET_ROW.match(r[0]) and len(r) == len(cols) + 1), None)
        adj = [r for r in rows if ADJ_ROW.match(r[0]) and len(r) == len(cols) + 1]
        if not cols or net is None or len(adj) != 1 or rows.index(adj[0]) < rows.index(net):
            continue
        for c, a, n in zip(cols, adj[0][1:], net[1:]):
            a, n = _number(a), _number(n)
            if a is not None and n is not None:
                out.setdefault(c, (a * k, n * k))
    return out


def read(cik, years: list, ltm_end: str, net_income: dict, cache: Path = None) -> dict:
    """{fiscal year end or "LTM": the company's own Adjusted EBITDA, $000s}. years: fiscal year ends (ISO dates).
    net_income: {fiscal year end: $000s}, to check that the table is the right one."""
    got = {}
    for p in sorted(((cache or CACHE) / str(int(cik))).glob("*/*.htm")):
        page = p.read_text(encoding="utf-8", errors="replace")
        if re.search(r"(adjusted|normalized) (corporate )?EBITDA", page, re.I):
            got.update(in_page(page))
    out = {}
    for y in years:
        d = dt.date.fromisoformat(y)
        x = got.get((12, d.month, d.year))
        if x and net_income.get(y) is not None and abs(x[1] - net_income[y]) <= 1500:
            out[y] = x[0]
    last, q = dt.date.fromisoformat(years[-1]), dt.date.fromisoformat(ltm_end)
    months = (q.year - last.year) * 12 + q.month - last.month
    now, before = got.get((months, q.month, q.year)), got.get((months, q.month, q.year - 1))
    if years[-1] in out and now and before and 0 < months < 12:
        out["LTM"] = out[years[-1]] + now[0] - before[0]
    return out
