"""The credit story (Milestone 13), by the free copy-and-paste route: the user's own AI chat writes it.

The app makes one file: the instructions, the Credit Wizard results and the useful pages of the company's documents.
The AI replies in two parts (JSON):
  part 1: the investment story (what drives the credit, the story in bullets, the three numbers that matter most),
          the recent events, the biggest risks and the case for BUY;
  part 2: the cases for HOLD and SELL.
Each case has several stories (separate lines of argument), each with bullets tagged by topic (ratios, end markets,
concentration, acquisitions, management incentives...), the drawbacks of taking that side and what would change it.

Every bullet carries its own sources (document, page, quote word for word) and any sums it worked out, and is
checked the way the slides are (engine/deck_writer._judge): the quote must be on the page, every number must be in
its quotes, in the Credit Wizard results or the result of a sum the app redoes. A bullet that fails is kept and
marked, so the team can check it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

from . import deck_writer as W

PROMPT_VERSION = 1
CALLS = W.CALLS                                         # ("Buy", "Hold", "Sell")
N_PARTS = 2
PART_CALLS = {1: ("Buy",), 2: ("Hold", "Sell")}
COVENANT_DOCS = ("indenture", "term_loan", "revolver")  # their terms are in the Credit Wizard results already
MOST = {"summary": 5, "key_numbers": 3, "stories": 4, "points": 7, "drawbacks": 5, "would_change": 3,
        "risks": 6, "events": 8}

# The topics a bullet can carry (the colour group is for the app's tags).
TOPICS = {
    "Ratios": "numbers", "Leverage": "numbers", "Free cash flow": "numbers", "Margins": "numbers",
    "Liquidity": "numbers", "Revenue": "business", "End markets": "business", "Concentration": "business",
    "Diversification": "business", "Industry growth": "industry", "Competitive advantage": "industry",
    "Pricing": "industry", "Cycle": "industry", "Advancements": "business", "Acquisitions": "events",
    "Asset sales": "events", "Recent event": "events", "Management incentives": "people",
    "Capital allocation": "people", "Management": "people", "Covenants": "bond", "Ranking and recovery": "bond",
    "Maturities and refinancing": "bond", "Ratings": "bond", "Valuation": "bond", "Regulation": "industry",
}
LIKELIHOOD = ("Low", "Medium", "High")

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI: THE CREDIT STORY FOR {company}, {bond}

You are a senior high yield credit analyst writing the credit story for CREDIT, Virginia Tech's student-managed high
yield bond fund. The team will read it before deciding whether to BUY, HOLD or SELL this bond, then turn it into a
pitch deck. Take your time: accuracy matters more than speed. Read the Credit Wizard results (section 1) and the
documents (section 2) in full before writing anything.

Every point is about one question: does this bond get paid back, and does its price pay enough for the risk? Revenue,
end markets or technology matter only through what they do to cash flow, leverage, liquidity, ranking and recovery,
or the bond's price. Say that link in the bullet.

WHAT TO WRITE
You reply in {n_parts} parts (one JSON object each, format at the end):
  Part 1: "story", "events", "risks" and the case for "Buy".
  Part 2: the cases for "Hold" and "Sell".

1. "story": the investment story.
   - "driver": ONE sentence (at most 40 words): what really drives this credit. Usually an event (a competitor's
     bankruptcy and the assets bought from it, an acquisition, a spin-off or sale, a refinancing, a buyout, a rating
     change), a cycle (freight, commodity prices, rates) or a turn in the balance sheet (deleveraging toward
     investment grade, debt-funded buybacks). Name it and what it did to EBITDA, free cash flow or leverage.
   - "summary": 3 to 5 bullets telling the story in order: where the company was, what changed, where leverage and
     cash flow are heading, and whether the bond's price reflects it.
   - "key_numbers": the 3 numbers that matter most for this credit, each {{"label", "value", "note"}} (e.g. net
     leverage, FCCR, liquidity), from the Credit Wizard results where they have it.

2. "events": recent events, newest first (up to 8): deals, asset sales, a competitor's failure, refinancings, rating
   changes, buyback or dividend decisions, management changes, guidance changes, lawsuits or regulation. Each:
   {{"when": "Aug 2026", "event": "what happened", "meaning": "what it means for bondholders, with a number"}}.
   Use the newest documents first (10-Qs, 8-Ks, earnings calls and presentations).

3. "risks": the biggest risks to this bond (4 to 6), worst first. Each: {{"risk": "short name", "impact": "what it
   does to the credit, with a number (EBITDA falls to..., leverage peaks at..., liquidity falls to...)",
   "likelihood": "Low" / "Medium" / "High", "why_likely": "one line", "mitigants": "what offsets it, if anything"}}.
   Name risks honestly: debt-funded or uncapped buybacks and dividends, a cyclical downturn in the company's end
   markets, secured debt that can be added ahead of this bond, a maturity wall, customer concentration, an asset sale
   whose money goes to shareholders, new competition, regulation. Use the Credit Wizard Downside case for the numbers
   where it applies.

4. The cases: "Buy", "Hold" and "Sell", each argued as its best advocate would, in equal depth, whatever you think.
   Never say which side you would pick: that is the team's call. Each case has:
   - "stories": 2 to 4 separate lines of argument. Each story: {{"title": a headline that makes a point, with a
     number where you can ("A rival's bankruptcy let it buy scarce terminals before demand recovered"), not a topic
     ("Acquisitions"); "summary": one sentence; "points": 3 to 6 bullets}}. Different stories, not one point
     reworded: e.g. for Buy, an event that strengthened the business, deleveraging toward investment grade, the bond
     priced wide of peers with the same leverage; for Sell, debt-funded buybacks, a cyclical downturn, secured debt
     ahead of us; for Hold, fairly priced for its risk, a catalyst still months away, call risk capping the upside.
   - each point: {{"topic": one of the topics below, "text": the argument (at most 45 words): a fact with its number
     and what it means for getting paid back or for the price}}. Use the topics that are part of THIS argument
     only: not every topic in every story.
   - "drawbacks": 3 to 5 bullets: what goes wrong if the team takes this side (the strongest points against it).
   - "would_change": 2 or 3 bullets: the facts that would make the team leave this side (a stop-loss: a downgrade,
     leverage above a level; a take-profit: an upgrade, the price reaching the call price).

TOPICS (use these words exactly): {topics}

SOURCES (the rule for every bullet, event and risk)
- Every item with a fact in it carries its own "sources": [{{"document": the document's name exactly as given,
  "page": the page number, "quote": copied WORD FOR WORD from that page and containing the numbers it supports}}].
  Keep quotes short (one sentence or one table line) but exact.
- For a Credit Wizard number, the source is {{"document": "Credit Wizard", "page": null, "quote": "the table and row
  it comes from"}}.
- You may work out a new number (a growth rate, a margin, a share of a total, a ratio such as debt / EBITDA) ONLY by
  showing the sum in the item's "calcs": [{{"result": "2.3x", "formula": "3292 / 1428"}}]. The formula uses plain
  numbers and + - * / ( ) only; every number in it must be in the item's quotes or the Credit Wizard results.
- Market data you do not have (the bond's price or spread, peers' numbers, ratings not in the pages) may be named
  only if a document or the Credit Wizard results give it. Never guess or invent. Leave a point out rather than
  write one you cannot source.
- The app checks every quote, number and calc. Items that fail are marked for the team to check.

HOW IT SHOULD READ (an example of the depth, about a made-up company; never copy its facts)
"title": "Selling the paper mills funds the 2027 maturity",
"summary": "The mill sale turns a refinancing risk into cash in hand.",
"points": [{{"topic": "Asset sales", "text": "**$410mm** from the two mills closes in Q1, more than the $380mm of
2027 notes, so the wall is covered before markets are needed."}},
           {{"topic": "Leverage", "text": "Net leverage falls from 4.1x to 3.4x as the notes are repaid; the mills
earned 9% margins against 14% for the rest, so EBITDA loses less than revenue."}},
           {{"topic": "Concentration", "text": "The top customer falls from 22% to 15% of revenue, as the mills
served it most."}}]
Bold is shown as "**words**": bold the one number that matters in a bullet, if any.

Before you send each part, check it: every number is in its quotes, the Credit Wizard results or a calc; every quote
is copied word for word from the page you name; every topic is from the list.

Reply to ONE part at a time, with ONE JSON object and nothing else:
Part 1:
{{"part": 1,
  "story": {{"driver": {{"text": "...", "sources": [], "calcs": []}},
            "summary": [{{"text": "...", "sources": [], "calcs": []}}],
            "key_numbers": [{{"label": "Net leverage", "value": "2.0x", "note": "...", "sources": [], "calcs": []}}]}},
  "events": [{{"when": "...", "event": "...", "meaning": "...", "sources": [], "calcs": []}}],
  "risks": [{{"risk": "...", "impact": "...", "likelihood": "Medium", "why_likely": "...", "mitigants": "...",
             "sources": [], "calcs": []}}],
  "cases": {{"Buy": {{"stories": [{{"title": "...", "summary": "...",
                                   "points": [{{"topic": "...", "text": "...", "sources": [], "calcs": []}}]}}],
                     "drawbacks": [{{"text": "...", "sources": [], "calcs": []}}],
                     "would_change": [{{"text": "...", "sources": [], "calcs": []}}]}}}}}}
Part 2: {{"part": 2, "cases": {{"Hold": {{...as Buy...}}, "Sell": {{...as Buy...}}}}}}
"""


def first_message() -> str:
    return ("Please follow the instructions at the top of the attached file. You are writing the credit story for a "
            "high yield bond: every point is about whether the bond gets paid back and whether its price pays enough "
            "for the risk. Take your time: accuracy matters more than speed. Read the Credit Wizard results and the "
            f"documents first. Reply with part 1 of {N_PARTS} only (the story, recent events, biggest risks and the "
            "case for Buy), as one JSON object.")


def next_message(part: int) -> str:
    return (f"Thank you. Now part {part} of {N_PARTS} (the cases for Hold and Sell), with the same care and depth as "
            "the case for Buy, as one JSON object only. Use the same figures as part 1. Check every number, quote and "
            "calc before you send it.")


# ------------------------------------------------------------------------------------------------ the file

def story_documents(docs: list) -> list:
    """The documents the AI reads for the story: everything but the covenant documents (their terms are in the
    Credit Wizard results), each once, newest 10-K first."""
    seen, out = set(), []
    for d in docs:
        if d is None or d.doc_type in COVENANT_DOCS or d.fingerprint in seen:
            continue
        seen.add(d.fingerprint)
        out.append(d)
    return W.pick_documents(out)


LESSONS_RULE = ("USE THE DEFAULT HISTORY: the last block of the results above is what the default history says about "
                "this bond (Risk, Mitigant or Context). Use it in the story: the risks take its risks, each case's "
                "arguments use its mitigants and risks where they apply (for example: \"an industry with few "
                "defaults, and none of the 5 closest defaults had our coverage\"). Cite it as \"Credit Wizard: "
                "Defaults tab\".")


def story_file(company: str, bond: str, docs: list, secs: list, facts: dict, events: str = "",
               lessons=()) -> str:
    """The whole file for the AI chat. lessons: the default history's lessons (the Defaults tab, Milestone 18): the
    story's risks and its BUY / HOLD / SELL cases use them, cited as "Credit Wizard: Defaults tab"."""
    body = [INSTRUCTIONS.format(company=company, bond=bond, n_parts=N_PARTS, topics=", ".join(TOPICS))]
    body.append("=" * 100 + "\n(1) THE CREDIT WIZARD RESULTS\n" + "=" * 100)
    body.append(W.cw_results(secs, facts, lessons))
    if W.lessons_text(lessons):
        body.append(LESSONS_RULE)
    if events.strip():
        body.append("=" * 100 + "\n(1b) WHAT HAPPENED IN THE LAST FIVE YEARS (a web search's list: leads to look for in "
                    "the documents, not facts. Quote a filing for anything you use)\n" + "=" * 100 + "\n" +
                    events.strip())
    body.append("=" * 100 + "\n(2) THE COMPANY'S DOCUMENTS\n" + "=" * 100)
    picked = story_documents(docs)
    newest = [d for d in picked if d.doc_type == "10k"][:1]
    for d in picked:
        pages = W.event_pages(d) if d.doc_type == "10k" and d not in newest else W.doc_pages(d)
        body.append(f'<document name="{d.name}" type="{d.type_label}" pages_included="{len(pages)} of '
                    f'{d.page_count}">')
        for n, what in pages.items():
            body.append(f'<page number="{n}"{f" section={json.dumps(what)}" if what else ""}>\n'
                        f'{d.page(n).text.strip()}\n</page>')
        body.append("</document>")
    return "\n\n".join(body) + "\n"


# ------------------------------------------------------------------------------------------------ the story

@dataclass
class Point:
    """One bullet: its words, topic, where it comes from and, if it did not check out, why."""
    text: str
    topic: str = ""
    sources: list = field(default_factory=list)        # [(document, page or None, quote)]
    problem: str = ""


@dataclass
class Story:
    title: str
    summary: str = ""
    points: list = field(default_factory=list)          # [Point]


@dataclass
class Case:
    stories: list = field(default_factory=list)         # [Story]
    drawbacks: list = field(default_factory=list)       # [Point]
    would_change: list = field(default_factory=list)    # [Point]

    def __bool__(self) -> bool:
        return bool(self.stories or self.drawbacks or self.would_change)


@dataclass
class Risk:
    risk: str
    impact: Point
    likelihood: str = ""
    why_likely: str = ""
    mitigants: str = ""


@dataclass
class Event:
    when: str
    event: Point
    meaning: str = ""


@dataclass
class KeyNumber:
    label: str
    value: str
    note: str = ""
    problem: str = ""
    sources: list = field(default_factory=list)


@dataclass
class CreditStory:
    driver: Optional[Point] = None
    summary: list = field(default_factory=list)         # [Point]
    key_numbers: list = field(default_factory=list)     # [KeyNumber]
    events: list = field(default_factory=list)          # [Event]
    risks: list = field(default_factory=list)           # [Risk]
    cases: dict = field(default_factory=dict)           # {"Buy" / "Hold" / "Sell": Case}
    parts: tuple = ()                                   # the parts read

    def __bool__(self) -> bool:
        return bool(self.driver or self.summary or self.cases or self.risks or self.events)

    def points(self) -> list:
        """Every bullet, with where it sits: [(where, Point)]."""
        out = ([("What drives this credit", self.driver)] if self.driver else [])
        out += [(f"The story, bullet {i}", p) for i, p in enumerate(self.summary, 1)]
        out += [(f"Recent event: {e.when}", e.event) for e in self.events]
        out += [(f"Risk: {r.risk}", r.impact) for r in self.risks]
        for call, c in self.cases.items():
            for s in c.stories:
                out += [(f"{call}: {s.title}", p) for p in s.points]
            out += [(f"{call}: drawback", p) for p in c.drawbacks]
            out += [(f"{call}: what would change it", p) for p in c.would_change]
        return out

    def problems(self) -> list:
        out = [(w, p.text, p.problem) for w, p in self.points() if p.problem]
        out += [(f"Key number: {k.label}", k.value, k.problem) for k in self.key_numbers if k.problem]
        return out


class ReplyError(W.ReplyError):
    pass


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
    if not isinstance(data, dict) or not any(k in data for k in ("story", "cases", "risks", "events")):
        raise ReplyError(['The reply has no "story" or "cases": it does not look like an answer to these '
                          'instructions.'])
    return data


def _words(v) -> str:
    return " ".join(str(v or "").split())


def _sources(raw) -> list:
    out = []
    for s in raw if isinstance(raw, list) else []:
        if isinstance(s, dict):
            page = s.get("page")
            try:
                page = int(page) if page not in (None, "") else None
            except (TypeError, ValueError):
                page = None
            out.append((_words(s.get("document")), page, _words(s.get("quote"))))
    return out


def _topic(v) -> str:
    t = _words(v)
    if not t:
        return ""
    for k in TOPICS:
        if k.lower() == t.lower():
            return k
    for k in TOPICS:                                     # "ratio" -> Ratios, "acquisition" -> Acquisitions
        if k.lower().startswith(t.lower()[:5]):
            return k
    return t[:30]


class _Checker:
    def __init__(self, docs: list, allowed: tuple):
        self.by_name = {d.name: d for d in docs}
        self.allowed = allowed

    def point(self, raw, text_key: str = "text", extra: str = "", short_ok: bool = False) -> Optional[Point]:
        if isinstance(raw, str):
            raw = {"text": raw}
        if not isinstance(raw, dict):
            return None
        text = _words(raw.get(text_key))
        if not text:
            return None
        whole = f"{text} {extra}".strip()
        why = W._judge(whole, raw.get("sources"), self.by_name, self.allowed, short_ok=short_ok, calcs=raw.get("calcs"))
        return Point(text, _topic(raw.get("topic")), _sources(raw.get("sources")), why)

    def points(self, raw, most: int, short_ok: bool = False) -> list:
        out = []
        for x in raw if isinstance(raw, list) else []:
            p = self.point(x, short_ok=short_ok)
            if p:
                out.append(p)
        return out[:most]


def read_part(reply: str, docs: list, allowed: tuple) -> CreditStory:
    """One pasted part, checked. allowed: deck_writer.allowed_numbers(secs, facts)."""
    data = _json(reply)
    try:
        part = int(data.get("part") or 0)
    except (TypeError, ValueError):
        part = 0
    ck = _Checker(docs, allowed)
    out = CreditStory(parts=(part,) if part else ())
    s = data.get("story") if isinstance(data.get("story"), dict) else {}
    if s:
        out.driver = ck.point(s.get("driver"))
        out.summary = ck.points(s.get("summary"), MOST["summary"])
        for k in (s.get("key_numbers") or [])[:MOST["key_numbers"]]:
            if not isinstance(k, dict) or not _words(k.get("value")):
                continue
            label, value, note = _words(k.get("label")), _words(k.get("value")), _words(k.get("note"))
            why = W._judge(f"{value} {note}", k.get("sources"), ck.by_name, allowed, short_ok=True,
                           calcs=k.get("calcs"))
            out.key_numbers.append(KeyNumber(label, value, note, why, _sources(k.get("sources"))))
    for e in (data.get("events") or [])[:MOST["events"]]:
        if isinstance(e, dict):
            p = ck.point(e, "event", _words(e.get("meaning")))
            if p:
                out.events.append(Event(_words(e.get("when")), p, _words(e.get("meaning"))))
    for r in (data.get("risks") or [])[:MOST["risks"]]:
        if isinstance(r, dict) and _words(r.get("risk")):
            p = ck.point(r, "impact", _words(r.get("mitigants"))) or Point("")
            lk = next((x for x in LIKELIHOOD if x.lower() == _words(r.get("likelihood")).lower()), "")
            out.risks.append(Risk(_words(r.get("risk")), p, lk, _words(r.get("why_likely")),
                                  _words(r.get("mitigants"))))
    cases = data.get("cases") if isinstance(data.get("cases"), dict) else {}
    named = {str(k).strip().lower(): v for k, v in cases.items()}
    for call in CALLS:
        c = named.get(call.lower())
        if not isinstance(c, dict):
            continue
        case = Case()
        for st_ in (c.get("stories") or [])[:MOST["stories"]]:
            if not isinstance(st_, dict) or not _words(st_.get("title")):
                continue
            case.stories.append(Story(_words(st_.get("title")), _words(st_.get("summary")),
                                      ck.points(st_.get("points"), MOST["points"])))
        case.drawbacks = ck.points(c.get("drawbacks"), MOST["drawbacks"])
        case.would_change = ck.points(c.get("would_change"), MOST["would_change"], short_ok=True)  # what may happen
        if case:
            out.cases[call] = case
    if not out:
        raise ReplyError(["The reply has no story, events, risks or cases in it."])
    return out


def combine(parts: list) -> CreditStory:
    """The parts read so far, as one story (a later part fills what an earlier one left out)."""
    out = CreditStory()
    for p in parts:
        out.driver = out.driver or p.driver
        out.summary = out.summary or p.summary
        out.key_numbers = out.key_numbers or p.key_numbers
        out.events = out.events or p.events
        out.risks = out.risks or p.risks
        for call, c in p.cases.items():
            out.cases.setdefault(call, c)
        out.parts += p.parts
    return out


# ------------------------------------------------------------------------------------------------ for the deck

def plain(text: str) -> str:
    return text.replace("**", "")


def deck_story(story: CreditStory, edits: Optional[dict] = None) -> W.Story:
    """The story as the deck uses it (speaker notes): the driver, a few bullets for each call (the stories'
    headlines and their strongest points) and what would change the call. edits: the team's own wording from the
    tab's Edit switch ({"driver": str, call: [bullets], "would_change": [bullets]}), which wins."""
    edits = edits or {}
    driver = edits.get("driver") or (plain(story.driver.text) if story.driver else "")
    cases = {}
    for call in CALLS:
        if edits.get(call):
            cases[call] = list(edits[call])
            continue
        c = story.cases.get(call)
        if not c:
            continue
        cases[call] = [plain(f"{s.title}: " + (s.points[0].text if s.points else s.summary)).rstrip(": ")
                       for s in c.stories]
    change = edits.get("would_change") or [plain(p.text) for c in story.cases.values() for p in c.would_change][:3]
    return W.Story(driver, cases, change, "", [f"{w}: {why}" for w, _, why in story.problems()])


def storylines(story: CreditStory, call: str) -> list:
    """The storylines the deck can lead with for a call: the titles of that call's stories."""
    c = (story.cases or {}).get(call) if story else None
    return [s.title for s in c.stories if s.title] if c else []


def writer_text(story: CreditStory, call: str = "", lead: str = "") -> str:
    """The story for the deck's writing file: the slides follow it, led by the storyline picked for the call."""
    lines = ["THE TEAM'S CREDIT STORY (already written and checked: the executive summary, thesis, risks and key event "
             "slides must agree with it, use its figures and name the same driver and risks)"]
    case = (story.cases or {}).get(call)
    pick = next((s for s in case.stories if s.title == lead), None) if case and lead else None
    if pick:
        lines.append(f"THE STORYLINE THE DECK LEADS WITH (the team's {call.upper()} call): {plain(pick.title)}"
                     + (f". {plain(pick.summary)}" if pick.summary else "")
                     + "".join(f"\n  - {plain(p.text)}" for p in pick.points)
                     + "\nOpen the executive summary and the investment thesis with it; the other storylines "
                       "support it.")
    if story.driver:
        lines.append(f"What drives this credit: {plain(story.driver.text)}")
    lines += [f"- {plain(p.text)}" for p in story.summary]
    if story.risks:
        lines.append("Biggest risks: " + "; ".join(f"{r.risk} ({plain(r.impact.text)})" for r in story.risks))
    for call in CALLS:
        c = story.cases.get(call)
        if c:
            lines.append(f"The case for {call}: " + "; ".join(plain(s.title) for s in c.stories))
    return "\n".join(lines)


def from_deck(old: W.Story) -> CreditStory:
    """A story written in the deck's part 1 (before this tab existed), shown in the tab."""
    out = CreditStory()
    if old.driver:
        out.driver = Point(old.driver)
    elif old.paragraph:
        out.driver = Point(old.paragraph)
    for call, bs in (old.cases or {}).items():
        out.cases[call] = Case([Story(f"The case for {call}", "", [Point(b) for b in bs])])
    if old.would_change and out.cases:
        next(iter(out.cases.values())).would_change = [Point(b) for b in old.would_change]
    return out
