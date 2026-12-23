"""Each holding's expected loss, fixed charge coverage (FCCR) and leverage, and where each figure came from.

Nothing here is calculated: every figure is read from what the team gives the app, in this order (the first that
has it wins, figure by figure):

    1. the holdings sheet's own columns: "Expected loss (% of par)", "FCCR (x)", "Leverage (x)" (engine/portfolio)
    2. the company's CREDIT underwriting model (.xlsx): the Output tab's FCCR, (Adj. EBITDA - Capex) / Interest, and
       Debt / Adj. EBITDA, for the last twelve months (LTM), else the latest actual year
    3. the company's pitch deck (.pptx or .pdf): the FCCR and net leverage rows of its tables (LTM, else the latest
       actual year, else the first projected year of the base case) and the expected loss it prints

    read_file(data, name)        -> Read: the company the file is about and the figures in it
    match(positions, read)       -> index of the holding the file is for, or None (with the reason)
    fill(positions, reads)       -> ([Position] with .credit filled, [notes])
    mark_example(positions)      -> the example portfolio's figures marked as made up

Units: expected loss in % of par; FCCR and leverage as multiples (x).
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field, replace
from typing import Optional

from .portfolio import CREDIT_NAMES, Figure

FIELDS = ("expected_loss", "fccr", "leverage")
EXAMPLE_SOURCE = "example figure, made up (not the company's real number)"
# Output tab rows of the CREDIT model, best first
# (Adj. EBITDA - Capex) / Interest is the fund's FCCR; the template's own "FCCR" row also takes off leases and debt due
MODEL_ROWS = {"fccr": ("(Adj. EBITDA - Capex) / Interest", "FCCR"),
              "leverage": ("Debt / Adj. EBITDA", "Total Debt / Adj. EBITDA", "Net Debt / Adj. EBITDA")}
# words that say nothing about which company a name means
NOISE = {"inc", "incorporated", "corp", "corporation", "co", "company", "companies", "holdings", "holding", "group",
         "ltd", "limited", "llc", "lp", "l", "p", "plc", "sa", "nv", "ag", "the", "and", "of", "credit", "model",
         "underwriting", "pitch", "deck", "report", "base", "downside", "case", "final", "v", "xlsx", "pptx", "pdf",
         "notes", "senior", "secured", "due", "bond", "bonds"}


@dataclass
class Read:
    name: str                              # the file's name
    company: str = ""                      # the company the file says it is about ("" if it doesn't say)
    figures: dict = field(default_factory=dict)      # {field: Figure}
    problem: str = ""                      # why nothing could be read


def _period_pick(row: dict) -> Optional[str]:
    """LTM, else the latest actual year, else the first projected year."""
    if not row:
        return None
    if row.get("LTM") is not None:
        return "LTM"
    actual = sorted(k for k, v in row.items() if v is not None and str(k).endswith("A"))
    projected = sorted(k for k, v in row.items() if v is not None and str(k).endswith("P"))
    if actual and projected and int(projected[0][:4]) > int(actual[-1][:4]) + 1:
        return projected[0]                  # the years between have no meaningful figure (EBITDA below zero): too old
    if actual:
        return actual[-1]
    return projected[0] if projected else None


def from_model(data: bytes, name: str) -> Read:
    """FCCR and leverage from a CREDIT team underwriting model's Output tab."""
    from . import model_loader as ml
    out = Read(name)
    try:
        m = ml.load_team_model(io.BytesIO(data), name=name)
    except (ml.ModelFormatError, KeyError, ValueError, OSError) as e:
        out.problem = f"not read as a CREDIT underwriting model ({str(e)[:120]})"
        return out
    except Exception as e:                                   # noqa: BLE001 - a broken upload never stops the page
        out.problem = f"couldn't be opened ({type(e).__name__})"
        return out
    out.company = str(m.company or "").strip()
    rows = {str(k).strip(): v for k, v in (m.output_rows or {}).items()}
    for fld, labels in MODEL_ROWS.items():
        for label in labels:
            row = rows.get(label) or {}
            key = _period_pick(row)
            if key is None:
                continue
            what = "net debt / Adj. EBITDA" if label.lower().startswith("net") else \
                "debt / Adj. EBITDA" if fld == "leverage" else "(Adj. EBITDA - capex) / interest"
            out.figures[fld] = Figure(float(row[key]), f"model: {name} ({m.scenario_name}, {key}, {what})")
            break
    if not out.figures:
        out.problem = "the model's Output tab has no FCCR or leverage row"
    return out


def _deck_value(v) -> Optional[float]:
    if isinstance(v, (int, float)):
        return float(v)
    t = re.sub(r"[%x×\s]", "", str(v or ""))
    try:
        return float(t)
    except ValueError:
        return None


def from_deck(data: bytes, name: str) -> Read:
    """FCCR, net leverage and expected loss from a pitch deck (.pptx, or a deck or report saved as .pdf)."""
    from . import deck_report as dr
    out = Read(name)
    try:
        deck = dr.read(data, name)
        facts, _ = dr.facts_of(deck)
        figs, where = dr.figures_of(deck)
    except Exception as e:                                   # noqa: BLE001 - a broken upload never stops the page
        out.problem = f"couldn't be read ({str(e)[:120] or type(e).__name__})"
        return out
    out.company = str(facts.get("company") or "").strip()
    kind = "pitch deck" if name.lower().endswith(".pptx") else "pitch document"
    unit = "slide" if name.lower().endswith(".pptx") else "page"
    for fld, key in (("fccr", "fccr"), ("leverage", "net_leverage")):
        cases = figs.get(key) or {}
        row = cases.get("Base case") or next(iter(cases.values()), {})
        pick = _period_pick(row)
        if pick is None:
            continue
        what = "net debt / EBITDA" if fld == "leverage" else "FCCR"
        out.figures[fld] = Figure(float(row[pick]), f"{kind}: {name}, {unit} {where.get(key, '?')} ({pick}, {what})")
    el = _deck_value(figs.get("expected_loss"))
    if el is not None and 0 <= el <= 100:
        out.figures["expected_loss"] = Figure(el, f"{kind}: {name}, {unit} {where.get('expected_loss', '?')}")
    if not out.figures:
        out.problem = "no FCCR, leverage or expected loss found in its tables"
    return out


def read_file(data: bytes, name: str) -> Read:
    low = name.lower()
    if low.endswith((".xlsx", ".xlsm")):
        return from_model(data, name)
    if low.endswith((".pptx", ".pdf")):
        return from_deck(data, name)
    return Read(name, problem="isn't a .xlsx model or a .pptx/.pdf deck")


# ----------------------------------------------------------------------------------------------- which holding
def _words(text: str) -> list:
    return [w for w in re.split(r"[^a-z0-9]+", str(text or "").lower()) if w and w not in NOISE]


def _score(p, read: Read) -> int:
    """How surely the file is about this holding: 0 = not at all."""
    hold = _words(p.company)
    if not hold:
        return 0
    file_words = set(_words(read.company)) | set(_words(re.sub(r"\.[a-z]+$", "", read.name.lower())))
    score = 0
    if hold[0] in file_words:                                # the company's first word ("xpo", "charter", ...)
        score += 2 + sum(1 for w in hold[1:] if w in file_words)
    elif read.company and _words(read.company) and _words(read.company)[0] in set(hold):
        score += 2
    tick = (p.ticker or "").lower()
    name_tokens = set(re.split(r"[^a-z0-9]+", read.name.lower())) | set(re.split(r"[^a-z0-9]+", read.company.lower()))
    if len(tick) >= 2 and tick in name_tokens:
        score += 2
    return score


def match(positions: list, read: Read) -> tuple:
    """(index of the holding the file is about, or None, why not)."""
    scores = [(_score(p, read), i) for i, p in enumerate(positions)]
    best = max((s for s, _ in scores), default=0)
    if best <= 0:
        return None, "no holding's company or ticker matches it"
    top = [i for s, i in scores if s == best]
    if len(top) > 1:
        return None, "it could be for more than one holding (" + ", ".join(positions[i].company for i in top[:3]) \
            + ")"
    return top[0], ""


def fill(positions: list, reads: list) -> tuple:
    """([Position] with each holding's missing figures filled from its files, [notes for the screen]).
    The sheet's own figures always win; a model wins over a deck; the first file of a kind wins."""
    order = sorted(reads, key=lambda r: 0 if r.name.lower().endswith((".xlsx", ".xlsm")) else 1)
    found = [dict(p.credit) for p in positions]
    notes = []
    for r in order:
        if r.problem:
            notes.append(f"{r.name}: {r.problem}.")
            continue
        i, why = match(positions, r)
        if i is None:
            notes.append(f"{r.name}: not used, because {why}. Name the file after the company or its ticker.")
            continue
        used = [f for f in FIELDS if f in r.figures and f not in found[i]]
        for f in used:
            found[i][f] = r.figures[f]
        skipped = [f for f in FIELDS if f in r.figures and f not in used]
        line = f"{r.name} → {positions[i].company}: "
        line += ("used its " + ", ".join(CREDIT_NAMES[f] for f in used)) if used else "nothing new"
        if skipped:
            line += " (the sheet or an earlier file already gives its " + ", ".join(CREDIT_NAMES[f] for f in skipped) \
                + ")"
        notes.append(line + ".")
    return [replace(p, credit=c) for p, c in zip(positions, found)], notes


def mark_example(positions: list) -> list:
    """The example portfolio's credit figures are made up: say so on each one."""
    return [replace(p, credit={k: Figure(v.value, EXAMPLE_SOURCE, True) for k, v in p.credit.items()})
            for p in positions]
