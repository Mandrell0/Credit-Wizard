"""Every-industry defaults, step 2: leverage, interest coverage and FCCR in the last fiscal year before each
default, from the numbers companies report to the SEC in machine-readable form (XBRL "frames": one file per
figure per year, covering every company). No 10-K is read.

Same formulas as the transportation research (ratios.py) and the app:
  EBITDA = operating income + D&A + impairments;  leverage = debt / EBITDA ("n.m." if EBITDA <= 0);
  interest coverage = EBITDA / interest;  FCCR = (EBITDA - capex) / interest.
A ratio is left blank when a figure it needs was not reported. SEC has this data from about 2009 on.

Needs defaults/bloomberg_matches.json (bloomberg_match.py). Keeps only the matched companies' figures in
defaults/sec_figures.json; the downloaded files are deleted afterwards.
Run:  .venv/Scripts/python defaults/scripts/sec_ratios.py
"""
import json
import shutil
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
OUT = HERE / "sec_figures.json"
UA = "CreditWizard research script admin@example.com"
YEARS = range(2008, 2027)
DURATION = ["OperatingIncomeLoss", "DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
            "DepreciationAmortizationAndAccretionNet", "Depreciation", "AssetImpairmentCharges",
            "GoodwillImpairmentLoss", "ImpairmentOfLongLivedAssetsHeldForUse", "InterestExpense",
            "InterestExpenseNonoperating", "InterestExpenseDebt", "PaymentsToAcquirePropertyPlantAndEquipment",
            "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"]
INSTANT = ["LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtCurrent", "DebtCurrent",
           "LongTermDebtAndCapitalLeaseObligations", "LongTermDebtAndCapitalLeaseObligationsCurrent",
           "CashAndCashEquivalentsAtCarryingValue"]


def get(url: str, dest: Path) -> Path | None:
    if dest.exists():
        return dest
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                dest.write_bytes(r.read())
            time.sleep(0.15)
            return dest
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(2 + 3 * attempt)
        except Exception:
            time.sleep(2 + 3 * attempt)
    return None


def main():
    matches = json.loads((HERE / "bloomberg_matches.json").read_text(encoding="utf-8"))
    ciks = {int(m["cik"]) for m in matches.values() if m.get("matched")}
    print(f"{len(ciks)} companies")
    tmp = Path(tempfile.mkdtemp(prefix="cw_frames_"))
    figures = {}                    # cik -> fiscal-year end -> concept -> value
    try:
        jobs = [(c, y, f"CY{y}") for c in DURATION for y in YEARS] + [(c, y, f"CY{y}Q4I") for c in INSTANT for y in YEARS]
        for n, (concept, year, period) in enumerate(jobs, 1):
            f = get(f"https://data.sec.gov/api/xbrl/frames/us-gaap/{concept}/USD/{period}.json",
                    tmp / f"{concept}_{period}.json")
            if f:
                for d in json.loads(f.read_text(encoding="utf-8"))["data"]:
                    if d["cik"] in ciks:
                        end = d["end"]
                        figures.setdefault(str(d["cik"]).zfill(10), {}).setdefault(end, {})[concept] = d["val"]
                f.unlink()
            if n % 50 == 0:
                print(f"{n}/{len(jobs)} files", flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    OUT.write_text(json.dumps(figures, sort_keys=True), encoding="utf-8")
    print(f"saved figures for {len(figures)} companies")


if __name__ == "__main__":
    main()
