# Milestone 16: Format 2, any company, interpret everything, and a clean standard tick

What you asked for:
- the same standard-approach changes in Format 2;
- the "My own format" option removed;
- everything working for companies other than XPO;
- every commentary bullet interpreted;
- nothing ticked when the Standard credit approach is on, its contents shown as bullets, and a pop-up warning.

## A. Standard credit approach on the Slides tab
1. Ticking **Standard credit approach** leaves every row below it **unticked**: no slide ticks and no "Notes" ticks.
   Today it ticks the standard rows and every Notes box. The standard slides are added by the tick itself, with
   their commentary always on, so they no longer need rows.
2. Under the tick, a bullet list of exactly what it adds from Credit Wizard, one bullet per slide, each with a
   short "what it shows":
   - Title slide;
   - Fair price and bond terms (goes into the Executive Summary);
   - EBITDA: issuer vs. yours;
   - Segment Analysis (one segment each side);
   - Free Cash Flow: Base and Downside;
   - Covenants: key findings;
   - Covenant tests and headroom;
   - Debt Maturities and Liquidity;
   - Debt Capacity and Recovery;
   - Altman Z-Score and Loan to Value (folded into Expected Loss + Altman Z);
   - Revenue build and Cost build (appendix).

   A slide the results can't make yet (for example no 10-Ks, so no segment slide) is shown greyed out with what it
   needs.
3. A pop-up when the tick is switched on: **"Do not check any additional boxes if you only want the standard
   credit approach."** The same line also stays as a warning under the tick while it is on.
4. Anything you tick below is added on top, as now.

## B. Remove "My own format"
- The format choice becomes Format 1 (XPO deck) or Format 2 (SM Energy deck), for both "Only the Credit Wizard
  slides" and "The full presentation".
- The upload box, its help text and the step-2 wording go.
- The code that reads an uploaded template stays unused for now. Its tests go with the option.

## C. Format 2 gets the same standard deck
The order, using Format 2's own slides:
- Pro Forma Capitalization Table, then Debt Maturities and Liquidity (Format 2's "Debt Maturity Schedule" slide moves
  up here), then Debt Capacity and Recovery.
- Financial Model, Weak Case, then Free Cash Flow: Base and Downside, then Covenants: key findings (in place of "Key
  Covenants", which moves here), then Covenant tests and headroom.
- Segment Analysis (two halves) replaces the three Segmented Revenue Outlook slides. The Revenue and Cost build go
  after the Appendix divider. Format 2 has no Segment Build appendix of its own.
- Expected Loss & Yield keeps Altman Z and LTV. There is no separate slide.
- The Executive Summary gets the call, fair value and YTW, as in Format 1.
- Charts get the off-white line, legend below, y-axis and year range (they share Format 1's code; I'll check them on
  Format 2's colours).
- Format 2 has no Mispricing slide, so nothing changes there.
- Peer box "Please use the CREDIT format" on Comparable Company Analysis.

## D. Other companies
- I'll make the full standard deck, in both formats, for a second company (a non-trucking company pulled from SEC,
  so it has different segments, covenants and debt).
- I'll look for anything that only works for XPO:
  - fixed names;
  - "LTL";
  - two-segment assumptions;
  - one-segment companies (then the Segment Analysis uses one side for the segment and the other for its cost and
    margin build);
  - missing fair value, bank debt or payout limits.
- Every bullet must still read right when a number is missing: it drops the bullet rather than showing a blank.
- Tests for a second company.

## E. Interpret every commentary bullet
Every Credit Wizard bullet (engine/commentary.py, deck_standard, interpret, the segment slide, the pre-made peer /
financial slides) is rewritten to say, after the number:
- is it **good or bad for us as bondholders**;
- **why** (the risk behind it);
- what it does to **leverage, coverage or recovery**;
- how it **fits the story** (the BUY/HOLD/SELL call and storyline picked on the Slides tab, when picked).

Slide by slide:
- EBITDA: are the issuer's add-backs credible, and what our lower EBITDA does to leverage and the covenant tests.
- FCCR and the covenant tests: the cushion vs CREDIT's hurdles and what earnings fall breaks them.
- Capacity, payouts and liquidity: room the company has is risk to us; how many years of maturities the
  liquidity covers.
- Refinancing: the cost of rolling the debt at today's rates and its hit to coverage.
- Altman Z, recovery and expected loss: what the zone and recovery mean for the spread we need, and whether the
  price pays us for it.
- Revenue and cost build slides: what drives each segment and whether it helps or hurts the credit.
- Pre-made peer and financial slides: as the peer slide in Milestone 15.

The AI instructions already say "interpret, never describe". The app's own bullets now follow the same rule.

## Tests and push
- New tests: rows untouched by the tick, the pop-up and bullet list, no own-format option, the Format 2 standard
  order, a second company in both formats, and the interpretation in each commentary function.
- Run the full suite, then commit and push (only on your say-so).

## Not changed
- The team's model, the Excel answer key, and the page-and-quote rule.
