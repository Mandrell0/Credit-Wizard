# Milestone 15: The standard CREDIT deck, from the team's feedback on the XPO presentation

Everything below applies to the full presentation made with the **Standard credit approach** tick. Where a fix
also helps the plain "Credit Wizard slides", it applies there too.

## Why the gaps happened (from the deck's own "To verify" pages)

| What you saw | Why |
|---|---|
| Executive Summary: a `[to write]` box | It is the BUY/HOLD/SELL + fair value box. The AI is told never to make the call, so it skipped it. |
| Thesis point 4 ("Diversified, with pricing power") empty | The AI wrote it, but one figure ("9") wasn't in its quote, so the app's checker emptied the **whole** box. |
| "Pricing Rose Through the Downturn": `[to write]` | That is the chart's caption. It has no number, but the checker still wanted a quote, so it emptied it. |
| Key Management blanks | The AI had no source for the shareholder register, so those boxes were left as plain `[to write]`. |
| Yellow charts start in 2023, legend inside the chart, no y-axis | The AI chose the years. The app draws every chart with the legend on top inside the chart and no value axis. |
| Black lines on maroon bars | Every line in a bar-and-line chart is drawn in near-black. |

## The changes

### A. Nothing left blank
1. **Executive Summary.** The box takes the call from the new picker: "BUY  YTW 6.85%  Fair value 101.34 vs 101.10
   today". The yield comes from the Fair price inputs. When those aren't typed in, it reads
   "YTW [fill in from Bloomberg]". The title slide's "Recommendation: [fill in]" also takes the call.
2. **A wrong figure no longer empties a box.** The checker removes only the sentence with the unsupported figure
   and keeps the rest. The removed sentence goes on the "To verify" page, so point 4 of the thesis would have shown.
3. **Captions and labels without numbers no longer need a quote.** "Pricing Rose Through the Downturn" fills in.
   Where the results already have the series (yield ex-fuel, tonnage), the app writes the caption itself.
4. **Every box still blank says what to write**, never `[to write]`. For example: "[Largest holders and % owned:
   Bloomberg HDS]", from the AI's own note on what was missing.

### B. Charts
5. **Lines in bar-and-line charts become off-white** (#EFEAE4). They keep a thin dark outline and dark markers and
   labels, so they show on the maroon bars and on the white slide.
6. **Legends go below the chart**, never inside it.
7. **Yearly charts get a y-axis** with light labels (the debt-funding chart had none).
8. **Event charts start the year before the event and run to the bond's maturity (2031).** For example, Yellow
   (2023) charts start in 2022. The 2022 numbers are already in the results (financial snapshot, segment build),
   and the AI's file now says so.

### C. Order (Standard tick, Format 1)
9. Capital Structure, which **keeps loan to value as it is**, then **Debt Maturities and Liquidity**, then **Debt
   Capacity and Recovery**.
10. **Free Cash Flow: Base and Downside** moves to right **after Output Downside**, and the two covenant slides
    (**Covenants: key findings**, then **Covenant tests and headroom**) come right after it.
11. **Expected Loss + Altman Z stays as is** (slide 28, with recovery). The separate "Altman Z-Score and Loan to
    Value" slide and its "commentary" slide are **not added** to the full presentation; the plain slides keep it.
12. **Mispricing and Fair Spread** is shown only when it has something to show: the Fair price inputs (price and
    fair spread) are filled in. Otherwise it is left out.
13. **New appendix: Revenue build** (each segment's revenue drivers by year), next to the existing Cost build
    appendix.

### D. Interpret everything, don't describe it
14. **Every takeaway answers:** is this good or bad for our bond, does it add risk and why, does it hurt the
    ratios or recovery, and does it fit our story (the picked call and storyline)? No "this slide shows…".
    - **Covenants: key findings.** For example: "Unlimited cash netting in the secured test lets XPO add secured
      debt that ranks ahead of us: our 24.3% recovery could fall to 0%. A real risk, but limited while leverage
      is 2.1x."
    - **Covenant tests and headroom.** For example: "FCCR of 2.45x at the Downside low is far above the 1.25x
      hurdle: covenants won't force a default even in a recession, which is good for us. The risk is the
      opposite: the room lets XPO borrow more."
    - **Maturities, capacity and recovery, FCF, peers** get the same treatment.

    The app writes these from rules on the numbers, so they appear even without the AI step. The AI's file asks
    for the same interpretation wherever it writes.
15. **Peer comparison.** Bullets on where XPO is **better** and **worse** than the peers (leverage, margin,
    coverage, size), plus a box at the bottom: **"Please use the CREDIT format."**

### E. Segment analysis, rebuilt
16. **Left half: North American LTL. Right half: Europe.** For each segment:
    - Each main line (for LTL: shipments per day, weight per shipment, yield ex-fuel, working days, revenue,
      adjusted EBITDA and margin), with its history and the projected years.
    - How it is calculated, in one line (e.g. "pounds per day = shipments per day × weight per shipment").
    - **What we expect through 2030, and why**, with a direction, not a number. For example: "Shipments per day
      grow through 2030 as truckload spillover and the Yellow terminals fill up."

    The app writes the direction from the projections (grows, falls, holds). The **why** comes from your answers in
    the projection questionnaire when there are any, otherwise from the AI with a page and a quote.
17. **More commentary** under each side, interpreted for credit (point 14).

## Tests
- The standard full deck has no `[to write]` and no box emptied by one bad figure.
- The slide order is as in C.
- Charts: line colour, legend at the bottom, y-axis.
- The two segment halves, and the peer comparison's better/worse bullets and CREDIT format box.
- The full suite passes.

## Not changed
- The team's model. The Excel answer key.
- The page-and-quote rule: removed sentences go to "To verify" rather than being shown unchecked.

## Built (2026-12-19)
- All of the above. The Segment Analysis slide is new (`deck_cw.segment_analysis`): the two largest segments, one each side,
  with their build lines from the last actual year to 2030E, how each is built, and what we expect each driver to do
  through 2030 and why. Other segments are named under it and shown in the Revenue build appendix.
- Tests: tests/test_milestone15.py.
