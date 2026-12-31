"""An AI's remark next to the units (Clean Harbors: "thousands ... (figures in the text are in millions ...)") must not make the
builds 1,000 times too large, leave the Revenue Build out of the export, or blank its graph."""
import json
from pathlib import Path

import pytest

from engine import default_history as dh
from engine import model_build as mb
from engine import sec_facts as sf
from engine import segment_build as B
from engine import segments as S
from test_build_check import FIRST, doc
from test_segment_build import xpo_history

DATA = Path(__file__).resolve().parent / "data"
REMARK = "thousands of US dollars (figures in the text are in millions where the unit says so)"


@pytest.mark.parametrize("said, plain", [
    (REMARK, "thousands of US dollars"), ("$ in millions", "$ in millions"), ("$000s", "$000s"), ("", ""),
    ("US dollars in thousands, except per share data", "US dollars in thousands"),
    ("(in thousands of US dollars; text in millions)", "in thousands of US dollars"),
    ("Dollars in thousands and shares in millions", "Dollars in thousands"),
    ("The dollar amounts in the segment tables are in thousands", "thousands of US dollars")])
def test_the_units_lose_their_remarks(said, plain):
    assert S.plain_units(said) == plain


def test_a_reading_with_a_remark_keeps_short_units():
    assert S.check_reading({**FIRST, "units": REMARK}, doc()).units == "thousands of US dollars"


def facts():
    path = next(p for p in (DATA / "sec_xpo_facts.json", Path("tests/data/sec_xpo_facts.json")) if p.exists())
    return sf.Facts(json.loads(path.read_text())["raw"])


def xpo_build(k: float, units: str):
    h = xpo_history()
    h.units = units
    for x in h.lines:
        if x.kind in ("revenue", "revenue_part"):
            x.values = {y: v * k for y, v in x.values.items()}
    return B.build(h, [])


def test_the_export_uses_a_build_in_thousands_and_says_why_it_leaves_one_out():
    b = mb.gather(facts(), "XPO", segments=xpo_build(1000, S.plain_units(REMARK)))
    assert b.rev_build is not None and mb.has_segments(b) and not b.left_out
    b = mb.gather(facts(), "XPO", segments=xpo_build(2, "$ millions"))
    assert b.rev_build is None and "and the 10-K has $" in b.left_out


def test_waste_companies_are_not_utilities_and_a_deal_s_price_or_airspace_is_no_driver():
    assert dh.industry_of_sic(4955) == dh.industry_of_sic(4953) == "Business services"
    assert dh.industry_of_sic(4911) == dh.industry_of_sic(4961) == "Utilities and power"
    src = lambda ys: {y: ("10-K", 1, "q") for y in ys}
    rev = {2023: 100.0, 2024: 110.0, 2025: 120.0}
    other = [S.Line("ES", "Remaining landfill airspace", "measure", "million cubic yards", {2024: 30.0, 2025: 28.0}, src((2024, 2025))),
             S.Line("ES", "Purchase price of the business acquired", "measure", "$ million", {2024: 5.0, 2025: 6.0}, src((2024, 2025)))]
    a = B.build(S.History("Co", "$ millions", [2023, 2024, 2025], ["ES"], [S.Line("ES", "Revenue", "revenue", "$ millions", rev, src(rev)), *other]))
    assert not [r for s in a.segments for r in s.rows if "airspace" in r.name or "urchase price" in r.name]
