# Milestone 4 plan: AI extraction

**Status:** built (2026-11-28), waiting for your confirmation before Milestone 5. Code: `engine/extraction.py`,
the "Extract terms with AI" section of the Documents tab in `app.py`, and tests in `tests/test_extraction.py` and
`tests/test_app.py`. A real 10-Q-only button run cost $0.28, took under a minute, verified all 20 of its quotes on
the cited pages, and matched the hand-entered debt table (total debt, secured debt, cash, buybacks: 4 of 4).

**One change from the plan:** the API's "enforced answer layout" option rejected this layout as too large. So the
button uses the same written layout as the free version, and the app checks the answer the same way. If an answer
doesn't match, the app sends Claude the fix-up message once, automatically.

**Goal:** the app reads the uploaded documents (from Milestone 3), and Claude pulls out the covenant terms
as structured data. Every term comes with its page number and a quote. The app then:

- checks each quote really is on that page;
- compares the result against the hand-entered XPO terms, which serve as the answer key;
- lets you use the extracted terms for the results.

**There are two ways to run the AI step. Both give the same kind of result and get the same checks:**

| | **Free version (no key)**: the main route for groups | **Button (API key)**: optional |
|---|---|---|
| Who pays | Nobody extra. Each person uses their own claude.ai account (free or paid) | Whoever owns the key in that copy's `.env` |
| Steps | Upload one file to claude.ai, paste the instructions, paste the answer back | Press Run |
| Sends | One combined file of the relevant sections | The whole documents |

The full editable review screen is Milestone 5. Everything outside the AI step (Results, scenarios,
recovery, pricing, the Documents tab) needs no key and stays free.

---

## 1. Getting the documents in

- **Upload box (as now):** select all the PDFs in a folder at once.
- **New: "Read every PDF in a folder"** when the app runs on your own computer. Type or paste the folder
  path, and the app reads every PDF in it. This doesn't apply to an online copy, which can only see files you
  upload.

---

## 2. Free version (no key): what you will see

On the **Documents** tab, an **"Extract terms with AI"** section with a **"Free (claude.ai)"** option:

1. **"Make the file for claude.ai"** builds **one text file** for the whole company. It holds only the
   relevant parts of each uploaded document:
   - indenture and credit agreements: definitions of the key terms (EBITDA, Indebtedness, the leverage
     ratios), the debt, liens and restricted payments covenants, the financial covenants, events of default,
     change of control, and the cover pages (facility size, maturity);
   - 10-Q: the debt note, cash, and the share buyback section.

   Each page is marked with its document and PDF page number, for example
   `<page document="Revolver" number="131">`, so Claude's page numbers line up exactly with the app's.
   Sections are found by general headings and wording used in any indenture or credit agreement, never
   anything XPO-specific.
   - The app shows the file's size and how many pages of each document went in. It warns if the file is
     likely too big for a free plan.
   - Option to add any page by number, or to include the whole documents for someone whose plan can
     take it.
   - **Download** the file.
2. **Instructions** in a box with a **Copy** button.
3. **Steps on screen:**
   - open claude.ai and start a new conversation;
   - upload the file;
   - paste the instructions and send;
   - copy Claude's whole answer.
4. **"Paste Claude's answer"** box. The app reads it, including when Claude wraps it in extra text or
   code marks.
   - If the answer is incomplete or in the wrong format, the app says what's wrong. It also gives a short
     message to paste back to Claude ("please fix ..."), so nobody has to edit the answer by hand.
   - If Claude stopped partway through (long answers on a free plan), the app shows a "continue" message
     to paste, and then joins the parts.
5. Then the same **results, checks and comparison** as the button (§4).

---

## 3. Button (API key): what you will see

The **"Button (API key)"** option, shown when a key is found:

1. **Before running:** the estimated cost and time (about $3–4 and a few minutes for the XPO set; see §7),
   and a **Run** button. Nothing is sent until you press it.
2. **While running:** progress for each document (indenture, revolver, term loan, 10-Q).
3. Then the same **results, checks and comparison** as the free version (§4).

**Keys and online copies:**
- On your own computer, the key is read from the `.env` file. It is never shown on screen.
- An online copy for groups should **not** have your key in it. Otherwise everyone who presses Run spends
  your credit. Without a key, that copy shows only the free version, plus an optional box where a person can
  type **their own** key. A key typed there is used only for that person's visit and never saved.
- With no key at all, the app says so plainly and points to the free version.

If the new account's usage limits are too low for a whole credit agreement in one request, the app splits
each document into pieces and sends them a short time apart. The run takes longer but costs about the same.

---

## 4. Results, checks and comparison (both versions)

1. **Results:** one row per extracted term:

   | Term | Value | Document | Page | Quote | Check |
   |---|---|---|---|---|---|
   | Secured net leverage (maintenance) | ≤ 3.00x quarterly | Revolver | 131 | "…greater than 3.00:1.00…" | ✓ quote on p.131 |

   - **✓** means the quote was found on the cited page.
   - **⚠** means it was found on another page; the app shows the right page and corrects it.
   - **✗** means the quote was not found anywhere. The term is marked **unverified** and is never accepted silently.
2. **Comparison with the saved terms** (for XPO, the answer key): each term is marked "same", "different"
   (both values shown) or "missing", with a score such as "31 of 33 match". For a new company with no saved
   terms, the app lists what was found and what is missing.
3. **"Use the extracted terms"** button: the Results tab switches to the AI's terms. The saved XPO terms
   stay untouched, and you can switch back or download the extracted terms as a file.
4. **Each run is saved** (free or button), with which version made it. Re-opening the same documents shows
   the saved run at no cost. When you've done both versions on XPO, the app can show them side by side.

---

## 5. What gets extracted

The output has the **same layout as the saved terms file**, so the whole Results tab works on it unchanged.

| From | What |
|---|---|
| **Bond indenture** | Our bond (coupon, size, maturity, secured or not); incurrence tests (FCCR ratio debt, liens test, unlimited restricted payments); baskets (credit facilities, general debt, general RP, ...) as "greater of $X and Y% of EBITDA"; key definitions; change of control, fall-away, cross-acceleration |
| **Credit agreements** (revolver, term loan) | Maintenance covenants (limit, quarterly testing, step-ups); springing maturity; equity cure; facility size and maturity |
| **Latest 10-Q** | Today's debt table (each instrument: amount, rate, maturity, secured), cash, buyback program |

Not extracted: the S&P recovery inputs. They come from the S&P report, not the deal documents, and stay
on the "Debt & recovery inputs" tab.

---

## 6. How it works

New file `engine/extraction.py`. The screen code stays in `app.py`.

- **The same instructions for both versions**, so their results can be compared fairly. They are general,
  never XPO-specific. They say:
  - what each covenant type is;
  - quote word for word, citing the page marker;
  - state "not found" instead of guessing;
  - give $ amounts in thousands, to match the team models;
  - answer in the exact layout the app reads.
- **Button version:** one request per document, sent as the cleaned page text with page markers. The answer
  is checked against the layout like a pasted one, and Claude is asked once to fix it if needed. It uses
  Claude Opus 5.5, and the API's automatic fallback model is switched on in case a request is declined.
- **Free version:** the app checks the pasted answer against the same layout and explains any problem.
- **Checking:** every quote, from either version, goes through the Milestone 3 citation checker.
- **Saving:** results go in `extraction_cache/`, keyed by the documents' fingerprints, the version (free or
  button), the model and the instructions version. The cost of each button run is recorded.
- **API key:** read from `.env` or typed in for one visit. It is never written in the code, saved or shown
  on screen. `.env` is already in `.gitignore`.

---

## 7. Cost (estimate for the XPO set)

| | Indenture | Revolver | Term loan | 10-Q | Total |
|---|---|---|---|---|---|
| Pages | 149 | 185 | 166 | 49 | 549 |
| Input tokens (approx.) | 115k | 152k | 141k | 25k | ~430k |

- **Free version:** $0 for you. It uses each person's own claude.ai plan, within that plan's limits.
- **Button, Claude Opus 5.5** ($4 per million input tokens, $20 per million output): about **$1.75 input +
  $1–2 output and reasoning ≈ $3–4 per company**, first run only. The $5 minimum credit covers about one
  full XPO run, or start with a 10-Q-only test run for well under $1.
- Re-opening a saved run costs nothing. The app shows the real cost after each button run.

---

## 8. Tests

- **Normal test runs make no API calls and cost nothing.**
- **Combined file:**
  - it contains the key XPO pages, such as revolver p.131 (Financial Covenants) and the indenture's debt and
    restricted payments covenants;
  - every page is marked with its document and number;
  - it is much smaller than the full text;
  - added pages appear in it.
- **Pasted answers:**
  - a clean answer, one wrapped in extra text or code marks, and one split in two parts are all read;
  - a broken or incomplete answer gives a clear message and a fix-up message to paste.
- **Checks and comparison:**
  - a wrong page is corrected and an unverified quote is flagged;
  - the comparison with the saved terms is right;
  - the Results tab runs on extracted terms.
- **Accuracy test against the answer key**, on a saved real XPO run (from the free version, and from the
  button once your key exists): every covenant limit (3.00x, 2.00x, 3.50x, ...), every basket's $ amount and
  EBITDA %, and the coupon, size and maturity of our bond must match the hand-entered XPO terms.
- **One optional live button test** calls the API. It runs only when you turn it on, and costs one
  extraction.
- **Screen tests:**
  - free version: make the file, copy the instructions, paste an answer, see the results;
  - button: shows the estimate, and a missing key gives a clear message;
  - "Use the extracted terms" changes the Results tab;
  - the folder option reads every PDF in a folder.

---

## 9. Not in this milestone

- Editing the extracted terms in a table and recording document dates there (Milestone 5).
- Finding and downloading filings automatically from SEC EDGAR by company name or ticker (possible later,
  in Milestone 6).
- S&P recovery inputs, OCR for scanned PDFs, extracting from 10-Ks and investor presentations.

---

## 10. Decisions (answered 2026-11-28)

1. **Free version is the main route for groups.** One combined file of the relevant sections, uploaded to
   each person's own claude.ai account. One upload and one paste per company.
2. **Button version is optional**, for anyone with their own API key. You'll try it on XPO to compare.
3. **Model for the button:** Claude Opus 5.5.
4. **After extraction:** the Results tab switches only when you press "Use the extracted terms".
5. **10-Q debt table:** extracted too (debt instruments, cash, buyback program).
6. **Online copies** never carry your key. People use the free version or type in their own key.
7. **Folder option:** read every PDF in a folder when running on your own computer.

## 11. Setting up the API key (you do this, only for the button)

1. Go to console.anthropic.com, sign up or log in, and add credit under **Billing** ($5 is enough to try it).
   Turn **auto-reload off** so you can never be charged more than you put in.
2. Under **API Keys**, choose **Create Key** and copy it. It starts with `sk-ant-`.
3. In the project folder, create a file named exactly `.env` containing one line:
   `ANTHROPIC_API_KEY=sk-ant-...` (your key).
4. Don't paste the key into the chat. `.env` is already excluded from git, so it won't be shared.

---

## 12. Redesign (requested and built 2026-11-28)

The free version kept failing because the screen mixed "send to Claude" and "paste Claude's reply" boxes (the
message meant for claude.ai ended up in the answer box). New design: simpler, and automatic when there is a key.

**Sidebar (left)**
1. Team models (as now).
2. **Company documents:** one upload box for all the PDFs (any number of companies at once), plus "read a folder"
   on your own computer. The required/recommended checklist ticks off what was uploaded.
3. **Claude key:** "Using the key in .env" on your computer; on an online copy, a box for the person's own key
   (used for that visit only, never saved). No key → the free route.
4. **Company:** a picker with XPO (saved terms) and every company read from the uploads. Choosing one switches the
   Results tab to it.

**With a key (automatic)**
- As soon as documents are uploaded, each one is sent to Claude **on its own, with the same instructions**. Only
  the relevant sections are sent (all 33 XPO cited pages were in them), about $1.30 for an XPO-sized set. A
  document too big for one request is split into pieces sent one after another, and the answers are joined.
- Progress shows in the sidebar ("Reading the revolver, 2 of 4"). The cost shows when it finishes.
- Answers are grouped by the company name Claude reads from each document, so several companies can be uploaded
  together. Each document's answer is saved: re-uploading it costs nothing.
- When a company is done, the Results tab switches to it automatically.

**Without a key (free route, one document at a time)**
- The top of the Results tab shows one numbered row per uploaded document: **(1) Download this document's file**
  for claude.ai, **(2) Copy the message** (the same for every document), **(3) Paste Claude's reply** and Check.
- Each document is its own small file, so it fits a free plan. Finished documents get a ✓ and are saved.
- The app recognises when the message to Claude, or the file made for Claude, is pasted by mistake, and says so.

**Results tab**
- New section at the top: **"Terms and sources"**, one row per term with its value, document, page, quote and
  the quote check (✓ on the cited page, ⚠ corrected page, ✗ not found). This replaces the citation check.
- For XPO uploads, an expander shows the comparison with the saved XPO terms (the answer key).
- S&P recovery inputs are not in the deal documents; for a new company they are typed on the
  "Debt & recovery inputs" tab (as now).

**Removed:** the Documents tab (the page search and page reader go; the quote check moves to the Results tab).

---

## 13. Everything free (2026-11-28)

The paid API version is removed: no key box, no automatic reading, no `.env` key, and the `anthropic`
package is no longer needed. Every document is read free through each person's own claude.ai account, one
document at a time (§12). Answers saved earlier by the API version (XPO: all four documents) still load at no
cost. The `.env` file is no longer used by the app.
