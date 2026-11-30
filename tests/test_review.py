"""Milestone 5: the review step lists only what needs a person, and applies the decisions."""

import datetime as dt

import pytest

from conftest import ROOT
from extraction_helpers import _all_sources, perfect_answer, per_document, saved_bundle

from engine import documents as D
from engine import extraction as X
from engine import review as RV

FILES = ["XPO - 7.125% Bond Indenture.pdf", "XPO Revolver CA.pdf", "XPO term loan a CA.pdf", "XPO 2026 Q3 10Q.pdf"]
TODAY = dt.date(2026, 11, 28)


def xpo_answers(lien=(480000, 0.30), maturity="2031-12-31") -> list:
    """Per-document answers like the real XPO run: the 'other liens' basket and a year-only maturity."""
    out = per_document(perfect_answer())
    for a in out:
        for b in a["baskets"]:
            if b["id"] == "general_liens" and lien:
                b["greater_of_amount"], b["ebitda_pct"] = lien
        if a["our_bond"] and maturity:
            a["our_bond"]["maturity_date"] = maturity
    return out


@pytest.fixture(scope="module")
def docs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("docs")
    return [D.load_or_read((ROOT / f).read_bytes(), f, folder) for f in FILES]


def company_bundle(docs, answers, folder):
    by_type = {_all_sources(a)[0]["document"]: a for a in answers}
    for d in docs:
        X.save_run(X.free_document_run(by_type[d.doc_type], d), folder)
    companies, _ = X.group_companies(docs, folder)
    return X.company_result(companies[0], docs)["bundle"]


def test_a_perfect_read_has_nothing_to_review(docs, tmp_path):
    b = company_bundle(docs, per_document(perfect_answer()), tmp_path)
    assert RV.find_items(b, saved_bundle(), TODAY) == []


def test_the_xpo_run_shows_exactly_the_lien_basket_and_the_maturity(docs, tmp_path):
    b = company_bundle(docs, xpo_answers(), tmp_path)
    items = RV.find_items(b, saved_bundle(), TODAY)
    assert [(i.kind, i.title) for i in items] == [
        (RV.PLACEHOLDER, "7.125% Senior Notes due 2031: exact maturity date"),
        (RV.DISAGREE, "General lien basket")]
    lien = items[1]
    assert [c.key for c in lien.choices] == ["documents", "saved", "type"]
    assert lien.choices[1].set["greater_of_amount"] == 150000


def test_decisions_are_applied_and_saved(docs, tmp_path):
    b = company_bundle(docs, xpo_answers(), tmp_path / "runs")
    bond_item, lien = RV.find_items(b, saved_bundle(), TODAY)
    decisions = {lien.id: RV.decision(lien, lien.choices[1]),                  # use the saved $150mm
                 bond_item.id: RV.decision(bond_item, bond_item.choices[0])}  # use the saved June 1, 2031
    RV.save_decisions(tmp_path, "XPO, Inc.", decisions)
    assert RV.load_decisions(tmp_path, "XPO Inc") == decisions                  # same company, any spelling
    out = RV.apply(b, decisions)
    assert next(x for x in out["terms"]["baskets"] if x["id"] == "general_liens")["greater_of_amount"] == 150000
    assert out["terms"]["our_bond"]["maturity_date"] == "2031-06-01"
    ours = next(i for i in out["capital_structure"]["instruments"] if i["is_our_bond"])
    assert ours["maturity_date"] == "2031-06-01"
    assert RV.open_items(RV.find_items(b, saved_bundle(), TODAY), decisions) == []
    assert b["terms"]["our_bond"]["maturity_date"] == "2031-12-31"             # the original is untouched


def test_a_typed_value_and_a_removed_term(docs, tmp_path):
    b = company_bundle(docs, xpo_answers(), tmp_path)
    _, lien = RV.find_items(b, saved_bundle(), TODAY)
    src = {"document": "indenture", "page": 38, "section": "Permitted Liens (25)", "quote": "the greater of $480 million"}
    d = RV.decision(lien, lien.choices[2], {"amount": 500000, "pct": 0.25, "source": src})
    out = RV.apply(b, {lien.id: d})
    x = next(x for x in out["terms"]["baskets"] if x["id"] == "general_liens")
    assert (x["greater_of_amount"], x["ebitda_pct"], x["source"]["page"]) == (500000, 0.25, 38)
    gone = RV.apply(b, {"r": {"choice": "remove", "target": {"group": "baskets", "id": "general_liens"}}})
    assert not any(x["id"] == "general_liens" for x in gone["terms"]["baskets"])


def test_missing_terms_unverified_quotes_and_old_filings(docs, tmp_path):
    answers = xpo_answers(lien=None, maturity=None)
    for a in answers:
        a["baskets"] = [x for x in a["baskets"] if x["id"] != "general_rp"]             # a basket not found
        a["covenants"] = [c for c in a["covenants"] if c["document"] != "revolver"]     # no bank test
        for c in a["covenants"][:1]:
            c["source"]["quote"] = "words that are on no page at all"                    # an invented quote
    b = company_bundle(docs, answers, tmp_path)
    kinds = {(i.kind, i.id.split(":")[1]) for i in RV.find_items(b, saved_bundle(), dt.date(2027, 6, 1))}
    assert (RV.MISSING, "baskets") in kinds and (RV.MISSING, "maintenance") in kinds
    assert (RV.UNVERIFIED, "covenants") in kinds
    assert (RV.DATES, "10q") in kinds                                                   # 8 months old by then
    add = next(i for i in RV.find_items(b, saved_bundle(), TODAY) if i.id == "missing:baskets:general_rp")
    out = RV.apply(b, {add.id: RV.decision(add, add.choices[0])})
    assert any(x["id"] == "general_rp" for x in out["terms"]["baskets"])
