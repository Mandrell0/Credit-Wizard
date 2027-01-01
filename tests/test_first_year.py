"""The first projected year takes the quarters already reported as they are and projects only the rest; negatives are in parentheses; the
Output tab's pension has no rate and its Other is small."""
import io
from types import SimpleNamespace as NS

import openpyxl
import pytest

from engine import history_check as H, model_build as MB, model_values as V, number_format as N, segment_build as B


def test_only_the_quarters_still_to_come_are_projected():
    assert MB.first_year(None, 0.05, 0) == MB.first_year(0.04, 0.05, 0) == 0.05          # nothing reported: its own rate
    assert MB.first_year(-0.01, 0.054, 1) == pytest.approx(0.0129, abs=1e-4)             # Open Text: one quarter, down 4%
    assert MB.first_year(0.03, 0.04, 2) == pytest.approx(0.03 + 0.5 * 0.05)              # two: the other half between 6% and 4%
    assert MB.first_year(0.06, 0.02, 3) == pytest.approx(0.06 + 0.25 * 0.065)            # three: mostly what is already reported
    assert MB.first_year(1.05, 0.05, 3) == 1.05                                          # a business bought this year


def test_the_first_year_is_checked_against_the_last_twelve_months():
    a = NS(actual=[2025, 2026], total={2025: 90.0, 2026: 100.0, 2027: 106.0}, segments=[])
    ltm = lambda now, n: NS(quarters=n, get=lambda seg, line: now)                       # noqa: E731
    odd = H.first_year(a, None, ltm(98.0, 3))
    assert len(odd) == 1 and "The last quarter would have to grow 32.0%" in odd[0].text and "down 2.7%" in odd[0].text
    assert not H.first_year(a, None, ltm(104.5, 3)) and not H.first_year(a, None, None) and not H.first_year(a, None, ltm(98.0, 0))


def test_negatives_are_in_parentheses():
    assert [B.cell_text(-1234.4, "$ millions", "calc", "$ millions"), B.cell_text(-0.036, "%", "growth"), B.cell_text(-5.25, "x", "calc"),
            B.cell_text(1234, "$ millions", "calc", "$ millions")] == ["(1,234)", "(3.6%)", "(5.25)", "1,234"]
    wb = openpyxl.Workbook()
    for k, f in enumerate(("#,##0", "0.0%", '0.00"x"', "0", "#,##0_);(#,##0)", "m/d/yy;@", "#,##0.00"), 1):
        wb.active.cell(1, k, -1).number_format = f
    N.accounting(wb)
    assert [c.number_format for c in wb.active[1]] == ["#,##0_);\\(#,##0\\)", "0.0%_);\\(0.0%\\)", '0.00"x"_);\\(0.00"x"\\)', "0", "#,##0_);(#,##0)", "m/d/yy;@",
                                                       "#,##0.00_);\\(#,##0.00\\)"]


def test_buybacks_held_to_the_cash_at_hand_settle():
    """Open Text with Credit Wizard's schedules: the cash pays dividends, and the dividends follow the shares left after the buybacks."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = V.FMI
    for r, (name, f) in enumerate([("Fiscal year", 2027), ("Common dividends", "=-1*AVERAGE(100,I5)*1000"), ("Buybacks", "=MIN(90000,150000+I2)"),
                                   (V.TOTAL_INTEREST, "=10"), ("Shares at the end of the year (millions)", "=100-I3/1000/50")], 1):
        ws.cell(r, 3).value, ws.cell(r, 9).value = name, f
    raw = io.BytesIO()
    wb.save(raw)
    got = openpyxl.load_workbook(io.BytesIO(V.calculate(raw.getvalue())))[V.FMI]
    paid = -got["I2"].value
    assert got["I3"].value == pytest.approx(150000 - paid, abs=2) and paid == pytest.approx((100 + got["I5"].value) / 2 * 1000, abs=2)
