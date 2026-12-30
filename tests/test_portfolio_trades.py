"""Buying and selling in the app: the math, what every tab is built from, saving and discarding."""
import datetime as dt

import pytest
from streamlit.testing.v1 import AppTest

from engine import bond_math as bm
from engine import portfolio as P
from engine import portfolio_perf as F
from engine import portfolio_trades as T
from engine import saved_docs
from test_app import APP

D = dt.date
TODAY = D(2026, 12, 29)
A = P.Position("Acme", "ACME", "00000AAA1", "7% notes due 2031", 7.0, D(2031, 6, 1), 100000, 100.0, D(2026, 1, 5), rating="BB", industry="X")
A2 = P.Position("Acme", "ACME", "00000AAA1", "7% notes due 2031", 7.0, D(2031, 6, 1), 50000, 102.0, D(2026, 6, 1), rating="BB", industry="X")
B = P.Position("Beta", "BETA", "11111BBB2", "6% notes due 2030", 6.0, D(2030, 6, 1), 100000, 98.0, D(2026, 1, 5), rating="B", industry="Y")
PTS = [bm.PricePoint(d, p, c, None, "s") for c, rows in (("00000AAA1", (("2026-01-05", 100), ("2026-06-01", 102), ("2026-12-01", 104))),
                                                         ("11111BBB2", (("2026-01-05", 98), ("2026-12-01", 90)))) for d, p in rows]


def test_a_sell_takes_the_oldest_purchase_first():
    now, sold = T.apply([A, B, A2], [T.Trade("sell", TODAY, T.key_of(A), 120000, 104)])
    assert [(p.company, p.par) for p in now] == [("Beta", 100000), ("Acme", 30000)]
    assert [(p.par, p.sold_price, p.purchase_price) for p in sold] == [(100000, 104, 100.0), (20000, 104, 102.0)]
    assert [p.company for p in T.apply([A, B], [T.Trade("sell", TODAY, T.key_of(A), 9e9, 104)])[0]] == ["Beta"]
    assert A.par == 100000                                                              # the holdings themselves never change


def test_a_buy_is_its_own_line_and_the_same_buy_twice_is_one():
    more = T.Trade("buy", TODAY, T.key_of(A), 25000, 104)
    now, _ = T.apply([A, B], [more, more])
    assert [(p.company, p.par, p.purchase_price, p.purchase_date) for p in now] == [
        ("Acme", 100000, 100.0, A.purchase_date), ("Acme", 50000, 104, TODAY), ("Beta", 100000, 98.0, B.purchase_date)]
    new = T.Trade("buy", TODAY, "22222CCC", 10000, 99.5, "Gamma", P.Position("Gamma", "", "22222CCC3", "", 8.0, D(2032, 1, 1)))
    now, _ = T.apply([A], [new])
    assert now[1].par == 10000 and P.value(now, {pt.cusip[:8]: pt.price for pt in T.prices(PTS, [new])}, TODAY)[1].price == 99.5


def test_percent_and_amount_agree():
    value, per_100 = 1_000_000, 105.0
    par = T.par_for(10, per_100, value)
    assert par % 1000 == 0 and T.share(par, per_100, value) == pytest.approx(10, abs=0.05)
    now, _ = T.apply([A, B], [T.Trade("buy", TODAY, T.key_of(A), 50000, 104)])
    was = P.summary(P.value([A, B], P_NOW, TODAY)).market_value
    got = P.value(now, P_NOW, TODAY)
    per = 104 + T.accrued(7.0, A.maturity, TODAY)
    assert got[1].weight * 100 == pytest.approx(T.share(50000, per, was))                # the share said before is the weight shown after
    assert T.par_for(0, 100, 1) == T.par_for(100, 100, 1) == 0 and T.step(300) == 300


P_NOW = {"00000AAA": 104.0, "11111BBB": 90.0}


def test_past_returns_keep_what_was_sold_until_the_day_it_was_sold():
    before = F.growth_line([A, B], PTS, TODAY)
    now, sold = T.apply([A, B], [T.Trade("sell", TODAY, T.key_of(B), 100000, 90)])
    after = F.growth_line(now + sold, PTS, TODAY)
    assert after[-1][1] == pytest.approx(before[-1][1])                                    # selling today at today's price changes no past return
    assert F.growth_line(now, PTS, TODAY)[-1][1] != pytest.approx(before[-1][1], abs=0.5)    # dropping it would have
    day = D(2026, 9, 1)
    now, sold = T.apply([A, B], [T.Trade("sell", day, T.key_of(B), 100000, 98)])
    line = dict(F.growth_line(now + sold, PTS, TODAY))
    assert day in line and line[TODAY] > before[-1][1]                                   # out before it fell
    now, sold = T.apply([A], [T.Trade("sell", day, T.key_of(A), 100000, 103)])
    assert F.growth_line(sold, PTS, TODAY)[-1][0] == day                                 # nothing left: the line stops


def test_a_saved_portfolio_comes_back_the_same():
    held = P.Position(**{**A.__dict__, "price": 104.5, "credit": {"fccr": P.Figure(3.1, "sheet")}, "confirmed": D(2027, 2, 1)})
    moves = [T.Trade("sell", TODAY, T.key_of(B), 5000, 90, "Beta"), T.Trade("buy", TODAY, "k", 1000, 99, "G", P.Position("Gamma", coupon=8.0, maturity=D(2032, 1, 1)))]
    got = T.unpack(T.pack([held, B], PTS, moves, True, TODAY))
    assert got.trades == moves and got.example and got.day == "2026-12-29"
    assert got.positions[0].price is None and got.positions[0].credit == held.credit and got.positions[0].confirmed == held.confirmed
    assert got.points[-1] == bm.PricePoint("2026-12-29", 104.5, A.cusip, None, P.SHEET) and got.positions[1] == B
    assert T.file_of(" ../Fund: 2027? ") == "_Fund_ 2027_.json" and not T.file_of(" . ")


# ------------------------------------------------------------------------------------------------ on screen
ME = "me@example.com"


def _open(monkeypatch, tmp_path, who=ME, approved=ME):
    real = T.keys.secret
    monkeypatch.setattr(T.keys, "secret", lambda n: {"ALERT_OWNER": "", "PORTFOLIO_EMAILS": approved, "ALERT_EMAIL": "a@example.com",
                                                     "ALERT_PASSWORD": "x"}.get(n) if n.startswith(("ALERT", "PORTFOLIO")) else real(n))
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    monkeypatch.setenv("CREDIT_SAVED_DIR", str(tmp_path))
    few = b"\n".join(P.EXAMPLE_SHEET.read_bytes().splitlines()[:4]) + b"\n"                 # three bonds are enough here, and quicker
    monkeypatch.setattr(P, "example_sheet", lambda: few)
    import streamlit as st
    st.cache_data.clear()
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.session_state["pf_example"] = True
    if who:
        at.session_state["al_who"] = who
    at.run()
    assert not at.exception, at.exception
    return at


def _form(at, side):
    """The pop-up stays open in the app while it is filled in; the test tool runs the whole page each time, so it is opened again."""
    at.button(key="tr_change").click().run()
    at.session_state["tr_open"] = True
    at.button(key=f"tr_{side}").click().run()
    assert not at.exception, at.exception


def _value(at):
    return next(m.value for m in at.metric if m.label == "Market value")


def _bond(at, company):
    return next(k for k in at.session_state["pf_now_prices"] if company in _label(at, k))


def _label(at, key):
    return next(p.company for p in at.session_state["pf_positions"] if p.cusip.startswith(key))


def test_buy_sell_save_and_discard_on_screen(monkeypatch, tmp_path):
    at = _open(monkeypatch, tmp_path)
    was = _value(at)
    assert not {"tr_save", "tr_discard"} & {b.key for b in at.button}
    _form(at, "sell")
    assert at.number_input(key="tr_in_pct").label == "Percent of the position"
    xpo = _bond(at, "XPO")
    for pct, par in ((50.0, 50000.0), (100.0, 100000.0), (33.0, 33000.0)):
        at.session_state["tr_open"] = True
        at.number_input(key="tr_in_pct").set_value(pct).run()
        assert at.session_state["tr_in_par"] == par
    at.session_state["tr_open"] = True
    at.number_input(key="tr_in_par").set_value(25000.0).run()
    assert at.session_state["tr_in_pct"] == 25.0
    at.session_state["tr_open"] = True
    at.number_input(key="tr_in_pct").set_value(100.0).run()
    at.session_state["tr_open"] = True
    at.button(key="tr_go").click().run()
    assert not at.exception, at.exception
    page = lambda: "\n".join(str(m.value) for m in list(at.markdown) + list(at.caption))        # noqa: E731
    assert "1 unsaved change" in page() and _value(at) != was
    assert at.session_state["tr_new"][0].key == xpo and xpo not in at.session_state["pf_now_prices"]
    assert "Percent" not in [n.label for n in at.number_input if n.key == "tr_in_pct"]              # the pop-up closed
    at.button(key="tr_discard").click().run()
    assert _value(at) == was and "unsaved" not in page()

    _form(at, "buy")
    at.session_state["tr_open"] = True
    at.selectbox(key="tr_in_bond").set_value("A bond not in the portfolio").run()
    assert at.button(key="tr_go").disabled
    for kind, key, v in (("text_input", "tr_in_company", "Gamma"), ("text_input", "tr_in_cusip", "22222CCC3"), ("number_input", "tr_in_coupon", 8.0),
                         ("date_input", "tr_in_maturity", D(2032, 1, 1)), ("number_input", "tr_in_price", 99.5), ("number_input", "tr_in_pct", 10.0)):
        at.session_state["tr_open"] = True
        getattr(at, kind)(key=key).set_value(v).run()
        assert not at.exception, at.exception
    assert at.session_state["tr_in_par"] > 30000
    at.session_state["tr_open"] = True
    at.button(key="tr_go").click().run()
    assert not at.exception, at.exception
    assert "22222CCC" in at.session_state["pf_now_prices"] and "22222CCC3" in page()
    at.button(key="tr_save").click().run()
    assert not at.exception and at.text_input(key="tr_name") and at.button(key="tr_save_go")


def test_a_saved_portfolio_opens_from_the_left(monkeypatch, tmp_path):
    at = _open(monkeypatch, tmp_path)
    was = _value(at)
    _form(at, "sell")
    at.session_state["tr_open"] = True
    at.number_input(key="tr_in_pct").set_value(100.0).run()
    at.session_state["tr_open"] = True
    at.button(key="tr_go").click().run()
    changed = _value(at)
    at.sidebar.text_input(key="tr_name_left").set_value("Fund").run()
    at.sidebar.button(key="tr_save_left").click().run()
    assert not at.exception, at.exception
    assert at.sidebar.selectbox(key="saved_portfolio").value == "Fund" and _value(at) == changed
    assert not at.session_state["tr_new"] and any("Saved as Fund" in s.value for s in at.success)
    assert saved_docs.LocalStore(tmp_path).listing() == {}                                      # never listed as a company
    at.sidebar.selectbox(key="saved_portfolio").set_value("None").run()
    assert _value(at) == was                                                                    # the example, unchanged
    again = AppTest.from_file(APP, default_timeout=120)                                         # another visit
    again.session_state["function"] = "Monitor a Position"
    again.run()
    again.sidebar.selectbox(key="saved_portfolio").set_value("Fund").run()
    assert not again.exception and _value(again) == changed
    again.sidebar.selectbox(key="saved_portfolio").set_value("None").run()
    assert not again.exception and not again.metric


def test_selling_everything_can_be_undone(monkeypatch, tmp_path):
    at = _open(monkeypatch, tmp_path)
    at.session_state["tr_new"] = [T.Trade("sell", dt.date.today(), T.key_of(p), 1e9, 100, p.label) for p in at.session_state["pf_positions"]]
    at.run()
    assert not at.exception and any("Every bond is sold" in i.value for i in at.info)
    at.button(key="tr_discard").click().run()
    assert not at.exception and at.metric


def test_who_may_save_portfolios(monkeypatch):
    got = {"ALERT_OWNER": "Owner@x.org", "PORTFOLIO_EMAILS": "a@x.org; B@x.org,\nc@x.org nonsense"}
    monkeypatch.setattr(T.keys, "secret", lambda n: got.get(n, ""))
    assert T.approved() == {"owner@x.org", "a@x.org", "b@x.org", "c@x.org"} and T.may_save("OWNER@x.org")
    assert not T.may_save("") and not T.may_save("d@x.org") and not T.may_save("nonsense")
    got.clear()
    assert not T.approved() and not T.may_save("a@x.org") and not T.may_save("")


def _put(tmp_path):
    saved_docs.LocalStore(tmp_path).save(T.FOLDER, [(saved_docs.READINGS, "Real Fund.json", T.pack([A], PTS, [], False))])


@pytest.mark.parametrize("who, approved", [("", ME), ("other@example.com", ME), (ME, "")])
def test_anyone_can_open_a_saved_portfolio_but_not_save_one(monkeypatch, tmp_path, who, approved):
    _put(tmp_path)
    before = saved_docs.LocalStore(tmp_path).read(T.FOLDER, saved_docs.READINGS, "Real Fund.json")
    at = _open(monkeypatch, tmp_path, who, approved)                                            # the example: no code either
    at.sidebar.selectbox(key="saved_portfolio").set_value("Real Fund").run()
    assert not at.exception and list(at.session_state["pf_now_prices"]) == ["00000AAA"]
    assert any("Prices up to 2026-" in str(c.value) for c in at.sidebar.caption)
    at.session_state["tr_new"] = [T.Trade("sell", dt.date.today(), T.key_of(A), 1000, 100, "x")]     # trying a trade is free too
    at.run()
    at.button(key="tr_save").click().run()
    assert not at.exception and not [b for b in at.button if b.key in ("tr_save_go", "tr_save_left")]
    assert any("🔒" in str(c.value) for c in at.sidebar.caption)
    assert saved_docs.LocalStore(tmp_path).read(T.FOLDER, saved_docs.READINGS, "Real Fund.json") == before
    assert saved_docs.LocalStore(tmp_path).names(T.FOLDER, saved_docs.READINGS) == ["Real Fund.json"]


def test_the_code_unlocks_saving_and_signing_out_locks_it(monkeypatch, tmp_path):
    from engine import filing_alerts as FA
    mails = []
    monkeypatch.setattr(FA, "send", lambda to, subject, text, body="": mails.append((to, subject)))
    at = _open(monkeypatch, tmp_path, who="")
    at.sidebar.text_input(key="trs_email").set_value("Me@Example.com")
    at.sidebar.button(key="trs_ask").click().run()
    assert mails[0][0] == ME and "al_typed" not in {t.key for t in at.text_input}                  # asked once, where they are
    at.sidebar.text_input(key="trs_typed").set_value("12")
    at.sidebar.button(key="trs_confirm").click().run()
    assert any("not the code" in w.value for w in at.sidebar.warning) and "tr_save_left" not in {b.key for b in at.button}
    at.sidebar.text_input(key="trs_typed").set_value(mails[0][1][:6])
    at.sidebar.button(key="trs_confirm").click().run()
    at.sidebar.text_input(key="tr_name_left").set_value("Fund").run()
    at.sidebar.button(key="tr_save_left").click().run()
    assert not at.exception and saved_docs.LocalStore(tmp_path).names(T.FOLDER, saved_docs.READINGS) == ["Fund.json"]
    at.sidebar.button(key="trs_out").click().run()
    assert not at.exception and "tr_save_left" not in {b.key for b in at.button} and at.sidebar.text_input(key="trs_email")
    assert at.sidebar.selectbox(key="saved_portfolio").value == "Fund" and at.metric                    # still open to look at


def test_a_past_sale_changes_the_overall_return_on_screen(monkeypatch, tmp_path):
    at = _open(monkeypatch, tmp_path)
    page = lambda: "\n".join(str(m.value) for m in list(at.markdown) + list(at.caption))        # noqa: E731
    assert "Overall, since the first buy on 2026-01-14:" in page() and "on bonds sold" not in page()
    assert "3 bonds held in that time" in page() and "YTD" in at.radio(key="pf_returns_tf").options
    _form(at, "sell")
    day = dt.date.today() - dt.timedelta(days=60)
    at.session_state["tr_open"] = True
    at.date_input(key="tr_in_day").set_value(day).run()
    assert not at.exception and at.session_state["tr_in_price"]                                  # the price on that day
    at.session_state["tr_open"] = True
    at.number_input(key="tr_in_pct").set_value(100.0).run()
    at.session_state["tr_open"] = True
    at.button(key="tr_go").click().run()
    assert not at.exception, at.exception
    assert f"on {day}" in page() and "on bonds sold" in page() and "(1 sold since)" in page()
    assert [p.sold_date for p in at.session_state["pf_sold"]] == [day] and any("Bonds Sold (1)" in e.label for e in at.expander)
    at.session_state["pf_returns_tf"] = "Custom"
    at.session_state["pf_returns_from"] = day
    at.run()
    assert not at.exception and "2 bonds held in that time" in page()                              # sold before the stretch: not in it
