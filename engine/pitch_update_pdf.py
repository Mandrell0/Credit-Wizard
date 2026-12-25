"""The Quarterly Review as a 1-2 page Word document (and the same as a PDF), on the pitch report's page
(engine/report_pdf.py, engine/report_docx.py): the title band with the logos, a strip of facts, then one section per
topic with the writing on the left and a chart or small table on the right. Built from the pitch and the new quarter:

  Investment Thesis, Then and Now / Risks and Mitigants / What This Quarter Changed / Price, Yield and Call
  Likelihood / What It Means for the Pitch

It holds no opinion: whether to sell, hold or add is shown on screen only (pitch_update.opinion), and a sentence that
gives advice is left out here (pitch_update.no_advice). Anything the app or the AI did not find reads "Missing info".

    make(update, market, before, after, ...)   -> (Header, report_pdf.Made)   the PDF, shortened to fit two pages
    report(update, market, ..., level)         -> (Header, [Section])         what it says (level: how much is cut)
    word(header, made)                         -> bytes                       the same review as a Word document

The figures the app worked out (price, yields, call likelihood) come from the app; the reading of the filings
comes from the AI's checked answer.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import replace
from typing import Optional

from . import pitch_update as U
from . import report_pdf as RP

MISSING = RP.MISSING
REPORT_NAME = "Quarterly Review"
STATUS_COLOUR = {"stronger": "good", "holds": "good", "weaker": "warn", "broken": "bad", "new": "new",
                 "worse": "bad", "unchanged": "", "mitigated": "good", "resolved": "good", "positive": "good",
                 "negative": "bad", "neutral": "", "gone": "bad", "none": "bad"}
RISK_ORDER = ("new", "worse", "mitigated", "resolved", "unchanged")


def day(d: dt.date, short: bool = False) -> str:
    """"December 20, 2026" (or "Dec 20, 2026"), the same on Windows and Linux."""
    return f"{d:%b} {d.day}, {d.year}" if short else f"{d:%B} {d.day}, {d.year}"


_NUM = re.compile(r"(-?\d[\d,]*(?:\.\d+)?)")


def number(text) -> Optional[float]:
    """The first number in a figure as the AI wrote it ("2.1x", "$1,552mm", "6.1%"), or None."""
    if isinstance(text, (int, float)):
        return float(text)
    m = _NUM.search(str(text or ""))
    return float(m.group(1).replace(",", "")) if m else None


def unit_of(text) -> str:
    t = str(text or "").lower()
    if re.search(r"\d\s*x\b", t):
        return "x"
    if "%" in t:
        return "%"
    if "$" in t or re.search(r"\bmm\b|million|billion|bn\b", t):
        return "$"
    return ""


def _s(*parts) -> str:
    """One sentence from its parts (empty parts left out), ending with a full stop."""
    text = " ".join(str(p).strip() for p in parts if p and str(p).strip())
    return text if not text or text.endswith((".", "!", "?", ":**")) else text + "."


def _word(status) -> str:
    s = str(status or "").strip().lower()
    return s.split()[0].rstrip(".,:;") if s else ""


# ------------------------------------------------------------------------------------------- the figures

def yield_chart(m: U.Market) -> Optional[RP.Chart]:
    if not m.pitch:
        return None
    now = m.now
    ch = RP.Chart("Yields at the pitch and now", ["Yield to maturity", "Yield to worst"],
                  [("At the pitch", [m.pitch.ytm * 100, m.pitch.ytw * 100]),
                   ("Now", [now.ytm * 100 if now else None, now.ytw * 100 if now else None])], fmt="{:.2f}%",
                  note="Worked out by Credit Wizard from the clean prices, coupon, maturity and call schedule.")
    return ch if ch.has_data() else None


def thesis_table(u: U.Update, n: int = 6) -> Optional[RP.SmallTable]:
    rows, colours = [], {}
    for t in u.items("thesis_points")[:n]:
        w = _word(t.get("status"))
        rows.append([str(t.get("point", ""))[:60], w.capitalize() or MISSING])
        if STATUS_COLOUR.get(w):
            colours[(len(rows) - 1, 1)] = STATUS_COLOUR[w]
    return RP.SmallTable("The pitch's reasons after this quarter", ["Reason", "Now"], rows, colours,
                         widths=[0.72, 0.28]) if rows else None


def risks_of(u: U.Update) -> list:
    """The risks that moved first (new, worse, mitigated, resolved), then the unchanged ones."""
    rank = lambda r: RISK_ORDER.index(w) if (w := _word(r.get("status"))) in RISK_ORDER else len(RISK_ORDER)
    return sorted(u.items("risks"), key=rank)


def risk_table(u: U.Update, n: int = 6) -> Optional[RP.SmallTable]:
    rows, colours = [], {}
    for r in risks_of(u)[:n]:
        w, w2 = _word(r.get("status")), _word(r.get("mitigant_status"))
        rows.append([str(r.get("risk", ""))[:60], w.capitalize() or MISSING, w2.capitalize() or MISSING])
        for col, colour in ((1, STATUS_COLOUR.get(w)), (2, STATUS_COLOUR.get(w2))):
            if colour:
                colours[(len(rows) - 1, col)] = colour
    return RP.SmallTable("Risks and what protects us, since the pitch", ["Risk", "Risk now", "Mitigant now"], rows,
                         colours, widths=[0.46, 0.27, 0.27]) if rows else None


_SCALE = (("billion", 1e9), ("bn", 1e9), ("million", 1e6), ("mm", 1e6), ("thousand", 1e3))


def amount(text) -> Optional[float]:
    """A dollar figure in dollars when it names its scale ("$1.2bn", "$1,204 million"), else the number itself."""
    n, t = number(text), str(text or "").lower()
    if n is None:
        return None
    if re.match(r"\s*(?:\$\s*)?[-\u2013\u2212(]", t):       # "-$45mm", "$(45)mm", "($45mm)": a loss
        n = -abs(n)
    k = next((k for w, k in _SCALE if re.search(rf"\d\s*{w}\b", t)), None)
    if k is None:
        k = {"b": 1e9, "m": 1e6}.get((re.search(r"\d\s*([bm])\b", t) or [None, ""])[1], 1.0)
    return n * k


def year_chart(u: U.Update) -> Optional[RP.Chart]:
    """How far each result moved from the same quarter a year ago, in %: one scale, so revenue does not dwarf the rest.
    The amounts themselves are in the line under it."""
    cats, moves, said = [], [], []
    for x in u.items("quarter_results")[:4]:
        a, b = amount(x.get("year_ago")), amount(x.get("now"))
        if a is None or b is None or a <= 0 or unit_of(x.get("year_ago")) != unit_of(x.get("now")) or \
                unit_of(x.get("now")) in ("x", "%") or not 0 <= b / a < 10:
            continue                                       # (a swing from a loss, or two units, has no % change)
        cats.append(_short(re.sub(r"(?i)\badjusted\b", "Adj.", str(x.get("name") or "")), 16))
        moves.append((b / a - 1) * 100)
        said.append(f"{x.get('name')}: {x.get('year_ago')} to {x.get('now')}")
    if not cats:
        return None
    return RP.Chart("This quarter against a year ago", cats, [("Change", moves)], fmt="{:+.0f}%",
                    note="; ".join(said) + ".")


def _short(text, n: int) -> str:
    """A label cut at a word, for the space under a bar."""
    t = str(text or "").strip()
    if len(t) <= n:
        return t
    return (t[:n + 1].rsplit(" ", 1)[0] if " " in t[:n + 1] else t[:n]).rstrip(" ,(-")


def metrics_chart(u: U.Update) -> Optional[RP.Chart]:
    """The ratios (x) with a figure at the pitch and now: leverage, coverage and the like share one scale; dollar
    amounts and percentages stay in the writing."""
    cats, a, b = [], [], []
    for x in u.items("metrics"):
        p, n = number(x.get("at_pitch")), number(x.get("now"))
        if p is None or n is None or unit_of(x.get("at_pitch")) != "x" or unit_of(x.get("now")) != "x":
            continue
        cats.append(_short(x.get("name"), 22))
        a.append(p)
        b.append(n)
    if not cats:
        return None
    fccr = any(re.search(r"fccr|fixed charge", c, re.I) for c in cats[:4])
    return RP.Chart("Credit ratios at the pitch and now", cats[:4], [("At the pitch", a[:4]), ("Now", b[:4])],
                    fmt="{:.2f}x", note="As the pitch and the new filings give them."
                    + (" The fund's FCCR hurdle for a buy is 1.50x." if fccr else ""))


def metrics_table(u: U.Update, n: int = 7) -> Optional[RP.SmallTable]:
    rows, colours = [], {}
    for x in u.items("metrics")[:n]:
        rows.append([str(x.get("name", ""))[:34], str(x.get("at_pitch") or MISSING), str(x.get("now") or MISSING)])
        colour = {"better": "good", "worse": "bad"}.get(_word(x.get("reading")))
        if colour:
            colours[(len(rows) - 1, 2)] = colour
    if not rows:
        return None
    return RP.SmallTable("Key numbers, pitch against now", ["", "At the pitch", "Now"], rows, colours, widths=[0.46, 0.27, 0.27])


# ------------------------------------------------------------------------------------------- the report

def report(u: U.Update, m: U.Market, before: U.CallOdds, after: U.CallOdds, company: str = "", bond: str = "",
           cusip: str = "", filing_label: str = "", calls_text: str = "", today: Optional[dt.date] = None,
           company_logo: Optional[bytes] = None, level: int = 0) -> tuple:
    """(Header, [Section]) for report_pdf.build. level: 0 = in full; higher = fewer sentences and items (LEVELS), to fit."""
    g = u.get
    most, items, deep_most, deep_items = LEVELS[min(level, len(LEVELS) - 1)]
    say = lambda t, n=most: _s(" ".join(U._sentences(U.no_advice(t))[:n]))
    today = today or dt.date.today()
    company = company or str(g("company") or "")
    bond = bond or str(g("bond") or "")
    analysts = g("analysts")
    analysts = ", ".join(map(str, analysts)) if isinstance(analysts, list) and analysts else analysts
    price = (f"{m.pitch.clean:.2f} / " + (f"{m.now.clean:.2f}" if m.now else RP.missing("price now"))
             if m.pitch else RP.missing("price"))
    ytw = (f"{m.pitch.ytw * 100:.2f}% / " + (f"{m.now.ytw * 100:.2f}%" if m.now else RP.missing("price now"))
           if m.pitch else RP.missing("price"))
    calls = calls_text if calls_text and len(calls_text) <= 60 else \
        "; ".join(f"{d.year} {p:.2f}" for d, p in m.calls[:4])
    pitch_call = str(g("pitch_call") or "").upper()
    facts = [("Analysts", RP.value_or_missing(analysts)), ("Industry", RP.value_or_missing(g("industry"))),
             ("Company", RP.value_or_missing(company)), ("Bond", RP.value_or_missing(bond)),
             ("CUSIP", RP.value_or_missing(cusip)), ("Coupon / maturity", f"{m.coupon:.3f}% / {day(m.maturity, True)}"),
             ("Rating", RP.value_or_missing(U.ratings(u))), ("Call schedule", RP.value_or_missing(calls)),
             ("Our pitch", " ".join(x for x in (pitch_call, f"on {day(m.pitch_date, True)}") if x)),
             ("Price then / now", price), ("YTW then / now", ytw),
             ("New quarter", RP.value_or_missing(g("new_period") or filing_label))]
    header = RP.Header(f"{company or MISSING}: {bond or MISSING}",
                       f"{REPORT_NAME} · {RP.value_or_missing(g('new_period') or filing_label, 'quarter')}", facts,
                       company_logo, REPORT_NAME, day(today))

    changed = str(g("thesis_changed") or "").lower()
    verdict = {"no": "The thesis still holds.", "partly": "The thesis has partly changed.",
               "yes": "The thesis has changed."}.get(changed, RP.missing("whether the thesis changed") + ".")
    period = g("new_period") or filing_label or "this quarter"

    thesis = [_s("**At the pitch:**", say(g("thesis_summary")) or MISSING),
              _s(f"**After {period}:**", verdict, say(g("thesis_now") or g("headline")))]
    thesis += [_s(f"**{str(t.get('point', '')).strip()} ({_word(t.get('status')) or '?'}):**", say(t.get("evidence")))
               for t in u.items("thesis_points")[:items]]
    sections = [RP.Section("Investment Thesis, Then and Now", thesis,
                           [f for f in (thesis_table(u, items), yield_chart(m)) if f is not None])]

    risks = []
    for r in risks_of(u)[:items]:
        risks.append(_s(f"**{r.get('risk', '')} ({_word(r.get('status')) or '?'}):**", say(r.get("what_changed")),
                        say(r.get("credit_impact"), min(most, 2))))
        kind = _word(r.get("mitigant_status"))
        if r.get("mitigant") or r.get("mitigant_now"):
            risks.append(_s(f"**Mitigant{f' ({kind})' if kind else ''}:**", say(r.get("mitigant"), 1),
                            say(r.get("mitigant_now"), min(most, 2))))
    sections.append(RP.Section("Risks and Mitigants", risks or [MISSING],
                               [f for f in (risk_table(u, items), metrics_chart(u)) if f is not None]))

    deep = [_s(f"**{str(d.get('topic', '')).strip()}:**", say(d.get("finding"), deep_most))
            for d in u.items("deep_dive")[:deep_items]]
    if not deep:                                           # a reply saved before the deep dive was asked for
        deep = [_s(f"**{x.get('name', '')}:**", f"{x.get('at_pitch') or MISSING} at the pitch, "
                   f"{x.get('now') or MISSING} now.", say(x.get("reading"))) for x in u.items("metrics")[:deep_items]]
    deep += [_s(f"**{(str(e.get('date') or '') + ' ' + str(e.get('event') or '')).strip()} "
                f"({_word(e.get('impact')) or '?'}):**", say(e.get("why"), 2))
             for e in u.items("events")[:deep_items - 2]]
    rated = say(U.rating_change(u), 2)
    if rated:
        deep.append(f"**Ratings:** {rated}")
    figures = [f for f in (year_chart(u), metrics_table(u, deep_items)) if f is not None]
    sections.append(RP.Section("What This Quarter Changed", deep or [MISSING], figures))

    moved = U.call_reading(before, after).split(": ", 1)[-1] if before.level != after.level else ""
    price_par = m.readings() + [_s(f"**Call likelihood {before.level.lower()} at the pitch, "
                                   f"{after.level.lower()} now:**", moved, " ".join(after.reasons[:max(deep_most - 2, 1)]))]
    cc = g("call_comment") if isinstance(g("call_comment"), dict) else {}
    if cc.get("what_management_said"):
        price_par.append(_s("**Management:**", say(cc["what_management_said"], 2)))
    sections.append(RP.Section("Price, Yield and Call Likelihood", price_par))

    supports, against = pitch_case(u)
    call_ = f"the pitch's {pitch_call} call" if pitch_call else "the pitch's call"
    means = [_s(f"**Supports {call_}:**", _list([U.no_advice(x) for x in supports], deep_items) or
                "nothing new this quarter"),
             _s(f"**Cuts against {call_}:**", _list([U.no_advice(x) for x in against], deep_items) or
                "nothing new this quarter")]
    watch = _list([U.no_advice(w) for w in (g("watch_next") or []) if w] if isinstance(g("watch_next"), list) else [],
                  deep_items)
    if watch:
        means.append(_s("**Next quarter shows:**", watch))
    found, total = u.checked
    means.append("Sources: our pitch and the company's filings" + (
        f"; {found} of {total} quotes were found on their pages by Credit Wizard." if total else "."))
    sections.append(RP.Section("What It Means for the Pitch", means))
    for s in sections:
        s.flow = True
    return header, sections


# How much is said at each level of shortening: (sentences a paragraph, items) for the thesis and the risks, then for
# what the quarter changed, which is shortened last.
LEVELS = ((3, 6, 4, 6), (2, 5, 4, 6), (2, 4, 4, 6), (1, 5, 4, 6), (1, 4, 4, 6), (1, 4, 3, 5), (1, 4, 2, 4))


def _list(parts: list, n: int) -> str:
    return "; ".join(str(p).strip().rstrip(".;") for p in parts[:n] if str(p).strip())


def pitch_case(u: U.Update) -> tuple:
    """(what supports the pitch's call, what cuts against it), as the AI lists them; from the statuses of the reasons
    and risks when it did not."""
    d = u.get("decision") if isinstance(u.get("decision"), dict) else {}
    got = [[str(x) for x in d.get(k) or [] if x] if isinstance(d.get(k), list) else [] for k in ("supports", "against")]
    if any(got):
        return tuple(got)
    pick = lambda words: [f"{t.get('point')} ({_word(t.get('status'))})" for t in u.items("thesis_points")
                          if _word(t.get("status")) in words] + \
        [f"{r.get('risk')} ({_word(r.get('status'))})" for r in u.items("risks") if _word(r.get("status")) in words]
    return pick(("stronger", "holds", "mitigated", "resolved")), pick(("weaker", "broken", "new", "worse"))


READABLE = 8.2         # points: the review is shortened before its type gets smaller than this
KEEP = 3               # thesis, risks, what changed: never dropped


def make(*args, max_pages: int = 2, **kw) -> tuple:
    """(Header, Made): the review in full if it fits two pages in readable type, else with fewer sentences and items."""
    look = replace(RP.LOOK, smallest=READABLE)
    small = replace(look, body_size=READABLE)
    for level in range(len(LEVELS)):
        header, sections = report(*args, level=level, **kw)
        if not RP.build(header, sections, max_pages=max_pages, look=small).fits:
            continue                                       # too long even in the smallest type: say less
        made = RP.build(header, sections, max_pages=max_pages, look=look)
        return header, made
    return header, render(header, sections, max_pages)


def render(header: RP.Header, sections: list, max_pages: int = 2) -> RP.Made:
    """The PDF. If the pages overflow at the smallest type, the last sections are dropped (never the first three)."""
    made = RP.build(header, sections, max_pages=max_pages)
    while not made.fits and len(sections) > KEEP:
        sections = sections[:-1]
        made = RP.build(header, sections, max_pages=max_pages)
    return made


def word(header: RP.Header, made: RP.Made) -> bytes:
    """The review as a Word document (.docx): the same sections as the PDF, in the sizes that fit its pages."""
    from . import report_docx
    return report_docx.build(header, made.sections, report_docx.fitted(made))
