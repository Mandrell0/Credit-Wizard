"""The company's own filings (10-Ks, 10-Qs and 8-Ks) straight from SEC EDGAR, so nobody has to download PDFs.

Free, no key. SEC asks every automated client to say who it is in a User-Agent header ("App name and an email") and
to stay under 10 requests a second; without the header it answers 403. The app's header is the Streamlit secret
SEC_USER_AGENT (Manage app, Settings, Secrets), never written in the code.

    set_agent(text)                         -> use this User-Agent for every SEC request the app makes
    filings(cik, forms, since)              -> [Filing]   newest first, older pages of the list read when needed
    core(filings)                           -> the filings a pitch needs: the latest 10-K, the one from two years
                                               earlier (together five years) and the latest 10-Q after it
    fetch_document(cik, filing, company)    -> documents.Document, read from the filing's HTML (8-Ks: with their
                                               press release exhibits)

Every page read is saved on disk: a filing never changes, so it is downloaded once.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import documents as D
from . import sec_facts

CACHE = Path(__file__).resolve().parent.parent / "data" / "sec_filings"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
OLDER = "https://data.sec.gov/submissions/{name}"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{name}"
INDEX = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/index.json"
FORMS = ("10-K", "10-K/A", "10-KT", "10-Q", "10-Q/A", "8-K", "8-K/A")
PAUSE = 0.12                       # seconds between requests: SEC's limit is 10 a second
EXHIBIT = re.compile(r"ex[-_]?99", re.I)          # an 8-K's press release or presentation (Exhibit 99.x)
MAX_EXHIBITS = 2
TYPES = {"10-K": "10k", "10-K/A": "10k", "10-KT": "10k", "10-Q": "10q", "10-Q/A": "10q", "8-K": "8k", "8-K/A": "8k"}

# What an 8-K's item numbers mean (SEC Form 8-K): the ones that matter for credit
ITEMS = {"1.01": "Material agreement", "1.02": "Agreement ended", "1.03": "Bankruptcy", "2.01": "Acquisition or sale",
         "2.02": "Results", "2.03": "New debt", "2.04": "Debt accelerated", "2.05": "Restructuring costs",
         "2.06": "Impairment", "3.01": "Listing notice", "3.02": "Share sale", "4.01": "Auditor change",
         "4.02": "Restatement", "5.02": "Officer change", "5.03": "Bylaws", "5.07": "Shareholder vote",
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
def set_agent(text: str) -> bool:
    """Use this User-Agent for every SEC request the app makes. True when it looks like what SEC asks for (a name
    and an email); otherwise the generic one stays."""
    text = " ".join(str(text or "").split())
    if not re.search(r"\S+@\S+\.\w+", text):
        return False
    sec_facts.AGENT["User-Agent"] = text
    for mod in ("market", "default_history"):
        try:
            m = __import__(f"{__package__}.{mod}", fromlist=["UA"])
            m.UA = text
        except Exception:                                  # noqa: BLE001  (a module that will not load is not ours)
            pass
    return True


def agent_is_set() -> bool:
    return "example.com" not in sec_facts.AGENT.get("User-Agent", "")


# ----------------------------------------------------------------------------------------------- fetching
def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={**sec_facts.AGENT, "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise SecError("SEC refused the request (403). It wants an app name and an email in the SEC_USER_AGENT "
                           "secret, and no more than 10 requests a second.") from e
        if e.code == 404:
            raise SecError(f"SEC has no such page ({url}).") from e
        raise SecError(f"SEC answered {e.code} for {url}.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SecError(f"Could not reach SEC ({getattr(e, 'reason', e)}).") from e
    time.sleep(PAUSE)
    return data


def _get(url: str, path: Path, max_age_days: Optional[float] = None,
         download: Optional[Callable[[str], bytes]] = None) -> bytes:
    """A page, saved on disk. Filings never change, so a saved one is used for good; the list of filings is read
    again once a day. A saved copy stands in when SEC cannot be reached."""
    if path.exists():
        fresh = max_age_days is None or (time.time() - path.stat().st_mtime) < max_age_days * 86400
        if fresh:
            return path.read_bytes()
    try:
        data = (download or _download)(url)
    except SecError:
        if path.exists():
            return path.read_bytes()
        raise
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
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


def filings(cik, forms: tuple = FORMS, since: Optional[str] = None, cache: Optional[Path] = None,
            download: Optional[Callable[[str], bytes]] = None) -> list:
    """The company's filings of these forms, newest first, filed on or after `since` (an ISO date). The newest
    thousand or so come in one list; older ones in further pages, read only when `since` reaches back to them."""
    cik, cache = int(cik), cache or CACHE
    raw = json.loads(_get(SUBMISSIONS.format(cik=cik), cache / str(cik) / "submissions.json", 1, download))
    found = _rows(raw.get("filings", {}).get("recent", {}))
    oldest = min((f.filed for f in found if f.filed), default="")
    for page in raw.get("filings", {}).get("files", []) or []:
        if since and oldest and since < oldest and page.get("filingTo", "") >= since:
            more = json.loads(_get(OLDER.format(name=page["name"]), cache / str(cik) / page["name"], None, download))
            found += _rows(more)
    keep = [f for f in found if f.form in forms and f.acc and f.primary and (not since or f.filed >= since)]
    return sorted(keep, key=lambda f: (f.filed, f.acc), reverse=True)


def years_back(years: int, today: Optional[dt.date] = None) -> str:
    t = today or dt.date.today()
    try:
        return t.replace(year=t.year - years).isoformat()
    except ValueError:                                   # 29 February
        return t.replace(year=t.year - years, day=28).isoformat()


def core(fs: list) -> list:
    """The filings a pitch needs, newest first: the latest 10-K, the 10-K for two fiscal years before it (the two
    give five years of numbers) and the latest 10-Q when it is newer than the 10-K."""
    tenks = [f for f in fs if f.form in ("10-K", "10-KT")]
    out = []
    if tenks:
        latest = tenks[0]
        out.append(latest)
        year = int((latest.period or latest.filed)[:4])
        older = [f for f in tenks[1:] if (f.period or f.filed)[:4] == str(year - 2)]
        out += older[:1]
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
        return f"{who} 10-K FY{(f.period or f.filed)[:4]} (SEC EDGAR)"
    if f.form.startswith("10-Q"):
        return f"{who} 10-Q {f.period or f.filed} (SEC EDGAR)"
    return f"{who} 8-K {f.filed} (SEC EDGAR)"


def _exhibits(cik: int, f: Filing, cache: Path, download) -> list:
    try:
        idx = json.loads(_get(INDEX.format(cik=cik, acc=f.acc), cache / str(cik) / f.acc / "index.json", None,
                              download))
    except (SecError, ValueError):
        return []
    names = [x.get("name", "") for x in (idx.get("directory", {}).get("item") or [])]
    return sorted(n for n in names if EXHIBIT.search(n) and n.lower().endswith((".htm", ".html")))[:MAX_EXHIBITS]


def fetch_document(cik, f: Filing, company: str = "", cache: Optional[Path] = None,
                   download: Optional[Callable[[str], bytes]] = None) -> D.Document:
    """The filing as a document the app can read and quote, its pages numbered as the filing prints them."""
    cik, cache = int(cik), cache or CACHE
    name = _name(company, f)
    kind = TYPES.get(f.form, "other")
    main = _get(ARCHIVE.format(cik=cik, acc=f.acc, name=f.primary), cache / str(cik) / f.acc / f.primary, None,
                download)
    doc = D.read_html(main, name, kind, f.period or f.filed)
    if kind == "8k":
        parts = [doc]
        for ex in _exhibits(cik, f, cache, download):
            try:
                data = _get(ARCHIVE.format(cik=cik, acc=f.acc, name=ex), cache / str(cik) / f.acc / ex, None, download)
                parts.append(D.read_html(data, name, kind, f.filed))
            except (SecError, D.DocumentError):
                continue
        if len(parts) > 1:
            doc = D.join(parts, name)
        doc.date = f.filed
    doc.type_guessed = doc.date_guessed = False
    return doc
