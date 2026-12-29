"""The simpler revenue and cost build, for when the 10-K's segment numbers aren't there: the whole company as one segment,
from the best income statement at hand (the 10-Ks read, else the one SEC publishes, else the model's own past years).

    history(statements, company, depreciation, one_line) -> segments.History or None
    from_model(source) -> Statements or None          the income statement and balance sheet in the model itself
    one_segment(h) -> bool                        the 10-Ks were read and give no segments to build from: the company is one
    add_reading(history, h) -> History            with the volumes, prices and revenue split read for the company as a whole
    embedded_depreciation(cik, statements) -> {year: D&A kept inside the cost lines}"""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from . import model_compare as C, model_review as R, sec_facts, segments as S, statements as T

NAME = "Whole company"
TOTAL_REVENUE = re.compile(r"^total\b.*\b(revenues?|sales)\b", re.I)
# not a running cost: hedges, gains on sales, a share of other companies' profit
NOT_RUNNING = re.compile(r"derivative|hedg|\bgains?\b|\(gain\)|equity (in|investment|method|income|\(?earnings)|"
                         r"non-?operating|unconsolidated|affiliates", re.I)
OPERATING = re.compile(r"(\(?(loss|income)\)? ?/? ?)*(from operations|operating (income|profit|loss|earnings))|^operating income|EBIT\b", re.I)
DNA = ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"]


def _source(st: T.Statements, y: int, lines: list, words: str) -> tuple:
    src = next((x.sources[y] for x in lines if y in x.sources), ("", None, ""))
    return (src[0], src[1], words if len(lines) > 1 else src[2])


def _sum(lines: list) -> dict:
    """Added up in the years every line's reported years allow: a year none of them has is left out."""
    return {y: sum(x.values.get(y) or 0.0 for x in lines) for y in sorted({y for x in lines for y in x.values})}


def history(st: Optional[T.Statements], company: str = "", depreciation: Optional[dict] = None,
            one_line: bool = False) -> Optional[S.History]:
    """The company as one segment, or None when there is no revenue. one_line: total revenue only, no split."""
    if st is None:
        return None
    lines = st.of(T.IS)
    revenue = [x for x in lines if x.role == "revenue" and x.values]
    total = next((x for x in lines if x.role == "subtotal" and TOTAL_REVENUE.search(x.item)
                  and not re.search(r"cost|expense", x.item, re.I) and x.values), None)
    if total is None and not revenue:
        return None
    top = {y: v for y, v in (dict(total.values) if total else _sum(revenue)).items() if v}
    if not top:
        return None
    years = sorted(top)
    src = {y: _source(st, y, [total] if total else revenue, "the revenue lines added up") for y in years}
    out = [S.Line(NAME, "Revenue", "revenue", st.units, dict(top), dict(src)),
           S.Line(S.TOTAL, "Revenue", "revenue", st.units, dict(top), dict(src))]
    parts = [x for x in revenue if all(y in x.values for y in years)
             and abs(x.values[years[-1]]) >= 0.02 * abs(top[years[-1]])]
    if not one_line and len(parts) >= 2 and all(
            abs(sum(x.values[y] for x in revenue if y in x.values) - top[y]) <= 0.02 * abs(top[y]) for y in years):
        rest = [x for x in revenue if x not in parts]
        for x in parts:
            out.append(S.Line(NAME, f"Revenue: {x.item}", "revenue_part", st.units, dict(x.values), dict(x.sources)))
        if rest:
            vals = {y: v for y, v in _sum(rest).items() if y in top}
            out.append(S.Line(NAME, "Revenue: Other (smaller lines)", "revenue_part", st.units,
                              {y: vals.get(y, 0.0) for y in years},
                              {y: _source(st, y, rest, "the smaller lines added up") for y in years}))
    stop = next((x.order for x in lines if x.role == "subtotal" and OPERATING.search(x.item)),
                next((x.order for x in lines if x.role in ("interest", "tax")), None))
    costs = [x for x in lines if x.role == "operating_cost" and x.values and (stop is None or x.order < stop)
             and not NOT_RUNNING.search(x.item)]
    sign = -1.0 if sum(sum(x.values.values()) for x in costs) < 0 else 1.0          # some 10-Ks print costs in brackets
    costs = [S.Line(NAME, x.item, "cost", st.units, {y: sign * v for y, v in x.values.items() if y in top},
                    dict(x.sources)) for x in costs]
    costs = [x for x in costs if x.values]
    dna = [x for x in lines if x.role == "d_and_a" and x.values and (stop is None or x.order < stop)]
    dna_ = {y: abs(v) for y, v in _sum(dna).items() if y in top}
    inside = {y: v for y, v in (depreciation or {}).items() if y in top and v > 0}
    if inside and costs:
        big = max(costs, key=lambda x: abs(x.values.get(max(x.values), 0.0)))
        if all(y in inside and big.values[y] > inside[y] for y in big.values):          # every year, or its trend breaks
            for y in big.values:
                big.values[y] -= inside[y]
                doc, page, quote = big.sources.get(y, ("", None, ""))
                big.sources[y] = (doc, page, f"{quote} (less {inside[y]:,.0f} of depreciation and amortization inside it)")
                dna_[y] = dna_.get(y, 0.0) + inside[y]
            big.item += " (without D&A)"
    out += costs
    income = next((x for x in lines if x.role == "subtotal" and OPERATING.search(x.item) and x.values), None)

    def whole(y):
        """Whether the year's costs are all here: every line has a number, or (a line was renamed, or is new) those that have one
        lead to the reported operating income."""
        if all(y in x.values for x in costs):
            return True
        left = top[y] - sum(x.values.get(y, 0.0) for x in costs) - dna_.get(y, 0.0)
        return income is not None and y in income.values and abs(left - income.values[y]) <= 0.02 * abs(top[y])

    if costs:
        out.append(S.Line(NAME, "Adjusted EBITDA", "profit", st.units,
                          {y: top[y] - sum(x.values.get(y, 0.0) for x in costs) for y in years if whole(y)},
                          {y: _source(st, y, costs + costs, "revenue less the running costs listed here") for y in years}))
    if dna_:
        out.append(S.Line(NAME, "Depreciation and amortization", "other", st.units, dna_,
                          {y: _source(st, y, dna or lines, "depreciation and amortization") for y in dna_}))
    return S.History(company, st.units, years, [NAME], out,
                     descriptions={NAME: "The company as a whole: its segment numbers were not available."}, whole=True)


def quarter_depreciation(cik, year_end: str, quarter_end: str, fetch: bool = True) -> dict:
    """{year: D&A in dollars} of the cash flow statement for the months since year_end, this year and last; {} when either is
    not known."""
    facts, _ = sec_facts.load(cik, fetch=fetch)
    if facts is None:
        return {}
    start, end, out = dt.date.fromisoformat(year_end[:10]) + dt.timedelta(days=1), dt.date.fromisoformat(quarter_end[:10]), {}
    for back in (0, 1):
        a, b = (x - dt.timedelta(days=364 * back) for x in (start, end))
        got = facts.duration(DNA, a.isoformat(), b.isoformat(), slack=12)
        if got is not None:
            out[end.year - back] = got.value
    return out if len(out) == 2 else {}


def from_model(source) -> Optional[T.Statements]:
    """The model's own past years, when no filing can be reached. The team types costs as negatives: history() turns them."""
    f, v = R._load(source)
    today = dt.date.today().year
    rows = C._rows(f, v, set(range(today - 8, today)))
    main = T._main_rows(rows)
    if not main[T.IS]:
        return None
    lines = []
    for statement in (T.IS, T.BS):
        for n, r in enumerate(main[statement]):
            name = T._plain(r.label)
            role = T._name_role(name, "", statement)
            if re.match(r"EBIT|pre-?tax|gross profit|operating (profit|income)", name, re.I):
                role = "subtotal"
            years = sorted(r.values)[-5:]
            lines.append(T.Line(statement, name, role, {y: r.values[y] for y in years},
                                {y: ("your model", None, f"'{r.sheet}' row {r.row}, {r.label}") for y in years}, n))
    return T.Statements("the model's units", sorted({y for x in lines for y in x.values}), lines)


def embedded_depreciation(cik, st: T.Statements, fetch: bool = True) -> dict:
    """D&A the income statement keeps inside its cost lines: the cash flow statement's total less the lines it shows."""
    facts, _ = sec_facts.load(cik, fetch=fetch)
    if facts is None:
        return {}
    shown, out = [x for x in st.of(T.IS) if x.role == "d_and_a"], {}
    k = 1e6 if "million" in st.units.lower() else 1e3 if "thousand" in st.units.lower() else 1.0
    for end in facts.year_ends(5):
        got, y = facts.annual(DNA, end), int(sec_facts.fiscal_end(end)[:4])
        if got is not None:
            left = got.value / k - sum(abs(x.values.get(y) or 0.0) for x in shown)
            if left > 0.05 * got.value / k:
                out[y] = left
    return out


def one_segment(h: Optional[S.History]) -> bool:
    """The 10-Ks name one segment or none (OpenText): reading them again can't give more."""
    return h is not None and len({S._key(s) for s in h.segments} - {S._key(S.TOTAL), S._key(S.CORPORATE)}) < 2


def more_detail(whole: S.History, h: S.History) -> bool:
    """Whether a one-segment company's income statement gives more lines to build from than the reading of its segment."""
    def lines(x, kind):
        return len([i for i in x.lines if i.kind == kind and S._key(i.segment) not in (S._key(S.TOTAL), S._key(S.CORPORATE))])
    return one_segment(h) and (lines(h, "revenue_part") < 2 <= lines(whole, "revenue_part") or lines(h, "cost") < 2 <= lines(whole, "cost"))


def add_reading(whole: S.History, h: Optional[S.History]) -> S.History:
    """The whole company's history with what the AI read for it beside the income statement: volumes, prices, a business bought,
    its picks of price indexes, and a split of revenue when the income statement gives none."""
    if not one_segment(h):
        return whole
    names = {S._key(s) for s in h.segments} | {S._key(S.TOTAL)}
    mine = [x for x in h.lines if S._key(x.segment) in names]
    kinds = {"measure", "change", "acquired"} | (set() if any(x.kind == "revenue_part" for x in whole.lines) else {"revenue_part"})
    for x in mine:
        if x.kind in kinds:
            of = "" if S._key(x.of) in names else x.of
            whole.lines.append(S.Line(NAME, x.item, x.kind, x.unit, dict(x.values), dict(x.sources), of, x.months, basis=x.basis))
    for (seg, piece), sid in h.price_series.items():
        if seg in names:
            whole.price_series.setdefault((S._key(NAME), "" if piece in names else piece), sid)
    whole.descriptions = {NAME: v for k, v in h.descriptions.items() if S._key(k) in names}
    return whole
