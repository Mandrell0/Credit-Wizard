"""Milestone 16: every commentary bullet says what it means for us, Format 2 gets the standard deck, and the
standard tick lists what it adds without ticking anything."""
import pytest

from engine import commentary as cm
from engine import deck_full

GOOD_OR_BAD = ("good for", "bad for", "worse for", "risk", "protects", "supports", "drag", "cushion", "safe",
               "weak", "fallback", "argues", "credible", "flatter", "pays", "paid first", "default", "matters")


@pytest.fixture(scope="module")
def base(result):
    return result.scenarios[0]


def test_every_commentary_set_says_what_it_means_for_the_credit(result, terms, base):
    from engine import calculations as calc
    sets = {"ebitda": cm.ebitda(result), "fccr": cm.fccr(base, result, terms, calc.bond_coverage_covenant(terms)),
            "covenant": cm.covenant_test(base, result, 0), "liquidity": cm.liquidity(base, terms),
            "capacity": cm.capacity(base, terms), "capacity reading": cm.capacity_reading(base, terms),
            "payout": cm.payout(base, terms), "refinancing": cm.refinancing(result),
            "recovery": cm.recovery(result, {}), "permissions": cm.permissions(base, terms)}
    for name, lines in sets.items():
        if not lines:
            continue
        text = " ".join(lines).lower()
        assert any(w in text for w in GOOD_OR_BAD), name


def test_low_points_and_recovery_say_good_or_bad(result, terms, base):
    fccr = " ".join(cm.fccr(base, result, terms, None))
    assert "interest stays covered even here" in fccr or "interest would be at risk" in fccr
    rec = " ".join(cm.recovery(result, {}))
    assert "comes out of our recovery" in rec and ("good fallback" in rec or "weak fallback" in rec)


def test_format_2_call_box_gets_the_yield():
    assert deck_full.rec_text("Recommendation: Buy", "Hold", "", "") == \
        "Recommendation: Hold   |   YTW [fill in from Bloomberg]"


def test_format_2_puts_the_builds_after_its_appendix_divider():
    from engine import slides as old
    secs = [old.Section("Revenue build | all", "Revenue Build: All Segments", "Revenue Build: All Segments", "", []),
            old.Section("Revenue build | analysis", "Segment Analysis", "Segment Analysis", "", [])]
    reqs = [old.SlideRequest(s, old.FULL, True) for s in secs]
    got, rest = deck_full.place("2", reqs, standard=True)
    assert [r.section.title for r in got["appendix"]["after"]] == ["Revenue Build: All Segments"]
    assert [r.section.title for r in got["segment_revenue"]["replace"]] == ["Segment Analysis"]
    got1, _ = deck_full.place("1", reqs, standard=True)
    assert [r.section.title for r in got1["appendix_segment_build"]["replace"]] == ["Revenue Build: All Segments"]
    assert [r.section.title for r in got1["segments"]["replace"]] == ["Segment Analysis"]


def _other_company():
    """The XPO results renamed to another company with no fair value: nothing may be written for XPO."""
    import json
    from pathlib import Path
    from engine import slides as old
    text = (Path(__file__).resolve().parent.parent / "fixtures" / "xpo_export.json").read_text(encoding="utf-8")
    d = json.loads(text.replace("XPO", "Acme").replace("LTL", "Freight"))
    return old.sections(d["tables"], d["notes"], d.get("charts", {}))


@pytest.mark.parametrize("fmt", ["1", "2"])
def test_another_company_gets_the_same_standard_deck(fmt):
    import io
    import re
    from pptx import Presentation
    from engine import deck_standard, interpret
    from engine import slides as old
    secs = interpret.apply(_other_company())
    facts = {"issuer": "Acme Holdings, Inc."}
    secs = deck_standard.sections(secs, facts) + secs
    reqs = [old.SlideRequest(s, old.FULL, True) for s in secs if s.key in deck_standard.STANDARD_KEYS]
    b = deck_full.build(fmt, reqs, {}, "Acme Holdings, Inc.", "Notes", "Dec 2026", facts, standard=True, call="HOLD")
    t = b.titles
    assert "Covenants: Key Findings" in t and "Free Cash Flow: Base and Downside" in t
    assert t.index("Covenants: Key Findings") == t.index("Free Cash Flow: Base and Downside") + 1
    assert "Mispricing and Fair Spread" not in t                    # no fair value typed
    prs = Presentation(io.BytesIO(b.data))
    made = [s for s in prs.slides if any(sh.name == "Commentary" for sh in s.shapes)]
    words = " ".join(sh.text_frame.text for s in made for sh in s.shapes if sh.has_text_frame)
    assert not re.search(r"\bXPO\b|\bLTL\b", words)
    exec_ = " ".join(sh.text_frame.text for sh in prs.slides[1].shapes if sh.has_text_frame)
    assert re.search(r"\bHOLD\b|Recommendation: Hold", exec_) and "YTW" in exec_


def test_one_and_three_segment_companies():
    from engine import deck_cw
    from engine import segment_build as sb
    years_p = [2026, 2027, 2028, 2029, 2030]

    def seg(name, rev0, g):
        i = sb.Input(f"{name}.g", name, "Volume", "", sb.GROWTH, {2025: 0.0}, {y: g for y in years_p}, "trend")
        rev = {2024: rev0, 2025: rev0}
        for y in years_p:
            rev[y] = rev[y - 1] * (1 + g)
        return sb.Segment(name, "growth", f"{name} grows.", [i], rows=[sb.Row(name, "", rev, "total")], revenue=rev)
    one = deck_cw.segment_analysis(sb.Analysis("$mm", [2024, 2025], years_p, [seg("Engines", 900, 0.03)]))
    assert len(one.tables) == 1 and "half" not in one.tables[0] and "we expect it to grow" in one.commentary[1]
    three = deck_cw.segment_analysis(sb.Analysis("$mm", [2024, 2025], years_p, [
        seg("A", 100, 0.01), seg("B", 500, 0.02), seg("C", 300, -0.02)]))
    assert [t["first"] for t in three.tables] == ["B", "C"]
    assert "Other segments (A) are in the Revenue build appendix." in three.tables[1]["notes"]
