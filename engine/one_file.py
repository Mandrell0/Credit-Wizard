"""One AI file for many paste boxes (Milestone 19 part A). Pure Python: no Streamlit, no Anthropic API.

Today a pitch can need up to ten trips to the user's AI chat, one per box. Here the boxes still waiting are put in
ONE file: each box's own file (the same text, the same rules: a page and a quote for every fact) inside a labelled
block. The AI answers every block under the same label, and the whole reply is split back into the boxes.

    ===== BLOCK: tenk_ab12cd34ef56 =====
    ...that box's own file...
    ===== END OF BLOCK: tenk_ab12cd34ef56 =====

A block can ask for several answers (the credit story is written in 2 parts, the slides in several): each answer
has its own label, e.g. story_1 and story_2.

If the file is too long for one chat it is split into as few parts as possible (never one per box)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

PART_TOKENS = 120_000          # about what one AI chat on a free plan can read at once (extraction's warning size)
RULE = "=" * 5


@dataclass
class Block:
    """One box's request. id: the label (letters, digits, _ . -). title: what it is, for people.
    body: the box's own file for the AI (its instructions and its pages). answers: the labels the AI answers under
    (default: just id). note: an extra line for this block (e.g. 'needs web search')."""
    id: str
    title: str
    body: str
    answers: tuple = ()
    note: str = ""

    def labels(self) -> tuple:
        return tuple(self.answers) or (self.id,)


@dataclass
class Split:
    """What came out of a pasted reply. answers: label -> the text under it (the last one if sent twice).
    missing: labels asked for and not in the reply. unknown: labels in the reply that were not asked for."""
    answers: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)
    unknown: list = field(default_factory=list)


def tokens(text: str) -> int:
    return len(text or "") // 4


def start(label: str) -> str:
    return f"{RULE} BLOCK: {label} {RULE}"


def end(label: str) -> str:
    return f"{RULE} END OF BLOCK: {label} {RULE}"


HOW = """INSTRUCTIONS FOR THE AI: SEVERAL REQUESTS IN ONE FILE
This file holds {n} request{s} from Credit Wizard, each in its own block between a line
"{start_example}" and a line "{end_example}".
Each block starts with its own instructions, written as if it were sent alone. Follow them exactly for that block:
the same answer format, and every fact with its page number and the exact quote from that page. Do not mix facts
between blocks: a block's answer uses only that block's pages (and what its instructions allow).

HOW TO ANSWER (this is the only change to the blocks' own instructions):
- Put each answer under its label, on a line by itself, exactly as written below, for example:
  {start_example}
  {{ ...the answer this block asks for... }}
- Answer in this order: {order}.
- A block whose instructions ask for several parts has one label per part (e.g. story_1, story_2): answer each part
  under its own label, in its own message.
- Send as many complete answers as fit in one message, then stop after a complete answer. Never cut an answer in
  half. When I write "next", go on with the next answer that is not sent yet.
- If you cannot answer a block, still write its label and one line saying why.
"""


def _order(blocks: list) -> list:
    return [lab for b in blocks for lab in b.labels()]


def header(blocks: list, part: int = 1, n_parts: int = 1, intro: str = "") -> str:
    labels = _order(blocks)
    first = labels[0] if labels else "id"
    text = HOW.format(n=len(blocks), s="s" if len(blocks) != 1 else "", start_example=start(first),
                      end_example=end(first), order=", ".join(labels))
    if n_parts > 1:
        text += (f"\nThis is file {part} of {n_parts}. The other files have their own blocks: answer only the blocks "
                 "in this file.\n")
    if intro.strip():
        text += "\n" + intro.strip() + "\n"
    text += "\nTHE BLOCKS IN THIS FILE\n" + "\n".join(
        f"- {', '.join(b.labels())}: {b.title}" + (f" ({b.note})" if b.note else "") for b in blocks) + "\n"
    return text


def block_text(b: Block) -> str:
    labels = b.labels()
    told = (f"Answer this block under the label{'s' if len(labels) > 1 else ''} " +
            ", ".join(start(x) for x in labels) + ".")
    return "\n".join([start(b.id), f"REQUEST: {b.title}" + (f" ({b.note})" if b.note else ""), told, "",
                      b.body.strip(), end(b.id)])


def combined_file(blocks: list, part: int = 1, n_parts: int = 1, intro: str = "") -> str:
    """The text of one file holding these blocks."""
    return "\n\n".join([header(blocks, part, n_parts, intro)] + [block_text(b) for b in blocks]) + "\n"


def parts(blocks: list, most: int = PART_TOKENS) -> list:
    """[[Block, ...], ...]: the blocks packed into as few files as possible, each under `most` tokens. Like
    deck_writer.parts, a block is never split: one bigger than `most` gets a file of its own. Each block goes in
    the first file with room (first fit), and the files keep the blocks in their order."""
    out, sizes = [], []
    for b in blocks:
        size = tokens(block_text(b)) + 300                       # the block and its line in the header
        for i, have in enumerate(sizes):
            if have + size <= most:
                out[i].append(b)
                sizes[i] += size
                break
        else:
            out.append([b])
            sizes.append(tokens(HOW) + size)
    return out


def files(blocks: list, most: int = PART_TOKENS, intro: str = "") -> list:
    """The text of each file to download, as few as possible."""
    ps = parts(blocks, most)
    return [combined_file(p, i, len(ps), intro) for i, p in enumerate(ps, 1)]


def first_message(n_parts: int = 1) -> str:
    many = (f" I will send the {n_parts} files one at a time: answer only the blocks of the file I attach."
            if n_parts > 1 else "")
    return ("Please follow the instructions at the top of the attached file. It holds several requests, each in its "
            "own block; answer each one under its own label line (===== BLOCK: ... =====), exactly as the file "
            "says, with a page and a quote for every fact. Take your time: accuracy matters more than speed. Send as "
            "many complete answers as fit in this message." + many)


NEXT_MESSAGE = "next"


# ------------------------------------------------------------------------------------------------ the reply

LABEL = re.compile(r"^[ \t>*_`#]*={3,}\s*(END OF BLOCK|BLOCK)\s*:\s*([A-Za-z0-9_.\-]+)\s*={3,}[ \t*_`]*$",
                   re.M | re.I)
FENCE = re.compile(r"^\s*```[A-Za-z]*\s*$")


def _tidy(text: str) -> str:
    """The answer under a label, without empty lines and stray code fences around it."""
    lines = text.strip().splitlines()
    while lines and (not lines[0].strip() or FENCE.match(lines[0]) and "```" not in "\n".join(lines[1:])):
        lines.pop(0)
    while lines and (not lines[-1].strip() or FENCE.match(lines[-1]) and
                     "\n".join(lines[:-1]).count("```") % 2 == 0):
        lines.pop()
    return "\n".join(lines).strip()


def is_the_file(text: str) -> bool:
    """True when what was pasted is the file made for the AI, not its reply."""
    return "INSTRUCTIONS FOR THE AI: SEVERAL REQUESTS IN ONE FILE" in (text or "")


def split_reply(text: str, asked=()) -> Split:
    """Split the AI's reply (one message, or several pasted one after the other) by its label lines. asked: the
    labels the file asked for (to list those missing). An answer sent twice: the last one counts."""
    out = Split()
    marks = list(LABEL.finditer(text or ""))
    for i, m in enumerate(marks):
        if m.group(1).upper().startswith("END"):
            continue
        label = m.group(2)
        stop = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        answer = _tidy(text[m.end():stop])
        if answer:
            out.answers[label] = answer
    asked = list(asked)
    out.missing = [x for x in asked if x not in out.answers]
    out.unknown = [x for x in out.answers if asked and x not in asked]
    return out
