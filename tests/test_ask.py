"""Ask a question (Milestone 9 step e): the file for the AI and the checks on its reply."""

import json
import re
from pathlib import Path

import openpyxl
import pytest

from engine import ask
from engine import documents as D

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"
Q = "Why does the model project the LTL operating ratio to improve, and what did management guide for it?"


def docs():
    out = []
    for folder in ("fixtures/segments/docs", "fixtures/guidance/docs"):
        out += [D.load(ROOT / folder, p.stem) for p in sorted((ROOT / folder).glob("*.json"))]
    return out


def a_quote(doc, word="operating ratio"):
    """(page, eight words in a row) from the first page of doc that mentions word."""
    p = next(p for p in doc.pages if word in p.text.lower())
    i = p.text.lower().index(word)
    words = re.findall(r"[A-Za-z0-9%$.,']+", p.text[max(0, i - 60):i + 120])
    return p.number, " ".join(words[2:10])


def a_cell(tab="Financial model input"):
    ws = openpyxl.load_workbook(MODEL, data_only=True)[tab]
    for row in ws.iter_rows(min_row=10, max_row=60):
        for c in row:
            if isinstance(c.value, float) and abs(c.value) > 10:
                return c.coordinate, c.value
    raise AssertionError("no number found")


def test_the_file_holds_the_question_the_whole_model_and_the_pages_that_matter():
    d = docs()
    text, summ = ask.bundle(Q, (MODEL.read_bytes(), MODEL.name), d)
    assert text.startswith("INSTRUCTIONS FOR THE AI") and "Take your time" in text
    assert "QUESTION\n" + Q in text
    wb = openpyxl.load_workbook(MODEL)
    assert all(f'<tab name="{sn}">' in text for sn in wb.sheetnames)
    assert summ["model_notes"] == []                                    # the XPO model fits in full
    assert summ["tokens"] < 100_000
    picked = summ["pages"]
    assert picked and all(nums == sorted(nums) for nums in picked.values())
    for dn, nums in picked.items():
        doc = next(x for x in d if x.name == dn)
        for n in nums:
            assert f'<page number="{n}">' in text
            assert any(w[:6] in doc.page(n).text.lower() for w in ask.words(Q))
    assert "=[" not in text and re.search(r"[A-Z]+\d+=[^|\n]* \[=", text)   # formulas shown after values


def test_a_long_model_keeps_its_headings_and_the_rows_that_match_the_question():
    full, _ = ask.model_text(MODEL.read_bytes(), MODEL.name, "", limit=10 ** 9)
    text, notes = ask.model_text(MODEL.read_bytes(), MODEL.name, "shipments per day", limit=40_000)
    assert notes and len(text) < 46_000
    rows = [ln for ln in full.split("\n") if "shipments" in ln.lower()]
    assert rows and all(ln in text for ln in rows)                      # the matching rows are all kept
    for tab in re.findall(r'<tab name="([^"]+)">\n([^\n]*)', full):
        assert f'<tab name="{tab[0]}">\n{tab[1]}' in text                  # each tab keeps its first row


def test_each_point_of_the_reply_is_checked_against_its_page_or_cell():
    d = docs()
    tenk = next(x for x in d if "2025 10-K" in x.name)
    page, quote = a_quote(tenk)
    cell, value = a_cell()
    reply = {"question": Q, "answer": "Pricing and productivity.", "not_answered": "",
             "points": [
                 {"text": "found", "source": {"type": "filing", "document": tenk.name, "page": page, "quote": quote}},
                 {"text": "wrong page", "source": {"type": "filing", "document": tenk.name, "page": page + 3,
                                                   "quote": quote}},
                 {"text": "made up", "source": {"type": "filing", "document": tenk.name, "page": page,
                                                "quote": "the moon is made of green cheese"}},
                 {"text": "cell", "source": {"type": "model", "tab": "Financial model input", "cell": cell,
                                             "value": f"{value:,.1f}"}},
                 {"text": "wrong cell", "source": {"type": "model", "tab": "Financial model input", "cell": cell,
                                                   "value": "123456789"}},
                 {"text": "no tab", "source": {"type": "model", "tab": "Nope", "cell": "A1", "value": "1"}}]}
    ans = ask.check_reply("Here it is:\n```json\n" + json.dumps(reply) + "\n```", Q, d,
                          (MODEL.read_bytes(), MODEL.name))
    got = [(p.text, p.status, p.ok) for p in ans.points]
    assert got[0] == ("found", D.FOUND, True)
    assert got[1][1] in (D.OTHER_PAGE, D.FOUND) and (got[1][1] == D.FOUND) == (page + 3 == page)
    assert got[2] == ("made up", D.NOT_FOUND, False)
    assert got[3] == ("cell", "cell matches", True)
    assert got[4][1:] == ("cell differs", False)
    assert got[5][1:] == ("no such tab", False)
    assert ans.checked == 2
    fix = ask.fix_message(ans)
    assert "made up" in fix and "wrong cell" in fix and "found\"" not in fix


def test_replies_that_cannot_be_used_say_why():
    d = docs()
    with pytest.raises(ask.ReplyError, match="different question"):
        ask.check_reply(json.dumps({"question": "Something else?", "answer": "x", "points": []}), Q, d, None)
    with pytest.raises(ask.ReplyError, match="file the app made"):
        ask.check_reply(ask.INSTRUCTIONS + "{}", Q, d, None)
    with pytest.raises(ask.ReplyError, match="no JSON"):
        ask.check_reply("I could not find it.", Q, d, None)
    with pytest.raises(ask.ReplyError, match="stops partway"):
        ask.check_reply('{"question": "' + Q + '", "answer": "x", "points": [', Q, d, None)


def test_model_values_match_within_rounding():
    ok = ask._cell_ok
    assert ok("1,406.0", 1406.03) and ok("12.5%", 0.1253) and ok("1.98x", 1.9812) and ok("Base", "base")
    assert not ok("2,000", 1406) and not ok("7.6", 7.7) and not ok("1", None)
