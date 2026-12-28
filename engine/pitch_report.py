"""The pitch report: a standard two-page PDF that sums up the whole pitch (the "Build the Pitch Report" tab).

Where each part comes from (nothing is made up; what is not there says "Missing info"):
  - the app's own results (the same tables, notes and charts that go into the Excel download and the slides):
    FCCR in the base and downside cases, covenant scorecard and tests, free cash flow and payouts, net leverage,
    maturities and liquidity, refinancing, recovery, expected loss, Altman Z-score, default history, competitors;
  - the bond's terms read from the documents (coupon, size, maturity, ranking, call schedule, price and yield if
    typed in);
  - the credit story (the Credit Story tab): what drives the credit, the thesis, the risks and their mitigants;
  - one more reply from the team's own AI chat, by the same copy-and-paste route as the credit story and the slides
    (a file to give the AI, its reply pasted back, every sentence's page and quote checked): what the company is,
    where its revenue comes from, the industry, management, capital allocation, how it should do until maturity,
    and where it beats or lags its peers;
  - what only the team knows, typed on the tab: the analysts, the industry, the company logo, the scorecard rating
    and the call.

The rule the report tests: CREDIT buys only if the FCCR stays above 1.50x in the base case and above 1.25x in the
downside case, the same floors as the rest of the app (engine/commentary.FCCR_BUY).
"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from typing import Optional

from . import credit_story as cstory
from . import deck_writer as W
from . import report_pdf as R
from .commentary import VEHICLE_DEBT
from .model_loader import case_kind
from .report_pdf import Chart, SmallTable, Tiles, Section, missing

BUY_FCCR = {"base": 1.50, "downside": 1.25}   # the report's buy test, case by case (as engine/commentary.FCCR_BUY)
PROMPT_VERSION = 1

# ------------------------------------------------------------------------------------------------ the app's results

_NUM = re.compile(r"^\s*\(?(-?)\s*\$?\s*(-?)([\d,]*\.?\d+)\)?\s*(x|%|mm|bn|bp)?", re.I)


def number(text) -> Optional[float]:
    """'4.58x' -> 4.58, '-$718mm' -> -718, '24.3%' -> 24.3, '$1.2bn' -> 1200; words -> None."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    m = _NUM.match(str(text))
    if not m:
        return None
    v = float(m.group(3).replace(",", ""))
    if m.group(1) or m.group(2) or str(text).strip().startswith("("):
        v = -v
    if (m.group(4) or "").lower() == "bn":
        v *= 1000
    return v


class Results:
    """Read the app's results export ({"tables", "notes", "charts"}) by table title and row name."""

    def __init__(self, export: Optional[dict]):
        export = export or {}
        self.tables = list(export.get("tables") or [])
        self.notes = dict(export.get("notes") or {})
        self.charts = dict(export.get("charts") or {})
        self._one_name_per_case()

    def _one_name_per_case(self) -> None:
        """The report asks for "Base case" and "Downside case"; the model's own scenario box may say "Weak case"."""
        names = list(dict.fromkeys(str(t.get("sheet") or "") for t in self.tables))
        cases = [n for n in names if n.lower().endswith("case") or
                 any(t.get("sheet") == n and str(t.get("title")).startswith("FCCR (fixed") for t in self.tables)]
        new = {}
        for want, kind in (("Base case", "base"), ("Downside case", "downside")):
            first = next((n for n in cases if case_kind(n) == kind), None)
            if first and want not in cases:
                new[first] = want
        if not new:
            return
        self.tables = [dict(t, sheet=new.get(t.get("sheet"), t.get("sheet")),
                            rows=[dict(r, label=new.get(r.get("label"), r.get("label"))) for r in t.get("rows") or []])
                       for t in self.tables]
        for x in (self.notes, self.charts):
            for k in [k for k in x if k.split(" | ")[0] in new]:
                head, _, rest = k.partition(" | ")
                x[new[head] + (" | " + rest if rest else "")] = x.pop(k)

    def table(self, title: str, sheet: str = "", column: str = "") -> Optional[dict]:
        for t in self.tables:
            if (t.get("title") or "").startswith(title) and (not sheet or t.get("sheet") == sheet) and \
                    (not column or column in (t.get("columns") or [])):
                return t
        return None

    @staticmethod
    def row(t: Optional[dict], label: str) -> Optional[dict]:
        if not t:
            return None
        return next((r for r in t.get("rows", []) if (r.get("label") or "").startswith(label)), None)

    @staticmethod
    def cells(r: Optional[dict]) -> list:
        return [(c.get("text") or "") for c in (r or {}).get("cells", [])]

    def cell(self, title: str, label: str, col: int = 0, sheet: str = "", column: str = "") -> str:
        c = self.cells(self.row(self.table(title, sheet, column), label))
        return c[col] if col < len(c) else ""

    def series(self, title: str, label, sheet: str = "", column: str = "") -> tuple:
        """(columns, values) of a row by year. label: a row name, or several names to try in turn."""
        t = self.table(title, sheet, column)
        r = next((x for x in (self.row(t, lab) for lab in ([label] if isinstance(label, str) else label)) if x),
                 None)
        if not t or not r:
            return [], []
        return list(t.get("columns") or []), [number(x) for x in self.cells(r)]

    def note(self, key: str) -> list:
        v = self.notes.get(key)
        return list(v.values()) if isinstance(v, dict) else list(v or [])


def _ahead(cols: list, vals: list) -> tuple:
    """Only LTM and the projected years (P), the part of the history that matters for a buy."""
    keep = [(c, v) for c, v in zip(cols, vals) if str(c).upper() == "LTM" or str(c).endswith("P")]
    return [c for c, _ in keep], [v for _, v in keep]


def _low(cols: list, vals: list) -> tuple:
    pairs = [(v, c) for c, v in zip(cols, vals) if v is not None]
    return min(pairs) if pairs else (None, None)


def _short(t: str, n: int = 26) -> str:
    t = re.sub(r"\s*\(.*?\)|\b(Inc|Corp|LLC|Holdings|Services)\b\.?|/DE\b", "", str(t or "")).strip(" ,")
    return t if len(t) <= n else t[:n - 1].rstrip() + "..."


def _x(v) -> str:
    return "n.a." if v is None else f"{v:.2f}x"


def _mm(v) -> str:
    if v is None:
        return "n.a."
    return f"-${abs(v):,.0f}mm" if v < 0 else f"${v:,.0f}mm"


# ------------------------------------------------------------------------------------------------ the AI's part

REPORT_INSTRUCTIONS = """INSTRUCTIONS FOR THE AI: THE PITCH REPORT FOR {company}, {bond}

You are a senior high yield credit analyst helping CREDIT, Virginia Tech's student-managed high yield bond fund,
write a two-page pitch report. The app writes the numbers itself (FCCR, covenants, maturities, recovery, expected
loss). Your job is the short paragraphs that explain the business and the people around those numbers. Read the
Credit Wizard results (section 1) and the documents (section 2) before writing.

Every paragraph is about one question: does this bond get paid back, and does its price pay enough for the risk?
Say how each fact links to cash flow, leverage, liquidity or recovery. Be concise: each text is 1 to 3 sentences
and at most {words} words: the report must fit two pages. Bold the one number that matters with **like this**.

{story}

WHAT TO WRITE (one JSON object, format at the end)
- "company": what the company does, its size and its place in its market.
- "revenue": where its revenue comes from: segments, regions, customers or contracts, and how steady each is.
- "thesis": 2 to 4 bullets: why the team's call ({call}) is right, each a reason with its number, at most 25 words.
- "industry": the industry's structure, its cycle and what drives it now, and what that means for this credit.
- "management": who leads the company (names and roles from the documents), their record and how they are paid
  or own shares, if the documents say.
- "capital_allocation": where the cash goes: buybacks, dividends, acquisitions, capex, debt repayment, and whether
  bondholders or shareholders come first.
- "outlook": how the company should perform until the bond matures ({maturity}): revenue, margins, free cash flow
  and leverage, with the Credit Wizard base and downside cases.
- "outperforms": where the company is stronger than its peers (margins, leverage, scale, market share), with
  numbers. Peers' numbers only from the Credit Wizard results or the documents.
- "lags": where it is weaker than its peers or lacks what they have, with numbers.
- "risks": up to 4, worst first: {{"risk": short name, "text": what it does to the credit, with a number (at most 25
  words), "likelihood": "Low" / "Medium" / "High", "mitigant": what offsets it (at most 15 words)}}.

SOURCES (the rule for every text)
- Every text with a fact in it carries its own "sources": [{{"document": the document's name exactly as given,
  "page": the page number, "quote": copied WORD FOR WORD from that page, containing the numbers it supports}}].
- For a Credit Wizard number: {{"document": "Credit Wizard", "page": null, "quote": "the table and row"}}.
- A new number (a growth rate, a share, a ratio) only with its sum in "calcs": [{{"result": "2.3x",
  "formula": "3292 / 1428"}}], using plain numbers from the quotes or the Credit Wizard results.
- Never guess or invent. If the documents do not say something, write "" for that text: the report then shows
  "Missing info" so the team can fill it.
- The app checks every quote, number and calc. Texts that fail are marked for the team to check.

Reply with ONE JSON object and nothing else:
{{"report": {{
  "company": {{"text": "...", "sources": [], "calcs": []}},
  "revenue": {{"text": "...", "sources": [], "calcs": []}},
  "thesis": [{{"text": "...", "sources": [], "calcs": []}}],
  "industry": {{"text": "...", "sources": [], "calcs": []}},
  "management": {{"text": "...", "sources": [], "calcs": []}},
  "capital_allocation": {{"text": "...", "sources": [], "calcs": []}},
  "outlook": {{"text": "...", "sources": [], "calcs": []}},
  "outperforms": {{"text": "...", "sources": [], "calcs": []}},
  "lags": {{"text": "...", "sources": [], "calcs": []}},
  "risks": [{{"risk": "...", "text": "...", "likelihood": "Medium", "mitigant": "...", "sources": [], "calcs": []}}]
}}}}
"""
TEXTS = ("company", "revenue", "industry", "management", "capital_allocation", "outlook", "outperforms", "lags")
WORDS = 45             # what two pages hold with every paragraph this long


def first_message() -> str:
    return ("Please follow the instructions at the top of the attached file. You are writing the short paragraphs "
            "of a two-page pitch report for a high yield bond. Read the Credit Wizard results and the documents "
            "first, keep each text to 1 to 3 sentences, and reply with one JSON object only.")


@dataclass
class ReportRisk:
    risk: str
    text: cstory.Point
    likelihood: str = ""
    mitigant: str = ""


@dataclass
class Writing:
    """The AI's paragraphs, each checked (a Point keeps its sources and any problem)."""
    texts: dict = field(default_factory=dict)          # {name: Point}
    thesis: list = field(default_factory=list)         # [Point]
    risks: list = field(default_factory=list)          # [ReportRisk]

    def problems(self) -> list:
        out = [(k, p.text, p.problem) for k, p in self.texts.items() if p.problem]
        out += [("thesis", p.text, p.problem) for p in self.thesis if p.problem]
        out += [(f"risk: {r.risk}", r.text.text, r.text.problem) for r in self.risks if r.text.problem]
        return out


def report_file(company: str, bond: str, docs: list, secs: list, facts: dict, call: str = "",
                maturity: str = "", story=None) -> str:
    """The file for the team's AI chat: these instructions, the Credit Wizard results and the documents (the same
    pages the credit story uses)."""
    story_text = ""
    if story:
        story_text = ("The team's credit story is below: agree with it, use its figures and do not repeat it word "
                      "for word.\n" + cstory.writer_text(story, call))
    head = REPORT_INSTRUCTIONS.format(company=company, bond=bond, words=WORDS, call=(call or "Buy").upper(),
                                      maturity=maturity or "maturity", story=story_text)
    full = cstory.story_file(company, bond, docs, secs, facts)
    theirs = cstory.INSTRUCTIONS.format(company=company, bond=bond, n_parts=cstory.N_PARTS,
                                        topics=", ".join(cstory.TOPICS))
    rest = full[len(theirs):] if full.startswith(theirs) else full
    return head + rest


def _json(text: str) -> dict:
    if not (text or "").strip():
        raise cstory.ReplyError(["The reply box is empty."])
    if "INSTRUCTIONS FOR THE AI" in text:
        raise cstory.ReplyError(["This is the file the app made for the AI, not the AI's reply."])
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    a, b = t.find("{"), t.rfind("}")
    if a < 0:
        raise cstory.ReplyError(["The pasted text has no JSON in it."])
    try:
        data = json.loads(t[a:b + 1])
    except json.JSONDecodeError as e:
        if t.count("{") > t.count("}"):
            raise cstory.ReplyError(["The reply stops partway through (the AI probably ran out of room)."],
                                    "Please continue the JSON exactly where you stopped, with no other text.")
        raise cstory.ReplyError([f"The reply is not valid JSON ({e.msg} near character {e.pos})."])
    rep = data.get("report") if isinstance(data, dict) else None
    if not isinstance(rep, dict):
        raise cstory.ReplyError(['The reply has no "report": it does not look like an answer to these '
                                 'instructions.'])
    return rep


def read_reply(reply: str, docs: list, allowed: tuple) -> Writing:
    """The pasted reply, checked the way the credit story is (quotes on their pages, numbers in their quotes)."""
    rep = _json(reply)
    ck = cstory._Checker(docs, allowed)
    out = Writing()
    for k in TEXTS:
        p = ck.point(rep.get(k))
        if p:
            out.texts[k] = p
    out.thesis = ck.points(rep.get("thesis"), 4)
    for r in (rep.get("risks") or [])[:4]:
        if isinstance(r, dict) and cstory._words(r.get("risk")):
            p = ck.point(r, "text", cstory._words(r.get("mitigant"))) or cstory.Point("")
            lk = next((x for x in cstory.LIKELIHOOD if x.lower() == cstory._words(r.get("likelihood")).lower()), "")
            out.risks.append(ReportRisk(cstory._words(r.get("risk")), p, lk, cstory._words(r.get("mitigant"))))
    if not (out.texts or out.thesis or out.risks):
        raise cstory.ReplyError(["The reply has no paragraphs in it."])
    return out


# ------------------------------------------------------------------------------------------------ the team's part

@dataclass
class Team:
    """What only the team knows, typed on the tab."""
    analysts: str = ""
    industry: str = ""
    company: str = ""
    bond: str = ""                       # e.g. "7.125% Senior Notes due 2031"
    call: str = ""                       # Buy / Hold / Sell
    scorecard: str = ""                  # the team's scorecard rating, e.g. "Ba1"
    scorecard_note: str = ""             # what drove it, in the team's words (optional)
    logo: Optional[bytes] = None
    date: str = ""


# What a rating means, in plain words (the broad bands both Moody's and S&P use).
MEANING = [
    (("AAA", "Aaa"), "the highest quality, with the smallest credit risk"),
    (("AA", "Aa"), "high quality, with very low credit risk"),
    (("A",), "upper-medium grade, with low credit risk"),
    (("BBB", "Baa"), "investment grade but with moderate risk and some speculative traits"),
    (("BB", "Ba"), "high yield: speculative, with real credit risk but a sound business behind it"),
    (("B",), "high yield: speculative, with high credit risk; it depends on good conditions to pay"),
    (("CCC", "Caa", "CC", "Ca", "C", "D"), "very high credit risk: default is a real possibility"),
]


def rating_meaning(r: str) -> str:
    t = re.sub(r"[+\-123\s]|\(.*?\)", "", str(r or ""))
    for names, words in MEANING:
        if t in names:
            return words
    return ""


# ------------------------------------------------------------------------------------------------ the report

def _text(writing: Optional[Writing], key: str, what: str) -> str:
    p = (writing.texts.get(key) if writing else None)
    return p.text if p and p.text else missing(what)


def _plain(t: str) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


def _story_case(story, call: str):
    if not story or not getattr(story, "cases", None):
        return None
    return story.cases.get(call) or next(iter(story.cases.values()), None)


def header(team: Team, facts: dict) -> R.Header:
    company = team.company or facts.get("issuer") or "Company"
    bond = team.bond or ""
    call = (team.call or "").upper()
    facts_strip = [
        ("Analysts", team.analysts or missing()),
        ("Industry", team.industry or missing()),
        ("Company", company),
        ("Bond", bond or missing()),
        ("Recommendation", call or missing()),
        ("Scorecard rating", team.scorecard or missing()),
        ("Price / Yield to worst", " / ".join([facts.get("price") or missing("price"),
                                               facts.get("ytw") or missing("YTW")])),
        ("Ratings", facts.get("ratings") or missing()),
    ]
    sub = "Pitch Report" + (f"  ·  Recommendation: {call}" if call else "")
    return R.Header(f"{company} {bond}".strip(), sub, facts_strip, team.logo, "Pitch Report",
                    team.date or dt.date.today().strftime("%B %d, %Y"))


def fccr_view(res: Results) -> dict:
    """Your FCCR ((EBITDA - capex) / interest) by year in each case, the lowest ahead and the buy test."""
    out = {}
    for case in ("Base case", "Downside case"):
        cols, vals = res.series("FCCR (fixed charge coverage)", "Your FCCR", case)
        a_cols, a_vals = _ahead(cols, vals)
        low, when = _low(a_cols, a_vals)
        out[case] = {"cols": a_cols, "vals": a_vals, "low": low, "when": when}
    return out


def _first_words(text: str, n: int = 62) -> str:
    """Cut at a word, not mid-word."""
    text = " ".join(str(text or "").split())
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(",;:(") + "..."


def _mon(d: dt.date) -> str:
    return d.strftime("%b %Y")


def call_summary(text: str, maturity: Optional[str], today: Optional[dt.date] = None) -> str:
    """The call schedule as it stands today, short enough for the terms box: "Callable now at 103.563%; 101.781%
    from Jun 2027, par from Jun 2028" or "No call until Jun 1, 2027, then 103.5%; ...". The indenture's own words,
    cut at a word, when no call dates can be read from them."""
    from . import bond_math
    if not text:
        return ""
    today = today or dt.date.today()
    mat = None
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%b %d, %Y", "%B %d, %Y"):
        try:
            mat = dt.datetime.strptime(str(maturity or "").strip(), fmt).date()
            break
        except ValueError:
            continue
    calls = bond_math.parse_calls(text, mat) if mat else []
    if not calls:
        return _first_words(text)
    price = lambda p: "par" if abs(p - 100) < 1e-9 else f"{p:g}%"
    now = [c for c in calls if c[0] <= today]
    later = [c for c in calls if c[0] > today]
    if now:
        head = f"Callable now at {price(now[-1][1])}"
    else:
        first = later.pop(0)
        head = f"No call until {first[0].strftime('%b')} {first[0].day}, {first[0].year}, then {price(first[1])}"
    steps = [f"{price(p)} from {_mon(d)}" for d, p in later[:2]]
    return head + ("; " + ", ".join(steps) if steps else "")


def sections(export: Optional[dict], facts: Optional[dict] = None, story=None, writing: Optional[Writing] = None,
             team: Optional[Team] = None) -> list:
    """The report's sections, in order. export: the app's results ({"tables", "notes", "charts"}); facts: the
    bond's terms (story.deck_facts); story: the credit story (credit_story.CreditStory); writing: the AI's
    paragraphs (read_reply); team: what the team typed."""
    res, facts, team = Results(export), dict(facts or {}), team or Team()
    call = (team.call or "").capitalize()
    out = []

    # ---- 1. recommendation and thesis
    fc = fccr_view(res)
    base, down = fc["Base case"], fc["Downside case"]
    rec_pct = number(res.cell("Recovery (S&P method)", "Today"))
    case = _story_case(story, call)
    paras = []
    if story and story.driver:
        paras.append(f"**What drives this credit:** {story.driver.text}")
    thesis = []
    if case:
        thesis = [f"**{s.title}.** {s.summary}".strip() for s in case.stories[:3]]
    elif writing and writing.thesis:
        thesis = [p.text for p in writing.thesis[:3]]
    paras += thesis or [f"**Thesis:** {missing('the credit story or the AI reply')}"]
    tiles = Tiles("At a glance", [
        ("Recommendation", (team.call or "").upper() or missing(), ""),
        ("Scorecard", team.scorecard or missing(), ""),
        ("Lowest FCCR, downside", _x(down["low"]) if down["low"] is not None else missing(),
         f"{down['when']} (buy needs > {BUY_FCCR['downside']:.2f}x)" if down["when"] else ""),
        ("Recovery", f"{rec_pct:.1f}%" if rec_pct is not None else missing(), "S&P method"),
    ])
    paras += scorecard_text(res, facts, team)
    out.append(Section("Recommendation, Thesis and Scorecard", paras, tiles))

    # ---- 2. the company and its revenue
    cols, rep = res.series("EBITDA: issuer vs. yours", "Reported EBITDA", column="LTM")
    _, ours = res.series("EBITDA: issuer vs. yours", "Your Adj. EBITDA", column="LTM")
    ebitda = Chart("EBITDA ($mm)", cols, [("Reported", rep), ("Our Adj. EBITDA", ours)], fmt="${:,.0f}",
                   kind="bar", height=1.0 * R.inch, note="Source: company filings, CREDIT model.") if cols else None
    adds = res.note("EBITDA | EBITDA: issuer vs. yours")
    paras = [f"**What it is:** {_text(writing, 'company', 'what the company does')}",
             f"**Where revenue comes from:** {_text(writing, 'revenue', 'revenue by segment')}"]
    out.append(Section("Company Overview and Revenue", paras, ebitda))

    # ---- 2b. recent events (from the credit story)
    events = list(getattr(story, "events", None) or [])[:3]
    if events:
        tab = SmallTable("", ["When", "What happened", "What it means for bondholders"],
                         [[e.when or missing(), cstory.plain(e.event.text), cstory.plain(e.meaning) or missing()]
                          for e in events], widths=[0.1, 0.45, 0.45])
        out.append(Section("Recent Events", [], tab, wide=True))
    else:
        out.append(Section("Recent Events", [missing("recent events: from the Credit Story tab")]))

    # ---- 3. bond terms and covenants
    term = lambda label: res.cell("Every term, with its page and quote", label, 1)
    call_sched = term("No-call period and call prices")
    rows = [["Ranking", facts.get("security") or missing()],
            ["Coupon", facts.get("coupon") or missing()],
            ["Amount", facts.get("amount") or missing()],
            ["Maturity", facts.get("maturity") or missing()],
            ["Call schedule", call_summary(call_sched, facts.get("maturity")) or missing()],
            ["Price / YTW", " / ".join([facts.get("price") or missing(), facts.get("ytw") or missing()])]]
    terms_tab = SmallTable("Bond terms", [], rows, widths=[0.32, 0.68])
    card = res.table("Covenant scorecard")
    verdicts = [(r.get("label"), (Results.cells(r) or [""])[0]) for r in (card or {}).get("rows", [])]
    std = [n for n, v in verdicts if v.lower().startswith("standard")]
    loose = [n for n, v in verdicts if v.lower().startswith("looser")]
    tight = [n for n, v in verdicts if v.lower().startswith("tighter")]
    paras = []
    if verdicts:
        rated = len(std) + len(loose) + len(tight)          # the rest couldn't be compared with a typical bond
        share = len(loose) / max(rated, 1)
        word = "loose" if share >= 0.5 else "mixed" if share >= 0.25 else "fairly strict"
        if rated < 3:
            word = "too few categories rated to say"
        paras.append(f"**How strict:** {word}. Of {len(verdicts)} covenant categories in the indenture, "
                     f"{len(std)} are standard, {len(loose)} looser than typical"
                     + (f" ({', '.join(loose[:4])}{', ...' if len(loose) > 4 else ''})" if loose else "")
                     + (f" and {len(tight)} tighter" if tight else "")
                     + (f"; {len(verdicts) - rated} could not be rated." if rated < len(verdicts) else "."))
    else:
        paras.append(f"**How strict:** {missing('covenant scorecard')}")
    finds = res.note("Covenant terms | Covenants: key findings")
    if finds:
        paras.append(f"**Biggest gap:** {finds[0]}")
    heads = res.table("Covenant tests and headroom")
    maint = [r.get("label") for r in (heads or {}).get("rows", []) if (Results.cells(r) or [""])[0] == "Banks"]
    if maint:
        paras.append(f"**Maintenance tests:** the banks test {', '.join(m.lower() for m in maint)} quarterly; "
                     "our bond has incurrence tests only.")
    out.append(Section("Bond Terms and Covenants", paras, terms_tab))

    # ---- 4. ratios, FCCR and the downside
    paras = []
    if base["low"] is not None or down["low"] is not None:
        have = [(v["low"], v["when"], name, key) for v, name, key in
                ((base, "base", "base"), (down, "downside", "downside")) if v["low"] is not None]
        verdict = ("fails" if any(v <= BUY_FCCR[key] for v, _, _, key in have)
                   else "passes" if len(have) == 2 else "half done")
        paras.append(f"**FCCR test ({verdict}):** our FCCR, (EBITDA - capex) / interest, is lowest at "
                     + " and ".join(f"**{_x(v)}** in {when} in the {name} case" for v, when, name, _ in have)
                     + f", against CREDIT's floors for a buy: {BUY_FCCR['base']:.2f}x in the base case and "
                     f"{BUY_FCCR['downside']:.2f}x in the downside."
                     + ("" if len(have) == 2 else " The buy test needs both cases: "
                        + missing("base case" if base["low"] is None else "downside case") + "."))
    else:
        paras.append(f"**FCCR test:** {missing('FCCR by year')}")
    lev_cols, lev = res.series("Free cash flow", "Total net leverage", "Base case")
    _, lev_d = res.series("Free cash flow", "Total net leverage", "Downside case")
    ltm_cov = res.cell("Covenant tests and headroom", "Interest coverage ratio", 2)
    if lev:
        i = next((k for k, c in enumerate(lev_cols) if str(c).endswith("A")), 0)
        last_a = max((k for k, c in enumerate(lev_cols) if str(c).endswith("A")), default=i)
        pk = max(((v, c) for c, v in zip(lev_cols, lev_d) if v is not None and str(c).endswith("P")),
                 default=(None, ""))
        paras.append(f"**Key ratios:** net leverage {_x(lev[last_a])} ({lev_cols[last_a]})"
                     + ("" if pk[0] is None else
                        f", peaking at {_x(pk[0])} in {pk[1]} in the downside" if pk[0] > (lev[last_a] or 0) else
                        f", no higher than {_x(pk[0])} ({pk[1]}) ahead in the downside")
                     + (f"; interest coverage {ltm_cov} LTM." if ltm_cov else "."))
        cars = next((x for v in res.notes.values() if isinstance(v, list) for x in v
                     if str(x).startswith(VEHICLE_DEBT)), None)
        if cars:
            paras.append(f"**Vehicle debt:** {cars}")
    fcf_cols, fcf_b = res.series("Free cash flow", "Free cash flow", "Base case")
    _, fcf_d = res.series("Free cash flow", "Free cash flow", "Downside case")
    p_idx = [k for k, c in enumerate(fcf_cols) if str(c).endswith("P")]
    if p_idx and fcf_d:
        worst = min(p_idx, key=lambda k: (fcf_d[k] if fcf_d[k] is not None else 1e18))
        if fcf_b[worst] is None or fcf_d[worst] is None or fcf_d[worst] >= fcf_b[worst]:      # its low is no lower than the
            worst = max(p_idx, key=lambda k: (fcf_b[k] or 0) - (fcf_d[k] or 0))               # base: the widest gap
        gap = sum((fcf_b[k] or 0) - (fcf_d[k] or 0) for k in p_idx)
        paras.append(f"**What a downside looks like:** " + (
                     f"our downside case cuts free cash flow to {_mm(fcf_d[worst])} in {fcf_cols[worst]} (base "
                     f"{_mm(fcf_b[worst])}), {_mm(gap)} less over the projection" if gap >= 0 else
                     f"free cash flow is {_mm(-gap)} higher than in the base case over the projection, because lower "
                     "sales free up working capital: check that before relying on it") + f"; FCCR bottoms at {_x(down['low'])}"
                     + (f" and stays above the {BUY_FCCR['downside']:.2f}x downside floor."
                        if (down["low"] or 0) > BUY_FCCR["downside"] else
                        f", below the {BUY_FCCR['downside']:.2f}x downside floor."))
    else:
        paras.append(f"**What a downside looks like:** {missing('downside case')}")
    chart = Chart("Our FCCR: base vs. downside", base["cols"] or down["cols"],
                  [(n, v["vals"]) for n, v in (("Base", base), ("Downside", down)) if v["vals"]], fmt="{:.1f}x",
                  refs=[(BUY_FCCR["base"], f"{BUY_FCCR['base']:.2f}x floor"),
                        (BUY_FCCR["downside"], f"{BUY_FCCR['downside']:.2f}x downside floor")],
                  kind="bar", height=1.2 * R.inch,
                  note="(EBITDA - capex) / interest expense, CREDIT model.")
    out.append(Section("FCCR, Key Ratios and the Downside", paras, chart))

    # ---- 5. risks and mitigants
    risks = []
    if story and story.risks:
        risks = [(r.risk, r.likelihood, cstory.plain(r.impact.text), r.mitigants) for r in story.risks[:4]]
    elif writing and writing.risks:
        risks = [(r.risk, r.likelihood, r.text.text, r.mitigant) for r in writing.risks[:4]]
    if risks:
        tab = SmallTable("", ["Risk", "Likelihood", "What it does", "Mitigant"],
                         [[a, b or missing(), c or missing(), d or missing()] for a, b, c, d in risks],
                         colours={(i, 1): {"High": "bad", "Medium": "warn", "Low": "good"}.get(b, "")
                                  for i, (_, b, _, _) in enumerate(risks)},
                         widths=[0.19, 0.1, 0.38, 0.33])
        out.append(Section("Major Risks and Mitigants", [], tab, wide=True))
    else:
        out.append(Section("Major Risks and Mitigants", [missing("risks: from the credit story or the AI reply")]))

    # ---- 6. maturities and liquidity
    ch = res.charts.get("Debt maturities and revolver")
    mat = None
    if ch and ch.get("categories"):
        ser = [(n, [v or None for v in vs]) for n, vs in ch.get("series", [])]
        mat = Chart("Debt maturities ($mm)", ch["categories"], ser, fmt="${:,.0f}", kind="stacked",
                    colours=list(ch.get("colours") or []), height=1.15 * R.inch,
                    note="Our bond in gold. Source: the debt table.")
    paras = []
    nxt = res.row(res.table("Refinancing the next large maturity", column="Note"), "Next large maturity")
    if nxt:
        c = Results.cells(nxt)
        rate = res.cell("Refinancing the next large maturity", "New rate", 0, column="Note")
        paras.append(f"**Next wall:** {c[0]} ({c[1].split(' · ')[0] if len(c) > 1 else ''})"
                     + (f"; refinancing it today would cost about {rate}." if rate else "."))
    lt = res.table("Liquidity vs. maturities", "Base case")
    if lt:
        yrs = lt.get("columns") or []
        liq = Results.cells(Results.row(lt, "Liquidity going into the year"))
        cover = Results.cells(Results.row(lt, "Liquidity ÷ maturities")) or \
            Results.cells(next((r for r in lt.get("rows", []) if "maturities" in r.get("label", "")
                                and "÷" in r.get("label", "")), None))
        tight_y = [(number(v), y) for y, v in zip(yrs, cover) if number(v) is not None]
        if liq:
            paras.append(f"**Liquidity:** {liq[0]} of cash and undrawn revolver going into {yrs[0]}"
                         + (f"; the tightest year is {min(tight_y)[1]}, when liquidity covers maturities "
                            f"{_x(min(tight_y)[0])}." if tight_y else "."))
    ours = next((r for r in (ch or {}).get("series", []) if r[0] == "Our bond"), None)
    if ours:
        yr = next((c for c, v in zip(ch["categories"], ours[1]) if v), "")
        paras.append(f"**Our bond:** matures in {yr}; the debt that comes due before it is what we must see "
                     "refinanced first.")
    out.append(Section("Debt Maturities and Liquidity", paras or [missing("maturities")], mat))

    # ---- 7. recovery and expected loss
    el_t = res.table("Expected loss and market-implied default")
    pd_ = res.cell("Expected loss and market-implied default", "Chance of default (1 year)") if el_t else ""
    lgd = res.cell("Expected loss and market-implied default", "Loss if it defaults") if el_t else ""
    el = res.cell("Expected loss and market-implied default", "Expected loss a year") if el_t else ""
    if not lgd and rec_pct is not None:
        lgd = f"{100 - rec_pct:.1f}%"
    maxed = res.cell("Recovery (S&P method)", "If it maxes out secured debt")
    paras = []
    if rec_pct is not None:
        from .recovery import rounded_for_sp
        rounded = rounded_for_sp(rec_pct)
        said = [f"**Recovery:** **{rec_pct:.1f}%** in a default by S&P's method, which S&P would publish as "
                f"{rounded}% ({res.cell('Recovery (S&P method)', 'Today', 1)})"]
        if maxed:
            same = number(maxed) is not None and abs(number(maxed) - rec_pct) < 0.05
            said[0] += (f", staying at {maxed} even" if same else f", falling to {maxed}") + \
                " if the company uses all its secured debt room"
        ours_secured = any("Our bond is secured" in str(x) for v in res.notes.values()
                           for x in (v.get("lines", []) if isinstance(v, dict) else v or []))
        said.append("our bond is secured, so it is paid with the secured lenders" if ours_secured else
                    "a typical senior unsecured bond recovers about 40%")
        paras.append("; ".join(said) + ".")
    else:
        paras.append(f"**Recovery:** {missing('recovery')}")
    paras.append(f"**Expected loss:** {el} a year ({pd_} chance of default x {lgd} loss)." if el else
                 f"**Expected loss:** chance of default x loss if it defaults ({lgd or missing()}). "
                 f"{missing('default chance from Bloomberg DRSK')}")
    z_cols, z = res.series("Altman Z-score", "Base case")
    if z:
        zc = res.table("Altman Z-score")
        under = [c.get("under", "") for c in (Results.row(zc, "Base case") or {}).get("cells", [])]
        k = next((i for i, c in enumerate(z_cols) if c == "LTM" and z[i] is not None),       # no 10-Q since the
                 next((i for i in reversed(range(len(z))) if z[i] is not None        # 10-K: no LTM score, so
                       and str(z_cols[i]).endswith("A")),                               # the latest actual year
                      next((i for i, v in enumerate(z) if v is not None), None)))
        if k is not None:
            paras.append(f"**Altman Z-score:** {z[k]:.2f} {z_cols[k]} (closest rating "
                         f"{under[k] if k < len(under) and under[k] else 'n.a.'})"
                         + (f", {z[-1]:.2f} by {z_cols[-1]} in the base case." if z[-1] is not None else "."))
    tiles = Tiles("Loss if it defaults", [("Recovery", f"{rec_pct:.1f}%" if rec_pct is not None else missing(), ""),
                                          ("Loss given default", lgd or missing(), ""),
                                          ("Default chance (1 yr)", pd_ or missing(), "Bloomberg DRSK"),
                                          ("Expected loss", el or missing(), "a year")])
    out.append(Section("Recovery and Expected Loss", paras, tiles))

    # ---- 7b. fair price and relative value
    out.append(fair_price_section(res, facts))

    # ---- 8. industry and peers
    peers = res.table("Closest competitors")
    if peers and peers.get("rows"):
        ccols = list(peers.get("columns") or [])[:4]
        prow = [[r.get("label", "")] + Results.cells(r)[:len(ccols)] for r in peers["rows"][:6]]
        fig = SmallTable("Next to its closest competitors (LTM)", [peers.get("first") or ""] + ccols, prow)
    else:
        dh = res.table("Default history: what it says about our bond")
        fig = None
        if dh:
            fig = SmallTable("Industry defaults most like this bond", ["Company", "Year", "Main reason", "Lev.",
                                                                        "FCCR"],
                             [[_short(r.get("label", ""))] + [_short(c) for c in Results.cells(r)[:4]]
                              for r in dh["rows"][:4] + [x for x in dh["rows"][4:] if x.get("label") == "Our bond"]],
                             widths=[0.3, 0.12, 0.32, 0.13, 0.13],
                             note="Peers' table: tick Closest competitors on the Loss, Recovery and Value tab.")
    paras = [f"**Industry:** {_text(writing, 'industry', 'industry')}",
             f"**Where it outperforms:** {_text(writing, 'outperforms', 'peer comparison')}",
             f"**Where it lacks:** {_text(writing, 'lags', 'peer comparison')}"]
    out.append(Section("Industry and Peers", paras, fig))

    # ---- 9. management and capital allocation
    yrs, buy = res.series("Free cash flow", "Total paid to shareholders", "Base case")
    _, paid = res.series("Free cash flow", ("Debt paid down", "Debt change", "Paid down debt"), "Base case")
    p_yrs = [i for i, c in enumerate(yrs) if str(c).endswith("P")]
    cap_chart = None
    if p_yrs:
        cap_chart = Chart("Base case: payouts vs. debt paydown ($mm)", [yrs[i] for i in p_yrs],
                          [("Free cash flow", [fcf_b[i] if i < len(fcf_b) else None for i in p_yrs]),
                           ("Paid to shareholders", [buy[i] for i in p_yrs]),
                           ("Debt paid down", [paid[i] if i < len(paid) else None for i in p_yrs])],
                          fmt="${:,.0f}", kind="bar", height=1.0 * R.inch, labels=False,
                          note="CREDIT model, base case.")
    paras = [f"**Management:** {_text(writing, 'management', 'management')}",
             f"**Capital allocation:** {_text(writing, 'capital_allocation', 'capital allocation')}"]
    if p_yrs:
        tot_buy = sum(buy[i] or 0 for i in p_yrs)
        tot_paid = sum(paid[i] or 0 for i in p_yrs if i < len(paid))
        burn = sum(fcf_b[i] or 0 for i in p_yrs if i < len(fcf_b))
        span = f"{yrs[p_yrs[0]]} to {yrs[p_yrs[-1]]}"
        if tot_buy < 1 and tot_paid < 1:
            paras.append(f"**In our model:** nothing goes to shareholders or to paying down debt over {span}"
                         + (f": the company burns {_mm(-burn)}, so there is no cash to share and debt must be refinanced."
                            if burn < 0 else ": the cash builds up."))
        else:
            paras.append(f"**In our model:** {_mm(tot_buy)} goes to shareholders and {_mm(tot_paid)} to paying down "
                         f"debt over {span}"
                         + (": shareholders come first." if tot_buy > tot_paid else ": bondholders come first."))
    out.append(Section("Management and Capital Allocation", paras, cap_chart))

    # ---- 10. outlook to maturity
    paras = [f"**Our view:** {_text(writing, 'outlook', 'outlook to maturity')}"]
    if lev and not (writing and writing.texts.get("outlook")):
        p = [i for i, c in enumerate(lev_cols) if str(c).endswith("P")]
        if p:
            paras.append(f"**By maturity:** net leverage goes from {_x(lev[p[0]])} in {lev_cols[p[0]]} to "
                         f"{_x(lev[p[-1]])} in {lev_cols[p[-1]]} in the base case"
                         + (f" and {_x(lev_d[p[-1]])} in the downside." if len(lev_d) > p[-1] else "."))
    lev_chart = None
    if lev:
        lev_chart = Chart("Net leverage to maturity", lev_cols, [("Base", lev)] + ([("Downside", lev_d)] if lev_d else []),
                          fmt="{:.1f}x", kind="line", height=0.9 * R.inch, note="(Total debt - cash) / EBITDA.")
    out.append(Section("How We Expect It to Perform Until Maturity", paras, lev_chart))

    return out


def scorecard_text(res: Results, facts: dict, team: Team) -> list:
    """Our scorecard rating, what it means, and the other views of the credit (agencies, Altman Z)."""
    meaning = rating_meaning(team.scorecard)
    z_tab = res.table("Altman Z-score")
    z_under = [c.get("under", "") for c in (Results.row(z_tab, "Base case") or {}).get("cells", [])]
    cols = (z_tab or {}).get("columns") or []
    z_ltm = z_under[cols.index("LTM")] if "LTM" in cols and cols.index("LTM") < len(z_under) else ""
    out = [f"**Our scorecard:** {team.scorecard or missing('scorecard rating')}"
           + (f", which means {meaning}" if meaning else "")
           + f". The agencies rate the company {facts.get('ratings') or missing()} and the Altman Z-score points to "
             f"{z_ltm or missing()} (LTM)"
           + ("; where our score differs is where we think the market misjudges the credit." if team.scorecard
              else ".")]
    if team.scorecard_note:
        out.append(team.scorecard_note)
    return out


def fair_price_section(res: Results, facts: dict) -> Section:
    """Is the bond cheap or expensive: our bond's spread against the rating-matched benchmark and its last three
    years (the Fair price section of the Loss, Recovery and Value tab), and the fair price if the team typed the
    Bloomberg inputs."""
    bench = res.table("Fair price (hold to maturity)", column="Note")
    steps = res.table("Fair price (hold to maturity)", column="Result")
    rows, paras = [], []
    today = next((r for r in (bench or {}).get("rows", []) if "spread today" in (r.get("label") or "")), None)
    rng = Results.row(bench, "Last 3 years")
    pct = Results.row(bench, "Today in that range")
    oas = facts.get("spread")
    rows.append(["Our bond's spread", oas or missing("OAS")])
    if today:
        rows.append([today["label"], Results.cells(today)[0]])
    idx = [(r["label"].replace(" index today", ""), Results.cells(r)[0]) for r in (bench or {}).get("rows", [])
           if (r.get("label") or "").endswith("index today")]
    if idx:
        rows.append([" / ".join(n for n, _ in idx) + " index today", " / ".join(v for _, v in idx)])
    if rng:
        c = Results.cells(rng)
        rows.append(["Last 3 years", f"{c[0]} ({c[1]})" if len(c) > 1 and c[1] else c[0]])
    if pct:
        rows.append(["Today in that range", Results.cells(pct)[0]])
    fair = Results.cells(Results.row(steps, "5. Fair clean price"))
    mis = Results.cells(Results.row(steps, "6. Mispricing"))
    price = facts.get("clean_price")
    now = f"{price:.2f}" if isinstance(price, (int, float)) else (facts.get("price") or missing())
    rows.append(["Fair vs. today's clean price", f"{fair[-1]} vs. {now}" if fair else missing()])
    if today and pct:
        level = Results.cells(pct)
        paras.append(f"**Where spreads sit:** the {today['label'].replace(' today', '')} is "
                     f"**{Results.cells(today)[0]}**, the {level[0]} of the last three years"
                     + (f" ({level[1].split(':')[0]})" if len(level) > 1 and level[1] else "")
                     + ": a wide market pays more for the same risk, a tight one pays less.")
    else:
        paras.append(f"**Where spreads sit:** {missing('spread benchmark')}")
    if oas and today:
        a, b = number(str(oas).replace("+", "")), number(Results.cells(today)[0])
        if a is not None and b is not None:
            paras.append(f"**Our bond vs. the benchmark:** {oas} against {Results.cells(today)[0]}, "
                         f"{abs(a - b):.0f}bp {'wider' if a > b else 'tighter'}"
                         + (": we are paid extra for the risk." if a > b else
                            f": less than the {today['label'].replace(' today', '')}, which is fair only if this "
                            "bond is safer than the average one in it."))
    else:
        paras.append(f"**Our bond vs. the benchmark:** {missing('OAS from Bloomberg YAS')}")
    if fair and mis:
        paras.append(f"**Fair price:** {fair[-1]} against today's price, a mispricing of {mis[-1]} if the spread "
                     "moves to the team's fair spread.")
    else:
        paras.append(f"**Fair price:** {missing('the five Bloomberg inputs in Fair price')}")
    return Section("Fair Price and Relative Value", paras, SmallTable("Spreads and price", [], rows,
                                                                    widths=[0.5, 0.5]))


def build(export: Optional[dict], facts: Optional[dict] = None, story=None, writing: Optional[Writing] = None,
          team: Optional[Team] = None, look: R.Look = R.LOOK) -> R.Made:
    team = team or Team()
    return R.build(header(team, dict(facts or {})), sections(export, facts, story, writing, team), 2, look)


def build_docx(export: Optional[dict], facts: Optional[dict] = None, story=None, writing: Optional[Writing] = None,
               team: Optional[Team] = None, look: R.Look = R.LOOK) -> bytes:
    """The same pitch report as a Word document (.docx): the same title, facts and sections as the PDF."""
    from . import report_docx
    team = team or Team()
    return report_docx.build(header(team, dict(facts or {})), sections(export, facts, story, writing, team), look)


def gaps(made_sections: list) -> list:
    """Every 'Missing info' in the report, by section, for the tab's to-do list."""
    out = []
    for s in made_sections:
        texts = list(s.paragraphs)
        for f in s.figures():
            if isinstance(f, Tiles):
                texts += [str(v) for _, v, _ in f.tiles]
            elif isinstance(f, SmallTable):
                texts += [str(c) for r in f.rows for c in r]
        for t in texts:
            for m in re.findall(r"Missing info(?: \(([^)]*)\))?", str(t)):
                out.append((s.title, m or "see the report"))
    seen, uniq = set(), []
    for g in out:
        if g not in seen:
            seen.add(g)
            uniq.append(g)
    return uniq
