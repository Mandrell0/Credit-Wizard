# Milestone 18: default history in the arguments, and a fuller competitor table

## A. The default history used everywhere
The Defaults tab already knows four things:
- how many US defaults each industry had (and where ours ranks);
- the most common reasons companies in our industry defaulted;
- what the economy was doing when they defaulted;
- the 5 defaults most like our bond.

A new **default lessons** piece (engine/default_lessons.py) turns these into ready-made arguments, all worked out
from that data and never written for one company:

**Industry record.** Our industry's place among all industries and its share of defaults. Example: "Aerospace and
defense had the fewest US defaults of the 20 industries since 2000 (3, 0.4%): a sector that rarely defaults, a
mitigant." A top-ranked industry instead becomes a risk ("Oil and gas: the most defaults, 28%, mostly in the
2015-16 price crash"). It always says these are counts, not default rates, as the tab does.

**Why they defaulted.** Our industry's most common default reason and its share. Each is set against our company,
using a matching rule per reason. For example:
- "Most defaulted on too much debt after a buyout: our leverage is 2.1x against their 6.5x before default, a
  mitigant."
- "Most defaulted when volumes fell in a recession: our Downside case already tests a downturn and FCCR stays
  2.45x, a mitigant."

**The economy.** The share of our industry's defaults that came in a recession vs an expansion. Mostly recessions
means it is a cyclical risk; we watch the cycle, and the Downside case is the test. Defaults in good times point to
company-specific risk: leverage, management, buyouts.

**The 5 defaults most like our bond.** What sank each, and how our bond differs:
- their leverage, coverage and FCCR before the default vs ours today;
- the risk they share with us;
- the protection we have that they lacked.

Each lesson is labelled **Risk** or **Mitigant** with its numbers, so every use below draws on the same lines.

Where it goes:
1. **Slides.**
   - Format 1: a new standard slide, **"Default history: what it says about our bond"**, after Risks and Mitigants.
     Format 2: after Key Credit Risks.
   - It has the industry rank chart (a bar chart of defaults by industry, ours highlighted), the 5 look-alike
     defaults as a table (company, year, reason, their leverage/FCCR vs ours) and 4-5 takeaways.
   - It is part of the Standard credit approach.
2. **Risks and Mitigants slide.** The default lessons are given to the AI as facts it must use. Each risk it writes
   gets a mitigant from the default data where one exists, with its quote ("Credit Wizard: Defaults tab").
3. **The credit story** (Credit story tab and the deck's storyline). The story's inputs get the lessons, so the
   thesis can say, for example, "an industry with few defaults, and none of the 5 look-alikes had our coverage".
4. **The app's own commentary.**
   - The Expected Loss + Altman Z slide gets one line, e.g. "the 5 closest defaults had FCCR under 1.2x before
     default; ours is 2.45x".
   - The Recovery slide uses the look-alikes' recoveries.
5. **"Send the findings to Claude"**: the lessons go in the findings file too.

## B. Competitor table (Closest competitors)
1. **More KPIs without AI.** The table today has one industry ratio for trucking (operating ratio). From the same SEC
   numbers the app will add, for every industry:
   - return on capital (EBIT ÷ (debt + equity));
   - interest rate paid (interest ÷ debt);
   - shareholder payouts % of free cash flow (dividends + buybacks);
   - capex ÷ D&A (reinvesting or running down assets);
   - 3-year revenue growth a year;
   - days to collect receivables.

   Plus each industry's own cost lines where SEC tags them:
   - trucking: salaries and wages, fuel, purchased transportation and depreciation, each % of revenue;
   - airlines: fuel and labor % of revenue;
   - retail: inventory days;
   - and so on.

   A line a company does not tag shows n/m.
2. **Operating KPIs without AI.** The app reads them itself from each company's latest earnings release and 10-Q:
   - It finds the KPI's name (tonnage per day, shipments per day, yield, load factor...) in a table or sentence and
     takes the number beside it, for the latest period.
   - Each one keeps its line as the quote (on hover), so it is checked like the AI's.
   - Only what it cannot find falls back to the AI route. The download stays, under "Not found automatically:
     read the rest with your AI".
3. **Hover on every KPI.** Each line's ▸ says what it is, how it is worked out (the ratio) and which way is better
   for a bondholder.
4. **Hover on every company.** Each column heading shows 2-3 sentences on what the company does, taken from the
   start of "Item 1. Business" in its latest 10-K (no AI), plus its full name.
5. **Indented sub-lines.**
   - Margins and "% of revenue" lines sit indented under the line they come from: Adj. EBITDA margin under
     Adj. EBITDA, FCF % of revenue under free cash flow, and cost lines under revenue.
6. **No repeats.**
   - EBITDA and Adj. EBITDA become one line, Adj. EBITDA.
   - Debt and cash become one line, net debt (its hover gives debt and cash).
   - "Debt / Adj. EBITDA" and "Net debt / Adj. EBITDA" become one line, net leverage.
7. **The text under the table goes:**
   - The names list goes into the company hovers.
   - The notes go into the line hovers.
   - Only real warnings stay, such as "SEC's tagged revenue looks incomplete for this company".
8. "Where XPO ranks" stays, and now covers the new KPIs as well.

## Tests
- Default lessons for a few industries: few defaults → mitigant, many → risk, recession share, and look-alike
  comparisons.
- The new slide in both formats and in the standard set.
- The lessons reach the AI's file, the story inputs and the findings.
- Peer table: new KPIs worked out, single EBITDA, net debt and leverage lines, indented lines, hovers on lines and
  companies, text under the table gone, and automatic KPI reading from a saved earnings release.
- Full suite, then commit, and push on your say-so.

## Order of work
After Milestones 16 and 17, which are in progress.
