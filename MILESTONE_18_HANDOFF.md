# Milestones 18 and 19 handoff (for the next agent)

You are picking up Milestone 18 of **Credit Wizard**, a Streamlit app for CREDIT, Virginia Tech's student-managed
high-yield bond fund. Read `CLAUDE.md` first: the rules there apply to you.

- **Branch:** `milestone-18`. Its first commit holds Milestones 15–17, which are NOT on `master` yet; read `DUET_NOTES.md` next.
- **The plans the user approved:** `MILESTONE_18_PLAN.md` and `MILESTONE_19_PLAN.md`. Build exactly those.
- **Order:**
  1. Milestone 19 part F: split `app.py` into `ui/` files, with nothing visible changing and the full suite
     passing. Commit it on its own.
  2. Milestone 18, below. After step 1 the functions named below live in the `ui/` files, not `app.py`.
  3. Milestone 19 parts A–E (see its "Decisions" section). Commit each part on its own.
- **Commit messages:** end each one with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **The user is not a programmer.** Explain what you built in plain English.
- **Push only to `milestone-18`.** Never push to `master`; the user merges it.

## How to run things
- Environment: Windows, with Python in `.venv` (`.venv/Scripts/python.exe`).
- Run tests with `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider`. The full suite takes about 18 minutes
  and passed on `master` before Milestones 15–17 (610 tests). See `DUET_NOTES.md` for the run on this branch.
- App tests use Streamlit's AppTest (`tests/test_app.py: run_app()`). The bond function is the default in tests;
  `at.radio(key="function").set_value("Build and Improve the Model")` switches to the model function
  (renamed on master on Dec 20; the bond function is "Interpret the Results", the new one "Monitor a Position").
- SEC requests must send the user agent from `engine/keys.agent` (`engine/sec_facts.agent()`). Never put the user's
  personal details in requests.
- API keys stay in `.env` and Streamlit secrets. Never hardcode them.
- Reading documents uses the "free route": the app makes a file, the user pastes it into their own AI chat and pastes
  the reply back. Do not add Anthropic API calls for readings.

## What is already done on this branch
1. `MILESTONE_18_PLAN.md`: the approved plan.
2. `engine/default_lessons.py` (new, untested in the app, no tests yet). It turns the Defaults tab's data into
   **Risk / Mitigant / Context** lessons:
   - `industry_record`: the industry's place among all industries by number of US defaults.
   - `reasons`: the most common default reason, set against our leverage and FCCR.
   - `economy`: the share of the industry's defaults that came in a downturn.
   - `lookalikes`: the 5 defaults most like our bond vs our FCCR, leverage and recovery.
   - `build(...)` gives a `Lessons` object; `slide_bullets(ls)` gives the slide takeaways.

   Checked by hand on the real data:
   - Aerospace and defense: "the fewest of any industry", a Mitigant.
   - Oil and gas: "number 1 of 20, among the most", a Risk.
   - Transportation: the 5 look-alikes had FCCR 0.90x and leverage 4.5x (medians) vs our 2.45x and 2.1x, both
     Mitigants.

   Inputs come from the app's Defaults section, `show_default_history` in `ui/defaults.py`:
   - `defaults = _ratios_for_view(dres.apply_saved(dh.load_defaults()), stage, years_left)`;
   - `picks = dh.similar(..., n=N_SIMILAR)`;
   - `k, lev, fccr, cov = _latest_ratios(result)`;
   - and `industry` from the selectbox.

## What is left for Milestone 18 (section letters follow its plan)

### A. Default lessons everywhere
1. At the end of `show_default_history`, build the lessons and record a slide section:
   - set `EXPORT["sheet"] = default_lessons.SHEET` and `EXPORT["title"] = default_lessons.TITLE`;
   - draw the look-alikes table with `table(...)` (company, year, reason, their leverage / FCCR vs ours, recovery);
   - call `comment(default_lessons.slide_bullets(ls))`;
   - store `ss["default_lessons"] = ls.lines()`.

   Then reset `EXPORT` the way the neighbouring sections do. The section key becomes
   `"Default history | Default history: what it says about our bond"`.
2. Add it to the Standard credit approach:
   - `engine/deck_standard.py STANDARD_KEYS` (after the EBITDA key);
   - `ui/slides.py STANDARD_LIST` (the bullet list under the tick);
   - `engine/deck_full.py STANDARD_PLACE` and `PLACE`: `("Default history:", {"1": "risks", "2": "risks"},
     "after")`. Format 2's risks slide key is also `risks` ("Key Credit Risks").
3. Give the lessons to the AI as facts it must use for risks, mitigants and the thesis:
   - `engine/deck_writer.py`: the results it is given (`cw_results` / `INSTRUCTIONS`). Add a rule: each risk gets a
     mitigant from the default history where one exists, cited as "Credit Wizard: Defaults tab".
   - `engine/findings.py`: the "Send the findings to Claude" file.
   - `engine/credit_story.py`: the story's inputs.
4. One line each in the app's own commentary (`engine/commentary.py`): `zscore` / `expected_loss` with the
   look-alikes' FCCR, and `recovery` with the look-alikes' recovery.
5. Tests:
   - default lessons for at least 3 industries;
   - the slide in both formats and in the standard set;
   - the lessons appear in the AI file, the findings and the story inputs.

### B. Competitor table (`show_competitors` in `ui/competitors.py`, `engine/peers.py`)
1. **New KPIs from SEC numbers already in each company's build** (`mb.Build.hist`, $000s):
   - return on capital: EBIT ÷ (debt + `equity_total`);
   - interest rate paid: interest ÷ debt;
   - payouts % of FCF: (`dividends` + `buybacks`) ÷ FCF;
   - capex ÷ D&A;
   - 3-year revenue growth a year;
   - days to collect: `receivables` ÷ revenue × 365.

   Add them in `peers.figures()` and `CREDIT`.
2. **Industry cost lines.** Fetch them in a separate cache, `sec_facts.load(cik, cache=<new folder>, keep=<these
   tags>)`.
   - **Do not change `model_build.KEEP_TAGS`**: tests use saved copies, and a new keep list makes them refetch.
   - Tags found on SEC: Old Dominion and Saia use `LaborAndRelatedExpense`, `OperatingInsuranceAndClaimsCostsProduction`
     and `LeaseAndRentalExpense` / `OperatingLeasesRentExpenseNet`. Fuel may be `FuelCosts`.
   - XPO uses its own custom tags for these lines. Read the company's own namespace (e.g. `xpo:`) too, or show n/m.
3. **One line each:**
   - drop "EBITDA ($mm)" and keep Adj. EBITDA;
   - replace "Total debt" and "Cash" with one "Net debt" line (its hover gives both);
   - drop "Debt / Adj. EBITDA" and keep "Net debt / Adj. EBITDA".
4. **Indent sub-lines:**
   - margins and % of revenue under their parent (Adj. EBITDA margin under Adj. EBITDA, FCF % under FCF, growth
     under revenue, cost lines under revenue);
   - the table helper takes a row `cls`; add an indent class in the app's CSS if there isn't one.
5. **Hovers:**
   - Every KPI row gets a hover: what it is, the ratio, and which way is better for a bondholder. Use
     `R(..., hover=...)`; move `peers.NOTES` into these.
   - Every company column heading gets a hover with 2–3 sentences on what it does, from the start of "Item 1.
     Business" in its latest 10-K (no AI; the filings helpers are in `engine/sec_filings.py` and `peers.latest_filings`).
   - The table helper only puts hovers on rows and cells, so add one for headings.
6. **Delete the captions under the table:** the names list, `NOTES` and per-company notes. Keep only real warnings
   (incomplete revenue, missing capex, debt mismatch) as a short list.
7. **Operating KPIs without AI:** read them from the earnings release / 10-Q text that `competitor_filings` already
   gets.
   - For each KPI in `peers.OPERATING_KPIS[industry]`, find its words in a table row or sentence, take the number
     for the latest period, and keep the line as the quote (shown on hover).
   - Only KPIs not found fall back to the existing AI download/paste route, labelled "Not found automatically: read
     the rest with your AI".
8. Tests:
   - new KPIs;
   - single EBITDA, net debt and leverage lines;
   - indents;
   - hovers on rows and headings;
   - captions gone;
   - automatic KPI reading from a saved earnings release text.

## Done means
- Everything in `MILESTONE_18_PLAN.md` and `MILESTONE_19_PLAN.md` is built.
- The new tests pass, and the full suite passes.
- All of it is committed and pushed to `milestone-18`.
- There is a short plain-English summary of what changed for the user.

## Where things are after Milestone 19 part F (done by Duet, Dec 20)
- `app.py` keeps the imports and the engine check, then runs the `ui/` files in the order `UI_PARTS` lists, as one
  page: `common`, `documents`, `results`, `model_function`, `builds`, `competitors`, `defaults`, `slides`, `story`,
  `one_file`, `positions` (these only define things), then `page.py`, the page itself top to bottom.
- The files run in app.py's namespace (`exec`), not as imported modules, so every name works as when it was one file
  and each rerun reads them fresh. Every function is defined before the page runs, so the Milestone 17 trap is gone.
  Turning them into imported modules with explicit imports is a later step, best done where the full suite runs.
- Milestone 18 and Milestone 19 A to E are built on this branch; see the commits.
