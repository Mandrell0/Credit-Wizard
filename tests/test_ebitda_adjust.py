"""The company's own EBITDA adjustments: found, checked against the page, and put on the Adjusted EBITDA tab."""
import copy
import json
from pathlib import Path

import openpyxl
from streamlit.testing.v1 import AppTest

from engine import documents as D
from engine import ebitda_adjust as A
from engine import model_build as MB

TABLE = """Reconciliation of net income to Adjusted EBITDA
(in thousands) 2025 2024
Net income
$127,720 $105,547
Interest expense, net 1,318 6,847
Income tax expense 43,926 33,228
Depreciation and amortization 17,223 16,736
Share-based compensation expense 14,785 8,609
Impairment 7,394 —
Restructuring (1,200) 3,154
Adjusted EBITDA
$211,166 $174,121
"""
ROWS = [("Net income", "net_income", 127720, 105547, "Net income\n$127,720 $105,547"),
        ("Interest expense, net", "interest", 1318, 6847, "Interest expense, net 1,318 6,847"),
        ("Income tax expense", "tax", 43926, 33228, "Income tax expense 43,926 33,228"),
        ("Depreciation and amortization", "d_and_a", 17223, 16736, "Depreciation and amortization 17,223 16,736"),
        ("Share-based compensation expense", "adjustment", 14785, 8609, "Share-based compensation expense 14,785 8,609"),
        ("Impairment", "adjustment", 7394, 0, "Impairment 7,394 —"),
        ("Restructuring", "adjustment", -1200, 3154, "Restructuring (1,200) 3,154"),
        ("Adjusted EBITDA", "adjusted_ebitda", 211166, 174121, "Adjusted EBITDA\n$211,166 $174,121")]


def doc(text=TABLE, kind="10k", name="ACME 10-K FY2025"):
    return D.from_text(text, name, kind)


def answer(d):
    return {"company": "Acme", "units": "in thousands of US dollars", "periods": {"2025": "2025-09-27", "2024": "2024-09-28"},
            "items": [{"item": n, "kind": k, "values": {"2025": a, "2024": b},
                       "sources": [{"document": d.name, "page": 1, "quote": q}]} for n, k, a, b, q in ROWS]}


def sheet(own=(5000, 6000, 6000)):
    ws = openpyxl.Workbook().active
    ws["C7"] = "Stock-based compensation"
    ws["D7"], ws["E7"], ws["F7"] = own
    return ws


def names(ws):
    return [ws[f"C{r}"].value for r in A.ROWS if ws[f"C{r}"].value]


def test_the_table_is_found_and_a_document_without_it_says_so():
    d, bare = doc(), doc("Adjusted EBITDA is a non-GAAP measure.\nNet income was $5.\n", "10q", "ACME 10-Q")
    assert A.pages(d) == [1] and A.pages(bare) == []
    assert A.candidates([d], [bare]) == [d]                      # then the investor presentation is asked for
    assert "Share-based compensation expense 14,785" in A.reading_file([d]) and "ACME 10-Q" not in A.reading_file([d, bare])


def test_both_fiscal_years_are_read_and_checked():
    d = doc()
    adj = A.read(answer(d), [d])
    assert adj.years == ["2025", "2024"] and not adj.problems and not adj.odd and A.problem(adj) == ""


def test_a_number_that_is_not_in_the_document_is_refused():
    d = doc()
    bad = answer(d)
    bad["items"][4]["values"]["2025"] = 99999
    adj = A.read(bad, [d])
    assert adj.problems == ["Share-based compensation expense"] and "don't add up" in A.problem(adj)
    made_up = answer(d)
    made_up["items"][5]["sources"][0]["quote"] = "Impairment 7,394 55"
    assert "Impairment" in A.read(made_up, [d]).problems
    left_out = copy.deepcopy(answer(d))
    del left_out["items"][6]
    assert A.read(left_out, [d]).odd == ["2025", "2024"]


def test_the_tab_ends_on_the_companys_own_total():
    d, ws = doc(), sheet()
    adj = A.read(answer(d), [d])
    assert A.into_sheet(ws, adj, ["2024-09-28", "2025-09-27"], MB._put, "0", True, "2025-09-27")
    assert names(ws) == ["Share-based compensation expense", "Impairment", "Restructuring", A.PLUG]
    assert [ws[f"{c}7"].value for c in "DEF"] == [8609, 14785, 14785]             # no 10-Q since: the LTM is the year
    assert ws["E10"].value == "=211166.0-E6-SUM(E7:E9)" and ws["D22"].value == 174121


def test_a_list_that_starts_at_net_income_leaves_nothing_over():
    """Clean Harbors 2025: its list has other income and the cost of repaying debt early in it, which operating profit never had."""
    d, ws = doc(), sheet()
    adj = A.read(answer(d), [d])
    ends = ["2024-09-28", "2025-09-27"]
    starts = [("EBITDA (net income + interest + taxes + D&A)", {"D": ("=NI24", 162358), "E": ("=NI25", 190187), "F": ("=NI25", 190187)}),
              ("EBITDA (operating profit + D&A)", {"D": ("=OP24", 162000), "E": ("=OP25", 192000), "F": ("=OP25", 192000)})]
    assert A.into_sheet(ws, adj, ends, MB._put, "0", True, "2025-09-27", starts)
    assert names(ws) == ["Share-based compensation expense", "Impairment", "Restructuring"]            # no leftover row
    assert ws["E6"].value == "=NI25" and ws["B6"].value.startswith("EBITDA (net income")
    odd = [(starts[0][0], {c: (x, v + 500) for c, (x, v) in starts[0][1].items()})]                   # nothing leads to it: the rest is shown
    ws = sheet()
    A.into_sheet(ws, adj, ends, MB._put, "0", True, "2025-09-27", odd)
    assert names(ws)[-1] == A.PLUG


def test_the_last_twelve_months_need_a_table_for_the_same_quarter():
    d = doc()
    adj = A.read(answer(d), [d])
    ws = sheet()
    A.into_sheet(ws, adj, ["2024-09-28", "2025-09-27"], MB._put, "0", True, "2026-06-27")
    assert ws["F7"].value is None and ws["F10"].value == 6000 and ws["C10"].value == A.KEPT      # the app's own stays
    adj.periods.update({"ytd": "2026-06-27", "ytd_prior": "2025-06-28"})
    for x, now, before in zip(adj.lines, (9, 9, 9, 9, 12000, 0, 100, 160000), (9, 9, 9, 9, 11000, 7394, 0, 150000)):
        x.values.update(ytd=now, ytd_prior=before)
    ws = sheet()
    A.into_sheet(ws, adj, ["2024-09-28", "2025-09-27"], MB._put, "0", True, "2026-06-27")
    assert [ws[f"F{r}"].value for r in (7, 8, 9)] == [15785, 0, -1100] and ws["F22"].value == 221166


def test_other_years_are_left_alone_and_many_lines_fit():
    d = doc()
    adj = A.read(answer(d), [d])
    ws = sheet()
    assert not A.into_sheet(ws, adj, ["2020-09-28", "2021-09-27"], MB._put, "0") and ws["C7"].value == "Stock-based compensation"
    adj.lines += [A.Line(f"Small {i}", "adjustment", {"2025": 10.0 + i, "2024": 5.0}) for i in range(12)]
    A.into_sheet(ws, adj, ["2024-09-28", "2025-09-27"], MB._put, "0")
    got = names(ws)
    assert len(got) <= 10 and any(n.startswith("Other (") for n in got) and got[-1] == A.PLUG
    want = sum(x.values["2025"] for x in adj.of("adjustment"))
    assert abs(sum(ws[f"E{r}"].value for r in A.ROWS if isinstance(ws[f"E{r}"].value, (int, float))) - want) < 0.01


APP = str(Path(__file__).resolve().parent.parent / "app.py")
BARE = "Adjusted EBITDA is a non-GAAP measure.\nNet income was $5.\n"


def _screen(tenk, others, tmp_path, monkeypatch):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Build and Improve the Model"
    at.session_state["sec_core"] = {"cik": 1, "ticker": "ACME", "name": "Acme", "since": "2021-12-24", "tenks": [tenk],
                                    "guides": others, "eightks": [], "eight_list": []}
    at.run()
    assert not at.exception, at.exception
    return at


def test_without_the_table_the_box_asks_for_the_investor_presentation(tmp_path, monkeypatch):
    at = _screen(doc(BARE), [doc(BARE, "10q", "ACME 10-Q")], tmp_path, monkeypatch)
    assert any(e.label == "Optional EBITDA adjustments" for e in at.expander)
    assert any("ACME 10-Q has no table of EBITDA adjustments" in str(i.value) and "Add the investor presentation" in str(i.value)
               for i in at.info)
    assert not [t for t in at.text_area if t.key.startswith("adj_paste_")]


def test_the_pasted_reply_is_checked_and_kept_for_the_model(tmp_path, monkeypatch):
    d = doc()
    at = _screen(d, [], tmp_path, monkeypatch)
    tag = d.fingerprint[:12]
    wrong = answer(d)
    wrong["items"][4]["values"]["2025"] = 99999
    at.text_area(key=f"adj_paste_{tag}").set_value(json.dumps(wrong))
    at.button(key=f"adj_check_{tag}").click().run()
    assert any("not found" in str(e.value).lower() or "add up" in str(e.value) for e in at.error)
    assert "mr_adjust" not in at.session_state
    at.text_area(key=f"adj_paste_{tag}").set_value(json.dumps(answer(d)))
    at.button(key=f"adj_check_{tag}").click().run()
    assert not at.exception and not at.error
    assert at.session_state["mr_adjust"][1].years == ["2025", "2024"]
    assert not any("EBITDA adjustments" in e.label for e in at.expander)     # read: gone from the first tab, shown in the second
    assert "Share-based compensation expense" in " ".join(str(m.value) for m in at.markdown)
    at.button(key=f"adj_again_{tag}").click().run()                       # read again: back to the paste box
    assert not at.exception and "mr_adjust" not in at.session_state
