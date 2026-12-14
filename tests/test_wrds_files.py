"""IBES, Markit and SDC Platinum files (made-up sample rows in each export's layout, tests/data)."""
from pathlib import Path

import pytest

from engine import wrds_files as wf

DATA = Path(__file__).parent / "data"


def table(name):
    return wf.read_table((DATA / name).read_bytes(), name)


def test_ibes_keeps_the_newest_annual_consensus_per_year():
    f = wf.read_ibes(table("ibes_sample.csv"))
    assert f.company == "XPO INC" and set(f.values) == {"Revenue", "EBITDA"}
    r27 = f.values["Revenue"][2027]
    assert (r27.median, r27.analysts, r27.as_of) == (8900, 17, "2026-11-19")     # newer of two dates
    assert f.values["EBITDA"][2027].median == 1560                                # the quarterly row is skipped
    assert (r27.low, r27.high) == (8600, 9100)


def test_markit_picks_the_standard_contract_and_converts_to_bp():
    f = wf.read_markit(table("markit_sample.csv"))
    assert (f.tier, f.currency, f.clause) == ("SNRFOR", "USD", "XR14")
    assert f.latest() == ("2026-12-10", pytest.approx(185.0)) and len(f.spreads) == 3
    assert f.recovery == 0.4
    assert wf.cds_implied_default(185.0, 0.4) == pytest.approx(0.0185 / 0.6)


def test_sdc_reads_long_column_titles():
    issues, cols = wf.read_sdc(table("sdc_sample.csv"))
    assert [i.issuer for i in issues][:2] == ["Trucker One Inc", "Freight Two LLC"]     # newest first
    i = issues[0]
    assert (i.date, i.amount_mm, i.coupon, i.maturity, i.yld, i.spread_bp, i.rating) == \
        ("2026-11-18", 500, 6.25, "2031-11-15", 6.25, 215, "BB")
    assert [wf.grade(x.rating) for x in issues] == ["BB", "BB", "BB", "B"]


def test_a_wrong_file_says_which_columns_are_missing():
    with pytest.raises(wf.FileProblem, match="Columns not found: measure"):
        wf.read_ibes(table("sdc_sample.csv"))
    with pytest.raises(wf.FileProblem, match="could not be read"):
        wf.read_table(b"\x00\x01", "x.xlsx")
