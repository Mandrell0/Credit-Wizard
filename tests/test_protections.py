"""Milestone 6: the covenant terms at the end of Results, and the Excel export."""

import pytest

from conftest import ROOT
from extraction_helpers import saved_bundle

from engine import documents as D
from engine import extraction as X
from engine import protections as P


@pytest.fixture(scope="module")
def xpo():
    from engine.terms import terms_from_dict
    return terms_from_dict(saved_bundle()["terms"])


def notes_for(terms):
    from engine.notes import tiered_notes
    return tiered_notes(terms, {})


def test_tier_one_notes_are_the_table_and_the_rest_go_underneath(xpo):
    rows, below = P.summary(notes_for(xpo), xpo.other_terms)
    assert [r.name for r in rows] == ["Bank maintenance tests", "Cross-acceleration", "Unlimited restricted payments",
                                      "Ranking and new secured debt"]
    assert all(r.sources and r.where and r.quote for r in rows)              # every row has a page and a quote
    names = [b.name for b in below]
    assert names[:2] == ["Covenant fall-away", "Change of control put"] and "Equity cure" in names
    assert "Term Loan A springing maturity" in names                         # named from the term itself
    assert all(b.pages for b in below)


def test_no_blockers_are_asked_for_or_shown():
    text = X.instructions(X.FREE)
    assert "lme_" not in text and "Exposed:" not in text
    assert not any(o["id"].startswith("lme_") for o in saved_bundle()["terms"]["other_terms"])


def test_a_missing_protection_says_not_found(xpo):
    notes = [n for n in notes_for(xpo) if "change_of_control" not in n.ids]
    others = {k: v for k, v in xpo.other_terms.items() if k != "change_of_control"}
    rows, _ = P.summary(notes, others)
    assert rows[-1].name == "Change of control put" and rows[-1].text == P.NOT_FOUND and rows[-1].color == "red"


def test_a_document_can_be_read_again(tmp_path):
    from extraction_helpers import _all_sources, perfect_answer, per_document
    doc = D.load_or_read((ROOT / "XPO - 7.125% Bond Indenture.pdf").read_bytes(), "XPO - 7.125% Bond Indenture.pdf",
                         ROOT / "document_cache")
    answer = next(a for a in per_document(perfect_answer()) if _all_sources(a)[0]["document"] == "indenture")
    X.save_run(X.free_document_run(answer, doc), tmp_path)
    companies, unread = X.group_companies([doc], tmp_path)
    assert len(companies) == 1 and unread == []
    companies, unread = X.group_companies([doc], tmp_path, again={doc.fingerprint})
    assert len(companies) == 1 and unread == [doc]      # the saved reading is used until the new one is in
