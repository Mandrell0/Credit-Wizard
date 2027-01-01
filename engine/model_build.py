"""The full model export: CREDIT's underwriting template (December 2026) filled in for any US-listed company.

    gather(facts, segments=None, sofr=None, market=None) -> Build    history, LTM, projections and the reasons
    workbook(build) -> bytes                                         the template with every tab filled in

History comes from the company's own XBRL-tagged 10-K and 10-Q numbers (engine/sec_facts.py), consolidated into
the template's lines the way the app's consolidation guidance does it (engine/statements.py):
  - one-offs (restructuring, impairments, deal costs) stay inside operating costs, as the 10-K reports them, and
    are added back on the Adjusted EBITDA tab; they are projected at zero
  - every line the template has no row for goes into the "other" line of its section, so each total ties to the
    10-K (total assets, operating income, pre-tax profit)
Projections follow the app's projection guidance (statements.METHODS): revenue from the Segment analysis tab
(the app's revenue build when the 10-Ks were read, otherwise growth), costs as a share of revenue, working capital
in days, capex and depreciation through the PP&E schedule, interest through the debt schedule at SOFR + the
company's own spread, SOFR itself from FRED. Each assumption keeps the reason written on the Projection
Explanations tab.

Changes to the template's own formulas (each one fixes a link the blank template leaves open):
  - the tax rate (row 42) now reads the scenario section, as revenue growth and the margins do
  - the working-capital days average two year ends, as the template's balances need, but are worked out from year-end
    days: an average held flat makes the balances jump up one year and down the next
  - the rate on cash can't go below zero
  - the circularity switch is on, so interest is worked out (the workbook calculates iteratively), and the
    interest links fall back to 0 for a moment instead of locking in an error
"""
from __future__ import annotations

import datetime as dt
import io
import json
from copy import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.comments import Comment

from . import downturn
from . import ebitda_adjust
from . import story
from .number_format import accounting
from .sec_facts import fiscal_end
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "credit_model_2026.xlsx"
IN = "Financial model input"
HIST = ["D", "E", "F", "G", "H"]                  # five fiscal years, oldest first
PROJ = ["I", "J", "K", "L", "M"]
LTM = "O"
MONEY = "#,##0_);(#,##0)"
PCT = "0.0%_);\\(0.0%\\);@_)"
DAYS = "#,##0.0_);(#,##0.0)"
BLUE = "FF0000FF"
LONG_RUN_GROWTH = 0.03
MIN_CASH = 200000.0                               # minimum cash ($000s), or the company's own low when it has held less
SOFR_STEP = -0.0025                               # the template's own step for SOFR

# ---------------------------------------------------------------------------------------------- which tags, which line
T = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
                "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense"],
    "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfServices",
             "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"],
    "gross_profit": ["GrossProfit"],
    "rnd": ["ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    "op_income": ["OperatingIncomeLoss"],
    "int_income": ["InvestmentIncomeInterest", "InterestIncomeOther", "InvestmentIncomeInterestAndDividend",
                   "InterestAndOtherIncome"],
    "int_expense": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestAndDebtExpense"],
    "int_net": ["InterestIncomeExpenseNonoperatingNet", "InterestIncomeExpenseNet"],
    "pretax": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
               "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
               "IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign"],
    "tax": ["IncomeTaxExpenseBenefit", "IncomeTaxExpenseBenefitContinuingOperations"],
    "net_income": ["IncomeLossFromContinuingOperations", "NetIncomeLoss", "ProfitLoss"],
    "dna": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
            "DepreciationAmortizationAndAccretionNet", "DepreciationAndAmortizationExcludingAmortizationOfDebtIssuanceCosts"],
    "depreciation": ["Depreciation", "DepreciationNonproduction"],
    "dna_in_cost_of_sales": ["CostOfGoodsAndServicesSoldDepreciationAndAmortization",
                             "CostOfGoodsAndServicesSoldDepreciation"],
    "dna_oil_gas": ["ResultsOfOperationsDepreciationDepletionAmortizationAndAccretion"],
    "amortization": ["AmortizationOfIntangibleAssets"],
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    # balance sheet
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments", "Cash"],
    "st_investments": ["ShortTermInvestments", "MarketableSecuritiesCurrent",
                       "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "lt_securities": ["MarketableSecuritiesNoncurrent", "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent"],
    "receivables": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent"],
    "inventory": ["InventoryNet", "InventoryFinishedGoodsNetOfReserves"],
    "assets_current": ["AssetsCurrent"],
    "ppe": ["PropertyPlantAndEquipmentNet", "PublicUtilitiesPropertyPlantAndEquipmentNet",
            "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization"],
    "dta": ["DeferredIncomeTaxAssetsNet", "DeferredTaxAssetsNetNoncurrent"],
    "assets": ["Assets"],
    "payables": ["AccountsPayableCurrent", "AccountsPayableTradeCurrent", "AccountsPayableAndAccruedLiabilitiesCurrent"],
    "st_debt": ["DebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent", "LongTermDebtCurrent",
                "ShortTermBorrowingsAndCurrentPortionOfLongTermDebt", "SeniorNotesCurrent"],
    "def_rev_current": ["ContractWithCustomerLiabilityCurrent", "DeferredRevenueCurrent"],
    "def_rev_noncurrent": ["ContractWithCustomerLiabilityNoncurrent", "DeferredRevenueNoncurrent"],
    "revolver": ["CommercialPaper", "LineOfCredit", "ShortTermBorrowings"],
    "liabilities_current": ["LiabilitiesCurrent"],
    "lt_debt": ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations",
                "LongTermDebtAndCapitalLeaseObligationsNoncurrent"],
    "dtl": ["DeferredIncomeTaxLiabilitiesNet", "DeferredTaxLiabilitiesNoncurrent"],
    "equity_total": ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "StockholdersEquity"],
    "treasury": ["TreasuryStockValue", "TreasuryStockCommonValue"],
    "retained": ["RetainedEarningsAccumulatedDeficit"],
    "aoci": ["AccumulatedOtherComprehensiveIncomeLossNetOfTax"],
    "debt_total": ["LongTermDebt", "DebtAndCapitalLeaseObligations", "DebtLongtermAndShorttermCombinedAmount",
                   "DebtInstrumentCarryingAmount", "SeniorNotes", "LongTermNotesPayable", "SeniorLongTermNotes"],
    "pension": ["PensionAndOtherPostretirementDefinedBenefitPlansLiabilitiesNoncurrent",
                "PensionAndOtherPostretirementAndPostemploymentBenefitPlansLiabilitiesNoncurrent"],
    "ppe_gross": ["PropertyPlantAndEquipmentGross",
                  "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetBeforeAccumulatedDepreciationAndAmortization"],
    "pension_only": ["DefinedBenefitPensionPlanLiabilitiesNoncurrent"],
    "retiree_health": ["OtherPostretirementDefinedBenefitPlanLiabilitiesNoncurrent"],
    "pension_current": ["PensionAndOtherPostretirementDefinedBenefitPlansCurrentLiabilities"],
    "fin_leases": ["FinanceLeaseLiability", "CapitalLeaseObligations"],
    "fin_leases_c": ["FinanceLeaseLiabilityCurrent", "CapitalLeaseObligationsCurrent"],
    "fin_leases_n": ["FinanceLeaseLiabilityNoncurrent", "CapitalLeaseObligationsNoncurrent"],
    "fin_lease_rate": ["FinanceLeaseWeightedAverageDiscountRatePercent"],
    # cash flow
    "cfo": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "cfi": ["NetCashProvidedByUsedInInvestingActivities", "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations"],
    "cff": ["NetCashProvidedByUsedInFinancingActivities", "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsForCapitalImprovements", "PaymentsToExploreAndDevelopOilAndGasProperties",
              "PaymentsToAcquireOilAndGasPropertyAndEquipment", "PaymentsToAcquireOilAndGasProperty",
              "PaymentsForProceedsFromProductiveAssets", "PaymentsToAcquireOtherPropertyPlantAndEquipment",
              "PaymentsToAcquireMachineryAndEquipment"],          # e.g. Knight-Swift's trucks and trailers
    "deferred_tax_cf": ["DeferredIncomeTaxExpenseBenefit", "DeferredIncomeTaxesAndTaxCredits"],
    "dividends": ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends", "PaymentsOfOrdinaryDividends"],
    "pref_dividends": ["PaymentsOfDividendsPreferredStockAndPreferenceStock"],
    "discontinued": ["IncomeLossFromDiscontinuedOperationsNetOfTax",
                     "IncomeLossFromDiscontinuedOperationsNetOfTaxAttributableToReportingEntity"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "debt_issued": ["ProceedsFromIssuanceOfLongTermDebt", "ProceedsFromIssuanceOfSeniorLongTermDebt",
                    "ProceedsFromIssuanceOfDebt", "ProceedsFromDebtNetOfIssuanceCosts"],
    "debt_repaid": ["RepaymentsOfLongTermDebt", "RepaymentsOfDebt", "RepaymentsOfSeniorDebt",
                    "RepaymentsOfLongTermDebtAndCapitalSecurities"],
    "revolver_net": ["ProceedsFromRepaymentsOfLinesOfCredit", "ProceedsFromRepaymentsOfCommercialPaper",
                     "ProceedsFromRepaymentsOfShortTermDebt"],
    "wc_ar": ["IncreaseDecreaseInAccountsReceivable", "IncreaseDecreaseInReceivables"],
    "wc_inv": ["IncreaseDecreaseInInventories"],
    "wc_other_assets": ["IncreaseDecreaseInPrepaidDeferredExpenseAndOtherAssets", "IncreaseDecreaseInOtherCurrentAssets",
                        "IncreaseDecreaseInPrepaidExpense"],
    "wc_ap": ["IncreaseDecreaseInAccountsPayableAndAccruedLiabilities", "IncreaseDecreaseInAccountsPayable",
              "IncreaseDecreaseInAccountsPayableTrade"],
    "wc_accrued": ["IncreaseDecreaseInAccruedLiabilitiesAndOtherOperatingLiabilities", "IncreaseDecreaseInAccruedLiabilities",
                   "IncreaseDecreaseInOtherOperatingLiabilities", "IncreaseDecreaseInEmployeeRelatedLiabilities"],
    "wc_deferred_rev": ["IncreaseDecreaseInContractWithCustomerLiability", "IncreaseDecreaseInDeferredRevenue"],
    "shares": ["EntityCommonStockSharesOutstanding", "CommonStockSharesOutstanding"],
    "lease_payments": ["OperatingLeasePayments"],
    "new_leases": ["RightOfUseAssetObtainedInExchangeForOperatingLeaseLiability"],
    "sold_business": ["ProceedsFromDivestitureOfBusinessesNetOfCashDivested", "ProceedsFromDivestitureOfBusinesses"],
}
MATURITIES = ["LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",
              "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo",
              "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree",
              "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour",
              "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive"]
# one-offs added back on the Adjusted EBITDA tab: (name, tags; the first tag a year has is used)
ONE_OFFS = [
    ("Restructuring", ["RestructuringCostsAndAssetImpairmentCharges", "RestructuringCharges", "RestructuringCosts"]),
    ("Goodwill impairment", ["GoodwillImpairmentLoss"]),
    ("Other impairments", ["AssetImpairmentCharges", "ImpairmentOfIntangibleAssetsExcludingGoodwill",
                           "ImpairmentOfLongLivedAssetsHeldForUse", "ImpairmentOfLongLivedAssetsToBeDisposedOf",
                           "TangibleAssetImpairmentCharges"]),
    ("Acquisition and integration costs", ["BusinessCombinationAcquisitionRelatedCosts",
                                           "BusinessCombinationIntegrationRelatedCosts"]),
]
AMORTIZE = ["FiniteLivedIntangibleAssetsAmortizationExpense" + x for x in
            ("NextTwelveMonths", "YearTwo", "YearThree", "YearFour", "YearFive")]
ALL_TAGS = set(AMORTIZE) | {t for v in T.values() for t in v} | {t for _, v in ONE_OFFS for t in v} | set(MATURITIES)


@dataclass
class Assumption:
    key: str
    label: str
    values: list                      # one per projected year
    why: str
    answered: bool = False            # set by Projection building (engine/questionnaire.py): the model uses it as given


@dataclass
class Build:
    company: str
    ticker: str
    cik: str
    years: list                       # fiscal year-end dates, oldest first (strings)
    ltm_end: str
    hist: dict                        # line -> {column letter: value in $000s (template signs)}
    sources: dict                     # line -> {column: "where it came from"}
    one_offs: list                    # [(name, {col: value})]
    assumptions: dict                 # key -> Assumption
    segments: list                    # [(name, {col: revenue}, [growth per projected year])], Segment analysis columns
    segment_why: str
    sofr: dict                        # column -> SOFR (decimal), history + the first projected year
    sofr_why: str
    outlook: object = None                           # engine/rate_outlook.Outlook, or None
    price: Optional[float] = None
    price_date: str = ""
    shares_mm: Optional[float] = None
    maturities: list = field(default_factory=list)   # debt due in each of the next five years ($000s or None)
    left_out: str = ""                # why the Revenue build given was not used
    rev_build: object = None          # the app's Revenue build (segment_build.Analysis) when the export uses it
    adjust: object = None             # engine/ebitda_adjust.Adjustments: the company's own, for the Adjusted EBITDA tab
    auto_builds: str = ""             # "both" / "costs": made here from the income statement (engine/auto_builds.py)
    cost_build: object = None         # the app's Cost build (cost_build.Costs): it then drives the model's costs
    checks: list = field(default_factory=list)       # (ok, text)
    notes: list = field(default_factory=list)
    ytd: Optional[tuple] = None       # (quarter end, Adj. EBITDA earned so far this fiscal year in $000s) from the 10-Q
    amortize: list = field(default_factory=list)     # the 10-K's own amortization of intangibles, next five years
    ytd_free: Optional[float] = None  # cash from operations less capex and payouts so far this fiscal year, $000s
    break_at: int = 0                 # index in years of the first restated one (_restated_from); 0: none
    rev_long: dict = field(default_factory=dict)     # {fiscal year: total revenue, $000s}, every year SEC's data has
    own_history: dict = field(default_factory=dict)  # {fiscal year: (like-for-like growth, Adj. EBITDA margin)}
    own_cash: dict = field(default_factory=dict)     # {fiscal year: (capex as a share of revenue, buybacks in $000s)}
    story: object = None                             # engine/story.Story: what the answers do to the whole model
    own_downturn: object = None                      # engine/downturn.Downturn, or None: no real one on record

    @property
    def last_year(self) -> int:
        return int(self.years[-1][:4])


def _k(v) -> Optional[float]:
    return None if v is None else v.value / 1000.0


def _flow(facts, tags, fy_end: str, fy_start: str = "", quarter=None):
    """A flow for the fiscal year ending fy_end, or for the last twelve months when quarter is given."""
    return facts.annual(tags, fy_end) if quarter is None else facts.ltm(tags, fy_start, fy_end, quarter)


def _avg(xs: list) -> Optional[float]:
    """The middle of the years given (the median), so one unusual year doesn't drive the projection."""
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _pct(x: float, d: int = 1) -> str:
    return "n.a." if x is None else f"{x * 100:.{d}f}%"


def _no_double_count(facts, items: dict, fy_end, fy_start, quarter) -> None:
    """SEC's AssetImpairmentCharges includes goodwill, and RestructuringCostsAndAssetImpairmentCharges includes every
    impairment, so a write-down filed under two or three of them is added back once. A total smaller than its part
    was filed separately and is left as it is."""
    def tagged(tag):
        got = _flow(facts, [tag], fy_end, fy_start, quarter)
        return got.value / 1000.0 if got is not None and got.value else None
    gw, other = items.get("Goodwill impairment", 0.0), items.get("Other impairments", 0.0)
    if gw > 0 and other >= gw and tagged("AssetImpairmentCharges") == other:
        other = items["Other impairments"] = other - gw
    both, rest = gw + other, items.get("Restructuring", 0.0)
    if both > 0 and rest >= both and tagged("RestructuringCostsAndAssetImpairmentCharges") == rest:
        items["Restructuring"] = rest - both
    for k in [k for k, x in items.items() if not x]:
        del items[k]


def _own_history(facts, cash: dict = None) -> dict:
    """{fiscal year: (like-for-like revenue growth, Adj. EBITDA margin)}, every year SEC has (engine/downturn.py).
    cash: filled with each year's capex share of revenue and buybacks (engine/story.py)."""
    rows = []
    for end in facts.year_ends(25):
        v, _ = _period(facts, end, end)
        if v is not None and v["revenue"] > 0:
            rows.append((int(fiscal_end(end)[:4]), downturn.like_for_like(facts, T["revenue"], end), v["revenue"],
                         v["ebit"] + v["dna"] + v["sbc"] + sum(v["one_offs"].values())))
            if cash is not None:
                cash[rows[-1][0]] = ((v.get("capex") or 0.0) / v["revenue"], max(-(v.get("buybacks") or 0.0), 0.0))
    return downturn.history(rows)


def _whole_dna(facts, fy_end: str, fy_start: str, quarter) -> Optional[float]:
    """The last twelve months' D&A when the 10-Qs show only a part of what the 10-K counts (Organon: $361mm in the
    10-K; its 10-Qs tag only the depreciation). $000s, or None when no part of a fair size is in both."""
    def both(tag):
        a, b = facts.annual(tag, fy_end), facts.ltm(tag, fy_start, fy_end, quarter)
        return (a.value if a else None, b.value if b else None)
    dep, am = both(T["depreciation"]), both(T["amortization"])
    groups = [both([t]) for t in T["dna"]] + [both(T["dna_oil_gas"]), dep, am]
    groups.append((dep[0] + am[0], dep[1] + am[1]) if None not in dep + am else (None, None))
    year = max([a for a, _ in groups if a] + [(dep[0] or 0.0) + (am[0] or 0.0)], default=0.0)
    seen = max(((a, b) for a, b in groups if a and b and b > 0), default=None)
    if not year or seen is None or seen[0] < 0.3 * year:
        return None
    return year * min(max(seen[1] / seen[0], 0.5), 2.0) / 1000.0


def _period(facts, fy_end: str, bs_day: str, fy_start: str = "", quarter=None, use_sga: bool = True,
            use_cogs: bool = True) -> tuple:
    """(values, sources) for one column: every template line in $000s with the template's signs. Flows are the
    fiscal year ending fy_end (or the last twelve months to the quarter); balances are on bs_day."""
    v, src = {}, {}

    def get(key, sign=1.0):
        got = _flow(facts, T[key], fy_end, fy_start, quarter)
        if got is not None:
            src[key] = got.source()
            return sign * got.value / 1000.0
        return None

    rev = get("revenue")
    if rev is None:
        return None, None
    rnd = get("rnd", -1) or 0.0
    pretax = get("pretax")
    tax = get("tax", -1)
    ii = get("int_income") or 0.0
    ie = get("int_expense", -1)
    # a restated year's interest can be under the other tag (Sabre's 2023: 448 as first filed, 397 without the business
    # it sold): the newest filing's figure is on the same basis as the restated revenue
    first = facts.annual(T["int_expense"], fy_end) if quarter is None else None
    for tag, sign in [(t, -1.0) for t in T["int_expense"][:2]] + [(t, 1.0) for t in T["int_net"]]:
        new = facts.annual(tag, fy_end) if first is not None else None
        if new is not None and sign * new.value < 0 and new.filed > first.filed:
            first, ie, src["int_expense"] = new, sign * new.value / 1000.0, new.source()
    if ie is None:
        net = get("int_net")
        ie = min(net, 0.0) if net is not None else 0.0
    ebit = get("op_income")
    if pretax is None:
        ni = get("net_income")
        pretax = (ni or 0.0) - (tax or 0.0)
    if ebit is None:                                        # no operating income line: other income stays at zero
        ebit = pretax - ii - ie
        src["op_income"] = "worked out: pre-tax profit before interest (no operating income line)"
    best = None
    for tag in T["dna"]:                                   # the largest of the D&A tags is the total
        got = _flow(facts, tag, fy_end, fy_start, quarter)
        if got is not None and (best is None or got.value > best.value):
            best = got
    v["dna"] = best.value / 1000.0 if best else 0.0
    if best:
        src["dna"] = best.source()
    # D&A split across tags: depreciation of a rental fleet inside cost of sales, depletion for oil and gas, or
    # depreciation and amortization tagged apart. The largest whole is used; nothing is counted twice
    in_cos = get("dna_in_cost_of_sales")
    if in_cos and in_cos > v["dna"]:                         # the D&A tag left out the cost-of-sales part
        src["dna"] = (src.get("dna", "") + " + " if v["dna"] else "") + src["dna_in_cost_of_sales"]
        v["dna"] += in_cos
    dep_only, am_only, oil = get("depreciation"), get("amortization"), get("dna_oil_gas")
    if (dep_only or 0.0) + (am_only or 0.0) > v["dna"]:
        v["dna"] = (dep_only or 0.0) + (am_only or 0.0)
        src["dna"] = " + ".join(src[k] for k in ("depreciation", "amortization") if k in src)
    if oil and oil > v["dna"]:
        v["dna"], src["dna"] = oil, src["dna_oil_gas"]
    if quarter is not None:
        whole = _whole_dna(facts, fy_end, fy_start, quarter)
        if whole and whole > 1.02 * v["dna"]:
            v["dna"], src["dna"] = whole, "the 10-K's D&A, moved in line with the part of it the 10-Qs show"
    items = {}
    for name, tags in ONE_OFFS:
        got = facts.annual(tags, fy_end) if quarter is None else facts.ltm(tags, fy_start, fy_end, quarter, one_off=True)
        if got is not None and got.value:
            items[name] = got.value / 1000.0
            src["one_off:" + name] = got.source()
    _no_double_count(facts, items, fy_end, fy_start, quarter)
    v["one_offs"] = items
    cogs = get("cogs", -1) if use_cogs else None
    gp = get("gross_profit") if use_cogs else None
    if cogs is None and gp is not None:
        cogs = gp - rev
    if cogs is None:
        # costs reported by type, with no cost of sales: cost of sales is every operating cost except SG&A, D&A
        # and one-offs, so the working-capital days (on cost of sales) still work
        sga_tag = _flow(facts, ["SellingGeneralAndAdministrativeExpense"], fy_end, fy_start, quarter) if use_sga \
            else None
        sga_x = sga_tag.value / 1000.0 if sga_tag else 0.0
        cogs = -(rev - ebit - v["dna"] - sum(items.values()) - sga_x + rnd)
        src["cogs"] = ("worked out: the 10-K has no cost of sales line, so it is every operating cost except "
                       "SG&A, D&A and one-offs")
        v["no_cogs"] = True
    v["revenue"], v["cogs"], v["rnd"] = rev, cogs, rnd
    v["sga"] = ebit - rev - cogs - rnd                    # every other operating cost, D&A and one-offs included
    v["int_income"], v["int_expense"] = ii, ie
    v["other"] = pretax - ebit - ii - ie
    v["tax"] = tax or 0.0
    v["ebit"], v["pretax"] = ebit, pretax
    v["sbc"] = get("sbc") or 0.0
    if quarter is not None and not v["sbc"] and (fy := facts.annual(T["sbc"], fy_end)) is not None:
        v["sbc"], src["sbc"] = fy.value / 1000.0, fy.source()        # the 10-Qs leave it out: the year's own (Cliffs, Ball)
    dep = get("depreciation")
    if dep is None:
        am = get("amortization")
        dep = v["dna"] - (am or 0.0)
    v["depreciation"] = min(dep, v["dna"]) if v["dna"] else dep
    v["capex"] = get("capex") or 0.0
    v["dividends"] = -(get("dividends") or 0.0)
    if "PaymentsOfDividends" not in (src.get("dividends") or "").replace("PaymentsOfDividendsCommonStock", ""):
        pref = get("pref_dividends")                       # Sabre paid only preferred dividends in 2021-2023
        if pref:
            v["dividends"] -= pref
            src["dividends"] = " + ".join(x for x in (src.get("dividends"), src["pref_dividends"]) if x)
    v["discontinued"] = get("discontinued") or 0.0
    v["buybacks"] = -(get("buybacks") or 0.0)
    v["deferred_tax_cf"] = get("deferred_tax_cf") or 0.0
    v["cfo"] = get("cfo")
    v["cfi"], v["cff"] = get("cfi"), get("cff")
    wc_a = [get(k) for k in ("wc_ar", "wc_inv", "wc_other_assets")]
    wc_l = [get(k) for k in ("wc_ap", "wc_accrued", "wc_deferred_rev")]
    found = quarter is None or any(x is not None for x in wc_a + wc_l)        # none in the 10-Q: unknown, not zero
    v["wc_assets"] = -sum(x for x in wc_a if x is not None) if found else None
    v["wc_liabilities"] = sum(x for x in wc_l if x is not None) if found else None
    v["debt_net"] = (get("debt_issued") or 0.0) - (get("debt_repaid") or 0.0)
    v["revolver_net"] = get("revolver_net") or 0.0
    v["lease_payments"] = get("lease_payments")
    for k in ("new_leases", "sold_business", "debt_issued", "debt_repaid"):
        v[k] = get(k)
    end = bs_day

    # balance sheet on the column's last day
    def bal(key, sign=1.0):
        got = facts.instant(T[key], end)
        if got is not None:
            src[key] = got.source()
            return sign * got.value / 1000.0
        return None

    cash = bal("cash") or 0.0
    sti = bal("st_investments") or 0.0
    lts = bal("lt_securities") or 0.0
    ar, inv = bal("receivables") or 0.0, bal("inventory") or 0.0
    ac = bal("assets_current")
    assets = bal("assets")
    if assets is None:
        return v, src                                       # no balance sheet for this column
    ppe, dta = bal("ppe") or 0.0, bal("dta") or 0.0
    v["cash"], v["receivables"], v["inventory"] = cash + sti + lts, ar, inv
    v["other_ca"] = (ac - cash - sti - ar - inv) if ac is not None else 0.0
    v["ppe"], v["dta"] = ppe, dta
    v["other_nca"] = assets - (ac if ac is not None else cash + sti + ar + inv) - ppe - dta - lts
    v["assets"] = assets
    eq = bal("equity_total") or 0.0
    liab = assets - eq                                       # everything that isn't equity (mezzanine equity too)
    lc = bal("liabilities_current")
    ap, std = bal("payables") or 0.0, bal("st_debt") or 0.0
    drc, drn = bal("def_rev_current") or 0.0, bal("def_rev_noncurrent") or 0.0
    rev_ = bal("revolver") or 0.0
    ltd, dtl = bal("lt_debt"), bal("dtl") or 0.0
    note = bal("debt_total")
    if rev_ > 0 and std >= rev_ and ltd and note and abs(std + ltd - note) <= 0.01 * note < std + rev_ + ltd - note:
        std -= rev_                                         # commercial paper is inside short-term debt (Newell's 2022)
    if ltd is None:
        # no long-term debt line tagged on the balance sheet: the debt note's total, less any current portion
        total = bal("debt_total")
        ltd = max((total or 0.0) - std - rev_, 0.0)
        if total:
            src["lt_debt"] = src.get("debt_total", "") + " (the debt note's total, less the current portion)"
    v["payables"], v["st_debt"], v["def_rev"], v["revolver"] = ap, std, drc + drn, rev_
    v["other_cl"] = (lc - ap - std - drc - rev_) if lc is not None else 0.0
    v["lt_debt"], v["dtl"] = ltd, dtl
    v["other_ncl"] = liab - (lc if lc is not None else ap + std + drc + rev_) - ltd - dtl - drn
    tre = -(abs(bal("treasury") or 0.0))
    re_, aoci = bal("retained") or 0.0, bal("aoci") or 0.0
    v["treasury"], v["retained"], v["aoci"] = tre, re_, aoci
    v["common"] = eq - tre - re_ - aoci                    # paid-in capital, common stock and minority interest
    v["equity"] = eq
    v["debt_total_note"] = bal("debt_total")
    # owed to retirees and on finance (capital) leases: from the notes, None when the filing doesn't give them
    v["ppe_gross"] = bal("ppe_gross")
    pen = bal("pension")
    if pen is None:
        parts = [bal("pension_only"), bal("retiree_health")]
        pen = sum(x for x in parts if x is not None) if any(x is not None for x in parts) else None
    now_ = bal("pension_current")
    v["pension"] = None if pen is None and now_ is None else (pen or 0.0) + (now_ or 0.0)
    fl = bal("fin_leases")
    if fl is None:
        parts = [bal("fin_leases_c"), bal("fin_leases_n")]
        fl = sum(x for x in parts if x is not None) if any(x is not None for x in parts) else None
    v["fin_leases"] = fl
    rate = facts.instant(T["fin_lease_rate"], end)
    v["fin_lease_rate"] = rate.value if rate is not None else None
    return v, src


def _add_years(end: str, n: int) -> str:
    """A fiscal year end n years later (Feb 29 becomes Feb 28)."""
    d = dt.date.fromisoformat(end)
    try:
        return d.replace(year=d.year + n).isoformat()
    except ValueError:
        return d.replace(year=d.year + n, day=28).isoformat()


def _cols(years: list) -> list:
    return HIST[len(HIST) - len(years):]


def gather(facts, ticker: str = "", segments=None, sofr=None, market=None, today: Optional[dt.date] = None,
           costs=None, outlook=None) -> Build:
    """Everything the template needs, worked out from the company's filings. segments: the app's revenue build
    (engine/segment_build.Analysis, base case) or None. sofr: a FRED Series of SOFR (daily) or None.
    market: engine/market.MarketValue or None. outlook: engine/rate_outlook.Outlook (the Fed's projections and
    market yields from FRED) or None."""
    today = today or dt.date.today()
    years = facts.year_ends(5)
    if not years:
        raise ValueError("SEC EDGAR has no annual 10-K numbers for this company.")
    cols = _cols(years)
    # costs by type: split out SG&A only if the latest 10-K still reports it, so every year is split the same way
    use_sga = facts.annual(["SellingGeneralAndAdministrativeExpense"], years[-1]) is not None
    use_cogs = facts.annual(T["cogs"] + T["gross_profit"], years[-1]) is not None
    hist, sources = {}, {}
    one_offs = {}
    for col, end in zip(cols, years):
        v, src = _period(facts, end, end, use_sga=use_sga, use_cogs=use_cogs)
        if v is None:
            continue
        for k, x in v.items():
            if k == "one_offs":
                for name, amt in x.items():
                    one_offs.setdefault(name, {})[col] = amt
                continue
            if x is not None:
                hist.setdefault(k, {})[col] = x
        for k, s_ in src.items():
            sources.setdefault(k, {})[col] = s_
    if cols[-1] not in hist.get("revenue", {}):
        raise ValueError(f"SEC EDGAR's data feed has no revenue for {facts.name}'s year to {years[-1]} (foreign "
                         "companies on IFRS and very small companies often have none, and a company that came out of bankruptcy "
                         "during the year reports it in two parts), so a model can't be started from it.")
    fy_start = (dt.date.fromisoformat(years[-1]) - dt.timedelta(days=364)).isoformat()
    quarter = facts.latest_quarter(years[-1])
    ltm_end = quarter[0] if quarter else years[-1]
    v, src = _period(facts, years[-1], ltm_end, fy_start, quarter, use_sga, use_cogs)
    if v is not None:
        for k, x in v.items():
            if k == "one_offs":
                for name, amt in x.items():
                    one_offs.setdefault(name, {})[LTM] = amt
                continue
            if x is not None:
                hist.setdefault(k, {})[LTM] = x
        for k, s_ in src.items():
            sources.setdefault(k, {})[LTM] = s_
    for col in cols + [LTM]:
        hist.setdefault("discontinued", {}).setdefault(col, 0.0)
    # the template's "EBITDA addbacks" line: the one-offs (SBC has its own line)
    hist["addbacks"] = {c: sum(d.get(c, 0.0) for d in one_offs.values()) for c in cols + [LTM]}
    b = Build(facts.name, ticker, str(facts.cik or ""), years, ltm_end, hist, sources,
              sorted(one_offs.items()), {}, [], "", {}, "")
    b.break_at = _restated_from(facts, years)
    b.ytd = _year_to_date(facts, quarter)
    b.ytd_free = _free_so_far(facts, quarter)
    if b.break_at:
        b.notes.append(f"{years[b.break_at][:4]} onward is restated in a later 10-K (a business sold, say) and earlier "
                       "years are not, so growth is measured from there.")
    for end in facts.year_ends(25):                  # back to about 2009: the last recessions, for the downside
        got = facts.annual(T["revenue"], end)
        if got is not None and got.value > 0:
            b.rev_long[int(fiscal_end(end)[:4])] = got.value / 1000.0
    b.own_history = _own_history(facts, b.own_cash)
    b.own_downturn = downturn.worst(b.own_history)
    for tag in MATURITIES:
        got = facts.instant(tag, years[-1])
        b.maturities.append(got.value / 1000.0 if got is not None else None)
    b.amortized = {c: v.value / 1000.0 for c, e in zip(_cols(years), years) if (v := facts.annual(T["amortization"], e)) is not None}
    if (now := facts.ltm(T["amortization"], fy_start, years[-1], quarter)) is not None:
        b.amortized[LTM] = now.value / 1000.0
    b.amortize = [_k(facts.instant(tag, years[-1])) for tag in AMORTIZE]
    _checks(b, facts)
    b.years = [fiscal_end(e) for e in years]         # from here on the fiscal year's name, not SEC's exact date
    if b.ltm_end == years[-1]:
        b.ltm_end = b.years[-1]
    _segments(b, segments)
    if b.segments and b.segments[0][0] != "Total company":         # the Revenue build was used
        b.rev_build = segments
        if costs is not None and getattr(costs, "segments", None):
            b.cost_build = costs
    b.outlook = outlook
    _sofr(b, sofr, today, outlook)
    _assumptions(b)
    if b.rev_build is not None:
        b.segment_why = ("each segment's revenue as in the app's Revenue build (volume × price where the 10-K gives "
                         "them, otherwise growth, with management's guidance where it was read): the Segment "
                         "analysis tab, which links into revenue growth")
    if b.cost_build is not None:
        b.assumptions["gross_margin"].why = (
            "set each year so the model's Adj. EBITDA equals the app's Cost build: the Segment analysis tab's adjusted "
            "EBITDA margin, less D&A, stock-based compensation and addbacks, plus SG&A and R&D, all as shares of "
            "revenue. Change the Cost build's inputs on that "
            "tab and the model's costs follow")
    if market is not None and getattr(market, "price", None):
        b.price, b.price_date, b.shares_mm = market.price, market.price_date, market.shares / 1e6
    else:
        sh = [x for t in T["shares"] for x in facts._f.get(t, [])]
        if sh:
            b.shares_mm = float(max(sh, key=lambda x: (x["end"], x.get("filed", "")))["val"]) / 1e6
    return b


def _checks(b: Build, facts) -> None:
    h = b.hist
    for col, end in zip(_cols(b.years), b.years):
        ni = facts.annual(T["net_income"], end)
        if ni is not None and col in h.get("pretax", {}):
            ours = h["pretax"][col] + h["tax"][col]
            diff = ours - ni.value / 1000.0
            ok = abs(diff) <= max(1000.0, 0.01 * abs(ni.value / 1000.0))
            b.checks.append((ok, f"{end[:4]} net income {ours / 1000:,.0f}mm vs. the 10-K's {ni.value / 1e6:,.0f}mm"
                                 + ("" if ok else f" ({diff / 1000:+,.0f}mm: equity-method income, minority interest "
                                                  "or discontinued operations, which the template leaves out)")))
        for line in ("other_ca", "other_nca", "other_cl", "other_ncl"):
            x = h.get(line, {}).get(col)
            if x is not None and x < -0.01 * abs(h.get("assets", {}).get(col, 1.0)):
                b.checks.append((False, f"{end[:4]} {line.replace('_', ' ')} came out negative ({x / 1000:,.0f}mm): "
                                        "two tags may overlap; check the balance sheet in the 10-K"))
    end, col = b.years[-1], _cols(b.years)[-1]
    note = h.get("debt_total_note", {}).get(col)
    ours = sum(h.get(k, {}).get(col, 0.0) for k in ("st_debt", "revolver", "lt_debt"))
    if note:
        ok = abs(note - ours) <= 0.03 * max(note, 1.0)
        b.checks.append((ok, f"{end[:4]} debt in the model {ours / 1000:,.0f}mm vs. the debt note's "
                             f"{note / 1000:,.0f}mm" + ("" if ok else ": the difference may be current maturities or "
                                                                     "leases the balance sheet doesn't tag separately; "
                                                                     "check the debt lines")))
    capex, dna = h.get("capex", {}).get(col), h.get("dna", {}).get(col)
    if not capex and dna:
        b.checks.append((False, f"{end[:4]} capex not found: the company reports it under a line of its own (a "
                                "rental fleet, for example), which SEC's standard data leaves out. Enter it from the "
                                "10-K's cash flow statement in row 98, and the capex % of revenue in row 119"))
    if not h.get("st_debt", {}).get(col) and note and note - ours > 0:
        b.notes.append("The balance sheet tags no current portion of debt: any is inside other current liabilities.")


def _units(text: str) -> float:
    t = (text or "").lower()
    return 1e6 if "billion" in t else 1000.0 if "million" in t else 1.0 if "thousand" in t else 1000.0


def _year_to_date(facts, quarter) -> Optional[tuple]:
    """(quarter end, operating income + D&A + stock pay so far this fiscal year, $000s), or None if not all tagged."""
    if not quarter:
        return None
    end, start = quarter
    got = [facts.duration(T[k], start, end) for k in ("op_income", "dna", "sbc")]
    if got[0] is None or got[1] is None:
        return None
    return end, sum(x.value for x in got if x is not None) / 1000.0


def _free_so_far(facts, quarter) -> Optional[float]:
    """Cash from operations less capex, dividends and buybacks so far this fiscal year, $000s."""
    if not quarter:
        return None
    end, start = quarter
    got = {k: facts.duration(T[k], start, end) for k in ("cfo", "capex", "dividends", "buybacks")}
    if got["cfo"] is None:
        return None
    return (got["cfo"].value - sum(got[k].value for k in ("capex", "dividends", "buybacks") if got[k])) / 1000.0


def first_year_cash_warning(b, projected: Optional[float]) -> str:
    """The first projected year's free cash flow ($000s) is far above the latest twelve months', or ""."""
    h = b.hist
    cfo, capex, rev = (h.get(k, {}).get(LTM) for k in ("cfo", "capex", "revenue"))
    if projected is None or None in (cfo, capex, rev):
        return ""
    now = cfo - capex
    if projected - now <= 0.015 * rev or projected <= 1.5 * now:
        return ""
    return (f"Check {b.last_year + 1}'s cash: the model projects {projected / 1000:,.0f}mm of free cash flow, against "
            f"{now / 1000:,.0f}mm over the twelve months to {b.ltm_end}. The model can't see one-time cash costs, "
            "pension payments or stock building up, so compare it with management's cash flow guidance.")


def first_year_warning(b, projected: Optional[float]) -> str:
    """The model's first projected year (Adj. EBITDA, $000s) is below what the company already earned in it, or ""."""
    if not b.ytd or projected is None or b.ytd[1] <= 0 or projected >= b.ytd[1]:
        return ""
    return (f"Check {b.last_year + 1}: the model projects {projected / 1000:,.0f}mm of Adj. EBITDA, but the company "
            f"already earned about {b.ytd[1] / 1000:,.0f}mm by {b.ytd[0]} (its 10-Q: operating income + D&A + stock "
            "pay). The projection is probably too low: check the cost shares and one-offs.")


def _restated_from(facts, years: list) -> int:
    """The first of these years whose revenue a later 10-K restated by more than 2%, when the year before was not: the
    two are not the same company (Sabre's 2021-2022 include the hotel business it sold, 2023 on do not). 0 if none."""
    def moved(end):
        got = facts.annual(T["revenue"], end)
        xs = [x for x in facts._f.get(got.tag, []) if x.get("start") and x["end"] == got.end and x["start"] == got.start] \
            if got else []
        first = min(xs, key=lambda x: x.get("filed", ""), default=None)
        return bool(first and float(first["val"]) and abs(got.value / float(first["val"]) - 1) > 0.02)
    try:
        flags = [moved(e) for e in years]
    except (AttributeError, KeyError, ValueError):               # (a stand-in for the facts, in a test)
        return 0
    return next((i for i in range(1, len(flags)) if flags[i] and not flags[i - 1]), 0)


def _segments(b: Build, a) -> None:
    """Up to four segments for the Segment analysis tab, from the app's revenue build; otherwise the whole company
    on one line growing at its recent rate, easing to the long-run rate."""
    seg_cols = ["C", "D", "E", "F", "G"][5 - len(b.years):]
    rev = b.hist["revenue"]
    if a is not None and getattr(a, "segments", None):
        k = _units(a.units)
        first_proj = b.last_year + 1
        segs = [(s.name, s.revenue) for s in a.segments]
        if any(abs(x or 0) > 1e-9 for x in (a.other or {}).values()):
            segs.append(("Other and eliminations", a.other))
        if len(segs) > 4:
            segs = segs[:3] + [("Other segments", {y: sum((r.get(y) or 0) for _, r in segs[3:]) for y in a.years})]
        out = []
        ok = True
        for name, r in segs:
            vals = {}
            for c, end in zip(seg_cols, b.years):
                y = int(end[:4])
                if r.get(y) is None and y == b.last_year:
                    ok = False
                vals[c] = (r.get(y) or 0.0) * k
            g = []
            for i in range(5):
                y = first_proj + i
                prev = r.get(y - 1)
                g.append((r.get(y) / prev - 1) if r.get(y) is not None and prev else 0.0)
            out.append((name, vals, g))
        c, hc = seg_cols[len(b.years) - 1], _cols(b.years)[-1]             # the year the projections start from
        totals_ok = hc not in rev or abs(sum(v[c] for _, v, _ in out) - rev[hc]) <= 0.02 * abs(rev[hc])
        if ok and totals_ok:
            b.segments = out
            b.segment_why = ("each segment grows as in the app's Revenue build (volume × price where the 10-K gives "
                             "them, otherwise growth, with management's guidance where it was read)")
            return
        ours, last = (sum(v[c] for _, v, _ in out)) / 1000, b.last_year
        b.left_out = (f"your Revenue Build has no {last} revenue for every segment, and the model starts from {last}: add the {last} 10-K"
                      if not ok else f"your Revenue Build has {last} revenue of ${ours:,.0f}mm and the 10-K has ${rev[hc] / 1000:,.0f}mm")
        b.notes.append("The Revenue build's segments don't add up to this company's 10-K revenue in the last year (or the "
                       "build was made for another company), so the Segment analysis tab uses the whole company on "
                       "one line.")
    cols = _cols(b.years)
    ys = [rev.get(c) for c in cols]
    n = min(3, len(ys) - 1)
    if 0 < b.break_at < len(ys) - 1:                 # not across a year whose business isn't the same one
        n = min(n, len(ys) - 1 - b.break_at)
    cagr = (ys[-1] / ys[-1 - n]) ** (1 / n) - 1 if n > 0 and ys[-1 - n] and ys[-1] and ys[-1 - n] > 0 else 0.0
    start = _clamp(cagr, -0.05, 0.12)
    g = [start + (LONG_RUN_GROWTH - start) * i / 4 for i in range(5)]
    known = _year_so_far(b)
    if known is not None:
        g[0] = first_year(known, start, quarters_out(b))  # only the starting level moves: later years keep their rates
    b.segments = [("Total company", {c: rev.get(hc, 0.0) for c, hc in zip(seg_cols, cols)}, g)]
    span = f"{int(b.years[-1 - n][:4])}-{b.last_year}" if n > 0 else str(b.last_year)
    if known is not None:
        out_ = quarters_out(b)
        how = (f"the last twelve months (to {b.ltm_end}), {_pct(known)} on {b.last_year}, with a business bought this year" if abs(known) > 0.25 else
               f"{_pct(g[0])} on {b.last_year}: the {out_} quarter{'s' if out_ > 1 else ''} already reported (to {b.ltm_end}), and the "
               f"other {4 - out_} projected between their pace and the company's own growth rate (the last twelve months: {_pct(known)})")
        b.segment_why = (f"{b.last_year + 1}: {how}. Later years start from the {n}-year "
                         f"growth rate of {_pct(cagr)} a year ({span})"
                         + (f", capped at {_pct(start)}" if start != cagr else "")
                         + f", {'held at' if abs(start - LONG_RUN_GROWTH) < 0.0005 else 'easing to'} {_pct(LONG_RUN_GROWTH)} (about long-run nominal GDP growth) by "
                           f"{b.last_year + 5}. Read the 10-Ks in the first tab for a segment build instead")
        return
    b.segment_why = (f"the {n}-year revenue growth rate of {_pct(cagr)} a year ({span})"
                     + (f", from the first year without the business sold since" if 0 < b.break_at < len(ys) - 1 else "")
                     + (f", capped at {_pct(start)}" if start != cagr else "")
                     + f", {'held at' if abs(start - LONG_RUN_GROWTH) < 0.0005 else 'easing to'} {_pct(LONG_RUN_GROWTH)} (about long-run nominal GDP growth) by "
                       f"{b.last_year + 5}. Read the 10-Ks in the first tab for a segment build instead")


def first_year(known: Optional[float], own: float, quarters: int) -> float:
    """The first projected year's growth: the quarters already reported as they are, and only the ones still to come projected. Those
    start from the line's own rate (own) and lean to the pace of the reported quarters, more with each one out. known: the last
    twelve months over the last fiscal year. A business bought this year (more than 25%) stays at the last twelve months."""
    if known is None or quarters <= 0 or abs(known) > 0.25:
        return own if known is None or quarters <= 0 else known
    done = quarters / 4
    pace = _clamp(known / done, -0.25, 0.25)
    return known + (1 - done) * (own + (pace - own) * done)


def _year_so_far(b: Build) -> Optional[float]:
    """This year's growth from what is already reported: the last twelve months over the last fiscal year is the
    months reported plus last year's remaining ones. After a jump of more than 25% only when total
    assets are the same company's (0.5 to 2 times, sec_statements' own limit for the twelve months): Sunoco's year with Parkland was
    projected at half of what it had already sold. With a bigger jump the balance sheet can't follow, so nor does revenue."""
    last, now = b.hist["revenue"].get(_cols(b.years)[-1]), b.hist["revenue"].get(LTM)
    if not last or not now or last <= 0:
        return None
    days = (dt.date.fromisoformat(b.ltm_end[:10]) - dt.date.fromisoformat(b.years[-1][:10])).days
    g = now / last - 1
    was, now = b.hist.get("assets", {}).get(_cols(b.years)[-1]), b.hist.get("assets", {}).get(LTM)
    same = bool(was and now and 0.5 <= now / was <= 2.0) and -0.5 <= g <= 1.5
    return g if 60 <= days <= 300 and (abs(g) <= 0.25 or same) else None


def _fy_average(s, start: str, end: str) -> Optional[float]:
    xs = [v for k, v in s.obs.items() if start <= k <= end]
    return sum(xs) / len(xs) / 100.0 if len(xs) >= 150 else None


def _sofr(b: Build, s, today: dt.date, outlook=None) -> None:
    if s is None or not s.obs:
        b.sofr_why = "SOFR could not be fetched from FRED: the template's own SOFR row is kept"
        return
    if b.ltm_end:
        a = _fy_average(s, (dt.date.fromisoformat(b.ltm_end[:10]) - dt.timedelta(days=364)).isoformat(), b.ltm_end[:10])
        if a is not None:
            b.sofr[LTM] = a
    if outlook is not None:                          # the Fed's projections: each year's own SOFR
        from . import rate_outlook as ro
        ends = list(b.years) + [_add_years(b.years[-1], n) for n in range(1, 6)]
        got = ro.fiscal_sofr(s, outlook, ends, today)
        for col, end in zip(_cols(b.years) + PROJ, ends):
            if got.get(end) is not None:
                b.sofr[col] = got[end]
        path = ", ".join(f"{y}: {v:.2f}%" for y, v in sorted(outlook.sep.items()))
        b.sofr_why = (
            "history: SOFR's average over each fiscal year (FRED, series SOFR). Projected years: the average SOFR "
            "expected over each fiscal year, from the Fed's own projections of where its rate will be at each "
            f"year-end (FOMC Summary of Economic Projections of {outlook.sep_date}, median; FRED FEDTARMD: {path}; "
            f"longer run {outlook.long_run:.2f}%, FEDTARMDLR), joined by straight lines from today's target range "
            f"midpoint ({outlook.mid_now:.3f}%), plus SOFR's gap to that midpoint since the Fed last moved "
            f"({ro.sofr_gap(s, outlook) * 100:+.0f} basis points). Days already past use actual SOFR")
        return
    for col, end in zip(_cols(b.years), b.years):
        start = (dt.date.fromisoformat(end) - dt.timedelta(days=364)).isoformat()
        a = _fy_average(s, start, end)
        if a is not None:
            b.sofr[col] = a
    d, last = s.latest()
    b.sofr["I"] = last / 100.0
    b.sofr_why = (f"history: SOFR's average over each fiscal year (FRED, series SOFR); {b.last_year + 1}: SOFR on "
                  f"{d} ({last:.2f}%), then down {abs(SOFR_STEP) * 100:.2f}% a year as the template assumes")


def _ratio(num: dict, den: dict, cols: list, sign: float = 1.0) -> list:
    return [sign * num[c] / den[c] if c in num and den.get(c) else None for c in cols]


def capex_slowed(b: Build) -> Optional[tuple]:
    """(last year's capex and the middle of three years, as shares of revenue) when a building programme has ended: last
    year's share is under 60% of the middle one, and the last twelve months are no higher than about last year's. Else
    None. Churchill Downs built casinos until 2024 (20% to 27% of revenue; 9% in 2025, 7% since): the middle year had it
    build at that pace for ever, and borrow to do it."""
    h, cols = b.hist, _cols(b.years)
    share = {c: h["capex"][c] / h["revenue"][c] for c in cols[-3:] + [LTM] if h["capex"].get(c) and h["revenue"].get(c)}
    if len(share) < 4 or not all(c in share for c in cols[-3:]):
        return None
    now, mid = share[cols[-1]], _avg([share[c] for c in cols[-3:]])
    return (now, mid) if now < 0.6 * mid and share[LTM] <= 1.15 * now else None


def capex_assumptions(b: Build) -> None:
    """Capex and depreciation against it, from the years whose capex is known (run again once the 10-K's own cash
    flow statement has filled the years SEC's data feed misses: engine/model_fit.py)."""
    h, cols = b.hist, _cols(b.years)
    last3 = cols[-3:]
    yrs = f"{int(b.years[-len(last3)][:4])}-{b.last_year}"
    rev = h["revenue"]

    def add(key, label, value, why):
        b.assumptions[key] = Assumption(key, label, value if isinstance(value, list) else [value] * 5, why)

    cx_years = [c for c in last3 if h["capex"].get(c)]
    capex = _avg(_ratio(h["capex"], rev, cx_years)) or 0.0
    if len(cx_years) == len(last3):
        add("capex", "Capex % of revenue", capex, f"held at the middle of {yrs}'s share of revenue, {_pct(capex)}, "
                                                 "so one year of unusual spending doesn't drive it")
    elif cx_years:
        got = ", ".join(b.years[cols.index(c)][:4] for c in cx_years)
        add("capex", "Capex % of revenue", capex, f"held at the middle of the years whose capex is tagged ({got}), "
                                                 f"{_pct(capex)}. Check it against the 10-K's cash flow statement")
    else:                                                # zero capex would wipe out depreciation too (Avis)
        capex = _avg(_ratio(h["depreciation"], rev, last3)) or 0.0
        add("capex", "Capex % of revenue", capex,
            f"no capex found in any recent year, so it is set equal to depreciation ({_pct(capex)} of revenue): check it "
            "against the 10-K's cash flow statement" if capex else
            "not tagged in any recent year: enter it from the 10-K's cash flow statement")
    dep = h["depreciation"].get(cols[-1], 0.0)
    cx = h["capex"].get(cols[-1], 0.0)
    if cx:
        r = _avg([x for x in (h["depreciation"].get(c, 0.0) / h["capex"][c] for c in cx_years) if x > 0]) or 1.0
        add("dep_capex", "PP&E depreciation % of capex", r,
            f"held at the middle of {yrs}'s ratios ({_pct(r)}; {b.last_year}: {_pct(dep / cx)}), so one year of faster "
            "write-offs or unusual spending doesn't set it")
    else:
        with_cx = [c for c in last3 if h["capex"].get(c)]
        r = _avg([h["depreciation"].get(c, 0.0) / h["capex"][c] for c in with_cx]) if with_cx else None
        add("dep_capex", "PP&E depreciation % of capex", r or 1.0,
            (f"the middle of the years with capex ({_pct(r)}): {b.last_year}'s capex isn't tagged" if r else
             "100%, depreciation equal to capex: no year's capex is tagged to measure it"))
    slow = capex_slowed(b)
    if slow:                                             # both from last year: they belong together
        add("capex", "Capex % of revenue", slow[0],
            f"held at {b.last_year}'s share of revenue, {_pct(slow[0])}: spending has come down from {_pct(slow[1])}, the "
            f"middle of {yrs}, and the last twelve months are no higher. Raise it if the company plans new projects")
        add("dep_capex", "PP&E depreciation % of capex", dep / cx,
            f"{b.last_year}'s ratio ({_pct(dep / cx)}), the same year the capex share comes from")


def payout_assumptions(b: Build) -> None:
    """Dividends and buybacks against net income (run again once the 10-K's own cash flow statement has shown every
    payment to the owners: engine/model_fit.py). b.steady_dividend: a dividend paid every year that is more than net
    income (a REIT's: Iron Mountain) grows with revenue instead."""
    h, last3 = b.hist, _cols(b.years)[-3:]
    yrs = f"{int(b.years[-len(last3)][:4])}-{b.last_year}"
    net = {c: h["pretax"].get(c, 0.0) + h["tax"].get(c, 0.0) for c in last3}
    good = [c for c in last3 if net[c] > 0]              # a payment can't be measured against a loss (Sirius's 2024)
    ni = sum(net[c] for c in good)
    paid = [-h["dividends"].get(c, 0.0) for c in last3]
    div, bb = sum(-h["dividends"].get(c, 0.0) for c in good or last3), -sum(h["buybacks"].get(c, 0.0) for c in good or last3)
    if good and len(good) < len(last3):
        yrs += ", the years with a profit"
    b.steady_dividend = min(paid) > 0 and max(paid) <= 1.5 * min(paid) and div > ni
    pay = min(max(div / ni, 0.0), 5.0 if b.steady_dividend else 1.0) if ni > 0 else 0.0
    now = -h["dividends"][LTM] if LTM in h["dividends"] else paid[-1]
    lately = paid[-2:] + [now]
    # paid through losses (Newell: $118mm, $120mm and $127mm after a cut in 2023), or begun last year (Match Group:
    # $186mm in 2025, none before): a share of three years' net income would lose it
    kept = not b.steady_dividend and ni <= 0 and min(lately) > 0 and max(lately) <= 1.5 * min(lately)
    begun = (not b.steady_dividend and len(paid) == 3 and paid[-1] > 0 and max(paid[:-1]) <= 0.05 * paid[-1]
             and paid[-1] / 1.5 <= now <= 1.5 * paid[-1])
    if kept or begun:
        b.steady_dividend = True
        if net[last3[-1]] > 0:
            pay = min(paid[-1] / net[last3[-1]], 1.0)
    before = paid[:-1]
    cut = (len(before) == 2 and min(before) > 0 and max(before) <= 1.5 * min(before) and ni > 0 and not b.steady_dividend
           and 0 <= min(now, paid[-1]) < 0.6 * min(before))      # Organon: $296mm in 2024, $88mm in 2025, $21mm since
    if cut:
        now = min(now, paid[-1])
        pay = min(now * len(good) / ni, 1.0)
    rep = min(max(bb / ni, 0.0), 1.0) if ni > 0 else 0.0
    # what was paid in one good year and has stopped since is not a habit (Avis: $951mm of buybacks and a $355mm
    # dividend in 2023, next to nothing in 2024 and 2025)
    stopped = pay > 0 and len(paid) == 3 and max(paid[-1], paid[-2], now) <= 0.05 * max(paid)
    if stopped:
        pay = 0.0
    bbs = [-h["buybacks"].get(c, 0.0) for c in last3]
    bb_now = -h["buybacks"][LTM] if LTM in h["buybacks"] else bbs[-1]
    slowed = rep > 0 and len(bbs) == 3 and max(bbs[-1], bbs[-2], bb_now) < 0.3 * bbs[0]
    if slowed:
        rep = min(max(bbs[-1], bbs[-2], bb_now) * len(good) / ni, rep)

    def add(key, label, value, why):
        b.assumptions[key] = Assumption(key, label, [-value if value else 0.0] * 5, why)
    if kept or begun:
        why = (f"{now / 1000:,.0f}mm over the latest twelve months and {paid[-1] / 1000:,.0f}mm in {b.last_year}, " +
               ("paid even in years with a loss" if kept else "its first year of dividends") +
               ": last year's dollars, growing with revenue")
    elif b.steady_dividend:
        why = (f"more than net income in {yrs}" + (f" ({_pct(div / ni)} of it)" if ni > 0 else "") +
               ", as a REIT's or a pipeline company's often is: last year's dollars, growing with revenue")
    elif cut:
        why = (f"the dividend was cut: {now / 1000:,.0f}mm over the latest twelve months against about "
               f"{sum(before) / 2000:,.0f}mm a year before, so the new level is held ({_pct(pay)} of net income)")
    elif stopped:
        why = f"none: the last dividend of any size was in {b.years[-3][:4]}, and none has been paid since"
    elif pay:
        why = f"the dividends ÷ net income ({yrs}), {_pct(pay)}"
        if div > ni:
            why += ": one-time dividends took it above net income, so it is held at all of net income"
    else:
        why = "N/A: no dividends" if not div else f"none: net income was a loss over {yrs}"
    add("payout", "Dividends % of net income", pay, why)
    quarters = quarters_out(b)
    ni_now = (h["pretax"].get(LTM) or 0.0) + (h["tax"].get(LTM) or 0.0)
    near = rep if slowed or not rep or quarters < 2 or ni_now <= 0 or LTM not in h["buybacks"] else min(bb_now / ni_now, 1.0)
    add("buybacks", "Repurchases % of net income", rep,
        ("N/A: no share buybacks" if not bb else f"none: net income was a loss over {yrs}") if not rep else
        (f"held near the {max(bbs[-1], bbs[-2], bb_now) / 1000:,.0f}mm bought back lately, not {b.years[-3][:4]}'s "
         f"{bbs[0] / 1000:,.0f}mm" if slowed else f"the buybacks ÷ net income ({yrs}), {_pct(rep)}") + ": buybacks are discretionary, so a "
        "cautious case can set this to zero")
    rising = near > rep and paid_more(bbs, ni, len(good), rep)
    path = [near] * 5 if rising and quarters >= 3 else toward(near, rep, quarters)      # more is bought back as cash grows
    if abs(path[0] - rep) > 0.005:
        A = b.assumptions["buybacks"]
        A.values = [-x if x else 0.0 for x in path]
        A.why = (f"held at the last twelve months' share of net income, {_pct(near)}: the company has been buying back more than its "
                 f"usual {_pct(rep)}. Buybacks are discretionary, so a cautious case can set this to zero" if path[-1] == near else
                 f"{b.last_year + 1} leans to the last twelve months ({_pct(near)} of net income), then it eases to {A.why}")


def paid_more(bbs: list, ni: float, n: int, usual: float) -> bool:
    """Last year's buybacks were above the usual share of an average year's profit too: the step up is not one odd quarter."""
    return bool(n) and ni > 0 and bbs[-1] > usual * ni / n


def quarters_out(b: Build) -> int:
    """How many quarters of the first projected year are already reported."""
    if not getattr(b, "ltm_end", "") or LTM not in b.hist.get("revenue", {}):
        return 0
    days = (dt.date.fromisoformat(b.ltm_end[:10]) - dt.date.fromisoformat(b.years[-1][:10])).days
    return max(0, min(3, round(days / 91.3)))


def toward(now: float, usual: float, quarters: int) -> list:
    """A projected share by year. The first year takes the last twelve months' share for the quarters already out and the usual one for
    those still to come (fewer than two out: the usual level); the next two years ease back to the usual level."""
    first = usual + (now - usual) * (min(quarters, 3) / 4 if quarters >= 2 else 0)
    return [first, usual + (first - usual) * 2 / 3, usual + (first - usual) / 3, usual, usual]


def installment(b: Build, debt: float, current: float) -> float:
    """What a term loan pays off every year (Clean Harbors: 1%, $12.6mm): it goes on after the loan is refinanced."""
    due = [x for x in b.maturities if x]
    low = min(due, default=0.0)
    if low and sum(x <= 1.5 * low for x in due) >= 3 and low <= 0.03 * debt:
        return low
    past = [getattr(b, "hist", {}).get("st_debt", {}).get(c) or 0.0 for c in _cols(getattr(b, "years", None) or [""] * 5)[-3:]]
    return current if len(past) == 3 and 0 < max(past) <= 2 * min(past) and current <= 0.03 * debt else 0.0


def _assumptions(b: Build) -> None:
    h, cols = b.hist, _cols(b.years)
    last3 = cols[-3:]
    yrs = f"{int(b.years[-len(last3)][:4])}-{b.last_year}"
    A = b.assumptions
    rev = h["revenue"]

    def add(key, label, value, why):
        A[key] = Assumption(key, label, value if isinstance(value, list) else [value] * 5, why)

    gm = _avg(_ratio({c: rev[c] + h["cogs"].get(c, 0.0) for c in last3 if c in rev}, rev, last3))
    if h.get("no_cogs"):
        add("gross_margin", "Gross margin", gm, f"held at the middle of {yrs}'s, {_pct(gm)}. The 10-K "
                                                "reports costs by type with no cost of sales, so cost of sales here is "
                                                "every operating cost except SG&A, D&A and one-offs")
    else:
        add("gross_margin", "Gross margin", gm, f"held at the middle of {yrs}'s gross margins, {_pct(gm)}")
    rnd = _avg(_ratio(h["rnd"], rev, last3, -1)) or 0.0
    add("rnd", "R&D % of revenue", rnd, "N/A: the company reports no R&D" if not rnd else
        f"held at the middle of {yrs}'s share of revenue, {_pct(rnd)}")
    running = {c: h["sga"][c] + h["addbacks"].get(c, 0.0) for c in last3 if c in h["sga"]}
    sga = _avg(_ratio(running, rev, last3, -1)) or 0.0
    add("sga", "SG&A % of revenue", sga,
        f"held at the middle of {yrs}'s share of revenue, {_pct(sga)}. It holds every operating cost "
        "the template has no line for, D&A included. One-offs (restructuring, impairments, deal costs) are taken out "
        "first: they are projected at zero, as they should not repeat")
    other = h["other"].get(cols[-1], 0.0)
    add("other", "Other expense % of revenue", [None] * 5,
        f"held flat at {b.last_year}'s amount ({other / 1000:,.1f}mm), as the template does: other income and "
        "expense below operating profit")
    taxes = sum(-h["tax"].get(c, 0.0) for c in last3)
    pre = sum(h["pretax"].get(c, 0.0) for c in last3)
    rate = taxes / pre if pre > 0 else None
    if rate is None or not 0.10 <= rate <= 0.35:
        add("tax", "Effective tax rate", 0.25, f"25%, about the US federal 21% plus state taxes: the company's own "
                                               f"rate ({yrs}) " + ("isn't meaningful (losses before tax)" if rate is
                                               None else f"of {_pct(rate)} is outside a normal 10-35% range"))
    else:
        add("tax", "Effective tax rate", rate, f"the {len(last3)}-year effective tax rate ({yrs}): taxes ÷ pre-tax "
                                               f"profit = {_pct(rate)}")
    capex_assumptions(b)
    other_da = {c: h["dna"][c] - h["depreciation"].get(c, 0.0) for c in last3 if c in h["dna"]}
    oda = _avg(_ratio(other_da, rev, last3)) or 0.0
    add("other_da", "Other D&A % of revenue", oda, f"amortization of intangibles and other D&A, held at the "
                                                   f"middle of {yrs}'s share of revenue, {_pct(oda, 2)}")
    payout_assumptions(b)
    for key, num, den, label in (("dso", "receivables", "revenue", "Days sales outstanding"),
                                 ("dio", "inventory", "cogs", "Days inventory outstanding"),
                                 ("dpo", "payables", "cogs", "Days payable outstanding")):
        xs = []
        for i, c in enumerate(cols[1:], 1):
            p = cols[i - 1]
            d = h[den].get(c)
            if d and c in h[num] and p in h[num]:
                xs.append(365 * (h[num][c] + h[num][p]) / 2 / abs(d))
        xs = xs[-3:]
        val = _avg(xs) or 0.0
        add(key, label, val, f"held at the middle of the last {len(xs)} years ({val:,.1f} days), as the template "
                             "measures it"
            if val else "N/A")
    cash = h["cash"].get(LTM, h["cash"].get(cols[-1], 0.0))
    low = min([cash] + [h["cash"][c] for c in cols if h["cash"].get(c)])
    add("min_cash", "Minimum cash", min(low, MIN_CASH),
        (f"{MIN_CASH / 1000:,.0f}mm, the usual minimum" if low >= MIN_CASH else
         f"the least cash it has held, {low / 1000:,.0f}mm (under the usual {MIN_CASH / 1000:,.0f}mm)") +
        ". It is a floor, not a forecast: cash above it builds up or is used, and only below it is the revolver drawn")
    debt = {c: sum(h.get(k, {}).get(c, 0.0) for k in ("st_debt", "lt_debt", "revolver")) for c in cols}
    last, prev = cols[-1], cols[-2] if len(cols) > 1 else cols[-1]
    avg_debt = (debt[last] + debt[prev]) / 2
    implied = -h["int_expense"].get(last, 0.0) / avg_debt if avg_debt else None
    s = b.sofr.get(last)
    if implied and 0.01 < implied < 0.20:
        add("debt_rate", "Interest rate on debt", implied,
            f"held at {b.last_year}'s interest ÷ average debt, {_pct(implied, 2)}: most bonds pay a fixed rate. If "
            "the debt is mostly floating-rate term loans, tie it to SOFR plus the loans' margin instead")
    else:
        rate = (s or 0.04) + 0.02
        add("debt_rate", "Interest rate on debt", rate,
            f"SOFR + 2% ({_pct(rate, 2)}), the template's own spread: the 10-K's interest expense "
            f"({_pct(implied or 0.0, 2)} of average debt) doesn't give a usable rate. Check the debt note")
        b.checks.append((False, f"{b.last_year} interest expense is {_pct(implied or 0.0, 2)} of average debt: the "
                                "company may report some of it in operating costs (fleet or vehicle interest). "
                                "Check the interest rate in row 192"))
    ii = h["int_income"].get(last, 0.0)
    avg_cash = (h["cash"].get(last, 0.0) + h["cash"].get(prev, 0.0)) / 2
    on_cash = ii / avg_cash if avg_cash else 0.0
    if not ii or s is None:
        add("cash_spread", "Rate on cash vs. SOFR", 0.0, "cash earns SOFR: the 10-K gives no interest income to "
                                                         "measure it by")
    else:
        cs = _clamp(on_cash - s, -s, 0.0)
        add("cash_spread", "Rate on cash vs. SOFR", cs,
            f"{b.last_year}'s interest income ÷ average cash ({_pct(on_cash, 2)}) vs. SOFR: {_pct(cs, 2)}, held")
    add("revolver_draw", "Discretionary revolver borrowing", 0.0, "none: the revolver is only drawn when cash falls "
                                                                  "below the minimum")
    add("amortization", "Debt amortization % of debt", 0.0, "none: the maturities below are refinanced. Add "
                                                            "scheduled term loan payments here")
    owed = h.get("lt_debt", {}).get(LTM)
    big = abs((h.get("assets", {}).get(LTM) or 0.0) / (h.get("assets", {}).get(last) or 1.0) - 1) >= 0.12
    debt_path(b, h["lt_debt"].get(last, 0.0), h["st_debt"].get(last, 0.0),
              None if owed is None or big else owed + h["st_debt"].get(LTM, 0.0),
              hold=(h["st_debt"].get(last, 0.0) / h["lt_debt"][prev]) if h["lt_debt"].get(prev) else 0.0)


def debt_path(b: Build, beg: float, prev_cp: float, now: Optional[float] = None, dues: Optional[list] = None,
              hold: float = 0.0, fifth: float = 0.0) -> None:
    """Issuance and current portion of debt, as shares of long-term debt. beg and prev_cp: long-term and current debt at
    the last year-end. now: debt on the newest 10-Q's balance sheet; when it moved by more than 3%, the first projected
    year ends there (Match Group repaid $424mm of notes in June 2026: refinancing them on paper kept debt that is
    gone). dues: what falls due in each of the five years after the first projected one, from the 10-Q's own list of
    bonds; without it, the 10-K's maturity schedule, and fifth: what the list of bonds has due a year after it ends."""
    A = b.assumptions

    def add(key, label, value, why):
        A[key] = Assumption(key, label, value, why)
    was = beg + prev_cp
    moved = now is not None and now > 0 and was > 0 and abs(now / was - 1) > 0.03
    b.debt_start = now / was if moved else 1.0              # where the first projected year starts from (_new_debt)
    net = getattr(b, "debt_net", None) or [0.0] * 5         # your answer: how total debt changes each year
    old = A.get("issuance")
    have = dues is not None or any(m is not None for m in b.maturities[1:])
    cp_pct, iss_pct, due = [], [], []
    b.installment = installment(b, was, prev_cp)
    for t in range(5):
        if dues is not None:
            cp = dues[t]
        elif have:
            cp = (b.maturities[t + 1] or 0.0) if t + 1 < len(b.maturities) else fifth
        else:
            cp = beg * hold
        cp = max(cp, b.installment)
        new = (now if moved and t == 0 else beg + prev_cp) * (1 + net[t]) - beg + \
            (getattr(b, "debt_deals", None) or {}).get(t, 0.0)
        cp = min(max(cp, 0.0), max(beg + min(new, 0.0), 0.0))
        cp_pct.append(cp / beg if beg else 0.0)
        iss_pct.append(new / beg if beg else 0.0)
        due.append(cp)
        beg, prev_cp = beg - cp + new, cp
    years = [b.last_year + 2 + t for t in range(5)]
    sched = ", ".join(f"{y}: {d / 1000:,.0f}mm" for y, d in zip(years[:4], due[:4]))
    add("current_portion", "Current portion as % of debt", cp_pct,
        (f"from the bonds and loans in the latest 10-Q: each becomes current debt a year before it's due (due in "
         f"{sched})" if dues is not None else
         f"from the 10-K's debt maturity schedule: each maturity becomes current debt a year before it's due "
         f"(due in {sched})" + ("; the year after its last one from the list of bonds" if fifth else
         "; the schedule doesn't split the years after that") if have else
         f"held at {b.last_year}'s share ({_pct(hold)}): the 10-K tags no maturity schedule"))
    add("issuance", "Debt issuance / (retirement) % of debt", iss_pct,
        (f"{b.last_year + 1} ends at the debt on the {b.ltm_end} balance sheet, {now / 1000:,.0f}mm, against "
         f"{was / 1000:,.0f}mm at the {b.last_year} year-end. " + ("If the company always borrows more before its busy "
         "season and repays by year-end, lower it. " if now > was else "") + "After that, each" if moved else "each") +
        " maturity is refinanced when it comes due (new debt of the same amount), so total debt stays flat. "
        "Make it smaller to have the company repay instead")
    if old is not None and getattr(old, "answered", False):       # your answer's own words stay
        A["issuance"].why, A["issuance"].answered = old.why, True


# ------------------------------------------------------------------------------------------------------------ writing
def _put(ws, cell: str, value, fmt: Optional[str] = None, blue: bool = False) -> None:
    c = ws[cell]
    c.value = value
    if fmt:
        c.number_format = fmt
    if blue:
        f = c.font
        c.font = Font(name=f.name, size=f.size, bold=f.bold, italic=f.italic, underline=f.underline, color=BLUE)


def no_loop(ws) -> None:
    """The model opens with its circ break on: interest on the revolver and on cash is worked out on the opening balance.
    With the average balance (the template's 1), interest depends on cash and cash on interest. Excel then needs its
    iterative setting, which it takes from the first workbook opened, not from this one: with any other file already
    open, interest, pretax profit, taxes, equity and cash all turned into circular reference warnings and zeros."""
    _put(ws, "F7", 0, blue=True)
    ws["C7"].comment = Comment(
        "0 (as built): interest on the revolver and on cash uses the balance at the start of the year, so nothing is circular. "
        "1: the template's average balance. Before you set 1, turn on File > Options > Formulas > Enable iterative "
        "calculation, or Excel shows a circular reference warning.", "Credit Wizard")
    ws["C7"].comment.width, ws["C7"].comment.height = 420, 130


def _date(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s[:10])


ROW = {"revenue": 18, "cogs": 19, "rnd": 21, "sga": 22, "int_income": 24, "int_expense": 25, "other": 26, "tax": 28,
       "dna": 31, "sbc": 33, "addbacks": 34, "cash": 49, "receivables": 50, "inventory": 51, "other_ca": 52,
       "ppe": 54, "dta": 55, "other_nca": 56, "payables": 60, "other_cl": 61, "def_rev": 62, "st_debt": 63,
       "revolver": 64, "lt_debt": 66, "dtl": 67, "other_ncl": 68, "common": 71, "treasury": 72, "retained": 73,
       "aoci": 74}


def workbook(b: Build, to_year: Optional[int] = None) -> bytes:
    """to_year: the last year to project (the bond's maturity); at least five years are."""
    from . import model_stretch
    wb = openpyxl.load_workbook(TEMPLATE)
    ws = wb[IN]
    cols = _cols(b.years)
    all_cols = cols + [LTM]
    # --- header
    _put(ws, "F5", b.company, blue=True)
    _put(ws, "F6", b.ticker or "n.a.", blue=True)
    no_loop(ws)
    if b.price:
        _put(ws, "F8", b.price, blue=True)
        _put(ws, "F9", _date(b.price_date), "m/d/yy;@", blue=True)
    _put(ws, "F10", _date(b.years[-1]), "m/d/yy;@", blue=True)
    if b.shares_mm:
        _put(ws, "F11", round(b.shares_mm, 3), blue=True)
    _put(ws, "O15", "LTM")
    _put(ws, "O16", _date(b.ltm_end), "m/d/yy;@")
    _put(ws, "O47", "LTM")
    _put(ws, "O48", _date(b.ltm_end), "m/d/yy;@")
    # --- history and LTM: the 10-K numbers (blue), subtotals as formulas
    for key, row in ROW.items():
        for c in all_cols:
            x = b.hist.get(key, {}).get(c)
            if x is not None:
                _put(ws, f"{c}{row}", round(x, 3), MONEY, blue=True)
    for c in all_cols:
        if c == LTM:
            ws[f"{c}20"] = f"=SUM({c}18:{c}19)"
        ws[f"{c}23"] = f"={c}20+{c}21+{c}22"
        ws[f"{c}27"] = f"=SUM({c}23:{c}26)"
        ws[f"{c}29"] = f"=SUM({c}27:{c}28)"
        ws[f"{c}32"] = f"={c}23+{c}31"
        ws[f"{c}35"] = f"=SUM({c}32:{c}34)"
        for r in (20, 23, 27, 29, 32, 35):
            ws[f"{c}{r}"].number_format = MONEY
        # cash flow, as reported (the lines the template has), with operating cash flow tied to the 10-K
        ws[f"{c}88"] = f"={c}29"
        ws[f"{c}89"] = f"={c}31"
        ws[f"{c}90"] = f"={c}33"
        for key, row in (("deferred_tax_cf", 91), ("wc_assets", 92), ("wc_liabilities", 93)):
            if b.hist.get(key, {}).get(c) is not None:
                _put(ws, f"{c}{row}", round(b.hist[key][c], 3), MONEY, blue=True)
        cfo = b.hist.get("cfo", {}).get(c)
        if cfo is not None:
            _put(ws, f"{c}96", round(cfo, 3), MONEY, blue=True)
            ws[f"{c}95"] = f"={c}96-SUM({c}88:{c}94)"                    # everything else in operating cash flow
            ws[f"{c}95"].number_format = MONEY
        _put(ws, f"{c}98", round(-b.hist.get("capex", {}).get(c, 0.0), 3), MONEY, blue=True)
        ws[f"{c}99"] = f"=IFERROR({c}98,0)"
        # financing: buybacks and dividends only (debt flows aren't tagged consistently enough to show)
        for key, row in (("buybacks", 103), ("dividends", 104)):
            _put(ws, f"{c}{row}", round(b.hist.get(key, {}).get(c, 0.0), 3), MONEY, blue=True)
        for r in (88, 89, 90, 99):
            ws[f"{c}{r}"].number_format = MONEY
    for c in cols:
        _put(ws, f"{c}114", round(b.hist.get("capex", {}).get(c, 0.0), 3), MONEY, blue=True)
        _put(ws, f"{c}115", round(-b.hist.get("depreciation", {}).get(c, 0.0), 3), MONEY, blue=True)
        _put(ws, f"{c}135", round(b.hist.get("dividends", {}).get(c, 0.0), 3), MONEY, blue=True)
        _put(ws, f"{c}141", round(-(b.hist.get("buybacks", {}).get(c) or 0.0), 3), MONEY, blue=True)   # positive
    ws["O57"], ws["O69"], ws["O75"] = "=SUM(O49:O56)", "=SUM(O60:O68)", "=SUM(O71:O74)"
    # --- the template's open links
    for c in PROJ:
        # the interest loop (interest -> net income -> cash -> interest) recovers from a passing error instead of
        # keeping it forever: the template's "NA" text in cash from investing could start one
        ws[f"{c}24"] = f"=IFERROR({c}197,0)"
        ws[f"{c}25"] = f"=IFERROR(-{c}171,0)"
        ws[f"{c}99"] = f"=IFERROR({c}98,0)"
        ws[f"{c}196"] = f"=MAX(0,{c}173+$P$196)"                         # cash never earns less than nothing
        p = get_column_letter(openpyxl.utils.column_index_from_string(c) - 1)      # the circ break (no_loop)
        ws[f"{c}178"] = f"=IF($F$7=1,AVERAGE({p}177:{c}177),{p}177)*{c}176"
        ws[f"{c}193"] = f"={c}192*AVERAGE({p}191:{c}191)"
        ws[f"{c}197"] = f"=IF($F$7=1,AVERAGE({p}49,{c}49),{p}49)*{c}196"
        ws[f"{c}164"] = f"=SUM({c}161:{c}163)"
    for c, src in zip(PROJ, ["G", "H", "I", "J", "K"]):
        ws[f"{c}42"] = f"={src}220"                                       # tax rate from the scenario section
        ws[f"{c}42"].number_format = PCT
        p = get_column_letter(openpyxl.utils.column_index_from_string(c) - 1)
        ws[f"{c}135"] = f"=MAX({c}134,0)*{c}138"                          # a loss pays out nothing: without this it
        ws[f"{c}141"] = f"={c}142*MAX({c}29,0)"                           # brought cash in
        _put(ws, f"{c}34", 0, MONEY, blue=True)                           # one-offs are not projected
    A = b.assumptions
    # --- projection inputs (blue)
    for i, c in enumerate(PROJ):
        p = get_column_letter(openpyxl.utils.column_index_from_string(c) - 1)
        for row, bal, over, key in ((79, 50, f"{c}18", "dso"), (80, 51, f"-{c}19", "dio"), (81, 60, f"-{c}19", "dpo")):
            ws[f"{c}{row}"] = f"=IFERROR(365*(N({p}{bal})+{round(A[key].values[i], 2)}*{over}/365)/2/({over}),0)"
            ws[f"{c}{row}"].number_format = DAYS
            if key != "dso" and not b.hist.get("cogs", {}).get(cols[-1]):
                ws[f"{c}{bal}"] = f"=N({p}{bal})"                         # no cost of sales to measure it against
        _put(ws, f"{c}119", round(A["capex"].values[i] * story.times(b, "capex", i), 5), PCT, blue=True)
        _put(ws, f"{c}123", round(A["other_da"].values[i], 5), PCT, blue=True)
        _put(ws, f"{c}138", round(A["payout"].values[i], 4), PCT, blue=True)
        _put(ws, f"{c}142", round(-(A["buybacks"].values[i] or 0.0) * story.times(b, "buybacks", i), 4), PCT, blue=True)
        _put(ws, f"{c}157", round(A["min_cash"].values[i], 0), MONEY, blue=True)
        _put(ws, f"{c}163", 0, MONEY, blue=True)
        _put(ws, f"{c}187", 0, PCT, blue=True)
        _put(ws, f"{c}188", round(A["issuance"].values[i], 5), PCT, blue=True)
        _put(ws, f"{c}189", round(A["current_portion"].values[i], 5), PCT, blue=True)
        ws[f"{c}192"] = "=H192+$O$192"                                   # fixed rate: last year's, plus any step
    _put(ws, "O118", 0, PCT, blue=True)                                   # depreciation keeps its ratio to capex
    if A["dep_capex"].values[0] is not None:                              # no capex last year: no ratio to keep
        _put(ws, "I118", round(A["dep_capex"].values[0], 5), PCT, blue=True)
    for c in HIST:
        if not b.hist["capex"].get(c):
            ws[f"{c}118"] = None                                          # n.a.: nothing to divide by
            ws[f"{c}119"] = None
    for r in (145, 146):
        _put(ws, f"P{r}", 5, blue=True)
        ws[f"Q{r}"] = f"=H{r}"                                            # hold the share of revenue
    _put(ws, "O192", 0, PCT, blue=True)
    _put(ws, "P196", round(A["cash_spread"].values[0], 5), PCT, blue=True)
    if b.sofr:
        for c in cols:
            if c in b.sofr:
                _put(ws, f"{c}173", round(b.sofr[c], 5), "0.00%", blue=True)
        if "I" in b.sofr:
            _put(ws, "I173", round(b.sofr["I"], 5), "0.00%", blue=True)
        if all(c in b.sofr for c in PROJ):            # each year from the Fed's projections: no step
            for c in PROJ:
                _put(ws, f"{c}173", round(b.sofr[c], 5), "0.00%", blue=True)
            _put(ws, "O173", 0, "0.00%", blue=True)
        else:
            _put(ws, "O173", SOFR_STEP, "0.00%", blue=True)
    # scenario section: base case inputs
    for i, c in enumerate(["G", "H", "I", "J", "K"]):
        _put(ws, f"{c}232", round(A["rnd"].values[i], 5), PCT, blue=True)
        _put(ws, f"{c}236", round(A["sga"].values[i], 5), PCT, blue=True)
        ws[f"{c}240"] = f"=IFERROR(-'{IN}'!$H$26/'{IN}'!{PROJ[i]}18,0)"   # the flat amount as a share of revenue
        ws[f"{c}240"].number_format = PCT
        _put(ws, f"{c}244", round(A["tax"].values[i], 5), PCT, blue=True)
    if b.rev_build is not None:
        _builds_tab(wb, b)
    else:
        _segment_tab(wb, b)
    _ebitda_tab(wb, b)
    _output_tab(wb, b)
    _explanations_tab(wb, b)
    for r in range(14, 198):                                               # the line between actual and projected years
        x = ws[f"H{r}"].border
        ws[f"H{r}"].border = Border(right=Side(style="thin"), top=copy(x.top), bottom=copy(x.bottom), left=copy(x.left))
    output_line(wb["Output"])
    built = b.rev_build is not None
    model_stretch.stretch(wb, model_stretch.years_needed(b.last_year, to_year), dict(
        ltd_beg=181, ltd_cur=183, ltd_cur_pct=189, ltd_iss_pct=188, ltd_am=182, fy=15, dn=None),
        blocks=[(IN, 213, 245, "K")] + ([] if built else [("Segment analysis", 3, 30, "L")]),
        back={r: (("K", *(-x for x in v[1:])) if r == 228 else ("K", *v[1:]) if r == 224 else v)
              for r, v in story.after(b, [224], {228: 1.0}, (119, A["capex"].values[4] * story.times(b, "capex", 4)),
                                      (142, -(A["buybacks"].values[4] or 0.0) * story.times(b, "buybacks", 4),
                                       -(A["buybacks"].values[4] or 0.0))).items()})
    wb.calculation.iterate = True
    wb.calculation.iterateCount = 100
    wb.calculation.iterateDelta = 0.001
    wb.calculation.fullCalcOnLoad = True
    accounting(wb)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


NO_SEGMENTS = ("No segment analysis available: no segment revenue build was used for this model, so revenue is projected for "
               "the company as a whole.")


def has_segments(b: Build) -> bool:
    return b.rev_build is not None or bool(b.segments) and b.segments[0][0] != "Total company"


def _segment_tab(wb, b: Build, margin_row: Optional[int] = 39) -> None:
    """margin_row: the model's gross margin row. The fitted model's is not the template's row 39, and it has none
    (None) when the 10-K shows no gross profit: the margin then comes from the same cost of sales as the projection's."""
    def gross(c, one=None):                          # c: the model's column; one: the only segment's revenue
        r, cost = one or b.hist["revenue"].get(c), b.hist.get("cogs", {}).get(c)
        return round(1 + cost / r, 6) if r and cost is not None else 0
    ws = wb["Segment analysis"]
    hist_cols = ["C", "D", "E", "F", "G"]
    used = hist_cols[5 - len(b.years):]
    in_cols = dict(zip(hist_cols, HIST))
    ws["C3"] = f"='{IN}'!D15"
    ws["C4"] = f"='{IN}'!D16"
    ws["H3"] = "=G3+1"
    gm = b.assumptions["gross_margin"].values
    slots = [(6, 7, 16, 17), (8, 9, 18, 19), (10, 11, 20, 21), (12, 13, 22, 23)]
    for k, (rr, gr, pr, mr) in enumerate(slots):
        if k < len(b.segments):
            name, vals, g = b.segments[k]
            _put(ws, f"B{rr}", name, blue=True)
            for c in used:
                _put(ws, f"{c}{rr}", round(vals.get(c, 0.0), 3), MONEY, blue=True)
                ws[f"{c}{pr}"] = f"={c}{rr}*" + (f"'{IN}'!{in_cols[c]}{margin_row}" if margin_row else
                                                    
                                                    f"{gross(in_cols[c], vals.get(c) if len(b.segments) == 1 else None)}")
                ws[f"{c}{pr}"].number_format = MONEY
            for i, c in enumerate(["H", "I", "J", "K", "L"]):
                _put(ws, f"{c}{gr}", round(g[i], 5), PCT, blue=True)
                _put(ws, f"{c}{mr}", round(gm[i], 5), PCT, blue=True)
                ws[f"{c}{rr}"].number_format = MONEY
                ws[f"{c}{pr}"].number_format = MONEY
        else:                                                            # empty slot: zeros keep the totals working
            _put(ws, f"B{rr}", "n.a.")
            for c in used + ["H", "I", "J", "K", "L"]:
                if c in used:
                    _put(ws, f"{c}{rr}", 0, MONEY, blue=True)
                    _put(ws, f"{c}{pr}", 0, MONEY, blue=True)
                else:
                    _put(ws, f"{c}{gr}", 0, PCT, blue=True)
                    _put(ws, f"{c}{mr}", 0, PCT, blue=True)
        for c in hist_cols[1:]:
            ws[f"{c}{gr}"] = f"=IFERROR({c}{rr}/{get_column_letter(openpyxl.utils.column_index_from_string(c) - 1)}{rr}-1,0)"
            ws[f"{c}{gr}"].number_format = PCT
        for c in hist_cols:
            ws[f"{c}{mr}"] = f"=IFERROR({c}{pr}/{c}{rr},0)"
            ws[f"{c}{mr}"].number_format = PCT
    for c in hist_cols + ["H", "I", "J", "K", "L"]:                       # wide enough for $000s (no ########)
        ws.column_dimensions[c].width = max(ws.column_dimensions[c].width or 0, 13.5)
        for r in (26, 29):
            ws[f"{c}{r}"].number_format = MONEY
    for r in (27, 30):
        for c in hist_cols + ["H", "I", "J", "K", "L"]:
            ws[f"{c}{r}"].number_format = PCT
    if not has_segments(b):
        ws["B1"] = NO_SEGMENTS
        ws["B1"].font = Font(bold=True, color="FFC00000")
    for k in range(len(b.segments), len(slots)):                       # the template's empty segment rows: out of sight
        for r in slots[k]:
            ws.row_dimensions[r].hidden = True


def _builds_tab(wb, b: Build) -> None:
    """The Segment analysis tab replaced by the app's Revenue build and Cost build (engine/build_excel.py, live
    formulas), linked into the model: revenue growth from the builds' total revenue and, with a Cost build, the gross
    margin that makes the model's Adj. EBITDA equal the builds' adjusted EBITDA in every projected year."""
    from . import build_excel
    name = "Segment analysis"
    at_index = wb.sheetnames.index(name)
    wb.remove(wb[name])
    ws = wb.create_sheet(name, at_index)
    at = build_excel.one_sheet(ws, b.rev_build, b.cost_build, b.company)
    fm = wb[IN]
    q = f"'{name}'!"
    gm = b.assumptions["gross_margin"].values
    projected = set(b.rev_build.projected)
    for i, c in enumerate(["G", "H", "I", "J", "K"]):
        y, p = b.last_year + 1 + i, PROJ[i]
        col = at["col"].get(y) if y in projected else None
        if col:
            fm[f"{c}224"] = f"={q}{col}{at['growth']}"
            fm[f"{c}224"].number_format = PCT
        else:                                                # the build stops short of this year: the long-run rate
            _put(fm, f"{c}224", LONG_RUN_GROWTH, PCT, blue=True)
        if col and b.cost_build is not None and "eb_total" in at:
            fm[f"{c}228"] = (f"=IFERROR({q}{col}{at['eb_total']}/{q}{col}{at['rev_total']}-({p}31+{p}33+{p}34)/{p}18+{c}232+{c}236,"
                             f"{round(gm[i], 5)})")
            fm[f"{c}228"].number_format = PCT
        else:
            _put(fm, f"{c}228", round(gm[i], 5), PCT, blue=True)


def _ebitda_tab(wb, b: Build) -> None:
    ws = wb["Adjusted EBITDA"]
    ws["D3"], ws["E3"] = f"='{IN}'!G15", f"='{IN}'!H15"
    ws["D4"], ws["E4"] = f"='{IN}'!G16", f"='{IN}'!H16"
    ws["F4"] = f"='{IN}'!O16"
    for c in ("D4", "E4", "F4"):
        ws[c].number_format = "m/d/yy;@"
    ws["D6"], ws["E6"], ws["F6"] = f"='{IN}'!G32", f"='{IN}'!H32", f"='{IN}'!O32"
    items = [("Stock-based compensation", b.hist.get("sbc", {}))] + list(b.one_offs)
    for k in range(10):
        r = 7 + k
        if k < len(items):
            name, vals = items[k]
            _put(ws, f"C{r}", name, blue=True)
            for c, src in (("D", "G"), ("E", "H"), ("F", LTM)):
                _put(ws, f"{c}{r}", round(vals.get(src, 0.0), 3), MONEY, blue=True)
    for c in ("D", "E", "F"):
        ws[f"{c}18"] = f"=SUM({c}6:{c}16)"
        ws[f"{c}18"].number_format = MONEY
        ws[f"{c}6"].number_format = MONEY
    own_adjustments(ws, b)
    for c, src in (("D", "G"), ("E", "H"), ("F", LTM)):       # the income statement's add-backs always lead to this tab's total
        wb[IN][f"{src}34"] = f"=SUM('Adjusted EBITDA'!{c}7:{c}16)-{src}33"


def own_adjustments(ws, b: Build, ltm: bool = True, starts: list = None) -> None:
    """The company's own adjustments in place of the ones found by tag, when its documents were read for them."""
    if getattr(b, "adjust", None) is not None and len(b.years) >= 2:
        ebitda_adjust.into_sheet(ws, b.adjust, b.years[-2:], _put, MONEY, ltm, b.ltm_end, starts)


def readable_output(ws) -> None:
    """Columns wide enough for numbers in the millions ($000s) and every margin as a %: the template's narrow columns
    show ######## instead of the number."""
    for c in "CDEFGHIJK":
        ws.column_dimensions[c].width = max(ws.column_dimensions[c].width or 0, 13.5)
        for r in (19, 21, 23):
            ws[f"{c}{r}"].number_format = PCT


def output_line(ws) -> None:
    """The line between the actual and projected years, down the whole page (the template's stops at the ratios)."""
    for r in range(16, 79):
        x = ws[f"F{r}"].border
        ws[f"F{r}"].border = Border(right=Side(style="thin"), top=copy(x.top), bottom=copy(x.bottom), left=copy(x.left))


def cap_table(ws, revolver, debt, cash, leases) -> None:
    """Output G4:J9: EBITDA on the cash row as in the template, then debt through each line over it, and what each line costs.
    revolver, debt, cash: formulas for the rates; leases: the discount rate in the 10-K's lease note, or None."""
    for c in "GHI":
        ws[f"{c}4"].number_format = MONEY
        for r in (5, 6, 7, 8, 9):
            ws[f"{c}{r}"] = f"=IFERROR(SUM($C$5:$C${min(r, 8)})/{c}$4,0)"
            ws[f"{c}{r}"].number_format = '0.00"x"'
    _put(ws, "J4", cash, "0.00%")
    _put(ws, "J5", revolver, "0.00%")
    _put(ws, "J6", debt, "0.00%")
    if leases:
        _put(ws, "J7", round(leases, 5), "0.00%", blue=True)
    else:
        _put(ws, "J7", "=J6", "0.00%")
    _put(ws, "J8", "NA", "0.00%")                     # no coupon, so no rate
    ws["J8"].alignment = Alignment(horizontal="right")
    _put(ws, "J9", "=IFERROR(SUMPRODUCT(C5:C7,J5:J7)/SUM(C5:C7),0)", "0.00%")
    ws["G3"].comment = Comment("Rows 5 to 9: debt down to that line divided by EBITDA (the revolver first, then all other "
                               "debt, leases and pensions). Row 4 is the EBITDA itself.", "Credit Wizard")
    ws["J3"].comment = Comment("Cash, the revolver and debt: the first projected year's rates in the model. Capital leases: the "
                               "discount rate in the 10-K's lease note. Total: the average, weighted by balance. A pension "
                               "liability carries no coupon, so it has no rate and is left out of the average.", "Credit Wizard")
    for a in ("G3", "J3"):
        ws[a].comment.width, ws[a].comment.height = 380, 100


def _output_tab(wb, b: Build) -> None:
    ws = wb["Output"]
    q = f"'{IN}'!"
    # pro forma capitalization at the latest balance sheet
    ws["C3"] = "PF Balance (LTM)"
    ws["C4"] = f"={q}O49"
    ws["C5"] = f"={q}O64"
    ws["C6"] = f"={q}O63+{q}O66"
    def latest(key):
        h = b.hist.get(key, {})
        return next((h[c] for c in (LTM, _cols(b.years)[-1]) if h.get(c) is not None), None)
    _put(ws, "C7", round(latest("fin_leases") or 0.0, 3), MONEY, blue=True)
    if "CapitalLease" in (b.sources.get("lt_debt", {}).get(LTM) or ""):    # they are inside this debt line already
        ws["C6"] = f"={q}O63+{q}O66-C7"
    _put(ws, "C8", round(latest("pension") or 0.0, 3), MONEY, blue=True)
    ws["B5"] = "Revolving Credit Facility"
    ws["C11"] = f"=IFERROR({q}F8*{q}F11*1000,0)"
    for r in (4, 5, 6, 9, 11, 13):
        ws[f"C{r}"].number_format = MONEY
    ws["E4"] = None
    ws["G4"], ws["H4"] = f"={q}O35", f"={q}O35"                          # management's and CREDIT's (same until changed)
    ws["I4"] = f"={q}O35+{q}O98"
    cap_table(ws, revolver=f"={q}I176", debt=f"={q}I192", cash=f"={q}I196", leases=latest("fin_lease_rate"))
    # the year columns: three actual years, LTM, five projected
    m = dict(zip(["C", "D", "E", "F", "G", "H", "I", "J", "K"], ["F", "G", "H", LTM, "I", "J", "K", "L", "M"]))
    ws["F17"] = f"={q}O16"
    ws["F17"].number_format = "m/d/yy;@"
    ws["F53"] = f"={q}O16"
    ws["F53"].number_format = "m/d/yy;@"
    lines = {18: "18", 20: "20", 22: "35"}
    for oc, ic in m.items():
        for orow, irow in lines.items():
            ws[f"{oc}{orow}"] = f"={q}{ic}{irow}" if (oc, orow) != ("F", 22) else "='Adjusted EBITDA'!F18"
            ws[f"{oc}{orow}"].number_format = MONEY
        ws[f"{oc}25"] = f"={oc}22"
        ws[f"{oc}26"] = f"={q}{ic}98"
        ws[f"{oc}28"] = f"={q}{ic}25"
        ws[f"{oc}29"] = f"={q}{ic}43" if oc != "F" else f"={q}O28+{q}O91"      # cash taxes
        ws[f"{oc}30"] = f"={q}{ic}92+{q}{ic}93" + (f"+{q}{ic}95" if ic in PROJ else "")
        if ic == LTM and b.hist.get("wc_assets", {}).get(LTM) is None:
            ws["F30"] = "n.a."
            ws["F30"].alignment = openpyxl.styles.Alignment(horizontal="right")
        ws[f"{oc}27"] = f"=SUM({oc}25:{oc}26)"
        # anything else in operating cash flow, so free cash flow = operating cash flow - capex
        ws[f"{oc}31"] = f"=IFERROR({q}{ic}96-({oc}25+{oc}28+{oc}29+N({oc}30)),0)"
        ws[f"{oc}32"] = f"=SUM({oc}27:{oc}31)"
        for r in range(25, 33):
            ws[f"{oc}{r}"].number_format = MONEY
        debt = f"({q}{ic}63+{q}{ic}64+{q}{ic}66)"
        ebitda, intr, capex = f"{oc}25", f"-{q}{ic}25", f"{q}{ic}98"
        ws[f"{oc}37"] = f"=IFERROR({debt}/{ebitda},0)"
        ws[f"{oc}39"] = f"=IFERROR(({debt}-{q}{ic}49)/{ebitda},0)"
        ws[f"{oc}40"] = f"=IFERROR({oc}32/{debt},0)"
        ws[f"{oc}42"] = f"=IFERROR({ebitda}/({intr}),0)"
        ws[f"{oc}43"] = f"=IFERROR(({ebitda}+{capex})/({intr}),0)"
        ws[f"{oc}45"] = f"=IFERROR(SUM({q}{ic}49:{q}{ic}52)/SUM({q}{ic}60:{q}{ic}64),0)"
        ws[f"{oc}46"] = f"=IFERROR(SUM({q}{ic}49:{q}{ic}50)/SUM({q}{ic}60:{q}{ic}64),0)"
        ws[f"{oc}48"] = f"=IFERROR(({oc}27+{oc}29+N({oc}30))/({intr}+{oc}50+{q}{ic}63),0)"
        ws[f"{oc}49"] = f"=IFERROR({q}{ic}29/({intr}+{q}{ic}63),0)"
        for r in (37, 39, 42, 43, 45, 46, 48, 49):
            ws[f"{oc}{r}"].number_format = '0.00"x"'
        ws[f"{oc}40"].number_format = PCT
        # balance sheet
        for orow, expr in ((54, "49"), (55, "50"), (56, "51"), (57, "52"), (58, "54"), (59, "SUM55:56"),
                           (60, "57"), (62, "60"), (63, "61"), (64, "62"), (65, "64"), (66, "63+66"),
                           (67, "SUM67:68"), (68, "69"), (70, "71+72"), (71, "73"), (72, "74"), (73, "75"),
                           (75, "79"), (76, "80"), (77, "81"), (78, "82")):
            if expr.startswith("SUM"):
                a_, b_ = expr[3:].split(":")
                ws[f"{oc}{orow}"] = f"=SUM({q}{ic}{a_}:{q}{ic}{b_})"
            elif "+" in expr:
                ws[f"{oc}{orow}"] = "=" + "+".join(f"{q}{ic}{x}" for x in expr.split("+"))
            else:
                ws[f"{oc}{orow}"] = f"={q}{ic}{expr}"
            ws[f"{oc}{orow}"].number_format = DAYS if orow >= 75 else MONEY
    ws["B50"] = "Lease payments (operating leases)"
    readable_output(ws)
    lp = b.hist.get("lease_payments", {})
    last_lp = lp.get(LTM, lp.get(_cols(b.years)[-1]))
    for oc, ic in m.items():
        x = lp.get(ic) if ic in HIST + [LTM] else last_lp
        if ic == LTM and x is None:
            x = lp.get(_cols(b.years)[-1])
        _put(ws, f"{oc}50", round(x or 0.0, 3), MONEY, blue=True)
        for r in (35, 36):                                                 # the template's lines don't say how debt ranks
            ws[f"{oc}{r}"] = "n.a."
    for r in (75, 76, 77, 78):
        ws[f"F{r}"] = "n.a."                                               # days need a full year
    ws["G13"] = '=IF(N(C11)>0,IFERROR(C9/C13,0),"n.a.")'


EXPLAIN_ROWS = [  # (row of the % line, what to show: formula on the input sheet's row, assumption key)
    (5, "38", None), (10, "39", "gross_margin"), (15, "40", "rnd"), (20, "41", "sga"), (25, "OTHER", "other"),
    (30, "42", "tax"), (35, "119", "capex"), (40, "118", "dep_capex"), (45, "123", "other_da"),
    (50, "138", "payout"), (55, "142", "buybacks"), (60, "163", "revolver_draw"), (65, "187", "amortization"),
    (70, "188", "issuance"), (80, "189", "current_portion"), (85, "192", "debt_rate"),
]


def _explanations_tab(wb, b: Build) -> None:
    ws = wb["Projection Explanations"]
    q = f"'{IN}'!"
    cols = ["C", "D", "E", "F", "G", "H"]
    in_cols = ["H"] + PROJ
    for row, src, key in EXPLAIN_ROWS:
        for c, ic in zip(cols, in_cols):
            if src == "OTHER":
                ws[f"{c}{row}"] = f"=IFERROR(-{q}{ic}26/{q}{ic}18,0)"
            elif src == "163":
                ws[f"{c}{row}"] = f"={q}{ic}163" if ic != "H" else None
            else:
                ws[f"{c}{row}"] = f"={q}{ic}{src}"
            ws[f"{c}{row}"].number_format = MONEY if src == "163" else PCT
        why = b.segment_why if key is None else b.assumptions[key].why
        text = why[0].upper() + why[1:] + "."
        if not text.startswith("N/A"):
            text += f" {b.last_year + 2}-{b.last_year + 5} follow the same logic."
        ws[f"D{row + 1}"] = text
    ws["B80"], ws["B81"] = "Current portion of debt % of debt", "Explanation"
    ws["B85"], ws["B86"] = "Interest rate on debt", "Explanation"
    ws["B75"] = "SOFR"
    ws["D76"] = b.sofr_why[0].upper() + b.sofr_why[1:] + "."
    for c, ic in zip(cols, in_cols):
        ws[f"{c}75"] = f"={q}{ic}173"
        ws[f"{c}75"].number_format = "0.00%"
    ws["B76"] = "Explanation"
    _story_on_top(ws, b)


STORY_ROWS = (38, 35)           # the template's revenue growth and Adj. EBITDA rows


def _story_on_top(ws, b: Build) -> None:
    """The story behind the projections above the tab's own rows (engine/story.py)."""
    if b.story is None:
        story.into(b, None)
    down = 20                                        # the story's box and year table
    boxes = [r.coord for r in list(ws.merged_cells.ranges)]
    for r in boxes:
        ws.unmerge_cells(r)
    ws.move_range(f"A3:{get_column_letter(ws.max_column)}{ws.max_row}", rows=down)
    for r in boxes:
        c1, r1, c2, r2 = openpyxl.utils.range_boundaries(r)
        ws.merge_cells(start_column=c1, start_row=r1 + down, end_column=c2, end_row=r2 + down)
    story.write(ws, 3, b, None, IN, PROJ, (15, STORY_ROWS[0], STORY_ROWS[1], 18))


SOFR_CACHE = Path(__file__).resolve().parent.parent / "data" / "sofr_history.json"


def sofr_history(fetch: bool = True, cache: Path = SOFR_CACHE):
    """SOFR every day since it began (April 2018), from FRED: saved, and refreshed once a day when asked."""
    from . import cache_files, fred
    saved = None
    if cache.exists():
        try:
            saved = fred.Series(**json.loads(cache.read_text(encoding="utf-8")))
        except (ValueError, TypeError):
            saved = None
    if fetch and (saved is None or saved.fetched < dt.date.today().isoformat()):
        try:
            s = fred._fetch(fred.SOFR, "2018-04-01", 20.0)
            if s.obs:
                s.fetched = dt.date.today().isoformat()
                saved = s
                try:
                    cache_files.write(cache, json.dumps(s.__dict__))
                except OSError:
                    pass
        except Exception:                                    # noqa: BLE001  (no key, FRED busy: keep the saved copy)
            pass
    return saved


KEEP_TAGS = ALL_TAGS | {"SellingGeneralAndAdministrativeExpense", "EntityCommonStockSharesOutstanding"}
