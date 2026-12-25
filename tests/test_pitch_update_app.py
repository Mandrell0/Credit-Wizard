"""The Build Quarterly Portfolio Management Report tab end to end: the pitch deck uploaded, the bond filled from the
holdings sheet, the new quarter pulled (SEC made up), the AI's reply pasted, and the 2-page PDF made."""
import datetime as dt
import json

from streamlit.testing.v1 import AppTest

from engine import documents as D
from engine.sec_filings import Filing
from test_app import APP
from test_pitch_update import REPLY, _deck_bytes
from test_portfolio import SHEET


def test_the_report_tab_end_to_end(monkeypatch):
    from engine import sec_facts as sf, sec_filings
    monkeypatch.setenv("CREDIT_OFFLINE_RATES", "1")
    monkeypatch.setattr(sf, "companies", lambda fetch=True: [("ACME", "Acme Freight", 123)])
    fs = [Filing("10-K", "a1", "2026-12-31", "2027-02-14", "k.htm"), Filing("8-K", "a2", "", "2027-02-05", "r", "2.02"),
          Filing("8-K", "a3", "", "2027-01-10", "d.htm", "2.03,9.01"), Filing("10-Q", "a4", "2026-09-30", "2026-10-30",
                                                                             "q.htm")]
    monkeypatch.setattr(sec_filings, "filings", lambda cik, forms=(), since=None, **k: fs)
    text = "Item 7. Management's discussion. Adjusted EBITDA was $1,610 million for the year, up 9%."
    monkeypatch.setattr(sec_filings, "fetch_document", lambda cik, f, company="", **k: D.Document(
        "XPO 10-K FY2026 (SEC EDGAR)" if f.form == "10-K" else f"8-K {f.filed}", f.acc,
        "10k" if f.form == "10-K" else "8k", f.filed, [D.Page(1, text, text)], "edgar"))
    monkeypatch.setattr(sec_filings, "_exhibits_all", lambda *a, **k: [])
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["function"] = "Monitor a Position"
    at.session_state["pf_sheet_given"] = (SHEET.encode(), "holdings.csv")
    at.run()
    at.file_uploader(key="pu_deck").set_value(("XPO pitch.pptx", _deck_bytes(),
                                               "application/vnd.openxmlformats-officedocument.presentationml."
                                               "presentation")).run()
    at.selectbox(key="pu_holding").set_value(0).run()
    at.button(key="pu_fill").click().run()
    at.date_input(key="pu_pitch_date").set_value(dt.date(2026, 10, 15)).run()
    at.button(key="pu_pull").click().run()
    assert not at.exception, at.exception
    assert at.session_state["pu"]["filing"].doc_type == "10k"
    at.text_area(key="pu_reply").set_value(json.dumps(REPLY)).run()
    assert not at.exception, at.exception
    pdf = [d for d in at.get("download_button") if "Download PDF" in str(d.proto.label)]
    assert pdf, [d.proto.label for d in at.get("download_button")]
    made = at.session_state["pu_pdf_made"][2]
    assert made.pdf.startswith(b"%PDF") and made.pages <= 2
    word = [d for d in at.get("download_button") if "Word" in str(d.proto.label)]
    assert word, [d.proto.label for d in at.get("download_button")]
    from engine import report_docx as RD
    text = RD.text_of(at.session_state["pu_docx_made"][1])
    assert "Quarterly Review" in text and all(s.title in text for s in made.sections)
    assert any("Credit Wizard's opinion: Add more." in str(i.value) for i in at.info)
    assert "Cheap and improving" not in text
    key = [str(m.value) for m in at.markdown if "<th>Key number</th>" in str(m.value)]
    assert len(key) == 1 and "class='ct fit'" in key[0] and "<th class='src'>Sources</th>" in key[0]
    heads = [h for h in ("Thesis point", "Key number", "Risk", "Result", "What changed", "New event")
             if any(f"<thead><tr><th>{h}</th>" in str(m.value) for m in at.markdown)]
    assert heads == ["Thesis point", "Key number", "Risk"]              # one table a topic (no deep dive in this reply)
    assert not [m for m in at.markdown if "<th class='left wrap'>Sources</th>" in str(m.value)]
    # downloaded, then an input changed: the message pops up, and the button holds the new version
    assert not [w for w in at.warning if "Download it again" in str(w.value)]
    from engine import redownload
    now = {"": redownload.signature((at.session_state["pu_pdf_made"][1], made.sections))}
    at.session_state["taken"] = {("pu_docx_dl", "ACME_quarterly_review.docx"): now,
                                 ("pu_pdf_dl", "ACME_quarterly_review.pdf"): now}
    at.run()
    assert not [w for w in at.warning if "Download it again" in str(w.value)]
    at.number_input(key="pu_price_now").set_value(95.0).run()
    assert not at.exception, at.exception
    assert len([w for w in at.warning if "since you downloaded the Quarterly Review." in str(w.value)]) == 1
    assert len([t for t in at.toast if "Download it again" in str(t.value)]) == 1
    assert "/ 95.00" in RD.text_of(at.session_state["pu_docx_made"][1])
    at.run()
    assert not at.toast
