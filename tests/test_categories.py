"""Milestone 8 step (b): covenants sorted into the handbook's categories, judged against its typical terms."""

import copy

from engine import categories as K
from engine import flags


def cat(cats, cid):
    return next(c for c in cats if c.id == cid)


def item(c, start):
    return next(i for i in c.items if i.name.startswith(start))


def test_every_category_in_the_handbooks_order(terms, result):
    cats = K.build(terms, result)
    assert [c.id for c in cats] == [x[0] for x in K.CATEGORIES]
    groups = [g for g, _ in K.scorecard(cats)]
    assert groups == [K.BOND, K.BANK, K.OTHER]
    for c in cats:
        assert c.what and c.items, c.id                            # every category explains itself and lists terms


def test_xpo_terms_land_in_their_categories(terms, result):
    cats = K.build(terms, result)
    assert item(cat(cats, "debt"), "Fixed charge coverage ratio").verdict == K.STANDARD           # 2.00x (p.8)
    assert item(cat(cats, "debt"), "General debt basket").verdict == K.STANDARD                   # not securable
    assert item(cat(cats, "liens"), "Cash taken off the debt").verdict == K.LOOSER                # no cap (p.13)
    assert item(cat(cats, "rp"), "Builder basket").verdict == K.STANDARD                          # 50% (p.5)
    assert item(cat(cats, "unrestricted"), "Joint venture").verdict == K.INFO
    assert cat(cats, "coc").verdict == K.LOOSER                                                   # double trigger
    assert {i.name for i in cat(cats, "bank_tests").checked} >= {"Secured net leverage ratio",
                                                                  "Interest coverage ratio"}
    # the handbook checklist, read by hand from the XPO documents (each with page and quote)
    assert cat(cats, "mergers").verdict == K.STANDARD
    assert item(cat(cats, "rp"), "Baskets that use up the builder").verdict == K.LOOSER          # general RP (p.6)
    assert item(cat(cats, "coc"), "What counts as a change of control").verdict == K.LOOSER      # 50% (p.14)
    assert item(cat(cats, "unrestricted"), "J.Crew blocker").verdict == K.LOOSER                 # none found
    assert item(cat(cats, "call"), "Make-whole price").verdict == K.STANDARD                     # T+50 (p.23)
    assert item(cat(cats, "incremental"), "MFN").verdict == K.INFO                               # none found
    assert {i.name for i in cat(cats, "serta").items} == {"Serta blocker (the 7.125% 2031 notes)",
                                                          "Serta blocker (Term Loan A)"}

    assert all(i.sources for i in cat(cats, "debt").checked)       # every term read keeps its page and quote


def test_our_numbers_and_credits_fccr_lines(terms, result):
    cats = K.build(terms, result)
    fccr = item(cat(cats, "debt"), "Fixed charge coverage ratio")
    assert fccr.numbers.startswith("LTM 6.87x (needs ≥ 2.00x)") and "Downside case: lowest" in fccr.numbers
    assert any("CREDIT needs above 1.50x: passes" in m and "CREDIT needs above 1.25x" in m
               for m in cat(cats, "debt").meaning)
    lien = item(cat(cats, "liens"), "Extra secured debt")
    assert "allowed now" in lien.numbers


def test_a_missing_standard_protection_is_exposed_and_a_breach_is_red(terms, result):
    t = copy.deepcopy(terms)
    del t.other_terms["change_of_control"]
    cats = K.build(t, result)
    assert cat(cats, "coc").verdict == K.EXPOSED and cat(cats, "coc").color == flags.RED
    t = copy.deepcopy(terms)
    icr = next(c for c in t.covenants if c.id == "bank_interest_coverage")
    icr.limit = 6.0                                               # above the downside's lowest year
    cats = K.build(t, result)
    assert "BREAKS the limit" in item(cat(cats, "bank_tests"), icr.name).numbers
    assert cat(cats, "bank_tests").color == flags.RED


def test_terms_from_any_company_are_placed_by_what_they_are(terms, result):
    t = copy.deepcopy(terms)
    rp = next(c for c in t.covenants if c.id == "bond_unlimited_rp")
    rp.id, rp.name = "other_ratio_permission", "Unlimited dividends while leverage is low"
    b = copy.deepcopy(t.baskets["general_liens"])
    b.id, b.name = "aircraft_liens", "Liens on aircraft"
    t.baskets["aircraft_liens"] = b
    cats = K.build(t, result)
    assert item(cat(cats, "rp"), "Unlimited dividends")
    assert item(cat(cats, "liens"), "Liens on aircraft")


# ------------------------------------------------------------------ step (c): the handbook checklist

def test_documents_read_before_the_checklist_say_read_again(terms, result):
    old = copy.copy(terms)
    old.handbook_terms, old.handbook_missing, old.handbook_read = [], [], False
    cats = K.build(old, result)
    assert cat(cats, "mergers").verdict == K.UNCHECKED
    assert item(cat(cats, "call"), "Make-whole price").says.startswith("Not read yet: read the documents again")
    assert any(t.startswith("Not checked yet:") for t, _, _ in K.key_findings(cats, limit=20))


def test_bank_terms_without_a_credit_agreement_are_not_checked(terms, result):
    bond_only = copy.copy(terms)
    bond_only.documents = {k: v for k, v in terms.documents.items() if v.get("type") not in K.BANK_TYPES}
    bond_only.handbook_terms = [h for h in terms.handbook_terms if h.document == "indenture"]
    cats = K.build(bond_only, result)
    assert item(cat(cats, "incremental"), "MFN").says.startswith("No credit agreement")
    assert item(cat(cats, "incremental"), "MFN").verdict == K.UNCHECKED
    advice = " ".join(K.other_documents(bond_only, cats))
    assert "None was uploaded" in advice and "EDGAR" in advice and "Amendments" in advice


def test_checked_terms_carry_page_and_quote_and_are_found_in_the_pdf(terms):
    from pathlib import Path
    from engine import documents as D
    root = Path(__file__).resolve().parents[1]
    files = {"indenture": "XPO - 7.125% Bond Indenture.pdf", "revolver": "XPO Revolver CA.pdf",
             "tla": "XPO term loan a CA.pdf"}
    docs = {k: D.load_or_read((root / f).read_bytes(), f, root / "document_cache") for k, f in files.items()}
    assert len(terms.handbook_terms) >= 35
    for h in terms.handbook_terms:
        assert h.source.page and h.source.quote, h.id
        assert D.check_citation(h.source.quote, h.source.page, docs[h.document])[0] == D.FOUND, h.id


def test_key_findings_put_problems_first_and_link_to_a_category(terms, result):
    cats = K.build(terms, result)
    found = K.key_findings(cats)
    ids = {c.id for c in cats}
    assert found and all(cid in ids for _, cid, _ in found)
    assert found[0][0].startswith("Your FCCR") and found[0][2] == flags.GREEN   # nothing broken: CREDIT's lines first
    assert [col for _, _, col in found[1:6]] == [flags.YELLOW] * 5               # then terms weaker than typical
    assert any(t.startswith("2 more terms looser") or "more term" in t for t, _, _ in found)
    assert all("Typical:" not in t for t, _, _ in found)                      # short: the link opens the detail


def test_two_compact_covenant_slides(terms, result):
    cats = K.build(terms, result)
    rows, bullets = K.summary_slide(cats, terms, result)
    assert len(rows) <= 14
    assert rows[-1][0] == "All other covenants" and rows[-1][2].startswith("Standard")     # the rest: one line
    points = {n: p for n, _, p in rows}
    assert points["Unrestricted subsidiaries"] == "Looser: J.Crew blocker"
    assert points["Serta-type uptiering"].startswith("Looser: Serta blocker")
    assert not any(p.startswith(("Standard", "Tighter", "For information", "Not checked")) for p in
                   list(points.values())[:-1])                      # only what is looser or worse, and the ratios
    assert "Other terms" not in points and "Mergers" not in points
    snl = points["Secured net leverage ratio"]                      # the ratio covenants, with their headroom
    assert snl.startswith("≤ 3.00x (banks); LTM 0.92x; tightest")
    assert any(n.startswith("Fixed charge coverage") and p.startswith("≥ 2.00x (bond)") for n, _, p in rows)
    assert all(len(p) <= 75 for n, _, p in rows)
    assert 3 <= len(bullets) <= 6 and all("looser than typical" in b for b in bullets[:4])
    cols, trows, tbullets = K.tests_slide(terms, result, cats)
    assert cols == ["Who", "Limit", "LTM", "Worst year, base", "Worst year, downside"]
    first = trows[0]
    assert first[0] == "Your FCCR" and first[1][0][0] == "CREDIT"
    assert first[1][3] == ("4.88x (2026P)", flags.GREEN) and first[1][4] == ("2.45x (2028P)", flags.GREEN)
    snl = dict(trows)["Secured net leverage ratio"]
    assert snl[0][0] == "Banks" and snl[1][0] == "≤ 3.00x" and snl[2][0] == "0.92x"
    assert any(c[0].startswith("allowed") for _, cells in trows for c in cells)       # allowances say so
    assert tbullets[0].startswith("Your FCCR:") and len(tbullets) <= 4
    assert not any(b.endswith("…") for b in tbullets)
