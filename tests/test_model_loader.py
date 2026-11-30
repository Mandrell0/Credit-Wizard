import pytest

from conftest import BASE, find_cell, values_copy
from engine.model_loader import ModelFormatError, extend_to_year, load_team_model


@pytest.mark.parametrize("fixture_name, scenario", [("base", "Base case"), ("downside", "Downside case")])
def test_loads_both_models_by_label(request, fixture_name, scenario):
    m = request.getfixturevalue(fixture_name)
    assert m.scenario_name == scenario
    assert m.company == "XPO, Inc."
    assert m.last_fiscal_year == 2025
    assert m.period_keys == ["2021A", "2022A", "2023A", "2024A", "2025A", "LTM",
                             "2026P", "2027P", "2028P", "2029P", "2030P", "2031P"]
    # LTM column values ($ thousands; interest and capex flipped to positive)
    assert m.value("ebitda", "LTM") == 1406000
    assert m.value("adj_ebitda", "LTM") == 1444500
    assert m.value("interest", "LTM") == 208000
    assert m.value("capex", "LTM") == 475000
    assert m.value("cash", "LTM") == 260000
    assert m.total_debt("LTM") == 129000 + 2995000
    # Adjusted EBITDA tab
    assert m.adj_tab.credit_total == 1428250
    assert m.adj_tab.credit_period == "LTM"
    assert m.adj_tab.issuer_reported["LTM"] == 1498000


def test_scenario_kinds(base, downside):
    assert base.scenario_kind == "base"
    assert downside.scenario_kind == "downside"


def test_downside_differs_from_base(base, downside):
    assert downside.value("adj_ebitda", "2028P") < base.value("adj_ebitda", "2028P")
    assert downside.value("adj_ebitda", "LTM") == base.value("adj_ebitda", "LTM")


def test_rows_found_after_rows_move(tmp_path):
    """Insert rows at the top of the input tab: every number must still be found by its label."""
    def shift(wb):
        wb["Financial model input"].insert_rows(1, amount=5)
    moved = load_team_model(values_copy(BASE, tmp_path / "moved.xlsx", shift))
    original = load_team_model(BASE)
    for key in ("ebitda", "adj_ebitda", "interest", "capex", "cash", "long_term_debt"):
        assert moved.lines[key] == pytest.approx(original.lines[key], rel=1e-12), key


def test_missing_core_row_fails_loudly(tmp_path):
    def rename(wb):
        find_cell(wb["Financial model input"], "EBITDA").value = "Something else"
    path = values_copy(BASE, tmp_path / "broken.xlsx", rename)
    with pytest.raises(ModelFormatError, match="EBITDA"):
        load_team_model(path)


def test_a_missing_main_row_shows_na_instead_of_stopping(tmp_path):
    def rename(wb):
        find_cell(wb["Financial model input"], "Common dividends & other financing").value = "Something else"
    m = load_team_model(values_copy(BASE, tmp_path / "no_div.xlsx", rename))
    read = {r.key: r for r in m.read}
    assert read["dividends"].status == "missing" and m.value("dividends", "2026P") is None
    assert any("Dividends" in w and "n.a." in w for w in m.warnings)


# Other team models name rows a little differently (these are the names in the SM Energy model)
OTHER_NAMES = {"Adj. EBITDA": "Mang. Adj. EBITDA",
               "Current portion of debt (incl. finance leases)": "Short term debt (current portion)",
               "Accrued expenses & other current liabilities": "Other current liabilities",
               "Plus: Capital expenditures": "Capex",
               "Common dividends & other financing": "Dividends paid",
               "Interest expense (enter as -)": "Interest exp. (enter as -)"}


def test_rows_named_a_little_differently_are_read_the_same(base, tmp_path):
    def rename(wb):
        ws = wb["Financial model input"]
        for old, new in OTHER_NAMES.items():
            for row in ws.iter_rows():
                for c in row:
                    if isinstance(c.value, str) and " ".join(c.value.split()).lower() == old.lower():
                        c.value = new
    m = load_team_model(values_copy(BASE, tmp_path / "renamed.xlsx", rename))
    read = {r.key: r for r in m.read}
    for key in ("adj_ebitda", "current_debt", "accrued", "capex", "dividends"):
        assert read[key].status == "close", key                     # shown in yellow: worth a glance
        assert m.lines[key] == pytest.approx(base.lines[key]), key  # same numbers as the original names
    assert read["revenue"].status == "exact"


def test_a_row_picked_by_hand_is_used(base, tmp_path):
    ws = load_team_model(BASE)
    rev = next(r for r in ws.read if r.key == "revenue")
    m = load_team_model(BASE, overrides={"adj_ebitda": rev.row})
    assert next(r for r in m.read if r.key == "adj_ebitda").status == "chosen"
    assert m.lines["adj_ebitda"] == base.lines["revenue"]


def test_deferred_revenue_counts_as_a_current_liability(base, tmp_path):
    """Subscription companies owe big up-front payments as deferred revenue: the Z-score must count it."""
    def add(wb):
        find_cell(wb["Financial model input"], "Short-term operating lease liabilities").value =             "Deferred revenue (current and non current)"
    m = load_team_model(values_copy(BASE, tmp_path / "deferred.xlsx", add))
    assert next(r for r in m.read if r.key == "deferred_revenue").status == "exact"
    p = "2025A"
    assert m.current_liabilities(p) == pytest.approx(base.current_liabilities(p))   # same row, now as deferred
    from engine.zscore import z_score
    assert any("non-current part" in a for a in z_score(m, p).explanation.assumptions)
    assert not next(r for r in base.read if r.key == "deferred_revenue").row      # XPO has no such row


def test_an_older_model_version_loads():
    old = BASE.parent / "XPO_CREDIT_Underwriting_Model (2).xlsx"
    if not old.exists():
        pytest.skip("older model not in the folder")
    m = load_team_model(old)
    assert next(r for r in m.read if r.key == "current_debt").label.startswith("Current portion of LT debt")


def test_short_model_is_extended_with_warning(tmp_path):
    """A model that stops in 2030 (bond matures 2031) gets a warning and a grown 2031."""
    def drop_2031(wb):
        for sheet in ("Financial model input", "Output"):
            for row in wb[sheet].iter_rows():
                for c in row:
                    if c.value == 2031:
                        c.value = None
    m = load_team_model(values_copy(BASE, tmp_path / "short.xlsx", drop_2031))
    assert m.projected[-1].key == "2030P"
    warnings = extend_to_year(m, 2031)
    assert warnings and "WARNING" in warnings[0] and "2031" in warnings[0]
    assert m.warnings[0] == warnings[0]
    p = m.period("2031P")
    assert p.extended
    e29, e30 = m.value("ebitda", "2029P"), m.value("ebitda", "2030P")
    assert m.value("ebitda", "2031P") == pytest.approx(e30 * e30 / e29)


def test_full_length_model_is_not_extended(base):
    assert extend_to_year(base, 2031) == []
