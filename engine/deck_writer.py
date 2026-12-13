"""The AI writing for the full presentation (Milestone 11 step 4), by the free copy-and-paste route.

The app makes one file for the user's AI chat: the instructions, the Credit Wizard results, the useful pages of the
company's documents (10-K: Business, Risk Factors, MD&A; 10-Q: MD&A; earnings call and investor presentation in
full) and the list of every box to write, slide by slide, split into parts so each reply fits. The user sends the
file, then pastes the AI's reply to each part back into the app.

Every reply is checked before anything goes on a slide:
- each quote must be on its page (or another page of the same document, which is then used);
- each number written must be in the box's quotes, in the Credit Wizard results or in the bond's terms (rounding
  and millions / billions are allowed: $4,832 million may be written $4.8bn);
- a box with a fact in it (a number, or more than a short label) needs at least one quote that was found.
A box that fails is left empty and goes on the "To verify" list with the AI's words and the reason, so the team can
check it and paste it in themselves. Titles and short labels need no quote.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

from . import deck_catalog as C
from . import documents as D

PROMPT_VERSION = 1
CW_DOC = "Credit Wizard"
PART_UNITS = 70                      # about how much one reply can hold (a box of text ~1, a table cell ~0.35)
SHORT_LABEL_WORDS = 8                # a box or table row this short, with no number, needs no quote
PAGE_CAPS = {"business": 16, "risks": 8, "mdna": 10, "q_mdna": 8, "whole": 30}

ITEM = re.compile(r"^\s*item\s+(\d{1,2}[a-c]?)\s*[.:]", re.I | re.M)
EXEMPT_TOKENS = re.compile(r"\b(?:10-K|10-Q|8-K|S&P 500|Q[1-4]|[1-4]Q|FY|H[12]|1H|2H)\b", re.I)
NUMBER = re.compile(r"(?<![\w.])-?\$?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s?(%|x|bps|mm|bn|million|billion|k|m|b)\b|%)?",
                    re.I)                                  # "1,234" is one number; "2025, ..." is a year and a comma


class ReplyError(Exception):
    """The pasted reply could not be used. .problems: what is wrong; .message: what to send back to the AI."""
    def __init__(self, problems: list, message: str = ""):
        super().__init__("; ".join(problems))
        self.problems = problems
        self.message = message or "Please send your reply to this part again, as one JSON object only."


# ------------------------------------------------------------------------------------------------ the documents

def _item_pages(doc) -> dict:
    """{item number ("1", "1a", "7"...): the page its section starts on}, skipping the table of contents."""
    first = {}
    for p in doc.pages:
        found = [m.group(1).lower() for m in ITEM.finditer(p.text)]
        if len(set(found)) >= 5:                       # the table of contents
            continue
        for it in found:
            first.setdefault(it, p.number)
    return first


def _run(doc, start: Optional[int], stop: Optional[int], cap: int) -> list:
    if not start:
        return []
    end = min(stop - 1 if stop and stop > start else doc.page_count, start + cap - 1)
    return [n for n in range(start, end + 1) if doc.page(n) and not doc.page(n).empty]


def doc_pages(doc) -> dict:
    """{page number: what it is}: the pages of a document worth giving the AI for the slides."""
    out = {}
    if doc.doc_type == "10k":
        it = _item_pages(doc)
        nxt = lambda *keys: min((it[k] for k in keys if k in it), default=None)   # noqa: E731
        for n in _run(doc, it.get("1"), nxt("1a", "1b", "2"), PAGE_CAPS["business"]):
            out[n] = "Business"
        for n in _run(doc, it.get("1a"), nxt("1b", "1c", "2"), PAGE_CAPS["risks"]):
            out[n] = "Risk Factors"
        for n in _run(doc, it.get("7"), nxt("7a", "8"), PAGE_CAPS["mdna"]):
            out[n] = "Management's Discussion and Analysis"
        if not out:                                    # no headings found: the first pages
            out = {n: "" for n in _run(doc, 1, None, PAGE_CAPS["whole"])}
    elif doc.doc_type == "10q":
        it = _item_pages(doc)
        for n in _run(doc, it.get("2"), it.get("3") or it.get("4"), PAGE_CAPS["q_mdna"]):
            out[n] = "Management's Discussion and Analysis"
        if not out:
            out = {n: "" for n in _run(doc, 1, None, PAGE_CAPS["q_mdna"])}
    else:
        out = {n: "" for n in _run(doc, 1, None, PAGE_CAPS["whole"])}
    return dict(sorted(out.items()))


def pick_documents(docs: list) -> list:
    """The documents to give the AI: the newest 10-K (older ones add little but length), and every other one."""
    tenks = [d for d in docs if d.doc_type == "10k"]
    year = lambda d: (d.date or "") + max(re.findall(r"20\d\d", d.name) or [""])     # noqa: E731
    keep = [max(tenks, key=year)] if tenks else []
    return keep + [d for d in docs if d.doc_type != "10k"]


# ------------------------------------------------------------------------------------------------ the slots

def ai_slots(slots: list) -> list:
    """The boxes the AI writes: the AI's slides, without the key terms table (filled from the bond's terms)."""
    terms = {s.id.rsplit(".r", 1)[0] for s in slots if s.kind == "cell" and s.kept
             and re.match(r"issuer\b", s.example.strip(), re.I)}
    return [s for s in slots if s.owner == "ai" and s.id.rsplit(".r", 1)[0] not in terms]


def _units(s) -> float:
    if s.kind == "title":
        return 0.3
    if s.kind == "chart":
        return 3.0
    if s.kind == "cell":
        return 0.1 if s.kept else 0.35
    return 1.0 + len(s.example) / 250


def parts(slots: list) -> list:
    """[[slide keys], ...]: the slides in order, in parts of about PART_UNITS each (a slide is never split)."""
    order, units = [], {}
    for s in ai_slots(slots):
        if s.slide not in units:
            order.append(s.slide)
            units[s.slide] = 0.0
        units[s.slide] += _units(s)
    out, cur, size = [], [], 0.0
    for k in order:
        if cur and size + units[k] > PART_UNITS:
            out.append(cur)
            cur, size = [], 0.0
        cur.append(k)
        size += units[k]
    if cur:
        out.append(cur)
    return out


def _limit(s) -> int:
    n = len(s.example.strip())
    if s.kind == "title":
        return max(30, n + 12)
    if s.kind == "cell":
        return max(14, int(n * 1.3))
    return max(40, int(n * 1.15))


def _table_id(slot_id: str) -> tuple:
    m = re.match(r"(.+)\.r(\d+)c(\d+)$", slot_id)
    return (m.group(1), int(m.group(2)), int(m.group(3))) if m else (None, None, None)


def _slide_listing(fmt: str, key: str, slots: list) -> str:
    spec = next(sp for sp in C.CATALOG[fmt] if sp.key == key)
    lines = [f'SLIDE "{key}": in the example deck "{spec.title}"' + (f". What it is for: {spec.note}" if spec.note
                                                                    else "")]
    tables = {}
    for s in slots:
        if s.kind == "cell":
            t, r, c = _table_id(s.id)
            tables.setdefault(t, {})[(r, c)] = s
            continue
        what = {"title": "title", "text": "text box", "chart": "chart"}[s.kind]
        if s.kind == "chart":
            lines.append(f"  {s.id}  [chart; its series in the example: {s.example or 'none'}]")
        else:
            lines.append(f"  {s.id}  [{what}, up to {_limit(s)} characters]  example: "
                         f"{json.dumps((s.look or s.example).strip())}")
    for t, cells in tables.items():
        nr = max(r for r, _ in cells) + 1
        nc = max(c for _, c in cells) + 1
        lines.append(f"  TABLE {t}  ({nr} rows x {nc} columns; (fixed) cells stay unless they must change)")
        for r in range(nr):
            row = []
            for c in range(nc):
                s = cells.get((r, c))
                if s is None:
                    continue
                ex = json.dumps((s.look or s.example).strip())
                row.append(f"c{c} = {ex}" + (" (fixed)" if s.kept else f" (up to {_limit(s)})"))
            lines.append(f"    r{r}: " + " | ".join(row))
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------ the file

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are writing the slides of a credit pitch for CREDIT, Virginia Tech's student-managed high yield bond fund. The
bond: {bond} of {company}. Below are (1) the Credit Wizard results (the fund's own analysis of this bond), (2) pages
from the company's documents, each marked <page number="N"> inside <document name="...">, and (3) every box of every
slide to write, in {n_parts} part{s}.

TAKE YOUR TIME. Accuracy matters far more than speed. Read the pages carefully, think about what matters most for a
bond investor in this company, and check every fact and number against the page before you write it. Take as long
as you need.

How to write:
- Each box shows an EXAMPLE from another company's deck. It shows the kind of content, the tone and about how much
  text fits ("up to N characters": never more). Never copy the example's facts, numbers or company names. Write
  about {company} only.
- Titles are short headlines that make a point, like the examples ("Pricing and Productivity Lift Margins").
- Bold is shown as "**words**". Where the example has a bold lead-in or a bold first line, write yours the same way;
  where it has none, do not add any. Start a new line with "\\n" where the example has separate lines or bullets.
- In an example, a line starting "[1] ", "[2] "... has a different look from the others (a sub-heading, a calculation
  line). Start your line with the same marker to give it that look; lines without a marker take the normal look
  (the first line takes the look of the example's first line).
- The key event: pick the event that matters most for this bond (an acquisition, merger, spin-off, a competitor's
  failure, a refinancing, a buyout), or something that may happen and would change the view of the bond. Name it
  in the slide titles.
- If a slide's topic does not fit {company} (e.g. commodity hedging for a company with no commodity exposure),
  write that slide about the nearest topic that does matter for this company, give it a fitting title, and say so
  in "to_verify".
- Do not make the buy / sell / hold call: the team makes it. State the facts and what they mean for bondholders.
- Leave a box out when the pages do not support it, and say what is missing in "to_verify". Never guess or invent.
  Leave table rows out that you cannot fill.

Sources (the rule for every fact):
- Every box or table row with a fact in it needs "sources": the document's name exactly as given, the page number
  and a quote copied WORD FOR WORD from that page, containing the numbers it supports.
- Numbers must come from the quotes or from the Credit Wizard results. You may round and change units ($4,832
  million may be written $4.8bn) but do not work out new numbers (no sums, growth rates or ratios of your own):
  use the ones printed. For a Credit Wizard number give the source {{"document": "Credit Wizard", "page": null,
  "quote": "the table and row it comes from"}}.
- The app checks every quote and every number. Boxes that fail are left empty for the team to check.

Reply to ONE part at a time, with ONE JSON object and nothing else:
{{
  "part": 1,
  "slides": [
    {{"slide": "the slide's key",
     "texts": [{{"id": "the box id", "text": "...", "sources": [{{"document": "...", "page": 12, "quote": "..."}}]}}],
     "tables": [{{"id": "the table id", "rows": [{{"r": 1, "cells": {{"c0": "...", "c1": "..."}},
                                               "sources": [{{"document": "...", "page": 12, "quote": "..."}}]}}]}}],
     "charts": [{{"id": "the chart id", "categories": ["2023", "2024", "2025"],
                 "series": [{{"name": "Revenue ($mm)", "values": [7744, 8072, 8157]}}], "sources": [...]}}],
     "to_verify": ["anything the team should check or add on this slide"]}}
  ]
}}
Titles and short labels need no sources ("sources": [] or leave it out). Use the box ids exactly as listed.
"""


def cw_results(secs: list, facts: dict) -> str:
    """The Credit Wizard results as plain text: each section's tables, row by row, and its commentary."""
    out = ["THE BOND'S TERMS: " + "; ".join(f"{k}: {v}" for k, v in facts.items())]
    for sec in secs:
        out.append(f"\n## {sec.title}" + (f" ({sec.subtitle})" if sec.subtitle and sec.subtitle not in sec.title
                                           else ""))
        for t in sec.tables:
            cols = list(t.get("columns", []))
            if t.get("title") and t.get("title") != sec.title:
                out.append(f"Table: {t['title']}")
            for r in t.get("rows", []):
                cells = [c.get("text", "") for c in r.get("cells", [])]
                pairs = [f"{c}: {v}" if c else v for c, v in zip(cols + [""] * len(cells), cells) if v]
                out.append(f"- {r.get('label', '')}: " + "; ".join(pairs))
        for b in list(sec.commentary) + list(sec.row_commentary):
            out.append(f"* {b}")
    return "\n".join(out)


def writing_file(fmt: str, slots: list, company: str, bond: str, docs: list, secs: list, facts: dict) -> str:
    """The whole file for the AI chat."""
    ps = parts(slots)
    mine = ai_slots(slots)
    body = [INSTRUCTIONS.format(company=company, bond=bond, n_parts=len(ps), s="s" if len(ps) != 1 else "")]
    body.append("=" * 100 + "\n(1) THE CREDIT WIZARD RESULTS\n" + "=" * 100)
    body.append(cw_results(secs, facts))
    body.append("=" * 100 + "\n(2) THE COMPANY'S DOCUMENTS\n" + "=" * 100)
    for d in pick_documents(docs):
        pages = doc_pages(d)
        body.append(f'<document name="{d.name}" type="{d.type_label}" pages_included="{len(pages)} of '
                    f'{d.page_count}">')
        for n, what in pages.items():
            body.append(f'<page number="{n}"{f" section={json.dumps(what)}" if what else ""}>\n'
                        f'{d.page(n).text.strip()}\n</page>')
        body.append("</document>")
    body.append("=" * 100 + "\n(3) THE BOXES TO WRITE\n" + "=" * 100)
    for i, keys in enumerate(ps, 1):
        body.append(f"\n----- PART {i} of {len(ps)} -----")
        for k in keys:
            body.append(_slide_listing(fmt, k, [s for s in mine if s.slide == k]))
    return "\n\n".join(body) + "\n"


def first_message(n_parts: int) -> str:
    return ("Please follow the instructions at the top of the attached file. Take your time: accuracy matters more "
            f"than speed. Reply with part 1 of {n_parts} only, as one JSON object.")


def next_message(part: int, n_parts: int) -> str:
    return f"Thank you. Now part {part} of {n_parts}, with the same care, as one JSON object only."


# ------------------------------------------------------------------------------------------------ checking

def _json(text: str) -> dict:
    if not (text or "").strip():
        raise ReplyError(["The reply box is empty."])
    if "INSTRUCTIONS FOR THE AI" in text:
        raise ReplyError(["This is the file the app made for the AI, not the AI's reply."])
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    a, b = t.find("{"), t.rfind("}")
    if a < 0:
        raise ReplyError(["The pasted text has no JSON in it."])
    try:
        data = json.loads(t[a:b + 1])
    except json.JSONDecodeError as e:
        if t.count("{") > t.count("}"):
            raise ReplyError(["The reply stops partway through (the AI probably ran out of room)."],
                             "Please continue the JSON exactly where you stopped, with no other text.")
        raise ReplyError([f"The reply is not valid JSON ({e.msg} near character {e.pos})."])
    if not isinstance(data, dict) or not isinstance(data.get("slides"), list):
        raise ReplyError(['The reply has no "slides" list: it does not look like an answer to these instructions.'])
    return data


def _num(s: str) -> Optional[tuple]:
    """(value, decimals) of a number as written."""
    t = re.sub(r"[^\d.]", "", s)
    if not t or t == ".":
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v, (len(t.split(".")[1]) if "." in t else 0)


def numbers_in(text: str) -> list:
    """The numbers a box states, as (value, decimals): years, quarter names, filing names and small counts left
    out."""
    t = EXEMPT_TOKENS.sub(" ", str(text))
    out = []
    for m in NUMBER.finditer(t):
        raw, unit = m.group(0), (m.group(1) or "").lower()
        n = _num(raw)
        if n is None:
            continue
        v, dec = n
        plain = not unit and "$" not in raw and "%" not in raw
        if plain and dec == 0 and "," not in raw and (1990 <= v <= 2039 or v <= 10):
            continue                                       # a year, or a small count
        out.append((v, dec))
    return out


def pool(texts: list) -> set:
    """Every number in some texts, as plain floats."""
    out = set()
    for t in texts:
        for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", str(t)):
            n = _num(m.group(0))
            if n:
                out.add(n[0])
    return out


def supported(v: float, dec: int, nums: set) -> bool:
    for q in nums:
        for scale in (1, 1e-3, 1e3, 1e-6, 1e6, 100, 0.01):
            if abs(round(q * scale, dec) - v) < 1e-9:
                return True
    return False


def _doc(name: str, docs: dict):
    n = str(name or "").strip().lower()
    if not n:
        return None
    for k, d in docs.items():
        if k.lower() == n:
            return d
    for k, d in docs.items():
        stem = re.sub(r"\.pdf$", "", k.lower())
        if stem and (stem in n or n in k.lower()):
            return d
    return None


def _check_sources(sources, docs: dict) -> tuple:
    """(numbers from the quotes found, quotes found, problems)."""
    nums, found, problems = set(), 0, []
    for src in sources if isinstance(sources, list) else []:
        if not isinstance(src, dict):
            continue
        name, q = str(src.get("document") or ""), str(src.get("quote") or "")
        if name.strip().lower() == CW_DOC.lower():
            continue                                       # Credit Wizard numbers are checked against the results
        try:
            page = int(src.get("page"))
        except (TypeError, ValueError):
            page = None
        d = _doc(name, docs)
        if d is None:
            problems.append(f"'{name}' is not one of the documents")
            continue
        res, _ = D.check_citation(q, page, d)
        if res in (D.FOUND, D.OTHER_PAGE):
            found += 1
            nums |= pool([q])
        else:
            problems.append(f"the quote is not in {d.name}" + (f" (p.{page})" if page else ""))
    return nums, found, problems


@dataclass
class Writing:
    """One part's reply, checked."""
    part: int
    texts: dict = field(default_factory=dict)          # {slot id: text or chart dict}
    left_out: list = field(default_factory=list)       # (slide key, what the AI wrote, why it was left out)
    verify: dict = field(default_factory=dict)         # {slide key: [the AI's notes]}
    problems: list = field(default_factory=list)

    @property
    def filled(self) -> int:
        return len(self.texts)


def _judge(text: str, sources, docs: dict, allowed: tuple, short_ok: bool) -> str:
    """'' when the box can go on the slide, else why not. allowed: (Credit Wizard numbers, which count only when
    the box names Credit Wizard as a source; the bond's terms, which always count)."""
    nums, found, problems = _check_sources(sources, docs)
    cw, terms = allowed
    pool_ = nums | terms | (cw if _cw_only(sources) else set())
    stated = numbers_in(text)
    bad = [v for v, dec in stated if not supported(v, dec, pool_)]
    if bad:
        shown = ", ".join(f"{v:g}" for v in bad[:3])
        return f"{shown} not in its quotes or the Credit Wizard results" + (f"; {problems[0]}" if problems else "")
    if problems and not found:
        return problems[0]
    has_fact = bool(stated) or len(str(text).split()) > SHORT_LABEL_WORDS
    if has_fact and not short_ok and not found and not (_cw_only(sources) and not problems):
        return "no quote given"
    return ""


def _cw_only(sources) -> bool:
    return isinstance(sources, list) and any(isinstance(s, dict) and str(s.get("document") or "").strip().lower()
                                             == CW_DOC.lower() for s in sources)


def read_part(reply: str, slots: list, docs: list, allowed: tuple) -> Writing:
    """Check one pasted reply against the boxes it may write and the documents."""
    data = _json(reply)
    try:
        part = int(data.get("part") or 0)
    except (TypeError, ValueError):
        part = 0
    w = Writing(part)
    mine = {s.id: s for s in ai_slots(slots)}
    by_name = {d.name: d for d in docs}
    unknown = 0
    for sl in data["slides"]:
        if not isinstance(sl, dict):
            continue
        key = str(sl.get("slide") or "")
        notes = [str(x) for x in sl.get("to_verify") or [] if str(x).strip()]
        if notes:
            w.verify.setdefault(key, []).extend(notes)
        for t in sl.get("texts") or []:
            if not isinstance(t, dict):
                continue
            sid, text = str(t.get("id") or ""), str(t.get("text") or "").strip()
            s = mine.get(sid)
            if s is None or s.kind not in ("title", "text"):
                unknown += 1
                continue
            if not text:
                continue
            if len(text) > _limit(s) * 1.25:
                w.left_out.append((s.slide, text, f"too long for its box ({len(text)} characters, room for "
                                                  f"{_limit(s)})"))
                continue
            why = _judge(text, t.get("sources"), by_name, allowed, short_ok=s.kind == "title")
            if why:
                w.left_out.append((s.slide, text, why))
            else:
                w.texts[sid] = text
        for tb in sl.get("tables") or []:
            if not isinstance(tb, dict):
                continue
            tid = str(tb.get("id") or "")
            for row in tb.get("rows") or []:
                if not isinstance(row, dict):
                    continue
                try:
                    r = int(row.get("r"))
                except (TypeError, ValueError):
                    continue
                cells = {}
                for c, v in (row.get("cells") or {}).items():
                    m = re.match(r"c?(\d+)$", str(c))
                    sid = f"{tid}.r{r}c{m.group(1)}" if m else ""
                    if sid in mine and str(v).strip():
                        cells[sid] = str(v).strip()
                    elif str(v).strip():
                        unknown += 1
                if not cells:
                    continue
                text = " | ".join(cells.values())
                long_cell = any(len(v.split()) > SHORT_LABEL_WORDS for v in cells.values())
                why = _judge(text, row.get("sources"), by_name, allowed, short_ok=not long_cell
                             and not numbers_in(text))
                if why:
                    w.left_out.append((key or mine[next(iter(cells))].slide, f"row {r}: {text}", why))
                else:
                    w.texts.update(cells)
        for ch in sl.get("charts") or []:
            if not isinstance(ch, dict) or str(ch.get("id") or "") not in mine:
                unknown += 1 if isinstance(ch, dict) else 0
                continue
            cats = [str(c) for c in ch.get("categories") or []]
            series = {}
            for sr in ch.get("series") or []:
                if isinstance(sr, dict) and isinstance(sr.get("values"), list):
                    vals = [None if v is None else _float(v) for v in sr["values"]][:len(cats)]
                    series[str(sr.get("name") or f"Series {len(series) + 1}")] = vals + [None] * (len(cats) - len(vals))
            if not cats or not series:
                continue
            text = " ".join(f"{v:g}" for vals in series.values() for v in vals if v is not None)
            why = _judge(text, ch.get("sources"), by_name, allowed, short_ok=False)
            if why:
                w.left_out.append((key, f"chart: {', '.join(series)}", why))
            else:
                w.texts[str(ch["id"])] = {"categories": cats, "series": series}
    if unknown:
        w.problems.append(f"{unknown} box{'es' if unknown != 1 else ''} not on the list (wrong id), left out.")
    return w


def _float(v) -> Optional[float]:
    try:
        return float(str(v).replace(",", "").replace("$", "").replace("%", ""))
    except ValueError:
        return None


def combine(writings: list) -> tuple:
    """(texts, extra) for deck_full.build from the checked parts: extra = {slide key: [what to check]}."""
    texts, extra = {}, {}
    for w in writings:
        texts.update(w.texts)
        for k, notes in w.verify.items():
            extra.setdefault(k, []).extend(f"The AI says: {n}" for n in notes)
        for k, text, why in w.left_out:
            short = text if len(text) <= 160 else text[:157] + "..."
            extra.setdefault(k, []).append(f"Left empty ({why}): \"{short}\"")
    return texts, extra


def allowed_numbers(secs: list, facts: dict) -> tuple:
    """(every number in the Credit Wizard results, every number in the bond's terms)."""
    return pool([cw_results(secs, facts)]), pool(list(facts.values()))
