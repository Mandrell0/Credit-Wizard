"""S&P's EBITDA multiples by business, and the recovery 0.5x either side."""
import pytest

from engine import recovery_multiples as rm
from engine.default_history import INDUSTRIES, industry_of_sic
from engine.recovery import run_recovery


@pytest.mark.parametrize("sic, company, business, multiple", [
    ("4700", "XPO, Inc.", "Transportation, cyclical", 5.0),            # S&P's own XPO report uses 5.0x
    ("4955", "Clean Harbors", "Environmental services", 6.0),
    ("4400", "Norwegian Cruise Line", "Leisure and sports", 6.5), ("4400", "Kirby", "Transportation, cyclical", 5.0),
    ("4922", "Williams", "Midstream energy", 6.5), ("1381", "Nabors", "Oil and gas drilling, equipment and services", 5.5),
    ("8062", "HCA", "Health care services", 5.5), ("2834", "Bausch", "Pharmaceuticals", 6.5),
    ("3841", "Hologic", "Health care equipment", 6.0), ("7372", "Open Text", "Technology software and services", 6.5),
    ("3674", "Wolfspeed", "Technology hardware and semiconductors", 6.0), ("3711", "Ford", "Auto makers", 5.5),
    ("3714", "Dana", "Auto suppliers", 5.0), ("4841", "Charter", "Telecom and cable", 6.0),
    ("2040", "Post Holdings", "Branded nondurables", 6.0), ("2070", "Darling", "Agribusiness and commodity foods", 5.0),
    ("4832", "iHeart", "Media and entertainment", 6.5), ("3728", "Spirit", "Aerospace and defense", 5.0)])
def test_each_business_gets_sps_multiple(sic, company, business, multiple):
    m = rm.find(sic, company, industry_of_sic(sic))
    assert (m.business, m.value, m.from_sp) == (business, multiple, True) and "Table 11" in m.why


@pytest.mark.parametrize("sic", ["1311", "4911", "1531", "5141"])
def test_where_sp_gives_no_multiple_the_app_says_it_is_its_own(sic):
    m = rm.find(sic, "", industry_of_sic(sic))
    assert not m.from_sp and "own figure" in m.why and "Table 11" not in m.why


def test_every_business_and_industry_has_a_multiple():
    known = {**rm.SP, **rm.OWN}
    assert len(rm.SP) == 30 and set(rm.SP.values()) == {5.0, 5.5, 6.0, 6.5}
    assert all(b in known for _, _, b in rm.CODES) and all(b in known for b in rm.GROUPS.values())
    assert set(INDUSTRIES) - set(rm.GROUPS) == {"Financial services"}
    assert rm.find().value == rm.UNKNOWN and not rm.find().from_sp


def test_recovery_half_a_turn_either_side(cap, sp):
    r = run_recovery(cap, sp, "today")
    assert r.at_lower == run_recovery(cap, sp, "today", multiple=4.5).recovery_pct
    assert r.at_higher == run_recovery(cap, sp, "today", multiple=5.5).recovery_pct
    assert r.multiple == 5.0 and r.at_lower <= r.recovery_pct <= r.at_higher


@pytest.mark.parametrize("sic, company, multiple", [("1000", "Cleveland-Cliffs Inc.", 5.5), ("6798", "Lamar Advertising Co", 6.5)])
def test_companies_the_sec_files_under_the_wrong_business(sic, company, multiple):
    m = rm.find(sic, company, industry_of_sic(sic))
    assert m.value == multiple and "The SEC files it under" in m.why


def test_a_business_picked_by_hand_wins():
    m = rm.find("1000", "Cleveland-Cliffs Inc.", chosen="Auto suppliers")
    assert (m.business, m.value) == ("Auto suppliers", 5.0) and "You picked" in m.why and "files it" not in m.why
    assert rm.find("4955", "Clean Harbors", chosen="not a business").value == 6.0
