"""The few additional debt agreements offered besides the required ones, each with a sentence on this company."""
from engine import documents as D
from engine import extra_docs as X

BOND = {"coupon": 0.07125, "maturity_date": "2032-02-01", "secured": False}
DEBT = [{"name": "Term Loan A Credit Facility", "principal": 500000.0, "secured": True, "rate": 0.054, "maturity_date": None},
        {"name": "Term Loan B Facility", "principal": 700000.0, "secured": True, "rate": 0.055, "maturity_date": None},
        {"name": "6.25% Senior Notes Due 2028", "principal": 830000.0, "secured": False, "rate": 0.0625, "maturity_date": "2028-12-31"},
        {"name": "7.125% Senior Notes Due 2032", "principal": 585000.0, "secured": False, "rate": 0.07125, "maturity_date": "2032-12-31"},
        {"name": "8% Senior Notes Due 2034", "principal": 300000.0, "secured": False, "rate": 0.08, "maturity_date": "2034-12-31"},
        {"name": "Revolving credit facility", "principal": 0, "secured": True, "is_revolver": True, "rate": None, "maturity_date": None}]
TEST = ("Section 6.1 Financial Covenants. Borrower shall not permit the Consolidated First Lien Leverage Ratio to exceed "
        "3.00 to 1.00 on the last day of any quarter.")
TERM = "“Term Loans” means the loans. “Maturity Date” means May 1, 2031, and no later."
REV = "“Revolving Commitment” means a commitment. “Maturity Date” means April 30, 2030. " + "revolving " * 120


def doc(name, kind, date, text, pages=100):
    return D.Document(name=name, fingerprint=name, doc_type=kind, date=date, reader="test",
                      pages=[D.Page(i + 1, text if i == 4 else "Filler words.", "") for i in range(pages)])


def notes(coupon, year):
    return doc(f"Indenture {coupon}", "indenture", "2023-05-24", f"{coupon}% Senior Notes due {year}. " * 8)


OWN, OLDER_NOTES, LATER_NOTES = notes("7.125", 2032), notes("6.250", 2028), notes("8", 2034)
REPAID = notes("9.5", 2027)
TERM_B = doc("Amendment No. 11 to Credit Agreement", "term_loan", "2026-05-29", TERM, 170)
OLD_TERM = doc("Senior Secured Term Loan Credit Agreement", "term_loan", "2023-05-24", TERM, 176)
TERM_A = doc("Senior Secured Term Loan A Credit Agreement", "term_loan", "2026-05-29", TERM + " " + TEST, 160)
REVOLVER = doc("Revolving Credit Agreement", "revolver", "2025-02-26", REV + TEST, 180)
SHORT = doc("Technical Amendment to Revolving Credit Agreement", "revolver", "2025-03-14", REV, 4)
ALL = [OWN, OLDER_NOTES, LATER_NOTES, REPAID, TERM_B, OLD_TERM, TERM_A, REVOLVER, SHORT]


def test_at_most_three_and_only_what_is_still_in_force():
    got = X.pick(ALL, [OWN, TERM_B], DEBT, BOND, "XPO, Inc.")
    assert [x.doc.name for x in got] == [REVOLVER.name, TERM_A.name, OLDER_NOTES.name]
    assert [x.what for x in got] == ["Revolver", "Term Loan A", "6.25% notes due 2028"] and len(got) == X.MOST
    left = X.pick([OWN, TERM_B, OLD_TERM, SHORT, REPAID], [OWN, TERM_B], DEBT, BOND, "XPO")
    assert left == []                                              # replaced, an amendment, and repaid notes


def test_each_sentence_is_about_this_company_and_bond():
    rev, term, old = X.pick(ALL, [OWN, TERM_B], DEBT, BOND, "XPO, Inc.")
    assert rev.why == ("XPO's revolver (due 2030) is secured, so it is paid before your 7.125% notes. It has a leverage test of at most "
                       "3x (p. 5): breaking it lets the banks demand their money early.")
    assert "XPO's Term Loan A ($500mm owed, due 2031)" in term.why
    assert "($830mm owed) come due before your bond, so XPO must repay or refinance them first" in old.why
    later = X.pick([OWN, TERM_B, LATER_NOTES], [OWN, TERM_B], DEBT, BOND, "XPO")[0]
    assert later.importance == "Medium" and "come due after your bond" in later.why
    safe = X.pick([OWN, TERM_B, REVOLVER], [OWN, TERM_B], DEBT, {**BOND, "secured": True}, "XPO")[0]
    assert "also secured" in safe.why and "paid before" not in safe.why


def test_a_limit_is_quoted_only_when_there_is_one():
    two = doc("Credit Agreement", "term_loan", "2026-01-01", TEST + " It steps up to 3.50 to 1.00 after an acquisition.")
    assert X.leverage_test(two) == (5, None, "leverage") and X.leverage_test(REVOLVER) == (5, 3.0, "leverage")
    contents = doc("Credit Agreement", "term_loan", "2026-01-01", "Financial Covenants ........ 130 Ratio 3.00 to 1.00")
    assert X.leverage_test(contents) == (None, None, "")


def test_paid_off_bank_debt_is_left_out():
    no_loans = [x for x in DEBT if "Term Loan" not in x["name"]]
    got = X.pick([OWN, REVOLVER, TERM_A], [OWN], no_loans, BOND, "XPO")
    assert [x.what for x in got] == ["Revolver"]


def test_the_latest_10q_only_takes_an_empty_place():
    q = doc("XPO 10-Q", "10q", "2026-09-30", "Quarter.", 50)
    assert [x.what for x in X.pick([OWN, TERM_B, q], [OWN, TERM_B], DEBT, BOND, "XPO")] == ["Latest 10-Q"]
    assert "Latest 10-Q" not in [x.what for x in X.pick([*ALL, q], [OWN, TERM_B], DEBT, BOND, "XPO")]


def test_the_ai_is_asked_once_in_the_documents_tab_and_kept():
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    app = str(Path(__file__).resolve().parent.parent / "app.py")
    folder = Path(app).parent / "fixtures" / "segments" / "docs"
    at = AppTest.from_file(app, default_timeout=300)
    at.session_state["function"] = "Build and Improve the Model"
    at.session_state["sec_core"] = {"cik": 1166003, "ticker": "XPO", "name": "XPO, Inc.", "since": "2021-12-24", "guides": [],
                                    "tenks": [D.load(folder, p.stem) for p in folder.glob("*.json")], "eightks": [], "eight_list": []}
    at.run()
    assert not at.exception, at.exception
    asked = lambda part: [b for b in part.selectbox if b.label == "Which AI are you using?"]
    assert len(asked(at)) == len(asked(at.tabs[0])) == 1 and asked(at)[0].value == "Claude"
    asked(at)[0].set_value("Gemini").run()
    for name in ("Monitor a Position", "Build and Improve the Model"):                 # kept while another function is open
        at.radio(key="function").set_value(name).run()
        assert not at.exception, at.exception
    assert [b.value for b in asked(at)] == ["Gemini"]
