# Milestone 3 plan: PDF reading

**Status:** built (2026-11-28), waiting for your confirmation before Milestone 4. Code: `engine/documents.py`,
the Documents tab in `app.py`, and tests in `tests/test_documents.py` and `tests/test_app.py`.

**Goal:** you upload the deal documents, and the app reads the text of every page, keeps each page's
number, shows you what it read, and checks it. **No AI yet.** Pulling covenant terms out of the text is
Milestone 4. In this milestone the results still come from the saved terms file.

---

## 1. What you will see

**A new "Documents" tab** (between "Results" and "Debt & recovery inputs"):

1. **Upload box** for one or more PDFs (indenture, credit agreements, 10-Q, 10-K, presentations, ...).
2. **One row per file:**

   | File | Type | Date | Pages | Reading |
   |---|---|---|---|---|
   | XPO Revolver CA.pdf | Revolver credit agreement ▾ | Feb 2025 ▾ | 185 | ✓ text on every page |

   - **Type** is guessed from the first pages ("INDENTURE", "CREDIT AGREEMENT" + "revolving" / "term
     loan", "FORM 10-Q", ...). You can change it.
   - **Date** is guessed ("Dated as of ...", "For the quarterly period ended ..."). You can change it.
     Milestone 5 needs document dates, so they are captured now.
   - **Reading** flags problems loudly: "⚠ 12 pages have no text (probably scanned)", "✗ password
     protected", "✗ not a PDF". Nothing is skipped silently.
3. **Page viewer:** pick a document and a page number to see the text the app read from that page.
4. **Search:** type a phrase (e.g. "Fall-Away Event") to list every page it appears on, with a snippet.

**Citation check** (also on the Documents tab): every quote behind the saved terms is looked up on the
page it cites. There are 33 for XPO.

| Result | Meaning |
|---|---|
| ✓ Found on the cited page | The citation is right |
| ⚠ Found on another page | Shows the right page number to fix |
| ✗ Not found | The quote or the document is wrong, or the document is not uploaded |

I tested this already: **all 33 XPO citations can be verified** once the reader handles two formatting
quirks (quotes shortened with "...", and superscripts like "91st" that the PDF stores as "91 st").

**Sidebar documents checklist:** ticks come from the uploaded files as well as the saved terms.

---

## 2. Under the hood

New file `engine/documents.py`. The screen code stays in `app.py`.

- **Reading:** text for each page, with the **PDF page number** (1 = first page of the file), as the
  build plan requires for citations.
- **Cleaning:**
  - Remove lines that repeat on every page, such as the browser print header in the XPO files
    ("11/27/26, 7:03 PM sec.gov/Archives/...").
  - Re-join words broken across lines.
  - Fix superscripts ("91 st" → "91st").
  - The raw text is kept as well, so nothing is lost.
- **Searching:** matching ignores spacing, line breaks, curly vs. straight quotes and "..." gaps.
- **Saving:**
  - Read text is saved in a `document_cache/` folder, keyed by the file's fingerprint.
  - Re-uploading the same file is instant.
  - Milestone 4's AI extraction reads the same saved text.
- **Nothing company-specific:** type and date detection use general wording found in any indenture,
  credit agreement or SEC filing.

**Reader speed (tested on the XPO files):**

| File | Pages | pdfplumber | pdfium |
|---|---|---|---|
| Revolver CA | 185 | 67 s | 2 s |
| Term Loan A CA | 166 | 64 s | ~2 s |
| Indenture | 149 | 49 s | ~2 s |
| Q3 10-Q | 49 | 14 s | <1 s |

Both give the same text. pdfium is already installed, because pdfplumber uses it underneath.
**pdfium is the main reader** (decision 1). pdfplumber is the backup if pdfium cannot open a file.

---

## 3. Tests

- The four XPO PDFs read with the right page counts (149, 185, 166, 49) and no empty pages.
- Revolver page 131 contains "7.13 Financial Covenants" and "3.00:1.00", and the browser header is gone.
- Type and date are detected correctly for all four XPO documents.
- All 33 saved citations verify on their cited pages.
- A blank page is flagged as "no text (probably scanned)". A text file renamed to .pdf gives a clear error.
- Search finds "Fall-Away Event" on the right pages.
- Screen test: upload a PDF → its row, page viewer and citation check appear, and the other tabs still work.

---

## 4. Not in this milestone

- AI extraction of terms (Milestone 4) and the review screen (Milestone 5).
- OCR for scanned PDFs: these are flagged instead. OCR can be added later if a team has scanned documents.
- Results do not change based on the uploaded documents yet.

---

## 5. Decisions (answered 2026-11-28)

1. **Reader:** pdfium is the main reader and pdfplumber is the backup. CLAUDE.md will be updated to match.
2. **Saving read text:** saved in a `document_cache/` folder inside the project.
3. **Upload:** a new "Documents" tab.
