"""Screen test: the Pitch Report tab builds the two-page PDF from the XPO sample (story, example paragraphs and the
app's own results)."""

import os
import tempfile
from pathlib import Path

import pytest
from pypdf import PdfReader

from test_app import APP, AppTest


def test_the_pitch_report_tab_makes_a_two_page_pdf():
    out = Path(tempfile.mkdtemp()) / "report.pdf"
    os.environ["CREDIT_DUMP_REPORT"] = str(out)
    try:
        at = AppTest.from_file(APP, default_timeout=300)
        at.session_state["function"] = "Interpret the Results"
        at.session_state["use_samples"] = True
        at.session_state["team_call"] = "Buy"
        at.session_state["report_source"] = "The app's results (steps below)"   # the deck is the default
        at.session_state["report_analysts"] = "A. Analyst"
        at.session_state["report_scorecard"] = "Ba1"
        at.run()
    finally:
        os.environ.pop("CREDIT_DUMP_REPORT", None)
    assert not at.exception
    assert "Pitch Report" in [t.label for t in at.tabs]
    assert "Build the Pitch Report" in [s.value for s in at.subheader]
    assert not [w for w in at.warning if "Pitch report" in str(w.value)]
    pdf = PdfReader(str(out))
    assert len(pdf.pages) == 2
    text = "\n".join(p.extract_text() for p in pdf.pages)
    assert "A. Analyst" in text and "BUY" in text and "Ba1" in text
    assert "What drives this credit" in text                 # from the XPO example story
    assert "55,000" in text                                  # from the XPO example paragraphs


def test_the_pitch_report_tab_also_offers_a_word_copy():
    from engine import report_docx as RD
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    at.session_state["team_call"] = "Buy"
    at.session_state["report_source"] = "The app's results (steps below)"
    at.session_state["report_analysts"] = "A. Analyst"
    at.run()
    assert not at.exception
    labels = [str(d.proto.label) for d in at.get("download_button")]
    assert "Download as Word (.docx)" in labels, labels
    data = at.session_state["report_docx_made"][1]
    text = RD.text_of(data)
    assert data[:2] == b"PK" and "A. Analyst" in text and "BUY" in text
    assert "What drives this credit" in text and "55,000" in text


def test_an_empty_industry_box_takes_secs_industry(monkeypatch):
    from engine import default_history as dh
    monkeypatch.setattr(dh, "lookup_sic", lambda company, online=True: {"sic": "4700", "cik": "0001166003",
                                                                         "sic_name": "Transportation Services"})
    out = Path(tempfile.mkdtemp()) / "report.pdf"
    os.environ["CREDIT_DUMP_REPORT"] = str(out)
    try:
        at = AppTest.from_file(APP, default_timeout=300)
        at.session_state["function"] = "Interpret the Results"
        at.session_state["use_samples"] = True
        at.session_state["report_source"] = "The app's results (steps below)"
        at.run()
    finally:
        os.environ.pop("CREDIT_DUMP_REPORT", None)
    assert not at.exception, at.exception
    assert any("SEC's industry for XPO, Inc.: **Transportation Services**" in str(c.value) for c in at.caption)
    text = "\n".join(p.extract_text() for p in PdfReader(str(out)).pages)
    assert "Transportation Services" in text
