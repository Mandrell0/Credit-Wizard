"""Every Credit Wizard finding in one plain-text file for the user's AI chat (Claude preferred), with a first
message to paste. For working with the AI on the deck or the story: no documents, so it stays small."""
import datetime as dt

from engine import deck_writer

RULES = [
    "Use only the numbers in this file. Never invent, round differently or carry a number over from memory; if a "
    "number you need is not here, say '[not in the findings]'.",
    "Dollar amounts are in $ millions unless shown otherwise. 'A' years are actuals, 'P' years projections, LTM the "
    "last twelve months.",
    "Base is the team's base case; Downside is the stress case. Say which one a number comes from.",
    "Covenant terms were read from the indenture and credit agreements; each one's page and quote are in the app.",
    "The last block, what the default history says about our bond, is marked Risk, Mitigant or Context: use it for "
    "the risks and their mitigants (cite it as 'Credit Wizard: Defaults tab').",
]


def findings_file(company: str, bond: str, secs: list, facts: dict, call: str = "", story: str = "",
                  events: str = "", sheet_skip: str = "Standard", lessons=(), call_check=()) -> str:
    """The file: what it is, the rules, the team's call and story, then every result (tables row by row and their
    commentary) and what the default history says about the bond (lessons, from the Defaults tab). The standard
    approach's combined slides are left out: they repeat results already here."""
    secs = [s for s in secs if not s.key.startswith(sheet_skip + " | ")]
    head = [f"CREDIT WIZARD FINDINGS: {company}" + (f", {bond}" if bond else ""),
            f"Made {dt.date.today():%B %d, %Y} by Credit Wizard, the covenant and model tool of CREDIT (Virginia "
            "Tech's student-managed high-yield bond fund).", "",
            "HOW TO USE THESE FINDINGS:"] + [f"{i}. {r}" for i, r in enumerate(RULES, 1)]
    body = ["", "=" * 80, "THE TEAM'S CALL: " + (call or "not made yet"), "=" * 80]
    if call_check:                       # Milestone 19 C: does the made deck agree with the call?
        body += [""] + list(call_check)
    if story:
        body += ["", "THE CREDIT STORY (written in the Credit story tab):", story]
    if events:
        body += ["", "FIVE-YEAR LOOK BACK (deals, refinancings, rating changes):", events]
    body += ["", "=" * 80, f"THE RESULTS ({len(secs)} sections)", "=" * 80,
             deck_writer.cw_results(secs, facts, lessons)]
    return "\n".join(head + body) + "\n"


def first_message(company: str, bond: str) -> str:
    what = f"{company}'s {bond}" if bond else company
    return (f"The attached file holds our Credit Wizard findings for {what}: the bond's terms, covenant tests and "
            "headroom, EBITDA, free cash flow, debt maturities and liquidity, debt capacity, recovery, value and "
            "the Altman Z-score, in a Base and a Downside case. Read it all first, then help me build our credit "
            "presentation from it. Follow the rules at the top of the file: use only its numbers and say which "
            "case each one comes from. Start by telling me the three strongest points for our call and the two "
            "biggest risks, each with its numbers.")
