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
4. **Three tabs** in the portfolio function:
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

### Manage the Portfolio (my design: `engine/portfolio.value / summary / what_if`)
A portfolio dashboard the team can learn from, built on accurate bond math the app already has:
1. **The book:** each bond's price now (sheet, price file or, flagged, the purchase price), yield to maturity and to
   worst, duration, market value (price plus accrued interest), gain since purchase and weight.
2. **The portfolio in a few numbers:** total value, gain, average yield to worst and duration (weighted by value),
   average coupon, and **what a 1% rise in yields would cost** in dollars (duration x value), with a short line on
   what each number means.
3. **Mix and limits:** by rating (BBB / BB / B), industry, issuer and maturity year (a ladder chart). Flags: one issuer
   over 15% of value, one industry over 30%, a rating outside the fund's B to BBB range, a bond with no price.
   Guides, not rules: the thresholds are written at the top of `engine/portfolio.py` to change.
4. **Try a trade on paper (the learning part):** sell some of a holding and/or buy a new bond; the app shows the
   portfolio before and after side by side (yield, duration, rate risk, concentration, rating mix), so members see
   what a trade does to the whole book before pitching it.
5. **Check each holding against its pitch:** master's existing holding checks, unchanged.

## What I won't do without asking
- Nothing goes live: everything stays on this branch until Samuel says to merge.
- No new packages beyond reportlab (added by the pitch report task) and Streamlit on the cloud computer (his yes).
- Ideas not asked for yet, to ask him about: expected loss by holding (needs a default table by rating he trusts),
  a quarter-by-quarter history of updates, emailing the schedule.

## Tests
Engine: `tests/test_pitch_update.py`, `tests/test_portfolio.py` (made-up SEC filings: this computer can't reach
sec.gov). Screen: `tests/test_portfolio_app.py` with Streamlit's AppTest (now installed here).
