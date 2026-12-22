"""New 8-Ks for the companies in the portfolio, graded 1 to 10 by your AI for how much they matter to our bond.

    recent(cik, days, ...)              -> the company's 8-Ks filed in the last `days` days, newest first (from SEC)
    Entry                               -> one 8-K to grade: the company, our bonds in it and the filing's pages
    ai_files(entries, today)            -> the text file(s) to attach in your AI chat (as few parts as fit)
    FIRST_MESSAGE / NEXT_MESSAGE        -> what to send with them
    read_replies(text, entries)         -> {accession: Grade}, every quote checked against the filing's pages
    to_json(entry, grade) / from_json   -> a grade as a small file, so the team can see it again later
    colour(grade)                       -> red 8-10, gold 3-7, grey 1-2

There is one grade, the AI's, read in depth from the filing: the 8-K, its press release exhibits, and the agreements
filed with it (indentures, credit and merger agreements: the passages that matter to a bondholder, chosen by
engine/agreements.py, as these run to 150 pages and more). A point
whose quote cannot be found on the page it names is dropped and listed as unchecked; a grade with no checked quote
at all is not shown. Nothing here calls an AI itself: the team uses its own AI chat (the free route)."""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

from . import agreements as ag
from . import sec_filings as sf

FORMS = ("8-K", "8-K/A")
DAYS = (7, 30, 90)
PAGE_CHARS = 12000              # one page of a filing in the AI file, at most
FILING_CHARS = 40000            # one 8-K in the AI file, at most (the 8-K itself first, then its exhibits)
AGREEMENT_CHARS = 60000         # the agreements filed with one 8-K, all together, at most
ONE_AGREEMENT = 30000           # one of them, at most
MAX_AGREEMENTS = 6              # agreements read per 8-K, in exhibit number order; the rest are named, not read
PART_CHARS = 350000             # one AI file, at most (about 90,000 tokens): more is split into parts
READ = ("Read now", "Read this week", "Skim")
GREY, GOLD, RED = "grey", "gold", "red"


def colour(grade: Optional[int]) -> str:
    if grade is None:
        return ""
    return RED if grade >= 8 else GOLD if grade >= 3 else GREY


# ----------------------------------------------------------------------------------------------- the filings
def recent(cik, days: int, today: Optional[dt.date] = None, cache=None,
           download: Optional[Callable[[str], bytes]] = None) -> list:
    """The company's 8-Ks (and amendments) filed in the last `days` days, newest first, as SEC lists them now."""
    since = ((today or dt.date.today()) - dt.timedelta(days=days)).isoformat()
    return sf.filings(cik, forms=FORMS, since=since, cache=cache, download=download, fresh=True)


@dataclass
class Entry:
    """One 8-K to grade."""
    company: str
    ticker: str
    cik: int
    filing: sf.Filing
    bonds: list                                   # our holdings in this company: [Position]
    pages: list = field(default_factory=list)     # [(page number, text)] of the 8-K and its exhibits
    problem: str = ""                             # why the filing's text could not be read ("" if it was)
    agreements: list = field(default_factory=list)   # what was read of them: ["Exhibit 10.1, CREDIT AGREEMENT ..."]
    left_out: list = field(default_factory=list)     # agreements filed with it that are not in the AI file, and why
    where: dict = field(default_factory=dict)        # {page number: "Exhibit 10.1, p. 43"} for the agreements' pages

    @property
    def key(self) -> str:
        return self.filing.acc

    @property
    def id(self) -> str:
        """The name this 8-K has in the AI file, e.g. "XPO-2026-12-03-4321". Made from the filing itself, so a reply
        always goes to the right 8-K, even after SEC was checked again and the list changed."""
        who = re.sub(r"[^A-Z0-9]", "", (self.ticker or "").upper()) or f"CIK{self.cik}"
        return f"{who}-{self.filing.filed}-{self.filing.acc[-4:]}"

    @property
    def url(self) -> str:
        return sf.ARCHIVE.format(cik=self.cik, acc=self.filing.acc, name=self.filing.primary)

    def items(self) -> str:
        return ", ".join(self.filing.item_names()) or self.filing.description or self.filing.form


def read_pages(entry: Entry, cache=None, download: Optional[Callable[[str], bytes]] = None) -> Entry:
    """Fills entry.pages from the filing: the 8-K, up to two Exhibit 99 press releases, then its agreements."""
    try:
        doc = sf.fetch_document(entry.cik, entry.filing, entry.company, cache=cache, download=download)
        entry.pages = [(p.number, p.text) for p in doc.pages if p.text.strip()]
        if not entry.pages:
            entry.problem = "The filing has no text the app can read."
    except Exception as e:                                       # noqa: BLE001  (SecError, DocumentError ...)
        entry.problem = f"Could not read the filing: {e}"
        return entry
    read_agreements(entry, max((p.number for p in doc.pages), default=0), cache, download)
    return entry


def read_agreements(entry: Entry, last: int, cache=None, download: Optional[Callable[[str], bytes]] = None) -> None:
    """Adds the agreements filed with the 8-K to entry.pages, long ones as excerpts. Their pages are numbered on from
    the 8-K's last page, counting every page, and entry.where says which exhibit and page each one is. One that can't
    be read never stops the 8-K itself: it is listed in entry.left_out."""
    try:
        listed = sf.agreements(entry.cik, entry.filing, cache=cache, download=download)
    except Exception as e:                                       # noqa: BLE001  (SecError ...)
        entry.left_out.append(f"The list of attached agreements could not be read ({e}).")
        return
    got = []
    for number, file in listed:
        if len(got) == MAX_AGREEMENTS:
            entry.left_out.append(f"Exhibit {number}: not read (only the first {MAX_AGREEMENTS} agreements are).")
            continue
        try:
            doc = sf.fetch_agreement(entry.cik, entry.filing, file, cache=cache, download=download)
        except Exception as e:                                   # noqa: BLE001  (SecError, DocumentError ...)
            entry.left_out.append(f"Exhibit {number}: could not be read ({e}).")
            continue
        pages = [(p.number, p.text) for p in doc.pages if p.text.strip()]
        if not pages:
            entry.left_out.append(f"Exhibit {number}: it has no text the app can read.")
        elif ag.is_pay(pages):
            entry.left_out.append(f"Exhibit {number}: about pay, so left out ({ag.title(pages) or 'no title'}).")
        else:
            got.append((number, pages, doc.page_count))
    for number, pages, count in got:
        budget = min(ONE_AGREEMENT, AGREEMENT_CHARS // len(got))
        parts = ag.excerpts(pages, budget)
        for n, text in parts:
            entry.pages.append((last + n, text))
            entry.where[last + n] = f"Exhibit {number}, p. {n}"
        last += count
        name = ag.title(pages)
        size = f"{count} page{'s' if count != 1 else ''}"
        whole = sum(len(t) for _, t in pages) <= budget
        entry.agreements.append(f"Exhibit {number}" + (f", {name}" if name else "")
                                + (f" (in full, {size})" if whole else f" (key passages from {size})"))


# ----------------------------------------------------------------------------------------------- the AI file
RULES = """You are a high yield credit analyst on a student-managed bond fund (CREDIT, Virginia Tech). We own the
bonds listed under each company below. For EVERY 8-K in this file, read the whole filing (the 8-K and its exhibits)
and grade how much it matters to OUR BOND, from 1 to 10. The grade is the SIZE of the effect, good or bad:

  10  our bond's payments are at risk now: default, acceleration, bankruptcy, missed payment, going concern
  8-9 a big change to our credit or to our bond itself: our bond being called, redeemed, tendered for or exchanged;
      the company being bought, merging, or a change of control; new debt that ranks ahead of us (secured, or at a
      subsidiary) and is large for the company; a large acquisition, above all with debt; a restatement; a covenant
      amendment or waiver; a downgrade; a large impairment or restructuring; the CEO or CFO leaving suddenly
  5-7 worth reading this week: a refinancing, a large share sale, a sizeable asset sale, a new or amended credit
      agreement, guidance cut or raised, an auditor change, a large customer or contract won or lost
  3-4 good to know: results or monthly figures in line with what was expected, routine debt, board or management
      changes
  1-2 routine: shareholder votes, bylaw changes, investor presentations with nothing new, exhibits only

Judge it for a bondholder, not a shareholder: what matters is the company's ability to pay us back, where our bond
ranks, its covenants and call schedule, and leverage and liquidity. Use the bond's own terms given below, and look
for our bond by its coupon and maturity anywhere in the filing: news about it is often one line under "use of
proceeds". Do the sums that matter for us (a call price against par, new debt against debt repaid).

Start each headline with "Good for our bond:", "Bad for our bond:", "Mixed for our bond:" or "Neutral for our bond:".
If the filing leans on an exhibit that is not in this file, say so under "watch" and do not guess what it says.

Agreements filed with an 8-K (indentures, credit agreements, merger agreements) come after it. Long ones are given as
key passages, with [...] where text is left out. Use them: the size, rate and maturity of new debt, what secures it
and whether it ranks ahead of our bond, limits on more debt, liens and payments to owners, change of control,
financial covenants, and how our own bond is treated. An amendment often attaches the whole amended agreement: say
what is NEW, not terms that were there before. Never say an agreement lacks a term because the passages do not show it.

Every point must quote the filing word for word (a short quote, 5 to 25 words) and give the page it is on, as the
page numbers in this file show them ([Page n]). Do not use anything that is not in the filing for a quoted point.

Reply with ONE fenced json block and nothing else, a list with one object per 8-K, in this shape:

```json
[
  {
    "id": "the name between the === marks, copied exactly",
    "grade": 8,
    "read": "Read now",
    "headline": "Bad for our bond: one line on what happened and why it matters to us",
    "why_grade": "Two or three sentences on why this grade and not one higher or lower",
    "what_changed": [{"point": "What changed, in plain words", "quote": "words from the filing", "page": 1}],
    "our_bond": [{"point": "What it means for our bond (ranking, covenants, leverage, liquidity, call)",
                  "quote": "words from the filing", "page": 1}],
    "numbers": [{"point": "A key figure: $ amount, rate, maturity, leverage", "quote": "words from the filing",
                 "page": 1}],
    "watch": ["What to check next or watch for (no quote needed)"]
  }
]
```

"read" is one of: "Read now", "Read this week", "Skim". Give 1 to 4 points in each list; "numbers" may be empty if
the filing has none. Keep every point to one line."""

FIRST_MESSAGE = ("The attached file holds 8-Ks filed by companies whose bonds we own. Follow the rules at the top of "
                 "the file and grade every 8-K in it. Reply with the json block only.")
NEXT_MESSAGE = "Next part attached: same rules, same json format."


def _bond_line(p) -> str:
    bits = [p.bond or "bond"]
    if p.coupon is not None:
        bits.append(f"{p.coupon:g}% coupon")
    if p.maturity:
        bits.append(f"matures {p.maturity.isoformat()}")
    if p.rating:
        bits.append(f"rated {p.rating}")
    if p.par:
        bits.append(f"we hold ${p.par:,.0f} face")
    if p.calls:
        bits.append(f"calls: {p.calls}")
    return "; ".join(bits)


def _block(e: Entry) -> str:
    out = [f"=== {e.id} ===", f"Company: {e.company}" + (f" ({e.ticker})" if e.ticker else ""),
           f"Filed: {e.filing.filed}   Form: {e.filing.form}   Items: {e.items()}",
           f"Link: {e.url}", "Our bonds in this company:"]
    out += [f"  - {_bond_line(p)}" for p in e.bonds] or ["  - (none listed)"]
    out.append("Filing text:")
    left = FILING_CHARS
    for num, text in (p for p in e.pages if p[0] not in e.where):
        if left <= 0:
            out.append("[The rest of the filing is left out to keep the file short.]")
            break
        t = text[:min(PAGE_CHARS, left)]
        left -= len(t)
        out.append(f"[Page {num}]\n{t}")
    if e.agreements:
        out.append("Agreements filed with this 8-K: " + "; ".join(e.agreements))
        out += [f"[Page {num}] ({e.where[num]})\n{text}" for num, text in e.pages if num in e.where]
    if e.left_out:
        out.append("Not in this file: " + " ".join(e.left_out))
    return "\n".join(out)


def ai_files(entries: list, today: Optional[dt.date] = None) -> list:
    """The AI file(s): the rules, then one block per 8-K under its own name (Entry.id). As few parts as fit
    PART_CHARS; each part repeats the rules."""
    head = f"{RULES}\n\nToday is {(today or dt.date.today()).isoformat()}.\n"
    parts, cur = [], []
    size = len(head)
    for e in entries:
        b = _block(e)
        if cur and size + len(b) > PART_CHARS:
            parts.append(cur)
            cur, size = [], len(head)
        cur.append(b)
        size += len(b) + 2
    if cur:
        parts.append(cur)
    total = len(parts)
    return [head + (f"\nThis is part {i} of {total}: grade only the 8-Ks in this part.\n" if total > 1 else "")
            + "\n\n" + "\n\n".join(p) for i, p in enumerate(parts, 1)]


def ids(entries: list) -> dict:
    """{the name the AI file gives each 8-K: its entry key}."""
    return {e.id: e.key for e in entries}


# ----------------------------------------------------------------------------------------------- the reply
@dataclass
class Point:
    point: str
    quote: str
    page: Optional[int]
    where: str = ""                          # "Exhibit 10.1, p. 43" when the quote is in an attached agreement

    @property
    def source(self) -> str:
        return self.where or f"p. {self.page}"


@dataclass
class Grade:
    grade: Optional[int]                     # None when no quote checked out
    read: str = ""
    headline: str = ""
    why: str = ""
    changed: list = field(default_factory=list)     # [Point], quotes checked
    bond: list = field(default_factory=list)
    numbers: list = field(default_factory=list)
    watch: list = field(default_factory=list)       # [str]
    unchecked: list = field(default_factory=list)   # [Point] whose quote was not found on its page
    on: str = ""                                    # the day it was graded (ISO)
    agreements: int = 0                             # how many attached agreements the AI was given

    @property
    def colour(self) -> str:
        return colour(self.grade)


def _flat(s: str) -> str:
    s = (s or "").lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-").replace("\u00a0", " ")
    return re.sub(r"[^a-z0-9$%.,'\-]+", " ", s).strip()


def found(quote: str, pages: list, page: Optional[int]) -> Optional[int]:
    """The page the quote is on (the one named first, then any other), or None. Small differences in spaces,
    punctuation and quote marks are allowed; a quote cut with '...' must have every piece on that page."""
    pieces = [_flat(x) for x in re.split(r"\.{3}|…", quote or "") if len(_flat(x)) >= 8]
    if not pieces:
        return None
    order = sorted(pages, key=lambda p: p[0] != page)
    for num, text in order:
        flat = _flat(text)
        if all(x.rstrip(".,") in flat for x in pieces):
            return num
    return None


def _blocks(text: str) -> list:
    """Every json list in the text (one per pasted reply), fenced or not."""
    out = []
    fenced = re.findall(r"```(?:json)?\s*(.*?)```", text or "", re.S)
    for chunk in fenced or [text or ""]:
        chunk = chunk.strip()
        start = chunk.find("[")
        if start < 0:
            continue
        try:
            got = json.loads(chunk[start:chunk.rfind("]") + 1])
        except ValueError:
            continue
        if isinstance(got, dict):
            got = [got]
        out += [x for x in got if isinstance(x, dict)]
    return out


def _points(raw, pages: list, where: dict) -> tuple:
    ok, bad = [], []
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not str(x.get("point", "")).strip():
            continue
        try:
            page = int(x.get("page")) if x.get("page") not in (None, "") else None
        except (TypeError, ValueError):
            page = None
        p = Point(str(x["point"]).strip(), str(x.get("quote", "")).strip(), page)
        at = found(p.quote, pages, page)
        if at is None:
            bad.append(p)
        else:
            p.page, p.where = at, where.get(at, "")
            ok.append(p)
    return ok, bad


def read_replies(text: str, entries: list, graded: tuple = (), today: Optional[dt.date] = None) -> tuple:
    """({entry key: Grade}, problems): the pasted reply (one or several) read and checked. A grade whose every
    quote fails is kept with grade None, so the points that failed can be shown. graded: keys that already have a
    grade, which are not reported as missing."""
    by_id = ids(entries)
    by_key = {e.key: e for e in entries}
    got, problems = {}, []
    blocks = _blocks(text)
    if not blocks:
        return {}, ["No json block found in the reply. Paste the AI's whole reply, starting at ```json."]
    for b in blocks:
        key = by_id.get(str(b.get("id", "")).strip())
        if key is None:
            problems.append(f"The reply has an 8-K the file did not ask about ({b.get('id')!r}): left out.")
            continue
        e = by_key[key]
        changed, bad1 = _points(b.get("what_changed"), e.pages, e.where)
        bond, bad2 = _points(b.get("our_bond"), e.pages, e.where)
        numbers, bad3 = _points(b.get("numbers"), e.pages, e.where)
        try:
            grade = max(1, min(10, int(round(float(b.get("grade"))))))
        except (TypeError, ValueError):
            grade = None
        if not (changed or bond or numbers):
            grade = None                                   # nothing checked out: the grade cannot be trusted
        read = str(b.get("read", "")).strip()
        got[key] = Grade(grade, read if read in READ else "", str(b.get("headline", "")).strip(),
                         str(b.get("why_grade", "")).strip(), changed, bond, numbers,
                         [str(w).strip() for w in (b.get("watch") or []) if str(w).strip()][:6],
                         bad1 + bad2 + bad3, (today or dt.date.today()).isoformat(), len(e.agreements))
    missing = [i for i, k in by_id.items() if k not in got and k not in graded]
    if missing and got:
        problems.append(f"Not graded yet: {', '.join(missing)}. Send the next part, or ask the AI to grade them.")
    return got, problems


# ----------------------------------------------------------------------------------------------- kept grades
def outdated(entry: Entry, g: Optional[Grade]) -> bool:
    """True for a grade made without the agreements the app now reads: worth grading again."""
    return g is not None and g.grade is not None and bool(entry.agreements) and not g.agreements


SAVED_FOLDER = "Portfolio 8-K grades"      # where the team's grades are kept, one small file per 8-K


def saved_name(key: str) -> str:
    return f"8k_grade_{key}.json"


def to_json(entry: Entry, g: Grade) -> bytes:
    """A grade as a file. Only checked grades are worth keeping: the caller leaves out those with grade None."""
    return json.dumps({"acc": entry.key, "company": entry.company, "ticker": entry.ticker, "filed": entry.filing.filed,
                       **asdict(g)}, indent=1, ensure_ascii=False).encode("utf-8")


def from_json(data: bytes, entry: Entry) -> Optional[Grade]:
    """The kept grade of this 8-K, or None when the file is damaged or belongs to another filing."""
    try:
        d = json.loads(data.decode("utf-8"))
        if d.get("acc") != entry.key:
            return None
        pts = {k: [Point(str(p["point"]), str(p["quote"]), p.get("page"), str(p.get("where") or "")) for p in d.get(k) or []]
               for k in ("changed", "bond", "numbers", "unchecked")}
        return Grade(max(1, min(10, int(d["grade"]))), str(d.get("read") or ""), str(d.get("headline") or ""),
                     str(d.get("why") or ""), watch=[str(w) for w in d.get("watch") or []], on=str(d.get("on") or ""),
                     agreements=int(d.get("agreements") or 0), **pts)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
