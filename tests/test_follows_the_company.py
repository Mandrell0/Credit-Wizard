"""Everything follows the chosen company: another company's results never show XPO's debt, bond, industry or words, and the
debt table comes from its own SEC numbers without a document being read."""
import datetime as dt
from pathlib import Path
from types import SimpleNamespace as NS

import openpyxl
import pytest
from streamlit.testing.v1 import AppTest

from conftest import BASE
from engine import debt_stack as DS, filing_terms as FT
from engine.bonds import apply
from test_app import APP, all_text


def stack():
    bonds = [DS.Instrument("Notes", "6.75% Senior Unsecured Notes", 743000.0, coupon=.0675, due=2029),
             DS.Instrument("Notes", "6.625% Senior Unsecured Notes", 750000.0, coupon=.06625, due=2034)]
    s = DS.Stack("2026-09-30", "", bonds)
    return s


def test_the_debt_table_comes_from_the_filings():
    cap = FT.capital_structure("SM Energy Co", stack(), 442.0, .042)
    names = [i["name"] for i in cap["instruments"]]
    assert cap["company"] == "SM Energy Co" and any("6.625%" in n for n in names)
    assert all(i["source"].get("tagged") for i in cap["instruments"] if i.get("source"))
    b = apply(FT.terms("SM Energy Co"), cap, None)
    assert b.option is not None and not any("XPO" in w for w in b.warnings)


def doc(pages, text, kind="indenture", date="2026-01-01", fp=""):
    return NS(doc_type=kind, page_count=pages, date=date, fingerprint=fp or f"{kind}{pages}{date}",
              pages=[NS(text=text)])


@pytest.fixture(scope="module")
def names():
    """The app's own names (its screens share one namespace)."""
    import re
    src = (Path(APP).parent / "ui" / "documents.py").read_text(encoding="utf-8")
    ns = {"re": re, "ai": NS(BANK_TYPES=("revolver", "term_loan"))}
    for name in ("rate_words", "own_indenture", "split_needed"):
        i = src.index(f"def {name}(")
        exec(src[i:src.index("\n\n\n", i)], ns)
    return ns


def test_only_the_bonds_own_indenture_and_the_newest_agreement_are_needed(names):
    own = doc(120, "6.625% Senior Notes due 2034 " * 9)
    other = doc(145, "7% Senior Notes due 2032 " * 9 + "6.625% Senior Notes due 2034")
    short = doc(5, "6.625% Senior Notes due 2034 " * 4)
    old, new = doc(150, "", "term_loan", "2022-08-02"), doc(210, "", "term_loan", "2026-01-30")
    tiny = doc(12, "", "term_loan", "2026-06-01")
    docs = [other, short, own, old, new, tiny]
    need, rest = names["split_needed"](docs, {"coupon": .06625, "maturity_date": "2034-12-31"})
    assert need == [own, new] and len(rest) == 4
    # a bond whose own indenture is not there: another bond's is never offered in its place
    need, _ = names["split_needed"](docs, {"coupon": .08375, "maturity_date": "2028-12-31"})
    assert need == [new]


def test_another_company_never_shows_xpo(tmp_path, monkeypatch):
    wb = openpyxl.load_workbook(BASE)
    for ws in wb:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and "XPO" in c.value and not c.value.startswith("="):
                    c.value = c.value.replace("XPO, Inc.", "Acme Energy").replace("XPO", "Acme Energy")
    # (the saved values are needed too, so the copy is made from them)
    vals = openpyxl.load_workbook(BASE, data_only=True)
    for ws in vals:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and "XPO" in c.value:
                    c.value = c.value.replace("XPO, Inc.", "Acme Energy").replace("XPO", "Acme Energy")
    path = tmp_path / "acme.xlsx"
    vals.save(path)
    data = path.read_bytes()
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Interpret the Results"
    at.run()
    at.session_state["use_samples"] = True              # the samples were tried first, then the person's own model
    at.session_state["use_sample_docs"] = True
    at.run()
    from engine import documents as D
    folder = Path(APP).parent / "fixtures" / "segments" / "docs"
    tenks = [D.load(folder, p.stem) for p in sorted(folder.glob("*.json"))]
    at.session_state["sec_core"] = {"cik": 1166003, "ticker": "XPO", "name": "XPO, Inc.", "since": "2021-12-24",
                                    "tenks": tenks, "guides": [], "eightks": []}     # and XPO's filings pulled
    at.session_state["bond_built"] = ("acme.xlsx", data, data, "Acme Energy")
    at.run()
    assert not at.exception, at.exception
    bundle = at.session_state["base_bundle"]
    assert "XPO" not in str(bundle["terms"].get("company")) and "XPO" not in str(bundle["capital_structure"])
    assert not any(c.key in ("story_example", "report_example") for c in at.checkbox)
    assert not any(b.key in ("story_file", "report_file") for b in at.get("download_button"))   # no XPO file for the AI
    for t in [t for t in at.tabs if t.label in ("Credit Story", "Pitch Report")] + list(at.tabs[:4]):
        words = " ".join(str(x.value) for k in ("markdown", "caption", "info", "warning", "subheader") for x in getattr(t, k))
        assert "XPO" not in words and "ransportation" not in words, t.label


def test_a_combined_model_uses_the_buyers_industry():
    from engine.default_history import lookup_sic
    assert lookup_sic("SM Energy Co + Civitas Resources", online=False) == lookup_sic("SM Energy Co", online=False)
    assert lookup_sic("XPO, Inc. + Acme", online=False)["sic"] == lookup_sic("XPO, Inc.", online=False)["sic"]


def test_the_model_function_reads_its_documents_in_the_yellow_first_tab(tmp_path, monkeypatch):
    monkeypatch.setenv("CREDIT_SEGMENT_CACHE", str(tmp_path))
    from engine import documents as D
    folder = Path(APP).parent / "fixtures" / "segments" / "docs"
    tenks = [D.load(folder, p.stem) for p in sorted(folder.glob("*.json"))]
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Build and Improve the Model"
    at.session_state["sec_core"] = {"cik": 1166003, "ticker": "XPO", "name": "XPO, Inc.", "since": "2021-12-24",
                                    "tenks": tenks, "guides": [], "eightks": [], "eight_list": []}
    at.run()
    assert not at.exception, at.exception
    first = at.tabs[0]
    assert first.label == f"Read your documents first ({len(tenks)})"
    assert "#FFE08A" in " ".join(str(m.value) for m in at.markdown)                       # yellow
    words = [str(m.value) for m in first.markdown]
    assert "Download the file and paste the message below to AI (Claude preferred)." in words and "#### Recommended" in words
    assert len([t for t in first.text_area if t.key.startswith("seg_paste_")]) == len(tenks)
    assert any(e.label.startswith("For a deeper analysis") for e in first.expander)       # guidance is optional
    assert any("still to read" in str(m.value) for m in at.tabs[3].markdown)              # the other tabs say so
