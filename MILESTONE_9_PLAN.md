# Milestone 9 plan: analyze and improve the team's model

**Status:** plan approved 2026-12-10, then changed the same day: the second function **analyzes the team's
model and suggests what to change. It never changes the model and builds no new sheets** (building may come
later, see the end). Built in five steps, each checked with you before the next. Nothing in the bond side
changes except the opening question in front of it.

**Examples received:** the SM Energy / Civitas model (DJ, Permian, South Texas and Uinta basin tabs, the price
curve and the hedging tabs) and your XPO model (Segment analysis tab). What they show is in section 0.

---

## 0. What the two examples show

**How good segment models are built (what the suggestions point towards):**
- One block (or tab) per segment, 5 actual years then projections, with the years across the top.
- Revenue built as **volume × price** where the company reports volumes:
  - SM Energy, per basin and per product (oil, gas, NGLs): production × realized price, where realized price =
    the benchmark price (NYMEX WTI, Henry Hub, OPIS NGL; futures curve for later years) × a "realized to actual"
    ratio held at its historical average.
  - XPO North American LTL: shipments per day × weight per shipment × working days = hundredweight shipped,
    × price per hundredweight (cost pass-through + real pricing + a weight-mix effect), plus fuel surcharge
    (a regression on the diesel price).
  - XPO Europe: revenue by country (France, UK, rest of Europe), each grown at its own rate plus an FX change.
- Costs per segment as a % of that segment's revenue, and labour built from wage inflation less productivity.
- A downside block, switched on by the model's scenario cell (Financial model input F12), with its story.
- The segment sheet feeds the main model through a few lines: revenue growth %, each cost as a % of revenue.
- A "Projection Explanations" tab with a sentence for every assumption.
- Most companies can be simpler: growth % and margin %, with volume × price only where volumes are reported.

**What the review should catch in these two models** (the test cases):
- SM Energy: DJ Basin oil production has no projections after 2026, so its revenue drops to zero.
- SM Energy: gas and NGL production and prices are not projected in any basin after 2026, so 2027+ revenue
  only counts oil (South Texas revenue falls 50% in 2027 for that reason alone).
- SM Energy: the basin tabs project falling production, but the combined tab grows production 4-5% a year
  regardless; the two do not agree.
- SM Energy: combined oil revenue multiplies production by the NYMEX price, not the realized price, although the
  label says realized.
- SM Energy: "Actual NGL Price ... ($/MMbtu)" labels a natural gas row; 9-month figures scaled by 4/3 are not
  labelled as annualized; each basin averages its realized-price ratio over a different set of years.
- XPO: the Projection Explanations tab still says each segment grows at its 2021-2025 average, but the
  segments are now built from shipments, weight and price; the dividends line shows #REF!; 2024 North American
  LTL revenue rebuilds to $4,900mm against $4,899mm in the 10-K.

---

## 1. The opening question (step a, done)

**"Which function do you want to use?"** at the top of the page:

| Choice | What it shows |
|---|---|
| Interpret the results for the bond | Everything built so far (unchanged) |
| Analyze and improve the model | Upload the team's model; the app lists what to change, with reasons |

## 2. Checks on the model itself (step b, built)

Upload the team's model (.xlsx). No documents needed. The app reads every tab (values and formulas) and lists
suggestions, grouped, each with the tab, the cell, the row's name, what is wrong and what to change:
- **Errors:** cells showing #REF!, #DIV/0!, #VALUE!, #NAME? (not the deliberate #N/A used for chart gaps).
- **Projections that stop or fall to zero:** a row that has actual years but stops being projected part-way, or
  a revenue or total line that drops to zero or by more than half in one projected year.
- **Rows that do not link up:** a row whose actual years add up other tabs (e.g. the basin tabs) but whose
  projections are typed-in growth rates instead, so the two can disagree.
- **Projections out of line with history:** a growth rate, margin or "% of revenue" that jumps well outside
  its own 5-year range.
- **Things to label:** hard-coded multipliers inside formulas (e.g. ×4/3 to annualize 9 months), and averages
  of the same ratio taken over different years in different tabs.

Shown in the app only, with hover descriptions. The model is never changed.

## 3. Compare the model with the 10-Ks (step c, built)

Upload the 10-Ks (the latest and the one from two years earlier give 5 years). The 10-Q, earnings call and
investor presentation are used in step d.
- Each 10-K is read once through your AI chat (free) and saved (`segment_cache/`): the app sends only the
  segment pages (about 10 pages, 7-9k tokens) with instructions. The AI lists every number reported by segment
  (revenue, revenue splits, costs, segment profit, D&A, operating measures), each with its page and quote.
- Checks on the reading: every quote is on its page and every number is in its quote (otherwise the line is
  left out and listed); segments add up to total revenue; a revenue split adds up to its segment; where two
  10-Ks give the same year the newer one is used and any restatement is noted.
- The model's rows are matched to the 10-K lines by their numbers, not their names, in whatever units the model
  uses ($000s, $ millions). Ratios and rows of years are never matched.
- Groups: **actual years that differ** (with the reason when it is rounding, or a total that leaves out
  Corporate); **in the 10-K but not in the model** (optional; tiny lines and lopsided splits left out);
  **rows built from several 10-K lines** (sums, or revenue less costs, that check out); **rows that match**;
  **notes on the 10-K numbers**.
- Hover over a row for the 10-K's page and quote; a table of the 10-K numbers by segment has the quote behind
  every number.
- XPO sample: 2025 and 2023 10-Ks (`fixtures/segments/`). Found: total LTL revenue 2024 typed 4,900,000 vs
  $4,899m; adjusted EBITDA 2024-25 about $80m below the 10-K; total fuel/opex 2023 leaves out Corporate ($6m);
  two totals off by rounding; segment adjusted EBITDA and D&A not used.

## 4. Review of the assumptions (step d)

Read through your AI chat, with the model, the filings, the transcript and the presentation:
- explanations that no longer match the formulas, and labels or units that do not match the row;
- assumptions against management's guidance and against history;
- **split or keep together:** split a segment out only if it is a big share of revenue (about 15-20% or more)
  or has very different margins or risk; otherwise keep it together. As students, most of the model should
  stay consolidated, and the review leans that way.

## 5. Ask a question (step e)

An "Ask a question" box: the app bundles the question with the model and the filings into one file to paste
into your AI chat (free). The answer comes back with pages and quotes. A chat built into the app would need a
paid API key, so not now.

## Tests

- Each check in step b on a small made-up workbook, and on the two example models (the cases in section 0).
- Filing history adds up to total revenue; the shared year matches across two 10-Ks; every quote is found.
- The opening question shows only the chosen side.

## Later (not in this milestone)

- Building projections or changing the model for the team (drivers per industry, up to 12 questions with a
  skip option, light blue inputs, downside from a real downturn year). Kept from the first plan in case it is
  wanted later.
- A chat built into the app (needs a paid API key). Consensus estimates (need Bloomberg).

## Decisions (2026-12-10)

1. The opening question reads "Which function do you want to use?".
2. The second function analyzes and suggests; it does not change the model or build sheets.
3. Two 10-Ks for 5 years of history; the latest earnings call and presentation.
4. Hover descriptions in the app only; no notes in any Excel file.
5. The free paste route for reading documents and for questions.
