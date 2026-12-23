"""A basket with one amount reads as the amount, not 'greater of' one thing."""
from engine.extraction import basket_value


def test_a_basket_with_one_amount_is_not_greater_of_one_thing():
    assert basket_value({"greater_of_amount": 150000, "ebitda_pct": None, "add_on": 0}) == "$150mm"
    assert basket_value({"greater_of_amount": 1250000, "ebitda_pct": None, "add_on": 2500000}) == "$1,250mm, plus $2,500mm"
    assert basket_value({"greater_of_amount": 1025000, "ebitda_pct": 0.75, "add_on": 0}) == \
        "greater of $1,025mm and 75% of EBITDA"
