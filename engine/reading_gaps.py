"""Whether an AI's reading of a document lost enough to make the model less accurate. Only then does the app offer to read the
document again: a small line left out does not matter, and is listed where it was left out."""
from __future__ import annotations

from . import segments as S
from . import statements as T

BIG = 0.10          # a left-out line matters from this share of the company's revenue
SHORT = 0.05        # segments that add up to this much less than the total: one is missing
MANY = 0.25         # or this share of everything read was left out ...
AT_LEAST = 5        # ... and at least this many lines


def _segment(name: str) -> bool:
    return S._key(name) not in (S._key(S.TOTAL), S._key(S.CORPORATE))


def _revenue(rd) -> float:
    """The company's newest revenue: the total, else its segments added up, else the income statement's."""
    rows = [i for i in rd.items if i.checked and i.values and i.kind == "revenue"]
    total = [i.values[max(i.values)] for i in rows if not _segment(i.segment)]
    if total:
        return max(total)
    if rows:
        year = max(y for i in rows for y in i.values)
        return sum(i.values.get(year, 0) for i in rows)
    lines = [i for i in rd.items if i.checked and i.values and i.kind == T.IS and T.role_of(i.item, i.role, T.IS) == "revenue"]
    return max((i.values[max(i.values)] for i in lines), default=0.0)


def _missing_segment(rd) -> bool:
    """The segments add up to less than the total. More than the total is sales between segments, which nothing read again changes."""
    rows = [i for i in rd.items if i.checked and i.values and i.kind == "revenue"]
    totals, parts = [i for i in rows if not _segment(i.segment)], [i for i in rows if _segment(i.segment)]
    if not totals or not parts:
        return False
    year = max(max(i.values) for i in totals)
    total = max(i.values.get(year, 0) for i in totals)
    got = [i.values[year] for i in parts if year in i.values]
    return bool(got) and sum(got) < total * (1 - SHORT)


def tenk(rd) -> str:
    """What a 10-K's reading is missing that makes the model less accurate, in a few words; "" when nothing that matters is."""
    if S.no_segment_revenue(rd):
        return "no revenue by segment could be used"
    statements = any(i.checked and i.kind in S.STATEMENT_KINDS for i in rd.items)      # none: SEC's own numbers are used instead
    items = [i for i in rd.items if statements or i.kind not in S.STATEMENT_KINDS]
    lost, size = [], _revenue(rd)
    for i in items:
        if i.checked and not i.dropped:
            continue
        years = set(i.dropped) if i.checked else set(i.values)
        twin = any(o is not i and o.checked and o.kind == i.kind and S._key(o.segment) == S._key(i.segment)
                   and S._key(o.item) == S._key(i.item) and years <= set(o.values) for o in items)
        if twin:                                                            # given twice, and one of the two was found
            continue
        role = T.role_of(i.item, i.role, i.kind) if i.kind in S.STATEMENT_KINDS else ""
        big = not size or max((abs(v) for v in i.values.values()), default=0) >= BIG * size
        if (i.kind == "revenue" and _segment(i.segment) or role in ("interest", "d_and_a") or big and (
                i.kind in ("cost", "revenue_part") or i.kind in S.STATEMENT_KINDS and role != "subtotal")):
            lost.append(f"{i.segment}: {i.item}" if _segment(i.segment) else i.item)
    lost = list(dict.fromkeys(lost))
    if lost:
        return "could not use " + ", ".join(lost[:3]) + (f" and {len(lost) - 3} more" if len(lost) > 3 else "")
    if _missing_segment(rd):
        return "the segments add up to less than total revenue"
    bad = sum(not i.checked for i in items)
    if bad >= AT_LEAST and bad >= MANY * len(items):
        return f"{bad} of {len(items)} lines were left out"
    return ""


def guidance(items: list) -> str:
    """The same for a guidance document: all of what it says was left out, or a third of it and at least two pieces."""
    bad = sum(not g.checked for g in items)
    if bad and (bad == len(items) or bad >= 2 and bad >= len(items) / 3):
        return f"{bad} of {len(items)} pieces of guidance were left out"
    return ""
