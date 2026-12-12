"""Step A, transportation pilot: from defaults/edgar_8k_hits.csv keep transportation companies (by SIC code),
one row per company and default (first filing; a later filing more than 2 years on counts as a new default),
then look for high yield bonds in the company's 10-Ks from the 2 years before the default (EDGAR full-text
search). Saves defaults/transport_candidates.csv for review.

Run:  .venv/Scripts/python defaults/scripts/transport_candidates.py
"""
import csv
import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
UA = "CreditWizard research script admin@example.com"

# SIC codes counted as transportation (pipelines 46xx are energy, not here).
TRANSPORT = {
    "4011": "Railroads", "4013": "Railroad switching",
    **{str(c): "Passenger transit" for c in range(4100, 4200)},
    **{str(c): "Trucking and warehousing" for c in range(4200, 4300)},
    **{str(c): "Shipping (water)" for c in range(4400, 4500)},
    **{str(c): "Airlines and air freight" for c in range(4500, 4600)},
    **{str(c): "Transportation services" for c in range(4700, 4800)},
    "7510": "Car and truck rental", "7513": "Car and truck rental", "7514": "Car and truck rental",
    "7515": "Car and truck rental",
}
# Transportation companies that EDGAR files under another SIC code (added by hand, with the reason).
EXTRA = {
    "0001490165": "Airlines and air freight",   # Erickson Inc.: helicopter operator, filed as aircraft maker (3720)
    "0001030749": "Shipping (water)",           # GulfMark Offshore: supply vessels, filed as oilfield equipment (3533)
}
BOND_WORDS = '"senior notes" OR "senior secured notes" OR "notes due" OR "Rule 144A"'


def fts(params):
    url = "https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode(params)
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
                return json.load(r)
        except Exception:
            time.sleep(2 + 3 * attempt)
    return None


def bond_10ks(cik, default_date):
    """How many 10-Ks in the 2 years before the default mention notes, and the latest one's accession no."""
    d = dt.date.fromisoformat(default_date)
    data = fts({"q": BOND_WORDS, "forms": "10-K", "ciks": cik.zfill(10),
                "dateRange": "custom", "startdt": (d - dt.timedelta(days=730)).isoformat(),
                "enddt": d.isoformat()})
    if not data:
        return "?", ""
    hits = data["hits"]["hits"]
    latest = max(hits, key=lambda h: h["_source"]["file_date"])["_source"]["adsh"] if hits else ""
    return len({h["_source"]["adsh"] for h in hits}), latest


def main():
    hits = [h for f in sorted(HERE.glob("edgar_8k_hits*.csv")) for h in csv.DictReader(f.open(encoding="utf-8"))]
    hits = [h for h in hits if h["sic"] in TRANSPORT or h["cik"] in EXTRA]
    events = {}
    for h in sorted(hits, key=lambda h: h["file_date"]):
        key = h["cik"]
        prev = events.get(key)
        if prev and (dt.date.fromisoformat(h["file_date"]) - dt.date.fromisoformat(prev[-1]["first_8k"])).days < 730:
            prev[-1]["items"] = " ".join(sorted(set(prev[-1]["items"].split()) | set(h["items"].split())))
            continue
        events.setdefault(key, []).append({
            "company": h["company"], "cik": h["cik"], "sic": h["sic"], "industry": EXTRA.get(h["cik"]) or TRANSPORT[h["sic"]],
            "first_8k": h["file_date"], "items": h["items"], "state": h["state"],
            "8k_link": f"https://www.sec.gov/Archives/edgar/data/{int(h['cik'])}/{h['adsh'].replace('-', '')}/"})
    rows = [e for lst in events.values() for e in lst]
    for i, r in enumerate(rows, 1):
        n, adsh = bond_10ks(r["cik"], r["first_8k"])
        r["10ks_mentioning_notes"] = n
        r["latest_10k"] = (f"https://www.sec.gov/Archives/edgar/data/{int(r['cik'])}/{adsh.replace('-', '')}/"
                           if adsh else "")
        r["type_hint"] = "Bankruptcy" if "1.03" in r["items"].split() else "Debt accelerated"
        print(f"{i}/{len(rows)} {r['company']}: {n}", flush=True)
        time.sleep(0.15)
    rows.sort(key=lambda r: r["first_8k"], reverse=True)
    out = HERE / "transport_candidates.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("saved", len(rows), "to", out)


if __name__ == "__main__":
    main()
