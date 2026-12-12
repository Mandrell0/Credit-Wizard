"""Milestone 9 step b: checks on a team model by itself. Each check on a small made-up workbook."""
import hashlib

import openpyxl
import pytest

from engine import model_review as M

YEARS = ["2022A", "2023A", "2024A", "2025A", "2026P", "2027P", "2028P"]


def book(tmp_path, build, name="model.xlsx"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Segments"
    ws.append(["", "Year"] + YEARS)
    build(wb, ws)
    path = tmp_path / name
    wb.save(path)
    return path


def found(path, group):
    return [f for f in M.review(path).findings if f.group == group[0]]


def test_excel_errors_are_listed_but_a_deliberate_na_is_not(tmp_path):
    def build(wb, ws):
        ws.append(["", "Dividends % of net income", "=#REF!*2", "=#REF!*2"])
        ws.append(["", "Chart helper", "=NA()"])
    fs = found(book(tmp_path, build), M.ERRORS)
    assert len(fs) == 1 and fs[0].row == "Dividends % of net income" and "#REF!" in fs[0].what
    assert fs[0].cells == "C2, D2"


def test_rows_that_stop_being_projected_and_totals_that_fall_to_zero(tmp_path):
    def build(wb, ws):
        ws.append(["", "Production", 10, 11, 12, 13, 14])                # stops after 2026P
        ws.append(["", "Price", 50, 52, 51, 53, 54, 55, 56])             # carries on
        ws.append(["", "Total revenue", 500, 570, 610, 690, 760, 0, 0])  # falls to zero in 2027P
    path = book(tmp_path, build)
    fs = found(path, M.STOPS)
    stop = next(f for f in fs if "Stop being projected" in f.what)
    assert "after 2026P" in stop.what and "Production (row 2)" in stop.what and "Price" not in stop.what
    zero = next(f for f in fs if f.row == "Total revenue")
    assert "to zero in 2027P" in zero.what and zero.cells == "H4"


def test_a_big_one_year_drop_is_flagged_only_when_history_never_fell_that_far(tmp_path):
    def build(wb, ws):
        ws.append(["", "Total revenue", 100, 104, 108, 110, 112, 55, 57])
        ws.append(["", "Total cyclical revenue", 100, 40, 90, 100, 105, 50, 52])   # fell 60% before
    fs = found(book(tmp_path, build), M.STOPS)
    assert [f.row for f in fs] == ["Total revenue"] and "Falls 50.9% in 2027P" in fs[0].what


def test_a_total_whose_actuals_add_up_other_tabs_but_whose_projections_are_typed_growth(tmp_path):
    def build(wb, ws):
        basin = wb.create_sheet("Basin A")
        basin.append(["", "Year"] + YEARS)
        basin.append(["", "Production", 10, 11, 12, 13, 13, 12, 11])
        ws.append(["", "Production", "='Basin A'!C2", "='Basin A'!D2", "='Basin A'!E2", "='Basin A'!F2",
                   "='Basin A'!G2", "=G2*(1+H3)", "=H2*(1+I3)"])
        ws.append(["", "Growth", None, None, None, None, None, 0.05, 0.05])
    fs = found(book(tmp_path, build), M.LINKS)
    assert len(fs) == 1 and "Basin A" in fs[0].what and fs[0].row == "Production"


def test_a_margin_projected_outside_its_past_range(tmp_path):
    def build(wb, ws):
        ws.append(["", "SG&A % of revenue", 0.20, 0.21, 0.22, 0.21, 0.21, 0.30, 0.21])
        ws.append(["", "Gross margin", 0.40, 0.42, 0.41, 0.43, 0.42, 0.43, 0.44])   # inside: not flagged
    fs = found(book(tmp_path, build), M.LINE)
    assert [f.row for f in fs] == ["SG&A % of revenue"] and "30.0% in 2027P" in fs[0].what


def test_annualized_figures_and_averages_over_different_years(tmp_path):
    def build(wb, ws):
        ws.append(["", "Production", 10, 11, 12, "=9*1.3333", 13, 13, 13])
        ws.append(["", "Realized to actual", 0.9, 0.91, 0.92, 0.93, 0.92, "=AVERAGE(C3:G3)", "=H3"])
        other = wb.create_sheet("Basin B")
        other.append(["", "Year"] + YEARS)
        other.append(["", "Realized to actual", 0.9, 0.91, 0.92, 0.93, 0.92, "=AVERAGE(E2:G2)", "=H2"])
    fs = found(book(tmp_path, build), M.LABEL)
    assert any("1.33 (4/3)" in f.what and f.cells == "F2" for f in fs)
    avg = next(f for f in fs if "averaged over different years" in f.what)
    assert "2022A-2026P" in avg.what and "2024A-2026P" in avg.what


def test_plain_years_without_a_or_p_use_where_typed_numbers_turn_into_formulas(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["", "Fiscal year", 2021, "=C1+1", "=D1+1", "=E1+1", "=F1+1", "=G1+1"])
    for r, name in enumerate(["Revenue", "Costs", "EBITDA"], start=2):
        ws.append(["", name, 1, 2, 3, f"=E{r}*1.1", f"=F{r}*1.1", f"=G{r}*1.1"])
    path = tmp_path / "plain.xlsx"
    wb.save(path)
    # openpyxl does not work out formulas, so the year row has no values: the checks need values to find years,
    # which Excel saves with the file. Here the year row is all formulas, so no tab is read (and nothing breaks).
    res = M.review(path)
    assert res.problems == [] and isinstance(res.findings, list)


def test_the_model_file_is_never_changed(tmp_path):
    def build(wb, ws):
        ws.append(["", "Total revenue", 500, 570, 610, 690, 760, 0, 0])
    path = book(tmp_path, build)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    M.review(path)
    M.review(path.read_bytes(), "model.xlsx")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_a_file_that_is_not_a_workbook_says_so(tmp_path):
    p = tmp_path / "bad.xlsx"
    p.write_bytes(b"not a workbook")
    assert M.review(p).problems and "Could not open" in M.review(p).problems[0]
