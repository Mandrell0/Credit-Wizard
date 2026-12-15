"""The five-year look back: what happened to the company in the last five years that a credit pitch must know
(acquisitions and sales, refinancings and new debt, rating changes, big plans), each with a source, and which 8-Ks
hold the evidence. A fast pass in the user's own AI chat with web search on (the same copy-paste route as the rest
of the app); the 8-Ks it points to are then pulled from SEC EDGAR and read like any other filing.

    build_prompt(company, ticker, since, eight_ks)   -> str      the message to paste into the AI chat
    read_reply(text, eight_ks, since)                -> Lookback  the events and the 8-Ks to pull, checked

The AI only picks 8-Ks from the list SEC gave the app, so it cannot invent a filing. Its events are leads from a web
search, not facts: the deck quotes the filings themselves.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

KINDS = ("acquisition", "sale", "refinancing", "new debt", "rating", "plan", "other")
MAX_PICKS = 8


@dataclass
class Event:
    date: str
    kind: str
    what: str
    source: str
    eight_k: str = ""            # the 8-K's accession number when one holds the evidence
    problem: str = ""            # why it should be checked before it is used ("" when fine)


@dataclass
class Lookback:
    events: list = field(default_factory=list)
    picks: list = field(default_factory=list)          # [(accession, why)] from the list SEC gave
    problems: list = field(default_factory=list)


class ReplyError(Exception):
    pass


PROMPT = """You are a credit analyst. Search the web (turn web search on) and list what happened to {company}{ticker} \
from {since} to today that a lender to this company must know:
- acquisitions, sales, spin-offs and mergers (with the price and how it was paid for)
- refinancings, new bonds or loans, redemptions and repayments (amount, rate, maturity)
- credit rating changes by S&P, Moody's or Fitch (from what to what, and why)
- notable plans: big capex programs, buybacks, targets for leverage, restructurings, a competitor's exit that changed
  the business

Rules:
- Every event needs a source: a link to the company's own press release, its SEC filing, or the rating agency's or a
  reputable news report. No source, no event.
- Give the date as YYYY-MM-DD. Leave out anything before {since}.
- Do not guess numbers. If a source gives no amount, say so.
- Then pick up to {max_picks} 8-Ks from the list below whose filing holds the evidence for the events that matter most
  for credit (a deal and how it was financed, new debt, a rating trigger). Use only accession numbers from this list.

The company's 8-Ks filed since {since} (from SEC EDGAR):
{listing}

Reply with one JSON object only, in one ```json code block:
{{"events": [{{"date": "YYYY-MM-DD", "kind": "acquisition | sale | refinancing | new debt | rating | plan | other",
  "what": "one sentence with the amounts", "source": "https://...", "eight_k": "the accession number or empty"}}],
 "read_8ks": [{{"accession": "0000000000-00-000000", "why": "a few words"}}]}}
"""


def build_prompt(company: str, ticker: str, since: str, eight_ks: list) -> str:
    rows = [f"- {f.accession}  filed {f.filed}  items: {', '.join(f.item_names()) or f.items or 'not given'}"
            for f in eight_ks]
    return PROMPT.format(company=company.strip() or "the company", ticker=f" ({ticker})" if ticker else "",
                         since=since, max_picks=MAX_PICKS, listing="\n".join(rows) or "(none)")


def _json(text: str) -> dict:
    t = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        raise ReplyError("The reply has no JSON object in it. Paste the AI's whole reply.")
    try:
        data = json.loads(t[start:end + 1])
    except ValueError as e:
        raise ReplyError(f"The reply's JSON could not be read ({e.msg}). Ask the AI to send it again as one JSON "
                         "object.") from e
    if not isinstance(data, dict):
        raise ReplyError("The reply is not one JSON object.")
    return data


def _acc(text) -> str:
    d = re.sub(r"\D", "", str(text or ""))
    return f"{d[:10]}-{d[10:12]}-{d[12:]}" if len(d) == 18 else ""


def read_reply(text: str, eight_ks: list, since: str) -> Lookback:
    data = _json(text)
    known = {f.accession: f for f in eight_ks}
    out = Lookback()
    for raw in data.get("events") or []:
        if not isinstance(raw, dict):
            continue
        what = " ".join(str(raw.get("what") or "").split())
        if not what:
            continue
        date = str(raw.get("date") or "").strip()[:10]
        kind = str(raw.get("kind") or "other").strip().lower()
        kind = kind if kind in KINDS else "other"
        source = str(raw.get("source") or "").strip()
        acc = _acc(raw.get("eight_k"))
        problem = ""
        if not source or not re.match(r"https?://\S+\.\S+", source):
            problem = "no link to a source: check it before using it"
        elif date and since and date < since:
            problem = "before the five years asked for"
        if acc and acc not in known:
            problem, acc = problem or "its 8-K is not one SEC lists for the company", ""
        out.events.append(Event(date, kind, what, source, acc, problem))
    out.events.sort(key=lambda e: e.date or "0", reverse=True)
    seen = set()
    for raw in data.get("read_8ks") or []:
        acc = _acc(raw.get("accession") if isinstance(raw, dict) else raw)
        why = " ".join(str(raw.get("why") or "").split()) if isinstance(raw, dict) else ""
        if not acc:
            continue
        if acc not in known:
            out.problems.append(f"{acc} is not one of the company's 8-Ks on SEC EDGAR: left out.")
            continue
        if acc not in seen and len(out.picks) < MAX_PICKS:
            seen.add(acc)
            out.picks.append((acc, why))
    for e in out.events:                              # an event's 8-K is evidence too
        if e.eight_k and e.eight_k not in seen and len(out.picks) < MAX_PICKS and e.kind != "other":
            seen.add(e.eight_k)
            out.picks.append((e.eight_k, e.what[:60]))
    return out


def for_the_writer(lb: Lookback) -> str:
    """The events as a short list for the slide writer: leads to find in the documents, never facts to repeat."""
    rows = [f"- {e.date or 'date not given'} ({e.kind}): {e.what}" for e in lb.events if not e.problem]
    return "\n".join(rows)
