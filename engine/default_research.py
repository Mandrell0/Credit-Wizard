"""Why a company defaulted, researched when asked (Milestone 7, every industry).

For one default from defaults/bloomberg_dataset.csv this finds, on SEC EDGAR:
  - the bankruptcy or default announcement (the 8-K filed near the default date, and its press release), and
  - the last 10-K and 10-Q filed before the default (only the pages about liquidity, going concern, debt,
    covenants and what went wrong are kept: usually 10-30 pages),
and picks out, with no AI (free), the sentences where the company explains what went wrong. The main reason is chosen
from the list in default_history.REASONS by matching key words in those sentences; if no reason clearly stands
out it is left as "unclear" rather than guessed. Each sentence is copied word for word from its page, so every
reason comes with an exact quote and page number.

Only the result is kept (paragraph, reasons, quotes, page numbers and links) in defaults/default_research.json.
The filings themselves are held in memory while reading and never saved.
"""
from __future__ import annotations

import datetime as dt
import html
import os
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from .default_history import DATA, REASONS
from . import keys

SAVED = Path(os.environ.get("CREDIT_DEFAULT_RESEARCH", DATA / "default_research.json"))
OFFLINE = os.environ.get("CREDIT_OFFLINE_RESEARCH") == "1"      # tests: use saved results only
METHOD_VERSION = 5               # raise when the sentence-picking changes: older saved results are redone
MAX_CHARS = 110_000                  # about 28,000 tokens of filing text per default
PAGE_CHARS = 4_000                   # long unbroken stretches are cut into pages of about this size
KEYWORDS = {                         # words that mark the pages worth reading, with weights
    "going concern": 6, "substantial doubt": 6, "chapter 11": 5, "bankruptcy": 3, "restructuring support": 5,
    "forbearance": 5, "waiver": 3, "event of default": 4, "covenant": 2, "liquidity": 3, "capital resources": 3,
    "refinanc": 3, "maturit": 2, "default": 2, "decline": 1, "decreased": 1, "impairment": 2, "net loss": 2,
    "cash flow": 1, "leverage": 2, "interest expense": 1, "exchange offer": 4, "grace period": 4,
    "missed": 2, "did not make": 4, "elected not to make": 6, "competition": 1, "demand": 1, "commodity": 1,
}


class ResearchError(Exception):
    """Something needed for the research could not be found; the message says what, in plain English."""


class NetworkError(ResearchError):
    """SEC EDGAR could not be reached: worth trying again later, so nothing is saved."""


# ------------------------------------------------------------------ saved results

def key_of(d) -> str:
    return f"{d.extra.get('cik', '')}|{d.date}"


def load_saved(path: Path = SAVED) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(key: str, result: dict, path: Path = SAVED) -> None:
    data = load_saved(path)
    data[key] = result
    path.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")


# ------------------------------------------------------------------ finding the filings

def _get(url: str) -> bytes:
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=keys.agent(url))   # SEC: SEC_USER_AGENT
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            time.sleep(0.12)                 # SEC allows 10 requests a second
            return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise ResearchError("SEC has no such record for this company")
            last = e
            time.sleep(1.5 + 2 * attempt)
        except Exception as e:               # noqa: BLE001
            last = e
            time.sleep(1.5 + 2 * attempt)
    raise NetworkError(f"SEC EDGAR did not answer ({last}). Check the internet connection and try again.")


def _filings(cik: str) -> list:
    """Every filing of the company: [{form, date, acc, doc, items}], oldest pages included."""
    sub = json.loads(_get(f"https://data.sec.gov/submissions/CIK{cik.zfill(10)}.json"))
    blocks = [sub["filings"]["recent"]]
    for f in sub["filings"].get("files", []):
        blocks.append(json.loads(_get(f"https://data.sec.gov/submissions/{f['name']}")))
    out = []
    for b in blocks:
        for i in range(len(b["accessionNumber"])):
            out.append({"form": b["form"][i], "date": b["filingDate"][i], "acc": b["accessionNumber"][i],
                        "doc": b["primaryDocument"][i], "items": b.get("items", [""] * len(b["form"]))[i] or ""})
    return out


def _url(cik: str, acc: str, doc: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{doc}"


def to_pages(raw: str) -> list:
    """Filing HTML -> pages of plain text, split at the filing's own page breaks; long unbroken stretches are cut
    into pages of about PAGE_CHARS characters (at a line end)."""
    parts = re.split(r"(?i)<[^>]+page-break-(?:before|after)\s*:\s*always[^>]*>|<hr[^>]*>", raw)
    pages = []
    for p in parts:
        p = re.sub(r"(?is)<(script|style).*?</\1>", " ", p)
        p = re.sub(r"(?i)</t[dh]>", " | ", p)
        p = re.sub(r"(?i)<br\s*/?>|</(p|div|tr)>", "\n", p)
        p = html.unescape(re.sub(r"<[^>]+>", " ", p)).replace("�", "'")
        p = "\n".join(re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in p.splitlines())
        p = re.sub(r"([ \t]*\|[ \t]*)+", " | ", p)
        p = re.sub(r"\n{2,}", "\n", "\n".join(ln.strip(" |") for ln in p.splitlines())).strip()
        while len(p) > PAGE_CHARS * 1.5:
            cut = p.rfind("\n", 0, PAGE_CHARS)
            cut = cut if cut > PAGE_CHARS // 2 else PAGE_CHARS
            pages.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            pages.append(p)
    return pages


def _text(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    return text.replace("�", "'").replace("&#146;", "'")      # curly quotes the filing's encoding lost


def _score(page: str) -> int:
    low = page.lower()
    return sum(w * min(low.count(k), 4) for k, w in KEYWORDS.items())


def find_documents(d, fetch=_get) -> list:
    """[{name, what, url, pages: {page number: text}}] for one default: the announcement in full, and the
    best-scoring pages of the last 10-K and 10-Q before it. Raises ResearchError if nothing is found."""
    cik = d.extra.get("cik", "")
    if not cik:
        raise ResearchError("this company has no SEC record, so there are no filings to read")
    when = dt.date.fromisoformat(d.date)
    filings = _filings(cik)
    near = [f for f in filings if f["form"] in ("8-K", "8-K/A", "6-K")            # 6-K: foreign companies
            and -45 <= (dt.date.fromisoformat(f["date"]) - when).days <= 60]
    pick = (sorted([f for f in near if "1.03" in f["items"]], key=lambda f: f["date"])
            or sorted([f for f in near if "2.04" in f["items"] or "1.01" in f["items"]],
                      key=lambda f: abs((dt.date.fromisoformat(f["date"]) - when).days))
            or sorted(near, key=lambda f: abs((dt.date.fromisoformat(f["date"]) - when).days)))
    docs = []
    if pick:
        f = pick[0]
        pages = to_pages(_text(fetch(_url(cik, f["acc"], f["doc"]))))
        docs.append({"name": f"{f['form']} {f['date']}", "what": f"{f['form']} filed {f['date']}", "url": _url(cik, f["acc"], f["doc"]),
                     "pages": {i: p for i, p in enumerate(pages[:8], 1)}})
        # press releases: the exhibits of the 8-Ks filed within a few days (often a separate 8-K the same week)
        week = sorted((g for g in near if abs((dt.date.fromisoformat(g["date"]) -
                                               dt.date.fromisoformat(f["date"])).days) <= 7),
                      key=lambda g: (g["acc"] != f["acc"], g["date"]))[:4]
        releases = []
        for g in week:
            index = json.loads(fetch(_url(cik, g["acc"], "index.json")))
            for n in [i["name"] for i in index["directory"]["item"]
                      if re.search(r"(?i)ex[-_]?99", i["name"]) and i["name"].lower().endswith((".htm", ".html", ".txt"))][:2]:
                pages = to_pages(_text(fetch(_url(cik, g["acc"], n))))[:8]
                story = sum(max(_cue(s), 0) for p in pages for s in _sentences(p))
                releases.append((story, g, n, pages))
        for story, g, n, pages in sorted(releases, key=lambda r: -r[0])[:2]:
            if story > 0:
                docs.append({"name": f"{g['form']} {g['date']} press release" + (f" ({n})" if len(releases) > 1 else ""),
                             "what": f"press release filed with a {g['form']} on {g['date']}", "url": _url(cik, g["acc"], n),
                             "pages": {i: p for i, p in enumerate(pages, 1)}})
    for form, keep in (("10-Q", 8), ("10-K", 16)):      # the 10-Q is closer to the default: read it first
        forms = (form, "20-F") if form == "10-K" else (form,)                  # 20-F: foreign companies' 10-K
        before = [f for f in filings if f["form"] in forms and dt.date.fromisoformat(f["date"]) <= when
                  and (when - dt.date.fromisoformat(f["date"])).days <= 730]     # older reports describe another time
        if not before:
            continue
        f = max(before, key=lambda f: f["date"])
        pages = to_pages(_text(fetch(_url(cik, f["acc"], f["doc"]))))
        best = sorted(range(len(pages)), key=lambda i: -_score(pages[i]))[:keep]
        docs.append({"name": f"{f['form']} filed {f['date']}", "what": f"last {form} before the default",
                     "url": _url(cik, f["acc"], f["doc"]),
                     "pages": {i + 1: pages[i] for i in sorted(best) if _score(pages[i]) > 0}})
    docs = [x for x in docs if x["pages"]]
    if not docs:
        raise ResearchError("no 8-K, 10-K or 10-Q from around the default was found under this company's SEC "
                            "record (companies that moved or renamed sometimes file under a new one)")
    total = 0                                    # keep within the reading budget, announcement first
    for x in docs:
        for n in list(x["pages"]):
            total += len(x["pages"][n])
            if total > MAX_CHARS:
                del x["pages"][n]
    return docs


# ------------------------------------------------------------------ the fuller set of reported numbers

# Companies tag the same figure in different ways; each list is tried in order (the dataset only had the first few)
OPERATING = ["OperatingIncomeLoss"]
PRETAX = ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
          "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
          "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic"]
DA = ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet",
      "DepreciationAndAmortizationExcludingNuclearFuel", "UtilitiesOperatingExpenseDepreciationAndAmortization",
      "OtherDepreciationAndAmortization", "Depreciation",
      "DepreciationNonproduction"]
IMPAIR = ["AssetImpairmentCharges", "GoodwillImpairmentLoss", "ImpairmentOfLongLivedAssetsHeldForUse",
          "ImpairmentOfOilAndGasProperties", "GoodwillAndIntangibleAssetImpairment"]
INTEREST = ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestAndDebtExpense",
            "InterestExpenseNet", "InterestPaidNet", "InterestPaid"]
CAPEX = ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
         "PaymentsToAcquireOilAndGasPropertyAndEquipment", "PaymentsToAcquireOilAndGasProperty",
         "PaymentsToExploreAndDevelopOilAndGasProperties", "PaymentsForCapitalImprovements",
         "PaymentsToAcquireOtherPropertyPlantAndEquipment"]
DEBT_TOTAL = ["LongTermDebt", "DebtAndCapitalLeaseObligations", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
              "DebtInstrumentCarryingAmount", "DebtLongtermAndShorttermCombinedAmount"]
DEBT_SPLIT = [("LongTermDebtNoncurrent", ["LongTermDebtCurrent", "DebtCurrent"]),
              ("LongTermDebtAndCapitalLeaseObligations", ["LongTermDebtAndCapitalLeaseObligationsCurrent", "DebtCurrent"]),
              ("SeniorNotes", [])]
DEBT_PARTS = ["LongTermNotesPayable", "ConvertibleLongTermNotesPayable", "OtherLongTermDebtNoncurrent",
              "LongTermLineOfCredit", "SeniorLongTermNotes", "SecuredLongTermDebt", "UnsecuredLongTermDebt",
              "NotesPayableRelatedPartiesNoncurrent"]           # last resort: the long-term pieces added up,
DEBT_PARTS_NOW = ["DebtCurrent", "LongTermDebtCurrent", "NotesPayableCurrent", "ShortTermBorrowings"]  # + one current
WANTED = set(OPERATING + PRETAX + DA + IMPAIR + INTEREST + CAPEX + DEBT_TOTAL + DEBT_PARTS + DEBT_PARTS_NOW +
             [n for x, cur in DEBT_SPLIT for n in [x] + cur])


def company_figures(cik: str, fetch=_get) -> dict:
    """{fiscal-year end: {figure: value}} from every number the company reported to the SEC (its "company facts"):
    full-year figures from annual reports, and balance-sheet figures at each date."""
    facts = json.loads(fetch(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik.zfill(10)}.json"))
    out, filed = {}, {}
    for name, fact in facts.get("facts", {}).get("us-gaap", {}).items():
        if name not in WANTED:
            continue
        for v in fact.get("units", {}).get("USD", []):
            if v.get("form", "") not in ("10-K", "10-K/A", "20-F", "10-KT", "10-Q"):
                continue
            if "start" in v:                     # a flow over a period: keep full years only
                days = (dt.date.fromisoformat(v["end"]) - dt.date.fromisoformat(v["start"])).days
                if not 340 <= days <= 380:
                    continue
            k = (v["end"], name)
            if k not in filed or v.get("filed", "") < filed[k]:     # as first reported, before any restatement
                filed[k] = v.get("filed", "")
                out.setdefault(v["end"], {})[name] = v["val"]
    return out


def _first(src, names):
    return next((src[n] for n in names if n in src), None)


def _full_years(figs: dict) -> list:
    """Fiscal-year ends with enough figures to work out EBITDA."""
    return sorted(e for e, v in figs.items() if (_first(v, OPERATING) is not None or _first(v, PRETAX) is not None)
                  and _first(v, DA) is not None)


def ratios_from(figs: dict, default_date: str) -> dict:
    """Leverage, interest cover and FCCR for the last fiscal year that ended before the default (within 2 years),
    worked out the same way as the dataset: EBITDA = operating income + D&A + impairments."""
    when = dt.date.fromisoformat(default_date)
    years = [e for e in _full_years(figs) if 0 < (when - dt.date.fromisoformat(e)).days < 730]
    return ratios_for_year(figs, years[-1]) if years else {}


def ratios_by_year(figs: dict) -> dict:
    """{fiscal-year end: ratios} for every year the company reported enough figures."""
    return {e: ratios_for_year(figs, e) for e in _full_years(figs)}


def ratios_for_year(figs: dict, end: str) -> dict:
    """Leverage, interest cover and FCCR for one fiscal year."""
    first = _first
    f = figs[end]
    e_date = dt.date.fromisoformat(end)
    interest = first(f, INTEREST)
    op = first(f, OPERATING)
    how = "operating income"
    if op is None:                               # no operating line: profit before tax with interest added back
        op = first(f, PRETAX) + (interest or 0)
        how = "profit before tax + interest"
    ebitda = op + first(f, DA) + sum(f.get(n, 0) for n in IMPAIR[:3]) + \
        (f.get("ImpairmentOfOilAndGasProperties", 0) if not any(n in f for n in IMPAIR[:3]) else 0)
    debt = None                                  # balance sheet closest to the year end (within 100 days)
    for e, v in sorted(figs.items(), key=lambda kv: abs((dt.date.fromisoformat(kv[0]) - e_date).days)):
        if abs((dt.date.fromisoformat(e) - e_date).days) > 100:
            break
        total = first(v, DEBT_TOTAL)
        if total is not None:
            debt = total
            break
        for long, cur in DEBT_SPLIT:
            if long in v:
                debt = v[long] + (first(v, cur) or 0)
                break
        if debt is None and any(n in v for n in DEBT_PARTS):
            debt = sum(v.get(n, 0) for n in DEBT_PARTS) + (first(v, DEBT_PARTS_NOW) or 0)
        if debt is not None:
            break
    capex = first(f, CAPEX)
    out = {"fiscal_year": f"FY ending {end}", "ebitda_from": how}
    if debt is not None:
        out["leverage"] = "n.m." if ebitda <= 0 or debt / ebitda > 50 else round(debt / ebitda, 1)
    if interest and ebitda / interest <= 20:
        out["interest_coverage"] = round(ebitda / interest, 1)
        if capex is not None:
            out["fccr"] = round((ebitda - capex) / interest, 1)
    return out


# ------------------------------------------------------------------ picking out the reasons (no AI)

CUES = {                 # phrases that mark a sentence explaining what happened
    "as a result of": 3, "due to": 2, "because": 2, "driven by": 2, "primarily": 1, "attributable to": 2,
    "decline": 2, "decrease": 1, "lower": 1, "challeng": 2, "pressure": 2, "unable to": 3, "insufficient": 3,
    "substantial doubt": 4, "elected not to": 4, "did not make": 4, "grace period": 3, "forbearance": 3,
    "restructuring support agreement": 3, "chapter 11": 3, "deleverag": 3, "maturit": 2, "refinanc": 3,
    "liquidity": 2, "indebtedness": 2, "losses": 1, "headwind": 2, "difficult": 2,
}
NOISE = ("automatically stayed", "due and payable", "ordinary course", "confidential information", "not able to estimate",
         "first day", "voluntary petition", "large number of debtors", "trading in the company", "customary motions",
         "highly speculative", "there is no assurance", "summary of", "as follows", "basis point",
         "jointly administer", "joint administration", "motion", "delisting", "nasdaq", "new york stock exchange",
         "nyse", "petition date", "caption", "bankruptcy court", "bankruptcy code", "foreign currency",
         "severe weather", "fair value of", "principal place of business", "service address", "claims agent",
         "disagreement with the company", "resign", "board of directors", "appointed", "presentation", "non-disclosure", "cleansing", "disclaimer",
         "forward-looking", "www.", "http", "conference call", "this press release", "telephone", "website",
         "investor relations", "safe harbor", "incorporated by reference", "pursuant to section", "exhibit",
         "table of contents", "see note", "s/", "signature", "registrant", "kirkland", "counsel", "advisor")
HYPOTHETICAL = re.compile(r"\b(could|may|might|would)\b|\bif we\b", re.I)
REASON_WORDS = {
    "Too much debt / LBO": {"highly leveraged": 3, "substantial indebtedness": 3, "significant amount of indebtedness": 3,
                            "debt burden": 3, "deleverag": 2, "leveraged buyout": 4, "reduce our debt": 2,
                            "unsustainable": 2, "over-leveraged": 3, "debt load": 3},
    "Revenue collapse or industry decline": {"decline in revenue": 3, "revenue decreased": 3, "revenues decreased": 3,
                            "net sales decreased": 3, "lower demand": 3, "decreased demand": 3, "declining sales": 3,
                            "secular decline": 4, "industry downturn": 3, "loss of customers": 3, "competition": 1,
                            "decline in sales": 3, "traffic": 1, "same-store sales": 2, "volumes declined": 3,
                            "sales volume": 3, "lower sales": 3, "customer demand": 3, "pricing pressure": 2,
                            "price pressure": 2, "volume decline": 3, "comparable store sales": 3,
                            "comparable sales": 3, "subscriber": 2, "sales decline": 3},
    "Commodity price swing": {"oil price": 4, "price of oil": 4, "commodity price": 4, "natural gas price": 4,
                              "crude oil": 2, "coal price": 4, "metallurgical": 2, "pricing environment": 2},
    "Couldn't refinance (maturity wall)": {"unable to refinance": 4, "refinance": 2, "upcoming maturit": 3,
                                           "maturity of": 1, "matures": 1, "maturities": 2},
    "Ran out of cash": {"substantial doubt": 2, "going concern": 2, "insufficient liquidity": 3, "liquidity": 1,
                        "not have sufficient": 3, "cash position": 2, "running out": 3, "cash burn": 3},
    "Fraud or accounting": {"restatement": 4, "material weakness": 2, "accounting irregularit": 4, "fraud": 4,
                            "investigation": 2},
    "Litigation or regulation": {"litigation": 3, "lawsuit": 3, "judgment": 2, "regulatory": 2, "opioid": 4,
                                 "asbestos": 4, "talc": 4, "settlement": 1, "medicare": 1, "reimbursement": 2},
    "Outside shock (e.g. COVID)": {"covid": 4, "pandemic": 4, "hurricane": 3, "tariff": 3, "war in": 2},
    "Aggressive liability-management deal": {"exchange offer": 1, "uptier": 4, "drop-down": 4,
                                             "liability management": 4, "priming": 3},
    "Failed acquisition or expansion": {"integration of": 3, "acquisition of": 1, "expansion into": 2,
                                        "expansion strategy": 3, "store expansion": 3},
    "High costs vs. competitors (labor, pensions)": {"labor cost": 3, "pension": 3, "union": 2, "wage": 2,
                                                     "cost structure": 3, "costs increased": 2, "higher costs": 2},
}
MIN_REASON_SCORE = 20               # below this, the main reason is "unclear"


def _sentences(page: str) -> list:
    prose = " ".join(ln for ln in page.splitlines() if " | " not in ln and len(ln) > 3)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\u201c\"(])", prose)]


def _cue(s: str) -> int:
    low = s.lower()
    if s.startswith("(") or not s.rstrip().endswith((".", "!", "?", '"', "”")):
        return 0                    # fragments cut at a page or a bracket
    if not 70 <= len(s) <= 450 or any(n in low for n in NOISE) or not re.search(r"[a-z]", s)             or sum(ch.isdigit() for ch in s) > 0.08 * len(s):            # tables and lists of figures
        return 0
    score = sum(w for k, w in CUES.items() if k in low)
    if HYPOTHETICAL.search(s):
        score -= 3                  # risk-factor style "could", "may": what might happen, not what did
    if s.startswith(("If ", "In the event")):
        score -= 3                  # "if we are unable to...": a risk, not what happened
    if s.count("$") >= 3 or "(ii)" in s or "will depend on" in low or low.startswith(("risks related", "delays in")):
        score -= 3                  # line-by-line accounting changes and generic risk wording tell no story
    return score


def _default_type(text: str) -> str:
    low = text.lower()
    if "chapter 7" in low:
        return "Chapter 7 (liquidation)"
    if "chapter 11" in low:
        pre = any(k in low for k in ("prepackaged", "pre-packaged", "pre-arranged", "prearranged",
                                     "restructuring support agreement"))
        return "Chapter 11 (pre-arranged)" if pre else "Chapter 11"
    if "exchange offer" in low:
        return "Distressed exchange"
    if "grace period" in low or "did not make" in low or "elected not to make" in low:
        return "Missed interest payment"
    if "accelerat" in low:
        return "Debt accelerated"
    return ""


def find_reasons(docs: list, n_quotes: int = 4) -> dict:
    """The result for one default: main and other reasons, how it defaulted, and the company's own key sentences
    (exact quotes, with document, page and link), from the documents find_documents returned."""
    scored = []
    for order, x in enumerate(docs):
        for page, text in x["pages"].items():
            for s in _sentences(text):
                c = _cue(s) + (2 if x["name"].startswith(("8-K", "6-K")) else 0)    # the company's own announcement first
                if c >= 3:
                    scored.append((c, order, page, s, x))
    scored.sort(key=lambda t: -t[0])
    picked, seen = [], set()
    for c, order, page, s, x in scored:
        key = re.sub(r"[^a-z]", "", s.lower())[:80]
        if key in seen:
            continue
        seen.add(key)
        picked.append((c, order, page, s, x))
        if len(picked) >= n_quotes:
            break
    totals = {}
    for c, order, page, s, x in scored[:40]:
        low = s.lower()
        for reason, words in REASON_WORDS.items():
            totals[reason] = totals.get(reason, 0) + min(c, 6) * sum(w for k, w in words.items() if k in low)
    ranked = sorted(((v, r) for r, v in totals.items() if v > 0), reverse=True)
    main = ranked[0][1] if ranked and ranked[0][0] >= MIN_REASON_SCORE and \
        (len(ranked) == 1 or ranked[0][0] > ranked[1][0]) else ""
    others = [r for v, r in ranked[1:3] if r != main and v >= MIN_REASON_SCORE]
    # oldest document first (the 10-K / 10-Q tell the background), the announcement last (how it defaulted)
    story = sorted(picked, key=lambda t: (-t[1], t[2]))
    quotes = []
    for c, order, page, s, x in story:
        best = max(REASON_WORDS, key=lambda r: sum(w for k, w in REASON_WORDS[r].items() if k in s.lower()))
        backs = best if any(k in s.lower() for k in REASON_WORDS[best]) else ""
        quotes.append({"quote": s, "document": x["name"], "page": page, "url": x["url"], "supports": backs})
    if not main:                     # no clear reason: keep only sentences that point at one, never filler
        quotes = [q for q in quotes if q["supports"]]
    announcement = " ".join(" ".join(x["pages"].values()) for x in docs if x["name"].startswith(("8-K", "6-K")))
    return {
        "default_type": _default_type(announcement or " ".join(q["quote"] for q in quotes)),
        "main_reason": main, "secondary_reasons": others,
        "paragraph": " ".join(q["quote"] for q in quotes), "quotes": quotes,
        "checked": bool(main), "method": "key sentences from the filings (no AI)",
        "documents": [{"name": x["name"], "what": x["what"], "url": x["url"]} for x in docs],
        "researched_on": dt.date.today().isoformat(), "method_version": METHOD_VERSION,
    }


def is_current(result: dict | None) -> bool:
    return bool(result) and result.get("method_version") == METHOD_VERSION


def research(d, fetch=_get) -> dict:
    """Finds, reads and saves one default's reasons and its fuller reported numbers. Saved results are returned
    without going online. If the filings cannot be found the numbers are still saved, and the error is raised."""
    saved = load_saved()
    k = key_of(d)
    if is_current(saved.get(k)):
        return saved[k]
    written = (saved.get(k) or {}).get("summary")        # a checked claude.ai summary survives a re-read
    if OFFLINE:
        raise ResearchError("looking things up online is switched off")
    try:
        facts = company_figures(d.extra.get("cik", ""), fetch)
        figures, by_year = ratios_from(facts, d.date), ratios_by_year(facts)
    except NetworkError:
        raise
    except Exception:                    # noqa: BLE001  (no numbers reported: the reasons still count)
        figures, by_year = {}, {}
    try:
        result = find_reasons(find_documents(d, fetch))
    except NetworkError:
        raise
    except ResearchError as e:
        save(k, {"main_reason": "", "secondary_reasons": [], "paragraph": "", "quotes": [], "default_type": "",
                 "checked": False, "documents": [], "error": str(e), "figures": figures, "by_year": by_year,
                 "researched_on": dt.date.today().isoformat(), "method_version": METHOD_VERSION,
                 **({"summary": written} if written else {})})
        raise
    result["figures"] = figures
    result["by_year"] = by_year
    if written:
        result["summary"] = written
    save(k, result)
    return result


def apply_saved(defaults: list, saved: dict | None = None) -> list:
    """Fills each default's reason fields from the saved research (hand-researched defaults are left alone)."""
    saved = load_saved() if saved is None else saved
    for d in defaults:
        r = saved.get(key_of(d))
        if not r:
            continue
        fig = r.get("figures") or {}             # fill only the ratios the dataset could not work out
        filled = [x for x in ("leverage", "fccr") if not getattr(d, x) and fig.get(x) not in (None, "")]
        for x in filled:
            setattr(d, x, str(fig[x]))
        if filled:
            d.extra["ratios_fiscal_year"] = fig.get("fiscal_year", "")
            d.extra["ratios_source"] = ("the company's full set of numbers reported to the SEC (EBITDA from "
                                        f"{fig.get('ebitda_from', 'operating income')})")
        s = r.get("summary")                     # a written summary pasted back from claude.ai, quotes checked
        if s:
            d.main_reason = s["main_reason"]
            d.secondary_reasons = "; ".join(s.get("secondary_reasons", []))
            d.paragraph = s["summary"]
            q = (s.get("quotes") or [{}])[0]
            d.reason_quote = q.get("quote", "")
            d.reason_source = f"{q['document']}, page {q['page']}" if q else ""
            d.reason_url = q.get("url", "")
            d.extra["research"] = r
            continue
        if d.paragraph or r.get("error"):
            if r.get("error") and not d.paragraph:
                d.extra["research"] = r
            continue
        q = next((q for q in r["quotes"] if q["supports"] == r["main_reason"]), r["quotes"][0] if r["quotes"] else {})
        d.main_reason = r["main_reason"]
        d.secondary_reasons = "; ".join(r["secondary_reasons"])
        d.paragraph = r["paragraph"]
        d.default_type = d.default_type or r["default_type"]
        d.reason_quote = q.get("quote", "")
        d.reason_source = f"{q['document']}, page {q['page']}" if q else ""
        d.reason_url = q.get("url", "")
        d.extra["research"] = r
    return defaults


# ------------------------------------------------------------------ a written summary from claude.ai (free)

SUMMARY_MESSAGE = (
    "The attached file has pages from SEC filings of one company that defaulted on its bonds: its default "
    "announcement and the last annual and quarterly reports before it. Using only these pages, explain why the "
    "company defaulted. Reply with only a JSON object, no other text, in this form:\n"
    '{"summary": "one paragraph of 4-6 plain-English sentences for a student credit analyst: what the business '
    'was, what went wrong and why, and how the default happened", '
    '"main_reason": "exactly one of the reasons listed in the file", '
    '"secondary_reasons": ["up to two others from the same list"], '
    '"quotes": [{"quote": "a sentence copied word for word from the file", "document": "the document name as '
    'written in the file", "page": 3}]}\n'
    "Give 2 to 4 quotes that back the summary. Copy each quote exactly, with no ellipses or changes. If the pages "
    'do not say why, set main_reason to "unclear".')


def summary_file(d, docs: list) -> str:
    """The text file to attach in claude.ai: the company, the reasons to choose from, and the filing pages."""
    out = [f"COMPANY: {d.company}", f"DEFAULT DATE: {d.date}", "",
           "REASONS TO CHOOSE FROM (use the exact wording):"] + [f"- {r}" for r in REASONS] + [""]
    for x in docs:
        for n, text in x["pages"].items():
            out += [f"===== DOCUMENT: {x['name']} | PAGE {n} =====", text, ""]
    return "\n".join(out)


def _plain(s: str) -> str:
    s = s.lower().translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"',
                                           "–": "-", "—": "-", "\xa0": " "}))
    return re.sub(r"\s+", " ", s).strip()


def check_summary(reply: str, docs: list, reader: str = "Claude") -> tuple:
    """(result, problems): reads Claude's reply and checks it. Every quote must be found, word for word, on the
    page it names, and the reasons must come from the list. result is None while there are problems."""
    text = reply.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None, ["The reply has no { ... } in it. Copy the AI's whole reply, starting with {."]
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        return None, [f"The reply is not complete JSON ({e.msg} near character {e.pos}). Copy all of it."]
    problems = []
    summary = str(data.get("summary", "")).strip()
    if len(summary) < 80:
        problems.append("The summary paragraph is missing or too short.")
    main = str(data.get("main_reason", "")).strip()
    if main.lower() == "unclear":
        main = ""
    elif main not in REASONS:
        problems.append(f"Main reason “{main}” is not one of the reasons in the list.")
    others = [str(r).strip() for r in data.get("secondary_reasons") or []]
    for r in others:
        if r not in REASONS:
            problems.append(f"Other reason “{r}” is not one of the reasons in the list.")
    by_name = {x["name"]: x for x in docs}
    quotes = []
    for i, q in enumerate(data.get("quotes") or [], 1):
        name, quote = str(q.get("document", "")).strip(), str(q.get("quote", "")).strip().strip('"“”')
        try:
            page = int(q.get("page"))
        except (TypeError, ValueError):
            page = None
        x = by_name.get(name)
        if x is None:
            problems.append(f"Quote {i}: there is no document called “{name}” in the file.")
            continue
        parts = [p for p in re.split(r"\.\.\.|…", _plain(quote)) if p.strip()]
        found = [n for n, t in x["pages"].items() if parts and all(p.strip() in _plain(t) for p in parts)]
        if not found:
            problems.append(f"Quote {i} was not found word for word in {name}: “{quote[:90]}...”")
            continue
        page = page if page in found else found[0]          # a wrong page number is corrected, not refused
        quotes.append({"quote": quote, "document": name, "page": page, "url": x["url"]})
    if not quotes and not problems:
        problems.append("The reply has no quotes; ask the AI for 2 to 4 sentences copied from the file.")
    if problems:
        return None, problems
    return {"summary": summary, "main_reason": main, "secondary_reasons": [r for r in others if r != main][:2],
            "quotes": quotes, "method": f"written by {reader} from the filing pages; every quote checked "
            "word for word by the app", "written_by": reader, "written_on": dt.date.today().isoformat()}, []


def fix_message(problems: list) -> str:
    """What to send Claude, in the same conversation, when its reply could not be used."""
    return ("Your reply could not be used yet: " + " ".join(problems) +
            " Please send the corrected JSON only. Quotes must be copied exactly from the file, with the document "
            "name and page written as in the ===== lines, and the reasons must use the exact wording of the list.")


def save_summary(d, summary: dict) -> None:
    """Keeps the checked summary with the default's saved research (the filings themselves are not kept)."""
    saved = load_saved()
    k = key_of(d)
    r = saved.get(k) or {"main_reason": "", "secondary_reasons": [], "paragraph": "", "quotes": [],
                         "default_type": "", "checked": False, "documents": [], "method_version": METHOD_VERSION,
                         "researched_on": dt.date.today().isoformat()}
    r["summary"] = summary
    save(k, r)


# ------------------------------------------------------------------ ratios at the same stage as our bond

_SEC_FIGURES = None


def _dataset_figures() -> dict:
    """The yearly SEC figures saved when the dataset was built (sec_figures.json), read once."""
    global _SEC_FIGURES
    if _SEC_FIGURES is None:
        path = DATA / "sec_figures.json"
        _SEC_FIGURES = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return _SEC_FIGURES


def stage_ratios(d, years: float, saved: dict | None = None) -> dict:
    """The company's ratios `years` before its default: from the fiscal year ending closest to that date (within
    9 months). Uses the fuller numbers if the default was looked up, else the dataset's SEC figures. {} if none."""
    target = dt.date.fromisoformat(d.date) - dt.timedelta(days=round(years * 365.25))
    r = (saved if saved is not None else load_saved()).get(key_of(d)) or {}
    table = dict(r.get("by_year") or {})
    if not table:
        figs = _dataset_figures().get(d.extra.get("cik", ""), {})
        table = ratios_by_year(figs) if figs else {}
    near = [(abs((dt.date.fromisoformat(e) - target).days), e) for e in table
            if dt.date.fromisoformat(e) < dt.date.fromisoformat(d.date)]
    near = [x for x in near if x[0] <= 270]
    if not near:
        return {}
    end = min(near)[1]
    return {**table[end], "fiscal_year": f"FY ending {end}",
            "years_before": round((dt.date.fromisoformat(d.date) - dt.date.fromisoformat(end)).days / 365.25, 1)}
