# Milestone 22: S&P's other recovery steps

Status: BUILT as recommended, after approval. Rebound stays at 0% until S&P's scores are supplied.

**Result that differs from the table below:** XPO is 23.9%, not 20.1%. The table gave XPO's revolver, which has no stated
rate, SOFR with no margin. Filling the gap with the average of its other debt (6.3%), as step 3 says, raises interest and so
EBITDA at default. The same happens to others with missing rates (Clean Harbors 38.9%, United Rentals 3.9%, from SEC
filings). With a team model that has rental capex, United Rentals shows 35.5%.

## The goal
Bring the app's recovery estimate closer to S&P's method in four places: minimum capex, leases, unpaid interest and the
rebound in cyclical industries. Also fix the industry match for Cleveland-Cliffs and Lamar.

Source for every page number: S&P, "Recovery Rating Criteria For Corporate Issuers", March 31, 2026.

## In short
- **Build now:** capex limits, finance leases for every company, and six months of unpaid interest.
- **Build, but leave at 0% until we have S&P's scores:** the cyclical rebound. It moves the answer the most.
- **Skip:** claims from canceled leases. Show a note instead.
- **Fix:** Cleveland-Cliffs to steel (5.5x), Lamar to media (6.5x), and a box to change any company's business.

## How the estimate works today
EBITDA at default = a year's interest + required loan repayments + half of capex. That is multiplied by S&P's multiple,
less 5% costs, less finance leases, less secured debt. What is left is shared by the unsecured bonds.

## The four steps

### 1. Minimum capex
- **What it does:** sets the spending a struggling company can't avoid. More unavoidable spending means EBITDA is higher
  when it defaults, so the business is worth more and recovery is higher.
- **S&P:** 2% of three-year average revenue (p.6), raised in steps of 0.5% up to 6% when a company needs more (p.15).
- **Today:** half of the latest year's capex, never more than depreciation. No lower or upper limit.
- **Why not just use 2%:** it would take XPO from 24% to 0% and Clean Harbors from 46% to 0%. Both spend far more than
  2%, which is the case S&P's increase is for.
- **Proposal:** keep half of capex, rounded to 0.5% of revenue, and hold it between 2% and 6%. "Half" stays our assumption.
- **Data:** revenue, capex and depreciation. The app has them. With no capex it uses depreciation, as now. With no
  revenue it keeps today's method and says so.

### 2. Leases
- **What it does:** money owed on finance leases is often paid before our bond.
- **S&P:** finance leases are typically among the claims paid first (p.20). Lease payments stay out of EBITDA at
  default (p.6). The app already does both, and S&P's own 2023 XPO report had priority claims too.
  This corrects what I said earlier: paying finance leases first is not a difference from S&P.
- **The real gap:** the app only counts finance leases listed in the debt table. They are in XPO's. They are not in the
  tables the app builds from SEC data for Cleveland-Cliffs ($402mm) or Clean Harbors ($229mm), so those recoveries are
  too high.
- **Proposal:** when the debt table has no leases, take the finance lease total from the company's SEC filing.
  If the filing has none, show "no finance leases found" instead of a silent zero.
- **Canceled leases (skip):** when all leases are over 10% of debt, S&P may add 25% of the canceled ones to unsecured
  claims (p.14). Nobody can know in advance which would be canceled. If 25% of all operating leases were added,
  XPO would fall from 24% to 21% and Clean Harbors from 46% to 44%. Show a note when leases pass 10%.

### 3. Unpaid interest
- **What it does:** a company usually stops paying interest before it files, so lenders are owed more than the face value.
- **S&P:** adds six months of interest to every debt claim (p.9).
- **Today:** not added. The app says so in its notes.
- **Effect:** small and always the same direction. XPO 24% to 19%; Clean Harbors 46% to 43%.
- **Data:** each debt's rate. Some are missing, and the app now treats a missing rate as 0%. Found on Charter (most of
  its debt), Hertz (four items) and Churchill Downs (one note).
- **Proposal:** add it, and fill a missing rate with the average of the company's other debt, marked as an estimate. When
  most of the debt has no rate, say the recovery can't be relied on.

### 4. Rebound in cyclical industries
- **What it does:** if a recession caused the default, EBITDA should partly recover by the time the company leaves
  bankruptcy. Buyers pay for the recovered figure.
- **S&P:** adds 0%, 5%, 10% or 15% depending on how cyclical the industry is, and 0% for industries in long-term
  decline (p.7).
- **The problem:** the PDF gives the four levels but not each industry's score. Those are in another S&P document. A web
  search turned up one: cyclical transportation, high risk, which means 15%. It is from 2013 and I have only seen it
  in search results.
- **Effect:** the largest of the four for XPO: 24% to 48% at 15%.
- **Proposal:** add a "Rebound" box with S&P's four levels, set to 0% until we have the scores. I don't want to guess
  the number that matters most.

## Before and after (all estimates)
Recovery on the unsecured bonds. "Steps 1-3" is what I recommend now. The last columns add a rebound on top.

| Company | Today | Capex limits | + finance leases | + unpaid interest (steps 1-3) | Rebound 5% | Rebound 10% | Rebound 15% |
|---|---|---|---|---|---|---|---|
| XPO (5.0x) | 24.3% | 25.1% | 25.1% | **20.1%** | 28.0% | 35.8% | 43.6% |
| Clean Harbors (6.0x) | 46.2% | 46.4% | 31.5% | **28.4%** | 36.2% | 43.9% | 51.7% |
| Cleveland-Cliffs (5.5x) | 23.6% | 23.6% | 17.7% | **16.5%** | 19.3% | 22.1% | 24.9% |
| United Rentals (5.5x) | 2.3% | 6.6% | 2.8% | **1.9%** | 4.4% | 6.9% | 9.5% |
| Lamar (6.5x) | 1.5% | 2.6% | 2.6% | **1.0%** | 4.4% | 7.8% | 11.2% |
| Churchill Downs (6.5x) | 0.0% | 0.0% | 0.0% | **0.0%** | 0.0% | 0.0% | 1.0% |
| Open Text (6.5x) | 0.0% | 0.0% | 0.0% | **0.0%** | 0.0% | 0.0% | 0.0% |

How these were measured:
- XPO uses the sample model and its S&P report, and "today" matches the app. The others use SEC filings, not a team
  model, so the app's figure can differ.
- Cleveland-Cliffs and Lamar already use the corrected multiples here.
- United Rentals is missing capex in this data, so depreciation stands in for it. Churchill Downs has one note with no rate.
- Cleveland-Cliffs barely moves on capex because its fixed charges are already above its current EBITDA, so the app uses
  current EBITDA.
- Hertz, Charter and Blue Bird were tested too, but the results can't be used: missing rates for the first two, and no
  unsecured debt for Blue Bird.

What it means: on their own, steps 1-3 lower recovery for every company here that had any. Without the rebound the
estimate is likely too low for cyclical companies, so the screen should say so.

## Avoiding double counting
- **Interest:** a year of interest sets EBITDA at default, and six months is added to what lenders are owed. S&P does
  both. They are different things.
- **Leases:** a lease is either paid first or in the debt table, never both. If leases are already listed, nothing is
  added.
- **Entered S&P reports:** S&P's EBITDA already includes its own capex and rebound, so neither is added again.
- **Old S&P reports:** the app replaces S&P's EBITDA when the report is over a year older than the debt (this is XPO
  today). The new figure has no rebound, though S&P's case was a cyclical downturn. The rebound box would apply here.
- **Rebound and multiple:** both raise value, but S&P uses both. Anyone who raises the multiple by hand for a recovery
  should leave the rebound at 0%.

## The industry match
- Cleveland-Cliffs is filed with the SEC as a mining company, though it is mainly a steelmaker. Lamar is filed as real
  estate, though it sells billboard advertising.
- **Fix:** a short list of corrections in the code, each with its reason, starting with these two.
- **Also:** a "Business" box in the recovery assumptions showing the match. Changing it changes the multiple, and the
  choice is remembered for that company. It catches the next wrong code without a code change.

## Also found: S&P's interest rate
S&P assumes a 2.5% base rate for dollar loans (p.44). The app uses the rate in the model, about 4%. Using 2.5% alone takes
XPO from 24% to 18%. S&P also assumes at least a 5% margin on first-lien loans that have maintenance covenants, which
pushes the other way. I would leave this alone now: today's rate is easier to defend, and doing half of it would mislead.

## Order of work, if approved
1. Industry corrections and the "Business" box.
2. Missing interest rates and finance leases. These are gaps, not choices.
3. Capex limits and unpaid interest.
4. The rebound box, at 0%.
5. Tests: XPO by hand, each step on its own, nothing counted twice, and S&P reports left alone. Then the real companies
   again, on screen and in the slides.

Each step gets a line in the recovery explanation with its S&P page.

## Decisions for you
1. **Steps 1-3:** build them as recommended? XPO would show about 20% instead of 24%.
2. **Rebound:** keep it at 0% until we have S&P's scores? To get them, download S&P's "Methodology: Industry Risk" and
   its list of industry risk assessments (free with an S&P account), as you did with the recovery PDF.
   The other choice is 15% for cyclical transportation now, based on the 2013 score.
3. **Industry match:** change Cleveland-Cliffs to 5.5x and Lamar to 6.5x, and add the "Business" box?
4. **Canceled leases:** fine to skip, with a note?
5. **S&P's 2.5% base rate:** fine to leave out?
