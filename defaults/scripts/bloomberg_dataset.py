"""Every-industry defaults, step 3: one row per default from the Bloomberg defaulted-bond sheet, for every
industry, in the same columns as transport_dataset.csv. Saves defaults/bloomberg_dataset.csv.

- Industry: from the SEC code found by bloomberg_match.py. US companies SEC does not know by the Bloomberg name
  (private companies with 144A bonds, and subsidiaries of SEC filers) get their code from defaults/bloomberg_extra.csv,
  set by hand from the company's business; where a parent files with the SEC, its record is used instead. The rest
  (foreign companies, churches and schools, trusts and securitisations) are left out, and counted.
- One default per company; a default more than 2 years after the last one counts as a new default.
- The bond shown: the one with a recovery rate if any (senior unsecured first), else the largest.
- Ratios: last fiscal year ending before the default, from sec_figures.json (sec_ratios.py).
- Why it defaulted is left blank: the app researches it when asked (engine/default_research.py).
- Defaults already in the hand-researched transportation set are skipped: that research is kept instead.

Run:  .venv/Scripts/python defaults/scripts/bloomberg_dataset.py
"""
import csv
import re
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(Path(__file__).parent))
from engine import default_history as dh            # noqa: E402
from build_dataset import ECONOMY, MOODYS_TO_SP, AVG_RECOVERY, sp_rate   # noqa: E402
from bloomberg_match import norm                     # noqa: E402

import urllib.parse
import urllib.request

from engine import default_research as dres            # noqa: E402

UA = "CreditWizard research script admin@example.com"
SKIP_SIC = {"6189", "6221"}            # asset-backed securities vehicles, commodity pools: not operating companies
RANK_ORDER = ["Sr Unsecured", "Unsecured", "Sr Subordinated", "Subordinated", "Jr Subordinated", "2nd lien",
              "Secured", "1st lien"]


def fnum(v):
    try:
        f = float(v)
        return None if f != f else f
    except (TypeError, ValueError):
        return None


def date(v):
    try:
        return pd.to_datetime(v).date()
    except (TypeError, ValueError):
        return None


def clean_rating(v) -> str:
    r = str(v or "").replace("*-", "").replace("*+", "").replace("*", "").strip()
    return "" if r in ("nan", "NR", "WR", "#N/A N/A") else r


def pick_bond(rows: list) -> dict:
    def key(b):
        rec = fnum(b["Bond Recovery Rate"]) is not None or fnum(b["Bloomberg Recovery Rate"]) is not None
        rank = RANK_ORDER.index(b["Payment Rank"]) if b["Payment Rank"] in RANK_ORDER else 99
        return (not rec, rank, -(fnum(b["Amt Issued"]) or 0))
    return sorted(rows, key=key)[0]


def ratios(figs: dict, default: dt.date) -> dict:
    """The ratios for the last fiscal year that ended before the default (within 2 years)."""
    if not figs:
        return {}
    years = sorted((e for e, v in figs.items() if "OperatingIncomeLoss" in v
                    and dt.date.fromisoformat(e) < default and (default - dt.date.fromisoformat(e)).days < 730),
                   reverse=True)
    if not years:
        return {}
    end = years[0]
    f = figs[end]
    e_date = dt.date.fromisoformat(end)

    def inst(*names):           # balance-sheet figure dated closest to the year end (within 100 days)
        best = None
        for e, v in figs.items():
            gap = abs((dt.date.fromisoformat(e) - e_date).days)
            if gap <= 100 and any(n in v for n in names) and (best is None or gap < best[0]):
                best = (gap, v)
        return best[1] if best else {}

    def first(src, *names):
        return next((src[n] for n in names if n in src), None)

    op = f.get("OperatingIncomeLoss")
    da = first(f, "DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
               "DepreciationAmortizationAndAccretionNet", "Depreciation")
    imp = sum(f.get(n, 0) for n in ("AssetImpairmentCharges", "GoodwillImpairmentLoss",
                                    "ImpairmentOfLongLivedAssetsHeldForUse"))
    interest = first(f, "InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt")
    capex = f.get("PaymentsToAcquirePropertyPlantAndEquipment")
    b = inst("LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations")
    if "LongTermDebt" in b:
        debt = b["LongTermDebt"]
    elif "LongTermDebtNoncurrent" in b:
        debt = b["LongTermDebtNoncurrent"] + (b.get("LongTermDebtCurrent") or b.get("DebtCurrent") or 0)
    elif "LongTermDebtAndCapitalLeaseObligations" in b:
        debt = b["LongTermDebtAndCapitalLeaseObligations"] + b.get("LongTermDebtAndCapitalLeaseObligationsCurrent", 0)
    else:
        debt = None
    cash = inst("CashAndCashEquivalentsAtCarryingValue").get("CashAndCashEquivalentsAtCarryingValue")
    out = {"ratios_fiscal_year": f"FY ending {end}", "debt_mm_last_10k": "" if debt is None else round(debt / 1e6, 1),
           "cash_mm_last_10k": "" if cash is None else round(cash / 1e6, 1)}
    if da is None:
        return out
    ebitda = op + da + imp
    if debt is not None:                # EBITDA at or near zero makes leverage meaningless ("n.m.")
        out["leverage"] = "n.m." if ebitda <= 0 or debt / ebitda > 50 else round(debt / ebitda, 1)
    if interest and ebitda / interest <= 20:    # above 20x for a company about to default: the interest
        out["interest_coverage"] = round(ebitda / interest, 1)      # figure is not its full interest bill
        if capex is not None:
            out["fccr"] = round((ebitda - capex) / interest, 1)
    return out


def _json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    __import__("time").sleep(0.15)
    return data


def find_sec(name: str, cache: dict) -> dict | None:
    """{cik, sic, edgar_name} of the SEC filer whose name starts with `name`, or None (cached)."""
    if name in cache:
        return cache[name]
    want = dh._norm(name)
    found = None
    try:
        hits = _json("https://efts.sec.gov/LATEST/search-index?keysTyped=" +
                     urllib.parse.quote(name.replace("&", " ")))["hits"]["hits"]
    except Exception as e:              # noqa: BLE001  (search busy or refuses the name: use the hand-set code)
        print(f"  SEC search failed for {name}: {e}")
        return None
    for h in hits:
        entity = h["_source"].get("entity", "").split("(")[0]
        if dh._norm(entity).split()[:len(want.split())] == want.split():     # whole words: PHI is not PHINIA
            cik = str(h["_id"]).zfill(10)
            sub = _json(f"https://data.sec.gov/submissions/CIK{cik}.json")
            found = {"cik": cik, "sic": sub.get("sic", ""), "edgar_name": sub.get("name", entity)}
            break
    cache[name] = found
    return found


FOREIGN = re.compile(r"(?i)\b(ltd|limited|sa|sarl|bv|plc|pte|pty|tbk|pt|as|ab|asa|ag|gmbh|nv|sab|spa|oyj|bhd|"
                     r"de cv|ulc|sukuk|lux|luxembourg|cayman|bvi|dac|sapi|ltda|jsc|pcl|cjsc|fzco|cooperatief|sas|"
                     r"sac|dd|sca|scc|s/a)\b")


def why_left_out(issuer: str, bb_industry: str) -> str:
    """Plain-English group for an issuer that is not in the list."""
    if re.search(r"(?i)church|ministr|baptist|college|university|academy|school|faith|worship|pentecostal|"
                 r"congregation|temple|kidspeace|foundation", issuer):
        return "church, school or charity"
    if re.search(r"(?i)trust|cdo|pass through|securiti|funding|receivables|\bclo\b|capital markets|spc\b|royalty",
                 issuer) or bb_industry == "SPECIAL PURPOSE":
        return "trust, securitisation or other special-purpose vehicle"
    if FOREIGN.search(issuer):
        return "foreign issuer"
    return "not identified as a US operating company (wind-down shells, unknown names, foreign groups)"


def main():
    sheet = pd.read_excel(HERE / "bloomberg" / "bb_defaults_values.xlsx").to_dict("records")
    matches = json.loads((HERE / "bloomberg_matches.json").read_text(encoding="utf-8"))
    figures = json.loads((HERE / "sec_figures.json").read_text(encoding="utf-8")) if (HERE / "sec_figures.json").exists() else {}
    hand = [(norm(b["Issuer Name"]), date(b["Default Date"]))
            for b in csv.DictReader((HERE / "transport_bb_bonds.csv").open(encoding="utf-8-sig"))]
    by_issuer = {}
    for b in sheet:
        d = date(b["Default Date"])
        if d and d.year >= dh.START_YEAR:
            by_issuer.setdefault(b["Issuer Name"], []).append({**b, "_d": d})
    extra_path = HERE / "bloomberg_extra.csv"
    extra = {r["issuer"]: r for r in csv.DictReader(extra_path.open(encoding="utf-8-sig"))} if extra_path.exists() else {}
    cache_path = HERE / "bloomberg_extra_matches.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    new_figures = 0
    ledger = []                         # what happened to every issuer in the sheet
    out, skipped = [], Counter()
    for issuer, bonds in by_issuer.items():
        m = dict(matches.get(issuer, {}))
        m["industry_source"] = "SEC code" if m.get("matched") else ""
        if not m.get("matched") and issuer in extra:
            e = extra[issuer]
            found = find_sec(e["sec_name"], cache) if e["sec_name"] else None
            if found and found["sic"] in ("6770", ""):      # SEC code of a former blank-check shell: use ours
                found = {**found, "sic": e["sic"]}
            if found:
                m = {"matched": True, **found, "industry_source": f"SEC code of {found['edgar_name']} ({e['note']})"}
            else:
                m = {"matched": True, "cik": "", "sic": e["sic"], "edgar_name": "",
                     "industry_source": f"set by hand: {e['note']} (no SEC record)"}
            if m["cik"] and m["cik"] not in figures:
                try:
                    figures[m["cik"]] = dres.company_figures(m["cik"])
                    new_figures += 1
                except dres.ResearchError:
                    figures[m["cik"]] = {}
        n_bonds = len(bonds)
        if not m.get("matched"):
            why = why_left_out(issuer, bonds[0].get("Issuer Industry", ""))
            skipped[why] += 1
            ledger.append({"issuer": issuer, "bonds": n_bonds, "outcome": "left out", "detail": why})
            continue
        if m["sic"] in SKIP_SIC:
            skipped["trust, securitisation or other special-purpose vehicle"] += 1
            ledger.append({"issuer": issuer, "bonds": n_bonds, "outcome": "left out",
                           "detail": "trust, securitisation or other special-purpose vehicle (SEC code)"})
            continue
        industry = dh.industry_of_sic(m["sic"])
        if not industry:
            skipped["industry code not in our groups"] += 1
            ledger.append({"issuer": issuer, "bonds": n_bonds, "outcome": "left out",
                           "detail": f"SEC code {m['sic']} is not in an industry group"})
            continue
        bonds.sort(key=lambda b: b["_d"])
        events, last = [], None
        for b in bonds:
            if last is None or (b["_d"] - last).days > 730:
                events.append([])
            events[-1].append(b)
            last = b["_d"]
        for k, ev in enumerate(events):
            when = ev[0]["_d"]
            if any(n == norm(issuer) and hd and abs((hd - when).days) < 365 for n, hd in hand):
                skipped["already in the hand-researched transportation set"] += 1
                ledger.append({"issuer": issuer, "bonds": len(ev), "outcome": "in the list",
                               "detail": f"hand-researched transportation default ({when})"})
                continue
            b = pick_bond(ev)
            sp = clean_rating(b["S&P Initial Rating"])
            mo = MOODYS_TO_SP.get(clean_rating(b["Moody's Initial Rating"]), "")
            rating, src = (sp, "S&P") if sp else ((mo, "Moody's, converted") if mo else ("", ""))
            issue, maturity = date(b["Issue Date"]), date(b["Maturity"])
            term = (maturity - issue).days / 365.25 if issue and maturity else None
            pd_ = sp_rate(rating, term) if rating and term and term > 0 else None
            bond_rec, bb_rec = fnum(b["Bond Recovery Rate"]), fnum(b["Bloomberg Recovery Rate"])
            rec = bond_rec if bond_rec is not None else bb_rec
            amt = fnum(b["Amt Issued"])
            r = ratios(figures.get(m["cik"], {}), when)
            name = issuer.replace("/The", "").strip()
            out.append({
                "company": name + (" (later default)" if k else ""), "industry": industry,
                "business": dh.business_of_sic(m["sic"]) or "", "default_date": when.isoformat(),
                "default_type": "", "main_reason": "", "secondary_reasons": "", "paragraph": "",
                "reason_quote": "", "reason_source": "", "reason_url": "",
                "recovery_pct": "" if rec is None else round(rec * 100, 1),
                "recovery_basis": "" if rec is None else ("Bloomberg: the bond's recovery rate" if bond_rec is not None
                                                          else "Bloomberg's recovery estimate"),
                "recovery_source": "" if rec is None else "Bloomberg defaulted-bond sheet",
                "economy": next(e for s, e in reversed(ECONOMY) if when.isoformat() >= s),
                "bond": f"{b['Coupon']}% due {maturity.strftime('%m/%d/%Y') if maturity else '?'} ({b['Payment Rank']})",
                "amount_issued_mm": "" if amt is None else round(amt / 1e6, 1),
                "rating_at_issue": f"{rating} ({src})" if rating else "",
                "issue_date": str(issue or ""),
                "years_issue_to_default": round((when - issue).days / 365.25, 1) if issue else "",
                "sp_default_rate_over_term_pct": "" if pd_ is None else pd_,
                "expected_loss_at_issue_pct": "" if pd_ is None else round(pd_ * (1 - AVG_RECOVERY), 1),
                "leverage": r.get("leverage", ""), "interest_coverage": r.get("interest_coverage", ""),
                "fccr": r.get("fccr", ""), "debt_mm_last_10k": r.get("debt_mm_last_10k", ""),
                "cash_mm_last_10k": r.get("cash_mm_last_10k", ""), "ratios_fiscal_year": r.get("ratios_fiscal_year", ""),
                "pe_owned": "", "re_default": "Yes" if k else ("" if len(events) == 1 else "No (defaulted again later)"),
                "cik": m["cik"], "sic": m["sic"], "edgar_name": m["edgar_name"],
                "industry_source": m["industry_source"], "bloomberg_issuer": issuer, "bonds_in_sheet": len(ev),
                "ratios_source": "SEC XBRL (company-reported figures)" if r.get("ratios_fiscal_year") else "",
            })
    out.sort(key=lambda x: (x["default_date"], x["recovery_pct"] != "", x["leverage"] != ""), reverse=True)
    hand_rows = list(csv.DictReader((HERE / "transport_dataset.csv").open(encoding="utf-8-sig")))

    def first_word(name):
        return (dh._norm(name).split() or [""])[0]

    def days(a, b):
        return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)

    kept = []                           # one company filing under two issuer names: keep one row
    for x in out:
        same_cik = any(x["cik"] and k["cik"] == x["cik"] and days(k["default_date"], x["default_date"]) <= 90
                       for k in kept)
        same_name = any(first_word(k["company"]) == first_word(x["company"]) and
                        days(k["default_date"], x["default_date"]) <= 365
                        for k in kept + [{"company": h["company"], "default_date": h["default_date"]}
                                         for h in hand_rows] if not (x["cik"] and k.get("cik") == x["cik"]))
        if same_cik or (not x["cik"] or x["industry_source"] != "SEC code") and same_name:
            skipped["same company and default under another issuer name"] += 1
            twin = next((k for k in kept if first_word(k["company"]) == first_word(x["company"]) or
                         (x["cik"] and k["cik"] == x["cik"])), None)
            ledger.append({"issuer": x["bloomberg_issuer"], "bonds": x["bonds_in_sheet"], "outcome": "in the list",
                           "detail": "same default as " + (twin["company"] if twin else "a hand-researched "
                                                           "transportation default") + f" ({x['default_date']})"})
            continue
        kept.append(x)
        ledger.append({"issuer": x["bloomberg_issuer"], "bonds": x["bonds_in_sheet"], "outcome": "in the list",
                       "detail": f"its own row ({x['default_date']})"})
    out = kept
    cache_path.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")
    if new_figures:
        (HERE / "sec_figures.json").write_text(json.dumps(figures, sort_keys=True), encoding="utf-8")
    with (HERE / "bloomberg_dataset.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    print(f"{len(out)} defaults saved")
    print("by industry:", Counter(x["industry"] for x in out).most_common())
    print("with leverage:", sum(1 for x in out if x["leverage"] != ""), " with recovery:",
          sum(1 for x in out if x["recovery_pct"] != ""), " with rating:", sum(1 for x in out if x["rating_at_issue"]))
    with (HERE / "bloomberg_issuers.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["issuer", "bonds", "outcome", "detail"])
        w.writeheader()
        w.writerows(sorted(ledger, key=lambda r: (r["outcome"], r["issuer"])))
    issuers = {}
    for r in ledger:
        issuers.setdefault(r["issuer"], set()).add(r["outcome"])
    print(f"issuers in the sheet: {len(by_issuer)}; in the list: "
          f"{sum(1 for v in issuers.values() if 'in the list' in v)}; left out: "
          f"{sum(1 for v in issuers.values() if v == {'left out'})}; accounted for: {len(issuers)}")
    print("left out:", dict(skipped))
    print("added from bloomberg_extra.csv:", sum(1 for x in out if x["industry_source"] != "SEC code"),
          "of which with an SEC record:", sum(1 for x in out if x["industry_source"].startswith("SEC code of")))


if __name__ == "__main__":
    main()
