"""Milestone 9 step d: management's guidance (read through the AI chat), the model's projections against it, and
what to split out or keep together."""
import json
from pathlib import Path

import pytest

from engine import assumptions as A
from engine import documents as D
from engine import guidance as G
from engine import model_compare as C
from engine import model_review as R
from engine import segments as S

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"

PAGE = """Full year 2026 outlook
For the full year 2026, the company expects:
Total company gross capex of $500 million to $600 million
Adjusted effective tax rate of 23% to 24%
We expect an operating ratio in the low 70s or better over the long-term."""


def doc(text=PAGE, name="Co Q3 presentation.pdf"):
    pages = [D.Page(1, "Cover", "Cover" * 20), D.Page(2, text, text), D.Page(3, "Thank you", "Thank you" * 5)]
    return D.Document(name=name, fingerprint="g1", doc_type="presentation", date=None, pages=pages, reader="test")


def item(metric, low, high, quote, page=2, **kw):
    out = {"metric": metric, "segment": "Total", "about": metric, "basis": "full year", "from_year": None,
           "to_year": 2026, "low": low, "high": high, "bound": "range", "unit": "%",
           "sources": [{"page": page, "quote": quote}]}
    out.update(kw)
    return out


# ------------------------------------------------------------------------------------------------ reading

def test_the_reading_file_keeps_only_the_pages_about_the_future():
    d = doc()
    assert list(G.relevant_pages(d)) == [2]
    text = G.reading_file(d)
    assert text.startswith("INSTRUCTIONS FOR THE AI") and '<page number="2">' in text
    assert '<page number="1">' not in text


def test_every_number_must_be_in_its_quote_and_every_quote_on_its_page():
    d = doc()
    ok, wrong_page, wrong_number, words, words_bad = G.check_reading({"items": [
        item("capex", 500, 600, "Total company gross capex of $500 million to $600 million", unit="$ millions"),
        item("tax_rate", 23, 24, "Adjusted effective tax rate of 23% to 24%", page=3),
        item("tax_rate", 22, 24, "Adjusted effective tax rate of 23% to 24%"),
        item("operating_ratio", 70, 73, "an operating ratio in the low 70s or better", approximate=True,
             bound="at most", basis="long term"),
        item("operating_ratio", 71, 73, "an operating ratio in the low 70s or better", approximate=True),
    ]}, d)
    assert ok.checked and ok.range_text() == "$500m to $600m"
    assert wrong_page.checked and wrong_page.sources[0]["check"] == D.OTHER_PAGE   # found elsewhere: page fixed
    assert not wrong_number.checked and wrong_number.problem == "a number is not in the quote"
    assert words.checked and words.range_text() == "at most 73% (read from words)"
    assert not words_bad.checked


def test_a_made_up_quote_is_left_out():
    [g] = G.check_reading({"items": [item("tax_rate", 23, 24, "A tax rate of 23% to 24% is our plan")]}, doc())
    assert not g.checked and g.problem == "a quote is not on its page"


def test_the_same_guidance_in_two_documents_becomes_one_item_with_both_sources():
    a = G.check_reading({"items": [item("capex", 500, 600, "gross capex of $500 million to $600 million")]}, doc())
    b = G.check_reading({"items": [item("capex", 500, 600, "gross capex of $500 million to $600 million")]},
                        doc(name="Co 10-Q.pdf"))
    [g] = G.combine([a, b])
    assert [s["document"] for s in g.sources] == ["Co Q3 presentation.pdf", "Co 10-Q.pdf"]


def test_pasting_the_file_itself_is_caught():
    with pytest.raises(S.ReplyError) as e:
        G.parse_reply(G.reading_file(doc()))
    assert "not the AI's reply" in e.value.problems[0]


def test_saved_readings_come_back(tmp_path):
    G.save_reading(tmp_path, "abc", {"items": []}, "Claude")
    assert G.load_reading(tmp_path, "abc")["prompt_version"] == G.PROMPT_VERSION
    G.forget_reading(tmp_path, "abc")
    assert G.load_reading(tmp_path, "abc") is None


# ------------------------------------------------------------------------------------------------ the XPO sample

def _load(folder):
    out = []
    for p in sorted((folder / "docs").glob("*.json")):
        d = D.load(folder / "docs", p.stem)
        out.append((d, json.loads((folder / f"{Path(d.name).stem}.json").read_text(encoding="utf-8"))))
    return out


@pytest.fixture(scope="module")
def xpo():
    h = S.combine([S.check_reading(a, d) for d, a in _load(ROOT / "fixtures" / "segments")])
    comp = C.compare(MODEL, h)
    lists = [G.check_reading(a, d) for d, a in _load(ROOT / "fixtures" / "guidance")]
    return h, comp, lists


def test_the_xpo_sample_guidance_is_all_found_in_the_documents(xpo):
    _, _, lists = xpo
    items = [g for gs in lists for g in gs]
    assert len(items) == 17 and all(g.checked for g in items)
    capex = [g for g in G.combine(lists) if g.metric == "capex"]
    assert len(capex) == 1 and len(capex[0].sources) == 2                    # presentation p.20 and 10-Q p.45


def test_the_reader_picks_the_guidance_pages_of_the_xpo_documents():
    pages = {d.name: G.relevant_pages(d) for d, _ in _load(ROOT / "fixtures" / "guidance")}
    assert {5, 12, 20} <= set(pages["XPO Investor Presentation Q3 2026_vF.pdf"])
    assert {5, 8, 11} <= set(pages["Q3 2026 XPO Earnings Transcript vF.pdf"])
    assert 45 in pages["XPO 2026 Q3 10Q.pdf"]


def _verdicts(xpo, extra=()):
    h, comp, lists = xpo
    return A.check(MODEL, G.combine(lists) + list(extra), h, comp, R.review(MODEL).findings)


def _find(vs, text):
    return next(v for v in vs if text in v.projection)


def test_every_xpo_projection_gets_a_verdict(xpo):
    vs = _verdicts(xpo)
    rev = _find(vs, "North American LTL: Revenue growth (2021-2027 CAGR)")
    assert rev.group == A.IN_LINE[0] and rev.model == "6.0%" and "low end" in rev.fix
    ebitda = _find(vs, "Adjusted EBITDA growth (2021-2027 CAGR)")
    assert ebitda.group == A.CAUTIOUS[0] and ebitda.model == "10.8%"            # just under 11% to 13%
    assert "revenue less the model's cost rows" in ebitda.how                   # worked out, and says how (hover)
    assert len(ebitda.what) < 90 and "cost rows" not in ebitda.what            # the finding itself stays short
    orr = _find(vs, "Operating ratio improvement (2026 vs 2025)")
    assert orr.group == A.CAUTIOUS[0] and orr.model == "200 bps" and "84.3% in 2025 to 82.2% in 2026" in orr.how
    assert _find(vs, "Operating ratio (long term)").group == A.CAUTIOUS[0]
    for name, model in (("Capital expenditures (2026)", "$550m"), ("Interest expense (2026)", "$210m"),
                        ("Tax rate (2026)", "23.5%"), ("Free cash flow (2026)", "$732m")):
        v = _find(vs, name)
        assert v.group == A.IN_LINE[0] and v.model == model, (name, v)
    assert "p.20" in _find(vs, "Interest expense").source
    fcf = _find(vs, "Free cash flow (2026)")                                    # $732m against "about $800m"
    assert "8% below management's figure" in fcf.what and "below management's figure" not in _find(vs, "Interest expense").what


def test_guidance_the_model_cannot_be_checked_against_says_why(xpo):
    vs = _verdicts(xpo)
    capex = _find(vs, "Capex as a % of revenue")
    assert capex.group == A.CANT[0] and "whole company only" in capex.what     # LTL's own capex is not in the model
    assert _find(vs, "(one quarter)").group == A.CANT[0]
    assert _find(vs, "pension income").group == A.CANT[0]


def test_projections_without_guidance_are_compared_with_history_and_management_comments(xpo):
    vs = _verdicts(xpo)
    pt = _find(vs, "Purchased transportation % of sales")
    assert pt.group == A.DIRECTION[0] and "purchased transportation expected to fall" in pt.guidance   # no number
    assert "Insourcing linehaul" in pt.source                                  # the presentation's comment, p.12
    nm = _find(vs, "% of NI")
    assert nm.group == A.NO_GUIDANCE[0] and "Share repurchases" in nm.projection
    europe = _find(vs, "European Transportation: revenue growth")
    assert europe.group == A.NO_GUIDANCE[0] and "1.9% a year in 2021-2025" in europe.what
    company = _find(vs, "Company: revenue growth")                        # 5.8% ahead against 3.2% before:
    assert company.fix.startswith("Faster than the company's own past 3.2% a year")   # not "close"
    assert "extra growth" in company.fix and europe.fix.startswith("Faster than")
    assert not any(v.group == A.OPTIMISTIC[0] for v in vs)


def test_a_projection_above_management_is_more_optimistic(xpo):
    d = D.load(ROOT / "fixtures" / "guidance" / "docs", "42b504a3840e79eb80ea")
    [low] = G.check_reading({"items": [{
        "metric": "revenue_growth", "segment": "North American LTL", "about": "made-up", "basis": "CAGR",
        "from_year": 2021, "to_year": 2027, "low": 2, "high": 4, "bound": "range", "unit": "%",
        "sources": [{"page": 5, "quote": "Revenue CAGR of 6% to 8%"}]}]}, d)
    low.checked = True                                    # a made-up range, to see the direction
    vs = _verdicts(xpo, [low])
    v = next(v for v in vs if v.guidance == "2% to 4%")
    assert v.group == A.OPTIMISTIC[0] and "risky direction" in v.fix


# ------------------------------------------------------------------------------------------------ split or not

def test_the_xpo_model_is_split_the_way_the_calls_suggest(xpo):
    h, comp, _ = xpo
    calls = A.split_calls(h, comp)
    by = {c.item: c for c in calls}
    assert by["North American LTL"].call == "Keep it split ✓"
    assert by["European Transportation: Revenue by country or region"].call == "Keep it split ✓"
    assert "different rates" in by["European Transportation: Revenue by country or region"].why
    assert by["North American LTL: Revenue by country or region"].call == "Keep it together ✓"   # US is 98%
    assert by["North American LTL: Fuel surcharge revenue"].call == "Keep it split ✓"
    assert by["North American LTL: Insurance and claims"].call == "Keep it together ✓"
    assert "folded in" in by["North American LTL: Salaries, wages and employee benefits"].in_model
    assert all(c.agrees for c in calls)


def _line(seg, item, kind, vals):
    return S.Line(seg, item, kind, "$ millions", dict(vals), {y: ("10-K", 1, "q") for y in vals})


def test_a_small_segment_that_behaves_like_the_rest_is_kept_together():
    years = (2023, 2024, 2025)
    h = S.History("Co", "millions", list(years), ["Big", "Small"], [
        _line("Big", "Revenue", "revenue", {y: 900 + 10 * i for i, y in enumerate(years)}),
        _line("Small", "Revenue", "revenue", {y: 100 + 1 * i for i, y in enumerate(years)}),
        _line("Total", "Revenue", "revenue", {y: 1000 + 11 * i for i, y in enumerate(years)}),
        _line("Small", "Rent", "cost", {y: 2 for y in years}),
        _line("Big", "Fuel", "cost", {2023: 90, 2024: 120, 2025: 80}),
    ])
    comp = C.Comparison("m")
    comp.links = [C.Link("Tab", 5, "Small", {}, 1.0, 1, [(h.lines[1], 1)])]       # the model splits Small out
    by = {c.item: c for c in A.split_calls(h, comp)}
    assert by["Small"].call == "Could be combined (optional)" and not by["Small"].agrees
    assert by["Big"].call == "Split it out"                                  # 89% of revenue, not in the model
    assert by["Small: Rent"].call == "Keep it together ✓"
    assert by["Big: Fuel"].call == "Split it out" and "moved" in by["Big: Fuel"].why


def test_guidance_without_numbers_counts_when_the_model_moves_the_same_way(xpo):
    def says(way):
        return G.Guide("revenue", S.TOTAL, "revenue", "long term", None, None, None, None, "range", "", False, way,
                       [{"document": "Q3 call.pdf", "page": 2, "quote": "we expect revenue to move", "check": D.FOUND}], True)
    up = [v for v in _verdicts(xpo, [says("up")]) if "only the direction is checked" in v.what]
    assert len(up) == 1 and up[0].group == A.IN_LINE[0] and "Both say it rises" in up[0].what and "Q3 call.pdf" in up[0].source
    assert not [v for v in _verdicts(xpo, [says("down")]) if "only the direction is checked" in v.what]
