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
import json
import re
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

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
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError:
        pass
    return text


def filings(cik, fetch: bool = True, cache: Path = CACHE) -> list:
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
    return out


def _page_names(cik: int, f: Filing, fetch: bool, cache: Path) -> dict:
    """{"IS": file, "BS": file, "CF": file} from the filing's FilingSummary.xml."""
    text = _get(ARCHIVE.format(cik=cik, acc=f.acc, name="FilingSummary.xml"),
                cache / str(cik) / f.acc / "FilingSummary.xml", fetch)
    if not text:
        return {}
    reports = []
    for m in re.finditer(r"<Report instance.*?</Report>", text, re.S):
        get = (lambda k, b=m.group(): (re.search(rf"<{k}>(.*?)</{k}>", b, re.S) or [None, ""])[1])
        if get("MenuCategory") == "Statements" and get("HtmlFileName"):
            reports.append((_html.unescape(get("ShortName")), get("HtmlFileName")))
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
                not re.search(r"comprehensive income(?! and)|stockholders|shareholders|equity|cash flow", n.replace(
                    "operations and comprehensive", "operations")):
            out["IS"] = file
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
        cells = re.findall(r"<td class=\"(?:nump|num|text|numn)[^\"]*\"[^>]*>(.*?)</td>", tr, re.S)
        vals = [_number(c) for c in cells][:len(heads)]
        vals += [None] * (len(heads) - len(vals))
        rows.append(Row(label, tag.group(1) if tag else "", vals,
                        bool(re.match(r"total\b", label, re.I))))
    return Page(title, scale, heads, _members(rows))


def _close_to(a: float, b: float) -> bool:
    return abs(a - b) <= max(2.0, 0.003 * abs(b))


def _members(rows: list) -> list:
    """Some 10-Ks show lines only as 'members' below the table (the R page repeats parts of the table for each
    member of an axis: URI's revenue by type, its rental equipment and other PP&E). Those member lines go back into
    the table, before the total they add up to, with the member's name ('Equipment rentals'; a cost under a revenue
    member: 'Cost of sales of rental equipment'). Rows: the main table, then for each member an '...Axis' row (its
    name) and the member's rows."""
    cut = next((k for k, r in enumerate(rows) if r.tag.endswith("Axis")), None)
    if cut is None:
        return rows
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
        if member is None or not any(v is not None for v in r.values) or PER_SHARE.search(r.label):
            continue
        extra.append((member, abstract, r))
    if not extra:
        return face
    face_tags = {r.tag for r in face}
    out = list(face)
    shared = {}                                              # a member name used under several lines ("Vehicle")
    for member, _, r in extra:
        if r.tag in face_tags:
            shared.setdefault(member, set()).add(r.tag)
    groups = {}
    for member, abstract, r in extra:
        groups.setdefault((r.tag, abstract), []).append((member, r))
    for (tag, abstract), items in groups.items():
        if len(items) < 2 and tag in face_tags:
            continue                                        # one member: it is the face line itself
        k_ = {}
        named = []
        for member, r in items:
            n = k_.get(tag, 0)
            k_[tag] = n + 1
            if tag in face_tags and len(shared.get(member, ())) > 1:
                base = next(x.label for x in face if x.tag == tag)
                base = re.sub(r"^total\s+", "", base, flags=re.I)
                label = f"{base[0].upper() + base[1:]}: {member[0].lower() + member[1:]}"
            elif tag in face_tags or "Revenue" in tag or "Sales" in tag:
                label = member
            elif re.match(r"(property|plant|equipment|rental equipment|land|building)", member, re.I) or \
                    not re.search(r"cost|expense", r.label, re.I):
                label = member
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
        out = _insert(out, named, abstract)
    return out


def clean_member(label: str) -> str:
    return re.sub(r"\s*\[member\]$", "", label.strip(), flags=re.I)


def _insert(out: list, named: list, abstract: Optional[str]) -> list:
    """Puts lines that are only members before the first total they complete (the lines since the last total, plus
    these, add up to it; or the last total plus those lines plus these)."""
    first = next((k for k, v in enumerate(named[0].values) if v is not None), None)
    add = sum((r.values[first] or 0.0) for r in named) if first is not None else 0.0
    start = 0
    if abstract:
        start = next((k for k, r in enumerate(out) if r.tag == abstract), 0)
    prev_total, since = None, 0.0
    for k in range(start, len(out)):
        r = out[k]
        v = r.values[first] if first is not None and first < len(r.values) else None
        is_total = r.total or bool(SUBTOTAL_LABEL.match(r.label))
        if is_total and v is not None:
            if _close_to(since + add, v) or (prev_total is not None and _close_to(prev_total + since + add, v)):
                return out[:k] + named + out[k:]
            prev_total, since = v, 0.0
            continue
        if v is not None and not r.tag.endswith("Abstract"):
            since += v
    tot = next((k for k in range(start, len(out)) if out[k].total), len(out))
    return out[:tot] + named + out[tot:]


def _page(cik: int, f: Filing, kind: str, fetch: bool, cache: Path) -> Optional[Page]:
    names = _page_names(cik, f, fetch, cache)
    if kind not in names:
        return None
    text = _get(ARCHIVE.format(cik=cik, acc=f.acc, name=names[kind]), cache / str(cik) / f.acc / names[kind], fetch)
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
SUBTOTAL_LABEL = re.compile(r"^(total\b|gross (profit|margin)|operating (income|loss|profit)|income \(loss\) from "
                            r"operations|(loss|income|earnings) (\(loss\) )?from operations|(net )?(income|earnings|"
                            r"loss)( \(loss\))? (from continuing operations )?before (the )?(provision for |benefit "
                            r"from )?(income )?tax|net (income|"
                            r"earnings|loss)\b|(income|earnings|loss)( \(loss\))? from continuing operations$|"
                            r"operating profit)", re.I)
PER_SHARE = re.compile(r"per share|\(in shares\)|\(in dollars per share\)|weighted|shares outstanding|"
                       r"earnings per|EPS", re.I)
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
    (r"^(RetainedEarnings)", "retained_earnings"),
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
    ltm_plan: object = None                          # the LtmPlan used
    cf: dict = field(default_factory=dict)           # {key: {year: value}} from the cash flow statement, $000s,
    #                                                  as reported (cash out negative): see CF_ROWS
    sources: list = field(default_factory=list)      # the filings used
    problems: list = field(default_factory=list)


def _role(tag: str, label: str, statement: str) -> str:
    name = tag.split("_", 1)[-1].split("#")[0]
    if name.startswith("IncomeLossFromContinuingOperationsBefore"):
        return "subtotal"
    if statement == T.IS and re.search(r"exclud\w* (of )?depreciation|before depreciation", label, re.I):
        return "operating_cost"                     # "Cost of equipment rentals, excluding depreciation"
    if "#" in tag and statement == T.IS and re.match(r"(Revenue|SalesRevenue)", name):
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
    x = re.sub(r",?\s*(net of|less)\b[^,;]*\$[\d,.]+.*$", "", label, flags=re.I)
    x = re.sub(r"\s*\((net of|less)[^)]*\)", "", x, flags=re.I)
    x = re.sub(r",?\s*\$?[\d.]+ par value.*$", "", x, flags=re.I)
    x = re.sub(r";.*$", "", x)
    x = re.sub(r"\s*[—–]\s*([\$\d].*)?$", "", x)          # "Treasury stock at cost—52,258,620 shares at ..."
    x = re.sub(r"\s*\(note \d+\)", "", x, flags=re.I)
    x = re.sub(r",?\s*(\d[\d,]{4,}|none)\b.*$", "", x, flags=re.I)        # share counts: "..., 174,812,044 and ..."
    return T._name(x.strip(" ,"))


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
        for r in rows:
            if not any(v is not None for v in r.values) or PER_SHARE.search(clean(r.label)) or \
                    r.label.endswith("]"):
                continue
            label = clean(r.label)
            lk = T.S._key(label)
            if labels_here.count(lk) > 1:                    # two lines of one name (current and long-term
                label = label + _which(r.tag, label)         # "Senior Notes, net"): tell them apart
                lk = T.S._key(label)
            dup = tags_here.count(r.tag) > 1
            ln = (by_tag.get(r.tag) if r.tag and not dup else None) or by_label.get(lk)
            if ln is not None and id(ln) in filled:
                ln = None
            if ln is None and not any(v is not None and y is not None for v, y in zip(r.values, years)):
                continue                                     # a line only in years a newer 10-K covers
            if ln is None and "#" in r.tag:                  # a member line renamed since ("Vehicle Related
                n_ = r.tag.split("#")[1]                     # Service", later "Vehicle"): same place, same number,
                kind = _role(r.tag, label, statement)        # same kind of line
                ln = next((x for x in lines if getattr(x, "tag", "").endswith("#" + n_) and id(x) not in filled and
                           x.role == kind), None)
            if ln is None and any(T.S._key(x.item) == lk for x in lines):
                label, lk = label + " (2)", lk + " (2)"      # two lines of one name: keep both, apart
            if ln is None:
                after = [x.order for x in lines if x.order > prev]
                ln = T.Line(statement, label, _role(r.tag, label, statement),
                            order=(prev + (min(after) if after else prev + 2)) / 2)
                ln.tag = r.tag
                lines.append(ln)
                if r.tag and not dup:
                    by_tag[r.tag] = ln
                by_label[lk] = ln
            prev = ln.order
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


NET_INCOME = re.compile(r"^net (income|earnings|loss)\b(?!.*(attributable to non|noncontrolling|per share))", re.I)


def _face(rows: list, statement: str) -> list:
    """The statement's own lines: on the income statement, down to net income (the per-share lines and the split
    between owners that some 10-Ks add after it are left out)."""
    if statement != T.IS:
        return rows
    out = []
    for r in rows:
        if PER_SHARE.search(r.label) and not any(v is not None for v in r.values):
            break                                            # the "Earnings per share" heading
        if re.search(r"preferred (stock )?dividends?|series [a-z] preferred|attributable to non", r.label, re.I):
            continue                                         # after net income: owners' shares, not the business
        out.append(r)
        if NET_INCOME.match(r.label) and any(v is not None for v in r.values):
            break
    return out


PPE_TOTAL = re.compile(r"^(total )?(net )?property(, plant)?(,)? and equipment(,)? net$|^total (net )?property|"
                       r"^(total )?(net )?(oil and gas )?properties(, net)?$|^net property|"
                       r"^total (revenue earning |rental )?(vehicles|equipment|fleet)(, net)?$", re.I)


def _revenue_block(lines: list) -> None:
    """Lines above the 10-K's revenue total ('Total operating revenues and other income') are revenue."""
    lines = sorted(lines, key=lambda x: x.order)
    tot = next((x for x in lines if x.role == "subtotal" and (getattr(x, "tag", "").split("_", 1)[-1] == "Revenues" or
                re.match(r"^total [a-z ,]*(revenues?|sales)\b", x.item, re.I))), None)
    if tot is None or not any(x.role == "revenue" and x.order < tot.order for x in lines):
        return
    for x in lines:
        if x.order < tot.order and x.role in ("operating_cost", "other_income"):
            x.role = "revenue"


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
            elif n.startswith("total assets"):
                stage = "cl" if cl else "ncl"
            elif n.startswith("total current liabilities"):
                stage = "ncl"
            elif re.match(r"total liabilities\b(?! and)", n):
                stage = "eq"
            continue
        if stage in ("cl", "ncl") and (ln.role in ("equity", "retained_earnings") or
                                       re.search(r"stockholders|shareholders|noncontrolling|paid-in|common stock",
                                                 n)):
            stage = "eq"
        out[ln.item] = stage
    return out


def _signs(lines: list) -> dict:
    """How each income statement line adds up into the next subtotal: work out, block by block, which signs make
    the lines add up to the subtotal the 10-K shows (costs are shown positive and taken off)."""
    out, start = {}, None
    years = sorted({y for x in lines for y in x.values})
    block = []
    for ln in lines:
        if ln.role != "subtotal":
            if start is None and ln.role == "revenue":
                out[ln.item] = 1
                continue
            block.append(ln)
            continue
        if block and _part_sum(block, ln, years):            # "Total interest expense": a few lines added up
            continue                                         # inside a bigger block; the block goes on
        if block and COST_TOTAL.match(ln.item):              # "Total cost of revenues": a sum of costs, not a
            signs = {}                                       # running total; the costs come off revenue
            _solve([], block, ln, years, signs, positive=True)
            for x in block:
                out[x.item] = -signs[x.item]
            block = []
            continue
        if start is None:                                    # the first subtotal: total revenue or gross profit
            rev = [x for x in lines if x.role == "revenue" and x.order < ln.order]
            if block and rev:
                _solve(rev, block, ln, years, out, base_sum=True)
            else:
                for x in block:
                    out[x.item] = 1
            start, block = ln, []
            continue
        _solve([start], block, ln, years, out)
        start, block = ln, []
    for x in block:                                          # after the last subtotal (e.g. attributable to ...)
        out[x.item] = -1
    return out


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
           positive: bool = False) -> None:
    if not block:
        return
    ys = [y for y in years if y in end.values and all(y in b.values for b in base)]
    target = {y: end.values[y] - sum(b.values[y] * (out.get(b.item, 1) if base_sum else 1) for b in base)
              for y in ys}
    n = len(block)
    best = None
    defaults = [(1 if positive else -1 if x.role != "revenue" else 1) for x in block]
    for mask in range(2 ** min(n, 12)):
        signs = [(-d if (mask >> i) & 1 else d) for i, d in enumerate(defaults[:12])] + defaults[12:]
        err = sum(abs(sum(s * x.values.get(y, 0.0) for s, x in zip(signs, block)) - target[y]) for y in ys)
        flips = bin(mask).count("1")
        if best is None or (err, flips) < best[0]:
            best = ((round(err, 0), flips), signs)
    for s, x in zip(best[1], block):
        out[x.item] = s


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
            if kind == "IS":                                  # 12 months only (some show quarters as well)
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
    _revenue_block(is_lines)
    bs_lines = _merge(found["BS"], T.BS)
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
    st = T.Statements("thousands of US dollars", sorted({y for x in is_lines + bs_lines for y in x.values}),
                      is_lines + bs_lines)
    T._add_up(st)
    out = Fetched(st, sources=[f"{f.form} for the year to {f.period} (filed {f.filed})" for f in used])
    signs = _signs(sorted(is_lines, key=lambda x: x.order))
    for ln in is_lines:
        out.signs[(T.IS, ln.item)] = signs.get(ln.item, -1)
    for ln in bs_lines:
        out.signs[(T.BS, ln.item)] = 1
    for ln in is_lines + bs_lines:
        out.tags[(ln.statement, ln.item)] = getattr(ln, "tag", "")
    _cash_flows(out, cik, tens[:6], year_of, want, fetch, cache)
    _ltm(out, cik, fs, fiscal_ends, fetch, cache)
    return out


CF_ROWS = {  # key: (pattern on the tag, pattern on the label); a row counts when either matches
    "cfo": (r"^NetCashProvidedByUsedInOperatingActivities", r"^net cash (provided by|from|used in)[a-z() ]*operating"),
    "cfi": (r"^NetCashProvidedByUsedInInvestingActivities", r"^net cash (provided by|from|used in)[a-z() ]*investing"),
    "cff": (r"^NetCashProvidedByUsedInFinancingActivities", r"^net cash (provided by|from|used in)[a-z() ]*financing"),
    "capex": (r"^(PaymentsToAcquire(PropertyPlantAndEquipment|ProductiveAssets|OtherPropertyPlantAndEquipment|"
              r"OilAndGas)|PaymentsForCapitalImprovements|PaymentsToExploreAndDevelop)",
              r"^(purchases? of|payments for|additions to|acquisitions? of) [a-z\-, ]*(equipment|property|properties|"
              r"vehicles|fixed assets)|^capital expenditures|^[a-z\-, ]*(vehicles?|capital asset|fleet) expenditures"),
    "asset_sales": (r"^ProceedsFromSale(OfPropertyPlantAndEquipment|OfProductiveAssets|OfOtherPropertyPlant|"
                    r"AndMaturityOfOther)?(?!.*(Investment|Business))",
                    r"^proceeds from (the )?(sales?|disposals?|disposition) of [a-z\-, ]*(equipment|property|"
                    r"properties|vehicles|assets)"),
}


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
        for r in p.rows:
            if "#" in r.tag or r.tag.endswith("Abstract"):
                continue
            name = r.tag.split("_", 1)[-1]
            for key, (tp, lp) in CF_ROWS.items():
                if not (re.match(tp, name) or re.match(lp, r.label, re.I)):
                    continue
                for v, y in zip(r.values, years):
                    if v is None or y is None:
                        continue
                    slot = got.setdefault(key, {}).setdefault(y, {})
                    if f.acc not in slot:
                        slot[f.acc] = 0.0
                    slot[f.acc] += v * p.scale / 1000.0
                break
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
    return (int(period[:4]) - int(fiscal_end[:4])) * 12 + int(period[5:7]) - int(fiscal_end[5:7])


def _quarter_name(fiscal_end: str, period: str) -> str:
    q = max(1, min(3, round(_months(fiscal_end, period) / 3)))
    return f"Q{q} 10-Q for fiscal {int(fiscal_end[:4]) + 1 if fiscal_end[5:7] != '12' else period[:4]} " \
           f"(quarter to {period})"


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


def _ltm(out: Fetched, cik: int, fs: list, fiscal_ends: list, fetch: bool, cache: Path) -> None:
    """The last twelve months: the fiscal year + this year's months so far − the same months last year (from the
    10-Qs ltm_plan names), and the latest 10-Q's balance sheet. It is kept only if it ties out: every line the
    model has is found, the lines add up to the 10-Qs' own net income, and no merger or sale has changed the
    company's size since the 10-K. Otherwise out.ltm stays empty and out.ltm_why says why."""
    last_end = fiscal_ends[-1][:10]
    st = out.statements
    fy = int(last_end[:4])
    plan = ltm_plan(cik, last_end, fetch, cache)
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
    got, totals = {}, {}
    for kind, statement in (("IS", T.IS), ("BS", T.BS)):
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
            for r in rows:
                if PER_SHARE.search(clean(r.label)):
                    continue
                ln = (by_tag.get(r.tag) if r.tag and tags_here.count(r.tag) == 1 else None) or \
                    by_label.get(T.S._key(clean(r.label)))
                if kind == "IS":
                    a_, b_ = r.values[cur], r.values[prior]
                    if a_ is None or b_ is None:
                        continue
                    move = (a_ - b_) * p.scale / 1000.0
                    if (ln is not None and ln.role == "subtotal" and
                            re.match(r"net (income|earnings|loss)", ln.item, re.I)):
                        totals["ni"] = totals.get("ni", 0.0) + move
                    if ln is not None:
                        got[(statement, ln.item)] = got.get((statement, ln.item), 0.0) + move
                else:
                    v = r.values[cur]
                    if v is None:
                        continue
                    if re.match(r"total assets$", clean(r.label), re.I):
                        totals["ta"] = v * p.scale / 1000.0
                    if re.match(r"total liabilities(,)? (and|&)", clean(r.label), re.I):
                        totals["tle"] = v * p.scale / 1000.0
                    if ln is not None:
                        got[(statement, ln.item)] = v * p.scale / 1000.0
    for (statement, item), v in got.items():
        ln = next(x for x in st.lines if x.statement == statement and x.item == item)
        if statement == T.IS:
            if fy in ln.values:
                out.ltm[(statement, item)] = ln.values[fy] + v
        else:
            out.ltm[(statement, item)] = v
    # does it tie out? A line the 10-Qs don't show is taken as unchanged (income statement) or zero (balance
    # sheet); the 10-Qs' own net income and totals then say whether that was right.
    why = []
    lost_is = [x for x in st.of(T.IS) if x.role != "subtotal" and fy in x.values and (T.IS, x.item) not in out.ltm]
    for x in lost_is:
        out.ltm[(T.IS, x.item)] = x.values[fy]
    sec = sections(st.of(T.BS))
    lost_bs = [x for x in st.of(T.BS) if x.role != "subtotal" and (T.BS, x.item) not in out.ltm]
    for x in lost_bs:
        out.ltm[(T.BS, x.item)] = 0.0
    if lost_bs:
        assets = sum(v for (s_, it), v in out.ltm.items() if s_ == T.BS and sec.get(it) in ("ca", "nca"))
        rest = sum(v for (s_, it), v in out.ltm.items() if s_ == T.BS and sec.get(it) in ("cl", "ncl", "eq"))
        if not (totals.get("ta") and abs(assets - totals["ta"]) <= max(1000.0, 0.001 * totals["ta"]) and
                (not totals.get("tle") or abs(rest - totals["tle"]) <= max(1000.0, 0.001 * totals["tle"]))):
            why.append("the 10-Q doesn't show these balance sheet lines: " +
                       ", ".join(x.item for x in lost_bs[:4]) + (" and more" if len(lost_bs) > 4 else ""))
    if lost_is and "ni" not in totals:
        why.append("the 10-Q doesn't show these income statement lines: " +
                   ", ".join(x.item for x in lost_is[:4]) + (" and more" if len(lost_is) > 4 else ""))
    ni_line = next((x for x in reversed(st.of(T.IS)) if x.role == "subtotal" and
                    re.match(r"net (income|earnings|loss)", x.item, re.I) and fy in x.values), None)
    if ni_line is not None and "ni" in totals and not why:
        have = sum(out.ltm.get((T.IS, x.item), 0.0) * out.signs.get((T.IS, x.item), 1)
                   for x in st.of(T.IS) if x.role != "subtotal")
        want = ni_line.values[fy] + totals["ni"]
        if abs(have - want) > max(1000.0, 0.005 * abs(want)):
            why.append(f"its lines add up to {have / 1000:,.0f}mm of net income, not the 10-Q's {want / 1000:,.0f}mm")
    ta_fy = next((x.values.get(fy) for x in st.of(T.BS) if x.role == "subtotal" and
                  re.match(r"total assets", x.item, re.I)), None)
    if totals.get("ta") and ta_fy:
        ratio = totals["ta"] / ta_fy
        if ratio > 1.35 or ratio < 0.7:
            why.append(f"total assets went from {ta_fy / 1000:,.0f}mm at the 10-K to {totals['ta'] / 1000:,.0f}mm "
                       "(a merger, acquisition or sale), so a twelve-month total would mix two different companies")
    if why:
        out.ltm, out.ltm_why = {}, "; ".join(why)
