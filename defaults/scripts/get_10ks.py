"""Step B (from the 10-K itself): for each transportation Include, download the last 10-K filed before the default
from EDGAR, turn it into plain text split into pages (at the filing's own page breaks), and save it to
defaults/docs/. Then print the lines that hold the numbers we need, with the page they are on, so each figure
can be recorded with its page and quote.

Run:  .venv/Scripts/python defaults/scripts/get_10ks.py
"""
import csv
import html
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
DOCS = HERE / "docs"
UA = "CreditWizard research script admin@example.com"
LINES = re.compile(r"(total (operating )?revenues?|^\s*revenues?\b|operating (income|loss)|income \(loss\) from operations|"
                   r"depreciation|amortization|interest expense|capital expenditures|purchases? of (property|flight)|"
                   r"additions to (property|revenue earning)|cash and cash equivalents|long-term debt|"
                   r"current (maturities|portion) of|total debt|impairment|income \(loss\) before income taxes|"
                   r"loss before income taxes)", re.I)


def get(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=90) as r:
                return r.read()
        except Exception:
            time.sleep(2 + 3 * attempt)
    raise RuntimeError(url)


def last_10k(cik, before):
    """(file date, period, url of the main 10-K document) of the last 10-K filed before the default."""
    q = urllib.parse.urlencode({"q": '"annual report"', "forms": "10-K", "ciks": cik.zfill(10),
                                "dateRange": "custom", "startdt": "2005-01-01", "enddt": before})
    hits = json.loads(get("https://efts.sec.gov/LATEST/search-index?" + q))["hits"]["hits"]
    mains = [h for h in hits if h["_source"].get("file_type") == "10-K" and h["_source"]["file_date"] < before]
    if not mains:
        return None
    h = max(mains, key=lambda h: h["_source"]["file_date"])
    adsh, name = h["_id"].split(":", 1)
    url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{name}"
    return h["_source"]["file_date"], h["_source"].get("period_ending", ""), url


def to_pages(raw: str) -> list:
    """Split at page breaks (CSS page-break or <hr>), then strip tags; keep table cells apart with ' | '."""
    parts = re.split(r"(?i)<[^>]+page-break-(?:before|after)\s*:\s*always[^>]*>|<hr[^>]*>", raw)
    pages = []
    for p in parts:
        p = re.sub(r"(?is)<(script|style).*?</\1>", " ", p)
        p = re.sub(r"(?i)</t[dh]>", " | ", p)
        p = re.sub(r"(?i)<br\s*/?>|</(p|div|tr)>", "\n", p)
        p = html.unescape(re.sub(r"<[^>]+>", " ", p))
        p = "\n".join(re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in p.splitlines())
        p = re.sub(r"([ \t]*\|[ \t]*)+", " | ", p)          # spaces only, so table rows stay on their own lines
        p = "\n".join(ln.strip(" |") for ln in p.splitlines())
        p = re.sub(r"\n{2,}", "\n", p).strip()
        if p:
            pages.append(p)
    return pages


def main():
    DOCS.mkdir(exist_ok=True)
    rows = [r for r in csv.DictReader((HERE / "transport_review.csv").open(encoding="utf-8-sig"))
            if r["decision"] == "Include" and not r["industry"].startswith("Oil")]
    index = []
    for r in rows:
        found = last_10k(r["cik"], r["first_8k"])
        if not found:
            print("NO 10-K FOUND:", r["company"])
            continue
        filed, period, url = found
        pages = to_pages(get(url).decode("utf-8", "replace"))
        slug = re.sub(r"[^a-z0-9]+", "_", r["company"].lower()).strip("_")[:30]
        path = DOCS / f"{slug}_10k_{period[:4] or filed[:4]}.txt"
        path.write_text("\n".join(f"=== PAGE {i} ===\n{p}" for i, p in enumerate(pages, 1)), encoding="utf-8")
        index.append({"company": r["company"], "default_date": r["first_8k"], "10k_filed": filed,
                      "period": period, "url": url, "text": path.name, "pages": len(pages)})
        print(f"{r['company'][:35]}: 10-K for {period} filed {filed}, {len(pages)} pages -> {path.name}", flush=True)
        time.sleep(0.3)
    (DOCS / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
