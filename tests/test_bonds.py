"""Which bond we are analyzing: the picker's choices, its default, and what the choice changes."""

from engine import bonds

SRC = {"document": "indenture", "page": 1, "section": "Cover", "quote": "x"}


def ind_bond(coupon, year, doc="indenture"):
    return {"name": f"{coupon * 100:.3f}% Notes due {year}", "short_name": f"{coupon * 100:.3f}% {year} notes",
            "coupon": coupon, "maturity_date": f"{year}-06-01", "source": dict(SRC, document=doc)}


def inst(iid, rate, year, **kw):
    return {"id": iid, "name": f"{rate * 100:.3f}% notes due {year}", "principal": 500000.0, "rate": rate,
            "rate_type": "fixed", "maturity_date": f"{year}-06-01", "source": dict(SRC, document="10q"), **kw}


def setup(*indentures):
    docs = {"10q": {"type": "10q", "file": "10q.pdf"}}
    docs.update({d: {"type": "indenture", "file": f"{d}.pdf"} for d in indentures})
    terms = {"company": "Acme", "documents": docs, "our_bond": ind_bond(0.05, 2030),
             "covenants": [{"id": "fccr", "document": "indenture", "is_our_bond": True},
                           {"id": "liens", "document": "indenture_2", "is_our_bond": True},
                           {"id": "bank", "document": "revolver", "is_our_bond": False}]}
    cap = {"instruments": [inst("tl", 0.06, 2028, rate_type="floating", basket="credit_facilities"),
                           inst("n2030", 0.05, 2030, is_our_bond=True), inst("n2033", 0.0625, 2033),
                           {**inst("rcf", 0.0, 2029), "is_revolver": True}]}
    return terms, cap


def test_choices_are_the_10q_bonds_matched_to_their_indenture():
    terms, cap = setup("indenture")
    opts = bonds.options(terms, cap)
    assert [o.key for o in opts] == ["n2030", "n2033"]                 # no bank loan, no revolver
    assert opts[0].indenture_bond and opts[1].indenture_bond is None
    assert "indenture uploaded" in opts[0].label and "no indenture uploaded" in opts[1].label
    assert bonds.default_key(opts) == "n2030"


def test_a_bond_without_its_indenture_uses_the_10q_and_says_so():
    terms, cap = setup("indenture")
    ch = bonds.apply(terms, cap, "n2033")
    assert ch.terms["our_bond"]["coupon"] == 0.0625 and ch.terms["our_bond"]["maturity_date"] == "2033-06-01"
    assert [i["id"] for i in ch.capital_structure["instruments"] if i["is_our_bond"]] == ["n2033"]
    assert any("No indenture for 6.250% 2033 notes" in w for w in ch.warnings)
    assert terms["our_bond"]["coupon"] == 0.05                          # the original is not changed


def test_two_indentures_only_the_chosen_bonds_covenants_count():
    terms, cap = setup("indenture", "indenture_2")
    terms["other_bonds"] = [ind_bond(0.0625, 2033, "indenture_2")]
    ch = bonds.apply(terms, cap, "n2033")
    ours = {c["id"]: c["is_our_bond"] for c in ch.terms["covenants"]}
    assert ours == {"fccr": False, "liens": True, "bank": False}
    assert any("2 indentures were uploaded" in w for w in ch.warnings)
    assert ch.terms["our_bond"]["source"]["document"] == "indenture_2"


def test_a_bond_missing_from_the_10q_is_still_a_choice():
    terms, cap = setup("indenture")
    cap["instruments"] = [i for i in cap["instruments"] if i["id"] != "n2030"]
    opts = bonds.options(terms, cap)
    assert opts[-1].key == "indenture:indenture" and "not found in the 10-Q" in opts[-1].label
    ch = bonds.apply(terms, cap, opts[-1].key)
    assert any("is not in the 10-Q debt table" in w for w in ch.warnings)


def test_leases_are_not_bonds_and_a_year_only_maturity_is_flagged():
    terms, cap = setup("indenture")
    cap["instruments"].append({**inst("leases", 0.04, 2030), "name": "Finance leases and other debt"})
    cap["instruments"].append({**inst("n2034", 0.067, 2034), "maturity_date": "2034-12-31", "maturity_year_only": True})
    assert "leases" not in [o.key for o in bonds.options(terms, cap)]
    ch = bonds.apply(terms, cap, "n2034")
    assert ch.terms["our_bond"]["maturity_year_only"]
    assert any("only the maturity year" in w for w in ch.warnings)
