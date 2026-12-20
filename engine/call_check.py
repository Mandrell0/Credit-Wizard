"""Milestone 19 part C: does the deck agree with the call?

After the deck is made, the app reads every takeaway on its slides. Each one already says what it means for us
(Milestone 16: "good for us", "a risk", "worse for us"...), and the default history's lines are marked Risk or
Mitigant (Milestone 18), so each bullet counts for the bond, against it, or neither. The score ("18 bullets for, 7
against: fits a BUY") and the warnings (a BUY that mostly argues against, the slides pulling hardest the other way,
a fair value that contradicts the call) are shown above the download button and go in the findings file. It never
changes the call or the slides: it only warns."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Optional

FOR = [r"good for (?:us|the bond|bondholders)", r"better for (?:us|the bond)", r"\bsupports?\b", r"\bprotects?\b",
       r"\bcushion\b", r"\bsafe\b", r"comfortabl", r"well above", r"pays (?:us )?well", r"good fallback",
       r"far better", r"\bmitigant\b", r"\bstrong(?:er)?\b", r"\bimprov", r"\bdeleverag", r"\bample\b",
       r"clears? (?:the|our) hurdle", r"\bcheap\b", r"defaults are rare", r"\blow default risk\b",
       r"still covered", r"room to spare", r"interest stays covered"]
AGAINST = [r"bad for (?:us|the bond|bondholders)", r"worse for (?:us|the bond)", r"\brisks?\b", r"\bwarning\b",
           r"\bweak(?:er)?\b", r"\bdrag\b", r"at risk", r"ahead of us", r"\bpriming\b", r"\btight(?:er)?\b",
           r"\brich\b", r"\bexpensive\b", r"\bbreach", r"\bshortfall\b", r"\bdistress", r"below (?:the|our) hurdle",
           r"little (?:is )?left", r"\boptimistic\b", r"\bconcern", r"\bthin\b", r"falls? short", r"\bloose\b"]
_FOR = [re.compile(p, re.I) for p in FOR]
_AGAINST = [re.compile(p, re.I) for p in AGAINST]
MIN_WORDS = 6               # shorter text is a label or a number, not a takeaway


def lean(text: str) -> int:
    """+1: the bullet argues for the bond, -1: against it, 0: neither (or both equally)."""
    t = text.strip()
    tag = re.match(r"^\W*(Risk|Mitigant|Context)\s*:", t, re.I)
    if tag:
        return {"risk": -1, "mitigant": 1}.get(tag.group(1).lower(), 0)
    f = sum(bool(p.search(t)) for p in _FOR)
    a = sum(bool(p.search(t)) for p in _AGAINST)
    return (f > a) - (a > f)


@dataclass
class Check:
    call: str
    n_for: int
    n_against: int
    by_slide: list = field(default_factory=list)      # [(slide title, for, against)]
    warnings: list = field(default_factory=list)

    @property
    def score(self) -> str:
        fits = {"Buy": self.n_for > self.n_against, "Sell": self.n_against > self.n_for}
        head = f"{self.n_for} bullet{'s' if self.n_for != 1 else ''} for, {self.n_against} against"
        if self.call in fits:
            return head + (f": fits a {self.call.upper()}." if fits[self.call] else
                           f": argues against a {self.call.upper()}.")
        if self.call == "Hold":
            diff = self.n_for - self.n_against
            return head + (": balanced, as a HOLD should be." if abs(diff) <= max(2, (self.n_for + self.n_against) // 5)
                           else f": leaning {'for' if diff > 0 else 'against'} the bond.")
        return head + "."

    def lines(self) -> list:
        return [f"Does the deck agree with the call ({self.call or 'no call made'})? {self.score}"] + self.warnings


def bullets_of(pptx_bytes: bytes) -> list:
    """[(slide title, [takeaway texts])] from a made deck: each paragraph of the slide's text boxes and table cells
    with enough words to be an argument."""
    from pptx import Presentation
    prs = Presentation(io.BytesIO(pptx_bytes))
    out = []
    for slide in prs.slides:
        texts = []
        for sh in slide.shapes:
            frames = []
            if sh.has_text_frame:
                frames.append(sh.text_frame)
            if getattr(sh, "has_table", False) and sh.has_table:
                frames += [c.text_frame for row in sh.table.rows for c in row.cells]
            for tf in frames:
                for p in tf.paragraphs:
                    t = "".join(r.text for r in p.runs).strip()
                    if not t:
                        continue
                    texts.append(t)
        if slide.shapes.title is not None and slide.shapes.title.has_text_frame:
            title = slide.shapes.title.text_frame.text.strip().split("\n")[0]
        elif texts:
            title = texts[0]
        out.append((title, [t for t in texts if len(t.split()) >= MIN_WORDS and t != title]))
    return out


def check(slides: list, call: str, fair_clean: Optional[float] = None, clean: Optional[float] = None,
          ytw: Optional[float] = None, fair_ytw: Optional[float] = None) -> Check:
    """slides: [(title, [bullets])]. call: "Buy" / "Hold" / "Sell" or ""."""
    c = Check(call, 0, 0)
    for title, items in slides:
        f = sum(1 for b in items if lean(b) > 0)
        a = sum(1 for b in items if lean(b) < 0)
        c.n_for += f
        c.n_against += a
        if f or a:
            c.by_slide.append((title, f, a))
    if call == "Buy" and c.n_against > c.n_for:
        c.warnings.append("Your deck argues the other way: most of its takeaways are against the bond, but the call "
                          "is BUY.")
    if call == "Sell" and c.n_for > c.n_against:
        c.warnings.append("Your deck argues the other way: most of its takeaways are for the bond, but the call is "
                          "SELL.")
    if call in ("Buy", "Sell") and c.warnings:
        sign = -1 if call == "Buy" else 1
        worst = sorted((s for s in c.by_slide if (s[1] - s[2]) * sign > 0), key=lambda s: -(s[1] - s[2]) * sign)[:3]
        if worst:
            c.warnings.append("The slides pulling hardest the other way: " + "; ".join(
                f"{t} ({f} for, {a} against)" for t, f, a in worst) + ".")
    if fair_clean is not None and clean is not None:
        if call == "Buy" and fair_clean < clean:
            c.warnings.append(f"BUY, but the fair value ({fair_clean:.2f}) is below today's price ({clean:.2f}): the "
                              "bond looks rich.")
        if call == "Sell" and fair_clean > clean:
            c.warnings.append(f"SELL, but the fair value ({fair_clean:.2f}) is above today's price ({clean:.2f}): the "
                              "bond looks cheap.")
    if ytw is not None and fair_ytw is not None:
        if call == "Buy" and ytw < fair_ytw:
            c.warnings.append(f"BUY, but the bond yields {ytw:.2f}%, less than the {fair_ytw:.2f}% a fair spread "
                              "gives.")
        if call == "Sell" and ytw > fair_ytw:
            c.warnings.append(f"SELL, but the bond yields {ytw:.2f}%, more than the {fair_ytw:.2f}% a fair spread "
                              "gives.")
    return c
