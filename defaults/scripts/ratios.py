"""Step B (finish): leverage, interest coverage and FCCR before default, from defaults/transport_10k_figures.json.

Checks every figure: each number in its quoted line must appear on the cited page of the saved 10-K text, so a
typo is caught. Adds the printed page number (the number at the foot of that page, e.g. "83" or "F-3") for
citations. Saves defaults/transport_ratios.csv ($ millions).

EBITDA = operating income + D&A + non-cash write-downs (impairments). FCCR = (EBITDA - capex) / interest, the
same formula as the app. Leverage is "n.m." (not meaningful) when EBITDA is zero or negative.
"""
import csv
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
FIELDS = ["revenue", "operating_income", "d_and_a", "impairments", "interest", "capex", "cash", "debt"]


def pages_of(name):
    text = (HERE / "docs" / name).read_text(encoding="utf-8")
    parts = re.split(r"=== PAGE (\d+) ===\n", text)[1:]
    return {int(n): p for n, p in zip(parts[0::2], parts[1::2])}


def printed(page_text):
    for ln in reversed(page_text.strip().splitlines()[-4:]):
        m = re.search(r"(F-\d+|\b\d{1,3})\s*$", ln.strip())
        if m:
            return m.group(1)
    return ""


def main():
    data = json.loads((HERE / "transport_10k_figures.json").read_text(encoding="utf-8"))
    out, problems = [], []
    for c in data["companies"]:
        pages = pages_of(c["text"])
        flat = {n: re.sub(r"[\s|$,()]", "", p) for n, p in pages.items()}
        rec = {"company": c["company"], "fiscal_year": c["fiscal_year"]}
        for f in FIELDS:
            val, page, quote = c[f]
            for num in re.findall(r"\d[\d,]{2,}", quote):        # every multi-digit number in the quote
                if num.replace(",", "") not in flat.get(page, ""):
                    problems.append(f"{c['company']} {f}: {num} not found on page {page}")
            rec[f] = round(val * c["scale_to_mm"], 1)
            rec[f + "_page"] = f"{page} (printed {printed(pages[page])})" if printed(pages.get(page, "")) else str(page)
        ebitda = rec["operating_income"] + rec["d_and_a"] + rec["impairments"]
        rec["ebitda_reported"] = round(rec["operating_income"] + rec["d_and_a"], 1)
        rec["ebitda"] = round(ebitda, 1)
        rec["net_debt"] = round(rec["debt"] - rec["cash"], 1)
        rec["leverage"] = round(rec["debt"] / ebitda, 1) if ebitda > 0 else "n.m."
        rec["net_leverage"] = round(rec["net_debt"] / ebitda, 1) if ebitda > 0 else "n.m."
        rec["interest_coverage"] = round(ebitda / rec["interest"], 2)
        rec["fccr"] = round((ebitda - rec["capex"]) / rec["interest"], 2)
        rec["note"] = c.get("note", "")
        out.append(rec)
    cols = ["company", "fiscal_year", "revenue", "ebitda_reported", "impairments", "ebitda", "interest", "capex",
            "cash", "debt", "net_debt", "leverage", "net_leverage", "interest_coverage", "fccr", "note"] + \
           [f + "_page" for f in FIELDS]
    with (HERE / "transport_ratios.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)
    for r in out:
        print(f"{r['company'][:28]:28} {r['fiscal_year']}  EBITDA {r['ebitda']:>8}  debt {r['debt']:>8}  "
              f"lev {r['leverage']!s:>5}  cov {r['interest_coverage']:>5}  FCCR {r['fccr']:>5}")
    print("CHECK PROBLEMS:", problems or "none")


if __name__ == "__main__":
    main()
