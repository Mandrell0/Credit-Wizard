"""Two top-level functions with one name in a module: the second silently replaces the first."""
import ast
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("path", sorted((ROOT / "engine").glob("*.py")), ids=lambda p: p.name)
def test_no_function_is_defined_twice(path):
    names = Counter(n.name for n in ast.parse(path.read_text(encoding="utf-8")).body
                    if isinstance(n, (ast.FunctionDef, ast.ClassDef)))
    assert not [n for n, k in names.items() if k > 1]


def test_no_screen_function_is_defined_twice():
    """app.py runs every ui file in one shared namespace, so a repeat anywhere in ui/ replaces the first too."""
    names = Counter(n.name for p in (ROOT / "ui").glob("*.py") for n in ast.parse(p.read_text(encoding="utf-8")).body
                    if isinstance(n, (ast.FunctionDef, ast.ClassDef)))
    assert not [n for n, k in names.items() if k > 1]
