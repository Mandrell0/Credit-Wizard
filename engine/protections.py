"""The covenant terms at the end of the Results tab: the most important ones in one table, the rest underneath.

Built only from the tiered covenant notes (tier 1 = the table, tiers 2 and 3 = the lines underneath), each
with its page and quote. Nothing here is company-specific. A standard bondholder protection that is not in
the terms is shown as "Not found", never left out.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .flags import GREEN, RED

NOT_FOUND = "Not found in the documents: the bond may be exposed"

# Short names for the notes, by the first term each note is about
NOTE_NAMES = {
    "bank_secured_net_leverage": "Bank maintenance tests",
    "bank_interest_coverage": "Bank maintenance tests",
    "cross_acceleration": "Cross-acceleration",
    "bond_unlimited_rp": "Unlimited restricted payments",
    "bond_liens_secured_leverage": "Ranking and new secured debt",
    "fall_away": "Covenant fall-away",
    "change_of_control": "Change of control put",
    "springing_maturity": "Springing maturity",
    "asset_sales": "Asset sale proceeds",
    "equity_cure": "Equity cure",
    "general_debt": "General baskets",
    "general_rp": "General baskets",
    "jv_unrestricted_investments": "General baskets",
}

# Standard protections: id, name, (what to say if missing, colour)
STANDARD = [
    ("change_of_control", "Change of control put", NOT_FOUND, RED),
    ("cross_acceleration", "Cross-acceleration", NOT_FOUND, RED),
    ("asset_sales", "Asset sale proceeds", NOT_FOUND, RED),
    ("fall_away", "Covenant fall-away", "Not found: covenants stay in place at investment grade", GREEN),
]


@dataclass
class Term:
    name: str
    text: str
    sources: list = field(default_factory=list)       # Source objects (document, page, section, quote)
    color: str = ""

    @property
    def where(self) -> str:
        out = []
        for s in self.sources:
            page = f", p.{s.page}" if s.page else ""
            sec = f", {s.section}" if s.section else ""
            out.append(f"{s.document}{page}{sec}")
        return "; ".join(dict.fromkeys(out))

    @property
    def quote(self) -> str:
        return " … ".join(dict.fromkeys(f"“{s.quote}”" for s in self.sources if s.quote))

    @property
    def pages(self) -> str:
        """Short form for the lines under the table, e.g. "indenture, p.86"."""
        return "; ".join(dict.fromkeys(f"{s.document}, p.{s.page}" if s.page else s.document
                                       for s in self.sources))


def _name(note, other_terms: dict) -> str:
    for i in note.ids:
        if i in NOTE_NAMES:
            return NOTE_NAMES[i]
        if i in other_terms:
            return other_terms[i].name
    return note.ids[0].replace("_", " ").capitalize() if note.ids else "Covenant note"


def summary(notes: list, other_terms: dict) -> tuple:
    """(table rows, lines underneath). notes: the filled tiered notes; other_terms: the terms' other_terms
    (id -> term with .name)."""
    table, below = [], []
    seen = set()
    for n in notes:
        t = Term(_name(n, other_terms), n.text, list(n.sources))
        (table if n.tier == 1 else below).append(t)
        seen.update(n.ids)
    for id_, name, missing, color in STANDARD:
        if id_ not in seen and id_ not in other_terms:
            (table if color == RED else below).append(Term(name, missing, [], color))
    return table, below
