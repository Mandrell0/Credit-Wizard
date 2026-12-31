"""The hover of every number in the Revenue and Cost builds: its math gives the number in the table."""
import re

import pytest
from streamlit.testing.v1 import AppTest

from engine import cell_math as M, cost_build as C, segment_build as B
from engine.deep_build import REST
from test_build_excel import _built
from test_deep_build import FUEL, MILES, RATE, TRUCKS, trucking
from test_volume_price import APP, SOLD, buses, built


def deep(*drivers):
    h = trucking(*drivers)
    a = B.build(h)
    return a, C.build(h, a)


def with_deals():
    a, c = _built()
    seg, corp = a.segments[0].name, a.segments[1].name
    a.deals = {seg: [("Bought Co", {y: 200.0 for y in a.projected}, 0.10)], corp: [("Sold part", {y: -0.2 for y in a.projected}, None, True)]}
    c.extra = {seg: [("Savings", {y: -15.0 for y in a.projected})]}
    B.compute(a)
    return a, C.compute(c, a)


def down(pair):
    a = B.downside(pair[0])
    return a, C.downside(pair[1], a)


CASES = {"xpo": _built, "xpo simple": lambda: _built(True), "xpo downside": lambda: _built(case="downside"),
         "xpo simple downside": lambda: _built(True, "downside"), "deals": with_deals,
         "buses": lambda: built(buses(SOLD)), "buses estimated": lambda: built(buses()), "buses downside": lambda: down(built(buses(SOLD))),
         "four": lambda: deep(TRUCKS, MILES, RATE, FUEL), "four estimated": deep, "four mixed": lambda: deep(TRUCKS, RATE)}


@pytest.mark.parametrize("case", CASES)
def test_every_number_says_how_it_was_made_and_the_math_gives_it(case):
    a, c = CASES[case]()
    maths, silent, held = 0, [], []
    for x in (a, c):
        for s in x.segments:
            t = M.Table(x, s, {}, a)
            for r in [r for r in s.rows if not r.name.endswith(REST)]:              # held at 100: its own test is in test_deep_build
                for y, v in r.values.items():
                    if v is None:
                        continue
                    got = t.explain(r, y)
                    if got is None:
                        silent.append((s.name, r.name, y))
                    elif got.steps:
                        maths += 1
                        assert got.value() == pytest.approx(v, rel=1e-6, abs=1e-6), (s.name, r.name, y)
                        assert any(bold for st in got.steps for _, bold in st.words)
                    elif y in a.projected and r.kind not in ("input",) and v:
                        held.append((s.name, r.name, y, got.says))      # a projected result has its math
    assert maths > 60 and not silent and not held, (maths, silent[:8], held[:8])


def test_the_printed_numbers_can_be_checked_by_hand():
    a, c = _built()
    checked = 0
    for x in (a, c):
        for s in x.segments:
            t = M.Table(x, s, {}, a)
            for r in s.rows:
                for y in x.projected:
                    got = t.explain(r, y)
                    if not got or not got.steps:
                        continue
                    text = " ".join(f"{st.op} {''.join(w for w, _ in st.words)}" for st in got.steps).replace(",", "")
                    text = re.sub(r"([\d.]+)%", lambda m: f"({m[1]}/100)", text).replace("×", "*").replace("÷", "/").replace("−", "-")
                    v = r.values[y]
                    growth = got.steps[-1].op == "−" and got.steps[-1].value == 1.0
                    if growth:
                        text = "(" + text.rsplit(" - 1", 1)[0] + ") - 1"
                    assert eval(text) == pytest.approx(v, rel=0.001, abs=1.5 if r.unit == x.units else 0.001), (s.name, r.name, y, text)
                    checked += 1
    assert checked > 100


def test_revenue_from_volume_and_price_shows_both():
    a, _ = built(buses(SOLD))
    s = a.segments[0]
    got = M.Table(a, s).explain(next(r for r in s.rows if r.name == "Bus revenue"), 2026)
    assert [x.op for x in got.steps] == ["", "×", "×"]
    assert "Buses sold" in got.steps[1].name and "verage price" in got.steps[2].name
    price = next(r for r in s.rows if r.name == "Average price")
    assert [x.op for x in M.Table(a, s).explain(price, 2025).steps] == ["", "÷", "×"]             # revenue ÷ buses, in dollars
    assert "p.1" in M.Table(a, s).explain(next(r for r in s.rows if r.name == "Buses sold"), 2024).says


def test_an_estimated_price_names_its_index_and_the_volume_comes_from_it():
    a, _ = deep()
    s = a.segments[0]
    row = lambda n: next(r for r in s.rows if r.name == n)
    t = M.Table(a, s)
    assert "FRED" in t.explain(row("Average price"), 2024).says
    assert any("Average price" in x.name for x in t.explain(row("Volume"), 2024).steps)


def test_a_typed_number_says_so():
    a, _ = _built()
    s = a.segments[0]
    row = next(r for r in s.rows if r.f and r.f[0] == "grow")
    y = a.projected[0]
    edits = {row.input_key: {y: 0.2}}
    B.compute(a, edits)
    row = next(r for r in s.rows if r.input_key == row.input_key)
    assert M.Table(a, s, edits).explain(row, y).steps[1].name == "growth you typed"


def test_math_that_does_not_give_the_number_is_not_shown():
    a, _ = _built()
    s = a.segments[0]
    row = next(r for r in s.rows if r.kind == "total")
    row.values = {**row.values, a.projected[0]: 1.0}
    got = M.Table(a, s).explain(row, a.projected[0])
    assert got is None or not got.steps


def test_the_hovers_on_screen():
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["function"] = "Build and Improve the Model"
    at.session_state["seg_sample"] = True
    at.run()
    assert not at.exception, at.exception
    tables = [str(m.value) for m in at.markdown if "ct build" in str(m.value)]
    assert len(tables) >= 4
    totals = [t for t in tables if "Total revenue" in t]
    assert totals and all(re.search(r"Total revenue, 20\d\dE</span><span class='tp'><b>[\d,]+</b>", t) for t in totals)
    assert all("= <b>" in t for t in tables if "Industry: hourly pay" not in t)          # (that one is FRED's)
