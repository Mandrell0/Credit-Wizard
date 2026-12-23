"""Milestone 19 part C: does the deck agree with the call? (engine/call_check.py)"""
import datetime as dt
from types import SimpleNamespace as NS

import pytest

from engine import commentary, deck_cw, default_lessons as dl
from engine.call_check import check, lean
from engine.slides import Section


def sec(title, bullets, rows=()):
    return Section(title, title, title, "", [], commentary=list(bullets), row_commentary=list(rows))


# ------------------------------------------------------------------------------------------- lean()

GOOD = [
    "Total debt / EBITDA went from 4.1x in 2022 to 3.2x in 2025: deleveraging, good for us.",
    "Base low point 2.40x in 2027P, above the 1.50x a BUY needs in that case: interest stays covered even here, "
    "which supports the credit.",
    "The bond's rules would let Acme add about $300mm of debt (LTM), 0.3x its EBITDA: little room, which protects us.",
    "**Good for us: interest is safe even in a recession.** Our FCCR's low is 2.1x in the Downside.",
    "**No covenant default in sight:** the tightest test is at worst 2.0x vs ≤ 3.5x, 43% headroom.",
    "**For the credit:** lower leverage than its peers gives more room before a downturn hurts, a point for our bond.",
    "Coverage 4.1x: Protects us for now.",
    "**Mitigant:** they had 6.0x leverage before default vs our 3.0x, so we are far from that path.",
]

BAD = [
    "Total debt / EBITDA went from 3.2x in 2022 to 4.1x in 2025: more leverage, worse for us.",
    "Downside low point 1.10x in 2027P, below the 1.50x a BUY needs in that case: interest would be at risk, "
    "which argues against a BUY.",
    "Acme could add up to $2,000mm of new debt in LTM: a risk for us, as that much new debt would dilute our claim.",
    "**Biggest covenant risk, priming:** the company can add secured debt: it is repaid before us.",
    "**Payouts are barely limited:** the builder basket is easy to stretch, so cash can go to buybacks: bad for us "
    "if earnings fall.",
    "**Free cash flow turns negative in the Downside** ($-50mm in all): the gap is funded with cash or debt, a risk "
    "for us.",
    "Fair clean price 97.10 vs. 99.00 today: -1.90 points, so the bond looks rich (trading above fair value).",
    "**Risk:** 70% of freight defaults came in a downturn or shock: a cyclical risk.",
    "**Weak change of control protection:** our 101% put needs a downgrade as well as a buyout.",
]

NEUTRAL = [
    "Revenue build: total revenue 4,000 in 2025, 4,400 in 2027P.",
    "Up to $500mm could be secured and repaid before",          # cut text: no meaning word at all
    "Steady: little change to the cash that covers our interest.",
    "**Context:** the most common reason companies defaulted is \"fraud\".",
    "Liquidity ÷ maturities = (cash + undrawn revolver) ÷ debt due that year; below 1.0x the company must "
    "refinance, so it depends on the market staying open: a risk for us if it does not.",
    "",
]


@pytest.mark.parametrize("text", GOOD)
def test_good_bullets(text):
    assert lean(text) == 1


@pytest.mark.parametrize("text", BAD)
def test_bad_bullets(text):
    assert lean(text) == -1


@pytest.mark.parametrize("text", NEUTRAL)
def test_neutral_bullets(text):
    assert lean(text) == 0


def test_negations_do_not_flip_wrongly():
    assert lean("This is not a risk for us.") == 1
    assert lean("No default risk from this test.") == 1
    assert lean("These terms don't threaten payment today.") == 1
    assert lean("This is not good for us.") == -1
    assert lean("We are not far from that path: watch new debt.") == -1    # Risk wording in default lessons
    assert lean("We are far from that path.") == 1
    # "little room, which protects us": "little" is not a negation
    assert lean("Little room, which protects us.") == 1
    # The Mitigant/Risk label decides, whatever the text says
    assert lean("**Mitigant:** we are not far from that path: watch new debt.") == 1


def test_real_commentary_functions():
    """Bullets built by the app's own commentary code classify the right way."""
    good_meaning = deck_cw._credit_meaning("Shipments", "grow")
    bad_meaning = deck_cw._credit_meaning("Fuel cost", "rise")
    assert lean(good_meaning) == 1 and lean(bad_meaning) == -1
    assert lean(deck_cw._credit_meaning("Shipments", "hold steady")) == 0

    cheap = NS(mod_duration=4.0, spread_change_bp=-50, price_change_pct=0.02, current_spread_bp=350,
               fair_spread_bp=300, fair_clean=101.0, clean_price=99.0, mispricing=2.0,
               verdict="cheap (trading below fair value)")
    rich = NS(**{**vars(cheap), "fair_clean": 97.0, "mispricing": -2.0, "verdict": "rich (trading above fair value)"})
    assert [lean(b) for b in commentary.pricing(cheap)][2:] == [1, 1]
    assert [lean(b) for b in commentary.pricing(rich)][2:] == [-1, -1]

    years = [NS(year=2027, maturing=100e3, liquidity=900e3, coverage=9.0),
             NS(year=2028, maturing=50e3, liquidity=1200e3, coverage=24.0)]
    lines = commentary.liquidity(NS(liquidity=years, payout_rows=[]), NS(bond_maturity=dt.date(2031, 6, 1)))
    assert lean(lines[0]) == 0                       # the explanation of the measure
    assert lean(lines[1]) == -1                      # $150mm matures before our bond: those lenders are paid first
    assert lean(lines[2]) == 1                       # liquidity builds: good for credit
    assert lean(lines[3]) == 1                       # comfortably covered

    ls = dl.Lessons("Freight", [dl.Lesson(dl.RISK, "a cyclical sector"), dl.Lesson(dl.MITIGANT, "low leverage"),
                                dl.Lesson(dl.CONTEXT, "most defaults were LBOs")])
    assert sorted(lean(b) for b in dl.slide_bullets(ls)) == [-1, 0, 1]


# ------------------------------------------------------------------------------------------- check()

def risky_deck():
    return [
        sec("Executive Summary", [GOOD[0], BAD[0]]),
        sec("Covenant Tests and Headroom", [BAD[1], BAD[3], BAD[4]]),
        sec("Debt Capacity and Recovery", [BAD[2], BAD[5]], rows=[BAD[8]]),
        sec("Fair Price and Bond Terms", [BAD[6], NEUTRAL[0]]),
        sec("Default history", [BAD[7], GOOD[7]]),
    ]


def good_deck():
    return [
        sec("Executive Summary", [GOOD[0], GOOD[1], NEUTRAL[0]]),
        sec("Covenant Tests and Headroom", [GOOD[3], GOOD[4], BAD[3]]),
        sec("Peer Comparison", [GOOD[5]]),
        sec("Default history", [GOOD[7], BAD[7]]),
    ]


def test_buy_with_mostly_risk_bullets_warns_and_names_slides():
    r = check(risky_deck(), "BUY")
    assert (r.for_, r.against, r.neutral) == (2, 9, 1)
    assert r.score == "2 bullets for, 9 against: argues against a BUY"
    assert not r.ok and r.warnings[0].startswith("Your deck argues the other way")
    assert r.against_slides == ["Covenant Tests and Headroom", "Debt Capacity and Recovery",
                                "Fair Price and Bond Terms"]
    for name in r.against_slides:
        assert name in r.warnings[0]
    assert "Executive Summary" not in r.against_slides        # net zero: not pulling either way
    per = {s.title: s.net for s in r.slides}
    assert per["Covenant Tests and Headroom"] == -3 and per["Executive Summary"] == 0


def test_matching_deck_does_not_warn():
    r = check(good_deck(), "Buy")
    assert r.score == "6 bullets for, 2 against: fits a BUY"
    assert r.ok and r.warnings == [] and r.against_slides == []
    assert check(risky_deck(), "SELL").ok


def test_sell_with_mostly_good_bullets_warns():
    r = check(good_deck(), "SELL")
    assert r.warnings[0].startswith("Your deck argues the other way")
    assert "for the bond" in r.warnings[0]
    assert r.against_slides == ["Executive Summary", "Covenant Tests and Headroom", "Peer Comparison"]
    assert "Default history" not in r.against_slides


def test_price_and_yield_contradictions():
    r = check(good_deck(), "BUY", fair_clean=97.0, clean_price=99.5, ytw=0.065, fair_ytw=0.07)
    assert len(r.warnings) == 2
    assert "below today's price (99.50)" in r.warnings[0] and "rich" in r.warnings[0]
    assert "6.50%" in r.warnings[1] and "7.00%" in r.warnings[1]
    # prices that agree with the call give no warning
    assert check(good_deck(), "BUY", fair_clean=101.0, clean_price=99.5, ytw=0.075, fair_ytw=0.07).ok
    s = check(risky_deck(), "SELL", fair_clean=101.0, clean_price=99.5, ytw=7.5, fair_ytw=7.0)
    assert len(s.warnings) == 2 and "cheap" in s.warnings[0] and "7.50%" in s.warnings[1]


def test_hold_never_warns():
    r = check(risky_deck(), "HOLD", fair_clean=90.0, clean_price=99.0, ytw=0.05, fair_ytw=0.09)
    assert r.ok and r.score.endswith("leans against the bond")
    assert check(good_deck(), "hold").score.endswith("leans for the bond")
    even = [sec("A", [GOOD[0], GOOD[1], BAD[0]]), sec("B", [BAD[1], GOOD[2], BAD[2]])]
    r = check(even, "HOLD")
    assert r.ok and r.score == "3 bullets for, 3 against: balanced, which fits a HOLD"


def test_never_changes_the_deck_and_handles_no_call():
    deck = risky_deck()
    before = [(s.title, list(s.commentary), list(s.row_commentary)) for s in deck]
    r = check(deck, "")
    assert r.ok and r.score.endswith("(no call set)")
    assert [(s.title, list(s.commentary), list(s.row_commentary)) for s in deck] == before
    assert len(r.bullets) == 12


def test_a_longer_formula_line_only_explains():
    """A takeaway that defines a measure ('... = (total debt − cash) ÷ EBITDA') judges nothing, however long its name."""
    from engine import call_check as cc
    assert cc.lean("Unlimited payouts depend on total net leverage = (total debt − cash) ÷ EBITDA: at or below "
                   "3.50x the bond places no cap on dividends and buybacks.") == 0
    assert cc.lean("**Payouts are barely limited:** the company can pay out without limit") == -1
