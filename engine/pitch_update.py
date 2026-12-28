"""Quarterly pitch update: how a pitch's argument has changed since the team made it.

The team uploads its own pitch deck (.pptx) and its short pitch report (.pdf). The app finds the new quarter's
filing on SEC EDGAR (the 10-Q, or the 10-K when the new quarter ends the fiscal year), the earnings release filed
with it (8-K item 2.02) and the 8-Ks filed since the pitch, and takes the earnings call transcript from the team (it
is not filed with SEC). Then:

    market_change(...)       -> Market    the bond's price, yield to maturity and yield to worst at the pitch and
                                          now (worked out by the app, no AI)
    call_odds(...)           -> CallOdds  how likely the company is to call the bond, at the pitch and now (an
                                          estimate from how often bonds like it were called: engine/call_chance)
    reading_file(...)        -> str       ONE file for the team's own AI chat (free): instructions, the pitch, the
                                          new filings and the app's numbers. The AI explains what changed for the
                                          argument, with a page and an exact quote for every claim.
    read_reply(text, docs)   -> Update    the AI's answer, each quote looked up on its page
    memo(...)                -> str       the update as a plain-text memo to download

Every reading is a suggestion: the team decides whether the thesis still holds.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import bond_math as bm
from . import call_chance
from . import documents as D
from . import sec_filings as S
from . import segments as seg

PROMPT_VERSION = 4
PERIODIC = ("10-Q", "10-K", "10-KT")
RELEASE_BEFORE, RELEASE_AFTER = 60, 10        # days: the results 8-K is filed up to ~2 months before the 10-Q
MAX_FILING_PAGES = 40
MAX_DOC_CHARS = 150_000                        # per document, so the whole file stays in one chat
MAX_EVENT_8KS = 4                              # 8-Ks since the pitch whose text goes to the AI

DEBT_WORDS = re.compile(r"\b(indebtedness|senior notes|credit agreement|revolving credit|term loan|covenant|"
                        r"liquidity and capital resources|debt maturit|refinanc|redeem|redemption|secured)", re.I)
RISK_WORDS = re.compile(r"\b(indebtedness|leverage|debt|liquidity|downgrade|tariff|recession|customer|"
                        r"competition|cyber|litigation)", re.I)


# ------------------------------------------------------------------------------------------- the team's pitch

def read_deck(data: bytes, name: str) -> D.Document:
    """The pitch deck (.pptx) as a document with one page per slide: every text box, table cell and the speaker
    notes, so a quote can be found on its slide."""
    from pptx import Presentation
    try:
        prs = Presentation(io.BytesIO(data))
    except Exception as e:                                    # noqa: BLE001
        raise D.DocumentError(f"{name} could not be opened as a PowerPoint file ({type(e).__name__}).") from e
    pages = []
    for i, slide in enumerate(prs.slides, start=1):
        lines = []
        for sh in slide.shapes:
            lines += _shape_text(sh)
        try:
            notes = slide.notes_slide.notes_text_frame.text.strip() if slide.has_notes_slide else ""
        except AttributeError:
            notes = ""
        if notes:
            lines.append("Speaker notes: " + notes)
        text = "\n".join(t for t in lines if t.strip())
        pages.append(D.Page(i, text, text))
    if not pages:
        raise D.DocumentError(f"{name} has no slides.")
    doc = D.Document(name, D.fingerprint(data), "pitch_deck", None, pages, "python-pptx")
    doc.date = D.guess_date(" ".join(p.text for p in pages[:2]))
    return doc


def _shape_text(sh) -> list:
    out = []
    if getattr(sh, "shape_type", None) == 6 and hasattr(sh, "shapes"):          # a group of shapes
        for s in sh.shapes:
            out += _shape_text(s)
        return out
    if sh.has_text_frame:
        out += [p_text for p_text in (_para(p) for p in sh.text_frame.paragraphs) if p_text]
    if getattr(sh, "has_table", False) and sh.has_table:
        for row in sh.table.rows:
            cells = [c.text_frame.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                out.append(" | ".join(cells))
    return out


def _para(p) -> str:
    return "".join(r.text for r in p.runs).strip()


def read_report(data: bytes, name: str) -> D.Document:
    doc = D.read_pdf(data, name)
    doc.doc_type = "pitch_report"
    doc.date = D.guess_date(" ".join(p.text for p in doc.pages[:2]))
    return doc


def pitch_date_guess(docs: list) -> Optional[str]:
    """The pitch's date as the report (else the deck) prints it on its first pages."""
    for d in sorted(docs, key=lambda d: d.doc_type != "pitch_report"):
        if d.date:
            return d.date
    return None


# ------------------------------------------------------------------------------------------- the new filings

def quarter_options(fs: list, pitch_date: str) -> list:
    """The 10-Qs and 10-Ks filed after the pitch, newest first; when none is, the latest one (so the team still
    sees something, marked as filed before the pitch)."""
    periodic = [f for f in fs if f.form in PERIODIC]
    after = [f for f in periodic if f.filed > pitch_date]
    return after or periodic[:1]


def quarter_filing(fs: list, pitch_date: str) -> tuple:
    """(Filing or None, why): the newest 10-Q or 10-K filed after the pitch. A 10-K when the new quarter ends the
    fiscal year: it holds that quarter and the full year."""
    opts = quarter_options(fs, pitch_date)
    if not opts:
        return None, "SEC lists no 10-Q or 10-K for this company."
    f = opts[0]
    if f.filed <= pitch_date:
        return f, (f"No 10-Q or 10-K has been filed since the pitch ({pitch_date}) yet. The latest is the "
                   f"{f.form} filed {f.filed}, which the pitch may already use.")
    if f.form.startswith("10-K"):
        return f, (f"The newest quarter ({f.period or '?'}) ends the fiscal year, so it is in the 10-K filed "
                   f"{f.filed} (the year and its fourth quarter).")
    return f, f"The newest quarter is the 10-Q for the period ended {f.period or '?'} (filed {f.filed})."


def results_8k(fs: list, filing: S.Filing) -> Optional[S.Filing]:
    """The earnings release 8-K (item 2.02) for the same quarter: the one filed closest to the 10-Q or 10-K,
    from about two months before it to ten days after."""
    day = dt.date.fromisoformat(filing.filed)
    lo = (day - dt.timedelta(days=RELEASE_BEFORE)).isoformat()
    hi = (day + dt.timedelta(days=RELEASE_AFTER)).isoformat()
    near = [f for f in fs if f.form.startswith("8-K") and "2.02" in (f.items or "") and lo <= f.filed <= hi]
    if not near:                                     # Organon, being bought: its quarter's figures under item 7.01
        return next((f for f in fs if f.form.startswith("8-K") and {"7.01", "9.01"} <= set((f.items or "").split(","))
                     and f.filed == filing.filed), None)
    return min(near, key=lambda f: abs((dt.date.fromisoformat(f.filed) - day).days))


def events_since(fs: list, pitch_date: str, release: Optional[S.Filing] = None) -> list:
    """The 8-Ks filed since the pitch, newest first, without the earnings release (it is read on its own)."""
    return [f for f in fs if f.form.startswith("8-K") and f.filed > pitch_date
            and (release is None or f.acc != release.acc)]


def release_document(cik, release: S.Filing, company: str = "", cache=None,
                     download: Optional[Callable[[str], bytes]] = None) -> Optional[D.Document]:
    """The earnings release (exhibit 99.1 of the results 8-K)."""
    cache = cache or S.CACHE
    names = S._exhibits_all(int(cik), release, cache, download)
    if not names:
        return None
    doc = S._exhibit_doc(int(cik), release, names[0], "earnings", cache, download)
    doc.name = f"{company.strip() or 'Company'} earnings release {release.filed} (SEC EDGAR)"
    doc.type_guessed = doc.date_guessed = False
    return doc


def filing_pages(doc: D.Document, limit: int = MAX_FILING_PAGES) -> list:
    """The pages of the 10-Q or 10-K that bear on a bond: MD&A (results, outlook, liquidity), the debt note and
    pages about debt, refinancing and covenants, and the risk factors (a 10-Q's are short: all of them; a 10-K's:
    the ones about debt, leverage and liquidity)."""
    mdna = D.mdna_pages(doc)
    items = D.item_pages(doc)
    debt = [p.number for p in doc.pages if not p.empty and len(DEBT_WORDS.findall(p.text)) >= 2]
    risk = []
    start = items.get("1a")
    if start:
        stop = min((v for k, v in items.items() if v > start), default=doc.page_count + 1)
        pages = [n for n in range(start, stop) if doc.page(n) and not doc.page(n).empty]
        risk = pages if doc.doc_type == "10q" else [n for n in pages if RISK_WORDS.search(doc.page(n).text)]
    keep = []
    for group, cap in ((mdna, 24), (debt, 12), (risk, 6)):
        for n in group:
            if n not in keep and sum(1 for k in keep if k in group) < cap:
                keep.append(n)
    if not keep:                                          # no item headings found: the first pages
        keep = [p.number for p in doc.pages if not p.empty][:limit]
    return sorted(keep)[:limit]


# ------------------------------------------------------------------------------------------- the bond's name
def security_of(bond: str) -> str:
    """"7.125% Senior Notes due 2031" -> "Senior Notes"."""
    s = re.sub(r"\d{1,2}(?:\.\d+)?\s*%|\b(?:due|maturing)\b.*$|\b20\d\d\b|\(.*?\)", " ", bond or "", flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" ,;:-")


def bond_name(coupon: Optional[float], security: str, year: Optional[int]) -> str:
    """The other way round: the coupon, the security and the maturity year as one name."""
    return " ".join(x for x in (f"{coupon:.3f}%" if coupon else "", (security or "").strip() or "Notes",
                                f"due {year}" if year else "") if x)


def due_date(year: int, known: tuple = (), today: Optional[dt.date] = None) -> dt.date:
    """The maturity date for the yields: an exact date found for that year, else the middle of the year."""
    exact = next((d for d in known if d and d.year == year), None)
    middle = dt.date(year, 6, 30)
    return exact or (middle if middle > (today or dt.date.today()) else dt.date(year, 12, 31))


def deck_price(docs: list) -> tuple:
    """(price, "slide 3 of deck.pptx") the pitch itself prints as the bond's price, or (None, "")."""
    from types import SimpleNamespace

    from . import deck_report
    for d in docs:
        try:
            vals, where = deck_report.facts_of(SimpleNamespace(titles=[], slides=lambda d=d: [(p.number, "", p.text) for p in d.pages]))
            if vals.get("price"):
                return float(vals["price"]), f"{'slide' if d.doc_type == 'pitch_deck' else 'page'} {where['price']} of {d.name}"
        except ValueError:
            continue
    return None, ""


# ------------------------------------------------------------------------------------------- price and yield

@dataclass
class Market:
    coupon: float
    maturity: dt.date
    calls: list
    pitch_date: dt.date
    today: dt.date
    pitch: Optional[bm.Yields]
    now: Optional[bm.Yields]
    call_today: Optional[bm.Yields] = None      # now, when a call today is the worst case (its yield holds a month)

    @property
    def price_change(self) -> Optional[float]:
        return None if not (self.pitch and self.now) else self.now.clean - self.pitch.clean

    @property
    def ytw_change_bp(self) -> Optional[float]:
        return None if not (self.pitch and self.now) else (self.now.ytw - self.pitch.ytw) * 10000

    @property
    def ytm_change_bp(self) -> Optional[float]:
        return None if not (self.pitch and self.now) else (self.now.ytm - self.pitch.ytm) * 10000

    def readings(self) -> list:
        """Plain sentences: what the move means for the fund."""
        out = []
        if self.pitch and self.now:
            d = self.price_change
            bp = self.ytw_change_bp
            if abs(d) < 0.125:
                out.append(f"The price is about where it was at the pitch ({self.now.clean:.2f}).")
            elif d > 0:
                out.append(f"The price rose {d:.2f} points ({self.pitch.clean:.2f} to {self.now.clean:.2f}): a "
                           f"gain for the fund, and the yield to worst " + (f"fell {abs(bp):.0f} bp, so the bond is less "
                           "cheap than when we pitched it." if bp < 0 else
                           f"rose {abs(bp):.0f} bp even so: the bond is closer to its call or maturity."))
            else:
                out.append(f"The price fell {abs(d):.2f} points ({self.pitch.clean:.2f} to {self.now.clean:.2f}): "
                           f"a loss on paper, and the yield to worst " + (f"rose {abs(bp):.0f} bp. Either the market sees "
                           "more risk than at the pitch, or rates rose; how the thesis held up says which." if bp > 0 else
                           f"fell {abs(bp):.0f} bp even so: the price is drifting toward its call price or par."))
            if self.pitch.worst.split()[0] != self.now.worst.split()[0]:
                out.append(f"The worst case moved from {self.pitch.worst} to {self.now.worst}: the market now "
                           + ("prices the bond to be called early." if self.now.worst.startswith("call") else
                              "prices the bond to run to maturity."))
            if self.pitch.spread_bp is not None and self.now.spread_bp is not None:
                s = self.now.spread_bp - self.pitch.spread_bp
                out.append(f"The spread to Treasuries {'widened' if s > 0 else 'tightened'} {abs(s):.0f} bp "
                           f"({self.pitch.spread_bp:.0f} to {self.now.spread_bp:.0f} bp): "
                           + ("the market asks more for this company's risk." if s > 0 else
                              "the market asks less for this company's risk."))
        elif self.pitch and not self.now:
            out.append("Enter today's price to see the change since the pitch.")
        if self.call_today is not None:
            out.append(f"Callable now and priced above the call price: if the company called it today (paid "
                       f"{bm.NOTICE_DAYS} days out at {self.call_today.worst_price:.2f}), the yield would be "
                       f"{self.call_today.ytw * 100:.2f}%. The yields above run to the next call date or maturity, so "
                       "the change since the pitch compares like with like.")
        return out


def market_change(coupon: float, maturity: dt.date, calls_text: str, pitch_date: dt.date,
                  pitch_price: Optional[float], price_now: Optional[float], today: Optional[dt.date] = None,
                  treasuries_pitch: Optional[dict] = None, treasuries_now: Optional[dict] = None) -> Market:
    """Yields at the pitch and now from the clean prices, the coupon, maturity and call schedule (bond_math)."""
    today = today or dt.date.today()
    calls = bm.parse_calls(calls_text or "", maturity)

    def y(px, day, curve, call_today=False):
        """Over months, a call today's yield (it holds for a month) can't be set against a yield over years: the
        pitch and now are compared to the next call date or maturity; a call today is reported on its own."""
        if not px:
            return None
        try:
            return bm.yields(float(px), coupon, maturity, calls, trade=day, treasuries=curve, call_today=call_today)
        except (ValueError, ZeroDivisionError, IndexError, KeyError, TypeError):
            return None
    ct = y(price_now, today, treasuries_now, call_today=True)
    ct = ct if ct is not None and ct.worst.startswith(bm.CALL_TODAY) else None
    return Market(coupon, maturity, calls, pitch_date, today, y(pitch_price, pitch_date, treasuries_pitch),
                  y(price_now, today, treasuries_now), ct)


# ------------------------------------------------------------------------------------------- call likelihood

@dataclass
class CallOdds:
    level: str                    # High / Medium / Low / No call
    reasons: list = field(default_factory=list)
    year1: Optional[float] = None             # the chance of a call within a year, 0 to 1
    year2: Optional[float] = None             # within two years
    notice: Optional[tuple] = None            # (sentence, document, page): the company says it is redeeming the bond

    @property
    def words(self) -> str:
        """"Medium (24%)", for a table's cell."""
        return "Announced" if self.notice else self.level if self.year1 is None else f"{self.level} ({self.year1:.0%})"


LEVELS = ("No call", "Low", "Medium", "High")


def call_odds(coupon: float, maturity: dt.date, calls: list, y: Optional[bm.Yields],
              day: Optional[dt.date] = None, index: Optional[float] = None) -> CallOdds:
    """How likely the company is to call the bond within a year and two, from how often bonds like it were called in
    2020-2026 (engine/call_chance). index: the high yield market's yield that day (%, FRED), when known.
    An estimate: the company's own words (call_notice, and the AI's reading of the call) can override it."""
    day = day or dt.date.today()
    if not calls:
        return CallOdds("No call", ["No call schedule entered (or the bond has only a make-whole call, which is "
                                    "rarely used because it costs the company the full value of the coupons)."])
    if y is None:
        return CallOdds("Low", ["No price: the call likelihood needs the bond's price."])
    one, two = call_chance.chance(y.clean, coupon, maturity, calls, day, index)
    wait, price = call_chance.next_call(calls, day)
    reasons = [f"About a {one:.0%} chance of a call within a year{'' if two is None else f' and {two:.0%} within two'}, going by how often bonds "
               "like it were called in 2020-2026."]
    gap = y.clean - price
    side = "at" if abs(gap) < 0.05 else f"{abs(gap):.2f} {'above' if gap > 0 else 'below'}"
    reasons.append(f"It trades at {y.clean:.2f}, {side} its {'current' if wait <= 0 else 'first'} call price of {price:g}"
                   + ("." if wait <= 0 else f" (callable from {calls[0][0].isoformat()})."))
    years = (maturity - day).days / 365.25
    reasons.append(f"It has {years:.1f} years left: " + ("companies usually refinance at this stage." if years < 3.5 else
                                                          "most companies wait until about three years before maturity."))
    diff = coupon - call_chance.market_yield(day, index)
    reasons.append(f"Its {coupon:g}% coupon is " + ("about what similar new bonds pay, so refinancing saves little."
                   if abs(diff) < 0.5 else f"about {abs(diff):.1f} points {'above' if diff > 0 else 'below'} what similar "
                   f"bonds yield, so refinancing would {'save' if diff > 0 else 'cost'} the company money."))
    return CallOdds(call_chance.level_of(one), reasons, one, two)


def announced(odds: CallOdds, coupon: float, maturity: dt.date, docs: list) -> CallOdds:
    """The call likelihood once the new filings are read: High when one says the bond is being redeemed."""
    got = call_chance.call_notice(coupon, maturity.year, docs)
    if got is None:
        return odds
    return CallOdds("High", [f"The company says so: \"{got[0]}\" ({got[1]}, page {got[2]})."] + odds.reasons,
                    odds.year1, odds.year2, got)


def call_reading(before: CallOdds, after: CallOdds) -> str:
    """One sentence: how the call likelihood moved, and what it means for the fund's upside."""
    if before.level == after.level:
        return f"Call likelihood unchanged: {after.level}." if before.year1 is None or after.year1 is None else \
            f"Call likelihood still {after.level} (a {before.year1:.0%} chance within a year at the pitch)."
    up = LEVELS.index(after.level) > LEVELS.index(before.level)
    return (f"Call likelihood {'rose' if up else 'fell'} from {before.level} to {after.level}: "
            + ("an early call caps the price near the call price and cuts the years of coupon we collect."
               if up else "the bond is more likely to run longer, so price upside is less capped."))


# ------------------------------------------------------------------------------------------- the AI file

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are a credit analyst for CREDIT, a student fund that owns high yield corporate bonds. Our team pitched the
bond below; the pitch deck and pitch report follow. Since then the company has reported a new quarter. Your job:
explain how OUR ARGUMENT has changed. Do not describe the company: say what each change means for us as
bondholders (better or worse for repayment, and why).

The file holds, each part marked <document file="..."> with its pages marked <page number="N">:
- OUR PITCH: the deck (one page per slide) and the report. Read the thesis, the reasons, the risks we named and
  the numbers we relied on.
- THE NEW QUARTER: the 10-Q or 10-K, the earnings release and, when provided, the earnings call transcript.
- EVENTS SINCE THE PITCH: the 8-Ks filed since then (a list, and the text of the ones that matter most).
- THE APP'S NUMBERS: price, yields and call likelihood at the pitch and now, worked out by the app. Use them as
  given; do not redo them.

If no earnings call transcript is included and you can search the web, find the transcript of the call for this
quarter and use it; mark those sources with "file": "web" and give the web page instead of a page number. If you
cannot, say so in "not_found".

Reply with ONE JSON object, in one ```json code block, and nothing else:
{
  "company": "the company",
  "analysts": ["each analyst's name as the pitch lists it"],
  "industry": "the company's industry, in a few words",
  "bond": "the bond, e.g. 7.125% senior notes due 2031",
  "rating": "the bond's (else the company's) ratings as of now and nothing else: Moody's / S&P / Fitch, in that order,
             e.g. Ba1 / BB+ / NR (NR: not rated by that agency)",
  "rating_change": {"what": "only if a rating or its outlook changed since the pitch: one or two sentences on who changed
                    it, from what to what, when and why; else empty",
                    "sources": [{"file": "...", "page": 3, "quote": "..."}]},
  "business": "one or two sentences: what the company does and where its revenue comes from, as the pitch says",
  "pitch_date": "the pitch's date as the pitch prints it",
  "new_period": "the quarter just reported, e.g. Q4 2026 (10-K for fiscal 2026)",
  "pitch_call": "Buy | Hold | Sell, as the pitch made it",
  "thesis_summary": "our thesis in one or two sentences, as the pitch argued it",
  "headline": "one sentence: has the argument changed, and the single biggest reason",
  "thesis_now": "two or three sentences: how the same thesis reads after this quarter, what in it changed and why",
  "thesis_changed": "no | partly | yes",
  "thesis_points": [
    {"point": "one reason of the pitch, in a few words",
     "status": "stronger | holds | weaker | broken",
     "evidence": "what the new quarter shows, with the numbers, and what it means for us",
     "sources": [{"file": "...", "page": 3, "quote": "copied word for word"}]}
  ],
  "metrics": [
    {"name": "e.g. Adjusted EBITDA (LTM), net leverage, FCCR, liquidity, free cash flow, secured debt",
     "at_pitch": "the figure the pitch used", "now": "the new figure", "reading": "better | worse | same for us, and why",
     "sources": [{"file": "...", "page": 3, "quote": "..."}]}
  ],
  "quarter_results": [
    {"name": "Revenue, Adjusted EBITDA, free cash flow, interest expense... (three to five)",
     "year_ago": "the same quarter a year earlier", "now": "this quarter, in the same unit",
     "sources": [{"file": "...", "page": 3, "quote": "..."}]}
  ],
  "deep_dive": [
    {"topic": "one thing this quarter changed, in a few words",
     "finding": "two or three sentences: what moved, with the numbers; what caused it; and what it does to the cash,
                 debt or coverage behind our bond",
     "sources": [{"file": "...", "page": 3, "quote": "..."}]}
  ],
  "risks": [
    {"risk": "a risk the pitch named, or a new one",
     "status": "new | worse | unchanged | mitigated | resolved",
     "what_changed": "what the new filings show",
     "credit_impact": "what it means for repayment of our bond",
     "mitigant": "what the pitch said protects us from this risk (for a new risk: what protects us now, or none)",
     "mitigant_status": "stronger | holds | weaker | gone | new | none",
     "mitigant_now": "how that protection looks after this quarter, with the numbers",
     "sources": [{"file": "...", "page": 3, "quote": "..."}]}
  ],
  "events": [
    {"date": "YYYY-MM-DD", "event": "a deal, new debt, refinancing, rating action, guidance change, management change...",
     "impact": "positive | negative | neutral", "why": "what it does to our bond (ranking, leverage, cash, call)",
     "sources": [{"file": "...", "page": 3, "quote": "..."}]}
  ],
  "call_comment": {"what_management_said": "anything about refinancing, redeeming or repaying debt, or capital
                   allocation that bears on our bond being called", "effect": "raises | lowers | no change to the
                   app's call likelihood, and why", "sources": [{"file": "...", "page": 3, "quote": "..."}]},
  "confidence": {"direction": "higher | unchanged | lower", "why": ["each thing that changes our confidence"]},
  "decision": {"supports": ["each fact from this quarter that supports the pitch's call"],
               "against": ["each fact from this quarter that cuts against the pitch's call"]},
  "recommendation": {"action": "Sell | Hold | Add", "why": "one or two sentences: the reason, for a fund that already
                     owns the bond (Add = buy more)"},
  "watch_next": ["what to check at the next quarter"],
  "not_found": ["what you looked for and could not find"]
}

Rules:
- Every claim about the company needs a source: the file name exactly as on its <document> line, the page number,
  and a quote copied word for word from that page that contains the numbers it supports. A claim from our pitch
  cites the pitch; a claim about now cites the new filings.
- Cover every reason and every risk the pitch names, even when nothing changed (then status holds / unchanged).
- Compare like with like: if the pitch used last-twelve-months figures, use last-twelve-months figures now.
- Interpret, don't describe: each "evidence", "reading", "credit_impact" and "why" says whether it is good or bad
  for us and why.
- "deep_dive" holds three to five topics, the biggest first: the changes that matter most to our bond, not a list of
  results. Do not repeat the same sentence in two places.
- Your opinion on whether to sell, hold or add goes ONLY in "recommendation". Everywhere else give the facts and what
  they mean for repayment, with no advice on what to do with the bond.
- Do not invent numbers. If a figure is not in the documents, leave it out and list it in "not_found".
"""

PASTE_MESSAGE = ("I have attached a file that starts with instructions for you. Follow them and reply with the JSON "
                 "object only, in one ```json code block.")


def _block(doc: D.Document, pages: Optional[list] = None, cap: int = MAX_DOC_CHARS) -> str:
    nums = pages if pages is not None else [p.number for p in doc.pages if not p.empty]
    body, used = [], 0
    for n in nums:
        p = doc.page(n)
        if p is None or not p.text.strip():
            continue
        chunk = f'<page number="{n}">\n{p.text.strip()}\n</page>\n'
        if used + len(chunk) > cap:
            body.append(f"(pages after {n - 1} left out to keep the file a size one chat can read)\n")
            break
        body.append(chunk)
        used += len(chunk)
    label = D.TYPE_LABELS.get(doc.doc_type, doc.doc_type.replace("_", " "))
    return f'<document file="{doc.name}" type="{label}" date="{doc.date or "?"}">\n' + "".join(body) + "</document>\n"


def numbers_block(bond: str, market: Market, before: CallOdds, after: CallOdds) -> str:
    def yl(y):
        if y is None:
            return "not given"
        s = f"clean price {y.clean:.2f}, yield to maturity {y.ytm * 100:.2f}%, yield to worst {y.ytw * 100:.2f}% ({y.worst})"
        return s + (f", spread {y.spread_bp:.0f} bp over the {y.treasury}" if y.spread_bp is not None else "")
    lines = [f"Bond: {bond}, coupon {market.coupon:.3f}%, maturity {market.maturity.isoformat()}",
             "Call schedule: " + ("; ".join(f"{d.isoformat()} at {p:.3f}" for d, p in market.calls) or "none entered"),
             f"At the pitch ({market.pitch_date.isoformat()}): {yl(market.pitch)}",
             f"Now ({market.today.isoformat()}): {yl(market.now)}"]
    if market.price_change is not None:
        lines.append(f"Change: price {market.price_change:+.2f} points, yield to worst {market.ytw_change_bp:+.0f} bp")
    lines += [f"Call likelihood at the pitch: {before.level}. " + " ".join(before.reasons),
              f"Call likelihood now: {after.level}. " + " ".join(after.reasons)]
    return "<app_numbers>\n" + "\n".join(lines) + "\n</app_numbers>\n"


def reading_file(pitch_docs: list, filing: Optional[D.Document], release: Optional[D.Document],
                 transcript: Optional[D.Document], events: list, event_docs: list, numbers: str,
                 extra: list = ()) -> str:
    """The one file for the team's AI chat. extra: the new quarter's other documents the team uploaded (an investor
    presentation, an earnings release), read after the transcript."""
    parts = [INSTRUCTIONS, "\n=== OUR PITCH ===\n"]
    parts += [_block(d) for d in pitch_docs]
    parts.append("\n=== THE NEW QUARTER ===\n")
    if filing is not None:
        parts.append(_block(filing, filing_pages(filing)))
    if release is not None:
        parts.append(_block(release))
    if transcript is not None:
        parts.append(_block(transcript))
    else:
        parts.append("(No earnings call transcript was provided: search the web for it if you can, as the "
                     "instructions say.)\n")
    parts += [_block(d) for d in extra]
    parts.append("\n=== EVENTS SINCE THE PITCH ===\n")
    parts.append("8-Ks filed since the pitch: " + ("; ".join(f.label() for f in events) if events else "none") + "\n")
    parts += [_block(d, cap=30_000) for d in event_docs]
    parts.append("\n=== THE APP'S NUMBERS ===\n" + numbers)
    return "".join(parts)


def key_events(events: list, limit: int = MAX_EVENT_8KS) -> list:
    """The 8-Ks since the pitch whose text the AI should read: the credit ones (deals, new debt, defaults,
    impairments) first, newest first."""
    credit = S.credit_8ks(events)
    rest = [f for f in events if f not in credit and not set(i.strip() for i in f.items.split(",")) <= {"9.01",
                                                                                                    "5.07"}]
    return (credit + rest)[:limit]


# ------------------------------------------------------------------------------------------- the reply

STATUS_THESIS = ("stronger", "holds", "weaker", "broken")
STATUS_RISK = ("new", "worse", "unchanged", "mitigated", "resolved")
SECTIONS = ("thesis_points", "metrics", "risks", "events")


@dataclass
class Source:
    file: str
    page: Optional[int]
    quote: str
    check: str = ""               # found / found on another page / not found / web / no such file


@dataclass
class Update:
    raw: dict
    sources: list                 # every Source, checked
    problems: list

    def get(self, key, default=None):
        return self.raw.get(key, default)

    def items(self, section: str) -> list:
        v = self.raw.get(section)
        return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []

    @property
    def checked(self) -> tuple:
        """(quotes found, quotes looked up) among the quotes from the files the app gave."""
        mine = [s for s in self.sources if s.check not in ("web",)]
        return sum(1 for s in mine if s.check.startswith("found")), len(mine)


class ReplyError(ValueError):
    pass


def _match(name: str, docs: list) -> Optional[D.Document]:
    n = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    if not n:
        return None
    for d in docs:
        if re.sub(r"[^a-z0-9]", "", d.name.lower()) == n:
            return d
    hits = [d for d in docs if n in re.sub(r"[^a-z0-9]", "", d.name.lower())
            or re.sub(r"[^a-z0-9]", "", d.name.lower()) in n]
    return hits[0] if len(hits) == 1 else None


def _sources_of(obj) -> list:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "sources" and isinstance(v, list):
                out += [s for s in v if isinstance(s, dict)]
            else:
                out += _sources_of(v)
    elif isinstance(obj, list):
        for v in obj:
            out += _sources_of(v)
    return out


def read_reply(text: str, docs: list) -> Update:
    """The AI's JSON, every quote looked up on its page in the documents the app gave it."""
    if not (text or "").strip():
        raise ReplyError("The reply box is empty.")
    if "INSTRUCTIONS FOR THE AI" in text:
        raise ReplyError("This is the file the app made for the AI, not the AI's reply. Attach the file in your AI "
                         "chat, send the message, and paste back what the AI writes (it starts with {).")
    objs = [o for o in seg.json_objects(text) if any(k in o for k in ("thesis_points", "headline", "risks"))]
    if not objs:
        if text.count("{") > text.count("}"):
            raise ReplyError("The reply stops partway through (the AI probably ran out of room). Ask it: "
                             "\"Please continue the JSON exactly where you stopped.\" and paste both parts.")
        raise ReplyError("The pasted text has no answer in the format the instructions ask for (a JSON object with "
                         "\"thesis_points\").")
    raw = objs[-1]
    problems = []
    for key in ("thesis_points", "risks"):
        if not isinstance(raw.get(key), list) or not raw.get(key):
            problems.append(f"The AI gave no \"{key}\": ask it to cover every reason and risk of the pitch.")
    if str(raw.get("thesis_changed", "")).lower() not in ("no", "partly", "yes"):
        problems.append("The AI did not say whether the thesis changed (no / partly / yes).")
    sources = []
    for s in _sources_of(raw):
        page = s.get("page")
        try:
            page = int(page) if page not in (None, "") else None
        except (TypeError, ValueError):
            page = None
        src = Source(str(s.get("file") or ""), page, str(s.get("quote") or ""))
        if src.file.lower() == "web" or src.file.lower().startswith("http"):
            src.check = "web"
        else:
            doc = _match(src.file, docs)
            if doc is None:
                src.check = "no such file"
            else:
                res, pages = D.check_citation(src.quote, page, doc)
                src.check = {D.FOUND: "found", D.OTHER_PAGE: f"found on page {', '.join(map(str, pages))}"
                             }.get(res, "not found")
                src.file = doc.name
        sources.append(src)
    bad = [s for s in sources if s.check in ("not found", "no such file")]
    if bad:
        problems.append(f"{len(bad)} of {len(sources)} quotes could not be found where the AI says: treat those "
                        "claims as unchecked.")
    figures = [m for k in ("metrics", "quarter_results") if isinstance(raw.get(k), list) for m in raw[k]]
    loose = list(dict.fromkeys(str(m.get("name") or "a figure") for m in figures if isinstance(m, dict) and
                               _not_quoted(m)))
    if loose:
        problems.append("The new figure is not in the quote given for it, so check it yourself (the AI may have worked "
                        f"it out, or misread it): {', '.join(loose)}.")
    return Update(raw, sources, problems)


def _not_quoted(metric: dict) -> bool:
    """Whether a key number's new figure is missing from every quote given for it: a real quote can still sit beside a
    wrong number. A figure given in another unit ($1.2bn for 1,204 million) counts when it is the same after rounding."""
    first = re.search(r"\d[\d,]*\.?\d*", str(metric.get("now") or ""))
    from_ = _sources_of(metric)
    quotes = " ".join(str(s.get("quote") or "") for s in from_)
    if not first or not quotes or any(re.match(r"web$|http", str(s.get("file") or ""), re.I) for s in from_):
        return False                                         # (a web page's quote is marked as not checked already)
    text = first.group(0).replace(",", "").rstrip(".")
    want, places = float(text), len(text.partition(".")[2])
    said = [float(x.replace(",", "").rstrip(".")) for x in re.findall(r"\d[\d,]*\.?\d*", quotes)]
    return not any(abs(round(x * k, places) - want) < 1e-9 for x in said for k in (1, 1e-3, 1e3, 1e-6, 1e6))


# ------------------------------------------------------------------------------------------- the opinion

ACTIONS = {"sell": "Sell", "hold": "Hold", "add": "Add more", "buy": "Add more"}
_WHO = r"(?:we|i|you|credit|(?:the|our) (?:team|fund))"
_ADVICE = re.compile(rf"\b{_WHO}(?: \w+)? (?:should|would|could|must|can)(?: \w+)? (?:sell|hold|add|buy|keep|trim|reduce|exit|"
                     r"increase|stay|recommend|suggest|advise)\b"
                     rf"|\b{_WHO}(?: \w+)? (?:recommend|suggest|advise)\b"
                     r"|\b(?:recommend(?:ation|ed)?|suggest(?:ed|ion)?)(?: is)?:? (?:to |a |an )?(?:sell|hold|add|buy)\b"
                     r"|\bour (?:recommendation|advice|suggestion)\b"
                     r"|^(?:sell|hold|add|buy)(?: more)?\b(?=[:.,]| (?:the|this|our|it)\b)", re.I)


def _sentences(text) -> list:
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"$(])", str(text or "").strip()) if s]


_MOODYS = r"(?:Aaa|Aa[1-3]|A[1-3]|Baa[1-3]|Ba[1-3]|B[1-3]|Caa[1-3]|Ca)"
_SP = r"(?:AAA|AA[+-]?|A[+-]|BBB[+-]?|BB[+-]?|B[+-]?|CCC[+-]?|CC|D|NR|WR)"
_GRADE = re.compile(rf"(?<![A-Za-z0-9&])({_MOODYS}|{_SP})(?![A-Za-z0-9+&-])")
_AGENCY = re.compile(r"(moody)|(s&p|standard (?:&|and) poor)|(fitch)", re.I)
_MOVED = re.compile(r"\b(?:from|to|now|since|upgrad\w*|downgrad\w*|rais\w*|cut|lower\w*|affirm\w*|was|were|after)\b", re.I)


def ratings(u: Update) -> str:
    """Only the ratings, "Ba1 / BB+ / BBB-" (Moody's / S&P / Fitch). A reply saved before the ratings were asked for on
    their own can hold a sentence; the ratings in it are read, a later change ("raised to Ba1") over the first ones."""
    text = str(u.get("rating") or "").strip()
    got = [None, None, None]
    for m in _GRADE.finditer(text):
        grade, before, after = m.group(1), text[:m.start()], text[m.end():]
        if re.search(r"\bfrom\s*$", before, re.I):               # what it was
            continue
        clause = re.split(r"[;,()/.]|\band\b", before)[-1]
        behind = re.match(r"\s*(?:\(|by |from )?\s*(moody|s&p|standard|fitch)", after, re.I)
        named = [n for n in _AGENCY.finditer(clause)] or ([_AGENCY.search(after)] if behind else [])
        who = next(i for i, x in enumerate(named[-1].groups()) if x) if named and named[-1] else None
        moved = bool(_MOVED.search(before))
        if re.fullmatch(_MOODYS, grade):
            who = 0
        elif who is None:
            free = [i for i in ((0, 1, 2) if grade in ("NR", "WR") else (1, 2)) if got[i] is None]
            if moved and got[1] and not got[2]:
                who = 1                                           # one letter rating, changed
            elif free and not moved or free and free[0] == 1:
                who = free[0]
            else:
                continue                                          # cannot tell whose it is
        if got[who] is None or moved:
            got[who] = grade
    while got and got[-1] is None:
        got.pop()
    return " / ".join(g or "–" for g in got)


def rating_change(u: Update) -> str:
    """What happened to the ratings since the pitch, or ""; an older reply says it beside the ratings themselves."""
    r = u.get("rating_change")
    if isinstance(r, dict):
        r = r.get("what")
    if r:
        return "" if re.match(r"(?i)\s*(none|no change|no rating change|unchanged|n/?a|empty)\b", str(r)) else str(r).strip()
    old = str(u.get("rating") or "").strip()
    return old if re.search(r"(?i)upgrad|downgrad|rais|cut\b|lower|outlook|\bnow\b", old) else ""


def _same_number(name) -> str:
    """A figure's name without its period or spelling, so "Adj. EBITDA (LTM)" and "Adjusted EBITDA" meet."""
    t = re.sub(r"\([^)]*\)", " ", str(name or "").lower())
    t = re.sub(r"\badj\b\.?", "adjusted", t)
    t = re.sub(r"\bfcf\b", "free cash flow", t)
    t = re.sub(r"\b(ltm|ttm|total|quarterly|quarter|q[1-4]|fy)\b", " ", t)
    return " ".join(re.findall(r"[a-z&]+", t))


def key_numbers(u: Update) -> list:
    """One list of every key number: the pitch's figure and the new one, with the quarter against a year ago on the same
    row when the AI gave both. Each: name, at_pitch, now, year_ago, quarter, reading, sources."""
    rows = [dict(name=x.get("name", ""), at_pitch=x.get("at_pitch"), now=x.get("now"), year_ago=None, quarter=None,
                 reading=x.get("reading"), sources=list(x.get("sources") or [])) for x in u.items("metrics")]
    for q in u.items("quarter_results"):
        same = [r for r in rows if r["quarter"] is None and _same_number(r["name"]) == _same_number(q.get("name"))]
        row = next((r for r in same if str(r["now"]).strip() == str(q.get("now")).strip()), same[0] if same else None)
        if row is None:
            row = dict(name=q.get("name", ""), at_pitch=None, now=None, reading=None, sources=[])
            rows.append(row)
        row.update(year_ago=q.get("year_ago"), quarter=q.get("now") or "")
        row["sources"] = row["sources"] + list(q.get("sources") or [])
    return rows


def opinion(u: Update) -> tuple:
    """("Sell" / "Hold" / "Add more" or "", why in at most two sentences): shown on screen only, never in the report.
    Replies saved before the recommendation was asked for hold it under call_check."""
    r = u.get("recommendation") if isinstance(u.get("recommendation"), dict) else {}
    old = u.get("call_check") if isinstance(u.get("call_check"), dict) else {}
    said = str(r.get("action") or old.get("suggested") or "").strip().lower()
    word = re.match(r"[a-z]*", said).group(0)
    return ACTIONS.get(word, ""), " ".join(_sentences(r.get("why") or old.get("why"))[:2])


def no_advice(text) -> str:
    """The text without any sentence that says what to do with the bond (the report holds no opinion)."""
    return " ".join(s for s in _sentences(text) if not _ADVICE.search(s))


# ------------------------------------------------------------------------------------------- the memo

def memo(u: Update, market: Market, before: CallOdds, after: CallOdds, company: str, bond: str,
         filing_label: str = "") -> str:
    g = u.get
    lines = [f"QUARTERLY PITCH UPDATE: {company}, {bond}", f"Pitch: {g('pitch_date') or market.pitch_date} "
             f"({g('pitch_call') or 'call not stated'}). New quarter: {g('new_period') or filing_label}.", "",
             f"Headline: {g('headline') or ''}",
             f"Thesis changed: {g('thesis_changed') or '?'}. Confidence: "
             f"{(g('confidence') or {}).get('direction', '?')}.", ""]
    lines.append("PRICE, YIELD AND CALL")
    lines += [f"- {r}" for r in market.readings()]
    lines.append(f"- {call_reading(before, after)}")
    lines += [f"  {r}" for r in after.reasons]
    cc = g("call_comment") or {}
    if isinstance(cc, dict) and cc.get("what_management_said"):
        lines.append(f"- Management: {cc['what_management_said']} ({cc.get('effect', '')})")
    if rating_change(u):
        lines.append(f"- Ratings: {rating_change(u)}")
    lines += ["", "THESIS POINTS"]
    for t in u.items("thesis_points"):
        lines.append(f"- [{str(t.get('status', '?')).upper()}] {t.get('point', '')}: {t.get('evidence', '')}")
    lines += ["", "KEY NUMBERS"]
    for m in u.items("metrics"):
        lines.append(f"- {m.get('name', '')}: {m.get('at_pitch', '?')} -> {m.get('now', '?')}. {m.get('reading', '')}")
    lines += ["", "RISKS"]
    for r in u.items("risks"):
        lines.append(f"- [{str(r.get('status', '?')).upper()}] {r.get('risk', '')}: {r.get('what_changed', '')} "
                     f"{r.get('credit_impact', '')}")
    lines += ["", "EVENTS SINCE THE PITCH"]
    for e in u.items("events") or [{"event": "none reported"}]:
        lines.append(f"- {e.get('date', '')} {e.get('event', '')} ({e.get('impact', '')}): {e.get('why', '')}")
    conf = g("confidence") or {}
    if isinstance(conf, dict) and conf.get("why"):
        lines += ["", "WHAT CHANGES OUR CONFIDENCE"] + [f"- {w}" for w in conf["why"]]
    if g("watch_next"):
        lines += ["", "WATCH NEXT QUARTER"] + [f"- {w}" for w in g("watch_next")]
    found, total = u.checked
    lines += ["", f"Sources: {found} of {total} quotes found on their pages by the app."]
    return "\n".join(lines)


def to_json(u: Update) -> str:
    return json.dumps(u.raw, indent=1)
