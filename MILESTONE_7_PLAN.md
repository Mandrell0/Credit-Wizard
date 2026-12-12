# Milestone 7 plan: why companies in your industry defaulted

**Status:** plan approved 2026-12-09 (including the reason list, the economy timeline and expected loss at
issue). Research (section 3) is under way for the transportation pilot.

**Goal:** a new section at the end of the Results tab, just before "Covenant terms", that shows how often bonds
at each rating default, the top 5 reasons companies in your bond's industry defaulted, and the 5 most recent
defaults in that industry, each with a paragraph on why it defaulted (shown when you hover over it).

---

## 1. Scope (decided)

- **US high yield, public companies only** (they file with the SEC, so their filings are free on EDGAR).
- **Defaults from 2010 to today.** Covers the 2010–14 slow recovery, the 2015–16 oil crash, COVID and the 2022–23 rate hikes.
- **Pilot first: transportation** (XPO's industry), built from start to finish, including the app section.
  The other industries follow once you are happy with the pilot.
- A "default" is: a bankruptcy filing (Chapter 11 or 7), a missed coupon or principal payment not cured in the
  grace period, debt being accelerated, or a distressed exchange (bondholders swap into something worth less).

## 2. The new section (just before "Covenant terms")

| Left column | Right column |
|---|---|
| **Default rate by S&P letter grade** (AAA, AA, A, BBB, BB, B, CCC/C). Source: S&P's latest US annual default and rating transition study, with the edition and years shown. The row for your bond's current S&P rating is highlighted (the rating already in the app, e.g. XPO BB+ → BB row). | **Top 5 reasons companies in your industry defaulted**: reason, % of the industry's defaults, number of defaults. Shows how many defaults the % are based on, and warns when that number is small (fewer than 10). |
| | **The 5 most recent defaults in your industry**: company, default date, default type, recovery, leverage, FCCR, state of the economy. **Hovering over a company shows a paragraph on why it defaulted**, with the document and page it came from. |

- **Your bond's industry:** taken from the company's SIC code on EDGAR (XPO: 4731, freight arrangement) and
  mapped to about 15 industry groups. A dropdown lets you change it.
- **Not found:** if the industry has no defaults since 2010, the section says so instead of being blank.
- **Excel export and slides:** the section is added to the Excel download like the other tables. Slides only
  if you ask.
- The percentages and rates are history, not a forecast. The section says so.

## 3. The default dataset (built once, outside the app; the app only reads it)

**Step A: the list of defaults.**
- From EDGAR: every 8-K since 2010 with Item 1.03 (bankruptcy) or Item 2.04 (debt accelerated). Free.
- Kept only if the company had **high yield bonds** outstanding at the time, checked in its last 10-K debt
  table (or the Bloomberg export).
- **Bloomberg export (you, later today):** `SRCH` with "Is Defaulted" = Yes, US, USD, corporate, high yield.
  Used to confirm the high yield bonds and to add distressed exchanges that never filed for bankruptcy.
- You review the list in a spreadsheet before anything else is done with it.

**Step B: the numbers for each default** (from the SEC's free financial data and the filings):

| Statistic | Source | Notes |
|---|---|---|
| Recovery on the bonds | Bankruptcy plan's disclosure statement (bond class recovery %); Bloomberg price 30 days after default if available | Distressed exchange: value of what holders received |
| Expected loss at issue | S&P default rate for the rating at issue × (1 − average recovery) | **Estimate**; needs the rating at issue |
| Leverage (debt / EBITDA) | Last 10-K before default | EBITDA = operating income + D&A (reported, not adjusted) |
| Interest coverage (EBITDA / interest) | Last 10-K before default | |
| FCCR ((EBITDA − capex) / interest) | Last 10-K before default | Same formula as the app |
| Default type | 8-K / court filing | Ch. 11, Ch. 7, distressed exchange, missed payment |
| Debt at default | Last 10-K / first-day declaration | |
| Rating 1 year before default | Bloomberg export or news | |
| Years from issue to default | Bond's issue date | |
| Cash vs. debt due within 2 years | Last 10-K | Shows a maturity wall |
| Private-equity owned | 10-K / proxy | Yes / no |
| Defaulted again later ("Chapter 22") | EDGAR | Yes / no |
| State of the economy | Fixed timeline (below) | |

**State of the economy timeline** (draft, for you to edit):
2010–14 slow recovery after the 2008–09 financial crisis, near-zero rates (2011–12 European debt crisis) ·
2015–16 oil and commodity crash · 2017–19 expansion / bull market · Feb–Apr 2020 COVID recession ·
mid-2020–21 recovery and stimulus · 2022–23 rate hikes and inflation · 2024 rates high, cuts start ·
2025–26 tariffs and slowing growth.

**Step C: the reason and paragraph for each default.** Claude reads the company's first-day bankruptcy
declaration (the "events leading to the Chapter 11" section) or its 8-K / exchange offer and gives:
- **one main reason** (used for the %) and up to two secondary reasons, from the list below;
- **a paragraph** (3–5 sentences) on why it defaulted;
- **the document, page and a quote** for the main reason (project rule 6).

Reasons (you can edit; I add one only if the pilot finds a pattern that does not fit, and I will tell you):
1. Too much debt / LBO
2. Revenue collapse or industry decline
3. Commodity price swing (a drop hurts producers, a fuel spike hurts airlines)
4. Couldn't refinance (maturity wall)
5. Ran out of cash
6. Fraud or accounting
7. Litigation or regulation
8. Outside shock (e.g. COVID)
9. Aggressive liability-management deal
10. Failed acquisition or expansion
11. High costs vs. competitors (labor, pensions)

**Cost:** for the pilot (a few dozen defaults) the free claude.ai paste route works. For all industries
(several hundred defaults) it needs the Claude API, which costs money; I will run a small batch first and give
you an estimate before the full run.

**Where it is stored:** `defaults/` in the project folder: the dataset (one row per default), the paragraphs with
their sources, the S&P rate table, and the scripts that built them. Updated once a year.

## 4. Tests

- The top 5 % add up correctly and match the dataset; the count is shown.
- The 5 most recent defaults are really the most recent in that industry, newest first.
- Every paragraph has a document, page and quote, and the quote is found in the document.
- The rating row highlighted matches the bond's S&P rating; a missing rating highlights nothing and says so.
- An industry with no defaults shows "No defaults in this industry since 2010".
- The section appears just before "Covenant terms", and in the Excel download.

## 5. Not in this milestone

Private companies; defaults before 2010; other industries until the pilot is approved; forecasts of default.

## Decisions to confirm

1. Scope: US HY public companies, 2010 onward, transportation pilot first (decided).
2. Layout: rating table on the left, top 5 reasons and 5 recent defaults on the right (decided).
3. The reason list and the economy timeline above (approved).
4. Expected loss at issue uses S&P's default rate for the rating at issue (approved).
5. Start year: 2010 for transportation (2015 left too few defaults) (decided 2026-12-09).
6. Offshore helicopter and supply-vessel companies (Hornbeck, Bristow, CHC, GulfMark, Trico, PHI, Erickson,
   Tidewater) count as **oil and gas**, not transportation, like S&P (decided 2026-12-09).
7. Financial ratios before default: read from each company's last 10-K with page numbers (the SEC's XBRL data
   proved unreliable for distressed companies and is only a cross-check) (decided 2026-12-09).
   Car rental (Hertz) is measured on a corporate basis: non-vehicle debt, and EBITDA after car depreciation and
   car-debt interest, as the industry and S&P do.
8. Public companies only, confirmed after the Bloomberg export (decided 2026-12-09). Private high yield
   transportation defaults Bloomberg shows (Jack Cooper, Western Global Airlines, Brightline East, Carlson Travel,
   Air Methods) are left out.
9. High yield bonds only: a company whose only defaulted bonds were convertible notes (no high yield bonds) is left
   out, e.g. Genco 2014 (decided 2026-12-09).
10. Reason list: added 11 "High costs vs. competitors (labor, pensions)" and renamed 3 to "Commodity price swing";
    economy timeline extended with 2010–14 "slow recovery after the financial crisis" (approved 2026-12-09).

## Progress (2026-12-09)

- `defaults/edgar_8k_hits*.csv`: every Item 1.03 / 2.04 8-K, 2010–2026 (4,263 filings).
- `defaults/transport_review.csv`: transportation candidates with a decision each: 8 Include, 6 Check;
  8 offshore companies moved to oil and gas.
- `defaults/sp_default_rates.json`: S&P 2024 US study, rates by category and modifier (pasted by the user).
- `defaults/transport_financials.csv`: XBRL draft ratios (not reliable; see decision 7).
- `defaults/docs/`: the last 10-K before default for the 8 transportation Includes, as text split by page.
- `defaults/transport_10k_figures.json`: revenue, operating income, D&A, write-downs, interest, capex, cash and
  debt for each, with page and the line as printed; `defaults/transport_ratios.csv`: leverage, net leverage,
  interest coverage and FCCR. Every number is checked against its cited page by `scripts/ratios.py`.
- `defaults/bloomberg/bb_defaults_active.xlsx`: first Bloomberg SRCH export (Default Date >= 2010, active bonds
  only, names only; values did not load). Confirmed Hertz; Yellow and Gulfstream stay excluded (no HY notes).
- `defaults/bloomberg/bb_defaults_all.xlsx`: second export (all bond statuses, 3,174 bonds, 1,004 issuers; names and
  amount issued only, other values did not load). All 8 transportation Includes appear (General Maritime as Gener8).
  Mesa, Pinnacle, Ambassadors now Exclude. Genco excluded (decision 9). Still Check: United Maritime, Horizon Lines.
  To look into: YRC/Yellow (a $248m defaulted bond, maybe a 2011 distressed exchange) and Republic Airways 2016
  (two bonds, $423m; I had it as aircraft debt only).
- `defaults/bloomberg/bb_defaults_values.xlsx`: third export, values loaded (default date, issue date, initial
  S&P/Moody's rating, rank, amount, CUSIP). Spirit's second default (2025-08-29) confirmed and added: 9 transportation
  Includes. Yellow's and Mesa's bonds are old convertible notes (excluded); Bloomberg's 'Republic Airways' bonds are
  Mesa's. `scripts/bb_transport_bonds.py` -> `defaults/transport_bb_bonds.csv` (29 bonds). Bloomberg's recovery
  columns are a flat 40% assumption or a model estimate, not actual recoveries, so recoveries still come from Step C.
- Step C done for the 9 transportation defaults (2026-12-09): `defaults/transport_reasons.json` (main + secondary reasons,
  paragraph, source page and quote, recovery with its source) -> `scripts/build_dataset.py` -> `defaults/transport_dataset.csv`
  (one row per default with ratios, Bloomberg bond, rating at issue, expected loss at issue, economy). Every quote checked
  against its page (no problems). Source documents in `defaults/docs/` (links in `docs/sources.json`); helpers
  `find_sources.py`, `fetch_doc.py`, `grep_doc.py`, `page.py`. United Maritime and Horizon Lines excluded (not high yield
  defaults). Still missing: recovery for Global Aviation, Spirit 2024 and Spirit 2025; rating 1 year before default; cash
  vs. debt due within 2 years; Spirit 2025 ratios. Open question: Global Aviation was PE-owned with no traded shares.
