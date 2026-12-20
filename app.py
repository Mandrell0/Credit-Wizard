"""Credit Wizard - covenant analysis results screen.

Run with:   .venv\\Scripts\\streamlit run app.py

Everything on screen lives in this one file. All the math lives in engine/;
this file only collects inputs and shows results.

Layout
  Sidebar ......... team model files, saved terms file, and the list of documents behind the terms
  Above the tabs .. company and bond, reading steps, what's missing, download buttons
  Tabs ............ Home (bond, documents, what's missing, downloads, Review, alerts); EBITDA and covenants (EBITDA, then the covenant scorecard and one box
                    per handbook category, with FCCR, covenant tests and permissions inside their boxes) |
                    Cash flow, debt capacity and liquidity (dividends and buybacks, free
                    cash flow, new debt capacity, liquidity) | Loss, recovery and value (refinancing, Altman
                    Z-score, recovery, expected loss, fair price) | Defaults | Slides and downloads. The tab bar stays pinned
                    while scrolling.
  Sidebar ......... team models; the company's deal PDFs, read one document at a time by Claude, free
                    through each person's own AI chat account; which company to show
  (inside Results) collapsed boxes to change the 10-Q debt table (under Liquidity) and the S&P recovery
                    assumptions (under Recovery)
Citations never sit on the numbers: each section has a "Sources" box in its corner.
Tables are drawn as HTML so that row names and cells can show hover tips.
"""

from __future__ import annotations

import base64
import copy
import datetime as dt
import html
import io
import json
import math
import os
import re
import statistics
import urllib.parse
import zlib
from dataclasses import replace
from pathlib import Path

import altair as alt
import openpyxl
import pandas as pd
import streamlit as st


@st.cache_resource(show_spinner=False)
def _engine_stamp() -> dict:
    """The engine version the cached results were made with; kept for the life of the server process, even when
    Streamlit reloads the engine modules itself."""
    return {}


def _fresh_engine() -> str:
    """An online copy that is updated (git push) reruns this file but keeps the engine modules it loaded before, and
    results cached by the old code: the new page then calls the old code (AttributeError). When the engine files have
    changed since they were loaded (or were loaded by a version without this check), load them again and clear the
    caches. CREDIT_KEEP_ENGINE (the tests, which load the engine themselves) turns this off."""
    import hashlib
    import sys
    if os.environ.get("CREDIT_KEEP_ENGINE"):
        return ""
    files = sorted((Path(__file__).parent / "engine").glob("*.py"))
    version = hashlib.sha1(b"".join(f.read_bytes() for f in files)).hexdigest()
    stamp = _engine_stamp()
    if stamp.get("v") != version:     # cached results may come from older engine code (a new process has none)
        st.cache_data.clear()
    stamp["v"] = version
    pkg = sys.modules.get("engine")
    if pkg is not None and getattr(pkg, "_cw_version", None) != version:
        for name in [m for m in sys.modules if m == "engine" or m.startswith("engine.")]:
            del sys.modules[name]
        st.cache_data.clear()
    return version


ENGINE_VERSION = _fresh_engine()

from engine import calculations as calc
from engine import documents as docs_engine
from engine import extraction as ai
from engine import flags
from engine import export as xl
from engine import pricing
from engine import categories as K
from engine import review as rv
from engine import model_review as mreview
from engine import segments as segs
from engine import model_compare as mcompare
from engine import guidance as guide_engine
from engine import statements as stmts
from engine import line_help
from engine import segment_build as sbuild
from engine import cost_build as cbuild
from engine import questionnaire as quest
from engine import stance
from engine import events as events_engine
from engine import credit_story as cstory
from engine import deck_standard
from engine import build_excel
from engine import rates as rates_engine
from engine import fred
from engine import eia
from engine import market
from engine import sec_statements as secst
from engine import model_fit
from engine import rate_outlook
from engine import debt_stack
from engine import model_values
from engine import keys
from engine import sec_filings
from engine import lookback
from engine import findings as findings_file
from engine import interpret
from engine import analysts
from engine import wrds_files as wf
from engine import recovery_estimate as rec_est
from engine import sec_facts
from engine import model_build as mbuild
from engine import deck_premake
from engine import peers as peers_engine
from engine import refinancing as refi_engine
from engine import assumptions as assume
from engine import maturities
from engine import saved_docs
from engine import slide_wishes as wishes
from engine import slides as deck
from engine import deck_cw
from engine import deck_full
from engine import deck_writer
from engine import deck_formats as deck_fmt
from engine import share
from engine import bonds
from engine import commentary as cm
from engine import model_checks
import engine as _engine_pkg

if ENGINE_VERSION:
    _engine_pkg._cw_version = ENGINE_VERSION     # the engine loaded now is this version
from engine import zscore as zs
from engine import zscore_industry as zind
from engine import default_history as dh, default_research as dres
from engine import recovery as rec
from engine import breach
from engine.refinancing import next_large_maturity
from engine.analysis import plain_reason
from streamlit.runtime.scriptrunner_utils.exceptions import ScriptControlException
import traceback
from engine.analysis import Options, analyze
from engine.ebitda import BASIS_LABELS, CREDIT, ISSUER, REPORTED, SUGGESTED
from engine.explain import money, pct, times
from engine.model_loader import ModelFormatError, load_team_model
from engine.recovery import RATING_LADDER, SP_SCALE, grade_range, sp_grade
from engine.sensitivity import ALL_DEBT, FLOATING
from engine.terms import TYPED_NO_QUOTE, TermsError, capital_structure_from_dict, terms_from_dict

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
/* Things for you to do: a soft gold (results keep green / yellow / red for pass, close, fail) */
.todo {background:#FFF3C4; border-left:4px solid #E0A800; border-radius:6px; padding:8px 12px; margin:0 0 12px 0;
       color:#4A3B00}
.todo a {color:#4A3B00; font-weight:700}
/* Every section: a numbered maroon title band (numbers start at 1 in each tab), the section in its own box */
[role="tabpanel"] {counter-reset: cwsec}
[role="tabpanel"] [data-testid="stHeading"] h3 {counter-increment: cwsec; background:#861F41; color:#fff;
    padding:.45rem .9rem; border-radius:6px; font-size:1.4rem; line-height:1.35; margin:.1rem 0 .35rem 0}
[role="tabpanel"] [data-testid="stHeading"] h3::before {content: counter(cwsec); display:inline-flex;
    align-items:center; justify-content:center; width:1.7rem; height:1.7rem; margin-right:.7rem; border-radius:50%;
    background:#F2C230; color:#5C1530; font-size:1rem; font-weight:700; vertical-align:.1rem}
[role="tabpanel"] [data-testid="stHeading"] h3 a {color:#fff}
/* a section's title bar runs the full width of its box, with the Sources box inside it on the right */
div[class*="st-key-sechead_"] {background:#861F41; border-radius:6px; margin:.1rem 0 .35rem 0; padding-right:.6rem}
div[class*="st-key-sechead_"] [data-testid="stHeading"] h3 {margin:0; background:none; padding:.45rem 0 .45rem .9rem;
    overflow-wrap:anywhere}
/* Streamlit pulls each heading's bottom up by 1rem: inside a title bar that would push the title out of the bar */
div[class*="st-key-sechead_"] [data-testid="stHeading"] [data-testid="stMarkdownContainer"] {margin-bottom:0}
div[class*="st-key-sechead_"] [data-testid="stHeading"] .stMarkdownBadge {white-space:nowrap; vertical-align:.2rem}
div[class*="st-key-sechead_"] [data-testid="stColumn"]:last-child [data-testid="stVerticalBlock"] {align-items:flex-end}
div[class*="st-key-sechead_"] [data-testid="stPopover"] button {background:#F2C230; color:#3D0E21;
    border:1px solid #F2C230; font-weight:600}
div[class*="st-key-sechead_"] [data-testid="stPopover"] button:hover {background:#FFD95A; border-color:#FFD95A;
    color:#3D0E21}
div[class*="st-key-sechead_"] [data-testid="stPopover"] button p {color:#3D0E21}
/* One look (maroon for structure and buttons, gold for accents and things to do) */
[data-testid="stHeading"] h1 {border-bottom:3px solid #F2C230; padding-bottom:.15rem; display:inline-block}
[data-testid="stMainBlockContainer"], .block-container {padding-top:2.6rem !important}
header[data-testid="stHeader"] {height:2.25rem !important; min-height:2.25rem !important; background:#F7F3EE !important}
header[data-testid="stHeader"] [data-testid="stToolbar"] {top:0; right:.5rem; height:2.25rem; align-items:center}
header[data-testid="stHeader"] button {transform:scale(.85)}
.st-key-cw_head [data-testid="stHorizontalBlock"] {justify-content:center; gap:.6rem}
.st-key-cw_head [data-testid="stColumn"] {flex:0 0 auto !important; width:auto !important; min-width:0 !important}
section[data-testid="stSidebar"] {background-color:#F7F3EE}
/* Streamlit's thin line down the left column's edge: none beside the top bar, where the two light bars join */
[data-testid="stSidebarResizeHandle"] {-webkit-mask-image:linear-gradient(to bottom, transparent 2.25rem, #000 2.25rem);
    mask-image:linear-gradient(to bottom, transparent 2.25rem, #000 2.25rem)}
section[data-testid="stSidebar"] h2 {color:#861F41; border-left:4px solid #F2C230; padding-left:.55rem}
.ct th {background:#F6EDF0; border-bottom:2px solid #861F41 !important; color:#3D0E21}
.card {border-top:3px solid #F2C230 !important; box-shadow:0 1px 3px rgba(0,0,0,.06)}
[data-testid="stDownloadButton"] button {background:#861F41; color:#fff; border-color:#861F41}
[data-testid="stDownloadButton"] button:hover {background:#6E1935; color:#fff; border-color:#6E1935}
[data-testid="stDownloadButton"] button p {color:#fff}
[data-testid="stBaseButton-secondary"] {border-color:rgba(134,31,65,.55); color:#861F41}
[data-testid="stBaseButton-secondary"]:hover {border-color:#861F41; color:#861F41; background:#F6EDF0}
[data-testid="stVerticalBlockBorderWrapper"] {border-radius:10px}
/* Sub-headings (a section inside a category box, a heading inside a drop-down): plain maroon text, no bar, no
   number; only the main sections of a tab get the maroon bar */
div[class*="st-key-cat_"] div[class*="st-key-sechead_"] {background:none; padding-right:0}
div[class*="st-key-cat_"] [data-testid="stHeading"] h3,
[data-testid="stExpander"] [data-testid="stHeading"] h3 {counter-increment:none; background:none; color:#861F41;
    padding:.2rem 0; font-size:1.2rem}
div[class*="st-key-cat_"] [data-testid="stHeading"] h3::before,
[data-testid="stExpander"] [data-testid="stHeading"] h3::before {content:none}
div[class*="st-key-cat_"] [data-testid="stHeading"] h3 a,
[data-testid="stExpander"] [data-testid="stHeading"] h3 a {color:#861F41}
.st-key-tab_script {display:none}
.st-key-model_tab_script {display:none}
a.tablink {font-weight:600; text-decoration:none; color:#861F41; white-space:nowrap}
a.tablink:hover {text-decoration:underline}
.anchor {position:relative; top:-8.5rem; height:0; width:0}
.wait {position:fixed; top:45%; left:50%; transform:translate(-50%,-50%); z-index:999990; max-width:460px;
       display:flex; align-items:center; gap:14px; padding:18px 22px; border-radius:10px; font-weight:600;
       background:#fff; color:#262730; border:1px solid rgba(134,31,65,.35); box-shadow:0 8px 30px rgba(0,0,0,.18)}
.wait .wheel {width:28px; height:28px; flex:none; border-radius:50%; border:3px solid rgba(242,194,48,.35);
       border-top-color:#861F41; animation:wheel .9s linear infinite}
.wait small {display:block; font-weight:400; opacity:.75}
@keyframes wheel {to {transform:rotate(360deg)}}
ul.findings {margin:4px 0 2px 0; padding-left:0; list-style:none}
ul.findings li {margin:0 0 7px 0; line-height:1.45}
ul.findings .dot {display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:8px;
        vertical-align:middle; border:1px solid rgba(0,0,0,.15)}
a.more {font-size:.85rem; white-space:nowrap}
/* the tab bar stays pinned right under the light maroon top bar (2.25rem tall) while scrolling */
.st-key-main_tabs, .st-key-model_tabs {scroll-margin-top:2.25rem}
.st-key-main_tabs [role="tablist"], .st-key-model_tabs [role="tablist"] {position:sticky; top:2.25rem;
        z-index:990; background-color:white; padding-top:4px}
.st-key-main_tabs [role="tabpanel"] [role="tablist"], .st-key-model_tabs [role="tabpanel"] [role="tablist"]
        {position:static; z-index:auto; padding-top:0}   /* tabs inside a tab (BUY/HOLD/SELL) scroll with the page */
.ct {width:100%; border-collapse:collapse; font-size:0.86rem; margin:2px 0 6px 0}
.ct th {text-align:right; padding:5px 8px; border-bottom:2px solid rgba(128,128,128,.45); font-weight:600;
        white-space:nowrap}
.ct td {text-align:right; padding:5px 8px; border-bottom:1px solid rgba(128,128,128,.22); white-space:nowrap;
        vertical-align:top}
.ct th:first-child, .ct td:first-child {text-align:left}
.ct td.lab {white-space:normal; min-width:230px; max-width:320px}
.ct tr.slim td.lab {min-width:0}
.ct td.left, .ct th.left {text-align:left; white-space:normal}
.ct tr.total td {font-weight:700; border-top:2px solid rgba(128,128,128,.45)}
.ct tr.dim td {opacity:.6}
.ct tr.wrap td {white-space:normal; font-size:.78rem; max-width:150px}
.ct tr.indent td:first-child {padding-left:22px}
.ct .pc {width:62px; font-size:.78rem; opacity:.55}
.ct .st {font-weight:600}
.ct .df {background:rgba(100,140,200,.10)}
.ct .why {text-align:left; white-space:normal; font-size:.8rem; opacity:.85; min-width:260px}
/* tables shrink a step when their box is narrow, so they always sit inside it */
[data-testid=stMarkdownContainer]:has(> table.ct) {container-type:inline-size}
@container (max-width:1240px) {table.ct {font-size:.8rem} table.ct td, table.ct th {padding:4px 5px}
    table.ct td.lab {min-width:170px} table.ct .why {min-width:200px}}
@container (max-width:1000px) {table.ct {font-size:.74rem} table.ct td, table.ct th {padding:3px 4px}
    table.ct td.lab {min-width:140px} table.ct .why {min-width:160px}}
@container (max-width:800px) {table.ct {font-size:.7rem} table.ct td, table.ct th {padding:3px 3px}
    table.ct td.lab {min-width:120px}}
@container (max-width:640px) {table.ct {display:block; overflow-x:auto}}
.fx {display:block; font-size:.74rem; opacity:.6; font-weight:400; margin-top:1px}
.ct td .fx {white-space:normal}
.tip {position:relative; cursor:help}
.tip .tt {visibility:hidden; opacity:0; transition:opacity .12s; position:absolute; z-index:9999; top:100%;
          left:0; margin-top:4px; width:max-content; max-width:330px; background:#1f2430; color:#f4f6fa;
          padding:7px 10px; border-radius:6px; font-size:.78rem; font-weight:400; line-height:1.4;
          white-space:normal; text-align:left; box-shadow:0 4px 14px rgba(0,0,0,.25)}
.tip:hover .tt {visibility:visible; opacity:1}
/* the box being hovered sits above everything after it (the next section's title no longer covers it) */
[data-testid="stVerticalBlock"] > :has(.tip:hover), [data-testid="stLayoutWrapper"]:has(.tip:hover),
.card:has(.tip:hover) {position:relative; z-index:1000}
.tip.r .tt {left:auto; right:0}
.arw {display:inline-block; font-size:.85rem; opacity:.55; padding:0 6px; margin-left:2px; color:#4a6fa5}
.g {border-bottom:1px dotted currentColor}
.note {font-size:.9rem; line-height:1.5; margin:0 0 8px 0}
.note.small {font-size:.82rem; color:rgba(49,51,63,.8)}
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
.card .cl {font-size:.78rem; color:rgba(49,51,63,.7)}
.card .cv {font-size:1.5rem; font-weight:600; line-height:1.3}
.card .cs {font-size:.76rem; opacity:.65}
.card.rep {border:1px dashed rgba(128,128,128,.6); background:rgba(128,128,128,.08); opacity:.85}
.grp {border:1px solid rgba(128,128,128,.35); border-radius:10px; padding:6px 8px 4px 8px}
.grp .gl {font-size:.74rem; text-transform:uppercase; letter-spacing:.04em; opacity:.6; padding:0 6px}
.grp .row {display:flex; gap:10px; flex-wrap:wrap}
.card.main {background:#F6EDF0; border:1px solid rgba(134,31,65,.45)}
.card.plain {background:rgba(128,128,128,.05)}
.chip {padding:2px 8px; border-radius:4px; margin-right:4px; font-size:.8rem}
.ct.findings td, .ct.findings th {vertical-align:top; text-align:left !important; white-space:normal}
.ct.findings {table-layout:fixed}
.ct.findings td, .ct.findings td.lab, .ct.findings td.wrap {min-width:0; max-width:none; overflow-wrap:break-word}
.ct.findings th:nth-child(1) {width:20%} .ct.findings th:nth-child(2) {width:12%}
.ct.findings th:nth-child(3) {width:9%} .ct.findings th:nth-child(4) {width:31%}
.ct.findings th:nth-child(5) {width:28%}
.ct.verdicts th:nth-child(1) {width:22%} .ct.verdicts th:nth-child(2) {width:10%}
.ct.verdicts th:nth-child(3) {width:14%} .ct.verdicts th:nth-child(4) {width:30%}
.ct.verdicts th:nth-child(5) {width:24%}
.ct.splits th:nth-child(1) {width:22%} .ct.splits th:nth-child(2) {width:14%}
.ct.splits th:nth-child(3) {width:22%} .ct.splits th:nth-child(4) {width:14%}
.ct.splits th:nth-child(5) {width:28%}
.ct.layout {width:100%} .ct.layout td {white-space:normal}
.ct.layout th:nth-child(1) {width:30%} .ct.layout td.num {white-space:nowrap; width:7%}
.ct.layout tr.keep td {background:rgba(46,160,67,.13)}
.ct.layout tr.keep td:first-child {font-weight:600}
.ct.layout tr.into td {background:rgba(230,160,40,.09); font-size:.92em}
.ct.layout tr.into td:first-child {padding-left:30px}
.ct.layout tr.into td:first-child::before {content:"+ "; opacity:.6}
.ct.layout tr.gone td {background:rgba(128,128,128,.10); opacity:.75}
.ct.layout td.why, .ct.layout td.mdl {text-align:left} .ct.layout td.why {width:24%} .ct.layout td.mdl {width:25%}
.ct.layout td.mdl .small {display:block; opacity:.65; font-size:.85em}
.chip {display:inline-block; padding:1px 8px; border-radius:4px; margin-right:10px; font-size:.85em}
.chip.keep {background:rgba(46,160,67,.18)} .chip.into {background:rgba(230,160,40,.16)}
.chip.gone {background:rgba(128,128,128,.16)}
.ct.howto {width:100%} .ct.howto td, .ct.howto th {white-space:normal; text-align:left}
.ct.howto th:nth-child(1) {width:22%} .ct.howto th:nth-child(2), .ct.howto th:nth-child(3) {width:25%}
.ct.howto td {vertical-align:top}
.ct.howto td.way .wd {display:block; font-size:.8em; opacity:.7; margin-top:2px}
.ct.howto td.rec {background:rgba(46,160,67,.13)}
.ct.howto .recb {display:inline-block; font-size:.68em; font-weight:700; letter-spacing:.3px; color:#1a7f37;
  border:1px solid rgba(46,160,67,.6); border-radius:9px; padding:0 6px; margin-left:6px; vertical-align:1px}
.ct.howto td.one {opacity:.55; font-style:italic}
.ct.howto td.mdl .ok {color:#1a7f37; font-weight:700}
.wyh {font-weight:600; margin:.6em 0 .1em} ul.wy {margin:0 0 .4em; font-size:.9em} ul.wy li {margin:.1em 0}
.gchk .ok {color:#1a7f37; font-weight:600} .gchk .bad {color:#c62828; font-weight:600}
.ct.howto td.mdl .small {display:block; font-size:.8em; opacity:.7; margin-top:2px}
.ct.build {width:100%} .ct.build td.lab {min-width:260px}
.ct.build th.proj, .ct.build td.proj {background:rgba(128,128,128,.06)}
.ct.build tr.input td.proj {background:rgba(70,140,220,.14)}
.ct.build tr.input td.proj.chg {font-weight:700; box-shadow:inset 0 -2px 0 rgba(230,120,30,.8)}
.ct.build tr.total td {font-weight:700; border-top:2px solid rgba(128,128,128,.45)}
.ct.build tr.sub td {font-weight:600}
.ct.build tr.growth td {font-size:.85em; opacity:.7; font-style:italic}
.ct.build tr.calc td.lab {padding-left:16px}
.ct.build .nt {display:block; font-size:.74rem; opacity:.6}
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


# ============================================================ which function (Milestone 9)
BOND_FUNCTION, MODEL_FUNCTION = "Interpret the results for the bond", "Analyze and improve the model"
SAMPLE_MODEL = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"

MODEL_PURPOSE = """**Function's Purpose:**

A credit call is only as good as the model behind it. This function puts your team's model next to the
company's own filings and management's guidance, and lists what to fix, what to combine and how to project each
line, so every actual year matches what the company reported and every projection can be defended. Each
suggestion names the tab and cells, what looks wrong and a suggested fix.
It never changes your model. **No model yet?** The Full model export tab builds a full one from the
company's filings, and the bond function can use it in place of yours.

**What it checks, tab by tab**

*Model Check and Consolidations*
- **Suggestions for your model:** Excel errors, projections that stop part-way or fall to zero, totals that do
  not link to the tabs they add up, ratios averaged over different years, and adjustments that need a label.
- **Against the 10-Ks:** five years of segment, income statement and balance sheet numbers, read from the 10-Ks
  through your AI chat with a page and quote for each, compared with your model's actual years: numbers that
  differ, rows that add up several reported lines, and reported lines the model leaves out.
- **Income statement and balance sheet, keep separate or combine:** which lines to keep on their own and which
  to fold together, following CREDIT's standard.

*Projections*
- **How to project each line:** the recommended way to project every income statement and balance sheet line
  (for example as a share of revenue, by days receivable, or from the debt schedule), and whether your model
  already does it that way.
- **Checks against management's guidance:** every projection compared with what management said on the
  earnings call, in the investor presentation and in the 10-Q: more optimistic, more cautious, no guidance,
  could not check, or in line. Hover for management's page and quote; projections with no guidance are compared
  with the company's own past years.

*Revenue build*
- Each segment's revenue built from **volume × price** where the 10-Ks give both (otherwise from the growth of
  each piece they report), started from history and management's guidance, with a sentence on what each segment
  does. Change any input, switch to the downside case or a simpler version, and hover over a line for what it
  is and how it is projected.

*Cost build*
- Each segment's costs line by line as the 10-K reports them (salaries from wage inflation and volume, other
  costs as a share of revenue), adding up to each segment's adjusted EBITDA, margin and operating ratio.
- Download the revenue and cost builds as an Excel file to bring into your model, or let the Full model export
  build them into a full model.

*Full model export*
- A full model in CREDIT's underwriting template, fitted to any US-listed company: its own 10-K lines, five years
  from its 10-Ks, the last twelve months from its latest 10-Q, a cash flow statement built from them, and five
  projected years with the reason for each (SOFR from the Fed's projections, the debt's own rates from the 10-K).
  Needs nothing uploaded: type the company's name or ticker. The bond function can use it in place of your model.
  It's still recommended to build the model yourself: the tab lists what to read first."""


DOCS_BOND = """**Interpret the results for the bond**

Needed:
- **Your model** (.xlsx), one file per scenario, e.g. Base and Downside. No model yet? Choose **Build the model
  from the company's filings** on the left: the app builds a full Base case model for you.
- **The bond's indenture**: our bond's covenants, baskets and definitions.
- **The revolving credit agreement**: the banks' covenants and the revolver's size.
- **The term loan credit agreement**, if the company has a term loan.
- **The latest 10-Q**: today's debt, cash and latest quarter.

Only for the full slide presentation (optional):
- **The 10-Ks**: the latest and the one from two years before.
- **Management's guidance**: the latest earnings call transcript, investor presentation and 10-Q."""

DOCS_MODEL = """**Analyze and improve the model**

Needed:
- **Your model** (.xlsx), for the Model Check and Projections tabs. No model yet? The Revenue build, Cost build and
  Full model export tabs work without one: the export builds the full model from the company's filings.

To compare the model with the company's numbers (optional, but most of the checks need them):
- **The 10-Ks**: the latest and the one from two years before, for five years of numbers.
- **The latest earnings call transcript**: management's guidance.
- **The latest investor presentation**: management's targets.
- **The latest 10-Q**: the newest quarter and any updated outlook."""


MODEL_STEPS = """**Follow the steps on the left-hand side:**

Saved this company before? Go straight to step 5.

1. **Your model:** upload your model file (.xlsx). No model yet? Skip it: the Revenue build, Cost build and
   Full model export tabs work from the documents alone, and the export builds the full model.
2. **The company's 10-Ks:** upload the latest 10-K and the one from two years before (.pdf), for five years of
   numbers.
3. **Management's guidance:** upload the latest earnings call transcript, investor presentation and 10-Q (.pdf).
   If one is only on a website, tick **Or paste the text instead** and paste its text.
4. **Read them with your AI chat (free):** the steps appear in the tab that needs them (the 10-Ks in **Model Check
   and Consolidations**, the guidance in **Projections**). Download each document's file, attach all of them in
   one new conversation with your AI of choice (Claude preferred) and send the message shown. The AI answers one
   file at a time, each with a copy button: paste each answer into its document's box and press **Check the
   reply**, then type "next" in the chat. Each document is read once and saved.
5. **Saved companies** (at the bottom of the left side):
   - **To load a company saved before:** pick it under **Load a company's saved documents**. Every upload box
     above fills itself with its documents, already read, in both functions, so you can skip steps 1 to 4.
     A file you upload yourself is used instead of the saved one.
   - **To save a new company:** once its documents are uploaded, open **Save my uploads for next time**, type
     the company's name and press **Save**. What your AI chat reads later is added to it on its own. Everyone
     using the app can then load it from the list.

To try the app first, tick **Use the XPO sample model**, **Use the XPO sample 10-Ks** and **Use the XPO sample
(Q3 2026 call, presentation and 10-Q)**."""


def documents_needed() -> None:
    """Both functions' documents, side by side, on the start page."""
    st.markdown("**The documents each function needs**")
    left, right = st.columns(2)
    with left.container(border=True):
        st.markdown(DOCS_MODEL)
    with right.container(border=True):
        st.markdown(DOCS_BOND)


@st.cache_data(show_spinner=False)
def review_model(data: bytes, name: str):
    return mreview.review(data, name)


def show_findings(res) -> None:
    """The suggestions, grouped, each row with hover text on what the check means and how the tab was read."""
    years = {s.name: s for s in res.sheets}

    def how_read(sheet_names: str) -> str:
        out = []
        for nm in [x.strip() for x in sheet_names.split(",")]:
            s = years.get(nm)
            if not s:
                continue
            labs = [lab for _, lab in s.years]
            proj = next((lab for c, lab in s.years if c == s.first_projected), None)
            out.append(f"On '{nm}', the years run {labs[0]} to {labs[-1]}"
                       + (f"; projections start in {proj} ({s.how_split})." if proj else
                          "; no projected years were found, so only the error check ran there."))
        return " ".join(out)

    total = len(res.findings)
    st.subheader(f"Suggestions for {res.name}")
    st.caption("The model is only read, never changed. Hover over the ▸ next to a row's name for what the check "
               "means and how that tab was read.")
    for p in res.problems:
        st.error(md(p))
    if res.problems:
        return
    if not total:
        st.success("No problems found by these checks.")
        return
    groups = [(g, d, fs) for g, d, fs in res.by_group() if fs and g != mreview.LINE[0]]
    total = sum(len(fs) for _, _, fs in groups)
    if not total:
        st.success("No problems found by these checks.")
    else:
        one = {"Errors": "error", "Projections that stop or fall to zero": "projection that stops or falls to zero",
               "Rows that do not link up": "row that does not link up",
               "Things to label or make consistent": "thing to label or make consistent"}
        counts = [f"{len(fs)} " + (one[g] if len(fs) == 1 and g in one else g[0].lower() + g[1:])
                  for g, _, fs in groups]
        note(f"{total} suggestion{'s' if total != 1 else ''}: " + "; ".join(counts) + ".")
    for g, desc, fs in groups:
        with st.expander(f"{g} ({len(fs)})", expanded=False):
            st.caption(desc)
            findings_table(fs, lambda f, d=desc: d + " " + how_read(f.sheet))


def findings_table(fs: list, hover, first: str = "Row in your model", wrong: str = "What looks wrong") -> None:
    """One table of suggestions; hover(f) is the text behind the ▸ next to each row's name."""
    head = "".join(f"<th>{h}</th>" for h in (first, "Tab", "Cells", wrong, "Suggested change"))
    arrow = "<span class='arw'>▸</span>"
    body = "".join(
        f"<tr><td class='lab'>{esc(f.row)}{tip(arrow, hover(f))}</td>"
        f"<td>{esc(f.sheet)}</td><td>{esc(f.cells)}</td><td class='wrap'>{esc(f.what)}</td>"
        f"<td class='wrap'>{esc(f.fix)}</td></tr>" for f in fs)
    st.markdown(f"<table class='ct findings'><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>",
                unsafe_allow_html=True)


SEG_CACHE = Path(os.environ.get("CREDIT_SEGMENT_CACHE") or ROOT / "segment_cache")
TENK_CACHE = ROOT / "document_cache"
SAMPLE_SEGMENTS = ROOT / "fixtures" / "segments"
TENK_STEPS = """Each 10-K is read once through your AI chat (free), then saved. **All the files go in one chat:**

1. **Download each 10-K's file** below (only its segment and statement pages, with instructions for the AI).
2. **Start one new conversation** with your AI (Claude preferred), **attach all the files**, and send the message below.
3. The AI answers **one file at a time**, each in a box with its own **copy button**. Copy the answer into that 10-K's
   box below and press **Check the reply**. Then type **next** in the chat for the next file.

Every number is looked up in its quote and every quote on its page, so nothing is used that the 10-K does not say.
If you paste a reply that holds several answers, the app picks the one for that 10-K."""


@st.cache_data(show_spinner=False)
def read_tenk(data: bytes, name: str):
    return docs_engine.load_or_read(data, name, TENK_CACHE)


@st.cache_data(show_spinner=False)
def compare_model(data: bytes, name: str, key: tuple, _history):
    """key: the readings used (so a new reading gives a new comparison)."""
    return mcompare.compare(data, _history, name)


def sample_tenks() -> list:
    """The XPO sample: the two 10-Ks as read by the app, and a checked reading of each."""
    out = []
    for p in sorted((SAMPLE_SEGMENTS / "docs").glob("*.json")):
        d = docs_engine.load(SAMPLE_SEGMENTS / "docs", p.stem)
        reply = SAMPLE_SEGMENTS / f"{Path(d.name).stem}.json" if d else None
        if d and reply.exists():
            out.append((d, json.loads(reply.read_text(encoding="utf-8"))))
    return out


def check_tenk_reply(d) -> None:
    tag = d.fingerprint[:12]
    try:
        answer = segs.parse_reply(ss.get(f"seg_paste_{tag}", ""), d.name)
    except segs.ReplyError as e:
        ss[f"seg_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"seg_err_{tag}", None)
    segs.save_reading(SEG_CACHE, d.fingerprint, answer, ss.get("seg_ai", ""))


def forget_tenk_reading(fp: str) -> None:
    (SEG_CACHE / f"{fp}.json").unlink(missing_ok=True)


def show_tenk_paste(pending: list) -> None:
    st.markdown(md(TENK_STEPS))
    st.markdown("**The message to send once, with all the files attached**")
    st.code(segs.PASTE_MESSAGE, language=None, wrap_lines=True)
    st.caption("Then, for each next file, just type: next")
    for d in pending:
        tag = d.fingerprint[:12]
        with st.container(border=True):
            st.markdown(f"**{esc(d.name)}**")
            if docs_engine.picture_only(d):
                st.warning(docs_engine.picture_only(d))
                if len(d.empty_pages) == d.page_count:
                    continue
            c1, c2 = st.columns([1, 2])
            text = segs.reading_file(d)
            c1.download_button("(1) Download this 10-K's file", text, key=f"seg_dl_{tag}", mime="text/plain",
                               file_name=f"{Path(d.name).stem}_segments_for_ai.txt")
            c1.caption(f"{len(segs.relevant_pages(d))} pages, about {len(text) // 4:,} tokens. (2) Attach it, with "
                       "the other files, in one new conversation.")
            c2.text_area("(3) Paste the AI's answer for this 10-K here", key=f"seg_paste_{tag}", height=110,
                         placeholder='The reply starts with {"company": ...')
            c2.button("Check the reply", key=f"seg_check_{tag}", on_click=check_tenk_reply, args=(d,))
            if ss.get(f"seg_err_{tag}"):
                problems, fix = ss[f"seg_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in problems)))
                c2.caption("Send this in the same chat, then paste the new answer:")
                c2.code(fix, language=None, wrap_lines=True)


def history_table(h) -> None:
    """The 10-K numbers by segment, five years, each number with its page and quote on hover."""
    head = "<th>Segment</th><th class='left'>Line</th>" + "".join(f"<th>{y}</th>" for y in h.years)
    rows = []
    for ln in h.lines:
        cells = []
        for y in h.years:
            if y not in ln.values:
                cells.append("<td></td>")
                continue
            v = ln.values[y]
            txt = f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"
            doc, page, quote = ln.sources[y]
            where = f"{doc}, p.{page}: " + '"' + quote + '"'
            cells.append(f"<td>{tip(esc(txt), where, right=True)}</td>")
        rows.append(f"<tr><td class='lab'>{esc(ln.segment)}</td><td class='left'>{esc(ln.item)}"
                    f"<span class='small'> ({esc(ln.unit)})</span></td>{''.join(cells)}</tr>")
    st.markdown(f"<table class='ct'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>",
                unsafe_allow_html=True)


def tenk_readings(ups: list, sample: bool) -> tuple:
    """(readings, pending, docs): the checked readings of the 10-Ks read so far, and those still to read."""
    readings, pending, docs = [], [], []
    if ups:
        with st.spinner("Reading the 10-Ks..."):
            docs = [read_any(u) for u in ups]
        for d in docs:
            saved = segs.load_reading(SEG_CACHE, d.fingerprint)
            if saved and saved.get("prompt_version") == segs.PROMPT_VERSION:
                readings.append(segs.check_reading(saved["answer"], d))
            else:
                pending.append(d)
    elif sample:
        readings = [segs.check_reading(a, d) for d, a in sample_tenks()]
    return readings, pending, docs


def read_any(u):
    """An uploaded PDF, read (and saved); a pasted text is already a document."""
    return u if isinstance(u, docs_engine.Document) else read_tenk(u.getvalue(), u.name)


PASTE_TYPES = {"earnings": "Earnings call transcript", "presentation": "Investor presentation", "10q": "10-Q",
               "other": "Other"}


def add_pasted(prefix: str) -> None:
    text, kind = (ss.get(f"{prefix}_ptext") or "").strip(), ss.get(f"{prefix}_ptype", "earnings")
    if len(text) < 200:
        ss[f"{prefix}_perr"] = "Paste the document's whole text first (this is too short to be a transcript)."
        return
    have = ss.setdefault(f"{prefix}_pasted", [])
    name = (ss.get(f"{prefix}_pname") or "").strip() or f"{PASTE_TYPES[kind]} (pasted)"
    if any(d.name == name for d in have):
        name = f"{name} {len(have) + 1}"
    doc = docs_engine.from_text(text, name, kind)
    if any(d.fingerprint == doc.fingerprint for d in have):
        ss[f"{prefix}_perr"] = "This text is already added."
        return
    have.append(doc)
    ss.pop(f"{prefix}_perr", None)
    ss[f"{prefix}_ptext"], ss[f"{prefix}_pname"] = "", ""


def remove_pasted(prefix: str, i: int) -> None:
    have = ss.get(f"{prefix}_pasted") or []
    if 0 <= i < len(have):
        have.pop(i)


def paste_box(prefix: str, where) -> list:
    """'Paste the text instead': for a transcript or presentation that cannot be downloaded as a PDF."""
    have = ss.setdefault(f"{prefix}_pasted", [])
    if not where.checkbox("Or paste the text instead (no PDF needed)", key=f"{prefix}_pshow") and not have:
        return []
    with where.container(border=True):
        st.caption("For an earnings call transcript or investor presentation you can only read online: select all "
                   "its text on the web page (Ctrl+A), copy it and paste it here. It is split into numbered parts "
                   "that work like pages, and every quote is checked against its part.")
        st.selectbox("What is it?", list(PASTE_TYPES), format_func=PASTE_TYPES.get, key=f"{prefix}_ptype")
        st.text_input("Name (optional)", key=f"{prefix}_pname", placeholder="e.g. XPO Q3 2026 earnings call")
        st.text_area("The text", key=f"{prefix}_ptext", height=140)
        st.button("Add the pasted text", key=f"{prefix}_padd", on_click=add_pasted, args=(prefix,))
        if ss.get(f"{prefix}_perr"):
            st.error(ss[f"{prefix}_perr"])
        for i, d in enumerate(have):
            c1, c2 = st.columns([3, 1], vertical_alignment="center")
            c1.markdown(md(f"✓ **{d.name}** ({PASTE_TYPES.get(d.doc_type, d.doc_type)}, {d.page_count} parts)"))
            c2.button("Remove", key=f"{prefix}_prm_{d.fingerprint[:10]}", on_click=remove_pasted, args=(prefix, i))
    return list(have)


# ----------------------------------------------------------------------------------------------- SEC EDGAR
EDGAR_HELP = ("Public filers only (every CREDIT bond is a 144A of an SEC filer). The app takes the latest 10-K, the "
              "10-K from two years earlier (together five years of numbers), the latest 10-Q, and the latest "
              "earnings release and investor presentation (when the company files it) straight from SEC EDGAR, "
              "with their page numbers, so nothing has to be downloaded.")


EDGAR_PREFIXES = ("mr", "slide")     # the SEC boxes for the core filings: they all share one pull


def edgar_state(prefix: str) -> dict:
    """The core filings pulled from SEC (10-Ks, latest 10-Q, earnings release, 8-Ks). One pull serves the whole app:
    every box shows it and every tab that reads the company's filings uses it."""
    core = ss.setdefault("sec_core", {})
    ss[f"{prefix}_edgar"] = core
    return core


def _set_core(got: dict) -> None:
    ss["sec_core"] = got
    for p in EDGAR_PREFIXES:
        ss[f"{p}_edgar"] = got


def sec_remember(pick) -> None:
    """The company picked in any SEC box: every other SEC box and company search starts with it."""
    if pick:
        ss["sec_ticker"] = pick[0] or pick[1]


def sec_hint(key: str, hint: str = "") -> None:
    """Fill an empty company box with the company already picked elsewhere in the app (or the hint given)."""
    if not (ss.get(key) or "").strip() and (ss.get("sec_ticker") or hint):
        ss[key] = ss.get("sec_ticker") or hint


def edgar_pull(prefix: str, pick: tuple) -> None:
    """The core filings of the company picked, read from SEC EDGAR into the app."""
    ticker, name, cik = pick
    since = sec_filings.years_back(5)
    try:
        fs = sec_filings.filings(cik, since=since)
        docs = [sec_filings.fetch_document(cik, f, ticker or name) for f in sec_filings.core(fs)]
    except (sec_filings.SecError, docs_engine.DocumentError) as e:
        _set_core({"error": str(e)})
        return
    if not docs:
        _set_core({"error": f"SEC lists no 10-K for {name} in the last five years."})
        return
    sec_remember(pick)
    try:            # the latest earnings release and investor presentation (8-K exhibits 99.x) join the 10-Q
        extra, notes = sec_filings.guidance_documents(cik, fs, ticker or name)
    except (sec_filings.SecError, docs_engine.DocumentError, ValueError) as e:
        extra, notes = [], [f"The earnings release could not be pulled ({e})."]
    _set_core({"cik": int(cik), "ticker": ticker, "name": name, "since": since,
                             "tenks": [d for d in docs if d.doc_type == "10k"],
                             "guides": [d for d in docs if d.doc_type == "10q"] + extra, "eightks": [],
                             "guide_notes": notes + ["Earnings call transcripts are not filed with SEC: upload or "
                                                     "paste them."],
                             "eight_list": [f for f in fs if f.form.startswith("8-K")]})


def edgar_box(prefix: str, where) -> dict:
    """Pull from SEC EDGAR, and the five-year look back. Returns what was pulled: {"tenks", "guides" (the 10-Q),
    "eightks", "lookback"}."""
    got = edgar_state(prefix)
    with where.container(border=True):
        st.markdown("**Or pull them from SEC EDGAR** (no download needed)")
        st.caption(EDGAR_HELP)
        if not sec_filings.agent_is_set():
            st.caption("SEC asks every app to give a name and an email: add SEC_USER_AGENT to the app's secrets "
                       "(Manage app, Settings, Secrets), e.g. SEC_USER_AGENT = \"Credit Wizard Your Name "
                       "you@school.edu\". Without it SEC may refuse.")
        sec_hint(f"{prefix}_edgar_q")
        q = st.text_input("Ticker or company name", key=f"{prefix}_edgar_q", placeholder="e.g. XPO")
        if q.strip():
            hits = sec_facts.find(q, sec_company_list())
            if not hits:
                st.caption("No SEC filer by that ticker or name.")
            else:
                pick = st.selectbox("Company", hits, format_func=lambda r: f"{r[0]}: {r[1]}",
                                    key=f"{prefix}_edgar_pick")
                if st.button("Pull the 10-Ks, the latest 10-Q and earnings release", key=f"{prefix}_edgar_go"):
                    with st.spinner("Reading the filings from SEC EDGAR: about 20 seconds the first time..."):
                        edgar_pull(prefix, pick)
                    got = edgar_state(prefix)
        if got.get("error"):
            st.error(got["error"])
        if got.get("cik"):
            st.caption(md(f"Pulled for {got.get('ticker') or got.get('name')}: used everywhere in the app that "
                          "reads the company's filings."))
        for d in got.get("tenks", []) + got.get("guides", []) + got.get("eightks", []):
            st.markdown(md(f"✓ **{d.name}** ({d.page_count} pages)"))
        for n in got.get("guide_notes", []):
            st.caption(md(n))
        if got.get("cik"):
            lookback_box(prefix, got)
    return got


def lookback_box(prefix: str, got: dict) -> None:
    """The five-year look back: the AI lists deals, refinancings, rating changes and plans with a source each, and
    picks the 8-Ks that hold the evidence; the app pulls them from SEC EDGAR."""
    eight = got.get("eight_list") or []
    with st.expander("Five-year look back: deals, refinancings, rating changes and plans", expanded=False):
        st.caption("A fast pass in your AI chat with web search on: it lists what happened since "
                   f"{got['since']}, each with a source, and picks the 8-Ks that prove it. The app then pulls those "
                   "8-Ks from SEC and gives them to the slide writer like any other filing. The AI's list is a lead, "
                   "not a fact: the slides quote the filings.")
        st.markdown("**Step 1.** Copy this into your AI of choice with web search on (Claude preferred):")
        st.code(lookback.build_prompt(got["name"], got["ticker"], got["since"], eight), language=None,
                wrap_lines=True, height=160)
        reply = st.text_area("**Step 2.** Paste the AI's reply here", key=f"{prefix}_lb_reply", height=100)
        lb = None
        if (reply or "").strip():
            try:
                lb = lookback.read_reply(reply, eight, got["since"])
            except lookback.ReplyError as e:
                st.error(str(e))
        got["lookback"] = lb
        if lb is not None:
            if lb.events:
                st.dataframe(pd.DataFrame([{"Date": e.date, "What": e.what, "Kind": e.kind, "Source": e.source,
                                            "Check": e.problem or "ok"} for e in lb.events]),
                             hide_index=True, width="stretch")
            for p_ in lb.problems:
                st.caption(p_)
        by_acc = {f.accession: f for f in eight}
        default = [a for a, _ in lb.picks] if lb and lb.picks else \
            [f.accession for f in sec_filings.credit_8ks(eight)[:6]]
        chosen = st.multiselect("**Step 3.** The 8-Ks to pull (the AI's picks, or the deal and new-debt 8-Ks "
                                "until it answers)", list(by_acc), default=[a for a in default if a in by_acc],
                                format_func=lambda a: by_acc[a].label(), max_selections=lookback.MAX_PICKS,
                                key=f"{prefix}_lb_pick_{zlib.crc32((reply or '').encode())}")
        if chosen and st.button(f"Pull the {len(chosen)} 8-K{'s' if len(chosen) != 1 else ''}",
                                key=f"{prefix}_lb_go"):
            out = []
            with st.spinner("Reading the 8-Ks from SEC EDGAR..."):
                for a in chosen:
                    try:
                        out.append(sec_filings.fetch_document(got["cik"], by_acc[a], got["ticker"] or got["name"]))
                    except (sec_filings.SecError, docs_engine.DocumentError) as e:
                        st.error(f"{by_acc[a].label()}: {e}")
            got["eightks"] = out
            st.rerun()


# ---------------------------------------------------------------- the bond function's documents from SEC
SEC_DEBT_HELP = ("The app reads the exhibit index of the company's latest 10-K (Item 15: every agreement still in "
                 "force, linked to where it was filed), and of the 10-Qs filed since, and lists each indenture and "
                 "credit agreement with its amendments. Tick the ones to read; they go through the same AI-chat "
                 "reading as uploaded files, with their printed page numbers.")


def sec_debt_state() -> dict:
    return ss.setdefault("bd_sec", {})


def sec_debt_find(pick: tuple) -> None:
    """The latest 10-K's (and later 10-Qs') debt exhibits and the latest 10-Q of the company picked."""
    ticker, name, cik = pick
    try:
        found = sec_filings.debt_documents(cik)
    except (sec_filings.SecError, ValueError) as e:
        ss["bd_sec"] = {"error": str(e)}
        return
    if found.tenk is None:
        ss["bd_sec"] = {"error": f"SEC lists no 10-K for {name}, so there is no exhibit index to read."}
        return
    ss["bd_sec"] = {"cik": int(cik), "ticker": ticker, "name": name, "list": found, "docs": [], "refs": []}
    sec_remember(pick)


def _tick_key(ex) -> str:
    return f"bd_sec_tick_{zlib.crc32(f'{ex.source}|{ex.number}|{ex.acc}|{ex.file}'.encode())}"


def sec_debt_pull(refs: list, got: dict) -> None:
    """Read each referenced filing or exhibit (saved on disk after the first time) into a document."""
    docs, notes, kept = [], [], []
    who = got.get("ticker") or got.get("name") or ""
    for ref in refs:
        try:
            docs.append(sec_filings.fetch_ref(ref, who))
            kept.append(ref)
        except (sec_filings.SecError, docs_engine.DocumentError, ValueError) as e:
            notes.append(f"Ex. {ref.get('number', ref.get('form', '?'))}: {e}")
    got.update(docs=docs, refs=kept, notes=notes)


def restore_saved_sec(got: dict) -> dict:
    """A saved company keeps which SEC documents were pulled (not the files): picking it pulls them again (from the
    copies on disk when there) and its readings come back with it. Picking another company drops them."""
    c = ss.get("saved_company")
    c = None if not c or c == NONE_SAVED else c
    if got.get("from_saved") and got["from_saved"] != c:
        got = ss["bd_sec"] = {}
    if not c or got.get("from_saved") == c or got.get("docs"):
        return got
    files = [f for f in saved(saved_docs.SEC_KIND) if f.name == saved_docs.SEC_FILE]
    rec = sec_filings.read_record(files[0].data) if files else {}
    if not rec:
        return got
    got = ss["bd_sec"] = {"cik": rec.get("cik"), "ticker": rec.get("ticker", ""), "name": rec.get("name", ""),
                          "from_saved": c}
    with st.spinner("Pulling the saved company's documents from SEC (from the copies on disk when there)..."):
        sec_debt_pull(rec["documents"], got)
    return got


def sec_debt_box() -> None:
    """Bond function, sidebar 2: the indentures, credit agreements and latest 10-Q straight from SEC EDGAR."""
    got = restore_saved_sec(sec_debt_state())
    with st.container(border=True):
        st.markdown("**Or get them from SEC** (no download needed)")
        st.caption(SEC_DEBT_HELP)
        if not sec_filings.agent_is_set():
            st.caption("SEC asks every app to give a name and an email: add SEC_USER_AGENT to the app's secrets, "
                       "e.g. SEC_USER_AGENT = \"Credit Wizard Your Name you@school.edu\". Without it SEC may refuse.")
        sec_hint("bd_sec_q", ss.get("bond_company_hint", ""))
        q = st.text_input("Ticker or company name", key="bd_sec_q", placeholder="e.g. XPO")
        if q.strip():
            hits = sec_facts.find(q, sec_company_list())
            if not hits:
                st.caption("No SEC filer by that ticker or name.")
            else:
                pick = st.selectbox("Company", hits, format_func=lambda r: f"{r[0]}: {r[1]}", key="bd_sec_pick")
                if st.button("Find the indentures and credit agreements", key="bd_sec_find"):
                    with st.spinner("Reading the 10-K's exhibit index from SEC EDGAR..."):
                        sec_debt_find(pick)
                    got = sec_debt_state()
        if got.get("error"):
            st.error(got["error"])
        found = got.get("list")
        if found:
            st.caption(md(f"From the exhibit index of the {found.tenk.label()}. Indentures, credit agreements and "
                          "their amendments are ticked."))
            refs = []
            if found.tenq is not None and st.checkbox(f"Latest 10-Q: {found.tenq.label()}", value=True,
                                                      key=f"bd_sec_tick_q_{found.tenq.acc}"):
                refs.append(sec_filings.ref_filing(found.tenq, got["cik"]))
            debt = [e for e in found.exhibits if e.debt]
            other = [e for e in found.exhibits if not e.debt]
            if not debt:
                st.caption("No indenture or credit agreement is listed in the exhibit index.")
            show_other = bool(other) and st.toggle(f"Also list the other {len(other)} exhibits 4.x and 10.x",
                                                   key="bd_sec_other")
            for e in debt + (other if show_other else []):
                where = "" if e.source.startswith("10-K") else f" [{e.source}]"
                label = e.label() + where + ("" if e.linked else " (no link: download it from SEC)")
                if st.checkbox(md(label), value=e.debt and e.linked, key=_tick_key(e), disabled=not e.linked,
                               help=e.description):
                    refs.append(sec_filings.ref_exhibit(e))
            if st.button(f"Pull the {len(refs)} ticked document{'s' if len(refs) != 1 else ''}", key="bd_sec_go",
                         disabled=not refs, type="primary"):
                with st.spinner("Reading the documents from SEC EDGAR (big agreements take a few seconds each "
                                "the first time)..."):
                    sec_debt_pull(refs, got)
                got.pop("from_saved", None)
        for d in got.get("docs", []):
            unit = "parts" if sec_filings.PARTS_NOTE in d.name else "pages"
            st.markdown(md(f"✓ **{d.name}** ({d.type_label}, {d.page_count} {unit})"))
        if got.get("from_saved") and got.get("docs"):
            st.caption(md(f"Pulled again for the saved company {got['from_saved']}."))
        for n in got.get("notes", []):
            st.warning(md(n))


def saved_sec_summary() -> str:
    """What the picked saved company pulled from SEC, in a few words."""
    files = [f for f in saved(saved_docs.SEC_KIND) if f.name == saved_docs.SEC_FILE]
    rec = sec_filings.read_record(files[0].data) if files else {}
    n = len(rec.get("documents", []))
    return f"{n} document{'s' if n != 1 else ''} of {rec.get('ticker') or rec.get('name') or 'the company'}" if rec \
        else "none"


def sec_debt_documents() -> list:
    """The documents pulled from SEC in the bond function's sidebar (they join the uploaded ones)."""
    return list(sec_debt_state().get("docs") or [])


def with_outlook(guides: list, tenks: list, sample: bool = False) -> list:
    """The newest 10-K joins the guidance documents, so the forward-looking checks also read management's outlook in
    its MD&A (only the MD&A pages are read; earnings calls stay where they are)."""
    if not tenks or (sample and not guides):
        return guides
    docs = [read_any(u) for u in tenks]
    newest = max(docs, key=lambda d: d.date or "")
    if any(getattr(g, "fingerprint", None) == newest.fingerprint for g in guides):
        return guides
    return list(guides) + [newest]


def guidance_readings(ups: list, sample: bool) -> tuple:
    """([(document, guidance items)], pending, docs) for the guidance documents read so far (uploaded PDFs and
    pasted texts)."""
    lists, pending, docs = [], [], []
    if ups:
        with st.spinner("Reading the documents..."):
            docs = [read_any(u) for u in ups]
        for d in docs:
            saved = guide_engine.load_reading(SEG_CACHE, d.fingerprint)
            if saved and saved.get("prompt_version") == guide_engine.PROMPT_VERSION:
                lists.append((d, guide_engine.check_reading(saved["answer"], d)))
            else:
                pending.append(d)
    elif sample:
        lists = [(d, guide_engine.check_reading(a, d)) for d, a in sample_guidance()]
    return lists, pending, docs


def tenk_result(data: bytes, name: str, ups: list, sample: bool):
    """(history, comparison, readings) as the 10-K section works them out, without showing anything; or None."""
    readings, _, _ = tenk_readings(ups, sample)
    if not readings:
        return None
    h = segs.combine(readings)
    key = tuple(sorted((rd.document, len(rd.items)) for rd in readings))
    res = compare_model(data, name, key, h)
    return (h, res, readings) if not res.problems else None


def show_tenk_section(data: bytes, name: str, ups: list, sample: bool):
    """The comparison with the 10-Ks. Returns (history, comparison, readings) for the later sections, or None."""
    st.subheader("Against the 10-Ks")
    readings, pending, docs = tenk_readings(ups, sample)
    if not ups and not sample:
        st.info("Upload the company's 10-Ks on the left (the latest and the one from two years earlier give five "
                "years) to compare your model's actual years with them.")
        sec_pull_here("tenk_cmp", "the latest 10-K and the one from two years earlier, for the comparison.")
        return None
    for rd in readings:
        bad = rd.unverified
        n_st = sum(it.kind in segs.STATEMENT_KINDS for it in rd.items)
        what = f"{len(rd.items) - n_st} segment lines and {n_st} income statement and balance sheet lines read"
        line = (f"{rd.document}: {what}, every number found in its quote and every quote on its page." if not bad
                else f"{rd.document}: {what}; {len(bad)} left out because their quote or number could not be found "
                     "in the 10-K.")
        if not bad and not ups:
            continue                          # all checked: nothing to say
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        with c1:
            if bad:
                note(line, small=True)
            else:
                st.caption(rd.document)
        if ups:
            fp = next(d.fingerprint for d in docs if d.name == rd.document)
            c2.button("Read again", key=f"seg_again_{fp[:12]}", on_click=forget_tenk_reading, args=(fp,),
                      help="Forget the saved reading of this 10-K and read it again through your AI chat.")
    if pending:
        show_tenk_paste(pending)
        if not readings:
            return None
        note("The comparison below uses only the 10-Ks read so far.", small=True)
    h = segs.combine(readings)
    if h.unverified:
        with st.expander(f"Left out: {len(h.unverified)} lines whose quote or number was not found"):
            st.markdown(md("\n".join(f"- {x}" for x in h.unverified)))
    key = tuple(sorted((rd.document, len(rd.items)) for rd in readings))
    with st.spinner("Comparing the model with the 10-Ks..."):
        res = compare_model(data, name, key, h)
    for p in res.problems:
        st.warning(md(p))
    # only what needs a change or a decision: errors (actual years that differ) and questions (10-K lines the
    # model does not use). Matches, rows that add up correctly and rounding are counted, not listed.
    def fine(f) -> bool:
        return f.fix.startswith(("Nothing to change", "Small, and only rounding"))

    keep = [(g, d, [f for f in fs if not fine(f)]) for g, d, fs in res.by_group()]
    keep = [(g, d, fs) for g, d, fs in keep if fs]
    ok = [f for f in res.findings if fine(f)]
    n_match = sum(f.group == mcompare.MATCHES[0] for f in res.findings)
    n_built = sum(f.group == mcompare.BUILT[0] for f in res.findings)
    n_round = sum(f.fix.startswith("Small, and only rounding") for f in res.findings)
    units = {u for u in res.units.values()}
    if not keep:
        st.success("Nothing to change: every actual year matches the 10-K.")
    else:
        n_err = sum(len(fs) for g, _, fs in keep if g != mcompare.MISSING[0])
        n_q = sum(len(fs) for g, _, fs in keep if g == mcompare.MISSING[0])
        note("; ".join(x for x in (f"{n_err} to fix" if n_err else "", f"{n_q} question{'s' if n_q != 1 else ''}"
                                   if n_q else "") if x) + ".")
    if ok:
        st.caption(f"Fine and not listed: {n_match} rows match the 10-K, {n_built} add up several 10-K lines "
                   f"correctly" + (f", {n_round} differ only by rounding" if n_round else "") +
                   ". Rows are matched by their numbers, not their names"
                   + (f" ({'; '.join(sorted(units))})" if units else "") + ". Hover over a ▸ or a number for the "
                   "10-K's page and quote.")
    for g, desc, fs in keep:
        title = {mcompare.DIFFERS[0]: "To fix: " + g[0].lower() + g[1:],
                 mcompare.MISSING[0]: "Questions: " + g[0].lower() + g[1:]}.get(g, g)
        with st.expander(f"{title} ({len(fs)})", expanded=False):
            st.caption(desc)
            first = "10-K line" if g == mcompare.MISSING[0] else "Row in your model"
            findings_table(fs, lambda f, d=desc: d + (" From " + f.source if f.source else ""), first,
                           "What the check found")
    with st.expander(f"The 10-K numbers by segment ({h.years[0]}-{h.years[-1]}, {h.units})" if h.years else
                     "The 10-K numbers by segment"):
        st.caption("Where two 10-Ks give the same year, the newer one is used.")
        history_table(h)
    return (h, res, readings) if not res.problems else None


STATEMENT_NOTE = """**How the calls are made.** Keep a line separate if it is big (about 5% of revenue, or of total
assets, or more), if its share of revenue moves from year to year, or if a lender needs it on its own: revenue, D&A,
interest, tax, cash, every kind of debt, leases, and the working-capital lines (receivables, payables, inventory).
Add the rest into a related line: small costs that follow revenue, the one-offs (restructuring, transaction costs,
impairments, legal matters) into one special-items line, goodwill with intangibles, and the equity lines. A lean
model is easier to check and to explain."""

LEGEND = ("<span class='chip keep'>Keep as its own line</span><span class='chip into'>+ Add into the line above"
          "</span><span class='chip gone'>Leave out of the projections</span>")


@st.cache_data(show_spinner=False)
def statement_layout(data: bytes, name: str, key: tuple, _readings):
    """key: the readings used. Returns (statements, groups)."""
    st_ = stmts.collect(_readings)
    return st_, stmts.layout(st_, data)


def _num(v) -> str:
    return "–" if not v else (f"({abs(v):,.0f})" if v < 0 else f"{v:,.0f}")


def _model_cell(text: str) -> str:
    """'Its own row ✓ ('Financial model input' row 18, Revenue)' -> the verdict, with the row in small type."""
    m = re.match(r"(.*?) \(('[^']*' row \d+.*)\)$", text or "")
    return f"{esc(m.group(1))}<span class='small'>{esc(m.group(2))}</span>" if m else esc(text or "")


def _named(name: str, role: str) -> str:
    """A line's name, underlined with dots; hovering explains what the line is."""
    return tip(f"<span class='g'>{esc(name)}</span>", line_help.explain(name, role))


def layout_table(groups: list, years: list) -> None:
    """The statement as the model should have it: kept lines in green, the lines to add into them indented below,
    lines to leave out in grey. Every 10-K number has its page and quote on hover."""
    head = ("<th>Line in the model</th>" + "".join(f"<th>{y}</th>" for y in years) +
            "<th class='left'>Why</th><th class='left'>Your model now</th>")
    arrow = "<span class='arw'>▸</span>"
    rows = []

    def cells(ln):
        out = []
        for y in years:
            if y not in ln.values:
                out.append("<td class='num'></td>")
                continue
            doc, page, quote = ln.sources[y]
            out.append(f"<td class='num'>{tip(esc(_num(ln.values[y])), f'{doc}, p.{page}: ' + chr(34) + quote + chr(34), right=True)}</td>")
        return "".join(out)

    for g in groups:
        why = esc(g.why[0].upper() + g.why[1:]) + "."
        if g.kind == stmts.COMBINED:
            total = g.values()
            nums = "".join(f"<td class='num'>{_num(total.get(y))}</td>" for y in years)
            rows.append(f"<tr class='keep'><td>{_named(g.name, g.role)}</td>{nums}<td class='why'>{why}</td>"
                        f"<td class='mdl'>{_model_cell(g.model)}</td></tr>")
            for ln, c in g.members:
                label = ln.item + (" (as reported)" if ln is g.members[0][0] and not g.new_name else "")
                small = "" if (ln is g.members[0][0] and not g.new_name) else esc(c.size)
                named = _named(ln.item, ln.role) + (esc(label[len(ln.item):]) if label != ln.item else "")
                rows.append(f"<tr class='into'><td>{named}{tip(arrow, 'From ' + c.source)}</td>{cells(ln)}"
                            f"<td class='why'>{small}</td><td class='mdl'>{_model_cell(g.notes.get(ln.item, ''))}</td></tr>")
        else:
            ln, c = g.members[0]
            cls = "keep" if g.kind == stmts.KEEP else "gone"
            rows.append(f"<tr class='{cls}'><td>{_named(ln.item, ln.role)}{tip(arrow, 'From ' + c.source)}</td>"
                        f"{cells(ln)}"
                        f"<td class='why'>{why}</td><td class='mdl'>{_model_cell(g.model)}</td></tr>")
    st.markdown(f"<table class='ct layout'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>",
                unsafe_allow_html=True)


def _way_cell(way: str, recommended: bool, why: str) -> str:
    name, words = stmts.W.WAY[way]
    inner = f"<b>{esc(name)}</b>" + ("<span class='recb'>RECOMMENDED</span>" if recommended else "")
    if recommended:
        inner = tip(f"<span class='g'>{inner}</span>", "Why: " + why, right=True)
    return f"<td class='way{' rec' if recommended else ''}'>{inner}<span class='wd'>{tab_links(esc(words))}</span></td>"


BUILD_TABS = ("Revenue build", "Cost build")
PB_TAB = "Projection building"
EXPORT_TAB = "Full model export"
MODEL_TABS = ("Model Check and Consolidations", "Projections", *BUILD_TABS, PB_TAB, EXPORT_TAB)


def tab_links(html_: str) -> str:
    """'the Revenue build tab' becomes a link that opens that tab (MODEL_TAB_SCRIPT), with no reload."""
    for t in MODEL_TABS:
        html_ = html_.replace(f"the {t} tab", f"<a class='tablink' href='#tab-{t.replace(' ', '-')}' "
                                              f"target='_self'>the {t} tab ↗</a>")
    return html_


def _your_model(g) -> str:
    if g.kind == stmts.LEAVE:
        return "<td class='mdl'>–</td>"
    if g.read is None or not g.read.text:
        return "<td class='mdl'><span class='small'>No projected years found for this row</span></td>"
    m = re.match(r"(.*?) \(('[^']*' row \d+.*)\)$", g.read.text)
    text = (f"{esc(m.group(1))}<span class='small'>{esc(m.group(2))}</span>" if m else esc(g.read.text))
    mark = ("<span class='ok'> ✓</span>" if g.fit == "best" else
            "<span class='small'>the other way: fine, the recommended one is better</span>" if g.fit == "other" and
            g.ways.recommended == "accurate" else
            "<span class='small'>the more detailed way: fine</span>" if g.fit == "other" else "")
    return f"<td class='mdl'>{text}{mark}</td>"


def howto_table(groups: list) -> None:
    """Each line's simple and more accurate way to project it (from CREDIT's models), the recommended one
    highlighted with the reason on hover, and what the team's model does now."""
    rows = []
    for g in groups:
        w = g.ways
        if w is None:
            continue
        simple = _way_cell(w.simple, w.recommended == "simple", w.why)
        accurate = (_way_cell(w.accurate, w.recommended == "accurate", w.why) if w.accurate else
                    "<td class='one'>One way only</td>")
        rows.append(f"<tr><td class='lab'>{_named(g.name, g.role)}</td>{simple}{accurate}{_your_model(g)}</tr>")
    st.markdown("<table class='ct howto'><thead><tr><th>Line in the model</th><th>Simple</th>"
                "<th>More accurate</th><th>Your model now</th></tr></thead>"
                f"<tbody>{''.join(rows)}</tbody></table>", unsafe_allow_html=True)


def show_statement_section(data: bytes, name: str, got, part: str = "layout") -> None:
    """part "layout": which lines to keep separate or combine (Model Check and Consolidations tab); "howto": how to
    project each line (Projections tab)."""
    howto = part == "howto"
    st.subheader("How to project each line" if howto else
                 "Income statement and balance sheet: keep separate or combine")
    if got is None:
        st.info(("This needs the 10-K readings in the Model Check and Consolidations tab first" if howto else
                 "This needs the 10-K readings above first") + ": the income statement and balance sheet are read "
                "from the same 10-K files.")
        return
    readings = got[2]
    if not any(it.kind in segs.STATEMENT_KINDS and it.checked for rd in readings for it in rd.items):
        st.info("The 10-K readings have no income statement or balance sheet lines. Press **Read again** next to a "
                "10-K above and read it with the new file: it now includes those pages.")
        return
    key = tuple(sorted((rd.document, len(rd.items)) for rd in readings))
    with st.spinner("Comparing the statements with the model..."):
        st_, groups = statement_layout(data, name, key, readings)
    if howto:
        st.caption("The ways CREDIT's models use (XPO, SM Energy and the 2026 template). Hover over RECOMMENDED for "
                   "why. Your model now: what its formula does in its first projected year.")
        for title, statement in (("Income statement", stmts.IS), ("Balance sheet", stmts.BS)):
            gs = [g for g in groups if g.statement == statement]
            if gs:
                with st.container(border=True):
                    judged = [g for g in gs if g.ways and g.read and g.read.text]
                    best = sum(g.fit == "best" for g in judged)
                    st.markdown(f"**{title}**")
                    st.caption(f"Your model already projects {best} of {len(judged)} lines the recommended way.")
                    howto_table(gs)
        return
    for p in st_.problems:
        st.warning(md(p))
    todo = [g for g in groups if not g.agrees]
    note(f"{len(groups) - len(todo)} of {len(groups)} lines already set up the suggested way"
         + (f"; {len(todo)} to look at: " + ", ".join(g.name for g in todo) + "." if todo else ".")
         + " " + " ".join(st_.checks))
    with st.expander("How the calls are made"):
        st.markdown(md(STATEMENT_NOTE))
    st.markdown(LEGEND, unsafe_allow_html=True)
    st.caption(f"Numbers in {st_.units}. Hover over a line's name for what it is, and over a ▸ or a number for "
               "the 10-K's page and quote. A line is in your model when a row has its numbers, alone or added up.")
    for title, statement in (("Income statement", stmts.IS), ("Balance sheet", stmts.BS)):
        gs = [g for g in groups if g.statement == statement]
        if not gs:
            continue
        lines = st_.of(statement)
        years = [y for y in st_.years if any(y in x.values for x in lines)][-3:]
        n = sum(not g.agrees for g in gs)
        with st.expander(f"{title} ({len(gs)} lines in the model" + (f", {n} to look at)" if n else ")"),
                         expanded=False):
            layout_table(gs, years)
    st.caption(tab_links("How to project each line is in the Projections tab."), unsafe_allow_html=True)


SAMPLE_GUIDANCE = ROOT / "fixtures" / "guidance"
GUIDE_STEPS = """Each document is read once through your AI chat (free), then saved. **All the files go in one chat:**

1. **Download each document's file** below (only the pages where management talks about the future, with
   instructions for the AI).
2. **Start one new conversation** with your AI (Claude preferred), **attach all the files**, and send the message below.
3. The AI answers **one file at a time**, each in a box with its own **copy button**. Copy the answer into that
   document's box below and press **Check the reply**. Then type **next** in the chat for the next file.

Every number is looked up in its quote and every quote on its page. If you paste a reply that holds several
answers, the app picks the one for that document."""


def sample_guidance() -> list:
    out = []
    for p in sorted((SAMPLE_GUIDANCE / "docs").glob("*.json")):
        d = docs_engine.load(SAMPLE_GUIDANCE / "docs", p.stem)
        reply = SAMPLE_GUIDANCE / f"{Path(d.name).stem}.json" if d else None
        if d and reply.exists():
            out.append((d, json.loads(reply.read_text(encoding="utf-8"))))
    return out


def check_guide_reply(d) -> None:
    tag = d.fingerprint[:12]
    try:
        answer = guide_engine.parse_reply(ss.get(f"gd_paste_{tag}", ""), d.name)
    except segs.ReplyError as e:
        ss[f"gd_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"gd_err_{tag}", None)
    guide_engine.save_reading(SEG_CACHE, d.fingerprint, answer, ss.get("seg_ai", ""))


def show_guide_paste(pending: list) -> None:
    st.markdown(md(GUIDE_STEPS))
    st.markdown("**The message to send once, with all the files attached**")
    st.code(guide_engine.PASTE_MESSAGE, language=None, wrap_lines=True)
    st.caption("Then, for each next file, just type: next")
    for d in pending:
        tag = d.fingerprint[:12]
        with st.container(border=True):
            st.markdown(f"**{esc(d.name)}** ({esc(d.type_label)})")
            if docs_engine.picture_only(d):
                st.warning(docs_engine.picture_only(d))
                if len(d.empty_pages) == d.page_count:
                    continue
            c1, c2 = st.columns([1, 2])
            text = guide_engine.reading_file(d)
            c1.download_button("(1) Download this document's file", text, key=f"gd_dl_{tag}", mime="text/plain",
                               file_name=f"{Path(d.name).stem}_guidance_for_ai.txt")
            c1.caption(f"{len(guide_engine.relevant_pages(d))} pages, about {len(text) // 4:,} tokens. (2) Attach it, "
                       "with the other files, in one new conversation.")
            c2.text_area("(3) Paste the AI's answer for this document here", key=f"gd_paste_{tag}", height=110,
                         placeholder='The reply starts with {"company": ...')
            c2.button("Check the reply", key=f"gd_check_{tag}", on_click=check_guide_reply, args=(d,))
            if ss.get(f"gd_err_{tag}"):
                problems, fix = ss[f"gd_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in problems)))
                c2.caption("Send this in the same chat, then paste the new answer:")
                c2.code(fix, language=None, wrap_lines=True)


@st.cache_data(show_spinner=False)
def check_assumptions(data: bytes, name: str, key: tuple, _guides, _history, _comparison, _findings):
    """key: the readings used (so a new reading gives new verdicts)."""
    return assume.check(data, _guides, _history, _comparison, _findings)


def verdict_table(vs: list) -> None:
    head = "".join(f"<th>{h}</th>" for h in ("Projection", "Model", "Guidance", "What the check found",
                                              "Suggested change"))
    arrow = "<span class='arw'>▸</span>"
    rows = []
    for v in vs:
        hover = (("From " + v.source) if v.source else "No guidance from management on this.") + (
            f" In your model: {v.sheet}." if v.sheet else "") + (f" How the model's number is worked out: {v.how}"
                                                                 if getattr(v, "how", "") else "")
        rows.append(f"<tr><td class='lab'>{esc(v.projection)}{tip(arrow, hover)}</td><td>{esc(v.model)}</td>"
                    f"<td class='wrap'>{esc(v.guidance)}</td><td class='wrap'>{esc(v.what)}</td>"
                    f"<td class='wrap'>{esc(v.fix)}</td></tr>")
    st.markdown(f"<table class='ct findings verdicts'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}"
                "</tbody></table>", unsafe_allow_html=True)


def show_guidance_section(data: bytes, name: str, got, review_res, ups: list, sample: bool) -> None:
    st.header("Checks Against Management's Guidance")
    st.caption("Every projection gets one verdict: in line with what management has said, more optimistic or more "
               "cautious than management, or no guidance (then it is compared with the company's own past years).")
    if got is None:
        st.info("This needs the 10-K comparison in the Model Check and Consolidations tab first: it tells the app "
                "which row of your model is which "
                "line (revenue, costs, segment profit), so each projection is checked against the right guidance.")
        return
    h, comp = got[:2]
    lists, pending, docs = guidance_readings(ups, sample)
    if not ups and not sample:
        st.info("Upload the latest earnings call transcript, investor presentation and 10-Q on the left to check "
                "your projections against management's guidance. Until then, the projections are only compared "
                "with the company's past years:")
        sec_pull_here("guide_cmp", "the latest 10-Q and earnings release (the call transcript isn't filed with SEC, "
                                   "so upload or paste it).")
    for d, items in lists:
        bad = [g for g in items if not g.checked]
        if not bad and not ups:
            continue                          # all checked: nothing to say
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        with c1:
            if bad:
                note(f"{d.name}: {len(bad)} pieces of guidance left out because their quote or number could not be "
                     "found.", small=True)
            else:
                st.caption(d.name)
        if ups:
            c2.button("Read again", key=f"gd_again_{d.fingerprint[:12]}", on_click=guide_engine.forget_reading,
                      args=(SEG_CACHE, d.fingerprint),
                      help="Forget the saved reading of this document and read it again through your AI chat.")
    if pending:
        show_guide_paste(pending)
        if lists:
            note("The verdicts below use only the documents read so far.", small=True)
    guides = guide_engine.combine([items for _, items in lists])
    left_out = [g for g in guides if not g.checked]
    if left_out:
        with st.expander(f"Left out: {len(left_out)} pieces of guidance whose quote or number was not found"):
            st.markdown(md("\n".join(f"- {g.about or g.name} ({g.sources[0]['document'] if g.sources else ''}): "
                                       f"{g.problem}" for g in left_out)))
    key = tuple(sorted((d.name, len(items)) for d, items in lists)) + (len(h.lines),)
    with st.spinner("Checking the projections..."):
        vs = check_assumptions(data, name, key, guides, h, comp, review_res.findings)
    if not vs:
        st.success("Nothing to check yet.")
        return
    st.caption("Hover over the ▸ next to a projection for management's page and quote. Where the model has no row "
               "for a number (e.g. a segment's operating ratio), the app works it out from the rows the 10-K "
               "comparison matched, and says how.")
    for g, desc in assume.GROUPS:
        group = [v for v in vs if v.group == g]
        if not group:
            continue
        with st.expander(f"{g} ({len(group)})", expanded=False):
            st.caption(desc)
            verdict_table(group)


SEG_INTRO = """Each segment's revenue is **volume × price** where the 10-Ks give both (the app finds the pair that
matches reported revenue every year), otherwise the growth of each piece the 10-Ks report (e.g. by country).
**Light blue rows are inputs**, started from history and management's guidance: change them under each segment.
Hover over a line's name for what it is and how it is projected."""


NO_GUIDANCE = ("No guidance read yet, so the starting projections follow history only. Add management's "
               "documents under 3. on the left to aim them at its guidance.")
SIMPLE_REV = ("Simple version: still volume × price, with fewer inputs: one volume per segment (e.g. pounds per day "
              "instead of shipments per day × weight per shipment); a segment built from pieces with no volumes (e.g. "
              "countries) grows at one rate.")
SIMPLE_COST = ("Simple version: the big costs as in the detailed version; the lines under 3% of revenue in every year "
               "are added into one \"Other costs (smaller items)\" line, and corporate is one line.")


@st.cache_data(show_spinner=False)
def _segment_raw(key: tuple, _history, _guides, simple: bool = False, case: str = "base"):
    """key: the readings used. The app's starting projections (a fresh copy every time)."""
    a = sbuild.build(_history, _guides, simple=simple)
    return sbuild.downside(a) if case == "downside" else a


def segment_analysis(key: tuple, _history, _guides, simple: bool = False, case: str = "base"):
    """The Revenue build's starting projections: the app's own, with the Projection building answers on top (the
    downside made from the answered base case)."""
    pb = pb_context(key, _history, _guides)
    if pb is None:
        return _segment_raw(key, _history, _guides, simple, case)
    qs, ans, eff = pb
    a = _segment_raw(key, _history, _guides, simple, "base")
    quest.apply_revenue(a, qs, ans)
    if eff is not None:
        events_engine.apply_builds(a, None, eff)
    if case != "downside":
        return a
    d = sbuild.downside(a)
    quest.downside_revenue(d, a, qs, ans)
    return d


def cost_analysis(key: tuple, _history, _guides, rsimple: bool = False, csimple: bool = False, case: str = "base"):
    """The Cost build's starting projections, on the Revenue build of the same case (answers included)."""
    pb = pb_context(key, _history, _guides)
    if pb is None:
        return _cost_raw(key, _history, _guides, rsimple, csimple, case)
    qs, ans, eff = pb
    a = segment_analysis(key, _history, _guides, rsimple, "base")
    c = cbuild.build(_history, a, _guides, simple=csimple)
    quest.apply_costs(c, qs, ans)
    if eff is not None:
        events_engine.apply_builds(a, c, eff)
    cbuild.compute(c, a)
    if case != "downside":
        return c
    da = segment_analysis(key, _history, _guides, rsimple, "downside")
    dc = cbuild.downside(c, da)
    quest.downside_costs(dc, c, qs, ans)
    cbuild.compute(dc, da)
    return dc


@st.cache_data(show_spinner=False)
def _cost_raw(key: tuple, _history, _guides, rsimple: bool = False, csimple: bool = False, case: str = "base"):
    """key: the readings used. The app's starting cost build, on the starting revenue build of the same case."""
    a = sbuild.build(_history, _guides, simple=rsimple)
    c = cbuild.build(_history, a, _guides, simple=csimple)
    return cbuild.downside(c, sbuild.downside(a)) if case == "downside" else c


def _sync_case(src: str) -> None:
    """One downside switch for both build tabs: turning it on in one turns it on in the other."""
    ss["downside"] = ss[src]
    for k in ("down_rev", "down_cost"):
        ss[k] = ss[src]


def build_switches(which: str) -> tuple:
    """(case, simple) for a build tab, from its two switches."""
    ss.setdefault(f"down_{which}", bool(ss.get("downside")))
    c1, c2 = st.columns(2)
    c1.toggle("Downside case", key=f"down_{which}", on_change=_sync_case, args=(f"down_{which}",),
              help="A recession like the one in CREDIT's XPO model: the first year as in the base case, a three-year "
                   "downturn sized from the company's worst year in the 10-Ks (harsher at the trough), then back to "
                   "the base case. Turns on in both build tabs.")
    c2.toggle("Simple version", key=f"simple_{which}",
              help=SIMPLE_REV if which == "rev" else SIMPLE_COST)
    return ("downside" if ss.get(f"down_{which}") else "base"), bool(ss.get(f"simple_{which}"))


def why_numbers(s, edits: dict, case: str) -> None:
    """Every input of a segment, year by year: why the app chose each number (years with the same reason together)."""
    with st.expander("Why these numbers" + (" (downside case)" if case == "downside" else "")):
        parts = []
        for i in s.inputs:
            items = "".join(f"<li><b>{esc(ys)}</b> ({esc(v)}): {esc(t)}</li>"
                            for ys, v, t in sbuild.explain(i, edits.get(i.key)))
            parts.append(f"<p class='wyh'>{esc(i.name)}</p><ul class='wy'>{items}</ul>")
        st.markdown("".join(parts), unsafe_allow_html=True)


_fmt = sbuild.cell_text


def segment_about(h, name: str) -> None:
    """One sentence on what the segment does, as read from the 10-K (its quote was found on its page)."""
    text = next((t for k, t in (getattr(h, "descriptions", None) or {}).items() if segs._key(k) == segs._key(name)),
                "")
    if text:
        st.markdown(f"<div class='note small'><b>What it does:</b> {esc(text)}</div>", unsafe_allow_html=True)


def build_table(a, s, edits: dict) -> None:
    """One segment's build: actual years, then projected years (shaded); inputs light blue; changed inputs marked."""
    head = "<th>Line</th>" + "".join(f"<th>{y}</th>" for y in a.actual) + "".join(
        f"<th class='proj'>{y}E</th>" for y in a.projected)
    by = {i.key: i for i in s.inputs}
    rows = []
    for r in s.rows:
        i = by.get(r.input_key)
        seg = "" if s.name == "All" else s.name
        hover = line_help.explain_build(r.name, seg, r.unit) + (f" How it is projected: {i.why}" if i and i.why
                                                                 else "")
        name = tip(f"<span class='g'>{esc(r.name)}</span>", hover) if hover.strip() else esc(r.name)
        unit = esc(sbuild.unit_label(r, a.units))
        note_ = f"<span class='nt'>{esc(r.note)}</span>" if r.note else ""
        cells = "".join(f"<td>{_fmt(r.values.get(y), r.unit, r.kind, a.units)}</td>" for y in a.actual)
        for y in a.projected:
            chg = " chg" if i and y in edits.get(i.key, {}) else ""
            cells += f"<td class='proj{chg}'>{_fmt(r.values.get(y), r.unit, r.kind, a.units)}</td>"
        rows.append(f"<tr class='{r.kind}'><td class='lab'>{name}<span class='small'>{unit}</span>{note_}</td>"
                    f"{cells}</tr>")
    st.markdown(f"<table class='ct build'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>",
                unsafe_allow_html=True)


def _show(i, v: float) -> float:
    """An input as typed in the table: growth and shares in %, levels as they are."""
    return round(v * 100, 2) if (i.mode == sbuild.GROWTH or i.pct) else round(v, 2)


def _seg_tag(name: str) -> str:
    return f"{zlib.crc32(name.encode('utf-8')):08x}"


def reset_segment(tag: str) -> None:
    ss[f"sb_ver_{tag}"] = ss.get(f"sb_ver_{tag}", 0) + 1


def segment_editor(a, s, prefix: str = "") -> dict:
    """The inputs of one segment, projected years only, as an editable table. Returns {input key: {year: value}} for
    the cells the user changed."""
    tag = prefix + _seg_tag(s.name)
    rows = {i.label(): {str(y): _show(i, i.values[y]) for y in a.projected} for i in s.inputs}
    df = pd.DataFrame.from_dict(rows, orient="index")
    cfg = {str(y): st.column_config.NumberColumn(f"{y}E", format="%.2f", step=0.1) for y in a.projected}
    got = st.data_editor(df, key=f"sb_ed_{tag}_{ss.get(f'sb_ver_{tag}', 0)}", column_config=cfg,
                         use_container_width=True)
    edits = {}
    for i in s.inputs:
        for y in a.projected:
            try:
                typed = float(got.loc[i.label(), str(y)])
            except (TypeError, ValueError, KeyError):
                continue
            if math.isnan(typed) or abs(typed - _show(i, i.values[y])) < 1e-9:
                continue
            edits.setdefault(i.key, {})[y] = typed / 100 if (i.mode == sbuild.GROWTH or i.pct) else typed
    return edits


def revenue_chart(a) -> None:
    rows = []
    for s in a.segments:
        for y in a.years:
            if s.revenue.get(y) is not None:
                rows.append({"Year": f"{y}{'E' if y in a.projected else ''}", "Segment": s.name,
                             "Revenue": s.revenue[y], "Kind": "Projected" if y in a.projected else "Actual"})
    if not rows:
        return
    df = pd.DataFrame(rows)
    chart = alt.Chart(df).mark_bar(size=26, cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
        x=alt.X("Year:N", sort=None, title=None),
        y=alt.Y("sum(Revenue):Q", title=f"Revenue ({a.units})"),
        color=alt.Color("Segment:N", legend=alt.Legend(orient="top", title=None)),
        opacity=alt.condition(alt.datum.Kind == "Projected", alt.value(0.6), alt.value(1.0)),
        tooltip=["Segment", "Year", alt.Tooltip("Revenue:Q", format=",.0f")])
    st.altair_chart(chart.properties(height=260), use_container_width=True)


def build_inputs(tenks: list, sample: bool, guide_ups: list, gd_sample: bool, what: str):
    """(history, guides, guidance documents, key) for the revenue and cost builds, or None (with a message)."""
    readings, pending, _ = tenk_readings(tenks, sample)
    if not readings:
        st.info(f"Upload the company's 10-Ks on the left (or tick the XPO sample) and read them in the first tab: the "
                f"{what} is built from them." if not pending else
                f"Read the 10-Ks through your AI chat in the first tab first: the {what} is built from them.")
        if not pending:
            sec_pull_here(f"build_{re.sub(r'[^a-z]', '', what.lower())}", f"the 10-Ks the {what} is built from.")
        return None
    h = segs.combine(readings)
    if not [x for x in h.segments if segs._key(x) not in ("total", "corporate")]:
        st.info("The 10-Ks give no segment numbers to build from.")
        return None
    lists, _, _ = guidance_readings(guide_ups, gd_sample)
    guides = [g for g in guide_engine.combine([items for _, items in lists]) if g.checked]
    key = tuple(sorted((rd.document, len(rd.items)) for rd in readings)) + tuple(
        sorted((d.name, len(items)) for d, items in lists))
    return h, guides, lists, key


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def fred_series(ids: tuple, day: str) -> dict:
    """FRED series, refreshed at most every few hours (the saved copy if FRED cannot be reached)."""
    return fred.load(list(ids), today=dt.date.fromisoformat(day))


def fred_bp(pct_value: float) -> str:
    return f"{pct_value * 100:,.0f}bp"            # FRED gives spreads in percent


def _growth(d: dict) -> dict:
    return {y: d[y] / d[y - 1] - 1 for y in d if y - 1 in d and d[y - 1] and d[y] is not None}


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def eia_series(day: str) -> tuple:
    return eia.load(today=dt.date.fromisoformat(day))


def eia_outlook(a) -> None:
    """EIA's forecasts for oil and gas prices and US production, next to the build's revenue growth."""
    o, msg = eia_series(dt.date.today().isoformat())
    st.markdown("**EIA's forecast (Short-Term Energy Outlook)**")
    if o is None:
        note(msg, small=True)
        return
    today = dt.date.today()
    years = [today.year - 1] + o.forecast_years(today)
    short = {"dollars per barrel": "$ a barrel", "dollars per million Btu": "$ per million BTU",
             "million barrels per day": "million barrels a day", "billion cubic feet per day": "bn cubic feet a day"}
    head = "| | " + " | ".join(f"{y}{'' if y < today.year else 'E'}" for y in years) + " |"
    lines = [head, "|---|" + "---:|" * len(years)]
    for sid, name in eia.SERIES.items():
        v = o.values.get(sid, {})
        unit = short.get(o.units.get(sid, ""), o.units.get(sid, ""))
        lines.append(f"| {name} ({unit}) | " + " | ".join(f"{v[y]:,.2f}" if y in v else "n.a." for y in years)
                     + " |")
    st.markdown("\n".join(lines))
    rev = _growth(a.total)
    wti = o.values.get("WTIPUUS", {})
    nxt = [y for y in o.forecast_years(today) if y > today.year]
    if nxt and wti.get(nxt[0]) and wti.get(nxt[0] - 1):
        y = nxt[0]
        g = wti[y] / wti[y - 1] - 1
        st.markdown(md(f"EIA expects the oil price to change by **{g * 100:+.1f}%** in {y}"
                       + (f"; the build's revenue growth for {y}E is **{rev[y] * 100:+.1f}%**." if y in rev else ".")
                       + " Compare the model's price deck with EIA's prices."))
    st.caption(md((msg + " " if msg else "") + "This year's figure is partly actual, partly forecast. Source: "
                  + o.source()))


def industry_demand(company: str, a, down) -> None:
    """The industry's demand on FRED next to the revenue build: growth year by year, and how far it fell in 2009
    and 2020 against the downside case's weakest year."""
    st.markdown("#### Industry demand check (FRED)")
    found = dh.lookup_sic(company)
    sic_industry = dh.industry_of_sic(found["sic"]) if found else None
    options = list(fred.DEMAND)
    start = options.index(sic_industry) if sic_industry in options else 0
    industry = st.selectbox(
        "Industry", options, index=start, key="demand_industry",
        help=(f"From the company's SIC code on SEC EDGAR: {found['sic']} ({found['sic_name']})"
              + ("" if sic_industry in options else f", in {sic_industry}, which has no single demand series on "
                 "FRED") + ". Change it if another fits better.") if found else
             "The company's SIC code could not be found on SEC EDGAR, so pick its industry.")
    sid, what = fred.DEMAND[industry]
    prices = fred.PRICES.get(industry, [])
    got = fred_series((sid,) + tuple(p for p, _ in prices), dt.date.today().isoformat())
    s = got.get(sid)
    if not s or not s.obs:
        note("The industry series could not be fetched from FRED and there is no saved copy.", small=True)
        return
    prices = [(got[p], name) for p, name in prices if got.get(p) and got[p].obs]
    ind, rev = s.growth(), _growth(a.total)
    last = s.last12_growth()
    st.caption(md(f"**{what}** against the company's total revenue growth in the build above. Calendar years "
                  "for the industry, fiscal years for the company."
                  + (f" Latest 12 months (to {last[0][:7]}): **{last[1] * 100:+.1f}%** on the 12 before."
                     if last and last[1] is not None else "")))
    rows = [sbuild.Row(f"Industry: {what}", "%", {y: g for y, g in ind.items() if y in a.years}, "growth")]
    rows += [sbuild.Row(f"{name.split(' (')[0]}", "%", {y: g for y, g in ps.growth().items() if y in a.years},
                        "growth") for ps, name in prices]
    rows.append(sbuild.Row(f"{company} revenue growth", "%", rev, "growth"))
    build_table(a, sbuild.Segment("Industry", "", "", [], rows=rows), {})
    for ps, name in prices:
        day, v = ps.latest()
        avg = ps.annual()
        yr = max(avg) if avg else None
        st.caption(md(f"**{name}**: {v:,.2f} on {day}" + (f"; {yr} average {avg[yr]:,.2f}" if yr else "")
                      + ". Revenue follows prices more than volumes here, so check the model's price "
                      "assumptions against these. " + ", ".join(
                          f"{y}: {g * 100:+.0f}%" for y, g in fred.downturn_falls(ps, industry).items())
                      + " in past downturns (yearly average)."))
    if industry == "Oil and gas":
        eia_outlook(a)
    falls = fred.downturn_falls(s, industry)
    dg = {y: g for y, g in _growth(down.total).items() if y in down.projected}
    worst = min(dg.items(), key=lambda kv: kv[1]) if dg else None
    parts = [f"{y}: {g * 100:+.1f}%" for y, g in falls.items()]
    text = (f"In past downturns the industry's demand changed by {', '.join(parts)} (yearly average)." if parts
            else "The series does not go back to 2009 or 2020.")
    if worst:
        # revenue = volume x price: where prices lead, the deepest fall is volume and price together
        lows = [(g, "the industry's worst downturn year") for g in falls.values()]
        if prices:
            pf = fred.downturn_falls(prices[0][0], industry)
            lows += [((1 + falls.get(y, 0.0)) * (1 + g) - 1,
                      f"{y}, when {what} and the {prices[0][1].split(' (')[0]} together moved revenue by "
                      f"about {((1 + falls.get(y, 0.0)) * (1 + g) - 1) * 100:+.0f}%") for y, g in pf.items()]
        deepest = min(lows, key=lambda x: x[0]) if lows else None
        text += (f" The downside case's weakest year is {worst[0]}E at **{worst[1] * 100:+.1f}%** revenue growth"
                 + ("" if deepest is None else
                    (f", a milder drop than {deepest[1]}." if worst[1] > deepest[0] else
                     f", at least as deep as {deepest[1]}.")))
    st.markdown(md(text))
    st.caption(md("Revenue can fall more or less than its industry (pricing, market share, mix). Source: "
                  + "; ".join(x.source() for x in [s] + [ps for ps, _ in prices])))


# ------------------------------------------------------------------------------------------- Projection building
PB_INTRO = """**Projection building** asks about every number the app projects, so the projections are the team's own
calls, researched and defended, not the history carried forward. Each projected line gets at least one question for
the **Base case** (each segment's volume and price, down to weight per shipment or working days; every cost line;
wage inflation and productivity; capex, D&A, dividends, buybacks, working capital, cash and debt; every line of the
model export), and the lines a downturn moves get **Downside** questions too: how deep, how long, how fast the
recovery, and what each line does in it. Deals and plans found in the documents (sales, acquisitions, cost programs,
new capacity, buyback plans) get their own questions.

Each question offers **management's guidance** when the documents give it, **ranges** around guidance and history,
**the history** itself, **Let Credit Wizard decide** (the app's own rule: guidance first, then history) and
**Other**, where you write your view in your own words ("buybacks $200mm a year above guidance", "price slows to
inflation after 2027") and Credit Wizard turns it into numbers, with a realistic alternative when the number looks
far out. Your answers set the starting numbers in the **Revenue build**, **Cost build** and **Full model export**
tabs (its Weak case comes from your Downside answers), and every answer and its reason goes on the export's
Projection Explanations tab. Changes you make by hand in the build tabs still win."""
PB_BEFORE = """**Before you start**, research the company and its industry: the questions are hard on purpose, and an
answer you can't defend is worse than letting Credit Wizard decide. Read at least the latest 10-K's MD&A and segment
note, the last two earnings calls, the investor presentation and the 10-Qs since the 10-K; know what the industry's
demand data says (the Revenue build tab's Industry demand check) and what peers are guiding."""


def pb_slug(company: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (company or "company").lower()).strip("_")[:40] or "company"


def pb_answers(company: str) -> dict:
    """This company's answers (kept in the session, and on disk so they come back)."""
    store = ss.setdefault("pb_ans", {})
    k = pb_slug(company)
    if k not in store:
        try:
            store[k] = json.loads((SEG_CACHE / f"answers_{k}.json").read_text("utf-8"))
        except (OSError, ValueError):
            store[k] = {}
    return store[k]


def pb_save(company: str) -> None:
    k = pb_slug(company)
    data = json.dumps(pb_answers(company), indent=1, default=str)
    try:
        SEG_CACHE.mkdir(parents=True, exist_ok=True)
        (SEG_CACHE / f"answers_{k}.json").write_text(data, encoding="utf-8")
    except OSError:
        pass
    c = ss.get("saved_company")
    if c and c != NONE_SAVED:                           # saved with the company, like its readings
        try:
            saved_store().save(c, [(saved_docs.READINGS, f"seg__answers_{k}.json", data.encode("utf-8"))])
            ss["saved_version"] = ss.get("saved_version", 0) + 1
        except Exception:                               # noqa: BLE001  (see saved_store)
            pass


def pb_core(key: tuple, h, guides: list, lists: list = None) -> tuple:
    """(questions, events) for the Revenue and Cost builds and the deals in the documents, made from the app's own
    builds (so "Let Credit Wizard decide" shows the app's numbers)."""
    cache = ss.setdefault("pb_core", {})
    got = cache.get(key)
    if got and (lists is None or got[2]):
        return got[0], got[1]
    a = _segment_raw(key, h, guides, False, "base")
    da = _segment_raw(key, h, guides, False, "downside")
    c = _cost_raw(key, h, guides, False, False, "base")
    dc = _cost_raw(key, h, guides, False, False, "downside")
    evs = []
    if lists:
        evs = events_engine.attach_questions(events_engine.find([d for d, _ in lists], [x.name for x in a.segments]), a)
    elif got:
        evs = got[1]
    qs = quest.questions(a, c, guides, da, dc, events=evs)
    cache[key] = (qs, evs, lists is not None or bool(got and got[2]))
    return qs, evs


def pb_context(key: tuple, h, guides: list):
    """(questions, answers, deal effects) when this company has answers that change something, else None (the
    app's own projections, exactly as before)."""
    ans = pb_answers(h.company)
    if not any((v or {}).get("pick") not in (None, quest.DECIDE) for v in ans.values()):
        return None
    qs, evs = pb_core(key, h, guides)
    eff = events_engine.effects(evs, ans, _segment_raw(key, h, guides, False, "base")) if evs else None
    return qs, ans, eff


def pb_for_model(b):
    """(questions, answers, effects, context) for the company being exported, when Projection building has answers
    for it."""
    ctx = ss.get("pb_active")
    if not ctx:
        return None
    key, h, guides = ctx
    if not (ai.same_company(b.company, h.company) or (b.ticker and b.ticker.lower() in h.company.lower())):
        return None
    pb = pb_context(key, h, guides)
    if pb is None:
        return None
    return pb[0], pb[1], pb[2], ctx


def pb_into_model(b, qs, ans, eff, ctx) -> None:
    """The answers onto the export: its own assumptions, the deals' cash, the Weak case and the explanations."""
    key, h, guides = ctx
    mq = quest.model_questions(b, guides, None)
    quest.apply_model(b, mq, ans)
    if eff is not None:
        b.notes += events_engine.apply_model(b, eff, h.units)
    try:
        b.weak = pb_weak(key, h, guides, b, qs + mq, ans)
    except Exception:                                   # noqa: BLE001  (the Weak case keeps the template's steps)
        b.weak = quest.weak_case(b, mq, ans)
    b.answers_explained = quest.explanations(qs + mq, ans)


def pb_weak(key, h, guides, b, qs, ans) -> dict:
    """The export's Weak case from the Downside answers: revenue growth and the EBITDA margin against the Base case,
    year by year, and the capex and buyback cuts."""
    ys = [b.last_year + n for n in range(1, 6)]
    base_a = ss.get("export_rev_build") or segment_analysis(key, h, guides, False, "base")
    da = segment_analysis(key, h, guides, False, "downside")
    sbuild.compute(da, ss.get("rev_edits_downside_0", {}))

    def g(d, y):
        return d[y] / d[y - 1] - 1 if d.get(y - 1) and d.get(y) is not None else 0.0
    out = {"rev": [g(da.total, y) - g(base_a.total, y) for y in ys]}
    base_c = ss.get("export_cost_build")
    if base_c is not None:
        dc = cost_analysis(key, h, guides, False, False, "downside")
        cbuild.compute(dc, da, ss.get("cost_edits_downside_00", {}))

        def m(c, a, y):
            e, r = c.total("Adjusted EBITDA").get(y), a.total.get(y)
            return e / r if e is not None and r else 0.0
        out["margin"] = [m(base_c, base_a, y) - m(dc, da, y) for y in ys]
    out.update(quest.weak_case(b, qs, ans))          # the total revenue answer, when the export has no Revenue build
    return out


def pb_model_questions(h, guides: list) -> list:
    """The Full model export's questions (cash, balance sheet, capital and every fitted line), once the company's
    filings are read from SEC."""
    got = ss.get("pb_model")
    if not got or not ai.same_company(got[0], h.company):
        rows = sec_company_list()
        hits = sec_facts.find(h.company, rows) or sec_facts.find(re.sub(r",? (inc|corp|corporation|co|ltd|plc)\.?$",
                                                                      "", h.company, flags=re.I), rows)
        if not hits:
            st.caption("The company isn't found on SEC by its name, so the model export's questions can't be added.")
            return []
        ticker, name, cik = hits[0]
        st.markdown(md(f"**The model export's questions** (capex, D&A, dividends, buybacks, cash, debt and every "
                       f"balance sheet line) need {esc(name)}'s filings from SEC."))
        if not st.button(f"Add the model export's questions for {name}", key="pb_model_go"):
            return []
        with st.spinner(BUILD_SPINNER):
            built = build_company_model(cik, ticker, answers=False, workbook=False)
        if isinstance(built, str):
            st.warning(built)
            return []
        b, _, fit, _ = built
        ss["pb_model"] = got = (h.company, b, fit)
    _, b, fit = got
    return quest.model_questions(b, guides, fit)


def _pb_sections(qs: list) -> list:
    out = []
    for case in (quest.BASE, quest.DOWN):
        for q in qs:
            if q.case == case and (case, q.section) not in out:
                out.append((case, q.section))
    return out


def _pb_pick(company: str, qid: str) -> None:
    ans = pb_answers(company)
    pick = ss.get(f"pbr_{qid}")
    cur = ans.setdefault(qid, {})
    cur["pick"] = pick
    if pick != quest.OTHER:
        cur.pop("values", None)


def _pb_use(company: str, qid: str, values: dict, text: str, how: str) -> None:
    ans = pb_answers(company)
    ans[qid] = {"pick": quest.OTHER, "text": text, "values": {str(y): v for y, v in values.items()}, "why": how}


def _pb_go(step: int, n: int) -> None:
    ss["pb_idx"] = max(0, min(n - 1, ss.get("pb_idx", 0) + step))


def pb_question(q, company: str) -> None:
    ans = pb_answers(company)
    cur = ans.get(q.id) or {}
    with st.container(border=True):
        st.markdown(md(f"**{esc(q.text)}**"))
        if q.history:
            st.caption("In the 10-Ks: " + ", ".join(f"{y}: {quest.show(q.kind, v, q.unit)}"
                                                   for y, v in sorted(q.history.items()) if v is not None))
        st.caption(md(f"What to research: {q.research}"))
        if q.note:
            st.caption(q.note)
        ids = [o.id for o in q.options] + [quest.OTHER]
        labels = {o.id: o.label for o in q.options}
        labels[quest.OTHER] = "Other: write your own view"
        st.radio("Your answer", ids, index=ids.index(cur["pick"]) if cur.get("pick") in ids else None,
                 format_func=lambda i: labels.get(i, i), key=f"pbr_{q.id}", label_visibility="collapsed",
                 on_change=_pb_pick, args=(company, q.id))
        pick = ss.get(f"pbr_{q.id}", cur.get("pick"))
        o = q.option(pick) if pick else None
        if o is not None and o.source:
            st.caption(md(f"Source: {esc(o.source)}"))
        if pick != quest.OTHER:
            return
        text = st.text_area("Your view, in your own words", value=cur.get("text", ""), key=f"pbt_{q.id}",
                            placeholder="e.g. \"a little more than guidance\", \"4% a year, then 3% from 2028\", "
                                        "\"$200mm more than last year\"", height=70)
        if cur.get("values") and cur.get("text") == text:
            st.success(md(f"Saved: {esc(quest.show_values(q, {int(y): v for y, v in cur['values'].items()}))}. "
                          f"{esc(cur.get('why', ''))}"))
        if not text.strip() or (cur.get("values") and cur.get("text") == text):
            return
        r = stance.read(text, q)
        if not r.ok:
            st.warning(r.how)
            return
        shown = quest.show_values(q, r.values) if q.kind != quest.CHOICE else r.how
        st.info(md(f"**How Credit Wizard read this:** {esc(r.how)} → **{esc(shown)}**"))
        for w in r.warnings:
            st.warning(w)
        c1, c2 = st.columns(2)
        c1.button("Use this", key=f"pbu_{q.id}", type="primary", on_click=_pb_use,
                  args=(company, q.id, r.values, text, r.how))
        if r.suggestion:
            c2.button(f"Use the realistic number ({quest.show_values(q, r.suggestion)})", key=f"pbs_{q.id}",
                      on_click=_pb_use, args=(company, q.id, r.suggestion, text, r.how + " " + r.suggestion_how))


@st.dialog("Projection building", width="large")
def pb_dialog(company: str) -> None:
    qs = ss.get("pb_dialog_qs") or []
    secs = _pb_sections(qs)
    if not secs:
        st.write("No questions.")
        return
    i = min(ss.get("pb_idx", 0), len(secs) - 1)
    case, sec = secs[i]
    these = [q for q in qs if q.case == case and q.section == sec]
    done = quest.answered(qs, pb_answers(company))
    st.progress(done["answered"] / max(1, len(qs)),
                text=f"{done['answered']} of {len(qs)} answered · part {i + 1} of {len(secs)}")
    st.markdown(f"### {'Base case' if case == quest.BASE else 'Downside case'}: {sec}")
    if i == 0 or secs[i - 1][0] != case:
        st.caption("Base case: what you expect." if case == quest.BASE else
                   "Downside case: a downturn before the bond matures. The economy questions set its shape; each "
                   "line's questions set how hard it is hit.")
    for q in these:
        pb_question(q, company)
    c1, c2, c3, c4 = st.columns(4)
    c1.button("← Back", key="pb_back", disabled=i == 0, on_click=_pb_go, args=(-1, len(secs)))
    c2.button("Next →", key="pb_next", disabled=i >= len(secs) - 1, on_click=_pb_go, args=(1, len(secs)),
              type="primary")
    if c3.button("Let Credit Wizard decide the rest of this part", key="pb_rest"):
        ans = pb_answers(company)
        for q in these:
            if not (ans.get(q.id) or {}).get("pick"):
                ans[q.id] = {"pick": quest.DECIDE}
                ss[f"pbr_{q.id}"] = quest.DECIDE
        st.rerun(scope="fragment")
    if c4.button("Save and close", key="pb_close"):
        pb_save(company)
        st.rerun()


def show_pb_tab(tenks: list, sample: bool, guide_ups: list, gd_sample: bool) -> None:
    st.subheader(PB_TAB)
    st.markdown(md(PB_INTRO))
    got = build_inputs(tenks, sample, guide_ups, gd_sample, "questionnaire")
    if got is None:
        return
    h, guides, lists, key = got
    ss["pb_active"] = (key, h, guides)
    qs, evs = pb_core(key, h, guides, lists)
    with st.container(border=True):
        st.markdown(md(PB_BEFORE))
        with st.expander("The full reading list"):
            st.markdown(md("**The company**\n" + "\n".join(f"- {x}" for x in READ_COMPANY) +
                           "\n\n**The industry**\n" + "\n".join(f"- {x}" for x in READ_INDUSTRY)))
        if evs:
            st.markdown("**Deals and plans found in the documents** (each gets its own questions):")
            for e in evs:
                st.markdown(md(f"- **{esc(e.title)}**: {esc(e.source())}"))
        elif not lists:
            st.caption("Upload management's guidance documents (earnings call, presentation, 10-Q) on the left to add "
                       "management's guidance to the options and questions about deals and plans they mention.")
    mq = pb_model_questions(h, guides)
    allq = qs + mq
    ss["pb_dialog_qs"] = allq
    ans = pb_answers(h.company)
    n = quest.counts(allq)
    done = quest.answered(allq, ans)
    st.markdown(md(f"#### {len(allq)} questions for {esc(h.company)}: {n[quest.BASE]} Base case, "
                   f"{n[quest.DOWN]} Downside"))
    st.dataframe(pd.DataFrame([{"Part": sec, "Base case": v[quest.BASE], "Downside": v[quest.DOWN]}
                               for sec, v in n["sections"].items()]), hide_index=True, width="stretch")
    st.progress(done["answered"] / max(1, len(allq)),
                text=f"{done['answered']} answered ({done['decide']} left to Credit Wizard), {done['left']} to go")
    c1, c2, c3 = st.columns(3)
    if c1.button("Start the questions" if not done["answered"] else "Continue the questions", key="pb_open",
                 type="primary"):
        pb_dialog(h.company)
    if c2.button("Let Credit Wizard decide everything left", key="pb_all", disabled=not done["left"]):
        for q in allq:
            if not (ans.get(q.id) or {}).get("pick"):
                ans[q.id] = {"pick": quest.DECIDE}
        pb_save(h.company)
        st.rerun()
    if c3.button("Clear every answer", key="pb_clear", disabled=not done["answered"]):
        ans.clear()
        for k in [k for k in ss.keys() if str(k).startswith(("pbr_", "pbt_"))]:
            del ss[k]
        pb_save(h.company)
        st.rerun()
    rows = quest.explanations(allq, ans)
    if rows:
        st.markdown("**Your answers** (they go on the export's Projection Explanations tab)")
        st.dataframe(pd.DataFrame([{"Part": a, "Question": b_, "Answer": c_, "Reason": d_} for a, b_, c_, d_ in rows]),
                     hide_index=True, width="stretch")
        st.caption(tab_links("The Revenue build, Cost build and Full model export tabs now start from these answers."),
                   unsafe_allow_html=True)


def show_segment_tab(tenks: list, sample: bool, guide_ups: list, gd_sample: bool) -> None:
    st.subheader("Revenue build")
    got = build_inputs(tenks, sample, guide_ups, gd_sample, "revenue build")
    if got is None:
        return
    h, guides, lists, key = got
    case, simple = build_switches("rev")
    a = segment_analysis(key, h, guides, simple, case)
    st.markdown(md(SEG_INTRO))
    if simple:
        st.caption(SIMPLE_REV)
    if case == "downside":
        st.info(" ".join(a.notes))
    elif guides:
        st.caption(f"Management's guidance used: {len(lists)} document{'s' if len(lists) != 1 else ''} read in the "
                   "first tab. " + " ".join(a.notes))
    else:
        st.caption(NO_GUIDANCE + " " + " ".join(a.notes))
    prefix = f"rev{case[0]}{int(simple)}"
    edits = {}
    for s in a.segments:
        with st.container(border=True):
            st.markdown(f"#### {esc(s.name)}")
            segment_about(h, s.name)
            st.caption(f"Built from {'volume × price' if s.method == 'volume x price' else 'growth'}: {s.how}")
            slot = st.empty()
            st.markdown("**Change the projections** (growth and shares in %; days as days)")
            e = segment_editor(a, s, prefix)
            tag = prefix + _seg_tag(s.name)
            c1, c2 = st.columns([1, 3], vertical_alignment="center")
            c1.button("Reset to the app's projections", key=f"sb_reset_{tag}", on_click=reset_segment, args=(tag,),
                      disabled=not e)
            if e:
                n = sum(len(v) for v in e.values())
                c2.caption(f"{n} input{'s' if n != 1 else ''} changed (marked in the table above).")
            edits.update(e)
            sbuild.compute(a, edits)
            with slot.container():
                build_table(a, s, edits)
            why_numbers(s, e, case)
    sbuild.compute(a, edits)
    ss[f"rev_edits_{case}_{int(simple)}"] = edits      # the Cost build tab works from the revenue as changed here
    if case == "base":
        ss["export_rev_build"] = a                     # the Full model export's Segment analysis tab uses it
        ss.pop("export_cost_build", None)              # set again by the Cost build tab, from this same revenue
    st.markdown("#### All segments")
    tot = [sbuild.Row(s.name + " revenue", a.units, s.revenue, "calc") for s in a.segments]
    if any(abs(v or 0) > 1e-9 for v in a.other.values()):
        tot.append(sbuild.Row("Other (the reported total less the segments)", a.units, a.other, "calc"))
    tot.append(sbuild.Row("Total revenue", a.units, a.total, "total"))
    tot.append(sbuild.Row("Growth", "%", {y: a.total[y] / a.total[y - 1] - 1 for y in a.total
                                         if y - 1 in a.total and a.total[y - 1]}, "growth"))
    if case == "downside":
        base = segment_analysis(key, h, guides, simple, "base")
        sbuild.compute(base, ss.get(f"rev_edits_base_{int(simple)}", {}))
        tot.append(sbuild.Row("Base case total revenue", a.units, base.total, "calc", note="for comparison"))
    build_table(a, sbuild.Segment("All", "", "", [], rows=tot), {})
    revenue_chart(a)
    if case == "downside":
        down = a
    else:
        down = segment_analysis(key, h, guides, simple, "downside")
        sbuild.compute(down, ss.get(f"rev_edits_downside_{int(simple)}", {}))
    industry_demand(h.company, a, down)
    excel_download(a, None, h.company, "revenue_build", "rev_xlsx")
    st.caption(tab_links("Costs and adjusted EBITDA are in the Cost build tab; its Excel download has both builds."),
               unsafe_allow_html=True)


COST_INTRO = """Each segment's costs, **line by line as the 10-K reports them**, projected as in CREDIT's XPO model:
**salaries** from wage inflation × volume growth less a productivity gain (set from management's margin guidance);
**other costs as a share of revenue**; lines that swing (gains on sales, pension) at their average; corporate held
flat. The result is each segment's **adjusted EBITDA** and **operating ratio**. **Light blue rows are inputs**: change
them under each segment. Hover over a line's name for what it is and how it is projected."""


def ebitda_chart(c) -> None:
    rows = []
    for s in c.segments:
        for y in c.years:
            if s.margin.get(y) is not None:
                rows.append({"Year": f"{y}{'E' if y in c.projected else ''}", "Segment": s.name,
                             "Margin": s.margin[y], "Kind": "Projected" if y in c.projected else "Actual"})
    if not rows:
        return
    df = pd.DataFrame(rows)
    base = alt.Chart(df).encode(
        x=alt.X("Year:N", sort=None, title=None),
        y=alt.Y("Margin:Q", title="Adjusted EBITDA margin", axis=alt.Axis(format=".0%")),
        color=alt.Color("Segment:N", legend=alt.Legend(orient="top", title=None)),
        tooltip=["Segment", "Year", alt.Tooltip("Margin:Q", format=".1%")])
    line = base.mark_line(strokeWidth=2) + base.mark_point(filled=True, size=60).encode(
        opacity=alt.condition(alt.datum.Kind == "Projected", alt.value(0.55), alt.value(1.0)))
    st.altair_chart(line.properties(height=260), use_container_width=True)


def guidance_checks(checks: list) -> None:
    """Management's guidance for margins and the operating ratio, against the build as it stands."""
    if not checks:
        return
    items = []
    for what, v, unit, met, src in checks:
        mark = "<span class='ok'>✓ meets it</span>" if met else "<span class='bad'>✗ misses it</span>"
        name = tip(f"<span class='g'>{esc(what)}</span>", src)
        items.append(f"<li>{name}: the build gives "
                     f"<b>{v:,.1f}{esc(unit)}</b> {mark}</li>")
    st.markdown("**Management's guidance**<ul class='gchk'>" + "".join(items) + "</ul>", unsafe_allow_html=True)


def wage_check(company: str, c) -> None:
    """The industry's wage growth on FRED next to the cost build's wage inflation, where a segment projects
    salaries from wage inflation."""
    wage_rows = [(s.name, r) for s in c.segments for r in s.rows if r.name == "Wage inflation"]
    if not wage_rows:
        return
    found = dh.lookup_sic(company)
    industry = dh.industry_of_sic(found["sic"]) if found else None
    sid = fred.wage_series(industry)
    s = fred_series((sid,), dt.date.today().isoformat()).get(sid)
    if not s or not s.obs:
        return
    who = s.title.replace("Average Hourly Earnings of All Employees, ", "").replace("Total Private",
                                                                                     "all private-sector jobs")
    st.markdown("#### Wage inflation check (FRED)")
    g, last = s.growth(), s.last12_growth()
    st.caption(md(f"Average hourly pay for US workers in **{who}**"
                  + (f" (the company's industry: {industry})" if industry else "")
                  + " against the wage inflation in the build above. Calendar years for the industry."
                  + (f" Latest 12 months (to {last[0][:7]}): **{last[1] * 100:+.1f}%** on the 12 before."
                     if last and last[1] is not None else "")))
    rows = [sbuild.Row(f"Industry: hourly pay, {who}", "%", {y: v for y, v in g.items() if y in c.years}, "growth")]
    rows += [sbuild.Row(f"{name}: wage inflation", "%", r.values, "growth") for name, r in wage_rows]
    build_table(c, sbuild.Segment("Wages", "", "", [], rows=rows), {})
    st.caption(md("Company pay can grow faster or slower than the industry's (union contracts, mix of jobs, "
                  f"location). Source: {s.source()}"))


def show_cost_tab(tenks: list, sample: bool, guide_ups: list, gd_sample: bool) -> None:
    st.subheader("Cost build")
    got = build_inputs(tenks, sample, guide_ups, gd_sample, "cost build")
    if got is None:
        return
    h, guides, lists, key = got
    case, csimple = build_switches("cost")
    rsimple = bool(ss.get("simple_rev"))
    a = segment_analysis(key, h, guides, rsimple, case)
    rev_edits = ss.get(f"rev_edits_{case}_{int(rsimple)}", {})
    sbuild.compute(a, rev_edits)
    c = cost_analysis(key, h, guides, rsimple, csimple, case)
    if not c.segments:
        st.info("The 10-Ks give no costs by segment, so there is nothing to build from: project costs as a share of "
                "revenue (see How to project each line in the Projections tab).")
        return
    st.markdown(md(COST_INTRO))
    if csimple:
        st.caption(SIMPLE_COST)
    if case == "downside":
        st.info(" ".join(c.notes))
    else:
        st.caption((f"Management's guidance used: {len(lists)} document{'s' if len(lists) != 1 else ''} read in the "
                    "first tab. " + " ".join(c.notes)) if guides else
                   NO_GUIDANCE)
    st.caption(tab_links(f"Revenue: the {'simple' if rsimple else 'detailed'} {case} case from the Revenue build tab"
                         + (", as you changed it." if rev_edits else ".")), unsafe_allow_html=True)
    prefix = f"cost{case[0]}{int(rsimple)}{int(csimple)}"
    edits = {}
    for s in c.segments:
        with st.container(border=True):
            st.markdown(f"#### {esc(s.name)}")
            segment_about(h, s.name)
            st.caption(s.how)
            slot = st.empty()
            st.markdown(f"**Change the projections** (shares and rates in %; amounts in {esc(c.units)})")
            e = segment_editor(c, s, prefix=prefix)
            tag = prefix + _seg_tag(s.name)
            c1, c2 = st.columns([1, 3], vertical_alignment="center")
            c1.button("Reset to the app's projections", key=f"cb_reset_{tag}", on_click=reset_segment, args=(tag,),
                      disabled=not e)
            if e:
                n = sum(len(v) for v in e.values())
                c2.caption(f"{n} input{'s' if n != 1 else ''} changed (marked in the table above).")
            edits.update(e)
            cbuild.compute(c, a, edits)
            with slot.container():
                build_table(c, s, edits)
            why_numbers(s, e, case)
    cbuild.compute(c, a, edits)
    ss[f"cost_edits_{case}_{int(rsimple)}{int(csimple)}"] = edits
    if case == "base":                                 # the Full model export: both builds replace Segment analysis
        ss["export_rev_build"], ss["export_cost_build"] = a, c
    wage_check(h.company, c)
    st.markdown("#### All segments")
    st.caption("The cost lines for the whole company, the lines of the income statement they feed: "
               + ("the 10-K's totals for actual years, the segments added up for projected years." if not csimple else
                  "the segments added up."))
    items = list(dict.fromkeys(k for s in c.segments for k in s.costs))
    tot = [sbuild.Row("Total revenue", c.units, a.total, "calc", note="from the Revenue build tab")]
    tot += [sbuild.Row(item, c.units, c.total(item), "calc", source=c.source(item)) for item in items]
    ebitda = c.total("Adjusted EBITDA")
    tot.append(sbuild.Row("Adjusted EBITDA", c.units, ebitda, "total", source=c.source("Adjusted EBITDA")))
    tot.append(sbuild.Row("Adjusted EBITDA margin", "%", {y: ebitda[y] / a.total[y] for y in ebitda
                                                          if a.total.get(y)}, "calc"))
    if case == "downside":
        base_a = segment_analysis(key, h, guides, rsimple, "base")
        sbuild.compute(base_a, ss.get(f"rev_edits_base_{int(rsimple)}", {}))
        base_c = cost_analysis(key, h, guides, rsimple, csimple, "base")
        cbuild.compute(base_c, base_a, ss.get(f"cost_edits_base_{int(rsimple)}{int(csimple)}", {}))
        tot.append(sbuild.Row("Base case adjusted EBITDA", c.units, base_c.total("Adjusted EBITDA"), "calc",
                              note="for comparison"))
    build_table(c, sbuild.Segment("All", "", "", [], rows=tot), {})
    if case == "downside" and guides:
        st.caption("The downside is not meant to meet management's guidance: the list shows how far below it falls.")
    guidance_checks(cbuild.check(c, guides))
    ebitda_chart(c)
    excel_download(a, c, h.company, "revenue_and_cost_build", "cost_xlsx")


def excel_download(a, c, company: str, what: str, key: str) -> None:
    """The build as an Excel file with live formulas: the case, version and changes shown on this tab."""
    case = "downside" if a.case == "downside" else "base"
    simple = a.simple or (c is not None and c.simple)
    st.download_button(
        f"Download the {'revenue and cost builds' if c is not None else 'revenue build'} (Excel)",
        data=build_excel.workbook(a, c, company or ""), key=key,
        file_name=f"{slug(company or 'company')}_{what}_{case}{'_simple' if simple else ''}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.caption(f"The {case} case{', simple version,' if simple else ''} with your changes. One sheet per segment "
               "and a summary; the projected years are formulas, so changing a light-blue input in Excel "
               "recalculates everything below it.")


MODEL_TAB_SCRIPT = """
<script>
// A link like <a class='tablink' href='#tab-Revenue-build'> opens that tab of the modeling function and scrolls to
// its top. It clicks the tab itself, so nothing reloads and nothing typed is lost.
const doc = window.parent.document;
if (!doc.body.dataset.cwTabLinks) {
  doc.body.dataset.cwTabLinks = '1';
  doc.addEventListener('click', (e) => {
    const a = e.target.closest('a.tablink');
    if (!a) return;
    e.preventDefault();
    e.stopPropagation();
    const want = decodeURIComponent(a.getAttribute('href').replace('#tab-', '')).replace(/-/g, ' ');
    const tab = [...doc.querySelectorAll('.st-key-model_tabs [role="tab"]')].find(b => b.innerText.trim() === want);
    if (!tab) return;
    tab.click();
    const box = doc.querySelector('.st-key-model_tabs');
    if (box) box.scrollIntoView({block: 'start'});
  }, true);
}
</script>
"""


EXTRACT_CACHE = Path(os.environ.get("CREDIT_EXTRACT_CACHE") or ROOT / "extraction_cache")
SAVED_DIR = ROOT / "saved_companies"
NONE_SAVED = "None: upload above"
# each upload box and the kind of document it holds (what gets saved, and what a saved company fills)
UPLOAD_KINDS = [("review_upload", "model"), ("model_uploads", "bond_models"), ("doc_uploads", "bond_documents"),
                ("seg_upload", "tenks"), ("slide_seg_upload", "tenks"), ("gd_upload", "guidance"),
                ("slide_gd_upload", "guidance")]


@st.cache_resource(show_spinner=False)
def _store_for(key: str, engine_version: str):
    return saved_docs.store(SAVED_DIR)


# Saved companies live outside the app (GitHub), so any failure there shows a message and never stops the app.
# Catching saved_docs.SaveError alone wasn't enough: after an update, a store made before it raises the OLD
# SaveError class, which the new `except saved_docs.SaveError` doesn't recognise.


def saved_store():
    """Read the settings on every run, so secrets added while the app runs are used straight away. A new engine
    (after a push) gets a new store: an old one would raise errors of the old engine's classes, which the
    `except saved_docs.SaveError` lines would not catch."""
    return _store_for(saved_docs.store_key(SAVED_DIR), ENGINE_VERSION)


@st.cache_data(ttl=600, show_spinner=False)
def _store_check(key: str, engine: str) -> tuple:
    """(True/False/None, message) for where saved documents go: checked once every 10 minutes per store."""
    s = saved_store()
    if not hasattr(s, "check"):
        return None, ("Not connected to GitHub: saved documents and readings stay in the app's own folder. On the "
                      "live app that folder is cleared whenever the app restarts or is updated, so documents "
                      "would have to be read through the AI again.")
    try:
        return True, s.check()
    except Exception as e:                # noqa: BLE001  (see saved_store)
        return False, f"Saving to the team's GitHub folder does not work: {e}"


def store_status() -> None:
    ok, msg = _store_check(saved_docs.store_key(SAVED_DIR), ENGINE_VERSION)
    if ok is None:
        st.caption(msg)
    elif ok is False:
        st.error(msg)
    else:
        st.caption("✓ Connected to the team's private GitHub folder: saved documents and what the AI has read "
                   "from them last through restarts and updates.")
        if msg:
            st.warning(msg)


@st.cache_data(ttl=60, show_spinner=False)          # companies others save show within a minute
def _saved_listing(version: int, key: str) -> dict:
    return saved_store().listing()


@st.cache_data(show_spinner=False, max_entries=80)
def _saved_file(company: str, kind: str, name: str, version: int, key: str) -> bytes:
    return saved_store().read(company, kind, name)


def saved_listing() -> dict:
    try:
        return _saved_listing(ss.get("saved_version", 0), saved_docs.store_key(SAVED_DIR))
    except Exception as e:                # noqa: BLE001  (see saved_store)
        st.warning(f"Saved companies are not available right now: {e}")
        return {}


def saved(kind: str) -> list:
    """The picked company's saved documents of this kind, as uploads. The two model kinds stand in for each
    other, so a model saved in one function is there in the other."""
    c = ss.get("saved_company")
    if not c or c == NONE_SAVED:
        return []
    kinds = saved_listing().get(c, {})
    names = kinds.get(kind) or []
    other = {"model": "bond_models", "bond_models": "model"}.get(kind)
    if not names and other and kinds.get(other):
        kind, names = other, kinds[other]
    try:
        return [saved_docs.SavedFile(n, _saved_file(c, kind, n, ss.get("saved_version", 0), saved_docs.store_key(SAVED_DIR))) for n in names]
    except Exception as e:                # noqa: BLE001  (see saved_store)
        st.warning(f"Could not load the saved documents: {e}")
        return []


def using_saved(files: list) -> None:
    if files:
        st.caption(md("Using the saved " + ", ".join(f.name for f in files) + "."))


def _reading_files(datas: list, fps: tuple = ()) -> list:
    """The app's readings of these documents (files' bytes, or fingerprints of documents pulled from SEC), named so
    they go back to the right folder."""
    out = [(f"extract__{n}", d) for n, d in saved_docs.readings_for(datas, [EXTRACT_CACHE], fps)]
    out += [(f"seg__{n}", d) for n, d in saved_docs.readings_for(datas, [SEG_CACHE], fps)]
    return out


def _sec_pull_item() -> tuple:
    """(saved-company item for the documents pulled from SEC or None, their fingerprints): only the company's SEC
    number and which files were pulled are saved, not the files."""
    got = sec_debt_state()
    if not got.get("refs") or not got.get("cik"):
        return None, ()
    rec = sec_filings.pull_record(got["cik"], got.get("ticker", ""), got.get("name", ""), got["refs"])
    return (saved_docs.SEC_KIND, saved_docs.SEC_FILE, rec), tuple(d.fingerprint for d in got.get("docs", []))


def _restore_readings(company: str, kinds: dict) -> None:
    """Copy the company's saved readings into the app's reading folders, so its documents count as read."""
    for name in kinds.get(saved_docs.READINGS, []):
        prefix, _, file = name.partition("__")
        folder = {"extract": EXTRACT_CACHE, "seg": SEG_CACHE}.get(prefix)
        if folder is None or (folder / file).exists():
            continue
        try:
            data = _saved_file(company, saved_docs.READINGS, name, ss.get("saved_version", 0), saved_docs.store_key(SAVED_DIR))
        except Exception:                     # noqa: BLE001  (see saved_store)
            return
        folder.mkdir(parents=True, exist_ok=True)
        (folder / file).write_bytes(data)


def _sync_readings(company: str, kinds: dict) -> None:
    """Readings made since the company was saved (e.g. its 10-Ks read through the AI chat) are saved with it."""
    datas = [f.data for k in saved_docs.KINDS for f in saved(k) if k in kinds]
    got = sec_debt_state()
    fps = tuple(d.fingerprint for d in got.get("docs", [])) if got.get("from_saved") == company else ()
    have = set(kinds.get(saved_docs.READINGS, []))
    new = [(saved_docs.READINGS, n, d) for n, d in _reading_files(datas, fps) if n not in have]
    if not new:
        return
    try:
        saved_store().save(company, new)
        ss["saved_version"] = ss.get("saved_version", 0) + 1
    except Exception:                     # noqa: BLE001  (see saved_store)
        pass                                 # tried again on the next run


def save_uploads() -> None:
    """'Save' button: every file in the upload boxes, and the app's readings of them, under the company's name."""
    company = saved_docs.folder_name(ss.get("save_as", ""))
    if not company:
        ss["save_msg"] = ("error", "Type the company's name first.")
        return
    items, seen = [], set()
    for key, kind in UPLOAD_KINDS:
        v = ss.get(key)
        for f in (v if isinstance(v, list) else [v] if v else []):
            if (kind, f.name) not in seen:
                seen.add((kind, f.name))
                items.append((kind, f.name, f.getvalue()))
    sec_item, fps = _sec_pull_item()
    if not items and sec_item is None:
        ss["save_msg"] = ("error", "Upload the company's documents in the boxes below (or pull them from SEC) "
                                   "first, then save them.")
        return
    n = len(items) + len(sec_debt_state().get("refs") or []) * (sec_item is not None)
    datas = [d for _, _, d in items]
    if sec_item is not None:
        items.append(sec_item)
    items += [(saved_docs.READINGS, name, d) for name, d in _reading_files(datas, fps)]
    try:
        with st.spinner("Saving..."):
            saved_store().save(company, items)
    except Exception as e:                # noqa: BLE001  (see saved_store)
        ss["save_msg"] = ("error", f"Not saved: {e}")
        return
    ss["saved_version"] = ss.get("saved_version", 0) + 1
    ss["saved_company"] = company
    if sec_item is not None:
        sec_debt_state()["from_saved"] = company
    ss["save_msg"] = ("success", f"Saved {n} document{'s' if n != 1 else ''} for {company} "
                                 f"{saved_store().where}.")


def prepare_saved() -> None:
    """Start of every run (before the upload boxes read them): the picked company's saved readings are put back,
    and readings made since it was saved are added to it."""
    c = ss.get("saved_company")
    if not c or c == NONE_SAVED:
        return
    kinds = saved_listing().get(c)
    if kinds is None:
        return
    _restore_readings(c, kinds)
    _sync_readings(c, kinds)


def saved_companies_box() -> None:
    """End of the sidebar in both functions: pick a company to fill every upload box with its saved documents
    (the boxes above read the pick from the session, so they fill in the same run)."""
    st.header("Saved companies")
    store_status()
    listing = saved_listing()
    names = list(listing)
    if ss.get("saved_company") not in [NONE_SAVED] + names:
        ss["saved_company"] = NONE_SAVED
    st.selectbox("Load a company's saved documents", [NONE_SAVED] + names, key="saved_company",
                 help="Documents uploaded earlier for this company fill every upload box below, in both functions, "
                      "with what the app has already read from them. A file you upload yourself is used instead "
                      "of the saved one.")
    c = ss.get("saved_company")
    if c and c != NONE_SAVED:
        kinds = listing.get(c, {})
        shown = lambda k: (saved_sec_summary() if k == saved_docs.SEC_KIND else ", ".join(kinds[k]))  # noqa: E731
        st.caption(md("  \n".join(f"**{label}:** {shown(k)}" for k, label in saved_docs.KINDS.items()
                                    if kinds.get(k))))
        if not ss.get("save_as"):
            ss["save_as"] = c
    with st.expander("Save my uploads for next time"):
        st.text_input("Company name", key="save_as", placeholder="e.g. XPO")
        st.button("Save", on_click=save_uploads, type="primary", key="save_uploads")
        st.caption(f"Saves every file in the upload boxes below {saved_store().where}, with what the app has read "
                   "from them. Anyone using the app can then load them from the list above.")
    msg = ss.pop("save_msg", None)
    if msg:
        (st.success if msg[0] == "success" else st.error)(msg[1])


EXPORT_INTRO = """Builds CREDIT's underwriting model (the August 2026 template) for any US-listed company, fitted to the
company: its income statement and balance sheet use the company's own 10-K lines (split or combined as the Revenue and
Cost build tabs recommend), the cash flow statement is worked out from those lines, and schedules are added or changed
where the company needs them (a rental fleet, accumulated depreciation, intangibles, vehicle debt). Five years of 10-K
numbers, the last twelve months from the latest 10-Q, and five projected years. Every projection's reason is on the
Projection Explanations tab, and a cell note explains each line or schedule the template doesn't usually have. It is a
full model: the bond function can use it in place of your own (choose **Build the model from the company's filings**
there)."""

EXPORT_SOURCES = ("Numbers: SEC EDGAR, the figures the company tags in its 10-Ks and 10-Qs (free, nothing read by "
                  "AI); each bond's and loan's amount, rate and due year from the 10-K's tagged debt note. SOFR (actual, and "
                  "the Fed's projections) and market yields by rating: FRED. Share price: the one saved in the bond function's Equity cushion, if any. The "
                  "Segment analysis tab is replaced by the Revenue build and Cost build tabs (base case, with your "
                  "changes) when the 10-Ks are loaded: the model's revenue and costs then follow them, so its Adj. "
                  "EBITDA equals the builds' adjusted EBITDA every year. Otherwise it is the whole company on one "
                  "line.")

EXPORT_LEFT = ("**Worth checking against the documents you've read:** the 1st and 2nd lien leverage lines "
               "(Output: they follow the debt documents' liens), finance leases the debt lines may leave out (Output, "
               "Capital Leases), and add-backs from the investor presentation that the 10-K doesn't tag.")

EXPORT_LINES = [("Revenue", "revenue", 1), ("Cost of sales", "cogs", 1), ("SG&A and other operating costs", "sga", 1),
                ("Operating profit (EBIT)", "ebit", 1), ("D&A", "dna", 1), ("Interest expense", "int_expense", 1),
                ("Pre-tax profit", "pretax", 1), ("Taxes", "tax", 1), ("Cash", "cash", 1),
                ("Total assets", "assets", 1), ("Long-term debt", "lt_debt", 1), ("Total equity", "equity", 1),
                ("Operating cash flow", "cfo", 1), ("Capex", "capex", 1)]


def sec_company_list() -> list:
    """Every company SEC lists (saved to a file for a week by sec_facts)."""
    return sec_facts.companies()


def _mm(x) -> str:
    return "n.a." if x is None else f"{x / 1000:,.0f}"


BUILT_TAG = "built by Credit Wizard"
BUILD_SPINNER = ("Getting the 10-K and 10-Q numbers, statements and debt from SEC EDGAR, and SOFR, the Fed's "
                 "projections and market yields from FRED (the first time for a company this can take a minute)...")


def build_company_model(cik, ticker: str, answers: bool = True, workbook: bool = True):
    """The company's model from its filings (and the Revenue and Cost builds, if made): (b, xlsx bytes, fitted
    model or None, why it couldn't be fitted), or a message saying why nothing could be built. answers: the
    Projection building answers for this company go in (False: the app's own numbers, for the questions)."""
    facts, msg = sec_facts.load(cik, fetch=True, keep=mbuild.KEEP_TAGS)
    if facts is None:
        return msg
    mv, _ = market.load(str(cik).zfill(10), fetch=False)
    a_, c_ = ss.get("export_rev_build"), ss.get("export_cost_build")
    try:
        try:
            outlook = rate_outlook.load()
        except Exception:                                 # noqa: BLE001  (FRED down: the template's step)
            outlook = None
        b = mbuild.gather(facts, ticker, segments=a_, sofr=mbuild.sofr_history(), market=mv, costs=c_,
                          outlook=outlook)
    except ValueError as e:
        return str(e)
    pb = pb_for_model(b) if answers else None
    if pb is not None:
        pb_into_model(b, *pb)
    fit, why_not, data = None, "", None
    try:
        got = secst.annual(cik, b.years)
        if got is not None and got.statements.of(stmts.IS) and got.statements.of(stmts.BS):
            try:
                stack = debt_stack.read(cik)
            except Exception:                             # noqa: BLE001  (the debt data can't be read)
                stack = None
            fit = model_fit.build(b, got, stmts.layout(got.statements, None), a_, c_, stack=stack)
            if pb is not None:
                fqs = quest.fitted_questions(fit, [b.last_year + n for n in range(1, 6)])
                quest.apply_fitted(fit, fqs, pb[1])
                b.answers_explained = list(getattr(b, "answers_explained", None) or []) + \
                    quest.explanations(fqs, pb[1])
            if not all(ok for ok, _ in fit.checks):
                why_not = " ".join(t for ok, t in fit.checks if not ok)
                fit = None
        else:
            why_not = "the 10-K statement pages could not be read."
        data = model_fit.workbook(fit) if fit is not None and workbook else None
    except Exception as e:                       # the fitted model failed: the template model instead
        fit, why_not = None, f"({type(e).__name__}: {e})"
    if fit is None and workbook:
        data = mbuild.workbook(b)
    return b, data, fit, why_not


def company_picker(key: str, hint: str = "", label: str = "Company name or ticker"):
    """(ticker, name, cik) of the company typed in, or None (with a message when nothing matches)."""
    sec_hint(f"{key}_query", hint)
    q = st.text_input(label, key=f"{key}_query", placeholder="e.g. XPO or United Rentals")
    if not q.strip():
        return None
    rows = sec_company_list()
    if not rows:
        st.warning("SEC EDGAR's company list could not be reached. Try again in a minute.")
        return None
    found = sec_facts.find(q, rows)
    if not found:
        st.warning(md(f"No US-listed company matches '{q}'. Try its ticker, or its full name as SEC lists it."))
        return None
    pick = found[0]
    if len(found) > 1:
        pick = st.selectbox("Which company?", found, key=f"{key}_pick", format_func=lambda r: f"{r[1]} ({r[0]})")
    sec_remember(pick)
    return pick


def sec_pull_here(key: str, why: str) -> None:
    """Where the app asks for the company's 10-Ks or guidance: get them from SEC right here. The pull is the same
    one as the sidebar's and the Slides tab's, so it serves the whole app."""
    got = edgar_state("mr")
    with st.container(border=True):
        st.markdown(md(f"**Get them from SEC here** (no download needed): {why}"))
        if got.get("cik"):
            st.caption(md(f"Already pulled for {got.get('ticker') or got.get('name')}: "
                          + ", ".join(d.name for d in got.get("tenks", []) + got.get("guides", [])) + "."))
        pick = company_picker(f"{key}_sec", ss.get("bond_company_hint", ""), label="Ticker or company name")
        if pick and st.button("Pull the 10-Ks, the latest 10-Q and earnings release", key=f"{key}_sec_go"):
            with st.spinner("Reading the filings from SEC EDGAR: about 20 seconds the first time..."):
                edgar_pull("mr", pick)
            st.rerun()
        if got.get("error"):
            st.error(got["error"])


READ_COMPANY = [
    "**The latest 10-K:** Business (what it sells, to whom, through which segments), Risk Factors, MD&A (what "
    "drove revenue and margins), the segment note, the debt note, and Liquidity and Capital Resources.",
    "**The 10-K from two years before:** how the business, its segments and its debt have changed.",
    "**Every 10-Q since the latest 10-K:** the newest quarters and any change in the outlook.",
    "**The last 2–4 earnings call transcripts:** management's guidance, and what analysts keep asking about.",
    "**The latest investor presentation** (and investor day, if recent): targets and what drives each segment.",
    "**The bond indenture and the credit agreements** (revolver, term loan): covenants, baskets and how they "
    "define EBITDA.",
    "**8-Ks since the 10-K:** acquisitions, sales of businesses, refinancings and management changes.",
    "**Rating agency reports** (S&P, Moody's): through Bloomberg or the VT library.",
    "**The proxy statement (DEF 14A):** how management is paid, and so what it is pushed to deliver.",
]
READ_INDUSTRY = [
    "**2–3 peers' latest 10-Ks** (Business and Risk Factors): how competitors describe demand, pricing and costs.",
    "**The peers' latest earnings calls:** is the whole industry guiding up or down, or just this company?",
    "**An industry report:** the VT library's business databases (for example IBISWorld) cover market size, "
    "growth, the main costs and the biggest players.",
    "**The rating agencies' sector outlooks:** S&P and Moody's each publish one per industry, with the risks "
    "they watch.",
    "**The industry's demand data:** the FRED series the app uses for the company's industry (named below once "
    "you pick the company; also in the Revenue build's Industry demand check).",
    "**The industry's trade association and trade press:** volumes, prices and capacity news between filings.",
]

EXPORT_ADVICE = """**Recommended: build the model yourself.** This export is a strong starting point and a
check on your work, but the credit call is only as good as your understanding of the company. Before you build:
- **Learn every part of the Credit Wizard model function:** the Model Check and Consolidations, Projections, Revenue
  build and Cost build tabs, and what each check means for the model.
- **Read the documents below**, so you can build the projections properly, defend each one and know the industry
  the company competes in. Tick each one off as you go."""


def reading_lists() -> None:
    with st.container(border=True):
        st.markdown(md(EXPORT_ADVICE))
        left, right = st.columns(2)
        for col, title, items, key in ((left, "Read about the company", READ_COMPANY, "rc"),
                                       (right, "Read about the industry", READ_INDUSTRY, "ri")):
            with col:
                done = sum(bool(ss.get(f"{key}_{i}")) for i in range(len(items)))
                st.markdown(f"**{title}** ({done} of {len(items)} read)")
                for i, t in enumerate(items):
                    st.checkbox(md(t), key=f"{key}_{i}")


def industry_reading(cik) -> None:
    """The company's industry and the FRED demand series for it, under the reading list."""
    try:
        ind = deck_premake.industry_of(cik)
    except Exception:                                # noqa: BLE001  (SEC unreachable)
        ind = None
    if ind and ind in fred.DEMAND:
        sid, what = fred.DEMAND[ind]
        st.caption(md(f"Industry: **{ind}**. Its demand data on FRED: {what} (series {sid}, "
                      f"fred.stlouisfed.org/series/{sid})."))
    elif ind:
        st.caption(md(f"Industry: **{ind}**."))


def bond_build_box(have_uploads: bool) -> None:
    """Bond function, step 1: build the company's model from its filings and use it as the Base case."""
    if have_uploads:
        st.caption("Your uploaded models are used. Remove them to use a built model instead.")
        return
    st.caption("Builds a full Base case model from the company's 10-Ks and 10-Qs (and your Revenue and Cost builds, "
               "if you made them in the model function), the same model as the Full model export, and uses it "
               "here as your model. It's recommended to build your own: see the Full model export tab.")
    pick = company_picker("bm")
    if pick is None:
        return
    ticker, name, cik = pick
    if st.button(f"Build and use the model for {name}", key="bm_build", type="primary"):
        with st.spinner(BUILD_SPINNER):
            built = build_company_model(cik, ticker)
        if isinstance(built, str):
            st.warning(built)
            return
        b, data, fit, why_not = built
        with st.spinner("Working out the model's numbers, as Excel would (about 20 seconds)..."):
            try:
                values = model_values.calculate(data)
            except Exception as e:                       # noqa: BLE001
                st.warning(f"The model was built but its numbers couldn't be worked out here ({e}). Download it from "
                           "the Full model export tab, open and save it in Excel, and upload it above.")
                return
        ss["bond_built"] = (f"{b.ticker or 'Company'} Base case ({BUILT_TAG}).xlsx", values, data,
                            b.company)
        st.rerun()                                       # the page again, now with the built model loaded
    got = ss.get("bond_built")
    if got:
        st.success(md(f"Using the model built for **{got[3]}** as your Base case."))
        st.download_button("Download it (.xlsx)", got[2], key="bm_download", file_name=got[0],
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if st.button("Stop using it", key="bm_clear"):
            ss.pop("bond_built", None)
            st.rerun()


def show_export_tab(hint: str = "") -> None:
    st.subheader("Full model export")
    reading_lists()
    st.markdown(md(EXPORT_INTRO))
    st.caption(EXPORT_SOURCES)
    pick = company_picker("mx", hint)
    if pick is None:
        return
    ticker, name, cik = pick
    industry_reading(cik)
    have = ss.get("mx_result")
    if have and (have[0] != cik or len(have) != 5):
        have = None
    plans = ss.setdefault("mx_ltm_plans", {})
    if cik not in plans:
        try:
            plans[cik] = secst.ltm_check(cik)
        except Exception:                            # noqa: BLE001  (SEC unreachable: the build says so later)
            plans[cik] = None
    plan = plans[cik]
    if plan is not None:
        if plan.missing:
            st.warning(md("**LTM column:** an accurate last twelve months needs " + ", ".join(plan.missing) +
                          ", and SEC doesn't have it yet. The model will be built with the LTM column left blank."))
        else:
            st.info(md(f"**LTM column:** {plan.note} The LTM is built only if the 10-Q lines add up to its own net "
                       "income and totals; if not (or after a merger), the column is left blank and the app says why."))
    if st.button(f"Build the model for {name}", key="mx_build", type="primary"):
        with st.spinner(BUILD_SPINNER):
            built = build_company_model(cik, ticker)
        if isinstance(built, str):
            st.warning(built)
            return
        ss.mx_result = have = (cik, *built)
    if not have:
        st.caption("Press the button: it can take up to a minute the first time, and it can be done for as many "
                   "companies as you like.")
        return
    _, b, data, fit, why_not = have
    st.success(md(f"**{b.company}**: fiscal years {b.years[0][:4]}-{b.last_year} from its 10-Ks, the last twelve "
                  f"months to {b.ltm_end} and projections for {b.last_year + 1}-{b.last_year + 5}."))
    if b.cost_build is not None:
        st.info("Segment analysis tab: your Revenue build and Cost build, with live formulas. The model's revenue "
                "growth and costs are linked to them, so its Adj. EBITDA equals the builds' adjusted EBITDA every "
                "projected year. Changed a build since? Press the button again.")
    elif b.rev_build is not None:
        st.info("Segment analysis tab: your Revenue build, with live formulas, linked to the model's revenue growth. "
                "Open the Cost build tab and press the button again to bring in the costs too.")
    st.download_button("Download the model (.xlsx)", data, key="mx_download", type="primary",
                       file_name=f"{b.ticker or 'Company'}_CREDIT_Underwriting_Model.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.caption("Excel works out the projections when the file opens (it calculates the interest loop itself). "
               "Inputs are blue, as in the template; change any of them and everything below follows.")
    if fit is None:
        st.warning(md("The model couldn't be fitted to this company's own 10-K lines, so this file is the template "
                      f"layout (every 10-K line added into the template's rows). Why: {why_not}"))
    st.markdown("**Checks against the 10-Ks**")
    checks = list(b.checks)
    if fit is not None:                              # the template's row checks don't apply to the fitted model
        checks = fit.checks + [(ok, t) for ok, t in checks if not re.search(r"\brows? \d|interest expense is", t)]
    st.markdown(md("\n".join(f"- {'✓' if ok else '⚠'} {t}" for ok, t in checks) or "- Nothing to flag."))
    for n in (fit.notes if fit is not None else []) + list(b.notes):
        st.caption(n)
    if fit is not None and fit.judgment:
        with st.container(border=True):
            st.markdown("**Where this model needed the most judgment: check these first**")
            st.markdown(md("\n".join(f"{k}. **{t}.** {x}" for k, (t, x) in enumerate(fit.judgment, 1))))
    if fit is not None:
        with st.expander("How the model fits this company: each line and how it is projected"):
            st.markdown(md(_fit_lines(fit)))
        st.markdown(md(EXPORT_LEFT))
        return
    st.markdown("**The projections and why**")
    A = b.assumptions
    lines = [f"- **Revenue growth:** {b.segment_why}."]
    for k in ("gross_margin", "sga", "rnd", "tax", "capex", "dso", "dpo", "dio", "payout", "buybacks", "min_cash",
              "debt_rate", "current_portion", "issuance", "cash_spread"):
        a = A[k]
        lines.append(f"- **{a.label}:** {a.why}.")
    lines.append(f"- **SOFR:** {b.sofr_why}.")
    st.markdown(md("\n".join(lines)))
    st.markdown(md(EXPORT_LEFT))
    with st.expander("The actual years, and where each number came from ($ millions)"):
        cols = mbuild._cols(b.years) + [mbuild.LTM]
        heads = [y[:4] for y in b.years] + [f"LTM {b.ltm_end}"]
        out = ["| | " + " | ".join(heads) + " |", "|---" * (len(heads) + 1) + "|"]
        for label, key, _ in EXPORT_LINES:
            vals = b.hist.get(key, {})
            out.append(f"| {label} | " + " | ".join(_mm(vals.get(c)) for c in cols) + " |")
        st.markdown(md("\n".join(out)))
        src = []
        for label, key, _ in EXPORT_LINES:
            got = b.sources.get(key, {})
            if got:
                last = got.get(cols[-2]) or next(iter(got.values()))
                src.append(f"- **{label}:** {last}")
        st.markdown(md("\n".join(src)))
        st.caption("Lines the template has no row for are added into the 'other' line of their section, so every "
                   "total ties to the 10-K. One-offs (restructuring, impairments, deal costs) stay in operating "
                   "costs and are added back on the Adjusted EBITDA tab.")


def _fit_lines(f) -> str:
    """The fitted model's lines, in order, with how each is projected (plain English, for the export tab)."""
    out = ["**Income statement**"]
    for i in f.is_items:
        out.append(f"- **{i.name}:** {i.why or _FIT_WAY.get(i.way, i.way.replace('_', ' '))}.")
    out.append("\n**Balance sheet**")
    for i in f.bs_items:
        out.append(f"- **{i.name}:** {i.why or _FIT_WAY.get(i.way, i.way.replace('_', ' '))}.")
    out.append("\n**Cash flow statement:** worked out from the lines above: net income, non-cash costs, the change "
               "in each working-capital and other balance sheet line, capex and disposals from the PP&E schedule, "
               "and the debt, buybacks and dividends from their schedules. As in the template, the actual years are "
               "left blank.")
    return "\n".join(out)


_FIT_WAY = {"revenue_build": "from your Revenue build (Segment analysis tab)", "growth": "grows with revenue growth",
            "cost_build": "from your Cost build", "ppe_schedule": "from the PP&E schedule",
            "debt_schedule": "from the debt and interest schedules", "cash_flow": "last year's cash + the year's cash flow",
            "zero": "zero: a one-off", "flat": "held at last year's amount", "re_roll": "last year + net income − dividends",
            "equity_roll": "last year + stock pay − buybacks", "tax_avg": "the average tax rate of recent years"}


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


def R(label: str, cells: list, formula: str = "", hover: str = "", cls: str = "", href: str = "") -> dict:
    """One table row: name, cells, a small formula line under the name, and a hover tip on the ▸ arrow.
    href: the name is a link (e.g. '#cat-debt' jumps to that box)."""
    return {"label": label, "cells": cells, "formula": formula, "hover": hover, "cls": cls, "href": href}


# Every table drawn is also recorded here (with its section title and sheet) for the Excel download.
DECK_CHARTS: dict = {}       # the app's own charts for the full deck (deck_full.APP_CHARTS)
EXPORT = {"sheet": "Results", "title": "", "tab": "", "tables": [], "cards": [], "notes": {}, "charts": {}}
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
        "sheet": EXPORT["sheet"], "title": EXPORT["title"], "tab": EXPORT["tab"], "first": first,
        "columns": [str(c) for c in columns],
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
        if r.get("href"):
            name = f"<a href='{r['href']}' target='_self'>{name}</a>"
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



WRDS_TYPES = ["csv", "xlsx", "xls"]


def wrds_upload(key: str, label: str, how: str):
    """An upload box with where-to-get-it directions; the parsed file, or None (with the reason shown)."""
    up = st.file_uploader(label, type=WRDS_TYPES, key=key, help=how)
    st.caption(md(how))
    data, name = (up.getvalue(), up.name) if up is not None else (ss.get(key + "_given") or (None, None))
    if data is None:                                    # *_given: a (bytes, name) pair set by the tests
        return None
    try:
        return wf.read_table(data, name), name
    except wf.FileProblem as e:
        st.warning(md(f"{name}: {e}"))
        return None


IBES_HOW = ("**Where:** WRDS → IBES → IBES Academic → Summary History → Summary Statistics (Non-EPS, "
            "statsum_xepsus). Company: the ticker. Measures: **SAL** (revenue), **EBT** (EBITDA), **EBI** (EBIT). "
            "Fiscal period: annual. Output: .csv or Excel. All amounts are in $ millions.")


# IBES and Markit come from WRDS, which students can't use: their upload boxes stay hidden unless the secret
# WRDS_UPLOADS is set (e.g. WRDS_UPLOADS = "on" once someone with WRDS access can download the files).
WRDS_UPLOADS = bool(keys.secret("WRDS_UPLOADS"))
FORECASTS_FRESH_DAYS = 7          # analysts' forecasts change slowly: a saved copy this recent needs no new request


def forecast_button(cik: str, fetched: str) -> None:
    """Uses one of the day's requests on the shared Alpha Vantage key, only when pressed."""
    left = market.uses_left()
    try:
        age = (dt.date.today() - dt.date.fromisoformat(fetched)).days if fetched else None
    except ValueError:
        age = None
    fresh = age is not None and age < FORECASTS_FRESH_DAYS
    a, b = st.columns([1.4, 3], vertical_alignment="center")
    pressed = a.button("Get analysts' forecasts", key="get_forecasts", disabled=not cik or left == 0 or fresh,
                       help="Uses one of the day's requests on the shared Alpha Vantage key.")
    b.markdown(md(f"**{left} of {market.DAILY_LIMIT} uses left today.** Limited use per day for all users, so be "
                  "careful using it too much." + (f" The saved forecasts are under {FORECASTS_FRESH_DAYS} days old: "
                                                  "no need to use one." if fresh else "")))
    if pressed:
        with st.spinner("Getting the analysts' forecasts..."):
            _, _, _, msg = market.load_estimates(cik, fetch=True)
        ss.forecast_msg = msg
        st.rerun()


ANALYSTS_INTRO = ("What Wall Street's analysts expect, next to your projections: revenue and earnings per share "
                  "(EPS) for each year and the coming quarters, where the estimates are heading, how much analysts "
                  "disagree, and the net income their EPS implies. Projections well above the consensus need a "
                  "reason; well below it may be too cautious.")


def model_lines(m) -> tuple:
    """({year: revenue $mm}, {year: net income $mm}) of a team model's projected years."""
    rev, ni = {}, {}
    for pp in (m.projected if m else []):
        for key, out in (("revenue", rev), ("net_income", ni)):
            v = m.value(key, pp.key) if m.lines.get(key) else None
            if v is not None:
                out[pp.year] = v / 1000.0
    return rev, ni


def build_lines() -> dict:
    """{year: revenue $mm} from the Revenue build when it has been made this visit (no model needed)."""
    a = ss.get("export_rev_build")
    if a is None:
        return {}
    k = 1 / 1000.0 if "thousand" in str(a.units).lower() or "000" in str(a.units) else 1.0
    return {y: a.total[y] * k for y in a.projected if a.total.get(y) is not None}


def analysts_company() -> tuple:
    """(cik, name) of the company the forecasts are for: the one pulled from SEC, else the model's own company."""
    core = ss.get("sec_core") or {}
    if core.get("cik"):
        return str(core["cik"]), core.get("ticker") or core.get("name", "")
    for name in (ss.get("sec_ticker"), ss.get("analysts_company_name"),
                 "XPO" if ss.get("review_sample") or ss.get("seg_sample") else ""):
        if name:
            found = dh.lookup_sic(name, online=False) or dh.lookup_sic(name)
            if found:
                return str(found["cik"]), name
    return "", ""


def show_analysts(ours_rev: dict, ours_ni: dict, ours_label: str, models_for_ibes=None) -> None:
    """The analysts' forecasts against the projections: every figure the free source gives."""
    st.markdown("#### Analysts' forecasts")
    st.caption(ANALYSTS_INTRO)
    cik, name = analysts_company()
    if not cik:
        note("Pick the company in an SEC box on the left (or upload its model) to see the analysts' forecasts.",
             small=True)
        return
    fc, ticker, fetched, msg = market.load_estimates(cik)
    if keys.secret(keys.ALPHA_VANTAGE):
        forecast_button(cik, fetched)
    if ss.get("forecast_msg"):
        st.warning(md(ss.pop("forecast_msg")))
    hit = market.saved_estimates(cik)
    ests = analysts.parse(hit.get("raw"))
    ys = [e for e in analysts.years(ests) if e.revenue or e.eps is not None]
    if not ys:
        note(msg or "No forecasts for this company.", small=True)
        return
    cols = [e.label for e in ys]

    def money_(v):
        return C(f"${v:,.0f}mm" if v else "n.a.")

    def diff(ours, cons):
        if ours is None or not cons:
            return C("n.a.")
        d = ours / cons - 1
        return C(f"{d * 100:+.1f}%", flags.RED if abs(d) > 0.10 else "")
    # 1. revenue and EPS
    rows = [R("Revenue: consensus (average)", [money_(e.revenue) for e in ys]),
            R("Range (lowest to highest analyst)",
              [C(f"${e.revenue_low:,.0f}-{e.revenue_high:,.0f}mm" if e.revenue_low and e.revenue_high else "n.a.")
               for e in ys]),
            R("Analysts", [C(str(e.revenue_analysts or "n.a.")) for e in ys])]
    if ours_rev:
        rows += [R(f"Revenue: {ours_label}", [money_(ours_rev.get(e.year)) for e in ys]),
                 R("Difference", [diff(ours_rev.get(e.year), e.revenue) for e in ys], cls="total")]
    g = analysts.growth(ests)
    ours_g = {y: ours_rev[y] / ours_rev[y - 1] - 1 for y in ours_rev if y - 1 in ours_rev and ours_rev[y - 1]}
    if g:
        rows.append(R("Revenue growth: consensus", [C(f"{g[e.year]:+.1%}" if e.year in g else "n.a.") for e in ys]))
        if ours_g:
            rows.append(R(f"Revenue growth: {ours_label}",
                          [C(f"{ours_g[e.year]:+.1%}" if e.year in ours_g else "n.a.") for e in ys]))
    rows += [R("EPS: consensus (average)", [C(f"${e.eps:.2f}" if e.eps is not None else "n.a.") for e in ys]),
             R("EPS range", [C(f"${e.eps_low:.2f}-{e.eps_high:.2f}" if e.eps_low is not None and e.eps_high
                               is not None else "n.a.") for e in ys]),
             R("EPS analysts", [C(str(e.eps_analysts or "n.a.")) for e in ys]),
             R("How much analysts disagree (range ÷ average)",
               [C("revenue " + (f"{e.spread('revenue'):.0%}" if e.spread("revenue") is not None else "n.a.")
                  + ", EPS " + (f"{e.spread('eps'):.0%}" if e.spread("eps") is not None else "n.a."),
                  flags.RED if max(e.spread("revenue") or 0, e.spread("eps") or 0) > analysts.WIDE else "")
                for e in ys])]
    shares = (hit.get("shares") or 0) / 1e6
    if shares:
        ni = {e.year: analysts.implied_net_income(e, shares) for e in ys}
        rows.append(R("Net income the EPS implies (worked out)", [money_(ni[e.year]) for e in ys],
                      hover=f"EPS × {shares:,.1f}mm shares outstanding ({hit.get('shares_form', 'filing')} cover, "
                            f"{hit.get('shares_date', '')}), as the app works it out."))
        rows.append(R("Net margin the consensus implies", [C(f"{ni[e.year] / e.revenue:.1%}" if ni[e.year] and
                                                            e.revenue else "n.a.") for e in ys]))
        if ours_ni:
            rows += [R(f"Net income: {ours_label}", [money_(ours_ni.get(e.year)) for e in ys]),
                     R("Difference ", [diff(ours_ni.get(e.year), ni[e.year]) for e in ys], cls="total")]
    table(cols, rows, first="Fiscal year")
    red = any(e.year in ours_rev and e.revenue and abs(ours_rev[e.year] / e.revenue - 1) > 0.10 for e in ys)
    lines = [("Red: more than 10% away from the consensus. Check the assumptions behind those years."
              if red else "Your revenue is within 10% of the consensus in every year both cover.") if ours_rev
             else "Upload your model (or make the Revenue build) to compare your projections.",
             analysts.growth_reading(g, ours_g), analysts.spread_reading(ests)]
    bullets([x for x in lines if x])
    # 2. where the estimates are heading
    trend = [e for e in ys if any(e.eps_ago.get(d) is not None for d in analysts.AGO)]
    if trend:
        st.markdown("**Where the estimates are heading (EPS)**")
        rows = [R(f"Change on {d} days ago", [C(f"{e.change(d):+.1%}" if e.change(d) is not None else "n.a.",
                                                 flags.RED if (e.change(d) or 0) < -0.02 else "") for e in trend])
                for d in analysts.AGO]
        rows += [R("Analysts raising / cutting, last 7 days", [C(f"{e.up[7]} / {e.down[7]}") for e in trend]),
                 R("Analysts raising / cutting, last 30 days", [C(f"{e.up[30]} / {e.down[30]}") for e in trend])]
        table([e.label for e in trend], rows, first="Fiscal year")
        t = analysts.trend_reading(ests)
        if t:
            bullets([t])
    # 3. the coming quarters
    qs = analysts.quarters(ests, dt.date.today().isoformat())[:4]
    if qs:
        st.markdown("**The coming quarters**")
        table([q.label for q in qs],
              [R("Revenue: consensus", [money_(q.revenue) for q in qs]),
               R("EPS: consensus", [C(f"${q.eps:.2f}" if q.eps is not None else "n.a.") for q in qs]),
               R("Analysts (revenue / EPS)", [C(f"{q.revenue_analysts or '?'} / {q.eps_analysts or '?'}")
                                              for q in qs])], first="Quarter")
        note("The next earnings release is the first check on these: a miss on the coming quarter usually moves "
             "the yearly estimates too.", small=True)
    note("The free source gives revenue and earnings-per-share forecasts, not EBITDA, capex or cash flow.",
         small=True)
    st.caption(md(f"Source: analysts' estimates from Alpha Vantage ({ticker or name}), saved {fetched or 'n.a.'}."))
    if WRDS_UPLOADS and models_for_ibes:
        show_ibes(models_for_ibes)


def show_consensus(models, terms) -> None:
    """The bond function points to the Projections tab, where the forecasts now sit."""
    note("Analysts' forecasts: see the Projections tab of *Analyze and improve the model*, next to the "
         "projections they check.", small=True)


def show_ibes(models) -> None:
    st.markdown("**IBES consensus (from WRDS), with EBITDA**")
    got = wrds_upload("ibes_file", "Upload the IBES consensus file", IBES_HOW)
    if got is None:
        return
    df, name = got
    try:
        f = wf.read_ibes(df)
    except wf.FileProblem as e:
        st.warning(md(f"{name}: {e}"))
        return
    m = models[0] if models else None
    proj = [pp for pp in m.projected] if m else []
    years = sorted({y for v in f.values.values() for y in v})
    rows = []
    for measure, keys_ in (("Revenue", ("revenue",)), ("EBITDA", ("adj_ebitda", "ebitda")), ("EBIT", ())):
        cons = f.values.get(measure)
        if not cons:
            continue
        key = next((k for k in keys_ if m and m.lines.get(k)), None)
        ours = {pp.year: m.value(key, pp.key) / 1000.0 for pp in proj if key and m.value(key, pp.key) is not None}
        n = max((c.analysts or 0) for c in cons.values())
        rows.append(R(f"{measure}: consensus (median)", [C(f"${cons[y].median:,.0f}mm" if y in cons else "n.a.",
                                                            hover=(f"{cons[y].analysts or '?'} analysts, as of "
                                                                   f"{cons[y].as_of}; range ${cons[y].low or 0:,.0f}"
                                                                   f"-{cons[y].high or 0:,.0f}mm") if y in cons
                                                            else "") for y in years],
                      hover=f"Up to {n} analysts."))
        if ours:
            label = {"adj_ebitda": "Adjusted EBITDA", "ebitda": "EBITDA", "revenue": "Revenue"}[key]
            rows.append(R(f"{measure}: your base case ({label})",
                          [C(f"${ours[y]:,.0f}mm" if y in ours else "n.a.") for y in years]))
            rows.append(R("Difference", [C("n.a." if y not in ours or y not in cons or not cons[y].median else
                                           f"{(ours[y] / cons[y].median - 1) * 100:+.1f}%",
                                           flags.RED if y in ours and y in cons and cons[y].median and
                                           abs(ours[y] / cons[y].median - 1) > 0.10 else "") for y in years],
                          cls="total"))
    if not rows:
        st.warning("The file has no revenue or EBITDA forecasts for these years.")
        return
    table([str(y) for y in years], rows, first="Fiscal year")
    big = [r for r in rows if r["label"] == "Difference" and any(c.get("color") for c in r["cells"])]
    note(("Red: more than 10% away from the consensus. Check the assumptions behind those years." if big else
          "Your base case is within 10% of the consensus in every year shown.") +
         " IBES EBITDA follows each analyst's own definition, closer to reported than adjusted EBITDA.", small=True)
    st.caption(f"Source: IBES Summary History via WRDS ({name}){', ' + f.company if f.company else ''}.")



def show_modeling_function() -> None:
    """The second function: checks on the team's model. Suggestions only; the model is never changed."""
    prepare_saved()
    with st.sidebar:
        st.header("1. Your model")
        up = st.file_uploader("Upload your model (.xlsx)", type=["xlsx"], key="review_upload")
        if up is None and saved("model"):
            up = saved("model")[0]
            using_saved([up])
        st.checkbox("Use the XPO sample model", key="review_sample", disabled=up is not None,
                    help="To try the checks. Ignored when you upload your own file.")
        st.header("2. The company's 10-Ks")
        tenks = st.file_uploader("Upload the 10-Ks (.pdf)", type=["pdf"], accept_multiple_files=True,
                                 key="seg_upload")
        pulled = edgar_box("mr", st)
        if not tenks and pulled.get("tenks"):
            tenks = pulled["tenks"]
        elif not tenks:
            tenks = saved("tenks")
            using_saved(tenks)
        st.checkbox("Use the XPO sample 10-Ks (2025 and 2023)", key="seg_sample", disabled=bool(tenks),
                    help="Readings of XPO's 2025 and 2023 10-Ks, already checked, to try the comparison.")
        st.caption("The latest 10-K and the one from two years earlier give five years.")
        st.header("3. Management's guidance")
        guides = st.file_uploader("Upload the earnings call transcript, investor presentation and 10-Q (.pdf)",
                                  type=["pdf"], accept_multiple_files=True, key="gd_upload")
        if not guides:
            guides = saved("guidance")
            using_saved(guides)
        guides = (guides or []) + paste_box("gd", st) + (pulled.get("guides") or [])
        st.checkbox("Use the XPO sample (Q3 2026 call, presentation and 10-Q)", key="gd_sample",
                    disabled=bool(guides), help="Readings of XPO's Q3 2026 documents, already checked.")
        guides = with_outlook(guides, tenks or [], bool(ss.get("gd_sample")))
        st.caption("The most recent ones: guidance changes every quarter.")
        saved_companies_box()
    if up is not None:
        data, name = up.getvalue(), up.name
    elif ss.get("review_sample") and SAMPLE_MODEL.exists():
        data, name = SAMPLE_MODEL.read_bytes(), SAMPLE_MODEL.name
    else:
        data, name = None, None
    with st.container(key="model_tabs"):
        check_tab, proj_tab, rev_tab, cost_tab, pb_tab, export_tab = st.tabs(list(MODEL_TABS))
    with st.container(key="model_tab_script"):
        st.iframe(MODEL_TAB_SCRIPT, height=1)
    if data is None and not tenks and not ss.get("seg_sample"):
        with check_tab:
            st.markdown(MODEL_PURPOSE)
            documents_needed()
            st.divider()
            st.markdown(MODEL_STEPS)
            st.info("Upload your model on the left to see the suggestions, or the company's 10-Ks for the segment "
                    "analysis. No model yet? The Full model export tab builds a full one from the company's filings.")
        for tab, k in ((proj_tab, "nomodel_proj"), (rev_tab, "nomodel_rev"), (cost_tab, "nomodel_cost")):
            with tab:
                st.info("Upload your model or the company's 10-Ks on the left first.")
                sec_pull_here(k, "the company's 10-Ks, latest 10-Q and earnings release.")
        with proj_tab:
            with st.container(border=True):
                show_analysts({}, {}, "")
        with pb_tab:
            st.markdown(md(PB_INTRO))
            st.info("Upload the company's 10-Ks on the left (or tick the XPO sample) and read them in the first tab: "
                    "the questions are made from them.")
            sec_pull_here("nomodel_pb", "the 10-Ks the questions are made from.")
        with export_tab:
            show_export_tab()
        return
    with pb_tab:
        show_pb_tab(tenks or [], bool(ss.get("seg_sample")), guides or [], bool(ss.get("gd_sample")))
    with rev_tab:
        show_segment_tab(tenks or [], bool(ss.get("seg_sample")), guides or [], bool(ss.get("gd_sample")))
    with cost_tab:
        show_cost_tab(tenks or [], bool(ss.get("seg_sample")), guides or [], bool(ss.get("gd_sample")))
    with export_tab:
        show_export_tab("XPO" if ss.get("review_sample") or ss.get("seg_sample") else "")
    if data is None:
        with proj_tab:
            with st.container(border=True):
                show_analysts(build_lines(), {}, "your Revenue build")
        for tab in (check_tab, proj_tab):
            with tab:
                st.info("This tab checks your own model against the filings, so it needs your model (upload it on "
                        "the left). No model yet? The Revenue build and Cost build tabs need only the 10-Ks, and the "
                        "Full model export tab builds the full model from the company's filings (the bond function can "
                        "use it too).")
        return
    with st.spinner("Checking the model..."):
        res = review_model(data, name)
    with check_tab:
        with st.container(border=True):
            show_findings(res)                # errors in the model first
        with st.container(border=True):
            got = show_tenk_section(data, name, tenks or [], bool(ss.get("seg_sample")))
        with st.container(border=True):
            show_statement_section(data, name, got, "layout")
    with proj_tab:
        with st.container(border=True):
            show_statement_section(data, name, got, "howto")
        with st.container(border=True):
            show_guidance_section(data, name, got, res, guides or [], bool(ss.get("gd_sample")))
        with st.container(border=True):
            try:
                m = load_model_bytes(name, data)
            except Exception as e:                  # noqa: BLE001  (a model the loader can't read: no comparison)
                ss["analysts_model_problem"] = f"{type(e).__name__}: {e}"
                m = None
            rev_, ni_ = model_lines(m)
            show_analysts(rev_, ni_, "your model", [m] if m else None)


INTRO = ROOT / "assets" / "intro.html"
if not ss.get("intro_seen") and INTRO.exists() and not os.environ.get("CREDIT_NO_INTRO"):
    ss["intro_seen"] = True              # once per visit: the wizard, the spell, the deck (click to skip)
    art = base64.b64encode((ROOT / "assets" / "intro.svg").read_bytes()).decode()
    st.html(INTRO.read_text(encoding="utf-8").replace("{{ART}}", "data:image/svg+xml;base64," + art))

with st.container(key="cw_head"):
    head_l, head_r = st.columns([1, 6], vertical_alignment="center")
    if LOGO.exists():
        head_l.image(str(LOGO), width=110)
    head_r.title("Credit Wizard")
ss.setdefault("function", MODEL_FUNCTION)
FUNCTION = st.radio("Which function do you want to use?", [MODEL_FUNCTION, BOND_FUNCTION], key="function",
                    horizontal=True, captions=["Checks your model against the filings, or builds a full model "
                                               "from them.",
                                               "Covenants, debt capacity, recovery and value, from your model (or "
                                               "one the app builds) and the company's documents."])
if FUNCTION == MODEL_FUNCTION:
    show_modeling_function()
    st.stop()
st.divider()

prepare_saved()
with st.sidebar:
    st.header("1. Your models")
    uploads = st.file_uploader("Upload your model files (.xlsx), one per scenario", type=["xlsx"],
                               accept_multiple_files=True, key="model_uploads")
    if not uploads:
        uploads = saved("bond_models")
        using_saved(uploads)
    ss.setdefault("use_samples", False)      # off at the start: nothing is shown until you load something
    built_model = ss.get("bond_built") if not uploads else None
    use_samples = st.checkbox("Use the XPO sample models (Base + Downside)", key="use_samples",
                              disabled=bool(uploads) or bool(built_model),
                              help="To try the app. Ignored when you upload your own files.")
    with st.expander("No model yet? Build the model from the company's filings", expanded=False):
        bond_build_box(bool(uploads))
        built_model = ss.get("bond_built") if not uploads else None
    models_box = st.container()     # how each model was read (filled once the models are loaded)

    docs_box = st.container()       # 2. company documents   (filled below, once that code is defined)
    read_box = st.container()       # 3. reading them with an AI chat
    company_box = st.container()    # 4. which company the Results tab shows
    with st.container():            # 5. saved companies, at the end
        saved_companies_box()


# ================================================ load models (fail loudly)

model_errors = []
models = []
model_files = []        # (name, bytes) for each loaded model, in the same order
sources = [(f.name, f.getvalue()) for f in uploads] if uploads else \
    [(built_model[0], built_model[1])] if built_model else \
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
    with models_box.expander("How your model was read", expanded=False):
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

    subheader = info = markdown = caption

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
    if p is not None and grade is not None and sp_grade(float(p))[0] != grade:
        p = None                       # the saved % belongs to an older grade: the grade picked now wins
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
    c1, c2, c3 = st.columns([1.1, 1.3, 1])
    c1.selectbox("S&P issuer rating", SP_RATINGS, key=f"sp_rating_{v}")
    c1.caption("The company's overall S&P rating: picks the market spread and default rates used elsewhere.")
    c2.selectbox("S&P recovery rating on our bond", SP_GRADES, key=f"sp_grade_{v}",
                 format_func=lambda g: g if g == SP_NO_GRADE else f"'{g}' ({grade_range(g)} back)")
    c2.caption("From '1+' (all of it back) to '6' (0-10% back). Moves our bond's rating up or down from the "
               "issuer's (e.g. '2' = one notch up).")
    c3.text_input("Date of the S&P report (optional)", key=f"sp_date_{v}", placeholder="e.g. 2026-03-15")
    c3.caption("Shows how old the numbers are.")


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
        "issue_date": as_date(i.get("issue_date")),
        "note": i.get("note", ""), **src_cols(i.get("source"))} for i in c.get("instruments", [])],
        columns=["id", "name", "principal_mm", "commitment_mm", "maturity_date", "issue_date", "rate_pct",
                 "rate_type",
                 "sofr_margin_pct", "secured", "basket", "is_revolver",
                 "is_latest_secured_borrowing", "note", "source_doc", "page", "section", "quote"])
    doc_keys = list(base["terms"].get("documents", {})) + ["10q"]
    rows = editor(df, "debt", {
        "id": st.column_config.TextColumn("Id"),
        "name": st.column_config.TextColumn("Instrument", required=True, width="medium"),
        "principal_mm": st.column_config.NumberColumn("Outstanding $mm", required=True),
        "commitment_mm": st.column_config.NumberColumn("Commitment $mm (revolver)"),
        "maturity_date": st.column_config.DateColumn("Matures"),
        "issue_date": st.column_config.DateColumn("Issued", help="When the bond was issued: the refinancing "
                                                  "rate uses its spread over Treasuries on that day."),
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
            "issue_date": iso(row.get("issue_date")),
            "rate": from_pct(row.get("rate_pct")), "rate_type": row.get("rate_type") or "fixed",
            "sofr_margin": from_pct(row.get("sofr_margin_pct")), "secured": back.get(row.get("secured")),
            "basket": row.get("basket"), "is_revolver": bool(row.get("is_revolver")),
            "is_latest_secured_borrowing": bool(row.get("is_latest_secured_borrowing")),
            "note": row.get("note") or "", "source": src_from(row, "10q")})

    ui = st if draw == "recovery" else quiet
    est = None
    if not rec_est.has_sp_assumptions(r):          # no S&P report: start from the app's own estimate (S&P method)
        try:
            company = (base.get("terms") or {}).get("company") or r.get("company") or ""
            found = dh.lookup_sic(company, online=False) or dh.lookup_sic(company)
            est = rec_est.estimate(capital_structure_from_dict(c), models[0] if models else None,
                                   dh.industry_of_sic(found["sic"]) if found else None)
            r["assumptions"].update(est.assumptions)
            r["source"] = {"document": "Estimated by Credit Wizard from your model and the 10-Q (S&P's method)",
                           "url": "", "criteria": "Recovery Rating Criteria For Speculative-Grade Corporate "
                                                  "Issuers (approach)", "date": "today"}
        except Exception:                          # noqa: BLE001  (a debt table still being filled in)
            est = None
    refreshed = None
    if est is None:                                # an S&P report more than a year older than the debt table
        try:
            refreshed = rec_est.refresh_old_report(r, capital_structure_from_dict(c), models[0] if models else None)
        except Exception:                          # noqa: BLE001  (a debt table still being filled in)
            refreshed = None
    a = r["assumptions"]
    v = ss.bundle_version
    if refreshed is not None:
        ui.info(md(f"**S&P's report is from {r['source'].get('date', '')}, more than a year before the 10-Q**, so the "
                   "app redid EBITDA at default and priority claims for today's debt, the way S&P's criteria do. "
                   "S&P's multiple, asset value and other figures are kept. Enter S&P's latest report when you have "
                   "it."))
        ui.markdown(md("\n".join(f"- **{lab}:** {refreshed.how[k]}" for k, lab in (
            ("ebitda_at_emergence", "EBITDA at default"), ("priority_claims", "Priority claims")))))
        ui.caption(md("EBITDA at default = " + " + ".join(f"{n} {money(x)}" for n, x in refreshed.parts)
                      + f" = **{money(sum(x for _, x in refreshed.parts))}**."))
    if est is not None:
        ui.info(md("**No S&P recovery report entered, so the app worked out each starting number itself**, the way "
                   "S&P's recovery criteria do. Change any box below; S&P's own numbers are better when you have "
                   "its report."))
    c1, c2, c3 = ui.columns(3)
    a["ebitda_at_emergence"] = from_mm(c1.number_input("EBITDA at default ($mm)", value=float(to_mm(a.get("ebitda_at_emergence")) or 0), key=f"r1_{v}"))
    a["ebitda_multiple"] = c2.number_input("EBITDA multiple (x)", value=float(a.get("ebitda_multiple") or 5.0), step=0.25, key=f"r2_{v}")
    a["discrete_asset_value"] = from_mm(c3.number_input("Discrete asset value ($mm, after realization)", value=float(to_mm(a.get("discrete_asset_value")) or 0), key=f"r3_{v}"))
    a["admin_cost_pct"] = from_pct(c1.number_input("Admin costs (%)", value=float(to_pct(a.get("admin_cost_pct")) or 5), key=f"r4_{v}"))
    a["priority_claims"] = from_mm(c2.number_input("Priority claims ($mm)", value=float(to_mm(a.get("priority_claims")) or 0), key=f"r5_{v}"))
    a["revolver_draw_at_default"] = from_pct(c3.number_input("Revolver drawn at default (%)", value=float(to_pct(a.get("revolver_draw_at_default")) or 85), key=f"r6_{v}"))
    if est is not None:
        ui.markdown("**How each starting number was worked out**")
        ui.markdown(md("\n".join(f"- **{lab}:** {est.how[k]}" for k, lab in (
            ("ebitda_at_emergence", "EBITDA at default"), ("ebitda_multiple", "EBITDA multiple"),
            ("discrete_asset_value", "Discrete asset value"), ("admin_cost_pct", "Admin costs"),
            ("priority_claims", "Priority claims"), ("revolver_draw_at_default", "Revolver drawn at default")))))
        ui.caption(md("EBITDA at default = " + " + ".join(f"{n} {money(x)}" for n, x in est.parts)
                      + f" = **{money(sum(x for _, x in est.parts))}**."))
    src = r.get("source", {})
    ui.caption(md(f"Source: {src.get('document', '')} ({src.get('date', '')}); criteria: {src.get('criteria', '')}. "
                  f"{src.get('url', '')}"))
    return c, r




def card(label: str, value: str, sub: str = "", kind: str = "plain", explain: str = "") -> str:
    """One number card. `explain` shows on hovering the ⓘ next to the label."""
    EXPORT["cards"].append(R(label, [C(value), C(sub)]))
    lab = esc(label) + (tip("<span class='arw'>ⓘ</span>", explain) if explain else "")
    return (f"<div class='card {kind}'><div class='cl'>{lab}</div><div class='cv'>{esc(value)}</div>"
            f"<div class='cs'>{esc(sub)}</div></div>")


def cards(*items: str) -> None:
    flush_cards()
    st.markdown(f"<div class='cards'>{''.join(items)}</div>", unsafe_allow_html=True)


SECTION_NO = [0]        # a key for each section's title bar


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
    SECTION_NO[0] += 1
    with st.container(key=f"sechead_{SECTION_NO[0]}"):
        left, right = st.columns([6, 1], vertical_alignment="center")
        left.subheader(title + ("  :orange-badge[ESTIMATE]" if estimate else ""))
        if srcs:
            with right.popover("Sources", help="Document, PDF page, section and quote"):
                for s in srcs:
                    page = f", p.{s.page}" if s.page else ""
                    st.markdown(md(f"**{s.document}{page}** · {s.section}"))
                    st.caption(md(f"“{s.quote}”"))
    if intro:
        note(intro)


def sub(a, b):
    return None if a is None or b is None else a - b


# ------------------------------------------------------ rate change controls

def shock_values(key: str) -> tuple:
    return float(ss.get(f"{key}_bp") or 0), ss.get(f"{key}_mode", FLOATING)


def model_sofr(models):
    """(SOFR as a fraction, the year) from the first model's first projected year, if it has a SOFR row."""
    try:
        m = models[0]
        p0 = m.projected[0].key
        v = m.value("sofr", p0) if m.lines.get("sofr") else None
        return (v, p0) if v is not None else None
    except Exception:
        return None


def sofr_check() -> str:
    """Today's SOFR from FRED next to the model's, as a hint for the rate change."""
    s = fred_series((fred.SOFR,), dt.date.today().isoformat()).get(fred.SOFR)
    if not s or not s.latest():
        return ""
    day, today = s.latest()
    ms = ss.get("model_sofr")
    head = f"**SOFR today: {today:.2f}%** ({day}, [FRED]({s.url}))"
    if not ms:
        return head + ". Your model has no SOFR row to compare with."
    gap = round(today - ms[0] * 100, 2) * 100
    return (head + f" vs. **{ms[0] * 100:.2f}%** in your model for {ms[1]}. " +
            (f"To see today's rate instead, enter **{gap:+.0f}bp** on floating-rate debt." if abs(gap) >= 5 else
             "About the same."))


def shock_controls(key: str, what: str) -> None:
    """Rate-change inputs placed right under the table they change."""
    a, b, c = st.columns([1.3, 2.2, 4])
    a.number_input("Rate change (bp)", value=0, step=25, key=f"{key}_bp",
                   help=f"Changes the {what} table just above. Positive = rates go up. 0 = no change.")
    b.radio("Apply it to", [FLOATING, ALL_DEBT], format_func=MODE_SHORT.get, key=f"{key}_mode", horizontal=True)
    hint = sofr_check()
    if hint:
        c.caption(hint)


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


def show_if_broken(c, terms) -> None:
    """'If broken': what failing this test stops the company doing, each line with its page (quote on hover)."""
    items, sourced = breach.if_broken(c, terms)
    if not items:
        return
    lines = []
    for text, src in items:
        cite = (" " + tip(f"<span class='src'>({esc(src.document)}, p.{src.page}, {esc(src.section)})</span>",
                          f"“{src.quote}”") if src else "")
        lines.append(f"<li>{esc(text)}{cite}</li>")
    tag = "" if sourced else " <i>(general rule: check the agreement)</i>"
    st.markdown(f"<div class='note small'><b>If broken:</b>{tag}<ul style='margin:2px 0 6px 0'>"
                f"{''.join(lines)}</ul></div>", unsafe_allow_html=True)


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
        show_if_broken(c, terms)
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


def show_permissions(s, terms, p, choice, home: str = "") -> None:
    """The permission tests; home ('liens' or 'rp') keeps only that category's."""
    ks = s.periods
    by_name = {c.name: c for c in terms.covenants}
    mine = lambda c: c is not None and (not home or K._covenant_home(c) == home)
    perms0 = [m for m in (s.permissions[ks[0]] if ks else []) if m.display != "Not in force"
              and mine(by_name.get(m.label))]
    if not perms0:
        return
    what = {"liens": ": secured debt", "rp": ": payouts"}.get(home, " (permissions)")
    section(f"What the bond lets {terms.company} do{what}",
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
    for c in [c for c in terms.covenants if not c.active and mine(c)]:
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
            intro=f"How much more debt {terms.company} could borrow under the bond's rules: (1) ratio debt, which "
                  "the FCCR test allows, plus what is left of (2) the bank-loan basket and (3) the general debt "
                  "basket. The more it can borrow, the "
                  "more lenders can end up ahead of us or beside us.")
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
    capacity_explainer(s, terms, ks, caps, bp, mode, result, lim)
    reading = cm.capacity_reading(s, terms)
    if reading:
        st.markdown(f"<div class='note' style='margin:4px 0 6px 0'><b>What this means for {esc(terms.company)}:</b> "
                    f"{esc(' '.join(reading))}</div>", unsafe_allow_html=True)
    comment(cm.capacity(s, terms))
    shock_caption(bp, mode)
    shock_controls(key, "new debt capacity")


MATURITY_TITLE = "Debt maturities and revolver"


def show_maturities(cap_) -> None:
    """Bars by year of the debt coming due, by kind, with the revolver's full commitment in the year it matures
    (the same view as Bloomberg's DDIS screen). Drawn once (it does not depend on the scenario); it also goes in
    the downloads and on its own slide."""
    if HIDDEN["on"]:
        return
    prof = maturities.profile(cap_)
    if prof is None:
        return
    years = [str(y) for y in prof.years]
    key = dict(zip(years, prof.years))
    st.markdown(f"#### {MATURITY_TITLE}")
    note("When each piece of debt comes due, from the debt table (the same view as Bloomberg's DDIS screen), every "
         "loan, bond, finance lease and other debt included. The revolver shows its full commitment in the year it "
         "matures: the drawn part is debt, the undrawn part is money the company can still borrow until then. "
         "Hover over a bar for what it is.", small=True)
    order = {k: n for n, k in enumerate(prof.kinds)}
    df = pd.DataFrame([{"Year": y, "Kind": k, "Amount": v / 1000.0, "Order": order[k],
                        "What": "; ".join(prof.items.get(key[y], []))}
                       for k in prof.kinds for y, v in zip(years, prof.amounts[k]) if v])
    x = alt.X("Year:N", scale=alt.Scale(domain=years), title=None, axis=alt.Axis(labelAngle=0))
    bars = alt.Chart(df).mark_bar(size=34, stroke="white", strokeWidth=1).encode(
        x=x, y=alt.Y("sum(Amount):Q", title="$mm", axis=alt.Axis(format=",.0f")),
        color=alt.Color("Kind:N", scale=alt.Scale(domain=prof.kinds,
                                                  range=[maturities.COLOURS[k] for k in prof.kinds]),
                        legend=alt.Legend(orient="top", title=None)),
        order=alt.Order("Order:Q"),
        tooltip=["Year", "Kind", alt.Tooltip("Amount:Q", title="$mm", format=",.0f"), "What"])
    tops = pd.DataFrame([{"Year": y, "Height": sum(prof.amounts[k][j] for k in prof.kinds) / 1000.0,
                          "Label": money(prof.total(key[y]))} for j, y in enumerate(years) if prof.total(key[y])])
    labels = alt.Chart(tops).mark_text(dy=-8, fontSize=11, color="#3D0E21").encode(
        x=x, y="Height:Q", text="Label:N") if len(tops) else None
    st.altair_chart((bars + labels if labels is not None else bars).properties(height=280), width="stretch")
    for n_ in prof.notes:
        note(n_, small=True)
    if prof.undated:
        note(f"{maturities.NO_DATE} (no maturity date or repayment schedule in the documents): "
             + "; ".join(prof.undated) + ".", small=True)
    # downloads and slides: its own section, under the company-wide sheet
    old = EXPORT["sheet"], EXPORT["title"]
    EXPORT["sheet"], EXPORT["title"] = "Company-wide", MATURITY_TITLE
    record(years, [R(k, [C(money(v) if v else "—") for v in prof.amounts[k]]) for k in prof.kinds] +
           [R("Total debt due", [C(money(prof.total(key[y]))) for y in years], cls="total")], "Maturing in")
    EXPORT["charts"][MATURITY_TITLE] = prof.chart()
    due = {y: prof.total(y) for y in prof.years if y != maturities.NO_DATE}
    peak = max(due, key=due.get)
    bullets = [f"Most debt comes due in {peak}: {money(due[peak])} ({', '.join(prof.items[peak])})."]
    ours = prof.amounts[maturities.OUR_BOND]
    if any(ours):
        y = prof.years[next(j for j, v in enumerate(ours) if v)]
        before = sum(v for yy, v in due.items() if yy < y)
        bullets.append(f"Our bond matures in {y}; {money(before)} of debt comes due before it.")
    rv_ = next((i for i in cap_.instruments if i.is_revolver and i.maturity_date), None)
    if rv_:
        bullets.append(f"Revolver: {money(rv_.commitment)} commitment, {money(rv_.principal)} drawn, matures "
                       f"{rv_.maturity_date:%b %Y}.")
    comment(bullets)
    EXPORT["sheet"], EXPORT["title"] = old


def capacity_explainer(s, terms, ks, caps, bp, mode, result, lim) -> None:
    """A drop-down: what each line of the new debt capacity table is, its formula, and one year worked through."""
    if HIDDEN["on"]:
        return
    k = "LTM" if "LTM" in ks else next((x for x in ks if not str(x).endswith("A")), ks[0])
    q, _ = shocked(s.pdata[k], bp, mode)
    e, intr, rate = q.ebitda.get(s.bases[k]), q.interest, result.capacity_rate
    c = caps[k]
    cov = calc.bond_coverage_covenant(terms)
    cf, gen, gl = (terms.baskets.get(x) for x in ("credit_facilities", "general_debt", "general_liens"))
    cf_used = calc.credit_facilities_used(cap)
    gen_used = terms.basket_usage.get("general_debt", {}).get("used", 0) or 0
    liens = next((x for x in terms.covenants if x.family == "secured_leverage" and x.is_our_bond), None)
    bank = next((x for x in terms.covenants if x.family == "secured_leverage" and x.kind == "maintenance"
                 and x.active), None)
    net_sec = (q.secured_debt or 0) - (q.cash or 0)
    ok = e is not None and intr is not None and cov is not None and rate
    co = terms.company
    parts = [
        ("(1) Ratio debt (FCCR test)",
         f"Debt {co} can add while it still passes the bond's coverage test: EBITDA ÷ interest must stay at or "
         f"above {lim}. As long as the test is met, the bond puts no cap on the amount. The room is the extra "
         "interest the company could carry, turned into dollars of debt at today's rate on new debt.",
         f"(EBITDA ÷ {lim} − interest paid today) ÷ rate on new debt",
         f"({money(e)} ÷ {lim} − {money(intr)}) ÷ {pct(rate, 3)} = {money(c.ratio_debt)}" if ok else ""),
        ("(2) Bank-loan basket left",
         "A fixed allowance for bank debt (revolver and term loans) that the company can use even if it fails the "
         "ratio test. The revolver counts at its full commitment, drawn or not, because it can be drawn at any "
         "time.",
         f"Basket size ({cf.formula_text or 'from the indenture'}) − bank debt already counted (revolver commitment "
         "+ term loans)" if cf else "No bank-loan basket was found in the bond.",
         f"{money(cf.size(e))} − {money(cf_used)} = {money(c.credit_facilities_left)}" if cf and e is not None
         else ""),
        ("(3) General debt basket left",
         "A catch-all allowance for any kind of debt, on top of the ratio and the bank-loan basket.",
         f"Basket size ({gen.formula_text or 'from the indenture'}) − amount already used" if gen else
         "No general debt basket was found in the bond.",
         f"{money(gen.size(e))} − {money(gen_used)} = {money(c.general_basket_left)}" if gen and e is not None
         else ""),
        ("Total new debt capacity",
         "All three allowances added up: the most new debt the bond's rules allow. It is an upper bound: debt "
         "taken from the baskets also adds interest, which would shrink the ratio room in (1).",
         "(1) + (2) + (3)",
         f"{money(c.ratio_debt)} + {money(c.credit_facilities_left)} + {money(c.general_basket_left)} = "
         f"{c.display}"),
        ("of which can be secured (liens test)",
         "The part of the new debt that could be secured on the company's assets. Secured lenders are repaid "
         "first in a default, so this is the debt that could rank ahead of us.",
         (f"The smaller of the total and the larger of: (2) + the general liens basket, or {liens.limit:.2f}x × "
          "EBITDA − (secured debt − cash)") if liens else "No liens test was found in the bond.",
         (f"larger of {money(c.credit_facilities_left + (gl.size(e) if gl else 0))} and "
          f"{money(max(0.0, liens.limit * e - net_sec))}, capped at the total = {c.secured_display}")
         if liens and e is not None else ""),
        ("secured room the banks allow",
         "The bank loans have their own test on secured net leverage, checked every quarter. It is tighter than "
         "the bond's, so in practice it limits secured borrowing first.",
         f"{bank.limit:.2f}x × EBITDA − (secured debt − cash)" if bank else "No bank secured leverage test found.",
         f"{bank.limit:.2f}x × {money(e)} − {money(net_sec)} = {money(c.bank_secured_room)}"
         if bank and e is not None and c.bank_secured_room is not None else ""),
    ]
    with st.expander("How each line is worked out"):
        st.caption(f"Each line in plain words, its formula, and {k} worked through. Every year works the same way "
                   "with that year's EBITDA and interest; hover over any number for its own figures.")
        for name, what, formula, example in parts:
            st.markdown(md(f"**{name}**  \n{what}  \nFormula: {formula}" +
                           (f"  \n{k}: {example}" if example else "")))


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
    show_maturities(cap)


def show_payout(s, terms) -> None:
    rp = next((c for c in terms.covenants if c.kind == "permission" and c.family == "total_leverage"), None)
    section("Free cash flow", [s.payout_note] + ([rp] if rp else []),
            intro="The cash left each year after running the business, capex and interest, and where it goes: to "
                  "shareholders, or to paying down debt. Money paid to shareholders is money that is no longer "
                  "there to pay us. Years ending in A are actuals.")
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
    debt_hover = lambda y: ("Past years: the change in total debt on the balance sheet. Negative means it "
                            "borrowed more." if past(y) else
                            "Term debt and revolver repaid, net of new borrowing (the model's financing section).")
    table(ks, [
        R("Free cash flow", [C(money(y.free_cash_flow), flags.RED if (y.free_cash_flow or 0) < 0 else "",
                               "The model's Output tab, 'Free Cash Flow'.") for y in rows], cls="total",
          hover="Cash left after running the business, capex, interest and taxes, before repaying debt or paying "
                "shareholders (the model's Output tab)."),
        R("Share buybacks", [C(money(y.buybacks), "", bb_src(y)) for y in rows]),
        R("Dividends", [C(money(y.dividends), "", dv_src(y)) for y in rows]),
        R("Total paid to shareholders", [C(money(y.total), "", f"Buybacks {money(y.buybacks)} + dividends "
                                                              f"{money(y.dividends)}") for y in rows], cls="total"),
        R("Left after payouts", [C(money(y.left_after), flags.RED if (y.left_after or 0) < 0 else flags.GREEN,
                                   f"Free cash flow {money(y.free_cash_flow)} − payouts {money(y.total)}")
                                 for y in rows], "Free cash flow − payouts",
          "Negative means the payouts need cash on hand or new borrowing."),
        R("Debt change", [C(money(y.debt_repaid), flags.RED if (y.debt_repaid or 0) < 0 else "",
                            debt_hover(y)) for y in rows],
          "(negative = new borrowing)", "How much debt the company paid down in the year. Paying down debt lowers "
          "leverage and helps bondholders."),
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

    proj = [y for y in rows if not past(y)]
    fcf_total = sum(y.free_cash_flow or 0 for y in proj)
    debt_total = sum(y.debt_repaid or 0 for y in proj)
    pay_total = sum(y.total or 0 for y in proj)
    if proj and fcf_total > 0:
        note(f"Over {proj[0].period}–{proj[-1].period}: {money(fcf_total)} of free cash flow; {money(pay_total)} "
             f"({pay_total / fcf_total * 100:.0f}%) goes to shareholders and {money(debt_total)} "
             f"({debt_total / fcf_total * 100:.0f}%) to paying down debt.", small=True)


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


TABLE_TITLES = {"fccr": "FCCR", "covenant tests": "Covenant tests",
                "permissions liens": "What the bond lets the company do: secured debt",
                "permissions rp": "What the bond lets the company do: payouts",
                "capacity": "New debt capacity", "liquidity": "Liquidity vs. maturities",
                "payout": "Free cash flow"}


def show_scenario_tables(terms, choice: str, result, keys: list, after: dict = None) -> None:
    """The tables that depend on the team's models (only those in keys, in that order), each with its own
    scenario switch."""
    tables_ = [("fccr", lambda s, p: show_fccr(s, terms, p, choice)),
               ("covenant tests", lambda s, p: show_covenant_tests(s, terms, p, choice)),
               ("permissions liens", lambda s, p: show_permissions(s, terms, p, choice, "liens")),
               ("permissions rp", lambda s, p: show_permissions(s, terms, p, choice, "rp")),
               ("capacity", lambda s, p: show_capacity(s, terms, p, result, choice)),
               ("liquidity", lambda s, p: show_liquidity(s, terms, p)),
               ("payout", lambda s, p: show_payout(s, terms))]
    tables_ = sorted((x for x in tables_ if x[0] in keys), key=lambda x: keys.index(x[0]))
    for key, draw in tables_:
        ix, s = pick_scenario(key, result)
        EXPORT["sheet"] = s.name
        start = len(EXPORT["tables"])
        run_section(TABLE_TITLES.get(key, key.capitalize()), draw, s, f"s{ix}")
        if len(result.scenarios) > 1:        # the other scenarios, hidden, only for the Excel download
            with st.container(key=f"exp_hidden_{key.replace(' ', '_')}"):
                HIDDEN["on"] = True
                for j, other in enumerate(result.scenarios):
                    if j != ix:
                        EXPORT["sheet"] = other.name
                        try:
                            draw(other, f"s{j}")
                        except ScriptControlException:
                            raise
                        except Exception:   # noqa: BLE001 - shown scenario already reported; Excel just lacks it
                            pass
                HIDDEN["on"] = False
        flush_cards()
        run_section("The graph", show_graph, [t for t in EXPORT["tables"][start:] if t.get("first", "") == "" and
                                              t.get("columns") != ["Value", "Note"]])
        if after and key in after:
            run_section("The debt table", after[key])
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
        if BUILT_TAG in fname:          # a model the app built: its Output tab uses the template's FCCR definition
            out = {}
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


Z_PIECES = {   # what each piece measures, its formula and its weight in each version
    "X1": ("Liquidity", "(current assets − current liabilities) ÷ total assets", 6.56, 1.2),
    "X2": ("Earnings kept over the years", "retained earnings ÷ total assets", 3.26, 1.4),
    "X3": ("Operating profit", "EBIT ÷ total assets", 6.72, 3.3),
    "X4": ("Cushion of equity under the debt", "equity ÷ total liabilities (Z″: book equity; Z: market value of "
           "equity)", 1.05, 0.6),
    "X5": ("Sales from the assets", "sales ÷ total assets (original Z only)", None, 1.0),
}


def z_setup(company: str):
    """(formula picked from the industry, why, industry, SEC code); the person's own choice wins for the formula."""
    found = dh.lookup_sic(company)
    sic = found["sic"] if found else None
    auto, why = zind.formula_for_sic(sic)
    if ss.get("z_formula") not in (zs.Z_DOUBLE_PRIME, zs.Z_ORIGINAL):
        ss["z_formula"] = auto or zs.Z_DOUBLE_PRIME
    return auto, why, dh.industry_of_sic(sic), found


def z_explainer(first, formula, ks, lines_, safe, distress, auto, why, industry) -> None:
    """A drop-down: each piece of the formula, one year worked through, the lines and where they come from."""
    k = "LTM" if "LTM" in ks else next((x for x in ks if first.zscores[formula][x].value is not None), None)
    z = first.zscores[formula].get(k) if k else None
    dp = formula == zs.Z_DOUBLE_PRIME
    with st.expander("How the Z-score is worked out"):
        st.markdown(md(
            ('**Z″ = 3.25 + 6.56·X1 + 3.26·X2 + 6.72·X3 + 1.05·X4** (Altman\'s version for non-manufacturers and '
             'service companies: sales ÷ assets is left out because it differs so much between industries).') if dp
            else ('**Z = 1.2·X1 + 1.4·X2 + 3.3·X3 + 0.6·X4 + 1.0·X5** (Altman\'s original 1968 version, built on '
                  'public manufacturers).')))
        st.caption(md(f"Picked from the company's industry: {why}."))
        rows = []
        for x, (what, how, w_dp, w_z) in Z_PIECES.items():
            w = w_dp if dp else w_z
            if w is None:
                continue
            v = z.parts.get(x) if z and z.value is not None else None
            rows.append(f"- **{x}: {what}.** {how}. Weight {w}." +
                        (f" {k}: {v:.3f} × {w} = {v * w:.2f}." if v is not None else ""))
        st.markdown(md("\n".join(rows)))
        if z and z.value is not None:
            terms_ = [z.parts[x] * (Z_PIECES[x][2] if dp else Z_PIECES[x][3]) for x in z.parts]
            sum_ = ("3.25" if dp else f"{terms_.pop(0):.2f}") + "".join(
                f" {'−' if t < 0 else '+'} {abs(t):.2f}" for t in terms_)
            st.markdown(md(f"**{k} score:** {sum_} = **{z.value:.2f}**."))
            st.caption(md("The model's numbers: " + "; ".join(f"{a} {money(b)}" for a, b in z.inputs.items()) + "."))
        std_safe, std_distress = zs.ZONES[formula]
        st.markdown(md(f"**Altman's standard lines:** safe above {std_safe:.2f}, distress below {std_distress:.2f} "
                       f"(CREDIT's Altman Z-Score guide, p.7)."))
        if lines_ and lines_.own_lines:
            st.markdown(md(
                f"**{industry}'s own lines (used for the colours):** distress below {distress:.2f}, the score that "
                f"three in four of the industry's {lines_.n_defaults} defaults since 2009 were at or below in their "
                f"last fiscal year before default; safe above {safe:.2f}, the industry's median company "
                f"({lines_.n_peers:,} US public companies with at least ${zind.MIN_ASSETS_MM:,}mm of assets)."))
        elif lines_:
            st.markdown(md(f"**{industry}:** only {lines_.n_defaults} defaults with a score, fewer than "
                           f"{zind.MIN_DEFAULTS}, so Altman's standard lines are used for the colours."))
        st.caption(md("Industry figures: every US public company with at least $500mm of assets (the size of a "
                      "high-yield issuer), its newest full year; each defaulted company's last fiscal year ending "
                      "at most 2 years before default. All from what companies report to the SEC (EDGAR XBRL). "
                      "Defaults: the Bloomberg defaulted-bond sheet. For the original Z, the SEC's market value "
                      "figure is the public float (shares held by outsiders)."))


def show_zscore(result, sp) -> None:
    auto, why, industry, found = z_setup(terms.company)
    formula = ss["z_formula"]
    first = result.scenarios[0]
    section("Altman Z-score", [z.explanation for z in first.zscores[formula].values() if z.explanation],
            intro="Financial health from the balance sheet and earnings; higher is safer. The colour is the zone "
                  "(safe, grey or distress), judged against the company's own industry where its past defaults "
                  "allow; underneath is the S&P rating with the closest 2022 median score.")
    if auto is None:
        st.warning(f"{terms.company}: {why}, so the score is shown for reference only.")
    st.radio("Formula", [zs.Z_DOUBLE_PRIME, zs.Z_ORIGINAL], format_func=zs.FORMULA_LABELS.get, key="z_formula",
             horizontal=True)
    lines_ = zind.lines_for(industry, formula)
    safe, distress = (lines_.safe, lines_.distress) if lines_ else zs.ZONES[formula]
    zone_of = lines_.zone if lines_ else (lambda v: zs.zone(v, formula))
    used = zs.FORMULA_LABELS[formula]
    label = (f"**Used for {terms.company}: {used}**, because {why}." if formula == auto else
             f"**Used for {terms.company}: {used}** (your choice; by its industry it would be "
             f"{zs.FORMULA_LABELS.get(auto, 'none')}).")
    ks = first.periods
    zl0 = first.zscores[formula].get("LTM" if "LTM" in ks else ks[0])
    if lines_ and zl0 and zl0.value is not None:
        r_ = lines_.rank(zl0.value)
        if r_ is not None:
            label += (f" Industry: **{industry}**. Its {zl0.period} score of {zl0.value:.2f} is higher than "
                      f"**{r_:.0f}%** of the industry's {lines_.n_peers:,} US public companies with at least "
                      f"${zind.MIN_ASSETS_MM:,}mm of assets (median "
                      f"{lines_.peer_median:.2f}).")
        label += (f" Lines from the industry's own {lines_.n_defaults} past defaults: distress below "
                  f"{distress:.2f}, safe above {safe:.2f}." if lines_.own_lines else
                  f" Too few past defaults in the industry ({lines_.n_defaults}) for its own lines, so Altman's "
                  "standard lines are used.")
    st.markdown(md(label))
    rows = []
    for s in result.scenarios:
        cells = []
        for k in ks:
            z = s.zscores[formula][k]
            if z.value is None:
                cells.append(C("n.a.", flags.NA, "Missing in the model: " + ", ".join(z.missing)))
                continue
            parts = ", ".join(f"{x} {v:.3f}" for x, v in z.parts.items())
            zn = zone_of(z.value)
            cells.append(C(f"{z.value:.2f}", ZONE_COLOUR[zn],
                           f"{parts}. Zone: {zn} (safe above {safe:.2f}, distress below {distress:.2f}). "
                           f"Rating: {zs.rating_position(z.value, formula)}", under=z.rating))
        rows.append(R(s.name, cells, "Score · closest rating underneath",
                      ('Z″ = 3.25 + 6.56 X1 + 3.26 X2 + 6.72 X3 + 1.05 X4. X1 = working capital ÷ total assets, '
                       'X2 = retained earnings ÷ total assets, X3 = EBIT ÷ total assets, X4 = book equity ÷ total '
                       'liabilities.') if formula == zs.Z_DOUBLE_PRIME else
                      ('Z = 1.2 X1 + 1.4 X2 + 3.3 X3 + 0.6 X4 + 1.0 X5. X4 = market value of equity ÷ total '
                       'liabilities (today\'s market cap for every year), X5 = sales ÷ total assets.')))
    table(ks, rows)
    z_explainer(first, formula, ks, lines_, safe, distress, auto, why, industry)
    comment(cm.zscore(result, formula, safe, distress, sp, zone_of=zone_of))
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
    if not st.toggle("Show as a graph", key="graph_zscore", value=False,
                     help="Draws the score for every scenario over the years, on the safe, grey and distress "
                          "zones, with the closest S&P rating next to each point."):
        return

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


def saved_rating() -> str:
    """The S&P issuer rating: the Recovery box if drawn, else the one saved with the recovery inputs."""
    key = f"sp_rating_{ss.bundle_version}"
    r = (ss.get(key) if key in ss else ss.get("saved_issuer_rating")) or ""
    return "" if r == SP_NOT_RATED else r


def show_spread_benchmark(terms) -> None:
    """Our bond's spread next to the market spread for its exact S&P rating (notch): estimated from the two ICE BofA
    letter indices around it, or typed in from Bloomberg; with the letter index and where it sits in its range."""
    rating = saved_rating()
    grade = rates_engine.grade_of(rating)
    got = fred_series(tuple(fred.OAS[g] for g in ("BBB", "BB", "B", "CCC", "HY")), dt.date.today().isoformat())
    by = {g: got.get(sid) for g, sid in fred.OAS.items()}
    band = grade if grade in fred.OAS else "HY"
    s = by.get(band)
    if not s or not s.latest():
        note("The market spread for the bond's rating could not be fetched from FRED and there is no saved copy.",
             small=True)
        return
    notch = fred.notch_spread(rating, by) if grade else None
    if notch is not None and notch.series.latest() is None:
        notch = None
    who = (f"{rating} bonds (S&P rates {terms.company} {rating})" if notch else f"{band} bonds (S&P rates "
           f"{terms.company} {rating})" if grade else "all high-yield bonds (no S&P rating entered in Recovery above)")
    st.markdown(f"**The market's spread for {who}**")
    typed = None
    if notch is not None and len(notch.between) == 2:
        a, b = st.columns([1, 2.2], vertical_alignment="center")
        typed = a.number_input(f"Bloomberg spread for {rating} bonds (bp), optional", value=None, format="%.0f",
                               key="px_notch_oas", placeholder="e.g. 180",
                               help=f"The option-adjusted spread of a {rating} index or rating breakdown on "
                                    "Bloomberg. When filled in, it replaces the estimate below.")
        b.markdown(f"<div class='note small'>{esc(notch.how)} Have Bloomberg? Type the real {esc(rating)} spread "
                   "and it replaces the estimate.</div>", unsafe_allow_html=True)
    main = notch.series if notch else s
    day, v = main.latest()
    since = dt.date.fromisoformat(day) - dt.timedelta(days=round(365.25 * fred.SPREAD_YEARS))
    xs = main.since(since)
    lo, med, hi = min(xs), statistics.median(xs), max(xs)
    pctl = main.percentile(v, since)
    level = ("tight: lower than most of the period" if pctl < 33 else
             "wide: higher than most of the period" if pctl > 67 else "about average for the period")
    estimated = notch is not None and len(notch.between) == 2
    name = rating if notch else band
    today_bp = typed if typed is not None else v * 100
    ours = ss.get("px_oas")
    items = []
    if typed is not None:
        items.append(card(f"{rating} spread today", f"{typed:,.0f}bp", "from Bloomberg (typed in)", "plain",
                          f"Our estimate from the ICE BofA indices is {fred_bp(v)}."))
    else:
        items.append(card(f"{name} spread today", fred_bp(v), day + (" · estimate" if estimated else ""), "plain",
                          (notch.how + " " if estimated else "") + "The extra yield over Treasuries the average "
                          f"{name} bond pays (option-adjusted). Source: {s.source()}"))
    if estimated:
        for g in notch.between:                     # on the estimate's day (the latest day both indices have)
            x = by[g].on_or_before(dt.date.fromisoformat(day))
            items.append(card(f"{g} index today", fred_bp(x[1]), x[0], "plain", by[g].source()))
    items += [card(f"Last {fred.SPREAD_YEARS} years" + (" (estimate)" if estimated else ""),
                   f"{fred_bp(lo)} to {fred_bp(hi)}", f"median {fred_bp(med)}", "plain",
                   f"FRED publishes the last {fred.SPREAD_YEARS} years of ICE BofA data."),
              card("Today in that range", f"{pctl:.0f}th percentile", level, "plain",
                   f"{pctl:.0f}% of the trading days in the last {fred.SPREAD_YEARS} years had a lower spread.")]
    if ours is not None:
        gap = ours - today_bp
        items.append(card(f"Our bond vs. {name}", f"{gap:+,.0f}bp",
                          "wider: pays more than its rating peers" if gap > 0 else
                          "tighter: pays less than its rating peers" if gap < 0 else "the same as its rating peers",
                          "main", f"Our OAS {ours:,.0f}bp − {name} spread {today_bp:,.0f}bp. Wider is cheaper, "
                                  "unless the extra spread is paying for real extra risk."))
    cards(*items)
    rows = [{"Date": k, "Spread (bp)": round(x * 100), "Series": f"{name} (estimate)" if estimated else name}
            for k, x in sorted(main.obs.items()) if k >= since.isoformat()]
    if estimated:
        rows += [{"Date": k, "Spread (bp)": round(x * 100), "Series": f"{g} index"} for g in notch.between
                 for k, x in sorted(by[g].obs.items()) if k >= since.isoformat()]
    df = pd.DataFrame(rows)
    order = [r["Series"] for r in rows[:1]] + ([f"{g} index" for g in notch.between] if estimated else [])
    line = alt.Chart(df).mark_line(strokeWidth=1.5).encode(
        x=alt.X("Date:T", title=None), y=alt.Y("Spread (bp):Q", scale=alt.Scale(zero=False)),
        color=alt.Color("Series:N", sort=order, scale=alt.Scale(domain=order,
                        range=["#861F41", "#B9A9B0", "#D9CFC4"][:len(order)]), legend=alt.Legend(orient="top",
                        title=None)),
        tooltip=["Series:N", "Date:T", "Spread (bp):Q"])
    layers = [line]
    if ours is not None:
        layers.append(alt.Chart(pd.DataFrame([{"y": ours, "Label": f"Our bond {ours:,.0f}bp"}])).mark_rule(
            color="#F2C230", strokeWidth=2, strokeDash=[6, 3]).encode(y="y:Q", tooltip=["Label:N"]))
    title = (f"{rating} spread (estimate) between the ICE BofA {notch.between[0]} and {notch.between[1]} indices"
             if estimated else f"ICE BofA {band} index spread (OAS)")
    st.altair_chart(alt.layer(*layers).properties(height=200, title=title), width="stretch")
    st.caption(md(f"A starting point for the fair spread: the {name} spread of {today_bp:,.0f}bp today, adjusted for "
                  f"how our bond differs from the average {name} bond (covenants, recovery, size, maturity). Source: "
                  + "; ".join(by[g].source() for g in (notch.between if estimated else (band,)))))


def price_button(cik: str, mv) -> None:
    """Alpha Vantage's free key allows 25 requests a day for everyone using the app: fetched only on a press."""
    left = market.uses_left()
    today = dt.date.today()
    friday = today - dt.timedelta(days=today.weekday() - 4)
    fresh = mv is not None and (mv.fetched == today.isoformat() or         # got today, or a weekend with
                                (today.weekday() >= 5 and mv.price_date >= friday.isoformat()))  # Friday's close
    a, b = st.columns([1.4, 3], vertical_alignment="center")
    pressed = a.button("Get today's share price", key="get_price", disabled=not cik or left == 0 or fresh,
                       help="Uses one of the day's requests on the shared Alpha Vantage key.")
    b.markdown(md(f"**{left} of {market.DAILY_LIMIT} uses left today.** Limited use per day for all users, so be "
                  "careful using it too much." + (" The saved price is recent enough: no need to use one." if fresh
                                                   else "")))
    if pressed:
        with st.spinner("Getting the share price..."):
            got, msg = market.load(cik, today=dt.date.today(), fetch=True)
        ss.price_msg = msg
        st.rerun()


def show_equity_cushion(terms, cap, models) -> None:
    section("Equity cushion (market value)", [],
            intro="How much the stock market says the company's shares are worth, sitting below all the debt. "
                  "The bigger that cushion, the further the business's value could fall before lenders lose "
                  "money. Loan-to-value = debt ÷ (debt + market value of the shares).")
    found = dh.lookup_sic(terms.company)
    cik = found["cik"] if found else ""
    mv, msg = market.load(cik, today=dt.date.today(), fetch=False)
    if found and keys.secret(keys.ALPHA_VANTAGE):
        price_button(cik, mv)
    if ss.get("price_msg"):
        note(ss.pop("price_msg"), small=True)
    if mv is None:
        note(msg, small=True)
        return
    debt = cap.total_debt / 1000.0                     # the debt table is in $ thousands
    ltv = market.loan_to_value(debt, mv)
    level = ("a large cushion" if ltv < 0.4 else "a moderate cushion" if ltv <= 0.6 else "a thin cushion")
    cards(card("Share price", f"${mv.price:,.2f}", f"{mv.ticker}, {mv.price_date}", "plain", mv.source()),
          card("Shares outstanding", f"{mv.shares / 1e6:,.1f}mm", f"{mv.shares_form} cover, {mv.shares_date}",
               "plain", "From the cover page of the company's latest 10-K or 10-Q on SEC EDGAR."),
          card("Market value of equity", f"${mv.value_mm:,.0f}mm", "price × shares", "plain"),
          card("Loan-to-value", f"{ltv * 100:.0f}%", level, "main",
               f"Debt ${debt:,.0f}mm (the debt table) ÷ (debt + ${mv.value_mm:,.0f}mm of equity). A rough guide "
               "used by many high-yield investors: under 40% a large cushion, 40-60% moderate, over 60% thin."))
    m = models[0] if models else None
    px, day = (m.scalars.get("share_price"), m.scalars.get("share_price_date")) if m else (None, None)
    if px:
        gap = mv.price / px - 1
        note(f"Your model's share price: ${px:,.2f}" + (f" (as of {str(day)[:10]})" if day else "") +
             f"; today's is ${mv.price:,.2f} ({gap * 100:+.0f}%). The original Z-score's market-value piece uses "
             "the model's price" + (", so consider updating it." if abs(gap) >= 0.05 else ", which is up to date."),
             small=True)
    if msg:
        note(msg, small=True)
    st.caption("The stock market's value moves every day and can fall fast in a downturn, exactly when lenders need "
               "the cushion. Use it next to the recovery analysis, not instead of it.")


MARKIT_HOW = ("**Where:** WRDS → Markit → CDS → CDS Composites (daily). Company: its Markit ticker or RED code. "
              "Columns: date, spread5y, recovery, tier, ccy, docclause. Dates: at least the last year. "
              "Output: .csv or Excel.")


def show_cds(terms) -> None:
    section("Credit default swap spread (Markit)", [],
            intro="A CDS is insurance against the company defaulting: its price (the spread) is the market's "
                  "yearly charge for that risk. Spread ÷ (1 − recovery) gives the chance of default it prices in, "
                  "the same way as the bond's market-implied default above.")
    got = wrds_upload("markit_file", "Upload the Markit CDS file", MARKIT_HOW)
    if got is None:
        return
    df, name = got
    try:
        f = wf.read_markit(df)
    except wf.FileProblem as e:
        st.warning(md(f"{name}: {e}"))
        return
    day, bp = f.latest()
    rec = f.recovery if f.recovery is not None else 0.40
    pd_cds = wf.cds_implied_default(bp, rec)
    items = [card("5-year CDS spread", f"{bp:,.0f}bp", day, "plain",
                  f"{f.entity} {f.tier} {f.currency} {f.clause}".strip()),
             card("Recovery the CDS assumes", f"{rec * 100:.0f}%", "Markit" if f.recovery is not None else
                  "standard 40% (none in the file)", "plain"),
             card("Default chance it prices in", f"{pd_cds * 100:.2f}% a year", f"{bp:,.0f}bp ÷ (1 − {rec:.0%})",
                  "main", "Yearly chance of default the CDS is paying for.")]
    drsk = ss.get("drsk")
    if drsk is not None:
        items.append(card("Bloomberg DRSK", f"{drsk:.2f}%", "1 year", "plain",
                          "Higher CDS-implied default than DRSK: the market charges more than the model expects, "
                          "which supports a buy (as with the bond spread above)."))
    oas = ss.get("px_oas")
    if oas is not None:
        items.append(card("Bond vs. CDS (basis)", f"{oas - bp:+,.0f}bp", f"our OAS {oas:,.0f}bp − CDS", "plain",
                          "Positive: the bond pays more than the CDS charges, so the bond is cheap against the CDS "
                          "(the maturities differ, so treat it as a rough guide)."))
    cards(*items)
    hist = pd.DataFrame([{"Date": k, "5-year CDS (bp)": round(v)} for k, v in sorted(f.spreads.items())])
    if len(hist) > 1:
        st.altair_chart(alt.Chart(hist).mark_line(color="#861F41", strokeWidth=1.5).encode(
            x=alt.X("Date:T", title=None), y=alt.Y("5-year CDS (bp):Q", scale=alt.Scale(zero=False)),
            tooltip=["Date:T", "5-year CDS (bp):Q"]).properties(height=200, title="5-year CDS spread"),
            width="stretch")
    st.caption(f"Source: Markit CDS Composites via WRDS ({name}).")


def show_pricing(terms) -> None:
    section("Fair price (hold to maturity)", [], estimate=True,
            intro="Is the bond cheap or expensive? Work out what the price would be if its spread moved to where "
                  "you think it should be (the fair spread), and compare that with today's price. Enter the inputs "
                  "below; where to find each one is written under its name.")
    cols = st.columns(len(PRICE_INPUTS))
    for col, (key, label, where, fmt, ph) in zip(cols, PRICE_INPUTS):
        col.number_input(f"{label}", value=None, format=fmt, key=key, placeholder=ph, help=f"Where: {where}")
        col.markdown(f"<div class='note small'>{esc(where)}</div>", unsafe_allow_html=True)
    show_spread_benchmark(terms)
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


# ----------------------------------------------------------------------------------------- closest competitors
PEER_TICKERS_HELP = ("Tickers of the competitors to compare, separated by commas. The app suggests listed companies "
                     "with the same SEC industry code and the closest revenue; SEC's codes are broad, so swap in the "
                     "real competitors (for example from Bloomberg's peer list). The list is remembered for this "
                     "company.")
KPI_STEPS = """Operating KPIs (volumes, prices per unit, same-store sales...) are not in SEC's tagged numbers, so your
AI reads them from each company's latest **earnings release** and **10-Q** (taken from SEC EDGAR here). **All the
files go in one chat:**

1. **Download each company's file** below (the pages most likely to report the KPIs, with instructions for the AI).
2. **Start one new conversation** with your AI (Claude preferred), **attach all the files**, and send the message below.
3. The AI answers **one file at a time**. Copy each answer into that company's box and press **Check the reply**.
   Then type **next** in the chat for the next file.

Every number must be in its quote and every quote on its page; anything that can't be checked shows as **n/d**,
never a guess. Each company keeps its own units (e.g. pounds per day vs. tons per workday)."""


@st.cache_data(ttl=86400, show_spinner=False, max_entries=24)
def competitor_filings(cik: int, label: str, industry: str):
    """The pages of the company's latest earnings release and 10-Q (or 10-K) for the AI, or None."""
    return peers_engine.document(label, peers_engine.latest_filings(cik),
                                 peers_engine.operating_kpis(industry or None))


def check_kpi_reply(doc, label: str, tag: str) -> None:
    try:
        answer = peers_engine.parse_reply(ss.get(f"kpi_paste_{tag}", ""), peers_engine.file_name(label))
    except segs.ReplyError as e:
        ss[f"kpi_err_{tag}"] = (e.problems, e.message)
        return
    ss.pop(f"kpi_err_{tag}", None)
    peers_engine.save_reading(SEG_CACHE, doc.fingerprint, answer)


def forget_kpi_reply(doc, tag: str) -> None:
    peers_engine.forget_reading(SEG_CACHE, doc.fingerprint)
    ss.pop(f"kpi_paste_{tag}", None)


def competitor_kpis(companies: list, heads: list, industry, short: list = None) -> None:
    """The industry's operating KPIs for each company, read by the user's AI and checked against the filings.
    short: the tickers for the table's column headings (full names stay in the AI's files)."""
    kpis = peers_engine.operating_kpis(industry)
    st.markdown(md(KPI_STEPS))
    st.caption("KPIs looked for: " + "; ".join(label for _, label, _ in kpis) + ".")
    if not st.checkbox("Get each company's latest earnings release and 10-Q from SEC EDGAR", key="peer_kpi_on"):
        return
    st.markdown("**The message to send once, with all the files attached**")
    st.code(guide_engine.PASTE_MESSAGE, language=None, wrap_lines=True)
    st.caption("Then, for each next file, just type: next")
    readings, problems = {}, []
    for (t, name, cik), label in zip(companies, heads):
        with st.spinner(f"Getting {name}'s latest earnings release and 10-Q from SEC EDGAR..."):
            try:
                doc = competitor_filings(int(cik), label, industry or "")
            except Exception:                            # noqa: BLE001  (SEC unreachable: say so, carry on)
                doc = None
        with st.container(border=True):
            st.markdown(f"**{esc(label)}**")
            if doc is None:
                st.caption("No 10-Q, 10-K or earnings release could be found on SEC EDGAR for this company.")
                continue
            tag = doc.fingerprint[:12]
            saved = peers_engine.load_reading(SEG_CACHE, doc.fingerprint)
            if saved is not None:
                got = peers_engine.check_reading(saved, doc, kpis)
                readings[label] = got
                ok = sum(1 for k in got if k.ok)
                c1, c2 = st.columns([3, 1])
                c1.caption(f"✓ Read: {ok} of {len(kpis)} KPIs checked against the filings "
                           f"({', '.join(sorted(set(doc.sources.values())))}).")
                c2.button("Read again", key=f"kpi_forget_{tag}", on_click=forget_kpi_reply, args=(doc, tag))
                problems += [f"{label}: {k.label} is not shown ({k.problem})." for k in got if not k.ok]
                continue
            c1, c2 = st.columns([1, 2])
            text = peers_engine.reading_file(label, doc, kpis)
            c1.download_button("(1) Download this company's file", text, key=f"kpi_dl_{tag}", mime="text/plain",
                               file_name=peers_engine.file_name(label))
            c1.caption(f"{len(doc.pages)} pages from {', '.join(sorted(set(doc.sources.values())))}, about "
                       f"{len(text) // 4:,} tokens.")
            c2.text_area("(3) Paste the AI's answer for this company here", key=f"kpi_paste_{tag}", height=110,
                         placeholder='The reply starts with {"file": ...')
            c2.button("Check the reply", key=f"kpi_check_{tag}", on_click=check_kpi_reply, args=(doc, label, tag))
            if ss.get(f"kpi_err_{tag}"):
                errs, fix = ss[f"kpi_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in errs)))
                c2.caption("Send this in the same chat, then paste the new answer:")
                c2.code(fix, language=None, wrap_lines=True)
    if readings:
        cols, rows = peers_engine.kpi_table(heads, readings, kpis)
        cols = [dict(zip(heads, short or heads)).get(c, c) for c in cols]
        table(cols, [R(label, cells) for label, cells in rows], first="Operating KPI (latest period)")
        st.caption("n/d: not reported in the pages read, not read yet, or the AI's number could not be found in "
                   "its quote. Each number is for the period in brackets, in the company's own units.")
        for p in problems:
            st.caption(p)


@st.cache_data(ttl=86400, show_spinner=False, max_entries=16)
def competitor_suggestions(cik: int, ticker: str) -> list:
    """[(ticker, name, cik)]: listed companies in the same SEC industry with the closest revenue (a transport
    company filed under the vague 'transportation services' code is matched with the trucking companies)."""
    b, _, _ = premake_company(cik, ticker)
    if b is None:
        return []
    rev = (b.hist["revenue"].get(mbuild._cols(b.years)[-1]) or 0.0) * 1000.0
    revs = deck_premake.revenues(deck_premake.frame_year(b.years[-1]))
    return deck_premake.peer_candidates(cik, rev, sec_company_list(), revs, most=8,
                                        sic=peers_engine.peer_sic(deck_premake.sic_of(cik)))


def peer_name(name: str) -> str:
    """A company's name as SEC lists it, with ALL-CAPS names put in normal capitals ('LANDSTAR SYSTEM, INC.'
    becomes 'Landstar System, Inc.')."""
    return name.title() if name.isupper() else name


def show_competitors(terms) -> None:
    section("Closest competitors", [],
            intro="The company next to its closest competitors over the last 12 months, worked out the same way "
                  "for every company from its own SEC filings, with where the company ranks. The industry's "
                  "operating KPIs are read by your AI below. Bond yields, spreads and ratings stay with Bloomberg.")
    rows = sec_company_list()
    found = sec_facts.find(terms.company, rows) if rows and terms.company else []
    if not found:
        note(f"'{terms.company}' was not found on SEC EDGAR (only US-listed companies file there), so its "
             "competitors can't be compared here.", small=True)
        return
    ticker, name, cik = found[0]
    if not st.checkbox("Compare it with its closest competitors", key="peer_on"):
        st.caption("Tick to get the last 12 months for the company and its closest competitors from SEC EDGAR "
                   "(the first time takes about a minute).")
        return
    with st.spinner("Getting the company's 10-K and 10-Q numbers from SEC EDGAR..."):
        own, msg, suggested = premake_company(int(cik), ticker)
    if own is None:
        st.warning(md(msg))
        return
    suggested = competitor_suggestions(int(cik), ticker) or suggested
    key = f"peer_tickers_{cik}"
    default = ", ".join(t for t, *_ in suggested[:peers_engine.PEERS])
    if key not in ss:
        ss[key] = ", ".join(peers_engine.saved_list(cik) or []) or default
    typed = st.text_input("Competitors (tickers, separated by commas)", key=key, help=PEER_TICKERS_HELP)
    by_ticker = {str(r[0]).upper(): r for r in rows}
    chosen, unknown = [], []
    for t in dict.fromkeys(x.upper() for x in re.split(r"[,;\s]+", typed) if x):
        if t == str(ticker).upper():
            continue
        (chosen.append(tuple(by_ticker[t])) if t in by_ticker else unknown.append(t))
    if unknown:
        st.warning(md("Not on SEC's list of US-listed companies: " + ", ".join(unknown) + ". Check the tickers."))
    if chosen and typed != default and [c[0] for c in chosen] != (peers_engine.saved_list(cik) or []):
        peers_engine.save_list(cik, [c[0] for c in chosen])        # only a list the user changed is remembered
    if suggested:
        st.caption("Suggested by SEC industry code and revenue: " +
                   ", ".join(f"{n} ({t})" for t, n, _ in suggested[:8]) + ".")
    if not chosen:
        note("Type at least one competitor's ticker.", small=True)
        return
    with st.spinner("Getting the competitors' 10-K and 10-Q numbers from SEC EDGAR..."):
        builds, problems = premake_peers(int(cik), ticker, tuple(chosen))
    for p in problems:
        st.warning(md(p))
    industry = peers_engine.industry_of(deck_premake.sic_of(cik))
    figs = [peers_engine.figures(own)] + [peers_engine.figures(b) for b in builds]
    heads, out = peers_engine.table(figs, industry)
    with st.expander("Add ratings (typed in from Bloomberg)"):
        rcols = st.columns(len(figs))
        ratings = [c.text_input(f.ticker or f.company, key=f"peer_rating_{f.ticker or f.company}",
                                placeholder="e.g. Ba1/BB+") for c, f in zip(rcols, figs)]
    lines = [R(label, cells + [C(rank)]) for label, cells, rank in out]
    if any(r.strip() for r in ratings):
        lines.insert(1, R("Ratings (Moody's / S&P), typed in", [r.strip() or "n.a." for r in ratings] + [""]))
    short = [f.ticker or f.company for f in figs]            # tickers as headings, so the table fits its box
    table(short + [f"Where {figs[0].ticker or 'it'} ranks"], lines, first="")
    names = "; ".join(f"{t}: {peer_name(f.company)}" for t, f in zip(short, figs) if t != f.company)
    if names:
        st.caption(names if names.endswith(".") else names + ".")
    for f in figs:
        for n in f.notes:
            st.caption(f"{f.company}: {n}")
    st.caption(" ".join(peers_engine.NOTES))
    lev = next((rank for label, _, rank in out if label.startswith("Net debt")), "")
    comment(([f"{figs[0].company} is {lev} on net leverage among the {len(figs)} companies compared."] if lev
             else []) + [peers_engine.NOTES[0]])
    companies = [(ticker, name, cik)] + [c for c in chosen if any(b.ticker == c[0] for b in builds)]
    with st.expander(f"Industry KPIs ({industry or 'general'}): read by your AI from each company's latest filings"):
        competitor_kpis(companies, heads, industry, short)


SP_RECOVERY, HIST_RECOVERY, SP_PUBLISHED = "sp", "historical", "sp_published"


def published_recovery(sp: dict) -> tuple | None:
    """(recovery %, where it comes from) for S&P's published recovery on our bond: the % typed in, else the middle
    of the grade's band; None when neither is entered."""
    pub = (sp or {}).get("published", {})
    p, grade = pub.get("unsecured_recovery_pct"), pub.get("unsecured_recovery_grade")
    if p is not None:
        return float(p), f"S&P's published recovery for our bond ({float(p):.0f}%, grade '{grade}')"
    mid = rec.grade_mid(grade) if grade not in (None, "", "n.a.") else None
    if mid is None:
        return None
    return mid, (f"the middle of S&P's '{grade}' recovery grade ({grade_range(grade)}): only the grade was "
                 "entered, so type S&P's % above for its exact number")


def show_expected_loss(result, terms, sp=None) -> None:
    s = result.scenarios[0]
    section("Expected loss and market-implied default", [], estimate=True,
            intro="Expected loss: the chance of default × the share we would lose. Market-implied default: the "
                  "chance of default the bond's spread is paying us for. If the market's number is higher than "
                  "Bloomberg's, the market may be overpricing the risk, which supports a buy.")
    a1, a2, a3 = st.columns([2, 2, 3])
    a1.number_input("Input default rate from Bloomberg DRSK (%)", value=None, min_value=0.0, max_value=100.0,
                    step=0.1, format="%.2f", key="drsk", placeholder="e.g. 1.50",
                    help="Where: Bloomberg DRSK <GO>, 1-year default probability.")
    a2.number_input("Our bond's yield to worst (%)", value=None, min_value=0.0, max_value=50.0, step=0.05,
                    format="%.3f", key="our_ytw", placeholder="e.g. 8.40",
                    help="Where: Bloomberg YAS on our bond → Yield to worst. Leave empty to use the coupon.")
    a2.markdown("<div class='note small'>Bloomberg YAS (yield to worst). Empty: the coupon is used.</div>",
                unsafe_allow_html=True)
    with a3:
        st.markdown("<div class='note small'><b>Optional:</b> different time frame from Bloomberg? (e.g. DRSK "
                    "5-year). Used for the chance of default until maturity instead of the 1-year rate.</div>",
                    unsafe_allow_html=True)
        b1, b2 = st.columns(2)
        b1.number_input("Default probability (%)", value=None, min_value=0.0, max_value=100.0, step=0.1,
                        format="%.2f", key="drsk_other", placeholder="e.g. 6.00",
                        help="Where: Bloomberg DRSK <GO>, the default probability for a longer time frame.")
        b2.number_input("Over how many years", value=None, min_value=0.5, max_value=30.0, step=1.0,
                        format="%.1f", key="drsk_other_years", placeholder="e.g. 5",
                        help="The time frame that default probability covers.")
    sp_pct = s.recovery[0].recovery_pct if s.recovery else None
    published = published_recovery(sp)
    options = [SP_RECOVERY, SP_PUBLISHED, HIST_RECOVERY] if published else [SP_RECOVERY, HIST_RECOVERY]
    if ss.get("el_recovery") not in options:        # S&P's numbers were cleared: back to the app's estimate
        ss["el_recovery"] = SP_RECOVERY
    labels = {SP_RECOVERY: f"S&P method ({sp_pct:.1f}%)" if sp_pct is not None else "S&P method",
              SP_PUBLISHED: f"S&P published ({published[0]:.0f}%)" if published else "S&P published",
              HIST_RECOVERY: f"Historical average ({dh.HIST_RECOVERY_PCT:.0f}%)"}
    pick = st.radio(
        "Recovery to use", options, key="el_recovery", horizontal=True, format_func=labels.get,
        help="How much of the bond we get back if the company defaults. S&P method: the app's own estimate, "
             "today's recovery from the section above (S&P's stressed default, with all secured debt and priority "
             "claims paid first). S&P published: the recovery S&P itself gives our bond, as typed in the Recovery "
             "section (shown once entered). "
             f"Historical average: about {dh.HIST_RECOVERY_PCT:.0f}%, what senior unsecured bonds have recovered "
             "on average.")
    el = s.expected_loss
    use = {HIST_RECOVERY: dh.HIST_RECOVERY_PCT, SP_PUBLISHED: published[0] if published else None}.get(pick)
    if el is not None and use is not None:
        el = rec.expected_loss(el.default_prob, use, el.bond_yield, el.position, el.yield_label)
    rec_note = ("today's S&P-method recovery above" if pick == SP_RECOVERY else published[1] if pick == SP_PUBLISHED
                else f"the historical average recovery for senior unsecured bonds ({dh.HIST_RECOVERY_PCT:.0f}%)")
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
               f"100% − {el.recovery_pct:.1f}% recovery", "plain", f"Uses {rec_note}."),
          card("Expected loss a year", f"{el.expected_loss_rate * 100:.2f}%",
               f"${el.expected_loss_dollars:,.0f} on ${el.position:,.0f}", "plain",
               f"{el.default_prob * 100:.2f}% × {el.loss_given_default * 100:.1f}%"),
          card("Expected yield", f"{el.expected_yield * 100:.2f}%",
               f"${el.expected_income_dollars:,.0f} a year on ${el.position:,.0f}", "main",
               (f"Yield to worst {el.bond_yield * 100:.3f}% − expected loss {el.expected_loss_rate * 100:.2f}%."
                if el.yield_label == "yield to worst" else
                f"Coupon {coupon * 100:.3f}% − expected loss {el.expected_loss_rate * 100:.2f}%. Enter the yield to "
                "worst above to use the market yield instead.")))
    other, other_years = ss.get("drsk_other"), ss.get("drsk_other_years")
    if (other is None) != (other_years is None):
        note("Enter both the default probability and its number of years to use a different time frame; until "
             "then the 1-year DRSK is used.", small=True)
    used_other = other is not None and other_years is not None
    life = rec.loss_to_maturity(years_left, el.recovery_pct, el.position, el.default_prob,
                                other / 100 if used_other else None, other_years if used_other else None)
    if life:
        st.markdown(f"**Until maturity ({terms.bond_maturity:%b %Y}, {life.years:.1f} years left)**")
        why = " ".join(life.steps)
        cards(card("Chance of default by maturity", f"{life.cumulative_prob * 100:.2f}%",
                   f"{life.annual_prob * 100:.2f}% a year, compounded", "plain", why),
              card("Loss if it defaults", f"{life.loss_given_default * 100:.1f}%",
                   f"100% − {el.recovery_pct:.1f}% recovery", "plain"),
              card("Expected loss by maturity", f"{life.expected_loss_rate * 100:.2f}%",
                   f"${life.expected_loss_dollars:,.0f} on ${el.position:,.0f}", "main", why),
              card("Yearly chance from", f"DRSK {other_years:g}-year" if used_other else "DRSK 1-year",
                   life.source, "plain"),
              card("Expected yield until maturity", f"{(el.bond_yield - life.yearly_loss_rate) * 100:.2f}%",
                   f"${el.position * (el.bond_yield - life.yearly_loss_rate):,.0f} a year on ${el.position:,.0f}",
                   "main",
                   f"{'Yield to worst' if el.yield_label == 'yield to worst' else 'Coupon'} "
                   f"{el.bond_yield * 100:.3f}% − yearly expected loss {life.yearly_loss_rate * 100:.2f}% "
                   f"({life.annual_prob * 100:.2f}% a year × {life.loss_given_default * 100:.1f}% loss if it "
                   "defaults)."))
        if not used_other:
            note("Expected yield until maturity matches the 1-year figure because the same yearly chance is assumed "
                 "every year. Enter Bloomberg's longer time frame above to see how the risk over the bond's life "
                 "changes it.", small=True)
        note("Not 1-year chance × years: a company can only default once, so the chances compound "
             "(1 − (1 − yearly)^years). Multiplying overstates it, more so for big chances.", small=True)
    oas = ss.get("px_oas")
    if oas is None:
        note("Enter the current spread / OAS in the fair price section below to compare with the market.",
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


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def market_rates(years: tuple, grades: tuple, day: str):
    """Treasury yields and rating-index yields, refreshed at most every few hours (saved copy if offline)."""
    return rates_engine.load(list(years), list(grades), today=dt.date.fromisoformat(day))


def refi_options(cap, ytw, saved_rating: str = "") -> list:
    """saved_rating: the S&P issuer rating saved with the recovery inputs, used until the S&P box is drawn
    (the box starts from the same value, but is drawn after this runs)."""
    today = dt.date.today()
    years = tuple(sorted({today.year} | {i.issue_date.year for i in cap.instruments if i.issue_date}))
    key = f"sp_rating_{ss.bundle_version}"
    rating = (ss.get(key) if key in ss else saved_rating) or ""
    grade = rates_engine.grade_of(rating)
    r = market_rates(years, (grade,) if grade else (), today.isoformat())
    return refi_engine.rate_options(cap, r, today, bloomberg_ytw=ytw,
                                    rating="" if rating == SP_NOT_RATED else rating)


def show_refinancing(result) -> None:
    r = result.refinancing
    section("Refinancing the next large maturity", [r.explanation] if r else [], estimate=True)
    options = ss.get("refi_options") or []
    used = r.used_source if r else ""
    if options:
        st.markdown("**The new rate**: your Bloomberg yield to worst if typed in, otherwise the newest loan rate "
                    "plus a fixed-rate premium (or your own rate). The checks are for comparison.")
        table(["Rate", "How it is built", "Source"],
              [R(("✓ " if o.label == used else "") + o.label,
                 [C("n.a." if o.rate is None else f"{o.rate * 100:.2f}%"), C(o.short or o.how), C(o.source)],
                 hover=o.how, cls="total" if o.label == used else "") for o in options], first="Way")
    a1, a2, _ = st.columns([2, 2, 3])
    a1.number_input("Optional: Bloomberg yield to worst (%)", value=None, min_value=0.0, max_value=50.0, step=0.05,
                    format="%.3f", key="ytw", placeholder="e.g. 5.80",
                    help="Where: Bloomberg YAS on the maturing bond (or a similar recent new issue) → Yield to "
                         "worst. The most exact rate; it is used first.")
    a2.number_input("Optional: your own rate (%)", value=None, min_value=0.0, max_value=50.0, step=0.05,
                    format="%.3f", key="refi_own", placeholder="e.g. 6.50",
                    help="Any rate you prefer; it replaces all of the above and every number follows.")
    if not r:
        nxt = next_large_maturity(edited_cap)
        if nxt is not None and nxt.rate is None:
            note(f"The next large maturity is {nxt.name}, but its interest rate was not found in the documents, so "
                 "the cost of refinancing it cannot be worked out. Enter its coupon in the Rate % column of the debt table above to "
                 "see the estimate.")
        else:
            note("No large maturity found in the debt table.")
        return
    i = r.instrument
    when = f"{i.maturity_date:%b %Y}" if i.maturity_date else "n.a."
    is_bbg = "Bloomberg" in r.used_source
    cards(card("Next large maturity", money(i.principal), f"{i.name} · due {when} · {pct(i.rate, 3)} today", "plain",
               "The first maturity that is at least 10% of total debt."),
          card("New rate", f"{r.used_rate * 100:.2f}%", r.used_source, "main",
               "The Bloomberg yield to worst you entered." if is_bbg else
               "The rate the maturing debt would be refinanced at (the ✓ row in the table above)."),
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


@st.cache_resource(show_spinner=False)
def _saved_documents(names: tuple) -> dict:
    return docs_engine.saved_documents(DOC_CACHE)


def saved_documents() -> dict:
    """Every PDF read before, from its saved text copy (kept in memory until a new file is saved)."""
    names = tuple(sorted(p.name for p in DOC_CACHE.glob("*.json"))) if DOC_CACHE.is_dir() else ()
    return _saved_documents(names)


SAMPLE_READINGS = ROOT / "fixtures" / "sample_readings"


def seed_sample_readings() -> None:
    """The sample documents come already read: their saved readings ship with the app (the reading folder itself
    is not kept online), so they are copied in when missing. CREDIT_NO_SAMPLE_READINGS=1 (tests) leaves them
    unread, to try the reading steps."""
    if os.environ.get("CREDIT_NO_SAMPLE_READINGS") or not SAMPLE_READINGS.exists():
        return
    EXTRACT_CACHE.mkdir(parents=True, exist_ok=True)
    for f in SAMPLE_READINGS.glob("*.json"):
        if not (EXTRACT_CACHE / f.name).exists():
            (EXTRACT_CACHE / f.name).write_bytes(f.read_bytes())


def load_documents() -> tuple:
    files = [(f.name, f.getvalue()) for f in (ss.get("doc_uploads") or saved("bond_documents"))]
    folder_problem = ""
    if not ONLINE and (ss.get("doc_folder") or "").strip():
        found, folder_problem = folder_files(ss.doc_folder)
        names = {n for n, _ in files}
        files += [(n, d) for n, d in found if n not in names]
    if not files and ss.get("use_sample_docs", False) and not sec_debt_documents():
        files = [f for pre in fixture_prefixes() for f in sample_documents(load_fixture_bundle(pre)["terms"])]
        seed_sample_readings()
    docs, problems = [], [folder_problem] if folder_problem else []
    if files:
        with st.spinner("Reading the documents..."):
            for name, data in files:
                try:
                    docs.append(read_document(name, data))
                except docs_engine.DocumentError as e:
                    problems.append(f"Could not read {name}: {e}")
    have = {d.fingerprint for d in docs}
    docs += [d for d in sec_debt_documents() if d.fingerprint not in have]      # pulled from SEC in the sidebar
    return docs, problems



# ============================================================ reading the documents with an AI chat (Milestone 4)
# Each document is read on its own, with the same instructions, free through the person's own AI chat
# account: one small file per document, then paste the AI's reply. Every answer is saved, so a document is
# only read once.
# The answers are grouped by company, and the Results tab shows the company picked in the sidebar.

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
    if not ss.get("doc_uploads"):
        using_saved(saved("bond_documents"))
    if not ONLINE:
        st.text_input("Or read every PDF in a folder on this computer", key="doc_folder",
                      placeholder="Paste the folder's path from File Explorer",
                      help="Every .pdf file in that folder is read. Leave empty to skip.")
    sec_debt_box()
    st.checkbox("Read the sample documents behind the saved terms", key="use_sample_docs", value=False,
                disabled=bool(ss.get("doc_uploads") or ss.get("doc_folder") or saved("bond_documents")
                              or sec_debt_documents()),
                help="The XPO PDFs in the project folder. Ignored when you upload files or read a folder.")
    docs, problems = load_documents()
    for p in problems:
        st.error(md(p))
    return docs


# ---------------------------------------------------------------- sidebar 3: reading them with an AI chat

def sidebar_reading(docs: list) -> tuple:
    """(companies read so far, documents not read yet)."""
    st.header("3. Read them with your AI chat (free)")
    companies, unread = ai.group_companies(docs, EXTRACT_CACHE, frozenset(ss.get("reread", ())))
    if unread:
        note(f"{len(unread)} document{'s' if len(unread) != 1 else ''} to read with your AI of choice "
             "(Claude preferred; free or paid plan): the steps are in the yellow \"Read your documents first\" tab. "
             "Each document is read once and saved.", small=True)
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
        ss.company_gaps = ["No 10-Q (debt table) has been read for this company yet, so results that need the "
                           "debt table (liquidity, recovery, refinancing, debt capacity) are skipped. Upload its "
                           "latest 10-Q."]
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
                                 help="Brings back a reading without going through the AI again.")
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
            ss.company_gaps = []
        elif kind == "file":
            set_base_bundle(item[1])
            ss.company_problems = []
            ss.company_gaps = []
        else:
            ss.company_gaps = []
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
            counts = ai.check_quotes(bundle, docs, saved_documents())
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
    """The AI's reply for one document: the uploaded reply file if there is one, otherwise the pasted text."""
    up = ss.get(f"free_up_{tag}")
    if up is not None:
        return up.getvalue().decode("utf-8", errors="replace")
    return ss.get(f"free_paste_{tag}", "") or ""


def ai_choice_label(name: str) -> str:
    return "Claude (preferred)" if name == "Claude" else name


def ai_picker(key: str, where=st) -> str:
    """Which AI chat the replies come from. Saved with each reading, so its label says who wrote it."""
    return where.selectbox("Which AI are you using?", ai.AI_CHOICES, key=key, format_func=ai_choice_label,
                           help="Claude is preferred: the instructions were written and tested with it. The app "
                                "checks every reply the same way whichever AI wrote it.")


def start_free_run(pending: list) -> None:
    """The Run button: the replies are checked at the start of the next run, under a loading wheel."""
    ss.free_run_pending = [d.fingerprint for d in pending]


def run_free_replies(pending: list) -> None:
    """Check every pasted reply, save the good ones, keep a message for the others."""
    reader = ss.get("ai_used") or "Claude"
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
            ai.save_run(ai.free_document_run(answer, d, reader), EXTRACT_CACHE)
            ss.setdefault("reread", set()).discard(d.fingerprint)
            ss.ai_just_read = d.fingerprint


def show_free_route(unread: list) -> None:
    pending = unread
    if not pending:
        return
    st.subheader("Read your documents with your AI chat (free)")
    n = len(pending)
    st.markdown(md(
        f"{n} document{'s' if n != 1 else ''} still to read.\n\n"
        "1. **Download each of the files the wizard made for you** (one per document, below).\n"
        "2. **Copy the message below and paste it into your AI of choice (Claude preferred)**, with that "
        "document's file attached. Use a new conversation for each document.\n"
        "3. **Paste the response the AI gave you for each document under its own box.** The response starts "
        "with {.\n"
        "4. **Press Run** at the bottom. Wait up to 2 minutes for it to run, depending on size."))
    ai_picker("ai_used")
    st.markdown("**The message to send with every document**")
    st.code(ai.PASTE_MESSAGE, language=None, wrap_lines=True)
    for i, d in enumerate(pending, 1):
        tag = d.fingerprint[:12]
        with st.container(border=True):
            st.markdown(f"**{i}. {esc(d.type_label)}:** {esc(d.name)}")
            c1, c2 = st.columns([1, 2])
            c1.download_button("(1) Download this document's file", free_file(d),
                               file_name=f"{slug(d.name.rsplit('.', 1)[0])}_for_ai.txt", mime="text/plain",
                               key=f"free_dl_{tag}")
            c1.caption(f"About {ai.document_tokens(d):,} tokens. (2) Attach it in a new conversation with "
                       "your AI and send the message above.")
            with c1.expander("Attaching doesn't work? Copy the text instead"):
                st.caption("Press the copy icon at the top right of the box, paste it into your AI's chat box "
                           "(most AI chats turn long text into an attachment), then send the message above.")
                st.code(free_file(d), language=None, height=120)
            if d.fingerprint in ss.get("reread", ()):
                c1.button("Keep the saved reading instead", key=f"keep_{tag}",
                          on_click=lambda f=d.fingerprint: ss.reread.discard(f))
            c2.text_area("(3) Paste the AI's response for this document here", key=f"free_paste_{tag}",
                         height=110, placeholder="The response starts with {\"company\": ...")
            c2.file_uploader("...or upload the AI's response, if it gave it as a file", key=f"free_up_{tag}",
                             type=["json", "txt", "md"],
                             help="Only the AI's answer goes here, not the file from step (1).")
            if ss.get(f"free_err_{tag}"):
                problems, fix = ss[f"free_err_{tag}"]
                c2.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {p}" for p in problems[:8]) +
                            ("\n- ..." if len(problems) > 8 else "")))
                c2.caption("If the AI needs to fix it, send this in the same conversation, then paste "
                           "its new reply and press Run again:")
                c2.code(fix, language=None, wrap_lines=True)
    filled = sum(bool(reply_text(d.fingerprint[:12]).strip()) for d in pending)
    ready = filled == len(pending)
    st.button("Run", key="free_run", type="primary", disabled=not ready, on_click=start_free_run,
              args=(pending,), width="stretch",
              help="Checks every reply, then the other tabs show the company's terms and results. It can "
                   "take up to 2 minutes, depending on size.")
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
        title += " (upload the documents to check them; files read before are checked automatically)"
    else:
        absent = counts.get(docs_engine.NO_DOCUMENT, 0)
        title += (f", {found} on the cited page" + (f", {unverified} not found" if unverified else "") +
                  (f", {absent} in a document not uploaded" if absent else ""))
    if unverified:
        st.warning(md(f"{unverified} quote{'s' if unverified != 1 else ''} could not be found in the documents. "
                      "Those terms are marked ✗ unverified in 'Terms and sources'. Check them before relying on "
                      "them."))
    with st.expander(title, expanded=False):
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
        comp = view.get("company")
        if comp is not None and comp.runs:
            note("Read by: " + "; ".join(f"{d.name} ({r.reader}, {r.created[:10]})"
                                         for d, r in zip(comp.docs, comp.runs)), small=True)
        if bundle["terms"].get("not_found"):
            types = {(d or {}).get("type") for d in docs_info.values()}
            gaps, elsewhere = ai.real_gaps(bundle["terms"]["not_found"], types)
            if gaps:
                note("Not found in the documents read: " + "; ".join(gaps[:12]) +
                     (f" (and {len(gaps) - 12} more)" if len(gaps) > 12 else ""), small=True)
            if elsewhere:
                note(f"{elsewhere} other item{'s' if elsewhere != 1 else ''} the AI listed as not found sit in "
                     "another document you uploaded (for example bank tests in the credit agreement, or the debt "
                     "table in the 10-Q), so they are not gaps.", small=True)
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
        if not quote:                         # the value alone is fine: it is marked as typed in, with no quote
            out["source"] = {"document": item.document, "typed": True,
                             "section": TYPED_NO_QUOTE, **({"page": int(page)} if page else {})}
            return out, ""
        if not page:
            return None, "Add the PDF page the quote is on (or clear the quote to save the value alone)."
        info = ss.review["bundle"]["terms"]["documents"]
        doc = docs_engine.match_documents(info, docs, saved_documents()).get(item.document)
        result, pages = docs_engine.check_citation(quote, int(page), doc)
        if result == docs_engine.NOT_FOUND:
            return None, f"That quote is not in the document. Copy it word for word from p.{int(page)}."
        if result == docs_engine.NO_DOCUMENT:
            return None, "That document has not been uploaded or read before, so the quote cannot be checked."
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
                    col().number_input("PDF page (optional)", value=None, min_value=1, step=1,
                                       key=f"rv_page_{tag}")
                    col().text_input("Section (optional)", key=f"rv_section_{tag}")
                    st.text_input("Quote (optional), word for word from that page", key=f"rv_quote_{tag}",
                                  help="Leave it empty to save just the value: it is then marked \"typed in by "
                                       "you, no quote\". A quote you add is checked against the page.")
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


# Run was pressed: a loading wheel at the top of the page stays until every result has been drawn
RUNNING = ss.pop("free_run_pending", None)
WAIT_BOX = st.empty()
if RUNNING:
    WAIT_BOX.markdown("<div class='wait'><span class='wheel'></span><div>Checking the AI's responses and running "
                      "the results...<small>This can take up to 2 minutes, depending on the size of the "
                      "documents. Please wait.</small></div></div>", unsafe_allow_html=True)


def end_wait() -> None:
    WAIT_BOX.empty()


show_how_models_were_read()
with docs_box:
    read_docs = sidebar_documents()
    checklist_slot = st.container()
if RUNNING:
    run_free_replies([d for d in read_docs if d.fingerprint in RUNNING])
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
TAB_NAMES = ["Home", "EBITDA and covenants", "Cash flow, debt capacity and liquidity", "Loss, recovery and value",
             "Defaults", "Credit story", "Slides and downloads"]

START_PURPOSE = """**Function's Purpose:**

Buying a bond means lending money to a company, so two questions decide the call: can the company keep paying
us, and what protects us if it cannot? This function answers both. Give it your model (one file per scenario,
such as Base and Downside) and the company's legal documents: the bond's indenture, its bank loan agreements and
its latest 10-Q. It reads the promises the company made to its lenders (its covenants and baskets, each with a
page and quote), then runs your numbers through them year by year in every scenario: how close the company is
to its limits, how much more debt could be added ahead of us, whether its cash and revolver cover what comes
due, and how much we would get back in a default. The results come as tables, charts and slides ready for the
pitch.

**What it finds, tab by tab**

*Home*
- **Terms and sources:** every term read from the documents, each with its page and a quote, and whether the
  quote was found on that page.
- **Review:** only the terms where you need to decide something, such as a value that is missing or that the
  documents and the saved terms disagree on.
- **Alerts:** errors in your model and anything that changes how far the results can be trusted.

*EBITDA and covenants*
- **EBITDA:** your adjusted EBITDA next to the company's own figure, and which add-backs you accept.
- **Covenants, by category:** a scorecard, then every covenant sorted into the categories of the Simpson Thacher
  covenant handbook and compared with the typical terms, each with its page and quote. Inside the categories:
  - **FCCR (fixed charge coverage):** how many times earnings cover the interest bill (yours after capital
    spending), and the bond's ratio test for new debt.
  - **What the bond lets the company do:** whether it is allowed to add secured debt or pay cash out to
    shareholders.
  - **Covenant tests:** the banks' limits (such as maximum debt to earnings), whether the company passes each
    year, and how far earnings could fall before it fails.

*Cash flow, debt capacity and liquidity*
- **Free cash flow:** the cash left each year after capital spending and interest, and how much goes to
  shareholders and how much pays down debt.
- **New debt capacity** (estimate): how much more the company could borrow under the bond's rules, with each
  line's formula worked through.
- **Liquidity vs. maturities:** whether cash and the revolver cover the debt coming due each year, and a chart of
  when each loan and bond comes due (with the revolver).
- **Debt instruments:** every loan and bond, with its size, rate, issue date and maturity.

*Loss, recovery and value*
- **Refinancing** (estimate): what replacing the next large maturity would cost: your Bloomberg yield to worst if
  you type it in, otherwise the newest loan rate plus a fixed-rate premium, with market yields as checks.
- **Altman Z-score:** a standard early warning of financial distress, with the S&P rating whose median score is
  closest.
- **Recovery** (S&P method, estimate): how much bondholders would get back if the company defaulted.
- **Expected loss and market-implied default** (estimate): the loss to expect, and the chance of default the
  bond's spread is paying for.
- **Fair price** (estimate): what the bond is worth at the spread you think is fair, against today's price.

*Defaults*
- **Why companies defaulted:** how often US companies at each S&P rating have defaulted, and why companies in
  this industry did.

*Slides and downloads*
- The results as an Excel file or a web page to share, and slides in CREDIT's format with commentary.

Each result has a "how" box with the inputs, the math and the source."""

START_STEPS = """**Follow the steps on the left-hand side:**

Saved this company before? Go straight to step 5.

1. **Your models:** upload your model files (.xlsx), one per scenario (for example Base and Downside).
2. **Company documents:** upload the bond's indenture, the credit agreements (revolver, term loan) and the
   latest 10-Q (.pdf). You can select all of them at once, or paste the path of a folder that holds them.
3. **Read them with your AI chat (free):** the steps then appear in a yellow tab, "Read your documents first". Download each file the
   wizard made, attach it in a new conversation with your AI of choice (Claude preferred) with the message
   shown, paste the AI's response back into that document's box, and press Run. Each document is read once and
   saved.
4. **Company:** if the documents are for more than one company, pick which one to show.
5. **Saved companies** (at the bottom of the left side):
   - **To load a company saved before:** pick it under **Load a company's saved documents**. Every upload box
     above fills itself with its documents, already read, in both functions, so you can skip steps 1 to 4.
     A file you upload yourself is used instead of the saved one.
   - **To save a new company:** once its documents are uploaded, open **Save my uploads for next time**, type
     the company's name and press **Save**. What your AI chat reads later is added to it on its own. Everyone
     using the app can then load it from the list.

The results, slides and downloads appear here once your models and documents are in.

To try the app first, tick **Use the XPO sample models** and **Read the sample documents behind the saved
terms**."""

if NOTHING_LOADED:
    st.markdown(START_PURPOSE)
    documents_needed()
    st.divider()
    st.markdown(START_STEPS)
    end_wait()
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
    with st.expander("Change the debt table (from the 10-Q)", expanded=False):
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
    for w in bond_choice.warnings:
        st.warning(md(w))


def _pct_text(v, digits=1) -> str:
    return "n.a." if v is None else f"{v:.{digits}f}%".replace(".0%", "%")


def _times_text(v) -> str:
    try:
        return f"{float(v):.1f}x".replace("-", "−")
    except (TypeError, ValueError):
        return v or "n.a."


N_SIMILAR = 5                   # the closest defaults shown, and researched if needed


def research_closest(picks: list) -> list:
    """Looks up, on SEC EDGAR, why each of the closest defaults defaulted, if not done before (free: no AI).
    Returns plain-English notes for the ones that could not be looked up. Results are saved, so each default is
    only looked up once."""
    saved = dres.load_saved()           # hand-researched defaults have no SEC number and are never redone
    todo = [sm.default for sm in picks if sm.default.extra.get("cik")
            and not dres.is_current(saved.get(dres.key_of(sm.default)))]
    problems = []
    if not todo or dres.OFFLINE:
        return problems
    with st.status(f"Reading SEC filings for {len(todo)} of the closest defaults (first time only, about "
                   f"{10 * len(todo)} seconds)...", expanded=False) as box:
        for d in todo:
            box.write(f"{d.company}: bankruptcy 8-K, press release, last 10-K and 10-Q")
            try:
                dres.research(d)
            except Exception as e:              # noqa: BLE001  (no internet, SEC busy, odd filing)
                problems.append(f"{d.company}: could not be looked up ({e if isinstance(e, dres.ResearchError) else plain_reason(e)}).")
        box.update(label="SEC filings read", state="complete")
    return problems


def show_default_history(terms, sp, result=None) -> None:
    """Milestone 7: default rates by S&P grade (left), top reasons (right), the most recent defaults in the
    industry, and the defaults most like our bond, each with why it defaulted in the company's own words."""
    found = dh.lookup_sic(terms.company)
    sic_industry = dh.industry_of_sic(found["sic"]) if found else None
    cov = dh.sheet_coverage()
    if cov:
        left = cov["left_out"]
        groups = [(n, g) for g, n in left.items()]
        words = {"foreign issuer": "foreign issuers",
                 "trust, securitisation or other special-purpose vehicle":
                     "trusts, securitisations and other special-purpose vehicles",
                 "church, school or charity": "churches, schools and charities"}
        parts = [f"{n} {words.get(g, 'names that could not be identified as US operating companies')}"
                 for n, g in sorted(groups, reverse=True)]
        scope = (f" The Bloomberg defaulted-bond sheet has {cov['bonds']:,} bonds from {cov['issuers']:,} issuers "
                 f"(most issuers had several bonds). This section uses the {cov['kept']} US companies, public and "
                 f"private, and leaves out {', '.join(parts[:-1])} and {parts[-1]}.")
    else:
        scope = " US companies, public and private, from the Bloomberg defaulted-bond sheet."
    section("Why US companies in your industry defaulted", [],
            intro="History, not a forecast: how often US companies at each S&P rating have defaulted, and why US "
                  f"companies in this industry defaulted since {dh.START_YEAR}." + scope)
    options = dh.INDUSTRIES
    start = options.index(sic_industry) if sic_industry in options else options.index("Transportation")
    industry = st.selectbox(
        "Industry", options, index=start, key="default_industry",
        help=(f"From the company's SIC code on SEC EDGAR: {found['sic']} ({found['sic_name']}). Change it if the "
              "company fits another group better.") if found else
             "The company's SIC code could not be found on SEC EDGAR, so pick its industry.")
    rating = (sp.get("published") or {}).get("issuer_rating")
    business = dh.business_of_sic(found["sic"]) if found else None
    our_sic = found["sic"] if found else None
    k, lev, fccr, cov = _latest_ratios(result)
    years_left = max((terms.bond_maturity - dt.date.today()).days / 365.25, 0.0)
    same_label = f"Same stage as our bond: {years_left:.1f} years before the default"
    stage = st.radio(
        "Ratios of the defaulted companies", [same_label, "The last annual report before the default"],
        key="default_ratio_when", horizontal=True,
        help=f"Our bond matures in {years_left:.1f} years. 'Same stage' shows each defaulted company's ratios from "
             f"the annual report closest to {years_left:.1f} years before it defaulted, so you see how it looked at "
             "the point our bond is at today. The closest defaults are then picked on those figures too."
    ) == same_label

    def load():
        return _ratios_for_view(dres.apply_saved(dh.load_defaults()), stage, years_left)

    defaults = load()
    picks = dh.similar(defaults, industry, business, rating, lev, fccr, n=N_SIMILAR, sic=our_sic)
    for _ in range(3):              # newly found ratios can change which defaults are closest: look those up too
        before = [sm.default.company for sm in picks]
        lookup_problems = research_closest(picks)
        SECTION_PROBLEMS.extend(f"Default history: {x}" for x in lookup_problems)
        defaults = load()
        picks = dh.similar(defaults, industry, business, rating, lev, fccr, n=N_SIMILAR, sic=our_sic)
        if [sm.default.company for sm in picks] == before:
            break

    left, right = st.columns(2, gap="medium")
    grade = dh.grade_of(rating)
    notch = dh.notch_of(rating)
    table_sp = dh.sp_table()
    with left:
        st.markdown("**Share of US companies that defaulted, by S&P rating (1981–2024)**")
        by_grade = st.toggle("Group by letter grade", key="sp_by_grade", value=False,
                             help="Off: one row per notch (BB+, BB, BB-). On: one row per letter grade (BB), "
                                  "which averages its three notches.")
        rows = []
        for r, rates in (dh.rate_rows(table_sp) if by_grade else dh.modifier_rows(table_sp)):
            mine = (r == grade) if by_grade else (r == notch)
            rows.append(R(r + ("  ◀ your bond" if mine else ""), [
                C(f"{rates[y]:.2f}%", "yellow" if mine else "") for y in dh.HORIZONS],
                cls=("total slim" if mine else "slim")))
        table([f"{y}-year" for y in dh.HORIZONS], rows, first="Rating", slide=False)
        st.caption(md(
            "Company defaults from 1981 to 2024: the share of US companies with each rating that defaulted within "
            "1, 3, 5 and 10 years. Source: S&P Global Ratings, *2024 Annual U.S. Corporate Default and Rating "
            "Transition Study*, " + ("table 12." if by_grade else "table 13.") +
            ("" if grade else " No S&P rating is on file for this company, so no row is highlighted.")))
    mine = [d for d in defaults if d.industry == industry]
    with right:
        if not mine:
            st.markdown(f"**{industry}**")
            st.info(md(f"No defaults in this industry since {dh.START_YEAR} in the Bloomberg list (US public "
                       "companies only)."))
            return
        top, total = dh.top_reasons(defaults, industry)
        st.markdown(f"**Top reasons companies in {industry.lower()} defaulted**")
        st.caption(f"{len(mine)} defaults since {dh.START_YEAR}; reason found for {total} so far")
        if not total:
            st.info(md(f"{len(mine)} defaults in this industry since {dh.START_YEAR}, but why they defaulted "
                       "has not been found yet for any of them. It is looked up for the closest defaults to "
                       "each bond you analyze, so this fills in over time."))
        else:
            rows = [R(reason, [C(_pct_text(p, 0)), C(str(n))]) for reason, n, p in top]
            shown = sum(n for _, n, _ in top)
            if shown < total:
                rows.append(R("Other reasons", [C(_pct_text(100.0 * (total - shown) / total, 0)),
                                                C(str(total - shown))]))
            rows.append(R("Total", [C("100%"), C(str(total))], cls="total"))
            table(["% of defaults", "Defaults"], rows, first="Main reason", slide=False)
            small = f" Only {total} defaults, so treat the percentages as rough." if total < dh.SMALL_SAMPLE else ""
            st.caption(md(f"Each default counts once, under its main reason. Based on the {total} of {len(mine)} "
                          f"defaults in this industry whose reason has been found so far (it is looked up for the "
                          f"closest defaults to each bond analyzed).{small}"))
        _look_up_industry(mine, industry)
    _industry_chart(defaults, industry)
    n_all = len(mine)
    show_all = n_all > 10 and st.toggle(f"Show all {n_all} defaults in {industry.lower()}", key="default_show_all")
    recent = dh.recent(defaults, industry, n=n_all if show_all else 10)
    st.markdown(f"**The {len(recent)} most recent defaults in {industry.lower()}" +
                (f" (of {n_all})**" if len(recent) < n_all else "**"))
    rows = []
    for d in recent:
        rows.append(R(d.company, [
            C(d.date), C(d.default_type or "n.a."), C(d.rating_at_issue or "n.a.", "",
                                                      "Rating of the bond shown when it was issued. n.a.: not in "
                                                      "the Bloomberg list." if not d.rating_at_issue else
                                                      "Rating of the bond when it was issued (Bloomberg)."),
            C(_pct_text(d.recovery_pct), "", (d.recovery_basis or "Not known") +
              (f". Source: {d.recovery_source}." if d.recovery_source else ".")),
            C(_times_text(d.leverage), "", _ratio_hover("Debt ÷ EBITDA", d)),
            C(_times_text(d.extra.get("coverage_shown")), "", _ratio_hover("EBITDA ÷ interest", d)),
            C(_times_text(d.fccr), "", _ratio_hover("(EBITDA − capex) ÷ interest", d)),
            C(d.economy)], hover=_why_hover(d)))
    table(["Date", "Type", "Rating at issue", "Recovery", "Leverage", "Coverage", "FCCR", "Economy"], rows,
          first="Company", col_cls=["", "left wrap", "left wrap", "", "", "", "", "left wrap"], slide=False)
    st.caption(md("Recovery is what the bonds got back (hover to see the source); n.a. means not known. " +
                  _ratio_note(stage, years_left) + " Why a company defaulted is looked up when it is one of the "
                  "closest defaults to a bond you analyze."))
    show_similar_defaults(picks, defaults, industry, business, our_sic, rating, k, lev, fccr, cov, stage,
                          years_left)


def _industry_chart(defaults: list, industry: str) -> None:
    """Bar chart: how many defaults each industry had since 2010 in the Bloomberg list, ours highlighted."""
    periods = [("2010-14", 2010, 2014), ("2015-19", 2015, 2019), (f"2020-{str(dt.date.today().year)[2:]}", 2020, 9999)]
    rows = {}
    for d in defaults:
        r = rows.setdefault(d.industry, {"Industry": d.industry, "Defaults": 0, **{p: 0 for p, _, _ in periods}})
        r["Defaults"] += 1
        y = int(d.date[:4])
        r[next(p for p, lo, hi in periods if lo <= y <= hi)] += 1
    total = sum(r["Defaults"] for r in rows.values())
    df = pd.DataFrame(sorted(rows.values(), key=lambda r: -r["Defaults"]))
    df["Share"] = (100 * df["Defaults"] / total).round(1).astype(str) + "% of all defaults"
    df["Yours"] = df["Industry"].eq(industry).map({True: "Your industry", False: "Other industries"})
    order = list(df["Industry"])
    st.markdown(f"**Which industries had the most US defaults since {dh.START_YEAR}**")
    y = alt.Y("Industry:N", sort=order, title=None, axis=alt.Axis(labelLimit=260, ticks=False, domain=False, labelOverlap=False,
                                                                  labelFontSize=11))
    bars = alt.Chart(df).mark_bar(cornerRadiusEnd=4, size=14).encode(
        x=alt.X("Defaults:Q", title="Number of defaults", axis=alt.Axis(grid=True, gridOpacity=0.35, tickMinStep=1)),
        y=y,
        color=alt.Color("Yours:N", scale=alt.Scale(domain=["Your industry", "Other industries"],
                                                   range=[GRAPH_COLOURS[0], "#b9bcc2"]), legend=None),
        tooltip=["Industry", "Defaults", "Share"] + [p for p, _, _ in periods])
    label = alt.Chart(df[df["Industry"] == industry]).mark_text(align="left", dx=6, fontWeight="bold").encode(
        x="Defaults:Q", y=y, text=alt.Text("Defaults:Q", format="d"))
    st.altair_chart((bars + label).properties(height=22 * len(df) + 30), width="stretch")
    mine = rows.get(industry, {}).get("Defaults", 0)
    rank = order.index(industry) + 1 if industry in order else None
    st.caption(md(
        f"Defaults by industry in the Bloomberg list since {dh.START_YEAR} ({total} in all; US companies only). "
        + (f"{industry} is highlighted: {mine} defaults, number {rank} of {len(order)}. " if rank else "") +
        "Hover a bar for the split by period (2015-19 was the oil and gas crash). These are counts, not default "
        "rates: the Bloomberg list only holds bonds that defaulted, not every bond outstanding, so a big industry "
        "can top this chart while its default rate is low."))


def _look_up_industry(mine: list, industry: str) -> None:
    """A button that looks up every default in the industry not looked up yet (free; a few seconds each)."""
    saved = dres.load_saved()
    todo = [d for d in mine if d.extra.get("cik") and not dres.is_current(saved.get(dres.key_of(d)))]
    private = sum(1 for d in mine if not d.extra.get("cik"))
    if private:
        st.caption(f"{private} of the {len(mine)} are private companies with no SEC filings, so their reason "
                   "cannot be looked up.")
    if not todo or dres.OFFLINE:
        return
    minutes = max(1, round(len(todo) * 10 / 60))
    if not st.button(f"Look up the other {len(todo)} now (free, about {minutes} minute{'s' if minutes > 1 else ''})",
                     key="lookup_industry"):
        return
    bar = st.progress(0.0, text="Reading SEC filings...")
    failed = 0
    for i, d in enumerate(todo, 1):
        bar.progress(i / len(todo), text=f"{i} of {len(todo)}: {d.company}")
        try:
            dres.research(d)
        except dres.NetworkError:
            st.warning("SEC EDGAR stopped answering; the ones done so far are saved. Try again later.")
            break
        except Exception:                       # noqa: BLE001  (no filings found: noted on the default)
            failed += 1
    st.rerun()


def _ratios_for_view(defaults: list, stage: bool, years: float) -> list:
    """Puts the ratios to show (and to match on) into each default: from the last annual report before the
    default, or from the one closest to `years` before it (the same stage as our bond)."""
    saved = dres.load_saved()
    for d in defaults:
        r = saved.get(dres.key_of(d)) or {}
        cov = d.extra.get("interest_coverage") or str((r.get("figures") or {}).get("interest_coverage", "") or "")
        if not stage:
            d.extra["coverage_shown"] = cov
            continue
        s = dres.stage_ratios(d, years, saved)
        d.leverage, d.fccr = (str(s.get(x, "")) for x in ("leverage", "fccr"))
        d.extra["coverage_shown"] = str(s.get("interest_coverage", ""))
        d.extra["ratios_fiscal_year"] = s.get("fiscal_year", "")
        d.extra["ratios_source"] = (f"the company's numbers reported to the SEC, {s['years_before']} years before "
                                    "the default") if s else ""
    return defaults


def _ratio_note(stage: bool, years: float) -> str:
    if stage:
        return (f"Leverage, coverage and FCCR are from each company's annual report closest to {years:.1f} years "
                "before it defaulted (within 9 months): the same stage our bond is at today. n.a.: no figures for "
                "that year (SEC's machine-readable figures start in 2009-2011, so older years are often missing).")
    return "Leverage, coverage and FCCR use reported EBITDA from the last annual report before the default."


def _ratio_hover(formula: str, d) -> str:
    fy = d.extra.get("ratios_fiscal_year", "")
    src = d.extra.get("ratios_source") or "the last 10-K before the default"
    return f"{formula}, {fy + ', ' if fy else ''}from {src}." if fy else f"{formula}: not reported."


def _why_hover(d) -> str:
    if not d.paragraph and not d.main_reason:
        r = d.extra.get("research")
        if r and r.get("error"):
            return f"Could not be looked up: {r['error']}."
        if r:
            return "The filings read did not state a clear reason."
        return "Why it defaulted has not been looked up yet."
    out = (d.paragraph + " " if d.paragraph else "") + (f"Main reason: {d.main_reason}" if d.main_reason else
                                                       "Main reason: unclear from the filings")
    if d.secondary_reasons:
        out += f". Also: {d.secondary_reasons}"
    if d.reason_source:
        out += f". Source: {d.reason_source}: “{d.reason_quote}”"
    return out


def _latest_ratios(result) -> tuple:
    """(period, leverage, FCCR) on reported EBITDA, the same way the default dataset measures them."""
    if result is None or not result.scenarios:
        return None, None, None, None
    s = result.scenarios[0]
    k = "LTM" if "LTM" in s.periods else next((x for x in reversed(s.periods) if not x.endswith("P")), None)
    q = s.pdata.get(k) if k else None
    if q is None:
        return None, None, None, None
    e = q.ebitda.get("reported") or q.ebitda.get(s.bases.get(k))
    lev = q.total_debt / e if e and q.total_debt is not None else None
    fccr = (e - q.capex) / q.interest if e and q.interest and q.capex is not None else None
    cov = e / q.interest if e and q.interest else None
    return k, lev, fccr, cov


def show_similar_defaults(picks, defaults, industry, business, our_sic, rating, k, lev, fccr, cov=None,
                          stage=False, years_left=0.0) -> None:
    if not picks:
        return
    st.markdown(f"**The {len(picks)} defaults most like your bond**")
    ours = [f"business: {business.lower() if business else ('SEC code ' + our_sic if our_sic else 'unknown')}",
            f"rating: {rating or 'none'}"]
    if lev is not None:
        ours.append(f"leverage {lev:.1f}x")
    if cov is not None:
        ours.append(f"coverage {cov:.1f}x")
    if fccr is not None:
        ours.append(f"FCCR {fccr:.1f}x")
    rows = []
    for sm in picks:
        d = sm.default
        rows.append(R(d.company, [
            C(d.main_reason or ("unclear" if d.extra.get("research") else "not looked up")),
            C(d.rating_at_issue or "n.a."), C(_times_text(d.leverage), "", _ratio_hover("Debt ÷ EBITDA", d)),
            C(_times_text(d.extra.get("coverage_shown")), "", _ratio_hover("EBITDA ÷ interest", d)),
            C(_times_text(d.fccr), "", _ratio_hover("(EBITDA − capex) ÷ interest", d)), C(f"{sm.points}"),
            C("; ".join(sm.matches) or "Nothing close", "", "Not like ours: " + ("; ".join(sm.differences) or
                                                                                  "nothing"))], hover=_why_hover(d)))
    table(["Main reason", "Rating at issue", "Leverage", "Coverage", "FCCR", "Points", "Why similar"], rows,
          first="Company", col_cls=["left wrap", "", "", "", "", "", "left wrap"], slide=False)
    same = [d for d in defaults if d.industry == industry and dh.same_business(d, business, our_sic)]
    st.caption(md(
        f"Your bond ({k + ' ' if k else ''}{', '.join(ours)}; reported EBITDA, as for the defaults). Points out of "
        "100: same business 40, same S&P grade 25 (one grade apart 12), leverage within 1x 20 (2.5x: 10), FCCR "
        "within 1x 15 (2x: 7). Our rating is today's; theirs is at issue. " +
        (f"Their ratios are from about {years_left:.1f} years before they defaulted, the stage our bond is at "
         "today." if stage else "Their ratios are from the last annual report before they defaulted.") +
        ("" if same or not (business or our_sic) else
         f" No company in the same business defaulted since {dh.START_YEAR} in the list, so these are the "
         f"closest from elsewhere in {industry.lower()}.")))
    with st.expander("Why each of these defaulted, in the company's own words", expanded=False):
        for sm in picks:
            d = sm.default
            r = d.extra.get("research")
            st.markdown(f"**{esc(d.company)}** ({d.date}" + (f", {esc(d.default_type)}" if d.default_type else "") + ")")
            if not r and not d.paragraph:
                st.caption("Not looked up: " + ("this is a private company with no SEC filings, so there is "
                                                "nothing public to read."
                                                if not d.extra.get("cik") else "it will be the next time the page runs "
                                                                               "with an internet connection."))
                continue
            if not r:                                   # hand-researched (transportation)
                st.markdown(md(d.paragraph))
                st.caption(md(f"Main reason: {d.main_reason}. Source: {d.reason_source}: “{d.reason_quote}”"))
                continue
            if r.get("summary"):                        # written by an AI chat, quotes checked by the app
                s = r["summary"]
                st.markdown(md(s["summary"]))
                st.markdown(md(f"Main reason: **{s['main_reason'] or 'unclear'}**" +
                               (f"; also {', '.join(s['secondary_reasons'])}" if s["secondary_reasons"] else "") + "."))
                for q in s["quotes"]:
                    st.markdown(md(f"> “{q['quote']}”  \n> [{q['document']}, page {q['page']}]({q['url']})"))
                st.caption(f"Written by {s.get('written_by', 'Claude')} ({s['written_on']}) from the filing pages; every quote "
                           "was checked word for word against the filing by the app.")
                continue
            if r.get("error"):
                st.caption(f"Could not be looked up: {r['error']}.")
                continue
            reasons = (f"Main reason: **{r['main_reason']}**" if r["main_reason"] else
                       "Main reason: **unclear**: the filings do not say it plainly")
            if r["secondary_reasons"]:
                reasons += f"; also {', '.join(r['secondary_reasons'])}"
            st.markdown(md(reasons + "."))
            if not r["quotes"]:
                st.caption("No sentence in the filings read explains the default.")
            for q in r["quotes"]:
                st.markdown(md(f"> “{q['quote']}”  \n> [{q['document']}, page {q['page']}]({q['url']})"))
        st.caption("Sentences are copied word for word from SEC filings found by the app: the bankruptcy or default "
                   "8-K and its press release, and the last 10-K and 10-Q before the default. The main reason is "
                   "picked by matching key words in them (no AI). Page numbers count the filing's own page breaks.")
    show_summary_route(picks)


def show_summary_route(picks: list) -> None:
    """Free written summary: the app gathers the filing pages into a file, the user asks an AI chat, pastes the
    answer back, and the app checks every quote against the pages before keeping it."""
    can = [sm.default for sm in picks if sm.default.extra.get("cik") and not (
        (sm.default.extra.get("research") or {}).get("error"))]
    if not can:
        return
    with st.expander("Get a written summary of a default from your AI chat (free)", expanded=False):
        st.caption("The sentences above are picked by key words. For a written paragraph instead: pick a default, "
                   "(1) prepare and download its file, (2) attach it in a NEW conversation with your AI of choice "
                   "(Claude preferred) and send the message below, (3) paste the AI's response here. The app checks every quote against the filing "
                   "before keeping the summary, and saves only the summary (never the filings).")
        names = {f"{d.company} ({d.date})": d for d in can}
        label = st.selectbox("Default", list(names), key="sum_pick")
        d = names[label]
        key = dres.key_of(d)
        done = (d.extra.get("research") or {}).get("summary")
        if done:
            st.success(f"Already summarized on {done['written_on']}: it is shown above. You can write it again "
                       "below.")
        docs_all = ss.setdefault("sum_docs", {})
        if st.button("(1) Prepare the file (reads the filings again, about 10 seconds)", key="sum_prep"):
            with st.spinner("Reading the SEC filings..."):
                try:
                    docs_all[key] = dres.find_documents(d)
                except dres.ResearchError as e:
                    st.error(f"The filings could not be read: {e}.")
        docs = docs_all.get(key)
        if not docs:
            return
        st.download_button("Download the file for your AI", dres.summary_file(d, docs),
                           file_name=f"{slug(d.company)}_default_for_ai.txt", mime="text/plain", key="sum_dl")
        st.markdown("**(2) The message to send with the file**")
        st.code(dres.SUMMARY_MESSAGE, language=None, wrap_lines=True)
        sum_ai = ai_picker("sum_ai")
        reply = st.text_area("(3) Paste the AI's response here", key=f"sum_reply_{key}", height=120,
                             placeholder='The response starts with {"summary": ...')
        if st.button("Check and save the summary", key="sum_check", type="primary"):
            result, problems = dres.check_summary(reply, docs, sum_ai) if reply.strip() else (
                None, ["The reply box is empty: paste the AI's whole response, starting with {."])
            if problems:
                st.error(md("The reply could not be used yet:\n\n" + "\n".join(f"- {x}" for x in problems[:8])))
                st.caption("Send this in the same conversation, then paste its new reply:")
                st.code(dres.fix_message(problems), language=None, wrap_lines=True)
            else:
                dres.save_summary(d, result)
                docs_all.pop(key, None)
                st.rerun()


CAT_TABLES = {"debt": ["fccr"], "liens": ["permissions liens"], "rp": ["permissions rp"],
              "bank_tests": ["covenant tests"]}


HANDBOOK_URL = "https://www.stblaw.com/docs/default-source/Publications/leveraged-finance-101---a-covenant-handbook"


def show_covenants(result, terms, choice) -> None:
    """Milestone 8: the scorecard, then one box per handbook category (what it is, what our documents say,
    compared with typical, what it means for us), with that category's yearly tables inside its box."""
    cats = K.build(terms, result)
    section("Covenants, by category", [],
            intro="Every covenant, sorted into the Simpson Thacher handbook's categories (Leveraged Finance 101) "
                  "and compared with its typical terms: a scorecard first, then one box per category with what our "
                  "documents say and what it means for us. 'p.' numbers are the handbook's pages.")
    EXPORT["sheet"], EXPORT["title"] = "Covenant terms", "Key findings"
    findings = K.key_findings(cats)
    with st.container(border=True, key="key_findings"):
        st.markdown("<div class='anchor' id='key-findings'></div><b>Key findings</b> (most important first; each "
                    "link opens the full detail below)", unsafe_allow_html=True)
        items = "".join(
            f"<li><span class='dot' style='{colour_css(col) if col else 'background:#ccc'}'></span>{gloss(esc(text))}"
            f" <a class='more' href='#cat-{cid}' target='_self'>{esc(next(c.name for c in cats if c.id == cid))} "
            "details →</a></li>" for text, cid, col in findings)
        st.markdown(f"<ul class='findings'>{items}</ul>", unsafe_allow_html=True)
        record(["Where"], [R(text, [C(next(c.name for c in cats if c.id == cid), col)]) for text, cid, col in findings],
               "Finding", slide=False)
        if not ss.get("review"):
            with st.expander("Other documents worth reading (covenants can sit in documents not uploaded)"):
                other_documents_box(terms, cats, heading=False)
        with st.expander("The covenant handbook (PDF)"):
            st.markdown(f"[Download *Leveraged Finance 101: A Covenant Handbook*]({HANDBOOK_URL}) (Simpson Thacher, "
                        "2022, free on the firm's website). The categories and the 'p.' page numbers here follow it.")
    # the two compact covenant slides (on by default; the detailed covenant slides stay available, unticked)
    EXPORT["title"] = "Covenants: key findings"
    srows, sbullets = K.summary_slide(cats, terms, result)
    record(["Verdict and main point"], [R(n, [C(pt, col)]) for n, col, pt in srows], "Category", slide_left=True)
    comment(sbullets)
    tcols, trows, tbullets = K.tests_slide(terms, result, cats)
    if trows:
        EXPORT["title"] = "Covenant tests and headroom"
        record(tcols, [R(n, [C(x, col) for x, col in cells]) for n, cells in trows], "Test")
        comment(tbullets)
    EXPORT["title"] = "Covenant scorecard"
    for group, members in K.scorecard(cats):
        table(["Verdict", "In short", "Terms checked"], [
            R(c.name, [C(c.verdict, c.color), C(c.summary), C(f"{len(c.checked)} of {len(c.items)}")],
              href=f"#cat-{c.id}")
            for c in members], first=group, col_cls=["left", "left wrap", ""], slide_drop=["Terms checked"])
    worst = [c for c in cats if c.verdict in (K.EXPOSED, K.LOOSER) or c.color == flags.RED]
    comment([f"{c.name}: {c.verdict.lower()}. {c.summary}" for c in worst][:5] or
            ["Every category read so far is standard or tighter than the handbook's typical terms."])
    st.caption("Green: standard or tighter than typical. Yellow: looser than typical (weaker for us). Red: a "
               "standard protection is missing, or a test breaks. Grey: not checked yet. No colour: for "
               "information (the handbook gives no typical term).")
    for c in cats:
        with st.container(border=True, key=f"cat_{c.id}"):
            st.markdown(f"<div class='anchor' id='cat-{c.id}'></div>", unsafe_allow_html=True)
            st.subheader(c.name, anchor=False)
            pages = f" · see handbook p.{c.pages}" if c.pages else " · beyond the handbook"
            st.markdown(f"<span class='chip' style='{colour_css(c.color)}'>{esc(c.verdict)}</span>"
                        f"<span style='opacity:.6;font-size:.85rem'>{esc(pages)}</span>", unsafe_allow_html=True)
            st.markdown(f"**What it is.** {esc(c.what)}")
            EXPORT["sheet"], EXPORT["title"] = "Covenant terms", f"Covenants: {c.name}"
            nums = any(i.numbers for i in c.items)
            cols = ["What our documents say", "Compared with typical"] + (["Our numbers"] if nums else []) + \
                   ["Page and quote"]
            rows = []
            for i in c.items:
                cells = [C(i.says), C(i.verdict, i.color, K.UNCHECKED_TIP if i.verdict == K.UNCHECKED else "",
                                      under=i.typical)]
                if nums:
                    cells.append(C(i.numbers, i.colour or ""))
                cells.append(C(i.where, under=i.quote))
                rows.append(R(i.name, cells))
            table(cols, rows, first="Term", col_cls=["left wrap"] * len(cols), slide=False)
            if c.meaning:
                st.markdown("**What it means for us**")
                bullets(c.meaning)
            if c.id in CAT_TABLES:
                show_scenario_tables(terms, choice, result, CAT_TABLES[c.id])
            st.markdown("<a class='more' href='#key-findings' target='_self'>↑ Back to the key findings</a>",
                        unsafe_allow_html=True)
            if c.id == "rp":
                note("Dividends and buybacks year by year, against free cash flow: see Free cash flow on the Cash flow, debt capacity "
                     "and liquidity tab.", small=True)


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


def stale_documents() -> list:
    """This company's indentures and credit agreements read before the covenant checklist was added."""
    r = ss.get("review")
    comp = next((c for c in companies_read if r and ai.same_company(c.name, r["company"])), None)
    if comp is None:
        return []
    return [d for d, run in zip(comp.docs, comp.runs)
            if d.doc_type in ("indenture", "revolver", "term_loan") and run.prompt_version < ai.PROMPT_VERSION
            and d.fingerprint not in ss.get("reread", ())]


def read_again(fingerprints: list) -> None:
    ss.setdefault("reread", set()).update(fingerprints)


def other_documents_box(terms_, cats=None, heading: bool = True) -> None:
    """Which other documents to read, so no covenant is missed; and a button to re-read old readings."""
    stale = stale_documents()
    if stale:
        st.warning(md(f"{len(stale)} document{'s were' if len(stale) != 1 else ' was'} read with an "
                      "older version of the reading steps, so some terms may be missing or show 'Not checked yet': "
                      + ", ".join(d.name for d in stale) + f". Read {'them' if len(stale) != 1 else 'it'} again (free, "
                      "through your AI chat) for the covenant checklist and every definition page; the current "
                      "reading is used until then."))
        st.button("Read these documents again", key="read_again", on_click=read_again,
                  args=([d.fingerprint for d in stale],))
    if heading:
        st.markdown("**Other documents worth reading**")
    st.caption("Covenants can sit in documents that were not uploaded. To be sure nothing is missed, also read:")
    st.markdown(md("\n".join(f"- {b}" for b in K.other_documents(terms_, cats))))


def review_box(top: bool = False) -> None:
    """The review items: on the Home tab (only for terms read from documents)."""
    if not ss.get("review"):
        return
    if not top:
        st.divider()
    with st.container(border=True, key="review_box"):
        st.header(f"Review ({len(review_open)})" if review_open else "Review")
        show_review(review_open, read_docs)
        t_ = globals().get("terms")
        if t_ is not None:
            r_ = globals().get("result")
            other_documents_box(t_, K.build(t_, r_) if r_ is not None else None)


# =================================================================== slides

DETAIL_HELP = ("Full detail: the tables and number cards as on the Results tab. Headings only: just the name "
               "of each line, with its main number (LTM where there is one).")


SLIDE_FORMATS = {"Format 1: the XPO deck": "1", "Format 2: the SM Energy deck": "2"}
SLIDE_CHOICES = ["Only the Credit Wizard slides", "The full presentation"]

SLIDE_STEPS = """**How to make the slides**

1. **Choose what to make**: only the Credit Wizard slides, or the full presentation (every slide of the format's
   deck, in its order, with the Credit Wizard slides put where they belong).
2. **Choose the format**: Format 1 is CREDIT's XPO deck, Format 2 its SM Energy deck. The slides are copies of that
   deck's own slides, so the fonts, colours, tables, boxes and spacing are the same (Format 1 uses the full width of
   the slide).
3. **Add the company's documents**: its 10-Ks and, if you have them, management's guidance (earnings call, investor
   presentation, 10-Q). They give the Revenue and Cost build slides (each 10-K is read once through your AI chat and
   saved; the same readings are used in the "Analyze and improve the model" function) and, for the full
   presentation, the pages your AI writes the slides from.
4. **Tick the Credit Wizard slides you want**: choose how much detail each one shows and whether it gets commentary.
5. **Full presentation only: have your AI write the slides.** Download the file the app makes, attach it in your
   AI chat with the message shown and paste the reply back; then send the next message for each part and paste
   each reply. The app checks every quote against its page and every number against the quotes and the Credit
   Wizard results; anything that does not check out is left empty and listed in "To verify". You can skip this
   step: the boxes then stay [to write].
   **Pre-make the whole deck** (a tick box under the format) fills the slides the presentation used to leave
   empty, with nothing to do: the income statement, balance sheet and financial snapshot from the company's
   10-Ks and latest 10-Q on SEC EDGAR, a peer comparison (the peers' own SEC numbers; change the tickers if a
   closer competitor is missing) and the industry charts from FRED. Your AI's file then has these numbers too.
6. **Press "Make the slides"**: a wheel shows while they are made, with about how long it takes. Then download
   them.
7. **Finish them in PowerPoint**: fill in the boxes marked [fill in] on the title slide and paste the company's logo
   where the dashed box says so. In the full presentation, the grey [to write] and [ ] boxes are what is left to
   write, the empty tables and charts are for numbers, and each dashed box says what picture to paste; the
   "To verify" slides at the end (and the list under the download button) say what is left to do and check."""


def slide_format(full: bool = False) -> tuple:
    """(format "1" or "2", None, label): CREDIT's two formats (the team's own decks only)."""
    options = list(SLIDE_FORMATS)
    if ss.get("slide_fmt") not in options:
        ss.slide_fmt = options[0]
    choice = st.radio("Slide format", options, key="slide_fmt", horizontal=True)
    fmt = SLIDE_FORMATS[choice]
    if fmt:
        deck_name = deck_fmt.FORMATS[fmt].name.split("(")[-1].rstrip(")")        # "the XPO deck"
        st.caption(f"Made from copies of {deck_name}'s own slides"
                   + (", spread to the full width of the slide." if deck_fmt.FORMATS[fmt].widen else "."))
        return fmt, None, choice
    return "1", None, choice


SLIDE_BUILD_HELP = ("The Revenue build and Cost build slides come from the 10-Ks (five years of segment numbers) and, "
                    "when read, management's guidance, the same way as the build tabs of the \"Analyze and improve "
                    "the model\" function. Changes made in those tabs during this visit are used.")


PREMAKE_HELP = ("Fills, from what the app can get by itself (no AI, nothing to pay): the income statement, balance "
                "sheet and financial snapshot (five years from the 10-Ks and the last twelve months from the latest "
                "10-Q, as tagged on SEC EDGAR), a peer comparison and the industry charts (FRED). They are added to "
                "the slide list in step 4 and to the file for your AI in step 5, so the writing can quote them.")


@st.cache_data(ttl=86400, show_spinner=False, max_entries=8)
def premake_company(cik: int, ticker: str) -> tuple:
    """(Build or None, message, suggested peers [(ticker, name, cik)]) for the company, from SEC EDGAR."""
    facts, msg = sec_facts.load(cik, fetch=True, keep=mbuild.KEEP_TAGS)
    if facts is None:
        return None, msg, []
    try:
        b = mbuild.gather(facts, ticker)
    except Exception as e:                                   # noqa: BLE001
        return None, f"Not enough tagged 10-K numbers on SEC EDGAR ({e}).", []
    c = mbuild._cols(b.years)[-1]
    rev = (b.hist["revenue"].get(c) or 0.0) * 1000.0
    revs = deck_premake.revenues(deck_premake.frame_year(b.years[-1]))
    peers = deck_premake.peer_candidates(cik, rev, sec_company_list(), revs, most=8,
                                         sic=deck_premake.sic_of(cik) or "")
    return b, "", peers


@st.cache_data(ttl=86400, show_spinner=False, max_entries=8)
def premake_peers(cik: int, ticker: str, chosen: tuple) -> tuple:
    b, _, _ = premake_company(cik, ticker)
    builds, problems = deck_premake.load_peers(b, list(chosen))
    return builds, problems


def premake_box(company: str, fmt: str) -> tuple:
    """The 'Pre-make the whole deck' box: ([slide sections], {chart slot: chart})."""
    on = st.checkbox("Pre-make the whole deck for me", key="slide_premake", help=PREMAKE_HELP,
                     disabled=fmt is None)
    if not on:
        st.caption("Tick to fill the income statement, balance sheet, financial snapshot, peer and industry slides "
                   "from SEC EDGAR and FRED.")
        return [], {}
    rows = sec_company_list()
    found = sec_facts.find(company, rows) if company and company != "Company" else []
    if not found:
        st.warning(md(f"'{company}' was not found on SEC EDGAR (only US-listed companies file there), so these "
                      "slides stay empty."))
        return [], {}
    ticker, name, cik = found[0]
    if len(found) > 1 and found[0][1].lower().rstrip(".") != company.lower().rstrip("."):
        ticker, name, cik = st.selectbox("Which company on SEC EDGAR?", found, key="slide_premake_co",
                                         format_func=lambda r: f"{r[1]} ({r[0]})")
    with st.spinner("Getting the 10-K and 10-Q numbers from SEC EDGAR: about 10 seconds..."):
        b, msg, suggested = premake_company(cik, ticker)
    if b is None:
        st.warning(md(msg))
        return [], {}
    secs = deck_premake.statement_sections(b)
    key = f"slide_peers_{cik}"
    if key not in ss:
        ss[key] = ", ".join(t for t, _, _ in suggested[:deck_premake.PEERS])
    typed = st.text_input("Peers (tickers, separated by commas)", key=key,
                          help="Suggested: listed companies with the closest SEC industry code and revenue. SEC's "
                               "codes are broad, so check them and type a closer competitor's ticker if one is "
                               "missing.")
    chosen, unknown = [], []
    for t in [x.strip().upper() for x in typed.split(",") if x.strip()][:8]:
        hit = next((r for r in rows if r[0].upper() == t), None)
        (chosen.append(hit) if hit and hit[2] != cik else unknown.append(t))
    if unknown:
        st.caption("Not found on SEC EDGAR: " + ", ".join(unknown))
    if chosen:
        with st.spinner(f"Getting {len(chosen)} peers' numbers from SEC EDGAR: about {3 * len(chosen)} seconds..."):
            builds, problems = premake_peers(cik, ticker, tuple(chosen))
        for x in problems:
            st.caption(x)
        peer = deck_premake.peer_section(b, builds)
        if peer:
            secs.append(peer)
    charts = deck_premake.industry_charts(deck_premake.industry_of(cik))
    texts, done = deck_premake.chart_texts(fmt, charts)
    made = [s.name for s in secs] + [f"Industry chart: {w}" for _, w in done]
    st.success(md(f"**Pre-made from {b.company}'s filings:** " + "; ".join(made) + ". They are in the slide list "
                  "below, ticked."))
    return secs, texts


def slide_build_sections() -> list:
    """The Revenue build and Cost build as slide sections, from the 10-Ks and guidance read so far ([] if none)."""
    sample_ok = bool(ss.get("use_samples"))
    with st.expander("3. Add the company's documents (10-Ks and guidance)",
                     expanded=False):
        st.caption(SLIDE_BUILD_HELP)
        c1, c2 = st.columns(2)
        tenks = c1.file_uploader("The company's 10-Ks (.pdf)", type=["pdf"], accept_multiple_files=True,
                                 key="slide_seg_upload", help="The latest 10-K and the one from two years earlier "
                                                              "give five years.")
        guides = c2.file_uploader("Management's guidance (.pdf, optional): earnings call, investor presentation, 10-Q",
                                  type=["pdf"], accept_multiple_files=True, key="slide_gd_upload")
        guides = (guides or []) + paste_box("slide_gd", c2)
        pulled = edgar_box("slide", st)
        tenks = tenks or pulled.get("tenks") or []
        guides = guides + (pulled.get("guides") or [])
        sample = gd_sample = False
        if sample_ok:
            sample = c1.checkbox("Use the XPO sample 10-Ks (2025 and 2023)", key="slide_seg_sample",
                                 disabled=bool(tenks))
            gd_sample = c2.checkbox("Use the XPO sample guidance (Q3 2026)", key="slide_gd_sample",
                                    disabled=bool(guides))
        if not tenks and not sample:
            return []
        readings, pending, _ = tenk_readings(tenks or [], sample)
        if pending:
            show_tenk_paste(pending)
        lists, g_pending, _ = guidance_readings(with_outlook(guides or [], tenks, gd_sample), gd_sample)
        if g_pending:
            show_guide_paste(g_pending)
        if not readings:
            return []
        h = segs.combine(readings)
        if not [x for x in h.segments if segs._key(x) not in ("total", "corporate")]:
            st.info("The 10-Ks give no segment numbers, so there are no build slides.")
            return []
        g = [x for x in guide_engine.combine([items for _, items in lists]) if x.checked]
        key = tuple(sorted((rd.document, len(rd.items)) for rd in readings)) + tuple(
            sorted((d.name, len(items)) for d, items in lists))
        rsimple, csimple = bool(ss.get("simple_rev")), bool(ss.get("simple_cost"))
        out = []
        for case in ("base", "downside"):
            a = segment_analysis(key, h, g, rsimple, case)
            r_ed = ss.get(f"rev_edits_{case}_{int(rsimple)}", {})
            sbuild.compute(a, r_ed)
            c = cost_analysis(key, h, g, rsimple, csimple, case)
            c_ed = ss.get(f"cost_edits_{case}_{int(rsimple)}{int(csimple)}", {})
            if c.segments:
                cbuild.compute(c, a, c_ed)
            if case == "base":                 # the two-half Segment Analysis (the standard credit approach)
                sa = deck_cw.segment_analysis(a, c if c.segments else None, r_ed)
                if sa:
                    out.append(sa)
            out += deck_cw.segment_sections(a, c if c.segments else None, r_ed, c_ed, case)
        st.caption(f"{len(out)} build slides added to the list below ({sum(s.default for s in out)} ticked: the "
                   "downside versions and the cost of each segment are there to tick).")
        return out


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
    """The optional instructions box. Returns the plan from the AI's pasted reply, or None (use the ticks)."""
    with st.expander("Tell the app what you want in the slides (optional)", expanded=False):
        wish = st.text_area("What should the slides show or focus on?", key="slide_wish", help=WISH_HELP,
                            placeholder="e.g. Only covenants, liquidity and recovery. Put recovery first. "
                                        "Focus the commentary on refinancing risk.")
        if not (wish or "").strip():
            st.caption(WISH_HELP)
            return None
        st.markdown("**Step 1.** Copy this (the copy button is at its top right) and paste it into your AI of "
                    "choice (Claude preferred).")
        st.code(wishes.build_prompt(wish, secs, company, bond), language=None, wrap_lines=True, height=160)
        reply = st.text_area("**Step 2.** Paste the AI's response here", key="slide_wish_reply", height=120)
        if not (reply or "").strip():
            st.info("Until a reply is pasted, the ticks above are used.")
            return None
        plan = wishes.read_reply(reply, secs)
        if plan is None:
            st.error("The reply could not be read. Paste the AI's whole reply (it should be one block starting "
                     "with { and ending with }).")
            return None
        if not wishes.same_request(wish, plan.request_echo):
            st.warning("This reply was for a different request. Copy the prompt again (step 1), paste it into "
                       "your AI and paste the new reply.")
            return None
        st.markdown("**What the app will make, in this order:**")
        bullets(plan.understood or ["Nothing"])
        if plan.problems:
            st.markdown("**Left out or not possible:**")
            bullets(plan.problems)
        return plan if plan.requests else None


def findings_box(secs: list, facts: dict, company: str, bond: str) -> None:
    """Every finding in one file for the user's AI chat, with a first message: to work on the deck or the story
    with Claude (both kinds of slides; the full presentation's step 5 also writes the boxes)."""
    with st.container(border=True):
        st.markdown("**Send the findings to Claude**")
        st.caption("Every table and note in Credit Wizard, your call and your credit story, in one small text file. "
                   "Attach it in Claude (or your AI of choice) with the message below to brainstorm the deck, test "
                   "the call or draft talking points. A link can't do this: Claude can't open the app, and your "
                   "results are only in your session.")
        lb = edgar_state("slide").get("lookback")
        text = findings_file.findings_file(company, bond, secs, facts, call=deck_call(),
                                           story=story_for_deck(),
                                           events=lookback.for_the_writer(lb) if lb else "")
        ss["findings_text"] = text
        c1, c2 = st.columns([1, 2])
        c1.download_button("Download the findings (.txt)", data=text.encode("utf-8"), key="findings_dl",
                           file_name=f"{slug(company)}_credit_wizard_findings.txt", mime="text/plain")
        c2.caption(f"{len(text.splitlines()):,} lines, about {len(text) // 4:,} tokens: fits easily in one chat.")
        st.markdown("Then paste this as your first message (the copy button is at its top right):")
        st.code(findings_file.first_message(company, bond), language=None, wrap_lines=True)


NO_CALL = "Not made yet"
CALL_HELP = ("Your AI argues all three sides whatever the call. With a call, its case comes first and only its case "
             "(and what would change it) goes in the slides' speaker notes and the recommendation box. The AI never "
             "makes the call itself.")


CALL_KEYS = ("deck_call", "slide_call")


def call_radio(key: str, label: str = "The team's call", where=None) -> str:
    """The team's call, picked here or on the other tab: both pickers show the same call (whichever was changed
    last). Returns "" when none is made yet."""
    where = where or st
    team = ss.get("team_call", NO_CALL)
    if key in ss and ss[key] != ss.get(f"{key}_seen", ss[key]):
        team = ss["team_call"] = ss[key]               # changed here since the last run
        ss[f"{key}_seen"] = team
        if any(k in ss and ss[k] != team for k in CALL_KEYS if k != key):
            st.rerun()                                  # the other picker was drawn already: draw it again
    elif ss.get(key) != team:
        ss[key] = team                                  # changed on the other tab
    c = where.radio(label, (NO_CALL,) + deck_writer.CALLS, horizontal=True, key=key, help=CALL_HELP)
    ss["team_call"] = ss[f"{key}_seen"] = c
    return "" if c == NO_CALL else c


def deck_call() -> str:
    """The team's call (Slides tab or Credit story tab), or "" when none is made yet."""
    c = ss.get("team_call") or NO_CALL
    return "" if c == NO_CALL else c


def deck_lead() -> str:
    """The storyline picked for the deck, or "" (all of them, as the story tells it)."""
    return ss.get("deck_lead") or ""


def story_for_deck() -> str:
    """The credit story for the AI files, led by the storyline picked for the call ("" when none is written)."""
    told = ss.get("credit_story_obj")
    return cstory.writer_text(told, deck_call(), deck_lead()) if told else ""


ALL_LINES = "All of them, as the story tells it"


def call_and_storyline_box() -> None:
    """Pick the call and the storyline each time a deck is made (the Credit story tab shares the call)."""
    with st.container(border=True):
        st.markdown("**Your call and storyline for this deck**")
        call = call_radio("slide_call", "Recommendation")
        told = ss.get("credit_story_obj")
        lines = cstory.storylines(told, call) if told and call else []
        if lines:
            lead = st.radio("The storyline the deck leads with", [ALL_LINES] + lines, key=f"deck_lead_{call}",
                            help="The stories your AI wrote for this call in the Credit story tab. The one picked "
                                 "opens the executive summary and the investment thesis; the others support it.")
            ss["deck_lead"] = "" if lead == ALL_LINES else lead
        else:
            ss["deck_lead"] = ""
            st.caption("Pick a call to choose its storyline." if told else
                       "Write the credit story in the Credit story tab to choose a storyline: its BUY, HOLD and SELL "
                       "cases give the storylines. Until then the slides follow the results.")
        if call:
            st.caption(md(f"The recommendation box reads **{call.upper()}**, and the speaker notes argue its case."))


def slide_documents() -> list:
    """The company's documents added in step 3 (uploads, or the XPO samples), as read by the app."""
    docs = []
    pulled = edgar_state("slide")
    for key, sample_key, samples in (("slide_seg_upload", "slide_seg_sample", sample_tenks),
                                     ("slide_gd_upload", "slide_gd_sample", sample_guidance)):
        sec = pulled.get("tenks" if key == "slide_seg_upload" else "guides") or []
        ups = (ss.get(key) or sec or saved("tenks" if key == "slide_seg_upload" else "guidance")) + (
            (ss.get("slide_gd_pasted") or []) + (sec if ss.get(key) else []) if key == "slide_gd_upload" else [])
        if ups:
            docs += [read_any(u) for u in ups]
        elif ss.get(sample_key) and ss.get("use_samples"):
            docs += [d for d, _ in samples()]
    return docs + list(pulled.get("eightks") or [])


@st.cache_data(show_spinner=False, max_entries=4)
def deck_slots(fmt: str, key: tuple, _requests: list, standard: bool = False, fair: bool = False) -> list:
    """The boxes of the full presentation (key: the format and the Credit Wizard slides placed in it)."""
    return deck_full.build(fmt, _requests, {}, "Company", "", "", {"fair_value": "x"} if fair else {},
                           standard=standard).slots


@st.cache_data(show_spinner=False, max_entries=40)
def check_deck_reply(reply: str, key: tuple, _slots: list, _docs: list, _allowed: tuple):
    try:
        return deck_writer.read_part(reply, _slots, _docs, _allowed)
    except deck_writer.ReplyError as e:
        return e


WRITE_HELP = ("Your AI writes every [to write] box of the presentation as a credit analyst, from the company's "
              "documents (the useful pages of the 10-K and of the guidance, with the liquidity section and the debt "
              "note) and the Credit Wizard results, with a page and a quote for each fact and every sum shown. The file is long and the AI answers in parts so each reply fits: allow a few minutes a "
              "part. Use one chat for all the parts.")


def deck_reply_file(fmt: str, sig: tuple, docs: list) -> Path:
    """Where the AI's replies for this deck are kept: named after the documents' fingerprints, so they are saved
    with a saved company and come back with its documents."""
    fps = sorted(d.fingerprint for d in docs)
    crc = zlib.crc32(repr((fmt, sig, fps)).encode())
    return SEG_CACHE / ("deck_" + "_".join(f[:16] for f in fps[:6]) + f"_{crc:08x}.json")


def deck_replies(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def keep_deck_reply(path: Path, part: int, reply: str) -> None:
    got = deck_replies(path)
    if got.get(str(part)) == reply:
        return
    got[str(part)] = reply
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, indent=1), encoding="utf-8")
    except OSError:
        pass                                 # keeping it is a nicety: the reply still works now


def deck_writing_box(fmt: str, reqs: list, company: str, bond: str, secs: list, facts: dict) -> tuple:
    """Step 5 of the full presentation: the file for the AI and the replies, part by part. Returns (texts, extra)
    for deck_full.build from the replies checked so far."""
    st.markdown("**5. Have your AI write the slides** (optional)")
    docs = slide_documents()
    if not docs:
        st.info("Add the company's 10-K (and guidance, if you have it) in step 3 first: the AI writes the slides from "
                "them. Without it the boxes stay [to write].")
        sec_pull_here("deckw", "the 10-Ks, latest 10-Q and earnings release the AI writes the slides from.")
        return {}, {}, "", {}
    coverage_box(docs)
    st.caption(WRITE_HELP)
    call = deck_call()
    told = ss.get("credit_story_obj")
    lead = deck_lead()
    st.markdown(md(f"**The team's call:** {call or 'not made yet'}. "
                   + ((f"The slides lead with the storyline '{lead}'." if lead else
                       "The slides follow the credit story from the Credit story tab.") if told else
                      "Write the credit story in the Credit story tab first: the slides then follow it.")
                   + " Change the call and storyline above step 5."), unsafe_allow_html=True)
    sig_story = (call, lead)
    sig = (fmt, tuple(r.section.title for r in reqs), sig_story)
    with st.spinner("Listing the boxes to write: about 5 seconds..."):
        slots = deck_slots(fmt, sig[:2], reqs, bool(ss.get("slide_standard")), bool(facts.get("fair_value")))
    ps = deck_writer.parts(slots)
    lb = edgar_state("slide").get("lookback")
    file_text = deck_writer.writing_file(fmt, slots, company, bond, docs, secs, facts, call=call,
                                         headlines=tuple(r.section.title for r in reqs),
                                         events=lookback.for_the_writer(lb) if lb else "",
                                         story=story_for_deck())
    allowed = deck_writer.allowed_numbers(secs, facts)
    n_boxes = len(deck_writer.ai_slots(slots))
    used = ", ".join(d.name for d in deck_writer.pick_documents(docs))
    st.markdown(md(f"**Step 1.** Download this file ({n_boxes} boxes on {sum(len(x) for x in ps)} slides, in "
                   f"{len(ps)} parts; pages from {used})."))
    st.download_button("Download the file for your AI (.txt)", data=file_text.encode("utf-8"),
                       file_name=f"{slug(company)}_slides_for_your_AI_format{fmt}.txt", mime="text/plain",
                       key="deck_write_file")
    st.markdown("**Step 2.** Attach it in your AI of choice (Claude preferred) with this message (the copy button "
                "is at its top right):")
    st.code(deck_writer.first_message(len(ps)), language=None, wrap_lines=True)
    kept_at = deck_reply_file(fmt, sig[:2], docs)
    kept = deck_replies(kept_at)
    if kept:
        st.caption(md(f"✓ {len(kept)} of {len(ps)} parts already written by your AI for these documents are filled "
                      "in below: only the rest need the AI."))
    out, filled, left = [], 0, 0
    for i in range(1, len(ps) + 1):
        rkey = f"deck_reply_{fmt}_{zlib.crc32(repr(sig[:2]).encode())}_{i}"
        if rkey not in ss and kept.get(str(i)):
            ss[rkey] = kept[str(i)]
        reply = st.text_area(f"**Step {i + 2}.** Paste the AI's reply to part {i} of {len(ps)} here",
                             key=rkey, height=100)
        if not (reply or "").strip():
            break
        w = check_deck_reply(reply, sig + (i,), slots, docs, allowed)
        if isinstance(w, deck_writer.ReplyError):
            st.error(md("This reply could not be used: " + "; ".join(w.problems)))
            st.markdown("Send this to the AI, then paste its new reply in the box above:")
            st.code(w.message, language=None, wrap_lines=True)
            break
        if w.part and w.part != i:
            st.warning(f"This is the AI's reply to part {w.part}, not part {i}. Paste it in the right box, or ask "
                       f"the AI for part {i}.")
            break
        out.append(w)
        keep_deck_reply(kept_at, i, reply)
        filled += w.filled
        left += len(w.left_out)
        msg = f"Part {i}: {w.filled} box{'es' if w.filled != 1 else ''} filled"
        if w.left_out:
            msg += f", {len(w.left_out)} left empty (they are on the To verify list with the reason)"
        if w.left_out:
            st.warning(md(msg + "."))
        else:
            st.success(md(msg + "."))
        for x in w.problems:
            st.caption(x)
        if i < len(ps):
            st.markdown(f"Send this for part {i + 1}:")
            st.code(deck_writer.next_message(i + 1, len(ps)), language=None, wrap_lines=True)
    if out:
        st.caption(f"So far: {filled} boxes written and checked, {left} left empty, from {len(out)} of {len(ps)} "
                   "parts. Press the button below whenever you like; parts not pasted stay [to write].")
    texts, extra = deck_writer.combine(out)
    if told:                                 # the Credit story tab's story (with the team's edits) goes in the notes
        ds = cstory.deck_story(told)
        notes = deck_writer.story_notes(ds.driver, ds.cases, ds.would_change, call)
    else:
        notes = story_box(deck_writer.story_of(out), call)
    return texts, extra, notes, deck_writer.sources_of(out)


def coverage_box(docs: list) -> None:
    """What the documents cover, before anything is built: each part a credit pitch needs, found or missing."""
    rows = deck_writer.coverage(docs, lookback_done=bool(edgar_state("slide").get("lookback")))
    missing = [r for r in rows if not r[1]]
    with st.container(border=True):
        st.markdown(f"**What the documents cover** ({len(rows) - len(missing)} of {len(rows)} found)")
        st.markdown("\n".join(f"- {'✓' if ok else '✗'} **{what}:** {md(where)}" for what, ok, where in rows))
        if missing:
            st.warning(md("Missing: " + ", ".join(r[0] for r in missing) + ". The AI cannot write boxes that need "
                          "them from a source, so those stay [to write]. Add the documents in step 3 (or pull them "
                          "from SEC EDGAR) before building."))


def story_lines(text: str) -> list:
    """The bullets typed in a story box: one per line, with any leading dash or dot taken off."""
    return [x for x in (" ".join(ln.split()).lstrip("-•* ").strip() for ln in (text or "").splitlines()) if x]


# ------------------------------------------------------------------------------------------------ the credit story
STORY_INTRO = """**The credit story**: what drives this bond, the case for **BUY**, **HOLD** and **SELL** (each with
several lines of argument, its drawbacks and what would change it), the biggest risks and the recent events. Your own
AI chat writes it from the Credit Wizard results and the company's documents; the app checks every bullet's page,
quote and numbers. The slides then follow it."""
STORY_CSS = """<style>
.cs-driver{font-size:1.08rem;font-weight:600;color:#4A0F22;border-left:5px solid #C8A13A;padding:.35rem .8rem;
 background:#FBF6EC;margin:.2rem 0 .6rem}
.cs-card{border:1px solid #E2D9CC;border-radius:8px;padding:.7rem .9rem .5rem;margin:.5rem 0;background:#FFFFFF}
.cs-title{font-weight:700;color:#861F41;font-size:1.02rem}
.cs-sum{color:#5B5048;font-style:italic;margin:.1rem 0 .35rem}
.cs-card ul,.cs-box ul{margin:.1rem 0 .2rem 1.1rem;padding:0}
.cs-card li,.cs-box li{margin:.18rem 0}
.cs-tag{display:inline-block;font-size:.72rem;font-weight:600;border-radius:9px;padding:0 .45rem;margin-right:.35rem;
 vertical-align:1px;white-space:nowrap}
.cs-numbers{background:#E6EEF8;color:#1F4E79}.cs-business{background:#E7F3E8;color:#1E5B2A}
.cs-industry{background:#EEE7F6;color:#4B2C7A}.cs-events{background:#FFF1D6;color:#7A4B00}
.cs-people{background:#FBE3EA;color:#861F41}.cs-bond{background:#E5F2F2;color:#0F5555}.cs-other{background:#EEE;color:#444}
.cs-src{color:#9A8F85;cursor:help;font-size:.8rem}
.cs-check{color:#B54708;font-weight:600;cursor:help;font-size:.8rem}
.cs-box{border-radius:8px;padding:.55rem .8rem;margin:.4rem 0}
.cs-down{background:#FDF0EE;border:1px solid #F1C9C2}.cs-change{background:#FFF8E5;border:1px solid #F0DDA8}
.cs-box b.h{display:block;margin-bottom:.15rem}
.cs-risk{width:100%;border-collapse:collapse;font-size:.92rem}
.cs-risk th{background:#861F41;color:#fff;text-align:left;padding:.35rem .5rem}
.cs-risk td{border-bottom:1px solid #E7DED3;padding:.4rem .5rem;vertical-align:top}
.cs-pill{border-radius:9px;padding:0 .5rem;font-weight:700;font-size:.78rem}
.cs-High{background:#FBE3E0;color:#A12A1A}.cs-Medium{background:#FFF1D6;color:#7A4B00}.cs-Low{background:#E7F3E8;color:#1E5B2A}
.cs-ev{display:grid;grid-template-columns:6.5rem 1fr;gap:.2rem .8rem;margin:.25rem 0}
.cs-when{font-weight:700;color:#861F41}
</style>"""


def _bold(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(text))


def _point_html(p, tag: bool = True) -> str:
    """One bullet: its topic tag, the words, a hover with its sources and a 'check' mark if it did not check out."""
    t = ""
    if tag and p.topic:
        t = f"<span class='cs-tag cs-{cstory.TOPICS.get(p.topic, 'other')}'>{esc(p.topic)}</span>"
    src = "; ".join(f"{d}" + (f", p.{pg}" if pg else "") + (f": \u201c{q[:160]}\u201d" if q else "")
                    for d, pg, q in p.sources)
    after = f" <span class='cs-src' title='{esc(src)}'>\u24d8</span>" if src else ""
    if p.problem:
        after += f" <span class='cs-check' title='{esc(p.problem)}'>\u26a0 check</span>"
    return f"<li>{t}{_bold(p.text)}{after}</li>"


def _case_html(case) -> str:
    out = []
    for s in case.stories:
        out.append(f"<div class='cs-card'><div class='cs-title'>{_bold(s.title)}</div>"
                   + (f"<div class='cs-sum'>{_bold(s.summary)}</div>" if s.summary else "")
                   + "<ul>" + "".join(_point_html(p) for p in s.points) + "</ul></div>")
    return "".join(out)


def _list_box(title: str, points: list, cls: str) -> str:
    if not points:
        return ""
    return (f"<div class='cs-box {cls}'><b class='h'>{esc(title)}</b><ul>"
            + "".join(_point_html(p, tag=False) for p in points) + "</ul></div>")


def show_credit_story(story, call: str) -> None:
    """The story, laid out to read at a glance."""
    st.markdown(STORY_CSS, unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("#### The investment story")
        if story.driver:
            st.markdown(f"<div class='cs-driver'>{_bold(story.driver.text)}</div>", unsafe_allow_html=True)
        if story.summary:
            st.markdown("<ul>" + "".join(_point_html(p, tag=False) for p in story.summary) + "</ul>",
                        unsafe_allow_html=True)
        if story.key_numbers:
            for k, col in zip(story.key_numbers, st.columns(len(story.key_numbers))):
                col.metric(k.label, k.value, help=(k.note or None) if not k.problem else f"Check: {k.problem}")
                if k.note:
                    col.caption(k.note)
    order = ([call] if call in cstory.CALLS and call in story.cases else []) + \
        [c for c in cstory.CALLS if c in story.cases and c != call]
    if order:
        with st.container(border=True):
            st.markdown("#### BUY, HOLD or SELL: the case for each")
            st.caption("Each side argued as its best advocate would. Hover \u24d8 for a bullet's source; "
                       "\u26a0 check marks a bullet whose figures did not match its quote.")
            for c, tab in zip(order, st.tabs([c.upper() + (" (the team's call)" if c == call else "")
                                              for c in order])):
                case = story.cases[c]
                with tab:
                    st.markdown(_case_html(case), unsafe_allow_html=True)
                    left, right = st.columns(2)
                    left.markdown(_list_box(f"Drawbacks of {c.upper()}", case.drawbacks, "cs-down"),
                                  unsafe_allow_html=True)
                    right.markdown(_list_box("What would make us change it", case.would_change, "cs-change"),
                                   unsafe_allow_html=True)
    if story.risks:
        with st.container(border=True):
            st.markdown("#### The biggest risks")
            rows = "".join(
                f"<tr><td><b>{esc(r.risk)}</b></td><td>{_bold(r.impact.text)}"
                + (f" <span class='cs-check' title='{esc(r.impact.problem)}'>\u26a0 check</span>"
                   if r.impact.problem else "")
                + f"</td><td>" + (f"<span class='cs-pill cs-{r.likelihood}'>{esc(r.likelihood)}</span> "
                                  if r.likelihood else "")
                + f"{esc(r.why_likely)}</td><td>{_bold(r.mitigants)}</td></tr>" for r in story.risks)
            st.markdown("<table class='cs-risk'><tr><th>Risk</th><th>What it does to the credit</th>"
                        f"<th>How likely</th><th>What offsets it</th></tr>{rows}</table>", unsafe_allow_html=True)
    if story.events:
        with st.container(border=True):
            st.markdown("#### Recent events")
            st.markdown("".join(
                f"<div class='cs-ev'><div class='cs-when'>{esc(e.when)}</div><div>{_bold(e.event.text)}"
                + (f"<br><span style='color:#5B5048'>For bondholders: {_bold(e.meaning)}</span>" if e.meaning else "")
                + (f" <span class='cs-check' title='{esc(e.event.problem)}'>\u26a0 check</span>"
                   if e.event.problem else "") + "</div></div>" for e in story.events), unsafe_allow_html=True)
    probs = story.problems()
    if probs:
        with st.expander(f"To check before using it ({len(probs)})"):
            st.markdown("\n".join(f"- **{md(w)}:** {md(t[:140])} ({md(why)})" for w, t, why in probs))


# --- the Edit switch: each part as plain lines, read back into the story

def _case_text(case) -> str:
    lines = []
    for s in case.stories:
        lines.append(f"## {s.title}" + (f" | {s.summary}" if s.summary else ""))
        lines += [f"- [{p.topic}] {p.text}" if p.topic else f"- {p.text}" for p in s.points]
    lines.append("Drawbacks:")
    lines += [f"- {p.text}" for p in case.drawbacks]
    lines.append("What would make us change it:")
    lines += [f"- {p.text}" for p in case.would_change]
    return "\n".join(lines)


def _keep(text: str, old: dict, topic: str = ""):
    """A bullet as edited: its sources and check stay when the words are unchanged."""
    p = old.get(text)
    return p if p is not None else cstory.Point(text, topic)


def _case_from_text(text: str, before):
    old = {p.text: p for s in before.stories for p in s.points} if before else {}
    old.update({p.text: p for p in (before.drawbacks + before.would_change)} if before else {})
    case, where = cstory.Case(), "story"
    for raw in (text or "").splitlines():
        ln = raw.strip()
        if not ln:
            continue
        if ln.startswith("##"):
            title, _, summ = ln.lstrip("#").strip().partition(" | ")
            case.stories.append(cstory.Story(title.strip(), summ.strip()))
            where = "story"
        elif ln.lower().startswith("drawbacks"):
            where = "drawbacks"
        elif ln.lower().startswith("what would"):
            where = "change"
        else:
            body = ln.lstrip("-•* ").strip()
            m = re.match(r"\[([^\]]+)\]\s*(.*)", body)
            topic, body = (cstory._topic(m.group(1)), m.group(2).strip()) if m else ("", body)
            if not body:
                continue
            p = _keep(body, old, topic)
            if m and p.topic != topic:
                p = cstory.Point(p.text, topic, p.sources, p.problem)
            if where == "drawbacks":
                case.drawbacks.append(p)
            elif where == "change":
                case.would_change.append(p)
            else:
                if not case.stories:
                    case.stories.append(cstory.Story("The case"))
                case.stories[-1].points.append(p)
    return case


def edit_credit_story(story, tag: int):
    """The Edit switch: the driver, the story bullets and each case as text; returns the story as edited."""
    import copy
    out = copy.deepcopy(story)
    st.caption("One line per bullet. In each case: \"## Headline | one-line summary\" starts a story, \"- [Topic] "
               "text\" is a bullet, then the lines under \"Drawbacks:\" and \"What would make us change it:\". "
               "Bullets you change lose their source mark until you check them.")
    drv = st.text_area("What drives this credit", value=story.driver.text if story.driver else "",
                       key=f"cs_ed_driver_{tag}", height=70)
    if drv.strip() != (story.driver.text if story.driver else ""):
        out.driver = cstory.Point(" ".join(drv.split())) if drv.strip() else None
    summ = story_lines(st.text_area("The story", value="\n".join(f"- {p.text}" for p in story.summary),
                                    key=f"cs_ed_summary_{tag}", height=120))
    old = {p.text: p for p in story.summary}
    out.summary = [_keep(t, old) for t in summ]
    for c in cstory.CALLS:
        before = story.cases.get(c) or cstory.Case()
        t = st.text_area(f"The case for {c.upper()}", value=_case_text(before), key=f"cs_ed_{c}_{tag}", height=320)
        case = _case_from_text(t, before)
        if case:
            out.cases[c] = case
        else:
            out.cases.pop(c, None)
    return out


def story_reply_file(docs: list) -> Path:
    fps = sorted(d.fingerprint for d in docs)
    crc = zlib.crc32(repr(("story", cstory.PROMPT_VERSION, fps)).encode())
    return SEG_CACHE / ("story_" + "_".join(f[:16] for f in fps[:6]) + f"_{crc:08x}.json")


@st.cache_data(show_spinner=False, max_entries=20)
def check_story_reply(reply: str, key: tuple, _docs: list, _allowed: tuple):
    try:
        return cstory.read_part(reply, _docs, _allowed)
    except cstory.ReplyError as e:
        return e


def story_documents(read_docs: list) -> list:
    """The documents for the story: the sidebar's and those added for the slides (10-Ks, guidance, SEC pulls)."""
    try:
        extra = slide_documents()
    except Exception:                         # noqa: BLE001  (the slides' boxes not filled yet)
        extra = []
    return cstory.story_documents(list(read_docs or []) + extra)


def show_story_tab(company: str, bond: str, terms: dict, cap: dict, read_docs: list) -> None:
    st.subheader("Credit story")
    st.markdown(md(STORY_INTRO))
    call = call_radio("deck_call")
    docs = story_documents(read_docs)
    secs = deck.sections(list(EXPORT["tables"]), dict(EXPORT["notes"]), dict(EXPORT["charts"]))
    facts = deck_facts(terms or {}, cap or {}, ss.get("our_ytw"))
    allowed = deck_writer.allowed_numbers(secs, facts)
    kept_at = story_reply_file(docs) if docs else None
    kept = deck_replies(kept_at) if kept_at else {}
    parts, errors = [], []
    for i in range(1, cstory.N_PARTS + 1):
        rkey = f"story_reply_{i}"
        if not (ss.get(rkey) or "").strip() and kept.get(str(i)):   # also after the hidden box dropped it
            ss[rkey] = kept[str(i)]
    got_any = any((ss.get(f"story_reply_{i}") or "").strip() for i in range(1, cstory.N_PARTS + 1))
    ckey = zlib.crc32(repr(sorted(allowed[0])[:50]).encode())
    done = []                                # every part in and read: the steps are hidden, the story shown
    for i in range(1, cstory.N_PARTS + 1):
        r = (ss.get(f"story_reply_{i}") or "").strip()
        got = check_story_reply(r, (i, ckey), docs, allowed) if r and docs else None
        if got is None or isinstance(got, cstory.ReplyError):
            done = []
            break
        done.append(got)
    if done and kept_at:                      # kept before the box is hidden, so they come back on every visit
        for i in range(1, cstory.N_PARTS + 1):
            keep_deck_reply(kept_at, i, ss[f"story_reply_{i}"])
    if done and not ss.get("story_redo"):
        story = cstory.combine(done)
        tag = zlib.crc32(repr([p.text for _, p in story.points()]).encode())
        if st.toggle("Edit the wording", key="cs_edit", help="Change any headline or bullet. What you edit is what "
                                                              "the slides use."):
            story = edit_credit_story(story, tag)
        ss["credit_story_obj"] = story
        show_credit_story(story, call)
        if st.button("Redo the story with your AI", key="story_redo_btn",
                     help="Shows the steps again, to paste new replies (after a new 10-Q, for example)."):
            ss["story_redo"] = True
            st.rerun()
        return
    if done and st.button("Done: hide the steps", key="story_hide_btn"):
        ss["story_redo"] = False
        st.rerun()
    with st.expander("Write the story with your AI", expanded=True):
        if not docs:
            st.info("Add the company's 10-K, 10-Qs and earnings call or presentation first: in the sidebar, or in "
                    "step 3 of the Slides and downloads tab. The AI writes the story from them and from the results.")
            sec_pull_here("story", "the 10-Ks, latest 10-Q and earnings release the story is written from.")
        else:
            st.markdown(md("**Step 1.** Download this file (the Credit Wizard results and the useful pages of: "
                           + ", ".join(d.name for d in docs) + ")."))
            text = cstory.story_file(company, bond, docs, secs, facts)
            st.download_button("Download the file for your AI (.txt)", data=text.encode("utf-8"),
                               file_name=f"{slug(company)}_credit_story_for_your_AI.txt", mime="text/plain",
                               key="story_file")
            st.markdown("**Step 2.** Attach it in your AI of choice (Claude preferred) with this message (the copy "
                        "button is at its top right). Allow a few minutes for each part.")
            st.code(cstory.first_message(), language=None, wrap_lines=True)
        for i in range(1, cstory.N_PARTS + 1):
            what = "the story, events, risks and BUY" if i == 1 else "HOLD and SELL"
            reply = st.text_area(f"**Step {i + 2}.** Paste the AI's reply to part {i} ({what}) here",
                                 key=f"story_reply_{i}", height=100, disabled=not docs)
            if not (reply or "").strip():
                break
            got = check_story_reply(reply, (i, ckey), docs, allowed)
            if isinstance(got, cstory.ReplyError):
                st.error(md("This reply could not be used: " + "; ".join(got.problems)))
                st.markdown("Send this to the AI, then paste its new reply in the box above:")
                st.code(got.message, language=None, wrap_lines=True)
                errors.append(i)
                break
            parts.append(got)
            if kept_at:
                keep_deck_reply(kept_at, i, reply)
            n = len(got.points())
            bad = len(got.problems())
            (st.warning if bad else st.success)(md(f"Part {i}: {n} bullets read" + (f", {bad} to check (marked "
                                                                                     "\u26a0 below)" if bad else
                                                                                     ", all checked") + "."))
            if i < cstory.N_PARTS:
                st.markdown(f"Send this for part {i + 1}:")
                st.code(cstory.next_message(i + 1), language=None, wrap_lines=True)
    story = cstory.combine(parts) if parts else None
    if not story:
        ss.pop("credit_story_obj", None)
        if not got_any:
            st.info("No story yet: follow the steps above. Until then the slides ask the AI for a short storyline of "
                    "their own.")
        return
    tag = zlib.crc32(repr([p.text for _, p in story.points()]).encode())
    if st.toggle("Edit the wording", key="cs_edit", help="Change any headline or bullet. What you edit is what the "
                                                          "slides use."):
        story = edit_credit_story(story, tag)
    ss["credit_story_obj"] = story
    show_credit_story(story, call)


def story_box(story, call: str) -> str:
    """The bond's story (from part 1 of the AI's replies): what drives the credit and the main arguments for Buy, Hold
    and Sell, as bullets the team can edit. Returns the text for the speaker notes of the executive summary and the
    key event slides (with a call, only that side's case)."""
    if not story:
        return ""
    tag = zlib.crc32(repr((story.driver, story.cases, story.would_change, story.paragraph)).encode())
    with st.container(border=True):
        if story.paragraph and not (story.driver or story.cases):       # a part 1 written before the bullets
            st.markdown("**The story**: what really drives this credit, in one paragraph (this reply was written "
                        "before the bullets for Buy, Hold and Sell: paste part 1 again from a new file to get them). "
                        "Edit it here; it goes in the speaker notes of the executive summary and the key event slides.")
            if story.problems:
                st.warning(md("Check its figures before using it: " + "; ".join(story.problems) + "."))
            return st.text_area("The story", value=story.paragraph, key=f"deck_story_{tag}", height=180,
                                label_visibility="collapsed").strip()
        st.markdown("**The story**: the main arguments for each position, written by your AI from the documents. "
                    "Edit any bullet (one per line). "
                    + (f"Only the case for {call} and what would change it go in the speaker notes"
                       if call else "All three cases go in the speaker notes")
                    + " of the executive summary and the key event slides.")
        if story.problems:
            st.warning(md("Check these before using them (their figures are not in the quotes given or the Credit "
                          "Wizard results):\n\n" + "\n".join(f"- {x}" for x in story.problems)))
        driver = st.text_input("What drives this credit", value=story.driver, key=f"deck_story_driver_{tag}")
        order = ([call] if call in deck_writer.CALLS else []) + [c for c in deck_writer.CALLS if c != call]
        cases = {}
        for c, col in zip(order, st.columns(len(order))):
            got = story.cases.get(c, [])
            cases[c] = story_lines(col.text_area(
                f"The case for {c}" + (" (the team's call)" if c == call else ""),
                value="\n".join(f"- {b}" for b in got), key=f"deck_story_{c.lower()}_{tag}", height=260,
                placeholder="The AI gave no bullets for this side."))
        change = story_lines(st.text_area("What would change the call",
                                          value="\n".join(f"- {b}" for b in story.would_change),
                                          key=f"deck_story_change_{tag}", height=90))
    return deck_writer.story_notes(driver.strip(), cases, change, call)


def deck_facts(terms: dict, cap: dict, ytw: float | None) -> dict:
    """The bond's terms for the full presentation's key terms table, from the documents read. Missing ones are left
    out (the slide shows [fill in])."""
    bond = terms.get("our_bond") or {}
    scale = 1000.0 if "million" in str(terms.get("units") or cap.get("units") or "").lower() else 1.0
    out = {"issuer": terms.get("company") or ""}
    if bond.get("secured") is not None:
        out["security"] = "Senior secured" if bond["secured"] else "Senior unsecured"
    if bond.get("coupon") is not None:
        out["coupon"] = f"{bond['coupon'] * 100:.3f}%"
    try:
        d = dt.date.fromisoformat(str(bond.get("maturity_date"))[:10])
        out["maturity"] = str(d.year) if bond.get("maturity_year_only") else d.strftime("%m/%d/%Y")
    except ValueError:
        pass
    if bond.get("principal"):
        out["amount"] = money(float(bond["principal"]) * scale)
    debts = [i for i in (cap.get("instruments") or []) if clean(i.get("principal"))]
    if debts:
        cs = 1000.0 if "million" in str(cap.get("units") or "").lower() else 1.0
        total = sum(float(i["principal"]) for i in debts) * cs
        sec = sum(float(i["principal"]) for i in debts if i.get("secured")) * cs
        out["capital_structure"] = f"{money(total)} total debt, {money(sec)} secured"
    ours = next((i for i in (cap.get("instruments") or []) if i.get("is_our_bond")), None)
    try:
        if ours and ours.get("issue_date"):
            out["issued"] = dt.date.fromisoformat(str(ours["issue_date"])[:10]).strftime("%m/%d/%Y")
    except ValueError:
        pass
    if ytw is not None:
        out["ytw"] = f"{ytw:.3f}%"
    # the Fair price section's Bloomberg inputs (Loss, recovery and value tab), when typed in
    px = {k: ss.get(k) for k, *_ in PRICE_INPUTS}
    if px.get("px_clean") is not None:
        acc = px.get("px_accrued")
        out["price"] = (f"{px['px_clean'] + acc:.2f} / {px['px_clean']:.2f}" if acc is not None
                        else f"{px['px_clean']:.2f} (clean)")
        out["clean_price"] = px["px_clean"]
    if px.get("px_oas") is not None:
        out["spread"] = f"+{px['px_oas']:.0f} bp OAS"
    if px.get("px_duration") is not None:
        out["duration"] = f"{px['px_duration']:.2f}"
    if all(v is not None for v in px.values()):
        f = pricing.fair_value(px["px_clean"], px["px_accrued"], px["px_duration"], px["px_oas"], px["px_fair"])
        out["fair_clean"] = f.fair_clean
        out["fair_value"] = f"{f.fair_clean:.2f} vs {f.clean_price:.2f} today"
    if ss.get("saved_issuer_rating"):
        out["ratings"] = f"S&P {ss['saved_issuer_rating']}"
    return {k: v for k, v in out.items() if v not in (None, "")}


def show_verify(items: list) -> None:
    """The full presentation's to-do list, as on its 'To verify' slides."""
    with st.container(border=True):
        st.markdown(f"**To verify before presenting** ({len(items)} item{'s' if len(items) != 1 else ''}, also on "
                    "the \"To verify\" slides at the end of the deck)")
        st.dataframe(pd.DataFrame(items, columns=["Slide", "What to do"]), hide_index=True, width="stretch")


# ------------------------------------------------------------------- step 4: the slide list, by heading
SLIDE_HEADING_ORDER = ("Standard credit approach", "Home", "EBITDA and covenants", "Cash flow, debt capacity and liquidity",
                       "Loss, recovery and value", "Defaults", "Revenue and cost builds",
                       "Financial statements and peers", "Other results")
SLIDE_PICK_CSS = """<style>
.sl-head{font-weight:700;color:#861F41;font-size:1.02rem;border-bottom:2px solid #E8D9C4;margin:.9rem 0 .25rem;
 padding-bottom:.1rem}
.sl-sub{font-weight:600;color:#5B5048;font-size:.92rem;margin:.35rem 0 .05rem 1.4rem}
.sl-cols{font-size:.78rem;color:#7A6F66;font-weight:600}
[class*="st-key-slrow1_"] [data-testid="stColumn"]:first-child{padding-left:1.4rem}
[class*="st-key-slrow"] [data-testid="stHorizontalBlock"]{gap:.5rem}
</style>"""


def _slide_place(sec) -> tuple:
    """(heading, subheading) for a slide section in the step 4 list."""
    sheet = sec.key.split(" | ", 1)[0]
    if sheet == deck_standard.SHEET:
        return "Standard credit approach", ""
    tab = next((t.get("tab") for t in sec.tables if isinstance(t, dict) and t.get("tab")), "")
    if sheet.startswith("Revenue build"):
        return "Revenue and cost builds", "Revenue build"
    if sheet.startswith("Cost build"):
        return "Revenue and cost builds", "Cost build"
    if sheet == deck_premake.SHEET:
        return "Financial statements and peers", ""
    title = sec.name
    if tab == "EBITDA and covenants" or sheet in ("EBITDA", "Covenant terms", "All scenarios"):
        if sheet == "EBITDA":
            return "EBITDA and covenants", "EBITDA"
        if title.startswith("What the bond lets"):
            return "EBITDA and covenants", "What the bond lets the company do"
        return "EBITDA and covenants", "Covenants"
    if tab == "Loss, recovery and value":
        if title.startswith(("Altman", "Equity cushion", "Expected loss", "Credit default")):
            return tab, "Default risk"
        if title.startswith(("Recovery", "Fair price", "Closest competitors")):
            return tab, "Recovery and value"
        return tab, ""
    if tab:
        return tab, ""
    if sheet == "Terms and sources":
        return "Home", ""
    return "Other results", ""


def slide_rows(secs: list) -> list:
    """The step 4 list: [(heading, [(subheading, [(main section, [downside versions])])])]. A Downside version
    of a slide (another scenario's sheet, or a build's downside) rides on its Base row as a tick."""
    skip = deck.FIXED_SHEETS + ("All scenarios", deck_premake.SHEET, "Default history", deck_standard.SHEET)
    scen = [x.key.split(" | ", 1)[0] for x in secs]
    scen = [sh for sh in dict.fromkeys(scen) if sh not in skip and not sh.startswith(("Revenue build", "Cost build"))]
    first = scen[0] if scen else ""
    keys = {x.key for x in secs}
    mains, downs = [], {}
    for x in secs:
        sheet, rest = x.key.split(" | ", 1) if " | " in x.key else (x.key, "")
        base = None
        if sheet.endswith(" (downside)"):
            base = sheet[:-len(" (downside)")] + " | " + rest
        elif first and sheet in scen and sheet != first:
            base = f"{first} | {rest}"
        if base in keys:
            downs.setdefault(base, []).append(x)
        else:
            mains.append(x)
    groups: dict = {}
    for x in mains:
        h, sub = _slide_place(x)
        groups.setdefault(h, {}).setdefault(sub, []).append((x, downs.get(x.key, [])))
    order = list(SLIDE_HEADING_ORDER) + [h for h in groups if h not in SLIDE_HEADING_ORDER]
    return [(h, list(groups[h].items())) for h in order if h in groups]


STANDARD_HELP = ("Ticks the team's standard set of slides, each with its key takeaways: the title slide, the fair "
                 "price with the bond's terms, EBITDA issuer vs. yours, the covenant key findings and the tests and "
                 "headroom, and four combined slides: free cash flow (Base and Downside), debt maturities and "
                 "liquidity with the refinancing rate, debt capacity and recovery, and the Altman Z-score with loan "
                 "to value, plus the Segment Analysis (one segment each side) and the Revenue and Cost build "
                 "appendices. In the full presentation: capital structure, then maturities and liquidity, then "
                 "debt capacity and recovery; output downside, then free cash flow, then the covenants; Expected "
                 "Loss + Altman Z as the format has it; Mispricing only when there is a fair value.")


STANDARD_WARNING = "Do not check any additional boxes if you only want the standard credit approach."

# what the standard tick adds: (section key or None for the title slide, name, what it shows, what it needs)
STANDARD_LIST = [
    (None, "Title slide", "the company, the bond and your call", ""),
    ("Standard | fair price and bond terms", "Fair price and bond terms",
     "the bond's terms and fair value, in the Executive Summary", "the bond's terms on the Home tab"),
    ("EBITDA | EBITDA: issuer vs. yours", "EBITDA: issuer vs. yours",
     "management's EBITDA against ours, and what the add-backs do to leverage", "the EBITDA tab"),
    ("Revenue build | analysis", "Segment Analysis",
     "one segment each side: its lines to 2030, how they are built, and where they go and why",
     "the company's 10-Ks in step 3"),
    ("Standard | free cash flow", "Free Cash Flow: Base and Downside",
     "cash left after payouts and leverage in both cases", "the Cash flow tab"),
    ("Covenant terms | Covenants: key findings", "Covenants: key findings",
     "the looser terms and what each could cost us", "the covenant terms"),
    ("Covenant terms | Covenant tests and headroom", "Covenant tests and headroom",
     "every test's headroom in the Base and Downside, and the risk in the room", "the covenant terms"),
    ("Standard | debt maturities and liquidity", "Debt Maturities and Liquidity",
     "the maturity walls, liquidity against them and the refinancing rate", "the debt table on the Home tab"),
    ("Standard | debt capacity and recovery", "Debt Capacity and Recovery",
     "how much debt could be added ahead of us and our recovery", "the Debt capacity and Recovery tabs"),
    ("Standard | altman z-score and loan to value", "Altman Z-Score and Loan to Value",
     "default risk and loan to value, on the Expected Loss + Altman Z slide", "the Default risk tab"),
    ("Revenue build | all", "Revenue build (appendix)", "every segment's revenue to the bond's maturity",
     "the company's 10-Ks in step 3"),
    ("Cost build | all", "Cost build (appendix)", "costs, EBITDA and margin by segment",
     "the company's 10-Ks in step 3"),
]


def _standard_ticked() -> None:
    if ss.get("slide_standard"):
        ss.standard_just_ticked = True


def _slide_row(n: int, level: int, name: str, key: str, default: bool, down: list, has_comm: bool,
               std: bool = False) -> tuple:
    """One row of the list: Include | Downside too | Detail | Commentary. Returns (include, downside, detail, notes)."""
    with st.container(key=f"slrow{level}_{n}"):
        c = st.columns([5.4, 1.15, 1.7, 1.25], vertical_alignment="center")
        # the starting tick is part of the key: a graph switched on (which ticks its slide) shows at once
        tag = f"{int(default)}{'s' if std else ''}"           # the standard tick starts every row afresh
        inc = c[0].checkbox(name, value=default, key=f"sl_inc_{key}_{tag}")
        dn = False
        if down:
            d0 = any(d.default for d in down)
            d0 = d0 and not std
            dn = c[1].checkbox("Downside", value=d0, key=f"sl_dn_{key}_{int(d0)}{'s' if std else ''}",
                               help=f"Also make the Downside version of '{name}', right after it.")
        det = c[2].selectbox("Detail", deck.DETAILS, key=f"sl_det_{key}", label_visibility="collapsed",
                             help=DETAIL_HELP)
        com = c[3].checkbox("Notes", value=has_comm, key=f"sl_com_{key}{'s' if std else ''}", help=COMMENTARY_HELP)
    return inc, dn, det, com


def slide_picker(secs: list, company: str) -> list:
    """Step 4: every Credit Wizard slide under its tab's heading, subsections indented; a Downside tick on each
    slide that has a Downside version. Returns the slide requests in list order."""
    st.markdown(SLIDE_PICK_CSS, unsafe_allow_html=True)
    std = st.checkbox("**Standard credit approach**", key="slide_standard", help=STANDARD_HELP,
                      on_change=_standard_ticked)
    if ss.pop("standard_just_ticked", False) and std:
        st.toast(STANDARD_WARNING, icon="⚠️")
    combined = [x for x in secs if x.key.startswith(deck_standard.SHEET + " | ")]
    secs = [x for x in secs if x not in combined]          # made only by the tick: no rows of their own
    standard = []                                          # the sections the tick adds, in its order
    if std:
        st.warning(STANDARD_WARNING)
        have = {x.key: x for x in combined + secs}
        st.markdown("**The standard credit approach adds these slides from Credit Wizard, each with takeaways "
                    "on what it means for the credit:**")
        lines = []
        for key, name, what, needs in STANDARD_LIST:
            if key is None or key in have:
                lines.append(f"- **{name}**: {what}")
                if key is not None:
                    standard.append(have[key])
            else:
                lines.append(f"- <span style='color:#9a9a9a'>{esc(name)}: not yet ({esc(needs)})</span>")
        st.markdown("\n".join(lines), unsafe_allow_html=True)
        secs = [x for x in secs if x.key not in deck_standard.STANDARD_KEYS]     # no second row for them
    hd = st.columns([5.4, 1.15, 1.7, 1.25])
    for col, t in zip(hd, ("Slide (tick to include)", "Downside too", "Detail", "Commentary")):
        col.markdown(f"<div class='sl-cols'>{t}</div>", unsafe_allow_html=True)
    requests, n = [], 0
    ranks = []                                  # each request's place in the standard order
    if std:                                     # the title slide comes with the tick
        requests.append(deck.SlideRequest(None, deck.FULL, True))
        ranks.append(-1)
    else:
        inc, _, det, com = _slide_row(n, 0, deck.TITLE_SLIDE + f": {company}", "title", True, [], False)
        if inc:
            requests.append(deck.SlideRequest(None, det or deck.FULL, com))
            ranks.append(-1)
    for heading, subs in slide_rows(secs):
        st.markdown(f"<div class='sl-head'>{esc(heading)}</div>", unsafe_allow_html=True)
        for sub, items in subs:
            level = 0
            if sub:
                st.markdown(f"<div class='sl-sub'>{esc(sub)}</div>", unsafe_allow_html=True)
                level = 1
            for sec, down in items:
                n += 1
                k = f"{zlib.crc32(sec.key.encode()):08x}"
                name = re.sub(r"\s*\((Base case|base case|Base)\)$", "", sec.name) if down else sec.name
                has_c = bool(sec.commentary or sec.row_commentary)
                on = False if std else sec.default           # the tick adds its own slides: nothing ticked
                inc, dn, det, com = _slide_row(n, level, name, k, on, down, has_c and not std, std)
                if inc:
                    requests.append(deck.SlideRequest(sec, det or deck.FULL, com))
                    ranks.append(deck_standard.rank(sec.key))
                if dn:
                    requests += [deck.SlideRequest(d, det or deck.FULL, com) for d in down]
                    ranks += [deck_standard.rank(sec.key)] * len(down)
    st.caption("Tick a slide to include it. \"Downside too\" adds the same slide for the Downside case right "
               "after it. " + DETAIL_HELP)
    if std:                                     # the standard slides join, with commentary, in their own order
        for x in standard:
            requests.append(deck.SlideRequest(x, deck.FULL, True))
            ranks.append(deck_standard.rank(x.key))
        order = sorted(range(len(requests)), key=lambda i: ranks[i])
        requests = [requests[i] for i in order]
    return requests


def show_slides_tab(tables: list, notes: dict, charts: dict, company: str, bond: str,
                    terms: dict | None = None, cap: dict | None = None) -> None:
    st.subheader("Make slides from the results")
    st.markdown(md(SLIDE_STEPS))
    what = st.radio("1. What to make", SLIDE_CHOICES, key="slide_what", horizontal=True,
                    captions=["The results as slides, in the format you choose.",
                              "Every slide of the format's deck in its order, emptied of the old company and "
                              "ready for this one, with the Credit Wizard slides you tick put in their place."])
    full = what == SLIDE_CHOICES[1]
    st.markdown("**2. The format**")
    fmt, _, label = slide_format(full)
    premade, premade_texts = [], {}
    if full:
        premade, premade_texts = premake_box(company, fmt)

    secs = interpret.apply(deck.sections(tables, notes, charts) + slide_build_sections() + premade)
    secs = deck_standard.sections(secs, deck_facts(terms or {}, cap or {}, ss.get("our_ytw"))) + secs
    st.markdown("**4. The Credit Wizard slides**" + (" to put in the presentation" if full else ""))
    requests = slide_picker(secs, company)
    plan = slide_wishes_box(secs, company, bond)
    if plan is not None:
        requests = plan.requests
        st.caption(f"{len(requests)} slide{'s' if len(requests) != 1 else ''} from your instructions "
                   "(long sections may add a continuation slide). Clear the instructions to use the ticks again.")
    else:
        st.caption(f"{len(requests)} slide{'s' if len(requests) != 1 else ''} ticked "
                   "(long sections may add a continuation slide).")
    call_and_storyline_box()
    findings_box(secs, deck_facts(terms or {}, cap or {}, ss.get("our_ytw")), company, bond)
    texts, extra, story, sources = {}, {}, "", {}
    if full:
        cw_reqs = [r for r in requests if r.section is not None]          # the title slide is the format's own
        st.caption(f"The presentation keeps every slide of the format and adds these {len(cw_reqs)}.")
        texts, extra, story, sources = deck_writing_box(fmt, cw_reqs, company, bond, secs,
                                        deck_facts(terms or {}, cap or {}, ss.get("our_ytw")))
        texts = {**texts, **premade_texts}
    label_ = "6. Make the full presentation" if full else "6. Make the slides"
    if st.button(label_, type="primary", disabled=not (requests or full), key="make_slides"):
        when = dt.date.today().strftime("%B %Y")
        palette = {k: (v[0], v[1]) for k, v in PALETTE.items()}
        secs_needed = deck_full.estimate_seconds(fmt, requests) if full else deck_cw.estimate_seconds(requests)
        what_ = "the full presentation" if full else f"{len(requests)} slides"
        bar = st.progress(0.0, text=f"Making {what_}: about {secs_needed} seconds.")

        def progress(done: int, total: int) -> None:
            bar.progress(done / total, text=f"Made {done} of {total} slides (about {secs_needed} seconds in all).")
        try:
            report, verify = [], []
            with st.spinner(f"Making {what_}: about {secs_needed} seconds..."):
                if full:
                    facts = deck_facts(terms or {}, cap or {}, ss.get("our_ytw"))
                    built = deck_full.build(fmt, cw_reqs, palette, company, bond, when, facts, texts=texts,
                                            progress=progress, extra=extra, story=story,
                                            call=deck_call(), sources=sources, charts=DECK_CHARTS,
                                            standard=bool(ss.get("slide_standard")))
                    ss.slides_bytes, report, verify = built.data, built.report, built.verify
                else:
                    ss.slides_bytes = deck_cw.build(fmt, requests, palette, company, bond, when, progress, report)
            ss.slides_name = (f"{slug(company)}_" + ("presentation" if full else "slides")
                              + (f"_format{fmt}" if fmt else "") + ".pptx")
            ss.slides_report = report
            ss.slides_verify = verify
        except Exception as e:
            for k in ("slides_bytes", "slides_report", "slides_verify"):
                ss.pop(k, None)
            st.error(md(f"The slides could not be made ({type(e).__name__}: {e})."))
        bar.empty()
    if ss.get("slides_bytes"):
        st.download_button("Download the slides (.pptx)", data=ss.slides_bytes, key="slides_download",
                           file_name=ss.get("slides_name", "slides.pptx"),
                           mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
        rep = ss.get("slides_report") or []
        if rep:
            with st.expander("Format check: what the app checked and fixed", expanded=False):
                bullets(rep)
        if ss.get("slides_verify"):
            show_verify(ss.slides_verify)


SECTION_PROBLEMS: list = []     # sections that could not be drawn, for the "What's missing" box
LOAD_PROBLEMS: list = []        # gaps found while reading the terms and the debt table


def run_section(title: str, fn, *args, box: bool = True, **kwargs):
    """Draw one part of the results in its own box. If it fails (usually a blank input), say so in plain English
    where it would have been, note it for the summary at the top, and let the rest of the page carry on.
    box=False: the part draws into a slot placed elsewhere, so no box here."""
    try:
        if box:
            with st.container(border=True):
                return fn(*args, **kwargs)
        return fn(*args, **kwargs)
    except ScriptControlException:
        raise                                   # st.stop() and reruns are not failures
    except Exception as e:                      # noqa: BLE001
        HIDDEN["on"] = False
        why = plain_reason(e)
        SECTION_PROBLEMS.append(f"{title} could not be shown: {why}.")
        st.warning(md(f"**{title}** could not be shown: {why}. The rest of the results still ran; see "
                      "\"What's missing\" at the top."))
        with st.expander("Technical detail (for fixing the app)"):
            st.code("".join(traceback.format_exception(type(e), e, e.__traceback__))[-2500:])
        return None


def show_missing(slot, result) -> None:
    """One box at the top listing everything that is missing or did not work, grouped, in plain English."""
    def uniq(items):
        out = []
        for x in items:
            if x and x not in out:
                out.append(x)
        return out
    scen = []
    for s in result.scenarios:
        for pr in s.problems:
            scen.append(f"{s.name}: {pr}" if len(result.scenarios) > 1 else pr)
    groups = [("Sections that could not be shown", uniq(SECTION_PROBLEMS)),
              ("Parts of the analysis that were skipped", uniq(result.problems + scen)),
              ("Gaps in the terms and debt table", uniq(LOAD_PROBLEMS)),
              ("Not found in the documents or models", uniq(result.open_items))]
    total = sum(len(g) for _, g in groups)
    if not total:
        return
    with slot.expander(f"What's missing or didn't work ({total})", expanded=False, icon="⚠️"):
        st.caption("The app ran with the information it has. Each line says what is missing and what it affects.")
        for title, items in groups:
            if items:
                st.markdown(f"**{title}**\n" + "\n".join(f"- {esc(x)}" for x in items))


OTHER_TABS: list = []      # the tabs after Home, once drawn


def stop_results() -> None:
    review_box()
    for tab in OTHER_TABS:      # the results could not run: say where to look
        with tab:
            st.info("The results appear here once the steps on the Home tab (and the yellow \"Read your "
                    "documents first\" tab, if there is one) are done.")
    end_wait()
    st.stop()


TAB_SCRIPT = """
<script>
// Keeps the main tab bar pinned with the page's own background colour, and jumps to the top of a tab when it
// is picked while the page is scrolled down.
const doc = window.parent.document;
function setup() {
  const bar = doc.querySelector('.st-key-main_tabs [role="tablist"]');
  if (!bar) return;
  const app = doc.querySelector('.stApp');
  if (app) bar.style.backgroundColor = getComputedStyle(app).backgroundColor;
  if (bar.dataset.cwTop) return;
  bar.dataset.cwTop = '1';
  bar.addEventListener('click', (e) => {
    if (!e.target.closest('[role="tab"]')) return;
    const box = doc.querySelector('.st-key-main_tabs');
    const header = doc.querySelector('[data-testid="stHeader"]');
    const off = header ? header.getBoundingClientRect().height : 60;
    if (box && box.getBoundingClientRect().top < off) box.scrollIntoView({block: 'start'});
  });
}
// The reminder's link opens the yellow first tab. Streamlit can replace this frame on a rerun, which stops the old
// frame's handler, so each new copy takes the old handler off and puts its own on.
function readFirst() {
  if (doc.cwReadFirst) doc.removeEventListener('click', doc.cwReadFirst, true);
  doc.cwReadFirst = (e) => {
    const a = e.target.closest && e.target.closest('a[href="#read-first"]');
    if (!a) return;
    e.preventDefault();
    e.stopPropagation();
    const tab = doc.querySelector('.st-key-main_tabs [role="tab"]');
    if (tab) { tab.click(); doc.querySelector('.st-key-main_tabs').scrollIntoView({block: 'start'}); }
  };
  doc.addEventListener('click', doc.cwReadFirst, true);
}
setup();
readFirst();
setInterval(setup, 1000);
</script>
"""


def read_first_label(n: int) -> str:
    return f"Read your documents first ({n})"


def main_tabs(unread: int = 0) -> list:
    """The six tabs (Home first), plus a yellow "Read your documents first" tab in front while documents wait to be
    read (it opens first). The tab bar stays pinned under the top bar while scrolling (CSS below plus TAB_SCRIPT)."""
    if unread:
        st.markdown("<style>.st-key-main_tabs [role='tab']:first-of-type {background:#FFE08A; color:#4A3B00; "
                    "border-radius:6px 6px 0 0; padding:0 .8rem; font-weight:700}"
                    ".st-key-main_tabs [role='tab']:first-of-type p {font-weight:700}</style>",
                    unsafe_allow_html=True)
    with st.container(key="main_tabs"):
        tabs = st.tabs(([read_first_label(unread)] if unread else []) + TAB_NAMES)
    with st.container(key="tab_script"):
        st.iframe(TAB_SCRIPT, height=1)
    return tabs


st.markdown(f"### {esc(bond_title(base_terms))}")
all_tabs = main_tabs(len(unread_docs))
tab_home, tab_cov, tab_cash, tab_value, tab_defaults, tab_story, tab_slides = all_tabs[-7:]
OTHER_TABS[:] = [tab_cov, tab_cash, tab_value, tab_defaults, tab_story, tab_slides]
if unread_docs:         # the documents come first: their own yellow tab, and a reminder at the top of every other tab
    with all_tabs[0]:
        with st.container(border=True):
            show_free_route(unread_docs)
    n_unread = len(unread_docs)
    for t in all_tabs[1:]:
        with t:
            st.markdown(f"<div class='todo'>{n_unread} document{'s' if n_unread != 1 else ''} still to read: "
                        f"start with the yellow <a href='#read-first'>{read_first_label(n_unread)}</a> tab. "
                        "Until then the results use the saved terms.</div>", unsafe_allow_html=True)
with tab_home:      # Home: the bond, the documents, what's missing, downloads, review and alerts
    show_bond_picker()
    mismatch = [m.company for m in models if m.company and not ai.same_company(m.company,
                                                                               base_terms.get("company", ""))]
    if mismatch:
        st.warning(md(f"The model is for {mismatch[0]}, but the terms shown are {base_terms.get('company')}'s. "
                      "Pick the right company in the sidebar, or upload that company's model."))
    if review_open:
        st.info(md(f"{len(review_open)} item{'s' if len(review_open) != 1 else ''} to review: see Review further "
                   "down this tab. "
                   "The results below use the documents' values until you decide."))
    EXPORT["tab"] = "Home"
    if base_terms.get("company"):            # the bond's company starts the SEC boxes when nothing is picked yet
        ss["bond_company_hint"] = re.sub(r",? (inc|corp|corporation|co|ltd|plc|llc)\.?$", "",
                                         str(base_terms["company"]), flags=re.I)
    show_terms_and_sources()
    if ss.get("company_problems"):
        for p in ss.company_problems:
            st.error(md(p))
        stop_results()
    if not models:
        for e in model_errors:
            st.error(e)
        st.info("Upload at least one of your models, or tick 'Use the XPO sample models' in the sidebar.")
        stop_results()
    try:
        LOAD_PROBLEMS.clear()
        LOAD_PROBLEMS.extend(ss.get("company_gaps") or [])
        terms = terms_from_dict(base_terms, problems=LOAD_PROBLEMS)
        cap = capital_structure_from_dict(edited_cap, problems=LOAD_PROBLEMS)
    except (TermsError, KeyError, ValueError, TypeError) as e:
        st.error(md(f"The results cannot run yet: {plain_reason(e)}"))
        st.caption("Fix the terms file, or the debt table below.")
        debt_box(open_=True)
        stop_results()

    choice = ss.get("ebitda_choice", CREDIT)
    drsk = ss.get("drsk")
    our_ytw = ss.get("our_ytw")
    ytw = ss.get("ytw")
    own = ss.get("refi_own")
    ss.saved_issuer_rating = (edited_recovery or {}).get("published", {}).get("issuer_rating") or ""
    ss.refi_options = refi_options(cap, (ytw / 100) if ytw else None, ss.saved_issuer_rating)
    ss.model_sofr = model_sofr(models)
    refi_rate, refi_source = refi_engine.choose(ss.refi_options, (own / 100) if own else None)
    opts = Options(                 # SOFR comes from the model; new-debt spreads use the standard defaults
        ebitda_choice=choice, shock_bp=0.0, refi_rate=refi_rate, refi_source=refi_source,
        default_prob=(drsk / 100) if drsk is not None else None,
        bond_ytw=(our_ytw / 100) if our_ytw is not None else None)
    try:
        result = analyze(models, terms, cap, edited_recovery, opts)
        DECK_CHARTS[deck_full.DOWNSIDE_CHART] = deck_full.downside_chart(result)
    except (ModelFormatError, ValueError, KeyError) as e:
        st.error(md(f"Could not run the analysis: {e}"))
        stop_results()

    SECTION_PROBLEMS.clear()
    missing_slot = st.container()
with tab_slides:        # the downloads sit with the slides: every way to take the results out of the app
    with st.container(border=True):
        st.subheader("Download the results")
        export_slot = st.container()

with tab_home:
    review_box(top=True)
    alert_slot = st.empty()
    run_section("The alerts", lambda: show_alerts(alert_slot, *build_alerts(result, terms, cap)), box=False)

with tab_cov:
    EXPORT["tab"] = "EBITDA and covenants"
    EXPORT["sheet"] = "EBITDA"
    run_section("EBITDA: issuer vs. yours", show_ebitda, result)
    run_section("Analysts' forecasts", show_consensus, models, terms)
    run_section("Covenants, by category", show_covenants, result, terms, choice)
    flush_cards()

with tab_cash:
    EXPORT["tab"] = "Cash flow, debt capacity and liquidity"
    show_scenario_tables(terms, choice, result, ["payout", "capacity", "liquidity"],
                         after={"liquidity": debt_box})

with tab_value:
    EXPORT["tab"] = "Loss, recovery and value"
    EXPORT["sheet"] = "Company-wide"
    run_section("Refinancing the next large maturity", show_refinancing, result)
    run_section("Altman Z-score", show_zscore, result, edited_recovery)
    run_section("Equity cushion (market value)", show_equity_cushion, terms, cap, models)
    run_section("Recovery (S&P method)", show_recovery, result, edited_recovery, terms)
    run_section("The recovery assumptions", recovery_box)
    run_section("Expected loss and market-implied default", show_expected_loss, result, terms, edited_recovery)
    if WRDS_UPLOADS:
        run_section("Credit default swap spread (Markit)", show_cds, terms)
    run_section("Fair price", show_pricing, terms)
    run_section("Closest competitors", show_competitors, terms)
    flush_cards()

with tab_defaults:
    EXPORT["tab"] = "Defaults"
    EXPORT["sheet"] = "Default history"
    run_section("Why US companies in your industry defaulted", show_default_history, terms, edited_recovery,
                result)
    flush_cards()
show_missing(missing_slot, result)
def _exports():
    ss.export_xlsx_bytes = xl.workbook(EXPORT["tables"], PALETTE, heading=terms.company,
                                       units="Dollar amounts in $ millions, as on the screen. Colours as on the "
                                             "screen.")
    e1, e2 = export_slot.columns(2)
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
        help="Every table on every tab, one sheet per scenario, plus company-wide results, covenant terms and the "
             "terms with their sources.")

run_section("The download buttons", _exports, box=False)

if os.environ.get("CREDIT_DUMP_EXPORT"):        # tests only: the recorded results, for the slide tests
    Path(os.environ["CREDIT_DUMP_EXPORT"]).write_text(json.dumps(
        {k: EXPORT[k] for k in ("tables", "notes", "charts")}, default=str, indent=1), encoding="utf-8")

with tab_story:
    run_section("Credit story", lambda: show_story_tab(base_terms.get("company") or "Company",
                                                       bond_title(base_terms).split(": ", 1)[-1], base_terms,
                                                       edited_cap, read_docs))

with tab_slides:
    run_section("Slides", lambda: show_slides_tab(list(EXPORT["tables"]), dict(EXPORT["notes"]), dict(EXPORT["charts"]), base_terms.get("company") or "Company", bond_title(base_terms)
                    .split(": ", 1)[-1], base_terms, edited_cap))

end_wait()          # every result is drawn: take the loading wheel away
