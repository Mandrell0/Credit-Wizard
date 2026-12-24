"""Point by point: paper losses on hedges, customer costs, raised coupons and sale dates, read from tagged data."""
import pytest

from engine import debt_stack as DS, filing_items as FI

YEARS = ["2023-12-31", "2024-12-31", "2025-12-31"]
TAG = "UnrealizedGainLossOnDerivativesMarkToMarketEconomicHedgingActivities"


def _yr(y, v):
    return {(f"{y}-01-01", f"{y}-12-31"): v}


def test_hedge_losses_and_the_latest_twelve_months():
    annual = {TAG: {**_yr(2023, -2863e6), **_yr(2024, 206e6), **_yr(2025, -346e6)}}
    interim = {TAG: {("2026-01-01", "2026-09-30"): 100e6, ("2025-01-01", "2025-09-30"): -157e6}}
    got = FI.work_out(annual, interim, YEARS)
    assert got.hedge_loss["2023-12-31"] == 2863e3 and got.hedge_loss["2024-12-31"] == -206e3
    assert got.hedge_loss["LTM"] == pytest.approx(-(-346 + 100 + 157) * 1e3)
    assert "LTM" not in FI.work_out(annual, {"Other": {}}, YEARS).hedge_loss         # the 10-Q is silent: not guessed
    assert FI.work_out(annual, {}, YEARS).hedge_loss["LTM"] == 346e3                 # no newer 10-Q
    assert not FI.work_out({"UnrealizedGainLossOnInterestRateDerivatives": _yr(2025, 5e6)}, {}, YEARS).hedge_loss


def test_what_winning_customers_cost():
    annual = {FI.AMORT: {**_yr(2024, 332e6), **_yr(2025, 510e6)},
              "CapitalizedContractCostNet": {("", "2024-12-31"): 700e6, ("", "2025-12-31"): 1160e6}}
    got = FI.work_out(annual, {}, YEARS)
    assert got.contract_spent["2025-12-31"] == pytest.approx(970e3)                 # the asset's rise plus the charge


def test_company_wide_facts_only():
    x = ('<context id="a"><entity/><period><startDate>2025-01-01</startDate><endDate>2025-12-31</endDate></period></context>'
         '<context id="b"><entity><segment><explicitMember dimension="s">x</explicitMember></segment></entity><period>'
         '<startDate>2025-01-01</startDate><endDate>2025-12-31</endDate></period></context>'
         f'<nrg:{TAG} contextRef="a" unitRef="usd">-346000000</nrg:{TAG}><nrg:{TAG} contextRef="b">-9</nrg:{TAG}>')
    assert FI.plain_facts(x) == {TAG: {("2025-01-01", "2025-12-31"): -346e6}}


def _bond(name, amount, coupon, due):
    return DS.Instrument(name, name, amount, coupon=coupon, due=due)


def test_coupons_raised_to_their_limit():
    st = DS.Stack("2025-12-31", "", [_bond("5.375% Notes", 417e3, .05375, 2036), _bond("5.5% Notes", 658e3, .055, 2046),
                                     _bond("8.5% Notes", 1250e3, .085, 2028)])
    facts = [("SeniorNotesSubjectToInterestRateAdjustment", "2025-06-30", "", "1080000000")]
    DS._raised_coupons(st, facts, "the Company has reached the maximum provision under the affected bonds")
    assert [round(i.coupon, 5) for i in st.instruments] == [.07375, .075, .085]
    assert st.instruments[0].first_coupon == .05375 and "FINRA" in st.instruments[0].source
    st = DS.Stack("2025-12-31", "", [_bond("5.375% Notes", 417e3, .05375, 2036), _bond("5.5% Notes", 658e3, .055, 2046)])
    DS._raised_coupons(st, facts, "the rate may rise further")                      # no limit reached: left alone
    assert st.instruments[0].coupon == .05375 and st.stepped == 1080e3


@pytest.mark.parametrize("text, coupon, due, day", [
    ("In August 2025, Ball issued $750 million of 5.50% senior notes due in 2033.", .055, 2033, "2025-08-28"),
    ("The 6.125% Senior Notes were issued on August 20, 2025.", .06125, 2033, "2025-08-20"),
    ("On September 8, 2025, we entered into an indenture among Cliffs and the trustee, relating to the issuance of $850 "
     "million aggregate principal amount of our 7.625% 2034 Senior Notes, which were issued at par.", .07625, 2034,
     "2025-09-08")])
def test_when_a_bond_was_sold(text, coupon, due, day):
    st = DS.Stack("2025-12-31", "", [_bond("Senior Notes", 750e3, coupon, due)])
    DS._sale_dates(st, [], f"<us-gaap:DebtDisclosureTextBlock contextRef='a'>{text}</us-gaap:DebtDisclosureTextBlock>")
    assert st.instruments[0].sold == day
