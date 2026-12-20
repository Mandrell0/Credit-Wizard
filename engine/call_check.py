"""Milestone 19 part C: does the deck agree with the call?

Since Milestone 16 every takeaway bullet the app writes ends with what it means for bondholders ("good for us",
"a risk for us", "protects us", "cheap", "rich", ...), and Milestone 18's default lessons start with "**Risk:**" or
"**Mitigant:**". This module reads those words back:

- `lean(text)`  : +1 if a bullet is good for bondholders, -1 if bad, 0 if it only describes.
- `check(...)`  : counts the deck's bullets, scores them against the call (BUY / HOLD / SELL) and lists warnings
                  when the deck, the fair value or the yield argues the other way.

It never changes the call or the slides: it only reports.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

# ------------------------------------------------------------------------------------------- the word lists
# Taken from the bullets engine/commentary.py, interpret.py, deck_premake.py, deck_cw.py, deck_standard.py and
# default_lessons.py actually write. Each entry is a regular expression, matched on lower-case text.
# Longer phrases are matched first and blanked out, so "default risk looks low" is not also read as "risk".

GOOD = [
    r"good for us", r"good for (?:the )?credit", r"protects? us", r"supports? (?:the credit|the bond|bondholders)",
    r"supports? a buy", r"a point for our bond", r"credit is improving", r"interest stays covered",
    r"interest is safe", r"still out of distress", r"default risk looks low", r"a good fallback",
    r"far from that path", r"comfortably covered", r"management is conservative", r"looks? credible",
    r"the safer view", r"no covenant default", r"stays? manageable", r"still pays well", r"helps coverage",
    r"lift interest coverage", r"a growing business", r"wider margins", r"more cash to (?:cover|meet)",
    r"earnings rise to carry the debt", r"caps new debt", r"the fewest", r"looks? affordable",
    r"pays us for the risk", r"more like a cushion", r"limits how much management could re-lever",
    r"overpricing the risk", r"overpay", r"nothing matures before our bond", r"no default risk", r"deleveraging", r"supports?", r"\bcheap\b", r"\bbetter\b",
]

BAD = [
    r"(?:a )?risk (?:for|to) us", r"bad for us", r"worse for us", r"hurts? us", r"at risk",
    r"argues against a buy", r"credit is weakening", r"weaker for credit", r"(?:a )?drag on the credit",
    r"a weak fallback", r"default risk is real", r"in distress\.", r"dilutes? our claim", r"(?:re)?paid (?:first|before us)",
    r"ahead of us", r"prime us", r"priming", r"at bondholders' expense", r"on that path", r"barely limited",
    r"thin cushion", r"thinner margins", r"less cash to cover", r"less is left to cover", r"shrinking top line",
    r"same debt (?:weighs more|heavier)", r"burns cash", r"a tight test", r"could trip", r"breaks the covenant",
    r"protect the company more than they protect us", r"no way out", r"out of our reach", r"no [\w.]+ blocker",
    r"little reward", r"lever up", r"without limit", r"unlimited", r"won't stop", r"can't repay", r"threaten",
    r"needs funding", r"looser", r"\bweak(?:er|ening)?\b", r"\brich\b", r"\bworse\b", r"\brisks?\b",
]

# Words that turn the next phrase around ("not a risk", "no default risk", "don't threaten payment").
NEGATIONS = {"not", "no", "never", "without", "nor", "don't", "doesn't", "isn't", "won't", "cannot", "can't"}

# Bullets that explain a measure rather than judge it (a formula, or the opening line of a slide).
EXPLAINERS = re.compile(r"^(?:[^:=]{1,45}\s[=≈]\s|these tests never cause a default|the altman z-score combines|"
                        r"our bond ranks with the unsecured claims)", re.I)

# Milestone 18's default lessons: "**Risk:** ...", "**Mitigant:** ...", "**Context:** ..."
LABEL = re.compile(r"^\s*\**\s*(risk|mitigant|context)\s*:", re.I)
BOLD_HEAD = re.compile(r"^\s*\*\*(.+?)\*\*")

_GOOD = [re.compile(p) for p in GOOD]
_BAD = [re.compile(p) for p in BAD]


def _negated(text: str, start: int) -> bool:
    """Is the phrase starting at `start` turned around by one of the two words before it (same clause only)?"""
    clause = re.split(r"[,.;:!?]", text[:start])[-1]
    words = re.findall(r"[a-z']+", clause)[-2:]
    return any(w in NEGATIONS or w.endswith("n't") for w in words)


def _score(text: str) -> int:
    """Good phrases minus bad phrases (each flipped when negated)."""
    text = text.lower().replace("’", "'")
    found = []
    for sign, patterns in ((1, _GOOD), (-1, _BAD)):
        for p in patterns:
            for m in p.finditer(text):
                found.append((m.start(), m.end(), sign))
    found.sort(key=lambda f: (-(f[1] - f[0]), f[0]))      # longest phrases first
    taken, total = [], 0
    for a, b, sign in found:
        if any(a < tb and b > ta for ta, tb in taken):      # overlaps a longer phrase already counted
            continue
        taken.append((a, b))
        total += -sign if _negated(text, a) else sign
    return total


def lean(text: str) -> int:
    """+1 if the bullet is good for bondholders, -1 if bad, 0 if it only describes (or the two cancel out)."""
    if not isinstance(text, str) or not text.strip():
        return 0
    label = LABEL.match(text)
    if label:
        return {"risk": -1, "mitigant": 1, "context": 0}[label.group(1).lower()]
    if EXPLAINERS.match(text.replace("**", "")):
        return 0
    head = BOLD_HEAD.match(text)
    if head:                                          # a bold lead-in is the bullet's point, when it judges
        s = _score(head.group(1))
        if s:
            return 1 if s > 0 else -1
    s = _score(text.replace("**", ""))
    return (s > 0) - (s < 0)


# ------------------------------------------------------------------------------------------- the check

@dataclass
class SlideLean:
    title: str
    for_: int
    against: int

    @property
    def net(self) -> int:
        return self.for_ - self.against


@dataclass
class CallCheck:
    call: str                           # "BUY", "HOLD", "SELL" (or "" when no call is set)
    for_: int                           # bullets good for bondholders
    against: int                        # bullets bad for bondholders
    neutral: int                        # bullets that only describe
    score: str                          # "18 bullets for, 7 against: fits a BUY"
    slides: list = field(default_factory=list)      # SlideLean per slide with any bullets, in deck order
    against_slides: list = field(default_factory=list)  # titles of the slides pulling hardest the other way
    warnings: list = field(default_factory=list)    # plain sentences; empty when the deck fits the call
    bullets: list = field(default_factory=list)     # (slide title, bullet, lean) for the findings file

    @property
    def ok(self) -> bool:
        return not self.warnings


def _call(call) -> str:
    c = str(call or "").strip().upper()
    return next((w for w in ("BUY", "SELL", "HOLD") if c.startswith(w)), "")


def _yield(v: float) -> str:
    return f"{v:.2%}" if abs(v) < 1 else f"{v:.2f}%"


def _bullets(sec) -> list:
    lines = list(getattr(sec, "commentary", []) or []) + list(getattr(sec, "row_commentary", []) or [])
    return [b for b in lines if isinstance(b, str) and b.strip()]


def check(sections: list, call: str, fair_clean: Optional[float] = None, clean_price: Optional[float] = None,
          ytw: Optional[float] = None, fair_ytw: Optional[float] = None) -> CallCheck:
    """Count the deck's takeaways for and against the bondholders and say whether they fit the call.
    sections: the deck's engine.slides.Section objects (their commentary and per-row bullets are read).
    fair_clean / clean_price: fair clean price and today's clean price. ytw / fair_ytw: the bond's yield to worst
    and the fair yield (decimals or percents, as long as both use the same)."""
    call = _call(call)
    out = CallCheck(call, 0, 0, 0, "")
    for sec in sections:
        title = getattr(sec, "title", "") or getattr(sec, "name", "")
        sl = SlideLean(title, 0, 0)
        for b in _bullets(sec):
            x = lean(b)
            out.bullets.append((title, b, x))
            if x > 0:
                sl.for_ += 1
            elif x < 0:
                sl.against += 1
            else:
                out.neutral += 1
        out.for_ += sl.for_
        out.against += sl.against
        if sl.for_ or sl.against:
            out.slides.append(sl)

    f, a = out.for_, out.against
    head = f"{f} bullet{'s' if f != 1 else ''} for, {a} against"
    if call == "HOLD":
        balanced = abs(f - a) <= max(2, 0.2 * (f + a))
        out.score = f"{head}: " + ("balanced, which fits a HOLD" if balanced else
                                   "leans for the bond" if f > a else "leans against the bond")
        return out                                 # HOLD: shown as balanced or leaning, never a warning
    if call not in ("BUY", "SELL"):
        out.score = f"{head} (no call set)"
        return out

    wanted = 1 if call == "BUY" else -1             # which way the deck should lean
    net = f - a
    out.score = f"{head}: " + (f"fits a {call}" if net * wanted > 0 else
                               f"evenly split for a {call}" if net == 0 else f"argues against a {call}")
    if net * wanted < 0:
        other = sorted((s for s in out.slides if s.net * wanted < 0), key=lambda s: s.net * wanted)
        out.against_slides = [s.title for s in other[:3]]
        most = "against" if call == "BUY" else "for"
        out.warnings.append(f"Your deck argues the other way: most takeaways are {most} the bond ({f} for, {a} "
                            f"against) but the call is {call}."
                            + (" Slides pulling hardest the other way: " + "; ".join(out.against_slides) + "."
                               if out.against_slides else ""))

    if fair_clean is not None and clean_price is not None:
        if call == "BUY" and fair_clean < clean_price:
            out.warnings.append(f"The fair clean price ({fair_clean:.2f}) is below today's price ({clean_price:.2f}): "
                                "the bond looks rich, which argues against a BUY.")
        elif call == "SELL" and fair_clean > clean_price:
            out.warnings.append(f"The fair clean price ({fair_clean:.2f}) is above today's price ({clean_price:.2f}): "
                                "the bond looks cheap, which argues against a SELL.")
    if ytw is not None and fair_ytw is not None:
        if call == "BUY" and ytw < fair_ytw:
            out.warnings.append(f"The bond's yield to worst ({_yield(ytw)}) is below the fair yield "
                                f"({_yield(fair_ytw)}): it pays less than its risk is worth, which argues against a BUY.")
        elif call == "SELL" and ytw > fair_ytw:
            out.warnings.append(f"The bond's yield to worst ({_yield(ytw)}) is above the fair yield "
                                f"({_yield(fair_ytw)}): it pays more than its risk is worth, which argues against a SELL.")
    return out
