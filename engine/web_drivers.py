"""Volumes and prices from the web, for the large segments whose 10-K gives neither (engine/segment_build.py estimates those
from a government price index until then).

    gaps(history, analysis)       the revenue lines of 10% or more of the company still on the price index
    search_file(history, gaps)    the file for the user's own AI chat, which searches the web
    parse(text)                   its reply
    lines(answer, history)        (lines for the history, what was left out and why)

The app does not open the web pages: it checks that every number has a link and is in the quote given with it, and every
screen and sheet labels it "From the web".
"""
from __future__ import annotations

import re

from . import segment_build as B
from . import segments as S

TAG = "_web"                     # saved beside the newest 10-K's reading
BIG = 0.10

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are helping a student credit fund project a company's revenue as volume x price. Its 10-K gives no volume and no price for
the lines below. Search the web for them and reply with one JSON object only, in one ```json code block.

Look in this order: the company's investor presentations, earnings releases and earnings calls; its website; industry groups and
government statistics about this company; trade press. Do not use forecasts or numbers about a competitor or the whole industry.

For each line find, for the fiscal years listed (the newest two matter most):
- the units it sold, shipped or produced ("kind": "measure", "unit": e.g. "engines"), or its average selling price
  ("kind": "measure", "unit": e.g. "$ per ton"); or, when neither is published,
- how much volume alone or price alone changed its sales in a year, in % ("kind": "change", "item" exactly "Volume" or "Price",
  "unit": "%"; a decrease is negative). Organic growth is both together, so it does not count.

Rules:
- Every number needs the address of the page you opened and a word-for-word quote from it that contains the number.
- Never estimate, work out or remember a number. If you can't find it, name it in "not_found".
- The number must cover the whole line and the company's fiscal year.

{
  "company": "the company",
  "items": [
    {"segment": "the segment as written below", "of": "the line as written below, or empty for the whole segment",
     "item": "e.g. Engines sold", "kind": "measure or change", "unit": "e.g. engines, $ per ton, %",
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
            v = pc["rev"].values.get(now) or 0
            if pc.get("basis") not in ((B.ESTIMATED,) if pc["type"] == "vxp" else (None,)) or not whole or v / whole < BIG:
                continue
            piece = "" if pc["name"] == s.name or S._key(pc["name"]) == "revenue" else pc["name"]
            out.append((s.name, piece, v / whole, pc["p"].sources.get(now, ("",))[0] if pc["type"] == "vxp" else ""))
    return out


def search_file(h, found: list) -> str:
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
    return f"{INSTRUCTIONS}\nCOMPANY: {h.company}\nFISCAL YEARS: {years}\nLINES:\n" + "\n".join(rows) + "\n"


def parse(text: str) -> dict:
    """The AI's answer; one that found nothing is an answer too."""
    if "INSTRUCTIONS FOR THE AI" not in (text or ""):
        for o in S.json_objects(text or ""):
            if o.get("items") == [] and "not_found" in o:
                return o
    return S.parse_reply(text)


def lines(answer: dict, h) -> tuple:
    out, left = [], []
    names = {S._key(s): s for s in [*(h.segments or []), *(x.segment for x in h.lines)]}
    for raw in answer.get("items") or []:
        if not isinstance(raw, dict):
            continue
        seg, item, kind = (str(raw.get(k) or "").strip() for k in ("segment", "item", "kind"))
        where = f"{seg}: {item}"
        if S._key(seg) not in names or kind not in ("measure", "change") or not item:
            left.append(f"{where}: not one of the lines asked for")
            continue
        ln = S.Line(names[S._key(seg)], item, kind, str(raw.get("unit") or "").strip(), of=str(raw.get("of") or "").strip(), basis="web")
        srcs = [s for s in raw.get("sources") or [] if isinstance(s, dict)]
        for y, v in (raw.get("values") or {}).items():
            v = S._value(v)
            if not re.fullmatch(r"(19|20)\d\d", str(y)) or v is None or int(y) not in h.years:
                continue
            hit = next((s for s in sorted(srcs, key=lambda s: str(s.get("year")) != str(y))
                        if re.match(r"https?://[^\s\"<>]+$", str(s.get("url") or "")) and
                        {v, abs(v)} & set(S._numbers(str(s.get("quote") or "")))), None)
            if hit is None:
                left.append(f"{where}, {y}: no link, or the number is not in the quote")
                continue
            ln.values[int(y)] = v
            ln.sources[int(y)] = (str(hit.get("title") or "Web page")[:120], str(hit["url"]), str(hit["quote"])[:400])
        if ln.values:
            out.append(ln)
    return out, left
