"""One refinancing rate: the model the app builds and the Refinancing section follow the same rule."""
import datetime as dt
from types import SimpleNamespace as NS

import pytest

from engine import debt_stack as DS, model_fit as F
from engine.rates import Rates
from engine.refinancing import choose, rate_options, rate_rule

BBB = ("2026-12-22", 6.21)


@pytest.mark.parametrize("own, recent, rated, bbb, want", [
    (.055, True, .0696, .0621, "bond"),          # Ball: sold August 2025, so its coupon counts though it is low
    (.07125, False, .061, .0621, "rating"),      # XPO: sold in 2023, and the S&P rating is known
    (.0825, False, None, .0621, "bond"),         # no rating: an older bond is the best there is
    (.04, False, None, .0621, ""),               # Charles River: 2021's 4% says nothing about today
    (None, False, .0696, .0621, "rating"), (None, False, None, None, "")])
def test_the_rule(own, recent, rated, bbb, want):
    assert rate_rule(own, recent, rated, bbb) == want


def _stack(coupon, sold):
    i = DS.Instrument("Notes", "8% Senior Notes", 500.0, coupon=coupon, due=2033)
    i.sold = sold
    return DS.Stack("2026-09-30", "", [i])


def _model(st, given=None):
    return dict(F._refi_rate(st, st.instruments, ("2026-12-22", 8.82), "B index", BBB, given), band="B", leverage=5.0)


def test_a_typed_rate_goes_into_the_model():
    st = _stack(.055, "2025-08-28")
    assert _model(st)["refi"] == .055
    typed = _model(st, dict(rate=.0775, words="your own rate", typed=True))
    assert typed["refi"] == .0775 and typed["refi_bond"] is None and "your own rate" in F._refi_words(typed)
    rated = dict(rate=.0696, words="today's market yield for a BB rating", typed=False)
    assert _model(st, rated)["refi"] == .055                                 # sold lately: its own bond first
    assert _model(_stack(.08, "2022-01-10"), rated)["refi"] == .0696         # an old one: the actual rating


@pytest.mark.parametrize("coupon, sold", [(.055, "2025-08-28"), (.08, "2022-01-10"), (.04, "2021-03-01")])
@pytest.mark.parametrize("rating", ["", "BB-"])
def test_both_sides_give_the_same_rate(cap, coupon, sold, rating):
    rates = Rates(treasury={}, index={"BB": {"2026-12-21": .0696}, "BBB": {"2026-12-21": .0621}})
    given = dict(rate=.0696, words="x", typed=False) if rating else None
    m = _model(_stack(coupon, sold), given)
    facts = dict(rate=m["refi"], bond=dict(name="n", rate=coupon, recent=m["refi_recent"],
                                           sold=dt.date.fromisoformat(sold)), guess=(m["refi_market"], "B", "2026-12-22"))
    got = choose(rate_options(cap, rates, dt.date(2026, 12, 22), rating=rating, model=facts))[0]
    assert got == pytest.approx(m["refi"])


def test_a_rate_typed_in_the_section_rebuilds_the_model(monkeypatch, tmp_path):
    """The whole way: the model is built, a rate is typed under Refinancing, and the model now uses it."""
    import io
    import openpyxl
    from streamlit.testing.v1 import AppTest
    from test_app import APP, _offline_xpo, all_text
    _offline_xpo(tmp_path, monkeypatch)

    def in_file(at):
        ws = openpyxl.load_workbook(io.BytesIO(at.session_state["bond_built"][2]))["Financial model input"]
        return next((r[3] for r in ws.iter_rows(min_col=3, max_col=6, values_only=True)
                     if str(r[0]).startswith("Refinancing yield")), None)

    stack = _stack(.071, "2026-02-01")
    stack.instruments[0].amount = 3.3e6
    monkeypatch.setattr(DS, "read", lambda *a, **k: stack)
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Interpret the Results"
    at.run()
    at.text_input(key="bm_query").set_value("XPO").run()
    at.button(key="bm_build").click().run()
    assert not at.exception, at.exception
    assert in_file(at) == pytest.approx(.071) and "Rate in the built model" in all_text(at)
    assert "The same rate" in all_text(at)
    at.number_input(key="refi_own").set_value(9.5).run()
    assert not at.exception, at.exception
    assert in_file(at) == pytest.approx(.095) and at.session_state["bond_built_refi"]["rate"] == pytest.approx(.095)
    assert "The same rate" in all_text(at)
    at.number_input(key="refi_own").set_value(None).run()                    # cleared: its own bond again
    assert in_file(at) == pytest.approx(.071)
