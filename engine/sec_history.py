"""The 10-K numbers for the model checks when no 10-K has been uploaded and read: the income statement and balance sheet
SEC publishes with each 10-K (engine/sec_statements.py), in the shape the comparison takes.

    company_of(data) -> (ticker, name, cik) or None      which company a model file is for
    read(cik) -> Statements or None
    history(statements, company) -> segments.History"""
from __future__ import annotations

import io
import re
from typing import Optional

import openpyxl

from . import sec_facts, sec_statements, segments as S, statements as T

REVENUE = re.compile(r"\b(revenues?|(net )?sales)\b", re.I)


def company_of(data: bytes, rows: Optional[list] = None) -> Optional[tuple]:
    """The company named in a model's heading: its ticker, else its name exactly as SEC lists it."""
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    said = {}
    for ws in wb.worksheets[:3]:
        for row in ws.iter_rows(min_row=1, max_row=15, max_col=12, values_only=True):
            cells = [str(v).strip() for v in row if v not in (None, "")]
            for a, b in zip(cells, cells[1:]):
                key = a.lower().rstrip(":")
                if key in ("ticker", "company name"):
                    said.setdefault(key, b)
    wb.close()
    rows = rows if rows is not None else sec_facts.companies()
    ticker = said.get("ticker", "").upper()
    hit = next((r for r in rows if r[0] == ticker), None) if ticker else None
    if hit is None and said.get("company name"):
        plain = S._key(said["company name"])
        hit = next((r for r in rows if S._key(r[1]) == plain), None)
    return hit


def read(cik, fetch: bool = True) -> Optional[T.Statements]:
    facts, _ = sec_facts.load(cik, fetch=fetch)
    if facts is None:
        return None
    got = sec_statements.annual(cik, [sec_facts.fiscal_end(e) for e in facts.year_ends(5)], fetch=fetch)
    return got.statements if got is not None and got.statements.of(T.IS) and got.statements.of(T.BS) else None


def history(st: T.Statements, company: str = "") -> S.History:
    """Every statement line as a company total. Segment results aren't on these pages: they still need the 10-K itself."""
    lines = []
    for x in st.lines:
        kind = "cost"
        if x.role == "subtotal" and x.statement == T.IS:
            kind = "revenue" if REVENUE.search(x.item) and not re.search(r"cost|expense", x.item, re.I) else "profit"
        elif x.role == "revenue":
            kind = "revenue_part"
        lines.append(S.Line(S.TOTAL, x.item, kind, st.units, dict(x.values), dict(x.sources)))
    if not any(x.kind == "revenue" for x in lines):                  # one revenue line, no total under it
        parts = [x for x in lines if x.kind == "revenue_part"]
        if len(parts) == 1:
            parts[0].kind = "revenue"
    lines.sort(key=lambda x: x.kind != "revenue")
    return S.History(company, st.units, list(st.years), [S.TOTAL], lines, list(st.problems), list(st.checks))
