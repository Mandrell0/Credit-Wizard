"""Share price x SEC shares (market value, loan-to-value) and EIA's energy forecasts: saved copies, missing keys."""
import datetime as dt
import json

from engine import eia, market


def test_market_value_and_loan_to_value_from_the_saved_copy(tmp_path):
    cache = tmp_path / "m.json"
    cache.write_text(json.dumps({"1166691": {"ticker": "XPO", "price": 150.0, "price_date": "2026-12-11",
                                             "shares": 118e6, "shares_date": "2026-10-24", "shares_form": "10-Q",
                                             "fetched": "2026-12-13"}}))
    mv, msg = market.load("0001166691", today=dt.date(2026, 12, 13), cache=cache, fetch=False)
    assert msg == "" and mv.ticker == "XPO" and abs(mv.value_mm - 17700.0) < 1e-6
    assert abs(market.loan_to_value(4200.0, mv) - 4200 / 21900) < 1e-12
    assert "10-Q cover page" in mv.source() and "2026-12-11" in mv.source()


def test_market_value_says_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(market.keys, "secret", lambda name: "")
    assert market.load(None, cache=tmp_path / "m.json", fetch=False)[0] is None
    mv, msg = market.load("123", cache=tmp_path / "m.json", fetch=True)
    assert mv is None and "ALPHAVANTAGE_API_KEY" in msg


def test_a_new_quote_is_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(market.keys, "secret", lambda name: "k")
    monkeypatch.setattr(market, "_ticker", lambda cik, t: "XPO")
    monkeypatch.setattr(market, "_quote", lambda tk, k, t: (151.5, "2026-12-11"))
    monkeypatch.setattr(market, "_shares", lambda cik, t: (118e6, "2026-10-24", "10-Q"))
    usage = tmp_path / "u.json"
    mv, msg = market.load("1166691", today=dt.date(2026, 12, 13), cache=tmp_path / "m.json", fetch=True,
                          usage=usage)
    assert msg == "" and mv.price == 151.5 and mv.fetched == "2026-12-13"
    assert json.loads((tmp_path / "m.json").read_text())["1166691"]["fetched"] == "2026-12-13"
    assert market.uses_left(usage) == market.DAILY_LIMIT - 1                     # each press counts once
    mv, _ = market.load("1166691", cache=tmp_path / "m.json", fetch=False, usage=usage)
    assert mv.price == 151.5 and market.uses_left(usage) == market.DAILY_LIMIT - 1   # the saved copy is free


def test_the_daily_limit_message_uses_up_the_count(tmp_path, monkeypatch):
    monkeypatch.setattr(market.keys, "secret", lambda name: "k")
    monkeypatch.setattr(market, "_ticker", lambda cik, t: "XPO")
    monkeypatch.setattr(market, "_get", lambda url, t: {"Information": "25 requests per day"})
    usage = tmp_path / "u.json"
    mv, msg = market.load("1166691", cache=tmp_path / "m.json", fetch=True, usage=usage)
    assert mv is None and "daily limit" in msg and market.uses_left(usage) == 0
    called = []
    monkeypatch.setattr(market, "_quote", lambda *a: called.append(1))
    market.load("1166691", cache=tmp_path / "m.json", fetch=True, usage=usage)
    assert called == []                                                         # none left: no request sent


def test_eia_outlook_from_the_saved_copy_and_without_a_key(tmp_path, monkeypatch):
    monkeypatch.setattr(eia.keys, "secret", lambda name: "")
    o, msg = eia.load(cache=tmp_path / "none.json", fetch=True)
    assert o is None and "EIA_API_KEY" in msg
    cache = tmp_path / "e.json"
    cache.write_text(json.dumps({"values": {"WTIPUUS": {"2026": 87.0, "2027": 78.85}}, "units":
                                 {"WTIPUUS": "dollars per barrel"}, "fetched": "2026-12-13"}))
    o, msg = eia.load(today=dt.date(2026, 12, 13), cache=cache, fetch=False)
    assert o.values["WTIPUUS"][2027] == 78.85 and o.forecast_years(dt.date(2026, 12, 13)) == [2026, 2027]
