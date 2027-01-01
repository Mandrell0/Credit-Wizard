"""One refinancing rate: the model the app builds and the Refinancing section follow the same rule."""
import datetime as dt
from types import SimpleNamespace as NS

import pytest

from engine import debt_stack as DS, fred, model_fit as F, refi_market as RM
from engine.fund_prices import Found
from engine.rates import Rates
from engine.refinancing import choose, rate_options

TODAY = dt.date(2026, 12, 22)
BBB = ("2026-12-22", 6.21)
CURVE = {"1": .046, "2": .046, "3": .046, "5": .047, "7": .05, "10": .051}          # the same every day but the sale's


def _spread(now, then=None):
    return fred.Series("x", "x", "%", "Daily", {"2026-10-30": then or now, "2026-12-21": now})


def _look(rating="", price=None, typed=None, moved=1.0, calls=None):
    days = {"2025-08-28": {k: v - .01 for k, v in CURVE.items()}, "2026-10-30": CURVE, "2026-12-21": CURVE}
    oas = {"BBB": _spread(1.2), "BB": _spread(2.0 * moved, 2.0), "B": _spread(4.0), "CCC": _spread(13.0), "HY": _spread(3.6)}
    return RM.Market(TODAY, Rates(treasury=days, index={"BBB": {"2026-12-21": .0621}}), oas, price, rating, typed, calls or {})


def _stack(coupon, sold, secured=None):
    i = DS.Instrument("Notes", "8% Senior Notes", 500.0, coupon=coupon, due=2033, secured=secured)
    i.sold = sold
    return DS.Stack("2026-09-30", "", [i])


def _model(st, look=None):
    return dict(F._refi_rate(st, st.instruments, ("2026-12-22", 8.82), "B index", BBB, look), band="B", leverage=5.0)


def _at(price, due=dt.date(2033, 10, 31)):
    return lambda coupon, year: Found(price, dt.date(2026, 10, 31), due, "123456789", 4, price, price, "https://sec.gov/x")


def test_the_order_of_the_references():
    """Typed, then what its bond trades at, then a coupon of the last two years, the exact rating, an older coupon, the guess."""
    typed = {"yield": .0775, "worst": "2033-12-22", "secured": False}
    new, old = _stack(.055, "2025-08-28"), _stack(.08, "2022-01-10")
    keys = lambda st, look: _model(st, look)["refi_key"]
    assert keys(new, _look("BB-", _at(100.0), typed)) == "typed"
    assert keys(new, _look("BB-", _at(100.0))) == "market"
    assert keys(new, _look("BB-")) == "bond" and keys(old, _look("BB-")) == "rating"
    assert keys(old, _look()) == "bond" and keys(_stack(.04, "2021-03-01"), _look()) == "guess"


def test_what_its_own_bond_trades_at():
    """At par the yield is the coupon: 8% less the 7-year Treasury of that day, on today's 7-year Treasury."""
    d = _model(_stack(.08, "2022-01-10"), _look("BB", _at(100.0)))
    assert d["refi"] == pytest.approx(.08, abs=.0003) and "trades at" in F._refi_words(d)
    wider = _model(_stack(.08, "2022-01-10"), _look("BB", _at(100.0), moved=1.5))["refi"]
    assert wider == pytest.approx(.05 + .03 * 1.5, abs=.0005)                # the BB index's spread widened by half since


def test_a_bond_that_may_be_called_or_is_due_soon_is_not_used():
    st = _stack(.08, "2022-01-10")
    assert _model(st, _look("BB", _at(106.0)))["refi_key"] == "rating"
    called = _look("BB", _at(104.0), calls={(.08, 2033): "No call until October 15, 2029; then 104%, and par from October 2031."})
    got = _model(st, called)
    assert got["refi_key"] == "market" and got["refi"] < .08                 # its call dates are known: yield to worst
    st.instruments[0].due = 2028
    assert _model(st, _look("BB", _at(100.0, dt.date(2028, 10, 31))))["refi_key"] == "rating"


def test_a_coupon_moves_with_treasuries_since_it_was_sold():
    assert _model(_stack(.055, "2025-08-28"), _look())["refi"] == pytest.approx(.05 + .055 - CURVE["7"] + .01 - .0002, abs=.0006)


def test_every_notch_has_its_own_rate():
    rate = {r: _model(_stack(.08, "2022-01-10"), _look(r))["refi"] for r in ("BB+", "BB", "BB-", "B+")}
    assert rate["BB+"] < rate["BB"] < rate["BB-"] < rate["B+"] and rate["BB"] == pytest.approx(.07)


def test_a_typed_yield():
    typed = {"yield": .0725, "worst": "2031-12-22", "secured": False}        # 2.55% over the 5-year, on the 7-year
    d = _model(_stack(.055, "2025-08-28"), _look(typed=typed))
    assert d["refi"] == pytest.approx(.05 + .0725 - .047, abs=1e-4) and d["refi_bond"] is None and "typed" in F._refi_words(d)
    assert _model(_stack(.055, "2025-08-28"), _look(typed=dict(typed, worst="")))["refi"] == .0725


def test_secured_and_unsecured_debt_have_their_own_rates():
    st = _stack(.08, "2025-08-28", secured=False)
    st.instruments.append(DS.Instrument("S", "6% Senior Secured Notes", 400.0, coupon=.06, due=2033, secured=True, sold="2025-08-28"))
    st.instruments.append(DS.Instrument("T", "Term Loan B", 300.0, spread=.02, floating=True, due=2030))
    d = _model(st, _look())
    assert d["refi"] - d["refi_sec"] == pytest.approx(.02) and d["refi_loan"] == .02
    assert F._replaced_by(dict(d, instruments=st.instruments)) == ["Unsecured", "Secured", "Loan"]


def test_unsecured_debt_uses_a_secured_bond_only_without_a_rating():
    """Sabre's bonds are all secured: both kinds of debt start from the same bond, never from the rating guessed from leverage."""
    st = _stack(.09, "2022-01-10", secured=True)
    d = _model(st, _look("", _at(100.0)))
    assert d["refi_key"] == "market" and d["refi"] == d["refi_sec"]
    assert _model(st, _look("B", _at(100.0)))["refi_key"] == "rating"


def test_a_typed_yield_keeps_the_others_to_compare_with():
    look = _look("BB", _at(100.0), {"yield": .0725, "worst": "", "secured": True})
    d = _model(_stack(.08, "2022-01-10", secured=False), look)
    opts = RM.references(d["refi_bonds"], d["refi_newest"], look, True)
    assert [o.key for o in opts][:3] == ["typed", "market", "rating"] and d["refi_key"] == "market"


def test_references_far_apart_are_pointed_out():
    opts = _model_options(_look("B", _at(100.0)), .055)
    assert "more than a point" in RM.far_apart(opts) and RM.far_apart(opts[:1]) == ""


def _model_options(look, coupon):
    d = _model(_stack(coupon, "2022-01-10"), look)
    return RM.references(d["refi_bonds"], d["refi_newest"], look)


@pytest.mark.parametrize("coupon, sold", [(.055, "2025-08-28"), (.08, "2022-01-10"), (.04, "2021-03-01")])
@pytest.mark.parametrize("rating", ["", "BB-"])
@pytest.mark.parametrize("price", [None, _at(100.0)])
def test_both_sides_give_the_same_rate(cap, coupon, sold, rating, price):
    look = _look(rating, price)
    m = _model(_stack(coupon, sold), look)
    facts = dict(bonds=m["refi_bonds"], newest=m["refi_newest"], guess=m["refi_guess"], bbb=m["refi_bbb"])
    got = choose(rate_options(cap, look.rates, TODAY, rating=rating, model=facts, market=look, secured=False))[0]
    assert got == pytest.approx(m["refi"])


def test_a_loan_is_replaced_by_a_loan(cap):
    import copy
    c = copy.deepcopy(cap)
    loan = next(i for i in c.instruments if i.rate_type == "floating" and i.rate and not i.is_revolver)
    got = rate_options(c, None, TODAY, target=loan)
    assert got[0].key == "loan" and choose(got)[0] == loan.rate


def test_the_exported_model_replaces_each_kind_at_its_own_rate():
    """830mm of secured notes due 2028 and a 985mm loan due 2029: new secured notes, then a mix of those and a new loan."""
    import io
    import openpyxl
    from engine import model_values as mv
    from test_model_schedules import fitted
    f = fitted(builds=False)
    ins = f.debt["instruments"]
    loan, notes = ins[0], next(i for i in ins if i.due == 2028)
    notes.secured, notes.name, loan.due = True, "6.25% Senior Secured Notes Due 2028", 2029
    f.debt.update(refi=.08, refi_sec=.06, refi_loan=.02)
    raw = mv.calculate(F.workbook(f, schedules=True))
    ws = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)["Financial model input"]
    row = {}
    for r in range(1, ws.max_row + 1):
        row.setdefault(str(ws.cell(r, 3).value), r)
    at = lambda name, c: ws[f"{c}{row[name]}"].value                          # I is 2026, K 2028, L 2029, M 2030
    sofr = next(r for n, r in row.items() if n.startswith("SOFR"))
    assert at("Rate on the new debt", "K") == pytest.approx(.06)
    for c in "LM":
        new_loan = ws[f"{c}{sofr}"].value + .02
        assert at("Rate on the new debt", c) == pytest.approx((notes.amount * .06 + loan.amount * new_loan) / (notes.amount + loan.amount))
    assert at(loan.name, "M") == pytest.approx(ws[f"M{sofr}"].value + .02) and at(notes.name, "M") == pytest.approx(.06)
    assert not mv.unbalanced(raw)


def test_an_s_and_p_rating_rebuilds_the_model(monkeypatch, tmp_path):
    """The whole way: the model is built, an S&P rating is entered in the first tab, and both
    use its market yield."""
    import io
    import openpyxl
    from streamlit.testing.v1 import AppTest
    from test_app import APP, _offline_xpo, all_text
    _offline_xpo(tmp_path, monkeypatch)
    monkeypatch.setattr(F, "_no_debt_table", lambda *a: set())               # the list of bonds shows the rate itself

    def in_file(at, row="Refinancing yield"):
        ws = openpyxl.load_workbook(io.BytesIO(at.session_state["bond_built"][2]))["Financial model input"]
        return next((r[3] for r in ws.iter_rows(min_col=3, max_col=6, values_only=True)
                     if str(r[0]).startswith(row)), None)

    stack = _stack(.071, "2022-02-01", secured=True)                         # an old bond, secured as XPO's next maturity is
    stack.instruments[0].amount = 3.3e6
    monkeypatch.setattr(DS, "read", lambda *a, **k: stack)
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Interpret the Results"
    at.run()
    at.session_state["mx_built_as"] = (1166003, "XPO", None, False, "XPO, Inc.")
    at.run()
    at.checkbox(key="bm_use").check().run()
    assert not at.exception, at.exception
    rating = next(s for s in at.selectbox if str(s.key).startswith("sp_rating_"))
    rating.set_value("B").run()
    assert not at.exception, at.exception
    used = next(o for o in at.session_state["refi_options"] if o.rate and not o.check)
    assert used.key == "rating" and "B rating" in used.label
    assert in_file(at) == pytest.approx(used.rate, abs=0.0005)
    next(n for n in at.number_input if str(n.key).startswith("refi_y_")).set_value(9.25).run()       # a yield typed from Bloomberg
    assert not at.exception, at.exception
    assert at.session_state["refi_options"][0].key == "typed"
    assert in_file(at, "Refinancing yield on secured notes") == pytest.approx(.0925)
    assert in_file(at, "Refinancing yield on unsecured notes") == pytest.approx(used.rate, abs=0.0005)     # another kind of debt: its own rate
