"""A small evaluator for the formulas build_excel writes (cell references, + - * /, IF, MAX), for the tests."""
import io
import re

from openpyxl import load_workbook

REF = re.compile(r"(?:'([^']+)'!)?\$?([A-Z]{1,3})\$?(\d+)")


class Sheets:
    def __init__(self, data: bytes):
        self.wb = load_workbook(io.BytesIO(data))
        self.memo = {}

    def value(self, sheet: str, cell: str):
        key = (sheet, cell)
        if key in self.memo:
            return self.memo[key]
        v = self.wb[sheet][cell].value
        if isinstance(v, str) and v.startswith("="):
            v = self._eval(sheet, v[1:])
        self.memo[key] = v
        return v

    def _eval(self, sheet: str, expr: str):
        def sub(m):
            return f"_v({(m.group(1) or sheet)!r},{(m.group(2) + m.group(3))!r})"
        py = REF.sub(sub, expr).replace("IF(", "_if(").replace("MAX(", "max(").replace("=", "==")
        py = py.replace("<==", "<=").replace(">==", ">=")
        return eval(py, {"_v": lambda s, c: self.value(s, c) or 0.0, "_if": lambda c, a, b: a if c else b,
                         "max": max})
