"""The AI writing for the full presentation (Milestone 11 step 4), by the free copy-and-paste route.

The app makes one file for the user's AI chat: the instructions (written as a credit pitch: every slide is about
whether the bond gets paid back, judged against CREDIT's hurdles), the Credit Wizard results, the useful pages of the
company's documents (10-K: Business, Risk Factors with the debt risks, MD&A with Liquidity and Capital Resources, the
debt note; 10-Q: MD&A with Liquidity and Capital Resources, the debt note; earnings call and investor presentation in
full) and the list of every box to write, slide by slide, each with what a strong slide does (BRIEFS), split into
parts so each reply fits. Part 1 starts with a storyline the later parts keep to. The user sends the file, then
pastes the AI's reply to each part back into the app.

Every reply is checked before anything goes on a slide:
- each quote must be on its page (or another page of the same document, which is then used);
- each number written must be in the box's quotes, in the Credit Wizard results or in the bond's terms (rounding
  and millions / billions are allowed: $4,832 million may be written $4.8bn), or be the result of one of the box's
  "calcs" (a formula of those numbers, worked out again here: a wrong sum leaves the box out);
- a box with a fact in it (a number, or more than a short label) needs at least one quote that was found.
A box that fails is left empty and goes on the "To verify" list with the AI's words and the reason, so the team can
check it and paste it in themselves. Titles and short labels need no quote.
"""

from __future__ import annotations

import ast
import json
import operator
import re
from dataclasses import dataclass, field
from typing import Optional

from . import deck_catalog as C
from . import documents as D

PROMPT_VERSION = 3                   # 3: the story as bullets for Buy, Hold and Sell (2: the credit lens, slide
                                     # briefs, storyline, calcs, liquidity and debt pages)
CW_DOC = "Credit Wizard"
PART_UNITS = 70                      # about how much one reply can hold (a box of text ~1, a table cell ~0.35)
SHORT_LABEL_WORDS = 8                # a box or table row this short, with no number, needs no quote
PAGE_CAPS = {"business": 16, "risks": 10, "mdna": 12, "q_mdna": 10, "whole": 30,
             "liquidity": 5, "debt_note": 3, "debt_risks": 4, "events": 10, "outlook": 4,
             "eightk": 8}
LIQUIDITY = re.compile(r"liquidity and capital resources", re.I)
OUTLOOK = re.compile(r"\b(?:outlook|we expect|we anticipate|we plan|we intend|we believe|going forward|in 20\d\d,? we|"
                     r"guidance|target(?:s|ed)?|expected to)\b", re.I)
DEBT_NOTE = re.compile(r"(?im)^\s*(?:note\s+)?\d{1,2}\s*[.:\u2014\u2013-]\s*(?:long-term\s+)?"
                       r"(?:debt|borrowings|indebtedness|financing arrangements)\b[^\n]{0,40}$")
DEBT_RISK = re.compile(r"\b(?:our (?:substantial |significant )?indebtedness|our debt|our leverage|"
                       r"credit agreements?|indentures?|refinanc\w*)\b", re.I)

ITEM = re.compile(r"^\s*item\s+(\d{1,2}[a-c]?)\s*[.:]", re.I | re.M)
EXEMPT_TOKENS = re.compile(r"\b(?:10-K|10-Q|8-K|S&P 500|(?:Q[1-4]|[1-4]Q|FY|H[12]|1H|2H|9M|LTM)\s?['\u2019]?\d{2}(?!\d)"
                           r"|(?:19|20)\d{2}[PEA]?\s?[-\u2013]\s?\d{2}[PEA]?(?!\d)|Q[1-4]|[1-4]Q|FY|H[12]|1H|2H|9M)\b", re.I)
# periods are not figures: Q3'26, FY25, 9M26, 2021-27, 2026-31P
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
    return D.item_pages(doc)


def _run(doc, start: Optional[int], stop: Optional[int], cap: int) -> list:
    if not start:
        return []
    end = min(stop - 1 if stop and stop > start else doc.page_count, start + cap - 1)
    return [n for n in range(start, end + 1) if doc.page(n) and not doc.page(n).empty]


def _first(doc, start: Optional[int], stop: Optional[int], pattern) -> Optional[int]:
    """The first page from start (up to stop, not included) whose text matches."""
    if not start:
        return None
    for n in range(start, (stop or doc.page_count + 1)):
        pg = doc.page(n)
        if pg and not pg.empty and pattern.search(pg.text):
            return n
    return None


def _credit_pages(doc, out: dict, it: dict, mdna: str, statements: str, stop_mdna, stop_statements) -> None:
    """The pages a credit pitch cannot do without, even past the caps: the liquidity and capital resources part of
    MD&A (it comes after the results of operations, so a page cap cuts it off) and the debt note of the financial
    statements (every facility, its rate, maturity and covenants)."""
    liq = _first(doc, it.get(mdna), stop_mdna, LIQUIDITY)
    for n in _run(doc, liq, stop_mdna, PAGE_CAPS["liquidity"]):
        out[n] = "Management's Discussion and Analysis: Liquidity and Capital Resources"
    note = _first(doc, it.get(statements), stop_statements, DEBT_NOTE)
    for n in _run(doc, note, stop_statements, PAGE_CAPS["debt_note"]):
        out.setdefault(n, "Notes to the financial statements: Debt")


def coverage(docs: list, lookback_done: bool = False) -> list:
    """What the documents cover before the deck is built: [(what, found, where or what is missing)]. A pitch built
    without one of these leaves boxes the AI cannot fill from a source."""
    tenks = sorted([d for d in docs if d.doc_type == "10k"], key=_year, reverse=True)
    newest = tenks[0] if tenks else None
    out = [("Latest 10-K", bool(newest), newest.name if newest else "add it (or pull it from SEC EDGAR)")]
    if newest:
        it = D.item_pages(newest)
        pages = doc_pages(newest)
        def where(label):                                                     # noqa: E306
            ns = [n for n, w in pages.items() if w.startswith(label)]
            if not ns:
                return ""
            run = ns == list(range(ns[0], ns[-1] + 1))
            return (f"page {ns[0]}" if len(ns) == 1 else f"pages {ns[0]}-{ns[-1]}" if run else
                    "pages " + ", ".join(map(str, ns)))
        for label, key in (("Business (Item 1)", "1"), ("Risk factors (Item 1A)", "1a"), ("MD&A (Item 7)", "7")):
            out.append((label, key in it, f"page {it[key]}" if key in it else "not found in the 10-K"))
        for label, find in (("Liquidity and capital resources",
                             "Management's Discussion and Analysis: Liquidity"),
                            ("Debt footnote", "Notes to the financial statements: Debt"),
                            ("Management's outlook in the MD&A", "Management's Discussion and Analysis: outlook")):
            w = where(find)
            out.append((label, bool(w), w or "not found in the 10-K"))
    older = tenks[1:]
    out.append(("Older 10-K (five years of history)", bool(older),
                older[0].name if older else "add the 10-K from two years earlier"))
    qs = sorted([d for d in docs if d.doc_type == "10q"], key=_year, reverse=True)
    fresh = bool(qs) and (not newest or (qs[0].date or "") > (newest.date or ""))
    out.append(("Latest 10-Q", fresh, qs[0].name if fresh else
                ("the 10-Q is older than the 10-K" if qs else "add the latest 10-Q")))
    calls = [d for d in docs if d.doc_type in ("earnings", "presentation")]
    out.append(("Earnings call or investor presentation", bool(calls),
                calls[0].name if calls else "add the latest call (the same one as in Improve and analyze the model)"))
    eights = [d for d in docs if d.doc_type == "8k"]
    deals = bool(eights) or lookback_done or any(event_pages(d) for d in older)
    out.append(("Deal history (8-Ks, the five-year look back or an older 10-K)", deals,
                f"{len(eights)} 8-K{'s' if len(eights) != 1 else ''}" if eights else
                ("from the older 10-K" if deals else "run the five-year look back and pull its 8-Ks")))
    return out


def outlook_pages(doc) -> list:
    """The MD&A pages where management talks most about what comes next (the outlook), best first."""
    hits = [(len(OUTLOOK.findall(doc.page(n).text)), n) for n in D.mdna_pages(doc)]
    return [n for k, n in sorted(hits, key=lambda x: (-x[0], x[1])) if k >= 2]


def doc_pages(doc) -> dict:
    """{page number: what it is}: the pages of a document worth giving the AI for the slides."""
    out = {}
    if doc.doc_type == "10k":
        it = _item_pages(doc)
        nxt = lambda *keys: min((it[k] for k in keys if k in it), default=None)   # noqa: E731
        for n in _run(doc, it.get("1"), nxt("1a", "1b", "2"), PAGE_CAPS["business"]):
            out[n] = "Business"
        risks_end = nxt("1b", "1c", "2")
        for n in _run(doc, it.get("1a"), risks_end, PAGE_CAPS["risks"]):
            out[n] = "Risk Factors"
        if it.get("1a"):                                # the risks of the debt itself sit late in Item 1A
            extra = [n for n in range(it["1a"], risks_end or doc.page_count + 1) if n not in out and doc.page(n)
                     and not doc.page(n).empty and len(DEBT_RISK.findall(doc.page(n).text)) >= 2]
            for n in extra[:PAGE_CAPS["debt_risks"]]:
                out[n] = "Risk Factors (debt and refinancing)"
        for n in _run(doc, it.get("7"), nxt("7a", "8"), PAGE_CAPS["mdna"]):
            out[n] = "Management's Discussion and Analysis"
        if out:
            _credit_pages(doc, out, it, "7", "8", nxt("7a", "8"), nxt("9", "9a"))
            for n in outlook_pages(doc)[:PAGE_CAPS["outlook"]]:
                if out.get(n, "Management's Discussion and Analysis") == "Management's Discussion and Analysis":
                    out[n] = "Management's Discussion and Analysis: outlook"
        else:                                          # no headings found: the first pages
            out = {n: "" for n in _run(doc, 1, None, PAGE_CAPS["whole"])}
    elif doc.doc_type == "10q":
        it = _item_pages(doc)
        for n in _run(doc, it.get("2"), it.get("3") or it.get("4"), PAGE_CAPS["q_mdna"]):
            out[n] = "Management's Discussion and Analysis"
        if out:
            _credit_pages(doc, out, it, "2", "1", it.get("3") or it.get("4"), it.get("2"))
        else:
            out = {n: "" for n in _run(doc, 1, None, PAGE_CAPS["q_mdna"])}
    elif doc.doc_type == "8k":                        # the 8-K and its press release: the deal, the debt, the terms
        out = {n: "8-K and its press release" for n in _run(doc, 1, None, PAGE_CAPS["eightk"])}
    else:
        out = {n: "" for n in _run(doc, 1, None, PAGE_CAPS["whole"])}
    return dict(sorted(out.items()))


# Pages of an older 10-K that tell the story of an event: a deal, a spin-off, a competitor's failure and how it was paid
# for. (Weight, pattern): a competitor's bankruptcy and the financing of a deal count more than a passing "acquired".
EVENT_WORDS = [(re.compile(r"\b(?:acquired|acquisitions?|spin-?offs?|divest\w*|mergers?|purchase price)\b", re.I), 1),
               (re.compile(r"\b(?:bankruptcy|ceased operations|exit of a (?:major )?competitor)\b", re.I), 3),
               (re.compile(r"\b(?:bridge (?:facility|loan|credit)|to finance the|used net proceeds)\b", re.I), 2)]


def _year(d) -> str:
    return (d.date or "") + max(re.findall(r"20\d\d", d.name) or [""])


def pick_documents(docs: list) -> list:
    """The documents to give the AI: the newest 10-K, every other one, then the older 10-Ks (only their pages on
    deals and events are given: see event_pages)."""
    tenks = sorted([d for d in docs if d.doc_type == "10k"], key=_year, reverse=True)
    return tenks[:1] + [d for d in docs if d.doc_type != "10k"] + tenks[1:]


def event_pages(doc) -> dict:
    """{page: what it is} for an older 10-K: the pages that best tell its events (a deal, a spin-off, a competitor's
    exit) and how they were paid for. The key event often happened years ago, so the newest 10-K barely names it."""
    scored = []
    for p in doc.pages:
        t = p.text or ""
        if t.count("incorporated herein by reference") >= 2:          # the exhibit list names every old deal
            continue
        n = sum(len(rx.findall(t)) * w for rx, w in EVENT_WORDS)
        if n >= 3:
            scored.append((-n, p.number))
    return {n: "Earlier 10-K: deals, events and their financing" for n in sorted(x[1] for x in
                                                                               sorted(scored)[:PAGE_CAPS["events"]])}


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
    if key in BRIEFS:
        lines.append(f"  What a strong slide does: {BRIEFS[key]}")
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

You are a senior high yield credit analyst writing the slides of a bond pitch for CREDIT, Virginia Tech's
student-managed fund in 144A corporate bonds rated B to BBB. The bond: {bond} of {company}. Below are (1) the Credit
Wizard results (the fund's own model and covenant analysis of this bond), (2) pages from the company's documents, each
marked <page number="N"> inside <document name="...">, and (3) every box of every slide to write, in {n_parts}
part{s}.

TAKE YOUR TIME. Accuracy matters far more than speed. Read the pages carefully, think about what matters most for a
bond investor in this company, and check every fact and number against the page before you write it. Take as long
as you need.

THE QUESTION EVERY SLIDE ANSWERS: will this company pay the coupon and the principal of this bond, what could stop
it, and what does a bondholder get back if it cannot? A slide that would read the same for a stock pitch is not done.
- Tie the business to cash flow: a fact earns its place when it says something about EBITDA, free cash flow,
  leverage, coverage, liquidity, the next maturities, where this bond ranks or what it recovers.
- Use the Credit Wizard results for the credit numbers (leverage, FCCR and interest coverage, covenant limits and
  headroom, liquidity, maturities, the base and downside cases, recovery, expected loss) so the deck matches the
  model. Cite them as "Credit Wizard". Use the company's documents for the business and its history.
- CREDIT's hurdles, to judge the numbers against: FCCR above 1.50x in the base case and above 1.25x in the downside
  case; covenants are usually set with about 25% headroom; senior unsecured bonds recover about 40% in a default.
  Say whether the bond clears each hurdle and by how much.
- Be specific and quantified. "Strong market position" says nothing; "the #3 producer, with 15% of the market" does.
  Every bullet carries at least one number or a named fact. Prefer the latest period (LTM or the newest quarter),
  and say which period a number is for.
- Name the risk honestly. If a fact hurts the credit (rising leverage, debt-funded buybacks, a covenant that is loose,
  secured debt ahead of us), say so plainly and say what offsets it, if anything.
- Use the same figure for the same thing on every slide (one LTM EBITDA, one leverage number, one liquidity figure).
- USE THE DEFAULT HISTORY. The Credit Wizard results end with "What the default history says about our bond": facts
  from the Defaults tab, each marked Risk, Mitigant or Context. Use them for the risks, the mitigants and the
  thesis: each risk you write gets a mitigant from the default history where one exists (for example: "Mitigant:
  the 5 defaults most like this bond had FCCR of 0.90x before default; ours is 2.45x"), and a default-history risk
  that applies goes in the risks. Cite them as "Credit Wizard: Defaults tab".
- INTERPRET, never describe. No "this slide shows" or "the table lists". Every bullet and takeaway answers: is this
  good or bad for our bond, does it add risk and why, does it help or hurt leverage, coverage, liquidity or
  recovery, and does it support the team's story? "Liens are looser than typical" is not done; "XPO can add about
  $1.4bn of secured debt ahead of us, which could take our recovery from 24% to 0%: a real risk, limited while
  leverage stays near 2x" is.

THE STORY FIRST. In part 1, before the slides, add a "storyline" to your JSON (see the format below):
- "driver": ONE sentence (at most 40 words) naming what really drives this credit. Most bonds have one or two
  things that move the price and the call: an event (a competitor's bankruptcy and the assets bought from it, an
  acquisition, a spin-off, a refinancing, a buyout, a rating change), a cycle (freight, commodity prices, rates) or a
  turn in the balance sheet (deleveraging toward investment grade, debt-funded buybacks). Name it and what it did to
  EBITDA, free cash flow or leverage.
- "cases": the main arguments for each position on the bond, as bullets: "Buy": 4 to 6, "Hold": 4 to 6, "Sell": 4
  to 6. Each bullet is one argument (at most 35 words): a fact with its number, and what it means for getting paid
  back or for the bond's price. Make them different arguments, not one point reworded: leverage and where it is
  heading, free cash flow, liquidity against the maturities, covenants and where the bond ranks, recovery, the
  event or cycle above, and whether the bond's yield pays enough for the risk. Argue each side honestly and in
  equal depth, as its best advocate would. {call_rule}
- "would_change": 2 or 3 bullets on the facts that would move the call one way or the other.
  Every bullet's figures need "sources" and "calcs" like any box: one list for the whole storyline.
- "key_event", the four "thesis" reasons in one line each and the three "top_risks".
Every later part follows the storyline, so the deck tells it: the executive summary, the thesis, the risks and above
all the key event slides (they are the story slides) must agree with the driver, use the same figures as the bullets
and agree with each other.

How to write:
- Each box shows an EXAMPLE from another company's deck. It shows the kind of content, the depth, the tone and about
  how much text fits ("up to N characters": never more). Match the example's density: if the example has four bullets
  with numbers, write four bullets with numbers. Never copy the example's facts, numbers or company names. Write
  about {company} only.
- Titles and the bar under the title (the kicker) are headlines that make a credit point, with a number where you
  can ("Liquidity of $1.2bn Covers the 2028 Maturity Twice"), not a topic ("Liquidity").
- Bold is shown as "**words**". Where the example has a bold lead-in or a bold first line, write yours the same way;
  where it has none, do not add any. Start a new line with "\\n" where the example has separate lines or bullets.
- In an example, a line starting "[1] ", "[2] "... has a different look from the others (a sub-heading, a calculation
  line). Start your line with the same marker to give it that look; lines without a marker take the normal look
  (the first line takes the look of the example's first line).
- Charts by year: start at least the year before the event the slide is about (an event in 2023: start in 2022)
  and run to the bond's maturity year, using the Credit Wizard projections (the P and E years) after the last
  actual year. The Credit Wizard results have history back to 2021 (financial snapshot, segment build): use it.
  Give each series a short, plain name (it is the chart's legend).
- Every box you are given gets written. A caption or label with no number needs no quote. If the pages truly do
  not support a box, write what the team should put there, in brackets, e.g. "[Largest holders and % owned:
  Bloomberg HDS]", and say so in "to_verify".
- Tables: fill every row you can support, in the example's order and style. Keep (fixed) cells as they are unless
  they name the other company. Leave rows out that you cannot fill rather than guess.
- The key event: pick the event that matters most for this bond (an acquisition, merger, spin-off, a competitor's
  failure, a refinancing, a buyout, a rating change), or something that may happen and would change the view of the
  bond. Name it in the slide titles. Show what it did to leverage and to where this bond ranks.
- If a slide's topic does not fit {company} (e.g. commodity hedging for a company with no commodity exposure),
  write that slide about the nearest topic that does matter for this company (for hedging: interest rate exposure
  on floating-rate debt, fuel or currency), give it a fitting title, and say so in "to_verify".
- Do not make the buy / sell / hold call: the team makes it, and the app fills the box that holds the
  recommendation, the fair value and the yield (e.g. "Recommendation: Buy"). Leave that box out.
  Everywhere else, state the facts and what they mean for bondholders.
- Never guess or invent: when the pages do not support a box, use the bracketed "what to put here" above.
  Market data you do not have (bond price, spread, share price, peers' numbers, ratings history not in the pages)
  is for the team: leave it out and list it in "to_verify".

Sources (the rule for every fact):
- Every box or table row with a fact in it needs "sources": the document's name exactly as given, the page number
  and a quote copied WORD FOR WORD from that page, containing the numbers it supports. Keep quotes short (one
  sentence or one table line) but exact: same words, same numbers, same punctuation.
- Numbers must come from the quotes or from the Credit Wizard results. You may round and change units ($4,832
  million may be written $4.8bn). For a Credit Wizard number give the source {{"document": "Credit Wizard", "page":
  null, "quote": "the table and row it comes from"}}.
- You may work out a new number (a growth rate, a margin, a change in basis points, a share of a total, a sum, a
  ratio such as debt / EBITDA or cumulative leverage) ONLY by showing the sum in "calcs": {{"result": "2.3x",
  "formula": "3292 / 1428"}}. The formula uses plain numbers (no $, % or commas) and + - * / ( ) only; every number
  in it must be in the box's quotes or in the Credit Wizard results (and that source must be listed), or be the
  result of an earlier calc in the same box. Constants such as 1, 100 or 1000 are fine. The app does the sum again;
  a result that does not match, after rounding to the decimals you wrote, is left out.
- The app checks every quote, every number and every calc. A sentence with a figure that fails is dropped (the
  rest of the box stays) and listed for the team to check.

Before you send each part, check it:
1. Every number in every box is in its quotes, in the Credit Wizard results, or in a calc.
2. Every quote is copied word for word from the page you name.
3. No box is longer than its "up to N characters".
4. Every box id and table id is exactly as listed, and only boxes of this part are in the reply.
5. Nothing from the example deck's company is left in your text.

Reply to ONE part at a time, with ONE JSON object and nothing else:
{{
  "part": 1,
  "storyline": {{"driver": "one sentence",
                 "cases": {{"Buy": ["...", "..."], "Hold": ["...", "..."], "Sell": ["...", "..."]}},
                 "would_change": ["...", "..."],
                 "sources": [{{"document": "...", "page": 12, "quote": "..."}}],
                 "calcs": [], "key_event": "...", "thesis": ["...", "...", "...", "..."],
                 "top_risks": ["...", "...", "..."]}},
  "headlines": [{{"slide": "the Credit Wizard slide's title, exactly as listed", "text": "...",
                 "sources": [{{"document": "Credit Wizard", "page": null, "quote": "..."}}], "calcs": []}}],
  "slides": [
    {{"slide": "the slide's key",
     "texts": [{{"id": "the box id", "text": "...", "sources": [{{"document": "...", "page": 12, "quote": "..."}}],
                "calcs": [{{"result": "...", "formula": "..."}}]}}],
     "tables": [{{"id": "the table id", "rows": [{{"r": 1, "cells": {{"c0": "...", "c1": "..."}},
                                               "sources": [{{"document": "...", "page": 12, "quote": "..."}}],
                                               "calcs": []}}]}}],
     "charts": [{{"id": "the chart id", "title": "only for a chart that replaces a picture",
                 "categories": ["2023", "2024", "2025"],
                 "series": [{{"name": "Revenue ($mm)", "values": [7744, 8072, 8157]}}], "sources": [...], "calcs": []}}],
     "to_verify": ["anything the team should check or add on this slide"]}}
  ]
}}
CHARTS. Fill every chart on the list that the documents or the results can fill: an empty chart box is the first
thing that makes a deck look unfinished. Give the series its example names, with the unit in the name ("($mm)",
"(%)", "(x)"): the unit sets how the values print. How each is drawn: a money series with a margin, growth or ratio
series draws as bars with a line above them; "Net debt / EBITDA (x)" with "EBITDA / interest (x)" draws leverage as
bars and coverage as a line; a bridge takes the start, each driver as a + or - change, then the end; categories that
are names (buyers, peers) draw as bars across, the first one highlighted, so put the company first; a year ending in
P or E is a projection and is shaded. Every value needs its source or a calc, as for text. A chart that takes a
picture's place gets a "title" saying what it shows (a takeaway, as for a slide title).
"storyline" and "headlines" go in part 1 only. Titles and short labels need no sources ("sources": [] or leave it out); leave
"calcs" out when there are none. Use the box ids exactly as listed.
"""

# What a strong slide does, by slide key (both formats). Shown with each slide in the file for the AI, after the
# catalog's note. Written for a credit pitch: every slide is about getting paid back on the bond.
BRIEFS = {
    "exec_summary": "The case for the bond on one slide: leverage now and where the model takes it, FCCR in the base "
                    "and downside cases against CREDIT's 1.50x / 1.25x hurdles, liquidity against the next large "
                    "maturity, where the bond ranks and what it recovers. Then why the bond trades where it does. "
                    "Leave the recommendation and fair value box out (the team's call).",
    "thesis": "Four reasons a bondholder gets paid back and is paid enough for the risk. Each headline is a claim; "
              "its body proves it with two or three numbers. Cover the business (scale, position, pricing power), "
              "cash flow and coverage that survive the downside case, the balance sheet path (deleveraging, "
              "liquidity, maturities) and the bond's protection (ranking, covenants, recovery). Relative value and "
              "spreads only if the pages give them; otherwise leave them to the team in to_verify.",
    "business": "What the company does and how it makes money: segments with their share of revenue and EBITDA, "
                "scale, customers and concentration, revenue and EBITDA by year. End on why the business is (or is "
                "not) a stable source of cash for lenders.",
    "margin_drivers": "What moves the EBITDA margin: price, volume, mix, cost. Which part is structural and which is "
                      "the cycle. Use the company's own numbers for the bridge.",
    "risks": "The four or five things that could stop the company paying this bond, most serious first, each specific "
             "to the company. Each mitigant is a fact, not a hope: take one from the default history (Credit Wizard: "
             "Defaults tab) where one exists. Each stress test is a number from the Credit "
             "Wizard downside case (EBITDA fall, lowest FCCR, peak leverage, covenant headroom). Include shareholder "
             "payouts or M&A funded with debt, and refinancing of the next large maturity, where they apply.",
    "industry_structure": "Market size, the main competitors and their shares, barriers to entry, and the company's "
                          "rank. What lets it hold price in a downturn.",
    "industry_cycle": "How volumes and prices moved in the last downturn, with the company's own numbers, and what "
                      "that means for EBITDA and coverage in a recession.",
    "industry": "Industry structure, competitors, barriers and the cycle, and the company's position: what lets it "
                "keep its margins and cash flow through a downturn.",
    "market_factors": "The tailwinds and risks right now, each with its effect on the company's revenue, margins or "
                      "cash flow.",
    "market": "The markets that drive revenue: their size, growth and what moves them, and the company's exposure.",
    "macro": "The macro drivers (rates, GDP, consumer, commodity prices, tariffs) and how each moves the company's "
             "revenue, costs and interest bill. Floating-rate debt is part of this.",
    "key_event": "The story slide: the event in the storyline, told as the driver and the bullets tell it. What happened, "
                 "why, and what it did to revenue, EBITDA, free cash flow, leverage and the bond's ranking and price. "
                 "End on what it means for the bond from here.",
    "key_event_financing": "Sources and uses; the new debt, its rate, maturity and where it ranks against this bond; "
                           "leverage before and after; rating actions; how fast leverage came back down.",
    "capital_structure": "Every debt instrument from the Credit Wizard debt list (amount, rate, maturity), secured "
                         "debt first, then this bond in bold with the debt that ranks with it; totals, cash and net "
                         "debt; leverage through each class (calcs: cumulative debt / the Credit Wizard EBITDA). The "
                         "headline says how many turns of debt rank ahead of this bond, the liquidity and the next "
                         "maturity.",
    "management": "The CEO, CFO and other leaders: role, time in the job, background that matters for running this "
                  "business. Who owns the company and whether management is aligned with creditors.",
    "management_execution": "Capital allocation (buybacks, dividends, M&A against debt paydown) with amounts; the "
                            "stated leverage target or rating goal; how management treats creditors; guidance "
                            "against what was delivered (the Credit Wizard guidance section).",
    "management_quality": "Capital allocation, M&A record, pay, ownership and debt paydown, each with its evidence and "
                          "what it means for creditors.",
    "segments": "What drives each segment's revenue (volume and price) and margin, from the Revenue build, and which "
                "segment carries the credit.",
    "operations": "Each segment's volume, price, revenue and share, from the Revenue build, and what drives them.",
    "output_base": "The tiles take the Credit Wizard base case numbers with their labels. The commentary says what "
                   "drives EBITDA and free cash flow in the model and how FCCR and leverage compare with CREDIT's "
                   "hurdles.",
    "output_downside": "The tiles take the Credit Wizard downside numbers. The commentary says how far EBITDA falls, "
                       "the lowest FCCR and the highest leverage, against the 1.25x downside hurdle and the "
                       "covenants.",
    "downside": "What the downside assumes (how far EBITDA falls and when) and why that is a fair stress against the "
                "company's own last downturn; base against downside EBITDA.",
    "expected_loss": "Expected loss = default probability x loss given default, with the recovery from the Credit "
                     "Wizard results; the Altman Z-score and its zone; whether the yield pays for the loss.",
    "guidance": "Guidance against what was delivered, year by year: does management hit its numbers?",
    "history": "Dated milestones: founding, acquisitions, spin-offs, listings, debt deals, rating changes.",
    "footprint": "Where the company operates and how concentrated it is.",
    "price_outlook": "The price behind each segment's revenue: history and the projection in the Revenue build, and "
                     "why.",
    "segment_revenue": "Volume, price and revenue by year for the segment, from the Revenue build, and the reasons.",
    "segment_revenue_2": "As the first segment slide, for the next segment.",
    "segment_revenue_3": "As the first segment slide, for the next segment.",
    "hedging": "The company's main market exposure (commodity, fuel, currency, floating-rate debt) and how much of it "
               "is hedged, at what price, for how long.",
    "ratios": "Leverage, coverage and debt to equity by year and what moved them.",
    "appendix_snapshot": "Leverage, coverage and free cash flow by year, and where the cash went (capex, buybacks, "
                         "dividends, M&A, debt paydown).",
}


HEADLINE = "cw:"                          # texts key of a Credit Wizard slide's headline: "cw:" + its title
HEADLINE_KEY = "cw_headlines"              # where a left-out headline goes on the To verify list
CHART_TITLE_LIMIT = 90
HEADLINE_LIMIT = {"1": 100, "2": 60}     # Format 1: the bar under the title; Format 2: the title itself
CALLS = ("Buy", "Hold", "Sell")
CASE_MOST = 8                             # bullets kept for each position


def call_rule(call: str = "") -> str:
    """The sentence of the instructions on the team's call. The AI argues all three positions whatever the call (the
    team's call only picks which side leads in the app and in the speaker notes), and never makes the call itself."""
    return "Never say which side you would pick: that is the team's call."


def headline_listing(fmt: str, titles: list) -> str:
    """The Credit Wizard slides that take a headline, for part 1."""
    if not titles:
        return ""
    where = ("the bar under the title" if fmt == "1" else "the slide's title")
    lines = [f"(4) HEADLINES FOR THE CREDIT WIZARD SLIDES (write them in part 1, in \"headlines\")",
             f"Each Credit Wizard slide below shows a table or chart from the results above (the section with the same "
             f"title). Write its headline, for {where}, up to {HEADLINE_LIMIT[fmt]} characters: the one credit point "
             "the slide proves, with its number, judged against CREDIT's hurdles where they apply (\"FCCR Stays Above "
             "1.50x Even in the Downside Case\"). Numbers come from the Credit Wizard results: cite \"Credit "
             "Wizard\" with the table and row. Leave a slide out if its numbers make no clear point."]
    lines += [f'- "{t}"' for t in dict.fromkeys(titles)]
    return "\n".join(lines)


LESSONS_HEAD = "## What the default history says about our bond (cite as \"Credit Wizard: Defaults tab\")"


def lessons_text(lessons) -> str:
    """The default history's lessons (engine/default_lessons: "Risk: ...", "Mitigant: ...") as a block of the results,
    or "" when there are none."""
    lines = [str(x).strip() for x in (lessons or []) if str(x).strip()]
    return "\n".join([LESSONS_HEAD] + [f"- {x}" for x in lines]) if lines else ""


def cw_results(secs: list, facts: dict, lessons=()) -> str:
    """The Credit Wizard results as plain text: each section's tables, row by row, and its commentary; then the
    default history's lessons (Risk / Mitigant / Context) for the risks, mitigants and thesis."""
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
    if lessons_text(lessons):
        out.append("\n" + lessons_text(lessons))
    return "\n".join(out)


def writing_file(fmt: str, slots: list, company: str, bond: str, docs: list, secs: list, facts: dict,
                 call: str = "", headlines: tuple = (), events: str = "", story: str = "", lessons=()) -> str:
    """The whole file for the AI chat. call: the team's Buy / Hold / Sell, if made (the AI argues all three
    either way). lessons: the default history's lessons (the Defaults tab), facts the risks and mitigants use.
    headlines: the titles of the Credit Wizard slides in the deck (the AI writes a headline for each)."""
    ps = parts(slots)
    mine = ai_slots(slots)
    body = [INSTRUCTIONS.format(company=company, bond=bond, n_parts=len(ps), s="s" if len(ps) != 1 else "",
                                call_rule=call_rule(call))]
    body.append("=" * 100 + "\n(1) THE CREDIT WIZARD RESULTS\n" + "=" * 100)
    body.append(cw_results(secs, facts, lessons))
    if story.strip():                      # the Credit story tab: the storyline and the slides keep to it
        body.append("=" * 100 + "\n(1a) " + story.strip() + "\nYour storyline in part 1 restates this story "
                    "(same driver, same risks, the same arguments for Buy, Hold and Sell, shortened).\n" + "=" * 100)
    if events.strip():
        body.append("=" * 100 + "\n(1b) WHAT HAPPENED IN THE LAST FIVE YEARS (a web search's list: leads to look for in "
                    "the documents, not facts. Quote a filing for anything you use; leave out what no document "
                    "shows)\n" + "=" * 100 + "\n" + events.strip())
    body.append("=" * 100 + "\n(2) THE COMPANY'S DOCUMENTS\n" + "=" * 100)
    newest = pick_documents(docs)[:1]
    for d in pick_documents(docs):
        pages = event_pages(d) if d.doc_type == "10k" and d not in newest else doc_pages(d)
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
    if headlines:
        body.append("=" * 100 + "\n" + headline_listing(fmt, list(headlines)))
    return "\n\n".join(body) + "\n"


def first_message(n_parts: int) -> str:
    return ("Please follow the instructions at the top of the attached file. You are writing a credit pitch: every "
            "slide is about whether this bond gets paid back. Take your time: accuracy matters more than speed. Read "
            "the Credit Wizard results and the documents first. Reply with part 1 of "
            f"{n_parts} only, as one JSON object, with the storyline (what drives the credit and the bullets for Buy, "
            "Hold and Sell first) and the headlines "
            "in it.")


def next_message(part: int, n_parts: int) -> str:
    return (f"Thank you. Now part {part} of {n_parts}, with the same care, as one JSON object only. Keep to the "
            "storyline from part 1 and use the same figures as the earlier parts. Check every number, quote and calc "
            "before you send it.")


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


def is_cw(name) -> bool:
    """A source that is the Credit Wizard results ("Credit Wizard", or a part of them such as "Credit Wizard:
    Defaults tab"): checked against the results' numbers, not a document's pages."""
    return str(name or "").strip().lower().startswith(CW_DOC.lower())


def _check_sources(sources, docs: dict) -> tuple:
    """(numbers from the quotes found, quotes found, problems)."""
    nums, found, problems = set(), 0, []
    for src in sources if isinstance(sources, list) else []:
        if not isinstance(src, dict):
            continue
        name, q = str(src.get("document") or ""), str(src.get("quote") or "")
        if is_cw(name):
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
    story: str = ""                                    # the story paragraph (part 1, replies before version 3)
    story_problem: str = ""                            # why its numbers or quotes did not check out, if they did not
    driver: str = ""                                   # what drives this credit, in one sentence (part 1)
    cases: dict = field(default_factory=dict)          # {"Buy" / "Hold" / "Sell": [bullets]} (part 1)
    would_change: list = field(default_factory=list)   # what would move the call (part 1)
    story_problems: list = field(default_factory=list)  # each bullet whose figures did not check out, and why
    sources: dict = field(default_factory=dict)        # {slide key: [(document, page or None)]} behind what it wrote

    @property
    def filled(self) -> int:
        return len(self.texts)


CONSTANTS = {1.0, 2.0, 4.0, 12.0, 100.0, 1000.0, 10000.0, 1e6}     # allowed in a calc with no source
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
SCALES = (1, 1e-3, 1e3, 1e-6, 1e6, 100, 0.01)


def _eval(node) -> float:
    """A formula's value: numbers, + - * / and brackets only (anything else raises ValueError)."""
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _eval(node.operand)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
    raise ValueError("only numbers, + - * / and brackets")


def _check_calcs(calcs, nums: set) -> tuple:
    """(the results of the calcs that check out, problems). Each calc: {"result": "2.3x", "formula": "3292 / 1428"}.
    Every number in the formula must be in nums (the box's quotes and allowed numbers) or an earlier result, and the
    formula must give the result as written (after rounding to its decimals, in any of the usual units)."""
    ok, problems = set(), []
    for c in calcs if isinstance(calcs, list) else []:
        if not isinstance(c, dict):
            continue
        formula = re.sub(r"(?<=\d),(?=\d{3}\b)", "", str(c.get("formula") or "")).replace("$", "")
        formula = formula.replace("\u00d7", "*").replace("\u2212", "-").replace("%", "")
        result = str(c.get("result") or "")
        stated = numbers_in(result) or [n for n in [_num(result)] if n]
        if not formula.strip() or not stated:
            continue
        try:
            value = _eval(ast.parse(formula, mode="eval"))
        except (SyntaxError, ValueError, ZeroDivisionError, TypeError):
            problems.append(f"the calc '{formula[:40]}' cannot be worked out")
            continue
        known = nums | ok
        missing = [m.group(0) for m in re.finditer(r"\d+(?:\.\d+)?", formula)
                   if float(m.group(0)) not in CONSTANTS
                   and not supported(float(m.group(0)), len(m.group(0).split(".")[1]) if "." in m.group(0) else 0,
                                     known)]
        if missing:
            problems.append(f"{', '.join(missing[:3])} in the calc '{formula[:40]}' not in its quotes")
            continue
        v, dec = stated[0]
        tol = 0.5 * 10 ** -dec + 1e-9
        if not any(abs(abs(value) * sc - v) <= tol for sc in SCALES):
            problems.append(f"the calc '{formula[:40]}' gives {value:.4g}, not {result}")
            continue
        ok.add(v)
    return ok, problems


def _judge(text: str, sources, docs: dict, allowed: tuple, short_ok: bool, calcs=None) -> str:
    """'' when the box can go on the slide, else why not. allowed: (Credit Wizard numbers, which count only when
    the box names Credit Wizard as a source; the bond's terms, which always count). calcs: the AI's own sums, each
    redone here; a result that checks out counts as supported."""
    if re.fullmatch(r"\s*\[[^\[\]]+\]\s*", str(text)) and not numbers_in(text):
        return ""                                      # "[what the team should put here]": no fact to check
    nums, found, problems = _check_sources(sources, docs)
    cw, terms = allowed
    pool_ = nums | terms | (cw if _cw_only(sources) else set())
    worked, calc_problems = _check_calcs(calcs, pool_)
    pool_ |= worked
    if calc_problems:                                  # a sum the AI got wrong: the box is not to be trusted
        return calc_problems[0]
    stated = numbers_in(text)
    bad = [v for v, dec in stated if not supported(v, dec, pool_)]
    if bad:
        shown = ", ".join(f"{v:g}" for v in bad[:3])
        return f"{shown} not in its quotes or the Credit Wizard results" + (f"; {problems[0]}" if problems else "")
    if problems and not found:
        return problems[0]
    has_fact = bool(stated) or len(str(text).split()) > LABEL_WORDS   # a caption with no figure needs no quote
    if has_fact and not short_ok and not found and not (_cw_only(sources) and not problems):
        return "no quote given"
    return ""


LABEL_WORDS = 16
SENTENCE = re.compile(r"(?<=[.;])\s+(?=[A-Z])|\s*\n+\s*")


def _trimmed(text: str, why: str, judge) -> tuple:
    """When a figure in the box is not supported, drop only the sentences (or bullet lines) that state it and keep
    the rest if what is left checks out: (kept text, [dropped sentences]) or ("", []) when nothing can be kept."""
    if "not in its quotes" not in why:
        return "", []
    parts = [p for p in SENTENCE.split(text) if p and p.strip()]
    if len(parts) < 2:
        return "", []
    keep, drop = [], []
    for p in parts:
        (drop if judge(p) else keep).append(p)
    if not keep or not drop:
        return "", []
    joined = "\n".join(keep) if "\n" in text else " ".join(keep)
    return (joined, drop) if not judge(joined) else ("", [])


def _cw_only(sources) -> bool:
    return isinstance(sources, list) and any(isinstance(s, dict) and is_cw(s.get("document")) for s in sources)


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
    line = data.get("storyline")
    if isinstance(line, dict):
        _read_story(w, line, by_name, allowed)
    for h in data.get("headlines") or []:
        if not isinstance(h, dict):
            continue
        title, text = str(h.get("slide") or "").strip(), " ".join(str(h.get("text") or "").split())
        if not title or not text:
            continue
        if len(text) > max(HEADLINE_LIMIT.values()) * 1.25:
            w.left_out.append((HEADLINE_KEY, f"{title}: {text}", "too long for a headline"))
            continue
        why = _judge(text, h.get("sources"), by_name, allowed, short_ok=True, calcs=h.get("calcs"))
        if why:
            w.left_out.append((HEADLINE_KEY, f"{title}: {text}", why))
        else:
            w.texts[HEADLINE + title] = text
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
            def judge(x, t=t, s=s):
                return _judge(x, t.get("sources"), by_name, allowed, short_ok=s.kind == "title", calcs=t.get("calcs"))
            why = judge(text)
            if why and s.kind == "text":
                kept, dropped = _trimmed(text, why, judge)
                if kept:
                    for d in dropped:
                        w.left_out.append((s.slide, d, judge(d) + "; the rest of the box is kept"))
                    text, why = kept, ""
            if why:
                w.left_out.append((s.slide, text, why))
            else:
                w.texts[sid] = text
                _keep_sources(w, s.slide, t.get("sources"), by_name)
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
                             and not numbers_in(text), calcs=row.get("calcs"))
                if why:
                    w.left_out.append((key or mine[next(iter(cells))].slide, f"row {r}: {text}", why))
                else:
                    w.texts.update(cells)
                    _keep_sources(w, mine[next(iter(cells))].slide, row.get("sources"), by_name)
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
            title = str(ch.get("title") or "").strip()[:CHART_TITLE_LIMIT]
            text = " ".join(f"{v:g}" for vals in series.values() for v in vals if v is not None)
            why = _judge((title + " " + text).strip(), ch.get("sources"), by_name, allowed, short_ok=False,
                         calcs=ch.get("calcs"))
            if why:
                w.left_out.append((key, f"chart: {', '.join(series)}", why))
            else:
                w.texts[str(ch["id"])] = {"categories": cats, "series": series, **({"title": title} if title else {})}
                _keep_sources(w, mine[str(ch["id"])].slide, ch.get("sources"), by_name)
    if unknown:
        w.problems.append(f"{unknown} box{'es' if unknown != 1 else ''} not on the list (wrong id), left out.")
    return w


def _keep_sources(w: Writing, slide: str, sources, docs: dict) -> None:
    """Note where an accepted box's facts come from (the page its quote is really on), for the slide's source line."""
    have = w.sources.setdefault(slide, [])
    for src in sources if isinstance(sources, list) else []:
        if not isinstance(src, dict):
            continue
        name = str(src.get("document") or "").strip()
        if is_cw(name):
            item = (CW_DOC, None)
        else:
            d = _doc(name, docs)
            if d is None:
                continue
            try:
                page = int(src.get("page"))
            except (TypeError, ValueError):
                page = None
            res, on = D.check_citation(str(src.get("quote") or ""), page, d)
            if res not in (D.FOUND, D.OTHER_PAGE):
                continue
            item = (d.name, on[0] if res == D.OTHER_PAGE and on else page)
        if item not in have:
            have.append(item)


def sources_of(writings: list) -> dict:
    """{slide key: [(document, page)]} from every checked part."""
    out = {}
    for w in writings:
        for k, items in (getattr(w, "sources", None) or {}).items():
            have = out.setdefault(k, [])
            have.extend(x for x in items if x not in have)
    return out


def source_line(items: list, limit: int = 170) -> str:
    """'Sources: XPO 10-K FY2025, pp. 45, 52; Credit Wizard.' Pages grouped by document, in the order first cited.
    Too long for a slide: the documents only (the pages are in the notes)."""
    by, order = {}, []
    for name, page in items:
        if name not in by:
            by[name], order = [], order + [name]
        if page and page not in by[name]:
            by[name].append(page)
    short = lambda n: re.sub(r"\s*\((?:SEC EDGAR|pasted)\)|\.pdf$", "", n, flags=re.I)     # noqa: E731
    def one(n):                                                                         # noqa: E306
        ps = sorted(by[n])
        return short(n) + (f", p. {ps[0]}" if len(ps) == 1 else f", pp. {', '.join(map(str, ps))}" if ps else "")
    line = "Sources: " + "; ".join(one(n) for n in order) + "."
    if len(line) > limit:
        line = "Sources: " + "; ".join(short(n) for n in order) + " (pages in the notes)."
    return line if order else ""


def _float(v) -> Optional[float]:
    try:
        return float(str(v).replace(",", "").replace("$", "").replace("%", ""))
    except ValueError:
        return None


def _bullets(v) -> list:
    """A list of bullets from the AI's JSON: strings (or {"text": ...}), cleaned of spacing and leading dashes."""
    if isinstance(v, str):
        v = [v]
    out = []
    for b in v if isinstance(v, list) else []:
        t = b.get("text") if isinstance(b, dict) else b
        t = " ".join(str(t or "").split()).lstrip("-•* ").strip()
        if t:
            out.append(t)
    return out


def _read_story(w: Writing, line: dict, by_name: dict, allowed: tuple) -> None:
    """The storyline of part 1: what drives the credit, the bullets for each position and what would change the call,
    each checked against the storyline's sources and calcs. A bullet that does not check out is kept (the team edits
    it) and listed in story_problems. Replies written before version 3 carry one paragraph ("story") instead."""
    srcs, calcs = line.get("sources"), line.get("calcs")

    def judge(where: str, text: str) -> None:
        why = _judge(text, srcs, by_name, allowed, short_ok=False, calcs=calcs)
        if why:
            w.story_problems.append(f"{where}: {why}")
    w.driver = " ".join(str(line.get("driver") or "").split())
    if w.driver:
        judge("What drives this credit", w.driver)
    raw = line.get("cases") if isinstance(line.get("cases"), dict) else {}
    named = {str(k).strip().lower(): v for k, v in raw.items()}
    for call in CALLS:
        got = _bullets(named.get(call.lower()))[:CASE_MOST]
        if got:
            w.cases[call] = got
            for i, b in enumerate(got, 1):
                judge(f"{call}, bullet {i}", b)
    w.would_change = _bullets(line.get("would_change"))[:CASE_MOST]
    for i, b in enumerate(w.would_change, 1):
        judge(f"What would change the call, bullet {i}", b)
    if str(line.get("story") or "").strip():
        w.story = " ".join(str(line["story"]).split())
        w.story_problem = _judge(w.story, srcs, by_name, allowed, short_ok=False, calcs=calcs)


@dataclass
class Story:
    """The bond's story from part 1: bullets for each position (or, from replies before version 3, one paragraph)."""
    driver: str = ""
    cases: dict = field(default_factory=dict)          # {"Buy" / "Hold" / "Sell": [bullets]}
    would_change: list = field(default_factory=list)
    paragraph: str = ""
    problems: list = field(default_factory=list)       # what did not check out, bullet by bullet

    def __bool__(self) -> bool:
        return bool(self.driver or self.cases or self.would_change or self.paragraph)


def story_of(writings: list) -> Story:
    """The bond's story from the checked parts (part 1 has it); empty when no part carries one."""
    for w in writings:
        if w.driver or w.cases or w.would_change:
            return Story(w.driver, dict(w.cases), list(w.would_change), "", list(w.story_problems))
        if w.story:
            return Story(paragraph=w.story, problems=[w.story_problem] if w.story_problem else [])
    return Story()


def story_notes(driver: str, cases: dict, would_change: list, call: str = "", paragraph: str = "") -> str:
    """The story as it goes in the speaker notes. With the team's call, only the case for that call (and what would
    change it); with none, the case for each position."""
    if paragraph and not (driver or cases or would_change):
        return paragraph
    out = [f"What drives this credit: {driver}"] if driver else []
    for c in ([call] if call in CALLS and cases.get(call) else [c for c in CALLS if cases.get(c)]):
        mine = " (the team's call)" if c == call else ""
        out.append(f"The case for {c}{mine}:\n"
                   + "\n".join(f"- {b}" for b in cases[c]))
    if would_change:
        out.append("What would change the call:\n" + "\n".join(f"- {b}" for b in would_change))
    return "\n\n".join(out)


def combine(writings: list) -> tuple:
    """(texts, extra) for deck_full.build from the checked parts: extra = {slide key: [what to check]}."""
    texts, extra = {}, {}
    for w in writings:
        texts.update(w.texts)
        for k, notes in w.verify.items():
            extra.setdefault(k, []).extend(f"The AI says: {n}" for n in notes)
        for k, text, why in w.left_out:
            short = text if len(text) <= 160 else text[:157] + "..."
            extra.setdefault(k, []).append(f"Left out ({why}): \"{short}\"")
    return texts, extra


def allowed_numbers(secs: list, facts: dict, lessons=()) -> tuple:
    """(every number in the Credit Wizard results and the default history's lessons, every number in the bond's
    terms)."""
    return pool([cw_results(secs, facts, lessons)]), pool(list(facts.values()))
