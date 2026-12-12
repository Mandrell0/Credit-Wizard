"""Step B: the last annual numbers before each default, from the SEC's free XBRL "company facts" data.

For every Include / Check row in defaults/transport_review.csv: the last fiscal year that ended before the default
(reported in a 10-K), and from it revenue, EBITDA (operating income + D&A, reported, not adjusted), interest,
capex, cash and debt; then leverage (debt / EBITDA), interest coverage (EBITDA / interest) and
FCCR ((EBITDA - capex) / interest), the same formula as the app. A number the filing does not tag is left blank
and named in "missing". Saves defaults/transport_financials.csv.
"""
import csv
import datetime as dt
import json
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
UA = "CreditWizard research script admin@example.com"

# For each line, the XBRL tags to try in order (companies use different ones).
TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                "SalesRevenueServicesNet", "OperatingRevenue", "RevenueFromContractWithCustomerIncludingAssessedTax",
                "MarineServicesRevenue"],
    "operating_income": ["OperatingIncomeLoss"],
    "d_and_a": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
                "DepreciationAmortizationAndAccretionNet", "Depreciation"],
    "pretax_income": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                      "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "interest": ["InterestExpense", "InterestExpenseDebt", "InterestExpenseNet", "InterestExpenseNonoperating",
                 "InterestExpenseDebtExcludingAmortization", "InterestPaid", "InterestPaidNet"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsToAcquireOtherPropertyPlantAndEquipment", "PaymentsToAcquireMachineryAndEquipment",
              "PaymentsForCapitalImprovements"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "debt": ["LongTermDebt", "DebtInstrumentCarryingAmount", "LongTermDebtAndCapitalLeaseObligations",
             "DebtAndCapitalLeaseObligations", "LongTermDebtNoncurrent"],
    "debt_current": ["LongTermDebtCurrent", "DebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"],
}
# Non-cash write-downs: the largest of these is added back (taking the largest avoids counting one twice).
IMPAIRMENT_TAGS = ["AssetImpairmentCharges", "ImpairmentOfLongLivedAssetsHeldForUse", "TangibleAssetImpairmentCharges",
                   "GoodwillAndIntangibleAssetImpairment", "GoodwillImpairmentLoss",
                   "ImpairmentOfLongLivedAssetsToBeDisposedOf"]


def facts(cik):
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik.zfill(10)}.json"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(2 + 3 * attempt)
        except Exception:
            time.sleep(2 + 3 * attempt)
    return None


def annual(f, tag, before):
    """{fiscal year end date: value} for 10-K values of a tag, for periods ending before the default."""
    node = (f.get("facts", {}).get("us-gaap", {}) or {}).get(tag)
    if not node:
        return {}
    out = {}
    for unit, vals in node.get("units", {}).items():
        if unit != "USD":
            continue
        for v in vals:
            if not v.get("form", "").startswith("10-K") or v["end"] >= before:
                continue
            if tag and "start" in v:      # a flow: keep full-year periods only
                days = (dt.date.fromisoformat(v["end"]) - dt.date.fromisoformat(v["start"])).days
                if not 350 <= days <= 380:
                    continue
            out[v["end"]] = v["val"]     # later filings of the same period overwrite earlier ones
    return out


def pick(f, line, before, year_end):
    for tag in TAGS[line]:
        vals = annual(f, tag, before)
        if year_end in vals:
            return vals[year_end], tag
    return None, ""


def ratio(a, b):
    return round(a / b, 2) if a is not None and b not in (None, 0) else None


def main():
    rows = [r for r in csv.DictReader((HERE / "transport_review.csv").open(encoding="utf-8-sig"))
            if r["decision"] in ("Include", "Check")]
    out = []
    for r in rows:
        f = facts(r["cik"])
        time.sleep(0.2)
        rec = {"company": r["company"], "industry": r["industry"], "decision": r["decision"], "default_date": r["first_8k"], "cik": r["cik"]}
        if not f:
            rec["missing"] = "no SEC financial data (XBRL) for this company"
            out.append(rec)
            continue
        ends = sorted(annual(f, "OperatingIncomeLoss", r["first_8k"]) or annual(f, "Revenues", r["first_8k"]))
        if not ends:
            rec["missing"] = "no annual figures before the default"
            out.append(rec)
            continue
        ye = ends[-1]
        rec["fiscal_year_end"] = ye
        missing = []
        for line in TAGS:
            val, tag = pick(f, line, r["first_8k"], ye)
            rec[line] = val
            if val is None and line != "debt_current":
                missing.append(line)
        imps = [annual(f, t, r["first_8k"]).get(ye) for t in IMPAIRMENT_TAGS]
        rec["impairments"] = max([v for v in imps if v is not None], default=0)
        base = rec["operating_income"]
        if base is None and None not in (rec["pretax_income"], rec["interest"]):
            base = rec["pretax_income"] + rec["interest"]       # no operating income tagged: pre-tax + interest
            missing = [m for m in missing if m != "operating_income"] + ["(EBITDA from pre-tax income + interest)"]
        missing = [m for m in missing if m != "pretax_income"]
        rec["ebitda_reported"] = base + rec["d_and_a"] if None not in (base, rec["d_and_a"]) else None
        ebitda = rec["ebitda_reported"] + rec["impairments"] if rec["ebitda_reported"] is not None else None
        debt = (rec["debt"] or 0) + (rec["debt_current"] or 0) if rec["debt"] is not None else None
        rec.update({"ebitda_before_writedowns": ebitda, "total_debt": debt, "leverage": ratio(debt, ebitda),
                    "interest_coverage": ratio(ebitda, rec["interest"]),
                    "fccr": ratio(None if ebitda is None or rec["capex"] is None else ebitda - rec["capex"],
                                  rec["interest"]),
                    "missing": ", ".join(missing)})
        out.append(rec)
        print(r["company"][:35], ye, rec["leverage"], rec["interest_coverage"], rec["fccr"], "|", rec["missing"],
              flush=True)
    cols = ["company", "industry", "decision", "default_date", "fiscal_year_end", "revenue", "operating_income", "pretax_income",
            "d_and_a", "impairments", "ebitda_reported", "ebitda_before_writedowns", "interest", "capex", "cash", "debt", "debt_current", "total_debt", "leverage",
            "interest_coverage", "fccr", "missing", "cik"]
    with (HERE / "transport_financials.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)
    print("saved", len(out))


if __name__ == "__main__":
    main()
