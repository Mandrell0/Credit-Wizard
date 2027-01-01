"""Which of the Projection Building questions are worth asking: fewer, and the ones that move the numbers.

engine/questionnaire.py can ask about every projected number (about 90 for a company with two segments). Here each one
is scored by what a plausible miss on it does to the company's yearly EBITDA or cash, as a share of revenue (the builds
are worked out again with the number moved), and only the big ones are asked:

    pick(qs, a, c, b, fit, events, keep) -> [Question]       30 to 60 questions, 15 at most on any topic

A question left out keeps the app's own projection, exactly as "Let Credit Wizard decide" does, and an answer given
before still counts and is still shown (keep). Each question asked says what it moves (Question.matters).
"""
from __future__ import annotations

import copy
import re
from typing import Optional

from . import cost_build as CB
from . import questionnaire as Q
from . import segment_build as B

PER_TOPIC = 15
LOW, GOAL, HIGH = 30, 50, 60
WORKING_MOST = 5
WORKING_SWING = 0.01             # a balance sheet line is asked when its past swings moved cash by 1% of revenue
SMALL = 0.001                    # a miss that moves yearly EBITDA by less than 0.1% of revenue isn't worth a question
ALWAYS = ("eco|", "model|base|capex", "model|base|debt_rate", "model|base|issuance", "model|base|min_cash",
          "model|down|capex", "model|base|rev_total", "model|down|rev_total", "model|down|margin")
# never on their own: the answer hardly matters, or another question already covers it
NEVER = ("model|base|other_da",)

PENDING = re.compile(r"\b(will (?!not)|plans? to|expects? to|intends? to|agreed to|(?:definitive|purchase|merger) agreement to|"
                     r"pending|proposed|to be completed|subject to (?:customary|regulatory|closing)|remains? in effect|"
                     r"on track|underway|strategic alternatives|is evaluating)\b", re.I)
BEFORE = re.compile(r"\b(?:has|have|had|was|were|been)?\s*(?:completed|acquired|sold|closed|entered into|consummated)\b", re.I)
# the questions of one event, the ones that decide the numbers first
EVENT_ASK = {"sale": ("when", "revenue", "money", "use"), "acquisition": ("when", "revenue", "margin", "money", "pay"),
             "restructuring": ("savings", "ramp"), "expansion": ("growth", "segment"), "buyback": ("use",)}


# ------------------------------------------------------------------------------------------------ deals and plans

def event_rank(e, first: int, revenue: float) -> float:
    """How much an event is worth asking about; 0: it is history, or words with nothing to decide. first: the first
    projected year. revenue: last year's, in dollars."""
    size = max(e.amounts, default=0.0) / revenue if revenue else 0.0
    if e.kind == "buyback":
        return 1.0 + min(size, 1.0) if e.amounts else 0.0
    ahead = False
    for _, _, s in e.sentences:
        years = [int(y) for y in re.findall(r"\b(20\d\d)\b", s)]
        if years and max(years) < first - 1:
            continue                                      # an old deal told again
        if PENDING.search(s) or any(y >= first for y in years) and not BEFORE.search(s):
            ahead = True
    if not ahead:
        return 0.0
    if e.kind == "restructuring" and not e.amounts:
        return 0.0
    named = not re.match(r"(a business|cost program|capacity)$", e.name)
    if not named and not e.amounts:
        return 0.0
    return 1.0 + (1.0 if named else 0.0) + (0.5 if e.segment else 0.0) + min(size, 1.0)


def event_questions(events: list, first: int, revenue: float, segments: int, room: int) -> list:
    """The questions of the events that matter most, each event's together, room at most."""
    out = []
    for e in sorted(events or [], key=lambda e: -event_rank(e, first, revenue)):
        if event_rank(e, first, revenue) <= 0:
            continue
        ask = EVENT_ASK.get(e.kind, ())
        if e.kind == "acquisition" and segments > 1 and not e.segment:
            ask += ("segment",)
        by = {q.id.rsplit("|", 1)[-1]: q for q in e.questions}
        mine = [by[k] for k in ask if k in by and not (k == "segment" and segments < 2)]
        if len(out) + len(mine) <= room:
            out += mine
    return out


# ------------------------------------------------------------------------------------------------ what an answer moves

def _ebitda(c, a) -> Optional[float]:
    y = a.projected[-1]
    if c is None:
        return None
    return c.total("Adjusted EBITDA").get(y)


def _step(q) -> tuple:
    """(the step shown, its words, how many of them a plausible miss is)."""
    xs = [v for v in q.history.values() if isinstance(v, (int, float))]
    mid = sum(xs) / len(xs) if xs else 0.0
    spread = (sum((x - mid) ** 2 for x in xs) / len(xs)) ** 0.5 if len(xs) > 1 else 0.0
    if q.kind == Q.GROWTH:
        return 0.01, "One point a year", min(5.0, max(1.0, spread / 0.01 / 2))
    if q.kind == Q.SHARE:
        app = abs(q.refs.get("app") or mid)
        if app < 0.05 and "|flex" not in q.id:
            return 0.001, "A tenth of a point", max(1.0, min(20.0, max(spread, 0.1 * app) / 0.001))
        if q.id.endswith("|flex"):
            return 0.25, "25 points more flex", 1.0
        if q.id.endswith("|follow"):
            return 0.25, "25 points more", 1.0
        return 0.01, "One point", max(0.5, min(5.0, max(spread, 0.02 * app) / 0.01))
    if q.kind == Q.DAYS:
        return 1.0, "One day", max(1.0, spread)
    return 0.10, "10% more", max(0.5, min(5.0, spread / abs(mid) / 0.10 if mid else 1.0))


def _moved(q, a, c, d: float) -> Optional[tuple]:
    """(revenue, EBITDA) of the last projected year with the question's number moved by d."""
    where, key = q.targets[0]
    a2, c2 = copy.deepcopy(a), copy.deepcopy(c)
    pool = a2.segments if where == "rev" else c2.segments if c2 is not None else []
    i = next((i for s in pool for i in s.inputs if i.key == key), None)
    if i is None:
        return None
    for y in i.values:
        i.values[y] = i.values[y] * (1 + d) if q.kind == Q.MONEY else i.values[y] + d
    if where == "rev":
        B.follow(a2, {key})
        B.compute(a2)
    if c2 is not None:
        CB.compute(c2, a2)
    return a2.total.get(a2.projected[-1]), _ebitda(c2, a2)


def _dollars(x: float, units: str) -> str:
    v = abs(x) * Q._unit_dollars(units)
    return f"${v / 1e9:,.1f}bn" if v >= 1e9 else f"${v / 1e6:,.0f}mm" if v >= 9.5e6 else f"${v / 1e6:,.1f}mm"


def build_impact(q, a, c) -> tuple:
    """(share of revenue a plausible miss moves in the last projected year, the words shown under the question)."""
    step, words, times = _step(q)
    base = a.total.get(a.projected[-1]), _ebitda(c, a)
    new = _moved(q, a, c, step)
    if new is None or not base[0]:
        return 0.0, ""
    y = a.projected[-1]
    dr, de = new[0] - base[0], (new[1] - base[1]) if None not in (new[1], base[1]) else None
    hit = abs(de) if de is not None else 0.25 * abs(dr)
    if q.targets[0][0] == "rev":                          # sales matter on their own: leverage and market share
        hit = max(hit, 0.25 * abs(dr))
    said = []
    if abs(dr) > 1e-9 and q.targets[0][0] == "rev":
        said.append(f"{y} revenue by {_dollars(dr, a.units)}")
    if de is not None and abs(de) > 1e-9:
        said.append(f"{y} EBITDA by {_dollars(de, a.units)}")
    return hit * times / base[0], f"{words} moves " + " and ".join(said) + "." if said else ""


def down_words(q, a, c) -> str:
    """What a downturn answer moves: a fall in one year, or a cost's extra share of revenue at the trough."""
    if q.targets[0][0] == "rev" and q.kind == Q.GROWTH:
        a2, c2, key = copy.deepcopy(a), copy.deepcopy(c), q.targets[0][1]
        i = next((i for s in a2.segments for i in s.inputs if i.key == key), None)
        if i is None:
            return ""
        y = a.projected[0]
        i.values[y] -= 0.05
        B.follow(a2, {key})
        B.compute(a2)
        dr, was, now = a.total[y] - a2.total[y], None, None
        if c2 is not None:
            CB.compute(c2, a2)
            was, now = c.total("Adjusted EBITDA").get(y), c2.total("Adjusted EBITDA").get(y)
        return (f"Every 5 points it falls takes {_dollars(dr, a.units)} off a year's revenue"
                + (f" and {_dollars(was - now, a.units)} off EBITDA" if None not in (was, now) and was > now else "") + ".")
    if q.targets[0][0] == "cost" and q.kind == Q.SHARE and not q.id.endswith("|flex"):
        s = next((s for s in a.segments if s.name == q.targets[0][1].split("|")[1]), None)
        r = s.revenue.get(a.actual[-1]) if s else None
        return f"One point is {_dollars(0.01 * r, a.units)} of EBITDA a year." if r else ""
    return ""


def model_words(q) -> str:
    """The same for the full model's questions, from the dollars each share is a share of."""
    key, per = q.id.split("|")[-1], (q.refs.get("per") or (0.0, ""))[0]
    if not per or q.case != Q.BASE:
        return ""
    if key == "debt_rate":
        return f"One point is {_dollars(0.01 * per, 'dollars')} of interest a year."
    if key == "capex":
        return f"One point of revenue is {_dollars(0.01 * per, 'dollars')} of cash a year."
    if key == "issuance":
        return f"5% a year is {_dollars(0.05 * per, 'dollars')} more or less debt every year."
    if key == "buybacks":
        return f"Every 10% of net income is {_dollars(0.1 * per, 'dollars')} of cash a year that doesn't pay down debt."
    return ""


def _size(q, a, c) -> float:
    """A cost line's size as a share of the company's revenue (1 when it can't be told)."""
    last = a.actual[-1]
    key = q.targets[0][1].split("|")
    rev = a.total.get(last)
    s = next((s for s in c.segments if s.name == key[1]), None) if c is not None and len(key) > 2 else None
    v = s.costs.get(key[2], {}).get(last) if s is not None else None
    return abs(v) / rev if v is not None and rev else 1.0


# ------------------------------------------------------------------------------------------------ the full model's lines

def _swing(q) -> float:
    """How far the line's past years moved cash, as a share of revenue (its highest year less its lowest)."""
    xs = [v for v in q.history.values() if isinstance(v, (int, float))]
    if len(xs) < 2:
        return 0.0
    if q.kind == Q.DAYS:
        return (max(xs) - min(xs)) / 365
    if q.kind == Q.SHARE:
        return max(xs) - min(xs)
    return 0.0                                            # a lease's growth rate moves its two lines together: no cash


def model_impact(q, b) -> float:
    """The same score for the full model's own questions."""
    key = q.id.split("|")[-1]
    per, h = (q.refs.get("per") or (0.0, ""))[0], getattr(b, "hist", {}) or {}
    cols = sorted(h.get("revenue", {}), key=lambda c: abs(h["revenue"][c]))
    rev = abs(h["revenue"][cols[-1]]) * 1000.0 if cols else 0.0
    share = per / rev if rev else 0.0
    if key in ("payout", "buybacks"):
        pays = any(q.history.values()) or bool(q.refs.get("app"))
        return share * 0.25 if pays else 0.0005
    if q.section == Q.INVEST and q.id.startswith("fit|"):     # the tax rate
        return 0.004
    if key == "dep_capex":
        return 0.0015
    if q.id == "model|down|buybacks":
        return 0.002
    return _swing(q)


def pick(qs: list, a, c=None, b=None, fit=None, events: list = None, keep: dict = None) -> list:
    """The questions to ask, in their order. keep: the answers given so far (a real answer is always shown)."""
    keep = {k for k, v in (keep or {}).items() if (v or {}).get("pick") not in (None, Q.DECIDE)}
    built = any(q.id.startswith("rev|") for q in qs)
    costs = any(q.id.startswith("cost|") for q in qs)
    revenue = (a.total.get(a.actual[-1]) or 0.0) * Q._unit_dollars(a.units)
    score, base = {}, {}
    for q in qs:
        where = q.targets[0][0] if q.targets else ""
        if q.section in (Q.EVENTS, Q.SMALL_LINES) or q.id.startswith(NEVER):
            continue
        if built and q.targets and q.targets[0] == ("model_rev", "total"):
            continue                                      # the segments' own questions are asked instead
        if costs and (q.id == "model|down|margin" or q.section == Q.MARGIN and _own_cost(q, fit)):
            continue
        q.matters = model_words(q) if where == "model" else down_words(q, a, c) if q.case == Q.DOWN else ""
        if q.id.startswith(ALWAYS):
            score[q.id] = 1.0
        elif where in ("rev", "cost"):
            if where == "cost" and _size(q, a, c) < Q.SMALL_SHARE:
                continue
            if q.case == Q.BASE:
                x, q.matters = build_impact(q, a, c)
                base[q.targets[0]] = x
                score[q.id] = x
            elif q.id.endswith("|deleverage"):
                name = q.targets[0][1].split("|")[1]
                s = next((s for s in a.segments if s.name == name), None)
                part = (s.revenue.get(a.actual[-1]) or 0.0) / (a.total.get(a.actual[-1]) or 1.0) if s else 0.0
                score[q.id] = 0.01 * part
            else:
                score[q.id] = 0.7 * base.get(q.targets[0], 0.0)
        elif q.section == Q.WORKING:
            x = _swing(q)
            if x >= WORKING_SWING:
                score[q.id] = x
                q.matters = f"Its past swings moved cash by up to {_dollars(x * revenue, 'dollars')} (on last year's revenue)."
        else:
            score[q.id] = model_impact(q, b)
    working = sorted((q for q in qs if q.section == Q.WORKING and q.id in score), key=lambda q: -score[q.id])
    for q in working[WORKING_MOST:]:
        score.pop(q.id)

    deals = event_questions(events, a.projected[0], revenue, len(a.segments), PER_TOPIC)
    chosen, topic = {q.id for q in deals}, {Q.EVENTS: len(deals)}
    by_score = sorted((q for q in qs if q.id in score), key=lambda q: -score[q.id])
    for q in by_score:
        x, n = score[q.id], len(chosen)
        if topic.get(q.section, 0) >= PER_TOPIC or n >= HIGH:
            continue
        if n >= LOW and x < SMALL or n >= GOAL and x < 3 * SMALL or x <= 0:
            continue
        chosen.add(q.id)
        topic[q.section] = topic.get(q.section, 0) + 1
    return [q for q in qs if q.id in chosen or q.id in keep]


def _own_cost(q, fit) -> bool:
    """A cost line of the income statement that the Cost Build already projects."""
    if fit is None or not q.id.startswith("fit|"):
        return False
    key = q.id.split("|")[2]
    i = next((i for i in fit.is_items if i.key == key), None)
    return i is not None and i.kind in ("cogs", "cost", "da")


def events_worth(events: list, a) -> list:
    """The events that get questions, the most important first."""
    revenue = (a.total.get(a.actual[-1]) or 0.0) * Q._unit_dollars(a.units)
    got = {id(q) for q in event_questions(events, a.projected[0], revenue, len(a.segments), PER_TOPIC)}
    return [e for e in events or [] if any(id(q) in got for q in e.questions)]
