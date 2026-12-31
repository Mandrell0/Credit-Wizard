"""The income statement and balance sheet exactly as the company's 10-Ks show them, from SEC EDGAR's own rendering of
each filing's XBRL (the "R" pages behind the Financial Report viewer): every line's label, its tag and its numbers.
Free, every US-listed company, nothing read by AI.

    filings(cik)                      -> [Filing]          the company's 10-Ks and 10-Qs, newest first
    annual(cik, years)                -> Statements        the lines of the last 10-Ks (statements.Statements, $000s)
                                                           with each line's sign and tag, plus the last twelve months

The lines then go through the same keep-separate-or-combine rules as the Model Check tab (engine/statements.py).
"""
from __future__ import annotations

import datetime as dt
import html as _html
import itertools
import json
import re
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import cache_files
from . import predecessor
from . import statements as T
from .sec_facts import agent

CACHE = Path(__file__).resolve().parent.parent / "data" / "sec_statements"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{name}"
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}


@dataclass
class Filing:
    form: str
    acc: str                     # accession number without dashes
    period: str                  # the report date (fiscal year or quarter end)
    filed: str
    cik: int = 0                 # the older registration it was filed under (engine/predecessor.py); 0: the company's own


@dataclass
class Row:
    label: str
    tag: str
    values: list                 # one per column, None where blank
    total: bool = False          # SEC marks totals in bold-ish classes; also "Total ..." labels


@dataclass
class Page:
    title: str
    scale: float                 # multiply to get dollars
    heads: list                  # [(months or None, "YYYY-MM-DD")]
    rows: list


# ----------------------------------------------------------------------------------------------------- fetching
def _get(url: str, path: Path, fetch: bool, max_age_days: Optional[int] = None) -> Optional[str]:
    """A page, saved on disk: filings never change, so a saved copy is used for good (the list of filings is
    refreshed daily)."""
    if path.exists():
        fresh = max_age_days is None or (time.time() - path.stat().st_mtime) < max_age_days * 86400
        if fresh or not fetch:
            return path.read_text(encoding="utf-8")
    if not fetch:
        return None
    try:
        req = urllib.request.Request(url, headers=agent())
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode("utf-8", "ignore")
        time.sleep(0.15)                                   # SEC asks for no more than 10 requests a second
    except Exception:                                      # noqa: BLE001
        return path.read_text(encoding="utf-8") if path.exists() else None
    try:
        cache_files.write(path, text)
    except OSError:
        pass
    return text


def filings(cik, fetch: bool = True, cache: Path = CACHE, own: bool = False) -> list:
    cik = int(cik)
    text = _get(SUBMISSIONS.format(cik=cik), cache / str(cik) / "submissions.json", fetch, max_age_days=1)
    if not text:
        return []
    r = json.loads(text).get("filings", {}).get("recent", {})
    out = []
    for i, form in enumerate(r.get("form", [])):
        if form in ("10-K", "10-Q", "10-KT"):
            out.append(Filing(form, r["accessionNumber"][i].replace("-", ""), r["reportDate"][i],
                              r["filingDate"][i]))
    if own:
        return out
    get = lambda url, path, days: (t := _get(url, cache / path, fetch, days)) and t.encode("utf-8")       # noqa: E731
    for b in predecessor.before(cik, get):                                     # the same company under its older number
        have = {f.acc for f in out}
        out += [Filing(f.form, f.acc, f.period, f.filed, b.cik) for f in filings(b.cik, fetch, cache, own=True) if f.acc not in have]
    return sorted(out, key=lambda f: (f.filed, f.acc), reverse=True) if any(f.cik for f in out) else out


def _page_names(cik: int, f: Filing, fetch: bool, cache: Path) -> dict:
    """{"IS": file, "BS": file, "CF": file} from the filing's FilingSummary.xml."""
    text = _get(ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name="FilingSummary.xml"),
                cache / str(f.cik or cik) / f.acc / "FilingSummary.xml", fetch)
    if not text:
        return {}
    reports, others = [], []
    for m in re.finditer(r"<Report instance.*?</Report>", text, re.S):
        get = (lambda k, b=m.group(): (re.search(rf"<{k}>(.*?)</{k}>", b, re.S) or [None, ""])[1])
        if get("MenuCategory") == "Statements" and get("HtmlFileName"):
            reports.append((_html.unescape(get("ShortName")), get("HtmlFileName")))
        elif get("HtmlFileName"):
            others.append((_html.unescape(get("ShortName")), get("HtmlFileName")))
    out = {}
    for name, file in reports:
        n = name.lower()
        if "parenthetical" in n:
            continue
        if "BS" not in out and re.search(r"balance sheet|financial position|financial condition", n):
            out["BS"] = file
        elif "CF" not in out and "cash flow" in n:
            out["CF"] = file
        elif "IS" not in out and re.search(r"(income|operations|earnings|loss)\b", n) and \
                not re.search(r"comprehensive (income|loss|operations|earnings)(?! and)|stockholders|shareholders|equity|cash flow", n.replace(
                    "operations and comprehensive", "operations")):
            out["IS"] = file
    if "IS" not in out:                                   # filed under another heading (Alaska's older 10-Ks)
        out.update({"IS": file for name, file in reversed(others[:8]) if re.match(
            r"(consolidated )?statements? of (consolidated )?(operations|income|earnings)( \(loss\))?\s*$", name.strip(), re.I)})
    if "IS" not in out:                                   # a single statement of operations and comprehensive income
        for name, file in reports:
            n = name.lower()
            if "parenthetical" not in n and re.search(r"operations|income|earnings", n) and "equity" not in n \
                    and "cash" not in n:
                out["IS"] = file
                break
    return out


def _date(text: str) -> Optional[str]:
    m = re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),\s+(\d{4})", text)
    if not m or m.group(1).lower() not in MONTHS:
        return None
    return dt.date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2))).isoformat()


def _number(cell: str) -> Optional[float]:
    t = _html.unescape(re.sub(r"<sup.*?</sup>|<.*?>", "", cell, flags=re.S)).replace("$", "").replace(",", "").strip()
    if not t:
        return None
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").strip()
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def parse(text: str) -> Optional[Page]:
    i = text.find("<table")
    if i < 0:
        return None
    body = text[i:]
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S)
    if not trs:
        return None
    title_cell = re.search(r"<th class=\"tl\"[^>]*>(.*?)</th>", trs[0], re.S)
    title = _html.unescape(re.sub(r"<br\s*/?>", " | ", title_cell.group(1)) if title_cell else "")
    title = re.sub(r"<.*?>", "", title)
    low = title.lower()
    sc = re.search(r"\$\s*in\s+(thousands|millions|billions)", low)      # "shares in Millions" is not the $ scale
    scale = {"thousands": 1e3, "millions": 1e6, "billions": 1e9}[sc.group(1)] if sc else 1.0
    heads_rows = [tr for tr in trs if "<th" in tr]
    first = [((re.search(r"colspan=\"(\d+)\"", a) or [None, None])[1], txt) for a, txt in
             re.findall(r"<th class=\"th\"([^>]*)>(.*?)</th>", heads_rows[0], re.S)]
    heads = []
    if len(heads_rows) >= 2 and not any(_date(x[1]) for x in first):
        periods = []
        for span, txt in first:
            m = re.search(r"(\d+)\s+Months", txt)
            periods += [int(m.group(1)) if m else None] * int(span or 1)
        dates = [_date(x) for x in re.findall(r"<th class=\"th\"[^>]*>(.*?)</th>", heads_rows[1], re.S)]
        heads = list(zip(periods + [None] * (len(dates) - len(periods)), dates))
        heads = _same_span(heads)
    else:
        heads = [(None, _date(x[1])) for x in first]
    rows = []
    for tr in trs[len(heads_rows):]:
        lab = re.search(r"<td class=\"pl[^\"]*\"[^>]*>(.*?)</td>", tr, re.S)
        if not lab:
            continue
        tag = re.search(r"defref_([\w\-]+)", lab.group(1))
        label = _html.unescape(re.sub(r"<.*?>", "", lab.group(1))).strip()
        label = re.sub(r"\s+", " ", label)
        blank = SEC_TOTAL.match(label)                   # the 10-K leaves the label blank: SEC shows its own name
        if blank:
            label = "Total " + ("current " if blank.group(2) else "") + blank.group(1).lower()
        cells = re.findall(r"<td class=\"(?:nump|num|text|numn)[^\"]*\"[^>]*>(.*?)</td>", tr, re.S)
        vals = [_number(c) for c in cells][:len(heads)]
        vals += [None] * (len(heads) - len(vals))
        rows.append(Row(label, tag.group(1) if tag else "", vals,
                        bool(re.match(r"total\b", label, re.I))))
    return Page(title, scale, heads, _members(rows))


def _close_to(a: float, b: float) -> bool:
    return abs(a - b) <= max(2.0, 0.003 * abs(b))


def _whole_statement(rows: list, cut: int) -> Optional[list]:
    """A 10-K for two companies at once (Cinemark Holdings and Cinemark USA) shows each one's statement as a member's: the one with
    the net income of the page itself is the statement."""
    face, blocks, at = rows[:cut], [], None
    for r in rows[cut:]:
        if r.tag.endswith("Axis"):
            at = [] if "LegalEntityAxis" in r.tag and "|" not in r.label else None
            if at is not None:
                blocks.append((clean_member(r.label), at))
        elif at is not None:
            at.append(r)
    cash = [b for _, b in blocks if any(r.tag.endswith("_NetCashProvidedByUsedInOperatingActivities") for r in b)]
    if len(cash) > 1 and not any(r.tag.endswith("_NetCashProvidedByUsedInOperatingActivities") for r in face):
        return next((b for b in reversed(cash) if not any(re.search(r"ToParent$", r.tag) for r in b)), None)
    key = "Assets" if any(r.tag.split("_")[-1] in ("Assets", "LiabilitiesAndStockholdersEquity") for r in rows) else "NetIncomeLoss"
    own = next((r.values for r in face if r.tag.split("_")[-1] == key), None)
    if own is None and key == "Assets" and len(blocks) > 1 and all(any(r.tag.endswith("_Assets") for r in b) for _, b in blocks):
        own = next(r.values for r in blocks[-1][1] if r.tag.endswith("_Assets"))      # (Cinemark USA, then Cinemark Holdings)
        parent = next((b for _, b in blocks if any(re.search(r"_(CommonStockValue|TreasuryStock\w*Value)$", r.tag) for r in b)), None)
        own = next(r.values for r in parent if r.tag.endswith("_Assets")) if parent else own
    lines = sum(any(v is not None for v in r.values) for r in face)
    for name, b in blocks:
        ni = next((r.values for r in b if r.tag.split("_")[-1] == key), None)
        if own and ni == own and sum(any(v is not None for v in r.values) for r in b) > lines + 4:
            rest, keep = [], False
            for r in rows[cut:]:                              # its revenue by kind ("Admissions | CNK") goes with it
                if r.tag.endswith("Axis"):
                    parts = [clean_member(x.strip()) for x in r.label.split("|")]
                    keep = len(parts) == 2 and name in parts
                    if keep:
                        r = Row(next(x for x in parts if x != name), "srt_ProductOrServiceAxis", r.values, False)
                if keep:
                    rest.append(r)
            return b + rest
    return None


_BEFORE_TAX = "IncomeLossFromContinuingOperationsBeforeIncomeTaxes"


def _by_part(face: list, extra: list) -> Optional[list]:
    """A homebuilder's statement: one short statement for its homebuilding and one for its financial services, and only what they
    share on the page itself (KB Home, Meritage). Their lines, put together, when they add up to the income before taxes."""
    end = next((k for k, r in enumerate(face) if r.tag.split("_")[-1].startswith(_BEFORE_TAX)), None)
    if end is None or not any("Revenue" in r.tag for _, _, r in extra) or not any(re.search(r"_Cost", r.tag) for _, _, r in extra) \
            or any(re.search(r"_Cost", r.tag) for r in face):
        return None

    def total(r):
        name = r.tag.split("_")[-1]
        return name in RESULT_TAGS or name.startswith(_BEFORE_TAX)
    parts = [(m, r) for m, _, r in extra if not total(r)]
    n = len(face[end].values)
    val = lambda r: [v or 0.0 for v in r.values]                                      # noqa: E731
    adds = lambda rows: [sum(val(r)[k] for r in rows) for k in range(n)]              # noqa: E731
    near = lambda a, b: all(abs(x - y) <= max(2.0, 0.0005 * abs(y)) for x, y in zip(a, b))    # noqa: E731
    rev = [(m, r) for m, r in parts if "Revenue" in r.tag]
    for m, r in rev:                                          # "Homebuilding" is its home closings and its land sales
        some = next((c for k in range(2, len(rev)) for c in itertools.combinations([x for x in rev if x[0] != m], k)
                     if near(adds([x for _, x in c]), val(r))), None)
        if some:
            parts = [(m2, r2) for m2, r2 in parts if m2 != m]
            break
    tags = {r.tag for _, r in parts}
    own = [r for r in face[:end] if any(v is not None for v in r.values) and not total(r) and not r.total and r.tag not in tags]
    if not near([a + b for a, b in zip(adds([r for _, r in parts]), adds(own))], val(face[end])):
        return None
    out, count = [], {}
    for kind in ("rev", "cost", "other"):
        for m, r in parts:
            is_rev, is_cost = "Revenue" in r.tag, bool(re.search(r"_Cost|_Selling|_General|Expense", r.tag))
            if (kind == "rev") != is_rev or (kind == "cost") != (is_cost and not is_rev):
                continue
            k = count[r.tag] = count.get(r.tag, -1) + 1
            same = re.sub(r"^total\s+", "", r.label, flags=re.I)
            out.append(Row(f"{m}: {same[0].lower() + same[1:]}", f"{r.tag}#{k}", r.values, False))
        if kind == "rev":
            out.append(Row("Total revenues", "us-gaap_Revenues", adds(out), True))
    return out + own + face[end:]


def _that_add_up(items: list, total: list) -> list:
    """The members that make up the line's total, when a page breaks it down twice (Alaska: passenger revenue, and loyalty revenue of
    which some is passenger revenue): the only group of them that adds up, without repeats. All of them when they already do."""
    val = lambda r: [v or 0.0 for v in r.values]                                      # noqa: E731
    fits = lambda some: all(_close_to(sum(val(r)[k] for _, r in some), t or 0.0) for k, t in enumerate(total))    # noqa: E731
    if fits(items):
        return items
    once = []
    for m, r in items:
        if not any(val(r) == val(x) for _, x in once):
            once.append((m.split(" | ")[0] if any(val(r) == val(x) for q, x in items if q != m) else m, r))
    if len(once) > 14:
        return items
    for k in range(2, len(once) + 1):
        hits = [c for c in itertools.combinations(once, k) if fits(c)]
        if hits:
            return list(hits[0]) if len(hits) == 1 else items
    return [] if any(total) and not any(_close_to(sum(val(r)[k] for _, r in items), t) for k, t in enumerate(total) if t) else items


def _members(rows: list) -> list:
    """Some 10-Ks show lines only as 'members' below the table (the R page repeats parts of the table for each
    member of an axis: URI's revenue by type, its rental equipment and other PP&E). Those member lines go back into
    the table, before the total they add up to, with the member's name ('Equipment rentals'; a cost under a revenue
    member: 'Cost of sales of rental equipment'). Rows: the main table, then for each member an '...Axis' row (its
    name) and the member's rows."""
    cut = next((k for k, r in enumerate(rows) if r.tag.endswith("Axis")), None)
    if cut is None:
        return rows
    whole = _whole_statement(rows, cut)
    if whole:
        return _members(whole)
    face, extra = rows[:cut], []
    member, abstract = None, None
    for r in rows[cut:]:
        if r.tag.endswith("Axis"):
            member, abstract = clean_member(r.label), None
            if re.search(r"LegalEntity|ConsolidatedEntities|ConsolidationItems|StatementScenario|Restatement|"
                         r"CumulativeEffect|ScenarioPreviouslyReported|Adjustment", r.tag):
                member = None                                # the whole statement again for a subsidiary or a
            continue                                         # restatement: not lines of their own
        if r.tag.endswith("Abstract"):
            abstract = r.tag
            continue
        if member is None or not any(v is not None for v in r.values) or _per_share(r.label):
            continue
        extra.append((member, abstract, r))
    if not extra:
        return face
    for m, ab, t in list(extra):                             # PTC: "Total software revenue" beside its two kinds
        if (t.total or re.match(r"total\b", t.label, re.I)) and t.tag not in {r.tag for r in face}:
            rest = [r for _, a2, r in extra if r is not t and a2 == ab and not r.total and r.tag not in {x.tag for x in face}]
            if any(all(_close_to(sum(r.values[k] or 0.0 for r in c), v or 0.0) for k, v in enumerate(t.values))
                   for n in (2, 3, 4) for c in itertools.combinations(rest[:12], n)):
                extra.remove((m, ab, t))
    built = _by_part(face, extra)
    if built:
        return built
    face_tags = {r.tag for r in face}
    out = list(face)
    shared = {}                                              # a member name used under several lines ("Vehicle")
    for member, _, r in extra:
        if r.tag in face_tags:
            shared.setdefault(member, set()).add(r.tag)
    many = {}
    for member, _, r in extra:
        many.setdefault(member, set()).add(r.tag)
    groups, loose = {}, {}
    for member, abstract, r in extra:
        groups.setdefault((r.tag, abstract), []).append((member, r))
    for (tag, abstract), items in groups.items():
        if len(items) < 2 and tag in face_tags:
            continue                                        # one member: it is the face line itself
        if tag in face_tags and sum(r.tag == tag for r in face) == 1:
            items = _that_add_up(items, next(r.values for r in face if r.tag == tag))
            if not items:                                    # Matador: two of the three kinds of property. The line itself is right
                continue
        elif "Revenue" in tag:                               # Alaska's older 10-Ks: the total has another tag
            tot = next((r.values for r in face if r.tag.endswith("_Revenues") and any(r.values)), None)
            items = tot and _that_add_up(items, tot) or items
        k_ = {}
        named = []
        for member, r in items:
            n = k_.get(tag, 0)
            k_[tag] = n + 1
            if tag in face_tags and len(shared.get(member, ())) > 1:
                base = next(x.label for x in face if x.tag == tag)
                base = re.sub(r"^total\s+", "", base, flags=re.I)
                label = f"{base[0].upper() + base[1:]}: {member[0].lower() + member[1:]}"
            elif tag in face_tags or ("Revenue" in tag or "Sales" in tag) and not re.search(r"_Cost", tag):
                label = member
            elif re.match(r"(property|plant|equipment|rental equipment|land|building)", member, re.I) or \
                    not re.search(r"cost|expense", r.label, re.I):
                label = member
                if len(many[member]) > 1 and len(r.label) < 60:      # KB Home: its cash, receivables and more, each of them
                    base = re.sub(r"^total\s+", "", r.label, flags=re.I)                                # "Homebuilding"
                    if base.lower().rstrip("s") != member.lower().rstrip("s"):
                        label = f"{base[0].upper() + base[1:]}: {member[0].lower() + member[1:]}"
            else:
                label = "Cost of " + member[0].lower() + member[1:]
            named.append(Row(label, f"{tag}#{n}", r.values, False))
        if tag in face_tags:                                 # the face line is their total
            at = next(k for k, r in enumerate(out) if r.tag == tag)
            tot = out[at]
            if not re.match(r"total\b", tot.label, re.I):
                out[at] = Row("Total " + tot.label[0].lower() + tot.label[1:], tot.tag, tot.values, True)
            out[at:at] = named
            continue
        loose.setdefault(abstract, []).append(named)
    for abstract, some in loose.items():
        every = [r for named in some for r in named]         # Gray: its segments' costs and the corporate costs, one total
        done = _insert(out, every, abstract, only_if_fits=True) if len(some) > 1 else None
        for named in some if done is None else []:
            out = _insert(out, named, abstract)
        out = done or out
    return out


SEC_TOTAL = re.compile(r"^(Assets|Liabilities|Liabilities and equity)(, Current)?, Total$", re.I)


def clean_member(label: str) -> str:
    return re.sub(r"\s*\[member\]$", "", label.strip(), flags=re.I)


def _is_total(r: Row) -> bool:
    return r.total or bool(SUBTOTAL_LABEL.match(r.label)) or r.tag.split("_")[-1] in ("CostsAndExpenses", "OperatingExpenses")


def _insert(out: list, named: list, abstract: Optional[str], only_if_fits: bool = False) -> Optional[list]:
    """Puts lines that are only members before the first total they complete (the lines since the last total, plus
    these, add up to it; or the last total plus those lines plus these)."""
    first = next((k for k, v in enumerate(named[0].values) if v is not None), None)
    add = sum((r.values[first] or 0.0) for r in named) if first is not None else 0.0
    start = 0
    if abstract:
        start = next((k for k, r in enumerate(out) if r.tag == abstract), 0)
    prev_total, since, after = None, 0.0, start
    if first is not None:                                    # the total just above the heading these lines sit under
        prev_total = next((r.values[first] for r in reversed(out[:start]) if first < len(r.values) and
                           r.values[first] is not None and _is_total(r)), None)
        if start and out[start].tag == abstract:
            after = start + 1
    for k in range(start, len(out)):
        r = out[k]
        v = r.values[first] if first is not None and first < len(r.values) else None
        if _is_total(r) and v is not None:
            if _close_to(since + add, v) or (prev_total is not None and _close_to(prev_total + since + add, v)):
                return out[:k] + named + out[k:]
            if prev_total is not None and abs(add) > 2 and _close_to(prev_total - since - add, v):
                return out[:after] + named + out[after:]     # costs taken off revenue (Charles River): first in the block
            prev_total, since, after = v, 0.0, k + 1
            continue
        if v is not None and not r.tag.endswith("Abstract"):
            since += v
    if only_if_fits:
        return None
    tot = next((k for k in range(start, len(out)) if out[k].total), len(out))
    return out[:tot] + named + out[tot:]


def _page(cik: int, f: Filing, kind: str, fetch: bool, cache: Path) -> Optional[Page]:
    names = _page_names(cik, f, fetch, cache)
    if kind not in names:
        return None
    text = _get(ARCHIVE.format(cik=f.cik or cik, acc=f.acc, name=names[kind]), cache / str(f.cik or cik) / f.acc / names[kind], fetch)
    return parse(text) if text else None


# ----------------------------------------------------------------------------------------------- the statements
SUBTOTAL_TAGS = {
    "GrossProfit", "OperatingIncomeLoss", "CostsAndExpenses", "OperatingExpenses", "NetIncomeLoss", "ProfitLoss",
    "IncomeLossFromContinuingOperations", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItems"
    "NoncontrollingInterest", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLoss"
    "FromEquityMethodInvestments", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic",
    "NetIncomeLossAvailableToCommonStockholdersBasic", "Assets", "AssetsCurrent", "AssetsNoncurrent", "Liabilities",
    "LiabilitiesCurrent", "LiabilitiesNoncurrent", "LiabilitiesAndStockholdersEquity", "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "Revenues"}
RESULT_TAGS = {"GrossProfit", "OperatingIncomeLoss", "NetIncomeLoss", "ProfitLoss", "IncomeLossFromContinuingOperations",
               "IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest"}
PER_UNIT_TAG = re.compile(r"Per(Outstanding|Share|Unit|Basic|Diluted)|WeightedAverage(Number|Limited)")
SUBTOTAL_LABEL = re.compile(r"^(total\b|gross (profit|margin)|operating (income|loss|profit)|operating \((income|loss)\) "
                            r"(income|loss|profit)|(income|earnings|profit)( \(loss\))? before interest( expense)?"
                            r"(,| and) (income )?tax(es)?$|income \(loss\) from "
                            r"operations|(loss|income|earnings) (\(loss\) )?from operations|(net )?(income|earnings|"
                            r"loss)( \(loss\))? (from continuing operations )?before (the )?(provision for |benefit "
                            r"from )?(income )?tax|net (income|"
                            r"earnings|loss)\b(?! (on|from (the )?(sale|disposal)))|(income|earnings|loss)( \(loss\))? from "
                            r"continuing operations$|\(loss\) (income|earnings) (before|from (continuing )?operations)|"
                            r"operating profit|consolidated net (income|loss|earnings))", re.I)
PER_SHARE = re.compile(r"^(?!.*par value).*per share|\(in shares\)|\(in dollars per share\)|weighted|shares outstanding|"
                       r"earnings per|EPS", re.I)


def _per_share(label: str) -> bool:
    """A figure per share or a count of shares, not dollars. "Common shares - par value $0.125 per share" is dollars
    (Cleveland-Cliffs: leaving it out put its balance sheet $76mm out)."""
    if re.search(r"\b(par|stated) value\b", label or "", re.I) and \
            not re.search(r"\(in (dollars|usd|\$)[^)]*per share\)|\(in shares\)|\(shares\)|per share\)$", label, re.I):
        return False
    if re.search(r"\bincluding (additional )?paid[- ]in capital\b", label or "", re.I):
        return False                                 # Avantor: "Common stock including paid-in capital, 609.7 shares outstanding"
    return bool(PER_SHARE.search(label or ""))
TAG_ROLE = [  # (pattern on the tag, role)
    (r"^(Revenues|RevenueFromContract|SalesRevenue|Revenue\b|OperatingLeasesIncomeStatementLeaseRevenue|"
     r"OilAndGasRevenue|RegulatedAndUnregulatedOperatingRevenue|HealthCareOrganizationRevenue)", "revenue"),
    (r"^(DepreciationDepletionAndAmortization|DepreciationAndAmortization|Depreciation\b|DepreciationAmortization|"
     r"AmortizationOfIntangibleAssets|CostOfGoodsAndServicesSoldDepreciationAndAmortization|Depletion)", "d_and_a"),
    (r"^(RestructuringCharges|GoodwillImpairmentLoss|AssetImpairmentCharges|ImpairmentOf|BusinessCombinationAcquisition"
     r"RelatedCosts|GainLossOnExtinguishmentOfDebt|LitigationSettlement|RestructuringSettlementAndImpairment"
     r"Provisions|GoodwillAndIntangibleAssetImpairment|GainLossOnSaleOfBusiness|GainLossOnDispositionOfAssets|"
     r"GainLossOnSaleOfPropertyPlantEquipment|PaymentsForLegalSettlements|ReorganizationItems|"
     r"FairValueAdjustmentOfWarrants|EstimatedLitigationLiability|LossContingency)", "one_off"),
    (r"^(InterestExpense|InterestIncomeExpenseNonoperatingNet|InterestIncomeExpenseNet|InterestExpenseNonoperating|"
     r"InterestExpenseDebt|InterestAndDebtExpense)", "interest"),
    (r"^(IncomeTaxExpenseBenefit|IncomeTaxesPaid)", "tax"),
    (r"^(InvestmentIncomeInterest|InterestAndOtherIncome|InterestIncomeOther|InterestIncomeOperating|"
     r"InvestmentIncomeInterestAndDividend)", "other_income"),
    (r"^(IncomeLossFromDiscontinuedOperations|DisposalGroup|AssetsOfDisposalGroup|LiabilitiesOfDisposalGroup)",
     "discontinued"),
    (r"^(CashAndCashEquivalents|Cash\b|CashCashEquivalentsRestrictedCash|CashAndDueFromBanks)", "cash"),
    (r"^(AccountsReceivable|ReceivablesNetCurrent|AccountsNotesAndLoansReceivable)", "receivables"),
    (r"^(InventoryNet|InventoryFinishedGoods|RetailRelatedInventory|Inventor)", "inventory"),
    (r"^(PropertyPlantAndEquipment|OilAndGasProperty|PublicUtilitiesPropertyPlantAndEquipment|PropertySubjectTo"
     r"OrAvailableForOperatingLease|RealEstateInvestmentProperty|ProvedOilAndGas|UnprovedOilAndGas|"
     r"CapitalizedCostsOilAndGas|WellsInProgress|AccumulatedDepreciation)", "ppe"),
    (r"^OperatingLeaseRightOfUseAsset", "lease_asset"),
    (r"^(OperatingLeaseLiability|FinanceLeaseLiability)", "lease_liability"),
    (r"^Goodwill$", "goodwill"),
    (r"^(IntangibleAssets|FiniteLivedIntangibleAssets|IndefiniteLivedIntangibleAssets|IndefiniteLived|FiniteLived)",
     "intangibles"),
    (r"^(AccountsPayable|AccountsPayableCurrent|AccountsPayableTrade)", "payables"),
    (r"^(AccruedLiabilities|EmployeeRelatedLiabilities|AccountsPayableAndAccruedLiabilities)", "accrued"),
    (r"^(LongTermDebt|DebtCurrent|ShortTermBorrowings|LineOfCredit|CommercialPaper|SeniorNotes|LongTermNotes|"
     r"SecuredDebt|UnsecuredDebt|ConvertibleNotes|NotesPayable|DebtInstrument|OtherLongTermDebt|SeniorLongTermNotes|"
     r"ConvertibleDebt|LongTermDebtNoncurrent|LongTermLoansPayable|LoansPayable|"
     r"LongTermLineOfCredit|FinanceLeaseLiabilityAndLongTermDebt)", "debt"),
    (r"^(DeferredIncomeTax|DeferredTax)", "deferred_tax"),
    (r"^(DefinedBenefitPension|PensionAndOtherPostretirement|LiabilityForFuturePolicy)", "pension"),
    (r"^(RetainedEarnings|AccumulatedDistributionsInExcessOfNetIncome)", "retained_earnings"),
    (r"^(CommonStock|AdditionalPaidInCapital|TreasuryStock|AccumulatedOtherComprehensive|PreferredStock|"
     r"MinorityInterest|StockholdersEquityOther)", "equity"),
    (r"^(ContractWithCustomerLiability|DeferredRevenue)", "other_liability"),
]


@dataclass
class Fetched:
    """What annual() returns besides the statements."""
    statements: T.Statements
    signs: dict = field(default_factory=dict)        # {(statement, item): +1 or -1}: how the line adds into the total
    tags: dict = field(default_factory=dict)         # {(statement, item): tag}
    ltm: dict = field(default_factory=dict)          # {(statement, item): value} the last twelve months / latest BS
    ltm_end: str = ""
    ltm_why: str = ""                                # why the LTM was not built ("" = it was)
    ltm_added: dict = field(default_factory=dict)    # {item: [(name, amount)]}: lines only the 10-Q has, put there
    ltm_plan: object = None                          # the LtmPlan used
    cf: dict = field(default_factory=dict)           # {key: {year: value}} from the cash flow statement, $000s,
    #                                                  as reported (cash out negative): see CF_ROWS
    cf_ltm: dict = field(default_factory=dict)       # {key: value} the same for the last twelve months
    ago: dict = field(default_factory=dict)          # {(statement, item): value} the balance sheet a year before the LTM's
    ago_end: str = ""
    for_sale: dict = field(default_factory=dict)     # {(statement, item): value}: businesses for sale that are inside an
    #                                                  "other" line of ltm; ago is already without its own
    cf_ytd: dict = field(default_factory=dict)       # {key: value} this fiscal year so far, from the newest 10-Q
    sources: list = field(default_factory=list)      # the filings used
    problems: list = field(default_factory=list)


def _role(tag: str, label: str, statement: str) -> str:
    name = tag.split("_", 1)[-1].split("#")[0]
    if statement == T.IS and name == "IncomeTaxExpenseBenefit":
        return "tax"                                # United's "Total income tax expense" is the tax, not a total of other lines
    if statement == T.IS and name in ("OtherNonrecurringGain", "OtherNonrecurringExpense", "OtherNonrecurringIncomeExpense",
                                      "BusinessCombinationBargainPurchaseGainRecognizedAmount"):
        return "one_off"                            # Uniti's $1.7bn when it merged with Windstream
    if statement == T.IS and "#" not in tag and name in RESULT_TAGS:
        return "subtotal"                           # "Net (loss) income", "Gross income"
    if statement == T.BS and name in ("AssetsCurrent", "LiabilitiesCurrent", "StockholdersEquityBeforeTreasuryStock"):
        return "subtotal"
    if statement == T.IS and name.startswith(("DiscontinuedOperation", "IncomeLossFromDiscontinuedOperations")):
        return "discontinued"
    if name.startswith(("IncomeLossFromContinuingOperationsBefore", "NetIncomeLossAvailableToCommonStockholders")):
        return "subtotal"
    if statement == T.IS and re.match(r"((net )?(\(?(income|loss|earnings|gain)\)?[ ,]*)+ (from|on) )?(the )?"
                                      r"(disposal of )?discontinued operations", label, re.I):
        return "discontinued"
    if statement == T.IS and T.NOT_DA.search(label):
        return "operating_cost"                     # "Cost of equipment rentals, excluding depreciation"
    if "#" in tag and statement == T.IS and (re.match(r"(Revenue|SalesRevenue)", name) or re.match(r"(?!Cost|Other|Deferred|Percent).*Revenues?$", name)):
        return "revenue"
    if "#" in tag and statement == T.IS and re.match(r"Cost", name):
        return "operating_cost"
    if name in SUBTOTAL_TAGS and (SUBTOTAL_LABEL.match(label) or name in ("Assets", "Liabilities",
                                                                         "LiabilitiesAndStockholdersEquity")):
        return "subtotal"
    if SUBTOTAL_LABEL.match(label):
        return "subtotal"
    for pat, role in TAG_ROLE:
        if re.match(pat, name):
            if role == "revenue" and statement == T.BS:
                break
            if statement == T.IS and role in T.BS_ROLES | {"cash", "debt", "deferred_tax"}:
                break
            if statement == T.BS and role in ("revenue", "d_and_a", "interest", "tax", "one_off"):
                break
            return role
    return T.role_of(label, "", statement)


def clean(label: str) -> str:
    """The line's name without the amounts some 10-Ks put in it ("net of $40 and $50 allowances", "$0.001 par
    value; 300 shares authorized; ...")."""
    x = re.sub(r"\s*\((net of|less)[^)]*\)", "", label, flags=re.I)
    x = re.sub(r",?\s*(net of|less)\b[^,;]*\$[\d,.]+.*$", "", x, flags=re.I)
    x = re.sub(r",?\s*\$?[\d.]+ par value.*$", "", x, flags=re.I)
    x = re.sub(r";.*$", "", x)
    x = re.sub(r"\s*[—–]\s*([\$\d].*)?$", "", x)          # "Treasury stock at cost—52,258,620 shares at ..."
    x = re.sub(r"\s*\(note \d+\)", "", x, flags=re.I)
    x = re.sub(r",?\s*(\d[\d,]{4,}|none)\b.*$", "", x, flags=re.I)        # share counts: "..., 174,812,044 and ..."
    return T._name(x.strip(" ,"))


_PLAIN = {"revenue", "revenues", "cost", "costs", "other", "total", "member", "sales", "expenses", "current", "asset", "liability", "long", "term"}


def _alike(a: str, b: str) -> bool:
    """Two breakdown lines ("...#0") have a word in common, or no word to go by. Their numbers are only their places on the page, which
    move from filing to filing (Alaska's first was passenger revenue, before that its mileage plan)."""
    x, y = ({w.rstrip("s") for w in re.findall(r"[a-z]{4,}", s.lower()) if w not in _PLAIN} for s in (a, b))
    return not x or not y or bool(x & y)


def _merge(found: list, statement: str) -> list:
    """found: [(filing, page)], newest first. -> [Line] in the newest filing's order, with each line's tag."""
    lines, by_tag, by_label = [], {}, {}
    done = set()                                             # years a newer 10-K already gave: each year comes
    for f, page, years in found:                             # from the newest 10-K that shows it
        all_years = list(years)
        years = [None if y in done else y for y in years]
        prev = 0.0
        rows = _face(page.rows, statement)
        tags_here = [r.tag for r in rows]
        labels_here = [T.S._key(clean(r.label)) for r in rows if any(v is not None for v in r.values)]
        filled = set()                                       # lines this filing has already given numbers to
        side = "asset"
        for r in rows:
            if not any(v is not None for v in r.values) or _per_share(clean(r.label)) or \
                    r.label.endswith("]"):
                continue
            label = clean(r.label)
            lk = T.S._key(label)
            if labels_here.count(lk) > 1:                    # two lines of one name (current and long-term
                label = label + _which(r.tag, label)         # "Senior Notes, net"): tell them apart
                lk = T.S._key(label)
            dup = tags_here.count(r.tag) > 1
            ln = by_tag.get(r.tag) if r.tag and not dup else None
            if ln is not None and "#" in r.tag and not _alike(ln.item, label):
                ln = None
            ln = ln or by_label.get(lk)
            if ln is not None and id(ln) in filled:
                ln = None
            if statement == T.BS and ln is not None and getattr(ln, "side", side) != side:    # Delta: deferred taxes, an asset
                ln = None                                    # one year, owed the next
                label = f"{label} ({side})"
                lk = T.S._key(label)
                ln = by_label.get(lk) if id(by_label.get(lk)) not in filled else None
            if ln is None and not any(v is not None and y is not None for v, y in zip(r.values, years)):
                continue                                     # a line only in years a newer 10-K covers
            if ln is None and "#" in r.tag:                  # a member line renamed since ("Vehicle Related
                n_ = r.tag.split("#")[1]                     # Service", later "Vehicle"): same place, same number,
                kind = _role(r.tag, label, statement)        # same kind of line, a word in common
                ln = next((x for x in lines if getattr(x, "tag", "").endswith("#" + n_) and id(x) not in filled and
                           x.role == kind and _alike(x.item, label) and getattr(x, "side", side) == side), None)
            n_ = 2
            while ln is None and any(T.S._key(x.item) == lk for x in lines):      # two lines of one name: keep them apart
                label = re.sub(r" \(\d\)$", "", label) + f" ({n_})"
                lk, n_ = T.S._key(label), n_ + 1
            if ln is None:
                after = [x.order for x in lines if x.order > prev]
                ln = T.Line(statement, label, _role(r.tag, label, statement),
                            order=(prev + (min(after) if after else prev + 2)) / 2)
                ln.tag, ln.side = r.tag, side
                lines.append(ln)
                if r.tag and not dup:
                    by_tag[r.tag] = ln
                by_label[lk] = ln
            prev = ln.order
            if statement == T.BS and (r.tag.endswith("_Assets") or re.match(r"total assets$", label, re.I)):
                side = "liability"
            filled.add(id(ln))
            flip = 1                                         # an older 10-K that shows costs the other way round
            pairs = [(v * page.scale / 1000.0, ln.values[y]) for v, y in zip(r.values, all_years)
                     if v and y in ln.values and ln.values[y]]
            if pairs and all(_close_to(a, -b) and abs(b) > 0.5 for a, b in pairs):
                flip = -1
            for (months, day), v, y in zip(page.heads, r.values, years):
                if v is None or y is None or y in ln.values:
                    continue
                ln.values[y] = flip * v * page.scale / 1000.0          # $000s, the template's units
                ln.sources[y] = (f"{f.form} for {f.period}", None, f"{r.label} (SEC XBRL tag {r.tag})")
        done |= {y for y in years if y is not None}
    return lines


def _which(tag: str, label: str) -> str:
    t = tag.split("_", 1)[-1]
    if re.search(r"Noncurrent|LongTerm|NonCurrent", t):
        return " (long-term)"
    if re.search(r"Current|ShortTerm", t):
        return " (current)"
    if re.search(r"Asset", t):
        return " (asset)"
    if re.search(r"Liabilit", t):
        return " (liability)"
    return " (2)"


NET_INCOME = re.compile(r"^(consolidated )?net (\((income|loss|earnings)\) )?(income|earnings|loss)\b(?! on\b)(?!.*(attributable to non|noncontrolling|per share|"
                        r"(continuing|discontinued) operations|before))", re.I)


NOT_DOLLARS = re.compile(r"Shares(Authorized|Issued|Outstanding)?$|SharesOutstanding|Units(Outstanding|Issued|Authorized)$|ParOrStatedValue|PerShare|PerUnit")


def _named_totals(rows: list) -> list:
    """A balance sheet that prints the total beside the heading (Gray: "Current assets: 656", its lines under it): the total goes after
    its lines, under its own name, so it is not one more asset."""
    out = [r for r in rows if not NOT_DOLLARS.search(r.tag.split("_")[-1])]
    end = next((k for k, r in enumerate(out) if r.tag.endswith("_LiabilitiesAndStockholdersEquity") and
                any(v is not None for v in r.values)), None)
    if end is not None:                                      # (then the page's notes: shares authorized, allowances)
        out = out[:end + 1]
    for end, name in (("AssetsCurrent", "Total current assets"), ("LiabilitiesCurrent", "Total current liabilities")):
        k = next((i for i, r in enumerate(out) if r.tag.split("_")[-1] == end and not re.match(r"total\b", r.label, re.I)), None)
        col = next((c for c, v in enumerate(out[k].values) if v), None) if k is not None else None
        if col is None:
            continue
        left = out[k].values[col]
        for j in range(k + 1, len(out)):
            left -= out[j].values[col] or 0.0
            if abs(left) <= max(0.001 * abs(out[k].values[col]), 1.0):
                r = out.pop(k)
                out.insert(j, Row(name, r.tag, r.values, True))
                break
    return out


def _face(rows: list, statement: str) -> list:
    """The statement's own lines: on the income statement, down to net income (the per-share lines and the split
    between owners that some 10-Ks add after it are left out)."""
    if statement != T.IS:
        return _named_totals(rows)
    out = []
    for r in rows:
        if _per_share(r.label) and not any(v is not None for v in r.values):
            break                                            # the "Earnings per share" heading
        if PER_UNIT_TAG.search(r.tag.split("_")[-1]):
            continue
        if re.match(r"(Other)?ComprehensiveIncome", r.tag.split("_")[-1]) and any(NET_INCOME.match(x.label) or x.tag.split("_")[-1] in RESULT_TAGS for x in out):
            break
        if re.search(r"preferred (stock )?dividends?|series [a-z] preferred|attributable to non", r.label, re.I):
            continue                                         # after net income: owners' shares, not the business
        out.append(r)
        if NET_INCOME.match(r.label) and any(v is not None for v in r.values):
            break
    if any(r.tag.endswith("_IncomeTaxExpenseBenefit") and any(r.values) for r in out):     # Matador: current, deferred and their total
        out = [r for r in out if r.tag.split("_")[-1] not in ("CurrentIncomeTaxExpenseBenefit", "DeferredIncomeTaxExpenseBenefit",
                                                              "DeferredIncomeTaxesAndTaxCredits")]
    return out


PPE_TOTAL = re.compile(r"^(total )?(net )?property(, plant)?(,)? and equipment(,)? net$|^total (net )?property|^property[a-z, ]*(at cost|gross)$|"
                       r"^(total )?(net )?(oil and gas )?properties(, net)?$|^net property|"
                       r"^total (revenue earning |rental )?(vehicles|equipment|fleet)(, net)?$", re.I)


def _revenue_block(lines: list) -> None:
    """Lines above the 10-K's revenue total ('Total operating revenues and other income') are revenue."""
    lines = sorted(lines, key=lambda x: x.order)
    tot = next((x for x in lines if x.role == "subtotal" and (getattr(x, "tag", "").split("_", 1)[-1] == "Revenues" or
                re.match(r"^total [a-z ,]*(revenues?|sales)\b", x.item, re.I))), None)
    if tot is None or not any((x.role == "revenue" or re.search(r"\b(revenues?|sales)$", x.item, re.I)) and x.order < tot.order for x in lines):
        return
    for x in lines:
        if x.order < tot.order and x.role in ("operating_cost", "other_income") and not re.match(r"cost\b", x.item, re.I):
            x.role = "revenue"


def _revenue_parts(lines: list) -> None:
    """A revenue line that is the total of the other ones shown beside it (Hilton: "Total revenues excluding
    reimbursable revenues", tagged as one of them) is taken out: it would count them twice."""
    rev = sorted((x for x in lines if x.role == "revenue"), key=lambda x: x.order)
    for t in [x for x in rev if re.match(r"total\b", x.item, re.I)]:
        others = [x for x in rev if x is not t]
        ys = [y for y, v in t.values.items() if v]
        for i in range(len(others)):
            for j in range(i + 2, len(others) + 1):
                if ys and all(_close_to(sum(x.values.get(y, 0.0) for x in others[i:j]), t.values[y]) for y in ys):
                    lines.remove(t)
                    break
            else:
                continue
            break


def _bare_revenue(lines: list) -> list:
    """A year whose 10-K shows only total revenue, before the company split it into lines (Sunoco's 2021): the total
    goes on the largest line, so the year still adds up, and the model says so."""
    rev = [x for x in lines if x.role == "revenue"]
    tot = next((x for x in sorted(lines, key=lambda x: x.order) if x.role == "subtotal" and
                re.match(r"^total [a-z ,]*(revenues?|sales)\b", x.item, re.I)), None)
    if tot is None or not rev:
        return []
    out = []
    for y, v in sorted(tot.values.items()):
        if v and not any(x.values.get(y) for x in rev):
            big = max(rev, key=lambda x: abs(x.values.get(max(x.values), 0.0)) if x.values else 0.0)
            big.values[y] = v
            out.append(f"{y}: the 10-K shows only total revenue for this year, so all of it is on the line "
                       f"\"{big.item}\"")
    return out


def _depreciation_taken_off(lines: list) -> None:
    """"Less accumulated depreciation" shown as a positive number (O-I Glass) is taken off: the line after it is the
    one before it less this one."""
    for a, d, n in zip(lines, lines[1:], lines[2:]):
        ys = [y for y, v in n.values.items() if v]
        if re.search(r"accumulated (depreciation|depletion|amortization)", d.item, re.I) and len(ys) >= 2 and \
                all(d.values.get(y, 0.0) > 0 and _close_to(a.values.get(y, 0.0) - d.values[y], n.values[y])
                    for y in ys):
            d.values = {y: -v for y, v in d.values.items()}
            if a.role == "subtotal":
                a.of_lines = 1                           # its lines are part of the next total too


def _ppe_block(lines: list) -> None:
    """The lines a 10-K adds up into its 'Total property and equipment, net' (SM Energy: proved and unproved oil and
    gas properties, wells in progress, less accumulated depletion) are all PP&E."""
    lines = sorted(lines, key=lambda x: x.order)
    for k, ln in enumerate(lines):
        if ln.role != "subtotal" or not PPE_TOTAL.match(ln.item):
            continue
        j = k - 1
        while j >= 0 and lines[j].role != "subtotal":
            if lines[j].role in ("other_asset", "other_current_asset", "ppe") and re.search(
                    r"vehicle|equipment|propert|accumulated|wells|land|building|construction|fleet|plant|aircraft|"
                    r"vessel|rig|tower|network", lines[j].item, re.I):
                lines[j].role = "ppe"
            j -= 1


# Avis: "Total assets exclusive of assets under vehicle programs" comes before the real total
PART_TOTAL = re.compile(r"\b(exclusive of|excluding|before|under|of) .*(program|vehicle|securiti|fund|entit|operation|segment)", re.I)
TOTAL_ASSETS = re.compile(r"total assets(?!.*\b(exclusive of|excluding|under|before|of)\b)", re.I)


def _programs(lines: list) -> None:
    """Avis keeps its fleet and the debt that pays for it in blocks of their own ("assets under vehicle programs"),
    where the lines are called just "Debt" and "Other". Name them for what they are, so the fleet is read as PP&E and
    its debt as debt."""
    lines = sorted(lines, key=lambda x: x.order)
    ends = [k for k, x in enumerate(lines) if x.role == "subtotal" and
            re.match(r"total (assets|liabilities) under vehicle programs?", x.item, re.I)]
    for k in ends:
        debt_side = "liabilities" in lines[k].item.lower()
        j = k - 1
        while j >= 0 and lines[j].role != "subtotal":
            x = lines[j]
            if debt_side:
                if re.match(r"debt\b", x.item, re.I):
                    x.role, x.item = "debt", "Vehicle " + x.item[0].lower() + x.item[1:]
                elif re.match(r"deferred (income )?tax", x.item, re.I):
                    x.role, x.item = "deferred_tax", "Vehicle deferred income taxes"
                else:
                    x.role, x.item = "other_liability", "Vehicle programs: " + x.item[0].lower() + x.item[1:]
            elif re.match(r"vehicles\b", x.item, re.I):
                x.role = "ppe"
            elif x.role != "receivables":
                x.role = "other_asset"
            j -= 1


def sections(lines: list) -> dict:
    """{item: "ca" | "nca" | "cl" | "ncl" | "eq"} for the balance sheet lines, from where they sit between the
    10-K's subtotals. A balance sheet without current subtotals has its lines as non-current ("nca", "ncl")."""
    lines = sorted(lines, key=lambda x: x.order)
    names = [x.item.lower() for x in lines if x.role == "subtotal"]
    ca = any(n.startswith("total current assets") for n in names)
    cl = any(n.startswith("total current liabilities") for n in names)
    stage, out = ("ca" if ca else "nca"), {}
    for ln in lines:
        n = ln.item.lower()
        if ln.role == "subtotal":
            if n.startswith("total current assets"):
                stage = "nca"
            elif TOTAL_ASSETS.match(n):
                stage = "cl" if cl else "ncl"
            elif n.startswith("total current liabilities"):
                stage = "ncl"
            elif re.match(r"total liabilities\b(?! and)", n) and not PART_TOTAL.search(n):
                stage = "eq"
            continue
        if stage in ("cl", "ncl") and (ln.role in ("equity", "retained_earnings") or
                                       re.search(r"stockholders|shareholders|noncontrolling|paid-in|common stock",
                                                 n)):
            stage = "eq"
        owed = stage == "eq" and re.search(r"Liabilit|Payable|Debt(?!Securities)", getattr(ln, "tag", "").split("_")[-1])
        out[ln.item] = "ncl" if owed else "eq" if ln.role in ("equity", "retained_earnings") else stage
    return out


BARE_TOTAL = {"current assets": "Total current assets", "noncurrent assets": "Total noncurrent assets",
              "non-current assets": "Total noncurrent assets", "current liabilities": "Total current liabilities",
              "noncurrent liabilities": "Total noncurrent liabilities",
              "non-current liabilities": "Total noncurrent liabilities", "assets": "Total assets",
              "liabilities": "Total liabilities"}


def _equity_total(lines: list) -> None:
    """"Stockholders' equity" without the word total (Lamar) is the total of the equity lines when they add up to it,
    with or without the minority's share. Read as one more line, it put the equity in the model twice."""
    eq = [x for x in lines if x.role in ("equity", "retained_earnings")]
    for t in [x for x in eq if re.match(r"(stock|share)holders\W{0,2}s?\W{0,2}\s*\(?(equity|deficit)\b", x.item, re.I)]:
        ys = [y for y, v in t.values.items() if v]
        rest = [x for x in eq if x is not t and any(x.values.values())]
        own = [x for x in rest if not re.search(r"non-?\s?controlling|minority", x.item, re.I)]
        for parts in (rest, own):
            if ys and len(own) >= 2 and all(abs(sum(x.values.get(y, 0.0) for x in parts) - t.values[y]) <=
                                            max(1.0, 0.005 * abs(t.values[y])) for y in ys):
                t.item, t.role, t.of_lines = "Total " + t.item[0].lower() + t.item[1:], "subtotal", len(parts)
                break


ASSET_ROLES = ("ppe", "goodwill", "intangibles", "receivables", "inventory", "lease_asset", "cash")
OWED_ROLES = ("payables", "debt", "accrued", "lease_liability")


def _right_side(lines: list, stage: dict) -> None:
    """A line's place on the balance sheet decides over a word in its name: Charter's "Equipment installment plan
    financing facility" is a loan, not equipment; notes receivable are not debt."""
    for ln in lines:
        side = stage.get(ln.item)
        if side in ("cl", "ncl") and ln.role in ASSET_ROLES:
            ln.role = ("debt" if re.search(r"financing|facility|\bnotes?\b|\bloans?\b|borrowing|\bdebt\b", ln.item, re.I)
                       else "other_liability")
        elif side in ("ca", "nca") and ln.role in OWED_ROLES:
            ln.role = "other_current_asset" if side == "ca" else "other_asset"


def _balance(lines: list) -> list:
    """Each side of the balance sheet must add up to the 10-K's own total. Where it doesn't, the smallest repair that makes it: a line
    that is itself a total (Crescent's net property under its parts), one the newer 10-K has inside another (Live Nation's deferred
    taxes), or treasury stock shown without its minus sign (Mohawk). -> what was done, for the notes."""
    did = []

    def total_of(names, y):
        return next((x.values[y] for x in lines if getattr(x, "tag", "").split("_")[-1] in names and x.values.get(y)), None)
    sec = sections(lines)
    for zones, names in ((("ca", "nca"), ("Assets",)), (("cl", "ncl", "eq"), ("LiabilitiesAndStockholdersEquity", "Assets"))):
        here = [x for x in sorted(lines, key=lambda x: x.order) if x.role != "subtotal" and sec.get(x.item) in zones]
        off = {}
        for y in sorted({y for x in here for y in x.values}):
            t = total_of(names, y)
            d = sum(x.values.get(y, 0.0) for x in here) - (t or 0.0)
            if t and abs(d) > max(1500.0, 0.0005 * abs(t)):
                off[y] = d
        near = lambda a, b: abs(a - b) <= max(1500.0, 0.0005 * abs(b))                    # noqa: E731
        for y, d in off.items():
            for x in here:
                v = x.values.get(y)
                if v and near(2 * v, d) and re.search(r"treasury|less\b|accumulated|deficit", x.item, re.I):
                    for k in [k for k in x.values if off.get(k) and near(2 * x.values[k], off[k])]:
                        x.values[k] = -x.values[k]
                    did.append(x.item)
                    break
                if v and near(v, d):
                    same = [k for k in x.values if x.values[k]]
                    if all(k in off and near(x.values[k], off[k]) for k in same):
                        lines.remove(x) if x.role != "ppe" or not PPE_TOTAL.match(x.item) else setattr(x, "role", "subtotal")
                        here.remove(x)
                    else:
                        for k in [k for k in same if k in off and near(x.values[k], off[k])]:
                            del x.values[k]
                    did.append(x.item)
                    break
    return did


def _find_totals(lines: list) -> None:
    """A line that is the sum of the lines right above it in every year is their total, whatever it is called: "Property
    and equipment, net" under the gross amount and the accumulated depreciation (Iron Mountain, HCA), "Other expense,
    net" under the interest and other lines (Performance Food). Counted as a line of its own, it was in the statement
    twice."""
    lines = sorted(lines, key=lambda x: x.order)
    _depreciation_taken_off(lines)
    for x in lines:
        bare = BARE_TOTAL.get(x.item.lower())
        if re.match(r"liabilities(, [a-z ]+)?,? and [a-z' \u2019]*equity$", x.item, re.I):
            bare = "Total " + x.item[0].lower() + x.item[1:]
        if bare and not any(y.item == bare for y in lines):
            x.item, x.role = bare, "subtotal"
    for a, b in zip(lines, lines[1:]):                       # one total under two names ("Loss from continuing
        if a.role == b.role == "subtotal" and a.values and b.values and not set(a.values) & set(b.values):
            new, old = (a, b) if max(a.values) > max(b.values) else (b, a)          # operations before income taxes",
            new.values.update(old.values)                    # later "Loss before income taxes"): Caesars
            new.sources.update(old.sources)
            old.values = {}
    for k, ln in enumerate(lines):
        ys = [y for y, v in ln.values.items() if v]
        if ln.role in ("subtotal", "revenue", "cash", "equity", "retained_earnings", "tax") or len(ys) < 2:
            continue
        above = []
        for x in reversed(lines[:k]):
            if x.role == "subtotal":
                if getattr(x, "of_lines", 0) or not x.values or \
                        re.match(r"total [a-z ]*(costs|expenses)$", x.item, re.I):
                    continue                                 # a smaller total: its lines are here too
                break
            above.append(x)
            real = [a for a in above if any(a.values.get(y) for y in ys)]
            if len(real) < 2 or x is not real[-1]:
                continue
            tol = max(1.0, 0.5 * len(real)) * (1000.0 if all(v % 1000 == 0 for v in ln.values.values()) else 1.0)
            if all(abs(sum(a.values.get(y, 0.0) for a in real) - ln.values[y]) <= tol for y in ys) and \
                    max(abs(ln.values[y]) for y in ys) > 5 * tol:
                ln.role, ln.of_lines = "subtotal", len(real)
                if re.search(r"propert|equipment|plant", ln.item, re.I):
                    for a in real:
                        if a.role in ("other_asset", "other_current_asset", "d_and_a"):
                            a.role = "ppe"
                break


def _signs(lines: list) -> dict:
    """How each income statement line adds up into the next subtotal: work out, block by block, which signs make
    the lines add up to the subtotal the 10-K shows (costs are shown positive and taken off)."""
    out, start = {}, None
    lines = [x for x in lines if x.role != "subtotal" or x.values]
    years = sorted({y for x in lines for y in x.values})
    block, first, spent = [], None, {}
    newest = max((max(x.values) for x in lines if x.role == "subtotal" and x.values), default=None)
    for ln in lines:
        if ln.role == "subtotal" and newest not in ln.values:
            continue                                         # a subtotal only an older 10-K has (Tenet): the lines
        if ln.role != "subtotal":                            # of the newer years don't stop there
            if start is None and ln.role == "revenue":
                out[ln.item] = 1
                continue
            block.append(ln)
            continue
        if block and _part_sum(block, ln, years):            # "Total interest expense": a few lines added up
            continue                                         # inside a bigger block; the block goes on
        if block and (COST_TOTAL.match(ln.item) or _all_costs(block, ln, years)):              # "Total cost of revenues": a sum of costs, not a
            signs = {}                                       # running total; the costs come off revenue
            below = sum(ln.values.values()) < 0              # costs shown negative (Cleveland-Cliffs): they add in
            short = _solve([], block, ln, years, signs, positive=True)
            if spent:                                        # a total that has the smaller one before it in it (PBF)
                rest = T.Line(T.IS, "", "subtotal", {y: v - spent.get(y, 0.0) for y, v in ln.values.items()})
                again = {}
                if _solve([], block, rest, years, again, positive=True) < short:
                    signs = again
            for x in block:
                out[x.item] = signs[x.item] if below else -signs[x.item]
            # what is left after these costs is where the next lines start from (Darling: its share of a joint venture's
            # income comes between total costs and operating income)
            rev = [x for x in lines if x.role == "revenue" and x.order < ln.order]
            if first is None:
                first = (start.values if start is not None else
                         {y: sum(x.values.get(y, 0.0) for x in rev) for y in ln.values} if rev else None)
            if first is not None:
                own = {y: sum(signs[x.item] * x.values.get(y, 0.0) for x in block) for y in ln.values}
                whole = spent and all(_close_to(spent.get(y, 0.0) + own[y], v) for y, v in ln.values.items())
                spent = dict(ln.values) if whole or not spent else {y: spent.get(y, 0.0) + v
                                                                    for y, v in ln.values.items()}
                start = T.Line(T.IS, "", "subtotal", {y: first[y] + (v if below else -v)
                                                             for y, v in spent.items() if y in first})
            block = []
            continue
        if start is None:                                    # the first subtotal: total revenue or gross profit
            rev = [x for x in lines if x.role == "revenue" and x.order < ln.order]
            if block and rev:
                _solve(rev, block, ln, years, out, base_sum=True)
            else:
                for x in block:
                    out[x.item] = 1
            start, block, first, spent = ln, [], None, {}
            continue
        if len(block) > 1:                                   # "Total other expense": these lines' own total, not a
            alone, running = {}, {}                          # running one; the block goes on to the next subtotal
            if _solve([], block, ln, years, alone) < 0.25 * _solve([start], block, ln, years, running):
                continue
        _solve([start], block, ln, years, out)
        start, block, first, spent = ln, [], None, {}
    for x in block:                                          # after the last subtotal (e.g. attributable to ...)
        out[x.item] = 1 if x.role == "discontinued" else -1
    return out


def _all_costs(block: list, ln, years: list) -> bool:
    """A subtotal that is the sum of the costs above it, whatever it is called (PBF: "Cost of sales" under crude, refining costs
    and depreciation)."""
    ys = [y for y in years if y in ln.values]
    return bool(re.search(r"\b(cost|costs|expense|expenses)\b", ln.item, re.I)) and not re.search(r"other|interest|non-?operating", ln.item, re.I) and len(block) > 1 and len(ys) > 1 and \
        all(_close_to(sum(x.values.get(y, 0.0) for x in block), ln.values[y]) for y in ys)


def _part_sum(block: list, end, years: list) -> bool:
    """The last few lines of the block (two or more, not all of it) add up to this subtotal as shown."""
    ys = [y for y in years if y in end.values]
    for j in range(2, len(block)):
        tail = block[-j:]
        if ys and all(_close_to(sum(x.values.get(y, 0.0) for x in tail), end.values[y]) for y in ys):
            return True
    return False


COST_TOTAL = re.compile(r"^total (costs? of|cost and|costs and|operating (costs|expenses)|(costs|expenses)\b)", re.I)


def _solve(base: list, block: list, end, years: list, out: dict, base_sum: bool = False,
           positive: bool = False) -> float:
    """Fills out with the signs, and gives back what is still missing (the sum over the years)."""
    if not block:
        return 0.0
    ys = [y for y in years if y in end.values and all(y in b.values for b in base)]
    target = {y: end.values[y] - sum(b.values[y] * (out.get(b.item, 1) if base_sum else 1) for b in base)
              for y in ys}
    for x in block:
        out[x.item] = 1 if positive or x.role in ("revenue", "discontinued") else -1
    block = [x for x in block if any(x.values.get(y) for y in ys)]         # the empty ones can't be told, or matter
    if not block:
        return sum(abs(v) for v in target.values())
    n = len(block)
    best = None
    defaults = [out[x.item] for x in block]
    for mask in range(2 ** min(n, 13)):
        signs = [(-d if (mask >> i) & 1 else d) for i, d in enumerate(defaults[:13])] + defaults[13:]
        err = sum(abs(sum(s * x.values.get(y, 0.0) for s, x in zip(signs, block)) - target[y]) for y in ys)
        flips = bin(mask).count("1")
        if best is None or (round(err, 0), flips) < best[0]:
            best = ((round(err, 0), flips), signs)
    for s, x in zip(best[1], block):
        out[x.item] = s
    return best[0][0]


RESULT_NOW = ("ProfitLoss", "NetIncomeLoss", "IncomeLossFromContinuingOperations",
              "IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest")


def _adds_to(lines: list, signs: dict, y: int) -> tuple:
    """(what the lines of the year add up to, the net incomes the 10-K shows for it)."""
    shown = [x.values[y] for x in lines if x.role == "subtotal" and y in x.values and getattr(x, "tag", "").split("_")[-1] in RESULT_NOW]
    return sum(signs.get(x.item, -1) * x.values.get(y, 0.0) for x in lines if x.role != "subtotal"), shown


def _old_signs(lines: list, signs: dict) -> None:
    """Years only an older 10-K gives, which showed some lines the other way round (Uniti's interest as a positive cost, later as a
    negative number): the fewest lines, turned over in all those years, that make them add up to net income."""
    by = {}
    for y in sorted({y for x in lines for y in x.values}):
        have, shown = _adds_to(lines, signs, y)
        if shown and min(abs(have - v) for v in shown) > max(1000.0, 0.003 * abs(shown[0])):
            src = next((x.sources[y][0] for x in lines if y in x.sources), "")
            by.setdefault(src, []).append(y)
    for ys in by.values():
        could = [x for x in lines if x.role not in ("subtotal", "revenue") and any(abs(x.values.get(y) or 0.0) > 500 for y in ys)
                 and (set(x.values) - set(ys) or x.role in ("interest", "tax", "one_off", "other_income"))]
        now = {y: _adds_to(lines, signs, y) for y in ys}
        turn = {id(x): {y: 2 * signs.get(x.item, -1) * (x.values.get(y) or 0.0) for y in ys} for x in could}
        for n in (1, 2, 3):
            hits = [c for c in itertools.combinations(could, n) if all(
                min(abs(now[y][0] - sum(turn[id(x)][y] for x in c) - v) for v in now[y][1]) <= max(1500.0, 0.001 * abs(now[y][1][0])) for y in ys)]
            if len(hits) == 1:
                for x in hits[0]:
                    for y in ys:
                        if y in x.values:
                            x.values[y] = -x.values[y]
            if hits:
                break


def _said_twice(lines: list, signs: dict) -> None:
    """A number an old 10-K gives under two tags (Alaska's tax "before the Tax Cuts Act", the same as its tax): the second is dropped
    when the year then adds up to net income."""
    for y in sorted({y for x in lines for y in x.values}):
        have, shown = _adds_to(lines, signs, y)
        tol = max(1000.0, 0.001 * abs(shown[0])) if shown else 0.0
        if not shown or min(abs(have - v) for v in shown) <= tol:
            continue
        own = [x for x in lines if x.role != "subtotal" and x.values.get(y)]
        twins = [x for x in own if any(z is not x and z.values[y] == x.values[y] and (z.role == x.role or z.order < x.order) and
                                       len(z.values) >= len(x.values) for z in own)][:12]
        for n in (1, 2, 3):
            hit = next((c for c in itertools.combinations(sorted(twins, key=lambda x: len(x.values)), n)
                        if min(abs(have - sum(signs.get(x.item, -1) * x.values[y] for x in c) - v) for v in shown) <= tol), None)
            if hit:
                for x in hit:
                    del x.values[y]
                break


def _wrong_signs(lines: list, signs: dict, other_way) -> None:
    """A number SEC's data gives as + in one 10-K and - in another (SS&C's 2021 other expense): the sign with which that year adds
    up to net income. other_way(line, year): whether another 10-K has it with the other sign."""
    ni = next((x for x in lines if x.role == "subtotal" and re.match(r"net (income|earnings|loss|\(loss\))", x.item, re.I)), None)
    for ln in lines if ni is not None else []:
        for y, v in list(ln.values.items()):
            if ln.role == "subtotal" or y not in ni.values or not v:
                continue
            gap = sum(signs.get(x.item, -1) * x.values.get(y, 0.0) for x in lines
                      if x.role != "subtotal" and x.order < ni.order) - ni.values[y]
            room = max(500.0, 0.0005 * abs(ni.values[y]))
            if abs(gap) > room and abs(gap - 2 * signs.get(ln.item, -1) * v) <= room and other_way(ln, y):
                ln.values[y] = -ln.values[y]


def annual(cik, fiscal_ends: list, fetch: bool = True, cache: Path = CACHE) -> Optional[Fetched]:
    """The income statement and balance sheet for the fiscal years ending on fiscal_ends (["YYYY-MM-DD"], oldest
    first: the years the rest of the model uses), from the 10-Ks that show them, newest filing first. Values in
    $000s, keyed by the fiscal year (int, the year the fiscal year ends)."""
    cik = int(cik)
    fs = filings(cik, fetch, cache)
    tens = [f for f in fs if f.form in ("10-K", "10-KT")]
    if not tens:
        return None

    def year_of(day: Optional[str]) -> Optional[int]:
        if not day:
            return None
        d = dt.date.fromisoformat(day)
        for e in fiscal_ends:
            if abs((dt.date.fromisoformat(e[:10]) - d).days) <= 10:
                return int(e[:4])
        return None

    want = {int(e[:4]) for e in fiscal_ends}
    found = {"IS": [], "BS": []}
    have = {"IS": set(), "BS": set()}
    used = []
    for f in tens[:6]:
        for kind in ("IS", "BS"):
            if want <= have[kind]:
                continue
            p = _page(cik, f, kind, fetch, cache)
            if p is None:
                continue
            years = [year_of(d) if (kind == "BS" or m in (12, 13, 52, 53, None)) else None for m, d in p.heads]
            count = [sum(r.values[k] is not None for r in p.rows if k < len(r.values)) for k in range(len(p.heads))]
            years = [y if n > 0.35 * max(count, default=0) else None for y, n in zip(years, count)]     # American: only its cash,
            if kind == "IS":                                  # for two more years. 12 months only (some show quarters as well)
                years = [y if (m is None or m >= 12) else None for (m, _), y in zip(p.heads, years)]
            found[kind].append((f, p, years))
            have[kind] |= {y for y in years if y}
            if f not in used:
                used.append(f)
        if want <= have["IS"] and (want - {min(want)}) <= have["BS"] and len(used) >= 2 and \
                (min(want) in have["BS"] or len(used) >= 4):
            break
    if not found["IS"] or not found["BS"]:
        return None
    is_lines = _merge(found["IS"], T.IS)
    _revenue_parts(is_lines)
    _find_totals(is_lines)
    _revenue_block(is_lines)
    bare = _bare_revenue(is_lines)
    bs_lines = _merge(found["BS"], T.BS)
    _programs(bs_lines)
    _find_totals(bs_lines)
    _ppe_block(bs_lines)
    stage = sections(bs_lines)
    for ln in bs_lines:                                   # a line the names don't place: its side of the balance sheet
        side = stage.get(ln.item)
        if side in ("cl", "ncl") and ln.role in ("other_asset", "other_current_asset"):
            ln.role = "other_liability"
        elif side == "nca" and ln.role == "other_current_asset":
            ln.role = "other_asset"
        elif side == "ca" and ln.role == "other_asset":
            ln.role = "other_current_asset"
        elif side in ("ca", "nca") and ln.role == "other_liability":
            ln.role = "other_current_asset" if side == "ca" else "other_asset"
        elif side == "eq" and ln.role not in ("equity", "retained_earnings", "subtotal"):
            ln.role = "equity"
    _right_side(bs_lines, stage)
    _equity_total(bs_lines)
    _balance(bs_lines)
    st = T.Statements("thousands of US dollars", sorted({y for x in is_lines + bs_lines for y in x.values}),
                      is_lines + bs_lines)
    T._add_up(st)
    out = Fetched(st, sources=[f"{f.form} for the year to {f.period} (filed {f.filed})" for f in used])
    out.problems += bare
    signs = _signs(sorted(is_lines, key=lambda x: x.order))

    def other_way(ln, y) -> bool:
        for f in tens[:6]:
            p = _page(cik, f, "IS", fetch, cache)
            for r in p.rows if p is not None else []:
                if r.tag and r.tag == getattr(ln, "tag", "") and any(
                        v and year_of(d) == y and m in (12, 13, 52, 53, None) and _close_to(v * p.scale / 1000.0, -ln.values[y])
                        for v, (m, d) in zip(r.values, p.heads)):
                    return True
        return False
    _wrong_signs(is_lines, signs, other_way)
    _said_twice(is_lines, signs)
    _old_signs(is_lines, signs)
    is_lines[:] = [x for x in is_lines if x.values]
    st.lines[:] = [x for x in st.lines if x.values]
    for ln in is_lines:
        out.signs[(T.IS, ln.item)] = signs.get(ln.item, -1)
    for ln in bs_lines:
        out.signs[(T.BS, ln.item)] = 1
    for ln in is_lines + bs_lines:
        out.tags[(ln.statement, ln.item)] = getattr(ln, "tag", "")
    _cash_flows(out, cik, tens[:6], year_of, want, fetch, cache)
    _ltm(out, cik, fs, fiscal_ends, fetch, cache)
    _year_before(out, cik, fs, fiscal_ends, fetch, cache)
    return out


CF_ROWS = {  # key: (pattern on the tag, pattern on the label); a row counts when either matches
    "cfo": (r"^NetCashProvidedByUsedInOperatingActivities", r"^net cash (provided by|from|used in)[a-z() ]*operating"),
    "cfi": (r"^NetCashProvidedByUsedInInvestingActivities", r"^net cash (provided by|from|used in)[a-z() ]*investing"),
    "cff": (r"^NetCashProvidedByUsedInFinancingActivities", r"^net cash (provided by|from|used in)[a-z() ]*financing"),
    "capex": (r"^(PaymentsToAcquire(PropertyPlantAndEquipment|ProductiveAssets|OtherPropertyPlantAndEquipment|"
              r"OilAndGas|OtherProductiveAssets|EquipmentOnLease|MidstreamCapital|ToolsDiesAndMolds)|PaymentsForCapitalImprovements|"
              r"PaymentsToExploreAndDevelop|PaymentsForFlightEquipment|PaymentsForSoftware$|PaymentsToDevelopSoftware$)",
              r"^(rental equipment|midstream capital|flight equipment\b.*) ?(expenditures|payments)?$|^capitalized software( costs| development costs)?$|"
              r"^additions to theat(re|er) properties|^aircraft (and|purchase)[a-z ]*deposits$|^additions to capitalized software|^purchases? of tools|^property (and equipment )?additions|^investments? in (vehicles|rental (vehicles|equipment)|property)|"
              r"^(purchases? of|payments for|additions to|acquisitions? of) [a-z\-, ]*(equipment|property|properties|"
              r"vehicles|fixed assets)|^capital expenditures|^[a-z\-, ]*(vehicles?|capital asset|fleet) expenditures"),
    "asset_sales": (r"^ProceedsFromSale(OfPropertyPlantAndEquipment|OfProductiveAssets|OfOtherPropertyPlant|"
                    r"AndMaturityOfOther)?(?!.*(Investment|Business|Securit|AvailableForSale|HeldToMaturity))",
                    r"^(?!.*\b(securities|investments?)\b)proceeds (received )?(from|on) (the )?(sales?|disposals?|disposition) of [a-z\-, ]*(equipment|property|"
                    r"properties|vehicles|assets)"),
    # every cash payment to the owners: common, preferred, and to the minority owners of subsidiaries (Tenet's surgery
    # centers); not the dividends the company receives, or those declared and not yet paid
    "dividends": (r"^(PaymentsOf(Ordinary)?Dividends|PaymentsOfDistributionsToAffiliates|PaymentsOfCapitalDistribution)",
                  r"^(?!.*\b(received|from|payable|declared|accrued|net of|reinvest\w*|proceeds|unpaid|equity in|"
                  r"repurchase\w*)\b)(?=.*\b(dividends?|distributions?)\b)"),
    "buybacks": (r"^PaymentsForRepurchaseOf(CommonStock|Equity)$",
                 r"^(?!.*\b(withh\w*|excise|debt|notes|proceeds|accrued|unsettled|contracts?|amounts)\b)"
                 r"(?=.*\b(re)?purchased?s?\b)(?=.*(\b(treasury|common) (stock|shares|units)\b|\bshare repurchases))"),
    "dna_cf": (r"^Depreciation(DepletionAndAmortization|AmortizationAndAccretionNet|AndAmortization|"
               r"DepletionAndAmortizationExcludingAmortizationOfDebtIssuanceCosts)$", r"(?!)"),
    # tax the company pays for employees when their shares vest, keeping back some of the shares: cash like a buyback
    "share_tax": (r"^PaymentsRelatedToTaxWithholdingForShareBasedCompensation$",
                  r"^(?=.*\b(tax(es)?)\b)(?=.*\bwithh\w*)(?=.*\b(shares?|stock|equity|employees?|awards?)\b)"),
    "acquisitions": (r"^PaymentsToAcquireBusiness(es)?(NetOfCashAcquired|Gross|AndInterestInAffiliates|TwoNetOfCashAcquired)",
                     r"^(cash paid for |payments for |purchases? of )?(acquisitions?( of businesses)?|business(es)? acquired|businesses|business acquisitions?),? net of cash"),
    "debt_in": (r"^ProceedsFromIssuanceOf(LongTermDebt|Debt|SeniorLongTermDebt|SecuredDebt|UnsecuredDebt|OtherLongTermDebt|"
                r"DebtNetOfIssuanceCosts|LongTermDebtAndCapitalSecuritiesNet)$|^ProceedsFrom(LinesOfCredit|LongTermLinesOfCredit|RepaymentsOfLinesOfCredit|RepaymentsOfCommercialPaper)$|^ProceedsFromDebtNetOfIssuanceCosts$|^ProceedsFromNotesPayable$",
                r"^(?!.*\b(sale|securities|costs|fees|vehicle)\b)(proceeds from|borrowings?|issuance)\b.*\b(debt|notes|borrowings|loans?|credit|revolv\w+)\b"),
    "debt_out": (r"^RepaymentsOf(LongTermDebt|Debt|SeniorDebt|SecuredDebt|UnsecuredDebt|OtherLongTermDebt|NotesPayable|"
                 r"LongTermDebtAndCapitalSecurities|DebtAndCapitalLeaseObligations|LinesOfCredit|LongTermLinesOfCredit)$",
                 r"^(?!.*\b(costs|fees|premiums?|vehicle)\b)(re)?(payments?|redemptions?)\b.*\b(debt|notes|borrowings|loans?|credit|revolv\w+)\b"),
}
# the vehicles' own rows are also kept apart ("fleet_capex"...), so a fleet company's own spending can be told from it
FLEET_CASH = re.compile(r"(?<!non-)(?<!non )(?<!non)\bvehicles?\b", re.I)
FLEET_FLOWS = {"fleet_inv": re.compile(r"InvestingActivities(Of|From)VehiclePrograms?$"),
               "fleet_fin": re.compile(r"FinancingActivities(Of|From)VehiclePrograms?$")}
PAID_OUT = ("dividends", "buybacks")                     # cash out only: a positive number there is something else


def _cash_flows(out: Fetched, cik: int, tens: list, year_of, want: set, fetch: bool, cache: Path) -> None:
    """The cash flow statement's totals, capex and asset sales, for each year, from the newest 10-K that shows it.
    Capex here is all purchases of property and equipment (URI: rental equipment and other equipment)."""
    got = {}
    for f in tens:
        if all(len(got.get(k, {})) >= len(want) for k in ("cfo", "capex")):
            break
        p = _page(cik, f, "CF", fetch, cache)
        if p is None:
            continue
        years = [year_of(d) if (m is None or m >= 12) else None for m, d in p.heads]
        for key, vals in _cash_rows(p, list(range(len(p.heads)))).items():
            for v, y in zip(vals, years):
                if v is not None and y is not None:
                    got.setdefault(key, {}).setdefault(y, {}).setdefault(f.acc, v)
    for key, by_year in got.items():
        out.cf[key] = {}
        for y, by_filing in by_year.items():
            out.cf[key][y] = next(iter(by_filing.values()))    # the newest 10-K's figure (filings come newest first)


@dataclass
class LtmPlan:
    """What an accurate last-twelve-months column needs, worked out before the model is built."""
    end: str = ""                                    # the quarter end the LTM runs to ("" = the fiscal year)
    filings: list = field(default_factory=list)      # the 10-Qs it uses, newest first
    named: list = field(default_factory=list)        # plain names of those 10-Qs ("Q3 2026 10-Q")
    missing: list = field(default_factory=list)      # 10-Qs it needs that SEC doesn't have
    by_quarter: bool = False                         # the latest 10-Q has only 3-month columns: add quarters
    note: str = ""

    @property
    def ok(self) -> bool:
        return not self.missing


def _months(fiscal_end: str, period: str) -> int:
    days = (dt.date.fromisoformat(period[:10]) - dt.date.fromisoformat(fiscal_end[:10])).days
    return round(days / 30.44)                           # (a 52-week year can end on 3 January)


def _quarter_name(fiscal_end: str, period: str) -> str:
    q = max(1, min(3, round(_months(fiscal_end, period) / 3)))
    return f"Q{q} 10-Q for fiscal {int(fiscal_end[:4]) + 1 if fiscal_end[5:7] != '12' else period[:4]} " \
           f"(quarter to {period})"


def _same_span(heads: list) -> list:
    """Gray Television's 10-Q heads its nine months "3 Months Ended", like the quarter beside it, so two columns have
    the same head and last year's nine months stand alone: the second one takes their length."""
    for k, h in enumerate(heads):
        if h[0] and h in heads[:k]:
            alone = [m for j, (m, d) in enumerate(heads) if m and m > h[0] and d != h[1] and
                     not any(m == m2 and d2 == h[1] for m2, d2 in heads)]
            if len(set(alone)) == 1:
                return heads[:k] + [(alone[0], h[1])] + heads[k + 1:]
    return heads


def ltm_check(cik, fetch: bool = True, cache: Path = CACHE) -> Optional[LtmPlan]:
    """The LTM plan from the latest 10-K on file (for the app, before the model is built)."""
    tens = [f for f in filings(cik, fetch, cache) if f.form in ("10-K", "10-KT")]
    if not tens:
        return None
    return ltm_plan(cik, max(f.period for f in tens), fetch, cache)


def ltm_plan(cik, fiscal_end: str, fetch: bool = True, cache: Path = CACHE) -> LtmPlan:
    """Which 10-Qs the LTM column needs: the latest 10-Q usually has this year's months so far and last year's
    (one filing is enough). If it shows only the quarter, every 10-Q since the 10-K is needed."""
    fiscal_end = fiscal_end[:10]
    fs = filings(cik, fetch, cache)
    qs = sorted([f for f in fs if f.form == "10-Q" and f.period > fiscal_end], key=lambda f: f.period, reverse=True)
    plan = LtmPlan()
    if not qs:
        plan.note = "No 10-Q since the latest 10-K: the LTM column is the fiscal year itself."
        return plan
    q = qs[0]
    plan.end = q.period
    months = _months(fiscal_end, q.period)
    p = _page(cik, q, "IS", fetch, cache)
    if p is None:
        plan.missing.append(f"the income statement page of the {_quarter_name(fiscal_end, q.period)}")
        return plan
    ytd = max((m or 0) for m, _ in p.heads)
    if ytd >= months - 1 and sum(1 for m, _ in p.heads if m == ytd) >= 2:
        plan.filings, plan.named = [q], [_quarter_name(fiscal_end, q.period)]
        plan.note = (f"The {plan.named[0]} has this year's {ytd} months and last year's same months: that one "
                     "filing is enough.")
        return plan
    plan.by_quarter = True                           # only 3-month columns: every quarter since the 10-K
    want = max(1, round(months / 3))
    plan.filings = qs[:want]
    plan.named = [_quarter_name(fiscal_end, f.period) for f in plan.filings]
    have = {round(_months(fiscal_end, f.period) / 3) for f in plan.filings}
    for k in range(1, want + 1):
        if k not in have:
            plan.missing.append(f"the Q{k} 10-Q of this fiscal year")
    plan.note = ("The latest 10-Q shows only its own quarter, so the LTM adds up every 10-Q since the 10-K: "
                 + ", ".join(plan.named) + ".")
    return plan


def _year_before(out: Fetched, cik: int, fs: list, fiscal_ends: list, fetch: bool, cache: Path) -> None:
    """The balance sheet twelve months before the LTM's, from last year's 10-Q for the same quarter: what moved in between is
    the LTM's change in working capital. Kept only if it ties out to that 10-Q's own totals (out.ago stays empty otherwise)."""
    if not out.ltm or len(fiscal_ends) < 2:
        return
    before, last = fiscal_ends[-2][:10], fiscal_ends[-1][:10]
    if out.ltm_end[:10] == last:                     # no 10-Q since the 10-K: the year before's balance sheet
        y = int(before[:4])
        if any(y in x.values for x in out.statements.of(T.BS)):
            out.ago = {(T.BS, x.item): x.values.get(y, 0.0) for x in out.statements.of(T.BS)}
            out.ago_end = before
        return
    day = dt.date.fromisoformat(out.ltm_end[:10]) - dt.timedelta(days=365)
    q = next((f for f in fs if f.form == "10-Q" and f.period and abs((dt.date.fromisoformat(f.period[:10]) - day).days) <= 10), None)
    if q is None:
        return
    then = Fetched(out.statements, signs=out.signs, tags=out.tags)
    try:
        _ltm(then, cik, fs, [before], fetch, cache, LtmPlan(end=q.period, filings=[q]))
    except (ValueError, KeyError, IndexError):
        return
    out.ago, out.ago_end = {k: v - then.for_sale.get(k, 0.0) for k, v in then.ltm.items() if k[0] == T.BS}, q.period


def _ltm(out: Fetched, cik: int, fs: list, fiscal_ends: list, fetch: bool, cache: Path, balance: Optional[LtmPlan] = None) -> None:
    """The last twelve months: the fiscal year + this year's months so far − the same months last year (from the
    10-Qs ltm_plan names), and the latest 10-Q's balance sheet. It is kept only if it ties out: every line the
    model has is found, the lines add up to the 10-Qs' own net income, and no merger or sale has changed the
    company's size since the 10-K. Otherwise out.ltm stays empty and out.ltm_why says why.
    balance: read only the balance sheet, of this plan's 10-Q (_year_before)."""
    last_end = fiscal_ends[-1][:10]
    st = out.statements
    fy = int(last_end[:4])
    plan = balance or ltm_plan(cik, last_end, fetch, cache)
    out.ltm_plan = plan
    if not plan.filings and not plan.missing:
        out.ltm_end = last_end
        for ln in st.lines:
            if fy in ln.values:
                out.ltm[(ln.statement, ln.item)] = ln.values[fy]
        return
    out.ltm_end = plan.end
    if plan.missing:
        out.ltm_why = "it needs " + ", ".join(plan.missing) + ", which SEC doesn't have"
        return
    fresh = {}                                       # income statement lines only the 10-Q has: {tag: [name, move, prior]}
    both = []                                        # balance sheet lines: (line, name, now, at the fiscal year's end, place, unit)
    got, totals, moved, loose = {}, {}, {}, {"ca": [], "nca": [], "cl": [], "ncl": [], "eq": []}
    for kind, statement in (("IS", T.IS), ("BS", T.BS))[1 if balance else 0:]:
        lines = st.of(statement)
        by_tag = {getattr(x, "tag", ""): x for x in lines if getattr(x, "tag", "")}
        by_label = {T.S._key(x.item): x for x in lines}
        for f in (plan.filings if kind == "IS" else plan.filings[:1]):
            p = _page(cik, f, kind, fetch, cache)
            if p is None:
                out.ltm_why = f"the {'income statement' if kind == 'IS' else 'balance sheet'} of a 10-Q couldn't be read"
                return
            if kind == "IS":
                span = 3 if plan.by_quarter else max((m or 0) for m, _ in p.heads)
                cols = sorted([i for i, (m, _) in enumerate(p.heads) if m == span],
                              key=lambda i: p.heads[i][1] or "", reverse=True)
                if len(cols) < 2:
                    out.ltm_why = "a 10-Q doesn't show last year's same months"
                    return
                cur, prior = cols[:2]
            else:
                cur = max(range(len(p.heads)), key=lambda i: p.heads[i][1] or "")
            rows = _face(p.rows, statement)
            tags_here = [r.tag for r in rows]
            zone = "ca"
            for r in rows:
                if _per_share(clean(r.label)):
                    continue
                ln = by_tag.get(r.tag) if r.tag and tags_here.count(r.tag) == 1 else None
                if ln is not None and "#" in r.tag and not _alike(ln.item, clean(r.label)):
                    ln = None
                ln = ln or by_label.get(T.S._key(clean(r.label)))
                if ln is None and r.tag.endswith("#0") and r.tag[:-1] + "1" not in tags_here:
                    ln = by_tag.get(r.tag[:-2])              # KB Home: its property, all of it in homebuilding
                if ln is not None and ln.role == "subtotal":     # a total tagged like the one line it had this time
                    same = by_label.get(T.S._key(clean(r.label)))                    # (Murphy: "Revenue from production")
                    ln = same if same is not None and same.role != "subtotal" else ln
                if kind == "IS":
                    a_, b_ = r.values[cur], r.values[prior]
                    if a_ is None and b_ is None:
                        continue
                    a_, b_ = a_ or 0.0, b_ or 0.0            # an empty cell: none of it in that period
                    move = (a_ - b_) * p.scale / 1000.0
                    if re.search(r"(^|_)(ProfitLoss|NetIncomeLoss)$", r.tag):
                        name = r.tag.split("_")[-1]          # under the tag: a 10-Q often words the line differently
                        if (f.acc, name) not in totals:
                            totals[(f.acc, name)] = move
                            moved[name] = moved.get(name, 0.0) + move
                    if ln is not None:
                        got[(statement, ln.item)] = got.get((statement, ln.item), 0.0) + move
                    elif not r.total and _role(r.tag, clean(r.label), statement) != "subtotal" and \
                            not SUBTOTAL_LABEL.match(clean(r.label)) and \
                            not re.search(r"(^|_)(ProfitLoss|NetIncomeLoss|WeightedAverage)|Shares|PerShare", r.tag):
                        new = fresh.setdefault(r.tag, [clean(r.label), 0.0, 0.0])
                        new[1] += move
                        new[2] += b_ * p.scale / 1000.0
                else:
                    v = r.values[cur]
                    if v is None:
                        continue
                    if (ye := next((k for k, (_, d) in enumerate(p.heads) if (d or "")[:10] == last_end), None)) is not None and \
                            r.values[ye] is not None:
                        at_end = r.values[ye] * p.scale / 1000.0
                        if ln is not None and ln.values.get(fy) and _close_to(ln.values[fy], -at_end):
                            v, at_end = -v, -at_end          # treasury stock without its minus sign (Mohawk)
                        both.append((ln, clean(r.label), v * p.scale / 1000.0, at_end, zone, p.scale / 1000.0))
                    if re.match(r"(total )?assets$", clean(r.label), re.I):
                        totals["ta"] = v * p.scale / 1000.0
                    if re.match(r"(total )?liabilities\b.* (and|&) .*(equity|deficit|capital)", clean(r.label), re.I):
                        totals["tle"] = v * p.scale / 1000.0
                    if ln is not None:
                        got[(statement, ln.item)] = v * p.scale / 1000.0
                        if len(loose[zone]) > 1 and re.match(r"less\b|accumulated", loose[zone][-1][0], re.I) and \
                                _close_to(loose[zone][-2][1] - abs(loose[zone][-1][1]), v * p.scale / 1000.0):
                            del loose[zone][-2:]             # Mohawk's 10-Q: property at cost, less its depreciation
                        for k in range(2, len(loose[zone]) + 1):     # its parts were listed above it (Goodyear's
                            if _close_to(sum(x for _, x in loose[zone][-k:]), v * p.scale / 1000.0):   # inventories)
                                del loose[zone][-k:]
                                break
                    name = clean(r.label)
                    if (re.match(r"total\b.*\bequity$", name, re.I) or r.tag.split("_")[-1] ==
                            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest") and not re.search(r"liabilit", name, re.I):
                        totals["equity"] = v * p.scale / 1000.0
                    if zone in ("cl", "ncl") and EQUITY_NAME.search(name):
                        zone = "eq"
                    if ln is None and "Shares" not in r.tag and not r.total and not SUBTOTAL_LABEL.match(name) and \
                            not re.match(r"total\b", name, re.I) and name.lower() not in BARE_TOTAL:
                        loose[zone].append((name, v * p.scale / 1000.0))
                    zone = _next_zone(zone, name)
    for (statement, item), v in got.items():
        if statement == T.BS and totals.get("ta") and abs(v) > 3 * totals["ta"]:
            v = 0.0                                          # a share count in the dollar column (Charter's stock)
        ln = next(x for x in st.lines if x.statement == statement and x.item == item)
        if statement == T.IS:
            if ln.values:                                    # (none of it in the fiscal year itself: nothing + v)
                out.ltm[(statement, item)] = ln.values.get(fy, 0.0) + v
        else:
            out.ltm[(statement, item)] = v
    # does it tie out? A line the 10-Qs don't show is taken as unchanged (income statement) or zero (balance
    # sheet); the 10-Qs' own net income and totals then say whether that was right.
    why = []
    lost_is = [x for x in st.of(T.IS) if x.role != "subtotal" and fy in x.values and (T.IS, x.item) not in out.ltm]
    share = (3 * len(plan.filings) if plan.by_quarter else _months(last_end, plan.end)) / 12.0
    for x in list(lost_is):                          # the same line under another name and tag (WESCO's cost of goods)
        words = set(re.findall(r"[a-z]{4,}", x.item.lower()))
        for tag, (name, move, before) in list(fresh.items()):
            if x.values[fy] and len(words & set(re.findall(r"[a-z]{4,}", name.lower()))) >= 2 and \
                    0.75 * share < before / x.values[fy] < 1.25 * share:
                out.ltm[(T.IS, x.item)] = x.values[fy] + move
                lost_is.remove(x)
                del fresh[tag]
                break
    for x in lost_is:
        out.ltm[(T.IS, x.item)] = x.values[fy]
    sec = sections(st.of(T.BS))
    lost_bs = [x for x in st.of(T.BS) if x.role != "subtotal" and (T.BS, x.item) not in out.ltm]
    for x in lost_bs:
        out.ltm[(T.BS, x.item)] = 0.0
    sides = {"ca": 0, "nca": 0, "cl": 1, "ncl": 1, "eq": 1}
    pool = [x for x in lost_bs if x.values.get(fy)]
    for ln, name, now, before, zone, unit in both:   # the 10-Q shows year end too: what it was then says which of the 10-K's
        own = [ln] if ln is not None and ln.role != "subtotal" and ln.values.get(fy) else []       # lines are in it (O-I)
        rest = before - sum(x.values[fy] for x in own)
        if ln is not None and ln.role != "subtotal" and abs(rest) <= 2 * unit or len(pool) > 14 or not before:
            continue
        side = sides.get(zone if ln is None else sec.get(ln.item, zone))
        could = [x for x in pool if sides.get(sec.get(x.item)) == side]
        part = next((c for tol in (0.01 * unit, 2 * unit) for k in range(1, len(could) + 1) for c in itertools.combinations(could, k)
                     if abs(sum(x.values[fy] for x in c) - rest) <= tol), None)
        if part:
            if ln is not None and ln.role != "subtotal" and not own:
                out.ltm[(T.BS, ln.item)] = 0.0               # (a line of older years had taken the number)
            for x in own + list(part):
                out.ltm[(T.BS, x.item)] = now * x.values[fy] / before
            pool = [x for x in pool if x not in part]
            for z in loose:
                loose[z] = [q for q in loose[z] if q != (name, now)]
    # the 10-Q shows some lines together (HCA: one line for land, buildings and equipment): their total is spread
    # over the lines the 10-K has, by their size in the 10-K. The totals below say whether that was right.
    def words_of(name):
        return set(re.findall(r"[a-z]{4,}", name.lower()))
    for side in loose:
        if totals.get("ta"):                         # (share counts in the dollar column: Sunoco's units)
            loose[side] = [(n, v) for n, v in loose[side] if abs(v) <= 3 * totals["ta"]]
        for n, v in list(loose[side]):               # O-I Glass: "Short-term loans and long-term debt due within one
            same = [x for x in lost_bs if sec.get(x.item) == side and x.values.get(fy) and   # year", two lines in
                    len(words_of(x.item) & words_of(n)) >= 2]                                # its 10-K
            base = sum(x.values[fy] for x in same)
            if len(same) > 1 and base and 0.25 < v / base < 4:
                for x in same:
                    out.ltm[(T.BS, x.item)] = v * x.values[fy] / base
                loose[side].remove((n, v))
        here = [x for x in lost_bs if sec.get(x.item) == side and not out.ltm.get((T.BS, x.item))]
        base = sum(x.values.get(fy, 0.0) for x in here)
        gap = sum(v for _, v in loose[side])
        if here and gap and base and 0.4 < gap / base < 2.5:
            for x in here:
                out.ltm[(T.BS, x.item)] = gap * x.values.get(fy, 0.0) / base
        elif gap:                                    # a new line (Antero Midstream's leases): with the other items
            other = [x for x in st.of(T.BS) if x.role != "subtotal" and sec.get(x.item) == side and
                     (x.role in ("other_asset", "other_current_asset", "other_liability", "accrued") or
                      side == "eq" and x.role == "equity")]
            if other:
                at = (T.BS, other[-1].item)
                out.ltm[at] = out.ltm.get(at, 0.0) + gap
                sale = sum(v for n, v in loose[side] if re.search(r"held[- ]for[- ]sale|discontinued", n, re.I))
                if sale:                                 # OpenText: $104mm, not a change in working capital
                    out.for_sale[at] = sale
                lost_bs = lost_bs or [other[-1]]     # (so the totals below are checked)
    eq = [x for x in st.of(T.BS) if x.role != "subtotal" and sec.get(x.item) == "eq"]
    if totals.get("equity") is not None and eq and all(x in lost_bs for x in eq):    # a 10-Q with only total equity:
        keep = next((x for x in eq if x.role == "retained_earnings"), eq[-1])        # the change is in what was earned
        for x in eq:
            out.ltm[(T.BS, x.item)] = x.values.get(fy, 0.0)
        out.ltm[(T.BS, keep.item)] += totals["equity"] - sum(x.values.get(fy, 0.0) for x in eq)
    # lines the 10-Q has only inside a subtotal (Caesars' equity, HCA's property): what is missing from the total
    for sides, total in ((("ca", "nca"), totals.get("ta")), (("cl", "ncl", "eq"), totals.get("tle"))):
        here = [x for x in lost_bs if sec.get(x.item) in sides and not out.ltm.get((T.BS, x.item))]
        base = sum(x.values.get(fy, 0.0) for x in here)
        gap = (total or 0.0) - sum(v for (s_, it), v in out.ltm.items() if s_ == T.BS and sec.get(it) in sides)
        if total and base and abs(gap) > max(1000.0, 0.001 * total) and 0.6 < gap / base < 1.7:
            for x in here:
                out.ltm[(T.BS, x.item)] = gap * x.values.get(fy, 0.0) / base
    if lost_bs:
        assets = sum(v for (s_, it), v in out.ltm.items() if s_ == T.BS and sec.get(it) in ("ca", "nca"))
        rest = sum(v for (s_, it), v in out.ltm.items() if s_ == T.BS and sec.get(it) in ("cl", "ncl", "eq"))
        if not (totals.get("ta") and abs(assets - totals["ta"]) <= max(1000.0, 0.001 * totals["ta"]) and
                (not totals.get("tle") or abs(rest - totals["tle"]) <= max(1000.0, 0.001 * totals["tle"]))):
            live = [x for x in lost_bs if x.values.get(fy)]      # not a line only an older year has
            why.append("the 10-Q doesn't show these balance sheet lines: " +
                       ", ".join(x.item for x in (live or lost_bs)[:4]) +
                       (" and more" if len(live or lost_bs) > 4 else ""))
    if lost_is and not moved and not balance:
        why.append("the 10-Q doesn't show these income statement lines: " +
                   ", ".join(x.item for x in lost_is[:4]) + (" and more" if len(lost_is) > 4 else ""))
    ni_line = next((x for x in reversed(st.of(T.IS)) if x.role == "subtotal" and
                    re.match(r"net (income|earnings|loss)", x.item, re.I) and fy in x.values), None)
    wants = []                                       # the 10-K's net income, before or after minority interests
    for x in st.of(T.IS):
        name = getattr(x, "tag", "").split("_")[-1]
        if x.role == "subtotal" and fy in x.values and name in moved:
            wants.append(x.values[fy] + moved[name])
    if not wants and ni_line is not None and moved:
        wants = [ni_line.values[fy] + v for v in moved.values()]
    if wants and not why:
        have = sum(out.ltm.get((T.IS, x.item), 0.0) * out.signs.get((T.IS, x.item), 1)
                   for x in st.of(T.IS) if x.role != "subtotal")
        want = min(wants, key=lambda w: abs(w - have))
        tol = max(1000.0, 0.005 * abs(want))
        extra = [(n, m) for n, m, _ in fresh.values() if abs(m) > 1]
        if abs(have - want) > tol and extra and len(extra) <= 4:     # new lines since the 10-K (DaVita's impairment,
            home = next((x for r_ in ("one_off", "other_income") for x in st.of(T.IS) if x.role == r_ and     # Tenet's
                         fy in x.values), None)                                       # contract termination)
            fits = [s_ for s_ in itertools.product((1, -1, 0), repeat=len(extra))
                    if abs(have + sum(k * m for k, (_, m) in zip(s_, extra)) - want) <= tol]
            if home is not None and fits:
                best = min(fits, key=lambda s_: s_.count(0))
                add = sum(k * m for k, (_, m) in zip(best, extra))
                out.ltm[(T.IS, home.item)] += add * out.signs.get((T.IS, home.item), 1)
                out.ltm_added[home.item] = [(n, k * m) for k, (n, m) in zip(best, extra) if k]
                have += add
        if abs(have - want) > tol:                      # a line the 10-Q shows the other way round (Sunoco's loss on disposals)
            could = [(x, got[(T.IS, x.item)]) for x in st.of(T.IS) if x.role != "subtotal" and got.get((T.IS, x.item)) and
                     (x.role in ("one_off", "other_income", "interest", "tax") or re.search(r"gain|loss|other|income|benefit|equity", x.item, re.I))]
            for n in (1, 2):
                hits = [c for c in itertools.combinations(could, n)
                        if abs(have - 2 * sum(v * out.signs.get((T.IS, x.item), 1) for x, v in c) - want) <= min(tol, 1500.0)]
                if len(hits) == 1:
                    for x, v in hits[0]:
                        out.ltm[(T.IS, x.item)] -= 2 * v
                        have -= 2 * v * out.signs.get((T.IS, x.item), 1)
                if hits:
                    break
        if abs(have - want) > max(1000.0, 0.005 * abs(want)):
            why.append(f"its lines add up to {have / 1000:,.0f}mm of net income, not the 10-Q's {want / 1000:,.0f}mm")
    ta_fy = next((x.values.get(fy) for x in st.of(T.BS) if x.role == "subtotal" and
                  TOTAL_ASSETS.match(x.item)), None)
    if totals.get("ta") and ta_fy:
        ratio = totals["ta"] / ta_fy
        if ratio > 2.0 or ratio < 0.5:                   # (between: kept, with a warning: model_fit._grew_since)
            why.append(f"total assets went from {ta_fy / 1000:,.0f}mm at the 10-K to {totals['ta'] / 1000:,.0f}mm "
                       "(a merger, acquisition or sale), so a twelve-month total would mix two different companies")
    if why:
        out.ltm, out.ltm_why = {}, "; ".join(why)
        return
    if balance:
        return
    _ltm_cash(out, cik, plan.filings[0], fy, fetch, cache)


EQUITY_NAME = re.compile(r"treasury stock|common stock|preferred stock|paid-in|accumulated (deficit|other compre)|"
                         r"retained earnings", re.I)


def _next_zone(zone: str, name: str) -> str:
    """Which part of the balance sheet the next line is in, after the line called `name`."""
    low = name.lower()
    if re.match(r"total current assets|current assets$", low) and zone == "ca":
        return "nca"
    if re.match(r"(total )?assets$", low):
        return "cl"
    if re.match(r"total current liabilities", low):
        return "ncl"
    if re.match(r"total liabilities$|total [a-z' \u2019]*equity|commitments and contingencies", low):
        return "eq"
    return zone


def _ltm_cash(out: Fetched, cik: int, q: Filing, fy: int, fetch: bool, cache: Path) -> None:
    """Capex, asset sales and the cash flow totals for the last twelve months: the 10-K's year + this year's months
    so far - the same months last year. 10-Qs always show the cash flow for the year to date."""
    p = _page(cik, q, "CF", fetch, cache)
    if p is None or len(p.heads) < 2:
        return
    spans = [m or 0 for m, _ in p.heads]
    span = max((m for m in spans if spans.count(m) > 1), default=0)      # (Hertz adds a 12-month column of its own)
    cols = sorted([i for i, (m, _) in enumerate(p.heads) if m == span], key=lambda i: p.heads[i][1] or "",
                  reverse=True)
    if len(cols) < 2:
        return
    cur, prior = cols[:2]
    for key, (a, b) in _cash_rows(p, [cur, prior]).items():
        base = out.cf.get(key, {}).get(fy)
        if a is not None:
            out.cf_ytd[key] = a
        if base is not None or key in ("asset_sales", "share_tax", "acquisitions", "debt_in", "debt_out") + PAID_OUT:
            out.cf_ltm[key] = (base or 0.0) + (a or 0.0) - (b or 0.0)


def _cash_rows(p: Page, cols: list) -> dict:
    """{key of CF_ROWS: [the total in each of these columns, $000s]}"""
    whole = {r.tag for r in p.rows if "#" not in r.tag and any(v is not None for v in r.values)}
    hits = [(k, r, False) for r in p.rows for k, pat in FLEET_FLOWS.items() if pat.search(r.tag.split("#")[0])]
    for r in p.rows:
        tag = r.tag.split("#")[0]
        if tag.endswith("Abstract") or ("#" in r.tag and tag in whole):      # parts of a line that is there too
            continue
        if re.search(r"IncurredButNotYetPaid|Noncash|NonCash", tag) or \
                re.search(r"\b(included in|accrued|not yet paid|unpaid|non-?cash)\b.*\b(payables?|liabilities|accru\w+|paid|purchases)\b", r.label, re.I):
            continue                                         # bought and not paid for: listed under the statement (Chemours)
        name = tag.split("_", 1)[-1]
        if re.match(r"net cash", r.label, re.I) and re.search(
                r"(exclusive of|excluding|before|of) [a-z ]*vehicle programs", r.label, re.I):
            continue                                         # Avis's part totals, inside the real one
        for key, (tp, lp) in CF_ROWS.items():
            if re.match(tp, name) or re.match(lp, r.label, re.I):
                hits.append((key, r, bool(re.match(r"(payments for )?acquisitions? of(?!.*capital expenditure)", r.label,
                                                re.I))))
                break
    hits += [("fleet_" + key, r, bought) for key, r, bought in hits
             if key in ("capex", "asset_sales") and FLEET_CASH.search(r.label)]
    spent = any(key == "capex" and not bought for key, _, bought in hits)
    got = {}
    for key, r, bought in hits:
        if key == "capex" and bought and spent:              # a deal (SM: oil and gas properties bought), not the
            continue                                         # yearly spending, which has a line of its own
        slot = got.setdefault(key, [None] * len(cols))
        for n, i in enumerate(cols):
            if r.values[i] is not None and not (key in PAID_OUT and r.values[i] > 0):
                slot[n] = (slot[n] or 0.0) + r.values[i] * p.scale / 1000.0
    return got
