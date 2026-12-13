"""Milestone 4: AI extraction (free, through claude.ai). A 'perfect' answer built from the hand-entered XPO
terms stands in for Claude's answer."""

import json

from conftest import ROOT

import pytest

from extraction_helpers import perfect_answer, per_document, saved_bundle

from engine import documents as D
from engine import extraction as X
from engine.analysis import Options, analyze
from engine.terms import capital_structure_from_dict, terms_from_dict

FILES = ["XPO - 7.125% Bond Indenture.pdf", "XPO Revolver CA.pdf", "XPO term loan a CA.pdf", "XPO 2026 Q3 10Q.pdf"]


@pytest.fixture(scope="module")
def docs():
    return [D.read_pdf((ROOT / f).read_bytes(), f) for f in FILES]


@pytest.fixture(scope="module")
def keyed(docs):
    return X.document_keys(docs)


@pytest.fixture(scope="module")
def result(keyed, docs):
    return X.result_from(X.merge(per_document(perfect_answer())), keyed, docs)


# ------------------------------------------------------------------ the combined file (free version)

def test_documents_get_keys_by_type(keyed):
    assert list(keyed) == ["indenture", "revolver", "term_loan", "10q"]


def test_combined_file_has_every_cited_page_and_is_much_smaller(keyed):
    text, parts = X.build_file(keyed)
    types = {"indenture": "indenture", "revolver": "revolver", "tla": "term_loan", "10q": "10q"}
    bundle = saved_bundle()
    for i in bundle["capital_structure"]["instruments"]:
        i.pop("issue_source", None)     # issue dates are typed in the debt table, not read by the AI (yet)
    cited = {(types[s["document"]], s["page"]) for s in D.collect_sources(bundle) if s["document"] in types}
    included = {(p.key, n) for p in parts for n in p.pages}
    assert cited <= included, sorted(cited - included)
    full = sum(p.full_tokens for p in parts)
    assert X.tokens(text) < 0.35 * full
    for key, doc in keyed.items():      # the app sends one document per claude.ai file
        assert X.tokens(X.document_file(doc)) < X.FREE_PLAN_WARNING_TOKENS, key
    assert text.startswith("INSTRUCTIONS FOR THE AI")
    assert '<page document="revolver" number="131">' in text and "7.13 Financial Covenants" in text
    assert "3.00:1.00" in text and "Fall-Away Event" in text
    assert '<page document="indenture" number="59">' in text          # 4.03 debt covenant
    assert '<page document="10q" number="24">' in text                # the debt note
    assert '<page document="indenture" number="129">' in text and "June 1, 2031" in text   # exact maturity


def test_pages_can_be_added_or_whole_documents_included(keyed):
    _, parts = X.build_file(keyed, extra_pages={"revolver": [100, 101, 999]}, whole={"10q"})
    by = {p.key: p for p in parts}
    assert 100 in by["revolver"].pages and 101 in by["revolver"].pages and 999 not in by["revolver"].pages
    assert by["10q"].pages == list(range(1, 50)) and by["10q"].whole


def test_instructions_are_general_not_company_specific():
    text = X.instructions(X.FREE)
    assert "XPO" not in text and "$ THOUSANDS" in text and "word for word" in text
    assert '"additionalProperties":false' in text                      # it spells out the answer layout
    assert "continue" in text


# ------------------------------------------------------------------ reading a pasted answer

def test_pasted_answer_with_extra_text_and_code_marks_is_read():
    a = perfect_answer()
    pasted = "Here is the JSON you asked for:\n```json\n" + json.dumps(a, indent=1) + "\n```\nLet me know!"
    assert X.parse_answer(pasted) == a


def test_answer_in_two_parts_is_joined():
    s = json.dumps(perfect_answer())
    assert X.parse_answer([s[:7000], s[7000:], ""]) == perfect_answer()


def test_cut_off_answer_asks_claude_to_continue():
    with pytest.raises(X.AnswerError) as e:
        X.parse_answer(json.dumps(perfect_answer())[:5000])
    assert "partway" in e.value.problems[0] and "continue" in e.value.fix_message.lower()


def test_wrong_layout_gives_plain_problems_and_a_fix_message():
    a = perfect_answer()
    a["covenants"][0]["kind"] = "sometimes"
    a["baskets"][0]["greater_of_amount"] = "a lot"
    del a["our_bond"]["coupon"]
    with pytest.raises(X.AnswerError) as e:
        X.parse_answer(json.dumps(a))
    text = " | ".join(e.value.problems)
    assert "kind is 'sometimes'" in text and "greater_of_amount should be number" in text
    assert "our_bond is missing 'coupon'" in text
    assert "corrected JSON" in e.value.fix_message
    with pytest.raises(X.AnswerError, match="not valid JSON"):
        X.parse_answer("{\"company\": oops}")
    with pytest.raises(X.AnswerError, match="empty"):
        X.parse_answer(["", "  "])


# ------------------------------------------------------------------ conversion, checks, comparison

def test_bank_tests_from_two_credit_agreements_are_merged(result):
    covs = {c["id"]: c for c in result["bundle"]["terms"]["covenants"]}
    assert covs["bank_secured_net_leverage"]["document"] == "revolver"
    assert covs["bank_secured_net_leverage"]["also_in"] == ["term_loan"]
    assert len(covs) == 6


def test_every_quote_is_verified_and_the_terms_load(result):
    assert result["counts"][D.FOUND] == 33 and result["counts"]["corrected"] == 0
    assert result["problems"] == []
    t = terms_from_dict(result["bundle"]["terms"])
    cap = capital_structure_from_dict(result["bundle"]["capital_structure"])
    assert t.bond_short_name == "7.125% 2031 notes" and cap.total_debt == 3207000
    assert next(i for i in cap.instruments if i.is_our_bond).principal == 450000
    assert {i.name for i in cap.instruments if i.basket == "credit_facilities"} == \
        {"Revolving credit facility", "Term Loan A", "Term Loan B"}


def test_results_tab_engine_runs_on_extracted_terms(result, terms, cap, sp):
    from conftest import BASE
    ext = analyze([BASE], terms_from_dict(result["bundle"]["terms"]),
                  capital_structure_from_dict(result["bundle"]["capital_structure"]), sp, Options())
    saved = analyze([BASE], terms, cap, sp, Options())
    a, b = ext.scenarios[0], saved.scenarios[0]
    for period in ("LTM", "2027P"):
        got = {t.family: t.results for t in a.covenant_tests[period]}
        want = {t.family: t.results for t in b.covenant_tests[period]}
        assert got.keys() == want.keys()
        for fam in want:
            assert {k: v.display for k, v in got[fam].items()} == {k: v.display for k, v in want[fam].items()}
    assert ext.tiered_notes and ext.tiered_notes[0].tier == 1
    assert not any("not available" in n.text for n in ext.tiered_notes)


def test_comparison_with_the_answer_key(result):
    comps = X.compare(result["bundle"], saved_bundle())
    assert X.score(comps) == (26, 26)
    assert all(c.result == X.SAME for c in comps)


def test_a_10q_only_run_is_compared_only_with_10q_terms(keyed, docs):
    a = perfect_answer()
    only = {"10q": keyed["10q"]}
    part = {"company": a["company"], "our_bond": None, "covenants": [], "baskets": [], "definitions": [],
            "other_terms": [], "debt": a["debt"], "not_found": []}
    comps = X.compare(X.result_from(part, only, docs)["bundle"], saved_bundle())
    assert {c.group for c in comps} == {"Debt (10-Q)"} and X.score(comps) == (4, 4)


def test_comparison_flags_different_and_missing_terms(keyed, docs):
    a = perfect_answer()
    for c in a["covenants"]:
        if c["id"] == "bank_interest_coverage":
            c["limit"] = 2.5                                       # in both credit agreements
    a["baskets"] = [b for b in a["baskets"] if b["id"] != "general_rp"]
    a["debt"]["cash"] = 999000
    res = X.result_from(a, keyed, docs)
    comps = {(c.group, c.term): c for c in X.compare(res["bundle"], saved_bundle())}
    assert comps[("Covenants", "Interest coverage ratio")].result == X.DIFFERENT
    assert "2.50x" in comps[("Covenants", "Interest coverage ratio")].ai
    assert comps[("Baskets", "General restricted payments basket")].result == X.MISSING
    assert comps[("Debt (10-Q)", "Cash")].result == X.DIFFERENT
    ok, total = X.score(list(comps.values()))
    assert ok == total - 3


def test_wrong_page_is_corrected_and_invented_quote_is_unverified(keyed, docs):
    a = perfect_answer()
    a["covenants"][0]["source"]["page"] = 10                       # really on p.131
    a["baskets"][0]["source"]["quote"] = "a basket the indenture never mentions anywhere"
    res = X.result_from(a, keyed, docs)
    c = res["bundle"]["terms"]["covenants"][0]["source"]
    assert (c["page"], c["page_cited"], c["check"]) == (131, 10, "corrected")
    assert "corrected" in X.check_text(c)
    b = res["bundle"]["terms"]["baskets"][0]["source"]
    assert b["check"] == D.NOT_FOUND and "unverified" in X.check_text(b)
    assert res["counts"]["corrected"] == 1 and res["counts"][D.NOT_FOUND] == 1
    assert a["covenants"][0]["source"]["page"] == 10                # the saved answer itself is not changed


def test_missing_bond_stops_the_results_with_a_clear_message(keyed, docs):
    a = perfect_answer()
    a["our_bond"] = None
    assert any("No bond" in p for p in X.result_from(a, keyed, docs)["problems"])


def test_screen_rows_show_values_and_checks(result):
    rows = {r.term: r for r in X.rows(result["bundle"])}
    assert rows["Secured net leverage ratio"].value == "≤ 3.00x maintenance, quarterly"
    assert rows["General debt basket"].value == "greater of $1,025mm and 75% of EBITDA"
    assert X.check_text(rows["Secured net leverage ratio"].source) == "✓ quote on p.131"
    assert rows["Cash"].value.startswith("$260mm")
    assert rows["7.125% senior notes due 2031 (OURS)"].value.startswith("$450mm, 7.125%")
    assert rows["Revolving credit facility"].value.startswith("$0 drawn of $600mm")


def test_our_bond_keeps_the_indenture_maturity_when_the_10q_gives_only_the_year(keyed, docs):
    a = perfect_answer()
    ours = next(i for i in a["debt"]["instruments"] if "2031" in i["name"])
    ours["maturity_date"], ours["maturity_year_only"] = "2031", True
    cap = X.result_from(a, keyed, docs)["bundle"]["capital_structure"]
    i = next(i for i in cap["instruments"] if i["is_our_bond"])
    assert i["maturity_date"] == "2031-06-01" and not i["maturity_year_only"]


# ------------------------------------------------------------------ saved runs

def test_runs_are_saved_and_found_again_for_the_same_documents(tmp_path, keyed):
    run = X.free_run(perfect_answer(), keyed)
    X.save_run(run, tmp_path)
    only_10q = {"10q": keyed["10q"]}
    small = X.Run(X.BUTTON, "claude-opus-5-5", "2026-11-28T10:00:00", X.fingerprints(only_10q), {"company": "x"},
                  cost=0.31)
    X.save_run(small, tmp_path)
    found = X.load_runs(tmp_path, keyed)
    assert [r.mode for r in found] == [X.FREE, X.BUTTON]          # newest first; the 10-Q-only run matches too
    assert found[0].answer == perfect_answer()
    assert X.load_runs(tmp_path, only_10q) == [found[1]]           # the full run needs all four documents
    assert "$0.31" in found[1].label and "Free" in found[0].label
    renamed = {"bond_doc": keyed["indenture"], **{k: v for k, v in keyed.items() if k != "indenture"}}
    a = X.rekey(found[0], renamed)
    assert a["our_bond"]["source"]["document"] == "bond_doc"


def test_an_answer_with_no_json_says_where_to_look():
    with pytest.raises(X.AnswerError) as e:
        X.parse_answer("I've put the extracted terms in the document on the right.")
    assert "no JSON" in e.value.problems[0]
    assert "not as an artifact or a file" in e.value.fix_message


def test_a_wrapped_answer_is_unwrapped_and_odd_names_are_named():
    a = perfect_answer()
    assert X.parse_answer(json.dumps({"extraction": a})) == a
    assert X.parse_answer(json.dumps({"result": {"terms": a}})) == a
    with pytest.raises(X.AnswerError) as e:
        X.parse_answer(json.dumps({"Company": "XPO", "Covenant terms": []}))
    assert "'Company', 'Covenant terms'" in e.value.problems[0]
    assert "exactly: company, our_bond" in e.value.fix_message


def test_the_layout_itself_is_recognised():
    with pytest.raises(X.AnswerError) as e:
        X.parse_answer("Here is the layout:\n" + json.dumps(X.SCHEMA))
    assert "answer layout from the instructions" in e.value.problems[0]
    assert "not the schema" in e.value.fix_message


def test_the_file_made_for_claude_is_not_taken_for_an_answer():
    with pytest.raises(X.AnswerError) as e:
        X.parse_answer(X.instructions(X.FREE) + "\nDOCUMENTS IN THIS FILE\n<page document=\"10q\" number=\"1\">x")
    assert "file the app made FOR the AI" in e.value.problems[0]


def test_company_names_are_matched_loosely():
    assert X.same_company("XPO, Inc.", "XPO Inc") and X.same_company("XPO", "XPO Logistics, Inc.")
    assert not X.same_company("American Airlines Group Inc.", "American Express Company")
    assert X.company_key("The Hertz Corporation") == "hertz"


def test_each_document_is_read_once_and_grouped_by_company(tmp_path):
    from conftest import ROOT
    docs = [D.load_or_read((ROOT / n).read_bytes(), n, tmp_path / "docs")
            for n in ("XPO 2026 Q3 10Q.pdf", "XPO Revolver CA.pdf")]
    companies, unread = X.group_companies(docs, tmp_path / "runs")
    assert not companies and [d.doc_type for d in unread] == ["10q", "revolver"]
    from extraction_helpers import _all_sources
    by_type = {_all_sources(a)[0]["document"]: a for a in per_document(perfect_answer())}
    for d in docs:
        a = dict(by_type[d.doc_type], company="XPO Inc." if d.doc_type == "10q" else "XPO, Inc.")
        X.save_run(X.free_document_run(a, d), tmp_path / "runs")
    companies, unread = X.group_companies(docs, tmp_path / "runs")
    assert not unread and len(companies) == 1 and companies[0].name == "XPO Inc."
    result = X.company_result(companies[0], docs)
    assert result["bundle"]["capital_structure"]["cash"] == saved_bundle()["capital_structure"]["cash"]
    assert result["counts"][D.FOUND] == sum(result["counts"].values())


def test_credit_agreement_with_colon_definitions_and_inline_headings_is_found():
    from engine.documents import Document, Page
    filler = "Other words about something else entirely. " * 40
    texts = ["CREDIT AGREEMENT cover", "Table of contents", filler,
             "“Consolidated Leverage Ratio”: the ratio of (a) Consolidated Total Debt to (b) EBITDA. " + filler,
             filler, "7.1 Financial Condition Covenant. Permit the Consolidated Leverage Ratio to exceed 4.00 to 1.00.",
             filler]
    doc = Document(name="ca.pdf", fingerprint="x", doc_type="revolver", date=None,
                   pages=[Page(i + 1, t, t) for i, t in enumerate(texts)], reader="pdfium")
    pages = X.relevant_pages(doc)
    assert 4 in pages and 6 in pages and 3 not in pages


def test_checklist_answers_merge_and_old_readings_are_marked():
    src = lambda doc: {"document": doc, "page": 1, "section": "", "quote": "x"}
    bond = {"company": "X", "our_bond": {"name": "n"}, "covenants": [], "baskets": [],
            "handbook_terms": [{"id": "serta_blocker", "text": "a", "comparison": "standard", "source": src("indenture")}],
            "handbook_missing": ["jcrew_blocker", "mfn"]}
    bank = {"company": "X", "covenants": [{"id": "c"}], "handbook_missing": ["mfn"],
            "handbook_terms": [{"id": "serta_blocker", "text": "b", "comparison": "looser", "source": src("tla")},
                               {"id": "mfn", "text": "c", "comparison": "standard", "source": src("tla")}]}
    filing = {"company": "X", "debt": {"instruments": []}}            # a 10-Q read before the checklist
    out = X.merge([bond, bank, filing])
    assert out["handbook_read"] and len(out["handbook_terms"]) == 3    # one Serta item per document
    assert out["handbook_missing"] == ["jcrew_blocker"]               # MFN was found in the other document
    old = dict(bank)
    old.pop("handbook_terms")
    assert not X.merge([bond, old])["handbook_read"]
    assert "jcrew_blocker" in X.instructions(X.FREE) and X.PROMPT_VERSION >= 4


def test_definitions_are_picked_by_topic_whatever_the_document_calls_them():
    from engine.documents import Document, Page
    filler = "Other words about something else entirely. " * 40
    texts = ["INDENTURE cover", "Table of contents", filler,
             "“Consolidated Coverage Ratio” means the ratio of Consolidated EBITDAX to Consolidated Interest "
             "Expense. " + filler,                                              # SM Energy's name for the FCCR
             filler, "“ Permitted Investment” means an Investment in a Restricted Subsidiary. " + filler, filler]
    doc = Document(name="ind.pdf", fingerprint="x", doc_type="indenture", date=None,
                   pages=[Page(i + 1, t, t) for i, t in enumerate(texts)], reader="pdfium")
    pages = X.relevant_pages(doc)
    assert 4 in pages and 6 in pages and 3 not in pages      # each runs to the next definition


def test_not_found_notes_covered_by_another_document_are_not_gaps():
    notes = ["No indenture is included, so there is no bond (our_bond is null).",
             "Bank maintenance covenants are not in this document.",
             "Debt table, cash balance and buybacks are not applicable: the document is an indenture, not a 10-Q.",
             "The EBITDAX definition is not in the text."]
    gaps, elsewhere = X.real_gaps(notes, {"indenture", "revolver", "10q"})
    assert gaps == ["The EBITDAX definition is not in the text."] and elsewhere == 3
    gaps, elsewhere = X.real_gaps(notes, {"indenture"})               # no credit agreement or 10-Q read: real gaps
    assert len(gaps) == 3 and elsewhere == 1
