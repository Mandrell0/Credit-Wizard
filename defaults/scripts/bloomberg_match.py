"""Every-industry defaults, step 1: match each issuer in the Bloomberg defaulted-bond sheet
(defaults/bloomberg/bb_defaults_values.xlsx) to its SEC EDGAR company, to get its industry code (SIC).

For each issuer: search EDGAR's company names, keep names that start with the issuer's own name (after dropping
words like Inc, Corp, Finance, Escrow), and take the one that files reports (has a SIC code), preferring an exact
name match, then the parent (the one EDGAR ranks highest). Issuers EDGAR does not know (mostly foreign companies
and special-purpose vehicles) are saved as unmatched.

Saves defaults/bloomberg_matches.json, so it only asks EDGAR about issuers it has not seen. Safe to re-run.
Run:  .venv/Scripts/python defaults/scripts/bloomberg_match.py
"""
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parents[1]
OUT = HERE / "bloomberg_matches.json"
UA = "CreditWizard research script admin@example.com"     # SEC asks automated clients to identify themselves
DROP = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "llc", "lp", "llp", "plc", "the",
        "holdings", "holding", "group", "finance", "financing", "capital", "escrow", "issuer", "funding", "us",
        "usa", "intermediate", "parent", "de", "del", "new", "old", "na", "sa", "nv", "bv", "ag", "se", "limited"}


def norm(name: str) -> list:
    name = re.sub(r"/.*", "", name or "")               # 'A Corp / A Finance Corp' -> 'A Corp'
    words = re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " and ")).split()
    return [w for w in words if w not in DROP]


def get(url: str):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except Exception:
            time.sleep(1 + 2 * attempt)
    return None


def known_from_8ks() -> dict:
    """Companies in the bankruptcy 8-K lists (defaults/edgar_8k_hits*.csv), which already carry CIK and SIC."""
    out = {}
    for f in HERE.glob("edgar_8k_hits*.csv"):
        for r in pd.read_csv(f, dtype=str).fillna("").to_dict("records"):
            if r["sic"]:
                out.setdefault(tuple(norm(r["company"])), r)
    return out


KNOWN = {}


def match(issuer: str) -> dict:
    key = norm(issuer)
    if not key:
        return {"matched": False, "why": "no usable name"}
    if not KNOWN:
        KNOWN.update(known_from_8ks())
    hit = KNOWN.get(tuple(key))
    if hit:
        return {"matched": True, "cik": hit["cik"].zfill(10), "edgar_name": hit["company"], "sic": hit["sic"],
                "sic_name": "", "exact": True, "from": "bankruptcy 8-K list"}
    hits = []
    for q in (" ".join(key), re.sub(r"/.*", "", issuer)):
        found = get("https://efts.sec.gov/LATEST/search-index?keysTyped=" + urllib.parse.quote(q))
        time.sleep(0.15)
        hits += (found or {}).get("hits", {}).get("hits", [])
        if any(norm(h["_source"]["entity"]) == key for h in hits):
            break
    cands = []
    for h in hits:
        ent = norm(h["_source"]["entity"])
        if ent[:len(key)] == key and h["_id"] not in [c[2] for c in cands]:   # starts with the issuer's name
            cands.append((ent == key, h["_source"].get("rank", 0), h["_id"], h["_source"]["entity"]))
    cands.sort(key=lambda c: (not c[0], -c[1]))
    for exact, _, cik, name in cands[:4]:
        sub = get(f"https://data.sec.gov/submissions/CIK{str(cik).zfill(10)}.json")
        time.sleep(0.15)
        if sub and sub.get("sic"):
            return {"matched": True, "cik": str(cik).zfill(10), "edgar_name": sub.get("name", name),
                    "sic": sub["sic"], "sic_name": sub.get("sicDescription", ""), "exact": exact}
    return {"matched": False, "why": "not found on EDGAR" if not cands else "found, but files no reports"}


def main():
    sheet = pd.read_excel(HERE / "bloomberg" / "bb_defaults_values.xlsx")
    issuers = sorted(sheet["Issuer Name"].dropna().unique())
    done = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    todo = [i for i in issuers if i not in done]
    print(f"{len(issuers)} issuers, {len(todo)} to look up")
    for n, issuer in enumerate(todo, 1):
        done[issuer] = match(issuer)
        if n % 25 == 0 or n == len(todo):
            OUT.write_text(json.dumps(done, indent=1, sort_keys=True), encoding="utf-8")
            print(f"{n}/{len(todo)}  matched so far: {sum(v['matched'] for v in done.values())}", flush=True)
    OUT.write_text(json.dumps(done, indent=1, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
