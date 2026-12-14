"""FRED series: yearly growth, ranges, downturns, the saved copy, and FRED as the Treasury backup."""
import datetime as dt
import json

from engine import fred
from engine import rates


def monthly(sid, start_year, values, freq="Monthly"):
    obs, y, m = {}, start_year, 1
    for v in values:
        obs[f"{y}-{m:02d}-01"] = v
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return fred.Series(sid, "Test", "Index", freq, obs)


def test_growth_uses_full_years_only_and_the_latest_12_months():
    s = monthly("X", 2008, [100] * 12 + [90] * 12 + [99] * 6)       # 2010 has only six months
    assert s.annual() == {2008: 100, 2009: 90}
    assert abs(s.growth()[2009] - (-0.10)) < 1e-12 and 2010 not in s.growth()
    day, g = s.last12_growth()
    assert day == "2010-06-01" and abs(g - ((6 * 90 + 6 * 99) / 12 / ((6 * 100 + 6 * 90) / 12) - 1)) < 1e-12
    assert fred.downturn_falls(s) == {2009: s.growth()[2009]}


def test_percentile_counts_the_days_below():
    s = fred.Series("BAMLH0A1HYBB", obs={"2026-01-01": 2.0, "2026-01-02": 3.0, "2026-01-03": 4.0,
                                         "2026-01-04": 5.0})
    assert s.percentile(4.5, dt.date(2026, 1, 1)) == 75.0
    assert s.percentile(4.5, dt.date(2026, 1, 3)) == 50.0                  # only the days since then
    assert s.latest() == ("2026-01-04", 5.0)
    assert s.url == "https://fred.stlouisfed.org/series/BAMLH0A1HYBB"


def test_wage_series_by_industry():
    assert fred.wage_series("Transportation") == "CES4300000003"
    assert fred.wage_series("Chemicals") == fred.MANUFACTURING_WAGES          # a manufacturing group
    assert fred.wage_series(None) == fred.ALL_WAGES


def test_load_reads_the_saved_copy_offline(tmp_path):
    cache = tmp_path / "fred.json"
    cache.write_text(json.dumps({"SOFR": fred.Series("SOFR", "Secured Overnight Financing Rate", "%", "Daily",
                                                     {"2026-12-10": 4.15}, "2026-12-10").__dict__}))
    got = fred.load(["SOFR", "DGS10"], cache=cache, fetch=False)
    assert list(got) == ["SOFR"] and got["SOFR"].latest() == ("2026-12-10", 4.15)   # missing ones are left out
    assert "SOFR" in got["SOFR"].source() and "2026-12-10" in got["SOFR"].source()


def test_the_saved_copy_has_every_series_the_app_uses():
    saved = json.loads(fred.CACHE.read_text(encoding="utf-8"))
    need = list(fred.OAS.values()) + [fred.SOFR] + [s for s, _ in fred.DEMAND.values()] + \
        list(fred.WAGES.values()) + [fred.MANUFACTURING_WAGES, fred.ALL_WAGES]
    assert [s for s in need if s not in saved] == []


def test_treasury_falls_back_to_fred(tmp_path, monkeypatch):
    def down(year, timeout):
        raise OSError("treasury.gov did not answer")
    monkeypatch.setattr(rates, "_treasury_year", down)
    monkeypatch.setattr(rates, "_treasury_year_fred", lambda y, t: {f"{y}-12-10": {"10": 0.0493}})
    r = rates.load([2026], [], today=dt.date(2026, 12, 13), cache=tmp_path / "r.json", fetch=True)
    assert r.treasury == {"2026-12-10": {"10": 0.0493}} and r.offline == []


def test_oil_and_gas_has_prices_and_the_2015_16_downturn():
    assert [s for s, _ in fred.PRICES["Oil and gas"]] == ["DCOILWTICO", "DHHNGSP"]
    assert fred.downturn_years("Oil and gas") == (2009, 2015, 2016, 2020)
    assert fred.downturn_years("Transportation") == (2009, 2020)


def test_a_notch_spread_sits_between_its_two_letter_indices():
    days = {"2026-12-09": 0, "2026-12-10": 0}
    by = {g: fred.Series(sid, obs={d: v for d in days}) for (g, sid), v in
          zip(((g, fred.OAS[g]) for g in ("BBB", "BB", "B", "CCC")), (1.21, 2.27, 4.17, 13.81))}
    bb_plus = fred.notch_spread("BB+", by)
    assert bb_plus.between == ("BBB", "BB") and round(bb_plus.weight, 2) == 0.67
    assert round(bb_plus.series.latest()[1] * 100) == 184           # 1.21^(1/3) x 2.27^(2/3)
    assert "one notch from the BB index" in bb_plus.how
    assert fred.notch_spread("BB", by).series is by["BB"]           # the middle notch is its index
    assert round(fred.notch_spread("BB-", by).series.latest()[1] * 100) == 278
    assert fred.notch_spread("CCC+", by).series is by["CCC"] and fred.notch_spread("BBB+", by).series is by["BBB"]
    assert fred.notch_spread("A", by) is None
