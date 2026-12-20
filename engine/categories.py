"""Milestone 8: the covenants sorted into the categories of *Leveraged Finance 101: A Covenant Handbook*
(Simpson Thacher, 2022), each judged against the handbook's typical terms, plus a one-line-per-category scorecard.

Every category has the same four parts: what it is (plain English), what our documents say (each term with its
page and quote), how it compares with typical, and what it means for us (our numbers where the app computes
them). The explanations are written in our own words; "p." numbers point to the handbook's printed pages.

Nothing here is company-specific. Terms are placed by what they are (kind, family, id, name), so terms read
from any company's documents land in the right category. A term the app does not read yet shows
"Not checked yet"; a standard bondholder protection that was looked for and not found shows
"Not found: the bond may be exposed".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import calculations as calc
from . import covenant_help
from . import flags
from .explain import money, times

# Verdicts, from best to worst for us. Each has a colour for the screen.
TIGHTER, STANDARD, INFO, UNCHECKED, LOOSER, EXPOSED = (
    "Tighter than typical", "Standard", "For information", "Not checked yet", "Looser than typical",
    "Not found: the bond may be exposed")
COLOUR = {TIGHTER: flags.GREEN, STANDARD: flags.GREEN, INFO: "", UNCHECKED: flags.NA, LOOSER: flags.YELLOW,
          EXPOSED: flags.RED}
UNCHECKED_TIP = ("The app does not read this term yet. It is added in the next update; after that each document "
                 "is read once more through your AI chat.")
BEYOND = "Not covered by the handbook"

BOND, BANK, OTHER = "The bond (indenture)", "The bank loans (credit agreements)", "Other (beyond the handbook)"


@dataclass
class Item:
    """One term inside a category."""
    name: str
    says: str                       # what our documents say, in plain English
    verdict: str
    typical: str = ""               # the handbook's typical term (or why it has none)
    sources: list = field(default_factory=list)
    numbers: str = ""               # our numbers, where the app computes them
    colour: Optional[str] = None    # overrides the verdict's colour (e.g. a test that breaks)
    key: str = ""                   # the term's id, to find its plain-English definition (engine/covenant_help.py)

    @property
    def color(self) -> str:
        return self.colour if self.colour is not None else COLOUR[self.verdict]

    @property
    def definition(self) -> Optional[str]:
        """What this covenant is, for the hover on its name (None when the name matches no definition)."""
        return covenant_help.define(self.name, self.key)

    @property
    def where(self) -> str:
        out = []
        for s in self.sources:
            out.append(f"{s.document}" + (f", p.{s.page}" if s.page else "") + (f", {s.section}" if s.section else ""))
        return "; ".join(dict.fromkeys(out))

    @property
    def quote(self) -> str:
        return " … ".join(dict.fromkeys(f"“{s.quote}”" for s in self.sources if s.quote))


@dataclass
class Category:
    id: str
    name: str
    group: str
    what: str                       # what it is, in plain English
    pages: str                      # handbook pages
    items: list = field(default_factory=list)
    meaning: list = field(default_factory=list)     # what it means for us (sentences)

    @property
    def checked(self) -> list:
        return [i for i in self.items if i.verdict != UNCHECKED]

    @property
    def verdict(self) -> str:
        v = {i.verdict for i in self.items}
        if EXPOSED in v:
            return EXPOSED
        if LOOSER in v:
            return LOOSER
        if not self.checked:
            return UNCHECKED
        if TIGHTER in v and STANDARD not in v:
            return TIGHTER
        if v & {STANDARD, TIGHTER}:
            return STANDARD
        return INFO

    @property
    def color(self) -> str:
        if any(i.colour == flags.RED for i in self.items):
            return flags.RED
        return COLOUR[self.verdict]

    @property
    def summary(self) -> str:
        """One line for the scorecard."""
        if not self.checked:
            return "Not read from the documents yet."
        worst = [i for i in self.items if i.verdict in (EXPOSED, LOOSER)]
        pick = worst[0] if worst else next((i for i in self.items if i.verdict in (STANDARD, TIGHTER)),
                                           self.checked[0])
        return f"{pick.name}: {pick.says}"


# ----------------------------------------------------------------- the categories, in the handbook's order

CATEGORIES = [
    ("debt", "Debt", BOND, "7–11",
     "Limits how much more the company can borrow. Like most bond covenants it is checked only when the company "
     "actually borrows, never every quarter, so on its own it cannot cause a default. The company may borrow if "
     "it passes a ratio test ('ratio debt'), and also through a list of fixed allowances ('baskets')."),
    ("liens", "Liens (secured debt)", BOND, "12–13",
     "Limits how much debt can be secured on the company's assets. Secured lenders are repaid first from those "
     "assets in a bankruptcy, so every dollar of secured debt ranks ahead of an unsecured bond like ours."),
    ("rp", "Restricted payments and investments", BOND, "4–7",
     "Limits cash leaving the group: dividends, share buybacks, repaying junior debt early, and investments "
     "outside the group. Money that leaves is no longer there to pay us. The company builds up room over time "
     "(the 'builder basket'), and also has fixed allowances."),
    ("unrestricted", "Unrestricted subsidiaries", BOND, "2–3, 29",
     "The company can name some subsidiaries 'unrestricted'. They sit outside the covenants, and assets moved "
     "into them are out of reach of the group's creditors. In the J.Crew case, valuable brand rights were moved "
     "this way, away from the lenders."),
    ("asset_sales", "Asset sales", BOND, "15–17",
     "Does not stop asset sales, but makes the company get a fair price, mostly in cash, and then reinvest the "
     "money in the business or repay debt within a set time. If it does neither, it must offer to buy back bonds."),
    ("coc", "Change of control", BOND, "14–15",
     "If someone takes over the company, bondholders can sell their bonds back to it, usually at 101% of face "
     "value. We lent to these owners and managers, so we get a way out if they change."),
    ("mergers", "Mergers", BOND, "22–23",
     "A merger, or a sale of almost everything the company owns, is allowed only if the company left over takes "
     "on our bonds, is not in default and is healthy enough: it could still borrow under the ratio test, or the "
     "ratio gets no worse."),
    ("affiliates", "Affiliate transactions", BOND, "17–18",
     "Deals with the owners or related companies must be on the same terms as with an outsider; larger ones need "
     "board approval, sometimes an outside fairness opinion. This stops value leaking out to the owners."),
    ("stoppers", "Limits on cash moving up from subsidiaries", BOND, "18–19",
     "Stops the company agreeing to rules that would block its subsidiaries from sending cash up to the parent, "
     "which is where our interest is paid from."),
    ("reporting", "Reporting", BOND, "19–21",
     "The company must give bondholders yearly and quarterly financial reports (like a 10-K and 10-Q), reports "
     "on big events, and usually a quarterly call with management. Without them we cannot follow the company."),
    ("call", "Call protection", BOND, "23–24",
     "When the company may repay our bonds early, and at what price. Early repayment hurts us when rates have "
     "fallen, so bonds usually cannot be called for some years, or only at a high 'make-whole' price."),
    ("eod", "Events of default and fall-away", BOND, "21",
     "What counts as a default on our bond (for example other debt being accelerated), how long the company has "
     "to fix a breach, and whether the covenants disappear if the company becomes investment grade."),
    ("definitions", "EBITDA and net income definitions", BOND, "25–27",
     "The covenant ratios use the documents' own EBITDA, which adds back many costs. The more that can be added "
     "back, the higher EBITDA looks and the more room the company has under every test."),
    ("bank_tests", "Maintenance tests", BANK, "30",
     "Bank loans (the revolver and term loan A) are checked every quarter. Failing one is a default on those "
     "loans, which can spread to our bond. They are usually the first warning sign."),
    ("incremental", "Incremental debt and MFN", BANK, "33–34",
     "Lets the company add more bank debt under the same agreement, usually ranking equally with the existing "
     "secured loans, so ahead of us. 'Most favoured nation' (MFN) lets the existing lenders' pricing rise if "
     "new debt pays more."),
    ("paydowns", "Mandatory paydowns", BANK, "37–38",
     "Each year the banks take part of the 'excess cash flow', and the proceeds of asset sales, to pay down "
     "their loans. That shrinks the debt ranking ahead of us."),
    ("bank_coc", "Change of control (bank loans)", BANK, "36",
     "For bank loans a change of control is a default, so the loans are normally repaid. That cash need "
     "competes with our 101% put."),
    ("serta", "Serta-type uptiering", OTHER, "",
     "A majority of lenders agree with the company to put new debt ahead of the other lenders (Serta, 2020). The "
     "protection is a rule that every lender affected must agree before anyone is pushed behind."),
    ("other", "Other terms", OTHER, "",
     "Terms that matter but do not fit the handbook's categories, or matter less to us."),
]

# The handbook checklist: terms read with the newer reading instructions (Milestone 8, step c).
# (category, id, name, typical per the handbook). The id is what the reading step returns.
PENDING = [
    ("debt", "capital_leases", "Capital lease and purchase money basket", "A fixed dollar cap (p.9)."),
    ("debt", "acquired_debt", "Acquired debt basket", "Often allowed if the FCCR does not get worse (p.9)."),
    ("debt", "non_guarantor_debt", "Debt at non-guarantor subsidiaries", "Ranks ahead of us at that subsidiary, so "
                                                                        "usually capped (p.9)."),
    ("debt", "reclassification", "Reclassification and stacking", "Almost every indenture lets debt be moved "
                                                                   "between baskets; stacking is increasingly "
                                                                   "common (p.10–11)."),
    ("liens", "equal_and_ratable", "Equal and ratable clause", "Other debt may be secured only if our bond is "
                                                               "secured equally (p.12)."),
    ("liens", "incur_and_secure", "'If you can incur it, you can secure it'", "The bank-debt lien should be tied "
                                                                              "to the bank-debt basket, so secured "
                                                                              "debt can be measured (p.13)."),
    ("liens", "revolver_fully_drawn", "Revolver counted as fully drawn", "Usually yes in the secured leverage "
                                                                         "test (p.13)."),
    ("rp", "builder_conditions", "Conditions for using the builder", "No default, and the company could borrow "
                                                                     "$1.00 under the ratio test (p.5)."),
    ("rp", "builder_dings", "Baskets that use up the builder", "Baskets that send cash to shareholders, such as "
                                                               "the general payments basket, usually reduce it "
                                                               "(p.6)."),
    ("rp", "permitted_investments", "Permitted investments", "Includes unlimited acquisitions if the target "
                                                             "joins the group (p.6–7)."),
    ("unrestricted", "unrestricted_designation", "Making a subsidiary unrestricted", "Rare; dealings with them "
                                                                                     "must fit the covenants as "
                                                                                     "if with outsiders, and their "
                                                                                     "income counts only when paid "
                                                                                     "up in cash (p.3)."),
    ("unrestricted", "jcrew_blocker", "J.Crew blocker", "No rule in the handbook; it notes closer scrutiny after "
                                                        "J.Crew (p.29)."),
    ("asset_sales", "asset_sale_consideration", "Fair value and 75% cash", "Fair market value, with at least 75% "
                                                                          "in cash (p.16)."),
    ("asset_sales", "designated_noncash", "Non-cash consideration counted as cash", "A capped 'designated "
                                                                                     "non-cash' allowance (p.16)."),
    ("asset_sales", "reinvestment_period", "Time to reinvest or repay", "365 days (p.16)."),
    ("asset_sales", "asset_sale_offer_price", "Offer price for bonds", "Par plus accrued interest (p.17)."),
    ("coc", "coc_definition", "What counts as a change of control", "50% of the voting stock (35% for widely held "
                                                                    "public companies), a merger, a sale of almost "
                                                                    "everything, or a liquidation (p.14)."),
    ("coc", "permitted_holders", "Permitted holders", "Existing controlling owners (e.g. a sponsor) are usually "
                                                      "carved out (p.14)."),
    ("mergers", "merger_conditions", "Conditions for a merger", "Successor takes on the bonds, no default, and "
                                                                "$1.00 of ratio debt or FCCR no worse (p.22)."),
    ("affiliates", "affiliate_thresholds", "Approval thresholds", "Board approval above a set size; a fairness "
                                                                  "opinion above a larger one, now often dropped "
                                                                  "(p.17–18)."),
    ("stoppers", "stopper_exceptions", "Restrictions allowed", "Existing agreements, acquired companies, law and "
                                                               "other permitted debt (p.19)."),
    ("reporting", "reports", "Reports and deadlines", "10-K, 10-Q and 8-K equivalents and quarterly calls (p.20)."),
    ("reporting", "reporting_cure", "Time to cure late reports", "60 days for most breaches; sometimes 90 for "
                                                                 "reporting (p.21)."),
    ("call", "call_schedule", "No-call period and call prices", "10-year bonds: 5 years no-call, then par + half "
                                                                "the coupon, falling to par 2 years before "
                                                                "maturity; 8-year: 3 years (p.23)."),
    ("call", "make_whole", "Make-whole price", "Treasury rate + 0.50% (p.23)."),
    ("call", "equity_claw", "Equity claw", "35–40% of the bonds, within 3 years, at par + the coupon; 60–65% must "
                                           "stay outstanding (p.23–24)."),
    ("call", "clean_up_call", "Clean-up call", "Allowed once 90% or more of the bonds have been tendered (p.24)."),
    ("eod", "covenant_cure", "Time to cure a covenant breach", "60 days (p.21)."),
    ("definitions", "ebitda_addbacks", "EBITDA add-backs", "Non-cash charges are added back; cash one-offs are "
                                                           "often capped (p.26)."),
    ("definitions", "cost_savings", "Cost-savings add-back", "Savings must happen within 12–18 months, with a cap "
                                                             "(p.26)."),
    ("definitions", "net_income_exclusions", "Net income exclusions", "Income of unrestricted subsidiaries "
                                                                      "(unless paid in cash), one-off gains and "
                                                                      "losses, gains and losses on asset sales "
                                                                      "(p.25)."),
    ("incremental", "incremental_free_and_clear", "Free-and-clear amount", "A fixed amount, often linked to EBITDA "
                                                                           "at closing (p.33)."),
    ("incremental", "incremental_ratio", "Ratio-based incremental", "More pari passu debt while first-lien "
                                                                    "leverage is no higher than at closing (p.33)."),
    ("incremental", "mfn", "MFN", "50 basis points, often for a limited time (p.33)."),
    ("paydowns", "ecf_sweep", "Excess cash flow sweep", "50–75%, lower as leverage falls (p.37)."),
    ("paydowns", "asset_sale_paydown", "Asset sale paydown", "100% of net proceeds, unless reinvested within "
                                                             "12–18 months (p.38)."),
    ("bank_coc", "bank_coc_default", "Change of control is a default", "Yes, an immediate event of default (p.36)."),
    ("serta", "serta_blocker", "Serta blocker", BEYOND + "."),
    ("other", "soft_call", "Bank soft call", "1% if term loans are repriced within about 6 months (p.37). It "
                                             "protects the banks, not us."),
]
PENDING_IDS = {tid: (cid, name, typical) for cid, tid, name, typical in PENDING}
VERDICT_OF = {"tighter": TIGHTER, "standard": STANDARD, "looser": LOOSER, "not_comparable": INFO}
MISSING_IS_WEAKER = {"jcrew_blocker", "serta_blocker"}      # not finding these leaves us less protected
BANK_TYPES = ("revolver", "term_loan")


def _lc(name: str) -> str:
    """'Equity claw' -> 'equity claw', but 'J.Crew blocker' and 'MFN' stay as they are."""
    if name.split(" ")[0] in ("Serta", "J.Crew"):        # names stay capitalised
        return name
    return name[0].lower() + name[1:] if len(name) > 1 and name[1].islower() else name


# Where saved terms go, by id (anything else is placed by its name)
BASKET_HOME = {"credit_facilities": "debt", "general_debt": "debt", "general_liens": "liens", "general_rp": "rp",
               "jv_unrestricted_investments": "unrestricted"}
DEFINITION_HOME = {"fccr_definition": "debt", "fixed_charges_definition": "debt", "rp_builder": "rp",
                   "bank_secured_leverage_definition": "bank_tests", "bank_total_leverage_definition": "bank_tests",
                   "interest_coverage_definition": "bank_tests"}
OTHER_HOME = {"cross_acceleration": "eod", "change_of_control": "coc", "asset_sales": "asset_sales",
              "fall_away": "eod", "equity_cure": "bank_tests"}
DEFINITION_NAMES = {"fccr_definition": "How the FCCR is calculated", "fixed_charges_definition": "What fixed charges "
                    "include", "rp_builder": "Builder basket", "bank_secured_leverage_definition": "How the banks' "
                    "secured leverage is calculated", "bank_total_leverage_definition": "How the banks' total "
                    "leverage is calculated", "interest_coverage_definition": "How the banks' interest coverage is "
                    "calculated"}
# Standard bondholder protections: if looked for and not found, the bond may be exposed
MUST_HAVE = {"change_of_control": "coc", "cross_acceleration": "eod", "asset_sales": "asset_sales"}


def _home_by_name(name: str) -> str:
    n = name.lower()
    for words, cat in ((r"springing maturity|maintenance|equity cure", "bank_tests"),
                       (r"lien|secured", "liens"), (r"unrestricted|joint venture", "unrestricted"),
                       (r"restricted payment|dividend|buyback|repurchase|investment", "rp"),
                       (r"asset sale|disposition", "asset_sales"), (r"change of control", "coc"),
                       (r"merger|consolidation", "mergers"), (r"affiliate", "affiliates"),
                       (r"redemption|call|make-whole|claw", "call"), (r"report", "reporting"),
                       (r"default|acceleration|fall-away|suspension", "eod"), (r"ebitda|net income", "definitions"),
                       (r"incremental|mfn|most favou?red", "incremental"), (r"excess cash flow|prepayment", "paydowns"),
                       (r"debt|indebtedness|borrow", "debt")):
        if re.search(words, n):
            return cat
    return "other"


def _covenant_home(c) -> str:
    bank = not c.is_our_bond and not str(c.document).startswith("indenture")
    if c.kind in ("maintenance", "springing") or (bank and c.kind == "incurrence"):
        return "bank_tests"
    if c.kind == "permission":
        if c.family == "secured_leverage":
            return "liens"
        if re.search(r"restricted|payment|dividend", (c.name + " " + c.id).lower()) or c.family == "total_leverage":
            return "rp"
    return "debt"


def _pct_ebitda(amount: Optional[float], ebitda: Optional[float]) -> str:
    return f" ({amount / ebitda * 100:.0f}% of LTM EBITDA)" if amount and ebitda else ""


# ----------------------------------------------------------------- our numbers for a ratio covenant

def _ltm_key(s) -> Optional[str]:
    return "LTM" if "LTM" in s.periods else (s.periods[0] if s.periods else None)


def _values(s, c) -> dict:
    out = {}
    for k in s.periods:
        pdata = s.pdata.get(k)
        if pdata is None:
            continue
        v, _, _ = calc.ratio_value(c.family, pdata, pdata.ebitda.get(s.bases.get(k)), c.cash_cap)
        out[k] = v
    return out


def ratio_numbers(c, scenarios: list) -> tuple:
    """(text, colour) for a ratio covenant: LTM value, and the worst projected year in each scenario."""
    if not scenarios or not c.active:
        return "", None
    op = "≥" if c.direction == "min" else ("<" if c.strict else "≤")
    worst_colour, parts = flags.GREEN, []
    s0 = scenarios[0]
    lk = _ltm_key(s0)
    v0 = _values(s0, c).get(lk) if lk else None
    head = f"{lk} {times(v0)} (needs {op} {c.limit:.2f}x)" if v0 is not None else f"Limit {op} {c.limit:.2f}x"
    for s in scenarios:
        vals = {k: v for k, v in _values(s, c).items() if v is not None and k.endswith("P")}
        if not vals:
            continue
        k = min(vals, key=vals.get) if c.direction == "min" else max(vals, key=vals.get)
        v = vals[k]
        if c.kind == "permission":
            open_years = sum(1 for x in vals.values() if not flags.breaches(x, c.limit, c.direction, c.strict))
            parts.append(f"{s.name}: allowed in {open_years} of {len(vals)} projected years")
        else:
            col = flags.covenant_color(v, c.limit, c.direction, c.strict)
            if col == flags.RED or (col == flags.YELLOW and worst_colour == flags.GREEN):
                worst_colour = col
            parts.append(f"{s.name}: {'lowest' if c.direction == 'min' else 'highest'} {times(v)} ({k})"
                         + (" BREAKS the limit" if col == flags.RED else " close to the limit" if col == flags.YELLOW
                            else ""))
    if c.kind == "permission":
        now = "allowed now" if v0 is not None and not flags.breaches(v0, c.limit, c.direction, c.strict) else \
              "not allowed now" if v0 is not None else ""
        return f"{head}{': ' + now if now else ''}. " + "; ".join(parts) + ("." if parts else ""), None
    return f"{head}. " + "; ".join(parts) + ("." if parts else ""), worst_colour


def credit_fccr_lines(scenarios: list) -> tuple:
    """(sentence, colour): CREDIT's own FCCR lines, above 1.50x in the base case and 1.25x in the downside."""
    parts, colour = [], flags.GREEN
    for s in scenarios:
        vals = {k: s.fccr[k]["credit"].value for k in s.periods if k.endswith("P") and k in s.fccr
                and s.fccr[k]["credit"].value is not None}
        if not vals:
            continue
        k = min(vals, key=vals.get)
        line = flags.FCCR_BANDS.get(s.kind, flags.FCCR_BANDS["base"])[0]
        ok = vals[k] >= line
        if not ok:
            colour = flags.RED
        parts.append(f"{s.name} lowest {times(vals[k])} in {k} (CREDIT needs above {line:.2f}x: "
                     f"{'passes' if ok else 'FAILS'})")
    if not parts:
        return "", None
    return "Your FCCR, (EBITDA − capex) ÷ interest: " + "; ".join(parts) + ".", colour


# ----------------------------------------------------------------- building the categories

def build(terms, result, read_new: bool = False) -> list:
    """The categories with their items, filled from the terms and the results. read_new: the documents were read
    with the instructions that look for the newer terms (step c); until then those terms show 'Not checked yet'."""
    cats = {cid: Category(cid, name, group, what, pages) for cid, name, group, pages, what in CATEGORIES}
    scen = list(result.scenarios) if result else []
    s0 = scen[0] if scen else None
    lk = _ltm_key(s0) if s0 else None
    ltm_ebitda = s0.pdata[lk].ebitda.get(s0.bases.get(lk)) if s0 and lk in s0.pdata else None

    # ratio covenants and permissions
    for c in terms.covenants:
        home = _covenant_home(c)
        nums, colour = ratio_numbers(c, scen)
        op = "at least" if c.direction == "min" else ("below" if c.strict else "at most")
        says = f"{op[0].upper() + op[1:]} {c.limit:.2f}x, {terms.from_documents(c)}."
        if not c.active:
            cats[home].items.append(Item(c.name, says + f" Not in force yet: {c.inactive_reason}", INFO,
                                         BEYOND if home != "bank_tests" else "", [c.source], key=c.id))
            continue
        if home == "debt" and c.family == "coverage":
            verdict = STANDARD if abs(c.limit - 2.0) < 1e-9 else (TIGHTER if c.limit > 2.0 else LOOSER)
            typical = "Ratio debt at an FCCR of at least 2.00x (p.8)."
        elif home == "debt":
            verdict, typical = INFO, "Most deals use an FCCR of 2.00x; a few industries use leverage instead (p.8)."
        elif home == "bank_tests":
            verdict, typical = STANDARD, "Revolvers and term loan A have quarterly maintenance tests (p.30)."
        elif home == "liens":
            verdict, typical = STANDARD, "Some deals let secured debt grow while secured leverage stays below a " \
                                         "level (p.12)."
        else:
            verdict, typical = STANDARD, "Many deals allow unlimited payments while leverage is below a level (p.6)."
        cats[home].items.append(Item(c.name, says, verdict, typical, [c.source], nums,
                                     flags.RED if colour == flags.RED else None, key=c.id))
        if home == "liens":
            if c.cash_cap is None:
                cats["liens"].items.append(Item(
                    "Cash taken off the debt", "All cash can be netted from secured debt in this test, with no cap.",
                    LOOSER, "A cap on netted cash; with no cap, secured debt capacity is hard to predict (p.13).",
                    [c.source], key="cash_netting"))
            else:
                cats["liens"].items.append(Item("Cash taken off the debt", f"At most {money(c.cash_cap)} of cash "
                                                "can be netted.", STANDARD, "A cap on netted cash (p.13).",
                                                [c.source], key="cash_netting"))

    # baskets
    for b in terms.baskets.values():
        home = BASKET_HOME.get(b.id) or _home_by_name(b.name)
        size = b.size(ltm_ebitda)
        grows = "; grows with EBITDA" if b.ebitda_pct else ""
        says = f"{b.formula_text[:1].upper()}{b.formula_text[1:]} = {money(size)} today"                f"{_pct_ebitda(size, ltm_ebitda)}{grows}."
        verdict, typical = INFO, "A negotiated amount; the handbook gives no typical size."
        if b.id == "credit_facilities":
            typical = "Sized for the bank loans, including their accordion; can be secured, so it ranks ahead of " \
                      "us (p.9–10)."
            says += " Can be secured." if b.can_be_secured else ""
        elif b.id == "general_debt":
            verdict = LOOSER if b.can_be_secured else STANDARD
            typical = "Usable for anything; some deals also let it be secured (p.10, 12)."
            says += " Can also be secured." if b.can_be_secured else " Cannot be secured on its own."
        cats[home].items.append(Item(b.name, says, verdict, typical, [b.source], key=b.id))

    # definitions
    for d in terms.definitions.values():
        home = DEFINITION_HOME.get(d.id) or _home_by_name(d.name)
        verdict, typical = INFO, ""
        if d.id == "rp_builder":
            text = d.text.lower()
            verdict = STANDARD if "50%" in text else INFO
            typical = "50% of net income since the bonds were issued, minus 100% of losses, plus equity raised (p.5)."
        name = DEFINITION_NAMES.get(d.id, d.name) if d.name in ("", d.id) else d.name
        cats[home].items.append(Item(name, d.text, verdict, typical, [d.source], key=d.id))

    # other terms
    for o in terms.other_terms.values():
        home = OTHER_HOME.get(o.id) or ("bank_tests" if "springing_maturity" in o.id else _home_by_name(o.name))
        verdict, typical = INFO, BEYOND if home in ("eod", "other") else ""
        says = o.text + (f" ({money(o.amount)} is {o.amount / ltm_ebitda * 100:.0f}% of LTM EBITDA.)"
                         if o.amount and ltm_ebitda else "")
        if o.id == "change_of_control":
            t = o.text.lower()
            double = bool(re.search(r"rating", t))
            verdict = LOOSER if double else STANDARD
            typical = "A 101% put on any change of control. A 'double trigger' (also needing a rating downgrade) " \
                      "favours the company (p.14–15)."
        elif o.id == "asset_sales":
            typical = "A negotiated threshold before an offer to bondholders is needed (p.17)."
        elif o.id == "cross_acceleration":
            typical = BEYOND + "; cross-acceleration (not cross-default) is usual for bonds."
        elif o.id == "fall_away":
            typical = BEYOND + "."
        cats[home].items.append(Item(o.name, says, verdict, typical, [o.source], key=o.id))

    # standard protections looked for and not found
    for oid, home in MUST_HAVE.items():
        if oid not in terms.other_terms:
            cats[home].items.insert(0, Item(cats[home].name, "Not found in the documents.", EXPOSED,
                                            "Every high yield bond has one (p." + cats[home].pages + ").", key=oid))
    if not any(_covenant_home(c) == "debt" for c in terms.covenants):
        cats["debt"].items.insert(0, Item("Ratio debt test", "Not found in the documents.", EXPOSED,
                                          "Ratio debt at an FCCR of at least 2.00x (p.8).", key="ratio_debt"))

    # the handbook checklist: read terms, or why a term is blank
    docs = getattr(terms, "documents", {}) or {}
    has_bank = any((d or {}).get("type") in BANK_TYPES for d in docs.values())
    read = getattr(terms, "handbook_read", False)
    found = {}
    for h in getattr(terms, "handbook_terms", []):
        found.setdefault(h.id, []).append(h)
    for cid, tid, name, typical in PENDING:
        if any(i.name == name for i in cats[cid].items):
            continue
        for h in found.get(tid, []):
            many = len(found[tid]) > 1
            label = (docs.get(h.document) or {}).get("label", h.document)
            cats[cid].items.append(Item(f"{name} ({label})" if many and label else name, h.text,
                                        VERDICT_OF.get(h.comparison, INFO), typical, [h.source], key=tid))
        if tid in found:
            continue
        bank_only = cats[cid].group == BANK or tid == "soft_call"
        if not read:
            says, verdict = "Not read yet: read the documents again to fill this in (see Review).", UNCHECKED
        elif bank_only and not has_bank:
            says, verdict = "No credit agreement was uploaded, so this was not checked.", UNCHECKED
        elif tid in MISSING_IS_WEAKER:
            says, verdict = ("Not found in the documents read. It may be in the company's other documents "
                             "(see 'Other documents worth reading')."), LOOSER
        else:
            says, verdict = "Not found in the documents read.", INFO
        cats[cid].items.append(Item(name, says, verdict, typical, key=tid))

    # what it means for us: the tiered notes (already filled with numbers), then our own lines
    for n in (result.tiered_notes if result else []):
        homes = []
        for i in n.ids:
            for c in terms.covenants:
                if c.id == i:
                    homes.append(_covenant_home(c))
            homes += [BASKET_HOME.get(i), DEFINITION_HOME.get(i), OTHER_HOME.get(i),
                      "bank_tests" if "springing_maturity" in i else None]
        home = next((h for h in homes if h), None)
        if home:
            cats[home].meaning.append(n.text)
    fccr_line, _ = credit_fccr_lines(scen)
    if fccr_line:
        cats["debt"].meaning.insert(0, fccr_line)
    ratio = next((c for c in terms.covenants if c.active and _covenant_home(c) == "debt" and c.family == "coverage"),
                 None)
    if ratio and scen:
        lows = [min(v for k, v in _values(s, ratio).items() if v is not None and k.endswith("P"))
                for s in scen if any(v is not None and k.endswith("P") for k, v in _values(s, ratio).items())]
        if lows:
            low = min(lows)
            cats["debt"].meaning.insert(0, (
                f"The company may add unsecured debt without limit while its indenture FCCR is at least "
                f"{ratio.limit:.2f}x. In your models it never falls below {times(low)}, so "
                + ("the ratio test does not hold it back: the baskets and the lien rules matter more."
                   if low >= ratio.limit * 1.25 else "the ratio test could start to block new debt.")))
    if result and (result.springing_note or result.springing):
        cats["bank_tests"].meaning.append("Springing covenant: " + (result.springing_note or ", ".join(
            c.name for c in result.springing) + " (see the tests below)."))
    coc = getattr(terms, "other_terms", {}).get("change_of_control")
    if "bank_coc_default" in found and coc and re.search(r"rating", coc.text.lower()):
        cats["bank_coc"].meaning.append("A takeover is an immediate default for the banks, but our put also needs a "
                                        "rating downgrade, so the banks can demand repayment before we can.")
    cats["definitions"].meaning.append("See 'EBITDA: issuer vs. yours' above for how much the company's own "
                                       "add-backs lift EBITDA compared with yours.")
    for cat in cats.values():
        for i in cat.items:
            if i.verdict in (LOOSER, EXPOSED):
                cat.meaning.append(f"Weaker for us than usual: {_lc(i.name)}. {i.says} "
                                   f"Typical: {i.typical}")
    return list(cats.values())


def scorecard(cats: list) -> list:
    """[(group, [categories])], in the order shown."""
    out = []
    for g in (BOND, BANK, OTHER):
        members = [c for c in cats if c.group == g]
        if members:
            out.append((g, members))
    return out


def key_findings(cats: list, limit: int = 8) -> list:
    """The most important findings, most serious first: [(text, category id, colour)]. A broken test or a
    missing protection, then CREDIT's own FCCR lines, then terms weaker than typical (at most five, with a count of
    the rest), then the main numbers and what is still unchecked. Short: the link opens the detail."""
    out = []
    by_id = {c.id: c for c in cats}
    for c in cats:
        for i in c.items:
            if i.colour == flags.RED and i.numbers:
                out.append((0, f"{c.name}: {_lc(i.name)} breaks its limit. {i.numbers}", c.id, flags.RED))
            elif i.verdict == EXPOSED:
                out.append((0, f"{c.name}: {_lc(i.name)} was not found, so the bond may be exposed.", c.id,
                            flags.RED))
    debt = by_id.get("debt")
    for m in (debt.meaning if debt else []):
        if m.startswith("Your FCCR"):
            out.append((1, m, "debt", flags.RED if "FAILS" in m else flags.GREEN))
    weaker = [(c, i) for c in cats for i in c.items if i.verdict == LOOSER]
    for c, i in weaker[:5]:
        out.append((2, f"{c.name}: {_lc(i.name)} is looser than typical. {i.says}", c.id, flags.YELLOW))
    if len(weaker) > 5:
        rest = weaker[5:]
        out.append((3, f"{len(rest)} more term{'s' if len(rest) != 1 else ''} looser than typical: "
                       + "; ".join(f"{_lc(i.name)} ({c.name})" for c, i in rest) + ".", rest[0][0].id,
                    flags.YELLOW))
    for m in (debt.meaning if debt else []):
        if m.startswith("The company may add unsecured debt"):
            out.append((4, m, "debt", ""))
    for cid in ("liens", "rp", "bank_tests"):
        c = by_id.get(cid)
        if c and c.meaning and not c.meaning[0].startswith("Weaker"):
            out.append((5, c.meaning[0], cid, ""))
    unchecked = [c for c in cats if c.verdict == UNCHECKED]
    if unchecked:
        out.append((6, f"Not checked yet: {', '.join(c.name for c in unchecked)}. Read the documents again (free, "
                       "through your AI chat) to fill them in.", unchecked[0].id, flags.NA))
    out.sort(key=lambda x: x[0])
    keep = out[:limit]
    if unchecked and not any(x[0] == 6 for x in keep):      # never hide that parts are unchecked
        keep = keep[:-1] + [next(x for x in out if x[0] == 6)]
    return [(t, cid, col) for _, t, cid, col in keep]


# ----------------------------------------------------------------- the two covenant slides (compact)

def _clip(text: str, n: int) -> str:
    """Shortened at a word, with … when cut."""
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _first_sentence(text: str) -> str:
    m = re.match(r"(.+?[.!?])(\s|$)", str(text).strip())
    return m.group(1) if m else str(text).strip()


def main_point(c: Category) -> str:
    """One short line per category for the summary slide, starting with the verdict: what is looser, missing or
    broken, else just the verdict ('Standard')."""
    broken = [i for i in c.items if i.colour == flags.RED and i.numbers]
    missing = [i for i in c.items if i.verdict == EXPOSED]
    looser = [i for i in c.items if i.verdict == LOOSER]
    tighter = [i for i in c.items if i.verdict == TIGHTER]

    def names(items):
        shown = [_lc(items[0].name)]
        if len(items) > 1 and len(shown[0]) + len(items[1].name) < 52:
            shown.append(_lc(items[1].name))
        rest = len(items) - len(shown)
        return ", ".join(shown) + (f" (+{rest} more)" if rest else "")
    if broken:
        return _clip("Breaks: " + names(broken), 75)
    if missing:
        return _clip("Missing: " + names(missing), 75)
    if looser:
        return _clip("Looser: " + names(looser), 75)
    if c.verdict == UNCHECKED:
        return "Not checked yet"
    if tighter:
        return _clip("Tighter: " + names(tighter), 75)
    if c.verdict == INFO:
        return "For information"
    return c.verdict


def ratio_rows(terms, result) -> list:
    """The ratio covenants (leverage, coverage, FCCR) for the key findings slide: [(name, colour, point)], the
    point giving the limit, who set it, the LTM value and the tightest projected year in any scenario."""
    scen = list(result.scenarios) if result else []
    if not terms or not scen:
        return []
    lk = _ltm_key(scen[0])
    out = []
    for c in terms.covenants:
        if not c.active or c.kind == "permission":
            continue
        op = "≥" if c.direction == "min" else ("<" if c.strict else "≤")
        who = "banks" if _covenant_home(c) == "bank_tests" else "bond"
        v0 = _values(scen[0], c).get(lk) if lk else None
        worst = None                                          # (value, year, scenario)
        for sc in scen:
            for k, x in _values(sc, c).items():
                if x is None or not k.endswith("P"):
                    continue
                if worst is None or (x < worst[0] if c.direction == "min" else x > worst[0]):
                    worst = (x, k, sc.name.replace(" case", "").lower())
        point = f"{op} {c.limit:.2f}x ({who}); LTM {times(v0) if v0 is not None else 'n.a.'}"
        colour = ""
        if worst:
            point += f"; tightest {times(worst[0])} ({worst[1]}, {worst[2]})"
            colour = flags.covenant_color(worst[0], c.limit, c.direction, c.strict)
        out.append((_clip(c.name, 45), colour, _clip(point, 75)))
    return out


def summary_slide(cats: list, terms=None, result=None) -> tuple:
    """Slide 1 of 2: ([(category, colour, main point)], bullets). Only what is looser than typical or worse (looser,
    missing, broken), then the ratio covenants (leverage, coverage, FCCR) with their limits and headroom, then one
    line saying the rest are standard. The bullets are the most important findings, short: anything broken or
    missing, then up to four terms weaker than typical, then a count of the rest."""
    def weak(c) -> bool:
        return any(i.colour == flags.RED or i.verdict in (LOOSER, EXPOSED) for i in c.items) or c.verdict in (
            LOOSER, EXPOSED)
    rows = [(c.name, c.color, main_point(c)) for c in cats if weak(c)]
    rows += ratio_rows(terms, result)
    rest = [c for c in cats if not weak(c) and c.verdict in (STANDARD, TIGHTER)]
    if rest:
        word = "Standard or tighter" if any(c.verdict == TIGHTER for c in rest) else "Standard"
        rows.append(("All other covenants", COLOUR[STANDARD],
                     f"{word}: the other {len(rest)} categor{'ies' if len(rest) != 1 else 'y'} of the handbook"))
    bullets = []
    for c in cats:
        for i in c.items:
            if i.colour == flags.RED and i.numbers:
                bullets.append(f"{c.name}: {_lc(i.name)} breaks its limit. {_clip(i.numbers, 110)}")
            elif i.verdict == EXPOSED:
                bullets.append(f"{c.name}: {_lc(i.name)} was not found, so the bond may be exposed.")
    weaker = [(c, i) for c in cats for i in c.items if i.verdict == LOOSER]
    room = max(1, 4 - len(bullets))
    for c, i in weaker[:room]:
        bullets.append(f"{c.name}: {_lc(i.name)} is looser than typical. {_clip(_first_sentence(i.says), 120)}")
    if len(weaker) > room:
        rest = weaker[room:]
        bullets.append(f"{len(rest)} more looser term{'s' if len(rest) != 1 else ''}: "
                       + ", ".join(_lc(i.name) for _, i in rest) + ".")
    unchecked = [c.name for c in cats if c.verdict == UNCHECKED]
    if unchecked:
        bullets.append("Not checked yet: " + ", ".join(unchecked) + ".")
    if not bullets:
        bullets.append("Every category read is standard or tighter than the handbook's typical terms.")
    return rows, bullets[:6]


def tests_slide(terms, result, cats: list) -> tuple:
    """Slide 2 of 2: (columns, [(test, [(text, colour), ...])], bullets). One line per covenant test: CREDIT's own
    FCCR line first, then each ratio test with its limit, the LTM value and the worst projected year in each
    scenario. The bullets say what the headroom means."""
    scen = list(result.scenarios) if result else []
    if not scen:
        return [], [], []
    names = [s.name.replace(" case", "") for s in scen]
    columns = ["Who", "Limit", "LTM"] + [f"Worst year, {n.lower()}" for n in names]
    rows = []
    s0 = scen[0]
    lk = _ltm_key(s0)
    # CREDIT's own FCCR line
    cells = [("CREDIT", ""), (" / ".join(f"> {flags.FCCR_BANDS.get(s.kind, flags.FCCR_BANDS['base'])[0]:.2f}x "
                                          f"{n.lower()}" for s, n in zip(scen, names)), "")]
    v = s0.fccr.get(lk, {}).get("credit") if lk else None
    cells.append((times(v.value) if v is not None and v.value is not None else "n.a.", ""))
    for s in scen:
        vals = {k: s.fccr[k]["credit"].value for k in s.periods if k.endswith("P") and k in s.fccr
                and s.fccr[k]["credit"].value is not None}
        if not vals:
            cells.append(("n.a.", ""))
            continue
        k = min(vals, key=vals.get)
        kind = s.kind if s.kind in flags.FCCR_BANDS else "base"
        cells.append((f"{times(vals[k])} ({k})", flags.credit_fccr_color(vals[k], kind)))
    rows.append(("Your FCCR", cells))
    for c in terms.covenants:
        if not c.active:
            continue
        home = _covenant_home(c)
        op = "≥" if c.direction == "min" else ("<" if c.strict else "≤")
        v0 = _values(s0, c).get(lk) if lk else None
        cells = [("Banks" if home == "bank_tests" else "Bond", ""), (f"{op} {c.limit:.2f}x", ""),
                 (times(v0) if v0 is not None else "n.a.", "")]
        for s in scen:
            vals = {k: x for k, x in _values(s, c).items() if x is not None and k.endswith("P")}
            if not vals:
                cells.append(("n.a.", ""))
                continue
            if c.kind == "permission":
                open_years = sum(1 for x in vals.values() if not flags.breaches(x, c.limit, c.direction, c.strict))
                cells.append((f"allowed {open_years} of {len(vals)} yrs",
                              flags.AVAILABLE if open_years else flags.NOT_AVAILABLE))
                continue
            k = min(vals, key=vals.get) if c.direction == "min" else max(vals, key=vals.get)
            cells.append((f"{times(vals[k])} ({k})", flags.covenant_color(vals[k], c.limit, c.direction, c.strict)))
        rows.append((_clip(c.name, 70), cells))
    by_id = {c.id: c for c in cats}
    bullets = []
    line, _ = credit_fccr_lines(scen)
    if line:
        bullets.append(line.replace("Your FCCR, (EBITDA − capex) ÷ interest: ", "Your FCCR: "))
    debt = by_id.get("debt")
    for m in (debt.meaning if debt else []):
        if m.startswith("The company may add unsecured debt"):
            bullets.append(_first_sentence(m))
    for cid in ("bank_tests", "liens", "rp"):
        c = by_id.get(cid)
        if c and c.meaning and not c.meaning[0].startswith("Weaker"):
            bullets.append(_first_sentence(c.meaning[0]))
    return columns, rows, bullets[:4]


def other_documents(terms, cats: Optional[list] = None) -> list:
    """Plain-English bullets on the other documents worth reading: covenants can sit in documents that were not
    uploaded (other bonds' indentures, credit agreements, amendments). Built from what was read."""
    docs = getattr(terms, "documents", {}) or {}
    types = {(d or {}).get("type") for d in docs.values()}
    out = []
    if cats:
        gaps = [i.name for c in cats for i in c.items
                if i.says.startswith("Not found") or i.says.startswith("No credit agreement")]
        if gaps:
            out.append(f"{len(gaps)} checklist term{'s were' if len(gaps) != 1 else ' was'} not found in the "
                       f"documents read ({', '.join(gaps[:4])}{', ...' if len(gaps) > 4 else ''}). They may sit in "
                       "the documents below.")
    out.append("The company's other indentures. Each bond has its own indenture, and older or newer bonds can have "
               "different allowances, call terms or a J.Crew blocker. Their cross-default and change of control "
               "terms also matter to us.")
    if not types & set(BANK_TYPES):
        out.append("Its credit agreements (revolver and term loans). None was uploaded, so the bank tests and the "
                   "bank-loan categories are not checked. Banks usually get the tightest terms, including J.Crew and "
                   "Serta blockers.")
    else:
        out.append("Every credit agreement, not only the ones uploaded (for example a term loan B or an asset-based "
                   "loan). Banks usually get the tightest terms, including J.Crew and Serta blockers.")
    out.append("Amendments and supplemental indentures. Covenants can be changed or added after signing (J.Crew and "
               "Serta blockers are often added this way), and the latest version is the one that counts.")
    out.append("Intercreditor agreements, which set who is paid first from collateral that several lenders share.")
    out.append("Where to find them: on SEC EDGAR, indentures are filed as Exhibit 4 and credit agreements and their "
               "amendments as Exhibit 10, attached to the 10-K, a 10-Q or the 8-K filed when each deal closed. The "
               "10-K's exhibit list names them all.")
    return out
