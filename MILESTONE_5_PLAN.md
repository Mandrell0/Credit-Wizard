# Milestone 5 plan: Review (only what needs a person)

**Status:** built (2026-11-28), waiting for your confirmation before Milestone 6. Code: `engine/review.py`, the Review tab in `app.py`, tests in `tests/test_review.py` and `tests/test_app.py`. Decisions are saved in `extraction_cache/reviews/`.

**Goal:** the app already shows every term with its page, quote and check ("Terms and sources" on the
Results tab), and the debt table and recovery inputs are already editable. So the review step does NOT repeat
any of that. It lists only the items where a person has to decide something, lets them fix those, and keeps the
decision. Nothing else in the app changes.

---

## 1. A small "Review" tab: only the open items

The tab label shows how many items are open, e.g. **"Review (3)"**. With nothing open it says
"Nothing to review" and stays out of the way. Each item is one short card: what the problem is, the evidence
(quotes and pages), and a choice.

| Kind of item | When it appears | Example | The choice |
|---|---|---|---|
| **Disagreement** | A term read from the documents differs from the saved terms for the same company | General lien basket: documents say "greater of $480mm and 30% of EBITDA" (p.38, clause 25); saved terms say $150mm (p.36, clause 6(B)) | Keep the documents' value / keep the saved value / type a different one |
| **Placeholder** | A value Claude could only partly find and filled in | Bond maturity "2031" only, shown as 31 Dec 2031 | Type the exact value, with page and quote |
| **Missing** | Something the results need is not in what was read | No 10-Q read, so no debt table; no maintenance covenant found in a credit agreement | Type the value with page and quote, or mark "really not in the documents" |
| **Unverified quote** | A quote was not found on any page (✗) | | Fix the page or quote (rechecked at once), or remove the term |
| **Document dates** | Only when something looks wrong | 10-Q more than about 4½ months old; a date that could not be read | Type the date, or confirm |

Every value typed in needs a page and a quote, like every other term (project rule 6), and the quote is
checked against the PDF straight away.

## 2. Decisions are kept

- Each decision is saved for that company on the computer running the app, so the item does not come back
  when the company is opened again.
- Decisions are included in the downloaded terms file, so a group can share them.
- The Results tab uses the decided values at once. While items are open, the Results tab shows one line:
  "3 items to review" with a link to the tab. Results are never blocked.

## 3. What does not change

- "Terms and sources", the debt table and the recovery inputs stay as they are.
- No full editable copy of every term. (If a term is missing that no item catches, it can still be added by
  typing it as a "Missing" item.)

## 4. Tests

- The XPO run from your documents shows exactly the open items it should: the lien basket disagreement and
  the maturity placeholder.
- Choosing a value updates the results (e.g. the lien basket changes debt capacity) and the item disappears.
- A typed value with a wrong quote is flagged; a decision survives reopening the company.
- With the saved XPO terms alone, the tab says "Nothing to review".

## 5. Not in this milestone

SEC EDGAR download, OCR for scanned PDFs, and the Milestone 6 items.
