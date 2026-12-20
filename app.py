"""Credit Wizard - covenant analysis results screen.

Run with:   .venv\\Scripts\\streamlit run app.py

The screen lives in ui/: one file per part of the app (ui/common.py, documents.py, results.py, model_function.py,
builds.py, competitors.py, defaults.py, slides.py, story.py) and ui/page.py, the page itself, top to bottom. This file
loads the engine and runs those files in order (UI_PARTS at the bottom) as one page. All the math lives in engine/;
the screen only collects inputs and shows results. The ui/ files are read again on every rerun, so an edited file
shows on the next rerun (press R: Streamlit only offers to rerun by itself when app.py changes).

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
from engine import default_lessons
from engine import one_file
from engine import positions
from engine import call_check
from engine import bond_math
from engine import finra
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

# The rest of the app lives in ui/: one file per part of the app, and ui/page.py, the page itself. They run here, in
# this order, as one page: first everything the page uses (so a function is defined wherever the page calls it),
# then the page. Each file sees the names the files before it set up, as when they were all in this file.
UI_PARTS = ("common", "documents", "results", "model_function", "builds", "competitors", "defaults", "slides", "story",
            "one_file", "positions", "page")


def _run_part(name: str) -> None:
    path = ROOT / "ui" / f"{name}.py"
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec", dont_inherit=True), globals())


for _part in UI_PARTS:
    _run_part(_part)
