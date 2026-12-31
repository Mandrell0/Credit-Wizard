"""The company-fitted full model: the company's own 10-K lines, a cash flow built from them, and changed schedules
(XPO, its 10-K statement pages saved offline)."""
import io
import json
import subprocess
from pathlib import Path

import openpyxl
import pytest

from engine import debt_stack as ds, fred, model_build as mb, model_fit as mf, rate_outlook as ro, sec_facts as sf
from engine import sec_statements as ss
from engine import statements as T

DATA = Path(__file__).parent / "data"
PAGES = DATA / "sec_statements"


def _gather(builds: bool):
    facts = sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"])
    sofr = fred.Series(**json.loads((DATA / "sofr_history_sample.json").read_text()))
    a = c = None
    if builds:
        from test_build_excel import _built
        a, c = _built(case="base")
    outlook = ro.from_json(json.loads((DATA / "rate_outlook_sample.json").read_text()))
    return mb.gather(facts, "XPO", sofr=sofr, segments=a, costs=c, outlook=outlook), a, c


def fitted(builds: bool = True):
    b, a, c = _gather(builds)
    got = ss.annual(1166003, b.years, fetch=False, cache=PAGES)
    return mf.build(b, got, T.layout(got.statements, None), a, c,
                    stack=ds.read(1166003, fetch=False, cache=PAGES))


@pytest.fixture(scope="module")
def xpo():
    return fitted()


def test_the_10k_pages_are_read_line_by_line(xpo):
    got = xpo.got
    names = [x.item for x in got.statements.of(T.IS)]
    assert "Salaries, wages and employee benefits" in names and "Purchased transportation" in names
    assert any("Total assets" == x.item for x in got.statements.of(T.BS))
    assert got.cf["capex"] and got.cf["cfo"]                             # the cash flow page, every year
    assert all(ok for ok, _ in xpo.checks), xpo.checks                   # ties to net income and total assets


def test_each_line_gets_a_way_that_fits_it(xpo):
    way = {i.name: i.way for i in xpo.is_items}
    assert way["Revenue"] == "revenue_build"                             # the Revenue build drives revenue
    assert way["Interest expense"] == "debt_schedule"
    assert way["Depreciation and amortization expense"] == "ppe_schedule"
    assert any(i.kind == "tax" and i.way == "tax_avg" for i in xpo.is_items)
    tags = {i.tag for i in xpo.bs_items}
    assert {"cash", "wc", "ppe", "debt", "re"} <= tags
    assert xpo.cost_map                                                  # Cost build items mapped to model lines


def test_the_workbook_has_the_fitted_lines_and_notes_only_where_needed(xpo):
    wb = openpyxl.load_workbook(io.BytesIO(mf.workbook(xpo)))
    assert {"Financial model input", "Segment analysis", "Output", "Adjusted EBITDA",
            "Projection Explanations"} <= set(wb.sheetnames)
    ws = wb["Financial model input"]
    labels = {}
    for r in range(13, ws.max_row + 1):
        if ws.cell(r, 3).value:
            labels.setdefault(ws.cell(r, 3).value, r)
    for need in ("Salaries, wages and employee benefits", "Balance check", "Cash from operating activities",
                 "Net change in cash during period"):
        assert need in labels, need
    assert not [x for x in labels if "(actual years only)" in str(x) or "ncrease" in str(x)]   # plain line names
    notes = [ws.cell(r, 3).comment for r in labels.values() if ws.cell(r, 3).comment]
    assert notes and all(n.author == "Credit Wizard" for n in notes)
    for plain in ("Net income", "Balance check", "Cash and cash equivalents", "Revenue growth", "Tax rate",
                  "Adj. EBITDA", "Interest expense", "Revenue"):           # the template's own rows: no notes
        assert plain not in labels or ws.cell(labels[plain], 3).comment is None, plain


def _excel(path, rows):
    try:
        got = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                              str(Path(__file__).parent / "excel_check.ps1"), "-Path", str(path), "-Rows", rows],
                             capture_output=True, text=True, timeout=240)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pytest.skip("Excel did not answer")
    if "ComObject" in got.stderr or "80040154" in got.stderr:
        pytest.skip("Excel is not installed")
    lines = got.stdout.splitlines()
    assert not [ln for ln in lines if ln.startswith("ERROR")], lines[:10]
    return {k: float(v) for ln in lines if ln.startswith("ROW") for k, v in (p.split("=") for p in ln.split("\t")[2:])}


def test_excel_recalculates_it_and_it_balances(xpo, tmp_path):
    path = tmp_path / "xpo_fit.xlsx"
    path.write_bytes(mf.workbook(xpo))
    ws = openpyxl.load_workbook(path)["Financial model input"]
    row = {}
    for r in range(13, ws.max_row + 1):
        if ws.cell(r, 3).value:
            row.setdefault(ws.cell(r, 3).value, r)
    cols = ["D", "E", "F", "G", "H", "I", "J", "K", "L", "M"]
    bal, ni, ebitda = row["Balance check"], row["Net income"], row["Adj. EBITDA"]
    vals = _excel(path, ";".join("Financial model input|" + ",".join(f"{c}{r}" for c in cols)
                                 for r in (bal, ni, ebitda)))
    assert all(abs(vals[f"{c}{bal}"]) < 1 for c in cols), vals             # balances, every year
    assert all(300000 < vals[f"{c}{ni}"] < 1200000 for c in "IJKLM")
    assert all(1200000 < vals[f"{c}{ebitda}"] < 2600000 for c in "IJKLM")


def test_without_the_builds_revenue_grows_on_its_own():
    f = fitted(builds=False)
    assert all(ok for ok, _ in f.checks)
    assert [i.way for i in f.is_items if i.kind == "rev"] == ["growth"]
    assert all(i.way != "cost_build" for i in f.is_items)


def test_the_template_look_and_a_cash_flow_that_ties_to_the_10k(xpo):
    wb = openpyxl.load_workbook(io.BytesIO(mf.workbook(xpo)))
    ws = wb["Financial model input"]
    tmpl = openpyxl.load_workbook(mb.TEMPLATE)["Financial model input"]
    row = {}
    for r in range(13, ws.max_row + 1):
        if ws.cell(r, 3).value:
            row.setdefault(ws.cell(r, 3).value, r)
    rev = row["Revenue"]
    assert ws[f"D{rev}"].fill.fgColor.theme == tmpl["D18"].fill.fgColor.theme      # 10-K numbers: light blue
    assert ws[f"D{rev}"].fill.fgColor.tint == tmpl["D18"].fill.fgColor.tint
    assert ws[f"I{rev}"].fill.fill_type is None                                    # formulas: no shading
    assert ws.cell(row["INCOME STATEMENT"], 4).border.bottom.style == "thin"       # the title's line, C to M
    assert ws[f"D{row['Fiscal year  ']}"].number_format == tmpl["D15"].number_format  # 2021A ... 2026P
    assert ws.cell(row["Growth rates & margins"], 3).font.u == "single"
    first = row["CASH FLOW STATEMENT"]
    cfo = next(r for r in range(first, ws.max_row) if ws.cell(r, 3).value == "Cash from operating activities")
    for r in range(first + 3, cfo + 1):                                             # every year filled, or n.a.
        if not str(ws.cell(r, 3).value or ":").endswith(":"):
            assert all(ws[f"{c}{r}"].value is not None for c in "DEFGHO"), r
        assert ws[f"I{r}"].value is not None or str(ws.cell(r, 3).value or ":").endswith(":"), r  # filled


def test_the_ltm_is_planned_before_the_build_and_kept_only_if_it_ties_out(xpo):
    plan = ss.ltm_check(1166003, fetch=False, cache=PAGES)
    assert plan.ok and plan.end == "2026-09-30" and len(plan.filings) == 1 and "Q3" in plan.named[0]
    assert xpo.ltm_ok and xpo.got.ltm and not xpo.got.ltm_why
    f = fitted(builds=False)
    f.got.ltm, f.got.ltm_why = {}, "a test"                                         # as if it didn't tie out
    f = mf.build(f.b, f.got, T.layout(f.got.statements, None), None, None)
    assert not f.ltm_ok
    ws = openpyxl.load_workbook(io.BytesIO(mf.workbook(f)))["Financial model input"]
    assert all(ws[f"O{r}"].value in (None, "LTM", "not built") for r in range(13, ws.max_row + 1))
    assert f.judgment[0][0] == "The LTM column is blank" and "a test" in f.judgment[0][1]


def test_the_judgment_list_points_at_rows(xpo):
    mf.workbook(xpo)
    titles = [t for t, _ in xpo.judgment]
    assert titles and any("biggest cost assumption" in t for t in titles)
    assert all("row " in x for t, x in xpo.judgment if "cost assumption" in t)


def _rows(ws):
    out = {}
    for r in range(13, ws.max_row + 1):
        if ws.cell(r, 3).value:
            out.setdefault(ws.cell(r, 3).value, r)
    return out


def test_lines_are_indented_under_their_totals(xpo):
    ws = openpyxl.load_workbook(io.BytesIO(mf.workbook(xpo)))["Financial model input"]
    row = _rows(ws)
    level = (lambda label: int(ws.cell(row[label], 3).alignment.indent or 0))
    assert level("Operating profit (EBIT)") == 0 and level("Total assets") == 0
    assert level("Salaries, wages and employee benefits") == 1 and level("Accounts receivable") == 1
    head = row["Changes in operating assets and liabilities:"]
    assert level("Changes in operating assets and liabilities:") == 1
    assert int(ws.cell(head + 1, 3).alignment.indent or 0) == 2                  # the moves under it
    assert level("Cash from operating activities") == 0


def test_sofr_follows_the_feds_projections_and_the_debt_its_own_rates(xpo, monkeypatch):
    monkeypatch.setattr(mf, "_no_debt_table", lambda *a: set())               # the list the typical format's rates are worked out from
    b = xpo.b
    assert all(c in b.sofr for c in mb.PROJ) and len({round(b.sofr[c], 4) for c in mb.PROJ}) > 1
    assert "FEDTARMD" in b.sofr_why and "FEDTARMDLR" in b.sofr_why
    d = xpo.debt
    assert d["used"] and len(d["instruments"]) == 5 and 0.9 < d["cover"] < 1.0
    assert abs(d["revolver"] - 0.01625) < 1e-9 and d["band"] == "BB" and abs(d["refi"] - 0.07125) < 1e-9 and abs(d["refi_market"] - 0.0707) < 1e-9
    ws = openpyxl.load_workbook(io.BytesIO(mf.workbook(xpo)))["Financial model input"]
    row = _rows(ws)
    sofr = row["SOFR (Secured Overnight Financing Rate) (S)"]
    assert [ws[f"{c}{sofr}"].value for c in mb.PROJ] == [round(b.sofr[c], 5) for c in mb.PROJ]
    assert ws[f"P{sofr}"].value == 0
    notes = row["6.25% Senior Notes Due 2028"]
    assert ws[f"D{notes}"].value == 830000 and ws[f"F{notes}"].value == 0.0625 and ws[f"G{notes}"].value == 2028
    avg = row["Weighted average rate"]
    rates = [r for r in range(13, ws.max_row) if ws.cell(r, 3).value == "Weighted average interest rate"]
    assert any(str(ws[f"I{r}"].value).startswith(f"=I{avg}") for r in rates)      # the schedule uses the table
    assert any(t == "Refinancing yield: the company's newest bond" for t, _ in xpo.judgment)


def test_debt_names_and_coupons_are_read_from_xbrl_members():
    assert ds._name_rate("A675SeniorUnsecuredNotesDue2026Member") == 0.0675
    assert ds._name_rate("SeniorNotes4875PercentOneMember") == 0.04875
    assert ds._name_rate("A65SeniorUnsecuredNotesDue2028Member") == 0.065
    assert ds._name_rate("A7.125SeniorNotesDue2031Member") == 0.07125
    assert ds._due("FixedRate6625NotesDueOctober2030Member") == 2030
    i = ds.Instrument("A6625SeniorUnsecuredNotesDue2027Member", "", 1.0, coupon=0.06625, due=2027)
    assert ds._name(i) == "6.625% Senior Unsecured Notes Due 2027"


def test_fiscal_sofr_walks_from_today_to_the_feds_year_ends():
    import datetime as dt
    s = fred.Series("SOFR", "", "", "", {"2026-06-01": 4.0, "2026-06-30": 4.0})
    o = ro.Outlook(sep={2026: 4.0, 2027: 3.0}, sep_date="2026-06-17", long_run=3.0, mid_now=4.0,
                   mid_date="2026-06-30", changed="2026-06-01")
    got = ro.fiscal_sofr(s, o, ["2026-12-31", "2027-12-31", "2029-12-31"], today=dt.date(2026, 6, 30))
    assert got["2026-12-31"] == 0.04 and 0.03 < got["2027-12-31"] < 0.04 and got["2029-12-31"] == 0.03
    assert ro.band_for(1.5) == "BBB" and ro.band_for(3.0) == "BB" and ro.band_for(5.0) == "B"


def test_projection_building_answers_reach_the_export_and_it_still_balances(tmp_path):
    """Answers on the export's own lines, the balance sheet lines and a Weak case from the Downside answers."""
    from engine import questionnaire as Q
    b, a, c = _gather(True)
    ys = [b.last_year + n for n in range(1, 6)]
    mq = Q.model_questions(b, [], None)
    ids = {q.id: q for q in mq}
    bb = ids["model|base|buybacks"]
    ans = {bb.id: {"pick": Q.OTHER, "values": {str(y): 0.6 for y in ys}, "text": "60% of net income"},
           "model|down|capex": {"pick": "cut40"}, "model|down|buybacks": {"pick": "stop"},
           "eco|down|start": {"pick": f"y{ys[1]}"}, "eco|down|length": {"pick": "n2"}}
    Q.apply_model(b, mq, ans)
    assert b.assumptions["buybacks"].values == [-0.6] * 5 and b.assumptions["buybacks"].answered
    b.weak = {"rev": [0.0, -0.08, -0.04, 0.0, 0.0], "margin": [0.0, 0.03, 0.02, 0.0, 0.0],
              **Q.weak_case(b, mq + Q.economy_questions(ys), ans)}
    assert b.weak["capex"] == [1.0, 0.6, 0.6, 1.0, 1.0] and b.weak["buybacks"] == [1.0, 0.0, 0.0, 1.0, 1.0]
    b.answers_explained = Q.explanations(mq, ans)
    got = ss.annual(1166003, b.years, fetch=False, cache=PAGES)
    f = mf.build(b, got, T.layout(got.statements, None), a, c, stack=ds.read(1166003, fetch=False, cache=PAGES))
    fq = {q.id: q for q in Q.fitted_questions(f, ys)}
    oca = next(q for q in fq.values() if q.text.startswith("Other current assets"))
    lease = next(q for q in fq.values() if q.text.startswith("Operating lease assets"))
    fans = {oca.id: {"pick": Q.OTHER, "values": {str(y): 0.05 for y in ys}}, lease.id: {"pick": "g+5%"}}
    assert set(Q.apply_fitted(f, list(fq.values()), fans)) == {oca.targets[0][1], lease.targets[0][1]}
    path = tmp_path / "answered.xlsx"
    path.write_bytes(mf.workbook(f))
    wb = openpyxl.load_workbook(path)
    ws = wb["Financial model input"]
    row = {}
    for r in range(13, ws.max_row + 1):
        if ws.cell(r, 3).value:
            row.setdefault(ws.cell(r, 3).value, r)
    assert "Other current assets % of revenue" in row and "Operating lease assets: growth" in row
    assert ws[f"I{row['Other current assets % of revenue']}"].value == 0.05
    assert ws[f"I{row['% of NI']}"].value.startswith("=")                    # Base / Weak switch
    notes = " ".join(str(ws.cell(r, 3).comment.text) for r in row.values() if ws.cell(r, 3).comment)
    assert "Projection building" in notes
    expl = " ".join(str(v) for r in wb["Projection Explanations"].iter_rows(values_only=True) for v in r if v)
    assert "PROJECTION BUILDING" in expl and "60% of net income" in expl
    cols = ["I", "J", "K", "L", "M"]
    bal = row["Balance check"]
    vals = _excel(path, "Financial model input|" + ",".join(f"{x}{bal}" for x in cols))
    assert all(abs(vals[f"{x}{bal}"]) < 1 for x in cols), vals


def test_without_the_builds_total_revenue_and_the_other_lines_are_asked_too(tmp_path):
    from engine import questionnaire as Q
    b, a, c = _gather(False)
    ys = [b.last_year + n for n in range(1, 6)]
    mq = {q.id: q for q in Q.model_questions(b, [], None)}
    assert {"model|base|rev_total", "model|down|rev_total"} <= set(mq)
    ans = {"model|base|rev_total": {"pick": Q.OTHER, "values": {str(y): 0.03 for y in ys}, "text": "3% a year"},
           "model|down|rev_total": {"pick": "fall20"},
           "eco|down|start": {"pick": f"y{ys[1]}"}, "eco|down|length": {"pick": "n2"}}
    Q.apply_model(b, list(mq.values()), ans)
    assert b.segments[0][2] == [0.03] * 5 and b.segment_why.startswith("Projection building")
    w = Q.weak_case(b, list(mq.values()) + Q.economy_questions(ys), ans)
    assert w["rev"][0] == 0.0 and abs(w["rev"][2] + 0.23) < 1e-9 and w["rev"][1] < 0   # -20% at the trough, vs +3%
    b.weak = w
    got = ss.annual(1166003, b.years, fetch=False, cache=PAGES)
    f = mf.build(b, got, T.layout(got.statements, None), None, None, stack=ds.read(1166003, fetch=False, cache=PAGES))
    fq = Q.fitted_questions(f, ys)
    oi = next(q for q in fq if q.text.startswith("Other income"))
    Q.apply_fitted(f, fq, {oi.id: {"pick": Q.OTHER, "values": {str(y): 25.0 for y in ys}}})   # $25mm a year
    path = tmp_path / "nobuild.xlsx"
    path.write_bytes(mf.workbook(f))
    ws = openpyxl.load_workbook(path)["Financial model input"]
    row = next(r for r in range(13, ws.max_row + 1) if ws.cell(r, 3).value == "Other income")
    assert ws[f"I{row}"].value == 25000.0 and ws[f"M{row}"].value == 25000.0
    bal = next(r for r in range(13, ws.max_row + 1) if ws.cell(r, 3).value == "Balance check")
    vals = _excel(path, "Financial model input|" + ",".join(f"{x}{bal}" for x in "IJKLM"))
    assert all(abs(vals[f"{x}{bal}"]) < 1 for x in "IJKLM"), vals


def test_the_net_debt_and_lost_margin_answers_do_what_they_say(tmp_path):
    """"Pays down 5% a year" is after refinancing what comes due (it once replaced the refinancing), and the lost-margin
    answer sizes the Weak case."""
    from engine import questionnaire as Q
    b, *_ = _gather(False)
    ys = [b.last_year + n for n in range(1, 6)]
    mq = {q.id: q for q in Q.model_questions(b, [], None)}
    due = list(b.assumptions["issuance"].values)
    assert max(due) > 0.05 and "Coming due" in mq["model|base|issuance"].note
    down = list(mq.values()) + Q.economy_questions(ys)
    assert "margin" not in Q.weak_case(b, down, {})                         # no answer: the template's own step
    ans = {"model|base|issuance": {"pick": "i-0.05"}, "model|down|margin": {"pick": "m0.05"},
           "eco|down|start": {"pick": f"y{ys[1]}"}, "eco|down|length": {"pick": "n2"}}
    Q.apply_model(b, list(mq.values()), ans)
    assert Q._new_debt(b, [0.0] * 5) == pytest.approx(due)                  # no change = the app's own refinancing
    b.weak = Q.weak_case(b, down, ans)
    assert max(b.weak["margin"]) == 0.05 and b.weak["margin"][0] == 0.0
    got = ss.annual(1166003, b.years, fetch=False, cache=PAGES)
    f = mf.build(b, got, T.layout(got.statements, None), None, None, stack=ds.read(1166003, fetch=False, cache=PAGES))
    path = tmp_path / "net.xlsx"
    path.write_bytes(mf.workbook(f))
    ws = openpyxl.load_workbook(path)["Financial model input"]
    rows = {ws.cell(r, 3).value: r for r in range(ws.max_row, 12, -1) if ws.cell(r, 3).value}
    debt, cur, bal = (rows[n] for n in ("Ending long term debt", "Current portion of LT debt", "Balance check"))
    vals = _excel(path, "Financial model input|" + ",".join([f"{x}{bal}" for x in "IJKLM"] +
                                                            [f"{x}{r}" for r in (debt, cur) for x in "IJKLM"]))
    assert all(abs(vals[f"{x}{bal}"]) < 1 for x in "IJKLM"), vals
    total = [vals[f"{x}{debt}"] + vals[f"{x}{cur}"] for x in "IJKLM"]
    assert all(y == pytest.approx(x * 0.95, 1e-3) for x, y in zip(total, total[1:])), total


def test_gone_lines_amounts_and_tidy_names():
    from engine import questionnaire as Q
    f = fitted(False)
    ys = [f.b.last_year + n for n in range(1, 6)]
    for q in Q.fitted_questions(f, ys):
        assert not q.text.split(" (")[0].isupper() and q.section in Q.PARTS
        assert q.options[0].id == Q.DECIDE and len(q.options) >= 2
    assert Q._plain("COST OF SALES") == "Cost of sales" and Q._plain("SG&A") == "SG&A"
    order = [Q.PARTS.index(q.section) for q in Q.model_questions(f.b, [], f)]
    assert order == sorted(order)                                       # small lines come last


def test_net_property_is_not_taken_for_accumulated_depreciation():
    """DaVita's one property line is "net of accumulated depreciation": its capex must reach the balance sheet."""
    from types import SimpleNamespace as NS
    net = NS(name="Property and equipment, net of accumulated depreciation", hist={"G": 2900.0, "H": 2800.0})
    less = NS(name="Less: accumulated depreciation", hist={"G": -1200.0, "H": -1300.0})
    assert not mf._is_accum(net) and mf._is_accum(less)


def test_a_balance_sheet_total_with_sec_s_own_label_is_recognised():
    for sec, ours in (("Assets, Total", "Total assets"), ("Assets, Current, Total", "Total current assets"),
                      ("Liabilities and Equity, Total", "Total liabilities and equity")):
        m = ss.SEC_TOTAL.match(sec)
        assert m and "Total " + ("current " if m.group(2) else "") + m.group(1).lower() == ours
    assert not ss.SEC_TOTAL.match("Other assets, Total")


def test_without_a_total_assets_line_the_fit_is_refused(xpo):
    from types import SimpleNamespace as NS
    st = xpo.got.statements
    lines = [x for x in st.lines if not x.item.lower().startswith("total assets")]
    got = NS(statements=NS(lines=lines, of=lambda s: [x for x in lines if x.statement == s]))
    f = NS(got=got, b=xpo.b, cols=xpo.cols, is_items=xpo.is_items, bs_items=xpo.bs_items, checks=[])
    mf._check(f)
    assert f.checks[-1][0] is False and "no total assets" in f.checks[-1][1]


def test_only_one_cash_line_takes_the_year_s_cash_flow():
    from types import SimpleNamespace as NS
    old = NS(name="Cash and cash equivalents", role="cash", kind="ca", hist={"G": 846.0})
    new = NS(name="Cash, cash equivalents and restricted cash", role="cash", kind="ca", hist={"G": 1006.0, "H": 411.0})
    over = NS(name="Cash overdraft liability", role="cash", kind="cl", hist={"H": 900.0})
    assert mf._main_cash([old, over, new], "H") is new and mf._main_cash([over], "H") is None


@pytest.mark.parametrize("key,text,want", [
    ("model|base|issuance", "pay down 5% a year", -0.05), ("model|base|issuance", "it repays 3% of its debt", -0.03),
    ("model|base|issuance", "pays its debt down 4%", -0.04), ("model|base|issuance", "deleveraging, 2% a year", -0.02),
    ("model|base|issuance", "debt grows 4% a year", 0.04), ("model|base|issuance", "adds 2%", 0.02),
    ("model|base|issuance", "-3%", -0.03), ("model|base|issuance", "flat", 0.0),
    ("model|down|margin", "3 points", 0.03), ("model|down|margin", "margins fall by 3 points", 0.03),
    ("model|down|margin", "loses 4%", 0.04), ("model|base|min_cash", "500", 500000.0),
    ("model|base|min_cash", "$300mm", 300000.0),
])
def test_debt_margin_and_cash_answers_typed_in_words(key, text, want):
    from engine import questionnaire as Q, stance
    b, *_ = _gather(False)
    q = next(x for x in Q.model_questions(b, [], None) if x.id == key)
    got = stance.read(text, q)
    assert got.ok and next(iter(got.values.values())) == pytest.approx(want), got.how


def test_december_2026_template_days_keep_balances_smooth(xpo):
    """One days schedule, on the year-end balance: receivables end every year at the days typed in (no jump up one year and
    down the next)."""
    from engine import model_values as mv
    data = mv.calculate(mf.workbook(xpo))
    raw = openpyxl.load_workbook(io.BytesIO(mf.workbook(xpo)))["Financial model input"]
    ws = openpyxl.load_workbook(io.BytesIO(data), data_only=True)["Financial model input"]
    row = {}
    for r in range(14, ws.max_row + 1):
        row.setdefault(str(ws.cell(r, 3).value or "").strip(), r)
    ar = next(i for i in xpo.bs_items if i.way == "days_sales")
    bal = row[ar.name]
    days = [r for k, r in row.items() if k.startswith("Trade A/R")]
    assert len(days) == 1 and not any("at year end" in k for k in row)
    end = days[0]
    rev = next(row[k] for k in ("Total revenue", "Revenue", "Revenues", "Net sales") if k in row)
    assert raw[f"I{bal}"].value == f"=I{end}*I{rev}/365"
    for c in "HIJKLM":
        assert ws[f"{c}{bal}"].value == pytest.approx(ws[f"{c}{end}"].value * ws[f"{c}{rev}"].value / 365, rel=1e-6)
    assert ws[f"I{row['Total repurchases']}"].value >= 0 >= ws[f"I{row['Share repurchases']}"].value


def test_cash_flow_runs_from_the_most_liquid_line_to_the_least(xpo):
    """Current assets first, a thin line, current liabilities, then the long-term lines; no line that is zero in every year."""
    ws = openpyxl.load_workbook(io.BytesIO(mf.workbook(xpo)))["Financial model input"]
    names = {r: str(ws.cell(r, 3).value or "").strip() for r in range(1, ws.max_row + 1)}
    top = next(r for r, n in names.items() if n.startswith("Changes in operating assets"))
    end = next(r for r, n in names.items() if n == "Cash from operating activities")
    by_name = {i.name: i for i in xpo.bs_items}
    lines = [(r, by_name[names[r]]) for r in range(top + 1, end) if names[r] in by_name]
    order = [mf._liquid(i) for _, i in lines]
    assert order == sorted(order) and {0, 1} <= {g for g, _ in order} and lines[0][1].role == "receivables"
    last = [r for r, i in lines if mf._liquid(i)[0] == 0][-1]
    assert [r for r, _ in lines if ws.cell(r, 3).border.bottom.style] == [last]                 # the divider: under the names only
    assert not any(ws.cell(r, 9).border.bottom.style for r, _ in lines)
    assert xpo.removed and not set(xpo.removed) & {"Net income", "Balance check"}


def _by_name(raw: bytes) -> tuple:
    ws = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)["Financial model input"]
    rows = {}
    for r in range(1, ws.max_row + 1):
        rows.setdefault(str(ws.cell(r, 3).value or "").strip(), []).append(r)
    return ws, rows


def test_the_typical_format_has_no_debt_table_and_keeps_its_rates(xpo, monkeypatch):
    """The company's bonds and loans are listed only with Credit Wizard's schedules; the rates and what falls due are the same."""
    from engine import model_values as mv
    plain = mv.calculate(mf.workbook(xpo, 2033))
    monkeypatch.setattr(mf, "_no_debt_table", lambda *a: set())
    listed = mv.calculate(mf.workbook(xpo, 2033))
    (a, ra), (b, rb) = _by_name(plain), _by_name(listed)
    assert "DEBT IN THE COMPANY'S DEBT NOTE" in rb and "DEBT IN THE COMPANY'S DEBT NOTE" not in ra
    assert not any(k.startswith(("Instrument (at", "Refinancing yield on debt", "Debt in the table")) for k in ra)
    for name in ("Weighted average interest rate", "Interest expense", "Current portion of LT debt", "Net income", "Cash and cash equivalents"):
        for x, y in zip(ra.get(name, []), rb.get(name, [])):
            for c in "HIJKLMNOP":
                p, q = a[f"{c}{x}"].value, b[f"{c}{y}"].value
                if isinstance(p, (int, float)) and isinstance(q, (int, float)):
                    assert p == pytest.approx(q, rel=2e-3, abs=60), (name, c)
    monkeypatch.undo()
    assert any(k == "DEBT IN THE COMPANY'S DEBT NOTE" for k in _by_name(mf.workbook(xpo, None, True))[1])


def test_first_lien_leverage_of_past_years_comes_from_their_own_10ks(xpo, monkeypatch):
    from copy import copy
    from engine import debt_stack as DS
    f = copy(xpo)
    days = [str(d)[:10] for d in f.b.years[-3:]]
    old = copy(f.stack.annual or f.stack)
    old.instruments = [copy(i) for i in old.instruments]
    debt = sum(i.hist[f.cols[-2]] for i in f.bs_items if i.tag == "debt")
    old.instruments[0].amount += debt - old.total()                                             # that year's list adds up
    monkeypatch.setattr(DS, "past", lambda st, want: {days[1]: old} if days[1] in want else {})
    got = mf._liens(f, mf.LTM)
    assert set(got["past"]) == set(f.cols[-3:]) and all(0 <= x[0] <= x[1] <= 1 for x in got["past"].values())
    assert got["past"][f.cols[-3]] == got["past"][f.cols[-2]] and f"except {days[0][:4]}" in got["note"]       # its list isn't there
    ws = openpyxl.load_workbook(io.BytesIO(mf.workbook(f)))["Output"]
    assert all(str(ws[f"{c}{r}"].value).startswith("=IFERROR(") for c in "CDEFGHIJK" for r in (35, 36))


def test_the_costs_hold_the_same_stock_pay_that_is_added_back(xpo, monkeypatch):
    """Clean Harbors' stock pay rose from $33mm to $46mm in nine months: added back at $46mm, it has to be a cost of $46mm too."""
    last = xpo.cols[-1]
    share = xpo.b.hist["sbc"][last] / mf._rev(xpo)[last]
    i = next(i for i in xpo.is_items if i.key in xpo.cost_map and i.kind in ("cogs", "cost") and i.way == "pct_revenue")
    items = xpo.cost_map[i.key][0]
    monkeypatch.setattr(xpo, "cost_map", {i.key: (items, share * 1.2)})
    assert mf._stock_pay_line(xpo) == (i, share)
    monkeypatch.setattr(xpo, "cost_map", {i.key: (items, share * 0.5)})          # the build's own costs already have it
    assert mf._stock_pay_line(xpo) is None
