# Bringing the Bloomberg data back

The Bloomberg exports, the default lists built from them, and the Bloomberg terminal screenshots in the slide
templates are licensed to Virginia Tech, so they are out of this public repo for now (and out of its history).
While they are out, the Defaults section shows "Bloomberg data is hidden for now" and everything else works.

The full original repo, every branch included, is kept as a private git bundle in the Credit Wizard project
files, under `backups/`: `credit-wizard-original-2026-12-20-b.bundle` (taken just before the rewrite; the earlier
`credit-wizard-original-2026-12-20.bundle` holds the same master and works too).

## One step

```
python scripts/restore_bloomberg.py path/to/credit-wizard-original-2026-12-20-b.bundle
```

That copies the files listed in `engine/bloomberg.py` back from the bundle and sets `HIDDEN = False` there.
Then commit and push. Pushing to this public repo makes the Bloomberg data public again, so consider making the
repo private first.

## What it brings back

- `defaults/bloomberg/` (the three Bloomberg defaulted-bond exports)
- `defaults/bloomberg_*.csv` / `.json` and `defaults/transport_bb_bonds.csv`, `defaults/transport_dataset.csv`
  (built from those exports; they feed the Defaults section)
- `templates/credit_slide_template.pptx`, `templates/format1_xpo.pptx`, `templates/format2_sm.pptx` with their
  original Bloomberg screenshots (they currently hold a plain "Bloomberg screen hidden for now" picture)
