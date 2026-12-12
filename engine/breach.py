"""What breaking a covenant test restricts the company from doing.

Clauses quoted from the company's documents live in fixtures/<company>_breach.json (each with the PDF page and
quote). Where a company has no such file, a plain-English general rule for that kind of test is shown instead,
marked as general so it is checked against the documents."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .explain import Source

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

GENERAL = {
    "maintenance": ["Usually an event of default under the bank loans: the banks can stop new revolver loans, "
                    "cancel the revolver and demand repayment. It reaches our bond only through the bond's "
                    "cross-default or cross-acceleration term."],
    "incurrence": ["Not a default. The company just cannot borrow new debt under the ratio (and often cannot use "
                   "ratio-based permissions); the fixed baskets stay available."],
    "springing": ["Only tested when the revolver is drawn above a set level. If it fails then, it works like a "
                  "bank maintenance test: an event of default under the revolver."],
}


def _norm(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower()).split()
    return " ".join(w for w in words if w not in {"inc", "corp", "corporation", "co", "ltd", "llc", "the"})


def load_clauses(company: str, folder: Path = FIXTURES) -> list:
    for f in sorted(folder.glob("*_breach.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        if _norm(data.get("company", "")) == _norm(company):
            return data["items"]
    return []


def if_broken(covenant, terms, clauses: list | None = None) -> tuple:
    """([(text, Source or None)], sourced?) for one covenant test."""
    if clauses is None:
        clauses = load_clauses(terms.company)
    kind = covenant.kind
    mine = [c for c in clauses if kind in c["applies_to"]]
    if mine:
        out = []
        for c in mine:
            s = c["source"]
            out.append((c["text"], Source(terms.doc_name(s["document"]), s.get("page"), s.get("section", ""),
                                          s["quote"])))
        return out, True
    return [(t, None) for t in GENERAL.get(kind, [])], False
