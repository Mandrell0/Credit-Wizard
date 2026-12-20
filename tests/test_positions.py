"""Milestone 19 B: saving a holding and checking it later."""
import copy
import datetime as dt
import json
from pathlib import Path

import pytest

from engine import model_build as mb
from engine import positions as P
from engine import sec_facts as sf
from engine.sec_filings import Filing

DATA = Path(__file__).parent / "data"
COV = {"family": "total_leverage", "direction": "max", "limit": 3.5, "name": "Net leverage, revolver"}


@pytest.fixture(scope="module")
def xpo():
    facts = sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text(encoding="utf-8"))["raw"])
    return mb.gather(facts, "XPO", today=dt.date(2026, 12, 14))


def _holding(xpo):
    sec = P.sec_figures(xpo, COV, revolver=600.0, secured=1300.0)
    return P.Holding("XPO, Inc.", "7.125% notes due 2031", cik=1166003, ticker="XPO", call="Buy",
                     reasons=["Leverage near 2x and falling", "FCCR well above our 1.50x hurdle",
                              "The bond is cheap to fair value"],
                     fair_value=101.3, ytw=6.1, price=101.1, saved_on="2026-12-14",
                     pitch_model={"fccr": 2.45, "leverage": 2.1, "rating": "BB+"}, pitch_sec=sec, covenant=COV,
                     revolver=600.0, maturities={"2027": 830.0, "2029": 450.0})


def test_a_holding_saves_and_loads(xpo, tmp_path):
    h = _holding(xpo)
    path = P.save(h, tmp_path)
    assert path.name == "xpo_inc_7_125_notes_due_2031.json"
    back = P.load_all(tmp_path)
    assert back == [h]
    assert P.Holding.from_json(h.to_json()) == h
    with pytest.raises(ValueError):
        P.Holding.from_json(json.dumps({"something": "else"}))
    P.remove(h, tmp_path)
    assert P.load_all(tmp_path) == []


def test_the_sec_figures_match_the_competitor_table(xpo):
    f = P.sec_figures(xpo, COV, revolver=600.0)
    assert f["period"] == "LTM to 2026-09-30"
    assert f["leverage"] == pytest.approx(2995 / 1552, abs=0.01)
    assert f["fccr"] == pytest.approx((1552 - 475) / 208, abs=0.02)
    assert f["liquidity"] == pytest.approx(260 + 600, abs=1)
    assert f["headroom"] == pytest.approx(1 - (2995 - 260) / 1552 / 3.5, abs=0.005)
    assert f["debt_room"] == pytest.approx(3.5 * 1552 - (2995 - 260), abs=2)


def test_nothing_changed_shows_no_change(xpo):
    h = _holding(xpo)
    now = P.sec_figures(xpo, COV, revolver=600.0, secured=1300.0)
    changes = P.compare(h.pitch_sec, now)
    assert changes and all(c.worse is None and "unchanged" in c.reading for c in changes)
    found = P.alerts(h, now, [], dt.date(2026, 12, 20), price_now=101.0)
    assert found == []
    marks, action = P.thesis_check(h.reasons, changes, found)
    assert [s for _, s, _ in marks] == ["still holds"] * 3 and action == "keep"


def test_a_later_quarter_with_more_debt_raises_the_right_alerts(xpo):
    h = _holding(xpo)
    later = copy.deepcopy(xpo)
    later.hist["lt_debt"][mb.LTM] += 2_500_000.0                       # $2.5bn more debt
    later.hist["int_expense"][mb.LTM] -= 300_000.0                     # $300mm more interest
    now = P.sec_figures(later, COV, revolver=600.0, secured=2600.0)
    changes = {c.key: c for c in P.compare(h.pitch_sec, now)}
    assert changes["leverage"].worse and "worse for us" in changes["leverage"].reading
    assert changes["leverage"].reading.startswith("Total debt / EBITDA rose from 1.93x to")
    keys = {a.key for a in P.alerts(h, now, [], dt.date(2026, 12, 20))}
    assert {"leverage", "fccr", "secured", "headroom"} <= keys
    marks, action = P.thesis_check(h.reasons, list(changes.values()), P.alerts(h, now, [], dt.date(2026, 12, 20)))
    assert dict((r, s) for r, s, _ in marks)["Leverage near 2x and falling"] == "broken"
    assert action == "consider selling"


def test_an_8k_with_new_debt_is_flagged():
    fs = [Filing("8-K", "0001166003260000600", "", "2027-01-15", "a.htm", "2.03,9.01"),
          Filing("8-K", "0001166003260000500", "", "2026-12-01", "b.htm", "5.02"),
          Filing("10-Q", "0001166003270000100", "2027-03-31", "2027-04-28", "q.htm")]
    since = P.filings_since(fs, "2026-12-14")
    assert [f.filed for f, _ in since] == ["2027-04-28", "2027-01-15"]          # newest first; the older one is out
    assert since[1][1] == ["2.03: new debt or other obligation"]
    h = P.Holding("XPO, Inc.", "notes", pitch_sec={"secured": 1300.0}, covenant=COV)
    assert "secured" in {a.key for a in P.alerts(h, {}, since, dt.date(2027, 5, 1))}


def test_price_rating_and_liquidity_alerts(xpo):
    h = _holding(xpo)
    now = dict(h.pitch_sec, liquidity=500.0)
    keys = {a.key for a in P.alerts(h, now, [], dt.date(2026, 12, 20), price_now=94.0, rating_now="BB-")}
    assert {"price", "rating", "liquidity"} <= keys                   # 830 maturing in 2027 > 500 of liquidity
    assert P.rating_cut("BB+", "BB-") and not P.rating_cut("BB-", "BB+") and not P.rating_cut("BB+", "n.a.")
