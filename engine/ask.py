"""Ask a question about the team's model or the filings, answered through the user's own AI chat (free).

The app writes one text file: instructions for the AI, the question, the model (every tab's cells, with formulas)
and the filing pages that matter most to the question. The user attaches it in a new conversation and pastes the
reply back. Every point of the answer must name its source: a page of a filing with a word-for-word quote, or a
cell of the model with its value. The app checks each one (the quote on that page, the value in that cell) before
the answer is shown, so a point that cannot be checked is marked as such.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
from dataclasses import dataclass, field
from typing import Optional

import openpyxl
from openpyxl.utils import get_column_letter

from . import documents as D

PROMPT_VERSION = 1
MODEL_CHARS = 160_000             # about 40,000 tokens of the model
PAGE_CHARS = 200_000              # about 50,000 tokens of filing pages
MAX_ROWS, MAX_COLS = 300, 40      # per tab
CHARS_PER_TOKEN = 4

INSTRUCTIONS = """INSTRUCTIONS FOR THE AI

You are helping a student credit analyst (CREDIT, Virginia Tech's student-managed high-yield bond fund). Answer the
QUESTION below using ONLY the material in this file: the analyst's model (MODEL) and the company's filings
(DOCUMENTS). Do not use outside knowledge, and do not guess.

Take your time. Read every part of the file that could bear on the question before you answer, and check each point
against its source before you write it down. Accuracy matters far more than speed or length.

Every point must name its source:
- a filing: the document name exactly as written in a DOCUMENT header, the page number from the page tag, and a quote
  copied word for word from that page (one sentence or less; use "..." to skip words);
- or the model: the tab name and cell exactly as written in the MODEL section (e.g. "Financial model input", "H27"),
  and the cell's value as shown there.
If the material does not answer part of the question, say so in "not_answered" rather than filling the gap.

Reply with ONE JSON object and nothing else, in this form:
{
  "question": "<the question, copied exactly>",
  "answer": "<a short direct answer in plain English, 1-3 sentences>",
  "points": [
    {"text": "<one point that supports the answer>",
     "source": {"type": "filing", "document": "<document name>", "page": <page number>, "quote": "<exact words>"}},
    {"text": "<another point>",
     "source": {"type": "model", "tab": "<tab name>", "cell": "<cell, e.g. H27>", "value": "<the value shown>"}}
  ],
  "not_answered": "<what the material does not say, or an empty string>"
}
"""

PASTE_MESSAGE = ("Please follow the instructions at the top of the attached file and reply with the JSON object "
                 "only. Take as long as you need: read everything that bears on the question and check every quote "
                 "and number against the file before you answer.")

STOP = set("""a an and are as at be been but by can could did do does for from had has have how i if in into is it
its me my of on or our should so than that the their them then there these they this those to was we were what when
where which while who why will with would you your about after before more most much many also any each other over
under between does did model company year years""".split())


# ------------------------------------------------------------------------------------------------ the model

def _fmt(v) -> str:
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        if v != v:                                       # NaN
            return ""
        return f"{v:,.4f}".rstrip("0").rstrip(".") if abs(v) < 1000 else f"{v:,.0f}"
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, (dt.datetime, dt.date)):
        return v.strftime("%Y-%m-%d")
    return re.sub(r"\s+", " ", str(v)).strip()


def _rows(ws, vs) -> list:
    """[(row number, line)] of a tab: 'cell=value', formulas in brackets after the value."""
    out = []
    for r in range(1, min(ws.max_row, MAX_ROWS) + 1):
        cells = []
        for c in range(1, min(ws.max_column, MAX_COLS) + 1):
            f, v = ws.cell(r, c).value, vs.cell(r, c).value
            if f is None and v is None:
                continue
            ref = f"{get_column_letter(c)}{r}"
            shown = _fmt(v) if v is not None else ""
            cells.append(f"{ref}={shown} [{f[:60]}]" if isinstance(f, str) and f.startswith("=") else f"{ref}={shown}")
        if cells:
            out.append((r, " | ".join(cells)))
    return out


def _shares(sizes: dict, limit: int) -> dict:
    """Room for each tab: all of a small tab, and what is left shared evenly among the big ones."""
    left, todo, out = limit, dict(sizes), {}
    while todo:
        each = left // len(todo)
        small = {k: v for k, v in todo.items() if v <= each}
        if not small:
            out.update({k: each for k in todo})
            break
        for k, v in small.items():
            out[k] = v
            left -= v
            del todo[k]
    return out


def model_text(data: bytes, name: str, question: str = "", limit: int = MODEL_CHARS) -> tuple:
    """(text, notes): every tab of the model, row by row, as 'cell=value [formula]', and what was left out to keep
    within the limit. A tab too long for its share keeps its first rows (the headings and years) and the rows
    whose words match the question."""
    wf = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    wv = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    tabs = {sn: _rows(wf[sn], wv[sn]) for sn in wf.sheetnames}
    room = _shares({sn: sum(len(x) + 1 for _, x in rows) for sn, rows in tabs.items()}, limit)
    ws_ = words(question)
    out, notes = [f'<model file="{name}">'], []
    for sn, rows in tabs.items():
        keep = rows
        if sum(len(x) + 1 for _, x in rows) > room[sn]:
            def rank(i_row):
                i, (r, line) = i_row
                return (0 if i < 12 else 1 if ws_ and _score(line, ws_) > 0 else 2, i)
            picked, size = set(), 0
            for i, (r, line) in sorted(enumerate(rows), key=rank):
                if size + len(line) + 1 <= room[sn]:
                    picked.add(i)
                    size += len(line) + 1
            keep = [rows[i] for i in sorted(picked)]
            gone = [r for i, (r, _) in enumerate(rows) if i not in picked]
            notes.append(f"'{sn}': {len(gone)} of {len(rows)} rows left out (too long), e.g. rows {gone[0]}-{gone[-1]}")
        if wf[sn].max_row > MAX_ROWS:
            notes.append(f"'{sn}': rows after {MAX_ROWS} left out")
        if wf[sn].max_column > MAX_COLS:
            notes.append(f"'{sn}': columns after {get_column_letter(MAX_COLS)} left out")
        out.append(f'<tab name="{sn}">')
        out += [line for _, line in keep]
        out.append("</tab>")
    out.append("</model>")
    return "\n".join(out), notes


# ------------------------------------------------------------------------------------------------ the filings

def words(question: str) -> list:
    return [w for w in re.findall(r"[a-z][a-z\-]{2,}", question.lower()) if w not in STOP]


def _score(text: str, ws: list) -> float:
    t = text.lower()
    hits = [len(re.findall(r"\b" + re.escape(w[:max(4, len(w) - 2)]), t)) for w in ws]
    return sum(min(h, 8) for h in hits) + 3 * sum(1 for h in hits if h)       # more distinct words weigh more


def pick_pages(question: str, docs: list, limit: int = PAGE_CHARS) -> list:
    """[(document, [page numbers])]: the pages that match the question best, within the limit, in page order."""
    ws = words(question)
    scored = []
    for d in docs:
        for p in d.pages:
            if p.text.strip():
                s = _score(p.text, ws) if ws else 0
                if s > 0:
                    scored.append((s, d.name, p.number, len(p.text)))
    scored.sort(key=lambda x: -x[0])
    keep, size = {}, 0
    for s, dn, n, ln in scored:
        if size + ln > limit:
            continue
        keep.setdefault(dn, []).append(n)
        size += ln
    return [(d, sorted(keep[d.name])) for d in docs if d.name in keep]


def bundle(question: str, model: Optional[tuple], docs: list) -> tuple:
    """(file text, summary): the file for the AI. model is (bytes, file name) or None; docs are read Documents."""
    parts = [INSTRUCTIONS, "QUESTION", question.strip(), ""]
    summary = {"model_notes": [], "pages": {}, "model": None}
    if model:
        text, notes = model_text(model[0], model[1], question)
        parts += ["MODEL (the analyst's Excel model: each line is one row, 'cell=value [formula]')", text, ""]
        summary["model"], summary["model_notes"] = model[1], notes
    picked = pick_pages(question, docs)
    if picked:
        parts.append("DOCUMENTS (the pages of the filings that mention the question's words)")
        for d, nums in picked:
            parts.append(f'<document name="{d.name}" type="{d.type_label}" pages="{d.page_count}">')
            parts += [f'<page number="{n}">\n{d.page(n).text.strip()}\n</page>' for n in nums]
            parts.append("</document>")
            summary["pages"][d.name] = nums
    text = "\n".join(parts)
    summary["tokens"] = len(text) // CHARS_PER_TOKEN
    return text, summary


# ------------------------------------------------------------------------------------------------ the reply

class ReplyError(Exception):
    def __init__(self, problems: list, message: str = ""):
        super().__init__("; ".join(problems))
        self.problems, self.message = problems, message


@dataclass
class Point:
    text: str
    where: str                     # "XPO 10-K 2025, p.45" or "'Financial model input'!H27"
    quote: str                     # the quote, or the value the AI read
    status: str                    # "found", "other page", "not found", "no document", "cell matches", ...
    ok: bool
    note: str = ""


@dataclass
class Answer:
    question: str
    answer: str
    points: list = field(default_factory=list)
    not_answered: str = ""

    @property
    def checked(self) -> int:
        return sum(p.ok for p in self.points)


def _json(text: str) -> dict:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    a, b = t.find("{"), t.rfind("}")
    if a < 0:
        raise ReplyError(["The pasted text has no JSON in it (the reply starts with {)."])
    if b <= a or t.count("{") > t.count("}"):
        raise ReplyError(["The reply stops partway through (the AI probably ran out of room)."],
                         "Please continue the JSON exactly where you stopped, with no other text.")
    try:
        return json.loads(t[a:b + 1])
    except json.JSONDecodeError as e:
        raise ReplyError([f"The reply is not complete JSON ({e.msg} near character {e.pos}). Copy all of it."],
                         "Your reply was not valid JSON. Please send the whole answer again as one JSON object only.")


def same_question(a: str, b: str) -> bool:
    norm = lambda s: re.sub(r"\W+", " ", (s or "").lower()).strip()
    return norm(a) == norm(b)


def _num(text) -> Optional[float]:
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text)
    t = str(text or "").strip().replace(",", "").replace("$", "")
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()%x ")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _cell_ok(stated, actual) -> bool:
    """The value the AI read matches the cell: numbers within rounding (as the AI wrote them, or 0.5%), a
    percentage either way (12.5% for 0.125), text the same."""
    if actual is None:
        return False
    a, s = _num(actual), _num(stated)
    if a is not None and s is not None:
        txt = str(stated).strip()
        decimals = len(re.sub(r"[^\d.]", "", txt).split(".")[1]) if "." in txt else 0
        tol = max(0.005 * abs(a), 0.5 * 10 ** -decimals, 1e-9)
        cands = (s, s / 100) if txt.endswith("%") else (s,)
        return any(abs(c - a) <= max(tol, 0.005 * abs(a)) or abs(c - a) <= tol / (100 if txt.endswith("%") else 1)
                   for c in cands)
    return _fmt(actual).lower() == str(stated).strip().lower()


def check_reply(text: str, question: str, docs: list, model: Optional[tuple]) -> Answer:
    """Read the AI's reply and check every source. Raises ReplyError when it cannot be used at all."""
    if "INSTRUCTIONS FOR THE AI" in (text or ""):
        raise ReplyError(["This is the file the app made for the AI, not the AI's reply. Attach the file in your AI "
                          "chat, send the message, and paste back what the AI writes (it starts with {)."])
    data = _json(text)
    if not isinstance(data, dict) or not str(data.get("answer", "")).strip():
        raise ReplyError(['The reply has no "answer": it does not look like an answer to this file.'])
    if not same_question(str(data.get("question", "")), question):
        raise ReplyError(["This reply is for a different question. Download the file again for the question in the "
                          "box (step 2) and send it in a new conversation."])
    by_name = {d.name: d for d in docs}
    wv = openpyxl.load_workbook(io.BytesIO(model[0]), data_only=True) if model else None
    out = Answer(question, str(data["answer"]).strip(), [], str(data.get("not_answered") or "").strip())
    for p in data.get("points") or []:
        if not isinstance(p, dict):
            continue
        src = p.get("source") or {}
        txt = str(p.get("text", "")).strip()
        if src.get("type") == "model" or "cell" in src:
            tab, cell, val = str(src.get("tab", "")), str(src.get("cell", "")).replace("$", "").upper(), src.get("value")
            where = f"'{tab}'!{cell}"
            if wv is None or tab not in wv.sheetnames:
                out.points.append(Point(txt, where, str(val), "no such tab", False,
                                        "The model has no tab with this name."))
                continue
            try:
                actual = wv[tab][cell].value
            except (ValueError, KeyError):
                out.points.append(Point(txt, where, str(val), "no such cell", False, "Not a cell reference."))
                continue
            ok = _cell_ok(val, actual)
            out.points.append(Point(txt, where, str(val), "cell matches" if ok else "cell differs", ok,
                                    "" if ok else f"The cell holds {_fmt(actual) or 'nothing'}."))
            continue
        doc_name, page, quote = str(src.get("document", "")), src.get("page"), str(src.get("quote", ""))
        try:
            page = int(page) if page is not None else None
        except (TypeError, ValueError):
            page = None
        doc = by_name.get(doc_name) or next((d for n, d in by_name.items() if doc_name and
                                            (doc_name.lower() in n.lower() or n.lower() in doc_name.lower())), None)
        result, found = D.check_citation(quote, page, doc)
        where = f"{doc.name if doc else doc_name}, p.{page}" if page else (doc.name if doc else doc_name)
        note = {D.OTHER_PAGE: "The quote is on p." + ", ".join(map(str, found)) + ", not the page given.",
                D.NOT_FOUND: "The quote was not found in the document.",
                D.NO_DOCUMENT: "No document with this name was in the file."}.get(result, "")
        out.points.append(Point(txt, where, quote, result, result == D.FOUND, note))
    return out


def fix_message(ans: Answer) -> str:
    """What to send in the same conversation when some sources did not check out."""
    bad = [p for p in ans.points if not p.ok]
    if not bad:
        return ""
    items = "\n".join(f"- \"{p.text[:80]}\" ({p.where}): {p.note}" for p in bad)
    return ("Some sources in your answer could not be found in the file:\n" + items + "\nPlease check each against "
            "the file, correct the page, quote or cell (or drop the point if the file does not support it), and "
            "send the whole JSON answer again.")
