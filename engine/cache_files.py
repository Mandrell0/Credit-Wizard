"""Saved copies of downloaded data (rates, SEC numbers, filings), read and written safely.

    read(path, default)     -> the JSON in the file, or `default` when it is missing or damaged
    write(path, data)       -> saves text or bytes in one step, so nobody ever reads a half-written file

Several people use the live app at once, and a restart can cut a save short. A saved copy is only a convenience: a
damaged one is treated as missing and downloaded again, instead of stopping the app."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write(path, data) -> None:
    """Writes to a temporary file beside it, then swaps it in. Raises OSError when it can't (a read-only server)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        for wait in (0.05, 0.2, None):                 # Windows refuses the swap while someone is reading the file
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
