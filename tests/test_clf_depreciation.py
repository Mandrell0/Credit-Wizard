"""Depreciation kept inside the cost lines (Cleveland-Cliffs): how much is projected must not change Adj. EBITDA."""
from types import SimpleNamespace as NS

import pytest

from engine import model_build as mb, model_fit as mf

COLS = ["D", "E", "F", "G", "H"]


def _fit(own_line=0.0):
    """A company with $1,000 of revenue, costs of 90% and D&A of 5% (one year 7%), partly on a line of its own."""
    dna = dict(zip(COLS, (50.0, 50.0, 50.0, 50.0, 70.0)), **{mb.LTM: 60.0})
    items = [mf.Item("r", "Revenues", "revenue", "rev", {c: 1000.0 for c in COLS}, 1000.0, "growth"),
             mf.Item("c", "Cost of goods sold", "operating_cost", "cogs", {c: -900.0 for c in COLS}, -880.0, "pct_revenue",
                     value=0.9),
             mf.Item("s", "Selling expenses", "operating_cost", "cost", {c: -30.0 for c in COLS}, -30.0, "pct_revenue")]
    if own_line:
        items.append(mf.Item("d", "Depreciation", "d_and_a", "da", {c: -dna[c] * own_line for c in COLS},
                             -60.0 * own_line, "ppe_schedule"))
    b = NS(years=[f"{y}-12-31" for y in range(2021, 2026)], last_year=2025, rev_build=None, hist={"dna": dna})
    return mf.Fitted(b, None, [], cols=COLS, is_items=items)


def test_the_largest_cost_line_carries_the_depreciation_inside_it():
    line, usual = mf._hidden_da(_fit())
    assert line.key == "c" and usual == pytest.approx([0.05] * 5)              # the middle of the last three years


def test_only_the_part_without_its_own_line_counts():
    assert mf._hidden_da(_fit(own_line=0.8))[1] == pytest.approx([0.01] * 5)
    assert mf._hidden_da(_fit(own_line=1.0)) is None                           # XPO: nothing hidden, nothing changes


def test_it_follows_the_same_years_as_the_cost_share():
    f = _fit()
    f.is_items[1].value = 0.88                                                 # held at the latest twelve months
    assert mf._hidden_da(f)[1] == pytest.approx([0.06] * 5)


def test_your_own_answer_is_left_alone():
    f = _fit()
    f.is_items[1].answered = True
    assert mf._hidden_da(f)[0].key == "s"
    f.is_items[2].answered = True
    assert mf._hidden_da(f) is None
