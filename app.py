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

import ui as _ui

# A running server keeps the ui package it imported first, with its list of screen files. After a git push adds a
# screen file, that old list would skip it (and the screens that use it fail with a NameError), so read it again.
_ui = importlib.reload(_ui)

for _part in _ui.PARTS:
    _ui.run(_part, globals())
