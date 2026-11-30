"""Plain-text printout of an AnalysisResult (a stand-in for the Milestone 2 screen)."""

from __future__ import annotations

from .ebitda import BASIS_LABELS
from .explain import money, pct, times


def _row(label, values, width=10):
    return f"{label:<44}" + "".join(f"{v:>{width}}" for v in values)


def to_text(result, show_explanations: bool = False) -> str:
    out = [f"COVENANT ANALYSIS: {result.company}", "=" * 100]
    for n in result.data_notes:
        out.append("DATA NOTE: " + n)

    for s in result.scenarios:
        out += ["", "#" * 100, f"SCENARIO: {s.name}  (colour bands: {s.kind})", "#" * 100]
        for w in s.warnings:
            out.append(w)
        ks = s.periods

        out += ["", "1. EBITDA comparison (LTM)"]
        c = s.ebitda.get("LTM")
        if c:
            out.append(f"   Reported {money(c.reported)} | Issuer {money(c.issuer)} | CREDIT {money(c.credit)} | "
                       f"Suggested {money(c.suggested)} (vs CREDIT {money(c.difference_suggested_vs_credit)})")
            for i in c.items:
                if i.amount:
                    out.append(f"   - {i.name:<44} {money(i.amount):>8}  team {pct(i.team_pct, 0):>5}  "
                               f"suggested {pct(i.suggested_pct, 0):>5}  {i.reason}")

        out += ["", "2. FCCR block", _row("Period", ks)]
        out.append(_row("CREDIT FCCR", [f"{s.fccr[k]['credit'].display} {s.fccr[k]['credit'].color[0].upper()}" for k in ks]))
        out.append(_row("Indenture FCCR", [f"{s.fccr[k]['indenture'].display} {s.fccr[k]['indenture'].color[0].upper()}" for k in ks]))
        out.append(_row("Indenture FCCR (reported EBITDA)", [s.fccr[k]['indenture_reported'].display for k in ks]))

        sr = s.sensitivity[ks[-1]]
        out += ["", f"3. Rate sensitivity ({sr.bp:+.0f}bp, {sr.mode})",
                _row("CREDIT FCCR after shock", [s.sensitivity[k].credit_fccr_after.display for k in ks]),
                _row("Indenture FCCR after shock", [s.sensitivity[k].indenture_fccr_after.display for k in ks])]

        out += ["", "4. Covenant tests (main = strictest) and 5. EBITDA cushion"]
        for i, t in enumerate(s.covenant_tests[ks[0]]):
            out.append(f"   {t.covenant.name} ({t.covenant.kind}, limit {t.covenant.limit:.2f}x)")
            if t.side_note:
                out.append(f"     Side note: {t.side_note}")
            for basis in t.results:
                vals = []
                for k in ks:
                    tt = s.covenant_tests[k][i]
                    m = tt.results.get(basis)
                    vals.append(f"{m.display} {m.color[0].upper()}" if m else "-")
                out.append(_row(f"     {BASIS_LABELS[basis]}", vals))
            cvals = [s.covenant_tests[k][i].cushions.get("credit").display
                     if s.covenant_tests[k][i].cushions.get("credit") else "-" for k in ks]
            out.append(_row("     EBITDA cushion (CREDIT)", cvals))
        out.append("   Permissions:")
        for j, m in enumerate(s.permissions[ks[0]]):
            out.append(_row(f"     {m.label[:40]}", [s.permissions[k][j].display.split(' -> ')[-1][:9] for k in ks]))

        out += ["", "5b. New debt capacity (ESTIMATE)",
                _row("Total", [s.capacity[k].display for k in ks]),
                _row("  of which secured (liens test)", [s.capacity[k].secured_display for k in ks])]

        out += ["", "6. Liquidity vs. maturities"]
        for ly in s.liquidity:
            out.append(f"   {ly.year}: liquidity {money(ly.liquidity)} vs maturing {money(ly.maturing)} "
                       f"-> {times(ly.coverage)} [{ly.color}] {', '.join(ly.instruments)}")
            for n in ly.notes:
                out.append(f"        {n}")

        out += ["", "7. Recovery (ESTIMATE, S&P method)"]
        for r in s.recovery:
            out.append(f"   {r.case}: net EV {money(r.net_ev)}, secured {money(r.secured_claims)}, left "
                       f"{money(r.left_for_unsecured)} for {money(r.unsecured_claims)} unsecured -> "
                       f"{r.recovery_pct:.1f}% = '{r.grade}' ({r.issue_rating})")

        out += ["", "9. Dividends / buybacks", "   " + s.payout_note.inputs["Summary"]]
        for n in s.choice_notes[:1]:
            out.append("   Note: " + n)

        if show_explanations:
            out += ["", "--- sample explanation boxes ---",
                    s.fccr["LTM"]["credit"].explanation.to_text(),
                    s.covenant_tests["LTM"][0].results["credit"].explanation.to_text(),
                    s.capacity["LTM"].explanation.to_text()]

    r = result.refinancing
    out += ["", "=" * 100, "8. Refinancing estimate (ESTIMATE)"]
    if r:
        out.append(f"   {r.instrument.name}: range {pct(r.low, 2)}-{pct(r.high, 2)}, estimate {pct(r.estimate, 2)}; "
                   f"using {pct(r.used_rate, 2)} ({r.used_source}) -> interest {money(r.new_interest, 1)} vs "
                   f"{money(r.current_interest, 1)} today ({money(r.change, 1)} a year)")
    out.append("   New-debt rates: " + "; ".join(v.built_from for v in result.new_debt_rates.values()))

    out += ["", "10. Important covenant notes"]
    for n in result.tiered_notes:
        out.append(f"   Tier {n.tier}{' **' if n.bold else '   '} {n.text}")
    out += ["", "Springing covenant: " + (result.springing_note or "see springing section")]
    out += ["", "Open items:"] + [f"   - {o}" for o in result.open_items]
    return "\n".join(out)
