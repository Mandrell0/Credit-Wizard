"""Time frames for the portfolio charts: a preset (3M, 6M, 1Y, 3Y, 5Y, Max) or custom dates, applied to lines of
[(date, value)].

    bounds(choice, today, custom)   -> (start or None, end)
    clip(line, start, end)          -> the points inside the window
    reindex(line)                   -> an index line restarted at 100 on its first point in the window
    rezero(line)                    -> a cumulative-return line (%) restarted at 0% on its first point
    short_of(lines, start)          -> the series that start later than the window asks for, with their first date
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

PRESETS = {"3M": 91, "6M": 183, "1Y": 365, "3Y": 1096, "5Y": 1827}
CUSTOM = "Custom"
MAX = "Max"
OPTIONS = list(PRESETS) + [MAX, CUSTOM]
SLACK_DAYS = 14          # a series that starts within two weeks of the window's start counts as covering it


def bounds(choice: str, today: Optional[dt.date] = None, custom: Optional[tuple] = None) -> tuple:
    """(start, end) dates. Max: (None, today). Custom: the two dates given (swapped if backwards); a missing one
    falls back to no limit on that side."""
    today = today or dt.date.today()
    if choice in PRESETS:
        return today - dt.timedelta(days=PRESETS[choice]), today
    if choice == CUSTOM and custom:
        a, b = (list(custom) + [None, None])[:2]
        if a and b and a > b:
            a, b = b, a
        return a, b or today
    return None, today


def clip(line: list, start: Optional[dt.date], end: Optional[dt.date]) -> list:
    return [(d, v) for d, v in line if (start is None or d >= start) and (end is None or d <= end)]


def clip_lines(lines: dict, start: Optional[dt.date], end: Optional[dt.date]) -> dict:
    out = {k: clip(v, start, end) for k, v in lines.items()}
    return {k: v for k, v in out.items() if v}


def reindex(line: list) -> list:
    """An index line (100 = some start) restarted at 100 on its first point."""
    if not line or not line[0][1]:
        return []
    base = line[0][1]
    return [(d, v / base * 100) for d, v in line]


def rezero(line: list) -> list:
    """A cumulative-return line in % restarted at 0% on its first point: (1 + r) / (1 + r0) - 1."""
    if not line:
        return []
    r0 = line[0][1]
    return [(d, ((1 + r / 100) / (1 + r0 / 100) - 1) * 100) for d, r in line]


def short_of(lines: dict, start: Optional[dt.date]) -> dict:
    """{series: its first date} for each series that starts more than two weeks after the window's start."""
    if start is None:
        return {}
    out = {}
    for name, line in lines.items():
        if line and line[0][0] > start + dt.timedelta(days=SLACK_DAYS):
            out[name] = line[0][0]
    return out


def describe(choice: str, start: Optional[dt.date], end: Optional[dt.date]) -> str:
    """'the last 1 year' / 'all the data' / '2024-01-01 to 2026-12-20'."""
    names = {"3M": "the last 3 months", "6M": "the last 6 months", "1Y": "the last year", "3Y": "the last 3 years",
             "5Y": "the last 5 years", MAX: "all the data"}
    if choice in names:
        return names[choice]
    return f"{start.isoformat() if start else 'the start'} to {end.isoformat() if end else 'today'}"
