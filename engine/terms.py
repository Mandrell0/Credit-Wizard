"""Covenant terms and capital structure, loaded from data files.

Nothing company-specific lives in the code. In Milestone 1 the terms come from
JSON fixtures (fixtures/xpo_terms.json etc.); in Milestone 4 the AI extraction
will produce the same shapes. Every term must carry a source with a page
number and a short quote, or loading fails.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .explain import Source


class TermsError(ValueError):
    """A terms file is missing something the engine needs."""


@dataclass
class Covenant:
    id: str
    name: str
    document: str            # document key, e.g. "revolver"
    family: str              # "coverage", "secured_leverage", "total_leverage" (net of cash), "gross_leverage"
    direction: str           # "min" (ratio must stay at or above) or "max" (at or below)
    limit: float
    kind: str                # "maintenance", "incurrence", "permission" or "springing"
    source: Source
    active: bool = True
    strict: bool = False     # True when the text says "less than" rather than "not exceed"
    is_our_bond: bool = False
    also_in: list = field(default_factory=list)
    frequency: Optional[str] = None
    detail: str = ""
    inactive_reason: str = ""
    permission_text: str = ""
    cash_cap: Optional[float] = None    # most cash the ratio may take off the debt ($ thousands); None = all

    @property
    def is_test(self) -> bool:
        """Maintenance, incurrence and springing covenants can be failed; permissions cannot."""
        return self.kind in ("maintenance", "incurrence", "springing")


@dataclass
class Basket:
    id: str
    name: str
    greater_of_amount: float
    ebitda_pct: Optional[float]
    add_on: float
    formula_text: str
    source: Source
    can_be_secured: bool = False

    def size(self, ebitda: Optional[float]) -> float:
        """Greater of the fixed amount and the EBITDA %, plus any add-on."""
        grower = (self.ebitda_pct * ebitda) if (self.ebitda_pct and ebitda) else 0.0
        return max(self.greater_of_amount, grower) + self.add_on


@dataclass
class OtherTerm:
    id: str
    name: str
    text: str
    source: Source
    amount: Optional[float] = None


@dataclass
class CovenantTerms:
    company: str
    documents: dict
    our_bond: dict
    covenants: list
    baskets: dict
    basket_usage: dict
    definitions: dict
    other_terms: dict
    tiered_notes: list

    @property
    def bond_maturity(self) -> dt.date:
        return dt.date.fromisoformat(self.our_bond["maturity_date"])

    @property
    def bond_short_name(self) -> str:
        return self.our_bond.get("short_name", self.our_bond["name"])

    def doc_name(self, key: str) -> str:
        return self.documents.get(key, {}).get("short_name", key)

    def doc_label(self, key: str) -> str:
        """Plain label for sentences, e.g. 'the revolver' or 'Term Loan A'."""
        d = self.documents.get(key, {})
        return d.get("label") or d.get("short_name", key)

    def from_documents(self, covenant) -> str:
        """'from the revolver and Term Loan A'"""
        labels = [self.doc_label(k) for k in [covenant.document] + list(covenant.also_in)]
        text = labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]
        return "from " + text

    def find_source(self, item_id: str) -> Optional[Source]:
        for c in self.covenants:
            if c.id == item_id:
                return c.source
        for group in (self.baskets, self.definitions, self.other_terms):
            if item_id in group:
                return group[item_id].source
        return None


@dataclass
class Instrument:
    id: str
    name: str
    principal: float
    maturity_date: Optional[dt.date]
    rate_type: str
    rate: Optional[float]
    secured: Optional[bool]
    source: Source
    basket: Optional[str] = None
    is_revolver: bool = False
    commitment: float = 0.0
    sofr_margin: Optional[float] = None
    springing: Optional[dict] = None
    is_our_bond: bool = False
    is_latest_secured_borrowing: bool = False
    maturity_year_only: bool = False
    note: str = ""

    @property
    def maturity_year(self) -> Optional[int]:
        return self.maturity_date.year if self.maturity_date else None


@dataclass
class CapitalStructure:
    company: str
    as_of: dt.date
    cash: float
    instruments: list
    buybacks: dict
    source: Source

    def get(self, inst_id: str) -> Instrument:
        for i in self.instruments:
            if i.id == inst_id:
                return i
        raise KeyError(inst_id)

    @property
    def total_debt(self) -> float:
        return sum(i.principal for i in self.instruments)

    @property
    def secured_debt(self) -> float:
        return sum(i.principal for i in self.instruments if i.secured)

    @property
    def floating_debt(self) -> float:
        return sum(i.principal for i in self.instruments if i.rate_type == "floating")

    @property
    def revolver(self) -> Optional[Instrument]:
        return next((i for i in self.instruments if i.is_revolver), None)

    @property
    def secured_share(self) -> float:
        return self.secured_debt / self.total_debt if self.total_debt else 0.0

    @property
    def floating_share(self) -> float:
        return self.floating_debt / self.total_debt if self.total_debt else 0.0

    def annual_interest(self) -> float:
        return sum(i.principal * (i.rate or 0.0) for i in self.instruments)


# ------------------------------------------------------------------ loading

def _source(raw: dict, documents: dict, where: str) -> Source:
    if not raw:
        raise TermsError(f"{where}: missing 'source'. Every term needs a document, page and quote.")
    for key in ("document", "page", "section", "quote"):
        if raw.get(key) in (None, ""):
            raise TermsError(f"{where}: source is missing '{key}'. Every term needs a document, page, "
                             "section and short quote.")
    try:
        page = int(raw["page"])
    except (TypeError, ValueError):
        raise TermsError(f"{where}: page '{raw['page']}' is not a whole number (use the PDF page number).")
    if page < 1:
        raise TermsError(f"{where}: page must be 1 or more.")
    doc = raw["document"]
    doc_name = documents.get(doc, {}).get("short_name", doc)
    return Source(document=doc_name, page=page, section=str(raw["section"]), quote=str(raw["quote"]))


def _documents(raw: dict) -> dict:
    docs = dict(raw.get("documents", {}))
    docs.setdefault("10q", {"short_name": "10-Q"})
    return docs


def load_terms(path) -> CovenantTerms:
    return terms_from_dict(json.loads(Path(path).read_text(encoding="utf-8")), str(path))


def terms_from_dict(raw: dict, where: str = "terms") -> CovenantTerms:
    """Build terms from a dict (a JSON file, or the tables typed into the screen)."""
    docs = _documents(raw)
    for key in ("company", "our_bond", "covenants"):
        if key not in raw:
            raise TermsError(f"{where} is missing '{key}'.")
    for key in ("name", "maturity_date"):
        if not raw["our_bond"].get(key):
            raise TermsError(f"Our bond is missing '{key}'.")

    covenants = []
    for c in raw["covenants"]:
        where = f"covenant '{c.get('id', '?')}'"
        for key in ("id", "name", "document", "family", "direction", "limit", "kind"):
            if key not in c:
                raise TermsError(f"{where}: missing '{key}'.")
        if c["direction"] not in ("min", "max"):
            raise TermsError(f"{where}: direction must be 'min' or 'max'.")
        covenants.append(Covenant(
            id=c["id"], name=c["name"], document=c["document"], family=c["family"],
            direction=c["direction"], limit=float(c["limit"]), kind=c["kind"],
            source=_source(c.get("source"), docs, where), active=c.get("active", True),
            strict=c.get("strict", False), is_our_bond=c.get("is_our_bond", False),
            also_in=c.get("also_in", []), frequency=c.get("frequency"), detail=c.get("detail", ""),
            inactive_reason=c.get("inactive_reason", ""), permission_text=c.get("permission_text", ""),
            cash_cap=c.get("cash_netting_cap"),
        ))

    baskets = {}
    for b in raw.get("baskets", []):
        baskets[b["id"]] = Basket(
            id=b["id"], name=b["name"], greater_of_amount=float(b["greater_of_amount"]),
            ebitda_pct=b.get("ebitda_pct"), add_on=float(b.get("add_on", 0)),
            formula_text=b.get("formula_text", ""), can_be_secured=b.get("can_be_secured", False),
            source=_source(b.get("source"), docs, f"basket '{b['id']}'"),
        )

    definitions = {
        d["id"]: OtherTerm(id=d["id"], name=d["id"], text=d["text"],
                           source=_source(d.get("source"), docs, f"definition '{d['id']}'"))
        for d in raw.get("definitions", [])
    }
    other = {
        o["id"]: OtherTerm(id=o["id"], name=o["name"], text=o["text"], amount=o.get("amount"),
                           source=_source(o.get("source"), docs, f"term '{o['id']}'"))
        for o in raw.get("other_terms", [])
    }

    our_bond = dict(raw["our_bond"])
    our_bond["source_obj"] = _source(our_bond.get("source"), docs, "our_bond")

    return CovenantTerms(
        company=raw["company"], documents=docs, our_bond=our_bond, covenants=covenants,
        baskets=baskets, basket_usage=raw.get("basket_usage", {}), definitions=definitions,
        other_terms=other, tiered_notes=raw.get("tiered_notes", []),
    )


def _date(s: Optional[str]) -> Optional[dt.date]:
    return dt.date.fromisoformat(s) if s else None


def load_capital_structure(path) -> CapitalStructure:
    return capital_structure_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def capital_structure_from_dict(raw: dict) -> CapitalStructure:
    docs = _documents(raw)
    instruments = []
    for i in raw["instruments"]:
        where = f"instrument '{i.get('id', '?')}'"
        instruments.append(Instrument(
            id=i["id"], name=i["name"], principal=float(i["principal"]),
            maturity_date=_date(i.get("maturity_date")), rate_type=i.get("rate_type", "fixed"),
            rate=i.get("rate"), secured=i.get("secured"), source=_source(i.get("source"), docs, where),
            basket=i.get("basket"), is_revolver=i.get("is_revolver", False),
            commitment=float(i.get("commitment", 0) or 0), sofr_margin=i.get("sofr_margin"),
            springing=i.get("springing"), is_our_bond=i.get("is_our_bond", False),
            is_latest_secured_borrowing=i.get("is_latest_secured_borrowing", False),
            maturity_year_only=i.get("maturity_year_only", False), note=i.get("note", ""),
        ))
    return CapitalStructure(
        company=raw["company"], as_of=dt.date.fromisoformat(raw["as_of"]), cash=float(raw["cash"]),
        instruments=instruments, buybacks=raw.get("buybacks", {}),
        source=_source(raw.get("source"), docs, "capital structure"),
    )


def load_recovery_assumptions(path) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("source", "assumptions", "published"):
        if key not in raw:
            raise TermsError(f"Recovery file {path} is missing '{key}'.")
    return raw
