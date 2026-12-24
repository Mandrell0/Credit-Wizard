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
class HandbookTerm:
    """A term from the covenant handbook's checklist (Milestone 8): what the document says, and how the reader
    compared it with the handbook's typical term (tighter / standard / looser / not_comparable)."""
    id: str
    text: str
    comparison: str
    source: Source
    document: str = ""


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
    handbook_terms: list = field(default_factory=list)
    handbook_missing: list = field(default_factory=list)   # checklist ids looked for and not found
    handbook_read: bool = False     # the documents were read with the checklist (prompt version 4 or later)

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
    issue_date: Optional[dt.date] = None          # when it was issued (for its spread over Treasuries at issue)
    issue_source: Optional[Source] = None
    # debt with no single maturity date (finance leases, asset financing): how it is repaid, year by year, from the
    # filing's own table: {"years": {2026: 62, ...}, "after": 63, "source": Source}. Only the shares are used.
    schedule: Optional[dict] = None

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

TYPED_NO_QUOTE = "Typed in by you (no quote)"


def _source(raw: dict, documents: dict, where: str) -> Source:
    if not raw:
        raise TermsError(f"{where}: missing 'source'. Every term needs a document, page and quote.")
    if raw.get("typed") and not raw.get("quote"):          # a value the person typed in without a quote: allowed
        doc = raw.get("document", "")
        page = int(raw["page"]) if str(raw.get("page") or "").isdigit() else None
        return Source(documents.get(doc, {}).get("short_name", doc), page, TYPED_NO_QUOTE, "")
    if raw.get("tagged"):                                  # a number SEC publishes with the filing: no page to cite
        doc = raw.get("document", "")
        return Source(documents.get(doc, {}).get("short_name", doc), None, raw.get("section", ""), raw.get("quote", ""))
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


def _lenient(problems, label: str, fn, default=None):
    """Strict (problems is None): let the error stop the load. Lenient: note it in plain English and go on."""
    if problems is None:
        return fn()
    try:
        return fn()
    except (TermsError, KeyError, ValueError, TypeError) as e:
        reason = str(e).strip("'") if not isinstance(e, KeyError) else f"'{str(e).strip(chr(39))}' is missing"
        problems.append(f"{label}: {reason}")
        return default


def _source_or_blank(raw, docs, where, problems) -> Source:
    """The term's source; in lenient mode a missing one is noted and left blank (no page or quote to check)."""
    if problems is None:
        return _source(raw, docs, where)
    try:
        return _source(raw, docs, where)
    except TermsError as e:
        problems.append(f"{e} It is used anyway; check it against the document.")
        doc = (raw or {}).get("document", "")
        return Source(docs.get(doc, {}).get("short_name", doc), None, (raw or {}).get("section", ""),
                      (raw or {}).get("quote", ""))


def terms_from_dict(raw: dict, where: str = "terms", problems: Optional[list] = None) -> CovenantTerms:
    """Build terms from a dict (a JSON file, or the tables typed into the screen).
    problems=None: any gap stops the load (files we keep). A list: skip or keep each bad item, noting why."""
    docs = _documents(raw)
    for key in ("company", "our_bond"):
        if key not in raw:
            raise TermsError(f"{where} is missing '{key}'.")
    for key in ("name", "maturity_date"):
        if not raw["our_bond"].get(key):
            raise TermsError(f"Our bond is missing its {key.replace('_', ' ')}, which every result depends on.")
    if "covenants" not in raw:
        if problems is None:
            raise TermsError(f"{where} is missing 'covenants'.")
        problems.append("No covenants were found, so covenant tests and permissions are skipped.")

    def covenant(c):
        w = f"covenant '{c.get('id', '?')}'"
        for key in ("id", "name", "document", "family", "direction", "limit", "kind"):
            if c.get(key) in (None, ""):
                raise TermsError(f"{w}: its {key} is missing, so it is left out")
        if c["direction"] not in ("min", "max"):
            raise TermsError(f"{w}: direction must be 'min' or 'max', so it is left out")
        return Covenant(
            id=c["id"], name=c["name"], document=c["document"], family=c["family"],
            direction=c["direction"], limit=float(c["limit"]), kind=c["kind"],
            source=_source_or_blank(c.get("source"), docs, w, problems), active=c.get("active", True),
            strict=c.get("strict", False), is_our_bond=c.get("is_our_bond", False),
            also_in=c.get("also_in", []), frequency=c.get("frequency"), detail=c.get("detail", ""),
            inactive_reason=c.get("inactive_reason", ""), permission_text=c.get("permission_text", ""),
            cash_cap=c.get("cash_netting_cap"),
        )

    covenants = [x for x in (_lenient(problems, f"Covenant '{c.get('name') or c.get('id', '?')}'",
                                      lambda c=c: covenant(c)) for c in raw.get("covenants", [])) if x]

    def basket(b):
        if b.get("greater_of_amount") in (None, ""):
            raise TermsError("its dollar amount is missing, so it is left out")
        return Basket(
            id=b["id"], name=b["name"], greater_of_amount=float(b["greater_of_amount"]),
            ebitda_pct=b.get("ebitda_pct"), add_on=float(b.get("add_on", 0) or 0),
            formula_text=b.get("formula_text", ""), can_be_secured=b.get("can_be_secured", False),
            source=_source_or_blank(b.get("source"), docs, f"basket '{b['id']}'", problems),
        )

    baskets = {}
    for b in raw.get("baskets", []):
        x = _lenient(problems, f"Basket '{b.get('name') or b.get('id', '?')}'", lambda b=b: basket(b))
        if x:
            baskets[x.id] = x

    definitions = {}
    for d in raw.get("definitions", []):
        x = _lenient(problems, f"Definition '{d.get('id', '?')}'", lambda d=d: OtherTerm(
            id=d["id"], name=d["id"], text=d["text"],
            source=_source_or_blank(d.get("source"), docs, f"definition '{d['id']}'", problems)))
        if x:
            definitions[x.id] = x
    other = {}
    for o in raw.get("other_terms", []):
        x = _lenient(problems, f"Term '{o.get('name') or o.get('id', '?')}'", lambda o=o: OtherTerm(
            id=o["id"], name=o["name"], text=o["text"], amount=o.get("amount"),
            source=_source_or_blank(o.get("source"), docs, f"term '{o['id']}'", problems)))
        if x:
            other[x.id] = x

    handbook = []
    for h in raw.get("handbook_terms", []):
        x = _lenient(problems, f"Term '{h.get('id', '?')}'", lambda h=h: HandbookTerm(
            id=h["id"], text=h["text"], comparison=h.get("comparison") or "not_comparable",
            source=_source_or_blank(h.get("source"), docs, f"term '{h['id']}'", problems),
            document=(h.get("source") or {}).get("document", "")))
        if x:
            handbook.append(x)

    our_bond = dict(raw["our_bond"])
    our_bond["source_obj"] = _source_or_blank(our_bond.get("source"), docs, "our_bond", problems)

    return CovenantTerms(
        company=raw["company"], documents=docs, our_bond=our_bond, covenants=covenants,
        baskets=baskets, basket_usage=raw.get("basket_usage", {}), definitions=definitions,
        other_terms=other, tiered_notes=raw.get("tiered_notes", []), handbook_terms=handbook,
        handbook_missing=list(raw.get("handbook_missing", [])),
        handbook_read=bool(raw.get("handbook_read", "handbook_terms" in raw)),
    )


def _date(s: Optional[str]) -> Optional[dt.date]:
    return dt.date.fromisoformat(s) if s else None


def load_capital_structure(path) -> CapitalStructure:
    return capital_structure_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def capital_structure_from_dict(raw: dict, problems: Optional[list] = None) -> CapitalStructure:
    """The 10-Q debt table. problems=None: any gap stops the load. A list: skip or fill each gap, noting why."""
    docs = _documents(raw)

    def instrument(i):
        w = f"instrument '{i.get('id', '?')}'"
        if i.get("principal") in (None, ""):
            raise TermsError("its amount outstanding is missing, so it is left out of the debt totals")
        return Instrument(
            id=i.get("id") or i.get("name"), name=i.get("name") or i.get("id"), principal=float(i["principal"]),
            maturity_date=_date(i.get("maturity_date")), rate_type=i.get("rate_type") or "fixed",
            rate=i.get("rate"), secured=i.get("secured"), source=_source_or_blank(i.get("source"), docs, w, problems),
            basket=i.get("basket"), is_revolver=i.get("is_revolver", False),
            commitment=float(i.get("commitment", 0) or 0), sofr_margin=i.get("sofr_margin"),
            springing=i.get("springing"), is_our_bond=i.get("is_our_bond", False),
            is_latest_secured_borrowing=i.get("is_latest_secured_borrowing", False),
            maturity_year_only=i.get("maturity_year_only", False), note=i.get("note", ""),
            issue_date=_date(i.get("issue_date")),
            issue_source=_source_or_blank(i["issue_source"], docs, w, problems) if i.get("issue_source") else None,
            schedule=({"years": {int(y): float(v) for y, v in i["schedule"].get("years", {}).items()},
                       "after": float(i["schedule"].get("after") or 0),
                       "source": _source_or_blank(i["schedule"].get("source"), docs, w, problems)}
                      if i.get("schedule") else None),
        )

    instruments = [x for x in (_lenient(problems, f"Debt '{i.get('name') or i.get('id', '?')}'",
                                         lambda i=i: instrument(i)) for i in raw.get("instruments", [])) if x]
    as_of, cash = raw.get("as_of"), raw.get("cash")
    if problems is not None:
        if not instruments:
            problems.append("The debt table is empty, so debt-based results (leverage, liquidity, recovery, "
                            "capacity) are skipped or shown as n.a.")
        if not as_of:
            as_of = dt.date.today().isoformat()
            problems.append("The debt table has no 'as of' date; today's date is used.")
        if cash in (None, ""):
            cash = 0
            problems.append("Cash is missing from the debt table; $0 is used, so net leverage looks higher than "
                            "it is.")
    return CapitalStructure(
        company=raw.get("company", ""), as_of=dt.date.fromisoformat(as_of), cash=float(cash),
        instruments=instruments, buybacks=raw.get("buybacks", {}),
        source=_source_or_blank(raw.get("source"), docs, "capital structure", problems),
    )


def load_recovery_assumptions(path) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("source", "assumptions", "published"):
        if key not in raw:
            raise TermsError(f"Recovery file {path} is missing '{key}'.")
    return raw
