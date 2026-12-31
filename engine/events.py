"""Milestone 12: recent events (deals, sales, restructurings, expansions, buyback plans) and their questions.

Found inside the app, no AI: sentences in the earnings call, investor presentation, 10-Q and the 8-Ks of the last 18
months that name an acquisition, a sale or spin-off, a restructuring or cost program, new capacity or a buyback
plan, each kept with its document, page and exact sentence. Each event then gets its own questions in Projection
building, and the answers change the projections:

- a sale: the business leaves the Revenue and Cost builds from the year it closes (a whole segment, or the revenue
  you give), the money comes in through the model's goodwill and intangibles schedule, and goes where you say
  (debt paid down, buybacks, or kept as cash);
- an acquisition: its revenue joins a segment from the year it closes, at the margin you give; the price is paid
  through the same schedule, with cash or new debt;
- a restructuring: yearly savings and one-time costs;
- new capacity: extra volume growth in the segment.

    find(docs, segments, units) -> [Event]
    attach_questions(events, a, b) -> the same events, each with .questions
    effects(events, qs, answers, years) -> Effects     what the answers do, by year
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import questionnaire as Q
from . import segments as S

KINDS = {
    "sale": ("A sale or spin-off", re.compile(
        r"\b(divest\w*|divestiture|sale of (?:our|the|its)\b|sell(?:ing)? (?:our|the|its)\b|spin[- ]?off|spin(?:ning)? off|"
        r"separation of|strategic alternatives|exit(?:ing)? (?:the|our) (?:\w+ ){0,3}(?:business|market|segment|operations)|agreed to sell|definitive agreement to sell|"
        r"carve[- ]out)", re.I)),
    "acquisition": ("An acquisition", re.compile(
        r"\b(acquir(?:e|ed|es|ing)\b|acquisition of|merger with|merge with|agreed to buy|to purchase (?:all|the)|"
        r"definitive agreement to acquire|tuck[- ]in|bolt[- ]on)", re.I)),
    "restructuring": ("A restructuring or cost program", re.compile(
        r"\b(restructur\w+|cost[- ]saving\w*|cost reduction\w*|savings (?:program|initiative|target)|headcount "
        r"reduction|workforce reduction|footprint (?:rationali|optimi)\w+|clos(?:e|ing|ure of) \d+ (?:terminals|"
        r"facilities|stores|plants|sites|locations)|network optimi\w+)", re.I)),
    "expansion": ("New capacity or expansion", re.compile(
        r"\b(new (?:terminals|service centers|plants|stores|facilities|capacity|doors|locations)|capacity "
        r"(?:addition|expansion)\w*|greenfield|expansion project|add(?:ed|ing)? \d+ (?:new )?(?:terminals|doors|"
        r"service centers|stores|plants|rigs|wells)|open(?:ed|ing)? \d+ (?:new )?(?:terminals|stores|service centers|"
        r"plants))", re.I)),
    "buyback": ("A buyback plan", re.compile(
        r"\b(repurchase (?:program|authorization|plan)|buyback (?:program|authorization)|authorized (?:the )?"
        r"(?:repurchase|buyback)|share repurchases? of up to)", re.I)),
}
BOILERPLATE = re.compile(r"\b(for example|generally|may include|such as|is defined|are defined|refers? to|non-gaap|"
                         r"forward-looking statements?|risk factors?|could adversely|there can be no assurance)\b", re.I)
FORWARD = re.compile(r"\b(expect\w*|plan\w*|will|announce\w*|agreement|agreed|signed|complet\w*|clos(?:e|ing|ed)|"
                     r"anticipat\w*|intend\w*|target\w*|pending|approved|authorized|launched|underway|on track)\b", re.I)
MONEY = re.compile(r"\$\s?(\d+(?:\.\d+)?)\s*(billion|bn|million|mm|m)\b", re.I)
YEAR = re.compile(r"\b(20\d\d)\b")
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“(])")
NAME = re.compile(r"(?:sale of|sell(?:ing)?|divest(?:ing|iture of)?|spin[- ]?off of|separation of|acquisition of|"
                  r"acquir(?:e|ed|ing)|merger with|exit(?:ing)?)\s+(?:our |the |its |a |an )?((?:[A-Z][\w&.'-]*\s?){1,5}"
                  r"(?:business|segment|unit|division|operations)?)")
MAX_SENTENCES = 3


@dataclass
class Event:
    id: str
    kind: str
    name: str                             # what it is about, e.g. "European Transportation"
    sentences: list                       # [(document, page, sentence)]
    amounts: list                         # dollars named in the sentences
    years: list                           # years named in the sentences
    segment: Optional[str] = None         # the Revenue build segment it is about, when one matches
    questions: list = field(default_factory=list)

    @property
    def title(self) -> str:
        return f"{KINDS[self.kind][0]}: {self.name}"

    def source(self) -> str:
        d, p, s = self.sentences[0]
        return f"{d}, p.{p}: \"{s}\""


def _sentences(text: str) -> list:
    return [s.strip() for s in SENTENCE.split(re.sub(r"\s+", " ", text or "")) if 20 <= len(s.strip()) <= 600]


def _dollars(s: str) -> list:
    out = []
    for n, u in MONEY.findall(s):
        out.append(float(n) * (1e9 if u.lower() in ("billion", "bn") else 1e6))
    return out


def _name(kind: str, s: str, segments: list) -> tuple:
    """(name, segment): a segment named in the sentence wins, else the capitalized words after the verb."""
    low = s.lower()
    for seg in sorted(segments or [], key=len, reverse=True):
        k = S._key(seg)
        words = [w for w in re.findall(r"[a-z]+", seg.lower()) if len(w) > 3]
        if seg.lower() in low or (words and all(w in low for w in words)):
            return seg, seg
    m = NAME.search(s)
    if m:
        nm = m.group(1).strip(" ,.")
        if nm and not re.match(r"(The|Our|We|This|That|These|It)$", nm):
            first = re.findall(r"[a-z]{4,}", nm.lower())[:1]
            for seg in segments or []:           # "European business" is the European Transportation segment
                if first and first[0][:5] in seg.lower():
                    return nm, seg
            return nm, None
    return {"sale": "a business", "acquisition": "a business", "restructuring": "cost program",
            "expansion": "capacity", "buyback": "share repurchases"}[kind], None


def find(docs: list, segments: list = None) -> list:
    """Events in the documents (earnings call, presentation, 10-Q, 8-Ks), newest documents first."""
    found = {}
    for d in docs or []:
        for p in getattr(d, "pages", []):
            for s in _sentences(p.text):
                for kind, (_, pat) in KINDS.items():
                    if not pat.search(s) or not FORWARD.search(s) or BOILERPLATE.search(s):
                        continue
                    if kind == "acquisition" and re.search(r"\bacquired (?:in|during) (?:19|20)\d\d\b|customer "
                                                           r"acquisition|acquisition cost", s, re.I):
                        continue
                    name, seg = _name(kind, s, segments)
                    key = f"{kind}|{S._key(name)}"
                    e = found.get(key)
                    if e is None:
                        e = found[key] = Event(key, kind, name, [], [], [], seg)
                    if len(e.sentences) < MAX_SENTENCES and all(s != x[2] for x in e.sentences):
                        e.sentences.append((d.name, p.number, s))
                    e.amounts += [x for x in _dollars(s) if x not in e.amounts]
                    e.years += [int(y) for y in YEAR.findall(s) if int(y) not in e.years]
    order = ("sale", "acquisition", "restructuring", "expansion", "buyback")
    return sorted(found.values(), key=lambda e: (order.index(e.kind), e.name))


def from_filings(filings: list) -> list:
    """Events from the list of 8-Ks alone (item 2.01 acquisition or sale, 2.05 restructuring), when their text was not
    read: one question set each, with the 8-K named as the source."""
    out = []
    for f in filings or []:
        items = [i.strip() for i in (getattr(f, "items", "") or "").split(",")]
        kind = "sale" if "2.01" in items else "restructuring" if "2.05" in items else None
        if kind is None:
            continue
        e = Event(f"{kind}|8k{f.acc}", kind, f"8-K filed {f.filed}", [(f"8-K filed {f.filed}", 1, f.label())], [],
                  [int(f.filed[:4])])
        if kind == "sale":
            e.name = f"8-K filed {f.filed} (acquisition or sale: check which)"
        out.append(e)
    return out


# ------------------------------------------------------------------------------------------------ questions

def _money_opts(e: Event, years: list, unit_dollars: float, what: str) -> list:
    out = []
    for d in sorted(set(e.amounts))[:4]:
        v = d / unit_dollars
        out.append(Q.Option(f"amt{int(d)}", f"${d / 1e6:,.0f}mm, the amount in the documents", {years[0]: round(v, 3)},
                            f"{what}: ${d / 1e6:,.0f}mm, the amount the documents give.", e.source()))
    return out


def _year_opts(e: Event, years: list, verb: str) -> list:
    out = [Q.Option(f"y{y}", f"{verb} in {y}" + (" (the year the documents name)" if y in e.years else ""),
                    {years[0]: y}, f"{verb} in {y}.") for y in years]
    out.append(Q.Option("never", "It doesn't happen", {years[0]: 0}, "It doesn't happen: left out of the "
                                                                     "projections."))
    return out


def attach_questions(events: list, a, b=None) -> list:
    """Each event's questions (Base case: they are decisions about what happens, used in both cases)."""
    ys = list(a.projected)
    units = Q._unit_dollars(a.units)
    seg_rev = {s.name: s.revenue for s in a.segments}
    last = a.actual[-1]
    for e in events:
        sec = Q.EVENTS
        pre = f"event|base|{e.id}"
        src = e.source()
        res = Q.RESEARCH["event"]
        lead = f"{e.title}. From {src}"
        qs = []
        if e.kind in ("sale", "acquisition"):
            verb = "Closes"
            when = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: left out until it closes (nothing changes)", {},
                             "Left out of the projections: it hasn't closed, so Credit Wizard doesn't assume it "
                             "does.")] + _year_opts(e, ys, verb)
            qs.append(Q.Question(f"{pre}|when", Q.BASE, sec, f"{lead}. Will it happen, and in which year?", res,
                                 Q.YEAR, ys, when, {}, [("event", f"{e.id}|when")], (ys[0], ys[-1])))
            # revenue that leaves or joins, a year
            opts = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: " + (f"all of {e.segment}" if e.segment and e.kind == "sale"
                                                                else "nothing until you give an amount"),
                             {ys[0]: -1.0} if e.segment and e.kind == "sale" else {},
                             (f"All of {e.segment}'s revenue leaves." if e.segment and e.kind == "sale" else
                              "No revenue change without an amount."))]
            if e.segment and e.segment in seg_rev:
                r = seg_rev[e.segment].get(last)
                if e.kind == "sale":
                    opts.append(Q.Option("all", f"All of {e.segment} ({r:,.0f} in {last})", {ys[0]: -1.0},
                                         f"All of {e.segment}'s revenue leaves."))
                    opts.append(Q.Option("half", f"Half of {e.segment}", {ys[0]: -0.5},
                                         f"Half of {e.segment}'s revenue leaves."))
            seg_names = list(seg_rev)
            qs.append(Q.Question(f"{pre}|revenue", Q.BASE, sec,
                                 f"{e.title}: how much revenue a year {'leaves' if e.kind == 'sale' else 'joins'} "
                                 f"({Q.short_unit(a.units)})? Write an amount in Other.", res, Q.MONEY, ys,
                                 opts, {}, [("event", f"{e.id}|revenue")], (0.0, None),
                                 {"app": 0.0}, a.units,
                                 note="An amount is a yearly revenue; a whole segment uses that segment's own "
                                      "projection."))
            if not (e.segment and e.kind == "sale"):
                seg_opts = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: {seg_names[0]}", {ys[0]: 0},
                                     f"Counted in {seg_names[0]}.")]
                seg_opts += [Q.Option(f"s{k}", n, {ys[0]: k}, f"Counted in {n}.") for k, n in enumerate(seg_names)]
                qs.append(Q.Question(f"{pre}|segment", Q.BASE, sec, f"{e.title}: which segment is it part of?", res,
                                     Q.CHOICE, ys, Q._dedupe(seg_opts), {}, [("event", f"{e.id}|segment")]))
            whole = bool(e.segment and e.kind == "sale")    # a whole segment leaves with its own margin
            margin = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: the segment's own margin", {}, "At the segment's own "
                                                                                          "EBITDA margin.")]
            for v in (0.05, 0.10, 0.15, 0.20, 0.25, 0.30):
                margin.append(Q.Option(f"m{v}", f"{Q.pct(v, 0)} EBITDA margin", {ys[0]: v},
                                       f"At a {Q.pct(v, 0)} EBITDA margin."))
            if not whole:
                qs.append(Q.Question(f"{pre}|margin", Q.BASE, sec, f"{e.title}: at what EBITDA margin?", res,
                                     Q.SHARE, ys, margin, {}, [("event", f"{e.id}|margin")], (-0.1, 0.6)))
            money = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: no " + ("money in" if e.kind == "sale" else "price")
                              + " without an amount", {}, "No amount given.")]
            money += _money_opts(e, ys, units, "Price" if e.kind == "acquisition" else "Money in")
            qs.append(Q.Question(f"{pre}|money", Q.BASE, sec,
                                 f"{e.title}: how much money {'comes in' if e.kind == 'sale' else 'does it cost'} "
                                 f"({Q.short_unit(a.units)})?", res, Q.MONEY, ys, money, {},
                                 [("event", f"{e.id}|money")], (0.0, None), {"app": 0.0}, a.units))
            if e.kind == "sale":
                use = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: pays down debt (what management usually says first)",
                                {ys[0]: 0}, "The money pays down debt."),
                       Q.Option("debt", "Pays down debt", {ys[0]: 0}, "The money pays down debt."),
                       Q.Option("buybacks", "Share buybacks", {ys[0]: 1}, "The money goes to share buybacks."),
                       Q.Option("half", "Half debt, half buybacks", {ys[0]: 2}, "Half pays down debt, half goes to "
                                                                                "buybacks."),
                       Q.Option("cash", "Kept as cash", {ys[0]: 3}, "The money is kept as cash.")]
                qs.append(Q.Question(f"{pre}|use", Q.BASE, sec, f"{e.title}: what happens to the money?", res,
                                     Q.CHOICE, ys, use, {}, [("event", f"{e.id}|use")]))
            else:
                pay = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: paid with cash on hand", {ys[0]: 0}, "Paid with cash."),
                       Q.Option("cash", "Cash on hand", {ys[0]: 0}, "Paid with cash."),
                       Q.Option("debt", "New debt", {ys[0]: 1}, "Paid with new debt."),
                       Q.Option("half", "Half cash, half new debt", {ys[0]: 2}, "Half cash, half new debt.")]
                qs.append(Q.Question(f"{pre}|pay", Q.BASE, sec, f"{e.title}: how is it paid for?", res, Q.CHOICE,
                                     ys, pay, {}, [("event", f"{e.id}|pay")]))
        elif e.kind == "restructuring":
            sav = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: no savings without an amount", {},
                            "No savings assumed without an amount.")] + _money_opts(e, ys, units, "Yearly savings")
            qs.append(Q.Question(f"{pre}|savings", Q.BASE, sec, f"{lead}. How much does it save a year once done "
                                                                 f"({Q.short_unit(a.units)})?", res, Q.MONEY, ys,
                                 sav, {}, [("event", f"{e.id}|savings")], (0.0, None), {"app": 0.0}, a.units))
            ramp = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: half in {ys[0]}, all from {ys[1]}", {ys[0]: 2},
                             "Half the savings in the first year, all of them after.")]
            ramp += [Q.Option(f"r{n}", f"Fully in place after {n} year{'s' if n > 1 else ''}", {ys[0]: n},
                              f"Savings build up evenly over {n} year(s).") for n in (1, 2, 3)]
            ramp.append(Q.Option("never", "The savings don't come through", {ys[0]: 0}, "No savings."))
            qs.append(Q.Question(f"{pre}|ramp", Q.BASE, sec, f"{e.title}: how fast do the savings come?", res,
                                 Q.COUNT, ys, ramp, {}, [("event", f"{e.id}|ramp")], (0, 5)))
            cost = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: left out (one-off costs are taken out of adjusted EBITDA)",
                             {}, "One-time costs left out of adjusted EBITDA.")] + \
                   _money_opts(e, ys, units, "One-time cost")
            qs.append(Q.Question(f"{pre}|cost", Q.BASE, sec, f"{e.title}: what does it cost once, in cash "
                                                             f"({Q.short_unit(a.units)})?", res, Q.MONEY, ys, cost, {},
                                 [("event", f"{e.id}|cost")], (0.0, None), {"app": 0.0}, a.units))
        elif e.kind == "expansion":
            seg_names = [s.name for s in a.segments]
            grow = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: already in the volume answers (no extra)", {},
                             "No extra growth: already in the segment's volume answers.")]
            for v in (0.005, 0.01, 0.02, 0.03):
                grow.append(Q.Option(f"g{v}", f"{Q.pct(v)} extra volume growth a year for 3 years", {ys[0]: v},
                                     f"{Q.pct(v)} extra volume growth a year for three years."))
            qs.append(Q.Question(f"{pre}|growth", Q.BASE, sec, f"{lead}. How much extra volume growth does it add?",
                                 res, Q.GROWTH, ys, grow, {}, [("event", f"{e.id}|growth")], (0.0, 0.10)))
            seg_opts = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: {e.segment or seg_names[0]}",
                                 {ys[0]: seg_names.index(e.segment) if e.segment in seg_names else 0},
                                 f"In {e.segment or seg_names[0]}.")]
            seg_opts += [Q.Option(f"s{k}", n, {ys[0]: k}, f"In {n}.") for k, n in enumerate(seg_names)]
            qs.append(Q.Question(f"{pre}|segment", Q.BASE, sec, f"{e.title}: which segment?", res, Q.CHOICE, ys,
                                 Q._dedupe(seg_opts), {}, [("event", f"{e.id}|segment")]))
        elif e.kind == "buyback":
            use = [Q.Option(Q.DECIDE, f"{Q.DECIDE_LABEL}: your answer to the buyback question decides", {},
                            "The buyback question decides.")]
            for d in sorted(set(e.amounts))[:2]:
                for n in (2, 3, 5):
                    use.append(Q.Option(f"a{int(d)}_{n}", f"All ${d / 1e6:,.0f}mm used over {n} years",
                                        {y: round(d / n / units, 3) if k < n else 0.0 for k, y in enumerate(ys)},
                                        f"The ${d / 1e6:,.0f}mm authorization used evenly over {n} years.", src))
            qs.append(Q.Question(f"{pre}|use", Q.BASE, sec, f"{lead}. How much of the plan is used each year "
                                                             f"({Q.short_unit(a.units)})?", res, Q.MONEY, ys,
                                 Q._dedupe(use), {}, [("event", f"{e.id}|buyback")], (0.0, None), {"app": 0.0},
                                 a.units))
        e.questions = qs
    return events


# ------------------------------------------------------------------------------------------------ what answers do

@dataclass
class Effects:
    scale: dict = field(default_factory=dict)       # {segment: (label, {year: share kept})}  a whole-segment sale
    adjust: dict = field(default_factory=dict)      # {segment: [(label, {year: revenue}, margin or None)]}
    volume: dict = field(default_factory=dict)      # {segment: {year: extra growth}}
    savings: dict = field(default_factory=dict)     # {year: yearly savings}, in the build's units
    deals: dict = field(default_factory=dict)       # {year: cash paid (+) or received (-)}, build units
    debt: dict = field(default_factory=dict)        # {year: debt added (+) or paid down (-)}, build units
    buybacks: dict = field(default_factory=dict)    # {year: extra buybacks}, build units
    plan: dict = field(default_factory=dict)        # {year: how much of an authorization is used}, build units: not on top of the usual ones
    notes: list = field(default_factory=list)


def _val(qs_by, answers, qid):
    q = qs_by.get(qid)
    if q is None:
        return None, None, None
    ans = answers.get(qid) or {}
    got = Q.resolve(q, ans)
    if got:
        v = next(iter(got[0].values()), None) if got[0] else None
        return v, ans.get("pick"), got[1]
    d = q.decide
    v = next(iter(d.values.values()), None) if d.values else None
    return v, Q.DECIDE, d.why


def effects(events: list, answers: dict, a) -> Effects:
    out = Effects()
    ys = list(a.projected)
    segs = [s.name for s in a.segments]
    for e in events:
        by = {q.id: q for q in e.questions}
        pre = f"event|base|{e.id}"
        if e.kind in ("sale", "acquisition"):
            when, pick, _ = _val(by, answers, f"{pre}|when")
            if pick in (None, Q.DECIDE) or not when:
                continue
            when = int(when)
            yrs = [y for y in ys if y >= when]
            rev, rpick, _ = _val(by, answers, f"{pre}|revenue")
            margin, _, _ = _val(by, answers, f"{pre}|margin")
            seg_k, _, _ = _val(by, answers, f"{pre}|segment")
            seg = e.segment if e.segment else (segs[int(seg_k)] if seg_k is not None and int(seg_k) < len(segs)
                                              else segs[0])
            label = f"{'Sold' if e.kind == 'sale' else 'Bought'}: {e.name}"
            if e.kind == "sale" and rev is not None and rev < 0:          # a share of the segment leaves
                keep = 1 + rev
                out.scale[seg] = (label, {y: keep for y in yrs})
            elif rev:
                sign = -1 if e.kind == "sale" else 1
                out.adjust.setdefault(seg, []).append((label, {y: sign * abs(rev) for y in yrs}, margin))
            money, _, _ = _val(by, answers, f"{pre}|money")
            if money:
                if e.kind == "sale":
                    out.deals[when] = out.deals.get(when, 0.0) - money
                    use, upick, _ = _val(by, answers, f"{pre}|use")
                    use = int(use or 0)
                    if use in (0, 2):
                        out.debt[when] = out.debt.get(when, 0.0) - money * (1.0 if use == 0 else 0.5)
                    if use in (1, 2):
                        out.buybacks[when] = out.buybacks.get(when, 0.0) + money * (1.0 if use == 1 else 0.5)
                else:
                    out.deals[when] = out.deals.get(when, 0.0) + money
                    pay, _, _ = _val(by, answers, f"{pre}|pay")
                    pay = int(pay or 0)
                    if pay in (1, 2):
                        out.debt[when] = out.debt.get(when, 0.0) + money * (1.0 if pay == 1 else 0.5)
            out.notes.append(f"{label}, from {when}.")
        elif e.kind == "restructuring":
            sav, _, _ = _val(by, answers, f"{pre}|savings")
            ramp, _, _ = _val(by, answers, f"{pre}|ramp")
            if not sav or ramp is None or int(ramp) == 0:
                continue
            n = int(ramp)
            for k, y in enumerate(ys):
                share = min(1.0, (k + 1) / n) if n != 2 or k > 0 else 0.5
                if n == 2:
                    share = 0.5 if k == 0 else 1.0
                out.savings[y] = out.savings.get(y, 0.0) + sav * share
            out.notes.append(f"{e.title}: {sav:,.0f} a year of savings once in place.")
        elif e.kind == "expansion":
            g, gpick, _ = _val(by, answers, f"{pre}|growth")
            if not g or gpick in (None, Q.DECIDE):
                continue
            seg_k, _, _ = _val(by, answers, f"{pre}|segment")
            seg = segs[int(seg_k)] if seg_k is not None and int(seg_k) < len(segs) else segs[0]
            for y in ys[:3]:
                out.volume.setdefault(seg, {})[y] = out.volume.get(seg, {}).get(y, 0.0) + g
        elif e.kind == "buyback":
            q = by.get(f"{pre}|use")
            got = Q.resolve(q, answers.get(f"{pre}|use")) if q else None
            if got:
                for y, v in got[0].items():
                    out.plan[int(y)] = out.plan.get(int(y), 0.0) + v
    return out


def apply_builds(a, c, eff: Effects) -> None:
    """The deals, extra volume and savings onto the Revenue build (a) and the Cost build (c), in place; downside
    copies made after this carry them."""
    from . import segment_build as B
    a.deals = {}
    for seg, (label, keep) in eff.scale.items():
        a.deals.setdefault(seg, []).append((label, {y: k - 1.0 for y, k in keep.items()}, None, True))
    for seg, lst in eff.adjust.items():
        for label, vals, m in lst:
            a.deals.setdefault(seg, []).append((label, vals, m))
    for seg, extra in eff.volume.items():
        s = next((x for x in a.segments if x.name == seg), None)
        if s is None:
            continue
        keys = [k for pc in s.plan.get("pieces", []) if pc["type"] == "vxp" for k in pc["vol_keys"][:1]] or \
               [i.key for i in s.inputs if i.mode == B.GROWTH][:1]
        for i in s.inputs:
            if i.key in keys:
                for y, g in extra.items():
                    if y in i.values:
                        i.values[y] += g
                        i.reasons[y] = i.reasons.get(y, i.why) + f" Plus {Q.pct(g)} from new capacity (Projection " \
                                                                  "building)."
    B.compute(a)
    if c is not None and eff.savings:
        target = next((s.name for s in c.segments if "corporate" in s.name.lower()), c.segments[0].name if c.segments
                      else None)
        if target:
            c.extra = {target: [("Savings from the cost program (Projection building)",
                                 {y: -v for y, v in eff.savings.items()})]}


def apply_model(b, eff: Effects, units: str) -> list:
    """The deals' cash, debt and buybacks onto the Full model export: cash paid or received through the goodwill and
    intangibles schedule (b.deals, $000s), debt through 'Debt issuance / (retirement) % of debt' and buybacks
    through 'Repurchases % of net income' in the year of the deal. A buyback plan is the program the usual buybacks are made under, so the
    model takes the larger of the two each year (b.buyback_plan)."""
    k = Q._unit_dollars(units) / 1000.0                    # build units -> $000s
    ys = [b.last_year + n for n in range(1, 6)]
    b.deals = {y: v * k for y, v in eff.deals.items() if y in ys}
    notes = []
    h = b.hist
    from engine.model_build import _cols
    cols = [x for x in _cols(b.years) if h.get("revenue", {}).get(x)]
    last = cols[-1] if cols else None
    debt = sum(h.get(x, {}).get(last, 0.0) for x in ("st_debt", "lt_debt", "revolver")) if last else 0.0
    ni = [h.get("pretax", {}).get(x, 0.0) + h.get("tax", {}).get(x, 0.0) for x in cols[-3:]]
    ni = [x for x in ni if x > 0]
    ni = sum(ni) / len(ni) if ni else 0.0
    A = b.assumptions
    if eff.debt and debt and "issuance" in A:
        vals = list(A["issuance"].values)
        for y, v in eff.debt.items():
            if y in ys:
                vals[ys.index(y)] = (vals[ys.index(y)] or 0.0) + v * k / debt
        A["issuance"].values = vals
        b.debt_deals = {ys.index(y): v * k for y, v in eff.debt.items() if y in ys}   # debt_path adds them again
        A["issuance"].why += ". Projection building: debt paid down or added for the deals you answered"
        A["issuance"].answered = True
        notes.append("Deals: debt changes in " + ", ".join(str(y) for y in sorted(eff.debt)))
    if eff.buybacks and ni and "buybacks" in A:
        vals = list(A["buybacks"].values)
        for y, v in eff.buybacks.items():
            if y in ys:
                vals[ys.index(y)] = (vals[ys.index(y)] or 0.0) - v * k / ni
        A["buybacks"].values = vals
        A["buybacks"].why += ". Projection building: extra buybacks from the deals you answered"
        A["buybacks"].answered = True
        notes.append("Extra buybacks in " + ", ".join(str(y) for y in sorted(eff.buybacks)))
    b.buyback_plan = {ys.index(y): v * k for y, v in eff.plan.items() if y in ys and v}
    if b.buyback_plan:
        notes.append("Buyback plan used in " + ", ".join(str(b.last_year + 1 + n) for n in sorted(b.buyback_plan)))
    return notes
