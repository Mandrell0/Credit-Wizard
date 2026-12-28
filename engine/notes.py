"""Written notes: the dividends / buybacks note and the tiered covenant notes."""

from __future__ import annotations

from dataclasses import dataclass

from .explain import Explanation, Source, money, times
from .terms import CapitalStructure, CovenantTerms


def payout_note(model, cap: CapitalStructure, rp_status: dict, total_net_leverage: dict) -> Explanation:
    """1-2 sentences: are dividends AND buybacks manageable, and is there room for more?
    No capacity number (BUILD_PLAN 7.9)."""
    years = [p.key for p in model.projected]
    payouts = {k: (model.value("buybacks", k) or 0) + (model.value("dividends", k) or 0) for k in years}
    fcf = {k: model.value("free_cash_flow", k) for k in years}
    covered = [k for k in years if fcf[k] is not None and fcf[k] >= payouts[k]]
    open_years = [k for k in years if rp_status.get(k) == "Available"]
    lev = [total_net_leverage[k] for k in years if total_net_leverage.get(k) is not None]
    max_lev = max(lev) if lev else None
    pays_div = (cap.buybacks.get("dividend_per_share") or 0) > 0 or any(model.value("dividends", k) for k in years)
    buys = any(model.value("buybacks", k) for k in years)            # Iron Mountain's 1.1bn of dividends were called buybacks
    so_far = cap.buybacks.get("cumulative_program")
    what = "dividends and buybacks" if pays_div and buys else "dividends" if pays_div else "buybacks"
    aside = "; ".join(([] if pays_div else ["no dividend is paid"]) +
                      ([f"{money(so_far)} bought back so far under the program"] if so_far else []))

    if any(payouts.values()):
        s1 = (f"{model.scenario_name}: projected {what} of {money(min(payouts.values()))}-{money(max(payouts.values()))} a year "
              + (f"({aside}) " if aside else "") + f"are covered by free cash flow in {len(covered)} of {len(years)} years.")
    else:
        s1 = f"{model.scenario_name}: no dividends or buybacks are projected."
    if not any(rp_status.get(k) in ("Available", "Not available") for k in years):
        s2 = "Whether the covenants allow more is not known until the indenture is read."
    elif len(open_years) == len(years):
        s2 = (f"Total net leverage peaks at {times(max_lev)}, below the unlimited-payments threshold, so the "
              "covenants leave room for more; the real limit is cash, not the indenture.")
    elif open_years:
        s2 = (f"The unlimited-payments permission is open in {len(open_years)} of {len(years)} years; in the others "
              "payouts must fit the general basket and the builder, so room for more is limited.")
    else:
        s2 = "The unlimited-payments permission is closed in every year, so more payouts would have to fit the baskets."
    steps = [f"{k}: payouts {money(payouts[k])} vs. free cash flow {money(fcf[k])}; total net leverage "
             f"{times(total_net_leverage.get(k))} -> unlimited RP {rp_status.get(k, 'n.a.')}." for k in years]
    return Explanation(
        title=f"Dividends and buybacks ({model.scenario_name})",
        inputs={"Summary": s1 + " " + s2},
        steps=steps,
        assumptions=["Free cash flow is your model's Output-tab Free Cash Flow (before debt repayment).",
                     "Payouts = share repurchases + common dividends from the model's cash flow statement."],
        sources=[Source(cap.source.document, cap.buybacks.get("source", {}).get("page"),
                        cap.buybacks.get("source", {}).get("section", ""),
                        cap.buybacks.get("source", {}).get("quote", ""))] if cap.buybacks.get("source") else [],
    )


@dataclass
class TieredNote:
    tier: int
    text: str
    bold: bool
    sources: list
    ids: tuple = ()          # the terms the note is about (e.g. 'change_of_control')


def tiered_notes(terms: CovenantTerms, context: dict) -> list:
    """Fill the note templates from the terms file with computed numbers, ranked by tier."""
    out = []
    for n in terms.tiered_notes:
        try:
            text = n["text"].format(**context)
        except KeyError as missing:
            text = n["text"] + f" [value {missing} not available]"
        sources = [s for s in (terms.find_source(i) for i in n.get("source_ids", [])) if s]
        out.append(TieredNote(n["tier"], text, n["tier"] == 1, sources, tuple(n.get("source_ids", []))))
    return sorted(out, key=lambda t: t.tier)


@dataclass
class PayoutYear:
    period: str
    buybacks: float
    dividends: float
    total: float
    free_cash_flow: object
    left_after: object            # free cash flow - payouts
    total_net_leverage: object
    rp_status: str                # "Available" / "Not available" / "n.a."
    # where the cash goes (cash flow statement): cash_generated = debt_repaid + total + added_to_cash + other
    cash_generated: object = None # cash from operations + cash from investing
    debt_repaid: object = None    # net debt paid down (term debt + revolver), positive = paid down
    added_to_cash: object = None  # net change in cash
    other_uses: object = None     # anything else (e.g. other financing), so the uses add up
    stock_comp: object = None     # stock-based comp (non-cash; why FCF differs from cash generated)
    debt_start: object = None     # total debt at the end of the year before
    debt_end: object = None
    cash_start: object = None
    cash_end: object = None


def payout_table(model, rp_status: dict, total_net_leverage: dict, cap=None) -> list:
    """Year-by-year dividends and buybacks vs. free cash flow, past (A) and projected (P) years.

    Projected years: the model's cash flow statement.
    Past years (the model has no past cash flow statement): buybacks from the equity roll-forward, cash generated
    = the Output tab's free cash flow, debt repaid and cash kept from the change in the balance sheet, and
    'other' is whatever is left (acquisitions, spin-offs, other financing)."""
    out = []
    keys = [p.key for p in model.periods if p.kind in ("A", "P")]
    no_dividend = cap is not None and (cap.buybacks.get("dividend_per_share") or 0) == 0
    for i, k in enumerate(keys):
        past = k.endswith("A")
        v = lambda key: model.lines.get(key, {}).get(k)
        prev = keys[i - 1] if i else None
        balances = (model.total_debt(prev) if prev else None, model.total_debt(k),
                    model.value("cash", prev) if prev else None, v("cash"))
        fcf = v("free_cash_flow")
        if past and fcf is None:
            continue                           # years before the Output tab starts
        bb = v("buybacks")
        if bb is None:
            bb = v("buybacks_equity")
        dv = v("dividends")
        if dv is None and no_dividend:
            dv = 0.0
        total = None if bb is None and dv is None else (bb or 0.0) + (dv or 0.0)
        if past:
            d0, d1, c0, c1 = balances
            gen = fcf
            repaid = None if None in (d0, d1) else d0 - d1
            chg = None if None in (c0, c1) else c1 - c0
            sbc = None
        else:
            cfo, cfi, chg = v("cfo"), v("cfi"), v("net_change_cash")
            gen = None if cfo is None or cfi is None else cfo + cfi + (v("vehicle_debt_flow") or 0.0)
            flows = [x for x in (v("debt_flow"), v("revolver_flow")) if x is not None]
            repaid = -sum(flows) if flows else None
            sbc = v("sbc")
        other = None
        if None not in (gen, repaid, chg, total):
            other = gen - repaid - total - chg
            other = 0.0 if abs(other) < 1 else other
        out.append(PayoutYear(k, bb, dv, total, fcf, None if fcf is None or total is None else fcf - total,
                              total_net_leverage.get(k), rp_status.get(k, "n.a."), gen, repaid, chg, other, sbc,
                              *balances))
    return out
