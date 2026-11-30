"""Milestone 6: the color-coded results as one Excel file.

The app records every table as it draws it (title, columns, rows, each cell's text and colour, and the
scenario or part of the page it belongs to). This module turns those records into a workbook: one sheet per
scenario and one for each other part, with numbers written as real numbers and the same colours.
"""

from __future__ import annotations

import io
import re
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

MONEY = re.compile(r"^(-?)\$([\d,]+(?:\.(\d+))?)mm$")
TIMES = re.compile(r"^(-?\d[\d,]*(?:\.(\d+))?)x$")
PCT = re.compile(r"^([+-]?\d[\d,]*(?:\.(\d+))?)%$")
PLAIN = re.compile(r"^([+-]?\d[\d,]*(?:\.(\d+))?)$")
BAD_SHEET = re.compile(r"[\[\]:*?/\\]")


def number(text: str) -> tuple:
    """(value, Excel number format) for a shown number such as "$1,234mm", "2.35x", "12.5%"; (text, None)
    for anything else."""
    t = (text or "").strip()
    m = MONEY.match(t)
    if m:
        d = len(m.group(3) or "")
        v = float(m.group(2).replace(",", "")) * (-1 if m.group(1) else 1)
        return round(v, d), '"$"#,##0' + ("." + "0" * d if d else "") + '"mm"'
    m = TIMES.match(t)
    if m:
        d = len(m.group(2) or "")
        return round(float(m.group(1).replace(",", "")), d), "0" + ("." + "0" * d if d else "") + '"x"'
    m = PCT.match(t)
    if m:
        d = len(m.group(2) or "")
        return round(float(m.group(1).replace(",", "")) / 100, d + 2), "0" + ("." + "0" * d if d else "") + "%"
    m = PLAIN.match(t)
    if m:
        d = len(m.group(2) or "")
        return round(float(m.group(1).replace(",", "")), d), "#,##0" + ("." + "0" * d if d else "")
    return text, None


def sheet_name(name: str, used: set) -> str:
    base = BAD_SHEET.sub(" ", name or "Results").strip()[:31] or "Results"
    out, n = base, 2
    while out.lower() in used:
        suffix = f" ({n})"
        out, n = base[:31 - len(suffix)] + suffix, n + 1
    used.add(out.lower())
    return out


def workbook(tables: list, palette: dict, heading: str = "", units: str = "") -> bytes:
    """The Excel file (bytes). tables: [{"sheet", "title", "first", "columns", "rows": [{"label", "formula",
    "cls", "cells": [{"text", "color", "under"}]}]}]. palette: colour name -> (background, text) hex."""
    wb = Workbook()
    wb.remove(wb.active)
    order, by_sheet = [], {}
    for t in tables:
        if t["sheet"] not in by_sheet:
            order.append(t["sheet"])
            by_sheet[t["sheet"]] = []
        by_sheet[t["sheet"]].append(t)
    used: set = set()
    bold, title_font, small = Font(bold=True), Font(bold=True, size=12), Font(italic=True, color="666666")
    for name in order:
        ws = wb.create_sheet(sheet_name(name, used))
        widths: dict = {}
        r = 1
        ws.cell(r, 1, f"{heading}: {name}" if heading else name).font = Font(bold=True, size=14)
        if units:
            r += 1
            ws.cell(r, 1, units).font = small
        r += 2
        for t in by_sheet[name]:
            notes = any(row.get("formula") for row in t["rows"])
            ws.cell(r, 1, t.get("title") or "").font = title_font
            r += 1
            head = [t.get("first") or ""] + (["How"] if notes else []) + list(t["columns"])
            for j, h in enumerate(head, 1):
                c = ws.cell(r, j, str(h))
                c.font = bold
                c.alignment = Alignment(wrap_text=True, vertical="top")
            r += 1
            for row in t["rows"]:
                total = "total" in (row.get("cls") or "")
                c = ws.cell(r, 1, row["label"])
                c.font = bold if total else Font()
                c.alignment = Alignment(wrap_text=True, vertical="top")
                widths[1] = max(widths.get(1, 0), min(len(row["label"]), 45))
                first_val = 2
                if notes:
                    c = ws.cell(r, 2, row.get("formula") or "")
                    c.font = small
                    c.alignment = Alignment(wrap_text=True, vertical="top")
                    widths[2] = 40
                    first_val = 3
                for j, cell in enumerate(row["cells"]):
                    col = first_val + j
                    text = cell.get("text") or ""
                    value, fmt = number(text)
                    under = cell.get("under") or ""
                    if fmt is None and under:
                        value = f"{text}\n{under}" if text else under
                    c = ws.cell(r, col, value)
                    if fmt:
                        c.number_format = fmt
                    c.alignment = Alignment(wrap_text=fmt is None, vertical="top")
                    if total:
                        c.font = bold
                    colour = palette.get(cell.get("color") or "")
                    if colour:
                        bg, fg = colour
                        c.fill = PatternFill("solid", fgColor=bg.lstrip("#").upper())
                        c.font = Font(bold=total, color=fg.lstrip("#").upper())
                    widths[col] = max(widths.get(col, 0), min(max(len(str(text)), 10), 60))
                r += 1
            r += 1
        for col, w in widths.items():
            ws.column_dimensions[get_column_letter(col)].width = w + 2
        ws.freeze_panes = "B5" if units else "B4"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def read_back(data: bytes) -> dict:
    """For tests: {sheet: [(row values...)]}, with each cell's fill colour, from an exported file."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data))
    out: dict = {}
    for ws in wb.worksheets:
        out[ws.title] = [[(c.value, (c.fill.fgColor.rgb if c.fill and c.fill.fill_type == "solid" else None))
                          for c in row] for row in ws.iter_rows()]
    return out
