"""Plain-English explanations of income statement and balance sheet lines, shown when hovering over a line's name.

    explain(name, role) -> str

Specific wording is matched first (e.g. "purchased transportation"), then the line's role (debt, accrued, ...).
Written for students who are new to reading a 10-K; each says what the line is and why a lender cares.
"""
from __future__ import annotations

import re

# (pattern on the line's name, explanation); first match wins
BY_NAME = [
    (r"^special items$", "One line for costs the company says will not repeat: restructuring, deal costs, legal "
                         "settlements, impairments. Kept apart from running costs because adjusted EBITDA adds them "
                         "back, and a lender wants to see how often 'one-offs' really happen."),
    (r"^goodwill and intangible", "Goodwill and intangibles together: what the company paid for acquisitions above "
                                  "the value of the physical assets it bought. Neither can be sold to repay debt, so "
                                  "lenders usually look past them."),
    (r"^paid-in capital and other equity", "The money shareholders put in plus gains and losses that skip the income "
                                          "statement (such as currency moves). Together with retained earnings it is "
                                          "the owners' cushion that sits below the lenders."),
    (r"^other operating costs", "Small running costs added together because none is big enough to project on its "
                                "own."),
    (r"purchased transportation", "What the company pays other carriers (outside trucking firms, railroads) to move "
                                  "freight for it. It rises and falls with how much work is handed to others "
                                  "instead of done with its own drivers."),
    (r"fuel.*(operating expenses|supplies)|operating expenses and supplies", "Diesel and other fuel, plus the "
                                  "everyday costs of running terminals and equipment: maintenance, tires, utilities, "
                                  "rent on short-term leases."),
    (r"salaries|wages|employee benefits|compensation", "Pay, overtime, bonuses, health care and retirement costs for "
                                  "employees. Usually the biggest cost for a service business; it moves with hiring, "
                                  "wage rates and how productive each worker is."),
    (r"operating taxes|taxes and licenses", "Taxes that are not on profit: fuel and road-use taxes, vehicle "
                                  "registrations, property taxes and permits."),
    (r"insurance and claims", "The cost of insurance plus claims the company pays itself for accidents, cargo damage "
                              "and workers' injuries. Can jump in a year with a big accident."),
    (r"gains? on (the )?sales? of (property|equipment|assets)", "Profit from selling old trucks, trailers, buildings "
                                  "or land above their value on the books. A negative number here is a gain. It is not "
                                  "a running business, so lenders treat it with care."),
    (r"depreciation|amortization", "The cost of long-lived assets spread over their useful lives (depreciation for "
                                   "trucks and buildings, amortization for intangibles). No cash leaves in the year, "
                                   "which is why EBITDA adds it back."),
    (r"impairment", "A write-down when an asset (often goodwill from an acquisition) is worth less than the books say. "
                    "No cash leaves, but it is a sign a past deal went worse than hoped."),
    (r"restructuring", "Costs of reorganizing: severance, closing sites, ending leases. Companies call them one-offs; "
                       "a lender checks whether they keep coming back."),
    (r"legal|litigation|environmental|settlement", "Costs or reversals for lawsuits and legal or environmental "
                                                   "matters. Usually irregular, so not projected forward."),
    (r"transaction|integration|acquisition", "Costs of buying, selling or spinning off businesses: advisers, lawyers, "
                                             "and combining systems afterwards."),
    (r"extinguishment", "The cost of paying off debt early: call premiums and the write-off of fees still on the "
                        "books. A sign the company refinanced."),
    (r"interest expense", "What the company pays on its debt. The number a lender watches most: can earnings cover "
                          "it comfortably (interest coverage)?"),
    (r"^other income|other \(income\)|other expense", "Gains and losses outside the main business, such as pension "
                          "income, currency moves or investment income. Usually small and unpredictable."),
    (r"income tax", "Tax on the year's profit. Part may be paid later (deferred), so it is not all cash in the year."),
    (r"assets of discontinued", "Assets of businesses being sold or spun off, shown apart until the sale closes. "
                                "They will not be there in future."),
    (r"liabilities of discontinued", "Obligations of businesses being sold or spun off, shown apart until the sale "
                                     "closes. They go with the business."),
    (r"discontinued", "Results of businesses the company has sold or spun off. They will not be there in future, so "
                      "they are left out of projections."),
    (r"^revenue|^net sales|^sales", "Money earned from customers in the year: the top line everything else is "
                                    "measured against."),
    (r"^cash", "Cash in the bank and very short-term investments that can be used right away. The first line a "
               "lender checks for liquidity."),
    (r"receivable", "Money customers owe for work already done, not yet paid. Grows with revenue; if it grows faster, "
                    "customers may be paying more slowly."),
    (r"inventor", "Goods and materials the company holds to sell or use. Ties up cash until sold."),
    (r"^other current assets", "Small short-term assets added together: prepaid expenses, deposits, tax refunds due "
                               "and similar items."),
    (r"property|equipment|ppe|pp&e", "Trucks, trailers, terminals, land and other physical assets, shown after "
                                     "depreciation. New spending on it is capex; it is also what secured lenders can "
                                     "claim."),
    (r"lease assets|right[- ]of[- ]use", "The right to use leased buildings and equipment. It mirrors the lease "
                                         "liabilities: the leases are a debt-like promise to pay."),
    (r"^goodwill", "What the company paid for acquisitions above the fair value of what it bought. It cannot be sold "
                   "on its own and is written down if the deal goes badly."),
    (r"intangible", "Assets you cannot touch, from acquisitions: customer relationships, trade names, technology. They "
                    "are amortized (spread) over their lives."),
    (r"^other long-term assets|^other non.?current assets", "Small long-term assets added together: long-term "
                    "deposits, pension surplus, investments and similar items."),
    (r"accounts payable|^payables", "Money the company owes suppliers for goods and services already received. A "
                                    "source of short-term funding; it moves with costs."),
    (r"accrued", "Costs already incurred but not yet paid: wages earned but not paid, bonuses, interest building up, "
                 "insurance claims."),
    (r"short-term borrowings|current maturities|current portion", "Debt due within the next year. It must be repaid "
                 "or refinanced soon, so lenders check it against cash and available credit."),
    (r"operating lease liabilit", "What the company has promised to pay on its leases, shown like debt. Rating "
                                  "agencies add it to debt in lease-adjusted leverage."),
    (r"^other current liabilities", "Small short-term obligations added together: taxes owed, deposits from "
                                    "customers and similar items."),
    (r"long[- ]term debt", "Bonds, term loans and other borrowings due after more than a year: the heart of a credit "
                           "analysis (leverage, maturities, which debt ranks first)."),
    (r"deferred tax", "Taxes the company will owe later because tax rules let it deduct costs faster than its own "
                      "books do (often on trucks and equipment). Not debt, and usually not paid soon."),
    (r"pension|employee benefit obligation", "What the company still owes for pensions and retiree benefits beyond "
                                             "what its pension fund holds. A debt-like claim if it is large."),
    (r"^other long-term liabilities|^other non.?current liabilities", "Small long-term obligations added together: "
                    "long-term insurance reserves, environmental reserves, uncertain taxes and similar items."),
    (r"paid-in capital|common stock", "Money shareholders paid for their shares when the company issued them."),
    (r"retained earnings|accumulated deficit", "All past profits kept in the company rather than paid out as "
                                               "dividends. It grows each year by net income less dividends."),
    (r"comprehensive (income|loss)", "Gains and losses that skip the income statement, such as currency moves on "
                                     "foreign businesses and some pension changes."),
    (r"treasury", "Shares the company has bought back. It reduces equity."),
    (r"noncontrolling|minority", "The part of subsidiaries owned by outside shareholders."),
]

BY_ROLE = {
    "revenue": "Money earned from customers in the year.",
    "operating_cost": "A cost of running the business day to day.",
    "d_and_a": "The cost of long-lived assets spread over their lives; no cash leaves in the year.",
    "one_off": "A cost the company says will not repeat.",
    "interest": "What the company pays on its debt.",
    "other_income": "Gains and losses outside the main business.",
    "tax": "Tax on the year's profit.",
    "discontinued": "Results of businesses the company no longer owns.",
    "cash": "Cash and very short-term investments.",
    "receivables": "Money customers owe the company.",
    "inventory": "Goods and materials held to sell or use.",
    "other_current_asset": "A short-term asset.",
    "ppe": "Physical assets such as buildings and equipment.",
    "lease_asset": "The right to use leased assets.",
    "goodwill": "The price paid for acquisitions above the value of what was bought.",
    "intangibles": "Assets you cannot touch, such as customer relationships and trade names.",
    "other_asset": "A long-term asset.",
    "payables": "Money the company owes suppliers.",
    "accrued": "Costs incurred but not yet paid.",
    "debt": "Money borrowed that must be repaid.",
    "lease_liability": "What the company has promised to pay on its leases.",
    "deferred_tax": "Tax owed in later years.",
    "pension": "Pension and retiree benefits still owed.",
    "other_liability": "An obligation the company must pay later.",
    "equity": "The owners' share of the company.",
    "retained_earnings": "Past profits kept in the company.",
}


def explain(name: str, role: str = "") -> str:
    for pat, text in BY_NAME:
        if re.search(pat, name, re.I):
            return text
    return BY_ROLE.get(role, "")


# ------------------------------------------------------------ the Revenue build and Cost build lines
# What each line of the builds is, in plain English (shown when hovering over its name, before how it is
# projected). {seg} is the segment's name.

BUILD = [
    (r"^total revenue$", "The company's revenue from all its segments together."),
    (r"^base case total revenue$", "Total revenue in the base case, to compare with the downside case."),
    (r"^other \(the reported total less the segments\)", "The part of the company's reported revenue that is in "
                                                           "no segment (for example sales between segments)."),
    (r"price index$", "How the price moves from year to year, with the newest actual year set at 100. 104 means prices 4% higher."),
    (r"volume index$", "How the amount sold moves from year to year, with the newest actual year set at 100. 104 means 4% more sold."),
    (r"average price$", "What one unit brings in on average: revenue divided by the units."),
    (r"^growth without acquisitions$", "How much {seg} sales grew on their own, leaving out businesses bought or sold. Growth that was bought does not repeat by "
                                       "itself, so the projections start from this."),
    (r"^growth$", "How much {seg} revenue grew (or fell) compared with the year before."),
    (r"^revenue before ", "What customers pay for the service itself, before the surcharge added on top."),
    (r"per hundredweight", "The price charged per 100 pounds of freight (a hundredweight), before fuel surcharges: "
                           "the main measure of pricing for a trucking company. Higher means better pricing."),
    (r"fuel surcharge.*(share|%)|as a share of revenue before",
     "Fuel surcharges as a share of the revenue before them: how much extra customers are billed for fuel. It "
     "moves with diesel prices, not with how much the business does."),
    (r"fuel surcharge", "The extra billed to customers to cover fuel. It rises and falls with diesel prices, not "
                        "with how much freight is moved, so it says little about how the business is doing."),
    (r"pounds per day|tons? per day|tonnage", "The weight of freight moved on an average working day: the main "
                                              "measure of volume, which rises and falls with how busy customers "
                                              "are."),
    (r"shipments per day", "How many shipments are handled on an average working day: a measure of volume."),
    (r"weight per shipment", "The average weight of one shipment. Heavier shipments bring more revenue each but "
                             "can mean a lower price per pound."),
    (r"working days", "The number of days the business ran in the year. Revenue = volume per day × days × price, "
                      "so this turns the daily figures into a year."),
    (r"^revenue: (.+)$", "Revenue from {1}: one part of {seg}'s revenue."),
    (r"adjusted ebitda margin", "Adjusted EBITDA as a share of revenue: how much of each dollar of revenue is left "
                                "as cash earnings before interest, tax and investment. Higher is better for us."),
    (r"^adjusted ebitda$", "Earnings before interest, tax, depreciation and amortization, with the costs the company "
                           "calls one-offs taken out: the earnings figure lenders use for leverage and covenants."),
    (r"operating ratio", "Operating costs as a share of revenue: the standard measure of efficiency for a trucking "
                         "company. Lower is better; 80% means 20 cents of profit on each dollar of revenue."),
    (r"^total costs$", "All the costs above added together."),
    (r"^other adjustments$", "What is left between revenue less the costs above and the company's own adjusted "
                             "EBITDA: items it adds back or leaves out. It makes the build match the 10-K."),
    (r"pension \(income\) expense|pension (income|expense)",
     "The yearly cost (or income) of the company's pension plans: what the promised pensions cost this year, "
     "less what the pension fund earned. It is accounting, not cash paid out by the business."),
    (r"cost of (sales|goods sold|revenue)", "What it costs to make the products or deliver the services sold: "
                                            "materials, labour and running costs tied to sales."),
    (r"selling, general|^sg&a", "Overhead: sales and marketing, head office, management and administration. It "
                                "does not move one for one with sales, so it is where cost cuts often come from."),
    (r"depreciation and amortization", "The cost of trucks, buildings and other long-lived assets spread over the "
                                       "years they are used. It is not cash this year, so EBITDA leaves it out."),
]


def explain_build(name: str, segment: str = "", unit: str = "") -> str:
    """What a line of the Revenue build or Cost build is (one or two plain sentences)."""
    seg = segment or "the segment"
    n = name.strip()
    m = re.match(r"^(.+?),\s*% of revenue$", n, re.I)
    if m:
        what = explain_build(m.group(1), segment, unit)
        return f"The share of {seg}'s revenue spent on {m.group(1).lower()}. " + what
    k = n.lower()
    if re.search(r"against us [a-z]", k):
        side = "volume" if "volume" in k or "price" not in k else "price"
        return (f"How {seg}'s {side} has done next to the whole market's. Above 100 in a past year means it has lost ground since; below 100, that "
                "it has gained.")
    if re.search(r"(^|: )us .*beyond inflation$", k):
        return "How much faster or slower its market's prices have risen than prices in general."
    if re.search(r"(^|: )us [a-z]", k) and unit.endswith("= 100"):
        return f"A government number for the whole US market, used because {seg} does not publish its own."
    if k.endswith("mix and everything else"):
        return "What the four numbers above do not explain: product mix, currency, small lines. It is held level in the projections."
    if k.endswith("mix and extras on top of the price"):
        return "The average price moved by more or less than the price the company gives. The difference is mix, surcharges and added products."
    if re.search(r"(^|: )volume$", k):
        return f"How much {seg} sold: how big it is times how busy it is."
    if re.search(r"(^|: )average price$", k) and unit.endswith("= 100"):
        return f"What {seg} earned for each unit of volume: its price times what lifts or lowers it."
    if n.startswith("Sales between segments"):
        return f"What {seg} sells to the company's other segments, less what it buys from them. It cancels out in the company's total."
    if n == "Sales to outside customers":
        return f"The lines above added up: what {seg} bills its own customers, before sales between segments."
    if n.startswith("of which ") and ", bought in " in n:
        return "The sales this business added in the year it was bought. It is left out of the growth, because growth that was bought does not repeat."
    if n.endswith(": one-off events"):
        return "Work from large one-time events, kept apart so the projections do not repeat it."
    if segment and n.lower() == f"{segment} revenue".lower():
        return f"All the money the {segment} segment brings in from customers in a year."
    for pat, text in BUILD:
        hit = re.search(pat, n, re.I)
        if hit:
            return text.replace("{seg}", seg).replace("{1}", (hit.group(1) or "") if hit.groups() else "")
    text = explain(n)
    if text:
        return text
    m = re.match(r"^(.+) revenue$", n, re.I)
    if m and not segment:
        return f"All the money the {m.group(1)} segment brings in from customers in a year."
    if re.search(r"revenue", n, re.I):
        return f"Part of {seg}'s revenue, as the company reports it."
    return (f"A figure the company reports for {seg}" + (f" (in {unit})" if unit and unit not in ("%",) else "")
            + ", used to build its revenue or costs.")
