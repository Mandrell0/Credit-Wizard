"""The builds, the 10-K check and the consolidations work even when the 10-Ks' readings are missing or unusable."""
import openpyxl
import pytest

from engine import segment_build, statements as T, whole_company as W
from test_statements import reading


def statements():
    return T.collect([reading()])


def test_the_whole_company_is_one_segment_when_there_are_no_segment_numbers():
    h = W.history(statements(), "Co")
    assert h.whole and h.segments == ["Whole company"] and h.years == [2023, 2024, 2025]
    kinds = {x.item: x.kind for x in h.lines}
    assert kinds["Salaries"] == "cost" and kinds["Purchased transportation"] == "cost"
    assert not any("Interest" in k or "Net income" in k or "Operating income" in k for k in kinds)
    assert kinds["Depreciation and amortization"] == "other"                 # not a running cost
    profit = next(x for x in h.lines if x.kind == "profit")
    costs = [x for x in h.lines if x.kind == "cost"]
    assert profit.values[2025] == pytest.approx(1000 - sum(x.values[2025] for x in costs))
    assert segment_build.buildable(h)


def test_no_revenue_no_build_and_no_crash():
    assert W.history(None) is None
    assert W.history(T.Statements("millions of US dollars", [2025], [])) is None


def test_depreciation_inside_the_costs_is_taken_out_only_when_every_year_has_it():
    st = statements()
    full = W.history(st, "Co", {2023: 20, 2024: 22, 2025: 25})
    sal = next(x for x in full.lines if x.item.startswith("Salaries"))
    assert sal.item.endswith("(without D&A)") and sal.values[2025] == 375
    part = W.history(st, "Co", {2025: 25})
    assert next(x for x in part.lines if x.item.startswith("Salaries")).values[2025] == 400


def combined_model(tmp_path):
    """A merged company's model: the same lines, none of the 10-K's numbers, and its own names."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "IS"
    ws.append(["(in millions)", 2023, 2024, 2025, "2026P", "2027P"])
    for name, a, b, c in (("Total revenue", 1600, 1900, 2200), ("Salaries", -700, -790, -880),
                          ("Purchased transportation", -330, -370, -410), ("Interest expense", -55, -61, -66),
                          ("Net income", 300, 350, 410)):
        ws.append([name, a, b, c, None, None])
        r = ws.max_row
        ws.cell(r, 5, f"=D{r}*1.05"), ws.cell(r, 6, f"=E{r}*1.05")
    p = tmp_path / "combined.xlsx"
    wb.save(p)
    return p.read_bytes()


def test_a_combined_companys_rows_are_found_by_name(tmp_path):
    """SM Energy with Civitas: no past year matches the 10-K, and nearly every line said it had no projected years."""
    groups = {g.name: g for g in T.layout(statements(), combined_model(tmp_path))}
    named = {n for n, g in groups.items() if g.named}
    assert {"Salaries", "Purchased transportation"} <= named, named
    assert "row 3" in str(groups["Salaries"].model) and "row 4" in str(groups["Purchased transportation"].model)
    assert not any(g.named for n, g in groups.items() if "Insurance" in n)         # the model has no such row
