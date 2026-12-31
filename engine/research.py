"""The research behind the four-number builds (engine/deep_build.py, engine/playbooks.py).

    releases(cik, years, ...)            the year-end earnings releases (8-K, exhibits 99) of these fiscal years, from SEC
    wanted(history, analysis)            the large lines, and which of their four numbers are still missing
    research_file(history, wanted, docs) the file for the user's own AI chat: the releases' pages, what to find for this industry
    verify(answer, docs)                 its reply, with every quote from a filing looked up on its page
    merge(first, second)                 a second reply, asked only for what was missing
    attach(answer, history)              the numbers onto the history; what was left out and why
    unused(history, analysis)            the numbers that do not fit the reported revenue

A number from a filing is "Reported" only when its quote is on that page and holds the number. One from the web is labelled so.
"""
from __future__ import annotations

import datetime as dt
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import playbooks, segment_build as B, segments as S, web_drivers as W
from .deep_build import Driver

ROUNDS = 2                       # how often the AI is asked: once for everything, once for what is missing
LINES = 6                        # the largest lines asked for
PER_RELEASE, PER_EXTRA, PER_10K = 60_000, 16_000, 24_000      # characters of each release, supplement and 10-K in the file
WORDS = {"size": "how big it is", "busy": "how busy it is", "charge": "what it charges", "lift": "what lifts or lowers the price"}

MESSAGE = ("Turn on web search and use it for this. I have attached a file that starts with instructions for you. Follow them: read the "
           "whole file first, then search the web for what it does not give, then reply with the JSON object only, in one ```json code "
           "block. No other text.")

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are helping a student credit fund rebuild a company's revenue from the numbers that really make it, the way an analyst of its
industry does: volume (how big it is x how busy it is) times price (what it charges x what lifts or lowers that price). LINES lists
the lines of revenue and which numbers to find for each; below them is what the four numbers usually are in that industry. Reply with one JSON object only, in one
```json code block.

Work in this order:
1. Read every page of DOCUMENTS below: the company's own year-end earnings releases and 10-K pages. Look hardest at the tables of
   operating statistics, the revenue bridges (volume, price, mix, fuel, currency, acquisitions) and the segment paragraphs.
2. For what is still missing, search the web: this company's earnings calls (the answers to questions too), investor presentations,
   fact sheets, annual reports and older earnings releases. Run at least five different searches for each line. Never use a forecast,
   a competitor's number or the whole industry's number.
3. Check yourself before you answer. For each line and each year, multiply the growth of your numbers together and compare it with the
   growth of the revenue shown. If they are more than 10 points apart, one number covers something else (another segment, another
   definition, before or after fuel): find which, and correct it or leave it out.

The four slots:
- "size": how much there is to sell with. A count: trucks, beds, stores, fleet, communities, customers, capacity.
- "busy": how hard it works. Either for each unit of size (miles per truck, occupancy, utilization), or the whole volume sold (tons,
  units, treatments), or the volume growth in %.
- "charge": the price itself: $ per unit, or the price change in %. Without surcharges and mix when the company gives it that way.
- "lift": what comes on top or off: fuel surcharge as % of revenue, incentives as % of the price, a second price, the mix change in %.

"style" says what the number is:
- "level": the number as printed, for each unit of size when the slot is busy (21,428 trucks; 88 % occupancy; $409.56).
- "total": only for busy: the whole volume sold, so the size is already in it (28.7 million treatments, 3.1 million tons).
- "change": its growth in % that year, a decrease negative (fleet 11 %; volume -2.0 %; price 3.5 %).
- "share": only for lift: % of revenue that comes on top (fuel surcharge 13.8 % of revenue).
- "off": only for lift: % taken off the price (incentives 6.2 % of the price).
- "add": only for lift: a second price on top of the first, in the same unit (onboard revenue per passenger day).

Rules:
- One item for each slot of each line, the one that describes the whole line best. No slot twice for the same line and years.
- Never give the same thing twice: revenue per truck already holds the miles and the price; dollar utilization holds the rate; revenue
  per customer holds every product sold. Organic growth is volume and price together: it is neither.
- The same definition in every year. When a later release restates a number, use the later one for every year it gives.
- Every fiscal year in FISCAL YEARS you can find, full years only. At least the last three are needed; the newest matters most.
- Never estimate, work out or remember a number. Copy it as printed.
- Every year needs a source: from DOCUMENTS, "document" and "page" exactly as marked below; from the web, "title" and "url". Both need
  "quote": word for word, holding the number (for a table, copy the row with its label and all its numbers).
- When the numbers are published only for the whole segment, leave "of" empty.
- When a number covers a little more or less than the line, say so in "covers". When it covers only a small part of it, leave it out.
- "industry": for each line, the key from INDUSTRIES that really fits it, if the one named under it does not.
- "not_found": each slot you could not find, and where you looked.

{
  "company": "the company",
  "industry": [{"segment": "as written in LINES", "of": "", "key": "truckload"}],
  "items": [
    {"segment": "as written in LINES", "of": "the line as written, or empty for the whole segment", "slot": "size", "style": "level",
     "item": "Average trucks", "unit": "trucks", "covers": "",
     "values": {"2025": 21428, "2024": 22384},
     "sources": [{"year": 2025, "document": "as marked", "page": 11, "quote": "word for word"},
                 {"year": 2024, "title": "the page's title", "url": "https://...", "quote": "word for word"}]}],
  "not_found": ["Truckload, lift: no surcharge given; looked in ..."]
}
"""


# ------------------------------------------------------------------------------------------------ the releases

def release_filings(fs: list, years: int = 4) -> list:
    """[(fiscal year end, results 8-K)]: the last results 8-K (item 2.02) filed after each year's end and no later than a few days after
    its 10-K."""
    out = []
    tenks = [f for f in fs if f.form.startswith("10-K") and not f.form.endswith("/A") and getattr(f, "period", "")]
    for k in tenks[:years]:
        end, last = dt.date.fromisoformat(k.period[:10]), dt.date.fromisoformat(k.filed[:10]) + dt.timedelta(days=5)
        near = [f for f in fs if f.form.startswith("8-K") and "2.02" in (f.items or "") and
                end + dt.timedelta(days=12) <= dt.date.fromisoformat(f.filed[:10]) <= last]
        if near:
            out.append((k.period[:10], max(near, key=lambda f: f.filed)))
    return out


def releases(cik, company: str = "", years: int = 4, cache: Optional[Path] = None, download: Optional[Callable] = None) -> tuple:
    """([documents], [notes]). The release and the supplement filed with it (exhibits 99.1 and 99.2)."""
    from . import documents as D, sec_filings as F
    cache, docs, notes = cache or F.CACHE, [], []
    since = (dt.date.today() - dt.timedelta(days=366 * (years + 1))).isoformat()
    fs = F.filings(cik, forms=("8-K", "8-K/A", "10-K", "10-K405"), since=since, cache=cache, download=download)
    got = release_filings(fs, years)
    if not got:
        return [], ["SEC lists no year-end earnings releases for the company."]

    def one(x) -> list:
        (end, f), out = x, []
        for n, name in enumerate(F._exhibits_all(int(cik), f, cache, download)[:2]):
            try:
                doc = F._exhibit_doc(int(cik), f, name, "earnings", cache, download)
            except (F.SecError, D.DocumentError):
                out.append(f"The earnings release filed {f.filed} could not be read.")
                continue
            if len(doc.empty_pages) < doc.page_count:
                doc.name = f"{'Earnings release' if n == 0 else 'Earnings supplement'} for the year ended {end}, filed {f.filed}"
                out.append(doc)
        return out
    with ThreadPoolExecutor(2) as pool:                      # two at a time: SEC asks for no more than ten requests a second
        for x in [x for found in pool.map(one, got) for x in found]:
            (notes if isinstance(x, str) else docs).append(x)
    return docs, notes


# ------------------------------------------------------------------------------------------------ what is missing

@dataclass
class Want:
    segment: str
    piece: str                   # "" = the whole segment
    share: float                 # of the company's revenue
    missing: list                # slots
    known: list                  # what the 10-Ks and the research already give, in words
    large: bool                  # in a segment of 30% of the company or more


def _line(h, seg: str, piece: str):
    return next((x for x in h.lines if S._key(x.segment) == S._key(seg) and (
        (piece and x.kind == "revenue_part" and B._piece_name(x) == piece) or (not piece and x.kind == "revenue"))), None)


def wanted(h, a) -> list:
    """The lines to research, largest first: the whole of each segment of 30% or more, and every line of 10% or more."""
    from . import deep_build as D
    now, out = a.actual[-1], []
    whole = a.total.get(now) or sum(s.revenue.get(now) or 0 for s in a.segments)
    if not whole:
        return []

    def add(seg, piece, share, pc, large):
        got = D._pick(h, seg, piece)
        used = {id(x) for x in pc["four"].used} if pc is not None and pc.get("four") else {id(x) for x in got.values()}
        got = {k: x for k, x in got.items() if now in x.values and id(x) in used}         # one that did not fit is asked for again
        known = [f"{x.item} ({k})" for k, x in got.items()]
        have = set(got)
        for key, slot in (("v", "busy"), ("p", "charge")):
            said = D._said(pc, key) if pc is not None and not pc.get("four") else None
            if said and slot not in have:
                have.add(slot)
                known.append(f"{said[0]} ({slot})")
        for x in (pc or {}).get("given") or []:
            if x[0] not in have:
                have.add(x[0])
                known.append(f"{x[1]} ({x[0]})")
        out.append(Want(seg, piece, share, [s for s in playbooks.SLOTS if s not in have], known, large))
    for s in a.segments:
        mine = (s.revenue.get(now) or 0) / whole
        large = mine >= D.LARGE
        pieces = [pc for pc in s.plan.get("pieces") or [] if pc["type"] != "between" and not pc["name"].endswith(B.EVENTS)]
        if any(pc.get("sp") is not None for pc in pieces):       # the 10-K gives volume, weight, price and surcharge already
            continue
        if large and len(pieces) > 1 and not s.plan.get("own"):   # (the company's own lines take only their own numbers)
            add(s.name, "", mine, None, True)
        for pc in pieces:
            ln = pc.get("rev") or pc["line"]
            v = (ln.values.get(now) or 0) / whole
            if v < W.BIG and not (large and len(pieces) == 1):
                continue
            add(s.name, "" if pc["name"] == s.name or ln.kind == "revenue" else pc["name"], v, pc, large)
    out = [w for w in out if w.missing]
    return sorted(out, key=lambda w: (not w.large, -w.share))[:LINES]


# ------------------------------------------------------------------------------------------------ the file

TABLES = re.compile(r"operating statistics|key (?:operating )?(?:statistics|metrics)|operating (?:data|metrics|highlights)|supplemental|"
                    r"volume|price|organic|average|per (?:unit|day|ton|mile|customer)|utili[sz]ation|occupancy", re.I)


def pages_for(doc, books: list, names: list, most: int) -> list:
    """The numbers of the pages that say the most about these industries, in the document's order, up to `most` characters."""
    pats = [playbooks.words(b) for b in books]

    def score(p):
        text = re.sub(r"\s+", " ", p.text)
        kinds = sum(len({m.group(0).lower() for m in pat.finditer(text)}) for pat in pats)
        return 3 * kinds + min(10, len(TABLES.findall(text))) + sum(n.lower() in text.lower() for n in names) + min(6, len(re.findall(r"\d", text)) / 100)
    ranked = sorted((p for p in doc.pages if not p.empty), key=lambda p: -score(p))
    keep, size = [], 0
    for p in ranked:
        if score(p) < 4 or size + len(p.text) > most:
            continue
        keep.append(p.number)
        size += len(p.text)
    return sorted(keep)


def _row(h, w: Want) -> str:
    ln, b = _line(h, w.segment, w.piece), playbooks.book_for(h, w.segment, w.piece)
    rev = "; ".join(f"{y}: {ln.values[y]:,.0f}" for y in sorted(ln.values, reverse=True)[:5]) if ln else ""
    about = next((t for k, t in (h.descriptions or {}).items() if S._key(k) == S._key(w.segment)), "")
    out = [f'- segment "{w.segment}", line "{w.piece}" ({w.share * 100:.0f}% of revenue). Revenue ({h.units}): {rev}.' + (f" {about}" if about else ""),
           f"  Industry: {b.key}. Find: {', '.join(w.missing)}."]
    if w.known:
        out.append("  Already have: " + "; ".join(w.known) + ". Leave these out, and choose numbers that go with them.")
    return "\n".join(out)


def _notes(b) -> str:
    return "\n".join([f"- {b.key} ({b.name}):", *(f"    {s}: {b.slot(s)}" for s in playbooks.SLOTS), f"    usual mistake: {b.trap}"])


def research_file(h, want: list, docs: list, tenks: list = (), before: str = "") -> str:
    """docs: the earnings releases; tenks: the 10-Ks. before: what the last reply gave that could not be used."""
    last = h.years[-1]
    books = list({playbooks.book_for(h, w.segment, w.piece).key: playbooks.book_for(h, w.segment, w.piece) for w in want}.values())
    names = [w.piece or w.segment for w in want]
    body = ""
    for d, most in [*((d, PER_EXTRA if d.name.startswith("Earnings supplement") else PER_RELEASE) for d in docs), *((d, PER_10K) for d in list(tenks)[:2])]:
        nums = pages_for(d, books, names, most)
        if nums:
            body += f'<document name="{d.name}">\n' + "".join(f'<page number="{n}">\n{d.page(n).text.strip()}\n</page>\n' for n in nums) + "</document>\n\n"
    return (f"{INSTRUCTIONS}\nCOMPANY: {h.company}\nFISCAL YEARS: {', '.join(str(y) for y in range(last, last - 5, -1))}\n"
            f"INDUSTRIES: {playbooks.menu()}\n\nLINES:\n" + "\n".join(_row(h, w) for w in want) + "\n\nWHAT THE FOUR NUMBERS USUALLY ARE:\n"
            + "\n".join(map(_notes, books)) + "\n" + (
                f"\nTHIS IS A SECOND SEARCH, only for the numbers listed above. Look in places the first one did not. What the first one gave "
                f"that could not be used, and why:\n{before}\n" if before else "")
            + ("\nDOCUMENTS\n\n" + body if body else "\nDOCUMENTS: none could be fetched. Find the earnings releases on the web.\n"))


# ------------------------------------------------------------------------------------------------ the reply

def _name(x: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(x or "").lower())


def verify(answer: dict, docs: list) -> dict:
    """The reply with every source marked: "filing" when its quote was found on a page of the documents, "web" when it only has a link.
    A source the app cannot place is taken out. Done once, when the reply is pasted."""
    from . import eightk
    pages = {_name(d.name): (d.name, [(p.number, p.text) for p in d.pages]) for d in docs}
    for raw in answer.get("items") or []:
        if not isinstance(raw, dict) or not raw.get("slot"):
            continue
        keep, lost = [], []
        for s in raw.get("sources") or []:
            if not isinstance(s, dict):
                continue
            s.pop("kind", None)
            quote = str(s.get("quote") or "")
            try:
                page = int(s.get("page") or 0)
            except (TypeError, ValueError):
                page = 0
            hit = None
            if s.get("document") and _name(s["document"]) in pages:
                name, text = pages[_name(s["document"])]
                hit = (name, eightk.found(quote, text, page))
            if hit and hit[1]:
                keep.append({**s, "kind": "filing", "document": hit[0], "page": hit[1]})
            elif re.match(r"https?://[^\s\"<>]+$", str(s.get("url") or "")) and quote:
                keep.append({**s, "kind": "web"})
            else:
                lost.append(str(s.get("year") or "?"))
        raw["sources"], raw["lost"] = keep, lost
    return answer


def merge(first: Optional[dict], second: dict) -> dict:
    """The second reply on top of the first: its numbers come after, so they win where both answer the same slot."""
    if not first:
        return {**second, "rounds": 1}
    old = [x for x in first.get("items") or [] if isinstance(x, dict)]
    new = [x for x in second.get("items") or [] if isinstance(x, dict)]
    return {**first, "items": old + new, "industry": [*(first.get("industry") or []), *(second.get("industry") or [])],
            "not_found": second.get("not_found") or [], "rounds": int(first.get("rounds") or 1) + 1}


STYLES = {"size": ("level", "change"), "busy": ("level", "total", "change"), "charge": ("level", "change"), "lift": ("level", "change", "share", "off", "add")}


def _driver(raw: dict, h, names: dict, left: list) -> Optional[Driver]:
    seg, item, slot, style, unit = (str(raw.get(k) or "").strip() for k in ("segment", "item", "slot", "style", "unit"))
    where, slot, style = f"{seg}: {item}", slot.lower(), style.lower() or "level"
    name = W._segment(seg, h, names)
    of, known = W._piece(str(raw.get("of") or "").strip(), name, h) if name else ("", False)
    if not known or slot not in playbooks.SLOTS or not item:
        left.append(f"{where}: not one of the lines asked for")
        return None
    if slot == "size" and style == "total":
        style = "level"
    if slot == "lift" and style == "level" and unit.startswith("%"):
        style = "share"
    if style not in STYLES[slot]:
        left.append(f"{where}: \"{style}\" does not go with {WORDS[slot]}")
        return None
    if re.search(r"organic", item, re.I) and style == "change":
        left.append(f"{where}: organic growth is volume and price together")
        return None
    out = {"filing": Driver(name, item, "driver", unit, of=of, slot=slot, style=style), "web": Driver(name, item, "driver", unit, of=of, basis="web", slot=slot, style=style)}
    srcs, missed = [s for s in raw.get("sources") or [] if isinstance(s, dict)], []
    for y, v in (raw.get("values") or {}).items():
        v = S._value(v)
        if not re.fullmatch(r"(19|20)\d\d", str(y)) or v is None or int(y) not in range(h.years[0] - 1, h.years[-1] + 1):
            continue
        good = [s for s in srcs if s.get("kind") in out and (W._quoted(v, unit, str(s.get("quote") or "")))]
        hit = min(good, key=lambda s: (s["kind"] != "filing", str(s.get("year")) != str(y)), default=None)
        if hit is None:
            missed.append(str(y))
            continue
        d = out[hit["kind"]]
        d.values[int(y)] = v
        note = f" [covers: {str(raw['covers'])[:120]}]" if raw.get("covers") else ""
        d.sources[int(y)] = ((hit["document"], hit["page"], str(hit["quote"])[:400] + note) if hit["kind"] == "filing" else
                             (str(hit.get("title") or "Web page")[:120], str(hit["url"]), str(hit["quote"])[:400] + note))
    if missed:
        left.append(f"{where}, {', '.join(sorted(missed))}: the quote is not on that page, or the number is not in the quote")
    a, b = out["filing"], out["web"]
    if a.values and b.values:                                # some years from each: one line, called after the weaker source
        b.values, b.sources = {**b.values, **a.values}, {**b.sources, **a.sources}
        return b
    return a if a.values else b if b.values else None


def attach(answer: dict, h) -> tuple:
    """([lines for the history], [what was left out and why]). Also takes a reply from before the four numbers."""
    items = [x for x in answer.get("items") or [] if isinstance(x, dict)]
    old, left = W.lines({**answer, "items": [x for x in items if not x.get("slot")]}, h)
    names = {S._key(s): s for s in [*(h.segments or []), *(x.segment for x in h.lines)]}
    books = dict(getattr(h, "playbooks", None) or {})
    for x in answer.get("industry") or []:
        if isinstance(x, dict) and x.get("key") in playbooks.BY_KEY:
            name = W._segment(str(x.get("segment") or ""), h, names)
            if name:
                books[(S._key(name), S._key(W._piece(str(x.get("of") or ""), name, h)[0]))] = x["key"]
    h.playbooks = books
    got = {}
    for raw in items:
        d = _driver(raw, h, names, left) if raw.get("slot") else None
        if d is None:
            continue
        key = (S._key(d.segment), S._key(d.of), d.slot)
        was = got.get(key)
        if was is not None and len(was.values) >= len(d.values) and h.years[-1] in was.values:
            continue                                         # the second search did not find more
        got[key] = d
    return old + list(got.values()), left


def unused(h, a) -> list:
    """The researched numbers the build does not use, with the reason."""
    now, used = a.actual[-1], {id(d) for s in a.segments for pc in s.plan.get("pieces") or [] if pc.get("four") for d in pc["four"].used}
    out = []
    for d in h.lines:
        if not isinstance(d, Driver) or id(d) in used:
            continue
        why = (f"no number for {now}" if now not in d.values else "only one year given" if len(d.values) < 2 and d.style != "change" else
               "it does not fit the reported revenue, or a better number is already in use")
        out.append(f"{d.of or d.segment}: {d.item}: {why}")
    return out


def in_use(a) -> int:
    """How many researched numbers the builds use."""
    n = len(W.used(a))                                       # lines on a volume or price from the web, without the four numbers
    for f in (pc["four"] for s in a.segments for pc in s.plan.get("pieces") or [] if pc.get("four")):
        own = {id(x[4]): x[3] for x in (f.whole, f.paid) if x and x[4] is not None}
        n += len(f.used) + sum(label == B.FROM_WEB for k, label in own.items() if k not in {id(d) for d in f.used})
    return n
