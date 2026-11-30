"""Slide commentary is written from the analysis numbers, following the pitch guide's rules."""

import pytest

from engine import commentary as cm
from engine import zscore as zs


@pytest.fixture(scope="module")
def base(result):
    return result.scenarios[0]


def test_every_section_gets_short_bullets_with_numbers(result, terms, base):
    from engine import calculations as calc
    sets = {"ebitda": cm.ebitda(result), "fccr": cm.fccr(base, result, terms, calc.bond_coverage_covenant(terms)),
            "covenant": cm.covenant_test(base, result, 0), "liquidity": cm.liquidity(base, terms),
            "capacity": cm.capacity(base, terms), "payout": cm.payout(base), "refinancing": cm.refinancing(result),
            "recovery": cm.recovery(result, {})}
    for name, lines in sets.items():
        assert 1 <= len(lines) <= cm.MAX_BULLETS, name
        assert any(ch.isdigit() for ch in " ".join(lines)), name


def test_ebitda_compares_our_leverage_with_managements(result):
    text = " ".join(cm.ebitda(result))
    assert "for the credit ratios" in text and "on management's" in text
    assert "worse" in text or "better" in text


def test_covenant_commentary_uses_the_25pct_norm_and_the_downside(result, base):
    text = " ".join(cm.covenant_test(base, result, 0))
    assert "25% cushion" in text and "downside" in text.lower()


def test_fccr_is_judged_against_the_buy_thresholds(result, terms, base):
    text = " ".join(cm.fccr(base, result, terms, None))
    assert "1.50x" in text and "1.25x" in text
    assert "because" in text and ("credit is improving" in text or "credit is weakening" in text)


def test_the_reason_given_pushes_the_ratio_the_way_it_moved(result, base):
    import re
    for line in cm.covenant_test(base, result, 0):
        m = re.search(r"(rises|falls) from .*? because (\w[\w ]*?) (rises|falls)", line)
        if m and m.group(2) == "EBITDA":
            lev = "leverage" in line.split(" from ")[0]
            assert (m.group(1) == m.group(3)) != lev       # EBITDA up lifts coverage but lowers leverage


def test_zscore_has_zone_trend_and_downside(result):
    safe, distress = zs.ZONES[zs.Z_DOUBLE_PRIME]
    text = " ".join(cm.zscore(result, zs.Z_DOUBLE_PRIME, safe, distress))
    assert "Trend" in text and ("improving" in text or "weakening" in text or "stable" in text)


def test_recovery_compared_with_the_40pct_norm(result):
    assert "40%" in " ".join(cm.recovery(result, {}))


def test_expected_loss_and_cumulative_default():
    from engine.recovery import expected_loss
    el = expected_loss(0.02, 40.0, 0.07)
    text = " ".join(cm.expected_loss(el, None, 5))
    assert "2.00% × 60.0% = 1.20%" in text and "9.6%" in text          # 1 − 0.98^5


def test_expected_yield_uses_the_yield_to_worst_when_given():
    from engine.recovery import expected_loss
    el = expected_loss(0.02, 40.0, 0.084, yield_label="yield to worst")
    assert abs(el.expected_yield - (0.084 - 0.012)) < 1e-9
    assert "yield to worst 8.40%" in " ".join(cm.expected_loss(el))
