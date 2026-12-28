"""The company's own filings (10-Ks, 10-Qs and 8-Ks) straight from SEC EDGAR, so nobody has to download PDFs.

Free, no key. SEC asks every automated client to say who it is in a User-Agent header ("App name and an email") and
to stay under 10 requests a second; without the header it answers 403. The app's header is the SEC_USER_AGENT
setting (Streamlit secrets or .env, read by engine.keys.agent and sent to sec.gov only), never written in the code.

    filings(cik, forms, since)              -> [Filing]   newest first, older pages of the list read when needed
    core(filings)                           -> the filings a pitch needs: the latest 10-K, the one from two years
                                               earlier (together five years) and the latest 10-Q after it
    fetch_document(cik, filing, company)    -> documents.Document, read from the filing's HTML (8-Ks: with their
                                               press release exhibits)
    debt_documents(cik)                     -> DebtList: the latest 10-K's exhibit index (Item 15), every
                                               indenture and credit agreement it links to, and the latest 10-Q
    fetch_exhibit(exhibit, company)         -> documents.Document of one linked exhibit
    guidance_documents(cik, fs, company)    -> the latest earnings release and investor presentation (8-K item
                                               2.02, exhibit 99.x; the presentation may be a same-day item 7.01 8-K)

Every page read is saved on disk: a filing never changes, so it is downloaded once.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Callable, Optional

from . import cache_files
from . import documents as D
from . import keys
from . import predecessor
from .sec_facts import fiscal_end

CACHE = Path(__file__).resolve().parent.parent / "data" / "sec_filings"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
OLDER = "https://data.sec.gov/submissions/{name}"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{name}"
INDEX = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/index.json"
FORMS = ("10-K", "10-K/A", "10-KT", "10-Q", "10-Q/A", "8-K", "8-K/A")
RECHECK = 10 / 1440                # days: how old the list of filings may be when a fresh one is asked for
PAUSE = 0.12                       # seconds between requests: SEC's limit is 10 a second
EXHIBIT = re.compile(r"ex[-_]?99", re.I)          # an 8-K's press release or presentation (Exhibit 99.x)
MAX_EXHIBITS = 2
TYPES = {"10-K": "10k", "10-K/A": "10k", "10-KT": "10k", "10-Q": "10q", "10-Q/A": "10q", "8-K": "8k", "8-K/A": "8k"}

# What an 8-K's item numbers mean (SEC Form 8-K): the ones that matter for credit
ITEMS = {"1.01": "Material agreement", "1.02": "Agreement ended", "1.03": "Bankruptcy", "2.01": "Acquisition or sale",
         "2.02": "Results", "2.03": "New debt", "2.04": "Debt accelerated", "2.05": "Restructuring costs",
         "2.06": "Impairment", "3.01": "Listing notice", "3.02": "Share sale", "3.03": "Change to holders' rights", "4.01": "Auditor change",
         "4.02": "Restatement", "5.01": "Change of control", "5.02": "Officer change", "5.03": "Bylaws", "5.07": "Shareholder vote",
         "7.01": "Reg FD (presentation)", "8.01": "Other event", "9.01": "Exhibits"}
CREDIT_ITEMS = ("1.01", "1.02", "1.03", "2.01", "2.03", "2.04", "2.05", "2.06", "4.02")


class SecError(Exception):
    """SEC could not be reached or refused, in plain English."""


@dataclass
class Filing:
    form: str
    acc: str                      # accession number without dashes
    period: str                   # the report date ("" for most 8-Ks)
    filed: str
    primary: str                  # the main document's file name
    items: str = ""               # 8-K items, e.g. "2.01,9.01"
    description: str = ""
    cik: int = 0                  # the older registration it was filed under (engine/predecessor.py); 0: the company's own
    filer: str = ""               # that registration's name

    @property
    def accession(self) -> str:
        """As SEC prints it: 0000950170-24-012345."""
        a = self.acc
        return f"{a[:10]}-{a[10:12]}-{a[12:]}" if len(a) == 18 else a

    def item_names(self) -> list:
        return [ITEMS.get(i.strip(), i.strip()) for i in self.items.split(",") if i.strip() and i.strip() != "9.01"]

    def label(self) -> str:
        if self.form.startswith("8-K"):
            what = ", ".join(self.item_names()) or self.description or "8-K"
            return f"8-K filed {self.filed}: {what}"
        return f"{self.form} for the period ended {self.period or '?'} (filed {self.filed})"


# ----------------------------------------------------------------------------------------------- the User-Agent
def agent_is_set() -> bool:
    """True when the SEC_USER_AGENT setting is there (SEC may refuse the generic agent)."""
    return bool(keys.secret(keys.SEC_USER_AGENT))


# ----------------------------------------------------------------------------------------------- fetching
def _download(url: str, again: bool = True) -> bytes:
    req = urllib.request.Request(url, headers={**keys.agent(url), "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise SecError("SEC turned the request away for now (403). Wait a minute and try again; if it keeps "
                           "happening, whoever runs the app should check its SEC_USER_AGENT setting.") from e
        if e.code == 404:
            raise SecError(f"SEC has no such page ({url}).") from e
        if e.code >= 500 and again:                          # SEC's search is busy now and then: once more
            time.sleep(1.5)
            return _download(url, again=False)
        raise SecError(f"SEC answered {e.code} for {url}.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SecError(f"Could not reach SEC ({getattr(e, 'reason', e)}).") from e
    time.sleep(PAUSE)
    return data


def _get(url: str, path: Path, max_age_days: Optional[float] = None,
         download: Optional[Callable[[str], bytes]] = None, stale_ok: bool = True) -> bytes:
    """A page, saved on disk. Filings never change, so a saved one is used for good; the list of filings is read
    again once a day. A saved copy stands in when SEC cannot be reached, unless stale_ok is False."""
    if path.exists():
        fresh = max_age_days is None or (time.time() - path.stat().st_mtime) < max_age_days * 86400
        if fresh:
            return path.read_bytes()
    try:
        data = (download or _download)(url)
    except SecError:
        if stale_ok and path.exists():
            return path.read_bytes()
        raise
    try:
        cache_files.write(path, data)
    except OSError:
        pass
    return data


def _rows(block: dict) -> list:
    out = []
    forms = block.get("form") or []
    col = lambda k, i: (block.get(k) or [""] * len(forms))[i] if i < len(block.get(k) or []) else ""   # noqa: E731
    for i, form in enumerate(forms):
        out.append(Filing(form, str(col("accessionNumber", i)).replace("-", ""), col("reportDate", i) or "",
                          col("filingDate", i) or "", col("primaryDocument", i) or "", col("items", i) or "",
                          col("primaryDocDescription", i) or ""))
    return out


def reader(cache: Path, download=None) -> Callable:
    """How engine/predecessor.py reads SEC: through this module's saved copies; None when a page can't be read."""
    def get(url, path, days):
        try:
            return _get(url, cache / path, days, download)
        except Exception:                                    # noqa: BLE001  (then the company simply has no older self)
            return None
    return get


def older_names(fs: list) -> list:
    """The older registrations among these filings, by name."""
    return list(dict.fromkeys(f.filer for f in fs if f.filer))


def filings(cik, forms: tuple = FORMS, since: Optional[str] = None, cache: Optional[Path] = None,
            download: Optional[Callable[[str], bytes]] = None, fresh: bool = False) -> list:
    """The company's filings of these forms, newest first, filed on or after `since` (an ISO date). The newest
    thousand or so come in one list; older ones in further pages, read only when `since` reaches back to them.
    fresh: ask SEC again when the saved list is older than 10 minutes, and raise SecError rather than pass off an
    old list as today's (the New 8-Ks button)."""
    cik, cache = int(cik), cache or CACHE
    raw = json.loads(_get(SUBMISSIONS.format(cik=cik), cache / str(cik) / "submissions.json", RECHECK if fresh else 1,
                          download, stale_ok=not fresh))
    found = _rows(raw.get("filings", {}).get("recent", {}))
    oldest = min((f.filed for f in found if f.filed), default="")
    for page in raw.get("filings", {}).get("files", []) or []:
        if since and oldest and since < oldest and page.get("filingTo", "") >= since:
            more = json.loads(_get(OLDER.format(name=page["name"]), cache / str(cik) / page["name"], None, download))
            found += _rows(more)
    start = since or years_back(predecessor.YEARS)
    if any(f in forms for f in predecessor.ANNUAL) and predecessor.is_young(raw, start):
        for b in predecessor.before(cik, reader(cache, download), start):       # the same company under its older number
            try:
                old = filings(b.cik, forms, since, cache, download)
            except SecError:
                continue
            own = {f.acc for f in found}
            found += [replace(f, cik=f.cik or b.cik, filer=f.filer or b.name) for f in old if f.acc not in own]
    keep = [f for f in found if f.form in forms and f.acc and f.primary and (not since or f.filed >= since)]
    return sorted(keep, key=lambda f: (f.filed, f.acc), reverse=True)


def years_back(years: int, today: Optional[dt.date] = None) -> str:
    t = today or dt.date.today()
    try:
        return t.replace(year=t.year - years).isoformat()
    except ValueError:                                   # 29 February
        return t.replace(year=t.year - years, day=28).isoformat()


def _fy(f: Filing) -> str:
    """The end of the fiscal year a 10-K is for: one in the first days of January belongs to the year before."""
    return fiscal_end(f.period or f.filed)


def _two_years(older: str, latest: str) -> bool:
    return older[:4] == str(int(latest[:4]) - 2)


def missing(name: str, filed: list, docs: list, today: Optional[dt.date] = None) -> list:
    """[(kind, what)] of the documents a pitch needs that SEC does not have, or that could not be read, so the app can ask for
    them. filed: core(...) of the company's filings. docs: the documents read from SEC, its earnings release among them."""
    today, out = today or dt.date.today(), []
    years = sorted((fiscal_end(d.date) for d in docs if d.doc_type == "10k" and d.date), reverse=True)
    listed = [_fy(f) for f in filed if f.form in ("10-K", "10-KT")]
    if not years:
        out.append(("10k", f"No 10-K for {name} could be read from SEC. Upload its latest 10-K and the one from two years before."))
    else:
        newest = max(listed + years)
        if years[0] < newest:
            out.append(("10k", f"The FY{newest[:4]} 10-K could not be read from SEC. Upload it."))
        want = int(newest[:4]) - 2
        if not any(y[:4] == str(want) for y in years):
            other = [y for y in years if y != newest]
            out.append(("10k", f"No FY{want} 10-K for {name} was found on SEC" + (f", so the FY{other[0][:4]} one was pulled instead" if other else
                                                                               ", so there is only one 10-K") + ". Upload it if you have it."))
    if not any(d.doc_type == "10q" for d in docs):
        last = max(listed + years, default="")
        if any(f.form == "10-Q" for f in filed) or not last or (today - dt.date.fromisoformat(last[:10])).days > QUARTER_DUE:
            out.append(("guide", f"No recent 10-Q for {name} could be read from SEC. Upload the latest one."))
    if not any(d.doc_type == "earnings" for d in docs):
        out.append(("guide", f"No earnings release for {name} was found on SEC. Upload the latest one."))
    return out


QUARTER_DUE = 140                  # days after a year end by which the first 10-Q is out (a quarter, and SEC's 45 days)


def core(fs: list) -> list:
    """The filings a pitch needs, newest first: the latest 10-K, the 10-K for two fiscal years before it (the two
    give five years of numbers) and the latest 10-Q when it is newer than the 10-K."""
    tenks = [f for f in fs if f.form in ("10-K", "10-KT")]
    out = []
    if tenks:
        latest = tenks[0]
        out.append(latest)
        older = [f for f in tenks[1:] if _two_years(_fy(f), _fy(latest))]
        out += older[:1] or tenks[1:2]                   # none from two years before: the one before gives four years
    qs = [f for f in fs if f.form == "10-Q" and (not out or (f.period or f.filed) > (out[0].period or out[0].filed))]
    out += qs[:1]
    return sorted(out, key=lambda f: f.filed, reverse=True)


def credit_8ks(fs: list) -> list:
    """The 8-Ks whose items matter for credit (deals, new debt, defaults, restructurings, impairments)."""
    return [f for f in fs if f.form.startswith("8-K") and any(i.strip() in CREDIT_ITEMS for i in f.items.split(","))]


# ----------------------------------------------------------------------------------------------- the documents
def _name(company: str, f: Filing) -> str:
    who = company.strip() or "Company"
    if f.form.startswith("10-K"):
        return f"{who} 10-K FY{_fy(f)[:4]} (SEC EDGAR)"
    if f.form.startswith("10-Q"):
        return f"{who} 10-Q {f.period or f.filed} (SEC EDGAR)"
    return f"{who} 8-K {f.filed} (SEC EDGAR)"


def _typed(cik: int, f: Filing, cache: Path, download) -> list:
    """[(exhibit type, file name)] of a filing's web pages from SEC's own list of it, as printed (EX-99.1, EX-10.2).
    A file's name often does not say what it is (Goodyear's release: "a2026q3earningsrelease.htm")."""
    name = f"{f.accession}-index-headers.html"
    page = _get(ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name=name), cache / str(f.cik or cik) / f.acc / name, None, download)
    return typed_pages(page.decode("utf-8", "ignore"))


def typed_pages(page: str) -> list:
    """[(exhibit type, file name)] of the web pages in SEC's "-index-headers.html" list of a filing."""
    import html as _html
    text = _html.unescape(page)
    return [(m.group(1), m.group(2)) for m in re.finditer(r"<TYPE>\s*([^\s<]+).*?<FILENAME>\s*([^\s<]+)", text, re.S)
            if m.group(2).lower().endswith((".htm", ".html"))]


def _exhibits(cik: int, f: Filing, cache: Path, download) -> list:
    return _exhibits_all(cik, f, cache, download)[:MAX_EXHIBITS]


AGREEMENT = re.compile(r"^EX-((?:2|4|10)(?:\.[0-9A-Za-z.()]+)?)$", re.I)    # merger, indenture and other agreements


def agreements(cik, f: Filing, cache: Optional[Path] = None,
               download: Optional[Callable[[str], bytes]] = None) -> list:
    """[(exhibit number, file name)] of the agreements filed with an 8-K: exhibits 2 (mergers and purchases), 4
    (indentures and notes) and 10 (credit and other agreements), in number order. The numbers come from SEC's own
    list of the filing, as a file's name often does not say (Iron Mountain: "amendmentno8toarcreditagre.htm")."""
    out = []
    for kind, file in _typed(int(cik), f, cache or CACHE, download):
        number = AGREEMENT.match(kind)
        if number:
            out.append((number.group(1), file))
    return sorted(out, key=lambda x: [int(n) for n in re.findall(r"\d+", x[0])])


def fetch_agreement(cik, f: Filing, file: str, cache: Optional[Path] = None,
                    download: Optional[Callable[[str], bytes]] = None) -> D.Document:
    """One agreement filed with an 8-K (a file name from agreements()), its pages numbered as printed."""
    return _exhibit_doc(int(cik), f, file, "other", cache or CACHE, download)


def fetch_document(cik, f: Filing, company: str = "", cache: Optional[Path] = None,
                   download: Optional[Callable[[str], bytes]] = None) -> D.Document:
    """The filing as a document the app can read and quote, its pages numbered as the filing prints them."""
    cik, cache = int(cik), cache or CACHE
    name = _name(company, f)
    kind = TYPES.get(f.form, "other")
    main = _get(ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name=f.primary), cache / str(f.cik or cik) / f.acc / f.primary, None,
                download)
    doc = D.read_html(main, name, kind, f.period or f.filed)
    if kind == "8k":
        parts = [doc]
        for ex in _exhibits(cik, f, cache, download):
            try:
                data = _get(ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name=ex), cache / str(f.cik or cik) / f.acc / ex, None, download)
                parts.append(D.read_html(data, name, kind, f.filed))
            except (SecError, D.DocumentError):
                continue
        if len(parts) > 1:
            doc = D.join(parts, name)
        doc.date = f.filed
    doc.type_guessed = doc.date_guessed = False
    return doc


# ----------------------------------------------------------------------------------------------- debt documents
# A 10-K's exhibit index (Item 15) lists every agreement still in force, each linked to where it was filed: the
# indentures as exhibits 4.x and the credit agreements and their amendments as exhibits 10.x. The app reads that
# table, so the bond function can pull the documents straight from SEC instead of having them uploaded.

_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}"
_NUMBER = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){0,2})\s*\(?[a-z]?\)?\s*([*+#†‡^]*)\s*$", re.I)
_ARCHIVE_LINK = re.compile(r"/Archives/edgar/data/(\d+)/([\d-]{18,20})/([^#?\s]+)", re.I)
INDENTURE = re.compile(r"\bindenture\b", re.I)
CREDIT = re.compile(r"credit agreement|loan agreement|credit facility|loan facility|term loan|revolving credit|"
                    r"note purchase agreement|receivables (?:purchase|financing|securitization)|"
                    r"securitization facility", re.I)
PAY = re.compile(r"incentive|compensation|award|employment|offer letter|severance|stock (?:option|purchase) plan|"
                 r"advisor agreement|retention|deferred comp|bonus", re.I)
PARTS_NOTE = "numbered parts, not printed pages"


@dataclass
class Exhibit:
    """One row of a 10-K's exhibit index, and where SEC keeps the document it links to."""
    number: str                   # "4.7", "10.37"
    description: str              # SEC's description, as the 10-K prints it
    cik: int = 0                  # where the linked file is kept (the filer of the exhibit)
    acc: str = ""                 # its filing's accession number, no dashes
    file: str = ""                # its file name in that filing
    filed: str = ""               # when that filing was filed (ISO), "" if the 10-K does not say
    kind: str = "other"           # indenture | credit | other
    source: str = ""              # which filing's exhibit index listed it (e.g. "10-K FY2025")

    @property
    def linked(self) -> bool:
        return bool(self.cik and self.acc and self.file)

    @property
    def debt(self) -> bool:
        """Indentures (supplemental ones too), credit agreements and their amendments: ticked to start with."""
        return self.kind in ("indenture", "credit")

    @property
    def url(self) -> str:
        return ARCHIVE.format(cik=self.cik, acc=self.acc, name=self.file) if self.linked else ""

    def short(self, n: int = 90) -> str:
        """The description without the incorporation note and the list of parties."""
        d = re.split(r"\s*\((?:incorporated|filed)\b", self.description, maxsplit=1, flags=re.I)[0]
        d = re.split(r",?\s+(?:by and )?(?:among|between)\b", d, maxsplit=1, flags=re.I)[0].strip(" ,.;")
        return d if len(d) <= n else d[:n].rsplit(" ", 1)[0].rstrip(" ,;(") + "..."

    def dated(self) -> Optional[str]:
        """The agreement's own date from its description ("dated as of May 24, 2023")."""
        m = re.search(r"dated(?: as of)?\s+(" + _MONTH + ")", self.description, re.I)
        return _iso(m.group(1)) if m else None

    def label(self) -> str:
        when = f" (filed {self.filed})" if self.filed else ""
        return f"Ex. {self.number}: {self.short()}{when}"


@dataclass
class DebtList:
    """What the bond function's SEC box offers: the debt documents in the latest 10-K's exhibit index (and the 10-Qs
    filed since, which list new agreements and amendments) and the latest 10-Q."""
    tenk: Optional[Filing]
    tenq: Optional[Filing]
    exhibits: list = field(default_factory=list)


def _iso(s: str) -> Optional[str]:
    try:
        return dt.datetime.strptime(re.sub(r"\s+", " ", s.strip()), "%B %d, %Y").date().isoformat()
    except ValueError:
        return None


def _cell_text(fragment: str) -> str:
    import html as _html
    t = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", _html.unescape(t).replace("\xa0", " ").replace("\u200b", "")).strip()


def _kind(number: str, description: str, marks: str) -> str:
    if "+" in marks or PAY.search(description):
        return "other"                            # management contracts and pay plans (SEC marks them +)
    if INDENTURE.search(description):
        return "indenture"
    if CREDIT.search(description):
        return "credit"
    return "other"


def exhibit_index(html_bytes: bytes, cik: int, acc: str, filed: str = "", source: str = "",
                  series: tuple = ("4", "10")) -> list:
    """The exhibits 4.x and 10.x of a 10-K's (or 10-Q's) exhibit index, in the order printed, with the file each one
    links to. An exhibit filed with this filing links by file name alone: it is in the same filing."""
    text = html_bytes.decode("utf-8", "ignore")
    out, seen = [], set()
    for row in re.findall(r"(?is)<tr\b.*?</tr\s*>", text):
        cells = [_cell_text(c) for c in re.findall(r"(?is)<t[dh]\b.*?</t[dh]\s*>", row)]
        cells = [c for c in cells if c]
        if len(cells) < 2:
            continue
        m = _NUMBER.match(cells[0])
        if not m or m.group(1).split(".")[0] not in series:
            continue
        number, marks = m.group(1), m.group(2) or ""
        description = " ".join(cells[1:]).strip()
        description = re.sub(r"\s+([.,;)])", r"\1", description)
        if len(description) < 12 or not re.search(r"[A-Za-z]{4}", description):
            continue
        ex = Exhibit(number, description, kind=_kind(number, description, marks), source=source)
        for href in re.findall(r"(?is)<a\b[^>]*href\s*=\s*[\"']([^\"']+)[\"']", row):
            href = href.strip()
            lk = _ARCHIVE_LINK.search(href)
            if lk:
                ex.cik, ex.acc, ex.file = int(lk.group(1)), lk.group(2).replace("-", ""), lk.group(3)
                break
            if not href.startswith(("#", "http", "mailto")) and re.search(r"\.(?:htm|html|txt)$", href.split("#")[0],
                                                                       re.I):
                ex.cik, ex.acc, ex.file = int(cik), acc, href.split("#")[0].split("/")[-1]
                break
        f = re.search(r"filed (?:with the (?:SEC|Securities and Exchange Commission) )?on\s+(" + _MONTH + ")",
                      description, re.I)
        ex.filed = (_iso(f.group(1)) if f else None) or (filed if ex.acc == acc or not ex.linked else "")
        key = (ex.number, ex.acc, ex.file) if ex.linked else (ex.number, ex.description)
        if key in seen:
            continue
        seen.add(key)
        out.append(ex)
    return out


def _main(cik: int, f: Filing, cache: Path, download) -> bytes:
    return _get(ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name=f.primary), cache / str(f.cik or cik) / f.acc / f.primary, None,
                download)


def debt_documents(cik, cache: Optional[Path] = None, download: Optional[Callable[[str], bytes]] = None,
                   fs: Optional[list] = None) -> DebtList:
    """The latest 10-K's indentures and credit agreements (with every other 4.x and non-pay 10.x exhibit, not
    ticked), the ones the 10-Qs filed since then add, and the latest 10-Q."""
    cik, cache = int(cik), cache or CACHE
    fs = fs if fs is not None else filings(cik, ("10-K", "10-KT", "10-Q"), cache=cache, download=download)
    tenk = next((f for f in fs if f.form in ("10-K", "10-KT")), None)
    later = [f for f in fs if f.form == "10-Q" and (tenk is None or f.filed > tenk.filed)]
    tenq = later[0] if later else next((f for f in fs if f.form == "10-Q"), None)
    out = DebtList(tenk, tenq)
    if tenk is None:
        return out
    year = _fy(tenk)[:4]
    out.exhibits = exhibit_index(_main(cik, tenk, cache, download), cik, tenk.acc, tenk.filed, f"10-K FY{year}")
    have = {(e.acc, e.file) for e in out.exhibits if e.linked}
    for q in reversed(later):                     # oldest first, so the list reads in the order things happened
        try:
            rows = exhibit_index(_main(cik, q, cache, download), cik, q.acc, q.filed, f"10-Q {q.period or q.filed}")
        except SecError:
            continue
        for e in rows:
            if e.kind != "other" and e.linked and (e.acc, e.file) not in have:
                have.add((e.acc, e.file))
                out.exhibits.append(e)
    return out


def _doc_type(ex: Exhibit, head: str) -> str:
    """indenture, revolver or term_loan: the description says first, then the document's own title."""
    if ex.kind == "indenture":
        return "indenture"
    d = ex.description
    if re.search(r"revolv|asset[- ]based|\bABL\b", d, re.I):
        return "revolver"
    if re.search(r"term loan", d, re.I):
        return "term_loan"
    guess = D.guess_type(head)
    if ex.kind == "credit":
        return guess if guess in ("revolver", "term_loan") else "term_loan"
    return guess


def _index_target(ex: Exhibit, cache: Path, download) -> str:
    """Older 10-Ks sometimes link to the filing's index page: the exhibit's own file is found in that filing."""
    try:
        idx = json.loads(_get(INDEX.format(cik=ex.cik, acc=ex.acc), cache / str(ex.cik) / ex.acc / "index.json",
                              None, download))
    except (SecError, ValueError):
        return ""
    names = [x.get("name", "") for x in (idx.get("directory", {}).get("item") or [])]
    major, _, minor = ex.number.partition(".")
    pat = re.compile(rf"ex(?:hibit)?[-_ ]?v?{major}(?:[-_.w]?0?{minor})?(?!\d)" if minor else
                     rf"ex(?:hibit)?[-_ ]?v?{major}(?!\d)", re.I)
    hits = [n for n in names if pat.search(n) and n.lower().endswith((".htm", ".html", ".txt"))]
    return sorted(hits, key=len)[0] if hits else ""


def fetch_exhibit(ex: Exhibit, company: str = "", cache: Optional[Path] = None,
                  download: Optional[Callable[[str], bytes]] = None) -> D.Document:
    """The linked exhibit as a document the app can read and quote. HTML exhibits keep their printed page numbers;
    an old plain-text exhibit (.txt) is split into numbered parts, and its name says so."""
    if not ex.linked:
        raise SecError(f"Exhibit {ex.number} has no link in the exhibit index: download it from SEC instead.")
    cache = cache or CACHE
    file = ex.file
    if re.search(r"-index\.html?$", file, re.I):
        file = _index_target(ex, cache, download)
        if not file:
            raise SecError(f"Exhibit {ex.number} links to its filing's index page, and the app could not find the "
                           "exhibit's own file there.")
    data = _get(ARCHIVE.format(cik=ex.cik, acc=ex.acc, name=file), cache / str(ex.cik) / ex.acc / file, None,
                download)
    who = company.strip() or "Company"
    name = f"{who} Ex. {ex.number} {ex.short(70)} (SEC EDGAR)"
    date = ex.dated() or ex.filed or None
    if file.lower().endswith(".txt"):
        text = data.decode("utf-8", "ignore")
        text = re.sub(r"(?is)<(?:SEC-HEADER|IMS-HEADER)>.*?</(?:SEC-HEADER|IMS-HEADER)>", " ", text)
        text = re.sub(r"(?i)</?(?:DOCUMENT|TYPE|SEQUENCE|FILENAME|DESCRIPTION|TEXT|PAGE)>[^\n]*", "\n", text)
        name = name.replace("(SEC EDGAR)", f"(SEC EDGAR, {PARTS_NOTE})")
        doc = D.from_text(text, name, "other")
        doc.reader = D.EDGAR
        head = " ".join(p.text for p in doc.pages[:2])
    else:
        doc = D.read_html(data, name, None, date)
        head = " ".join(p.text for p in doc.pages[:3])
        if doc.page_count and all(p.number for p in doc.pages) and _parts_only(data):
            doc.name = name.replace("(SEC EDGAR)", f"(SEC EDGAR, {PARTS_NOTE})")
    doc.doc_type = _doc_type(ex, head)
    doc.date = date or doc.date
    doc.type_guessed = ex.kind == "credit" and not re.search(r"revolv|term loan|asset[- ]based|\bABL\b",
                                                             ex.description, re.I)
    doc.date_guessed = date is None
    return doc


def _parts_only(data: bytes) -> bool:
    """True when an HTML filing marks no printed pages, so documents.read_html split it into parts instead."""
    body = re.split(r"<body\b[^>]*>", data.decode("utf-8", "ignore"), maxsplit=1, flags=re.I)[-1]
    return len([c for c in D._PAGE_BREAK.split(body) if D._html_text(c).strip()]) < 3


# ----------------------------------------------------------------------------------------------- what was pulled
# A saved company keeps only these references (not the files): picking it pulls the same files again, from the
# copies saved on disk when they are there, else from SEC.

def ref_exhibit(ex: Exhibit) -> dict:
    return {"what": "exhibit", **asdict(ex)}


def ref_filing(f: Filing, cik: int) -> dict:
    return {"what": "filing", **asdict(f), "cik": f.cik or int(cik)}


def from_ref(ref: dict):
    """An Exhibit or (cik, Filing) back from its saved reference."""
    r = {k: v for k, v in ref.items() if k != "what"}
    if ref.get("what") == "filing":
        cik = int(r.pop("cik", 0))
        keep = {k: r.get(k, "") for k in Filing.__dataclass_fields__ if k != "cik"}
        return cik, Filing(**keep)
    keep = {k: r[k] for k in Exhibit.__dataclass_fields__ if k in r}
    keep["cik"] = int(keep.get("cik") or 0)
    return Exhibit(**keep)


def fetch_ref(ref: dict, company: str = "", cache: Optional[Path] = None,
              download: Optional[Callable[[str], bytes]] = None) -> D.Document:
    got = from_ref(ref)
    if isinstance(got, Exhibit):
        return fetch_exhibit(got, company, cache, download)
    cik, f = got
    return fetch_document(cik, f, company, cache, download)


def pull_record(cik, ticker: str, name: str, refs: list) -> bytes:
    """The file a saved company keeps for its SEC documents: who the company is and which files were pulled."""
    return json.dumps({"version": 1, "cik": int(cik), "ticker": ticker, "name": name, "documents": refs},
                      indent=1).encode("utf-8")


def read_record(data: bytes) -> dict:
    try:
        rec = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return rec if isinstance(rec, dict) and isinstance(rec.get("documents"), list) else {}


# ----------------------------------------------------------------------------------------------- guidance
_RELEASE_FIRST = lambda n: (not re.search(r"99[-_.]?0?1(?!\d)", n, re.I), n)      # noqa: E731  (99.1: the release)


def guidance_filings(fs: list) -> tuple:
    """(the latest results 8-K (item 2.02), the 8-K with the presentation if filed apart from it the same day or the
    day after (item 7.01), or None for either)."""
    results = next((f for f in fs if f.form.startswith("8-K") and "2.02" in f.items), None)
    if results is None:
        return None, None
    day = dt.date.fromisoformat(results.filed)
    near = {day.isoformat(), (day + dt.timedelta(days=1)).isoformat()}
    deck = next((f for f in fs if f.form.startswith("8-K") and f.acc != results.acc and "7.01" in f.items
                 and "2.02" not in f.items and f.filed in near), None)
    return results, deck


def _exhibit_doc(cik: int, f: Filing, name: str, kind: str, cache: Path, download) -> D.Document:
    data = _get(ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name=name), cache / str(f.cik or cik) / f.acc / name, None, download)
    return D.read_html(data, name, kind, f.filed)


def guidance_documents(cik, fs: list, company: str = "", cache: Optional[Path] = None,
                       download: Optional[Callable[[str], bytes]] = None) -> tuple:
    """([documents], [notes]): the latest earnings release (exhibit 99.1 of the 8-K under item 2.02, the same rule
    the peers' KPI reading uses) and the investor presentation when one is filed (another exhibit 99 of that 8-K, or
    of an item 7.01 8-K filed with it). Earnings call transcripts are not filed with SEC."""
    cik, cache = int(cik), cache or CACHE
    results, deck = guidance_filings(fs)
    docs, notes = [], []
    if results is None:
        return docs, ["SEC lists no results 8-K (item 2.02) for the company, so no earnings release was pulled."]
    who = company.strip() or "Company"
    names = _exhibits_all(cik, results, cache, download)
    wanted = [(results, n, "earnings" if i == 0 else "presentation") for i, n in enumerate(names[:2])]
    if deck is not None:
        wanted += [(deck, n, "presentation") for n in _exhibits_all(cik, deck, cache, download)[:1]]
    for f, n, kind in wanted:
        label = "earnings release" if kind == "earnings" else "investor presentation"
        try:
            doc = _exhibit_doc(cik, f, n, kind, cache, download)
        except (SecError, D.DocumentError) as e:
            notes.append(f"The {label} filed {f.filed} could not be read ({e}).")
            continue
        doc.name = f"{who} {label} {f.filed} (SEC EDGAR)"
        doc.type_guessed = doc.date_guessed = False
        warn = D.picture_only(doc)
        if warn and len(doc.empty_pages) == doc.page_count:
            notes.append(f"The {label} filed {f.filed} is pictures only (slides saved as images): left out. Paste "
                         "its text instead if you need it.")
            continue
        docs.append(doc)
    return docs, notes


def _exhibits_all(cik: int, f: Filing, cache: Path, download) -> list:
    """Every exhibit 99.x web page of an 8-K, 99.1 (the release) first: from SEC's list of the filing, else by the
    files' names."""
    try:
        got = [(k, n) for k, n in _typed(cik, f, cache, download) if re.match(r"EX-99", k, re.I)]
        if got:
            return [n for k, n in sorted(got, key=lambda x: [int(d) for d in re.findall(r"\d+", x[0])])]
    except SecError:
        pass
    try:
        idx = json.loads(_get(INDEX.format(cik=f.cik or cik, acc=f.acc), cache / str(f.cik or cik) / f.acc / "index.json", None,
                              download))
    except (SecError, ValueError):
        return []
    names = [x.get("name", "") for x in (idx.get("directory", {}).get("item") or [])]
    return sorted((n for n in names if EXHIBIT.search(n) and n.lower().endswith((".htm", ".html"))),
                  key=_RELEASE_FIRST)
