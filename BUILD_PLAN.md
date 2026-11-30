# BUILD_PLAN.md — Milestone 1 handoff (approved 2026-11-27)

Read this together with `CLAUDE.md`. Every decision below was approved by the user in the planning chat. Where this file and CLAUDE.md differ, this file wins (it is newer). If something here is unclear, ask the user; do not guess.

**User approval status:** The plan is approved. Build **Milestone 1 only** (calculation engine plus tests; no Streamlit UI, no AI extraction). After building, explain what was built in plain English and wait for the user to confirm before starting Milestone 2.

---

## 1. Environment (already set up)

- Python 3.12.10 is at `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`. It is not on PATH under the name `python`; the Microsoft Store alias intercepts that. Call it by full path, or create a venv in the project folder.
- Installed: pandas 3.1.1, openpyxl 3.1.5, pytest 9.2.0, pdfplumber 0.11.11. Streamlit is not installed yet; it is needed in Milestone 2.
- Microsoft Excel is installed, but the engine must **not** depend on it. The app will be hosted later.
- Code lives in this folder: `C:\Users\ssshi\Downloads\Claude Covenant Project`.

## 2. Files in this folder (actual names; CLAUDE.md uses placeholder names)

| CLAUDE.md name | Actual file | Role |
|---|---|---|
| `proposal.pdf` | `Project Plan ECON_3004 - Shilman.pdf` | Project goals |
| `prototype.xlsx` | `CREDIT_Covenant_Model (1).xlsx` | Quick early prototype for an illustrative "Sample Issuer". **Not the exact answer key any more.** The user said a better design is welcome. Use it for the *idea* only. |
| `team_model.xlsx` (base) | **`XPO_CREDIT_Underwriting_Model Base.xlsx`** | **Base case. Use this one.** |
| (downside) | **`XPO_CREDIT_Underwriting_Model Downside.xlsx`** | **Downside case** (the team's own weak case) |
| (old, ignore) | `XPO_CREDIT_Underwriting_Model (2).xlsx` | Outdated October version. Ends 2030. **Do not use.** |
| `xpo_2031_indenture.pdf` | `XPO - 7.125% Bond Indenture.pdf` | 149 pages. The bond we own. |
| `xpo_10q_q3_2026.pdf` | `XPO 2026 Q3 10Q.pdf` | 49 pages |
| — | `XPO Revolver CA.pdf` | 185 pages. Revolving credit agreement. |
| — | `XPO term loan a CA.pdf` | 166 pages. Term Loan A credit agreement. |

**Citations use the PDF page number**, not the page number printed on the page. Always include the document name, the section and a short quote.

## 3. Team model format (XPO example; other teams use the same format except Segment analysis)

- Units are **$ thousands**.
- Tabs: `Financial model input`, `Segment analysis`, `Adjusted EBITDA`, `Output`, `Projection Explanations`, `Scorecard`.
- Years run 2021A–2025A, then **2026P–2031P**, plus an LTM column (LTM Sep-26). The fiscal year header row is in `Financial model input`.
- **Row positions differ between model versions.** For example, EBITDA is on row 32 in the old file and row 35 in the new one. **Find rows by their label text, never by fixed cell addresses.** Fail loudly, with a clear message, if a required label is missing.
- Two separate files: one Base and one Downside, in the same format. The user may add a third scenario later, so don't hard-code exactly two.
- Key labels:
  - `Financial model input`: Revenue, EBITDA, EBITDA addbacks, Adj. EBITDA, Interest expense, Net income, Cash, debt lines, Capital expenditures, Share repurchases, Dividends, Weighted average interest rate.
  - `Output`: FCCR = `(Adj. EBITDA - Capex) / Interest`, leverage ratios, and a debt table (columns M–P).
- **Known data issue:** the Output tab's debt table (M5:P11) is stale. It still shows the old $985mm term loan B. Use the 10-Q debt table instead (§8 below) and show a note about the mismatch.
- **If a model does not reach the bond's maturity year:** show a warning at the top of the results, then extend the missing years by **growing each line at the last projected year's growth rate**.

## 4. EBITDA rules

- **Historical and LTM years:** compare the **issuer's EBITDA** (reported EBITDA plus the issuer's presented add-backs) with **CREDIT's Adjusted EBITDA** from the `Adjusted EBITDA` tab, wherever that tab has a number.
- **Projected years:** use **only the model's** figures: projected **Adj. EBITDA** and reported **EBITDA** from `Financial model input`. No issuer Covenant EBITDA is projected. Covenant tests in projected years run on both of these.
- **Do not blindly add back SBC.** The engine produces a **suggested Adjusted EBITDA**: for each add-back, a suggested % to apply and a one-line reason. It shows a comparison of the model's EBITDA, the suggested EBITDA and the differences, and then **the user chooses which EBITDA to use**. The suggested % is applied only if the user chooses it.
- XPO LTM Sep-26 add-backs on the Base model's Adjusted EBITDA tab (the team's current % in brackets):
  - Reported EBITDA: 1,406,000
  - Transaction/integration 8,000 [100%]
  - Restructuring 22,500 [50%]
  - Environmental 1,000 [100%]
  - Legal 0
  - Debt extinguishment 0 [0%]
  - Other income/pension 5,000 [0%]
  - Restructuring non-cash equity 24,000 [100%]
  - Less real estate gains −23,000 [100%]
  - Rounding 1,000
  - SBC 0 [0%]
  - CREDIT Adj. EBITDA LTM = **1,428,250**. XPO's own reported Adj. EBITDA LTM = 1,498,000.
- Suggestion logic for reasons: recurring items, such as restructuring that appears every year, get a partial % or 0%. Real one-offs get 100%. Non-cash compensation that recurs gets 0% for CREDIT EBITDA. Gains are subtracted.

## 5. Covenants: general rules

- **Nothing company-specific is hard-coded.** Covenant terms come from each company's uploaded documents. In Milestone 1 they are passed in as data, so for tests, write XPO's terms into a fixture file with citations. Include only the covenants that are relevant for that company.
- **Do not assume a springing covenant exists.** XPO has quarterly maintenance covenants and no springing covenant.
- **Main test vs. side note:** the **strictest covenant** is the main test. The **bond's own covenant** goes in a side note. Example: *"From the 7.125% 2031 notes, the covenant is 3.50x."* Reason: XPO's indenture has cross-acceleration, so bank covenant breaches are the earliest warning for us.
- Maintenance tests are quarterly, but the models are annual. Test at year-end and say so in the explanation.

## 6. Color rules

- **CREDIT FCCR** (from the team model, `(Adj. EBITDA − Capex) / Interest`, no changes):
  - **Base:** red < 1.50x, yellow < 2.00x.
  - **Downside:** red < 1.25x, yellow < 1.75x.
- **Indenture FCCR** is shown directly below it: EBITDA ÷ Fixed Charges per the indenture definition. It is **red only if it fails the indenture's 2.00x test**.
- **All other ratios:** red **only if the ratio breaks a covenant**. Yellow if it is **within 10% of the limit**. Green otherwise.
- Ratios that only grant a permission (for example, unlimited restricted payments below 3.50x total net leverage) are not breaches. Show them as "Available / Not available" rather than red or green.
- **Divide-by-zero:** don't show 0 (that would look like a failed test). Show "n.a." with an explanation.

## 7. Outputs the engine must produce (per scenario, per year through maturity)

1. **EBITDA comparison and suggested adjustments** (§4).
2. **FCCR block:** CREDIT FCCR, then indenture FCCR.
3. **Rate sensitivity** (a small, separate table): the user enters the basis-point change and picks either "SOFR / floating-rate debt only" or "all debt (weighted average rate)". FCCR is recalculated.
4. **Covenant tests:** the main (strictest) test, a side note with the bond's level, the result and the color.
5. **Headroom:**
   - **EBITDA cushion:** coverage test = `1 − limit × interest ÷ EBITDA`; leverage test = `1 − ratio ÷ limit`. Both assume debt and interest stay the same; say so.
   - **New debt capacity:** ratio debt plus the remaining baskets, with the secured portion shown separately (limited by the liens test). Uses the new-debt rate from item 8.
6. **Liquidity vs. maturities:** cash plus undrawn revolver vs. debt maturing. **If there is no debt maturing in a year, show a note saying so** with a short explanation. Flag the revolver maturity (Apr 30, 2030) and the TLA springing maturity.
7. **Recovery (S&P method; labeled as an estimate)** (§9).
8. **Refinancing estimate for the next large maturity** (§10).
9. **Dividends / buybacks note:** no capacity number. Write 1–2 sentences on whether current payouts (dividends **and buybacks**) are manageable given free cash flow and the restricted payment covenants, and whether there's room for more. XPO pays no dividend but buys back stock ($375mm cumulative per the 10-Q).
10. **Important covenant notes section, ranked in tiers** (§11).
11. **Removed** from the prototype: dividend capacity number, "value that can leave the group", the old rate shock built into FCCR, and the prototype's synergy-cap Covenant EBITDA formula.

## 8. XPO debt (10-Q, 9/30/2026, $mm)

| Debt | Amount | Matures | Rate | Secured? |
|---|---|---|---|---|
| Revolver ($600mm commitment, ~$600mm available) | 0 drawn | Apr 30, 2030 | SOFR + grid | Yes |
| Term Loan A | 500 | May 29, 2029 (springing: 91 days before the 2028 notes unless 2028 notes ≤ $350mm or liquidity ≥ 2028 notes) | ~4.94% floating | Yes |
| Term Loan B | 285 (a further $75mm was repaid in Oct 2026) | Feb 1, 2031 | ~5.19% floating | Yes |
| 6.25% senior secured notes | 830 | Jun 1, 2028 | 6.25% fixed | Yes |
| **7.125% senior notes (OURS)** | 450 | 2031 | 7.125% | No |
| 7.125% senior notes | 585 | 2032 | 7.125% | No |
| 6.70% senior debentures (legacy Con-way, no XPO guarantee) | 300 | 2034 | 6.70% | No |
| Finance leases & other | 257 | various | ~3.88% | — |
| **Total** | **3,207** | | | |

Cash at 9/30/26 was $260mm. Total liquidity was about $860mm.

## 9. Recovery: S&P method

The source is S&P's XPO Research Update of Dec 5, 2023 (https://www.spglobal.com/ratings/en/regulatory/article/-/view/sourceId/12935497). Automated fetches get a 403 error; it opens in the browser pane. Its criteria are "Recovery Rating Criteria For Speculative-Grade Corporate Issuers, Dec. 7, 2016".

- **S&P's XPO assumptions:**
  - Default year 2028, cyclical downturn.
  - **EBITDA multiple 5.0x.**
  - EBITDA at emergence $408mm.
  - Discrete asset value $587mm for the acquired Yellow terminals, at a 67.5% realization rate.
  - 5% admin costs.
  - Priority claims $367mm.
  - Valuation split 88% obligor / 12% non-obligor.
  - Results: net EV $2.5bn; first-lien claims $2.08bn with recovery '1' (90%); unsecured $1.39bn with **recovery '6' (0%)**. The issuer rating was BB+.
- **Engine steps** (show each in the explanation box):
  1. EBITDA at default × multiple (default **5.0x**; editable).
  2. Add discrete asset value if any.
  3. Subtract 5% admin costs.
  4. Subtract priority claims.
  5. Subtract secured claims, assuming the revolver is 85% drawn at default.
  6. What's left is shared pro rata by the unsecured claims.
  7. Recovery % is mapped to S&P's grade.
- **S&P recovery scale:** 1+ = 100%, notch +3; 1 = 90–100%, +2; 2 = 70–90%, +1; 3 = 50–70%, 0; 4 = 30–50%, 0; 5 = 10–30%, −1; 6 = 0–10%, −2. The notching for grades 3–6 should be verified against S&P's criteria.
- Show **S&P's published grade (6, 0%, Dec 2023) next to our estimate**, with its date. Note that secured debt has since fallen from about $2.08bn to about $1.6bn; a rough first pass still points to about '6'.
- Run it two ways: "today" and "issuer maxes out secured debt capacity".

## 10. Refinancing estimate (next large maturity)

- **Target:** the $830mm 6.25% senior secured notes due Jun 1, 2028. This also matters because it triggers the TLA springing maturity.
- **Estimate:** about **5.6%**, with a range of **5.19%–6.25%**.
  - Low end: Term Loan B rate (repriced May 2026, XPO's most recent secured borrowing).
  - High end: today's coupon.
  - Midpoint: adds a premium for a fixed-rate bond over the term loan rate.
- Show the interest saved or added: $830mm × the rate difference, against $52mm a year of interest today.
- **A user-entered Bloomberg yield to worst overrides the estimate.**
- **General new-debt rate method:**
  - Floating secured debt = SOFR (user enters it) + margin from the loan's pricing grid.
  - Fixed-rate notes = the coupon on the most similar existing bond, adjusted for today's market.
  - Optional extra spread if leverage is materially higher than when the comparable debt was issued.
  - Show how each rate was built.

## 11. XPO covenant terms (fixture data) and the tiered notes section

**Bond (7.125% 2031 notes indenture):**
- Ratio debt (incurrence): Fixed Charge Coverage Ratio ≥ 2.00x — §4.03(a), p.59
- Credit facilities basket: greater of $1,250mm / borrowing base, plus $2,500mm — §4.03(b)(i), p.59
- General debt basket: greater of $1,025mm / 75% of Consolidated EBITDA — §4.03(b)(xii), p.61
- Liens: $150mm, plus more if Consolidated Secured Net Leverage ≤ 3.50x — Permitted Liens (6)(B), p.36
- Unlimited restricted payments if Consolidated Total Net Leverage < 3.50x — §4.04(b)(xviii), p.70
- General RP basket: greater of $750mm / 55% of Consolidated EBITDA — §4.04(b)(ix), p.69
- Joint venture / unrestricted subsidiary investments: greater of $275mm / 20% of Consolidated EBITDA — §4.04(b)(vii), p.69
- RP builder (Cumulative Credit): 50% of Consolidated Net Income since Apr 1, 2023 (minus 100% if a deficit) — definition, p.21
- Fixed Charge Coverage Ratio = EBITDA ÷ Fixed Charges, p.26; Fixed Charges = interest (excluding deferred financing cost amortization) plus preferred dividends, p.27
- Cross-acceleration above $140mm — §6.01(e), p.85
- Change of control put at 101%, only with a Rating Event — §4.08, pp.79–80
- Asset sales: Excess Proceeds only above $200mm a year — §4.06, p.75
- Fall-away at investment grade from 2 of 3 agencies — §4.16, p.82

**Banks (Revolver CA §7.13, p.131; TLA CA §7.12, p.122; identical terms):**
- Consolidated Secured Net Leverage ≤ 3.00x every quarter (3.50x for 4 quarters after a ≥$400mm acquisition, at most twice)
- Interest Coverage Ratio ≥ 2.00x
- After fall-away: Consolidated Total Net Leverage ≤ 4.00x
- Equity cure right: §7.13(d) / §7.12(d)

**Tiered notes section:**
- **Tier 1 (bold):**
  - Bank maintenance tests (3.00x secured net leverage, 2.00x interest coverage) are the earliest trigger.
  - Cross-acceleration, not cross-default, above $140mm.
  - Unlimited restricted payments are already open (XPO is around 2.0x vs. the 3.50x threshold).
  - We rank behind about $1.6bn of secured debt, and the liens test allows more (S&P recovery '6').
- **Tier 2:** fall-away at investment grade; change of control at 101% with a rating event; TLA springing maturity tied to the 2028 notes.
- **Tier 3:** asset-sale threshold of $200mm; equity cure; general baskets.

## 12. "Open to see how" boxes everywhere

Every engine output carries a plain-English **explanation object**: the inputs used, the step-by-step math, the assumptions, and the sources (document, page, section, short quote). In Milestone 2 each one appears as a collapsible box (e.g. `st.expander`). Citations go inside these boxes or to the side, never on top of the numbers. Simplified outputs (recovery, debt capacity, refinancing) are labeled **estimates**.

## 13. Suggested code layout (Milestone 1)

```
engine/
  model_loader.py    # reads team model files by label; handles LTM column and extends to maturity
  terms.py           # covenant term data structures (value, type, document, page, section, quote)
  ebitda.py          # issuer vs CREDIT EBITDA, suggested adjustments with reasons
  calculations.py    # FCCR (both), leverage, coverage, cushions, debt capacity, liquidity
  sensitivity.py     # user-chosen rate shocks
  recovery.py        # S&P-style waterfall and grade mapping
  refinancing.py     # next-maturity estimate and new-debt rate builder
  notes.py           # dividend/buyback note, tiered covenant notes
  flags.py           # color rules from §6
  explain.py         # explanation objects for every output
fixtures/xpo_terms.json   # XPO terms from §11 with citations
tests/                    # tests against the XPO Base/Downside models and hand-checked cases
requirements.txt
.gitignore                # include .env
```

Tests to include:
- Loading both XPO models by label.
- FCCR matches the model's Output tab exactly.
- Color thresholds at the boundaries.
- A model shorter than maturity triggers the warning and is extended.
- A year with no debt maturing produces the note.
- No springing covenant means no springing section.
- Recovery waterfall arithmetic.
- S&P grade mapping at the band edges.
- Divide-by-zero shows "n.a.".

## 14. Open items to confirm with the user during the build

- Verify the S&P notching for grades 3–6 against current criteria.
- Whether the user can pull, from Bloomberg: the 2028 notes' yield to worst, and S&P's current recovery rating for the 2031 notes. The Dec 2023 page predates the 2026 refinancing.
- The user plans to tell other teams to fix the stale Output-tab debt table. Until then, the engine relies on 10-Q figures.
