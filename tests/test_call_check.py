"""Milestone 19 C: does the deck agree with the call?"""
import io

from pptx import Presentation
from pptx.util import Inches

from engine import call_check as CC

FOR_ = ["FCCR stays at 2.45x in the downside, well above the 1.50x hurdle: good for us.",
        "Mitigant: the industry had the fewest US defaults of any since 2000.",
        "Liquidity of $860mm covers the next two years of maturities, a real cushion."]
AGAINST_ = ["Risk: the 5 closest defaults all had more secured debt ahead of us.",
            "The company can add $1.4bn of secured debt ahead of us, which is bad for us.",
            "Leverage rose to 3.1x, worse for us, and buybacks keep it there.",
            "Covenant headroom is thin at 12%, a warning for the next downturn."]


def test_each_bullet_leans_for_against_or_neither():
    assert [CC.lean(b) for b in FOR_] == [1, 1, 1]
    assert [CC.lean(b) for b in AGAINST_] == [-1, -1, -1, -1]
    assert CC.lean("Context: only 30% of defaults came in a downturn.") == 0
    assert CC.lean("Revenue was $8.8bn in the last 12 months.") == 0


def test_a_buy_with_mostly_risk_bullets_warns_and_names_the_slides():
    slides = [("Covenants: Key Findings", AGAINST_[:3]), ("Debt Capacity and Recovery", AGAINST_[3:] + FOR_[:1]),
              ("Executive Summary", FOR_[1:])]
    c = CC.check(slides, "Buy", fair_clean=99.0, clean=101.1)
    assert c.n_for == 3 and c.n_against == 4
    assert c.score == "3 bullets for, 4 against: argues against a BUY."
    assert c.warnings[0].startswith("Your deck argues the other way")
    assert "Covenants: Key Findings (0 for, 3 against)" in c.warnings[1]
    assert "Executive Summary" not in c.warnings[1]
    assert any("fair value (99.00) is below today's price (101.10)" in w for w in c.warnings)


def test_a_matching_deck_does_not_warn():
    c = CC.check([("Thesis", FOR_), ("Risks", AGAINST_[:1])], "Buy", fair_clean=102.0, clean=101.1)
    assert c.score == "3 bullets for, 1 against: fits a BUY." and c.warnings == []
    hold = CC.check([("Thesis", FOR_), ("Risks", AGAINST_[:3])], "Hold")
    assert hold.score.endswith("balanced, as a HOLD should be.") and hold.warnings == []
    sell = CC.check([("Thesis", FOR_)], "Sell")
    assert sell.warnings[0].startswith("Your deck argues the other way")
    assert CC.check([("Thesis", FOR_)], "Buy", ytw=5.0, fair_ytw=6.0).warnings[0].startswith("BUY, but the bond yields")


def test_the_bullets_are_read_from_the_made_deck():
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "Covenants: Key Findings"
    tb = s.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(3)).text_frame
    tb.text = AGAINST_[0]
    tb.add_paragraph().text = "Headroom"                         # a label, not a takeaway
    tb.add_paragraph().text = FOR_[0]
    buf = io.BytesIO()
    prs.save(buf)
    got = CC.bullets_of(buf.getvalue())
    assert got == [("Covenants: Key Findings", [AGAINST_[0], FOR_[0]])]


def test_the_warnings_go_in_the_findings_file():
    from engine import findings
    c = CC.check([("Covenants", AGAINST_)], "Buy")
    text = findings.findings_file("Acme", "7% notes", [], {"Issuer": "Acme"}, call="Buy", call_check=c.lines())
    assert "Does the deck agree with the call (Buy)? 0 bullets for, 4 against: argues against a BUY." in text
    assert "Your deck argues the other way" in text
