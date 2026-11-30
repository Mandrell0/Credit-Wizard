# Milestone 6 plan: the advanced items that are still missing

**Status:** built (2026-11-28). Code: the per-table switch and `show_protections` in `app.py`, `engine/protections.py`, `engine/export.py`, the four blockers in `engine/extraction.py` (instructions version 2) and in `fixtures/xpo_terms.json`. Tests: `tests/test_protections.py` and `tests/test_app.py` (182 pass).

XPO's blockers, read by hand from the indenture: J.Crew not found; Serta partly (p.101, 9.02(6): only subordination needs each holder's consent); Chewy exposed (p.105, 12.02(b)(i): a guarantor is released when it is no longer wholly owned); drop-down partly (p.69, 4.04(b)(vii): the $275mm / 20% of EBITDA basket).

`CLAUDE.md` lists six items for Milestone 6. Most were built along the way, so this milestone only adds what is
missing and changes nothing else.

| Item (CLAUDE.md / proposal) | Already in the app? |
|---|---|
| Maintenance covenant testing (quarterly bank tests, springing tests only if they exist) | Yes |
| Recovery today and if the issuer maxes out secured debt (S&P method) | Yes |
| Expected loss vs. spread ("are we paid for the risk?") | Yes |
| Downside case | Yes, as a separate tab. **Changing to a Base / Downside switch on each table** |
| Qualitative protections summarized at the end | Partly: change of control, asset sales and fall-away appear in the notes. **Missing: one summary, and the liability management blockers** |
| Export of the color-coded results | **Missing** (only the terms can be downloaded) |

---

## 1. A Base / Downside switch on each table (from the team's own models)

Decided 2026-11-28: no fixed app-set downside. The downside always comes from the model the team uploads.

- Today the results are split into scenario tabs (Base case, Downside case), each repeating every table. Instead,
  the scenario tabs go away and **each table gets its own small Base / Downside switch** in its top corner.
  So you can look at the FCCR table in the downside while the capacity table next to it stays in the base case.
- The switch lists the models that were uploaded (one per scenario, named from the file, e.g. "Base case",
  "Downside case"). With only one model uploaded, there is no switch.
- A table switched to the downside keeps the downside's own color bands (e.g. the CREDIT FCCR red line is lower
  in a downside), as now.
- Tables that already show every scenario side by side (the Z-score chart) stay as they are. Tables that do not
  depend on the team's model (recovery, fair price) have no switch.
- The rate-change box under a table still works, on whichever scenario that table shows.

## 2. Protections summary (at the end of the Results tab, before Review)

One small table: **Protection | In the documents? | What it means for us | Page and quote**.

- Change of control put (price, and whether a rating downgrade is also needed)
- Asset sale proceeds (must they repay debt or be reinvested, threshold)
- Covenant fall-away / suspension at investment grade
- Cross-default / cross-acceleration threshold
- **Liability management blockers** (new):
  - *J.Crew*: limits on moving valuable assets (e.g. IP) to unrestricted subsidiaries
  - *Serta*: changes to ranking or pro rata sharing need every affected holder's consent
  - *Chewy*: a guarantor is not released just because it stops being wholly owned
  - *Envision / drop-down*: limits on investments in unrestricted subsidiaries

A blocker that is not found is shown as **"Not found: the bond may be exposed"**, never left blank.

To find the blockers, Claude's instructions get four new items, and the relevant-sections picker adds the
indenture's Unrestricted Subsidiaries, Amendments (consents) and Guarantee release sections. Documents already
read keep their saved answers; the summary marks the blockers **"Not checked yet: re-read the indenture"** until
the indenture is read again (free, through claude.ai). For the saved XPO terms, I will add the four blockers by
hand from the indenture, with page and quote, like the other saved terms.

## 3. Export

A **"Download the results"** button on the Results tab: one **Excel file** with the same color-coded tables
(one sheet per scenario, plus company-wide results, protections and terms with sources), ready to paste into a
pitch. Numbers are real numbers (not text), with the same red / yellow / green colors.

## 4. Tests

- Each table's switch shows the downside model's numbers (they match the engine), and switching one table does
  not change the others; with one model there is no switch.
- Protections: XPO's saved terms show each protection with its page and quote; a missing blocker says "Not
  found"; an old reading says "Not checked yet".
- Export: the file opens, has every sheet, the numbers match the screen, and the colors are there.

## 5. Not in this milestone

Relative value against other bonds (the proposal leaves it to the analysts), SEC EDGAR download, OCR.

## Decisions to confirm

1. **Downside:** a Base / Downside switch on each table, from the team's models (decided).
2. **Export format:** Excel (decided).
