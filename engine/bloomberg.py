"""The one switch for the Bloomberg data.

The Bloomberg exports (defaults/bloomberg/) and the files built from them (the defaulted-bond lists the Defaults
section reads) are licensed to Virginia Tech and are kept out of this public repo for now. While they are out,
the Defaults section says so and the rest of the app works as usual.

To bring them back: run  python scripts/restore_bloomberg.py <backup.bundle>  (see RESTORE_BLOOMBERG.md). It puts
the files back and sets HIDDEN below to False. Nothing else needs to change.
"""
from __future__ import annotations

from pathlib import Path

HIDDEN = True       # the switch: True keeps the Bloomberg data out of the app

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ROOT / "defaults"

# Every file that comes from Bloomberg or was built from a Bloomberg export (paths from the repo root).
FILES = [
    "defaults/bloomberg/bb_defaults_active.xlsx",
    "defaults/bloomberg/bb_defaults_all.xlsx",
    "defaults/bloomberg/bb_defaults_values.xlsx",
    "defaults/bloomberg_dataset.csv",
    "defaults/bloomberg_extra.csv",
    "defaults/bloomberg_extra_matches.json",
    "defaults/bloomberg_issuers.csv",
    "defaults/bloomberg_matches.json",
    "defaults/transport_bb_bonds.csv",
    "defaults/transport_dataset.csv",
]

# Slide templates whose Bloomberg terminal screenshots were swapped for a plain "hidden" picture.
TEMPLATES = [
    "templates/credit_slide_template.pptx",
    "templates/format1_xpo.pptx",
    "templates/format2_sm.pptx",
]

NOTE = ("Bloomberg data is hidden for now. The default history below this point is built from Bloomberg's "
        "defaulted-bond sheet, which is licensed to Virginia Tech, so it is not in the public version of the app. "
        "The S&P default rates above still work.")


def hidden() -> bool:
    """True while the Bloomberg data is switched off, or its files are not here."""
    return HIDDEN or not (DEFAULTS / "transport_dataset.csv").exists()
