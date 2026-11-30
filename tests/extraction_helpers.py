"""Test helpers for Milestone 4: a 'perfect' AI answer built from the hand-entered XPO terms, so the
conversion, checks and comparison can be tested without calling the API."""

import copy
import json

from conftest import FIX

DOC_KEYS = {"indenture": "indenture", "revolver": "revolver", "tla": "term_loan", "10q": "10q"}
IDS = {"bank_total_net_leverage_after_fall_away": "bank_total_net_leverage",
       "tla_springing_maturity": "springing_maturity"}


def saved_bundle() -> dict:
    read = lambda n: json.loads((FIX / n).read_text(encoding="utf-8"))
    return {"terms": read("xpo_terms.json"), "capital_structure": read("xpo_capital_structure.json"),
            "recovery": read("xpo_sp_recovery.json")}


def _src(s):
    return {"document": DOC_KEYS[s["document"]], "page": s["page"], "section": s["section"], "quote": s["quote"]}


def perfect_answer() -> dict:
    b = saved_bundle()
    t, cap = b["terms"], b["capital_structure"]
    bond = dict(t["our_bond"], source=_src(t["our_bond"]["source"]))
    covenants = []
    for c in t["covenants"]:
        for doc in [c["document"]] + c.get("also_in", []):
            covenants.append({"id": IDS.get(c["id"], c["id"]), "name": c["name"], "document": DOC_KEYS[doc],
                              "family": c["family"], "direction": c["direction"], "limit": c["limit"],
                              "kind": c["kind"], "frequency": c.get("frequency"), "active": c.get("active", True),
                              "inactive_reason": c.get("inactive_reason", ""), "strict": c.get("strict", False),
                              "detail": c.get("detail", ""), "source": _src(c["source"])})
    baskets = [{"id": x["id"], "name": x["name"], "greater_of_amount": x["greater_of_amount"],
                "ebitda_pct": x["ebitda_pct"], "add_on": x["add_on"], "formula_text": x["formula_text"],
                "can_be_secured": x.get("can_be_secured", False), "source": _src(x["source"])} for x in t["baskets"]]
    definitions = [{"id": d["id"], "name": d["id"].replace("_", " "), "text": d["text"], "source": _src(d["source"])}
                   for d in t["definitions"]]
    others = [{"id": IDS.get(o["id"], o["id"]), "name": o["name"], "amount": o.get("amount"), "text": o["text"],
               "source": _src(o["source"])} for o in t["other_terms"]]
    instruments = [{"name": i["name"], "principal": i["principal"], "commitment": i.get("commitment") or None,
                    "maturity_date": i["maturity_date"], "maturity_year_only": i.get("maturity_year_only", False),
                    "rate_type": i["rate_type"], "rate": i["rate"], "sofr_margin": i.get("sofr_margin"),
                    "secured": i["secured"], "bank_facility": i.get("basket") == "credit_facilities",
                    "is_revolver": i.get("is_revolver", False), "source": _src(i["source"])}
                   for i in cap["instruments"]]
    bb = cap["buybacks"]
    debt = {"as_of": cap["as_of"], "cash": cap["cash"], "cash_source": _src(cap["cash_source"]),
            "instruments": instruments,
            "buybacks": {"program_size": bb["program_size"], "cumulative_program": bb["cumulative_program"],
                         "year_to_date": bb["nine_months"], "dividend_per_share": bb["dividend_per_share"],
                         "source": _src(bb["source"])}}
    return copy.deepcopy({"company": t["company"], "our_bond": bond, "covenants": covenants, "baskets": baskets,
                          "definitions": definitions, "other_terms": others, "debt": debt, "not_found": []})


def per_document(answer: dict) -> list:
    """Split an answer into one answer per document, like the button gets back."""
    keys = sorted({s["document"] for s in _all_sources(answer)})
    out = []
    for k in keys:
        a = {"company": answer["company"], "our_bond": answer["our_bond"] if k == "indenture" else None,
             "debt": answer["debt"] if k == "10q" else None, "not_found": []}
        for g in ("covenants", "baskets", "definitions", "other_terms"):
            a[g] = [x for x in answer[g] if x["source"]["document"] == k]
        out.append(a)
    return out


def _all_sources(obj, out=None):
    out = [] if out is None else out
    if isinstance(obj, dict):
        if "quote" in obj and "document" in obj:
            out.append(obj)
        for v in obj.values():
            _all_sources(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _all_sources(v, out)
    return out
