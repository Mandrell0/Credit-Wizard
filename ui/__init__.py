"""The app's screens, one file per part (Milestone 19 part F).

app.py used to be one 8,700-line script. It is now split into these files, which app.py runs one after another
in its own namespace, in the same order as before. So every function still sees every other one, exactly as when
it was one file, and nothing on screen changes. PARTS is that order."""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).parent
PARTS = ['common', 'theme', 'sec_documents', 'model_function', 'pitch_update', 'portfolio', 'allocation', 'trades', 'eightk', 'alerts', 'display', 'results', 'competitors', 'deck_report', 'documents', 'bond_tools', 'defaults', 'covenants', 'slides', 'story', 'slide_picker', 'one_file', 'pitch_report', 'run']


def run(name: str, namespace: dict) -> None:
    path = HERE / f"{name}.py"
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec", dont_inherit=True), namespace)
