"""Milestone 14: the standard credit approach (one tick sets the team's standard slides; combined slides; the full
presentation in the XPO deck's order)."""
import io

from pptx import Presentation

from engine import bloomberg, market
from test_app import run_app

# A saved XPO share price ($194.10, the figure this slide was first checked against; data/market_cache.json is per
# computer and not in git, so the test brings its own) and the shares on the cover of XPO's Q3 2026 10-Q
# (tests/data/sec_xpo_facts.json): the Loan to Value slide reads these
XPO_MARKET = {"1166003": {"ticker": "XPO", "price": 194.10, "price_date": "2026-12-18", "shares": 116508895,
                          "shares_date": "2026-10-23", "shares_form": "10-Q", "fetched": "2026-12-18"}}


def _saved_price(monkeypatch, tmp_path):
    import json
    f = tmp_path / "market_cache.json"
    f.write_text(json.dumps(XPO_MARKET), encoding="utf-8")
    load = market.load
    monkeypatch.setattr(market, "load", lambda cik, *a, **k: load(cik, *a, **{**k, "cache": f}))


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


def test_the_standard_tick_makes_the_teams_slides_in_order(monkeypatch, tmp_path):
    _saved_price(monkeypatch, tmp_path)
    at = run_app()
    at.checkbox(key="slide_standard").check().run()
    assert not at.exception, at.exception
    ticked = [c.label for c in at.checkbox if (c.key or "").startswith(("sl_inc_", "sl_com_", "sl_dn_")) and c.value]
    assert ticked == []                                  # the tick adds its own slides: nothing below is ticked
    labels = [c.label for c in at.checkbox]
    assert "Fair price and bond terms" not in labels and "EBITDA: issuer vs. yours" not in labels  # no second row
    assert any(w.value == "Do not check any additional boxes if you only want the standard credit approach."
               for w in at.warning)
    assert any("Do not check any additional boxes" in str(t.value) for t in at.toast)      # the pop-up
    listed = " ".join(str(m.value) for m in at.markdown)
    assert "**EBITDA: issuer vs. yours**" in listed and "**Covenant tests and headroom**" in listed
    assert "Segment Analysis: not yet (the company&#x27;s 10-Ks in step 3)" in listed
    next(b for b in at.button if b.key == "make_slides").click().run()
    assert not at.exception, at.exception
    slides = _texts(Presentation(io.BytesIO(at.session_state["slides_bytes"])))
    titles = [t[0] for t, _ in slides]
    hist = [] if bloomberg.hidden() else ["Default history: what it says about our bond"]   # needs the Bloomberg data
    assert titles[1:] == ["Fair Price and Bond Terms", "EBITDA: issuer vs. yours", *hist, "Covenants: key findings",
                          "Covenant tests and headroom", "Free Cash Flow: Base and Downside",
                          "Debt Maturities and Liquidity", "Debt Capacity and Recovery",
                          "Altman Z-Score and Loan to Value"]            # one slide each: nothing spills over
    at_ = lambda title: slides[titles.index(title)]                       # noqa: E731
    terms = dict((r[0], r[1]) for r in slides[1][1] if len(r) > 1)
    if hist:
        lessons = " ".join(at_(hist[0])[0])
        assert "Risk:" in lessons or "Mitigant:" in lessons
    assert terms["Issued"] == "05/24/2023" and terms["Coupon"] == "7.125%" and terms["CUSIP"] == "[fill in]"
    fcf = {r[0]: r[1:] for r in at_("Free Cash Flow: Base and Downside")[1]}
    assert list(fcf) == ["", "Free cash flow: Base", "Free cash flow: Downside", "Left after payouts: Downside",
                         "Total net leverage: Base", "Total net leverage: Downside"]
    assert fcf["Total net leverage: Downside"][3] == "2.72x"            # 2028P, as on the Cash flow tab
    mat = {r[0]: r[1:] for r in at_("Debt Maturities and Liquidity")[1]}
    assert mat[""] == ["2028", "2031"] and mat["Liquidity ÷ maturities: Base"] == ["1.12x", "1.09x"]
    assert mat["Liquidity ÷ maturities: Downside"][0] == "1.06x"
    assert "Market yield for a BB rating" in at_("Debt Maturities and Liquidity")[0] and any("Interest change a year" in t for t in at_("Debt Maturities and Liquidity")[0])
    cap = at_("Debt Capacity and Recovery")
    assert cap[1][1][0] == "Total new debt capacity: Base" and "24.3%" in cap[0] and "S&P published" in cap[0]
    assert any("bottoms at $7,353mm (2028P)" in t for t in cap[0])
    alt = at_("Altman Z-Score and Loan to Value")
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
    order = ["Executive Summary", "Capital Structure", "Debt Maturities and Liquidity", "Debt Capacity and Recovery",
             "Key Management", "EBITDA: Issuer vs. Yours", "Output Downside", "Free Cash Flow: Base and Downside",
             "Covenants: Key Findings", "Covenant Tests and Headroom", "Mispricing and Fair Spread",
             "Expected Loss + Altman Z", "Scorecard"]
    at_ = [titles.index(t) for t in order]
    assert at_ == sorted(at_)                                    # the team's standard order
    assert at_[1:4] == [at_[1], at_[1] + 1, at_[1] + 2]          # capital structure, maturities, capacity in a row
    assert titles.index("Covenants: Key Findings") == titles.index("Free Cash Flow: Base and Downside") + 1
    assert "Altman Z-Score and Loan to Value" not in titles      # Expected Loss + Altman Z keeps it
    assert "Liquidity" not in titles and "Key Covenants" not in titles      # their slides moved
    assert "Fair Price and Bond Terms" not in titles             # folded into the Executive Summary
    ex = slides[titles.index("Executive Summary")]
    assert any("BUY   Fair value 101.34 vs 101.10 today   YTW [fill in from Bloomberg]" in t for t in ex[0])
    terms = {r[0]: r[1] for r in ex[1] if len(r) > 1}
    assert terms["Dirty Price / Clean Price"] == "103.47 / 101.10" and terms["Mod. duration (to worst)"] == "1.52"
