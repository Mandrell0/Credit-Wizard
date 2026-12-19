"""The bond function's "get them from SEC" box and the guidance pull, tested on saved copies of XPO's real SEC filings
(tests/data/sec_xpo, trimmed to the parts used: the 10-K's and 10-Qs' exhibit indexes, the first pages of the 2031
notes' indenture, the Q3 2026 earnings release and presentation). No internet: any page not saved raises."""
import json
import os
import shutil
from pathlib import Path

import pytest

from engine import documents as D
from engine import saved_docs
from engine import sec_filings as S

CIK = 1166003
SAVED = Path(__file__).parent / "data" / "sec_xpo"


def offline(url):
    raise S.SecError(f"no internet in the tests ({url})")


@pytest.fixture
def cache(tmp_path):
    shutil.copytree(SAVED, tmp_path / "sec")
    return tmp_path / "sec"


@pytest.fixture
def found(cache):
    return S.debt_documents(CIK, cache=cache, download=offline)


def by(found, number, source="10-K"):
    return next(e for e in found.exhibits if e.number == number and e.source.startswith(source))


def test_the_latest_10k_and_10q_are_picked(found):
    assert found.tenk.form == "10-K" and found.tenk.period == "2025-12-31" and found.tenk.filed == "2026-02-05"
    assert found.tenq.form == "10-Q" and found.tenq.period == "2026-09-30"


def test_the_2031_notes_indenture_is_found_and_ticked(found):
    ex = by(found, "4.7")
    assert ex.kind == "indenture" and ex.debt                       # ticked to start with
    assert ex.short() == "Indenture, dated May 24, 2023"
    assert ex.filed == "2023-05-25" and ex.dated() == "2023-05-24"
    assert ex.url == "https://www.sec.gov/Archives/edgar/data/1166003/000110465923064277/tm2316602d1_ex4-2.htm"
    assert [e.number for e in found.exhibits if e.kind == "indenture"] == ["4.6", "4.7", "4.8"]


def test_the_term_loan_credit_agreement_and_every_amendment_are_found(found):
    tl = by(found, "10.37")
    assert tl.kind == "credit" and tl.short().startswith("Senior Secured Term Loan Credit Agreement")
    assert tl.filed == "2015-11-02" and tl.acc == "000119312515361214" and tl.file == "d57363dex102.htm"
    amendments = [e for e in found.exhibits if e.kind == "credit" and "Senior Secured Term Loan Credit Agreement"
                  in e.description and e.number != "10.37"]
    assert len(amendments) == 10                                    # Amendments No. 1 to No. 10
    assert all(e.debt and e.linked for e in amendments)
    assert by(found, "10.48").short() == "Revolving Credit Agreement, dated February 26, 2025"
    assert by(found, "10.49").kind == "credit"                      # the revolver's technical amendment


def test_the_10qs_since_the_10k_add_the_new_term_loan_a(found):
    added = [e for e in found.exhibits if e.source.startswith("10-Q")]
    assert [(e.number, e.short()) for e in added] == [
        ("10.1", "Amendment No. 11 to Credit Agreement, dated as of May 29, 2026"),
        ("10.2", "Senior Secured Term Loan A Credit Agreement, dated as of May 29, 2026")]
    assert all(e.filed == "2026-06-01" for e in added)


def test_pay_plans_and_other_exhibits_are_listed_but_not_ticked(found):
    assert by(found, "10.1").kind == "other"                        # 2016 Omnibus Incentive Compensation Plan
    assert by(found, "10.26").kind == "other"                       # an employment agreement
    assert by(found, "4.5").kind == "other" and not by(found, "4.5").debt   # description of common stock
    assert by(found, "10.29").filed == "2026-02-05"                 # filed with the 10-K itself (linked by name)
    assert by(found, "10.29").acc == "000116600326000016"


def test_the_indenture_is_read_with_its_printed_pages(found, cache):
    doc = S.fetch_exhibit(by(found, "4.7"), "XPO", cache=cache, download=offline)
    assert doc.name == "XPO Ex. 4.7 Indenture, dated May 24, 2023 (SEC EDGAR)"
    assert doc.doc_type == "indenture" and not doc.type_guessed
    assert doc.date == "2023-05-24" and doc.reader == D.EDGAR
    assert doc.page_count >= 3
    assert "7.125% Senior Notes due 2031" in " ".join(p.text for p in doc.pages[:2])


def test_an_old_text_exhibit_is_split_into_numbered_parts_and_says_so(tmp_path):
    text = ("<DOCUMENT>\n<TYPE>EX-10.1\n<TEXT>\nCREDIT AGREEMENT dated as of March 1, 2004 among ACME CORP. and "
            "THE LENDERS.\n\n" + "\n\n".join(f"SECTION {i}. The Borrower shall maintain a Leverage Ratio of not "
                                              f"more than 4.00 to 1.00. " * 20 for i in range(1, 12)) + "\n</TEXT>")
    ex = S.Exhibit("10.1", "Credit Agreement, dated as of March 1, 2004, among Acme Corp. and the lenders",
                   cik=1, acc="000000000004000001", file="ex10-1.txt", kind="credit")
    doc = S.fetch_exhibit(ex, "ACME", cache=tmp_path, download=lambda url: text.encode())
    assert S.PARTS_NOTE in doc.name and doc.page_count > 3
    assert doc.doc_type == "term_loan" and doc.type_guessed               # a credit agreement the type is guessed for
    assert "<TYPE>" not in doc.pages[0].text and doc.date == "2004-03-01"


def test_an_exhibit_without_a_link_cannot_be_pulled():
    with pytest.raises(S.SecError, match="no link"):
        S.fetch_exhibit(S.Exhibit("4.1", "Indenture, dated 1999"), "X", download=offline)


def test_a_saved_reference_pulls_the_same_document_again(found, cache):
    ex = by(found, "4.7")
    rec = S.read_record(S.pull_record(CIK, "XPO", "XPO, Inc.", [S.ref_exhibit(ex),
                                                                 S.ref_filing(found.tenq, CIK)]))
    assert rec["cik"] == CIK and rec["ticker"] == "XPO" and len(rec["documents"]) == 2
    assert rec["documents"][0]["acc"] == "000110465923064277" and rec["documents"][0]["file"] == ex.file
    again = S.fetch_ref(rec["documents"][0], "XPO", cache=cache, download=offline)
    first = S.fetch_exhibit(ex, "XPO", cache=cache, download=offline)
    assert again.fingerprint == first.fingerprint                         # so its saved reading still applies
    cik, f = S.from_ref(rec["documents"][1])
    assert cik == CIK and f.acc == found.tenq.acc and f.form == "10-Q"
    assert S.read_record(b"not json") == {}


def test_readings_of_pulled_documents_are_found_by_fingerprint(tmp_path):
    """The bond function's AI readings are named by their own id and list their document inside."""
    (tmp_path / "1320d43dcda6141f.json").write_text(json.dumps({"fingerprints": {"indenture": "a48c0fac500fa9f47f44"}}))
    (tmp_path / "2c6f45ec744bf176.json").write_text(json.dumps({"fingerprints": {"10q": "ffffffffffffffffffff"}}))
    got = saved_docs.readings_for([], [tmp_path], ("a48c0fac500fa9f47f44",))
    assert [n for n, _ in got] == ["1320d43dcda6141f.json"]


def test_guidance_brings_the_earnings_release_and_the_presentation(cache):
    fs = S.filings(CIK, cache=cache, download=offline)
    results, deck = S.guidance_filings(fs)
    assert "2.02" in results.items and results.filed == "2026-10-29"
    assert "7.01" in deck.items and deck.filed == "2026-10-29"           # XPO files its slides as a separate 8-K
    docs, notes = S.guidance_documents(CIK, fs, "XPO", cache=cache, download=offline)
    assert [(d.name, d.doc_type) for d in docs] == [
        ("XPO earnings release 2026-10-29 (SEC EDGAR)", "earnings"),
        ("XPO investor presentation 2026-10-29 (SEC EDGAR)", "presentation")]
    assert "Third quarter 2026" in " ".join(p.text for p in docs[1].pages[:4])
    assert notes == []


def test_no_results_8k_means_no_release():
    docs, notes = S.guidance_documents(CIK, [], "XPO", download=offline)
    assert docs == [] and "item 2.02" in notes[0]


# ------------------------------------------------------------------------------------------------ the app's sidebar

def test_bond_sidebar_pulls_ticked_documents_and_a_saved_company_pulls_them_again(monkeypatch, cache):
    from engine import sec_facts
    from test_app import run_app
    monkeypatch.setattr(S, "_download", offline)
    monkeypatch.setattr(S, "CACHE", cache)
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [("XPO", "XPO, Inc.", CIK)])
    at = run_app()
    at.text_input(key="bd_sec_q").set_value("XPO").run()
    next(b for b in at.button if b.key == "bd_sec_find").click()
    at.run()
    assert not at.exception, at.exception
    ticks = [c for c in at.checkbox if (c.key or "").startswith("bd_sec_tick_")]
    ticked = [c.label for c in ticks if c.value]
    assert any("Ex. 4.7: Indenture, dated May 24, 2023" in t for t in ticked)
    assert any("Ex. 10.37: Senior Secured Term Loan Credit Agreement" in t for t in ticked)
    assert not any("Omnibus Incentive" in c.label for c in ticks)        # pay plans: only under "other exhibits"
    for c in ticks:                                                        # keep the saved ones: the 2031 notes, 10-Q
        if not ("Ex. 4.7:" in c.label or c.label.startswith("Latest 10-Q")):
            c.uncheck()
    at.run()
    go = next(b for b in at.button if b.key == "bd_sec_go")
    assert go.label == "Pull the 2 ticked documents"
    go.click()
    at.run()
    assert not at.exception, at.exception
    got = at.session_state["bd_sec"]
    assert [d.name for d in got["docs"]] == ["XPO 10-Q 2026-09-30 (SEC EDGAR)",
                                             "XPO Ex. 4.7 Indenture, dated May 24, 2023 (SEC EDGAR)"]
    assert "2 documents to read with your AI" in " ".join(str(m.value) for m in at.markdown)

    at.text_input(key="save_as").set_value("XPO SEC test")
    next(b for b in at.button if b.key == "save_uploads").click()
    at.run()
    assert not at.exception, at.exception
    rec = S.read_record(Path(os.environ["CREDIT_SAVED_DIR"], "XPO SEC test", saved_docs.SEC_KIND,
                             saved_docs.SEC_FILE).read_bytes())
    assert rec["cik"] == CIK and [r.get("file") or r.get("primary") for r in rec["documents"]] == [
        "xpo-20260930.htm", "tm2316602d1_ex4-2.htm"]                      # references only, not the files

    from test_app import APP, AppTest
    fresh = AppTest.from_file(APP, default_timeout=90)                # someone opening the app later
    fresh.session_state["function"] = "Interpret the results for the bond"
    fresh.session_state["saved_version"] = 1000                       # past the saved list's one-minute memory
    fresh.session_state["saved_company"] = "XPO SEC test"
    fresh.run()
    assert not fresh.exception, fresh.exception
    again = fresh.session_state["bd_sec"]
    assert again["from_saved"] == "XPO SEC test"
    assert [d.fingerprint for d in again["docs"]] == [d.fingerprint for d in got["docs"]]
