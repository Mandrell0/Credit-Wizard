# Milestone 10 plan: check the model against the 10-Ks, and build the segment analysis

**Status:** APPROVED 2026-12-12 with these answers: the older checks (guidance verdicts, the model by itself) stay
below the new section; the app's starting projections come from history plus management's guidance; the income
statement and balance sheet are read through the same AI paste as the segment numbers. Steps a and b built
(see below). Asked for on 2026-12-12: "have the page instead just go through
the 10-Ks and compare it to the model. Analyze the income statement and balance sheet and say what line items
should and shouldn't be consolidated... Then create a separate tab with the segment analysis... with your own
projections, but allow the user to change the projections. Make it look nice and have an option to export it into
Excel. Do the same for costs."

This changes Milestone 9's decision that the app never builds projections: the new segment tab builds them. The
team's own model is still never changed; the segment analysis is a separate sheet the team can download.

The "Analyze and improve the model" function gets two tabs:

| Tab | What it does |
|---|---|
| **Check the model** | The model against the 10-Ks, then a new section on the income statement and balance sheet: which lines to keep separate and which to combine |
| **Segment analysis** | Revenue by segment built from volume x price where the 10-K gives volumes and prices, costs by segment, five actual years and five projected years; every projection can be changed; download as Excel |

---

## 1. Check the model (tab 1)

1. **Against the 10-Ks:** the comparison already built (actual years that differ, rows that match, rows built from
   several lines, reported lines not used).
2. **New: income statement and balance sheet, combine or keep separate.** For every line in the 10-K's income
   statement and balance sheet, and every row of the team's model (the XPO model's "Financial model input" tab is
   the template), one call:
   - **Keep separate:** big lines (about 5% of revenue or of total assets and up), lines that move differently from
     revenue, and anything a lender needs to see on its own whatever its size: every kind of debt, leases, cash,
     interest, D&A, one-off items.
   - **Combine:** small lines that follow revenue or each other (e.g. operating taxes and insurance into the
     salaries line, as the XPO model does; transaction and restructuring costs into one "special items" line;
     goodwill with intangibles).
   - Each call says what the model does now ("already combined, fine", "split it out", "could be combined"), with
     the 10-K page and quote behind every number.
   - Reading: the 10-K is read once through your AI chat as now. The file sent to the AI grows to include the
     income statement and balance sheet pages, so it is still one paste per 10-K.
3. The guidance checks (step d) and the checks on the model by itself (step b) stay below, unless you prefer the
   tab to show only the 10-K comparison (question 1 below).

## 2. Segment analysis (tab 2)

Built from the 10-Ks (five actual years) and shown as a clean table per segment, years across the top, inputs in
light blue, like your XPO "Segment analysis" tab.

**Revenue**
- **Volume x price where the 10-K reports them**, found automatically by checking which reported measures multiply
  out to the segment's revenue:
  - XPO North American LTL: shipments per day x weight per shipment x working days = hundredweight shipped, x
    revenue per hundredweight, plus fuel surcharge (as % of revenue excluding fuel).
  - SM Energy: production x realized price, per basin and product (oil, gas, NGLs).
- **Growth % where it does not** (e.g. XPO Europe by country: France, UK, rest of Europe, each with its own
  growth rate).

**Costs** (the same for each segment)
- Each cost line the 10-K gives by segment, as a % of that segment's revenue; costs that are too small to matter
  are combined, following the calls in tab 1.
- Labour can be built as wage inflation less productivity, as in your XPO model.
- Segment EBITDA and margin, Corporate, and the company total, tied back to the 10-K's actual years.

**The app's own projections** (the starting point; every one can be changed)
- Volumes: the average growth of the last five years, moved towards management's guidance where it gives one.
- Prices: the last five years' average increase.
- Cost ratios: the last three years' average % of revenue.
- Where management gives a target (e.g. XPO's LTL revenue growth of 6-8% a year to 2027), the starting projection
  falls inside it, and the table says so.
- Each projection has a short reason on hover (in the app only).

**Changing the projections:** the input rows are editable in the app (type a new growth rate or ratio and
everything below recalculates), with a "Reset to the app's projections" button.

**Download as Excel:** one tab per segment plus a summary tab, built with live formulas (change an input in
Excel and the sheet recalculates), inputs in light blue, actual years in black. **No notes or explanations in the
Excel file**: they stay in the app, as decided on 2026-12-10.

**Charts:** revenue by segment (stacked bars) and segment margins (lines), for the actual and projected years.

## Steps (each checked with you before the next)

a. **(built)** Two tabs ("Check the model against the 10-Ks", "Segment analysis"); tab 1 keeps the 10-K comparison;
   the 10-K reading (PROMPT_VERSION 2) also reads the income statement and balance sheet pages (found by their
   titles), each line with a role (revenue, debt, one-off...). XPO 2025 and 2023 samples: 49 and 51 lines, every
   number checked against its page and quote.
b. **(built)** The combine-or-keep-separate section (engine/statements.py). Model rows are matched to one 10-K line,
   or to the sum of several lines of one part of a statement (e.g. all the one-offs).
   Changed after your feedback (2026-12-12): the section is laid out as the statement the model should have. Lines
   kept on their own are light green; lines to combine are indented under the line they go into, which shows
   their total (or a new line such as "Special items" or "Goodwill and intangible assets"); lines to leave out are
   grey. A separate box per statement says how to project each line in simple terms: segment build, grow with
   revenue, grow with COGS (or costs), straight line, separate schedule, zero it out, roll forward, % of pre-tax
   profit, from the cash flow. "Other ..." lines the model has are the catch-all lines and stay. XPO: 28 of 29
   lines already set up the suggested way; 1 optional: paid-in capital and other comprehensive loss could be one
   equity line.
   Also after your feedback: "Against the 10-Ks" now lists only what to fix (actual years that differ, apart from
   rounding) and questions (10-K lines the model does not use); matches and correct sums are counted in one line.
   The older checks sit below under "More checks". Fixed on the way: "ratio" inside "integration" had hidden the
   model's special-items row from the comparison.
c. **(built)** Segment analysis: revenue (engine/segment_build.py). Volume x price is found by looking for the
   volume and price whose product, times a steady factor, gives the reported revenue (or revenue less a fuel
   surcharge) every year; a volume that is itself a product (shipments per day x weight per shipment = pounds per
   day) is shown as its two parts. XPO LTL: shipments/day x weight/shipment x working days (worked out, about 246)
   x revenue per cwt, plus fuel surcharge as a share. SM Energy style: each product's production x realized price
   (tested with a made-up basin). Other segments grow by piece (XPO Europe by country). Starting projections: growth
   inputs at their 5-year average, worked-out factors at their average, fuel share at the last year; management's
   revenue guidance moves the count (shipments, barrels) in the guided years to the nearest end of the range (XPO
   LTL 2021-2027 CAGR 6% = low end of 6-8%), later years back to history. Each segment has an editable inputs table
   (projected years) and a reset button; changed cells are marked. The tab works with only the 10-Ks (no model).
d. Segment costs, EBITDA, totals and charts.
e. Excel download with formulas.

## Tests

- Every income statement and balance sheet number is in its quote; the statements add up (gross profit, total
  assets = liabilities + equity).
- The combine-or-separate calls on the XPO model (e.g. debt and leases kept separate; operating taxes and insurance
  combined).
- Volume x price is found for XPO LTL and SM Energy and reproduces the reported revenue in the actual years.
- Editing an input recalculates the table; the Excel file's formulas give the same numbers as the app.
