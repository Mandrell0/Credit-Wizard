"""Step A of Milestone 7: every 8-K since 2015 that reports a bankruptcy (Item 1.03) or accelerated debt
(Item 2.04), from SEC EDGAR full-text search (free). One row per filing, saved to defaults/edgar_8k_hits.csv.

Run:  .venv/Scripts/python defaults/scripts/edgar_defaults.py
"""
import csv
import sys
import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / ("edgar_8k_hits.csv" if len(sys.argv) < 2 else f"edgar_8k_hits_{sys.argv[1]}_{sys.argv[2]}.csv")
UA = "CreditWizard research script admin@example.com"   # SEC asks automated clients to identify themselves
QUERIES = {"1.03": '"Item 1.03"', "2.04": '"Item 2.04"'}
# Optional: start and end year, e.g. "2010 2014" (default 2015 to today).
START = dt.date(int(sys.argv[1]), 1, 1) if len(sys.argv) > 1 else dt.date(2015, 1, 1)
END = dt.date(int(sys.argv[2]), 12, 31) if len(sys.argv) > 2 else dt.date.today()


def months():
    d = START
    while d <= END:
        nxt = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        yield d, min(nxt - dt.timedelta(days=1), END)
        d = nxt


def fetch(q, s, e, frm):
    url = "https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode(
        {"q": q, "forms": "8-K", "dateRange": "custom", "startdt": s.isoformat(), "enddt": e.isoformat(),
         "from": frm})
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception:
            time.sleep(2 + attempt * 3)
    raise RuntimeError(f"EDGAR did not answer: {url}")


def main():
    rows, seen = [], set()
    for item, q in QUERIES.items():
        for s, e in months():
            frm = 0
            while True:
                data = fetch(q, s, e, frm)
                hits = data["hits"]["hits"]
                for h in hits:
                    src = h["_source"]
                    if item not in (src.get("items") or []) or src["adsh"] in seen:
                        continue
                    seen.add(src["adsh"])
                    rows.append({"file_date": src["file_date"], "cik": (src.get("ciks") or [""])[0],
                                 "company": (src.get("display_names") or [""])[0].split("  (CIK")[0].strip(),
                                 "sic": (src.get("sics") or [""])[0], "items": " ".join(src.get("items") or []),
                                 "state": (src.get("biz_states") or [""])[0], "adsh": src["adsh"]})
                frm += len(hits)
                if not hits or frm >= data["hits"]["total"]["value"] or frm >= 10000:
                    break
                time.sleep(0.15)
            time.sleep(0.15)
        print(item, "done,", len(rows), "filings so far", flush=True)
    rows.sort(key=lambda r: r["file_date"])
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("saved", len(rows), "filings to", OUT)


if __name__ == "__main__":
    main()
