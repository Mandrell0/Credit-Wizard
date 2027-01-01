"""The app opened while an update is being loaded: it tries again by itself, and real faults still show.

Each case runs the real app.py on a tiny stand-in for ui/ and engine/, in its own process, so nothing here touches the
modules the other tests use."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# The fault seen on the live app: the module is dropped from the loaded list while it is still loading.
ENGINE = '''from __future__ import annotations
import sys
from dataclasses import dataclass
from pathlib import Path
count = Path(__file__).with_name("count.txt")
n = int(count.read_text()) + 1 if count.exists() else 1
count.write_text(str(n))
if n <= {bad}:
    sys.modules.pop(__name__, None)

@dataclass(frozen=True)
class Record:
    x: int = 1
'''
RUN = '''import json
from pathlib import Path
from streamlit.testing.v1 import AppTest
at = AppTest.from_file("app.py", default_timeout=60).run()
print(json.dumps({"errors": [e.message for e in at.exception], "text": [m.value for m in at.markdown],
                  "loads": int(Path("engine/count.txt").read_text())}))
'''


def opened(tmp_path, bad: int, screen: str = "") -> dict:
    shutil.copy(ROOT / "app.py", tmp_path / "app.py")
    for folder in ("ui", "engine"):
        (tmp_path / folder).mkdir()
    (tmp_path / "engine" / "__init__.py").write_text("")
    (tmp_path / "engine" / "records.py").write_text(ENGINE.format(bad=bad))
    shutil.copy(ROOT / "ui" / "__init__.py", tmp_path / "ui" / "__init__.py")
    with open(tmp_path / "ui" / "__init__.py", "a", encoding="utf-8") as f:
        f.write("\nPARTS = ['common']\n")
    (tmp_path / "ui" / "common.py").write_text(
        f"import streamlit as st\nfrom engine.records import Record\n{screen}\nst.markdown('opened')\n")
    (tmp_path / "go.py").write_text(RUN)
    r = subprocess.run([sys.executable, "go.py"], cwd=tmp_path, capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_a_page_opened_mid_update_opens_by_itself(tmp_path):
    got = opened(tmp_path, bad=1)
    assert got == {"errors": [], "text": ["opened"], "loads": 2}


def test_a_fault_that_stays_is_shown_after_three_more_tries(tmp_path):
    got = opened(tmp_path, bad=99)
    assert got["loads"] == 4 and len(got["errors"]) == 1 and got["text"] == []


@pytest.mark.parametrize("screen", ["1 / 0", "{}['missing']"])
def test_a_real_fault_in_a_screen_shows_at_once(tmp_path, screen):
    got = opened(tmp_path, bad=0, screen=screen)
    assert len(got["errors"]) == 1 and got["loads"] == 1
