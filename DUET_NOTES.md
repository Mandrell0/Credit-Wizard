# Extra notes for Duet (read after `MILESTONE_18_HANDOFF.md`)

## 1. State of this branch: do this first
- The first commit on `milestone-18` holds **Milestones 15, 16 and 17** (plans: `MILESTONE_15_PLAN.md`,
  `MILESTONE_16_PLAN.md`, `MILESTONE_17_PLAN.md`). **They are not on `master` yet.** The user asked to hand off
  before their full test run finished.
- When the handoff was made, the full suite was still running on this code with **no failures so far**. The
  targeted tests passed:
  - `tests/test_milestone15.py`, `tests/test_milestone16.py`, `tests/test_milestone17.py`;
  - `tests/test_deck_standard.py`, `tests/test_deck_full.py` and `tests/test_deck_writer.py`;
  - the analysts and IBES app tests.
- **Before anything else, run the full suite once.** Fix any failure as its own commit, "Fix Milestones 15–17:
  …". Then start Milestone 19 part F. If the earlier run finishes on the user's machine, its result will be pushed
  here as a note at the end of this file.

## 2. What Milestones 15–17 changed (so you don't undo them)
- **M15:**
  - Standard credit approach slide order and the Executive Summary box (call, fair value, YTW).
  - "Segment Analysis": two half tables, `engine/deck_cw.segment_analysis`, `_halves`.
  - Revenue/cost build appendix.
  - Chart fixes in `engine/deck_full.py`.
  - `engine/interpret.py`: interprets slide bullets. Covenant findings are capped at 4 bullets plus a verdict,
    because Format 2 overflowed.
- **M16:**
  - "My own format" was removed: only Format 1 and 2 remain.
  - The standard tick ticks **no** rows or Notes boxes. It adds its slides itself (`STANDARD_LIST`,
    `deck_standard.STANDARD_KEYS`) and shows the toast/warning `STANDARD_WARNING`.
  - Every bullet in `engine/commentary.py` says what it means for bondholders. Keep that style: interpret, never
    just describe.
- **M17:**
  - Analysts' forecasts moved to *Analyze and improve the model* → Projections tab (`show_analysts`,
    `engine/analysts.py`). The bond side only shows a pointer note.
  - The display helpers (`C`, `R`, `table`, `EXPORT`, `comment`, …) and the WRDS/analysts block were moved
    **above** `show_modeling_function`. The model function runs and `st.stop()`s before the rest of the script, so
    anything it uses must already be defined. Part F (the `ui/` split) removes this trap: keep imports explicit.

## 3. Gotchas found the hard way
- **Text escaping in tests:** AppTest markdown escapes `$` as `&#36;` and `'` as `&#x27;`. Glossary tooltips wrap
  words like "EBITDA" in notes, so assert on short phrases.
- **Don't edit `app.py` while the suite runs:** AppTest re-reads `app.py` for each test. Engine edits are safe,
  because modules are cached.
- **The full suite takes ~18 minutes.** Run it in the background, and run single test files while working.
- **The test fixture's recovery is 0.3%.** That's real for the fixture; the live XPO app shows about 24%. It is not
  a bug.
- **The SEC caches in `data/sec_facts/` are trimmed to `model_build.KEEP_TAGS`.** Changing that list makes every
  company refetch, and offline tests break. That's why the handoff says to use a separate cache for new tags.
- **Slide overflow:** Format 2 takeaway boxes shrink type to at least 9pt; past that, text runs off the slide. Keep
  bullets short; `interpret._short` keeps whole sentences up to a length.
- **Company wording:** never write "XPO", "LTL" or one industry's terms into code. `tests/test_milestone16.py` renames
  the company to "Acme"/"Freight" and checks no XPO text leaks.
- **Checking slides by eye:** on Windows with PowerPoint, the decks render to pictures through PowerPoint (COM). The
  scratch scripts used for that were not saved in the repo; make your own if you need it.

## 4. The user's standing rules (beyond `CLAUDE.md`)
- **Plan first and wait for approval** for anything not in the approved plans. If something in the plans is
  unclear, ask; don't guess.
- **Pushing:** only when the user says so. Here that means `milestone-18` only, never `master`.
- **Readings:** documents use the free route (the user's own AI chat), not the Anthropic API.
- **Excel exports:** add cell notes only for unusual lines. **Never change the team's own model**: the app adds its
  own sheets and suggestions, and the team's numbers are theirs.
- **SEC:** every request sends `SEC_USER_AGENT` through `engine/keys.agent`.
- **Outside services:** never put the user's personal details in requests to them.
- **Interpret, don't describe:** every number on a slide or in commentary says what it means for the bond (good or
  bad for us, and why).
- **Explanations:** write them for a non-programmer.

## 5. Ideas the user saw but did not ask for yet
- **A second full sample company** (an energy or retail issuer) for end-to-end tests. The user will test more
  companies themselves later; don't build it unless asked.
- **A "what changed since the last deck" note** on downloads. Not approved yet.

## Suite result for Milestones 15–17 (filled in after handoff)
- Finished after handoff: 631 passed, 0 failed.

## Update (after handoff): the main Claude session took the work back
- The user asked the main session to build Milestones 18 and 19 itself, using parallel Claude sessions. Duet should
  not work on this branch.
- `app.py` is now a short loader. The screens live in `ui/*.py`, which `ui/__init__.py` runs in order (`PARTS`) in
  one shared namespace, so every function still sees every other one. Rules:
  - add a new screen file to `PARTS`;
  - functions only need to exist by the time they are called;
  - AppTest still re-reads every `ui/` file on each run, so don't edit them while the suite runs.
