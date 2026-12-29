"""Milestone 10 step d2: the cost build: each segment's 10-K cost lines projected the way CREDIT's XPO model does it,
down to adjusted EBITDA and the operating ratio, aimed at management's guidance."""
from engine import cost_build as C
from engine import segment_build as B
from test_segment_build import xpo_guides, xpo_history


def seg(c, name):
    return next(s for s in c.segments if s.name == name)


def row(s, name):
    return next(r for r in s.rows if r.name == name)


def built(guides=None):
    h = xpo_history()
    a = B.build(h, guides)
    return h, a, C.build(h, a, guides)


def test_each_cost_is_projected_the_xpo_way():
    _, a, c = built()
    assert [s.name for s in c.segments] == ["North American LTL", "European Transportation", "Corporate"]
    ltl = seg(c, "North American LTL")
    methods = {ln.item: m for ln, m in ltl.lines}
    assert methods["Salaries, wages and employee benefits"] == "volume"           # LTL has shipments
    assert methods["Purchased transportation"] == "share"
    assert methods["Pension (income) expense"] == "average"
    assert methods["Gains on sales of property and equipment"] == "average"
    eu = seg(c, "European Transportation")
    assert {ln.item: m for ln, m in eu.lines}["Salaries, wages and employee benefits"] == "share"   # no volume
    assert {m for _, m in seg(c, "Corporate").lines} == {"flat"}
    # purchased transportation fell every year (7.8%, 5.1%, 2.5% of revenue): the latest share is kept
    pt = next(i for i in ltl.inputs if i.name == "Purchased transportation, % of revenue")
    assert round(pt.values[2026], 4) == round(123 / 4832, 4) and "moved one way" in pt.why
    # insurance moved both ways: its average share
    ins = next(i for i in ltl.inputs if i.name == "Insurance and claims, % of revenue")
    assert abs(ins.values[2026] - (102 / 4671 + 80 / 4899 + 111 / 4832) / 3) < 1e-9
    # actual years are the 10-K's; the reported EBITDA is kept
    assert row(ltl, "Adjusted EBITDA").values[2025] == 1142 and ltl.ebitda[2021] == 826
    assert row(ltl, "Salaries, wages and employee benefits").values[2025] == -2520          # a cost is shown as a negative
    assert row(ltl, "Gains on sales of property and equipment").values[2025] > 0            # and a gain as a positive
    assert row(ltl, "Total costs").values[2025] < 0
    assert "p." in row(ltl, "Adjusted EBITDA").source
    # costs + EBITDA + the small adjustment give the revenue in projected years
    for s in c.segments[:2]:
        for y in c.projected:
            other = -next((r.values[y] for r in s.rows if r.name == "Other adjustments"), 0.0)
            assert abs(sum(v[y] for v in s.costs.values()) + s.ebitda[y] + other - s.revenue[y]) < 1e-6


def test_salaries_follow_wage_inflation_volume_and_productivity():
    _, a, c = built()
    ltl = seg(c, "North American LTL")
    sal = ltl.costs["Salaries, wages and employee benefits"]
    vols = C._volume_series(next(s for s in a.segments if s.name == ltl.name), ltl.plan["vol"])
    wage = next(i for i in ltl.inputs if i.name == "Wage inflation").values[2026]
    assert 0.04 < wage < 0.06                                     # salaries per shipment grew about 5% a year
    staffed = C._staffed(vols, {y: C.LABOR_FLEX for y in c.projected}, c)
    assert vols[2026] < vols[2025] and staffed[2026] == vols[2025] + 0.5 * (vols[2026] - vols[2025])   # labor flex
    assert abs(sal[2026] - 2520 * (1 + wage) * staffed[2026] / staffed[2025]) < 1e-6
    key = next(i.key for i in ltl.inputs if i.name == "Productivity gain")
    C.compute(c, a, {key: {2026: 0.02}})
    assert abs(ltl.costs["Salaries, wages and employee benefits"][2026] - sal[2026] * 0.98) < 1e-6
    assert ltl.ebitda[2026] > 0 and ltl.costs["Purchased transportation"][2026] > 0


def test_costs_follow_the_revenue_build_as_changed():
    h, a, c = built()
    ltl = seg(c, "North American LTL")
    before = ltl.costs["Fuel, operating expenses and supplies"][2026]
    sal = ltl.costs["Salaries, wages and employee benefits"][2026]
    rev = next(s for s in a.segments if s.name == ltl.name)
    price = next(i for i in rev.inputs if "hundredweight" in i.name)
    B.compute(a, {price.key: {2026: price.values[2026] + 0.10}})                 # 10 points more price growth
    C.compute(c, a)
    assert ltl.costs["Fuel, operating expenses and supplies"][2026] > before * 1.08
    assert abs(ltl.costs["Salaries, wages and employee benefits"][2026] - sal) < 1e-6   # price leaves volume alone


def test_guidance_sets_the_productivity_gain_and_every_guide_is_met():
    gd = xpo_guides()
    _, a, c = built(gd)
    ltl = seg(c, "North American LTL")
    prod = next(i for i in ltl.inputs if i.name == "Productivity gain")
    assert prod.values[2026] > 0.02 and prod.values[2027] > 0 and prod.values[2028] == 0
    assert "250 basis points or better" in prod.why and "Adjusted EBITDA CAGR of 11% to 13%" in prod.why
    assert [(w, met) for w, v, u, met, src in c.checks] == [
        ("North American LTL operating ratio improvement 2026 vs 2025: at least 250 bps", True),
        ("North American LTL adjusted EBITDA growth 2021-2027 CAGR: 11% to 13%", True),
        ("North American LTL operating ratio improvement 2027 vs 2021: at least 600 bps", True)]
    assert abs((ltl.operating_ratio[2025] - ltl.operating_ratio[2026]) * 1e4 - 250) < 0.5
    # a change that undoes the productivity gain misses the guidance, and the check says so
    C.compute(c, a, {prod.key: {2026: 0.0, 2027: 0.0}})
    assert [met for *_, met, _ in C.check(c, gd)] == [False, False, False]
    assert len(c.notes) == 1 and c.notes[0].startswith("North American LTL: costs aimed at")


def test_the_company_totals_use_the_10k_totals_for_actual_years():
    _, a, c = built()
    assert c.total("Salaries, wages and employee benefits")[2025] == 3424          # not 2520 + 888 + 15 = 3423
    assert c.total("Adjusted EBITDA")[2025] == 1272
    assert c.total("Adjusted EBITDA")[2026] == sum(s.ebitda[2026] for s in c.segments)


def test_reasons_by_year_group_the_same_years():
    gd = xpo_guides()
    _, a, c = built(gd)
    prod = next(i for i in seg(c, "North American LTL").inputs if i.name == "Productivity gain")
    got = B.explain(prod)
    assert [ys for ys, _, _ in got] == ["2026", "2027", "2028-2030"]
    assert "250 basis points or better" in got[0][2] and got[2][1] == "0.0%"
    edited = B.explain(prod, {2029: 0.01})
    assert [ys for ys, _, _ in edited] == ["2026", "2027", "2028", "2029", "2030"]
    assert edited[3][1] == "1.0%" and edited[3][2].startswith("you changed it")


def test_the_downside_is_a_recession_with_sticky_costs():
    gd = xpo_guides()
    h, a, c = built(gd)
    ad = B.downside(a)
    cd = C.downside(c, ad)
    ltl, base = seg(cd, "North American LTL"), seg(c, "North American LTL")
    assert ltl.ebitda[2026] == base.ebitda[2026]                    # the first year as in the base case
    assert ltl.ebitda[2028] < 0.7 * base.ebitda[2028]               # the trough
    delev = next(i for i in ltl.inputs if i.name.startswith("Fixed-cost deleverage"))
    assert [delev.values[y] for y in cd.projected] == [0.0, 0.005, 0.01, 0.0075, 0.0025]
    prod = next(i for i in ltl.inputs if i.name == "Productivity gain")
    assert prod.values[2026] > 0 and all(prod.values[y] == 0 for y in cd.projected[1:])
    sal = ltl.costs["Salaries, wages and employee benefits"]
    vols = C._volume_series(next(s for s in ad.segments if s.name == ltl.name), ltl.plan["vol"])
    assert sal[2028] / sal[2027] > vols[2028] / vols[2027]          # labor flex: salaries fall less than volume
    assert any(r.name == "Staffed volume vs actual volume" for r in ltl.rows)
    assert all("Downside case." in i.why for s in cd.segments for i in s.inputs)
    assert [met for *_, met, _ in C.check(cd, gd)] == [True, False, False]


def test_the_simple_cost_build_combines_lines_and_loses_none():
    gd = xpo_guides()
    h = xpo_history()
    a = B.build(h, gd)
    c = C.build(h, a, gd, simple=True)
    ltl = seg(c, "North American LTL")
    assert [ln.item for ln, _ in ltl.lines] == ["Salaries, wages and employee benefits", "Operating costs", "Insurance and claims",
                                                "Gains, pension and other"]
    full = C.build(h, a, gd)
    assert sorted(p for ln, _ in ltl.lines for p in C._parts(ln)) == sorted(ln.item for ln, _ in seg(full, "North American LTL").lines)
    for x, y in ((c, full), (C.downside(c, B.downside(a)), C.downside(full, B.downside(a)))):
        for s, t in zip(x.segments, y.segments):                                    # every year's costs and EBITDA are the same
            assert s.ebitda.keys() == t.ebitda.keys() and all(abs(s.ebitda[n] - t.ebitda[n]) < 1e-6 for n in s.ebitda)
            assert all(abs(sum(v.get(n, 0) for v in s.costs.values()) - sum(v.get(n, 0) for v in t.costs.values())) < 1e-6 for n in x.years)
    assert [ln.item for ln, _ in seg(c, "Corporate").lines] == ["Corporate costs"]
    assert seg(c, "Corporate").ebitda[2026] == -16
    assert all(met for *_, met, _ in c.checks)
    # simple and detailed start from the same actual years
    assert c.total("Adjusted EBITDA")[2025] == sum(s.ebitda[2025] for s in c.segments)
