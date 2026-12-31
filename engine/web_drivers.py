"""Volumes and prices from the web, for the large segments whose 10-K gives neither (engine/segment_build.py estimates those
from a government price index until then).

    gaps(history, analysis)       the revenue lines of 10% or more of the company still on the price index
    search_file(history, gaps)    the file for the user's own AI chat, which searches the web
    parse(text)                   its reply
    lines(answer, history)        (lines for the history, what was left out and why)
    used(analysis)                the web numbers the build really uses

The app does not open the web pages: it checks that every number has a link and is in the quote given with it, and every
screen and sheet labels it "From the web".
"""
from __future__ import annotations

import re

from . import segment_build as B
from . import segments as S

TAG = "_web"                     # saved beside the newest 10-K's reading
BIG = 0.10

MESSAGE = ("Turn on web search and use it for this. I have attached a file that starts with instructions for you. Follow them: search "
           "the web thoroughly, then reply with the JSON object only, in one ```json code block. No other text.")

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are helping a student credit fund project a company's revenue as volume x price. Its 10-K pages gave no volume and no price
for the lines below. Search the web for them and reply with one JSON object only, in one ```json code block.

Search thoroughly before you answer: for each line run at least five different searches and open the pages you find. Good searches:
the company's name with "full year results", "units", "shipments", "trips", "customers", "average selling price", "price increase",
"pricing contributed", "volume mix price bridge", "fact sheet", "investor day". Look in this order: the full-year earnings releases
(their tables too), investor presentations, earnings calls (the questions as well) and annual reports of every year listed; the
company's website; industry groups and government statistics about this company; trade press. Do not use forecasts or numbers about
a competitor or the whole industry.

For each line, take the first of these that is published:
1. the units it sold, shipped, delivered or produced, rather than the raw material it collected or bought ("kind": "measure", "unit": e.g. "million tires"), or its average selling
   price ("kind": "measure", "unit": e.g. "$ per ton");
2. what it bills by: customers, subscribers, users, seats, rooms, rental days, transactions, trips ("kind": "measure");
3. how much volume alone or price alone changed its sales in a year, in % ("kind": "change", "item" exactly "Volume" or "Price",
   "unit": "%"; a decrease is negative). Organic growth is both together, so it does not count;
4. a price increase the company announced for what the line sells, in % ("kind": "change", "item" exactly "Price", "unit": "%",
   "announced": true), in the fiscal year it took effect.
When only the company as a whole is published and there is one line, or a number covers the line and a little more, use it and say
so in "covers".

Rules:
- Give every fiscal year listed that you can find. One year is still useful: do not leave a number out because another year is missing.
- Every number needs the address of the page and a word-for-word quote from it that contains the number.
- Leave out a number that covers only part of a line (tons burned, for a line that also sells landfill and cleanup), and a customer
  count given only as a round number ("over 300,000"): neither moves as the line's sales do.
- Never estimate, work out or remember a number.
- Full fiscal years only, not a quarter.
- Copy "segment" and "of" exactly as they are written in LINES.
- In "not_found", name each line you found nothing for and the searches you ran.

{
  "company": "the company",
  "items": [
    {"segment": "the segment as written below", "of": "the line as written below, or empty for the whole segment",
     "item": "e.g. Engines sold", "kind": "measure or change", "unit": "e.g. engines, $ per ton, %",
     "announced": false, "covers": "only when it is not exactly this line",
     "values": {"2025": 0, "2024": 0},
     "sources": [{"year": 2025, "title": "the page's title", "url": "https://...", "quote": "word for word"}]}],
  "not_found": ["what you could not find"]
}
"""


def gaps(h, a) -> list:
    """[(segment, piece or "", share of the company's revenue, what the price is estimated from)]"""
    now, out = a.actual[-1], []
    whole = a.total.get(now) or sum(s.revenue.get(now) or 0 for s in a.segments)
    for s in a.segments:
        for pc in s.plan.get("pieces") or []:
            if pc["type"] == "between" or pc["name"].endswith(B.EVENTS):
                continue
            ln = pc.get("rev") or pc["line"]                  # a line grown at one rate has no volume x price, only its revenue
            v = ln.values.get(now) or 0
            if pc.get("basis") not in ((B.ESTIMATED,) if pc["type"] == "vxp" else (None,)) or not whole or v / whole < BIG:
                continue
            piece = "" if pc["name"] == s.name or ln.kind == "revenue" else pc["name"]
            out.append((s.name, piece, v / whole, pc["p"].sources.get(now, ("",))[0] if pc["type"] == "vxp" else ""))
    return out


def search_file(h, found: list, before: str = "") -> str:
    """before: what an earlier search gave that could not be used."""
    last = h.years[-1]
    years = ", ".join(str(y) for y in range(last, last - 4, -1))
    rows = []
    for seg, piece, share, _ in found:
        ln = next((x for x in h.lines if S._key(x.segment) == S._key(seg) and (
            (piece and x.kind == "revenue_part" and B._piece_name(x) == piece) or (not piece and x.kind == "revenue"))), None)
        rev = "; ".join(f"{y}: {ln.values[y]:,.0f}" for y in sorted(ln.values, reverse=True)[:4]) if ln else ""
        about = next((t for k, t in h.descriptions.items() if S._key(k) == S._key(seg)), "")
        rows.append(f'- segment "{seg}", line "{piece}" ({share * 100:.0f}% of revenue). Revenue ({h.units}): {rev}.'
                    + (f" {about}" if about else ""))
    return f"{INSTRUCTIONS}\nCOMPANY: {h.company}\nFISCAL YEARS: {years}\nLINES:\n" + "\n".join(rows) + "\n" + (
        f"\nAN EARLIER SEARCH DID NOT GIVE ENOUGH. Try other searches and sources than these. What was missing:\n{before}\n" if before else "")


def parse(text: str) -> dict:
    """The AI's answer; one that found nothing is an answer too."""
    if "INSTRUCTIONS FOR THE AI" not in (text or ""):
        for o in S.json_objects(text or ""):
            if o.get("items") == [] and "not_found" in o:
                return o
    return S.parse_reply(text)


SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "k": 1e3, "m": 1e6, "mm": 1e6, "b": 1e9, "bn": 1e9}


def _digits(v: float) -> str:
    return re.sub(r"\D", "", f"{abs(v):.10g}").strip("0")


def _quoted(v: float, unit: str, quote: str) -> bool:
    """Whether the number is in the quote, also when one says 13.6 billion and the other 13,600,000,000 or 13,600 million."""
    got = S._numbers(quote)
    if {v, abs(v)} & set(got):
        return True
    said = {1.0, *(SCALES[m.lower()] for m in re.findall(r"\d\s*(thousand|million|billion|bn|mm|[kmb])\b", quote, re.I))}
    said |= {k for w, k in SCALES.items() if len(w) > 2 and re.search(rf"\b{w}s?\b", quote, re.I)}
    full = abs(v) * B._scale(unit)
    if len(_digits(v)) > 2 and any(_digits(n) == _digits(v) for n in got):       # 13.567 (billion) for a table's 13,567 (millions)
        return True
    return any(abs(abs(n) * k - full) <= 1e-6 * max(1.0, full) for n in got for k in said if n)


def _segment(name: str, h, names: dict):
    """The segment meant: its own name, or the only one the company has."""
    k = S._key(name)
    real = [s for s in names if s not in (S._key(S.TOTAL), S._key(S.CORPORATE))]
    if k in real:
        return names[k]
    if len(real) == 1:
        return names[real[0]]
    near = [s for s in real if k and (k in s or s in k)]
    return names[near[0]] if len(near) == 1 else None


def _piece(name: str, seg: str, h) -> tuple:
    """(the revenue line meant or "" for the whole segment, whether it is known)."""
    k = S._key(re.sub(r"^revenue[^:]*:\s*", "", name, flags=re.I))
    pieces = {S._key(B._piece_name(x)): B._piece_name(x) for x in h.lines if x.kind == "revenue_part" and S._key(x.segment) == S._key(seg)}
    if k in pieces:
        return pieces[k], True
    if not k or k in (S._key(seg), S._key(h.company), "revenue", "total", "total revenue", "whole company", "net sales"):
        return "", True
    near = [p for p in pieces if k in p or p in k]
    return (pieces[near[0]], True) if len(near) == 1 else (name, not pieces)


def used(a) -> list:
    """[(segment, line, what came from the web)]"""
    return [(s.name, "" if pc["name"] == s.name else pc["name"], x.item) for s in a.segments for pc in s.plan.get("pieces") or []
            for x, basis in zip((pc.get("v"), pc.get("p")), pc.get("labels") or ()) if basis == B.FROM_WEB]


def lines(answer: dict, h) -> tuple:
    out, left = [], []
    names = {S._key(s): s for s in [*(h.segments or []), *(x.segment for x in h.lines)]}
    for raw in answer.get("items") or []:
        if not isinstance(raw, dict):
            continue
        seg, item, kind = (str(raw.get(k) or "").strip() for k in ("segment", "item", "kind"))
        where = f"{seg}: {item}"
        unit, name = str(raw.get("unit") or "").strip(), _segment(seg, h, names)
        of, known = _piece(str(raw.get("of") or "").strip(), name, h) if name else ("", False)
        if not known or kind not in ("measure", "change") or not item:
            left.append(f"{where}: not one of the lines asked for")
            continue
        if kind == "measure" and unit.startswith("%") and re.search(r"volume|pric", item, re.I):
            kind = "change"
        if kind == "change":
            word = re.findall(r"volume|pric", item.lower())
            if len(set(word)) != 1 or re.search(r"organic|mix", item, re.I):
                left.append(f"{where}: not volume alone or price alone")
                continue
            item = "Volume" if word[0] == "volume" else "Price"
        ln = S.Line(name, item, kind, unit, of=of, basis="web")
        srcs = [s for s in raw.get("sources") or [] if isinstance(s, dict)]
        for y, v in (raw.get("values") or {}).items():
            v = S._value(v)
            if not re.fullmatch(r"(19|20)\d\d", str(y)) or v is None:
                continue
            if int(y) not in h.years:
                left.append(f"{where}, {y}: not one of the 10-Ks' years")
                continue
            hit = next((s for s in sorted(srcs, key=lambda s: str(s.get("year")) != str(y))
                        if re.match(r"https?://[^\s\"<>]+$", str(s.get("url") or "")) and
                        _quoted(v, unit, str(s.get("quote") or ""))), None)
            if hit is None:
                left.append(f"{where}, {y}: no link, or the number is not in the quote")
                continue
            ln.values[int(y)] = v
            ln.sources[int(y)] = (str(hit.get("title") or "Web page")[:120], str(hit["url"]), str(hit["quote"])[:400]
                                   + (" [a price increase the company announced: customers may have paid less]" if raw.get("announced") is True else "")
                                   + (f" [covers: {str(raw['covers'])[:120]}]" if raw.get("covers") else ""))
        if ln.values:
            out.append(ln)
    return out, left
