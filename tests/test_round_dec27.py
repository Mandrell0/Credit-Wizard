"""Errors found going through about a hundred real companies in December 2026, each with the numbers that showed it."""
import datetime as dt
import types

from engine import bonds, debt_stack as DS, model_build as MB, model_loader as ML, portfolio as P, sec_filings as S
from engine import sec_statements as SS
from engine import statements as T
import re


def _f(form, period, filed):
    return S.Filing(form, (form + filed).replace("-", ""), period, filed, "m.htm", "")


def test_a_16_week_first_quarter_ends_when_it_really_does():
    """Albertsons and Advance Auto Parts: quarters of 16, 12, 12 and 12 weeks."""
    fs = [_f("10-Q", "2025-06-14", "2025-07-22"), _f("10-Q", "2025-09-06", "2025-10-14"),
          _f("10-Q", "2025-11-29", "2026-01-07"), _f("10-K", "2026-02-28", "2026-04-21"),
          _f("10-K", "2025-02-22", "2025-04-21")]
    end, form, why, _ = P.next_period(fs, P.Company(1, "Large accelerated filer", "0228"))
    assert abs((end - dt.date(2026, 6, 20)).days) <= 7 and form == "10-Q"


def test_a_13_week_company_is_unchanged():
    fs = [_f("10-Q", "2025-09-27", "2025-11-05"), _f("10-Q", "2025-12-27", "2026-02-04"),
          _f("10-Q", "2026-03-28", "2026-05-06"), _f("10-K", "2026-06-27", "2026-08-12"),
          _f("10-K", "2025-06-28", "2025-08-13")]
    assert P.next_period(fs, P.Company(1, "Large accelerated filer", "0627"))[0] == dt.date(2026, 9, 26)


def test_an_8k_about_holders_rights_has_words():
    assert S.ITEMS["3.03"] == "Change to holders' rights"


def test_a_bonds_year_is_read_with_no_due_beside_it():
    assert DS._note_year("x:SeniorNotes2030Member", "2026-09-30") == 2030
    assert DS._note_year("x:SeniorNotes2026Member", "2026-09-30") is None        # may be the year it was sold
    assert DS._note_year("irm:VirginiaTermLoan2031Member", "2026-09-30") == 2031


def _amounts(**k):
    face = DS.AMOUNT_TAGS.index("DebtInstrumentFaceAmount")
    return {n: (face, v) for n, v in k.items()}


def test_a_revolvers_limit_is_not_debt():
    """HCA tags its $8bn limit as the revolver's face amount."""
    a = _amounts(RevolvingCreditFacilityMember=8_000_000.0, SeniorNotesDue2030Member=500_000.0)
    DS._not_owed([], "2026-09-30", a)
    assert list(a) == ["SeniorNotesDue2030Member"]


def test_a_bond_with_no_due_date_and_no_indenture_is_not_offered():
    """It stopped the whole Interpret page (Lamar, Sirius XM, United)."""
    cap = {"instruments": [{"id": "a", "name": "4% notes", "rate": 0.04, "principal": 1.0, "maturity_date": None},
                           {"id": "b", "name": "5% notes", "rate": 0.05, "principal": 1.0, "maturity_date": "2031-06-01"}]}
    assert [o.instrument["id"] for o in bonds.options({}, cap)] == ["b"]


def _so_far(last, now, assets_was, assets_now):
    return MB._year_so_far(types.SimpleNamespace(
        years=["2024-12-31", "2025-12-31"], ltm_end="2026-09-30",
        hist={"revenue": {MB._cols(["2024-12-31", "2025-12-31"])[-1]: last, MB.LTM: now},
              "assets": {MB._cols(["2024-12-31", "2025-12-31"])[-1]: assets_was, MB.LTM: assets_now}}))


def test_a_company_bought_last_year_starts_from_what_it_has_already_sold():
    """Sunoco with Parkland: 25.2bn in 2025, 51.6bn in the last twelve months, the same balance sheet."""
    assert abs(_so_far(25201, 51578, 28000, 29000) - 1.0467) < 0.001
    assert _so_far(25201, 51578, 28000, 80000) is None                          # the balance sheet jumped too


def test_the_models_own_total_is_used_when_a_line_is_missing():
    lines = {"total_current_assets": {"2025A": 100.0, "2026P": 100.0}}
    assert ML._printed(lines, "total_current_assets", "2025A", None) == 100.0    # Gap has no receivables line
    assert ML._printed(lines, "total_current_assets", "2025A", 60.0) == 100.0
    assert ML._printed(lines, "total_current_assets", "2026P", 60.0) == 60.0
    assert ML._printed({}, "total_current_assets", "2025A", 60.0) == 60.0


def test_a_reits_distributions_above_earnings_are_retained_earnings():
    """Iron Mountain and Uniti had no Z-score without them."""
    assert SS._role("us-gaap_AccumulatedDistributionsInExcessOfNetIncome", "Distributions in excess of earnings",
                    T.BS) == "retained_earnings"


def test_capex_rows_of_airlines_and_rental_companies():
    tag, label = (re.compile(p, re.I) for p in SS.CF_ROWS["capex"])
    assert tag.search("PaymentsForFlightEquipment") and tag.search("PaymentsToAcquireEquipmentOnLease")
    assert label.search("Rental equipment expenditures")
    sales, _ = SS.CF_ROWS["asset_sales"]
    assert not re.search(sales, "ProceedsFromSaleOfAvailableForSaleSecurities")


def _payouts(div, buy, program=None):
    from engine import notes
    years = [types.SimpleNamespace(key="2026P")]
    vals = {"dividends": div, "buybacks": buy, "free_cash_flow": 5.0}
    m = types.SimpleNamespace(projected=years, scenario_name="Base case", value=lambda k, p: vals[k])
    cap = types.SimpleNamespace(buybacks={"cumulative_program": program} if program else {})
    return notes.payout_note(m, cap, {}, {}).inputs["Summary"]


def test_dividends_are_not_called_buybacks():
    """Iron Mountain: $1.1bn of dividends a year, no buybacks, read "buybacks (no dividend is paid)"."""
    s = _payouts(1000.0, 0)
    assert "projected dividends of" in s and "no dividend" not in s and "n.a." not in s
    assert "no dividend is paid" in _payouts(0, 1000.0)
    assert "dividends and buybacks" in _payouts(10.0, 10.0)
    assert "no dividends or buybacks are projected" in _payouts(0, 0)


def test_a_reit_is_not_called_a_bank():
    from engine.zscore_industry import formula_for_sic
    assert "REIT" in formula_for_sic(6798)[1] and formula_for_sic(6798)[0] is None
    assert "bank" in formula_for_sic(6020)[1]


def test_many_small_maturities_are_said_so():
    from engine.refinancing import none_large
    notes_ = [types.SimpleNamespace(name=f"{y} notes", maturity_date=dt.date(y, 6, 1), principal=1000.0 + y, is_revolver=False)
              for y in range(2027, 2040)]
    s = none_large(types.SimpleNamespace(instruments=notes_, as_of=dt.date(2026, 9, 30), total_debt=30000.0))
    assert "2031 notes" in s and "10%" in s
    assert none_large(types.SimpleNamespace(instruments=[], as_of=dt.date(2026, 9, 30))).startswith("No large maturity")


def test_a_month_in_a_bonds_name_is_its_due_month():
    from engine.filing_terms import _due_date
    assert _due_date("7.88% Notes Payable Due June 2027", 2027) == "2027-06-30"
    assert _due_date("4.875% Senior Notes Due 2027", 2027) == "2027-12-31" and _due_date("Term loan", None) is None


def test_unread_covenants_are_not_called_closed():
    assert "not known until the indenture is read" in _payouts(10.0, 0)
