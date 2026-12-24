import json

import pytest

from conftest import BASE, FIX
from engine.analysis import Options, analyze
from engine.ebitda import CREDIT, SUGGESTED, chosen_ebitda, suggest
from engine.model_loader import AddbackLine
from engine.recovery import notch_rating, run_recovery, sp_grade
from engine.refinancing import new_debt_rates, next_large_maturity, refinancing_estimate
from engine.terms import load_terms


# ------------------------------------------------------------------ EBITDA

def test_ltm_ebitda_comparison(result):
    c = result.scenarios[0].ebitda["LTM"]
    assert c.reported == 1406000
    assert c.issuer == 1498000
    assert c.credit == 1428250
    # 1,406,000 + 50% x 8,000 + 50% x 22,500 + 1,000 + 0% x 5,000 + 24,000 - 23,000 + 1,000
    assert c.suggested == pytest.approx(1424250)
    assert c.difference_suggested_vs_credit == pytest.approx(-4000)
    team = {i.name: i.team_pct for i in c.items}
    assert team["Restructuring costs(sevarance and other)"] == 0.5


def test_projected_years_use_only_model_figures(result):
    c = result.scenarios[1].ebitda["2028P"]
    assert c.suggested is None and c.issuer is None
    assert c.credit == result.scenarios[1].model.value("adj_ebitda", "2028P")


def test_sbc_is_not_blindly_added_back():
    recurring_sbc = AddbackLine("Stock-based compensation", {"2024A": 60000, "2025A": 65000, "LTM": 70000}, 1.0, None)
    pct, reason = suggest(recurring_sbc, ["2024A", "2025A"])
    assert pct == 0.0 and "Recurring non-cash compensation" in reason


@pytest.mark.parametrize("name, amounts, expected_pct", [
    ("Restructuring costs", {"2024A": 10, "2025A": 10, "LTM": 10}, 0.5),     # recurring
    ("Transaction costs", {"2024A": 0, "2025A": 10, "LTM": 10}, 1.0),        # one-off
    ("Less: gains on sale", {"2024A": -5, "2025A": -5, "LTM": -5}, 1.0),     # subtracted
    ("Debt extinguishment loss", {"2024A": 0, "2025A": 0, "LTM": 6}, 0.0),   # below EBITDA
    ("Mystery item", {"LTM": 9}, 0.0),                                      # unknown -> not applied
])
def test_suggestion_rules(name, amounts, expected_pct):
    assert suggest(AddbackLine(name, amounts, None, None), ["2024A", "2025A"])[0] == expected_pct


def test_user_choice_of_ebitda(result):
    s = result.scenarios[0]
    assert chosen_ebitda(s.model, s.ebitda, "LTM", SUGGESTED)[:2] == (pytest.approx(1424250), SUGGESTED)
    value, basis, note = chosen_ebitda(s.model, s.ebitda, "2028P", SUGGESTED)
    assert basis == CREDIT and "not available" in note


# ---------------------------------------------------------------- recovery

def test_recovery_waterfall_arithmetic(cap, sp):
    r = run_recovery(cap, sp, "today")
    gross = 408000 * 5.0 + 587000                  # 2,627,000
    net_ev = gross * 0.95                          # 2,495,650
    secured = 0.85 * 600000 + 500000 + 285000 + 830000   # 2,125,000
    left = net_ev - 367000 - secured               # 3,650
    unsecured = 450000 + 585000 + 300000           # 1,335,000
    assert r.net_ev == pytest.approx(net_ev)
    assert r.secured_claims == pytest.approx(secured)
    assert r.left_for_unsecured == pytest.approx(left)
    assert r.unsecured_claims == pytest.approx(unsecured)
    assert r.recovery_pct == pytest.approx(100 * left / unsecured)
    assert r.grade == "6" and r.issue_rating == "BB-"
    assert r.explanation.is_estimate


def test_recovery_editable_inputs_and_max_secured(cap, sp):
    rich = run_recovery(cap, sp, "rich", ebitda_at_default=800000, multiple=6.0)
    assert rich.recovery_pct == 100.0 and rich.grade == "3"          # S&P caps unsecured debt at '3' for a BB+ issuer
    assert rich.notches == 0 and rich.issue_rating == "BB+"
    assert any("capped at '3'" in s_ and "para. 90" in s_ for s_ in rich.explanation.steps)
    maxed = run_recovery(cap, sp, "max", extra_secured=2000000, ebitda_at_default=800000, multiple=6.0)
    assert maxed.secured_claims == rich.secured_claims + 2000000
    # 5,117,650 - 367,000 - 4,125,000 = 625,650 left for 1,335,000 of unsecured claims
    assert maxed.recovery_pct == pytest.approx(100 * 625650 / 1335000)
    assert maxed.recovery_pct < rich.recovery_pct


def test_unknown_security_and_unsecured_revolver_count_as_unsecured(cap, sp):
    """A bond the documents don't call secured or unsecured is treated as unsecured (finance leases stay in the
    priority claims), and an unsecured revolver is assumed 85% drawn, like a secured one."""
    import copy
    c = copy.deepcopy(cap)
    rev = next(i for i in c.instruments if i.is_revolver)
    bond = next(i for i in c.instruments if i.name.startswith("7.125% senior notes due 2032"))
    rev.secured, bond.secured = False, None
    r = run_recovery(c, sp, "today")
    assert r.secured_claims == pytest.approx(500000 + 285000 + 830000)
    assert r.unsecured_claims == pytest.approx(0.85 * 600000 + 450000 + 585000 + 300000)
    assert any("treated as unsecured" in a and "2032" in a for a in r.explanation.assumptions)
    assert not any("lease" in a.lower() and "treated as unsecured" in a for a in r.explanation.assumptions)


def test_result_has_today_and_max_secured_recovery(result):
    cases = [r.case for r in result.scenarios[0].recovery]
    assert cases == ["today", "issuer maxes out secured debt capacity"]


@pytest.mark.parametrize("pct, grade", [
    (100, "1+"), (99.99, "1"), (90, "1"), (89.99, "2"), (70, "2"), (69.99, "3"),
    (50, "3"), (49.99, "4"), (30, "4"), (29.99, "5"), (10, "5"), (9.99, "6"), (0, "6")])
def test_sp_grade_band_edges(pct, grade):
    assert sp_grade(pct)[0] == grade


def test_notching():
    assert sp_grade(0)[1] == -2 and notch_rating("BB+", -2) == "BB-"
    assert sp_grade(95)[1] == +2 and notch_rating("BB+", 2) == "BBB"


# -------------------------------------------------------------- refinancing

def test_next_large_maturity_is_2028_secured_notes(cap):
    assert next_large_maturity(cap).id == "notes_2028"


def test_refinancing_estimate_and_override(cap):
    r = refinancing_estimate(cap)
    assert (r.low, r.high) == (0.0519, 0.0625)
    assert r.estimate == pytest.approx(0.0559)
    assert r.current_interest == pytest.approx(830000 * 0.0625)        # ~$52mm
    assert r.change == pytest.approx(830000 * (0.0559 - 0.0625))
    o = refinancing_estimate(cap, bloomberg_ytw=0.058)
    assert o.used_rate == 0.058 and "Bloomberg" in o.used_source


def test_new_debt_rate_builder(cap):
    rates = new_debt_rates(cap, sofr=0.04, market_adjustment=0.0025)
    assert rates["secured_floating_tla"].rate == pytest.approx(0.04 + 0.0125)
    assert rates["secured_floating_tlb"].rate == pytest.approx(0.04 + 0.0150)
    assert rates["unsecured_fixed"].rate == pytest.approx(0.07125 + 0.0025)
    assert "SOFR 4.00%" in rates["secured_floating_tla"].built_from


# -------------------------------------------------------- springing / notes

def test_no_springing_covenant_means_no_springing_section(result):
    assert result.springing is None
    assert "No springing covenant" in result.springing_note


def test_springing_section_appears_when_documents_have_one(tmp_path, cap, sp):
    raw = json.loads((FIX / "xpo_terms.json").read_text(encoding="utf-8"))
    raw["covenants"].append({
        "id": "test_springing", "name": "Springing first lien leverage", "document": "revolver",
        "family": "secured_leverage", "direction": "max", "limit": 2.5, "kind": "springing",
        "source": {"document": "revolver", "page": 1, "section": "test", "quote": "test"}})
    path = tmp_path / "terms.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    res = analyze([BASE], load_terms(path), cap, sp, Options())
    assert res.springing and res.springing[0].id == "test_springing"
    assert res.springing_note == ""


def test_tiered_notes(result):
    tiers = [n.tier for n in result.tiered_notes]
    assert tiers == sorted(tiers) and tiers[0] == 1
    tier1 = " ".join(n.text for n in result.tiered_notes if n.tier == 1)
    assert "2.06x vs. the 3.50x" in tier1 and "$1,615mm" in tier1 and "$140mm" in tier1
    assert all(n.bold == (n.tier == 1) for n in result.tiered_notes)
    assert all(n.sources for n in result.tiered_notes)


def test_payout_note_mentions_buybacks(result):
    text = result.scenarios[0].payout_note.inputs["Summary"]
    assert "buybacks" in text and "no dividend" in text


def test_every_term_has_page_and_quote(terms):
    for c in terms.covenants:
        assert c.source.page and c.source.quote, c.id
    for b in terms.baskets.values():
        assert b.source.page and b.source.quote, b.id


def test_expected_loss_and_yield():
    from engine.recovery import expected_loss
    el = expected_loss(0.02, 25.0, 0.07125, 100000)
    assert el.loss_given_default == pytest.approx(0.75)
    assert el.expected_loss_rate == pytest.approx(0.015)          # 2% x 75%
    assert el.expected_loss_dollars == pytest.approx(1500)
    assert el.expected_yield == pytest.approx(0.05625)            # 7.125% - 1.5%
    assert el.expected_income_dollars == pytest.approx(5625)


def test_expected_loss_only_when_drsk_given(terms, cap, sp):
    from conftest import BASE
    from engine.analysis import Options, analyze
    assert analyze([BASE], terms, cap, sp, Options()).scenarios[0].expected_loss is None
    r = analyze([BASE], terms, cap, sp, Options(default_prob=0.02)).scenarios[0]
    assert r.expected_loss.recovery_pct == pytest.approx(r.recovery[0].recovery_pct)


def test_zscore_double_prime_ltm(result):
    from engine.zscore import Z_DOUBLE_PRIME, GREY, rating_for, zone
    z = result.scenarios[0].zscores[Z_DOUBLE_PRIME]["LTM"]
    # X1 = (1,759 - 1,785) / 8,308; X2 = 1,332 / 8,308; X3 = 875 / 8,308; X4 = 1,973 / 6,335
    x1, x2, x3, x4 = -26 / 8308, 1332 / 8308, 875 / 8308, 1973 / 6335
    assert z.value == pytest.approx(3.25 + 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4)
    assert z.zone == GREY and z.rating == "BB+"
    assert zone(5.86, Z_DOUBLE_PRIME) == "Safe" and zone(4.34, Z_DOUBLE_PRIME) == "Distress"
    assert rating_for(4.30, Z_DOUBLE_PRIME) == "BB"


def test_zscore_original_uses_market_cap(result):
    from engine.zscore import Z_ORIGINAL
    s = result.scenarios[0]
    z = s.zscores[Z_ORIGINAL]["LTM"]
    assert z.parts["X4"] == pytest.approx(s.model.market_cap / 6335000)
    assert z.parts["X5"] == pytest.approx(8834 / 8308)


def test_fair_value_worked_example():
    from engine.pricing import fair_value, market_implied_pd
    f = fair_value(94.0, 2.47, 3.43, 450, 400)
    assert f.dirty_price == pytest.approx(96.47)
    assert f.price_change_pct == pytest.approx(0.01715)
    assert round(f.fair_clean, 2) == 95.65 and round(f.mispricing, 2) == 1.65
    m = market_implied_pd(450, 25.0, 0.02)
    assert m.implied_pd == pytest.approx(0.06)                  # 4.5% / 75%
    assert "supports a buy" in m.verdict
    assert "against" in market_implied_pd(100, 25.0, 0.02).verdict


def test_payout_table(result):
    rows = result.scenarios[0].payout_rows
    assert [r.period for r in rows][:4] == ["2023A", "2024A", "2025A", "2026P"]     # past years included
    r = rows[3]
    assert r.total == pytest.approx(r.buybacks + r.dividends)
    assert r.left_after == pytest.approx(r.free_cash_flow - r.total)


def test_credit_fccr_follows_the_ebitda_choice(terms, cap, sp):
    from engine.ebitda import REPORTED
    r = analyze([BASE], terms, cap, sp, Options(ebitda_choice=REPORTED)).scenarios[0]
    assert r.fccr["2026P"]["credit"].value != r.fccr["2026P"]["credit_team"].value
    p = r.pdata["2026P"]
    assert r.fccr["2026P"]["credit"].value == pytest.approx((p.ebitda[REPORTED] - p.capex) / p.interest)


def _rates(treasury, index=None):
    from engine.rates import Rates
    return Rates(treasury=treasury, index=index or {})


def test_rate_options_in_order(cap):
    import datetime as dt
    from engine.refinancing import choose, rate_options
    r = _rates({"2023-05-24": {"5": 0.0370, "7": 0.0370, "10": 0.0380},
                "2026-12-11": {"5": 0.0470, "7": 0.0480, "10": 0.0490}},
               {"BB": {"2026-12-11": 0.0610}})
    opts = rate_options(cap, r, dt.date(2026, 12, 12), rating="BB+")
    assert [o.key for o in opts] == ["bloomberg", "rating", "bond", "loan", "spread"]
    assert [o.check for o in opts] == [False, False, False, False, True]
    loan = opts[3]
    assert loan.rate == pytest.approx(0.0559) and "Term Loan B" in loan.how and "newest secured loan" in loan.how
    market = opts[1]
    assert market.rate == 0.0610 and "BB" in market.how and "Conservative for secured debt" in market.how
    spread = opts[4]
    # the 2028 secured notes (issued May 24, 2023, 5-year term): 6.25% - 3.70% Treasury that day = 255bp, on today's
    # 5-year Treasury 4.70%; only bonds ranking like the maturing debt (secured) are used
    assert spread.rate == pytest.approx(0.0470 + 0.0625 - 0.0370, abs=1e-9)
    assert "May 24, 2023" in spread.how and "ranking differently" not in spread.how and "2031" not in spread.how
    assert choose(opts) == (market.rate, market.label)                   # today's market, not a loan + 40bp
    assert choose([o for o in opts if o.key != "rating"])[0] == opts[2].rate    # no index yield: its newest bond
    assert choose([o for o in opts if o.key not in ("rating", "bond")]) == (loan.rate, loan.label)
    assert choose(opts, own=0.065) == (0.065, "Your own rate")
    with_bbg = rate_options(cap, r, dt.date(2026, 12, 12), bloomberg_ytw=0.058, rating="BB+")
    assert choose(with_bbg)[0] == 0.058


def test_rate_options_offline_and_unrated(cap):
    import datetime as dt
    from engine.refinancing import choose, rate_options
    opts = rate_options(cap, _rates({}), dt.date(2026, 12, 12), rating="")
    by = {o.key: o for o in opts}
    assert by["spread"].rate is None and "could not be reached" in by["spread"].how
    assert by["rating"].rate is None and "no S&P rating" in by["rating"].how
    assert choose(opts)[1] == "The company's newest bond"
    r = refinancing_estimate(cap, rate=0.07, rate_source="Your own rate")
    assert r.used_rate == 0.07 and r.used_source == "Your own rate"


def test_fred_key_uses_the_official_api(monkeypatch, tmp_path):
    from engine import rates as R
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.setattr(R, "ENV_FILE", tmp_path / ".env")
    assert R.fred_key() == ""                                            # no key anywhere
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=x\nFRED_API_KEY = 'abc123'\n", encoding="utf-8")
    assert R.fred_key() == "abc123"                                      # read from .env
    seen = []
    def fake_get(url, timeout):
        seen.append(url)
        return '{"observations": [{"date": "2026-12-10", "value": "6.05"}, {"date": "2026-12-11", "value": "."}]}'
    monkeypatch.setattr(R, "_get", fake_get)
    assert R._fred("BAMLH0A1HYBBEY", "2026-11-01", 5) == {"2026-12-10": pytest.approx(0.0605)}
    assert seen[0].startswith("https://api.stlouisfed.org/") and "api_key=abc123" in seen[0]
    monkeypatch.setenv("FRED_API_KEY", "fromenv")
    assert R.fred_key() == "fromenv"                                     # the environment comes first


def test_treasury_curve_reads_between_terms():
    import datetime as dt
    r = _rates({"2026-12-10": {"5": 0.04, "10": 0.05}})
    assert r.treasury_yield(dt.date(2026, 12, 12), 7.5) == (pytest.approx(0.045), "2026-12-10")   # last day before
    assert r.treasury_yield(dt.date(2026, 12, 9), 7) is None
    from engine.rates import grade_of
    assert [grade_of(x) for x in ("BB-", "BBB+", "B", "CCC+", "")] == ["BB", "BBB", "B", "CCC", None]


def test_old_sp_report_is_flagged_not_passed_off_as_current(cap, sp):
    """XPO's S&P assumptions are from Dec 2023 and the debt table from Sep 2026. The recovery must say the report is
    old, and the commentary must not call S&P's 2023 grade 'in line' with today's estimate (S&P has since raised
    the unsecured notes to BB, one notch under the issuer)."""
    import copy
    import datetime as dt
    from types import SimpleNamespace
    from engine import commentary
    from engine.recovery import stale_note
    r = run_recovery(cap, sp, "today")
    assert r.stale and "Dec 5, 2023" in r.stale and "2.8 years" in r.stale
    assert r.explanation.assumptions[0] == r.stale
    assert any(s.startswith("CHECK: S&P's recovery report is from") for s in r.explanation.steps)
    lines = commentary.recovery(SimpleNamespace(scenarios=[SimpleNamespace(recovery=[r])]), sp)
    text = " ".join(lines)
    assert "in line with our estimate" not in text
    assert "Its grade '6' (0%) is no check on today's estimate." in text
    assert lines[-1] == "The grade notches the issue rating to BB-."      # still fits in the bullet limit

    fresh = copy.deepcopy(sp)
    fresh["source"]["date"] = "2026-08-20"                               # within a year of the 10-Q
    assert run_recovery(cap, fresh, "today").stale is None
    assert "in line with our estimate" in " ".join(commentary.recovery(
        SimpleNamespace(scenarios=[SimpleNamespace(recovery=[run_recovery(cap, fresh, "today")])]), fresh))
    est = copy.deepcopy(sp)
    est["source"]["date"] = "today"                                      # the app's own estimate: never stale
    assert stale_note(est, dt.date(2026, 9, 30)) is None


def test_sp_caps_unsecured_recovery_by_the_issuer_rating():
    """S&P, Recovery Rating Criteria For Corporate Issuers (Mar 31, 2026), para. 90, Table 5: unsecured debt is capped
    at '3' for issuers in the 'BB' category and '2' for 'B' or lower; utilities and REIT-like companies get '2' and
    no cap; para. 21: the published % is rounded down to the nearest 5%."""
    from engine import recovery as rec
    assert [rec.unsecured_cap(r) for r in ("BB+", "BB", "BB-", "B+", "B-", "CCC+", "BBB-", "n.a.")] == \
        ["3", "3", "3", "2", "2", "2", None, None]
    assert rec.unsecured_cap("BB", asset_heavy=True) == "2" and rec.unsecured_cap("B", asset_heavy=True) is None
    assert rec.capped_grade("1+", "BB-") == ("3", 0, "3") and rec.capped_grade("1", "B") == ("2", 1, "2")
    assert rec.capped_grade("4", "B") == ("4", 0, None) and rec.capped_grade("1", "BBB") == ("1", 2, None)
    assert rec.notch_rating("B", rec.capped_grade("1+", "B")[1]) == "B+"              # +1, not +3
    assert [rec.rounded_for_sp(x) for x in (49.9, 50, 3.2, 100)] == [45, 50, 0, 100]
