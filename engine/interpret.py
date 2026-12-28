"""Takeaways that interpret, not describe (Milestone 15, from the team's feedback on the XPO deck).

Each slide's bullets answer: is this good or bad for our bond, does it add risk and why, does it help or hurt
leverage, coverage or recovery, and does it fit the story? They are written from the numbers the results tabs
already recorded (slides.Section), so they match the tables on the slides. A slide with nothing to interpret keeps
its own bullets.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Optional

from . import slides as old
from .model_loader import case_kind

LTM = "LTM"


# ------------------------------------------------------------------------------------------------ reading the tables

def _sec(secs: list, start: str, sheet: str = "") -> Optional[old.Section]:
    """sheet: "Base" or "Downside", whatever the model calls its cases ("Weak case")."""
    hits = [s for s in secs if s.title.startswith(start)]
    return next((s for s in hits if not sheet or s.key.startswith(sheet)),
                next((s for s in hits if sheet == "Downside" and case_kind(s.key.split(" | ")[0]) == "downside"), None))


def _tables(sec) -> list:
    return list(sec.tables) if sec else []


def _row(sec, start: str) -> Optional[dict]:
    for t in _tables(sec):
        for r in t.get("rows", []):
            if r.get("label", "").startswith(start):
                return dict(r, columns=t.get("columns", []))
    return None


def _cell(r: Optional[dict], col: str) -> str:
    if not r:
        return ""
    cols = r.get("columns", [])
    cells = r.get("cells", [])
    return cells[cols.index(col)].get("text", "") if col in cols and cols.index(col) < len(cells) else ""


def _cells(r: Optional[dict]) -> list:
    return [c.get("text", "") for c in (r or {}).get("cells", [])]


def _num(text: str) -> Optional[float]:
    """The first number in a cell ("2.45x (2028P)" -> 2.45, "-$718mm" -> -718)."""
    v = old._number(text or "")
    if v is not None:
        return v
    m = re.search(r"(-)?\$?(\d[\d,]*\.?\d*)", str(text or ""))
    return (-1 if m.group(1) else 1) * float(m.group(2).replace(",", "")) if m else None


def _card(sec, start: str) -> str:
    r = _row(sec, start)
    return _cells(r)[0] if r and _cells(r) else ""


def _money(v: float) -> str:
    return f"${v:,.0f}mm"


def _x(v: float) -> str:
    return f"{v:.2f}x"


def _projected(r: Optional[dict]) -> list:
    """(year, value) of a row's projected years."""
    if not r:
        return []
    out = []
    for c, t in zip(r.get("columns", []), _cells(r)):
        v = _num(t)
        if re.search(r"\dP$", str(c)) and v is not None:
            out.append((c, v))
    return out


# ------------------------------------------------------------------------------------------------ what we know

@dataclasses.dataclass
class Facts:
    recovery: str = ""                # "24.3%"
    recovery_max: str = ""            # if it maxes out secured debt
    secured_room: Optional[float] = None       # the liens test allows (LTM, $mm)
    bank_room: Optional[float] = None          # the banks' tighter secured test allows
    total_room: Optional[float] = None
    issuer_ebitda: Optional[float] = None
    our_ebitda: Optional[float] = None
    payout_share: Optional[float] = None       # base case 2026P-: payouts / free cash flow
    lev_ltm: Optional[float] = None
    lev_end: Optional[float] = None
    lev_end_year: str = ""
    lev_peak_down: Optional[float] = None
    lev_peak_year: str = ""
    payout_limit: str = ""            # "3.50x": net leverage at or below which payouts are unlimited


def gather(secs: list) -> Facts:
    f = Facts()
    rec = _sec(secs, "Recovery")
    f.recovery, f.recovery_max = _card(rec, "Today"), _card(rec, "If it maxes out")
    cap = _sec(secs, "New debt capacity", "Base")
    f.secured_room = _num(_cell(_row(cap, "of which can be secured"), LTM))
    f.bank_room = _num(_cell(_row(cap, "secured room the banks"), LTM))
    f.total_room = _num(_cell(_row(cap, "Total new debt capacity"), LTM))
    eb = _sec(secs, "EBITDA: issuer vs. yours")
    f.issuer_ebitda, f.our_ebitda = _num(_card(eb, "Issuer Adj")), _num(_card(eb, "Your Adj"))
    fcf_b, fcf_d = _sec(secs, "Free cash flow", "Base"), _sec(secs, "Free cash flow", "Downside")
    fcf = _projected(_row(fcf_b, "Free cash flow"))
    paid = _projected(_row(fcf_b, "Total paid to shareholders"))
    if fcf and paid and sum(v for _, v in fcf) > 0:
        f.payout_share = sum(v for _, v in paid) / sum(v for _, v in fcf)
    lev = _projected(_row(fcf_b, "Total net leverage"))
    if lev:
        f.lev_end_year, f.lev_end = lev[-1]
    ltm = _row(_sec(secs, "Covenant tests"), "Unlimited restricted payments")
    f.lev_ltm = _num(_cell(ltm, LTM))
    f.payout_limit = re.sub(r"^[<≤]\s*", "", _cell(ltm, "Limit"))
    down = _projected(_row(fcf_d, "Total net leverage"))
    if down:
        f.lev_peak_year, f.lev_peak_down = max(down, key=lambda p: p[1])
    return f


# ------------------------------------------------------------------------------------------------ covenants

def _deleveraging(f: Facts) -> Optional[bool]:
    """Whether leverage falls in our model; None when it can't be told (no EBITDA, no last twelve months)."""
    return None if f.lev_end is None or f.lev_ltm is None else f.lev_end < f.lev_ltm


def _liens(f: Facts) -> str:
    room = (f"the company can add up to {_money(f.secured_room)} of secured debt"
            + (f" ({_money(f.bank_room)} under the banks' tighter test)" if f.bank_room else "")
            if f.secured_room else "the company can add secured debt" if f.secured_room is None else
            "the liens test leaves no room for more secured debt today, but the company can add it once leverage falls")
    if f.recovery and f.recovery_max:
        same = f.recovery == f.recovery_max
        rec = ": it is repaid before us, " + (
            "and we already recover nothing in our estimate" if same and _num(f.recovery) == 0 else
            f"though our estimated recovery stays at {f.recovery} even then" if same else
            f"and if it is used our recovery falls from {f.recovery} to {f.recovery_max}")
    else:
        rec = ": it is repaid before us and cuts what we recover"
    watch = ("Limited while it keeps deleveraging; watch for new secured issuance." if _deleveraging(f) else
             "Our model can't show leverage falling, so watch for new secured issuance." if _deleveraging(f) is None else
             "Leverage doesn't fall in our model, so watch for new secured issuance.")
    return f"**Biggest covenant risk, priming:** {room} and net all its cash in the test{rec}. {watch}"


def _payouts(f: Facts) -> str:
    share = f" The base case already sends {f.payout_share:.0%} of free cash flow to shareholders." \
        if f.payout_share else ""
    lev = (f" Still, net leverage falls to {_x(f.lev_end)} by {f.lev_end_year}, so for now payouts look affordable."
           if f.lev_end is not None and _deleveraging(f) else
           f" Net leverage goes from {_x(f.lev_ltm)} to {_x(f.lev_end)} by {f.lev_end_year} even before any extra payouts."
           if _deleveraging(f) is False else "")
    test = (f"while net leverage stays under {f.payout_limit} ({_x(f.lev_ltm)} LTM) the company can pay out without limit, "
            "and the builder basket is easy to stretch" if f.payout_limit and f.lev_ltm is not None else
            "the builder basket is easy to stretch")
    return (f"**Payouts are barely limited:** {test}, so cash can go to buybacks instead of repaying debt: bad for "
            f"us if earnings fall.{share}{lev}")


RULES = [
    ("Liens", _liens),
    ("Restricted payments", _payouts),
    ("Unrestricted subsidiaries", lambda f: (
        "**No J.Crew blocker:** valuable assets could be moved to unrestricted subsidiaries, out of our "
        "reach in a default. It only matters if the company gets into trouble, but then it cuts what we recover.")),
    ("Change of control", lambda f: (
        "**Weak change of control protection:** our 101% put needs a downgrade as well as a buyout, so an LBO or "
        "merger that keeps the ratings leaves us holding a more levered credit with no way out.")),
    ("EBITDA and net income", lambda f: (
        "**Add-backs inflate covenant EBITDA:** "
        + (f"the issuer's {_money(f.issuer_ebitda)} vs our {_money(f.our_ebitda)}, "
           if f.issuer_ebitda and f.our_ebitda else "")
        + "so every ratio test, and the debt it allows, is looser than the real earnings support.")),
    ("Serta", lambda f: (
        "**No Serta blocker in the term loan:** a majority of lenders could be moved ahead of the rest in a "
        "restructuring. It matters to us only in distress, but it would push our claim further back.")),
    ("Call protection", lambda f: (
        "**Equity claw is looser than typical:** the company can redeem more of the bonds with equity proceeds. Little "
        "credit risk (it lowers debt); it caps our upside on price.")),
    ("Reporting", lambda f: (
        "**Longer cure for late reports:** a reporting slip takes longer to become a default. Minor: it delays, "
        "not removes, our remedy.")),
]


def covenant_findings(secs: list, f: Facts) -> list:
    sec = _sec(secs, "Covenants: key findings")
    if not sec:
        return []
    names = [r.get("label", "") for t in _tables(sec) for r in t.get("rows", [])
             if any(c.get("text", "").startswith(("Looser", "Missing", "Exposed", "Broken"))
                    for c in r.get("cells", []))]
    out = []
    for start, rule in RULES:
        if any(n.startswith(start) for n in names):
            out.append(rule(f))
    other = [n for n in names if not any(n.startswith(s) for s, _ in RULES)]
    if other:
        out.append("**Also looser than typical:** " + ", ".join(other) + ": each a small loss of protection, none "
                   "a risk on its own today.")
    tests = _row(_sec(secs, "Covenant tests"), "Secured net leverage")
    if out:
        low = _num(_cell(_row(_sec(secs, "Covenant tests"), "Your FCCR"), "Worst year, base"))
        holds = _within(_cell(tests, LTM), _cell(tests, "Limit")) if tests else None
        rises = _deleveraging(f) is False
        if rises or holds is False or (low is not None and low < 1.5):
            why = [x for x, on in ((f"net leverage doesn't fall ({_x(f.lev_ltm)} today, {_x(f.lev_end)} by "
                                    f"{f.lev_end_year})" if rises else "", rises),
                                   (f"our FCCR gets as low as {_x(low)}" if low is not None else "",
                                    low is not None and low < 1.5),
                                   (f"secured net leverage is {_cell(tests, LTM)} vs a "
                                    f"{_cell(tests, 'Limit').replace('≤ ', '')} limit" if tests else "", holds is False))
                   if on]
            verdict = ("**Net for the credit:** the looser terms matter here, because the ratios don't protect us: "
                       + " and ".join(why) + ". The company could lever up or prime us without our consent.")
            tests = None
        elif _deleveraging(f) is None:
            verdict = ("**Net for the credit:** the looser terms let the company lever up or prime us without our consent. "
                       "Leverage could not be worked out for every period, so whether the ratios protect us can't be said: "
                       "check the model's EBITDA first.")
            tests = None
        else:
            verdict = ("**Net for the credit:** the looser terms don't threaten payment today, but they let the company "
                       "lever up or prime us without our consent. The protection is in the ratios and the company's own "
                       "deleveraging, not in the covenants.")
        if tests:
            verdict = verdict.replace("not in the covenants.", f"not in the covenants (secured net leverage "
                                      f"{_cell(tests, LTM)} vs a {_cell(tests, 'Limit').replace('≤ ', '')} limit).")
        out = [_short(b) for b in out[:4]] + [verdict]          # 5 bullets that fit either format's box
    return out


def _short(text: str, most: int = 260) -> str:
    """Whole sentences up to about `most` characters (always the first)."""
    parts = re.split(r"(?<=[.:;])\s+(?=[A-Z])", text)
    keep = parts[0]
    for p in parts[1:]:
        if len(keep) + 1 + len(p) > most:
            break
        keep += " " + p
    return keep


def _within(value: str, limit: str) -> Optional[bool]:
    """Does the cell ("2.45x (2028P)") meet the limit ("≤ 3.50x")? None when either has no number."""
    v, lim = _num(value), _num(limit)
    if v is None or lim is None:
        return None
    return v < lim if "<" in limit else v <= lim if "≤" in limit else v > lim if ">" in limit else v >= lim


def _worst(r: dict) -> list:
    """(the case's name, its worst-year cell) for each scenario column of the covenant tests table."""
    return [(str(col).replace("Worst year, ", ""), t) for col, t in zip(r.get("columns", []), _cells(r))
            if str(col).startswith("Worst year, ")]


def _coverage(sec) -> str:
    """CREDIT's own FCCR line, read against its two hurdles: 1.50x in the base case, 1.25x in the downside."""
    mine = _row(sec, "Your FCCR")
    cases = _worst(mine) if mine else []
    if not cases:
        return ""
    base = next((t for n, t in cases if case_kind(n) == "base"), "")
    down = next((t for n, t in cases if case_kind(n) == "downside"), "")
    bv, dv = _num(base), _num(down)
    low_b = f" (Base low {base})" if base else ""              # (only the downside model loaded: no Base low)
    low = min((v for v in (bv, dv) if v is not None), default=None)
    if low is None:
        return ""
    short = (" Below 1.00x, EBITDA less capex doesn't cover the interest: the gap needs cash or new debt."
             if low < 1.0 else "")
    if dv is None:
        ok = bv is not None and bv >= 1.5
        return (f"**{'Coverage holds in the base case' if ok else 'A risk for us: coverage misses the base case line'}:** "
                f"our FCCR's low is {base} against the 1.50x a BUY needs. With no downside case the test is half "
                f"done.{short}")
    if dv >= 1.25 and (bv is None or bv >= 1.5):
        return (f"**Good for us: interest is safe even in a recession.** Our FCCR's low is {down} in the "
                f"Downside, {dv - 1.25:.2f}x above CREDIT's 1.25x hurdle{low_b}.")
    if dv < 1.25 and bv is not None and bv < 1.5:
        return (f"**A risk for us: coverage misses CREDIT's hurdle in both cases.** Our FCCR's low is {base} in the "
                f"Base (a BUY needs 1.50x) and {down} in the Downside (1.25x).{short}")
    if dv < 1.25:
        return (f"**A risk for us: coverage falls short in a recession.** Our FCCR's low is {down} in the Downside, "
                f"{1.25 - dv:.2f}x under CREDIT's 1.25x hurdle{low_b}.{short}")
    return (f"**A risk for us: coverage misses the base case hurdle.** Our FCCR's low is {base} in the Base, under "
            f"the 1.50x a BUY needs (Downside low {down}, hurdle 1.25x).{short}")


def _tightest(sec) -> str:
    """The banks' test with the least room. Only the banks' tests can cause a default; a bond's ratio test failing just
    shuts off new debt."""
    tight = None
    for t in _tables(sec):
        for r in t.get("rows", []):
            cells = _cells(r)
            if r.get("label", "").startswith("Your FCCR") or len(cells) < 4 or not cells[0].startswith("Banks"):
                continue
            lim, most = _num(cells[1]), "≤" in cells[1] or "<" in cells[1]
            worst = [_num(x) for x in cells[3:] if _num(x) is not None and "allowed" not in x]
            if lim and worst:
                w = max(worst) if most else min(worst)
                # how far EBITDA could fall first, so the two kinds of test can be compared
                room = (lim - w) / lim if most else 1 - lim / w if w > 0 else -1.0
                if tight is None or room < tight[2]:
                    tight = (r["label"], cells[1], room, w)
    if tight is None:
        return ""
    name, lim, room, w = tight[0].lower(), tight[1], tight[2], _x(tight[3])
    head = "with no net debt in the test" if room > 1 else f"{room:.0%} headroom"
    if room < 0:
        return (f"**A covenant default is possible:** the tightest bank test, {name}, gets to {w} vs {lim}. The banks "
                "could then ask for a costly waiver or their money back, unless the company cuts debt first.")
    if room < 0.15:
        return (f"**Thin covenant headroom:** the tightest bank test, {name}, is at worst {w} vs {lim}, {head} "
                "(CREDIT expects about 25%). A slightly worse year than our cases would need a waiver.")
    return (f"**No covenant default in sight:** the tightest bank test, {name}, is at worst {w} vs {lim}, {head} "
            "(CREDIT expects about 25%). The banks won't force a default in our cases.")


def _debt_room(sec, f: Facts) -> str:
    debt, liens = _row(sec, "Fixed charge coverage ratio"), _row(sec, "Extra secured debt")
    ok_d = _within(_cell(debt, LTM), _cell(debt, "Limit")) if debt else None
    ok_l = _within(_cell(liens, LTM), _cell(liens, "Limit")) if liens else None
    if ok_d is None and ok_l is None:
        return ""
    d = f"the indenture's FCCR ({_cell(debt, LTM)} vs {_cell(debt, 'Limit').replace('≥ ', '')})" if debt else ""
    s = f"the liens test ({_cell(liens, LTM)} vs {_cell(liens, 'Limit').replace('≤ ', '')})" if liens else ""
    parts = []
    if ok_d is not None:
        parts.append(f"{d} lets the company borrow without a cap while it holds" if ok_d else
                     f"{d} fails today, so only the fixed baskets allow new debt")
    if ok_l is not None:
        parts.append(f"{s} lets new debt be secured ahead of us" if ok_l else
                     f"{s} is over its limit, so extra secured debt is shut off beyond the baskets")
    room = f" (about {_money(f.total_room)} of new debt today)" if f.total_room else ""
    if ok_d or ok_l:
        return (f"**{'The risk is new debt' if not (ok_d and ok_l) else 'The risk is how much more it can borrow'}:** "
                + "; ".join(parts) + room + ". Loose tests protect the company more than they protect us.")
    return "**The debt tests are holding the company back:** " + "; ".join(parts) + (
        f". But the fixed baskets still allow {_money(f.total_room)} of new debt today, over a full year's EBITDA, and "
        "that could rank beside or ahead of us." if f.total_room and f.our_ebitda and f.total_room >= f.our_ebitda else
        room + ": good for us.")


def _payout_room(sec) -> str:
    pay = _row(sec, "Unlimited restricted payments")
    cases = []
    for n, t in _worst(pay) if pay else []:
        m = re.match(r"allowed (\d+) of (\d+)", t)
        if m:
            cases.append((n, int(m.group(1)), int(m.group(2))))
    if not cases:
        return ""
    test = f"(net leverage {_cell(pay, LTM)} today vs {_cell(pay, 'Limit').replace('< ', '').replace('≤ ', '')})"
    if all(a == n for _, a, n in cases):
        both = " of both cases" if len(cases) == 2 else ""
        return (f"**Payouts stay unlimited in every projected year{both}** {test}: the covenants won't stop buybacks, "
                "so deleveraging is management's choice, not a requirement.")
    if not any(a for _, a, _ in cases):
        return (f"**Unlimited payouts are shut off in every projected year** {test}: only the fixed baskets are left "
                "for dividends and buybacks, which protects us.")
    years = ", ".join(f"{a} of {n} years in the {name}" for name, a, n in cases)
    return (f"**Payouts are unlimited only in some years:** {years} {test}. When the test is met, buybacks can take the "
            "cash that would repay debt.")


def covenant_tests(secs: list, f: Facts) -> list:
    sec = _sec(secs, "Covenant tests")
    if not sec:
        return []
    return [x for x in (_coverage(sec), _tightest(sec), _debt_room(sec, f), _payout_room(sec)) if x]


# ------------------------------------------------------------------------------------------------ peers

PEER_MEASURES = [("EBITDA margin", True, "margin"), ("Debt / EBITDA", False, "leverage"),
                 ("Net debt / EBITDA", False, "net leverage"), ("EBITDA / interest", True, "interest coverage"),
                 ("Revenue ($mm)", True, "size")]
CREDIT_FORMAT = "Please use the CREDIT format"


def peers(sec: old.Section) -> tuple:
    """(bullets, the CREDIT format box): where the company is better and worse than its peers, and what it means."""
    t = next((t for t in sec.tables if t.get("columns")), None)
    if not t or len(t.get("rows", [])) < 3:
        return [], None
    cols = t["columns"]
    own, others = t["rows"][0], t["rows"][1:]
    name = re.sub(r"\s*\(.*\)$", "", own["label"])
    better, worse = [], []
    for col, high_good, what in PEER_MEASURES:
        if col not in cols:
            continue
        i = cols.index(col)
        mine = _num(own["cells"][i]["text"]) if i < len(own["cells"]) else None
        vals = sorted(v for v in (_num(r["cells"][i]["text"]) for r in others if i < len(r["cells"])) if v is not None)
        if mine is None or not vals:
            continue
        mid = vals[len(vals) // 2]
        if abs(mine - mid) <= abs(mid) * 0.05:
            continue
        mine_t = own["cells"][i]["text"]
        if "($mm)" in col:
            mine_t, mid_t = f"${mine:,.0f}mm revenue", f"${mid:,.0f}mm"
        else:
            mid_t = f"{mid:.1f}x" if "x" in mine_t else f"{mid:.1f}%" if "%" in mine_t else f"{mid:,.1f}"
        text = f"{what} {mine_t} vs the peers' middle of {mid_t}"
        ((better if (mine > mid) == high_good else worse)).append(text)
    out = []
    if better:
        out.append(f"**Where {name} is better:** " + "; ".join(better) + ".")
    if worse:
        out.append(f"**Where {name} is worse:** " + "; ".join(worse) + ".")
    lev_better = any(b.startswith(("leverage", "net leverage")) for b in better)
    lev_worse = any(w.startswith(("leverage", "net leverage")) for w in worse)
    out.append("**For the credit:** " + (
        "lower leverage than its peers gives more room before a downturn hurts, a point for our bond."
        if lev_better and not lev_worse else
        "more leverage than its peers leaves less room if earnings fall: the spread should pay us for it."
        if lev_worse else
        "leverage in line with its peers: the bond should trade with them, so its spread is the test."))
    box = {"sheet": sec.tables[0].get("sheet", ""), "title": sec.title, "first": "", "columns": ["Value", "Note"],
           "rows": [{"label": "Peer comparison", "formula": "", "cls": "",
                     "cells": [{"text": CREDIT_FORMAT, "color": "", "under": False},
                               {"text": "", "color": "", "under": False}]}]}
    return out, box


# ------------------------------------------------------------------------------------------------ applying it

def apply(secs: list) -> list:
    """The sections with their takeaways interpreted where there is something to interpret."""
    f = gather(secs)
    find = covenant_findings(secs, f)
    tests = covenant_tests(secs, f)
    out = []
    for s in secs:
        if s.title.startswith("Covenants: key findings") and find:
            s = dataclasses.replace(s, commentary=find)
        elif s.title.startswith("Covenant tests") and tests:
            s = dataclasses.replace(s, commentary=tests)
        elif s.title == "Peer Comparison":
            notes, box = peers(s)
            if notes:
                s = dataclasses.replace(s, commentary=notes + [n for n in s.commentary if n.startswith("Peers:")],
                                        tables=list(s.tables) + [box])
        out.append(s)
    return out
