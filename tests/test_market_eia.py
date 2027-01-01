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


def test_analysts_forecasts_saved_and_counted(tmp_path, monkeypatch):
    from engine import market
    raw = {"estimates": [{"date": "2027-12-31", "horizon": "fiscal year", "revenue_estimate_average": "9695785880.00",
                          "revenue_estimate_low": "9.5e9", "revenue_estimate_high": "9.9e9",
                          "revenue_estimate_analyst_count": "21.00", "eps_estimate_average": "6.87"},
                         {"date": "2027-03-31", "horizon": "next fiscal quarter", "revenue_estimate_average": "1"}]}
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "test")
    monkeypatch.setattr(market, "_ticker", lambda cik, timeout: "XPO")
    monkeypatch.setattr(market, "_get", lambda url, timeout: raw)
    cache, usage = tmp_path / "e.json", tmp_path / "u.json"
    fc, ticker, fetched, msg = market.load_estimates("1166003", cache=cache, usage=usage)
    assert fc == [] and "press the button" in msg                       # nothing saved, no request made
    fc, ticker, fetched, msg = market.load_estimates("1166003", fetch=True, cache=cache, usage=usage)
    assert ticker == "XPO" and msg == "" and len(fc) == 1                # the quarter is left out
    assert fc[0].year == 2027 and round(fc[0].revenue_mm) == 9696 and fc[0].analysts == 21
    assert market.uses_left(usage) == market.DAILY_LIMIT - 1
    fc2, *_ = market.load_estimates("1166003", cache=cache, usage=usage)  # the saved copy, no new request
    assert fc2 == fc and market.uses_left(usage) == market.DAILY_LIMIT - 1


def test_the_request_keeps_pythons_own_name_which_eia_accepts(monkeypatch, tmp_path):
    """EIA refuses a made-up program name ("Access Denied"); a good answer is used and saved."""
    import io
    import json
    asked = []

    def answer(req, timeout=None):
        asked.append(req)
        return io.BytesIO(json.dumps({"response": {"data": [{"seriesId": "WTIPUUS", "period": "2027", "value": "70.5", "unit": "$"}]}}).encode())
    monkeypatch.setattr(eia.urllib.request, "urlopen", answer)
    monkeypatch.setattr(eia.keys, "secret", lambda name: "test")
    o, msg = eia.load(today=dt.date(2027, 1, 1), cache=tmp_path / "eia.json", fetch=True)
    assert o.values == {"WTIPUUS": {2027: 70.5}} and not msg and (tmp_path / "eia.json").exists()
    assert isinstance(asked[0], str)                                         # a plain address: no header of ours
