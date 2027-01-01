"""Web research for the allocation targets, done by the person's own AI chat (Milestone 21, the free route).

    research_file(kind, facts)      the file to give the AI: what the app already knows, what to find, how to answer
    read(kind, reply)               [Item], or ReplyError
    check(items, get)               opens each web page and looks for the quote (and the number in it)
    signals(kind, items, today)     what counts towards a target: only checked quotes, on pages from the last 200 days

The AI finds and explains; it never sets a percentage. A default rate is scored by this file's cut-offs; anything else counts one
step better or worse for bondholders. kind: "market", "tranches" or "industries"."""
from __future__ import annotations

import datetime as dt
import html
import io
import ipaddress
import re
import socket
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Optional

from . import allocation as A
from . import market_read as M
from . import segments as S

FRESH_DAYS = 200
MAX_ITEMS = 120
MAX_BYTES = 6_000_000
QUOTE_MIN, QUOTE_MAX = 20, 400                     # characters
MESSAGE = ("Turn on web search and use it for this. I have attached a file that starts with instructions for you. Read the whole "
           "file first, search the web for what it asks, then reply with the JSON object only, in one ```json code block. No other text.")
# topics scored from their number (%): cut-offs and the score above the last one
NUMBERS = {"default_rate": ([(2, 1), (4, 0), (6, -1)], -2), "default_forecast": ([(2, 1), (4, 0), (6, -1)], -2)}
CONTEXT = ("default_peak", "worst_case")           # background: shown, never scored

TOPICS = {
    "market": {
        "default_rate": "the US high yield bond default rate over the last 12 months, in %",
        "default_forecast": "the forecast US high yield bond default rate for the next 12 months, in % (a rating agency first)",
        "distressed_exchanges": "distressed exchanges and other out-of-court debt swaps: more or fewer, and what lenders lose",
        "issuance": "new US high yield issues this year: how much, for what use, and how easily they sell",
        "maturities": "high yield bonds and loans coming due in the next three years",
        "fund_flows": "money going into or out of US high yield funds lately",
        "rating_changes": "upgrades against downgrades in US high yield",
        "spread_outlook": "where large banks or managers expect US high yield spreads in the next year",
        "fed": "what the Fed just did and said about the next year",
        "risk": "the largest risk to BBB to B corporate bonds right now that the topics above miss"},
    "tranches": {
        "rating_changes": "upgrades against downgrades of companies in this rating",
        "default_rate": "the default rate of companies in this rating over the last 12 months, in %",
        "refinancing": "how easily companies in this rating refinance, and how much comes due",
        "new_issues": "how new bonds of this rating are selling and priced",
        "crossing": "BBB: companies falling to high yield. BB: companies rising to investment grade. B: companies falling to CCC",
        "relative_value": "whether large managers find this rating cheap or expensive against the other two, and why"},
    "industries": {
        "performance": "how the industry is doing now against its own history (revenue, margins, volumes)",
        "default_rate": "the industry's high yield default rate over the last 12 months, in %",
        "default_peak": "the industry's worst default rate on record, in %, and the year",
        "recovery": "what bondholders of this industry recovered in past defaults",
        "balance_sheets": "whether leverage and interest coverage in the industry are getting better or worse",
        "debt_priority": "whether companies here are paying down debt, or spending on buybacks, deals and large projects",
        "maturities": "how much of the industry's debt comes due in the next three years",
        "policy": "laws, tariffs, court cases or regulators that change what lenders get back",
        "spread": "the industry's high yield spread against the whole market and its own history",
        "worst_case": "a realistic worst case for the industry and what it did to lenders last time",
        "kpis": "the industry's own measures listed below: now against history",
        "add_debt": "whether rating agencies or large credit managers would add debt here now, and why"},
}
KPIS = {"Industrials": "ISM manufacturing index, order backlogs, price against cost, freight rates, aerospace build rates, housing and nonresidential building",
        "Energy": "breakeven oil and gas prices, hedged share of output, rig count, OPEC supply, share of midstream revenue under fixed fees, offshore rig day rates",
        "Healthcare": "hospital admissions and payer mix, Medicaid and ACA coverage, contract labor cost, Medicare rate updates, dialysis volumes, biotech funding for contract research",
        "Consumer": "same-store sales, restaurant and store traffic, private label share, food cost inflation, Las Vegas and regional gaming revenue, tariffs on goods",
        "TMT": "broadband and video subscriber losses, churn, fiber competition, advertising, software retention, data center debt and customer concentration, AI disruption"}
SUBJECTS = {"market": ("US high yield",), "tranches": ("BBB", "BB", "B"), "industries": A.INDUSTRIES}

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are researching the US corporate bond market for a student-run credit fund. It buys public 144A bonds rated B to BBB, is new, and
is more careful than most. Find facts and say what they mean for a bondholder. Never give a portfolio percentage: the fund's own rules
set those. Reply with one JSON object only, in one ```json code block.

Rules:
- Search the web for every TOPIC below, for every SUBJECT. Use rating agencies, central banks, government data, and large banks' and
  managers' own publications first; then established news. No forums, no stock promotion, nothing behind a login.
- Write about the market, the rating or the whole industry. Never name an individual company as an investment.
- Use the newest page you can find. "published" is the day printed on the page. A page older than six months only counts for history.
- "quote": one short passage, under 25 words, copied word for word from the page at "url". The app opens that page and looks for it.
  When it isn't there, the item is not counted. Prefer web pages that open without a login over PDFs.
- "value": only for a number the topic asks for in %. The same number must be in the quote. Otherwise null.
- "effect": what it does to someone holding these bonds: "better", "same" or "worse" than a normal year. Judge only from the page.
- "happening": one plain sentence on what is happening, with its number. "impact": one plain sentence on what that does to a
  portfolio of B to BBB bonds. Short words: some readers are new to credit.
- When sources disagree, give both as separate items. When you find nothing, list it in "not_found". Never fill a gap from memory.

{"items": [{"subject": "one of SUBJECTS", "topic": "one of TOPICS", "happening": "", "impact": "", "effect": "worse", "value": null,
            "quote": "", "title": "", "url": "https://...", "published": "YYYY-MM-DD"}],
 "not_found": ["subject, topic: where you looked"]}
"""


class ReplyError(ValueError):
    pass


@dataclass
class Item:
    subject: str
    topic: str
    happening: str
    impact: str
    effect: str
    value: Optional[float]
    quote: str
    title: str
    url: str
    published: str
    found: bool = False
    why: str = ""                   # why it does not count


def research_file(kind: str, facts: list, today: Optional[dt.date] = None) -> str:
    """facts: sentences the app already has from FRED and SEC."""
    lines = [INSTRUCTIONS, f"TODAY: {(today or dt.date.today()).isoformat()}", "SUBJECTS: " + ", ".join(SUBJECTS[kind]), "", "TOPICS:"]
    lines += [f"- {k}: {v}" for k, v in TOPICS[kind].items()]
    if kind == "industries":
        lines += ["", "EACH INDUSTRY'S OWN MEASURES (topic kpis, one item for each measure you find):"] + [f"- {k}: {v}" for k, v in KPIS.items()]
    return "\n".join(lines + ["", "WHAT THE FUND ALREADY KNOWS (don't repeat it; say so if a page contradicts it):"] + [f"- {f}" for f in facts]) + "\n"


def read(kind: str, reply: str) -> list:
    got = next((o for o in S.json_objects(reply or "") if isinstance(o.get("items"), list)), None)
    if got is None or "INSTRUCTIONS FOR THE AI" in (reply or ""):
        raise ReplyError("That is not the AI's answer. Paste its whole reply, from ```json to the last ```.")
    out, text = [], lambda d, k, n: re.sub(r"\s+", " ", str(d.get(k) or "")).strip()[:n]         # noqa: E731
    for d in got["items"][:MAX_ITEMS]:
        if not isinstance(d, dict):
            continue
        subject = next((s for s in SUBJECTS[kind] if s.lower() == text(d, "subject", 60).lower()), SUBJECTS[kind][0] if kind == "market" else "")
        topic, v = text(d, "topic", 40).lower(), d.get("value")
        if not subject or topic not in TOPICS[kind] or not text(d, "happening", 500):
            continue
        out.append(Item(subject, topic, text(d, "happening", 500), text(d, "impact", 500), text(d, "effect", 10).lower(),
                        float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None,
                        text(d, "quote", QUOTE_MAX), text(d, "title", 200), text(d, "url", 600), text(d, "published", 10)))
    if not out:
        raise ReplyError("The reply has nothing the app can use: no item names one of the file's subjects and topics.")
    return out


# ------------------------------------------------------------------------------------------------ opening the pages
def _public(url: str) -> bool:
    """Only an ordinary https page on the public internet: the address comes from pasted text, and the app runs on a server."""
    try:
        u = urllib.parse.urlsplit(url)
        if u.scheme != "https" or not u.hostname or u.username or u.password or u.port not in (None, 443):
            return False
        found = socket.getaddrinfo(u.hostname, 443, proto=socket.IPPROTO_TCP)
        return bool(found) and all(ipaddress.ip_address(f[4][0].split("%")[0]).is_global for f in found)
    except (OSError, ValueError):
        return False


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _public(newurl):
            raise ValueError("redirected to an address the app does not open")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def page(url: str, timeout: float = 15) -> str:
    """The words on a public web page or PDF."""
    if not _public(url):
        raise ValueError("not a public https address")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Redirects())
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; CreditWizard)", "Accept": "text/html,application/pdf"})
    with opener.open(req, timeout=timeout) as r:
        raw, kind = r.read(MAX_BYTES + 1), r.headers.get("Content-Type", "")
        charset = r.headers.get_content_charset() or "utf-8"
    if len(raw) > MAX_BYTES:
        raise ValueError("the page is too large")
    if raw[:5] == b"%PDF-" or "pdf" in kind:
        import pypdf
        return "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(raw)).pages[:80])
    text = raw.decode(charset if charset.isascii() else "utf-8", "replace")
    text = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", text)
    return html.unescape(re.sub(r"(?s)<[^>]+>", " ", text))


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+(?:[.,][0-9]+)*", html.unescape(text or "").lower()))


def check(items: list, get: Callable = page, today: Optional[dt.date] = None) -> list:
    """Marks each item found or not, with why. Each page is opened once."""
    today = today or dt.date.today()

    def fetch(url):
        try:
            return _plain(get(url)), ""
        except Exception as e:                                   # noqa: BLE001  (any site can fail in any way)
            return "", f"the page did not open for the app ({getattr(e, 'code', '') or type(e).__name__})"
    urls = list(dict.fromkeys(i.url for i in items if i.url))
    with ThreadPoolExecutor(6) as pool:
        pages = dict(zip(urls, pool.map(fetch, urls)))
    for i in items:
        text, problem = pages.get(i.url, ("", "no web address"))
        q = _plain(i.quote)
        try:
            age = (today - dt.date.fromisoformat(i.published)).days
        except ValueError:
            age = None
        if problem:
            i.why = problem
        elif len(q) < QUOTE_MIN:
            i.why = "the quote is missing or too short"
        elif f" {q} " not in f" {text} ":
            i.why = "the quote is not on the page"
        elif i.value is not None and not any(abs(n - i.value) < 1e-9 for n in S._numbers(i.quote)):
            i.why = "the number is not in the quote"
        elif i.topic not in CONTEXT and (age is None or not -1 <= age <= FRESH_DAYS):
            i.why = "the page is too old, or has no date"
        else:
            i.found = True
    return items


def points(i: Item) -> int:
    if i.topic in CONTEXT:
        return 0
    if i.topic in NUMBERS and i.value is not None:
        return M.score(i.value, *NUMBERS[i.topic])
    return {"better": 1, "worse": -1}.get(i.effect, 0)


def signals(kind: str, items: list) -> dict:
    """{subject: [Signal]}. One topic counts once for a subject: several items on it are averaged first, by rounding towards zero."""
    out = {}
    for i in items:
        flip = -1 if kind == "tranches" and i.subject == "BBB" else 1        # good news for BBB argues against stepping down to BB
        group = (M.RESEARCH_B if i.subject == "B" else M.RESEARCH_BB) if kind == "tranches" else M.RESEARCH
        out.setdefault(i.subject, []).append(M.Signal(f"web_{i.topic}", group, TOPICS[kind][i.topic].split(":")[0].split(",")[0], i.value or 0.0,
                                                      flip * points(i), i.happening, i.impact, "", i.published, i.url, i.found))
    for rows in out.values():
        for key in {s.key for s in rows}:
            same = [s for s in rows if s.key == key and s.checked]
            if len(same) > 1:
                avg = int(sum(s.score for s in same) / len(same))
                for s in same:
                    s.score = avg
    return out
