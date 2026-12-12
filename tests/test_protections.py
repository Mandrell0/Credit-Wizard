"""Milestone 6: the covenant terms at the end of Results, and the Excel export."""

import pytest

from conftest import ROOT
from extraction_helpers import saved_bundle

from engine import documents as D
from engine import export as XL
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


@pytest.mark.parametrize("text,value,fmt", [
    ("$1,234mm", 1234, '"$"#,##0"mm"'), ("-$5.5mm", -5.5, '"$"#,##0.0"mm"'), ("2.35x", 2.35, '0.00"x"'),
    ("-3.20x", -3.2, '0.00"x"'), ("69.4%", 0.694, "0.0%"), ("2,365", 2365, "#,##0"),
    ("n.a.", "n.a.", None), ("Available", "Available", None), ("+200bp", "+200bp", None)])
def test_shown_numbers_become_real_numbers(text, value, fmt):
    v, f = XL.number(text)
    assert (v, f) == (value, fmt)


def test_the_workbook_keeps_numbers_and_colours():
    palette = {"red": ("#f5c6cb", "#721c24"), "green": ("#c3e6cb", "#155724")}
    tables = [{"sheet": s, "title": "FCCR", "first": "", "columns": ["2025A", "LTM"],
               "rows": [{"label": "CREDIT FCCR", "formula": "(EBITDA − capex) ÷ interest", "cls": "",
                         "cells": [{"text": "1.10x", "color": "red", "under": ""},
                                   {"text": "2.63x", "color": "green", "under": ""}]}]}
              for s in ("Base case", "Downside case")]
    out = XL.read_back(XL.workbook(tables, palette, heading="ACME", units="$ millions"))
    assert list(out) == ["Base case", "Downside case"]
    row = next(r for r in out["Base case"] if r[0][0] == "CREDIT FCCR")
    assert [v for v, _ in row[2:4]] == [1.10, 2.63]
    assert [c for _, c in row[2:4]] == ["00F5C6CB", "00C3E6CB"]
