"""Time frames for the portfolio charts."""
import datetime as dt

from engine import timeframe as T

TODAY = dt.date(2026, 12, 20)
D = dt.date


def test_presets_max_and_custom():
    assert T.bounds("1Y", TODAY) == (D(2025, 12, 20), TODAY)
    assert T.bounds("5Y", TODAY)[0] == dt.date(TODAY.year - 5, TODAY.month, TODAY.day)
    assert T.bounds("Max", TODAY) == (None, TODAY)
    assert T.bounds("Custom", TODAY, (D(2026, 6, 1), D(2026, 1, 1))) == (D(2026, 1, 1), D(2026, 6, 1))
    assert T.bounds("Custom", TODAY, (D(2026, 1, 1), None)) == (D(2026, 1, 1), TODAY)
    assert T.OPTIONS == ["3M", "6M", "YTD", "1Y", "3Y", "5Y", "Max", "Custom"]


def test_clip_reindex_and_rezero():
    line = [(D(2026, 1, 1), 100.0), (D(2026, 6, 1), 110.0), (D(2026, 12, 1), 121.0)]
    assert T.clip(line, D(2026, 3, 1), None) == line[1:]
    assert T.clip(line, None, D(2026, 6, 1)) == line[:2]
    assert [round(v, 6) for _, v in T.reindex(line[1:])] == [100.0, 110.0]
    ret = [(D(2026, 1, 1), 0.0), (D(2026, 6, 1), 10.0), (D(2026, 12, 1), 21.0)]
    assert [round(v, 6) for _, v in T.rezero(ret[1:])] == [0.0, 10.0]
    assert T.clip_lines({"a": line, "b": [(D(2020, 1, 1), 1.0)]}, D(2026, 3, 1), None) == {"a": line[1:]}


def test_short_history_is_named():
    lines = {"FRED": [(D(2023, 12, 22), 1.0)], "Fund": [(D(2021, 12, 25), 1.0)]}
    assert T.short_of(lines, D(2021, 12, 21)) == {"FRED": D(2023, 12, 22)}
    assert T.short_of(lines, None) == {}
    assert T.describe("5Y", None, None) == "the last 5 years"
    assert T.describe("Custom", D(2024, 1, 1), D(2025, 1, 1)) == "2024-01-01 to 2025-01-01"
