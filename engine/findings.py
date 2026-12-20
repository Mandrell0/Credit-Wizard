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
]


def findings_file(company: str, bond: str, secs: list, facts: dict, call: str = "", story: str = "",
                  events: str = "", sheet_skip: str = "Standard", lessons=(), agree: str = "") -> str:
    """The file: what it is, the rules, the team's call and story, then every result (tables row by row and their
    commentary). The standard approach's combined slides are left out: they repeat results already here."""
    secs = [s for s in secs if not s.key.startswith(sheet_skip + " | ")]
    head = [f"CREDIT WIZARD FINDINGS: {company}" + (f", {bond}" if bond else ""),
            f"Made {dt.date.today():%B %d, %Y} by Credit Wizard, the covenant and model tool of CREDIT (Virginia "
            "Tech's student-managed high-yield bond fund).", "",
            "HOW TO USE THESE FINDINGS:"] + [f"{i}. {r}" for i, r in enumerate(RULES, 1)]
    body = ["", "=" * 80, "THE TEAM'S CALL: " + (call or "not made yet"), "=" * 80]
    if agree:
        body += ["", agree]
    if story:
        body += ["", "THE CREDIT STORY (written in the Credit story tab):", story]
    if events:
        body += ["", "FIVE-YEAR LOOK BACK (deals, refinancings, rating changes):", events]
    if deck_writer.lessons_block(lessons):
        body += ["", deck_writer.lessons_block(lessons)]
    body += ["", "=" * 80, f"THE RESULTS ({len(secs)} sections)", "=" * 80, deck_writer.cw_results(secs, facts)]
    return "\n".join(head + body) + "\n"


def agree_block(check) -> str:
    """Milestone 19 part C: the deck-vs-call check (engine.call_check.CallCheck) as a short block."""
    lines = ["DOES THE DECK AGREE WITH THE CALL?", "Score: " + check.score]
    if check.warnings:
        lines += ["Warnings:"] + [f"- {w}" for w in check.warnings]
    elif check.call in ("BUY", "SELL"):
        lines.append("No warnings: the deck's takeaways fit the call.")
    for s in check.slides:
        lines.append(f"- {s.title}: {s.for_} for, {s.against} against")
    return "\n".join(lines)


def first_message(company: str, bond: str) -> str:
    what = f"{company}'s {bond}" if bond else company
    return (f"The attached file holds our Credit Wizard findings for {what}: the bond's terms, covenant tests and "
            "headroom, EBITDA, free cash flow, debt maturities and liquidity, debt capacity, recovery, value and "
            "the Altman Z-score, in a Base and a Downside case. Read it all first, then help me build our credit "
            "presentation from it. Follow the rules at the top of the file: use only its numbers and say which "
            "case each one comes from. Start by telling me the three strongest points for our call and the two "
            "biggest risks, each with its numbers.")
