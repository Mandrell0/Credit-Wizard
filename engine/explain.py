"""Plain-English "open to see how" boxes.

Every number the engine produces travels with an Explanation: the inputs it
used, the math step by step, the assumptions, and the sources (document,
page, section, short quote). In Milestone 2 each one becomes a collapsible box.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Source:
    document: str          # e.g. "7.125% 2031 notes indenture"
    page: Optional[int]    # PDF page number (not the number printed on the page)
    section: str
    quote: str

    def to_text(self) -> str:
        page = f", p.{self.page}" if self.page else ""
        return f'{self.document}{page}, {self.section}: "{self.quote}"'


@dataclass
class Explanation:
    title: str
    inputs: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    is_estimate: bool = False

    def to_text(self) -> str:
        lines = [self.title + (" (ESTIMATE)" if self.is_estimate else "")]
        if self.inputs:
            lines.append("  Inputs:")
            lines += [f"    - {k}: {v}" for k, v in self.inputs.items()]
        if self.steps:
            lines.append("  Steps:")
            lines += [f"    {i}. {s}" for i, s in enumerate(self.steps, 1)]
        if self.assumptions:
            lines.append("  Assumptions:")
            lines += [f"    - {a}" for a in self.assumptions]
        if self.sources:
            lines.append("  Sources:")
            lines += [f"    - {s.to_text()}" for s in self.sources]
        return "\n".join(lines)


@dataclass
class Metric:
    """One displayed number: its value, how it is shown, its colour and its box."""
    label: str
    value: Optional[float]
    display: str
    color: str
    explanation: Explanation


# ---------------------------------------------------------------- formatting
# Team models are in $ thousands; we show $ millions.

def money(v_thousands: Optional[float], decimals: int = 0) -> str:
    if v_thousands is None:
        return "n.a."
    v = v_thousands / 1000.0
    sign = "-" if round(v, decimals) < 0 else ""             # (never "-$0mm")
    return f"{sign}${abs(v):,.{decimals}f}mm"


def ordinal(n: float) -> str:
    """93.2 -> "93rd"."""
    k = int(round(n))
    return f"{k}" + ("th" if 10 <= k % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(k % 10, "th"))


def times(v: Optional[float], decimals: int = 2) -> str:
    return "n.a." if v is None else f"{v:.{decimals}f}x"


def pct(v: Optional[float], decimals: int = 1) -> str:
    return "n.a." if v is None else f"{v * 100:.{decimals}f}%"
