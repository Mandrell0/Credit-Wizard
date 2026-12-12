"""Step C (finish): build the transportation default dataset, one row per default.

Joins defaults/transport_reasons.json (reasons, paragraphs, recoveries, sources), defaults/transport_ratios.csv
(leverage, coverage, FCCR from the last 10-K) and defaults/transport_bb_bonds.csv (the Bloomberg bond: issue date,
rating at issue, maturity). Checks every quote: it must appear on the cited page of the saved document (spaces
ignored), and adds the printed page number. Saves defaults/transport_dataset.csv.

Expected loss at issue (an estimate) = S&P's average cumulative default rate for the bond's rating at issue, over
its term (issue to maturity, 1 to 10 years) x (1 - 40%), 40% being a typical long-run bond recovery.
Where S&P had no rating at issue, Moody's rating is converted to the S&P scale (Ba3 = BB-, Caa1 = CCC+ ...).

Run:  .venv/Scripts/python defaults/scripts/build_dataset.py
"""
import csv
import datetime as dt
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
DOCS = HERE / "docs"
AVG_RECOVERY = 0.40

REASONS = {
    1: "Too much debt / LBO", 2: "Revenue collapse or industry decline", 3: "Commodity price swing",
    4: "Couldn't refinance (maturity wall)", 5: "Ran out of cash", 6: "Fraud or accounting",
    7: "Litigation or regulation", 8: "Outside shock (e.g. COVID)", 9: "Aggressive liability-management deal",
    10: "Failed acquisition or expansion", 11: "High costs vs. competitors (labor, pensions)",
}

# State of the economy, from MILESTONE_7_PLAN.md (2010-14 added for the 2010 start year).
ECONOMY = [
    ("2010-01-01", "Slow recovery after the 2008-09 financial crisis; near-zero rates (2011-12 European debt crisis)"),
    ("2015-01-01", "Oil and commodity crash"),
    ("2017-01-01", "Expansion / bull market"),
    ("2020-02-01", "COVID recession"),
    ("2020-07-01", "Recovery and stimulus"),
    ("2022-01-01", "Rate hikes and inflation"),
    ("2024-01-01", "Rates high, cuts start"),
    ("2025-01-01", "Tariffs and slowing growth"),
]
MOODYS_TO_SP = {"Baa1": "BBB+", "Baa2": "BBB", "Baa3": "BBB-", "Ba1": "BB+", "Ba2": "BB", "Ba3": "BB-", "B1": "B+",
                "B2": "B", "B3": "B-", "Caa1": "CCC/C", "Caa2": "CCC/C", "Caa3": "CCC/C", "Ca": "CCC/C", "C": "CCC/C"}


def pages_of(name):
    text = (DOCS / f"{name}.txt").read_text(encoding="utf-8")
    parts = re.split(r"=== PAGE (\d+) ===\n", text)[1:]
    return {int(n): p for n, p in zip(parts[0::2], parts[1::2])}


def printed(pages, n):
    """The page number printed at the foot of page n (some filings put it on its own page right after)."""
    for text in (pages.get(n, ""), pages.get(n + 1, "") if len(pages.get(n + 1, "").strip()) <= 6 else ""):
        for ln in reversed(text.strip().splitlines()[-3:]):
            m = re.fullmatch(r"(F-\d+|\d{1,3})", ln.strip())
            if m:
                return m.group(1)
    return ""


def check(src, problems, label):
    """Return 'doc p.N (printed M)' if the quote is on the page, else record a problem."""
    if not src:
        return ""
    pages = pages_of(src["doc"])
    flat = lambda s: re.sub(r"\s+", "", s)
    if flat(src["quote"]) not in flat(pages.get(src["page"], "")):
        problems.append(f"{label}: quote not found on {src['doc']} page {src['page']}")
    pr = printed(pages, src["page"])
    return f"{src['doc']} p.{src['page']}" + (f" (printed {pr})" if pr else "")


def d(s):
    m, dd, y = map(int, s.split("/"))
    return dt.date(y, m, dd)


def sp_rate(rating, years):
    table = json.loads((HERE / "sp_default_rates.json").read_text(encoding="utf-8"))
    rates = table["by_modifier"]["rates"]
    key = "CCC/C" if rating.startswith("CCC") else rating
    if key not in rates:
        return None
    return rates[key][max(1, min(10, round(years))) - 1]


def main():
    data = json.loads((HERE / "transport_reasons.json").read_text(encoding="utf-8"))
    ratios = {r["company"]: r for r in csv.DictReader((HERE / "transport_ratios.csv").open(encoding="utf-8-sig"))}
    bonds = list(csv.DictReader((HERE / "transport_bb_bonds.csv").open(encoding="utf-8-sig")))
    sources = json.loads((DOCS / "sources.json").read_text(encoding="utf-8"))
    out, problems = [], []
    for r in data["defaults"]:
        label = r["id"]
        cands = [b for b in bonds if b["default"] == r["bloomberg_key"]
                 and float(b["Coupon"] or 0) == float(r["bond_coupon"])
                 and (not r.get("bond_maturity") or b["Maturity"] == r["bond_maturity"])
                 and (not r.get("bond_issue_date") or b["Issue Date"] == r["bond_issue_date"])]
        if len(cands) != 1:
            problems.append(f"{label}: {len(cands)} Bloomberg bonds match coupon {r['bond_coupon']}")
        b = cands[0] if cands else {}
        sp = (b.get("S&P Initial Rating") or "").replace("*-", "").replace("*+", "").strip()
        rating, rating_src = (sp, "S&P") if sp else (MOODYS_TO_SP.get(b.get("Moody's Initial Rating", ""), ""), "Moody's, converted")
        issue = d(b["Issue Date"]) if b.get("Issue Date") else None
        maturity = d(b["Maturity"]) if b.get("Maturity") else None
        default = dt.date.fromisoformat(r["default_date"])
        term = (maturity - issue).days / 365.25 if issue and maturity else None
        pd_ = sp_rate(rating, term) if rating and term else None
        rt = ratios.get(r["ratios_company"] or "", {})
        reason_cite = check(r["reason_source"], problems, label + " reason")
        recovery_cite = check(r.get("recovery_source"), problems, label + " recovery")
        for s in r.get("secondary_sources", []):
            check(s, problems, f"{label} secondary {s['reason']}")
        if r.get("pe_source"):
            check(r["pe_source"], problems, label + " PE")
        out.append({
            "company": r["company"], "industry": r.get("industry", data["industry"]), "business": r.get("business", ""),
            "default_date": r["default_date"], "default_type": r["default_type"],
            "main_reason": REASONS[r["main_reason"]],
            "secondary_reasons": "; ".join(REASONS[x] for x in r["secondary_reasons"]),
            "paragraph": r["paragraph"],
            "reason_quote": r["reason_source"]["quote"], "reason_source": reason_cite,
            "reason_url": sources.get(r["reason_source"]["doc"], {}).get("url", ""),
            "recovery_pct": "" if r["recovery_pct"] is None else r["recovery_pct"], "recovery_basis": r["recovery_basis"],
            "recovery_source": recovery_cite,
            "economy": next(e for s, e in reversed(ECONOMY) if r["default_date"] >= s),
            "bond": f"{b.get('Coupon', '')}% due {b.get('Maturity', '')} ({b.get('Payment Rank', '')})" if b else "",
            "amount_issued_mm": round(float(b["Amt Issued"]) / 1e6, 1) if b.get("Amt Issued") else "",
            "rating_at_issue": f"{rating} ({rating_src})" if rating else "",
            "issue_date": str(issue or ""), "years_issue_to_default": round((default - issue).days / 365.25, 1) if issue else "",
            "sp_default_rate_over_term_pct": pd_ if pd_ is not None else "",
            "expected_loss_at_issue_pct": round(pd_ * (1 - AVG_RECOVERY), 1) if pd_ is not None else "",
            "leverage": rt.get("leverage", ""), "interest_coverage": rt.get("interest_coverage", ""), "fccr": rt.get("fccr", ""),
            "debt_mm_last_10k": rt.get("debt", ""), "cash_mm_last_10k": rt.get("cash", ""),
            "ratios_fiscal_year": rt.get("fiscal_year", ""),
            "pe_owned": r["pe_owned"], "re_default": r["re_default"],
        })
    out.sort(key=lambda x: x["default_date"], reverse=True)
    with (HERE / "transport_dataset.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    from collections import Counter
    print("main reasons:", Counter(x["main_reason"] for x in out).most_common())
    print("CHECK PROBLEMS:", problems or "none")


if __name__ == "__main__":
    main()
