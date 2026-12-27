"""Files for the AI start with the ticker and carry the words that tell them apart (engine/file_names.py)."""
import datetime as dt
from types import SimpleNamespace as NS

from engine import file_names as F

XPO, BLBD = (dt.date(2025, 12, 31), 2025), (dt.date(2025, 10, 4), 2025)            # Blue Bird's year ends around October 1


def name(doc, what, date=None, ticker="XPO", end=XPO, kind="", text=""):
    return F.ai_file(NS(name=doc, date=date, doc_type=kind, pages=[NS(text=text)] if text else []), what, ticker, end)


def test_the_ticker_comes_first_then_the_form_and_period():
    assert name("XPO 10-K FY2025 (SEC EDGAR)", "numbers", "2025-12-31") == "XPO_10-K_2025_numbers.txt"
    assert name("XPO, Inc. 10-K FY2025 (SEC EDGAR)", "outlook") == "XPO_10-K_2025_outlook.txt"
    assert name("XPO 10-Q 2026-09-30 (SEC EDGAR)", "last 12 months", "2026-09-30") == "XPO_10-Q_2026_Q3_last_12_months.txt"
    assert name("XPO earnings release 2026-10-29 (SEC EDGAR)", "outlook", "2026-10-29") == "XPO_earnings_2026_Q3_outlook.txt"


def test_the_quarter_is_the_companys_own():
    assert name("BLBD 10-Q 2026-07-04", "outlook", "2026-07-04", "BLBD", BLBD) == "BLBD_10-Q_2026_Q3_outlook.txt"
    assert name("BLBD earnings release 2026-12-02", "outlook", "2026-12-02", "BLBD", BLBD) == "BLBD_earnings_2026_Q4_outlook.txt"
    assert F.fiscal_quarter(dt.date(2026, 3, 31), XPO) == (2026, 1) and F.fiscal_quarter(dt.date(2025, 9, 30), XPO) == (2025, 3)
    assert F.fiscal_quarter(dt.date(2026, 2, 5), XPO, release=True) == (2025, 4)
    # no 10-K to go by: the document's own words, else the date and never a guess
    nine = "Nine months ended September 30, 2026. " * 4
    assert name("XPO 10-Q 2026-09-30", "terms", "2026-09-30", end=None, text=nine) == "XPO_10-Q_2026_Q3_terms.txt"
    assert name("XPO earnings release 2026-10-29", "x", "2026-10-29", end=None, text="XPO Reports Third Quarter 2026 Results") \
        == "XPO_earnings_2026_Q3_x.txt"
    assert name("XPO earnings release 2026-10-29", "x", "2026-10-29", end=None) == "XPO_earnings_2026-10-29_x.txt"


def test_debt_documents_say_what_they_are():
    got = name("CAR Ex. 4.1 Indenture dated as of July 3, 2019 (SEC EDGAR, numbered parts, not printed pages)", "terms", "2019-07-03", "CAR",
               None, "indenture")
    assert got == "CAR_indenture_2019-07-03_Ex_4.1_terms.txt"
    exhibits = {name("XPO Ex. 10.1 Amendment (SEC EDGAR)", "terms", d, kind="term_loan") for d in ("2021-03-03", "2023-05-24")}
    assert exhibits == {"XPO_term_loan_2021-03-03_Ex_10.1_terms.txt", "XPO_term_loan_2023-05-24_Ex_10.1_terms.txt"}


def test_every_file_of_a_company_has_its_own_name():
    docs = [(f"SAM {x} (SEC EDGAR)", d) for x, d in (("10-K FY2023", "2023-12-30"), ("10-K FY2025", "2025-12-27"),
                                                     ("10-Q 2026-09-30", "2026-09-30"), ("earnings release 2026-10-22", "2026-10-22"))]
    names = {name(n, w, d, "SAM") for n, d in docs for w in ("numbers", "outlook", "revenue check", "cost check", "terms")}
    assert len(names) == 20 and all(x.startswith("SAM_") for x in names)


def test_uploaded_files():
    assert name("XPO 2025 10-K.pdf", "numbers") == "XPO_10-K_2025_numbers.txt"
    assert name("XPO_2023_10-K.pdf", "numbers", ticker="", end=None) == "XPO_10-K_2023_numbers.txt"
    assert name("10-K.pdf", "numbers", "2025-12-31") == "XPO_10-K_2025_numbers.txt"
    assert name("XPO 10-Q Q3 2026.pdf", "terms") == "XPO_10-Q_2026_Q3_terms.txt"
    assert name("XPO call transcript Q3 2026.pdf", "outlook") == "XPO_call_transcript_Q3_2026_outlook.txt"      # not the ticker twice
    assert name("Moody's report v1.2.pdf", "terms") == "XPO_Moody_s_report_v1.2_terms.txt"
