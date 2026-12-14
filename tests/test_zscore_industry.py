"""The Altman Z-score judged against the company's own industry: the version from the SEC industry code, the rank
among the industry's US public companies (at least $500mm of assets), and lines from the industry's past defaults."""
from engine import zscore as zs
from engine import zscore_industry as zi


def test_the_version_follows_the_industry_code():
    assert zi.formula_for_sic("4700")[0] == zs.Z_DOUBLE_PRIME          # XPO: transportation services
    assert zi.formula_for_sic("3711")[0] == zs.Z_ORIGINAL             # car makers: manufacturing
    f, why = zi.formula_for_sic("6022")                                # a bank
    assert f is None and "financial" in why
    assert zi.formula_for_sic(None)[0] == zs.Z_DOUBLE_PRIME and "no SEC industry code" in zi.formula_for_sic(None)[1]


def test_industries_with_enough_defaults_get_their_own_lines():
    oil = zi.lines_for("Oil and gas", zs.Z_DOUBLE_PRIME)
    assert oil.own_lines and oil.n_defaults >= zi.MIN_DEFAULTS
    assert oil.distress < oil.safe == round(oil.peer_median, 2)          # safe = the industry's median company
    assert oil.zone(oil.safe + 1) == zs.SAFE and oil.zone(oil.distress - 1) == zs.DISTRESS
    assert oil.zone((oil.safe + oil.distress) / 2) == zs.GREY


def test_too_few_defaults_keep_altmans_lines_and_still_rank():
    t = zi.lines_for("Transportation", zs.Z_DOUBLE_PRIME)
    assert not t.own_lines and t.n_defaults < zi.MIN_DEFAULTS
    assert (t.safe, t.distress) == zs.ZONES[zs.Z_DOUBLE_PRIME]
    r = t.rank(4.79)
    assert 0 < r < 100 and t.n_peers > 50                               # only companies with $500mm+ of assets
    assert t.rank(-100) == 0 and t.rank(100) == 100
    assert zi.lines_for("No such industry", zs.Z_DOUBLE_PRIME) is None
