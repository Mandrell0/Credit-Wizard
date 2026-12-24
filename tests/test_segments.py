"""Milestone 9 step c: segment numbers from the 10-Ks (read through the AI chat) and the model compared with them."""
import hashlib
import json

import openpyxl
import pytest

from engine import documents as D
from engine import model_compare as C
from engine import segments as S

PAGE_NOTE = """3. Segment Reporting and Geographic Information
We are organized into two reportable segments: Trucks and Boats.
Selected financial data for our segments is as follows:
(in millions) 2025 2024 2023
Revenue
Trucks $ 600 $ 550 $ 500
Boats 400 380 350
Total $ 1,000 $ 930 $ 850
Purchased transportation
Trucks 120 110 100
Boats 80 76 70
Salaries
Trucks 200 190 180
Boats 150 140 130
Shipments per day 5,100 5,000 4,800"""


def doc(text=PAGE_NOTE, name="Co 2025 10-K.pdf", fp="f2025"):
    pages = [D.Page(1, "Cover page", "Cover page" * 20), D.Page(2, text, text)]
    return D.Document(name=name, fingerprint=fp, doc_type="10k", date=None, pages=pages, reader="test")


def item(segment, name, kind, values, quote, page=2):
    return {"segment": segment, "item": name, "kind": kind, "unit": "$ millions",
            "values": {str(k): v for k, v in values.items()}, "sources": [{"page": page, "quote": quote}]}


def answer(items, years=(2025, 2024, 2023)):
    return {"company": "Co", "units": "millions of US dollars", "years": list(years),
            "segments": ["Trucks", "Boats"], "items": items}


GOOD = [item("Trucks", "Revenue", "revenue", {2025: 600, 2024: 550, 2023: 500}, "Trucks $ 600 $ 550 $ 500"),
        item("Boats", "Revenue", "revenue", {2025: 400, 2024: 380, 2023: 350}, "Boats 400 380 350"),
        item("Total", "Revenue", "revenue", {2025: 1000, 2024: 930, 2023: 850}, "Total $ 1,000 $ 930 $ 850"),
        item("Trucks", "Purchased transportation", "cost", {2025: 120, 2024: 110, 2023: 100}, "Trucks 120 110 100"),
        item("Boats", "Purchased transportation", "cost", {2025: 80, 2024: 76, 2023: 70}, "Boats 80 76 70"),
        item("Trucks", "Salaries", "cost", {2025: 200, 2024: 190, 2023: 180}, "Trucks 200 190 180"),
        item("Boats", "Salaries", "cost", {2025: 150, 2024: 140, 2023: 130}, "Boats 150 140 130"),
        {**item("Trucks", "Shipments per day", "measure", {2025: 5100, 2024: 5000, 2023: 4800},
                "Shipments per day 5,100 5,000 4,800"), "unit": "shipments"}]


def history(items=GOOD):
    return S.combine([S.check_reading(answer(items), doc())])


# ---------------------------------------------------------------------------------------------- the reading

def test_the_file_for_the_ai_holds_the_segment_note_and_the_instructions():
    text = S.reading_file(doc())
    assert "INSTRUCTIONS FOR THE AI" in text and '<page number="2">' in text and "Trucks $ 600" in text
    assert '<page number="1">' not in text                                     # the cover page is left out


def test_replies_that_cannot_be_used_say_why():
    for bad, words in (("", "empty"), ("no json here", "no JSON"), ('{"items": [', "stops partway"),
                       (S.reading_file(doc()), "file the app made"), ('{"company": "Co"}', "no \"items\"")):
        with pytest.raises(S.ReplyError) as e:
            S.parse_reply(bad)
        assert words in " ".join(e.value.problems)
    assert S.parse_reply("```json\n" + json.dumps(answer(GOOD)) + "\n```")["company"] == "Co"


def test_every_number_must_be_in_its_quote_and_every_quote_on_its_page():
    items = [item("Trucks", "Revenue", "revenue", {2025: 600, 2024: 555}, "Trucks $ 600 $ 550 $ 500"),  # 555 wrong
             item("Boats", "Revenue", "revenue", {2025: 999}, "Boats 999 380 350"),                     # not on page
             item("Trucks", "Salaries", "cost", {2025: 200}, "Trucks 200 190 180", page=1),             # other page
             item("Boats", "Salaries", "cost", {2025: 150}, "")]
    rd = S.check_reading(answer(items), doc())
    checked = {i.segment + " " + i.item: (i.checked, i.problem) for i in rd.items}
    assert checked["Trucks Revenue"] == (True, "")                              # 2025 is proven: only 2024 is left out
    assert rd.items[0].values == {2025: 600} and rd.items[0].dropped == [2024]
    assert checked["Boats Revenue"] == (False, "a quote is not on its page")
    assert checked["Trucks Salaries"][0] is True                                # found on p.2 instead: fine
    assert checked["Boats Salaries"][0] is False
    assert len(S.combine([rd]).unverified) == 3


SM_PAGE = """For the year ended December 31, 2025
Midland Basin South Texas Uinta Basin
Total
(in millions)
Oil production revenue $1,249 $465 $847 $2,561
Total $1,372 $891 $875 $3,138
For the year ended December 31, 2024
Midland Basin South Texas Uinta Basin
Total
Oil production revenue $1,448 $543 $197 $2,187
Total $1,567 $900 $204 $2,671"""


def test_a_quote_that_is_not_word_for_word_is_replaced_by_the_line_the_10k_prints():
    """SM Energy: one table a year, and the AI put the column's heading in its quotes, so every line was left out."""
    def many(seg, name, kind, vals, quotes):
        return {**item(seg, name, kind, vals, ""), "sources": [{"page": 2, "quote": q} for q in quotes]}
    d = doc(SM_PAGE)
    rd = S.check_reading(answer([
        many("Midland Basin", "Revenue", "revenue", {2025: 1372, 2024: 1567},
             ["Midland Basin: Total $1,372", "Midland Basin: Total $1,567"]),
        many("South Texas", "Revenue: Oil production", "revenue_part", {2025: 465, 2024: 777},       # 777 is nowhere
             ["Oil production revenue South Texas $465", "Oil production revenue South Texas $777"])],
        years=(2025, 2024)), d)
    a, b = rd.items
    assert a.checked and a.values == {2025: 1372, 2024: 1567}
    assert a.sources[0]["quote"] == "Total $1,372 $891 $875 $3,138"
    assert b.checked and b.values == {2025: 465} and b.dropped == [2024]
    assert any("only 2024 left out" in x for x in S.combine([rd]).unverified)


def test_the_newer_10k_wins_a_year_both_give_and_the_difference_is_noted():
    old_text = "Revenue\nTrucks $ 480 $ 450 $ 420\nBoats 350 330 300\nTotal $ 830 $ 780 $ 720"
    old = S.check_reading(answer([item("Trucks", "Revenue", "revenue", {2023: 480, 2022: 450, 2021: 420},
                                       "Trucks $ 480 $ 450 $ 420")], years=(2023, 2022, 2021)),
                          doc(old_text, "Co 2023 10-K.pdf", "f2023"))
    new = S.check_reading(answer(GOOD), doc())
    h = S.combine([old, new])
    assert h.years == [2021, 2022, 2023, 2024, 2025]
    trucks = h.line("Trucks", "Revenue")
    assert trucks.values[2023] == 500 and trucks.sources[2023][0] == "Co 2025 10-K.pdf"
    assert trucks.values[2021] == 420
    assert any("Trucks: Revenue for 2023 is 500" in p and "480" in p for p in h.problems)


def test_segments_are_checked_to_add_up_to_the_total():
    assert "The segments add up to total revenue in every year." in history().checks
    page = PAGE_NOTE.replace("Total $ 1,000", "Total $ 1,100")
    items = [x for x in GOOD if x["segment"] != "Total"] + [
        item("Total", "Revenue", "revenue", {2025: 1100, 2024: 930, 2023: 850}, "Total $ 1,100 $ 930 $ 850")]
    h = S.combine([S.check_reading(answer(items), doc(page))])
    assert any("do not add up to total revenue (2025: segments 1,000 vs total 1,100)" in x for x in h.problems)


def test_saved_readings_round_trip(tmp_path):
    S.save_reading(tmp_path, "abc", answer(GOOD), "Claude")
    got = S.load_reading(tmp_path, "abc")
    assert got["prompt_version"] == S.PROMPT_VERSION and got["answer"]["items"][0]["item"] == "Revenue"
    assert S.load_reading(tmp_path, "missing") is None


# ---------------------------------------------------------------------------------------------- the comparison

def model(tmp_path, rows, name="model.xlsx"):
    """A model in $000s with actual years 2023-2025 and two projected years."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Segments"
    ws.append(["", "Fiscal year", 2023, 2024, 2025, 2026, 2027])
    for r in rows:
        ws.append(["", *r])
    p = tmp_path / name
    wb.save(p)
    return p


def found(res, group):
    return {f.row: f for f in res.findings if f.group == group[0]}


def test_rows_are_matched_by_their_numbers_in_the_models_units(tmp_path):
    p = model(tmp_path, [["Trucks sales", 500000, 550000, 600000, 650000, 700000],
                         ["Boat revenue", 350000, 380000, 400000, 420000, 440000],
                         ["Shipments/day", 4800, 5000, 5100, 5200, 5300]])
    res = C.compare(p.read_bytes(), history(), "model.xlsx")
    m = found(res, C.MATCHES)
    assert set(m) == {"Trucks sales", "Boat revenue", "Shipments/day"}
    assert "thousands" in m["Trucks sales"].what and res.units["Segments"].startswith("the model is in thousands")
    assert "Co 2025 10-K.pdf, p.2" in m["Trucks sales"].source


def test_an_actual_year_that_differs_from_the_10k_is_listed(tmp_path):
    p = model(tmp_path, [["Trucks", 500000, 551000, 600000, 0, 0],
                         ["Total revenue", 850000, 930000, 1000000, 0, 0]])
    d = found(C.compare(p, history()), C.DIFFERS)
    assert list(d) == ["Trucks"] and d["Trucks"].cells == "D2"
    assert "2024: the model has 551,000, the 10-K says 550" in d["Trucks"].what


def test_a_total_off_by_rounding_or_missing_corporate_is_explained(tmp_path):
    page = PAGE_NOTE.replace("Total $ 1,000", "Total $ 1,001") + "\nCorporate salaries 30 30 30\nTotal salaries 380 360 340"
    items = [x for x in GOOD if x["segment"] != "Total"] + [
        item("Total", "Revenue", "revenue", {2025: 1001, 2024: 930, 2023: 850}, "Total $ 1,001 $ 930 $ 850"),
        item("Corporate", "Salaries", "cost", {2025: 30, 2024: 30, 2023: 30}, "Corporate salaries 30 30 30"),
        item("Total", "Salaries", "cost", {2025: 380, 2024: 360, 2023: 340}, "Total salaries 380 360 340")]
    h = S.combine([S.check_reading(answer(items), doc(page))])
    p = model(tmp_path, [["Trucks", 500000, 550000, 600000, 0, 0],
                         ["Total revenue", 850000, 930000, 1000000, 0, 0],      # segments added: 1 short
                         ["Total salaries", 310000, 330000, 350000, 0, 0]])     # segments without Corporate
    d = found(C.compare(p, h), C.DIFFERS)
    assert "only rounding" in d["Total revenue"].fix
    assert "leaves out Corporate (30 in 2023; 30 in 2024; 30 in 2025)" in d["Total salaries"].fix


def test_rows_that_add_up_several_10k_lines_check_out(tmp_path):
    p = model(tmp_path, [["Trucks", 500000, 550000, 600000, 0, 0],                  # tells the units
                         ["Trucks costs", 280000, 300000, 320000, 0, 0],            # PT + salaries
                         ["Trucks contribution", 220000, 250000, 280000, 0, 0]])     # revenue - PT - salaries
    b = found(C.compare(p, history()), C.BUILT)
    assert "Trucks: Purchased transportation + Trucks: Salaries" in b["Trucks costs"].what
    assert "Trucks: Revenue - Trucks: Purchased transportation - Trucks: Salaries" in b["Trucks contribution"].what


def test_10k_lines_the_model_does_not_use_are_suggested_as_optional(tmp_path):
    p = model(tmp_path, [["Trucks", 500000, 550000, 600000, 0, 0]])
    miss = found(C.compare(p, history()), C.MISSING)
    assert "Boats: Revenue" in miss and "Trucks: Shipments per day" in miss
    assert miss["Trucks: Shipments per day"].fix.startswith("Optional")
    assert "Trucks: Revenue" not in miss


def test_a_model_of_another_company_matches_nothing_and_says_so(tmp_path):
    p = model(tmp_path, [["Oil production", 12345, 23456, 34567, 0, 0]])
    res = C.compare(p, history())
    assert all(f.group == C.NOTES[0] for f in res.findings) and "same company" in res.problems[0]


def test_ratios_and_rows_of_years_are_never_matched(tmp_path):
    p = model(tmp_path, [["Quick ratio", 0.5, 0.55, 0.6, 0, 0], ["Year", 2023, 2024, 2025, 2026, 2027],
                         ["Trucks", 500000, 550000, 600000, 0, 0]])
    rows = {f.row for f in C.compare(p, history()).findings}
    assert "Quick ratio" not in rows and "Year" not in rows


def test_the_model_is_never_changed_by_the_comparison(tmp_path):
    p = model(tmp_path, [["Trucks", 500000, 551000, 600000, 0, 0]])
    before = hashlib.sha256(p.read_bytes()).hexdigest()
    C.compare(p, history())
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before


def test_the_xpo_sample_readings_all_check_out_against_the_10ks():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "fixtures" / "segments"
    readings = []
    for f in sorted((root / "docs").glob("*.json")):
        d = D.load(root / "docs", f.stem)
        readings.append(S.check_reading(json.loads((root / f"{Path(d.name).stem}.json").read_text("utf-8")), d))
    assert len(readings) == 2 and all(not r.unverified for r in readings)
    h = S.combine(readings)
    assert h.years == [2021, 2022, 2023, 2024, 2025] and not h.problems
    assert h.line("North American LTL", "Revenue").values[2024] == 4899


def test_a_reply_with_several_answers_or_extra_text_still_reads():
    one = answer(GOOD)
    a25 = {**one, "file": "XPO 2025 10-K.pdf", "document": "10-K for the year ended December 31, 2025"}
    a23 = {**one, "file": "XPO 2023 10-K.pdf", "document": "10-K for the year ended December 31, 2023",
           "company": "Co 2023"}
    # what gave "Extra data" before: two answers pasted together, and an answer followed by a note with braces
    both = "```json\n" + json.dumps(a25) + "\n```\n\nNext file:\n```json\n" + json.dumps(a23) + "\n```"
    assert S.parse_reply(both, "XPO 2023 10-K.pdf")["company"] == "Co 2023"         # picked by the file name
    assert S.parse_reply(both, "XPO 2025 10-K.pdf")["file"] == "XPO 2025 10-K.pdf"
    no_files = json.dumps({**a25, "file": None}) + json.dumps({**a23, "file": None})
    assert S.parse_reply(no_files, "Annual report 2023.pdf")["company"] == "Co 2023"   # else by the year
    assert S.parse_reply(json.dumps(one) + "\n\nNote: values are in {millions}.")["company"] == "Co"
    assert S.parse_reply(json.dumps(one) + "\n" + json.dumps(one))["company"] == "Co"    # the same answer twice
    with pytest.raises(S.ReplyError) as e:
        S.parse_reply(both, "Some other file.pdf")
    assert "holds 2 answers" in e.value.problems[0] and "copy button" in e.value.problems[0]
    assert "next" in S.NEXT_MESSAGE and "one at a time" in S.PASTE_MESSAGE
    assert "that file" in e.value.message                         # the fix-up message never restarts the chat


def test_segment_sentences_are_kept_only_when_their_quote_is_on_the_page():
    good = {**answer(GOOD), "segment_descriptions": [
        {"segment": "Trucks", "description": "Moves freight by truck.", "page": 2, "quote": "Trucks $ 600"},
        {"segment": "Boats", "description": "Made up.", "page": 2, "quote": "a sentence that is not there"}]}
    rd = S.check_reading(good, doc())
    assert rd.descriptions == {"Trucks": "Moves freight by truck."}
    assert S.combine([rd]).descriptions == {"Trucks": "Moves freight by truck."}
    assert S.check_reading(answer(GOOD), doc()).descriptions == {}                 # older readings: none


def test_every_build_line_says_what_it_is():
    from engine import line_help as L
    seg = "North American LTL"
    assert "price charged per 100 pounds" in L.explain_build(
        "Gross revenue per hundredweight, excluding fuel surcharges", seg)          # not the fuel surcharge text
    assert "weight of freight" in L.explain_build("Pounds per day (thousands)", seg)
    assert "diesel" in L.explain_build("Fuel surcharge revenue", seg)
    assert L.explain_build(f"{seg} revenue", seg).startswith("All the money the North American LTL segment")
    assert L.explain_build("Purchased transportation, % of revenue", seg).startswith(
        "The share of North American LTL's revenue spent on purchased transportation.")
    assert "pension plans" in L.explain_build("Pension (income) expense", seg)    # the cost, not the liability
    assert "efficiency" in L.explain_build("Adjusted operating ratio", seg)
    assert L.explain_build("Stores", "Retail", "stores")                          # never empty
