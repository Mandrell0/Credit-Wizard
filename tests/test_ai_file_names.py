"""Files for the AI have names that can be told apart (ui/common.py ai_file_name)."""
import re
from pathlib import Path
from types import SimpleNamespace as NS

SOURCE = (Path(__file__).parent.parent / "ui" / "common.py").read_text(encoding="utf-8")


def name(doc, what, date=None):
    code = SOURCE[SOURCE.index("_FORM_IN_NAME ="):SOURCE.index("def to_mm(")]
    space = {"re": re}
    exec(code, space)
    return space["ai_file_name"](NS(name=doc, date=date), what)


def test_the_form_and_year_come_first_then_what_it_is_for():
    ten_k = "XPO, Inc. 10-K FY2025 (SEC EDGAR)"
    assert name(ten_k, "numbers") == "10-K_FY2025_numbers_XPO_Inc.txt"            # was "XPO, Inc_segments_for_ai.txt"
    assert name(ten_k, "outlook") == "10-K_FY2025_outlook_XPO_Inc.txt"
    assert name("XPO, Inc. 10-Q 2026-09-30 (SEC EDGAR)", "last 12 months") == "10-Q_2026-09-30_last_12_months_XPO_Inc.txt"
    assert name("XPO, Inc. earnings release 2026-10-30 (SEC EDGAR)", "outlook") == "earnings_release_2026-10-30_outlook_XPO_Inc.txt"


def test_every_file_of_a_company_has_its_own_name():
    docs = [f"The Boston Beer Co., Inc. {x} (SEC EDGAR)" for x in ("10-K FY2023", "10-K FY2025", "10-Q 2026-09-30")]
    names = {name(d, w) for d in docs for w in ("numbers", "outlook", "revenue check", "cost check", "terms")}
    assert len(names) == 15
    exhibits = {name("XPO, Inc. Ex. 10.1 Amendment (SEC EDGAR, numbered parts, not printed pages)", "terms", d)
                for d in ("2021-03-03", "2023-05-24")}
    assert exhibits == {"Ex._10.1_Amendment_2021-03-03_terms_XPO_Inc.txt", "Ex._10.1_Amendment_2023-05-24_terms_XPO_Inc.txt"}


def test_uploaded_files_keep_their_own_name():
    assert name("XPO 2025 10-K.pdf", "numbers") == "10-K_2025_numbers_XPO.txt"
    assert name("XPO_2023_10-K.pdf", "numbers") == "10-K_2023_numbers_XPO.txt"
    assert name("XPO 10-K FY2025.pdf", "numbers") == "10-K_FY2025_numbers_XPO.txt"
    assert name("Moody's report v1.2.pdf", "terms") == "Moody_s_report_v1.2_terms.txt"
