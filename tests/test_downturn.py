"""The Weak case from the company's own worst downturn."""
from types import SimpleNamespace as NS

import pytest

from engine import downturn as D


def test_a_real_downturn_is_found_and_growth_isnt():
    # Goodyear's shape: 2018-2020, revenue down a fifth, margin 13.9% to 3.3%, then a rebound
    d = D.worst({2018: (.01, .139), 2019: (-.047, .08), 2020: (-.164, .033), 2021: (.42, .11), 2022: (.19, .09),
                 2023: (-.03, .08), 2024: (-.06, .10), 2025: (-.03, .09)})
    assert (d.peak, d.trough) == (2018, 2020) and d.rev_fall == pytest.approx(1 - .953 * .836)
    assert d.margin_now == .09 and d.loss == pytest.approx(.057) and d.lost[-1] == 1.0
    assert "2018 to 2020" in d.text() and "already" in d.text()
    assert D.worst({y: (.03, .15) for y in range(2015, 2026)}) is None
    assert D.worst({2023: (.0, .10), 2024: (-.20, .10), 2025: (0.0, .10)}) is None      # smaller, but as profitable


def test_the_shortest_downturn_nearly_as_deep():
    d = D.worst({2017: (.02, .305), 2018: (.03, .294), 2019: (.01, .287), 2020: (-.41, .143), 2021: (.72, .345)})
    assert (d.peak, d.trough) == (2019, 2020)                                # Avis: the fall began in 2020


def test_a_merger_starts_the_history_again():
    rows = [(2018, .2, 2300, 700), (2019, -.15, 2000, 400), (2020, 1.7, 5400, 350), (2021, 2.8, 20400, 5300)]
    assert sorted(D.history(rows)) == [2021]
    covid = [(2018, .0, 9100, 2700), (2019, .0, 9200, 2600), (2020, -.41, 5400, 770), (2021, .72, 9300, 3200)]
    assert sorted(D.history(covid)) == [2018, 2019, 2020, 2021]              # a rebound is no merger


def test_growth_is_measured_inside_one_filing():
    def x(year, val, accn, filed):
        return dict(start=f"{year}-01-01", end=f"{year}-12-31", val=val, accn=accn, filed=filed)
    facts = NS(_f={"Revenues": [x(2018, 17.3e9, "a", "2019-02-01"), x(2019, 16.6e9, "b", "2020-02-01"),
                                x(2018, 17.3e9, "b", "2020-02-01"), x(2019, 6.0e9, "c", "2022-02-01"),
                                x(2020, 6.2e9, "c", "2022-02-01")]})          # 2019 restated after the spin-off
    assert D.like_for_like(facts, ["Revenues"], "2020-12-31") == pytest.approx(.2 / 6.0)
    assert D.like_for_like(facts, ["Revenues"], "2019-12-31") == pytest.approx(16.6 / 17.3 - 1)
    assert D.like_for_like(facts, ["Revenues"], "2018-12-31") is None


def test_the_steps_start_in_year_two_and_recover():
    d = D.Downturn(2022, 2023, [-.20], [1.0], .20, .6, .15, .05, .12, 0.0)
    got = D.weak_steps(d, [.02] * 5)
    assert got["rev"] == [0, pytest.approx(-.22), 0, 0, 0]
    assert got["margin"] == [0, pytest.approx(.07), pytest.approx(.035), pytest.approx(.0175), 0]
    d.already = .15                                      # most of the fall has happened: at least half is applied
    assert D.weak_steps(d, [.02] * 5)["rev"][1] == pytest.approx(-.12)
