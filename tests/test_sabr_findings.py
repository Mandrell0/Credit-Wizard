"""Sabre (December 2026): debt from a newer 10-Q, loan margins without their small print, due years from the schedule."""
from engine import debt_stack as ds


def _x(facts):
    out = []
    for n, (tag, end, mem, val) in enumerate(facts):
        dims = "".join(f'<m dimension="d">x:{m}</m>' for m in mem)
        out.append(f'<context id="c{n}">{dims}<instant>{end}</instant></context><g:{tag} contextRef="c{n}">{val}</g:{tag}>')
    return "".join(out)


END, SPREAD, LOAN = "2025-12-31", "DebtInstrumentBasisSpreadOnVariableRate1", "A2025TermLoanB1Member"
SOFR = "SecuredOvernightFinancingRateSofrMember"


def test_adjustments_and_floors_are_not_margins_and_the_schedule_dates_the_loans():
    s = ds.parse(_x([("LongTermDebt", END, [LOAN], 100e6), (SPREAD, END, [LOAN, SOFR], 0.0625),
                     (SPREAD, "2024-03-29", [LOAN, "SecuredOvernightFinancingRateSOFRAdjustmentMember"], 0.001),
                     (ds.SCHEDULE[0], END, [], 1e6), (ds.SCHEDULE[3], END, [], 99e6)]), END)
    assert [(i.spread, i.due) for i in s.instruments] == [(0.0625, 2029)]


def test_a_margin_tagged_without_naming_sofr_is_read():
    s = ds.parse(_x([("LongTermDebt", END, [LOAN], 100e6), (SPREAD, END, [LOAN], 0.06)]), END)
    assert s.instruments[0].spread == 0.06 and s.instruments[0].due is None


# ------------------------------------------------------------------ slides, report, refinancing, recovery

def test_net_cash_only_with_more_cash_than_debt():
    from engine import deck_premake as dp
    assert dp._lev(-5.0, 100.0) == dp._lev(-5.0, -10.0) == "net cash"
    assert dp._lev(3946.0, -64.0) == "n.m." and dp._lev(300.0, 100.0) == "3.0x" and dp._times(-11.8) == "n.m."
    assert dp._cov(-1.2) == "-1.2x"


def test_an_exchangeable_note_and_its_company_are_read_from_the_cover():
    from engine import deck_report as dr
    m = dr._BOND.search("Sabre Corp\n7.32% Senior Exchangeable Notes due 2026")
    assert m or dr._BOND.search("Sabre Corp 7.32% Senior Exchangeable Notes due 2026")
    assert dr._names_a_company("Sabre Corp") and dr._names_a_company("1-800 Contacts") is False
    assert not dr._names_a_company("$1,000mm") and not dr._names_a_company("Next large maturity:")


def test_the_newest_secured_borrowing_sets_the_refinancing_rate(cap):
    import dataclasses
    import datetime as dt
    from engine import refinancing as rf
    loan = next(i for i in cap.instruments if i.rate_type == "floating" and i.secured and i.rate)
    mk = lambda **k: dataclasses.replace(loan, is_latest_secured_borrowing=False, issue_date=None, is_revolver=False, **k)  # noqa: E731
    old, new = mk(name="2024 Term Loan B1", rate=0.097), mk(name="2025 Term Loan B1", rate=0.0995)
    target = rf.next_large_maturity(cap)
    c = dataclasses.replace(cap, instruments=[old, new, target])
    assert rf._newest_secured(c, target) is new
    bond = dataclasses.replace(mk(name="9.875% Senior Secured Notes", rate=0.09875), rate_type="fixed",
                               issue_date=dt.date(2026, 9, 28))
    c = dataclasses.replace(c, instruments=[old, new, bond, target])
    assert rf._newest_secured(c, target) is bond
    assert abs(rf.refinancing_estimate(c, target=target).estimate - 0.09875) < 1e-9


def test_a_restated_year_starts_the_growth_rate():
    from types import SimpleNamespace as N
    from engine import model_build as mb

    def row(y, filed, val):
        return {"start": f"{y}-01-01", "end": f"{y}-12-31", "filed": filed, "val": val, "form": "10-K"}
    rows = [row(2022, "2023-02-01", 2537), row(2023, "2024-02-01", 2908), row(2023, "2026-02-01", 2642),
            row(2024, "2025-02-01", 3030), row(2024, "2026-02-01", 2745), row(2025, "2026-02-01", 2771)]

    class Facts:
        _f = {"Revenues": rows}

        def annual(self, tags, end):
            x = max((r for r in rows if r["end"] == end), key=lambda r: r["filed"])
            return N(value=float(x["val"]), tag="Revenues", start=x["start"], end=end)
    assert mb._restated_from(Facts(), [f"{y}-12-31" for y in (2022, 2023, 2024, 2025)]) == 1


def test_trucking_names_leave_another_companys_slides():
    from engine import deck_full as df
    assert df._label("Cargo claims ratio", "1", "Sabre Corp") == "[industry KPI]"
    assert df._label("OR guide", "1", "Sabre Corp") == "Margin guide"
    assert df._label("Cargo claims ratio", "1", "XPO, Inc.") == "Cargo claims ratio"
    assert df._label("Tonnage per day", "1", "Saia, Inc.") == "Tonnage per day"
    assert df._label("E&P debt / PD reserves", "2", "Sabre Corp") == "[industry KPI]"
    assert df._label("E&P debt / PD reserves", "2", "Permian Resources") == "E&P debt / PD reserves"
    assert df._label("Capex guide", "1", "Sabre Corp") == "Capex guide"


def test_every_maturity_before_our_bond_is_counted_in_the_list():
    import datetime as dt
    from types import SimpleNamespace as N
    from engine import commentary as cm
    ys = [N(year=2026 + n, maturing=1000.0 * (n + 1), liquidity=9e5, cash=9e5, coverage=9.0) for n in range(5)]
    text = " ".join(cm.liquidity(N(liquidity=ys, payout_rows=[]), N(bond_maturity=dt.date(2032, 1, 1))))
    assert "in 2028 and" in text and "in 2 later years" in text


def _figs(*slides):
    from engine import deck_report as dr
    from types import SimpleNamespace as N
    return dr.figures_of(N(slides=lambda: [(n, "Credit metrics", s) for n, s in enumerate(slides, 1)]))[0]


def test_a_sentence_on_a_slide_is_not_a_row_of_figures():
    head = "x | 2025A | 2026P | 2027P\n"
    assert _figs(head + "Net leverage | 9.0x | 8.4x | 8.1x") == {
        "net_leverage": {"Base case": {"2025A": 9.0, "2026P": 8.4, "2027P": 8.1}}}
    assert _figs("Metric 2025A 2026P 2027P\nFCCR 1.1x 1.2x 1.3x")["fccr"]["Base case"]["2027P"] == 1.3
    for text in ("Net leverage rises from 4.15x (2023A) to 7.99x (2032P)", "FCCR 1.50x / 1.25x", "FCCR hurdles 1.50x 1.25x",
                 "Our FCCR's low is 0.91x (2026P) in the Base and 0.73x (2027P) in the Downside",
                 "Net leverage: 9.0x, 8.4x and 8.1x"):
        assert _figs(head + text) == {}, text
    assert "default_chance" not in _figs("E&P debt / PD reserves | 5%") and _figs("PD 4.2%")["default_chance"] == "4.2%"
    # years named in a sentence head no table
    assert _figs("2025A was weaker than 2026P\nFCCR 1.5x 1.2x") == {}


def test_a_first_year_below_what_is_already_earned_is_flagged():
    from types import SimpleNamespace as N
    from engine import model_build as mb
    b = N(ytd=("2026-09-30", 448000.0), last_year=2025)
    text = mb.first_year_warning(b, 410000.0)
    assert "410mm" in text and "448mm" in text and "2026" in text
    assert mb.first_year_warning(b, 492000.0) == mb.first_year_warning(b, None) == ""
    assert mb.first_year_warning(N(ytd=None, last_year=2025), 1.0) == ""


def test_a_loans_own_margin_beats_its_rate_today_and_letters_of_credit_are_not_debt(monkeypatch):
    from engine import debt_stack as ds
    end, tlb, loc = "2026-09-30", "x:A2026TermLoanBFacilityMember", "x:UncommittedSecuredLetterOfCreditFacilityMember"
    facts = [("LongTermDebt", end, [tlb], "285000000"), ("DebtInstrumentInterestRateStatedPercentage", end, [tlb], "0.0519"),
             ("DebtInstrumentBasisSpreadOnVariableRate1", "2026-05-31",
              [tlb, "us-gaap:SecuredOvernightFinancingRateSofrMember"], "0.0150"),
             ("DebtInstrumentFaceAmount", end, [loc], "131000000")]
    monkeypatch.setattr(ds, "_facts", lambda x: facts)
    got = ds.parse("", end).instruments
    assert [(i.amount, i.floating, i.spread, i.coupon) for i in got] == [(285000.0, True, 0.015, None)]
