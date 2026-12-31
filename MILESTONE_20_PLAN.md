# Milestone 20: deep segment research for every company

Status: PLAN, waiting for approval. Nothing here is built yet.

## The goal
For every company, each segment of 30% of revenue or more is built from at least two volume-type numbers and two
price-type numbers, chosen for its industry, found by deep research and checked.

## The method: four questions for every big segment

| | Question | Examples | What it tells a bondholder |
|---|---|---|---|
| Volume 1 | **How big is it?** | trucks, beds, stores, communities, capacity | growing it costs capex |
| Volume 2 | **How busy is it?** | utilization, occupancy, miles per truck, sales pace | falls first in a recession |
| Price 1 | **What does it charge?** | price per ton, rate per day, price increase in % | pricing power against costs |
| Price 2 | **What lifts or lowers that price?** | mix, surcharges, add-ons, pass-throughs, incentives | how much of the price can disappear |

Revenue = size x busy x price x lift. When a company gives only % changes, the same four are chained as growth rates.
What the four do not explain goes in its own line, **"Mix and everything else"**. It is always shown, never hidden.

Why this is ours: most models stop at volume x price. This one splits each side the way a lender thinks about it, so the
downside case can cut "busy" first, then "price", and leave "size" (and its fixed costs and capex) in place.

## Where each number may come from (best first)
1. **Reported**: in the 10-K or the company's earnings release. The app checks the page and the quote.
2. **Calculated**: worked out from reported numbers (revenue / units). Shows the sum.
3. **Company statement**: from an earnings call or presentation, with link and quote. Not checked by the app, and says so.
4. **Market stand-in**: a government or industry series for the same thing. Marked "estimate".

A number is never made up. If a company does not publish four, the empty places use level 4 and the segment says
"2 of 4 reported". When sources disagree, the higher level wins and the other is listed.

## Industry playbooks
The playbook goes by SEGMENT, not by company: one company can use two. "Seen" = I saw the numbers in a real company's
filing, release or earnings call while researching. "Partly" = some of the four. "To test" = standard for the industry, not yet confirmed.

| Industry | How big | How busy | What it charges | What lifts or lowers it | Status |
|---|---|---|---|---|---|
| Hazardous waste | incinerator and landfill capacity | utilization, landfill tons | incineration price change | waste mix, project work | Seen: Clean Harbors |
| Solid waste | customers, landfill sites | tons, volume % | core price % | yield against core price, surcharges, recycled prices | Partly: Waste Connections |
| Truckload | average trucks | miles per truck, empty miles | revenue per loaded mile | fuel surcharge | Seen: Knight-Swift |
| Less-than-truckload | shipments per day, days | weight per shipment | revenue per hundredweight | fuel surcharge | Seen: XPO |
| Airlines | seat miles | load factor | yield per mile | bags, loyalty and other revenue | Definitions only |
| Shipping | vessels x days | utilization | day rate | share on fixed contracts | To test |
| Cruise | capacity days | occupancy | ticket per passenger day | onboard spending per day | Seen: Norwegian |
| Hotels and casinos | rooms, machines, tables | occupancy, amount bet | room rate, win % | non-gaming spend, promotions | Partly: Red Rock |
| Horse racing machines | machines | amount bet per machine per day | share kept by the house | new-site ramp-up | Partly: Churchill Downs |
| Hospitals | beds or facilities | admissions (adjusted) | revenue per admission | severity, insurer mix | Seen: HCA |
| Behavioral health | beds | patient days | revenue per patient day | state payments, insurer mix | Seen: Acadia |
| Dialysis | centers, treatment days | treatments per day | revenue per treatment | insurer mix, drugs | Seen: DaVita |
| Drugs and devices | products or installed base | procedures, prescriptions | price change % | new products, price erosion | Partly: Teva |
| Equipment rental | fleet at original cost | fleet on rent (utilization) | rental rate % | mix, delivery and fuel fees | Seen: Herc, United Rentals |
| Homebuilding | selling communities | sales per community per month | average selling price | incentives, mix | Seen: Pulte, Green Brick |
| Cement, stone, building materials | plants or capacity | tons sold | price per ton | freight, product mix | Seen: Summit, Eagle |
| Distribution | branches, selling days | volume % | price inflation % | commodity prices, mix | Seen: Builders FirstSource (core and commodity) |
| Packaging | plant capacity or tons | volume % | price % | new products, cost pass-through | Partly: Graphic Packaging |
| Chemicals | capacity | volume % | price % | currency, product mix | Seen: Celanese, Chemours |
| Steel and aluminum | capacity | tons shipped | conversion price per ton | metal pass-through, surcharges | Partly: Kaiser |
| Oil and gas producers | wells | production per day | market price less the local discount | hedges, oil share of output | Partly: SM Energy |
| Pipelines | system capacity or connected wells | throughput | fee per unit | minimum volumes, inflation clauses | Partly: Summit Midstream |
| Power and utilities | customers or plant capacity | use per customer, output | rate per kWh | capacity payments, rate cases, fuel | To test |
| Cable and telecom | homes passed | share that subscribes | revenue per customer | mobile lines, promotions | Partly: Charter |
| TV and outdoor ads | subscribers or displays | occupancy, ad demand | rate per subscriber or display | political years, digital share | Partly: Nexstar, Lamar |
| Software | customers or seats | renewal rate, new bookings | price increase % | cloud move, added products | Partly: OpenText |
| Fund and payment processing | accounts, assets served | transactions, retention | fee per account or on assets | asset prices, added services | Partly: SS&C |
| Contract services | client base | retention, net new business | price increase % | base business volume, one-off events | Seen: Aramark |
| Auto parts | vehicles built by its customers | share of platforms, new business | price change % | cost recoveries, currency, mix | Seen: Dana |
| Vehicles (buses, trucks) | order backlog | units delivered | average price per unit | product mix, tariffs, parts | Seen: Blue Bird |
| Aerospace | aircraft in service | build rates, flight hours | price change % | aftermarket share | Partly: TransDigm |
| Industrial equipment | orders and backlog | volume % | price % | aftermarket share, currency | Partly: Ametek, Ingersoll Rand |
| Food | pounds or cases | volume % | price % | product mix, promotions, commodity pass-through | Seen: Lamb Weston |
| Consumer products | places it is sold | volume % | price % | mix, promotions, currency | Seen: Energizer |
| Restaurants and retail | stores | traffic | average ticket | menu price against mix, digital orders | General guide only |

Anything else: the general version (customers or sites, activity per customer, price %, mix).

## What the research taught me
- **The 10-K is often not enough.** Clean Harbors' price increases, OpenText's renewal rates and Aramark's pricing are in
  earnings releases and calls. The app should fetch the year-end releases from the SEC by itself.
- **The web alone is not enough either.** One call summary gave Clean Harbors' 2025 utilization as 89% INCLUDING its new
  incinerator. The 10-K says 89% is WITHOUT it and 85% with it. That is why filings outrank the web.
- **The four must multiply back to revenue.** Knight-Swift's trucks x revenue per truck gives -2.9% for 2025; it reported -2.8%.
  Herc's 2024 volume (+9.3%) and price (+3.2%) make +12.8%, but it reported +11%: the gap is the "everything else" line.
- **Some companies never split volume and price** (Ametek gives only organic growth). There the app must say so.

## How it works in the app
1. **The app gathers (automatic).** Picks a playbook per segment and downloads the last four year-end earnings releases, and
   the newest one, from the SEC next to the 10-Ks.
2. **Your AI researches (about 5-10 minutes).** One file, one paste. It has the segment's playbook, the filing pages and the
   order to work in: filings first, then calls and presentations, then a second look to disprove its own numbers.
3. **The app checks.** Quote on the page, right year, right segment, units make sense, sources agree, and the four multiply
   back to each year's revenue.
4. **It loops.** If a big segment is still short of 2 + 2, a second file asks only for what is missing and lists what was
   tried. Two rounds at most, then market stand-ins.
5. **It builds.** Four rows per big segment with sources on hover, "Mix and everything else", and a small badge: "4 of 4
   reported". The same rows, as working formulas, in the Excel export, the questionnaire and the downside case.

Segments with several service lines (Clean Harbors) keep their lines; the four numbers go on the line they belong to.

## Build order
1. Playbooks and the picker, with tests
2. Automatic earnings releases, and the research file
3. The checks and the second round
4. The four-row build on screen, in Excel, in the questionnaire and in the downside
5. Trial on ten companies in different industries, comparing the build with what was really reported. The last actual year is
   hidden and projected from the years before, so accuracy is measured, not claimed

## Limits to know
- The app has no paid AI, so the 5-10 minutes happen in your own AI chat, not inside the app.
- "At least 2 + 2" is always shown, but not always all reported. The badge says how many are.
- The GitHub repository is public, so anyone can read the playbooks once they are pushed. To keep them yours, the repository
  has to be private (Streamlit's free plan appears to allow one app from a private repository) or they stay out of GitHub.

## Built 2026-12-30, and what the trial showed
Code: `engine/playbooks.py`, `engine/deep_build.py`, `engine/research.py`; tests in `tests/test_deep_build.py`.
Changed from the plan: the newest quarter's release is not fetched (only full years are used). Market stand-ins come from FRED,
saved in `defaults/`.

Ten companies, real numbers from their releases, 2025 hidden and projected from the years before. Average miss on 2025 growth:
one growth rate per segment 7.5 points, market stand-ins alone 7.9, the company's own numbers 7.1. So the four numbers explain the
past exactly and show where a miss comes from, but they hardly improve a one-year forecast, and stand-ins do not improve it at all.
Ten companies and one year is a small test. No setting was tuned to it.
Not yet tried: a reply from a real AI chat (the numbers were read from the releases by Claude in this project).
