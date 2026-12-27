"""Reading deal documents (PDFs): the text of every page, with its PDF page number.

Milestone 3. No AI here: this file only reads, cleans, labels and searches the text.

  read_pdf(data, name)        -> Document (one Page per PDF page; page 1 = first page of the file)
  load_or_read(data, name)    -> the same, saved in document_cache/ so re-reading the same file is instant
  find(doc, phrase)           -> every page a phrase is on, with a snippet
  check_citation(quote, ...)  -> is a saved quote really on the page it cites?

Page numbers are PDF page numbers, not the numbers printed on the pages (BUILD_PLAN: citations use the
PDF page number). Main reader: pdfium (fast). Backup: pdfplumber, if pdfium cannot open the file.
Nothing here is company-specific: document types and dates are found from wording every indenture,
credit agreement and SEC filing uses.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

CACHE_VERSION = 1
EMPTY_PAGE_CHARS = 20          # fewer characters than this = no text (probably a scanned image)

# Document types (the same keys the sidebar checklist uses)
TYPE_LABELS = {
    "indenture": "Bond indenture",
    "term_loan": "Term loan credit agreement",
    "revolver": "Revolver credit agreement",
    "10q": "10-Q",
    "10k": "10-K",
    "8k": "8-K",
    "earnings": "Earnings release / call",
    "presentation": "Investor presentation",
    "rating": "Rating agency report",
    "research": "Industry or analyst report",
    "other": "Other",
}


class DocumentError(Exception):
    """A file that cannot be read, with a message in plain English."""


@dataclass
class Page:
    number: int            # PDF page number (1 = first page of the file)
    text: str              # cleaned text (repeated headers/footers removed)
    raw: str               # exactly what the reader gave

    @property
    def empty(self) -> bool:
        """No text layer at all (a scanned image). A page that is blank apart from its header is fine."""
        return len(self.raw.strip()) < EMPTY_PAGE_CHARS


@dataclass
class Document:
    name: str
    fingerprint: str
    doc_type: str
    date: Optional[str]                     # ISO date, e.g. "2025-02-26"
    pages: list
    reader: str                             # "pdfium" or "pdfplumber"
    removed_lines: list = field(default_factory=list)   # repeated header/footer lines taken out
    type_guessed: bool = True               # False once the user picks the type
    date_guessed: bool = True

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def empty_pages(self) -> list:
        return [p.number for p in self.pages if p.empty]

    @property
    def status(self) -> str:
        e = self.empty_pages
        if not e:
            return "✓ text on every page"
        if len(e) == self.page_count:
            return "⚠ no text on any page (probably a scanned document: it needs OCR, which is not built)"
        return f"⚠ {len(e)} page{'s' if len(e) > 1 else ''} with no text (probably scanned): " + _ranges(e)

    @property
    def type_label(self) -> str:
        return TYPE_LABELS.get(self.doc_type, self.doc_type)

    def page(self, number: int) -> Optional[Page]:
        return self.pages[number - 1] if 1 <= number <= len(self.pages) else None


def _ranges(nums: list) -> str:
    """[1,2,3,7] -> 'pages 1-3, 7'."""
    out, start, prev = [], None, None
    for n in nums + [None]:
        if start is None:
            start = prev = n
        elif n is not None and n == prev + 1:
            prev = n
        else:
            out.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = prev = n
    return "pages " + ", ".join(out)


# ------------------------------------------------------------------ reading

def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:20]


def _read_pdfium(data: bytes) -> list:
    import pypdfium2 as pdfium
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as e:
        msg = str(e).lower()
        if "password" in msg:
            raise DocumentError("the file is password protected. Remove the password and upload it again.")
        raise DocumentError(f"this does not look like a PDF the app can open ({e}).")
    try:
        return [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))]
    finally:
        pdf.close()


def _read_pdfplumber(data: bytes) -> list:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return [p.extract_text() or "" for p in pdf.pages]


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"￾\n", "-", text)           # pdfium marks a hyphen at a line end this way: re-join
    text = text.replace("￾", "-\n")
    return text


_PAGE_MARK = re.compile(r"\d+\s*/\s*\d+|[-–—]\s*\d+\s*[-–—]")
_AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+")
_COLUMNS = re.compile(r"\b(?:months?|years?|weeks?|quarters?|periods?)\s+end(?:ed|ing)\b|\bin (?:millions|thousands|billions)\b", re.I)


def _can_repeat(line: str) -> bool:
    """Whether a line can be a page's header or footer. A number of a table never is ("3,262.3" and "1,047.9" look alike without
    their digits), nor a row of them ("Total $3,262.3 $1,047.9") or the words over its columns ("Nine Months Ended September 30,")."""
    line = line.strip()
    return bool(re.search(r"[^\W\d_]", line) or _PAGE_MARK.fullmatch(line)) and not _COLUMNS.search(line) and len(_AMOUNT.findall(line)) < 2


def _line_key(line: str) -> str:
    """Header/footer lines differ only by numbers (page 6/149, times): compare them without digits."""
    return re.sub(r"\d+", "#", line.strip())


def clean_pages(raw_pages: list) -> tuple:
    """Remove lines that repeat on at least half the pages (browser print headers, footers with
    page numbers, running titles). Fix superscripts the PDF stores apart ('91 st' -> '91st')."""
    tidy = [_tidy(t) for t in raw_pages]
    counts = {}
    for t in tidy:
        for key in {_line_key(l) for l in t.split("\n") if _can_repeat(l)}:
            counts[key] = counts.get(key, 0) + 1
    n = len(tidy)
    repeated = {k for k, c in counts.items() if n >= 3 and c >= max(3, n / 2) and len(k) > 3}
    cleaned = []
    for t in tidy:
        lines = [l for l in t.split("\n") if _line_key(l) not in repeated or not _can_repeat(l)]
        text = "\n".join(lines)
        text = re.sub(r"(\d)\s+(st|nd|rd|th)\b", r"\1\2", text)
        text = re.sub(r"(\w)-[ \t]*\n[ \t]*(\w)", r"\1-\2", text)   # "Fall-<line break>Away" -> "Fall-Away"
        cleaned.append(text.strip())
    removed = sorted(repeated)
    return cleaned, removed


def read_pdf(data: bytes, name: str) -> Document:
    if not data[:1024].lstrip().startswith(b"%PDF"):
        raise DocumentError("this file is not a PDF.")
    reader = "pdfium"
    try:
        raw = _read_pdfium(data)
    except DocumentError:
        raise
    except Exception:                       # pdfium failed for another reason: try the backup reader
        reader = "pdfplumber"
        try:
            raw = _read_pdfplumber(data)
        except Exception as e:
            raise DocumentError(f"neither PDF reader could open this file ({e}).")
    if not raw:
        raise DocumentError("the PDF has no pages.")
    text, removed = clean_pages(raw)
    pages = [Page(i + 1, t, r) for i, (t, r) in enumerate(zip(text, raw))]
    head = " ".join(p.text for p in pages[:3])
    doc_type = guess_type(head, name)
    return Document(name, fingerprint(data), doc_type, guess_date(head, doc_type), pages, reader, removed)


# ------------------------------------------------------------ pasted text (no PDF)

PART_CHARS = 3000          # a pasted text is split into parts of about this size; each part acts as a page
PASTED = "pasted"          # Document.reader for a pasted text


def split_parts(text: str, size: int = PART_CHARS) -> list:
    """The text in parts of about `size` characters, split between paragraphs (else lines, else sentences)."""
    text = re.sub(r"\r\n?", "\n", text or "").strip()
    pieces = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
    small = []
    for x in pieces:                                  # a paragraph longer than a part: by lines, then sentences
        while len(x) > size:
            cut = x.rfind("\n", 0, size)
            if cut < size // 3:
                cut = max(x.rfind(". ", 0, size) + 1, 0) or size
            small.append(x[:cut].strip())
            x = x[cut:].strip()
        if x:
            small.append(x)
    parts, cur = [], ""
    for x in small:
        if cur and len(cur) + len(x) + 2 > size:
            parts.append(cur)
            cur = x
        else:
            cur = f"{cur}\n\n{x}" if cur else x
    if cur:
        parts.append(cur)
    return parts


def from_text(text: str, name: str, doc_type: str) -> Document:
    """A document from pasted text (e.g. an earnings call transcript copied from a website). Its numbered parts
    stand in for pages, so quotes are checked against the part they cite."""
    parts = split_parts(text)
    if not parts:
        raise DocumentError("the pasted text is empty.")
    pages = [Page(i + 1, t, t) for i, t in enumerate(parts)]
    fp = fingerprint(("pasted|" + doc_type + "|" + "\n".join(parts)).encode("utf-8"))
    return Document(name, fp, doc_type, guess_date(" ".join(parts[:2]), doc_type), pages, PASTED, [],
                    type_guessed=False)


def picture_only(doc: Document) -> str:
    """'' when the document has text; otherwise a plain warning (a scanned PDF or a deck saved as pictures)."""
    e, n = len(doc.empty_pages), doc.page_count
    if n and e == n:
        return (f"{doc.name} has no text on any page: it is pictures only (for example a scanned copy, or slides "
                "saved as images). The AI would get an empty file. Copy the text from the company's website and "
                "use \"Paste the text instead\", or find a version of the PDF with text.")
    if n and e >= max(2, n / 2):
        return (f"{doc.name}: {e} of {n} pages have no text (pictures only), so anything on them cannot be read. "
                "If guidance is on those pages, paste the text instead.")
    return ""


# ------------------------------------------------------------ type and date

def guess_type(text: str, name: str = "") -> str:
    """From the title area (first ~2,500 characters); the file name only as a last resort."""
    t = re.sub(r"\s+", " ", text).upper()[:2500]
    first = lambda *pats: min((m.start() for p in pats for m in [re.search(p, t)] if m), default=None)
    if first(r"FORM 10-Q\b", r"QUARTERLY REPORT PURSUANT TO SECTION 13"):
        return "10q"
    if first(r"FORM 10-K\b", r"ANNUAL REPORT PURSUANT TO SECTION 13"):
        return "10k"
    if first(r"FORM 8-K\b", r"CURRENT REPORT PURSUANT TO SECTION 13"):
        return "8k"
    rev = first(r"REVOLVING CREDIT AGREEMENT", r"REVOLVING CREDIT FACILITY AGREEMENT")
    tl = first(r"TERM LOAN [A-Z0-9 ]{0,12}CREDIT AGREEMENT", r"TERM LOAN AGREEMENT")
    if rev is not None or tl is not None:
        return "revolver" if tl is None or (rev is not None and rev < tl) else "term_loan"
    if first(r"\bINDENTURE\b") is not None and first(r"\bTRUSTEE\b", r"\bNOTES DUE\b") is not None:
        return "indenture"
    if first(r"S&P GLOBAL RATINGS", r"MOODY'S INVESTORS SERVICE", r"FITCH RATINGS") is not None:
        return "rating"
    if first(r"INVESTOR PRESENTATION", r"INVESTOR DAY") is not None:
        return "presentation"
    if first(r"(FIRST|SECOND|THIRD|FOURTH)[- ]QUARTER [0-9]{4} RESULTS", r"REPORTS .{0,40}RESULTS",
             r"EARNINGS (RELEASE|CALL)") is not None:
        return "earnings"
    n = name.lower()
    for key, words in (("indenture", ("indenture",)), ("revolver", ("revolver", "revolving")),
                       ("term_loan", ("term loan", "tla", "tlb")), ("10q", ("10q", "10-q")),
                       ("10k", ("10k", "10-k")), ("8k", ("8k", "8-k")), ("presentation", ("presentation",)),
                       ("earnings", ("earnings",))):
        if any(w in n for w in words):
            return key
    return "other"


MONTH_DATE = r"((?:January|February|March|April|May|June|July|August|September|October|November|December)" \
             r"\s+\d{1,2},\s+\d{4})"


def _parse(s: str) -> Optional[str]:
    try:
        return dt.datetime.strptime(re.sub(r"\s+", " ", s), "%B %d, %Y").date().isoformat()
    except ValueError:
        return None


def guess_date(text: str, doc_type: str = "") -> Optional[str]:
    t = re.sub(r"\s+", " ", text)
    pats = []
    if doc_type in ("10q", "10k"):
        pats += [r"for the (?:quarterly period|fiscal year|year) ended\s+" + MONTH_DATE]
    pats += [r"dated as of\s+" + MONTH_DATE, r"dated\s+" + MONTH_DATE, MONTH_DATE]
    for p in pats:
        m = re.search(p, t, re.I)
        if m and _parse(m.group(1)):
            return _parse(m.group(1))
    return None


# ---------------------------------------------------------------- caching

def _cache_path(folder: Path, fp: str) -> Path:
    return Path(folder) / f"{fp}.json"


def to_json(doc: Document) -> str:
    """The document with its text, parts and fingerprint, as from_json reads it back."""
    return json.dumps({**asdict(doc), "cache_version": CACHE_VERSION})


def from_json(text: str) -> Optional[Document]:
    """The document to_json wrote; None when it is damaged or from another version."""
    try:
        d = json.loads(text)
        if d.pop("cache_version", None) != CACHE_VERSION:
            return None
        d["pages"] = [Page(**x) for x in d["pages"]]
        if any(not _can_repeat(x) for x in d.get("removed_lines") or []):      # saved when table numbers were taken for footers
            text, d["removed_lines"] = clean_pages([p.raw for p in d["pages"]])
            for p, t in zip(d["pages"], text):
                p.text = t
        return Document(**d)
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def save(doc: Document, folder: Path) -> None:
    from . import cache_files
    try:
        cache_files.write(_cache_path(folder, doc.fingerprint), to_json(doc))
    except OSError:
        pass                             # a full or read-only disk: the document still works, only read again


def load(folder: Path, fp: str) -> Optional[Document]:
    p = _cache_path(folder, fp)
    if not p.exists():
        return None
    try:
        return from_json(p.read_text(encoding="utf-8"))
    except ValueError:
        return None                      # a damaged cache file is simply read again


def load_or_read(data: bytes, name: str, folder: Optional[Path] = None) -> Document:
    """Use the saved copy when this exact file was read before; otherwise read and save it."""
    fp = fingerprint(data)
    if folder is not None:
        doc = load(folder, fp)
        if doc is not None:
            doc.name = name
            return doc
    doc = read_pdf(data, name)
    if folder is not None:
        save(doc, folder)
    return doc


def set_type_and_date(doc: Document, doc_type: Optional[str], date: Optional[str], folder: Optional[Path]):
    """The user's corrections; saved so they stick."""
    if doc_type and doc_type != doc.doc_type:
        doc.doc_type, doc.type_guessed = doc_type, False
    if date != doc.date:
        doc.date, doc.date_guessed = date, False
    if folder is not None:
        save(doc, folder)


# ---------------------------------------------------------------- searching

def _pattern(phrase: str) -> Optional[re.Pattern]:
    """Words of the phrase in order, with any spacing, line breaks or punctuation between them."""
    phrase = re.sub(r"(\d)\s+(st|nd|rd|th)\b", r"\1\2", phrase)
    words = re.findall(r"\w+", phrase)
    if not words:
        return None
    return re.compile(r"\W+".join(re.escape(w) for w in words), re.I)


def _parts(quote: str) -> list:
    """A quote shortened with '...' is checked part by part."""
    return [p for p in re.split(r"\.\s*\.\s*\.|…", quote) if re.search(r"\w", p)]


@dataclass
class Hit:
    page: int
    snippet: str


def find(doc: Document, phrase: str, max_hits: int = 50, width: int = 90) -> list:
    pat = _pattern(phrase)
    if pat is None:
        return []
    hits = []
    for p in doc.pages:
        for m in pat.finditer(p.text):
            a, b = max(0, m.start() - width), min(len(p.text), m.end() + width)
            snip = re.sub(r"\s+", " ", p.text[a:b]).strip()
            hits.append(Hit(p.number, ("…" if a else "") + snip + ("…" if b < len(p.text) else "")))
            if len(hits) >= max_hits:
                return hits
    return hits


def _on(text: str, parts: list) -> bool:
    """All parts appear, in order."""
    pos = 0
    for part in parts:
        m = _pattern(part).search(text, pos)
        if not m:
            return False
        pos = m.end()
    return True


FOUND, OTHER_PAGE, NOT_FOUND, NO_DOCUMENT = "found", "other page", "not found", "no document"


@dataclass
class CitationCheck:
    document: str           # the terms file's document key, e.g. "revolver"
    page: Optional[int]
    section: str
    quote: str
    result: str             # FOUND / OTHER_PAGE / NOT_FOUND / NO_DOCUMENT
    found_on: list = field(default_factory=list)
    file: str = ""

    @property
    def text(self) -> str:
        if self.result == FOUND:
            return f"✓ Found on p.{self.page}"
        if self.result == OTHER_PAGE:
            return f"⚠ Not on p.{self.page}; found on p." + ", ".join(map(str, self.found_on))
        if self.result == NO_DOCUMENT:
            return "– Document not uploaded or read before"
        return "✗ Not found in the document"


def check_citation(quote: str, page: Optional[int], doc: Optional[Document]) -> tuple:
    """(result, pages found on). A quote may run over onto the next page."""
    if doc is None:
        return NO_DOCUMENT, []
    parts = _parts(quote)
    if not parts:
        return NOT_FOUND, []

    def on_page(n):
        p, q = doc.page(n), doc.page(n + 1)
        return bool(p) and (_on(p.text, parts) or (q is not None and _on(p.text + "\n" + q.text, parts)))
    if page and on_page(page):
        return FOUND, [page]
    others = [p.number for p in doc.pages if on_page(p.number)]
    return (OTHER_PAGE, others[:5]) if others else (NOT_FOUND, [])


def collect_sources(obj, out=None) -> list:
    """Every {document, page, section, quote} citation inside a terms / capital-structure bundle."""
    out = [] if out is None else out
    if isinstance(obj, dict):
        if "quote" in obj and "document" in obj and not obj.get("tagged"):      # tagged: a number SEC publishes, no page
            out.append(obj)
        for v in obj.values():
            collect_sources(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_sources(v, out)
    return out


def saved_documents(folder: Optional[Path]) -> dict:
    """{file name: Document} for every PDF read before, from its saved text copy, so quotes can be checked
    without uploading the file again."""
    out = {}
    if folder is None or not Path(folder).is_dir():
        return out
    for p in sorted(Path(folder).glob("*.json")):
        doc = load(folder, p.stem)
        if doc is not None:
            out.setdefault(doc.name, doc)
    return out


def match_documents(doc_info: dict, docs: list, saved: Optional[dict] = None) -> dict:
    """terms-file document key -> the Document it refers to: an uploaded file of the same name first, then an
    uploaded file of the same type, then the saved copy of a file of the same name read in an earlier session
    (by name only, so another company's document is never used)."""
    out = {}
    for key, info in (doc_info or {}).items():
        same_name = [d for d in docs if d.name == info.get("file")]
        same_type = [d for d in docs if d.doc_type == (info.get("type") or "")]
        if same_name or same_type:
            out[key] = (same_name or same_type)[0]
        elif saved and info.get("file") in saved:
            out[key] = saved[info["file"]]
    return out


def check_citations(bundle: dict, docs: list, saved: Optional[dict] = None) -> list:
    """Check every saved quote against the uploaded documents (or their saved copies)."""
    info = (bundle.get("terms") or {}).get("documents") or {}
    matched = match_documents(info, docs, saved)
    seen, out = set(), []
    for s in collect_sources(bundle):
        key = s.get("document")
        if key not in info:
            continue                                  # e.g. the S&P report, which is not a deal PDF
        sig = (key, s.get("page"), s.get("quote"))
        if sig in seen:
            continue
        seen.add(sig)
        doc = matched.get(key)
        result, pages = check_citation(s.get("quote", ""), s.get("page"), doc)
        out.append(CitationCheck(key, s.get("page"), s.get("section", ""), s.get("quote", ""), result, pages,
                                 doc.name if doc else info[key].get("file", "")))
    return out


# ------------------------------------------------------------ SEC filings as web pages (EDGAR)

EDGAR = "edgar"            # Document.reader for a filing read from SEC EDGAR's HTML
_PAGE_BREAK = re.compile(r"<(?:hr|div|p)\b[^>]*(?:page-break-(?:before|after)\s*:\s*always|"
                         r"(?<!-)break-(?:before|after)\s*:\s*page)[^>]*>", re.I)
_DROP = re.compile(r"<(script|style|head|ix:header)\b.*?</\1\s*>", re.I | re.S)
_ROW_END = re.compile(r"</tr\s*>", re.I)
_CELL_END = re.compile(r"</t[dh]\s*>", re.I)
_LINE_END = re.compile(r"<br\s*/?>|</(?:p|div|li|h[1-6]|table|center)\s*>", re.I)


_CELL = re.compile(r"(<t[dh]\b[^>]*>)(.*?)(?=</t[dh]\s*>)", re.I | re.S)
CELL_CHARS = 200           # a longer cell is text laid out in a table, and keeps its paragraphs


def _one_line(m) -> str:
    """A table's cell on one line: some filings put every number in a paragraph of its own."""
    if re.search(r"<t[dhr]\b|<table\b", m[2], re.I) or len(re.sub(r"<[^>]+>|\s+", " ", m[2]).strip()) > CELL_CHARS:
        return m[0]
    return m[1] + _LINE_END.sub(" ", m[2])


def _html_text(fragment: str) -> str:
    """The words of an HTML fragment, one line per paragraph or table row, the cells of a row on one line."""
    t = _DROP.sub(" ", fragment)
    if not re.search(r"<pre\b", t, re.I):
        t = re.sub(r"\s+", " ", t)                                    # a line break in the file's code is only a space
    t = _CELL.sub(_one_line, t)
    t = _ROW_END.sub("\n", t)
    t = _CELL_END.sub("  ", t)
    t = _LINE_END.sub("\n", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = _html_unescape(t).replace("\xa0", " ").replace("​", "")
    lines = []
    for line in t.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        line = re.sub(r"\$ (?=\d)", "$", line)                       # "$ 1,234" (a table cell) -> "$1,234"
        line = re.sub(r"\( (?=\d)|(?<=\d) \)", lambda m: m.group().strip(), line)
        if line:
            lines.append(line)
    return "\n".join(lines)


def _html_unescape(t: str) -> str:
    import html
    return html.unescape(t)


def read_html(data: bytes, name: str, doc_type: Optional[str] = None, date: Optional[str] = None) -> Document:
    """A filing from SEC EDGAR (its HTML, as filed). It is split where the filing starts a new printed page, so
    page numbers count the filing's own pages; a filing with no page breaks is split into parts of about 3,000
    characters, like a pasted text."""
    html_ = data.decode("utf-8", "ignore")
    body = re.split(r"<body\b[^>]*>", html_, maxsplit=1, flags=re.I)[-1]
    chunks = [_html_text(c) for c in _PAGE_BREAK.split(body)]
    raw = [c for c in chunks if c.strip()]
    if len(raw) < 3:                                   # no printed pages marked: parts stand in for pages
        raw = split_parts("\n\n".join(raw))
    if not raw:
        raise DocumentError("the filing has no text.")
    text, removed = clean_pages(raw)
    pages = [Page(i + 1, t, r) for i, (t, r) in enumerate(zip(text, raw))]
    head = " ".join(p.text for p in pages[:3])
    kind = doc_type or guess_type(head, name)
    return Document(name, fingerprint(data), kind, date or guess_date(head, kind), pages, EDGAR, removed,
                    type_guessed=doc_type is None, date_guessed=date is None)


def join(docs: list, name: str) -> Document:
    """One document from several (an 8-K and its press release): their pages one after another."""
    pages, n = [], 0
    for d in docs:
        for p in d.pages:
            n += 1
            pages.append(Page(n, p.text, p.raw))
    fp = fingerprint("|".join(d.fingerprint for d in docs).encode("utf-8"))
    first = docs[0]
    return Document(name, fp, first.doc_type, first.date, pages, first.reader, [], first.type_guessed,
                    first.date_guessed)


# ------------------------------------------------------------ the sections of a 10-K or 10-Q

ITEM = re.compile(r"^\s*item\s+(\d{1,2}[a-c]?)\s*[.:]", re.I | re.M)


def item_pages(doc) -> dict:
    """{item number ("1", "1a", "7"...): the page its section starts on}, skipping the table of contents."""
    first = {}
    for p in doc.pages:
        found = [m.group(1).lower() for m in ITEM.finditer(p.text)]
        if len(set(found)) >= 5:                       # the table of contents
            continue
        for it in found:
            first.setdefault(it, p.number)
    return first


def mdna_pages(doc) -> list:
    """The pages of Management's Discussion and Analysis (10-K Item 7, 10-Q Part I Item 2); [] when not found."""
    it = item_pages(doc)
    if doc.doc_type == "10k":
        start, stop = it.get("7"), min((it[k] for k in ("7a", "8") if k in it and it[k] > it.get("7", 0)),
                                       default=None)
    elif doc.doc_type == "10q":
        start, stop = it.get("2"), min((it[k] for k in ("3", "4") if k in it and it[k] > it.get("2", 0)),
                                       default=None)
    else:
        return []
    if not start:
        return []
    return [n for n in range(start, (stop or doc.page_count + 1)) if doc.page(n) and not doc.page(n).empty]
