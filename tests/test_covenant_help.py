"""Hover definitions on the covenant tab: every covenant name gets a plain-English definition (engine side)."""

import copy

from engine import categories as K
from engine import covenant_help as H


def test_every_id_and_name_rule_points_to_a_definition():
    assert all(k in H.DEFINITIONS for k in H.BY_ID.values())
    assert all(k in H.DEFINITIONS for _, k in H.BY_NAME)
    assert all(text.strip().endswith(".") and len(text) < 330 for text in H.DEFINITIONS.values())  # fits the box


def test_every_id_the_reading_step_and_checklist_use_has_a_definition():
    from engine import extraction as X
    ids = (set(X.COVENANT_IDS) | set(X.BASKET_IDS) | set(X.DEFINITION_IDS) | set(X.OTHER_IDS)) - {
        "other_covenant", "other_basket", "other_definition", "other_term"}       # free-form: matched by name
    ids |= {tid for _, tid, _, _ in K.PENDING}
    assert {i for i in ids if not H.define("", i)} == set()


def test_every_term_on_the_xpo_covenant_tab_has_a_definition(terms, result):
    missing = [i.name for c in K.build(terms, result) for i in c.items if not i.definition]
    assert missing == []


def test_terms_read_from_other_companies_are_matched_by_name():
    assert H.define("Maximum First Lien Net Leverage Ratio").startswith("Secured leverage")
    assert H.define("Minimum Fixed Charge Coverage Ratio").startswith("Fixed charge coverage ratio (FCCR)")
    assert H.define("Unlimited dividends while leverage is low") == H.DEFINITIONS["unlimited_rp"]
    assert H.define("Liens on aircraft") is None                         # no match: no hover, never a guess
    assert H.define("Something the app has never seen") is None
    assert H.define("Make-whole price", "make_whole") == H.DEFINITIONS["make_whole"]
    assert H.define("Anything", "bond_ratio_debt_fccr") == H.DEFINITIONS["ratio_debt_fccr"]   # the id wins


def test_a_renamed_term_from_another_company_keeps_a_definition(terms, result):
    t = copy.deepcopy(terms)
    rp = next(c for c in t.covenants if c.id == "bond_unlimited_rp")
    rp.id, rp.name = "other_ratio_permission", "Unlimited dividends while leverage is low"
    cats = K.build(t, result)
    item = next(i for c in cats for i in c.items if i.name.startswith("Unlimited dividends"))
    assert item.definition == H.DEFINITIONS["unlimited_rp"]


def test_a_missing_protection_still_explains_itself(terms, result):
    t = copy.deepcopy(terms)
    del t.other_terms["change_of_control"]
    coc = next(c for c in K.build(t, result) if c.id == "coc")
    assert coc.items[0].verdict == K.EXPOSED and coc.items[0].definition == H.DEFINITIONS["change_of_control"]
