import os
import sys
import tempfile
from pathlib import Path

import openpyxl
import pytest

ROOT = Path(__file__).resolve().parent.parent
# rows picked by hand in the app are saved here during the tests, not in the project folder
os.environ.setdefault("CREDIT_MODEL_CHOICES", str(Path(tempfile.mkdtemp()) / "model_row_choices.json"))
os.environ.setdefault("CREDIT_BOND_CHOICES", str(Path(tempfile.mkdtemp()) / "bond_choices.json"))
# the default page researches defaults on SEC EDGAR; tests stay offline and never write the saved research
os.environ.setdefault("CREDIT_OFFLINE_RESEARCH", "1")
os.environ.setdefault("CREDIT_OFFLINE_FUNDS", "1")       # no search of the funds' reports for a bond's price
os.environ.setdefault("CREDIT_NO_INTRO", "1")             # the opening animation
os.environ.setdefault("CREDIT_OFFLINE_RATES", "1")       # market rates: the saved copy only
os.environ.setdefault("CREDIT_OFFLINE_SCHEDULE", "1")    # the release schedule waits for its button (no SEC)
os.environ.setdefault("CREDIT_NO_SAMPLE_READINGS", "1")  # the sample documents start unread, to test the reading steps
os.environ.setdefault("CREDIT_KEEP_ENGINE", "1")         # the tests load the engine themselves
os.environ.setdefault("CREDIT_SAVED_DIR", tempfile.mkdtemp())   # saved companies: a test folder
os.environ.setdefault("CREDIT_SEGMENT_CACHE", tempfile.mkdtemp())   # projection answers and builds: never the project's
os.environ.setdefault("CREDIT_DEFAULT_RESEARCH", str(Path(tempfile.mkdtemp()) / "default_research.json"))
sys.path.insert(0, str(ROOT))

from engine.analysis import Options, analyze  # noqa: E402
from engine.model_loader import load_team_model  # noqa: E402
from engine.terms import load_capital_structure, load_recovery_assumptions, load_terms  # noqa: E402

BASE = ROOT / "XPO_CREDIT_Underwriting_Model Base.xlsx"
DOWNSIDE = ROOT / "XPO_CREDIT_Underwriting_Model Downside.xlsx"
FIX = ROOT / "fixtures"


@pytest.fixture(scope="session")
def terms():
    return load_terms(FIX / "xpo_terms.json")


@pytest.fixture(scope="session")
def cap():
    return load_capital_structure(FIX / "xpo_capital_structure.json")


@pytest.fixture(scope="session")
def sp():
    return load_recovery_assumptions(FIX / "xpo_sp_recovery.json")


@pytest.fixture(scope="session")
def base():
    return load_team_model(BASE)


@pytest.fixture(scope="session")
def downside():
    return load_team_model(DOWNSIDE)


@pytest.fixture(scope="session")
def result(terms, cap, sp):
    return analyze([BASE, DOWNSIDE], terms, cap, sp, Options())


def values_copy(src: Path, dest: Path, edit=None) -> Path:
    """Save a values-only copy of a model (cached formula results become plain numbers),
    optionally changing it first with edit(workbook)."""
    wb = openpyxl.load_workbook(src, data_only=True)
    if edit:
        edit(wb)
    wb.save(dest)
    return dest


def find_cell(ws, text):
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and " ".join(c.value.split()).lower() == text.lower():
                return c
    raise AssertionError(f"{text} not found")


# Tests that read the Bloomberg default lists skip while that data is hidden (engine/bloomberg.py, RESTORE_BLOOMBERG.md).
sys.path.insert(0, str(ROOT))
from engine import bloomberg as _bloomberg  # noqa: E402

needs_bloomberg = pytest.mark.skipif(_bloomberg.hidden(), reason="Bloomberg data is hidden for now")
