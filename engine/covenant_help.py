"""What each covenant means, in plain English: the hover text on the covenant tab.

Every definition lives in DEFINITIONS below, so they are easy to read and edit in one place. Each term on the
tab is matched to a definition by its id first (BY_ID: the ids the reading step and the handbook checklist
use), then by its name (BY_NAME: for terms read from any company's documents, whose names vary). A name that
matches nothing gets no hover text, never a guess.

Written for a student analyst. The category names (Debt, Liens, ...) use the "What it is" text already in
engine/categories.py, so that text is not repeated here.
"""

from __future__ import annotations

import re
from typing import Optional

DEFINITIONS = {
    # ---------------------------------------------------------------- ratio tests (bond and bank)
    "ratio_debt": "Ratio debt test: the company may borrow beyond its fixed baskets only if, counting the new debt, "
                  "it passes a ratio test, usually a fixed charge coverage ratio (FCCR) of at least 2.00x. It is "
                  "checked only when the company borrows (an incurrence test), so on its own it cannot cause a "
                  "default.",
    "ratio_debt_fccr": "Ratio debt test on the fixed charge coverage ratio (FCCR): the company may borrow beyond its "
                       "baskets only if, counting the new debt, EBITDA ÷ fixed charges (mainly interest) is at "
                       "least the limit, usually 2.00x. Checked only when it borrows (an incurrence test).",
    "ratio_debt_leverage": "Ratio debt test on leverage: the company may borrow beyond its baskets only if, counting "
                           "the new debt, debt ÷ EBITDA stays at or below the limit. Checked only when it borrows "
                           "(an incurrence test).",
    "liens_secured_leverage": "Permission to add secured debt (liens) beyond the fixed lien baskets while secured "
                              "leverage, secured debt ÷ EBITDA, stays at or below the level. Secured lenders are "
                              "repaid from the assets first, so this debt ranks ahead of an unsecured bond.",
    "unlimited_rp": "Permission to make unlimited restricted payments (dividends, share buybacks, some "
                    "investments) while total leverage is below the level. Above it, the company can only use "
                    "its baskets and the builder basket.",
    "fccr": "Fixed charge coverage ratio (FCCR): EBITDA ÷ fixed charges (mainly interest). Higher is safer. In a "
            "bond it is usually an incurrence test for new debt; in a bank loan it can be a quarterly "
            "maintenance test.",
    "bank_secured_leverage": "Bank maintenance test: secured debt (usually net of cash) ÷ EBITDA must stay at or "
                             "below the limit at every quarter end. Breaking it is a default on the bank loans.",
    "bank_total_leverage": "Bank maintenance test: total debt (usually net of cash) ÷ EBITDA must stay at or below "
                           "the limit at every quarter end. Breaking it is a default on the bank loans.",
    "bank_interest_coverage": "Bank maintenance test: EBITDA ÷ interest expense must stay at or above the limit at "
                              "every quarter end. Breaking it is a default on the bank loans.",
    "bank_fixed_charge_coverage": "Bank maintenance test: EBITDA (often less capex and cash taxes) ÷ fixed charges "
                                  "(interest, often plus scheduled debt repayments) must stay at or above the limit "
                                  "at every quarter end.",
    "bank_springing": "Springing test: a bank maintenance test that only applies ('springs') when the revolver is "
                      "drawn above a set level at a quarter end. While the revolver is lightly used, it is not "
                      "tested at all.",
    "secured_leverage": "Secured leverage: secured debt (often net of cash) ÷ EBITDA. It measures how much debt "
                        "ranks ahead of unsecured bonds like ours. Lower is safer.",
    "total_leverage": "Total leverage: total debt (often net of cash) ÷ EBITDA, roughly how many years of earnings "
                      "it would take to repay the debt. Lower is safer.",
    "interest_coverage": "Interest coverage: EBITDA ÷ interest expense, how many times earnings cover the "
                         "interest bill. Higher is safer.",
    "cash_netting": "How much cash the company may subtract from debt in this leverage test. With no cap, a large "
                    "cash pile makes leverage look low and lets the company add more secured debt.",
    # ---------------------------------------------------------------- baskets
    "credit_facilities": "Credit facilities basket: the company may borrow up to this amount under its bank loans "
                         "whatever its ratios. That debt is usually secured, so it ranks ahead of an unsecured bond.",
    "general_debt": "General debt basket: a catch-all allowance to borrow up to this amount for any purpose, "
                    "whatever the company's ratios. Often the greater of a dollar amount and a share of EBITDA.",
    "general_liens": "General lien basket: a catch-all allowance to secure debt up to this amount on the company's "
                     "assets, whatever its ratios. Every dollar of it ranks ahead of an unsecured bond.",
    "general_rp": "General restricted payments basket: a catch-all allowance to pay dividends, buy back shares or "
                  "make investments up to this amount, whatever the company's ratios or builder basket.",
    "jv_investments": "Allowance to invest up to this amount in joint ventures and unrestricted subsidiaries. Those "
                      "sit outside the covenants, so value sent there is out of the bondholders' reach.",
    "capital_leases": "Capital lease and purchase money basket: debt to buy, build or lease specific equipment or "
                      "property, up to a cap, usually secured only by that asset.",
    "acquired_debt": "Acquired debt basket: debt that comes along with a company the issuer buys. Often allowed if "
                     "the FCCR does not get worse after the deal.",
    "non_guarantor_debt": "Debt borrowed by subsidiaries that do not guarantee our bond. Those lenders are paid from "
                          "the subsidiary's assets before we are (structural subordination), so it is usually capped.",
    "reclassification": "Reclassification lets the company move debt from one basket to another after the fact "
                        "(for example into ratio debt once EBITDA grows), freeing the first basket up again. "
                        "Stacking lets one borrowing use several baskets at once.",
    # ---------------------------------------------------------------- definitions
    "fccr_definition": "How the indenture calculates the FCCR: which EBITDA (with its add-backs) over which fixed "
                       "charges, usually for the last four quarters, adjusted as if recent deals had already "
                       "happened (pro forma).",
    "fixed_charges_definition": "What counts as fixed charges in the FCCR: mainly interest expense, sometimes plus "
                                "preferred dividends. The less that counts, the better the ratio looks.",
    "rp_builder": "Builder basket (also called cumulative credit or the available amount): room for restricted "
                  "payments that grows over time, usually 50% of net income since the bonds were issued (minus "
                  "100% of losses) plus equity raised.",
    "bank_secured_leverage_definition": "How the credit agreement calculates secured leverage: which debt counts as "
                                        "secured, how much cash may be subtracted, and which EBITDA is used.",
    "bank_total_leverage_definition": "How the credit agreement calculates total leverage: which debt counts, how "
                                      "much cash may be subtracted, and which EBITDA is used.",
    "interest_coverage_definition": "How the credit agreement calculates interest coverage: which EBITDA, and which "
                                    "interest costs count.",
    # ---------------------------------------------------------------- other terms
    "cross_acceleration": "Cross-acceleration: our bond can be made due early only if other debt above a dollar "
                          "threshold is actually accelerated by its lenders. Cross-default is stricter on the "
                          "company: a default on the other debt alone is enough.",
    "change_of_control": "Change of control put: if someone takes control of the company, bondholders can make it "
                         "buy back their bonds, usually at 101% of face value plus accrued interest. A 'double "
                         "trigger' also needs a rating downgrade.",
    "asset_sales": "Asset sale covenant: after selling assets, the company must reinvest the cash or repay debt "
                   "within a set time. Unused proceeds above a threshold must go to an offer to buy back bonds.",
    "fall_away": "Covenant fall-away: most covenants stop applying once the bonds are rated investment grade. With "
                 "a suspension they come back if the rating drops; with a fall-away they are gone for good.",
    "springing_maturity": "Springing maturity: the loan's due date moves earlier ('springs') if other debt, such as "
                          "a bond, is still outstanding above a set amount shortly before that debt matures.",
    "equity_cure": "Equity cure: lets the owners fix a failed bank maintenance test by putting in new equity, which "
                   "counts as extra EBITDA for that test. It can usually be used only a few times.",
    # ---------------------------------------------------------------- the handbook checklist
    "builder_conditions": "What the company must meet to use the builder basket: usually no default, and the "
                          "ability to borrow $1.00 more under the ratio debt test.",
    "builder_dings": "Which other restricted payment baskets, when used, also reduce the room left in the builder "
                     "basket. If they do not, the company can pay out the same room twice.",
    "permitted_investments": "Investments allowed without using restricted payment room: for example in the group's "
                             "own subsidiaries, cash equivalents, and buying companies that join the group.",
    "unrestricted_designation": "The rules for naming a subsidiary unrestricted, taking it outside the covenants: "
                                "the value moved there counts as an investment and must fit within the allowed "
                                "amounts.",
    "jcrew_blocker": "J.Crew blocker: a rule stopping valuable assets, especially intellectual property, being moved "
                     "to unrestricted subsidiaries out of the lenders' reach. Named after J.Crew moving its brand "
                     "rights that way.",
    "equal_and_ratable": "Equal and ratable clause: if the company secures other debt with a lien that is not "
                         "otherwise allowed, it must secure our bond equally at the same time.",
    "incur_and_secure": "'If you can incur it, you can secure it': any debt the company may borrow may also be "
                        "secured, so every debt basket doubles as a lien basket and secured debt is hard to limit.",
    "revolver_fully_drawn": "Whether unused revolver commitments count as debt in the secured leverage test. "
                            "Counting the revolver as fully drawn stops the company using the same room twice.",
    "asset_sale_consideration": "On an asset sale, the company must get at least fair market value, with usually at "
                                "least 75% of the price paid in cash or cash equivalents.",
    "designated_noncash": "Designated non-cash consideration: a capped amount of non-cash payment (such as notes "
                          "or shares) that counts as cash for the 75% cash test.",
    "reinvestment_period": "How long the company has to reinvest asset sale cash in the business or repay debt "
                           "before it must offer the money to bondholders. Usually 365 days.",
    "asset_sale_offer_price": "The price at which the company must offer to buy back bonds with unused asset sale "
                              "cash. Usually par (100%) plus accrued interest.",
    "coc_definition": "The events that count as a change of control: usually someone buying more than 50% of the "
                      "voting stock, a sale of almost everything the company owns, or a liquidation.",
    "permitted_holders": "Permitted holders: owners, usually the private equity sponsor, who can gain or keep "
                         "control without it counting as a change of control.",
    "merger_conditions": "The tests a merger must pass: the surviving company takes on the bonds, there is no "
                         "default, and it could borrow $1.00 of ratio debt or its FCCR gets no worse.",
    "affiliate_thresholds": "Deal sizes above which a transaction with the owners or related companies needs board "
                            "approval, and above a larger size, a fairness opinion from an outside firm.",
    "stopper_exceptions": "The limits on subsidiaries sending cash up to the parent that are still allowed, such as "
                          "those in existing agreements, in an acquired company's debt, or required by law.",
    "reports": "Which financial reports the company must give bondholders and by when: yearly and quarterly "
               "statements (like a 10-K and 10-Q), reports on big events, and often a quarterly call.",
    "reporting_cure": "The grace period, after notice, for the company to deliver late reports before it becomes an "
                      "event of default.",
    "call_schedule": "No-call period and call prices: the years in which the bonds cannot be repaid early (except "
                     "at the make-whole price), then the prices for repaying them, stepping down to par.",
    "make_whole": "Make-whole price: the price to repay the bonds during the no-call period: the payments due up to "
                  "the first call date (and the first call price), discounted at the Treasury rate plus a small "
                  "spread (often 0.50%). It is usually too expensive to use.",
    "equity_claw": "Equity claw: in the first years, the company may repay part of the bonds (often up to 35–40%) "
                   "with money from selling new shares, at par plus the coupon.",
    "clean_up_call": "Clean-up call: once most of the bonds (often 90% or more) have been bought back in an offer, "
                     "the company may repay the rest.",
    "covenant_cure": "The grace period, after notice, for the company to fix a covenant breach before it becomes an "
                     "event of default. Usually 60 days.",
    "ebitda_addbacks": "The costs the covenant EBITDA adds back, such as non-cash charges, restructuring and other "
                       "one-off costs. More add-backs make EBITDA look higher and give more room under every test.",
    "cost_savings": "Cost-savings add-back: expected savings and synergies not yet achieved, added to EBITDA as if "
                    "they had already happened. Usually limited to a set time and often capped.",
    "net_income_exclusions": "Items left out of net income in the covenants, such as one-off gains and losses and "
                             "income of unrestricted subsidiaries not paid up in cash. Net income drives the "
                             "builder basket.",
    "incremental_free_and_clear": "Free-and-clear amount: extra bank debt the company may add under the credit "
                                  "agreement without passing any ratio test.",
    "incremental_ratio": "Ratio-based incremental: extra bank debt allowed as long as leverage (often first-lien "
                         "leverage) stays at or below a level.",
    "mfn": "Most favoured nation (MFN): if new incremental bank loans pay a yield more than a set amount (often "
           "0.50%) above the existing loans, the existing loans' margin rises to close the gap.",
    "ecf_sweep": "Excess cash flow sweep: each year a share of the 'excess cash flow' (often 50%, lower as leverage "
                 "falls) must be used to repay the term loans.",
    "asset_sale_paydown": "Asset sale paydown: cash from asset sales must repay the term loans unless it is "
                          "reinvested in the business within a set time.",
    "bank_coc_default": "Under the bank loans, a change of control is an event of default, so the banks can demand "
                        "repayment straight away.",
    "serta_blocker": "Serta blocker: every lender affected must agree before the loans can be pushed behind new "
                     "debt or the payment order changed. It blocks 'uptiering' deals like Serta's in 2020.",
    "soft_call": "Soft call: a prepayment premium, usually 1%, if the company reprices or refinances its term loans "
                 "at a lower rate soon after closing (often within 6 months).",
}

# The ids the reading step and the handbook checklist use -> a definition above
BY_ID = {
    "bond_ratio_debt_fccr": "ratio_debt_fccr", "bond_ratio_debt_leverage": "ratio_debt_leverage",
    "bond_liens_secured_leverage": "liens_secured_leverage", "bond_unlimited_rp": "unlimited_rp",
    "bank_secured_net_leverage": "bank_secured_leverage", "bank_total_net_leverage": "bank_total_leverage",
    "bank_total_net_leverage_after_fall_away": "bank_total_leverage", "bank_interest_coverage":
    "bank_interest_coverage", "bank_fixed_charge_coverage": "bank_fixed_charge_coverage",
    "bank_springing_test": "bank_springing",
    "jv_unrestricted_investments": "jv_investments", "tla_springing_maturity": "springing_maturity",
    "ratio_debt": "ratio_debt", "cash_netting": "cash_netting",
}
for _k in DEFINITIONS:             # every other id is the definition's own key (e.g. "make_whole")
    BY_ID.setdefault(_k, _k)

# Terms read from any company's documents: their names vary, so they are matched by words. More specific
# patterns come first; a name that matches none gets no hover text.
BY_NAME = [
    (r"j\.?\s?crew", "jcrew_blocker"),
    (r"serta|uptier", "serta_blocker"),
    (r"\bmfn\b|most[- ]favou?red", "mfn"),
    (r"soft call", "soft_call"),
    (r"make[- ]whole", "make_whole"),
    (r"equity claw|claw[- ]?back", "equity_claw"),
    (r"clean[- ]up call", "clean_up_call"),
    (r"no[- ]call|call (schedule|prices)|redemption prices", "call_schedule"),
    (r"springing maturity", "springing_maturity"),
    (r"springing", "bank_springing"),
    (r"equity cure", "equity_cure"),
    (r"cross[- ](acceleration|default)", "cross_acceleration"),
    (r"fall[- ]?away|covenant suspension", "fall_away"),
    (r"permitted holders", "permitted_holders"),
    (r"change of control is a default", "bank_coc_default"),
    (r"what counts as a change of control", "coc_definition"),
    (r"change of control", "change_of_control"),
    (r"excess cash flow", "ecf_sweep"),
    (r"asset sale paydown", "asset_sale_paydown"),
    (r"time to reinvest|reinvestment period", "reinvestment_period"),
    (r"designated non-?cash|non-?cash consideration", "designated_noncash"),
    (r"asset sale offer|offer price for bonds", "asset_sale_offer_price"),
    (r"asset sale|disposition", "asset_sales"),
    (r"free[- ]and[- ]clear", "incremental_free_and_clear"),
    (r"ratio[- ]based incremental", "incremental_ratio"),
    (r"equal and ratable", "equal_and_ratable"),
    (r"incur it.{0,10}secure it", "incur_and_secure"),
    (r"fully drawn", "revolver_fully_drawn"),
    (r"cash taken off|cash netting|netted cash", "cash_netting"),
    (r"conditions for using the builder", "builder_conditions"),
    (r"use up the builder", "builder_dings"),
    (r"builder|cumulative credit|available amount", "rp_builder"),
    (r"permitted investments", "permitted_investments"),
    (r"making a subsidiary unrestricted|unrestricted (subsidiary )?designation", "unrestricted_designation"),
    (r"joint venture", "jv_investments"),
    (r"unlimited (restricted payments|dividends)", "unlimited_rp"),
    (r"general (restricted payments?|rp) basket", "general_rp"),
    (r"general lien", "general_liens"),
    (r"general (debt|indebtedness) basket", "general_debt"),
    (r"credit facilit", "credit_facilities"),
    (r"capital lease|purchase money", "capital_leases"),
    (r"acquired debt", "acquired_debt"),
    (r"non-?guarantor", "non_guarantor_debt"),
    (r"reclassification|stacking", "reclassification"),
    (r"cost[- ]savings?|synerg", "cost_savings"),
    (r"ebitda add-?backs?", "ebitda_addbacks"),
    (r"net income exclusions", "net_income_exclusions"),
    (r"what fixed charges include", "fixed_charges_definition"),
    (r"how the fccr is calculated", "fccr_definition"),
    (r"banks' secured leverage is calculated", "bank_secured_leverage_definition"),
    (r"banks' total leverage is calculated", "bank_total_leverage_definition"),
    (r"banks' interest coverage is calculated", "interest_coverage_definition"),
    (r"merger", "merger_conditions"),
    (r"approval thresholds", "affiliate_thresholds"),
    (r"restrictions allowed", "stopper_exceptions"),
    (r"time to cure late reports", "reporting_cure"),
    (r"reports and deadlines", "reports"),
    (r"time to cure a covenant breach", "covenant_cure"),
    (r"ratio debt test", "ratio_debt"),
    (r"extra secured debt|liens test", "liens_secured_leverage"),
    (r"fixed charge coverage|\bfccr\b", "fccr"),
    (r"(secured|first[- ]lien) (net )?leverage", "secured_leverage"),
    (r"(total|net) leverage", "total_leverage"),
    (r"interest coverage", "interest_coverage"),
]
_BY_NAME = [(re.compile(p, re.IGNORECASE), k) for p, k in BY_NAME]


def define(name: str, key: str = "") -> Optional[str]:
    """The plain-English definition of a covenant term (by its id, then its name), or None if nothing matches."""
    if key and BY_ID.get(key) in DEFINITIONS:
        return DEFINITIONS[BY_ID[key]]
    for pattern, k in _BY_NAME:
        if pattern.search(name or ""):
            return DEFINITIONS[k]
    return None
