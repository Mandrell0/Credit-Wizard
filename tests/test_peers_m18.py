"""Milestone 18 B: the competitor table's new KPIs, one line each, parents and hovers, the industry cost lines
(standard and company-own SEC tags), the company profiles and the operating KPIs read without AI. No network."""
import datetime as dt
import json
from pathlib import Path

import pytest

from engine import company_profile as CP
from engine import model_build as mb
from engine import peer_kpis as K
from engine import peers as P
from engine import sec_facts as sf

FIXTURES = Path(__file__).parent / "fixtures"
TRUCKING = "Trucking and logistics"
YEARS = ["2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"]


def fake_build(ltm: bool = True, **over) -> mb.Build:
    """A made-up company ($000s, the template's signs): four fiscal years and the last 12 months to 2026-09-30."""
    cols = mb._cols(YEARS)
    hist = {"revenue": dict(zip(cols, [800_000.0, 900_000.0, 950_000.0, 1_000_000.0]))}
    last = {"revenue": 1_100_000.0, "ebit": 150_000.0, "dna": 50_000.0, "addbacks": 10_000.0, "sbc": 5_000.0,
            "capex": -60_000.0, "cfo": 160_000.0, "st_debt": 20_000.0, "revolver": 30_000.0, "lt_debt": 350_000.0,
            "cash": 100_000.0, "int_expense": -24_000.0, "cogs": -700_000.0, "sga": -150_000.0, "equity": 400_000.0,
            "dividends": -20_000.0, "buybacks": -30_000.0, "receivables": 121_000.0, "inventory": 0.0}
    last.update(over)
    for k, v in last.items():
        if k != "revenue":                                     # the fiscal year's revenue stays $1,000mm
            hist.setdefault(k, {})[cols[-1]] = v
        if ltm:
            hist[k][mb.LTM] = v
    return mb.Build("Acme Freight, Inc.", "ACME", "1", YEARS, "2026-09-30" if ltm else YEARS[-1], hist, {}, [], {},
                    [], "", {}, "")


# ------------------------------------------------------------------------------------------------ the new KPIs

def test_the_new_credit_kpis_come_from_the_build():
    f = P.figures(fake_build())
    v = f.values
    debt = 20 + 30 + 350
    assert v["roc"] == pytest.approx(150 / (debt + 400))                     # EBIT / (debt + equity)
    assert v["interest_rate"] == pytest.approx(24 / debt)                    # interest / debt
    assert v["payout_pct_fcf"] == pytest.approx((20 + 30) / (160 - 60))      # (dividends + buybacks) / FCF
    assert v["capex_dna"] == pytest.approx(60 / 50)
    assert v["revenue_cagr3"] == pytest.approx((1000 / 800) ** (1 / 3) - 1)  # last 3 fiscal years
    assert v["dso"] == pytest.approx(121 / 1100 * 365)                       # receivables / revenue x 365
    assert v["net_debt"] == pytest.approx(debt - 100)
    assert P.show(v["dso"], P.DAYS) == "40 days"
    assert f.details["net_debt"] == "Debt (excl. leases) $400mm less cash $100mm"
    assert f.details["payout_pct_fcf"] == "Dividends $20mm + buybacks $30mm"


def test_kpis_that_cannot_be_worked_out_show_nm():
    f = P.figures(fake_build(cfo=40_000.0, receivables=0.0, equity=-500_000.0, dna=0.0))
    v = f.values
    assert v["payout_pct_fcf"] is None and "negative" in f.details["payout_pct_fcf"]     # FCF below zero
    assert v["dso"] is None and v["roc"] is None and v["capex_dna"] is None
    assert P.show(v["roc"], P.PCT) == "n/m"


def test_ranks_cover_the_new_kpis():
    rows = [P.figures(fake_build()), P.figures(fake_build(receivables=50_000.0, int_expense=-40_000.0))]
    got = {r["key"]: r for r in P.table_rows(rows, TRUCKING)}
    assert got["dso"]["rank"] == "2nd of 2"                    # slower to collect than the other one
    assert got["interest_rate"]["rank"] == "1st of 2"          # pays the lower rate
    assert got["roc"]["rank"] == "1st of 2" and got["capex_dna"]["rank"] == ""


# ------------------------------------------------------------------------------------------------ one line each

def test_one_ebitda_one_net_debt_and_one_leverage_line():
    keys = [k for k, *_ in P.metrics(TRUCKING)]
    labels = [label for _, label, *_ in P.metrics(TRUCKING)]
    assert "adj_ebitda" in keys and "ebitda" not in keys
    assert "net_debt" in keys and "debt" not in keys and "cash" not in keys
    assert "net_lev" in keys and "gross_lev" not in keys
    assert sum("EBITDA ($mm)" in lab for lab in labels) == 1
    assert len(keys) == len(set(keys))                         # no line twice
    f = P.figures(fake_build())
    assert f.values["ebitda"] == pytest.approx(200) and f.values["gross_lev"] is not None   # kept for hovers
    assert "Debt / Adj. EBITDA (before cash)" in f.details["net_lev"]


@pytest.mark.parametrize("industry", sorted(set(P.INDUSTRY_STATEMENT) | set(K.INDUSTRY_COSTS)) + [None])
def test_every_line_has_a_hover_and_a_parent_shown_above_it(industry):
    rows = P.table_rows([P.figures(fake_build())], industry)
    seen = set()
    for r in rows:
        assert r["hover"], r["key"]
        if r["key"] != "period":
            assert any(w in r["hover"].lower() for w in ("better", "ranked")), r["key"]   # which way is better
        assert r["parent"] is None or r["parent"] in seen, (r["key"], r["parent"])     # indented under it
        seen.add(r["key"])
    parents = {r["key"]: r["parent"] for r in rows}
    assert parents["adj_margin"] == "adj_ebitda" and parents["fcf_margin"] == "fcf"
    assert parents["revenue_growth"] == "revenue" and parents["net_lev"] == "net_debt"
    assert all(parents[k] == "revenue" for k, *_ in K.cost_lines(industry))


def test_metric_info_holds_label_parent_and_hover_for_every_line():
    for key, label, *_ in P.metrics(TRUCKING) + P.metrics("Airlines") + P.metrics("Oil and gas"):
        lab, parent, hover = P.METRIC_INFO[key]
        assert lab == label and hover
    assert P.METRIC_INFO["adj_margin"][1] == "adj_ebitda"
    notes = " ".join(P.HOVER.values())                         # the old notes live in the hovers now
    for words in ("EBIT + D&A + one-off charges + stock pay", "finances its equipment with notes or leases",
                  "excluding operating and finance leases", "Bloomberg", "(Adj. EBITDA - capex) ÷ interest"):
        assert words in notes


def test_warnings_are_only_real_problems():
    assert P.warnings(P.figures(fake_build())) == []
    b = fake_build(revenue=100_000.0)                          # revenue smaller than Adj. EBITDA
    assert any("revenue looks incomplete" in w for w in P.warnings(P.figures(b)))


# ------------------------------------------------------------------------------------------------ cost lines

def _fact(val, start, end, form="10-K", filed="2026-02-10"):
    return {"val": val, "start": start, "end": end, "form": form, "filed": filed, "accn": "x", "fp": "FY"}


def _raw():
    """A feed with a standard labor tag, the company's own fuel and purchased transportation tags, and an
    accrued-salaries balance that is not a cost."""
    year = ("2025-01-01", "2025-12-31")
    return {"cik": 1, "entityName": "Acme Freight, Inc.", "facts": {
        "us-gaap": {"LaborAndRelatedExpense": {"units": {"USD": [_fact(450_000_000, *year)]}}},
        "acme": {
            "FuelAndFuelTaxes": {"units": {"USD": [_fact(110_000_000, *year)]}},
            "FuelSurchargeRevenue": {"units": {"USD": [_fact(150_000_000, *year)]}},
            "PurchasedTransportation": {"units": {"USD": [_fact(90_000_000, *year)]}},
            "PurchasedTransportationLinehaul": {"units": {"USD": [_fact(40_000_000, *year)]}},
            "AccruedSalariesAndWages": {"units": {"USD": [{"val": 30_000_000, "end": "2025-12-31", "form": "10-K",
                                                           "filed": "2026-02-10"}]}},
        }}}


def test_the_kpi_cache_keeps_the_cost_tags_and_the_companys_own_by_their_words():
    assert "LaborAndRelatedExpense" in K.KEEP and "FuelCosts" in K.KEEP
    assert "PurchasedTransportation" in K.KEEP and "SalariesWagesAndEmployeeBenefits" in K.KEEP
    assert "AccruedSalariesAndWages" not in K.KEEP and "FuelSurchargeRevenue" not in K.KEEP
    assert "Revenues" not in K.KEEP
    json.dumps(sorted(K.KEEP))                                 # sec_facts.load saves the list
    trimmed = sf._trim(_raw(), K.KEEP)
    assert set(trimmed["facts"]["acme"]) == {"FuelAndFuelTaxes", "PurchasedTransportation",
                                             "PurchasedTransportationLinehaul"}


def test_cost_lines_use_standard_tags_then_the_companys_own(tmp_path):
    saved = {"fetched": dt.date.today().isoformat(), "raw": sf._trim(_raw(), K.KEEP), "keep": sorted(K.KEEP)}
    (tmp_path / f"{1:010d}.json").write_text(json.dumps(saved), encoding="utf-8")
    facts, msg = K.load_facts(1, fetch=False, cache=tmp_path)
    assert facts is not None and facts.has("acme:FuelAndFuelTaxes")
    b = fake_build(ltm=False)                                  # no 10-Q: the fiscal year, revenue $1,000mm
    f = K.add_costs(P.figures(b), b, facts, TRUCKING)
    v = f.values
    assert v["labor_pct"] == pytest.approx(0.45)               # standard tag
    assert v["fuel_pct"] == pytest.approx(0.11)                # acme:FuelAndFuelTaxes (the surcharge is revenue)
    assert v["purchased_transport_pct"] == pytest.approx(0.09)  # the total, not its linehaul part
    assert v["insurance_claims_pct"] is None and v["rent_pct"] is None
    assert "LaborAndRelatedExpense" in f.details["labor_pct"]
    cells = {r["key"]: r["cells"][0] for r in P.table_rows([f], TRUCKING)}
    assert cells["labor_pct"] == "45.0%" and cells["rent_pct"] == "n/m"   # a line not tagged shows n/m
    assert [k for k, *_ in K.cost_lines("Airlines")] == ["fuel_pct", "labor_pct", "rent_pct"]
    assert K.cost_lines("Something new") == [("labor_pct", K.COST_LINES["labor_pct"][0], "pct", "")]


def test_no_cost_facts_means_nm():
    b = fake_build()
    f = K.add_costs(P.figures(b), b, None, TRUCKING)
    assert all(f.values[k] is None for k, *_ in K.cost_lines(TRUCKING))


# ------------------------------------------------------------------------------------------------ company profiles

TENK = (FIXTURES / "tenk_business_sample.txt").read_text(encoding="utf-8")


def test_the_profile_is_the_start_of_item_1_without_boilerplate():
    text = CP.profile_from_text(TENK)
    assert text.startswith("Acme Freight, Inc. is a less-than-truckload carrier")
    assert "The company operates 210 service centers" in text and "the company also provides" in text
    assert "through its logistics segment" in text
    assert "the company had approximately 14,000 employees" in text
    for gone in ("forward-looking", "refer to", "website", "Risk Factors", "We ", " our "):
        assert gone not in text
    assert len(CP._sentences(text)) == 3                       # 2-3 sentences
    assert CP.profile_from_text("No business section here.") == ""


def test_describe_reads_the_latest_10k_once_and_saves_it(tmp_path):
    cik, cache, path = 1234, tmp_path / "sec", tmp_path / "profiles.json"
    d = cache / str(cik)
    (d / "000123426000001").mkdir(parents=True)
    sub = {"name": "ACME FREIGHT INC", "filings": {"recent": {
        "form": ["8-K", "10-K"], "filingDate": ["2026-10-29", "2026-02-10"],
        "accessionNumber": ["0001234-26-000002", "0001234-26-000001"], "primaryDocument": ["x.htm", "acme-10k.htm"],
        "items": ["2.02", ""], "reportDate": ["2026-10-29", "2025-12-31"]}}}
    (d / "submissions.json").write_text(json.dumps(sub), encoding="utf-8")
    html = "<html><body>" + "".join(f"<p>{ln}</p>" for ln in TENK.splitlines()) + "</body></html>"
    (d / "000123426000001" / "acme-10k.htm").write_text(html, encoding="utf-8")
    text = CP.describe(cik, fetch=False, path=path, cache=cache)
    assert text.startswith("Acme Freight, Inc. is a less-than-truckload carrier")
    saved = json.loads(path.read_text(encoding="utf-8"))[str(cik)]
    assert saved["accession"] == "000123426000001" and saved["text"] == text
    (d / "000123426000001" / "acme-10k.htm").unlink()          # the saved text is used from now on
    assert CP.describe(cik, fetch=False, path=path, cache=cache) == text
    assert CP.describe(999, fetch=False, path=path, cache=cache) == ""     # nothing saved, nothing on SEC


# ------------------------------------------------------------------------------------------------ operating KPIs

RELEASE = (FIXTURES / "earnings_release_sample.txt").read_text(encoding="utf-8")


def test_operating_kpis_are_read_from_the_release_without_ai():
    got = K.read_operating_kpis(RELEASE, TRUCKING)
    assert got["tonnage_per_day"] == (31904, "Q3 2026", "Tonnage per workday (tons) (1) | 31,904")
    assert got["shipments_per_day"][0] == 28447                # the table, not "increased 2.3%"
    assert got["weight_per_shipment"][0] == 2243
    assert got["yield"][:2] == (34.17, "Q3 2026")              # excluding fuel, not including it
    assert "excluding fuel" in got["yield"][2]
    assert got["adj_operating_ratio"][0] == 83.9               # the adjusted line, not 40 basis points
    assert set(got) == {"tonnage_per_day", "shipments_per_day", "weight_per_shipment", "yield",
                        "adj_operating_ratio"}
    assert [k for k, *_ in K.missing(got, TRUCKING)] == ["claims_ratio"]   # only this goes to the AI


def test_changes_footnotes_and_years_are_not_taken_as_the_kpi():
    text = ("Third quarter 2026: load factor was down 1.2 points.\nLoad factor (2) increased 1.5% to 84.6% in "
            "2026.\nAvailable seat miles (millions) | 2026 | 31,250 | 29,800")
    got = K.read_operating_kpis(text, "Airlines")
    assert got["load_factor"][0] == 84.6
    assert got["asm"][0] == 31250
    assert "rasm" not in got and K.find_period(text) == "Q3 2026"


def test_the_latest_period_is_found():
    assert K.find_period("Results for the fourth quarter of fiscal 2025 and Q1 2026") == "Q1 2026"
    assert K.find_period("For the three months ended June 30, 2026") == "three months ended June 30, 2026"
    assert K.find_period("nothing here") == ""


def test_automatic_readings_fit_the_kpi_table_with_their_quote():
    filings = [P.Filing("earnings release filed 2026-10-29", "https://www.sec.gov/x", RELEASE.split("Operating "
                                                                                                    "Statistics"))]
    found, rest = K.auto_readings(filings, TRUCKING)
    by = {k.key: k for k in found}
    k = by["tonnage_per_day"]
    assert k.ok and k.text() == "31,904" and k.period == "Q3 2026"
    assert k.sources[0] == {"page": 2, "quote": "Tonnage per workday (tons) (1) | 31,904",
                            "check": "found automatically", "from": "earnings release filed 2026-10-29"}
    assert by["yield"].text() == "$34.17" and by["adj_operating_ratio"].text() == "83.9%"
    assert [r[0] for r in rest] == ["claims_ratio"]
    heads, rows = P.kpi_table(["ACME"], {"ACME": found}, P.operating_kpis(TRUCKING))
    cells = dict(rows)
    assert cells["Shipments per day"] == ["28,447 (Q3 2026)"] and cells["Cargo claims ratio"] == ["n/d"]
