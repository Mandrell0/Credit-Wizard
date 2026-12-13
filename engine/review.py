"""Milestone 5: the review step. Only the items where a person has to decide something:

* DISAGREE     a term read from the documents differs from the saved terms for the same company
* PLACEHOLDER  a value Claude could only partly find (e.g. a bond maturity given only as a year)
* MISSING      a saved term not found in the documents, or a credit agreement with no maintenance covenant
* UNVERIFIED   a quote that is not on any page of the document
* DATES        a document with no date, or a 10-Q / 10-K that is probably out of date

Every other term is shown on the Results tab ("Terms and sources") and is not repeated here.

A decision is a small dict saved per company:
    {"choice": "saved" | "documents" | "type" | "keep" | "remove" | "add" | "confirm",
     "target": {"group": ..., "id": ...}, "set": {field: value, ...}, "add": item or None}
apply() replays the decisions on the terms read from the documents. Nothing company-specific lives here.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import documents as D
from . import extraction as X

DISAGREE, PLACEHOLDER, MISSING, UNVERIFIED, DATES = "disagree", "placeholder", "missing", "unverified", "dates"
KIND_LABELS = {DISAGREE: "Documents and saved terms disagree", PLACEHOLDER: "Only partly found",
               MISSING: "Not found in the documents", UNVERIFIED: "Quote not found", DATES: "Document date"}
STALE_DAYS = 135          # a 10-Q older than this (about 4.5 months) probably has a newer quarter out
FULL_DATE = re.compile(r"(?:January|February|March|April|May|June|July|August|September|October|November|"
                       r"December)\s+\d{1,2},\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}", re.I)


@dataclass
class Choice:
    key: str                  # saved, documents, type, keep, remove, add, confirm
    label: str
    value: str = ""           # what this choice means, in words
    source: Optional[dict] = None   # the page and quote behind it
    set: dict = field(default_factory=dict)
    add: Optional[dict] = None


@dataclass
class Item:
    id: str
    kind: str
    title: str
    detail: str
    target: dict
    choices: list
    fields: tuple = ()        # what can be typed: amount, pct, limit, date, page, quote, family, direction
    document: str = ""        # document key that typed pages and quotes refer to

    @property
    def tag(self) -> str:
        return hashlib.sha1(self.id.encode()).hexdigest()[:10]


# ---------------------------------------------------------------- helpers

def _src_text(src: Optional[dict], terms: dict) -> str:
    if not src:
        return ""
    info = (terms.get("documents") or {}).get(src.get("document"), {})
    doc = D.TYPE_LABELS.get(info.get("type"), info.get("short_name", src.get("document", "")))
    return f"{doc} p.{src.get('page')}, {src.get('section', '')}: “{src.get('quote', '')}”"


def _remap(src: Optional[dict], saved_terms: dict, terms: dict) -> Optional[dict]:
    """A saved term's source, with its document key changed to the key of the same document type here."""
    if not src:
        return src
    want = (saved_terms.get("documents") or {}).get(src.get("document"), {}).get("type")
    key = next((k for k, i in (terms.get("documents") or {}).items() if i.get("type") == want), src.get("document"))
    return {**src, "document": key}


def _alias(i: str) -> str:
    return X.ALIASES.get(i, i)


def _year_only(date: str, src: Optional[dict]) -> bool:
    return bool(date) and date.endswith("-12-31") and not FULL_DATE.search((src or {}).get("quote", ""))


# ---------------------------------------------------------------- finding the open items

def find_items(bundle: dict, saved: Optional[dict] = None, today: Optional[dt.date] = None) -> list:
    """Every open item for these terms (read from documents, quotes already checked). `saved` is the saved
    terms bundle for the same company, if there is one."""
    today = today or dt.date.today()
    terms = bundle["terms"]
    items = []
    saved_f = X._from_types(saved, {d.get("type") for d in terms["documents"].values()}) if saved else None
    st_ = saved_f["terms"] if saved_f else {}

    # ---- our bond
    eb, sb = terms.get("our_bond"), st_.get("our_bond")
    if eb and _year_only(eb.get("maturity_date", ""), eb.get("source")):
        ch = [Choice("type", "Type the exact maturity date")]
        if sb and str(sb.get("maturity_date", ""))[:4] == eb["maturity_date"][:4]:
            ch.insert(0, Choice("saved", "Use the saved date", sb["maturity_date"], _remap(sb["source"], saved["terms"], terms),
                                {"maturity_date": sb["maturity_date"]}))
        items.append(Item("placeholder:our_bond:maturity", PLACEHOLDER, f"{eb['name']}: exact maturity date",
                          f"The documents read give only the year ({eb['maturity_date'][:4]}), so "
                          f"{eb['maturity_date']} is a placeholder. It sets when the bond matures in the results.",
                          {"group": "our_bond"}, ch, ("date", "page", "quote"), eb["source"]["document"]))
    elif eb and sb:
        diff = [k for k in ("coupon", "principal") if not X._close(eb.get(k), sb.get(k))]
        if eb.get("maturity_date") != sb.get("maturity_date"):
            diff.append("maturity_date")
        if bool(eb.get("secured")) != bool(sb.get("secured")):
            diff.append("secured")
        if diff:
            items.append(Item("disagree:our_bond", DISAGREE, f"Our bond: {', '.join(d.replace('_', ' ') for d in diff)}",
                              "The bond read from the indenture differs from the saved bond.", {"group": "our_bond"},
                              [Choice("documents", "Keep the documents' value", X.bond_value(eb), eb.get("source")),
                               Choice("saved", "Use the saved value", X.bond_value(sb),
                                      _remap(sb.get("source"), saved["terms"], terms), {k: sb.get(k) for k in diff})]))

    # ---- covenants (matched like the comparison: same kind, ratio type and document type)
    left = list(terms["covenants"])
    for c in st_.get("covenants", []):
        sig = X._cov_sig(st_, c)
        same = [x for x in left if X._cov_sig(terms, x) == sig]
        match = next((x for x in same if X._close(x["limit"], c["limit"])), same[0] if same else None)
        src = _remap(c.get("source"), saved["terms"], terms)
        if not match:
            add = {**copy.deepcopy(c), "source": src, "document": src["document"], "also_in": [],
                   "is_our_bond": (terms["documents"].get(src["document"], {}).get("type") == "indenture")}
            items.append(Item(f"missing:covenants:{c['id']}", MISSING, c["name"],
                              "This saved covenant was not found in the documents read.", {"group": "covenants"},
                              [Choice("add", "Add the saved covenant", X.covenant_value(c), src, add=add),
                               Choice("confirm", "Leave it out (it is not in these documents)")]))
            continue
        left.remove(match)
        if not (X._close(match["limit"], c["limit"]) and match["direction"] == c["direction"] and
                bool(match.get("active", True)) == bool(c.get("active", True))):
            items.append(Item(f"disagree:covenants:{match['id']}", DISAGREE, match["name"],
                              "The limit read from the documents differs from the saved covenant.",
                              {"group": "covenants", "id": match["id"]},
                              [Choice("documents", "Keep the documents' value", X.covenant_value(match), match["source"]),
                               Choice("saved", "Use the saved value", X.covenant_value(c), src,
                                      {"limit": c["limit"], "direction": c["direction"],
                                       "active": c.get("active", True), "source": src}),
                               Choice("type", "Type a different limit")], ("limit", "page", "quote"),
                              match["source"]["document"]))

    # ---- baskets and other terms with amounts
    for group, fields_ in (("baskets", ("greater_of_amount", "ebitda_pct", "add_on")), ("other_terms", ("amount",))):
        mine = {_alias(i["id"]): i for i in terms.get(group, [])}
        value = X.basket_value if group == "baskets" else (lambda o: X._money(o.get("amount")) if o.get("amount")
                                                           else "found")
        for s in st_.get(group, []):
            sid = _alias(s["id"])
            src = _remap(s.get("source"), saved["terms"], terms)
            e = mine.get(sid)
            if e is None:
                items.append(Item(f"missing:{group}:{sid}", MISSING, s.get("name") or sid,
                                  "This saved term was not found in the documents read.", {"group": group},
                                  [Choice("add", "Add the saved term", value(s), src,
                                          add={**copy.deepcopy(s), "source": src}),
                                   Choice("confirm", "Leave it out (it is not in these documents)")]))
                continue
            differs = [f for f in fields_ if not X._close(e.get(f), s.get(f)) and
                       not (group == "other_terms" and (e.get(f) is None or s.get(f) is None))]
            if differs:
                items.append(Item(
                    f"disagree:{group}:{e['id']}", DISAGREE, e.get("name") or sid,
                    "The documents and the saved terms give different amounts. They may quote different clauses: "
                    "read both quotes before choosing.", {"group": group, "id": e["id"]},
                    [Choice("documents", "Keep the documents' value", value(e), e.get("source")),
                     Choice("saved", "Use the saved value", value(s), src,
                            {**{f: s.get(f) for f in fields_}, "source": src,
                             **({"formula_text": s["formula_text"]} if s.get("formula_text") else {})}),
                     Choice("type", "Type a different amount")],
                    ("amount", "pct", "page", "quote") if group == "baskets" else ("amount", "page", "quote"),
                    (e.get("source") or {}).get("document", "")))

    # ---- a credit agreement with no maintenance covenant
    for key, info in terms["documents"].items():
        if info.get("type") not in X.BANK_TYPES:
            continue
        if any(c["kind"] == "maintenance" and key in [c["document"]] + c.get("also_in", [])
               for c in terms["covenants"]):
            continue
        items.append(Item(f"missing:maintenance:{key}", MISSING,
                          f"No maintenance covenant found in the {D.TYPE_LABELS.get(info['type'], key).lower()}",
                          "Bank agreements usually test a ratio every quarter. If this one does, type it in; if it "
                          "really has none, confirm.", {"group": "covenants"},
                          [Choice("confirm", "Confirm: it has no maintenance covenant"),
                           Choice("type", "Type the covenant")],
                          ("family", "direction", "limit", "page", "quote"), key))

    # ---- quotes not found anywhere
    def unverified(group, item, label):
        src = item.get("source") or {}
        if src.get("check") != D.NOT_FOUND:
            return
        iid = item.get("id", group)
        ch = [Choice("type", "Fix the page or quote"), Choice("keep", "Keep it as it is (I checked it)")]
        if group in ("covenants", "baskets", "definitions", "other_terms"):
            ch.append(Choice("remove", "Remove this term"))
        items.append(Item(f"unverified:{group}:{iid}", UNVERIFIED, label,
                          f"This quote is not in the document: {_src_text(src, terms)}",
                          {"group": group, "id": iid} if group != "our_bond" else {"group": group}, ch,
                          ("page", "quote"), src.get("document", "")))
    if eb:
        unverified("our_bond", eb, eb["name"])
    for g in ("covenants", "baskets", "definitions", "other_terms"):
        for it in terms.get(g, []):
            unverified(g, it, it.get("name") or it["id"])
    cap = bundle.get("capital_structure") or {}
    for ins in cap.get("instruments", []):
        unverified("instruments", ins, ins["name"])

    # ---- document dates: only when one is missing or the latest filing looks old
    for key, info in terms["documents"].items():
        label = D.TYPE_LABELS.get(info.get("type"), key)
        date = info.get("date")
        if not date:
            items.append(Item(f"dates:{key}", DATES, f"{label}: no date", "The date could not be read from the "
                              "first pages. Type it so the app knows how current the terms are.",
                              {"group": "dates", "id": key}, [Choice("type", "Type the date")], ("date",), key))
        elif info.get("type") in ("10q", "10k"):
            try:
                age = (today - dt.date.fromisoformat(date[:10])).days
            except ValueError:
                continue
            if age > STALE_DAYS:
                items.append(Item(f"dates:{key}:{date[:10]}", DATES, f"{label} is {age} days old",
                                  f"It covers the period to {date[:10]}. A newer filing is probably out: upload it "
                                  "to update the debt table.", {"group": "dates", "id": key},
                                  [Choice("confirm", "Keep using it"), Choice("type", "Its date is wrong: type it")],
                                  ("date",), key))
    return items


# ---------------------------------------------------------------- applying decisions

def _find(bundle: dict, target: dict):
    group, iid = target.get("group"), target.get("id")
    t = bundle["terms"]
    if group == "our_bond":
        return t.get("our_bond")
    if group == "instruments":
        return next((i for i in (bundle.get("capital_structure") or {}).get("instruments", []) if i["id"] == iid), None)
    return next((i for i in t.get(group, []) if i.get("id") == iid), None)


def apply(bundle: dict, decisions: dict) -> dict:
    """The terms with every decision applied (a new copy)."""
    out = copy.deepcopy(bundle)
    for d in decisions.values():
        target, choice = d.get("target") or {}, d.get("choice")
        if target.get("group") == "dates":
            if d.get("set", {}).get("date"):
                info = out["terms"]["documents"].get(target.get("id"))
                if info is not None:
                    info["date"] = d["set"]["date"]
            continue
        if choice == "add" and d.get("add"):
            group = target["group"]
            if not any(i.get("id") == d["add"].get("id") for i in out["terms"].setdefault(group, [])):
                out["terms"][group].append(copy.deepcopy(d["add"]))
            continue
        item = _find(out, target)
        if item is None:
            continue
        if choice == "remove":
            lst = out["terms"].get(target["group"], [])
            lst[:] = [i for i in lst if i is not item]
            continue
        for k, v in (d.get("set") or {}).items():
            if k == "source" and v.get("typed") and not v.get("quote"):
                item["source"] = dict(v)               # typed in with no quote: never keep the AI's old quote
            elif k == "source":
                item["source"] = {**(item.get("source") or {}), **v}
            else:
                item[k] = v
        if target["group"] == "our_bond" and "maturity_date" in (d.get("set") or {}):
            cap = out.get("capital_structure") or {}
            for ins in cap.get("instruments", []):
                if ins.get("is_our_bond"):
                    ins["maturity_date"], ins["maturity_year_only"] = item["maturity_date"], False
    out["terms"]["tiered_notes"] = X._notes(out["terms"])
    return out


def open_items(items: list, decisions: dict) -> list:
    return [i for i in items if i.id not in decisions]


def decision(item: Item, choice: Choice, typed: Optional[dict] = None) -> dict:
    """The decision to save for this item and choice. `typed` holds what the person typed, already in the
    terms' units ($ thousands, decimals), with a source {document, page, section, quote}."""
    d = {"choice": choice.key, "target": item.target, "set": dict(choice.set), "add": choice.add,
         "title": item.title, "label": choice.label, "when": dt.datetime.now().isoformat(timespec="seconds")}
    if choice.key != "type" or not typed:
        return d
    src = typed.get("source")
    s = {}
    if "date" in typed:
        key = "date" if item.target.get("group") == "dates" else "maturity_date"
        s[key] = typed["date"]
    if "limit" in typed:
        s["limit"] = typed["limit"]
    if "amount" in typed:
        s["greater_of_amount" if item.target.get("group") == "baskets" else "amount"] = typed["amount"]
    if "pct" in typed:
        s["ebitda_pct"] = typed["pct"]
    if src:
        s["source"] = src
    if item.id.startswith("missing:maintenance:"):
        fam = typed.get("family", "secured_leverage")
        names = {"secured_leverage": "Secured net leverage", "total_leverage": "Total net leverage",
                 "gross_leverage": "Total leverage (gross)",
                 "coverage": "Interest coverage"}
        d["choice"], d["set"] = "add", {}
        d["add"] = {"id": f"typed_{fam}_{item.document}", "name": f"{names.get(fam, fam)} (typed in)",
                    "document": item.document, "also_in": [], "family": fam,
                    "direction": typed.get("direction", "max"), "limit": typed["limit"], "kind": "maintenance",
                    "frequency": "quarterly", "active": True, "inactive_reason": "", "strict": False,
                    "detail": "Typed in on the Review.", "is_our_bond": False, "source": src}
        return d
    d["set"] = s
    return d


# ---------------------------------------------------------------- saving decisions per company

def decisions_path(folder: Path, company: str) -> Path:
    return Path(folder) / "reviews" / f"{X._slug(X.company_key(company))}.json"


def load_decisions(folder: Path, company: str) -> dict:
    p = decisions_path(folder, company)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (ValueError, OSError):
        return {}


def save_decisions(folder: Path, company: str, decisions: dict) -> None:
    p = decisions_path(folder, company)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(decisions, indent=1, default=str), encoding="utf-8")
