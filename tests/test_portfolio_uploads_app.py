"""The portfolio function's left column (Dec 20, 2026): the same numbered upload sections as the other two functions
(holdings, prices, the pitch, the new quarter's documents, then Saved Companies), and the documents uploaded there
feeding the Build Quarterly Portfolio Management Report tab. No network: SEC is made up or never reached."""
import datetime as dt
import io
import json

from streamlit.testing.v1 import AppTest

from engine import pitch_update as U
from test_app import APP
from test_pitch_update import REPLY, _deck_bytes
from test_portfolio import SHEET

PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
TRANSCRIPT = ("Operator: Good morning and welcome to the fourth quarter 2026 earnings conference call. "
              "Management: Adjusted EBITDA was $1,610 million for the year, up 9%, and we plan to refinance the 2028 "
              "notes early. ") * 8


def _tenq_pdf() -> bytes:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for i, line in enumerate(["UNITED STATES SECURITIES AND EXCHANGE COMMISSION", "FORM 10-Q",
                              "QUARTERLY REPORT PURSUANT TO SECTION 13 OR 15(d)",
                              "For the quarterly period ended September 30, 2026", "Acme Freight Inc.",
                              "Item 2. Management's discussion. Adjusted EBITDA was $1,610 million for the year."]):
        c.drawString(72, 720 - 18 * i, line)
    c.showPage()
    c.drawString(72, 720, "Item 1. Financial statements. Total debt $4,100 million.")
    c.showPage()
    c.save()
    return buf.getvalue()


def _open(monkeypatch):
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    from engine import sec_facts as sf
    monkeypatch.setattr(sf, "companies", lambda fetch=True: [("ACME", "Acme Freight", 123)])
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.session_state["pf_sheet_given"] = (SHEET.encode(), "holdings.csv")
    at.run()
    return at


def _sidebar_text(at) -> str:
    return "\n".join(str(e.value) for e in list(at.sidebar.get("header")) + list(at.sidebar.caption))


def test_the_left_column_has_the_numbered_upload_sections(monkeypatch):
    at = _open(monkeypatch)
    assert not at.exception, at.exception
    heads = [str(h.value) for h in at.sidebar.get("header")]
    assert heads[:3] == ["1. Your Holdings", "2. Your Pitch", "3. The New Quarter"], heads
    assert "Saved Companies" in heads
    keys = {u.key for u in at.sidebar.get("file_uploader")}
    assert {"pf_sheet", "pu_deck", "pu_report", "pf_guides"} <= keys, keys
    assert not {u.key for u in at.get("file_uploader")} & {"pf_prices", "holdings_prices", "pu_price_file"}      # prices: in the sheet
    assert any("Price now" in str(m.value) and "one column per date" in str(m.value) for m in at.sidebar.markdown)
    assert at.sidebar.checkbox(key="pf_pshow")                   # paste the text instead, as in the other functions
    # the holdings still feed every tab: the main table is drawn from the sheet uploaded on the left
    assert "00000AAA1" in "\n".join(str(m.value) for m in at.markdown)


def test_uploads_on_the_left_feed_the_quarterly_report(monkeypatch):
    seen = {}
    real = U.reading_file

    def spy(*a, **k):
        seen["args"], seen["extra"] = a, k.get("extra")
        return real(*a, **k)
    monkeypatch.setattr(U, "reading_file", spy)
    at = _open(monkeypatch)
    at.sidebar.file_uploader(key="pu_deck").set_value(("XPO pitch.pptx", _deck_bytes(), PPTX)).run()
    at.sidebar.file_uploader(key="pf_guides").set_value(("Acme 10-Q Q3 2026.pdf", _tenq_pdf(),
                                                          "application/pdf")).run()
    at.sidebar.checkbox(key="pf_pshow").check().run()
    at.sidebar.selectbox(key="pf_ptype").set_value("earnings").run()
    at.sidebar.text_area(key="pf_ptext").set_value(TRANSCRIPT).run()
    at.sidebar.button(key="pf_padd").click().run()
    assert not at.exception, at.exception
    side = _sidebar_text(at)
    assert "XPO pitch.pptx" in side and "Acme 10-Q Q3 2026.pdf (10-Q" in side and "(transcript" in side
    at.selectbox(key="pu_holding").set_value(0).run()
    at.button(key="pu_fill").click().run()
    at.date_input(key="pu_pitch_date").set_value(dt.date(2026, 6, 15)).run()
    assert not at.exception, at.exception
    # no SEC pull: the 10-Q uploaded on the left stands in, and the pasted transcript goes to the AI
    pitch, filing, release, transcript = seen["args"][:4]
    assert [d.name for d in pitch] == ["XPO pitch.pptx"]
    assert filing.doc_type == "10q" and filing.name.startswith("Acme 10-Q")
    assert transcript is not None and transcript.doc_type == "earnings"
    assert seen["extra"] == []
    assert any("uploaded on the left" in str(c.value) for c in at.caption)
    at.text_area(key="pu_reply").set_value(json.dumps(REPLY)).run()
    assert not at.exception, at.exception
    assert any("2-page report" in str(d.proto.label) for d in at.get("download_button"))


def test_the_pitch_saves_under_the_company_and_loads_next_time(monkeypatch):
    at = _open(monkeypatch)
    at.sidebar.file_uploader(key="pu_deck").set_value(("Acme pitch.pptx", _deck_bytes(), PPTX)).run()
    at.sidebar.text_input(key="save_as").set_value("Acme Uploads Test").run()
    at.sidebar.button(key="save_uploads").click().run()
    assert not at.exception, at.exception
    assert any("Saved 1 document" in str(s.value) for s in at.sidebar.success), [s.value for s in at.sidebar.error]
    import streamlit as st
    st.cache_data.clear()                     # the saved list is cached for a minute; a new visit would wait for it
    again = _open(monkeypatch)
    again.sidebar.selectbox(key="saved_company").set_value("Acme Uploads Test").run()
    assert not again.exception, again.exception
    side = _sidebar_text(again)
    assert "Using the saved Acme pitch.pptx" in side and "✓ Acme pitch.pptx" in side
