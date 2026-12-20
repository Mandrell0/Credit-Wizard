"""The Word copies of the reports (engine/report_docx.py): the pitch report and the quarterly pitch update as .docx
files, built from the same title, facts and sections as their PDFs, so both files always say the same thing."""

import io

import pytest
from docx import Document
from docx.oxml.ns import qn

from engine import pitch_report as P
from engine import report_docx as RD
from engine import report_pdf as R
from test_pitch_report import FACTS, FIX, docs, export, story, allowed, writing, text_of  # noqa: F401  (fixtures)
from test_pitch_update import _update_report

TITLES = ("Recommendation, Thesis and Scorecard", "Company Overview and Revenue", "Recent Events",
          "Bond Terms and Covenants", "FCCR, Key Ratios and the Downside", "Major Risks and Mitigants",
          "Debt Maturities and Liquidity", "Recovery and Expected Loss", "Fair Price and Relative Value",
          "Industry and Peers", "Management and Capital Allocation", "Until Maturity")


def team():
    return P.Team(analysts="A. Analyst, B. Analyst", industry="Trucking: LTL", company="XPO, Inc.",
                  bond="7.125% Senior Notes due 2031", call="Buy", scorecard="Ba1",
                  logo=(FIX / "pitch_report" / "xpo_logo.png").read_bytes())


def pictures(data: bytes) -> int:
    doc = Document(io.BytesIO(data))
    return sum(1 for rel in doc.part.rels.values() if "image" in rel.reltype)


def charts_in(sections) -> int:
    return sum(1 for s in sections for f in s.figures() if isinstance(f, R.Chart) and f.has_data())


@pytest.fixture(scope="module")
def pitch_docx(export, story, writing):
    return P.build_docx(export, FACTS, story, writing, team())


def test_the_pitch_report_in_word_has_every_section_and_fact(pitch_docx, export, story, writing):
    assert pitch_docx[:2] == b"PK"                          # a Word file is a zip
    text = RD.text_of(pitch_docx)
    for title in TITLES:
        assert title in text
    assert "A. Analyst" in text and "Trucking: LTL" in text and "Ba1" in text and "high yield" in text
    assert "FCCR test (passes)" in text and "1.50x" in text
    assert "24.3%" in text and "Yellow" in text and "183bp" in text and "94th percentile" in text
    assert "Virginia Tech CREDIT" in text and "Pitch Report" in text


def test_the_word_copy_says_what_the_pdf_says(pitch_docx, export, story, writing):
    made = P.build(export, FACTS, story, writing, team())
    pdf = " ".join(text_of(made.pdf).split())
    words = " ".join(RD.text_of(pitch_docx).split())
    for s in P.sections(export, FACTS, story, writing, team()):
        for p in s.paragraphs:
            first = " ".join(str(p).replace("**", "").split())[:40]
            assert first in words, first                    # every paragraph is in the Word file
    assert "XPO, Inc. 7.125% Senior Notes due 2031" in pdf and "XPO, Inc. 7.125% Senior Notes due 2031" in words


def test_charts_are_pictures_and_tables_stay_tables(pitch_docx, export, story, writing):
    secs = P.sections(export, FACTS, story, writing, team())
    logos = 2 + 1                                           # CREDIT and company logos on page 1, small logo on later pages
    assert pictures(pitch_docx) >= charts_in(secs) >= 4
    assert pictures(pitch_docx) <= charts_in(secs) + logos
    doc = Document(io.BytesIO(pitch_docx))
    cells = [c.text for t in doc.tables for r in t.rows for c in r.cells]
    assert any("Senior unsecured" in c for c in cells) or "Senior unsecured" in RD.text_of(pitch_docx)


def test_pages_are_numbered_and_later_pages_carry_the_title(pitch_docx):
    doc = Document(io.BytesIO(pitch_docx))
    s = doc.sections[0]
    assert s.different_first_page_header_footer
    codes = [t.text.strip() for t in s.footer._element.iter(qn("w:instrText"))]
    assert codes == ["PAGE", "NUMPAGES"]
    assert "Virginia Tech CREDIT" in s.footer.paragraphs[0].text
    assert "XPO, Inc. 7.125% Senior Notes due 2031" in s.header.paragraphs[0].text
    assert round(s.page_width.inches, 2) == 8.5 and round(s.page_height.inches, 2) == 11.0
    assert doc.core_properties.author == "Virginia Tech CREDIT"


def test_missing_info_is_grey_italics_and_bold_leads_are_bold(export):
    data = P.build_docx(export, {}, None, None, P.Team())
    doc = Document(io.BytesIO(data))
    runs = [r for p in doc.paragraphs for r in p.runs] + \
        [r for t in doc.tables for row in t.rows for c in row.cells for p in c.paragraphs for r in p.runs]
    gaps = [r for r in runs if r.text.startswith("Missing info")]
    assert gaps and all(r.italic and str(r.font.color.rgb) == R.LOOK.grey.lstrip("#").upper() for r in gaps)
    assert RD.pieces("**Lead:** text, Missing info (price).") == [("Lead:", "bold"), (" text, ", ""),
                                                                   ("Missing info (price)", "missing"), (".", "")]


def test_an_empty_app_and_a_bad_logo_still_make_a_word_file():
    data = P.build_docx({}, {}, None, None, P.Team(company="Acme Corp", logo=b"not a picture"))
    text = RD.text_of(data)
    assert "Missing info" in text and "Company logo: Missing info" in text


def test_a_chart_that_cannot_be_drawn_goes_in_as_its_numbers(monkeypatch):
    monkeypatch.setattr(RD, "chart_png", lambda *a, **k: None)
    h = R.Header("Acme Corp 6% Notes due 2030", "Pitch report")
    chart = R.Chart("Net leverage", ["2026P", "2027P"], [("Base", [2.5, 2.1])], fmt="{:.1f}x")
    data = RD.build(h, [R.Section("Leverage", ["Falling."], chart)])
    text = RD.text_of(data)
    assert "Net leverage" in text and "2.5x" in text and "2.1x" in text and "Base" in text
    assert pictures(data) <= 2                             # only the logos


def test_the_update_in_word_matches_its_pdf():
    U, (h, sections) = _update_report()
    made = U.render(h, sections)
    assert made.sections == sections                        # it fit: every section is in the PDF
    text = RD.text_of(U.word(h, made))
    for s in sections:
        assert s.title in text
    assert "Quarterly Pitch Update" in text and "A. Analyst, B. Analyst" in text and "101.00 / 98.00" in text
    assert "The thesis still holds." in text


def test_a_long_update_in_word_drops_what_the_pdf_dropped():
    U, (h, sections) = _update_report()
    long = sections + [R.Section(f"Extra {i}", ["A long paragraph about the credit. " * 40] * 4) for i in range(8)]
    made = U.render(h, long)
    assert len(made.sections) < len(long)
    text = RD.text_of(U.word(h, made))
    kept = {s.title for s in made.sections}
    for s in long:
        assert (s.title in text) == (s.title in kept)
