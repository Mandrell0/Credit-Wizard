"""Milestone 9 step c: segment numbers from the 10-Ks, read through the user's own AI chat (free).

    relevant_pages(doc)          -> {page: why}       the segment note, revenue by geography, MD&A segment pages
    reading_file(doc)            -> str               the file to attach in the AI chat (instructions + pages)
    parse_reply(text)            -> dict              the AI's JSON reply (raises ReplyError in plain English)
    check_reading(answer, doc)   -> Reading           every quote looked up on its page, every number in a quote
    combine(readings)            -> History           five years per segment and line, newest filing first
    save_reading / load_reading                       one saved reading per document (by its fingerprint)

Nothing here reads or changes the team's model; engine/model_compare.py compares the two.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import cache_files
from . import documents as D
from .sec_facts import fiscal_end

PROMPT_VERSION = 2              # 2: the income statement and balance sheet are read too
RULES = 4                       # 2: the pages with sales by product or market are included; 3: volumes and prices in the text;
                                # 4: growth without acquisitions
KINDS = {"revenue": "Revenue", "revenue_part": "Part of revenue", "cost": "Cost", "profit": "Segment profit",
         "measure": "Operating measure", "change": "Change in volume or price", "acquired": "Bought business", "event": "One-off event", "other": "Other", "income_statement": "Income statement",
         "balance_sheet": "Balance sheet"}
STATEMENT_KINDS = ("income_statement", "balance_sheet")
_HOW = r"(?:un-?audited|interim|condensed|consolidated)\s+"        # "Condensed Consolidated", in whatever order and place
STATEMENT_TITLE = re.compile(rf"(?=.*\bconsolidated\b)(?:{_HOW})*(?:statements? of (?:{_HOW})*(?:results of )?(?:operations|income|earnings|loss)"
                             rf"(?:\s*/?\s*\((?:loss|losses|income|deficit)\))?(?! and comprehensive)|income statements?|results of operations|"
                             rf"balance sheets?|statements? of (?:{_HOW})*financial (?:position|condition))", re.I)
_TITLE_REST = re.compile(r"\s*(?:[-–—,]?\s*\(?(?:un-?audited|continued|cont.?d)\)?|\(.*\))*\s*", re.I)
TOTAL, CORPORATE = "Total", "Corporate"

NOTE_HEADING = re.compile(r"^\s*(?:note\s+)?\(?\d{1,2}(?:\.|\)|:|\s*[-\u2013\u2014])?\s*(?:the company's )?"
                          r"(?:Segments?\b|(?:Business|Operating|Reportable) Segments?|(?:Disaggregat|Revenues?\b[^\n]{0,30}\bSegment))[^.\n]{0,70}\s*$", re.I | re.M)
DISAGG = re.compile(r"revenues?,? disaggregated by|disaggregat\w* of revenue|revenue disaggregat|revenue by (?:geograph|product|segment)", re.I)
# the same table where a company says "sales" instead of "revenue" (AMETEK: "Major Products and Services")
SALES_SPLIT = re.compile(r"major products and services|disaggregat\w* of (?:net )?sales|(?:net )?sales (?:are |is )?disaggregat|"
                         r"(?:net )?sales by (?:geograph|product|segment|region|end[- ]market|market|categor|major)", re.I)
TABLE_ROW = re.compile(r"^[A-Za-z][^\n\d$]{2,80}(?:[ (]*\$? ?\(?(?:\d[\d,.]*|[\u2014\u2013-])\)?%?){2,}\s*$", re.M)
MDNA = re.compile(r"\bsegment\b", re.I)
MEASURES = re.compile(r"per day|per shipment|per hundredweight|tonnage|volumes?|production|per unit|same[- ]store|"
                      r"subscribers|units sold|average (?:price|selling)|backlog|bookings", re.I)
MAX_PAGES = 26
MAX_DRIVER_PAGES = 8            # more pages for sentences that give volumes or prices, wherever they are in the 10-K
_THINGS = (r"(?:units?|buses|vehicles|trucks|trailers|tires|tons|tonnes|barrels|pounds|gallons|cases|homes|aircraft|engines|"
           r"boats|stores|restaurants|rooms|beds|admissions|subscribers|customers|shipments|loads|passengers|volumes?)")
DRIVER_TEXT = re.compile(                          # "we sold 11,724 buses", "a 6.2% increase in average sales price per unit"
    rf"\b(?:sold|delivered|shipped|produced|booked)\s+(?:approximately |about )?\d[\d,.]*\s+(?:million |thousand )?(?:\w+ ){{0,3}}?{_THINGS}\b|"
    rf"\b\d[\d,.]*\s+(?:million |thousand )?(?:\w+ )?{_THINGS} (?:were |was )?(?:sold|delivered|shipped|produced|booked)\b|"
    r"\b\d+(?:\.\d+)?\s?%[^.]{0,60}\b(?:average (?:sales |selling |unit )?pric\w+|sales volumes?|unit (?:sales|volume)|pricing)\b|"
    r"\b(?:average (?:sales |selling |unit )?pric\w+|sales volumes?|unit (?:sales|volumes?)|pricing)\b[^.%]{0,60}\b\d+(?:\.\d+)?\s?%", re.I)
DEAL_TEXT = re.compile(                            # "acquisitions added 6%", "organic sales decreased 1%"
    r"\b(?:organic(?:ally)?|acquisitions?|acquired (?:business|compan)\w*|divestitures?)\b[^.%]{0,90}\b\d+(?:\.\d+)?\s?(?:%|percent)|"
    r"\b\d+(?:\.\d+)?\s?(?:%|percent)[^.%]{0,60}\b(?:organic(?:ally)?|(?:from|by|to|of) (?:\w+ ){0,3}acquisitions?)\b", re.I)
DEAL_ITEM = re.compile(r"\s*(?:acquisition|organic)", re.I)
SALES_TEXT = re.compile(r"\b(?:net sales|sales|revenues?)\b", re.I)
NUMBER = re.compile(r"\(?-?\$?\s*\d[\d,]*(?:\.\d+)?\)?")

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are reading pages from a company's annual report (10-K) for a student credit fund. Only the pages about the
company's business segments and its income statement and balance sheet are included, each marked
<page number="N">. Find every number the company reports BY SEGMENT, and every line of the income statement and
balance sheet, for every year shown, and give each one with the page and an exact quote.

Reply with ONE JSON object for this file, in its own code block:
{
  "file": "the file name given on the DOCUMENT line at the end of these instructions",
  "company": "the company's name",
  "document": "e.g. 10-K for the year ended December 31, 2025",
  "units": "the units of the dollar amounts, e.g. millions of US dollars",
  "years": [2025, 2024, 2023],
  "segments": ["the reportable segments, in the company's words"],
  "segment_descriptions": [
    {"segment": "a segment name from the list, or "Corporate"",
     "description": "one plain sentence, in your own words, on what the segment does (what it sells, to whom, where)",
     "page": 86, "quote": "the company's sentence describing the segment, copied exactly"}],
  "items": [
    {"segment": "a segment name from the list, or "Corporate", or "Total" for the company as a whole",
     "item": "the line's name in the company's words, e.g. Revenue, Purchased transportation, Shipments per day",
     "kind": "revenue | revenue_part | cost | profit | measure | change | acquired | event | other | income_statement | balance_sheet",
     "role": "for income_statement and balance_sheet lines only: one of the roles below",
     "unit": "e.g. $ millions, shipments, pounds, $ per hundredweight",
     "of": "for measure, change, acquired and event: the revenue_part it goes with; empty when it goes with the segment's whole revenue",
     "months": "for acquired only: the months of the year the business was owned, e.g. 6",
     "values": {"2025": 4832, "2024": 4899, "2023": 4671},
     "sources": [{"page": 87, "quote": "the table row or sentence copied exactly, with its numbers"}]}
  ],
  "price_series": [
    {"segment": "a segment name", "of": "a revenue_part, or empty for the whole segment",
     "series": "the code, from the list under Volumes and prices, of the prices closest to what it sells"}],
  "not_found": ["anything the instructions ask for that these pages do not give"]
}

Kinds:
- revenue: a segment's total revenue (and "Total" for the company's total revenue).
- revenue_part: a piece of a segment's revenue (by country, product line, fuel surcharge, ...). When the pieces
  of one split add up to the segment's revenue, name each "Revenue: <piece>", e.g. "Revenue: France"; name a
  piece that sits inside another split plainly, e.g. "Fuel surcharge revenue". When a segment's revenue is split
  more than one way, give every piece of each split and name the split: "Revenue by product: Aerospace and power",
  "Revenue by country: France", "Revenue by timing: Over time".
- cost: an expense the company reports for a segment (from the segment note's table of segment expenses).
- profit: the segment profit measure the company uses (e.g. adjusted EBITDA, operating income), per segment, for
  Corporate, and the Total.
- measure: operating measures that are not dollars (volumes, prices per unit, shipments, stores, production).
- change: how much volume, price or acquisitions alone changed a segment's sales, in % (see Volumes and prices, and
  Growth without acquisitions).
- acquired: the revenue a business bought during the year added to a segment that year; in "of", the revenue_part it went into.
- event: the revenue a large one-off event (an emergency response, a disaster, one very large project) brought a segment in a year,
  when the text gives it; the item names the event, and "of" is the revenue_part it went into.
- other: anything else given by segment (depreciation and amortization, capital expenditures).
- income_statement: every line of the consolidated income statement (statement of operations), in order, with
  segment "Total", including subtotals (operating income, net income). Leave out per-share data and share counts.
- balance_sheet: every line of the consolidated balance sheet, in order, with segment "Total", including totals.

A company with ONE reportable segment (e.g. a software company): list that one segment, give its revenue under it, and give
every line its revenue is split into (by type, product or service first, then by country) as revenue_part of that segment, with
its costs by line as cost. Its volumes and prices (customers, subscribers, units, renewal rates) go with that segment too.

Volumes and prices. Each segment's revenue is projected as volume x price, so look hard for these, in the text as well as
the tables:
- Units sold, delivered, shipped, booked or produced (what is sold, as well as raw material collected or bought), for every year given, as "measure" with "unit" e.g. "buses" or
  "millions of tires". "In fiscal 2026, 9,327 units were booked compared to 9,409" gives {"2026": 9327, "2025": 9409}.
  Use the same name for the same measure in every file, e.g. "Buses sold".
- Average selling prices, as "measure" with "unit" e.g. "$ per ton".
- When no units are given but the text says how much volume or price changed sales, give kind "change", with the item
  named exactly "Volume" or "Price", unit "%", e.g. {"2026": 6.2}; a decrease is negative: -0.9.
- When a business was bought during the year: its revenue as "acquired" (the item is the business's name), and in "of" write
  "without <its name>" for a volume or change that leaves it out.
- Growth without acquisitions: for every segment (and "Total" for the company), look in the text and tables for how much of
  each year's sales growth came from businesses bought or sold, and for organic growth (growth without them). Give each as
  kind "change", unit "%", with the item named exactly "Acquisitions", "Organic growth" or "Currency", one value for each year
  given: "sales rose 5.6%: acquisitions added 6% and organic sales fell 1%" gives "Acquisitions" 6 and "Organic growth" -1.
  Businesses sold count as negative acquisitions. Only sales or revenue, not profit or orders.
- price_series: pick one for every segment and every revenue_part by product, from this list:
  PRICE_MENU

Roles (income statement and balance sheet lines): revenue, operating_cost, d_and_a, one_off (restructuring,
transaction costs, impairments, legal matters, debt extinguishment), interest, other_income, tax, discontinued,
subtotal (any total or subtotal), cash, receivables, inventory, other_current_asset, ppe, lease_asset, goodwill,
intangibles, other_asset, payables, accrued, debt, lease_liability, deferred_tax, pension, other_liability, equity,
retained_earnings.

Rules:
- Copy every number exactly as printed, in the document's units. Negative numbers and numbers in brackets, e.g.
  (16), are negative: -16. A dash (—) means zero: 0.
- Each quote must be copied word for word from the page it cites, and must contain the numbers it supports. A
  table row is a good quote: "Revenue $ 4,832 $ 3,324 $ — $ 8,157".
- Give one item per segment and line. If a table shows several years in separate blocks, put all the years in
  the same item, with a source for each block.
- Do not work anything out yourself (no sums, no percentages): only numbers printed in the pages.
- Do not use numbers from pages that are not in this file.
- segment_descriptions: one for each segment and for Corporate, from the segment note, which usually says what each
  segment does. Write the description for a student new to the company; the quote is the company's own sentence.
  Leave the list empty if these pages do not describe the segments.
"""

PASTE_MESSAGE = ("I have attached one or more files. Each file starts with instructions for you. Answer the files one "
                 "at a time: now, follow the instructions in the first file and reply with its JSON object only, in "
                 "one ```json code block. When I write \"next\", do the same for the next file. No other text.")
NEXT_MESSAGE = "next"
RETRY_MESSAGE = ("Please send your answer for that file again: its JSON object only, in one ```json code block, "
                 "with no other text.")


class ReplyError(Exception):
    """The pasted reply could not be used. .problems: what is wrong; .message: what to paste back to the AI."""
    def __init__(self, problems: list, message: str = RETRY_MESSAGE):
        super().__init__("; ".join(problems))
        self.problems, self.message = problems, message


# ------------------------------------------------------------------------------------------------ the file

def _splits_sales(p) -> bool:
    """A page with a table of sales by product, market or country (not one that only mentions it)."""
    return bool(SALES_SPLIT.search(p.text)) and len(TABLE_ROW.findall(p.text)) >= 4


def thin(saved: dict, doc) -> bool:
    """A reading made before the app gave the AI the pages with sales by product, for a 10-K that has them: worth reading
    again, and used until then."""
    if (saved or {}).get("rules", 1) >= RULES:
        return False
    if _deals_not_read(saved, doc):
        return True
    if saved.get("rules", 1) >= 3:
        return False
    parts = any(isinstance(i, dict) and i.get("kind") == "revenue_part" for i in saved["answer"].get("items") or [])
    if saved.get("rules", 1) < 2 and not parts and any(_splits_sales(p) and not DISAGG.search(p.text) for p in doc.pages):
        return True
    items = [i for i in saved["answer"].get("items") or [] if isinstance(i, dict)]
    return not any(i.get("kind") in ("measure", "change") for i in items) and any(DRIVER_TEXT.search(p.text) for p in doc.pages)


def _deal_hits(p) -> int:
    """Sentences on the page that say how much of the growth in sales came from acquisitions."""
    return sum(bool(SALES_TEXT.search(x)) and bool(DEAL_TEXT.search(x)) for x in re.split(r"(?<=[.;])\s+(?=[A-Z])", re.sub(r"\s+", " ", p.text)))


def _deals_not_read(saved: dict, doc) -> bool:
    """The 10-K says how much of its growth came from acquisitions, and the reading was made before the app asked."""
    items = [i for i in saved["answer"].get("items") or [] if isinstance(i, dict)]
    return not any(i.get("kind") == "acquired" or i.get("kind") == "change" and DEAL_ITEM.match(str(i.get("item") or "")) for i in items) \
        and any(_deal_hits(p) for p in doc.pages)


INCOME_TITLE = re.compile(rf"statements? of (?:{_HOW})*(?:results of )?(?:operations|income|earnings|loss)|income statements?", re.I)
BALANCE_TITLE = re.compile(rf"balance sheets?|statements? of (?:{_HOW})*financial (?:position|condition)", re.I)
ONE_STATEMENT = re.compile(r"^(?:condensed )?(?:consolidated )?(?:condensed )?statements? of (?:consolidated )?(?:(?:operations|income|earnings|\(?loss\)?)[ ,and()a-z]*)?"
                           r"comprehensive (?:income|loss|\(loss\)|earnings)", re.I)


def _one_statement(doc) -> Optional[int]:
    """The page of an income statement that goes on to comprehensive income in one table (SS&C), or None."""
    for p in doc.pages:
        lines = [x.strip() for x in p.text.splitlines()[:6]]
        if (any(ONE_STATEMENT.match(x) for x in lines) and len(re.findall(r"\d", p.text)) >= 60
                and re.search(r"^(?:total |net )?(?:revenues?|sales|net sales)\b", p.text, re.I | re.M)
                and re.search(r"income tax", p.text, re.I)):
            return p.number
    return None


def _statement_like(doc, income: bool) -> Optional[int]:
    """The page that holds the income statement (or the balance sheet) by its own lines, for a title written another way."""
    best = None
    for p in doc.pages:
        head = "\n".join(p.text.splitlines()[:9])
        if len(re.findall(r"\d", p.text)) < 100 or re.search(r"cash flows|parent company|table of contents\s*$", head, re.I):
            continue
        if income:
            must = (r"^.{0,40}\b(?:revenues?|sales)\b.*\d", r"^.{0,60}income tax.*\d", r"^.{0,40}\bnet (?:\(?(?:income|loss|earnings)).*\d", r"\bper (?:common )?(?:share|unit)\b|diluted")
        else:
            must = (r"^\W*total assets\b.*\d", r"^\W*total (?:current )?liabilities\b.*\d|total liabilities and")
        if not all(re.search(m, p.text, re.I | re.M) for m in must):
            continue
        title = bool((INCOME_TITLE if income else BALANCE_TITLE).search(head)) + bool(re.search(r"^\W*(?:un-?audited |condensed |consolidated )*(?:statement|balance|income)", head, re.I | re.M))
        if title and (best is None or title > best[0]):
            best = (title, p.number)
    return best[1] if best else None


def relevant_pages(doc) -> dict:
    """{page number: why}: the segment note and the pages after it, revenue by geography or product, and the
    MD&A pages that discuss the segments' numbers."""
    keep = {}

    def add(n: int, why: str) -> None:
        if doc.page(n) is not None and not doc.page(n).empty and n not in keep:
            keep[n] = why

    for p in doc.pages:                     # the income statement and balance sheet (not the index that names them)
        head = "\n".join(p.text.splitlines()[:6])
        title = any((m := STATEMENT_TITLE.match(x.strip())) and _TITLE_REST.fullmatch(x.strip()[m.end():])
                    for x in p.text.splitlines()[:6])
        if title and len(re.findall(r"\d", p.text)) >= 60 and not re.search(r"comprehensive income", head, re.I):
            add(p.number, "income statement or balance sheet")
    if not any(INCOME_TITLE.search("\n".join(doc.page(n).text.splitlines()[:6])) for n in keep):
        n = _one_statement(doc) or _statement_like(doc, True)
        if n:
            add(n, "income statement or balance sheet")
    if not any(re.search(r"^\W*total assets\b", doc.page(n).text, re.I | re.M) for n in keep):
        n = _statement_like(doc, False)
        if n:
            add(n, "income statement or balance sheet")
    for n in [n for n in keep if re.search(r"^\W*total assets\b", doc.page(n).text, re.I | re.M)]:      # its other half, on the next page
        after = doc.page(n + 1)
        if not re.search(r"total liabilities|total current liabilities", doc.page(n).text, re.I) and after is not None \
                and re.search(r"total liabilities|total current liabilities", after.text, re.I):
            add(n + 1, "income statement or balance sheet")
    for p in doc.pages:
        if NOTE_HEADING.search(p.text):
            for n in range(p.number, p.number + 4):
                add(n, "segment note")
        if DISAGG.search(p.text):
            add(p.number, "revenue by geography or product")
            add(p.number + 1, "revenue by geography or product")
        elif _splits_sales(p):
            add(p.number, "sales by geography or product")
            add(p.number + 1, "sales by geography or product")
    scored = []
    for p in doc.pages:
        digits = len(re.findall(r"\d", p.text))
        segs = len(MDNA.findall(p.text))
        if segs and digits >= 120 and re.search(r"\b(?:revenue|net sales)", p.text, re.I):
            scored.append((segs + (3 if MEASURES.search(p.text) else 0), p.number))
    for _, n in sorted(scored, reverse=True):
        if len(keep) >= MAX_PAGES:
            break
        add(n, "segment results (MD&A)")
        if MEASURES.search(doc.page(n + 1).text if doc.page(n + 1) else ""):
            add(n + 1, "segment results (MD&A)")
    keep = dict(sorted(keep.items())[:MAX_PAGES])
    found = sorted(((len(DRIVER_TEXT.findall(re.sub(r"\s+", " ", p.text))) + _deal_hits(p), -p.number) for p in doc.pages if p.number not in keep), reverse=True)
    for hits, n in found[:MAX_DRIVER_PAGES]:
        if hits:
            add(-n, "volumes, prices and acquisitions")
    return dict(sorted(keep.items()))


def reading_file(doc) -> str:
    pages = relevant_pages(doc)
    body = "".join(f'<page number="{n}">\n{doc.page(n).text.strip()}\n</page>\n' for n in pages)
    from . import price_index
    told = INSTRUCTIONS.replace("PRICE_MENU", price_index.menu())
    if doc.doc_type == "10k" and doc.date and not doc.date_guessed:
        y = int(fiscal_end(doc.date)[:4])
        told += (f"\nYears: this 10-K's latest year (it ended {doc.date}) is {y}. Call its years {y}, {y - 1} and {y - 2}, whatever the "
                 "company calls them.\n")
    return (f"{told}\nDOCUMENT: {doc.name} ({D.TYPE_LABELS.get(doc.doc_type, doc.doc_type)}, "
            f"{doc.page_count} pages; {len(pages)} pages included)\n\n{body}")


# ------------------------------------------------------------------------------------------------ the reply

def _json_text(text: str) -> str:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    return t[a:b + 1] if a >= 0 and b > a else t


def json_objects(text: str) -> list:
    """Every complete JSON object in the text, in order (an AI reply can hold several answers, each in its own
    code block, with words between them)."""
    dec, out, i = json.JSONDecoder(), [], 0
    while True:
        i = text.find("{", i)
        if i < 0:
            return out
        try:
            obj, end = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            i += 1
            continue
        if isinstance(obj, dict):
            out.append(obj)
        i = end


def _years_in(s: str) -> set:
    return set(re.findall(r"\b(?:19|20)\d\d\b", s or ""))


def _for_document(answers: list, name: str) -> list:
    """The answers that belong to this document: the same file name, else the same year in the file name and
    in the answer's "document" line."""
    def norm(x):
        return re.sub(r"[^a-z0-9]", "", (x or "").lower())
    by_file = [a for a in answers if a.get("file") and norm(a["file"]) == norm(name)]
    if by_file:
        return by_file
    years = _years_in(name)
    return [a for a in answers if years and _years_in(str(a.get("document", ""))) & years] if years else []


def parse_reply(text: str, document: str = "") -> dict:
    """The AI's answer for one document. document: that document's file name, to pick its answer when the
    pasted text holds the answers for several documents."""
    if not (text or "").strip():
        raise ReplyError(["The reply box is empty."])
    if "INSTRUCTIONS FOR THE AI" in text or '<page number="' in text:
        raise ReplyError(["This is the file the app made for the AI, not the AI's reply. Attach the file in your "
                          "AI chat, send the message, and paste back what the AI writes (it starts with {)."])
    if "{" not in text:
        raise ReplyError(["The pasted text has no JSON in it."])
    answers, seen = [], set()
    for o in json_objects(text):
        key = json.dumps(o, sort_keys=True)
        if isinstance(o.get("items"), list) and o["items"] and key not in seen:     # the same answer twice: once
            seen.add(key)
            answers.append(o)
    if len(answers) == 1:
        return answers[0]
    if len(answers) > 1:
        mine = _for_document(answers, document)
        if len(mine) == 1:
            return mine[0]
        names = ", ".join(str(a.get("file") or a.get("document") or "?") for a in answers)
        raise ReplyError([f"The pasted text holds {len(answers)} answers ({names}), and the app cannot tell which "
                          "one is for this document. Paste only this document's answer: in the AI's reply each "
                          "answer has its own copy button."])
    try:
        data = json.loads(_json_text(text))
    except json.JSONDecodeError as e:
        if text.count("{") > text.count("}"):
            raise ReplyError(["The reply stops partway through (the AI probably ran out of room)."],
                             "Please continue the JSON exactly where you stopped, with no other text.")
        raise ReplyError([f"The reply is not valid JSON ({e.msg} near character {e.pos})."],
                         "Your answer for that file was not valid JSON. Please send it again: its JSON object "
                         "only, in one ```json code block, with no other text.")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list) or not data["items"]:
        raise ReplyError(["The reply has no \"items\" list: it does not look like an answer to these "
                          "instructions."])
    return data


# ------------------------------------------------------------------------------------------------ checks

@dataclass
class Item:
    segment: str
    item: str
    kind: str
    unit: str
    values: dict                 # {year (int): value (float)}
    sources: list                # [{"page": n, "quote": ..., "check": FOUND/...}]
    checked: bool                # every quote found and every number in a quote
    problem: str = ""            # why not, in plain English
    document: str = ""           # file name
    role: str = ""               # income statement / balance sheet lines: revenue, debt, one_off, ...
    dropped: list = field(default_factory=list)      # years left out: their number was not found
    of: str = ""                 # a measure's revenue line (a piece's name; "without X": it leaves the bought business X out)
    months: float = 0            # a bought business: the months of the year it was owned


@dataclass
class Reading:
    document: str
    company: str
    units: str
    years: list
    segments: list
    items: list
    not_found: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    descriptions: dict = field(default_factory=dict)    # {segment: one sentence on what it does}, quotes checked
    price_series: dict = field(default_factory=dict)    # {(segment, piece): FRED series the AI picked for its price}

    @property
    def unverified(self) -> list:
        return [i for i in self.items if not i.checked]


def _numbers(text: str) -> set:
    """Every number in a quote, as printed (commas taken out, brackets = negative, a dash = 0)."""
    out = {0.0} if re.search(r"(?:^|\s)[—–-](?:\s|$)", text) else set()
    for m in NUMBER.finditer(text):
        s = m.group(0)
        neg = s.startswith("(") and s.endswith(")") or "-" in s
        v = float(re.sub(r"[^\d.]", "", s) or "nan")
        out.add(-v if neg else v)
        out.add(v)
    return out


def _value(v) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip().replace(",", "").replace("$", "")
        neg = s.startswith("(") and s.endswith(")")
        s = s.strip("()")
        if s in ("—", "–", "-"):
            return 0.0
        try:
            return -float(s) if neg else float(s)
        except ValueError:
            return None
    return None


def _printed_line(value: float, page: Optional[int], names: list, doc) -> Optional[tuple]:
    """(page, line) of the 10-K line that prints this number under this item's own name, for a quote that isn't word
    for word (an AI often adds the table's heading or drops a column): the filing's line is used in its place."""
    if not value or doc is None:
        return None
    allowed = {w for n in names for w in re.findall(r"[a-z]+", n.lower())} | {"total"}
    pages = [p for p in doc.pages if page is not None and abs(p.number - page) <= 1]
    for p in sorted(pages, key=lambda p: abs(p.number - page)):
        lines = p.text.split("\n")
        for n, line in enumerate(lines):
            got = _numbers(line)
            if value not in got and abs(value) not in got:
                continue
            words = re.findall(r"[a-z]{2,}", line.lower())
            if not words and n:                              # the label is printed on the line above its numbers
                line = lines[n - 1] + " " + line
                words = re.findall(r"[a-z]{2,}", line.lower())
            if words and sum(w in allowed for w in words) >= 0.7 * len(words) and len(line) < 300:
                return p.number, re.sub(r"\s+", " ", line).strip()
    return None


def _own_years(answer: dict, doc) -> dict:
    """The reply with its years named as the app names them, by the year they end in (January's first days count as the year
    before): a retailer calls its year to January 2026 "fiscal 2025", and an AI may call one that ended on January 3, 2026 "2026"."""
    if getattr(doc, "doc_type", "") != "10k" or not re.match(r"\d{4}-0[12]-", doc.date or ""):
        return answer
    mine = int(fiscal_end(doc.date)[:4])
    said = {int(y) for i in answer.get("items") or [] if isinstance(i, dict) for y in (i.get("values") or {}) if re.fullmatch(r"\d{4}", str(y))}
    if not said or abs(max(said) - mine) != 1:
        return answer
    by, only_last = mine - max(said), mine not in said and max(said) > mine

    def name(y):
        s = str(y)
        return int(s) + by if re.fullmatch(r"\d{4}", s) and (not only_last or int(s) == max(said)) else y
    items = [{**i, "values": {str(name(y)): v for y, v in i["values"].items()}} if isinstance(i, dict) and isinstance(i.get("values"), dict) else i
             for i in answer.get("items") or []]
    return {**answer, "items": items, "years": [name(y) for y in answer.get("years") or []]}


def check_reading(answer: dict, doc) -> Reading:
    """Look every quote up on its page and every number up in its quotes. A year's number passes only if both hold;
    the years that don't are left out."""
    items, answer = [], _own_years(answer, doc)
    for raw in answer.get("items") or []:
        if not isinstance(raw, dict):
            continue
        vals = {}
        for y, v in (raw.get("values") or {}).items():
            yv, x = re.sub(r"\D", "", str(y))[:4], _value(v)
            if len(yv) == 4 and x is not None:
                vals[int(yv)] = x
        sources, nums, problem = [], set(), ""
        for s in raw.get("sources") or []:
            if not isinstance(s, dict):
                continue
            q, page = str(s.get("quote") or ""), s.get("page")
            try:
                page = int(page)
            except (TypeError, ValueError):
                page = None
            result, found_on = D.check_citation(q, page, doc)
            if result == D.OTHER_PAGE and found_on:
                page = found_on[0]
            sources.append({"page": page, "quote": q, "check": result})
            if result in (D.FOUND, D.OTHER_PAGE):
                nums |= _numbers(q)
        failed = [s for s in sources if s["check"] not in (D.FOUND, D.OTHER_PAGE)]
        missing = [y for y, v in vals.items() if v not in nums and abs(v) not in nums]
        for y in list(missing) if failed else []:
            names = [str(raw.get("item") or ""), str(raw.get("segment") or "")] + [s["quote"] for s in failed]
            cited = [s for s in failed if {vals[y], abs(vals[y])} & _numbers(s["quote"])]     # it did quote this number
            for pg in dict.fromkeys(s["page"] for s in cited):
                line = _printed_line(vals[y], pg, names, doc)
                if line:
                    sources.append({"page": line[0], "quote": line[1], "check": D.FOUND})
                    nums |= _numbers(line[1])
                    missing.remove(y)
                    break
        dropped = []
        if not sources:
            problem = "no page and quote given"
        elif missing and len(missing) == len(vals):
            problem = ("a quote is not on its page" if failed else
                       "the number for " + ", ".join(map(str, sorted(missing))) + " is not in the quotes")
        elif vals:
            dropped = sorted(missing)
            vals = {y: v for y, v in vals.items() if y not in missing}
            sources = [s for s in sources if s["check"] in (D.FOUND, D.OTHER_PAGE)]
        kind = str(raw.get("kind") or "other").strip().lower()
        items.append(Item(str(raw.get("segment") or "").strip() or TOTAL, str(raw.get("item") or "").strip(),
                          kind if kind in KINDS else "other", str(raw.get("unit") or "").strip(), vals, sources,
                          not problem and bool(vals), problem or ("" if vals else "no numbers given"), doc.name,
                          str(raw.get("role") or "").strip().lower(), dropped, str(raw.get("of") or "").strip(),
                          min(12.0, max(0.0, _value(raw.get("months")) or 0.0))))
    years = sorted({int(re.sub(r"\D", "", str(y))[:4]) for y in answer.get("years") or []
                    if len(re.sub(r"\D", "", str(y))) >= 4}, reverse=True)
    if not years:
        years = sorted({y for i in items for y in i.values}, reverse=True)
    return Reading(doc.name, str(answer.get("company") or ""), plain_units(str(answer.get("units") or "")), years,
                   [str(s) for s in answer.get("segments") or []], items,
                   [str(x) for x in answer.get("not_found") or []], descriptions=_descriptions(answer, doc),
                   price_series=_price_series(answer))


def _price_series(answer: dict) -> dict:
    out = {}
    for raw in answer.get("price_series") or []:
        if isinstance(raw, dict) and raw.get("segment") and raw.get("series"):
            out[(_key(str(raw["segment"])), _key(str(raw.get("of") or "")))] = str(raw["series"]).strip().upper()
    return out


def _descriptions(answer: dict, doc) -> dict:
    """{segment: sentence}: only those whose quote is found in the 10-K (the sentence itself is the AI's words)."""
    out = {}
    for raw in answer.get("segment_descriptions") or []:
        if not isinstance(raw, dict):
            continue
        seg, text, quote = (str(raw.get(k) or "").strip() for k in ("segment", "description", "quote"))
        try:
            page = int(raw.get("page"))
        except (TypeError, ValueError):
            page = None
        if seg and text and quote and D.check_citation(quote, page, doc)[0] in (D.FOUND, D.OTHER_PAGE):
            out.setdefault(seg, text)
    return out


# ------------------------------------------------------------------------------------------------ combining

def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower().replace("&", "and")).strip()


@dataclass
class Line:
    segment: str
    item: str
    kind: str
    unit: str
    values: dict = field(default_factory=dict)       # {year: value}
    sources: dict = field(default_factory=dict)      # {year: (document, page, quote)}; from the web: (title, address, quote)
    of: str = ""
    months: float = 0
    basis: str = ""                                  # "" = the 10-K; "web" (engine/web_drivers.py)


@dataclass
class History:
    company: str
    units: str
    years: list                      # oldest first
    segments: list
    lines: list
    problems: list = field(default_factory=list)     # add-up and shared-year checks, in plain English
    checks: list = field(default_factory=list)       # the checks that passed, for the note under the table
    unverified: list = field(default_factory=list)   # items left out because their quote or number failed
    descriptions: dict = field(default_factory=dict) # {segment: what it does}, newest 10-K first
    price_series: dict = field(default_factory=dict) # {(segment, piece): FRED series}, newest 10-K first
    price_index: dict = field(default_factory=dict)  # {(segment, piece): price_index.Index} (engine/price_index.attach)
    whole: bool = False              # the company as one segment (engine/whole_company.py), not its reported segments

    def line(self, segment: str, item: str) -> Optional[Line]:
        return next((x for x in self.lines if _key(x.segment) == _key(segment) and _key(x.item) == _key(item)),
                    None)


def no_segment_revenue(rd) -> list:
    """The segments a reading names when it gives no usable revenue for any of them, so nothing can be built from it. A company
    with one segment is built from its income statement instead."""
    names = [s for s in rd.segments if _key(s) not in (_key(TOTAL), _key(CORPORATE))]
    keys = {_key(s) for s in names}
    if len(keys) < 2 or any(it.kind == "revenue" and it.checked and it.values and _key(it.segment) in keys for it in rd.items):
        return []
    return names


_SCALE_WORD = re.compile(r"\b(thousand|million|billion)s?\b|\b000s?\b", re.I)


def plain_units(text: str) -> str:
    """The units without the AI's remarks: "thousands of US dollars (figures in the text are in millions where the unit says so)" is
    "thousands of US dollars". The first scale named is the statements' own; a second one is about something else."""
    text = " ".join((text or "").split())
    found = _SCALE_WORD.findall(text)
    if len(text) <= 40 and len({w.lower() for w in found}) < 2:
        return text
    if not found:
        return re.split(r"[(;,]", text)[0].strip()[:40]
    first = next(p for p in re.split(r"[();,]|\b(?:except|unless|but|while|and)\b", text) if _SCALE_WORD.search(p)).strip()
    if len(first) <= 40 and len({w.lower() for w in _SCALE_WORD.findall(first)}) == 1:
        return first
    return f"{(found[0] or 'thousand').lower()}s of US dollars"


def dollars(units: str) -> float:
    """How many dollars one unit is: "$ in millions" 1,000,000."""
    u = (units or "").lower()
    return 1e9 if "billion" in u else 1e6 if "million" in u else 1e3 if "thousand" in u or "000" in u else 1.0


_SCALE = re.compile(r"\b(in|of|us|u\.s\.|dollars?|billions?|millions?|thousands?|000s?)\b|[$(),.']", re.I)


def to_units(kind: str, unit: str, units: str, line_unit: str, newest: str) -> float:
    """What a number of an older filing is multiplied by, so it is in the newest one's units (Advance Auto went from thousands to
    millions). 1 for prices, shares and anything whose units aren't said."""
    if kind == "measure":
        if re.search(r"\bper\b|/|%", f"{unit} {line_unit}") or " ".join(_SCALE.sub(" ", unit).split()).lower() != \
                " ".join(_SCALE.sub(" ", line_unit).split()).lower():
            return 1.0
        return dollars(unit) / dollars(line_unit)
    return dollars(units) / dollars(newest) if units and newest else 1.0


def _same_names(readings: list) -> list:
    """The readings, newest first, with an older 10-K's name for a segment changed to the newest one's. A company with one segment has no
    name for it, so each reading makes one up (Open Text: "Single industry segment", then "Data management software and solutions"); a
    renamed segment has the same revenue, in every year both 10-Ks give, as one the older 10-K doesn't name."""
    apart = (_key(TOTAL), _key(CORPORATE))

    def names(rd):
        return {_key(s): s for s in rd.segments if _key(s) not in apart}

    def sales(rd, key):
        return next((it.values for it in rd.items if it.kind == "revenue" and it.checked and _key(it.segment) == key and it.values), {})
    out = readings[:1]
    for rd in readings[1:]:
        now, was, new = names(out[0]), names(rd), {}
        for k in was:
            if k in now:
                continue
            if len(was) == len(now) == 1:
                new[k] = next(iter(now.values()))
                continue
            old = sales(rd, k)
            same = []
            for n, name in now.items():
                both = [y for y in sales(out[0], n) if y in old] if n not in was else []
                if both and all(old[y] and abs(sales(out[0], n)[y] * dollars(out[0].units) / dollars(rd.units) / old[y] - 1) < 0.0005 for y in both):
                    same.append(name)
            if len(same) == 1:
                new[k] = same[0]
        if new:
            to = lambda s: new.get(_key(s), s)                       # noqa: E731
            rd = copy.copy(rd)
            rd.items = [copy.copy(it) for it in rd.items]
            for it in rd.items:
                it.segment = to(it.segment)
            rd.segments = [to(s) for s in rd.segments]
            rd.descriptions = {to(s): t for s, t in rd.descriptions.items()}
            rd.price_series = {(_key(to(k[0])), *k[1:]): v for k, v in rd.price_series.items()}
        out.append(rd)
    return out


def _tail(item: str) -> str:
    """A piece of revenue without the name of its split: "Revenue by type: License" is "license"."""
    return _key(item.split(":")[-1])


def combine(readings: list) -> History:
    """Every checked item from every 10-K, newest filing first: the newer number is kept for a year both give,
    and a difference between the two is listed (companies restate old years when segments change)."""
    readings = _same_names(sorted(readings, key=lambda r: max(r.years or [0]), reverse=True))
    lines, problems, checks, unverified = [], [], [], []
    newest = next((r.units for r in readings if r.units), "")
    for rd in readings:
        for it in rd.items:
            if it.kind in STATEMENT_KINDS:            # the statements: engine/statements.py
                continue
            if not it.checked:
                unverified.append(f"{it.segment}: {it.item} ({rd.document}): {it.problem}")
                continue
            if it.dropped:
                unverified.append(f"{it.segment}: {it.item} ({rd.document}): only {', '.join(map(str, it.dropped))} "
                                  "left out, because that number was not found")
            ln = next((x for x in lines if _key(x.segment) == _key(it.segment) and _key(x.item) == _key(it.item)
                       and _key(x.of) == _key(it.of)), None)
            if ln is None and it.kind == "revenue_part":      # the same piece, its split named another way in an older 10-K
                ln = next((x for x in lines if x.kind == it.kind and _key(x.segment) == _key(it.segment) and _tail(x.item) == _tail(it.item)
                           and next(iter(x.sources.values()))[0] != rd.document and any(y in it.values for y in x.values)
                           and all(abs(x.values[y] - it.values[y] * to_units(it.kind, it.unit, rd.units, x.unit, newest)) <= 0.51
                                   for y in x.values if y in it.values)), None)
            if ln is None:
                ln = Line(it.segment, it.item, it.kind, it.unit, of=it.of, months=it.months)
                lines.append(ln)
            src = next((s for s in it.sources if s["check"] in (D.FOUND, D.OTHER_PAGE)), it.sources[0])
            times = to_units(it.kind, it.unit, rd.units, ln.unit, newest)
            for y, v in it.values.items():
                quote = next((s for s in it.sources if s["check"] in (D.FOUND, D.OTHER_PAGE)
                              and (v in _numbers(s["quote"]) or abs(v) in _numbers(s["quote"]))), src)
                v *= times
                if y in ln.values:
                    if abs(ln.values[y] - v) > (0.51 if times != 1 else 1e-6):
                        problems.append(f"{it.segment}: {it.item} for {y} is {_fmt(ln.values[y])} in "
                                        f"{ln.sources[y][0]} but {_fmt(v)} in {rd.document}. The newer filing is "
                                        "used (companies restate old years, e.g. when costs are moved between "
                                        "segments).")
                    continue
                ln.values[y] = v
                ln.sources[y] = (rd.document, quote["page"], quote["quote"])
    years = sorted({y for ln in lines for y in ln.values})
    segs = []
    for rd in readings:
        for s in rd.segments:
            if _key(s) not in {_key(x) for x in segs}:
                segs.append(s)
    hist = History(next((r.company for r in readings if r.company), ""), next((r.units for r in readings
                                                                               if r.units), ""),
                   years, segs, lines, problems, checks, unverified)
    for rd in readings:                               # newest first
        for seg, text in rd.descriptions.items():
            if _key(seg) not in {_key(k) for k in hist.descriptions}:
                hist.descriptions[seg] = text
        for k, sid in rd.price_series.items():
            hist.price_series.setdefault(k, sid)
    _add_up(hist)
    shared = sorted(set.intersection(*[set(r.years) for r in readings])) if len(readings) > 1 else []
    if shared and not problems:
        checks.append(f"The year both 10-Ks give ({', '.join(map(str, shared))}) matches in both.")
    return hist


def _fmt(v: float) -> str:
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def _add_up(h: History) -> None:
    """Segment revenues (plus Corporate) should add up to the total, and each segment's revenue parts to that
    segment's revenue, every year."""
    total = next((x for x in h.lines if x.kind == "revenue" and _key(x.segment) == _key(TOTAL)), None)
    segs = [x for x in h.lines if x.kind == "revenue" and _key(x.segment) != _key(TOTAL)]
    if total and segs:
        bad = []
        for y, t in total.values.items():
            parts = [x.values[y] for x in segs if y in x.values]
            if len(parts) == len([x for x in segs if x.values]) and abs(sum(parts) - t) > 1.0 + 1e-9:
                bad.append(f"{y}: segments {_fmt(sum(parts))} vs total {_fmt(t)}")
        if bad:
            h.problems.append("The segments do not add up to total revenue (" + "; ".join(bad) + "). Check for "
                              "eliminations between segments or a segment that was not read.")
        else:
            h.checks.append("The segments add up to total revenue in every year.")
    for seg in segs:
        split = {}
        for x in h.lines:
            if x.kind == "revenue_part" and _key(x.segment) == _key(seg.segment) and ":" in x.item:
                split.setdefault(_key(x.item.split(":")[0]), []).append(x)
        parts = max(split.values(), key=len, default=[])        # one split (e.g. by country) at a time
        if len(parts) < 2:
            continue
        bad = []
        for y, t in seg.values.items():
            got = [x.values[y] for x in parts if y in x.values]
            if len(got) == len(parts) and abs(sum(got) - t) > 1.0 + 1e-9 and abs(sum(got) - t) < abs(t):
                bad.append(f"{y}: {_fmt(sum(got))} vs {_fmt(t)}")
        if bad:
            h.problems.append(f"{seg.segment}: its revenue parts do not add up to its revenue (" + "; ".join(bad)
                              + "). A part may be missing or counted twice.")
        else:
            h.checks.append(f"{seg.segment}: its revenue split adds up to its revenue in every year.")


# ------------------------------------------------------------------------------------------------ saving

def save_reading(folder: Path, fingerprint: str, answer: dict, reader: str = "", checked: list = None, first: dict = None,
                 seconds: list = None) -> None:
    """checked: the builds ("revenue", "cost") this reading was checked a second time for (engine/build_check.py). first and
    seconds: the reading before those checks, and what each check replied, so a check can be undone."""
    undo = {"first": first, "seconds": seconds} if seconds else {}
    cache_files.write(Path(folder) / f"{fingerprint}.json", json.dumps(
        {"prompt_version": PROMPT_VERSION, "rules": RULES, "reader": reader, "checked": checked or [], "answer": answer, **undo}, indent=1))


def load_reading(folder: Path, fingerprint: str) -> Optional[dict]:
    p = Path(folder) / f"{fingerprint}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
