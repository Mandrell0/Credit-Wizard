# Plan: the portfolio management function (Dec 20, 2026)

Written from Samuel's messages of Dec 20 (16:53, 17:02, 17:04, 17:06) before building, as he asked. Branch:
`portfolio-management`, cut from master after Claude Code's Milestone 18/19 build landed. The pitch report is a
separate task on `pitch-report`; it owns the shared PDF page (`engine/report_pdf.py`), which this branch uses
unchanged. A separate step merges both branches.

## What he asked for
1. **Quarterly update of a pitch.** The team uploads its own pitch deck (.pptx) and short pitch report (.pdf). The
   app reads the new quarter's 10-Q (or 10-K when the quarter ends the fiscal year) and the earnings call
   transcript, and explains how the argument changed: bond price and yield change, call likelihood, risks that grew
   or were mitigated, new events and announcements and their credit impact, whether the thesis changed, and what
   changes confidence.
2. **The same 2-page PDF format as the pitch report** for that update: two columns (writing left, chart right),
   Virginia Tech colours, logos, title, page numbers, analysts, industry, company, bond information, "Missing info"
   where something is not known.
3. **A holdings sheet** with all of the fund's companies and bonds (CUSIPs and bond details) uploaded once.
4. **Tabs** in the portfolio function (a fourth, Where Can We Improve, added at 17:13):
   - **Schedule of Quarterly Releases:** when each holding's earnings and 10-Q / 10-K will come out.
   - **Build Quarterly Portfolio Management Report:** item 1 and 2.
   - **Manage the Portfolio:** my design: understandable, accurate, not too advanced, with some learning curve.

## How it fits the app
The function stays **Monitor a Position** (third choice on the first screen). Above the tabs: upload the holdings
sheet (.csv or .xlsx; a template downloads). The three tabs follow. Master's existing holding checks (saved holdings
.json, new SEC filings, alerts, thesis check) move inside *Manage the Portfolio*, unchanged.

### Holdings sheet (`engine/portfolio.read_sheet`)
Columns: Company, Ticker, CUSIP, Bond, Coupon (%), Maturity, Par held ($), Purchase price, Purchase date, Price now,
Rating, Industry, Analyst, Call schedule, Confirmed earnings date. Only Company is required; a missing figure stays
empty and is listed, never guessed. Headers are matched by their words, so a Bloomberg or Excel export with similar
names works.

### Schedule of Quarterly Releases (`engine/portfolio.next_release`)
For each holding with a ticker on SEC EDGAR: the next quarter to be reported (the first quarter end with no 10-Q /
10-K yet), whether it is a 10-Q or the 10-K (from the fiscal year end SEC lists), and two dates:
- **Earnings release and call** (usually the same day).
- **10-Q / 10-K filing.**
Each date is marked **filed** (SEC has it), **confirmed** (the team typed the company's announced date in the sheet)
or **estimated** (52 weeks after the same quarter last year, so the same weekday; else the company's usual gap).
An estimate is never shown as confirmed. **SEC's deadline** (40/60 days for large accelerated filers, 40/75
accelerated, 45/90 others, from the category SEC lists) is shown as the latest legal date; a filing past it is
flagged. The dates download as a calendar file (.ics) for Outlook or Google, estimates marked in the title.

### Build Quarterly Portfolio Management Report (`engine/pitch_update.py`, `engine/pitch_update_pdf.py`)
Pick a holding from the sheet (fills the company, bond, coupon, maturity, calls, purchase date and price), upload the
pitch deck and report, pull the new quarter from SEC EDGAR, add the transcript (upload or paste; without one the AI
is asked to find it on the web). The app works out price, yield and call likelihood at the pitch and now itself. One
file goes to the team's own AI chat (free route); the reply is checked quote by quote; the update shows on screen
and downloads as the 2-page PDF and a plain-text memo.
- **Call likelihood** (no AI): the bond's own yield stands in for the company's cost of new debt. For each call date,
  the saving (coupon minus yield, for the years left) is weighed against the call premium. High / Medium / Low / No
  call, with the reason in words. Management's own words on refinancing, from the call, are added by the AI.
- **PDF sections:** bottom line (thesis changed? confidence, does the call still fit) with a chart of the reasons by
  status; price, yield and call likelihood with a yields chart; thesis check; key numbers pitch against now with a
  ratios chart; risks grown or mitigated; new events; what to watch. Bond facts in the strip: CUSIP, coupon, maturity,
  rating, call schedule, price and YTW at the pitch and now, call likelihood.

### Manage the Portfolio (Samuel's design, 17:13: `engine/portfolio.py`, `engine/portfolio_perf.py`)
For the whole portfolio of the organization. Built as he described:
1. **The main table (always shown, not in a dropdown):** each bond's company, CUSIP, bond, coupon, yield (to worst),
   purchase price and date, price now, % change in price, total return (with coupons), market value, weight, rating,
   industry.
2. **Headline numbers:** market value, total return since purchase, average yield to worst and duration, and the
   number of equal-size issuers the portfolio is as spread as (1 / HHI).
3. **Best and worst performing bond**, and **growth by calendar year** (from the price history) or the average
   yearly return since purchase.
4. **Portfolio returns over time** (a line), against a **benchmark picked from a dropdown** (ICE BofA total return
   indexes on FRED: US High Yield, US Investment Grade, BBB, BB, B, CCC), and **returns by industry** for our bonds.
   The history needs a price file with dates (CUSIP, date, price) or FINRA trades.
5. **Diversification:** allocation by industry, rating and maturity year (bar charts), the HHI reading, and flags
   (one issuer over 15%, one industry over 30%, a rating outside B to BBB, a bond with no price), plus the loss if
   yields rose 1%.
6. **Industry performance (dropdown: pick an industry):** the industry's stock fund (SPDR sector ETFs, iShares
   Transportation) from Alpha Vantage, and its business activity (output, sales or tonnage) from FRED, as lines.
7. **Spreads for each tranche (dropdown: pick a tranche):** ICE BofA option-adjusted spreads by rating from FRED,
   with where today sits in the last three years.
8. **Try a trade on paper** (expander), and **master's holding checks** (expander), unchanged.

### Where Can We Improve (new tab, Samuel 17:13)
Brief, rule-based suggestions with the reason for each, most pressing first: concentration, mandate, diversification
(equal-size issuers under 8), maturity clustering (over 40% in one year), rate risk (duration over 5), a heavy B tilt
(over 60%), relative value (a bond's yield against its rating tranche's yield: rich or cheap), bonds likely to be
called, and a **look back on every bond that lost money**: its yield change since purchase against its rating
tranche's yield change over the same days. Much more than the tranche: the loss came from the company (the pick);
about the same: the market. Each look back ends with **what to do next time**, collected at the bottom.

### Keys (Streamlit secrets; the app shows an "add this key" note until each is set)
- `FRED_API_KEY`: free at fred.stlouisfed.org (My Account, API Keys). Spreads by tranche, benchmarks, industry
  activity, tranche yields for the recommendations, Treasury curve for spreads.
- `ALPHAVANTAGE_API_KEY`: free at alphavantage.co. The industry stock funds (25 requests a day, shared with the rest
  of the app; each fund is saved for a week).
- `FINRA_CLIENT_ID` and `FINRA_CLIENT_SECRET`: free at developer.finra.org (a Public credential). Bond trade prices
  (the dataset name is still unconfirmed, as master's notes say).
- `SEC_USER_AGENT`: already set. The schedule and the quarterly report read SEC EDGAR.

## What I won't do without asking
- Nothing goes live: everything stays on this branch until Samuel says to merge.
- No new packages beyond reportlab (added by the pitch report task) and Streamlit on the cloud computer (his yes).
- Ideas not asked for yet, to ask him about: expected loss by holding (needs a default table by rating he trusts),
  a quarter-by-quarter history of updates, emailing the schedule.

## Tests
Engine: `tests/test_pitch_update.py`, `tests/test_portfolio.py` (made-up SEC filings: this computer can't reach
sec.gov). Screen: `tests/test_portfolio_app.py` with Streamlit's AppTest (now installed here).
