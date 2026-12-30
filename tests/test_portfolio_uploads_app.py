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
    assert heads == ["Your Holdings", "Saved Portfolios", "Saved Companies"], heads
    keys = {u.key for u in at.sidebar.get("file_uploader")}
    assert keys == {"pf_sheet"}, keys                                 # one upload, and no words around it
    assert at.file_uploader(key="pu_deck") and at.file_uploader(key="pu_report")                 # the pitch: in the Quarterly Review tab
    assert at.file_uploader(key="pf_guides")                       # the new quarter: in the Quarterly Review tab only
    assert not {u.key for u in at.get("file_uploader")} & {"pf_prices", "holdings_prices", "pu_price_file"}      # prices: in the sheet
    assert not any("Price now" in str(m.value) for m in at.sidebar.markdown) and "Example:" not in _sidebar_text(at)
    assert {"pf_template", "pf_example_dl"} <= {d.proto.id.split("-")[-1] for d in at.sidebar.get("download_button")}
    assert at.checkbox(key="pf_pshow")                   # paste the text instead, as in the other functions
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
    at.file_uploader(key="pu_deck").set_value(("XPO pitch.pptx", _deck_bytes(), PPTX)).run()
    at.file_uploader(key="pf_guides").set_value(("Acme 10-Q Q3 2026.pdf", _tenq_pdf(),
                                                          "application/pdf")).run()
    at.checkbox(key="pf_pshow").check().run()
    at.selectbox(key="pf_ptype").set_value("earnings").run()
    at.text_area(key="pf_ptext").set_value(TRANSCRIPT).run()
    at.button(key="pf_padd").click().run()
    assert not at.exception, at.exception
    page = "\n".join(str(c.value) for c in at.caption)
    assert "XPO pitch.pptx" in page and "Acme 10-Q Q3 2026.pdf (10-Q" in page and "(transcript" in page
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
    assert any("uploaded above" in str(c.value) for c in at.caption)
    at.text_area(key="pu_reply").set_value(json.dumps(REPLY)).run()
    assert not at.exception, at.exception
    assert any("Download Word (.docx)" in str(d.proto.label) for d in at.get("download_button"))


def test_the_pitch_saves_under_the_company_and_loads_next_time(monkeypatch):
    at = _open(monkeypatch)
    at.file_uploader(key="pu_deck").set_value(("Acme pitch.pptx", _deck_bytes(), PPTX)).run()
    at.sidebar.text_input(key="save_as").set_value("Acme Uploads Test").run()
    at.sidebar.button(key="save_uploads").click().run()
    assert not at.exception, at.exception
    assert any("Saved 1 document" in str(s.value) for s in at.sidebar.success), [s.value for s in at.sidebar.error]
    import streamlit as st
    st.cache_data.clear()                     # the saved list is cached for a minute; a new visit would wait for it
    again = _open(monkeypatch)
    again.sidebar.selectbox(key="saved_company").set_value("Acme Uploads Test").run()
    assert not again.exception, again.exception
    side = "\n".join(str(c.value) for c in again.caption)
    assert "Using the saved Acme pitch.pptx" in side and "✓ Acme pitch.pptx" in side


def _sec(monkeypatch, tmp_path):
    """The left column's SEC box, with a made-up SEC."""
    import streamlit as st
    from engine import sec_facts, sec_filings
    from test_sec_filings import CIK, FakeSec
    monkeypatch.setenv("CREDIT_SAVED_DIR", str(tmp_path / "saved"))
    monkeypatch.setattr(sec_filings, "_download", FakeSec())
    monkeypatch.setattr(sec_filings, "CACHE", tmp_path / "sec")
    st.cache_data.clear()
    at = _open(monkeypatch)
    monkeypatch.setattr(sec_facts, "companies", lambda *a, **k: [("XPO", "XPO, Inc.", CIK), ("ACME", "Acme Freight", 123)])
    at.text_input(key="pf_edgar_q").set_value("XPO").run()
    at.button(key="pf_edgar_go").click().run()
    assert not at.exception, at.exception
    return at


def test_the_new_quarter_is_pulled_from_sec_on_the_left(monkeypatch, tmp_path):
    seen = {}
    real = U.reading_file

    def spy(*a, **k):
        seen["args"], seen["extra"] = a, k.get("extra")
        return real(*a, **k)
    monkeypatch.setattr(U, "reading_file", spy)
    at = _sec(monkeypatch, tmp_path)
    assert at.session_state["sec_core"]["ticker"] == "XPO"                    # the one pull the whole app shares
    assert any("XPO 10-Q 2026-09-30" in str(m.value) for m in at.markdown)
    assert not [t for t in at.text_area if str(t.key).startswith("pf_lb_reply_")]
    assert at.text_input(key="pu_company_q").value == "XPO"                    # the bond's company fills in
    at.file_uploader(key="pu_deck").set_value(("XPO pitch.pptx", _deck_bytes(), PPTX)).run()
    at.number_input(key="pu_coupon").set_value(7.125).run()
    at.number_input(key="pu_year").set_value(2031).run()
    at.number_input(key="pu_pitch_price").set_value(101.0).run()
    at.number_input(key="pu_price_now").set_value(102.0).run()
    at.date_input(key="pu_pitch_date").set_value(dt.date(2026, 10, 15)).run()
    assert not at.exception, at.exception
    # Step 3 read the quarter without its own click, and the release is read once
    assert "pu_pull" not in {b.key for b in at.button} or at.session_state["pu"]["problems"]
    _, filing, release, transcript = seen["args"][:4]
    assert filing.name == "XPO 10-Q 2026-09-30 (SEC EDGAR)"
    assert release.name == "XPO earnings release 2026-11-02 (SEC EDGAR)"
    assert transcript is None and release.name not in [d.name for d in seen["extra"]]


def test_another_companys_pull_is_not_used(monkeypatch, tmp_path):
    from engine import sec_filings
    at = _sec(monkeypatch, tmp_path)
    monkeypatch.setattr(sec_filings, "filings", lambda *a, **k: [
        sec_filings.Filing("10-Q", "b1", "2026-09-30", "2026-10-30", "q.htm")])
    at.text_input(key="pu_company_q").set_value("ACME").run()
    at.date_input(key="pu_pitch_date").set_value(dt.date(2026, 10, 15)).run()
    assert not at.exception, at.exception
    assert any("so they are not used here" in str(w.value) for w in at.warning)
    assert at.button(key="pu_pull") and not at.session_state["pu"].get("filing")
