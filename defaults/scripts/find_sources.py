"""Step C helper: list EDGAR documents that may explain a default (first-day declarations, disclosure statements,
bankruptcy press releases), by company, from 90 days before the default to 2 years after.

Run:  .venv/Scripts/python defaults/scripts/find_sources.py CIK YYYY-MM-DD ["phrase" ...]
"""
import datetime as dt
import json
import sys
import time
import urllib.parse
import urllib.request

UA = "CreditWizard research script admin@example.com"
PHRASES = ['"disclosure statement"', '"in support of" "chapter 11"', '"first day"', '"restructuring support agreement"',
           '"exchange offer"']


def get(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=90) as r:
                return r.read()
        except Exception:
            time.sleep(2 + 3 * attempt)
    raise RuntimeError(url)


def search(cik, start, end, q):
    out, frm = [], 0
    while True:
        p = urllib.parse.urlencode({"q": q, "ciks": cik.zfill(10), "dateRange": "custom", "startdt": start,
                                    "enddt": end, "from": frm})
        d = json.loads(get("https://efts.sec.gov/LATEST/search-index?" + p))["hits"]
        out += d["hits"]
        frm += 100
        if frm >= min(d["total"]["value"], 300):
            return out
        time.sleep(0.2)


def main():
    cik, day = sys.argv[1], dt.date.fromisoformat(sys.argv[2])
    phrases = sys.argv[3:] or PHRASES
    start, end = str(day - dt.timedelta(days=90)), str(day + dt.timedelta(days=730))
    seen = {}
    for q in phrases:
        for h in search(cik, start, end, q):
            s = h["_source"]
            adsh, name = h["_id"].split(":", 1)
            key = h["_id"]
            seen.setdefault(key, [s["file_date"], s.get("form"), s.get("file_type"), s.get("file_description") or "",
                                  f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{name}", set()])
            seen[key][5].add(q)
        time.sleep(0.2)
    for v in sorted(seen.values()):
        print(v[0], v[1], v[2], v[3][:60], v[4], "|", ",".join(sorted(v[5]))[:60])


if __name__ == "__main__":
    main()
