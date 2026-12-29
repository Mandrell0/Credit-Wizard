"""The last twelve months in the builds: the 10-K's year + the 10-Q's months so far - the same months a year earlier."""
import io

import openpyxl
import pytest

from engine import build_excel as X
from engine import cost_build as C
from engine import documents as D
from engine import ltm as L
from engine import segment_build as B
from engine import segments as S
from test_sales_by_product import history, line

ROWS = {("EIG", "Net sales", "revenue"): (4028, 3550), ("EIG", "Revenue: Instruments", "revenue_part"): (2877, 2463),
        ("EIG", "Revenue: Aerospace", "revenue_part"): (1151, 1087), ("Total", "Net sales", "revenue"): (4028, 3550),
        ("EIG", "Cost of sales", "cost"): (2410, 2106), ("EIG", "Selling expense", "cost"): (468, 393),
        ("EIG", "Segment Operating Income", "profit"): (1150, 1051), ("EIG", "Depreciation", "other"): (58, 57),
        ("EIG", "Amortization", "other"): (159, 137), ("Corporate", "Corporate G&A", "cost"): (92, 83),
        ("Corporate", "Depreciation", "other"): (5, 4)}


def quote(k, v):
    return f"{k[0]} {k[1]} {v[0]:,} {v[1]:,}"


def tenq(rows=ROWS, day="2026-09-30"):
    text = "15. Segment Information\n" + "\n".join(quote(k, v) for k, v in rows.items())
    pages = [D.Page(1, "Cover page " * 9, "Cover page " * 9), D.Page(2, text, text)]
    return D.Document(name="Co 10-Q", fingerprint="q" * 20, doc_type="10q", date=day, pages=pages, reader="test")


def tenk(day="2025-12-31"):
    return D.Document(name="Co 10-K", fingerprint="k" * 20, doc_type="10k", date=day, pages=[D.Page(1, "x", "x")], reader="test")


def reading(rows=ROWS):
    items = [{"segment": k[0], "item": k[1], "kind": k[2], "unit": "$ millions", "values": {"2026": v[0], "2025": v[1]},
              "sources": [{"page": 2, "quote": quote(k, v)}]} for k, v in rows.items()]
    return S.check_reading({"units": "$ millions", "years": [2026, 2025], "segments": ["EIG"], "items": items}, tenq(rows))


def ltm(rows=ROWS, h=None, **kw):
    return L.columns(h or history(), reading(rows), "2026-09-30", 9, **kw)


def test_the_quarter_that_follows_the_10k_is_used():
    old, new = tenq(day="2026-03-31"), tenq(day="2026-09-30")
    assert L.quarter_for([tenk("2023-12-31"), tenk()], [old, new])[1] is new
    assert L.quarter_for([tenk()], [tenq(day="2025-09-30")])[1] is None                     # before the 10-K
    assert L.quarter_for([tenk("2023-12-31")], [new])[1] is None                            # years after it
    assert [L.months_between("2025-12-31", d) for d in ("2026-03-31", "2026-06-30", "2026-09-30")] == [3, 6, 9]
    assert L.months_between("2025-09-27", "2025-12-27") == 3                                # a 52-week year


def test_the_file_asks_for_the_year_to_date_columns_and_the_10ks_names():
    t = L.quarter_file(tenq(), 9, history())
    assert "nine months ended September 30, 2026" in t and "Never use the three-month columns" in t
    assert "- EIG | Selling expense | cost" in t and "EIG Cost of sales 2,410 2,106" in t
    assert "three-month columns" not in L.quarter_file(tenq(day="2026-03-31"), 3)           # the only ones in a first quarter


def test_every_line_is_the_year_plus_this_years_months_less_last_years():
    r, v = ltm(), ltm().values
    assert r.label == "LTM 9/30/26" and not r.notes and not r.cost_notes
    assert v[("Instruments", "Instruments revenue")] == 3464 + 2877 - 2463 and v[("All", "Total revenue")] == 4919 + 4028 - 3550
    revenue, cogs = 4919 + 4028 - 3550, 2919 + 2410 - 2106
    assert v[("EIG", "Cost of sales")] == -cogs and abs(v[("EIG", "Cost of sales, % of revenue")] - cogs / revenue) < 1e-9
    eig = (1447 + 1150 - 1051) + (265 + 217 - 194)                                          # D&A added back
    corp = -(116 + 92 - 83) + (6 + 5 - 4)
    assert v[("EIG", "Adjusted EBITDA")] == eig and v[("All", "Adjusted EBITDA")] == eig + corp
    assert "p.2" in r.sources[("Instruments", "Instruments revenue")] and "2,877" in r.sources[("Instruments", "Instruments revenue")]
    assert not any("Growth" in k[1] for k in v)


def test_the_simple_version_and_the_projections_are_not_changed_by_it():
    h = history()
    before = B.build(h).total
    assert ltm(h=h, rsimple=True, csimple=True).values[("All", "Adjusted EBITDA")] == ltm().values[("All", "Adjusted EBITDA")]
    assert B.build(h).total == before


def test_three_month_columns_are_refused():
    k = ("EIG", "Net sales", "revenue")
    assert "three-month" in L.problem(reading({**ROWS, k: (1442, 1246)}), history(), 9, 2026)
    c = ("EIG", "Selling expense", "cost")                                                   # one cost from the wrong column
    assert "EIG: Selling expense" in L.problem(reading({**ROWS, c: (167, 140)}), history(), 9, 2026)
    assert L.problem(reading(), history(), 9, 2026) == ""
    assert "No segment revenue" in L.problem(reading({c: (468, 393)}), None, 9, 2026)


@pytest.mark.parametrize("gone", [("EIG", "Amortization", "other"), ("EIG", "Selling expense", "cost")])
def test_a_line_the_10q_leaves_out_gives_no_misleading_ebitda(gone):
    r = ltm({k: v for k, v in ROWS.items() if k != gone})
    assert ("EIG", "Adjusted EBITDA") not in r.values and ("All", "Adjusted EBITDA") not in r.values and r.cost_notes
    assert r.values[("All", "Total revenue")] == 5397


def test_split_d_and_a_joins_the_10ks_total_line():
    h = history([line("EIG", "Total depreciation and amortization", "other", 265, 244, 249)])
    assert ltm(h=h).values[("EIG", "Depreciation and amortization")] == 265 + 217 - 194


def test_the_excel_has_the_column_between_the_years_and_the_projections():
    h = history()
    a = B.build(h)
    c = C.build(h, a)
    with_, without = (openpyxl.load_workbook(io.BytesIO(X.workbook(a, c, "Co", r))) for r in (ltm(), None))
    ws = with_["Summary"]
    assert [ws.cell(5, k).value for k in range(4, 7)] == ["2025A", "LTM 9/30/26", "2026E"]
    col = {ws.cell(r, 1).value: ws.cell(r, 5).value for r in range(6, ws.max_row + 1)}
    assert col["Total revenue"] == 5397 and col["Total adjusted EBITDA"] == ltm().values[("All", "Adjusted EBITDA")]
    first = next(r for r in range(6, 30) if with_["Instruments"].cell(r, 1).value == "Instruments revenue")
    assert with_["Instruments"].cell(first, 6).value.startswith(f"=D{first}*")                     # 2026 still grows from 2025
    assert without["Summary"].cell(5, 5).value == "2026E"
