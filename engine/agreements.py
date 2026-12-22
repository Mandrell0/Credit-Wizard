"""The parts of a long agreement (an indenture, a credit agreement, a merger agreement) that matter to a bondholder.

    title(pages)                    -> what the document calls itself ("AMENDMENT NO. 8 TO CREDIT AGREEMENT")
    is_pay(pages)                   -> True for an employment, bonus or similar agreement (left out)
    excerpts(pages, budget)         -> [(page number, text)]: the opening, then the key terms, at most `budget` letters

These agreements run to 150 pages and more, too long to give an AI whole for every 8-K. The app picks passages by the
words such agreements use, the same way for every company; the text is the filing's own, never reworded, so a quote
from it can be checked. A term it does not find is simply not there: nothing is guessed."""
from __future__ import annotations

import re

GAP = "\n[...]\n"                    # between two passages of the same page
OPENING = 2500                       # letters from the start of an agreement
OPENING_AMENDED = 9000               # an amendment or supplement says what changed at its start
PASSAGE = 1500                       # letters of one passage



def _head(words: str) -> str:
    """A numbered section heading that has these words: "SECTION 4.12. Liens.", "7.2 Limitation on Restricted
    Payments.", also when the filing breaks the heading over two lines."""
    return (r"(?:^|\n)\s*(?:section\s+)?\d{1,2}\.\d{1,2}[.:]?\s*(?:\([a-z]\)\s*)?(?:[A-Za-z,;'’\-]+\s+){0,7}?(?:" + words
            + r")\b[^.\n]{0,60}(?:\.|\n|$)")


def _defined(words: str) -> str:
    """A definition: “Maturity Date” means ..."""
    return "[\"“”](?:" + words + ")[\"“”]" + r"\s*(?:\([^)]{0,80}\)\s*)?(?:means|shall\s+mean|:)"


# The terms, most important first. For each, the first wording found counts: the section or definition before a mere
# mention.
TERMS = [
    ("amount", [r"in\s+an?\s+(?:initial\s+)?aggregate\s+principal\s+amount\s+(?:of|equal\s+to|not)",
                r"aggregate\s+(?:revolving\s+|term\s+)?commitments?[^.]{0,80}\$[\d,]+",
                r"[$€£]\s?[\d,]{9,}"]),
    ("maturity", [_defined(r"(?:[\w-]+\s+){0,6}Maturity\s+Date"), r"(?:will|shall)\s+mature\s+on",
                  _defined(r"Stated\s+Maturity")]),
    ("rate", [_defined(r"Applicable\s+(?:[\w-]+\s+)?(?:Margin|Rate|Percentage)"), r"interest\s+at\s+(?:a|the)\s+rate",
              r"rate\s+(?:per\s+annum\s+)?of\s+\d+\.\d+\s*%", r"(?:bear|accrue)s?\s+interest"]),
    ("redemption", [r"\n[^\n]{0,40}Optional\s+Redemption[^\n]{0,20}\n[^\n]{60,}", r"redeem[^.]{0,200}make-whole",
                    _head(r"(?:Optional|Voluntary)\s+(?:Redemption|Prepayments?)"),
                    r"(?:Optional|Voluntary)\s+(?:Redemption|Prepayments?)[^.\n]{0,40}\."]),
    ("change of control", [_head(r"Change\s+(?:of|in)\s+Control"), _defined(r"Change\s+(?:of|in)\s+Control"),
                           r"101(?:\.0+)?\s*%"]),
    ("debt limit", [_head(r"(?:Limitations?\s+on|Incurrence\s+of)\s+(?:\w+\s+){0,4}(?:Indebtedness|Debt)"),
                    _head(r"Indebtedness"), r"shall\s+not[^.]{0,120}incur[^.]{0,80}Indebtedness"]),
    ("financial covenant", [_head(r"Financial\s+(?:Maintenance\s+)?Covenants?"),
                            _head(r"(?:Leverage|Coverage)\s+Ratio"),
                            r"permit\s+the\s+[^.]{0,80}Ratio[^.]{0,200}\d\.\d+"]),
    ("security", [_head(r"(?:Security|Collateral)(?:\s+(?:Interest|Documents))?"), _defined("Collateral"),
                  r"first[-\s]priority"]),
    ("ranking", [r"rank(?:s|ing)?\s+(?:equally|pari\s+passu|senior|junior|effectively)", r"subordinated\s+in\s+right"]),
    ("guarantees", [_defined(r"(?:Subsidiary\s+)?Guarantors?"), _head(r"Guarant(?:ees?|y|ies)")]),
    ("liens", [_head(r"Liens"), _defined(r"Permitted\s+Liens")]),
    ("payments to owners", [_head(r"Restricted\s+Payments?|Dividends"),
                            r"shall\s+not[^.]{0,120}Restricted\s+Payment"]),
    ("unrestricted subsidiaries", [_defined(r"Unrestricted\s+Subsidiar(?:y|ies)"),
                                   _head(r"Unrestricted\s+Subsidiar(?:y|ies)")]),
    ("asset sales", [_head(r"Asset\s+Sales?|(?:Asset\s+)?Dispositions?|Sales?\s+of\s+Assets")]),
    ("default", [_head(r"Events?\s+of\s+Default"), _defined(r"Events?\s+of\s+Default")]),
    ("use of proceeds", [_head(r"Use\s+of\s+Proceeds"), r"proceeds\s+of\s+the\s+[^.]{0,80}(?:shall|will|to)\s+be\s+used"]),
    ("price of a deal", [_head(r"Purchase\s+Price|Merger\s+Consideration"),
                         _defined(r"(?:Base\s+)?(?:Purchase\s+Price|Merger\s+Consideration)")]),
    ("walk-away terms", [_defined(r"(?:Company\s+|Parent\s+)?Termination\s+Fee"), _head(r"Termination"),
                         _defined(r"(?:Outside|End)\s+Date")]),
    ("financing of a deal", [_defined(r"(?:Debt\s+)?(?:Financing|Commitment\s+Letters?)")]),
]
TERMS = [(name, [re.compile(p, re.I) for p in pats]) for name, pats in TERMS]
DEBT = re.compile(r"indenture|credit agreement|loan agreement|\bnotes? due\b|supplemental|security agreement", re.I)
PAY = re.compile(r"employment|severance|separation|incentive|equity award|restricted stock|stock unit|stock option|"
                 r"offer letter|indemnification agreement|retention|deferred compensation|transition agreement|"
                 r"consulting agreement|compensation|change (?:in|of) control (?:agreement|plan)", re.I)
CHANGES = re.compile(r"\bamend|supplement|waiver|consent|joinder", re.I)
TITLE = re.compile(r"\bagreement\b|\bindenture\b|\bamendment\b|\bplan of merger\b|\bwaiver\b|\bcommitment letter\b|"
                   r"\bseries [\w-]+ supplement\b", re.I)
NOT_TITLE = re.compile(r"^(?:this|these|the undersigned|to|in|as|and|or|re|each|party|parties|reference|pursuant|whereas|"
                       r"dear)\b|\b(?:is|are|was|has|shall|will|specified|hereby)\b", re.I)
SKIP = re.compile(r"^(?:exhibit\b|ex-|execution\b|final\b|published|\[|cusip|deal |conformed)", re.I)


def _contents(text: str) -> bool:
    """A table of contents page: most of its lines are a heading with a page number."""
    lines = [x.strip() for x in text.split("\n") if x.strip()]
    return len(lines) > 8 and sum(bool(re.search(r"(?:\.{3,}|\s)\d{1,3}$|^\d{1,3}$|^(?:Section\s+)?\d+\.\d+\.?$", x))
                                  for x in lines) > 0.3 * len(lines)


def title(pages: list) -> str:
    """The agreement's own title from its first page ("" when it has none)."""
    lines = [re.sub(r"\s+", " ", x).strip() for x in (pages[0][1] if pages else "").split("\n")][:60]
    lines = [x for x in lines if x and not SKIP.match(x) and not NOT_TITLE.search(x)]
    caps = next((x for x in lines if TITLE.search(x) and x.upper() == x and len(x) < 130), "")
    got = caps or next((x for x in lines if TITLE.search(x) and len(x) < 90 and x[0].isupper() and "(" not in x), "")
    return re.split(r",? dated\b", got, maxsplit=1, flags=re.I)[0].strip(" ,.;:")


def is_pay(pages: list) -> bool:
    """An agreement about people's pay: nothing in it for a bondholder."""
    start = " ".join(t for _, t in pages[:2])[:2500]
    head = title(pages)
    if PAY.search(head):
        return not DEBT.search(head)
    if DEBT.search(start):
        return False
    personal = re.search(r"\bDear\s+(?:Mr|Ms|Mrs|Dr|[A-Z][a-z]+)\b|base salary|your employment|annual bonus", start)
    return bool(personal and PAY.search(start)
                or re.search(r"base salary|\byour (?:\w+ )?(?:employment|resignation|compensation|service as)", start, re.I))


def excerpts(pages: list, budget: int) -> list:
    """[(page number, text)] in page order: the opening, then one passage per term while the budget lasts. pages:
    [(number, text)]. A short agreement comes back whole."""
    if sum(len(t) for _, t in pages) <= budget:
        return list(pages)
    text = dict(pages)
    order = [n for n, _ in pages]
    taken: dict = {}                                  # {page: [(start, end)]}
    left = budget

    def take(i: int, start: int, size: int) -> None:
        """size letters from there, running on to the next page when this one ends."""
        nonlocal left
        while size > 0 and left > 0 and i < len(order):
            t = text[order[i]]
            end = min(len(t), start + min(size, left))
            if end < len(t):                          # stop at the end of a word
                end = max(t.rfind(" ", start, end), start + 1)
            have = taken.setdefault(order[i], [])
            new = (end - start) - sum(max(0, min(end, b) - max(start, a)) for a, b in have)
            have.append((start, end))
            left -= max(new, 0)
            size -= max(end - start, 1)
            if end < len(t):
                return
            i, start = i + 1, 0

    body = [(i, text[n]) for i, n in enumerate(order) if not _contents(text[n])]
    opening = min(OPENING_AMENDED if CHANGES.search(title(pages)) else OPENING, budget // 2)
    for i, t in body:                                 # the first pages, without the table of contents
        if opening <= 0:
            break
        take(i, 0, min(opening, len(t)))
        opening -= len(t)
    for _, pats in TERMS:
        if left <= 0:
            break
        for pat in pats:
            hit = next(((i, m) for i, t in body for m in [pat.search(t)] if m), None)
            if hit:
                i, m = hit
                start = text[order[i]].rfind("\n", 0, m.start() + 1) + 1
                take(i, start if m.start() - start < 400 else m.start(), PASSAGE)
                break
    out = []
    for n in order:
        spans = []
        for a, b in sorted(taken.get(n, [])):
            if spans and a <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], b)
            else:
                spans.append([a, b])
        got = GAP.join(text[n][a:b].strip() for a, b in spans if text[n][a:b].strip())
        if got:
            out.append((n, got))
    return out
