"""The New 8-Ks tab: each holding's recent 8-Ks from SEC, one AI file, and the AI's grade read back with every quote
checked against the filing. No network: SEC's answers and the 8-Ks are made up."""
import datetime as dt
import json

from engine import eightk
from engine import portfolio as pf
from engine.sec_filings import Filing

ACME_8K = ("ACME FREIGHT, INC. FORM 8-K. Item 2.03 Creation of a Direct Financial Obligation. On December 10, 2026, "
           "the Company issued $500 million aggregate principal amount of 6.25% Senior Secured Notes due 2030. The "
           "notes are secured by first-priority liens on substantially all of the Company's assets. Proceeds will "
           "be used to repay borrowings under the revolving credit facility.")              # made up
BOND = pf.Position("Acme Freight", "ACME", "00000AAA1", "7.125% notes due 2031", 7.125, dt.date(2031, 6, 1), 400000,
                   rating="BB+", calls="2027 101.781%; 2028 100%")


def entry(acc="000000000026000001", text=ACME_8K):
    f = Filing("8-K", acc, "", "2026-12-11", "acme8k.htm", "2.03,9.01")
    return eightk.Entry("Acme Freight", "ACME", 1234, f, [BOND], [(1, text)])


def reply(**over):
    one = {"id": "ACME-2026-12-11-0001", "grade": 9, "read": "Read now",
           "headline": "$500mm secured notes now rank ahead of our unsecured 7.125% 2031s",
           "why_grade": "New secured debt primes our bond; not a 10 as the proceeds repay the revolver.",
           "what_changed": [{"point": "New $500mm secured notes", "quote": "issued $500 million aggregate principal "
                             "amount of 6.25% Senior Secured Notes due 2030", "page": 1}],
           "our_bond": [{"point": "Liens on nearly all assets rank ahead of us",
                         "quote": "secured by first-priority liens on substantially all of the Company’s assets",
                         "page": 1}],
           "numbers": [{"point": "6.25% coupon, due 2030", "quote": "made-up words not in the filing", "page": 1}],
           "watch": ["Secured leverage at the next 10-Q"]}
    one.update(over)
    return "Here you go:\n```json\n" + json.dumps([one]) + "\n```"


def test_the_ai_file_has_the_rules_our_bond_and_the_filing():
    text = eightk.ai_files([entry()], dt.date(2026, 12, 20))
    assert len(text) == 1
    t = text[0]
    assert "grade how much it matters to OUR BOND" in t and "=== ACME-2026-12-11-0001 ===" in t and "[Page 1]" in t
    assert "7.125% notes due 2031; 7.125% coupon; matures 2031-06-01; rated BB+; we hold $400,000 face" in t
    assert "Items: New debt" in t and "Senior Secured Notes" in t


def test_a_long_list_is_split_into_parts(monkeypatch):
    monkeypatch.setattr(eightk, "PART_CHARS", 6000)
    parts = eightk.ai_files([entry(str(i) * 18) for i in range(1, 6)])
    assert len(parts) > 1 and all("grade how much it matters" in p for p in parts)
    assert "part 1 of" in parts[0]


def test_the_reply_is_read_and_every_quote_checked():
    got, problems = eightk.read_replies(reply(), [entry()])
    g = got["000000000026000001"]
    assert g.grade == 9 and g.colour == eightk.RED and g.read == "Read now" and not problems
    assert len(g.changed) == 1 and len(g.bond) == 1                       # curly apostrophe still matches
    assert g.numbers == [] and len(g.unchecked) == 1                      # the made-up quote is dropped


def test_a_grade_with_no_quote_found_is_not_shown():
    bad = [{"point": "x", "quote": "nothing like this is in the filing at all", "page": 1}]
    got, _ = eightk.read_replies(reply(what_changed=bad, our_bond=bad, numbers=[]), [entry()])
    assert got["000000000026000001"].grade is None


def test_colours_grey_for_1_and_2_gold_to_7_red_from_8():
    assert [eightk.colour(n) for n in (1, 2, 3, 7, 8, 10)] == ["grey", "grey", "gold", "gold", "red", "red"]


def test_no_json_says_what_to_paste():
    got, problems = eightk.read_replies("Sorry, I can't help.", [entry()])
    assert got == {} and "No json block" in problems[0]


def test_recent_keeps_only_8ks_in_the_period(tmp_path):
    sub = {"filings": {"recent": {
        "form": ["8-K", "10-Q", "8-K", "8-K/A"], "accessionNumber": ["0000000000-26-000003", "0000000000-26-000002",
                                                                     "0000000000-25-000001", "0000000000-26-000004"],
        "filingDate": ["2026-12-11", "2026-11-01", "2026-09-01", "2026-12-15"], "reportDate": ["", "", "", ""],
        "primaryDocument": ["a.htm", "q.htm", "b.htm", "c.htm"], "items": ["2.03,9.01", "", "8.01", "2.03"],
        "primaryDocDescription": ["", "", "", ""]}}}
    fs = eightk.recent(1234, 30, dt.date(2026, 12, 20), cache=tmp_path, download=lambda url: json.dumps(sub).encode())
    assert [(f.form, f.filed) for f in fs] == [("8-K/A", "2026-12-15"), ("8-K", "2026-12-11")]


def test_the_tab_checks_sec_and_shows_the_grades(monkeypatch):
    from test_portfolio_app import open_portfolio, page
    from engine import sec_facts
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [("ACME", "Acme Freight", "1234")])
    monkeypatch.setattr(sec_facts, "find", lambda text, rows: [("ACME", "Acme Freight", "1234")]
                        if "ACME" in text.upper() else [])
    monkeypatch.setattr(eightk, "recent", lambda cik, days, today=None, **k: [entry().filing])
    monkeypatch.setattr(eightk, "read_pages", lambda e, **k: (setattr(e, "pages", [(1, ACME_8K)]), e)[1])
    at = open_portfolio(monkeypatch)
    assert at.tabs[0].label == "Manage the Portfolio"                      # nothing to read first once the holdings are in
    next(t for t in at.tabs if t.label == "New 8-Ks").button(key="pf_8k_go").click().run()
    assert not at.exception, at.exception
    text = page(at)
    assert "1 8-K in the last 30 days" in text and "Not graded" in text
    assert "Not found on SEC EDGAR, so no 8-Ks" in text                   # the other holdings: no SEC match, one line
    at.text_area(key="pf_8k_reply").set_value(reply()).run()
    at.button(key="pf_8k_grade").click().run()
    assert not at.exception, at.exception
    text = page(at)
    assert "9/10" in text and "read it now" in text and "What it means for our bond" in text
    assert any(x.label.startswith("Not checked (1)") for x in at.expander) and "Secured leverage at the next 10-Q" in text
    # the grade was kept: a new visit sees it without pasting, and nothing is left to grade
    again = open_portfolio(monkeypatch)
    again.button(key="pf_8k_go").click().run()
    assert not again.exception, again.exception
    assert "9/10" in page(again) and any("Every 8-K here has a grade" in x.value for x in again.success)
    again.checkbox(key="pf_8k_again").check().run()
    assert again.text_area(key="pf_8k_reply") is not None


def test_a_kept_grade_reads_back_the_same_and_only_for_its_own_filing():
    e = entry()
    g = eightk.read_replies(reply(), [e])[0][e.key]
    assert eightk.from_json(eightk.to_json(e, g), e) == g
    assert eightk.from_json(eightk.to_json(e, g), entry("000000000026000002")) is None
    assert eightk.from_json(b"not json", e) is None


def test_a_reply_goes_to_its_own_filing_when_the_list_has_changed():
    newer = entry("000000000026000009", "Item 5.07 Shareholder vote. Nothing about debt here at all.")
    got, problems = eightk.read_replies(reply(), [newer, entry()], graded=(newer.key,))
    assert list(got) == [entry().key] and got[entry().key].grade == 9 and not problems


def test_the_button_never_passes_off_an_old_list_as_todays(tmp_path):
    import os
    import time
    import pytest
    from engine.sec_filings import SecError
    sub = json.dumps({"filings": {"recent": {"form": []}}}).encode()
    eightk.recent(1234, 30, cache=tmp_path, download=lambda url: sub)
    saved = tmp_path / "1234" / "submissions.json"
    os.utime(saved, (time.time() - 3600,) * 2)                            # read an hour ago

    def down(url):
        raise SecError("Could not reach SEC.")
    with pytest.raises(SecError):
        eightk.recent(1234, 30, cache=tmp_path, download=down)


def test_the_8ks_are_listed_newest_first_whatever_the_company_or_grade(monkeypatch):
    import datetime as dt
    from dataclasses import replace
    from test_portfolio_app import open_portfolio
    at = open_portfolio(monkeypatch)
    es = []
    for company, filed in (("Acme Freight", "2026-12-01"), ("Beta Retail", "2026-12-20"), ("Acme Freight", "2026-12-22"), ("Beta Retail", "2026-12-05")):
        e = entry()
        es.append(replace(e, company=company, filing=replace(e.filing, filed=filed, acc=filed.replace("-", ""))))
    at.session_state["pf_8k"] = {"entries": es, "at": dt.datetime.now(dt.timezone.utc), "days": 30, "problems": [], "none": []}
    at.run()
    assert not at.exception, at.exception
    tab = next(t for t in at.tabs if t.label == "New 8-Ks")
    shown = [d for m in tab.markdown for d in ("2026-12-01", "2026-12-05", "2026-12-20", "2026-12-22") if f"**{d}:" in str(m.value)]
    assert shown == ["2026-12-22", "2026-12-20", "2026-12-05", "2026-12-01"]
