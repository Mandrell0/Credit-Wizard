"""The checks that catch a thin or wrong build, and the second reading of the 10-K."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from engine import build_check as K
from engine import cost_build as C
from engine import documents as D
from engine import ltm as L
from engine import segment_build as B
from engine import segments as S
from test_sales_by_product import history, line

APP = str(Path(__file__).resolve().parent.parent / "app.py")
TABLE = """What we sold in each part of the business
2025 2024 2023
EIG
Instruments 3,464 3,233 3,268
Aerospace 1,455 1,427 1,356
Net sales 4,919 4,660 4,624
Segment note for EIG
Cost of sales 2,919 2,728 2,819
Selling expense 553 504 494
Segment Operating Income 1,447 1,428 1,311
Total depreciation and amortization 265 244 249"""


def doc(text=TABLE):
    return D.Document(name="Co 2025 10-K", fingerprint="k" * 20, doc_type="10k", date="2025-12-31", reader="test",
                      pages=[D.Page(1, "Cover page " * 9, "Cover page " * 9), D.Page(2, text, text)])


def item(seg, name, kind, row, *v, page=2):
    return {"segment": seg, "item": name, "kind": kind, "unit": "$ millions", "values": dict(zip(("2025", "2024", "2023"), v)),
            "sources": [{"page": page, "quote": row}]}


FIRST = {"units": "$ millions", "years": [2025, 2024, 2023], "segments": ["EIG"], "items": [
    item("EIG", "Net sales", "revenue", "Net sales 4,919 4,660 4,624", 4919, 4660, 4624),
    item("Total", "Net sales", "revenue", "Net sales 4,919 4,660 4,624", 4919, 4660, 4624),
    item("EIG", "Cost of sales", "cost", "Cost of sales 2,919 2,728 2,819", 2919, 2728, 2819),
    item("EIG", "Selling expense", "cost", "Selling expense 553 504 494", 553, 504, 494),
    item("EIG", "Segment Operating Income", "profit", "Segment Operating Income 1,447 1,428 1,311", 1447, 1428, 1311)]}
PARTS = [item("EIG", "Revenue by product: Instruments", "revenue_part", "Instruments 3,464 3,233 3,268", 3464, 3233, 3268),
         item("EIG", "Revenue by product: Aerospace", "revenue_part", "Aerospace 1,455 1,427 1,356", 1455, 1427, 1356)]
DA = item("EIG", "Total depreciation and amortization", "other", "Total depreciation and amortization 265 244 249", 265, 244, 249)


def found(answer, d=None, ltm=None):
    d = d or doc()
    rs = [S.check_reading(answer, d)]
    h = S.combine(rs)
    a = B.build(h)
    c = C.build(h, a)
    return [f.text for f in K.revenue_findings(h, a, [d], ltm)], [f.text for f in K.cost_findings(h, a, c, rs, ltm)]


def test_a_split_the_reading_missed_is_found_by_its_numbers():
    rev, cost = found(FIRST)                                      # the table is under no usual heading
    assert len(rev) == 1 and "page 2: Instruments, Aerospace" in rev[0]
    assert len(cost) == 1 and "after depreciation and amortization" in cost[0]
    assert found({**FIRST, "items": FIRST["items"] + PARTS + [DA]}) == ([], [])


def test_a_split_by_country_does_not_hide_the_one_by_product():
    text = TABLE + "\nUnited States 2,919 2,660 2,624\nEurope 2,000 2,000 2,000\nNet sales 4,919 4,660 4,624"
    place = [item("EIG", "Revenue: United States", "revenue_part", "United States 2,919 2,660 2,624", 2919, 2660, 2624),
             item("EIG", "Revenue: Europe", "revenue_part", "Europe 2,000 2,000 2,000", 2000, 2000, 2000)]
    rev, _ = found({**FIRST, "items": FIRST["items"] + place + [DA]}, doc(text))
    assert len(rev) == 1 and "not split by product" in rev[0]


def test_segments_that_add_up_to_the_total_are_not_a_split():
    d = doc("EIG 3,000 1 1\nEMG 1,919 1 1\nTotal 4,919 2 2")
    assert K.splits(d, 4919.0) and not K.splits(d, 4919.0, ("EIG", "EMG"))


def test_ebitda_that_is_operating_income_is_caught_whatever_its_name():
    items = [i if i["kind"] != "profit" else {**i, "item": "Segment result"} for i in FIRST["items"]]
    oi = {**item("Total", "Operating income", "income_statement", "Segment Operating Income 1,447 1,428 1,311", 1447, 1428, 1311)}
    assert "equals operating income" in found({**FIRST, "items": items + [oi]})[1][0]


def test_a_projection_below_the_last_twelve_months_is_said_but_asks_for_no_reading():
    now = L.Ltm("LTM 9/30/26", "", {("All", "Total revenue"): 9000.0, ("All", "Adjusted EBITDA"): 9000.0})
    d = doc()
    h = S.combine([S.check_reading({**FIRST, "items": FIRST["items"] + PARTS + [DA]}, d)])
    a = B.build(h)
    got = K.revenue_findings(h, a, [d], now) + K.cost_findings(h, a, C.build(h, a), [], now)
    assert len(got) == 2 and all("below the last twelve months" in f.text and not f.reread for f in got)


def test_the_xpo_sample_raises_no_false_alarm():
    folder = Path(APP).parent / "fixtures" / "segments"
    docs = [D.load(folder / "docs", p.stem) for p in sorted((folder / "docs").glob("*.json"))]
    rs = [S.check_reading(json.loads((folder / f"{Path(d.name).stem}.json").read_text(encoding="utf-8")), d) for d in docs]
    h = S.combine(rs)
    a = B.build(h)
    assert K.revenue_findings(h, a, docs) == [] and K.cost_findings(h, a, C.build(h, a), rs) == []


def test_the_file_shows_what_was_read_and_what_to_look_for():
    h = S.combine([S.check_reading(FIRST, doc())])
    t = K.check_file(doc(), K.REVENUE, h, K.revenue_findings(h, B.build(h), [doc()]))
    assert "- EIG | Net sales | revenue | 2023: 4,624, 2024: 4,660, 2025: 4,919" in t and "by product line, end market" in t
    assert "page 2: Instruments, Aerospace" in t and '<page number="2">' in t
    assert "Depreciation and amortization by segment" in K.check_file(doc(), K.COST, h, [])


def test_the_second_reading_adds_and_corrects_but_never_takes_an_unproven_number():
    wrong = {**FIRST, "items": [{**i, "values": {"2025": 504, "2024": 504, "2023": 494}} if i["item"] == "Selling expense" else i
                                for i in FIRST["items"]]}
    made_up = item("EIG", "Rent", "cost", "Rent 77 66 55", 77, 66, 55)
    same = item("EIG", "Cost of goods sold", "cost", "Cost of sales 2,919 2,728 2,819", 2919, 2728, 2819)
    fix = item("EIG", "Selling expense", "cost", "Selling expense 553 504 494", 553, 504, 494)
    out, added, fixed, failed = K.merge(wrong, {"items": PARTS + [DA, made_up, same, fix]}, doc())
    assert len(added) == 3 and fixed == ["EIG: Selling expense"] and failed == ["EIG: Rent"]
    assert found(out) == ([], []) and "Cost of goods sold" not in json.dumps(out)
    assert K.merge(FIRST, {"items": []}, doc())[1:] == ([], [], [])


def test_undoing_a_check_brings_back_a_corrected_number():
    wrong = item("EIG", "Selling expense", "cost", "Cost of sales 2,919 2,728 2,819", 2919, 2728, 2819)
    first = {**FIRST, "items": FIRST["items"][:3] + [wrong] + FIRST["items"][4:]}
    replies = [{"kind": "cost", "reply": {"items": [FIRST["items"][3]]}}, {"kind": "revenue", "reply": {"items": PARTS}}]
    now = first
    for r in replies:
        now = K.merge(now, r["reply"], doc())[0]
    saved = {"first": first, "seconds": replies, "answer": now}
    back, rest = K.undo(saved, "cost", doc())
    assert back["items"] == first["items"] + PARTS and rest == replies[1:]
    assert K.undo({**saved, "seconds": rest}, "revenue", doc()) == (first, [])


def test_a_reply_that_found_nothing_is_accepted():
    assert K.parse('```json\n{"items": [], "not_found": ["volumes"]}\n```', "Co 2025 10-K")["items"] == []
    with pytest.raises(S.ReplyError):
        K.parse("I could not find anything.", "Co 2025 10-K")


def test_the_dropdown_opens_itself_and_the_reply_repairs_both_builds(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    d = doc()
    S.save_reading(tmp_path, d.fingerprint, FIRST)
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Build and Improve the Model"
    at.session_state["sec_core"] = {"cik": 1, "ticker": "CO", "name": "Co", "since": "2021-12-24", "tenks": [d], "guides": [],
                                    "eightks": [], "eight_list": []}

    def box(kind):
        return next(s for s in at.selectbox if s.label.startswith(f"Does this {kind} build look right? (")
                    and "detailed enough" in s.label and "wrong numbers" in s.label)

    at.run()
    assert not at.exception, at.exception
    assert box("revenue").value == box("cost").value == "No, check it again"
    assert any("Instruments, Aerospace" in str(w.value) for w in at.warning)
    for kind, items in (("revenue", PARTS), ("cost", [DA])):
        next(t for t in at.text_area if t.key.startswith(f"bc_paste_{kind}")).set_value(json.dumps({"items": items})).run()
        next(b for b in at.button if b.key.startswith(f"bc_check_{kind}")).click().run()
        assert not at.exception, at.exception
        assert box(kind).value == "Yes"
        assert any(f"The {kind} build was updated" in str(x.value) for x in at.success)
        assert any(f"read again: {len(items)} added." in str(x.value) for x in at.success)
    tables = " ".join(str(m.value) for m in at.markdown if "ct build" in str(m.value))
    assert "Instruments" in tables and "1,712" in tables                                    # EBITDA: 1,447 + 265
    assert not any("Check this build" in str(w.value) for w in at.warning)
    # the second check of one build is undone, the other build's stays
    def saved():
        return S.load_reading(tmp_path, doc().fingerprint)
    names = lambda: {i["item"] for i in saved()["answer"]["items"]}                          # noqa: E731
    at.button(key="bc_undo_revenue").click().run()
    assert not at.exception, at.exception
    assert not any(n.startswith("Revenue by product") for n in names()) and DA["item"] in names()
    assert any("The original revenue build is back" in str(x.value) for x in at.success)
    assert box("revenue").value == "Yes" and not [b for b in at.button if b.key == "bc_undo_revenue"]
    at.button(key="bc_undo_cost").click().run()
    assert not at.exception and saved()["answer"] == FIRST and "seconds" not in saved()
    box("cost").select("No, check it again").run()                                           # asked for by hand
    assert [t for t in at.text_area if t.key.startswith("bc_paste_cost")]


def test_a_second_check_that_changes_nothing_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    d = doc(TABLE + "\nIncinerator capacity 561 491 491")
    S.save_reading(tmp_path, d.fingerprint, {**FIRST, "items": FIRST["items"] + PARTS + [DA]})
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Build and Improve the Model"
    at.session_state["sec_core"] = {"cik": 1, "ticker": "CO", "name": "Co", "since": "2021-12-24", "tenks": [d], "guides": [],
                                    "eightks": [], "eight_list": []}
    at.run()
    box = next(s for s in at.selectbox if s.label.startswith("Does this revenue build look right?"))
    if box.value == "Yes":
        box.select("No, check it again").run()
    more = {**item("EIG", "Incinerator capacity", "measure", "Incinerator capacity 561 491 491", 561, 491, 491), "unit": "tons"}
    next(t for t in at.text_area if t.key.startswith("bc_paste_revenue")).set_value(json.dumps({"items": [more]})).run()
    next(b for b in at.button if b.key.startswith("bc_check_revenue")).click().run()
    assert not at.exception, at.exception
    assert any("The revenue build did not change" in str(x.value) for x in at.info)
    assert not any("build was updated" in str(x.value) for x in at.success)
