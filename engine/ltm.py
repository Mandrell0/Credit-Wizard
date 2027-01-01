"""The last twelve months (LTM) of the revenue and cost builds, from the latest 10-K and the 10-Q filed after it.

    quarter_file(doc, names)            the 10-Q's file for the AI: the year-to-date columns only
    problem(reading, history, months)   why a reading can't be used (e.g. the three-month columns were read), or ""
    columns(history, reading, ...)      LTM: {(segment, line): value} for every line of both builds

LTM = the last fiscal year + this year's months so far - the same months of last year. A 10-Q prints both year-to-date
columns, so one 10-Q is enough: the earlier ones are already inside it, and no 10-Q covers the fourth quarter.
The ratios are worked out from the LTM amounts by the builds' own rules (the LTM takes the last actual year's place).
"""
from __future__ import annotations

import copy
import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Optional

from . import cost_build as C
from . import documents as D
from . import segment_build as B
from . import segments as S

TAG = "_ltm"                                   # a 10-Q's LTM reading is saved beside its guidance reading
FLOW = re.compile(r"depreciation|amortization", re.I)          # the "other" lines the builds use; assets are not a flow
WORDS = {3: "three", 6: "six", 9: "nine"}

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are reading pages from a company's quarterly report (10-Q) for a student credit fund, to work out the last twelve
months. Each page is marked <page number="N">.

READ ONLY THE YEAR-TO-DATE COLUMNS (the {months} months ended {end}, and the same {months} months of the year before).
{three}
Reply with ONE JSON object for this file, in its own code block:
{{
  "file": "the file name given on the DOCUMENT line at the end of these instructions",
  "company": "the company's name",
  "document": "10-Q for the period ended {end}",
  "units": "the units of the dollar amounts, e.g. millions of US dollars",
  "years": [{y1}, {y0}],
  "segments": ["the reportable segments"],
  "items": [
    {{"segment": "a segment name, or "Corporate", or "Total" for the company as a whole",
     "item": "the line's name",
     "kind": "revenue | revenue_part | cost | profit | event | other | income_statement",
     "role": "for income_statement lines only: revenue, operating_cost, d_and_a, one_off, interest, other_income, tax, discontinued or subtotal",
     "unit": "e.g. $ millions",
     "values": {{"{y1}": 3711, "{y0}": 3650}},
     "sources": [{{"page": 12, "quote": "the table row copied exactly, with its numbers"}}]}}
  ]
}}

In "values", "{y1}" is the {months} months ended {end}, and "{y0}" the same months a year earlier.

Kinds:
- revenue: each segment's total revenue (or sales), and "Total" for the company's.
- revenue_part: the pieces of a segment's revenue (by product line, country, ...), each named "Revenue: <piece>".
- cost: each expense the 10-Q reports for a segment, and Corporate's.
- profit: the segment profit measure, per segment, for Corporate, and the Total.
- event: the revenue a large one-off event (an emergency response, a disaster, one very large project) brought a segment in the
  {months} months, when the text gives it, also when it says so only for the last three; the item names the event. Only "{y1}" is needed.
- other: depreciation and amortization by segment.
- income_statement: every line of the consolidated income statement, in order, with segment "Total", including subtotals. Leave out
  per-share data, share counts and the lines after net income.
{names}
Rules:
- Copy every number exactly as printed, in the document's units. Numbers in brackets, e.g. (16), are negative: -16. A
  dash (—) means zero: 0.
- Each quote must be copied word for word from the page it cites, and must contain the numbers it supports. When the two
  years are in separate tables, give a source for each.
- Do not work anything out yourself (no sums, no differences): only numbers printed in the pages.
- Leave out a line the 10-Q gives only for three months.
"""


@dataclass
class Ltm:
    label: str                                 # "LTM 9/30/26"
    how: str                                   # what it is made of, in one sentence
    values: dict = field(default_factory=dict)       # {(segment or "All", line): value}
    sources: dict = field(default_factory=dict)      # {(segment, line): the three numbers with their pages}
    notes: list = field(default_factory=list)
    cost_notes: list = field(default_factory=list)
    quarters: int = 0                          # how many quarters of the new fiscal year are in it

    def get(self, segment: str, line: str) -> Optional[float]:
        return self.values.get((segment, line))


def months_between(year_end: str, quarter_end: str) -> int:
    """The months from the 10-K's year end to the 10-Q's quarter end (3, 6 or 9), or 0 when the 10-Q does not follow it."""
    a, b = dt.date.fromisoformat(year_end[:10]), dt.date.fromisoformat(quarter_end[:10])
    n = round((b - a).days / 91.3) * 3
    return n if n in WORDS else 0


def quarter_for(tenks: list, others: list):
    """(the newest 10-K, the newest 10-Q that follows it or None), from documents with their dates."""
    tenks = [d for d in tenks if d.date]
    if not tenks:
        return None, None
    k = max(tenks, key=lambda d: d.date)
    qs = [d for d in others if d.doc_type == "10q" and d.date and months_between(k.date, d.date)]
    return k, max(qs, key=lambda d: d.date, default=None)


def long_date(day: str) -> str:
    d = dt.date.fromisoformat(day[:10])
    return f"{d:%B} {d.day}, {d.year}"


def quarter_file(doc, months: int, history=None) -> str:
    """history: the 10-Ks read so far, so the AI names the lines as the 10-K does."""
    y1 = int(doc.date[:4])
    names = ""
    if history is not None:
        lines = [x for x in history.lines if _flow(x)]
        if lines:
            names = ("\nThe 10-K's names, to use for the same lines, also when the 10-Q has renamed them (leave out those it does not give):\n"
                     + "\n".join(f"- {x.segment} | {x.item} | {x.kind}" for x in lines) + "\n")
    three = "Never use the three-month columns.\n" if months > 3 else ""
    pages = S.relevant_pages(doc)
    body = "".join(f'<page number="{n}">\n{doc.page(n).text.strip()}\n</page>\n' for n in pages)
    if re.search(r"weeks\s+ended", body, re.I):
        three += "This company counts weeks: the year-to-date columns are the longer ones (e.g. \"Forty Weeks Ended\").\n"
    return (INSTRUCTIONS.format(months=WORDS[months], end=long_date(doc.date), y1=y1, y0=y1 - 1, names=names, three=three)
            + f"\nDOCUMENT: {doc.name} ({D.TYPE_LABELS.get(doc.doc_type, doc.doc_type)}, {doc.page_count} pages; "
              f"{len(pages)} pages included)\n\n{body}")


def _unmatched(theirs: list, ours: list, months: int, last: int, year: int) -> dict:
    """{id of a 10-K line: the 10-Q's line} for lines renamed since: what is left on both sides, in order, when as many are left and
    the amounts fit."""
    if len(theirs) != len(ours):
        return {}
    pairs = list(zip(theirs, ours))
    fits = all(x.values.get(last) and 0.6 <= i.values[year - 1] / x.values[last] / (months / 12) <= 1.5 for x, i in pairs)
    return {id(x): i for x, i in pairs} if fits else {}


_dollars = S.dollars


def company_items(reading, h, months: int, year: int, depreciation: Optional[dict] = None) -> list:
    """The 10-Q's income statement as items of h, the company read as one segment (whole_company.history). depreciation: {year: D&A}
    of the same months, in h's units, for a history whose largest cost is without the D&A inside it."""
    from . import statements as T
    from . import whole_company as W
    q = W.history(T.collect([reading]), h.company)
    if q is None:
        return []
    last, inside, scale = h.years[-1], " (without D&A)", _dollars(reading.units) / _dollars(h.units)
    if scale != 1:                                           # SEC's own statements are in thousands
        for x in q.lines:
            x.values = {y: v * scale for y, v in x.values.items()}
    mine = [x for x in h.lines if x.kind in ("revenue", "revenue_part", "cost", "other") and last in x.values]
    theirs = [x for x in q.lines if x.kind in ("revenue", "revenue_part", "cost", "other") and all(y in x.values for y in (year, year - 1))]
    taken = next((x for x in mine if x.item.endswith(inside)), None)
    known = bool(depreciation) and all(depreciation.get(y) for y in (year, year - 1))
    if taken is not None and not known:                      # its costs would not mean the same: the revenue only
        mine = [x for x in mine if x.kind in ("revenue", "revenue_part")]
    pairs = {}
    for kind in ("revenue", "revenue_part", "cost", "other"):
        ours, others = [x for x in mine if x.kind == kind], [x for x in theirs if x.kind == kind]
        for x in ours:
            hit = next((i for i in others if S._key(i.item) == S._key(x.item.removesuffix(inside))
                        and S._key(i.segment) == S._key(x.segment)), None)
            if hit is not None:
                pairs[id(x)] = hit
        used = {id(i) for i in pairs.values()}
        pairs.update(_unmatched([x for x in ours if id(x) not in pairs], [i for i in others if id(i) not in used], months, last, year))
    out = []
    shown = {y: sum(i.values[y] for i in theirs if i.kind == "other") for y in (year, year - 1)}
    for x in mine:
        i = pairs.get(id(x))
        if x.kind == "other" and taken is not None:
            vals, i = {y: depreciation[y] for y in shown}, None
        elif i is None:
            continue
        else:
            vals = {y: i.values[y] - (depreciation[y] - shown[y] if x is taken else 0.0) for y in shown}
        src = [{"page": i.sources[y][1], "quote": i.sources[y][2], "check": D.FOUND} for y in shown if y in i.sources] if i else []
        out.append(S.Item(x.segment, x.item, x.kind, x.unit, vals, src or [
            {"page": None, "quote": "depreciation and amortization in the cash flow statement, from SEC's data", "check": D.FOUND}], True,
            document=reading.document))
    costs, revenue = [i for i in out if i.kind == "cost"], next((i for i in out if i.kind == "revenue"), None)
    profit = next((x for x in h.lines if x.kind == "profit" and last in x.values), None)
    if profit is not None and revenue is not None and costs and len(costs) == sum(x.kind == "cost" for x in mine):      # worked out as the 10-K's is
        out.append(S.Item(profit.segment, profit.item, "profit", profit.unit, {y: revenue.values[y] - sum(i.values[y] for i in costs) for y in shown},
                          [{"page": None, "quote": "revenue less the running costs listed here", "check": D.FOUND}], True, document=reading.document))
    return out


def _flow(x) -> bool:
    return x.kind in ("revenue", "revenue_part", "cost", "profit") or (x.kind == "other" and bool(FLOW.search(x.item)))


def _items(reading, years: tuple) -> list:
    return [i for i in reading.items if i.checked and _flow(i) and all(y in i.values for y in years)]


def _match(line, items: list):
    """The 10-Q's item for a 10-K line: the same segment and name, or its segment's one revenue line."""
    own = [i for i in items if S._key(i.segment) == S._key(line.segment)]
    same = next((i for i in own if S._key(i.item) == S._key(line.item)), None)
    if same or line.kind == "cost":
        return same
    if line.kind == "revenue_part":
        return next((i for i in own if i.kind == "revenue_part" and S._key(B._piece_name(i)) == S._key(B._piece_name(line))), None)
    alike = [i for i in own if i.kind == line.kind]
    return alike[0] if line.kind == "revenue" and len(alike) == 1 else None


def problem(reading, history, months: int, year: int) -> str:
    """Why the 10-Q's numbers can't be used, or "". year: the 10-Q's own year."""
    items = _items(reading, (year, year - 1))
    revenue = [i for i in items if i.kind == "revenue"]
    if not revenue:
        return "No segment revenue was found for both year-to-date periods."
    if history is None:
        return ""
    last = max((y for x in history.lines if x.kind == "revenue" for y in x.values), default=None)
    slips = []
    want = [x for x in history.lines if x.kind == "revenue" and x.values.get(last) and x.segment != S.TOTAL]
    lost = [x.segment for x in want if _match(x, items) is None]
    tried = {S._key(i.segment) for i in reading.items if i.kind == "revenue" and i not in items}
    failed = [n for n in lost if S._key(n) in tried]
    if failed or (want and len(lost) == len(want)):
        return (f"The revenue of {', '.join(failed or lost)} for both year-to-date periods was not found in the 10-Q's own words. "
                "Give it under the 10-K's segment name, with the table row copied exactly.")
    for x in history.lines:
        i = _match(x, items) if _flow(x) and x.values.get(last) else None
        if i is None:
            continue
        share = i.values[year - 1] / x.values[last]
        if x.kind != "revenue":                  # a row prints both columns, so its quote can't tell which was read
            if months > 3 and abs(share / 0.25 - 1) <= 0.15:
                slips.append(f"{x.segment}: {x.item}")
            continue
        if not 0.6 <= share / (months / 12) <= 1.5:
            what = "the three-month columns" if months > 3 and share < months / 12 else "other units or columns"
            return (f"{x.segment}'s revenue for the {WORDS[months]} months of {year - 1} is {share * 100:.0f}% of the full year's, "
                    f"so these look like {what}. The year-to-date columns are needed.")
    if slips:
        return (f"These look like the three-month columns, not the {WORDS[months]} months: {', '.join(slips)}.")
    return ""


def _source(x, i, last: int, year: int) -> str:
    def cite(v):
        s = next((s for s in i.sources if s["check"] in (D.FOUND, D.OTHER_PAGE)
                  and {v, abs(v)} & S._numbers(s["quote"])), i.sources[0])
        return f'{S._fmt(v)} ({i.document}{f", p.{s['page']}" if s["page"] else ""}: "{s["quote"]}")'
    doc, page, quote = x.sources[last]
    return (f'{S._fmt(x.values[last])} ({doc}{f", p.{page}" if page else ""}: "{quote}") + {cite(i.values[year])} − {cite(i.values[year - 1])}')


def _shifted(h, reading, year: int) -> tuple:
    """The 10-K history with the LTM in the last fiscal year's place; a line the 10-Q does not give has no value there."""
    items, last, sources, lines = _items(reading, (year, year - 1)), h.years[-1], {}, []
    for x in h.lines:
        if x.kind == "acquired" or x.of.lower().startswith("without"):
            continue                             # a business bought in the last fiscal year is not apart in the LTM
        x = copy.copy(x)
        x.values, x.sources = dict(x.values), dict(x.sources)
        i = _match(x, items) if last in x.values and _flow(x) else None
        if i is None:
            x.values.pop(last, None)
        else:
            sources[(x.segment, x.item)] = _source(x, i, last, year)
            x.values[last] = x.values[last] + i.values[year] - i.values[year - 1]
        if x.values:
            lines.append(x)
    out = copy.copy(h)
    out.lines = lines
    return out, sources


def columns(h, reading, quarter_end: str, months: int, rsimple: bool = False, csimple: bool = False,
            depreciation: Optional[dict] = None) -> Optional[Ltm]:
    """The LTM value of every line of the builds, or None when it can't be worked out. depreciation: see company_items."""
    year, last = int(quarter_end[:4]), h.years[-1]
    if h.whole:
        reading = copy.copy(reading)
        reading.items = company_items(reading, h, months, year, depreciation)
    if problem(reading, h, months, year):
        return None
    day = dt.date.fromisoformat(quarter_end[:10])
    out = Ltm(f"LTM {day.month}/{day.day}/{day:%y}",
              f"Fiscal {last} + the {WORDS[months]} months to {long_date(quarter_end)} − the same months a year earlier.")
    out.quarters = months // 3
    s_, src = _shifted(h, reading, year)
    if not B.buildable(s_) or not any(x.kind == "revenue" and x.segment != S.TOTAL and last in x.values for x in s_.lines):
        return None
    base = B.build(h, simple=rsimple)
    a = B.build(s_, simple=rsimple)
    missing = [s.name for s in base.segments if last in s.revenue and last not in next(
        (t.revenue for t in a.segments if t.name == s.name), {})]
    v = out.values
    for i in reading.items:
        if i.kind == "event" and i.checked and i.values.get(year):
            page = next((f", p.{s['page']}" for s in i.sources if s.get("page")), "")
            out.notes.append(f"The last twelve months include about {i.values[year]:g} {re.sub(r'(?<=illion)s|[$] ?', '', i.unit)} of {i.segment} revenue "
                             f"from a one-off event ({i.item}{page}), which may not repeat.".replace("about ", "about $" if "$" in i.unit else "about ", 1))

    def take(seg, rows):
        for r in rows:
            if r.basis or r.name in (C.VOLUME_ROW, B.PRICE_ROW) or r.input_key.endswith(("|unit", "|infl", "|follow", "|fuel", "|rest|share")):
                continue                         # a 10-Q's volumes and prices are not read, so these have no LTM
            if r.kind != "growth" and r.values.get(last) is not None:
                v[(seg, r.name)] = r.values[last]

    for s in a.segments:
        if last in s.revenue:
            take(s.name, s.rows)
            v[("All", f"{s.name} revenue")] = s.revenue[last]
    if a.joined is not None:
        take(a.joined.name, a.joined.rows)
    if missing and base.joined is not None and a.joined is None and last in a.total:      # the 10-Q has the total, not its lines
        out.notes.append(f"The 10-Q does not split revenue into {' and '.join(missing)}, so only the total has an LTM.")
        missing = []
        v[("All", "Total revenue")] = a.total[last]
    elif missing:
        out.notes.append(f"The 10-Q gives no revenue for {', '.join(missing)}, so the company's total has no LTM.")
    else:
        v[("All", "Total revenue")] = a.total[last]
        if abs(a.other.get(last) or 0) > 1e-9:
            v[("All", "Other (the reported total less the segments)")] = a.other[last]
    _costs(out, h, s_, base, a, last, csimple, take, bool(missing))
    for s in base.segments:                              # a line on volume x price is "<line> revenue" there, and has no volume in a 10-Q
        for pc in s.plan.get("pieces") or []:
            if pc["type"] == "vxp" and (s.name, pc["name"]) in v:
                v.setdefault((s.name, f"{pc['name']} revenue"), v[(s.name, pc["name"])])
    for (seg, item), text in src.items():
        names = {item, B._piece_name(S.Line(seg, item, "", ""))}
        names |= {f"{n} revenue" for n in names if n != seg}
        if any(x.kind == "revenue" and x.segment == seg and x.item == item for x in h.lines):
            names = {f"{seg} revenue"} if seg != S.TOTAL else set()
            if seg != S.TOTAL:
                out.sources[("All", f"{seg} revenue")] = text
        line = B._piece_name(S.Line(seg, item, "", ""))
        if a.joined is not None and ("All", f"{line} revenue") in v:       # a line of revenue with a build of its own
            out.sources[("All", f"{line} revenue")] = out.sources[(line, f"{line} revenue")] = text
        for n in names:
            if (seg, n) in v:
                out.sources[(seg, n)] = text
    return out


def _costs(out: Ltm, h, s_, base, a, last: int, simple: bool, take, missing: bool) -> None:
    full, now = C.build(h, base, simple=simple), C.build(s_, a, simple=simple)
    left = []
    for f in full.segments:
        n = next((x for x in now.segments if x.name == f.name), None)
        # the same lines, and D&A added back in both or in neither: else the numbers would not mean the same
        lines = {x.item: getattr(x, "parts", None) for x, _ in f.lines if last in x.values}
        got = {x.item: getattr(x, "parts", None) for x, _ in n.lines if last in x.values} if n else {}
        if lines != got or (f.ebitda.get(last) is None) != (n.ebitda.get(last) is None):
            left.append(f.name)
            continue
        take(f.name, n.rows)
        if n.ebitda.get(last) is not None:
            out.values[("All", f"{f.name} adjusted EBITDA")] = n.ebitda[last]
    if left:
        out.cost_notes.append(f"The 10-Q does not give every cost and D&A line of {', '.join(left)}, so its costs have no LTM.")
        return
    if missing or not full.segments:
        return
    v = out.values
    for item in dict.fromkeys(k for s in now.segments for k in s.costs):
        got = now.total(item).get(last)
        if got is not None:
            shown, share = C.shown_sign(item, {last: got}, {})
            v[("All", item)] = shown[last]
            if v.get(("All", "Total revenue")):
                v[("All", f"{item}, % of revenue")] = share[last] / v[("All", "Total revenue")]
    ebitda = now.total("Adjusted EBITDA").get(last)
    if ebitda is not None and full.total("Adjusted EBITDA").get(last) is not None:
        v[("All", "Adjusted EBITDA")] = ebitda
        if v.get(("All", "Total revenue")):
            v[("All", "Adjusted EBITDA margin")] = ebitda / v[("All", "Total revenue")]
