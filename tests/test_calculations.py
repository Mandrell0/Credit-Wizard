import pytest

from engine import calculations as calc
from engine import flags
from engine.calculations import PeriodData
from engine.ebitda import CREDIT, REPORTED
from engine.sensitivity import ALL_DEBT, FLOATING, rate_shock


# ---------------------------------------------------------- FCCR vs Output tab

@pytest.mark.parametrize("scenario_index", [0, 1])
def test_credit_fccr_matches_output_tab_exactly(result, scenario_index):
    s = result.scenarios[scenario_index]
    output = s.model.output_rows["FCCR"]
    assert len(output) == 10  # 2023A-2025A, LTM, 2026P-2031P
    for period, expected in output.items():
        assert s.fccr[period]["credit"].value == pytest.approx(expected, abs=1e-12), period


def test_indenture_fccr_is_ebitda_over_fixed_charges(result):
    s = result.scenarios[0]
    m = s.fccr["LTM"]["indenture"]
    assert m.value == pytest.approx(1428250 / 208000)
    assert m.color == flags.GREEN
    assert s.fccr["LTM"]["indenture_reported"].value == pytest.approx(1406000 / 208000)


def _pd(**kw):
    base = dict(period="X", kind="P", year=2027, extended=False, ebitda={CREDIT: 1000.0, REPORTED: 900.0},
                interest=100.0, capex=200.0, cash=50.0, total_debt=3000.0, secured_debt=1500.0,
                floating_debt=750.0, revolver_drawn=0.0)
    base.update(kw)
    return PeriodData(**base)


def test_indenture_fccr_red_only_when_it_fails(terms):
    assert calc.indenture_fccr(_pd(ebitda={CREDIT: 199.0}), terms).color == flags.RED
    assert calc.indenture_fccr(_pd(ebitda={CREDIT: 200.0}), terms).color == flags.YELLOW
    assert calc.indenture_fccr(_pd(ebitda={CREDIT: 300.0}), terms).color == flags.GREEN


# --------------------------------------------------------------- divide by zero

def test_zero_interest_shows_na_not_zero(terms):
    pd = _pd(interest=0.0)
    m = calc.credit_fccr(pd, "base")
    assert m.value is None and m.display == "n.a." and m.color == flags.NA
    assert "not a failed test" in m.explanation.to_text()
    assert calc.indenture_fccr(pd, terms).display == "n.a."


def test_zero_ebitda_leverage_shows_na(terms):
    tests = calc.covenant_tests(_pd(ebitda={CREDIT: 0.0}), terms, [CREDIT])
    lev = next(t for t in tests if t.family == "secured_leverage")
    assert lev.results[CREDIT].display == "n.a."
    assert lev.results[CREDIT].color == flags.NA
    assert lev.cushions[CREDIT].display == "n.a."


# ------------------------------------------------------------ covenant tests

def test_main_test_is_strictest_and_bond_goes_in_side_note(result):
    tests = {t.family: t for t in result.scenarios[0].covenant_tests["LTM"]}
    sec = tests["secured_leverage"]
    assert sec.covenant.id == "bank_secured_net_leverage" and sec.covenant.limit == 3.00
    assert sec.side_note.startswith("From the 7.125% 2031 notes, the covenant is 3.50x")
    cov = tests["coverage"]
    assert cov.covenant.id == "bank_interest_coverage"        # maintenance wins the 2.00x tie
    assert "2.00x" in cov.side_note
    assert "total_leverage" not in tests                       # only a permission + an inactive test


def test_projected_years_test_model_adj_and_reported_ebitda(result):
    tests = result.scenarios[1].covenant_tests["2028P"]
    for t in tests:
        assert set(t.results) == {CREDIT, REPORTED}


def test_quarterly_tests_say_year_end(result):
    t = result.scenarios[0].covenant_tests["2027P"][0]
    assert "tested at year-end" in t.results[CREDIT].explanation.to_text()


def test_permissions_show_available_not_red_green(result):
    perms = result.scenarios[0].permissions["LTM"]
    rp = next(m for m in perms if m.label.startswith("Unlimited restricted"))
    assert rp.color == flags.AVAILABLE
    # debt at principal (10-Q $3,207mm), not the $3,124mm carrying value: indentures count principal
    assert rp.value == pytest.approx((3207000 - 260000) / 1428250)


def test_cushion_formulas(terms):
    pd = _pd()
    tests = {t.family: t for t in calc.covenant_tests(pd, terms, [CREDIT])}
    # coverage: 1 - 2.00 x 100 / 1000 = 80%
    assert tests["coverage"].cushions[CREDIT].value == pytest.approx(0.80)
    # leverage: ratio = (1500 - 50) / 1000 = 1.45x; 1 - 1.45 / 3.00
    assert tests["secured_leverage"].cushions[CREDIT].value == pytest.approx(1 - 1.45 / 3.0)


# ------------------------------------------------------------ debt capacity

def test_debt_capacity_hand_check(terms, cap):
    pd = _pd(ebitda={CREDIT: 1000000.0}, interest=200000.0, secured_debt=1500000.0, cash=100000.0)
    m = calc.debt_capacity(pd, terms, cap, CREDIT, 0.08)
    ratio_debt = (1000000 / 2.0 - 200000) / 0.08                 # 3,750,000
    cf_left = 3750000 - (600000 + 500000 + 285000)               # 2,365,000
    general_left = max(1025000, 0.75 * 1000000)                  # 1,025,000
    assert m.value == pytest.approx(ratio_debt + cf_left + general_left)
    liens_room = 3.5 * 1000000 - (1500000 - 100000)              # 2,100,000
    assert m.secured == pytest.approx(max(cf_left + 150000, liens_room))
    assert m.bank_secured_room == pytest.approx(3.0 * 1000000 - 1400000)
    assert m.explanation.is_estimate


# --------------------------------------------------------------- sensitivity

def test_rate_shock_floating_and_all_debt(result, terms, cap):
    s = result.scenarios[0]
    pd = calc.build_period_data(s.model, s.ebitda, cap)["LTM"]
    row = rate_shock(pd, terms, cap, "base", 100, FLOATING)
    floating = 3207000 * cap.floating_share            # = the 10-Q's $785mm of floating term loans
    assert floating == pytest.approx(785000)
    assert row.extra_interest == pytest.approx(floating * 0.01)
    assert row.credit_fccr_after.value == pytest.approx((1428250 - 475000) / (208000 + floating * 0.01))
    row_all = rate_shock(pd, terms, cap, "base", 50, ALL_DEBT)
    assert row_all.extra_interest == pytest.approx(3207000 * 0.005)
    assert row_all.indenture_fccr_after.value == pytest.approx(1428250 / (208000 + 3207000 * 0.005))


# ------------------------------------------------------ liquidity / maturities

def test_year_with_no_maturity_gets_a_note(result):
    rows = {r.year: r for r in result.scenarios[0].liquidity}
    for y in (2026, 2027):
        assert rows[y].maturing == 0
        assert any(n.startswith(f"No debt matures in {y}") for n in rows[y].notes)
    assert rows[2028].maturing == 830000
    assert rows[2031].maturing == 285000 + 450000


def test_revolver_and_tla_springing_flags(result):
    rows = {r.year: r for r in result.scenarios[1].liquidity}
    assert any("revolver matures Apr 30, 2030" in n for n in rows[2030].notes)
    spring = next(n for n in rows[2028].notes if "springing" in n)
    assert "would not spring" in spring
    # Downside: 2027 year-end cash 281,468 + 600,000 undrawn revolver
    assert rows[2028].liquidity == pytest.approx(281468.09 + 600000, abs=1)


def test_stale_output_debt_table_note(result):
    assert result.data_notes and "$3,407mm" in result.data_notes[0] and "$3,207mm" in result.data_notes[0]


def test_capacity_parts_add_up(result):
    for s in result.scenarios:
        for k, c in s.capacity.items():
            if c.value is None:
                continue
            assert c.ratio_debt + c.credit_facilities_left + c.general_basket_left == pytest.approx(c.value)


def test_liquidity_is_cash_plus_undrawn_and_revolver_extended(result):
    liq = result.scenarios[0].liquidity
    for ly in liq:
        assert ly.liquidity == pytest.approx(ly.cash + ly.undrawn_revolver)
    y2031 = next(ly for ly in liq if ly.year == 2031)
    assert y2031.undrawn_revolver > 0                       # revolver assumed extended past 2030
    assert any(n.startswith("ASSUMPTION") for ly in liq for n in ly.notes)


def test_cash_netting_cap_and_gross_leverage():
    p = _pd(cash=900.0, total_debt=3000.0)
    v, text, _ = calc.ratio_value("total_leverage", p, 1000.0, cash_cap=500.0)
    assert v == pytest.approx(2.5) and "capped at" in text          # only $500 of the $900 cash counts
    assert calc.ratio_value("total_leverage", p, 1000.0)[0] == pytest.approx(2.1)
    assert calc.ratio_value("gross_leverage", p, 1000.0)[0] == pytest.approx(3.0)   # no cash taken off


def test_debt_counts_at_principal_not_carrying_value(base, cap):
    """The model's balance sheet shows debt net of discounts and issuance costs ($3,124mm at 9/30/26); the 10-Q
    debt table and the indentures count principal ($3,207mm). Leverage uses principal in every period."""
    from engine.ebitda import build_comparison
    gap = calc.principal_gap(base, cap)
    assert gap == pytest.approx(3207000 - 3124000)
    pdata = calc.build_period_data(base, {p.key: build_comparison(base, p.key) for p in base.periods}, cap)
    assert pdata["LTM"].total_debt == pytest.approx(cap.total_debt)
    assert pdata["2025A"].total_debt == pytest.approx(3313000 + gap)
    v, formula, _ = calc.ratio_value("net_leverage", pdata["LTM"], 1428250)
    assert v == pytest.approx((3207000 - 260000) / 1428250) and "total debt at principal $3,207mm" in formula
    import copy
    far = copy.deepcopy(cap)
    far.instruments[0].principal += 1000000        # a $1bn gap is not discounts: the model counts other debt
    assert calc.principal_gap(base, far) == 0.0
