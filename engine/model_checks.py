"""A careful read of a team model, looking for things that are wrong or look odd.

Two kinds of findings:
  MODEL - problems in the team's spreadsheet itself (checks that do not tie,
          placeholder labels, rows that do not add up, mislabelled ratios)
  APP   - things in the model that change the numbers this app shows
          (aggressive projections, add-backs treated differently, cash plugs)

Every check finds rows by their LABEL, never by cell address, so it works on
any team's model built from the CREDIT template. Nothing company-specific here.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Optional

import openpyxl

from .explain import money, pct, times
from .model_loader import ADJ, FMI, OUT, _norm, _num

MODEL, APP = "model", "app"
MATERIAL = 10_000      # $10mm: smaller differences are details, not high-priority issues
SEG = "Segment analysis"


@dataclass
class Finding:
    kind: str          # MODEL or APP
    text: str
    tab: str = ""


def _label(row, max_col=4) -> Optional[str]:
    return next((str(c.value).strip() for c in row[:max_col] if isinstance(c.value, str) and c.value.strip()), None)


def _period_values(ws, r: int, cols: dict) -> dict:
    return {k: _num(ws.cell(row=r, column=c).value) for c, k in cols.items()}


def _fmt_periods(vals: dict, fmt=money) -> str:
    return ", ".join(f"{fmt(v)} ({k})" for k, v in vals.items())


def _header_cols(ws, row_idx: int) -> dict:
    """column -> period label for a header row with years / 'LTM'."""
    out = {}
    for c in ws[row_idx]:
        v = c.value
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 1900 <= v <= 2100:
            out[c.column] = str(int(v))
        elif isinstance(v, str) and "ltm" in v.lower() and "LTM" not in out.values():
            out[c.column] = "LTM"
    return out


# ------------------------------------------------------------ model checks

def check_rows(wb) -> list:
    """Rows the team built as checks ('Check (should be 0)', 'Balance check', 'Debt balance: OK')."""
    out = []
    for ws in wb.worksheets:
        header = None
        for row in ws.iter_rows():
            cols = _header_cols(ws, row[0].row)
            if len(cols) >= 2:
                header = cols
            lab = _label(row)
            if lab is None:
                continue
            low = lab.lower()
            if "check" not in low and not low.startswith("debt balance"):
                continue
            if not header:
                continue
            vals = {header[c.column]: c.value for c in row if c.column in header}
            nums = {k: v for k, v in vals.items() if isinstance(v, (int, float)) and abs(v) > MATERIAL}
            texts = {k: v for k, v in vals.items() if isinstance(v, str) and v.strip().upper() not in ("OK", "")}
            if nums:
                out.append(Finding(MODEL, f"{ws.title} tab: '{lab}' is off by "
                                          f"{_fmt_periods(nums, lambda x: money(x, 1))}.", ws.title))
            if texts:
                out.append(Finding(MODEL, f"{ws.title} tab: '{lab}' shows "
                                          + ", ".join(f"'{v}' ({k})" for k, v in texts.items()) + ".", ws.title))
    return out


def placeholder_labels(wb) -> list:
    out = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row[:6]:
                if isinstance(c.value, str) and re.search(r"\$?XX(\.X)?\b", c.value):
                    out.append(Finding(MODEL, f"{ws.title} tab: placeholder label "
                                              f"'{c.value.strip()[:70]}'.", ws.title))
    return out


ERRORS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#NUM!", "#NULL!")   # not #N/A: models use =NA() on purpose


def error_cells(wb) -> list:
    """Rows with Excel errors (#REF!, #DIV/0!, ...), one line per tab."""
    out = []
    for ws in wb.worksheets:
        bad = []
        for row in ws.iter_rows():
            if any(isinstance(c.value, str) and c.value.strip() in ERRORS for c in row):
                lab = _label(row) or f"row {row[0].row}"
                err = next(c.value.strip() for c in row if isinstance(c.value, str) and c.value.strip() in ERRORS)
                if lab not in [b[0] for b in bad]:
                    bad.append((lab, err))
        if bad:
            shown = ", ".join(f"'{lab}'" for lab, _ in bad[:3]) + (f" and {len(bad) - 3} more" if len(bad) > 3 else "")
            out.append(Finding(MODEL, f"{ws.title} tab: {bad[0][1]} errors in {shown}.", ws.title))
    return out


def adjusted_tab_checks(wb, model) -> list:
    """LTM add-backs should equal last fiscal year + 9M this year - 9M last year;
    and a zero stock-based comp add-back next to a forecast that has stock-based comp."""
    if ADJ not in wb.sheetnames:
        return []
    ws = wb[ADJ]
    out = []
    header = None
    for row in ws.iter_rows():
        texts = [_norm(c.value) for c in row]
        if any("% of application" in t for t in texts):
            header = row
            break
    if header is None:
        return []
    fy_cols, ltm_col, nine = {}, None, {}
    for c in header:
        t = _norm(c.value)
        if isinstance(c.value, (int, float)) and 1900 <= c.value <= 2100:
            fy_cols[int(c.value)] = c.column
        elif t.startswith("9m"):
            m = re.search(r"(20\d\d)", t)
            if m:
                nine[int(m.group(1))] = c.column
        elif "ltm" in t and "credit" not in t:
            ltm_col = c.column
    if ltm_col and len(nine) >= 2 and fy_cols:
        cur, prev = max(nine), min(nine)
        fy = fy_cols.get(prev) or fy_cols[max(fy_cols)]
        bad = []
        for row in ws.iter_rows(min_row=header[0].row + 1):
            lab = _label(row, 3)
            if not lab or _norm(lab).startswith(("adj", "reported", "check", "memo", "xpo reported")):
                continue
            f_, a, b, ltm = (_num(ws.cell(row=row[0].row, column=c).value) for c in (fy, nine[cur], nine[prev], ltm_col))
            if None in (f_, a, b, ltm):
                continue
            want = f_ + a - b
            if abs(want - ltm) > MATERIAL:
                short = re.split(r"[(:]", lab)[0].strip().lower()
                bad.append(f"{short} {money(ltm, 1)} vs. {money(want, 1)}")
        if bad:
            out.append(Finding(MODEL, f"{ADJ} tab: LTM " + ", ".join(bad) + f" (FY {prev} + 9M {cur} − 9M {prev}).",
                               ADJ))
    return out


def income_statement_ties(model) -> list:
    out = []
    bad = []
    for p in model.periods:
        e, ebit, dna = (model.lines.get(k, {}).get(p.key) for k in ("ebitda", "ebit", "dna"))
        if None not in (e, ebit, dna) and abs(e - (ebit + dna)) > 1000:
            bad.append(f"{p.key}: EBITDA {money(e)} vs. EBIT + D&A {money(ebit + dna)}")
    if bad:
        out.append(Finding(MODEL, "EBITDA does not equal EBIT + D&A in " + "; ".join(bad) + ".", FMI))
    adj, e, ab, sbc = (model.lines.get(k, {}) for k in ("adj_ebitda", "ebitda", "ebitda_addbacks", "sbc"))
    # stock-based compensation may be its own add-back row (the models the app builds put it there)
    bad = [p.key for p in model.periods if None not in (adj.get(p.key), e.get(p.key), ab.get(p.key))
           and abs(adj[p.key] - e[p.key] - ab[p.key]) > 1000
           and abs(adj[p.key] - e[p.key] - ab[p.key] - (sbc.get(p.key) or 0)) > 1000]
    if bad:
        out.append(Finding(MODEL, "Adj. EBITDA does not equal EBITDA + add-backs in " + ", ".join(bad) + ".", FMI))
    cash, chg = model.lines.get("cash", {}), model.lines.get("net_change_cash", {})
    keys = [p.key for p in model.periods if p.kind in ("A", "P") and not p.extended]    # not the years the app adds
    bad = []
    for a, b in zip(keys, keys[1:]):
        if b.endswith("P") and None not in (cash.get(a), cash.get(b), chg.get(b)) and \
                abs(cash[a] + chg[b] - cash[b]) > 1000:
            bad.append(f"{b}: {money(cash[a])} + change {money(chg[b])} ≠ {money(cash[b])}")
    if bad:
        out.append(Finding(MODEL, "Cash does not roll forward with the cash flow statement: " + "; ".join(bad) + ".",
                           FMI))
    return out


def segment_ties(wb, model) -> list:
    if SEG not in wb.sheetnames:
        return []
    ws = wb[SEG]
    header = None
    for row in ws.iter_rows():
        cols = _header_cols(ws, row[0].row)
        if len(cols) >= 3:
            header = cols
            break
    if not header:
        return []
    rows = [r for r in ws.iter_rows() if _norm(_label(r)) == "total revenue"]
    if not rows:
        return []
    seg = _period_values(ws, rows[0][0].row, header)
    rev = model.lines.get("revenue", {})
    bad = []
    for y, v in seg.items():
        k = next((p.key for p in model.periods if p.kind in ("A", "P") and str(p.year) == y), None)
        if k and v and rev.get(k) and abs(v - rev[k]) > 0.005 * rev[k]:
            bad.append(f"{k}: segments {money(v)} vs. income statement {money(rev[k])}")
    return [Finding(MODEL, "Segment revenue does not add up to income statement revenue: " + "; ".join(bad) + ".",
                    SEG)] if bad else []


def output_tab_labels(wb, model, cap, minor: bool = False) -> list:
    """Ratios on the Output tab whose label does not match what they measure."""
    if OUT not in wb.sheetnames:
        return []
    ws = wb[OUT]
    out = []
    header = None
    rows = {}
    for row in ws.iter_rows():
        cols = _header_cols(ws, row[0].row)
        if "LTM" in cols.values() and len(cols) >= 3:
            header = cols
        lab = _label(row)
        if lab and header:
            rows.setdefault(_norm(lab), _period_values(ws, row[0].row, header))
    first_lien = next((v for k, v in rows.items() if "1st lien" in k or "first lien" in k), None)
    adj = model.lines.get("adj_ebitda", {})
    if first_lien and cap is not None and first_lien.get("LTM"):
        credit_ltm = rows.get("adj. ebitda", {}).get("LTM") or adj.get("LTM")
        ours = cap.secured_debt / credit_ltm if credit_ltm else None
        if ours and first_lien["LTM"] > 1.3 * ours:
            out.append(Finding(MODEL, f"Output tab: 'Debt / Adj. EBITDA through 1st lien' is {times(first_lien['LTM'])} "
                                      f"(LTM), but secured debt gives {times(ours)}; it includes unsecured notes.",
                               OUT))
    dscr = rows.get("debt service coverage")
    cov = next((v for k, v in rows.items() if k.startswith("adj. ebitda / interest")), None)
    if minor and dscr and cov and all(dscr.get(k) == cov.get(k) for k in cov if cov.get(k) is not None):
        out.append(Finding(MODEL, "Output tab: 'Debt Service Coverage' equals EBITDA ÷ interest (no principal).", OUT))
    return out


# --------------------------------------------------- things that move our numbers

def projection_checks(model) -> list:
    out = []
    rev, adj = model.lines.get("revenue", {}), model.lines.get("adj_ebitda", {})
    hist = [p.key for p in model.periods if p.kind == "A"]
    proj = [p.key for p in model.projected if not p.extended]
    growth = lambda a, b: (rev[b] / rev[a] - 1) if rev.get(a) and rev.get(b) else None
    hg = [g for g in (growth(a, b) for a, b in zip(hist, hist[1:])) if g is not None]
    if hist and proj:
        g1 = growth(hist[-1], proj[0])
        if g1 is not None and hg and g1 > max(hg) and g1 > 0.08:
            out.append(Finding(APP, f"Revenue jumps {pct(g1)} in {proj[0]}, faster than any past year "
                                    f"(best was {pct(max(hg))}). Check what drives it on the Segment analysis tab.",
                               SEG))
    margin = lambda k: adj[k] / rev[k] if adj.get(k) and rev.get(k) else None
    hm = [m for m in (margin(k) for k in hist + ["LTM"]) if m is not None]
    pm = {k: margin(k) for k in proj if margin(k) is not None}
    if hm and pm:
        k_max = max(pm, key=pm.get)
        if pm[k_max] - max(hm) > 0.03:
            out.append(Finding(APP, f"Projected Adj. EBITDA margin rises to {pct(pm[k_max])} by {k_max}, "
                                    f"{(pm[k_max] - max(hm)) * 10000:.0f}bp above the best past year "
                                    f"({pct(max(hm))}). Every projected ratio depends on this.", FMI))
    return out


def addback_treatment(model) -> list:
    """Projected add-backs counted at 100% while CREDIT haircuts the LTM ones."""
    tab = model.adj_tab
    ab = model.lines.get("ebitda_addbacks", {})
    if not tab or tab.credit_total is None or not tab.credit_period:
        return []
    k = tab.credit_period
    rep, team = tab.reported.get(k), tab.team_total.get(k)
    if rep is None or team is None or team == rep:
        return []
    share = (tab.credit_total - rep) / (team - rep)
    proj = {p.key: ab.get(p.key) for p in model.projected if ab.get(p.key)}
    if share >= 0.9 or not proj:
        return []
    lo, hi = min(proj.values()), max(proj.values())
    cut_lo, cut_hi = lo * (1 - share), hi * (1 - share)
    return [Finding(APP, f"Projected Adj. EBITDA adds back 100% of the model's add-backs ({money(lo)}–{money(hi)} a "
                         f"year), but your model accepts only {pct(share, 0)} of the {k} add-backs. On your own rule, "
                         f"projected EBITDA would be about {money(cut_lo)}–{money(cut_hi)} a year lower.", ADJ)]


def cash_plug(model) -> list:
    cash, chg, bb = (model.lines.get(k, {}) for k in ("cash", "net_change_cash", "buybacks"))
    proj = [p.key for p in model.projected if not p.extended]
    flat = [k for k in proj if chg.get(k) is not None and abs(chg[k]) < 1 and cash.get(k)]
    if len(flat) >= 2 and any(bb.get(k) for k in flat):
        return [Finding(APP, f"From {flat[0]}, cash sits at its {money(cash[flat[0]])} minimum and buybacks take all "
                             "the leftover cash, so free cash flow never goes to extra debt paydown in the model.",
                        FMI)]
    return []


def debt_vs_10q(model, cap) -> list:
    if cap is None:
        return []
    k = "LTM" if "LTM" in model.period_keys else None
    d = model.total_debt(k) if k else None
    if d and abs(d - cap.total_debt) > 0.05 * cap.total_debt:
        return [Finding(APP, f"The model's {k} debt ({money(d)}) differs from the 10-Q ({money(cap.total_debt)}) by "
                             f"more than 5%. Leverage uses the model; maturities and recovery use the 10-Q.", FMI)]
    return []


def past_buybacks(model, cap) -> list:
    """Past buybacks of $0 in the model while the 10-Q shows earlier repurchases under the program."""
    if cap is None:
        return []
    bb = cap.buybacks or {}
    before = (bb.get("cumulative_program") or 0) - (bb.get("nine_months") or 0)
    past = [p.key for p in model.periods if p.kind == "A"]
    vals = [model.lines.get("buybacks", {}).get(k) or model.lines.get("buybacks_equity", {}).get(k) or 0
            for k in past]
    if before > 1000 and past and not any(vals):
        return [Finding(MODEL, f"Financial model input tab: past share repurchases are $0, but the 10-Q shows "
                               f"{money(before)} bought back under the program before this year.", FMI)]
    return []


def stale_price(model, today: Optional[dt.date] = None) -> list:
    d = model.scalars.get("share_price_date")
    today = today or dt.date.today()
    if isinstance(d, dt.datetime):
        d = d.date()
    if isinstance(d, dt.date) and (today - d).days > 30:
        return [Finding(APP, f"The share price in the model is from {d:%b %d, %Y} ({(today - d).days} days old). "
                             "Only the original Z-score uses it.", FMI)]
    return []


# ------------------------------------------------------------------ entry point

def review_model(source, model, cap=None) -> list:
    """All findings for one model file (an open workbook, a path or a bytes buffer)."""
    wb = source if isinstance(source, openpyxl.Workbook) else openpyxl.load_workbook(source, data_only=True)
    findings = []
    # Only errors and major anomalies. Projection judgement calls (growth, margins, add-back treatment, cash
    # plugs) are left to the team; projection_checks / addback_treatment / cash_plug / stale_price stay available.
    # High priority only. placeholder_labels, error_cells and the minor Output-tab label checks are details
    # and stay available but are not run here.
    for fn in (lambda: check_rows(wb), lambda: adjusted_tab_checks(wb, model), lambda: income_statement_ties(model),
               lambda: segment_ties(wb, model), lambda: output_tab_labels(wb, model, cap),
               lambda: debt_vs_10q(model, cap), lambda: past_buybacks(model, cap)):
        try:
            findings += fn()
        except Exception as e:  # a check must never stop the app
            findings.append(Finding(MODEL, f"A model check could not run ({type(e).__name__}: {e}).", ""))
    return findings
