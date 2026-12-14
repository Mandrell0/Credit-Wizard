"""Altman Z-scores by industry: every US public company's score (the industry's peers), and each defaulted
company's score in its last fiscal year before default. Built once, outside the app; the app reads the result.

Figures come from what companies report to the SEC in machine-readable form (XBRL "frames": one file per figure
per year, covering every company), so no filing is read. The formulas are the app's (engine/zscore.py):
  Z"  = 3.25 + 6.56 X1 + 3.26 X2 + 6.72 X3 + 1.05 X4                (non-manufacturers)
  Z   = 1.2 X1 + 1.4 X2 + 3.3 X3 + 0.6 X4 + 1.0 X5                   (manufacturers)
  X1 = (current assets - current liabilities) / total assets    X2 = retained earnings / total assets
  X3 = EBIT (operating income) / total assets                    X5 = sales / total assets
  X4 = book equity / total liabilities (Z")  or  market value of equity / total liabilities (Z; the SEC's
       "public float", the market value of shares held by outsiders, is the only market value in the frames)
Total liabilities = total liabilities and equity - total equity when a company does not report it.

Industry of each company: its SEC industry code (SIC), from SEC's company file, kept in defaults/cik_sic.json so
each company is asked once. Industry groups are the default history's (engine/default_history.SIC_GROUPS).

Output: defaults/zscore_industry.json. The downloaded files are deleted afterwards.
Run:  .venv/Scripts/python defaults/scripts/zscore_industry.py
"""
import csv
import datetime as dt
import json
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from engine.default_history import industry_of_sic   # noqa: E402

OUT = HERE / "zscore_industry.json"
SIC_CACHE = HERE / "cik_sic.json"            # SEC number -> industry code
UA = "CreditWizard research script admin@example.com"
PEER_YEARS = (2025, 2024)            # each peer's newest full year (2025, else 2024)
YEARS = range(2009, 2027)
MAX_LAG_DAYS = 730                   # a default's figures: its last fiscal year, ending at most 2 years before
INSTANT = {"AssetsCurrent": "ca", "LiabilitiesCurrent": "cl", "Assets": "ta", "Liabilities": "tl",
           "LiabilitiesAndStockholdersEquity": "tle", "StockholdersEquity": "eq",
           "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": "eqn",
           "RetainedEarningsAccumulatedDeficit": "re"}
DURATION = {"OperatingIncomeLoss": "ebit", "Revenues": "rev", "RevenueFromContractWithCustomerExcludingAssessedTax":
            "rev2", "SalesRevenueNet": "rev3"}
DEI = {"EntityPublicFloat": "mve"}


def get(url: str, dest: Path):
    if dest.exists():
        return dest
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as r:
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


def frame(tmp, taxonomy, concept, period):
    f = get(f"https://data.sec.gov/api/xbrl/frames/{taxonomy}/{concept}/USD/{period}.json",
            tmp / f"{concept}_{period}.json")
    if not f:
        return {}
    data = json.loads(f.read_text(encoding="utf-8"))
    return {int(d["cik"]): (d["val"], d.get("end")) for d in data.get("data", [])}


def figures(tmp, year: int) -> dict:
    """cik -> {short name: value} for the fiscal year ending in calendar year `year`."""
    out = {}
    for concept, k in INSTANT.items():
        for cik, (v, end) in frame(tmp, "us-gaap", concept, f"CY{year}Q4I").items():
            out.setdefault(cik, {})[k] = v
            out[cik]["end"] = end
    for concept, k in DURATION.items():
        for cik, (v, _) in frame(tmp, "us-gaap", concept, f"CY{year}").items():
            out.setdefault(cik, {})[k] = v
    for concept, k in DEI.items():                    # public float: measured mid-year, a market value
        for cik, (v, _) in frame(tmp, "dei", concept, f"CY{year}Q2I").items():
            out.setdefault(cik, {})[k] = v
    return out


def scores(f: dict) -> dict:
    """Z" and Z for one company-year, or {} when a figure is missing or makes no sense."""
    ta, ca, cl, re_, ebit = (f.get(k) for k in ("ta", "ca", "cl", "re", "ebit"))
    eq = f.get("eqn", f.get("eq"))
    tl = f.get("tl")
    if tl is None and f.get("tle") is not None and eq is not None:
        tl = f["tle"] - eq
    if not ta or ta <= 0 or None in (ca, cl, re_, ebit, eq, tl) or tl <= 0:
        return {}
    x1, x2, x3 = (ca - cl) / ta, re_ / ta, ebit / ta
    out = {"zpp": round(3.25 + 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * (eq / tl), 2), "assets_mm": round(ta / 1e6)}
    sales = next((f[k] for k in ("rev", "rev2", "rev3") if f.get(k) is not None), None)
    if sales is not None and f.get("mve"):
        out["z"] = round(1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * (f["mve"] / tl) + 1.0 * (sales / ta), 2)
    return out


def sic_of(cik: int, cache: dict):
    key = f"{cik:010d}"
    if key in cache:
        return cache[key].get("sic") if isinstance(cache[key], dict) else cache[key]
    f = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(f"https://data.sec.gov/submissions/CIK{key}.json",
                                         headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                f = json.loads(r.read())
            time.sleep(0.12)
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                break
            time.sleep(2 + 3 * attempt)
        except Exception:
            time.sleep(2 + 3 * attempt)
    sic = (f or {}).get("sic") or None
    cache[key] = {"sic": sic, "name": (f or {}).get("name", "")}
    return sic


def main():
    tmp = Path(tempfile.mkdtemp(prefix="cw_zframes_"))
    cache = json.loads(SIC_CACHE.read_text(encoding="utf-8")) if SIC_CACHE.exists() else {}
    try:
        # 1. peers: every company's newest full year
        peers = {}
        for y in PEER_YEARS:
            for cik, f in figures(tmp, y).items():
                if cik not in peers:
                    s = scores(f)
                    if s:
                        peers[cik] = dict(s, year=y)
            print(f"peers with a score after {y}: {len(peers)}", flush=True)
        from concurrent.futures import ThreadPoolExecutor      # 6 at once: inside SEC's 10 requests a second
        todo = sorted(peers)
        for n in range(0, len(todo), 300):
            batch = todo[n:n + 300]
            with ThreadPoolExecutor(6) as pool:
                for cik, sic in zip(batch, pool.map(lambda c: sic_of(c, cache), batch)):
                    peers[cik]["sic"] = sic
            print(f"  industry codes: {n + len(batch)}/{len(todo)}", flush=True)
            SIC_CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")

        # 2. defaults: the last fiscal year ending before the default date
        rows = list(csv.DictReader((HERE / "bloomberg_dataset.csv").open(encoding="utf-8-sig")))
        need = {}
        for r in rows:
            if r.get("cik") and r.get("default_date"):
                d = dt.date.fromisoformat(r["default_date"])
                need.setdefault(int(r["cik"]), []).append((d, r))
        by_year = {}
        defaults = []
        seen = set()
        for cik, items in need.items():
            for d, r in items:
                for y in range(d.year, YEARS.start - 1, -1):
                    if y not in by_year:
                        by_year[y] = figures(tmp, y) if y in YEARS else {}
                        print(f"  frames for {y} loaded", flush=True)
                    f = by_year[y].get(cik)
                    if not f or not f.get("end") or dt.date.fromisoformat(f["end"]) >= d:
                        continue
                    if (d - dt.date.fromisoformat(f["end"])).days > MAX_LAG_DAYS:
                        break                 # figures from long before the default say little about it
                    s = scores(f)
                    if s and (cik, f["end"]) not in seen:
                        seen.add((cik, f["end"]))   # a company that defaulted twice on the same figures counts once
                        defaults.append(dict(s, company=r["company"], industry=r["industry"], sic=r.get("sic"),
                                             default_date=r["default_date"], fiscal_year_end=f["end"]))
                    break

        out = {"built": dt.date.today().isoformat(), "peer_years": list(PEER_YEARS),
               "source": "SEC EDGAR XBRL frames (us-gaap and dei), every US public company",
               "industries": {}}
        for cik, p in peers.items():
            ind = industry_of_sic(p.get("sic"))
            if not ind:
                continue
            g = out["industries"].setdefault(ind, {"peers": {"zpp": [], "z": []}, "defaults": []})
            for k in ("zpp", "z"):
                if k in p:
                    g["peers"][k].append([p[k], p["assets_mm"]])      # score, total assets ($mm)
        for d in defaults:
            g = out["industries"].setdefault(d["industry"], {"peers": {"zpp": [], "z": []}, "defaults": []})
            g["defaults"].append(d)
        for g in out["industries"].values():
            for k in g["peers"]:
                g["peers"][k].sort()
        OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
        print("industries:", {k: (len(v["peers"]["zpp"]), len(v["defaults"])) for k, v in out["industries"].items()})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
