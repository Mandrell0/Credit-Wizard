"""Step A review, transportation pilot: a decision for each EDGAR hit in defaults/transport_candidates.csv.

Include = public company with high yield bonds that defaulted. Exclude = no high yield bonds, or the filing was
not a default (merger, refinancing). Check = probably a default, but something needs confirming (Bloomberg
export or the 10-K debt table). Decisions are from Claude's knowledge plus the 10-K bond check; every Include
still gets its sources read in Step C. Saves defaults/transport_review.csv.
"""
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]

# (company name starts with, year of first 8-K): (decision, default type, note)
D = {
    ("ModivCare", 2025): ("Include", "Chapter 11", "5.0% senior notes due 2029. Non-emergency medical transport; could also count as healthcare."),
    ("Air Transport Services", 2025): ("Exclude", "", "Bought by Stonepeak (debt repaid at the merger), not a default."),
    ("Transportation & Logistics", 2025): ("Exclude", "", "Micro-cap, no high yield bonds."),
    ("Mondee", 2025): ("Exclude", "", "Private credit term loan, no high yield bonds."),
    ("Spirit Airlines", 2024): ("Include", "Chapter 11", "Senior secured (loyalty) notes due 2025 and convertible notes. Bloomberg default date 2024-11-18."),
    ("Astra Space", 2023): ("Exclude", "", "Convertible notes to insiders, no high yield bonds."),
    ("Getaround", 2023): ("Exclude", "", "No high yield bonds."),
    ("Yellow", 2023): ("Exclude", "", "Term loans (incl. the US Treasury loan). Bloomberg's only defaulted bond is a $248m 5% senior note from 2004 rated BBB- at issue (the old contingent convertible notes), not high yield (decision 9)."),
    ("ATLAS AIR", 2023): ("Exclude", "", "Taken private by Apollo, not a default."),
    ("HyreCar", 2023): ("Exclude", "", "No high yield bonds."),
    ("XPO", 2022): ("Exclude", "", "Debt repaid early (refinancing), not a default."),
    ("Transportation & Logistics", 2020): ("Exclude", "", "Micro-cap, no high yield bonds."),
    ("Pharmagreen", 2020): ("Exclude", "", "Shell company, no high yield bonds."),
    ("HERTZ", 2020): ("Include", "Chapter 11", "Senior notes (several series). COVID."),
    ("HORNBECK", 2020): ("Include", "Chapter 11", "5.875% senior notes due 2020 and 5.0% due 2021. Offshore supply vessels: S&P may count it as oil and gas."),
    ("CELADON", 2019): ("Exclude", "", "Bank debt only, no high yield bonds."),
    ("Bristow", 2019): ("Include", "Chapter 11", "6.25% senior notes due 2022. Offshore helicopters: S&P may count it as oil and gas."),
    ("PHI", 2019): ("Include", "Chapter 11", "5.25% senior notes due 2019 (maturity it could not refinance). Helicopters."),
    ("XPO", 2018): ("Exclude", "", "Debt repaid early (refinancing), not a default."),
    ("GENESEE", 2018): ("Exclude", "", "Debt repaid early, not a default."),
    ("Rand Logistics", 2017): ("Exclude", "", "Bank debt only, no high yield bonds."),
    ("TIDEWATER", 2017): ("Check", "Chapter 11", "Senior notes were private placements (unrated?); confirm they count as high yield."),
    ("GULFMARK", 2017): ("Include", "Chapter 11", "6.375% senior notes due 2022. Offshore supply vessels: S&P may count it as oil and gas."),
    ("ERICKSON", 2016): ("Include", "Chapter 11", "8.25% second-lien notes due 2020. Helicopters."),
    ("INTERNATIONAL SHIPHOLDING", 2016): ("Exclude", "", "Bank and vessel loans, no high yield bonds."),
    ("CHC Group", 2016): ("Include", "Chapter 11", "9.25% senior secured notes due 2020 and 9.375% senior notes due 2021. Offshore helicopters."),
    ("REPUBLIC AIRWAYS", 2016): ("Exclude", "", "Aircraft-secured debt, no high yield bonds. (Bloomberg's 'Republic Airways' bonds are Mesa's 2010 convertible notes, ticker MESA.)"),
    ("GREAT LAKES", 2015): ("Exclude", "", "Small regional airline, no high yield bonds. Bloomberg lists a defaulted bond: the 10-K shows only $5.1m of privately placed debentures."),
    ("Eagle Bulk", 2014): ("Exclude", "", "Bank debt only, no high yield bonds."),
    ("GENCO", 2014): ("Exclude", "", "Mostly bank debt; its only defaulted bond was $125m of 5.0% convertible notes. High yield bonds only (decision 9)."),
    ("Avantair", 2013): ("Exclude", "", "No high yield bonds."),
    ("YTB", 2013): ("Exclude", "", "No high yield bonds."),
    ("OVERSEAS SHIPHOLDING", 2012): ("Include", "Chapter 11", "Senior unsecured notes (several series). Confirm its rating was high yield at default."),
    ("United Maritime", 2012): ("Exclude", "", "Not a default: the Item 2.04 8-K (2012-05-25) was the payoff of its loan after selling its barge line to Ingram. Not in Bloomberg's defaulted list."),
    ("HORNBECK", 2012): ("Exclude", "", "Notes redeemed early (refinancing), not a default."),
    ("PINNACLE", 2012): ("Exclude", "", "Mostly aircraft debt and convertible notes; Bloomberg lists no defaulted bond (2nd export)."),
    ("INTEGRATED FREIGHT", 2012): ("Exclude", "", "Micro-cap, no high yield bonds."),
    ("TBS", 2012): ("Exclude", "", "Bank debt only, no high yield bonds."),
    ("Global Aviation", 2012): ("Include", "Chapter 11", "14% first-lien senior secured notes due 2013."),
    ("Expedia", 2011): ("Exclude", "", "TripAdvisor spin-off, not a default."),
    ("AMR", 2011): ("Include", "Chapter 11", "Senior notes. Same default as American Airlines Inc (one row)."),
    ("AMERICAN AIRLINES", 2011): ("Exclude", "", "Same default as AMR Corp (counted once)."),
    ("III TO I", 2011): ("Exclude", "", "Small partnership, no high yield bonds."),
    ("General Maritime", 2011): ("Include", "Chapter 11", "12% senior notes due 2017."),
    ("TRAILER BRIDGE", 2011): ("Include", "Chapter 11", "9.25% senior secured notes due Nov 2011 (missed maturity)."),
    ("Horizon Lines", 2011): ("Exclude", "", "2011 recapitalization exchanged its 4.25% convertible notes (plus a bank covenant breach); only convertible notes, so not high yield (decision 9). Not in Bloomberg's defaulted list."),
    ("CONTINENTAL", 2011): ("Exclude", "", "Merger with United, not a default."),
    ("Rand Logistics", 2011): ("Exclude", "", "Bank debt only, no high yield bonds."),
    ("AMBASSADORS", 2011): ("Exclude", "", "Cruise and marine company; Bloomberg shows only one $18m bond (small convertible notes), not high yield."),
    ("YTB", 2011): ("Exclude", "", "No high yield bonds."),
    ("Chartwell", 2010): ("Exclude", "", "Micro-cap, no high yield bonds."),
    ("TRICO", 2010): ("Include", "Chapter 11", "Senior secured notes and convertible notes. Offshore vessels: S&P may count it as oil and gas."),
    ("GULFSTREAM", 2010): ("Exclude", "", "Small regional airline, no high yield bonds. Bloomberg lists a defaulted bond: the 10-K shows only $5.1m of privately placed debentures."),
    ("MESA", 2010): ("Exclude", "", "Mostly aircraft debt; Bloomberg's defaulted bonds (filed under Republic Airways, ticker MESA) are zero-coupon convertible notes. Not high yield (decision 9)."),
    ("Fuse Science", 2026): ("Exclude", "", "Shell company, no high yield bonds."),
}

# Defaults the EDGAR 8-K search did not catch, confirmed from Bloomberg (bb_defaults_values.xlsx).
MANUAL = [
    {"decision": "Include", "company": "Spirit Airlines (second default)", "first_8k": "2025-08-29",
     "industry": "Airlines and air freight", "default_type": "Chapter 11",
     "note": "Second Chapter 11 (Aug 2025). Bloomberg: 11% first-lien loyalty notes issued Mar 2025 in the first restructuring, default 2025-08-29.",
     "sic": "4512", "edgar_items": "", "10ks_mentioning_notes": "", "8k_link": "", "latest_10k": "", "cik": "0001498710"},
]

# Decided 2026-12-09: offshore helicopter and supply-vessel companies serve oil and gas, so they count as
# oil and gas (like S&P), not transportation. Kept in the file for the oil and gas industry later.
OIL_AND_GAS = ("HORNBECK", "Bristow", "CHC Group", "GULFMARK", "TRICO", "PHI", "ERICKSON", "TIDEWATER")


def main():
    rows = list(csv.DictReader((HERE / "transport_candidates.csv").open(encoding="utf-8")))
    out, missing = [], []
    for r in rows:
        year = int(r["first_8k"][:4])
        hit = next((v for (name, y), v in D.items() if y == year and r["company"].upper().startswith(name.upper())), None)
        if hit is None:
            missing.append(r["company"])
            hit = ("Check", "", "No decision yet.")
        out.append({"decision": hit[0], "company": r["company"], "first_8k": r["first_8k"], "industry": ("Oil and gas (offshore services)" if r["company"].upper().startswith(
                        tuple(n.upper() for n in OIL_AND_GAS)) else r["industry"]),
                    "default_type": hit[1], "note": hit[2], "sic": r["sic"], "edgar_items": r["items"],
                    "10ks_mentioning_notes": r["10ks_mentioning_notes"], "8k_link": r["8k_link"],
                    "latest_10k": r["latest_10k"], "cik": r["cik"]})
    out += MANUAL
    out.sort(key=lambda r: (r["industry"].startswith("Oil"), {"Include": 0, "Check": 1, "Exclude": 2}[r["decision"]],
                            r["first_8k"]))
    with (HERE / "transport_review.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    from collections import Counter
    print("transportation:", Counter(r["decision"] for r in out if not r["industry"].startswith("Oil")))
    print("moved to oil and gas:", Counter(r["decision"] for r in out if r["industry"].startswith("Oil")))
    print("missing decisions:", missing)


if __name__ == "__main__":
    main()
