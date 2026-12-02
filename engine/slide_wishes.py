"""What you want in the slides, in your own words (optional).

You write a request ("only covenants and recovery, recovery first, focus the commentary on refinancing risk").
The app writes a prompt for Claude that lists every slide it can make and the commentary it wrote; you paste the
prompt into Claude and paste the reply back. The reply is a plan: which slides, in what order, how much detail,
commentary on or off, new slide titles and rewritten commentary.

The reply is checked before it is used:
  - only slides that exist can be picked (unknown ones are listed, not guessed)
  - rewritten commentary may only use numbers that are already on that slide (its tables or the app's own
    commentary); a bullet with any other number is left out and the app's own bullets are kept
Nothing company-specific here.
"""

from __future__ import annotations

import dataclasses
import json
import re
from typing import Optional

from . import slides as deck

TITLE_ID = "title"
MAX_TITLE = 70


def slide_id(i: int) -> str:
    return f"s{i + 1}"


def _numbers(text: str) -> set:
    """Numbers in a text, written plainly ("1,234.5" -> "1234.5"; "2.20" -> "2.2")."""
    out = set()
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", str(text)):
        t = m.group(0).replace(",", "")
        if "." in t:
            t = t.rstrip("0").rstrip(".")
        out.add(t.lstrip("0") or "0")
    return out


def allowed_numbers(sec: deck.Section) -> set:
    """Every number a bullet about this slide may use."""
    texts = [sec.title, sec.subtitle] + list(sec.commentary) + list(sec.row_commentary)
    for t in sec.tables:
        texts += [t.get("title", ""), t.get("first", "")] + list(t.get("columns", []))
        for r in t.get("rows", []):
            texts.append(r.get("label", ""))
            texts += [c.get("text", "") for c in r.get("cells", [])]
    if sec.chart:
        texts += [str(c) for c in sec.chart.get("categories", [])]
        for name, vals in sec.chart.get("series", []):
            texts.append(name)
            texts += [str(v) for v in vals if v is not None]
    out = set()
    for t in texts:
        out |= _numbers(t)
    return out


def build_prompt(wish: str, secs: list, company: str, bond: str) -> str:
    """The text to paste into Claude."""
    lines = [
        "You are helping make a PowerPoint deck of a bond credit analysis. Below is what the analyst wants, then "
        "every slide the app can make. Reply with ONE JSON object only (no other text), in this form:",
        "",
        '{"request": "<the analyst\'s request, copied exactly>",',
        ' "slides": [{"id": "<id>", "detail": "Full detail" or "Headings only", "commentary": true or false,',
        '             "title": "<new slide title, or leave out>", "bullets": ["<rewritten commentary>", ...]}],',
        ' "notes": ["<anything asked for that these slides cannot do>"]}',
        "",
        "Rules:",
        f'- "slides" lists the slides to make, in the order wanted. Use only the ids below. "{TITLE_ID}" is the '
        "title slide.",
        "- Leave out slides the analyst does not want. If the request says nothing about a slide, keep the "
        "default (marked [default on]).",
        '- "bullets" is optional: include it only to rewrite a slide\'s commentary to the analyst\'s focus or tone. '
        "Use 3-5 short bullets. Use ONLY numbers that appear in that slide's data below; never add, round "
        "differently or compute new numbers. Bullets with other numbers are thrown away.",
        f"- Titles: {MAX_TITLE} characters at most. Do not change company names or numbers in titles.",
        "- If something asked for is not possible with these slides, say so in \"notes\".",
        "",
        f"Company: {company}",
        f"Bond: {bond}",
        "",
        "ANALYST'S REQUEST:",
        wish.strip(),
        "",
        "SLIDES THE APP CAN MAKE:",
        f"[{TITLE_ID}] Title slide: {company} (company, bond, date, recommendation line) [default on]",
    ]
    for i, sec in enumerate(secs):
        lines.append("")
        lines.append(f"[{slide_id(i)}] {sec.name}" + (" [default on]" if sec.default else "") +
                     (f" - subtitle: {sec.subtitle}" if sec.subtitle else ""))
        for t in sec.tables:
            cols = t.get("columns", [])
            lines.append("  Table" + (f" ({', '.join(map(str, cols))})" if cols else "") + ":")
            for r in t.get("rows", [])[:14]:
                cells = " | ".join(str(c.get("text", "")) for c in r.get("cells", []))
                lines.append(f"    {r.get('label', '')}: {cells[:220]}")
            if len(t.get("rows", [])) > 14:
                lines.append(f"    ... {len(t['rows']) - 14} more rows")
        if sec.commentary:
            lines.append("  App's commentary: " + " / ".join(sec.commentary))
    return "\n".join(lines)


@dataclasses.dataclass
class Plan:
    requests: list                        # deck.SlideRequest, in order
    understood: list                      # plain notes: what the app will do
    problems: list                        # plain notes: what it could not do or left out
    request_echo: str = ""


def _json_from(text: str) -> Optional[dict]:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.M)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        out = json.loads(t[a:b + 1])
    except json.JSONDecodeError:
        return None
    return out if isinstance(out, dict) else None


def same_request(wish: str, echo: str) -> bool:
    norm = lambda s: re.sub(r"\W+", " ", str(s or "")).strip().lower()     # noqa: E731
    return not echo or norm(wish) == norm(echo)


def read_reply(reply: str, secs: list) -> Optional[Plan]:
    """The plan in Claude's reply, checked. None if the reply is not readable at all."""
    data = _json_from(reply)
    if data is None or not isinstance(data.get("slides"), list):
        return None
    by_id = {slide_id(i): s for i, s in enumerate(secs)}
    requests, understood, problems, seen = [], [], [], set()
    for item in data["slides"]:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id", "")).strip().strip("[]").lower()
        if sid in seen:
            continue
        if sid == TITLE_ID:
            seen.add(sid)
            requests.append(deck.SlideRequest(None, deck.FULL, False))
            understood.append("Title slide")
            continue
        sec = by_id.get(sid)
        if sec is None:
            problems.append(f"Left out '{sid}': there is no such slide.")
            continue
        seen.add(sid)
        detail = deck.HEADINGS if str(item.get("detail", "")).lower().startswith("heading") else deck.FULL
        commentary = item.get("commentary", True) is not False
        new = dataclasses.replace(sec)
        changes = []
        title = str(item.get("title") or "").strip()
        if title and title != sec.title:
            new.title = title[:MAX_TITLE]
            changes.append(f"titled '{new.title}'")
        bullets = item.get("bullets")
        if commentary and isinstance(bullets, list) and bullets:
            ok_nums, keep, dropped = allowed_numbers(sec), [], 0
            for b in bullets:
                b = str(b).strip()
                if not b:
                    continue
                if _numbers(b) <= ok_nums:
                    keep.append(b)
                else:
                    dropped += 1
            if keep and not dropped:
                new.commentary = keep
                changes.append("commentary rewritten")
            elif dropped:
                problems.append(f"{sec.name}: {dropped} rewritten bullet{'s' if dropped > 1 else ''} used numbers "
                                "that are not on the slide, so the app's own commentary is kept.")
        if detail == deck.HEADINGS:
            changes.append("headings only")
        if not commentary:
            changes.append("no commentary")
        requests.append(deck.SlideRequest(new, detail, commentary and bool(new.commentary or new.row_commentary)))
        understood.append(sec.name + (f" ({', '.join(changes)})" if changes else ""))
    for n in data.get("notes") or []:
        if str(n).strip():
            problems.append(f"Claude's note: {str(n).strip()}")
    if not requests:
        problems.append("The reply picked no slides that exist, so the ticks in the list are used instead.")
    return Plan(requests, understood, problems, str(data.get("request") or ""))
