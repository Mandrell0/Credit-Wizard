# Milestone 21 plan: Portfolio Allocation (new tab in Monitor a Position)

Written and approved 2027-01-01, with the free route for the research (section 4, B). All four steps built that day; what
changed on the way is in section 8.

## What the tab shows, top to bottom
1. **Our Maximums**: one table of limits, with what the fund holds now and anything over its limit.
2. **Current Market**: button "Research the market". Bullets, then target % for bonds, Treasuries and cash.
3. **Tranches**: button "Research the tranches". Bullets, then target % for BBB, BB and B.
4. **Industries**: button "Research the industries". All five at once, each with its own bullets, then target %.

Every bullet has two halves: what is happening, and what it does to our portfolio. Each number has its date and source.
Targets never go over a maximum, and each group adds up to 100%.

"Tranche" means the rating tranche (BBB, BB, B), as elsewhere in the app. "Industries" are the five in the example
portfolio: Industrials, Energy, Healthcare, Consumer, TMT.

## 1. Proposed maximums (starting proposal, for the fund to decide)
| | Maximum | Starting point before the market moves it |
|---|---|---|
| Corporate bonds | 80% of the portfolio | 70% |
| Treasuries | 40% of the portfolio | 23% |
| Cash | 10% of the portfolio | 7% |
| BBB | 50% of the bonds | 40% |
| BB | 80% of the bonds (50% until the fund raised it, 2027-01-01) | 45% |
| B | 30% of the bonds (20% until the fund raised it, 2027-01-01) | 15% |
| Each industry | 25% of the bonds | 20% |
| Each company | 5% of the portfolio | none |

- **Industry 25% of bonds** is at most 20% of the whole portfolio. High yield fund filings we found use 25% of the fund.
- **B**: S&P's US history (1981-2024, `defaults/sp_default_rates.json`) has 3.16% of B issuers defaulting within a
  year, against 0.67% for BB and 0.18% for BBB. The starting mix averages 0.85% a year; the riskiest mix allowed was 1.02%
  (30 BBB, 50 BB, 20 B) and is 1.42% with the higher maximums (70 BB, 30 B); the example portfolio (5/70/25) 1.27%.
- **Company 5%** was not asked for. It is here because one default hurts a small fund more than a bad industry does.
  Bryant's student fund also uses 5%.
- No free source gives a "right" limit for a fund like ours. These are judgment, leaning cautious. The percentages
  above sit in one file, and the app's older flags (15% a company, 30% an industry) change to match.
- The holdings sheet has only bonds, so two boxes are added: Treasuries ($) and cash ($).

## 2. What each section reads
**Market (FRED, free, key already set; each series checked 2027-01-01):** high yield, BBB, BB, B and CCC spreads and yields;
Treasury curve; Fed rate and the Fed's own projections; core inflation; unemployment, jobless claims, Sahm rule, recession
probability, GDP; bank lending standards; financial conditions, VIX; business loan delinquencies; corporate profits.
**From research:** default rate and forecasts, new issuance, maturity wall, fund flows, distressed exchanges.

**Tranches:** spread now against its own 3 years (all FRED gives) and a year ago; yield; spread left after average default
losses; extra pay for each step down; CCC spread as an early warning for B; upgrades against downgrades; refinancing needs.

**Industries, the same checks for all five:** activity now against its own history since 2000; its fall in 2009 and 2020 (and
2015-16 for energy); worst case; default rate and its peak; recovery; spread against the whole market; debt / EBITDA, interest
coverage and free cash flow; whether companies pay debt down or spend on buybacks and deals; maturities; policy risk; a plain
answer to "is it smart to add debt here now?"

**Each industry's own measures:**
| Industry | From FRED | From research |
|---|---|---|
| Industrials | manufacturing output, factory use, core capital goods orders, truck tonnage, construction, housing starts | ISM, backlogs, price against cost, tariffs |
| Energy | WTI, Brent, Henry Hub, oil and gas output, drilling | breakeven price, hedging, rig count, share of midstream revenue under fixed fees |
| Healthcare | health spending, hospital prices, jobs and openings | Medicaid and ACA changes, patient mix, labor cost, admissions |
| Consumer | real retail sales, sentiment, saving rate, card delinquencies, food prices | same-store sales, traffic, tariffs, private label, gaming revenue |
| TMT | tech output, tech investment, telecom prices | subscriber losses, churn, AI and data center debt, software disruption |

**Debt paydown by industry** is worked out from SEC's free company data: the middle company's change in debt, buybacks and
free cash flow, shown for the industry only, never by company name.

## 3. How a target is set
1. Start from the starting point above.
2. Each measure gets a score from -2 to +2 by fixed cut-offs, shown on hover.
3. The scores move the target by at most 10 points (bonds, Treasuries, cash, tranches) or 5 points (industries).
4. Research may move a target only when the app opens the web page and finds the quote there. A page that refuses the app
   (PitchBook did) is marked "not checked" and moves nothing.
5. The maximums are applied last.

So the AI gathers and explains; the app does the arithmetic. The same facts always give the same target. Targets are labelled
as estimates to discuss, not investment advice. The cut-offs are judgment: before they are used they are run on past
dates (2008, 2015-16, 2020, 2022) with the long series, to see that they turn cautious when they should. BB and B spreads
go back only 3 years on FRED, so that part of the test is limited, and the tab will say so.

## 4. How the buttons do the research (needs a decision)
- **A. Claude API (recommended for this tab only).** One press does it all: data, web research, quote checks, targets. It is
  paid per press, which changes the "no paid AI API" rule. To hold the cost: only approved emails can press, the last result is
  saved and shared with everyone, and a monthly limit is set in the Anthropic account. The cost of the first
  real press is measured and reported before the tab goes live.
- **B. Own AI chat (the current way, free).** The button gets the data and sets a target at once. The research
  is a file to download and a reply to paste, three times. Everything else is the same.

## 5. Known gaps
- **Spreads by industry** are not free anywhere we found. First try: work them out from bond prices that funds report to SEC
  (the app already reads these, one to three months old). A box lets the team type newer ones in. Bloomberg data
  must not be saved in the public repo.
- **Default rates by industry**: Moody's and S&P pages refused automated reading or gave only headlines. They come from
  research, with a source, or say "not found".
- FRED refused requests after about 60 quick ones, so the app will ask slowly and keep a saved copy.

## 6. Build order (each step shown and confirmed before the next)
1. Maximums table, Treasuries and cash boxes, over-limit flags.
2. Market section and its button.
3. Tranche section and its button.
4. Industry section and its button, with the SEC debt figures.

New files: `engine/allocation.py` (limits, scores, targets), `engine/market_read.py` (data), `engine/market_research.py`
(research and quote checks), `ui/allocation.py` (the tab). Changed: `ui/portfolio.py`, `ui/__init__.py`, `engine/fred.py`,
`engine/portfolio.py`. Tests: targets add to 100% and never pass a maximum; same facts, same target; a made-up quote is rejected;
missing data never becomes zero; the full suite before any push.

## 7. What the data says today (to show the style; FRED, 2026-12-30)
- **Spreads are wider than a year ago.** High yield pays 3.56% over Treasuries, up from 2.81%. *For us: new bonds pay
  more, but those we already hold have lost value.*
- **The Fed is raising rates.** Its top rate is 4.25%, up from 3.75%, and the 5-year Treasury yields 4.87%, up from 3.73%.
  *For us: Treasuries pay well for waiting, and companies refinancing soon will pay more.*
- **The weakest companies are under real stress.** CCC spreads are 13.44%, up from 8.85%. *For us: we can't buy CCC, but a B
  bond that is downgraded falls into that market.*
- **B pays little extra for its risk.** After average first-year default losses (40% recovered), B keeps about 2.1% of its 3.97%
  spread and BB about 1.7% of 2.09%. *For us: about 0.4% more a year for nearly five times the defaults. Favors BB.*
- **No recession in the job market.** Unemployment is 4.0%, down from 4.3%. *For us: no reason to leave corporate bonds.*

Sources for the plan: FRED; S&P default table in `defaults/`; [PitchBook outlook](https://finance.yahoo.com/markets/stocks/articles/2027-us-high-yield-outlook-172008770.html);
[Income Research 2027 outlook](https://www.incomeresearch.com/beyond-the-possible-the-2027-us-fixed-income-market-outlook/);
[Man Group 2027 credit outlook](https://www.man.com/insights/2027-credit-outlook);
[High Yield Bond Trust filing (25% industry limit)](https://www.sec.gov/Archives/edgar/data/0000701387/000093041302001199/c22857_485bpos.htm);
[Bryant fixed income policy](https://aif.bryant.edu/wp-content/uploads/2025/04/AIF-Fixed-Income-Investment-Policy-January-2025.pdf).

## 8. As built (2027-01-01)
- **Spreads by industry** do have a free source: one large high yield index fund (SPHY) reports every bond and its value to SEC. The app
  works out each bond's yield over Treasuries and takes the middle bond of each industry, now and a year earlier. About 700 of its
  1,900 bonds could be placed in an industry. It ignores calls and ratings, and is one to four months old. The team can type in newer spreads; they
  are used for that visit and never saved.
- **Files:** scores and targets for the market and tranches are in `engine/market_read.py`, for the industries in `engine/industry_read.py`, spreads
  in `engine/industry_spread.py`. `defaults/industry_debt_history.json` holds earlier years' middle figures (SEC data, no company names).
- **Past dates, market:** the bond target was 70% in 2004, 66% at the end of 2007, 63% in September 2008, 61% in December 2008, 66% in April 2020.
  One rule was added after the first run: when the economy and credit stress are bad, cheap prices and falling rates can't raise the score.
  It was added knowing what happened in 2008, so this is a check that the rules are sensible, not proof that they predict.
- **Past dates, industries** (only the business scores and past downturns; not debts or spreads): Energy fell to 15% at the end of 2015 and in May 2020,
  Industrials to 15% at the end of 2008. Weak spot: Consumer rose to 23% at the end of 2008, as cheap gasoline and more saving scored well.
- **Default rates by industry** still come only from research.
- An industry's target moves with its score against the other four, so a recession that hits all five moves the bonds' share, not this split.
- **Energy debt figures corrected the same day.** Oil companies report money spent on wells under their own headings; it was missed and counted as
  zero, so Energy's spare cash looked too high. A missing figure now stays missing. Gas pipelines, oilfield equipment makers and cruise lines, which the SEC
  files elsewhere, moved to Energy and Consumer.
- **Past defaults score** (Energy -1, the rest not scored), from a default list licensed to Virginia Tech. Only the score is in this public repo, never
  its counts, names or file. It compares shares of defaults since 2010 with shares of today's high yield bonds, so it is not a default rate.
