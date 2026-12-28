"""Slide commentary: 4-5 short bullets per section, written from the analysis numbers.

The rules follow the CREDIT pitch guide's main sections: every bullet carries a number, the first bullet
that uses a ratio says what it means, covenants are judged on headroom (about 25% is the usual design
cushion) and on whether the downside case breaks them, FCCR is judged against the BUY thresholds (1.5x
base, 1.25x downside), and recovery against the ~40% norm for senior unsecured bonds.

Nothing here is written for one company: every name and number comes from the inputs.
"""

from typing import Optional

from engine import flags
from engine.explain import money, pct, times

MAX_BULLETS = 5
DESIGN_CUSHION = 0.25          # pitch guide: covenants are usually set with ~25% headroom
UNSECURED_NORM = 40.0          # pitch guide: senior unsecured recovers about 40% in a default
FCCR_BUY = {"base": 1.50, "downside": 1.25}


def _clip(lines: list) -> list:
    return [x for x in lines if x][:MAX_BULLETS]


def _projected(keys: list) -> list:
    return [k for k in keys if k.endswith("P")]


def _ltm(keys: list) -> Optional[str]:
    if "LTM" in keys:
        return "LTM"
    past = [k for k in keys if not k.endswith("P")]
    return past[-1] if past else (keys[0] if keys else None)


VEHICLE_DEBT = "Leverage here leaves out vehicle debt"       # how the note below starts (the pitch report looks for it)


def vehicle_debt(s) -> Optional[str]:
    """In plain words, for a company whose vehicles have their own debt: what leverage leaves out, and what it would
    be with it. None for every other company."""
    lines = s.model.lines
    owed = lines.get("vehicle_debt", {})
    k = "LTM" if owed.get("LTM") else next((k for k in reversed(s.periods) if k.endswith("A") and owed.get(k)), None)
    if k is None:
        return None
    adj, own = lines.get("adj_ebitda", {}).get(k), s.model.total_debt(k)
    costs = sum(lines.get(x, {}).get(k) or 0.0 for x in ("vehicle_interest", "vehicle_depreciation"))
    text = (f"{VEHICLE_DEBT} ({money(owed[k])}, {k}): it is secured by the vehicles and repaid as they are sold. "
            f"EBITDA is after the vehicles' depreciation and interest ({money(costs)}), so both sides match.")
    theirs = s.model.adj_tab.issuer_reported.get(k) if getattr(s.model, "adj_tab", None) else None
    if theirs is not None and adj is not None:
        text += f" Our Adj. EBITDA is {money(adj)}; the company reports {money(theirs)} on its own definition"
        text += (f", on which its own debt would be {times(own / theirs)} EBITDA." if own is not None and theirs > 0 else ".")
    if adj is None or own is None:
        return text
    before = f"{times(own / adj)} on the company's own debt" if adj > 0 else \
        "not meaningful on the company's own debt, because EBITDA after vehicle costs is negative"
    return text + (f" Debt ÷ EBITDA is {before}, and {times((own + owed[k]) / (adj + costs))} with vehicle debt "
                   "included (on EBITDA before vehicle costs)." if adj + costs > 0 else "")


def _others(result, s) -> list:
    return [o for o in result.scenarios if o is not s]


def _lowest(values: dict) -> tuple:
    """(period, value) of the lowest number, or (None, None)."""
    have = {k: v for k, v in values.items() if v is not None}
    if not have:
        return None, None
    k = min(have, key=have.get)
    return k, have[k]


# ---------------------------------------------------------------- what moves a ratio

def _move(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None or not a:
        return None
    return (b - a) / abs(a)


def _drivers(s, k1: str, k2: str, items: list, ratio_up: bool) -> str:
    """Why a ratio moved: the biggest changes that push it the way it went ('EBITDA rises 73% and interest
    falls 30%'), plus the biggest one pulling the other way ('partly offset by capex rising 140%').
    items: (name, getter(pdata) -> value, +1 if a rise in it lifts the ratio, else -1)."""
    push, pull = [], []
    for name, get, sign in items:
        a, b = get(s.pdata[k1]), get(s.pdata[k2])
        m = _move(a, b)
        if m is None or abs(m) < 0.03:
            continue
        lifts = (m > 0) == (sign > 0)
        (push if lifts == ratio_up else pull).append(
            (abs(m), name, m, f"{money(a)} → {money(b)}"))
    push.sort(reverse=True)
    pull.sort(reverse=True)
    text = " and ".join(f"{n} {'rises' if m > 0 else 'falls'} {pct(abs(m), 0)} ({ab})" for _, n, m, ab in push[:2])
    if pull:
        _, n, m, ab = pull[0]
        off = f"{n} {'rising' if m > 0 else 'falling'} {pct(abs(m), 0)}"
        text = (text + f", partly offset by {off}") if text else f"of the other inputs, despite {off}"
    return text or "the inputs barely change"


def _ebitda_of(s, k):
    return s.pdata[k].ebitda.get(s.bases[k])


def _items(s, names: list) -> list:
    """names: [(name, +1 if a rise lifts the ratio else -1)]."""
    getters = {"EBITDA": lambda q: q.ebitda.get(s.bases.get(q.period, next(iter(q.ebitda), None))),
               "interest": lambda q: q.interest, "capex": lambda q: q.capex, "cash": lambda q: q.cash,
               "secured debt": lambda q: q.secured_debt, "total debt": lambda q: q.total_debt}
    return [(n, getters[n], sign) for n, sign in names]


def _path(s, ratio: dict, better_if_up: bool, names: list, label: str) -> Optional[str]:
    """'Base case: X rises from 4.58x (LTM) to 9.04x (2031P) because ...; credit is improving.'"""
    ks = [k for k in s.periods if ratio.get(k) is not None]
    start = _ltm(ks)
    proj = [k for k in _projected(ks)]
    if not start or not proj or proj[-1] == start:
        return None
    end = proj[-1]
    a, b = ratio[start], ratio[end]
    up = b > a
    good = up == better_if_up
    flat = abs(b - a) < 0.05
    verdict = "credit is broadly unchanged" if flat else ("credit is improving" if good else "credit is weakening")
    return (f"{s.name}: {label} {'rises' if up else 'falls'} from {times(a)} ({start}) to {times(b)} ({end}) "
            f"because {_drivers(s, start, end, _items(s, names), up)}; {verdict}.")


# ---------------------------------------------------------------- EBITDA

def ebitda(result) -> list:
    s = result.scenarios[0]
    hist = [k for k in s.periods if s.ebitda[k].suggested is not None]
    if not hist:
        return []
    k = hist[-1]
    c = s.ebitda[k]
    q = s.pdata.get(k)
    out = []
    if c.issuer and c.issuer > 0 and c.credit is not None:
        gap = c.issuer - c.credit
        share = gap / c.issuer if c.issuer else 0
        out.append(f"Management's Adj. EBITDA is {money(c.issuer)} ({k}); yours, from your model, is "
                   f"{money(c.credit)}: " + ("the same, so management's earnings look credible." if abs(gap) < 1
                                             else f"{money(abs(gap))} ({pct(abs(share), 0)}) "
                                             f"{'lower' if gap > 0 else 'higher'}: "
                                             + ("we use the sturdier, lower number."
                                                if gap > 0 else "management is conservative, good for us.")))
        if q and q.total_debt and c.credit and c.issuer and abs(gap) >= 1:
            ours, theirs = q.total_debt / c.credit, q.total_debt / c.issuer
            cov = (f" and interest coverage {times(c.credit / q.interest, 1)} vs. {times(c.issuer / q.interest, 1)}"
                   if q.interest else "")
            out.append(f"Our number is {'worse' if gap > 0 else 'better'} for the credit ratios: leverage (total "
                       f"debt ÷ EBITDA) {times(ours, 1)} vs. {times(theirs, 1)} on management's "
                       f"({abs(ours - theirs):.2f}x {'higher' if gap > 0 else 'lower'}){cov}.")
    out.insert(1, vehicle_debt(s) or "")
    if c.reported and c.issuer is not None:
        adds = c.issuer - c.reported
        share = adds / abs(c.reported)
        out.append(f"Add-backs are {money(adds)}, {pct(share, 0)} of reported EBITDA ({money(c.reported)}): "
                   + ("the company's own adjustments lower EBITDA." if adds < 0 else
                      "a large share, so each needs to be truly one-time." if share > 0.20 else
                      "a modest share of earnings."))
    cuts = sorted([i for i in c.items if i.amount and i.team_value is not None],
                  key=lambda i: i.amount - i.team_value, reverse=True)
    if cuts and cuts[0].amount - cuts[0].team_value > 0:
        i = cuts[0]
        out.append(f"Largest haircut: {i.name}, where we keep {pct(i.team_pct, 0)} of {money(i.amount)}, "
                   "because it is unlikely to be one-time: counting it would flatter leverage and coverage.")
    if c.difference_suggested_vs_credit and money(abs(c.difference_suggested_vs_credit)) != money(0):
        d = c.difference_suggested_vs_credit
        out.append(f"Credit Wizard's own suggestion for Adj. EBITDA is {money(abs(d))} {'above' if d > 0 else 'below'} ours: "
                   + ("our calls are the safer view." if d > 0 else "we are more generous, a risk if add-backs recur."))
    return _clip(out)


# ---------------------------------------------------------------- FCCR

def fccr(s, result, terms, bond_cov) -> list:
    """Written once for all scenarios (they share one slide)."""
    out = ["FCCR = (EBITDA − capex) ÷ interest: how many times the cash left after investment pays our interest. "
           "It is the first thing to break if earnings fall, so it is the cushion behind our coupon."]
    scns = [s] + _others(result, s)
    for o in scns:
        ratio = {k: o.fccr[k]["credit"].value for k in o.periods}
        line = _path(o, ratio, True, [("EBITDA", 1), ("capex", -1), ("interest", -1)], "Your FCCR")
        if line:
            out.append(line)
    for o in scns:
        bar = FCCR_BUY.get(o.kind, 1.5)
        lk, lv = _lowest({k: o.fccr[k]["credit"].value for k in _projected(o.periods)})
        if lk:
            out.append(f"{o.name} low point {times(lv)} in {lk}, {'below' if lv < bar else 'above'} the "
                       f"{times(bar)} a BUY needs in that case: "
                       + ("interest would be at risk, which argues against a BUY." if lv < bar else
                          "interest stays covered even here, which supports the credit."))
    if bond_cov:
        ik, iv = _lowest({k: s.fccr[k]["indenture"].value for k in s.periods})
        if ik and iv < bond_cov.limit:
            out.append(f"Indenture FCCR dips to {times(iv)} in {ik}, under the bond's {times(bond_cov.limit)} test, "
                       f"so {terms.company} could not add ratio debt that year: good for us, as it caps new debt "
                       "when earnings are weakest.")
    return _clip(out)


# ---------------------------------------------------------------- covenant tests

def _test_values(s, i: int) -> tuple:
    ratio, cushion = {}, {}
    for k in s.periods:
        t = s.covenant_tests[k][i] if i < len(s.covenant_tests[k]) else None
        if t is None:
            continue
        b = s.bases[k]
        m, cu = t.results.get(b), t.cushions.get(b)
        ratio[k] = m.value if m else None
        cushion[k] = cu.value if cu else None
    return ratio, cushion


RATIO_WORDS = {"coverage": "EBITDA ÷ interest expense", "secured_leverage": "(secured debt − cash) ÷ EBITDA",
               "total_leverage": "(total debt − cash) ÷ EBITDA", "gross_leverage": "total debt ÷ EBITDA"}
RATIO_DRIVERS = {"coverage": [("EBITDA", 1), ("interest", -1)],
                 "secured_leverage": [("secured debt", 1), ("cash", -1), ("EBITDA", -1)],
                 "total_leverage": [("total debt", 1), ("cash", -1), ("EBITDA", -1)],
                 "gross_leverage": [("total debt", 1), ("EBITDA", -1)]}


def covenant_test(s, result, i: int) -> list:
    """Written once for all scenarios (they share one slide)."""
    t0 = s.covenant_tests[s.periods[0]][i]
    c = t0.covenant
    op = "at least" if c.direction == "min" else "at most"
    kind = {"maintenance": "maintenance test: failing it is a default",
            "incurrence": "incurrence test: failing it only blocks new debt",
            "springing": "springing test: only checked when the revolver is drawn"}.get(c.kind, "test")
    out = [f"{c.name} = {RATIO_WORDS.get(c.family, 'the ratio')}; it must be {op} {times(c.limit)} ({kind})."]
    ratio, cushion = _test_values(s, i)
    k0 = _ltm(s.periods)
    if k0 and ratio.get(k0) is not None and cushion.get(k0) is not None:
        cu = cushion[k0]
        fails = ratio[k0] < c.limit if c.direction == "min" else ratio[k0] > c.limit
        if fails or cu < 0:
            what = {"maintenance": "unless the lenders have waived it, that is a default today",
                    "springing": "it only bites while the revolver is drawn, so the company can't count on the revolver"
                    }.get(c.kind, "so the company can't use this permission today, which keeps new debt out")
            rise = f"EBITDA would have to rise {pct(-cu, 0)} to pass; " if cu < 0 and (k0 == "LTM" or cu > -10) else ""
            out.append(f"{k0}: {times(ratio[k0])}, so it already fails the {times(c.limit)} test: {rise}{what}.")
        else:
            out.append(f"{k0}: there is more cash than debt in this test, so a fall in EBITDA alone can't fail it."
                   if cu >= 1 else f"{k0}: {times(ratio[k0])}, so EBITDA could fall {pct(cu, 0)} before it fails, "
                   f"{'more' if cu >= DESIGN_CUSHION else 'less'} than the ~25% cushion covenants are usually set with: "
                   + ("no default risk from this test, but it also gives lenders little say until things are bad."
                      if cu >= DESIGN_CUSHION else "a tight test that could trip in a downturn, forcing a costly "
                      "amendment or waiver."))
    for o in [s] + _others(result, s):
        try:
            j = next(n for n, x in enumerate(o.covenant_tests[o.periods[0]]) if x.covenant.name == c.name)
        except (StopIteration, IndexError, KeyError):
            continue
        r, cu = _test_values(o, j)
        line = _path(o, r, c.direction == "min", RATIO_DRIVERS.get(c.family, [("EBITDA", 1)]), c.name.lower())
        breach = [k for k in _projected(o.periods) if cu.get(k) is not None and cu[k] < 0]
        now = cu.get(k0) is not None and cu[k0] < 0
        lk, lv = _lowest({k: cu[k] for k in _projected(o.periods) if k in cu})
        proj_ = _projected(o.periods)
        tail = ((f" It keeps failing in every projected year." if len(breach) == len(proj_) else
                 f" It still fails in {_years_of(breach)}.") if breach and now else
                f" It breaks the covenant in {breach[0]}." if breach else
                " It passes again in every projected year." if now else
                f" Headroom is never below {pct(lv, 0)} ({lk})." if lk else "")
        if line:
            out.append(line + tail)
    return _clip(out)


# ---------------------------------------------------------------- permissions and capacity

PERMISSION_WHAT = {
    "secured_leverage": "lets the company add debt secured on its assets, which is repaid before us in a default",
    "total_leverage": "lets the company pay unlimited dividends and buybacks, cash that leaves the business",
    "coverage": "lets the company take on more debt",
}


def permission_note(c) -> str:
    """Under each line item: what it is and which ratio decides it."""
    op = "below" if c.strict else "at or below"
    what = PERMISSION_WHAT.get(c.family, "allows the action")
    return (f"What it is: {what}. Ratio: {RATIO_WORDS.get(c.family, 'the ratio')}; allowed while {op} "
            f"{times(c.limit)}.")


def permissions(s, terms) -> list:
    ks = s.periods
    if not ks:
        return []
    k = _ltm(ks)
    by_name = {c.name: c for c in terms.covenants}
    perms = [m for m in s.permissions[k] if m.display != "Not in force" and m.value is not None]
    if not perms:
        return []
    out = ["These tests never cause a default; they decide what the company may do that can hurt us. "
           "'Allowed' is the riskier result for bondholders: each one is a door the company can use against us."]
    last = (_projected(ks) or [ks[-1]])[-1]
    for m in perms:
        c = by_name.get(m.label)
        if c is None:
            continue
        mk = next((x for x in s.permissions[last] if x.label == m.label), None)
        room = c.limit - m.value
        line = (f"{m.label}: {times(m.value)} in {k} vs. the {times(c.limit)} limit, so it is "
                f"{'allowed' if m.color == flags.AVAILABLE else 'not allowed'}"
                + (f" ({times(abs(room))} {'of room' if room >= 0 else 'over'})" if room is not None else ""))
        if mk and mk.value is not None:
            line += (f"; by {last} {times(mk.value)}, "
                     + ("still allowed." if mk.color == flags.AVAILABLE and m.color == flags.AVAILABLE else
                        "becomes allowed." if mk.color == flags.AVAILABLE else
                        "no longer allowed." if m.color == flags.AVAILABLE else "still not allowed."))
        if m.color == flags.AVAILABLE:
            line += f" Risk to us: it {PERMISSION_WHAT.get(c.family, 'allows the action')}."
        else:
            line += " Protects us for now."
        out.append(line)
    return _clip(out)


def _no_spare_cash(s) -> bool:
    """The projection burns cash: free cash flow adds up to less than nothing."""
    xs = [y.free_cash_flow for y in s.payout_rows if not y.period.endswith("A") and y.free_cash_flow is not None]
    return bool(xs) and sum(xs) < 0


SHORT_OF_CASH = ("the company burns cash in our model, so the likelier use of this room is to plug that gap or to "
                 "refinance, with new debt that could rank ahead of us.")


def _payout_share(s) -> tuple:
    """(share of projected cash to shareholders, share to debt paydown), or (None, None)."""
    proj = [y for y in s.payout_rows if not y.period.endswith("A")]
    gen = sum(y.cash_generated or 0 for y in proj)
    if not proj or gen <= 0:
        return None, None
    return sum(y.total or 0 for y in proj) / gen, sum(y.debt_repaid or 0 for y in proj) / gen


def capacity_reading(s, terms) -> list:
    """What the new debt capacity means for this company, in plain sentences (no good/bad label): how big the
    room is and where it comes from, what leverage would become if it were all used, how much could rank ahead
    of us, and whether management is likely to use it."""
    k = _ltm(getattr(s, "periods", None) or [])
    if not k:
        return []
    c, q = s.capacity[k], s.pdata[k]
    e = q.ebitda.get(s.bases[k])
    if c.value is None or not e:
        return []
    name = terms.company
    out = [f"The bond's rules would let {name} add about {money(c.value)} of debt ({k}), {times(c.value / e, 1)} "
           "its EBITDA: " + ("a lot of room, which is risk for us, since new debt dilutes our claim."
                             if c.value / e >= 1.0 else "little room, which protects us.")]
    parts = {"ratio debt": c.ratio_debt or 0, "the bank-loan basket": c.credit_facilities_left or 0,
             "the general basket": c.general_basket_left or 0}
    main, amt = max(parts.items(), key=lambda kv: kv[1])
    bond_cov = None
    for cov in terms.covenants:
        if cov.family == "coverage" and cov.is_our_bond and cov.active:
            bond_cov = cov
            break
    if main == "ratio debt" and bond_cov and q.interest:
        out.append(f"Most of it ({money(amt)}) is ratio debt: EBITDA covers interest {times(e / q.interest, 1)} "
                   f"against the {times(bond_cov.limit, 1)} the bond requires, so its debt test barely holds "
                   f"{name} back today.")
    elif amt:
        out.append(f"Most of it ({money(amt)}) comes from {main}, a fixed allowance that does not depend on "
                   "earnings.")
    if q.total_debt is not None:
        out.append(f"If it were all used, leverage would go from {times(q.total_debt / e, 1)} to "
                   f"{times((q.total_debt + c.value) / e, 1)}. That is the worst case the bond allows, not a "
                   "forecast, but it is how far our credit could weaken without our consent.")
    sec = c.bank_secured_room if c.bank_secured_room is not None else c.secured
    if sec is not None and c.value > 0:
        out.append(f"Up to {money(sec)} ({pct(min(sec / c.value, 1), 0)} of the room) could be secured and repaid "
                   "before us" + ("; the banks' secured test is the real limit there" if c.bank_secured_room
                                  is not None else "") + ". The rest would rank alongside our notes.")
    to_holders, to_debt = _payout_share(s)
    if _no_spare_cash(s):
        out.append(SHORT_OF_CASH[0].upper() + SHORT_OF_CASH[1:])
    elif to_holders is not None and max(to_holders, to_debt or 0) < 0.15:
        out.append("In our model most of the cash builds up instead of going to shareholders or debt, so a large "
                   "acquisition is the likelier use of this room.")
    elif to_holders is not None and to_holders > (to_debt or 0):
        out.append(f"Management plans to send {pct(to_holders, 0)} of its cash to shareholders, so some of this "
                   "room could well fund buybacks or acquisitions.")
    elif to_debt is not None:
        out.append(f"Management plans to put {pct(to_debt, 0)} of its cash into paying down debt, so it does not "
                   "look set to use the room now, but nothing in the bond would stop it.")
    return out


def capacity(s, terms) -> list:
    ks = s.periods
    k = _ltm(ks)
    if not k:
        return []
    c = s.capacity[k]
    e = s.pdata[k].ebitda.get(s.bases[k])
    out = []
    turns = c.value / e if c.value is not None and e else None
    if c.value is not None:
        out.append(f"{terms.company} could add up to {money(c.value)} of new debt in {k}"
                   + (f", about {times(turns, 1)} of EBITDA" if turns else "")
                   + f": ratio debt {money(c.ratio_debt)} + bank-loan basket {money(c.credit_facilities_left)} "
                     f"+ general basket {money(c.general_basket_left)}: "
                   + ("a risk for us, as that much new debt would dilute our claim." if (turns or 0) >= 1.0 else
                      "little room, which protects us."))
    proj = [x for x in _projected(ks) if s.capacity[x].value is not None]
    if proj and c.value is not None:
        last, v = proj[-1], s.capacity[proj[-1]].value
        low = min(proj, key=lambda x: s.capacity[x].value)
        e_low, e_last = s.pdata[low].ebitda.get(s.bases[low]), s.pdata[last].ebitda.get(s.bases[last])
        if low != last and s.capacity[low].value < min(c.value, v):
            path = (f"It falls to {money(s.capacity[low].value)} in {low}"
                    + (f" as EBITDA drops to {money(e_low)}" if e_low and e and e_low < e else "")
                    + f", then {'recovers to' if v > s.capacity[low].value else 'stays low at'} {money(v)} by "
                      f"{last}.")
        elif abs(v - c.value) <= 0.01 * abs(c.value or 1):
            path = f"It stays at {money(v)} through {last}."
        else:
            moved = ("rises" if e_last > e else "falls") if e_last and e and abs(e_last / e - 1) > 0.01 and \
                (e_last > e) == (v > c.value) else None           # else something else moved it (interest, say)
            path = f"It is still {money(v)} by {last}." if money(v) == money(c.value) else (f"It {'grows' if v > c.value else 'shrinks'} to {money(v)} by {last}"
                    + (f" as EBITDA {moved}." if moved else "."))
        out.append(path + " For bondholders more room is worse: it is debt that could rank beside or ahead of "
                   "us" + ("." if abs(v - c.value) <= 0.01 * abs(c.value or 1) else
                           ", and the room ends wider than today." if v > c.value else
                           ", though the room ends narrower than today."))
    if c.secured is not None:
        bank = (f"; the banks' tighter secured test allows {money(c.bank_secured_room)}, the practical limit"
                if c.bank_secured_room is not None else "")
        out.append(f"Up to {money(c.secured)} could be secured and repaid before us{bank}.")
    to_holders, to_debt = _payout_share(s)
    if turns is not None and turns >= 1.0 and _no_spare_cash(s):
        out.append("Realistic take: " + SHORT_OF_CASH)
    elif turns is not None and to_holders is not None:
        if turns >= 1.0 and max(to_holders, to_debt) < 0.15:
            out.append("Realistic take: in our model most of the cash builds up instead of going to shareholders or debt, so "
                       "a large acquisition is the likelier use of this room.")
        elif turns >= 1.0 and to_holders > to_debt:
            out.append(f"Realistic take: management sends {pct(to_holders, 0)} of cash to shareholders, so expect "
                       "it to use some of this room for buybacks or acquisitions rather than leave it unused. "
                       "Do not count on leverage staying where it is.")
        elif to_debt >= to_holders:
            out.append(f"Realistic take: management puts {pct(to_debt, 0)} of cash into paying down debt, so the room "
                       "looks more like a cushion than a plan to borrow, unless a large acquisition comes along.")
        else:
            out.append("Realistic take: the room is small next to EBITDA, so it limits how much management could "
                       "re-lever even if it wanted to.")
    return _clip(out)


# ---------------------------------------------------------------- liquidity, payouts, refinancing

def liquidity(s, terms) -> list:
    yrs = s.liquidity
    if not yrs:
        return []
    ours = terms.bond_maturity.year
    out = ["Liquidity ÷ maturities = (cash + undrawn revolver) ÷ debt due that year; below 1.0x the company must "
           "refinance, so it depends on the market staying open: a risk for us if it does not."]
    before = [y for y in yrs if y.year < ours and y.maturing]
    if before:
        out.append(f"{money(sum(y.maturing for y in before))} matures before our bond ({ours}): "
                   + ", ".join(f"{money(y.maturing)} in {y.year}" for y in before[:3])
                   + (f" and {money(sum(y.maturing for y in before[3:]))} in {len(before) - 3} later "
                      f"year{'s' if len(before) > 4 else ''}" if len(before) > 3 else "")
                   + ". Those lenders are paid first in time, so these walls must be met before ours.")
    else:
        out.append(f"Nothing matures before our bond ({ours}), so no other lender is repaid ahead of us in time.")
    first, last = yrs[0], yrs[-1]
    if first.year == last.year:
        pass                                             # one year: no path to describe
    elif first.liquidity and last.liquidity is not None and money(first.liquidity) == money(last.liquidity):
        out.append(f"Liquidity stays at {money(first.liquidity)} from {first.year} to {last.year}: no extra cushion builds up.")
    elif first.liquidity and last.liquidity is not None:
        m = _move(first.liquidity, last.liquidity)
        out.append(f"Liquidity {'builds' if (m or 0) > 0 else 'shrinks'} from {money(first.liquidity)} ({first.year}) "
                   f"to {money(last.liquidity)} ({last.year}): "
                   + ("good for credit, more cash to meet maturities." if (m or 0) > 0 else
                      "weaker for credit, less to meet maturities."))
    due = [y for y in yrs if y.coverage is not None]
    if due:
        w = min(due, key=lambda y: y.coverage)
        short = [y.year for y in due if y.coverage < 1.0]
        tight = w.coverage < 1.5
        burns = _no_spare_cash(s)
        drawn = getattr(w, "cash", None) is not None and w.cash < w.maturing
        out.append(f"Tightest year {w.year}: {times(w.coverage)} ({money(w.liquidity)} for {money(w.maturing)}). "
                   + (f"Below 1.0x in {', '.join(map(str, short[:3]))}: expect management to refinance ahead of "
                      "time, so market access and rates matter." if short else
                      "Covered, but thin: management is likely to refinance early rather than drain cash and the "
                      "revolver." if tight else
                      f"Covered, but only while the revolver stays open: cash alone is {money(w.cash)}." if drawn else
                      "Covered for now, but the company burns cash, so this cushion shrinks each year and it will need "
                      "to refinance." if burns else
                      "Comfortably covered: management can repay from cash, or refinance by choice."))
    return _clip(out)


def _years_of(periods: list) -> str:
    return ", ".join(periods) if len(periods) <= 4 else f"{len(periods)} years ({periods[0]} to {periods[-1]})"


def payout(s, terms=None) -> list:
    rows = s.payout_rows
    if not rows:
        return []
    rp = next((c for c in terms.covenants if c.kind == "permission" and c.family == "total_leverage"), None) \
        if terms is not None else None
    out = []
    if rp:
        out.append(f"Unlimited payouts depend on total net leverage = (total debt − cash) ÷ EBITDA: at or below "
                   f"{times(rp.limit)} the bond places no cap on dividends and buybacks.")
    proj = [y for y in rows if not y.period.endswith("A")]
    gen = sum(y.cash_generated or 0 for y in proj)
    if proj and gen > 0:
        debt = sum(y.debt_repaid or 0 for y in proj)
        pay = sum(y.total or 0 for y in proj)
        cash = sum(y.added_to_cash or 0 for y in proj)
        out.append(f"{proj[0].period}–{proj[-1].period}: of {money(gen)} of cash generated, {pct(pay / gen, 0)} goes "
                   + (f"to shareholders and {pct(max(debt, 0) / gen, 0)} to paying down debt" if debt > -0.01 * gen
                      else f"to shareholders, and {money(-debt)} of new debt is added")
                   + (f"; {money(cash)} is added to cash." if cash >= 0 else
                      f"; the {money(-cash)} gap comes out of cash on hand."))
    lev = [y for y in rows if y.total_net_leverage is not None]
    if len(lev) >= 2:
        real = [y for y in lev if not y.period.endswith("P")]
        a, b = real[-1] if real and lev[-1].period.endswith("P") else lev[0], lev[-1]      # from today, not years ago
        lev = lev[lev.index(a):]
        out.append(f"Total net leverage {'falls' if b.total_net_leverage < a.total_net_leverage else 'rises'} from "
                   f"{times(a.total_net_leverage)} ({a.period}) to {times(b.total_net_leverage)} ({b.period}), "
                   + ("so payouts are unlimited throughout." if all(y.rp_status == flags.AVAILABLE for y in lev) else
                      "so payouts are capped in some years." if any(y.rp_status == flags.AVAILABLE for y in lev) else
                      "so payouts are capped in every year."))
    under = [y for y in rows if y.left_after is not None and y.left_after < 0]
    short = [y.period for y in under if (y.total or 0) > 0]
    burns = [y.period for y in rows if y.free_cash_flow is not None and y.free_cash_flow < 0]
    if proj and gen > 0:
        pay = sum(y.total or 0 for y in proj)
        debt = sum(y.debt_repaid or 0 for y in proj)
        falling = len(lev) >= 2 and b.total_net_leverage < a.total_net_leverage
        out.append("Credit impact: " + (
            "the cash goes to neither payouts nor debt paydown; it builds up, which helps us only if it stays there."
            if max(pay, debt) <= 0.01 * gen and falling else
            "payouts take more cash than debt paydown, but leverage still falls, so they look affordable; "
            "the risk is that they rise if earnings disappoint." if pay > debt and falling else
            "payouts come ahead of debt paydown and leverage is not falling, so they are at bondholders' expense."
            if pay > max(debt, 0.01 * gen) else "the cash goes to neither payouts nor debt paydown, so our risk doesn't fall." if
            max(pay, debt) <= 0.01 * gen else "most cash goes to paying down debt, which supports bondholders."))
    if short:
        out.append(f"Payouts exceed free cash flow in {_years_of(short)}, funded from cash or new debt.")
    if burns:
        out.append(f"Free cash flow is negative in {_years_of(burns)}, before any payouts: the gap is met with cash or "
                   "new debt, a risk for us.")
    return _clip(out)


def refinancing(result) -> list:
    r = result.refinancing
    if not r:
        return []
    i = r.instrument
    when = ("its maturity" if not i.maturity_date else f"{i.maturity_date:%Y}" if getattr(i, "maturity_year_only", False)
            else f"{i.maturity_date:%b %Y}")
    out = [f"Next large maturity: {i.name}, {money(i.principal)} due {when} at {pct(i.rate, 3)}: the first test of "
           "the company's market access, which matters to us.",
           f"Refinancing at {pct(r.used_rate, 2)} ({r.used_source}) "
           f"{'adds' if r.change > 0 else 'saves'} {money(abs(r.change), 1)} of interest a year "
           f"({money(r.current_interest, 1)} → {money(r.new_interest, 1)})."]
    if abs(r.change) < 50:               # $000s: the same rate
        out[-1] = (f"Refinancing at {pct(r.used_rate, 2)} ({r.used_source}) leaves interest about where it is, "
                   f"{money(r.current_interest, 1)} a year.")
        out.append("If the market asks for more than that when the debt rolls, interest rises and coverage falls.")
    else:
        out.append("Higher refinancing costs lower interest coverage, so this feeds the FCCR and covenant slides."
                   if r.change > 0 else "Cheaper refinancing would lift interest coverage.")
    return _clip(out)


# ---------------------------------------------------------------- company-wide

def zscore(result, formula, safe: float, distress: float, sp: Optional[dict] = None, zone_of=None,
           history: Optional[dict] = None) -> list:
    from engine.recovery import RATING_LADDER
    base = result.scenarios[0]
    zs = base.zscores.get(formula, {})
    ks = [k for k in base.periods if zs.get(k) and zs[k].value is not None]
    if not ks:
        return []
    out = [f"The Altman Z-score combines liquidity, profits and leverage into one default-risk reading; above "
           f"{safe:.2f} is safe, below {distress:.2f} is distress."]
    k0 = _ltm(ks)
    z0 = zs[k0]
    zn = zone_of(z0.value) if zone_of else z0.zone
    out.append(f"{k0} score {z0.value:.2f}: {zn.lower()}, closest to an S&P rating of {z0.rating}: "
               + ("default risk looks low, good for us." if "safe" in zn.lower() else
                  f"a warning, but FCCR of {times(_pays(base, k0))} says interest is well covered. A low score like "
                  "this often comes from buybacks or past losses that used up equity, so check that first."
                  if "distress" in zn.lower() and _pays(base, k0) else
                  "default risk is real, so the spread must pay us for it." if "distress" in zn.lower() else
                  "neither safe nor distressed, so the trend matters most."))
    actual = ((sp or {}).get("published") or {}).get("issuer_rating")
    if actual and z0.rating in RATING_LADDER and actual in RATING_LADDER:
        gap = RATING_LADDER.index(z0.rating) - RATING_LADDER.index(actual)
        out.append(f"As expected? " + ("Yes: S&P's actual rating is also " + actual + "." if gap == 0 else
                   f"Close: S&P rates it {actual}, {abs(gap)} notch away." if abs(gap) == 1 else
                   f"No: S&P rates it {actual}, {abs(gap)} notches {'below' if gap > 0 else 'above'} what the score "
                   "suggests, so " + ("S&P sees risks the balance sheet does not show (e.g. business or "
                                      "industry risk)." if gap > 0 else
                                      "the balance sheet looks weaker than the rating.")))
    first, last = zs[ks[0]], zs[ks[-1]]
    trend = "improving" if last.value > first.value + 0.1 else ("weakening" if last.value < first.value - 0.1
                                                                else "stable")
    lev = {k: (base.pdata[k].total_debt / _ebitda_of(base, k)) if base.pdata[k].total_debt and _ebitda_of(base, k)
           else None for k in ks}
    l0, l1 = lev.get(ks[0]), lev.get(ks[-1])             # over the same years as the score
    fit = ""
    if l0 is not None and l1 is not None and l0 > 0 and l1 > 0 and ks[-1] != ks[0]:
        agrees = (l1 < l0) == (trend == "improving") or trend == "stable"
        fit = (f"; leverage goes {times(l0, 1)} → {times(l1, 1)}, "
               + ("consistent with the score." if agrees else "which does not match the score's direction."))
    out.append(f"Trend {ks[0]}–{ks[-1]}: {first.value:.2f} → {last.value:.2f} ({trend}){fit}")
    for o in _others(result, base):
        oz = o.zscores.get(formula, {})
        ok_ = [k for k in o.periods if k.endswith("P") and oz.get(k) and oz[k].value is not None]
        if ok_:
            z = oz[ok_[-1]]
            zo = zone_of(z.value) if zone_of else z.zone
            out.append(f"{o.name}: {z.value:.2f} by {ok_[-1]} ({zo.lower()}, about {z.rating})"
                       + (": in distress." if "distress" in zo.lower() else ": out of distress." if "safe" in zo.lower()
                          else ": not in distress, but not safe either."))
    return _clip(out) + _history_fccr(result, history)


def _pays(s, k: str) -> Optional[float]:
    """FCCR when it is 2.5x or more, else None: the Z-score alone then says little about default
    (Match Group: 1.40, "distress", at 7.8x coverage)."""
    f = (getattr(s, "fccr", None) or {}).get(k) or {}
    v = getattr(f.get("credit"), "value", None)
    return v if v is not None and v >= 2.5 else None


def _distress(result) -> str:
    """Why default is not unlikely, in words, or "": coverage under 1.0x or a Z-score in the distress zone today."""
    s = result.scenarios[0]
    k = _ltm(getattr(s, "periods", None) or [])
    if not k:
        return ""
    out = []
    f = (s.fccr.get(k) or {}).get("credit")
    if f is not None and f.value is not None and f.value < 1.0:
        out.append(f"FCCR is only {times(f.value)}")
    for zs in (getattr(s, "zscores", None) or {}).values():
        z = zs.get(k)
        if z is not None and z.value is not None:
            if "distress" in str(z.zone).lower() and not _pays(s, k):
                out.append(f"the Z-score is {z.value:.2f}, in the distress zone")
            break
    return ("default is a real risk (" + " and ".join(out) + ")") if out else ""


def recovery(result, sp: dict, history: Optional[dict] = None) -> list:
    rec = result.scenarios[0].recovery
    if not rec:
        return []
    today = rec[0]
    trouble = _distress(result)
    left = today.net_ev is not None and today.secured_claims is not None and today.net_ev <= today.secured_claims
    if getattr(today, "bond_secured", False):
        short = today.recovery_pct < 99.95
        out = [f"Our bond is secured: it shares the {money(today.net_ev)} post-cost value with the other secured claims "
               f"({money(today.secured_claims)}), " + ("which is more than they can all be paid from." if short else
                                                       "which covers them in full."),
               f"Estimated recovery {today.recovery_pct:.1f}% (S&P grade '{today.grade}'); the ~40% usually quoted is for "
               "unsecured bonds, and secured ones should do better: " + (
                   "a good fallback if things go wrong." if today.recovery_pct >= 70 else
                   "some protection, but we would still lose part of our money." if today.recovery_pct >= UNSECURED_NORM
                   else "a weak fallback for a secured bond, so the call rests on default being unlikely.")]
        return _recovery_rest(out, rec, sp, history)
    out = [f"Our bond ranks with the unsecured claims: secured claims ({money(today.secured_claims)}) are paid first from a "
           f"{money(today.net_ev)} post-cost value, " + ("which leaves nothing for us." if left else
           "so every dollar of new secured debt comes out of our recovery.")]
    out.append(f"Estimated recovery {today.recovery_pct:.1f}% (S&P grade '{today.grade}'), "
               + ("about" if abs(today.recovery_pct - UNSECURED_NORM) < 2 else
                  "above" if today.recovery_pct >= UNSECURED_NORM else "below") + " the ~40% typical for senior "
               "unsecured bonds: " + ("the usual fallback, no more." if abs(today.recovery_pct - UNSECURED_NORM) < 2
                                      else "a good fallback if things go wrong." if today.recovery_pct >= UNSECURED_NORM
                                      else "a weak fallback, and " + trouble + ": the price has to pay for a likely loss."
                                      if trouble else
                                      "a weak fallback, so the call rests on default being unlikely."))
    return _recovery_rest(out, rec, sp, history)


def _recovery_rest(out: list, rec: list, sp: dict, history: Optional[dict]) -> list:
    """The bullets that hold for any bond: more secured debt, S&P's own grade, the issue rating."""
    from .recovery import published_for
    today = rec[0]
    if len(rec) > 1:
        worst = rec[-1]
        verb = "stays at" if abs(worst.recovery_pct - today.recovery_pct) < 0.05 else "falls to"
        out.append(f"If the company first adds all the secured debt the liens test allows, recovery {verb} "
                   f"{worst.recovery_pct:.1f}% (grade '{worst.grade}').")
    pub = (sp or {}).get("published") or {}
    g, p = published_for(pub, getattr(today, "bond_secured", False))
    stale = getattr(today, "stale", None)
    if stale:                     # one bullet: the warning and why S&P's old grade is no check on the estimate
        out.append(stale + (f" Its grade '{g}'" + (f" ({p:.0f}%)" if p is not None else "")
                            + " is no check on today's estimate." if g not in (None, "", "n.a.") else ""))
    elif g not in (None, "", "n.a."):
        out.append(f"S&P publishes grade '{g}'" + (f" ({p:.0f}%)" if p is not None else "")
                   + (", in line with our estimate." if g == today.grade else
                      f", vs. our '{today.grade}'; debt may have changed since its report."))
    if today.issue_rating:
        out.append(f"The grade notches the issue rating to {today.issue_rating}.")
    return _clip(out) + history_recovery(today.recovery_pct, history)


def pricing(f) -> list:
    if f is None:
        return []
    return _clip([
        f"Price change ≈ −modified duration × spread change: {f.mod_duration:.2f} × {f.spread_change_bp:+.0f}bp "
        f"= {f.price_change_pct * 100:+.2f}%.",
        f"Spread {f.current_spread_bp:.0f}bp today vs. a fair {f.fair_spread_bp:.0f}bp from comparable bonds.",
        f"Fair clean price {f.fair_clean:.2f} vs. {f.clean_price:.2f} today: {f.mispricing:+.2f} points, so the bond "
        f"looks {f.verdict}.",
        ("A cheap bond pays us for the risk; " if f.mispricing > 0 else "A rich bond leaves little reward for the risk; ")
        + "the estimate ignores convexity, so it is most reliable for small spread moves.",
    ])


def expected_loss(el, market=None, years: Optional[float] = None, history: Optional[dict] = None) -> list:
    if el is None:
        return []
    out = [f"Expected loss = chance of default × loss if default: {pct(el.default_prob, 2)} × "
           f"{pct(el.loss_given_default, 1)} = {pct(el.expected_loss_rate, 2)} a year.",
           f"Loss-adjusted yield = {el.yield_label} {pct(el.bond_yield, 2)} − expected loss = "
           f"{pct(el.expected_yield, 2)} (${el.expected_income_dollars:,.0f} a year on ${el.position:,.0f}): "
           + ("after losses the bond still pays well, which supports the credit." if el.expected_yield >= 0.05 else
              "after losses little is left, so the price must be cheap to justify it.")]
    if years and years > 0:
        cum = 1 - (1 - el.default_prob) ** years
        out.append(f"Over the {years:.0f} years to maturity the cumulative default chance is {pct(cum, 1)} "
                   "(1 − (1 − annual)^years).")
    if market is not None and market.implied_pd is not None:
        higher = market.implied_pd > el.default_prob
        out.append(f"The spread implies {pct(market.implied_pd, 2)} a year (OAS ÷ (1 − recovery)) vs. Bloomberg's "
                   f"{pct(el.default_prob, 2)}: " + ("the market may be overpricing the risk, which supports a buy."
                                                     if higher else "the spread does not overpay for the risk."))
    return _clip(out) + _history_fccr(None, history)


# ------------------------------------------------------------------ Milestone 18: the default history's look-alikes

def _history_fccr(result, history: Optional[dict]) -> list:
    """One line: our FCCR against the FCCR the defaults most like our bond had before they defaulted."""
    h = history or {}
    theirs, n = h.get("fccr"), h.get("n")
    if theirs is None or not n:
        return []
    base = result.scenarios[0] if result is not None and getattr(result, "scenarios", None) else None
    ours = h.get("our_fccr")
    if ours is None and base is not None:
        f = [base.pdata[k].fccr for k in base.periods if getattr(base.pdata[k], "fccr", None) is not None]
        ours = f[0] if f else None
    if ours is None:
        return []
    return [f"Default history: the {n} defaults most like our bond had FCCR of {theirs:.2f}x before they failed vs our "
            f"{ours:.2f}x: " + ("far stronger than the companies that defaulted, good for us." if ours > theirs * 1.3
                                 else "only a little stronger, a risk." if ours > theirs else
                                 "as weak as the companies that defaulted, a warning for us.")]


def history_recovery(ours: Optional[float], history: Optional[dict]) -> list:
    h = history or {}
    theirs, n = h.get("recovery"), h.get("n")
    if theirs is None or not n or ours is None:
        return []
    return [f"Default history: bondholders of the {n} look-alikes recovered {theirs:.0f}% (median) vs our {ours:.1f}%: "
            + ("we would get back more than they did, good for us." if ours >= theirs else
               "we would get back less than they did, a risk the spread must pay for.")]
