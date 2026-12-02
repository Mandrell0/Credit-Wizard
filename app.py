"""Credit Wizard - covenant analysis results screen.

Run with:   .venv\\Scripts\\streamlit run app.py

Everything on screen lives in this one file. All the math lives in engine/;
this file only collects inputs and shows results.

Layout
  Sidebar ......... team model files, saved terms file, and the list of documents behind the terms
  Results tab ..... errors, model issues, issues that affect the results, EBITDA choice, one tab per
                    scenario, company-wide sections (covenant notes, refinancing, Altman Z-score,
                    recovery, fair price, expected loss)
  Sidebar ......... team models; the company's deal PDFs, read one document at a time by Claude, free
                    through each person's own claude.ai account; which company to show
  (inside Results) collapsed boxes to change the 10-Q debt table (under Liquidity) and the S&P recovery
                    assumptions (under Recovery)
Citations never sit on the numbers: each section has a "Sources" box in its corner.
Tables are drawn as HTML so that row names and cells can show hover tips.
"""

from __future__ import annotations

import copy
import datetime as dt
import html
import io
import json
import math
import os
import re
import urllib.parse
import zlib
from dataclasses import replace
from pathlib import Path

import altair as alt
import openpyxl
import pandas as pd
import streamlit as st

from engine import calculations as calc
from engine import documents as docs_engine
from engine import extraction as ai
from engine import flags
from engine import export as xl
from engine import pricing
from engine import protections as prot
from engine import review as rv
from engine import slide_wishes as wishes
from engine import slides as deck
from engine import share
from engine import bonds
from engine import commentary as cm
from engine import model_checks
from engine import zscore as zs
from engine.analysis import Options, analyze
from engine.ebitda import BASIS_LABELS, CREDIT, ISSUER, REPORTED, SUGGESTED
from engine.explain import money, pct, times
from engine.model_loader import ModelFormatError, load_team_model
from engine.recovery import RATING_LADDER, SP_SCALE, grade_range, sp_grade
from engine.sensitivity import ALL_DEBT, FLOATING
from engine.terms import TermsError, capital_structure_from_dict, terms_from_dict

ROOT = Path(__file__).parent
FIXED_PREMIUM_BP = Options().refi_premium * 10000       # fixed-rate premium over the term loan rate
FIXTURES = ROOT / "fixtures"
SLIDE_TEMPLATE = ROOT / "templates" / "credit_slide_template.pptx"     # the CREDIT standard format
SAMPLE_MODELS = [ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx",
                 ROOT / "XPO_CREDIT_Underwriting_Model Downside.xlsx"]

# Cell colours: (background, text). Text colour is fixed so cells stay readable in dark mode.
PALETTE = {
    "red": ("#f5c6cb", "#721c24"),
    "yellow": ("#ffeeba", "#6b5200"),
    "green": ("#c3e6cb", "#155724"),
    "grey": ("#c6cacf", "#2b2f33"),          # Altman grey zone (as the CREDIT guide shades it)
    "n.a.": ("#e2e3e5", "#383d41"),
    "Available": ("#bee5eb", "#0c5460"),
    "Not available": ("#d6d8db", "#1b1e21"),
}
SHORT = {CREDIT: "Your Adj. EBITDA", SUGGESTED: "Suggested Adj. EBITDA", ISSUER: "Issuer Adj. EBITDA",
         REPORTED: "Reported EBITDA"}
BASIS_ORDER = [CREDIT, SUGGESTED, ISSUER, REPORTED]
FORMULA = {"secured_leverage": "(Secured debt − cash) ÷ {e}",
           "total_leverage": "(Total debt − cash) ÷ {e}",
           "gross_leverage": "Total debt ÷ {e}",
           "coverage": "{e} ÷ interest expense"}
MODE_SHORT = {FLOATING: "Floating-rate debt only", ALL_DEBT: "All debt"}

# Plain-English definitions shown when hovering over an underlined word.
GLOSSARY = {
    "EBITDA": "Earnings before interest, taxes, depreciation and amortization: a rough measure of the cash "
              "profit the business makes before paying lenders and the tax man.",
    "Adj. EBITDA": "EBITDA after 'add-backs': one-off costs added back so the number shows the normal, "
                   "ongoing business.",
    "add-backs": "Costs added back to EBITDA because they are seen as one-off (e.g. restructuring). "
                 "Companies like to add back a lot; you decide how much to accept.",
    "add-back": "A cost added back to EBITDA because it is seen as one-off (e.g. restructuring).",
    "FCCR": "Fixed charge coverage ratio: how many times earnings cover the fixed costs of debt (mainly "
            "interest). Higher is safer.",
    "fixed charges": "Mainly interest expense (plus preferred dividends, which this company does not have).",
    "indenture": "The legal contract for a bond. It holds the bond's covenants.",
    "covenants": "Promises the company makes to its lenders, e.g. to keep a ratio under a limit.",
    "covenant": "A promise the company makes to its lenders, e.g. to keep a ratio under a limit.",
    "maintenance test": "A covenant checked every quarter whether or not the company does anything. "
                        "Failing it is a default.",
    "incurrence test": "A covenant checked only when the company wants to do something (borrow, pay a "
                       "dividend). Failing it just blocks that action; it is not a default.",
    "net leverage": "(Debt − cash) ÷ EBITDA: how many years of earnings it would take to repay the debt. "
                    "Lower is safer.",
    "basket": "A fixed allowance in the documents: an amount the company may borrow or pay out no matter "
              "what its ratios are.",
    "baskets": "Fixed allowances in the documents: amounts the company may borrow or pay out no matter what "
               "its ratios are.",
    "restricted payments": "Cash paid out to shareholders: dividends and share buybacks.",
    "liens test": "The bond's limit on secured debt. Secured lenders get paid before us in a default.",
    "secured debt": "Debt backed by the company's assets. In a default it is repaid before unsecured "
                    "bonds like ours.",
    "cross-acceleration": "Our bond only becomes due early if another lender actually demands early "
                          "repayment, not merely because another covenant was broken.",
    "fall away": "The covenants stop applying once the company becomes investment grade.",
    "investment grade": "A credit rating of BBB- or higher: the safest tier of borrowers.",
    "revolver": "A revolving credit facility: a bank credit line the company can draw, repay and draw again.",
    "springing maturity": "A loan whose due date moves earlier if a condition is not met (here, if another "
                          "bond is still large shortly before it matures).",
    "LTM": "Last twelve months: the most recent four quarters added together.",
    "recovery": "How much of the bond we would get back if the company defaulted, as % of face value.",
    "priority claims": "Claims paid before all lenders in bankruptcy, e.g. some leases, taxes and admin costs.",
    "enterprise value": "What the whole business would be worth if sold, which is what creditors share in a "
                        "default.",
    "SOFR": "The benchmark short-term US interest rate that floating-rate loans are priced off.",
    "basis points": "Hundredths of a percent: 100bp = 1%.",
    "yield to worst": "The lowest yield a bond can give, assuming the company calls it at the worst time "
                      "for the holder.",
    "expected loss": "Chance of default × the share we would lose if it happens. A yearly cost of holding "
                     "the bond.",
    "expected yield": "What the bond pays us minus the expected loss.",
    "DRSK": "Bloomberg's default risk model: the chance the company defaults in the next year.",
    "ratio debt": "New debt the bond allows as long as the FCCR stays above its limit after borrowing.",
    "cushion": "How far EBITDA could fall before the covenant is broken.",
    "liquidity": "Cash on hand plus what the company can still draw on its revolver.",
    "default": "When a company breaks its loan terms or misses a payment; lenders can then demand repayment.",
}

LOGO = ROOT / "assets" / "wizard.png"
ICON = ROOT / "assets" / "wizard_icon.png"
st.set_page_config(page_title="Credit Wizard", page_icon=str(ICON) if ICON.exists() else None, layout="wide")
ss = st.session_state

CSS = """
<style>
[class*="st-key-exp_hidden"] {display:none}
.ct {width:100%; border-collapse:collapse; font-size:0.86rem; margin:2px 0 6px 0}
.ct th {text-align:right; padding:5px 8px; border-bottom:2px solid rgba(128,128,128,.45); font-weight:600;
        white-space:nowrap}
.ct td {text-align:right; padding:5px 8px; border-bottom:1px solid rgba(128,128,128,.22); white-space:nowrap;
        vertical-align:top}
.ct th:first-child, .ct td:first-child {text-align:left}
.ct td.lab {white-space:normal; min-width:230px; max-width:320px}
.ct td.left, .ct th.left {text-align:left; white-space:normal}
.ct tr.total td {font-weight:700; border-top:2px solid rgba(128,128,128,.45)}
.ct tr.dim td {opacity:.6}
.ct tr.wrap td {white-space:normal; font-size:.78rem; max-width:150px}
.ct tr.indent td:first-child {padding-left:22px}
.ct .pc {width:62px; font-size:.78rem; opacity:.55}
.ct .st {font-weight:600}
.ct .df {background:rgba(100,140,200,.10)}
.ct .why {text-align:left; white-space:normal; font-size:.8rem; opacity:.85; min-width:260px}
.fx {display:block; font-size:.74rem; opacity:.6; font-weight:400; margin-top:1px}
.tip {position:relative; cursor:help}
.tip .tt {visibility:hidden; opacity:0; transition:opacity .12s; position:absolute; z-index:9999; top:100%;
          left:0; margin-top:4px; width:max-content; max-width:330px; background:#1f2430; color:#f4f6fa;
          padding:7px 10px; border-radius:6px; font-size:.78rem; font-weight:400; line-height:1.4;
          white-space:normal; text-align:left; box-shadow:0 4px 14px rgba(0,0,0,.25)}
.tip:hover .tt {visibility:visible; opacity:1}
.tip.r .tt {left:auto; right:0}
.arw {display:inline-block; font-size:.85rem; opacity:.55; padding:0 6px; margin-left:2px; color:#4a6fa5}
.g {border-bottom:1px dotted currentColor}
.note {font-size:.9rem; line-height:1.5; margin:0 0 8px 0}
.note.small {font-size:.82rem; opacity:.8}
.covh {margin:14px 0 0 0; font-size:.98rem}
.alerts {border:1px solid rgba(128,128,128,.35); border-radius:8px; padding:10px 14px; margin:4px 0 14px 0}
.alerts h4 {font-size:.85rem; margin:8px 0 2px 0; padding:0; letter-spacing:.02em; text-transform:uppercase}
.alerts ul {margin:0 0 4px 0; padding-left:20px; font-size:.86rem}
.alerts .e h4 {color:#c0392b} .alerts .w h4 {color:#b7791f} .alerts .i h4 {color:#4a6fa5}
.alerts .sub {font-size:.78rem; opacity:.75; margin:0 0 4px 0}
.alertrow {display:flex; flex-wrap:wrap; gap:12px; margin:4px 0 14px 0}
.alertrow .alerts {flex:1 1 360px; margin:0}
.docs {font-size:.84rem; margin:0 0 4px 0}
.pagebox {white-space:pre-wrap; font-family:ui-monospace,Consolas,monospace; font-size:.8rem; line-height:1.4;
          max-height:560px; overflow-y:auto; border:1px solid rgba(128,128,128,.35); border-radius:6px;
          padding:10px 12px; margin:4px 0 6px 0}
.docs .dh {font-size:.72rem; text-transform:uppercase; letter-spacing:.04em; opacity:.7; margin:6px 0 2px 0}
.docs ul {list-style:none; margin:0; padding:0}
.docs li {margin:1px 0; cursor:help}
.docs .mk {display:inline-block; width:1.2em; font-weight:700}
.docs .have .mk {color:#2e8540} .docs .miss {opacity:.7} .docs .miss .mk {color:#888}
.cards {display:flex; gap:14px; flex-wrap:wrap; align-items:stretch; margin:4px 0 12px 0}
.card {border-radius:8px; padding:10px 14px; min-width:150px}
.card .cl {font-size:.78rem; opacity:.7}
.card .cv {font-size:1.5rem; font-weight:600; line-height:1.3}
.card .cs {font-size:.76rem; opacity:.65}
.card.rep {border:1px dashed rgba(128,128,128,.6); background:rgba(128,128,128,.08); opacity:.85}
.grp {border:1px solid rgba(128,128,128,.35); border-radius:10px; padding:6px 8px 4px 8px}
.grp .gl {font-size:.74rem; text-transform:uppercase; letter-spacing:.04em; opacity:.6; padding:0 6px}
.grp .row {display:flex; gap:10px; flex-wrap:wrap}
.card.main {background:rgba(60,120,200,.12); border:1px solid rgba(60,120,200,.45)}
.card.plain {background:rgba(128,128,128,.05)}
.chip {padding:2px 8px; border-radius:4px; margin-right:4px; font-size:.8rem}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# =============================================================== small helpers

def md(text) -> str:
    """Make text safe for st.markdown ($ would otherwise start a math formula)."""
    return str(text).replace("$", "\\$")


def esc(text) -> str:
    """Make text safe inside HTML ($ written as an entity so it is never read as math)."""
    return html.escape(str(text), quote=True).replace("$", "&#36;")


def clean(v):
    """Turn pandas blanks (NaN / NaT) into None."""
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if v is pd.NaT:
        return None
    return v


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_") or "item"


def to_mm(v):
    v = clean(v)
    return None if v is None else v / 1000.0


def from_mm(v):
    v = clean(v)
    return None if v is None else float(v) * 1000.0


def to_pct(v):
    v = clean(v)
    return None if v is None else round(v * 100.0, 6)


def from_pct(v):
    v = clean(v)
    return None if v is None else float(v) / 100.0


def iso(v):
    v = clean(v)
    if v is None:
        return None
    if isinstance(v, (dt.datetime, pd.Timestamp)):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v)[:10]


def as_date(s):
    return dt.date.fromisoformat(s) if s else None


# ------------------------------------------------------------- hover tips

def tip(inner_html: str, tip_text: str, right: bool = False, cls: str = "") -> str:
    """Wrap some HTML so hovering shows tip_text."""
    if not tip_text:
        return inner_html
    return (f"<span class='tip{' r' if right else ''}{' ' + cls if cls else ''}'>{inner_html}"
            f"<span class='tt'>{esc(tip_text)}</span></span>")


_GLOSS_KEYS = sorted(GLOSSARY, key=len, reverse=True)
_GLOSS_RE = re.compile(r"(?<![\w.])(" + "|".join(re.escape(k) for k in _GLOSS_KEYS) + r")(?!\w)", re.IGNORECASE)


def gloss(text_html: str) -> str:
    """Underline the first use of each hard word in a block and show its definition on hover.
    Only touches the text between HTML tags, never the tags themselves."""
    seen = set()
    lookup = {k.lower(): k for k in GLOSSARY}

    def sub(m):
        key = lookup[m.group(1).lower()]
        root = key.lower().rstrip("s")
        if root in seen:
            return m.group(0)
        seen.add(root)
        return tip(m.group(0), GLOSSARY[key], cls="g")

    parts = re.split(r"(<[^>]+>)", text_html)     # callers pass plain text or simple <b> tags
    for i, part in enumerate(parts):
        if not part.startswith("<"):
            parts[i] = _GLOSS_RE.sub(sub, part)
    return "".join(parts)


def note(text: str, small: bool = False, bold: bool = False) -> None:
    """A paragraph of plain text with the glossary applied."""
    body = gloss(esc(text))
    if bold:
        body = f"<b>{body}</b>"
    st.markdown(f"<div class='note{' small' if small else ''}'>{body}</div>", unsafe_allow_html=True)


def bullets(items: list, bold_flags: list = None) -> None:
    lis = []
    for j, t in enumerate(items):
        b = gloss(esc(t))
        if bold_flags and bold_flags[j]:
            b = f"<b>{b}</b>"
        lis.append(f"<li>{b}</li>")
    st.markdown(f"<ul class='note'>{''.join(lis)}</ul>", unsafe_allow_html=True)


# ============================================================ terms bundles
# A "bundle" holds everything loaded about one company:
#   terms (covenants, baskets, notes), capital_structure (10-Q debt), recovery (S&P inputs)

def fixture_prefixes() -> list:
    return sorted(p.name[: -len("_terms.json")] for p in FIXTURES.glob("*_terms.json"))


def load_fixture_bundle(prefix: str) -> dict:
    return {
        "terms": json.loads((FIXTURES / f"{prefix}_terms.json").read_text(encoding="utf-8")),
        "capital_structure": json.loads((FIXTURES / f"{prefix}_capital_structure.json").read_text(encoding="utf-8")),
        "recovery": json.loads((FIXTURES / f"{prefix}_sp_recovery.json").read_text(encoding="utf-8")),
    }


def set_base_bundle(bundle: dict) -> None:
    ss.base_bundle = bundle
    ss.bundle_version = ss.get("bundle_version", 0) + 1


if "base_bundle" not in ss:
    if not fixture_prefixes():
        st.error("No saved terms found in the fixtures folder.")
        st.stop()
    set_base_bundle(load_fixture_bundle(fixture_prefixes()[0]))


# ======================================================= documents checklist
# (type, name, words that identify it in a file name, why it helps)
# The only documents the analysis reads. A term loan agreement is needed only if the company has a term loan.
REQUIRED_DOCS = [
    ("indenture", "Bond indenture", ("indenture",), "Our bond's covenants, baskets and definitions."),
    ("revolver", "Revolver credit agreement", ("revolver", "revolving", "credit agreement"),
     "The banks' maintenance covenants and the revolver's size."),
    ("term_loan", "Term loan credit agreement (only if the company has one)", ("term loan", "tla", "tlb"),
     "Bank covenants and the term loan's terms. Skip it if the company has no term loan."),
    ("10q", "Most recent 10-Q", ("10-q", "10q"), "Today's debt, cash and latest quarter."),
]
IF_ANY = {"term_loan"}            # not counted as missing


def documents_on_file(bundle: dict) -> set:
    """Document types behind the loaded terms, by a 'type' field or by words in the name."""
    found = set()
    docs = list((bundle.get("terms", {}).get("documents") or {}).items())
    src = (bundle.get("recovery") or {}).get("source") or {}
    if src.get("document"):
        docs.append(("rating", {"type": "rating", "short_name": src["document"]}))
    for key, d in docs:
        if d.get("type"):
            found.add(d["type"])
            continue
        text = " ".join(str(x) for x in (key, d.get("short_name", ""), d.get("file", ""))).lower()
        for t, _, words, _ in REQUIRED_DOCS:
            if any(w in text for w in words):
                found.add(t)
                break
    return found


def documents_checklist(bundle: dict, uploaded: set = frozenset()) -> None:
    have = documents_on_file(bundle) | set(uploaded)

    def items(lst):
        return "".join(
            f"<li class='{'have' if t in have else 'miss'}' title='{html.escape(why, quote=True)}'>"
            f"<span class='mk'>{'✓' if t in have else '○'}</span>{html.escape(name)}</li>" for t, name, _, why in lst)
    st.markdown("<div class='docs'><div class='dh'>Needed</div><ul>" + items(REQUIRED_DOCS) + "</ul></div>",
                unsafe_allow_html=True)
    missing = [n for t, n, _, _ in REQUIRED_DOCS if t not in have and t not in IF_ANY]
    if missing:
        st.caption("Missing required: " + ", ".join(missing) + ". Results that need them may be incomplete.")
    else:
        st.caption("✓ = behind the terms in use, or uploaded. Hover a document to see why it helps.")


# ================================================================== sidebar

@st.cache_data(show_spinner=False)
def load_model_bytes(name: str, data: bytes, chosen: tuple = ()):
    return load_team_model(io.BytesIO(data), name, overrides=dict(chosen))


# Rows picked by hand under "How your model was read", saved per model file name
CHOICES_FILE = Path(os.environ.get("CREDIT_MODEL_CHOICES") or ROOT / "model_row_choices.json")


# The bond picked at the top of Results, saved per company
BOND_CHOICES_FILE = Path(os.environ.get("CREDIT_BOND_CHOICES") or ROOT / "bond_choices.json")


def load_bond_choices() -> dict:
    try:
        return json.loads(BOND_CHOICES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_bond_choice(company: str, key: str) -> None:
    choices = load_bond_choices()
    choices[ai.company_key(company) or company] = key
    try:
        BOND_CHOICES_FILE.write_text(json.dumps(choices, indent=2), encoding="utf-8")
    except OSError:
        pass


def load_row_choices() -> dict:
    try:
        return json.loads(CHOICES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_row_choice(model_name: str, key: str, row) -> None:
    choices = load_row_choices()
    mine = choices.setdefault(model_name, {})
    if row is None:
        mine.pop(key, None)
    else:
        mine[key] = int(row)
    try:
        CHOICES_FILE.write_text(json.dumps(choices, indent=2), encoding="utf-8")
    except OSError:
        pass


with st.sidebar:
    st.header("1. Your models")
    uploads = st.file_uploader("Upload your model files (.xlsx), one per scenario", type=["xlsx"],
                               accept_multiple_files=True)
    ss.setdefault("use_samples", False)      # off at the start: nothing is shown until you load something
    use_samples = st.checkbox("Use the XPO sample models (Base + Downside)", key="use_samples",
                              disabled=bool(uploads), help="To try the app. Ignored when you upload your own files.")
    models_box = st.container()     # how each model was read (filled once the models are loaded)

    docs_box = st.container()       # 2. company documents   (filled below, once that code is defined)
    read_box = st.container()       # 3. reading them with Claude
    company_box = st.container()    # 4. which company the Results tab shows


# ================================================ load models (fail loudly)

model_errors = []
models = []
model_files = []        # (name, bytes) for each loaded model, in the same order
sources = [(f.name, f.getvalue()) for f in uploads] if uploads else \
    ([(p.name, p.read_bytes()) for p in SAMPLE_MODELS if p.exists()] if use_samples else [])
row_choices = load_row_choices()
for name, data in sources:
    try:
        models.append(load_model_bytes(name, data, tuple(sorted(row_choices.get(name, {}).items()))))
        model_files.append((name, data))
    except ModelFormatError as e:
        model_errors.append(str(e))
    except Exception as e:  # a file openpyxl cannot read at all
        model_errors.append(f"{name}: could not open this file as an Excel model ({e}).")



READ_COLOUR = {"exact": "green", "chosen": "green", "close": "yellow", "missing": "red"}
READ_TEXT = {"exact": "found", "chosen": "picked by you", "close": "close match: check it", "missing": "not found"}


def pick_row(model_name: str) -> None:
    key, row = ss.get(f"rowkey_{model_name}"), ss.get(f"rowpick_{model_name}")
    save_row_choice(model_name, key, None if row == "auto" else row)


def show_how_models_were_read() -> None:
    """Sidebar: for each model, which row each main line item came from, and a way to pick another row."""
    if not models:
        return
    with models_box.expander("How your model was read", expanded=any(
            r.status in ("close", "missing") for m in models for r in m.read if r.need != "extra")):
        for m in models:
            name = Path(m.path).name
            st.markdown(f"**{esc(name)}** ({esc(m.scenario_name)})")
            shown = [r for r in m.read if r.need != "extra" or r.status in ("close", "chosen")]
            lis = "".join(
                f"<li><span style='{colour_css(READ_COLOUR[r.status])};padding:0 4px;border-radius:3px'>"
                f"{esc(READ_TEXT[r.status])}</span> <b>{esc(r.title)}</b>"
                + (f": row {r.row} '{esc(r.label)}'" if r.row else
                   (": the results that use it show n.a." if r.need == "main" else "")) + "</li>"
                for r in shown)
            st.markdown(f"<ul class='note' style='font-size:0.85em'>{lis}</ul>", unsafe_allow_html=True)
            items = {r.key: r for r in m.read}
            key = st.selectbox("Change a line item", list(items), key=f"rowkey_{name}",
                               format_func=lambda k: items[k].title)
            sheet = items[key].sheet
            rows = ["auto"] + [r for r, _ in m.row_labels.get(sheet, [])]
            labels = dict(m.row_labels.get(sheet, []))
            current = items[key].row if items[key].status == "chosen" else "auto"
            st.selectbox(f"Row to use ('{sheet}' tab)", rows, index=rows.index(current) if current in rows else 0,
                         key=f"rowpick_{name}",
                         format_func=lambda r: "Let the app find it" if r == "auto" else f"Row {r}: {labels[r]}")
            st.button("Use this row", key=f"rowsave_{name}", on_click=pick_row, args=(name,),
                      help="Saved for this model file; the results update at once.")


@st.cache_resource(show_spinner=False)
def open_workbook(name: str, data: bytes):
    """The model's saved values, for the model review (one read per file)."""
    return openpyxl.load_workbook(io.BytesIO(data), data_only=True)


# ================================================ editable debt and recovery

def src_cols(src: dict) -> dict:
    src = src or {}
    return {"source_doc": src.get("document"), "page": src.get("page"),
            "section": src.get("section"), "quote": src.get("quote")}


def src_from(row: dict, default_doc=None) -> dict:
    page = clean(row.get("page"))
    return {"document": clean(row.get("source_doc")) or default_doc,
            "page": int(page) if page is not None else None,
            "section": clean(row.get("section")) or "", "quote": clean(row.get("quote")) or ""}


def editor(df: pd.DataFrame, key: str, column_config: dict, ui=st) -> list:
    if isinstance(ui, _Quiet):          # not drawn here: apply the edits typed into the table (kept by Streamlit)
        return _with_edits(df, ss.get(f"{key}_{ss.bundle_version}"))
    out = st.data_editor(df, key=f"{key}_{ss.bundle_version}", num_rows="dynamic", hide_index=True,
                         column_config=column_config, width="stretch")
    return [{k: clean(v) for k, v in r.items()} for r in out.to_dict("records")]


class _Quiet:
    """Stands in for st while the debt and recovery inputs are only read: the boxes are drawn further down the
    Results tab (under Liquidity and Recovery), but the analysis above needs their values first."""
    def columns(self, n):
        return [self] * (n if isinstance(n, int) else len(n))

    def caption(self, *a, **k):
        pass

    subheader = caption

    def number_input(self, label, value=None, key=None, **k):
        return ss.get(key, value)

    def date_input(self, label, value=None, key=None, **k):
        return ss.get(key, value)


def _with_edits(df: pd.DataFrame, state) -> list:
    """The table's rows after the edits Streamlit keeps for a data editor (changed, deleted and added rows)."""
    rows = [{k: clean(v) for k, v in r.items()} for r in df.to_dict("records")]
    if not isinstance(state, dict):
        return rows
    for i, change in (state.get("edited_rows") or {}).items():
        if int(i) < len(rows):
            rows[int(i)].update(change)
    gone = {int(i) for i in state.get("deleted_rows") or []}
    rows = [r for j, r in enumerate(rows) if j not in gone]
    return rows + [dict(r) for r in state.get("added_rows") or []]


def source_config(doc_keys: list) -> dict:
    return {
        "source_doc": st.column_config.SelectboxColumn("Source document", options=doc_keys, required=True),
        "page": st.column_config.NumberColumn("PDF page", min_value=1, step=1, format="%d", required=True,
                                              help="The PDF page number, not the number printed on the page."),
        "section": st.column_config.TextColumn("Section", required=True),
        "quote": st.column_config.TextColumn("Short quote", required=True, width="large"),
    }


# ---------------------------------------------------------------- S&P rating look-up (top of Results)

SP_NOT_RATED = "Not entered"
SP_NO_GRADE = "None published"
SP_RATINGS = [SP_NOT_RATED] + RATING_LADDER[::-1]
SP_GRADES = [SP_NO_GRADE] + [g for g, _, _ in SP_SCALE]


def sp_links(company: str) -> tuple:
    """(S&P's ratings site, a web search for the company's page on it). S&P's company pages are addressed by
    an internal number, not the name, so there is no direct link."""
    q = urllib.parse.quote_plus(f'"{company}" site:spglobal.com/ratings')
    return "https://www.spglobal.com/ratings/en", f"https://www.google.com/search?q={q}"


def apply_sp_lookup(r: dict) -> None:
    """Copy what was typed in the S&P boxes (Recovery section of Results) into the recovery inputs.
    Either the grade or the % is enough: a % alone gives its grade; a grade alone gives its % range."""
    v = ss.get("bundle_version", 0)
    pub, src = r.setdefault("published", {}), r.setdefault("source", {})
    if f"sp_grade_{v}" not in ss:                 # boxes not shown yet: keep the saved S&P inputs
        return
    rating, grade, p = ss.get(f"sp_rating_{v}"), ss.get(f"sp_grade_{v}"), ss.get(f"sp_pct_{v}")
    pub["issuer_rating"] = "n.a." if rating in (None, SP_NOT_RATED) else rating
    grade = None if grade in (None, SP_NO_GRADE) else grade
    if p is not None and grade is None:
        grade = sp_grade(float(p))[0]
        pub["filled_in"] = f"grade '{grade}' worked out from the {p:.0f}% you entered"
    elif grade is not None and p is None:
        pub["filled_in"] = f"S&P's '{grade}' grade covers {grade_range(grade)} recovery"
    else:
        pub.pop("filled_in", None)
    pub["unsecured_recovery_grade"] = grade or "n.a."
    pub["unsecured_recovery_pct"] = p
    if ss.get(f"sp_date_{v}"):
        src["date"] = ss[f"sp_date_{v}"]


def show_sp_inputs(company: str, r: dict) -> None:
    """The S&P boxes, each with a line saying what it does."""
    v = ss.bundle_version
    pub, src = r.get("published", {}), r.get("source", {})
    site, search = sp_links(company)
    st.markdown("**What S&P says** (optional: type it from S&P's site or report)")
    note("S&P's reports are behind a paywall, so the app cannot fetch them. Ratings are free to see after "
         "signing up on S&P's site. S&P usually gives recovery grades only to companies rated BB+ or lower, so "
         "an investment-grade company often has none.", small=True)
    st.markdown(f"[Open S&P Global Ratings]({site}) (search the company name there) · "
                f"[Find {md(company)}'s S&P page with a web search]({search})")
    # Each box starts from the saved S&P inputs once; after that the box keeps what you typed.
    grade, saved, rating = (pub.get("unsecured_recovery_grade"), pub.get("unsecured_recovery_pct"),
                            pub.get("issuer_rating"))
    date = src.get("date", "")
    ss.setdefault(f"sp_grade_{v}", grade if grade in SP_GRADES else SP_NO_GRADE)
    ss.setdefault(f"sp_pct_{v}", None if saved is None or grade not in SP_GRADES else int(saved))
    ss.setdefault(f"sp_rating_{v}", rating if rating in SP_RATINGS else SP_NOT_RATED)
    ss.setdefault(f"sp_date_{v}", "" if date == "not entered" else date)
    c1, c2 = st.columns(2)
    c1.selectbox("S&P recovery grade", SP_GRADES, key=f"sp_grade_{v}")
    c1.caption("S&P's recovery rating on our bond, from '1+' (all of it back) to '6' (0-10% back). If you only "
               "have the grade, the app shows the % range that grade stands for.")
    c2.number_input("S&P recovery %", min_value=0, max_value=100, step=5, value=None, key=f"sp_pct_{v}",
                    placeholder="e.g. 65")        # value=None: the box can be left empty
    c2.caption("The rounded % S&P expects us to get back. If you only have the %, the app works out the grade. "
               "Either box is enough.")
    c3, c4 = st.columns(2)
    c3.selectbox("S&P issuer rating", SP_RATINGS, key=f"sp_rating_{v}")
    c3.caption("The company's overall S&P rating. The recovery grade moves our bond's rating up or down from it "
               "(e.g. grade '2' = one notch up), so the cards below can show the bond's rating.")
    c4.text_input("Date of the S&P report", key=f"sp_date_{v}", placeholder="e.g. 2026-03-15")
    c4.caption("When S&P published it, so you can see how old it is. Debt may have changed since.")


def debt_inputs(base: dict, draw: str = "") -> tuple:
    """(capital structure, recovery inputs) with what was typed applied. draw="debt" draws the 10-Q debt boxes,
    draw="recovery" the S&P recovery assumptions; anything else only reads them."""
    c = copy.deepcopy(base["capital_structure"])
    r = copy.deepcopy(base["recovery"])
    apply_sp_lookup(r)
    quiet = _Quiet()
    ui = st if draw == "debt" else quiet
    ui.caption("From the latest 10-Q debt table. Amounts in $ millions, rates in %. Changes here re-run every "
               "result.")
    col1, col2 = ui.columns(2)
    as_of = col1.date_input("Balance sheet date", value=as_date(c.get("as_of")) or dt.date.today(),
                            key=f"asof_{ss.bundle_version}")
    cash = col2.number_input("Cash ($mm)", value=float(to_mm(c.get("cash")) or 0), key=f"cash_{ss.bundle_version}")
    c["as_of"], c["cash"] = as_of.isoformat(), from_mm(cash)

    ui.subheader("Debt instruments")
    yn = {True: "Yes", False: "No", None: "Unknown"}
    df = pd.DataFrame([{
        "id": i.get("id"), "name": i.get("name"), "principal_mm": to_mm(i.get("principal")),
        "commitment_mm": to_mm(i.get("commitment")), "maturity_date": as_date(i.get("maturity_date")),
        "rate_pct": to_pct(i.get("rate")), "rate_type": i.get("rate_type", "fixed"),
        "sofr_margin_pct": to_pct(i.get("sofr_margin")), "secured": yn[i.get("secured")],
        "basket": i.get("basket"), "is_revolver": i.get("is_revolver", False),
        "is_latest_secured_borrowing": i.get("is_latest_secured_borrowing", False),
        "note": i.get("note", ""), **src_cols(i.get("source"))} for i in c.get("instruments", [])],
        columns=["id", "name", "principal_mm", "commitment_mm", "maturity_date", "rate_pct", "rate_type",
                 "sofr_margin_pct", "secured", "basket", "is_revolver",
                 "is_latest_secured_borrowing", "note", "source_doc", "page", "section", "quote"])
    doc_keys = list(base["terms"].get("documents", {})) + ["10q"]
    rows = editor(df, "debt", {
        "id": st.column_config.TextColumn("Id"),
        "name": st.column_config.TextColumn("Instrument", required=True, width="medium"),
        "principal_mm": st.column_config.NumberColumn("Outstanding $mm", required=True),
        "commitment_mm": st.column_config.NumberColumn("Commitment $mm (revolver)"),
        "maturity_date": st.column_config.DateColumn("Matures"),
        "rate_pct": st.column_config.NumberColumn("Rate %", format="%.3f"),
        "rate_type": st.column_config.SelectboxColumn("Fixed / floating", options=["fixed", "floating"]),
        "sofr_margin_pct": st.column_config.NumberColumn("SOFR margin %", format="%.3f"),
        "secured": st.column_config.SelectboxColumn("Secured", options=["Yes", "No", "Unknown"]),
        "basket": st.column_config.SelectboxColumn("Uses basket", options=["credit_facilities"]),
        "is_revolver": st.column_config.CheckboxColumn("Revolver"),
        "is_latest_secured_borrowing": st.column_config.CheckboxColumn("Latest secured borrowing"),
        "note": st.column_config.TextColumn("Note"),
        **source_config(sorted(set(doc_keys)))} if ui is st else {}, ui)
    old = {i.get("id"): i for i in c.get("instruments", [])}
    back = {"Yes": True, "No": False, "Unknown": None}
    c["instruments"] = []
    for row in rows:
        if not row.get("name"):
            continue
        iid = row.get("id") or slug(row["name"])
        c["instruments"].append({
            **old.get(iid, {}),                       # keeps fields not shown here (e.g. springing terms)
            "id": iid, "name": row["name"], "principal": from_mm(row.get("principal_mm")) or 0,
            "commitment": from_mm(row.get("commitment_mm")) or 0, "maturity_date": iso(row.get("maturity_date")),
            "rate": from_pct(row.get("rate_pct")), "rate_type": row.get("rate_type") or "fixed",
            "sofr_margin": from_pct(row.get("sofr_margin_pct")), "secured": back.get(row.get("secured")),
            "basket": row.get("basket"), "is_revolver": bool(row.get("is_revolver")),
            "is_latest_secured_borrowing": bool(row.get("is_latest_secured_borrowing")),
            "note": row.get("note") or "", "source": src_from(row, "10q")})

    ui = st if draw == "recovery" else quiet
    a = r["assumptions"]
    v = ss.bundle_version
    c1, c2, c3 = ui.columns(3)
    a["ebitda_at_emergence"] = from_mm(c1.number_input("EBITDA at default ($mm)", value=float(to_mm(a.get("ebitda_at_emergence")) or 0), key=f"r1_{v}"))
    a["ebitda_multiple"] = c2.number_input("EBITDA multiple (x)", value=float(a.get("ebitda_multiple") or 5.0), step=0.25, key=f"r2_{v}")
    a["discrete_asset_value"] = from_mm(c3.number_input("Discrete asset value ($mm, after realization)", value=float(to_mm(a.get("discrete_asset_value")) or 0), key=f"r3_{v}"))
    a["admin_cost_pct"] = from_pct(c1.number_input("Admin costs (%)", value=float(to_pct(a.get("admin_cost_pct")) or 5), key=f"r4_{v}"))
    a["priority_claims"] = from_mm(c2.number_input("Priority claims ($mm)", value=float(to_mm(a.get("priority_claims")) or 0), key=f"r5_{v}"))
    a["revolver_draw_at_default"] = from_pct(c3.number_input("Revolver drawn at default (%)", value=float(to_pct(a.get("revolver_draw_at_default")) or 85), key=f"r6_{v}"))
    src = r.get("source", {})
    ui.caption(md(f"Source: {src.get('document', '')} ({src.get('date', '')}); criteria: {src.get('criteria', '')}. "
                  f"{src.get('url', '')}"))
    return c, r




# =================================================================== display

def colour_css(color: str) -> str:
    if color not in PALETTE:
        return ""
    bg, fg = PALETTE[color]
    return f"background-color:{bg};color:{fg}"


def C(text, color: str = "", hover: str = "", under: str = "") -> dict:
    """One table cell: shown text, colour name, an optional hover tip and an optional small line underneath."""
    return {"text": text, "color": color, "tip": hover, "under": under}


def _cell(v) -> dict:
    if v is None:
        return C("")
    if isinstance(v, dict):
        return v
    if hasattr(v, "display"):
        return C(v.display, v.color)
    if isinstance(v, tuple):
        return C(*v)
    return C(str(v))


def R(label: str, cells: list, formula: str = "", hover: str = "", cls: str = "") -> dict:
    """One table row: name, cells, a small formula line under the name, and a hover tip on the ▸ arrow."""
    return {"label": label, "cells": cells, "formula": formula, "hover": hover, "cls": cls}


# Every table drawn is also recorded here (with its section title and sheet) for the Excel download.
EXPORT = {"sheet": "Results", "title": "", "tables": [], "cards": [], "notes": {}, "charts": {}}
GRAPH_SLOTS = {}        # section title -> the empty space under its visible table, where its graph goes
HIDDEN = {"on": False}  # True while the other scenarios are drawn (hidden, only for the downloads)


def comment(lines) -> None:
    """Slide commentary for the section being drawn (sheet and title as recorded for the export): a list of
    bullets, or {"per_row": [...]} for one bullet beside each table row."""
    if lines:
        EXPORT["notes"][f"{EXPORT['sheet']} | {EXPORT['title'] or 'Results'}"] =             dict(lines) if isinstance(lines, dict) else list(lines)


def flush_cards() -> None:
    """Number cards drawn so far become one small table (label, value, note) in the export."""
    if EXPORT["cards"]:
        rows, EXPORT["cards"] = EXPORT["cards"], []
        record(["Value", "Note"], rows, "")


def record(columns: list, rows: list, first: str, **slide) -> None:
    """slide: how the table goes on a slide (slide=False leaves it off; slide_drop=[columns];
    formulas=True writes each row's formula under its name; rows_per_slide=n)."""
    EXPORT["tables"].append({
        "sheet": EXPORT["sheet"], "title": EXPORT["title"], "first": first, "columns": [str(c) for c in columns],
        "rows": [{"label": r["label"], "formula": r["formula"], "cls": r["cls"],
                  "cells": [{k: _cell(c)[k] for k in ("text", "color", "under")} for c in r["cells"]]}
                 for r in rows], **slide})


def table(columns: list, rows: list, first: str = "", col_cls: list = None, **slide) -> None:
    """Draw an HTML table. Hover tips work on row names (the ▸ arrow) and on cells."""
    flush_cards()
    record(columns, rows, first, **slide)
    col_cls = col_cls or [""] * len(columns)
    head = f"<th>{esc(first)}</th>" + "".join(f"<th class='{c}'>{esc(h)}</th>" for h, c in zip(columns, col_cls))
    body = []
    n = len(columns)
    for r in rows:
        name = f"<b>{esc(r['label'])}</b>" if "total" in r["cls"] else esc(r["label"])
        if r["hover"]:
            name += tip("<span class='arw'>▸</span>", r["hover"])
        if r["formula"]:
            name += f"<span class='fx'>{esc(r['formula'])}</span>"
        tds = [f"<td class='lab'>{name}</td>"]
        for j, raw in enumerate(r["cells"]):
            c = _cell(raw)
            inner = esc(c["text"])
            if c.get("under"):
                inner += f"<span class='fx'>{esc(c['under'])}</span>"
            if c["tip"]:
                inner = tip(inner, c["tip"], right=j >= n - 3)
            style = colour_css(c["color"])
            tds.append(f"<td class='{col_cls[j]}' style='{style}'>{inner}</td>")
        body.append(f"<tr class='{r['cls']}'>{''.join(tds)}</tr>")
    st.markdown(f"<table class='ct'><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>",
                unsafe_allow_html=True)
    if not HIDDEN["on"] and not first and EXPORT["title"] not in GRAPH_SLOTS:
        GRAPH_SLOTS[EXPORT["title"]] = st.container()


def card(label: str, value: str, sub: str = "", kind: str = "plain", explain: str = "") -> str:
    """One number card. `explain` shows on hovering the ⓘ next to the label."""
    EXPORT["cards"].append(R(label, [C(value), C(sub)]))
    lab = esc(label) + (tip("<span class='arw'>ⓘ</span>", explain) if explain else "")
    return (f"<div class='card {kind}'><div class='cl'>{lab}</div><div class='cv'>{esc(value)}</div>"
            f"<div class='cs'>{esc(sub)}</div></div>")


def cards(*items: str) -> None:
    flush_cards()
    st.markdown(f"<div class='cards'>{''.join(items)}</div>", unsafe_allow_html=True)


def section(title: str, explanations: list, estimate: bool = False, intro: str = "") -> None:
    """Section heading with a 'Sources' box in its top-right corner (only when there are sources)."""
    seen, srcs = set(), []
    for e in explanations:
        for s in (getattr(e, "sources", None) or []):
            t = s.to_text()
            if t not in seen:
                seen.add(t)
                srcs.append(s)
    flush_cards()
    EXPORT["title"] = title
    left, right = st.columns([6, 1], vertical_alignment="bottom")
    left.subheader(title + ("  :orange-badge[ESTIMATE]" if estimate else ""))
    if srcs:
        with right.popover("Sources", help="Document, PDF page, section and quote"):
            for s in srcs:
                page = f", p.{s.page}" if s.page else ""
                st.markdown(md(f"**{s.document}{page}** · {s.section}"))
                st.caption(md(f"“{s.quote}”"))
    if intro:
        note(intro)


def legend() -> None:
    chips = " ".join(f"<span class='chip' style='{colour_css(c)}'>{label}</span>"
                     for c, label in [("green", "OK"), ("yellow", "Close to the limit"),
                                      ("red", "Breaks the limit / in the red FCCR band"),
                                      ("Available", "Allowed (permission open)"), ("n.a.", "Cannot be computed")])
    st.markdown(f"<div style='margin:0 0 6px 0'>{chips}</div>", unsafe_allow_html=True)


def sub(a, b):
    return None if a is None or b is None else a - b


# ------------------------------------------------------ rate change controls

def shock_values(key: str) -> tuple:
    return float(ss.get(f"{key}_bp") or 0), ss.get(f"{key}_mode", FLOATING)


def shock_controls(key: str, what: str) -> None:
    """Rate-change inputs placed right under the table they change."""
    a, b, _ = st.columns([1.3, 2.2, 4])
    a.number_input("Rate change (bp)", value=0, step=25, key=f"{key}_bp",
                   help=f"Changes the {what} table just above. Positive = rates go up. 0 = no change.")
    b.radio("Apply it to", [FLOATING, ALL_DEBT], format_func=MODE_SHORT.get, key=f"{key}_mode", horizontal=True)


def shocked(p, bp: float, mode: str) -> tuple:
    """Period inputs with extra interest from a rate change."""
    if not bp:
        return p, 0.0
    debt = (p.floating_debt if mode == FLOATING else p.total_debt) or 0.0
    extra = debt * bp / 10000.0
    return replace(p, interest=None if p.interest is None else p.interest + extra), extra


def shock_caption(bp: float, mode: str) -> None:
    if bp:
        note(f"Showing results after a {bp:+.0f}bp rate change on {MODE_SHORT[mode].lower()} "
             "(full-year effect; EBITDA and capex unchanged).", small=True)


def with_before(text: str, before: str, bp: float) -> str:
    return text + (f" · before the rate change: {before}" if bp else "")


# --------------------------------------------- hover breakdowns of each number

def why_basis(s, k, choice) -> str:
    b = s.bases.get(k, CREDIT)
    return "" if b == choice else f" ({SHORT[choice]} does not exist for {k}, so {SHORT[b]} is used.)"


def fx_fccr(p, b) -> str:
    e = p.ebitda.get(b)
    return (f"{SHORT[b]} {money(e)} − capex {money(p.capex)} = {money(sub(e, p.capex))}, "
            f"÷ interest expense {money(p.interest)}")


def fx_ratio(fam, p, b, cash_cap=None) -> str:
    e = p.ebitda.get(b)
    if fam == "coverage":
        return f"{SHORT[b]} {money(e)} ÷ interest expense {money(p.interest)}"
    debt = p.secured_debt if fam == "secured_leverage" else p.total_debt
    name = "Secured debt" if fam == "secured_leverage" else "Total debt"
    if fam == "gross_leverage":
        return f"{name} {money(debt)} ÷ {SHORT[b]} {money(e)} (no cash taken off)"
    cash = calc.netted_cash(p, cash_cap)
    capped = f", capped at {money(cash_cap)}" if cash_cap is not None and (p.cash or 0) > cash_cap else ""
    return (f"({name} {money(debt)} − cash {money(cash)}{capped} = {money(sub(debt, cash))}) ÷ {SHORT[b]} "
            f"{money(e)}")


def fx_cushion(fam, p, b, limit, cash_cap=None) -> str:
    e = p.ebitda.get(b)
    if e is None:
        return ""
    if fam == "coverage":
        floor = None if p.interest is None else limit * p.interest
        how = f"{limit:.2f}x × interest {money(p.interest)}"
    else:
        debt = p.secured_debt if fam == "secured_leverage" else p.total_debt
        net = debt if fam == "gross_leverage" else sub(debt, calc.netted_cash(p, cash_cap))
        floor = None if net is None else net / limit
        how = f"net debt {money(net)} ÷ {limit:.2f}x"
    if floor is None:
        return ""
    if floor <= 0:
        return f"Net debt is below zero, so a fall in {SHORT[b]} alone cannot break this test."
    return f"{SHORT[b]} is {money(e)}. The test breaks if it falls to {money(floor)} ({how})."


# ------------------------------------------------------- scenario sections

def show_fccr(s, terms, p, choice) -> None:
    ks = s.periods
    bond_cov = calc.bond_coverage_covenant(terms)
    limit = f"{bond_cov.limit:.2f}x" if bond_cov else "its limit"
    section("FCCR (fixed charge coverage)", [s.fccr[k]["indenture"].explanation for k in ks],
            intro=f"How many times earnings cover the interest bill. Your FCCR takes capex out first. "
                  f"The indenture's version is the bond's ratio debt test: below {limit} {terms.company} cannot "
                  "borrow more under it, but it is not a default.")
    key = f"{p}_fccr"
    bp, mode = shock_values(key)
    credit_cells, ind_cells, extra_cells = [], [], []
    for k in ks:
        b = s.bases[k]
        q, extra = shocked(s.pdata[k], bp, mode)
        c_new = calc.credit_fccr(q, s.kind, basis=b) if bp else s.fccr[k]["credit"]
        i_new = calc.indenture_fccr(q, terms, b) if bp else s.fccr[k]["indenture"]
        credit_cells.append(C(c_new.display, c_new.color, with_before(fx_fccr(q, b), s.fccr[k]["credit"].display, bp)
                              + why_basis(s, k, choice)))
        ind_cells.append(C(i_new.display, i_new.color,
                           with_before(f"{SHORT[b]} {money(q.ebitda.get(b))} ÷ fixed charges (interest) "
                                       f"{money(q.interest)}", s.fccr[k]["indenture"].display, bp)
                           + why_basis(s, k, choice)))
        extra_cells.append(C(money(extra, 1), "", f"Debt affected {money(extra * 10000 / bp if bp else 0)} × {bp:+.0f}bp"))
    rows = []
    if bp:
        rows.append(R("Extra interest from the rate change", extra_cells, cls="dim"))
    rows += [
        R("Your FCCR", credit_cells, f"(EBITDA − capex) ÷ interest expense · using {SHORT[choice]}",
          f"({SHORT[choice]} − capex) ÷ interest expense. Capex is taken out because it is cash the business "
          "must spend to keep running, so it is not available to pay interest."),
        R("Indenture FCCR", ind_cells, f"EBITDA ÷ fixed charges · using {SHORT[choice]}",
          f"{SHORT[choice]} ÷ fixed charges (interest expense). This is the bond's own test for borrowing more."),
    ]
    table(ks, rows)
    comment(cm.fccr(s, result, terms, bond_cov))
    shock_caption(bp, mode)
    shock_controls(key, "FCCR")


def rule_text(c) -> str:
    op = "at or above" if c.direction == "min" else ("below" if c.strict else "at or below")
    if c.kind == "maintenance":
        when = (f"Checked {c.frequency}" if c.frequency else "Checked regularly") + \
               ". Failing it is a default under those loans."
    elif c.kind == "incurrence":
        when = "Only checked when the company wants to borrow more. Failing it blocks new debt; it is not a default."
    elif c.kind == "springing":
        when = "Only checked when the revolver is drawn above a set level."
    else:
        when = ""
    return f"Must stay {op} {c.limit:.2f}x. {when}"


def show_covenant_tests(s, terms, p, choice) -> None:
    ks = s.periods
    tests0 = s.covenant_tests[ks[0]] if ks else []
    exps = [m.explanation for k in ks for t in s.covenant_tests[k] for m in t.results.values()]
    section("Covenant tests", exps)
    if not tests0:
        note("No covenant tests were entered.")
        return
    for i, t in enumerate(tests0):
        c, fam = t.covenant, t.family
        key = f"{p}_cov_{fam}"
        bp, mode = shock_values(key) if fam == "coverage" else (0.0, FLOATING)
        st.markdown(f"<div class='covh'><b>{esc(c.name)}</b> · {esc(terms.from_documents(c))}"
                    f"<span class='fx'>{esc(FORMULA[fam].format(e='EBITDA'))}</span></div>",
                    unsafe_allow_html=True)
        note(rule_text(c) + (" " + t.side_note if t.side_note else ""), small=True)
        EXPORT["title"] = f"Covenant test: {c.name} ({terms.from_documents(c)})"
        ratio_cells, cush_cells = [], []
        for k in ks:
            b = s.bases[k]
            old = s.covenant_tests[k][i]
            q, _ = shocked(s.pdata[k], bp, mode)
            new = next((x for x in calc.covenant_tests(q, terms, [b]) if x.family == fam), None) if bp else old
            m, m_old = new.results.get(b), old.results.get(b)
            if m is None:
                ratio_cells.append(C("n.a.", flags.NA))
                cush_cells.append(C("n.a.", flags.NA))
                continue
            ratio_cells.append(C(m.display, m.color, with_before(fx_ratio(fam, q, b, c.cash_cap), m_old.display, bp)
                                 + why_basis(s, k, choice)))
            cu = new.cushions.get(b)
            cush_cells.append(C(cu.display, cu.color, fx_cushion(fam, q, b, c.limit, c.cash_cap)))
        rows = [R(c.name, ratio_cells, f"using {SHORT[choice]}", FORMULA[fam].format(e=SHORT[choice])),
                R("EBITDA cushion", cush_cells, "How far EBITDA can fall before the test fails",
                  "1 − limit × interest expense ÷ EBITDA" if fam == "coverage" else
                  "1 − ratio ÷ limit. Debt, cash and interest are held where they are; only EBITDA falls.")]
        table(ks, rows)
        comment(cm.covenant_test(s, result, i))
        if fam == "coverage":
            shock_caption(bp, mode)
            shock_controls(key, "interest coverage")


def show_permissions(s, terms, p, choice) -> None:
    ks = s.periods
    perms0 = [m for m in (s.permissions[ks[0]] if ks else []) if m.display != "Not in force"]
    if not perms0:
        return
    by_name = {c.name: c for c in terms.covenants}
    section(f"What the bond lets {terms.company} do (permissions)",
            [m.explanation for m in perms0],
            intro=f"These tests can never cause a default. They decide whether {terms.company} is allowed to do "
                  "things that can hurt bondholders, such as adding secured debt that gets repaid before us, or "
                  "paying cash out to shareholders. 'Allowed' is the riskier result for us; 'Not allowed' means "
                  "the bond is holding the company back.")
    rows = []
    for m in perms0:
        c = by_name.get(m.label)
        if c is None:
            continue
        op = "below" if c.strict else "at or below"
        cells = []
        for k in ks:
            mk = next((x for x in s.permissions[k] if x.label == m.label), None)
            if mk is None or mk.value is None:
                cells.append(C("n.a.", flags.NA))
                continue
            ok = mk.color == flags.AVAILABLE
            cells.append(C(times(mk.value), mk.color,
                           fx_ratio(c.family, s.pdata[k], s.bases[k], c.cash_cap) + f"; allowed while {op} {c.limit:.2f}x"
                           + why_basis(s, k, choice), under="Allowed" if ok else "Not allowed"))
        rows.append(R(m.label, cells, cm.permission_note(c), FORMULA[c.family].format(e=SHORT[choice])))
    table(ks, rows, formulas=True)
    comment(cm.permissions(s, terms))
    for c in [c for c in terms.covenants if not c.active]:
        note(f"Not in force yet: {c.name[0].lower() + c.name[1:]} ({terms.from_documents(c)}). {c.inactive_reason}",
             small=True)


def capacity_hovers(q, b, terms, cap_, rate) -> dict:
    """Plain-English working for each debt capacity row, for one year."""
    e = q.ebitda.get(b)
    out = {}
    cov = calc.bond_coverage_covenant(terms)
    if e is None or q.interest is None or cov is None or not rate:
        return out
    allowed = e / cov.limit
    room = max(0.0, allowed - q.interest)
    out["ratio"] = (f"{SHORT[b]} {money(e)} ÷ {cov.limit:.2f}x = {money(allowed)} of interest the bond allows. "
                    f"Less today's interest {money(q.interest)} = {money(room)} of spare interest. At "
                    f"{pct(rate, 2)} a year, that pays for {money(room / rate)} of new debt.")
    cf, gen, gl = terms.baskets.get("credit_facilities"), terms.baskets.get("general_debt"), \
        terms.baskets.get("general_liens")
    if cf:
        used = calc.credit_facilities_used(cap_)
        out["cf"] = (f"Basket = {cf.formula_text} = {money(cf.size(e))}. Already used by the bank loans "
                     f"(revolver at full commitment + term loans): {money(used)}. Left: {money(max(0, cf.size(e) - used))}.")
    if gen:
        used = terms.basket_usage.get("general_debt", {}).get("used", 0) or 0
        out["gen"] = (f"Basket = {gen.formula_text} = {money(gen.size(e))}. Used: {money(used)}. "
                      f"Left: {money(max(0, gen.size(e) - used))}.")
    liens = next((c for c in terms.covenants if c.family == "secured_leverage" and c.is_our_bond), None)
    net_sec = (q.secured_debt or 0) - (q.cash or 0)
    if liens:
        basket_room = (max(0, cf.size(e) - calc.credit_facilities_used(cap_)) if cf else 0) + (gl.size(e) if gl else 0)
        ratio_room = max(0.0, liens.limit * e - net_sec)
        out["sec"] = (f"Two ways to add secured debt: basket room {money(basket_room)} (bank-loan basket left + "
                      f"general lien basket), or the liens test: {liens.limit:.2f}x × {money(e)} − net secured debt "
                      f"{money(net_sec)} = {money(ratio_room)}. The larger counts, capped at the total.")
    bank = next((c for c in terms.covenants if c.family == "secured_leverage" and c.kind == "maintenance"
                 and c.active), None)
    if bank:
        out["bank"] = (f"{bank.limit:.2f}x × {money(e)} = {money(bank.limit * e)} of net secured debt allowed by the "
                       f"banks, less {money(net_sec)} today = {money(max(0, bank.limit * e - net_sec))}.")
    return out


def show_capacity(s, terms, p, result, choice) -> None:
    ks = s.periods
    key = f"{p}_cap"
    bp, mode = shock_values(key)
    section("New debt capacity", [s.capacity[k].explanation for k in ks], estimate=True,
            intro=f"How much more debt {terms.company} could borrow without breaking the bond's rules. It adds up "
                  "three separate allowances: (1) ratio debt, which the FCCR test allows; (2) what is left of the "
                  "bank-loan basket; (3) what is left of the general debt basket. The more it can borrow, the "
                  "more lenders can end up ahead of us or beside us. Hover over a number to see how it is worked out.")
    caps, hov = {}, {}
    for k in ks:
        q, _ = shocked(s.pdata[k], bp, mode)
        caps[k] = calc.debt_capacity(q, terms, cap, s.bases[k], result.capacity_rate,
                                     result.capacity_rate_text) if bp else s.capacity[k]
        hov[k] = capacity_hovers(q, s.bases[k], terms, cap, result.capacity_rate)
    bond_cov = calc.bond_coverage_covenant(terms)
    lim = f"{bond_cov.limit:.2f}x" if bond_cov else "the limit"

    def cells(attr, hk=None):
        out = []
        for k in ks:
            v, before = getattr(caps[k], attr), getattr(s.capacity[k], attr)
            out.append(C(money(v), "", with_before(hov[k].get(hk, "") if hk else "", money(before), bp)))
        return out

    total_cells = [C(caps[k].display, "", with_before(
        f"{money(caps[k].ratio_debt)} + {money(caps[k].credit_facilities_left)} + "
        f"{money(caps[k].general_basket_left)}", s.capacity[k].display, bp)) for k in ks]
    rows = [
        R("(1) Ratio debt (FCCR test)", cells("ratio_debt", "ratio"),
          "Spare interest the FCCR test allows ÷ rate on new debt",
          f"The bond lets {terms.company} borrow as long as EBITDA ÷ interest stays at or above {lim}. So the most "
          f"interest it can carry is EBITDA ÷ {lim}. Take away the interest it already pays and you get the spare "
          f"interest. Dividing that by the rate on new debt ({pct(result.capacity_rate, 2)}) turns it into dollars "
          f"of debt. {result.capacity_rate_text}"),
        R("(2) Bank-loan basket left", cells("credit_facilities_left", "cf"),
          "Credit facilities basket minus what the bank loans already use",
          "A fixed allowance for bank loans that does not depend on the ratio. The revolver counts at its full "
          "commitment even if undrawn."),
        R("(3) General debt basket left", cells("general_basket_left", "gen"), "General basket minus what is used",
          "A catch-all allowance for any kind of debt, on top of the ratio and the bank-loan basket."),
        R("Total new debt capacity", total_cells, "(1) + (2) + (3)",
          "All three allowances added up. It is an upper bound: basket debt would also add interest and shrink "
          "the ratio room.", cls="total"),
        R("of which can be secured (liens test)", cells("secured", "sec"), "Part that could rank ahead of us",
          "Secured debt is repaid before us in a default. The bond limits it with the liens test and the lien "
          "baskets.", cls="indent"),
        R("secured room the banks allow", cells("bank_secured_room", "bank"),
          "The bank secured leverage test usually binds first",
          "The bank loans cap secured net leverage too. Their limit is tighter, so in practice it decides how much "
          "secured debt can really be added.", cls="indent"),
    ]
    table(ks, rows)
    comment(cm.capacity(s, terms))
    shock_caption(bp, mode)
    shock_controls(key, "new debt capacity")


def show_liquidity(s, terms, p) -> None:
    section("Liquidity vs. maturities", [ly.explanation for ly in s.liquidity],
            intro="Can the company repay the debt coming due each year from cash and its revolver? "
                  "Below 1.00x it would need new borrowing to pay it off. The revolver is assumed to be "
                  "extended when it matures.")
    yrs = [str(ly.year) for ly in s.liquidity]
    by_name = {i.name: i for i in cap.instruments}
    due_tip = lambda ly: "; ".join(f"{n} {money(by_name[n].principal) if n in by_name else ''}" for n in ly.instruments)
    rows = [
        R("Liquidity going into the year",
          [C(money(ly.liquidity), "", f"Cash {money(ly.cash)} + undrawn revolver {money(ly.undrawn_revolver)}")
           for ly in s.liquidity], "Cash + undrawn revolver",
          "Cash at the end of the year before, plus what is still available on the revolver."),
        R("Debt maturing", [C(money(ly.maturing), "", due_tip(ly)) if ly.maturing else "nothing due"
                            for ly in s.liquidity]),
        R("Liquidity ÷ maturities",
          [C(times(ly.coverage), ly.color, f"{money(ly.liquidity)} ÷ {money(ly.maturing)}")
           if ly.coverage is not None else C("nothing due", flags.NA) for ly in s.liquidity],
          "(Cash + undrawn revolver) ÷ debt maturing that year",
          "(Cash + undrawn revolver) ÷ debt maturing that year. Below 1.00x the company must refinance."),
        R("What matures", [C(", ".join(ly.instruments) if ly.maturing else "—") for ly in s.liquidity],
          cls="dim wrap"),
    ]
    table(yrs, rows)
    comment(cm.liquidity(s, terms))


def show_payout(s, terms) -> None:
    rp = next((c for c in terms.covenants if c.kind == "permission" and c.family == "total_leverage"), None)
    section("Dividends and buybacks", [s.payout_note] + ([rp] if rp else []),
            intro="Can the company afford what it pays shareholders, and does the bond let it? Money paid to "
                  "shareholders is money that is no longer there to pay us. Years ending in A are actuals.")
    rows = s.payout_rows
    if not rows:
        note("No years with cash flow data in the model.")
        return
    ks = [y.period for y in rows]
    past = lambda y: y.period.endswith("A")
    lim = f"{rp.limit:.2f}x" if rp else "the limit"
    gen_rp = terms.baskets.get("general_rp")
    bb_src = lambda y: ("Past years: the model's equity roll-forward (share repurchases retired)." if past(y)
                        else "From the model's cash flow statement.")
    dv_src = lambda y: (f"No dividend is paid ({terms.company} pays no dividend per the 10-Q)."
                        if y.dividends == 0 and past(y) else "From the model's cash flow statement.")
    table(ks, [
        R("Share buybacks", [C(money(y.buybacks), "", bb_src(y)) for y in rows]),
        R("Dividends", [C(money(y.dividends), "", dv_src(y)) for y in rows]),
        R("Total paid to shareholders", [C(money(y.total), "", f"Buybacks {money(y.buybacks)} + dividends "
                                                              f"{money(y.dividends)}") for y in rows], cls="total"),
        R("Free cash flow", [money(y.free_cash_flow) for y in rows],
          hover="Cash left after running the business and capex, before repaying debt (the model's Output tab)."),
        R("Left after payouts", [C(money(y.left_after), flags.RED if (y.left_after or 0) < 0 else flags.GREEN,
                                   f"Free cash flow {money(y.free_cash_flow)} − payouts {money(y.total)}")
                                 for y in rows], "Free cash flow − payouts",
          "Negative means the payouts need cash on hand or new borrowing."),
        R("Total net leverage: unlimited payouts allowed?",
          [C(times(y.total_net_leverage), y.rp_status if y.rp_status in PALETTE else flags.NA,
             f"Total net leverage {times(y.total_net_leverage)}; unlimited payouts are allowed while it is at or "
             f"below {lim}.", under="Allowed" if y.rp_status == flags.AVAILABLE else
             ("Not allowed" if y.rp_status == flags.NOT_AVAILABLE else "n.a."))
           for y in rows], f"(Total debt − cash) ÷ EBITDA; unlimited while ≤ {lim}",
          "Below the limit the bond places no cap on dividends and buybacks. Above it, payouts must fit the "
          "baskets" + (f" (general basket {gen_rp.formula_text})" if gen_rp else "") + "."),
    ])
    comment(cm.payout(s, terms))
    note(s.payout_note.inputs["Summary"], small=True)

    if all(y.cash_generated is None for y in rows):
        return
    st.markdown("**Where the cash goes**")
    share = lambda v, y: (f"{v / y.cash_generated * 100:.0f}% of cash" if v is not None and y.cash_generated
                          and y.cash_generated > 0 else "")
    moved = lambda what, a, b: (f"{what} {money(a)} → {money(b)}" if a is not None and b is not None else "")
    gen_hover = lambda y: (
        "Past years: the Output tab's free cash flow (the model has no past cash flow statement)." if past(y) else
        "Cash from operations + cash from investing (capex), from the model's cash flow statement."
        + (f" The Output tab's free cash flow ({money(y.free_cash_flow)}) is lower mainly because it takes off "
           f"stock-based comp ({money(y.stock_comp)}), which is not a cash cost." if y.stock_comp else ""))
    debt_hover = lambda y: ("Past years: the change in total debt on the balance sheet. Negative means it "
                            "borrowed more." if past(y) else
                            "Term debt and revolver repaid, net of new borrowing (the model's financing section).")
    cash_hover = lambda y: ("Change in the cash balance." if past(y) else
                            "Net change in cash. Negative means cash on hand was used.")
    uses = [
        R("Cash generated", [C(money(y.cash_generated), "", gen_hover(y)) for y in rows],
          "Cash from operations + investing", "The cash the business produces after capex, before any "
          "financing. The rows below are what it is spent on, so they add up to this one.", cls="total"),
        R("Paid down debt", [C(money(y.debt_repaid), flags.RED if (y.debt_repaid or 0) < 0 else "",
                               debt_hover(y) + (f" {share(y.debt_repaid, y)}." if share(y.debt_repaid, y) else ""),
                               under=moved("Debt", y.debt_start, y.debt_end)) for y in rows],
          "Change in total debt (negative = new borrowing)", "Money used to repay debt. This lowers leverage and "
          "helps bondholders. Underneath: total debt at the start and end of the year."),
        R("Paid to shareholders", [C(money(y.total), "", f"Buybacks {money(y.buybacks)} + dividends "
                                     f"{money(y.dividends)}", under=share(y.total, y)) for y in rows],
          "Buybacks + dividends", "Money that leaves the company for shareholders."),
        R("Added to cash", [C(money(y.added_to_cash), flags.RED if (y.added_to_cash or 0) < 0 else "",
                              cash_hover(y) + (f" {share(y.added_to_cash, y)}." if share(y.added_to_cash, y) else ""),
                              under=moved("Cash", y.cash_start, y.cash_end)) for y in rows],
          "Change in cash", "Kept on the balance sheet. Negative means the year spent more than it made. "
          "Underneath: cash at the start and end of the year."),
    ]
    if any(y.other_uses for y in rows):
        uses.append(R("Other", [C(money(y.other_uses), "", "Past years: acquisitions, spin-offs and other flows "
                                  "the model does not split out, so the rows add up." if past(y) else
                                  "Other financing flows, so the rows add up.") for y in rows],
                      "Whatever is left so the rows add up", cls="dim"))
    table(ks, uses, slide=False)
    proj = [y for y in rows if not past(y)]
    debt_total = sum(y.debt_repaid or 0 for y in proj)
    pay_total = sum(y.total or 0 for y in proj)
    gen_total = sum(y.cash_generated or 0 for y in proj)
    if proj and gen_total > 0:
        note(f"Over {proj[0].period}–{proj[-1].period}: {money(gen_total)} of cash generated; {money(debt_total)} "
             f"({debt_total / gen_total * 100:.0f}%) goes to paying down debt and {money(pay_total)} "
             f"({pay_total / gen_total * 100:.0f}%) to shareholders"
             + ("; the rest came out of cash on hand." if debt_total + pay_total > gen_total else
                f"; {money(gen_total - debt_total - pay_total)} is kept as cash."), small=True)


GRAPH_COLOURS = ["#3c6fb4", "#b4503c", "#2e8b57", "#8a5cb8", "#d08a1e", "#555b66", "#1a9aa0", "#c2477e"]


def show_graph(recorded: list) -> None:
    """A 'Show as a graph' switch under a year-by-year table: every line of every scenario, and a list to pick
    which lines to keep. The lines kept also go on that section's slide."""
    by_title = {}
    for t in recorded:
        by_title.setdefault(t["title"], []).append(t)
    for title, tabs in by_title.items():
        cats = tabs[0]["columns"]
        lines = []
        for t in tabs:
            tag = re.sub(r"\s+case$", "", t["sheet"], flags=re.I).lower()
            for name, vals in deck.line_series(t):
                if len(vals) == len(cats):
                    lines.append((f"{name} ({tag})" if len(tabs) > 1 else name, t["sheet"], vals))
        if not lines or len(cats) < 3:
            continue
        k = slug(title)[:60]
        with GRAPH_SLOTS.get(title) or st.container():
            _graph(title, k, cats, lines)


def _graph(title: str, k: str, cats: list, lines: list) -> None:
    if not st.toggle("Show as a graph", key=f"graph_{k}",
                     help="Draws the table's lines for every scenario. Pick the lines to keep below. The "
                          "lines kept also go on this section's slide."):
        return
    names = [n for n, _, _ in lines]
    first = re.sub(r" \([^)]*\)$", "", names[0])
    default = [n for n in names if re.sub(r" \([^)]*\)$", "", n) == first]
    keep = st.multiselect("Lines to show", names, default=default, key=f"graph_lines_{k}",
                          help="Untick a line to remove it from the graph (and from the slide).")
    chosen = [x for x in lines if x[0] in keep]
    if not chosen:
        note("Pick at least one line to draw.", small=True)
        return
    EXPORT["charts"][title] = {"categories": list(cats), "series": [(n, v) for n, _, v in chosen]}
    df = pd.DataFrame([{"Line": n, "Scenario": scn, "Year": c, "Value": v}
                       for n, scn, vals in chosen for c, v in zip(cats, vals) if v is not None])
    x = alt.X("Year:N", sort=list(cats), title=None, axis=alt.Axis(labelAngle=0))
    y = alt.Y("Value:Q", title=None, scale=alt.Scale(zero=False))
    colour = alt.Color("Line:N", scale=alt.Scale(domain=[n for n, _, _ in chosen],
                                                 range=GRAPH_COLOURS[:len(chosen)] or GRAPH_COLOURS),
                       legend=alt.Legend(orient="top", title=None, labelLimit=320))
    base = alt.Chart(df).encode(x=x, y=y, color=colour, tooltip=["Line", "Year", "Value"])
    dash = alt.StrokeDash("Scenario:N", legend=None)
    chart = (base.mark_line(strokeWidth=2).encode(strokeDash=dash) +
             base.mark_point(filled=True, size=55)).properties(height=300, title=_short(title))
    st.altair_chart(chart, width="stretch")


def _short(title: str) -> str:
    return re.sub(r"\s*\((from |permissions)[^)]*\)\s*$", "", title).strip()


def pick_scenario(key: str, result) -> tuple:
    """A small Base / Downside switch above one table (one option per uploaded model). (index, scenario)."""
    names = [s.name for s in result.scenarios]
    if len(names) < 2:
        return 0, result.scenarios[0]
    _, right = st.columns([3, 2])
    pick = right.radio(f"Scenario for this table ({key})", names, key=f"scn_{key}", horizontal=True,
                       label_visibility="collapsed",
                       help="Each table has its own switch, so tables can show different scenarios side by side.")
    ix = names.index(pick)
    return ix, result.scenarios[ix]


def show_scenario_tables(terms, choice: str, result, after: dict = None) -> None:
    """The tables that depend on the team's models, each with its own scenario switch."""
    tables_ = [("fccr", lambda s, p: show_fccr(s, terms, p, choice)),
               ("covenant tests", lambda s, p: show_covenant_tests(s, terms, p, choice)),
               ("permissions", lambda s, p: show_permissions(s, terms, p, choice)),
               ("capacity", lambda s, p: show_capacity(s, terms, p, result, choice)),
               ("liquidity", lambda s, p: show_liquidity(s, terms, p)),
               ("payout", lambda s, p: show_payout(s, terms))]
    for key, draw in tables_:
        ix, s = pick_scenario(key, result)
        EXPORT["sheet"] = s.name
        start = len(EXPORT["tables"])
        draw(s, f"s{ix}")
        if len(result.scenarios) > 1:        # the other scenarios, hidden, only for the Excel download
            with st.container(key=f"exp_hidden_{key.replace(' ', '_')}"):
                HIDDEN["on"] = True
                for j, other in enumerate(result.scenarios):
                    if j != ix:
                        EXPORT["sheet"] = other.name
                        draw(other, f"s{j}")
                HIDDEN["on"] = False
        flush_cards()
        show_graph([t for t in EXPORT["tables"][start:] if t.get("first", "") == "" and
                    t.get("columns") != ["Value", "Note"]])
        if after and key in after:
            after[key]()
    EXPORT["sheet"] = "Company-wide"


# ----------------------------------------------------------- top of screen

def build_alerts(result, terms, cap) -> tuple:
    """Three lists: errors (the app may be wrong), model issues (the team's spreadsheet), and issues that
    affect this app's results (breaches, odd years, assumptions that drive the projections)."""
    errors, model_issues, app_issues = list(model_errors), [], []
    by_text = {}          # the same item in several scenarios is shown once, naming each scenario

    def add(lst, name, text):
        if text not in by_text:
            by_text[text] = []
            lst.append(text)
        if name and name not in by_text[text]:
            by_text[text].append(name)

    for s, (fname, data) in zip(result.scenarios, model_files):
        m = s.model
        for w in s.warnings:
            add(errors if w.startswith(("Optional row", "No '")) else app_issues, s.name, w.replace("WARNING: ", ""))
        out = m.output_rows.get("FCCR", {})
        off = [k for k in s.periods if isinstance(out.get(k), (int, float)) and s.fccr[k]["credit_team"].value
               is not None and abs(out[k] - s.fccr[k]["credit_team"].value) > 0.01]
        if off:
            add(errors, s.name, "The app's FCCR does not match the model's Output tab in "
                                + ", ".join(off) + ". Check the model's labels.")
        bad = [k for k, v in m.lines.get("balance_check", {}).items() if v and abs(v) > 1]
        if bad:
            add(errors, s.name, "The model's balance sheet does not balance in " + ", ".join(sorted(bad)) + ".")
        for k in s.periods:
            q = s.pdata[k]
            e = q.ebitda.get(CREDIT)
            if e is not None and e <= 0:
                add(app_issues, s.name, f"Your Adj. EBITDA is zero or negative in {k}.")
            if e and q.capex and q.capex > e:
                add(app_issues, s.name, f"{k}: capex ({money(q.capex)}) exceeds your Adj. EBITDA ({money(e)}), "
                                        f"so your FCCR is {s.fccr[k]['credit_team'].display}.")
        breaks = {}
        for k in s.periods:
            b = s.bases[k]
            for t in s.covenant_tests[k]:
                r = t.results.get(b)
                if r and r.color == flags.RED:
                    breaks.setdefault(t.covenant.name, []).append(k)
        for name, years in breaks.items():
            add(app_issues, s.name, f"{name} breaks its limit in {', '.join(years)}.")
        for ly in s.liquidity:
            if ly.coverage is not None and ly.coverage < 1:
                add(app_issues, s.name, f"{ly.year}: cash + revolver ({money(ly.liquidity)}) don't cover the "
                                        f"{money(ly.maturing)} maturing ({times(ly.coverage)}).")
            for n in ly.notes:
                if n.startswith("FLAG: ") and "WOULD spring" in n:
                    add(app_issues, s.name, n[6:])
        try:
            findings = model_checks.review_model(open_workbook(fname, data), m, cap)
        except Exception as e:  # the review must never stop the results
            findings = [model_checks.Finding(model_checks.MODEL, f"The model review could not run ({e}).")]
        for f in findings:
            add(model_issues if f.kind == model_checks.MODEL else app_issues, s.name, f.text)
    for n in result.data_notes:          # "<scenario> model: <text>" -> one line naming each scenario
        name, _, text = n.partition(" model: ")
        add(model_issues, name if text else None, text or n)
    every = {s.name for s in result.scenarios}

    def label(t):                     # name the scenario only when the item is not in all of them
        names = by_text.get(t) or []
        if not names or set(names) == every:
            return t
        return " and ".join(names) + ": " + t
    return [label(t) for t in errors], [label(t) for t in model_issues], [label(t) for t in app_issues]


def show_alerts(slot, errors, model_issues, app_issues) -> None:
    def box(cls, title, items):
        if not items:
            return ""
        return (f"<div class='alerts'><div class='{cls}'><h4>{title}</h4>"
                f"<ul>{''.join(f'<li>{esc(t)}</li>' for t in items)}</ul></div></div>")
    top = box("e", "Errors: the app may not be reading the model correctly", errors)
    row = box("i", "Model issues", model_issues) + box("w", "Anomalies in the results", app_issues)
    body = top + (f"<div class='alertrow'>{row}</div>" if row else "")
    if body:
        slot.markdown(gloss(body), unsafe_allow_html=True)


def show_ebitda(result) -> None:
    first = result.scenarios[0]
    hist = [k for k in first.periods if first.ebitda[k].suggested is not None]
    section("EBITDA: issuer vs. yours", [first.ebitda[k].explanation for k in hist])
    comment(cm.ebitda(result))
    if hist:
        ltm = hist[-1]
        c = first.ebitda[ltm]
        diff = c.difference_suggested_vs_credit
        diff_txt = "same as yours" if not diff else f"{'+' if diff > 0 else ''}{money(diff)} vs. yours"
        st.markdown(
            "<div class='cards'>"
            + card(f"Reported EBITDA ({ltm})", money(c.reported), "Before any add-backs", "rep")
            + f"<div class='grp'><div class='gl'>Adjusted EBITDA ({esc(ltm)})</div><div class='row'>"
            + card("Issuer Adj. EBITDA", money(c.issuer), "The company's own number", "plain",
                   "The company adds back every cost it calls one-off.")
            + card("Your Adj. EBITDA", money(c.credit), "Your model", "main",
                   "Your model accepts only part of some add-backs (the 'Your %' column below).")
            + card("Suggested Adj. EBITDA", money(c.suggested), diff_txt, "plain",
                   "The engine's view, using the rules in the 'Why' column below.")
            + "</div></div></div>", unsafe_allow_html=True)
        note(f"Add-backs for {ltm}: how much of each one your model accepts, and what the app suggests.", small=True)
        items = [i for i in c.items if i.amount]
        table(["Amount", "Your %", "Your value", "Suggested %", "Suggested value", "Difference", "Why"],
              [R(i.name, [money(i.amount, 1), pct(i.team_pct, 0),
                          C(money(i.team_value, 1), "", f"{money(i.amount, 1)} × {pct(i.team_pct, 0)}"),
                          pct(i.suggested_pct, 0),
                          C(money(i.suggested_value, 1), "", f"{money(i.amount, 1)} × {pct(i.suggested_pct, 0)}"),
                          C(money(i.difference, 1), "", "Suggested value − your value"), i.reason]) for i in items],
              first="Add-back", col_cls=["", "pc", "st", "pc", "st", "df", "why"], slide_drop=["Why"])
        by_year = []
        for b in (REPORTED, ISSUER, CREDIT, SUGGESTED):
            cells = []
            for k in hist:
                v, rep = getattr(first.ebitda[k], b), first.ebitda[k].reported
                cells.append(C(money(v), "", "" if b == REPORTED or v is None or rep is None else
                               f"Reported {money(rep)} + add-backs {money(v - rep)}"))
            by_year.append(R(SHORT[b], cells, cls="dim" if b == REPORTED else ""))
        table(hist, by_year, first="By year", slide=False)
    st.radio("EBITDA to use for every ratio below", [CREDIT, SUGGESTED, ISSUER, REPORTED], format_func=SHORT.get,
             key="ebitda_choice", horizontal=True)
    note("Changes every ratio, test and capacity number below. Issuer and Suggested Adj. EBITDA only exist for past "
         "years and LTM, so projected years stay on your Adj. EBITDA. Reported EBITDA changes every year.",
         small=True)


# ------------------------------------------------------------ company-wide

ZONE_COLOUR = {zs.SAFE: flags.GREEN, zs.GREY: "grey", zs.DISTRESS: flags.RED}


def show_zscore(result, sp) -> None:
    formula = ss.get("z_formula", zs.Z_DOUBLE_PRIME)
    first = result.scenarios[0]
    section("Altman Z-score", [z.explanation for z in first.zscores[formula].values() if z.explanation],
            intro="A score of financial health built from the balance sheet and earnings. Higher is safer. Each "
                  "score gets two separate readings: a zone (Altman's cut-offs: safe, grey or distress) for the "
                  "colour, and the S&P rating whose 2022 median score is closest, written underneath. Use the "
                  "Z″-score for most companies; the original Z-score is only for public manufacturers.")
    st.radio("Formula", [zs.Z_DOUBLE_PRIME, zs.Z_ORIGINAL], format_func=zs.FORMULA_LABELS.get, key="z_formula",
             horizontal=True)
    safe, distress = zs.ZONES[formula]
    ks = first.periods
    rows = []
    for s in result.scenarios:
        cells = []
        for k in ks:
            z = s.zscores[formula][k]
            if z.value is None:
                cells.append(C("n.a.", flags.NA, "Missing in the model: " + ", ".join(z.missing)))
                continue
            parts = ", ".join(f"{x} {v:.3f}" for x, v in z.parts.items())
            cells.append(C(f"{z.value:.2f}", ZONE_COLOUR[z.zone],
                           f"{parts}. Zone: {z.zone} (safe above {safe:.2f}, distress below {distress:.2f}). "
                           f"Rating: {zs.rating_position(z.value, formula)}", under=z.rating))
        rows.append(R(s.name, cells, "Score · closest rating underneath",
                      ('Z″ = 3.25 + 6.56 X1 + 3.26 X2 + 6.72 X3 + 1.05 X4. X1 = working capital ÷ total assets, '
                       'X2 = retained earnings ÷ total assets, X3 = EBIT ÷ total assets, X4 = book equity ÷ total '
                       'liabilities.') if formula == zs.Z_DOUBLE_PRIME else
                      ('Z = 1.2 X1 + 1.4 X2 + 3.3 X3 + 0.6 X4 + 1.0 X5. X4 = market value of equity ÷ total '
                       'liabilities (today\'s market cap for every year), X5 = sales ÷ total assets.')))
    table(ks, rows)
    comment(cm.zscore(result, formula, safe, distress, sp))
    chips = " ".join(f"<span class='chip' style='{colour_css(ZONE_COLOUR[zn])}'>{lab}</span>" for zn, lab in
                     ((zs.SAFE, f"Safe: above {safe:.2f}"), (zs.GREY, f"Grey zone: {distress:.2f} to {safe:.2f}"),
                      (zs.DISTRESS, f"Distress: below {distress:.2f}")))
    st.markdown(f"<div style='margin:2px 0 4px 0'>{chips}</div>", unsafe_allow_html=True)
    actual = (sp.get("published") or {}).get("issuer_rating")
    ltm = next((k for k in ks if k == "LTM"), None)
    zl = result.scenarios[0].zscores[formula].get(ltm) if ltm else None
    compare = ""
    if actual and zl and zl.value is not None:
        compare = (f" For comparison, S&P's actual issuer rating is {actual}; the {ltm} score's closest median is "
                   f"{zl.rating}" + (" (a match)." if zl.rating == actual else "."))
    note(zs.ZONE_NOTE + compare + " Years ending in P are projections.", small=True)

    data = []
    for si, s in enumerate(result.scenarios):
        for k in ks:
            z = s.zscores[formula][k]
            if z.value is None:
                continue
            hist_dup = si > 0 and not k.endswith("P")      # past years are the same in every scenario
            data.append({"Scenario": s.name, "Year": k, "Score": round(z.value, 2),
                         "Label": "" if hist_dup else f"{z.rating}, {z.value:.2f}",
                         "Type": "Projected" if k.endswith("P") else "Historical", "pos": si})
    if not data:
        return
    df = pd.DataFrame(data)
    x = alt.X("Year:N", sort=ks, title=None, axis=alt.Axis(labelAngle=0))
    lo, hi = min(df["Score"].min(), distress) - 0.5, max(df["Score"].max(), safe) + 0.5
    y = alt.Y("Score:Q", title=zs.FORMULA_LABELS[formula].split(" (")[0],
              scale=alt.Scale(domain=[lo, hi], nice=False))
    lines = alt.Chart(df).mark_line(strokeWidth=2).encode(
        x=x, y=y, color=alt.Color("Scenario:N", scale=alt.Scale(range=["#3c6fb4", "#b4503c"]),
                                  legend=alt.Legend(orient="top", title=None)),
        strokeDash=alt.StrokeDash("Scenario:N", legend=None))
    dots = alt.Chart(df).mark_point(filled=True, size=80, opacity=1).encode(
        x=x, y=y, fill=alt.Fill("Type:N", scale=alt.Scale(domain=["Historical", "Projected"],
                                                          range=["#555b66", "#e08a1e"]),
                                legend=alt.Legend(orient="top", title=None)),
        stroke=alt.value("white"), tooltip=["Scenario", "Year", "Score", "Label"])
    up = alt.Chart(df[df["pos"] == 0]).mark_text(align="left", dx=6, dy=-10, fontSize=11).encode(
        x=x, y=y, text="Label:N")
    down = alt.Chart(df[df["pos"] > 0]).mark_text(align="left", dx=6, dy=14, fontSize=11, color="#b4503c").encode(
        x=x, y=y, text="Label:N")
    bands = pd.DataFrame([{"Zone": "Distress", "y": lo, "y2": distress}, {"Zone": "Grey zone", "y": distress, "y2": safe},
                          {"Zone": "Safe", "y": safe, "y2": hi}])
    band_scale = alt.Scale(domain=["Safe", "Grey zone", "Distress"], range=["#c3e6cb", "#c6cacf", "#f5c6cb"])
    zones = alt.Chart(bands).mark_rect(opacity=.45).encode(
        y=alt.Y("y:Q", scale=alt.Scale(domain=[lo, hi], nice=False), title=None), y2="y2:Q",
        color=alt.Color("Zone:N", scale=band_scale, legend=None))
    zone_text = alt.Chart(bands.assign(mid=(bands["y"] + bands["y2"]) / 2)).mark_text(
        align="left", baseline="middle", fontSize=11, opacity=.75, color="#555b66").encode(
        y="mid:Q", x=alt.value(6), text="Zone:N")
    chart = (zones + zone_text + lines + dots + up + down).resolve_scale(
        color="independent").properties(
        height=340, title=f"{zs.FORMULA_LABELS[formula]} trend: {terms.company}")
    st.altair_chart(chart, width="stretch")


def show_recovery(result, sp, terms) -> None:
    s = result.scenarios[0]
    a, pub = sp["assumptions"], sp["published"]
    section("Recovery (S&P method)", [r.explanation for r in s.recovery], estimate=True)
    note(f"If {terms.company} defaulted, how much of our bond would we get back? S&P imagines a default in "
         f"{a.get('default_year', 'a future year')} ({str(a.get('default_scenario', '')).lower() or 'a downturn'}). "
         f"It values the business at {a.get('ebitda_multiple', 0):.1f}x the EBITDA it would still earn then "
         f"({money(a.get('ebitda_at_emergence'))}), adds {money(a.get('discrete_asset_value', 0))} for assets "
         f"valued on their own, and takes off {pct(a.get('admin_cost_pct', 0), 0)} for bankruptcy costs. "
         f"Priority claims ({money(a.get('priority_claims'))}) are paid first, then secured lenders (the revolver "
         f"is assumed {pct(a.get('revolver_draw_at_default', 0), 0)} drawn). Whatever is left is shared by "
         f"unsecured creditors like us.")
    show_sp_inputs(terms.company, sp)
    comment(cm.recovery(result, sp))
    items = []
    for r in s.recovery:
        today = r.case == "today"
        explain = (f"Today's debt. Value after costs {money(r.net_ev)}; secured claims {money(r.secured_claims)}; "
                   f"{money(r.left_for_unsecured)} is left for {money(r.unsecured_claims)} of unsecured claims."
                   if today else
                   f"Assumes {terms.company} first borrows all the extra secured debt the liens test allows "
                   f"({money(r.secured_claims - s.recovery[0].secured_claims)}). That debt is repaid before us, "
                   f"so less is left for us. Secured claims {money(r.secured_claims)}; "
                   f"{money(r.left_for_unsecured)} left for unsecured.")
        items.append(card("Today" if today else "If it maxes out secured debt", f"{r.recovery_pct:.1f}%",
                          f"S&P grade '{r.grade}' → issue rating {r.issue_rating or 'n.a.'}", "plain", explain))
    grade, sp_pct = pub.get("unsecured_recovery_grade"), pub.get("unsecured_recovery_pct")
    if grade in (None, "", "n.a."):
        items.append(card("S&P published", "n.a.", "nothing entered", "rep",
                          "Type S&P's grade or % in the boxes above."))
    else:
        value = f"{sp_pct:.0f}%" if sp_pct is not None else grade_range(grade)
        date = sp["source"].get("date", "")
        items.append(card("S&P published", value, f"grade '{grade}'" + (f" ({date})" if date and
                          date != "not entered" else ""), "rep",
                          "What S&P itself says for our bond. " + (pub.get("filled_in", "").capitalize() + ". "
                          if pub.get("filled_in") else "") + "Debt may have changed since."))
    cards(*items)


PRICE_INPUTS = [
    ("px_clean", "Clean price", "Bloomberg YAS (price)", "%.3f", "e.g. 94.00"),
    ("px_accrued", "Accrued interest", "Bloomberg YAS → Invoice", "%.3f", "e.g. 2.47"),
    ("px_duration", "Modified duration", "Bloomberg YAS (Mod Dur)", "%.2f", "e.g. 3.43"),
    ("px_oas", "Current spread / OAS (bp)", "Bloomberg YAS (OAS)", "%.0f", "e.g. 450"),
    ("px_fair", "Fair spread (bp)", "Your RV analysis vs. comparable bonds", "%.0f", "e.g. 400"),
]


def show_pricing(terms) -> None:
    section("Fair price (hold to maturity)", [], estimate=True,
            intro="Is the bond cheap or expensive? Work out what the price would be if its spread moved to where "
                  "you think it should be (the fair spread), and compare that with today's price. Enter the inputs "
                  "below; where to find each one is written under its name.")
    cols = st.columns(len(PRICE_INPUTS))
    for col, (key, label, where, fmt, ph) in zip(cols, PRICE_INPUTS):
        col.number_input(f"{label}", value=None, format=fmt, key=key, placeholder=ph, help=f"Where: {where}")
        col.markdown(f"<div class='note small'>{esc(where)}</div>", unsafe_allow_html=True)
    vals = {k: ss.get(k) for k, *_ in PRICE_INPUTS}
    if any(v is None for v in vals.values()):
        note("Enter all five inputs to see the fair price.", small=True)
        return
    f = pricing.fair_value(vals["px_clean"], vals["px_accrued"], vals["px_duration"], vals["px_oas"],
                           vals["px_fair"])
    table(["Formula", "Result"], [
        R("1. Dirty price today", [C("Clean price + accrued interest"), f"{f.dirty_price:.2f}"]),
        R("2. Spread change", [C("Fair spread − current spread"), f"{f.spread_change_bp:+.0f}bp"]),
        R("3. % price change", [C("−modified duration × spread change"), f"{f.price_change_pct * 100:+.2f}%"]),
        R("4. Fair dirty price", [C("Dirty price × (1 + % price change)"), f"{f.fair_dirty:.2f}"]),
        R("5. Fair clean price", [C("Fair dirty price − accrued interest"), f"{f.fair_clean:.2f}"]),
        R("6. Mispricing", [C("Fair clean price − clean price"),
                            C(f"{f.mispricing:+.2f} points", flags.GREEN if f.mispricing > 0 else
                              (flags.RED if f.mispricing < 0 else ""))], cls="total"),
    ], first="Step", col_cls=["left", ""])
    comment(cm.pricing(f))
    note(f"Fair clean price {f.fair_clean:.2f} vs. {f.clean_price:.2f} today: the bond looks {f.verdict}. "
         "This ignores convexity, so it is best for small spread moves.", small=True)


def show_expected_loss(result, terms) -> None:
    s = result.scenarios[0]
    section("Expected loss and market-implied default", [], estimate=True,
            intro="Expected loss: the chance of default × the share we would lose. Market-implied default: the "
                  "chance of default the bond's spread is paying us for. If the market's number is higher than "
                  "Bloomberg's, the market may be overpricing the risk, which supports a buy.")
    a1, a2, _ = st.columns([2, 2, 3])
    a1.number_input("Input default rate from Bloomberg DRSK (%)", value=None, min_value=0.0, max_value=100.0,
                    step=0.1, format="%.2f", key="drsk", placeholder="e.g. 1.50",
                    help="Where: Bloomberg DRSK <GO>, 1-year default probability.")
    a2.number_input("Our bond's yield to worst (%)", value=None, min_value=0.0, max_value=50.0, step=0.05,
                    format="%.3f", key="our_ytw", placeholder="e.g. 8.40",
                    help="Where: Bloomberg YAS on our bond → Yield to worst. Leave empty to use the coupon.")
    a2.markdown("<div class='note small'>Bloomberg YAS (yield to worst). Empty: the coupon is used.</div>",
                unsafe_allow_html=True)
    el = s.expected_loss
    if el is None:
        note(f"Enter the DRSK default rate above to see the expected loss and expected yield on a "
             f"${Options().position:,.0f} position.", small=True)
        return
    coupon = terms.our_bond.get("coupon") or 0.0
    years_left = max(0.0, (terms.bond_maturity - dt.date.today()).days / 365.25)
    comment(cm.expected_loss(el, None, years_left))
    cards(card("Chance of default (1 year)", f"{el.default_prob * 100:.2f}%", "Bloomberg DRSK", "plain",
               "Bloomberg's model of the chance the company defaults in the next 12 months."),
          card("Loss if it defaults", f"{el.loss_given_default * 100:.1f}%",
               f"100% − {el.recovery_pct:.1f}% recovery", "plain", "Uses today's S&P-method recovery above."),
          card("Expected loss a year", f"{el.expected_loss_rate * 100:.2f}%",
               f"${el.expected_loss_dollars:,.0f} on ${el.position:,.0f}", "plain",
               f"{el.default_prob * 100:.2f}% × {el.loss_given_default * 100:.1f}%"),
          card("Expected yield", f"{el.expected_yield * 100:.2f}%",
               f"${el.expected_income_dollars:,.0f} a year on ${el.position:,.0f}", "main",
               (f"Yield to worst {el.bond_yield * 100:.3f}% − expected loss {el.expected_loss_rate * 100:.2f}%."
                if el.yield_label == "yield to worst" else
                f"Coupon {coupon * 100:.3f}% − expected loss {el.expected_loss_rate * 100:.2f}%. Enter the yield to "
                "worst above to use the market yield instead.")))
    oas = ss.get("px_oas")
    if oas is None:
        note("Enter the current spread / OAS in the fair price section above to compare with the market.",
             small=True)
        return
    m = pricing.market_implied_pd(oas, el.recovery_pct, el.default_prob)
    comment(cm.expected_loss(el, m, years_left))
    higher = m.implied_pd is not None and m.implied_pd > el.default_prob
    cards(card("Market-implied default", "n.a." if m.implied_pd is None else f"{m.implied_pd * 100:.2f}%",
               "OAS ÷ (1 − recovery)", "main",
               f"OAS {oas:.0f}bp ÷ (1 − {el.recovery_pct:.1f}%). Rough rule: the whole spread is treated as pay for "
               "default risk."),
          card("Bloomberg default (DRSK)", f"{el.default_prob * 100:.2f}%", "1 year", "plain"),
          card("Signal", "Supports a buy" if higher else "Does not support a buy",
               "Market PD higher than Bloomberg" if higher else "Market PD at or below Bloomberg", "plain",
               m.verdict))


def show_refinancing(result) -> None:
    r = result.refinancing
    section("Refinancing the next large maturity", [r.explanation] if r else [], estimate=True)
    a1, _ = st.columns([2, 5])
    a1.number_input("Optional: Bloomberg yield to worst (%)", value=None, min_value=0.0, max_value=50.0, step=0.05,
                    format="%.3f", key="ytw", placeholder="e.g. 5.80",
                    help="Where: Bloomberg YAS on the maturing bond (or a similar recent new issue) → Yield to "
                         "worst. Leave empty to use the engine's estimate.")
    if not r:
        note("No large maturity found in the debt table.")
        return
    i = r.instrument
    when = f"{i.maturity_date:%b %Y}" if i.maturity_date else "n.a."
    is_bbg = "Bloomberg" in r.used_source
    built = "; ".join(f"{v.kind}: {v.rate * 100:.3f}% = {v.built_from}" for v in result.new_debt_rates.values())
    cards(card("Next large maturity", money(i.principal), f"{i.name} · due {when} · {pct(i.rate, 3)} today", "plain",
               "The first maturity that is at least 10% of total debt."),
          card("New rate", f"{r.used_rate * 100:.2f}%", "Bloomberg yield to worst" if is_bbg else "engine estimate",
               "main", "Bloomberg yield to worst you entered." if is_bbg else
               f"Term loan rate plus a {FIXED_PREMIUM_BP:.0f}bp fixed-rate premium. Enter a Bloomberg yield to worst "
               f"above to replace it. How new-debt rates are built: {built}"),
          card("Interest change a year", ("+" if r.change > 0 else "") + money(r.change, 1),
               f"{money(r.current_interest, 1)} → {money(r.new_interest, 1)}", "plain",
               f"{money(i.principal)} × {r.used_rate * 100:.2f}% − {money(i.principal)} × {pct(i.rate, 3)}"))
    comment(cm.refinancing(result))
    note(f"If the {money(i.principal)} is refinanced at {r.used_rate * 100:.2f}% instead of today's "
         f"{pct(i.rate, 3)}, interest expense on the same amount of debt would {'rise' if r.change > 0 else 'fall'} "
         f"by {money(abs(r.change), 1)} a year (from {money(r.current_interest, 1)} to {money(r.new_interest, 1)}).")


# ================================================================ documents tab
# Milestone 3: read the deal PDFs (text of every page, with PDF page numbers), search them, and check
# that every quote behind the saved terms is on the page it cites. Nothing here changes the results yet.

DOC_CACHE = ROOT / "document_cache"
TYPE_KEYS = list(docs_engine.TYPE_LABELS)


@st.cache_resource(show_spinner=False, max_entries=40)
def read_document(name: str, data: bytes):
    """Read once per file; the text is also saved in document_cache/ for next time."""
    return docs_engine.load_or_read(data, name, DOC_CACHE)


def sample_documents(terms: dict) -> list:
    """The PDFs the saved terms cite, if they are in the project folder."""
    out = []
    for info in (terms.get("documents") or {}).values():
        f = ROOT / str(info.get("file", ""))
        if info.get("file") and f.exists() and f.suffix.lower() == ".pdf":
            out.append((f.name, f.read_bytes()))
    return out


ONLINE = bool(os.environ.get("CREDIT_ONLINE"))      # set on an online copy: no folder reading


def folder_files(folder: str) -> tuple:
    """Every PDF in a folder on this computer: ([(name, bytes)], problem or "")."""
    path = Path(folder.strip().strip('"'))
    if not path.is_dir():
        return [], f"Folder not found: {path}"
    pdfs = sorted(f for f in path.iterdir() if f.suffix.lower() == ".pdf" and f.is_file())
    if not pdfs:
        return [], f"No PDF files in {path}"
    return [(f.name, f.read_bytes()) for f in pdfs], ""


def load_documents() -> tuple:
    files = [(f.name, f.getvalue()) for f in (ss.get("doc_uploads") or [])]
    folder_problem = ""
    if not ONLINE and (ss.get("doc_folder") or "").strip():
        found, folder_problem = folder_files(ss.doc_folder)
        names = {n for n, _ in files}
        files += [(n, d) for n, d in found if n not in names]
    if not files and ss.get("use_sample_docs", False):
        files = [f for pre in fixture_prefixes() for f in sample_documents(load_fixture_bundle(pre)["terms"])]
    docs, problems = [], [folder_problem] if folder_problem else []
    if files:
        with st.spinner("Reading the documents..."):
            for name, data in files:
                try:
                    docs.append(read_document(name, data))
                except docs_engine.DocumentError as e:
                    problems.append(f"Could not read {name}: {e}")
    return docs, problems



# ============================================================ reading the documents with Claude (Milestone 4)
# Each document is read on its own, with the same instructions, free through the person's own claude.ai
# account: one small file per document, then paste Claude's reply. Every answer is saved, so a document is
# only read once.
# The answers are grouped by company, and the Results tab shows the company picked in the sidebar.

EXTRACT_CACHE = Path(os.environ.get("CREDIT_EXTRACT_CACHE") or ROOT / "extraction_cache")
RESULT_COLOUR = {ai.SAME: flags.GREEN, ai.DIFFERENT: flags.RED, ai.MISSING: flags.YELLOW, ai.EXTRA: flags.NA}
CHECK_COLOUR = {docs_engine.FOUND: flags.GREEN, "corrected": flags.YELLOW, docs_engine.NOT_FOUND: flags.RED,
                docs_engine.NO_DOCUMENT: flags.NA}


def blank_recovery(company: str) -> dict:
    """S&P recovery inputs are not in the deal documents: until they are typed in, the recovery uses these."""
    return {"company": company, "units": "$ thousands",
            "source": {"document": "Not entered yet: type the S&P inputs under Recovery on the Results tab",
                       "url": "", "criteria": "S&P recovery rating criteria", "date": "not entered"},
            "assumptions": {"default_year": None, "default_scenario": "", "ebitda_at_emergence": 0,
                            "ebitda_multiple": 5.0, "discrete_asset_value": 0, "discrete_asset_note": "",
                            "admin_cost_pct": 0.05, "priority_claims": 0, "revolver_draw_at_default": 0.85},
            "published": {"net_enterprise_value": 0, "first_lien_claims": 0, "first_lien_recovery_grade": "n.a.",
                          "first_lien_recovery_pct": 0, "unsecured_claims": 0, "unsecured_recovery_grade": "n.a.",
                          "unsecured_recovery_pct": 0, "issuer_rating": "n.a."}}


def save_unreadable(parts: list) -> None:
    try:        # the text that could not be read, kept on this computer only, to see what went wrong
        EXTRACT_CACHE.mkdir(parents=True, exist_ok=True)
        (EXTRACT_CACHE / "last_unreadable_answer.txt").write_text(
            "\n\n===== next part =====\n\n".join(p or "" for p in parts), encoding="utf-8")
    except OSError:
        pass


def fixture_for(company: str):
    """The saved terms (prefix, bundle) of the same company, if there are any."""
    for pre in fixture_prefixes():
        b = load_fixture_bundle(pre)
        if ai.same_company(b["terms"].get("company", pre), company):
            return pre, b
    return None, None


# ---------------------------------------------------------------- sidebar 2: company documents

def sidebar_documents() -> list:
    st.header("2. Company documents")
    st.file_uploader("Upload the indenture, credit agreements and latest 10-Q (.pdf)", type=["pdf"],
                     accept_multiple_files=True, key="doc_uploads",
                     help="Any number of files, for one or more companies. You can select every file in a folder "
                          "at once. Each document is read once and saved.")
    if not ONLINE:
        st.text_input("Or read every PDF in a folder on this computer", key="doc_folder",
                      placeholder="Paste the folder's path from File Explorer",
                      help="Every .pdf file in that folder is read. Leave empty to skip.")
    st.checkbox("Read the sample documents behind the saved terms", key="use_sample_docs", value=False,
                disabled=bool(ss.get("doc_uploads") or ss.get("doc_folder")),
                help="The XPO PDFs in the project folder. Ignored when you upload files or read a folder.")
    docs, problems = load_documents()
    for p in problems:
        st.error(md(p))
    return docs


# ---------------------------------------------------------------- sidebar 3: reading them with Claude

def sidebar_reading(docs: list) -> tuple:
    """(companies read so far, documents not read yet)."""
    st.header("3. Read them with Claude (free)")
    companies, unread = ai.group_companies(docs, EXTRACT_CACHE, frozenset(ss.get("reread", ())))
    if unread:
        note(f"{len(unread)} document{'s' if len(unread) != 1 else ''} to read with your own claude.ai account "
             "(free or paid plan): the steps are at the top of the Results tab. Each document is read once and "
             "saved.", small=True)
    elif docs:
        note(f"All {sum(len(c.docs) for c in companies)} documents read.", small=True)
    skipped = ai.skipped_documents(docs)
    if skipped:
        note("Not read (only indentures, credit agreements, 10-Qs and 10-Ks are): " +
             ", ".join(d.name for d in skipped), small=True)
    return companies, unread


# ---------------------------------------------------------------- sidebar 4: which company

def company_bundle(company, docs: list) -> tuple:
    """(bundle for the Results tab, its quote counts, problems, review items, review decisions) for a company
    read from documents. The review decisions saved for the company are applied."""
    result = ai.company_result(company, docs)
    _, saved = fixture_for(company.name)
    items = rv.find_items(result["bundle"], saved)
    decisions = rv.load_decisions(EXTRACT_CACHE, company.name)
    b = rv.apply(result["bundle"], decisions)
    counts = ai.check_quotes(b, docs)
    recovery = copy.deepcopy(saved["recovery"]) if saved else blank_recovery(company.name)
    problems = ai.loadable(b)
    cap = b.get("capital_structure")
    if not cap:
        problems.append("No 10-Q (debt table) has been read for this company yet, so the results cannot run. "
                        "Upload its latest 10-Q.")
        cap = {"company": company.name, "units": "$ thousands", "as_of": dt.date.today().isoformat(), "cash": 0,
               "instruments": [], "buybacks": {}}
    bundle = {"terms": b["terms"], "capital_structure": cap, "recovery": recovery, "review": decisions}
    return bundle, {"bundle": b, "counts": counts}, problems, items, decisions


def default_company(options: dict) -> str:
    """The first choice: the company the uploaded models are for, else a company read from the documents,
    else the first saved terms."""
    names = [m.company for m in models if m.company]
    for label, (kind, item) in options.items():
        company = item.name if kind == "docs" else (item.upper() if kind == "saved" else "")
        if names and company and any(ai.same_company(company, n) for n in names):
            return label
    return next((label for label, (kind, _) in options.items() if kind == "docs"), next(iter(options)))


def sidebar_company(companies: list, docs: list):
    picker = st.container()         # shown only when there is more than one company to choose from
    files = st.expander("Save or load terms (.json)")
    options = {f"{pre.upper()} (saved terms)": ("saved", pre) for pre in fixture_prefixes()}
    for c in companies:
        options[f"{c.name} (from your documents)"] = ("docs", c)
    loaded = files.file_uploader("Load terms you downloaded earlier", type=["json"], key="terms_file",
                                 help="Brings back a reading without going through claude.ai again.")
    if loaded is not None:
        try:
            bundle = json.loads(loaded.getvalue().decode("utf-8"))
            if not all(k in bundle for k in ("terms", "capital_structure", "recovery")):
                raise ValueError("file needs 'terms', 'capital_structure' and 'recovery' sections")
            options[f"{bundle['terms'].get('company', loaded.name)} (loaded file)"] = ("file", (loaded.file_id,
                                                                                               bundle))
        except (ValueError, UnicodeDecodeError) as e:
            files.error(f"Could not read that terms file: {e}")
    labels = list(options)

    just = ss.pop("ai_just_read", None)            # a document was just read: show its company
    if just:
        for label, (kind, item) in options.items():
            if kind == "docs" and any(d.fingerprint == just for d in item.docs):
                ss.company_choice = label
    if ss.get("company_choice") not in labels:
        ss.company_choice = default_company(options)
    if len(labels) > 1:
        with picker:
            st.header("4. Company")
            choice = st.selectbox("Show the results for", labels, key="company_choice")
    else:
        choice = labels[0]
    kind, item = options[choice]

    if kind == "saved":
        sig = ("saved", item)
    elif kind == "file":
        sig = ("file", item[0])
    else:
        sig = ("docs", tuple(r.run_id for r in item.runs), ss.get("review_version", 0))
    view_sig = sig + tuple(sorted(d.fingerprint for d in docs))
    if ss.get("active_sig") != sig:
        ss.active_sig = sig
        ss.review = None
        if kind == "saved":
            set_base_bundle(load_fixture_bundle(item))
            ss.company_problems = []
        elif kind == "file":
            set_base_bundle(item[1])
            ss.company_problems = []
        else:
            bundle, view, problems, items, decisions = company_bundle(item, docs)
            set_base_bundle(bundle)
            ss.company_problems = problems
            ss.review = {"company": item.name, "items": items, "decisions": decisions,
                         "bundle": view["bundle"]}
            _, saved = fixture_for(item.name)
            ss.terms_view = {"bundle": view["bundle"], "counts": view["counts"], "company": item, "saved": saved}
            ss.view_sig = view_sig
        ss.view_sig = view_sig if kind == "docs" else None
    if ss.get("view_sig") != view_sig:              # the terms table, with every quote checked
        ss.view_sig = view_sig
        if kind == "docs":
            bundle, view, *_ = company_bundle(item, docs)
            _, saved = fixture_for(item.name)
            ss.terms_view = {"bundle": view["bundle"], "counts": view["counts"], "company": item, "saved": saved}
        else:
            bundle = copy.deepcopy(ss.base_bundle)
            counts = ai.check_quotes(bundle, docs)
            ss.terms_view = {"bundle": bundle, "counts": counts, "company": None, "saved": None}
    if kind == "docs" and len(labels) > 1:
        with picker:
            note(f"Read from {len(item.docs)} document{'s' if len(item.docs) != 1 else ''}.", small=True)
    return files.empty()


# ---------------------------------------------------------------- results tab: free route and terms table

def free_file(doc) -> str:
    files = ss.setdefault("ai_free_files", {})
    if doc.fingerprint not in files:
        files[doc.fingerprint] = ai.document_file(doc)
    return files[doc.fingerprint]


def reply_text(tag: str) -> str:
    """Claude's reply for one document: the uploaded reply file if there is one, otherwise the pasted text."""
    up = ss.get(f"free_up_{tag}")
    if up is not None:
        return up.getvalue().decode("utf-8", errors="replace")
    return ss.get(f"free_paste_{tag}", "") or ""


def run_free_replies(pending: list) -> None:
    """The Run button: check every pasted reply, save the good ones, keep a message for the others."""
    for d in pending:
        tag = d.fingerprint[:12]
        text = reply_text(tag)
        try:
            answer = ai.parse_answer(text)
        except ai.AnswerError as e:
            ss[f"free_err_{tag}"] = (e.problems, e.fix_message)
            save_unreadable([text])
        else:
            ss.pop(f"free_err_{tag}", None)
            ai.save_run(ai.free_document_run(answer, d), EXTRACT_CACHE)
            ss.setdefault("reread", set()).discard(d.fingerprint)
            ss.ai_just_read = d.fingerprint


def show_free_route(unread: list) -> None:
    pending = unread
    if not pending:
        return
    st.subheader("Read your documents with claude.ai (free)")
    note(f"{len(pending)} document{'s' if len(pending) != 1 else ''} still to read. Do each one on its own: "
         "(1) download its file, (2) in a NEW claude.ai conversation attach that file and send the message below "
         "(the same message for every document), (3) copy Claude's reply, which starts with {, into that "
         "document's reply box. When every box has a reply, press Run at the bottom.", small=True)
    st.markdown("**The message to send with every document**")
    st.code(ai.PASTE_MESSAGE, language=None, wrap_lines=True)
    for i, d in enumerate(pending, 1):
        tag = d.fingerprint[:12]
        with st.container(border=True):
            st.markdown(f"**{i}. {esc(d.type_label)}:** {esc(d.name)}")
            c1, c2 = st.columns([1, 2])
            c1.download_button("(1) Download this document's file", free_file(d),
                               file_name=f"{slug(d.name.rsplit('.', 1)[0])}_for_claude.txt", mime="text/plain",
                               key=f"free_dl_{tag}")
            c1.caption(f"About {ai.document_tokens(d):,} tokens. (2) Attach it in a new claude.ai conversation "
                       "and send the message above.")
            with c1.expander("Attaching doesn't work? Copy the text instead"):
                st.caption("Press the copy icon at the top right of the box, paste into the claude.ai chat box "
                           "(claude.ai turns long text into an attachment), then send the message above.")
                st.code(free_file(d), language=None, height=120)
            if d.fingerprint in ss.get("reread", ()):
                c1.button("Keep the saved reading instead", key=f"keep_{tag}",
                          on_click=lambda f=d.fingerprint: ss.reread.discard(f))
            c2.text_area("(3) Paste Claude's reply here", key=f"free_paste_{tag}", height=110,
                         placeholder="Claude's reply starts with {\"company\": ...")
            c2.file_uploader("...or upload Claude's reply, if Claude gave it as a file", key=f"free_up_{tag}",
                             type=["json", "txt", "md"],
                             help="Only Claude's answer goes here, not the file from step (1).")
            if ss.get(f"free_err_{tag}"):
                problems, fix = ss[f"free_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {p}" for p in problems[:8]) +
                            ("\n- ..." if len(problems) > 8 else "")))
                c2.caption("If Claude needs to fix it, send this in the same claude.ai conversation, then paste "
                           "its new reply and press Run again:")
                c2.code(fix, language=None, wrap_lines=True)
    filled = sum(bool(reply_text(d.fingerprint[:12]).strip()) for d in pending)
    ready = filled == len(pending)
    st.button("Run", key="free_run", type="primary", disabled=not ready, on_click=run_free_replies,
              args=(pending,), width="stretch",
              help="Checks every reply, then the Results tab shows the company's terms and results.")
    if not ready:
        st.caption(f"{filled} of {len(pending)} replies pasted. Run turns on when every document has a reply "
                   "(click outside the last box after pasting).")


def show_terms_and_sources() -> None:
    view = ss.get("terms_view")
    if not view:
        return
    EXPORT["sheet"], EXPORT["title"] = "Terms and sources", "Every term, with its page and quote"
    bundle, counts = view["bundle"], view["counts"]
    n = sum(counts.values())
    found = counts.get(docs_engine.FOUND, 0)
    unverified = counts.get(docs_engine.NOT_FOUND, 0)
    title = f"Terms and sources: {n} quotes"
    if counts.get(docs_engine.NO_DOCUMENT, 0) == n:
        title += " (upload the documents to check them)"
    else:
        title += f", {found} on the cited page" + (f", {unverified} not found" if unverified else "")
    if unverified:
        st.warning(md(f"{unverified} quote{'s' if unverified != 1 else ''} could not be found in the documents. "
                      "Those terms are marked ✗ unverified in 'Terms and sources'. Check them before relying on "
                      "them."))
    with st.expander(title, expanded=bool(ss.get("company_problems"))):
        rows = ai.rows(bundle)
        docs_info = bundle["terms"].get("documents", {})
        table(["Type", "Value", "Document", "Page", "Quote", "Check"],
              [R(r.term, [r.group, C(r.value if len(r.value) < 110 else r.value[:107] + "…", "", r.value),
                          docs_engine.TYPE_LABELS.get(docs_info.get(r.document, {}).get("type"),
                                                      docs_info.get(r.document, {}).get("short_name", r.document)),
                          str(r.source.get("page", "")),
                          C(r.source.get("quote", "")[:80] + ("…" if len(r.source.get("quote", "")) > 80 else ""), "",
                            f"{r.source.get('section', '')}: {r.source.get('quote', '')}"),
                          C(ai.check_text(r.source), CHECK_COLOUR.get(r.source.get("check"), ""))])
               for r in rows], first="Term", col_cls=["left", "left wrap", "left", "", "left wrap", "left"])
        if bundle["terms"].get("not_found"):
            note("Claude reported as not found: " + "; ".join(bundle["terms"]["not_found"][:12]), small=True)
        if view.get("saved"):
            comps = ai.compare(bundle, view["saved"])
            ok, total = ai.score(comps)
            st.markdown(f"**Comparison with the saved {esc(view['saved']['terms'].get('company', ''))} terms: "
                        f"{ok} of {total} match**")
            table(["From the documents", "Saved", "Result"],
                  [R(c.term, [C(c.ai or "—"), C(c.saved or "—"), C(c.result, RESULT_COLOUR[c.result])], c.group)
                   for c in comps], first="Term", col_cls=["left wrap", "left wrap", ""])


# ---------------------------------------------------------------- the Review box (Milestone 5), end of Results
# Only the items where a person has to decide something; every other term is in "Terms and sources".

def _typed(item, tag: str, docs: list) -> tuple:
    """(what was typed, in the terms' units, or None; a problem or "")."""
    f, out = item.fields, {}
    if "date" in f:
        d = ss.get(f"rv_date_{tag}")
        if not d:
            return None, "Type the date."
        out["date"] = d.isoformat()
    if "limit" in f:
        if ss.get(f"rv_limit_{tag}") is None:
            return None, "Type the limit."
        out["limit"] = float(ss[f"rv_limit_{tag}"])
    if "amount" in f:
        if ss.get(f"rv_amount_{tag}") is None:
            return None, "Type the amount."
        out["amount"] = from_mm(ss[f"rv_amount_{tag}"])
    if "pct" in f and ss.get(f"rv_pct_{tag}") is not None:
        out["pct"] = from_pct(ss[f"rv_pct_{tag}"]) or None
    if "family" in f:
        out["family"], out["direction"] = ss.get(f"rv_family_{tag}"), ss.get(f"rv_direction_{tag}")
    if "page" in f:
        page, quote = ss.get(f"rv_page_{tag}"), (ss.get(f"rv_quote_{tag}") or "").strip()
        if not page or not quote:
            return None, "Every value needs the page and a short quote from that page."
        info = ss.review["bundle"]["terms"]["documents"]
        doc = docs_engine.match_documents(info, docs).get(item.document)
        result, pages = docs_engine.check_citation(quote, int(page), doc)
        if result == docs_engine.NOT_FOUND:
            return None, f"That quote is not in the document. Copy it word for word from p.{int(page)}."
        if result == docs_engine.NO_DOCUMENT:
            return None, "That document is not uploaded, so the quote cannot be checked."
        out["source"] = {"document": item.document, "page": pages[0] if result == docs_engine.OTHER_PAGE else
                         int(page), "section": (ss.get(f"rv_section_{tag}") or "").strip() or
                         "Typed in on the Review", "quote": quote}
    return out, ""


def decide(tag: str, docs: list) -> None:
    r = ss.review
    item = next(i for i in r["items"] if i.tag == tag)
    choice = next(c for c in item.choices if c.label == ss.get(f"rv_choice_{tag}", item.choices[0].label))
    typed = None
    if choice.key == "type":
        typed, problem = _typed(item, tag, docs)
        if problem:
            ss[f"rv_err_{tag}"] = problem
            return
    ss.pop(f"rv_err_{tag}", None)
    decisions = {**r["decisions"], item.id: rv.decision(item, choice, typed)}
    rv.save_decisions(EXTRACT_CACHE, r["company"], decisions)
    ss.review_version = ss.get("review_version", 0) + 1


def undo(item_id: str) -> None:
    r = ss.review
    decisions = {k: v for k, v in r["decisions"].items() if k != item_id}
    rv.save_decisions(EXTRACT_CACHE, r["company"], decisions)
    ss.review_version = ss.get("review_version", 0) + 1


def show_review(items: list, docs: list) -> None:
    r = ss.get("review")
    if not r:
        note("Nothing to review. This tab lists only what needs a person when terms are read from your documents: "
             "disagreements with the saved terms, values found only in part, missing terms, quotes not found, "
             "and out-of-date filings.")
        return
    if not items:
        st.success("Nothing to review: every item has a decision.")
    else:
        note(f"{len(items)} item{'s' if len(items) != 1 else ''} need{'s' if len(items) == 1 else ''} a decision. "
             "Each one is saved for this company, and the Results tab uses it at once.", small=True)
    terms = r["bundle"]["terms"]
    for item in items:
        tag = item.tag
        with st.container(border=True):
            st.markdown(f"**{esc(item.title)}** · {esc(rv.KIND_LABELS[item.kind])}")
            note(item.detail, small=True)
            for ch in item.choices:
                if ch.value or ch.source:
                    st.markdown(md(f"- **{ch.label.replace('Keep the ', '').replace('Use the ', '').capitalize()}:** "
                                   f"{ch.value}" + (f" ({rv._src_text(ch.source, terms)})" if ch.source else "")))
            labels = [c.label for c in item.choices]
            pick = st.radio("Your decision", labels, key=f"rv_choice_{tag}")
            if next(c for c in item.choices if c.label == pick).key == "type":
                f = item.fields
                cols = st.columns(3)
                n = 0
                def col():
                    nonlocal n
                    n += 1
                    return cols[(n - 1) % 3]
                if "family" in f:
                    col().selectbox("Ratio", ["secured_leverage", "total_leverage", "gross_leverage", "coverage"],
                                    key=f"rv_family_{tag}", format_func=lambda x: x.replace("_", " "))
                    col().selectbox("Must stay", ["max", "min"], key=f"rv_direction_{tag}",
                                    format_func=lambda x: "at or below (max)" if x == "max" else "at or above (min)")
                if "date" in f:
                    col().date_input("Date", value=None, key=f"rv_date_{tag}")
                if "limit" in f:
                    col().number_input("Limit (x)", value=None, step=0.25, key=f"rv_limit_{tag}")
                if "amount" in f:
                    col().number_input("Amount ($mm)", value=None, key=f"rv_amount_{tag}")
                if "pct" in f:
                    col().number_input("% of EBITDA (if any)", value=None, key=f"rv_pct_{tag}")
                if "page" in f:
                    col().number_input("PDF page", value=None, min_value=1, step=1, key=f"rv_page_{tag}")
                    col().text_input("Section (optional)", key=f"rv_section_{tag}")
                    st.text_input("Quote, word for word from that page", key=f"rv_quote_{tag}")
            st.button("Save decision", key=f"rv_save_{tag}", type="primary", on_click=decide, args=(tag, docs))
            if ss.get(f"rv_err_{tag}"):
                st.error(md(ss[f"rv_err_{tag}"]))
    done = r["decisions"]
    if done:
        with st.expander(f"Decided ({len(done)})"):
            for iid, d in done.items():
                c1, c2 = st.columns([5, 1])
                c1.markdown(md(f"**{d.get('title', iid)}:** {d.get('label', d.get('choice'))} "
                               f"({str(d.get('when', ''))[:16].replace('T', ' ')})"))
                c2.button("Undo", key=f"rv_undo_{hashlib_tag(iid)}", on_click=undo, args=(iid,))


def hashlib_tag(text: str) -> str:
    return rv.Item(text, "", "", "", {}, []).tag


show_how_models_were_read()
with docs_box:
    read_docs = sidebar_documents()
    checklist_slot = st.container()
with read_box:
    companies_read, unread_docs = sidebar_reading(read_docs)
with company_box:
    download_slot = sidebar_company(companies_read, read_docs)
# nothing loaded yet (no models, no documents, no terms file): show the steps instead of any company
NOTHING_LOADED = not sources and not read_docs and ss.get("terms_file") is None
with checklist_slot:
    st.markdown("**Documents**")
    documents_checklist({} if NOTHING_LOADED else ss.base_bundle, {d.doc_type for d in read_docs})


review_open = rv.open_items(ss.review["items"], ss.review["decisions"]) if ss.get("review") else []
tab_results, tab_slides = st.tabs(["Results", "Slides"])

START_PURPOSE = """**What this app is for**

A bond is a loan to a company. Before you buy one, you want to know two things: will the company keep paying, and
are you protected if things go wrong? Credit Wizard answers both. You give it your model of the company's finances
and the company's legal documents (the bond's indenture, its bank loan agreements and its latest quarterly
report). It reads the rules the company agreed to with its lenders, then checks your numbers against those rules,
year by year, in your normal case and your bad case.

**What it finds**

- **Earnings:** your adjusted EBITDA next to the company's own figure, and which add-backs you accept.
- **Interest cover (FCCR):** how many times earnings, after capital spending, pay the interest bill.
- **Covenant tests:** every limit the lenders set (such as maximum debt to earnings), whether the company passes
  each year, and how far earnings could fall before it fails.
- **What the bond lets the company do:** how much more debt, secured debt, dividends and buybacks it is allowed.
- **New debt capacity:** how much more the company could borrow under its rules.
- **Liquidity vs. maturities:** whether cash and the credit line cover the debt coming due each year.
- **Dividends and buybacks:** how much cash goes back to shareholders, and whether the rules allow it.
- **Refinancing:** what replacing the next large maturity would cost at today's rates.
- **Altman Z-score:** a standard early warning of financial distress.
- **Recovery:** how much bondholders would get back if the company defaulted (S&P's method).
- **Fair price and expected loss:** what the bond is worth to you, and its yield after expected losses.
- **Covenant terms:** the terms that matter most for your bond, each with its page and a quote from the document.

Each result has a "how" box with the inputs, the math and the source. You can turn the results into slides with
commentary, an Excel file, or a web page to share."""

START_STEPS = """**Follow the steps on the left-hand side:**

1. **Your models:** upload your model files (.xlsx), one per scenario (for example Base and Downside).
2. **Company documents:** upload the bond's indenture, the credit agreements (revolver, term loan) and the
   latest 10-Q (.pdf). You can select all of them at once, or paste the path of a folder that holds them.
3. **Read them with Claude (free):** the steps then appear at the top of this tab. For each document, download
   its file, attach it in a new claude.ai conversation with the message shown, paste Claude's reply back into
   its box, and press Run. Each document is read once and saved.
4. **Company:** if the documents are for more than one company, pick which one to show.

The results, slides and downloads appear here once your models and documents are in.

To try the app first, tick **Use the XPO sample models** and **Read the sample documents behind the saved
terms**."""

if NOTHING_LOADED:
    with tab_results:
        head_l, head_r = st.columns([1, 6], vertical_alignment="center")
        if LOGO.exists():
            head_l.image(str(LOGO), width=110)
        head_r.title("Credit Wizard")
        st.markdown(START_PURPOSE)
        st.divider()
        st.markdown(START_STEPS)
    with tab_slides:
        st.info("Slides can be made once the Results tab shows results.")
    st.stop()
edited_cap, edited_recovery = debt_inputs(ss.base_bundle)      # the boxes are drawn inside Results

# which bond we are analyzing: picked at the top of Results (read here first, since everything depends on it)
BOND_KEY = f"bond_pick_{slug(ss.base_bundle['terms'].get('company') or 'company')}"
bond_opts = bonds.options(ss.base_bundle["terms"], edited_cap)
BOND_BY_LABEL = {o.label: o.key for o in bond_opts}
if ss.get(BOND_KEY) not in BOND_BY_LABEL:
    ss.pop(BOND_KEY, None)
saved_bond = load_bond_choices().get(ai.company_key(ss.base_bundle["terms"].get("company") or "") or "")
bond_choice = bonds.apply(ss.base_bundle["terms"], edited_cap, BOND_BY_LABEL.get(ss.get(BOND_KEY)) or saved_bond)
base_terms, edited_cap = bond_choice.terms, bond_choice.capital_structure
current_bundle = {**ss.base_bundle, "terms": base_terms, "capital_structure": edited_cap,
                  "recovery": edited_recovery}
download_slot.download_button("Download these terms (.json)", json.dumps(current_bundle, indent=2, default=str),
                              file_name=f"{slug(base_terms.get('company', 'terms'))}_terms_bundle.json",
                              mime="application/json")


# =================================================================== results

def debt_box(open_: bool = False) -> None:
    with st.expander("Change the debt table (from the 10-Q)", expanded=open_):
        debt_inputs(ss.base_bundle, "debt")


def recovery_box() -> None:
    with st.expander("Change the recovery assumptions (S&P method)"):
        debt_inputs(ss.base_bundle, "recovery")


def show_bond_picker() -> None:
    """'Bond we're analyzing': every bond in the 10-Q (and any bond an indenture names), with warnings when
    the choice is not clear-cut. The choice is remembered for the company."""
    opts, opt = bond_opts, bond_choice.option
    if not opts or opt is None:
        return
    company = base_terms.get("company") or ""
    labels = {o.key: o.label for o in opts}
    saved = load_bond_choices().get(ai.company_key(company) or company) in labels
    if len(opts) > 1:
        st.selectbox("Bond we're analyzing", list(labels.values()), index=list(labels).index(opt.key),
                     key=BOND_KEY, on_change=lambda: save_bond_choice(company, BOND_BY_LABEL[ss[BOND_KEY]]),
                     help="Every result follows this choice: the title, coupon and maturity, pricing, expected "
                          "loss, refinancing, the slides and the downloads. The bond covenants come from the "
                          "bond's own indenture, when it has been uploaded.")
        if not saved:
            c1, c2 = st.columns([4, 1])
            c1.info(md(f"The 10-Q lists {len(opts)} bonds. The app picked {opt.label.split(' · ')[0]} because "
                       f"{'its indenture was uploaded' if opt.indenture_bond else 'it was the first one'}. Pick "
                       "the bond you're pitching; your choice is remembered."))
            if c2.button("Confirm", key="bond_ok", help="This is the right bond: keep it and stop asking."):
                save_bond_choice(company, opt.key)
                st.rerun()
    else:
        st.caption(md(f"Bond we're analyzing: {opt.label}"))
    if opt.document:
        doc = (base_terms.get("documents") or {}).get(opt.document) or {}
        st.caption(md(f"Bond covenants from: {doc.get('file') or doc.get('short_name') or opt.document}"))
    for w in bond_choice.warnings:
        st.warning(md(w))


def show_covenant_terms(result, terms) -> None:
    """The covenant notes at the end of Results: the most important in one table (each with its page and
    quote), the rest written underneath."""
    rows, below = prot.summary(result.tiered_notes, terms.other_terms)
    section("Covenant terms", [], intro="The terms that matter most for our bond, with the page and quote "
            "for each. Less important terms are listed underneath.")
    table(["What it means for us", "Page and quote"], [
        R(t.name, [C(t.text, t.color), C(t.where, under=t.quote)]) for t in rows],
        first="Term", col_cls=["left wrap", "left wrap"], slide_drop=["Page and quote"], rows_per_slide=4)
    lines = [t.text + (f" ({t.pages})" if t.pages else "") for t in below]
    lines.append("Springing covenant: " + (result.springing_note or
                 ", ".join(c.name for c in result.springing) + " (see covenant tests)."))
    st.markdown("**Other terms**")
    bullets(lines)
    EXPORT["title"] = "Other terms"
    record(["Page"], [R(t.name + ": " + t.text, [C(t.pages)]) for t in below] +
           [R(lines[-1], [C("")])], "Term")


def bond_title(terms: dict) -> str:
    """'SM Energy Company: 6.750% Senior Notes due 2029 (6.750% coupon, matures Aug 1, 2029)'."""
    company = terms.get("company") or "Unknown company"
    bond = terms.get("our_bond") or {}
    if not bond:
        return f"{company}: no bond indenture read yet"
    parts = []
    if bond.get("coupon") is not None:
        parts.append(f"{bond['coupon'] * 100:.3f}% coupon")
    try:
        d = dt.date.fromisoformat(str(bond.get("maturity_date"))[:10])
        parts.append(f"matures {d.year}" if bond.get("maturity_year_only") else
                     f"matures {d.strftime('%b')} {d.day}, {d.year}")
    except ValueError:
        pass
    name = bond.get("name") or bond.get("short_name") or "our bond"
    return f"{company}: {name}" + (f" ({', '.join(parts)})" if parts else "")


def review_box() -> None:
    """The review items, at the end of the Results tab (only for terms read from documents)."""
    if not ss.get("review"):
        return
    st.divider()
    with st.container(border=True, key="review_box"):
        st.header(f"Review ({len(review_open)})" if review_open else "Review")
        show_review(review_open, read_docs)


# =================================================================== slides

DETAIL_HELP = ("Full detail: the tables and number cards as on the Results tab. Headings only: just the name "
               "of each line, with its main number (LTM where there is one).")


def slide_template_bytes() -> tuple:
    """(template bytes, label). The person's own format if they uploaded one, else the CREDIT standard."""
    fmt = st.radio("Slide format", ["Standard format", "Upload my own format (.pptx)"], key="slide_fmt",
                   horizontal=True)
    st.caption("The app copies the format's logo, lines, background, fonts, colours (also the ones set in its "
               "theme and master), title, subtitle, 'Source:' footer, page numbers, table style and chart colours. "
               "Its title slide is reused with your company, bond and date; its other slides are not copied. "
               "Text is always kept readable: dark on light colours, light on dark ones.")
    if fmt.startswith("Upload"):
        up = st.file_uploader("Your slide format (.pptx)", type=["pptx"], key="slide_tpl",
                              help="Any deck in your format, ideally with a few normal content slides and a "
                                   "table. A .potx template: open it in PowerPoint and save it as .pptx first.")
        if up is not None:
            return up.getvalue(), up.name
        st.info("Upload a .pptx to use your own format. Until then the standard format is used.")
    if not SLIDE_TEMPLATE.exists():
        return None, ""
    return SLIDE_TEMPLATE.read_bytes(), "Standard format"


COMMENTARY_HELP = ("Commentary: the app writes 4-5 short bullets for each slide from the numbers, following the "
                   "pitch guide: each bullet carries a number, ratios are explained, covenants are judged on "
                   "headroom (about 25% is normal) and on whether the downside case breaks them, FCCR against the "
                   "BUY thresholds (1.5x base, 1.25x downside) and recovery against the ~40% norm for senior "
                   "unsecured bonds. It sits beside the table, or underneath when the table is too wide. Edit the "
                   "wording in PowerPoint before presenting.")


WISH_HELP = ("Optional. Say in your own words what the slides should show or focus on, e.g. 'only the covenant "
             "tests, liquidity and recovery, recovery first, no commentary on the tables' or 'keep it to 8 slides "
             "and focus the commentary on refinancing risk'. Leave it empty to use the ticks above.")


def slide_wishes_box(secs: list, company: str, bond: str):
    """The optional instructions box. Returns the plan from Claude's pasted reply, or None (use the ticks)."""
    with st.expander("Tell the app what you want in the slides (optional)", expanded=bool(ss.get("slide_wish"))):
        wish = st.text_area("What should the slides show or focus on?", key="slide_wish", help=WISH_HELP,
                            placeholder="e.g. Only covenants, liquidity and recovery. Put recovery first. "
                                        "Focus the commentary on refinancing risk.")
        if not (wish or "").strip():
            st.caption(WISH_HELP)
            return None
        st.markdown("**Step 1.** Copy this (the copy button is at its top right) and paste it into Claude.")
        st.code(wishes.build_prompt(wish, secs, company, bond), language=None, wrap_lines=True, height=160)
        reply = st.text_area("**Step 2.** Paste Claude's reply here", key="slide_wish_reply", height=120)
        if not (reply or "").strip():
            st.info("Until a reply is pasted, the ticks above are used.")
            return None
        plan = wishes.read_reply(reply, secs)
        if plan is None:
            st.error("The reply could not be read. Paste Claude's whole reply (it should be one block starting "
                     "with { and ending with }).")
            return None
        if not wishes.same_request(wish, plan.request_echo):
            st.warning("This reply was for a different request. Copy the prompt again (step 1), paste it into "
                       "Claude and paste the new reply.")
            return None
        st.markdown("**What the app will make, in this order:**")
        bullets(plan.understood or ["Nothing"])
        if plan.problems:
            st.markdown("**Left out or not possible:**")
            bullets(plan.problems)
        return plan if plan.requests else None


def show_slides_tab(tables: list, notes: dict, charts: dict, company: str, bond: str) -> None:
    st.subheader("Make slides from the results")
    note("Tick the results you want as slides, choose how much detail each one shows, then press 'Make the "
         "slides'. Long tables carry on to a second slide by themselves.", small=True)
    data, label = slide_template_bytes()
    if data is None:
        st.error("The standard format file is missing (templates/credit_slide_template.pptx). "
                 "Upload your own format instead.")
        return
    try:
        style = deck.read_template(data)
    except Exception as e:                       # a damaged or unusual file: say so and stop here
        st.error(md(f"Could not read '{label}' as a PowerPoint file ({type(e).__name__}). "
                    "Try saving it again from PowerPoint as .pptx."))
        return
    with st.expander(f"What the app took from '{label}'"):
        bullets(style.found)

    secs = deck.sections(tables, notes, charts)
    rows = [{"Include": True, "Detail": deck.FULL, "Commentary": False,
             "Slide": deck.TITLE_SLIDE + f": {company}"}]
    rows += [{"Include": s.default, "Detail": deck.FULL, "Commentary": bool(s.commentary or s.row_commentary),
              "Slide": s.name}
             for s in secs]
    sig = zlib.crc32("|".join(r["Slide"] for r in rows).encode())
    picked = st.data_editor(
        pd.DataFrame(rows), key=f"slide_pick_{sig}", hide_index=True, width="stretch",
        disabled=["Slide"],
        column_config={
            "Include": st.column_config.CheckboxColumn("Include", help="Tick to make this a slide."),
            "Commentary": st.column_config.CheckboxColumn(
                "Commentary", help="Add 4-5 bullets on what the numbers mean, written from the results in the "
                                   "style of the pitch guide. Unticked by default where there is nothing to "
                                   "say (e.g. the title slide)."),
            "Slide": st.column_config.TextColumn("Slide", help="One section of the Results tab. Scenario tables "
                                                               "show the scenario in brackets."),
            "Detail": st.column_config.SelectboxColumn("Detail", options=deck.DETAILS, required=True,
                                                       help=DETAIL_HELP)})
    st.caption(DETAIL_HELP)
    st.caption(COMMENTARY_HELP)
    chosen = [i for i, r in picked.iterrows() if r["Include"]]
    requests = []
    for i in chosen:
        detail = picked.loc[i, "Detail"] or deck.FULL
        requests.append(deck.SlideRequest(None if i == 0 else secs[i - 1], detail, bool(picked.loc[i, "Commentary"])))
    plan = slide_wishes_box(secs, company, bond)
    if plan is not None:
        requests = plan.requests
        st.caption(f"{len(requests)} slide{'s' if len(requests) != 1 else ''} from your instructions "
                   "(long sections may add a continuation slide). Clear the instructions to use the ticks again.")
    else:
        st.caption(f"{len(requests)} slide{'s' if len(requests) != 1 else ''} ticked "
                   "(long sections may add a continuation slide).")
    if st.button("Make the slides", type="primary", disabled=not requests, key="make_slides"):
        when = dt.date.today().strftime("%B %Y")
        palette = {k: (v[0], v[1]) for k, v in PALETTE.items()}
        try:
            report = []
            ss.slides_bytes = deck.build_deck(data, style, requests, palette, company, bond, when, report)
            ss.slides_name = f"{slug(company)}_slides.pptx"
            ss.slides_report = report
        except Exception as e:
            ss.pop("slides_bytes", None)
            ss.pop("slides_report", None)
            st.error(md(f"The slides could not be made ({type(e).__name__}: {e})."))
    if ss.get("slides_bytes"):
        st.download_button("Download the slides (.pptx)", data=ss.slides_bytes, key="slides_download",
                           file_name=ss.get("slides_name", "slides.pptx"),
                           mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
        rep = ss.get("slides_report") or []
        if rep:
            with st.expander("Format check: what the app checked and fixed", expanded=any("Slide " in x for x in rep)):
                bullets(rep)


def stop_results() -> None:
    review_box()
    with tab_slides:
        st.info("Slides can be made once the Results tab shows results.")
    st.stop()


with tab_results:
    head_l, head_r = st.columns([1, 6], vertical_alignment="center")
    if LOGO.exists():
        head_l.image(str(LOGO), width=110)
    head_r.title("Credit Wizard")
    st.markdown(f"### {esc(bond_title(base_terms))}")
    show_bond_picker()
    mismatch = [m.company for m in models if m.company and not ai.same_company(m.company,
                                                                               base_terms.get("company", ""))]
    if mismatch:
        st.warning(md(f"The model is for {mismatch[0]}, but the terms shown are {base_terms.get('company')}'s. "
                      "Pick the right company in the sidebar, or upload that company's model."))
    show_free_route(unread_docs)
    if review_open:
        st.info(md(f"{len(review_open)} item{'s' if len(review_open) != 1 else ''} to review: see Review at the "
                   "bottom of this tab. "
                   "The results below use the documents' values until you decide."))
    show_terms_and_sources()
    if ss.get("company_problems"):
        for p in ss.company_problems:
            st.error(md(p))
        stop_results()
    alert_slot = st.empty()
    if not models:
        for e in model_errors:
            st.error(e)
        st.info("Upload at least one of your models, or tick 'Use the XPO sample models' in the sidebar.")
        stop_results()
    try:
        terms = terms_from_dict(base_terms)
        cap = capital_structure_from_dict(edited_cap)
    except (TermsError, KeyError, ValueError, TypeError) as e:
        st.error(md(f"The terms are incomplete, so the results cannot run yet: {e}"))
        st.caption("Fix the terms file, or the debt table below.")
        debt_box(open_=True)
        stop_results()

    choice = ss.get("ebitda_choice", CREDIT)
    drsk = ss.get("drsk")
    our_ytw = ss.get("our_ytw")
    ytw = ss.get("ytw")
    opts = Options(                 # SOFR comes from the model; new-debt spreads use the standard defaults
        ebitda_choice=choice, shock_bp=0.0,
        bloomberg_ytw=(ytw / 100) if ytw is not None else None,
        default_prob=(drsk / 100) if drsk is not None else None,
        bond_ytw=(our_ytw / 100) if our_ytw is not None else None)
    try:
        result = analyze(models, terms, cap, edited_recovery, opts)
    except (ModelFormatError, ValueError, KeyError) as e:
        st.error(md(f"Could not run the analysis: {e}"))
        stop_results()

    show_alerts(alert_slot, *build_alerts(result, terms, cap))
    legend()
    export_slot = st.container()
    EXPORT["sheet"] = "EBITDA"
    show_ebitda(result)

    show_scenario_tables(terms, choice, result, after={"liquidity": debt_box})

    st.divider()
    st.header("Company-wide")
    show_refinancing(result)        # what the next maturity costs, then health, recovery and value
    show_zscore(result, edited_recovery)
    show_recovery(result, edited_recovery, terms)
    recovery_box()
    show_pricing(terms)
    show_expected_loss(result, terms)
    EXPORT["sheet"] = "Covenant terms"
    show_covenant_terms(result, terms)
    flush_cards()
    ss.export_xlsx_bytes = xl.workbook(EXPORT["tables"], PALETTE, heading=terms.company,
                                       units="Dollar amounts in $ millions, as on the screen. Colours as on the "
                                             "screen.")
    e1, e2, _ = export_slot.columns([2, 2, 3])
    page = share.html_report(EXPORT["tables"], EXPORT["notes"], EXPORT["charts"], PALETTE, terms.company,
                             bond_title(base_terms).split(": ", 1)[-1], dt.date.today().strftime("%B %d, %Y"),
                             "Dollar amounts in $ millions. Colours as in the app. Made with Credit Wizard."
                             "")
    e2.download_button(
        "Share: download a web page (.html)", key="export_html", data=page.encode("utf-8"),
        file_name=f"{slug(terms.company)}_covenant_results.html", mime="text/html",
        help="One file with every table, its colours, the commentary and any graphs switched on. Send it by email "
             "or Teams: anyone can open it in a browser (no app needed) and print it to PDF.")
    e1.download_button(
        "Download the results (Excel)", key="export_xlsx", data=ss.export_xlsx_bytes,
        file_name=f"{slug(terms.company)}_covenant_results.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        help="Every table on this tab, one sheet per scenario, plus company-wide results, covenant terms and the "
             "terms with their sources.")
    review_box()

with tab_slides:
    show_slides_tab(list(EXPORT["tables"]), dict(EXPORT["notes"]), dict(EXPORT["charts"]), base_terms.get("company") or "Company", bond_title(base_terms)
                    .split(": ", 1)[-1])
