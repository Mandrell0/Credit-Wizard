"""Milestone 10 step b: the income statement and balance sheet from the 10-Ks, and which lines to keep separate or
combine, judged against the team's model."""
import hashlib
import json
from pathlib import Path

import openpyxl

from engine import documents as D
from engine import line_help as H
from engine import segments as S
from engine import statements as T

IS_PAGE = """Co, Inc.
Consolidated Statements of Income
(In millions) 2025 2024 2023
Revenue $ 1,000 $ 900 $ 800
Salaries 400 360 320
Purchased transportation 200 180 160
Operating taxes 10 9 8
Insurance and claims 20 18 16
Depreciation and amortization expense 50 45 40
Restructuring costs 50 30 —
Transaction costs 20 40 60
Operating income 250 218 196
Interest expense 30 28 25
Net income 220 190 171"""

BS_PAGE = """Co, Inc.
Consolidated Balance Sheets
(In millions) 2025 2024
Cash and cash equivalents $ 100 $ 90
Accounts receivable 150 140
Goodwill 300 300
Identifiable intangible assets 50 60
Total assets $ 600 $ 590
Long-term debt 250 260
Accrued expenses 80 70
Other current liabilities 10 9
Total equity 260 251
Total liabilities and equity $ 600 $ 590"""


def doc():
    pages = [D.Page(1, "Cover page", "Cover page" * 20), D.Page(2, IS_PAGE, IS_PAGE), D.Page(3, BS_PAGE, BS_PAGE)]
    return D.Document(name="Co 2025 10-K.pdf", fingerprint="f2025", doc_type="10k", date=None, pages=pages,
                      reader="test")


def items_from(page_text, page, kind, years):
    out = []
    for line in page_text.splitlines()[3:]:
        *label, = line.split()
        nums = []
        while label and (label[-1].replace(",", "").isdigit() or label[-1] in ("—", "$")):
            tok = label.pop()
            if tok != "$":
                nums.insert(0, 0.0 if tok == "—" else float(tok.replace(",", "")))
        out.append({"segment": "Total", "item": " ".join(label), "kind": kind, "unit": "$ millions",
                    "values": {str(y): v for y, v in zip(years, nums)}, "sources": [{"page": page, "quote": line}]})
    return out


def reading():
    items = items_from(IS_PAGE, 2, "income_statement", (2025, 2024, 2023)) + \
        items_from(BS_PAGE, 3, "balance_sheet", (2025, 2024))
    ans = {"company": "Co", "units": "millions of US dollars", "years": [2025, 2024, 2023], "segments": [],
           "items": items}
    return S.check_reading(ans, doc())


def model(tmp_path, rows):
    """A model in $000s with actual years 2023-2025."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Model"
    ws.append(["", "Fiscal year", 2023, 2024, 2025, 2026])
    for r in rows:
        ws.append(["", *r])
    p = tmp_path / "model.xlsx"
    wb.save(p)
    return p


def by_item(calls):
    return {c.item: c for c in calls}


def test_the_ai_file_holds_the_statement_pages():
    text = S.reading_file(doc())
    assert "Consolidated Statements of Income" in text and "Consolidated Balance Sheets" in text
    assert "income_statement" in text and "balance_sheet" in text                 # the instructions ask for them
    assert S.PROMPT_VERSION >= 2


def test_statement_lines_are_checked_and_kept_apart_from_the_segment_numbers():
    rd = reading()
    assert all(i.checked for i in rd.items)
    assert S.combine([rd]).lines == []                                            # not segment lines
    st = T.collect([rd])
    assert [x.item for x in st.of(T.IS)][:2] == ["Revenue", "Salaries"]
    assert "Total assets equal total liabilities and equity in every year." in st.checks
    assert "Revenue less the costs gives operating income in every year." in st.checks
    roles = {x.item: x.role for x in st.lines}
    assert roles["Restructuring costs"] == "one_off" and roles["Long-term debt"] == "debt"
    assert roles["Operating income"] == "subtotal" and roles["Salaries"] == "operating_cost"


def test_calls_follow_size_and_what_a_lender_needs(tmp_path):
    p = model(tmp_path, [
        ["Revenue", 800000, 900000, 1000000, 1100000],
        ["Salaries", 320000, 360000, 400000, 0],
        ["Purchased transportation", 160000, 180000, 200000, 0],
        ["Other operating costs", 24000, 27000, 30000, 0],                          # taxes + insurance
        ["D&A", 40000, 45000, 50000, 0],
        ["Special items", 60000, 70000, 70000, 0],                                     # restructuring + transaction
        ["Insurance and claims", 16000, 18000, 20000, 0],                           # small, on its own row
    ])
    calls = by_item(T.calls(T.collect([reading()]), p))
    assert calls["Revenue"].call == "Keep it separate ✓" and "grew" in calls["Revenue"].behaviour
    assert calls["Salaries"].call == "Keep it separate ✓"
    assert calls["Interest expense"].call == "Keep it separate: split it out"      # a lender needs it; not in model
    assert calls["Restructuring costs"].call == "Combine it ✓" and "Transaction costs" in calls[
        "Restructuring costs"].in_model
    assert calls["Operating taxes"].call == "Combine it ✓"
    assert calls["Insurance and claims"].call == "Could be combined (optional)"
    assert calls["Cash and cash equivalents"].call.startswith("Keep it separate")
    assert calls["Goodwill"].call.startswith("Combine it")
    assert "Operating income" not in calls                                         # subtotals are left out
    assert calls["Salaries"].source.startswith("Co 2025 10-K.pdf, p.2")


def test_a_later_filing_line_with_another_name_is_the_same_line():
    st = T.collect([reading()])
    assert T._name("Retained earnings (accumulated deficit)") == "Retained earnings"
    assert len([x for x in st.lines if x.item == "Revenue"]) == 1


def test_the_model_is_never_changed(tmp_path):
    p = model(tmp_path, [["Revenue", 800000, 900000, 1000000, 1100000]])
    before = hashlib.sha256(p.read_bytes()).hexdigest()
    T.calls(T.collect([reading()]), p)
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before


def xpo():
    root = Path(__file__).resolve().parent.parent / "fixtures" / "segments"
    readings = []
    for f in sorted((root / "docs").glob("*.json")):
        d = D.load(root / "docs", f.stem)
        readings.append(S.check_reading(json.loads((root / f"{Path(d.name).stem}.json").read_text("utf-8")), d))
    return T.collect(readings), root.parent.parent / "XPO_CREDIT_Underwriting_Model Base.xlsx"


def test_the_xpo_sample_statements_and_calls():
    st, model_file = xpo()
    assert st.years == [2021, 2022, 2023, 2024, 2025] and not st.problems and len(st.checks) == 2
    calls = by_item(T.calls(st, model_file))
    assert calls["Salaries, wages and employee benefits"].call == "Keep it separate ✓"
    assert "folded in" in calls["Salaries, wages and employee benefits"].in_model
    for small in ("Operating taxes and licenses", "Insurance and claims", "Restructuring costs",
                  "Transaction and integration costs", "Identifiable intangible assets"):
        assert calls[small].call == "Combine it ✓", small
    assert calls["Long-term debt"].call == "Keep it separate ✓"
    assert calls["Interest expense"].call == "Keep it separate ✓"
    for catch_all in ("Other current assets", "Other current liabilities"):
        assert calls[catch_all].call == "Keep it separate ✓", catch_all
    assert calls["Purchased transportation"].behaviour.startswith("27% in 2021")


def test_the_xpo_layout_says_what_each_line_goes_into_and_how_to_project_it():
    st, model_file = xpo()
    groups = T.layout(st, model_file)
    g = {x.name: x for x in groups}
    sal = g["Salaries, wages and employee benefits"]
    assert sal.kind == T.COMBINED and [m.item for m, _ in sal.members] == [
        "Salaries, wages and employee benefits", "Operating taxes and licenses", "Insurance and claims",
        "Gains on sales of property and equipment"]
    assert sal.values()[2025] == 3424 + 83 + 167 - 17 and sal.agrees and "row 23" in sal.model
    assert sal.method == "Cost build" and sal.fit == "best" and "Segment analysis" in sal.read.text
    special = g["Special items"]
    assert special.new_name and special.agrees
    assert special.ways.simple == "zero" and special.method == "% of revenue" and special.fit == "best"
    assert {m.item for m, _ in special.members} >= {"Restructuring costs", "Transaction and integration costs"}
    assert [m.item for m, _ in g["Other income"].members] == ["Other income", "Debt extinguishment loss"]
    assert g["Goodwill and intangible assets"].values()[2025] == 1547 + 311
    assert g["Long-term debt"].kind == T.KEEP and g["Long-term debt"].method == "Debt schedule"
    ar = g["Accounts receivable"]
    assert ar.method == "Days receivable (DSO)" and ar.ways.simple == "grow_revenue" and ar.ways.recommended == "accurate"
    assert ar.read.text == "Days receivable × revenue ÷ 365" and ar.fit == "best"
    assert g["Accounts payable"].method == "Days payable (DPO)" and g["Accounts payable"].fit == "best"
    assert g["Property and equipment"].method == "PP&E schedule" and g["Property and equipment"].fit == "best"
    assert g["Retained earnings"].method == "Retained earnings schedule"
    assert g["Revenue"].read.way == "revenue_build" and g["Revenue"].fit == "best"
    assert g["Interest expense"].read.way == "debt_schedule" and g["Income tax provision"].read.way == "tax_avg"
    assert g["Other income"].read.way == "zero" and g["Other income"].fit == "other"
    lease = g["Operating lease assets"]                          # little growth: hold flat; the model grows them
    assert lease.ways.recommended == "simple" and lease.read.way == "grow_rate" and lease.fit == "other"
    assert all(x.ways and x.ways.why for x in groups)
    assert sum(x.fit == "best" for x in groups) == 22
    assert g["Loss from discontinued operations, net of taxes"].kind == T.LEAVE
    assert g["Loss from discontinued operations, net of taxes"].method == "Zero it out"
    equity = g["Paid-in capital and other equity"]
    assert not equity.agrees and "optional" in equity.notes["Additional paid-in capital"]
    assert [x.name for x in groups if not x.agrees] == ["Paid-in capital and other equity"]
    names = [x.name for x in groups if x.statement == T.IS]
    assert names.index("Revenue") < names.index("Special items") < names.index("Interest expense")


def test_every_xpo_line_has_a_plain_english_explanation():
    st, model_file = xpo()
    for g in T.layout(st, model_file):
        assert H.explain(g.name, g.role), g.name
        for m, _ in g.members:
            assert H.explain(m.item, m.role), m.item
    assert "other carriers" in H.explain("Purchased transportation")
    assert "lawsuits" in H.explain("Pre-Con-way acquisition environmental matter")     # not a deal cost
    assert "pensions" in H.explain("Employee benefit obligations")                     # not salaries
    assert "Assets of businesses" in H.explain("Current assets of discontinued operations")
    assert H.explain("Some new line", "debt") == "Money borrowed that must be repaid."


def test_the_projection_ways_read_the_formulas_of_a_model(tmp_path):
    """The reader names what a projected cell does: days, a share of revenue, growth, flat, a schedule."""
    import openpyxl
    from engine import projection_ways as W
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Model"
    for r, row in enumerate([["Revenue", 100, "=B1*(1+C10)"], ["Cost of sales", -60, "=-C1*C11"],
                             ["Accounts receivable", 12, "=C12*C1/365"], ["Accounts payable", 8, "=-C13*C2/365"],
                             ["Goodwill", 50, "=B5"], ["Other assets", 5, "=B6*(1+C10)"],
                             ["Restructuring", -2, 0], ["Debt", 200, "=B8*(1+$C$14)"]], start=1):
        for c, v in enumerate(row, start=1):
            ws.cell(r, c, v)
    for r, lab in [(10, "Revenue growth"), (11, "Cost of sales % of revenue"), (12, "Days receivable"),
                   (13, "Days payable"), (14, "Debt growth")]:
        ws.cell(r, 1, lab)
    want = {3: "days_sales", 4: "days_payable", 5: "flat", 6: "grow_revenue", 7: "zero", 8: "grow_rate"}
    for row, way in want.items():
        assert W.read_projection(wb, "Model", row, 3).way == way, row
    assert W.read_projection(wb, "Model", 1, 3).way == "growth"
    receivables = W.ways_for("receivables", "Accounts receivable", {2024: 10, 2025: 12}, {})
    assert receivables.best == "days_sales" and "days sales outstanding" in receivables.why
    assert W.matches(W.Read("grow_revenue", ""), receivables) == "other"
    assert W.ways_for("goodwill", "Goodwill", {}, {}).accurate is None
    sga = W.ways_for("operating_cost", "Selling, general and administrative", {2025: 10}, {"revenue": {2025: 100}})
    assert sga.recommended == "simple" and sga.best == "pct_revenue"
