"""Screen tests: the pitch report from the team's own slide deck, on the start page (deck only) and on the Pitch Report
tab (the deck plus the app's own XPO sample results)."""

import os
import tempfile
from pathlib import Path

from pypdf import PdfReader

from deck_samples import make_pdf, make_pptx
from test_app import APP, AppTest

PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def report_text(path: Path) -> str:
    pdf = PdfReader(str(path))
    return "\n".join(p.extract_text() for p in pdf.pages), len(pdf.pages)


def run_with_dump(at, out: Path):
    os.environ["CREDIT_DUMP_REPORT"] = str(out)
    try:
        at.run()
    finally:
        os.environ.pop("CREDIT_DUMP_REPORT", None)


def test_a_deck_alone_makes_the_report_from_the_start_page():
    out = Path(tempfile.mkdtemp()) / "report.pdf"
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Interpret the Results"
    at.run()
    assert not at.exception
    assert any(e.label.startswith("Already made your pitch deck?") for e in at.expander)
    at.file_uploader(key="deck_file").set_value(("acme_pitch.pptx", make_pptx(), PPTX))
    run_with_dump(at, out)
    assert not at.exception
    assert any("Read **14 slides** (PowerPoint)" in str(s.value) for s in at.success)
    labels = {t.label: t.value for t in at.text_input}
    assert labels["Company"] == "Acme Freight, Inc." and labels["Coupon"] == "6.875%"
    assert labels["Yield to worst"] == "7.210%"
    assert [s for s in at.selectbox if s.label == "Recommendation"][0].value == "Buy"
    text, pages = report_text(out)
    assert pages == 2
    assert "Acme Freight, Inc. 6.875% Senior Notes due 2030" in text and "Jane Doe" in text
    assert "Strong free cash flow" in text and "Freight recession" in text and "1.80x" in text
    labels = [b.proto.label for b in at.get("download_button")]
    assert "Download as Word (.docx)" in labels                      # the Word copy, as on the rest of the tab


def test_fixing_a_field_changes_the_report():
    out = Path(tempfile.mkdtemp()) / "report.pdf"
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Interpret the Results"
    at.run()
    at.file_uploader(key="deck_file").set_value(("acme_pitch.pdf", make_pdf(), "application/pdf"))
    at.run()
    assert any("(PDF)" in str(s.value) for s in at.success)
    box = next(t for t in at.text_input if t.label == "Analysts")
    box.set_value("A. Analyst, B. Analyst")
    next(s for s in at.selectbox if s.label == "Recommendation").set_value("Hold")
    run_with_dump(at, out)
    assert not at.exception
    text, _ = report_text(out)
    assert "A. Analyst, B. Analyst" in text and "HOLD" in text and "Jane Doe" not in text


def test_a_file_that_is_not_a_deck_says_why():
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Interpret the Results"
    at.run()
    at.file_uploader(key="deck_file").set_value(("deck.pptx", b"not a deck at all", PPTX))
    at.run()
    assert not at.exception
    assert any("could not be read" in str(e.value) for e in at.error)


def test_the_pitch_report_tab_builds_from_a_deck_with_the_apps_results():
    out = Path(tempfile.mkdtemp()) / "report.pdf"
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    at.run()                                                 # nothing picked: the deck is the default
    assert not at.exception
    assert at.radio(key="report_source").value == "Your own slide deck"
    assert at.radio(key="report_source").options[0] == "Your own slide deck"
    assert not [w for w in at.warning if "could not be shown" in str(w.value)]
    at.file_uploader(key="deck_file").set_value(("acme_pitch.pptx", make_pptx(), PPTX))
    run_with_dump(at, out)
    assert not at.exception
    assert not [w for w in at.warning if "Pitch report" in str(w.value)]
    labels = [str(b.proto.label) for b in at.get("download_button")]
    assert "Download as Word (.docx)" in labels
    text, pages = report_text(out)
    assert pages == 2
    assert "Acme Freight" in text and "Strong free cash flow" in text      # the deck's
    assert "24.3%" in text                                                 # the app's own recovery comes first
    assert "the team's estimate, from its deck" not in text


def test_the_apps_own_results_still_build_the_report_when_picked():
    out = Path(tempfile.mkdtemp()) / "report.pdf"
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    at.run()
    at.radio(key="report_source").set_value("The app's results (steps below)")
    run_with_dump(at, out)
    assert not at.exception
    assert "The team's part" in " ".join(str(m.value) for m in at.markdown)
    text, pages = report_text(out)
    assert pages == 2 and "What drives this credit" in text and "Acme" not in text


def test_a_server_that_imported_the_old_screen_list_still_shows_the_deck_option(monkeypatch):
    """The live app crashed (NameError: show_deck_report) after the push: the running server kept the ui package it
    had imported before, whose list of screen files had no deck_report. app.py now reads the list again each run."""
    import ui
    old = [p for p in ui.PARTS if p != "deck_report"]
    monkeypatch.setattr(ui, "PARTS", old)                  # as a server started before the push holds it
    out = Path(tempfile.mkdtemp()) / "report.pdf"
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Interpret the Results"
    at.session_state["use_samples"] = True
    at.session_state["report_source"] = "Your own slide deck"
    at.run()
    assert not at.exception
    assert not [w for w in at.warning if "could not be shown" in str(w.value)]
    at.file_uploader(key="deck_file").set_value(("acme_pitch.pptx", make_pptx(), PPTX))
    run_with_dump(at, out)
    assert not at.exception
    assert not [w for w in at.warning if "could not be shown" in str(w.value)]
    text, pages = report_text(out)
    assert pages == 2 and "Acme Freight" in text
    labels = [str(b.proto.label) for b in at.get("download_button")]
    assert "Download as Word (.docx)" in labels and any(x.startswith("Download the pitch report (PDF") for x in labels)
