# Milestone 17: analysts' forecasts move to the Projections tab, with more figures

## A. The move
- The "Analysts' forecasts" section leaves the "EBITDA and covenants" tab of *Interpret the results for the bond*.
- It goes into the **Projections** tab of *Analyze and improve the model*, under the projection suggestions. That is
  where you decide the projections, so the consensus sits next to them.
- Its two comparisons:
  - Consensus vs **your model's** projections (the uploaded model).
  - If there is no model but there are 10-Ks: consensus vs the **Revenue build**.
- The company is the one picked on the left (the same SEC pick the 10-K pull uses), so the "Get analysts' forecasts"
  button works without the bond's terms.
- The bond side keeps a one-line pointer: "Analysts' forecasts: see the Projections tab of Analyze and improve the
  model."
- The hidden IBES (WRDS) upload moves with it.

## B. More figures from the same data (no extra requests)
The free source (Alpha Vantage) already sends more than the app shows; today it uses only yearly revenue and EPS.
From the same saved reply:

1. **EPS (earnings per share) consensus** for each year: the average, the lowest-to-highest range and the number of
   analysts.
2. **Consensus revenue growth**, year on year, next to your model's growth. This compares growth rates, not just
   levels.
3. **Where estimates are heading**: the EPS consensus today against 7, 30, 60 and 90 days ago, shown as % changes.
   Rising estimates mean analysts are growing more confident in earnings.
4. **Revisions**: how many analysts raised and how many cut their estimate in the last 7 and 30 days.
5. **How much analysts disagree**: the high-to-low range as a % of the average, for revenue and EPS. A wide range
   means an uncertain outlook, so the model's assumptions need more support.
6. **The next quarters**: revenue and EPS estimates for the coming fiscal quarters (the source sends them; the app
   drops them today).
7. **Implied net income and net margin**: EPS × diluted shares (from the company's latest SEC filing), and that over
   consensus revenue. It is compared with your model's net income where the model has that line, and is marked as
   worked out by the app.

Each table ends with one line on what it means. For example: "your revenue is 12% above consensus in 2028: needs a
reason", "estimates rising for 90 days: supportive", or "analysts disagree widely: treat the projections with care".

**Not possible from the free source:** EBITDA, capex, free cash flow and debt forecasts. Only the WRDS IBES file
(still hidden unless the WRDS_UPLOADS setting is on) has EBITDA. That stays as it is.

## Tests
- The section shows in the Projections tab and no longer in the bond function.
- Each new figure is worked out from a saved sample reply: EPS range, growth, trend, revisions, range share, quarters
  and implied net income.
- Run the full suite, then commit, and push on your say-so.

## Order of work
This comes after Milestone 16 (the standard deck changes in progress), since both change app.py.
