"""Milestone 9 step c: the team's model against the segment numbers in the 10-Ks (engine/segments.py).

    compare(source, history, name) -> Comparison

Every row of the model is matched to a 10-K line by its actual-year numbers (not its name), in whatever units
the model uses ($000s, $ millions...). Then:
    DIFFERS   a matched row whose actual years differ from the 10-K
    MISSING   10-K segment lines no row uses (optional to add: keeping things consolidated is fine)
    BUILT     rows that add up several 10-K lines (or revenue less costs) and check out
    MATCHES   rows that match the 10-K in every actual year
    NOTES     restated years and add-up checks on the 10-K numbers themselves

The workbook is only read, never changed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations
from typing import Optional

from . import model_review as R
from .model_schedules import ours
from . import segments as S

DIFFERS = ("Actual years that differ from the 10-K",
           "Rows whose actual years should be the company's reported numbers, but are not.")
MISSING = ("In the 10-K but not in the model",
           "Numbers the company reports by segment that no row of the model uses. Add one only if it drives "
           "that segment; keeping costs consolidated is fine for a student model.")
BUILT = ("Rows built from several 10-K lines",
         "Rows that add up several reported lines (or take costs from revenue). The numbers check out.")
MATCHES = ("Rows that match the 10-K",
           "Rows whose actual years are the company's reported numbers. Nothing to change.")
NOTES = ("Notes on the 10-K numbers",
         "Checks on the filings themselves: years restated between 10-Ks, and segments that add up.")
GROUPS = (DIFFERS, MISSING, BUILT, MATCHES, NOTES)

SCALES = (1.0, 1e3, 1e6)
NEAR = 0.02                  # within 2%: the same line (a typo or a rounding difference is still the same line)
MAX_PARTS = 4
RATIO = re.compile(r"\bratios?\b|%|margin|percent|\bper\s+\$|multiple|\bx\b", re.I)   # not "integration"


@dataclass
class Finding(R.Finding):
    source: str = ""          # the 10-K page and quote, for the hover


@dataclass
class Comparison:
    name: str
    findings: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    years: list = field(default_factory=list)
    units: dict = field(default_factory=dict)        # {tab: "thousands"} as worked out from the matches
    scales: dict = field(default_factory=dict)       # {tab: 1000.0}: the model's numbers = the 10-K's x this
    links: list = field(default_factory=list)        # [Link]: which model row is which 10-K line(s)

    def by_group(self) -> list:
        return [(g, d, [f for f in self.findings if f.group == g]) for g, d in GROUPS]


@dataclass
class Link:
    """A model row and the 10-K line(s) it is: model value = scale x sign x (sum of sign_i x line_i)."""
    sheet: str
    row: int
    label: str
    cols: dict                # {year: column number}, every year on the row's block
    scale: float
    sign: int
    parts: list               # [(segments.Line, +1 or -1)]


@dataclass
class _Row:
    sheet: str
    row: int
    label: str
    cols: dict                # {year: column number}
    values: dict              # {year: number} for the years the 10-Ks give


# ------------------------------------------------------------------------------------------------ reading

def _rows(f, v, years: set) -> list:
    """Every row with at least two numbers in the 10-K years, read under its own block's year row."""
    out = []
    for ws in f.worksheets:
        if ours(ws):                                 # its past years are links to the rows already compared
            continue
        wv = v[ws.title]
        year_rows = R._year_rows(wv)
        if not year_rows:
            continue
        starts = sorted(year_rows)
        for r in range(starts[0] + 1, wv.max_row + 1):
            head = year_rows[max(s for s in starts if s < r)] if any(s < r for s in starts) else year_rows[starts[0]]
            cols = {y: c for c, (y, _) in head}
            if r in year_rows:
                continue
            vals = {y: R._num(wv.cell(r, c).value) for y, c in cols.items() if y in years}
            vals = {y: x for y, x in vals.items() if x is not None}
            if len(vals) < 2:
                continue
            label = R._label(wv, r, min(cols.values()))
            if all(float(x).is_integer() and 1990 <= x <= 2100 for x in vals.values()):
                continue                     # a row of years
            if label and not RATIO.search(label):
                out.append(_Row(ws.title, r, label, cols, vals))
    return out


def _unit(x: float) -> float:
    """The rounding of a reported number: whole numbers to 1, others to 0.01."""
    return 1.0 if float(x).is_integer() else 0.01


def _small(line: S.Line, history: Optional[S.History] = None) -> bool:
    """Lines that are zero or near it every year match anything: leave them out. Dollar lines under 1% of the
    company's revenue are too small to matter."""
    if line.kind == "measure":
        return all(x == 0 for x in line.values.values())
    total = next((x for x in (history.lines if history else []) if x.kind == "revenue"
                  and S._key(x.segment) == S._key(S.TOTAL)), None)
    floor = 0.01 * max(abs(v) for v in total.values.values()) if total and total.values else 5
    return all(abs(x) <= max(5, floor) for x in line.values.values())


def _lopsided(history: S.History) -> set:
    """Revenue splits where one part is over 90% of the segment (e.g. US vs rest of North America): splitting
    them out adds nothing, so they are not suggested."""
    out = set()
    for seg in [x for x in history.lines if x.kind == "revenue"]:
        parts = [x for x in history.lines if x.kind == "revenue_part" and S._key(x.segment) == S._key(seg.segment)
                 and ":" in x.item]
        for x in parts:
            shares = [x.values[y] / seg.values[y] for y in x.values if seg.values.get(y)]
            if shares and min(shares) >= 0.9:
                out.update(id(p) for p in parts)
    return out


def _fit(line_vals: dict, row: _Row) -> Optional[tuple]:
    """(scale, sign, near years, exact years) for the best scale, or None if the row is not this line."""
    best = None
    shared = [y for y in line_vals if y in row.values]
    if len(shared) < 2:
        return None
    for s in SCALES:
        for sign in (1, -1):
            near, exact = [], []
            for y in shared:
                want, got = line_vals[y] * s * sign, row.values[y]
                if abs(got - want) <= NEAR * abs(want) + 1e-9:
                    near.append(y)
                    if abs(got - want) <= 0.5 * _unit(line_vals[y]) * s * 1.0001 + 1e-9:
                        exact.append(y)
            if (len(near) >= 2 and len(near) >= 0.6 * len(shared) and len(exact) >= max(1, len(shared) / 2)
                    and any(line_vals[y] for y in exact)):
                key = (len(near), len(exact), sign)
                if best is None or key > best[0]:
                    best = (key, (s, sign, near, exact, shared))
    return best[1] if best else None


# ------------------------------------------------------------------------------------------------ wording

def _num(x: float, unit: float = 1.0) -> str:
    return f"{x:,.0f}" if unit >= 1 else f"{x:,.2f}"


def _model_num(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 100 or float(x).is_integer() else f"{x:,.2f}"


def _source(line: S.Line, years: list) -> str:
    seen, out = set(), []
    for y in years:
        doc, page, quote = line.sources.get(y, ("", None, ""))
        if (doc, page) in seen or not doc:
            continue
        seen.add((doc, page))
        out.append(f"{doc}{f', p.{page}' if page else ''}: \"{quote}\"")
    return " | ".join(out)


def _scale_words(s: float, units: str) -> str:
    if s == 1:
        return "in the same units as the 10-K"
    if "million" in units.lower():
        return "the model is in thousands, the 10-K in millions" if s == 1e3 else "the model is in dollars, the "             "10-K in millions"
    return f"the model's numbers are {s:,.0f} times the 10-K's"


def _name(line: S.Line) -> str:
    return line.item if S._key(line.segment) == S._key(S.TOTAL) else f"{line.segment}: {line.item}"


# ------------------------------------------------------------------------------------------------ compare

def compare(source, history: S.History, name: str = "") -> Comparison:
    res = Comparison(name or "model", years=list(history.years))
    try:
        f, v = R._load(source)
    except Exception as e:
        res.problems.append(f"Could not open the file as an Excel workbook ({type(e).__name__}).")
        return res
    lines = [ln for ln in history.lines if not _small(ln, history)]
    skip_missing = _lopsided(history)
    rows = _rows(f, v, set(history.years))

    # 1. each row to the line it is (by numbers), the best fit first
    fits = []
    for row in rows:
        for ln in lines:
            fit = _fit(ln.values, row)
            if fit:
                fits.append((len(fit[2]), len(fit[3]), row, ln, fit))
    fits.sort(key=lambda x: (x[0], x[1]), reverse=True)
    taken, used, scales = set(), set(), {}
    for _, _, row, ln, (s, sign, near, exact, shared) in fits:
        if (row.sheet, row.row) in taken:
            continue
        taken.add((row.sheet, row.row))
        used.add(id(ln))
        scales.setdefault(row.sheet, []).append(s)
        res.links.append(Link(row.sheet, row.row, row.label, row.cols, s, sign, [(ln, 1)]))
        _report(res, row, ln, s, sign, shared, exact, history)

    # 1b. totals typed as the segments without Corporate (off in every year Corporate has a number)
    for ln in [x for x in lines if S._key(x.segment) == S._key(S.TOTAL)]:
        corp = next((x for x in history.lines if S._key(x.segment) == S._key(S.CORPORATE)
                     and S._key(x.item) == S._key(ln.item) and x.kind == ln.kind), None)
        if corp is None or not any(corp.values.values()):
            continue
        segs_only = {y: v - corp.values[y] for y, v in ln.values.items() if y in corp.values}
        for row in rows:
            if (row.sheet, row.row) in taken:
                continue
            fit = _fit(segs_only, row)
            if fit and set(fit[3]) == set(fit[4]):
                s, sign, _, _, shared = fit
                taken.add((row.sheet, row.row))
                used.update((id(ln), id(corp)))
                scales.setdefault(row.sheet, []).append(s)
                res.links.append(Link(row.sheet, row.row, row.label, row.cols, s, sign, [(ln, 1), (corp, -1)]))
                off = sorted(y for y in shared if corp.values.get(y))
                what = "; ".join(f"{y}: the model has {_model_num(row.values[y])}, the 10-K says "
                                 f"{_num(ln.values[y], _unit(ln.values[y]))}" for y in off) + "."
                fix = ("The model adds up the segments but leaves out Corporate ("
                       + "; ".join(f"{_num(corp.values[y])} in {y}" for y in off) + "); the 10-K's total includes "
                       "it. Add Corporate's line, or note that the row is segments only.")
                res.findings.append(Finding(DIFFERS[0], row.sheet, _cells(row, off), row.label, what, fix,
                                            _source(ln, sorted(shared))))

    # 2. rows built from several lines, on tabs whose units are known
    unit = {t: max(set(ss), key=ss.count) for t, ss in scales.items()}
    res.units = {t: _scale_words(s, history.units) for t, s in unit.items()}
    res.scales = dict(unit)
    by_seg = {}
    for ln in history.lines:                     # small lines too (operating taxes, gains): rows add them in
        if all(x == 0 for x in ln.values.values()):
            continue
        if ln.kind in ("cost", "other", "revenue", "revenue_part") and S._key(ln.segment) != S._key(S.TOTAL):
            by_seg.setdefault(S._key(ln.segment), []).append(ln)
    for row in rows:
        if (row.sheet, row.row) in taken or row.sheet not in unit:
            continue
        built = _built(row, by_seg, unit[row.sheet])
        if built:
            parts, signs, years = built
            taken.add((row.sheet, row.row))
            used.update(id(p) for p in parts)
            res.links.append(Link(row.sheet, row.row, row.label, row.cols, unit[row.sheet], 1,
                                  list(zip(parts, signs))))
            words = " + ".join(("" if sg > 0 else "- ") + _name(p) for p, sg in zip(parts, signs)).replace("+ - ",
                                                                                                         "- ")
            res.findings.append(Finding(
                BUILT[0], row.sheet, _cells(row, years), row.label,
                f"Equals {words} in {_years(years)}.", "Nothing to change. Label the row so a reader sees what it "
                "adds up, if it does not say already.", _source(parts[0], years)))

    # 3. lines no row uses
    for ln in lines:
        if (id(ln) in used or id(ln) in skip_missing
                or S._key(ln.segment) == S._key(S.TOTAL) and ln.kind not in ("revenue", "profit")):
            continue
        ys = sorted(ln.values)
        vals = ", ".join(f"{y}: {_num(ln.values[y], _unit(ln.values[y]))}" for y in ys)
        res.findings.append(Finding(
            MISSING[0], "—", "—", _name(ln),
            f"The 10-K gives {ln.item} for {ln.segment if S._key(ln.segment) != S._key(S.TOTAL) else 'the company'}"
            f" ({ln.unit or history.units}): {vals}.",
            _missing_fix(ln), _source(ln, ys)))

    if not any(f.group in (DIFFERS[0], BUILT[0], MATCHES[0]) for f in res.findings):
        res.findings = []
        res.problems.append("None of the model's rows match the numbers in these 10-Ks. Check that the 10-Ks are "
                            "for the same company as the model, and that the model has the actual years typed in.")
    # 4. notes on the filings
    for p in history.problems:
        res.findings.append(Finding(NOTES[0], "—", "—", "10-K numbers", p, "Use the newer 10-K's number.", ""))
    for c in history.checks:
        res.findings.append(Finding(NOTES[0], "—", "—", "10-K numbers", c, "Nothing to change.", ""))
    order = {g: i for i, (g, _) in enumerate(GROUPS)}
    res.findings.sort(key=lambda x: order[x.group])
    return res


def _cells(row: _Row, years: list) -> str:
    from openpyxl.utils import get_column_letter
    return R._span([f"{get_column_letter(row.cols[y])}{row.row}" for y in sorted(years) if y in row.cols])


def _years(ys: list) -> str:
    ys = sorted(ys)
    return f"{ys[0]}-{ys[-1]}" if len(ys) > 2 and ys == list(range(ys[0], ys[-1] + 1)) else ", ".join(map(str, ys))


def _missing_fix(ln: S.Line) -> str:
    if ln.kind == "measure":
        return ("Optional: a volume or price measure like this can drive the segment's revenue "
                "(e.g. revenue = volume x price) instead of one growth rate.")
    if ln.kind == "profit":
        return "Optional: tie the model's segment profit to this, so the projected margins start from a real base."
    if ln.kind == "cost":
        return "Optional: only split this cost out if it moves differently from the segment's revenue."
    return "Optional: add it only if it changes how you would project the segment."


def _report(res: Comparison, row: _Row, ln: S.Line, s: float, sign: int, shared: list, exact: list,
            history: S.History) -> None:
    off = [y for y in shared if y not in exact]
    src = _source(ln, sorted(shared))
    if not off:
        res.findings.append(Finding(MATCHES[0], row.sheet, _cells(row, shared), row.label,
                                    f"Matches {_name(ln)} in {_years(shared)} ({_scale_words(s, history.units)}).",
                                    "Nothing to change.", src))
        return
    parts = []
    tiny = True
    for y in off:
        want = ln.values[y] * s * sign
        got = row.values[y]
        gap = abs(got - want) / s
        u = _unit(ln.values[y])
        tiny = tiny and gap <= 2 * u + 1e-9
        parts.append(f"{y}: the model has {_model_num(got)}, the 10-K says {_num(ln.values[y], u)}"
                     + (f" ({_model_num(want)} in the model's units)" if s != 1 else ""))
    what = "; ".join(parts) + "."
    rounding = _rounding(ln, history, off, row, s)
    corp = _without_corporate(ln, history, off, row, s)
    if corp:
        fix = (f"The model adds up the segments but leaves out Corporate ({corp}); the 10-K's total includes it. "
               "Add Corporate's line, or note that the row is segments only.")
    elif rounding:
        fix = ("Small, and only rounding: the model adds up the 10-K's rounded segment numbers. Type in the 10-K's "
               "total if the model should tie to the filing; otherwise leave it.")
    elif tiny:
        fix = ("Small, but the actual years should be the reported numbers: type in the 10-K's number (or find "
               "which input row is off).")
    else:
        fix = ("Type in the 10-K's number, or check the formula. If the model uses its own definition on purpose "
               "(e.g. leaving out gains on real estate sales), say so next to the row.")
    res.findings.append(Finding(DIFFERS[0], row.sheet, _cells(row, off), row.label, what, fix, src))


def _without_corporate(ln: S.Line, history: S.History, years: list, row: _Row, s: float) -> str:
    """'6 in 2023' when the model's total is the segments without Corporate's line."""
    if S._key(ln.segment) != S._key(S.TOTAL):
        return ""
    same = [x for x in history.lines if S._key(x.item) == S._key(ln.item) and x.kind == ln.kind]
    corp = next((x for x in same if S._key(x.segment) == S._key(S.CORPORATE)), None)
    segs = [x for x in same if S._key(x.segment) not in (S._key(S.TOTAL), S._key(S.CORPORATE))]
    if corp is None or not segs:
        return ""
    for y in years:
        got = [x.values[y] for x in segs if y in x.values]
        if not got or not corp.values.get(y) or abs(sum(got) * s - row.values[y]) > 0.5 * s * len(got):
            return ""
    return "; ".join(f"{_num(corp.values[y])} in {y}" for y in sorted(years))


def _rounding(ln: S.Line, history: S.History, years: list, row: _Row, s: float) -> bool:
    """A total off by rounding: the model's number is the sum of the 10-K's segment numbers."""
    if S._key(ln.segment) != S._key(S.TOTAL):
        return False
    parts = [x for x in history.lines if S._key(x.item) == S._key(ln.item) and x.kind == ln.kind
             and S._key(x.segment) != S._key(S.TOTAL)]
    for y in years:
        got = [x.values[y] for x in parts if y in x.values]
        if not got or abs(sum(got) * s - row.values[y]) > 0.5 * s * len(got):
            return False
    return True


def _built(row: _Row, by_seg: dict, s: float) -> Optional[tuple]:
    """(lines, signs, years): a sum of 2-4 of one segment's cost lines, or its revenue less 1-3 costs, matching
    the row exactly in at least 3 years."""
    for seg_lines in by_seg.values():
        costs = [x for x in seg_lines if x.kind in ("cost", "other")]
        revs = [x for x in seg_lines if x.kind == "revenue"]
        shapes = [(c, (1,) * len(c)) for k in range(2, MAX_PARTS + 1) for c in combinations(costs, k)]
        shapes += [((r,) + c, (1,) + (-1,) * len(c)) for r in revs for k in range(1, MAX_PARTS)
                   for c in combinations(costs, k)]
        best = None
        for parts, signs in shapes:
            ys = [y for y in row.values if all(y in p.values for p in parts)]
            if len(ys) < 3 or any(abs(row.values[y]) / s < 5 * len(parts) for y in ys):
                continue                     # too small for the rounding allowance to mean anything
            ok = all(abs(sum(sg * p.values[y] for p, sg in zip(parts, signs)) * s - row.values[y])
                     <= 0.5 * s * len(parts) + 1e-9 for y in ys)
            if ok and any(row.values[y] for y in ys) and (best is None or len(parts) < len(best[0])):
                best = (parts, signs, ys)
        if best:
            return best
    return None
