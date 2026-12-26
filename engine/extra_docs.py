"""The few debt agreements worth reading besides the required ones, and one sentence on what each means for this company.

A 10-K lists every agreement and amendment of the last twenty years. Only the current version of each bank agreement and
the indentures of notes still owed say anything about the bond, and at most three are offered:

    pick(docs, needed, debt, bond, company)  -> [Extra]: the current revolver and term loan first, then the other notes
    Extra.why                                -> one sentence from the document and SEC's debt numbers, for this company

No AI is used: every fact is a debt balance SEC publishes, or a line found in the document (with its page).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Optional

MOST = 3
BANK = ("revolver", "term_loan")
FULL = 60                              # pages: a shorter bank document is an amendment, not the whole agreement
_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, 20\d\d"
_REVOLVING = re.compile(r"[“\"](?:Aggregate |Total )?Revolving (?:Credit )?(?:Commitments?|Loans?|Lenders?)[”\"]", re.I)
_TERM = re.compile(r"[“\"](?:Initial |Tranche |New )?Term (?:Loans?|[AB][-\d]* (?:Loans?|Facility))(?: Commitments?)?[”\"]", re.I)
_HEAD = re.compile(r"Financial (?:Condition |Maintenance )?Covenants?\b|Maintenance of [A-Z][\w ]{3,60}Ratio")
_LIMIT = re.compile(r"(\d{1,2}\.\d{1,2}) ?(?::|to) ?1(?:\.0+)?\b")


@dataclass
class Extra:
    doc: object
    what: str                          # "Revolver", "Term loan", "6.25% notes due 2028"
    importance: str                    # "High", "Medium" or "Low"
    why: str


def _pages(doc) -> list:
    return [(p.number, re.sub(r"\s+", " ", p.text or "")) for p in doc.pages]


def family(doc) -> str:
    """Which bank agreement this is: "revolver", "term", "term_a" or "both" (one agreement with a revolver and term loans)."""
    name = doc.name
    if re.search(r"term loan a\b", name, re.I):
        return "term_a"
    text = " ".join(t for _, t in _pages(doc))
    if re.search(r"revolv|asset[- ]based|\bABL\b", name, re.I):
        return "revolver"
    rev, term = bool(_REVOLVING.search(text)), bool(_TERM.search(text))
    if re.search(r"term loan", name, re.I):
        return "both" if rev and term and len(re.findall("revolving loan", text, re.I)) > 60 else "term"
    if rev and len(re.findall(r"revolving", text, re.I)) > 100:
        return "both" if term else "revolver"
    return "term" if term or doc.doc_type == "term_loan" else "revolver"


def leverage_test(doc) -> tuple:
    """(page of the bank's financial test, its limit when only one is written there, "leverage" or "coverage"), or (None, None, "")."""
    pages = _pages(doc)
    for i, (n, t) in enumerate(pages):
        for m in _HEAD.finditer(t):
            part = t[m.start():m.start() + 2500] + (" " + pages[i + 1][1][:1200] if len(t) - m.start() < 1200 and i + 1 < len(pages) else "")
            if re.search(r"\.{5,}|(?:\. ){5,}", part[:200]) or not re.search(
                    r"(?:shall not|will not|not permit|shall maintain|to be (?:greater|less)|exceed)", part, re.I):
                continue                                          # the table of contents, or only a mention
            limits = {float(x) for x in _LIMIT.findall(part)}
            if limits and "ratio" in part.lower():
                kind = "leverage" if re.search(r"leverage ratio|debt to (?:consolidated )?EBITDA", part, re.I) else "coverage"
                return n, limits.pop() if len(limits) == 1 else None, kind
    return None, None, ""


def due(doc, fam: str) -> str:
    """The year the agreement ends, when its definition gives one date only."""
    names = ("Revolving Maturity Date", "Revolving Credit Maturity Date", "Maturity Date") if fam in ("revolver", "both") else (
        "Term Loan Maturity Date", "Maturity Date")
    for name in names:
        for _, t in _pages(doc):
            m = re.search(rf"[“\"]{name}[”\"] means(.{{0,220}})", t, re.I)
            days = set(re.findall(_MONTH, m.group(1))) if m else set()
            if len(days) == 1:
                return days.pop()[-4:]
    return ""


def _rate_rx(rate: float) -> str:
    whole, _, rest = f"{rate * 100:.3f}".partition(".")
    rest = rest.rstrip("0")
    return rf"(?<![\d.]){whole}" + (rf"\.{rest}0*" if rest else r"(?:\.0+)?") + r"\s?%"


def notes_of(doc, notes: list) -> list:
    """The notes still owed that this indenture is for: it names their coupon beside their maturity year again and again."""
    text = "\n".join(p.text or "" for p in doc.pages)
    found = []
    for x in notes:
        n = len(re.findall(_rate_rx(x["rate"]) + r"[\s\S]{0,80}?" + str(x["maturity_date"])[:4], text))
        if n > 2:
            found.append((n, x))
    top = max((n for n, _ in found), default=0)
    return [x for n, x in found if n >= top / 3]


def _mm(v) -> str:
    v = (v or 0) / 1000
    return f"${v / 1000:,.1f}bn" if v >= 1000 else f"${v:,.0f}mm"


def _name(x: dict) -> str:
    return f"{x['rate'] * 100:g}% notes"


def _bank_why(doc, fam: str, debt: list, bond: dict, company: str) -> tuple:
    loans = [x for x in debt if x.get("secured") and not x.get("is_revolver") and re.search(r"\bterm\b|\bloan\b", x["name"], re.I)]
    if fam == "term_a":
        loans = [x for x in loans if re.search(r"loan a\b", x["name"], re.I)] or loans
    elif fam == "term" and len(loans) > 1:
        loans = [x for x in loans if not re.search(r"loan a\b", x["name"], re.I)] or loans
    owed = sum(x.get("principal") or 0 for x in loans)
    what = {"revolver": "revolver", "term_a": "Term Loan A", "term": "term loan", "both": "revolver and term loan"}[fam]
    year = due(doc, fam)
    bits = [f"{_mm(owed)} owed"] if owed and fam != "revolver" else []
    bits += [f"due {year}"] if year else []
    start = f"{company}'s {what}" + (f" ({', '.join(bits)})" if bits else "")
    ours = f"your {bond['coupon'] * 100:g}% notes" if bond.get("coupon") else "your bond"
    first = (f"{start} is also secured, so its rights to the collateral affect {ours}." if bond.get("secured") else
             f"{start} is secured, so it is paid before {ours}.")
    page, limit, kind = leverage_test(doc)
    if page:
        words = (f" of {'at most' if kind == 'leverage' else 'at least'} {limit:g}x" if limit else "")
        return what, f"{first} It has a {kind} test{words} (p. {page}): breaking it lets the banks demand their money early."
    return what, f"{first} It shows how much more debt the banks let go ahead of you."


def _notes_why(notes: list, bond: dict, company: str) -> tuple:
    notes = sorted(notes, key=lambda n: str(n["maturity_date"]))
    x = notes[0]
    year, ours = str(x["maturity_date"])[:4], str(bond.get("maturity_date") or "")[:4]
    owed = sum(n.get("principal") or 0 for n in notes)
    names = " and ".join(f"{_name(n)} due {str(n['maturity_date'])[:4]}" for n in notes[:2])
    start = f"{company}'s {names}" + (f" ({_mm(owed)} owed)" if owed else "")
    before = [n for n in notes if ours and str(n["maturity_date"])[:4] < ours]
    if before:
        lead = "come due" if len(before) == len(notes) else f"start coming due in {year},"
        return names, True, (f"{start} {lead} before your bond, so {company} must repay or refinance them first. It shows the limits "
                             f"{company} must keep to until then.")
    if x.get("secured") and not bond.get("secured"):
        return names, True, f"{start} are secured, so they are paid before your bond. It shows what collateral they hold."
    if not ours:
        return names, False, f"{start} are separate from your bond. It shows whether those holders have stronger protection than you."
    return names, False, (f"{start} {'fall due the same year as' if year == ours else 'come due after'} your bond. It shows whether those "
                          "holders have stronger protection than you.")


def pick(docs: list, needed: list, debt: list, bond: dict, company: str = "") -> list:
    """At most MOST documents besides the needed ones. debt: the debt table's instruments (may be empty)."""
    company = re.sub(r",? (?:inc|corp|corporation|company|co|ltd|plc|llc)\.?$", "", company or "The company", flags=re.I)
    taken = {d.fingerprint for d in needed}
    left = [d for d in docs if d.fingerprint not in taken]
    debt = [x for x in debt or [] if x.get("name")]
    has_rev = any(x.get("is_revolver") for x in debt)
    has_term = any(not x.get("is_revolver") and x.get("secured") and re.search(r"\bterm\b|\bloan\b", x["name"], re.I) for x in debt)

    have = {family(d) for d in needed if d.doc_type in BANK}
    if "both" in have:
        have |= {"revolver", "term"}
    out, seen = [], set(have)
    bank = sorted((d for d in left if d.doc_type in BANK and d.page_count >= FULL), key=lambda d: (d.date or "", d.page_count), reverse=True)
    newest = max([d.date or "" for d in needed if d.doc_type in BANK] + [d.date or "" for d in bank], default="")
    for d in bank:                                            # newest first: an older one of the same kind was replaced
        if _years(d.date, newest) > 7:
            continue
        fam = family(d)
        if fam in seen or (fam == "both" and {"revolver", "term"} & seen):
            continue
        if debt and ((fam == "revolver" and not has_rev) or (fam in ("term", "term_a") and not has_term)):
            continue                                          # repaid: SEC's debt numbers don't have it any more
        seen |= {fam} | ({"revolver", "term"} if fam == "both" else set())
        what, why = _bank_why(d, fam, debt, bond, company)
        out.append(Extra(d, what[0].upper() + what[1:], "High", why))
    out.sort(key=lambda x: x.what != "Revolver")

    notes = [x for x in debt if x.get("rate") and x.get("maturity_date") and not x.get("is_revolver")
             and not re.search(r"\bterm\b|\bloan\b", x["name"], re.I)]
    mine = lambda x: bond.get("coupon") and abs(x["rate"] - bond["coupon"]) < 1e-6 and \
        str(x["maturity_date"])[:4] == str(bond.get("maturity_date") or "")[:4]
    rows, used = [], set()
    for d in sorted((d for d in left if d.doc_type == "indenture" and d.page_count >= 30), key=lambda d: d.date or "", reverse=True):
        own = [x for x in notes_of(d, notes) if not mine(x) and x["name"] not in used]
        if not own:
            continue
        used |= {x["name"] for x in own}
        what, first, why = _notes_why(own, bond, company)
        rows.append((not first, -sum(x.get("principal") or 0 for x in own), Extra(d, what, "High" if first else "Medium", why)))
    out += [e for _, _, e in sorted(rows, key=lambda r: r[:2])]
    quarter = max((d for d in left if d.doc_type == "10q"), key=lambda d: d.date or "", default=None)
    if quarter is not None:                                   # only when there is room: SEC's numbers cover most of it
        out.append(Extra(quarter, "Latest 10-Q", "Low", f"SEC's data already gives {company}'s debt and cash. This only adds the detail "
                                                        "in the notes, such as new deals since the 10-K."))
    return out[:MOST]


def _years(a: Optional[str], b: Optional[str]) -> float:
    try:
        return (dt.date.fromisoformat(b[:10]) - dt.date.fromisoformat(a[:10])).days / 365.25
    except (TypeError, ValueError):
        return 0.0
