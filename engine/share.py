"""A shareable copy of the results: one self-contained web page (.html) that anyone can open in a browser,
with no app, Python or internet needed. It holds every table on the Results tab (same colours), the slide
commentary under each section, and the graphs that were switched on. It can be printed to PDF from the browser.

tables: as recorded for the Excel download ({"sheet", "title", "first", "columns", "rows"}).
notes: {"sheet | title": [bullets] or {"lines": [...], "per_row": [...]}}.
charts: {title: {"categories": [...], "series": [(name, [values])]}}.
"""

from __future__ import annotations

import html

COLOURS = ["#3c6fb4", "#b4503c", "#2e8b57", "#8a5cb8", "#d08a1e", "#555b66", "#1a9aa0", "#c2477e"]

CSS = """
:root { --ink:#1d2330; --muted:#5b6475; --line:#d9dde5; --head:#861f41; --bg:#ffffff; --band:#f6f7f9; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:14px/1.45 Calibri, "Segoe UI", Arial, sans-serif; }
main { max-width:1180px; margin:0 auto; padding:24px 16px 64px; }
h1 { font-size:26px; margin:0 0 4px; color:var(--head); }
.sub { color:var(--muted); margin:0 0 20px; }
nav { background:var(--band); border:1px solid var(--line); border-radius:6px; padding:10px 14px; margin-bottom:24px; }
nav a { color:var(--head); text-decoration:none; margin-right:16px; white-space:nowrap; }
h2 { font-size:21px; border-bottom:2px solid var(--head); padding-bottom:4px; margin:36px 0 12px; }
h3 { font-size:16px; margin:24px 0 8px; }
.wrap { overflow-x:auto; }
table { border-collapse:collapse; width:100%; margin:0 0 8px; font-size:13px; }
th { background:var(--head); color:#fff; text-align:right; padding:5px 8px; font-weight:600; white-space:nowrap; }
th:first-child, td:first-child, th.text { text-align:left; }
td { border-bottom:1px solid var(--line); padding:4px 8px; text-align:right; vertical-align:top; }
td.text { text-align:left; }
tr.total td { font-weight:700; border-top:1.5px solid var(--ink); }
.fx { display:block; color:var(--muted); font-size:11px; font-weight:400; }
ul.notes { background:var(--band); border-left:3px solid var(--head); margin:6px 0 14px; padding:8px 12px 8px 28px; }
ul.notes li { margin:2px 0; }
svg { max-width:100%; height:auto; }
.foot { color:var(--muted); font-size:12px; margin-top:40px; }
@media print { nav { display:none; } h2 { break-before:page; } table, svg { break-inside:avoid; } }
"""


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def _slug(text: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in text).strip("-")[:60] or "part"


def _number(text: str):
    t = str(text).replace("$", "").replace(",", "").replace("mm", "").replace("x", "").replace("%", "").strip()
    if t.startswith("(") and t.endswith(")"):
        t = "-" + t[1:-1]
    try:
        return float(t)
    except ValueError:
        return None


def _is_number(text) -> bool:
    t = str(text or "")
    return _number(t) is not None or (len(t) < 16 and any(ch.isdigit() for ch in t))


def _table(t: dict, palette: dict) -> str:
    cols = t.get("columns", [])
    rows = t.get("rows", [])
    # a column is written as text (left) when most of its cells are words, not numbers
    texty = [sum(not _is_number(r["cells"][j].get("text")) for r in rows if j < len(r.get("cells", [])) and
                 r["cells"][j].get("text")) * 2 > max(1, sum(1 for r in rows if j < len(r.get("cells", [])) and
                                                         r["cells"][j].get("text")))
             for j in range(len(cols))]
    head = f"<th>{_e(t.get('first', ''))}</th>" + "".join(
        ("<th class='text'>" if texty[j] else "<th>") + f"{_e(c)}</th>" for j, c in enumerate(cols))
    body = []
    for r in t.get("rows", []):
        label = _e(r.get("label", ""))
        if r.get("formula"):
            label += f"<span class='fx'>{_e(r['formula'])}</span>"
        tds = [f"<td>{label}</td>"]
        for j, c in enumerate(r.get("cells", [])):
            bg, fg = tuple(palette.get(c.get("color", ""), ("", "")))[:2]
            style = f" style='background:{bg};color:{fg}'" if bg else ""
            kind = " class='text'" if j < len(texty) and texty[j] else ""
            inner = _e(c.get("text", ""))
            if c.get("under"):
                inner += f"<span class='fx'>{_e(c['under'])}</span>"
            tds.append(f"<td{kind}{style}>{inner}</td>")
        body.append(f"<tr class='{_e(r.get('cls', ''))}'>{''.join(tds)}</tr>")
    return f"<div class='wrap'><table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"


def _notes(n) -> str:
    if not n:
        return ""
    lines = list(n) if isinstance(n, (list, tuple)) else list(n.get("lines") or []) + list(n.get("per_row") or [])
    return "<ul class='notes'>" + "".join(f"<li>{_e(x)}</li>" for x in lines if x) + "</ul>" if lines else ""


def chart_svg(chart: dict, title: str = "") -> str:
    """A simple line chart (inline SVG): one line per series, a dot on each value."""
    cats = list(chart.get("categories") or [])
    series = [(n, list(v)) for n, v in chart.get("series") or []]
    vals = [x for _, v in series for x in v if isinstance(x, (int, float))]
    if len(cats) < 2 or not vals:
        return ""
    w, h, left, right, top, bottom = 900, 330, 60, 20, 56, 34
    lo, hi = min(vals), max(vals)
    if lo == hi:
        lo, hi = lo - 1, hi + 1
    pad = (hi - lo) * 0.08
    lo, hi = lo - pad, hi + pad

    def x(i):
        return left + i * (w - left - right) / (len(cats) - 1)

    def y(v):
        return top + (hi - v) * (h - top - bottom) / (hi - lo)

    out = [f"<svg viewBox='0 0 {w} {h}' role='img' aria-label='{_e(title)}' xmlns='http://www.w3.org/2000/svg'>",
           f"<text x='{left}' y='18' font-size='15' font-weight='600' fill='#1d2330'>{_e(title)}</text>"]
    for k in range(5):                                   # grid lines and their values
        v = lo + k * (hi - lo) / 4
        out.append(f"<line x1='{left}' x2='{w - right}' y1='{y(v):.1f}' y2='{y(v):.1f}' stroke='#e3e6ec'/>"
                   f"<text x='{left - 6}' y='{y(v) + 4:.1f}' font-size='11' text-anchor='end' fill='#5b6475'>"
                   f"{v:,.{0 if hi - lo > 50 else 1 if hi - lo > 2 else 2}f}</text>")
    for i, c in enumerate(cats):
        out.append(f"<text x='{x(i):.1f}' y='{h - 12}' font-size='11' text-anchor='middle' fill='#5b6475'>{_e(c)}</text>")
    lx = left
    for j, (name, v) in enumerate(series):
        col = COLOURS[j % len(COLOURS)]
        dash = " stroke-dasharray='6 4'" if "(downside" in name.lower() or "(weak" in name.lower() else ""
        pts = [(x(i), y(val)) for i, val in enumerate(v) if isinstance(val, (int, float))]
        if pts:
            out.append(f"<polyline fill='none' stroke='{col}' stroke-width='2.2'{dash} points='" +
                       " ".join(f"{a:.1f},{b:.1f}" for a, b in pts) + "'/>")
            out += [f"<circle cx='{a:.1f}' cy='{b:.1f}' r='3.5' fill='{col}'/>" for a, b in pts]
        out.append(f"<rect x='{lx}' y='30' width='12' height='12' fill='{col}'/>"
                   f"<text x='{lx + 16}' y='40' font-size='12' fill='#1d2330'>{_e(name)}</text>")
        lx += 28 + 7 * len(name)
    out.append("</svg>")
    return "".join(out)


def html_report(tables: list, notes: dict, charts: dict, palette: dict, heading: str, subtitle: str = "",
                when: str = "", units: str = "") -> str:
    """The whole page as text (save it as .html)."""
    sheets, by_sheet = [], {}
    for t in tables:
        s = t.get("sheet") or "Results"
        if s not in by_sheet:
            sheets.append(s)
            by_sheet[s] = []
        by_sheet[s].append(t)
    nav = "".join(f"<a href='#{_slug(s)}'>{_e(s)}</a>" for s in sheets)
    parts = [f"<h1>{_e(heading)}</h1>",
             f"<p class='sub'>{_e(subtitle)}{' · ' if subtitle and when else ''}{_e(when)}</p>" if subtitle or when else "",
             f"<nav>{nav}</nav>" if len(sheets) > 1 else ""]
    drawn = set()
    for s in sheets:
        parts.append(f"<h2 id='{_slug(s)}'>{_e(s)}</h2>")
        last = None
        for t in by_sheet[s]:
            title = t.get("title") or ""
            if title != last:
                if last is not None:
                    parts.append(_notes(notes.get(f"{s} | {last}")))
                if title:
                    parts.append(f"<h3>{_e(title)}</h3>")
                last = title
            parts.append(_table(t, palette))
            if title in charts and title not in drawn and t.get("first", "") == "":
                parts.append(chart_svg(charts[title], title))
                drawn.add(title)
        if last is not None:
            parts.append(_notes(notes.get(f"{s} | {last}")))
    if units:
        parts.append(f"<p class='foot'>{_e(units)}</p>")
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>{_e(heading)}: covenant results</title><style>{CSS}</style></head>"
            f"<body><main>{''.join(parts)}</main></body></html>")
