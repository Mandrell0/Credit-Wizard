"""The add-back rules: what counts as repeated, the period they look at, their sources, and the add-back share."""
import pytest

from engine import ebitda as E
from engine.model_loader import AddbackLine

FY = ["2022A", "2023A", "2024A", "2025A"]


def line(name, **amounts):
    return AddbackLine(name, {k.lstrip("y") + ("A" if k != "LTM" else ""): v for k, v in amounts.items()}, None, None)


def pct_of(item, items=None, period="LTM"):
    return E.rule(item, items or [item], FY, period)[0]


def test_a_repeated_cost_is_half_and_a_one_off_is_full():
    assert pct_of(line("Restructuring", y2024=5, y2025=5, LTM=5)) == 0.5
    assert pct_of(line("Restructuring", y2025=5, LTM=5)) == 1.0              # LTM overlaps 2025: one charge, not two
    assert pct_of(line("Litigation", y2022=5, LTM=5)) == 1.0                 # three years earlier is outside the window
    assert pct_of(line("Litigation", y2023=5, LTM=5)) == 0.5


def test_a_new_name_does_not_make_a_cost_new():
    old, new = line("Severance costs", y2024=8), line("Restructuring program", y2025=6, LTM=6)
    assert pct_of(new, [old, new]) == 0.5
    legal = line("Legal matter", y2024=8)
    assert pct_of(new, [legal, new]) == 1.0                                  # another type does not count


def test_a_gain_is_not_a_similar_cost():
    assert pct_of(line("Legal matters", y2024=-13, y2025=4, LTM=4)) == 1.0


def test_each_year_uses_its_own_amount():
    loss = line("Debt extinguishment loss", y2024=40, LTM=0)
    assert pct_of(loss, period="2024A") == 0.0 and pct_of(loss) == 1.0
    assert pct_of(line("Merger integration", y2023=5, y2024=5), period="2023A") == 0.5


@pytest.mark.parametrize("name, expected", [
    ("Acquisition synergies", 0.0), ("Run-rate cost savings", 0.0), ("Costs to achieve synergies, integration", 1.0),
    ("Inventory write-down", 0.0), ("Write-off of receivables", 0.0), ("Goodwill impairment", 1.0)])
def test_types(name, expected):
    assert pct_of(line(name, LTM=9)) == expected


def test_every_rule_names_its_source(result):
    c = result.scenarios[0].ebitda["LTM"]
    assert all(i.source for i in c.items)
    half = next(i for i in c.items if i.name.startswith("Restructuring costs"))
    assert "SEC" in half.source and "own middle ground" in half.source and "2024" in half.reason


def test_addback_share(result):
    c = result.scenarios[0].ebitda["LTM"]
    assert E.addback_share(c.issuer, c.reported) == pytest.approx(92 / 1498)
    assert E.addback_share(-5, 10) is None and E.addback_share(None, 10) is None


@pytest.mark.parametrize("name, amount, expected, says", [
    ("Loss on sale of assets", 9, 1.0, "added back"), ("Loss (gain) on disposal of property", 9, 1.0, "added back"),
    ("Loss (gain) on disposal of property", -9, 1.0, "subtracted"), ("(Gain) loss on divestiture", 9, 1.0, "added back"),
    ("Loss on sale of receivables", 9, 0.0, ""), ("Loss on sale of inventory", 9, 0.0, ""),
    ("Loss on debt extinguishment", 9, 0.0, "double count")])
def test_a_loss_on_selling_an_asset_is_added_back(name, amount, expected, says):
    pct, reason, source = E.rule(line(name, y2024=5, LTM=amount), [line(name, y2024=5, LTM=amount)], FY)
    assert pct == expected and says in reason
    assert says != "added back" or "Moody's" in source
