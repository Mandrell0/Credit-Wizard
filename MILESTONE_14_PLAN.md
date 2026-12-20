# Milestone 14: the standard credit approach (slide deck)

Status: PLANNED, waiting for approval. Queued after the grouped slide list (headings, Downside ticks).

## What changes for the user

In the Slides and downloads tab, step 4 gets one new tick box right above the slide list:

**[ ] Standard credit approach**

Ticking it sets the list below to the team's standard set of slides (and redesigns a few of them, as listed below).
Every tick can still be changed by hand afterwards. Unticking it puts the list back as it was.

## The slides it ticks, in order

Each slide comes with its key takeaways (the commentary bullets), unless the slide says otherwise.

| # | Slide | What is on it |
|---|-------|---------------|
| 1 | Title slide | Full information (as now). |
| 2 | **Fair price and bond terms** (NEW layout, moved up next to the executive summary) | The term table from the XPO deck's Executive Summary (slide 2): issuer, security / ranking, capital structure, coupon, issued, maturity, amount outstanding, dirty / clean price, YTW / YTM, spread, ratings, call structure, duration, CUSIP. Plus the Credit Wizard fair price against today's price (e.g. "Fair value 101.77 vs 101.10 today") and the price change it implies. Terms the app does not have (e.g. spread, duration from Bloomberg) are left as "[fill in]" boxes, like the title slide. |
| 3 | EBITDA: issuer vs. yours | As now, with key takeaways. |
| 4 | Covenants: key findings | As now, with key takeaways. |
| 5 | Covenant tests and headroom | As now, with key takeaways. |
| 6 | **Free cash flow, Base and Downside** (NEW: one combined slide) | A short table instead of the full one, by year: Total free cash flow (Base), Total free cash flow (Downside), Left after payouts (Downside only), Total net leverage (Base and Downside). |
| 7 | **Debt maturities and liquidity** (NEW: the maturity chart and liquidity vs. maturities combined) | The maturity chart and revolver, as now. For each big maturity wall (for XPO: 2028 and 2031): our liquidity that year in the Base and Downside cases, and liquidity ÷ the debt maturing that year. In a corner: two small boxes, **refinancing rate** (5.59% for XPO) and **interest change a year**, with the refinancing key takeaways right under them. If it does not all fit, the refinancing boxes move to their own slide right after this one. |
| 8 | **Debt capacity and recovery** (NEW: one combined slide, right after the maturities slide) | Left side, new debt capacity in one line: total new debt capacity from the LTM to 2031 (Base), or in words ("stays above $X every year and keeps rising"), plus a Downside bullet: where it trends, the lowest it drops to and in which year. Right side, recovery with its key takeaways and all three boxes (Today, If it maxes out secured debt, S&P published). If it does not fit, recovery moves to its own slide right after. |
| 9 | Altman Z-score | As now (Base and Downside with the graph), plus **loan to value** (12% for XPO) and the **share price**, set apart from the Z-score. |

Not ticked by the standard approach: the separate "Liquidity vs. maturities" and "Refinancing" slides (they are now inside slide 7), "Equity cushion" (its two numbers are now on slide 9), the covenant detail slides, FCCR, "What the bond lets", the separate Downside versions, and the builds.

## The full presentation follows the XPO format's order

When "The full presentation" is picked, the slides go in the order of the XPO format (Format 1) deck, and each Credit Wizard slide goes where its subject sits in that deck, with the deck's own slides (Business overview, the Yellow acquisition, Industry, Management, etc.) kept around them:

1 Title → 2 Executive Summary (**fair price and bond terms go here**) → 3 Investment thesis → 4-5 Business and margins → 6 Risks → 7-9 Industry → 10-11 Key event and its financing → 12 Capital structure → 13-14 Management → 15 Key covenants (**covenant key findings, tests and headroom**) → 16 Adjusted EBITDA (**EBITDA issuer vs. yours**) → 17 Segment analysis → 18 Output Base → 19-20 Downside (**free cash flow Base and Downside after it**) → 21 Deleveraging → 22 Peers → 23 Relative value → 24 Liquidity (**debt maturities and liquidity, then refinancing if it needs its own slide, then debt capacity and recovery**) → 25 Expected loss and Altman Z (**Altman Z**) → 26 Scorecard → Appendix.

Today the app already places most slides this way; the changes are: fair price goes to the Executive Summary, EBITDA goes to slide 16 (after the covenants, as in the XPO deck), and the combined slides replace the old separate ones.

## Steps

a) The new combined sections (free cash flow, maturities + liquidity + refinancing, debt capacity + recovery, Altman + LTV + share price, fair price + terms), built from the results already worked out (no new inputs).
b) The "Standard credit approach" tick and the ticks it sets.
c) The full-presentation order (the PLACE list) changed to the order above.
d) Tests (XPO sample: each new slide's numbers match the app's tabs; the order of the full presentation), then try it in the app and run all tests.

## Decided (2026-12-19)

1. Loan to value and the share price go on the Altman Z slide; the Recovery slide keeps recovery only.
2. Refinancing: two corner boxes on the maturities slide with the takeaways under them; their own slide right after only if they do not fit.
3. Free cash flow slide: "left after payouts" for the Downside only; total free cash flow and net leverage for both cases.
4. New debt capacity and recovery share one slide, placed right after the debt maturities and liquidity slide (9 slides in all).
