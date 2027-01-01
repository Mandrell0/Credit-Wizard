"""The full model export: CREDIT's 2026 template filled in from SEC's tagged 10-K numbers (XPO, saved offline)."""
import io
import json
import shutil
import subprocess
from pathlib import Path

import openpyxl
import pytest

from engine import fred, model_build as mb, sec_facts as sf

DATA = Path(__file__).parent / "data"


def xpo():
    facts = sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"])
    sofr = fred.Series(**json.loads((DATA / "sofr_history_sample.json").read_text()))
    return mb.gather(facts, "XPO", sofr=sofr)


def test_history_ties_to_the_10k():
    b = xpo()
    assert [y[:4] for y in b.years] == ["2021", "2022", "2023", "2024", "2025"] and b.ltm_end == "2026-09-30"
    h = b.hist
    assert h["revenue"]["H"] == 8157000 and h["revenue"]["O"] == 8834000           # FY2025, LTM to Q3 2026
    for c, ni in zip(mb.HIST, (96000, 184000, 192000, 387000, 316000)):           # net income, every year
        assert round(h["pretax"][c] + h["tax"][c]) == ni
        assert round(h["revenue"][c] + h["cogs"][c] + h["rnd"][c] + h["sga"][c]) == round(h["ebit"][c])
    assert h["ebit"]["H"] == 656000 and h["dna"]["H"] == 521000
    for c in mb.HIST + ["O"]:                                                      # the balance sheet adds up
        a = sum(h[k][c] for k in ("cash", "receivables", "inventory", "other_ca", "ppe", "dta", "other_nca"))
        le = sum(h[k][c] for k in ("payables", "st_debt", "other_cl", "def_rev", "revolver", "lt_debt", "dtl",
                                   "other_ncl", "common", "treasury", "retained", "aoci"))
        assert round(a) == round(h["assets"][c]) == round(le)
    assert h["lt_debt"]["H"] == 3253000 and h["cash"]["H"] == 310000
    assert dict(b.one_offs)["Restructuring"]["H"] == 59000
    assert all(ok for ok, t in b.checks if "net income" in t)
    assert any("debt note" in t for ok, t in b.checks if not ok)                  # XPO tags no current debt
    # costs split the same way every year (XPO's newer 10-Ks have no cost of sales line)
    assert "every operating cost except SG&A" in b.sources["cogs"]["D"]


def test_projections_follow_the_guidance():
    b = xpo()
    A = b.assumptions
    so_far = 8834 / 8157 - 1                                              # three quarters are out: only the last one is projected
    assert so_far < b.segments[0][2][0] <= so_far / 0.75 and abs(b.segments[0][2][4] - mb.LONG_RUN_GROWTH) < 1e-9
    assert 0.08 < A["capex"].values[0] < 0.11 and "unusual" in A["capex"].why            # 2023's terminals left out
    assert 0.20 < A["tax"].values[0] < 0.26
    assert A["payout"].values[0] == 0 and A["buybacks"].values[0] < 0
    assert abs(b.sofr["H"] - 0.0424) < 0.001 and b.sofr["I"] == 0.0415                    # FRED: FY average, today
    assert 0.06 < A["debt_rate"].values[0] < 0.07 and "fixed rate" in A["debt_rate"].why          # held, not SOFR
    assert A["amortization"].values == [0.0] * 5 and A["revolver_draw"].values == [0.0] * 5
    # the 10-K's maturities: XPO's $1,415mm due in 2028 is current debt at the end of 2027, then refinanced
    assert round(b.maturities[2]) == 1415000
    cp, iss = A["current_portion"].values, A["issuance"].values
    lt = b.hist["lt_debt"]["H"] * (1 + iss[0])             # the first projected year ends at the newest 10-Q's debt
    assert cp[0] == 0 and abs(cp[1] * lt - 1415000) < 1 and iss[2] == pytest.approx(1415000 / (lt - 1415000))
    assert A["cash_spread"].values[0] == 0 and "earns SOFR" in A["cash_spread"].why


def test_every_tab_is_filled():
    wb = openpyxl.load_workbook(io.BytesIO(mb.workbook(xpo())))
    assert wb.sheetnames == ["Financial model input", "Segment analysis", "Adjusted EBITDA", "Output",
                             "Projection Explanations"]
    ws = wb["Financial model input"]
    assert ws["F5"].value == "XPO, Inc." and ws["F6"].value == "XPO" and ws["F7"].value == 0           # no interest loop
    assert ws["I178"].value == "=IF($F$7=1,AVERAGE(H177:I177),H177)*I176" and ws["I164"].value == "=SUM(I161:I163)"
    assert ws["H18"].value == 8157000 and ws["H18"].font.color.rgb == mb.BLUE           # inputs in blue
    assert ws["I42"].value == "=G220" and ws["I72"].value == "=H72-I141"               # the template's open links
    assert ws["I24"].value == "=IFERROR(I197,0)" and ws["I196"].value == "=MAX(0,I173+$P$196)"
    assert ws["H173"].value == pytest.approx(0.04243, abs=1e-4) and ws["I173"].value == 0.0415
    seg = wb["Segment analysis"]
    assert seg["B6"].value == "Total company" and seg["G6"].value == 8157000 and isinstance(seg["H7"].value, float)
    adj = wb["Adjusted EBITDA"]
    assert adj["C7"].value == "Stock-based compensation" and adj["D18"].value == "=SUM(D6:D16)"
    out = wb["Output"]
    assert "O63" in out["C6"].value and out["G40"].value.startswith("=IFERROR(")
    # the December 2026 template: average-balance days, buybacks positive, every Output label beside its own number
    assert ws["I50"].value == "=2*I79*I18/365-H50" and "N(H50)" in ws["I79"].value and ws["C63"].value.startswith("Short term debt")
    assert ws["H141"].value > 0 and ws["I103"].value == "=-I141" and ws["I142"].value >= 0
    assert all(out.column_dimensions[c].width >= 13 for c in "CDEFGHIJK") and out["C23"].number_format == mb.PCT  # no ####
    for r, label, part in ((39, "Net Debt / Adj. EBITDA", "I49"), (40, "FCF / Total Debt", "G32"),
                           (42, "Adj. EBITDA / Interest", "G25/"), (45, "Current Ratio", "I60"),
                           (48, "FCCR", "G50"), (49, "Debt Service Coverage", "I29"), (54, "Cash & equivalents", "I49"),
                           (66, "Long term debt", "I63"), (73, "Total equity", "I75"), (78, "Cash Conversion", "I82")):
        assert out[f"B{r}"].value.startswith(label) and part in out[f"G{r}"].value, (r, out[f"B{r}"].value)
    ex = wb["Projection Explanations"]
    down = next(r for r in range(1, 60) if ex[f"B{r}"].value == "Revenue % change") - 5         # the story comes first
    assert ex["B3"].value == "THE STORY BEHIND THE PROJECTIONS" and down > 0
    assert "unusual" in ex[f"D{36 + down}"].value and "SOFR" in ex[f"D{76 + down}"].value
    noted = lambda w: {(s.title, c.coordinate) for s in w.worksheets for r in s.iter_rows() for c in r if c.comment}
    assert noted(wb) - noted(openpyxl.load_workbook(mb.TEMPLATE)) == {      # only what isn't usual gets a note
        ("Financial model input", "C7"), ("Output", "G3"), ("Output", "J3")}
    assert ws["I192"].value == "=H192+$O$192" and isinstance(ws["J189"].value, float)
    assert wb["Output"]["B50"].value.startswith("Lease payments") and "G50" in wb["Output"]["G48"].value


@pytest.mark.skipif(not shutil.which("powershell"), reason="needs Windows")
def test_excel_recalculates_it_and_it_balances(tmp_path):
    path = tmp_path / "xpo.xlsx"
    path.write_bytes(mb.workbook(xpo()))
    cols = ["D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "O"]
    rows = "Financial model input|" + ",".join(f"{c}77" for c in cols) + ";Financial model input|" + \
           ",".join(f"{c}25" for c in "IJKLM") + ";Financial model input|" + ",".join(f"{c}29" for c in "IJKLM")
    try:
        got = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                              str(Path(__file__).parent / "excel_check.ps1"), "-Path", str(path), "-Rows", rows],
                             capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        pytest.skip("Excel did not answer")
    if "ComObject" in got.stderr or "80040154" in got.stderr:
        pytest.skip("Excel is not installed")
    lines = got.stdout.splitlines()
    assert not [ln for ln in lines if ln.startswith("ERROR")], lines[:10]
    vals = {k: float(v) for ln in lines if ln.startswith("ROW") for k, v in
            (p.split("=") for p in ln.split("\t")[2:])}
    assert all(abs(vals[f"{c}77"]) < 1 for c in cols), vals                       # balances, every year
    assert all(-260000 < vals[f"{c}25"] < -180000 for c in "IJKLM")               # interest is worked out
    assert all(250000 < vals[f"{c}29"] < 600000 for c in "IJKLM")


def test_company_search():
    rows = [("XPO", "XPO, Inc.", 1166003), ("XPOF", "Xponential Fitness, Inc.", 1802156), ("F", "FORD MOTOR CO", 37996)]
    assert sf.find("xpo", rows)[0][2] == 1166003 and sf.find("XPO, Inc.", rows)[0][0] == "XPO"
    assert sf.find("ford", rows) == [("F", "FORD MOTOR CO", 37996)] and sf.find("", rows) == []


def _excel(path, rows):
    if not shutil.which("powershell"):                  # the checks before this ran; Excel's own recalculation needs Windows
        pytest.skip("Excel's recalculation needs Windows")
    try:
        got = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                              str(Path(__file__).parent / "excel_check.ps1"), "-Path", str(path), "-Rows", rows],
                             capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        pytest.skip("Excel did not answer")
    if "ComObject" in got.stderr or "80040154" in got.stderr:
        pytest.skip("Excel is not installed")
    lines = got.stdout.splitlines()
    assert not [ln for ln in lines if ln.startswith("ERROR")], lines[:10]
    return {k: float(v) for ln in lines if ln.startswith("ROW") for k, v in
            (p.split("=") for p in ln.split("\t")[2:]) if v != ""}


@pytest.mark.parametrize("case", ["base", "downside"])
def test_revenue_and_cost_builds_replace_segment_analysis_and_drive_the_model(tmp_path, case):
    """The Segment analysis tab becomes the app's Revenue build and Cost build (live formulas), and the model's
    revenue and Adj. EBITDA equal the builds' in every projected year."""
    from test_build_excel import _built
    from xl_eval import Sheets
    a, c = _built(case=case)
    facts = sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"])
    sofr = fred.Series(**json.loads((DATA / "sofr_history_sample.json").read_text()))
    b = mb.gather(facts, "XPO", segments=a, sofr=sofr, costs=c)
    assert b.rev_build is a and b.cost_build is c
    data = mb.workbook(b)
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb.sheetnames[1] == "Segment analysis"
    seg = wb["Segment analysis"]
    labels = [seg.cell(r, 1).value for r in range(1, seg.max_row + 1)]
    assert "Total adjusted EBITDA" in labels and "North American LTL" in labels and "Corporate" in labels
    assert not any("Segment 1" == x for x in labels)                                # the template's slots are gone
    fm = wb[mb.IN]
    assert all(fm[f"{x}224"].value.startswith("='Segment analysis'!") for x in "GHIJK")
    assert all("'Segment analysis'!" in fm[f"{x}228"].value for x in "GHIJK")
    sh = Sheets(data)                                                               # the tab's formulas, worked out
    rev_row = labels.index("Total revenue") + 1
    eb_row = labels.index("Total adjusted EBITDA") + 1
    eb = c.total("Adjusted EBITDA")
    for i, y in enumerate(a.years):
        col = openpyxl.utils.get_column_letter(2 + i)
        assert abs(sh.value("Segment analysis", f"{col}{rev_row}") - a.total[y]) < 1e-6 * a.total[y]
        assert abs(sh.value("Segment analysis", f"{col}{eb_row}") - eb[y]) < 1e-6 * abs(eb[y])
    path = tmp_path / "xpo_builds.xlsx"
    path.write_bytes(data)
    rows = (f"{mb.IN}|" + ",".join(f"{x}18" for x in mb.PROJ) + f";{mb.IN}|" + ",".join(f"{x}35" for x in mb.PROJ)
            + f";{mb.IN}|" + ",".join(f"{x}77" for x in mb.PROJ))
    vals = _excel(path, rows)
    for x, y in zip(mb.PROJ, a.projected):                                          # $000s in the model
        assert abs(vals[f"{x}18"] - a.total[y] * 1000) < 1, (y, vals)
        assert abs(vals[f"{x}35"] - eb[y] * 1000) < 1, (y, vals)
        assert abs(vals[f"{x}77"]) < 1                                              # still balances


def test_without_a_cost_build_the_revenue_build_still_drives_revenue():
    from test_build_excel import _built
    a, _ = _built()
    facts = sf.Facts(json.loads((DATA / "sec_xpo_facts.json").read_text())["raw"])
    b = mb.gather(facts, "XPO", segments=a, sofr=fred.Series(**json.loads((DATA / "sofr_history_sample.json")
                                                                         .read_text())))
    assert b.rev_build is a and b.cost_build is None
    wb = openpyxl.load_workbook(io.BytesIO(mb.workbook(b)))
    labels = [wb["Segment analysis"].cell(r, 1).value for r in range(1, 40)]
    assert "Total revenue" in labels and "Total adjusted EBITDA" not in labels
    assert wb[mb.IN]["G228"].value != "='Segment analysis'!H30"                    # the template's link is gone


@pytest.mark.parametrize("tags,want", [
    # goodwill sits inside both SEC totals: added back once
    ({"GoodwillImpairmentLoss": 2819, "AssetImpairmentCharges": 3355,
      "RestructuringCostsAndAssetImpairmentCharges": 3355}, {"Goodwill impairment": 2819, "Other impairments": 536}),
    ({"AssetImpairmentCharges": 48, "RestructuringCostsAndAssetImpairmentCharges": 65},
     {"Other impairments": 48, "Restructuring": 17}),
    # separate tags stay separate
    ({"GoodwillImpairmentLoss": 215, "AssetImpairmentCharges": 52}, {"Goodwill impairment": 215, "Other impairments": 52}),
    ({"GoodwillImpairmentLoss": 64, "RestructuringCharges": 90}, {"Goodwill impairment": 64, "Restructuring": 90}),
    ({"GoodwillImpairmentLoss": 165, "ImpairmentOfLongLivedAssetsHeldForUse": 259},
     {"Goodwill impairment": 165, "Other impairments": 259}),
])
def test_a_write_down_filed_under_two_tags_is_added_back_once(monkeypatch, tags, want):
    from types import SimpleNamespace
    flow = lambda facts, names, *a: next((SimpleNamespace(value=tags[n] * 1000.0) for n in names if n in tags), None)
    monkeypatch.setattr(mb, "_flow", flow)
    items = {name: flow(None, names).value / 1000.0 for name, names in mb.ONE_OFFS if flow(None, names)}
    mb._no_double_count(None, items, "", "", None)
    assert items == want
