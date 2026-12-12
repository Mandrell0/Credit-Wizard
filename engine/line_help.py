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
