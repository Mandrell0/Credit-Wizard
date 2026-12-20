"""Milestone 19 part A: one paste round instead of many. Every file the app makes for the user's AI chat (a deal
document to read, a 10-K's segments, guidance, competitor KPIs the app could not find, the slides and the credit
story) is a task: one file holds all the tasks still open, each between its own markers with its own instructions,
and one pasted reply fills every box. The free route stays: nothing here calls an AI.

    combined(tasks)          the file (or one part of it) to attach in one chat
    parts(tasks)             the tasks split into as few files as possible when they are too long for one chat
    split_reply(text, keys)  {task key: its answer}, from the whole pasted reply (or several replies pasted together)
    checklist(tasks, got)    which tasks got an answer

Each answer is then checked by the task's own box, exactly as if it had been pasted there."""
from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHARS = 600_000        # about 150,000 tokens: what one chat comfortably takes with room for the answers
MESSAGE = ("The attached file holds several tasks, each with its own instructions. Do them in order. Write each "
           "task's answer, and nothing else, between its two marker lines exactly as the file shows them, directly "
           "in your reply (not as an artifact or a file). If you run out of room, stop after a complete answer; "
           "when I write \"next\", carry on with the next answer.")
NEXT_MESSAGE = "next"


@dataclass
class Task:
    key: str               # unique and stable: "doc:1a2b3c4d5e6f", "kpi:...", "story-1", "slides-2"
    label: str             # what the user sees in the checklist: "Indenture: XPO 2031 notes"
    kind: str              # "Document", "10-K segments", "Guidance", "Competitor KPIs", "Credit story", "Slides"
    text: str              # the file the box itself makes (its instructions and pages)
    answers: tuple = ()    # the answers this task asks for, when its file asks for several parts: [(key, label)]


def _keys(t: Task) -> list:
    return [k for k, _ in t.answers] or [t.key]


def start(key: str) -> str:
    return f"===== ANSWER {key} ====="


def end(key: str) -> str:
    return f"===== END ANSWER {key} ====="


def size(t: Task) -> int:
    return len(t.text) + 400


def parts(tasks: list, max_chars: int = MAX_CHARS) -> list:
    """[[Task]]: the tasks in their order, in as few files as fit max_chars each (a task too big for one file goes
    alone)."""
    out, cur, used = [], [], 0
    for t in tasks:
        if cur and used + size(t) > max_chars:
            out.append(cur)
            cur, used = [], 0
        cur.append(t)
        used += size(t)
    if cur:
        out.append(cur)
    return out


def combined(tasks: list, part: int = 1, n_parts: int = 1) -> str:
    """The file for one chat: how to answer, the list of answers expected, then each task between its markers."""
    want = [(k, lab) for t in tasks for k, lab in (t.answers or [(t.key, t.label)])]
    head = ["INSTRUCTIONS FOR THE AI",
            "",
            f"This file holds {len(tasks)} task{'s' if len(tasks) != 1 else ''} from Credit Wizard, the covenant tool of "
            "CREDIT (Virginia Tech's student-managed bond fund)" + (f": part {part} of {n_parts} (the other parts come in "
                                                                     "their own chats)" if n_parts > 1 else "") + ".",
            "Each task sits between a line '##### TASK <key> #####' and a line '##### END TASK <key> #####' and has "
            "its own instructions: follow them exactly, as if that task were the only file attached (its rules on "
            "pages, quotes, numbers and JSON all hold). Where a task's own instructions say to answer in parts and wait "
            "for \"next\", give each of its parts as its own answer below instead.",
            "",
            "HOW TO ANSWER: give these answers, in this order, each between its own two marker lines, copied exactly:",
            ""]
    for k, lab in want:
        head.append(f"{start(k)}\n(the answer for: {lab})\n{end(k)}")
    head += ["", "Nothing goes outside the marker lines. If one reply is not long enough, stop after a complete answer; "
             "the user writes \"next\" and you carry on with the next answer.", ""]
    body = []
    for t in tasks:
        body += [f"##### TASK {t.key} #####", f"({t.kind}: {t.label})", t.text.strip(), f"##### END TASK {t.key} #####",
                 ""]
    return "\n".join(head + body)


def split_reply(text: str, keys: list) -> dict:
    """{key: answer} for every key whose answer is in the pasted text. Several replies pasted one after another are
    read together. An answer whose end line is missing runs to the next start line (or the end of the text)."""
    text = text or ""
    found = {}
    marks = [(m.start(), m.end(), m.group(1).strip()) for m in re.finditer(r"=+\s*ANSWER\s+([^=\n]+?)\s*=+", text)]
    for i, (a, b, key) in enumerate(marks):
        if key not in keys:
            continue
        stop = re.search(r"=+\s*END\s+ANSWER\s+" + re.escape(key) + r"\s*=+", text[b:])
        nxt = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        e = b + stop.start() if stop and b + stop.start() <= nxt else nxt
        answer = text[b:e].strip()
        if answer:
            found[key] = answer                               # a later copy (the AI redid it) wins
    return found


def checklist(tasks: list, got: dict) -> list:
    """[(label, kind, answered)] for every answer the tasks ask for."""
    out = []
    for t in tasks:
        for k, lab in (t.answers or [(t.key, t.label)]):
            out.append((lab, t.kind, k in got))
    return out


def all_keys(tasks: list) -> list:
    return [k for t in tasks for k in _keys(t)]
