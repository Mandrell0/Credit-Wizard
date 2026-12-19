# Milestone 12: Projection building (questionnaire)

Status: PLAN, waiting for approval (2026-12-19).

## Goal
A new tab in the "Improve the model" function, **Projection building**, placed right before **Full model export**.
Every projected (discretionary) number in the app gets at least one question for the Base case and its own questions
for the Downside case. Each answer sets the starting numbers in:
- the Revenue build and Cost build tabs (and their Excel downloads),
- the Projections tab ("How to project each line", "Checks Against Management's Guidance"),
- the Full model export (company-fitted model), with each answer and its reason on Projection Explanations.

It is meant to be hard: a user should research before answering. "Up to the AI" is there for anyone who skips.

## User's decisions (2026-12-19)
1. (Changed by decision 5.) "Up to the AI" = the app's rule right away (management's guidance when the documents give it, else the history),
   plus an optional free paste route: one file of every skipped question goes to the user's AI chat, and the reply
   comes back with reasons and sources (page + quote), checked by the app like every other reading.
2. Hand edits in the build tabs still work and win over the answer; they are marked "changed by hand" on
   Projection Explanations.
3. The Downside case is built from the recession answers (start year, depth, length, recovery). Today's fixed
   XPO-style pattern (years 2-4: 75% / 125% / 40% of the worst 10-K year) becomes the "Up to the AI" answer.
4. The questionnaire needs the 10-K readings first (no consolidated-only fallback): without them the tab says what to
   read and asks nothing.

## User's additions (2026-12-19, second round)
5. **Everything inside the app, no paste step for the questionnaire.** "Up to the AI" is answered by the app's own
   rules (labelled "Let Credit Wizard decide": guidance, else history, else the industry pattern), with the reason
   shown. The optional AI-chat paste step (old step e) is dropped. (The guidance readings the app already makes
   through the AI chat are reused, not redone.)
6. **"Other" = the user's stance in their own words**, e.g. "buybacks go above guidance by about $200mm a year" or
   "LTL price slows to inflation after 2027". The app reads it in-app (no AI): the numbers, %, $, years, and words of
   direction and size ("more than guidance", "slightly", "a lot", "flat", "back to 2023 levels"), then picks a
   realistic number for that stance: a number typed is used as given (with a warning if it's outside anything in the
   company's or its peers' history); a direction alone lands inside a realistic band (e.g. "more buybacks than
   guidance" = above guidance, up to the company's best year of buybacks and what free cash flow after debt payments
   allows). It shows "How Credit Wizard read this: ... = $X a year" so the user can confirm or adjust before saving.
   If it can't read the text, it says so and asks for a number.
7. **Every projected line item gets its own question**, down to the drivers: every input in the Revenue build
   (each segment's volume, price, weight per shipment, shipments per day, working days, fuel surcharge, ...), every
   line in the Cost build, and every input of the Full model export (each balance sheet and cash item). A test fails
   if any projected input has no question.
8. **Company-specific, for any company**: the questions and options come from the company's own lines, its industry
   (the industry KPIs already in engine/peers.py OPERATING_KPIS, FRED demand series, EIA for oil and gas) and its
   **recent events**, found in-app:
   - the 8-Ks of the last 18 months from SEC (item 2.01 acquisition or sale, 1.01 material agreement, 2.03 new debt,
     2.05 restructuring), and the five-year look back when it has been done,
   - sentences in the earnings call, investor presentation and 10-Q that name an acquisition, sale, spin-off,
     closure, new contract, restructuring or buyback plan (shown with page and quote),
   - management's guidance readings the app already has.
   Each event gets its own questions, e.g. "XPO plans to sell its European business: will it close, in which year,
   for how much, and what happens to the money (pay down debt / buybacks / keep cash)?" or "How much revenue will
   the acquired company add, from which year, at what margin?" The event's revenue, costs and debt then leave or join
   the projections from the year chosen.

## The tab
- Short explanation: what the questionnaire does and where the answers go.
- **What to know before you start**: a reading list made for the company (the latest 10-K MD&A and segment note, the
  last two earnings calls, the investor presentation, the credit agreement's covenants, the FRED demand series for
  its industry, the Fed's projections, peers' calls). Taken from the Full model export's reading list.
- **"N questions for XPO: X Base, Y Downside"**, with counts by section and a progress bar (answered / skipped / left).
- **Start / continue** button opens a dialog (Streamlit `st.dialog`), one section at a time, with Back / Next /
  Save and close. Answers save as they go and come back with Saved companies.
- After the dialog: a summary table (question, answer, number used, where it goes, source) with an edit button.

## Every question has
- The question, plus **"What to research"** (where to look) and the history (last 5 years) next to it.
- Options, as many as fit:
  - **Management's guidance** (when found: the number plus page and quote, e.g. XPO pres. p.12 capex 8-12% of revenue),
  - **ranges** around guidance or history (e.g. low end / middle / high end of guidance; below / at / above history;
    the industry's FRED demand trend),
  - **the history** (3-year median, 5-year average, last year),
  - **Let Credit Wizard decide** (decision 5),
  - **Other**: the user's stance in their own words (decision 6); the reading and the reason go on Projection
    Explanations.
- A per-year option where it matters (e.g. "4% in 2027, then 3%").

## The questions (generated from the company's own lines; XPO shown)

### A. The economy, until the bond matures (Base and Downside)
- Do you expect a recession before the bond matures (2031)? No / mild / typical / severe (2008-like) / AI / Other.
- Which year would it start? How long would it last? How fast is the recovery (quick / slow / never fully)?
- Interest rates: the Fed's projections (FRED SEP medians), higher for longer, faster cuts, Other.
- Wage inflation: the CES average-hourly-earnings trend, higher, lower, Other.
- Fuel and commodity prices (diesel, oil, gas from EIA STEO when relevant).

### B. Revenue, per segment (e.g. LTL, European Transportation)
- Volume growth per year (shipments/day, tonnage): guidance / history / the industry's FRED demand trend / ranges.
- Price growth (yield per cwt ex fuel): guidance / history / inflation plus or minus / ranges.
- Fuel surcharge: follows the diesel path / held flat / Other.
- Market share: gaining / holding / losing, and why.
- New capacity, closures, sale or spin of the segment.
- Downside, per segment: how far does volume fall at the bottom? Does price hold, slow or fall? How many years to get
  back to the old level?

### C. Costs, per segment and corporate
- Salaries and wages: wage inflation (from A) and productivity gains (guidance OR targets, history).
- Each other cost line (purchased transportation, fuel, rent, other): % of revenue held, moving with management's
  margin target, or a range.
- Corporate costs, one-off and restructuring costs, gains on sales of property.
- Downside: how much of a volume fall gets cut from staffing (today's 50%)? How much fixed cost can't be cut?
  Does productivity stop?

### D. Cash, balance sheet and capital
- Capex: % of revenue (guidance 8-12%), growth vs. maintenance, Downside cut (how much, how fast).
- D&A: follows capex and PP&E (schedule) or % of revenue.
- Working capital: days receivable, payable, inventory (held, improving, worsening; Downside stretch).
- Tax rate, stock-based compensation, pension contributions, leases.
- Buybacks: amount per year (remaining authorization, management's words), stop in a Downside?
- Dividends, acquisitions, asset sales.
- Debt: target leverage, paying down vs. refinancing each maturity, refinancing rate (from the app's rate options),
  revolver use in a Downside.

## How answers become numbers
A new engine module, `engine/questionnaire.py`:
- `questions(analysis, costs, fitted, guides, history)` builds the list from the company's actual inputs, so every
  input in segment_build / cost_build / model_fit is covered by at least one question (a test checks this).
- Each question maps to the inputs it sets (`Input.key` in the builds, the input name in model_fit) and turns the
  chosen option into numbers per year. The reason (option label + source) goes into `Input.reasons` and onto
  Projection Explanations.
- Downside: the recession answers give the year-by-year path that replaces `segment_build.RECESSION`,
  `PRICE_RECESSION`, `cost_build.LABOR_FLEX` and `DELEVERAGE` when answered.
- Order: hand edits > answers > the app's own rule (today's behavior when nothing is answered).
- `read_stance(text, question)`: the in-app reading of an "Other" answer (decision 6), with tests on many phrasings.
- `events(docs, filings, guides, lookback)`: recent events and their questions (decision 8).

## Steps
a. engine/questionnaire.py: question bank for every input, option ranges by industry, answer -> numbers; tests incl.
   "every projected input has a question".
b. "Other" stance reader and the realistic-number bands.
c. Recent events (8-Ks, document sentences, guidance) and their questions; event effects on revenue, costs, debt.
d. The tab: explanation, reading list, counts, dialog, summary table; answers saved with Saved companies.
e. Answers feed the Revenue build, Cost build and Projections tabs (Base and Downside), and their Excel downloads.
f. Answers feed the Full model export (inputs + Projection Explanations).
g. Full test suite, then run-throughs on XPO, SM Energy and Cabot (different industries), XPO side by side with the
   user's XPO model.
