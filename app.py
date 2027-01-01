"""Credit Wizard - covenant analysis results screen.

Run with:   .venv\\Scripts\\streamlit run app.py

Everything on screen lives in ui/ (one file per part, run in order by the loop at the end). All the math lives in engine/;
this file only collects inputs and shows results.

Layout
  Sidebar ......... team model files, saved terms file, and the list of documents behind the terms
  Above the tabs .. company and bond, reading steps, what's missing, download buttons
  Tabs ............ Home (bond, documents, what's missing, downloads, Review, alerts); EBITDA and covenants (EBITDA, then the covenant scorecard and one box
                    per handbook category, with FCCR, covenant tests and permissions inside their boxes) |
                    Cash flow, debt capacity and liquidity (dividends and buybacks, free
                    cash flow, new debt capacity, liquidity) | Loss, recovery and value (refinancing, Altman
                    Z-score, recovery, expected loss, fair price) | Defaults | Slides and downloads | Pitch report. The tab bar stays pinned
                    while scrolling.
  Sidebar ......... team models; the company's deal PDFs, read one document at a time by Claude, free
                    through each person's own AI chat account; which company to show
  (inside Results) collapsed boxes to change the 10-Q debt table (under Liquidity) and the S&P recovery
                    assumptions (under Recovery)
Citations never sit on the numbers: each section has a "Sources" box in its corner.
Tables are drawn as HTML so that row names and cells can show hover tips.
"""

import importlib
import time as _time

import streamlit as _st


def _caught_mid_update(error: BaseException) -> bool:
    """True when the app's own files were still being loaded when it failed. After a git push the server drops the old
    files while a page may be loading them, which breaks that one load and nothing else."""
    if isinstance(error, ImportError):
        return True
    tb = error.__traceback__
    while tb:
        code = tb.tb_frame.f_code
        file = code.co_filename.replace("\\", "/")
        if file.startswith("<frozen importlib") or (code.co_name == "<module>" and "/engine/" in file):
            return True
        tb = tb.tb_next
    return False


try:
    import ui as _ui

    # A running server keeps the ui package it imported first, with its list of screen files. After a git push adds a
    # screen file, that old list would skip it (and the screens that use it fail with a NameError), so read it again.
    _ui = importlib.reload(_ui)

    for _part in _ui.PARTS:
        _ui.run(_part, globals())
except Exception as _error:
    # Try again by itself, three times within half a minute at most; a fault that stays is then shown as usual.
    _tries = [t for t in _st.session_state.get("_load_tries", []) if _time.time() - t < 30]
    if not _caught_mid_update(_error) or len(_tries) >= 3:
        raise
    _st.session_state["_load_tries"] = _tries + [_time.time()]
    _time.sleep(1)
    _st.rerun()
