"""The allocation targets (Milestone 21, steps 2 to 4): scores, arithmetic, research checks and the screen. Made-up numbers, no network."""
import datetime as dt
import itertools
import json

import pytest

from engine import allocation as A, industry_read as I, industry_spread as X, market_read as M, market_research as W
from engine.fred import Series
from test_allocation import open_portfolio, page

ON = dt.date(2026, 12, 31)


def line(sid, start, end, now=None, first=2000):
    """A monthly series moving in a straight line, with its own last value when given."""
    days = [f"{y}-{m:02d}-15" for y in range(first, 2027) for m in range(1, 13)]
    obs = {d: start + (end - start) * i / (len(days) - 1) for i, d in enumerate(days)}
    if now is not None:
        obs[days[-1]] = now
    return Series(sid, obs=obs, fetched="2026-12-31")


def sig(n, group="Economy", checked=True):
    return M.Signal("k", group, "n", 0.0, n, "h", "i", checked=checked)


CALM = {"BAMLH0A0HYM2": 4, "BAMLC0A4CBBB": 1.5, "BAMLH0A1HYBB": 2.6, "BAMLH0A2HYB": 5, "BAMLH0A3HYC": 7, "BAMLC0A4CBBBEY": 5.5, "BAMLH0A1HYBBEY": 6.5,
        "BAMLH0A2HYBEY": 8, "BAA10Y": 2, "DGS3MO": 3, "DGS5": 3.5, "T10Y3M": 1.5, "DFF": 3, "SAHMREALTIME": 0.0, "UNRATE": 4, "ICSA": 200000,
        "DRTSCILM": 0, "NFCI": -.55, "VIXCLS": 14, "DRBLACBS": 1}


def calm():
    d = {k: line(k, v, v) for k, v in CALM.items()}
    return {**d, **{k: line(k, 50, 100) for k in ("PCEPILFE", "GDPC1", "CP")}}


def crisis():
    d = calm()
    for sid, v in {"SAHMREALTIME": 2.0, "DRTSCILM": 70, "NFCI": 2.5, "BAMLH0A3HYC": 25, "DRBLACBS": 3, "GDPC1": 80, "CP": 60, "BAA10Y": 6,
                   "BAMLH0A0HYM2": 15, "DFF": 0.1}.items():
        d[sid] = line(sid, CALM.get(sid, 50), CALM.get(sid, 100), v)
    return d


def test_targets_add_to_100_and_never_pass_a_maximum_whatever_the_scores():
    groups = (M.PAY, M.ECONOMY, M.STRESS, M.RATES)
    for scores in itertools.product((-2, 0, 2), repeat=4):
        market = [sig(n, g) for n, g in zip(scores, groups)]
        mix = M.mix_target(market)
        assert sum(mix.values()) == 100 and all(0 <= v <= A.MIX_MAX[k] * 100 for k, v in mix.items())
        assert abs(mix[A.BONDS] - M.MIX_START[A.BONDS]) <= M.TILT
        for b, bb in itertools.product((-2, 0, 2), repeat=2):
            t = M.tranche_target(market, [sig(b, M.STEP_B), sig(bb, M.STEP_BB)])
            assert sum(t.values()) == 100 and all(0 <= v <= A.TRANCHE_MAX[k] * 100 for k, v in t.items()), t
    for scores in itertools.product((-2, 0, 1, 2), repeat=5):
        t = I.target({i: [sig(n)] for i, n in zip(A.INDUSTRIES, scores)})
        assert sum(t.values()) == 100 and max(t.values()) <= A.INDUSTRY_MAX * 100 and min(t.values()) >= 0


def test_with_no_news_the_targets_are_the_starting_points():
    assert M.mix_target([]) == M.MIX_START and M.tranche_target([], []) == M.TRANCHE_START
    assert set(I.target({}).values()) == {20}


def test_a_crisis_makes_the_targets_careful_although_bonds_are_cheap():
    good, bad = M.market(calm(), ON), M.market(crisis(), ON)
    assert {s.key: s.score for s in bad}["baa"] == 2                     # cheap
    assert M.mix_target(bad)[A.BONDS] <= 63 < 70 <= M.mix_target(good)[A.BONDS]
    assert M.tranche_target(bad, M.tranches(crisis(), ON))["B"] < M.tranche_target(good, M.tranches(calm(), ON))["B"]


def test_the_same_numbers_always_give_the_same_target():
    assert M.mix_target(M.market(crisis(), ON)) == M.mix_target(M.market(crisis(), ON))


def test_a_missing_series_is_left_out_not_taken_as_zero():
    d = calm()
    del d["SAHMREALTIME"], d["BAMLH0A2HYB"]
    assert "sahm" not in {s.key for s in M.market(d, ON)} and "b_over_bb" not in {s.key for s in M.tranches(d, ON)}


def test_nothing_after_the_day_is_used():
    s = Series("X", obs={"2026-01-01": 1.0, "2027-01-01": 9.0})
    assert M.At(s, ON).now() == ("2026-01-01", 1.0)


def test_growth_reaches_back_a_full_year_or_says_nothing():
    s = Series("X", obs={"2025-12-01": 100.0, "2026-12-01": 110.0})
    assert M.At(s, ON).growth() == pytest.approx(10.0) and M.At(Series("X", obs={"2026-12-01": 1.0}), ON).growth() is None


def test_what_is_left_after_defaults():
    net = M.after_losses(calm(), ON)
    assert net["B"][1] == pytest.approx(5 - 3.16 * .6) and net["BB"][1] == pytest.approx(2.6 - .67 * .6)


def test_loading_keeps_the_saved_copy_when_fred_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(M.time, "sleep", lambda s: None)
    cache = tmp_path / "c.json"
    ok = lambda sid: json.dumps({"observations": [{"date": "2026-12-30", "value": "4.5"}, {"date": "2026-12-31", "value": "."}]})
    assert M.load(["A", "B"], ON, cache, ok, pause=0)["A"].obs == {"2026-12-30": 4.5}

    def refuse(sid):
        raise OSError("429")
    later = M.load(["A", "NEW"], ON + dt.timedelta(days=1), cache, refuse, pause=0)
    assert later["A"].obs == {"2026-12-30": 4.5} and "NEW" not in later


# ------------------------------------------------------------------------------------------------ research
def item(**k):
    return {"subject": "US high yield", "topic": "default_rate", "happening": "Defaults are 5.3%.", "impact": "More losses.", "effect": "worse", "value": 5.3,
            "quote": "the default rate rose to 5.3% in the year to November", "title": "T", "url": "https://x.org/a", "published": "2026-12-10", **k}


def checked(text, **k):
    return W.check(W.read("market", json.dumps({"items": [item(**k)]})), lambda u: text, ON)[0]


PAGE = "Report. The default rate rose to 5.3% in the year to November, said the agency."


def test_only_a_quote_on_its_page_counts():
    assert checked(PAGE).found
    assert checked("Nothing here.").why == "the quote is not on the page"
    assert checked(PAGE, value=7.1).why == "the number is not in the quote"
    assert "too old" in checked(PAGE, published="2024-01-01").why and "no date" in checked(PAGE, published="").why
    assert checked(PAGE, quote="5.3%").why == "the quote is missing or too short"


def test_a_page_that_does_not_open_counts_for_nothing():
    def closed(u):
        raise OSError("403")
    i = W.check(W.read("market", json.dumps({"items": [item()]})), closed, ON)
    assert not i[0].found and M.average(W.signals("market", i)["US high yield"]) is None


def test_a_default_rate_is_scored_by_its_number_not_by_the_ai():
    i = checked(PAGE, effect="better")
    assert W.signals("market", [i])["US high yield"][0].score == -1


def test_good_news_for_bbb_argues_against_stepping_down_to_bb():
    i = W.read("tranches", json.dumps({"items": [item(subject="BBB", topic="rating_changes", effect="better", value=None)]}))
    i[0].found = True
    s = W.signals("tranches", i)["BBB"][0]
    assert s.score == -1 and s.group == M.RESEARCH_BB


@pytest.mark.parametrize("url", ["http://example.com/", "https://127.0.0.1/", "https://localhost/", "https://169.254.169.254/latest", "https://10.1.2.3/",
                                 "https://[::1]/", "file:///etc/passwd", "https://user:pw@example.com/", "https://example.com:8080/"])
def test_the_app_never_opens_a_private_address(url):
    with pytest.raises(ValueError):
        W.page(url)


@pytest.mark.parametrize("reply", ["", "hello", '{"items": []}', '{"items": [{"subject": "US high yield", "topic": "gossip", "happening": "x"}]}'])
def test_a_reply_it_cannot_use_is_refused(reply):
    with pytest.raises(W.ReplyError):
        W.read("market", reply)


def test_the_file_names_every_subject_and_topic():
    for kind in W.TOPICS:
        text = W.research_file(kind, ["a fact"], ON)
        assert all(t in text for t in W.TOPICS[kind]) and all(s in text for s in W.SUBJECTS[kind]) and "a fact" in text
        with pytest.raises(W.ReplyError):
            W.read(kind, text)                                            # the file itself pasted back


# ------------------------------------------------------------------------------------------------ industries
def test_activity_is_scored_against_its_own_history_and_its_own_good_direction():
    d = {"RRSFS": line("RRSFS", 100, 200), "DRCCLACBS": line("DRCCLACBS", 2, 2, 9.0), "UMCSENT": line("UMCSENT", 90, 90, 40.0)}
    s = {x.key: x for x in I.activity(d, ON)["Consumer"]}
    assert s["DRCCLACBS"].score == -2 and s["UMCSENT"].score == -2         # many late payments and low confidence are both bad


def frames(tag, period):
    """40 oil companies: debt 1,000, EBITDA 250 (4x), interest 50 (5x); a third cut their debt."""
    ids = CIKS[:40]
    if tag == "LongTermDebt":
        return {c: 1e9 * (0.9 if period == "CY2026Q3I" and n % 3 == 0 else 1) for n, c in enumerate(ids)}
    return {"OperatingIncomeLoss": dict.fromkeys(ids, 150e6), "DepreciationDepletionAndAmortization": dict.fromkeys(ids, 100e6),
            "InterestPaidNet": dict.fromkeys(ids, 50e6), "NetCashProvidedByUsedInOperatingActivities": dict.fromkeys(ids, 180e6),
            "PaymentsToAcquirePropertyPlantAndEquipment": dict.fromkeys(ids, 80e6)}.get(tag, {})


CIKS = [str(int(k)) for k, v in json.loads(I.CIK_SIC.read_text(encoding="utf-8")).items() if str(v.get("sic")).startswith("13")]


def test_an_industrys_debts_are_the_middle_companys():
    b = I.companies(2025, "CY2026Q3I", "CY2025Q3I", frames)
    assert set(b) == {"Energy"} and b["Energy"].n == 40
    e = b["Energy"]
    assert (e.leverage, e.coverage, e.weak, e.free_cash) == (4.0, 5.0, 0.0, pytest.approx(0.1)) and e.cutting == pytest.approx(14 / 40)
    assert {s.key for s in I.debt_signals(b, 2025)["Energy"]} == {"coverage", "weak", "cutting", "free_cash"}


def without(*gone, **more):
    return lambda tag, period: more.get(tag, {}) if tag in more else {} if tag in gone else frames(tag, period)


def test_spending_that_is_not_reported_is_not_taken_as_zero():
    e = I.companies(2025, "CY2026Q3I", "CY2025Q3I", without("PaymentsToAcquirePropertyPlantAndEquipment"))["Energy"]
    assert e.free_cash is None and "free_cash" not in {s.key for s in I.debt_signals({"Energy": e}, 2025)["Energy"]}


def test_money_spent_on_wells_counts_as_spending():
    wells = without(PaymentsToAcquirePropertyPlantAndEquipment=dict.fromkeys(CIKS[:40], 5e6), PaymentsToExploreAndDevelopOilAndGasProperties=dict.fromkeys(CIKS[:40], 140e6),
                    PaymentsToAcquireOtherPropertyPlantAndEquipment=dict.fromkeys(CIKS[:40], 10e6))
    assert I.companies(2025, "CY2026Q3I", "CY2025Q3I", wells)["Energy"].free_cash == pytest.approx(0.03)


def test_depreciation_in_two_parts_is_added_up():
    parts = without("DepreciationDepletionAndAmortization", Depreciation=dict.fromkeys(CIKS[:40], 80e6), AmortizationOfIntangibleAssets=dict.fromkeys(CIKS[:40], 20e6))
    assert I.companies(2025, "CY2026Q3I", "CY2025Q3I", parts)["Energy"].leverage == 4.0


@pytest.mark.parametrize("name, sic, industry", [("WILLIAMS COMPANIES, INC.", "4922", "Energy"), ("Baker Hughes Co", "3533", "Energy"), ("Cheniere Energy, Inc.", "4924", "Energy"),
                                                 ("ATMOS ENERGY CORP", "4924", None), ("Carnival Corp Ltd.", "4400", "Consumer"), ("KIRBY CORP", "4400", "Industrials")])
def test_companies_the_sec_files_elsewhere(name, sic, industry):
    assert I.industry_of({"name": name, "sic": sic}) == industry


def test_past_defaults_lower_energy_and_raise_nobody():
    s = I.default_signals()
    assert list(s) == ["Energy"] and s["Energy"][0].score == -1
    even = {i: [sig(0)] for i in A.INDUSTRIES}
    after = I.target({i: even[i] + s.get(i, []) for i in even})
    assert after["Energy"] < 20 and M.average(even["TMT"] + s.get("TMT", [])) == 0


def test_the_periods_are_ones_companies_have_reported():
    assert I.periods(dt.date(2027, 1, 1)) == (2025, "CY2026Q3I", "CY2025Q3I")
    assert I.periods(dt.date(2027, 4, 1)) == (2026, "CY2026Q4I", "CY2025Q4I")
    assert I.periods(dt.date(2027, 6, 1)) == (2026, "CY2027Q1I", "CY2026Q1I")


def bond_xml(title, price, n):
    one = (f"<invstOrSec><name>{title}</name><title>{title}</title><balance>1000</balance><units>PA</units><curCd>USD</curCd><valUSD>{price * 10}</valUSD>"
           "<assetCat>DBT</assetCat><debtSec><maturityDt>2031-09-30</maturityDt><couponKind>Fixed</couponKind><annualizedRt>7</annualizedRt>"
           "<isDefault>N</isDefault></debtSec></invstOrSec>")
    return one * n


def test_industry_spreads_come_from_the_funds_own_prices():
    xml = "<repPdDate>2026-09-30</repPdDate>" + bond_xml("CCO Holdings LLC", 100, 20) + bond_xml("United Rentals Inc", 100, 3) + bond_xml("Nobody Knows", 50, 9)
    got = X.read(lambda day: {5: 4.0}, lambda u: (b"<filing-href>https://www.sec.gov/a/b/c-index.htm</filing-href>" if "browse" in u else xml.encode()))
    assert set(got.now) == {"TMT"} and got.now["TMT"] == pytest.approx(3.0, abs=0.01)        # a 7% bond at par over a 4% Treasury
    assert got.day == dt.date(2026, 9, 30)


def test_a_very_high_spread_is_a_warning_not_a_bargain():
    s = I.spread_signals({"Energy": 2.0, "TMT": 9.0, "Consumer": 2.0})
    assert s["TMT"][0].score == 0 and "trouble" in s["TMT"][0].impact and I.spread_signals({"Energy": 2.0}) == {}


# ------------------------------------------------------------------------------------------------ the screen
def test_the_three_buttons_give_targets_and_bullets(monkeypatch):
    every = {**calm(), **{k: line(k, 50, 100) for k in I.IDS}}
    monkeypatch.setattr(M, "load", lambda ids, *a, **k: {i: every[i] for i in ids})
    monkeypatch.setattr(I, "companies", lambda *a, **k: {"Energy": I.Books(40, 4.0, 5.0, 0.1, 0.1, 0.0, 0.5, -0.02)})
    monkeypatch.setattr(X, "read", lambda *a, **k: None)
    monkeypatch.setattr(W, "page", lambda *a, **k: PAGE)
    monkeypatch.setattr(W.check, "__defaults__", (lambda u: PAGE, None))
    at = open_portfolio(monkeypatch)
    for kind in ("market", "tranches", "industries"):
        at.button(key=f"pa_go_{kind}").click().run()
        assert not at.exception, at.exception
    text = page(at)
    assert text.count("Target now") == 3 and "For us:" in text and "industry spreads" in text
    at.text_area(key="pa_reply_market").set_value(json.dumps({"items": [item(published=dt.date.today().isoformat()), item(quote="this is not on that page at all")]})).run()
    assert not at.exception, at.exception
    assert any("1 of 2 findings checked" in e.label for e in at.expander) and "the quote is not on the page" in page(at)
