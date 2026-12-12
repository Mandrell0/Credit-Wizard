# Milestone 8 plan: covenants by handbook category, and the app in tabs

**Status:** plan approved 2026-12-10. Built in three steps, each checked with you before the next:
(a) the tabs, the pinned tab bar and the free cash flow table; (b) the covenant categories and the scorecard,
from the terms we already have; (c) the new terms (Claude's reading instructions, the XPO sample, the review
message).

**Guide:** *Leveraged Finance 101: A Covenant Handbook* (Simpson Thacher, 2022). Explanations are written in
our own words with "see handbook p.X" beside them (the handbook may not be copied).

---

## 1. Tabs (step a)

Above the tabs, on every tab: the company and bond, the list of missing inputs, the download buttons.

| Tab | What is in it |
|---|---|
| 1. EBITDA and covenants | Review (first), then the error / Model issues / Anomalies boxes, EBITDA issuer vs. yours, then the covenant scorecard and categories (step b) |
| 2. Cash flow, debt capacity and liquidity | Dividends and buybacks, the free cash flow table (new), New debt capacity, Liquidity vs. maturities (with the debt table) |
| 3. Loss, recovery and value | Refinancing the next maturity, Altman Z-score, Recovery (with its assumptions), Expected loss, Fair price |
| 4. Defaults | Why US companies in your industry defaulted |
| 5. Slides | Unchanged |

- The tab bar stays pinned under the top bar while scrolling; switching tab jumps to the top of the new tab.
- Same data and tables. Excel, the web page and the slides still include everything (their order follows the
  tabs).
- **Free cash flow table** (new, tab 2): year by year from the team's model: EBITDA, capex, cash interest, cash
  taxes, working capital and other, free cash flow, then payouts and what is left.

## 2. Covenant scorecard and categories (step b)

**Scorecard** at the top: one line per category, a colour and a short verdict ("Standard", "Looser than
typical", "Tighter than typical", "Not found: the bond may be exposed", "Not checked yet: re-read this
document").

**Every category card has the same four parts:** (1) what it is, in plain English; (2) what our documents say,
each term with its page and quote; (3) compared with typical (the handbook's levels); (4) what it means for us,
with our yearly numbers where the app calculates them.

**Bond (indenture) categories, in the handbook's order:**

| Category | Today's pieces that move in | New | Typical (handbook) |
|---|---|---|---|
| Debt | FCCR table, ratio debt test, credit-facility and general debt baskets | capital lease / purchase money, acquired debt, non-guarantor debt cap, growers, reclassification, stacking | ratio debt at FCCR ≥ 2.00x (p.8) |
| Liens | secured-leverage permission, general lien basket, cash netting cap | equal and ratable clause, "if you can incur it, you can secure it", revolver counted as fully drawn | p.12–13 |
| Restricted payments and investments | unlimited RP at leverage, general RP basket, builder definition | builder conditions (no default, $1.00 of ratio debt), baskets that ding the builder, permitted investments (similar-business acquisitions) | builder = 50% of net income, −100% of losses (p.5) |
| Unrestricted subsidiaries | JV / unrestricted investment basket | J.Crew check (moving valuable assets, e.g. IP, to unrestricted subsidiaries) | p.2–3, p.29 |
| Asset sales | proceeds threshold | fair value, 75% cash, designated non-cash, reinvestment window, offer at par | 75% cash, 365 days (p.16) |
| Change of control | 101% put, rating event | trigger (50% / 35%), permitted holders, double trigger | 101% (p.14) |
| Mergers | | conditions, incl. $1.00 of ratio debt or FCCR no worse | p.22 |
| Affiliate transactions | | board-approval and fairness-opinion thresholds, sponsor fees | p.17 |
| Limits on cash moving up from subsidiaries | | dividend stoppers and their exceptions | p.18 |
| Reporting | | 10-K / 10-Q / 8-K equivalents, deadlines, calls, cure period | 60 vs. 90 day cure (p.21) |
| Call protection | | no-call period, call schedule, make-whole, equity claw, clean-up call | make-whole T+50; claw 35–40% within 3 years at par + coupon, 60–65% left outstanding (p.23–24) |
| Events of default and fall-away | cross-acceleration, fall-away | cure periods | |
| EBITDA and net income definitions | EBITDA issuer vs. yours | add-backs, cost-savings add-back cap and time limit, net income exclusions | savings within 12–18 months, capped (p.26) |

**Bank-loan group (credit agreements):** maintenance tests (today's Covenant tests table, equity cure, springing
maturity), incremental debt and MFN (50 bp typical), excess cash flow sweep (50–75%) and asset sale paydown
(100%, reinvest within 12–18 months), change of control as an event of default.

**Other (beyond the handbook, marked as such):** Serta (a majority of lenders putting new debt ahead of the
rest), the bank soft call (1%, about 6 months), anything else important.

**FCCR thresholds (CREDIT's own):** above 1.5x in the base case and above 1.25x in the downside case.
Everything else is judged on the handbook's guidance.

## 3. New terms (step c)

- Claude's reading instructions get the new categories; the section finder also looks for Optional
  Redemption, Transactions with Affiliates, Merger / Consolidation, Reports, Dividend and Other Payment
  Restrictions, Unrestricted Subsidiaries, Mandatory Prepayments, Incremental Facilities.
- Each document goes through claude.ai once more (free). After that it works as now: the reply is saved and the
  document is not read again. Until then the new categories say "Not checked yet: re-read this document".
- XPO sample: the new terms read by hand from the XPO indenture and credit agreements, with page and quote,
  checked word for word.
- **Review message:** recommends other documents that may hold missing or excluded terms: the company's other
  indentures (its other bonds) and its other credit agreements, plus amendments and supplemental indentures.
- Dollar baskets are shown as a % of EBITDA. The handbook gives no typical size for them, so they are not
  called big or small.
