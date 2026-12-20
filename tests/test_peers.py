"""The closest competitors: LTM credit numbers from SEC, rankings, and the KPI reading with its quote checks."""
import copy
import datetime as dt
import json
from pathlib import Path

import pytest

from engine import model_build as mb
from engine import peers as P
from engine import sec_facts as sf

DATA = Path(__file__).parent / "data"


@pytest.fixture(scope="module")
def xpo():
    facts = sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text(encoding="utf-8"))["raw"])
    return mb.gather(facts, "XPO", today=dt.date(2026, 12, 14))


def _scaled(b, name, ticker, k, cash=None, debt=None):
    """A copy of the build with every flow scaled by k (a made-up competitor)."""
    o = copy.deepcopy(b)
    o.company, o.ticker = name, ticker
    for key, cols in o.hist.items():
        for c in cols:
            if cols[c] is not None:
                cols[c] *= k
    if cash is not None:
        o.hist["cash"][mb.LTM] = cash * 1000.0
    if debt is not None:
        o.hist["lt_debt"][mb.LTM] = debt * 1000.0
    return o


# ------------------------------------------------------------------------------------------------ numbers

def test_the_credit_numbers_are_for_the_last_12_months(xpo):
    f = P.figures(xpo)
    assert f.ltm and f.period == "LTM to 2026-09-30"
    v = f.values
    assert round(v["revenue"]) == 8834
    assert round(v["ebitda"]) == 1407                      # EBIT 876 + D&A 531
    assert round(v["adj_ebitda"]) == 1552                  # + one-offs 69 + stock pay 76
    assert round(v["fcf"]) == 657                          # cash from operations 1,132 - capex 475
    assert round(v["debt"]) == 2995
    assert v["net_lev"] == pytest.approx((2995 - 260) / 1552, abs=0.01)
    assert v["coverage"] == pytest.approx(1552 / 208, abs=0.02)
    assert v["fccr"] == pytest.approx((1552 - 475) / 208, abs=0.02)   # the team's FCCR
    assert v["operating_ratio"] == pytest.approx(1 - 876 / 8834, abs=0.001)


def test_without_10q_numbers_the_fiscal_year_is_shown_and_said(xpo):
    b = copy.deepcopy(xpo)
    b.ltm_end = b.years[-1]
    f = P.figures(b)
    assert not f.ltm and f.period == "FY 2025"
    assert round(f.values["revenue"]) == 8157
    assert "fiscal year is shown" in f.notes[0]


def test_no_interest_means_coverage_is_not_meaningful(xpo):
    b = copy.deepcopy(xpo)
    b.hist["int_expense"][mb.LTM] = 0.0
    f = P.figures(b)
    assert f.values["coverage"] is None and f.values["fccr"] is None
    assert any("not meaningful" in n for n in f.notes)
    assert P.show(f.values["coverage"], P.TIMES) == "n/m"
    assert P.show(2759.3, P.TIMES) == ">100x" and P.show(7.46, P.TIMES) == "7.5x"


def test_the_table_ranks_the_company_among_its_competitors(xpo):
    rows = [P.figures(b) for b in (xpo, _scaled(xpo, "Bigger Co", "BIG", 2.0),
                                   _scaled(xpo, "Cash Rich", "CSH", 0.6, cash=3000, debt=100))]
    heads, table = P.table(rows, "Trucking and logistics")
    assert heads == ["XPO, Inc. (XPO)", "Bigger Co (BIG)", "Cash Rich (CSH)"]
    got = {label: (cells, r) for label, cells, r in table}
    assert got["Net debt / Adj. EBITDA"][0][2] == "Net cash"
    assert got["Net debt / Adj. EBITDA"][1] == "2nd of 3"           # Cash Rich has the least net debt
    assert "Operating ratio, whole company, GAAP (lower is better)" in got
    assert got["Revenue ($mm)"][1] == ""                             # size is shown, not ranked
    assert got["Period"][0] == ["LTM to 2026-09-30"] * 3


def test_the_industry_decides_the_extra_ratios():
    assert [k for k, *_ in P.statement_kpis("Trucking and logistics")][0] == "operating_ratio"
    assert "inventory_turns" in [k for k, *_ in P.statement_kpis("Retail and restaurants")]
    assert [k for k, *_ in P.statement_kpis(None)] == P.DEFAULT_STATEMENT
    assert "tonnage_per_day" in [k for k, *_ in P.operating_kpis("Trucking and logistics")]
    assert P.operating_kpis("Something new") == P.DEFAULT_OPERATING
    assert P.industry_of("4700") == "Trucking and logistics" == P.industry_of("4213")     # XPO, Old Dominion
    assert P.industry_of("4512") == "Airlines" and P.industry_of("4011") == "Railroads"
    assert P.peer_sic("4700") == "4213" and P.peer_sic("4731") == "4731" and P.peer_sic(None) == ""
    assert P.industry_of("5812") == "Retail and restaurants" and P.industry_of(None) is None


def test_the_closest_competitors_are_closest_in_revenue(xpo):
    builds = [_scaled(xpo, n, n, k) for n, k in (("A", 10.0), ("B", 1.1), ("C", 0.5), ("D", 0.05))]
    assert [b.ticker for b in P.closest(xpo, builds, 2)] == ["B", "C"]


def test_the_picked_competitors_are_remembered(tmp_path):
    path = tmp_path / "lists.json"
    assert P.saved_list(1166003, path) is None
    P.save_list(1166003, ["odfl", "saia"], path)
    assert P.saved_list("1166003", path) == ["ODFL", "SAIA"]


# ------------------------------------------------------------------------------------------------ the filings

RELEASE = """<html><body><p>XPO Reports Third Quarter 2026 Results</p>
<table><tr><td>Tonnage per day</td><td>34,212</td><td>(1.0)%</td></tr>
<tr><td>Shipments per day</td><td>52.2K</td></tr>
<tr><td>Revenue per hundredweight, excluding fuel surcharges</td><td>$26.09</td><td>4.4%</td></tr></table>
<p>Adjusted operating ratio of 79.9% improved 260 basis points.</p></body></html>"""
TENQ = "<html><body><p>Quarterly report. Our LTL segment's tonnage per day was down.</p></body></html>"


@pytest.fixture
def cache(tmp_path):
    cik, d = 1166003, tmp_path / "1166003"
    (d / "000116600326000050").mkdir(parents=True)
    (d / "000116600326000042").mkdir(parents=True)
    sub = {"filings": {"recent": {
        "form": ["8-K", "10-Q", "8-K"], "filingDate": ["2026-10-30", "2026-10-30", "2026-08-01"],
        "accessionNumber": ["0001166003-26-000050", "0001166003-26-000042", "0001166003-26-000030"],
        "primaryDocument": ["form8k.htm", "xpo-20260930.htm", "other.htm"], "items": ["2.02,9.01", "", "5.02"],
        "reportDate": ["2026-10-30", "2026-09-30", "2026-08-01"]}}}
    (d / "submissions.json").write_text(json.dumps(sub), encoding="utf-8")
    (d / "000116600326000050" / "index.json").write_text(json.dumps({"directory": {"item": [
        {"name": "form8k.htm"}, {"name": "xpo-ex99_2.htm"}, {"name": "xpo-ex99_1.htm"}]}}), encoding="utf-8")
    (d / "000116600326000050" / "xpo-ex99_1.htm").write_text(RELEASE, encoding="utf-8")
    (d / "000116600326000042" / "xpo-20260930.htm").write_text(TENQ, encoding="utf-8")
    return cik, tmp_path


def test_the_latest_10q_and_earnings_release_are_found(cache):
    cik, folder = cache
    got = P.latest_filings(cik, fetch=False, cache=folder)
    assert [f.what for f in got] == ["earnings release filed 2026-10-30",
                                     "10-Q for the quarter ended 2026-09-30"]
    assert got[0].url.endswith("/1166003/000116600326000050/xpo-ex99_1.htm")
    assert "Tonnage per day" in got[0].pages[0]


def _reading(cache):
    cik, folder = cache
    kpis = P.operating_kpis("Trucking and logistics")
    doc = P.document("XPO", P.latest_filings(cik, fetch=False, cache=folder), kpis)
    return doc, kpis


def test_the_ai_file_names_the_kpis_and_where_each_page_is_from(cache):
    doc, kpis = _reading(cache)
    text = P.reading_file("XPO", doc, kpis)
    assert text.startswith("INSTRUCTIONS FOR THE AI")
    assert "- tonnage_per_day: Tonnage (or pounds) per day" in text
    assert "Never convert units yourself" in text
    assert '<page number="1" from="earnings release filed 2026-10-30">' in text
    assert "DOCUMENT: XPO_KPIs.txt" in text


def test_only_kpis_whose_quote_holds_the_number_are_kept(cache):
    doc, kpis = _reading(cache)
    reply = "```json\n" + json.dumps({"file": "XPO_KPIs.txt", "company": "XPO", "items": [
        {"kpi": "tonnage_per_day", "value": 34212, "unit": "tons", "period": "Q3 2026", "basis": "quarter",
         "sources": [{"page": 1, "quote": "Tonnage per day 34,212"}]},
        {"kpi": "shipments_per_day", "value": 52200, "unit": "shipments", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "Shipments per day 52.2K"}]},
        {"kpi": "yield", "value": 27.50, "unit": "$ per cwt", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "Revenue per hundredweight, excluding fuel surcharges $26.09"}]},
        {"kpi": "adj_operating_ratio", "value": 79.9, "unit": "%", "period": "Q3 2026",
         "sources": [{"page": 1, "quote": "Adjusted operating ratio of 78.0%"}]},
        {"kpi": "made_up", "value": 1, "sources": [{"page": 1, "quote": "Tonnage per day 34,212"}]},
    ], "not_found": ["claims_ratio"]}) + "\n```"
    got = {k.key: k for k in P.check_reading(P.parse_reply(reply, "XPO_KPIs.txt"), doc, kpis)}
    assert set(got) == {"tonnage_per_day", "shipments_per_day", "yield", "adj_operating_ratio"}
    assert got["tonnage_per_day"].ok and got["tonnage_per_day"].text() == "34,212 tons"
    assert got["shipments_per_day"].ok                                  # 52.2K = 52,200
    assert got["shipments_per_day"].sources[0]["from"] == "earnings release filed 2026-10-30"
    assert not got["yield"].ok and got["yield"].problem == "the value is not in the quote"
    assert not got["adj_operating_ratio"].ok
    assert got["adj_operating_ratio"].problem == "the quote is not on its page"
    heads, rows = P.kpi_table(["XPO", "Saia"], {"XPO": list(got.values())}, kpis)
    cells = dict(rows)
    assert cells["Tonnage (or pounds) per day"] == ["34,212 tons (Q3 2026)", "n/d"]
    assert cells["Yield ex-fuel (revenue per hundredweight)"] == ["n/d", "n/d"]   # unchecked: never shown


def test_revenue_smaller_than_ebitda_is_flagged(xpo):
    b = copy.deepcopy(xpo)
    b.hist["revenue"][mb.LTM] = 114_000.0
    assert any("revenue looks incomplete" in n for n in P.figures(b).notes)
    assert not P.figures(xpo).notes


def test_a_big_fall_in_debt_or_missing_capex_is_flagged(xpo):
    b = copy.deepcopy(xpo)
    b.hist["lt_debt"][mb.LTM] = 232_000.0
    b.hist["capex"] = {c: 0.0 for c in b.hist["capex"]}
    notes = " ".join(P.figures(b).notes)
    assert "far below the 2025 10-K's ($3,253mm)" in notes and "No capex was found" in notes


def test_the_release_is_found_whatever_the_company_calls_it():
    import re
    for names, want in ((["exhibit9229302026.htm", "exhibit99109302026.htm"], "exhibit99109302026.htm"),
                        (["a2026q3exhibit991earnings.htm"], "a2026q3exhibit991earnings.htm"),
                        (["xpo-ex99_2.htm", "xpo-ex99_1.htm"], "xpo-ex99_1.htm")):
        found = [n for n in names if re.search(r"(?i)ex(?:hibit)?[-_]?99", n)]
        assert sorted(found, key=lambda n: (not re.search(r"(?i)99[-_.]?0?1", n), n))[0] == want


# ------------------------------------------------------------------------------------------------ Milestone 18

def test_the_new_credit_numbers(xpo):
    v = P.figures(xpo).values
    assert v["net_debt"] == pytest.approx(2995 - 260, abs=1)
    assert v["int_rate"] == pytest.approx(208 / 2995, abs=0.002)            # interest ÷ debt
    assert v["roc"] == pytest.approx(876 / (2995 + xpo.hist["equity"][mb.LTM] / 1000), abs=0.002)
    assert v["capex_dna"] == pytest.approx(475 / 531, abs=0.01)
    paid = (abs(xpo.hist["dividends"][mb.LTM]) + abs(xpo.hist["buybacks"][mb.LTM])) / 1000
    assert v["payout_fcf"] == pytest.approx(paid / 657, abs=0.005)
    cols = mb._cols(xpo.years)
    first, last = xpo.hist["revenue"][cols[-4]], xpo.hist["revenue"][cols[-1]]
    assert v["revenue_cagr3"] == pytest.approx((last / first) ** (1 / 3) - 1, abs=1e-6)
    assert v["dso"] == pytest.approx(xpo.hist["receivables"][mb.LTM] / 1000 / 8834 * 365, abs=0.5)
    assert P.show(41.4, P.DAYS) == "41 days"


def test_no_free_cash_flow_means_payouts_are_not_meaningful(xpo):
    b = copy.deepcopy(xpo)
    b.hist["cfo"][mb.LTM] = 100_000.0                        # $100mm of cash from operations - $475mm of capex
    assert P.figures(b).values["payout_fcf"] is None


def test_one_line_each_for_ebitda_net_debt_and_leverage(xpo):
    rows = [P.figures(xpo), P.figures(_scaled(xpo, "Bigger Co", "BIG", 2.0))]
    labels = [x.label for x in P.lines(rows, "Trucking and logistics")]
    assert "Adj. EBITDA ($mm)" in labels and "EBITDA ($mm)" not in labels
    assert "Net debt, excl. leases ($mm)" in labels
    assert not any(lab.startswith(("Total debt", "Cash (")) for lab in labels)
    assert "Net debt / Adj. EBITDA" in labels and "Debt / Adj. EBITDA" not in labels


def test_sub_lines_sit_indented_under_their_line(xpo):
    got = P.lines([P.figures(xpo)], "Trucking and logistics")
    keys = [x.key for x in got]
    indent = {x.key: x.indent for x in got}
    assert keys.index("adj_margin") == keys.index("adj_ebitda") + 1 and indent["adj_margin"]
    assert keys.index("fcf_margin") == keys.index("fcf") + 1 and indent["fcf_margin"]
    assert keys.index("revenue_growth") == keys.index("revenue") + 1 and indent["revenue_growth"]
    assert indent["operating_ratio"] and keys.index("operating_ratio") < keys.index("adj_ebitda")   # under revenue
    assert indent["cost_labor"] and keys.index("cost_labor") < keys.index("adj_ebitda")
    assert not indent["revenue"] and not indent["net_debt"] and indent["net_lev"]


def test_every_line_has_a_hover_saying_which_way_is_better(xpo):
    for industry in ("Trucking and logistics", "Retail and restaurants", "Oil and gas", None):
        for x in P.lines([P.figures(xpo)], industry):
            assert x.hover, x.label
            if x.rank or x.key in ("net_lev", "int_rate", "dso"):
                assert "better" in x.hover.lower(), x.label
    assert not hasattr(P, "NOTES")                            # the notes under the table moved into the hovers


def _cost_facts():
    """Saved SEC numbers with the trucking cost lines (one standard tag, one company's own tag)."""
    raw = json.loads((DATA / "sec_xpo_facts.json").read_text(encoding="utf-8"))["raw"]
    raw = copy.deepcopy(raw)
    def fy(val):
        return {"units": {"USD": [{"val": val, "start": "2025-01-01", "end": "2025-12-31", "fy": 2025, "fp": "FY",
                                   "form": "10-K", "filed": "2026-02-10", "accn": "x"}]}}
    raw["facts"]["us-gaap"]["LaborAndRelatedExpense"] = fy(3_800_000_000)
    raw["facts"]["xpo"] = {"FuelAndFuelRelatedTaxes": fy(500_000_000)}
    return sf.Facts(raw)


def test_industry_cost_lines_come_from_standard_and_own_tags(xpo):
    facts = _cost_facts()
    assert "xpo:FuelAndFuelRelatedTaxes" in facts.own_tags()
    years = xpo.years[:-1] + ["2025-12-31"] if xpo.years[-1] != "2025-12-31" else xpo.years
    costs = P.cost_values(facts, years, False, "Trucking and logistics")
    assert costs["cost_labor"] == pytest.approx(3800) and costs["cost_fuel"] == pytest.approx(500)
    assert costs["cost_insurance"] is None                   # not tagged: n/m
    assert P.cost_values(facts, years, False, "Technology") == {}
    b = copy.deepcopy(xpo)
    b.ltm_end = b.years[-1]
    v = P.figures(b, costs).values
    assert v["cost_labor"] == pytest.approx(3800 / v["revenue"])
    assert P.show(v["cost_insurance"], P.PCT) == "n/m"


def test_the_cost_lines_have_their_own_saved_copies():
    assert P.COST_CACHE != sf.CACHE and sf.OWN in P.COST_KEEP
    assert "LaborAndRelatedExpense" not in mb.KEEP_TAGS       # the model's saved numbers are left alone
    trimmed = sf._trim({"facts": {"us-gaap": {"LaborAndRelatedExpense": 1, "Revenues": 2}, "xpo": {"Fuel": 3}}},
                       P.COST_KEEP)
    assert trimmed["facts"] == {"us-gaap": {"LaborAndRelatedExpense": 1}, "xpo": {"Fuel": 3}}


def test_kpis_are_read_from_the_release_without_ai(cache):
    doc, kpis = _reading(cache)
    answer = P.read_automatically(doc, kpis)
    got = {k.key: k for k in P.check_reading(answer, doc, kpis)}
    assert got["tonnage_per_day"].ok and got["tonnage_per_day"].value == 34212
    assert got["shipments_per_day"].ok and got["shipments_per_day"].value == 52200   # 52.2K
    assert got["yield"].ok and got["yield"].value == pytest.approx(26.09)
    assert got["adj_operating_ratio"].ok and got["adj_operating_ratio"].value == pytest.approx(79.9)
    assert got["tonnage_per_day"].period == "Q3 2026"
    assert "claims_ratio" not in got                         # not in the filings: left for the AI
    tips = P.kpi_tips(["XPO"], {"XPO": list(got.values())}, kpis)
    assert "Tonnage per day" in tips[[k for k, *_ in kpis].index("tonnage_per_day")][0]


def test_a_table_read_one_cell_a_line_is_read_too():
    release = ("XPO Reports Third Quarter 2026 Results\nShipments per day\n52,988\nPounds per day (thousands)\n"
               "68,494\nGross revenue per hundredweight (excluding fuel surcharges)\n$ | 26.70")
    kpis = P.operating_kpis("Trucking and logistics")
    doc = P.document("XPO", [P.Filing("earnings release filed 2026-10-30", "https://x", [release])], kpis)
    got = {k.key: k for k in P.check_reading(P.read_automatically(doc, kpis), doc, kpis) if k.ok}
    assert got["shipments_per_day"].value == 52988 and got["tonnage_per_day"].value == 68494
    assert got["yield"].text() == "$26.7"


def test_the_company_hover_is_the_start_of_item_1():
    pages = ["Table of Contents\nItem 1. Business 3\nItem 1A. Risk Factors 12",
             "PART I\nITEM 1. BUSINESS\nOverview\nXPO, Inc., together with its subsidiaries (\u201cXPO\u201d or "
             "\u201cwe\u201d), is a leading provider of freight transportation services in North America. We move "
             "goods for about 55,000 customers from 300 terminals. Our company has two reportable segments. We were "
             "incorporated in Delaware in 2011.\nItem 1A. Risk Factors\nOur business is risky."]
    got = P.business_summary(pages)
    assert got.startswith("XPO, Inc., together with its subsidiaries, is a leading provider")
    assert got.count(". ") <= 2 and "Delaware" not in got and "Risk" not in got
    assert P.business_summary(["No business section here."]) == ""
