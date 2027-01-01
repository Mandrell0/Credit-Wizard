"""How each number of the Revenue and Cost build tables was made, for its hover: the numbers used, then the result.

Projected years follow the same formulas as the Excel download (Row.f, see build_excel). Past years are the 10-K's own numbers, with their
page, or the division or sum they were worked out with. The steps are worked out again here: when they do not give the number in the
table, no math is shown, so a hover can never show steps that do not add up."""
import math
import re
from dataclasses import dataclass, field

from . import segment_build as B


@dataclass
class Step:
    """One number (or a few that belong together) and what is done with it, from left to right."""
    op: str                                  # "", "+", "−", "×" or "÷"
    value: float
    words: list                              # [(text, bold)]
    name: str = ""
    cells: object = None                     # (cell of (row, year)) -> the same number in Excel, or None when no cell has it


@dataclass
class Explained:
    """steps: the math. says: words instead of it (a source, an input). notes: [[(text, bold)]] under the math."""
    steps: list = field(default_factory=list)
    says: str = ""
    notes: list = field(default_factory=list)

    def value(self):
        out = None
        for s in self.steps:
            if out is None:
                out = -s.value if s.op == "−" else s.value
            else:
                out = {"+": out + s.value, "−": out - s.value, "×": out * s.value}[s.op] if s.op != "÷" else out / s.value
        return out


def formula(steps: list, cell) -> str:
    """The steps as an Excel formula, or "" when one of them is in no cell. cell: (row, year) -> its address."""
    out, loose = "", False                           # loose: a sum so far, which × and ÷ would split
    for s in steps:
        if s.cells is None:
            return ""
        x = s.cells(cell)
        if s.op in ("×", "÷"):
            out, loose = (f"({out})" if loose else out) + {"×": "*", "÷": "/"}[s.op] + x, False
        else:
            less = re.fullmatch(r"\(-([^()]+)\)", x)      # less a cost shown as a negative: the cost added
            op, x = ("+", less[1]) if s.op == "−" and less else (s.op, x)
            loose = bool(out) or op == "−"
            out += {"": "", "+": "+" if out else "", "−": "-"}[op] + x
    return "=" + out


def number(v: float, unit: str = "", money: str = "") -> str:
    """A number of the math: with enough digits to check it by hand."""
    if v < 0:
        return "−" + number(-v, unit, money)
    if unit == "%":
        return f"{v * 100:.2f}%"
    if unit == money and abs(v) >= 1000 or abs(v) >= 10000:
        return f"{v:,.0f}"
    if abs(v) >= 100:
        return (f"{v:,.1f}".removesuffix(".0") if unit == money else f"{v:,.2f}".removesuffix(".00"))
    return f"{v:,.2f}" if abs(v) >= 1 or v == 0 else f"{v:.4g}"


def _lines(x, out: list, seen: set, depth: int = 0) -> list:
    """Every line read from a document that is somewhere in a segment's plan."""
    if id(x) in seen or depth > 6:
        return out
    seen.add(id(x))
    if isinstance(x, dict):
        for v in x.values():
            _lines(v, out, seen, depth + 1)
    elif isinstance(x, (list, tuple)):
        for v in x:
            _lines(v, out, seen, depth + 1)
    elif isinstance(getattr(x, "sources", None), dict) and isinstance(getattr(x, "values", None), dict):
        out.append(x)
    return out


class Table:
    """One build table. a: the Analysis or Costs; s: its segment; edits: {input key: {year: value}} typed by the user.
    revenue: the Analysis behind a Cost build, for the pages of its revenue."""

    def __init__(self, a, s, edits: dict = None, revenue=None):
        self.a, self.s, self.edits, self.money = a, s, edits or {}, a.units
        self.last = a.actual[-1] if a.actual else 0
        self.inputs = {i.key: i for i in s.inputs}
        self.read = {}                        # {source as shown: [the lines read there]}
        plans = [[x.plan, getattr(x, "lines", [])] for x in [s, *a.segments, *(revenue.segments if revenue is not None else [])]]
        for ln in _lines([plans, getattr(a, "reported", None)], [], set()):
            if ln.sources:
                self.read.setdefault(B._src(ln), []).append(ln)
        self.parent = {}                      # id(row) -> the row that multiplies it
        for r in s.rows:
            f = r.f or ("",)
            for x in (f[1] if f[0] == "chain" else f[2] if f[0] == "chain_from" else f[2:3] if f[0] in ("mul", "nmul") else ()):
                self.parent.setdefault(id(x), r)

    # -------------------------------------------------------------------------------------------- the pieces of a step
    def n(self, row, y) -> tuple:
        return (number(row.values[y], row.unit, self.money), True)

    def of(self, op, row, y, sign: int = 1, name: str = "") -> Step:
        v = sign * row.values[y]
        return Step(op, v, [(number(v, row.unit, self.money), True)], name or row.name,
                    lambda cell: cell(row, y) if sign == 1 else f"(-{cell(row, y)})" if op else f"-{cell(row, y)}")

    def ratio(self, row, y, op: str = "×", base=None) -> Step:
        base = y - 1 if base is None else base
        return Step(op, row.values[y] / row.values[base], [("(", False), self.n(row, y), (" ÷ ", False), self.n(row, base), (")", False)],
                    f"{row.name}, {y} ÷ {base}", lambda cell: f"({cell(row, y)}/{cell(row, base)})")

    def rate(self, v: float, name: str, less: bool = False) -> Step:
        """× (1 + 3.00%), or × (1 − 3.00%)."""
        minus = (v < 0) != less
        return Step("×", 1 - v if less else 1 + v, [("(1 − " if minus else "(1 + ", False), (f"{abs(v) * 100:.2f}%", True), (")", False)], name)

    def before(self, row, y) -> Step:
        return self.of("", row, y - 1, name=f"{row.name} in {y - 1}")

    # -------------------------------------------------------------------------------------------- one cell
    def explain(self, row, y):
        """Explained, or None when there is nothing to say."""
        v = row.values.get(y)
        if v is None:
            return None
        for way in ((self._math, self._projected) if y not in self.a.actual else (self._math, self._past_first, self._source, self._past)):
            try:
                got = way(row, y)
            except (KeyError, TypeError, ZeroDivisionError, AttributeError, IndexError, StopIteration):       # a year or line that is not there
                got = None
            if got is None:
                continue
            if got.steps:
                x = got.value()
                if not math.isfinite(x) or abs(x - v) > 1e-6 * max(1.0, abs(v)):
                    continue
            return got
        return self._words(row, y)

    def _words(self, row, y):
        if y in self.a.actual:
            return Explained(says="From " + row.source.replace(", p.None", "")) if row.source else Explained(says="Worked out from the 10-Ks.")
        if row.input_key in self.inputs:
            return Explained(says="Typed by you." if y in self.edits.get(row.input_key, {}) else "An input the app chose: see Why these numbers.")
        return Explained(says=row.note[0].upper() + row.note[1:] + ".") if row.note else None

    def _source(self, row, y):
        if not row.source:
            return None
        got = [x for x in self.read.get(row.source, []) if y in x.sources]
        if got:
            ln = min(got, key=lambda x: abs(abs(x.values.get(y) or 0) - abs(row.values[y])))
            doc, page, quote = ln.sources[y]
            at = f" ({page})" if str(page).startswith("http") else f", p.{page}" if page else ""         # (SEC's own data has no page)
            return Explained(says=f"From {doc}{at}: \"{quote}\"")
        text = row.source.replace(", p.None", "")
        return Explained(says=f"From {text}" + ("" if y == self.last or ", p." not in text else " (the page of the latest year)"))

    # -------------------------------------------------------------------------------------------- math that is not in the Excel file
    def _math(self, row, y):
        m = getattr(row, "math", None)
        if not m:
            return None
        kind, ahead = m[0], y not in self.a.actual
        if kind in ("says", "parts"):                    # where a past price comes from, when the volume is what was worked out
            return None if ahead or row.source else Explained(says=m[1]) if kind == "says" else self._from_parts(row, y)
        if kind == "sum" and (ahead or not row.source):
            return self._sum(m[1], y)
        if kind == "after_deals" and ahead:              # a cost that does not follow revenue by itself
            k = m[1].get(y, 1.0)
            if k == 1.0:
                return None
            v = row.values[y] / k
            return Explained([Step("", v, [(number(v, row.unit, self.money), True)], f"{row.name} before the deals"),
                              Step("×", k, [(f"{k:.4f}", True)], "revenue after the deals ÷ before")])
        if kind == "part" and ahead:                     # a sale of a share of the segment
            return Explained([self.of("", m[1], y), Step("×", m[2][y], [(number(m[2][y], "%"), True)], "share bought or sold")])
        if kind == "margin_gap" and ahead:
            _, amounts, own, its = m
            return Explained([Step("−", amounts[y], [(number(amounts[y], self.money, self.money), True)], "its revenue"),
                              Step("×", own - its, [("(", False), (f"{own * 100:.2f}%", True), (" − ", False), (f"{its * 100:.2f}%", True), (")", False)],
                                   "the segment's margin less its own")])
        if kind == "rest_of_total":                      # the reported total less the segments
            _, rows, total, share = m
            if ahead:
                k = share / (1 - share)
                v = sum(r.values.get(y) or 0.0 for r in rows)
                return Explained([Step("", v, [(number(v, self.money, self.money), True)], "the segments' revenue added up"),
                                  Step("×", k, [(number(k, "%"), True)], f"its {self.last} share of them")])
            return Explained([self.of("", total, y, name="the company's reported total")] + [self.of("−", r, y) for r in rows if r.values.get(y)])
        return self._always(row, m, y)

    def _sum(self, rows: list, y):
        there = [r for r in rows if r.values.get(y)]
        return Explained([self.of("" if k == 0 else "+" if r.values[y] >= 0 else "−", r, y, 1 if k == 0 or r.values[y] >= 0 else -1)
                          for k, r in enumerate(there)]) if there else None

    def _always(self, row, f, y):
        """The formulas that hold in every year: growth, margins, shares, and the segment's revenue on top of its costs."""
        kind = f[0]
        if kind == "growth":
            return Explained([self.of("", f[1], y, name=f"{f[1].name} in {y}"), self.of("÷", f[1], y - 1, name=f"{f[1].name} in {y - 1}"),
                              Step("−", 1.0, [("1", False)], cells=lambda cell: "1")])
        if kind in ("div", "share"):
            return Explained([self.of("", f[1], y, -1 if kind == "share" else 1), self.of("÷", f[2], y)])
        if kind == "or":
            e, da, rev = f[1], f[2], f[3]
            cost = rev.values[y] - e.values[y] + da.values[y]
            return Explained([Step("", cost, [("(", False), self.n(rev, y), (" − ", False), self.n(e, y), (" + ", False), self.n(da, y), (")", False)],
                                   f"{rev.name} − {e.name} + {da.name}"), self.of("÷", rev, y)])
        if kind == "ref" and f[1] is not None and f[1] is not row:
            return self.elsewhere(f[1], y)
        return None

    def elsewhere(self, row, y):
        """The math of a line of another table (a segment's revenue in the Cost build)."""
        other = Table(self.a, B.Segment("", "", "", [], rows=[row]))
        other.read = self.read
        got = other.explain(row, y)
        return got if got is not None and (got.steps or y in self.a.actual) else None

    # -------------------------------------------------------------------------------------------- projected years
    def staffed(self, volume: tuple) -> tuple:
        """(the volume, the volume the staff is sized for), as cost_build._staffed does it."""
        _, count, days, flex = volume
        vol = {y: v * (days.values.get(y, 1.0) if days else 1.0) for y, v in count.values.items() if v}
        out = {self.last: vol.get(self.last)}
        for y in self.a.projected:
            v, was, kept = vol[y], vol[y - 1], out[y - 1]
            out[y] = kept + (flex.values[y] if flex else 1.0) * (v - was) if v < was else max(kept, v)
        return vol, out

    def volume_growth(self, pairs: list, y) -> tuple:
        """(growth as a factor, [the words of each line's part]) of a volume index."""
        from . import cost_build
        got = [x for x in pairs if x[0].values.get(y - 1)]
        base = sum(r.values[y - 1] for r, *_ in got)
        g = sum(r.values[y - 1] * cost_build.volume_growth(r, v, p, y) for r, v, p in got) / base
        if y == self.last:                               # a business bought this year: its volume is new
            g *= sum(r.values.get(y) or 0 for r, *_ in pairs) / sum(r.values.get(y) or 0 for r, *_ in got)
        return g, [[self.n(r, y - 1), (f" {r.name}: ", False)] + (
            [self.n(v, y), (" ÷ ", False), self.n(v, y - 1), (f" {v.name}", False)] if v is not None else
            [self.n(r, y), (" ÷ ", False), self.n(r, y - 1), (" revenue, ÷ (1 + ", False), self.n(p, y), (" price growth)", False)]) for r, v, p in got]

    def growth_cells(self, pairs: list, y, cell) -> str:
        """volume_growth as an Excel expression."""
        got = [x for x in pairs if x[0].values.get(y - 1)]
        top = "+".join(f"{cell(r, y - 1)}*{cell(v, y)}/{cell(v, y - 1)}" if v is not None else f"{cell(r, y)}/(1+{cell(p, y)})" for r, v, p in got)
        out = f"(({top})/({'+'.join(cell(r, y - 1) for r, *_ in got)})"
        if y == self.last and len(got) < len(pairs):
            out += f"*({'+'.join(cell(r, y) for r, *_ in pairs if r.values.get(y))})/({'+'.join(cell(r, y) for r, *_ in got if r.values.get(y))})"
        return out + ")"

    def _projected(self, row, y):
        f = row.f
        if not f:
            return None
        got, kind = self._always(row, f, y), f[0]
        if got is not None:
            return got
        if kind == "grow":
            typed = y in self.edits.get(row.input_key, {})
            return Explained([self.before(row, y), self.rate(f[1][y], "growth you typed" if typed else "growth the app chose")])
        if kind == "chain":
            return Explained([self.before(row, y)] + [self.ratio(r, y) for r in f[1]])
        if kind == "chain_from":
            first = y == self.a.projected[0]
            start = Step("", f[1], [(number(f[1], self.money, self.money), True)], f"{self.last} revenue as volume × price gives it") if first else self.before(row, y)
            return Explained([start] + [self.ratio(r, y) for r in f[2]])
        if kind == "vindex":
            if len(f[1]) == 1 and f[1][0][1] is not None:
                return Explained([self.before(row, y), self.ratio(f[1][0][1], y)])
            g, notes = self.volume_growth(f[1], y)
            return Explained([self.before(row, y), Step("×", g, [(f"{g:.4f}", True)], f"volume growth of each line, weighted by its {y - 1} revenue")],
                             notes=notes)
        if kind == "unit":
            _, rate, index, follow = f
            steps = [self.before(row, y), self.rate(rate.values[y], rate.name)]
            if follow is None:
                return Explained(steps + [self.ratio(index, y)])
            g, k = index.values[y] / index.values[y - 1], follow.values[y]
            return Explained(steps + [Step("×", 1 + k * (g - 1), [("(1 + ", False), (f"{k * 100:.0f}%", True), (" × (", False), self.n(index, y), (" ÷ ", False),
                                                                self.n(index, y - 1), (" − 1))", False)], f"{follow.name}, × volume growth")])
        if kind == "split":
            _, rate, follow, rev = f
            k, i, g = follow.values[y], rate.values[y], rev.values[y] / rev.values[y - 1]
            return Explained([self.before(row, y), Step("×", (1 - k) * (1 + i) + k * g, [
                ("(", False), (f"{(1 - k) * 100:.0f}%", True), (" × (1 + ", False), (f"{i * 100:.2f}%", True), (") + ", False), (f"{k * 100:.0f}%", True), (" × ", False),
                self.n(rev, y), (" ÷ ", False), self.n(rev, y - 1), (")", False)], "the fixed part with inflation + the rest with revenue")])
        if kind in ("mul", "nmul"):
            return Explained([self.of("−" if kind == "nmul" else "", f[1], y), self.of("×", f[2], y)])
        if kind == "sum":
            return self._sum(f[1], y)
        if kind == "times":
            return Explained([self.of("", f[1], y), Step("×", f[2], [(number(f[2], "%"), True)], "share of revenue, held")])
        if kind == "const":
            from . import cost_build
            past = cost_build.same_kind({p: row.values[p] for p in self.a.actual if row.values.get(p) is not None})
            return Explained([self.of("" if k == 0 else "+", row, p, name=f"in {p}") for k, p in enumerate(past)]
                             + [Step("÷", float(len(past)), [(str(len(past)), True)], "years: the average")]) if len(past) > 1 else None
        if kind == "salary":
            _, wage, prod, volume = f
            _, staff = self.staffed(volume)
            steps = [self.before(row, y), self.rate(wage.values[y], wage.name)]
            if staff[y - 1]:
                steps.append(Step("×", staff[y] / staff[y - 1], [("(", False), (number(staff[y]), True), (" ÷ ", False), (number(staff[y - 1]), True),
                                                                 (")", False)], f"volume staffed for, {y} ÷ {y - 1}"))
            return Explained(steps + [self.rate(prod.values[y], prod.name, less=True)])
        if kind == "staffed_gap":
            vol, staff = self.staffed(f[1])
            return Explained([Step("", staff[y], [(number(staff[y]), True)], "volume staffed for"), Step("÷", vol[y], [(number(vol[y]), True)], "actual volume"),
                              Step("−", 1.0, [("1", False)])])
        if kind == "ebitda":
            _, rev, total, other, how = f
            steps = ([self.of("", rev, y)] if rev else []) + [self.of("−", total, y, -1)]            # the costs are shown as negatives
            if other is not None and other.values.get(y):
                v = other.values[y]
                steps.append(self.of("+" if v >= 0 else "−", other, y, 1 if v >= 0 else -1))
            elif other is None and how and how[-1]:
                v = how[2] * how[1].values[y] if how[0] == "times" else how[1]
                steps.append(Step("−", v, [(number(v, self.money, self.money), True)], "other adjustments, too small for a line"))
            return Explained(steps)
        return None

    # -------------------------------------------------------------------------------------------- past years
    def _past_first(self, row, y):
        """What is math in a past year even when the line has a page: a sum, a margin, a profit with its D&A added back."""
        f = row.f or ("",)
        got = self._always(row, f, y)
        if got is not None:
            return got
        parts = [p for p in self._folded(row, y)]
        if parts:
            return Explained([Step("" if k == 0 else "+" if v >= 0 else "−", v if k == 0 else abs(v), [(number(v if k == 0 else abs(v), self.money, self.money), True)], name)
                              for k, (name, v) in enumerate(parts)])
        if f[0] == "sum":
            got = self._sum(f[1], y)
            if got is not None and abs(got.value() - row.values[y]) > 1e-6 * max(1.0, abs(row.values[y])):       # without a line that has ended
                got = self._sum([r for r in f[1] if any(p in r.values for p in self.a.projected)], y)
            if row.source and any(not r.source and r.kind == "calc" for r in f[1]):       # the 10-K gives the total; a part is worked out from it
                return None
            return got
        up = self.parent.get(id(row))
        if up is not None and up.f[0] in ("mul", "nmul"):    # a share: its line ÷ what it is a share of
            return Explained([self.of("", up, y, -1 if up.f[0] == "nmul" else 1), self.of("÷", up.f[1], y)])
        da = self.s.plan.get("da")
        if f[0] == "ebitda":
            if not row.source:
                return self._projected(row, y)
            if da is not None and any(getattr(ln, "item", "") == self._da_inside() or self._da_inside() in (getattr(ln, "parts", None) or [])
                                      for ln, _ in self.s.lines) and y in da.values:
                v = row.values[y] - da.values[y]
                got = self._source(row, y)
                return Explained([Step("", v, [(number(v, self.money, self.money), True)], "the segment's profit in the 10-K"),
                                  Step("+", da.values[y], [(number(da.values[y], self.money, self.money), True)], "depreciation and amortization, added back")],
                                 notes=[[(got.says, False)]] if got else [])
        return None

    @staticmethod
    def _da_inside() -> str:
        from . import cost_build
        return cost_build.DA_INSIDE

    def _folded(self, row, y) -> list:
        """[(line, amount)] a combined line of the simple Cost build is made of, with the signs of the table."""
        detail = getattr(self.a, "detail", None)
        names = next((ln.parts for ln, _ in getattr(self.s, "lines", []) if ln.item == row.name and len(getattr(ln, "parts", None) or []) > 1), None)
        seg = next((x for x in detail.segments if x.name == self.s.name), None) if detail is not None and names else None
        return [(n, -seg.costs[n][y]) for n in names if seg.costs[n].get(y)] if seg is not None else []

    def _past(self, row, y):
        """A past number with no page of its own: worked out from the ones that have one."""
        f, up = row.f or ("",), self.parent.get(id(row))
        if row.input_key.endswith(("|unit", "|wage")):       # how much the cost of one unit grew
            cost = next(r for r in self.s.rows if r.f and r.f[0] in ("unit", "salary") and r.f[1] is row)
            if cost.f[0] == "unit":
                vol, what = cost.f[2].values, cost.f[2].name
            else:
                vol, what = self.staffed(cost.f[3])[0], "volume"
            size = lambda cell, p: cell(cost.f[2], p) if cost.f[0] == "unit" else cell(cost.f[3], p)
            one = lambda p, op: Step(op, -cost.values[p] / vol[p], [("(", False), (number(-cost.values[p], self.money, self.money), True), (" ÷ ", False),
                                                                    (number(vol[p]), True), (")", False)], f"{cost.name} ÷ {what.lower()} in {p}",
                                         lambda cell: f"({cell(cost, p)}/{size(cell, p)})")
            return Explained([one(y, ""), one(y - 1, "÷"), Step("−", 1.0, [("1", False)], cells=lambda cell: "1")])
        if f[0] == "vindex":
            if y == self.last:
                return Explained(says=f"{y} is set to 100; the other years are measured against it.")
            g, notes = self.volume_growth(f[1], y + 1)
            return Explained([self.of("", row, y + 1, name=f"{row.name} in {y + 1}"), Step("÷", g, [(f"{g:.4f}", True)], f"volume growth in {y + 1}",
                                   lambda cell: self.growth_cells(f[1], y + 1, cell))],
                             notes=notes if len(f[1]) > 1 or y + 1 < self.last else [])
        eb = next((r for r in self.s.rows if r.f and r.f[0] == "ebitda" and r.f[3] is row), None)
        if eb is not None:                                   # other adjustments: what the reported EBITDA leaves over
            rev, total = eb.f[1], eb.f[2]
            return Explained([self.of("", eb, y)] + ([self.of("−", rev, y)] if rev else []) + [self.of("+", total, y, -1)])
        whole = next((r for r in self.s.rows if r.source and r.f and r.f[0] == "sum" and any(x is row for x in r.f[1])), None)
        if whole is not None and f[0] != "ebitda":           # what is left of a total the 10-K gives
            return Explained([self.of("", whole, y)] + [self.of("−", r, y) for r in whole.f[1] if r is not row and r.values.get(y)])
        if up is not None and up.values.get(y):
            rest = [r for r in (up.f[1] if up.f[0] == "chain" else up.f[2]) if r is not row]
            got = self._divided(row, up, rest, y)
            if got is not None:
                return got
        return self._from_parts(row, y) if f[0] == "chain" else None

    def _from_parts(self, row, y):
        """A past number that two others make, against the last year."""
        if y == self.last:
            return Explained(says=f"{y} is set to 100; the other years are measured against it.") if abs(row.values[y] - 100) < 1e-6 else None
        return Explained([self.of("", row, self.last, name=f"{row.name} in {self.last}")] + [self.ratio(r, y, base=self.last) for r in row.f[1]])

    def _divided(self, row, up, rest: list, y):
        """up ÷ rest: straight when only the units differ (a price in $), or against the last year (an index)."""
        k = row.values[y] / up.values[y]
        for r in rest:
            k *= r.values[y]
        steps = [self.of("", up, y)] + [self.of("÷", r, y) for r in rest]
        p = round(math.log10(k)) if k > 0 else 0
        if k > 0 and abs(k / 10.0 ** p - 1) < 1e-6:
            if p:
                steps.append(Step("×" if p > 0 else "÷", 10.0 ** abs(p), [(f"{10 ** abs(p):,}", True)], "to match the units",
                                  lambda cell: str(10 ** abs(p))))
            return Explained(steps)
        if y == self.last:
            return Explained(says=f"{y} is set to 100; the other years are measured against it.") if abs(row.values[y] - 100) < 1e-6 else None
        return Explained([self.of("", row, self.last, name=f"{row.name} in {self.last}"), self.ratio(up, y, base=self.last)]
                         + [self.ratio(r, y, "÷", self.last) for r in rest])
