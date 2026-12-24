"""Regression tests for reading operating KPIs and company blurbs without AI (fixes found on live filings): growth
rates, segment lines, footnotes and period totals are not the KPI; the quarter wins over year-to-date; the
filing's own names and incorporation lines stay out of the blurb."""
from engine import company_profile as cp
from engine import peer_kpis as pk
from engine import peers

KPIS = peers.operating_kpis("Trucking and logistics")


def read(text):
    return pk._read(text, KPIS)


def test_a_growth_rate_is_not_the_kpi():
    got = read("Revenue per hundredweight grew 15.2%, or 5.5% excluding fuel, to $26.70")
    assert "yield" not in got or got["yield"][0] == 26.70


def test_yield_is_never_a_percent_and_prefers_hundredweight():
    got = read("Revenue per shipment | $345.10\nRevenue per hundredweight, excluding fuel surcharge | $26.70")
    assert got["yield"][0] == 26.70


def test_a_segment_line_is_not_the_company():
    assert "yield" not in read("• Intermodal — Revenue per load of $2,950, up 3%")


def test_a_segment_page_is_skipped():
    assert read("Segment Operating Statistics\nRevenue per hundredweight | $30.10") == {}


def test_a_period_total_is_not_a_per_day_figure():
    got = read("LTL shipments | 2,351\nShipments per day | 52,988")
    assert got["shipments_per_day"][0] == 52988


def test_a_footnote_mark_is_not_the_number():
    got = read("Adjusted operating ratio 1 | 80.1%")
    assert got["adj_operating_ratio"][0] == 80.1


def test_a_definition_line_is_skipped():
    assert "adj_operating_ratio" not in read("(1) Includes adjusted operating ratio of 99.9% for one segment")


def test_the_quarter_wins_over_year_to_date():
    rank, period = pk._period("For the Quarters and Nine Months Ended September 30, 2026")
    assert rank == 3 and "September 30, 2026" in period
    assert pk._period("thirteen weeks ended September 26, 2026")[0] == 3
    assert pk._period("thirty-nine weeks ended September 26, 2026")[0] == 1


def test_blurb_leaves_out_the_filings_own_names_and_incorporation():
    text = ("Item 1. Business\nGeneral\nSchneider National, Inc. (collectively “Schneider,” the “Company,” “we,” "
            "“us,” or “our”) is a leading transportation and logistics services company in North America. "
            "The Company was originally incorporated in Wisconsin in 1935 under the laws of that state. "
            "It offers truckload, intermodal and logistics services to shippers across many industries.\n"
            "Item 1A. Risk Factors")
    blurb = cp.profile_from_text(text)
    assert "collectively" not in blurb and "incorporated" not in blurb
    assert "leading transportation and logistics services company" in blurb


def test_split_heading_letters_are_found():
    text = ("ITEM 1. BUSINES S\nAcme Freight runs a network of terminals that moves less-than-truckload freight "
            "for business customers across the country.\nITEM 1A. RISK FACTORS")
    assert "network of terminals" in cp.profile_from_text(text)


def test_thousands_of_barrels_and_an_outlook_quarter():
    from types import SimpleNamespace as NS
    from engine import peer_kpis as K
    text = ("Third quarter 2026 results\nThird quarter 2026 highlights\nOutlook for first quarter 2027\n"
            "Average net daily production totaled 433 MBoe/d, including 230 MBbl/d of oil.")
    f = NS(what="earnings release filed 2026-11-03", pages=[text])
    found, _ = K.auto_readings([f], "Oil and gas")
    got = next(k for k in found if k.key == "production")
    assert got.value == 433_000 and got.period == "Q3 2026"
    said = "Delivered average net production of 152 thousand barrels of oil equivalent per day (MBoe/d)"
    assert K.read_operating_kpis(said, "Oil and gas")["production"][0] == 152_000
    # a fiscal year that runs ahead of the calendar keeps its own quarter
    assert K._period("first quarter 2027 results. first quarter 2027", "2026-11-03")[1] == "Q1 2027"
