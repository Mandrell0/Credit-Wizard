"""Milestone 9 step d: the team's projections against management's guidance, and what to split out or keep
together.

    check(source, guides, history, comparison, review_findings) -> list[Verdict]
    split_calls(history, comparison) -> list[Call]

Every projection gets one verdict: in line with guidance, outside guidance (more optimistic or more cautious
than management), or no guidance (then it is compared with the company's own past years). The model's numbers
are worked out from the rows the 10-K comparison matched (engine/model_compare.py), so a projection is only
checked against the line it really is. The workbook is only read, never changed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from . import guidance as G
from . import model_compare as C
from . import model_review as R
from . import segments as S

OPTIMISTIC = ("Outside guidance: more optimistic than management",
              "The model expects more than management does. For a lender this is the risky direction: bring it inside the range, or "
              "write down why you expect better.")
CAUTIOUS = ("Outside guidance: more cautious than management",
            "The model expects less than management does. Fine for a credit fund (a cushion against a miss), "
            "as long as it is on purpose.")
IN_LINE = ("Guidance your model agrees with", "What management has said that is already in the model's numbers.")
NO_GUIDANCE = ("No guidance", "Management gives no number for these, so they are compared with the company's own "
                              "past years instead.")
CANT = ("Could not check", "Guidance the model has no row for, or that covers one quarter only.")
DIRECTION = ("Outside the past range: management gives a direction, not a number",
             "The projection leaves the company's own past range, and management's words point the same way but give "
             "no number. So how far it moves rests on your case alone: make sure the size is defensible, and cite "
             "management's words next to the row.")
GROUPS = (OPTIMISTIC, CAUTIOUS, DIRECTION, NO_GUIDANCE, CANT, IN_LINE)

# for a lender, less capex and less interest mean more cash: so lower is the "optimistic" side
CREDIT_SIDE = {"capex": -1, "capex_pct_revenue": -1}

CAPEX = re.compile(r"capital expenditure|\bcapex\b", re.I)
INTEREST = re.compile(r"^\s*(?:total\s+)?interest expense", re.I)
TAX = re.compile(r"tax rate|effective tax", re.I)
CFO = re.compile(r"cash (?:flow )?from operat|operating cash flow|cash provided by operat", re.I)
OR_ROW = re.compile(r"operating ratio", re.I)
PERCENTISH = re.compile(r"%|as a %|percent|ratio|margin", re.I)
GENERIC = {"total", "revenue", "sales", "operating", "segment", "adjusted", "percent", "the", "and", "for", "from",
           "with", "excl", "incl", "other", "line", "lines", "north", "american", "european", "expense", "expenses"}


@dataclass
class Verdict:
    group: str
    projection: str          # what is being checked, e.g. "North American LTL: Revenue growth (2021-2027 CAGR)"
    model: str               # the model's number, e.g. "6.0%"
    guidance: str            # e.g. "6% to 8%"
    source: str              # document, page and quote (for the hover)
    what: str                # what the check found, in one short sentence
    fix: str                 # the suggestion (the model is not changed)
    sheet: str = ""
    cells: str = ""
    how: str = ""            # how the model's number was worked out (for the hover)
    topic: str = ""          # e.g. "Capital expenditures": the table shows each topic once
    scope: str = ""          # the segment and years it is for


@dataclass
class Call:
    kind: str                # Segment / Revenue split / Cost / Operating measure / Corporate
    item: str
    size: str
    behaviour: str
    in_model: str
    call: str                # "Keep it split", "Split it out", "Keep it together", ...
    why: str
    agrees: bool             # the model already does what the call says


@dataclass
class _Series:
    values: dict             # {year: value}: money in $ millions, ratios as fractions
    how: str
    where: list = field(default_factory=list)       # ["Segment analysis row 6"]


# ------------------------------------------------------------------------------------------------ the model

class _Model:
    """The model's rows, read once, and the measures worked out from them."""

    def __init__(self, source, history: S.History, comparison: C.Comparison):
        f, v = R._load(source)
        self.v, self.h, self.c = v, history, comparison
        self.last = max(history.years)
        u = (history.units or "").lower()
        self.to_m = 1e-3 if "thousand" in u else 1e3 if "billion" in u else 1e-6 if re.search(r"\bdollars\b", u) \
            and "million" not in u else 1.0
        scales = list(comparison.scales.values())
        self.default_scale = max(set(scales), key=scales.count) if scales else 1.0
        self.rows = self._scan(f)

    def _scan(self, f) -> list:
        """(sheet, row, label, {year: value}) for every labelled row under a row of years."""
        out = []
        for ws in f.worksheets:
            wv = self.v[ws.title]
            yrs = R._year_rows(wv)
            if not yrs:
                continue
            starts = sorted(yrs)
            for r in range(starts[0] + 1, wv.max_row + 1):
                if r in yrs:
                    continue
                head = yrs[max(s for s in starts if s < r)]
                cols = {y: c for c, (y, _) in head}
                label = R._label(wv, r, min(cols.values()))
                vals = {y: R._num(wv.cell(r, c).value) for y, c in cols.items()}
                vals = {y: x for y, x in vals.items() if x is not None}
                if label and vals and not all(float(x).is_integer() and 1990 <= x <= 2100 for x in vals.values()):
                    out.append((ws.title, r, label, vals))
        return out

    # ---- helpers
    def projected(self, vals: dict) -> list:
        return sorted(y for y in vals if y > self.last)

    def link_values(self, ln: C.Link) -> dict:
        ws = self.v[ln.sheet]
        out = {}
        for y, c in ln.cols.items():
            x = R._num(ws.cell(ln.row, c).value)
            if x is not None:
                out[y] = x / ln.scale / ln.sign * self.to_m
        return out

    def _best(self, links: list) -> Optional[C.Link]:
        links = [ln for ln in links if self.projected(self.link_values(ln))]
        return max(links, key=lambda ln: len(self.projected(self.link_values(ln))), default=None)

    def _line(self, segment: str, kind: str, item: str = "") -> Optional[S.Line]:
        return next((x for x in self.h.lines if x.kind == kind and S._key(x.segment) == S._key(segment)
                     and (not item or re.search(item, x.item, re.I))), None)

    def _where(self, ln: C.Link) -> str:
        return f"'{ln.sheet}' row {ln.row} ({ln.label})"

    # ---- measures (money in $ millions)
    def revenue(self, segment: str) -> Optional[_Series]:
        line = self._line(segment, "revenue")
        if line is None:
            return None
        link = self._best([ln for ln in self.c.links if len(ln.parts) == 1 and _same(ln.parts[0][0], line)])
        if link is None:
            return None
        vals = {y: x * self.to_m for y, x in line.values.items()}
        vals.update({y: x for y, x in self.link_values(link).items() if y > self.last})
        return _Series(vals, f"{segment if S._key(segment) != S._key(S.TOTAL) else 'company'} revenue from "
                             f"{self._where(link)}", [self._where(link)])

    def cost_rows(self, segment: str) -> list:
        """Rows that are this segment's cost lines (one or several each), with no line counted twice."""
        cands = [ln for ln in self.c.links if ln.parts and all(
            p.kind in ("cost", "other") and S._key(p.segment) == S._key(segment) and sg > 0 for p, sg in ln.parts)
            and not any(re.search(r"depreciation|amortization", p.item, re.I) for p, _ in ln.parts)]
        cands.sort(key=lambda ln: (len(ln.parts), len(self.projected(self.link_values(ln)))), reverse=True)
        used, out = set(), []
        for ln in cands:
            ids = {id(p) for p, _ in ln.parts}
            if ids & used or not self.projected(self.link_values(ln)):
                continue
            used |= ids
            out.append(ln)
        return out

    def ebitda(self, segment: str) -> Optional[_Series]:
        line = self._line(segment, "profit")
        if line is None:
            return None
        vals = {y: x * self.to_m for y, x in line.values.items()}
        link = self._best([ln for ln in self.c.links if len(ln.parts) == 1 and _same(ln.parts[0][0], line)])
        if link is not None:
            vals.update({y: x for y, x in self.link_values(link).items() if y > self.last})
            return _Series(vals, f"{line.item} from {self._where(link)}", [self._where(link)])
        rev, costs = self.revenue(segment), self.cost_rows(segment)
        if rev is None or not costs:
            return None
        cv = [self.link_values(ln) for ln in costs]
        if not all(self.last in c for c in cv):
            return None
        gap = vals[self.last] - (rev.values[self.last] - sum(c[self.last] for c in cv)) if self.last in vals else 0
        for y in self.projected(rev.values):
            if all(y in c for c in cv):
                vals[y] = rev.values[y] - sum(c[y] for c in cv) + gap
        names = "; ".join(self._where(ln) for ln in costs)
        return _Series(vals, f"{segment} {line.item}, worked out as revenue less the model's cost rows ({names}), plus "
                             f"{gap:,.0f}m a year for the items those rows leave out (the {self.last} gap to the "
                             f"10-K's {line.item})", rev.where + [self._where(ln) for ln in costs])

    def depreciation(self, segment: str, rev: _Series) -> Optional[_Series]:
        if S._key(segment) == S._key(S.TOTAL):
            parts = [x for x in self.h.lines if x.kind == "other" and re.search(r"depreciation", x.item, re.I)
                     and S._key(x.segment) != S._key(S.TOTAL)]
            vals = {}
            for y in self.h.years:
                got = [p.values[y] for p in parts if y in p.values]
                if got and len(got) == len(parts):
                    vals[y] = sum(got) * self.to_m
        else:
            line = self._line(segment, "other", r"depreciation")
            vals = {y: x * self.to_m for y, x in line.values.items()} if line else {}
        if self.last not in vals or not rev.values.get(self.last):
            return None
        share = vals[self.last] / rev.values[self.last]
        for y in self.projected(rev.values):
            vals[y] = share * rev.values[y]
        return _Series(vals, f"D&A held at its {self.last} share of revenue ({share * 100:.1f}%)")

    def operating_ratio(self, segment: str) -> Optional[_Series]:
        for sheet, r, label, vals in self.rows:
            if OR_ROW.search(label) and self.projected(vals) and (
                    S._key(segment) == S._key(S.TOTAL) or _overlap(segment, label)):
                return _Series({y: x / 100 if x > 2 else x for y, x in vals.items()},
                               f"'{sheet}' row {r} ({label})", [f"'{sheet}' row {r}"])
        rev, eb = self.revenue(segment), self.ebitda(segment)
        if rev is None or eb is None:
            return None
        da = self.depreciation(segment, rev)
        if da is None:
            return None
        vals = {y: 1 - (eb.values[y] - da.values[y]) / rev.values[y] for y in rev.values
                if y in eb.values and y in da.values and rev.values[y]}
        return _Series(vals, f"worked out as 1 - (adjusted EBITDA - D&A) / revenue, the 10-K's numbers for "
                             f"actual years; EBITDA {eb.how}; {da.how}. The model has no operating ratio row",
                       eb.where)

    def labelled(self, pattern, percent: bool = False, absolute: bool = True) -> Optional[_Series]:
        """The row named like this with the most years, preferring the tabs the 10-K comparison read."""
        best, key = None, None
        for sheet, r, label, vals in self.rows:
            if not pattern.search(label) or re.search(r"downside|best case|weak case|investing|financing", label,
                                                      re.I):
                continue
            fractions = all(abs(x) < 1 for x in vals.values())
            if (percent and not fractions) or (not percent and (PERCENTISH.search(label) or fractions)):
                continue
            if not self.projected(vals):
                continue
            k = (sheet in self.c.scales, len(vals), -r)
            if key is None or k > key:
                best, key = (sheet, r, label, vals), k
        if best is None:
            return None
        sheet, r, label, vals = best
        if percent:
            out = {y: x / 100 if abs(x) > 2 else x for y, x in vals.items()}
        else:
            s = self.c.scales.get(sheet, self.default_scale)
            out = {y: (abs(x) if absolute else x) / s * self.to_m for y, x in vals.items()}
        return _Series(out, f"'{sheet}' row {r} ({label})", [f"'{sheet}' row {r}"])


def _same(a: S.Line, b: S.Line) -> bool:
    """The same 10-K line (compared by name: Streamlit's cache hands back copies, not the same objects)."""
    return (a.kind, S._key(a.segment), S._key(a.item)) == (b.kind, S._key(b.segment), S._key(b.item))


def _overlap(segment: str, label: str) -> bool:
    a = {w for w in re.findall(r"[a-z]+", segment.lower()) if len(w) > 2} - {"and", "the"}
    b = set(re.findall(r"[a-z]+", label.lower()))
    return bool(a & b) or bool({"ltl"} & a & b)


# ------------------------------------------------------------------------------------------------ verdicts

def _fmt(x: float, unit: str) -> str:
    if unit == "%":
        return f"{x:.1f}%"
    if unit == "bps":
        return f"{x:,.0f} bps"
    if unit == "$":
        return f"${x:,.0f}m"
    return f"{x:,.2f}"


def _cagr(vals: dict, a: int, b: int) -> Optional[float]:
    if a in vals and b in vals and vals[a] > 0 and vals[b] > 0 and b > a:
        return ((vals[b] / vals[a]) ** (1 / (b - a)) - 1) * 100
    return None


def _decimals(*vs) -> int:
    return max((len(f"{v}".split(".")[1].rstrip("0")) if v is not None and "." in f"{v}" else 0) for v in vs)


def _judge(g: G.Guide, x: float) -> tuple:
    """('in' | 'above' | 'below', note)."""
    lo, hi = g.low, g.high
    if g.bound == "about" or (lo is not None and lo == hi):
        target = lo if lo is not None else hi
        tol = max(abs(target) * 0.1, 0.5)
        if abs(x - target) > tol:
            return ("above" if x > target else "below"), ""
        off = (x - target) / abs(target) if target else 0.0
        return "in", (f" {abs(off):.0%} {'below' if off < 0 else 'above'} management's figure: within the 10% "
                      "'about' allows, but worth a reason next to the row." if abs(off) >= 0.05 else "")
    xr = round(x, max(_decimals(lo, hi), 1 if g.unit.startswith("%") or G.METRICS[g.metric][1] == "%" else 0))
    if lo is not None and g.bound != "at most" and xr < lo:
        return "below", ""
    if hi is not None and g.bound != "at least" and xr > hi:
        return "above", ""
    note = ""
    if lo is not None and hi is not None and hi > lo:
        if xr <= lo + 0.1 * (hi - lo):
            note = " At the low end of the range."
        elif xr >= hi - 0.1 * (hi - lo):
            note = " At the high end of the range."
    return "in", note


def _source(g: G.Guide) -> str:
    return " | ".join(f"{s['document']}, p.{s['page']}: \"{s['quote']}\"" for s in g.sources)


def _value(m: _Model, g: G.Guide) -> tuple:
    """(model value in the guidance's units, how it was worked out, where) or (None, why not, '')."""
    seg = g.segment
    kind = G.METRICS[g.metric][1]
    first = m.last + 1

    def series():
        if g.metric in ("revenue_growth", "revenue"):
            return m.revenue(seg) or (m.revenue(S.TOTAL) if S._key(seg) == S._key(S.TOTAL) else None)
        if g.metric in ("ebitda_growth", "ebitda", "ebitda_margin"):
            return m.ebitda(seg)
        if g.metric in ("operating_ratio", "operating_ratio_change"):
            return m.operating_ratio(seg)
        if g.metric == "capex":
            return m.labelled(CAPEX)
        if g.metric == "capex_pct_revenue":
            cap, rev = m.labelled(CAPEX), m.revenue(S.TOTAL)
            if cap is None or rev is None:
                return None
            vals = {y: cap.values[y] / rev.values[y] for y in cap.values if rev.values.get(y)}
            return _Series(vals, f"capex ({cap.how}) over company revenue", cap.where)
        if g.metric == "interest_expense":
            return m.labelled(INTEREST)
        if g.metric == "tax_rate":
            return m.labelled(TAX, percent=True)
        if g.metric == "free_cash_flow":
            cfo, cap = m.labelled(CFO, absolute=False), m.labelled(CAPEX)
            if cfo is None or cap is None:
                return None
            return _Series({y: cfo.values[y] - cap.values[y] for y in cfo.values if y in cap.values},
                           f"cash from operations ({cfo.how}) less capex ({cap.how})", cfo.where + cap.where)
        return None

    if g.basis == "quarter":
        return None, "this guidance is for one quarter; the model is yearly", ""
    if g.metric == "other" or not g.has_numbers:
        return None, "no row of the model to compare this with", ""
    sr = series()
    if sr is None:
        return None, "the model has no row for this", ""
    vals, proj = sr.values, m.projected(sr.values)
    if not proj:
        return None, "the model has no projected years for this", ""
    last_model = proj[-1]
    to = g.to_year or last_model
    note = ""
    if to > last_model:
        note, to = f" The model stops in {last_model}, so {last_model} is used.", last_model
    if g.basis == "long term":
        to = last_model
        note = f" Long-term guidance has no year: the model's last year ({last_model}) is used."
    where = "; ".join(sr.where)

    if g.metric in ("revenue_growth", "ebitda_growth"):
        if g.basis == "CAGR" or (g.from_year and g.from_year < to - 1):
            a = g.from_year or m.last
            x = _cagr(vals, a, to)
            what = f"{a}-{to} compound growth"
        else:
            x = _cagr(vals, to - 1, to)
            what = f"{to} growth"
        if x is None:
            return None, f"the model has no {g.from_year or to - 1} or {to} figure for this", ""
        return x, f"{what} of {sr.how}.{note}", where
    if g.metric == "operating_ratio_change":
        a = g.from_year or to - 1
        if a not in vals or to not in vals:
            return None, f"no operating ratio for {a} or {to}", ""
        return (vals[a] - vals[to]) * 1e4, (f"{vals[a] * 100:.1f}% in {a} to {vals[to] * 100:.1f}% in {to}; "
                                             f"{sr.how}.{note}"), where
    if g.basis == "average":
        a = g.from_year or first
        ys = [y for y in vals if a <= y <= to]
        if not ys:
            return None, "no years to average", ""
        x = sum(vals[y] for y in ys) / len(ys)
        each = ", ".join(f"{y}: {vals[y] * 100:.1f}%" if kind == "%" else f"{y}: {_fmt(vals[y], kind)}"
                         for y in sorted(ys))
        x = x * 100 if kind == "%" else x
        return x, f"average of {min(ys)}-{max(ys)} ({each}); {sr.how}.{note}", where
    if to not in vals:
        return None, f"the model has no {to} figure for this", ""
    x = vals[to] * 100 if kind == "%" else vals[to]
    return x, f"{to}: {sr.how}.{note}", where


def check(source, guides: list, history: S.History, comparison: C.Comparison, review_findings: list = ()) -> list:
    """One verdict per guidance item, plus the model's main projections that have no guidance."""
    m = _Model(source, history, comparison)
    out, covered = [], set()
    numeric = [g for g in guides if g.checked and g.has_numbers]
    comments = [g for g in guides if g.checked and not g.has_numbers and g.direction in ("up", "down")]
    for g in numeric:
        label, kind, better = G.METRICS[g.metric]
        better = CREDIT_SIDE.get(g.metric, better)
        seg = "" if S._key(g.segment) == S._key(S.TOTAL) else f"{g.segment}: "
        name = f"{seg}{g.name if g.metric != 'other' else g.about or 'Other'} ({g.period_text()})".replace(" ()", "")
        x, how, where = _value(m, g)
        if x is not None and g.metric == "capex_pct_revenue" and S._key(g.segment) != S._key(S.TOTAL):
            # the model has capex for the whole company only: the segment's own share lies between company capex
            # over company revenue and company capex over the segment's revenue
            seg_g = G.Guide(**{**g.__dict__, "segment": S.TOTAL})
            rev_c, rev_s = m.revenue(S.TOTAL), m.revenue(g.segment)
            ys = [y for y in (rev_c.values if rev_c else {}) if m.last < y <= (g.to_year or 9999)
                  and rev_s and y in rev_s.values]
            hi_x = x * sum(rev_c.values[y] for y in ys) / sum(rev_s.values[y] for y in ys) if ys else None
            sides = {_judge(seg_g, x)[0], _judge(seg_g, hi_x)[0] if hi_x is not None else "?"}
            if len(sides) > 1:
                out.append(Verdict(
                    CANT[0], name, f"{x:.1f}% to {hi_x:.1f}%" if hi_x else f"{x:.1f}%", g.range_text(), _source(g),
                    f"The model has capex for the whole company only, so {g.segment}'s own capex (between "
                    f"{x:.1f}% and {hi_x:.1f}% of revenue) cannot be checked.",
                    f"Optional: split capex by segment (the 10-K's segment note gives it) if {g.segment}'s spending "
                    "matters to the credit story.", where.split(";")[0],
                    how=f"Between {x:.1f}% of revenue (if {g.segment} spends like the rest of the company) and "
                        f"{hi_x:.1f}% (if all the capex were {g.segment}'s): {how.rstrip('.')}.",
                    topic=G.topic(g), scope=G.scope(g, True)))
                continue
        if x is None:
            out.append(Verdict(CANT[0], name, "—", g.range_text(), _source(g), f"Not checked: {how}.",
                               "Nothing to change." if g.basis == "quarter" or g.metric == "other" else
                               "Add a row for it if it matters to the credit story, so it can be checked.",
                               topic=G.topic(g), scope=G.scope(g, True)))
            continue
        covered.add((_family(g.metric), S._key(g.segment)))
        side, note = _judge(g, x)
        unit = kind if kind else "%"
        model_txt = _fmt(x, unit)
        if side == "in":
            grp, fix = IN_LINE[0], "Nothing to change." + note
        else:
            optimistic = (side == "above") == (better > 0) if better else side == "below"
            grp = OPTIMISTIC[0] if optimistic else CAUTIOUS[0]
            fix = ("More optimistic than management: the risky direction for a lender. Bring it inside the range, "
                   "or write down why you expect better (next to the row or in Projection Explanations)."
                   if optimistic else
                   "More cautious than management. That is fine for a credit fund (it leaves a cushion); say next "
                   "to the row that it is on purpose, so a reader does not take it for a mistake.")
        rng = g.range_text()
        what = (f"In line with management's {rng}: the model has {model_txt}.{note}" if side == "in" else
                f"Outside management's {rng}: the model has {model_txt}.")
        out.append(Verdict(grp, name, model_txt, rng, _source(g), what, fix, where.split(";")[0],
                           how=how[0].upper() + how[1:] if how else "", topic=G.topic(g), scope=G.scope(g, True)))
    out += _same_direction(m, comments)
    out += _without_guidance(m, covered, comments, review_findings)
    order = {g: i for i, (g, _) in enumerate(GROUPS)}
    out.sort(key=lambda v: order[v.group])
    return out


def _same_direction(m: _Model, comments: list) -> list:
    """Management says a line will rise or fall, with no number, and the model has it moving that way."""
    out = []
    for g in comments:
        if g.basis == "quarter":
            continue
        rev = m.revenue(g.segment)
        if g.metric in ("revenue_growth", "revenue"):
            sr = rev
        elif g.metric in ("ebitda_growth", "ebitda"):
            sr = m.ebitda(g.segment)
        elif g.metric == "ebitda_margin":
            eb = m.ebitda(g.segment)
            sr = _Series({y: eb.values[y] / rev.values[y] for y in eb.values if rev.values.get(y)}, eb.how, eb.where) \
                if eb is not None and rev is not None else None
        elif g.metric == "operating_ratio":
            sr = m.operating_ratio(g.segment)
        elif g.metric in ("capex", "interest_expense", "tax_rate") and S._key(g.segment) == S._key(S.TOTAL):
            sr = m.labelled({"capex": CAPEX, "interest_expense": INTEREST, "tax_rate": TAX}[g.metric],
                            **({"percent": True} if g.metric == "tax_rate" else {}))
        else:
            sr = None
        proj = m.projected(sr.values) if sr is not None else []
        if not proj or sr.values.get(m.last) is None:
            continue
        to = min(g.to_year or proj[-1], proj[-1])
        a, b = sr.values[m.last], sr.values.get(to)
        if to <= m.last or b is None or abs(b - a) <= 0.001 * abs(a) or (b > a) != (g.direction == "up"):
            continue
        ratio = g.metric in ("ebitda_margin", "operating_ratio", "tax_rate")

        def f(v):
            return f"{v * 100:.1f}%" if ratio else _fmt(v, "$ millions")
        seg = "" if S._key(g.segment) == S._key(S.TOTAL) else f"{g.segment}: "
        period = f" ({g.period_text()})" if g.period_text() else ""
        way = "rises" if b > a else "falls"
        out.append(Verdict(IN_LINE[0], f"{seg}{g.name}{period}", f"{f(a)} in {m.last} to {f(b)} in {to}", g.range_text(), _source(g),
                           f"Both say it {way}. Management gives no number, so only the direction is checked.",
                           "Nothing to change.", sr.where[0] if sr.where else "", how=f"{sr.how}.",
                           topic=G.topic(g), scope=G.scope(g, True)))
    return out


def _family(metric: str) -> str:
    return {"revenue_growth": "revenue", "revenue": "revenue", "ebitda_growth": "margin", "ebitda": "margin",
            "ebitda_margin": "margin", "operating_ratio": "margin", "operating_ratio_change": "margin",
            "operating_income": "margin", "capex": "capex", "capex_pct_revenue": "capex"}.get(metric, metric)


def _tokens(text: str) -> set:
    words = {w[:-1] if w.endswith("s") and len(w) > 4 else w for w in re.findall(r"[a-z]+", text.lower())}
    return {w for w in words if len(w) >= 3} - GENERIC


def _comment_for(label: str, comments: list) -> Optional[G.Guide]:
    t = _tokens(label)
    return next((g for g in comments if _tokens(g.about) & t), None)


def _comment_words(c: G.Guide) -> str:
    seg = "" if S._key(c.segment) == S._key(S.TOTAL) else f" ({c.segment})"
    return f"Comment only{seg}: {c.about} {c.range_text()}"


def _row_name(m: _Model, f) -> str:
    """A row named only '% of total revenue' takes the name of the row above it."""
    if not re.match(r"^\s*(?:%|as a %|percent)", f.row, re.I):
        return f.row
    r = int(re.sub(r"\D", "", f.cells.split(":")[0]) or 0)
    above = [(row, label) for sheet, row, label, _ in m.rows if sheet == f.sheet and row < r
             and not re.match(r"^\s*(?:%|as a %|percent)", label, re.I)]
    return f"{max(above)[1]}: {f.row}" if above else f.row


def _range_words(hist: list) -> str:
    lo, hi = min(hist), max(hist)
    return f"{lo * 100:.1f}% in every actual year" if hi - lo < 1e-9 else f"{lo * 100:.1f}% to {hi * 100:.1f}% in " \
                                                                           "the actual years"


def _without_guidance(m: _Model, covered: set, comments: list, review_findings) -> list:
    """The model's main projections (revenue growth and margins by segment and in total) that management gives no
    number for, and the margins step 2 found outside their past range."""
    out = []
    segs = [s for s in m.h.segments] + [S.TOTAL]
    for seg in segs:
        rev = m.revenue(seg)
        if rev is None:
            continue
        name = "Company" if S._key(seg) == S._key(S.TOTAL) else seg
        hist_years = sorted(y for y in rev.values if y <= m.last)
        proj = m.projected(rev.values)
        if ("revenue", S._key(seg)) not in covered and len(hist_years) >= 2 and proj:
            past = _cagr(rev.values, hist_years[0], hist_years[-1])
            ahead = _cagr(rev.values, m.last, proj[-1])
            if past is not None and ahead is not None:
                inside = abs(ahead - past) <= 3
                out.append(Verdict(
                    NO_GUIDANCE[0], f"{name}: revenue growth ({m.last}-{proj[-1]})", f"{ahead:.1f}% a year",
                    "None given",
                    "", f"Projected at {ahead:.1f}% a year; {past:.1f}% a year in {hist_years[0]}-"
                        f"{hist_years[-1]}.",
                    ("Close to the company's own past growth. Say where the number comes from (e.g. industry "
                     "volumes, pricing) next to the row." if abs(ahead - past) <= 1 else
                     f"{'Faster' if ahead > past else 'Slower'} than the company's own past {past:.1f}% a year, "
                     f"though within 3 points of it. Say where the {'extra growth' if ahead > past else 'slowdown'} "
                     "comes from (e.g. industry volumes, pricing) next to the row." if inside else
                     "Well away from the company's own past growth and nothing from management to lean on: explain "
                     "why (next to the row or in Projection Explanations), or bring it closer."),
                    rev.where[0] if rev.where else "", how=f"Revenue: {rev.how}.",
                    topic="Revenue", scope=f"{_who(seg)}, growth {m.last}-{proj[-1]}"))
        eb = m.ebitda(seg)
        if ("margin", S._key(seg)) not in covered and eb is not None:
            marg = {y: eb.values[y] / rev.values[y] for y in eb.values if rev.values.get(y)}
            hist = [marg[y] for y in sorted(marg) if y <= m.last]
            ahead = [marg[y] for y in sorted(marg) if y > m.last]
            if len(hist) >= 2 and ahead:
                lo, hi = min(hist), max(hist)
                far = max(ahead, key=lambda x: abs(x - (lo + hi) / 2))
                inside = lo - 0.02 <= far <= hi + 0.02
                c = _comment_for("margin", comments)
                support = (c is not None and ((far > hi) == (c.direction == "up")))
                grp = DIRECTION[0] if (not inside and support) else NO_GUIDANCE[0]
                out.append(Verdict(
                    grp, f"{name}: adjusted EBITDA margin ({m.last + 1}-{max(marg)})",
                    f"{min(ahead) * 100:.1f}% to {max(ahead) * 100:.1f}%",
                    _comment_words(c) if support else "None given", _source(c) if support else "",
                    f"Projected at {min(ahead) * 100:.1f}% to {max(ahead) * 100:.1f}%; "
                    f"{_range_words(hist)}.",
                    ("Outside the past range; management's comments point the same way but give no number: "
                     "check the size of the move is defensible and cite them next to the row." if support else
                     "Within the company's past range. Say where the margin comes from next to the row." if inside
                     else "Outside the company's past range and nothing from management to lean on: explain why, or "
                          "bring it back towards the past range."),
                    eb.where[0] if eb.where else "", how=f"EBITDA: {eb.how}.",
                    topic="Adjusted EBITDA margin", scope=f"{_who(seg)}, {m.last + 1}-{max(marg)}"))
    for f in review_findings:
        if f.group != R.LINE[0]:
            continue
        if CAPEX.search(f.row) and ("capex", S._key(S.TOTAL)) in {(a, S._key(S.TOTAL)) for a, _ in covered}:
            continue
        row_name = _row_name(m, f)
        c = _comment_for(row_name, comments)
        mv = re.search(r"Projected at ([\d.\-]+)%", f.what)
        lohi = re.findall(r"([\d.\-]+)%", f.what.split("against", 1)[-1])
        up = bool(mv and lohi and float(mv.group(1)) > max(float(x) for x in lohi))
        support = c is not None and (c.direction == "up") == up
        out.append(Verdict(
            DIRECTION[0] if support else NO_GUIDANCE[0], f"{row_name} ('{f.sheet}' {f.cells})",
            mv.group(1) + "%" if mv else "", _comment_words(c) if support else "None given",
            _source(c) if support else "", f.what,
            ("Outside the past range; management's comments point the same way but give no number: check the size "
             "of the move is defensible and cite them next to the row." if support else
             "Outside the company's past range and nothing from management to lean on: explain why next to the row, "
             "or bring it back towards the past range."),
            f.sheet, f.cells, topic=row_name, scope=f"'{f.sheet}' {f.cells}"))
    return out


def _who(seg: str) -> str:
    return "Whole company" if S._key(seg) == S._key(S.TOTAL) else seg


def by_topic(verdicts: list) -> list:
    """[(topic, its verdicts)]: every topic once, and a check made twice (the same guidance in two documents) once."""
    out = {}
    for v in verdicts:
        name = v.topic or v.projection
        rows = out.setdefault(S._key(name), (name, []))[1]
        same = (v.scope or v.projection, v.model, v.guidance, v.what)
        if same not in [(x.scope or x.projection, x.model, x.guidance, x.what) for x in rows]:
            rows.append(v)
    return list(out.values())


# ------------------------------------------------------------------------------------------------ split or not

def _status(line: S.Line, comparison: C.Comparison) -> tuple:
    """('own' | 'combined' | 'none', words)."""
    for ln in comparison.links:
        ids = [p for p, _ in ln.parts]
        if len(ids) == 1 and _same(ids[0], line):
            return "own", f"its own row ('{ln.sheet}' row {ln.row}, {ln.label})"
    for ln in comparison.links:
        ids = [p for p, _ in ln.parts]
        if any(_same(p, line) for p in ids) and not any(p.kind == "revenue" for p in ids):
            others = [p.item for p in ids if not _same(p, line)]
            y = max(line.values) if line.values else None
            tot = sum(abs(p.values.get(y, 0)) for p in ids) if y else 0
            if tot and abs(line.values[y]) >= 0.8 * tot:
                return "own", (f"its own row with small costs folded in ('{ln.sheet}' row {ln.row}, {ln.label})")
            return "combined", f"combined with {', '.join(others[:3])} ('{ln.sheet}' row {ln.row})"
    return "none", "not in the model"


def _share_text(x: float) -> str:
    if abs(x) < 0.0005:
        return "0%"
    return f"{x * 100:.0f}%" if x >= 0.1 else f"{x * 100:.1f}%"


def split_calls(history: S.History, comparison: C.Comparison) -> list:
    """Split a segment, revenue piece or cost out only when it is big, or behaves differently from the rest;
    otherwise keep it together. Leans towards keeping things together (a student model should stay lean)."""
    h, out = history, []
    total = next((x for x in h.lines if x.kind == "revenue" and S._key(x.segment) == S._key(S.TOTAL)), None)
    tprofit = next((x for x in h.lines if x.kind == "profit" and S._key(x.segment) == S._key(S.TOTAL)), None)
    segs = [x for x in h.lines if x.kind == "revenue" and S._key(x.segment) not in (S._key(S.TOTAL),
                                                                                       S._key(S.CORPORATE))]
    last = max(h.years) if h.years else None
    ys = sorted(h.years)

    def cagr(line):
        yy = sorted(line.values)
        return _cagr(line.values, yy[0], yy[-1]) if len(yy) >= 2 else None

    for seg in segs:
        if not total or last not in seg.values or not total.values.get(last):
            continue
        share = seg.values[last] / total.values[last]
        g, tg = cagr(seg), cagr(total)
        prof = next((x for x in h.lines if x.kind == "profit" and S._key(x.segment) == S._key(seg.segment)), None)
        margin = prof.values[last] / seg.values[last] if prof and last in prof.values else None
        rest = None
        if prof and tprofit and last in tprofit.values and total.values[last] != seg.values[last]:
            rest = (tprofit.values[last] - prof.values[last]) / (total.values[last] - seg.values[last])
        reasons = []
        if share >= 0.15:
            reasons.append(f"{_share_text(share)} of revenue")
        if margin is not None and rest is not None and abs(margin - rest) >= 0.05:
            reasons.append(f"its margin ({margin * 100:.1f}%) differs from the rest ({rest * 100:.1f}%)")
        if g is not None and tg is not None and abs(g - tg) >= 3 and share >= 0.05:
            reasons.append(f"it grew {g:.1f}% a year against {tg:.1f}% for the company")
        split = bool(reasons)
        state, words = _status(seg, comparison)
        behaviour = "; ".join(x for x in (
            f"{margin * 100:.1f}% adjusted EBITDA margin in {last}" if margin is not None else "",
            f"revenue {g:+.1f}% a year {ys[0]}-{ys[-1]}" if g is not None else "") if x)
        out.append(_call("Segment", seg.segment, _share_text(share) + " of revenue", behaviour, state, words, split,
                         "; ".join(reasons) if reasons else "small, and it behaves like the rest of the company"))

    for seg in segs:
        parts = [x for x in h.lines if x.kind == "revenue_part" and S._key(x.segment) == S._key(seg.segment)]
        groups = {}
        for x in parts:
            groups.setdefault(S._key(x.item.split(":")[0]) if ":" in x.item else id(x), []).append(x)
        for key, grp in groups.items():
            if len(grp) >= 2:
                shares = {x.item: sum(x.values[y] / seg.values[y] for y in x.values if seg.values.get(y))
                          / max(1, len([y for y in x.values if seg.values.get(y)])) for x in grp}
                growth = {x.item: cagr(x) for x in grp}
                gs = [v for v in growth.values() if v is not None]
                spread = max(gs) - min(gs) if len(gs) >= 2 else 0
                lopsided = max(shares.values()) >= 0.9
                split = not lopsided and spread >= 2
                states = [_status(x, comparison)[0] for x in grp]
                state = "own" if all(s == "own" for s in states) else "none" if all(s == "none" for s in states) \
                    else "combined"
                words = {"own": "each piece has its own row", "none": "not split",
                         "combined": "partly split"}[state]
                names = ", ".join(f"{x.item.split(':', 1)[-1].strip()} {_share_text(shares[x.item])}" for x in grp)
                behaviour = "; ".join(f"{x.item.split(':', 1)[-1].strip()} {growth[x.item]:+.1f}% a year"
                                      for x in grp if growth[x.item] is not None)
                why = ("one piece is over 90% of the segment, so splitting adds little" if lopsided else
                       f"the pieces grow at different rates (a {spread:.1f} point spread)" if split else
                       "the pieces grow at about the same rate")
                out.append(_call("Revenue split", f"{seg.segment}: {grp[0].item.split(':')[0]} by "
                                 + ("country or region" if any(re.search(r"france|kingdom|states|europe|america",
                                                                         x.item, re.I) for x in grp) else "piece"),
                                 names, behaviour, state, words, split, why))
            else:
                x = grp[0]
                pairs = [y for y in sorted(x.values) if y - 1 in x.values and y in seg.values and y - 1 in seg.values]
                gaps = [abs((x.values[y] / x.values[y - 1] - 1) - (seg.values[y] / seg.values[y - 1] - 1)) * 100
                        for y in pairs if x.values[y - 1] and seg.values[y - 1]]
                share = sum(x.values[y] / seg.values[y] for y in x.values if seg.values.get(y)) / max(1, len(
                    [y for y in x.values if seg.values.get(y)]))
                split = share >= 0.1 and gaps and max(gaps) >= 5
                state, words = _status(x, comparison)
                why = (f"{_share_text(share)} of the segment, and in some years it moved {max(gaps):.0f} points "
                       "differently from the rest of the segment's revenue" if split else
                       f"{_share_text(share)} of the segment and it moves with the rest")
                out.append(_call("Revenue split", f"{seg.segment}: {x.item}", _share_text(share) + " of the segment",
                                 (f"largest yearly gap to the segment's growth: {max(gaps):.0f} points" if gaps else
                                  ""), state, words, split, why))

    for seg in segs:
        costs = [x for x in h.lines if x.kind == "cost" and S._key(x.segment) == S._key(seg.segment)]
        for x in costs:
            yy = [y for y in x.values if seg.values.get(y)]
            if not yy:
                continue
            shares = [x.values[y] / seg.values[y] for y in yy]
            avg, moved = sum(shares) / len(shares), (max(shares) - min(shares)) * 100
            if avg <= 0:
                split, why = False, "income rather than a cost, and small: keep it inside another line"
            elif avg >= 0.2:
                split, why = True, f"one of the biggest costs ({_share_text(avg)} of the segment's revenue)"
            elif avg < 0.05:
                split, why = False, f"small ({_share_text(avg)} of the segment's revenue)"
            elif moved >= 2:
                split, why = True, (f"its share of revenue moved {moved:.1f} points, so it does not simply follow "
                                    "revenue")
            else:
                split, why = False, (f"a steady share of revenue ({_share_text(min(shares))} to "
                                     f"{_share_text(max(shares))}), so it can sit inside a bigger line")
            state, words = _status(x, comparison)
            out.append(_call("Cost", f"{seg.segment}: {x.item}", f"{_share_text(avg)} of segment revenue",
                             f"{_share_text(shares[0])} in {min(yy)} to {_share_text(shares[-1])} in {max(yy)}",
                             state, words, split, why))

    for seg in segs:
        if not total or not total.values.get(last) or last not in seg.values:
            continue
        share = seg.values[last] / total.values[last]
        for x in [x for x in h.lines if x.kind == "measure" and S._key(x.segment) == S._key(seg.segment)]:
            state, words = _status(x, comparison)
            big = share >= 0.15
            out.append(Call("Operating measure", f"{seg.segment}: {x.item}", f"segment is {_share_text(share)} of "
                            "revenue", "reported every year", words,
                            ("Use it as a driver" if big else "Not needed") + (" ✓" if (state == "own") == big else ""),
                            ("a big segment: building revenue from volume x price makes the projection easier to "
                             "check" if big else "a small segment: one growth rate is enough"),
                            (state == "own") == big))

    corp = [x for x in h.lines if S._key(x.segment) == S._key(S.CORPORATE) and x.kind == "cost"
            and any(x.values.values())]
    if corp:
        rows = [ln for ln in comparison.links if ln.parts and all(S._key(p.segment) == S._key(S.CORPORATE)
                                                                     for p, _ in ln.parts)]
        modeled = [f"one row ('{ln.sheet}' row {ln.row}, {ln.label})" for ln in rows]
        out.append(Call("Corporate", "Corporate costs", "", ", ".join(x.item for x in corp[:4]),
                        modeled[0] if modeled else "not in the model",
                        "Keep it as one line" + (" ✓" if modeled else ""),
                        "head-office costs are small and do not follow either segment: one line is enough",
                        bool(modeled)))
    return out


def _call(kind: str, item: str, size: str, behaviour: str, state: str, words: str, split: bool, why: str) -> Call:
    if split:
        call, agrees = ("Keep it split ✓", True) if state == "own" else ("Split it out", False)
    elif state == "own":
        call, agrees = "Could be combined (optional)", False
    else:
        call, agrees = "Keep it together ✓", True
    return Call(kind, item, size, behaviour, words, call, why, agrees)
