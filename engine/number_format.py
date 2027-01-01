"""Accounting format: a negative number in parentheses, in every exported workbook and every build table."""
import re

ONE_PART = re.compile(r'^(?:\\?"?\$"?)?(?:#,##)?0(?:\.0+)?(?:%|"x")?$')


def accounting(wb) -> None:
    """Every number format with no negative of its own gets one in parentheses. Plain whole numbers (years, counts) stay."""
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                f = c.number_format
                if f == "General" and ws.title == "Adjusted EBITDA" and c.column >= 6 and (
                        isinstance(c.value, (int, float)) or str(c.value or "").startswith("=")):
                    f = "#,##0"                          # the template leaves its dollar columns without a format
                if f != "0" and ONE_PART.match(f or ""):
                    c.number_format = f"{f}_);\\({f}\\)"


def parentheses(text: str) -> str:
    """"-1,234" as "(1,234)", "-3.6%" as "(3.6%)"."""
    return f"({text[1:]})" if text.startswith("-") else text
