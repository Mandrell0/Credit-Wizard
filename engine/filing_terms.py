"""A company's bonds, loans and cash straight from the numbers it tags in its latest 10-Q or 10-K (free, no AI), in the
same form as a debt table read from an uploaded 10-Q. Used until its documents are read, so every result is about the
company being analyzed and never about the sample company. Covenants are not tagged: they still come from the documents.
"""
from __future__ import annotations

import calendar
import re
from typing import Optional

from . import debt_stack, sec_facts

CASH = ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments", "Cash"]
LOAN = re.compile(r"\bloans?\b|credit (facility|agreement)|revolv|\babl\b|line of credit", re.I)
REVOLVER = debt_stack.REVOLVER


def _secured(name: str, loan: bool, said: Optional[bool] = None) -> bool:
    """By its name, else what the filing says of it (said), else as usual in high yield: bank loans secured, notes not."""
    if re.search(r"unsecured", name, re.I):
        return False
    if re.search(r"secured|first lien|second lien|super.?priority|securitiz|\bABS\d?\b|asset.backed|equipment (note|trust|loan)"
                 r"|\bEET ?Cs?\b|\bloyalty\b|aircraft|\bclass [A-D]\d? (term )?notes", name, re.I):
        return True                                      # (Uniti's fiber ABS, Alaska's aircraft and loyalty debt)
    if re.search(r"subordinated", name, re.I):           # TransDigm tags all its debt as secured, these too
        return False
    return loan if said is None else said


def secured(instruments: list) -> list:
    """Whether each line of a debt note is secured, in order: one rule for the debt table and the model's Output tab."""
    loans = [i.floating or bool(LOAN.search(i.name)) for i in instruments]
    out = [_secured(i.name, loan, i.secured) for i, loan in zip(instruments, loans)]
    banks = [i.name for i, loan in zip(instruments, loans) if loan]      # one bank loan called unsecured: the others are too (KB Home)
    if any(re.search(r"unsecured", n, re.I) for n in banks) and not any(
            re.search(r"(?<!un)secured|first lien|\babl\b|asset.based", n, re.I) for n in banks):
        out = ["mortgage" in i.name.lower() if loan else s for i, loan, s in zip(instruments, loans, out)]
    return out


def _due_date(name: str, year: Optional[int]) -> Optional[str]:
    """The end of the month a bond's name gives (Carnival: "Notes Due June 2027"), else the end of the year."""
    if not year:
        return None
    m = re.search(r"\b(" + "|".join(calendar.month_name[1:]) + rf")\s+{year}\b", name)
    month = list(calendar.month_name).index(m.group(1)) if m else 12
    return f"{year}-{month:02d}-{calendar.monthrange(year, month)[1]}"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def capital_structure(company: str, stack, cash: Optional[float] = None, sofr: Optional[float] = None) -> dict:
    """The debt table ($ thousands) from a company's tagged debt. cash: $000s; sofr: a decimal."""
    tagged = {"document": "10q", "tagged": True, "section": f"{stack.form} for {stack.fiscal_end}"}
    out, used, ranks = [], set(), secured(stack.instruments)
    for i, sec in zip(stack.instruments, ranks):
        loan = i.floating or bool(LOAN.search(i.name))
        iid = _slug(i.name) or "debt"
        while iid in used:
            iid += "_2"
        used.add(iid)
        rate = i.coupon if i.coupon is not None else (sofr + i.spread if sofr is not None and i.spread is not None else None)
        out.append({"id": iid, "name": i.name, "principal": i.amount, "maturity_date": _due_date(i.name, i.due),
                    "maturity_year_only": bool(i.due), "rate_type": "floating" if i.floating else "fixed", "rate": rate,
                    "sofr_margin": i.spread, "secured": sec,
                    "basket": "credit_facilities" if loan else None, "is_revolver": bool(REVOLVER.search(i.name)),
                    "commitment": 0, "issue_date": i.sold if re.fullmatch(r"\d{4}-\d\d-\d\d", i.sold or "") else None,
                    "source": dict(tagged, quote=i.name)})
    banks = [x for x in out if x["basket"] and "mortgage" not in x["name"].lower()]
    open_ = any(re.search(r"unsecured", x["name"], re.I) for x in banks) and not any(x["secured"] for x in banks)
    size = stack.revolver_usable or stack.revolver_size
    if size:
        drawn = next((x for x in out if x["is_revolver"]), None)
        if drawn is not None:
            drawn["commitment"] = max(size, drawn["principal"])
        else:                                            # nothing drawn, so it is on no debt table; still money it can borrow
            out.append({"id": "revolver", "name": "Revolving credit facility", "principal": 0, "commitment": size,
                        "maturity_date": None, "rate_type": "floating", "rate": None, "sofr_margin": stack.revolver_spread,
                        "secured": not open_ and stack.revolver_secured is not False, "basket": "credit_facilities", "is_revolver": True,
                        "source": dict(tagged, quote="Revolving credit facility")})
    return {"company": company, "units": "$ thousands", "as_of": stack.fiscal_end[:10], "cash": cash or 0, "instruments": out,
            "buybacks": {}, "source": dict(tagged, quote="Debt")}


def read(company: str, cik, sofr: Optional[float] = None) -> Optional[dict]:
    """The company's debt table from SEC, or None when it tags none or SEC can't be reached."""
    stack = debt_stack.read(cik)
    if stack is None or not stack.instruments:
        return None
    facts, _ = sec_facts.load(cik)
    got = facts.instant(CASH, stack.fiscal_end) if facts is not None else None
    return capital_structure(company, stack, got.value / 1000.0 if got is not None else None, sofr)


def terms(company: str) -> dict:
    """Terms with nothing read yet: the bond comes from the debt table, the covenants from the documents later."""
    return {"company": company, "documents": {}, "our_bond": None, "covenants": [], "baskets": [], "definitions": [],
            "other_terms": [], "handbook_terms": [], "handbook_read": False}
