"""The quarterly pitch update as a 2-page PDF, on the pitch report's page (engine/report_pdf.py): the title band
with the logos, a strip of facts (analysts, industry, company, bond, quarter), then one section per topic with the
writing on the left and a chart or small table on the right. Anything the app or the AI did not find reads
"Missing info".

    report(update, market, before, after, ...) -> (Header, [Section])   what the update says, in reading order
    render(header, sections)                   -> report_pdf.Made       the PDF (the last sections are shortened,
                                                                         then dropped, if two pages overflow)
    word(header, made)                         -> bytes                 the same update as a Word document

The figures the app worked out (price, yields, call likelihood) come from the app; the reading of the filings
comes from the AI's checked answer. Every paragraph says what the change means for us as bondholders.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional

from . import pitch_update as U
from . import report_pdf as RP

MISSING = RP.MISSING
REPORT_NAME = "Quarterly Pitch Update"
STATUS_COLOUR = {"stronger": "good", "holds": "good", "weaker": "warn", "broken": "bad", "new": "bad",
                 "worse": "bad", "unchanged": "", "mitigated": "good", "resolved": "good", "positive": "good",
                 "negative": "bad", "neutral": ""}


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
    return s.split()[0] if s else ""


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


def _status_table(title: str, head: str, items: list, name_key: str, status_key: str) -> Optional[RP.SmallTable]:
    rows, colours = [], {}
    for t in items[:6]:
        w = _word(t.get(status_key))
        rows.append([str(t.get(name_key, ""))[:60], w.capitalize() or MISSING])
        if STATUS_COLOUR.get(w):
            colours[(len(rows) - 1, 1)] = STATUS_COLOUR[w]
    return RP.SmallTable(title, [head, "Now"], rows, colours, widths=[0.72, 0.28]) if rows else None


def thesis_table(u: U.Update) -> Optional[RP.SmallTable]:
    return _status_table("Reasons of the pitch, now", "Reason", u.items("thesis_points"), "point", "status")


def risk_table(u: U.Update) -> Optional[RP.SmallTable]:
    return _status_table("Risks since the pitch", "Risk", u.items("risks"), "risk", "status")


def metrics_chart(u: U.Update) -> Optional[RP.Chart]:
    """The ratios (x) with a figure at the pitch and now: leverage, coverage and the like share one scale; dollar
    amounts and percentages stay in the writing."""
    cats, a, b = [], [], []
    for x in u.items("metrics"):
        p, n = number(x.get("at_pitch")), number(x.get("now"))
        if p is None or n is None or unit_of(x.get("at_pitch")) != "x" or unit_of(x.get("now")) != "x":
            continue
        cats.append(str(x.get("name", ""))[:22])
        a.append(p)
        b.append(n)
    if not cats:
        return None
    refs = [(1.5, "1.50x FCCR hurdle")] if any(re.search(r"fccr|fixed charge", c, re.I) for c in cats) else []
    return RP.Chart("Credit ratios at the pitch and now", cats[:4], [("At the pitch", a[:4]), ("Now", b[:4])],
                    fmt="{:.2f}x", refs=refs, note="As the pitch and the new filings give them.")


def metrics_table(u: U.Update) -> Optional[RP.SmallTable]:
    rows, colours = [], {}
    for x in u.items("metrics")[:7]:
        rows.append([str(x.get("name", ""))[:34], str(x.get("at_pitch") or MISSING), str(x.get("now") or MISSING)])
        colour = {"better": "good", "worse": "bad"}.get(_word(x.get("reading")))
        if colour:
            colours[(len(rows) - 1, 2)] = colour
    if not rows:
        return None
    return RP.SmallTable("Key numbers", ["", "At the pitch", "Now"], rows, colours, widths=[0.46, 0.27, 0.27])


def verdict_tiles(u: U.Update) -> RP.Tiles:
    conf = u.get("confidence") if isinstance(u.get("confidence"), dict) else {}
    chk = u.get("call_check") if isinstance(u.get("call_check"), dict) else {}
    changed = str(u.get("thesis_changed") or "").strip().lower()
    return RP.Tiles("The update at a glance", [
        ("Thesis changed", changed.capitalize() or MISSING, ""),
        ("Confidence", {"unchanged": "Same"}.get(str(conf.get("direction") or "").lower(),
                                                   str(conf.get("direction") or MISSING).capitalize()), ""),
        ("Call still fits", ("Yes" if chk.get("still_fits") else "No") if chk else MISSING,
         f"suggested {str(chk['suggested']).upper()}" if chk.get("suggested") else "")])


# ------------------------------------------------------------------------------------------- the report

def report(u: U.Update, m: U.Market, before: U.CallOdds, after: U.CallOdds, company: str = "", bond: str = "",
           cusip: str = "", filing_label: str = "", calls_text: str = "", today: Optional[dt.date] = None,
           company_logo: Optional[bytes] = None) -> tuple:
    """(Header, [Section]) for report_pdf.build."""
    g = u.get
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
             ("Rating", RP.value_or_missing(g("rating"))), ("Call schedule", RP.value_or_missing(calls)),
             ("Pitch", " ".join(x for x in (pitch_call, f"on {day(m.pitch_date, True)}") if x)),
             ("Price then / now", price), ("YTW then / now", ytw),
             ("New quarter", RP.value_or_missing(g("new_period") or filing_label))]
    header = RP.Header(f"{company or MISSING}: {bond or MISSING}",
                       f"{REPORT_NAME} · {RP.value_or_missing(g('new_period') or filing_label, 'quarter')}", facts,
                       company_logo, REPORT_NAME, day(today))

    chk = g("call_check") if isinstance(g("call_check"), dict) else {}
    conf = g("confidence") if isinstance(g("confidence"), dict) else {}
    changed = str(g("thesis_changed") or "").lower()
    verdict = {"no": "The thesis still holds.", "partly": "The thesis has partly changed.",
               "yes": "The thesis has changed."}.get(changed, RP.missing("whether the thesis changed") + ".")
    bottom = []
    if g("business"):
        bottom.append(_s("**The company:**", g("business")))
    bottom.append(_s("**Our thesis:**", g("thesis_summary") or MISSING))
    bottom.append(_s("**Now:**", verdict, g("headline")))
    bottom.append(_s(f"**Confidence {conf.get('direction') or 'not stated'}:**",
                     "; ".join(str(w) for w in (conf.get("why") or [])[:3]) or MISSING))
    if chk:
        bottom.append(_s(f"**Our {pitch_call or 'original'} call "
                         f"{'still fits' if chk.get('still_fits') else 'no longer fits'}"
                         + (f" (suggested: {str(chk['suggested']).upper()})" if chk.get("suggested") else "") + ":**",
                         chk.get("why")))
    sections = [RP.Section("Bottom Line", bottom, verdict_tiles(u))]

    moved = U.call_reading(before, after).split(": ", 1)[-1] if before.level != after.level else ""
    price_par = m.readings() + [_s(f"**Call likelihood {before.level.lower()} at the pitch, "
                                   f"{after.level.lower()} now:**", moved, " ".join(after.reasons[1:2]))]
    cc = g("call_comment") if isinstance(g("call_comment"), dict) else {}
    if cc.get("what_management_said"):
        price_par.append(_s("**Management:**", cc["what_management_said"],
                            f"({cc['effect']})" if cc.get("effect") else ""))
    sections.append(RP.Section("Price, Yield and Call Likelihood", price_par, yield_chart(m)))

    points = [_s(f"**{str(t.get('point', '')).strip()} ({_word(t.get('status')) or '?'}):**", t.get("evidence"))
              for t in u.items("thesis_points")]
    sections.append(RP.Section("Thesis Check", points or [MISSING], thesis_table(u)))

    nums = [_s(f"**{x.get('name', '')}:**", f"{x.get('at_pitch') or MISSING} at the pitch, "
               f"{x.get('now') or MISSING} now.", x.get("reading")) for x in u.items("metrics")]
    sections.append(RP.Section("Key Numbers, Pitch Against Now", nums or [MISSING],
                               metrics_chart(u) or metrics_table(u)))

    risks = [_s(f"**{r.get('risk', '')} ({_word(r.get('status')) or '?'}):**", r.get("what_changed"),
                r.get("credit_impact")) for r in u.items("risks")]
    sections.append(RP.Section("Risks Grown or Mitigated", risks or [MISSING], risk_table(u)))

    events = [_s(f"**{(str(e.get('date') or '') + ' ' + str(e.get('event') or '')).strip()} "
                 f"({_word(e.get('impact')) or '?'}):**", e.get("why")) for e in u.items("events")]
    sections.append(RP.Section("New Events and Announcements",
                               events or ["No new events since the pitch, as the filings read."]))
    watch = [str(w) for w in (g("watch_next") or [])]
    if watch:
        sections.append(RP.Section("What to Watch Next Quarter", ["; ".join(watch) + "."]))
    found, total = u.checked
    sections[-1].paragraphs.append(f"Sources: our pitch and the company's filings; {found} of {total} quotes were "
                                   "found on their pages by Credit Wizard. A suggestion only: the team decides.")
    return header, sections


KEEP = 4               # Bottom line, price, thesis check, key numbers: always kept


def render(header: RP.Header, sections: list, max_pages: int = 2) -> RP.Made:
    """The PDF. If two pages overflow at the smallest type, the later sections keep their first two paragraphs and
    their last, then the last sections are dropped (never the first four)."""
    made = RP.build(header, sections, max_pages=max_pages)
    if made.fits:
        return made
    trimmed = [s if i < KEEP or len(s.paragraphs) <= 3 else
               RP.Section(s.title, s.paragraphs[:2] + s.paragraphs[-1:], s.figure, s.wide)
               for i, s in enumerate(sections)]
    made = RP.build(header, trimmed, max_pages=max_pages)
    while not made.fits and len(trimmed) > KEEP:
        trimmed = trimmed[:-1]
        made = RP.build(header, trimmed, max_pages=max_pages)
    return made


def word(header: RP.Header, made: RP.Made) -> bytes:
    """The update as a Word document (.docx), with the same sections the PDF ended up holding (render may shorten or
    drop the last ones to fit two pages; the Word copy says exactly what the PDF says)."""
    from . import report_docx
    return report_docx.build(header, made.sections)
