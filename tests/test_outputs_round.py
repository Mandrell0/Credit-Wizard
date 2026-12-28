"""What came out of checking every output (model, slides, pitch report) on many companies, December 28 2026."""
import copy
from types import SimpleNamespace

import pytest

from engine import commentary, debt_stack, deck_cw, filing_terms, recovery, slides
from engine.analysis import Options, analyze


def test_a_secured_bond_shares_in_the_secured_claims(cap, sp):
    """Caesars' 7% senior secured notes were shown as recovering 0%, as if they were unsecured."""
    un = recovery.run_recovery(cap, sp, "today")
    ours = recovery.run_recovery(cap, sp, "today", our_bond={"name": "7% Senior Secured Notes Due 2030", "secured": True})
    after = un.net_ev - sp["assumptions"]["priority_claims"]
    assert ours.recovery_pct == pytest.approx(min(100.0, 100 * after / un.secured_claims))
    assert ours.bond_secured and not un.bond_secured and ours.recovery_pct > un.recovery_pct
    # new secured debt ranks beside it, so it shares the value
    more = recovery.run_recovery(cap, sp, "max", extra_secured=un.secured_claims, our_bond={"name": "x", "secured": True})
    assert more.recovery_pct == pytest.approx(100 * after / (2 * un.secured_claims))
    result = SimpleNamespace(scenarios=[SimpleNamespace(recovery=[ours], zscores={}, pdata={}, bases={}, fccr={},
                                                        periods=[])])
    said = " ".join(commentary.recovery(result, sp))
    assert "Our bond is secured" in said and "ranks with the unsecured" not in said


def test_a_secured_bond_has_no_unsecured_cap(cap, sp):
    rich = recovery.run_recovery(cap, sp, "rich", ebitda_at_default=8000000, multiple=6.0,
                                 our_bond={"name": "First lien notes", "secured": True})
    assert rich.recovery_pct == 100.0 and rich.grade != "3"


def test_a_second_lien_waits_for_the_first(cap, sp):
    c = copy.deepcopy(cap)
    bond = next(i for i in c.instruments if not i.is_revolver and i.secured and i.principal)
    bond.name = "8% Second Lien Notes due 2031"
    r = recovery.run_recovery(c, sp, "today", our_bond={"name": bond.name, "secured": True})
    after = r.net_ev - sp["assumptions"]["priority_claims"]
    left = max(0.0, after - (r.secured_claims - bond.principal))
    assert r.recovery_pct == pytest.approx(min(100.0, 100 * left / bond.principal))
    senior = recovery.run_recovery(c, sp, "today", our_bond={"name": "First lien notes", "secured": True})
    assert senior.recovery_pct == pytest.approx(min(100.0, 100 * after / (r.secured_claims - bond.principal)))    # and it comes first


def test_sps_first_lien_grade_is_used_for_a_secured_bond():
    pub = {"first_lien_recovery_grade": "2", "first_lien_recovery_pct": 80, "unsecured_recovery_grade": "6",
           "unsecured_recovery_pct": 0}
    assert recovery.published_for(pub, True) == ("2", 80) and recovery.published_for(pub, False) == ("6", 0)
    assert recovery.published_for({"unsecured_recovery_grade": "4", "first_lien_recovery_grade": "n.a."}, True)[0] == "4"


def test_leverage_and_recovery_when_no_document_is_read(base, terms, cap, sp):
    """The pitch report said net leverage n.a. for a company whose covenants were not read yet."""
    t = copy.deepcopy(terms)
    t.covenants, t.baskets = [], {}
    s = analyze([base], t, cap, sp, Options()).scenarios[0]
    lev = [y.total_net_leverage for y in s.payout_rows]
    assert all(v is not None for v in lev[-5:])
    y = s.payout_rows[-1]
    p = s.pdata[y.period]
    assert y.total_net_leverage == pytest.approx((p.total_debt - p.cash) / p.ebitda[s.bases[y.period]])


def test_a_ship_loan_is_not_a_revolver():
    """Carnival: $10.2bn of ship loans named "Line Of Credit ... Due" were shown as its $4.5bn revolver."""
    for r in (debt_stack.REVOLVER, filing_terms.REVOLVER):
        assert not r.search("Line Of Credit Euro Denominated Fixed Due Sep 2037")
        assert not r.search("Line Of Credit Floating Due 2032")
        assert r.search("Line Of Credit") and r.search("Revolving Credit Facility Due 2028") and r.search("ABL Facility")


def test_a_number_with_a_plus_sign_is_read():
    """The Debt Maturities slide said refinancing "leaves interest unchanged" beside a +$16.4mm tile."""
    assert slides._number("+$16.4mm") == 16.4 and slides._number("-$114mm") == -114 and slides._number("n.a.") is None


def test_a_long_company_name_fits_the_cover():
    for name in ("Caesars Entertainment, Inc.", "XPO", "CHARLES RIVER LABORATORIES INTERNATIONAL, INC.",
                 "Norwegian Cruise Line Holdings Ltd."):
        pt, lines = deck_cw._name_size(name, 3.89, 44)
        assert lines <= 2 or pt <= 20
        assert max(slides._text_in(w, pt) for w in name.split()) < 3.89 or pt <= 20
    assert deck_cw._name_size("XPO", 3.89, 44) == (44, 1)


def test_software_amortization_is_not_wear_on_property():
    """Gen Digital's property went to -$1.5bn by 2031: $275mm of "depreciation" on $71mm of PP&E."""
    from engine.model_fit import _property_wear
    cols = ["D", "E", "F", "G", "H"]
    ends = dict(zip(cols, (80.0, 76.0, 72.0, 70.0, 71.0)))
    most = {c: ends[p] + 20.0 for p, c in zip(cols, cols[1:])}
    got = _property_wear({c: 275.0 for c in cols}, most, ends, cols)
    assert got["H"] == 19.0 and got["E"] == 24.0 and all(0 <= v < 30 for v in got.values())
    normal = {c: 15.0 for c in cols}
    assert _property_wear(normal, most, ends, cols) is normal


def test_two_columns_with_the_same_head_are_told_apart():
    """Gray Television's 10-Q heads this year's nine months "3 Months Ended": its LTM revenue came out at half."""
    from engine.sec_statements import _same_span
    now, then = "2026-09-30", "2025-09-30"
    assert _same_span([(3, now), (3, then), (3, now), (9, then)]) == [(3, now), (3, then), (9, now), (9, then)]
    for right in ([(3, now), (3, then), (9, now), (9, then)], [(3, now), (3, then)], [(3, now), (3, now)]):
        assert _same_span(list(right)) == right


class _Facts:
    """Just enough of sec_facts.Facts: {tag: (the 10-K's year, the last twelve months)}."""
    def __init__(self, rows):
        self.rows = rows

    def _get(self, tags, k):
        for t in [tags] if isinstance(tags, str) else tags:
            if t in self.rows and self.rows[t][k] is not None:
                return SimpleNamespace(value=self.rows[t][k], tag=t)
        return None

    def annual(self, tags, end):
        return self._get(tags, 0)

    def ltm(self, tags, start, end, quarter, one_off=False):
        return self._get(tags, 1)


def test_ltm_depreciation_when_the_10qs_show_only_a_part():
    """Organon's 10-Qs tag its depreciation only, so its LTM D&A was $153mm against $361mm a year."""
    from engine.model_build import _whole_dna
    q = ("2026-09-30", "2026-01-01")
    organon = _Facts({"Depreciation": (156e6, 153e6), "AmortizationOfIntangibleAssets": (205e6, None)})
    assert _whole_dna(organon, "2025-12-31", "", q) == pytest.approx(361e3 * 153 / 156)
    american = _Facts({"DepreciationDepletionAndAmortization": (2200e6, None), "DepreciationAndAmortization": (1890e6, 1918e6)})
    assert _whole_dna(american, "2025-12-31", "", q) == pytest.approx(2200e3 * 1918 / 1890)
    small = _Facts({"DepreciationDepletionAndAmortization": (1000e6, None), "Depreciation": (100e6, 90e6)})
    assert _whole_dna(small, "2025-12-31", "", q) is None            # too small a part to go by


def test_bank_loans_are_unsecured_when_the_company_says_so():
    """KB Home's "Senior Unsecured Term Loan": its revolver ranks beside its bonds, not ahead of them."""
    def table(*names):
        st = debt_stack.Stack("2025-11-30", "x", [debt_stack.Instrument(n, n, 100000.0, floating="Loan" in n) for n in names])
        st.revolver_size = 1000000.0
        return {i["name"]: i["secured"] for i in filing_terms.capital_structure("X", st)["instruments"]}
    kbh = table("Senior Unsecured Term Loan Due August 2026", "7.25% Senior Notes Due 2030")
    assert not any(kbh.values()) and "Revolving credit facility" in kbh
    usual = table("Term Loan B", "7.25% Senior Notes Due 2030")
    assert usual["Term Loan B"] and usual["Revolving credit facility"]
    both = table("Senior Unsecured Term Loan", "Senior Secured Term Loan B")
    assert both["Revolving credit facility"] and both["Senior Secured Term Loan B"]


def test_a_homebuilder_is_worth_its_homes_and_land(cap, base, monkeypatch):
    from engine import recovery_estimate as rec
    real = rec._ltm
    monkeypatch.setattr(rec, "_ltm", lambda m, k: 6000000.0 if k == "inventories" else 6200000.0 if k == "revenue" else real(m, k))
    a = rec.estimate(cap, base, "Homebuilding and building materials").assumptions
    want = 3000000 - a["ebitda_at_emergence"] * a["ebitda_multiple"]
    assert want > 0 and a["discrete_asset_value"] == pytest.approx(want)
    assert "homes and land" in a["discrete_asset_note"].lower()
    assert rec.estimate(cap, base, "Chemicals").assumptions["discrete_asset_value"] == 0


def test_a_bond_price_is_searched_as_funds_write_the_coupon_and_under_the_company_that_sold_it():
    """KB Home's 4% notes were not found by "4": funds write 4.00000000. Norwegian Cruise's bonds are NCL Corp's."""
    import datetime as dt
    import json
    import urllib.parse

    from engine import fund_prices as F
    asked = []

    def sec(url):
        if "search-index" in url:
            asked.append(urllib.parse.unquote(url))
            hit = '"ncl"' in asked[-1]
            return json.dumps({"hits": {"hits": [{"_id": "0000-26-1:p.xml", "_source": {
                "period_ending": "2026-10-31", "ciks": ["7"]}}] if hit else []}}).encode()
        return (b"<invstOrSec><name>NCL CORP LTD</name><cusip>62886HBR1</cusip><balance>100</balance><units>PA</units><curCd>USD"
                b"</curCd><valUSD>95.7</valUSD><maturityDt>2032-02-01</maturityDt><annualizedRt>6.75</annualizedRt></invstOrSec>")
    today = dt.date(2026, 12, 24)
    got, _ = F.find("Norwegian Cruise Line Holdings Ltd.", 6.75, 2032, today=today, download=sec)
    assert got.price == pytest.approx(95.7) and got.maturity == dt.date(2032, 2, 1)
    F.find("KB HOME", 4.0, 2031, today=today, download=sec)
    assert any('"kb home" "4.00000000"' in q for q in asked)


def test_results_filed_under_another_item_are_still_found():
    """Organon, being bought, files its quarter's figures under item 7.01 the day of the 10-Q."""
    from engine import pitch_update as U
    from engine.sec_filings import Filing
    q = Filing("10-Q", "q", "2026-09-30", "2026-10-30", "q.htm")
    other = Filing("8-K", "a", "", "2026-10-30", "r.htm", "7.01,9.01")
    assert U.results_8k([q, other], q) is other
    real = Filing("8-K", "b", "", "2026-10-29", "r.htm", "2.02,9.01")
    assert U.results_8k([q, other, real], q) is real
    assert U.results_8k([q, Filing("8-K", "c", "", "2026-10-28", "r.htm", "7.01,9.01")], q) is None


def test_a_redemption_notice_does_not_start_inside_brackets():
    from engine import call_chance
    text = ('Organon LLC. (the "Issuers") announced their intention to issue conditional notices of redemption for the '
            '5.125% Senior Notes due 2031.')
    doc = SimpleNamespace(name="8-K", pages=[SimpleNamespace(number=1, text=text)])
    got = call_chance.call_notice(5.125, 2031, [doc])
    assert got and got[0].startswith("announced their intention")


def test_long_words_in_a_small_box_are_set_smaller():
    """A sentence in a tile made for "47%" ran over the tiles below it, and long titles under the line."""
    import io
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from engine import deck_full, deck_writer
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])

    def box(words, w=1.0, h=0.5):
        sh = s.shapes.add_textbox(Inches(1), Inches(1), Inches(w), Inches(h))
        sh.text_frame.word_wrap = True
        r = sh.text_frame.paragraphs[0].add_run()
        r.text, r.font.size = words, Pt(20)
        return sh
    small, fine = box("47%"), box("47%")
    deck_full._write(small, "Demand in the company's largest markets fell", False)
    deck_full._write(fine, "52%", False)
    assert 'fontScale="' in small._element.xml and "fontScale" not in fine._element.xml
    title = box("Thesis", w=4.0, h=0.6)
    before = deck_full._lines_high(title)
    title.text_frame.paragraphs[0].runs[0].text = "Demand in the company's largest markets fell"
    deck_full._shrink(title, before, title=True)
    assert 'fontScale="' in title._element.xml
    prs.save(io.BytesIO())
    slot = SimpleNamespace(kind="text", example="47%")
    assert deck_writer._limit(slot) == 14 and deck_writer._limit(SimpleNamespace(kind="text", example="x" * 100)) == 114


def test_a_drawn_credit_line_of_unknown_size_is_a_claim(cap, sp):
    """Ball's $242mm of short-term credit lines counted as nothing in a default: their size is not given."""
    c = copy.deepcopy(cap)
    rv = next(i for i in c.instruments if i.is_revolver)
    rv.secured, rv.commitment, rv.principal = True, 0, 242000
    r = recovery.run_recovery(c, sp, "today")
    c.instruments.remove(rv)
    assert r.secured_claims - recovery.run_recovery(c, sp, "today").secured_claims == pytest.approx(242000)


def test_bond_and_company_names_read_well():
    i = debt_stack.Instrument("SeniorNotesDueTwoThousandTwentySevenAtSixPointEightSevenFivePercentMember", "", 1.0, coupon=0.06875)
    assert debt_stack._name(i) == "6.875% Senior Notes Due 2027"


def test_the_weak_case_never_sells_more_than_the_base_case():
    """Gray Television's worst years were -11%, +11% (an election), -15%: its Weak case beat the Base case in 2028."""
    from engine.downturn import Downturn, weak_steps
    d = Downturn(2022, 2025, [-0.107, 0.111, -0.151], [0.6, 0.2, 1.0], 0.16, 0.5, 0.35, 0.2, 0.25, 0.0)
    grow = [0.09, -0.03, -0.01, 0.01, 0.03]
    base = weak = 1.0
    for g, step in zip(grow, weak_steps(d, grow)["rev"]):
        base, weak = base * (1 + g), weak * (1 + g + step)
        assert weak <= base + 1e-6
    # a plain fall is the company's own, as before
    d.growth, d.lost = [-0.05, -0.10], [0.5, 1.0]
    assert weak_steps(d, grow)["rev"][:3] == [0.0, pytest.approx(-0.02), pytest.approx(-0.09)]


def test_the_report_finds_a_downside_the_model_calls_the_weak_case():
    """The team's template calls its downside the "Weak case": the report said "Missing info (downside case)"."""
    from engine import pitch_report as PR
    t = lambda sheet, v: {"sheet": sheet, "title": "FCCR (fixed charge coverage)", "columns": ["LTM", "2027P"],
                          "rows": [{"label": "Your FCCR", "cells": [{"text": "2.00x"}, {"text": v}]}]}
    z = {"sheet": "Company-wide", "title": "Altman Z-score", "columns": ["LTM"],
         "rows": [{"label": "Base case", "cells": [{"text": "2"}]}, {"label": "Weak case", "cells": [{"text": "1"}]}]}
    res = PR.Results({"tables": [t("Base case", "2.10x"), t("Weak case", "1.30x"), z], "notes": {"Weak case | FCCR": ["n"]}})
    v = PR.fccr_view(res)
    assert v["Base case"]["low"] == 2.0 and v["Downside case"]["low"] == pytest.approx(1.3)
    assert res.note("Downside case | FCCR") == ["n"] and res.row(res.table("Altman"), "Downside case")
    same = PR.Results({"tables": [t("Base case", "2.10x"), t("Downside case", "1.30x"), t("Weak case", "0.90x")]})
    assert PR.fccr_view(same)["Downside case"]["low"] == pytest.approx(1.3)
    only = PR.fccr_view(PR.Results({"tables": [t("Weak case", "1.30x")]}))
    assert only["Base case"]["low"] is None and only["Downside case"]["low"] == pytest.approx(1.3)


def test_the_coverage_takeaway_reads_the_weak_case():
    from types import SimpleNamespace as N
    from engine import interpret
    row = {"label": "Your FCCR", "cells": [{"text": x} for x in ("CREDIT", "1.50x", "2.0x", "2.10x", "1.40x")]}
    sec = N(tables=[{"columns": ["Who", "Limit", "LTM", "Worst year, base", "Worst year, weak"], "rows": [row]}])
    said = interpret._coverage(sec)
    assert "no downside case" not in said and "1.40x" in said and "Base low 2.10x" in said


def test_a_bonds_security_comes_from_the_filing_not_its_name():
    """Gray Television's data says "Notes 2029"; its debt note says "10.5% senior secured first lien notes due 2029"."""
    from engine import filing_terms
    I = debt_stack.Instrument
    st = debt_stack.Stack("2026-09-30", "x", [
        I("Notes2029Member", "10.5% Notes 2029", 350.0, coupon=0.105, due=2029),
        I("Notes2030Member", "4.75% Notes 2030", 790.0, coupon=0.0475, due=2030),
        I("Notes2032Member", "9.625% Notes 2032", 1150.0, coupon=0.09625, due=2032),
        I("SubNotesMember", "6.75% Senior Subordinated Notes Due 2034", 10.0, coupon=0.0675, due=2034),
        I("OtherNotesDue2028Member", "Other Notes Due 2028", 5.0, due=2028),
        I("AbsNotesMember", "5.877% ABS Notes Class A2 Due 2030", 5.0, coupon=0.05877, due=2030)])
    x = ("<us-gaap:DebtDisclosureTextBlock contextRef='c'>our 10.5% senior secured first lien notes due 2029 (the &quot;2029&quot;), our "
         "4.75% senior notes due 2030, our 9.625% senior secured second lien notes due 2032</us-gaap:DebtDisclosureTextBlock>")
    facts = [("DebtInstrumentCarryingAmount", "2026-09-30", [f"a:{m}", "us-gaap:SecuredDebtMember"], "1")
             for m in ("SubNotesMember", "OtherNotesDue2028Member")]
    debt_stack._ranks_said(st, facts, x)
    assert filing_terms.secured(st.instruments) == [True, False, True, False, True, True]
    assert st.instruments[2].name.endswith("(second lien)") and "lien" not in st.instruments[0].name


def test_the_recovery_sentence_reads_well():
    from engine import pitch_report as PR
    cells = lambda *t: [{"text": x} for x in t]
    tab = {"sheet": "Company-wide", "title": "Recovery (S&P method)", "columns": ["Value", "Note"],
           "rows": [{"label": "Today", "cells": cells("72.0%", "S&P grade '2'")}]}
    say = lambda notes: next(str(p) for s in PR.sections({"tables": [tab], "notes": notes}, {}, None, None, PR.Team(company="A"))
                             for p in s.paragraphs if "**Recovery:**" in str(p))
    assert say({}).endswith("(S&P grade '2'); a typical senior unsecured bond recovers about 40%.")
    assert "; our bond is secured" in say({"Company-wide | Recovery": ["Our bond is secured: it shares."]})


def test_a_bank_loan_the_company_calls_unsecured_is_not_secured():
    """Mohawk and Murphy Oil borrow from banks unsecured: in a default the revolver was paid ahead of their bonds."""
    from engine import filing_terms
    I = debt_stack.Instrument
    def ranks(said):
        st = debt_stack.Stack("2026-09-30", "x", [I("RevolverMember", "Revolving Credit Facility", 10.0, floating=True),
                                                  I("LoanMember", "Term Loan Due 2028", 20.0, floating=True)])
        debt_stack._banks_said(st, f"<us-gaap:DebtDisclosureTextBlock contextRef='c'>{said}</us-gaap:DebtDisclosureTextBlock>")
        st.revolver_size = 100.0
        cap = filing_terms.capital_structure("A", st)
        return [i["secured"] for i in cap["instruments"]]
    assert ranks("The agreement provides a $1.0 billion senior unsecured revolving credit facility due 2030.") == [False, False]
    assert ranks("Our notes are unsecured and junior to the credit facility.") == [True, True]            # nothing about the loan
    assert ranks("A senior unsecured credit facility. The unsecured revolving credit facility. An unsecured credit facility. "
                 "Our senior secured term loan facility was repaid.") == [False, True]                    # HCA
    assert ranks("An unsecured revolving credit facility in Macau; our secured term loan; a first lien term loan.") == [True, True]


def test_sec_is_asked_again_when_it_is_busy(monkeypatch):
    import io, urllib.error
    from engine import sec_filings as F
    asked = []
    def open_(req, timeout=0):
        asked.append(1)
        if len(asked) == 1:
            raise urllib.error.HTTPError("u", 500, "busy", {}, None)
        return io.BytesIO(b"ok")
    monkeypatch.setattr(F.urllib.request, "urlopen", open_)
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    assert F._download("https://www.sec.gov/x") == b"ok" and len(asked) == 2
