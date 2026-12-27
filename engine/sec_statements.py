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
        if member is None or not any(v is not None for v in r.values) or _per_share(r.label):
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


SEC_TOTAL = re.compile(r"^(Assets|Liabilities|Liabilities and equity)(, Current)?, Total$", re.I)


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
    prev_total, since, after = None, 0.0, start
    if first is not None:                                    # the total just above the heading these lines sit under
        prev_total = next((r.values[first] for r in reversed(out[:start]) if first < len(r.values) and
                           r.values[first] is not None and (r.total or SUBTOTAL_LABEL.match(r.label))), None)
        if start and out[start].tag == abstract:
            after = start + 1
    for k in range(start, len(out)):
        r = out[k]
        v = r.values[first] if first is not None and first < len(r.values) else None
        is_total = r.total or bool(SUBTOTAL_LABEL.match(r.label))
        if is_total and v is not None:
            if _close_to(since + add, v) or (prev_total is not None and _close_to(prev_total + since + add, v)):
                return out[:k] + named + out[k:]
            if prev_total is not None and abs(add) > 2 and _close_to(prev_total - since - add, v):
                return out[:after] + named + out[after:]     # costs taken off revenue (Charles River): first in the block
            prev_total, since, after = v, 0.0, k + 1
            continue
        if v is not None and not r.tag.endswith("Abstract"):
            since += v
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
    ltm_added: dict = field(default_factory=dict)    # {item: [(name, amount)]}: lines only the 10-Q has, put there
    ltm_plan: object = None                          # the LtmPlan used
    cf: dict = field(default_factory=dict)           # {key: {year: value}} from the cash flow statement, $000s,
    #                                                  as reported (cash out negative): see CF_ROWS
    cf_ltm: dict = field(default_factory=dict)       # {key: value} the same for the last twelve months
    sources: list = field(default_factory=list)      # the filings used
    problems: list = field(default_factory=list)


def _role(tag: str, label: str, statement: str) -> str:
    name = tag.split("_", 1)[-1].split("#")[0]
    if name.startswith(("IncomeLossFromContinuingOperationsBefore", "NetIncomeLossAvailableToCommonStockholders")):
        return "subtotal"
    if statement == T.IS and re.match(r"((net )?(\(?(income|loss|earnings|gain)\)?[ ,]*)+ (from|on) )?(the )?"
                                      r"(disposal of )?discontinued operations", label, re.I):
        return "discontinued"
    if statement == T.IS and T.NOT_DA.search(label):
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
    x = re.sub(r"\s*\((net of|less)[^)]*\)", "", label, flags=re.I)
    x = re.sub(r",?\s*(net of|less)\b[^,;]*\$[\d,.]+.*$", "", x, flags=re.I)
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
            if not any(v is not None for v in r.values) or _per_share(clean(r.label)) or \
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


NET_INCOME = re.compile(r"^(consolidated )?net (income|earnings|loss)\b(?! on\b)(?!.*(attributable to non|noncontrolling|per share))", re.I)


def _face(rows: list, statement: str) -> list:
    """The statement's own lines: on the income statement, down to net income (the per-share lines and the split
    between owners that some 10-Ks add after it are left out)."""
    if statement != T.IS:
        return rows
    out = []
    for r in rows:
        if _per_share(r.label) and not any(v is not None for v in r.values):
            break                                            # the "Earnings per share" heading
        if re.search(r"preferred (stock )?dividends?|series [a-z] preferred|attributable to non", r.label, re.I):
            continue                                         # after net income: owners' shares, not the business
        out.append(r)
        if NET_INCOME.match(r.label) and any(v is not None for v in r.values):
            break
    return out


PPE_TOTAL = re.compile(r"^(total )?(net )?property(, plant)?(,)? and equipment(,)? net$|^total (net )?property|^property[a-z, ]*(at cost|gross)$|"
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
        out[ln.item] = "eq" if ln.role in ("equity", "retained_earnings") else stage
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
        if block and COST_TOTAL.match(ln.item):              # "Total cost of revenues": a sum of costs, not a
            signs = {}                                       # running total; the costs come off revenue
            below = sum(ln.values.values()) < 0              # costs shown negative (Cleveland-Cliffs): they add in
            _solve([], block, ln, years, signs, positive=True)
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
           positive: bool = False) -> float:
    """Fills out with the signs, and gives back what is still missing (the sum over the years)."""
    if not block:
        return 0.0
    ys = [y for y in years if y in end.values and all(y in b.values for b in base)]
    target = {y: end.values[y] - sum(b.values[y] * (out.get(b.item, 1) if base_sum else 1) for b in base)
              for y in ys}
    for x in block:
        out[x.item] = 1 if positive or x.role == "revenue" else -1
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
              r"^property (and equipment )?additions|^investments? in (vehicles|rental (vehicles|equipment)|property)|"
              r"^(purchases? of|payments for|additions to|acquisitions? of) [a-z\-, ]*(equipment|property|properties|"
              r"vehicles|fixed assets)|^capital expenditures|^[a-z\-, ]*(vehicles?|capital asset|fleet) expenditures"),
    "asset_sales": (r"^ProceedsFromSale(OfPropertyPlantAndEquipment|OfProductiveAssets|OfOtherPropertyPlant|"
                    r"AndMaturityOfOther)?(?!.*(Investment|Business))",
                    r"^proceeds (received )?(from|on) (the )?(sales?|disposals?|disposition) of [a-z\-, ]*(equipment|property|"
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
    fresh = {}                                       # income statement lines only the 10-Q has: {tag: [name, move, prior]}
    got, totals, moved, loose = {}, {}, {}, {"ca": [], "nca": [], "cl": [], "ncl": [], "eq": []}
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
            zone = "ca"
            for r in rows:
                if _per_share(clean(r.label)):
                    continue
                ln = (by_tag.get(r.tag) if r.tag and tags_here.count(r.tag) == 1 else None) or \
                    by_label.get(T.S._key(clean(r.label)))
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
                    if re.match(r"(total )?assets$", clean(r.label), re.I):
                        totals["ta"] = v * p.scale / 1000.0
                    if re.match(r"(total )?liabilities\b.* (and|&) .*(equity|deficit|capital)", clean(r.label), re.I):
                        totals["tle"] = v * p.scale / 1000.0
                    if ln is not None:
                        got[(statement, ln.item)] = v * p.scale / 1000.0
                        for k in range(2, len(loose[zone]) + 1):     # its parts were listed above it (Goodyear's
                            if _close_to(sum(x for _, x in loose[zone][-k:]), v * p.scale / 1000.0):   # inventories)
                                del loose[zone][-k:]
                                break
                    name = clean(r.label)
                    if re.match(r"total\b.*\bequity$", name, re.I) and not re.search(r"liabilit", name, re.I):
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
    if lost_is and not moved:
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
        if base is not None or key in ("asset_sales", "share_tax") + PAID_OUT:
            out.cf_ltm[key] = (base or 0.0) + (a or 0.0) - (b or 0.0)


def _cash_rows(p: Page, cols: list) -> dict:
    """{key of CF_ROWS: [the total in each of these columns, $000s]}"""
    whole = {r.tag for r in p.rows if "#" not in r.tag and any(v is not None for v in r.values)}
    hits = [(k, r, False) for r in p.rows for k, pat in FLEET_FLOWS.items() if pat.search(r.tag.split("#")[0])]
    for r in p.rows:
        tag = r.tag.split("#")[0]
        if tag.endswith("Abstract") or ("#" in r.tag and tag in whole):      # parts of a line that is there too
            continue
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
