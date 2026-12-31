"""The four-number build of a large line of revenue: size x busy x price x lift (engine/playbooks.py says what they are for its industry).

    improve(history, analysis)      every large segment gets at least two volume lines and two price lines (segment_build.build)
    status(analysis)                {segment: (label of each of the four numbers)} for the badge

The numbers come from the 10-Ks and the research (Driver lines, engine/web_drivers.py). What nobody publishes is worked out from the
other three and the revenue, or a government series for the whole market stands in and is called an estimate. The four always give
the reported revenue: what they leave over is a line of its own, REST.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations
from typing import Optional

from . import playbooks, price_index, segments as S, segment_build as B

LARGE = 0.30                     # a segment (or line) of this share of the company needs two volume and two price lines
REST = "Mix and everything else"
MOST_REST = 0.10                 # numbers that leave more than this unexplained in a year do not describe the revenue
VOLUME_SLOTS, PRICE_SLOTS = ("size", "busy"), ("charge", "lift")
GATE_YEARS = 3                   # the newest changes that must hold
BUSY_YEARS = 3                   # how long "busy" takes to come back to its usual level


@dataclass
class Driver(S.Line):
    """One researched number. style: level (as printed: 21,428 trucks, 88 %), change (its growth in %), total (busy only: the whole
    volume, so it holds the size too), share (lift only: % of revenue that comes on top), off (lift only: % taken off the price),
    add (lift only: $ on top of the price, in the same unit)."""
    slot: str = ""
    style: str = "level"

    @property
    def label(self) -> str:
        return B.REPORTED if self.basis != "web" else B.FROM_WEB


@dataclass
class Four:
    parts: dict                  # {slot: (name, unit, {year: value}, label, source line or None)}
    volume: dict
    price: dict
    rest: dict                   # {year: index} or {} when the four leave nothing over
    whole: Optional[tuple] = None        # (name, unit, {year: value}, label, line): the volume as the company prints it
    paid: Optional[tuple] = None         # (name, unit, {year: value}, label, line): the price as the company prints it, when it is not a line of its own
    told: int = 0                # how many of the four come from the company
    used: list = field(default_factory=list)
    gap: float = 0.0             # the most the four leave unexplained in a year
    start: tuple = ()            # where the past price comes from when the volume is worked out from it (engine/cell_math.py)


def _hundred(vals: dict, now: int) -> dict:
    return {y: v / vals[now] * 100 for y, v in vals.items()} if vals.get(now) else {}


def _years(vals: dict, now: int) -> dict:
    """The unbroken run of years up to the newest one."""
    out, y = {}, now
    while vals.get(y) and vals[y] > 0:
        out[y] = vals[y]
        y -= 1
    return dict(sorted(out.items()))


def _series(d, now: int, charge: Optional[dict] = None) -> dict:
    """The driver as a number that multiplies: its level, its growth chained into an index, or the factor it puts on the price."""
    v = {y: x for y, x in d.values.items() if x is not None}
    if d.style == "change":
        out, y = {now: 100.0}, now
        while y in v and abs(v[y]) < 60:
            out[y - 1] = out[y] / (1 + v[y] / 100)
            y -= 1
        return dict(sorted(out.items())) if len(out) > 1 else {}
    if d.style in ("share", "off"):
        v = {y: 1 / (1 - x / 100) if d.style == "share" else 1 - x / 100 for y, x in v.items() if 0 <= x < 90}
    elif d.style == "add":
        v = {y: (charge[y] + x) / charge[y] for y, x in v.items() if charge and charge.get(y)}
    return _years(v, now)


def _times(*xs) -> dict:
    ys = set.intersection(*[set(x) for x in xs])
    out = {}
    for y in sorted(ys):
        out[y] = 1.0
        for x in xs:
            out[y] *= x[y]
    return out


def _over(a: dict, b: dict) -> dict:
    return {y: a[y] / b[y] for y in sorted(set(a) & set(b)) if b[y]}


def _steps(vals: dict) -> list:
    ys = sorted(vals)
    return [vals[b] / vals[a] - 1 for a, b in zip(ys, ys[1:]) if b == a + 1 and vals[a]]


def _low(text: str) -> str:
    return text if len(text) > 1 and text[1].isupper() else text[:1].lower() + text[1:]


def _twice(d: dict) -> bool:
    """Revenue for each truck already holds its miles: the three together count them twice."""
    if not {"size", "busy", "charge"} <= set(d) or d["busy"].style != "level":
        return False
    per = re.search(r"(?:revenue|sales|receipts|win)\b.*?\bper (?:average |available |operating )?([a-z]+)", d["charge"].item, re.I)
    what = (S._key(re.split(r"[(,]", d["size"].item)[0]).split() or [""])[-1]              # "Average tractors" -> tractors
    return bool(per) and per.group(1).lower().rstrip("s") == what.rstrip("s")


def _since_jump(vals: dict) -> dict:
    """The years since the last one no volume or price moves by (a pandemic): the ones before say nothing about the next."""
    ys = sorted(vals)
    for a, b in reversed(list(zip(ys, ys[1:]))):
        if not B._believable({a: vals[a], b: vals[b]}):
            return {y: v for y, v in vals.items() if y >= b}
    return vals


def solve(target: dict, now: int, got: dict, v0: Optional[tuple], p0: Optional[tuple], market, prices, inflation) -> Optional[Four]:
    """The four numbers for one line of revenue. got: {slot: Driver}; v0, p0: (name, unit, {year: value}, label, line) of a volume or an
    average price the 10-Ks already give; market, prices, inflation: the government series that stand in."""
    d, idx, mixed, asked = dict(got), f"{now} = 100", {}, None
    if _twice(d):
        return None
    charge = _series(d["charge"], now) if "charge" in d else p0[2] if p0 else None
    ser = {k: _series(x, now, charge) for k, x in d.items()}
    if any(len(x) < 2 for x in ser.values()):
        return None
    known = lambda k: (d[k].item, idx if d[k].style in ("change", "share", "off", "add") else d[k].unit, ser[k], d[k].label, d[k])   # noqa: E731
    worked = lambda name, vals: (name, idx, _hundred(vals, now), B.WORKED_OUT, None)                                  # noqa: E731
    guess = lambda name, vals, src=None: (name, idx, _hundred(vals, now), B.ESTIMATED, src)                          # noqa: E731
    out = {k: known(k) for k in d}
    total = "busy" in d and (d["busy"].style == "total" or d["busy"].style == "change")
    start = ()
    volume = None                                        # (values, whether it came from a reported number)
    if total:
        volume, whole = ser["busy"], known("busy")
    elif "size" in d and "busy" in d:
        volume, whole = _times(ser["size"], ser["busy"]), None
    elif v0:
        volume, whole = v0[2], v0
    elif "size" in d or "busy" in d:
        whole = None
    if volume is None:                                   # the price is what is known: the volume is the rest of the revenue
        base = _times(charge, ser["lift"]) if charge and "lift" in d else charge
        start = ("parts",)
        if base is None:
            if not prices:
                return None
            base = prices.values
            start = ("says", f"Estimated from US {prices.label}, FRED ({prices.url}).")
        volume = _over(target, base)
        whole = None
    volume = _since_jump(_years(volume, now))
    if len(volume) < 2:
        return None
    price = _over(target, volume)
    sz = d["size"].item if "size" in d else ""
    if "size" in d and ("busy" not in d or total):
        what = whole[0] if whole else "Volume"
        out["busy"] = worked(f"{what} for each of {_low(sz)}" if whole else f"How busy: volume against {_low(sz)}", _over(volume, ser["size"]))
        if whole and whole[4] is not None and whole[4] is d.get("busy"):
            out["busy"] = (out["busy"][0], out["busy"][1], out["busy"][2], whole[3], whole[4])
    elif "busy" in d and "size" not in d and not total:
        out["size"] = worked(f"Volume beyond {_low(d['busy'].item)}", _over(volume, ser["busy"]))
    elif "size" not in d:
        if not market:
            return None
        out["size"] = guess(f"US {market.label}", _years(market.values, now), market)
        vs, vals = f"{whole[0] if whole else 'Its volume'} against US {market.label}", _over(volume, market.values)
        out["busy"] = worked(vs, vals) if whole else guess(vs, vals)
    if charge and "lift" in d:
        rest = _over(price, _times(charge, ser["lift"]))
    elif charge and (whole or total or ("size" in d and "busy" in d)) and max(
            (abs(x) for x in _steps(_over(price, charge))), default=0) > 0.0005:
        rest = {}                                        # the average price moved by more than the price it reports: mix and extras
        out["lift"] = worked("Mix and extras on top of the price", _over(price, charge))
        mixed = _over(price, charge)
    elif charge:                                         # the price itself, split into the market's and its own
        if not prices:
            return None
        shown = (p0[0] if p0 and "charge" not in d else d["charge"].item)
        out["charge"] = guess(f"US {prices.label}", _years(prices.values, now), prices)
        out["lift"] = worked(f"{shown} against US {prices.label}", _over(charge, prices.values))
        asked = (shown, d["charge"].unit, d["charge"].style, d["charge"].label, d["charge"]) if "charge" in d else (*p0[:2], "level", *p0[3:])
        rest = _over(price, charge)
    elif "lift" in d:
        rest = {}
        out["charge"] = worked("Average price before " + _low(d["lift"].item), _over(price, ser["lift"]))
    else:
        rest = {}
        if not prices:
            return None
        known_volume = bool(whole or total or ("size" in d and "busy" in d))
        if known_volume or not inflation or inflation.sid == prices.sid:
            out["charge"] = guess(f"US {prices.label}", _years(prices.values, now), prices)
            out["lift"] = guess(f"Its price against US {prices.label}", _over(price, prices.values))
        else:
            out["charge"] = guess("US inflation", _years(inflation.values, now), inflation)
            out["lift"] = guess(f"US {prices.label} beyond inflation", _over(prices.values, inflation.values))
    if charge and "charge" not in out and p0:
        out["charge"] = p0
    if set(out) < set(playbooks.SLOTS):
        return None
    rest = _hundred(rest, now) if rest else {}
    gap = max((abs(x) for x in _steps(rest or mixed)[-GATE_YEARS:]), default=0.0)
    if max((abs(x) for x in _steps(rest)), default=0.0) < 0.0005:
        rest = {}
    # the four must hold in the newest two years, and nothing worked out may jump as no price or volume does
    if any(now not in x[2] or now - 1 not in x[2] for x in out.values()):
        return None
    if any(not B._believable({y: v for y, v in x[2].items() if y >= min(volume)}) for x in out.values()) or not B._believable(volume) or gap > MOST_REST:
        return None
    if any(max((abs(s) for s in _steps(x[2])), default=0) > 0.35 for k, x in out.items() if x[3] == B.WORKED_OUT):
        return None
    if whole and set(volume) - set(whole[2]):
        whole = None
    paid = (*asked[:2], {y: v for y, v in charge.items() if y in price}, *asked[3:]) if asked and asked[2] == "level" and now in charge else None
    told = set(d) | ({"busy"} if v0 and "busy" not in d and whole is v0 else set()) | ({"charge"} if p0 and "charge" not in d else set())
    return Four({k: out[k] for k in playbooks.SLOTS}, volume, price, rest, whole, paid, len(told), list(d.values()), gap, start)


def best(target, now, drivers: dict, v0, p0, market, prices, inflation) -> Optional[Four]:
    """The build that uses the most researched numbers and still describes the revenue; filings before the web."""
    names = list(drivers)
    for n in range(len(names), -1, -1):
        got = []
        for keep in combinations(names, n):
            f = solve(target, now, {k: drivers[k] for k in keep}, v0, p0, market, prices, inflation)
            if f:
                got.append((sum(drivers[k].label == B.REPORTED for k in keep), -f.gap, f))
        if got:
            return max(got, key=lambda t: t[:2])[2]
    return None


# ------------------------------------------------------------------------------------------------ the inputs

def _back(vals: dict, years: list) -> dict:
    """Growth that brings a level back to its usual one: no fleet gets busier for ever, and none stays empty."""
    now = max(vals)
    use = B.usual_years(vals)[-5:]
    aim = sum(vals[y] for y in use) / len(use)
    step = (aim / vals[now]) ** (1 / BUSY_YEARS) - 1
    return {y: step if n < BUSY_YEARS else 0.0 for n, y in enumerate(years)}


def _pick(h, seg: str, piece: str) -> dict:
    """{slot: Driver} of one line of revenue: the longest history, filings first."""
    out = {}
    for x in h.lines:
        if isinstance(x, Driver) and S._key(x.segment) == S._key(seg) and S._key(x.of) == S._key(piece):
            old = out.get(x.slot)
            rank = lambda o: (o.basis != "web", len(o.values))                    # noqa: E731
            if old is None or rank(x) > rank(old):
                out[x.slot] = x
    return out


def _said(pc: dict, key: str) -> Optional[tuple]:
    """A volume or price of the build that the company itself gives (not one worked out from the revenue or a price index)."""
    x = pc.get(key)
    label = dict(zip(("v", "p"), pc.get("labels") or (B.REPORTED, B.REPORTED))).get(key)
    if pc["type"] != "vxp" or x is None or not x.sources or label not in (B.REPORTED, B.FROM_WEB):
        return None
    return x.item, x.unit, dict(x.values), label, x


def _chained(pc: dict) -> dict:
    """The 10-K's own pair of volumes (shipments and weight per shipment) is already size and busy."""
    if pc["type"] != "vxp" or pc.get("basis") or pc.get("chain") is None:
        return {}
    return {slot: Driver(x.segment, x.item, "driver", x.unit, dict(x.values), dict(x.sources), slot=slot)
            for slot, x in (("size", pc["v"]), ("busy", pc["chain"]))}


def _inputs(h, seg: str, pc: dict, f: Four, years: list, single: bool) -> tuple:
    now, name = years[0] - 1, pc["name"]
    share = {} if single is None else {y: v for y, v in B.bought_growth(h, seg, name).share.items()}
    vt, _ = B._trend(f.volume, now, B.VOLUME_START, B.VOLUME_LONG_RUN, years, "a mature business's pace", share)
    pt, _ = B._trend(f.price, now, B.PRICE_START, B.PRICE_LONG_RUN, years, "about long-run inflation")
    out = []
    for slot in playbooks.SLOTS:
        item, unit, vals, label, src = f.parts[slot]
        real = f.parts["size"][3] != B.ESTIMATED if slot in VOLUME_SLOTS else f.parts["charge"][3] != B.ESTIMATED
        if slot == "size":
            g, why = B._trend(vals, now, B.VOLUME_START, B.VOLUME_LONG_RUN, years, "a mature business's pace", share if real else None)
        elif slot == "charge":
            g, why = B._trend(vals, now, B.PRICE_START, B.PRICE_LONG_RUN, years, "about long-run inflation")
        elif slot == "busy" and real:
            g = _back(vals, years)
            why = f"Comes back to its usual level by {years[min(BUSY_YEARS, len(years)) - 1]}, then holds: it cannot rise or fall for ever."
        elif slot == "lift" and real:
            g, why = {y: 0.0 for y in years}, f"Held at its {now} level: mix and surcharges come and go."
        else:                                            # beside a market series: the company's own trend is kept whole
            whole, lead = (vt, out[0][1]) if slot == "busy" else (pt, out[2][1])
            g = {y: (1 + whole[y]) / (1 + lead[y]) - 1 for y in years}
            why = f"The company's own {'volume' if slot == 'busy' else 'price'} trend, less the market's."
        out.append(((item, unit, vals, label, src), g, why, slot))
    ins = []
    for (item, unit, vals, label, src), g, why, slot in out:
        text = item if single else f"{name}: {_low(item)}"
        source = f"US {src.label}, FRED ({src.url})" if hasattr(src, "sid") else B._src(src)
        i = B.Input(f"{seg}|{text}", seg, text, unit, B.GROWTH, dict(vals), g, why, source, worked_out=label != B.REPORTED)
        i.slot, i.whole = slot, dict(f.volume if slot == "busy" else f.price if slot == "charge" else {})
        ins.append((i, label))
    return ins


def _memo(f: Four) -> list:
    """The lift as the company prints it (15.2% of revenue), under the factor made from it."""
    d = next((x for x in f.used if x.slot == "lift" and x.style in ("share", "off", "add")), None)
    if d is None:
        return []
    pct = d.style != "add"
    return [(d.item + {"share": ", % of revenue", "off": ", % off the price", "add": ""}[d.style], "%" if pct else d.unit,
             {y: v / 100 if pct else v for y, v in d.values.items()}, d)]


def piece(h, seg: str, pc: dict, years: list, single: bool) -> Optional[tuple]:
    """(inputs, piece) of one line of revenue as size x busy x price x lift, or None when it stays as it is."""
    now = years[0] - 1
    rev = pc.get("rev") or pc["line"]
    target = {y: v for y, v in (pc.get("target") or rev.values).items() if v and v > 0 and y <= now}
    if now not in target or now - 1 not in target or pc.get("sp") is not None:
        return None
    name = "" if pc["name"] == seg or rev.kind == "revenue" else pc["name"]
    v0, p0 = _said(pc, "v"), _said(pc, "p")
    f = best(target, now, {**_chained(pc), **_pick(h, seg, name)}, v0, p0, playbooks.market(h, seg, name), playbooks.prices(h, seg, name),
             price_index.general(h))
    if f is None:
        return None
    ins = _inputs(h, seg, pc, f, years, single)
    pre = "" if single else f"{pc['name']}: "
    lab = lambda t: t if single else pre + _low(t)                                # noqa: E731
    labels = [label for _, label in ins]
    n = f.told
    book = playbooks.book_for(h, seg, name)
    way = "" if book.key == "general" else f", the {book.name.lower() if not book.name.isupper() else book.name} way"
    how = f"four numbers{way}: how big it is, how busy it is, what it charges, and what lifts or lowers that price."
    w = f.whole                                          # the volume in the company's own units, when it gives one
    index = w is None or getattr(w[4], "style", "level") == "change"
    shown = f.parts["busy"][0] if w and w[4] is not None and f.parts["busy"][4] is w[4] else ""     # already a line of its own
    v = S.Line(seg, lab("Volume" if index or shown else w[0]), "measure", f"{now} = 100" if index or shown else w[1],
               _hundred(f.volume, now) if index or shown else dict(f.volume))
    p = (S.Line(seg, lab(f.paid[0]), "measure", f.paid[1], dict(f.paid[2])) if f.paid else
         S.Line(seg, lab("Average price"), "measure", f"{now} = 100", _hundred(_over(f.price, f.rest) if f.rest else f.price, now)))
    return [i for i, _ in ins], {"type": "vxp", "four": f, "name": pc["name"], "rev": rev, "v": v, "p": p, "chain": None, "target": target, "sp": None,
                                 "vol_keys": [i.key for i, _ in ins[:2]], "slots": {s: i.key for s, (i, _) in zip(playbooks.SLOTS, ins)},
                                 "labels4": labels, "labels": (_least(labels[:2]), _least(labels[2:])), "fkey": None, "skey": None,
                                 "how": how, "basis": B.WORKED_OUT if n else B.ESTIMATED, "memo": pc.get("memo") or [], "said": n,
                                 "given": [(k, x[0]) for k, x in (("busy", v0), ("charge", p0)) if x is not None], "rest_name": lab(REST)}


def _least(labels: list) -> str:
    return max(labels, key=(B.REPORTED, B.FROM_WEB, B.WORKED_OUT, B.ESTIMATED).index)


def _counts(s) -> tuple:
    """(volume lines, price lines) of a segment as it stands."""
    v = p = 0
    for pc in s.plan["pieces"]:
        if pc.get("four"):
            v, p = v + 2, p + 2
        elif pc["type"] == "vxp":
            v += 2 if pc["chain"] else 1
            p += 2 if pc.get("sp") is not None else 1
    return v, p


def improve(h, a) -> None:
    """Every line with researched numbers gets the four; a segment of 30% of the company that still has fewer than two volume and two
    price lines gets them on its largest line."""
    now = a.actual[-1]
    whole = next((x.values.get(now) for x in h.lines if x.segment == S.TOTAL and x.kind == "revenue"), None) or sum(
        (s.plan["rev"].values.get(now) or 0) for s in a.segments if s.plan.get("rev"))
    for s in a.segments:
        pcs = s.plan.get("pieces") or []
        rev = s.plan.get("rev")
        if not pcs or not rev or not rev.values.get(now) or not whole:
            continue
        big = rev.values[now] / whole >= LARGE
        size = lambda pc: (pc.get("rev") or pc["line"]).values.get(now) or 0      # noqa: E731
        order = sorted((pc for pc in pcs if pc["type"] in ("vxp", "growth") and not pc["name"].endswith(B.EVENTS) and not pc.get("one_price")
                        and not str(pc["name"]).startswith(f"{s.name} without")), key=lambda pc: -size(pc))
        if any(str(pc["name"]).startswith(f"{s.name} without") for pc in pcs):    # a business bought this year has lines of its own
            continue
        if _pick(h, s.name, "") and len(pcs) > 1 and not s.plan.get("own"):        # researched for the whole segment: better than a guess per piece
            if all(pc["type"] == "growth" or pc.get("basis") == B.ESTIMATED for pc in pcs):
                got = piece(h, s.name, {"type": "growth", "name": s.name, "line": rev, "key": ""}, a.projected, True)
                if got and got[1]["said"] >= 2:
                    s.inputs, s.plan["pieces"], s.method, s.how = got[0], [got[1]], "volume x price", got[1]["how"]
                    continue
        for pc in order:
            name = "" if pc["name"] == s.name else pc["name"]
            mine = bool(_pick(h, s.name, name))
            if not mine and not (big and min(_counts(s)) < 2):
                continue
            got = piece(h, s.name, pc, a.projected, len(pcs) == 1)
            if got is None or (mine and not got[1]["said"] and min(_counts(s)) >= 2):
                continue
            old = {pc.get("key"), pc.get("fkey"), pc.get("skey"), *(pc.get("vol_keys") or []),
                   *(f"{s.name}|{x.item}" for x in (pc.get("v"), pc.get("p")) if x is not None)}
            at = next((n for n, i in enumerate(s.inputs) if i.key in old), len(s.inputs))
            s.inputs = [i for i in s.inputs[:at] if i.key not in old] + got[0] + [i for i in s.inputs[at:] if i.key not in old]
            s.plan["pieces"][next(n for n, x in enumerate(s.plan["pieces"]) if x is pc)] = got[1]
            s.method = "volume x price"
            if len(pcs) == 1:
                s.how = got[1]["how"]
            elif s.plan.get("own"):
                names = [x["name"] for x in s.plan["pieces"] if x["type"] == "vxp"]
                s.how = f"The company's own lines of revenue, with {' and '.join(names)} from volume × price and the others at their own growth."


def rows(a, s, pc: dict, chained, how, single: bool) -> tuple:
    """The rows of one line: the four numbers, the volume and price they make, what is left over, and the revenue."""
    last, by, out = a.actual[-1], {i.key: i for i in s.inputs}, {}
    for (slot, key), label in zip(pc["slots"].items(), pc["labels4"]):
        i = by[key]
        out[slot] = B.Row(i.name, i.unit, chained(key), "input", key, i.source, f=how(key), basis=label, note=playbooks.QUESTION[slot])

    def product(line, pair, note, own):
        vals = dict(line.values)
        for y in a.projected:
            vals[y] = vals[y - 1] * (pair[0].values[y] / pair[0].values[y - 1]) * (pair[1].values[y] / pair[1].values[y - 1])
        key = f"{s.name}|{line.item}" if line is pc["v"] else ""                # the cost build follows this row
        return B.Row(line.item, line.unit, vals, "calc", key, f=("chain", pair), note=note, basis=own[0] if own else _least([r.basis for r in pair]), source=own[1] if own else "")
    f = pc["four"]                                       # the company's own volume or price, on its own row: its label and its page
    own_v = (f.whole[3], B._src(f.whole[4])) if f.whole and pc["v"].unit == f.whole[1] else None
    own_p = (f.paid[3], B._src(f.paid[4])) if f.paid else None
    v = product(pc["v"], [out["size"], out["busy"]], "how big × how busy", own_v)
    p = product(pc["p"], [out["charge"], out["lift"]], "price × what lifts or lowers it", own_p)
    p.math = f.start or None
    memo = [B.Row(name, unit, vals, "calc", source=B._src(src), note="as the company gives it", basis=src.label) for name, unit, vals, src in _memo(f)]
    parts, extra = [v, p], []
    if f.rest:
        vals = {**f.rest, **{y: 100.0 for y in a.projected}}
        extra = [B.Row(pc["rest_name"], f"{last} = 100", vals, "calc", note="what the four numbers leave over, held level", basis=B.WORKED_OUT, f=("input",))]
        parts = parts + extra
    rev = {y: pc["rev"].values[y] for y in a.actual if y in pc["rev"].values}
    rev[last] = pc["target"][last]
    for y in a.projected:
        rev[y] = rev[y - 1]
        for r in parts:
            rev[y] *= r.values[y] / r.values[y - 1]
    total = B.Row(f"{s.name} revenue" if single else f"{pc['name']} revenue", a.units, rev, "total" if single else "sub", source=B._src(pc["rev"]),
                  note="volume × price", f=("chain", parts))
    return [out["size"], out["busy"], v, out["charge"], out["lift"], *memo, p, *extra, total], rev


def status(a) -> dict:
    """{segment: [(line, [label of size, busy, charge, lift])]}"""
    return {s.name: got for s in a.segments if (got := [(pc["name"], pc["labels4"]) for pc in s.plan.get("pieces") or [] if pc.get("four")])}


def badge(a, seg: str) -> str:
    """"3 of 4 numbers from the company, 1 worked out" for each line with the four."""
    out = []
    for pc in next((s.plan.get("pieces") or [] for s in a.segments if s.name == seg), []):
        f = pc.get("four")
        if not f:
            continue
        market = min(4 - f.told, sum(1 for x in pc["labels4"] if x == B.ESTIMATED))
        web = sum(d.label == B.FROM_WEB for d in f.used) + ((f.whole or ("",) * 4)[3] == B.FROM_WEB and (f.whole[4] not in f.used))
        text = f"{f.told} of 4 numbers from the company" + (f" ({web} found on the web)" if web else "") + (
            f", {market} from US market data" if market else "") + (f", {4 - f.told - market} worked out" if 4 - f.told - market else "")
        out.append(text if pc["name"] == seg else f"{pc['name']}: {text}")
    return "; ".join(out)
