"""The written takeaways follow the numbers: a weak company never gets the sentences written for a strong one."""
import pytest

from engine import interpret, model_loader, portfolio_credit, sec_filings, statements


def _tests_section(fccr, secured, liens, payouts, cases=("base", "downside")):
    cols = ["Who", "Limit", "LTM"] + [f"Worst year, {c}" for c in cases]

    def row(label, *cells):
        return {"label": label, "cells": [{"text": c} for c in cells]}
    table = {"columns": cols, "rows": [
        row("Your FCCR", "CREDIT", "> 1.50x base / > 1.25x downside", "2.00x", *fccr),
        row("Secured net leverage ratio", "Banks", "≤ 3.00x", "2.00x", *secured),
        row("Fixed charge coverage ratio (ratio debt test)", "Bond", "≥ 2.00x", "2.59x", *["0.50x (2028P)"] * len(cases)),
        row("Extra secured debt (liens test)", "Bond", "≤ 3.50x", liens, *["allowed 1 of 7 yrs"] * len(cases)),
        row("Unlimited restricted payments", "Bond", "< 3.50x", "5.27x", *payouts)]}
    from engine import slides
    return slides.Section("Company-wide | Covenant tests", "Covenant tests and headroom", "Covenant tests and headroom",
                          "", [table])


def _text(*a, **k):
    return interpret.covenant_tests([_tests_section(*a, **k)], interpret.Facts())


def test_a_strong_company_keeps_the_good_sentences():
    cov, bank, _, pay = _text(("4.00x (2027P)", "2.45x (2027P)"), ("1.00x (2027P)", "1.50x (2027P)"), "2.00x",
                              ("allowed 7 of 7 yrs", "allowed 7 of 7 yrs"))
    assert "interest is safe even in a recession" in cov and "1.20x above CREDIT's 1.25x hurdle" in cov
    assert "No covenant default in sight" in bank and "50% headroom" in bank
    assert "unlimited in every projected year of both cases" in pay


def test_a_weak_company_gets_the_warnings():
    cov, bank, debt, pay = _text(("0.13x (2032P)", "0.09x (2032P)"), ("6.00x (2032P)", "7.46x (2032P)"), "3.71x",
                                 ("allowed 0 of 7 yrs", "allowed 0 of 7 yrs"))
    assert "misses CREDIT's hurdle in both cases" in cov and "doesn't cover the interest" in cov
    assert "A covenant default is possible" in bank and "7.46x" in bank
    assert "over its limit" in debt
    assert "shut off in every projected year" in pay
    assert "safe" not in cov and "No covenant default" not in bank


def test_a_failing_bond_test_is_not_called_a_default():
    # the bond's ratio test falls to 0.50x here, but only the banks' tests can force a default
    bank = _text(("4.00x", "2.45x"), ("1.00x", "2.80x"), "2.00x", ("allowed 6 of 7 yrs", "allowed 2 of 7 yrs"))[1]
    assert "Thin covenant headroom" in bank and "secured net leverage" in bank


def test_payouts_in_some_years_and_one_case():
    both = _text(("4.00x", "2.45x"), ("1.00x", "1.50x"), "2.00x", ("allowed 6 of 7 yrs", "allowed 2 of 7 yrs"))[3]
    assert "6 of 7 years in the base, 2 of 7 years in the downside" in both
    one = _text(("4.00x",), ("1.00x",), "2.00x", ("allowed 7 of 7 yrs",), cases=("base",))
    assert "half done" in one[0] and "both cases" not in one[3]


@pytest.mark.parametrize("gone", ["safe", "in sight"])
def test_downside_only_shortfall(gone):
    cov = _text(("2.00x", "1.00x"), ("1.00x", "1.50x"), "2.00x", ("allowed 7 of 7 yrs", "allowed 7 of 7 yrs"))[0]
    assert "falls short in a recession" in cov and gone not in cov


def test_the_coverage_row_the_portfolio_reads_is_the_funds_own():
    assert portfolio_credit.MODEL_ROWS["fccr"][0] == "(Adj. EBITDA - Capex) / Interest"


def test_a_business_consolidation_charge_is_a_one_off():
    import re
    role = next(r for rx, r in statements.GUESS if re.search(rx, "business consolidation and other activities", re.I))
    assert role == "one_off"


def test_exhibits_come_from_secs_list():
    page = ("&lt;TYPE&gt;8-K\n&lt;FILENAME&gt;gt-20261102.htm\n&lt;TYPE&gt;EX-99.1\n"
            "&lt;FILENAME&gt;a2026q3earningsrelease.htm\n&lt;TYPE&gt;EX-101.SCH\n&lt;FILENAME&gt;gt.xsd")
    assert sec_filings.typed_pages(page) == [("8-K", "gt-20261102.htm"), ("EX-99.1", "a2026q3earningsrelease.htm")]


def test_added_years_hold_total_debt_when_notes_only_move_to_current():
    P = model_loader.Period
    m = model_loader.TeamModel.__new__(model_loader.TeamModel)
    m.scenario_name, m.warnings = "Base case", []
    m.periods = [P("2029P", 2029, "P"), P("2030P", 2030, "P")]
    m.lines = {"current_debt": {"2029P": 100.0, "2030P": 600.0}, "long_term_debt": {"2029P": 900.0, "2030P": 400.0},
               "revolver": {}, "net_change_cash": {"2029P": 5.0, "2030P": -5.0}}
    model_loader.extend_to_year(m, 2032)
    assert m.total_debt("2031P") == m.total_debt("2032P") == 1000.0
    assert m.lines["net_change_cash"]["2032P"] == -5.0


def test_a_sentence_in_a_deck_is_not_read_as_a_table_row():
    from engine import deck_report as DR
    assert DR._reads_as_text("Total net leverage rises from 4.15x (2023A) to 7.99x (2032P), so payouts are capped.")
    assert not DR._reads_as_text("Net leverage 4.1x 3.9x n.a. 3.2x")
    assert not DR._reads_as_text("Total net leverage: allowed? | 4.15x | 4.57x")


@pytest.mark.parametrize("name", ["Net (Gain) Loss on Asset Sales", "Gain on sale of assets", "Gains on sale of real estate"])
def test_gains_on_selling_assets_are_one_offs(name):
    import re
    assert next(r for rx, r in statements.GUESS if re.search(rx, name, re.I)) == "one_off"


def _model(lines, issuer=None):
    from types import SimpleNamespace as N
    P = model_loader.Period
    m = model_loader.TeamModel.__new__(model_loader.TeamModel)
    m.scenario_name, m.warnings, m.lines = "Base case", [], lines
    m.periods = [P("2025A", 2025, "A"), P("LTM", 2026, "LTM"), P("2026P", 2026, "P"), P("2027P", 2027, "P")]
    m.adj_tab = N(issuer_reported=issuer or {})
    return m


def test_early_checks_catch_the_mistakes_that_reached_slides():
    from engine import model_checks as mc
    good = {"revenue": {"2025A": 1000.0, "LTM": 1020.0, "2026P": 1050.0}, "adj_ebitda": {"2025A": 200.0, "LTM": 210.0},
            "receivables": {"2025A": 100.0, "2026P": 105.0}, "current_debt": {}, "revolver": {},
            "long_term_debt": {"2025A": 800.0, "2026P": 750.0, "2027P": 700.0}, "debt_flow": {"2026P": -50.0, "2027P": -50.0}}
    assert mc.early_checks(_model(good, {"LTM": 230.0})) == []
    bad = dict(good, adj_ebitda={"2025A": 200.0, "LTM": 90.0}, receivables={"2025A": 100.0, "2026P": 20.0},
               long_term_debt={"2025A": 800.0, "2026P": 750.0, "2027P": 1500.0})
    text = " ".join(f.text for f in mc.early_checks(_model(bad, {"LTM": 1.06})))
    for part in ("Total debt goes from", "wrong unit or row", "EBITDA falls 55%", "Receivables, inventory and payables release"):
        assert part in text


@pytest.mark.parametrize("name, stake", [
    ("Investments in unconsolidated affiliates", True), ("Equity method investments", True),
    ("Investments in and advances to affiliates", True), ("Investment in Diamond Green Diesel joint venture", True),
    ("Short-term investments", False), ("Other current assets", False)])
def test_stakes_in_other_businesses_are_held_flat(name, stake):
    from engine import model_fit
    assert bool(model_fit.STAKES.search(name)) == stake


def test_working_capital_days_use_the_year_end_balance():
    from engine import model_fit
    cols = ["J", "K", "L", "M"]
    xs = model_fit._days({"J": 10.0, "K": 20.0, "L": 30.0, "M": 40.0}, dict.fromkeys(cols, 365.0), cols)
    assert xs == [20.0, 30.0, 40.0]           # the last one gives back the last balance, so year one has no catch-up


def test_a_refinancing_can_cost_more_than_a_low_coupon(cap):
    import dataclasses
    from engine.refinancing import next_large_maturity, refinancing_estimate
    old = next_large_maturity(cap)
    r = refinancing_estimate(cap, target=dataclasses.replace(old, rate=0.04125))
    assert r.estimate == pytest.approx(0.0559) and r.change > 0        # the newest loan + 40bp, not the 4.125% coupon
    bare = dataclasses.replace(cap, instruments=[i for i in cap.instruments if i.rate_type != "floating"])
    r = refinancing_estimate(bare, target=next_large_maturity(bare))
    assert r.estimate == next_large_maturity(bare).rate                # nothing newer to price from: today's coupon
