"""Milestone 12: the "Other" answer, read inside the app (no AI).

The user writes their view in their own words, e.g. "buybacks go above guidance by about $200mm a year",
"LTL price slows to inflation, about 3%, after 2027", "a lot more than history", "flat", "cut capex 30% in the
downturn". read() finds the numbers (%, points, bps, $, days, years), the reference they are measured from (guidance,
history, last year, the app's number, the base case, the worst year), the direction (more / less) and the size words
(slightly, a lot, double, half), and which years each part is about. It turns that into a number per projected year:

- a number written is used as written; if it is outside anything realistic for the company (the question's band),
  the reading says so and offers a realistic number on the same side (the band's edge) as a suggestion;
- a direction with no number lands inside the realistic band, further for stronger words.

    read(text, q) -> Reading     values {year: v}, how it was read (one line), warnings, a suggestion, ok
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import questionnaire as Q

SMALL, MEDIUM, LARGE = 0.15, 0.4, 0.8          # how far towards the band's edge a direction alone goes
SMALL_W = r"slightly|a bit|a little|a touch|modestly|marginally|somewhat|a tad"
LARGE_W = (r"a lot|much|significantly|sharply|substantially|aggressively|strongly|dramatically|considerably|"
           r"materially|meaningfully|well|far|massively|hugely")
UP_W = (r"increase|increases|increased|rise|rises|rising|grow|grows|growing|higher|more|above|over|accelerat\w*|"
        r"expand\w*|up|faster|stronger|bigger|larger|exceed\w*|beat|outpace\w*|ramp\w*|boost\w*|step up|raise\w*")
DOWN_W = (r"decrease|decreases|decreased|fall|falls|falling|decline\w*|drop\w*|lower|less|below|under|slow\w*|cut|cuts|"
          r"shrink\w*|reduc\w*|weaker|smaller|down|miss\w*|contract\w*|trim\w*|soften\w*|worse|deteriorat\w*")
PAID_W = r"\b(pay\w*\s+(it\s+|debt\s+|its\s+debt\s+)?(down|off)|paydown\w*|repa(y|id)\w*|retir\w+|de-?lever\w*)\b"
LOST = "model|down|margin"
ZERO_W = (r"\b(zero|none|nothing|stop|stops|stopped|halt\w*|suspend\w*|eliminat\w*|no more|cease\w*|"
          r"no (buybacks?|dividends?|repurchases?|capex|growth))\b")
FLAT_W = r"\b(flat|unchanged|the same|same as|steady|stable|hold|holds|held|maintain\w*|keep|keeps|in line)\b"
REFS = (("guidance", r"guidance|guided|management'?s? (target|plan|outlook|view|number)|management|guide|target|"
                     r"outlook|the company'?s? (plan|target)"),
        ("worst", r"worst year|worst|trough|2008|great recession|financial crisis|2009|2020|covid|pandemic"),
        ("base", r"base case|base-case|the base"),
        ("last", r"last year|current|currently|today|this year|recent year|latest|ltm|run[- ]rate|now"),
        ("history", r"history|historical|historically|past|average|avg|typical|norm|normal|long[- ]run|long[- ]term"),
        ("app", r"credit wizard|the app|app'?s|your (number|projection)|default"))
INFLATION = 0.03                                   # "inflation" as a growth rate when the text names it
NUM = r"[-+−–]?\$?\d[\d,]*(?:\.\d+)?"
MONEY_UNITS = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "mn": 1e6, "mil": 1e6, "million": 1e6,
               "millions": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9, "billions": 1e9}


@dataclass
class Reading:
    values: dict = field(default_factory=dict)     # {year: value in the question's kind}
    how: str = ""                                  # how the text was read, in one line
    warnings: list = field(default_factory=list)
    suggestion: dict = field(default_factory=dict)  # a realistic alternative when the number written is far out
    suggestion_how: str = ""
    ok: bool = False
    pick: str = ""                                 # for a choice question: the option it matches


# ------------------------------------------------------------------------------------------------ numbers

@dataclass
class _Num:
    value: float          # as written (5 for "5%", 200 for "$200mm" -> see dollars)
    unit: str             # "%", "pts", "bps", "$", "days", "x", "years", "year", ""
    dollars: Optional[float] = None
    text: str = ""
    relative_pct: bool = False      # "10% more than" (a share of the reference, not points)


def _clean(text: str) -> str:
    t = text.lower().replace("−", "-").replace("–", "-").replace("—", "-").replace("’", "'")
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    return t


def numbers(text: str) -> list:
    """Every number in the text with its unit."""
    t = _clean(text)
    out = []
    pat = re.compile(r"(?P<neg>-)?(?P<dollar>\$)?\s?(?P<n>\d+(?:\.\d+)?)\s*(?P<u>%|percent(?:age points?)?|pct|"
                     r"points?|pts?|ppts?|bps|basis points?|days?|x\b|times\b|years?\b|k\b|thousand\b|mm\b|mn\b|m\b|"
                     r"mil\b|millions?\b|bn\b|b\b|billions?\b)?")
    for m in pat.finditer(t):
        n = float(m.group("n"))
        u = (m.group("u") or "").strip()
        raw = m.group(0)
        if m.group("neg") and not re.search(r"\w-$", t[:m.start() + 1]):
            n = -n
        after = t[m.end():m.end() + 14]
        if u.startswith("percentage point") or u in ("ppt", "ppts") or u.startswith("point") or u in ("pt", "pts"):
            unit = "pts"
        elif u in ("%", "pct") or u.startswith("percent"):
            unit = "%"
        elif u.startswith("basis") or u == "bps":
            unit = "bps"
        elif u.startswith("day"):
            unit = "days"
        elif u in ("x", "times"):
            unit = "x"
        elif u.startswith("year"):
            unit = "years"
        elif u in MONEY_UNITS:
            unit = "$"
        elif m.group("dollar"):
            unit = "$"
        elif 1990 <= n <= 2100 and float(n).is_integer():
            unit = "year"
        else:
            unit = ""
        dollars = None
        if unit == "$":
            dollars = n * MONEY_UNITS.get(u, 1.0)
            if u not in MONEY_UNITS:                 # "$200" alone: millions if a big business would say so
                dollars = n * 1e6 if n < 100000 else n
        rel = unit == "%" and bool(re.match(r"\s*(more|less|higher|lower|above|below|bigger|smaller)\b", after))
        out.append(_Num(n, unit, dollars, raw.strip(), rel))
    return out


# ------------------------------------------------------------------------------------------------ years

TIME = re.compile(r"\b(20\d\d|later|after|afterwards?|thereafter|beyond|from|until|through|thru|starting|beginning|"
                  r"onwards?|next|first|last|final|near[- ]term|short[- ]term|long[- ]term|out[- ]years?)\b")


def _clauses(t: str) -> list:
    """Parts of the text that may be about different years. A part split off at a comma that names no time is kept
    with the part before it ("more than guidance, about $200mm" is one view)."""
    bits = re.split(r"(;|\band then\b|\bthen\b|\bafter that\b|\bthereafter\b|\bfollowed by\b|\bbut\b|,)", t)
    out, glue = [], None
    for b in bits:
        if b is None:
            continue
        if re.fullmatch(r";|\band then\b|\bthen\b|\bafter that\b|\bthereafter\b|\bfollowed by\b|\bbut\b|,", b.strip()):
            glue = b.strip()
            if glue in ("after that", "thereafter"):
                glue = "after"
            continue
        p = b.strip(" ,.")
        if not p:
            continue
        if out and glue == "," and not TIME.search(p):
            out[-1] += ", " + p
        elif out and glue == "after":
            out.append("after " + p)
        else:
            out.append(p)
        glue = None
    return out


def _years_of(clause: str, years: list, prev_last: Optional[int]) -> Optional[list]:
    """The projected years one part is about, or None when it names none."""
    ys = [int(y) for y in re.findall(r"\b(?:fy)?(20\d\d)\b", clause)]
    if re.search(r"\b(20\d\d)\s*(?:-|to|through|thru|until)\s*(20\d\d)\b", clause):
        a, b = map(int, re.search(r"\b(20\d\d)\s*(?:-|to|through|thru|until)\s*(20\d\d)\b", clause).groups())
        return [y for y in years if a <= y <= b]
    if ys:
        y = ys[0]
        if re.search(r"\b(after|beyond|post)\s+(?:fy)?" + str(y), clause):
            return [x for x in years if x > y]
        if re.search(r"\b(from|starting|beginning|since|onwards?|on)\b", clause) or \
                re.search(str(y) + r"\s*(and beyond|onwards?|on)\b", clause):
            return [x for x in years if x >= y]
        if re.search(r"\b(until|through|thru|till|up to|before)\s+(?:fy)?" + str(y), clause):
            return [x for x in years if x <= y] if "before" not in clause else [x for x in years if x < y]
        if re.search(r"\bby\s+(?:fy)?" + str(y), clause):
            return [x for x in years if x <= y]
        return [x for x in years if x == y] or None
    m = re.search(r"\b(first|next|last|final)\s+(\d|one|two|three|four|five)\s+years?\b", clause)
    if m:
        n = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}.get(m.group(2)) or int(m.group(2))
        return years[:n] if m.group(1) in ("first", "next") else years[-n:]
    if re.search(r"\b(first|next) year\b|\bnear[- ]term\b|\bshort[- ]term\b|\bnext year\b", clause):
        return years[:1]
    if re.search(r"\b(later|out)[- ]years?\b|\blong[- ]term\b", clause) and not re.search(r"long[- ]term (average|"
                                                                                         r"growth rate)", clause):
        return years[2:] or years
    if re.search(r"\b(after|afterwards?|later|beyond|thereafter)\b", clause):
        if prev_last is not None and prev_last < years[-1]:
            return [x for x in years if x > prev_last]
        return years[2:] or years[-1:]
    return None


# ------------------------------------------------------------------------------------------------ references

def _ref_value(name: str, q, year: int) -> Optional[float]:
    if name == "app" and q.decide.values and year in q.decide.values:
        return q.decide.values[year]          # Credit Wizard's own number, year by year
    r = q.refs.get(name)
    if isinstance(r, dict):
        if name.startswith("guidance"):
            return r.get(year)                # a year the guidance doesn't cover: Credit Wizard's own number
        return r.get(year, next(iter(r.values()), None))
    if r is not None:
        return r
    if name == "app":
        v = q.decide.values
        if v:
            return v.get(year, next(iter(v.values())))
    return None


def _which_ref(clause: str, up: bool, down: bool) -> Optional[str]:
    for name, pat in REFS:
        if re.search(r"\b(" + pat + r")\b", clause):
            if name == "guidance":
                if up and re.search(r"\b(high end|top end|upper end|above|beat|exceed)", clause):
                    return "guidance_high"
                if down and re.search(r"\b(low end|bottom end|lower end|below|miss)", clause):
                    return "guidance_low"
                if re.search(r"\b(high end|top end|upper end)\b", clause):
                    return "guidance_high"
                if re.search(r"\b(low end|bottom end|lower end)\b", clause):
                    return "guidance_low"
            return name
    return None


def _ref(q, clause, up, down, year) -> tuple:
    """(reference value, its name) for one part of the text: the reference it names, else the app's own number."""
    name = _which_ref(clause, up, down)
    for n in ([name] if name else []) + (["guidance"] if name in ("guidance_high", "guidance_low") else []):
        v = _ref_value(n, q, year)
        if v is not None:
            return v, n
    v = _ref_value("app", q, year)
    if not name:
        return v, "app"
    return v, ("app_unguided" if name.startswith("guidance") and q.refs.get(name) else "app_missing")


REF_WORDS = {"prev": "your number before it", "guidance": "management's guidance", "guidance_high": "the high end of management's guidance",
             "guidance_low": "the low end of management's guidance", "history": "the company's history",
             "last": "last year", "app": "Credit Wizard's number",
             "app_unguided": "Credit Wizard's number (management's guidance doesn't reach this year)",
             "app_missing": "Credit Wizard's number (the documents give no such number for this line)", "base": "the base case",
             "worst": "its worst year"}


# ------------------------------------------------------------------------------------------------ one part

def _size(clause: str) -> float:
    if re.search(r"\b(" + SMALL_W + r")\b", clause):
        return SMALL
    if re.search(r"\b(" + LARGE_W + r")\b", clause):
        return LARGE
    return MEDIUM


def _dir(clause: str, q) -> tuple:
    up = bool(re.search(r"\b(" + UP_W + r")\b", clause))
    down = bool(re.search(r"\b(" + DOWN_W + r")\b", clause))
    if q.id.endswith("|issuance"):                    # total debt: paying it down is a fall
        paid = bool(re.search(PAID_W, clause))
        down, up = down or paid, up or bool(re.search(r"\b(adds?|adding|borrow\w*|levers? up)\b", clause)) and not paid
    if q.id == LOST:                                  # points of margin lost: "falls a lot", "worse" are a bigger number
        if re.search(r"\b(fall\w*|drop\w*|declin\w*|worse\w*|deteriorat\w*|contract\w*|shrink\w*|los\w+)\b", clause) \
                and not re.search(r"\b(less|smaller|lower)\b", clause):
            return True, False
    if re.search(r"\bimprov\w*|\bbetter\b", clause):
        # a better cost share or days payable is lower for costs / receivables, higher for the rest
        if q.id.startswith("cost|") and q.kind == Q.SHARE or re.search(r"\|dso$|\|dio$", q.id):
            down = True
        else:
            up = True
    if up and down:                                   # "less than guidance" vs "cut ... more": the last word wins
        last_up = max((m.start() for m in re.finditer(r"\b(" + UP_W + r")\b", clause)), default=-1)
        last_dn = max((m.start() for m in re.finditer(r"\b(" + DOWN_W + r")\b", clause)), default=-1)
        rel = re.search(r"\b(more|less|higher|lower|above|below) than\b", clause)
        if rel:
            up, down = rel.group(1) in ("more", "higher", "above"), rel.group(1) in ("less", "lower", "below")
        else:
            up, down = last_up > last_dn, last_dn > last_up
    return up, down


def _to_kind(n: _Num, q, ref: Optional[float]) -> Optional[tuple]:
    """(value, is it a change from the reference?) for one number, in the question's kind."""
    k = q.kind
    per = q.refs.get("per")
    if n.unit == "$":
        if k == Q.MONEY:
            return n.dollars / Q._unit_dollars(q.unit or "millions"), None
        if per and k in (Q.SHARE, Q.GROWTH) and per[0]:
            return n.dollars / per[0], None
        return None
    if k in (Q.GROWTH, Q.SHARE):
        if n.unit in ("%", ""):
            if n.unit == "" and abs(n.value) >= 1 and k == Q.SHARE and abs(n.value) > 100:
                return None
            v = n.value / 100 if (n.unit == "%" or abs(n.value) >= 1) else n.value
            return v, ("rel" if n.relative_pct else None)
        if n.unit == "pts":
            return n.value / 100, "pts"
        if n.unit == "bps":
            return n.value / 10000, "pts"
        if n.unit == "x" and ref is not None:
            return ref * n.value, None
        return None
    if k == Q.DAYS:
        if n.unit in ("days", ""):
            return n.value, None
        if n.unit == "%" and n.relative_pct:
            return n.value / 100, "rel"
        return None
    if k == Q.MONEY:
        if n.unit == "":                              # "500" on a line held in $000s means $500mm, as it is shown
            return (n.value * 1000 if "thousand" in (q.unit or "") and abs(n.value) < 100000 else n.value), None
        if n.unit == "%":
            return n.value / 100, "rel"
        return None
    if k == Q.SCALE:
        if n.unit == "%":
            return n.value / 100, "scalepct"
        if n.unit in ("x", ""):
            return n.value, None
        return None
    if k == Q.YEAR:
        return (n.value, None) if n.unit == "year" else None
    if k == Q.COUNT:
        return (n.value, None) if n.unit in ("years", "") and n.value < 20 else None
    return None


def _band(q, year) -> tuple:
    lo, hi = q.band
    return lo, hi


def _one(clause: str, q, year: int, prev: Optional[float] = None) -> tuple:
    """(value, words for how it was read, warning or "", suggestion or None) for one year from one part of the text."""
    up, down = _dir(clause, q)
    ref, rname = _ref(q, clause, up, down, year)
    if prev is not None and rname.startswith("app") and not re.search(r"\b(" + REFS[-1][1] + r")\b", clause):
        ref, rname = prev, "prev"                     # "then a bit lower": lower than the number just before
    rwords = REF_WORDS.get(rname, rname)
    nums = [n for n in numbers(clause) if n.unit not in ("year",)]
    by = bool(re.search(r"\bby\s+(about|around|roughly|approximately|~)?\s*[-+$]?(?!20\d\d\b)\d", clause))
    if re.search(r"\bto\s+(about|around|roughly|~)?\s*[-+$]?\d", clause) and not re.search(r"\bby\s+(about|around|"
                                                                                       r"roughly|~)?\s*[-+$]?(?!20\d\d\b)\d", clause):
        by = False
    if q.kind == Q.GROWTH and rname in ("app", "prev") and not re.search(r"\b(than|points?|pts|bps|percentage)\b", clause):
        by = False                                    # "grows by 3%", "drops by 8%": the growth itself
    lo, hi = _band(q, year)
    # special words first
    if q.kind == Q.SCALE and re.search(r"\b(halve\w*|in half|by half|half)\b", clause) and not nums:
        return 0.5, "half", "", None
    if re.search(ZERO_W, clause) and not nums:
        return 0.0, "zero", "", None
    if re.search(r"\binflation\b", clause) and q.kind == Q.GROWTH and not nums:
        v = INFLATION + (0.01 if up and not down and re.search(r"\b(above|plus|over)\b", clause) else
                         -0.01 if down and re.search(r"\b(below|minus|under)\b", clause) else 0.0)
        return v, f"inflation ({Q.pct(INFLATION)})" + ("" if v == INFLATION else f", so {Q.pct(v)}"), "", None
    if re.search(r"\binflation\b", clause) and not nums and q.kind == Q.MONEY:
        start = _ref_value("last", q, year) if rname == "app" else ref
        first = min(q.years) if q.years else year
        if start is not None:                       # "grows with inflation": last year's amount, up 3% a year
            v = start * (1 + INFLATION) ** (year - first + 1)
            return v, (f"up with inflation ({Q.pct(INFLATION)} a year) from {REF_WORDS['last'] if rname == 'app' else rwords}"
                       f" ({Q.show(q.kind, start, q.unit)})"), "", None
    if re.search(r"\binflation\b", clause) and not nums and q.kind in (Q.SHARE, Q.DAYS, Q.COUNT, Q.SCALE):
        return None, ("inflation is a growth rate, so it doesn't fit this question: write a number or a direction "
                      "(e.g. \"a little more than last year\")"), "", None
    m = re.search(r"\b(double|doubles|doubled|twice|triple|triples|tripled|halve|halves|halved|half)\b", clause)
    if m and ref is not None and not (nums and by):
        k = 3.0 if m.group(1).startswith("tripl") else 0.5 if m.group(1).startswith("hal") else 2.0
        if q.kind == Q.GROWTH and rname == "worst":
            return ref * k, f"{m.group(1)} {rwords} ({Q.show(q.kind, ref, q.unit)})", "", None
        return ref * k, f"{m.group(1)} {rwords} ({Q.show(q.kind, ref, q.unit)})", "", None
    if nums:
        n = nums[0]
        if len(nums) > 1:                             # "more than guidance, about 3%": the number said plainly wins
            plain = [x for x in nums if re.search(r"(about|around|roughly|approximately|~|say)\s*[-+$]?" +
                                                  re.escape(x.text.lstrip("-+$").split()[0][:6]), clause)]
            n = plain[0] if plain else n
        got = _to_kind(n, q, ref)
        if got is None:
            return None, f"couldn't use \"{n.text}\" for this question", "", None
        v, how = got
        if q.kind == Q.GROWTH and how == "rel" and rname in ("app", "prev"):
            how = None
        than = bool(re.search(r"\b(more|less|higher|lower|above|below|over|under)\s+than\b|\bon top of\b", clause))
        change = by or how in ("pts", "rel", "scalepct") and (up or down) or (
            q.kind in (Q.MONEY, Q.DAYS) and how is None and n.unit in ("$", "", "days") and than and (up or down)) or (
            n.unit == "$" and q.kind != Q.MONEY and (up or down)) or (n.unit == "$" and q.kind == Q.MONEY and by)
        if (q.id.endswith("|issuance") or q.id == LOST) and not re.search(r"\bthan\b", clause):
            change = False                            # "pays down 5%", "loses 3 points": the answer itself
            if q.id == LOST:
                v = abs(v)
            elif down and not up:
                v = -abs(v)
        if q.kind == Q.SCALE and how == "scalepct":
            v = (1 - v) if down else (1 + v) if up else v
            return v, f"{n.text} ({'cut' if down else 'more' if up else 'of the base case'})", "", None
        if change and ref is not None:
            sign = -1 if down and not up else 1
            if how == "rel":
                val = ref + sign * abs(ref) * v
                words = f"{n.text} {'below' if sign < 0 else 'above'} {rwords} ({Q.show(q.kind, ref, q.unit)})"
            else:
                val = ref + sign * abs(v)
                amt = (f"{abs(v) * 100:.1f} points" if how == "pts" or (q.kind in (Q.GROWTH, Q.SHARE) and n.unit != "$")
                       else Q.show(q.kind, abs(v), q.unit))
                words = (f"{amt} "
                         f"{'below' if sign < 0 else 'above'} {rwords} ({Q.show(q.kind, ref, q.unit)})")
                if n.unit == "$" and q.kind != Q.MONEY and q.refs.get("per"):
                    words = (f"{n.text} {'less' if sign < 0 else 'more'} than {rwords}: {n.text} is "
                             f"{Q.pct(abs(v))} of {q.refs['per'][1]}, so {Q.show(q.kind, val, q.unit)}")
        else:
            val = v
            if q.kind == Q.GROWTH and down and not up and val > 0 and not re.search(r"\bto\b", clause):
                val = -val                     # "falls 5%" is a 5% fall
            words = f"{n.text}" + ("" if val == v else " fall") + (f" (= {Q.show(q.kind, v, q.unit)} of {q.refs['per'][1]})"
                                   if n.unit == "$" and q.kind != Q.MONEY and q.refs.get("per") else "")
        warn, sug = "", None
        if lo is not None and val < lo or hi is not None and val > hi:
            edge = hi if hi is not None and val > hi else lo
            warn = (f"{Q.show(q.kind, val, q.unit)} is outside what looks realistic for this company "
                    f"({Q.show(q.kind, lo, q.unit) if lo is not None else '…'} to "
                    f"{Q.show(q.kind, hi, q.unit) if hi is not None else '…'}).")
            sug = edge
        return val, words, warn, sug
    if re.search(FLAT_W, clause) and not (up or down):
        if q.kind == Q.GROWTH and not re.search(r"\b(as|with|to)\b", clause) and rname in ("app",) \
                and re.search(r"\bflat\b", clause):
            return 0.0, "flat (0% growth)", "", None
        if rname == "app" and (q.id.endswith("|issuance") or q.id == LOST):
            return 0.0, "no change (0%)", "", None  # flat debt is no change in it, not last year's paydown again
        if rname == "app" and q.kind in (Q.SHARE, Q.DAYS, Q.MONEY) \
                and not re.search(r"\b(" + REFS[-1][1] + r")\b", clause):
            last = _ref_value("last", q, year)       # "flat", "unchanged": last year's level, held
            if last is not None:
                return last, f"held at {REF_WORDS['last']} ({Q.show(q.kind, last, q.unit)})", "", None
        if ref is not None:
            return ref, f"the same as {rwords} ({Q.show(q.kind, ref, q.unit)})", "", None
    if (up or down) and ref is not None:
        size = _size(clause)
        edge = hi if up and not down else lo
        if edge is None or (up and edge <= ref) or (down and edge >= ref):
            span = {Q.GROWTH: 0.04, Q.SHARE: max(0.02, abs(ref) * 0.5), Q.DAYS: 10.0, Q.MONEY: abs(ref) * 0.5 or 1.0,
                    Q.SCALE: 0.5}.get(q.kind, abs(ref) * 0.5 or 0.01)
            edge = ref + span if up and not down else ref - span
        val = ref + (edge - ref) * size
        words = (f"{'more' if up and not down else 'less'} than {rwords} ({Q.show(q.kind, ref, q.unit)}), "
                 f"{ {SMALL: 'a little', MEDIUM: 'a fair amount', LARGE: 'a lot'}[size] }: "
                 f"{int(size * 100)}% of the way to the edge of what looks realistic "
                 f"({Q.show(q.kind, edge, q.unit)})")
        return val, words, "", None
    if rname != "app" and ref is not None and not (up or down):
        return ref, f"{rwords} ({Q.show(q.kind, ref, q.unit)})", "", None
    return None, "", "", None


# ------------------------------------------------------------------------------------------------ choices

CHOICE_WORDS = {
    "catch1": r"quick|fast|v[- ]shaped|sharp rebound|snap back|bounce back|rebounds? quickly|within (a|one|1) year",
    "catch2": r"(two|2) years|steady recovery|gradual(ly)? back|catch(es)? up",
    "slow": r"slow|u[- ]shaped|sluggish|drawn[- ]out|takes? (a while|time|long)",
    "decide": r"l[- ]shaped|never|permanent|doesn'?t (fully )?recover|stays? (lower|below)|base[- ]case growth",
    "none": r"\bno\b|none|not expect|don'?t expect|no slowdown|no recession|soft landing",
}


def _choice(text: str, q) -> Reading:
    t = _clean(text)
    ys = [int(y) for y in re.findall(r"\b(20\d\d)\b", t)]
    if q.id == "eco|base|slowdown":
        if re.search(CHOICE_WORDS["none"], t) and not ys:
            return Reading({}, "No slowdown.", ok=True, pick="none")
        y = next((y for y in ys if y in q.years), None)
        if y:
            big = re.search(r"recession|dip|decline|fall|contract|downturn|drop", t)
            o = q.option(f"{'dip' if big else 'mild'}_{y}") or q.option(f"mild_{y}")
            if o:
                return Reading(dict(o.values), o.label, ok=True, pick=o.id)
    for oid, pat in CHOICE_WORDS.items():
        if q.option(oid) and re.search(r"\b(" + pat + r")", t):
            o = q.option(oid)
            return Reading(dict(o.values), o.label, ok=True, pick=oid)
    filler = {"year", "years", "than", "that", "this", "more", "less", "last", "next", "with", "from", "each",
              "will", "about", "same", "they", "then", "into", "over", "much", "very", "some", "what"}
    words = set(re.findall(r"[a-z]{4,}", t)) - filler
    best, score = None, 0
    for o in q.options:
        s = len(words & (set(re.findall(r"[a-z]{4,}", o.label.lower())) - filler))
        if s > score:
            best, score = o, s
    if best is not None and score > 0:
        return Reading(dict(best.values), best.label, ok=True, pick=best.id)
    return Reading(how="Credit Wizard couldn't match this to one of the choices: pick the closest option instead.")


DEPTH_WORDS = ((r"2008|great recession|financial crisis|severe|very deep|depression|worst ever", 2.0),
               (r"harsh|deep|bad|worse than|nasty|hard landing|2020|covid", 1.5),
               (r"mild|shallow|light|soft|gentle|small|minor|modest", 0.5),
               (r"typical|normal|average|like xpo|xpo|usual|standard|moderate", 1.0))


# ------------------------------------------------------------------------------------------------ the reading

def read(text: str, q) -> Reading:
    """The user's view, in the question's numbers."""
    t = _clean(text or "").strip()
    if not t:
        return Reading(how="Write your view first.")
    if q.kind == Q.CHOICE:
        return _choice(t, q)
    if q.kind == Q.YEAR:
        y = next((int(y) for y in re.findall(r"\b(20\d\d)\b", t) if int(y) in q.years), None)
        if y is None:
            return Reading(how=f"Write a year between {q.years[0]} and {q.years[-1]}.")
        return Reading({q.years[0]: y}, f"starts in {y}", ok=True)
    if q.kind == Q.SCALE and q.id == "eco|down|depth" and not [n for n in numbers(t) if n.unit != "year"]:
        for pat, k in DEPTH_WORDS:
            if re.search(r"\b(" + pat + r")", t):
                return Reading(Q._flat(q.years[:1], k), f"{k:.2f}× CREDIT's XPO downside", ok=True)
    years = list(q.years)
    vals, hows, warns, sug = {}, [], [], {}
    prev_last, prev_v = None, None
    parts = _clauses(t)
    for idx, clause in enumerate(parts):
        ys = _years_of(clause, years, prev_last)
        if ys is None:
            ys = [y for y in years if y not in vals] if idx == 0 or prev_last is None else \
                [y for y in years if y > prev_last]
        if not ys:
            continue
        got_any = False
        ramp = re.search(r"\bby\s+(?:fy)?(20\d\d)\b", clause)
        if ramp and re.search(r"\bby\s+(about|around|\$?\d+(\.\d+)?\s*(%|points?|pts|bps|mm|m|bn|million|billion|"
                              r"days))", clause):
            ramp = None
        runs = []                         # [(first year, last year, how)]: years read the same way, together
        for y in ys:
            v, how, warn, s_ = _one(clause, q, y, prev_v if idx else None)
            if v is None:
                if how and how not in hows:
                    hows.append(how)
                continue
            vals[y] = v
            got_any = True
            if s_ is not None:
                sug[y] = s_
            if warn and warn not in warns:
                warns.append(warn)
            if runs and runs[-1][2] == how and runs[-1][1] == y - 1:
                runs[-1] = (runs[-1][0], y, how)
            else:
                runs.append((y, y, how))
        for a_, b_, how in runs:
            line = f"{a_ if a_ == b_ else f'{a_}-{b_}'}: {how}"
            if line not in hows:
                hows.append(line)
        if ramp and got_any and q.kind in (Q.SHARE, Q.DAYS, Q.MONEY):
            # "to 20% by 2028": a straight line from the app's first year to that level, then held
            target_y = int(ramp.group(1))
            start = _ref_value("app", q, years[0])
            path = [y for y in years if y <= target_y]
            if start is not None and path:
                end = vals[path[-1]]
                for k, y in enumerate(path):
                    vals[y] = start + (end - start) * (k + 1) / len(path)
                hows.append(f"reaching it in a straight line by {target_y}" +
                            (", then held there" if any(y > target_y for y in years) else ""))
        if got_any:
            prev_last = max(y for y in ys if y in vals)
            prev_v = vals[prev_last]
    if not vals:
        return Reading(how=("Credit Wizard couldn't find a number or a direction in this. Write a number (e.g. "
                            "\"4% a year\", \"$200mm more than guidance\") or a direction (\"a little more than "
                            "history\")." + (" " + " ".join(hows) if hows else "")))
    # years the text never reached keep the last year it set (or the app's number before it)
    last_v = None
    for y in years:
        if y in vals:
            last_v = vals[y]
        elif last_v is not None:
            vals[y] = last_v
    first = next((vals[y] for y in years if y in vals), None)
    app = q.decide.values or {}
    for y in years:                       # years before the first one the text names keep Credit Wizard's number
        vals.setdefault(y, app.get(y, first) if q.kind not in (Q.YEAR, Q.COUNT, Q.SCALE) else first)
    if q.kind == Q.YEAR:
        vals = {years[0]: int(round(first))}
    if q.kind == Q.COUNT:
        vals = {years[0]: max(1, int(round(first)))}
    if q.kind == Q.SCALE and q.id == "eco|down|depth":
        vals = {years[0]: first}
    out = Reading({y: round(v, 6) for y, v in vals.items()}, "; ".join(hows) + ".", warns, ok=True)
    if sug:
        out.suggestion = {y: round(sug.get(y, vals[y]), 6) for y in vals}
        out.suggestion_how = ("A realistic number on the same side: the edge of the company's own range ("
                              + Q.show_values(q, out.suggestion) + ").")
    return out
