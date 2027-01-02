"""Credit Wizard screens: imports, constants, page style, small helpers, sidebar.

Run by app.py in its own namespace, in order (see ui/__init__.py): names from the earlier parts are
available here as they were when this was one file."""

from __future__ import annotations

import base64
import copy
import dataclasses
import datetime as dt
import gzip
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
        st.cache_resource.clear()     # documents read before the update were made by the old code
        _engine_stamp()["v"] = version
    return version


ENGINE_VERSION = _fresh_engine()

from engine import redownload
from engine import story
from engine import refresh
from engine import cache_files
from engine import calculations as calc
from engine import documents as docs_engine
from engine import extraction as ai
from engine import flags
from engine import filing_terms
from engine import pricing
from engine import categories as K
from engine import review as rv
from engine import model_review as mreview
from engine import build_check
from engine import ltm as ltm_engine
from engine import cell_math, deep_build, ebitda_adjust, extra_docs, file_names, fuel_price, price_index, research, web_drivers
from engine import segments as segs
from engine import model_compare as mcompare
from engine import guidance as guide_engine
from engine import reading_gaps
from engine import history_check
from engine import statements as stmts
from engine import line_help
from engine import segment_build as sbuild
from engine import cost_build as cbuild
from engine import questionnaire as quest, question_pick
from engine import stance
from engine import events as events_engine
from engine import credit_story as cstory
from engine import deck_standard
from engine import build_excel
from engine import rates as rates_engine
from engine import refi_market
from engine import fred
from engine import market
from engine import sec_statements as secst
from engine import model_fit
from engine import rate_outlook
from engine import debt_stack
from engine import filing_items
from engine import build_checklist
from engine import line_check
from engine import model_values
from engine import model_stretch
from engine import sec_history
from engine import whole_company
from engine import auto_builds
from engine import keys
from engine import predecessor
from engine import sec_filings
from engine import lookback
from engine import findings as findings_file
from engine import interpret
from engine import analysts
from engine import wrds_files as wf
from engine import recovery_estimate as rec_est
from engine import recovery_multiples as rec_mult
from engine import sec_facts
from engine import model_build as mbuild
from engine import deck_premake
from engine import peers as peers_engine
from engine import refinancing as refi_engine
from engine import assumptions as assume
from engine import maturities
from engine import token_watch
from engine import saved_docs
from engine import slide_wishes as wishes
from engine import slides as deck
from engine import deck_cw
from engine import deck_full
from engine import deck_writer
from engine import deck_formats as deck_fmt
from engine import bonds
from engine import commentary as cm
from engine import model_checks
import engine as _engine_pkg

if ENGINE_VERSION:
    _engine_pkg._cw_version = ENGINE_VERSION     # the engine loaded now is this version
from engine import zscore as zs
from engine import zscore_industry as zind
from engine import default_history as dh, default_research as dres, default_lessons
from engine import bloomberg
from engine import recovery as rec
from engine import breach
from engine.refinancing import next_large_maturity, none_large
from engine.analysis import plain_reason
from streamlit.runtime.scriptrunner_utils.exceptions import ScriptControlException
import traceback
from engine.analysis import Options, analyze
from engine.ebitda import (BASIS_LABELS, CREDIT, HIGH_SHARE, HIGH_SHARE_WHY, ISSUER, REPORTED, SUGGESTED,
                           addback_share)
from engine.explain import money, ordinal, pct, times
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
    "blue": ("#cfe2ff", "#084298"),          # something new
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
if ss.get("engine_seen") != ENGINE_VERSION:       # the app was updated while this page was open: see engine/refresh.py
    refresh.bring_up_to_date([ss[k] for k in list(ss)])
    ss["engine_seen"] = ENGINE_VERSION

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
/* notes under things: Streamlit fades them to a grey too pale to read comfortably, most of all on the left column */
[data-testid="stCaptionContainer"] {opacity:.9}
[data-testid="stSidebarCollapseButton"] [data-testid="stIconMaterial"] {color:#5F5358}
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
/* The function picker: three equal cards (the whole card is clickable), an icon each, the chosen one in maroon */
.st-key-function [data-testid="stRadio"] {width:100%; container-type:inline-size}
.st-key-function [data-testid="stRadioGroup"] {display:grid; align-items:stretch; gap:.8rem; width:100%; padding-top:.3rem;
    grid-template-columns:repeat(3, minmax(0, 1fr))}
@container (max-width:28rem) {.st-key-function [data-testid="stRadioGroup"] {grid-template-columns:1fr}}
.st-key-function [data-testid="stRadioGroup"] > div {position:relative; margin:0; padding:3.7rem 1rem 1rem 1rem;
    border:1px solid rgba(134,31,65,.25); border-radius:12px; background:#fff;
    box-shadow:0 1px 3px rgba(0,0,0,.06); transition:border-color .15s, box-shadow .15s, background .15s}
.st-key-function [data-testid="stRadioGroup"] > div:hover {border-color:#861F41; box-shadow:0 4px 12px rgba(134,31,65,.15)}
.st-key-function [data-testid="stRadioGroup"] > div[data-selected="true"] {border-color:#861F41; background:#F6EDF0;
    box-shadow:inset 0 0 0 1px #861F41}
.st-key-function [data-testid="stRadioGroup"] > div:has(input:focus-visible) {outline:3px solid #F2C230; outline-offset:2px}
.st-key-function [data-testid="stRadioOption"] {position:static; margin:0; padding:0; cursor:pointer}
.st-key-function [data-testid="stRadioOption"]::after {content:""; position:absolute; inset:0; border-radius:12px}
.st-key-function [data-testid="stRadioOption"] > div > div:first-child {display:none}   /* the round radio dot */
.st-key-function [data-testid="stRadioOption"] p {font-weight:700; color:#3D0E21; line-height:1.3}
.st-key-function [data-testid="stRadioCaption"] {margin:.2rem 0 0 0; padding:0}
.st-key-function [data-testid="stRadioCaption"] [data-testid="stCaptionContainer"] {opacity:1}
.st-key-function [data-testid="stRadioCaption"] p {font-size:.875rem; line-height:1.35; color:#5F5358; opacity:1}
.st-key-function [data-testid="stRadioGroup"] > div::before {content:""; position:absolute; left:1rem; top:.95rem;
    width:2.2rem; height:2.2rem; border-radius:9px; background:#F6EDF0}
.st-key-function [data-testid="stRadioGroup"] > div::after {content:""; position:absolute; left:1.5rem; top:1.45rem;
    width:1.2rem; height:1.2rem; background:#861F41; pointer-events:none;
    -webkit-mask:var(--icon) center/contain no-repeat; mask:var(--icon) center/contain no-repeat}
.st-key-function [data-testid="stRadioGroup"] > div[data-selected="true"]::before {background:#861F41}
.st-key-function [data-testid="stRadioGroup"] > div[data-selected="true"]::after {background:#F2C230}
.st-key-function [data-testid="stRadioGroup"] > div:nth-child(1) {--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M4 4h16v16H4z M4 10h16 M4 15h16 M10 4v16'/%3E%3C/svg%3E")}
.st-key-function [data-testid="stRadioGroup"] > div:nth-child(2) {--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M12 3v18 M7 21h10 M4 6h16 M6 6l-3 8h6z M18 6l-3 8h6z'/%3E%3C/svg%3E")}
.st-key-function [data-testid="stRadioGroup"] > div:nth-child(3) {--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M3 17l6-6 4 4 8-9 M15 6h6v6'/%3E%3C/svg%3E")}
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
[role="tablist"] {scrollbar-width:thin !important; scrollbar-color:#C9A3B0 transparent; -webkit-user-select:none; user-select:none}
/* the model function's tabs in two groups: guidance for your own model on the left, the ones that build it on the right */
.st-key-model_tabs [role="tablist"]:has(> [role="tab"]:nth-child(7)) {padding-top:1.6rem}
.st-key-model_tabs [role="tab"]:nth-child(2):nth-last-child(n+6), .st-key-model_tabs [role="tab"]:nth-child(4):nth-last-child(n+4) {position:relative; overflow:visible}
.st-key-model_tabs [role="tab"]:nth-child(2):nth-last-child(n+6)::before {content:"GUIDANCE FOR YOUR MODEL"}
.st-key-model_tabs [role="tab"]:nth-child(4):nth-last-child(n+4)::before {content:"BUILD THE MODEL FOR YOU"}
.st-key-model_tabs [role="tab"]:nth-child(2):nth-last-child(n+6)::before, .st-key-model_tabs [role="tab"]:nth-child(4):nth-last-child(n+4)::before
        {position:absolute; top:-1.35rem; left:0; font-size:.68rem; font-weight:700; letter-spacing:.06em; color:#861F41; white-space:nowrap}
.st-key-model_tabs [role="tab"]:nth-child(4):nth-last-child(n+4) {margin-left:auto}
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
.ct th.src, .ct td.src {text-align:left; white-space:normal; width:150px; min-width:110px; max-width:150px}
.ct td.src {font-size:.86em; line-height:1.3; opacity:.8; overflow-wrap:anywhere}
table.ct.fit {width:auto; max-width:100%}      /* as wide as its contents, not the page */
table.ct.fit td, table.ct.fit th {text-align:left; padding-right:18px}
table.ct.fit td {white-space:normal; max-width:260px}
table.ct.fit td.lab {min-width:0; max-width:240px}
table.ct.fit td.src {max-width:150px}
.ct tr.main td:first-child {font-weight:700}
.ct tr.total td {font-weight:700; border-top:2px solid rgba(128,128,128,.45)}
.ct tr.dim td {opacity:.75}
.ct tr.wrap td {white-space:normal; font-size:.78rem; max-width:150px}
.ct tr.indent td:first-child {padding-left:22px}
.ct .pc {width:62px; font-size:.78rem; opacity:.75}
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
/* a table that scrolls sideways would cut its hovers off: there they float over the page instead */
@supports (position-anchor:--tip) {@container (max-width:640px) {
    table.ct .tip:hover {anchor-name:--tip}
    table.ct .tip .tt {position:fixed; top:auto; left:auto}
    table.ct .tip:hover .tt {position-anchor:--tip; top:anchor(bottom); left:anchor(left); right:auto;
        position-try-fallbacks:flip-block, flip-inline, flip-block flip-inline}}}
.fx {display:block; font-size:.74rem; opacity:.9; font-weight:400; margin-top:1px}
.ct td .fx {white-space:normal; font-size:.86em}
.tip {position:relative; cursor:help}
.tip .tt {visibility:hidden; opacity:0; transition:opacity .12s; position:absolute; z-index:9999; top:100%;
          left:0; margin-top:4px; width:max-content; max-width:330px; background:#1f2430; color:#f4f6fa;
          padding:7px 10px; border-radius:6px; font-size:.78rem; font-weight:400; line-height:1.4;
          white-space:normal; text-align:left; box-shadow:0 4px 14px rgba(0,0,0,.25)}
.tip .tt .tp {display:block; margin:0 0 5px 0} .tip .tt .tp:last-child {margin:0} .tip .tt .tp b {font-weight:700}
.tip:hover .tt {visibility:visible; opacity:1}
/* the box being hovered sits above everything after it (the next section's title no longer covers it) */
[data-testid="stVerticalBlock"] > :has(.tip:hover), [data-testid="stLayoutWrapper"]:has(.tip:hover),
.card:has(.tip:hover) {position:relative; z-index:1000}
.tip.r .tt {left:auto; right:0}
.ct th .tip.hd {border-bottom:1px dotted rgba(128,128,128,.7)}   /* a heading with a hover */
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
.card .cs {font-size:.76rem; opacity:.82}
.card.rep {border:1px dashed rgba(128,128,128,.6); background:rgba(128,128,128,.08); opacity:.85}
.grp {border:1px solid rgba(128,128,128,.35); border-radius:10px; padding:6px 8px 4px 8px}
.grp .gl {font-size:.74rem; text-transform:uppercase; letter-spacing:.04em; opacity:.78; padding:0 6px}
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
.ct.layout td.mdl .small {display:block; opacity:.9; font-size:.85em}
.chip {display:inline-block; padding:1px 8px; border-radius:4px; margin-right:10px; font-size:.85em}
.chip.keep {background:rgba(46,160,67,.18)} .chip.into {background:rgba(230,160,40,.16)}
.chip.gone {background:rgba(128,128,128,.16)}
.ct.howto {width:100%} .ct.howto td, .ct.howto th {white-space:normal; text-align:left}
.ct.howto th:nth-child(1) {width:22%} .ct.howto th:nth-child(2), .ct.howto th:nth-child(3) {width:25%}
.ct.howto td {vertical-align:top}
.ct.howto td.way .wd {display:block; font-size:.8em; opacity:.9; margin-top:2px}
.ct.howto td.rec {background:rgba(46,160,67,.13)}
.ct.howto .recb {display:inline-block; font-size:.68em; font-weight:700; letter-spacing:.3px; color:#14652B;
  border:1px solid rgba(46,160,67,.6); border-radius:9px; padding:0 6px; margin-left:6px; vertical-align:1px}
.ct.howto td.one {opacity:.8; font-style:italic}
.ct.howto td.mdl .ok {color:#1a7f37; font-weight:700}
.wyh {font-weight:600; margin:.6em 0 .1em} ul.wy {margin:0 0 .4em; font-size:.9em} ul.wy li {margin:.1em 0}
.gchk .ok {color:#1a7f37; font-weight:600} .gchk .bad {color:#c62828; font-weight:600}
.ct.howto td.mdl .small {display:block; font-size:.8em; opacity:.9; margin-top:2px}
.ct.build {width:100%} .ct.build td.lab {min-width:260px}
.ct.build th.proj, .ct.build td.proj {background:rgba(128,128,128,.06)}
.ct.build tr.input td.proj {background:rgba(70,140,220,.14)}
.ct.build tr.input td.proj.chg {font-weight:700; box-shadow:inset 0 -2px 0 rgba(230,120,30,.8)}
.ct.build tr.total td {font-weight:700; border-top:2px solid rgba(128,128,128,.45)}
.ct.build tr.sub td {font-weight:600}
.ct.build tr.growth td {font-size:.85em; opacity:.7; font-style:italic}
.ct.build tr.drv td.lab {padding-left:30px; font-size:.9em; font-style:italic; font-weight:400}
.ct.build .nt {display:block; font-size:.74rem; opacity:.78}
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


def name_files_for(ticker: str, tenks: list = ()) -> None:
    """The company every downloaded file is named for on this run: its ticker, and its fiscal year-end from the newest 10-K."""
    end = None
    for d in sorted((d for d in tenks if d.date), key=lambda d: d.date, reverse=True)[:1]:
        day, told = dt.date.fromisoformat(d.date[:10]), re.search(r"FY ?(20\d\d)", d.name)
        end = (day, int(told.group(1)) if told else file_names.fiscal_year(day))
    ss["files_for"] = (ticker or "", end)


def ai_file_name(d, what: str) -> str:
    """A document's file for the AI: "XPO_10-K_2025_numbers.txt"."""
    return file_names.ai_file(d, what, *(ss.get("files_for") or ("", None)))


def file_start(company: str) -> str:
    """How every other download's name starts: the ticker, else the company's name."""
    return file_names.clean((ss.get("files_for") or ("",))[0]).upper() or file_names.clean(company) or "Company"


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

def tip(inner_html: str, tip_text: str, right: bool = False, cls: str = "", parts: list = None, html: str = "") -> str:
    """Wrap some HTML so hovering shows tip_text. parts: [(bold words, text)], each on a line of its own, instead of one text.
    html: the hover already written as HTML (its text escaped)."""
    if html:
        return f"<span class='tip{' r' if right else ''}{' ' + cls if cls else ''}'>{inner_html}<span class='tt'>{html}</span></span>"
    if parts:
        body = "".join(f"<span class='tp'><b>{esc(b)}</b>{' ' if b and t else ''}{esc(t)}</span>" for b, t in parts if b or t)
        return (f"<span class='tip{' r' if right else ''}{' ' + cls if cls else ''}'>{inner_html}<span class='tt'>{body}</span></span>")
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


AI_LINE = "Download the file and paste the message below to AI (Claude preferred)."


def ai_used() -> str:
    """The AI chat the person uses: picked once, kept for the whole app and saved with each reading."""
    return ss.get("ai_name") or ai.AI_CHOICES[0]


def ai_choice(key: str) -> None:
    """The "Which AI are you using?" box: once, at the top of the documents tab (key "docs"). Monitor a Position has no such
    tab, so its two upload tabs have one each. Every box shows the same choice."""
    box = f"ai_pick_{key}"
    ss[box] = ai_used()
    st.selectbox("Which AI are you using?", ai.AI_CHOICES, key=box, width=300,
                 format_func=lambda n: "Claude (preferred)" if n == "Claude" else n, on_change=lambda: ss.update(ai_name=ss[box]),
                 help="Claude is preferred: the instructions were written and tested with it. The app checks every reply the same "
                      "way whichever AI wrote it.")


AGAIN_SAID: set = set()          # the messages already on this run's page (this file is run afresh each time)


def _taken(key: str, same: str, now: dict) -> None:
    ss.setdefault("taken", {})[(key, same)] = now


def download(label: str, data, *, key: str, file_name: str, what: str, content=None, parts: dict = None, ai: bool = False,
             where=None, note_in=None, same: str = "", **kw) -> None:
    """A download button that remembers what was downloaded: change an input afterwards and a message pops up, and stays
    by the button, saying to download it again (the button always holds the new version).
    what: the file in a few words ("pitch report"). content: what goes into the file, when its bytes carry the time they
    were made (Word, Excel); else the data itself. parts: {name: content} for a file made of several requests, where one
    already answered is no change. ai: a file for the user's AI, whose reply is then needed again too.
    where: the column or box of the button; note_in: where its message goes (default: across the page, under it).
    same: whose file it is (default: its file name), so another company's or deck's file is not called a change."""
    where, same = where or st, same or file_name
    now = {str(k): redownload.signature(v) for k, v in (parts or {"": data if content is None else content}).items()}
    where.download_button(label, data, key=key, file_name=file_name, on_click=_taken, args=(key, same, now), **kw)
    old = (ss.get("taken") or {}).get((key, same))
    if old and redownload.stale(old, now):
        download_again(what, now, note_in, ai=ai)


def download_again(what: str, now, where=None, ai: bool = False, first: str = "") -> None:
    """The message itself: a pop-up once for each change, and a line by the button until the new file is taken.
    first: what to press before downloading, for a file made by its own button."""
    text = (f"You changed something since the {what} {'were' if what.endswith('s') else 'was'} made. {first}, then download the new file." if first else
            f"You changed something since you downloaded the {what}. Download it again"
            + (" and paste the AI's new reply." if ai else " to get the new version."))
    if text in AGAIN_SAID:                            # the PDF and the Word copy of one report: one message
        return
    AGAIN_SAID.add(text)
    (where or st).warning(md(text))
    told, change = ss.setdefault("told_again", set()), (what, redownload.signature(now))
    if change not in told:
        told.add(change)
        st.toast(md(text), icon="🔄")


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
    ("10q", "Most recent 10-Q (optional: its debt and cash come from SEC)", ("10-q", "10q"), "Today's debt, cash and latest quarter."),
]
IF_ANY = {"term_loan", "10q"}            # not counted as missing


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
    if "term_loan" in have:              # one credit agreement often holds both the revolver and the term loan
        have = set(have) | {"revolver"}
    missing = [n for t, n, _, _ in REQUIRED_DOCS if t not in have and t not in IF_ANY]
    if missing:
        st.caption("Missing required: " + ", ".join(missing) + ". Results that need them may be incomplete.")
    else:
        st.caption("✓ = behind the terms in use, or uploaded. Hover a document to see why it helps.")


# ================================================================== sidebar

@st.cache_data(show_spinner=False)
def load_model_bytes(name: str, data: bytes, chosen: tuple = ()):
    return load_team_model(io.BytesIO(model_numbers(data)), name, overrides=dict(chosen))


@st.cache_data(show_spinner="Working out the model's numbers, as Excel would (about 20 seconds)...", max_entries=6)
def model_numbers(data: bytes) -> bytes:
    """The model with its numbers. A file the app built holds only formulas until it is opened and saved in Excel; read
    as it was, it had no projected years and nothing to compare with the 10-K."""
    try:
        return model_values.with_values(data) if model_values.no_numbers(data) else data
    except Exception:                                    # noqa: BLE001  (the checks then say what they can't read)
        return data


# The bond picked at the top of Results, saved per company
BOND_CHOICES_FILE = Path(os.environ.get("CREDIT_BOND_CHOICES") or ROOT / "bond_choices.json")


def load_bond_choices() -> dict:
    try:
        return json.loads(BOND_CHOICES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def saved_business(company: str) -> str:
    """The business picked by hand for the recovery multiple ("" = the app's own match), kept with the bond choices."""
    return load_bond_choices().get("business:" + (ai.company_key(company) or company)) or ""


def save_business(company: str, business: str) -> None:
    save_bond_choice(company, business, "business:")


def save_bond_choice(company: str, key: str, kind: str = "") -> None:
    choices = load_bond_choices()
    choices[kind + (ai.company_key(company) or company)] = key
    try:
        cache_files.write(BOND_CHOICES_FILE, json.dumps(choices, indent=2))
    except OSError:
        pass
