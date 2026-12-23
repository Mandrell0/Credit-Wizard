"""The pitch report from the team's own slide deck (the "Build it from your own slide deck" option).

The team uploads the pitch deck it already made (PowerPoint .pptx, or a PDF of the slides). The app then:

    read(data, name)          -> Deck      one page per slide (every text box, table cell and speaker note), with
                                           each slide's title
    pull(deck)                -> Pulled    what the report needs, found in the slides by the app itself (no AI, no
                                           key, instant): the company and bond, the analysts, the call, the bond's
                                           terms, the paragraphs (company, revenue, industry, management, ...), the
                                           thesis, the risks and mitigants, recent events, and FCCR, net leverage,
                                           recovery and expected loss when the deck shows them
    deck_file(deck, ...)      -> str       OPTIONAL: one file for the team's own AI chat (free, the same route as the
                                           credit story), for decks the app's own reading gets only partly right
    read_reply(text, deck)    -> Pulled    the AI's answer, each quote looked up on its slide
    merge(app, ai)            -> Pulled    the AI's answer where it gave one, the app's own reading elsewhere

The team checks and edits every pulled field on the tab. Then:

    facts_from / team_from / writing_from / story_from / export_from
                                           turn the checked fields into the inputs of the existing pitch report
                                           builder (engine/pitch_report.build), which makes the same two-page PDF.

Nothing is made up: a field the deck does not have stays empty, and the report says "Missing info" there.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
from dataclasses import dataclass, field
from typing import Optional

from . import credit_story as cstory
from . import documents as D
from . import pitch_report as P

PROMPT_VERSION = 1
WORDS = P.WORDS                                   # each paragraph, at most (the report's own limit)
FACT_KEYS = ("security", "coupon", "amount", "maturity", "call_schedule", "price", "ytw", "spread", "ratings")
TEAM_KEYS = ("company", "bond", "analysts", "industry", "call", "scorecard", "scorecard_note")
TEXT_KEYS = P.TEXTS                               # company, revenue, industry, management, ... (the AI's paragraphs)
CASES = ("Base case", "Downside case")
LABELS = {
    "company": "Company", "bond": "Bond", "analysts": "Analysts", "industry": "Industry", "call": "Recommendation",
    "scorecard": "Scorecard rating", "scorecard_note": "What drove the scorecard",
    "security": "Ranking", "coupon": "Coupon", "amount": "Amount", "maturity": "Maturity", "price": "Price",
    "ytw": "Yield to worst", "spread": "Spread (OAS)", "call_schedule": "Call schedule", "ratings": "Agency ratings",
    "texts.company": "What the company is", "texts.revenue": "Where revenue comes from",
    "texts.industry": "Industry", "texts.management": "Management", "texts.capital_allocation": "Capital allocation",
    "texts.outlook": "Outlook to maturity", "texts.outperforms": "Where it outperforms peers",
    "texts.lags": "Where it lags peers",
}


# ------------------------------------------------------------------------------------------------ reading the deck

@dataclass
class Deck:
    doc: D.Document                     # one page per slide, so quotes are checked on their slide
    titles: list                        # each slide's title ("" when it has none)
    kind: str                           # "PowerPoint" or "PDF"

    @property
    def name(self) -> str:
        return self.doc.name

    def slides(self):
        """(number, title, text) for each slide."""
        for p, t in zip(self.doc.pages, self.titles):
            yield p.number, t, p.text


def read(data: bytes, name: str) -> Deck:
    """The deck: a PowerPoint (.pptx) or a PDF of the slides. Anything else gets a plain-English error."""
    head = data[:8]
    if head.startswith(b"%PDF") or data[:1024].lstrip().startswith(b"%PDF"):
        doc = D.read_pdf(data, name)
        doc.doc_type = "pitch_deck"
        doc.date = D.guess_date(" ".join(p.text for p in doc.pages[:2]))
        if len(doc.empty_pages) == doc.page_count:
            raise D.DocumentError(f"{name} has no text on any slide (it is probably pictures of slides). Export "
                                  "it again from PowerPoint or Google Slides as a .pptx or as a PDF with text.")
        try:
            cols = _pdf_lines(data)
        except Exception:                                     # noqa: BLE001  (the plain text still works)
            cols = []
        if len(cols) == doc.page_count:
            gone = set(doc.removed_lines)
            for page, lines in zip(doc.pages, cols):
                kept = [x for x in (re.sub(r"\(cid:\d+\)\s*", "", y).strip() for y in lines)
                        if x and D._line_key(x) not in gone and D._line_key(x.replace(" | ", " ")) not in gone]
                if kept:
                    page.text = "\n".join(kept)
        titles = [_first_line(p.text).replace(" | ", " ") for p in doc.pages]
        return Deck(doc, titles, "PDF")
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        raise D.DocumentError(f"{name} is an old PowerPoint file (.ppt). Open it in PowerPoint and save it as .pptx, "
                              "or export it as a PDF.")
    if not head.startswith(b"PK"):
        raise D.DocumentError(f"{name} is not a PowerPoint (.pptx) or PDF file.")
    from . import pitch_update as pupdate              # the quarterly update reads decks the same way
    doc = pupdate.read_deck(data, name)
    return Deck(doc, _pptx_titles(data, doc), "PowerPoint")


def _pdf_lines(data: bytes) -> list:
    """Each PDF page's lines with a table's cells kept apart ('Coupon | 6.875%'): words further apart than about
    one letter height are in different cells. PDF text otherwise runs a table's cells together."""
    import pdfplumber
    out = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            words = page.extract_words(use_text_flow=False, keep_blank_chars=False)
            rows = []
            for w in sorted(words, key=lambda w: (round(w["top"] / 3), w["x0"])):
                if rows and abs(rows[-1][0] - w["top"]) <= 3:
                    rows[-1][1].append(w)
                else:
                    rows.append([w["top"], [w]])
            lines = []
            for _, ws in rows:
                ws.sort(key=lambda w: w["x0"])
                text = ws[0]["text"]
                for a, b in zip(ws, ws[1:]):
                    gap = b["x0"] - a["x1"]
                    text += (" | " if gap > max(8.0, 1.1 * (a["bottom"] - a["top"])) else " ") + b["text"]
                lines.append(text)
            out.append(lines)
    return out


def _pptx_titles(data: bytes, doc: D.Document) -> list:
    from pptx import Presentation
    out = []
    for slide, page in zip(Presentation(io.BytesIO(data)).slides, doc.pages):
        title = ""
        try:
            if slide.shapes.title is not None:
                title = slide.shapes.title.text_frame.text
        except (AttributeError, KeyError):
            title = ""
        out.append(_words(title) or _first_line(page.text))
    return out


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not line.lower().startswith("speaker notes:"):
            return line[:90]
    return ""


def _words(v) -> str:
    return " ".join(str(v or "").split())


# ------------------------------------------------------------------------------------------------ what was pulled

@dataclass
class Pulled:
    """What the report needs, as found in the deck. Every value is plain text the team can edit."""
    values: dict = field(default_factory=dict)       # TEAM_KEYS + FACT_KEYS -> str
    texts: dict = field(default_factory=dict)        # TEXT_KEYS -> str
    thesis: list = field(default_factory=list)       # [str]
    risks: list = field(default_factory=list)        # [{"risk", "text", "likelihood", "mitigant"}]
    events: list = field(default_factory=list)       # [{"when", "what", "meaning"}]
    figures: dict = field(default_factory=dict)      # see FIGURES below
    where: dict = field(default_factory=dict)        # key -> slide number it came from
    problems: dict = field(default_factory=dict)     # key -> why it did not check out (the AI's reply only)
    by: str = "app"                                  # "app" (the app's own reading) or "ai" (the team's AI)

    def found(self) -> list:
        """The names of what was found, for the tab's summary."""
        out = [LABELS[k] for k in TEAM_KEYS + FACT_KEYS if self.values.get(k)]
        out += [LABELS[f"texts.{k}"] for k in TEXT_KEYS if self.texts.get(k)]
        if self.thesis:
            out.append(f"thesis ({len(self.thesis)})")
        if self.risks:
            out.append(f"risks ({len(self.risks)})")
        if self.events:
            out.append(f"recent events ({len(self.events)})")
        out += [FIGURE_NAMES[k] for k in FIGURE_NAMES if self.figures.get(k)]
        return out


# FIGURES: {"fccr": {"Base case": {"2026P": 3.4, ...}, "Downside case": {...}},
#           "net_leverage": {same}, "recovery": 45.0 (percent), "default_chance": "1.2%",
#           "loss_given_default": "55.0%", "expected_loss": "0.7%"}
FIGURE_NAMES = {"fccr": "FCCR by year", "net_leverage": "net leverage by year", "recovery": "recovery",
                "default_chance": "chance of default", "loss_given_default": "loss if it defaults",
                "expected_loss": "expected loss"}


# ------------------------------------------------------------------------------------------------ the app's reading

# what each kind of slide is called (checked against the slide's title, in this order)
KINDS = [
    ("risks", r"\brisks?\b|mitigant"),
    ("events", r"recent (events|developments|news)|catalysts?|news ?flow|timeline"),
    ("thesis", r"thesis|why (we|buy|own)|investment (highlights|merits|case)|credit (highlights|strengths)|"
               r"key (merits|strengths)|executive summary|recommendation|summary"),
    ("management", r"management|leadership|executives?|board|governance"),
    ("capital_allocation", r"capital allocation|uses of (cash|capital)|shareholder returns?|buybacks?|"
                           r"financial policy"),
    ("revenue", r"revenue|segments?|business mix|sales mix|customers|end markets?|geograph"),
    ("industry", r"industry|market (overview|structure|dynamics)|sector|competitive landscape"),
    ("peers", r"peers?|comparables?|comps\b|relative value|vs\.? (peers|competitors)|competitors"),
    ("outlook", r"outlook|projections?|forecasts?|guidance|going forward|until maturity|base case"),
    ("company", r"company (overview|description|profile)|business (overview|description)|overview|"
                r"about (the )?(company|issuer)|who (they|is)|issuer"),
]
_KIND_RES = [(k, re.compile(p, re.I)) for k, p in KINDS]
_BULLET = re.compile(r"^\s*(?:[•●○◦▪▫■□►▶➢➤✓✔\-–—*·>]|\(?\d{1,2}[.)]|\(?[a-z][.)])\s+")
_PERIOD = re.compile(r"^(?:FY\s?)?'?(?:(20\d\d)|(\d\d))\s?([AEPFB]|PF)?$|"
                     r"^(LTM|NTM|TTM)(?:\s+(?:to\s+)?[A-Za-z]{3,9}\.?[-\s']*\d{2,4})?$", re.I)
_MONTHS = ("jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|march|april|june|july|august|"
           "september|october|november|december")
_WHEN = re.compile(rf"\b((?:{_MONTHS})\.?\s+(?:\d{{1,2}},?\s+)?20\d\d|[1-4]Q\s?'?\d\d(?:\d\d)?|Q[1-4]\s?'?\d\d(?:\d\d)?|"
                   rf"\d{{1,2}}/\d{{1,2}}/20\d\d|\d{{1,2}}/20\d\d|(?:FY\s?)?20\d\d)\b", re.I)


def kind_of(title: str) -> str:
    for k, rx in _KIND_RES:
        if rx.search(title or ""):
            return k
    return ""


def _body(text: str, title: str) -> tuple:
    """(bullet lines, table rows, speaker notes) of a slide, the title taken out."""
    lines, rows, notes = [], [], ""
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or _words(s) == _words(title):
            continue
        if s.lower().startswith("speaker notes:"):
            notes = s.split(":", 1)[1].strip()
            continue
        if " | " in s:
            rows.append([c.strip() for c in s.split(" | ")])
            continue
        toks = s.split()
        figs = [t for t in toks if period(t) or _value(t.rstrip("%")) is not None]
        if len(figs) >= 3 and len(figs) >= 0.4 * len(toks):          # a table row the PDF ran together
            rows.append(toks)
            continue
        lines.append(_BULLET.sub("", s).strip())
    return lines, rows, notes


def _sentence(s: str) -> str:
    s = _words(s).strip(" ;,")
    if not s:
        return ""
    if s[-1] not in ".!?:":
        s += "."
    return s[0].upper() + s[1:]


def prose(lines: list, words: int = WORDS) -> str:
    """Slide bullets as a short paragraph: whole sentences, at most `words` words. Short labels (one or two
    words, like a chart caption) are left out."""
    kept = [_sentence(x) for x in lines if len(str(x).split()) >= 3]
    out, n = [], 0
    for s in kept:
        k = len(s.split())
        if n + k > words:
            if not out:                              # one long bullet: cut it at the limit
                out.append(" ".join(s.split()[:words]).rstrip(",;:") + "...")
            break
        out.append(s)
        n += k
    return " ".join(out)


def _lead(s: str) -> str:
    """'Strong FCF: covers interest 3x' -> '**Strong FCF.** Covers interest 3x.'"""
    m = re.match(r"^([^:–—]{2,60}?)\s*[:–—]\s+(.{8,})$", _words(s))
    if m and len(m.group(1).split()) <= 6:
        return f"**{m.group(1).strip()}.** {_sentence(m.group(2))}"
    return _sentence(s)


def _likelihood(v: str) -> str:
    t = str(v or "").lower()
    if re.search(r"\bhigh\b|\belevated\b", t):
        return "High"
    if re.search(r"\bmed(ium)?\b|\bmoderate\b|\bmid\b", t):
        return "Medium"
    if re.search(r"\blow\b|\bremote\b|\bunlikely\b", t):
        return "Low"
    return ""


def risks_of(lines: list, rows: list, most: int = 4) -> list:
    """Risks from a risk slide: a table (Risk | ... | Mitigant) or bullets ('Name: what it does' then a line that
    starts with 'Mitigant:')."""
    out = []
    if rows:
        head = [c.lower() for c in rows[0]]
        has_head = any("risk" in c for c in head) or any("mitig" in c for c in head)
        col = lambda *words: next((i for i, c in enumerate(head) if any(w in c for w in words)), None)
        i_risk = col("risk") if has_head else 0
        i_mit = col("mitig", "offset", "response") if has_head else (len(head) - 1 if len(head) > 1 else None)
        i_lk = col("likelihood", "probability", "prob") if has_head else None
        i_txt = col("impact", "description", "what", "detail", "explanation") if has_head else None
        if i_risk is None:
            i_risk = 0
        for r in rows[1 if has_head else 0:]:
            get = lambda i: r[i].strip() if i is not None and i < len(r) else ""
            name = get(i_risk)
            if not name:
                continue
            text = get(i_txt)
            if not text and i_txt is None:              # an unnamed middle column is the description
                mids = [c for j, c in enumerate(r) if j not in (i_risk, i_mit, i_lk) and c.strip()]
                text = " ".join(mids)
            out.append({"risk": _words(name).rstrip("."), "text": _sentence(text) if text else "",
                        "likelihood": _likelihood(get(i_lk)), "mitigant": _sentence(get(i_mit)) if get(i_mit) else ""})
    if not out:
        for s in lines:
            m = re.match(r"^(mitigants?|mitigation|mitigated by|offset(?: by)?|offsets?)\s*[:\-–—]\s*(.+)$", s, re.I)
            if m and out:
                out[-1]["mitigant"] = _sentence(m.group(2))
                continue
            lk = re.search(r"\b(likelihood|probability)\s*[:\-–—]?\s*(low|medium|moderate|high)\b|"
                           r"\b(low|medium|moderate|high)\s+(likelihood|probability)\b", s, re.I)
            if lk and out and len(s.split()) <= 4:          # a line of its own: 'Likelihood: Medium'
                out[-1]["likelihood"] = _likelihood(lk.group(0))
                continue
            parts = re.split(r"\s*[:–—]\s+", s, maxsplit=1)
            if len(s.split()) < 2:
                continue
            name, text = (parts[0], parts[1]) if len(parts) == 2 and len(parts[0].split()) <= 7 else \
                (" ".join(s.split()[:5]), s)
            mit = ""
            mm = re.search(r"\b(?:mitigant|mitigated by|offset by)\s*[:\-–—]?\s*(.+)$", text, re.I)
            if mm:
                mit, text = _sentence(mm.group(1)), text[:mm.start()].strip(" ;,.")
            out.append({"risk": _words(name).rstrip("."), "text": _sentence(text),
                        "likelihood": _likelihood(lk.group(0)) if lk else "", "mitigant": mit})
    return out[:most]


def events_of(lines: list, rows: list, most: int = 3) -> list:
    out = []
    for s in [" ".join(r) for r in rows] + lines:
        m = _WHEN.search(s)
        if not m or len(s.split()) < 4:
            continue
        what = _words((s[:m.start()] + " " + s[m.end():]).strip(" :-–—|,"))
        mean = ""
        mm = re.search(r"\s*(?:→|->|=>|\bmeaning\b\s*:|\bfor bondholders\b\s*:|\bimplication\s*:)\s*(.+)$", what, re.I)
        if mm:
            what, mean = what[:mm.start()], _sentence(mm.group(1))
        out.append({"when": m.group(1), "what": _sentence(what), "meaning": mean})
    return out[:most]


# ---- the bond's terms and the team's inputs (searched across every slide; the first slides first)

def _num(s: str) -> Optional[float]:
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def _coupon(s: str) -> str:
    m = re.match(r"(\d{1,2})\s+(\d)/(\d)", s)
    v = int(m.group(1)) + int(m.group(2)) / int(m.group(3)) if m else _num(s)
    return f"{v:.3f}%" if v is not None and 0 < v < 30 else ""


def _amount(s: str) -> str:
    m = re.match(r"\$?\s*([\d,]*\.?\d+)\s*(mm|mn|m|million|bn|b|billion|k|thousand)?", s.strip(), re.I)
    if not m or _num(m.group(1)) is None:
        return ""
    v, unit = _num(m.group(1)), (m.group(2) or "").lower()
    if unit in ("bn", "b", "billion"):
        v *= 1000
    elif unit in ("k", "thousand"):
        v /= 1000
    elif not unit and v >= 100_000:                   # written out in dollars
        v /= 1e6
    return f"${v:,.0f}mm" if v >= 1 else ""


_SEC = re.compile(r"\b(senior secured|senior unsecured|first[- ]lien|1st[- ]lien|second[- ]lien|2nd[- ]lien|"
                  r"senior subordinated|subordinated|senior notes)\b", re.I)
_CPN = r"(\d{1,2}\s+\d/\d|\d{1,2}(?:\.\d{1,4})?)\s?%"
_BOND = re.compile(rf"(?:^|\n)\s*(.{{2,60}}?)(?:[\s,\-–—]+|(?<=[A-Za-z.]))(?<![\d.]){_CPN}\s+((?:senior\s+)?(?:secured\s+|unsecured\s+|"
                   rf"subordinated\s+)?(?:exchangeable\s+|convertible\s+)?(?:notes|bonds|debentures))\s+due\s+(?:(\w+\.?\s+\d{{1,2}},?\s+)?)(20\d\d)",
                   re.I)
_MOODYS = r"(?:Aaa|Aa[1-3]|A[1-3]|Baa[1-3]|Ba[1-3]|B[1-3]|Caa[1-3]|Ca)"
_SP = r"(?:AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|CCC[+-]?|CC|D)"
_LABEL_END = r"\s*(?:\([^)]*\))?\s*[:|=]\s*"


_LEAD = r"(?:^|\n|\|\s?)\s*(?:[•●▪◦■►\-–*·]\s*)?"


def _label(text: str, names: str, value: str = r"([^\n|]{1,80})", loose: bool = False) -> Optional[re.Match]:
    """'Coupon: 6.875%', 'Coupon | 6.875%', or (loose) a short line that starts with the label ('Coupon 6.875%')."""
    m = re.search(rf"{_LEAD}(?:{names}){_LABEL_END}{value}", text, re.I)
    if m or not loose:
        return m
    m = re.search(rf"(?:^|\n)\s*(?:{names})\s+([^\n|:]{{1,60}})(?=\n|$)", text, re.I)
    return m if m and len(m.group(1).split()) <= 6 else None


def _names_a_company(words: str) -> bool:
    """'Sabre Corp', not the start of a sentence about a bond ('$1,000mm', 'Next large maturity:')."""
    w = words.strip(" :-\u2013\u2014\u2022*")
    if "|" in w:                                     # a row of a table ("What matures | - | 40"), not a name
        return False
    return bool(re.match(r"[A-Za-z]", w)) and not re.search(
        r"^(the|our|its|next|new|refinanc\w*|largest|target|existing|maturing)\b|\bmaturit(y|ies)\b|\$\s?\d|\d\s?mm\b", w, re.I)


def facts_of(deck: Deck) -> tuple:
    """(values, where): the team's inputs and the bond's terms, from the slides' labels and the bond's name."""
    vals, where, from_name = {}, {}, {}

    def put(key, value, slide):
        value = _words(value).strip(" ,;")
        if re.match(r"\[\s*(fill|to write|to fill|team member|paste)", value, re.I):
            return                                               # a blank the app left for you, not an answer
        if value and not vals.get(key):
            vals[key] = value
            where[key] = slide

    for n, title, text in deck.slides():
        both = f"{title}\n{text}"
        m = next((x for x in _BOND.finditer(both) if _names_a_company(x.group(1))), None)
        if m and not vals.get("bond"):
            comp = re.sub(r"^(pitch|credit|recommendation)\s*[:\-–—]?\s*", "", m.group(1).strip(" :-–—"), flags=re.I)
            cpn = _coupon(m.group(2))
            put("company", comp, n)
            short = cpn.rstrip("%").rstrip("0").rstrip(".")
            put("bond", f"{short}% {_words(m.group(3)).title()} due {m.group(5)}" if cpn else "", n)
            from_name.setdefault("coupon", (cpn, n))
            from_name.setdefault("maturity", ((m.group(4) or "") + m.group(5), n))
        for key, names, fix in (
                ("analysts", r"analysts?|presented by|prepared by|pitch team|team members?", None),
                ("industry", r"industry|sector", None),
                ("security", r"ranking|seniority|security|lien|priority", None),
                ("coupon", r"coupon(?: rate)?", _coupon),
                ("amount", r"amount(?: outstanding)?|issue size|size|principal(?: amount)?|face (?:value|amount)|"
                           r"amount issued|outstanding", _amount),
                ("maturity", r"maturity(?: date)?|matures", None),
                ("call_schedule", r"call (?:schedule|protection|features?|terms)|callable|optional redemption|"
                                  r"redemption", None),
                ("ytw", r"ytw|yield to worst|yield-to-worst", None),
                ("spread", r"oas|option[- ]adjusted spread|spread(?: to worst)?|stw|g-spread|t-spread", None),
                ("ratings", r"(?:agency |credit )?ratings?(?: \(moody'?s ?/ ?s&p\))?|moody'?s ?/ ?s&p", None),
                ("scorecard", r"(?:our |internal |team )?scorecard(?: rating)?|internal rating|our rating", None),
                ("price", r"(?:current |clean |bond )?price|px", None)):
            if vals.get(key):
                continue
            m = _label(both, names, loose=key not in ("analysts", "industry", "scorecard"))
            if not m:
                continue
            raw = m.group(1).strip()
            if key == "coupon":
                mm = re.search(_CPN, raw)
                raw = mm.group(1) if mm else ""
            if key in ("ytw",):
                mm = re.search(r"(\d{1,2}(?:\.\d{1,3})?)\s?%", raw)
                raw = f"{float(mm.group(1)):.3f}%" if mm else ""
            if key == "spread":
                mm = re.search(r"\+?\s*(\d{2,4})(?:\.\d+)?\s*(?:bps?|basis points)?", raw)
                raw = f"+{mm.group(1)} bp" + (" OAS" if re.search(r"oas|option", m.group(0), re.I) else "") \
                    if mm else ""
            if key == "price":
                mm = re.search(r"\$?(\d{2,3}(?:\.\d{1,4})?)", raw)
                raw = mm.group(1) if mm and 30 <= float(mm.group(1)) <= 160 else ""
            if key == "scorecard":
                mm = re.match(rf"\s*({_MOODYS}|{_SP})\b", raw)
                raw = mm.group(1) if mm else ""
            if key == "ratings" and not re.search(rf"\b({_MOODYS}|{_SP}|NR|WR)\b", raw):
                raw = ""
            if key == "security":
                mm = _SEC.search(raw)
                raw = mm.group(1) if mm else ("" if len(raw.split()) > 4 else raw)
            if key == "maturity":
                mm = re.search(r"\d{1,2}/\d{1,2}/(?:20)?\d\d|(?:\w+\.?\s+\d{1,2},?\s+)?20\d\d", raw)
                raw = mm.group(0) if mm else ""
            if key == "call_schedule" and not re.search(r"\d|non[- ]?call|nc\b|make[- ]whole|par", raw, re.I):
                raw = ""
            if key == "analysts":
                raw = re.split(r"\s{3,}|\s\|\s", raw)[0]
            put(key, fix(raw) if fix and raw else raw, n)
        if not vals.get("call"):
            m = re.search(r"\b(?:recommendation|we recommend|recommend(?:ing)?|our call|the call|call|rating)\b"
                          r"[^\n.]{0,30}?\b(buy|hold|sell|overweight|underweight|outperform|underperform|long|short)\b",
                          both, re.I) or (re.search(r"(?:^|\n)\s*(BUY|HOLD|SELL)\s*(?:\n|$)", both) if n <= 3 else None)
            if m:
                word = m.group(1).lower()
                put("call", {"overweight": "Buy", "outperform": "Buy", "long": "Buy", "underweight": "Sell",
                             "underperform": "Sell", "short": "Sell"}.get(word, word.capitalize()), n)
        if not vals.get("security"):
            m = _SEC.search(both)
            if m and m.group(1).lower() != "senior notes":
                put("security", m.group(1), n)
        if not vals.get("ratings"):
            mo = re.search(rf"moody'?s\W{{1,4}}({_MOODYS})\b", both, re.I)
            sp = re.search(rf"(?:s&p|standard & poor'?s)\W{{1,4}}({_SP})(?![\w+-])", both, re.I)
            if mo or sp:
                put("ratings", " / ".join(x for x in (f"Moody's {mo.group(1)}" if mo else "",
                                                      f"S&P {sp.group(1)}" if sp else "") if x), n)
    for key, (value, n) in from_name.items():           # the bond's name, where no slide labels them
        put(key, value, n)
    if vals.get("security"):
        sec = re.sub(r"^1st", "first", re.sub(r"^2nd", "second", vals["security"].replace("-", " ").lower()))
        vals["security"] = sec[0].upper() + sec[1:]
    if not vals.get("company"):                                  # the key terms table
        for n, title, text in deck.slides():
            m = re.search(r"(?:^|\n)\s*Issuer\s*[|:]\s*([^\n|\[]{2,60})", f"{title}\n{text}")
            if m and _names_a_company(m.group(1)):
                put("company", m.group(1), n)
                break
    if not vals.get("company") and deck.titles:                 # the title slide's first line
        t = re.sub(r"\b(credit|pitch|presentation|deck|investment|recommendation)\b", "", deck.titles[0],
                   flags=re.I).strip(" :-–—|")
        if 2 <= len(t) <= 50 and not re.search(r"\d{3}", t):
            put("company", t, 1)
    return vals, where


# ---- figures (only used when the app has no results of its own)

def period(tok: str) -> str:
    """A table's column heading as the report reads it: '2026E' -> '2026P', 'FY25A' -> '2025A', 'LTM'. '' if it
    is not a period."""
    t = str(tok or "").strip().replace("’", "'")
    m = _PERIOD.match(t)
    if not m:
        return ""
    if m.group(4):
        return "LTM" if m.group(4).upper() in ("LTM", "TTM") else "NTM"
    year = int(m.group(1) or (2000 + int(m.group(2))))
    suf = (m.group(3) or "").upper()
    if suf in ("E", "P", "F", "B", "PF"):
        return f"{year}P"
    if suf == "A":
        return f"{year}A"
    return f"{year}A" if year < dt.date.today().year else f"{year}P"


def _cells(line: str) -> list:
    if " | " in line:
        return [c.strip() for c in line.split(" | ")]
    return line.split()


def _value(tok: str) -> Optional[float]:
    t = str(tok).strip().replace(",", "")
    m = re.fullmatch(r"\(?(-?\d+(?:\.\d+)?)\)?\s*[xX×]?", t)
    if not m:
        return None
    v = float(m.group(1))
    return -v if t.startswith("(") else v


def _more_words(cells: list, per: list) -> bool:
    """Words after the first period: "2025A was weaker than 2026P" names years but heads no table."""
    first = next(i for i, p in enumerate(per) if p)
    return any(not p and re.search(r"[a-z]{2,}", c) and not re.match(rf"\(?(?:{_MONTHS})\b", c, re.I)
               for c, p in zip(cells[first:], per[first:]))


def _reads_as_text(line: str) -> bool:
    """Words after the first number: "Net leverage rises from 4.15x (2023A) to 7.99x (2032P)" is not a table row."""
    if " | " in line:
        return False
    cells = _cells(line)
    first = next((i for i, c in enumerate(cells) if _value(c) is not None), len(cells))
    return any(re.search(r"[a-z]{2,}", c) and _value(c) is None and c.strip(".").lower() not in ("n.a", "nm", "n/a")
               for c in cells[first:])


def _row(line: str):
    """(label, values) when the line is a table row: some words, then numbers."""
    cells = _cells(line)
    if " | " in line and len(cells) > 2:                 # a real table: every cell keeps its place under its year
        gone = ("-", "–", "—", "n/a", "nm", "n.m.", "n.a.", "net cash")
        k = next((i for i, c in enumerate(cells) if i and (_value(c) is not None or c.lower() in gone)), len(cells))
        return " ".join(cells[:k]).strip(), [_value(c) for c in cells[k:]]
    label, vals = [], []
    for c in cells:
        v = _value(c)
        if v is None and not vals:
            label.append(c)
        elif v is not None:
            vals.append(v)
        elif c.strip() in ("-", "–", "n/a", "N/A", "NM", "nm", "n.a."):
            vals.append(None)
    return " ".join(label).strip(), vals


FIG_ROWS = (("fccr", re.compile(r"\bfccr\b|fixed[- ]charge", re.I)),
            ("net_leverage", re.compile(r"net (debt|leverage)\s*(/|to)?\s*(ebitda)?|net leverage|total net leverage",
                                        re.I)))


def figures_of(deck: Deck) -> tuple:
    """(figures, where): FCCR and net leverage by year (base and downside), recovery, default chance, loss given
    default and expected loss, where the slides show them."""
    figs, where = {}, {}
    ours = None                                      # our FCCR today, from the app's own covenant tests table
    for n, title, text in deck.slides():
        m = re.search(r"(?:^|\n)\s*your fccr\s*\|\s*credit\s*\|[^|\n]*\|\s*(-?\d{1,2}\.\d{1,2})x", text, re.I)
        if m and re.search(r"\bLTM\b|\btoday\b", text) and ours is None:
            ours = (float(m.group(1)), n)
        header, case_hint = [], ""
        for line in [title] + text.splitlines():
            if re.search(r"\bdownside\b|\bstress(ed)?\b|\bbear\b", line, re.I) and len(line.split()) <= 6:
                case_hint = "Downside case"
            elif re.search(r"\bbase\b", line, re.I) and len(line.split()) <= 6:
                case_hint = "Base case"
            cells = _cells(line)
            per = [period(c) for c in cells]
            if sum(1 for p in per if p) >= 2 and not (" | " not in line and _more_words(cells, per)):
                header = [p for p in per if p]
                continue
            label, vals = _row(line)
            m = re.search(r"net leverage(?: is| of)? (\d{1,2}\.\d{1,2})x \((LTM|20\d\d[AP])\)", line, re.I)
            if m and not figs.get("net_leverage"):          # the pitch report says it in a sentence
                figs["net_leverage"] = {"Base case": {m.group(2).upper(): float(m.group(1))}}
                where.setdefault("net_leverage", n)
            if not header or len([v for v in vals if v is not None]) < 2:
                continue
            if len(label.split()) > 9 or re.search(r"\d\.\d+x", label) or _reads_as_text(line):
                continue                 # a sentence, alone or beside a chart, not a table row
            if " | " not in line and len(vals) != len(header):
                continue                 # not one number a year ("FCCR 1.50x / 1.25x"): no telling which years
            for key, rx in FIG_ROWS:
                if not rx.search(label):
                    continue
                case = "Downside case" if re.search(r"downside|stress|bear", label, re.I) else \
                    ("Base case" if re.search(r"\bbase\b", label, re.I) else (case_hint or "Base case"))
                cols = header[-len(vals):] if len(vals) <= len(header) else header
                vals = vals[-len(cols):]
                row = {c: v for c, v in zip(cols, vals) if v is not None}
                if row and not figs.setdefault(key, {}).get(case):
                    figs[key][case] = row
                    where.setdefault(key, n)
        flat = f"{title}\n{text}"
        for key, rx in (("recovery", r"recovery(?: rate| value| estimate)?[^\n%]{0,40}?(\d{1,3}(?:\.\d{1,2})?)\s?%"),
                        ("expected_loss", r"expected loss[^\n%]{0,30}?(\d{1,2}(?:\.\d{1,3})?)\s?%"),
                        ("default_chance", r"(?:probability of default|default probability|chance of default|"
                                           r"\bpd\b(?!\s+reserves?))[^\n%]{0,30}?(\d{1,2}(?:\.\d{1,3})?)\s?%"),
                        ("loss_given_default", r"(?:loss given default|\blgd\b)[^\n%]{0,30}?(\d{1,3}(?:\.\d{1,2})?)"
                                               r"\s?%")):
            if key in figs:
                continue
            m = re.search(rx, flat, re.I)
            if m:
                v = float(m.group(1))
                if v <= 100:
                    figs[key] = v if key == "recovery" else f"{v:g}%"
                    where[key] = n
    if ours and not figs.get("fccr"):
        figs["fccr"], where["fccr"] = {"Base case": {"LTM": ours[0]}}, ours[1]
    return figs, where


def pull(deck: Deck) -> Pulled:
    """Everything the app can find in the deck by itself."""
    out = Pulled()
    out.values, out.where = facts_of(deck)
    out.figures, fwhere = figures_of(deck)
    out.where.update({f"figures.{k}": v for k, v in fwhere.items()})
    peers_good, peers_bad = [], []
    for n, title, text in deck.slides():
        kind = kind_of(title)
        if not kind:
            continue
        lines, rows, notes = _body(text, title)
        if len(" ".join(lines).split()) < 12 and notes:             # thin slide: the speaker notes say more
            lines = lines + [x for x in re.split(r"(?<=[.!?])\s+", notes) if x]
        lines = [x for x in lines if not _label(x, r"analysts?|presented by|industry|sector|coupon|maturity|"
                                                   r"ratings?|price|ytw|oas|amount|ranking")]
        if kind == "risks" and not out.risks:
            out.risks = risks_of(lines, rows)
            out.where["risks"] = n
        elif kind == "events" and not out.events:
            out.events = events_of(lines, rows)
            out.where["events"] = n
        elif kind == "thesis" and not out.thesis:
            pts = [_lead(x) for x in lines if len(x.split()) >= 4]
            if pts:
                out.thesis = pts[:4]
                out.where["thesis"] = n
        elif kind == "peers":
            for x in lines:
                (peers_bad if re.search(r"\b(lags?|behind|trails?|weaker|worse|smaller|less|below (the )?peers?|lower margins?|higher leverage|"
                                        r"leverage is higher|more levered|higher than (the )?(two |three )?(largest )?peers)\b", x,
                                        re.I) else peers_good).append(x)
            out.where.setdefault("texts.outperforms", n)
        elif kind in TEXT_KEYS and not out.texts.get(kind):
            t = prose(lines)
            if t:
                out.texts[kind] = t
                out.where[f"texts.{kind}"] = n
    if peers_good and not out.texts.get("outperforms"):
        out.texts["outperforms"] = prose(peers_good)
    if peers_bad and not out.texts.get("lags"):
        out.texts["lags"] = prose(peers_bad)
        out.where.setdefault("texts.lags", out.where.get("texts.outperforms"))
    return out


# ------------------------------------------------------------------------------------------------ the AI's reading

DECK_INSTRUCTIONS = """INSTRUCTIONS FOR THE AI: A PITCH REPORT FROM THE TEAM'S SLIDE DECK{about}

You are a senior high yield credit analyst helping CREDIT, Virginia Tech's student-managed high yield bond fund. The
team has already made a pitch deck (below, one <page> per slide). Your job is to pull out of the deck what a
two-page pitch report needs, so the team does not have to retype it. Use ONLY the deck: never add facts, numbers or
names from anywhere else. If the deck does not say something, leave it "" (or [] / {{}}): the report then shows
"Missing info" so the team can fill it.

Every paragraph is about one question: does this bond get paid back, and does its price pay enough for the risk?
Keep each text to 2 or 3 sentences and at most {words} words, in the deck's own facts. Bold the one number that
matters with **like this**.

WHAT TO PULL (one JSON object, format at the end)
- "company", "bond": the issuer's name, and the bond as e.g. "7.125% Senior Notes due 2031".
- "analysts", "industry", "call" (exactly "Buy", "Hold" or "Sell"), "scorecard" (the team's own scorecard rating,
  e.g. "Ba1"), "scorecard_note" (what drove it, one sentence, only if the deck says).
- "terms": the bond's ranking ("security"), coupon, amount, maturity, price, yield to worst ("ytw"), spread
  (e.g. "+285 bp OAS") and the agencies' ratings, as written in the deck.
- "texts": what the company is ("company"), where revenue comes from ("revenue"), the industry ("industry"),
  management ("management"), capital allocation ("capital_allocation"), how it should do until the bond matures
  ("outlook"), where it beats its peers ("outperforms") and where it lags them ("lags").
- "thesis": 2 to 4 bullets, each a reason for the call with its number.
- "risks": up to 4, worst first, each with "likelihood" ("Low" / "Medium" / "High", only if the deck says) and
  "mitigant".
- "events": up to 3 recent events, each with when it happened and what it means for bondholders.
- "figures": only numbers printed in the deck: FCCR and net leverage by year for the base and downside cases
  (column names like "2026P" for projections, "2025A" for actuals, "LTM"), the recovery rate in percent, and the
  chance of default, loss given default and expected loss as written.

SOURCES (the rule for every text, thesis bullet, risk and event)
- Each carries "sources": [{{"document": "{name}", "page": the slide number, "quote": copied WORD FOR WORD from that
  slide, containing the numbers it uses}}].
- "slides": for each of the other fields you fill, the slide number it is on, e.g. {{"coupon": 3, "fccr": 7}}.
- The app checks every quote and number against the slides. Anything that fails is marked for the team to check.

Reply with ONE JSON object and nothing else:
{{"deck": {{
  "company": "", "bond": "", "analysts": "", "industry": "", "call": "", "scorecard": "", "scorecard_note": "",
  "terms": {{"security": "", "coupon": "", "amount": "", "maturity": "", "price": "", "ytw": "", "spread": "",
            "ratings": ""}},
  "texts": {{"company": {{"text": "...", "sources": []}}, "revenue": {{"text": "...", "sources": []}},
            "industry": {{"text": "", "sources": []}}, "management": {{"text": "", "sources": []}},
            "capital_allocation": {{"text": "", "sources": []}}, "outlook": {{"text": "", "sources": []}},
            "outperforms": {{"text": "", "sources": []}}, "lags": {{"text": "", "sources": []}}}},
  "thesis": [{{"text": "...", "sources": []}}],
  "risks": [{{"risk": "...", "text": "...", "likelihood": "", "mitigant": "...", "sources": []}}],
  "events": [{{"when": "...", "event": "...", "meaning": "...", "sources": []}}],
  "figures": {{"fccr": {{"base": {{"2026P": 0.0}}, "downside": {{}}}}, "net_leverage": {{"base": {{}}, "downside": {{}}}},
              "recovery": null, "default_chance": "", "loss_given_default": "", "expected_loss": ""}},
  "slides": {{}}
}}}}
"""


def first_message() -> str:
    return ("Please follow the instructions at the top of the attached file. You are pulling what a two-page pitch "
            "report needs out of our pitch deck. Use only the deck, quote the slide for every text, and reply with "
            "one JSON object only.")


def deck_file(deck: Deck, company: str = "", bond: str = "") -> str:
    """The file for the team's AI chat: the instructions and every slide's text, numbered."""
    about = f" FOR {company}, {bond}".rstrip(", ") if company else ""
    body = [DECK_INSTRUCTIONS.format(about=about, words=WORDS, name=deck.name)]
    body.append("=" * 100 + "\nTHE TEAM'S PITCH DECK\n" + "=" * 100)
    body.append(f'<document name="{deck.name}" type="Pitch deck" pages_included="{deck.doc.page_count} of '
                f'{deck.doc.page_count}">')
    for n, title, text in deck.slides():
        body.append(f'<page number="{n}" title={json.dumps(title)}>\n{text.strip()}\n</page>')
    body.append("</document>")
    return "\n\n".join(body) + "\n"


class ReplyError(cstory.ReplyError):
    pass


def _reply_json(text: str) -> dict:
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
    rep = data.get("deck") if isinstance(data, dict) else None
    if not isinstance(rep, dict):
        raise ReplyError(['The reply has no "deck": it does not look like an answer to these instructions.'])
    return rep


def _deck_numbers(deck: Deck) -> set:
    out = set()
    for _, title, text in deck.slides():
        for m in re.finditer(r"\d[\d,]*\.?\d*", f"{title} {text}"):
            v = _num(m.group(0).rstrip("."))
            if v is not None:
                out.add(round(v, 3))
    return out


def _on_slides(value, nums: set) -> bool:
    """Every number in the value is printed somewhere in the deck (3.4 matches '3.40x')."""
    found = [_num(x.rstrip(".")) for x in re.findall(r"\d[\d,]*\.?\d*", str(value))]
    found = [v for v in found if v is not None]
    return all(any(abs(v - q) < 1e-6 or abs(round(q, 1) - v) < 1e-6 or abs(round(q, 2) - v) < 1e-6
                   for q in nums) for v in found)


def _case_rows(raw) -> dict:
    out = {}
    if not isinstance(raw, dict):
        return out
    for case, key in (("Base case", "base"), ("Downside case", "downside")):
        rows = raw.get(key) or raw.get(case) or {}
        if isinstance(rows, dict):
            got = {period(c) or str(c): _num(v) for c, v in rows.items() if _num(str(v).rstrip("xX")) is not None}
            got = {c: _num(str(v)) for c, v in got.items()}
            if got:
                out[case] = got
    return out


def read_reply(reply: str, deck: Deck) -> Pulled:
    """The pasted reply, every quote looked up on its slide and every number checked against the deck."""
    rep = _reply_json(reply)
    ck = cstory._Checker([deck.doc], (set(), set()))
    nums = _deck_numbers(deck)
    out = Pulled(by="ai")
    slides = rep.get("slides") if isinstance(rep.get("slides"), dict) else {}
    for k in TEAM_KEYS:
        v = _words(rep.get(k))
        if v:
            out.values[k] = v
    terms = rep.get("terms") if isinstance(rep.get("terms"), dict) else {}
    for k in FACT_KEYS:
        v = _words(terms.get(k))
        if v:
            out.values[k] = v
            if not _on_slides(v, nums):
                out.problems[k] = "this number is not on any slide"
    if out.values.get("call"):
        c = out.values["call"].capitalize()
        out.values["call"] = c if c in cstory.CALLS else ""
    for k, v in slides.items():
        try:
            out.where[k if k in TEAM_KEYS + FACT_KEYS else (f"figures.{k}" if k in FIGURE_NAMES else k)] = int(v)
        except (TypeError, ValueError):
            pass
    texts = rep.get("texts") if isinstance(rep.get("texts"), dict) else {}
    for k in TEXT_KEYS:
        p = ck.point(texts.get(k))
        if p:
            out.texts[k] = p.text
            if p.problem:
                out.problems[f"texts.{k}"] = p.problem
            if p.sources and p.sources[0][1]:
                out.where[f"texts.{k}"] = p.sources[0][1]
    for i, p in enumerate(ck.points(rep.get("thesis"), 4)):
        out.thesis.append(p.text)
        if p.problem:
            out.problems[f"thesis.{i}"] = p.problem
    for r in (rep.get("risks") or [])[:4]:
        if isinstance(r, dict) and _words(r.get("risk")):
            p = ck.point(r, "text", _words(r.get("mitigant"))) or cstory.Point("")
            out.risks.append({"risk": _words(r.get("risk")), "text": p.text, "likelihood": _likelihood(r.get("likelihood")),
                              "mitigant": _words(r.get("mitigant"))})
            if p.problem:
                out.problems[f"risks.{len(out.risks) - 1}"] = p.problem
    for e in (rep.get("events") or [])[:3]:
        if isinstance(e, dict) and _words(e.get("event")):
            p = ck.point(e, "event", _words(e.get("meaning")), short_ok=True) or cstory.Point("")
            out.events.append({"when": _words(e.get("when")), "what": p.text, "meaning": _words(e.get("meaning"))})
            if p.problem:
                out.problems[f"events.{len(out.events) - 1}"] = p.problem
    figs = rep.get("figures") if isinstance(rep.get("figures"), dict) else {}
    for k in ("fccr", "net_leverage"):
        rows = _case_rows(figs.get(k))
        if rows:
            out.figures[k] = rows
            vals = [v for r in rows.values() for v in r.values()]
            if not all(_on_slides(v, nums) for v in vals):
                out.problems[f"figures.{k}"] = "some of these numbers are not on any slide"
    rec = _num(str(figs.get("recovery") or "").rstrip("%")) if figs.get("recovery") not in (None, "") else None
    if rec is not None:
        out.figures["recovery"] = rec
        if not _on_slides(rec, nums):
            out.problems["figures.recovery"] = "this number is not on any slide"
    for k in ("default_chance", "loss_given_default", "expected_loss"):
        v = _words(figs.get(k))
        if v:
            out.figures[k] = v if "%" in v else f"{v}%"
            if not _on_slides(v, nums):
                out.problems[f"figures.{k}"] = "this number is not on any slide"
    if not (out.values or out.texts or out.thesis or out.risks):
        raise ReplyError(["The reply has nothing from the deck in it."])
    return out


def merge(app: Pulled, ai: Optional[Pulled]) -> Pulled:
    """The AI's answer where it gave one; the app's own reading for the rest."""
    if ai is None:
        return app
    out = Pulled(by="ai")
    out.values = {**app.values, **{k: v for k, v in ai.values.items() if v}}
    out.texts = {**app.texts, **{k: v for k, v in ai.texts.items() if v}}
    out.thesis = ai.thesis or app.thesis
    out.risks = ai.risks or app.risks
    out.events = ai.events or app.events
    out.figures = {**app.figures, **{k: v for k, v in ai.figures.items() if v not in (None, "", {})}}
    out.where = {**app.where, **ai.where}
    out.problems = dict(ai.problems)
    return out


# ------------------------------------------------------------------------------------------------ into the report

def facts_from(values: dict, issuer: str = "") -> dict:
    """The bond's terms in the shape pitch_report reads (story.deck_facts)."""
    out = {"issuer": issuer or values.get("company") or ""}
    for k in FACT_KEYS:
        if _words(values.get(k)):
            out[k] = _words(values[k])
    px = _num(re.sub(r"[^\d.]", "", out.get("price", "")) or "x")
    if px is not None and 30 <= px <= 160:
        out["clean_price"] = px
    return out


def team_from(values: dict, logo: Optional[bytes] = None) -> P.Team:
    call = _words(values.get("call")).capitalize()
    return P.Team(analysts=_words(values.get("analysts")), industry=_words(values.get("industry")),
                  company=_words(values.get("company")), bond=_words(values.get("bond")),
                  call=call if call in cstory.CALLS else "", scorecard=_words(values.get("scorecard")),
                  scorecard_note=_words(values.get("scorecard_note")), logo=logo)


def writing_from(texts: dict, thesis: list, risks: list, problems: Optional[dict] = None) -> P.Writing:
    """The checked paragraphs as the report's Writing. problems: {key: why} for any text the team kept as the AI
    wrote it although it did not check out (shown on the tab before printing)."""
    problems = problems or {}
    w = P.Writing()
    for k in TEXT_KEYS:
        t = _words(texts.get(k))
        if t:
            w.texts[k] = cstory.Point(t, problem=problems.get(f"texts.{k}", ""))
    w.thesis = [cstory.Point(_words(t), problem=problems.get(f"thesis.{i}", ""))
                for i, t in enumerate(thesis or []) if _words(t)][:4]
    for i, r in enumerate(risks or []):
        if _words(r.get("risk")):
            w.risks.append(P.ReportRisk(_words(r.get("risk")),
                                        cstory.Point(_words(r.get("text")), problem=problems.get(f"risks.{i}", "")),
                                        _likelihood(r.get("likelihood")), _words(r.get("mitigant"))))
    w.risks = w.risks[:4]
    return w


def story_from(events: list, app_story=None):
    """Only the recent events go in as a 'story' (the deck's own thesis and risks come through the Writing, which
    the report uses when the story has none). With no events in the deck, the Credit Story tab's events, if any."""
    evs = [cstory.Event(_words(e.get("when")), cstory.Point(_sentence(e.get("what"))), _sentence(e.get("meaning")))
           for e in (events or []) if _words(e.get("what"))][:3]
    if not evs and app_story is not None:
        evs = list(getattr(app_story, "events", None) or [])[:3]
    return cstory.CreditStory(events=evs) if evs else None


def _cell(text: str) -> dict:
    return {"text": text, "color": "", "under": ""}


def _series_tables(title: str, label: str, rows: dict) -> list:
    """Two tables (base and downside) in the shape of the app's own results, or none unless BOTH cases are there
    (the report compares them side by side)."""
    if not all(rows.get(c) for c in CASES):
        return []
    order = lambda c: (0, c) if c.endswith("A") else ((1, c) if c == "LTM" else (2, c))
    cols = sorted({c for c in CASES for c in rows[c]} | set(), key=order)
    out = []
    for case in CASES:
        out.append({"sheet": case, "title": title, "tab": "Your deck", "first": "", "columns": cols,
                    "rows": [{"label": label, "formula": "From the team's deck", "cls": "",
                              "cells": [_cell(f"{rows[case][c]:.2f}x" if rows[case].get(c) is not None else "")
                                        for c in cols]}]})
    return out


def export_from(figures: dict, app_export: Optional[dict] = None, call_schedule: str = "") -> dict:
    """The app's results with the deck's figures (and call schedule) added where the app has none of its own (the
    app's own results, worked out from the filings, always come first)."""
    app_export = dict(app_export or {})
    have = P.Results(app_export)
    tables = list(app_export.get("tables") or [])
    figures = figures or {}
    add = []
    if not have.table("FCCR (fixed charge coverage)"):
        add += _series_tables("FCCR (fixed charge coverage)", "Your FCCR", figures.get("fccr") or {})
    if not have.table("Free cash flow"):
        add += _series_tables("Free cash flow", "Total net leverage", figures.get("net_leverage") or {})
    rec = figures.get("recovery")
    if rec not in (None, "") and not have.table("Recovery (S&P method)"):
        add.append({"sheet": "Company-wide", "title": "Recovery (S&P method)", "tab": "Your deck", "first": "",
                    "columns": ["Value", "Note"],
                    "rows": [{"label": "Today", "formula": "", "cls": "",
                              "cells": [_cell(f"{float(rec):.1f}%"), _cell("the team's estimate, from its deck")]}]})
    figures = dict(figures)
    if not figures.get("loss_given_default") and rec not in (None, "") and figures.get("expected_loss"):
        figures["loss_given_default"] = f"{100 - float(rec):.1f}%"     # the deck's own loss, so its sum adds up
    el = [(lab, figures.get(k)) for lab, k in (("Chance of default (1 year)", "default_chance"),
                                              ("Loss if it defaults", "loss_given_default"),
                                              ("Expected loss a year", "expected_loss")) if figures.get(k)]
    if el and not have.table("Expected loss and market-implied default"):
        add.append({"sheet": "Company-wide", "title": "Expected loss and market-implied default", "tab": "Your deck",
                    "first": "", "columns": ["Value"],
                    "rows": [{"label": lab, "formula": "", "cls": "", "cells": [_cell(str(v))]} for lab, v in el]})
    if _words(call_schedule) and not have.cell("Every term, with its page and quote", "No-call period and call prices",
                                                1):
        add.append({"sheet": "Covenant terms", "title": "Every term, with its page and quote", "tab": "Your deck",
                    "first": "", "columns": ["Type", "Value", "Document", "Page", "Quote", "Check"],
                    "rows": [{"label": "No-call period and call prices", "formula": "", "cls": "",
                              "cells": [_cell("From the team's deck"), _cell(_words(call_schedule))]}]})
    return {"tables": tables + add, "notes": dict(app_export.get("notes") or {}),
            "charts": dict(app_export.get("charts") or {})}


def build(pulled: Pulled, app_export: Optional[dict] = None, app_story=None, logo: Optional[bytes] = None,
          issuer: str = ""):
    """The report straight from what was pulled (the tab builds it from the team's checked fields instead)."""
    return P.build(export_from(pulled.figures, app_export, pulled.values.get("call_schedule", "")), facts_from(pulled.values, issuer),
                   story_from(pulled.events, app_story), writing_from(pulled.texts, pulled.thesis, pulled.risks,
                                                                     pulled.problems),
                   team_from(pulled.values, logo))
