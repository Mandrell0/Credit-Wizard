"""Milestone 9 step d: management's guidance from the earnings call, investor presentation and 10-Q, read
through the user's own AI chat (free), each item with its page and an exact quote.

    relevant_pages(doc)          -> {page: why}       pages where management talks about the future
    reading_file(doc)            -> str               the file to attach in the AI chat (instructions + pages)
    parse_reply(text)            -> dict              the AI's JSON reply (raises segments.ReplyError)
    check_reading(answer, doc)   -> list[Guide]       every quote looked up on its page, every number in its quote
    combine(lists)               -> list[Guide]       the same guidance in two documents becomes one item
    save_reading / load_reading                       one saved reading per document (by its fingerprint)

engine/assumptions.py compares the team's model with these items. Nothing here reads or changes the model.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import cache_files
from . import documents as D
from . import segments as S

PROMPT_VERSION = 1
MAX_PAGES = 14

# metric: (what it is called in the app, unit kind, which way is better for the company)
METRICS = {
    "revenue_growth": ("Revenue growth", "%", 1),
    "revenue": ("Revenue", "$", 1),
    "ebitda_growth": ("Adjusted EBITDA growth", "%", 1),
    "ebitda": ("Adjusted EBITDA", "$", 1),
    "ebitda_margin": ("Adjusted EBITDA margin", "%", 1),
    "operating_ratio": ("Operating ratio", "%", -1),
    "operating_ratio_change": ("Operating ratio improvement", "bps", 1),
    "operating_income": ("Operating income", "$", 1),
    "capex": ("Capital expenditures", "$", 0),
    "capex_pct_revenue": ("Capex as a % of revenue", "%", 0),
    "free_cash_flow": ("Free cash flow", "$", 1),
    "interest_expense": ("Interest expense", "$", -1),
    "tax_rate": ("Tax rate", "%", -1),
    "other": ("Other", "", 0),
}
BASES = ("CAGR", "average", "full year", "change", "long term", "quarter")
BOUNDS = ("range", "at least", "at most", "about")

GUIDE_WORDS = re.compile(r"\b(expect|expects|expected|guidance|guide|outlook|target|targets|targeting|anticipate|"
                         r"anticipates|plan to|planning assumptions|full[- ]year|long[- ]term|CAGR|through 20\d\d|"
                         r"we see|we now|forecast)", re.I)
AMOUNTS = re.compile(r"%|basis points|\bbps\b|\$|million|billion|operating ratio|\bOR\b|margin|capex|"
                     r"capital expenditure|tax rate|interest expense|free cash flow", re.I)

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are reading pages from a company's earnings call transcript, investor presentation or 10-Q for a student
credit fund. Only the pages where management talks about the future are included, each marked <page number="N">.
List EVERY piece of guidance: targets, outlook, planning assumptions and expectations for a full year or longer,
with the page and an exact quote for each.

Reply with ONE JSON object for this file, in its own code block:
{
  "file": "the file name given on the DOCUMENT line at the end of these instructions",
  "company": "the company's name",
  "document": "e.g. Q3 2026 earnings call transcript",
  "units": "the units of dollar amounts in the guidance, e.g. millions of US dollars",
  "items": [
    {"metric": "one of the metrics below",
     "segment": "the business segment it is for, in the company's words, or "Total" for the whole company",
     "about": "a few words naming what it is about, e.g. LTL adjusted operating ratio, gross capex",
     "basis": "CAGR | average | full year | change | long term | quarter",
     "from_year": 2021,
     "to_year": 2027,
     "low": 6, "high": 8,
     "bound": "range | at least | at most | about",
     "unit": "% | bps | $ millions | x | other",
     "approximate": false,
     "direction": "up | down | none",
     "sources": [{"page": 5, "quote": "the sentence or slide text copied exactly, with its numbers"}]}
  ],
  "not_found": ["guidance you expected but these pages do not give, e.g. no revenue guidance"]
}

Metrics: revenue_growth, revenue, ebitda_growth, ebitda, ebitda_margin, operating_ratio,
operating_ratio_change, operating_income, capex, capex_pct_revenue, free_cash_flow, interest_expense, tax_rate,
other (anything else, e.g. share count, pension income, dividends).

How to fill it in:
- low and high: the numbers as printed. Percentages as percent: 6% is 6. "6% to 8%" is low 6, high 8, bound
  "range". "at least 600 bps" is low 600, high null, bound "at least". "below 82%" is low null, high 82, bound
  "at most". "approximately $14 million" or "near $800 million" is low 800, high 800, bound "about".
- When the number comes from words, e.g. "an operating ratio in the low 70s", give your reading (low 70, high 73)
  and set "approximate": true.
- operating_ratio_change: improvement is a POSITIVE number (the operating ratio falls). "OR improvement of 250
  basis points or better" is low 250, bound "at least".
- basis: CAGR (compound growth from from_year to to_year), average (an average over the years up to to_year),
  full year (one year, to_year), change (from from_year to to_year, e.g. this year against last), long term (no
  year given), quarter (one quarter only).
- Years: to_year is the year the guidance is for; from_year is the starting year for a CAGR, average or change
  (null if not stated). "This year" means the year of the document.
- Comments with no number that say which way something will go are useful too (e.g. "insourcing linehaul reduces
  purchased transportation", "margin expansion"): give metric "other" (or the metric they are about), low and high
  null, and "direction": "up" or "down" for the line named in "about".
- Each quote must be copied word for word from the page it cites and must contain the numbers it supports.
- Do not work anything out yourself and do not use numbers from pages that are not in this file.
"""

PASTE_MESSAGE = ("I have attached one or more files. Each file starts with instructions for you. Answer the files one "
                 "at a time: now, follow the instructions in the first file and reply with its JSON object only, in "
                 "one ```json code block. When I write \"next\", do the same for the next file. No other text.")
NEXT_MESSAGE = "next"


# ------------------------------------------------------------------------------------------------ the file

def _sentences(text: str) -> list:
    return re.split(r"(?<=[.!?])\s+|\s*•\s*", re.sub(r"\s+", " ", text))


def relevant_pages(doc) -> dict:
    """{page number: why}: the pages with the most forward-looking sentences that carry an amount (a list of
    amounts under a heading such as "the company expects:" counts too)."""
    scored = []
    mdna = set(D.mdna_pages(doc)) if doc.doc_type == "10k" else None
    for p in doc.pages:
        if p.empty or (mdna is not None and p.number not in mdna):
            continue                              # a 10-K: only its MD&A (the outlook), not the risk factors
        sents = _sentences(p.text)
        amounts = [s for s in sents if AMOUNTS.search(s) and re.search(r"\d", s)]
        n = 2 * sum(1 for s in amounts if GUIDE_WORDS.search(s))
        if GUIDE_WORDS.search(p.text):
            n += min(len(amounts), 5)
        if re.search(r"forward-looking statements", p.text, re.I) and re.search(r"safe harbor|Section 27A",
                                                                                   p.text, re.I):
            n = min(n, 1)                         # the legal disclaimer names everything but says nothing
        if n:
            scored.append((n, p.number))
    keep = sorted(n for _, n in sorted(scored, reverse=True)[:MAX_PAGES])
    why = "the 10-K's MD&A: management's outlook" if mdna is not None else "management talks about the future"
    return {n: why for n in keep}


def reading_file(doc) -> str:
    pages = relevant_pages(doc)
    body = "".join(f'<page number="{n}">\n{doc.page(n).text.strip()}\n</page>\n' for n in pages)
    return (f"{INSTRUCTIONS}\nDOCUMENT: {doc.name} ({D.TYPE_LABELS.get(doc.doc_type, doc.doc_type)}, "
            f"{doc.page_count} pages; {len(pages)} pages included)\n\n{body}")


def parse_reply(text: str, document: str = "") -> dict:
    """The AI's JSON (the same checks as for the 10-K readings; document: the file name, to pick its answer
    when several are pasted)."""
    return S.parse_reply(text, document)


# ------------------------------------------------------------------------------------------------ checks

@dataclass
class Guide:
    metric: str
    segment: str
    about: str
    basis: str
    from_year: Optional[int]
    to_year: Optional[int]
    low: Optional[float]
    high: Optional[float]
    bound: str
    unit: str
    approximate: bool
    direction: str                       # up / down / none (for comments without numbers)
    sources: list                        # [{"document", "page", "quote", "check"}]
    checked: bool
    problem: str = ""

    @property
    def name(self) -> str:
        return METRICS.get(self.metric, METRICS["other"])[0] if self.metric != "other" else (self.about or "Other")

    @property
    def has_numbers(self) -> bool:
        return self.low is not None or self.high is not None

    def range_text(self) -> str:
        u = {"%": "%", "bps": " bps", "x": "x"}.get(self.unit, "")
        money = self.unit.startswith("$")

        def f(v):
            t = f"{v:,.1f}".rstrip("0").rstrip(".") if not float(v).is_integer() else f"{v:,.0f}"
            return f"${t}m" if money else f"{t}{u}"
        lo, hi = self.low, self.high
        if lo is None and hi is None:
            return {"up": "expected to rise", "down": "expected to fall"}.get(self.direction, "a comment, no number")
        if self.bound == "at least" or hi is None:
            core = f"at least {f(lo)}"
        elif self.bound == "at most" or lo is None:
            core = f"at most {f(hi)}"
        elif self.bound == "about" or lo == hi:
            core = f"about {f(lo)}"
        else:
            core = f"{f(lo)} to {f(hi)}"
        return core + (" (read from words)" if self.approximate else "")

    def period_text(self) -> str:
        a, b = self.from_year, self.to_year
        if self.basis == "CAGR" and a and b:
            return f"{a}-{b} CAGR"
        if self.basis == "average":
            return f"average {a}-{b}" if a and b else f"average through {b}" if b else "average"
        if self.basis == "change" and b:
            return f"{b} vs {a or b - 1}"
        if self.basis == "long term":
            return "long term"
        if self.basis == "quarter":
            return "one quarter"
        return str(b) if b else ""


def _year(v) -> Optional[int]:
    t = re.sub(r"\D", "", str(v if v is not None else ""))[:4]
    return int(t) if len(t) == 4 and 1990 <= int(t) <= 2100 else None


def _in(v: float, nums: set) -> bool:
    return any(abs(v - n) < 1e-9 or abs(abs(v) - n) < 1e-9 for n in nums)


def check_reading(answer: dict, doc) -> list:
    """Every quote must be on its page and every number in its quotes (only one of the two for a number read
    from words)."""
    out = []
    for raw in answer.get("items") or []:
        if not isinstance(raw, dict):
            continue
        metric = str(raw.get("metric") or "other").strip().lower()
        metric = metric if metric in METRICS else "other"
        lo, hi = S._value(raw.get("low")), S._value(raw.get("high"))
        sources, nums = [], set()
        for s in raw.get("sources") or []:
            if not isinstance(s, dict):
                continue
            q = str(s.get("quote") or "")
            try:
                page = int(s.get("page"))
            except (TypeError, ValueError):
                page = None
            result, found_on = D.check_citation(q, page, doc)
            if result == D.OTHER_PAGE and found_on:
                page = found_on[0]
            sources.append({"document": doc.name, "page": page, "quote": q, "check": result})
            if result in (D.FOUND, D.OTHER_PAGE):
                nums |= S._numbers(q)
        given = [v for v in (lo, hi) if v is not None]
        approx = bool(raw.get("approximate"))
        if not sources:
            problem = "no page and quote given"
        elif any(s["check"] not in (D.FOUND, D.OTHER_PAGE) for s in sources):
            problem = "a quote is not on its page"
        elif given and approx and not any(_in(v, nums) for v in given):
            problem = "none of its numbers is in the quote"
        elif given and not approx and not all(_in(v, nums) for v in given):
            problem = "a number is not in the quote"
        else:
            problem = ""
        basis = str(raw.get("basis") or "").strip().lower()
        basis = next((b for b in BASES if b.lower() == basis), "full year" if _year(raw.get("to_year")) else
                     "long term")
        bound = str(raw.get("bound") or "range").strip().lower()
        direction = str(raw.get("direction") or "none").strip().lower()
        out.append(Guide(metric, str(raw.get("segment") or "").strip() or S.TOTAL,
                         str(raw.get("about") or "").strip(), basis, _year(raw.get("from_year")),
                         _year(raw.get("to_year")), lo, hi, bound if bound in BOUNDS else "range",
                         str(raw.get("unit") or "").strip(), approx,
                         direction if direction in ("up", "down") else "none", sources, not problem, problem))
    return out


def combine(lists: list) -> list:
    """All checked items from every document; the same guidance given twice keeps both sources."""
    out = []
    for items in lists:
        for g in items:
            same = next((x for x in out if x.checked and g.checked and x.has_numbers and g.has_numbers
                         and (x.metric, S._key(x.segment), x.basis, x.to_year, x.low, x.high)
                         == (g.metric, S._key(g.segment), g.basis, g.to_year, g.low, g.high)), None)
            if same:
                same.sources.extend(g.sources)
            else:
                out.append(g)
    return out


TOPICS = {"revenue_growth": ("Revenue", " growth"), "ebitda_growth": ("Adjusted EBITDA", " growth"),
          "operating_ratio_change": ("Operating ratio", " improvement"),
          "capex_pct_revenue": ("Capital expenditures", " of revenue")}      # a topic said in two ways is one topic


def topic(g: Guide) -> str:
    if g.metric in TOPICS:
        return TOPICS[g.metric][0]
    return g.name[:1].upper() + g.name[1:]


def scope(g: Guide, measure: bool = False) -> str:
    """'North American LTL, 2026'; measure: with what is measured when the topic alone doesn't say it (', growth')."""
    seg = "Whole company" if S._key(g.segment) == S._key(S.TOTAL) else g.segment
    what = TOPICS[g.metric][1].strip().replace("of revenue", "% of revenue") if measure and g.metric in TOPICS else ""
    return ", ".join(x for x in (seg, g.period_text(), what) if x)


def said(g: Guide) -> str:
    return g.range_text() + (TOPICS[g.metric][1] if g.metric in TOPICS and g.has_numbers else "")


def by_topic(guides: list) -> list:
    """[(topic, [(segment and years, [(what management says, its sources)])])]: every topic once, in METRICS' order."""
    order, out = list(METRICS), {}
    for g in sorted(guides, key=lambda g: order.index(g.metric) if g.metric in order else len(order)):
        name, lines = out.setdefault(S._key(topic(g)), (topic(g), {}))
        where, texts = lines.setdefault(S._key(scope(g)), (scope(g), {}))
        texts.setdefault(said(g), []).extend(g.sources)
    return [(name, [(where, list(texts.items())) for where, texts in lines.values()]) for name, lines in out.values()]


# ------------------------------------------------------------------------------------------------ saving

def save_reading(folder: Path, fingerprint: str, answer: dict, reader: str = "") -> None:
    cache_files.write(Path(folder) / f"guidance_{fingerprint}.json", json.dumps(
        {"prompt_version": PROMPT_VERSION, "reader": reader, "answer": answer}, indent=1))


def load_reading(folder: Path, fingerprint: str) -> Optional[dict]:
    try:
        return json.loads((Path(folder) / f"guidance_{fingerprint}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def forget_reading(folder: Path, fingerprint: str) -> None:
    (Path(folder) / f"guidance_{fingerprint}.json").unlink(missing_ok=True)
