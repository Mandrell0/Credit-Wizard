# Milestone 11: slide decks in CREDIT's two formats (APPROVED 2026-12-12)

Comes before e (Excel export) and Addendum 3 of Milestone 10, which stay queued.

## What the user asked
- The segment analysis (Revenue build, Cost build) goes into the slides.
- Rebuild the slide export on the team's real decks: Format 1 = the XPO deck, Format 2 = the SM Energy deck.
- Two choices: (A) only the Credit Wizard slides; (B) the full presentation. For B the user still picks which Credit
  Wizard slides go in and whether they get commentary.
- A: as now, but the format must be exact. B: the whole deck, as close to the original as possible; blank boxes
  where the user fills in.
- Credit Wizard slides the originals do not have go where they fit best, in the closest slide style.
- Once made: list what the app is unsure about, at the bottom of the screen and in appendix slides at the end.
- The AI fills in everything to the best of its ability, with the most relevant facts for this bond (XPO had Yellow:
  another company gets its own key event, an acquisition, or else something that happened or may happen that
  changes the recommendation). Bond terms stay as the bond's terms.
- Left for the user (boxes to fill or screenshot slots): the mispricing / fair spread, the scorecard (they have the
  Moody's documents), the Output pages (screenshots), the peer comparison, relative value (screenshot and
  commentary, the whole slide), the model's balance sheet and income statement in the appendix (screenshots).
- Same fonts, spacing, colours, headings, boxes. Only change for Format 1: use the full slide width (the XPO
  slides leave about an inch empty on each side).

## The two formats (studied slide by slide, rendered through PowerPoint)
Format 1 (XPO, 37 slides): Georgia; maroon titles (#861F41) 22pt top left; CREDIT logo top right; maroon kicker
bar under the title; maroon-header tables with banded rows; maroon/orange charts; content between 1.04" and 12.27".
Title; Executive Summary; Investment Thesis; Business; Pricing/Margins; Risks and Mitigants; Industry (2); Market
factors; Key event (Yellow) and its financing; Capital Structure; Key Management; Management Execution; Key
Covenants; Adjusted EBITDA; Segment Analysis; Output Base; What is a Downside?; Output Downside; Mispricing
(spreads); Peer KPIs; Relative Value; Liquidity / maturities; Expected Loss + Altman Z; Scorecard; Appendix A-J
(BS, IS, segment builds, cost build, YAS, financial snapshot, three picture slides).
Format 2 (SM Energy, 36 slides): Georgia 36pt black titles with a rule under them; logo top right; "VT Confidential"
and the Virginia Tech mark at the bottom; maroon box headers with orange table headers; "Key Takeaways" side panels.
Title; Executive Summary; Business Overview; Business History (timeline); Operations; Footprint (map); Key Credit
Risks (4 boxes); Key Covenants (4 boxes); Key event (cost synergies); Market / Macro / Industry; Share price;
Management Team; Management Quality; Guidance vs Actual; Score Card (with the mispricing); Adjusted EBITDA;
Capitalization; Pricing outlook; Segmented Revenue Outlook (one per segment); Hedging; Base and Weak case outputs;
Ratio Analysis; Comparable Companies; Expected Loss & Yield; Debt Maturities; Relative Value; YAS; Appendix BS, IS.

## How it is built
The two decks are copied into templates/ and used themselves, so every font, size, colour, box and spacing comes
from the original. Each slide is copied and each shape on it is mapped once (by hand, in engine/deck_formats.py):
- title, kicker, bullets, side panel -> text written for the new company (the formatting of each run is kept)
- tables -> refilled from the app's numbers (same cell styles; rows added or removed in the same style)
- charts -> refilled from the app's numbers where the app has them; otherwise an empty chart frame to fill
- pictures (headshots, logos, maps, Bloomberg screens) -> an empty box of the same size: "Paste ... here"
- fixed parts (logo, rules, page number, VT Confidential) -> kept
- Format 1 only: the content is spread to the full width (0.45" margins, like Format 2).

Where the numbers come from: the team's model and documents (Home tab), the Credit Wizard results, the Revenue
and Cost builds (10-Ks and guidance), the bond terms. The words come from the AI (through the AI chat, the way the
app reads documents now): one prompt with the company's documents and the app's numbers; the reply gives the text
of every slide, each fact with its document, page and quote (the rule for every AI-written fact). Facts it is not
sure of, and slides whose topic does not fit the company (e.g. Hedging for a company with no commodities, LTL vs FTL
for a non-trucker), are re-aimed at the nearest relevant topic and go on the "To verify" list.

Credit Wizard slides placed where they fit (closest style):
| Credit Wizard slide | Format 1 (XPO) | Format 2 (SM) |
| Covenant tests / scorecard | Key Covenants | Key Covenants (4 boxes) |
| Adjusted EBITDA | Adjusted EBITDA | Adjusted EBITDA |
| Capital structure, debt capacity | Capital Structure | Pro Forma Capitalization |
| Liquidity, maturities, refinancing | Liquidity Covers the ... Maturity | Debt Maturity Schedule |
| Recovery, expected loss, Altman Z | Expected Loss + Altman Z | Expected Loss & Yield |
| FCCR, cash flow, downside tests | after What is a Downside? | after Financial Model - Weak Case |
| Revenue build (per segment) | Segment Analysis + Appendix segment builds | Segmented Revenue Outlook (one per segment) |
| Cost build | Appendix Cost Segment Build | new "Segment Cost Outlook" after the revenue slides |
| Defaults history | after Expected Loss | after Expected Loss & Yield |

Left for the user, as boxes in the slide's own style: mispricing / fair spread, scorecard (Moody's factors and
weights laid out, scores empty), Output Base / Downside (screenshot slots; the commentary beside them is filled
from the model), peer comparison (the table, empty), relative value (whole slide), YAS, the appendix BS and IS
(screenshot slots), headshots, maps and other pictures.

"To verify": shown in a box at the bottom of the screen once the deck is made, and as "Appendix | To verify"
slides at the end of the deck (each item: the slide, what to check, why).

## Steps (one at a time, check in after each)
1. (BUILT 2026-12-12: engine/deck_formats.py, engine/deck_catalog.py, tests/test_deck_formats.py) Formats: copy the two decks into templates/; map every shape of every slide; prove it by rebuilding each deck
   with its own text (it must come out the same); Format 1 widened to the full slide.
2. (BUILT 2026-12-12: engine/deck_cw.py, the Slides tab in app.py, tests/test_deck_cw.py) Choice A, Credit Wizard slides only, in Format 1 or 2, exact; the segment slides added. The bond function gets
   the 10-K and guidance uploads (optional, for the segment slides; readings are shared with the modeling function).
3. Choice B, the full deck: every slide in the chosen format, the app's numbers filled in, the user's slides as
   boxes and slots, Credit Wizard slides placed, the To verify list (screen and appendix).
4. (BUILT 2026-12-12: engine/deck_writer.py, tests/test_deck_writer.py) The AI writing: the prompt and reading the reply (text per slide, document/page/quote per fact, the key event,
   unsure items to To verify).
5. Tests; generate both formats for XPO and check them side by side with the originals through PowerPoint.

## To confirm with the user
- The decks used: "XPO pitch deck.pptx" and "SM Energy Slide Deck Copy.pptx" (both saved 2026-12-12 in Downloads).

## On approval (user, 2026-12-12)
"Remember that there are 2 different formats that the user can choose from. Take your time to build this. Accuracy is
more important than speed. Also, make sure that the AI building the slides based on the formats takes its time as
well as much as needed. Give a time estimate with a scroll wheel when making the slides. Clarify the process in the
directions in steps."
-> the prompt tells the AI to take as long as it needs and check every fact; a spinner with a time estimate while the
   deck is made; numbered steps in the slide tab's directions.

## Step 1 notes (built 2026-12-12)
- Every text shape (272 + 409) and table (16 + 20) is written back byte for byte; new text takes the shape's own
  paragraph looks (bullets, bold lead-ins by run position); tables grow, shrink and add columns in their own style.
- Slides are copied (charts get their own copy, pictures shared), dropped and reordered; PowerPoint opens the results.
- Format 1 widened from 1.04"-12.28" to 0.45"-12.88": text, tables, charts and the frame rules stretch; the logo and
  page number move to the right edge; slides already built full width (Output pages, appendix screenshots) move
  only their title, logo, rules and page number.
- Many charts in both decks are drawn with shapes (bars, labels), not chart objects (e.g. XPO slides 4, 5, 11, 21;
  SM slides 16, 31). Step 3 must redraw those from the app's numbers.

## Step 2 notes (built 2026-12-12)
- engine/deck_cw.py builds every slide from copies of the format's own slides: the frame slide (title, lines,
  logos, page number), its tables (header, body and total rows copied from the deck's own table), its number tiles,
  chart and commentary boxes ("Key Takeaways": Format 1 a side panel, Format 2 a bar with boxes).
- Each section is fitted on one slide where it can: the commentary gets smaller first, then the chart, then the
  table (down to 9pt). Otherwise the table carries on to "(continued)" slides with its headings repeated, and
  commentary with no room gets a slide of its own. Narrow tables have the commentary beside them, wide ones under.
- Charts take the new numbers on their own scale (old fixed axis limits, steps, labels and % formats removed).
- Title slide: company, bond and date filled in; Recommendation, Sector, Industry and Deal Team left "[fill in]";
  the old company logo replaced by a dashed "Paste the company logo here" box.
- A check after every build: nothing off the slide or over the footer (shown as "Format check").
- Revenue and Cost builds as sections (engine/deck_cw.segment_sections): all segments and each segment, the reasons
  for each input as commentary; downside versions and the cost of each segment are there to tick. The bond
  function's Slides tab has its own optional 10-K and guidance uploads; readings are shared with the modeling
  function, and edits made in the build tabs during the visit are used.
- The Slides tab: numbered directions (6 steps), "What to make" (the full presentation marked as the next step),
  the format (Format 1, Format 2, or an uploaded format on the older engine), and a progress bar with a time
  estimate (a deck takes about 1 second).
- Checked by rendering both formats through PowerPoint (title, results and build slides).

## Step 3 notes (BUILT 2026-12-12): engine/deck_full.py
- Every slide of the format is copied in order. Its words become slots (Slot: id "key.shapeid", "key.title",
  "key.shapeid.rRcC" for table cells, "key.shapeid.chart"), each with the original deck's text as the example of
  what goes there. Until step 4 fills them (texts={slot id: text}), AI slots show a grey "[to write]" / "[ ]" in
  the box's own style; the team's slides (mispricing, peers, relative value, scorecard, share price) are emptied.
- Kept: generic headings (Key Takeaways...), numbered circles and map letters; table heading rows and, for the
  team's tables and tables of standard measures (KEEP_FIRST), row names and Category / Factor / Weight columns,
  unless they name the old companies (OLD_NAMES) or are numbers; the format's own company is renamed.
- Pictures -> dashed paste boxes (labels in PASTE; kept clear of tables and text); charts drawn with shapes ->
  one "Chart to fill" box each (REGIONS, by shape id); chart objects emptied (Series 1..n); old score/rating
  colours greyed.
- Credit Wizard slides placed by PLACE (replace or after a topic slide; COVERED slides dropped when their group
  has slides); untopical ones go before the Appendix divider. Format 1: segment builds become lettered appendix
  slides; Format 2: "Segmented Revenue Outlook (X)" / "Segment Cost Outlook (X)".
- Executive Summary key terms table filled from the bond's terms (TERM_ROWS); unknown ones "[fill in]".
- "Appendix | To verify" slides list what to paste, fill and check; appendix letters re-assigned; page numbers set.
- The layout check covers only what the app adds to the format's own slides (their own layout is by design).
- Builds in about 4 seconds; 45 slides (Format 1) / 44 (Format 2) for XPO with the builds.

- App: "The full presentation" choice (Format 1 or 2 only); key terms from the documents read (app.deck_facts:
  issuer, ranking, coupon, maturity, amount, debt mix, YTW); "To verify before presenting" box under the download.
- Tests: tests/test_deck_full.py (12) and test_app::test_slides_tab_makes_the_full_presentation. 400 pass.

## Step 4 notes (BUILT 2026-12-12): engine/deck_writer.py
- One file for the AI chat: instructions (take your time; example = kind and length only, never its facts; bold
  shown as **...**; key event of the AI's choosing; off-topic slides re-aimed and flagged; no buy/sell call; a page
  and word-for-word quote per fact; numbers only from quotes or the Credit Wizard results, rounding allowed), the
  Credit Wizard results as text, the documents' useful pages (newest 10-K: Business, Risk Factors (8 pages), MD&A
  (10); 10-Q: MD&A; call and presentation whole, 30 pages max each), and every AI box, slide by slide, in parts of
  about PART_UNITS (Format 1 about 5 parts, Format 2 about 8). About 320,000 characters for XPO.
- Each pasted reply (one per part) is checked (read_part): quotes looked up on their page (another page of the same
  document is accepted); every number must be in the box's quotes, or in the Credit Wizard results when the box
  cites "Credit Wizard", or in the bond's terms; a box with a fact needs a found quote; titles and short labels
  need none; too long for its box -> left out. Left-out boxes and the AI's own notes go to "To verify" with the
  AI's words and the reason (combine -> extra for deck_full.build).
- deck_full: Slot.look (the example with bold marked), text written line by line in the looks of the example's
  lines (_paras_like: bold lead-in kept, plain text never bolded by mistake), charts filled from the reply, extra
  To verify items under the slide's written title.
- App: step 5 of the full presentation (deck_writing_box): download the file, the first message, one paste box per
  part shown in turn with the next message; the documents come from step 3 (uploads or XPO samples).
- Real run 2026-12-12 (part 1 of Format 1, written by Claude from the file as an AI chat would): 41 of 42 boxes passed; the one left out was a genuine missing quote. The run found and fixed: base and downside Credit Wizard sections were not labelled; a year followed by a comma read as a number; sub-headings in a box lost their look (now marked [k] in the examples and in the reply). Not yet tried in a separate claude.ai chat.

### Step 5 notes (BUILT 2026-12-12)
- Every new slide now records which slide of the format it came from (Built.origins). Both full decks (XPO, with the
  Revenue and Cost build slides and the real part 1 writing) were drawn next to their originals, slide by slide.
- Fixed from that check: short table headings kept ("$M"); old bonds and figures taken out of row names ("XPO 7.125 '31",
  "CHRD 6⅞ '30", "Market cap (117.1mm × $179.92)" -> "Market cap"); standard row names kept on Format 2's Business
  Overview and Pro Forma Capitalization; titles with a subtitle keep a "[to write]" subtitle line; a big figure over
  a caption gets "[ ]" over "[to write]"; labels, lines and bands drawn over an emptied chart removed; score badges
  drawn as a shape under the text greyed; "FTL" added to Format 1's old words.
- Left as they are (small): grids drawn as separate shapes (Format 2 Management Quality) show "[ ]" in their
  headings until the AI copies them; period headings such as "LTM (Post-Merger)" stay as written.

### Prompt version 2 (2026-12-15): fuller, sharper decks
- The instructions are written for a credit pitch: every slide answers whether the bond gets paid back, credit
  numbers come from the Credit Wizard results (so the deck matches the model), and are judged against CREDIT's
  hurdles (FCCR 1.50x base / 1.25x downside, ~25% covenant cushion, ~40% unsecured recovery). Titles and kickers are
  headlines with a number; density matches the example; honest about what hurts the credit.
- What a strong slide does (deck_writer.BRIEFS): a credit brief for every slide the AI writes, in both formats.
- Storyline: part 1 opens with the key event, the four thesis reasons and the top risks; later parts keep to it.
- Calcs: the AI may work out growth rates, margins, bp changes, sums and ratios (e.g. cumulative leverage on the
  Capital Structure slide) only by showing the formula; the app redoes it. A wrong sum, a number in the formula with
  no source, or anything but numbers and + - * / leaves the box out (To verify, with the reason).
- Pages: the Liquidity and Capital Resources part of MD&A (up to 5 pages) and the debt note (up to 3) are always
  given, even past the MD&A cap (the XPO 10-Q's liquidity section on p.39 used to be cut off); the 10-K's debt and
  refinancing risk factors are added. Risk Factors cap 8 -> 10, MD&A 10 -> 12, 10-Q MD&A 8 -> 10. File for XPO:
  about 376,000 characters (Format 1), 387,000 (Format 2).
- The recommendation and fair value box is left out by the AI and listed in To verify (the team's call).
- Checked: a sample reply (thesis, capital structure with cumulative leverage from calcs) passed the checks and was
  drawn through LibreOffice. Not yet run in a separate claude.ai chat end to end.
