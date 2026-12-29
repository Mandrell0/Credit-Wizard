"""Milestone 12: Projection building. Every projected input gets questions, answers change the builds (and nothing
changes without answers), the "Other" reader turns plain words into numbers, and deals found in the documents get
their own questions."""
import glob
from pathlib import Path

from engine import cost_build as C
from engine import documents as D
from engine import events as E
from engine import questionnaire as Q
from engine import segment_build as B
from engine import stance as S
from test_segment_build import xpo_guides, xpo_history

ROOT = Path(__file__).resolve().parent.parent / "fixtures"


def built():
    h, g = xpo_history(), xpo_guides()
    a = B.build(h, g)
    c = C.build(h, a, g)
    da = B.downside(a)
    dc = C.downside(c, da)
    return h, g, a, c, da, dc, Q.questions(a, c, g, da, dc)


def by_id(qs):
    return {q.id: q for q in qs}


def test_every_projected_input_has_a_base_question_and_growth_inputs_a_downside_one():
    h, g, a, c, da, dc, qs = built()
    cov = {(q.case, t) for q in qs for t in q.targets}
    for s in a.segments:
        for i in s.inputs:
            assert (Q.BASE, ("rev", i.key)) in cov, i.key
            if i.mode == B.GROWTH:
                assert (Q.DOWN, ("rev", i.key)) in cov, i.key
    for s in c.segments:
        for i in s.inputs:
            assert (Q.BASE, ("cost", i.key)) in cov, i.key
    for s in dc.segments:                        # the downside's fixed-cost deleverage too
        for i in s.inputs:
            if i.key.endswith("|deleverage"):
                assert (Q.DOWN, ("cost", i.key)) in cov
    n = Q.counts(qs)
    assert n[Q.BASE] >= 30 and n[Q.DOWN] >= 20
    for q in qs:                                 # the app's own rule is always first; options are distinct
        assert q.options[0].id == Q.DECIDE and q.research


def test_guidance_options_land_on_management_s_range():
    *_, a, c, da, dc, qs = built()
    q = by_id(qs)["rev|base|North American LTL|Shipments per day"]
    ids = [o.id for o in q.options]
    assert {"guide_low_2027", "guide_mid_2027", "guide_high_2027"} <= set(ids)
    hi = q.option("guide_high_2027")
    work = B.build(xpo_history(), xpo_guides())
    i = next(i for s in work.segments for i in s.inputs if i.key == q.targets[0][1])
    i.values.update(hi.values)
    B.compute(work)
    ltl = next(s for s in work.segments if s.name == "North American LTL")
    assert abs(((ltl.revenue[2027] / ltl.revenue[2021]) ** (1 / 6) - 1) - 0.08) < 1e-4    # 8%: the high end
    assert "p." in hi.source


def test_no_answers_change_nothing():
    h, g, a, c, da, dc, qs = built()
    a2 = B.build(h, g)
    assert Q.apply_revenue(a2, qs, {}) == []
    d2 = B.downside(a2)
    Q.downside_revenue(d2, a2, qs, {})
    assert all(abs(d2.total[y] - da.total[y]) < 1e-9 for y in da.total)
    # "Let Credit Wizard decide" everywhere is the same as no answers
    every = {q.id: {"pick": Q.DECIDE} for q in qs}
    a3 = B.build(h, g)
    Q.apply_revenue(a3, qs, every)
    d3 = B.downside(a3)
    Q.downside_revenue(d3, a3, qs, every)
    assert all(abs(d3.total[y] - da.total[y]) < 1e-9 for y in da.total)


def test_answers_move_the_builds_and_the_downturn():
    h, g, a, c, da, dc, qs = built()
    q = by_id(qs)
    v = "rev|base|North American LTL|Shipments per day"
    r = S.read("grows 2% a year", q[v])
    ans = {v: {"pick": Q.OTHER, "text": "grows 2% a year", "values": r.values, "why": r.how},
           "eco|down|start": {"pick": "y2028"}, "eco|down|length": {"pick": "n2"},
           "eco|down|depth": {"pick": "severe"},
           "rev|down|North American LTL|Shipments per day": {"pick": "fall10"},
           "cost|down|cost|North American LTL|deleverage": {"pick": "d0.02"}}
    a2 = B.build(h, g)
    Q.apply_revenue(a2, qs, ans)
    i = next(i for s in a2.segments for i in s.inputs if i.key == "North American LTL|Shipments per day")
    assert all(abs(i.values[y] - 0.02) < 1e-9 for y in a2.projected)
    assert "Projection building" in i.reasons[2026]
    d2 = B.downside(a2)
    Q.downside_revenue(d2, a2, qs, ans)
    di = next(i for s in d2.segments for i in s.inputs if i.key == "North American LTL|Shipments per day")
    assert abs(di.values[2029] + 0.10) < 1e-9          # the trough: your 10% fall
    assert abs(di.values[2026] - 0.02) < 1e-9          # before the downturn: the base case
    assert di.values[2028] < 0.02                      # the downturn starts in 2028
    c2 = C.build(h, a2, g)
    dc2 = C.downside(c2, d2)
    Q.downside_costs(dc2, c2, qs, ans)
    dl = next(i for s in dc2.segments for i in s.inputs if i.key == "cost|North American LTL|deleverage")
    assert abs(dl.values[2029] - 0.02) < 1e-9 and dl.values[2027] == 0.0


def test_stance_reader():
    *_, qs = built()
    q = by_id(qs)
    v = q["rev|base|North American LTL|Shipments per day"]
    assert S.read("4% a year", v).values[2028] == 0.04
    r = S.read("falls 5% in 2027 then grows 3% from 2028", v)
    assert r.values[2027] == -0.05 and r.values[2029] == 0.03 and abs(r.values[2026] - v.decide.values[2026]) < 1e-6
    more = S.read("a little more than guidance", v)
    assert more.values[2026] > v.refs["guidance"][2026]
    far = S.read("25% a year", v)
    assert far.warnings and far.suggestion[2026] < 0.25            # a realistic number on the same side
    p = q["rev|base|North American LTL|Gross revenue per hundredweight, excluding fuel surcharges"]
    assert S.read("slows to inflation after 2027", p).values[2028] == S.INFLATION
    sh = q["cost|base|cost|North American LTL|Purchased transportation|share"]
    r = S.read("$50mm more than the app", sh)
    assert abs(r.values[2026] - (sh.decide.values[2026] + 50e6 / sh.refs["per"][0])) < 1e-6
    assert S.read("goes to 4% by 2028", sh).values[2028] == 0.04
    assert S.read("2008-like", q["eco|down|depth"]).values[2026] == 2.0
    assert S.read("starts in 2028", q["eco|down|start"]).values[2026] == 2028
    assert S.read("a slow U-shaped recovery", q["eco|down|recovery"]).pick == "slow"
    d = q["rev|down|North American LTL|Shipments per day"]
    assert S.read("drops by 8%", d).values[2026] == -0.08
    assert not S.read("no idea", v).ok
    r = S.read("a little more than guidance, then falls 3% in 2029", v)    # guidance reaches 2027 only
    assert set(v.refs["guidance"]) == {2026, 2027} and r.values[2029] == -0.03
    assert r.values[2028] > v.decide.values[2028] and r.values[2028] < r.values[2027]
    assert "guidance doesn't reach this year" in r.how and r.how.count("2026-2027") == 1
    r = S.read("2 points above the app", v)                                # the app's number, year by year
    assert all(abs(r.values[y] - v.decide.values[y] - 0.02) < 1e-6 for y in v.years)


def test_events_found_in_the_documents_and_their_effects():
    h, g, a, c, *_ = built()
    docs = [D.load(ROOT / "guidance" / "docs", Path(f).stem) for f in glob.glob(str(ROOT / "guidance" / "docs" / "*.json"))]
    evs = E.attach_questions(E.find(docs, [s.name for s in a.segments]), a)
    kinds = {(e.kind, e.segment) for e in evs}
    assert ("sale", "European Transportation") in kinds and any(e.kind == "buyback" for e in evs)
    sale = next(e for e in evs if e.kind == "sale")
    assert "divest the European business" in sale.sentences[0][2] and sale.sentences[0][1] == 32
    pre = f"event|base|{sale.id}"
    ans = {pre + "|when": {"pick": "y2027"}, pre + "|money": {"pick": Q.OTHER, "values": {"2026": 3000.0}},
           pre + "|use": {"pick": "debt"}}
    eff = E.effects(evs, ans, a)
    assert eff.deals == {2027: -3000.0} and eff.debt == {2027: -3000.0}
    E.apply_builds(a, c, eff)
    eu = next(s for s in a.segments if s.name == "European Transportation")
    assert eu.revenue[2027] == 0.0 and eu.revenue[2026] > 0
    assert [r.name for r in eu.rows][-3:] == ["Sold: European business", "European Transportation revenue", "Growth"]
    C.compute(c, a)
    ce = next(s for s in c.segments if s.name == "European Transportation")
    assert abs(ce.ebitda[2028]) < 1e-6 and ce.ebitda[2026] > 0


# ------------------------------------------------------------------------- lessons from trying it on 20 companies

def _hist(segs, rows, years=(2023, 2024, 2025)):
    from engine import segments as SG
    return SG.History("Co", "millions of US dollars", list(years), segs,
                      [SG.Line(s, i, k, "$ millions", dict(zip(years, v))) for s, i, k, v in rows])


def _segment_questions(h):
    a = B.build(h)
    d = B.downside(a)
    c = C.build(h, a)
    return a, by_id(Q.revenue_questions(a, [], d) + Q.cost_questions(c, C.downside(c, d)))


def test_a_segment_that_never_fell_is_not_offered_a_worst_year_but_old_answers_still_work():
    a, qs = _segment_questions(_hist(["Digital"], [("Digital", "Revenue", "revenue", (900, 1000, 1150))]))
    q = qs["rev|down|Digital|Revenue"]
    ids = [o.id for o in q.options]
    assert "worst" not in ids and "double" not in ids and {"fall2", "fall10"} <= set(ids)
    assert "never fell" in q.note and "Revenue revenue" not in q.text and "its revenue" in q.text
    assert q.option("worst") is not None and Q.resolve(q, {"pick": "worst"})


def test_growth_that_cannot_last_is_flagged_and_an_easing_path_offered():
    a, qs = _segment_questions(_hist(["New basin"], [("New basin", "Revenue", "revenue", (None, 200, 800))]))
    q = qs["rev|base|New basin|Revenue"]
    now = next(i for i in a.segments[0].inputs if i.mode == B.GROWTH)               # the app's own path eases by itself
    assert now.values[2026] == 0.12 and round(now.values[2030], 6) == 0.03 and "can't last" not in q.note
    assert q.option("ease") is None                                                  # it would be the same as the app's
    assert q.band[1] <= 0.5


def test_small_costs_get_small_steps_and_dollars():
    a, qs = _segment_questions(_hist(["Casinos"], [("Casinos", "Revenue", "revenue", (4000, 4000, 4000)),
                                                   ("Casinos", "Gaming taxes", "cost", (120, 121, 120)),
                                                   ("Casinos", "Labor expense", "cost", (1100, 1150, 1200))]))
    small, big = (next(q for k, q in qs.items() if k.startswith("cost|down|") and n in k)
                  for n in ("Gaming taxes", "Labor expense"))
    assert [o.values[2026] for o in small.options if o.id.startswith("up")] == [0.0025, 0.005, 0.01]
    assert [o.values[2026] for o in big.options if o.id.startswith("up")] == [0.005, 0.01, 0.02]
    assert small.option("up0.02").old and Q.resolve(small, {"pick": "up0.02"})
    base = next(q for k, q in qs.items() if k.startswith("cost|base|") and "Gaming taxes" in k)
    assert "about $1" in base.options[0].label


def test_every_question_offers_distinct_choices_inside_its_own_band():
    *_, qs = built()
    for q in qs:
        labels = [o.label for o in q.options]
        assert len(labels) == len(set(labels)), q.id
        assert not any(o.old for o in q.options), q.id
        lo, hi = q.band or (None, None)
        if q.kind == Q.GROWTH and lo is not None:
            for o in q.options:
                for v in o.values.values():
                    assert abs(v) > 0.5 or lo - 1e-9 <= v <= hi + 1e-9, (q.id, o.id)
def test_other_answers_read_like_people_write_them():
    *_, qs = built()
    q = by_id(qs)
    money = next(x for x in qs if x.kind == Q.MONEY and x.refs.get("last") is not None)
    last = money.refs["last"]
    r = S.read("$200mm more than last year", money)                 # the placeholder's own example
    assert r.ok and all(abs(r.values[y] - (last + 200)) < 1e-6 for y in money.years)
    r = S.read("grows with inflation", money)                      # last year's amount, up 3% a year
    first = min(money.years)
    assert abs(r.values[first] - last * 1.03) < 1e-6 and abs(r.values[first + 1] - last * 1.03 ** 2) < 1e-6
    sh = q["rev|base|North American LTL|Fuel surcharge revenue"]
    assert abs(S.read("flat", sh).values[min(sh.years)] - sh.refs["last"]) < 1e-5   # held at last year's level
    nope = S.read("grows with inflation", sh)                       # a share of revenue doesn't grow with prices
    assert not nope.ok and "inflation is a growth rate" in nope.how
    assert not S.read("$200mm more than last year", q["eco|base|slowdown"]).ok   # no match on 'year' alone
