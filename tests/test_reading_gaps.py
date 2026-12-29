"""A document is offered to be read again only when its reading lost enough to make the model less accurate."""
from types import SimpleNamespace as N

from engine import reading_gaps as R
from engine.segments import Item, Reading


def it(seg, name, kind, value, ok=True, role="", dropped=()):
    return Item(seg, name, kind, "$ millions", {2025: value, 2024: value}, [], ok, "" if ok else "a quote is not on its page", "10-K", role,
                list(dropped))


GOOD = [it("A", "Net sales", "revenue", 600), it("B", "Net sales", "revenue", 400), it("Total", "Net sales", "revenue", 1000),
        it("A", "Cost of sales", "cost", 400), it("B", "Cost of sales", "cost", 300),
        it("Total", "Net sales", "income_statement", 1000, role="revenue"),
        it("Total", "Interest expense", "income_statement", 30, role="interest")]


def why(*items, segments=("A", "B")):
    return R.tenk(Reading("10-K", "Co", "$ in millions", [2025, 2024], list(segments), list(items)))


def without(n, **new):
    return [x if k != n else Item(**{**vars(x), "checked": False, **new}) for k, x in enumerate(GOOD)]


def test_a_complete_reading_or_one_that_lost_a_small_line_is_left_alone():
    assert why(*GOOD) == ""
    assert why(*GOOD, it("A", "Restructuring", "cost", 12, False)) == ""
    assert why(*GOOD, it("A", "Stores", "measure", 5000, False)) == ""                    # not a dollar line of the build
    assert why(*GOOD, it("Total", "Total assets", "balance_sheet", 2000, False, "subtotal")) == ""


def test_a_line_the_model_rests_on_is_named():
    assert why(*without(0)) == "could not use A: Net sales"
    assert why(*without(3)) == "could not use A: Cost of sales"
    assert why(*without(6)) == "could not use Interest expense"                           # small, but every coverage ratio uses it
    assert why(*GOOD, it("Total", "Long-term debt", "balance_sheet", 700, False, "debt")) == "could not use Long-term debt"


def test_one_year_left_out_counts_and_a_line_given_twice_does_not():
    assert why(*[it("A", "Net sales", "revenue", 600, dropped=[2023]), *GOOD[1:]]) == "could not use A: Net sales"
    assert why(*GOOD, it("A", "Net sales", "revenue", 600, False)) == ""


def test_segments_missing_or_not_adding_up():
    assert why(it("Total", "Net sales", "revenue", 1000), it("A", "Net sales", "revenue", 600, False)) == "no revenue by segment could be used"
    assert why(GOOD[0], *GOOD[2:]) == "the segments add up to less than total revenue"
    assert why(it("A", "Net sales", "revenue", 700), *GOOD[1:]) == ""                     # more than the total: sales between segments


def test_statement_lines_do_not_matter_when_sec_gives_them_instead():
    items = [x for x in GOOD if x.kind != "income_statement"]
    assert why(*items, *[it("Total", f"Line {n}", "income_statement", 500, False) for n in range(6)]) == ""


def test_many_small_lines_left_out_count_together():
    small = [it("A", f"Item {n}", "other", 5, False) for n in range(5)]
    assert why(*GOOD, *small) == "5 of 12 lines were left out"
    assert why(*GOOD, *small[:4]) == ""


def test_guidance_is_offered_again_when_much_of_it_was_left_out():
    g = lambda good, bad: [N(checked=True)] * good + [N(checked=False)] * bad
    assert R.guidance(g(8, 0)) == R.guidance(g(5, 1)) == R.guidance(g(9, 2)) == R.guidance([]) == ""
    assert R.guidance(g(4, 2)) == "2 of 6 pieces of guidance were left out" and R.guidance(g(0, 1))
