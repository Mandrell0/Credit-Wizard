"""A company that says "sales" instead of "revenue" and reports segment operating income (as AMETEK does): its sales by
product reach the AI and the revenue build, and its D&A is added back once in the cost build."""
from engine import cost_build as C
from engine import documents as D
from engine import segment_build as B
from engine import segments as S

PRODUCTS = """Major Products and Services
The Company's major products and services in the reportable segments were as follows for the year ended December 31:
2025
Instruments $3,464 $ - $3,464
Aerospace 1,455 732 2,187
Automation - 1,750 1,750
2024
Instruments $3,233 $ - $3,233
Aerospace 1,427 624 2,051
Automation - 1,657 1,657
2023
Instruments $3,268 $ - $3,268
Aerospace 1,356 588 1,944
Automation - 1,385 1,385"""


def doc(text=PRODUCTS):
    texts = ["Cover page " * 10, text, "Timing of sales " * 10, "Another page " * 10, "The last page " * 10]
    return D.Document(name="Co 10-K", fingerprint="f", doc_type="10k", date=None, reader="test",
                      pages=[D.Page(n + 1, t, t) for n, t in enumerate(texts)])


def line(seg, item, kind, *values):                              # newest year first: 2025, 2024, 2023
    vals = dict(zip((2025, 2024, 2023), values))
    return S.Line(seg, item, kind, "$ millions", vals, {y: ("Co 10-K", 2, item) for y in vals})


def history(extra=(), drop=()):
    lines = [line("EIG", "Net sales", "revenue", 4919, 4660, 4624),
             line("EIG", "Revenue: Products over time", "revenue_part", 1024, 921, 793),
             line("EIG", "Revenue: Products at a point in time", "revenue_part", 3895, 3739, 3831),
             line("EIG", "Revenue: United States", "revenue_part", 2562, 2303, 2377),
             line("EIG", "Revenue: Europe", "revenue_part", 2357, 2357, 2247),
             line("EIG", "Revenue: Instruments", "revenue_part", 3464, 3233, 3268),
             line("EIG", "Revenue: Aerospace", "revenue_part", 1455, 1427, 1356),
             line("EIG", "Cost of sales", "cost", 2919, 2728, 2819),
             line("EIG", "Selling expense", "cost", 553, 504, 494),
             line("EIG", "Segment Operating Income", "profit", 1447, 1428, 1311),
             line("EIG", "Depreciation", "other", 78, 71, 77),
             line("EIG", "Amortization", "other", 187, 173, 172),
             line("Corporate", "Corporate G&A", "cost", 116, 105, 100),
             line("Corporate", "Depreciation", "other", 6, 6, 5),
             line("Total", "Net sales", "revenue", 4919, 4660, 4624),
             line("Total", "Segment Operating Income", "profit", 1447, 1428, 1311)]
    lines = [x for x in lines if x.item not in drop] + list(extra)
    return S.History("Co", "$ millions", [2023, 2024, 2025], ["EIG"], lines)


def test_the_page_with_sales_by_product_reaches_the_ai():
    assert 2 in S.relevant_pages(doc()) and "Instruments $3,464" in S.reading_file(doc())
    assert 2 not in S.relevant_pages(doc("We review net sales by product every month."))        # only a mention


def test_a_reading_made_without_that_page_is_offered_again(tmp_path):
    old = {"prompt_version": S.PROMPT_VERSION, "answer": {"items": [{"kind": "revenue"}]}}
    assert S.thin(old, doc()) and not S.thin(old, doc("no such table"))
    assert not S.thin({**old, "answer": {"items": [{"kind": "revenue_part"}]}}, doc())
    S.save_reading(tmp_path, "f", old["answer"])
    assert not S.thin(S.load_reading(tmp_path, "f"), doc())                                    # read with it: not again


def test_the_revenue_build_uses_the_product_split_of_several():
    a = B.build(history())                                    # one reported segment: each of its product lines gets a build
    assert [s.name for s in a.segments] == ["Instruments", "Aerospace"] and a.joined.name == "EIG"
    assert a.total == a.joined.revenue and a.total[2025] == 4919
    named = [S.Line(x.segment, x.item.replace("Revenue:", "Revenue by product:") if "Instr" in x.item or "Aero" in x.item
                    else x.item, x.kind, x.unit, x.values, x.sources) for x in history().lines]
    h = history()
    h.lines = named
    assert [s.name for s in B.build(h).segments] == ["Instruments", "Aerospace"]
    a = B.build(h)
    assert [s.name for s in C.build(h, a).segments] == ["EIG", "Corporate"]                    # its costs are given once


def test_operating_income_becomes_ebitda_with_the_d_and_a_added_back_once():
    h = history()
    c = C.build(h, B.build(h))
    eig, corp = c.segments
    assert eig.ebitda[2025] == 1447 + 78 + 187 and eig.da[2025] == 78 + 187
    assert abs(eig.operating_ratio[2025] - (1 - 1447 / 4919)) < 1e-9                             # the 10-K's own margin
    assert corp.ebitda[2025] == -(116 - 6) == corp.ebitda[2026]
    total = c.total("Adjusted EBITDA")
    assert total[2025] == 1447 + 265 - 110 and abs(total[2026] / total[2025] - 1) < 0.15        # no jump into the projections
    assert "added back" in eig.how
    assert {x.item for x in h.lines} == {x.item for x in history().lines}                       # the 10-K's lines are kept
    for simple in (True, False):
        s = C.build(h, B.build(h), simple=simple).segments[0]
        assert abs(s.ebitda[2026] - c.segments[0].ebitda[2026]) < 0.02 * s.ebitda[2026]


def test_a_company_that_reports_ebitda_is_left_alone():
    h = history([line("EIG", "Adjusted EBITDA", "profit", 1712, 1672, 1560)], drop=("Segment Operating Income",))
    assert C.to_ebitda(h) is h


def test_d_and_a_shown_as_a_cost_is_not_taken_out_twice():
    h = history([line("EIG", "Depreciation and amortization", "cost", 265, 244, 249),
                 line("EIG", "Cost of sales", "cost", 2654, 2484, 2570)],
                drop=("Cost of sales", "Depreciation", "Amortization"))
    s = C.build(h, B.build(h)).segments[0]
    assert s.ebitda[2025] == 1447 + 265 and C.DA_INSIDE not in s.costs and "Depreciation and amortization" not in s.costs
