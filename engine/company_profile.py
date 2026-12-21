"""What a company does, in 2-3 sentences, for the competitor table's column hovers.

Taken word for word (no AI) from the start of "Item 1. Business" in the company's latest 10-K on SEC EDGAR. The
filing's boilerplate is skipped (who "we" refers to, forward-looking notices, website notes) and "we" / "our" become
"the company" / "its", so the text reads as a description. Saved in data/company_profiles.json by CIK, and worked
out again only when a newer 10-K is filed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from .default_research import to_pages

PROFILES = Path(__file__).resolve().parent.parent / "data" / "company_profiles.json"
MAX_SENTENCES = 3
MAX_CHARS = 520
RULES_VERSION = 2          # raise when the rules below change, so saved texts are worked out again

# "BUSINES S": some filings' HTML splits a heading's letters into pieces, which come out with a space between
_ITEM1 = re.compile(r"(?im)^\s*item\s*1\s*[.:\-–—]?\s*(?:\|\s*)?b\s?u\s?s\s?i\s?n\s?e\s?s\s?s\b\.?")
_ITEM1A = re.compile(r"(?im)^\s*item\s*1\s*a\b|^\s*item\s*1a\b|^\s*item\s*2\s*[.:\-–—]?\s*(?:\|\s*)?propert")
_BOILERPLATE = re.compile(
    r"forward[- ]looking|refer(?:s)? to|unless the context|this (?:annual )?report|form 10-k|website|www\.|"
    r"free of charge|incorporated by reference|securities and exchange commission|internet address|"
    r"table of contents|safe harbor|glossary|acronyms|was (?:originally )?(?:incorporated|organized|formed)|"
    r"under the laws of|initial public offering|publicly (?:held|traded) company since", re.I)
_ABBREV = re.compile(r"(?:\b(?:Inc|Corp|Co|Ltd|Cos|No|Nos|St|Mr|Ms|Dr|Jr|Sr|vs|approx|e\.g|i\.e|U\.S|L\.P|N\.A)|"
                     r"(?<![\w-])[A-Z])\.$")             # an initial ("J."), but not "Form 10-K."
# the names the filing gives itself, "(collectively “Schneider,” the “Company,” “we,” “us,” or “our”)": left out
_NAMES = re.compile(r"\s*\([^()]*(?:together with|collectively|[“\"]we[,”\"])[^()]*\)")
_NO_S = re.compile(r"(?:ed|s|could|would|should|will|can|may|might|must|had|did)$", re.I)


# ------------------------------------------------------------------------------------------------ from the text

def business_section(text: str) -> str:
    """The text of "Item 1. Business" (up to Item 1A or Item 2): the first heading followed by real prose, so the
    table of contents' "Item 1. Business ... 4" is passed over."""
    for m in _ITEM1.finditer(text):
        rest = text[m.end():]
        end = _ITEM1A.search(rest)
        chunk = rest[:end.start()] if end else rest[:20000]
        if any(len(s) >= 80 for s in _sentences(chunk)[:6]):
            return chunk
    return ""


def _sentences(text: str) -> list:
    """Sentences of the prose lines (headings and table rows, which have no full stop, are left out)."""
    prose = " ".join(ln.strip() for ln in text.splitlines()
                     if ln.strip() and "|" not in ln and re.search(r"[.!?][\"”’)]?$", ln.strip()) or
                     len(ln.strip()) > 120)
    parts = re.split(r"(?:(?<=[.!?])|(?<=[.!?][\"”’)]))\s+(?=[\"“(A-Z0-9])", prose)
    out = []
    for p in parts:
        if out and _ABBREV.search(out[-1]):                    # "XPO, Inc." or "U.S." is not a sentence end
            out[-1] += " " + p
        else:
            out.append(p)
    return [s.strip() for s in out if s.strip()]


def _conjugate(verb: str) -> str:
    """'use' -> 'uses', 'provide' -> 'provides', 'are' -> 'is', 'have' -> 'has' (after 'the company')."""
    low = verb.lower()
    if low in ("are", "were", "have", "do"):
        return {"are": "is", "were": "was", "have": "has", "do": "does"}[low]
    if _NO_S.search(low) or not low.isalpha():
        return verb
    if re.search(r"(?:sh|ch|x|z|o)$", low):
        return verb + "es"
    if re.search(r"[^aeiou]y$", low):
        return verb[:-1] + "ies"
    return verb + "s"


def third_person(sentence: str) -> str:
    """'We use our technology' -> 'The company uses its technology'."""
    def we(m):
        lead, adverbs, verb = m.group(1), m.group(2) or "", m.group(3)
        subject = "The company" if lead[0] == "W" else "the company"
        return f"{subject} {adverbs}{_conjugate(verb)}"
    s = re.sub(r"\b([Ww]e)\s+((?:(?:also|currently|primarily|principally|generally|now|still|further|only)\s+)*)"
               r"([A-Za-z]+)", we, sentence)
    s = re.sub(r"\bOur\b", "Its", s)
    s = re.sub(r"\bour\b", "its", s)
    s = re.sub(r"\bours\b", "its own", s)
    s = re.sub(r"\b(?<=[a-z] )us\b", "it", s)
    return s


def profile_from_text(text: str) -> str:
    """2-3 sentences on what the company does, from the start of Item 1 of a 10-K's plain text ('' if the
    section is not found)."""
    section = business_section(text)
    out, total = [], 0
    for s in _sentences(section):
        if _BOILERPLATE.search(s) or len(s) < 40:
            continue
        s = third_person(_NAMES.sub("", s))
        if out and total + len(s) > MAX_CHARS:
            break
        out.append(s)
        total += len(s) + 1
        if len(out) >= MAX_SENTENCES:
            break
    return " ".join(out)


# ------------------------------------------------------------------------------------------------ from SEC

def _saved(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def describe(cik, fetch: bool = True, path: Optional[Path] = None, cache: Optional[Path] = None) -> str:
    """2-3 sentences on what the company does, from its latest 10-K ('' when there is none or it can't be read).
    Saved by CIK: a saved text is kept until a newer 10-K is filed."""
    from . import peers
    from .sec_statements import CACHE, _get
    path = path or PROFILES
    cache = cache or CACHE
    cik = int(cik)
    saved = _saved(path)
    mine = saved.get(str(cik)) or {}
    try:
        tenk = next((f for f in peers._recent(cik, fetch, cache) if f["form"] in ("10-K", "10-K405", "10-KT")),
                    None)
    except (OSError, ValueError):
        tenk = None
    if tenk is None:
        return mine.get("text", "")
    if mine.get("accession") == tenk["acc"] and mine.get("rules") == RULES_VERSION:
        return mine.get("text", "")
    raw = _get(peers.ARCHIVE.format(cik=cik, acc=tenk["acc"], name=tenk["doc"]),
               cache / str(cik) / tenk["acc"] / tenk["doc"], fetch)
    if not raw:
        return mine.get("text", "")
    text = profile_from_text("\n".join(to_pages(raw)))
    if text:
        saved[str(cik)] = {"text": text, "accession": tenk["acc"], "filed": tenk["filed"], "rules": RULES_VERSION}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(saved, indent=1), encoding="utf-8")
        except OSError:
            pass                                           # saving is a nicety
    return text or mine.get("text", "")
