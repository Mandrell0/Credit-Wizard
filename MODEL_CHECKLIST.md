# Model checklist

Every model Credit Wizard builds is held to this list, whatever the company. The app runs part 1 by itself after each build and shows it as
**Model checklist**. Part 2 is for Claude to go through by eye whenever the model build changes.

An answer in Projection Building wins over a rule: the checklist then shows a dash.

## 1. Checked on every build

| Part | Rule | How |
|---|---|---|
| Ties out | The balance sheet balances in every year and the LTM | Never leave a balance sheet that doesn't balance (Lamar, Charter). |
| Ties out | Each year's change in cash is the cash flow statement's | The cash flow statement is built from the income statement and balance sheet. |
| Ties out | No cell shows an error | No #REF, no blanks where a number belongs. |
| Ties out | No circular reference through interest | Interest is on the opening balance, so the template's F7 switch stays at 0. |
| Years | Five actual years, ending with the latest 10-K | Keep only five actual years; add the newest 10-K once it is out. |
| Years | At least five projected years, out to the last maturity | Projections run to the last maturity. |
| Years | The LTM column has real numbers (n.a. when unknown), or is left out | Only when the 10-Qs needed tie out. Unknown is n.a., never a stand-in 0. |
| Years | The first projected year fits the quarters already reported | Quarters reported stay as they are; only the rest of the year is projected. |
| Revenue and costs | The Revenue and Cost Builds are both in the model | Built in every model, even when the questionnaire was not used. |
| Revenue and costs | Revenue is the Revenue Build's | The builds drive the statements; they are not just for show. |
| Revenue and costs | Costs are negative | Costs negative, revenue and gains positive. |
| Projections | Every line outside its own history has a reason | A change from history needs your answer, management's guidance or a stated reason. |
| Projections | Every projection is explained | On Projection Explanations, in boxes that don't run into other cells. |
| Projections | Cash conversion cycle = receivable days + inventory days - payable days | Payables that include accrued costs are measured against all running costs. |
| Projections | Operating leases are projected, not held flat | From the lease schedule, or growing with revenue. |
| Cash and debt | Minimum cash is $200mm, or the company's own low when less | The company's stated minimum first, if you type it. |
| Cash and debt | A company that doesn't use its revolver stays off it | Last resort only, unless the company draws it most years. |
| Cash and debt | The revolver is never drawn past its size | Shown as 'Over capacity' in the model when it fails. |
| Cash and debt | Maturities are refinanced, not paid off in one go | At the share the company has refinanced itself. Paying down is kept small. |
| Cash and debt | Buybacks stay within the company's biggest year, growing with revenue | Out of the year's own cash, paid-in capital first. Never by drawing the revolver. |
| Cash and debt | Schedules sit inside Financial model input; no debt-note table in the typical format | No separate schedules tab. |
| Output | The pension liability's rate is NA | There is no rate to show. |
| Output | 'Other' in free cash flow is small | Name the big items; leave only small ones in Other. |
| Look | Negatives are in parentheses everywhere | Accounting format in every tab. |
| Look | No balance sheet line is zero in every year | A line that is always zero is taken out. |

## 2. Look at these when the model build changes

| Part | Rule |
|---|---|
| Revenue and costs | Each segment of 10% of revenue or more has at least a price and a volume; 30% or more has at least two of each |
| Revenue and costs | Every segment the 10-K reports has a projection; a segment under two names is one segment |
| Revenue and costs | Cost of sales always gets a schedule |
| Revenue and costs | The income statement and balance sheet use the company's own lines: split what matters, combine what doesn't |
| Revenue and costs | Receivables, inventory and payables are projected in days |
| EBITDA | Adj. EBITDA on the income statement ties to the Adjusted EBITDA tab; no add-back counted twice; stock pay is added only when it belongs |
| Cash and debt | Goodwill and acquisitions follow the company's own record: projected when it buys most years, else zero with the reason |
| Cash and debt | Other investing items carry what repeats; a business sold once is left out |
| Cash and debt | Interest rates are each loan's or bond's own; new debt is at the refinancing rate |
| Cash and debt | SOFR follows the Fed's own projections |
| Downside | The weak case is the company's own worst downturn, or your answers |
| Look | The template's colors, lines and indents; typed numbers blue, formulas live, also in Segment analysis |
| Look | Cell notes only on lines or schedules the CREDIT template doesn't have |
| Look | Actual years of the cash flow statement follow the latest template; line names carry no "(increase)/decrease" |
| Same every time | The same company and answers give the same model |

## 3. Which method to use when the filings don't give everything

Go down the list and stop at the first method the filings support. Never invent an input to reach a better one. The Cost Build says which
method each line uses.

| Cost line | Use | When | Learned from |
|---|---|---|---|
| Fuel | `fuel`: volume × fuel price. The fuel surcharge moves with the same price | The 10-K gives a fuel line and a volume, and the fuel is diesel or jet fuel | XPO model (pounds shipped × diesel); airline model (hours flown × gallons an hour × price) |
| Fuel inside a bigger line | `fuel` on 40% of it, the rest a share of revenue | Only with a fuel surcharge (trucking) | XPO model |
| Pay | `volume`: wage inflation × volume, less productivity | The 10-K gives the volume and its price | XPO model; airline model (crews × cost of a crew) |
| Cost of sales, materials | `unit`: cost per unit × volume | There is a volume, given or worked out | Cement and chemical models (cost per ton × tons) |
| Overhead | `overhead`: inflation, and half of the volume growth | There is a volume | Steel model (fixed and variable parts) |
| Overhead, no volume | `split`: half grows with inflation, half with revenue | When its schedule is built | Steel model |
| Anything else | `share`: share of revenue | No volume, or no schedule built | XPO model |
| Gains, pension | `average`: average of past years | They swing with no trend | XPO model |
| Corporate, no revenue | `flat`: held at last year | No company-wide volume | XPO model |

- The fixed half of overhead is not fitted to each company: on past results a fitted share did no better than one half.
- Debt: every bond and loan on its own, with its rate and due date. A term loan also goes down by the yearly payment the 10-K shows; the share
  refinanced covers it like any debt that comes due. The airline, steel, cement and chemical models hold one loan or one average
  rate, so they are no guide here.
- A company whose numbers look wrong: first check that the line was read right (page and quote), then that it is on the first method it
  qualifies for, then its inputs.
