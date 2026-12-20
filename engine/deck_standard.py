"""The standard credit approach (Milestone 14): the team's standard set of slides, with a few of them combined.

The combined slides are built from the tables the results tabs already recorded (slides.Section), so every number
on them is the number on screen:

  Fair price and bond terms            the key terms (as on the XPO deck's Executive Summary) + the fair price
  Free cash flow: Base and Downside    free cash flow (both cases), left after payouts (Downside), net leverage (both)
  Debt maturities and liquidity        the maturity chart, liquidity at the big maturity walls (both cases), and the
                                       refinancing rate and interest change a year
  Debt capacity and recovery           total new debt capacity in one line (+ a Downside bullet) and the recovery
  Altman Z-score and loan to value     the Z-score (both cases, with its graph) + loan to value and the share price
"""
from __future__ import annotations

from typing import Optional

from . import slides as old

SHEET = "Standard"
FAIR = f"{SHEET} | fair price and bond terms"
FCF = f"{SHEET} | free cash flow"
MATURITIES = f"{SHEET} | debt maturities and liquidity"
CAPACITY = f"{SHEET} | debt capacity and recovery"
ALTMAN = f"{SHEET} | altman z-score and loan to value"

# the standard set, in its order (None = the title slide)
STANDARD_KEYS = (None, FAIR, "EBITDA | EBITDA: issuer vs. yours", "Covenant terms | Covenants: key findings",
                 "Covenant terms | Covenant tests and headroom", FCF, MATURITIES, CAPACITY, ALTMAN)

# the key terms, in the XPO deck's order: (row name, fact)
TERMS = [("Issuer", "issuer"), ("Security / ranking", "security"), ("Capital structure", "capital_structure"),
         ("Coupon", "coupon"), ("Issued", "issued"), ("Maturity", "maturity"), ("Amount outstanding", "amount"),
         ("Dirty price / clean price", "price"), ("YTW / YTM", "ytw"), ("Spread (OAS)", "spread"),
         ("Ratings", "ratings"), ("Call structure", "call"), ("Mod. duration", "duration"), ("CUSIP", "cusip")]


# ------------------------------------------------------------------------------------------------ helpers

def _cell(text: str, color: str = "") -> dict:
    return {"text": text, "color": color, "under": False}


def _row(label: str, cells: list, cls: str = "") -> dict:
    return {"label": label, "formula": "", "cls": cls,
            "cells": [c if isinstance(c, dict) else _cell(str(c)) for c in cells]}


def _table(title: str, columns: list, rows: list, first: str = "") -> dict:
    return {"sheet": SHEET, "title": title, "first": first, "columns": columns, "rows": rows}


def _find(secs: list, start: str) -> list:
    """Every section whose title starts with start, in list order (Base before Downside)."""
    return [s for s in secs if s.title.startswith(start) or s.name.startswith(start)]


def _scenario_pair(secs: list, start: str) -> tuple:
    """(Base, Downside) sections of a scenario table (None where missing)."""
    found = [s for s in _find(secs, start) if not s.key.startswith(("All scenarios", SHEET))]
    return (found[0] if found else None), (found[1] if len(found) > 1 else None)


def _year_table(sec) -> Optional[dict]:
    return next((t for t in (sec.tables if sec else []) if t.get("columns") and not old._is_cards(t)), None)


def _cards(sec) -> Optional[dict]:
    return next((t for t in (sec.tables if sec else []) if old._is_cards(t)), None)


def _get(t: Optional[dict], start: str) -> Optional[dict]:
    return next((r for r in (t or {}).get("rows", []) if r["label"].startswith(start)), None)


def _num(cell: dict) -> Optional[float]:
    return old._number(cell.get("text", ""))


def _money(v: float) -> str:
    return f"-${-v:,.0f}mm" if v < 0 else f"${v:,.0f}mm"


def _cols_from(t: dict, keep) -> list:
    return [i for i, c in enumerate(t["columns"]) if keep(c)]


# ------------------------------------------------------------------------------------------------ the slides

def fair_price(secs: list, facts: dict) -> Optional[old.Section]:
    """The key terms (as on the XPO deck's Executive Summary) and the fair price against today's price."""
    rows = [_row(name, [facts[k] if facts.get(k) else "[fill in]"]) for name, k in TERMS]
    if not facts.get("issuer"):
        return None
    tables = [_table("Fair price and bond terms", ["Detail"], rows, first="Term")]
    tiles, notes = [], []
    if facts.get("fair_clean") and facts.get("clean_price"):
        mis = facts["fair_clean"] - facts["clean_price"]
        tiles.append(_row("Fair value", [f"{facts['fair_clean']:.2f}",
                                         f"vs {facts['clean_price']:.2f} today ({mis:+.2f} points)"]))
        notes.append(f"Fair value {facts['fair_clean']:.2f} vs {facts['clean_price']:.2f} today: "
                     f"{mis:+.2f} points, so the bond looks {'cheap' if mis > 0 else 'rich' if mis < 0 else 'fair'}.")
    fair = next(iter(_find(secs, "Fair price")), None)
    spread = _cards(fair)
    for r in (spread or {}).get("rows", [])[:2]:
        tiles.append(r)
    if fair:
        notes += [n for n in fair.commentary if n not in notes]
    if tiles:
        tables.append(_table("Fair price and bond terms", ["Value", "Note"], tiles))
    missing = [name for name, k in TERMS if not facts.get(k)]
    if missing:
        notes.append("To fill in from Bloomberg: " + ", ".join(missing) + ".")
    return old.Section(FAIR, "Fair price and bond terms", "Fair Price and Bond Terms", "", tables,
                       default=False, commentary=notes[:5])


def free_cash_flow(secs: list) -> Optional[old.Section]:
    """Free cash flow in both cases, what is left after payouts in the Downside, and net leverage in both."""
    base, down = (_year_table(s) for s in _scenario_pair(secs, "Free cash flow"))
    if not base or not down:
        return None
    keep = _cols_from(base, lambda c: c.endswith("P"))
    last_a = [i for i, c in enumerate(base["columns"]) if c.endswith("A")][-1:]
    keep = last_a + keep
    pick = lambda r: [r["cells"][i] for i in keep]
    want = [("Free cash flow: Base", base, "Free cash flow", "total"),
            ("Free cash flow: Downside", down, "Free cash flow", "total"),
            ("Left after payouts: Downside", down, "Left after payouts", ""),
            ("Total net leverage: Base", base, "Total net leverage", ""),
            ("Total net leverage: Downside", down, "Total net leverage", "")]
    rows = [_row(name, pick(r), cls) for name, t, start, cls in want if (r := _get(t, start))]
    cols = [base["columns"][i] for i in keep]
    proj = [i for i, c in enumerate(cols) if c.endswith("P")]
    notes = []

    def series(r):
        return [_num(c) for c in r["cells"]]
    fb, fd = (series(r) for r in rows[:2])
    sb, sd = sum(fb[i] or 0 for i in proj), sum(fd[i] or 0 for i in proj)
    span = f"{cols[proj[0]]}–{cols[proj[-1]]}" if proj else ""
    notes.append(f"Free cash flow {span}: {_money(sb)} in the Base case and {_money(sd)} in the Downside "
                 f"({_money(sb - sd)} less).")
    left = next((r for r in rows if r["label"].startswith("Left after")), None)
    if left:
        v = [(series(left)[i], cols[i]) for i in proj if series(left)[i] is not None]
        if v:
            lo = min(v)
            notes.append(f"Downside, after buybacks and dividends: {'a shortfall of ' + _money(-lo[0]) if lo[0] < 0 else _money(lo[0]) + ' left'} "
                         f"in its weakest year ({lo[1]}).")
    lev = {r["label"]: series(r) for r in rows if r["label"].startswith("Total net leverage")}
    lb, ld = lev.get("Total net leverage: Base"), lev.get("Total net leverage: Downside")
    if lb and ld:
        peak = max(((ld[i], cols[i]) for i in proj if ld[i] is not None), default=None)
        if peak:
            notes.append(f"Total net leverage peaks at {peak[0]:.2f}x in {peak[1]} in the Downside; in the Base it "
                         f"goes to {lb[proj[-1]]:.2f}x by {cols[proj[-1]]}.")
    s0 = _scenario_pair(secs, "Free cash flow")[0]
    if s0 and s0.commentary:
        notes.append(s0.commentary[0])
    return old.Section(FCF, "Free cash flow: Base and Downside", "Free Cash Flow: Base and Downside", "",
                       [_table("Free cash flow: Base and Downside", cols, rows)], default=False, commentary=notes)


def _walls(liq: dict, mat: Optional[dict]) -> list:
    """The big maturity walls: the year with the most debt due, and the year our bond matures."""
    due = _get(liq, "Debt maturing")
    if not due:
        return []
    amounts = {c: _num(x) for c, x in zip(liq["columns"], due["cells"])}
    amounts = {c: v for c, v in amounts.items() if v}
    if not amounts:
        return []
    out = [max(amounts, key=amounts.get)]
    ours = _get(mat, "Our bond")
    if ours:
        for c, x in zip(mat["columns"], ours["cells"]):
            if _num(x) and c in liq["columns"] and c not in out:
                out.append(c)
    if len(out) == 1:
        rest = sorted((c for c in amounts if c not in out), key=amounts.get, reverse=True)
        out += rest[:1]
    return sorted(out)


def maturities(secs: list) -> Optional[old.Section]:
    """The maturity chart, liquidity at the big walls in both cases, and the refinancing rate and interest change."""
    mat_sec = next(iter(_find(secs, "Debt maturities")), None)
    b_sec, d_sec = _scenario_pair(secs, "Liquidity vs. maturities")
    base, down = _year_table(b_sec), _year_table(d_sec)
    mat = _year_table(mat_sec)
    if not base or not mat_sec:
        return None
    walls = _walls(base, mat)
    idx = [base["columns"].index(y) for y in walls]
    rows = []
    due = _get(base, "Debt maturing")
    rows.append(_row("Debt maturing", [due["cells"][i] for i in idx], "total"))
    for case, t in (("Base", base), ("Downside", down)):
        if not t:
            continue
        for start, name in (("Liquidity going", "Liquidity"), ("Liquidity ÷", "Liquidity ÷ maturities")):
            r = _get(t, start)
            if r:
                rows.append(_row(f"{name}: {case}", [r["cells"][i] for i in idx]))
    tables = []
    if not (mat_sec.chart and mat_sec.chart.get("series")):
        tables.append(mat)
    tables.append(_table("Liquidity at the maturity walls", walls, rows))
    refi = next(iter(_find(secs, "Refinancing")), None)
    rc = _cards(refi)
    tiles = []
    for start, name in (("New rate", "Refinancing rate"), ("Interest change", "Interest change a year")):
        r = _get(rc, start)
        if r:
            tiles.append(_row(name, [c["text"] for c in r["cells"]]))
    if tiles:
        t = _table("Refinancing", ["Value", "Note"], tiles)
        t["beside"] = True                       # in the corner, beside the liquidity table
        tables.append(t)
    notes = list(mat_sec.commentary[:1])
    ratio = {case: _get(t, "Liquidity ÷") for case, t in (("Base", base), ("Downside", down)) if t}
    for i, y in zip(idx, walls):
        vb = ratio.get("Base")["cells"][i]["text"] if ratio.get("Base") else ""
        vd = ratio.get("Downside")["cells"][i]["text"] if ratio.get("Downside") else ""
        notes.append(f"{y}: {due['cells'][i]['text']} due; liquidity covers it {vb} in the Base"
                     + (f" and {vd} in the Downside" if vd else "") + ".")
    if refi and len(refi.commentary) > 1:
        notes.append(refi.commentary[1])
    return old.Section(MATURITIES, "Debt maturities and liquidity", "Debt Maturities and Liquidity", "", tables,
                       default=False, commentary=notes[:4], chart=mat_sec.chart)


def capacity_recovery(secs: list) -> Optional[old.Section]:
    """Total new debt capacity in one line (with a Downside bullet), and the recovery with its three boxes."""
    base, down = (_year_table(s) for s in _scenario_pair(secs, "New debt capacity"))
    rec = next(iter(_find(secs, "Recovery")), None)
    if not base and not rec:
        return None
    tables, notes = [], []
    if base:
        start = base["columns"].index("LTM") if "LTM" in base["columns"] else 0
        cols = base["columns"][start:]
        tot = _get(base, "Total new debt capacity")
        if tot:
            cells = tot["cells"][start:]
            tables.append(_table("Total new debt capacity", cols, [_row("Total new debt capacity: Base", cells,
                                                                        "total")]))
            v = [_num(c) for c in cells]
            vals = [(x, c) for x, c in zip(v, cols) if x is not None]
            if vals:
                rising = all(b[0] >= a[0] for a, b in zip(vals, vals[1:]))
                lo = min(vals)
                notes.append(f"Base: new debt capacity stays above {_money(lo[0])} every year"
                             + (" and keeps rising" if rising else "") + f", to {_money(vals[-1][0])} by {vals[-1][1]}.")
        dt = _get(down, "Total new debt capacity") if down else None
        if dt:
            dv = [(x, c) for x, c in zip((_num(c) for c in dt["cells"][start:]), cols) if x is not None]
            if dv:
                lo = min(dv)
                tail = (f", then recovers to {_money(dv[-1][0])} by {dv[-1][1]}" if lo[1] != dv[-1][1] else "")
                notes.append(f"Downside: it falls to its lowest, {_money(lo[0])} in {lo[1]}{tail}.")
    rc = _cards(rec)
    if rc:
        tables.append(_table("Recovery", ["Value", "Note"], rc["rows"][:3]))
    if rec:
        notes += rec.commentary[:3]
    return old.Section(CAPACITY, "Debt capacity and recovery", "Debt Capacity and Recovery", "", tables,
                       default=False, commentary=notes[:6])


def altman_ltv(secs: list) -> Optional[old.Section]:
    """The Altman Z-score (both cases, with its graph) with loan to value and the share price beside it."""
    z = next(iter(_find(secs, "Altman")), None)
    if not z:
        return None
    zt = _year_table(z)
    tables = [zt] if zt else []
    eq = _cards(next(iter(_find(secs, "Equity cushion")), None))
    tiles = [r for r in (_get(eq, "Loan-to-value"), _get(eq, "Share price")) if r]
    tiles = [_row("Loan to value" if r["label"].startswith("Loan") else r["label"], [c["text"] for c in r["cells"]])
             for r in tiles]
    if tiles:
        tables.append(_table("Market measures", ["Value", "Note"], tiles))
    notes = list(z.commentary[:3])
    if tiles:
        bits = [f"{t['label'].lower()} {t['cells'][0]['text']} ({t['cells'][1]['text']})" for t in tiles]
        notes.append("Market measures, separate from the Z-score: " + "; ".join(bits) + ".")
    return old.Section(ALTMAN, "Altman Z-score and loan to value", "Altman Z-Score and Loan to Value", "", tables,
                       default=False, commentary=notes[:5])


def sections(secs: list, facts: dict) -> list:
    """The combined slides that can be made from the results (each needs its parts)."""
    out = []
    for make in (lambda: fair_price(secs, facts), lambda: free_cash_flow(secs), lambda: maturities(secs),
                 lambda: capacity_recovery(secs), lambda: altman_ltv(secs)):
        s = make()
        if s is not None and s.tables:
            out.append(s)
    return out


def rank(key: Optional[str]) -> int:
    """Where a slide goes in the standard set's order (unlisted slides after it)."""
    return STANDARD_KEYS.index(key) if key in STANDARD_KEYS else len(STANDARD_KEYS)
