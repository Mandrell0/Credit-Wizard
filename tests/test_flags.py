import pytest

from engine import flags
from engine.flags import AVAILABLE, GREEN, NA, NOT_AVAILABLE, RED, YELLOW


@pytest.mark.parametrize("value, expected", [
    (1.4999, RED), (1.50, YELLOW), (1.9999, YELLOW), (2.00, GREEN), (5.0, GREEN), (-3.2, RED), (None, NA)])
def test_credit_fccr_base_bands(value, expected):
    assert flags.credit_fccr_color(value, "base") == expected


@pytest.mark.parametrize("value, expected", [
    (1.2499, RED), (1.25, YELLOW), (1.7499, YELLOW), (1.75, GREEN)])
def test_credit_fccr_downside_bands(value, expected):
    assert flags.credit_fccr_color(value, "downside") == expected


@pytest.mark.parametrize("value, expected", [
    # minimum 2.00x: red only below the limit, yellow within 10% above it
    (1.9999, RED), (2.00, YELLOW), (2.1999, YELLOW), (2.20, GREEN), (None, NA)])
def test_min_covenant_boundaries(value, expected):
    assert flags.covenant_color(value, 2.00, "min") == expected


@pytest.mark.parametrize("value, expected", [
    # maximum 3.00x: red only above the limit, yellow within 10% below it
    (3.0001, RED), (3.00, YELLOW), (2.7001, YELLOW), (2.70, GREEN)])
def test_max_covenant_boundaries(value, expected):
    assert flags.covenant_color(value, 3.00, "max") == expected


@pytest.mark.parametrize("value, expected", [
    (3.4999, AVAILABLE), (3.50, NOT_AVAILABLE), (4.0, NOT_AVAILABLE), (None, NA)])
def test_permission_less_than(value, expected):
    # "less than 3.50 to 1.00": exactly 3.50x does NOT qualify
    assert flags.permission_status(value, 3.50, "max", strict=True) == expected


def test_permission_not_exceed():
    # "does not exceed 3.50 to 1.00": exactly 3.50x qualifies
    assert flags.permission_status(3.50, 3.50, "max") == AVAILABLE
