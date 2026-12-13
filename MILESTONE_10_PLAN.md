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

## Addendum (2026-12-12): projections the CREDIT way, a cost build tab, links — PROPOSED, waiting for approval

User feedback: "we use days receivable for accounts receivable and days payable for accounts payable. Same with
inventory... do a more in depth dive into the XPO and SM Energy models to figure out how we typically project line
items, what schedules we use... add an additional tab that breaks down the costs... hyper links for the revenue and
cost build outs... a simple projection vs. a more accurate projection and recommend which one... When hovering over
the recommended projection, explain why." Also: remove the whole "What to split out" section (done).

### What CREDIT's models do (read from the formulas of the XPO model, the SM Energy / Civitas model and the 2026
### Underwriting CREDIT template)

Income statement
- Revenue: growth % fed by a segment build. XPO: shipments/day x weight x working days x price per cwt + fuel
  surcharge (diesel regression); Europe by country x FX. SM: production x realized price by product (oil, gas, NGL),
  realized = futures curve x realized-to-NYMEX margin (average), production growth % input. Best/weak cases +/- a step.
- Cost of sales: template and SM: through gross margin % (cost = revenue x margin - revenue). XPO: each line as % of
  revenue, fed by a segment cost build (purchased transportation % of segment revenue; LTL fuel = fuel cost per cwt
  x diesel price x cwt; non-fuel % of revenue; LTL salaries = last year x (1 + wage inflation) x staffed-shipments
  growth x (1 - productivity); Europe costs % of revenue; corporate flat $).
- SG&A, R&D: % of revenue (scenario rows).
- D&A: PP&E schedule. Depreciation = % of capex (template, SM) or % of beginning PP&E (XPO); other D&A (intangibles)
  = % of revenue; capex = % of revenue.
- Special items: % of revenue (XPO 0.5%). SM exploration, impairment, derivative gain: 3-year average x 1.03.
- Interest expense: debt schedule (average balance x rate; revolver at SOFR + spread). Interest income: average cash
  x rate.
- Other income / expense: held flat (template) or held at the history average / zero (XPO, SM).
- Taxes: effective rate x pretax profit, rate = 5-year average (XPO) or set (SM).
- Stock-based comp and EBITDA add-backs: grow with revenue.

Balance sheet
- Cash: from the cash flow statement; revolver is the plug above a minimum cash balance.
- Accounts receivable: days sales outstanding (DSO, average of past years) x revenue / 365.
- Inventory: days inventory outstanding (DIO) x cost of sales / 365.
- Accounts payable: days payable outstanding (DPO) x cost of sales / 365.
- Other current assets, accrued & other current liabilities, deferred revenue, other non-current assets and
  liabilities: grow with revenue (XPO holds other non-current assets flat).
- PP&E: schedule (beginning + capex - depreciation).
- Goodwill & intangibles, other comprehensive income: held flat.
- Operating lease asset and liabilities: grow at a set rate (XPO) / flat.
- Deferred tax assets and liabilities: % of revenue (stepped).
- Current portion and long-term debt: debt schedule (repay last year's current portion; issuance/retirement as % of
  beginning debt; current portion as % of total debt).
- Common stock / APIC: last year + stock comp - buybacks. Treasury stock: buybacks as % of net income.
- Retained earnings: schedule (last year + net income - dividends at a payout ratio).

### d1. "How to project each line", from those models (BUILT 2026-12-12: engine/projection_ways.py)
- Every line gets a **Simple** way and a **More accurate** way, and one is **Recommended** (highlighted); hovering
  over the recommended one says why (what CREDIT's models do and when the simple way is good enough). Examples:
  receivables: simple = grow with revenue, accurate = days receivable (DSO) -> recommended accurate; inventory and
  payables: days of cost of sales (DIO, DPO); D&A: % of revenue vs PP&E schedule -> schedule; revenue: growth % vs
  the Revenue build tab -> build; cost of sales lines: % of revenue vs the Cost build tab; SG&A: % of revenue
  (simple, recommended unless it is mostly labour); goodwill: hold flat (one way only).
- A column "Your model" reads the projected formula of each line in the uploaded model and says what it does
  (days, % of revenue, grows with revenue, flat, schedule, hard-coded), with a tick when it matches the recommended
  way.
- The engine table replaces statements.METHODS; the keep/combine layout's projection column uses the recommended way.

### d2. Cost build tab (BUILT 2026-12-12: engine/cost_build.py)
- Tabs: "Check the model against the 10-Ks", "Revenue build" (today's "Segment analysis"), "Cost build".
- For each segment, each cost line the 10-K reports for that segment (XPO: salaries, purchased transportation, fuel
  & supplies, operating taxes, insurance, gains on sales, pension, other), projected like the XPO model: salaries =
  wage inflation x volume (from the revenue build) less productivity when there is a volume, otherwise % of segment
  revenue; other lines % of segment revenue (3-year average); gains, pension and other held at zero or flat;
  corporate flat. Segment profit (adjusted EBITDA / operating ratio) and totals mapped to the model's income
  statement lines. Management's margin / operating-ratio guidance aims the starting projections like revenue
  guidance does. Editable inputs, reset, chart, hovers with the 10-K page and quote.

### d3. Links (BUILT 2026-12-12: links in How to project each line and in captions open the tab by a click on it, no reload)
- In the check tab, the Revenue line and the cost lines of "How to project each line" (and the keep/combine table)
  link to the Revenue build and Cost build tabs (a link that opens the tab; tabs only run when open, which also
  makes the page quicker).

### e. Excel download (unchanged): revenue and cost builds with live formulas, light-blue inputs, no notes.

## Addendum 2 (2026-12-12): downside, reasons by year, simple versions, tabs split (f-i BUILT 2026-12-12)

What the XPO model does for a downside ('Segment analysis' rows 111-124): "freight recession 2027-29, harsher than
2023; recovery 2030". Shipments/day growth 4%, -3%, -5%, -1.5%, then 2%; weight per shipment falls; underlying price
increase slows (3.25%, 2%, 0.5%, 2%, then 4%); Europe countries -1.5% to -3% in the trough; "fixed-cost deleverage"
add-on of 0.5 / 1.0 / 0.75 / 0.25 points of revenue on LTL non-fuel costs and on Europe costs; "labor flex": only 50%
of a shipment decline is cut from staffing; capex cut to maintenance. The first projected year stays near the base.

### f. Tabs split and renamed
- Tabs: "Model Check and Consolidations" | "Projections" | "Revenue build" | "Cost build".
- Model Check and Consolidations: errors in the model, Against the 10-Ks, the income statement and balance sheet
  (keep separate or combine).
- Projections: How to project each line (income statement, balance sheet) and "Checks Against Management's
  Guidance" (was "More checks" / "Against management's guidance").

### g. "Why these numbers" by year
- Under each segment in both build tabs, a drop-down that explains every input year by year; years with the same
  reason are grouped: "2026: raised 1.2 points to meet management's 6-8% revenue CAGR (presentation p.5, quote).
  2027-2030: its 2021-2025 average growth in the 10-Ks, 1.0% a year." The hovers stay.
- Engine: each input keeps a reason per year instead of one sentence.

### h. Downside switch (one switch for both build tabs, so revenue and costs are the same case)
- Revenue: year 1 = base; years 2-4 = a recession like the XPO model's: each volume falls at its worst year in the
  10-K history in year 2, 1.5x that in year 3 (the trough, harsher than anything in the 10-Ks, as the XPO model
  assumes "harsher than 2023"), half of it in year 4; price grows at its slowest year in the 10-Ks, half that in the
  trough; year 5 back to the base growth. Pieces grown by rate (e.g. countries): their worst year, the same way.
  Management's guidance is not used in the downside.
- Costs: productivity gain zero (management's targets are not assumed in a downturn); labor flex: only half of a
  volume decline is cut from salaries (XPO's 50%); a "fixed-cost deleverage" row adds 0.5 / 1.0 / 0.75 / 0.25 points
  of revenue in years 2-5 (XPO's steps); the other lines as in the base. Corporate flat.
- Every downside input is editable, with its own reset, its own hovers and its own "Why these numbers" drop-down.
- With the downside on, the All segments tables add the base case's revenue and EBITDA for comparison.

### i. Simple version switch (one per build tab)
- Revenue build, simple: each segment's revenue grows at one rate (its 10-K average, aimed at management's guidance)
  instead of volume x price.
- Cost build, simple: every cost line a share of the segment's revenue (salaries too), corporate flat; guidance
  moves the biggest cost's share.
- Works with the downside too (simple downside: growth at the worst year in the 10-Ks, etc.).

Then d3 (links from the Projections tab to the build tabs) and e (Excel download: the version and case shown).
User's changes on approval: simple revenue keeps volume x price with fewer inputs (one volume per segment, e.g.
pounds per day; one growth rate for a segment built from pieces with no volumes); simple costs fold the small lines
(under 3% of revenue in every year) into "Other costs (smaller items)", corporate one line.

## Addendum 3 (2026-12-12): queued after d3 (links) and e (Excel export). APPROVED 2026-12-12

j. Refinancing rate (Refinancing section). Today: low = latest secured loan rate, high = today's coupon,
   estimate = low + 40bp; a Bloomberg yield to worst replaces it. New, in this order of preference:
   1. Bloomberg yield to worst on the company's own bond, if typed in (stays, the most exact).
   2. The company's own spread on today's rates: for each fixed-rate bond, spread = coupon - Treasury yield on the
      day it was issued for the same term (US Treasury daily curve, FRED DGS5/DGS7/DGS10, free, no key); average
      weighted by principal; new rate = today's Treasury for the new bond's term + that spread.
   3. Check: the market yield for the company's rating today (ICE BofA BB / B US High Yield effective yield, FRED).
   Shown as one table (rate, how it was built, source and date); the analyst can type any rate and all
   numbers follow. If the internet is not reachable: the last saved rates, with their date.
k. Clear section boundaries: every analysis in its own box with a bigger, numbered title band; one look in all tabs.
l. Wording pass over the whole app: remove repeated sentences (e.g. "Hover over a line's name..." on every segment
   becomes one line at the top), shorten intros and captions, keep one explanation per idea.
m. Any company: run every function end to end on two other companies with different businesses (Cabot, CBT, a
   CREDIT model exists; SM Energy, oil and gas, different units), with their 10-Ks and guidance from SEC EDGAR.
   List what breaks or reads wrongly, fix it in a general way (no company names in the code), add tests.

### e. Excel download: BUILT 2026-12-12
- engine/build_excel.py: one sheet per segment (its revenue build, then its cost build), a Summary sheet (revenue by
  segment, other, total and growth; adjusted EBITDA by segment, total and margin). Projected years are live formulas;
  growing inputs get a light-blue growth-rate row under them; other inputs are light-blue numbers; actual years are
  the 10-K's numbers. A "Workings" block holds the volume and staffed volume behind salaries. No notes or sources.
- Each build row carries `f` (how its projected years are worked out), set in segment_build.compute and
  cost_build.compute, so the file follows the app's own arithmetic.
- Buttons: Revenue build tab (revenue build only) and Cost build tab (both builds); the case, version and changes
  shown on the tab.
- Checked: in base, downside, simple base and simple downside, every number in the file matches the app; Excel opens
  the file and recalculates all formulas with no errors. tests/test_build_excel.py (+ tests/xl_eval.py).
- Held numbers sit inside formulas (other adjustments share, D&A share of revenue), as the app holds them.

### Addendum 3 j, k, l: BUILT (Dec 12, 2026)

**j. Refinancing rate.** New `engine/rates.py`: the US Treasury daily par yield curve (home.treasury.gov, one CSV per
year, free, no key) and the ICE BofA rating index yields (FRED: BB `BAMLH0A1HYBBEY`, B `BAMLH0A2HYBEY`, CCC, BBB),
saved in `data/rates_cache.json` with the day fetched and used from there when offline (tests: `CREDIT_OFFLINE_RATES`).
FRED's download did not answer from this computer (timed out), so the rating row says "Not reachable" here until it can
be fetched; the Treasury site works. Debt instruments gained an optional **issue date** (with its own source): the
2031 notes are dated May 24, 2023 (indenture p.1, "Dated as of May 24, 2023"); the debt table has an **Issued**
column. `refinancing.rate_options` gives, best first: Bloomberg YTW (if typed) → the company's own spread (each
fixed bond's coupon − the Treasury for its term on its issue day, averaged by amount, preferring bonds that rank like
the maturing debt) on today's Treasury for the new bond's term (the maturing debt's original term, else 7 years) →
the rating index yield (also a check) → the old term loan + 40bp. One table in the Refinancing section (rate, how it is
built in short, source and date; full working on hover) and a "your own rate" box; the chosen rate flows into every
number (`Options.refi_rate`). XPO today: 7-year Treasury 4.80% + 338bp = 8.18% (our unsecured bond's spread applied to
the secured 2028 notes, flagged in the hover; typing the 2028 notes' issue date would use their own spread).

**k. Section boxes.** Every section in every tab is in its own bordered box under a maroon title band numbered from 1
in each tab (CSS on the tab panels' subheadings; the covenant category boxes keep plain headings). `run_section`
draws the box.

**l. Wording.** One "Hover over a ▸ or a number…" line in the results legend instead of one per section; the build
tabs say it once in the intro, not under each segment; the 10-K comparison says it once; shorter intros for the
revenue and cost builds, debt capacity, Z-score, covenants and defaults; one shared "no guidance yet" line; shorter
old-reading warning.

**j, revised at the user's request (Dec 12, 2026).** Issue dates added for the 2028 secured notes (May 24, 2023) and
the 2032 notes (Dec 13, 2023), both from the Term Loan A agreement p.7. With them the spread-at-issue method gave
7.23% (2023 spread 250bp on today's 4.73% 5-year Treasury), far above the user's ~5.5%, because spreads at issue date
from 2023. New order: **Bloomberg YTW → newest secured loan rate + 40bp** (XPO: Term Loan B 5.19% → 5.59%); the
rating index yield and the spread at issue are shown as **checks only** (never chosen). **FRED key:** FRED's keyless
CSV does not answer from this network, its API does; `rates.fred_key()` reads `FRED_API_KEY` from the environment,
then the Streamlit secrets (live app), then `.env`, and uses the official API when one is set (free key from
fred.stlouisfed.org, which the user requests).
