"""Milestone 3: reading the deal PDFs (text and PDF page numbers), searching, and checking citations."""

import io
import json

import pypdfium2 as pdfium
import pytest

from conftest import FIX, ROOT

from engine import documents as D

XPO = {"indenture": ("XPO - 7.125% Bond Indenture.pdf", 149, "2023-05-24"),
       "revolver": ("XPO Revolver CA.pdf", 185, "2025-02-26"),
       "term_loan": ("XPO term loan a CA.pdf", 166, "2026-05-29"),
       "10q": ("XPO 2026 Q3 10Q.pdf", 49, "2026-09-30")}


@pytest.fixture(scope="module")
def docs():
    return {t: D.read_pdf((ROOT / f).read_bytes(), f) for t, (f, _, _) in XPO.items()}


def bundle():
    read = lambda n: json.loads((FIX / n).read_text(encoding="utf-8"))
    return {"terms": read("xpo_terms.json"), "capital_structure": read("xpo_capital_structure.json"),
            "recovery": read("xpo_sp_recovery.json")}


def blank_pdf(pages=2) -> bytes:
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(612, 792)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def test_reads_every_page_with_its_pdf_page_number(docs):
    for t, (_, pages, _) in XPO.items():
        d = docs[t]
        assert d.page_count == pages and [p.number for p in d.pages] == list(range(1, pages + 1))
        assert d.empty_pages == [] and d.status.startswith("✓")
        assert d.reader == "pdfium"


def test_type_and_date_are_detected(docs):
    for t, (_, _, date) in XPO.items():
        assert docs[t].doc_type == t and docs[t].date == date


def test_browser_print_header_is_removed_but_raw_text_kept(docs):
    p = docs["revolver"].page(131)
    assert "7.13 Financial Covenants" in p.text and "3.00:1.00" in p.text
    assert "sec.gov/Archives" not in p.text and "sec.gov/Archives" in p.raw


def test_superscripts_are_joined(docs):
    text = " ".join(docs["term_loan"].page(42).text.split())
    assert "91st day prior to the maturity date of the 2028 Notes" in text


def test_search_finds_a_phrase_on_the_right_pages(docs):
    hits = D.find(docs["revolver"], "Fall-Away Event")
    pages = {h.page for h in hits}
    assert 131 in pages and 4 in pages
    assert all("Fall-Away Event" in h.snippet for h in hits)
    assert D.find(docs["revolver"], "words that are nowhere in it at all") == []


def test_every_saved_citation_is_on_its_page(docs):
    checks = D.check_citations(bundle(), list(docs.values()))
    assert len(checks) == 74
    assert all(c.result == D.FOUND for c in checks), [c.text for c in checks if c.result != D.FOUND]


def test_citation_on_the_wrong_page_is_reported(docs):
    result, pages = D.check_citation("Financial Covenants", 10, docs["revolver"])
    assert result == D.OTHER_PAGE and 131 in pages
    assert D.check_citation("a sentence the revolver never says", 131, docs["revolver"])[0] == D.NOT_FOUND
    assert D.check_citation("anything", 1, None)[0] == D.NO_DOCUMENT


def test_shortened_quotes_are_checked_part_by_part(docs):
    q = "Prior to the occurrence of a Fall-Away Event ... greater than 3.00:1.00"
    assert D.check_citation(q, 131, docs["revolver"])[0] == D.FOUND
    assert D.check_citation("greater than 3.00:1.00 ... Prior to the occurrence", 131, docs["revolver"])[0] \
        != D.FOUND                                            # parts must be in order


def test_missing_documents_are_reported():
    checks = D.check_citations(bundle(), [])
    assert checks and all(c.result == D.NO_DOCUMENT for c in checks)


def test_scanned_pages_are_flagged():
    d = D.read_pdf(blank_pdf(3), "scan.pdf")
    assert d.empty_pages == [1, 2, 3] and "scanned" in d.status and d.status.startswith("⚠")


def test_not_a_pdf_gives_a_clear_message():
    with pytest.raises(D.DocumentError, match="not a PDF"):
        D.read_pdf(b"just some text, renamed to .pdf", "fake.pdf")


def test_cache_makes_rereading_instant_and_keeps_corrections(tmp_path):
    data = (ROOT / XPO["10q"][0]).read_bytes()
    first = D.load_or_read(data, "q.pdf", tmp_path)
    assert list(tmp_path.glob("*.json"))
    D.set_type_and_date(first, "10k", "2026-12-31", tmp_path)
    again = D.load_or_read(data, "renamed.pdf", tmp_path)
    assert again.name == "renamed.pdf" and again.page_count == 49
    assert (again.doc_type, again.date, again.type_guessed) == ("10k", "2026-12-31", False)


def test_type_guess_uses_titles_not_body_text():
    assert D.guess_type("$500,000,000 REVOLVING CREDIT AGREEMENT dated as of ...") == "revolver"
    assert D.guess_type("SENIOR SECURED TERM LOAN A CREDIT AGREEMENT ... revolving") == "term_loan"
    assert D.guess_type("UNITED STATES SECURITIES AND EXCHANGE COMMISSION Form 10-K") == "10k"
    assert D.guess_type("x " * 2000 + "REVOLVING CREDIT AGREEMENT") == "other"     # too far down: not a title
    assert D.guess_date("Form 10-Q For the quarterly period ended June 30, 2026", "10q") == "2026-06-30"


def test_quotes_are_checked_against_saved_copies_of_files_read_before(tmp_path):
    doc = D.Document(name="Old Indenture.pdf", fingerprint="abc", doc_type="indenture", date=None,
                     pages=[D.Page(1, "The Issuer shall not permit the Fixed Charge Coverage Ratio to fall.", "x")],
                     reader="pdfium")
    D.save(doc, tmp_path)
    saved = D.saved_documents(tmp_path)
    b = {"terms": {"documents": {"indenture": {"file": "Old Indenture.pdf", "type": "indenture"},
                                 "revolver": {"file": "Someone else's CA.pdf", "type": "revolver"}},
                   "covenants": [{"source": {"document": "indenture", "page": 1,
                                             "quote": "shall not permit the Fixed Charge Coverage Ratio"}},
                                 {"source": {"document": "revolver", "page": 1, "quote": "anything"}}]}}
    results = {c.document: c.result for c in D.check_citations(b, [], saved)}
    assert results == {"indenture": D.FOUND, "revolver": D.NO_DOCUMENT}    # matched by file name only


def test_pasted_text_becomes_a_document_in_parts_that_quotes_are_checked_against():
    from engine import guidance as G
    text = "Operator: Welcome to the call.\r\n\r\n" + "\n\n".join(
        f"Remark {i}. For 2027 we expect adjusted EBITDA of $1.3 billion to $1.4 billion." for i in range(150))
    d = D.from_text(text, "Q3 call (pasted)", "earnings")
    assert d.reader == D.PASTED and d.doc_type == "earnings" and d.page_count > 3
    assert all(len(p.text) <= D.PART_CHARS for p in d.pages) and not d.empty_pages
    assert "\r" not in d.pages[0].text and "Remark 0." in d.pages[0].text
    assert D.check_citation("Remark 60. For 2027 we expect adjusted EBITDA", d.pages[1].number, d)[0] != D.NOT_FOUND
    assert G.relevant_pages(d) and '<page number="1">' in G.reading_file(d)
    assert D.from_text(text, "other name", "earnings").fingerprint == d.fingerprint     # same text: same reading
    with pytest.raises(D.DocumentError):
        D.from_text("   ", "x", "earnings")
    one_long = "word " * 2000                                                       # no paragraphs at all
    assert all(len(p) <= D.PART_CHARS for p in D.split_parts(one_long))


def test_picture_only_pdfs_are_flagged():
    pic = D.Document("deck.pdf", "fp", "presentation", None, [D.Page(i, "", "") for i in (1, 2, 3)], "pdfium")
    assert "pictures only" in D.picture_only(pic) and "Paste the text instead" in D.picture_only(pic)
    half = D.Document("deck.pdf", "fp", "presentation", None,
                      [D.Page(1, "x" * 400, "x" * 400), D.Page(2, "", ""), D.Page(3, "", ""), D.Page(4, "x" * 400, "x" * 400)],
                      "pdfium")
    assert "2 of 4 pages have no text" in D.picture_only(half)
    ok = D.Document("a.pdf", "fp", "10q", None, [D.Page(1, "x" * 400, "x" * 400)], "pdfium")
    assert D.picture_only(ok) == ""
