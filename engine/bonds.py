"""Which bond we are analyzing.

The choices are the bonds in the 10-Q debt table (fixed-rate notes, not bank loans), plus any bond an indenture
names that the 10-Q does not show. Each choice is matched to the indenture that issued it (same coupon and
maturity year). The chosen bond becomes "our bond": its coupon, maturity and amount drive pricing, expected loss,
refinancing and the titles. When several indentures were uploaded, only the chosen bond's indenture counts for
the bond covenants. Nothing company-specific here.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Optional


LEASES = re.compile(r"(?<![a-z])(lease|other debt|financ(e|ing) obligation)", re.I)


@dataclass
class BondOption:
    key: str                          # the 10-Q instrument id, or "indenture:<document key>"
    label: str
    instrument: Optional[dict]        # the 10-Q row (None: not in the 10-Q)
    indenture_bond: Optional[dict]    # the bond as read from its indenture (None: no indenture uploaded)
    document: str = ""                # the indenture's document key


@dataclass
class BondChoice:
    terms: dict
    capital_structure: dict
    option: Optional[BondOption]
    warnings: list = field(default_factory=list)


def _indentures(terms: dict) -> dict:
    docs = terms.get("documents") or {}
    return {k: d for k, d in docs.items() if (d or {}).get("type") == "indenture" or k.startswith("indenture")}


def _year(date) -> str:
    return str(date or "")[:4]


def _same(bond: dict, inst: dict) -> bool:
    rate, coupon = inst.get("rate"), bond.get("coupon")
    return (rate is not None and coupon is not None and abs(rate - coupon) < 1e-4
            and _year(inst.get("maturity_date")) == _year(bond.get("maturity_date")) != "")


def indenture_bonds(terms: dict) -> list:
    """Every bond an indenture names: our_bond, then the bonds of any other indentures uploaded."""
    out = []
    for b in ([terms["our_bond"]] if terms.get("our_bond") else []) + list(terms.get("other_bonds") or []):
        if not any(x.get("coupon") == b.get("coupon") and x.get("maturity_date") == b.get("maturity_date")
                   for x in out):
            out.append(b)
    return out


def _money(v) -> str:
    try:
        return f"${float(v) / 1000:,.0f}mm"
    except (TypeError, ValueError):
        return ""


def find(opts: list, said) -> Optional[str]:
    """The key of the bond a picker holds: its key, or its label. A label ends in what is read so far, which changes once the
    indenture is in, so the same bond is known by the rest of it."""
    said = str(said or "")
    name = lambda text: text.split(" · ")[0].strip().lower()                       # noqa: E731
    return next((o.key for o in opts if said in (o.key, o.label)), None) or next(
        (o.key for o in opts if said and name(o.label) == name(said)), None)


def options(terms: dict, cap: Optional[dict]) -> list:
    bonds = indenture_bonds(terms)
    used, out = set(), []
    for inst in (cap or {}).get("instruments") or []:
        if inst.get("is_revolver") or inst.get("rate_type") == "floating" or inst.get("basket") == "credit_facilities":
            continue
        if inst.get("rate") is None or LEASES.search(inst.get("name") or ""):
            continue                       # a bond has a coupon; leases and "other debt" lines are not bonds
        match = next((b for i, b in enumerate(bonds) if i not in used and _same(b, inst)), None)
        if match is None and not inst.get("maturity_date"):
            continue                       # every result depends on when it is due: its indenture has to say
        if match is not None:
            used.add(bonds.index(match))
        doc = ((match or {}).get("source") or {}).get("document", "")
        tail = "indenture read" if match else "indenture not read yet"
        out.append(BondOption(inst["id"], f"{inst.get('name', inst['id'])} · {_money(inst.get('principal'))} · {tail}",
                              inst, match, doc))
    for i, b in enumerate(bonds):
        if i not in used:
            doc = (b.get("source") or {}).get("document", "")
            out.append(BondOption(f"indenture:{doc or i}", f"{b.get('name', 'Bond')} · not found in the 10-Q",
                                  None, b, doc))
    return out


def default_key(opts: list) -> Optional[str]:
    """The bond the documents point to: the one already marked as ours, else the first with its indenture."""
    for test in (lambda o: o.instrument and o.instrument.get("is_our_bond") and o.indenture_bond,
                 lambda o: o.indenture_bond is not None and o.instrument is not None,
                 lambda o: o.indenture_bond is not None,
                 lambda o: True):
        hit = next((o for o in opts if test(o)), None)
        if hit:
            return hit.key
    return None


def _from_10q(inst: dict) -> dict:
    rate = inst.get("rate") or 0.0
    year = _year(inst.get("maturity_date"))
    return {"name": inst.get("name") or f"{rate * 100:.3f}% notes due {year}",
            "short_name": f"{rate * 100:.3f}% {year} notes", "coupon": rate, "principal": inst.get("principal"),
            "maturity_date": inst.get("maturity_date"), "secured": inst.get("secured"),
            "source": inst.get("source"), "from_10q": True,
            "maturity_year_only": bool(inst.get("maturity_year_only"))}


def apply(terms: dict, cap: Optional[dict], key: Optional[str]) -> BondChoice:
    """terms and capital structure (copies) with the chosen bond as ours, and what to warn about."""
    terms, cap = copy.deepcopy(terms), copy.deepcopy(cap) if cap else cap
    opts = options(terms, cap)
    ind = _indentures(terms)
    warn = []
    opt = next((o for o in opts if o.key == key), None) or next((o for o in opts if o.key == default_key(opts)), None)
    if opt is None:
        return BondChoice(terms, cap, None, warn)

    if opt.indenture_bond is not None:
        bond = dict(opt.indenture_bond)
        if opt.instrument and not bond.get("principal"):
            bond["principal"] = opt.instrument.get("principal")
        terms["our_bond"] = bond
    else:
        terms["our_bond"] = _from_10q(opt.instrument)
        names = ", ".join(sorted({(ind[k] or {}).get("file") or k for k in ind}))
        if names:                        # none read at all: the first tab says what to read
            warn.append(f"No indenture for {terms['our_bond']['short_name']} has been read. Its coupon, maturity "
                        f"and amount come from the 10-Q, so pricing, expected loss and refinancing are for this bond, "
                        f"but the bond covenants shown come from another indenture ({names}). Upload this bond's "
                        "indenture to see its own covenants.")
    if terms["our_bond"].get("maturity_year_only"):
        due = str(terms["our_bond"].get("maturity_date") or "")
        month = due[5:7] not in ("", "12")
        warn.append(f"The 10-Q gives only the maturity {'month' if month else 'year'} for {terms['our_bond']['short_name']}, so "
                    f"{due[:10] if month else f'year-end {_year(due)}'} is used. The exact date is on the bond's indenture.")
    if opt.instrument is None:
        warn.append(f"{terms['our_bond'].get('name', 'This bond')} is not in the 10-Q debt table, so it is not in "
                    "liquidity, maturities or recovery claims. Check the debt table (under Liquidity).")
    for inst in (cap or {}).get("instruments") or []:
        inst["is_our_bond"] = opt.instrument is not None and inst.get("id") == opt.instrument.get("id")

    if len(ind) > 1:
        files = ", ".join((ind[k] or {}).get("file") or k for k in ind)
        if opt.document in ind:
            for c in terms.get("covenants") or []:
                if c.get("document") in ind:
                    c["is_our_bond"] = c["document"] == opt.document or opt.document in (c.get("also_in") or [])
            warn.append(f"{len(ind)} indentures were uploaded ({files}). Only the chosen bond's indenture "
                        f"({(ind[opt.document] or {}).get('file') or opt.document}) counts for the bond covenants.")
        else:
            warn.append(f"{len(ind)} indentures were uploaded ({files}), and none of them is for the chosen bond.")
    return BondChoice(terms, cap, opt, warn)
