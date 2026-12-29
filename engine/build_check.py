"""Checks of the revenue and cost builds against the 10-K itself, and a second reading by the AI when one isn't good enough.

    revenue_findings(history, analysis, docs, ltm)         what looks wrong or too thin in the Revenue build
    cost_findings(history, analysis, costs, readings)      the same for the Cost build
    check_file(doc, kind, history, findings)               the file for the AI: more pages, what was read, what to look for
    merge(answer, more, doc)                               the first reading with what the second one adds or corrects

The checks do not depend on a company's wording: a split of a segment's sales is found by its numbers (lines above a
total that add up to the segment's revenue), and EBITDA is held against the income statement's operating income.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass

from . import cost_build as C
from . import documents as D
from . import segment_build as B
from . import segments as S

REVENUE, COST = "revenue", "cost"
MAX_PAGES = 40
OPERATING = re.compile(r"^(?:total )?(?:consolidated )?(?:operating (?:income|profit|earnings)|(?:income|earnings|profit) from operations|"
                       r"operating (?:income|profit) \(loss\)|(?:income|earnings) \(loss\) from operations)", re.I)
COST_NEWS = 2024                 # from fiscal 2024, US companies must give each segment's significant expenses


@dataclass
class Finding:
    text: str
    reread: bool = True          # a second reading of the 10-K could fix it


def _rows(page) -> list:
    """[(label, [numbers])] of a page's printed lines."""
    out = []
    for line in page.text.split("\n"):
        m = re.match(r"\s*([A-Za-z][^\d$—–]*?)\s*(?=[\d$—–(])(.*)$", line)
        if not m:
            continue
        tail = re.sub(r"\([a-z\d]\)", " ", m.group(2))
        nums = [0.0 if t in "—–" else (-1 if t.startswith("(") else 1) * float(re.sub(r"[^\d.]", "", t))
                for t in re.findall(r"\(?\$? ?\d[\d,]*(?:\.\d+)?\)?|[—–]", tail)]
        out.append((m.group(1).strip(" :("), nums))
    return out


def splits(doc, value: float, ignore: tuple = ()) -> list:
    """[(page, [labels])]: tables whose lines add up to this number (a segment's revenue). ignore: other segments' names, whose
    lines add up to a total rather than split a segment."""
    skip, out = {S._key(x) for x in ignore}, []
    if not value or abs(value) < 100:
        return out
    for p in doc.pages:
        rows = _rows(p)
        for n, (_, nums) in enumerate(rows):
            for col, v in enumerate(nums):
                if abs(v - value) > 1e-6:
                    continue
                total, labels = 0.0, []
                for label, above in reversed(rows[max(0, n - 14):n]):
                    if len(above) != len(nums):
                        break
                    if re.match(r"(sub)?total\b", label, re.I):
                        continue
                    total += above[col]
                    if above[col]:
                        labels.insert(0, label)
                    if len(labels) >= 2 and abs(total - value) <= 0.5 * len(labels):
                        if not any(S._key(x) in skip for x in labels) and (p.number, labels) not in out:
                            out.append((p.number, labels))
                        break
    return out


def _place(labels: list) -> int:
    return B._split_rank([S.Line("", x, "revenue_part", "") for x in labels])


def _newest(docs: list):
    return max((d for d in docs if d.date), key=lambda d: d.date, default=docs[0] if docs else None)


def revenue_findings(h, a, docs: list, ltm=None) -> list:
    """a: the detailed Revenue build (not the simple version, whose single growth rates are the user's choice)."""
    out, doc, last = [], _newest(docs), a.actual[-1]
    names = tuple(s.name for s in a.segments)
    for s in a.segments:
        pieces = s.plan.get("pieces") or []
        if any(p["type"] == "vxp" and p.get("basis") != B.ESTIMATED for p in pieces) or not s.revenue.get(last) or doc is None:
            continue
        used = _place([p["name"] for p in pieces]) if len(pieces) > 1 else 9
        better = [(p, x) for p, x in splits(doc, s.revenue[last], names) if _place(x) < used]
        if better:
            page, labels = min(better, key=lambda t: _place(t[1]))
            how = "grows at one rate" if len(pieces) < 2 else "is not split by product"
            out.append(Finding(f"{s.name}'s revenue {how}, but the 10-K splits it on page {page}: {', '.join(labels[:5])}."))
        elif len(pieces) < 2 and len([x for x in h.lines if x.segment == s.name and x.kind == "revenue_part"]) > 1:
            out.append(Finding(f"{s.name}'s revenue grows at one rate: the pieces read do not add up to its revenue."))
    first = a.projected[0]
    now = ltm.get("All", "Total revenue") if ltm else None
    if now and a.case == "base" and a.total.get(first) and a.total[first] < now:
        out.append(Finding(f"{first} revenue ({a.total[first]:,.0f}) is below the last twelve months ({now:,.0f}).", False))
    return out


def _operating_income(readings: list, year: int):
    for r in readings:
        for i in r.items:
            if i.checked and i.kind == "income_statement" and OPERATING.search(i.item) and i.values.get(year):
                return i.values[year]
    return None


def cost_findings(h, a, c, readings: list, ltm=None) -> list:
    """c: the detailed Cost build."""
    out, last = [], a.actual[-1]
    if not c.segments:
        if last >= COST_NEWS:
            out.append(Finding("No costs by segment were found, though 10-Ks since 2024 must give them."))
        return out
    have = {s.name for s in c.segments}
    none = [s.name for s in a.segments if s.name not in have and s.revenue.get(last) and a.joined is None]
    if none:
        out.append(Finding(f"No costs were found for {', '.join(none)}."))
    late = False
    for s in c.segments:
        p = s.plan.get("profit")
        if p and C.AFTER_DA.search(p.item) and not C.BEFORE_DA.search(p.item):
            late = True
            out.append(Finding(f"{s.name}'s profit ({p.item}) is after depreciation and amortization, and no D&A was found to add "
                               "back, so its EBITDA is too low."))
        gap = next((r for r in s.rows if r.name == "Other adjustments"), None)
        if gap and s.revenue.get(last) and abs(gap.values.get(last) or 0) > 0.05 * s.revenue[last]:
            out.append(Finding(f"{s.name}'s costs and profit leave {abs(gap.values[last]) / s.revenue[last] * 100:.0f}% of its revenue "
                               "unexplained: a cost line may be missing."))
    income, ebitda = _operating_income(readings, last), c.total("Adjusted EBITDA").get(last)
    da = sum(s.da.get(last, 0.0) for s in c.segments)
    if income and ebitda and income > 0 and not late:
        if abs(ebitda / income - 1) < 0.015:
            out.append(Finding(f"{last} EBITDA ({ebitda:,.0f}) equals operating income ({income:,.0f}), so depreciation and "
                               "amortization is still inside the costs."))
        elif da and abs((ebitda - da) - income) > 0.25 * income:
            out.append(Finding(f"{last} EBITDA less D&A is {ebitda - da:,.0f}, but the income statement's operating income is "
                               f"{income:,.0f}: corporate costs or a cost line may be missing."))
    first = c.projected[0]
    now, next_ = ltm.get("All", "Adjusted EBITDA") if ltm else None, c.total("Adjusted EBITDA").get(first)
    if now and next_ and c.case == "base" and next_ < now:
        out.append(Finding(f"{first} EBITDA ({next_:,.0f}) is below the last twelve months ({now:,.0f}).", False))
    return out


# ------------------------------------------------------------------------------------------------ the second reading

LOOK_FOR = {
    REVENUE: """- Every split of each segment's revenue (or sales): by product line, end market, customer type, country and timing. The pieces
  of a split add up to the segment's revenue. Name them "Revenue by product: <piece>", "Revenue by country: <piece>" ...
- Volumes and prices by segment (units sold, shipments, production, average prices), as "measure", in the text as well as the
  tables. Where the text only says how much volume or price changed sales, kind "change", item "Volume" or "Price", unit "%".
- A segment that is missing, or a segment's revenue that is wrong.""",
    COST: """- Every expense given for each segment and for Corporate (cost of sales, selling, salaries, ...), as "cost".
- Each segment's profit measure, by its exact name, as "profit": operating income and EBITDA are not the same.
- Depreciation and amortization by segment and for Corporate, as "other".
- A cost that is wrong, or given to the wrong segment."""}

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

This is a SECOND CHECK of a company's annual report (10-K) for a student credit fund. A first reading gave the lines listed below,
and the {kind} build made from them is not good enough. Go through every page (each marked <page number="N">) and find
what the first reading missed or got wrong.

Look for:
{look}
{findings}
The first reading's lines (segment | line | kind | values):
{lines}

Reply with ONE JSON object for this file, in its own code block, with ONLY the lines that are new or corrected:
{{
  "file": "the file name given on the DOCUMENT line at the end of these instructions",
  "company": "the company's name",
  "document": "e.g. 10-K for the year ended December 31, 2025",
  "units": "{units}",
  "years": [2025, 2024, 2023],
  "segments": ["the reportable segments, named as in the first reading"],
  "items": [
    {{"segment": "a segment name, or "Corporate", or "Total"",
     "item": "the line's name",
     "kind": "revenue | revenue_part | cost | profit | measure | change | other",
     "unit": "e.g. $ millions",
     "of": "for measure and change: the revenue_part it goes with, or empty for the whole segment",
     "values": {{"2025": 4832, "2024": 4899, "2023": 4671}},
     "sources": [{{"page": 87, "quote": "the table row copied exactly, with its numbers"}}]}}
  ],
  "not_found": ["what you looked for and these pages do not give"]
}}

Rules:
- To correct a line, use exactly the same segment and line name as in the first reading, with all its years.
- Do not repeat a line that is already right, and do not give the same numbers again under another name.
- Copy every number exactly as printed, in the document's units. Numbers in brackets, e.g. (16), are negative: -16. A dash (—) means
  zero: 0.
- Each quote must be copied word for word from the page it cites, and must contain the numbers it supports. When the years are in
  separate tables, give a source for each.
- Do not work anything out yourself: only numbers printed in the pages.
- If nothing is missing or wrong, reply with "items": [].
"""


def check_pages(doc, history) -> list:
    """The first reading's pages, and every other page with a table that names a segment or prints one of their revenues."""
    keep = list(S.relevant_pages(doc))
    names = [x for x in history.segments if len(x) > 1] if history else []
    word = re.compile("|".join(rf"\b{re.escape(n)}\b" for n in names), re.I) if names else None
    values = {v for x in (history.lines if history else []) if x.kind == "revenue" for v in x.values.values() if abs(v) >= 100}
    scored = []
    for p in doc.pages:
        if p.number in keep or p.empty:
            continue
        rows = [r for r in _rows(p) if len(r[1]) >= 2]
        named = len(word.findall(p.text)) if word else 0
        hits = sum(1 for _, nums in rows for v in nums if v in values)
        if len(rows) >= 3 and (named or hits):
            scored.append((10 * hits + min(named, 9), p.number))
    keep += [n for _, n in sorted(scored, reverse=True)[:max(0, MAX_PAGES - len(keep))]]
    return sorted(keep)


def check_file(doc, kind: str, history, findings: list) -> str:
    lines = "\n".join(f"- {x.segment} | {x.item} | {x.kind} | " + ", ".join(f"{y}: {S._fmt(v)}" for y, v in sorted(x.values.items()))
                      for x in (history.lines if history else [])) or "- none"
    seen = [f.text for f in findings if f.reread]
    pages = check_pages(doc, history)
    body = "".join(f'<page number="{n}">\n{doc.page(n).text.strip()}\n</page>\n' for n in pages)
    return (INSTRUCTIONS.format(kind=kind, look=LOOK_FOR[kind], lines=lines, units=history.units if history else "",
                                findings="\nThe app's own checks found:\n" + "\n".join(f"- {x}" for x in seen) + "\n" if seen else "")
            + f"\nDOCUMENT: {doc.name} ({D.TYPE_LABELS.get(doc.doc_type, doc.doc_type)}, {doc.page_count} pages; {len(pages)} pages "
              f"included)\n\n{body}")


def parse(text: str, name: str) -> dict:
    """The second reading's reply; one that found nothing has an empty list of lines."""
    try:
        return S.parse_reply(text, name)
    except S.ReplyError:
        got = [o for o in S.json_objects(text or "") if o.get("items") == [] and "DOCUMENT:" not in text]
        if got:
            return got[0]
        raise


def undo(saved: dict, kind: str, doc) -> tuple:
    """(the reading as it was before this build's second checks, the other build's checks still in it): the first reading with
    the other build's replies merged in again."""
    answer, rest = saved["first"], [s for s in saved["seconds"] if s["kind"] != kind]
    for s in rest:
        answer = merge(answer, s["reply"], doc)[0]
    return answer, rest


def merge(answer: dict, more: dict, doc) -> tuple:
    """(the reading with the second one's lines, [added], [corrected], [left out: not found in the 10-K]). Only lines whose quote and
    numbers are in the 10-K are taken."""
    out = copy.deepcopy(answer)
    items = out.setdefault("items", [])
    added, fixed, failed = [], [], []
    checked = S.check_reading(answer, doc).items
    raws = [r for r in more.get("items") or [] if isinstance(r, dict)]
    for raw, new in zip(raws, S.check_reading({**more, "items": raws}, doc).items):
        name = f"{new.segment}: {new.item}"
        if new.kind in S.STATEMENT_KINDS:
            continue
        if not new.checked:
            failed.append(name)
            continue
        at = next((n for n, i in enumerate(checked) if S._key(i.segment) == S._key(new.segment) and S._key(i.item) == S._key(new.item)
                   and i.kind not in S.STATEMENT_KINDS), None)
        if at is not None:
            old = checked[at]
            if old.checked and all(old.values.get(y) == v for y, v in new.values.items()):
                continue
            keep = {str(y): v for y, v in old.values.items()} if old.checked else {}
            raw = {**raw, "values": {**keep, **{str(y): v for y, v in new.values.items()}},
                   "sources": list(raw.get("sources") or []) + (list(items[at].get("sources") or []) if keep else [])}
            items[at] = raw
            fixed.append(name)
            continue
        # the same numbers under another name would be counted twice
        if any(i.checked and i.kind == new.kind and S._key(i.segment) == S._key(new.segment) and new.values
               and all(i.values.get(y) == v for y, v in new.values.items()) for i in checked):
            continue
        items.append(raw)
        added.append(name)
    for s in more.get("segments") or []:
        if added and S._key(str(s)) not in {S._key(str(x)) for x in out.get("segments") or []} and any(
                S._key(n.split(":")[0]) == S._key(str(s)) for n in added):
            out.setdefault("segments", []).append(s)
    years = {str(y) for i in items if isinstance(i, dict) for y in (i.get("values") or {})}
    out["years"] = sorted({int(y) for y in years if re.fullmatch(r"\d{4}", y)}, reverse=True) or out.get("years")
    return out, added, fixed, failed
