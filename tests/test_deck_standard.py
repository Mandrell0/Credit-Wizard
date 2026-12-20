"""Milestone 14: the standard credit approach (one tick sets the team's standard slides; combined slides; the full
presentation in the XPO deck's order)."""
import io

from pptx import Presentation

from test_app import run_app


def _texts(prs):
    def walk(shapes):
        for sh in shapes:
            if sh.shape_type == 6:
                yield from walk(sh.shapes)
            else:
                yield sh
    out = []
    for s in prs.slides:
        t, rows = [], []
        for sh in walk(s.shapes):
            if sh.has_text_frame and sh.text_frame.text.strip():
                t.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                rows += [[c.text for c in r.cells] for r in sh.table.rows]
        out.append((t, rows))
    return out


def test_the_standard_tick_makes_the_teams_slides_in_order():
    at = run_app()
    at.checkbox(key="slide_standard").check().run()
    assert not at.exception, at.exception
    ticked = [c.label for c in at.checkbox if (c.key or "").startswith("sl_inc_") and c.value]
    assert set(ticked) == {"Title slide: XPO, Inc.", "EBITDA: issuer vs. yours", "Covenants: key findings",
                           "Covenant tests and headroom"}         # the combined slides come with the tick itself
    labels = [c.label for c in at.checkbox]
    assert "Fair price and bond terms" not in labels and "Debt capacity and recovery" not in labels
    next(b for b in at.button if b.key == "make_slides").click().run()
    assert not at.exception, at.exception
    slides = _texts(Presentation(io.BytesIO(at.session_state["slides_bytes"])))
    titles = [t[0] for t, _ in slides]
    assert titles[1:] == ["Fair Price and Bond Terms", "EBITDA: issuer vs. yours", "Covenants: key findings",
                          "Covenant tests and headroom", "Free Cash Flow: Base and Downside",
                          "Debt Maturities and Liquidity", "Debt Capacity and Recovery",
                          "Altman Z-Score and Loan to Value"]            # one slide each: nothing spills over
    terms = dict((r[0], r[1]) for r in slides[1][1] if len(r) > 1)
    assert terms["Issued"] == "05/24/2023" and terms["Coupon"] == "7.125%" and terms["CUSIP"] == "[fill in]"
    fcf = {r[0]: r[1:] for r in slides[5][1]}
    assert list(fcf) == ["", "Free cash flow: Base", "Free cash flow: Downside", "Left after payouts: Downside",
                         "Total net leverage: Base", "Total net leverage: Downside"]
    assert fcf["Total net leverage: Downside"][3] == "2.72x"            # 2028P, as on the Cash flow tab
    mat = {r[0]: r[1:] for r in slides[6][1]}
    assert mat[""] == ["2028", "2031"] and mat["Liquidity ÷ maturities: Base"] == ["1.12x", "1.09x"]
    assert mat["Liquidity ÷ maturities: Downside"][0] == "1.06x"
    assert "5.59%" in slides[6][0] and any("Interest change a year" in t for t in slides[6][0])
    cap = slides[7]
    assert cap[1][1][0] == "Total new debt capacity: Base" and "24.3%" in cap[0] and "S&P published" in cap[0]
    assert any("lowest, $7,353mm in 2028P" in t for t in cap[0])
    alt = slides[8]
    assert "12%" in alt[0] and "$194.10" in alt[0] and alt[1][1][0] == "Base case"


def test_the_full_presentation_follows_the_xpo_order_with_the_fair_value():
    at = run_app()
    for k, v in (("px_clean", 101.10), ("px_accrued", 2.375), ("px_duration", 1.52), ("px_oas", 90.0),
                 ("px_fair", 75.0)):
        at.number_input(key=k).set_value(v)
    at.run()
    at.radio(key="slide_what").set_value("The full presentation").run()
    at.checkbox(key="slide_standard").check().run()
    at.radio(key="deck_call").set_value("Buy").run()
    next(b for b in at.button if b.key == "make_slides").click().run()
    assert not at.exception, at.exception
    slides = _texts(Presentation(io.BytesIO(at.session_state["slides_bytes"])))
    titles = [t[0].split("\n")[0] if t else "" for t, _ in slides]
    order = ["Executive Summary", "Capital Structure", "Covenants: Key Findings", "Covenant Tests and Headroom",
             "EBITDA: Issuer vs. Yours", "Free Cash Flow: Base and Downside", "Debt Maturities and Liquidity",
             "Debt Capacity and Recovery", "Altman Z-Score and Loan to Value", "Scorecard"]
    at_ = [titles.index(t) for t in order]
    assert at_ == sorted(at_)                                    # the XPO deck's order
    assert "Fair Price and Bond Terms" not in titles             # folded into the Executive Summary
    ex = slides[titles.index("Executive Summary")]
    assert any("Fair value 101.34 vs 101.10 today" in t for t in ex[0])
    terms = {r[0]: r[1] for r in ex[1] if len(r) > 1}
    assert terms["Dirty Price / Clean Price"] == "103.47 / 101.10" and terms["Mod. duration (to worst)"] == "1.52"
